"""Ведущая: 3D-героиня магазина vtubika говорит голосом клипа или файла → видео с прозрачностью в «Файлы для монтажа».

Сервис считает игру (рот по звуку — app/presenter_lipsync.py, жесты, эмоции, наклоны — app/presenter_cues.py) и ставит
задание рода ``presenter`` в очередь рендера (app/render_queue.py). Кадры рисует Blender на компьютере с моделью
(tools/presenter, воркер — главный ПК или ноут), назад приходит WebM VP9 с альфой; ``collect`` кладёт его в файлы
проекта. Звук на компьютер не уходит — только кривые рта и список движений.

* ``create`` — по клипу (``clip_id``: речь клипа или холста на шкале клипа) или по файлу со звуком (``asset_id``).
  Слова: субтитры клипа → свой текст (``text``) на времени распознанной речи → распознавание (локальный Whisper).
* Та же речь с той же игрой второй раз не рисуется: ``key`` — хэш задания.
* ``view`` — статус; когда готово — ``asset_id`` и ``layers``: готовые слои ``video`` на нужном месте и времени.
  У клипа с вырезами слоёв несколько (по одному на оставшийся кусок) — иначе после выреза рот отстаёт от голоса.
* Из файла голос вшит в видео (слой с ``audio: true`` звучит сам); из клипа — немое: голос в клипе уже есть.

HTTP — ``build_presenter_router``; инструменты агента — app/presenter_tools.py. Подробно — docs/presenter.md.
"""

# Без ``from __future__ import annotations``: FastAPI должен видеть ``auth_dep`` объектом, а не строкой.
import hashlib
import json
import logging
import shutil
import threading
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from app import presenter_cues as C
from app import render_queue as RQ

_log = logging.getLogger(__name__)

KIND = "presenter"
MODEL = "vtubika-v5"  # одобренная модель и игра; сменится сцена — сменить и метку, старые готовые ролики не подойдут
RATE = 16000
MIN_SEC, MAX_SEC = 0.6, 300.0
# Ширина слоя по формату клипа (в px опорного кадра) и где стоит: внизу по центру, у 16:9 — в правом нижнем углу.
LAYER_W = {"9:16": 1080, "4:5": 1000, "1:1": 860, "16:9": 860}
_COLLECT = threading.Lock()


class PresenterError(ValueError):
    """Нечего озвучивать, нет слов, не то задание."""


# --------------------------------------------------------------------------- голос и слова


def _wav(args: list[str]) -> Any:
    """ffmpeg → моно 16 кГц float32."""
    from app.audio_map import _pcm_f32
    from app.render import _run_ffmpeg

    out = Path(args[-1])
    try:
        _run_ffmpeg(args, timeout=600)
        return _pcm_f32(out)
    finally:
        out.unlink(missing_ok=True)


def _tmp_wav() -> Path:
    from app.settings import settings

    folder = Path(settings.tmp_dir)
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"presenter-{uuid4().hex[:12]}.wav"


def clip_voice(store: Any, plan: dict) -> Any:
    """Речь клипа на шкале клипа (как время слоёв): куски на своих местах, со своей скоростью; кусок задом наперёд —
    тишина (говорить под него нечего)."""
    import numpy as np

    from app.audio_edit import plan_source_ops
    from app.canvas_audio import clip_audio_input
    from app.clip_subtitles import build_clip_audio_args
    from app.piece_speed import is_reversed, seg_speed
    from app.timebase import ClipClock

    segments = plan.get("segments") or []
    if not segments:
        raise PresenterError("у клипа нет кусков")
    source = store.get_source(int(plan["source_id"]))
    clock = ClipClock.for_plan(plan)
    spans = [(float(s["start_sec"]), float(s["end_sec"])) for s in segments]
    with clip_audio_input(store, plan, source, "speech") as (path, tracks, canvas):
        raw = _wav(build_clip_audio_args(path, spans, _tmp_wav(), tracks, [] if canvas else plan_source_ops(plan, source)))
    out = np.zeros(round(clock.clip_duration * RATE) + 1, np.float32)
    cursor = 0.0
    for seg, (a, b), start in zip(segments, spans, clock.clip_starts):
        piece = raw[round(cursor * RATE):round((cursor + b - a) * RATE)]
        cursor += b - a
        if is_reversed(seg) or not len(piece):
            continue
        speed = seg_speed(seg)
        if speed != 1.0:
            at = np.arange(int(len(piece) / speed)) * speed
            piece = np.interp(at, np.arange(len(piece)), piece).astype(np.float32)
        k = round(start * RATE)
        room = out[k:k + len(piece)]
        room += piece[:len(room)]
    return out


def _clip_words(store: Any, plan: dict) -> list[dict]:
    """Слова субтитров клипа → шкала клипа (хранятся «куски подряд», без наплывов переходов)."""
    from app.timebase import ClipClock

    clock = ClipClock.for_plan(plan)
    return [{"word": w.get("word"), "start": clock.plain_to_clip(float(w["start"])), "end": clock.plain_to_clip(float(w["end"]))}
            for w in (store.get_clip_plan_subtitles(int(plan["id"])) or {}).get("words") or []
            if w.get("start") is not None and w.get("end") is not None]


def _heard(x: Any) -> list[dict]:
    """Распознать речь (локальный Whisper, app/explainer_gen.transcribe_words)."""
    import wave

    import numpy as np

    from app import explainer_gen

    path = _tmp_wav()
    try:
        with wave.open(str(path), "wb") as fh:
            fh.setnchannels(1)
            fh.setsampwidth(2)
            fh.setframerate(RATE)
            fh.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
        return explainer_gen.transcribe_words(path)
    except Exception as exc:  # noqa: BLE001 - причину — тому, кто позвал
        raise PresenterError(f"речь не распозналась ({type(exc).__name__}: {str(exc)[:160]}) — дай words "
                             "[{word, start, end}] или сделай субтитры клипа") from exc
    finally:
        path.unlink(missing_ok=True)


def voice_words(x: Any, words: Any, text: str, ready: list[dict]) -> tuple[list[dict], str]:
    """→ (слова со временем, откуда). Свои ``words`` → свой ``text`` на времени речи → готовые (субтитры) → Whisper."""
    total = len(x) / RATE
    if words not in (None, ""):
        if not isinstance(words, list):
            raise PresenterError("words — список {word, start, end}, секунды голоса")
        given = C.clean_words(words, total)
        if not given:
            raise PresenterError("в words ни одного слова с временем внутри голоса")
        return given, "words"
    text = str(text or "").strip()
    have = C.clean_words(ready, total)
    if have and not text:
        return have, "субтитры клипа"
    heard = have or C.clean_words(_heard(x), total)
    if text:
        from app.explainer_gen_words import script_words

        if not heard:
            raise PresenterError("в звуке не слышно речи — text не на что положить")
        return C.clean_words(script_words(text, heard), total), "text на времени речи"
    if not heard:
        raise PresenterError("в звуке не слышно речи")
    return heard, "распознано"


# --------------------------------------------------------------------------- задание


def _range(total: float, start: Any, end: Any) -> tuple[float, float]:
    try:
        a = max(0.0, float(start or 0.0))
        b = min(total, float(end)) if end not in (None, "") else total
    except (TypeError, ValueError) as exc:
        raise PresenterError("start и end — секунды") from exc
    if b - a < MIN_SEC:
        raise PresenterError(f"голоса меньше {MIN_SEC:g} с (длина звука {total:.2f} с, взято {a:.2f}–{b:.2f})")
    if b - a > MAX_SEC:
        raise PresenterError(f"{b - a:.0f} с — больше {MAX_SEC:.0f} с за раз: дели на части start/end")
    return a, b


def create(store: Any, *, clip_id: int | None = None, asset_id: int | None = None, start: Any = None, end: Any = None,
           at: Any = None, words: Any = None, text: str = "", gestures: Any = "auto", emotions: Any = "auto",
           framing: str = C.DEFAULT_FRAMING, label: str = "", project_id: int | None = None) -> dict:
    """Посчитать игру и поставить рендер. ``start``/``end`` — секунды клипа или файла; ``at`` — где в клипе звучит
    файл (для слоя). Времена ``words``, жестов и эмоций — от начала взятого голоса. → ``view``."""
    from app.presenter_lipsync import lips as mouth

    if asset_id not in (None, "", 0):
        asset = store.get_montage_asset(int(asset_id))
        path = Path(str(asset.get("file_path") or ""))
        if not path.is_file() or not (asset.get("kind") == "audio" or asset.get("has_audio")):
            raise PresenterError(f"у файла {asset_id} нет звука")
        voice = _wav(["ffmpeg", "-y", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(RATE), str(_tmp_wav())])
        ready: list[dict] = []
        project = project_id if project_id is not None else asset.get("project_id")
        what = str(asset.get("label") or f"файл {asset_id}")
    elif clip_id not in (None, "", 0):
        from app.asset_scope import clip_project

        plan = store.get_clip_plan(int(clip_id))
        voice, ready = clip_voice(store, plan), _clip_words(store, plan)
        project = clip_project(store, int(clip_id))
        what = str(plan.get("title") or f"клип {clip_id}")
    else:
        raise PresenterError("чей голос: clip_id (речь клипа) или asset_id (файл со звуком)")
    a, b = _range(len(voice) / RATE, start, end)
    voice = voice[round(a * RATE):round(b * RATE)]
    total = len(voice) / RATE
    ready = [{**w, "start": w["start"] - a, "end": w["end"] - a} for w in ready if w["end"] > a and w["start"] < b]
    said, origin = voice_words(voice, words, text, ready)
    n = C.frames(total)
    lips, talk = mouth(voice, RATE, [(p["a"], p["b"], p["say"]) for p in C.phrases(said)], n)
    cues = C.build(said, total, lips, talk, framing=framing, gestures=gestures, emotions=emotions)
    payload = {"model": MODEL, "cues": cues, "frames": n, "fps": C.FPS, "step": C.STEP,
               "target": {"clip_id": int(clip_id) if clip_id else None, "asset_id": int(asset_id) if asset_id else None,
                          "start": round(a, 3), "end": round(b, 3), "at": float(at) if at not in (None, "") else None,
                          "project_id": project, "label": (label or f"Ведущая: {what}")[:120]}}
    key = "presenter:" + hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:24]
    have = RQ.find(store, key)
    if have and have["status"] == "done" and _asset_of(store, have):
        return {**view(store, have["id"]), "words_from": origin, "reused": True}
    job = RQ.enqueue(store, payload, key=key, kind=KIND, title=payload["target"]["label"])
    return {**view(store, int(job["id"])), "words_from": origin}


# --------------------------------------------------------------------------- результат


def _asset_of(store: Any, job: dict) -> dict | None:
    try:
        asset = store.get_montage_asset(int((job.get("result") or {}).get("asset_id") or 0))
    except (KeyError, TypeError, ValueError):
        return None
    return asset if Path(str(asset.get("file_path") or "")).is_file() else None


def collect(store: Any) -> int:
    """Готовые рендеры → файлы для монтажа. Зовут подписка очереди и ``view``; второй раз тот же не берётся."""
    done = 0
    with _COLLECT:
        rows = store.db.query_all("SELECT id FROM render3d_jobs WHERE kind = ? AND status = 'done' ORDER BY id DESC LIMIT 50",
                                  (KIND,))
        for row in rows:
            job = RQ.get(store, int(row["id"]), payload=True)
            src = RQ.result_file(job)
            if src is None or (job["result"] or {}).get("asset_id") or (job["result"] or {}).get("collect_error"):
                continue
            try:
                extra = {"asset_id": _register(store, job, src)}
                done += 1
            except Exception as exc:  # noqa: BLE001 - один битый результат не держит остальные
                _log.warning("presenter job %s: %s", job["id"], exc)
                extra = {"collect_error": f"{type(exc).__name__}: {str(exc)[:300]}"}
            store.db.execute("UPDATE render3d_jobs SET result_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                             (json.dumps({**(job["result"] or {}), **extra}, ensure_ascii=False), int(job["id"])))
    return done


def _register(store: Any, job: dict, src: Path) -> int:
    from app.anim_frames import alpha_decoder_of
    from app.montage_assets import assets_dir, probe_asset

    target = job["payload"]["target"]
    if not alpha_decoder_of(src):
        raise PresenterError("воркер прислал видео без прозрачности")
    dest = assets_dir() / f"{uuid4().hex}-presenter.webm"
    if target.get("asset_id"):
        _mux_voice(store, target, src, dest)
        src.unlink(missing_ok=True)
    else:
        shutil.move(str(src), dest)
    project = target.get("project_id")
    if project is not None and not store.db.query_one("SELECT id FROM projects WHERE id = ?", (int(project),)):
        project = None  # проект удалили, пока рисовалось
    asset = store.create_montage_asset(
        kind="video", label=target["label"], tags="presenter,ведущая,vtubika,3d,альфа",
        description=f"3D-ведущая vtubika говорит {target['end'] - target['start']:.1f} с, фон прозрачный "
                    f"(рендер #{job['id']})",
        file_path=str(dest), original_filename=dest.name, mime_type="video/webm", size_bytes=dest.stat().st_size,
        project_id=project, **probe_asset(dest))
    return int(asset["id"])


def _mux_voice(store: Any, target: dict, src: Path, dest: Path) -> None:
    from app.render import _run_ffmpeg

    voice = Path(store.get_montage_asset(int(target["asset_id"]))["file_path"])
    length = target["end"] - target["start"]
    _run_ffmpeg(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-ss", f"{target['start']:.3f}", "-t", f"{length:.3f}",
                 "-i", str(voice), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "libopus", "-b:a", "128k",
                 "-ar", "48000", str(dest)], timeout=600)


def layers(store: Any, target: dict, asset: dict) -> list[dict]:
    """Готовые слои для ``add_layers``: размер и место по формату клипа, время — под его голос."""
    from app.formats import ref_size, settings_layers_format, settings_render_format

    plan = store.get_clip_plan(int(target["clip_id"])) if target.get("clip_id") else None
    render = (plan or {}).get("render_settings") or {}
    # Слои клипа размечены в layers_format (у вертикали и у новых клипов он же формат вывода).
    fmt = settings_layers_format(render) if render.get("layers_format") else settings_render_format(render)
    frame_w, frame_h = ref_size(fmt)
    w = LAYER_W.get(fmt, 860)
    ratio = (asset.get("height") or 1000) / (asset.get("width") or 1300)
    x = 1 - w / 2 / frame_w if fmt == "16:9" else 0.5
    y = 1 - w * ratio / 2 / frame_h
    length = target["end"] - target["start"]
    own_voice = bool(target.get("asset_id"))
    first = float(target.get("at") or 0.0) if own_voice else target["start"]
    spans = [(first, first + length)]
    if plan and render.get("cuts"):
        spans = _kept(plan, *spans[0])
    out = []
    for a, b in spans:
        props = {"asset_id": int(asset["id"]), "w": w, **({"audio": True} if own_voice else {}),
                 **({"from": round(a - first, 3)} if a - first > 0.001 else {})}
        out.append({"type": "video", "start": round(a, 3), "end": round(b, 3), "x": round(x, 4), "y": round(y, 4),
                    "props": props})
    return out


def _kept(plan: dict, a: float, b: float) -> list[tuple[float, float]]:
    """Что останется от ``a…b`` после вырезов клипа (шкала клипа)."""
    from app.cuts_map import normalize_cuts
    from app.timebase import ClipClock

    clock = ClipClock.for_plan(plan)
    out, cursor = [], a
    for cut in normalize_cuts((plan.get("render_settings") or {}).get("cuts")):
        x, y = clock.plain_to_clip(cut["start"]), clock.plain_to_clip(cut["end"])
        if y <= cursor or x >= b:
            continue
        if x - cursor > 0.1:
            out.append((cursor, x))
        cursor = max(cursor, y)
    if b - cursor > 0.1:
        out.append((cursor, b))
    return out


def view(store: Any, job_id: int) -> dict:
    """Статус задания; готовое — с ``asset_id`` и ``layers``."""
    job = RQ.get(store, int(job_id), payload=True)
    if job["kind"] != KIND:
        raise KeyError(f"задания ведущей {job_id} нет")
    if job["status"] == "done" and not (job["result"] or {}).get("asset_id"):
        collect(store)
        job = RQ.get(store, int(job_id), payload=True)
    target, cues = job["payload"]["target"], job["payload"]["cues"]
    out = {"job_id": int(job["id"]), "status": job["status"], "progress": job["progress"], "clip_id": target["clip_id"],
           "project_id": target["project_id"], "duration_sec": cues["total"], "size": cues["size"], "label": target["label"],
           "gestures": cues["gestures"], "emotions": cues["emotions"]}
    if job["status"] == "done":
        asset = _asset_of(store, job)
        if asset:
            return {**out, "asset_id": int(asset["id"]), "has_audio": bool(asset.get("has_audio")),
                    "layers": layers(store, target, asset)}
        why = (job["result"] or {}).get("collect_error") or "файл удалён — закажи рендер заново"
        return {**out, "status": "failed", "error": why}
    label, note = RQ.wait_label(store, job)
    return {**out, "status_label": label, **({"error": note} if job["status"] == "failed" else {"note": note})}


def list_jobs(store: Any, project_id: int | None = None, clip_id: int | None = None, limit: int = 10) -> list[dict]:
    where, params = "kind = ?", [KIND]
    for name, value in (("project_id", project_id), ("clip_id", clip_id)):
        if value is not None:
            where += f" AND json_extract(payload_json, '$.target.{name}') = ?"
            params.append(int(value))
    rows = store.db.query_all(f"SELECT id FROM render3d_jobs WHERE {where} ORDER BY id DESC LIMIT ?",
                              (*params, max(1, min(50, int(limit)))))
    return [{k: v for k, v in view(store, int(row["id"])).items() if k not in ("gestures", "emotions", "layers")}
            for row in rows]


# --------------------------------------------------------------------------- HTTP


def build_presenter_router(auth_dep: Any, get_store: Callable[[], Any]):
    """``POST /api/presenter`` — заказать, ``GET /api/presenter/{id}`` — статус, ``GET /api/presenter`` — список."""
    from fastapi import APIRouter, Body, HTTPException

    router = APIRouter(tags=["Presenter"])
    fields = ("clip_id", "asset_id", "start", "end", "at", "words", "text", "gestures", "emotions", "framing", "label",
              "project_id")

    def call(fn: Callable, *args: Any, **kwargs: Any) -> Any:
        try:
            return fn(get_store(), *args, **kwargs)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/presenter", summary="Ведущая: заказать рендер по голосу клипа или файла")
    def api_create(_auth: auth_dep, payload: dict = Body(...)) -> dict:
        return call(create, **{k: payload[k] for k in fields if payload.get(k) is not None})

    @router.get("/api/presenter", summary="Ведущая: задания")
    def api_list(_auth: auth_dep, project_id: int | None = None, clip_id: int | None = None, limit: int = 10) -> dict:
        return {"jobs": call(list_jobs, project_id, clip_id, limit)}

    @router.get("/api/presenter/{job_id}", summary="Ведущая: статус, готовый файл и слои")
    def api_get(job_id: int, _auth: auth_dep) -> dict:
        return call(view, job_id)

    return router
