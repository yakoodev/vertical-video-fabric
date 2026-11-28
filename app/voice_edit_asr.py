"""Распознавание голосовой команды: локальный Whisper (по умолчанию), Gemini или браузер (текст приходит готовым).

Запись из монтажки — webm/opus из MediaRecorder. Whisper и Gemini получают её в wav 16 кГц моно (ffmpeg): так
одинаково для любого браузера. Тесты подменяют ``TRANSCRIBE`` (``(path, provider) -> текст``).
"""

from __future__ import annotations

import base64
import logging
import subprocess
import tempfile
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


def _whisper(path: Path) -> str:
    from app.subtitles.registry import QUALITY_WHISPER_MODEL
    from app.subtitles.whisper_local import WhisperSubtitleProvider

    result = WhisperSubtitleProvider().transcribe(path, {"language": "ru"}, QUALITY_WHISPER_MODEL)
    words = [str(w.word or "").strip() for w in result.words]
    return " ".join(w for w in words if w)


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
        src = Path(tmp) / f"cmd{suffix if suffix.startswith('.') else '.' + suffix}"
        src.write_bytes(audio)
        wav = Path(tmp) / "cmd.wav"
        if TRANSCRIBE is not None:
            return str(TRANSCRIBE(src, provider) or "").strip()
        _to_wav(src, wav)
        if provider == "gemini":
            return _gemini(wav, gemini_model)
        return _whisper(wav)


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
