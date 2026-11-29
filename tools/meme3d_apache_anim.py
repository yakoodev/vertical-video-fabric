"""Мем «Апач» v2 — хореография, камера и запуск (разметка и декорации — meme3d_apache.py; подписи, выпуск, листы —
meme3d_apache_mix.py).

    python tools/meme3d_apache_anim.py D:/vvf-offload/memes/apache --shots [--gl swiftshader]   # по кадру с плана
    python tools/meme3d_apache_anim.py D:/vvf-offload/memes/apache --checks                     # проникновения
    python tools/meme3d_apache_anim.py D:/vvf-offload/memes/apache                              # проверка + ролик

Принципы (spec.animation): «на двойках», холды в позах; упреждение — Клодик приседает перед подскоками и отшатывается
с замахом, карточка «лимитов» перед ударом проседает вниз, «бан» перед броском отходит вправо (meme3d_apache.notice_objects);
удары — встала «лимиты», влетел «бан», печать BANNED, экран погас — линии/завитки/звезда, стоп-кадр 3 кадра, тряска,
вспышка; смазы — вертушка на разгоне счётчика 429, полоса на броске «бана»; камера по событию — низкий голландский угол
на появлении «лимитов».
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

import meme3d_apache as E  # noqa: E402
import meme3d_hero_claude as H  # noqa: E402
import meme3d_pilot as P1  # noqa: E402

FPS = 30
DUR = E.DURATION
SH = E.SH
T = E.T


def claude() -> dict:
    p = [{"t": 0, "lean": 0, "tilt": 0, "turn": 0, "hop": 0, "squash": 1.0, "armL": "up", "armR": "wave", "shake": 0, "grey": 0, "deflate": 0}]
    # Хайп: машет, подпрыгивает (прыжки слоя), ручки вверх «ЕСТЬ!».
    p += [{"t": 0.9, "dur": 0.12, "hold": 0.3, "armL": "wave", "armR": "up", "tilt": 6},
          {"t": 2.55, "dur": 0.12, "hold": 0.3, "armL": "up", "armR": "up", "tilt": 0},
          {"t": 3.6, "dur": 0.12, "hold": 0.2, "armL": "wave", "armR": "up", "tilt": 8},
          {"t": 4.4, "dur": 0.12, "hold": 0.3, "armL": "up", "armR": "wave", "tilt": -8},
          {"t": 5.15, "dur": 0.15, "hold": 0.3, "armL": "clasp", "armR": "clasp", "tilt": 0, "lean": -4}]
    # Звезда: показывает ручкой в окно; желание — ручки сложены, глаза закрыты, холд.
    p += [{"t": 6.35, "dur": 0.12, "antic": 0.3, "hold": 0.6, "armR": "point", "armL": "rest", "turn": 30, "lean": -8},
          {"t": 7.6, "dur": 0.15, "hold": 0.9, "armL": "clasp", "armR": "clasp", "turn": 0, "lean": 4}]
    # «Лимиты»: смотрит вниз-вперёд на поднимающуюся карточку, на ударе — отшатнулся с замахом, трясётся.
    p += [{"t": 9.2, "dur": 0.15, "hold": 0.4, "armL": "rest", "armR": "rest", "lean": 6},
          {"t": E.T_HIT + 0.05, "dur": 0.1, "antic": {"amount": 0.4, "crouch": 0.85}, "overshoot": 0.2, "hold": 0.3, "lean": -22, "armL": "up",
           "armR": "up", "shake": 0.6},
          {"t": E.T_BAN + 0.05, "dur": 0.08, "hold": 0.4, "lean": -14, "armL": "facepalm", "armR": "facepalm", "shake": 0.9},
          {"t": E.T_STAMP + 0.03, "dur": 0.1, "hold": 0.4, "squash": 0.82, "armL": "cross", "armR": "cross", "shake": 0.5}]
    # Седеет и сдувается: лимит + бан.
    p += [{"t": E.T_GREY, "ease": "step", "shake": 0, "squash": 1.0},
          {"t": E.T_GREY + 0.35, "ease": "outCubic", "grey": 1, "deflate": 1, "lean": 6, "armL": "down", "armR": "down", "hold": 1.5}]
    face = [{"t": 0, "expr": "happy", "look": [0, 0.2]}, {"t": 5.2, "expr": "dreamy", "look": [0, 0.3]},
            {"t": 6.3, "expr": "surprised", "look": [0.5, 0.6]}, {"t": 7.6, "expr": "sleep"}, {"t": 8.8, "expr": "neutral", "look": [0, -0.3]},
            {"t": 9.4, "expr": "surprised", "look": [0, 0.3]}, {"t": E.T_HIT, "expr": "shocked", "look": [0, 0.5]},
            {"t": E.T_BAN, "expr": "shocked", "look": [-0.3, 0.2]}, {"t": E.T_BOOM, "expr": "hurt"}, {"t": E.T_GREY, "expr": "ko"}]
    ch = H.hero(p, face, None, [1.3, 3.1, 4.9, 8.4, 12.0, 14.0], position=E.CLAUDE, yaw=E.CLAUDE_YAW, width=E.W_CLAUDE, label="Claude", char_id="claude",
                seed=7, glow=0.3, headset=True, step_fps=15)
    # Ночной синий свет «съедает» терракоту до розового — корпус насыщеннее.
    ch["critter"]["body"], ch["critter"]["shade"] = "#e5652f", "#b84a22"
    ch["plantFeet"] = True
    return ch


def camera() -> dict:
    keys: list[dict] = []
    used: list[str] = []
    mx, my, mz = E.MOCHI
    mh = [mx, my + E.MOCHI_SIZE * 0.6, mz]
    cx, cy, cz = E.CLAUDE
    sx, sy, sz = E.SCREEN_C
    lx, ly, lz = E.LIMIT_UP
    bx, by, bz = E.BAN_AT

    def front(pt, yaw, dist, up=0.0, side=0.0):
        a = math.radians(yaw)
        return [pt[0] + math.sin(a) * dist + math.cos(a) * side, pt[1] + up, pt[2] + math.cos(a) * dist - math.sin(a) * side]

    def shot(name, A, B=None, fov=40.0, dof=0.3, roll=0.0):
        used.append(name)
        t0, t1 = SH[name]
        B = B or A
        k0 = {"t": t0, "position": A[0], "target": A[1], "fov": fov, "dof": dof, "roll": roll, "ease": "linear"}
        if keys:
            k0["cut"] = True
        keys.append(k0)
        keys.append({"t": round(t1 - 0.001, 3), "position": B[0], "target": B[1], "fov": fov, "dof": dof, "roll": B[2] if len(B) > 2 else roll,
                     "ease": "linear"})

    def push(A, k):
        p, g = A[0], A[1]
        return ([p[i] + (g[i] - p[i]) * k for i in range(3)], g)

    WIDE = ([0.0, T + 0.4, 1.25], [0.0, T + 0.22, -0.2])
    shot("wide", WIDE, push(WIDE, 0.12), fov=46)
    MON = ([sx + 0.04, sy - 0.02, sz + 0.85], [sx, sy, sz])
    shot("monitor", MON, push(MON, 0.25), fov=34)
    UD = (front(mh, E.MOCHI_YAW, 1.05, 0.08, -0.1), mh)
    shot("user_dream", UD, push(UD, 0.12), fov=40, dof=0.45)
    WS = ([0.1, T + 0.3, 0.75], [0.55, T + 0.55, -0.62])
    shot("window_star", WS, push(WS, 0.08), fov=42)
    CW = (front([cx, cy, cz], E.CLAUDE_YAW, 1.0, 0.25, 0.1), [cx, cy + 0.11, cz])
    shot("claude_wish", CW, push(CW, 0.15), fov=38, dof=0.5)
    # После удара — карточки целиком в кадре (mix проверяет зону кадра по каждому кадру).
    NR = ([0.0, T + 0.34, 1.78], [0.0, T + 0.47, 0.3])
    shot("notice_rise", NR, push(NR, 0.05), fov=44)
    NH = ([0.16, T + 0.3, 1.6], [lx, ly - 0.02, lz], -6)
    shot("notice_hero", NH, ([0.17, T + 0.29, 1.5], [lx, ly - 0.02, lz], -7), fov=44, roll=-6)
    TI = ([lx + 0.02, ly, lz + 1.25], [lx, ly, lz])
    shot("timer", TI, push(TI, 0.04), fov=40, dof=0.4)
    CO = ([0.0, T + 0.57, 1.8], [0.0, T + 0.57, 0.1])
    shot("counter", CO, push(CO, 0.05), fov=46, roll=3)
    UF = (front(mh, E.MOCHI_YAW, 0.8, -0.02, 0.1), [mh[0], mh[1] - 0.02, mh[2]])
    shot("user_fear", UF, push(UF, 0.1), fov=34, dof=0.45, roll=4)
    BI = ([0.1, T + 0.62, 1.6], [0.08, T + 0.62, 0.2])
    shot("ban_in", BI, push(BI, 0.04), fov=48)
    CF = (front([cx, cy, cz], E.CLAUDE_YAW, 0.8, 0.0, -0.04), [cx, cy + 0.09, cz])
    shot("claude_fear", CF, push(CF, 0.1), fov=34, dof=0.5, roll=5)
    ST = ([0.08, T + 0.62, 1.5], [0.07, T + 0.62, 0.3])
    shot("stamp", ST, push(ST, 0.03), fov=50, roll=-3)
    CR = ([0.62, T + 0.5, 0.04], [sx + 0.02, sy - 0.06, sz])
    shot("crash", CR, push(CR, 0.06), fov=52)
    FN = ([0.05, T + 0.62, 1.8], [0.05, T + 0.62, 0.2])
    shot("final", FN, push(FN, 0.04), fov=48)
    if used != [n for _a, _b, n in E.SHOTS]:
        raise SystemExit(f"камера не совпадает с планами: {sorted(set(SH) ^ set(used))}")
    keys[-1]["t"] = DUR
    return {"fov": 40, "keys": keys, "clamp": False}


def animation() -> dict:
    sx, sy, sz = E.SCREEN_C
    lx, ly, lz = E.LIMIT_UP
    bx, by, bz = E.BAN_AT
    return {
        "fps": FPS, "on": 2,
        "characters": {"claude": {"jumps": [{"t": t, "height": 0.16, "up": 0.14, "hang": 3, "down": 0.1} for t in (1.1, 3.3, 4.1)]}},
        "impacts": [
            # «Лимиты» встали на «Апач».
            {"t": E.T_HIT, "at": [0.0, E.LIMIT_FRONT[1], E.LIMIT_FRONT_Z + 0.03], "style": "lines", "size": 0.7, "frames": 6, "freeze": 3, "shake": 0.03,
             "shakeDur": 0.5, "flash": 0.5},
            # «Бан» влетел.
            {"t": E.T_BAN, "at": [bx - 0.18, by, bz + 0.03], "style": "swirl", "size": 0.45, "frames": 5, "freeze": 3, "shake": 0.03, "shakeDur": 0.45,
             "flash": 0.35, "color": "#ffffff"},
            # Печать BANNED.
            {"t": E.T_STAMP, "at": [bx, by, bz + 0.04], "style": "star", "size": 0.42, "frames": 6, "freeze": 3, "shake": 0.04, "shakeDur": 0.6,
             "flash": 0.6, "color": "#ff5a48", "ink": "#3a0808"},
            # Экран погас.
            {"t": E.T_BOOM, "at": [sx, sy, sz + 0.05], "style": "lines", "size": 0.3, "frames": 5, "shake": 0.02, "shakeDur": 0.4, "flash": 0.3},
        ],
        "smears": [
            # Разгон таймера — вертушка-диск на 3 кадра поверх цифр.
            {"t": E.T_TIMER, "kind": "disc", "at": [lx, ly - E.LIMIT_H * 0.29, lz + 0.03], "normal": [0, 0, 1], "size": 0.14, "frames": 3,
             "colors": ["#f2a93b", "#2a2a33"]},
            # Бросок «бана» справа — полоса скорости.
            {"t": E.T_BAN - 0.1, "kind": "streak", "from": [bx + 1.5, by + 0.08, bz], "to": [bx + 0.05, by, bz], "size": 0.32, "frames": 3},
        ],
        "camera": [{"t": E.T_HIT, "dur": 0.9, "kind": "dutch_low", "subject": [0.0, T + 0.2, E.LIMIT_FRONT_Z], "side": -1, "dist": 1.55,
                    "height": 0.12, "fov": 46, "aim": 0.9, "roll": -10}],
    }


def build_spec() -> dict:
    return {"width": 1080, "height": 1920, "fps": FPS, "duration": DUR, "environment": E.environment(), "lights": E.lights(),
            "objects": E.set_objects(), "camera": camera(), "characters": [claude()], "animation": animation(),
            "quality": {"shadows": True, "shadowSize": 2048, "antialias": True}}


def main() -> int:
    import meme3d_apache_mix as M
    import meme3d_contacts as C

    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir")
    ap.add_argument("--preview")
    ap.add_argument("--shots", action="store_true")
    ap.add_argument("--checks", action="store_true")
    ap.add_argument("--small", action="store_true")
    ap.add_argument("--gl", default="gpu")
    ap.add_argument("--skip-render", action="store_true")
    ap.add_argument("--no-build", action="store_true")
    a = ap.parse_args()
    os.environ.setdefault("MOTION_PACKS_DIR", str(P1.PACKS))
    out = Path(a.out_dir).resolve()
    work = out / "work"
    work.mkdir(parents=True, exist_ok=True)
    spec = build_spec()
    if a.small:
        spec["width"], spec["height"] = 540, 960
        spec["quality"]["shadowSize"] = 1024
    sp = work / "scene.json"
    sp.write_text(json.dumps(spec, ensure_ascii=False), "utf-8")
    if not a.no_build:
        P1._run(["npm", "run", "build:scene3d"], "сборка движка", cwd=ROOT, shell=sys.platform == "win32")
    render = ["node", str(ROOT / "node" / "scene3d" / "render.mjs"), "--spec", str(sp), "--packs", str(P1.PACKS), "--gl", a.gl, "--workers", "1"]
    if a.checks:
        res = C.check(render, work, E.CONTACT_CHARS, E.CONTACT_TARGETS, DUR, FPS)
        print(json.dumps({k: v for k, v in res.items() if k != "bad"}, ensure_ascii=False, indent=1))
        return 1 if res["frames_bad"] else 0
    if a.preview or a.shots:
        times = a.preview or ",".join(f"{(s0 + s1) / 2:.2f}" for s0, s1, _ in E.SHOTS)
        prev = work / "preview"
        shutil.rmtree(prev, ignore_errors=True)
        r = P1._run([*render, "--preview", times, "--preview-dir", str(prev)], "превью")
        print(r.stdout.strip().splitlines()[-1][:300])
        return 0
    return M.release(render, work, out, skip_render=a.skip_render)


if __name__ == "__main__":
    sys.exit(main())
