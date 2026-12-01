"""Начало ролика по звуку и «движение встало» в части кадра — для проверки готового файла (``app/clip_qc.py``).

Идеи — agent-video-toolkit ``docs/qc.md`` (MIT), код и пороги свои. Только ffmpeg и numpy, без LLM.

* ``first_sound`` — первый слышимый звук (окно ``FIRST_SOUND_WIN`` громче ``FIRST_SOUND_DBFS``: голос, удар, музыка)
  позже ``FIRST_SOUND_MAX_SEC``. У вертикали (шортсы, TikTok, Reels) — ✗ P1: первую секунду листают по звуку;
  у горизонтали — ! P2.
* ``quiet_open`` — первые ``OPEN_SEC`` с тише медианы ролика больше чем на ``QUIET_OPEN_LU`` (моментальная громкость
  ebur128, 400 мс, тот же замер, что у «Громкости») — ! P2. Ролик короче ``QUIET_OPEN_MIN_CLIP`` не судим; если
  начало немое целиком, это уже ``first_sound``.
* ``part_freeze`` — «движение встало»: зона кадра (сетка ``ZONE_COLS``×``ZONE_ROWS`` поверх 40×40 клеток сканера
  застывших) двигалась хотя бы ``PART_PRIOR_MIN_SEC`` (в том же плане), потом стоит ≥ ``PART_FREEZE_MIN_SEC``, а
  остальной кадр идёт дальше (двигаются ≥ ``PART_OTHERS_MIN`` других зон). Типичный брак: видео-вставка кончилась
  и держит последний кадр, анимация слоя оборвалась. Нарочно неподвижное не судим: полоса субтитров, углы под
  логотип, чёрные поля (letterbox — клетки, что весь ролик тёмные и не меняются), слои клипа (текст, стикеры,
  плашки — ``mask_at`` клипа) и список ``ignore_regions`` клипа ``[[x0, y0, x1, y1]]`` в долях кадра.
  Это эвристика: живой объект, ушедший из зоны, тоже «встаёт» — поэтому ! P2 и «проверь глазами».

Время — секунды готового файла. Находки — формат ``clip_qc.finding``: «проблема → правка с числами».
"""

from __future__ import annotations

import math
import subprocess
from pathlib import Path
from typing import Any, Callable

# ---------------------------------------------------------------- пороги (один блок)
# звук
FIRST_SOUND_DBFS = -40.0  # окно громче — «звук пошёл»
FIRST_SOUND_WIN = 0.02  # с, окно RMS
FIRST_SOUND_MAX_SEC = 1.0  # первый звук позже — брак крючка
FIRST_SOUND_SCAN_SEC = 10.0  # дальше не ищем: «звука нет в первые 10 с»
FIRST_SOUND_RATE = 16000
OPEN_SEC = 2.0  # «начало» для тихого начала
QUIET_OPEN_LU = 8.0  # начало тише медианы ролика больше чем на столько
QUIET_OPEN_MIN_CLIP = 4.0  # короче — начало и есть половина ролика, не судим
QUIET_MEDIAN_MIN = -50.0  # медиана ролика тише — ролик почти немой, тихое начало не судим
LOUD_FLOOR = -70.0  # тишина в ebur128 (−120.7) считается так
# «движение встало»
PART_FPS = 10  # кадров в секунду (сетка сканера застывших, app/quality_lint_freeze.FREEZE_FPS)
PART_GRID = 40  # клеток по стороне
ZONE_COLS, ZONE_ROWS = 5, 8  # зоны: 20 % ширины × 12.5 % высоты
PART_FREEZE_MIN_SEC = 2.0
PART_STILL_DIFF = 3.0  # клетка «сдвинулась» относительно опорного кадра отрезка (яркость 0..255)
PART_STILL_SHARE = 0.05  # зона стоит: сдвинулось не больше этой доли её открытых клеток
PART_MOVE_DIFF = 3.0  # клетка движется: разница с прошлым кадром (0.1 с) больше
PART_MOVE_SHARE = 0.15  # зона движется: движется хотя бы эта доля её открытых клеток
PART_PRIOR_SEC = 3.0  # окно «до»: сколько смотрим назад от начала стоянки
PART_PRIOR_MIN_SEC = 1.0  # и в том же плане до стоянки должно быть хотя бы столько
PART_PRIOR_MOVING = 0.5  # из них зона двигалась хотя бы в такой доле кадров
PART_OTHERS_MIN = 2  # во время стоянки двигается хотя бы столько других зон (медиана по отрезку)
PART_ZONE_OPEN_MIN = 0.5  # зону судим, если открыто хотя бы столько её клеток
PART_FLAT_STD = 4.0  # ровная заливка в зоне (после ухода объекта — фон) не судится
PART_CUT_MAD = 12.0  # склейка: средняя разница всего кадра с прошлым больше и в 3 раза больше обычной
PART_MAX_SAMPLES = 12000  # 20 мин при 10 к/с (≈19 МБ клеток); длиннее — не судим
PART_MAX_FINDINGS = 5
# маски нарочно неподвижного (доли кадра)
SUB_BAND_V = (0.60, 0.88)  # полоса субтитров у вертикали
SUB_BAND_H = (0.78, 0.97)  # и у горизонтали
LOGO_CORNER = (0.18, 0.10)  # угол под логотип: ширина, высота
LETTERBOX_RANGE = 4.0  # клетка весь ролик почти не меняется…
LETTERBOX_LUMA = 24.0  # …и тёмная — поле, не судим
MAX_IGNORE = 12

_COL_NAMES = ("слева у края", "слева", "по центру", "справа", "справа у края")


def _finding(check: str, status: str, text: str, **extra: Any) -> dict:
    from app.clip_qc import finding

    return finding(check, status, text, **extra)


# =============================================================== звук: первый звук и тихое начало


def first_sound(path: Path, scan_sec: float = FIRST_SOUND_SCAN_SEC, timeout: int = 120) -> dict | None:
    """Первое окно ``FIRST_SOUND_WIN`` громче ``FIRST_SOUND_DBFS`` (RMS, моно 16 кГц) в первые ``scan_sec`` с:
    ``{"t": с или None, "scanned": с, "peak_dbfs": громче всего за просмотренное}``; None — звук не декодируется."""
    import numpy as np

    try:
        proc = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-t", f"{scan_sec:.3f}", "-i", str(path), "-vn", "-sn",
                               "-ac", "1", "-ar", str(FIRST_SOUND_RATE), "-f", "s16le", "-"],
                              capture_output=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    x = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    win = max(1, int(FIRST_SOUND_RATE * FIRST_SOUND_WIN))
    count = x.size // win
    if count == 0:
        return {"t": None, "scanned": 0.0, "peak_dbfs": None}
    rms = np.sqrt(np.mean(x[: count * win].reshape(count, win) ** 2, axis=1))
    db = 20.0 * np.log10(rms + 1e-9)
    loud = np.nonzero(db >= FIRST_SOUND_DBFS)[0]
    return {"t": round(float(loud[0]) * FIRST_SOUND_WIN, 2) if loud.size else None,
            "scanned": round(count * FIRST_SOUND_WIN, 2), "peak_dbfs": round(float(db.max()), 1)}


def opening_loudness(series: list[tuple[float, float]]) -> dict | None:
    """Моментальная громкость ebur128 → ``{"open_lufs", "median_lufs", "below_lu"}`` (начало — окна, что кончаются
    до ``OPEN_SEC``; медиана — всего ролика; тишина — ``LOUD_FLOOR``). None — мало замеров."""
    import numpy as np

    vals = [(t, max(LOUD_FLOOR, m if math.isfinite(m) else LOUD_FLOOR)) for t, m in series or [] if t >= 0.4 - 1e-6]
    head = [m for t, m in vals if t <= OPEN_SEC + 1e-6]
    if len(head) < 5 or len(vals) < 2 * len(head):
        return None
    median = float(np.median([m for _, m in vals]))
    opening = float(10.0 * np.log10(np.mean([10 ** (m / 10.0) for m in head])))
    return {"open_lufs": round(opening, 1), "median_lufs": round(median, 1), "below_lu": round(median - opening, 1)}


def opening_findings(path: Path, info: dict, loud: dict | None, *, vertical: bool) -> tuple[list[dict], list[str]]:
    """Находки ``first_sound`` и ``quiet_open`` и что не проверено."""
    if not info.get("has_audio"):
        return [], ["первый звук и тихое начало — звука нет"]
    out: list[dict] = []
    first = first_sound(path)
    if first is None:
        return [], ["первый звук и тихое начало — звук не декодировался"]
    t = first["t"]
    status, prio = ("fail", "P1") if vertical else ("warn", "P2")
    if t is None:
        out.append(_finding("first_sound", status,
                            f"в первые {first['scanned']:.1f} с нет звука громче {FIRST_SOUND_DBFS:g} dBFS (громче всего "
                            f"{first['peak_dbfs']} dBFS) → поставь звук в первые 0.3 с: удар, вдох, первое слово или "
                            "музыку; немое начало пролистывают", t=0.0, until=first["scanned"], value=first["scanned"],
                            unit="с", limit=FIRST_SOUND_MAX_SEC, priority=prio))
    elif t > FIRST_SOUND_MAX_SEC:
        out.append(_finding("first_sound", status,
                            f"первый звук на {t:.2f} с (норма ≤ {FIRST_SOUND_MAX_SEC:g} с, порог {FIRST_SOUND_DBFS:g} "
                            f"dBFS) → сдвинь звук раньше на {t - 0.2:.2f} с или поставь удар/вдох/музыку в 0.0–0.3 с"
                            + ("; первые 2 с тишина" if t >= OPEN_SEC else ""),
                            t=0.0, until=t, value=t, unit="с", limit=FIRST_SOUND_MAX_SEC, priority=prio))
    else:
        out.append(_finding("first_sound", "ok", f"первый звук на {t:.2f} с (норма ≤ {FIRST_SOUND_MAX_SEC:g} с)",
                            t=t, value=t, unit="с", limit=FIRST_SOUND_MAX_SEC))
    duration = float(info.get("duration") or 0)
    if t is not None and t >= OPEN_SEC:
        return out, []  # немое начало целиком — уже «первый звук»
    if duration < QUIET_OPEN_MIN_CLIP:
        return out, [f"тихое начало — ролик короче {QUIET_OPEN_MIN_CLIP:g} с"]
    measured = opening_loudness((loud or {}).get("momentary") or [])
    if measured is None:
        return out, ["тихое начало — нет моментальной громкости ebur128"]
    if measured["median_lufs"] <= QUIET_MEDIAN_MIN:
        return out, [f"тихое начало — ролик почти немой (медиана {measured['median_lufs']:g} LUFS)"]
    below = measured["below_lu"]
    if below > QUIET_OPEN_LU:
        out.append(_finding("quiet_open", "warn",
                            f"первые {OPEN_SEC:g} с — {measured['open_lufs']:g} LUFS, медиана ролика "
                            f"{measured['median_lufs']:g} LUFS: начало тише на {below:.1f} LU (порог {QUIET_OPEN_LU:g}) "
                            f"→ подними начало на ~{below - 2:.0f} дБ (громкость куска/звука, auto_mix) или начни с "
                            "громкого звука", t=0.0, until=OPEN_SEC, value=below, unit="LU", limit=QUIET_OPEN_LU,
                            priority="P2"))
    else:
        how = f"тише на {below:.1f} LU" if below > 0 else f"громче на {-below:.1f} LU"
        out.append(_finding("quiet_open", "ok", f"начало {measured['open_lufs']:g} LUFS при медиане "
                            f"{measured['median_lufs']:g} LUFS ({how}, порог {QUIET_OPEN_LU:g})", value=below, unit="LU",
                            limit=QUIET_OPEN_LU))
    return out, []


# =============================================================== «движение встало»


class PartCollector:
    """Клетки 40×40 сканера застывших (по ``PART_FPS`` в секунду) — копятся uint8 для разбора по зонам."""

    def __init__(self) -> None:
        self.cells: list[Any] = []
        self.overflow = False

    def add(self, cells: Any) -> None:
        import numpy as np

        if len(self.cells) >= PART_MAX_SAMPLES:
            self.overflow = True
            return
        self.cells.append(np.clip(np.asarray(cells, dtype=np.float32), 0, 255).astype(np.uint8))


def normalize_regions(raw: Any) -> list[list[float]]:
    """``[[x0, y0, x1, y1]]`` или ``[{x, y, w, h}]`` в долях кадра → чистый список (до ``MAX_IGNORE``)."""
    out: list[list[float]] = []
    for item in raw or []:
        try:
            if isinstance(item, dict):
                x0, y0 = float(item.get("x", item.get("x0"))), float(item.get("y", item.get("y0")))
                x1 = float(item["x1"]) if item.get("x1") is not None else x0 + float(item.get("w"))
                y1 = float(item["y1"]) if item.get("y1") is not None else y0 + float(item.get("h"))
            else:
                x0, y0, x1, y1 = (float(v) for v in item)
        except (TypeError, ValueError, KeyError):
            continue
        x0, x1 = sorted((min(1.0, max(0.0, x0)), min(1.0, max(0.0, x1))))
        y0, y1 = sorted((min(1.0, max(0.0, y0)), min(1.0, max(0.0, y1))))
        if x1 - x0 >= 0.01 and y1 - y0 >= 0.01:
            out.append([round(x0, 3), round(y0, 3), round(x1, 3), round(y1, 3)])
    return out[:MAX_IGNORE]


def _rect_mask(rect: list[float] | tuple, size: int = PART_GRID) -> Any:
    import numpy as np

    mask = np.zeros((size, size), dtype=bool)
    x0, y0, x1, y1 = rect
    c0, c1 = int(math.floor(x0 * size)), int(math.ceil(x1 * size))
    r0, r1 = int(math.floor(y0 * size)), int(math.ceil(y1 * size))
    mask[max(0, r0):min(size, r1), max(0, c0):min(size, c1)] = True
    return mask


def static_mask(cells: Any, *, vertical: bool, ignore: list[list[float]]) -> tuple[Any, list[str]]:
    """Клетки, нарочно неподвижные весь ролик: полоса субтитров, углы под логотип, чёрные поля, ``ignore``."""
    import numpy as np

    lo, hi = SUB_BAND_V if vertical else SUB_BAND_H
    cw, ch = LOGO_CORNER
    rects = [(0.0, lo, 1.0, hi), (0.0, 0.0, cw, ch), (1 - cw, 0.0, 1.0, ch), (0.0, 1 - ch, cw, 1.0),
             (1 - cw, 1 - ch, 1.0, 1.0)]
    mask = np.zeros((PART_GRID, PART_GRID), dtype=bool)
    for rect in rects + [tuple(r) for r in ignore]:
        mask |= _rect_mask(rect)
    used = ["полоса субтитров", "углы под логотип"] + (["ignore_regions клипа"] if ignore else [])
    stack = np.asarray(cells)
    rng = stack.max(axis=0).astype(np.int16) - stack.min(axis=0).astype(np.int16)
    letterbox = (rng <= LETTERBOX_RANGE) & (stack.mean(axis=0) <= LETTERBOX_LUMA)
    if letterbox.any():
        used.append(f"чёрные поля ({letterbox.mean() * 100:.0f} % кадра)")
    return mask | letterbox, used


def _zone_slices(z: int) -> tuple[slice, slice]:
    r, c = divmod(z, ZONE_COLS)
    rs, cs = PART_GRID // ZONE_ROWS, PART_GRID // ZONE_COLS
    return slice(r * rs, (r + 1) * rs), slice(c * cs, (c + 1) * cs)


def _cuts(cells: Any) -> Any:
    import numpy as np

    n = len(cells)
    gm = np.zeros(n, dtype=np.float32)
    for k in range(1, n):
        gm[k] = float(np.abs(cells[k].astype(np.int16) - cells[k - 1].astype(np.int16)).mean())
    cut = np.zeros(n, dtype=bool)
    for k in range(1, n):
        base = float(np.median(gm[max(1, k - 10):k])) if k > 1 else 0.0
        cut[k] = gm[k] >= PART_CUT_MAD and gm[k] >= 3.0 * base + 1.0
    return cut


def find_part_freezes(cells: Any, *, vertical: bool = True, fps: float = PART_FPS, ignore: Any = None,
                      skip_at: Callable[[float], bool] | None = None,
                      mask_at: Callable[[float], Any] | None = None) -> dict:
    """Клетки ``(n, 40, 40)`` → ``{"runs": [{zones, box, start, end, duration, others}], "masked": [...]}``."""
    import numpy as np

    cells = np.asarray(cells)
    n = len(cells)
    ignore = normalize_regions(ignore)
    if n < int(PART_FREEZE_MIN_SEC * fps) + 2:
        return {"runs": [], "masked": [], "zones_judged": 0}
    fixed, used = static_mask(cells, vertical=vertical, ignore=ignore)
    times = np.arange(n) / fps
    skip = np.array([bool(skip_at(float(t))) for t in times]) if skip_at is not None else np.zeros(n, dtype=bool)
    layer = None
    if mask_at is not None:
        layer = np.zeros((n, PART_GRID, PART_GRID), dtype=bool)
        for k, t in enumerate(times):
            m = mask_at(float(t))
            if m is not None and getattr(m, "shape", None) == (PART_GRID, PART_GRID):
                layer[k] = m
        used.append("слои клипа (текст, стикеры, плашки)")
    cut = _cuts(cells)
    breaks = skip | cut  # отрезки и «до» не переходят через склейку и нарочную паузу
    zones = ZONE_COLS * ZONE_ROWS
    moving = np.zeros((zones, n), dtype=bool)
    judged = np.zeros((zones, n), dtype=bool)
    raw_runs: list[tuple[int, int, int]] = []  # (зона, первый, последний)
    for z in range(zones):
        rs, cs = _zone_slices(z)
        sub = cells[:, rs, cs].reshape(n, -1).astype(np.float32)
        fixed_z = fixed[rs, cs].ravel()
        open_z = np.broadcast_to(~fixed_z, sub.shape).copy()
        if layer is not None:
            open_z &= ~layer[:, rs, cs].reshape(n, -1)
        share_open = open_z.mean(axis=1)
        judged[z] = (share_open >= PART_ZONE_OPEN_MIN) & ~skip
        diff = np.zeros_like(sub)
        diff[1:] = np.abs(sub[1:] - sub[:-1])
        moved = (diff > PART_MOVE_DIFF) & open_z
        cnt = np.maximum(open_z.sum(axis=1), 1)
        moving[z] = judged[z] & ~cut & (moved.sum(axis=1) / cnt >= PART_MOVE_SHARE)
        anchor = None
        last = None
        for k in range(n):
            if not judged[z, k] or breaks[k]:
                if anchor is not None and last is not None:
                    raw_runs.append((z, anchor, last))
                anchor = k if judged[z, k] and not skip[k] else None
                last = None
                continue
            if anchor is None:
                anchor, last = k, None
                continue
            both = open_z[k] & open_z[anchor]
            if both.sum() == 0:
                continue
            still = float((np.abs(sub[k] - sub[anchor]) > PART_STILL_DIFF)[both].mean()) <= PART_STILL_SHARE
            if still:
                last = k
            else:
                if last is not None:
                    raw_runs.append((z, anchor, last))
                anchor, last = k, None
        if anchor is not None and last is not None:
            raw_runs.append((z, anchor, last))
    min_len = int(round(PART_FREEZE_MIN_SEC * fps))
    runs = []
    for z, a, b in raw_runs:
        if b - a + 1 < min_len:
            continue
        rs, cs = _zone_slices(z)
        open_cells = cells[a, rs, cs][~fixed[rs, cs]]
        if open_cells.size == 0 or float(open_cells.std()) < PART_FLAT_STD:
            continue  # ровная заливка: объект ушёл, остался фон
        lo = max(0, a - int(PART_PRIOR_SEC * fps))
        brk = np.nonzero(breaks[lo:a + 1])[0]
        if brk.size:
            lo = lo + int(brk[-1]) + (0 if breaks[a] else 1)
        prior = moving[z, lo:a]
        if (a - lo) < int(PART_PRIOR_MIN_SEC * fps) or float(prior.mean()) < PART_PRIOR_MOVING:
            continue
        others = [int(moving[[o for o in range(zones) if o != z], k].sum()) for k in range(a + 1, b + 1)]
        if not others or float(np.median(others)) < PART_OTHERS_MIN:
            continue  # стоит весь кадр — это «Застывшие куски», не часть
        runs.append({"zone": z, "start": a, "end": b, "prior_moving": round(float(prior.mean()), 2),
                     "others": round(float(np.median(others)), 1)})
    return {"runs": _merge(runs, fps), "masked": used, "zones_judged": int(judged.any(axis=1).sum())}


def _merge(runs: list[dict], fps: float) -> list[dict]:
    """Соседние зоны, вставшие в одно время (вставка во весь угол кадра), — одна находка с общей рамкой (рамка —
    по крайним зонам, маска между ними тоже внутри)."""
    groups: list[list[dict]] = []
    for run in sorted(runs, key=lambda r: r["start"]):
        for group in groups:
            near = any(abs(divmod(run["zone"], ZONE_COLS)[0] - divmod(g["zone"], ZONE_COLS)[0]) <= 1
                       and abs(divmod(run["zone"], ZONE_COLS)[1] - divmod(g["zone"], ZONE_COLS)[1]) <= 1
                       for g in group)
            overlap = min(run["end"], max(g["end"] for g in group)) - max(run["start"], min(g["start"] for g in group))
            # Встали в один и тот же момент (±0.2 с) — одна причина, даже если между зонами маска (субтитры).
            same = any(abs(run["start"] - g["start"]) <= 0.2 * fps and abs(run["end"] - g["end"]) <= 0.2 * fps
                       for g in group)
            if same or (near and overlap >= 0.5 * (run["end"] - run["start"])):
                group.append(run)
                break
        else:
            groups.append([run])
    out = []
    for group in groups:
        rows = [divmod(g["zone"], ZONE_COLS)[0] for g in group]
        cols = [divmod(g["zone"], ZONE_COLS)[1] for g in group]
        box = [min(cols) / ZONE_COLS, min(rows) / ZONE_ROWS, (max(cols) + 1) / ZONE_COLS, (max(rows) + 1) / ZONE_ROWS]
        start = min(g["start"] for g in group) / fps
        end = (max(g["end"] for g in group) + 1) / fps
        out.append({"zones": sorted(g["zone"] for g in group), "box": [round(v, 3) for v in box],
                    "start": round(start, 2), "end": round(end, 2), "duration": round(end - start, 2),
                    "others": max(g["others"] for g in group), "prior_moving": max(g["prior_moving"] for g in group)})
    return sorted(out, key=lambda r: -r["duration"])


def region_name(box: list[float]) -> str:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    col = _COL_NAMES[min(4, int(cx * 5))]
    row = "вверху" if cy < 1 / 3 else ("посередине" if cy < 2 / 3 else "внизу")
    return f"{row} {col}"


def part_freeze_findings(collector: PartCollector, *, width: int, height: int, ignore: Any = None,
                         skip_at: Callable[[float], bool] | None = None,
                         mask_at: Callable[[float], Any] | None = None) -> tuple[list[dict], list[str], dict]:
    """Находки ``part_freeze``, что не проверено и замер."""
    if collector.overflow:
        return [], [f"«движение встало» — ролик длиннее {PART_MAX_SAMPLES / PART_FPS / 60:.0f} мин"], {}
    if not collector.cells:
        return [], ["«движение встало» — нет кадров"], {}
    vertical = height > width
    found = find_part_freezes(collector.cells, vertical=vertical, ignore=ignore, skip_at=skip_at, mask_at=mask_at)
    runs = found["runs"]
    measure = {"runs": len(runs), "min_sec": PART_FREEZE_MIN_SEC, "masked": found["masked"],
               "ignore_regions": normalize_regions(ignore), "grid": f"{ZONE_COLS}×{ZONE_ROWS}"}
    out = []
    for r in runs[:PART_MAX_FINDINGS]:
        x0, y0, x1, y1 = r["box"]
        px = f"x {x0 * width:.0f}–{x1 * width:.0f}, y {y0 * height:.0f}–{y1 * height:.0f} px"
        out.append(_finding("part_freeze", "warn",
                            f"часть кадра {region_name(r['box'])} ({px}) стоит {r['duration']:.1f} с "
                            f"({r['start']:.2f}–{r['end']:.2f}), а остальное двигается (зон в движении ≈ {r['others']:g}); "
                            f"до этого она двигалась ({r['prior_moving'] * 100:.0f} % кадров) → проверь глазами: "
                            "видео-вставка кончилась и держит кадр, анимация слоя оборвалась — продли вставку/анимацию "
                            f"на {r['duration']:.1f} с или убери её раньше; нарочно — ignore_regions "
                            f"[[{x0:g}, {y0:g}, {x1:g}, {y1:g}]]",
                            t=r["start"], until=r["end"], value=r["duration"], unit="с", limit=PART_FREEZE_MIN_SEC,
                            region=r["box"], priority="P2"))
    if not runs:
        out.append(_finding("part_freeze", "ok", f"ни одна часть кадра не встаёт ≥ {PART_FREEZE_MIN_SEC:g} с, пока "
                            "остальное двигается (не судим: " + ", ".join(found["masked"]) + ")"))
    return out, [], measure


__all__ = ["PartCollector", "first_sound", "opening_loudness", "opening_findings", "find_part_freezes",
           "part_freeze_findings", "normalize_regions", "region_name"]
