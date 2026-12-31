"""TinyASR — маленький распознаватель русской речи рядом с Whisper (не вместо него).

Библиотека github.com/dkaraush/tinyasr (Apache-2.0), модель en-ru-uk 38 МБ, обёртка — tools/tinyasr_cli. Работает
отдельным процессом (~150 МБ памяти, модель грузится 0.15 с) и в разы быстрее Whisper на процессоре. Где зовётся:

* расшифровка исходника (app/ai/transcript.py), если речь русская — ``probe_language``;
* голосовая команда монтажки (app/voice_edit_asr.py).

Субтитры, цензура, песни, проверки — только Whisper: TinyASR не отдаёт уверенность слов и слышит речь из видео на
фоне. Любой сбой (нет файлов, код выхода, таймаут, пусто при слышимой речи) — ``TinyAsrError``: зовущий пишет
предупреждение и распознаёт Whisper, как раньше. ``TINYASR=0`` выключает совсем."""

from __future__ import annotations

import json
import logging
import math
import os
import subprocess
import wave
from pathlib import Path
from typing import Any, Iterable

from app.settings import settings
from app.subtitles.contracts import SubtitleResult, SubtitleSegment, SubtitleWord

log = logging.getLogger(__name__)

MODEL = "tinyasr"  # чем распознано: usage["model"], sources.transcript_model
LANGUAGE = "ru"
BINARY_NAMES = ("tinyasr-cli", "tinyasr-cli.exe")
ASR_FILE = "en-ru-uk.tzf"
VAD_FILE = "silero_vad.onnx"
NEED_MB = 400.0  # сторож памяти: процесс ~150 МБ, с запасом

# Реплики из слов: конец фразы, пауза или предельная длина (у Whisper реплика — медиана 2 с, 500–900 в час).
CUE_GAP_SEC = 0.8
CUE_MAX_SEC = 10.0
# «Пусто» верим, если детектор голоса слышит меньше этого.
EMPTY_SPEECH_SEC = 1.0

# Язык записи: столько отрезков по 30 с (окно Whisper) из стольких просмотренных, где больше всего речи.
PROBE_SEC = 30.0
PROBE_LOOK = 6
PROBE_USE = 3
PROBE_MIN_SPEECH_SEC = 1.0
PROBE_MIN_PROB = 0.5

_warned: set[str] = set()


class TinyAsrError(RuntimeError):
    """TinyASR не справился — распознавать Whisper."""


class TinyAsrEmpty(TinyAsrError):
    """Слов нет, а речь в звуке слышна: сбой этой записи, а не самого распознавателя."""


# --------------------------------------------------------------------------- #
# Файлы и выключатель
# --------------------------------------------------------------------------- #


def _files() -> tuple[Path, Path, Path] | None:
    root = Path(settings.tinyasr_dir)
    binary = next((root / n for n in BINARY_NAMES if (root / n).is_file()), None)
    asr, vad = root / ASR_FILE, root / VAD_FILE
    if binary is None or not asr.is_file() or not vad.is_file() or not os.access(binary, os.X_OK):
        return None
    return binary, asr, vad


def available() -> bool:
    """Включён (``TINYASR``), файлы на месте, модуль «Распознавание речи» не выключен."""
    if not settings.tinyasr:
        return False
    from app import modules

    if not modules.is_enabled("transcription"):
        return False
    if _files() is None:
        root = str(settings.tinyasr_dir)
        if root not in _warned:  # один раз на процесс: дальше просто Whisper
            _warned.add(root)
            log.warning("tinyasr: в %s нет программы или модели — распознаёт Whisper", root)
        return False
    return True


# --------------------------------------------------------------------------- #
# Распознавание
# --------------------------------------------------------------------------- #


def recognize(audio_path: Path, *, hints: Iterable[str] = (), queue: bool = True) -> SubtitleResult:
    """wav 16 кГц моно → тот же ``SubtitleResult``, что у Whisper. Не вышло — ``TinyAsrError``; речи нет — пустой.

    ``hints`` — имена и термины, к которым склонять распознавание. ``queue`` — встать в очередь тяжёлых задач (длинная
    запись занимает несколько ядер); голосовой команде на доли секунды ждать чужой рендер незачем."""
    if not queue:
        return _recognize(audio_path, hints)
    from app.heavy_queue import heavy_slot

    # Ожидание памяти (MemoryWaitTimeout) — не сбой TinyASR: Whisper нужно ещё больше, ошибка идёт наверх.
    with heavy_slot(MODEL, Path(str(audio_path)).name, NEED_MB):
        return _recognize(audio_path, hints)


def _recognize(audio_path: Path, hints: Iterable[str]) -> SubtitleResult:
    words, info = parse_output(_run(audio_path, hints))
    if not words:
        heard = _speech_sec(audio_path)
        if heard is None or heard >= EMPTY_SPEECH_SEC:
            raise TinyAsrEmpty("слов нет, а речь " + ("проверить нечем" if heard is None else f"слышна: {heard:.1f} с"))
    segments = to_segments(words)
    usage = {"provider": MODEL, "model": MODEL, **info}
    return SubtitleResult(text=" ".join(s.text for s in segments), language=LANGUAGE,
                          duration=words[-1].end if words else 0.0, segments=segments, words=words,
                          response={"provider": MODEL, "model": MODEL}, usage=usage)


def timeout_for(duration_sec: float) -> float:
    """Обычная скорость — 25–100× записи; дольше половины её длины — завис."""
    return max(30.0, 0.5 * duration_sec)


def _run(audio_path: Path, hints: Iterable[str]) -> str:
    files = _files()
    if files is None:
        raise TinyAsrError(f"нет программы или модели в {settings.tinyasr_dir}")
    binary, asr, vad = files
    args = [str(binary), "--model", str(asr), "--vad", str(vad), "--lang", LANGUAGE,
            "--threads", str(max(1, int(settings.tinyasr_threads)))]
    for hint in hints:
        text = " ".join(str(hint or "").split())
        if text:
            args += ["--hint", text]
    # Окружение сервиса (ключи, пароли) чужому коду не отдаём; Windows без SYSTEMROOT процесс не поднимет.
    env = {k: os.environ[k] for k in ("SYSTEMROOT",) if k in os.environ}
    try:
        proc = subprocess.run([*args, str(audio_path)], stdin=subprocess.DEVNULL, capture_output=True, env=env,
                              timeout=timeout_for(_wav_sec(audio_path)), check=False)
    except subprocess.TimeoutExpired as exc:
        raise TinyAsrError(f"не уложился в {exc.timeout:.0f} с") from exc
    except OSError as exc:
        raise TinyAsrError(f"не запустился: {exc}") from exc
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace").strip()[-200:]
        raise TinyAsrError(f"код {proc.returncode}: {tail}")
    return proc.stdout.decode("utf-8", "replace")


def parse_output(text: str) -> tuple[list[SubtitleWord], dict[str, Any]]:
    """JSON обёртки → слова (время — как у Whisper: до тысячных, слово не короче 0.05 с) и скорость разбора."""
    try:
        data = json.loads(text)
        words: list[SubtitleWord] = []
        for item in data["words"]:
            token = str(item["word"]).strip()
            start, end = float(item["start"]), float(item["end"])
            if not (math.isfinite(start) and math.isfinite(end)):
                raise ValueError("время слова — не число")
            if token:
                start = round(max(0.0, start), 3)
                words.append(SubtitleWord(word=token, start=start, end=round(max(end, start + 0.05), 3)))
        return words, {"decodeSec": round(float(data.get("decode_sec") or 0.0), 3)}
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise TinyAsrError(f"непонятный ответ: {str(exc)[:120]}") from exc


def to_segments(words: list[SubtitleWord]) -> list[SubtitleSegment]:
    """Слова подряд → реплики, как сегменты Whisper."""
    out: list[SubtitleSegment] = []
    cur: list[SubtitleWord] = []

    def flush() -> None:
        if cur:
            out.append(SubtitleSegment(cur[0].start, cur[-1].end, " ".join(w.word for w in cur)))
            cur.clear()

    for word in words:
        if cur and (cur[-1].word.rstrip("»\"')").endswith((".", "!", "?", "…")) or word.start - cur[-1].end >= CUE_GAP_SEC
                    or word.end - cur[0].start > CUE_MAX_SEC):
            flush()
        cur.append(word)
    flush()
    return out


# --------------------------------------------------------------------------- #
# Звук: длина, речь, язык
# --------------------------------------------------------------------------- #


def _wav_sec(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as wav:
            return wav.getnframes() / float(wav.getframerate() or 1)
    except (OSError, EOFError, wave.Error):
        return 0.0


def _speech_sec(audio_path: Path) -> float | None:
    """Сколько речи слышит детектор голоса. Звук или детектор не прочитались — ``None``."""
    from app.subtitles.speech_evidence import load_audio, speech_spans

    audio = load_audio(audio_path)
    spans = None if audio is None else speech_spans(audio)
    return None if spans is None else sum(b - a for a, b in spans)


def probe_language(audio_path: Path) -> tuple[str, float] | None:
    """Язык записи — дёшево: Whisper (модель расшифровки) определяет язык нескольких отрезков, где есть речь.

    Отрезки — по всей записи, а не её начало: стрим открывается заставкой, песней или английским донатом. Язык —
    с наибольшей средней вероятностью; ``None`` — речи не нашлось."""
    from app.subtitles.speech_evidence import RATE, load_audio, speech_spans
    from app.subtitles.whisper_local import WhisperSubtitleProvider

    audio = load_audio(audio_path)
    if audio is None or not len(audio):
        return None
    size = int(PROBE_SEC * RATE)
    last = max(0, len(audio) - size)
    count = min(PROBE_LOOK, last // size + 1 + (1 if last % size else 0))
    starts = [int(last * i / (count - 1)) for i in range(count)] if count > 1 else [0]
    looked = []
    for start in starts:
        clip = audio[start: start + size]
        spoken = sum(b - a for a, b in speech_spans(clip) or [])
        if spoken >= PROBE_MIN_SPEECH_SEC:
            looked.append((spoken, clip))
    if not looked:
        return None
    looked.sort(key=lambda item: -item[0])
    found = WhisperSubtitleProvider().detect_language([clip for _s, clip in looked[:PROBE_USE]])
    mean: dict[str, float] = {}
    for probs in found:
        for lang, prob in probs.items():
            mean[lang] = mean.get(lang, 0.0) + float(prob) / len(found)
    if not mean:
        return None
    lang = max(mean, key=lambda k: mean[k])
    return lang, round(mean[lang], 3)
