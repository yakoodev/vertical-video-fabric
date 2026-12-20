"""Линт качества: провисания темпа готового рендера (``pace``, из ``app/quality_lint.py``).

Зачем. ``freezes`` ловит кадр, который стоит совсем (сдвинулось ≤ 5 % клеток против опорного кадра). Графический
ролик (промо, объяснялка) провисает иначе: кадр формально живой — мигает курсор, тикает счётчик, едет одна
плашка, — а композиция секунду-другую та же, и зритель уже всё понял. Здесь меряем, какая доля кадра меняется,
и показываем самые тихие места рядом с самым живым: смотреть их глазами на обычной скорости.

Идея и пороги — Cinetic Studio (Leonxlnx/cinetic, MIT, ``scripts/tempo.py``); код свой.

Как меряем. Кадры готового файла — ``PACE_FPS`` в секунду, сеткой ``PACE_SIZE``×``PACE_SIZE``. Каждый кадр
сравниваем с кадром ``PACE_STEP`` назад (0.2 с): точка «изменилась», если любой канал ушёл больше чем на
``PACE_PIXEL_DIFF`` (зерно и сжатие — меньше). ``area`` — доля изменившихся точек всего кадра, ``center`` —
центральной половины (там читают). Тихо — когда ``area`` < ``PACE_QUIET_AREA`` и ``center`` <
``PACE_QUIET_CENTER``; одиночный всплеск внутри тихого места его не рвёт. Хвост ролика (концовка стоит
нарочно) не судится.

Это подсказка «куда смотреть», а не оценка: панорама, шум и пульсирующий фон дают много «движения» без
новой информации, а нарочная пауза перед ударом — тихая и нужная. Поэтому только ``info``.
"""

from __future__ import annotations

from typing import Any

from app.quality_lint_base import _finding

PACE_FPS = 10
PACE_SIZE = 96
PACE_STEP = 2  # сравниваем с кадром 0.2 с назад
PACE_PIXEL_DIFF = 16  # из 255, любой канал
PACE_QUIET_AREA = 0.035
PACE_QUIET_CENTER = 0.085
PACE_BRIDGE_AREA = 0.065  # одиночный всплеск ниже этого не рвёт тихое место
PACE_QUIET_MIN_SEC = 1.5  # тихое место короче — не находка (обычная пауза на чтение)
PACE_WINDOW_SEC = 1.4  # длина окон «посмотри сюда»
PACE_TAIL_SEC = 1.2  # хвост по умолчанию не судим
PACE_LOCAL_AREA = 0.01  # «меняется только мелочь»
PACE_BROAD_AREA = 0.08  # «меняется заметная часть кадра»
MAX_PACE_FINDINGS = 4


def changed_share(prev: Any, cur: Any) -> tuple[float, float]:
    """Два кадра ``(S, S, 3)`` uint8 → (доля изменившихся точек кадра, доля в центральной половине)."""
    import numpy as np

    diff = np.abs(np.asarray(cur, dtype=np.int16) - np.asarray(prev, dtype=np.int16)).max(axis=-1) > PACE_PIXEL_DIFF
    h, w = diff.shape
    inside = diff[h // 4:h - h // 4, w // 4:w - w // 4]
    return float(diff.mean()), float(inside.mean())


class PaceScanner:
    """Поток кадров-сеток ``(n, S, S, 3)`` → ряд ``[{t, area, center}]``: строка описывает отрезок ``[t−0.2, t]``."""

    def __init__(self, fps: float = PACE_FPS, step: int = PACE_STEP) -> None:
        self.fps = float(fps)
        self.step = int(step)
        self.rows: list[dict] = []
        self._tail: list[Any] = []
        self.frames = 0

    def feed(self, chunk: Any) -> None:
        for frame in chunk:
            if len(self._tail) == self.step:
                area, center = changed_share(self._tail[0], frame)
                self.rows.append({"t": round(self.frames / self.fps, 2), "area": round(area, 5),
                                  "center": round(center, 5)})
                self._tail.pop(0)
            self._tail.append(frame.copy())
            self.frames += 1


def _runs(flags: Any, min_len: int) -> list[tuple[int, int]]:
    """Отрезки подряд идущих True длиной от ``min_len``: ``[(начало, конец не включая)]``."""
    out: list[tuple[int, int]] = []
    start = None
    for i, flag in enumerate(list(flags) + [False]):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            if i - start >= min_len:
                out.append((start, i))
            start = None
    return out


def summarize(rows: list[dict], duration: float, *, tail: float = PACE_TAIL_SEC, window: float = PACE_WINDOW_SEC,
              fps: float = PACE_FPS, step: int = PACE_STEP, min_quiet: float = PACE_QUIET_MIN_SEC) -> dict:
    """Ряд → тихие места, три самых слабых окна и самое живое. Секунды — готового файла."""
    import numpy as np

    span = step / fps
    body = [r for r in rows if r["t"] <= duration - tail + 1e-6]
    if len(body) < 3:
        return {"seconds": round(duration, 2), "tail_ignored": tail, "quiet_runs": [], "weakest": [], "strongest": None,
                "note": "ролик короче хвоста — темп не меряется"}
    area = np.array([r["area"] for r in body])
    center = np.array([r["center"] for r in body])
    n = len(body)

    def passage(lo: int, hi: int) -> dict:
        return {"start": round(max(0.0, body[lo]["t"] - span), 2), "end": body[hi - 1]["t"],
                "mean_area": round(float(area[lo:hi].mean()), 4), "peak_area": round(float(area[lo:hi].max()), 4)}

    quiet = (area < PACE_QUIET_AREA) & (center < PACE_QUIET_CENTER)
    if n > 2:
        bridge = quiet[:-2] & quiet[2:] & (area[1:-1] < PACE_BRIDGE_AREA)
        quiet[1:-1] |= bridge
    need = max(1, int(round(min_quiet * fps)) - step)
    quiet_runs = [passage(a, b) for a, b in _runs(quiet, need)]
    for run in quiet_runs:
        run["duration"] = round(run["end"] - run["start"], 2)
    quiet_runs.sort(key=lambda r: -r["duration"])

    width = min(n, max(1, int(round(window * fps)) - 1))
    kernel = np.ones(width) / width
    cost = np.convolve(0.72 * area + 0.28 * center, kernel, "valid")
    picked: list[int] = []
    for j in np.argsort(cost, kind="stable"):
        if all(abs(int(j) - k) >= width + 1 for k in picked):
            picked.append(int(j))
        if len(picked) == 3:
            break
    top = int(cost.argmax())
    return {
        "seconds": round(duration, 2), "tail_ignored": tail,
        "median_area": round(float(np.median(area)), 4), "median_center": round(float(np.median(center)), 4),
        "local_share": round(float(np.mean(area < PACE_LOCAL_AREA)), 3),
        "broad_share": round(float(np.mean(area >= PACE_BROAD_AREA)), 3),
        "quiet_runs": quiet_runs, "weakest": [passage(j, j + width) for j in picked],
        "strongest": passage(top, top + width),
    }


def analyze_pace(path: Any, *, tail: float = PACE_TAIL_SEC, window: float = PACE_WINDOW_SEC,
                 min_quiet: float = PACE_QUIET_MIN_SEC) -> dict:
    """Темп файла отдельным проходом ffmpeg: отчёт ``summarize`` + ``frames``."""
    from pathlib import Path

    from app.quality_lint_media import read_frames

    scanner = PaceScanner()
    for chunk in read_frames(Path(path), PACE_FPS, PACE_SIZE):
        scanner.feed(chunk)
    if not scanner.frames:
        raise RuntimeError(f"в {Path(path).name} нет кадров")
    duration = scanner.frames / PACE_FPS
    report = summarize(scanner.rows, duration, tail=min(tail, max(0.0, duration - 0.5)), window=window,
                       min_quiet=min_quiet)
    report["frames"] = scanner.frames
    return report


def pace_findings(report: dict, clock: Any = None) -> list[dict]:
    """Тихие места (секунды файла) → находки ``pace`` (info) с t/until на шкале clip."""
    strongest = report.get("strongest")
    live = (f"; самое живое место — {strongest['start']:.1f}–{strongest['end']:.1f} с "
            f"(меняется {strongest['mean_area']:.0%} кадра), сравни с ним на обычной скорости") if strongest else ""
    out: list[dict] = []
    for run in report.get("quiet_runs", [])[:MAX_PACE_FINDINGS]:
        a, b = float(run["start"]), float(run["end"])
        t = clock.final_to_clip(a) if clock is not None else a
        until = clock.final_to_clip(b) if clock is not None else b
        out.append(_finding(
            "pace", "info",
            f"{run['duration']:.1f} с почти без перемен на {a:.1f}–{b:.1f} с готового ролика: в среднем меняется "
            f"{run['mean_area']:.1%} кадра (композиция та же, двигается мелочь){live}",
            "посмотри это место без звука: где зритель уже всё понял — режь там, начни следующее событие под "
            "чтением или покажи второе следствие; нарочную паузу перед ударом оставь",
            t=t, until=until, final_t=round(a, 2), final_until=round(b, 2), duration=run["duration"],
            mean_area=run["mean_area"]))
    out.sort(key=lambda f: f.get("final_t", 0.0))
    return out


def report_lines(name: str, report: dict) -> list[str]:
    """Отчёт словами — для консоли и для агента, который гоняет файл вне клипа."""
    if report.get("note"):
        return [f"{name}: {report['note']}"]
    lines = [f"{name}  {report['seconds']:.1f} с, хвост {report['tail_ignored']:g} с не судится",
             f"  обычно меняется {report['median_area']:.1%} кадра; только мелочь (< {PACE_LOCAL_AREA:.0%}) — "
             f"{report['local_share']:.0%} времени, заметная часть (≥ {PACE_BROAD_AREA:.0%}) — {report['broad_share']:.0%}"]
    for run in report["quiet_runs"][:MAX_PACE_FINDINGS]:
        lines.append(f"  тихо     {run['start']:5.1f}–{run['end']:5.1f} с  ({run['duration']:.1f} с, меняется {run['mean_area']:.1%})")
    for item in report["weakest"][:2]:
        lines.append(f"  слабое   {item['start']:5.1f}–{item['end']:5.1f} с  (меняется {item['mean_area']:.1%})")
    if report.get("strongest"):
        item = report["strongest"]
        lines.append(f"  живое    {item['start']:5.1f}–{item['end']:5.1f} с  (меняется {item['mean_area']:.1%})")
    return lines


def main(argv: list[str] | None = None) -> int:
    """``python -m app.quality_lint_pace ролик.mp4 [ещё.mp4] [--tail 1.2] [--json]`` — темп любого файла."""
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Где ролик провисает по темпу (подсказка, куда смотреть).")
    parser.add_argument("files", nargs="+")
    parser.add_argument("--tail", type=float, default=PACE_TAIL_SEC, help="сколько секунд концовки не судить")
    parser.add_argument("--window", type=float, default=PACE_WINDOW_SEC)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    reports = {name: analyze_pace(name, tail=args.tail, window=args.window) for name in args.files}
    if args.json:
        print(json.dumps(reports, ensure_ascii=False, indent=2))
    else:
        for name, report in reports.items():
            print("\n".join(report_lines(name, report)))
        print("Смотри отмеченное без звука. Это подсказка, куда смотреть, а не оценка.")
    return 0


__all__ = ["PACE_FPS", "PACE_SIZE", "PACE_QUIET_MIN_SEC", "PaceScanner", "analyze_pace", "changed_share",
           "pace_findings", "report_lines", "summarize"]

if __name__ == "__main__":
    raise SystemExit(main())
