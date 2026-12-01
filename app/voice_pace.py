"""Темп озвучки: слов в минуту по реплике и по ролику, цель 140–160 сл/мин для русского закадра.

Из разбора agent-video-toolkit (docs/research/repos-2026-12-01.md, §6, ``docs/timing.md``): норма 140–160, быстрее
170 — на проверку, короткие реплики не судить. Темп меряется по распознанным словам (Whisper): от первого слова до
последнего, без пауз дольше ``PAUSE_GAP_SEC`` (их ставят нарочно — разметкой ``[пауза]`` или ``pause_after``).

Цель настраивается: аргумент ``pace_wpm`` → бриф проекта ``narrator_pace`` («140-160») → таблица голосов
``VOICE_WPM`` (калибровка под голос) → ``DEFAULT_WPM``. Пороги для русского — по замерам на наших файлах
(открытый вопрос в docs/voice/markup.md): сейчас вне цели — подсказка, дальше ``WARN_FAST``/``WARN_SLOW`` — ошибка.
"""

from __future__ import annotations

import re
from typing import Any

DEFAULT_WPM = (140.0, 160.0)
VOICE_WPM: dict[str, tuple[float, float]] = {}  # голос → своя цель (калибровка), ключ — имя в нижнем регистре
MIN_WORDS = 6  # короче — темп не судим (одно-два слова дают любые числа)
PAUSE_GAP_SEC = 0.6  # промежуток между словами длиннее — пауза, не речь
WARN_FAST = 25.0  # быстрее верха цели на столько — warn
WARN_SLOW = 30.0  # медленнее низа цели на столько — warn
WPM_LIMITS = (60.0, 300.0)


def parse_target(value: Any) -> tuple[float, float] | None:
    """«140-160», «140–160», [140, 160], {min, max} → (140.0, 160.0); непонятное — None."""
    if value in (None, "", [], {}):
        return None
    lo = hi = None
    if isinstance(value, dict):
        lo, hi = value.get("min"), value.get("max")
    elif isinstance(value, (list, tuple)) and len(value) == 2:
        lo, hi = value
    elif isinstance(value, str):
        nums = re.findall(r"\d+(?:[.,]\d+)?", value)
        if len(nums) == 2:
            lo, hi = (n.replace(",", ".") for n in nums)
    try:
        lo, hi = float(lo), float(hi)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if lo > hi:
        lo, hi = hi, lo
    if not (WPM_LIMITS[0] <= lo and hi <= WPM_LIMITS[1]) or hi - lo < 5:
        return None
    return (lo, hi)


def target_text(target: tuple[float, float]) -> str:
    return f"{target[0]:g}–{target[1]:g}"


def target_for(store: Any = None, clip_plan_id: int | None = None, voice: str | None = None,
               override: Any = None) -> tuple[tuple[float, float], str]:
    """(цель, откуда): аргумент → бриф проекта narrator_pace → таблица голосов → по умолчанию."""
    got = parse_target(override)
    if got:
        return got, "pace_wpm"
    if store is not None and clip_plan_id is not None:
        try:
            from app.asset_scope import clip_project
            from app.projects_brief import get_brief

            project = clip_project(store, int(clip_plan_id))
            if project is not None:
                got = parse_target(get_brief(store, int(project))["brief"].get("narrator_pace"))
                if got:
                    return got, f"бриф проекта #{project}"
        except Exception:  # noqa: BLE001 - нет проекта/брифа — цель по умолчанию
            pass
    got = VOICE_WPM.get(str(voice or "").strip().lower())
    if got:
        return got, f"голос {voice}"
    return DEFAULT_WPM, "по умолчанию"


def count_words(text: str) -> int:
    return len(re.findall(r"[A-Za-zА-Яа-яЁё0-9]+", str(text or "")))


def speech_seconds(words: list[dict], gap: float = PAUSE_GAP_SEC) -> float:
    """Сколько секунд звучит речь: от первого слова до последнего минус паузы длиннее ``gap``."""
    spans = sorted((float(w["start"]), float(w["end"])) for w in words if w.get("end") is not None)
    if not spans:
        return 0.0
    total = spans[-1][1] - spans[0][0]
    for (_a0, a1), (b0, _b1) in zip(spans, spans[1:]):
        if b0 - a1 > gap:
            total -= b0 - a1
    return max(0.0, total)


def wpm(n_words: int, seconds: float) -> float | None:
    if n_words <= 0 or seconds <= 0.2:
        return None
    return round(n_words / seconds * 60.0, 1)


def line_wpm(text: str, heard: list[dict]) -> tuple[float | None, float, int]:
    """(сл/мин, секунд речи, слов): слова — по тексту реплики (Whisper склеивает и дробит), время — по услышанному."""
    n = count_words(text) or len(heard)
    sec = speech_seconds(heard)
    return wpm(n, sec), round(sec, 2), n


def distance(value: float | None, target: tuple[float, float]) -> float:
    """На сколько сл/мин темп вне цели (0 — внутри)."""
    if value is None:
        return 0.0
    lo, hi = target
    return round(max(0.0, lo - value, value - hi), 1)


def severity(value: float | None, target: tuple[float, float]) -> str | None:
    """None — в цели; info — рядом; warn — далеко (WARN_FAST / WARN_SLOW)."""
    if value is None:
        return None
    lo, hi = target
    if value > hi + WARN_FAST or value < lo - WARN_SLOW:
        return "warn"
    if value > hi or value < lo:
        return "info"
    return None


def advice(n: int, value: float, target: tuple[float, float]) -> tuple[str, str]:
    """(проблема, исправление) по-русски: «реплика 7: 190 сл/мин — разбей или добавь паузу»."""
    lo, hi = target
    if value > hi:
        return (f"реплика {n}: {value:.0f} сл/мин — быстрее цели {target_text(target)}",
                "разбей реплику на две или добавь паузу: [пауза 0.3] между частями, [медленно]…[/медленно] на "
                "главном; или другой дубль (takes: 3)")
    return (f"реплика {n}: {value:.0f} сл/мин — медленнее цели {target_text(target)}",
            "убери лишние паузы и «…», оберни реплику в [быстро]…[/быстро] или выбери другой дубль (takes: 3)")


def findings(lines: list[dict], target: tuple[float, float], source: str, make: Any) -> tuple[list[dict], dict]:
    """Находки темпа для check_voiceover. ``lines`` — [{n, layer, t, text, heard}] (слова в секундах клипа);
    ``make`` — конструктор находки voice_check._finding. Ответ: (находки, сводка pace)."""
    out: list[dict] = []
    rows = []
    total_words, total_sec = 0, 0.0
    for line in lines:
        value, sec, n = line_wpm(line["text"], line["heard"])
        row = {"n": line["n"], "layer": line["layer"], "wpm": value, "speech_sec": sec, "words": n}
        rows.append(row)
        if value is None:
            continue
        total_words += n
        total_sec += sec
        if n < MIN_WORDS:
            row["judged"] = False
            continue
        level = severity(value, target)
        if level:
            problem, fix = advice(line["n"], value, target)
            out.append(make(level, "pace", problem, fix, t=line.get("t"), layer=line["layer"], wpm=value,
                            target_wpm=list(target)))
    clip = wpm(total_words, total_sec)
    summary = {"wpm": clip, "target": list(target), "target_from": source, "lines": rows}
    if clip is not None and total_words >= MIN_WORDS * 2 and severity(clip, target):
        side = "быстрее" if clip > target[1] else "медленнее"
        out.append(make("info", "pace_clip", f"озвучка в целом {clip:.0f} сл/мин — {side} цели {target_text(target)}",
                        "темп ролика — выбором голоса и дублей (add_voiceover takes: 3, лучший по темпу); цель "
                        "проекта — бриф narrator_pace"))
    return out, summary


__all__ = ["DEFAULT_WPM", "VOICE_WPM", "parse_target", "target_for", "line_wpm", "speech_seconds", "wpm",
           "distance", "severity", "advice", "findings", "count_words"]
