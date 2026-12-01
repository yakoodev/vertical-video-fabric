"""Инструменты модуля «Медиа-инструменты» (app/modules.py): локальные модели вместо ручной работы.

* ``slowmo`` — плавное слоу куска (RIFE дорисовывает кадры, app/media_slowmo.py) → видео в «Файлы для монтажа»;
  прямо в клипе то же даёт ``set_segment_speed(..., smooth: true)``.
* ``cutout`` — вырезать фон без зелёнки (BiRefNet, app/media_cutout.py): картинка → PNG с прозрачностью, короткое
  видео → WebM с альфой; результат — новый файл библиотеки.
* ``erase_region`` — стереть надпись или логотип со стоп-кадра или обложки (LaMa, app/media_erase.py).
* ``media_job_status`` — модели (есть ли, лицензия) и долгие задачи, ушедшие в фон.

Модели грузятся на время задачи по одной и выгружаются (app/media_models.py). Задача дольше ``SYNC_LIMIT_SEC`` по
оценке (или ``background: true``) уходит в фон: ответ — ``job_id``, результат — ``media_job_status(job_id)``.
"""

from __future__ import annotations

import base64
import binascii
import io
import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from app.tool_core import ASSET_OWNER_PARAMS, ImageResult, Tool, ToolContext, ToolError, _assets_project, _num, _obj, \
    _short, clip_timeline

_log = logging.getLogger(__name__)

SYNC_LIMIT_SEC = 240.0
MAX_JOBS_KEPT = 40
MAX_BASE64_BYTES = 12 * 1024 * 1024
PREVIEW_SIDE = 768
_JOBS: dict[str, dict] = {}
_JOBS_LOCK = threading.Lock()


# --------------------------------------------------------------------------- #
# Входы: файл библиотеки, источник, клип, base64
# --------------------------------------------------------------------------- #


def _asset(ctx: ToolContext, args: dict, kinds: tuple[str, ...], what: str = "asset_id") -> dict:
    from app.asset_scope import allowed, refusal

    asset_id = args.get(what)
    try:
        asset = ctx.store.get_montage_asset(int(asset_id))
    except (KeyError, TypeError, ValueError) as exc:
        raise ToolError(f"{what}: файла для монтажа {asset_id!r} нет — list_assets") from exc
    project_id = _assets_project(ctx, args)
    if not ctx.trusted_assets and not allowed(asset, project_id):
        raise ToolError(refusal(ctx.store, asset, project_id))
    if asset.get("kind") not in kinds:
        raise ToolError(f"{what}: нужен файл вида {'/'.join(kinds)}, а {asset_id} — {asset.get('kind')}")
    if not Path(str(asset.get("file_path") or "")).is_file():
        raise ToolError(f"{what}: у файла {asset_id} нет данных на диске")
    return asset


def _source(ctx: ToolContext, source_id: Any) -> dict:
    try:
        source = ctx.store.get_source(int(source_id))
    except (KeyError, TypeError, ValueError) as exc:
        raise ToolError(f"источника {source_id!r} нет — list_projects") from exc
    if not Path(str(source.get("local_path") or "")).is_file():
        raise ToolError("у источника нет файла видео")
    return source


def _clip_range(ctx: ToolContext, plan_id: int, start: float, end: float) -> tuple[dict, float, float, dict]:
    """Секунды клипа (шкала clip, как у слоёв) → источник и секунды записи внутри ОДНОГО куска."""
    from app.piece_speed import is_reversed, to_source

    tl = clip_timeline(ctx.store, plan_id)
    segments = tl["plan"].get("segments") or []
    piece = next((p for p in tl["pieces"] if p["clip_start"] - 1e-6 <= start < p["clip_end"]), None)
    if piece is None:
        raise ToolError(f"секунды {start:.2f} нет в клипе (длина {tl['duration']:.1f} с)")
    seg = segments[piece["index"]]
    if is_reversed(seg):
        raise ToolError(f"кусок {piece['index']} идёт задом наперёд — слоу делается с прямого куска")
    stop = min(end, piece["clip_end"])
    a, b = to_source(seg, start - piece["clip_start"]), to_source(seg, stop - piece["clip_start"])
    source = _source(ctx, tl["plan"]["source_id"])
    note = {"piece": piece["index"], "clip_start": round(start, 3), "clip_end": round(stop, 3)}
    if end > piece["clip_end"] + 1e-6:
        note["warning"] = f"end за концом куска {piece['index']} — взял до {piece['clip_end']:.2f} с"
    return source, min(a, b), max(a, b), note


def _decode_image(raw: Any) -> Any:
    import numpy as np
    from PIL import Image, ImageOps, UnidentifiedImageError

    text = str(raw or "")
    if text.startswith("data:") and "," in text[:100]:
        text = text.split(",", 1)[1]
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ToolError("image_base64 — не base64") from exc
    if not data or len(data) > MAX_BASE64_BYTES:
        raise ToolError("image_base64: пусто или больше 12 МБ")
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.seek(0)
            return np.asarray(ImageOps.exif_transpose(img).convert("RGB"), np.uint8).copy()
    except (OSError, UnidentifiedImageError) as exc:
        raise ToolError("image_base64 — не картинка") from exc


def _source_frame(source: dict, t: float) -> Any:
    import subprocess

    import numpy as np
    from PIL import Image

    proc = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(source["local_path"]),
                           "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
                          capture_output=True, timeout=120, check=False)
    if proc.returncode != 0 or not proc.stdout:
        raise ToolError(f"кадр {t:.2f} с источника не прочитался")
    with Image.open(io.BytesIO(proc.stdout)) as img:
        return np.asarray(img.convert("RGB"), np.uint8).copy()


def _owner_project(ctx: ToolContext, args: dict, fallback: Any = None) -> int | None:
    project = _assets_project(ctx, args)
    return project if project is not None else (int(fallback) if fallback not in (None, "") else None)


# --------------------------------------------------------------------------- #
# Новые файлы библиотеки и превью
# --------------------------------------------------------------------------- #


def _save_png(rgba_or_rgb: Any, stem: str) -> Path:
    from PIL import Image

    from app.montage_assets import assets_dir

    mode = "RGBA" if rgba_or_rgb.shape[2] == 4 else "RGB"
    dest = assets_dir() / f"{uuid4().hex}-{stem}.png"
    Image.fromarray(rgba_or_rgb, mode).save(dest, optimize=True)
    return dest


def _register(ctx: ToolContext, dest: Path, *, kind: str, label: str, description: str, tags: str, mime: str,
              project_id: int | None) -> dict:
    from app.montage_assets import probe_asset

    meta = probe_asset(dest)
    if kind == "image":
        from PIL import Image

        with Image.open(dest) as img:
            meta.update(width=img.width, height=img.height, duration_sec=0.0, has_audio=False)
    return ctx.store.create_montage_asset(kind=kind, label=label[:120], description=description[:500],
                                          tags=tags[:200], file_path=str(dest), original_filename=dest.name,
                                          mime_type=mime, size_bytes=dest.stat().st_size, project_id=project_id,
                                          **meta)


def _preview(image: Any) -> bytes:
    """Превью для модели: прозрачное — на шахматке (видно край маски), ≤ PREVIEW_SIDE."""
    import numpy as np
    from PIL import Image

    pic = Image.fromarray(image, "RGBA" if image.shape[2] == 4 else "RGB")
    pic.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE))
    if pic.mode == "RGBA":
        w, h = pic.size
        yy, xx = np.mgrid[0:h, 0:w]
        board = np.where(((xx // 16 + yy // 16) % 2)[..., None] == 0, 200, 140).astype(np.uint8).repeat(3, axis=2)
        base = Image.fromarray(board, "RGB")
        base.paste(pic, (0, 0), pic)
        pic = base
    buf = io.BytesIO()
    pic.convert("RGB").save(buf, "JPEG", quality=85)
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# Долгие задачи в фоне
# --------------------------------------------------------------------------- #


def _job_view(job: dict) -> dict:
    return {k: v for k, v in job.items() if k not in ("thread",)}


def _start_job(kind: str, label: str, eta: float, work: Callable[[], dict]) -> dict:
    job_id = uuid4().hex[:10]
    job = {"job_id": job_id, "kind": kind, "label": label, "status": "running", "started": time.time(),
           "eta_sec": round(eta)}

    def run() -> None:
        try:
            result = work()
            job.update(status="done", result=result)
        except Exception as exc:  # noqa: BLE001 - фоновая задача сообщает ошибку статусом
            _log.warning("media job %s (%s) failed: %s", job_id, kind, str(exc)[:300])
            job.update(status="error", error=str(exc)[:500])
        job["finished"] = time.time()

    with _JOBS_LOCK:
        _JOBS[job_id] = job
        for old in sorted(_JOBS, key=lambda k: _JOBS[k]["started"])[:-MAX_JOBS_KEPT]:
            if _JOBS[old]["status"] != "running":
                _JOBS.pop(old, None)
    threading.Thread(target=run, name=f"media-{kind}-{job_id}", daemon=True).start()
    return {"ok": True, "job_id": job_id, "status": "running", "eta_sec": round(eta),
            "note": f"{label}: долго (≈ {max(1, round(eta / 60))} мин на CPU) — идёт в фоне; результат — "
                    f"media_job_status(job_id: \"{job_id}\")"}


def _run(kind: str, label: str, eta: float, background: bool, work: Callable[[], Any]) -> Any:
    from app.media_models import MediaModelError

    if background or eta > SYNC_LIMIT_SEC:
        return _start_job(kind, label, eta, work)
    try:
        return work()
    except MediaModelError as exc:
        raise ToolError(str(exc)) from exc


# --------------------------------------------------------------------------- #
# slowmo
# --------------------------------------------------------------------------- #


def h_slowmo(ctx: ToolContext, args: dict) -> dict:
    from app.media_slowmo import AUDIO_MODES, FACTORS, MAX_SIDE, SlowmoError, estimate, out_size, probe_video, \
        run_interpolation

    factor = int(_num(args.get("factor"), 2) or 2)
    if factor not in FACTORS:
        raise ToolError(f"factor — {', '.join(map(str, FACTORS))} (во сколько раз медленнее)")
    audio = str(args.get("audio") or "stretch")
    if audio not in AUDIO_MODES:
        raise ToolError(f"audio — {', '.join(AUDIO_MODES)}")
    start = _num(args.get("start"), None)
    end = _num(args.get("end"), None)
    note: dict = {}
    fallback_project = None
    if args.get("asset_id") not in (None, ""):
        asset = _asset(ctx, args, ("video",))
        src = Path(asset["file_path"])
        start = start or 0.0
        end = end if end is not None else float(asset.get("duration_sec") or 0) or start + 4.0
        what = f"файл {asset['id']}"
        fallback_project = asset.get("project_id")
    elif args.get("source_id") not in (None, ""):
        if start is None or end is None:
            raise ToolError("с source_id нужны start и end — секунды записи")
        source = _source(ctx, args["source_id"])
        src, what, fallback_project = Path(source["local_path"]), f"источник {source['id']}", source.get("project_id")
    else:
        plan_id = ctx.clip_plan_id if ctx.clip_plan_id is not None else args.get("clip_id")
        if plan_id in (None, ""):
            raise ToolError("что замедлять: asset_id (видео библиотеки), source_id + start/end или clip_id + start/end")
        if start is None or end is None:
            raise ToolError("с клипом нужны start и end — секунды клипа (шкала clip, как у слоёв)")
        source, start, end, note = _clip_range(ctx, int(plan_id), start, end)
        src, what, fallback_project = Path(source["local_path"]), f"клип {plan_id}", source.get("project_id")
    if end <= start:
        raise ToolError("end должен быть больше start")
    try:
        info = probe_video(src)
    except (OSError, SlowmoError) as exc:
        raise ToolError(f"видео не читается: {str(exc)[:160]}") from exc
    out_fps = _num(args.get("fps"), None)
    out_fps = min(60.0, max(12.0, out_fps)) if out_fps else min(60.0, info["fps"])
    size = out_size(info["width"], info["height"], MAX_SIDE)
    plan = estimate(int(round((end - start) * info["fps"])), factor, *size)
    label = str(args.get("label") or f"Плавное слоу ×{factor}: {what} {start:.1f}–{end:.1f} с")
    project_id = _owner_project(ctx, args, fallback_project)

    def work() -> dict:
        from app.montage_assets import assets_dir

        dest = assets_dir() / f"{uuid4().hex}-slowmo-x{factor}.mp4"
        res = run_interpolation(src, start, end, factor, dest, audio=audio, out_fps=out_fps, label=label)
        asset = _register(ctx, dest, kind="video", label=label, mime="video/mp4", project_id=project_id,
                          description=(f"slowmo: RIFE v4.26 (MIT) дорисовал {res['drawn']} кадров, ×{factor}, "
                                       f"звук {audio}; из {what} {start:.2f}–{end:.2f} с"),
                          tags=f"slowmo,rife,x{factor}")
        out = {"ok": True, "asset_id": asset["id"], "label": asset["label"], "duration_sec": asset.get("duration_sec"),
               "width": res["width"], "height": res["height"], "factor": factor, "fps": out_fps, "audio": audio,
               "drawn_frames": res["drawn"], "scene_cuts": res["scene_cuts"], "seconds": res["seconds"],
               "layer": {"type": "video", "props": {"asset_id": asset["id"], "audio": audio != "mute"}},
               "next": "поставь слоем video (add_layers) или вставкой add_insert; замедлить кусок прямо в клипе — "
                       f"set_segment_speed(piece, speed: {1 / factor:g}, smooth: true)"}
        if res["scene_cuts"]:
            out["warnings"] = [f"в куске {res['scene_cuts']} склейк(и) — там кадры повторены, не дорисованы"]
        return {**out, **note}

    return _run("slowmo", label, plan["cpu_sec"], bool(args.get("background")), work)


# --------------------------------------------------------------------------- #
# cutout
# --------------------------------------------------------------------------- #


def h_cutout(ctx: ToolContext, args: dict) -> Any:
    from app.media_cutout import MAX_VIDEO_SEC, cutout_image, cutout_video, load_rgb, open_matter

    rgb = None
    video: tuple[Path, float, float | None] | None = None
    what, fallback_project = "картинка", None
    if args.get("asset_id") not in (None, ""):
        asset = _asset(ctx, args, ("image", "gif", "video"))
        what, fallback_project = f"файл {asset['id']}", asset.get("project_id")
        if asset["kind"] == "video":
            start = _num(args.get("start"), 0.0) or 0.0
            video = (Path(asset["file_path"]), start, _num(args.get("end"), None))
        else:
            rgb = load_rgb(Path(asset["file_path"]))
    elif args.get("image_base64"):
        rgb = _decode_image(args["image_base64"])
    elif args.get("source_id") not in (None, ""):
        source = _source(ctx, args["source_id"])
        what, fallback_project = f"источник {source['id']}", source.get("project_id")
        if args.get("t") is not None:
            rgb = _source_frame(source, float(_num(args.get("t"), 0.0) or 0.0))
            what += f" кадр {float(args['t']):.2f} с"
        else:
            start, end = _num(args.get("start"), None), _num(args.get("end"), None)
            if start is None or end is None:
                raise ToolError("с source_id: t — кадр в картинку, или start/end — кусок видео")
            video = (Path(source["local_path"]), start, end)
    else:
        raise ToolError("что вырезать: asset_id (картинка/гифка/видео), image_base64 или source_id (+ t или start/end)")
    project_id = _owner_project(ctx, args, fallback_project)
    label = str(args.get("label") or f"Без фона: {what}")

    if video is not None:
        src, start, end = video
        from app.media_slowmo import probe_video

        try:
            info = probe_video(src)
        except Exception as exc:  # noqa: BLE001
            raise ToolError(f"видео не читается: {str(exc)[:160]}") from exc
        length = (end if end is not None else min(info["duration"], start + MAX_VIDEO_SEC)) - start
        eta = length * min(30.0, info["fps"]) * 1.4

        def work_video() -> dict:
            from app.montage_assets import assets_dir

            stem = uuid4().hex
            dest = assets_dir() / f"{stem}-cutout.webm"
            png_dir = assets_dir() / f"{stem}-cutout-png" if args.get("png_sequence") else None
            res = cutout_video(src, dest, start=start, end=start + length, audio=args.get("audio", True) is not False,
                               label=label, png_dir=png_dir)
            asset = _register(ctx, dest, kind="video", label=label, mime="video/webm", project_id=project_id,
                              description=f"cutout: фон вырезан BiRefNet lite (MIT), WebM с альфой; из {what}",
                              tags="cutout,alpha,birefnet")
            out = {"ok": True, "asset_id": asset["id"], "kind": "video", "label": asset["label"],
                   "width": res["width"], "height": res["height"], "duration_sec": res["duration"],
                   "frames": res["frames"], "has_audio": res["has_audio"], "seconds": res["seconds"],
                   "object_share": res["object_share"],
                   "layer": {"type": "video", "props": {"asset_id": asset["id"]}},
                   "next": "WebM с прозрачностью: слой video поверх своего фона (set_backdrop / слои behind) или "
                           "вставка add_insert (pip — окошко, full — поверх размытого кадра клипа)"}
            if res.get("png_dir"):
                out["png_dir"] = res["png_dir"]
            if res["warnings"]:
                out["warnings"] = res["warnings"]
            return out

        return _run("cutout", label, eta, bool(args.get("background")), work_video)

    from app.media_models import MediaModelError

    try:
        with open_matter(label) as matter:
            res = cutout_image(rgb, matter, crop=args.get("crop", True) is not False)
    except MediaModelError as exc:
        raise ToolError(str(exc)) from exc
    dest = _save_png(res["rgba"], "cutout")
    asset = _register(ctx, dest, kind="image", label=label, mime="image/png", project_id=project_id,
                      description=f"cutout: фон вырезан BiRefNet lite (MIT), PNG с прозрачностью; из {what}",
                      tags="cutout,alpha,birefnet")
    info = {"ok": True, "asset_id": asset["id"], "kind": "image", "label": asset["label"],
            "width": asset.get("width"), "height": asset.get("height"), "object_share": res["share"],
            "cropped_box": list(res["box"]) if res["box"] else None,
            "layer": {"type": "image", "props": {"asset_id": asset["id"], "w": min(1000, int(asset.get("width") or 1000))}},
            "next": "на картинке — результат на шахматке: проверь край (волосы, пальцы); слой image (add_layers) или "
                    "add_insert — прозрачный стикер ляжет поверх размытого кадра клипа",
            **({"warnings": res["warnings"]} if res["warnings"] else {})}
    return ImageResult(data=_preview(res["rgba"]), mime_type="image/jpeg", info=info)


# --------------------------------------------------------------------------- #
# erase_region
# --------------------------------------------------------------------------- #


def h_erase_region(ctx: ToolContext, args: dict) -> Any:
    from app.media_cutout import load_rgb
    from app.media_erase import erase
    from app.media_models import MediaModelError

    fallback_project = None
    if args.get("asset_id") not in (None, ""):
        asset = _asset(ctx, args, ("image", "gif"))
        rgb, what, fallback_project = load_rgb(Path(asset["file_path"])), f"файл {asset['id']}", asset.get("project_id")
    elif args.get("image_base64"):
        rgb, what = _decode_image(args["image_base64"]), "картинка"
    else:
        raise ToolError("что чистить: asset_id (картинка, стоп-кадр, обложка) или image_base64; видео — нет")
    auto = args.get("auto_text") is True
    if not auto and not args.get("boxes"):
        raise ToolError("дай boxes [[x, y, w, h]] (пиксели или доли 0..1) или auto_text: true")
    grow = _num(args.get("grow"), None)
    label = str(args.get("label") or f"Без надписи: {what}")
    try:
        res = erase(rgb, boxes=args.get("boxes"), auto_text=auto, grow=int(grow) if grow is not None else None,
                    label=label)
    except MediaModelError as exc:
        raise ToolError(str(exc)) from exc
    dest = _save_png(res["image"], "erased")
    asset = _register(ctx, dest, kind="image", label=label, mime="image/png",
                      project_id=_owner_project(ctx, args, fallback_project),
                      description=(f"erase_region: LaMa (Apache-2.0) дорисовал {len(res['boxes'])} област(и) "
                                   f"({res['mask_share']:.1%} картинки); из {what}"),
                      tags="erased,lama")
    info = {"ok": True, "asset_id": asset["id"], "label": asset["label"], "width": asset.get("width"),
            "height": asset.get("height"), "boxes": res["boxes"], "auto_text": auto, "mask_share": res["mask_share"],
            "grow": res["grow"], "seconds": res["seconds"],
            "next": "на картинке — результат: проверь, что надпись ушла и фон без пятен; не всё нашлось — "
                    "добавь boxes вручную; исходный файл не менялся"}
    if auto:
        info["note"] = ("надписи найдены эвристикой без OCR: крупные титры и подписи; мелкий текст в сцене и "
                        "рукописное может пропустить")
    return ImageResult(data=_preview(res["image"]), mime_type="image/jpeg", info=info)


# --------------------------------------------------------------------------- #
# media_job_status
# --------------------------------------------------------------------------- #


def h_media_job_status(_ctx: ToolContext, args: dict) -> dict:
    from app.media_models import describe_speed, status

    job_id = str(args.get("job_id") or "").strip()
    if job_id:
        with _JOBS_LOCK:
            job = _JOBS.get(job_id)
        if job is None:
            raise ToolError(f"задачи {job_id} нет (задачи живут до перезапуска сервиса)")
        view = _job_view(job)
        view["elapsed_sec"] = round((job.get("finished") or time.time()) - job["started"])
        return view
    with _JOBS_LOCK:
        jobs = [_job_view(j) for j in sorted(_JOBS.values(), key=lambda j: -j["started"])[:10]]
    return {"models": status(), "jobs": [{k: j.get(k) for k in ("job_id", "kind", "label", "status", "eta_sec")}
                                         for j in jobs], "speed": describe_speed()}


# --------------------------------------------------------------------------- #
# Объявления
# --------------------------------------------------------------------------- #

_BOX = {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4}


def tools() -> list[Tool]:
    return [
        Tool(
            "slowmo", "Плавное слоу",
            "Плавное слоу-мо куска: локальная модель RIFE v4.26 (MIT) ДОРИСОВЫВАЕТ промежуточные кадры (не повторяет, "
            "как обычное замедление: на 30 к/с ×0.5 движение «ступеньками») → новое видео в «Файлы для монтажа». Что: "
            "asset_id (видео библиотеки, start/end — его секунды), source_id + start/end (секунды записи) или clip_id + "
            "start/end (секунды клипа, шкала clip, внутри одного куска). factor 2|4|8 — во сколько раз медленнее. audio: "
            "stretch (растянуть без смены тона, по умолчанию), mute (без звука), keep (звук записи как есть с начала "
            "куска — музыка не тянется). fps — частота выхода (по умолчанию как у записи). Кусок до 10 с записи; на "
            "склейке внутри куска кадры повторяются. CPU: ~1–2 с на дорисованный кадр 720p–1080p (2 с записи ×2 ≈ 1–2 "
            "мин); дольше 4 мин — в фоне, результат media_job_status. Замедлить кусок ПРЯМО В КЛИПЕ — "
            "set_segment_speed(piece, speed, smooth: true). / Smooth slow motion by RIFE frame interpolation.",
            _obj({"asset_id": {"type": "integer", "description": "видео из «Файлов для монтажа»"},
                  "source_id": {"type": "integer", "description": "видео-источник (list_projects)"},
                  "start": {"type": "number"}, "end": {"type": "number"},
                  "factor": {"type": "integer", "enum": [2, 4, 8]},
                  "audio": {"type": "string", "enum": ["stretch", "mute", "keep"]},
                  "fps": {"type": "number", "description": "частота выхода, 12..60"},
                  "label": {"type": "string"}, "background": {"type": "boolean"}, **ASSET_OWNER_PARAMS}),
            h_slowmo, scope="global", cost=("cpu", "ram"),
            label=lambda a: f"Плавное слоу ×{a.get('factor') or 2}",
        ),
        Tool(
            "cutout", "Вырезаю фон",
            "Вырезать фон БЕЗ ЗЕЛЁНКИ (хромакей — только зелёный/синий фон, set_chroma_key): локальная модель BiRefNet "
            "lite (MIT) находит главный объект (человек, персонаж, предмет). Картинка (asset_id картинки/гифки, "
            "image_base64 или source_id + t — кадр записи) → PNG с прозрачностью, по умолчанию обрезан по объекту "
            "(crop: false — во весь кадр); ответ — картинка на шахматке для проверки края. Короткое видео (asset_id "
            "видео или source_id + start/end, до 10 с) → маска на каждый кадр со сглаживанием во времени, WebM с "
            "альфой (audio — со звуком; png_sequence — ещё и кадры PNG). Результат — НОВЫЙ файл библиотеки (исходник "
            "не меняется): стикер, персонаж на обложку, мем без фона, вставка add_insert поверх размытого кадра. CPU: "
            "~1.5 с на кадр (видео 2 с ≈ 1.5 мин, дольше 4 мин — в фоне). / Background removal without a green screen.",
            _obj({"asset_id": {"type": "integer", "description": "картинка, гифка или видео из «Файлов для монтажа»"},
                  "image_base64": {"type": "string", "description": "своя картинка (png/jpg), base64"},
                  "source_id": {"type": "integer"},
                  "t": {"type": "number", "description": "source_id: кадр записи на этой секунде → картинка"},
                  "start": {"type": "number"}, "end": {"type": "number"},
                  "crop": {"type": "boolean", "description": "картинка: обрезать по объекту (по умолчанию да)"},
                  "audio": {"type": "boolean", "description": "видео: со звуком (по умолчанию да)"},
                  "png_sequence": {"type": "boolean", "description": "видео: ещё и кадры PNG с прозрачностью"},
                  "label": {"type": "string"}, "background": {"type": "boolean"}, **ASSET_OWNER_PARAMS}),
            h_cutout, scope="global", cost=("cpu", "ram"),
            label=lambda a: "Вырезаю фон" + (f" у файла {a.get('asset_id')}" if a.get("asset_id") else ""),
        ),
        Tool(
            "erase_region", "Стираю надпись",
            "Стереть надпись, логотип или водяной знак со СТОП-КАДРА или ОБЛОЖКИ (видео — нет): локальная модель LaMa "
            "(Apache-2.0) дорисовывает фон под маской, остальная картинка не меняется. asset_id (картинка) или "
            "image_base64. Что стирать: boxes — рамки [x, y, w, h] в пикселях или долях 0..1; auto_text: true — найти "
            "крупные надписи самому (эвристика без OCR: титры, подписи; мелкий текст в сцене пропускает; с boxes — ищет "
            "только внутри них). grow — расширить маску, px (края букв, тень). Не больше 35 % картинки. Результат — "
            "НОВЫЙ файл библиотеки и картинка в ответе для проверки; найденные рамки — в ответе. Только свои материалы "
            "и то, что можно править. CPU: ~1–5 с. / Erase text or a logo from a still image (LaMa inpainting).",
            _obj({"asset_id": {"type": "integer", "description": "картинка из «Файлов для монтажа»"},
                  "image_base64": {"type": "string"},
                  "boxes": {"type": "array", "items": _BOX, "description": "[[x, y, w, h], …]: пиксели или доли 0..1"},
                  "auto_text": {"type": "boolean"}, "grow": {"type": "integer", "description": "расширить маску, px"},
                  "label": {"type": "string"}, **ASSET_OWNER_PARAMS}),
            h_erase_region, scope="global", cost=("cpu",),
            label=lambda a: "Стираю надпись" + (" (ищу сам)" if a.get("auto_text") else ""),
        ),
        Tool(
            "media_job_status", "Медиа-задачи",
            "Модели медиа-инструментов (slowmo, cutout, erase_region): есть ли веса, лицензия, откуда; и долгие задачи "
            "в фоне. job_id — результат задачи (status running/done/error, result с asset_id). / Media models and "
            "background jobs status.",
            _obj({"job_id": {"type": "string"}}), h_media_job_status, scope="global",
            label=lambda a: f"Смотрю задачу {_short(a.get('job_id'), 12)}" if a.get("job_id") else "Смотрю медиа-модели",
        ),
    ]
