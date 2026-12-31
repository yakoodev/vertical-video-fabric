"""Анализ источника отбором по номерам фраз (``app/ai/sentence_pick.py``) — вместо секунд от видеомодели.

Включается настройкой ``analysis_picker`` = ``sentences`` (env ``ANALYSIS_PICKER``); по умолчанию ``timestamps`` —
прежний путь (модель смотрит видео и сама называет секунды), он же откат. Новый путь берётся, только когда:

* режим не «пересказ серии» (там свои многокусковые клипы и проверки);
* у поставщика есть текстовая модель (``app/ai/text_models.py``; ``action`` — нет);
* в источнике хватает речи (визуальный ролик без слов — старым путём).

Текстовую модель можно взять другую, чем поставщик анализа: настройка ``analysis_picker_text`` (например ``claude`` —
Claude по ключу голосового монтажа). Иначе — модель самого поставщика.
"""

from __future__ import annotations

from typing import Any, Callable

from app.ai import sentence_pick as SP
from app.ai.contracts import AnalysisResult
from app.ai.text_models import text_model_for
from app.settings import settings

PICKER_SETTING = "analysis_picker"
PICKER_TEXT_SETTING = "analysis_picker_text"
PICKERS = ("timestamps", "sentences")
DEFAULT_PICKER = "timestamps"


def picker_mode(store: Any) -> str:
    getter = getattr(store, "get_app_setting_value", None)
    value = str((getter(PICKER_SETTING, "") if getter else "") or "").strip().lower()
    if value not in PICKERS:
        value = str(getattr(settings, "analysis_picker", "") or "").strip().lower()
    return value if value in PICKERS else DEFAULT_PICKER


def limits_for(store: Any, clip_format: str) -> SP.Limits:
    if clip_format == "16:9":
        from app.ai.service_options import _landscape_max_clip_sec

        return SP.Limits(max_sec=max(SP.MAX_MOMENT_SEC, _landscape_max_clip_sec(store)))
    return SP.Limits()


def source_sentences(store: Any, source: dict, analyzer_source: dict | None = None,
                     progress: Callable[..., None] | None = None) -> list[SP.Sentence]:
    """Фразы источника: из сохранённой расшифровки, а нет её — Whisper (и сохранить, как у анализа Gemini)."""
    source_id = int(source["id"])
    cues = store.get_source_transcript(source_id)
    if not cues:
        from app.ai.transcript import transcribe_source_cues, transcript_model
        from app.source_audio import speech_mix

        if progress:
            progress("transcript")
        tracks = speech_mix(source)
        path = (source if tracks or analyzer_source is None else analyzer_source).get("local_path")
        cues = transcribe_source_cues(path, tracks=tracks)
        if cues:
            store.set_source_transcript(source_id, cues, transcript_model(cues))
    return SP.build_sentences(cues or [])


def try_sentence_analysis(
    store: Any,
    source: dict,
    analyzer_source: dict,
    *,
    provider: str,
    model: str,
    clip_format: str,
    segment_options: dict | None,
    extra: str = "",
    check_cancel: Callable[[], None] | None = None,
    progress: Callable[..., None] | None = None,
    text_model: Any = None,
) -> AnalysisResult | None:
    """AnalysisResult по номерам фраз или None — тогда анализ идёт прежним путём."""
    from app.ai.service_options import ANALYSIS_MODE_HIGHLIGHTS, _highlights_clip_cap

    if picker_mode(store) != "sentences":
        return None
    if segment_options and segment_options.get("mode") != ANALYSIS_MODE_HIGHLIGHTS:
        return None
    getter = getattr(store, "get_app_setting_value", None)
    text_provider = str((getter(PICKER_TEXT_SETTING, "") if getter else "") or "").strip().lower()
    if text_model is None:
        if text_provider and text_provider != provider:
            text_model = text_model_for(text_provider, "", store)
        else:
            text_model = text_model_for(provider, model, store)
    if text_model is None:
        return None
    duration = float(source.get("duration_sec") or 0)
    sentences = source_sentences(store, source, analyzer_source, progress)
    if not SP.speech_ok(sentences, duration):
        return None
    if check_cancel:
        check_cancel()

    def chunk_progress(done: int, total: int) -> None:
        if progress:
            progress("windows", done, total)

    return SP.run(text_model, sentences, limits_for(store, clip_format), cap=_highlights_clip_cap(duration),
                  extra=extra, check_cancel=check_cancel, progress=chunk_progress)
