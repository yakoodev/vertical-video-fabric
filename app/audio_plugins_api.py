"""VST-плагины в сервисе: обработка файла цепочкой, ноты → звук, HTTP-ручки и инструменты агента (MCP).

Ядро — app/audio_plugins.py (pedalboard, плагины в отдельном процессе). Здесь — то, что связывает его с библиотекой:

* результат всегда НОВЫЙ файл «Файлов для монтажа» (mp3), исходник не трогается; одинаковый запрос второй раз
  не считается — отдаётся тот же файл (кэш по исходнику, его времени изменения и цепочке);
* слой-звук клипа хранит в ``props.vst`` исходник (``source``), готовый файл (``rendered``), цепочку и обход
  (``bypass``): обход — слой играет исходник, снятый обход — готовый файл; правка цепочки считает заново с исходника;
* ноты → файл; с ``clip_id`` и ``at`` — сразу слоем-дорожкой (role music) в клип, рисунок нот — в ``props.vst.pattern``;
* «Музыка» — песня из нескольких дорожек (app/audio_song.py) → один файл; песня — в ``props.vst.song`` слоя,
  прослушивание — временный mp3 (не в библиотеке); сэмплы барабанов (файлы библиотеки и паков ``sfx:``) сервис
  переводит в WAV в общем томе и отдаёт модулю путями;
* MIDI: .mid → дорожки нот, ноты дорожки → .mid (app/midi_file.py).

Ручки (``/api/audio-plugins``):

* ``GET  /api/audio-plugins?all=false&refresh=false`` — плагины (встроенные + VST3) и пресеты;
* ``GET  /api/audio-plugins/describe?plugin=vst3:Surge XT`` — ручки плагина;
* ``POST /api/audio-plugins/apply`` ``{asset_id, chain, tail?, label?, clip_id?}`` — файл через цепочку;
* ``POST /api/audio-plugins/notes`` ``{preset | plugin, params?, notes | grid, tempo, bars?, length?, label?, clip_id?}``;
* ``POST /api/audio-plugins/song`` ``{song, label?, clip_id?}`` — песня → новый файл библиотеки;
* ``POST /api/audio-plugins/song/preview`` ``{song, track?}`` → ``{url, duration}`` — послушать (временный mp3);
* ``GET  /api/audio-plugins/preview/{key}.mp3`` — этот mp3;
* ``POST /api/audio-plugins/midi/import`` (multipart ``file``) → ``{tempo, tracks: [{name, channel, drums, notes}]}``;
* ``POST /api/audio-plugins/midi/export`` ``{notes, tempo, name?, drums?}`` → ``{name, data: base64}``.
"""

# Без from __future__ import annotations: FastAPI читает аннотации вида _auth: auth_dep при объявлении ручек.
import base64
import hashlib
import json
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from fastapi import APIRouter, Body, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from app import audio_plugins as P
from app import audio_song as AS
from app.settings import settings
from app.tool_core import Tool, ToolContext, ToolError, _obj

_CACHE_LOCK = threading.Lock()
STEP_BEATS = 0.25  # шаг сетки — шестнадцатая
MAX_BARS = 64
PREVIEW_KEEP = 40  # временных mp3 прослушивания «Музыки» хранится не больше
_PREVIEW_RE = re.compile(r"^[0-9a-f]{32}\.mp3$")


# --------------------------------------------------------------------------- файлы


def _cache_file() -> Path:
    return P.cache_dir() / "renders.json"


def _cache_get(store: Any, key: str) -> dict | None:
    with _CACHE_LOCK:
        try:
            data = json.loads(_cache_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
    asset_id = data.get(key)
    if not asset_id:
        return None
    try:
        row = store.get_montage_asset(int(asset_id))
    except (KeyError, TypeError, ValueError):
        return None
    return row if row.get("file_path") and Path(row["file_path"]).is_file() else None


def _cache_put(key: str, asset_id: int) -> None:
    with _CACHE_LOCK:
        try:
            data = json.loads(_cache_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data[key] = int(asset_id)
        if len(data) > 5000:  # старые ключи — первыми
            data = dict(list(data.items())[-4000:])
        _cache_file().write_text(json.dumps(data), encoding="utf-8")


def _ffmpeg(args: list[str], what: str) -> None:
    proc = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], capture_output=True,
                          text=True, timeout=600, check=False)
    if proc.returncode != 0:
        raise P.PluginError(f"{what}: ffmpeg {(proc.stderr or '').strip()[-300:]}")


def source_path(store: Any, ref: Any) -> tuple[Path, dict | None]:
    """Файл звука по asset_id библиотеки или ссылке пака ``sfx:…``."""
    from app import voice_layers as VL

    row = VL.asset_row(store, ref)
    path = VL.asset_path(store, ref)
    if path is None:
        raise P.PluginError(f"файла {ref} нет (asset_id библиотеки или sfx:пак/файл)")
    return path, row


def _save(store: Any, wav: Path, *, label: str, description: str, tags: str, key: str, project: int | None) -> dict:
    from app.montage_assets import assets_dir, probe_asset

    dest = assets_dir() / f"{uuid4().hex}-vst.mp3"
    _ffmpeg(["-i", str(wav), "-c:a", "libmp3lame", "-b:a", "256k", str(dest)], "сжатие в mp3")
    meta = probe_asset(dest)
    asset = store.create_montage_asset(
        kind="audio", label=label[:120], description=description[:500], tags=tags, file_path=str(dest),
        original_filename=f"vst-{key}.mp3", mime_type="audio/mpeg", size_bytes=dest.stat().st_size,
        project_id=project, **{**meta, "width": 0, "height": 0})
    _cache_put(key, int(asset["id"]))
    return asset


def _chain_title(chain: list[dict]) -> str:
    parts = []
    for step in chain:
        if step.get("preset"):
            parts.append(P.VOICE_PRESETS[step["preset"]]["label"].split(" ", 1)[-1])
        else:
            parts.append(str(step["plugin"]).split(":", 1)[-1].split("/")[-1])
    return " → ".join(parts) or "эффекты"


def _out(asset: dict, cached: bool, report: dict | None = None) -> dict:
    return {"ok": True, "asset_id": int(asset["id"]), "url": asset.get("url"),
            "duration": round(float(asset.get("duration_sec") or 0), 3), "cached": cached,
            **({"report": report} if report else {})}


def apply_chain(store: Any, ref: Any, chain: Any, *, tail: float | None = None, label: str = "",
                project: int | None = None) -> dict:
    """Файл ``ref`` через цепочку → новый файл библиотеки (исходник остаётся). Ошибка → PluginError."""
    problems: list[str] = []
    chain = P.normalize_chain(chain, problems)
    if not chain:
        raise P.PluginError("цепочка пуста" + (": " + "; ".join(problems) if problems else ""))
    path, row = source_path(store, ref)
    st = path.stat()
    key = hashlib.sha256(json.dumps([P.ENGINE_VERSION, "fx", str(path), st.st_mtime_ns, st.st_size, chain, tail,
                                     project], ensure_ascii=False).encode()).hexdigest()[:32]
    cached = _cache_get(store, key)
    if cached is not None:
        return _out(cached, True)
    work = settings.tmp_dir / f"vst-{uuid4().hex}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        src = work / "in.wav"
        _ffmpeg(["-i", str(path), "-vn", "-ac", "2", "-ar", str(P.SAMPLE_RATE), "-c:a", "pcm_f32le", str(src)],
                "чтение звука")
        report = P.run_job({"op": "effect", "in": str(src), "chain": chain, "tail": tail, "out": str(work / "out.wav")})
        title = _chain_title(chain)
        name = (row or {}).get("label") or path.stem
        asset = _save(store, work / "out.wav", label=label.strip() or f"{name} · {title}",
                      description=f"Обработка VST: {title}. Исходник — "
                                  f"{'файл ' + str(row['id']) if row else str(ref)}.",
                      tags="эффекты, vst", key=key, project=project if project is not None else (row or {}).get("project_id"))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return _out(asset, False, {k: report[k] for k in ("plugins", "warnings", "peak_db", "seconds") if k in report})


def grid_to_notes(grid: Any, *, steps: int = 16, bars: int = 1) -> list[dict]:
    """Сетка редактора ``[{pitch, steps: [0, 1, 4…]}]`` (шаг — шестнадцатая) → ноты на ``bars`` тактов.
    Соседние включённые шаги одной строки — одна длинная нота (пэду так нужнее)."""
    if not isinstance(grid, list):
        raise P.PluginError("grid: [{pitch, steps: [номера шагов 0…15]}]")
    notes: list[dict] = []
    for row in grid:
        if not isinstance(row, dict):
            continue
        try:
            pitch = int(row.get("pitch"))
        except (TypeError, ValueError):
            continue
        on = sorted({int(s) for s in row.get("steps") or [] if isinstance(s, (int, float)) and 0 <= int(s) < steps})
        vel = int(row.get("vel") or 100)
        runs: list[list[int]] = []
        for s in on:
            if runs and s == runs[-1][1] and not row.get("separate"):
                runs[-1][1] = s + 1
            else:
                runs.append([s, s + 1])
        for bar in range(bars):
            for a, b in runs:
                notes.append({"pitch": pitch, "start": (bar * steps + a) * STEP_BEATS, "dur": (b - a) * STEP_BEATS,
                              "vel": vel})
    if not notes:
        raise P.PluginError("сетка пустая — включите хотя бы один шаг")
    return notes


def render_notes(store: Any, args: dict, *, project: int | None = None) -> dict:
    """Ноты (или сетка) на инструменте → новый файл библиотеки."""
    bars = int(args.get("bars") or 0)
    if bars and not 1 <= bars <= MAX_BARS:
        raise P.PluginError(f"bars: 1…{MAX_BARS}")
    notes = args.get("notes")
    if args.get("grid") is not None:
        notes = grid_to_notes(args["grid"], bars=bars or 1)
    length = args.get("length") or (bars * 4 if bars else None)
    inst = P.resolve_instrument(args.get("preset") or None, args.get("plugin") or None, None)
    job = {"op": "notes", "preset": args.get("preset") or None, "plugin": args.get("plugin") or None,
           "params": args.get("params") or {}, "notes": notes, "tempo": float(args.get("tempo") or 120),
           "length": length, "tail": args.get("tail")}
    key = hashlib.sha256(json.dumps([P.ENGINE_VERSION, "notes", job, project], ensure_ascii=False, sort_keys=True,
                                    default=str).encode()).hexdigest()[:32]
    cached = _cache_get(store, key)
    if cached is not None:
        return _out(cached, True)
    work = settings.tmp_dir / f"vst-{uuid4().hex}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        report = P.run_job({**job, "out": str(work / "out.wav")})
        name = (P.INSTRUMENT_PRESETS.get(inst["preset"] or "", {}).get("label") or inst["plugin"]).split(" ", 1)[-1]
        label = str(args.get("label") or "").strip() or f"Ноты: {name}, {report['tempo']:g} BPM"
        asset = _save(store, work / "out.wav", label=label,
                      description=f"Ноты на {inst['plugin']}: {report['notes']} нот, {report['beats']:g} долей, "
                                  f"{report['tempo']:g} BPM.", tags="музыка, ноты, vst", key=key, project=project)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return _out(asset, False, {k: report[k] for k in ("plugins", "warnings", "notes", "beats", "tempo", "seconds")})


# --------------------------------------------------------------------------- «Музыка»: песня из дорожек


def _is_drums(track: dict) -> bool:
    preset = P.INSTRUMENT_PRESETS.get(track.get("preset") or "", {})
    return bool(preset.get("drums")) or track.get("plugin") == "builtin:Drums"


def _song_prepare(store: Any, song: Any) -> tuple[dict, list[str], list]:
    """Песня → чистый вид, замечания и отпечатки файлов-сэмплов (для ключа кэша). Сэмпл не нашёлся — ошибка."""
    problems: list[str] = []
    clean = AS.normalize_song(song, problems)
    stamps = []
    for track in clean["tracks"]:
        if not track.get("samples"):
            continue
        if not _is_drums(track):
            problems.append(f"{track['name']}: свои сэмплы бывают только у барабанов — пропущены")
            track.pop("samples")
            continue
        for pitch, ref in track["samples"].items():
            path, _ = source_path(store, ref)
            st = path.stat()
            stamps.append([track["id"], pitch, str(path), st.st_mtime_ns, st.st_size])
    return clean, problems, stamps


def _song_job(store: Any, clean: dict, work: Path) -> dict:
    """Сэмплы барабанов → WAV в рабочей папке (общий том с модулем), в песне — пути к ним."""
    song = json.loads(json.dumps(clean))
    for track in song["tracks"]:
        for pitch, ref in list((track.get("samples") or {}).items()):
            path, _ = source_path(store, ref)
            dest = work / f"sample-{track['id']}-{pitch}.wav"
            _ffmpeg(["-i", str(path), "-vn", "-ac", "2", "-ar", str(P.SAMPLE_RATE), "-t", str(AS.MAX_SAMPLE_SEC),
                     "-c:a", "pcm_f32le", str(dest)], f"сэмпл {ref}")
            track["samples"][pitch] = str(dest)
    return song


def _song_report(report: dict, problems: list[str]) -> dict:
    out = {k: report[k] for k in ("plugins", "tracks", "peak_db", "seconds") if k in report}
    out["warnings"] = [*problems, *report.get("warnings", [])]
    return out


def _song_title(clean: dict) -> str:
    names = [t["name"] for t in clean["tracks"]][:4]
    return f"Музыка: {', '.join(names)}{'…' if len(clean['tracks']) > 4 else ''}, {clean['tempo']:g} BPM"


def render_song(store: Any, song: Any, *, label: str = "", project: int | None = None) -> dict:
    """Песня → новый файл библиотеки (mp3); тот же запрос второй раз — тот же файл."""
    clean, problems, stamps = _song_prepare(store, song)
    key = hashlib.sha256(json.dumps([P.ENGINE_VERSION, "song", clean, stamps, project], ensure_ascii=False,
                                    sort_keys=True).encode()).hexdigest()[:32]
    cached = _cache_get(store, key)
    if cached is not None:
        return _out(cached, True)
    work = settings.tmp_dir / f"vst-{uuid4().hex}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        job = {"op": "song", "song": _song_job(store, clean, work), "out": str(work / "out.wav")}
        report = P.run_job(job)
        n = len(clean["tracks"])
        asset = _save(store, work / "out.wav", label=label.strip() or _song_title(clean),
                      description=f"Музыка VST: {n} дорож{'ка' if n == 1 else 'ки' if n < 5 else 'ек'}, "
                                  f"{clean['bars']} тактов, {clean['tempo']:g} BPM.",
                      tags="музыка, ноты, vst", key=key, project=project)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return _out(asset, False, _song_report(report, problems))


def _preview_dir() -> Path:
    path = settings.tmp_dir / "vst-preview"
    path.mkdir(parents=True, exist_ok=True)
    return path


def preview_song(store: Any, song: Any, *, track: str | None = None) -> dict:
    """Послушать песню (или одну дорожку): временный mp3 вне библиотеки, кэш по содержимому."""
    clean, problems, stamps = _song_prepare(store, song)
    if track and not any(t["id"] == track for t in clean["tracks"]):
        raise P.PluginError(f"дорожки {track} нет в песне")
    key = hashlib.sha256(json.dumps([P.ENGINE_VERSION, "preview", clean, stamps, track or ""], ensure_ascii=False,
                                    sort_keys=True).encode()).hexdigest()[:32]
    folder = _preview_dir()
    dest, meta = folder / f"{key}.mp3", folder / f"{key}.json"
    if dest.is_file() and meta.is_file():
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
            dest.touch()
            return {"ok": True, "url": f"/api/audio-plugins/preview/{key}.mp3", "cached": True, **data}
        except (OSError, ValueError):
            pass
    work = settings.tmp_dir / f"vst-{uuid4().hex}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        job = {"op": "song", "song": _song_job(store, clean, work), "track": track or None,
               "out": str(work / "out.wav")}
        report = P.run_job(job)
        _ffmpeg(["-i", str(work / "out.wav"), "-c:a", "libmp3lame", "-b:a", "192k", str(dest)], "сжатие в mp3")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    data = {"duration": report.get("duration"), "report": _song_report(report, problems)}
    meta.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    old = sorted(folder.glob("*.mp3"), key=lambda f: f.stat().st_mtime, reverse=True)[PREVIEW_KEEP:]
    for f in old:
        f.unlink(missing_ok=True)
        f.with_suffix(".json").unlink(missing_ok=True)
    return {"ok": True, "url": f"/api/audio-plugins/preview/{key}.mp3", "cached": False, **data}


def midi_export(args: dict) -> dict:
    from app.midi_file import write_midi

    problems: list[str] = []
    notes = AS._notes(args.get("notes"), problems, "notes")
    if not notes:
        raise P.PluginError("notes: нет нот для MIDI")
    tempo = AS._num(args.get("tempo"), 30, 300, 120)
    name = str(args.get("name") or "").strip()[:60] or "Дорожка"
    data = write_midi(notes, tempo, name=name, channel=9 if args.get("drums") else 0)
    safe = re.sub(r"[^\w\- ]+", "", name, flags=re.UNICODE).strip() or "track"
    return {"name": f"{safe}.mid", "data": base64.b64encode(data).decode("ascii"), "notes": len(notes)}


# --------------------------------------------------------------------------- HTTP


def build_audio_plugins_router(auth_dep: Any, get_store: Callable[[], Any]) -> APIRouter:
    router = APIRouter(prefix="/api/audio-plugins", tags=["Audio plugins"])

    def _project(clip_id: Any) -> int | None:
        if clip_id in (None, ""):
            return None
        from app.asset_scope import clip_project

        try:
            return clip_project(get_store(), int(clip_id))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="clip_id — номер клипа") from None

    def _guard(fn: Callable[[], dict]) -> dict:
        try:
            return fn()
        except P.PluginError as exc:
            raise HTTPException(status_code=400, detail=str(exc)[:600]) from exc

    @router.get("", summary="🎛 VST-плагины и встроенные обработки, пресеты голоса и инструментов")
    def api_list(_auth: auth_dep, all: bool = Query(False), refresh: bool = Query(False)) -> dict:  # type: ignore[valid-type]  # noqa: A002
        return _guard(lambda: {**P.list_plugins(include_all=all, refresh=refresh), "presets": P.public_presets()})

    @router.get("/describe", summary="🎛 Ручки плагина: имя, вид, пределы, значение")
    def api_describe(_auth: auth_dep, plugin: str = Query(..., max_length=200)) -> dict:  # type: ignore[valid-type]
        return _guard(lambda: P.describe(plugin))

    @router.post("/apply", summary="🎛 Файл через цепочку эффектов → новый файл (исходник остаётся)")
    def api_apply(_auth: auth_dep, payload: dict = Body(...)) -> dict:  # type: ignore[valid-type]
        if payload.get("asset_id") in (None, ""):
            raise HTTPException(status_code=400, detail="asset_id — файл звука (id или sfx:…)")
        return _guard(lambda: apply_chain(get_store(), payload["asset_id"], payload.get("chain"),
                                          tail=payload.get("tail"), label=str(payload.get("label") or ""),
                                          project=_project(payload.get("clip_id"))))

    @router.post("/notes", summary="🎹 Ноты на инструменте (Surge XT, Dexed, барабаны) → новый файл")
    def api_notes(_auth: auth_dep, payload: dict = Body(...)) -> dict:  # type: ignore[valid-type]
        return _guard(lambda: render_notes(get_store(), payload, project=_project(payload.get("clip_id"))))

    @router.post("/song", summary="🎼 Музыка: песня из дорожек (инструменты, эффекты, автоматизация) → новый файл")
    def api_song(_auth: auth_dep, payload: dict = Body(...)) -> dict:  # type: ignore[valid-type]
        return _guard(lambda: render_song(get_store(), payload.get("song"), label=str(payload.get("label") or ""),
                                          project=_project(payload.get("clip_id"))))

    @router.post("/song/preview", summary="🎼 Послушать песню или одну дорожку (временный mp3)")
    def api_song_preview(_auth: auth_dep, payload: dict = Body(...)) -> dict:  # type: ignore[valid-type]
        return _guard(lambda: preview_song(get_store(), payload.get("song"),
                                           track=str(payload.get("track") or "") or None))

    @router.get("/preview/{name}", summary="🎼 Временный mp3 прослушивания «Музыки»")
    def api_preview_file(name: str, _auth: auth_dep) -> FileResponse:  # type: ignore[valid-type]
        path = _preview_dir() / name
        if not _PREVIEW_RE.match(name) or not path.is_file():
            raise HTTPException(status_code=404, detail="прослушивание устарело — нажмите ▶ ещё раз")
        return FileResponse(path, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=3600"})

    @router.post("/midi/import", summary="🎼 MIDI-файл → дорожки нот")
    async def api_midi_import(_auth: auth_dep, file: UploadFile = File(...)) -> dict:  # type: ignore[valid-type]
        from app.midi_file import MAX_FILE_BYTES, MidiError, read_midi

        data = await file.read(MAX_FILE_BYTES + 1)
        try:
            return read_midi(data)
        except MidiError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/midi/export", summary="🎼 Ноты дорожки → MIDI-файл (base64)")
    def api_midi_export(_auth: auth_dep, payload: dict = Body(...)) -> dict:  # type: ignore[valid-type]
        return _guard(lambda: midi_export(payload))

    return router


# --------------------------------------------------------------------------- инструменты агента


def _clip_ctx(ctx: ToolContext, args: dict, what: str) -> ToolContext | None:
    raw = args.get("clip_id")
    if raw in (None, ""):
        return ctx if getattr(ctx, "clip_plan_id", None) else None
    clip_id = int(raw)
    if getattr(ctx, "clip_plan_id", None) == clip_id:
        return ctx
    try:
        ctx.store.get_clip_plan(clip_id, include_segments=False)
    except KeyError:
        raise ToolError(f"клипа {clip_id} нет") from None
    from app.clip_history import snapshot

    return ToolContext(store=ctx.store, clip_plan_id=clip_id, project_hint=getattr(ctx, "project_hint", None),
                       on_first_change=lambda: snapshot(ctx.store, clip_id, what))


def _layer(cctx: ToolContext, layer_id: str) -> dict:
    from app.tool_core import _current_render, _layers_of

    for layer in _layers_of(_current_render(cctx)):
        if str(layer.get("id")) == layer_id:
            if layer.get("type") != "audio":
                raise ToolError(f"слой {layer_id} не звук")
            return layer
    raise ToolError(f"слоя {layer_id} нет в клипе")


def _project_of(ctx: ToolContext, cctx: ToolContext | None) -> int | None:
    from app.asset_scope import clip_project

    return clip_project(ctx.store, cctx.plan_id) if cctx is not None else getattr(ctx, "project_hint", None)


def _run(fn: Callable[[], dict]) -> dict:
    try:
        return fn()
    except P.PluginError as exc:
        raise ToolError(str(exc)) from None


def h_audio_plugins(ctx: ToolContext, args: dict) -> dict:
    if args.get("plugin"):
        return _run(lambda: P.describe(str(args["plugin"])))
    data = _run(lambda: P.list_plugins(include_all=bool(args.get("all"))))
    return {**data, "presets": P.public_presets(),
            "note": "ручки плагина — audio_plugins(plugin); файл/слой через цепочку — apply_audio_plugins; "
                    "ноты → звук — render_notes"}


def h_apply_audio_plugins(ctx: ToolContext, args: dict) -> dict:
    from app import agent_tools as T

    chain = args.get("chain")
    layer_id = str(args.get("layer") or "").strip()
    if not layer_id:
        if args.get("asset_id") in (None, ""):
            raise ToolError("asset_id (файл) или layer (слой-звук клипа)")
        return _run(lambda: apply_chain(ctx.store, args["asset_id"], chain, tail=args.get("tail"),
                                        label=str(args.get("label") or ""), project=getattr(ctx, "project_hint", None)))
    cctx = _clip_ctx(ctx, args, "эффекты звука")
    if cctx is None:
        raise ToolError("layer — слой клипа: нужен clip_id")
    layer = _layer(cctx, layer_id)
    props = layer.get("props") or {}
    vst = dict(props.get("vst") or {})
    source = vst.get("source") or props.get("asset_id")
    if args.get("bypass") is not None and chain is None:
        if not vst.get("rendered"):
            raise ToolError("у слоя ещё нет обработки — сначала chain")
        on = bool(args["bypass"])
        patch = {"props": {"asset_id": str(source if on else vst["rendered"]), "vst": {**vst, "bypass": on}}}
        cctx.before_change()
        result, ok = T.run_tool(cctx, "update_layer", {"id": layer_id, "patch": patch})
        if not ok:
            raise ToolError(f"слой не обновился: {(result or {}).get('error')}")
        return {"ok": True, "layer": layer_id, "bypass": on, "asset_id": patch["props"]["asset_id"]}
    chain = chain if chain is not None else vst.get("chain")
    out = _run(lambda: apply_chain(ctx.store, source, chain, tail=args.get("tail"),
                                   label=str(args.get("label") or ""), project=_project_of(ctx, cctx)))
    spec = P.normalize_layer_spec({**vst, "source": str(source), "rendered": str(out["asset_id"]),
                                   "chain": chain, "bypass": False})
    cctx.before_change()
    result, ok = T.run_tool(cctx, "update_layer", {"id": layer_id, "patch": {
        "props": {"asset_id": str(out["asset_id"]), "offset": props.get("offset", 0), "vst": spec}}})
    if not ok:
        raise ToolError(f"слой не обновился: {(result or {}).get('error')}")
    return {**out, "layer": layer_id, "source": str(source),
            "next": "послушай url; вернуть исходник — apply_audio_plugins(layer, bypass: true)"}


def h_render_notes(ctx: ToolContext, args: dict) -> dict:
    from app import agent_tools as T

    cctx = _clip_ctx(ctx, args, "ноты") if args.get("at") not in (None, "") else None
    if args.get("at") not in (None, "") and cctx is None:
        raise ToolError("at — поставить в клип: нужен clip_id")
    out = _run(lambda: render_notes(ctx.store, args, project=_project_of(ctx, cctx)))
    if cctx is None:
        out["next"] = "в клип — тот же вызов с clip_id и at (секунда клипа) или add_layers с asset_id"
        return out
    from app.tool_core import _current_render, _layers_of

    ids = {str(l.get("id")) for l in _layers_of(_current_render(cctx))}
    n = 1
    while f"notes_{n}" in ids:
        n += 1
    at = round(float(args["at"]), 3)
    pattern = {k: args[k] for k in ("preset", "plugin", "tempo", "bars", "grid") if args.get(k) not in (None, "")}
    cctx.before_change()
    result, ok = T.run_tool(cctx, "add_layers", {"layers": [{
        "id": f"notes_{n}", "type": "audio", "name": "Ноты", "start": at, "end": round(at + out["duration"], 3),
        "props": {"asset_id": str(out["asset_id"]), "mode": "track", "role": "music", "volume": 1.0,
                  "vst": {"rendered": str(out["asset_id"]), "pattern": pattern}}}]})
    if not ok:
        raise ToolError(f"слой не встал: {(result or {}).get('error') if isinstance(result, dict) else result}")
    return {**out, "layer": f"notes_{n}", "start": at}


def h_render_song(ctx: ToolContext, args: dict) -> dict:
    from app import agent_tools as T
    from app.tool_core import _current_render, _layers_of

    layer_id = str(args.get("layer") or "").strip()
    placing = layer_id or args.get("at") not in (None, "")
    cctx = _clip_ctx(ctx, args, "музыка") if placing else None
    if placing and cctx is None:
        raise ToolError("layer или at — слой клипа: нужен clip_id")
    song = args.get("song")
    if song is None and layer_id:
        song = ((_layer(cctx, layer_id).get("props") or {}).get("vst") or {}).get("song")
        if song is None:
            raise ToolError(f"у слоя {layer_id} нет песни (props.vst.song) — передайте song")
    out = _run(lambda: render_song(ctx.store, song, label=str(args.get("label") or ""),
                                   project=_project_of(ctx, cctx)))
    clean = AS.normalize_song(song)
    vst = {"rendered": str(out["asset_id"]), "source": str(out["asset_id"]), "song": clean}
    if cctx is None:
        out["song"] = clean
        out["next"] = "в клип — тот же вызов с clip_id и at (секунда клипа) или layer (заменить песню слоя)"
        return out
    cctx.before_change()
    if layer_id:
        layer = _layer(cctx, layer_id)
        patch = {"end": round(float(layer.get("start") or 0) + out["duration"], 3),
                 "props": {"asset_id": str(out["asset_id"]), "offset": 0, "vst": vst}}
        result, ok = T.run_tool(cctx, "update_layer", {"id": layer_id, "patch": patch})
        if not ok:
            raise ToolError(f"слой не обновился: {(result or {}).get('error')}")
        return {**out, "layer": layer_id}
    ids = {str(l.get("id")) for l in _layers_of(_current_render(cctx))}
    n = 1
    while f"music_{n}" in ids:
        n += 1
    at = round(float(args["at"]), 3)
    result, ok = T.run_tool(cctx, "add_layers", {"layers": [{
        "id": f"music_{n}", "type": "audio", "name": "Музыка", "start": at, "end": round(at + out["duration"], 3),
        "props": {"asset_id": str(out["asset_id"]), "mode": "track", "role": "music", "volume": 1.0, "vst": vst}}]})
    if not ok:
        raise ToolError(f"слой не встал: {(result or {}).get('error') if isinstance(result, dict) else result}")
    return {**out, "layer": f"music_{n}", "start": at}


_STEP = {"type": "object", "properties": {
    "plugin": {"type": "string", "description": "builtin:PitchShift | vst3:DragonflyHallReverb | "
                                                "vst3:lsp-plugins/Compressor Stereo …"},
    "preset": {"type": "string", "description": "или пресет голоса: телефон, радио, большой зал, комната, робот, "
                                                "питч +3, питч −3, компрессор голоса"},
    "params": {"type": "object", "description": "ручки плагина {имя: число | строка из списка | bool}"},
    "mix": {"type": "number", "minimum": 0, "maximum": 1, "description": "доля обработанного (1)"},
    "bypass": {"type": "boolean"}}}
_NOTE = {"type": "object", "properties": {
    "pitch": {"type": "integer", "minimum": 0, "maximum": 127, "description": "MIDI: 60 — до первой октавы"},
    "start": {"type": "number", "minimum": 0, "description": "в долях (четверть = 1)"},
    "dur": {"type": "number", "description": "длина в долях"},
    "vel": {"type": "integer", "minimum": 1, "maximum": 127}}, "required": ["pitch", "start"]}


def tools() -> list[Tool]:
    return [
        Tool("audio_plugins", "Плагины звука",
             "VST3-плагины сервиса (Linux: Surge XT, LSP, Dragonfly Reverb, Dexed + свои из /data/plugins/vst3) и "
             "встроенные обработки (pedalboard: PitchShift, Reverb, Compressor…), пресеты голоса и инструментов. "
             "С plugin — его ручки (имя, пределы, значения). / List VST3 plugins, built-in effects and presets; "
             "with plugin — its parameters.",
             _obj({"plugin": {"type": "string"}, "all": {"type": "boolean", "description": "весь LSP (~200)"}}),
             h_audio_plugins, scope="global", label=lambda a: f"Смотрю плагин {a['plugin']}" if a.get("plugin")
             else "Смотрю плагины звука"),
        Tool("apply_audio_plugins", "Эффекты VST",
             "Звук через цепочку VST3/встроенных эффектов → НОВЫЙ файл библиотеки (исходник цел). asset_id — файл; "
             "или layer + clip_id — слой-звук клипа: считается с его исходника, слой играет результат, в props.vst "
             "— исходник, цепочка; bypass true/false без chain — вернуть исходник / снова результат. chain — шаги "
             "[{plugin, params} | {preset}] или имя пресета («робот»). tail — секунды хвоста ревербу. Бесплатно, "
             "локально. / Process audio through a VST3 effect chain into a new asset (original kept).",
             _obj({"asset_id": {"type": ["integer", "string"]}, "layer": {"type": "string"},
                   "clip_id": {"type": "integer"}, "chain": {"type": ["array", "string"], "items": _STEP},
                   "tail": {"type": "number", "minimum": 0, "maximum": P.MAX_TAIL_SEC},
                   "bypass": {"type": "boolean"}, "label": {"type": "string", "maxLength": 120}}),
             h_apply_audio_plugins, mutating=True, scope="global", cost=("cpu",),
             label=lambda a: f"Обрабатываю звук: {a.get('chain') if isinstance(a.get('chain'), str) else 'цепочка'}"),
        Tool("render_notes", "Ноты → звук",
             "Сочинить кусок музыки: ноты на инструменте → файл библиотеки. preset — surge-bass, surge-808, surge-pad, "
             "surge-lead, surge-pluck, surge-keys, surge-organ, surge-arp (аккорды → арпеджио), dexed-epiano "
             "(DX7 E.PIANO 1), dexed-fm, drums (36 бочка, 38 малый, 39 хлопок, 42 хэт, 46 открытый) или "
             "plugin (vst3-инструмент) + params. notes [{pitch, start, dur, vel}] в долях или grid "
             "[{pitch, steps: [0…15]}] — шестнадцатые одного такта, повторяется bars раз. tempo (120). С clip_id и "
             "at — слоем-дорожкой в клип. Бесплатно, локально. / Render notes on a synth (Surge XT, Dexed) or drums "
             "into an audio asset; optionally place it in the clip.",
             _obj({"preset": {"type": "string"}, "plugin": {"type": "string"}, "params": {"type": "object"},
                   "notes": {"type": "array", "items": _NOTE, "maxItems": P.MAX_NOTES},
                   "grid": {"type": "array", "items": {"type": "object"}},
                   "tempo": {"type": "number", "minimum": 30, "maximum": 300},
                   "bars": {"type": "integer", "minimum": 1, "maximum": MAX_BARS},
                   "length": {"type": "number", "description": "длина в долях (нет — bars×4 или по нотам)"},
                   "tail": {"type": "number", "minimum": 0, "maximum": P.MAX_TAIL_SEC},
                   "label": {"type": "string", "maxLength": 120}, "clip_id": {"type": "integer"},
                   "at": {"type": "number", "minimum": 0, "description": "секунда клипа для слоя"}}),
             h_render_notes, mutating=True, scope="global", cost=("cpu",),
             label=lambda a: f"Играю ноты: {a.get('preset') or a.get('plugin') or 'инструмент'}"),
        Tool("render_song", "Музыка (несколько дорожек)",
             "Песня из нескольких дорожек → один звук (файл библиотеки), песня хранится в props.vst.song слоя и "
             "открывается в редакторе «Музыка». song: {tempo, bars (длина, 4/4), tracks: [{name, preset (как у "
             "render_notes) | plugin + params, chain (эффекты, как у apply_audio_plugins), volume 0…2, pan −1…1, "
             "mute, solo, notes [{pitch, start, dur, vel}] в долях, automation [{target: instrument | fx:<номер "
             "шага>, param, points [{beat, value}]}] — ручка меняется линейно между точками, samples (барабаны) "
             "{\"36\": \"sfx:пак/файл\" | asset_id} — свой звук строке}]}. С clip_id и at — новым слоем; "
             "с layer — заменить песню слоя (song можно не передавать — пересчитать его песню). Бесплатно, "
             "локально. / Render a multi-track song (instruments, effects, knob automation, drum samples) into one "
             "audio asset; optionally place or replace it in the clip.",
             _obj({"song": {"type": "object"}, "clip_id": {"type": "integer"}, "layer": {"type": "string"},
                   "at": {"type": "number", "minimum": 0, "description": "секунда клипа для нового слоя"},
                   "label": {"type": "string", "maxLength": 120}}),
             h_render_song, mutating=True, scope="global", cost=("cpu",),
             label=lambda a: "Свожу музыку"),
    ]
