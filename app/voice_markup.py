"""Единая разметка реплик озвучки: пишется один раз, понимает её любой движок (docs/voice/markup.md).

Идея — из разбора VoiceStudio (docs/research/repos-2026-12-01.md, §8; код не брали — AGPL): один сценарий звучит
одинаково на ElevenLabs (через Polza), Gemini TTS и локальном движке. Разметка (по-русски, читается глазами):

* пауза — ``[пауза]`` (0.5 с), ``[пауза 0.8]``, ``[пауза 0,8]``, ``[пауза 300 мс]``, ``[пауза 1 с]``; ``…``/``...`` —
  короткая «мягкая» пауза (движки делают её сами);
* темп куска — ``[медленно]…[/медленно]``, ``[быстро]…[/быстро]``;
* акцент на слове — ``+слово`` или ``*слово*`` (``*два слова*``);
* ударение — ``зам+ок`` (плюс перед ударной гласной) или готовый знак ударения «замо́к»;
* эмоция реплики — ``[шёпотом]``, ``[испуганно]``, ``[радостно]``, ``[устало]``, ``[грустно]``, ``[сердито]``,
  ``[удивлённо]``, ``[спокойно]``, ``[громко]``, ``[взволнованно]``, ``[нежно]``.

``parse`` → промежуточное представление ``VoiceLine`` (куски текста и паузы); ``plain()`` — текст без разметки (он
идёт в субтитры и в сверку Whisper-ом); ``render(line, engine)`` — что отправить движку: части-запросы (текст и
темп) и тишина между ними. Чего движок не умеет — убирается, а в ``warnings`` — что и почему (их показывают
``add_voiceover``, ``tts_preview`` и ``check_voiceover``). ``speak`` — синтез по частям и склейка ffmpeg-ом.

Как движки получают разметку:

* **ElevenLabs v2/turbo/flash** — пауза ``<break time="0.5s" />`` внутри текста, ударение знаком ударения (U+0301);
  эмоций и акцента нет (предупреждение);
* **ElevenLabs v3 и новее** (по умолчанию eleven-v4) — эмоция тегом ``[whispers]``, акцент ПРОПИСНЫМИ, ``<break>``
  эти модели не понимают: короткая пауза — «…», длинная — отдельный запрос и тишина;
* **Gemini TTS** — ударение знаком ударения, короткие паузы — «…»/«—», длинные — отдельный запрос и тишина.
  Эмоция — указанием на естественном языке (``instruction``), но ОТПРАВЛЯЕТСЯ оно только при
  ``GEMINI_TTS_STYLE_HINTS=1``: 13.11 Gemini зачитывал указания вслух (app/dubbing.py). Включено — add_voiceover
  слушает начало, зачитанное указание → тот же текст ещё раз без него;
* **локальный движок / сухой прогон** — паузы тишиной между частями, ударение плюсом (``зам+ок``, как у
  Silero/ESpeech), эмоции и акцента нет.

Темп куска у всех — отдельным запросом и ``atempo`` (×0.88 медленно, ×1.12 быстро) после синтеза.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

PAUSE_DEFAULT_SEC = 0.5
PAUSE_SOFT_SEC = 0.4  # «…»: локальный движок делает эту паузу тишиной только если её некому сделать
PAUSE_MIN_SEC = 0.1
PAUSE_MAX_SEC = 3.0
SPLIT_PAUSE_SEC = 0.6  # пауза длиннее — отдельный запрос и тишина (там, где движок не умеет паузу в тексте)
TEMPO = {None: 1.0, "slow": 0.88, "fast": 1.12}
RATE_TAGS = {"медленно": "slow", "медленнее": "slow", "быстро": "fast", "быстрее": "fast"}
EMOTIONS = {
    "шёпотом": "whisper", "шепотом": "whisper", "шёпот": "whisper", "шепот": "whisper",
    "испуганно": "scared", "страшно": "scared", "радостно": "happy", "весело": "happy",
    "устало": "tired", "грустно": "sad", "печально": "sad", "сердито": "angry", "зло": "angry", "злобно": "angry",
    "удивлённо": "surprised", "удивленно": "surprised", "спокойно": "calm", "громко": "loud",
    "взволнованно": "excited", "восторженно": "excited", "нежно": "tender", "ласково": "tender",
}
EMOTION_RU = {"whisper": "шёпотом", "scared": "испуганно", "happy": "радостно", "tired": "устало", "sad": "грустно",
              "angry": "сердито", "surprised": "удивлённо", "calm": "спокойно", "loud": "громко",
              "excited": "взволнованно", "tender": "нежно"}
# ElevenLabs v3+: аудиотеги (английские, работают с текстом на любом языке).
ELEVEN_TAGS = {"whisper": "whispers", "scared": "scared", "happy": "happy", "tired": "tired", "sad": "sad",
               "angry": "angry", "surprised": "surprised", "calm": "calm", "loud": "shouting", "excited": "excited",
               "tender": "softly"}
# Gemini: указание на естественном языке.
GEMINI_STYLE = {"whisper": "in a quiet whisper", "scared": "in a scared, trembling voice", "happy": "joyfully",
                "tired": "in a tired voice", "sad": "sadly", "angry": "angrily", "surprised": "with surprise",
                "calm": "calmly", "loud": "loudly", "excited": "excitedly", "tender": "tenderly"}
ENGINES = ("elevenlabs", "elevenlabs_v3", "gemini", "generic", "local")
ACUTE = "́"
VOWELS = set("аеёиоуыэюяАЕЁИОУЫЭЮЯ")

_TOKEN = re.compile(r"\[(/?)\s*([^\[\]\n]{1,40}?)\s*\]|…|\.{3}|\*([^*\n]{1,120})\*")
_WORD = re.compile(r"\+?[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё́+\-]*")
_PAUSE = re.compile(r"^пауза(?:\s+([\d]+(?:[.,]\d+)?)\s*(мс|ms|с|сек|s)?)?$")
_LETTER = re.compile(r"[A-Za-zА-Яа-яЁё0-9]")


class MarkupError(ValueError):
    """Неизвестный движок разметки. Сама разметка ошибок не даёт: незнакомое убирается с предупреждением."""


@dataclass
class Piece:
    """Кусок реплики: текст (с темпом, акцентом, ударением) или пауза."""

    kind: str  # "text" | "pause"
    text: str = ""
    rate: str | None = None
    emph: bool = False
    stress: int | None = None  # индекс ударной гласной в text
    sec: float = 0.0
    soft: bool = False  # «…»: пауза-пунктуация


@dataclass
class VoiceLine:
    raw: str
    pieces: list[Piece] = field(default_factory=list)
    emotion: str | None = None
    lead_pause: float = 0.0  # пауза в самом начале реплики (перед первым словом)
    tail_pause: float = 0.0  # пауза в самом конце (после последнего слова)
    warnings: list[str] = field(default_factory=list)
    marked: bool = False  # в тексте была разметка

    def plain(self) -> str:
        """Текст без разметки: в субтитры, в описание файла и в сверку «услышано = написано»."""
        out = []
        for p in self.pieces:
            if p.kind == "pause":
                out.append((p.text or "…") if p.soft else " ")
            else:
                out.append(p.text)
        return clean("".join(out))

    def words(self) -> int:
        return len(re.findall(r"[A-Za-zА-Яа-яЁё0-9]+", self.plain()))


@dataclass
class Part:
    kind: str  # "speech" | "silence"
    text: str = ""
    tempo: float = 1.0
    sec: float = 0.0

    def as_dict(self) -> dict:
        if self.kind == "silence":
            return {"silence": round(self.sec, 3)}
        return {"text": self.text, **({"tempo": self.tempo} if abs(self.tempo - 1.0) > 1e-6 else {})}


@dataclass
class Rendered:
    engine: str
    parts: list[Part]
    instruction: str = ""  # указание к речи (Gemini), уже вставлено в части, если отправляется
    warnings: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        """Всё, что уйдёт движку текстом (для оценки цены и тестов)."""
        return " | ".join(p.text for p in self.parts if p.kind == "speech")

    @property
    def chars(self) -> int:
        return sum(len(p.text) for p in self.parts if p.kind == "speech")

    def simple(self) -> bool:
        return len(self.parts) == 1 and self.parts[0].kind == "speech" and abs(self.parts[0].tempo - 1.0) < 1e-6

    def signature(self) -> str:
        """Ключ кэша файла: простой текст — сам текст (старые файлы озвучки находятся как раньше)."""
        if self.simple():
            return self.parts[0].text
        return json.dumps([p.as_dict() for p in self.parts], ensure_ascii=False, sort_keys=True)


def clean(text: str) -> str:
    text = " ".join(str(text or "").split())
    text = re.sub(r"\s+([,.!?;:…»)])", r"\1", text)
    text = re.sub(r"([«(])\s+", r"\1", text)
    return text.strip()


def has_markup(text: str) -> bool:
    raw = str(text or "")
    return bool(_TOKEN.search(raw)) or "+" in raw or ACUTE in raw


# --------------------------------------------------------------------------- разбор


def _pause_sec(name: str, warnings: list[str]) -> float | None:
    m = _PAUSE.match(name)
    if not m:
        return None
    if not m.group(1):
        return PAUSE_DEFAULT_SEC
    value = float(m.group(1).replace(",", "."))
    if (m.group(2) or "").lower() in ("мс", "ms"):
        value /= 1000.0
    if not PAUSE_MIN_SEC <= value <= PAUSE_MAX_SEC:
        fixed = min(PAUSE_MAX_SEC, max(PAUSE_MIN_SEC, value))
        warnings.append(f"[{name}]: пауза {value:g} с вне {PAUSE_MIN_SEC:g}–{PAUSE_MAX_SEC:g} с — поставил {fixed:g} с")
        value = fixed
    return round(value, 3)


def _word_piece(word: str, rate: str | None, emph: bool) -> Piece:
    """Слово: ``+слово`` — акцент; ``зам+ок`` / «замо́к» — ударение."""
    if word.startswith("+") and len(word) > 1:
        emph, word = True, word[1:]
    stress = None
    out = []
    i = 0
    while i < len(word):
        ch = word[i]
        if ch == "+" and out and i + 1 < len(word) and word[i + 1] in VOWELS:
            stress = len(out)
            i += 1
            continue
        if ch == ACUTE:
            if out and out[-1] in VOWELS:
                stress = len(out) - 1
            i += 1
            continue
        out.append(ch)
        i += 1
    return Piece("text", "".join(out), rate=rate, emph=emph, stress=stress)


def _text_pieces(run: str, rate: str | None, emph: bool = False) -> list[Piece]:
    pieces: list[Piece] = []
    pos = 0
    for m in _WORD.finditer(run):
        word = m.group(0)
        special = emph or word.startswith("+") or ACUTE in word or re.search(r"[А-Яа-яЁё]\+[аеёиоуыэюяАЕЁИОУЫЭЮЯ]", word)
        if not special:
            continue
        if m.start() > pos:
            pieces.append(Piece("text", run[pos:m.start()], rate=rate, emph=emph))
        pieces.append(_word_piece(word, rate, emph))
        pos = m.end()
    if pos < len(run):
        pieces.append(Piece("text", run[pos:], rate=rate, emph=emph))
    return pieces


def parse(raw: Any) -> VoiceLine:
    """Реплика с разметкой → ``VoiceLine``. Незнакомое и лишнее — убирается с предупреждением, не ошибка."""
    text = " ".join(str(raw or "").split())
    line = VoiceLine(raw=text, marked=has_markup(text))
    rate: str | None = None
    rate_tag = ""
    pos = 0
    pieces: list[Piece] = []
    for m in _TOKEN.finditer(text):
        if m.start() > pos:
            pieces += _text_pieces(text[pos:m.start()], rate)
        pos = m.end()
        token = m.group(0)
        if token in ("…", "..."):
            pieces.append(Piece("pause", text=token, sec=PAUSE_SOFT_SEC, soft=True))
            continue
        if m.group(3) is not None:  # *акцент*
            pieces += _text_pieces(m.group(3), rate, emph=True)
            continue
        closing, name = bool(m.group(1)), m.group(2).strip().lower()
        if name in RATE_TAGS:
            if closing:
                if rate is None:
                    line.warnings.append(f"[/{name}] без открывающего [{name}] — убран")
                rate = None
            else:
                if rate is not None and RATE_TAGS[name] != rate:
                    line.warnings.append(f"[{name}] внутри [{rate_tag}] — прошлый темп закрыт")
                rate, rate_tag = RATE_TAGS[name], name
            continue
        if closing:
            line.warnings.append(f"[/{name}]: закрывать нужно только [медленно]/[быстро] — убран")
            continue
        sec = _pause_sec(name, line.warnings)
        if sec is not None:
            pieces.append(Piece("pause", sec=sec))
            continue
        if name in EMOTIONS:
            if line.emotion is None:
                line.emotion = EMOTIONS[name]
            elif EMOTIONS[name] != line.emotion:
                line.warnings.append(f"[{name}]: одна эмоция на реплику — оставил [{EMOTION_RU[line.emotion]}]")
            continue
        line.warnings.append(f"тег [{name}] не знаю — убран (есть: пауза, медленно, быстро, "
                             f"{', '.join(sorted(set(EMOTION_RU.values())))})")
    if pos < len(text):
        pieces += _text_pieces(text[pos:], rate)
    if rate is not None:
        line.warnings.append(f"[{rate_tag}] не закрыт — темп до конца реплики")
    # Паузы по краям реплики — это паузы между репликами (их ставит раскладка, а не файл).
    while pieces and (pieces[0].kind == "pause" or not pieces[0].text.strip()):
        p = pieces.pop(0)
        if p.kind == "pause" and not p.soft:
            line.lead_pause = round(line.lead_pause + p.sec, 3)
    soft_tail: list[Piece] = []
    while pieces and (pieces[-1].kind == "pause" or not pieces[-1].text.strip()):
        p = pieces.pop()
        if p.kind == "pause" and p.soft:
            soft_tail.insert(0, p)  # «…» в конце — пунктуация, остаётся
        elif p.kind == "pause":
            line.tail_pause = round(line.tail_pause + p.sec, 3)
    pieces += soft_tail[:1]
    line.pieces = pieces
    return line


# --------------------------------------------------------------------------- движки


def engine_of(tts: Any) -> str:
    """Какой разметкой говорить с провайдером: gemini, elevenlabs(_v3), generic (другие платные), local."""
    name = str(getattr(tts, "name", "") or "").lower()
    model = str(getattr(tts, "model", "") or "").lower()
    if name == "gemini":
        return "gemini"
    if "eleven" in model:
        return "elevenlabs_v3" if re.search(r"(?:^|[^a-z])v([3-9]|\d{2})", model) else "elevenlabs"
    if name == "polza":
        return "generic"
    return "local"


def _stressed(piece: Piece, how: str) -> str:
    text, i = piece.text, piece.stress
    if i is None or how == "none":
        return text
    if how == "plus":
        return text[:i] + "+" + text[i:]
    return text[:i + 1] + ACUTE + text[i + 1:]


@dataclass(frozen=True)
class _Engine:
    label: str
    stress: str  # acute | plus | none
    emph_caps: bool
    break_tags: bool  # <break time="…"/> внутри текста
    inline_short: bool  # короткую паузу — пунктуацией в тексте
    emotion: str  # tags | instruction | none


_CFG = {
    "elevenlabs": _Engine("ElevenLabs (v2)", "acute", False, True, True, "none"),
    "elevenlabs_v3": _Engine("ElevenLabs v3+", "acute", True, False, True, "tags"),
    "gemini": _Engine("Gemini TTS", "acute", False, False, True, "instruction"),
    "generic": _Engine("этот движок", "none", False, False, False, "none"),
    "local": _Engine("локальный движок", "plus", False, False, False, "none"),
}


def render(line: VoiceLine, engine: str, *, style_hints: bool | None = None) -> Rendered:
    """``VoiceLine`` → что отправить движку ``engine`` (``ENGINES``). ``style_hints`` — отправлять ли Gemini указание
    к речи (по умолчанию — настройка ``GEMINI_TTS_STYLE_HINTS``)."""
    if engine not in _CFG:
        raise MarkupError(f"движок разметки: {', '.join(ENGINES)}")
    cfg = _CFG[engine]
    warnings = list(line.warnings)
    parts: list[Part] = []
    buf: list[str] = []
    rate: str | None = None
    emph_lost = stress_lost = False

    def flush() -> None:
        text = clean("".join(buf))
        buf.clear()
        if not text:
            return
        if not _LETTER.search(text):  # одна пунктуация между паузами — к прошлой части
            if parts and parts[-1].kind == "speech":
                parts[-1].text = clean(parts[-1].text + text)
            return
        parts.append(Part("speech", text, tempo=TEMPO[rate]))

    for p in line.pieces:
        if p.kind == "pause":
            if p.soft:
                buf.append(p.text or "…")
            elif cfg.break_tags:
                buf.append(f' <break time="{p.sec:g}s" /> ')
            elif cfg.inline_short and p.sec < SPLIT_PAUSE_SEC:
                buf.append(" — ")
            else:
                flush()
                if parts and parts[-1].kind == "silence":
                    parts[-1].sec = round(parts[-1].sec + p.sec, 3)
                elif parts:
                    parts.append(Part("silence", sec=p.sec))
            continue
        if p.rate != rate:
            flush()
            rate = p.rate
        word = _stressed(p, cfg.stress)
        if p.stress is not None and cfg.stress == "none":
            stress_lost = True
        if p.emph:
            if cfg.emph_caps:
                word = word.upper()
            else:
                emph_lost = True
        buf.append(word)
    flush()
    while parts and parts[-1].kind == "silence":
        parts.pop()

    instruction = ""
    if line.emotion:
        tag = EMOTION_RU[line.emotion]
        if cfg.emotion == "tags":
            for part in parts:
                if part.kind == "speech":
                    part.text = f"[{ELEVEN_TAGS[line.emotion]}] {part.text}"
        elif cfg.emotion == "instruction":
            instruction = f"Say {GEMINI_STYLE[line.emotion]}:"
            if style_hints is None:
                from app.settings import settings

                style_hints = bool(getattr(settings, "gemini_tts_style_hints", False))
            if style_hints:
                for part in parts:
                    if part.kind == "speech":
                        part.text = f"{instruction} {part.text}"
                warnings.append(f"[{tag}] у Gemini — указанием «{instruction}»: если модель его зачитает, фраза "
                                "синтезируется ещё раз без него")
            else:
                instruction = ""
                warnings.append(f"[{tag}] Gemini не передаётся (указания модель зачитывает вслух; включает владелец "
                                "— GEMINI_TTS_STYLE_HINTS=1): характер — выбором голоса")
        else:
            warnings.append(f"[{tag}]: {cfg.label} эмоций не понимает — убрано; эмоции есть у ElevenLabs v3+")
    if emph_lost:
        warnings.append(f"акцент (+слово, *слово*): {cfg.label} его не понимает — слово прочитано ровно")
    if stress_lost:
        warnings.append(f"ударение (зам+ок): {cfg.label} знак ударения не понимает — убран; если читает неверно, "
                        "напиши слово как слышится")
    return Rendered(engine, parts or [Part("speech", line.plain())], instruction, list(dict.fromkeys(warnings)))


def render_for(tts: Any, raw: Any, *, style_hints: bool | None = None) -> tuple[VoiceLine, Rendered]:
    line = parse(raw)
    return line, render(line, engine_of(tts), style_hints=style_hints)


def without_instruction(rendered: Rendered) -> Rendered:
    """То же без указания к речи (Gemini его зачитал — повторяем без него)."""
    if not rendered.instruction:
        return rendered
    cut = rendered.instruction + " "
    parts = [Part(p.kind, p.text[len(cut):] if p.text.startswith(cut) else p.text, p.tempo, p.sec)
             for p in rendered.parts]
    return Rendered(rendered.engine, parts, "", rendered.warnings)


# --------------------------------------------------------------------------- синтез


def speak(tts: Any, rendered: Rendered, out_path: Path) -> Any:
    """Синтез по частям: простой текст — один запрос; иначе каждая речь отдельно (``atempo`` для темпа), тишина
    между ними, склейка в ``out_path``. Цена — сумма частей (нет цены у части — None)."""
    from app.dubbing import Speech, _run

    if rendered.simple():
        return tts.synthesize(rendered.parts[0].text, out_path)
    from app.tts_language import pinned

    # Язык речи (Polza language_code) — по всей реплике, не по куску: «Live2D» между паузами — всё ещё русская фраза.
    tts = pinned(tts, " ".join(p.text for p in rendered.parts if p.kind != "silence"))
    work = out_path.parent / f"{out_path.stem}-mk-{uuid4().hex[:8]}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        inputs: list[str] = []
        graph: list[str] = []
        cost: float | None = 0.0
        n = 0
        for i, part in enumerate(rendered.parts):
            if part.kind == "silence":
                graph.append(f"aevalsrc=0:s=24000:d={part.sec:.3f},aformat=sample_fmts=fltp:channel_layouts=mono[p{i}]")
                continue
            speech = tts.synthesize(part.text, work / f"s{i}{out_path.suffix or '.mp3'}")
            if speech.cost_rub is None:
                cost = None
            elif cost is not None:
                cost += float(speech.cost_rub)
            inputs += ["-i", str(speech.path)]
            tempo = f",atempo={part.tempo:.4f}" if abs(part.tempo - 1.0) > 1e-6 else ""
            graph.append(f"[{n}:a]aresample=24000,aformat=sample_fmts=fltp:channel_layouts=mono{tempo}[p{i}]")
            n += 1
        k = len(rendered.parts)
        graph.append("".join(f"[p{i}]" for i in range(k)) + f"concat=n={k}:v=0:a=1[out]")
        codec = ["-c:a", "libmp3lame", "-b:a", "128k"] if out_path.suffix == ".mp3" else []
        _run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *inputs, "-filter_complex", ";".join(graph),
              "-map", "[out]", *codec, str(out_path)])
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return Speech(out_path, round(cost, 4) if cost is not None else None, {"parts": len(rendered.parts)})


def markup_help() -> str:
    """Короткая справка для описаний инструментов."""
    return ("Разметка в text/say: [пауза 0.5] (или …), [медленно]…[/медленно], [быстро]…[/быстро], акцент +слово "
            "или *слово*, ударение зам+ок, эмоция реплики [шёпотом]/[испуганно]/[радостно]/[устало]/[грустно]/"
            "[сердито]/[удивлённо]/[спокойно]. В субтитры идёт текст без разметки; чего движок не умеет — убрано, "
            "в ответе markup_warnings")


__all__ = ["VoiceLine", "Rendered", "Part", "Piece", "parse", "render", "render_for", "engine_of", "speak",
           "has_markup", "clean", "without_instruction", "markup_help", "ENGINES"]
