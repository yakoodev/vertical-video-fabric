"""Распознавание голосовой команды: на этом компьютере (по умолчанию), Gemini или браузер (текст приходит готовым).

На этом компьютере — TinyASR (app/tiny_asr.py: доли секунды, модель не держим в памяти), а не вышло или выключен —
Whisper. Запись из монтажки — webm/opus из MediaRecorder. Распознаватели и Gemini получают её в wav 16 кГц моно (ffmpeg): так
одинаково для любого браузера. Тесты подменяют ``TRANSCRIBE`` (``(path, provider) -> текст``).
"""

from __future__ import annotations

import base64
import logging
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable

from app.settings import settings

_log = logging.getLogger(__name__)

TRANSCRIBE: Callable[[Path, str], str] | None = None
MAX_AUDIO_BYTES = 12 * 1024 * 1024  # ~10 минут opus: команда столько не длится
GEMINI_PROMPT = ("Это голосовая команда монтажёру видео, по-русски. Запиши дословно, что сказано, одной строкой, "
                 "без кавычек и пояснений. Тишина или шум — пустой ответ.")


class AsrError(RuntimeError):
    pass


def _to_wav(src: Path, dst: Path) -> None:
    proc = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-ac", "1", "-ar",
                           "16000", str(dst)], capture_output=True, text=True, timeout=120, check=False)
    if proc.returncode != 0 or not dst.exists():
        raise AsrError(f"запись не читается: {(proc.stderr or '').strip()[-200:]}")


def _local(path: Path) -> str:
    """TinyASR, а если его нет или он не справился — Whisper, как раньше."""
    from app import tiny_asr

    if tiny_asr.available():
        try:
            # Мимо очереди тяжёлых задач: команда на доли секунды не ждёт чужой рендер. Подсказок (hints) нет, как и
            # у Whisper здесь: командам их не передавали.
            return " ".join(w.word for w in tiny_asr.recognize(path, queue=False).words)
        except Exception as exc:  # noqa: BLE001 - есть Whisper
            _log.warning("voice edit: tinyasr: %s — распознаёт Whisper", exc)
    return _whisper(path)


def _whisper(path: Path) -> str:
    from app.subtitles.registry import QUALITY_WHISPER_MODEL
    from app.subtitles.whisper_local import WhisperSubtitleProvider

    result = WhisperSubtitleProvider().transcribe(path, {"language": "ru"}, QUALITY_WHISPER_MODEL)
    keep_warm()  # следующая команда скорее всего скоро: держим модель дольше обычного простоя
    words = [str(w.word or "").strip() for w in result.words]
    return " ".join(w for w in words if w)


# --------------------------------------------------------------------------- #
# Прогрев Whisper: монтажка открыта с голосом — модель грузится заранее, в фоне
# --------------------------------------------------------------------------- #

_WARM_LOCK = threading.Lock()
_WARMING = False


def whisper_loaded() -> bool:
    from app.subtitles.registry import QUALITY_WHISPER_MODEL
    from app.subtitles.whisper_local import WhisperSubtitleProvider as W

    with W._lock:
        return any(key[0] == QUALITY_WHISPER_MODEL for key in W._models)


def keep_warm() -> None:
    """Выгрузить модель после ``voice_whisper_idle_sec`` простоя (а не обычных 2 минут): между голосовыми командами
    бывают паузы. Тяжёлая задача другого рода (рендер, автофокус) выгрузит её раньше — так устроена очередь."""
    from app.subtitles.whisper_local import WhisperSubtitleProvider as W

    idle = max(float(settings.whisper_idle_unload_sec), float(settings.voice_whisper_idle_sec))
    with W._lock:
        if W._unload_timer is not None:
            W._unload_timer.cancel()
            W._unload_timer = None
        if not W._models:
            return
        timer = threading.Timer(idle, W.unload)
        timer.daemon = True
        W._unload_timer = timer
        timer.start()


def warm_whisper(background: bool = True) -> str:
    """Загрузить модель Whisper для голосовых команд, если её ещё нет. → ``ready`` / ``loading`` / ``off``."""
    global _WARMING
    from app import modules

    if not modules.enabled_map(None).get("transcription", True):
        return "off"
    from app import tiny_asr

    if tiny_asr.available():
        return "ready"  # команды слушает TinyASR: полтора гигабайта Whisper заранее не занимаем
    if whisper_loaded():
        keep_warm()
        return "ready"
    with _WARM_LOCK:
        if _WARMING:
            return "loading"
        _WARMING = True

    def work() -> None:
        global _WARMING
        from app.heavy_queue import heavy_slot
        from app.subtitles.registry import QUALITY_WHISPER_MODEL
        from app.subtitles.whisper_local import WhisperSubtitleProvider

        try:
            with heavy_slot("whisper", "голосовой монтаж: прогрев"):
                WhisperSubtitleProvider()._get_model(QUALITY_WHISPER_MODEL)
            keep_warm()
        except Exception as exc:  # noqa: BLE001 - прогрев — удобство; команда загрузит модель сама
            _log.info("voice edit: whisper warm-up failed: %s", exc)
        finally:
            with _WARM_LOCK:
                _WARMING = False

    if background:
        threading.Thread(target=work, name="voice-whisper-warm", daemon=True).start()
        return "loading"
    work()
    return "ready" if whisper_loaded() else "off"


def _gemini(path: Path, model: str = "") -> str:
    from app.ai.gemini import GeminiClient, _extract_response_text

    if not settings.gemini_api_key:
        raise AsrError("для распознавания Gemini нужен GEMINI_API_KEY")
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    payload = {"contents": [{"role": "user", "parts": [
        {"inlineData": {"mimeType": "audio/wav", "data": data}}, {"text": GEMINI_PROMPT}]}],
        "generationConfig": {"maxOutputTokens": 400}}
    from app import gemini_usage

    with gemini_usage.scope(default_purpose="voice_edit_asr"):
        response = GeminiClient(timeout=120).generate_content(model or settings.gemini_transcribe_model, payload)
    return _extract_response_text(response).strip().strip("«»\"'")


def transcribe(audio: bytes, provider: str, *, suffix: str = ".webm", gemini_model: str = "") -> str:
    """Текст команды. Пустая запись или пустой результат — пустая строка (команды нет)."""
    if not audio:
        return ""
    if len(audio) > MAX_AUDIO_BYTES:
        raise AsrError("запись слишком длинная для команды")
    with tempfile.TemporaryDirectory(prefix="vvf-voice-") as tmp:
        src = Path(tmp) / f"input{suffix if suffix.startswith('.') else '.' + suffix}"
        src.write_bytes(audio)
        wav = Path(tmp) / "cmd.wav"
        if TRANSCRIBE is not None:
            return str(TRANSCRIBE(src, provider) or "").strip()
        _to_wav(src, wav)
        if provider == "gemini":
            return _gemini(wav, gemini_model)
        return _local(wav)


def suffix_for(content_type: Any, filename: Any = "") -> str:
    name = str(filename or "").lower()
    for ext in (".webm", ".ogg", ".wav", ".mp4", ".m4a", ".mp3"):
        if name.endswith(ext):
            return ext
    kind = str(content_type or "").lower()
    if "ogg" in kind:
        return ".ogg"
    if "wav" in kind:
        return ".wav"
    if "mp4" in kind or "m4a" in kind or "aac" in kind:
        return ".mp4"
    return ".webm"
