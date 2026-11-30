"""Лист кадров готового файла с зонами интерфейса площадок и лицами под ними (``app/clip_qc.py``).

Кадры — один проход ffmpeg (``select`` по номерам кадров) в 360 px по ширине: N плиток равномерно по ролику
(по умолчанию 12) или ``tiles_per_sec`` в секунду (до ``MAX_TILES``). Поверх каждой плитки — интерфейс площадок
вертикали из ``app/safe_zones.PLATFORM_UI`` (колонка кнопок справа, подпись снизу, шапка сверху; заливка —
занято хоть у одной площадки, рамка — цвет площадки), у других форматов — поля ``safe_zones.ZONES``.

Лица — детектор сервиса (``app/autofocus._detect_faces``: YuNet, если есть модель, иначе Haar OpenCV) на тех же
кадрах: лицо, на ≥ ``FACE_COVER`` площади под интерфейсом площадки, — ! с временем. Только на кадрах листа,
не на каждом кадре ролика. Подписи на листе латиницей и цифрами (шрифт может быть без кириллицы).
"""

from __future__ import annotations

import math
import subprocess
from pathlib import Path
from typing import Any

FRAME_W = 360  # кадр для лиц
TILE_W = 216  # плитка листа
DEFAULT_TILES = 12
MAX_TILES = 48
COLS = 6
LEGEND_H = 30
FACE_COVER = 0.3
FACE_MIN_W = 0.05  # лица уже 5 % ширины кадра — фон / ложные
PLATFORM_COLORS = {"tiktok": (37, 244, 238), "reels": (225, 48, 108), "shorts": (255, 210, 0)}
ZONE_FILL = (255, 40, 40, 90)
_PLATFORM_KEY = {"tiktok": "tiktok", "reels": "reels", "shorts": "shorts"}


def sheet_times(duration: float, tiles: int | None = None, tiles_per_sec: float | None = None) -> list[float]:
    if tiles_per_sec:
        n = int(math.ceil(max(0.1, duration) * float(tiles_per_sec)))
    else:
        n = int(tiles or DEFAULT_TILES)
    n = max(2, min(MAX_TILES, n))
    return [round(duration * (k + 0.5) / n, 3) for k in range(n)]


def grab_frames(path: Path, info: dict, times: list[float]) -> tuple[list[Any], tuple[int, int]]:
    """Кадры в моменты ``times`` одним проходом (номера кадров по fps) → [RGB uint8 h×w×3], (w, h)."""
    import numpy as np

    fps = float(info["fps"] or 30.0)
    w0, h0 = int(info["width"] or 1080), int(info["height"] or 1920)
    fw = FRAME_W
    fh = max(2, int(round(FRAME_W * h0 / w0 / 2)) * 2)
    last = max(0, int(round(float(info["duration"] or 0) * fps)) - 1)
    idx = sorted({min(last, max(0, int(round(t * fps)))) for t in times})
    expr = "+".join(f"eq(n,{i})" for i in idx)
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-an", "-sn",
           "-vf", f"select='{expr}',scale={fw}:{fh}:flags=area,format=rgb24", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    proc = subprocess.run(cmd, capture_output=True, timeout=600, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"кадры листа не сняты: {proc.stderr.decode('utf-8', 'replace')[-200:]}")
    size = fw * fh * 3
    count = len(proc.stdout) // size
    frames = [np.frombuffer(proc.stdout[k * size:(k + 1) * size], dtype=np.uint8).reshape(fh, fw, 3)
              for k in range(count)]
    return frames, (fw, fh)


def ui_rects(platforms: list[str], vertical: bool, fmt: str | None) -> dict[str, list[tuple[str, tuple]]]:
    """Зоны интерфейса по площадкам в долях кадра: {площадка: [(что, (x0, y0, x1, y1))]}."""
    from app.safe_zones import PLATFORM_UI, safe_zone

    if not vertical:
        zone = safe_zone(fmt)
        rects = [("поля", (0.0, 0.0, 1.0, zone["top"])), ("поля", (0.0, zone["bottom"], 1.0, 1.0)),
                 ("поля", (0.0, 0.0, zone["left"], 1.0)), ("поля", (zone["right"], 0.0, 1.0, 1.0))]
        if zone.get("watermark"):
            m = zone["watermark"]
            rects.append(("водяной знак", (m["x0"], m["y0"], m["x1"], m["y1"])))
        return {"safe": [r for r in rects if r[1][2] > r[1][0] and r[1][3] > r[1][1]]}
    out = {}
    for key in platforms:
        ui = PLATFORM_UI.get(_PLATFORM_KEY.get(key, ""))
        if not ui:
            continue
        out[key] = [("колонка кнопок справа", (ui["right"]["x0"], ui["right"]["y0"], 1.0, ui["right"]["y1"])),
                    ("подпись снизу", (0.0, ui["bottom"]["y0"], 1.0, 1.0)),
                    ("шапка сверху", (0.0, 0.0, 1.0, ui["top"]["y1"]))]
    return out


def _overlap(a: tuple, b: tuple) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return max(0.0, w) * max(0.0, h)


def detect_faces(frames: list[Any]) -> tuple[list[list[tuple]], str | None]:
    """Лица на кадрах (доли кадра x0,y0,x1,y1) или (пусто, почему не проверено)."""
    try:
        import cv2

        from app.autofocus import _detect_faces
    except Exception as exc:  # noqa: BLE001 - нет OpenCV / модели — честно «не проверено»
        return [], f"лица под интерфейсом — детектор лиц не загрузился ({str(exc)[:120]})"
    out = []
    for rgb in frames:
        h, w = rgb.shape[:2]
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        boxes = []
        for x, y, fw, fh in _detect_faces(bgr, gray):
            if fw >= FACE_MIN_W * w:
                boxes.append((x / w, y / h, (x + fw) / w, (y + fh) / h))
        out.append(boxes)
    return out, None


def face_findings(times: list[float], faces: list[list[tuple]], zones: dict[str, list]) -> list[dict]:
    from app.clip_qc import OK, WARN, finding
    from app.clip_qc_platforms import REQUIREMENTS

    hits: dict[tuple[str, str], list[tuple[float, float]]] = {}
    total = 0
    for t, boxes in zip(times, faces):
        for box in boxes:
            total += 1
            area = max(1e-6, (box[2] - box[0]) * (box[3] - box[1]))
            for key, rects in zones.items():
                for what, rect in rects:
                    share = _overlap(box, rect) / area
                    if share >= FACE_COVER:
                        hits.setdefault((key, what), []).append((t, share))
    if not hits:
        return [finding("faces", OK, f"лиц под интерфейсом площадок нет (лиц на листе: {total}, кадров {len(times)})")]
    out = []
    for (key, what), items in hits.items():
        name = REQUIREMENTS.get(key, {}).get("name", "поля кадра")
        worst = max(s for _t, s in items)
        out.append(finding("faces", WARN, f"лицо под зоной «{what}» {name}: {len(items)} кадр(ов) листа на "
                           + ", ".join(f"{t:.1f}" for t, _s in items[:6]) + f" с, до {worst * 100:.0f} % лица — "
                           "сдвинь кадр/фокус (set_focus) или подними лицо", t=items[0][0], value=round(worst * 100),
                           unit="% лица", limit=FACE_COVER * 100, platform=key))
    return out


def _font(size: int) -> Any:
    from PIL import ImageFont

    try:
        from app.settings import settings

        return ImageFont.truetype(str(Path(settings.motion_fonts_dir) / "Inter-SemiBold.ttf"), size)
    except Exception:  # noqa: BLE001 - нет шрифта — встроенный
        return ImageFont.load_default()


def draw_sheet(frames: list[Any], times: list[float], zones: dict[str, list], faces: list[list[tuple]],
               out: Path, *, cols: int = COLS) -> dict:
    from PIL import Image, ImageDraw

    n = len(frames)
    cols = max(1, min(cols, n))
    rows = int(math.ceil(n / cols))
    fh, fw = frames[0].shape[:2]
    tw = TILE_W
    th = int(round(tw * fh / fw))
    sheet = Image.new("RGB", (cols * tw, LEGEND_H + rows * th), (16, 16, 18))
    font, small = _font(14), _font(12)
    draw = ImageDraw.Draw(sheet)
    x = 8
    for key in zones:
        color = PLATFORM_COLORS.get(key, (255, 255, 255))
        draw.rectangle((x, 9, x + 12, 21), outline=color, width=2)
        label = {"tiktok": "TikTok", "reels": "Reels", "shorts": "Shorts"}.get(key, "safe margins")
        draw.text((x + 18, 7), label, font=font, fill=color)
        x += 26 + int(draw.textlength(label, font=font))
    draw.text((x + 6, 7), "red = platform UI   green = face   orange = face under UI", font=small, fill=(200, 200, 200))
    for k, (rgb, t) in enumerate(zip(frames, times)):
        tile = Image.fromarray(rgb).resize((tw, th), Image.LANCZOS).convert("RGBA")
        layer = Image.new("RGBA", tile.size, (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        seen: set[tuple] = set()
        for rects in zones.values():
            for _what, r in rects:
                box = (int(r[0] * tw), int(r[1] * th), int(r[2] * tw), int(r[3] * th))
                if box not in seen:
                    seen.add(box)
                    ld.rectangle(box, fill=ZONE_FILL)
        tile = Image.alpha_composite(tile, layer)
        td = ImageDraw.Draw(tile)
        for key, rects in zones.items():
            color = PLATFORM_COLORS.get(key, (255, 255, 255))
            for _what, r in rects:
                td.rectangle((int(r[0] * tw), int(r[1] * th), int(r[2] * tw) - 1, int(r[3] * th) - 1), outline=color)
        for box in (faces[k] if k < len(faces) else []):
            under = any(_overlap(box, r) / max(1e-6, (box[2] - box[0]) * (box[3] - box[1])) >= FACE_COVER
                        for rects in zones.values() for _w, r in rects)
            td.rectangle((int(box[0] * tw), int(box[1] * th), int(box[2] * tw), int(box[3] * th)),
                         outline=(255, 150, 0) if under else (60, 230, 90), width=2)
        label = f"{t:.1f} s"
        td.rectangle((4, 4, 12 + int(td.textlength(label, font=font)), 24), fill=(0, 0, 0, 190))
        td.text((8, 6), label, font=font, fill=(255, 255, 255))
        sheet.paste(tile.convert("RGB"), ((k % cols) * tw, LEGEND_H + (k // cols) * th))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, "JPEG", quality=85)
    return {"width": sheet.width, "height": sheet.height, "cols": cols, "rows": rows, "tile": [tw, th]}


def build_sheet(path: Path, info: dict, out: Path, *, platforms: list[str], tiles: int | None = None,
                tiles_per_sec: float | None = None, faces: bool = True) -> dict:
    """Лист кадров с зонами → {path, times, tiles, size…, findings, not_checked}."""
    from app.formats import format_of_size

    duration = float(info["duration"] or 0)
    times = sheet_times(duration, tiles, tiles_per_sec)
    frames, _size = grab_frames(path, info, times)
    if not frames:
        raise RuntimeError("ffmpeg не отдал ни одного кадра листа")
    times = times[:len(frames)]
    vertical = info["height"] > info["width"]
    zones = ui_rects(platforms, vertical, format_of_size(info["width"], info["height"]) or ("16:9" if not vertical else None))
    not_checked = []
    found: list[list[tuple]] = []
    findings: list[dict] = []
    if faces:
        found, why = detect_faces(frames)
        if why:
            not_checked.append(why)
        else:
            findings = face_findings(times, found, zones)
            not_checked.append(f"лица — только на {len(frames)} кадрах листа, не на каждом кадре ролика")
    else:
        not_checked.append("лица под интерфейсом — выключено (faces: false)")
    meta = draw_sheet(frames, times, zones, found, out)
    return {"path": str(out), "times": times, "tiles": len(frames), "zones": {k: [w for w, _r in v] for k, v in zones.items()},
            **meta, "findings": findings, "not_checked": not_checked}
