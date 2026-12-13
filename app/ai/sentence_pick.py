"""Отбор моментов по номерам фраз (идея LumReels ``edit/long-select.mjs``, MIT — переписано на Python).

Модель не называет секунды: она получает пронумерованные фразы расшифровки (``S12 [1:02:10 · 6.3с] текст``) и
отвечает номерами ``from`` / ``to`` / ``hook`` и четырьмя оценками 0–10. Секунды остаются у сервиса, поэтому края
клипа всегда на краях фраз, а выдуманных таймкодов не бывает. Ответ проверяет код (номера есть в куске, ``from ≤ to``,
длина, минимум речи, нахлёсты, связка в начале); ошибки списком уходят модели на второй круг. Длинный исходник —
куски по ~10 мин речи с нахлёстом 60 с, край куска — на самой длинной паузе в последних 20 %; находки кусков
сливаются (из пересекающихся остаётся сильнейший).

Модель — любая: ``complete_json(prompt, schema) -> dict`` (``app/ai/text_models.py``: Gemini, OpenAI-совместимые,
Claude по ключу, заглушка); Claude по MCP — инструментами ``app/moment_tools.py`` на тех же проверках.

Здесь только чистые функции и цикл кругов; запись в базу — ``app/ai/service_sentences.py``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from app.ai.contracts import AnalysisClip, AnalysisResult, AnalysisSegment

# Резка на фразы (как у LumReels): конец фразы — знак конца, пауза, заглавная после паузы, предел слов.
PAUSE_BREAK_SEC = 0.6
CAPITAL_PAUSE_SEC = 0.25
MAX_SENTENCE_WORDS = 28
# Куски для модели: ~10 мин речи, нахлёст 60 с, край — на самой длинной паузе в последних 20 %.
CHUNK_SEC = 600.0
CHUNK_OVERLAP_SEC = 60.0
CHUNK_EDGE_TAIL = 0.2
# Ответ модели: длина момента и минимум речи.
MIN_MOMENT_SEC = 12.0
MAX_MOMENT_SEC = 90.0
MIN_MOMENT_WORDS = 20
PICKS_PER_CHUNK = 4
MAX_ROUNDS = 2  # ответ + один круг исправлений
# Итоговый балл (веса LumReels): крючок важнее остального.
WEIGHTS = {"hook_score": 0.35, "clarity": 0.25, "payoff": 0.25, "emotion": 0.15}
SCORE_KEYS = tuple(WEIGHTS)
# С этих слов момент не начинают: это продолжение чужой мысли.
CONNECTIVES = (
    "и", "но", "а", "так вот", "ну", "потому что", "поэтому", "то есть", "тоже", "также", "зато", "однако",
    "кстати", "в общем", "короче", "and", "but", "so", "because", "also", "anyway", "or",
)
_TERMINAL = re.compile(r"[.!?…]+[»\"')\]]*$")
_SPLIT = re.compile(r"(?<=[.!?…])[»\"')\]]*\s+")
_WORD = re.compile(r"\w+", re.UNICODE)
COLORS = ("#2563EB", "#7C3AED", "#DC2626", "#059669", "#D97706", "#DB2777")


class TextJsonModel(Protocol):
    """Любая текстовая модель: промпт → разобранный JSON. ``name`` — для записи анализа."""

    name: str

    def complete_json(self, prompt: str, schema: dict) -> dict:
        ...


@dataclass(frozen=True)
class Sentence:
    n: int  # номер с 1, сквозной по исходнику
    start: float
    end: float
    text: str

    @property
    def words(self) -> int:
        return len(_WORD.findall(self.text))


@dataclass
class Pick:
    start_n: int
    end_n: int
    hook_n: int
    title: str
    why: str = ""
    topic: str = ""
    scores: dict[str, float] = field(default_factory=dict)
    soft: list[str] = field(default_factory=list)  # замечания, с которыми момент всё же принят

    @property
    def score(self) -> float:
        """0..1: взвешенные оценки модели."""
        return round(sum(WEIGHTS[k] * float(self.scores.get(k) or 0.0) for k in WEIGHTS) / 10.0, 4)


# --------------------------------------------------------------------------- фразы


def _atoms(cues: list[dict]) -> list[tuple[float, float, str]]:
    """Реплики Whisper → куски по знакам конца фразы; время делится пропорционально буквам."""
    out: list[tuple[float, float, str]] = []
    for cue in sorted(cues or [], key=lambda c: float(c.get("start") or 0)):
        try:
            a, b = float(cue["start"]), float(cue["end"])
        except (KeyError, TypeError, ValueError):
            continue
        text = " ".join(str(cue.get("text") or "").split())
        if not text or b < a:
            continue
        parts = [p for p in _SPLIT.split(text) if p.strip()]
        total = sum(len(p) for p in parts) or 1
        t = a
        for p in parts:
            span = (b - a) * len(p) / total
            out.append((round(t, 3), round(t + span, 3), p.strip()))
            t += span
    return out


def _split_long(start: float, end: float, text: str) -> list[tuple[float, float, str]]:
    words = text.split()
    if len(_WORD.findall(text)) <= MAX_SENTENCE_WORDS:
        return [(start, end, text)]
    out, step = [], MAX_SENTENCE_WORDS
    count = len(words)
    for i in range(0, count, step):
        a = start + (end - start) * i / count
        b = start + (end - start) * min(count, i + step) / count
        out.append((round(a, 3), round(b, 3), " ".join(words[i:i + step])))
    return out


def build_sentences(cues: list[dict]) -> list[Sentence]:
    """Расшифровка ``[{start, end, text}]`` → фразы с номерами. Режет код, не модель."""
    atoms: list[tuple[float, float, str]] = []
    for a, b, text in _atoms(cues):
        atoms.extend(_split_long(a, b, text))
    groups: list[list[tuple[float, float, str]]] = []
    cur: list[tuple[float, float, str]] = []
    for atom in atoms:
        if cur:
            prev = cur[-1]
            gap = atom[0] - prev[1]
            words = sum(len(_WORD.findall(x[2])) for x in cur) + len(_WORD.findall(atom[2]))
            starts_upper = atom[2][:1].isupper()
            if (_TERMINAL.search(prev[2]) or gap >= PAUSE_BREAK_SEC or (gap >= CAPITAL_PAUSE_SEC and starts_upper)
                    or words > MAX_SENTENCE_WORDS):
                groups.append(cur)
                cur = []
        cur.append(atom)
    if cur:
        groups.append(cur)
    return [Sentence(i + 1, g[0][0], g[-1][1], " ".join(x[2] for x in g)) for i, g in enumerate(groups)]


def speech_ok(sentences: list[Sentence], duration_sec: float, min_sentences: int = 8) -> bool:
    """Хватает ли речи, чтобы выбирать по фразам (визуальный ролик без слов — старым путём)."""
    if len(sentences) < min_sentences:
        return False
    if duration_sec <= 0:
        return True
    spoken = sum(max(0.0, s.end - s.start) for s in sentences)
    return spoken >= 0.15 * duration_sec


# --------------------------------------------------------------------------- куски


def chunk_sentences(sentences: list[Sentence], chunk_sec: float = CHUNK_SEC,
                    overlap_sec: float = CHUNK_OVERLAP_SEC) -> list[list[Sentence]]:
    """Куски по ~``chunk_sec`` с нахлёстом ``overlap_sec``; край — на самой длинной паузе в хвосте куска."""
    n = len(sentences)
    if not n:
        return []
    chunks: list[list[Sentence]] = []
    i = 0
    while i < n:
        t0 = sentences[i].start
        j = i
        while j + 1 < n and sentences[j + 1].end - t0 <= chunk_sec:
            j += 1
        if j == n - 1:
            chunks.append(sentences[i:])
            break
        tail_from = t0 + chunk_sec * (1.0 - CHUNK_EDGE_TAIL)
        best, best_gap = j, -1.0
        for k in range(i, j + 1):
            if sentences[k].end < tail_from:
                continue
            gap = sentences[k + 1].start - sentences[k].end
            if gap >= best_gap:  # при равных паузах — позже: кусок длиннее
                best, best_gap = k, gap
        chunks.append(sentences[i:best + 1])
        edge = sentences[best].end - overlap_sec
        nxt = best + 1
        while nxt - 1 > i and sentences[nxt - 1].start >= edge:
            nxt -= 1
        i = max(i + 1, nxt)
    return chunks


# --------------------------------------------------------------------------- запрос


def _clock(sec: float) -> str:
    sec = max(0, int(sec))
    h, rest = divmod(sec, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def sentence_line(s: Sentence) -> str:
    return f"S{s.n} [{_clock(s.start)} · {s.end - s.start:.1f}с] {s.text}"


@dataclass(frozen=True)
class Limits:
    min_sec: float = MIN_MOMENT_SEC
    max_sec: float = MAX_MOMENT_SEC
    min_words: int = MIN_MOMENT_WORDS
    per_chunk: int = PICKS_PER_CHUNK


RULES = """\
Ты — редактор шортсов с чутьём на вирусное. Ниже — пронумерованные фразы расшифровки длинного видео
(S<номер> [время · длина] текст). Найди до {per_chunk} лучших моментов — тех, что досмотрят и перешлют другу.

Момент — непрерывный отрезок фраз: from — номер первой фразы, to — номер последней, hook — номер самой
цепляющей фразы внутри момента. Отвечай ТОЛЬКО номерами фраз из списка, никаких секунд.

Как выбирать (оценки 0–10):
1. hook_score — КРЮЧОК: первые слова сразу цепляют. Не начинай с середины мысли, со связки («и», «но», «ну»,
   «так вот», «потому что») или с бубнежа.
2. clarity — ПОНЯТНО БЕЗ КОНТЕКСТА: смотрится без остального видео, предыстория не нужна.
3. payoff — РАЗВЯЗКА: есть панч, реакция, вывод или фейл; обрывок без концовки — мимо.
4. emotion — ЭМОЦИЯ: смех, шок, злость, неловкость, искренность. Ровный разговор ни о чём — мимо.

Правила: длина момента {min_sec:g}–{max_sec:g} с, в нём не меньше {min_words} слов; моменты не пересекаются;
вода, чтение чата вслух, техническая возня — не брать. title — заголовок по-русски (до 80 знаков), why — одна
фраза, ЧЕМ цепляет, topic — тема одним-двумя словами. Нет сильных моментов — верни пустой список.
{extra}
Фразы:
"""


def response_schema() -> dict:
    """Схема ответа: простая, чтобы её приняли и Gemini (responseSchema), и json-режим других моделей."""
    item = {
        "type": "object",
        "properties": {
            "from": {"type": "integer"}, "to": {"type": "integer"}, "hook": {"type": "integer"},
            "title": {"type": "string"}, "why": {"type": "string"}, "topic": {"type": "string"},
            "hook_score": {"type": "number"}, "clarity": {"type": "number"},
            "payoff": {"type": "number"}, "emotion": {"type": "number"},
        },
        "required": ["from", "to", "hook", "title", "why", "topic", "hook_score", "clarity", "payoff", "emotion"],
    }
    return {"type": "object", "properties": {"moments": {"type": "array", "items": item}}, "required": ["moments"]}


def chunk_prompt(chunk: list[Sentence], limits: Limits, extra: str = "") -> str:
    head = RULES.format(per_chunk=limits.per_chunk, min_sec=limits.min_sec, max_sec=limits.max_sec,
                        min_words=limits.min_words, extra=(f"\n{extra.strip()}\n" if extra.strip() else ""))
    return (head + "\n".join(sentence_line(s) for s in chunk)
            + '\n\nВерни ТОЛЬКО JSON: {"moments": [{"from", "to", "hook", "title", "why", "topic", '
              '"hook_score", "clarity", "payoff", "emotion"}]}')


def repair_prompt(base: str, answer: Any, errors: list[str]) -> str:
    return (f"{base}\n\nТвой прошлый ответ:\n{json.dumps(answer, ensure_ascii=False)[:6000]}\n\n"
            "Проверка нашла ошибки:\n" + "\n".join(f"- {e}" for e in errors)
            + "\n\nИсправь их и верни ВЕСЬ ответ заново тем же JSON (без пояснений).")


# --------------------------------------------------------------------------- проверка


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip().lstrip("Ss")
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else None


def _starts_with_connective(text: str) -> str:
    low = " ".join(_WORD.findall(text.lower()))
    for word in CONNECTIVES:
        if low == word or low.startswith(word + " "):
            return word
    return ""


def validate(raw: Any, chunk: list[Sentence], limits: Limits) -> tuple[list[Pick], list[str]]:
    """Ответ модели → принятые моменты и ошибки (для второго круга). Ошибочный момент не принимается;
    связка в начале — «мягкая» ошибка: о ней просим, но если модель её не исправила, момент остаётся."""
    by_n = {s.n: s for s in chunk}
    items = raw.get("moments") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return [], ['нужен объект {"moments": [...]}']
    picks: list[Pick] = []
    errors: list[str] = []
    lo, hi = (chunk[0].n, chunk[-1].n) if chunk else (0, 0)
    for idx, item in enumerate(items, 1):
        tag = f"момент {idx}"
        if not isinstance(item, dict):
            errors.append(f"{tag}: не объект")
            continue
        a, b = _as_int(item.get("from")), _as_int(item.get("to"))
        hook = _as_int(item.get("hook"))
        if a is None or b is None:
            errors.append(f"{tag}: from и to — целые номера фраз")
            continue
        if a not in by_n or b not in by_n:
            errors.append(f"{tag}: S{a}–S{b} — таких фраз в списке нет (есть S{lo}–S{hi})")
            continue
        if a > b:
            errors.append(f"{tag}: from S{a} больше to S{b}")
            continue
        first, last = by_n[a], by_n[b]
        length = last.end - first.start
        if length < limits.min_sec:
            errors.append(f"{tag}: S{a}–S{b} длится {length:.0f} с, нужно не меньше {limits.min_sec:g} с — расширь")
            continue
        if length > limits.max_sec:
            errors.append(f"{tag}: S{a}–S{b} длится {length:.0f} с, нужно не больше {limits.max_sec:g} с — сократи")
            continue
        words = sum(by_n[n].words for n in range(a, b + 1) if n in by_n)
        if words < limits.min_words:
            errors.append(f"{tag}: в S{a}–S{b} всего {words} слов, нужно не меньше {limits.min_words}")
            continue
        title = " ".join(str(item.get("title") or "").split())[:100]
        if not title:
            errors.append(f"{tag}: пустой title")
            continue
        soft: list[str] = []
        if hook is None or not (a <= hook <= b):
            soft.append("hook вне момента")
            errors.append(f"{tag}: hook S{hook} должен быть внутри S{a}–S{b}")
            hook = a
        connective = _starts_with_connective(first.text)
        if connective:
            soft.append(f"начало со связки «{connective}»")
            errors.append(f"{tag}: S{a} начинается со связки «{connective}» — начни с фразы, где мысль начинается")
        scores = {}
        for key in SCORE_KEYS:
            try:
                scores[key] = max(0.0, min(10.0, float(item.get(key) or 0)))
            except (TypeError, ValueError):
                scores[key] = 0.0
        picks.append(Pick(a, b, hook, title, str(item.get("why") or "").strip()[:300],
                          str(item.get("topic") or "").strip()[:40], scores, soft))
    # Нахлёсты внутри ответа: ошибка; принятым остаётся сильнейший.
    kept: list[Pick] = []
    for pick in sorted(picks, key=lambda p: -p.score):
        clash = next((k for k in kept if pick.start_n <= k.end_n and k.start_n <= pick.end_n), None)
        if clash:
            errors.append(f"S{pick.start_n}–S{pick.end_n} пересекается с S{clash.start_n}–S{clash.end_n} — "
                          "моменты не должны пересекаться")
            continue
        kept.append(pick)
    return sorted(kept, key=lambda p: p.start_n), errors


# --------------------------------------------------------------------------- круги и слияние


def pick_chunk(model: TextJsonModel, chunk: list[Sentence], limits: Limits, extra: str = "",
               rounds: int = MAX_ROUNDS) -> tuple[list[Pick], dict]:
    """Ответ модели по куску; ошибки — на второй круг. Возвращает (моменты, протокол кругов)."""
    base = chunk_prompt(chunk, limits, extra)
    prompt = base
    log: dict = {"rounds": 0, "errors": []}
    picks: list[Pick] = []
    for _round in range(max(1, rounds)):
        log["rounds"] += 1
        try:
            raw = model.complete_json(prompt, response_schema())
        except ValueError as exc:  # не JSON
            raw, picks, errors = None, [], [f"ответ не JSON: {str(exc)[:120]}"]
        else:
            picks, errors = validate(raw, chunk, limits)
        log["errors"].append(errors)
        if not errors:
            break
        prompt = repair_prompt(base, raw, errors)
    return picks, log


def merge_picks(groups: list[list[Pick]], cap: int) -> list[Pick]:
    """Находки всех кусков → без пересечений (по номерам фраз), сильнейшие, не больше ``cap``, по времени."""
    kept: list[Pick] = []
    for pick in sorted((p for g in groups for p in g), key=lambda p: (-p.score, p.start_n)):
        if any(pick.start_n <= k.end_n and k.start_n <= pick.end_n for k in kept):
            continue
        kept.append(pick)
        if len(kept) >= cap:
            break
    return sorted(kept, key=lambda p: p.start_n)


def picks_to_result(picks: list[Pick], sentences: list[Sentence], *, response: dict | None = None,
                    usage: dict | None = None) -> AnalysisResult:
    by_n = {s.n: s for s in sentences}
    clips: list[AnalysisClip] = []
    for i, pick in enumerate(picks):
        first, last, hook = by_n[pick.start_n], by_n[pick.end_n], by_n.get(pick.hook_n)
        color = COLORS[i % len(COLORS)]
        reason = pick.why
        if hook is not None:
            reason = f"{reason} Крючок: «{hook.text[:120]}»".strip()
        seg = AnalysisSegment(start_sec=round(first.start, 3), end_sec=round(last.end, 3), title=pick.title,
                              description=pick.why, score=pick.score, category=pick.topic or "moment",
                              color=color, reason=reason[:500])
        clips.append(AnalysisClip(title=pick.title, segments=[seg], description=pick.why, score=pick.score,
                                  category=pick.topic or "moment", color=color))
    return AnalysisResult(segments=[c.segments[0] for c in clips], clips=clips, response=response or {},
                          usage=usage or {})


def pick_view(pick: Pick) -> dict:
    return {"from": pick.start_n, "to": pick.end_n, "hook": pick.hook_n, "title": pick.title, "why": pick.why,
            "topic": pick.topic, **pick.scores, "score": pick.score, **({"soft": pick.soft} if pick.soft else {})}


def run(model: TextJsonModel, sentences: list[Sentence], limits: Limits, *, cap: int, extra: str = "",
        check_cancel: Callable[[], None] | None = None,
        progress: Callable[[int, int], None] | None = None) -> AnalysisResult:
    """Весь отбор: куски → круги по каждому → слияние → AnalysisResult (секунды — с краёв фраз)."""
    chunks = chunk_sentences(sentences)
    groups: list[list[Pick]] = []
    logs: list[dict] = []
    for index, chunk in enumerate(chunks):
        if check_cancel:
            check_cancel()
        if progress:
            progress(index, len(chunks))
        picks, log = pick_chunk(model, chunk, limits, extra)
        groups.append(picks)
        logs.append({"from": chunk[0].n, "to": chunk[-1].n, **log, "picked": [pick_view(p) for p in picks]})
    if progress:
        progress(len(chunks), len(chunks))
    final = merge_picks(groups, cap)
    response = {"picker": "sentences", "sentences": len(sentences), "chunks": logs,
                "moments": [pick_view(p) for p in final]}
    usage = {"picker": "sentences", "model": getattr(model, "name", ""), "chunks": len(chunks),
             "repair_rounds": sum(max(0, l["rounds"] - 1) for l in logs)}
    return picks_to_result(final, sentences, response=response, usage=usage)
