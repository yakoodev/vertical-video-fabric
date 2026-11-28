"""Мем «работёнка» — хореография, голоса, камера и запуск (разметка и декорации — meme3d_rabotenka.py; кадр 9:16,
подпись, выпуск и листы — meme3d_rabotenka_mix.py).

    python tools/meme3d_rabotenka_anim.py D:/vvf-offload/memes/rabotenka --preview 1.4,2.2,6,14.5 [--small]
    python tools/meme3d_rabotenka_anim.py D:/vvf-offload/memes/rabotenka --checks   # проникновения по кадрам (0 — норма)
    python tools/meme3d_rabotenka_anim.py D:/vvf-offload/memes/rabotenka            # проверка + ролик + листы + подпись

Принципы (слой spec.animation, node/scene3d/src/anim/): все «на двойках»; юзер поднимается рывками-ступеньками с
холдами (изинг только в холд), перед подъёмом — крошечный замах вниз; его волосы отстают на 2–4 кадра (захлёст);
Клод и Кодекс — каменные лица: только моргают и сглатывают (сжатие корпуса на 2 кадра), Клод в начале отмахивается
ручкой («ничего не буду заказывать»).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import meme3d_hero_claude as H  # noqa: E402
import meme3d_pilot as P1  # noqa: E402
import meme3d_rabotenka as E  # noqa: E402

FPS = 30
DUR = E.DURATION
RW, RH = 1080, 684  # картинка — полоса, как в оригинале (720×456 × 1.5)

# --------------------------------------------------------------------------- голоса


def refine(env: list[float], a: float, b: float, thr: float = 0.18) -> tuple[float, float]:
    """Края реплики по огибающей: первый/последний кадр громче порога в окне ±0.2 с от разметки Whisper."""
    i0, i1 = max(0, int((a - 0.2) * FPS)), min(len(env) - 1, int((b + 0.2) * FPS))
    on = [i for i in range(i0, i1 + 1) if env[i] > thr]
    if not on:
        return a, b
    return round(max(a - 0.2, on[0] / FPS), 3), round(min(b + 0.2, (on[-1] + 1) / FPS), 3)


def voices(work: Path) -> tuple[dict, dict, dict]:
    """Огибающая оригинала → по говорящему (маска его реплик), виземы рта Клода, уточнённые реплики."""
    wav = work / "ref_mono.wav"
    if not wav.is_file():
        P1._run(["ffmpeg", "-y", "-v", "error", "-i", str(E.REF), "-ac", "1", "-ar", str(P1.SR), str(wav)], "звук оригинала")
    env = P1.mouth_envelope(wav)
    spans = {w: [] for w in ("C", "X", "U")}
    lines = []
    for ln in E.lines():
        a, b = refine(env, ln["t0"], ln["t1"])
        spans[ln["who"]].append((a, b))
        lines.append({**ln, "t0": a, "t1": b})
    envs = {}
    for w, win in spans.items():
        v = [0.0] * len(env)
        for a, b in win:
            for i in range(max(0, int((a - 0.03) * FPS)), min(len(env), int(math.ceil((b + 0.03) * FPS)) + 1)):
                v[i] = env[i]
        envs[w] = v
    # Рот Клода — виземы по гласным его реплик (поровну по длительности), раскрытие — огибающая.
    words = []
    for ln in lines:
        if ln["who"] != "C":
            continue
        toks = [t for t in ln["text"].replace("…", " ").replace(",", " ").replace(".", " ").replace("?", " ").split() if t]
        total = sum(len(t) for t in toks) or 1
        cur = ln["t0"]
        for tk in toks:
            d = (ln["t1"] - ln["t0"]) * len(tk) / total
            n = max(1, sum(ch in H.VOWEL_VIS for ch in tk.lower()))
            words.append({"w": tk.lower(), "t0": round(cur, 3), "t1": round(cur + d, 3), "syl": [round(cur + d * i / n, 3) for i in range(n)]})
            cur += d
    mouth = H.viseme_keys_from_words(words)
    return envs, {"C": mouth}, {"lines": lines}


# --------------------------------------------------------------------------- позы

GULPS_C = [5.62, 9.55, 13.9, 16.95, 20.75, 24.2]
GULPS_X = [5.9, 9.75, 14.6, 21.0, 24.4]
BLINKS_C = [2.6, 4.3, 7.0, 11.6, 15.2, 18.6, 22.2, 25.0]
BLINKS_X = [3.4, 6.6, 10.4, 13.8, 17.6, 20.1, 23.6]


def gulp(t: float, field_sq: str = "squash") -> list[dict]:
    """Сглотнул: корпус сжался на 2 кадра (с крошечным замахом-вытяжкой перед), вернулся — и снова каменный."""
    f = 1 / FPS
    return [
        {"t": round(t - 4 * f, 3), "ease": "step", field_sq: 1.0, "lean": 0},
        {"t": round(t - 2 * f, 3), "ease": "linear", field_sq: 1.025},
        {"t": round(t, 3), "ease": "outQuad", field_sq: 0.95, "lean": 2.5},
        {"t": round(t + 4 * f, 3), "ease": "outQuad", field_sq: 1.0, "lean": 0},
    ]


def claude(env: list[float], mouth: list[dict]) -> dict:
    pose = [{"t": 0, "armL": [-20, 30, 0.2, 0], "armR": [52, 40, 0.5, 0], "lean": 0, "tilt": 0, "turn": 0, "squash": 1.0}]
    # «Ничего не буду заказывать…» — отмахивается ручкой, как от официанта (две отмашки), потом руки на стол — холд.
    for t, a in ((0.16, [60, 25, 0.55, 0]), (0.42, [40, 45, 0.5, 0]), (0.7, [58, 22, 0.55, 0]), (0.98, [42, 42, 0.5, 0])):
        pose.append({"t": t, "dur": 0.1, "armR": a, "tilt": 3 if a[0] > 50 else -1})
    pose.append({"t": 1.45, "dur": 0.22, "antic": 0.2, "hold": 0.4, "armR": [-20, 30, 0.2, 0], "tilt": 0})
    for t in GULPS_C:
        pose += gulp(t)
    pose.sort(key=lambda k: k["t"])
    face = [{"t": 0, "expr": "neutral", "look": [-0.1, 0.0]},
            {"t": 1.6, "expr": "neutral", "look": [0.45, -0.05], "blend": 0.06},  # покосился на вылезающего юзера
            {"t": 6.15, "expr": "meh", "look": [0.5, 0.0]},
            {"t": 13.6, "expr": "neutral", "look": [0.35, -0.1]},
            {"t": 21.2, "expr": "neutral", "look": [0.5, 0.0]}]
    ch = H.hero(pose, face, env, BLINKS_C, position=E.CLAUDE, yaw=E.CLAUDE_YAW, width=E.W_CLAUDE, label="Claude", char_id="claude", seed=7,
                glow=0.04, headset=True, mouth=True, mouth_keys=mouth, bounce=0.25, step_fps=15)
    ch["critter"]["mouth"] = {"width": 0.22, "y": 0.14, "color": "#2a1c18"}
    ch["autoBlink"] = False
    ch["plantFeet"] = True
    return ch


def kodex(env: list[float]) -> dict:
    pose = [{"t": 0, "armL": [-22, 34, 0.2, 0], "armR": [-22, 34, 0.2, 0], "holdL": "none", "holdR": "none", "lean": 0, "tilt": 0, "squash": 1.0}]
    # Чуть отпрянул, когда юзер вылез вплотную (крошечный замах вперёд — и назад, холд), дальше — каменный.
    pose.append({"t": 2.75, "dur": 0.2, "antic": 0.3, "hold": 1.0, "lean": -4, "tilt": -2})
    for t in GULPS_X:
        pose += gulp(t)
    pose.sort(key=lambda k: k["t"])
    face = [{"t": 0, "expr": "calm", "look": [-0.2, 0]}, {"t": 1.7, "expr": "calm", "look": [-0.55, -0.05]}]
    return {"id": "kodex", "style": "kodex2", "variant": "h", "width": E.W_KODEX, "position": E.KODEX, "yaw": E.KODEX_YAW, "pose": pose,
            "face": face, "blinks": BLINKS_X, "stepFps": 15, "seed": 11, "voice": {"fps": FPS, "start": 0, "values": env, "gain": 1.15},
            "plantFeet": True}


def user(env: list[float]) -> dict:
    """Вылезает из-под стола ступеньками (холды, изинг в холд), крошечный замах вниз; на речи — кивки; уходит вниз."""
    hair, up = E.USER_RISE_HAIR, E.USER_RISE_UP
    # С первого кадра над краем стола — кончики волос (как в оригинале); подъём по листу лица оригинала: 0.8 — макушка,
    # 1.2 — лоб, 2.0 — брови, 2.4 — глаза, 2.9 — весь; между рывками — холды по 2–4 кадра (изинг в холд), перед
    # первым рывком — крошечный замах вниз.
    pose = [{"t": 0, "rise": hair, "lean": 0, "nod": 0, "tilt": 0, "turn": 0, "squash": 1.0}]
    span = up - hair  # доли подъёма — те же, что в одобренной версии v1
    pose.append({"t": 0.75, "dur": 0.3, "antic": 0.3, "rise": hair + 0.175 * span})
    steps = [(1.2, hair + 0.3 * span), (1.6, hair + 0.386 * span), (2.0, hair + 0.474 * span), (2.4, hair + 0.596 * span), (E.RISE_DONE, up)]
    for t, r in steps:
        pose.append({"t": t, "rise": r, "hold": 0.08 if t < E.RISE_DONE else 0.2})
    # Нависает: чуть вперёд и вбок (слишком близко), кивки на ударных словах.
    pose.append({"t": 3.2, "dur": 0.3, "hold": 0.3, "lean": 3, "tilt": 3, "nod": 4})
    for t, nod, tilt in ((3.35, 7, 3), (3.8, 3, 4), (4.55, 6, -2), (5.15, 1, 2), (7.5, 5, 0), (8.15, 2, 3), (8.65, 6, 2), (9.25, 3, 2),
                         (13.1, 5, -3), (15.85, 6, 0), (17.35, 3, 4), (18.35, 6, 2), (19.65, 4, 2), (20.2, 2, 0), (21.5, 4, 3)):
        pose.append({"t": t, "dur": 0.12, "hold": 0.25, "nod": nod, "tilt": tilt})
    # Уходит вниз: тоже ступеньками, медленно.
    pose.append({"t": E.SINK_START, "ease": "step", "rise": up, "lean": 3})
    # Как в оригинале: к 23.6 глаза у края, к 24.0 — лоб, дальше одни волосы, к концу — только их кончики.
    for t, r in ((23.6, hair + 0.667 * span), (24.0, hair + 0.386 * span), (24.5, hair + 0.193 * span), (25.0, hair + 0.088 * span), (E.SINK_END, hair)):
        pose.append({"t": t, "rise": r, "hold": 0.06})
    pose.sort(key=lambda k: k["t"])
    face = [
        {"t": 0, "expr": "stare", "look": [0, 0.2]},
        {"t": 2.2, "expr": "stare", "look": [0.0, 0.0]},
        {"t": 6.1, "expr": "stare", "look": [-0.5, 0.0]},  # на «Что?» — на Клода
        {"t": 7.3, "expr": "stare", "look": [0.0, 0.0]},
        {"t": 9.95, "expr": "stare", "look": [-0.5, 0.0]},
        {"t": 12.95, "expr": "stare", "look": [0.5, 0.0]},  # «Ага» — на Кодекса
        {"t": E.CLOSED[0], "expr": "closed"},
        {"t": E.CLOSED[1], "expr": "stare", "look": [0, 0]},
        {"t": E.WIDE[0], "expr": "wide", "look": [0, 0]},
        {"t": E.WIDE[1], "expr": "stare"},
        {"t": 21.35, "expr": "stare", "look": [0.5, 0.0]},
        {"t": 23.4, "expr": "stare", "look": [0.0, 0.2]},
    ]
    return {"id": "user", "style": "meme_user", "width": E.W_USER, "position": E.USER, "yaw": 0, "pose": pose, "face": face,
            "blinks": [6.9, 11.2, 17.0, 22.6], "autoBlink": False, "voice": {"fps": FPS, "start": 0, "values": env, "gain": 1.1},
            "teeth": [{"t0": a, "t1": b} for a, b in E.TEETH], "seed": 5}


# --------------------------------------------------------------------------- камера и сцена


def camera() -> dict:
    """Статичный кадр, как в оригинале: чуть выше стола, стол краем внизу, наверху доска, шкафчики, полотенца."""
    p, g = [0.0, 0.83, 1.38], [0.0, 1.03, -0.3]
    return {"fov": 36, "clamp": False, "keys": [{"t": 0, "position": p, "target": g, "fov": 36, "dof": 0.06},
                                                 {"t": DUR, "position": p, "target": g, "fov": 36, "dof": 0.06}]}


def animation() -> dict:
    return {"fps": FPS, "on": 2, "characters": {
        "user": {"holds": False, "overlapDefaults": {"lag": 3, "push": 70, "max": 16}},
    }}


def build_spec(envs: dict, mouths: dict) -> dict:
    return {"width": RW, "height": RH, "fps": FPS, "duration": DUR, "environment": E.environment(), "lights": E.lights(),
            "objects": E.set_objects(), "camera": camera(),
            "characters": [claude(envs["C"], mouths["C"]), kodex(envs["X"]), user(envs["U"])], "animation": animation(),
            "quality": {"shadows": True, "shadowSize": 2048, "antialias": True}}


def main() -> int:
    import meme3d_rabotenka_mix as M

    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir")
    ap.add_argument("--preview", help="кадры PNG сцены: секунды через запятую")
    ap.add_argument("--small", action="store_true")
    ap.add_argument("--checks", action="store_true", help="только проверка проникновений по кадрам (work/contacts.json)")
    ap.add_argument("--gl", default="gpu")
    ap.add_argument("--skip-render", action="store_true")
    ap.add_argument("--no-build", action="store_true")
    a = ap.parse_args()
    os.environ.setdefault("MOTION_PACKS_DIR", str(P1.PACKS))
    out = Path(a.out_dir).resolve()
    work = out / "work"
    work.mkdir(parents=True, exist_ok=True)
    envs, mouths, ev = voices(work)
    spec = build_spec(envs, mouths)
    if a.small:
        spec["width"], spec["height"] = RW // 2, RH // 2
    sp = work / "scene.json"
    sp.write_text(json.dumps(spec, ensure_ascii=False), "utf-8")
    (work / "events.json").write_text(json.dumps(ev, ensure_ascii=False, indent=1), "utf-8")
    if not a.no_build:
        P1._run(["npm", "run", "build:scene3d"], "сборка движка", cwd=ROOT, shell=sys.platform == "win32")
    render = ["node", str(ROOT / "node" / "scene3d" / "render.mjs"), "--spec", str(sp), "--packs", str(P1.PACKS), "--gl", a.gl, "--workers", "1"]
    if a.checks:
        res = M.contact_check(render, work)
        print(json.dumps({k: v for k, v in res.items() if k != "bad"}, ensure_ascii=False, indent=1))
        return 1 if res["frames_bad"] else 0
    if a.preview:
        prev = work / "preview"
        shutil.rmtree(prev, ignore_errors=True)
        P1.wait_ram(3.0)
        r = P1._run([*render, "--preview", a.preview, "--preview-dir", str(prev)], "превью")
        print(r.stdout.strip().splitlines()[-1][:600])
        return 0
    return M.release(render, work, out, skip_render=a.skip_render)


if __name__ == "__main__":
    sys.exit(main())
