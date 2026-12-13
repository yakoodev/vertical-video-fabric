"""VST-плагины (app/audio_plugins.py, app/audio_plugins_api.py): цепочки, пресеты, ноты → звук, слой клипа.

Без pedalboard тесты обработки пропускаются. Встроенные обработки pedalboard работают и без VST3-файлов (Windows,
CI): пресеты с VST3-шагами тогда звучат через встроенные замены ``alt`` — это тоже проверяется. Тесты с настоящими
Surge XT / LSP / Dragonfly идут, только если плагины найдены (Docker-образ: /opt/vst3).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest

from app import audio_plugins as P
from app import audio_plugins_api as API
from test_voiceover import canvas  # noqa: F401 - фикстура холста (клип без источника)

needs_pb = pytest.mark.skipif(not P.available(), reason="pedalboard не установлен")


def _tone(path: Path, seconds: float = 1.5, freq: float = 220.0, sr: int = 48000) -> Path:
    from pedalboard.io import AudioFile

    t = np.arange(int(seconds * sr)) / sr
    x = (0.3 * np.sin(2 * np.pi * freq * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))).astype(np.float32)
    with AudioFile(str(path), "w", sr, 1) as f:
        f.write(x[None])
    return path


def _read(path: Path) -> np.ndarray:
    from pedalboard.io import AudioFile

    with AudioFile(str(path)) as f:
        return f.read(f.frames)


def _vst(bundle: str) -> bool:
    return P.available() and bundle in P.bundles()


# --------------------------------------------------------------------------- цепочка: проверка


def test_normalize_chain_presets_and_junk():
    problems: list[str] = []
    chain = P.normalize_chain(["робот", {"plugin": "builtin:Gain", "params": {"gain_db": "3", "x": [1]}, "mix": 7},
                               {"plugin": "rm -rf /"}, {"preset": "нет такого"}, 5], problems)
    assert chain == [{"preset": "робот"}, {"plugin": "builtin:Gain", "params": {"gain_db": "3"}, "mix": 1.0}]
    assert len(problems) == 4
    assert P.normalize_chain("телефон") == [{"preset": "телефон"}]
    steps, tail = P.expand_chain([{"preset": "большой зал"}, {"plugin": "builtin:Gain", "bypass": True}])
    assert [s["plugin"] for s in steps] == ["vst3:DragonflyHallReverb"] and tail > 1


def test_parse_id_and_text_numbers():
    assert P.parse_id("builtin:PitchShift") == ("builtin", "PitchShift", None)
    assert P.parse_id("vst3:lsp-plugins/Compressor Stereo") == ("vst3", "lsp-plugins", "Compressor Stereo")
    with pytest.raises(P.PluginError):
        P.parse_id("builtin:rm")
    assert P._text_number("250.0 ms") == 250 and P._text_number("1.5 s") == 1500
    assert P._text_number("5 voices") == 5 and P._text_number("LP 24 dB") is None


def test_false_true_choice_is_a_switch():
    """Dexed отдаёт выключатели (op1_switch, mono_mode) не bool-ом, а значениями False/True; ставить требует bool."""

    class Prm:
        valid_values = ["False", "True"]
        range = (None, None, None)
        units = ""

    class Wrapped:  # как обёртка pedalboard: не bool, str() — «True»
        def __init__(self, on):
            self.on = on

        def __str__(self):
            return str(self.on)

    class Plugin:
        parameters = {"op1_switch": Prm()}

        def __init__(self):
            self.__dict__["op1_switch"] = Wrapped(True)

        def __setattr__(self, name, value):
            assert isinstance(value, bool), value
            self.__dict__[name] = Wrapped(value)

    plugin, warnings = Plugin(), []
    for value, want in (("False", False), (True, True), ("off", False), (1, True)):
        P._set_param(plugin, "op1_switch", value, warnings, "t")
        assert plugin.op1_switch.on is want and not warnings
    assert P._describe_loaded(plugin) == [{"name": "op1_switch", "unit": "", "kind": "bool", "value": True}]


def test_layer_spec_survives_motion_normalize():
    from app import motion

    layer = motion.normalize_layers([{"id": "a", "type": "audio", "start": 0, "end": 2, "props": {
        "asset_id": "5", "vst": {"source": 4, "rendered": "5", "chain": ["радио", {"plugin": "bad"}],
                                 "pattern": {"tempo": 100, "grid": [{"pitch": 60, "steps": [0, 4]}]}}}}])[0]
    vst = layer["props"]["vst"]
    assert vst["source"] == "4" and vst["chain"] == [{"preset": "радио"}]
    assert vst["pattern"]["grid"][0]["steps"] == [0, 4]


def test_grid_to_notes_merges_runs_and_repeats_bars():
    notes = API.grid_to_notes([{"pitch": 60, "steps": [0, 1, 2, 8]}, {"pitch": 64, "steps": [15, 99]}], bars=2)
    first = [n for n in notes if n["start"] < 4]
    assert {(n["pitch"], n["start"], n["dur"]) for n in first} == {(60, 0.0, 0.75), (60, 2.0, 0.25), (64, 3.75, 0.25)}
    assert len(notes) == 6 and max(n["start"] for n in notes) == 7.75
    with pytest.raises(P.PluginError):
        API.grid_to_notes([{"pitch": 60, "steps": []}])


def test_http_routes_list_and_errors():
    from typing import Annotated

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(API.build_audio_plugins_router(Annotated[None, Depends(lambda: None)], lambda: None))
    client = TestClient(app)
    data = client.get("/api/audio-plugins").json()
    assert {p["id"] for p in data["presets"]["voice"]} >= {"телефон", "радио", "большой зал", "робот", "питч +3",
                                                         "компрессор голоса"}
    assert any(p["id"] == "builtin:PitchShift" for p in data["plugins"])
    assert client.get("/api/audio-plugins/describe", params={"plugin": "builtin:Reverb"}).json()["params"]
    bad = client.get("/api/audio-plugins/describe", params={"plugin": "rm -rf"})
    assert bad.status_code == 400 and "плагин" in bad.json()["detail"]
    assert client.post("/api/audio-plugins/apply", json={"chain": "робот"}).status_code == 400


# --------------------------------------------------------------------------- обработка


@needs_pb
@pytest.mark.parametrize("preset", list(P.VOICE_PRESETS))
def test_voice_presets_render(tmp_path, preset):
    src = _tone(tmp_path / "in.wav")
    report = P.render_effect_chain(src, preset, tmp_path / "out.wav")
    out, dry = _read(tmp_path / "out.wav"), _read(src)
    assert out.shape[0] == 2 and out.shape[1] >= dry.shape[1]  # стерео, не короче исходника
    assert report["peak_db"] is not None and report["peak_db"] <= 0
    assert report["plugins"]
    n = dry.shape[1]
    assert not np.allclose(out[0, :n], dry[0, :n], atol=1e-3)  # звук изменился
    if not _vst("lsp-plugins") and any("lsp" in s.get("plugin", "") for s in P.VOICE_PRESETS[preset]["chain"]):
        assert any("замена" in w for w in report["warnings"])


@needs_pb
def test_reverb_tail_extends_and_pitch_keeps_length(tmp_path):
    src = _tone(tmp_path / "in.wav", seconds=1.0)
    hall = P.render_effect_chain(src, "большой зал", tmp_path / "hall.wav")
    pitch = P.render_effect_chain(src, "питч +3", tmp_path / "pitch.wav")
    assert hall["duration"] > 1.3
    assert pitch["duration"] == pytest.approx(1.0, abs=0.01)


@needs_pb
def test_drums_from_notes(tmp_path):
    notes = [{"pitch": 36, "start": b, "dur": 0.25} for b in (0, 1, 2, 3)]
    report = P.render_instrument(None, None, notes, 120, 4, tmp_path / "d.wav", preset="drums")
    audio = _read(tmp_path / "d.wav")
    assert report["duration"] == pytest.approx(2.0, abs=0.6) and report["peak_db"] == pytest.approx(-3, abs=0.2)
    env = np.abs(audio[0])
    beat = 24000
    assert env[:2000].max() > 0.3 and env[beat:beat + 2000].max() > 0.3  # бочка на каждой доле
    assert env[beat - 2400:beat - 200].max() < env[:2000].max() / 4  # к следующей доле бочка затихает


@needs_pb
def test_bad_requests_are_clear_errors(tmp_path):
    src = _tone(tmp_path / "in.wav", seconds=0.3)
    with pytest.raises(P.PluginError, match="пустая"):
        P.render_effect_chain(src, [], tmp_path / "o.wav")
    with pytest.raises(P.PluginError, match="не инструмент|нужен preset"):
        P.render_instrument("builtin:Gain", None, [{"pitch": 60, "start": 0}], 120, 4, tmp_path / "o.wav")
    with pytest.raises(P.PluginError, match="tempo"):
        P.render_instrument(None, None, [{"pitch": 60, "start": 0}], 999, 4, tmp_path / "o.wav", preset="drums")


@needs_pb
def test_job_runs_in_separate_process(tmp_path):
    src = _tone(tmp_path / "in.wav", seconds=0.5)
    out = tmp_path / "o.wav"
    result = P.run_job({"op": "effect", "in": str(src), "chain": "питч −3", "out": str(out)}, timeout=120)
    assert result["ok"] and out.is_file() and result["plugins"] == ["builtin:PitchShift"]
    with pytest.raises(P.PluginError, match="пресета"):
        P.run_job({"op": "notes", "preset": "нет", "notes": [{"pitch": 1, "start": 0}], "out": str(out)}, timeout=120)


# --------------------------------------------------------------------------- настоящие VST3 (образ)


@pytest.mark.skipif(not _vst("Surge XT"), reason="Surge XT не установлен (есть в Docker-образе)")
@pytest.mark.parametrize("preset", ["surge-bass", "surge-pad", "surge-lead", "surge-pluck"])
def test_surge_presets_make_sound(tmp_path, preset):
    notes = [{"pitch": 48 + 12 * (preset != "surge-bass") + k * 3, "start": k * 0.5, "dur": 0.5} for k in range(4)]
    report = P.run_job({"op": "notes", "preset": preset, "notes": notes, "tempo": 120, "length": 4,
                        "out": str(tmp_path / "s.wav")}, timeout=300)
    assert report["peak_db"] == pytest.approx(-3, abs=0.2) and not report["warnings"], report
    assert "vst3:Surge XT" in report["plugins"]


@pytest.mark.skipif(not _vst("lsp-plugins") or not _vst("DragonflyHallReverb"), reason="LSP/Dragonfly не установлены")
def test_real_vst_effects_without_fallbacks(tmp_path):
    src = _tone(tmp_path / "in.wav")
    for preset in ("компрессор голоса", "большой зал", "телефон"):
        report = P.run_job({"op": "effect", "in": str(src), "chain": preset, "out": str(tmp_path / "o.wav")})
        assert not report["warnings"], (preset, report["warnings"])
        assert any(p.startswith("vst3:") for p in report["plugins"])
    listed = {p["id"] for p in P.list_plugins()["plugins"]}
    assert {"vst3:Surge XT", "vst3:DragonflyHallReverb", "vst3:lsp-plugins/Compressor Stereo"} <= listed
    params = {p["name"]: p for p in P.describe("vst3:DragonflyHallReverb")["params"]}
    assert params["decay_s"]["kind"] == "number" and params["decay_s"]["max"] == 10


# --------------------------------------------------------------------------- библиотека и слой клипа


def _ffmpeg_ok() -> bool:
    try:
        subprocess.run(["ffmpeg", "-version"], capture_output=True, check=True)
    except (FileNotFoundError, subprocess.CalledProcessError):
        return False
    return True


@needs_pb
@pytest.mark.skipif(not _ffmpeg_ok(), reason="нет ffmpeg")
def test_layer_effects_bypass_and_notes_layer(canvas, tmp_path):
    from app.agent_tools import ToolContext, run_tool
    from app.montage_assets import assets_dir, probe_asset

    store, clip_id = canvas
    wav = _tone(assets_dir() / "voice-tone.wav", seconds=1.2)
    src = store.create_montage_asset(kind="audio", label="тон", file_path=str(wav), original_filename=wav.name,
                                     mime_type="audio/wav", size_bytes=wav.stat().st_size, **probe_asset(wav))
    ctx = ToolContext(store=store, clip_plan_id=clip_id)
    out, ok = run_tool(ctx, "add_layers", {"layers": [{"id": "vo_1", "type": "audio", "start": 0.5,
                                                       "props": {"asset_id": str(src["id"]), "role": "voice"}}]})
    assert ok, out

    out, ok = run_tool(ctx, "apply_audio_plugins", {"layer": "vo_1", "chain": "питч +3"})
    assert ok, out
    rendered = str(out["asset_id"])
    layer = next(l for l in store.get_clip_plan(clip_id)["render_settings"]["layers"] if l["id"] == "vo_1")
    assert layer["props"]["asset_id"] == rendered != str(src["id"])
    assert layer["props"]["vst"]["source"] == str(src["id"])
    assert Path(store.get_montage_asset(src["id"])["file_path"]).is_file()  # исходник цел

    again, ok = run_tool(ctx, "apply_audio_plugins", {"layer": "vo_1", "chain": "питч +3"})
    assert ok and again["cached"] and str(again["asset_id"]) == rendered  # тот же запрос — из кэша

    out, ok = run_tool(ctx, "apply_audio_plugins", {"layer": "vo_1", "bypass": True})
    assert ok, out
    layer = next(l for l in store.get_clip_plan(clip_id)["render_settings"]["layers"] if l["id"] == "vo_1")
    assert layer["props"]["asset_id"] == str(src["id"]) and layer["props"]["vst"]["bypass"] is True

    out, ok = run_tool(ctx, "render_notes", {"preset": "drums", "tempo": 100, "bars": 2, "clip_id": clip_id, "at": 1,
                                             "grid": [{"pitch": 36, "steps": [0, 8]}, {"pitch": 42, "steps": [4, 12]}]})
    assert ok, out
    layers = {l["id"]: l for l in store.get_clip_plan(clip_id)["render_settings"]["layers"]}
    notes = layers["notes_1"]
    assert notes["type"] == "audio" and notes["start"] == 1 and notes["props"]["role"] == "music"
    assert notes["props"]["vst"]["pattern"]["bars"] == 2
    assert out["duration"] == pytest.approx(4.8, abs=0.3)  # 2 такта по 4 доли при 100 BPM
