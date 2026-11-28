"""Мем «Апач» — хореография, камера и запуск (разметка и декорации — meme3d_apache.py; подписи, выпуск, листы —
meme3d_apache_mix.py).

    python tools/meme3d_apache_anim.py D:/vvf-offload/memes/apache --shots [--gl swiftshader]   # по кадру с плана
    python tools/meme3d_apache_anim.py D:/vvf-offload/memes/apache --checks                     # проникновения
    python tools/meme3d_apache_anim.py D:/vvf-offload/memes/apache                              # проверка + ролик

Принципы (spec.animation): все «на двойках», холды в позах; упреждение — Клодик приседает перед подскоком и
отшатывается с замахом, вертолёт перед броском в стекло отходит назад (meme3d_apache.heli); удар стекла и взрыв
монитора — завитки/звезда, стоп-кадр 3 кадра, тряска и вспышка; смазы — вертушка на разгоне стволов, полоса на броске
вертолёта; камера по событию — низкий голландский угол на появлении вертолёта; захлёст — волосы юзера.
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


# --------------------------------------------------------------------------- Клодик


def claude() -> dict:
    s = SH
    p = [{"t": 0, "lean": 8, "tilt": 0, "turn": 0, "hop": 0, "squash": 1.0, "armL": "type", "armR": "type", "type": 1, "shake": 0, "grey": 0, "deflate": 0}]
    # Хайп: печатает, на ударных подпрыгивает (присед-замах — прыжки слоя), ручки вверх «ЕСТЬ!».
    p += [{"t": 2.55, "dur": 0.12, "hold": 0.3, "type": 0, "lean": 0, "armL": "up", "armR": "up"},
          {"t": 3.6, "dur": 0.12, "hold": 0.2, "armL": "wave", "armR": "up", "tilt": 8},
          {"t": 4.4, "dur": 0.12, "hold": 0.3, "armL": "up", "armR": "wave", "tilt": -8},
          {"t": 5.15, "dur": 0.15, "hold": 0.3, "armL": "clasp", "armR": "clasp", "tilt": 0, "lean": -4}]
    # Звезда: показывает ручкой в окно; желание — ручки сложены, глаза закрыты, холд.
    p += [{"t": 6.35, "dur": 0.12, "antic": 0.3, "hold": 0.6, "armR": "point", "armL": "rest", "turn": -40, "lean": -8},
          {"t": 7.6, "dur": 0.15, "hold": 0.9, "armL": "clasp", "armR": "clasp", "turn": -8, "lean": 4}]
    # Вертолёт: оборачивается к окну, отшатывается с замахом, трясётся.
    p += [{"t": 9.3, "dur": 0.15, "hold": 0.4, "turn": -55, "armL": "rest", "armR": "rest", "lean": 0},
          {"t": E.T_BREAK + 0.05, "dur": 0.1, "antic": {"amount": 0.4, "crouch": 0.85}, "overshoot": 0.2, "hold": 0.3, "lean": -22, "armL": "up", "armR": "up",
           "shake": 0.6},
          {"t": 16.25, "dur": 0.1, "hold": 0.4, "lean": -12, "armL": "facepalm", "armR": "facepalm", "shake": 0.9},
          {"t": 17.2, "dur": 0.12, "hold": 0.4, "squash": 0.8, "armL": "cross", "armR": "cross", "shake": 0.5}]
    # Седеет и сдувается: лимит.
    p += [{"t": E.T_GREY, "ease": "step", "shake": 0, "squash": 1.0},
          {"t": E.T_GREY + 0.35, "ease": "outCubic", "grey": 1, "deflate": 1, "lean": 6, "armL": "down", "armR": "down", "hold": 1.5}]
    face = [{"t": 0, "expr": "working", "look": [-0.3, 0.1]}, {"t": 2.55, "expr": "happy", "look": [0, 0.2]},
            {"t": 5.2, "expr": "dreamy", "look": [0, 0.3]}, {"t": 6.3, "expr": "surprised", "look": [0.5, 0.5]},
            {"t": 7.6, "expr": "sleep"}, {"t": 8.8, "expr": "neutral", "look": [0.6, 0.3]}, {"t": 9.3, "expr": "surprised", "look": [0.6, 0.3]},
            {"t": E.T_BREAK, "expr": "shocked", "look": [0.6, 0.3]}, {"t": 16.2, "expr": "shocked", "look": [0, 0]},
            {"t": E.T_BOOM, "expr": "hurt"}, {"t": E.T_GREY, "expr": "ko"}]
    ch = H.hero(p, face, None, [1.3, 3.1, 4.9, 8.4, 12.0, 14.0], position=E.CLAUDE, yaw=E.CLAUDE_YAW, width=E.W_CLAUDE, label="Claude", char_id="claude",
                seed=7, glow=0.3, headset=True, step_fps=15)
    # Ночной синий свет «съедает» терракоту до розового — корпус насыщеннее.
    ch["critter"]["body"], ch["critter"]["shade"] = "#e5652f", "#b84a22"
    ch["plantFeet"] = True
    return ch


# --------------------------------------------------------------------------- юзер


def user() -> dict:
    p = [{"t": 0, "lean": 4, "nod": 0, "tilt": 0, "turn": 0, "rise": 0, "squash": 1.0}]
    # Хайп: кивает в такт, всё ближе к монитору.
    for i, t in enumerate((0.4, 0.9, 1.45, 2.0, 2.9, 3.6, 4.4)):
        p.append({"t": t, "dur": 0.1, "hold": 0.2, "nod": 10 if i % 2 == 0 else 2, "lean": 6 + i})
    # Мечтает: голова вверх, глаза закрыты; звезда — смотрит в окно.
    p += [{"t": 5.25, "dur": 0.2, "hold": 0.6, "nod": -10, "lean": 0, "tilt": 6},
          {"t": 6.2, "dur": 0.15, "hold": 1.0, "nod": -16, "turn": -20, "tilt": 0},
          {"t": 7.65, "dur": 0.2, "hold": 0.8, "nod": -6, "turn": 0}]
    # Вертолёт: поворачивается к окну, на ударе — отшатнулся (замах вперёд), голова в плечи, дрожит.
    p += [{"t": 9.3, "dur": 0.2, "hold": 0.4, "turn": -18, "nod": -4},
          {"t": E.T_BREAK + 0.05, "dur": 0.1, "antic": 0.4, "overshoot": 0.2, "hold": 0.3, "lean": -14, "nod": -8, "squash": 0.94}]
    t, i = 11.0, 0
    while t < DUR - 0.1:
        p.append({"t": round(t, 3), "ease": "step", "tilt": 2.5 if i % 2 else -2.5})
        t += 2 / 15
        i += 1
    face = [{"t": 0, "expr": "smug", "look": [0, -0.1]}, {"t": 5.2, "expr": "closed"}, {"t": 6.2, "expr": "wide", "look": [0.2, 0.6]},
            {"t": 7.6, "expr": "closed"}, {"t": 8.9, "expr": "stare", "look": [0.5, 0.3]}, {"t": E.T_BREAK, "expr": "wide", "look": [0.4, 0.3]}]
    # Рот: «кричит без звука» — с удара открыт, в ужасе шире.
    vals = []
    for k in range(int(DUR * FPS) + 2):
        tt = k / FPS
        v = 0.0
        if tt >= E.T_BREAK:
            v = 0.55 + (0.35 if 14.5 <= tt < 15.3 or tt >= E.T_BOOM else 0.0) + 0.08 * ((k // 2) % 2)
        if 1.0 <= tt < 1.4 or 3.6 <= tt < 3.9:  # «йес!» на хайпе
            v = 0.5
        vals.append(round(v, 3))
    return {"id": "user", "style": "meme_user", "width": E.W_USER, "position": E.USER, "yaw": E.USER_YAW, "pose": p, "face": face,
            "blinks": [2.3, 4.0, 9.0, 12.2], "autoBlink": False, "voice": {"fps": FPS, "start": 0, "values": vals, "gain": 1.0},
            "teeth": [{"t0": E.T_BREAK, "t1": DUR}], "seed": 5, "torso": 0.45}


# --------------------------------------------------------------------------- камера


def camera() -> dict:
    keys: list[dict] = []
    used: list[str] = []
    ux, uy, uz = E.USER
    head = [ux, uy + 0.235 + 0.16, uz]
    cx, cy, cz = E.CLAUDE
    gx, gy, gz = E.HELI_GUN_TIP
    hx, hy, hz = E.HELI_HOVER
    sx, sy, sz = E.SCREEN_C

    def shot(name, A, B=None, fov=38.0, dof=0.3, roll=0.0, ease="linear"):
        used.append(name)
        t0, t1 = SH[name]
        B = B or A
        k0 = {"t": t0, "position": A[0], "target": A[1], "fov": fov, "dof": dof, "roll": roll, "ease": ease}
        if keys:
            k0["cut"] = True
        keys.append(k0)
        keys.append({"t": round(t1 - 0.001, 3), "position": B[0], "target": B[1], "fov": fov, "dof": dof, "roll": B[2] if len(B) > 2 else roll, "ease": ease})

    def front(pt, yaw, dist, up=0.0, side=0.0):
        """Точка перед лицом (по направлению взгляда yaw) — камера «со стороны того, на что смотрят»."""
        a = math.radians(yaw)
        return [pt[0] + math.sin(a) * dist + math.cos(a) * side, pt[1] + up, pt[2] + math.cos(a) * dist - math.sin(a) * side]

    def push(A, k):
        p, g = A[0], A[1]
        return ([p[i] + (g[i] - p[i]) * k for i in range(3)], g)

    WIDE = ([0.05, T + 0.72, 1.3], [-0.05, T + 0.18, -0.2])
    shot("wide", WIDE, push(WIDE, 0.12), fov=46)
    MON = ([sx + 0.06, sy - 0.02, sz + 0.85], [sx, sy, sz])
    shot("monitor", MON, push(MON, 0.25), fov=34)
    # Лицо юзера — со стороны монитора (он смотрит в экран).
    UF = (front(head, E.USER_YAW, 0.8, 0.05, -0.36), head)
    shot("user_dream", UF, push(UF, 0.1), fov=44, dof=0.45)
    WS = ([0.05, T + 0.3, 0.85], [0.55, T + 0.55, -0.62])
    shot("window_star", WS, push(WS, 0.08), fov=42)
    CW = (front([cx, cy, cz], E.CLAUDE_YAW, 1.1, 0.3, 0.1), [cx, cy + 0.12, cz])
    shot("claude_wish", CW, push(CW, 0.15), fov=38, dof=0.5)
    WIN = ([0.38, T + 0.36, 0.62], [0.5, T + 0.45, -0.7])
    shot("window", WIN, push(WIN, 0.1), fov=42)
    HERO = ([0.78, T + 0.06, -0.12], [hx, hy + 0.05, hz], -9)
    shot("heli_hero", HERO, ([0.76, T + 0.05, -0.2], [hx, hy + 0.05, hz], -11), fov=48, roll=-9)
    GT = ([gx + 0.16, gy + 0.12, gz + 0.22], [gx, gy, gz - 0.06])
    shot("gun_top", GT, push(GT, 0.12), fov=36, dof=0.5)
    px, py, pz = hx + 0.2 * E.HELI_L, hy - 0.075 * E.HELI_L, hz + 0.05 * E.HELI_L
    PO = ([0.62, T + 0.5, -0.36], [px, py, pz])
    shot("pods", PO, push(PO, 0.1), fov=36, dof=0.5)
    UF2 = (front(head, E.USER_YAW, 0.75, -0.02, 0.36), head)
    shot("user_fear", UF2, push(UF2, 0.15), fov=44, dof=0.45, roll=4)
    GF = ([gx + 0.12, gy - 0.03, gz + 0.3], [gx, gy, gz])
    shot("gun_front", GF, push(GF, 0.2), fov=36, dof=0.5, roll=-6)
    CF = (front([cx, cy, cz], E.CLAUDE_YAW, 0.8, 0.2, -0.12), [cx, cy + 0.1, cz])
    shot("claude_fear", CF, push(CF, 0.15), fov=36, dof=0.5, roll=5)
    FI = ([1.0, T + 0.4, 0.55], [0.2, T + 0.3, -0.5])
    shot("fire", FI, push(FI, 0.08), fov=44, roll=-4)
    BO = ([sx + 0.25, sy + 0.02, sz + 0.75], [sx, sy, sz])
    shot("boom", BO, push(BO, 0.1), fov=38)
    FN = ([0.22, T + 0.6, 1.15], [0.08, T + 0.2, -0.25])
    shot("final", FN, push(FN, 0.1), fov=46)
    if used != [n for _a, _b, n in E.SHOTS]:
        raise SystemExit(f"камера не совпадает с планами: {sorted(set(SH) ^ set(used))}")
    keys[-1]["t"] = DUR
    return {"fov": 40, "keys": keys, "clamp": False}


def animation() -> dict:
    sx, sy, sz = E.SCREEN_C
    gx, gy, gz = E.HELI_GUN_TIP
    return {
        "fps": FPS, "on": 2,
        "characters": {"user": {"overlapDefaults": {"lag": 3, "push": 120, "max": 22}},
                       "claude": {"jumps": [{"t": t, "height": 0.16, "up": 0.14, "hang": 3, "down": 0.1} for t in (1.1, 3.3, 4.1)]}},
        # Удары: стекло (вертолёт носом), монитор (взрыв) — стоп-кадр, тряска, вспышка; сноп на старте стрельбы.
        "impacts": [
            {"t": E.T_BREAK, "at": [E.WIN_CX, T + 0.4, E.WALL_Z + 0.05], "style": "lines", "size": 0.7, "frames": 6, "freeze": 3, "shake": 0.03,
             "shakeDur": 0.5, "flash": 0.5},
            {"t": E.T_BOOM, "at": [sx, sy, sz + 0.06], "style": "star", "size": 0.32, "frames": 8, "freeze": 3, "shake": 0.04, "shakeDur": 0.7,
             "flash": 0.8, "color": "#ffd36a", "ink": "#3a1608"},
            {"t": E.FIRE[0][0], "at": [gx, gy, gz + 0.05], "style": "swirl", "size": 0.18, "frames": 4, "shake": 0.008, "shakeDur": 1.0},
        ],
        # Смазы: вертушка на разгоне стволов (подмена на 3 кадра), полоса на броске вертолёта в окно.
        "smears": [
            {"t": E.T_GUN + 0.5, "kind": "disc", "at": [gx, gy, gz - 0.02], "normal": [0, 0, 1], "size": 0.1, "frames": 3, "colors": ["#2a2c30", "#c8c8cc"]},
            {"t": E.T_BREAK - 0.1, "kind": "streak", "from": [E.WIN_CX, T + 0.45, -1.7], "to": [E.WIN_CX, T + 0.42, -0.75], "size": 0.35, "frames": 3},
        ],
        # Камера по событию: появление вертолёта — низкий голландский угол на 0.9 с.
        "camera": [{"t": E.T_BREAK, "dur": 0.9, "kind": "dutch_low", "subject": [E.WIN_CX, T + 0.2, E.WALL_Z], "side": -1, "dist": 0.9, "height": 0.06,
                    "fov": 46, "aim": 0.9}],
    }


def build_spec() -> dict:
    return {"width": 1080, "height": 1920, "fps": FPS, "duration": DUR, "environment": E.environment(), "lights": E.lights(),
            "objects": E.set_objects(), "camera": camera(), "characters": [claude(), user()], "animation": animation(),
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
        res = C.check(render, work, E.CONTACT_CHARS, E.CONTACT_TARGETS + E.CONTACT_CHARS, DUR, FPS)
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
