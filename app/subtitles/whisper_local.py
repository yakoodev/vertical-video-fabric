from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Callable

from app.settings import settings
from app.subtitles.contracts import SubtitleResult, SubtitleSegment, SubtitleWord

log = logging.getLogger(__name__)

# Whisper invents speech on instrumental music / room tone. These guards drop it:
# the decoder's own "this is not speech" probability, and a floor on confidence.
_NO_SPEECH_THRESHOLD = 0.6
_MIN_AVG_LOGPROB = -1.0
_MUSIC_LOGPROB = -0.5  # «песня» под музыкой обычно декодируется неуверенно
# Улики из звука (app/subtitles/speech_evidence.py; стенд tools/asr_bench, docs/knowledge/youtube/skrytyj-sloj.md):
# * фантомный текст («Продолжение следует», «Редактор субтитров …») выкидывается, только если детектор голоса слышит
#   речь меньше чем на половине сегмента: живое «Спасибо за просмотр» (фразы sapi_*) он слышит на 0.8–0.9;
# * «поверить датчику»: no_speech > 0.6 при доле детектора < 0.3 — выкинуть, даже если текст уверенный. Один no_speech
#   нельзя: на дубляже под музыкой он 0.9 на чистых репликах (стенд: 62 сегмента дубляжа, 524 слова), а детектор
#   голоса эти реплики слышит (доля 0.7–1.0);
# * тишина по громкости под сегментом — выкинуть всегда.
_PHANTOM_MIN_SHARE = 0.5
_TRUST_NO_SPEECH = 0.6
_TRUST_MAX_SHARE = 0.3


def _is_hallucination(segment: Any, evidence: Any = None) -> bool:
    """True when a decoded segment looks like non-speech (music, silence) rather
    than real dialogue — the usual source of phantom subtitles. ``evidence`` — улики звука
    (``speech_evidence.Evidence``); без них фантомный текст выкидывается по одному стоп-листу, как раньше."""
    no_speech = _num(getattr(segment, "no_speech_prob", None))
    share = None
    if evidence is not None:
        start, end = _num(getattr(segment, "start", None)), _num(getattr(segment, "end", None))
        if start is not None and end is not None:
            if evidence.silent(start, end):
                return True
            share = evidence.share(start, end)
    if _is_phantom(segment) and (share is None or share < _PHANTOM_MIN_SHARE):
        return True
    if no_speech is not None and share is not None and no_speech > _TRUST_NO_SPEECH and share < _TRUST_MAX_SHARE:
        return True
    return _is_non_speech(segment)


def _is_non_speech(segment: Any) -> bool:
    """Старое правило по уверенности декодера (без улик звука)."""
    no_speech = _num(getattr(segment, "no_speech_prob", None))
    avg_logprob = _num(getattr(segment, "avg_logprob", None))
    if avg_logprob is not None and avg_logprob < _MIN_AVG_LOGPROB:
        return True
    if no_speech is not None and no_speech > _NO_SPEECH_THRESHOLD:
        # Как у самого Whisper: «не речь» — когда высокая вероятность тишины И декодер
        # не уверен. Под дубляжом с музыкой no_speech ≈ 0.7–0.93 даже на чистых
        # фразах (уверенность −0.16): по одному no_speech выпадало 85% реплик серии
        # и целые сцены по минуте.
        # Порог «почти наверняка тишина» (0.9) не годится: реальные сцены под
        # музыкой шли с 0.92 и уверенностью −0.33 — и выпадали по 2 минуты.
        if avg_logprob is None or avg_logprob < _MUSIC_LOGPROB:
            return True
    return False


# Спасение слов из «не речи»: пение, TTS-донаты и речь под громкой игрой декодер видит
# неуверенно (средняя уверенность сегмента низкая), и фильтр выкидывал сегмент целиком —
# в расшифровке исходника выходили дыры по 30 с, которые listen на клипе слышал. Слова,
# в которых модель сама уверена, оставляем, если их несколько, они не «ла-ла-ла» и модель
# не считает отрезок тишиной почти наверняка.
_SALVAGE_WORD_PROB = 0.8
_SALVAGE_MIN_WORDS = 3
_SALVAGE_MIN_SHARE = 0.6
_SALVAGE_MAX_NO_SPEECH = 0.9
_SALVAGE_MIN_DISTINCT = 0.5


def _is_phantom(segment: Any) -> bool:
    """Известные «субтитры из ниоткуда» Whisper на тишине и музыке (app/subtitles/phantoms.py)."""
    from app.subtitles.phantoms import is_phantom_text

    return is_phantom_text(getattr(segment, "text", "") or "")


def _salvage_words(segment: Any, evidence: Any = None) -> list[Any]:
    """Уверенные слова сегмента, который фильтр счёл «не речью» (пение, TTS, речь под игрой).

    Пусто — сегмент действительно мусор: известный фантом, почти наверняка тишина (в том числе по звуку: тишина
    громкости или детектор голоса почти не слышит голос при высоком no_speech), мало уверенных слов или повтор
    одного слога («ла-ла-ла»)."""
    if _is_phantom(segment):
        return []
    if evidence is not None and _evidence_says_silence(segment, evidence):
        return []
    no_speech = _num(getattr(segment, "no_speech_prob", None))
    if no_speech is not None and no_speech >= _SALVAGE_MAX_NO_SPEECH:
        return []
    words = [w for w in getattr(segment, "words", None) or [] if str(getattr(w, "word", "") or "").strip()]
    if not words:
        return []
    sure = [w for w in words if (_num(getattr(w, "probability", None)) or 0.0) >= _SALVAGE_WORD_PROB]
    if len(sure) < _SALVAGE_MIN_WORDS or len(sure) < len(words) * _SALVAGE_MIN_SHARE:
        return []
    tokens = [str(getattr(w, "word", "")).strip(" .,!?…-").lower() for w in sure]
    if len(set(tokens)) < len(tokens) * _SALVAGE_MIN_DISTINCT:
        return []
    return sure


class WhisperSubtitleProvider:
    """Local forced-alignment transcription via faster-whisper.

    Unlike an LLM guessing timestamps from audio, Whisper aligns each word to the
    waveform (cross-attention + DTW) and a built-in voice-activity filter skips
    music/non-speech, so karaoke captions stay locked to the spoken audio instead
    of drifting a second or two ahead on some clips.

    Models are heavy to load, so a single instance is cached process-wide per
    (size, device, compute) and reused across renders — one model at a time, unloaded
    after ``WHISPER_IDLE_UNLOAD_SEC`` of idle time or before a heavy task of another
    kind (render, autofocus) takes the queue.
    """

    provider = "whisper"
    _models: dict[tuple[str, str, str], Any] = {}
    _lock = threading.Lock()

    def __init__(self, model_loader: Callable[[str], Any] | None = None) -> None:
        self._loader = model_loader

    def transcribe(self, audio_path: Path, profile: dict, model: str) -> SubtitleResult:
        """Распознать — в очереди тяжёлых задач (app/heavy_queue.py): Whisper large рядом с
        рендером и автофокусом выбивал контейнер за лимит памяти."""
        from app import modules
        from app.heavy_queue import heavy_slot

        # Модуль «Распознавание речи» выключен (app/modules.py) — модель не грузим вовсе.
        modules.require("transcription")
        with heavy_slot("whisper", Path(str(audio_path)).name):
            try:
                return self._transcribe(audio_path, profile, model)
            finally:
                # Простой считается от конца распознавания: пачка клипов модель не перегружает.
                self._schedule_unload()

    def _transcribe(self, audio_path: Path, profile: dict, model: str) -> SubtitleResult:
        size = str(model or "").strip() or settings.whisper_model_size
        whisper = self._get_model(size)
        language = str(profile.get("language") or "").strip() or None
        source, evidence, trimmed = _prepare_audio(audio_path)
        segments_iter, info = whisper.transcribe(
            source,
            language=language,
            word_timestamps=True,
            # Voice-activity filter with a bit of padding: instrumental music and
            # room tone never reach the decoder, which is where hallucinated
            # "lyrics" come from. Сверка субтитров со сказанным (app/speech_heard.py) просит без него:
            # выдумка ей не страшна (важны только совпавшие слова), а VAD теряет речь под игрой.
            vad_filter=bool(profile.get("vad_filter", True)),
            vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 200},
            beam_size=5,
            # Single temperature (no fallback sampling) keeps word timestamps
            # deterministic — otherwise hard segments get retried with random
            # sampling and the same clip can time a word a second off between runs.
            temperature=0.0,
            condition_on_previous_text=False,
            # Anti-hallucination guards: drop windows the model itself thinks are
            # non-speech, low-confidence output, and repetitive gibberish
            # ("ла-ла-ла", subtitle-credits spam) that music tends to produce.
            no_speech_threshold=_NO_SPEECH_THRESHOLD,
            log_prob_threshold=-1.0,
            compression_ratio_threshold=2.4,
            hallucination_silence_threshold=2.0,
        )

        words: list[SubtitleWord] = []
        segments: list[SubtitleSegment] = []
        texts: list[str] = []
        decoded_any = False
        dropped = 0
        salvaged = 0
        want_stats = bool(profile.get("segment_stats"))
        stats: list[dict] = []
        for segment in segments_iter:
            decoded_any = True
            original = segment
            # Belt-and-braces on top of the decoder thresholds: never emit words
            # for a window that scores as non-speech / low confidence.
            if _is_hallucination(segment, evidence):
                kept = _salvage_words(segment, evidence)
                if not kept:
                    dropped += 1
                    continue
                # Пение / TTS / речь под игрой: только уверенные слова, своим сегментом.
                salvaged += 1
                segment = _Salvaged(kept)
            if want_stats:
                stats.append(_segment_stats(original, segment))
            text = str(getattr(segment, "text", "") or "").strip()
            if text:
                texts.append(text)
            seg_start = _num(getattr(segment, "start", None))
            seg_end = _num(getattr(segment, "end", None))
            if text and seg_start is not None and seg_end is not None and seg_end > seg_start:
                segments.append(SubtitleSegment(start=round(seg_start, 3), end=round(seg_end, 3), text=text))
            for word in getattr(segment, "words", None) or []:
                token = str(getattr(word, "word", "") or "").strip()
                start = _num(getattr(word, "start", None))
                end = _num(getattr(word, "end", None))
                if not token or start is None or end is None:
                    continue
                start = round(max(0.0, start), 3)
                end = round(max(end, start + 0.05), 3)
                words.append(SubtitleWord(word=token, start=start, end=end))

        if evidence is not None and words:
            # Фантом, прилипший к живой фразе одним сегментом («…на канал. Продолжение следует.»): его слова подряд,
            # если детектор голоса их не слышит.
            from app.subtitles.phantoms import drop_phantom_runs, phantom_unconfirmed

            before = len(words)
            words = drop_phantom_runs(words, lambda a, b: phantom_unconfirmed(
                a, b, evidence.spans, evidence.levels, evidence.threshold))
            dropped += int(len(words) < before)

        language_name = str(getattr(info, "language", None) or profile.get("language") or "und")

        if not words:
            # Everything the decoder produced scored as non-speech (instrumental
            # music, room tone) — that is a valid "no speech here" answer, so return
            # an empty track instead of failing the render with phantom lyrics.
            if decoded_any and dropped:
                return SubtitleResult(
                    text="",
                    language=language_name,
                    duration=0.0,
                    segments=[],
                    words=[],
                    response={"provider": "whisper", "model": size, "droppedNonSpeech": dropped},
                    usage={"provider": "whisper", "model": size, "requestedModel": model, "droppedNonSpeech": dropped},
                )
            # Nothing came back at all → genuine failure worth surfacing.
            raise RuntimeError("Whisper returned no word-level timestamps")
        return SubtitleResult(
            text=" ".join(texts) or " ".join(word.word for word in words),
            language=language_name,
            duration=words[-1].end,
            segments=segments or [SubtitleSegment(words[0].start, words[-1].end, " ".join(w.word for w in words))],
            words=words,
            response={"provider": "whisper", "model": size, **({"segmentStats": stats} if want_stats else {})},
            usage={
                "provider": "whisper",
                "model": size,
                "requestedModel": model,
                "whisperLanguageProbability": round(_num(getattr(info, "language_probability", None)) or 0.0, 3),
                "droppedNonSpeech": dropped,
                "salvagedSegments": salvaged,
                **({"trimmedTailAt": trimmed} if trimmed is not None else {}),
            },
        )

    def detect_language(self, clips: list[Any], model: str = "") -> list[dict[str, float]]:
        """Язык каждого отрезка (float32 16 кГц, до 30 с): ``{язык: вероятность}``. Один проход кодировщика на
        отрезок, без распознавания — app/tiny_asr.probe_language решает по нему, кому отдать запись."""
        from app import modules
        from app.heavy_queue import heavy_slot

        modules.require("transcription")
        with heavy_slot("whisper", "язык записи"):
            try:
                whisper = self._get_model(str(model or "").strip() or settings.whisper_model_size)
                return [dict(whisper.detect_language(clip)[2]) for clip in clips]
            finally:
                self._schedule_unload()

    # Модель (large — полтора гигабайта) выгружается после простоя: память машины
    # небольшая, а распознают клипы редко и пачками.
    _unload_timer: threading.Timer | None = None

    @classmethod
    def _cancel_unload(cls) -> None:
        with cls._lock:
            if cls._unload_timer is not None:
                cls._unload_timer.cancel()
                cls._unload_timer = None

    @classmethod
    def _schedule_unload(cls) -> None:
        idle = max(0.0, float(settings.whisper_idle_unload_sec))
        with cls._lock:
            if cls._unload_timer is not None:
                cls._unload_timer.cancel()
                cls._unload_timer = None
            if not cls._models:
                return
            timer = threading.Timer(idle, cls.unload)
            timer.daemon = True
            cls._unload_timer = timer
            timer.start()

    @classmethod
    def unload(cls) -> None:
        """Выгрузить модель и отдать её память системе (gc + malloc_trim, app/memory.py).

        Просто убрать ссылку мало: glibc оставлял освобождённые веса в своих кучах, и RSS
        процесса после выгрузки не падал."""
        from app import memory

        with cls._lock:
            if cls._unload_timer is not None:
                cls._unload_timer.cancel()
                cls._unload_timer = None
            if not cls._models:
                return
            names = ", ".join(key[0] for key in cls._models)
            cls._models.clear()
        before = memory.rss_mb()
        memory.release()
        log.info("whisper: модель %s выгружена, RSS %s → %s МБ", names, memory.fmt(before), memory.fmt(memory.rss_mb()))

    def _get_model(self, size: str) -> Any:
        from app import modules

        modules.require("transcription")
        key = (size, settings.whisper_device, settings.whisper_compute_type)
        self._cancel_unload()
        with self._lock:
            model = self._models.get(key)
            if model is not None:
                return model
            # Держим в памяти одну модель: память машины небольшая, а large-v3 рядом с
            # turbo — лишние полтора гигабайта. Старую отдаём системе до загрузки новой.
            stale = bool(self._models)
            self._models.clear()
        if stale:
            from app import memory

            memory.release()
        with self._lock:
            model = self._models.get(key)
            if model is None:
                model = self._load(size)
                self._models[key] = model
            return model

    def _load(self, size: str) -> Any:
        if self._loader is not None:
            return self._loader(size)
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:  # pragma: no cover - depends on optional install
            raise RuntimeError(
                "faster-whisper is not installed; install it or pick another subtitle provider"
            ) from exc
        settings.whisper_model_dir.mkdir(parents=True, exist_ok=True)
        return WhisperModel(
            size,
            device=settings.whisper_device,
            compute_type=settings.whisper_compute_type,
            download_root=str(settings.whisper_model_dir),
        )


def _evidence_says_silence(segment: Any, evidence: Any) -> bool:
    start, end = _num(getattr(segment, "start", None)), _num(getattr(segment, "end", None))
    if start is None or end is None:
        return False
    if evidence.silent(start, end):
        return True
    share = evidence.share(start, end)
    no_speech = _num(getattr(segment, "no_speech_prob", None))
    return share is not None and no_speech is not None and no_speech > _TRUST_NO_SPEECH and share < _TRUST_MAX_SHARE


def _prepare_audio(audio_path: Any) -> tuple[Any, Any, float | None]:
    """Звук для Whisper и улики: (что отдать в transcribe, Evidence или None, где обрезан хвост тишины или None).

    Хвост почти тишины длиннее 3 с (голосовое, озвучка с запасом, клип с тишиной в конце) Whisper не отдаём: когда
    окно 30 с целиком тихое, декодер пишет титры или повторяет последнюю фразу. Начало не трогаем — время слов
    остаётся временем файла. Файл не прочитался (тесты, нет декодера) — путь как есть, без улик."""
    from app.subtitles import speech_evidence as SE

    audio = SE.load_audio(audio_path)
    if audio is None or not len(audio):
        return str(audio_path), None, None
    try:
        evidence = SE.Evidence.of(audio)
    except Exception:  # noqa: BLE001 - улики необязательны
        return audio, None, None
    cut = SE.speech_end_cut(evidence.levels, evidence.threshold)
    if cut is not None and cut * SE.RATE < len(audio):
        return audio[: int(cut * SE.RATE)], evidence, cut
    return audio, evidence, None


class _Salvaged:
    """Сегмент из спасённых слов: текст и границы — по ним."""

    def __init__(self, words: list[Any]):
        self.words = words
        self.text = " ".join(str(getattr(w, "word", "")).strip() for w in words)
        self.start = _num(getattr(words[0], "start", None))
        self.end = _num(getattr(words[-1], "end", None))


def _segment_stats(original: Any, segment: Any) -> dict:
    """Уверенность декодера по сегменту (``profile["segment_stats"]``: фильтр шума тиммейтов, app/meme_edit_team.py):
    средний логарифм вероятности, «это не речь», сжатие (повторы), спасён ли из «не речи», слова с вероятностью."""
    def rnd(value: Any) -> float | None:
        num = _num(value)
        return None if num is None else round(num, 3)

    return {
        "start": rnd(getattr(segment, "start", None)), "end": rnd(getattr(segment, "end", None)),
        "text": str(getattr(segment, "text", "") or "").strip(),
        "avg_logprob": rnd(getattr(original, "avg_logprob", None)),
        "no_speech_prob": rnd(getattr(original, "no_speech_prob", None)),
        "compression_ratio": rnd(getattr(original, "compression_ratio", None)),
        "salvaged": segment is not original,
        "words": [{"word": str(getattr(w, "word", "") or "").strip(), "start": rnd(getattr(w, "start", None)),
                   "end": rnd(getattr(w, "end", None)), "p": rnd(getattr(w, "probability", None))}
                  for w in getattr(segment, "words", None) or [] if str(getattr(w, "word", "") or "").strip()],
    }


def _num(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# Рендер или автофокус занимает очередь — модель Whisper ему не нужна: выгрузить заранее.
def _register_release() -> None:
    from app.heavy_queue import release_before_other

    release_before_other("whisper", WhisperSubtitleProvider.unload)


_register_release()
