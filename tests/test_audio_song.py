"""VST этап 2: «Музыка» (app/audio_song.py), кэш плагинов и работник (app/audio_plugin_host.py), MIDI (app/midi_file.py).

Без pedalboard тесты звука пропускаются; проверка песни, арпеджио, MIDI, кэша экземпляров (на поддельных плагинах) и
состояния Surge (base64 JUCE) работают везде. Настоящие Surge XT / Dexed — только если найдены (Docker-образ).
"""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from app import audio_plugin_host as H
from app import audio_plugins as P
from app import audio_song as AS
from app import midi_file as M
from test_voiceover import canvas  # noqa: F401 - фикстура холста (клип без источника)

needs_pb = pytest.mark.skipif(not P.available(), reason="pedalboard не установлен")


def _wav(path: Path, seconds: float = 0.2, freq: float = 180.0, sr: int = 48000) -> Path:
    from pedalboard.io import AudioFile

    t = np.arange(int(seconds * sr)) / sr
    x = (0.6 * np.sin(2 * np.pi * freq * t) * np.exp(-t / 0.05)).astype(np.float32)
    with AudioFile(str(path), "w", sr, 1) as f:
        f.write(x[None])
    return path


def _read(path: Path) -> np.ndarray:
    from pedalboard.io import AudioFile

    with AudioFile(str(path)) as f:
        return f.read(f.frames)


def _high_share(x: np.ndarray, hz: float = 2000, sr: int = 48000) -> float:
    """Доля энергии выше ``hz``."""
    power = np.abs(np.fft.rfft(x.mean(axis=0))) ** 2
    freqs = np.fft.rfftfreq(x.shape[1], 1 / sr)
    return float(power[freqs > hz].sum() / max(1e-12, power.sum()))


def _centroid(x: np.ndarray, sr: int = 48000) -> float:
    mono = x.mean(axis=0)
    spec = np.abs(np.fft.rfft(mono))
    freqs = np.fft.rfftfreq(mono.size, 1 / sr)
    return float((spec * freqs).sum() / max(1e-9, spec.sum()))


# --------------------------------------------------------------------------- песня: проверка


def test_normalize_song_cleans_junk():
    problems: list[str] = []
    song = AS.normalize_song({
        "tempo": 999, "bars": 0, "tracks": [
            {"id": "a", "preset": "surge-808", "volume": 5, "pan": -3, "solo": True,
             "notes": [{"pitch": 33, "start": 0, "dur": 2}, {"pitch": 200, "start": 0}, "x"],
             "automation": [{"target": "instrument", "param": "a_filter_1_cutoff",
                             "points": [[8, 2000], {"beat": 0, "value": 100}, {"beat": "x"}]},
                            {"target": "fx:3", "param": "x", "points": [[0, 1]]},
                            {"target": "instrument", "param": "", "points": [[0, 1]]}]},
            {"id": "a", "plugin": "vst3:Dexed", "params": {"program": "FLEXI 4", "bad": [1]}, "mute": True},
            {"preset": "нет такого"},
            {"plugin": "rm -rf /"},
            {"preset": "drums", "samples": {"36": "sfx:freesound/punch.ogg", "999": "x", "x": "y"},
             "chain": ["робот", {"plugin": "builtin:Gain", "params": {"gain_db": -3}}],
             "automation": [{"target": "fx:1", "param": "gain_db", "points": [[0, -10], [4, 0]]}]},
        ]}, problems)
    assert song["tempo"] == 300 and song["bars"] == 1
    a, b, drums = song["tracks"]
    assert a["volume"] == 2 and a["pan"] == -1 and a["solo"] is True and len(a["notes"]) == 1
    assert a["automation"] == [{"target": "instrument", "param": "a_filter_1_cutoff",
                                "points": [{"beat": 0, "value": 100}, {"beat": 8, "value": 2000}]}]
    assert b["id"] == "a_" and b["mute"] is True and b["params"] == {"program": "FLEXI 4"}
    assert drums["samples"] == {"36": "sfx:freesound/punch.ogg"}
    assert drums["automation"][0]["target"] == "fx:1" and len(drums["chain"]) == 2
    assert len(problems) >= 6
    with pytest.raises(P.PluginError):
        AS.normalize_song({"tracks": []})
    with pytest.raises(P.PluginError, match="ни одной годной"):
        AS.normalize_song({"tracks": [{"preset": "нет"}]})


def test_mute_solo_and_layer_spec_keeps_song():
    song = AS.normalize_song({"tracks": [{"id": "a", "preset": "drums", "notes": [{"pitch": 36, "start": 0}]},
                                         {"id": "b", "preset": "drums", "mute": True},
                                         {"id": "c", "preset": "drums"}]})
    assert [t["id"] for t in AS.audible_tracks(song)] == ["a", "c"]
    song["tracks"][2]["solo"] = True
    assert [t["id"] for t in AS.audible_tracks(song)] == ["c"]
    assert [t["id"] for t in AS.audible_tracks(song, "b")] == ["b"]
    spec = P.normalize_layer_spec({"rendered": "5", "song": song})
    assert spec["song"]["tracks"][2]["solo"] is True
    problems: list[str] = []
    assert "song" not in (P.normalize_layer_spec({"rendered": "5", "song": {"tracks": []}}, problems) or {})
    assert problems


def test_arpeggiate_chord():
    chord = [{"pitch": p, "start": 0, "dur": 2, "vel": 90} for p in (60, 64, 67)]
    up = AS.arpeggiate(chord, {"rate": 0.25, "mode": "up", "octaves": 2, "gate": 0.5}, 4)
    assert [n["pitch"] for n in up] == [60, 64, 67, 72, 76, 79, 60, 64]
    assert up[1]["start"] == 0.25 and up[0]["dur"] == 0.125 and up[0]["vel"] == 90
    down = AS.arpeggiate(chord, {"rate": 0.5, "mode": "down", "octaves": 1}, 4)
    assert [n["pitch"] for n in down] == [67, 64, 60, 67]
    nxt = chord + [{"pitch": 62, "start": 2, "dur": 1, "vel": 100}]
    assert AS.arpeggiate(nxt, {"rate": 1, "octaves": 1}, 4)[2]["pitch"] == 62  # новый аккорд — рисунок с начала


def test_public_presets_new_instruments():
    presets = {p["id"]: p for p in P.public_presets()["instrument"]}
    assert {"dexed-epiano", "surge-keys", "surge-organ", "surge-arp", "surge-808"} <= set(presets)
    assert presets["surge-arp"]["arp"] and presets["surge-808"]["automatable"][0] == "a_filter_1_cutoff"
    assert presets["drums"]["drums"] and presets["dexed-epiano"]["automatable"] == ["cutoff", "resonance", "output"]
    epiano = P.INSTRUMENT_PRESETS["dexed-epiano"]["params"]
    assert epiano["algorithm"] == 5 and epiano["op2_frequency_coarse"] == 14 and epiano["op1_switch"] is True
    assert P.INSTRUMENT_PRESETS["dexed-fm"]["params"]["program"] == "FLEXI 4"


def test_program_name_matches_padded_option():
    class Prm:
        valid_values = ["Say Again.", "FLEXI    4", "LAURIE    "]
        range = (None, None, None)

    class Plugin:
        parameters = {"program": Prm()}
        program = "Say Again."

    plugin, warnings = Plugin(), []
    P._set_param(plugin, "program", "flexi 4", warnings, "t")
    assert plugin.program == "FLEXI    4" and not warnings
    P._set_param(plugin, "program", "LAURIE", warnings, "t")
    assert plugin.program == "LAURIE    "


# --------------------------------------------------------------------------- звук (встроенные, без VST3)


@needs_pb
def test_drums_with_own_samples_and_custom_row(tmp_path):
    kick = _wav(tmp_path / "kick.wav", freq=60)
    clave = _wav(tmp_path / "clave.wav", freq=2500)
    notes = [{"pitch": 36, "start": 0, "dur": 0.25}, {"pitch": 75, "start": 1, "dur": 0.25},
             {"pitch": 80, "start": 2, "dur": 0.25}]
    song = {"tempo": 120, "bars": 1, "tracks": [{"preset": "drums", "notes": notes,
                                                  "samples": {"36": str(kick), "75": str(clave)}}]}
    report = AS.render_song(song, tmp_path / "d.wav")
    audio = _read(tmp_path / "d.wav")
    beat = 24000
    assert np.abs(audio[:, :4000]).max() > 0.1 and np.abs(audio[:, beat:beat + 4000]).max() > 0.1
    assert np.abs(audio[:, 2 * beat:2 * beat + 4000]).max() < 1e-4  # строка 80 без сэмпла — тишина
    assert _centroid(audio[:, beat:beat + 4000]) > 4 * _centroid(audio[:, :4000])  # клавес выше бочки
    assert any("80" in w for w in report["tracks"][0]["warnings"])
    assert report["peak_db"] == pytest.approx(-1, abs=0.2)


@needs_pb
def test_open_hat_choked_by_closed(tmp_path):
    notes = [{"pitch": 46, "start": 0, "dur": 0.5}, {"pitch": 42, "start": 0.25, "dur": 0.1}]
    audio = AS.drums(AS._notes(notes, [], "t"), 1.0, 48000, 0.5, None, [])
    after = audio[:, int(0.125 * 48000) + 400 + 3500:int(0.125 * 48000) + 400 + 9000]
    assert np.abs(after).max() < 1e-3  # открытый хэт заглушен закрытым (закрытый сам затух за ~70 мс)


@needs_pb
def test_song_mix_automation_and_pan(tmp_path):
    kicks = [{"pitch": 38, "start": b / 2, "dur": 0.25} for b in range(16)]
    song = {"tempo": 120, "bars": 2, "tracks": [
        {"id": "sn", "preset": "drums", "pan": -1, "notes": kicks,
         "chain": [{"plugin": "builtin:LowpassFilter", "params": {"cutoff_frequency_hz": 300}}],
         "automation": [{"target": "fx:0", "param": "cutoff_frequency_hz",
                         "points": [{"beat": 0, "value": 300}, {"beat": 8, "value": 16000}]}]},
        {"id": "off", "preset": "drums", "mute": True, "notes": kicks}]}
    report = AS.render_song(song, tmp_path / "s.wav")
    audio = _read(tmp_path / "s.wav")
    assert [t["id"] for t in report["tracks"]] == ["sn"]
    assert np.abs(audio[1]).max() < 1e-4 < np.abs(audio[0]).max()  # панорама влево до упора
    first, last = audio[:, :48000], audio[:, 2 * 48000:3 * 48000]
    assert _high_share(last) > 3 * _high_share(first)  # срез фильтра открывается по точкам


@needs_pb
def test_broken_track_does_not_cancel_song(tmp_path):
    song = {"tempo": 120, "bars": 1, "tracks": [
        {"id": "ok", "preset": "drums", "notes": [{"pitch": 36, "start": 0}]},
        {"id": "bad", "plugin": "vst3:НетТакого", "notes": [{"pitch": 60, "start": 0}]}]}
    report = AS.render_song(song, tmp_path / "s.wav")
    assert report["tracks"][1]["peak_db"] is None and any("не сыграла" in w for w in report["warnings"])
    with pytest.raises(P.PluginError, match="не найден"):
        AS.render_song({**song, "tracks": song["tracks"][1:]}, tmp_path / "s.wav")


# --------------------------------------------------------------------------- работник и кэш экземпляров


class _FakePlugin:
    is_instrument = False

    def __init__(self, name: str) -> None:
        self.name = name
        self.raw_state = b"base"
        self.resets = 0

    def reset(self) -> None:
        self.resets += 1

    def process(self, x, sr, reset=False):
        return x


def test_instance_cache_locks_restores_and_evicts():
    loads: list[str] = []

    def loader(pid: str) -> _FakePlugin:
        loads.append(pid)
        return _FakePlugin(pid)

    cache = H.InstanceCache(budget_mb=50, loader=loader)
    cache._weights.update({"a": 25, "b": 25})
    first = cache.acquire("a")
    second = cache.acquire("a")  # первый занят — второй экземпляр
    assert first is not second and loads == ["a", "a"]
    first.plugin.raw_state = b"changed"
    cache.release(first)
    again = cache.acquire("a")
    assert again is first and first.plugin.raw_state == b"base" and first.plugin.resets == 1  # исходное состояние
    cache.release(again)
    cache.release(second)
    b = cache.acquire("b")  # бюджет 50: под «b» выгружается давно не нужный «a»
    assert b.plugin.name == "b" and cache.stats["evictions"] == 1
    snap = cache.snapshot()
    assert snap["used_mb"] <= 50 and {i["plugin"] for i in snap["instances"]} == {"a", "b"}


def test_instance_cache_waits_for_busy_instance_when_full():
    cache = H.InstanceCache(budget_mb=30, loader=_FakePlugin)
    cache._weights["a"] = 25
    held = cache.acquire("a")
    got: list = []
    worker = threading.Thread(target=lambda: got.append(cache.acquire("a", timeout=10)))
    worker.start()
    time.sleep(0.3)
    assert not got  # второй экземпляр не влезает — ждёт
    cache.release(held)
    worker.join(5)
    assert got and got[0] is held
    with pytest.raises(P.PluginError, match="заняты"):
        cache.acquire("a", timeout=0.2)


def test_juce_state_roundtrip_and_surge_activation():
    data = b'<patch><a_filter1_type type="0" value="0" deactivated="1" /><x deactivated="1"/></patch>\x00\x01'
    enc = H.juce_b64_encode(data)
    size, text = enc.split(".", 1)
    assert H.juce_b64_decode(int(size), text) == data
    state = b'<?xml version="1.0"?> <VST3PluginState><IComponent>' + enc.encode() + b"</IComponent></VST3PluginState>"
    fixed = H.patch_component_state(state, H._surge_activate)
    size2, text2 = fixed.split(b"<IComponent>")[1].split(b"</IComponent>")[0].decode().split(".", 1)
    inner = H.juce_b64_decode(int(size2), text2)
    assert b'deactivated="1"' not in inner and inner.count(b'deactivated="0"') == 2
    assert H.patch_component_state(state.replace(b"IComponent", b"Other"), H._surge_activate) is None


@needs_pb
def test_host_worker_runs_jobs_and_survives_timeout(tmp_path):
    host = H.Host()
    song = {"tempo": 120, "bars": 1, "tracks": [{"preset": "drums", "notes": [{"pitch": 36, "start": 0}]}]}
    res = host.submit({"op": "song", "song": song, "out": str(tmp_path / "a.wav")}, timeout=120)
    assert res["ok"] and (tmp_path / "a.wav").is_file()
    with pytest.raises(P.PluginError, match="остановлена"):
        host.submit({"op": "song", "song": {**song, "bars": 64}, "out": str(tmp_path / "b.wav")}, timeout=0.001)
    res = host.submit({"op": "song", "song": song, "out": str(tmp_path / "c.wav")}, timeout=120)
    assert res["ok"] and host.restarts == 2  # зависший работник убит, следующий поднят
    bad = host.submit({"op": "song", "song": {"tracks": []}, "out": str(tmp_path / "d.wav")}, timeout=60)
    assert not bad["ok"] and "дорожка" in bad["error"]
    assert host.stats(query=True)["alive"]


@needs_pb
def test_parallel_jobs_through_run_job(tmp_path):
    song = {"tempo": 120, "bars": 2, "tracks": [{"preset": "drums", "notes": [{"pitch": 38, "start": b} for b in range(8)]}]}
    out: list = []
    jobs = [threading.Thread(target=lambda k=k: out.append(P.run_job({"op": "song", "song": song,
                                                                      "out": str(tmp_path / f"{k}.wav")}, timeout=120)))
            for k in range(3)]
    [j.start() for j in jobs]
    [j.join(60) for j in jobs]
    assert len(out) == 3 and all(r["ok"] for r in out)


# --------------------------------------------------------------------------- настоящие VST3 (образ)


@pytest.mark.skipif(not ("Surge XT" in P.bundles() and P.available()), reason="Surge XT не установлен (Docker-образ)")
def test_surge_filter_works_and_automation_opens_it(tmp_path):
    base = {"tempo": 120, "bars": 2, "tracks": [{"preset": "surge-808", "notes": [{"pitch": 33, "start": 0, "dur": 8}]}]}
    auto = {**base, "tracks": [{**base["tracks"][0], "automation": [{"target": "instrument", "param": "a_filter_1_cutoff",
                                                                      "points": [[0, 100], [8, 6000]]}]}]}
    AS.render_song(auto, tmp_path / "a.wav")
    audio = _read(tmp_path / "a.wav")
    assert _centroid(audio[:, 3 * 48000:4 * 48000]) > 1.5 * _centroid(audio[:, :48000])


# --------------------------------------------------------------------------- MIDI


def test_midi_roundtrip_and_drums_channel():
    notes = [{"pitch": 60, "start": 0, "dur": 1, "vel": 100}, {"pitch": 64, "start": 0.5, "dur": 0.25, "vel": 70},
             {"pitch": 67, "start": 3.75, "dur": 0.25, "vel": 127}]
    data = M.write_midi(notes, 92, name="Пиано")
    parsed = M.read_midi(data)
    assert parsed["tempo"] == pytest.approx(92, abs=0.01) and parsed["ppq"] == M.PPQ_OUT
    (track,) = parsed["tracks"]
    assert track["name"] == "Пиано" and not track["drums"] and track["notes"] == notes
    drums = M.read_midi(M.write_midi([{"pitch": 36, "start": 0, "dur": 0.25}], 120, channel=9))
    assert drums["tracks"][0]["drums"] and drums["tracks"][0]["channel"] == 10


def test_midi_running_status_note_on_zero_and_errors():
    # SMF 1, две дорожки: темп отдельно; бегущий статус, note on с vel 0 вместо note off, sysex
    tempo = b"\x00\xff\x51\x03\x07\xa1\x20\x00\xff\x2f\x00"
    body = (b"\x00\xff\x03\x04Bass" b"\x00\xf0\x02\x01\xf7" b"\x00\x91\x24\x64" b"\x83\x60\x24\x00"
            b"\x00\x26\x50" b"\x81\x70\x26\x00" b"\x00\xff\x2f\x00")
    data = (b"MThd\x00\x00\x00\x06\x00\x01\x00\x02\x01\xe0" + b"MTrk" + len(tempo).to_bytes(4, "big") + tempo
            + b"MTrk" + len(body).to_bytes(4, "big") + body)
    parsed = M.read_midi(data)
    assert parsed["tempo"] == pytest.approx(120)
    (track,) = parsed["tracks"]
    assert track["name"] == "Bass" and track["channel"] == 2
    assert track["notes"] == [{"pitch": 36, "start": 0.0, "dur": 1.0, "vel": 100},
                              {"pitch": 38, "start": 1.0, "dur": 0.5, "vel": 80}]
    with pytest.raises(M.MidiError):
        M.read_midi(b"RIFF....")
    with pytest.raises(M.MidiError, match="нет нот"):
        M.read_midi(b"MThd\x00\x00\x00\x06\x00\x00\x00\x01\x01\xe0" + b"MTrk" + len(tempo).to_bytes(4, "big") + tempo)


# --------------------------------------------------------------------------- сервис: API и инструмент агента


def _ffmpeg_ok() -> bool:
    try:
        subprocess.run(["ffmpeg", "-version"], capture_output=True, check=True)
    except (FileNotFoundError, subprocess.CalledProcessError):
        return False
    return True


@needs_pb
@pytest.mark.skipif(not _ffmpeg_ok(), reason="нет ffmpeg")
def test_song_asset_preview_and_agent_tool(canvas, tmp_path):
    from app import audio_plugins_api as API
    from app.agent_tools import ToolContext, run_tool
    from app.montage_assets import assets_dir, probe_asset

    store, clip_id = canvas
    wav = _wav(assets_dir() / "kick-sample.wav", freq=55)
    kick = store.create_montage_asset(kind="audio", label="бочка", file_path=str(wav), original_filename=wav.name,
                                      mime_type="audio/wav", size_bytes=wav.stat().st_size, **probe_asset(wav))
    song = {"tempo": 100, "bars": 2, "tracks": [
        {"id": "dr", "name": "Барабаны", "preset": "drums", "samples": {"36": str(kick["id"])},
         "notes": [{"pitch": 36, "start": b, "dur": 0.25} for b in range(8)]},
        {"id": "hat", "name": "Хэт", "preset": "drums", "notes": [{"pitch": 42, "start": b + 0.5} for b in range(8)]}]}

    prev = API.preview_song(store, song, track="hat")
    assert prev["url"].startswith("/api/audio-plugins/preview/") and not prev["cached"]
    assert API.preview_song(store, song, track="hat")["cached"]
    with pytest.raises(P.PluginError, match="дорожки"):
        API.preview_song(store, song, track="нет")

    out = API.render_song(store, song)
    assert out["asset_id"] and out["duration"] == pytest.approx(4.8, abs=0.6)
    assert [t["id"] for t in out["report"]["tracks"]] == ["dr", "hat"]
    assert API.render_song(store, song)["cached"]

    ctx = ToolContext(store=store, clip_plan_id=clip_id)
    res, ok = run_tool(ctx, "render_song", {"song": song, "clip_id": clip_id, "at": 0.5})
    assert ok, res
    layer = next(l for l in store.get_clip_plan(clip_id)["render_settings"]["layers"] if l["id"] == res["layer"])
    assert layer["props"]["vst"]["song"]["tracks"][0]["samples"] == {"36": str(kick["id"])}
    assert layer["props"]["role"] == "music" and layer["start"] == 0.5

    song2 = {**song, "tempo": 120}
    res2, ok = run_tool(ctx, "render_song", {"song": song2, "clip_id": clip_id, "layer": res["layer"]})
    assert ok, res2
    layer = next(l for l in store.get_clip_plan(clip_id)["render_settings"]["layers"] if l["id"] == res["layer"])
    assert layer["props"]["vst"]["song"]["tempo"] == 120 and layer["props"]["asset_id"] == str(res2["asset_id"])

    exported = API.midi_export({"notes": song["tracks"][0]["notes"], "tempo": 100, "name": "Барабаны", "drums": True})
    import base64

    parsed = M.read_midi(base64.b64decode(exported["data"]))
    assert exported["name"].endswith(".mid") and parsed["tracks"][0]["drums"] and len(parsed["tracks"][0]["notes"]) == 8
