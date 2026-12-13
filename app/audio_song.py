"""«Музыка»: инструмент на нотах и песня из нескольких дорожек → один звук (docs/audio-plugins.md, этап 2).

Считается там же, где плагины (модуль VST, процесс-работник app/audio_plugin_host.py); сервис только проверяет
песню (:func:`normalize_song`) и хранит её в ``props.vst.song`` слоя, чтобы открыть снова.

Песня::

    {"tempo": 92, "bars": 8,                      # 4/4; bars — длина песни, она же длина петли в редакторе
     "tracks": [{"id": "t1", "name": "Пиано",
                 "preset": "dexed-epiano" | null,  # пресет инструмента или
                 "plugin": "vst3:Dexed" | null,    #   VST3-инструмент (builtin:Drums — драм-машина)
                 "params": {ручка: значение},      # поверх пресета
                 "chain": [шаг цепочки эффектов],  # как у слоя-звука (normalize_chain)
                 "volume": 1.0, "pan": 0.0, "mute": false, "solo": false,
                 "notes": [{"pitch", "start", "dur", "vel"}],          # доли, четверть = 1
                 "automation": [{"target": "instrument" | "fx:0", "param": "a_filter_1_cutoff",
                                 "points": [{"beat": 0, "value": 200}, {"beat": 16, "value": 2400}]}],
                 "samples": {"36": "<путь/ссылка на звук>"}}]}  # барабаны: свой звук на строку

Дорожка → звук инструмента (пресет: его ручки, затем свои; арпеджио пресета раскладывает аккорды) → обработка
пресета → пик к −6 dBFS (громкость дорожек сравнима, что бы ни выдавал плагин) → цепочка эффектов → громкость и
панорама → сумма. Мастер: мягкий компрессор и пик к −1 dBFS. Автоматизация — линейно между точками, ручка
ставится каждые 10 мс (обработка блоками; у плагинов с задержкой — lookahead-лимитеры — звук этого шага сдвинется
на их задержку).
"""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any

from app import audio_plugins as P
from app.audio_plugin_presets import BUILTINS, DRUM_SYNTH, INSTRUMENT_PRESETS

SAMPLE_RATE = P.SAMPLE_RATE
MAX_TRACKS = 16
MAX_SONG_NOTES = 8000
MAX_LANES = 16
MAX_POINTS = 256
MAX_BARS = 64
MAX_SAMPLE_SEC = 4.0
BLOCK = 480  # 10 мс при 48 кГц: шаг автоматизации
TRACK_PEAK = 10 ** (-6 / 20)
MASTER_PEAK = 10 ** (-1 / 20)
SONG_JSON_LIMIT = 400_000


# --------------------------------------------------------------------------- проверка


def _num(value: Any, lo: float, hi: float, default: float) -> float:
    number = P._finite(value)
    return default if number is None else min(hi, max(lo, number))


def _notes(raw: Any, problems: list[str], where: str) -> list[dict]:
    if raw in (None, ""):
        return []
    if not isinstance(raw, list):
        problems.append(f"{where}.notes: список нот")
        return []
    out, bad = [], 0
    for note in raw[:P.MAX_NOTES]:
        if not isinstance(note, dict):
            bad += 1
            continue
        pitch, start, dur = P._finite(note.get("pitch")), P._finite(note.get("start")), P._finite(note.get("dur", 1))
        vel = P._finite(note.get("vel", 100))
        if pitch is None or start is None or dur is None or not 0 <= pitch <= 127 or start < 0 or dur <= 0:
            bad += 1
            continue
        out.append({"pitch": int(round(pitch)), "start": round(float(start), 4),
                    "dur": round(max(1 / 64, float(dur)), 4),
                    "vel": int(min(127, max(1, round(vel if vel is not None else 100))))})
    if bad:
        problems.append(f"{where}: нот с ошибкой — {bad} (pitch 0…127, start ≥ 0, dur > 0), отброшены")
    if len(raw) > P.MAX_NOTES:
        problems.append(f"{where}: нот больше {P.MAX_NOTES} — лишние отброшены")
    out.sort(key=lambda n: (n["start"], n["pitch"]))
    return out


def _lanes(raw: Any, chain_len: int, problems: list[str], where: str) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out = []
    for i, lane in enumerate(raw[:MAX_LANES]):
        if not isinstance(lane, dict):
            continue
        target = str(lane.get("target") or "instrument").strip()
        param = str(lane.get("param") or "").strip()
        if target != "instrument":
            idx = target[3:] if target.startswith("fx:") else ""
            if not idx.isdigit() or int(idx) >= chain_len:
                problems.append(f"{where}.automation {i + 1}: цель «{target}» — instrument или fx:<номер шага>")
                continue
        if not param or len(param) > 80:
            problems.append(f"{where}.automation {i + 1}: нужна ручка (param)")
            continue
        points = []
        for pt in (lane.get("points") or [])[:MAX_POINTS] if isinstance(lane.get("points"), list) else []:
            if isinstance(pt, (list, tuple)) and len(pt) == 2:
                pt = {"beat": pt[0], "value": pt[1]}
            if not isinstance(pt, dict):
                continue
            beat, value = P._finite(pt.get("beat")), P._finite(pt.get("value"))
            if beat is not None and value is not None and beat >= 0:
                points.append({"beat": round(beat, 4), "value": round(value, 6)})
        if not points:
            continue
        points.sort(key=lambda p: p["beat"])
        out.append({"target": target, "param": param, "points": points})
    return out


def normalize_song(raw: Any, problems: list[str] | None = None) -> dict:
    """Песня из запроса/слоя → чистый вид (лишнее отброшено с пометкой в ``problems``). Без дорожек — PluginError."""
    problems = problems if problems is not None else []
    if not isinstance(raw, dict):
        raise P.PluginError("song: нужен объект {tempo, bars, tracks: [...]}")
    song = {"tempo": round(_num(raw.get("tempo"), 30, 300, 120), 3),
            "bars": int(_num(raw.get("bars"), 1, MAX_BARS, 4)), "tracks": []}
    tracks = raw.get("tracks")
    if not isinstance(tracks, list) or not tracks:
        raise P.PluginError("song.tracks: хотя бы одна дорожка {preset | plugin, notes}")
    if len(tracks) > MAX_TRACKS:
        problems.append(f"дорожек больше {MAX_TRACKS} — лишние отброшены")
    seen: set[str] = set()
    total = 0
    for i, src in enumerate(tracks[:MAX_TRACKS]):
        where = f"дорожка {i + 1}"
        if not isinstance(src, dict):
            problems.append(f"{where}: нужен объект")
            continue
        tid = str(src.get("id") or "").strip()[:40] or f"t{i + 1}"
        while tid in seen:
            tid += "_"
        seen.add(tid)
        track: dict = {"id": tid, "name": str(src.get("name") or "").strip()[:60] or f"Дорожка {i + 1}"}
        preset = str(src.get("preset") or "").strip()
        plugin = str(src.get("plugin") or "").strip()
        if preset:
            if preset not in INSTRUMENT_PRESETS:
                problems.append(f"{where}: пресета «{preset}» нет — дорожка пропущена")
                continue
            track["preset"] = preset
        elif plugin:
            try:
                P.parse_id(plugin)
            except P.PluginError as exc:
                problems.append(f"{where}: {exc}")
                continue
            track["plugin"] = plugin
        else:
            problems.append(f"{where}: нужен preset или plugin — дорожка пропущена")
            continue
        params = P._clean_params(src.get("params"), problems, where)
        if params:
            track["params"] = params
        chain = P.normalize_chain(src.get("chain"), problems)
        if chain:
            track["chain"] = chain
        track["volume"] = round(_num(src.get("volume"), 0, 2, 1), 3)
        track["pan"] = round(_num(src.get("pan"), -1, 1, 0), 3)
        for flag in ("mute", "solo"):
            if src.get(flag) is True:
                track[flag] = True
        notes = _notes(src.get("notes"), problems, where)
        if total + len(notes) > MAX_SONG_NOTES:
            notes = notes[:max(0, MAX_SONG_NOTES - total)]
            problems.append(f"{where}: в песне больше {MAX_SONG_NOTES} нот — лишние отброшены")
        total += len(notes)
        track["notes"] = notes
        lanes = _lanes(src.get("automation"), len(chain), problems, where)
        if lanes:
            track["automation"] = lanes
        samples = src.get("samples")
        if isinstance(samples, dict) and samples:
            clean = {}
            for key, ref in list(samples.items())[:48]:
                pitch = P._finite(key)
                if pitch is None or not 0 <= pitch <= 127 or not isinstance(ref, (str, int)) or isinstance(ref, bool):
                    problems.append(f"{where}.samples.{key}: нужна нота 0…127 → звук")
                    continue
                text = str(ref).strip()
                if text and len(text) <= 400:
                    clean[str(int(pitch))] = text
            if clean:
                track["samples"] = clean
        song["tracks"].append(track)
    if not song["tracks"]:
        raise P.PluginError("в песне ни одной годной дорожки: " + "; ".join(problems[:4]))
    return song


def audible_tracks(song: dict, only: str | None = None) -> list[dict]:
    """Какие дорожки звучат: одна (``only``), иначе соло, иначе все без mute."""
    if only:
        return [t for t in song["tracks"] if t["id"] == only]
    solo = [t for t in song["tracks"] if t.get("solo")]
    return solo or [t for t in song["tracks"] if not t.get("mute")]


# --------------------------------------------------------------------------- ноты: арпеджио, события


def arpeggiate(notes: list[dict], arp: dict, length: float) -> list[dict]:
    """Зажатые ноты → арпеджио: шаг ``rate`` долей, вверх/вниз/туда-обратно на ``octaves`` октав. Смена аккорда —
    рисунок с начала."""
    rate = max(1 / 16, float(arp.get("rate", 0.25)))
    gate = min(1.0, max(0.1, float(arp.get("gate", 0.7))))
    octaves = int(min(4, max(1, arp.get("octaves", 1))))
    mode = str(arp.get("mode", "up"))
    out: list[dict] = []
    prev: list[int] | None = None
    k = 0
    for s in range(int(math.ceil(length / rate))):
        t = s * rate
        held = [n for n in notes if n["start"] <= t + 1e-6 and t < n["start"] + n["dur"] - 1e-6]
        pitches = sorted({n["pitch"] for n in held})
        if not pitches:
            prev = None
            continue
        if pitches != prev:
            prev, k = pitches, 0
        seq = [p + 12 * o for o in range(octaves) for p in pitches if p + 12 * o <= 127]
        if mode == "down":
            seq = seq[::-1]
        elif mode == "updown" and len(seq) > 2:
            seq = seq + seq[-2:0:-1]
        out.append({"pitch": seq[k % len(seq)], "start": t, "dur": rate * gate, "vel": max(n["vel"] for n in held)})
        k += 1
        if len(out) >= P.MAX_NOTES:
            break
    return out


def midi_events(notes: list[dict], length: float, beat_sec: float) -> list[tuple[float, bytes]]:
    events: list[tuple[float, int, bytes]] = []
    for n in notes:
        on, off = n["start"] * beat_sec, min(length, n["start"] + n["dur"]) * beat_sec
        events.append((on, 1, bytes([0x90, n["pitch"], n["vel"]])))
        events.append((max(on + 0.005, off - 0.002), 0, bytes([0x80, n["pitch"], 0])))
    events.sort(key=lambda e: (e[0], e[1]))
    return [(at, msg) for at, _, msg in events]


# --------------------------------------------------------------------------- барабаны


def _load_sample(path: str, sample_rate: int) -> Any:
    from pedalboard.io import AudioFile

    with AudioFile(str(path)).resampled_to(sample_rate) as f:
        frames = min(f.frames, int(MAX_SAMPLE_SEC * sample_rate))
        return P._stereo(f.read(frames))


def _synth_hit(pitch: int, sample_rate: int, rng: Any) -> Any:
    """Удар драм-машины синтезом (808-стиль): 35/36 бочка, 38/40 малый, 39 хлопок, 42/44 хэт, 46 открытый."""
    import numpy as np

    def env(n: int, decay: float) -> Any:
        return np.exp(-np.arange(n) / (decay * sample_rate)).astype(np.float32)

    if pitch in (35, 36):
        n = int(0.45 * sample_rate)
        t = np.arange(n) / sample_rate
        freq = 45 + 110 * np.exp(-t / 0.035)
        body = np.sin(2 * np.pi * np.cumsum(freq) / sample_rate) * env(n, 0.16)
        click = rng.standard_normal(n) * env(n, 0.002) * 0.3
        return np.tanh(1.8 * (body + click)) * 0.9
    if pitch in (38, 40):
        n = int(0.25 * sample_rate)
        t = np.arange(n) / sample_rate
        noise = np.diff(rng.standard_normal(n + 1)) * 0.35 * env(n, 0.06)
        tone = np.sin(2 * np.pi * 185 * t) * env(n, 0.04) * 0.6
        return (noise + tone) * 0.8
    if pitch == 39:
        n = int(0.3 * sample_rate)
        noise = np.diff(rng.standard_normal(n + 1)) * 0.3
        shape = np.zeros(n, dtype=np.float32)
        for k, at in enumerate((0, 0.011, 0.022)):
            i = int(at * sample_rate)
            shape[i:] += env(n - i, 0.008 if k < 2 else 0.08)
        return noise * shape * 0.8
    if pitch in (42, 44, 46):
        n = int((0.35 if pitch == 46 else 0.07) * sample_rate)
        noise = np.diff(np.diff(rng.standard_normal(n + 2))) * 0.18
        return noise * env(n, 0.12 if pitch == 46 else 0.018)
    return np.zeros(1, dtype=np.float32)


def drums(notes: list[dict], seconds: float, sample_rate: int, beat_sec: float, samples: dict | None,
          warnings: list[str]) -> Any:
    """Драм-машина: у строки свой сэмпл (путь к файлу) — играет он, иначе синтез. Закрытый хэт глушит открытый."""
    import numpy as np

    rng = np.random.default_rng(7)
    size = int(seconds * sample_rate) + 1
    out = np.zeros((2, size), dtype=np.float32)
    open_hat = np.zeros((2, size), dtype=np.float32)
    sounds: dict[int, Any] = {}
    for key, path in (samples or {}).items():
        try:
            sounds[int(key)] = _load_sample(path, sample_rate)
        except Exception as exc:  # noqa: BLE001 - битый файл → синтез, с пометкой
            warnings.append(f"сэмпл ноты {key} не читается ({str(exc)[:80]}) — играет синтез")
    silent: set[int] = set()
    closed_at: list[int] = []
    for note in notes:
        pitch = note["pitch"]
        if pitch not in sounds and pitch not in DRUM_SYNTH:
            silent.add(pitch)
            continue
        if pitch not in sounds:
            sounds[pitch] = P._stereo(_synth_hit(pitch, sample_rate, rng).astype(np.float32))
        sound = sounds[pitch] * (note["vel"] / 127.0)
        i = int(round(note["start"] * beat_sec * sample_rate))
        if i >= size:
            continue
        j = min(size, i + sound.shape[1])
        (open_hat if pitch == 46 else out)[:, i:j] += sound[:, :j - i]
        if pitch in (42, 44):
            closed_at.append(i)
    if silent:
        warnings.append(f"ноты {', '.join(map(str, sorted(silent)))}: у строк нет ни синтеза, ни своего сэмпла — тишина")
    fade = int(0.008 * sample_rate)
    opens = sorted(int(round(n["start"] * beat_sec * sample_rate)) for n in notes if n["pitch"] == 46)
    for i in sorted(closed_at):
        k = min(size, i + fade)
        open_hat[:, i:k] *= np.linspace(1, 0, k - i, dtype=np.float32)
        nxt = min([o for o in opens if o >= k] or [size])
        open_hat[:, k:nxt] = 0
    return out + open_hat


# --------------------------------------------------------------------------- автоматизация и обработка блоками


def _interp(points: list[dict], beat: float) -> float:
    if beat <= points[0]["beat"]:
        return points[0]["value"]
    for a, b in zip(points, points[1:]):
        if beat <= b["beat"]:
            span = b["beat"] - a["beat"]
            return b["value"] if span <= 0 else a["value"] + (b["value"] - a["value"]) * (beat - a["beat"]) / span
    return points[-1]["value"]


class _Setter:
    """Ручка под автоматизацией. Вид ручки выясняется один раз (а не на каждом блоке, как в _set_param: список
    значений у ручек Surge — 1000 строк): число — ставится с пределами ручки, ручка со значениями-строками («250.0 ms»)
    — ближайшим значением, встроенная обработка — атрибутом с пределами из BUILTINS. Повтор значения не шлётся."""

    def __init__(self, proc: Any, plugin_id: str, lane: dict, warnings: list[str], where: str) -> None:
        self.proc, self.lane, self.warnings, self.where = proc, lane, warnings, where
        self.name = lane["param"]
        self.last: float | None = None
        self.limits: tuple[float, float] | None = None
        self.options: list[tuple[float, str]] = []
        kind, name, _ = P.parse_id(plugin_id)
        if kind != "vst3":
            lo_hi = BUILTINS.get(name, {}).get("params", {}).get(self.name)
            self.limits = (float(lo_hi[0]), float(lo_hi[1])) if lo_hi else None
            return
        if self.name not in proc.parameters:
            return
        prm = proc.parameters[self.name]
        try:
            current = getattr(proc, self.name)
            values = [str(v) for v in (prm.valid_values or [])]
        except Exception:  # noqa: BLE001
            return
        if isinstance(current, bool) or P._is_switch(current, values):
            return  # выключатель во времени не двигается
        if isinstance(current, (int, float)):
            lo, hi = (list(prm.range) + [None, None])[:2]
            self.limits = (float(lo) if lo is not None else -math.inf, float(hi) if hi is not None else math.inf)
            return
        self.options = sorted((n, o) for o, n in ((o, P._text_number(o)) for o in values) if n is not None)

    def valid(self) -> bool:
        return self.limits is not None or bool(self.options)

    def apply(self, beat: float) -> None:
        value = _interp(self.lane["points"], beat)
        if self.last is not None and abs(value - self.last) <= 1e-6 * max(1.0, abs(value)):
            return
        self.last = value
        try:
            if self.limits is not None:
                setattr(self.proc, self.name, min(self.limits[1], max(self.limits[0], value)))
            else:
                import bisect

                k = bisect.bisect_left(self.options, (value, ""))
                near = min(self.options[max(0, k - 1):k + 1], key=lambda o: abs(o[0] - value))
                setattr(self.proc, self.name, near[1])
        except Exception as exc:  # noqa: BLE001 - одна ручка не должна ронять дорожку
            self.limits, self.options = None, []
            self.warnings.append(f"{self.where}: «{self.name}» не двигается ({str(exc)[:100]}) — автоматизация снята")


def _setters(proc: Any, plugin_id: str, lanes: list[dict], warnings: list[str], where: str) -> list[_Setter]:
    out = []
    for lane in lanes:
        setter = _Setter(proc, plugin_id, lane, warnings, where)
        if setter.valid():
            out.append(setter)
        else:
            warnings.append(f"{where}: у {plugin_id} нет числовой ручки «{lane['param']}» — автоматизация пропущена")
    return out


def _play_blocks(synth: Any, events: list[tuple[float, bytes]], seconds: float, sample_rate: int, beat_sec: float,
                 setters: list[_Setter]) -> Any:
    import numpy as np

    total = int(seconds * sample_rate)
    out = np.zeros((2, total), dtype=np.float32)
    e = 0
    for i in range(0, total, BLOCK):
        n = min(BLOCK, total - i)
        t0, t1 = i / sample_rate, (i + n) / sample_rate
        for s in setters:
            s.apply(t0 / beat_sec)
        block = []
        while e < len(events) and events[e][0] < t1:
            block.append((events[e][1], max(0.0, events[e][0] - t0)))
            e += 1
        chunk = P._stereo(synth(block, duration=n / sample_rate, sample_rate=sample_rate, num_channels=2,
                                reset=False))
        out[:, i:i + min(n, chunk.shape[1])] = chunk[:, :n]
    return out


def _process_blocks(proc: Any, audio: Any, sample_rate: int, beat_sec: float, setters: list[_Setter]) -> Any:
    import numpy as np

    out = np.zeros_like(audio)
    for i in range(0, audio.shape[1], BLOCK):
        chunk = audio[:, i:i + BLOCK]
        for s in setters:
            s.apply(i / sample_rate / beat_sec)
        try:
            res = proc.process(chunk, sample_rate, reset=False)
        except Exception:  # noqa: BLE001 - моно-плагин на стерео: середина на оба канала
            res = proc.process(chunk.mean(axis=0, keepdims=True), sample_rate, reset=False)
        res = P._stereo(res)
        out[:, i:i + min(chunk.shape[1], res.shape[1])] = res[:, :chunk.shape[1]]
    return out


# --------------------------------------------------------------------------- инструмент на нотах


def play(inst: dict, notes: list[dict], seconds: float, sample_rate: int, beat_sec: float, length: float,
         warnings: list[str], used: list[str], lease: Any, *, lanes: list[dict] | None = None,
         samples: dict | None = None) -> Any:
    """Ноты на инструменте (``resolve_instrument``) → стерео ``seconds`` секунд, без обработки пресета."""
    kind, name, _ = P.parse_id(inst["plugin"])
    if kind == "builtin" and name == "Drums":
        if lanes:
            warnings.append("у драм-машины нет ручек — автоматизация инструмента пропущена")
        used.append("builtin:Drums")
        return drums(notes, seconds, sample_rate, beat_sec, samples, warnings)
    if kind == "builtin":
        raise P.PluginError(f"{inst['plugin']} — эффект, не инструмент")
    from app.audio_plugin_host import warm

    synth = lease.vst(inst["plugin"])
    if not getattr(synth, "is_instrument", False):
        raise P.PluginError(f"{inst['plugin']} — эффект, не инструмент")
    params = dict(inst["params"])
    if "program" in params:  # программа грузит голос целиком — до остальных ручек, с прогревом, в главном потоке
        program = params.pop("program")

        def set_program() -> None:
            P._set_param(synth, "program", program, warnings, "инструмент")
            warm(synth, 0.1)

        lease.on_main(set_program)
    for key, value in params.items():
        P._set_param(synth, key, value, warnings, "инструмент")
    setters = _setters(synth, inst["plugin"], lanes or [], warnings, "автоматизация")
    for s in setters:
        s.apply(0.0)
    warm(synth)
    events = midi_events(notes, length, beat_sec)
    used.append(inst["plugin"])
    if setters:
        return _play_blocks(synth, events, seconds, sample_rate, beat_sec, setters)
    return P._stereo(synth([(msg, at) for at, msg in events], duration=seconds, sample_rate=sample_rate,
                           num_channels=2, reset=False))


def _apply_chain(audio: Any, chain: list[dict], lanes: list[dict], sample_rate: int, beat_sec: float,
                 warnings: list[str], used: list[str], lease: Any) -> Any:
    """Цепочка эффектов дорожки; шаг с автоматизацией (fx:<номер>) идёт блоками."""
    for i, item in enumerate(chain):
        mine = [lane for lane in lanes if lane["target"] == f"fx:{i}"]
        if item.get("bypass"):
            continue
        if item.get("preset") or not mine:
            if mine:
                warnings.append(f"эффект {i + 1}: пресет голоса не автоматизируется — точки пропущены")
            steps, _ = P.expand_chain([item])
            audio = P._apply_steps(audio, steps, sample_rate, warnings, used, lease)
            continue
        where = f"эффект {i + 1}"
        before = len(used)
        procs = P._build(item, warnings, used, where, lease)
        dry = audio
        if used[before:] != [item["plugin"]] or len(procs) != 1:
            warnings.append(f"{where}: плагина нет, взята замена — автоматизация пропущена")
            for proc in procs:
                audio = P._process(proc, audio, sample_rate)
        else:
            setters = _setters(procs[0], item["plugin"], mine, warnings, where)
            audio = _process_blocks(procs[0], audio, sample_rate, beat_sec, setters)
        mix = item.get("mix")
        if mix is not None and mix < 1:
            n = min(audio.shape[1], dry.shape[1])
            audio = dry[:, :n] * (1 - mix) + audio[:, :n] * mix
    return audio


def render_track(track: dict, song: dict, sample_rate: int, lease: Any) -> tuple[Any, dict]:
    """Дорожка → стерео (длина песни + хвост) и отчёт {plugins, warnings, peak_db}."""
    import numpy as np

    warnings: list[str] = []
    used: list[str] = []
    inst = P.resolve_instrument(track.get("preset"), track.get("plugin"), track.get("params"))
    beat_sec = 60.0 / song["tempo"]
    length = song["bars"] * 4.0
    notes = [n for n in track["notes"] if n["start"] < length]
    if inst.get("arp"):
        notes = arpeggiate(notes, inst["arp"], length)
    chain = track.get("chain") or []
    _, chain_tail = P.expand_chain(chain)
    tail = min(P.MAX_TAIL_SEC, inst["tail"] + max(chain_tail, 1.5 if chain else 0.0))
    seconds = length * beat_sec + tail
    lanes = track.get("automation") or []
    audio = play(inst, notes, seconds, sample_rate, beat_sec, length, warnings, used, lease,
                 lanes=[lane for lane in lanes if lane["target"] == "instrument"], samples=track.get("samples"))
    if inst["post"]:
        audio = P._apply_steps(audio, inst["post"], sample_rate, warnings, used, lease)
    peak = float(np.abs(audio).max()) if audio.size else 0.0
    if peak > 1e-6:
        audio = audio * (TRACK_PEAK / peak)
    else:
        warnings.append("тишина: инструмент не издал звука")
    audio = _apply_chain(audio, chain, lanes, sample_rate, beat_sec, warnings, used, lease)
    pan = float(track.get("pan", 0.0))
    gains = np.array([[min(1.0, 1.0 - pan)], [min(1.0, 1.0 + pan)]], dtype=np.float32) * float(track["volume"])
    audio = (audio * gains).astype(np.float32)
    out_peak = float(np.abs(audio).max()) if audio.size else 0.0
    return audio, {"id": track["id"], "name": track["name"], "plugins": used, "warnings": warnings,
                   "notes": len(notes), "peak_db": round(20 * math.log10(out_peak), 1) if out_peak > 1e-9 else None}


def render_song(song: Any, out_path: str | Path, *, only: str | None = None, sample_rate: int = SAMPLE_RATE) -> dict:
    """Песня → WAV ``out_path``: дорожки по очереди (экземпляры плагинов из кэша работника), сумма, мастер."""
    import numpy as np

    problems: list[str] = []
    song = normalize_song(song, problems)
    tracks = [t for t in audible_tracks(song, only) if t["notes"]]
    if not tracks:
        raise P.PluginError("нечего играть: у звучащих дорожек нет нот" if not only else f"дорожки {only} нет или в ней нет нот")
    beat_sec = 60.0 / song["tempo"]
    min_len = int(song["bars"] * 4 * beat_sec * sample_rate)
    started = time.time()
    mix = np.zeros((2, min_len), dtype=np.float32)
    reports = []
    warnings = list(problems)
    for track in tracks:
        try:
            with P.Lease() as lease:
                audio, report = render_track(track, song, sample_rate, lease)
        except P.PluginError as exc:  # одна сломанная дорожка не отменяет песню — пометка и тишина на её месте
            if len(tracks) == 1:
                raise
            warnings.append(f"дорожка «{track['name']}» не сыграла: {exc}")
            reports.append({"id": track["id"], "name": track["name"], "plugins": [], "warnings": [str(exc)],
                            "notes": len(track["notes"]), "peak_db": None})
            continue
        if audio.shape[1] > mix.shape[1]:
            mix = np.pad(mix, ((0, 0), (0, audio.shape[1] - mix.shape[1])))
        mix[:, :audio.shape[1]] += audio
        reports.append(report)
    if all(r["peak_db"] is None for r in reports) and any(r["plugins"] == [] for r in reports):
        raise P.PluginError("ни одна дорожка не сыграла: " + "; ".join(warnings[-3:]))
    peak = float(np.abs(mix).max()) if mix.size else 0.0
    if peak > 1e-6:
        import pedalboard as pb

        mix = mix * (10 ** (-3 / 20) / peak)
        mix = pb.Compressor(threshold_db=-14, ratio=2.0, attack_ms=15, release_ms=150)(mix, sample_rate)
        peak = float(np.abs(mix).max())
        mix = mix * (MASTER_PEAK / peak) if peak > 1e-6 else mix
    else:
        warnings.append("тишина: ни одна дорожка не издала звука")
    report = P._finish(mix, sample_rate, min_len, Path(out_path), target_peak=None, trim_tail=True)
    return {**report, "tracks": reports, "warnings": warnings, "tempo": song["tempo"], "beats": song["bars"] * 4,
            "plugins": sorted({p for r in reports for p in r["plugins"]}), "seconds": round(time.time() - started, 2)}
