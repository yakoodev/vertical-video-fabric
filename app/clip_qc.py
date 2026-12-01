"""Проверка готового ролика по файлу (``check_file``, «вид/QC»): ✗ брак · ! предупреждение · ✓ в норме.

Одна точка для того, что видно и слышно в самом mp4 — без плана клипа. Каждая находка с числами, единицами
и временем (секунды файла), плюс список того, что НЕ проверено (``not_checked``): пустой ответ проверки — не «ок».

Кадры — один поток ffmpeg: серый ``GRID_W``×``GRID_H`` в родном fps (не больше ``MAX_FPS``), пачками; в памяти
только числа на кадр (яркость, разница с прошлым и позапрошлым), прошлые два кадра и кадр 0. Звук — второй проход
``ebur128`` (только аудио). Что считаем:

* ``identical`` — больше 3 одинаковых кадров подряд (правило motionmaxxing «never ship»): кадр-в-кадр, разница
  ≤ ``IDENT_MAD``; ровная частая каденция (рисованное «на тройках», исходник 12 к/с в 60) — одной строкой;
* ``freeze`` — картинка стоит ≥ 0.6 с: сканер ``app/quality_lint_freeze.FreezeScanner`` (зерно и мелкий текст
  не обманывают) плюс одинаковые кадры дольше 0.6 с (ровная заливка, которую сканер не судит). Нарочные паузы
  (пауза-вдох перед панчлайном, стоп-кадр ``freeze_frame``, ``set_end_hold``) — ``holds`` / ``skip_at``;
* ``flash`` — вспышка в один кадр: яркость кадра выше/ниже обоих соседей на ≥ ``FLASH_LUM`` при похожих соседях,
  или «чужой» кадр (сильно отличается от обоих соседей, а они — друг от друга нет). Частые вспышки (> 3/с,
  фоточувствительность) — ``lint_clip flashes``, не здесь;
* ``black`` — чёрные кадры: кадр 0 и середина ✗ (дольше 2 кадров), короткий провал в чёрное и чёрный хвост — !;
* ``ending`` — после последнего видимого события (кадр сменился больше ``EVENT_MAD``) ролик держится 0.6–1.4 с;
  ``final_shot`` — последний план (от последней склейки) ≤ 25 % ролика;
* ``hook`` — в первые 3 с картинка заметно меняется (разница с кадром 0 ≥ ``HOOK_MAD`` или склейка);
* ``loudness`` / ``true_peak`` / ``loud_jump`` — интегральная громкость около −14 LUFS, true peak ≤ −1 dBTP,
  резкие скачки громкости (момент. громкость 400 мс выше уровня секундой раньше на ≥ ``JUMP_LU``);
* ``first_sound`` / ``quiet_open`` / ``part_freeze`` — первый звук позже 1 с, тихое начало, «движение встало» в части
  кадра (``app/clip_qc_opening.py``);
* ``platform`` — требования TikTok / YouTube Shorts / Instagram Reels (``app/clip_qc_platforms.py``);
* ``faces`` и лист кадров с зонами интерфейса площадок — ``app/clip_qc_sheet.py``.

Клип сервиса — ``check_clip``: последний готовый рендер клипа, нарочные стоп-кадры клипа, площадки проекта,
результат и лист — в ``runtime/clip_qc/``. HTTP — ``app/clip_qc_api.py``, MCP — ``check_render``
(``app/clip_qc_tools.py``). Независимый проверяющий по кругам — ``app/gauntlet.py``.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

FAIL, WARN, OK = "fail", "warn", "ok"
MARK = {FAIL: "✗", WARN: "!", OK: "✓"}
_ORDER = {FAIL: 0, WARN: 1, OK: 2}

CHECK_LABELS = {
    "hook": "Крючок 3 с",
    "freeze": "Застывшие куски",
    "identical": "Одинаковые кадры",
    "flash": "Вспышки в 1 кадр",
    "black": "Чёрные кадры",
    "ending": "Концовка",
    "final_shot": "Последний план",
    "loudness": "Громкость",
    "true_peak": "Пик",
    "loud_jump": "Скачки громкости",
    "first_sound": "Первый звук",
    "quiet_open": "Тихое начало",
    "part_freeze": "Движение встало",
    "platform": "Площадки",
    "faces": "Лица под интерфейсом",
}

# ---------------------------------------------------------------- кадры
GRID_W, GRID_H = 120, 200  # серый кадр анализа; 40×40 сканера застывших — блоками 3×5
MAX_FPS = 60
IDENT_MAD = 0.4  # средняя разница с прошлым кадром (0..255) — «тот же кадр»
IDENT_MAX = 12  # и ни один пиксель не ушёл дальше этого
IDENT_MIN_FRAMES = 4  # больше трёх одинаковых подряд
CADENCE_PER_SEC = 1.0  # повторов в секунду больше этого и одной длины — каденция, а не случайный повтор
FLASH_LUM = 24.0  # кадр ярче/темнее обоих соседей (0..255)
FLASH_NEIGHBOR = 10.0  # а соседи по яркости почти одинаковые
GLITCH_MAD = 30.0  # «чужой» кадр: разница с обоими соседями
BLACK_LUMA = 20.0
BLACK_BRIGHT = 40  # «светлый» пиксель
BLACK_BRIGHT_SHARE = 0.02  # у чёрного кадра светлых не больше 2 %
BLACK_SHORT_FRAMES = 2  # провал в чёрное до 2 кадров посреди — переход, предупреждение
CUT_MAD = 25.0
CUT_RATIO = 3.0
EVENT_MAD = 1.0  # кадр сменился заметно — «событие» для концовки
HOOK_SEC = 3.0
HOOK_MAD = 6.0
HOOK_WEAK_MAD = 2.0  # меньше — кадр стоит (✗), до HOOK_MAD — мелкое движение (!)
ENDING_MIN, ENDING_MAX = 0.6, 1.4
FINAL_SHOT_MAX_SHARE = 0.25
MAX_LISTED = 8
READ_TIMEOUT_SEC = 900

# ---------------------------------------------------------------- звук
LUFS_TARGET = -14.0
LUFS_OK = 2.0  # ±2 LU от цели — ✓
PEAK_MAX = -1.0  # dBTP
JUMP_LU = 10.0
JUMP_BACK = (3.0, 0.4)  # уровень «до» — 75-й процентиль момент. громкости за 3.0..0.4 с до точки
JUMP_BELOW_I = 2.0  # и сама точка не тише интегральной больше чем на столько (тихий всплеск — не «бахнуло»)
JUMP_START = 1.0  # первую секунду не судим: звук только начался
SILENCE_FLOOR = -50.0

_FRAME_LOG = re.compile(r"t:\s*(?P<t>[\d.]+)\s+TARGET:.*?M:\s*(?P<m>-?[\d.]+|-inf|nan)")
_SUM_I = re.compile(r"I:\s*(?P<i>-?[\d.]+|-inf)\s*LUFS")
_SUM_LRA = re.compile(r"LRA:\s*(?P<l>-?[\d.]+)\s*LU\b")
_SUM_PEAK = re.compile(r"Peak:\s*(?P<p>-?[\d.]+|-inf)\s*dBFS")


def finding(check: str, status: str, text: str, **extra: Any) -> dict:
    out = {"check": check, "status": status, "mark": MARK[status], "text": text}
    out.update({k: v for k, v in extra.items() if v is not None})
    return out


def finding_line(f: dict) -> str:
    when = ""
    if isinstance(f.get("t"), (int, float)):
        when = f" · {f['t']:.2f}" + (f"–{f['until']:.2f}" if isinstance(f.get("until"), (int, float)) else "") + " с"
    return f"{f['mark']} {CHECK_LABELS.get(f['check'], f['check'])}{when} · {f['text']}"


def _times(items: list[float], unit: str = "с") -> str:
    shown = ", ".join(f"{t:.2f}" for t in items[:MAX_LISTED])
    more = f" и ещё {len(items) - MAX_LISTED}" if len(items) > MAX_LISTED else ""
    return f"{shown} {unit}{more}"


# =============================================================== файл: ffprobe


def probe(path: Path) -> dict:
    """Что внутри файла: размер кадра, fps, длина, кодеки, контейнер, вес."""
    proc = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                          capture_output=True, text=True, timeout=60, check=False)
    data = json.loads(proc.stdout or "{}")
    if proc.returncode != 0 or not data:
        raise RuntimeError(f"ffprobe не прочитал {Path(path).name}: {proc.stderr[-200:]}")
    fmt = data.get("format") or {}
    video = next((s for s in data.get("streams") or [] if s.get("codec_type") == "video"
                  and not (s.get("disposition") or {}).get("attached_pic")), None)
    audio = next((s for s in data.get("streams") or [] if s.get("codec_type") == "audio"), None)

    def rate(raw: Any) -> float:
        try:
            a, _, b = str(raw).partition("/")
            return float(a) / float(b or 1) if float(b or 1) else 0.0
        except (TypeError, ValueError):
            return 0.0

    fps = rate((video or {}).get("avg_frame_rate")) or rate((video or {}).get("r_frame_rate"))
    try:
        duration = float(fmt.get("duration") or (video or {}).get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    try:
        size = int(fmt.get("size") or Path(path).stat().st_size)
    except (TypeError, ValueError, OSError):
        size = 0
    return {
        "width": int((video or {}).get("width") or 0), "height": int((video or {}).get("height") or 0),
        "fps": round(fps, 3), "duration": round(duration, 3), "size_bytes": size,
        "container": str(fmt.get("format_name") or ""), "vcodec": str((video or {}).get("codec_name") or ""),
        "pix_fmt": str((video or {}).get("pix_fmt") or ""), "acodec": str((audio or {}).get("codec_name") or ""),
        "sample_rate": int((audio or {}).get("sample_rate") or 0), "has_video": video is not None,
        "has_audio": audio is not None,
    }


# =============================================================== кадры


def read_gray(path: Path, fps: float, *, w: int = GRID_W, h: int = GRID_H, timeout: int = READ_TIMEOUT_SEC):
    """Серые кадры ``h``×``w`` потоком, пачками ``(n, h, w)`` uint8 — память не растёт с длиной ролика."""
    import numpy as np

    vf = (f"fps={MAX_FPS}," if fps > MAX_FPS + 0.5 else "") + f"scale={w}:{h}:flags=area,format=gray"
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-an", "-sn", "-vf", vf,
           "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    timer = threading.Timer(timeout, proc.kill)
    timer.start()
    frame = w * h
    buf = b""
    try:
        assert proc.stdout is not None
        while True:
            data = proc.stdout.read(frame * 120)
            if not data:
                break
            buf += data
            count = len(buf) // frame
            if count:
                yield np.frombuffer(buf[: count * frame], dtype=np.uint8).reshape(count, h, w)
                buf = buf[count * frame:]
        proc.wait()
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
    if proc.returncode not in (0, None):
        raise RuntimeError(f"ffmpeg не прочитал {Path(path).name} (код {proc.returncode})")


def _in_spans(t: float, spans: list[tuple[float, float]]) -> bool:
    return any(a - 1e-6 <= t <= b + 1e-6 for a, b in spans)


def normalize_holds(raw: Any) -> list[tuple[float, float]]:
    """Нарочные паузы: [[a, b]] / [{start, end}] / [{at, duration}] (секунды файла) → [(a, b)]."""
    out: list[tuple[float, float]] = []
    for item in raw or []:
        try:
            if isinstance(item, dict):
                a = float(item.get("start", item.get("at", item.get("t"))))
                b = float(item["end"]) if item.get("end") is not None else a + float(item.get("duration", 0.6))
            else:
                a, b = float(item[0]), float(item[1])
        except (TypeError, ValueError, KeyError, IndexError):
            continue
        if b > a >= 0:
            out.append((round(a, 3), round(b, 3)))
    return sorted(out)[:40]


class FrameScan:
    """Поток серых кадров → ряды на кадр (яркость, разницы) + сканер застывших кусков."""

    def __init__(self, fps: float, *, skip_at: Callable[[float], bool] | None = None,
                 mask_at: Callable[[float], Any] | None = None):
        from app.clip_qc_opening import PartCollector
        from app.quality_lint_freeze import FREEZE_FPS, FreezeScanner

        self.fps = float(fps)
        self.lum: list[float] = []
        self.d1: list[float] = []  # разница с прошлым кадром (0 у первого)
        self.d2: list[float] = []  # разница с позапрошлым
        self.same: list[bool] = []  # кадр тот же, что прошлый
        self.black: list[bool] = []
        self.hook_t: float | None = None
        self.hook_mad = 0.0
        self._prev: Any = None
        self._prev2: Any = None
        self._first: Any = None
        self._freeze_fps = FREEZE_FPS
        self._freeze_bin = -1
        self.freeze = FreezeScanner(FREEZE_FPS, skip_at=skip_at, mask_at=mask_at)
        self.cells = PartCollector()  # те же клетки — для «движение встало» (app/clip_qc_opening.py)

    def feed(self, chunk: Any) -> None:
        import numpy as np

        for frame in chunk:
            i = len(self.lum)
            t = i / self.fps
            f = frame.astype(np.int16)
            self.lum.append(float(f.mean()))
            self.black.append(float(f.mean()) <= BLACK_LUMA and float((frame > BLACK_BRIGHT).mean()) <= BLACK_BRIGHT_SHARE)
            if self._prev is None:
                self.d1.append(0.0)
                self.d2.append(0.0)
                self.same.append(False)
                self._first = f
            else:
                diff = np.abs(f - self._prev)
                self.d1.append(float(diff.mean()))
                self.same.append(float(diff.mean()) <= IDENT_MAD and int(diff.max()) <= IDENT_MAX)
                self.d2.append(float(np.abs(f - self._prev2).mean()) if self._prev2 is not None else 0.0)
                if t <= HOOK_SEC:
                    mad = float(np.abs(f - self._first).mean())
                    self.hook_mad = max(self.hook_mad, mad)
                    if self.hook_t is None and mad >= HOOK_MAD:
                        self.hook_t = round(t, 3)
            self._prev2, self._prev = self._prev, f
            k = int(math.floor(t * self._freeze_fps + 1e-6))
            if k > self._freeze_bin:  # первый кадр каждой 0.1 с — сканеру застывших (сетка 40×40)
                self._freeze_bin = k
                cells = frame.reshape(40, GRID_H // 40, 40, GRID_W // 40).mean(axis=(1, 3))
                self.freeze.feed(cells[None, ...])
                self.cells.add(cells)

    @property
    def frames(self) -> int:
        return len(self.lum)


def _cuts(scan: FrameScan, flash_frames: set[int]) -> list[int]:
    """Склейки: кадр резко отличается от прошлого (≥ ``CUT_MAD`` и в ``CUT_RATIO`` раз больше обычного)."""
    import numpy as np

    d = scan.d1
    out = []
    for i in range(1, len(d)):
        if d[i] < CUT_MAD or i in flash_frames or (i - 1) in flash_frames:
            continue
        base = float(np.median(d[max(1, i - 15):i])) if i > 1 else 0.0
        if d[i] >= CUT_RATIO * base + 1.0 and not (out and i - out[-1] <= 1):
            out.append(i)
    return out


def _flash_frames(scan: FrameScan) -> list[dict]:
    lum, d1, d2 = scan.lum, scan.d1, scan.d2
    out: list[dict] = []
    for i in range(1, len(lum) - 1):
        a, b = lum[i] - lum[i - 1], lum[i] - lum[i + 1]
        lum_spike = a * b > 0 and min(abs(a), abs(b)) >= FLASH_LUM and abs(lum[i + 1] - lum[i - 1]) <= FLASH_NEIGHBOR
        glitch = d1[i] >= GLITCH_MAD and d1[i + 1] >= GLITCH_MAD and d2[i + 1] <= GLITCH_MAD / 3
        if lum_spike or glitch:
            out.append({"frame": i, "t": round(i / scan.fps, 3), "lum_delta": round(min(abs(a), abs(b)) * (1 if a > 0 else -1), 1),
                        "kind": "яркость" if lum_spike else "чужой кадр"})
    return out


def _runs(flags: list[bool]) -> list[tuple[int, int]]:
    """Отрезки подряд идущих True: [(первый, последний)] по индексам."""
    out, start = [], None
    for i, flag in enumerate(flags + [False]):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            out.append((start, i - 1))
            start = None
    return out


def _union(runs: list[dict], gap: float = 0.05) -> list[dict]:
    """Пересекающиеся отрезки застывшего (сканер и одинаковые кадры об одном месте) — один, длина по краям."""
    out: list[dict] = []
    for r in sorted(runs, key=lambda r: r["start"]):
        if out and r["start"] <= out[-1]["end"] + gap:
            out[-1]["end"] = max(out[-1]["end"], r["end"])
            out[-1]["moving_share"] = max(out[-1].get("moving_share", 0.0), r.get("moving_share", 0.0))
        else:
            out.append({"start": r["start"], "end": r["end"], "moving_share": r.get("moving_share", 0.0)})
    for r in out:
        r["duration"] = round(r["end"] - r["start"], 3)
    return out


def frame_findings(scan: FrameScan, *, holds: list[tuple[float, float]], skip_at: Callable[[float], bool] | None,
                   duration: float) -> tuple[list[dict], dict]:
    """Ряды кадров → находки hook / identical / freeze / flash / black / ending / final_shot и замеры."""
    from app.quality_lint_freeze import FREEZE_MIN_SEC

    fps, n = scan.fps, scan.frames
    total = n / fps if fps else duration
    intentional = (lambda t: _in_spans(t, holds) or (skip_at is not None and skip_at(t)))
    out: list[dict] = []
    measures: dict[str, Any] = {"frames": n, "fps": round(fps, 3)}

    # -- крючок
    flashes = _flash_frames(scan)
    flash_set = {f["frame"] for f in flashes}
    cuts = _cuts(scan, flash_set)
    first_cut = next((i / fps for i in cuts if i / fps <= HOOK_SEC), None)
    hook_t = min([t for t in (scan.hook_t, first_cut) if t is not None], default=None)
    measures["hook"] = {"first_change_sec": hook_t, "max_change": round(scan.hook_mad, 1), "need": HOOK_MAD}
    if hook_t is not None:
        how = "склейка" if first_cut is not None and hook_t == first_cut else f"кадр сменился на Δ{HOOK_MAD:g}+"
        out.append(finding("hook", OK, f"первая заметная перемена на {hook_t:.2f} с ({how}, порог {HOOK_SEC:g} с)",
                           t=round(hook_t, 2), value=round(hook_t, 2), unit="с", limit=HOOK_SEC))
    else:
        weak = scan.hook_mad >= HOOK_WEAK_MAD
        out.append(finding("hook", WARN if weak else FAIL,
                           f"первые {HOOK_SEC:g} с " + ("движение мелкое" if weak else "картинка почти не меняется")
                           + f": наибольшая разница с кадром 0 — {scan.hook_mad:.1f} из 255 (заметно от {HOOK_MAD:g}), "
                           "склеек нет — зритель листает дальше; посмотри крючок глазами",
                           t=0.0, until=min(HOOK_SEC, round(total, 2)), value=round(scan.hook_mad, 1), unit="Δ яркости",
                           limit=HOOK_MAD))

    # Финальное удержание (после последнего видимого события до конца) судит «Концовка», а не повторы/застывшее.
    last_event = next((i for i in range(n - 1, 0, -1) if scan.d1[i] >= EVENT_MAD), None)
    tail_start = (last_event / fps) if last_event is not None else 0.0

    def is_tail(start: float, end: float) -> bool:
        return end >= total - 1.5 / fps and start >= tail_start - 1.5 / fps

    # -- одинаковые кадры: отрезок same[i]=True — кадр i повторяет i-1
    runs = []
    for a, b in _runs(scan.same):
        frames = b - a + 2
        start = (a - 1) / fps
        if is_tail(start, (b + 1) / fps) or all(scan.black[max(0, a - 1):b + 1]):
            continue  # финальное удержание судит «Концовка», чёрное — «Чёрные кадры»
        if frames >= IDENT_MIN_FRAMES and not intentional(start + 0.5 * frames / fps):
            runs.append({"start": round(start, 3), "end": round((b + 1) / fps, 3), "frames": frames,
                         "duration": round(frames / fps, 3)})
    long_ident = [r for r in runs if r["duration"] >= FREEZE_MIN_SEC - 1e-6]
    short_ident = [r for r in runs if r["duration"] < FREEZE_MIN_SEC - 1e-6]
    measures["identical"] = {"runs": len(runs), "longest_frames": max((r["frames"] for r in runs), default=0)}
    if short_ident:
        lengths = sorted({r["frames"] for r in short_ident})
        per_sec = len(short_ident) / max(total, 1e-6)
        if per_sec >= CADENCE_PER_SEC and len(lengths) <= 2:
            out.append(finding("identical", WARN,
                               f"кадры идут повторами по {'/'.join(map(str, lengths))} ({len(short_ident)} раз, "
                               f"{per_sec:.1f}/с) — похоже на исходник с низким fps ≈ {fps / lengths[0]:.0f} к/с в {fps:.0f} "
                               "к/с: движение дёргается; если это нарочно «на тройках» — так и скажи",
                               t=short_ident[0]["start"], value=lengths[-1], unit="кадров", limit=IDENT_MIN_FRAMES - 1))
        else:
            worst = max(short_ident, key=lambda r: r["frames"])
            out.append(finding("identical", WARN,
                               f"{len(short_ident)} раз(а) больше 3 одинаковых кадров подряд, дольше всего {worst['frames']} "
                               f"кадров ({worst['duration']:.2f} с); на {_times([r['start'] for r in short_ident])} — "
                               "движение «спотыкается»; нарочный холд — передай в holds",
                               t=worst["start"], until=worst["end"], value=worst["frames"], unit="кадров",
                               limit=IDENT_MIN_FRAMES - 1))
    else:
        out.append(finding("identical", OK, f"нет повторов больше 3 одинаковых кадров подряд ({n} кадров, {fps:.0f} к/с)"))

    # -- застывшие куски: сканер (зерно и титры не мешают) + одинаковые кадры дольше 0.6 с (ровная заливка)
    frozen = [dict(r) for r in scan.freeze.finish()]
    frozen += [{"start": r["start"], "end": r["end"], "duration": r["duration"], "moving_share": 0.0} for r in long_ident]
    frozen = [r for r in _union(frozen) if not intentional((r["start"] + r["end"]) / 2)
              and not is_tail(r["start"], r["end"])]
    measures["freeze"] = {"runs": len(frozen), "seconds": round(sum(r["duration"] for r in frozen), 2),
                          "min_sec": FREEZE_MIN_SEC}
    for r in sorted(frozen, key=lambda r: -r["duration"])[:MAX_LISTED]:
        out.append(finding("freeze", FAIL, f"картинка стоит {r['duration']:.2f} с (порог {FREEZE_MIN_SEC:g} с; двигалось "
                           f"≤ {r.get('moving_share', 0) * 100:.0f} % кадра) — «клип остановился»; нарочная пауза перед "
                           "панчлайном — передай в holds", t=round(r["start"], 2), until=round(r["end"], 2),
                           value=round(r["duration"], 2), unit="с", limit=FREEZE_MIN_SEC))
    if not frozen:
        out.append(finding("freeze", OK, f"нигде картинка не стоит ≥ {FREEZE_MIN_SEC:g} с"
                           + (f" (нарочных пауз пропущено: {len(holds)})" if holds else "")))

    # -- вспышки в один кадр
    flashes = [f for f in flashes if not intentional(f["t"])]
    measures["flash"] = {"count": len(flashes)}
    if flashes:
        worst = max(flashes, key=lambda f: abs(f["lum_delta"]))
        out.append(finding("flash", FAIL, f"{len(flashes)} вспышк(и) в один кадр ({1000 / fps:.0f} мс) на "
                           f"{_times([f['t'] for f in flashes])}; сильнее всего {worst['kind']} Δ{abs(worst['lum_delta']):.0f} "
                           "из 255 — глаз ловит как глюк", t=flashes[0]["t"], value=len(flashes), unit="кадров", limit=0))
    else:
        out.append(finding("flash", OK, f"нет кадров-вспышек (одиночный кадр ярче/темнее соседей на ≥ {FLASH_LUM:g})"))

    # -- чёрные кадры
    black_runs = _runs(scan.black)
    measures["black"] = {"runs": len(black_runs), "frames": sum(b - a + 1 for a, b in black_runs)}
    black_items = []
    for a, b in black_runs:
        frames, t0, t1 = b - a + 1, a / fps, (b + 1) / fps
        if a == 0:
            black_items.append(finding("black", FAIL, f"кадр 0 чёрный ({frames} кадр(ов), {frames / fps:.2f} с) — обложка "
                                       "и крючок пустые", t=0.0, until=round(t1, 2), value=frames, unit="кадров", limit=0))
        elif b >= n - 1:
            black_items.append(finding("black", WARN, f"чёрный хвост {frames / fps:.2f} с ({frames} кадров) — луп "
                                       "и последний кадр превью чёрные", t=round(t0, 2), until=round(t1, 2),
                                       value=round(frames / fps, 2), unit="с"))
        elif not intentional(t0):
            status = WARN if frames <= BLACK_SHORT_FRAMES else FAIL
            black_items.append(finding("black", status, f"чёрный кадр посреди ролика: {frames} кадр(ов) "
                                       f"({frames / fps:.2f} с)" + (" — провал-переход, проверь глазами" if status == WARN
                                                                    else " — дыра в монтаже"),
                                       t=round(t0, 2), until=round(t1, 2), value=frames, unit="кадров",
                                       limit=BLACK_SHORT_FRAMES))
    out += black_items[:MAX_LISTED] or [finding("black", OK, "чёрных кадров нет")]

    # -- концовка: от последнего видимого события до конца
    if n > 1:
        tail = total - (last_event / fps if last_event is not None else 0.0)
        measures["ending"] = {"after_last_event_sec": round(tail, 2), "last_event_sec": round(total - tail, 2)}
        if ENDING_MIN <= tail <= ENDING_MAX:
            out.append(finding("ending", OK, f"после последнего события кадр держится {tail:.2f} с "
                               f"(норма {ENDING_MIN:g}–{ENDING_MAX:g} с)", t=round(total - tail, 2), value=round(tail, 2),
                               unit="с"))
        elif tail < ENDING_MIN:
            out.append(finding("ending", WARN, f"ролик обрывается: после последнего события {tail:.2f} с (нужно ≥ "
                               f"{ENDING_MIN:g} с) — финалу не дают досмотреть; продли финальный кадр (set_end_hold)",
                               t=round(total - tail, 2), value=round(tail, 2), unit="с", limit=ENDING_MIN))
        else:
            out.append(finding("ending", WARN, f"хвост {tail:.2f} с без перемен после последнего события на "
                               f"{total - tail:.2f} с (норма ≤ {ENDING_MAX:g} с) — зритель уходит до конца, луп "
                               "ломается; подрежь", t=round(total - tail, 2), until=round(total, 2), value=round(tail, 2),
                               unit="с", limit=ENDING_MAX))
        final_cut = cuts[-1] / fps if cuts else None
        measures["final_shot"] = {"cuts": len(cuts), "last_cut_sec": round(final_cut, 2) if final_cut else None}
        if final_cut is None:
            out.append(finding("final_shot", OK, "склеек не найдено — один план, долю последнего плана не судим"))
        else:
            share = (total - final_cut) / total if total else 0.0
            status = OK if share <= FINAL_SHOT_MAX_SHARE else WARN
            out.append(finding("final_shot", status, f"последний план с {final_cut:.2f} с — {total - final_cut:.2f} с, "
                               f"{share * 100:.0f} % ролика (норма ≤ {FINAL_SHOT_MAX_SHARE * 100:.0f} %; склеек {len(cuts)})"
                               + ("" if status == OK else " — финал тянется"), t=round(final_cut, 2),
                               value=round(share * 100, 1), unit="%", limit=FINAL_SHOT_MAX_SHARE * 100))
    measures["cuts_sec"] = [round(i / fps, 2) for i in cuts[:60]]
    return out, measures


# =============================================================== звук


def measure_loudness(path: Path, timeout: int = 600) -> dict | None:
    """``ebur128`` по звуку файла: интегральная, LRA, true peak, моментальная по 0.1 с. None — звука нет / ffmpeg упал."""
    try:
        proc = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-i", str(path), "-vn", "-sn",
                               "-af", "ebur128=peak=true:framelog=info", "-f", "null", "-"],
                              capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return parse_loudness(proc.stderr)


def parse_loudness(log: str) -> dict | None:
    summary = log[log.rfind("Summary:"):] if "Summary:" in log else ""
    if not summary:
        return None
    m_i, m_l, m_p = _SUM_I.search(summary), _SUM_LRA.search(summary), _SUM_PEAK.search(summary)
    series = []
    for m in _FRAME_LOG.finditer(log[: log.rfind("Summary:")]):
        try:
            series.append((float(m["t"]), float(m["m"])))
        except ValueError:
            continue
    integrated = None if not m_i or m_i["i"] == "-inf" else float(m_i["i"])
    peak = None if not m_p or m_p["p"] == "-inf" else float(m_p["p"])
    return {"integrated_lufs": integrated, "lra_lu": float(m_l["l"]) if m_l else None, "true_peak_dbtp": peak,
            "momentary": series}


def loud_jumps(series: list[tuple[float, float]], integrated: float | None) -> list[dict]:
    """Резкие скачки: момент. громкость (400 мс) выше уровня за ``JUMP_BACK`` до точки (75-й процентиль) на
    ≥ ``JUMP_LU`` и не тише ролика. Процентиль, а не минимум: паузы между фразами уровень «до» не роняют."""
    if not series or integrated is None:
        return []
    out: list[dict] = []
    for k, (t, m) in enumerate(series):
        if m < integrated - JUMP_BELOW_I or t < JUMP_START:
            continue
        before = [max(SILENCE_FLOOR, v) for tt, v in series[max(0, k - 40):k] if t - JUMP_BACK[0] <= tt <= t - JUMP_BACK[1]]
        if len(before) < 3:
            continue
        level = sorted(before)[int(len(before) * 0.75)]  # 75-й процентиль: паузы между фразами уровень не роняют
        rise = m - level
        if rise < JUMP_LU:
            continue
        if out and t - out[-1]["t"] <= 1.5:
            if rise > out[-1]["rise_lu"]:
                out[-1].update(rise_lu=round(rise, 1), momentary_lufs=round(m, 1))
            continue
        out.append({"t": round(t, 2), "rise_lu": round(rise, 1), "momentary_lufs": round(m, 1)})
    return out


def loudness_findings(info: dict | None, has_audio: bool) -> tuple[list[dict], list[str]]:
    from app.render_qc import LOUD_MAX, LOUD_MIN

    if not has_audio:
        return [finding("loudness", WARN, "в файле нет звуковой дорожки — площадка покажет ролик немым")], [
            "громкость и пики — звука нет"]
    if not info or info.get("integrated_lufs") is None:
        return [], ["громкость — ffmpeg ebur128 не дал замера (тишина или сбой)"]
    out: list[dict] = []
    i = info["integrated_lufs"]
    off = i - LUFS_TARGET
    if abs(off) <= LUFS_OK:
        out.append(finding("loudness", OK, f"{i:.1f} LUFS (цель {LUFS_TARGET:g} ± {LUFS_OK:g}; LRA {info.get('lra_lu') or 0:.1f} LU)",
                           value=i, unit="LUFS", limit=LUFS_TARGET))
    else:
        status = WARN if LOUD_MIN <= i <= LOUD_MAX else FAIL
        what = "тише" if off < 0 else "громче"
        out.append(finding("loudness", status, f"{i:.1f} LUFS — на {abs(off):.1f} LU {what} цели {LUFS_TARGET:g}"
                           + (" (рядом с другими роликами будет еле слышно)" if off < 0 else " (пережато, площадка убавит)"),
                           value=i, unit="LUFS", limit=LUFS_TARGET))
    peak = info.get("true_peak_dbtp")
    if peak is not None:
        if peak <= PEAK_MAX:
            out.append(finding("true_peak", OK, f"true peak {peak:.1f} dBTP (≤ {PEAK_MAX:g})", value=peak, unit="dBTP",
                               limit=PEAK_MAX))
        else:
            out.append(finding("true_peak", FAIL if peak > 0 else WARN,
                               f"true peak {peak:.1f} dBTP — выше {PEAK_MAX:g}: после пережатия площадкой хрип на пиках",
                               value=peak, unit="dBTP", limit=PEAK_MAX))
    jumps = loud_jumps(info.get("momentary") or [], i)
    if jumps:
        worst = max(jumps, key=lambda j: j["rise_lu"])
        out.append(finding("loud_jump", WARN, f"{len(jumps)} резк(их) скачк(ов) громкости на {_times([j['t'] for j in jumps])}; "
                           f"сильнее всего +{worst['rise_lu']:.0f} LU до {worst['momentary_lufs']:.0f} LUFS — "
                           "бьёт по ушам; сгладь (auto_mix, громкость звука/куска)", t=worst["t"],
                           value=worst["rise_lu"], unit="LU", limit=JUMP_LU))
    else:
        out.append(finding("loud_jump", OK, f"резких скачков громкости нет (порог +{JUMP_LU:g} LU к уровню за 3 с до)"))
    return out, []


# =============================================================== всё вместе

ALWAYS_NOT_CHECKED = [
    "текст под интерфейсом площадок по картинке — распознавания текста нет; по слоям клипа — lint_clip ui_zones",
    "смысл, сюжет, крючок по содержанию и «живой» ли ролик — глаз независимого проверяющего (Gauntlet, "
    "get_playbook('gauntlet'))",
    "частые вспышки > 3/с (фоточувствительность) — lint_clip flashes",
    "моушн по плану: «не презентация», кегль на телефоне, названное голосом — показано, живость кадра — "
    "lint_clip anti_ppt / phone_text / entities / liveness",
    "синхрон субтитров с речью — lint_clip sub_sync; голос над музыкой — lint_clip audio_mix",
    "требования площадок — приближение на 11.2026, у площадок меняются",
]


def summarize(findings: list[dict]) -> dict:
    counts = {s: sum(1 for f in findings if f["status"] == s) for s in (FAIL, WARN, OK)}
    return {"counts": counts, "summary": f"✗ {counts[FAIL]} · ! {counts[WARN]} · ✓ {counts[OK]}",
            "ok": counts[FAIL] == 0}


def check_file(path: Any, *, holds: Any = None, skip_at: Callable[[float], bool] | None = None,
               mask_at: Callable[[float], Any] | None = None, platforms: Any = None, sheet_path: Any = None,
               tiles: int | None = None, tiles_per_sec: float | None = None, faces: bool = True,
               ignore_regions: Any = None) -> dict:
    """Проверить готовый файл. ``holds`` — нарочные паузы (секунды файла), ``skip_at``/``mask_at`` — от клипа
    (стоп-кадры, клетки под слоями), ``platforms`` — tiktok/shorts/reels (пусто — все три), ``sheet_path`` — куда
    положить лист кадров с зонами (None — без листа), ``ignore_regions`` — нарочно неподвижные части кадра
    [[x0, y0, x1, y1]] в долях (для «движение встало»). Ничего не меняет."""
    from app.clip_qc_opening import opening_findings, part_freeze_findings
    from app.clip_qc_platforms import platform_findings, platform_table

    started = time.monotonic()
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"нет файла {path}")
    info = probe(path)
    if not info["has_video"]:
        raise ValueError(f"в {path.name} нет видео")
    spans = normalize_holds(holds)
    not_checked = list(ALWAYS_NOT_CHECKED)
    findings: list[dict] = []

    fps = min(info["fps"] or 30.0, float(MAX_FPS))

    def scanner_skip(t: float) -> bool:
        return _in_spans(t, spans) or (skip_at is not None and bool(skip_at(t)))

    scan = FrameScan(fps, skip_at=scanner_skip, mask_at=mask_at)
    for chunk in read_gray(path, info["fps"] or 30.0):
        scan.feed(chunk)
    if not scan.frames:
        raise RuntimeError(f"в {path.name} нет кадров")
    duration = info["duration"] or scan.frames / fps
    frame_items, measures = frame_findings(scan, holds=spans, skip_at=skip_at, duration=duration)
    findings += frame_items
    part_items, part_skip, measures["part_freeze"] = part_freeze_findings(
        scan.cells, width=info["width"], height=info["height"], ignore=ignore_regions, skip_at=scanner_skip,
        mask_at=mask_at)
    findings += part_items
    not_checked += part_skip
    scan.cells.cells = []  # клетки больше не нужны — память

    loud = measure_loudness(path) if info["has_audio"] else None
    loud_items, loud_skip = loudness_findings(loud, info["has_audio"])
    findings += loud_items
    not_checked += loud_skip
    if loud:
        measures["loudness"] = {k: v for k, v in loud.items() if k != "momentary"}
    open_items, open_skip = opening_findings(path, {**info, "duration": duration}, loud,
                                             vertical=info["height"] > info["width"])
    findings += open_items
    not_checked += open_skip

    table = platform_table(info, platforms)
    findings += platform_findings(table)

    sheet = None
    if sheet_path is not None:
        from app.clip_qc_sheet import build_sheet

        try:
            sheet = build_sheet(path, info, Path(sheet_path), platforms=[row["platform"] for row in table],
                                tiles=tiles, tiles_per_sec=tiles_per_sec, faces=faces)
            findings += sheet.pop("findings", [])
            not_checked += sheet.pop("not_checked", [])
        except Exception as exc:  # noqa: BLE001 - без листа проверка всё равно полезна
            not_checked.append(f"лист кадров с зонами и лица — не собран: {str(exc)[:200]}")
            sheet = None
    else:
        not_checked.append("лист кадров с зонами интерфейса и лица под интерфейсом — лист не заказан")

    findings.sort(key=lambda f: (_ORDER[f["status"]], f.get("t") if isinstance(f.get("t"), (int, float)) else 1e9))
    out = {**summarize(findings), "file": str(path), "duration_sec": round(duration, 2), "width": info["width"],
           "height": info["height"], "fps": info["fps"], "probe": info, "findings": findings,
           "lines": [finding_line(f) for f in findings], "platforms": table, "measures": measures,
           "holds": [list(s) for s in spans], "sheet": sheet, "not_checked": not_checked,
           "elapsed_sec": round(time.monotonic() - started, 2), "time": "секунды готового файла"}
    return out


# =============================================================== клип сервиса


def qc_dir() -> Path:
    from app.settings import settings

    folder = settings.runtime_dir / "clip_qc"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def result_path(clip_plan_id: int) -> Path:
    return qc_dir() / f"clip_{int(clip_plan_id)}.json"


def sheet_file(clip_plan_id: int) -> Path:
    return qc_dir() / f"clip_{int(clip_plan_id)}.jpg"


def sheet_url(clip_plan_id: int, render_clip_id: Any = None) -> str:
    return f"/api/clip-plans/{int(clip_plan_id)}/qc/sheet.jpg" + (f"?r={render_clip_id}" if render_clip_id else "")


def ignore_regions(clip_plan_id: int, new: Any = None) -> list[list[float]]:
    """Нарочно неподвижные части кадра клипа для «движение встало»: ``new`` — заменить (``[]`` — очистить), None —
    прочитать сохранённые (``runtime/clip_qc/clip_<id>_ignore.json``)."""
    from app.clip_qc_opening import normalize_regions

    path = qc_dir() / f"clip_{int(clip_plan_id)}_ignore.json"
    if new is not None:
        regions = normalize_regions(new)
        path.write_text(json.dumps(regions), encoding="utf-8")
        return regions
    try:
        return normalize_regions(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return []


def load_result(clip_plan_id: int) -> dict | None:
    try:
        data = json.loads(result_path(clip_plan_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _clip_context(store: Any, clip_plan_id: int) -> tuple[Any, Any, Callable[[float], Any] | None, Callable[[float], float]]:
    """Стоп-кадры клипа (skip_at), клетки под слоями (mask_at) и перевод секунды файла → шкала clip."""
    from app.agent_tools import plan_clock
    from app.clip_settings import normalize_render_settings
    from app.formats import settings_layers_format
    from app.freeze import normalize_freezes, post_to_pre
    from app.quality_lint_freeze import clip_mask_fn, clip_skip_fn

    plan = store.get_clip_plan(int(clip_plan_id))
    rs = normalize_render_settings(plan.get("render_settings") or {})
    clock = plan_clock(store, plan)
    freezes = normalize_freezes(rs.get("freezes"))
    layers = [layer for layer in rs.get("layers") or [] if not layer.get("hidden") and layer.get("type") != "audio"]
    try:
        mask_at = clip_mask_fn(layers, clock, size=40, camera=rs.get("camera"),
                               vertical=settings_layers_format(rs) == "9:16", freezes=freezes)
    except Exception:  # noqa: BLE001 - без маски сканер судит весь кадр
        mask_at = None

    def to_clip(u: float) -> float:
        pre = post_to_pre(u, freezes)["video"] if freezes else u
        try:
            return round(clock.final_to_clip(min(float(pre), clock.final_duration)), 2)
        except Exception:  # noqa: BLE001
            return round(float(pre), 2)

    return plan, clip_skip_fn(clock, freezes), mask_at, to_clip


def check_clip(store: Any, clip_plan_id: int, *, holds: Any = None, platforms: Any = None, tiles: int | None = None,
               tiles_per_sec: float | None = None, faces: bool = True, ignore: Any = None) -> dict:
    """``check_file`` по последнему готовому рендеру клипа; результат и лист — в ``runtime/clip_qc``. ``ignore`` —
    новый список нарочно неподвижных частей кадра (запоминается у клипа; None — сохранённый)."""
    from app.quality_lint import _latest_render_file, _project_platforms, render_is_stale

    clip, path = _latest_render_file(store, int(clip_plan_id))
    if clip is None:
        raise ValueError("у клипа нет готового рендера — render_clip → render_status, потом проверка")
    if path is None:
        raise ValueError(f"файла рендера #{clip['id']} нет на диске — перерендерь клип")
    _plan, skip_at, mask_at, to_clip = _clip_context(store, int(clip_plan_id))
    used = platforms if platforms not in (None, "", []) else (_project_platforms(store, int(clip_plan_id)) or None)
    sheet = sheet_file(clip_plan_id)
    result = check_file(path, holds=holds, skip_at=skip_at, mask_at=mask_at, platforms=used, sheet_path=sheet,
                        tiles=tiles, tiles_per_sec=tiles_per_sec, faces=faces,
                        ignore_regions=ignore_regions(clip_plan_id, ignore))
    for f in result["findings"]:
        if isinstance(f.get("t"), (int, float)):
            f["clip_t"] = to_clip(f["t"])
            if isinstance(f.get("until"), (int, float)):
                f["clip_until"] = to_clip(f["until"])
    result.update(clip_id=int(clip_plan_id), render_clip_id=int(clip["id"]),
                  render_stale=("клип правили после этого рендера — проверен старый файл; перерендерь и проверь снова"
                                if render_is_stale(store, int(clip_plan_id), clip) else None),
                  checked_at=time.strftime("%Y-%m-%d %H:%M:%S"))
    if result.get("sheet"):
        result["sheet"]["url"] = sheet_url(clip_plan_id, clip["id"])
    result_path(clip_plan_id).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


__all__ = ["CHECK_LABELS", "FAIL", "WARN", "OK", "MARK", "check_file", "check_clip", "load_result", "probe",
           "parse_loudness", "loud_jumps", "normalize_holds", "finding", "finding_line", "sheet_file", "sheet_url",
           "ignore_regions"]
