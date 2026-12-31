"""Speech transcript for the analysis stage: TinyASR for Russian speech, Whisper for the rest.

A timestamped, verbatim speech transcript handed to the video LLM alongside the
clip. It "hears" the audio natively already, but its internal ASR is lossy
(fast/quiet/overlapping speech, names, slang) — a Whisper transcript gives it
exact words and exact timecodes, which sharpens cut boundaries on complete
spoken lines, captures quotable lines/punchlines word-for-word, and curbs
invented timestamps. Most useful on speech-heavy sources; little gain on
visual-only action.

Русскую речь распознаёт TinyASR (app/tiny_asr.py, в разы быстрее); другой язык, сбой или выключенный TinyASR —
Whisper, как раньше. Расшифровка — для поиска и анализа: субтитры клипа из неё не делаются, их Whisper слушает сам.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from app.settings import settings

log = logging.getLogger(__name__)


class Cues(list):
    """Реплики ``[{start, end, text}]`` — обычный список — и чем распознаны (``sources.transcript_model``)."""

    model = ""


def transcript_model(cues: Any) -> str:
    """Чем распознаны реплики ``transcribe_source_cues``; неизвестно — модель Whisper из настроек."""
    return str(getattr(cues, "model", "") or settings.whisper_model_size)


def transcribe_source_cues(local_path: str | None, model: str | None = None,
                           tracks: Any = None, strict: bool = False,
                           progress: Callable[[float, float], None] | None = None,
                           chunk_sec: float | None = None) -> list[dict]:
    """Transcribe a source file into ``[{start, end, text}]`` cues on the source
    timeline. Returns ``[]`` on any failure so analysis never breaks because of it.

    ``tracks`` — звуковые дорожки источника (app/source_audio.py); None — первая.
    ``strict`` — сбой распознавания поднимается, а не превращается в «пусто»: пустой
    список тогда честно значит «речи нет».
    ``progress(готово_с, всего_с)`` — после каждого куска (фоновое распознавание
    показывает агенту «готово N из M мин»); ``chunk_sec`` — длина куска (меньше —
    чаще прогресс), по умолчанию ``CHUNK_SEC``.

    Куски с нахлёстом (агент-монтажёр: в расшифровке дыры, которые listen на клипе
    слышал). Раньше кусок резался ровно по границе: фраза на стыке рвалась пополам, а
    Whisper на обрывке без начала часто молчал. Теперь звук куска длиннее на
    ``CHUNK_OVERLAP_SEC``: фраза, начавшаяся до границы, распознаётся целиком в своём куске,
    а следующий кусок начинается там, где она кончилась, — без дублей и без дыр.
    Язык закрепляется по первому уверенно распознанному куску: кусок, начавшийся с
    английского TTS-доната или игры, иначе распознавался «как английский» и русская
    речь в нём выпадала как мусор.
    ``model`` — модель Whisper; указана — распознаёт только она, без TinyASR.
    """

    if not local_path:
        return []
    path = Path(local_path)
    if not path.exists():
        return []
    from app import modules

    if not modules.is_enabled("transcription"):
        # Модуль «Распознавание речи» выключен: без расшифровки (а строгому — понятная ошибка),
        # звук ради неё не извлекаем.
        if strict:
            raise modules.ModuleDisabled("transcription")
        return []

    # Импорты внутри _transcribe_piece: render импортирует AI-хелперы (цикл).
    duration = _duration_sec(path)
    chunk = float(chunk_sec or CHUNK_SEC)
    cues = Cues()
    state: dict = {}
    try:
        # Кусками: whisper держит весь звук в памяти, а 4.7 часа стрима — это
        # гигабайты; целиком они выбивали сервис за лимит памяти контейнера.
        start = 0.0
        if progress is not None:
            progress(0.0, duration)
        while True:
            chunked = duration > chunk
            boundary = start + chunk
            last = not chunked or boundary >= duration - 1e-6
            length = chunk + CHUNK_OVERLAP_SEC if chunked else None
            piece = _transcribe_piece(path, start, length, model, tracks, state=state)
            # Свои реплики — начавшиеся до границы; остальное распознает следующий кусок.
            own = piece if last else [c for c in piece if float(c["start"]) < boundary]
            cues.extend(own)
            cues.model = "+".join(state.get("models") or [])
            if progress is not None:
                progress(duration if last else min(boundary, duration), duration)
            if last:
                break
            tail = max((float(c["end"]) for c in own), default=boundary)
            # Следующий кусок — с конца последней фразы на стыке (не позже, чем звук был у этого).
            start = min(max(boundary, tail), boundary + CHUNK_OVERLAP_SEC)
        return cues
    except Exception:  # noqa: BLE001 - transcript is an optional enhancement
        if strict:
            raise
        log.warning("analysis transcript failed for %s", path.name, exc_info=True)
        return cues


CHUNK_SEC = 20 * 60
# Нахлёст кусков: фраза на границе распознаётся целиком в своём куске.
CHUNK_OVERLAP_SEC = 20.0
# С какой уверенности в языке куска язык закрепляется для остальных.
LANGUAGE_PIN_PROB = 0.8


def _transcribe_piece(path: Path, start: float, length: float | None, model: str | None,
                      tracks: Any = None, state: dict | None = None) -> list[dict]:
    """Кусок звука [start, start+length) → реплики во времени исходника.

    ``state`` — общий на все куски: ``language`` закрепляется по первому уверенному куску, ``models`` — чем
    распознавали, ``tiny_off`` — TinyASR сломался, остальные куски сразу Whisper."""
    from app.render import _run_ffmpeg, build_ffmpeg_extract_audio_args
    from app.subtitles.whisper_local import WhisperSubtitleProvider

    state = state if state is not None else {}
    audio_path = settings.tmp_dir / f"analysis-{uuid4().hex}.wav"
    try:
        _run_ffmpeg(
            build_ffmpeg_extract_audio_args(path, audio_path, start_sec=start if length else None, duration_sec=length,
                                            tracks=tracks),
            timeout=60 * 30,
        )
        try:
            result = None if model else _tiny_piece(audio_path, state)
            used = str((getattr(result, "usage", None) or {}).get("model") or "")
            if result is None:
                used = model or settings.whisper_model_size
                result = WhisperSubtitleProvider().transcribe(
                    audio_path, {"language": state.get("language") or ""}, used)
            if used not in state.setdefault("models", []):
                state["models"].append(used)
        except RuntimeError as exc:
            # Кусок без речи (игра, музыка) — это ответ «речи нет», а не сбой: иначе
            # расшифровка 4-часовой записи обрывалась на первых 20 минутах без слов.
            if "no word-level timestamps" in str(exc):
                return []
            raise
        # Фантомы на тишине дорожки речи («Продолжение следует…»): иначе get_clip ругался
        # «речь есть, а субтитров нет» на кусках, где никто не говорил.
        from app.speech_onsets import wav_pcm
        from app.subtitles.phantoms import drop_phantoms

        result, _phantoms = drop_phantoms(result, wav_pcm(audio_path))
        usage = result.usage if isinstance(getattr(result, "usage", None), dict) else {}
        prob = usage.get("whisperLanguageProbability")
        if not state.get("language") and result.segments and isinstance(prob, (int, float)) and prob >= LANGUAGE_PIN_PROB:
            state["language"] = str(result.language or "")
        out: list[dict] = []
        for seg in result.segments:
            text = str(getattr(seg, "text", "") or "").strip()
            if text:
                out.append({"start": round(start + float(seg.start), 2), "end": round(start + float(seg.end), 2),
                            "text": text})
        return out
    finally:
        audio_path.unlink(missing_ok=True)


def _tiny_piece(audio_path: Path, state: dict) -> Any | None:
    """Кусок через TinyASR или ``None`` — распознавать Whisper: язык не русский или непонятен, TinyASR выключен или
    не справился. Язык — уже закреплённый, иначе по нескольким отрезкам куска (``tiny_asr.probe_language``)."""
    from app import tiny_asr
    from app.memory_guard import MemoryWaitTimeout

    if state.get("tiny_off") or state.get("language") not in (None, "", tiny_asr.LANGUAGE) or not tiny_asr.available():
        return None
    try:
        if not state.get("language"):
            language, prob = tiny_asr.probe_language(audio_path) or ("", 0.0)
            if language != tiny_asr.LANGUAGE or prob < tiny_asr.PROBE_MIN_PROB:
                return None
            if prob >= LANGUAGE_PIN_PROB:
                state["language"] = language
        return tiny_asr.recognize(audio_path)
    except MemoryWaitTimeout:
        raise  # памяти нет и на маленькую модель: Whisper прождал бы столько же зря
    except tiny_asr.TinyAsrEmpty as exc:
        log.warning("tinyasr: %s: %s — кусок распознаёт Whisper", audio_path.name, exc)
    except Exception as exc:  # noqa: BLE001 - TinyASR необязателен: есть Whisper
        state["tiny_off"] = True
        log.warning("tinyasr: %s: %s — дальше распознаёт Whisper", audio_path.name, exc)
    return None


def _duration_sec(path: Path) -> float:
    import subprocess

    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=False,
    )
    try:
        return float((proc.stdout or "0").strip() or 0)
    except ValueError:
        return 0.0


def format_transcript_block(cues: list[dict], start_sec: float | None, end_sec: float | None) -> str:
    """Render the cues overlapping ``[start_sec, end_sec]`` as a compact
    timestamped block for the prompt, or ``""`` when there is nothing to show."""

    if not cues:
        return ""
    lo = float(start_sec) if start_sec is not None else 0.0
    hi = float(end_sec) if end_sec is not None else float("inf")
    lines: list[str] = []
    for cue in cues:
        if cue["end"] < lo or cue["start"] > hi:
            continue
        lines.append(f"[{cue['start']:.1f}-{cue['end']:.1f}] {cue['text']}")
        if len(lines) >= 1500:  # safety cap for very long sources
            break
    if not lines:
        return ""
    return (
        "Verbatim speech transcript (speech recognition), timestamps in seconds on the source timeline:\n"
        + "\n".join(lines)
    )
