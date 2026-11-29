"""Мем «Лоу-поли Клодик» — хореография, камера, слой принципов анимации и рендер кусками по видам (разметка, виды и
декорации — meme3d_lowpoly.py; подписи, звук, выпуск — meme3d_lowpoly_mix.py).

    python tools/meme3d_lowpoly_anim.py D:/vvf-offload/memes/lowpoly_claude --shots [--gl swiftshader]  # кадр с плана
    python tools/meme3d_lowpoly_anim.py D:/vvf-offload/memes/lowpoly_claude --checks                     # проникновения
    python tools/meme3d_lowpoly_anim.py D:/vvf-offload/memes/lowpoly_claude                              # проверка + ролик

Хореография: до шестого правила Клодик «стоит столбом» — одна поза, живут только лицо, голос (корпус пружинит) и
реакции на смену вида (прыжок с замахом, удар со стоп-кадром). На «Шесть» он это замечает, и дальше — новая поза на
каждую фразу: упреждение, перелёт, холд, прыжки с зависанием в апексе. Разрез — половинки раскрываются книжкой с
перелётом, на «Шесть» схлопываются ударом.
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
import meme3d_lowpoly as E  # noqa: E402
import meme3d_pilot as P1  # noqa: E402

FPS = 30
OUT = [-4, 0, 0.5, 0]  # ручка «как в покое», но выдвинута из стенки
W = E.W_HERO
HX, HY, HZ = E.HERO
FACE_Y = H.face_height(W)
BODY_C = (0.15 + 0.28) * W  # центр корпуса над землёй
TOP = H.body_top(W)


# --------------------------------------------------------------------------- Клодик


def claude(b: E.Beats, env: list[float], stage: str) -> dict:
    L = b.L
    st = {"lean": 0, "tilt": 0, "turn": 0, "hop": 0, "squash": 1.0, "armL": "rest", "armR": "rest", "type": 0, "shake": 0, "split": 0, "wire": 0}
    p = [{"t": 0, **st, "armL": "wave", "armR": "rest", "tilt": 6}]
    # Крючок (готовый лоу-поли): машет, «шесть» — ручка вверх, «готово» — руки в боки.
    p += [{"t": 0.2, "dur": 0.12, "antic": 0.3, "hold": 0.5, "armL": "wave", "armR": "up", "tilt": -6},
          {"t": L["hook"]["heard"][2]["t0"], "dur": 0.1, "antic": 0.25, "hold": 0.4, "armL": "point", "armR": "rest", "tilt": 4, "lean": -4},
          {"t": L["hook"]["heard"][5]["t0"], "dur": 0.12, "overshoot": 0.2, "hold": 0.6, "armL": "hips", "armR": "hips", "tilt": 0, "lean": -6}]
    # С промпта — «столб»: руки по швам, ровно. Дальше до «Шесть» — только реакции.
    p += [{"t": b.S0, "ease": "step", **st}]
    # Сетка: у гладкого — густая и бледная (17 тыс. треугольников), у лоу-поли — редкая и яркая, гаснет.
    p += [{"t": b.wire0, "ease": "step", "wire": 0.3}, {"t": b.T1, "wire": 1.0, "ease": "step"}, {"t": b.T1 + 0.6, "wire": 1.0, "ease": "step"},
          {"t": b.T1 + 1.1, "wire": 0.0}]
    # Смены вида: подскок с приседом (прыжки слоя), сжатие на ударе.
    for t in (b.T1, b.T2, b.T3, b.T4):
        p += [{"t": t, "ease": "step", "squash": 0.82}, {"t": t + 0.2, "squash": 1.0, "ease": "outBack"}]
    # «Я дрожу» — трясётся сам (поверх дрожи вершин).
    p += [{"t": L["r4c"]["start"], "ease": "step", "shake": 0.5}, {"t": L["r4c"]["heard"][2]["t0"], "shake": 0.0}]
    # Разрез: книжкой с перелётом и холдом; «Шесть» — схлопнулся ударом.
    # Раскрытые половинки: ручки выдвинуты наружу — основание ручки не торчит внутри пустой скорлупки.
    p += [{"t": b.CUT, "ease": "step", "split": 0.0}, {"t": b.CUT + 0.25, "split": 1.0, "ease": "outBack"},
          {"t": b.CUT + 0.05, "dur": 0.1, "hold": 0.4, "armL": OUT, "armR": OUT}, {"t": b.CLOSE + 0.1, "dur": 0.1, "armL": "rest", "armR": "rest"},
          {"t": b.CLOSE, "split": 1.0, "ease": "step"}, {"t": b.CLOSE + 0.12, "split": 0.0, "ease": "inQuad"}]
    # «Я что, всё время стоял столбом?» — оглядывает себя.
    p += [{"t": b.STIFF, "dur": 0.15, "hold": 0.5, "lean": 10, "turn": -12}, {"t": b.STIFF + 0.9, "dur": 0.15, "hold": 0.3, "lean": 0, "turn": 10}]
    # Шестое правило: поза на каждую фразу — упреждение, перелёт, холд.
    P = b.POSES
    p += [{"t": P[0], "dur": 0.12, "antic": 0.35, "overshoot": 0.2, "hold": 0.4, "armL": "hips", "armR": "hips", "tilt": 10, "lean": -6, "turn": 0},
          {"t": P[1], "dur": 0.12, "antic": 0.3, "overshoot": 0.2, "hold": 0.4, "armL": "point", "armR": "rest", "turn": -22, "tilt": -4, "lean": 4},
          {"t": P[2], "dur": 0.1, "antic": {"amount": 0.4, "crouch": 0.85}, "overshoot": 0.25, "hold": 0.3, "armL": "up", "armR": "up", "turn": 0, "tilt": 0, "lean": -8},
          {"t": P[3], "dur": 0.1, "antic": 0.3, "overshoot": 0.2, "hold": 0.3, "armL": "shrug", "armR": "shrug", "tilt": -14, "turn": 18, "lean": 0},
          {"t": P[4], "dur": 0.1, "antic": {"amount": 0.45, "crouch": 0.8}, "overshoot": 0.25, "hold": 0.4, "armL": "flail", "armR": "wave", "tilt": 12,
           "turn": -10, "lean": -10},
          {"t": P[5], "dur": 0.12, "antic": 0.3, "hold": 0.5, "armL": "rest", "armR": "point", "turn": 26, "tilt": 0, "lean": 0},
          {"t": P[6], "dur": 0.12, "antic": 0.3, "overshoot": 0.15, "hold": 1.0, "armL": "cross", "armR": "cross", "turn": 0, "lean": -8, "tilt": 6}]
    face = [{"t": 0, "expr": "happy", "look": [0, 0]}, {"t": L["hook"]["heard"][5]["t0"], "expr": "smug"},
            {"t": b.S0, "expr": "neutral", "look": [0, 0]}, {"t": b.appear + 0.25, "expr": "surprised", "look": [0, -0.5]},
            {"t": L["soap"]["start"], "expr": "disgust", "look": [-0.2, -0.6]}, {"t": L["soap"]["heard"][1]["t0"], "expr": "annoyed", "look": [0, 0]},
            {"t": L["r1"]["start"], "expr": "neutral", "look": [0, 0]}, {"t": b.T1, "expr": "surprised"},
            {"t": L["r1c"]["start"], "expr": "hurt", "look": [-0.4, -0.4]}, {"t": L["r1c"]["heard"][1]["t0"], "expr": "smug", "look": [0, 0]},
            {"t": L["r2"]["start"], "expr": "neutral"}, {"t": b.T2, "expr": "stare"},
            {"t": L["r2c"]["start"], "expr": "deadpan"}, {"t": L["r2c"]["heard"][4]["t0"], "expr": "angry"},
            {"t": L["r3"]["start"], "expr": "neutral"}, {"t": b.T3, "expr": "surprised"},
            {"t": L["r3c"]["start"], "expr": "doomed"},
            {"t": L["r4"]["start"], "expr": "neutral"}, {"t": b.T4, "expr": "shocked"},
            {"t": L["r4c"]["heard"][2]["t0"], "expr": "smug"},
            {"t": L["r5"]["start"], "expr": "focused"}, {"t": b.CUT, "expr": "shocked", "look": [0, 0]},
            {"t": L["r5c"]["start"], "expr": "shocked", "look": [0, -0.5]}, {"t": L["r5w"]["start"], "expr": "sad", "look": [0.3, 0.2]},
            {"t": b.CLOSE, "expr": "surprised", "look": [0, 0]}, {"t": b.STIFF, "expr": "stare", "look": [0, -0.6]},
            {"t": b.STIFF + 0.9, "expr": "offended", "look": [0.3, 0]},
            {"t": P[0], "expr": "happy", "look": [0, 0]}, {"t": P[1], "expr": "smug"}, {"t": P[2], "expr": "happy"}, {"t": P[3], "expr": "smug"},
            {"t": P[4], "expr": "happy"}, {"t": P[5], "expr": "smug", "look": [0.5, 0.3]}, {"t": P[6], "expr": "squint", "look": [0, 0]}]
    look = E.STAGE_LOOK[stage]
    ch = H.hero(p, face, env, [1.6, 7.2, 12.4, 17.8, 23.6, 30.4, 37.6, 46.8], position=E.HERO, yaw=0, width=W, headset=False, label="Claude",
                char_id="claude", seed=7, glow=0.1, step_fps=0)
    ch["critter"]["build"] = {"poly": look["poly"], "texRes": look["tex"], "wire": look["wire"], "hollow": stage == "s4"}
    ch["autoBlink"] = False
    ch["plantFeet"] = True
    # Появление после промпта: падает с неба на поляну (до этого его нет).
    ch["visible"] = [{"t": 0, "on": True}, {"t": b.S0, "on": False}, {"t": b.appear - 0.4, "on": True}]
    drop = b.appear
    ch["move"] = [{"t": 0, "position": list(E.HERO)}, {"t": drop - 0.4, "position": [HX, 1.6, HZ], "ease": "step"},
                  {"t": drop, "position": list(E.HERO), "ease": "inQuad"}]
    return ch


# --------------------------------------------------------------------------- вещи


def objects(b: E.Beats) -> list[dict]:
    """Таблички разреза над половинками: «ПУСТО» на «я пустой внутри?!», «веса: 404» на «А где мои веса?»."""
    L = b.L
    y = TOP + 0.24
    pos = [HX, y, HZ - 0.05]
    out = []
    for oid, text, sub, t0, t1, bg in (("empty", E.EMPTY_TEXT, E.EMPTY_SUB, L["r5c"]["heard"][2]["t0"], L["r5w"]["start"], "#ffd34a"),
                                       ("weights", E.WEIGHTS_TEXT, E.WEIGHTS_SUB, L["r5w"]["heard"][2]["t0"], b.CLOSE, "#ff6b6b")):
        out.append({"id": oid, "primitive": "sign_plate", "params": {"width": 0.5, "height": 0.2, "text": text, "sub": sub, "bg": bg, "fg": "#1d1420", "tilt": -3},
                    "position": pos, "visible": [{"t": 0, "on": False}, {"t": t0, "on": True}, {"t": t1, "on": False}],
                    "keys": [{"t": t0, "position": [pos[0], y + 0.12, pos[2]], "scale": 0.3}, {"t": t0 + 0.18, "position": pos, "scale": 1.08, "ease": "outBack"},
                             {"t": t0 + 0.3, "position": pos, "scale": 1.0}]})
    return out


# --------------------------------------------------------------------------- камера

SHOT_OF = [  # реплика → план
    ("hook", "low"), ("prompt", "wide"), ("soap", "close"), ("r1", "med"), ("r1c", "r34"), ("r2", "medc"), ("r2c", "close"), ("r3", "med"),
    ("r3c", "l34"), ("r4", "med"), ("r4c", "close"), ("r5", "med"), ("r5c", "open"), ("r5w", "open2"), ("r6", "r34"), ("r6p", "low"),
    ("r6c", "medw"), ("outro", "card"),
]


def shots(b: E.Beats) -> list[tuple[float, float, str, str]]:
    """Планы: (t0, t1, реплика, кадр); склейка — на начале реплики (на сетке 1/15 с), первый — с нуля."""
    starts = [0.0] + [E.on_grid(b.L[lid]["start"] - 0.03) for lid, _ in SHOT_OF[1:]]
    starts[1] = b.S0
    out = []
    for i, (lid, kind) in enumerate(SHOT_OF):
        t1 = starts[i + 1] if i + 1 < len(starts) else b.dur
        out.append((round(starts[i], 4), round(t1, 4), lid, kind))
    return out


def frames() -> dict:
    """Кадры: (позиция, цель, fov) — герой по центру, сверху место под шапку, снизу — под подписи."""
    c = [HX, BODY_C, HZ]
    f = [HX, FACE_Y, HZ]
    return {
        "low": ([0.4, 0.18, 2.9], [0, BODY_C + 0.12, 0], 50),
        "wide": ([0.0, 1.2, 5.6], [0, 0.5, 0], 46),
        "close": ([0.1, FACE_Y + 0.06, 2.0], [f[0], f[1] - 0.02, f[2]], 46),
        "med": ([0.0, 0.66, 3.1], [c[0], c[1] - 0.02, c[2]], 48),
        "medc": ([0.06, 0.58, 2.45], [c[0], c[1] + 0.02, c[2]], 48),
        "medw": ([0.0, 0.85, 3.9], [c[0], c[1] + 0.14, c[2]], 48),
        "r34": ([2.05, 0.62, 2.45], [c[0], c[1], c[2]], 48),
        "l34": ([-2.0, 0.72, 2.35], [c[0], c[1] - 0.02, c[2]], 48),
        "open": ([0.0, 0.82, 3.9], [c[0], c[1] + 0.1, c[2] - 0.15], 48),
        "open2": ([0.65, 0.98, 3.6], [c[0], c[1] + 0.14, c[2] - 0.15], 48),
        "card": ([0.0, 0.78, 4.1], [0, 0.66, 0], 48),  # герой под карточкой (низ карточки ~0.42 кадра), над подписями
    }


def camera(b: E.Beats) -> dict:
    keys: list[dict] = []
    F = frames()
    for i, (t0, t1, _lid, kind) in enumerate(shots(b)):
        pos, tgt, fov = F[kind]
        # Лёгкий наезд за план (10 %).
        end = [pos[k] + (tgt[k] - pos[k]) * 0.1 for k in range(3)]
        k0 = {"t": t0, "position": pos, "target": tgt, "fov": fov, "dof": 0.35, "ease": "linear"}
        if keys:
            k0["cut"] = True
        keys.append(k0)
        keys.append({"t": round(t1 - 0.001, 4), "position": end, "target": tgt, "fov": fov, "dof": 0.35, "ease": "linear"})
    keys[-1]["t"] = b.dur
    return {"fov": 40, "keys": keys, "clamp": False}


def animation(b: E.Beats) -> dict:
    """Слой принципов: до правила 4 — плавно (30 к/с), с дрожью PS1 — «на двойках»; прыжки на сменах вида и на позах;
    удары со стоп-кадром — смены вида, разрез, схлопывание; камера по событию — на разрезе."""
    c = [HX, BODY_C, HZ]
    P = b.POSES
    jumps = [{"t": t - 0.05, "height": 0.12, "up": 0.12, "hang": 2, "down": 0.1} for t in (b.T1, b.T2, b.T3, b.T4)]
    jumps += [{"t": P[2], "height": 0.22, "up": 0.14, "hang": 3, "down": 0.12}, {"t": P[4], "height": 0.3, "up": 0.16, "hang": 4, "down": 0.12}]
    impacts = [{"t": t, "char": "claude", "bone": "body", "style": "star", "size": 0.9, "frames": 5, "freeze": 2, "shake": 0.012, "shakeDur": 0.35,
                "flash": 0.45, "color": "#fff3a0"} for t in (b.T1, b.T2, b.T3, b.T4)]
    impacts += [{"t": b.appear, "at": [HX, 0.05, HZ + 0.1], "style": "lines", "size": 1.0, "frames": 5, "freeze": 2, "shake": 0.02, "shakeDur": 0.4, "flash": 0.25},
                {"t": b.CUT, "at": [HX, BODY_C, HZ + 0.3], "style": "lines", "size": 1.1, "frames": 5, "freeze": 3, "shake": 0.02, "shakeDur": 0.4, "flash": 0.5},
                {"t": b.CLOSE + 0.12, "char": "claude", "bone": "body", "style": "swirl", "size": 0.8, "frames": 4, "freeze": 2, "shake": 0.012, "shakeDur": 0.3}]
    impacts += [{"t": t + 0.1, "char": "claude", "bone": "body", "style": "lines", "size": 0.7, "frames": 3, "shake": 0.006, "shakeDur": 0.2}
                for t in (P[2], P[4])]
    return {
        "fps": FPS, "on": 1,
        "shots": [{"t0": b.T4, "t1": b.dur, "on": 2}, {"t0": 0.0, "t1": b.S0, "on": 2}],
        "characters": {"claude": {"jumps": jumps}},
        "impacts": impacts,
        "smears": [{"t": P[4] + 0.03, "kind": "trail", "char": "claude", "frames": 3}],
        "camera": [{"t": b.CUT, "dur": 0.6, "kind": "dutch_low", "subject": c, "side": 1, "dist": 2.4, "height": 0.1, "fov": 44, "aim": 0.9}],
    }


def build_spec(b: E.Beats, env: list[float], stage: str) -> dict:
    spec = {"width": 1080, "height": 1920, "fps": FPS, "duration": b.dur, "presets": E.presets(), "environment": E.environment(stage),
            "objects": objects(b), "camera": camera(b), "characters": [claude(b, env, stage)], "animation": animation(b), "quality": E.quality(stage)}
    return spec


CONTACT_CHARS = ["claude"]
CONTACT_TARGETS = ["empty", "weights"]


def specs(work: Path, b: E.Beats, env: list[float]) -> dict[str, Path]:
    out = {}
    for s in E.STAGE_LOOK:
        p = work / f"scene_{s}.json"
        p.write_text(json.dumps(build_spec(b, env, s), ensure_ascii=False), "utf-8")
        out[s] = p
    return out


def render_cmd(spec: Path, gl: str) -> list[str]:
    return ["node", str(ROOT / "node" / "scene3d" / "render.mjs"), "--spec", str(spec), "--packs", str(P1.PACKS), "--gl", gl, "--workers", "1"]


def stage_at(b: E.Beats, t: float) -> str:
    for a, c, n in b.stages():
        if a <= t < c:
            return n
    return b.stages()[-1][2]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir")
    ap.add_argument("--preview", help="кадры PNG сцены без подписей: секунды через запятую")
    ap.add_argument("--shots", action="store_true")
    ap.add_argument("--checks", action="store_true")
    ap.add_argument("--gl", default="gpu")
    ap.add_argument("--skip-render", action="store_true")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--reassemble", action="store_true", help="заново собрать голосовую дорожку")
    a = ap.parse_args()
    os.environ.setdefault("MOTION_PACKS_DIR", str(P1.PACKS))
    out = Path(a.out_dir).resolve()
    work = out / "work"
    work.mkdir(parents=True, exist_ok=True)
    tl = E.assemble(work) if a.reassemble or not (work / "timeline.json").is_file() else E.load(work)
    b = E.Beats(tl)
    env = P1.mouth_envelope(work / "voice.wav")
    sp = specs(work, b, env)
    if not a.no_build:
        P1._run(["npm", "run", "build:scene3d"], "сборка движка", cwd=ROOT, shell=sys.platform == "win32")
    if a.checks:
        import meme3d_lowpoly_mix as M

        res = M.contacts(b, sp, work, a.gl)
        print(json.dumps({k: v for k, v in res.items() if k != "bad"}, ensure_ascii=False, indent=1))
        return 1 if res["frames_bad"] else 0
    if a.preview or a.shots:
        times = [float(x) for x in a.preview.split(",")] if a.preview else [round((s0 + s1) / 2, 2) for s0, s1, *_ in shots(b)]
        prev = work / "preview"
        shutil.rmtree(prev, ignore_errors=True)
        by: dict[str, list[float]] = {}
        for t in times:
            by.setdefault(stage_at(b, t), []).append(t)
        for s, ts in by.items():
            P1.wait_ram(3.0)
            r = P1._run([*render_cmd(sp[s], a.gl), "--preview", ",".join(f"{t:.3f}" for t in ts), "--preview-dir", str(prev / s)], f"превью {s}")
            print(s, r.stdout.strip().splitlines()[-1][:300])
        return 0
    import meme3d_lowpoly_mix as M

    return M.release(b, sp, work, out, a.gl, skip_render=a.skip_render)


if __name__ == "__main__":
    sys.exit(main())
