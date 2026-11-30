"""ИИ-видео: лист персонажа из видео-«поворота» (docs/research/freevideo-pipeline.md, платный приём).

Этап ``sheets`` (своя карточка владельцу, как любой платный этап; расширение ``register_extension``):

* **поворот** — image-to-video 6 с 9:16 со стартом «персонаж в полный рост спереди» (картинка владельца, иначе
  передний вид из листа-разворота): «slowly turns from front to back, light grey background»;
* **лицо** — 4 с 1:1, крупно лицо (видеомодель берёт ближайшую допустимую длину).

Когда поворот готов (бесплатно, ffmpeg + numpy): 5 ракурсов по ходу поворота — спереди, три четверти, профиль,
три четверти сзади, спиной; ход поворота меряется накопленным движением кадров (статичные начало и конец не
считаются), а не временем. Плюс кадр лица из середины второго видео. Лист 3×2, 2400×1800, светло-серый фон →
версия персонажа ``turn_sheet``: новые кадры и видео (промпты v2) берут её каноном вместо разворота. Старые кадры
ничем не помечаются «устаревшими».
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np

from app import aivideo as V
from app.aivideo_budget import register_extension

STAGE = "sheets"
CLIP_KINDS = ("turn_clip", "face_clip")
SHEET_KIND = "turn_sheet"
START_KIND = "turn_start"
SHEET_SIZE = (2400, 1800)
GRID = (3, 2)
SHEET_BG = (208, 208, 208)
ANGLES = ("front", "three_quarter", "side", "three_quarter_back", "back")
TURN_SEC, FACE_SEC = 6, 4
TURN_PROMPT = ("The same character from the first frame, full body, standing on the spot, slowly turns from front to "
               "back in one smooth continuous rotation, arms relaxed, light grey background, even soft studio light, "
               "locked-off camera, the whole body stays in frame.")
FACE_PROMPT = ("Close-up of the face of this same character, looking at the camera, subtle natural expression, a slight "
               "head turn left and right, light grey background, even soft studio light, locked-off camera.")


# --------------------------------------------------------------------------- #
# Чистые функции: ход поворота и лист
# --------------------------------------------------------------------------- #


def turn_progress_times(frames: np.ndarray, fps: float, marks: tuple[float, ...] = (0.0, 0.25, 0.5, 0.75, 1.0),
                        still: float = 0.5) -> list[float]:
    """Секунды кадров на долях поворота ``marks`` по накопленному движению (средняя разница соседних серых
    кадров). Переходы спокойнее ``still`` (0–255) — стояние: в ход поворота не входят."""
    from app.aivideo_takecheck import frame_diffs

    fps = float(fps or 24.0)
    n = len(frames)
    if n == 0:
        return [0.0 for _ in marks]
    if n == 1:
        return [0.0 for _ in marks]
    d = frame_diffs(np.asarray(frames, dtype=np.float32))
    motion = np.where(d > still, d, 0.0)
    cum = np.concatenate([[0.0], np.cumsum(motion)])
    total = float(cum[-1])
    if total <= 0:  # движения нет — равномерно по времени
        return [round(m * (n - 1) / fps, 3) for m in marks]
    out = []
    for m in marks:
        idx = int(np.searchsorted(cum, m * total, side="left"))
        out.append(round(min(n - 1, max(0, idx)) / fps, 3))
    return out


def compose_sheet(images: list[Any], size: tuple[int, int] = SHEET_SIZE, grid: tuple[int, int] = GRID,
                  bg: tuple[int, int, int] = SHEET_BG, margin: int = 24) -> Any:
    """Лист: картинки (PIL) по ячейкам слева направо, сверху вниз, каждая вписана с полями; пустые ячейки — фон."""
    from PIL import Image

    cols, rows = grid
    sheet = Image.new("RGB", size, bg)
    cw, ch = size[0] // cols, size[1] // rows
    for k, img in enumerate(images[:cols * rows]):
        if img is None:
            continue
        img = img.convert("RGB")
        scale = min((cw - 2 * margin) / img.width, (ch - 2 * margin) / img.height)
        fit = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.LANCZOS)
        x = (k % cols) * cw + (cw - fit.width) // 2
        y = (k // cols) * ch + (ch - fit.height) // 2
        sheet.paste(fit, (x, y))
    return sheet


def front_crop(sheet: Any) -> Any:
    """Передний вид из листа-разворота (front, three-quarter, side, back в ряд) — левая четверть."""
    w, h = sheet.size
    return sheet.crop((0, 0, max(1, w // 4), h))


# --------------------------------------------------------------------------- #
# Старт поворота, план этапа, запуск
# --------------------------------------------------------------------------- #


def _start_ref(store: Any, project_id: int, character: dict, create: bool = False) -> dict | None:
    """Старт поворота: последняя картинка владельца; иначе передний вид из выбранного разворота (как версия
    ``turn_start``, создаётся при ``create``)."""
    from app.aivideo_prompts import _asset_path

    uploads = [r for r in V.list_refs(store, project_id, "character", int(character["id"]), "upload")
               if _asset_path(store, r)]
    if uploads:
        return uploads[-1]
    turn = V.selected_ref(store, project_id, "character", int(character["id"]), "turnaround")
    path = _asset_path(store, turn)
    if path is None:
        return None
    have = V.selected_ref(store, project_id, "character", int(character["id"]), START_KIND)
    if have and have.get("prompt") == f"front of turnaround ref={turn['id']}" and _asset_path(store, have):
        return have
    if not create:
        return {"id": None, "planned": True}
    from PIL import Image

    from app.montage_assets import assets_dir, probe_asset

    dest = assets_dir() / f"{uuid4().hex}-aiv-turn-start.png"
    with Image.open(path) as img:
        front_crop(img.convert("RGB")).save(dest)
    asset = store.create_montage_asset(
        kind="image", label=f"ИИ-видео: {character['name']} — старт поворота"[:120],
        description="передний вид из листа-разворота — старт видео-поворота", tags="ии-видео", file_path=str(dest),
        original_filename=dest.name, mime_type="image/png", size_bytes=dest.stat().st_size, project_id=int(project_id),
        **probe_asset(dest))
    return V.add_ref(store, project_id, "character", int(character["id"]), START_KIND, int(asset["id"]),
                     prompt=f"front of turnaround ref={turn['id']}")


def _video_settings(store: Any, project_id: int) -> tuple[str, str, str]:
    from app.aivideo_prompts import video_model_for

    style = V.get_style(store, project_id)
    return style["video_provider"], video_model_for(style, style.get("quality")), style["video_resolution"]


def _item(character: dict, kind: str, provider: str, model: str, resolution: str) -> dict:
    from app.aivideo_prompts import video_price, video_seconds_range

    lo, hi = video_seconds_range(model)
    want = TURN_SEC if kind == "turn_clip" else FACE_SEC
    seconds = int(min(hi, max(lo, want)))
    price = video_price(model, resolution, seconds, provider)
    label = f"{character['name']}: поворот {seconds} с (лист)" if kind == "turn_clip" else \
        f"{character['name']}: лицо крупно {seconds} с (лист)"
    return {"stage": STAGE, "kind": "video", "target_type": "character", "target_id": int(character["id"]),
            "ref_kind": kind, "slot": "", "label": label, "provider": provider, "model": model,
            "resolution": resolution, "aspect": "9:16" if kind == "turn_clip" else "1:1", "seconds": seconds,
            "start": "character", "estimate_rub": price["rub"], "price_note": price["note"], "script_id": None}


class _Sheets:
    stage = STAGE
    label = "лист персонажа из видео-поворота (5 ракурсов + лицо)"
    target_types: tuple = ()  # цели — обычные персонажи (target_type character): не перехватываем этап refs
    ref_kinds = {"turn_clip": "поворот (видео)", "face_clip": "лицо (видео)", SHEET_KIND: "лист из поворота",
                 START_KIND: "старт поворота"}
    card_cap_rub = 800.0
    card_prefix = "ИИ-видео"
    cap_hint = "по одному персонажу (items character:ID)"

    def plan(self, store: Any, project_id: int, items: list, regenerate: bool) -> list[dict]:
        from app.aivideo_jobs import _fresh

        provider, model, resolution = _video_settings(store, project_id)
        wanted = []
        for raw in items or []:
            if isinstance(raw, dict):
                parts = [str(raw.get("target_type") or ""), str(raw.get("target_id") or ""), str(raw.get("kind") or "")]
            else:
                parts = str(raw).split(":")
            if parts[0] == "character" and len(parts) > 1 and parts[1].isdigit():
                wanted.append((int(parts[1]), parts[2] if len(parts) > 2 else ""))
        chars = V.list_characters(store, project_id)
        if wanted:
            ids = {cid for cid, _k in wanted}
            chars = [c for c in chars if int(c["id"]) in ids]
        out = []
        for c in chars:
            kinds = [k for cid, k in wanted if cid == int(c["id"]) and k in CLIP_KINDS] or list(CLIP_KINDS)
            start = _start_ref(store, project_id, c)
            for kind in kinds:
                ref = V.selected_ref(store, project_id, "character", int(c["id"]), kind)
                if _fresh(ref) and not regenerate and not wanted:
                    continue
                item = _item(c, kind, provider, model, resolution)
                if start is None:
                    item["blocked"] = (f"{c['name']}: нет картинки для старта поворота — загрузи картинку персонажа "
                                       "(спереди, в полный рост) или сделай разворот (этап refs)")
                out.append(item)
        return out

    def build(self, store: Any, job: dict) -> tuple[str, list[Path], list[str], dict]:
        prompt, start, _ref = request_of(store, job)
        return prompt, [start] if start else [], ["лист из поворота"], {"roles": ["старт"], "missing": []}

    def project_of(self, store: Any, target_type: str, target_id: int) -> int:
        return int(V.get_character(store, target_id)["project_id"])

    def card_line(self, store: Any, project_id: int, est: dict) -> str:
        names = ", ".join(sorted({i["label"].split(":")[0] for i in est["items"]}))
        return (f"ИИ-видео: лист персонажа из видео-поворота ({names}) — {est['count']} видео ≈ "
                f"{est['total_rub']:.2f} ₽ ({est['model']}).")


def request_of(store: Any, job: dict) -> tuple[str, Path | None, dict | None]:
    """(промпт, файл старта, версия старта) запуска поворота/лица."""
    from app.aivideo_prompts import _asset_path, _identity, _style_text

    project_id = int(job["project_id"])
    c = V.get_character(store, int(job["target_id"]))
    ref = _start_ref(store, project_id, c, create=True)
    path = _asset_path(store, ref) if ref and ref.get("id") else None
    style = V.get_style(store, project_id)
    base = TURN_PROMPT if job["ref_kind"] == "turn_clip" else FACE_PROMPT
    prompt = f"{_style_text(style)}. {base} {_identity(c)}. One continuous take, only ambience sound."
    return prompt[:3600], path, ref


def run_clip(store: Any, job: dict, provider: Any, poll_timeout: float | None) -> dict | None:
    """Запуск видео поворота/лица: обычный путь оплаты (отпечаток запроса, кэш, POST, опрос) — из aivideo_gen."""
    import json

    from app import aivideo_gen as G
    from app.aivideo_providers import video_params

    prompt, start, start_ref = request_of(store, job)
    if start is None:
        G._cas(store, job["id"], ("submitting",), status="failed",
               error="нет картинки для старта поворота — загрузи картинку персонажа или сделай разворот")
        return None
    seconds = int(job["params"].get("seconds") or TURN_SEC)
    params = video_params(job["model"], prompt, seconds, job["params"].get("resolution") or "720p",
                          job["params"].get("aspect") or "9:16", job["provider"])
    digest = G.input_hash(job["model"] + "|" + job["provider"] + "|start", params, prompt, [start],
                          G._variant(store, job))
    cached = G._cached(store, digest)
    G._set_job(store, job["id"], prompt=params["prompt"], input_hash=digest,
               params_json=json.dumps({**job["params"], "request": {k: v for k, v in params.items() if k != "prompt"},
                                       "mode": "start", "start_ref_id": start_ref["id"], "refs": [start.name]},
                                      ensure_ascii=False))
    if cached:
        return G._done(store, job, int(cached["asset_id"]), params["prompt"], 0.0, "cache",
                       f"тот же запрос, что #{cached['id']}", own_asset=False)
    full = {**params, "_kind": job["ref_kind"], "_start": str(start), "_end": ""}
    return G._submit(store, job, provider, full, [start], poll_timeout)


# --------------------------------------------------------------------------- #
# После видео: кадры по ходу поворота → лист
# --------------------------------------------------------------------------- #


def _frame_at(video: Path, t: float, dest: Path) -> Path | None:
    proc = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0.0, t):.3f}", "-i", str(video), "-frames:v",
                           "1", "-q:v", "2", str(dest)], capture_output=True, timeout=60, check=False)
    return dest if proc.returncode == 0 and dest.is_file() and dest.stat().st_size else None


def build_sheet(store: Any, project_id: int, character_id: int, job: dict | None = None) -> dict | None:
    """Лист 3×2 из выбранного поворота (+ лица, если есть) → версия ``turn_sheet`` персонажа. Бесплатно."""
    from PIL import Image

    from app.aivideo_prompts import _asset_path
    from app.aivideo_takecheck import decode_gray
    from app.montage_assets import assets_dir, probe_asset
    from app.settings import settings

    turn = V.selected_ref(store, project_id, "character", int(character_id), "turn_clip")
    turn_path = _asset_path(store, turn)
    if turn_path is None:
        return None
    face = V.selected_ref(store, project_id, "character", int(character_id), "face_clip")
    face_path = _asset_path(store, face)
    work = settings.tmp_dir / f"aiv-sheet-{uuid4().hex}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        frames, fps = decode_gray(turn_path)
        times = turn_progress_times(frames, fps)
        images: list[Any] = []
        for k, t in enumerate(times):
            got = _frame_at(turn_path, t, work / f"angle-{k}.jpg")
            images.append(Image.open(got).copy() if got else None)
        if face_path is not None:
            fframes, ffps = decode_gray(face_path)
            got = _frame_at(face_path, (len(fframes) / max(ffps, 1.0)) / 2, work / "face.jpg")
            images.append(Image.open(got).copy() if got else None)
        sheet = compose_sheet(images)
        dest = assets_dir() / f"{uuid4().hex}-aiv-turn-sheet.png"
        sheet.save(dest)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    c = V.get_character(store, int(character_id))
    asset = store.create_montage_asset(
        kind="image", label=f"ИИ-видео: {c['name']} — лист из поворота"[:120],
        description="5 ракурсов по ходу видео-поворота + лицо, 3×2, светло-серый фон", tags="ии-видео",
        file_path=str(dest), original_filename=dest.name, mime_type="image/png", size_bytes=dest.stat().st_size,
        project_id=int(project_id), **probe_asset(dest))
    marker = f"turn={turn['id']}; face={face['id'] if face_path is not None and face else 0}; times=" + \
        ",".join(f"{t:g}" for t in times)
    return V.add_ref(store, project_id, "character", int(character_id), SHEET_KIND, int(asset["id"]), prompt=marker,
                     job_id=(job or {}).get("id"))


def after_clip(store: Any, job: dict) -> dict | None:
    """Готов поворот или лицо — собрать лист (лицо без поворота ждёт поворот)."""
    try:
        return build_sheet(store, int(job["project_id"]), int(job["target_id"]), job)
    except Exception as exc:  # noqa: BLE001 - видео оплачено и сохранено; лист можно собрать позже
        from app.aivideo_jobs import _log

        _log.warning("aiv: лист из поворота персонажа %s не собран: %s", job.get("target_id"), exc)
        return None


def canon_sheet(store: Any, project_id: int, character_id: int) -> Any:
    """Канон-лист для промптов v2: лист из поворота (если есть и свежий), иначе выбранный разворот."""
    from app.aivideo_jobs import _fresh

    sheet = V.selected_ref(store, project_id, "character", int(character_id), SHEET_KIND)
    if _fresh(sheet):
        return sheet
    return V.selected_ref(store, project_id, "character", int(character_id), "turnaround")


register_extension(_Sheets())
