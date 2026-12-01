"""Образец голоса для клона (app/voice_sample.py): высота на синтетике, «плоский» образец и вариант с шире мелодией.

Синтетика — «голос» из гармоник с заданной кривой высоты (ровный тон, вибрато, развёртка). Платного ничего нет.
"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
import pytest

from app import voice_sample as S
from app.agent_tools import ToolContext, run_tool

RATE = 16000


def _voice(path: Path, f0_fn, sec: float = 5.0) -> Path:
    t = np.arange(int(sec * RATE)) / RATE
    phase = 2 * np.pi * np.cumsum(f0_fn(t)) / RATE
    x = sum((0.6 / k) * np.sin(k * phase) for k in range(1, 8))
    x = x / np.abs(x).max() * 0.5
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((x * 32767).astype(np.int16).tobytes())
    return path


def _st_wobble(depth_st: float):
    return lambda t: 150 * 2 ** (depth_st * np.sin(2 * np.pi * 0.7 * t) / 12)


@pytest.fixture(autouse=True)
def _ffmpeg():
    from test_api_pipeline import _require_ffmpeg

    _require_ffmpeg()


def test_f0_of_steady_tone(tmp_path):
    f0, voiced = S.f0_track(S.decode(_voice(tmp_path / "a.wav", lambda t: 200 + 0 * t)))
    assert voiced.mean() > 0.9
    assert np.median(f0[voiced]) == pytest.approx(200, rel=0.01)


def test_flat_tone_is_flat(tmp_path):
    report = S.analyze(_voice(tmp_path / "flat.wav", lambda t: 150 + 0 * t))
    assert report["flat"] is True and report["sd_st"] < 0.2
    assert report["median_hz"] == pytest.approx(150, rel=0.02)
    assert "плоский" in report["verdict"]


def test_vibrato_spread_in_semitones(tmp_path):
    # Синус ±3 полутона: стандартное отклонение 3/√2 ≈ 2.1 — уже не плоский.
    report = S.analyze(_voice(tmp_path / "vib.wav", _st_wobble(3.0)))
    assert report["sd_st"] == pytest.approx(3 / np.sqrt(2), abs=0.25)
    assert report["flat"] is False and "живой" in report["verdict"]


def test_sweep_octave_range(tmp_path):
    report = S.analyze(_voice(tmp_path / "sweep.wav", lambda t: 120 * 2 ** (t / 5.0), sec=5.0))
    assert report["range_st"] == pytest.approx(12 * 0.9, abs=1.0)  # 5–95 % октавной развёртки


def test_silence_is_not_judged(tmp_path):
    path = tmp_path / "silent.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(np.zeros(RATE * 3, dtype=np.int16).tobytes())
    report = S.analyze(path)
    assert report["flat"] is None and "речи мало" in report["verdict"]


def test_shift_plan_bounded():
    f0 = 150 * 2 ** (np.linspace(-1, 1, 300) * 6 / 12)  # ±6 полутонов
    voiced = np.ones(300, dtype=bool)
    plan = S.shift_plan(f0, voiced, 2.5)
    ratios = [r for _t, r in plan]
    assert max(ratios) <= 2 ** (S.MAX_SHIFT_ST / 12) + 1e-3 and min(ratios) >= 2 ** (-S.MAX_SHIFT_ST / 12) - 1e-3
    assert plan[1][0] == pytest.approx(S.CMD_STEP_SEC)


def test_suggested_tempo():
    assert S.suggested_tempo(None) == S.DEFAULT_TEMPO
    assert S.suggested_tempo(150) == S.DEFAULT_TEMPO
    assert S.suggested_tempo(200) == 0.9  # не медленнее чем на 10 %
    assert S.suggested_tempo(165) == pytest.approx(155 / 165, abs=0.001)


@pytest.mark.skipif(not S.has_rubberband(), reason="ffmpeg без rubberband")
def test_widen_makes_melody_wider_and_slower(tmp_path):
    src = _voice(tmp_path / "small.wav", _st_wobble(1.0), sec=4.0)
    before = S.analyze(src)
    info = S.widen(src, tmp_path / "wide.wav", 1.8, 0.93)
    after = S.analyze(tmp_path / "wide.wav")
    assert info["rubberband"] and info["pitch_steps"] > 10
    assert after["sd_st"] == pytest.approx(before["sd_st"] * 1.8, rel=0.2)
    assert after["median_hz"] == pytest.approx(before["median_hz"], rel=0.03)  # средняя высота та же
    assert after["duration_sec"] == pytest.approx(4.0 / 0.93, abs=0.08)


def test_tools_offer_variant_and_keep_original(tmp_path, monkeypatch):
    from test_data_foundation import _store

    store = _store(tmp_path, monkeypatch)
    assets = tmp_path / "assets"
    assets.mkdir()
    monkeypatch.setattr("app.montage_assets.assets_dir", lambda: assets)
    src = _voice(assets / "sample.wav", _st_wobble(1.0), sec=4.0)
    original = src.read_bytes()
    row = store.create_montage_asset(kind="audio", label="Образец", description="", tags="", file_path=str(src),
                                     original_filename="sample.wav", mime_type="audio/wav",
                                     size_bytes=src.stat().st_size, duration_sec=4.0, width=0, height=0)
    ctx = ToolContext(store=store)
    report, ok = run_tool(ctx, "check_voice_sample", {"asset_id": row["id"], "asr": False})
    assert ok, report
    assert report["flat"] is True and report["suggest"]["tool"] == "widen_voice_sample"
    out, ok = run_tool(ctx, "widen_voice_sample", {"asset_id": row["id"], "asr": False})
    assert ok, out
    assert out["variant"]["asset_id"] != row["id"] and "решает он" in out["note"]
    assert src.read_bytes() == original  # оригинал не тронут
    variant = store.get_montage_asset(out["variant"]["asset_id"])
    assert Path(variant["file_path"]).is_file() and "образец голоса" in variant["tags"]
    if out["rubberband"]:
        assert out["variant"]["sd_st"] > out["original"]["sd_st"]
    bad, ok = run_tool(ctx, "check_voice_sample", {"asset_id": 99999})
    assert not ok
