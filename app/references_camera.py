"""Движение камеры по планам и плотность надписей — замеры для разбора референса (``app/references_analyze.py``) и
сравнения нашего клипа с ним (``app/reference_compare.py``). Идея — ReelMimic ``analyze.py`` (MIT), код и пороги свои.

**Камера.** На каждый план — пачки подряд идущих кадров (``CAM_PAIRS`` пар, у длинного плана две пачки по
``CAM_BURST_LONG``) на ширине ``CAM_W``, плотный оптический поток Фарнебэка (OpenCV) между соседними кадрами. По
текстурным пикселям (градиент сильнее ``TEXTURE_GRAD``) — аффинная модель с одним отсевом выбросов (движущийся
герой не тянет камеру за собой): сдвиг (доля ширины в секунду), масштаб (дивергенция, доля в секунду), поворот
(рад/с) и дрожь — средняя разница сдвига у соседних пар. Ярлык: ``static`` стоит, ``push_in`` наезд, ``pull_out``
отъезд, ``pan_left`` / ``pan_right`` панорама влево/вправо, ``tilt_up`` / ``tilt_down`` вверх/вниз, ``roll`` крен,
``shake`` тряска; скорость — стоит / медленно / средне / быстро. Направление — камеры: картинка уехала влево —
камера пошла вправо.

**Надписи.** Распознавания текста в сервисе нет. Грубая оценка по картинке: строки контрастных штрихов
(морфологический градиент → Otsu → горизонтальное слияние → прямоугольники высотой 1.2–12 % кадра, вытянутые,
плотные). Одна и та же мерка для референса и для нашего рендера — сравнивать можно, читать надписи — нет.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------- пороги (один блок)
CAM_W = 320  # ширина кадра для потока
CAM_MAX_FPS = 30.0
CAM_PAIRS = 10  # пар кадров подряд на короткий план
CAM_BURST_LONG = 5  # у плана длиннее CAM_LONG_SEC — две пачки по столько пар (на 1/3 и 2/3)
CAM_LONG_SEC = 2.0
CAM_EDGE_SEC = 0.1  # края плана (переход, склейка) не берём
CAM_MIN_SHOT_SEC = 0.3  # короче — «короткий», камеру не судим
CAM_MAX_SHOTS = 60
TEXTURE_GRAD = 12.0  # пиксель «текстурный»: модуль градиента Собеля больше (яркость 0..255)
TEXTURE_MIN_POINTS = 40  # меньше текстурных точек — пару не судим (ровная заливка)
STATIC_SPEED = 0.03  # сдвиг меньше 3 % ширины в секунду — камера стоит
SLOW_SPEED, MEDIUM_SPEED = 0.10, 0.30  # дальше — медленно / средне / быстро
ZOOM_MIN = 0.04  # масштаб меняется на 4 %/с и больше — наезд/отъезд
ROLL_MIN = 0.06  # рад/с (≈ 3.4°/с) — крен
SHAKE_JITTER = 0.20  # средняя |Δ сдвига| соседних пар, доля ширины в секунду…
SHAKE_RATIO = 1.2  # …и больше среднего сдвига во столько раз — тряска, а не панорама
TEXT_FRAMES = 16  # кадров на оценку надписей
TEXT_MIN_AREA = 0.004  # кадр «с надписью», если строки занимают ≥ 0.4 % площади
TEXT_LINE_H = (0.012, 0.12)  # высота строки в долях кадра
TEXT_MIN_FILL = 0.5  # доля строки, залитая после слияния штрихов
TEXT_MIN_STROKES = 0.15  # доля пикселей-штрихов в строке

MOVE_LABELS = {"static": "стоит", "push_in": "наезд", "pull_out": "отъезд", "pan_left": "панорама влево",
               "pan_right": "панорама вправо", "tilt_up": "панорама вверх", "tilt_down": "панорама вниз",
               "roll": "крен", "shake": "тряска"}
SPEED_LABELS = {"static": "стоит", "slow": "медленно", "medium": "средне", "fast": "быстро"}


# =============================================================== поток и классификация (чистые функции)


def affine_motion(flow: Any, gray: Any) -> tuple[float, float, float, float] | None:
    """Поток ``(h, w, 2)`` и кадр → (tx, ty в px за кадр, zoom, rot за кадр) по текстурным пикселям; None — мало
    текстуры. Один отсев: точки с остатком больше 2.5 медианы (движущийся объект) выбрасываются."""
    import cv2
    import numpy as np

    h, w = gray.shape[:2]
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    step = 4
    ys, xs = np.mgrid[2:h - 2:step, 2:w - 2:step]
    keep = np.hypot(gx[ys, xs], gy[ys, xs]) / 8.0 > TEXTURE_GRAD
    if int(keep.sum()) < TEXTURE_MIN_POINTS:
        return None
    x = (xs[keep] - w / 2).astype(np.float32)
    y = (ys[keep] - h / 2).astype(np.float32)
    u = flow[ys, xs, 0][keep]
    v = flow[ys, xs, 1][keep]
    a = np.stack([np.ones_like(x), x, y], 1)
    sel = np.ones(x.size, dtype=bool)
    for _ in range(2):
        pu, *_ = np.linalg.lstsq(a[sel], u[sel], rcond=None)
        pv, *_ = np.linalg.lstsq(a[sel], v[sel], rcond=None)
        res = np.hypot(a @ pu - u, a @ pv - v)
        med = float(np.median(res[sel]))
        nxt = res <= max(2.5 * med, 0.25)
        if nxt.sum() < TEXTURE_MIN_POINTS or nxt.sum() == sel.sum():
            break
        sel = nxt
    return float(pu[0]), float(pv[0]), float((pu[1] + pv[2]) / 2), float((pv[1] - pu[2]) / 2)


def classify(pairs: list[list[tuple[float, float, float, float]]], fps: float, width: int) -> dict:
    """Пачки пар (tx, ty, zoom, rot за кадр) → движение плана: ``{move, label, speed, speed_label, pan, zoom, roll,
    jitter}`` (pan/jitter — доля ширины в секунду, zoom — доля в секунду, roll — рад/с)."""
    import numpy as np

    flat = [p for burst in pairs for p in burst]
    if not flat:
        return {"move": None, "label": "не судим", "speed": None, "speed_label": "", "pairs": 0}
    arr = np.asarray(flat, dtype=np.float64)
    tx, ty = arr[:, 0].mean() / width * fps, arr[:, 1].mean() / width * fps
    zoom, rot = arr[:, 2].mean() * fps, arr[:, 3].mean() * fps
    steps = []
    for burst in pairs:
        b = np.asarray(burst, dtype=np.float64)
        if len(b) >= 2:
            steps += list(np.hypot(np.diff(b[:, 0]), np.diff(b[:, 1])) / width * fps)
    jitter = float(np.mean(steps)) if steps else 0.0
    speed = float(np.hypot(tx, ty))
    zoom_edge = abs(zoom) * 0.5  # край кадра при масштабе уезжает на половину ширины × zoom
    if jitter >= SHAKE_JITTER and jitter >= SHAKE_RATIO * speed:
        move = "shake"
    elif abs(zoom) >= ZOOM_MIN and zoom_edge >= 0.6 * speed:
        move = "push_in" if zoom > 0 else "pull_out"
    elif speed >= STATIC_SPEED:
        if abs(tx) >= abs(ty):
            move = "pan_right" if tx < 0 else "pan_left"
        else:
            move = "tilt_down" if ty < 0 else "tilt_up"
    elif abs(rot) >= ROLL_MIN:
        move = "roll"
    else:
        move = "static"
    amount = max(speed, zoom_edge, abs(rot) * 0.5, jitter if move == "shake" else 0.0)
    speed_key = ("static" if move == "static" else "slow" if amount < SLOW_SPEED else
                 "medium" if amount < MEDIUM_SPEED else "fast")
    return {"move": move, "label": MOVE_LABELS[move], "speed": speed_key, "speed_label": SPEED_LABELS[speed_key],
            "pan": [round(float(tx), 3), round(float(ty), 3)], "zoom": round(float(zoom), 3),
            "roll": round(float(rot), 3), "jitter": round(jitter, 3), "pairs": len(flat)}


def _bursts(start: float, end: float, fps: float) -> list[tuple[int, int]]:
    """Номера кадров пачек плана [start, end): [(первый, последний)] — подряд идущие кадры."""
    a, b = start + CAM_EDGE_SEC, end - CAM_EDGE_SEC
    if b - a < CAM_MIN_SHOT_SEC - 2 * CAM_EDGE_SEC:
        return []
    if end - start > CAM_LONG_SEC:
        n = CAM_BURST_LONG + 1
        out = []
        for share in (1 / 3, 2 / 3):
            mid = int(round((start + share * (end - start)) * fps))
            out.append((mid - n // 2, mid - n // 2 + n - 1))
        return out
    n = min(CAM_PAIRS + 1, max(2, int((b - a) * fps)))
    mid = int(round((a + b) / 2 * fps))
    return [(mid - n // 2, mid - n // 2 + n - 1)]


def shot_moves(path: Path, cut_times: list[float], duration: float, *, fps: float | None = None,
               timeout: int = 600) -> dict:
    """Движение камеры каждого плана файла: ``{"shots": [{n, start, len, move, label, speed, …}], "share": {move:
    доля планов}, "moving_share", "judged"}``. Один проход ffmpeg (только нужные кадры, ширина ``CAM_W``)."""
    import cv2
    import numpy as np

    from app.clip_qc import probe

    info = probe(Path(path))
    rate = min(float(fps or info["fps"] or 25.0), CAM_MAX_FPS)
    w0, h0 = int(info["width"] or 1080), int(info["height"] or 1920)
    w, h = CAM_W, max(16, int(round(CAM_W * h0 / max(1, w0) / 2)) * 2)
    edges = [0.0, *[float(t) for t in cut_times if 0 < float(t) < duration], float(duration)]
    shots = [(a, b) for a, b in zip(edges[:-1], edges[1:]) if b - a > 0.04][:CAM_MAX_SHOTS]
    plan = [(i, _bursts(a, b, rate)) for i, (a, b) in enumerate(shots)]
    wanted: dict[int, tuple[int, int]] = {}  # кадр → (план, пачка)
    for i, bursts in plan:
        for j, (f0, f1) in enumerate(bursts):
            for f in range(max(0, f0), f1 + 1):
                wanted.setdefault(f, (i, j))
    found: dict[int, list[list[tuple]]] = {i: [[] for _ in bursts] for i, bursts in plan}
    if wanted:
        ranges = []
        for f in sorted(wanted):
            if ranges and f == ranges[-1][1] + 1:
                ranges[-1][1] = f
            else:
                ranges.append([f, f])
        expr = "+".join(f"between(n,{a},{b})" for a, b in ranges)
        cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-an", "-sn", "-vf",
               f"fps={rate:g},select='{expr}',scale={w}:{h}:flags=area,format=gray", "-fps_mode", "passthrough",
               "-f", "rawvideo", "-pix_fmt", "gray", "-"]
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"кадры для камеры не сняты: {proc.stderr.decode('utf-8', 'replace')[-200:]}")
        size = w * h
        order = sorted(wanted)
        frames = [np.frombuffer(proc.stdout[k * size:(k + 1) * size], dtype=np.uint8).reshape(h, w)
                  for k in range(min(len(order), len(proc.stdout) // size))]
        prev_f, prev = None, None
        for f, img in zip(order, frames):
            if prev is not None and f == prev_f + 1 and wanted[f] == wanted[prev_f]:
                flow = cv2.calcOpticalFlowFarneback(prev, img, None, 0.5, 4, 15, 3, 5, 1.2, 0)
                motion = affine_motion(flow, prev)
                if motion is not None:
                    i, j = wanted[f]
                    found[i][j].append(motion)
            prev_f, prev = f, img
    out_shots = []
    counts: dict[str, int] = {}
    for i, (a, b) in enumerate(shots):
        cls = classify(found.get(i) or [], rate, w)
        out_shots.append({"n": i, "start": round(a, 2), "len": round(b - a, 2), **cls})
        if cls["move"]:
            counts[cls["move"]] = counts.get(cls["move"], 0) + 1
    judged = sum(counts.values())
    share = {k: round(v / judged, 3) for k, v in sorted(counts.items(), key=lambda kv: -kv[1])} if judged else {}
    moving = round(1.0 - share.get("static", 0.0), 3) if judged else None
    return {"shots": out_shots, "share": share, "moving_share": moving, "judged": judged, "fps": rate,
            "summary": camera_summary(share, moving)}


def camera_summary(share: dict, moving: float | None) -> str:
    """«камера двигается в 60 % планов: наезд 40 %, панорама вправо 20 %»."""
    if moving is None:
        return "камеру не судили: планы короче 0.3 с или без текстуры"
    moves = [f"{MOVE_LABELS.get(k, k)} {v * 100:.0f} %" for k, v in share.items() if k != "static"]
    if not moves:
        return "камера стоит во всех планах"
    return f"камера двигается в {moving * 100:.0f} % планов: " + ", ".join(moves[:4])


# =============================================================== надписи (грубая оценка)


def text_area(rgb: Any) -> float:
    """Доля площади кадра под строками, похожими на надпись (0..1). Не распознавание — мерка «есть ли текст»."""
    import cv2
    import numpy as np

    gray = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    grad = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    _t, bw = cv2.threshold(grad, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    if float(bw.mean()) / 255 > 0.5:  # шум: Otsu на ровной картинке
        return 0.0
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(5, w // 18), max(3, h // 160)))
    joined = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, kernel)
    contours, _h = cv2.findContours(joined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    area = 0
    lo, hi = TEXT_LINE_H[0] * h, TEXT_LINE_H[1] * h
    for c in contours:
        x, y, cw, ch = cv2.boundingRect(c)
        if not lo <= ch <= hi or cw < 2 * ch or cw > 0.98 * w:
            continue
        fill = float(joined[y:y + ch, x:x + cw].mean()) / 255  # строка сплошная после слияния…
        strokes = float(bw[y:y + ch, x:x + cw].mean()) / 255  # …и в ней много штрихов
        if fill >= TEXT_MIN_FILL and strokes >= TEXT_MIN_STROKES:
            area += cw * ch
    return round(min(1.0, area / float(w * h)), 4)


def text_density(path: Path, info: dict | None = None, n: int = TEXT_FRAMES) -> dict:
    """Надписи по ``n`` кадрам равномерно: ``{"frames_share": доля кадров с надписью, "area": средняя площадь}``."""
    from app.clip_qc import probe
    from app.clip_qc_sheet import grab_frames, sheet_times

    info = info or probe(Path(path))
    frames, _size = grab_frames(Path(path), info, sheet_times(float(info["duration"] or 0), tiles=n))
    if not frames:
        return {"frames_share": None, "area": None, "frames": 0}
    areas = [text_area(f) for f in frames]
    return {"frames_share": round(sum(1 for a in areas if a >= TEXT_MIN_AREA) / len(areas), 3),
            "area": round(sum(areas) / len(areas), 4), "frames": len(areas),
            "note": "оценка по картинке (контрастные строки), не распознавание"}


__all__ = ["MOVE_LABELS", "SPEED_LABELS", "affine_motion", "classify", "shot_moves", "camera_summary", "text_area",
           "text_density"]
