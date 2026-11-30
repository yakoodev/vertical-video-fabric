"""Музыка под голосом компрессором sidechain (app/audio_duck.py): граф ffmpeg, ручки сведения, рендер и короткий
настоящий прогон ffmpeg на синусах (если ffmpeg есть)."""

from __future__ import annotations

import shutil
import subprocess

import numpy as np
import pytest

from app import audio_duck as D
from app.audio_mix_model import normalize_mix
from app.render_music import _music_filter, _music_mix_fields, music_stem_filter


def test_default_filter_graph():
    graph = D.sidechain_duck_filter("music", "key", "ducked")
    assert graph == ("[music][key]sidechaincompress=threshold=0.050119:ratio=6:attack=20:release=300:knee=2.8:"
                     "makeup=1:detection=rms:link=maximum[ducked]")


def test_params_are_clamped_and_unknown_keys_dropped():
    p = D.sidechain_params({"ratio": 50, "attack_ms": -1, "release_ms": "120", "threshold_db": -90, "evil": "x;y"})
    assert p == {"threshold_db": -60.0, "ratio": 20.0, "attack_ms": 0.01, "release_ms": 120.0, "knee": 2.8,
                 "makeup": 1.0}
    assert "threshold=0.001:" in D.sidechain_duck_filter("a", "b", "c", {"threshold_db": -60})
    assert D.sidechain_params(None) == D.SIDECHAIN_DEFAULTS and D.sidechain_params(True) == D.SIDECHAIN_DEFAULTS


def test_mix_keeps_mode_and_compressor_wins_over_sidechain_false():
    mix = normalize_mix({"duck_mode": "sidechain", "sidechain": False, "sidechain_params": {"ratio": 4}})
    assert mix == {"duck_mode": "sidechain", "sidechain_params": {**D.SIDECHAIN_DEFAULTS, "ratio": 4.0}}
    assert normalize_mix({"duck_mode": "spans", "sidechain": False}) == {"sidechain": False, "duck_mode": "spans"}
    assert normalize_mix({"duck_mode": "weird"}) == {}
    assert normalize_mix({}) == {}  # старое сведение не меняется


def test_render_uses_the_compressor_only_when_selected():
    base = {"track_path": "x.mp3", "volume": 0.5, "duck": True, "duration_sec": 10}
    legacy = _music_filter(base)
    assert "sidechaincompress=threshold=0.1:ratio=" in legacy and "release=400" in legacy  # мягкий, как было
    fields = _music_mix_fields({"duck_mode": "sidechain", "sidechain_params": {"release_ms": 250}})
    assert fields["duck"] is True and fields["sidechain_params"]["release_ms"] == 250
    graph = _music_filter({**base, "duck": False, **fields})
    assert "[music][key]sidechaincompress=threshold=0.050119:ratio=6:attack=20:release=250:" in graph
    assert "[spk][ducked]amix" in graph
    stem = music_stem_filter({**base, **fields})
    assert "[music][key]sidechaincompress" in stem and stem.endswith("[aout]")
    assert "sidechain_params" not in _music_mix_fields({"sidechain": False})


def test_tools_select_the_method(monkeypatch):
    from app import audio_tools as AT

    saved = {}

    class Ctx:
        store = None
        plan_id = 1

    at = AT._at()
    monkeypatch.setattr(at, "_current_render", lambda ctx: {"mix": {"sidechain": False}})
    monkeypatch.setattr(at, "_save_render", lambda ctx, render: saved.update(render) or render)
    out = AT.h_set_mix(Ctx(), {"duck_mode": "sidechain", "sidechain_params": {"ratio": 8}})
    assert out["mix"] == {"duck_mode": "sidechain", "sidechain_params": {**D.SIDECHAIN_DEFAULTS, "ratio": 8.0}}
    monkeypatch.setattr(at, "_current_render", lambda ctx: dict(saved))
    out = AT.h_set_mix(Ctx(), {"duck_mode": "auto"})
    assert "duck_mode" not in out["mix"]
    with pytest.raises(at.ToolError):
        AT.h_set_mix(Ctx(), {"duck_mode": "loud"})


def _rms_db(x: np.ndarray) -> float:
    return float(20 * np.log10(np.sqrt(np.mean(np.square(x))) + 1e-12))


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="нет ffmpeg")
def test_real_ffmpeg_ducks_music_under_a_synthetic_voice():
    """Синус-«музыка» 220 Гц и «голос» 1 кГц на 1.0–2.5 с: под голосом музыка тише, после отпускания — снова."""
    rate = 16000
    graph = ("[0:a]volume=0.3[music];[1:a]volume='if(between(t,1,2.5),2,0)':eval=frame,apad[key];"
             + D.sidechain_duck_filter("music", "key", "out"))
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", f"sine=frequency=220:sample_rate={rate}:duration=5",
         "-f", "lavfi", "-i", f"sine=frequency=1000:sample_rate={rate}:duration=5", "-filter_complex", graph,
         "-map", "[out]", "-t", "4", "-f", "f32le", "-ac", "1", "-ar", str(rate), "-"],
        capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")[-400:]
    audio = np.frombuffer(proc.stdout, dtype="<f4")
    assert audio.size >= rate * 3.5

    def part(a: float, b: float) -> np.ndarray:
        return audio[int(a * rate):int(b * rate)]

    before, under, after = _rms_db(part(0.3, 0.9)), _rms_db(part(1.5, 2.4)), _rms_db(part(3.0, 3.5))
    assert before - under >= 6.0, (before, under)  # голос давит музыку
    assert abs(after - before) <= 1.5, (before, after)  # отпустил за 300 мс
