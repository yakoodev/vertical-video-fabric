"""ИИ-видео: локальная автопроверка дубля без нейросетей (docs/research/freevideo-pipeline.md §5).

Видео плана декодируется ffmpeg'ом в серые кадры шириной 64 px, дальше — numpy. Пороги (как в take_qa.py
FreeVideo; разница кадров — средняя абсолютная по шкале 0–255):

* **чёрный кадр** — средняя яркость ≤ ``BLACK_MEAN``;
* **застывание** — подряд кадры с разницей ≤ ``FREEZE_DIFF`` дольше ``FREEZE_MIN_SEC``;
* **замер в конце** — такой отрезок упирается в конец (≥ ``FROZEN_END_SEC``): модель «успокоилась» — хвост срезать;
* **битый кадр у края** — скачок ≥ ``EDGE_JUMP`` и ≥ ``EDGE_RATIO``× движения соседних кадров → срезать 1 кадр;
* **склейки** — лишние или пропавшие относительно ожидаемых (допуск ±``CUT_TOL_SEC``);
* **первый кадр** — разница с заданным стартовым кадром > ``FIRST_FRAME_MAX`` → видео ушло от старта.

Итог — строки «✗ / ! / ✓» по-русски, подсказка обрезки (``trim``) и оценка 0–10 для выбора дублей, если
Gemini-оценки нет (✗ → 3, ! → 6, всё чисто → 8). Бесплатно, в сеть не ходит.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import numpy as np

THUMB_W = 64
BLACK_MEAN = 8.0
FREEZE_DIFF = 0.05
FREEZE_MIN_SEC = 1.5
FROZEN_END_SEC = 0.5
EDGE_JUMP = 10.0
EDGE_RATIO = 3.0
CUT_MIN = 25.0
CUT_RATIO = 3.0
CUT_TOL_SEC = 0.6
FIRST_FRAME_MAX = 12.0
SCORE_BY_MARK = {"✗": 3.0, "!": 6.0, "✓": 8.0}


def _line(mark: str, code: str, text: str, at: float | None = None) -> dict:
    out: dict[str, Any] = {"mark": mark, "code": code, "text": text}
    if at is not None:
        out["at"] = round(float(at), 2)
    return out


def frame_diffs(frames: np.ndarray) -> np.ndarray:
    """Средняя абсолютная разница соседних кадров (0–255), длина N-1."""
    if len(frames) < 2:
        return np.zeros(0, dtype=np.float32)
    f = frames.astype(np.float32)
    return np.abs(f[1:] - f[:-1]).mean(axis=(1, 2))


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Отрезки подряд True: [(начало, конец включительно)]."""
    out, start = [], None
    for i, v in enumerate(mask.tolist()):
        if v and start is None:
            start = i
        elif not v and start is not None:
            out.append((start, i - 1))
            start = None
    if start is not None:
        out.append((start, len(mask) - 1))
    return out


def _fit_gray(image: np.ndarray, w: int, h: int) -> np.ndarray:
    """Серая картинка → (h, w) с заполнением кадра (обрезка по центру, как у кадра видео)."""
    from PIL import Image

    img = Image.fromarray(image.astype(np.uint8))
    scale = max(w / img.width, h / img.height)
    img = img.resize((max(w, round(img.width * scale)), max(h, round(img.height * scale))), Image.BILINEAR)
    left, top = (img.width - w) // 2, (img.height - h) // 2
    return np.asarray(img.crop((left, top, left + w, top + h)), dtype=np.float32)


def analyze(frames: np.ndarray, fps: float, expected_cuts: list[float] | None = None,
            first_frame: np.ndarray | None = None) -> dict:
    """Проверка серых кадров (N, h, w). ``expected_cuts`` — секунды ожидаемых склеек (у плана — нет);
    ``first_frame`` — заданный стартовый кадр (серый, любой размер)."""
    fps = float(fps or 24.0)
    frames = np.asarray(frames, dtype=np.float32)
    lines: list[dict] = []
    trim = {"head_frames": 0, "tail_sec": 0.0}
    n = len(frames)
    if n == 0:
        return {"ok": False, "lines": [_line("✗", "empty", "кадров нет — видео не читается")], "trim": trim,
                "score": 0.0, "verdict": "✗", "frames": 0, "fps": fps}
    means = frames.mean(axis=(1, 2))
    black = means <= BLACK_MEAN
    if black.all():  # остальное у чёрного видео смысла не имеет
        return {"ok": False, "verdict": "✗", "lines": [_line("✗", "black", "всё видео чёрное")], "trim": trim,
                "score": SCORE_BY_MARK["✗"], "frames": n, "fps": round(fps, 3), "duration": round(n / fps, 3)}
    else:
        for a, b in _runs(black):
            at = a / fps
            if a == 0 or b == n - 1:
                lines.append(_line("!", "black_edge", f"чёрные кадры у края ({b - a + 1} шт. с {at:.2f} с) — срежь их",
                                   at))
                if a == 0:
                    trim["head_frames"] = max(trim["head_frames"], b + 1)
                else:
                    trim["tail_sec"] = max(trim["tail_sec"], round((b - a + 1) / fps, 2))
            else:
                lines.append(_line("✗", "black", f"чёрный кадр посреди плана на {at:.2f} с", at))
    d = frame_diffs(frames)
    if len(d):
        for a, b in _runs(d <= FREEZE_DIFF):
            dur = (b - a + 1) / fps
            at = a / fps
            to_end = b == len(d) - 1
            if dur > FREEZE_MIN_SEC:
                lines.append(_line("✗", "freeze", f"застывание {dur:.1f} с с {at:.2f} с"
                                   + (" (до конца)" if to_end else ""), at))
            if to_end and dur >= FROZEN_END_SEC:
                lines.append(_line("!", "frozen_end", f"в конце замер {dur:.1f} с — модель «успокоилась»; срежь хвост",
                                   at))
                trim["tail_sec"] = max(trim["tail_sec"], round(dur, 2))
        # Битый кадр у краёв: скачок первого/последнего перехода против движения соседей.
        if len(d) >= 3:
            for edge, jump, around in (("head", d[0], d[1:4]), ("tail", d[-1], d[-4:-1])):
                motion = float(np.median(around)) if len(around) else 0.0
                if jump >= EDGE_JUMP and jump >= EDGE_RATIO * motion:
                    if edge == "head":
                        lines.append(_line("!", "broken_first", f"битый первый кадр (скачок {jump:.0f} при движении "
                                                                f"{motion:.1f}) — срежь 1 кадр", 0.0))
                        trim["head_frames"] = max(trim["head_frames"], 1)
                    else:
                        lines.append(_line("!", "broken_last", f"битый последний кадр (скачок {jump:.0f} при движении "
                                                               f"{motion:.1f}) — срежь 1 кадр", (n - 1) / fps))
                        trim["tail_sec"] = max(trim["tail_sec"], round(1 / fps, 3))
        # Склейки внутри: резкий скачок против окрестности (края — выше, там «битый кадр»).
        cuts = []
        for i in range(1, len(d) - 1):
            window = np.concatenate([d[max(0, i - 4):i], d[i + 1:i + 5]])
            local = float(np.median(window)) if len(window) else 0.0
            if d[i] >= CUT_MIN and d[i] >= CUT_RATIO * max(local, 1.0):
                cuts.append((i + 1) / fps)
        expected = [float(x) for x in (expected_cuts or [])]
        matched: set[int] = set()
        for t in cuts:
            hit = next((k for k, e in enumerate(expected) if k not in matched and abs(e - t) <= CUT_TOL_SEC), None)
            if hit is None:
                lines.append(_line("✗", "cut", f"лишняя склейка внутри плана на {t:.2f} с", t))
            else:
                matched.add(hit)
        for k, e in enumerate(expected):
            if k not in matched:
                lines.append(_line("✗", "missing_cut", f"нет ожидаемой склейки около {e:.2f} с", e))
    if first_frame is not None:
        h, w = frames.shape[1:3]
        ref = _fit_gray(np.asarray(first_frame), w, h)
        diff = float(np.abs(frames[0] - ref).mean())
        if diff > FIRST_FRAME_MAX:
            lines.append(_line("✗", "first_frame", f"первый кадр не совпадает с заданным стартом (разница {diff:.0f} > "
                                                   f"{FIRST_FRAME_MAX:g})", 0.0))
        else:
            lines.append(_line("✓", "first_frame", f"первый кадр совпадает со стартом (разница {diff:.1f})", 0.0))
    if not any(l["mark"] in ("✗", "!") for l in lines):
        lines.append(_line("✓", "clean", "чёрных кадров, застываний, битых краёв и лишних склеек нет"))
    verdict = "✗" if any(l["mark"] == "✗" for l in lines) else "!" if any(l["mark"] == "!" for l in lines) else "✓"
    return {"ok": verdict != "✗", "verdict": verdict, "lines": lines, "trim": trim, "score": SCORE_BY_MARK[verdict],
            "frames": n, "fps": round(fps, 3), "duration": round(n / fps, 3)}


def _probe(video: Path) -> tuple[int, int, float]:
    proc = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                           "stream=width,height,r_frame_rate,avg_frame_rate", "-of", "json", str(video)],
                          capture_output=True, text=True, timeout=60, check=False)
    data = json.loads(proc.stdout or "{}").get("streams") or [{}]
    s = data[0]

    def rate(v: str) -> float:
        try:
            a, b = str(v or "0/1").split("/")
            return float(a) / float(b) if float(b) else 0.0
        except (ValueError, ZeroDivisionError):
            return 0.0

    fps = rate(s.get("avg_frame_rate")) or rate(s.get("r_frame_rate")) or 24.0
    return int(s.get("width") or 0), int(s.get("height") or 0), fps


def decode_gray(video: Path, width: int = THUMB_W) -> tuple[np.ndarray, float]:
    """Все кадры видео — серые, ширина ``width`` (высота по пропорции, чётная). (кадры, fps)."""
    w0, h0, fps = _probe(video)
    if not w0 or not h0:
        raise ValueError("видео не читается (ffprobe)")
    h = max(2, int(round(width * h0 / w0 / 2)) * 2)
    proc = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"scale={width}:{h},format=gray",
                           "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=300, check=False)
    raw = np.frombuffer(proc.stdout, dtype=np.uint8)
    count = len(raw) // (width * h)
    return raw[:count * width * h].reshape(count, h, width), fps


def image_gray(path: Path) -> np.ndarray:
    from PIL import Image

    with Image.open(path) as img:
        return np.asarray(img.convert("L"), dtype=np.float32)


def check_file(video: Path, first_frame: Path | None = None, expected_cuts: list[float] | None = None) -> dict:
    frames, fps = decode_gray(video)
    first = image_gray(first_frame) if first_frame is not None and Path(first_frame).is_file() else None
    return analyze(frames, fps, expected_cuts, first)


def check_ref(store: Any, ref_id: int) -> dict:
    """Проверить видео-версию плана и сохранить итог в версию (``takecheck``). Бесплатно."""
    import time

    from app import aivideo as V
    from app.aivideo_jobs import get_job
    from app.aivideo_prompts import _asset_path

    ref = V.get_ref(store, ref_id)
    video = _asset_path(store, ref)
    if video is None:
        raise V.AivError("файла видео нет")
    first = None
    if ref.get("job_id"):
        try:
            start_id = get_job(store, int(ref["job_id"]))["params"].get("start_ref_id")
            first = _asset_path(store, V.get_ref(store, int(start_id))) if start_id else None
        except KeyError:
            first = None
    out = check_file(video, first, [])
    out["checked_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    store.db.execute("UPDATE aiv_refs SET takecheck_json = ? WHERE id = ?",
                     (json.dumps(out, ensure_ascii=False), int(ref_id)))
    return out
