"""«Склейка голоса»: куски из нескольких дублей → один файл (без сети: тоны вместо речи, Whisper подменён)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest

from app import voice_asr
from app import voice_splice as S
from app.agent_tools import ToolContext, run_tool
from test_api_pipeline import _require_ffmpeg
from test_voiceover import LINES, canvas  # noqa: F401 - фикстура холста с подменённым TTS и Whisper


def _tone(path: Path, seconds: float, freq: int = 330, volume: float = 0.5, lead: float = 0.0,
          tail: float = 0.0) -> Path:
    """Тон с тишиной до и после (как дубль TTS с полями)."""
    graph = f"sine=frequency={freq}:duration={seconds:.2f}:sample_rate=48000,volume={volume}"
    if lead or tail:
        graph += f",adelay={int(lead * 1000)},apad=pad_dur={tail:.2f}"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", graph, "-ac", "1", str(path)],
                   check=True, capture_output=True)
    return path


WORDS = [{"word": "Скачай", "start": 0.10, "end": 0.50}, {"word": "Live2D", "start": 0.60, "end": 1.10},
         {"word": "модель", "start": 1.30, "end": 1.70}, {"word": "сейчас.", "start": 1.80, "end": 2.20}]


# --------------------------------------------------------------------------- слова


def test_find_words_tolerates_whisper_spelling():
    assert S.find_words(WORDS, "live2d модель")[:2] == (1, 2)
    assert S.find_words(WORDS, "модель сейчас")[:2] == (2, 3)
    with pytest.raises(S.SpliceError, match="не нашлось"):
        S.find_words(WORDS, "купи слона")


def test_word_window_pads_but_not_into_neighbour():
    start, end = S.word_window(WORDS, 1, 2, duration=2.4)
    assert start == pytest.approx(0.55)  # середина паузы 0.50–0.60, а не 0.60 − 0.08
    assert end == pytest.approx(1.75)    # середина паузы 1.70–1.80
    assert S.word_window(WORDS, 0, 3, duration=2.25) == (0.02, 2.25)


# --------------------------------------------------------------------------- звук


def test_join_gap_and_crossfade_lengths_and_clean_edges():
    a = np.full(S.RATE, 0.5, dtype=np.float32)
    b = np.full(S.RATE, 0.5, dtype=np.float32)
    out, spans = S.join([a, b], [0.2])
    assert len(out) == 2 * S.RATE + int(0.2 * S.RATE)
    assert spans[1][0] == pytest.approx(1.2, abs=1e-3)
    assert abs(out[0]) < 1e-3 and abs(out[-1]) < 1e-3  # края затухают — без щелчка
    assert abs(out[S.RATE - 1]) < 1e-3  # конец первого куска перед тишиной тоже
    out2, spans2 = S.join([a, b], [0.0], crossfade_ms=40)
    assert len(out2) == 2 * S.RATE - int(0.04 * S.RATE)
    mid = out2[S.RATE - int(0.02 * S.RATE)]
    assert 0.6 < mid < 0.75  # равная мощность: на середине кроссфейда не провал (0.5·(cos+sin) ≈ 0.707)


def test_trim_cuts_silence_but_keeps_margin():
    x = np.concatenate([np.zeros(S.RATE, dtype=np.float32), np.full(S.RATE // 2, 0.3, dtype=np.float32),
                        np.zeros(S.RATE, dtype=np.float32)])
    y, lead, tail = S.trim(x)
    assert lead == pytest.approx(1.0 - S.TRIM_KEEP_SEC, abs=0.011)
    assert tail == pytest.approx(1.0 - S.TRIM_KEEP_SEC, abs=0.011)
    assert len(y) / S.RATE == pytest.approx(0.5 + 2 * S.TRIM_KEEP_SEC, abs=0.02)


def test_build_matches_loudness_and_trims(tmp_path):
    _require_ffmpeg()
    loud = _tone(tmp_path / "loud.wav", 1.5, 330, 4.0, lead=0.4, tail=0.6)  # амплитуда 0.5
    quiet = _tone(tmp_path / "quiet.wav", 1.5, 440, 0.4, lead=0.2)  # в 10 раз тише
    cuts = [S.Cut(loud, 0.0, 2.5, "loud"), S.Cut(quiet, 0.0, 1.7, "quiet")]
    report = S.build(cuts, tmp_path / "out.mp3", tmp_path, gap=0.25)
    assert (tmp_path / "out.mp3").stat().st_size > 1000
    p1, p2 = report["pieces"]
    assert p1["trimmed_sec"][0] == pytest.approx(0.36, abs=0.03)  # 0.4 с тишины − запас 0.04
    assert p2["lufs_before"] - p1["lufs_before"] == pytest.approx(-20, abs=1.5)
    assert p2["gain_db"] - p1["gain_db"] == pytest.approx(20, abs=1.5)  # тихий дубль поднят, громкий опущен
    assert report["duration"] == pytest.approx(1.58 + 0.25 + 1.54, abs=0.08)
    assert report["peak_dbfs"] <= S.PEAK_CEIL_DBFS + 0.1
    # Громкость кусков в готовом файле — одна.
    x = S.decode(tmp_path / "out.mp3")
    a = x[int(0.2 * S.RATE):int(1.4 * S.RATE)]
    b = x[int((p2["at"][0] + 0.2) * S.RATE):int((p2["at"][1] - 0.2) * S.RATE)]
    rms = lambda v: 20 * np.log10(np.sqrt(np.mean(v ** 2)))  # noqa: E731
    assert abs(rms(a) - rms(b)) < 1.5
    assert report["lufs"] == pytest.approx(S.TARGET_LUFS, abs=1.0)


# --------------------------------------------------------------------------- инструмент на настоящем store


def _voice_clip(store, clip_id):
    out, ok = run_tool(ToolContext(store=store, clip_plan_id=clip_id), "add_voiceover",
                       {"lines": LINES[:2], "voice": "Aoede"}, validate=True)
    assert ok, out
    return out


def test_voice_words_and_splice_into_layer(canvas):  # noqa: F811
    store, clip_id = canvas
    _voice_clip(store, clip_id)
    ctx = ToolContext(store=store)
    words, ok = run_tool(ctx, "voice_words", {"clip_id": clip_id, "layer": "vo_1"}, validate=True)
    assert ok, words
    assert words["words"][0]["n"] == 1 and words["text"].startswith("Хочешь стать")
    # План: из vo_1 — слова 1–3, из vo_2 — «готовые модели» (по тексту), потом кусок по секундам.
    pieces = [{"layer": "vo_1", "word_from": 1, "word_to": 3}, {"layer": "vo_2", "text": "готовые модели"},
              {"layer": "vo_2", "from": 0.0, "to": 0.5, "gap_after": 0}]
    plan, ok = run_tool(ctx, "voice_splice", {"clip_id": clip_id, "pieces": pieces, "dry_run": True}, validate=True)
    assert ok, plan
    assert plan["status"] == "plan" and plan["pieces"][1]["text"] == "готовые модели"
    out, ok = run_tool(ctx, "voice_splice", {"clip_id": clip_id, "pieces": pieces[:2], "to_layer": "vo_1",
                                             "gap": 0.2}, validate=True)
    assert ok, out
    asset = store.get_montage_asset(out["asset_id"])
    assert asset["kind"] == "audio" and "склейка голоса" in asset["tags"]
    assert asset["description"].startswith("Текст озвучки: «Хочешь стать витубером, готовые модели»")
    layer = next(l for l in store.get_clip_plan(clip_id)["render_settings"]["layers"] if l["id"] == "vo_1")
    assert layer["props"]["asset_id"] == str(out["asset_id"])
    assert layer["props"]["take"] == 2 and layer["props"]["takes"][-1]["splice"]
    assert layer["end"] - layer["start"] == pytest.approx(out["duration"], abs=0.01)
    # Прежний голос остался дублем: voice_takes вернёт его.
    back, ok = run_tool(ToolContext(store=store, clip_plan_id=clip_id), "voice_takes", {"layer": "vo_1", "use": 1})
    assert ok, back


def test_splice_from_files_to_new_voice_layer(canvas, tmp_path):  # noqa: F811
    store, clip_id = canvas
    f1 = _tone(tmp_path / "take1.wav", 1.0, lead=0.3)
    f2 = _tone(tmp_path / "rec.wav", 0.8, 500, 0.2)
    ids = [store.create_montage_asset(kind="audio", label=p.name, file_path=str(p), original_filename=p.name,
                                      mime_type="audio/wav", size_bytes=p.stat().st_size, duration_sec=d)["id"]
           for p, d in ((f1, 1.3), (f2, 0.8))]
    out, ok = run_tool(ToolContext(store=store), "voice_splice", {
        "clip_id": clip_id, "at": 1.0, "gap": 0, "crossfade_ms": 30,
        "pieces": [{"asset_id": ids[0]}, {"asset_id": ids[1], "from": 0.1, "to": 0.7}]}, validate=True)
    assert ok, out
    assert out["placed"]["layer"] == "vo_1" and out["placed"]["start"] == 1.0
    layer = next(l for l in store.get_clip_plan(clip_id)["render_settings"]["layers"] if l["id"] == "vo_1")
    assert layer["props"]["role"] == "voice" and layer["props"]["mode"] == "track"
    assert out["duration"] == pytest.approx(1.04 + 0.6 - 0.03, abs=0.05)  # тишина дубля срезана, кроссфейд 30 мс
    assert "Склейка голоса из" in store.get_montage_asset(out["asset_id"])["description"]


def test_splice_refusals(canvas):  # noqa: F811
    store, clip_id = canvas
    ctx = ToolContext(store=store)
    out, ok = run_tool(ctx, "voice_splice", {"pieces": [{"layer": "vo_9"}], "at": 0}, validate=True)
    assert not ok and "clip_id" in out["error"]
    out, ok = run_tool(ctx, "voice_splice", {"clip_id": clip_id, "pieces": [{"layer": "vo_9"}]}, validate=True)
    assert not ok and "vo_9" in out["error"]
    out, ok = run_tool(ctx, "voice_splice", {"pieces": [{"asset_id": 999999}]}, validate=True)
    assert not ok and "нет в библиотеке" in out["error"]


def test_whisper_is_used_for_text_pieces(monkeypatch, tmp_path):
    """text без распознанных слов — понятный отказ, а не пустой кусок."""
    from app import voice_splice_tools as T

    monkeypatch.setattr(voice_asr, "TRANSCRIBE", lambda _p: [])
    f = tmp_path / "t.wav"
    f.write_bytes(b"RIFF")

    class Store:
        def get_montage_asset(self, _id):
            return {"id": 1, "file_path": str(f), "duration_sec": 0.5, "project_id": None}

    with pytest.raises(Exception, match="не распознано"):
        T.resolve(Store(), [{"asset_id": 1, "text": "привет"}], {})
