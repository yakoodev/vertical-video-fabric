"""TinyASR рядом с Whisper: разбор ответа, выбор по языку, выключатель и откат на Whisper при любом сбое.

Программа подменена (``subprocess.run``): тесты не требуют ни её, ни моделей."""

from __future__ import annotations

import json
import logging
import subprocess
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from app import tiny_asr, voice_edit_asr
from app.ai import transcript
from app.memory_guard import MemoryWaitTimeout
from app.settings import settings
from app.subtitles import speech_evidence, whisper_local
from app.subtitles.contracts import SubtitleWord

WORDS = [{"word": "Привет,", "start": 0.5, "end": 0.9}, {"word": "мир.", "start": 0.9, "end": 1.3}]


def _answer(words=WORDS, code=0, stderr=b""):
    body = json.dumps({"lang": "ru", "duration": 2.0, "load_sec": 0.1, "decode_sec": 0.2, "words": words}, ensure_ascii=False)
    return SimpleNamespace(returncode=code, stdout=body.encode("utf-8") if code == 0 else b"", stderr=stderr)


@pytest.fixture
def tiny(tmp_path, monkeypatch):
    """TinyASR «установлен»: файлы есть, запуск — подмена ``tiny.reply`` (ответ или исключение)."""
    root = tmp_path / "opt"
    root.mkdir()
    for name in ("tinyasr-cli", tiny_asr.ASR_FILE, tiny_asr.VAD_FILE):
        (root / name).write_bytes(b"x")
        (root / name).chmod(0o755)
    monkeypatch.setattr(settings, "tinyasr", True)
    monkeypatch.setattr(settings, "tinyasr_dir", root)
    monkeypatch.setattr(tiny_asr, "_warned", set())
    monkeypatch.setattr(tiny_asr, "_speech_sec", lambda path: 5.0)
    fake = SimpleNamespace(root=root, reply=_answer(), calls=[])

    def run(args, **kwargs):
        fake.calls.append((args, kwargs))
        if isinstance(fake.reply, Exception):
            raise fake.reply
        return fake.reply

    monkeypatch.setattr(tiny_asr.subprocess, "run", run)
    return fake


@pytest.fixture
def whisper(monkeypatch):
    """Whisper-подмена: что распознавал и на каком языке; ``langs`` — ответы определения языка по отрезкам."""
    seen = SimpleNamespace(calls=[], probed=[], langs=[{"ru": 0.97, "uk": 0.02}])

    class Fake:
        def transcribe(self, audio_path, profile, model):
            seen.calls.append((profile.get("language"), model))
            return SimpleNamespace(language="en", usage={"whisperLanguageProbability": 0.95},
                                   segments=[SimpleNamespace(start=1.0, end=2.0, text="whisper")],
                                   words=[SimpleNamespace(word="whisper", start=1.0, end=2.0)])

        def detect_language(self, clips, model=""):
            seen.probed.append(len(clips))
            return [seen.langs[i % len(seen.langs)] for i in range(len(clips))]

    monkeypatch.setattr(whisper_local, "WhisperSubtitleProvider", Fake)
    return seen


@pytest.fixture
def source(tmp_path, monkeypatch):
    """Исходник на 100 с звука, который детектор голоса слышит целиком."""
    monkeypatch.setattr("app.render._run_ffmpeg", lambda args, timeout=0: None)
    monkeypatch.setattr(transcript, "_duration_sec", lambda path: 100.0)
    monkeypatch.setattr(speech_evidence, "load_audio", lambda path: np.zeros(100 * 16000, dtype=np.float32))
    monkeypatch.setattr(speech_evidence, "speech_spans", lambda audio, rate=16000: [(0.0, len(audio) / rate)])
    path = tmp_path / "stream.mp4"
    path.write_bytes(b"x")
    return path


# --------------------------------------------------------------------------- #
# Разбор ответа
# --------------------------------------------------------------------------- #


def test_result_has_the_same_shape_as_whisper(tiny, tmp_path):
    result = tiny_asr.recognize(tmp_path / "a.wav")
    assert [w.to_dict() for w in result.words] == WORDS
    assert [s.to_dict() for s in result.segments] == [{"start": 0.5, "end": 1.3, "text": "Привет, мир."}]
    assert (result.text, result.language, result.duration) == ("Привет, мир.", "ru", 1.3)
    assert result.usage["model"] == "tinyasr"


def test_words_are_cleaned_like_whisper_ones():
    words, _info = tiny_asr.parse_output(json.dumps({"words": [
        {"word": " да ", "start": -0.1, "end": 0.0}, {"word": " ", "start": 1, "end": 2}]}))
    assert words == [SubtitleWord("да", 0.0, 0.05)]  # не раньше нуля, не короче 0.05 с, пустых нет


@pytest.mark.parametrize("text", ["", "{", "[]", '{"words": 1}', '{"words": [{"word": "а"}]}',
                                  '{"words": [{"word": "а", "start": NaN, "end": 1}]}'])
def test_broken_answer_is_an_error(text):
    with pytest.raises(tiny_asr.TinyAsrError):
        tiny_asr.parse_output(text)


def test_segments_end_at_sentence_pause_or_length():
    def w(text, start, end):
        return SubtitleWord(text, start, end)

    cues = tiny_asr.to_segments([w("Да.", 0, 0.3), w("Он", 0.4, 0.6), w("сказал", 0.6, 1.0), w("потом", 2.0, 2.4)])
    assert [c.text for c in cues] == ["Да.", "Он сказал", "потом"]
    long = tiny_asr.to_segments([w("слово", i, i + 0.9) for i in range(25)])
    assert len(long) == 3 and all(c.end - c.start <= tiny_asr.CUE_MAX_SEC for c in long)
    assert tiny_asr.to_segments([]) == []


# --------------------------------------------------------------------------- #
# Запуск
# --------------------------------------------------------------------------- #


def test_command_line_hints_and_clean_environment(tiny, tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "secret")
    monkeypatch.setattr(settings, "tinyasr_threads", 2)
    audio = tmp_path / "a.wav"
    with wave.open(str(audio), "wb") as wav:
        wav.setnchannels(1), wav.setsampwidth(2), wav.setframerate(16000), wav.writeframes(b"\0\0" * 16000 * 100)
    tiny_asr.recognize(audio, hints=["Витубика", " ", "OBS  Studio"])
    args, kwargs = tiny.calls[0]
    assert args[0] == str(tiny.root / "tinyasr-cli") and args[-1] == str(audio)
    assert args[args.index("--lang") + 1] == "ru" and args[args.index("--threads") + 1] == "2"
    assert [args[i + 1] for i, a in enumerate(args) if a == "--hint"] == ["Витубика", "OBS Studio"]
    assert "GEMINI_API_KEY" not in kwargs["env"]
    assert kwargs["timeout"] == 50.0  # половина длины записи


@pytest.mark.parametrize("reply", [_answer(code=1, stderr=b"model file: cannot open"), OSError("exec format error"),
                                   subprocess.TimeoutExpired("tinyasr-cli", 30), _answer(words="?")])
def test_every_failure_is_one_error(tiny, tmp_path, reply):
    tiny.reply = reply
    with pytest.raises(tiny_asr.TinyAsrError) as failed:
        tiny_asr.recognize(tmp_path / "a.wav")
    assert not isinstance(failed.value, tiny_asr.TinyAsrEmpty)


@pytest.mark.parametrize("heard, empty_ok", [(0.0, True), (0.9, True), (4.0, False), (None, False)])
def test_empty_answer_is_trusted_only_without_speech(tiny, tmp_path, monkeypatch, heard, empty_ok):
    tiny.reply = _answer(words=[])
    monkeypatch.setattr(tiny_asr, "_speech_sec", lambda path: heard)
    if empty_ok:
        result = tiny_asr.recognize(tmp_path / "a.wav")
        assert (result.text, result.words, result.segments) == ("", [], [])
    else:
        with pytest.raises(tiny_asr.TinyAsrEmpty):
            tiny_asr.recognize(tmp_path / "a.wav")


def test_available_needs_the_switch_files_and_module(tiny, monkeypatch):
    assert tiny_asr.available()
    monkeypatch.setattr(settings, "tinyasr", False)
    assert not tiny_asr.available()
    monkeypatch.setattr(settings, "tinyasr", True)
    monkeypatch.setattr("app.modules.is_enabled", lambda name, *a, **k: name != "transcription")
    assert not tiny_asr.available()


def test_missing_model_warns_once(tiny, caplog):
    (tiny.root / tiny_asr.ASR_FILE).unlink()
    with caplog.at_level(logging.WARNING):
        assert not tiny_asr.available() and not tiny_asr.available()
    assert len([r for r in caplog.records if "tinyasr" in r.getMessage()]) == 1


# --------------------------------------------------------------------------- #
# Расшифровка исходника: язык и откат
# --------------------------------------------------------------------------- #


def test_russian_source_goes_to_tinyasr(tiny, whisper, source):
    cues = transcript.transcribe_source_cues(str(source))
    assert cues == [{"start": 0.5, "end": 1.3, "text": "Привет, мир."}]
    assert transcript.transcript_model(cues) == "tinyasr"
    assert whisper.calls == [] and whisper.probed == [tiny_asr.PROBE_USE]


@pytest.mark.parametrize("langs", [[{"en": 0.98, "ru": 0.01}], [{"uk": 0.6, "ru": 0.4}], [{"ru": 0.4, "en": 0.3}],
                                   [{"en": 0.9}, {"en": 0.9}, {"ru": 0.95}]])
def test_other_or_unclear_language_stays_on_whisper(tiny, whisper, source, langs):
    whisper.langs = langs
    cues = transcript.transcribe_source_cues(str(source))
    assert [c["text"] for c in cues] == ["whisper"] and tiny.calls == []
    assert whisper.calls == [("", settings.whisper_model_size)]  # как раньше: язык Whisper решает сам
    assert transcript.transcript_model(cues) == settings.whisper_model_size


def test_english_intro_does_not_hide_russian_speech(tiny, whisper, source):
    whisper.langs = [{"en": 0.99}, {"ru": 0.99}, {"ru": 0.98}]
    assert [c["text"] for c in transcript.transcribe_source_cues(str(source))] == ["Привет, мир."]


def test_no_speech_to_probe_stays_on_whisper(tiny, whisper, source, monkeypatch):
    monkeypatch.setattr(speech_evidence, "speech_spans", lambda audio, rate=16000: [])
    transcript.transcribe_source_cues(str(source))
    assert tiny.calls == [] and whisper.probed == [] and len(whisper.calls) == 1


def test_language_is_probed_once_per_source(tiny, whisper, source, monkeypatch):
    monkeypatch.setattr(transcript, "_duration_sec", lambda path: 1000.0)
    transcript.transcribe_source_cues(str(source), chunk_sec=300)
    assert len(tiny.calls) == 4 and len(whisper.probed) == 1


def test_failure_falls_back_to_whisper_for_the_rest(tiny, whisper, source, monkeypatch, caplog):
    monkeypatch.setattr(transcript, "_duration_sec", lambda path: 1000.0)
    tiny.reply = _answer(code=101, stderr=b"boom")
    with caplog.at_level(logging.WARNING):
        cues = transcript.transcribe_source_cues(str(source), chunk_sec=300)
    assert len(tiny.calls) == 1 and len(whisper.calls) == 4  # сломан — в каждом куске не пробуем
    assert whisper.calls[0] == ("ru", settings.whisper_model_size)  # язык уже известен
    assert transcript.transcript_model(cues) == settings.whisper_model_size
    assert any("boom" in r.getMessage() for r in caplog.records)


def test_empty_chunk_with_speech_only_retries_that_chunk(tiny, whisper, source, monkeypatch):
    monkeypatch.setattr(transcript, "_duration_sec", lambda path: 500.0)
    replies = iter([_answer(words=[]), _answer()])
    monkeypatch.setattr(tiny_asr.subprocess, "run", lambda args, **k: next(replies))
    cues = transcript.transcribe_source_cues(str(source), chunk_sec=300)
    assert [c["text"] for c in cues] == ["whisper", "Привет, мир."]
    assert transcript.transcript_model(cues) == f"{settings.whisper_model_size}+tinyasr"


def test_failed_probe_falls_back(tiny, whisper, source, monkeypatch):
    def broken(self, clips, model=""):
        raise RuntimeError("нет модели")

    monkeypatch.setattr(whisper_local.WhisperSubtitleProvider, "detect_language", broken)
    assert [c["text"] for c in transcript.transcribe_source_cues(str(source))] == ["whisper"]


def test_no_memory_is_reported_not_retried_on_whisper(tiny, whisper, source, monkeypatch):
    def full(path, **kwargs):
        raise MemoryWaitTimeout("нет памяти")

    monkeypatch.setattr(tiny_asr, "recognize", full)
    with pytest.raises(MemoryWaitTimeout):
        transcript.transcribe_source_cues(str(source), strict=True)
    assert whisper.calls == []


def test_switch_off_and_explicit_whisper_model(tiny, whisper, source, monkeypatch):
    transcript.transcribe_source_cues(str(source), model="large-v3")
    monkeypatch.setattr(settings, "tinyasr", False)
    transcript.transcribe_source_cues(str(source))
    assert tiny.calls == [] and whisper.probed == []
    assert whisper.calls == [("", "large-v3"), ("", settings.whisper_model_size)]


# --------------------------------------------------------------------------- #
# Голосовая команда
# --------------------------------------------------------------------------- #


def test_voice_command_uses_tinyasr_without_the_heavy_queue(tiny, whisper, tmp_path, monkeypatch):
    monkeypatch.setattr("app.heavy_queue.heavy_slot", lambda *a, **k: pytest.fail("команда не ждёт рендер"))
    monkeypatch.setattr(voice_edit_asr, "_to_wav", lambda src, dst: None)
    assert voice_edit_asr.transcribe(b"audio", "whisper") == "Привет, мир."
    assert whisper.calls == [] and "--hint" not in tiny.calls[0][0]


def test_voice_command_falls_back_and_respects_the_switch(tiny, whisper, tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(voice_edit_asr, "_to_wav", lambda src, dst: None)
    monkeypatch.setattr(voice_edit_asr, "keep_warm", lambda: None)
    tiny.reply = OSError("нет файла")
    with caplog.at_level(logging.WARNING):
        assert voice_edit_asr.transcribe(b"audio", "whisper") == "whisper"
    assert any("tinyasr" in r.getMessage() for r in caplog.records)
    monkeypatch.setattr(settings, "tinyasr", False)
    assert voice_edit_asr.transcribe(b"audio", "whisper") == "whisper"
    assert len(tiny.calls) == 1 and len(whisper.calls) == 2


def test_voice_warm_up_does_not_load_whisper(tiny, monkeypatch):
    monkeypatch.setattr(voice_edit_asr, "whisper_loaded", lambda: pytest.fail("Whisper не нужен"))
    assert voice_edit_asr.warm_whisper() == "ready"
