"""Язык речи для платного TTS Polza (``language_code`` у ``POST /api/v1/audio/speech``).

Зачем. ElevenLabs (eleven-v4) сам угадывает язык фразы и на русской фразе с латинскими словами («Скачай Live2D
модель») читает её с английским акцентом или целиком по-английски. Промо витубики 07–08.12 спасло только
``language_code: "ru"`` в запросе (память tts-latin-terms). Сервис этот параметр не передавал.

Что знает модуль:

* ``LANGUAGES`` — что можно выбрать: ``auto`` (по тексту, по умолчанию), ``ru``, ``en``;
* ``MODEL_LANGUAGES`` — какие модели Polza принимают ``language_code`` и какие значения. ПРОВЕРЕНО 2026-12-09 по
  ``GET /api/v1/models`` (бесплатно): параметр есть только у ``elevenlabs/eleven-v4`` (``auto | ru | en``); у
  OpenAI, MiniMax, Microsoft, Deepgram и Gemini-TTS через Polza его нет — им параметр не шлём, запрос как раньше;
* ``auto`` — решаем сами по буквам фразы: кириллицы не меньше половины букв — ``ru``; одна латиница — ``en``;
  смесь с перевесом латиницы — не шлём (пусть модель решает сама). Решаем по ЦЕЛОЙ реплике: разметка
  ([пауза]) режет реплику на куски, и кусок «Live2D» без этого ушёл бы как английский.

Gemini TTS (бесплатный, свой ключ) язык определяет сам и такого параметра не имеет — выбор языка на него не влияет.
"""

from __future__ import annotations

import re
from typing import Any

LANGUAGES = ("auto", "ru", "en")
LANGUAGE_LABELS = {"auto": "по тексту", "ru": "русский", "en": "английский"}
DEFAULT_LANGUAGE = "auto"
# Модель Polza → какие значения language_code она принимает (GET /api/v1/models → parameters.language_code).
MODELS_CHECKED = "2026-12-09"
MODEL_LANGUAGES: dict[str, tuple[str, ...]] = {
    "elevenlabs/eleven-v4": ("auto", "ru", "en"),
}
RU_SHARE = 0.5  # доля кириллицы среди букв, с которой фраза — русская
_ALIASES = {
    "": "auto", "auto": "auto", "авто": "auto", "по тексту": "auto", "default": "auto",
    "ru": "ru", "rus": "ru", "russian": "ru", "ru-ru": "ru", "рус": "ru", "русский": "ru",
    "en": "en", "eng": "en", "english": "en", "en-us": "en", "en-gb": "en", "англ": "en", "английский": "en",
}
# Аргумент инструментов add_voiceover / dub_clip / tts_preview (MCP, чат, ИИ-монтажёр).
TOOL_ARG = {"type": "string", "enum": list(LANGUAGES),
            "description": "язык речи polza (language_code; принимает elevenlabs/eleven-v4): auto — по тексту "
                           "(кириллица → ru; по умолчанию), ru, en. Gemini язык определяет сам"}
_CYR = re.compile(r"[а-яё]", re.IGNORECASE)
_LAT = re.compile(r"[a-z]", re.IGNORECASE)


def normalize(value: Any) -> str:
    """``auto | ru | en`` из того, что пришло (None, «русский», «RU»…); непонятное — ValueError с подсказкой."""
    key = " ".join(str(value or "").split()).lower()
    if key in _ALIASES:
        return _ALIASES[key]
    raise ValueError(f"language: {', '.join(LANGUAGES)} (auto — по тексту фразы, ru — русский, en — английский)")


def detect(text: str) -> str:
    """Язык фразы по буквам: ``ru`` / ``en`` / ``""`` (смесь с перевесом латиницы или нет букв — не решаем)."""
    cyr = len(_CYR.findall(str(text or "")))
    lat = len(_LAT.findall(str(text or "")))
    if cyr and cyr >= RU_SHARE * (cyr + lat):
        return "ru"
    if lat and not cyr:
        return "en"
    return ""


def supports(model: str | None) -> bool:
    """Принимает ли модель Polza ``language_code``."""
    return str(model or "").strip() in MODEL_LANGUAGES


def code_for(model: str | None, language: Any, text: str) -> str:
    """Что слать в ``language_code``: ``ru`` / ``en`` или ``""`` — не слать (модель не принимает, язык не ясен)."""
    allowed = MODEL_LANGUAGES.get(str(model or "").strip())
    if not allowed:
        return ""
    lang = normalize(language)
    if lang == "auto":
        lang = detect(text)
    return lang if lang and lang != "auto" and lang in allowed else ""


def pinned(tts: Any, text: str) -> Any:
    """Тот же провайдер, но язык решён по всей реплике (для синтеза по кускам разметки). Без языка — как есть."""
    pin = getattr(tts, "pinned", None)
    return pin(text) if callable(pin) else tts


def cache_tag(tts: Any, text: str) -> str:
    """Добавка к ключу кэша файла голоса: ``|lang:ru``, если язык уходит в запрос; иначе пусто (старые ключи
    файлов Gemini и моделей без языка не меняются)."""
    fn = getattr(tts, "language_for", None)
    code = fn(text) if callable(fn) else ""
    return f"|lang:{code}" if code else ""


def voice_kw(voice: dict) -> dict:
    """``{language: …}`` для get_tts, если язык у голоса выбран; иначе пусто — вызов как раньше."""
    return {"language": voice["language"]} if (voice or {}).get("language") else {}


def catalog() -> dict:
    """Для UI и агентов: что выбрать и каким моделям это важно."""
    return {"languages": [{"id": k, "label": LANGUAGE_LABELS[k]} for k in LANGUAGES], "default": DEFAULT_LANGUAGE,
            "models": {m: list(v) for m, v in MODEL_LANGUAGES.items()}, "checked": MODELS_CHECKED}
