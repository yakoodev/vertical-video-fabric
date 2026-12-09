"""Мем-серия 14 «Меня тупят» — субтитры (Клод жёлтым, юзер голубым), обложка «МЕНЯ ТУПЯТ», плашки времени
(«НОЧЬ», «УТРО», «ЧЕРЕЗ ДЕНЬ»), звук (только записи пака freesound и kenney-impact), музыка с приседанием и паузами,
проверки сцены (проникновения мешей по всем кадрам, зона кадра, текст не на лицах) и выпуск ролика.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import meme3d_ep6_anim as A6  # noqa: E402
import meme3d_ep8_anim as A8  # noqa: E402
import meme3d_ep9_anim as A9  # noqa: E402
import meme3d_ep14 as E  # noqa: E402
import meme3d_ep14_anim as A  # noqa: E402
import meme3d_pilot as P1  # noqa: E402

FPS = A.FPS
DUR = A.DUR
SH = A.SH
AT, END = E.AT, E.END
TOP_CARD = "Будни Клода"
USER_COLOR = A8.USER_COLOR

# --------------------------------------------------------------------------- субтитры и надписи


def _aligned(ln: dict) -> list[dict] | None:
    """Слова строки на время Whisper, когда токен сценария — несколько произнесённых слов («2+2?» = «два плюс два»)."""
    toks = [w for w in ln["text"].replace("—", " ").split() if any(ch.isalnum() for ch in w)]
    heard = [w for w in ln["heard"] if any(ch.isalnum() for ch in w["w"])]
    need = [max(1, len(_tokens(t))) for t in toks]
    if not heard or sum(need) != len(heard):
        return None
    out, i = [], 0
    for tok, n in zip(toks, need):
        out.append({"t0": heard[i]["t0"], "t1": heard[i + n - 1]["t1"], "w": tok})
        i += n
    return out


def caption_words(lines: list[dict]) -> list[dict]:
    out = []
    for ln in sorted(lines, key=lambda ln: ln["start"]):
        ws = _aligned(ln) or P1.caption_words([ln])
        if ln["user"]:
            ws = [{**w, "s": "B"} for w in ws]
        out += ws
    return out


CHIPS = [("night1", "НОЧЬ", SH["n_wide"][0], SH["n_door"][0] + 0.3), ("morning", "УТРО", SH["u_ask"][0], SH["u_ask"][0] + 1.4),
         ("day", "ЧЕРЕЗ ДЕНЬ", SH["stage_in"][0], SH["fable_cu"][0]), ("night2", "НОЧЬ", SH["n2_creep"][0], SH["n2_creep"][0] + 1.3)]


def caption_layers() -> list[dict]:
    cover_end = SH["cover"][1]
    chip = {"font": "Montserrat", "weight": 900, "size": 58, "color": "#2b1810", "align": "center", "uppercase": True,
            "bg": {"color": "#f6e6cf", "opacity": 1, "radius": 16, "padX": 32, "padY": 14}, "stroke": {"color": "#f6e6cf", "width": 0}}
    out = [
        {"id": "hook", "type": "text", "start": 0.0, "end": cover_end, "x": 0.5, "y": 0.145,
         "props": {"text": E.HOOK, "font": "Montserrat", "weight": 900, "size": 122, "color": "#fff6e8", "align": "center", "uppercase": True,
                   "lineHeight": 1.0, "stroke": {"color": "#2b1810", "width": 16},
                   "bg": {"color": "#d8342c", "opacity": 1, "radius": 36, "padX": 42, "padY": 24}}},
        {"id": "top", "type": "text", "start": cover_end, "end": SH["n_wide"][0], "x": 0.5, "y": 0.10,
         "props": {"text": TOP_CARD, "font": "Montserrat", "weight": 800, "size": 46, "color": "#2b1810", "align": "center",
                   "bg": {"color": "#f6e6cf", "opacity": 1, "radius": 14, "padX": 30, "padY": 14}, "stroke": {"color": "#f6e6cf", "width": 0}},
         "out": {"type": "fade", "duration": 0.2}},
    ]
    for cid, text, a, b in CHIPS:
        out.append({"id": f"chip_{cid}", "type": "text", "start": round(a, 3), "end": round(b, 3), "x": 0.5, "y": 0.105,
                    "props": {"text": text, **chip}, "out": {"type": "fade", "duration": 0.15}})
    out.append({"id": "caps", "type": "captions", "start": 0.0, "end": DUR, "x": 0.5, "y": 0.80,
                "props": {"style": "hormozi", "size": 78, "activeColor": "#FFD23F", "uppercase": True, "maxWords": 1, "maxLines": 1,
                          "stroke": {"color": "#2b1810", "width": 11}, "speakerColors": [{"s": "B", "color": USER_COLOR}]}})
    return out


def overlay_share() -> dict:
    """Доля кадра под плашками (крючок, шапка, плашки времени) — потолок 40%."""
    from PIL import ImageFont

    font = ROOT / "vendor" / "fonts" / "Montserrat-Black.ttf"
    out = {}
    for ly in caption_layers():
        if ly["type"] != "text":
            continue
        p = ly["props"]
        f = ImageFont.truetype(str(font), int(p["size"]))
        x0, y0, x1, y1 = f.getbbox(p["text"].upper() if p.get("uppercase") else p["text"])
        bg = p.get("bg") or {}
        w = x1 - x0 + 2 * bg.get("padX", 0) + 2 * (p.get("stroke") or {}).get("width", 0)
        h = y1 - y0 + 2 * bg.get("padY", 0) + 2 * (p.get("stroke") or {}).get("width", 0)
        out[ly["id"]] = {"share": round(w * h / (1080 * 1920), 3), "w_px": int(w), "fits": bool(w <= 1080 * 0.94)}
    return out


def captions(video: Path, words: list[dict], out: Path, work: Path) -> None:
    from app.motion_render_comp import build_compositor_args, write_comp

    comp = write_comp(work / "comp.json", width=1080, height=1920, fps=FPS, duration=DUR, layers=caption_layers(), camera=[], words=words)
    (work / "assets.json").write_text("{}", "utf-8")
    proc = subprocess.run(
        build_compositor_args(comp, work / "assets.json", input_path=video, output_path=out),
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, stdin=subprocess.DEVNULL,
    )
    if proc.returncode != 0 or not out.is_file():
        raise RuntimeError(f"субтитры: {proc.stderr.strip()[-1200:]}")


# --------------------------------------------------------------------------- звук

SCRATCH = round(SH["u_shock"][0] - 0.1, 3)
# Где играет музыка (с краями-затуханиями): вечер, утро до скретча, пост и сцена; ночью — тишина и «тревога».
MUSIC_ON = [(0.0, E.NIGHT1[0]), (E.MORNING, SCRATCH), (SH["u_post"][0], E.NIGHT2)]


def sfx_list() -> list[dict]:
    """Только настоящие записи из паков (freesound CC0, kenney-impact). Громкость — в коде, под голосом."""
    fs, km = P1.PACKS / "freesound", P1.PACKS / "kenney-impact"
    a, b = E.DIAL_TURN
    out = [
        {"t": SH["n_wide"][0] - 0.03, "path": fs / "whoosh-1.ogg", "volume": 0.2},
        {"t": 3.95, "path": fs / "tension.ogg", "volume": 0.13, "len": 2.4},
        {"t": SH["u_ask"][0] - 0.03, "path": fs / "whoosh-2.ogg", "volume": 0.2},
        {"t": E.ASK, "path": fs / "pop.ogg", "volume": 0.3},
        {"t": E.FIVE + 0.02, "path": fs / "pop.ogg", "volume": 0.26},
        {"t": SCRATCH, "path": fs / "record-scratch.ogg", "volume": 0.24, "len": 0.5},
        {"t": SH["u_shock"][0] + 0.05, "path": fs / "drama-boom.ogg", "volume": 0.2, "len": 1.0},
        {"t": SH["u_post"][0] + 0.05, "path": fs / "typing.ogg", "volume": 0.18, "len": E.POST_TYPE[1] - SH["u_post"][0]},
        {"t": E.POST_PUB, "path": fs / "pop-cartoon.ogg", "volume": 0.28},
        {"t": E.POST_TOP, "path": fs / "bass-drop.ogg", "volume": 0.2, "len": 0.9},
        {"t": SH["stage_in"][0] - 0.03, "path": fs / "glitch.ogg", "volume": 0.12, "len": 0.3},
        {"t": E.FABLE_IN[0] + 0.1, "path": fs / "applause.ogg", "volume": 0.16, "len": 2.6},
        {"t": E.FABLE_IN[1] - 0.05, "path": fs / "cheer.ogg", "volume": 0.14, "len": 1.4},
        {"t": E.SLIDE_AT - 0.75, "path": fs / "riser.ogg", "volume": 0.14, "len": 0.85},
        {"t": SH["slide"][0] + 0.05, "path": fs / "sting.ogg", "volume": 0.2, "len": 1.2},
        {"t": SH["rush"][0] - 0.03, "path": fs / "whoosh-3.ogg", "volume": 0.2},
        {"t": SH["rush"][0] + 0.1, "path": fs / "cheer.ogg", "volume": 0.2, "len": 2.4},
        {"t": SH["bench"][0] + 0.15, "path": fs / "sad-trombone.ogg", "volume": 0.16, "len": 1.4},
        {"t": SH["n2_creep"][0] - 0.03, "path": fs / "whoosh-4.ogg", "volume": 0.18},
        {"t": SH["n2_creep"][0] + 0.25, "path": fs / "tension.ogg", "volume": 0.13, "len": 2.6},
    ]
    # Трещотка отвёртки: щелчки по ходу поворота.
    t = a + 0.05
    while t < b:
        out.append({"t": round(t, 3), "path": fs / "click.ogg", "volume": 0.14, "len": 0.12})
        t += 0.17
    # Уведомления ленты и сердечки — пара «попов».
    for dt in (0.45, 1.0):
        out.append({"t": round(SH["feed"][0] + dt, 3), "path": fs / "pop.ogg", "volume": 0.18})
    for dt in (0.35, 0.8):
        out.append({"t": round(SH["rush"][0] + dt, 3), "path": fs / "pop-cartoon.ogg", "volume": 0.14})
    # Колёсики тележки новенькой — мягкий удар на стопе.
    out.append({"t": E.FABLE_IN[1], "path": km / "impactSoft_medium_000.ogg", "volume": 0.18, "len": 0.3})
    return out


def ducked_music(music: Path, spans: list[tuple[float, float]], gain_db: float, out: Path) -> Path:
    import wave

    sr = 48000
    args = ["ffmpeg", "-v", "error", "-i", str(music), "-ac", "2", "-ar", str(sr), "-f", "f32le", "-"]
    src = np.frombuffer(subprocess.run(args, capture_output=True, check=True).stdout, dtype=np.float32).reshape(-1, 2)
    n = int(DUR * sr)
    reps = int(math.ceil(n / max(1, len(src))))
    y = np.tile(src, (reps, 1))[:n].copy()
    t = np.arange(n) / sr
    edge = np.zeros(n, dtype=np.float32)
    for a, b in MUSIC_ON:
        e = np.clip((t - a) / 0.25, 0, 1) * np.clip((b - t) / 0.12, 0, 1)
        if a <= 0:
            e = np.clip((t + 0.25) / 0.25, 0, 1) * np.clip((b - t) / 0.3, 0, 1)
        edge = np.maximum(edge, e)
    curve = A9.duck_curve(spans, DUR, A9.MUSIC_GAP_LU, A9.MUSIC_SPEECH_LU)
    db = np.interp(t, np.arange(len(curve)) / 100, curve) + gain_db
    # Скамейка запасных — музыка тише (грустно).
    db -= np.where((t >= SH["bench"][0]) & (t < E.NIGHT2), 4.0, 0.0)
    y *= (edge * 10 ** (db / 20)).astype(np.float32)[:, None]
    q = (np.clip(y, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(q.tobytes())
    return out


def mix(video: Path, voice: Path, out: Path, work: Path, report: dict) -> None:
    from app.audio_mix_model import ebur128
    from app.motion import asset_key
    from app.motion_render import build_audio_layers_args, speech_level_db
    from app.stories_3d import voice_lufs

    music = P1.MUSIC_DIR / "lofi-beat.mp3"
    voice_db = voice_lufs(voice)
    m_lufs = float(ebur128(music)["i"])
    gain = round(voice_db - m_lufs, 2)
    spans = [(at, at + (b - a)) for _l, _tk, a, b, at, _tx in E.LINES]
    music_file = ducked_music(music, spans, gain, work / "music_ducked.wav")
    layers = [
        {"id": "voice", "type": "audio", "start": 0.0, "end": DUR, "props": {"asset_id": 9001, "mode": "track", "volume": 1.0, "role": "voice"}},
        {"id": "music", "type": "audio", "start": 0.0, "end": DUR, "props": {"asset_id": 9002, "mode": "track", "volume": 1.0, "gain_db": 0.0, "role": "music"}},
    ]
    assets = {asset_key(9001): str(voice), asset_key(9002): str(music_file)}
    report["music"] = {"file": music.name, "lufs": m_lufs, "voice_lufs": voice_db, "on": MUSIC_ON}
    notes: list[str] = []
    for n, s in enumerate(sfx_list()):
        if not Path(s["path"]).is_file():
            notes.append(f"нет звука {s['path']}")
            continue
        key = 9100 + n
        assets[asset_key(key)] = str(s["path"])
        end = s["t"] + float(s.get("len") or 2.5)
        layers.append({"id": f"sfx{n}", "type": "audio", "start": round(s["t"], 3), "end": round(min(DUR, end), 3),
                       "props": {"asset_id": key, "volume": s["volume"], "mode": "effect", **({"fadeOut": 0.05} if s.get("len") else {})}})
    pre = work / "mixed.mp4"
    args = build_audio_layers_args(video, pre, layers, assets, DUR, clip_has_audio=False, speech_db=speech_level_db(voice), notes=notes)
    P1._run(args, "сведение")
    P1._run(["ffmpeg", "-y", "-v", "error", "-i", str(pre), "-c:v", "copy", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
             "-c:a", "aac", "-b:a", "192k", "-ar", "48000", str(out)], "громкость")
    report["mix_notes"] = notes


# --------------------------------------------------------------------------- проверки

NUMS = {"2": ["два"], "5": ["пять"], "22": ["два", "плюс", "два"]}
UNMASK = {"блть": "блядь"}


def _tokens(text: str) -> list[str]:
    out = []
    for x in text.lower().replace("ё", "е").replace("—", " ").replace("-", " ").split():
        w = re.sub(r"[^а-яa-z0-9]", "", x)
        if w:
            out += NUMS.get(w, [UNMASK.get(w, w)])
    return out


def script_words() -> list[str]:
    return [w for ln in sorted(E.LINES, key=lambda ln: ln[4]) for w in _tokens(ln[5])]


def check_words(final: Path, work: Path) -> dict:
    import difflib

    import meme3d_voice as V

    probe = work / "final_check.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(final), "-ac", "1", "-ar", "16000", str(probe)], check=True)
    probe.with_suffix(".words.json").unlink(missing_ok=True)
    heard = [w for w in V.words(probe) if w["t1"] - w["t0"] > 0.02]
    want = script_words()
    got = [w for h in heard for w in _tokens(h["w"])]
    sm = difflib.SequenceMatcher(a=want, b=got, autojunk=False)
    diffs = [(op, " ".join(want[i1:i2]), " ".join(got[j1:j2])) for op, i1, i2, j1, j2 in sm.get_opcodes() if op != "equal"]
    return {"ratio": round(sm.ratio(), 3), "script_words": len(want), "heard_words": len(got), "diffs": diffs, "text": " ".join(w["w"] for w in heard)}


def voice_provenance(work: Path) -> dict:
    issues, per = [], {}
    for lid, take, *_r in E.LINES:
        meta = work / Path(take).with_suffix(".json").name
        info = json.loads(meta.read_text("utf-8")) if meta.is_file() else {}
        want = E.USER_VOICE if E.is_user(lid) else "callum"
        per[lid] = info.get("voice")
        if info.get("voice") != want:
            issues.append(f"{lid}: голос {info.get('voice')}, ждали {want}")
        if info.get("language_code") != "ru":
            issues.append(f"{lid}: language_code {info.get('language_code')}")
    return {"voices": per, "issues": issues}


CONTACT_CHARS = ["claude", "fable"]
CONTACT_TARGETS = ["desk", "desk_front", "keyboard", "laptop", "hand", "claude_dial", "fable_dial", "mug", "bench_seat", "dolly", "st_stage",
                   "claude", "fable", "clock", "window", "window_night", "window_am", "wall_l", "door"]
# Зона кадра: вещь с текстом в своём плане целиком в кадре (x0, y0, x1, y1 в NDC; y вверх). Регулятор — над полосой
# субтитров; экраны-вставки и слайд — целиком в кадре.
FRAME_RULES = {
    "claude_dial": (["n_turn", "c_screw"], (-0.92, -0.5, 0.92, 0.8)),
    "fable_dial": (["n2_creep"], (-0.95, -0.95, 0.95, 0.95)),
    "post": (["post"], (-0.97, -0.97, 0.97, 0.97)),
    "feed": (["feed"], (-0.97, -0.97, 0.97, 0.97)),
    "chat": (["chat_ask"], (-0.97, -0.97, 0.97, 0.97)),
    "st_screen": (["slide"], (-0.97, -0.6, 0.97, 0.97)),
    "bench_sign": (["bench"], (-0.95, -0.55, 0.95, 0.85)),
}
TEXT_BANDS = {"caps": (0.2, 0.755, 0.8, 0.845), "hook": (0.08, 0.055, 0.92, 0.235), "chip": (0.3, 0.07, 0.7, 0.14)}


def _project(p, cam, fwd, fov, roll=0.0):
    return A9.project(p, cam, fwd, fov=fov)


YAW = {"claude": A.CL_YAW, "fable": 0.0}


def face_boxes(t: float, s: dict, fov: float) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Лица героев в кадре (доли кадра): верхние 2/3 габарита героя спереди. Камера за спиной героя — лица нет."""
    out = []
    for cid, ch in (s.get("characters") or {}).items():
        if not ch.get("shown", True):
            continue
        lo, hi = ch["min"], ch["max"]
        a = math.radians(YAW.get(cid, 0.0))
        c = [(lo[i] + hi[i]) / 2 for i in range(3)]
        if (s["camera"][0] - c[0]) * math.sin(a) + (s["camera"][2] - c[2]) * math.cos(a) < 0:
            continue
        y0 = lo[1] + (hi[1] - lo[1]) * 0.3
        pts = [_project([x, y, z], s["camera"], s["cameraDir"], fov) for x in (lo[0], hi[0]) for y in (y0, hi[1]) for z in (lo[2], hi[2])]
        if any(p[2] <= 0.05 for p in pts):
            continue
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        box = (max(0.0, min(xs)), max(0.0, min(ys)), min(1.0, max(xs)), min(1.0, max(ys)))
        if box[0] < box[2] and box[1] < box[3]:
            out.append((cid, box))
    return out


def shot_at(t: float) -> str:
    for a, b, n in A.SHOTS:
        if a - 1e-6 <= t < b:
            return n
    return A.SHOTS[-1][2]


def text_samples(words: list[dict]) -> list[tuple[float, str]]:
    out = [(0.3, "hook")]
    for _cid, _txt, a, b in CHIPS:
        out.append((round((a + b) / 2, 3), "chip"))
    return out + [(round((w["t0"] + w["t1"]) / 2, 3), "caps") for w in words]


def _groups(bad: list[dict]) -> list[dict]:
    """Проникновения по парам «часть героя → вещь»: сколько кадров, первый/последний, глубина."""
    g: dict = {}
    for b in bad:
        for h in b.get("hits") or ["?"]:
            k = (b["char"], h)
            e = g.setdefault(k, {"char": b["char"], "hit": h, "frames": 0, "t0": b["t"], "t1": b["t"], "depth": 0.0})
            e["frames"] += 1
            e["t1"] = b["t"]
            e["depth"] = max(e["depth"], b["depth"])
    return sorted(g.values(), key=lambda e: -e["frames"])


def scene_checks(render: list[str], words: list[dict], work: Path, chunk: int = 180) -> dict:
    """Проникновения мешей (Клод, новенькая) по ВСЕМ кадрам + зона кадра вещей с текстом + субтитры/крючок не на лицах."""
    sp = Path(render[render.index("--spec") + 1])
    spec = json.loads(sp.read_text("utf-8"))
    spec["checks"] = {"contacts": {"chars": CONTACT_CHARS, "targets": CONTACT_TARGETS}, "frame": {"objects": list(FRAME_RULES)}}
    chk = work / "scene_checks.json"
    chk.write_text(json.dumps(spec, ensure_ascii=False), "utf-8")
    cmd = list(render)
    cmd[cmd.index("--spec") + 1] = str(chk)
    n = int(round(DUR * FPS))
    frames = [i / FPS for i in range(n)]
    texts = text_samples(words)
    extra = sorted({t for t, _ in texts})
    times = sorted(set([round(t, 7) for t in frames] + extra))
    bad, worst, fbad, seen = [], {}, [], {}
    for a in range(0, len(times), chunk):
        ts = times[a:a + chunk]
        r = P1._run([*cmd, "--inspect-list", ",".join(f"{t:.7f}" for t in ts)], "проверка сцены")
        for s in json.loads(r.stdout.strip().splitlines()[-1])["inspect"]:
            t = round(s["t"], 3)
            seen[t] = {"camera": s["camera"], "cameraDir": s["cameraDir"], "characters": s.get("characters")}
            for cid, c in (s.get("contacts") or {}).items():
                if c["points"]:
                    bad.append({"t": t, "char": cid, **c})
                    if c["depth"] > worst.get(cid, {}).get("depth", -1):
                        worst[cid] = {"t": t, **c}
            name = shot_at(s["t"])
            for oid, f in (s.get("frame") or {}).items():
                shots, safe = FRAME_RULES[oid]
                if name not in shots or not f.get("shown"):
                    continue
                x0, y0, x1, y1 = f["ndc"]
                inside = not f.get("behind") and x0 >= safe[0] and y0 >= safe[1] and x1 <= safe[2] and y1 <= safe[3]
                if not inside:
                    fbad.append({"t": t, "obj": oid, "shot": name, "ndc": f["ndc"], "behind": f.get("behind")})
    over = []
    for t, band in texts:
        s = seen.get(round(t, 3))
        if not s:
            continue
        fov = A.FOV.get(shot_at(t), 34.0)
        for cid, fb in face_boxes(t, s, fov):
            bx0, by0, bx1, by1 = TEXT_BANDS[band]
            ox, oy = min(bx1, fb[2]) - max(bx0, fb[0]), min(by1, fb[3]) - max(by0, fb[1])
            if ox > 0 and oy > 0.01:
                over.append({"t": t, "band": band, "char": cid, "shot": shot_at(t), "face": [round(v, 3) for v in fb], "overlap_y": round(oy, 3)})
    res = {"frames": n, "contact_frames_bad": len({b["t"] for b in bad}), "contact_worst": worst, "frame_bad": len({b["t"] for b in fbad}),
           "frame_bad_shots": sorted({(b["obj"], b["shot"]) for b in fbad}), "text_over_face": over, "text_samples": len(texts),
           "contact_groups": _groups(bad), "bad": bad[:200], "frame_bad_list": fbad[:200]}
    res["bad_total"] = res["contact_frames_bad"] + res["frame_bad"] + len(over)
    (work / "checks.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    return res


# --------------------------------------------------------------------------- выпуск


def release(render: list[str], work: Path, out_dir: Path, name: str, words: list[dict], voice: Path, *, skip_render: bool = False) -> int:
    report: dict = {}
    raw = work / "scene.mp4"
    if not skip_render:
        A.wait_commit(4.0)
        t0 = time.time()
        r = P1._run([*render, "--out", str(raw), "--crf", "14"], "рендер")
        report["render"] = json.loads(r.stdout.strip().splitlines()[-1])
        report["render_sec"] = round(time.time() - t0, 1)
    capped = work / "caps.mp4"
    captions(raw, words, capped, work)
    mixed = work / "final_mix.mp4"
    mix(capped, voice, mixed, work, report)
    final, tg = out_dir / f"{name}.mp4", out_dir / f"{name}_tg.mp4"
    A9.encode(mixed, final, tg, work, dur=DUR)
    times = [round(a0 + (b0 - a0) / 2, 2) for a0, b0, _ in A.SHOTS]
    P1.frame_sheet(final, times, [f"{t:.1f}s {n}" for t, (_, _, n) in zip(times, A.SHOTS)], out_dir / "contact_sheet.jpg", cols=7)
    x = P1.decode(voice)
    report.update({
        "video": str(final), "tg": str(tg),
        "size_mb": round(final.stat().st_size / 2**20, 2),
        "tg_mb": round(tg.stat().st_size / 2**20, 2),
        "duration": DUR, "shots": len(A.SHOTS),
        "caption_check": str(A6.caption_check(final, words, out_dir)),
        "whisper": check_words(final, work),
        "voice_joins": A9.voice_joins(x, lines=E.LINES),
        "voice_provenance": voice_provenance(work),
        "overlay_share": overlay_share(),
    })
    report["sub_sync"] = {"claude": A8.sub_sync([w for w in words if w.get("s") != "B"], work),
                          "user": A8.sub_sync([w for w in words if w.get("s") == "B"], work)}
    checks = work / "checks.json"
    if checks.is_file():
        c = json.loads(checks.read_text("utf-8"))
        report["scene_checks"] = {k: v for k, v in c.items() if k not in ("bad", "frame_bad_list")}
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1)[:6000])
    return 0
