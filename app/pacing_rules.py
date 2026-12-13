"""Правила темпа для ИИ-монтажёра: хук, число сцен, длина сцены по числу слов.

Числа — из kasfulk/effectcraft-motion-skills (MIT, reference/craft.md, см. docs/NOTICE-motion.md): хук ≤ 9 слов;
в ролике 3–8 сцен; сцена держится ≈ 1.2 + 0.37·слов с (плюс 0.25 с на число/пункт данных), у титровой сцены —
в пределах 2.5–7 с; промо целиком 20–45 с.

Это ПРЕДУПРЕЖДЕНИЯ, а не отказ: план с нарушением проходит, но в обзоре плана (ИИ-монтаж — ``pacing`` в ответе и
в окне предложения; build_app_promo — ``pacing``) видно, где и на сколько. Где слов нет (бой в игре, экшен без речи)
— проверки по словам молчат: темп там задаёт действие, а не чтение.

* ``scene_duration(words, data)`` — сколько держать сцену с таким текстом.
* ``check_montage(pieces, cues)`` — клип из кусков исходника: сцены (куски подряд без скачка во времени — одна
  сцена с jump-cut'ами), первая фраза-хук, сцены затянуты (пауз больше, чем слов) или пролетают быстрее чтения.
* ``check_promo(hook, scenes, duration)`` — заготовка промо: удары хука, число сцен, титр против длины сцены, общая
  длина.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

HOOK_MAX_WORDS = 9
SCENES_MIN = 3
SCENES_MAX = 8
SCENE_BASE_SEC = 1.2
SCENE_PER_WORD_SEC = 0.37
SCENE_PER_DATA_SEC = 0.25
TITLE_SCENE_MIN_SEC = 2.5
TITLE_SCENE_MAX_SEC = 7.0
PROMO_MIN_SEC = 20.0
PROMO_MAX_SEC = 45.0
# Куски подряд, между которыми в исходнике меньше этого (вырезанная пауза), — одна сцена.
SCENE_GAP_SEC = 3.0
# Сцена речи затянута, если длиннее SLOW_RATIO·норма + SLOW_PAD; пролетает, если короче FAST_RATIO·нормы.
SLOW_RATIO = 1.8
SLOW_PAD_SEC = 1.5
FAST_RATIO = 0.6
# Титр промо читается, если сцена не короче этой доли нормы.
PROMO_FAST_RATIO = 0.8

_WORD = re.compile(r"[\w\d]+(?:[-'’][\w\d]+)*", re.UNICODE)
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")

PROMPT_RULES = f"""\
7. ТЕМП (правила моушна, предупреждения в обзоре плана): хук — первая фраза ≤ {HOOK_MAX_WORDS} слов (длинная
   первая фраза — начни с её ударной части); в клипе {SCENES_MIN}–{SCENES_MAX} сцен (смена места/темы; куски подряд
   с вырезанными паузами — одна сцена), не дроби на мелочь; сцена держится ≈ {SCENE_BASE_SEC} + {SCENE_PER_WORD_SEC}·слов с:
   сильно дольше — там пауза или вода, подрежь; сильно короче — субтитры не успеют прочесть. В бою без слов темп
   задаёт действие."""

# Пункт 8 «ЧЕК-ЛИСТА ПРОМО» ИИ-монтажёра (app/ai/editor_agent_prompts.py) пишет те же числа текстом; тест сверяет.

def count_words(text: Any) -> int:
    return len(_WORD.findall(str(text or "")))


def scene_duration(words: int, data: int = 0, *, clamp: bool = True) -> float:
    """Сколько держать сцену: 1.2 + 0.37·слов + 0.25·пунктов данных; титровая сцена — в пределах 2.5–7 с."""
    sec = SCENE_BASE_SEC + SCENE_PER_WORD_SEC * max(0, int(words)) + SCENE_PER_DATA_SEC * max(0, int(data))
    if clamp:
        sec = min(TITLE_SCENE_MAX_SEC, max(TITLE_SCENE_MIN_SEC, sec))
    return round(sec, 2)


def first_sentence(text: str) -> str:
    text = " ".join(str(text or "").split())
    return _SENTENCE_END.split(text, maxsplit=1)[0] if text else ""


def hook_warning(text: str, what: str = "хук") -> str | None:
    words = count_words(text)
    if words > HOOK_MAX_WORDS:
        return (f"{what}: {words} слов — до {HOOK_MAX_WORDS}; «{text[:60]}{'…' if len(text) > 60 else ''}» — "
                "начни с ударной части или раздели")
    return None


# ---------------------------------------------------------------- клип из исходника


def _f(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def scenes_of(pieces: list[dict]) -> list[list[int]]:
    """Номера кусков по сценам: следующий кусок — та же сцена, если в исходнике он идёт сразу после (скачок вперёд
    меньше SCENE_GAP_SEC — вырезанная пауза)."""
    groups: list[list[int]] = []
    prev_end = None
    for i, piece in enumerate(pieces):
        start, end = _f(piece.get("start_sec")), _f(piece.get("end_sec"))
        if start is None or end is None:
            continue
        if groups and prev_end is not None and -0.05 <= start - prev_end < SCENE_GAP_SEC:
            groups[-1].append(i)
        else:
            groups.append([i])
        prev_end = end
    return groups


def _words_in(cues: Iterable[dict], lo: float, hi: float) -> float:
    """Слова реплик внутри [lo, hi] исходника; реплика на краю — долей перекрытия."""
    total = 0.0
    for cue in cues:
        a, b = _f(cue.get("start")), _f(cue.get("end"))
        if a is None or b is None or b <= lo or a >= hi:
            continue
        n = count_words(cue.get("text"))
        span = max(b - a, 1e-6)
        total += n * max(0.0, min(b, hi) - max(a, lo)) / span
    return total


def check_montage(pieces: list[dict], cues: list[dict] | None) -> list[str]:
    """Предупреждения темпа для клипа из кусков исходника (``pieces`` — start_sec/end_sec, ``cues`` — реплики
    исходника {start, end, text}). Без расшифровки — только число сцен."""
    out: list[str] = []
    cues = [c for c in cues or [] if isinstance(c, dict)]
    groups = scenes_of(pieces)
    if len(groups) > SCENES_MAX:
        out.append(f"сцен {len(groups)} — больше {SCENES_MAX}: зритель теряет нить; объедини соседние или убери слабые")
    if not cues or not pieces:
        return out
    first = pieces[0]
    lo = _f(first.get("start_sec")) or 0.0
    hi = _f(first.get("end_sec")) or lo
    opening = next((c for c in sorted(cues, key=lambda c: _f(c.get("start")) or 0.0)
                    if (_f(c.get("end")) or 0.0) > lo + 0.05 and (_f(c.get("start")) or 0.0) < hi), None)
    if opening is not None:
        warn = hook_warning(first_sentence(str(opening.get("text") or "")), "хук (первая фраза)")
        if warn:
            out.append(warn)
    for n, group in enumerate(groups, 1):
        dur = sum((_f(pieces[i]["end_sec"]) or 0.0) - (_f(pieces[i]["start_sec"]) or 0.0) for i in group)
        words = sum(_words_in(cues, _f(pieces[i]["start_sec"]) or 0.0, _f(pieces[i]["end_sec"]) or 0.0) for i in group)
        if words < 1 or dur <= 0:
            continue  # без слов темп задаёт действие
        norm = scene_duration(round(words), clamp=False)
        if dur > SLOW_RATIO * norm + SLOW_PAD_SEC:
            out.append(f"сцена {n}: {dur:.1f} с на ~{round(words)} слов — по темпу хватит ~{norm:.1f} с; "
                       "там паузы или вода — подрежь")
        elif dur < FAST_RATIO * norm:
            out.append(f"сцена {n}: ~{round(words)} слов за {dur:.1f} с — быстрее, чем успевают прочесть "
                       f"(≈ {norm:.1f} с); не режь внутри фраз")
    return out


# ---------------------------------------------------------------- промо


def check_promo(hook: list[str] | str, scenes: list[dict], duration: float | None = None) -> list[str]:
    """Предупреждения темпа заготовки промо: ``hook`` — удары хука, ``scenes`` — {title, start, end} (секунды
    ролика), ``duration`` — длина ролика."""
    out: list[str] = []
    lines = [hook] if isinstance(hook, str) else list(hook or [])
    warn = hook_warning(" ".join(str(l) for l in lines))
    if warn:
        out.append(warn)
    if len(scenes) < SCENES_MIN:
        out.append(f"сцен {len(scenes)} — меньше {SCENES_MIN}: промо выглядит одним экраном; добавь шаги пользователя")
    elif len(scenes) > SCENES_MAX:
        out.append(f"сцен {len(scenes)} — больше {SCENES_MAX}")
    for n, scene in enumerate(scenes, 1):
        start, end = _f(scene.get("start")), _f(scene.get("end"))
        if start is None or end is None:
            continue
        dur = end - start
        title = str(scene.get("title") or "")
        words = count_words(title)
        data = len(re.findall(r"\d+(?:[.,]\d+)?", title))
        norm = scene_duration(words, data)
        if dur < PROMO_FAST_RATIO * norm:
            out.append(f"сцена {n} «{title[:40]}»: {dur:.1f} с, а титр из {words} слов читают ≈ {norm:.1f} с — "
                       "сократи титр или дай сцене больше долей")
        elif dur > TITLE_SCENE_MAX_SEC + 1.0:
            out.append(f"сцена {n} «{title[:40]}»: {dur:.1f} с — дольше {TITLE_SCENE_MAX_SEC:g} с затягивает; "
                       "раздели на два шага или ужми from/to")
    if duration is not None:
        if duration < PROMO_MIN_SEC:
            out.append(f"ролик {duration:.1f} с — короче {PROMO_MIN_SEC:g} с: шаги пролетают")
        elif duration > PROMO_MAX_SEC:
            out.append(f"ролик {duration:.1f} с — длиннее {PROMO_MAX_SEC:g} с: промо не досматривают")
    return out
