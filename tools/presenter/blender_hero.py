"""Ведущая играет задание (app/presenter_cues.py) в Blender: кадры PNG с альфой, «на двойках» при 30 к/с.

    blender -b --factory-startup -P blender_hero.py -- --cues cues.json --scene hero_v.blend --out ПАПКА
        --from 0 --to 300 [--step 2]

Кадр — ``ПАПКА/00042.png``; готовый (больше 1 КБ) не перерисовывается — упавший рендер продолжается с того же места.
В stdout — ``PROGRESS n всего``. Куски можно рисовать разными процессами: пружины головы и корпуса считаются с начала
голоса, волосы разгоняются за 2.5 с до первого кадра куска, на стыке скачка нет.

Игра — одобренная v5 (hero_vroid/src/hero_v.py): голова и корпус на пружинах, дыхание, волосы — Верле с телом как
препятствием, жест проходит перед телом, кисть отстаёт от руки.
"""
import argparse
import json
import math
import os
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Euler, Quaternion, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
_ap = argparse.ArgumentParser()
_ap.add_argument("--cues", required=True)
_ap.add_argument("--scene", required=True)
_ap.add_argument("--out", required=True)
_ap.add_argument("--from", dest="f0", type=int, required=True)
_ap.add_argument("--to", dest="f1", type=int, required=True)
_ap.add_argument("--step", type=int, default=2)
A = _ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
with open(A.cues, encoding="utf-8") as _fh:
    CUES = json.load(_fh)
os.makedirs(A.out, exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=str(Path(A.scene).resolve()))

import hero_rig as R  # noqa: E402 - читает открытую сцену
import hero_stage  # noqa: E402

FPS = 30
H = 1 / FPS
DEG = 180 / math.pi
N = A.f1 + 2
sc, face_sun = hero_stage.setup(CUES["size"], CUES["cam_v"], CUES.get("samples_v", 20))
arm, Q = R.arm, R.quat
FACE_SUN = Euler((math.radians(60), 0, math.radians(-22))).to_quaternion()
LIPS, TALK, LOOK = np.array(CUES["lips"]), CUES["talk"], CUES["look"]


def ss(x):
    return 0 if x <= 0 else 1 if x >= 1 else x * x * (3 - 2 * x)


def env(t, q):
    i, o = q.get("in", .30), q.get("out", .32)
    return ss((t - q["a"]) / i) * (1 - ss((t - q["b"] + o) / o))


def emotions_at(t):
    out = {}
    for q in CUES["emotions"]:
        v = env(t, q) * q.get("w", 1)
        if v > 0:
            out[q["k"]] = max(out.get(q["k"], 0), v)
    return out


def nod(t):
    return sum(q.get("k", 1) * math.exp(-((t - q["t"]) / .11) ** 2) for q in CUES.get("nods", []) if abs(t - q["t"]) < .6)


# ---- пружины: голова быстрая, с небольшим перелётом; корпус позже и медленнее
def spring(target, k, z, sub=4):
    c = 2 * z * math.sqrt(k)
    y = target[0].copy() * 0
    v = y * 0
    out = np.zeros_like(target)
    for f in range(len(target)):
        for _ in range(sub):
            v += (k * (target[f] - y) - c * v) * H / sub
            y = y + v * H / sub
        out[f] = y
    return out


_times = np.arange(N) * H
_target = np.zeros((N, 6))
for _q in CUES["acts"]:
    _target[_times >= _q[0]] = _q[1:]
_lag = int(.07 * FPS)
HEAD = spring(_target[:, :3], 115, .62)
BODY = spring(np.vstack([np.repeat(_target[:1, 3:], _lag, 0), _target[:-_lag, 3:]]), 48, .66)


# ---- жесты: у каждой руки очередь «поза → покой → поза»
def hand_sequence(side):
    mine = sorted([g for g in CUES["gestures"] if g.get("side", "R") == side], key=lambda g: g["a"])
    out = [(-9, None)]
    for i, g in enumerate(mine):
        out.append((g["a"], g))
        if i + 1 >= len(mine) or mine[i + 1]["a"] - g["b"] > .25:
            out.append((g["b"], None))
    return out


HANDS = {"R": hand_sequence("R"), "L": hand_sequence("L")}


def hand_at(side, t):
    """→ (прошлый жест, текущий, доля перехода, секунд с начала перехода, его длина)."""
    seq = HANDS[side]
    i = max(k for k, x in enumerate(seq) if x[0] <= t) if t >= -9 else 0
    t0, g = seq[i]
    before = seq[i - 1][1] if i else None
    d = .30 if g else .36
    return before, g, ss((t - t0) / d), t - t0, d


def hand_pose(side, g, t):
    if g is None:
        return R.gesture("Relax", side)
    k = g["k"]
    if k == "Wave":
        wag = 11 * math.sin((t - g["a"]) * 9)
    elif g.get("wag"):
        wag = 6 * math.sin((t - g["a"]) * 11)
    else:
        wag = 1.8 * math.sin(t * 2.7 + (side == "L")) + 7 * nod(t)
    pose = R.gesture(k, side, wag)
    if k == "Wave":
        name = f"J_Bip_{side}_Hand"
        pose[name] = Q(("Y", -9 * math.sin((t - g["a"]) * 9 - .7))) @ pose[name]
    return pose


# ---- тело: наклоны, дыхание, положение головы — нужны и кадру, и физике волос на каждом шаге
def head_at(f):
    t = f * H
    e = emotions_at(t)
    a = HEAD[f]
    turn = a[0] / 57.3 + .022 * math.sin(t * 1.1) + .014 * math.sin(t * 2.3 + 1)
    roll = a[1] / 57.3 + .022 * math.sin(t * .9)
    pitch = a[2] / 57.3 + .02 * math.sin(t * 1.7) + .11 * nod(t)
    return pitch - .05 * e.get("surprise", 0) + .03 * e.get("sad", 0), roll - .06 * e.get("smirk", 0), turn


HEAD_POSE = np.array([head_at(f) for f in range(N)])
BREATH = CUES.get("breath") or [0]


def breath(t):
    """0…1: вдох в паузе, выдох за время фразы."""
    i = max([k for k, x in enumerate(BREATH) if x <= t], default=0)
    a = BREATH[i]
    n = BREATH[i + 1] if i + 1 < len(BREATH) else a + 4.2

    def out(q):
        return 1 - .92 * ss((q - a) / max(.8, min(4.6, n - a - .45)))

    u = ss((t - (n - .45)) / .45)
    return out(min(t, n - .45)) * (1 - u) + u


def body_at(f):
    """→ (повороты костей, сдвиг таза, масштаб груди, вдох)."""
    t = f * H
    hx, hy, hz = HEAD_POSE[f]
    by, brl, sx = BODY[f]
    b = breath(t)
    moving = min(1, abs(BODY[f, 2] - BODY[max(0, f - 3), 2]) / .004)
    turns = {
        "J_Bip_C_Neck": Q(("X", hx * DEG * .35 + .7 * b), ("Y", hy * DEG * .35), ("Z", hz * DEG * .35)),
        "J_Bip_C_Head": Q(("X", hx * DEG * .65 + .5 * b), ("Y", hy * DEG * .65), ("Z", hz * DEG * .65)),
        "J_Bip_C_UpperChest": Q(("X", .8 - 2.3 * b + 1.2 * nod(t)), ("Y", brl * .5), ("Z", by * .5)),
        "J_Bip_C_Spine": Q(("X", .3 - .6 * b), ("Y", .8 * math.sin(t * 1.1 - .4) + brl * .5),
                           ("Z", 1.2 * math.sin(t * .9 - .3) + by * .5)),
    }
    hips = Vector((sx * 1.3, 0, .005 * nod(t) - .004 * moving + .0022 * b))
    return turns, hips, Vector((1 + .012 * b, 1 + .013 * b, 1 + .034 * b)), b


SPINE = ["J_Bip_C_Hips", "J_Bip_C_Spine", "J_Bip_C_Chest", "J_Bip_C_UpperChest", "J_Bip_C_Neck", "J_Bip_C_Head"]
SPINE_REST = [arm.data.bones[n].head_local.copy() for n in SPINE]
CHEST_REST, HEAD_REST = SPINE_REST[3], SPINE_REST[5]
for _n in ("J_Bip_C_Neck", "J_Bip_L_Shoulder", "J_Bip_R_Shoulder", "J_Sec_C_Hood_01", "J_Sec_L_HoodString1_01",
           "J_Sec_R_HoodString1_01", "J_Sec_L_Bust1", "J_Sec_R_Bust1"):
    if _n in arm.data.bones:
        arm.data.bones[_n].inherit_scale = "NONE"  # грудь дышит масштабом — шея, плечи и одежда не раздуваются


def fk(f):
    """Где голова и грудь на кадре: ``((место, поворот) головы, (место, поворот) груди)`` — без Blender."""
    turns, hips, scale, _b = body_at(f)
    rot = Quaternion()
    at = SPINE_REST[0] + hips
    out = {}
    for i, n in enumerate(SPINE):
        if i:
            v = SPINE_REST[i] - SPINE_REST[i - 1]
            if SPINE[i - 1] == "J_Bip_C_UpperChest":
                rest = R.REST[SPINE[i - 1]]
                loc = rest.inverted() @ v
                v = rest @ Vector((loc.x * scale.x, loc.y * scale.y, loc.z * scale.z))
            at = at + rot @ v
        rot = rot @ turns.get(n, Quaternion())
        out[n] = (at.copy(), rot.copy())
    return out["J_Bip_C_Head"], out["J_Bip_C_UpperChest"]


# ---- волосы: цепочки Верле; торс и куртка в покое — препятствие (в системе груди)
_body = bpy.data.objects["Body"].data
_verts = [v.co.copy() for v in _body.vertices]
TORSO = BVHTree.FromPolygons(_verts, [tuple(p.vertices) for p in _body.polygons
                                      if all(1.0 < _verts[i].z < 1.45 and abs(_verts[i].x) < .185 for i in p.vertices)])
# вид пряди: частота у корня и кончика (Гц), затухание, вес тяжести, предел отхода от покоя (градусы)
HAIR = {"long": (3.9, 2.9, .24, .55, 26), "bang": (4.4, 3.5, .22, .10, 16), "top": (6.5, 5.5, .20, .05, 10)}


def torso_gap(p):
    """Расстояние до тела со знаком и нормаль; далеко — ``(None, None)``."""
    at, normal, _i, dist = TORSO.find_nearest(p)
    if at is None or dist >= .07:
        return None, None
    return (p - at).dot(normal), normal


def hair_chains():
    out = []
    for b in arm.data.bones:
        if "Sec_Hair1_" not in b.name or not (b.parent is None or "Hair" not in b.parent.name):
            continue
        bones = [b]
        while bones[-1].children and "end" not in bones[-1].children[0].name.lower():
            bones.append(bones[-1].children[0])
        rest = [x.head_local.copy() for x in bones] + [bones[-1].tail_local.copy()]
        n = len(bones)
        kind = "long" if n >= 5 else "top" if rest[0].z > 1.6 else "bang"
        root, tip, damp, weight, limit = HAIR[kind]
        gaps = []
        for x in rest:
            v = torso_gap(x)[0]
            gaps.append(None if v is None or v < .001 else min(.013, v))
        out.append({"names": [x.name for x in bones], "rest": rest, "kind": kind, "damp": damp, "weight": weight,
                    "stiff": [(2 * math.pi * (root + (tip - root) * i / max(1, n - 1))) ** 2 for i in range(n)],
                    "gaps": gaps if kind == "long" else [None] * (n + 1),
                    "phase": rest[0].x * 23 + rest[0].y * 11, "limit": math.radians(limit)})
    return out


CHAINS = hair_chains()
SUB = 4
HS = H / SUB


def wind(t, ph, z):
    """Лёгкий сквозняк: ровный, с редкими порывами."""
    gust = max(0, math.sin(t * .43 + .6) * math.sin(t * .19 + 2.1)) ** 2
    return Vector((.34 * math.sin(t * 1.25 + ph * .35) + .16 * math.sin(t * 2.6 + ph) + 1.15 * gust,
                   .20 * math.sin(t * 1.05 + ph * .5) - .25 * gust, 0)) * (.4 + z)


def hair_start(f):
    (at, rot), _chest = fk(f)
    for c in CHAINS:
        c["p"] = [at + rot @ (x - HEAD_REST) for x in c["rest"]]
        c["o"] = [x.copy() for x in c["p"]]


def hair_step(f):
    a0, a1 = fk(max(0, f - 1)), fk(f)
    for s in range(1, SUB + 1):
        u = s / SUB
        head, head_rot = a0[0][0].lerp(a1[0][0], u), a0[0][1].slerp(a1[0][1], u)
        chest, chest_rot = a0[1][0].lerp(a1[1][0], u), a0[1][1].slerp(a1[1][1], u)
        chest_inv = chest_rot.inverted()
        t = (f - 1 + u) * H
        for c in CHAINS:
            p, o, rest = c["p"], c["o"], c["rest"]
            n = len(rest) - 1
            p[0] = head + head_rot @ (rest[0] - HEAD_REST)
            o[0] = p[0].copy()
            parent = head_rot
            c["q"] = []
            for i in range(1, n + 1):
                bone = rest[i] - rest[i - 1]
                length, k, z = bone.length, c["stiff"][i - 1], i / n
                want = ((parent @ bone) * (1 - c["weight"]) + bone * c["weight"]).normalized() * length
                speed = (p[i] - o[i]) / HS
                force = ((p[i - 1] + want - p[i]) * k - speed * (2 * c["damp"] * math.sqrt(k))
                         + wind(t, c["phase"] + i * .8, z) * (.55 if c["kind"] == "long" else .28))
                new = p[i] + (p[i] - o[i]) + force * HS * HS
                o[i] = p[i].copy()
                d = new - p[i - 1]
                rest_dir = (parent @ bone).normalized()
                angle = rest_dir.angle(d, 0)
                if angle > c["limit"]:
                    d = rest_dir.lerp(d.normalized(), c["limit"] / angle).normalized()
                    o[i] = o[i].lerp(p[i - 1] + d * length, .5)
                new = p[i - 1] + d.normalized() * length
                gap = c["gaps"][i]
                if gap is not None:
                    for _ in range(2):
                        dist, normal = torso_gap(CHEST_REST + chest_inv @ (new - chest))
                        if dist is not None and dist < gap:
                            new = new + chest_rot @ (normal * (gap - dist))
                            new = p[i - 1] + (new - p[i - 1]).normalized() * length
                            o[i] = o[i].lerp(new, .25)
                p[i] = new
                turned = rest_dir.rotation_difference((new - p[i - 1]).normalized()) @ parent
                c["q"].append(parent.inverted() @ turned)
                parent = turned


# ---- кадр
def pose_arms(t, brl, inhale):
    lift = -.6 + 3.0 * inhale
    for side, s in (("L", 1), ("R", -1)):
        before, g, u, dt, d = hand_at(side, t)
        up = (u if g else 1 - u) if (g or before) else 0
        shrug = 6 if (g and g["k"] == "Shrug") else 3
        R.turn(f"J_Bip_{side}_Shoulder", Q(("Y", -s * (lift + shrug * up))))
        a, b = hand_pose(side, before, t), hand_pose(side, g, t)
        pose = R.blend(a, b, u)
        if (g is None) != (before is None):  # вверх и вниз — перед телом, а не вбок
            mid = R.arm_pose(side, 66, 26, 92, -34, eax=(0, -.42, -1))
            for n in mid:
                pose[n] = a[n].slerp(mid[n], u).slerp(mid[n].slerp(b[n], u), u)
        sway = 1.6 * math.sin(t * 2.2 + .5 + s * .4) + 1.5 * brl * s * (1 - up)
        upper, wrist = f"J_Bip_{side}_UpperArm", f"J_Bip_{side}_Hand"
        pose[upper] = Q(("Y", s * sway * .6)) @ pose[upper]
        if g or before:  # кисть отстаёт от руки, потом успокаивается
            late = (ss(dt / d) - ss((dt - .08) / d)) * (1 if g else -1)
            after = max(0, dt - d)
            settle = 7 * math.exp(-after * 7) * math.sin(after * 16) * (1 if g else 0)
            pose[wrist] = Q(("Y", s * (38 * late - settle))) @ pose[wrist]
        R.apply(pose)


def pose_ears_and_tail(t, em):
    twitch = sum(max(0, 1 - abs(t - x) / .13) for x in CUES.get("ears", []))
    mood = -6 * em.get("surprise", 0) + 13 * em.get("sad", 0) + 7 * em.get("angry", 0)
    for side, s in (("L", 1), ("R", -1)):
        R.turn(f"ear_{side}_0", Q(("Y", s * (1.6 * math.sin(t * 2 + s) + 12 * twitch + mood))))
        R.turn(f"ear_{side}_1", Q(("Y", s * (1.6 * math.sin(t * 2 - .6 + s) + 10 * twitch + mood * .6))))
    for i in range(7):
        R.turn(f"tail_{i}", Q(("Y", 5 * math.sin(t * 1.6 - i * .55)), ("Z", 3 * math.sin(t * 1.2 - i * .5))))


def eyes_at(t, em):
    """→ (моргание, (взгляд x, y))."""
    blink = max([0] + [max(0, 1 - abs(t - b) / .10) for b in CUES.get("blinks", [])]) if em.get("happy", 0) < .05 else 0
    x = y = 0
    for q in CUES.get("gaze", []):
        v = env(t, {**q, "in": .12, "out": .12})
        x += v * q.get("x", 0)
        y += v * q.get("y", 0)
    past = [q for q in LOOK if q[0] <= t]
    now = past[-1] if past else [0, 0, 0]
    old = past[-2] if len(past) > 1 else [0, 0, 0]
    u = ss((t - now[0]) / .07)
    return min(1, blink * 1.25), (x + old[1] * (1 - u) + now[1] * u, y + old[2] * (1 - u) + now[2] * u)


def pose_frame(f):
    t = f * H
    hx, hy, hz = HEAD_POSE[f]
    by, brl, _sx = BODY[f]
    em = emotions_at(t)
    em["lift"] = min(.6, .55 * nod(t))
    turns, hips, scale, inhale = body_at(f)
    R.apply(turns)
    arm.pose.bones["J_Bip_C_Hips"].location = R.REST["J_Bip_C_Hips"].inverted() @ hips
    arm.pose.bones["J_Bip_C_UpperChest"].scale = scale
    pose_arms(t, brl, inhale)
    pose_ears_and_tail(t, em)
    for c in CHAINS:
        R.apply(dict(zip(c["names"], c["q"])))
    k = min(f, len(LIPS) - 1)
    blink, look = eyes_at(t, em)
    R.face(em, dict(zip("AIUEO", LIPS[k])), blink, look, TALK[k])
    face_sun.rotation_euler = (Q(("X", hx * DEG * .8), ("Y", hy * DEG), ("Z", hz * DEG + by)) @ FACE_SUN).to_euler()
    bpy.context.view_layer.update()


def main():
    todo = [f for f in range(A.f0, A.f1) if (f - A.f0) % A.step == 0]
    first = max(0, A.f0 - 75)
    hair_start(first)
    done = 0
    for f in range(first, A.f1):
        hair_step(f)
        if f < A.f0 or (f - A.f0) % A.step:
            continue
        path = Path(A.out) / f"{f:05d}.png"
        if not (path.is_file() and path.stat().st_size > 1000):
            pose_frame(f)
            tmp = path.with_name(f"part-{path.name}")  # обрыв посреди записи не оставит битый кадр
            sc.render.filepath = str(tmp)
            bpy.ops.render.render(write_still=True)
            os.replace(tmp, path)
        done += 1
        print(f"PROGRESS {done} {len(todo)}", flush=True)


main()
