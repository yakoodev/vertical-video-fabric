"""Прыжок «Его» («прыг-скок») — из настоящих клипов Quaternius UAL (CC0, тот же скелет, что у he.glb), перетаймленных
под жуть, с жутким слоем поверх. Без Блендера: всё считается кодом и пишется в GLB «только анимации».

База (у каждой кости в каждом кадре — поза из клипов, Т-позе взяться неоткуда):
    стойка  — Zombie_Idle_Loop (сутулый, руки висят);
    antic   — из стойки в присед Jump_Start[0] (дольше обычного, медленно);
    hold    — присед замирает 3–4 кадра с мелкой дрожью;
    launch  — Jump_Start 0 → 0.17 с за 2 кадра (рывок);
    air     — Jump_Loop (не «плавает»: короткий полёт, честная парабола), к концу — к Jump_Land[0];
    land    — Jump_Land 0 → 0.2 с за кадр-два (глубокий присед удара) и держим;
    recover — остаток Jump_Land рывками, потом обратно в Zombie_Idle_Loop.
Жуткий слой (только несколько костей): голова набок и дёргается, руки — к безвольным рукам зомби и отстают в полёте,
торс чуть неестественно скручен; в полёте корпус доворачивается, после приземления — назад рывками.

``build(plans, out)`` → he_hops.glb (клип на план: имя Plan.name) + для сцены: путь корня (path), курс (facing),
моменты приземлений (тряска камеры и пыль).

    python tools/psx_chars/he_hop.py   — клип «HE_TEST» (два прыжка, 4 с)
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from gltf_anim import Clip, Rig, blend_pose, qaxis, qeuler, qinv, qmul, qrot, qslerp, write_anim_glb  # noqa: E402

REPO = HERE.parents[1]
HE = REPO / "node" / "scene3d" / "assets" / "abaddon" / "he.glb"
OUT = REPO / "node" / "scene3d" / "assets" / "abaddon" / "he_hops.glb"
UAL1 = Path(r"D:\vvf-offload\packs3d\quaternius-animations\UAL1_Standard.glb")
UAL2 = Path(r"D:\vvf-offload\packs3d\quaternius-animations\UAL2_Standard.glb")
FPS = 30
ARMS = [f"{b}_{s}" for b in ("clavicle", "upperarm", "lowerarm", "hand") for s in "lr"]
FINGERS = [f"{f}_0{i}{'_leaf' if i == 4 else ''}_{s}" for f in ("index", "middle", "ring", "pinky", "thumb")
           for i in range(1, 5) for s in "lr"]


def ease_io(u):
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


def ease_out(u):
    u = min(1.0, max(0.0, u))
    return 1 - (1 - u) ** 3


def h01(i: int, seed: int = 0) -> float:
    x = math.sin(i * 12.9898 + seed * 78.233) * 43758.5453
    return x - math.floor(x)


class Hop:
    """Один прыжок: start — начало замаха; dst — куда (мир, x z); h — высота дуги (м); spin — доворот корпуса в полёте (°)."""

    def __init__(self, start, dst, antic=0.6, hold=0.24, launch=0.07, air=0.5, h=0.9, land=0.2, recover=0.6,
                 spin=18.0, roll=8.0, tilt=1.0):
        self.start, self.dst = start, dst
        self.antic, self.hold, self.launch, self.air, self.h = antic, hold, launch, air, h
        self.land, self.recover, self.spin, self.roll, self.tilt = land, recover, spin, roll, tilt
        self.t_hold = start + antic
        self.t_launch = self.t_hold + hold
        self.t_off = self.t_launch + launch
        self.t_touch = self.t_off + air
        self.t_rise = self.t_touch + land
        self.end = self.t_rise + recover


class Plan:
    def __init__(self, name, dur, pos, yaw, hops: list[Hop], head_roll=-17.0, seed=1, scale=1.0):
        """pos — [x, z] мира в начале, yaw — курс (°); h прыжков — в метрах сцены."""
        self.name, self.dur, self.pos, self.yaw, self.hops = name, dur, list(pos), yaw, hops
        self.head_roll, self.seed, self.scale = head_roll, seed, scale


class Lib:
    def __init__(self):
        self.rig = Rig(HE)
        self.zombie = Clip(UAL2, "Zombie_Idle_Loop")
        self.js = Clip(UAL1, "Jump_Start")
        self.jl = Clip(UAL1, "Jump_Loop")
        self.jland = Clip(UAL1, "Jump_Land")
        self.ual_pel = Clip(UAL1, "A_TPose").sample(0)[1]
        self.he_pel = self.rig.T["pelvis"].copy()
        self.k = float(np.linalg.norm(self.he_pel) / np.linalg.norm(self.ual_pel))

    def pel(self, p):
        """Таз клипа UAL → таз he.glb (как adaptClip движка)."""
        return self.he_pel + (np.asarray(p) - self.ual_pel) * self.k

    def fk(self, L, pel_local):
        return self.rig.fk(L, pel_local)

    def delta(self, L, pel_local, bone, D):
        """Поворот кости в мировых осях модели (дети следуют)."""
        W, _ = self.fk(L, pel_local)
        par = self.rig.pname[bone]
        L[bone] = qmul(qinv(W[par]), qmul(D, W[bone]))


def plan_clip(plan: Plan, lib: Lib):
    rig = lib.rig
    n = int(round(plan.dur * FPS)) + 1
    ts = [i / FPS for i in range(n)]

    def phase(t):
        for hp in plan.hops:
            if t < hp.start:
                return None, "stand", 0.0
            if t < hp.end:
                if t < hp.t_hold:
                    return hp, "antic", (t - hp.start) / hp.antic
                if t < hp.t_launch:
                    return hp, "hold", (t - hp.t_hold) / hp.hold
                if t < hp.t_off:
                    return hp, "launch", (t - hp.t_launch) / hp.launch
                if t < hp.t_touch:
                    return hp, "air", (t - hp.t_off) / hp.air
                if t < hp.t_rise:
                    return hp, "land", (t - hp.t_touch) / hp.land
                return hp, "recover", (t - hp.t_rise) / hp.recover
        return None, "stand", 0.0

    def root_at(t):
        pos = np.array(plan.pos, float)
        y = 0.0
        for hp in plan.hops:
            if t >= hp.t_touch:
                pos = np.array(hp.dst, float)
            elif t > hp.t_off:
                u = (t - hp.t_off) / hp.air
                pos = pos + (np.array(hp.dst, float) - pos) * u
                y = hp.h * 4 * u * (1 - u)  # честная парабола: быстро вверх, без зависания, камнем вниз
                break
            else:
                break
        return pos, y

    def yaw_at(t):
        """Курс: в полёте доворот, держится при ударе, назад — двумя рывками при подъёме."""
        y = plan.yaw
        for hp in plan.hops:
            if t < hp.t_off:
                break
            if t < hp.t_touch:
                return y + hp.spin * ease_io((t - hp.t_off) / hp.air)
            if t < hp.t_rise:
                return y + hp.spin
            if t < hp.end:
                u = (t - hp.t_rise) / hp.recover
                return y + hp.spin * (1.0 if u < 0.35 else 0.45 if u < 0.7 else 0.0)
        return y

    def twitch(t, amp, rate=1.7, seed=0):
        """Подёргивание: редкие рывки на 2–3 кадра, между ними — неподвижно."""
        k = int(t * rate)
        r = h01(k, plan.seed * 7 + seed)
        t0 = (k + 0.2 + 0.5 * h01(k, plan.seed * 3 + seed + 11)) / rate
        if r < 0.6 and t0 <= t < t0 + 0.1 + 0.07 * (r > 0.3):
            return amp * (h01(k, seed + 5) * 2 - 1)
        return 0.0

    out_rot = {b: [] for b in rig.order if b != "root"}
    out_pel, path, facing, lands = [], [], [], []
    prev_ph = None
    crouch = lib.js.sample(0.0)
    for t in ts:
        hp, ph, u = phase(t)
        Z = lib.zombie.sample(t, loop=True)
        if ph == "stand":
            base = Z
        elif ph == "antic":
            base = blend_pose(Z, crouch, ease_io(u))  # медленно оседает в присед
        elif ph == "hold":
            base = crouch
        elif ph == "launch":
            base = lib.js.sample(0.17 * ease_out(u))  # рывок
        elif ph == "air":
            tl = t - hp.t_off
            a = blend_pose(lib.js.sample(0.17 + 0.25 * min(1, u * 2)), lib.jl.sample(tl, loop=True), ease_io(u * 2.5))
            base = blend_pose(a, lib.jland.sample(0.0), ease_io((u - 0.75) / 0.25)) if u > 0.75 else a
        elif ph == "land":
            base = lib.jland.sample(0.2 * min(1.0, u * 2.5))  # удар: глубокий присед за кадр-два, держим
        else:  # recover: рывками по остатку Jump_Land, потом в зомби
            s = u * 3
            j = int(s)
            k = (j + ease_out(min(1, (s - j) * 2.4))) / 3
            a = lib.jland.sample(0.2 + 0.7 * k)
            base = blend_pose(a, Z, ease_io((u - 0.55) / 0.45)) if u > 0.55 else a
        # все кости — сначала из стойки зомби, поверх — кости клипа (ничего не остаётся в покое)
        L = {b: q.copy() for b, q in Z[0].items()}
        L.update({b: q.copy() for b, q in base[0].items()})
        pel = lib.pel(base[1] if base[1] is not None else Z[1])
        if ph == "hold":  # дрожь в замирании
            pel = pel + np.array([0, 0, 0.006 * math.sin(t * 97)])
        # ---- жуткий слой
        # руки безвольные: к рукам зомби (сильнее в воздухе и при ударе)
        wa = {"stand": 0.0, "antic": 0.4, "hold": 0.4, "launch": 0.6, "air": 0.92, "land": 0.9, "recover": 0.85}[ph]
        if wa:
            for b in ARMS + FINGERS:
                if b in L and b in Z[0]:
                    L[b] = qslerp(L[b], Z[0][b], wa)
        # торс: лёгкий неестественный скрут (медленно «дышит») + крен в полёте
        tw = 9 + 4 * math.sin(t * 1.3 + plan.seed)
        roll = (hp.roll * math.sin(math.pi * u) * hp.tilt) if (hp and ph == "air") else 0.0
        lib.delta(L, pel, "spine_02", qmul(qeuler(y=tw), qeuler(z=roll * 0.6)))
        # руки отстают в полёте: при подъёме тянутся вниз, при падении чуть приподнимаются (≤ 10°), с задержкой
        if ph in ("air", "land"):
            _, y0 = root_at(t - 0.1)
            _, y1 = root_at(t - 0.1 + 1 / FPS)
            vy = (y1 - y0) * FPS
            ang = max(-12.0, min(10.0, -vy * 5.0))  # не выше 10°: руки висят, а не раскидываются в «Т»
            if ph == "land":
                ang = -14.0 * (1 - min(1, u * 2))  # удар — руки хлёстко вниз
            W, _ = lib.fk(L, pel)
            for s in "lr":
                d = qrot(W[f"upperarm_{s}"], [0, 1, 0])
                ax = np.cross(d, [0, 1, 0])
                if np.linalg.norm(ax) > 1e-4:
                    lib.delta(L, pel, f"upperarm_{s}", qaxis(ax, ang))
        # голова: набок, рывки (в стойке и при подъёме сильнее), в приседе — лицом к камере
        jr = twitch(t, 16 if ph in ("stand", "recover") else 7, seed=1)
        jy = twitch(t + 0.37, 14 if ph in ("stand", "recover") else 5, seed=2)
        if ph == "hold":
            jr += 2.5 * math.sin(t * 131)
        hroll = plan.head_roll * (1.4 if ph in ("air", "land") else 1.0)
        hpitch = -10 if ph in ("antic", "hold") else 0
        lib.delta(L, pel, "Head", qmul(qeuler(y=jy), qmul(qeuler(x=hpitch), qeuler(z=hroll + jr))))
        if ph == "land" and prev_ph == "air":
            lands.append(round(t, 3))
        prev_ph = ph
        # ---- запись: каждая кость в каждом кадре
        for b in out_rot:
            q = L.get(b, rig.R[b])
            if out_rot[b] and np.dot(out_rot[b][-1], q) < 0:
                q = -q
            out_rot[b].append(np.asarray(q, float))
        out_pel.append(pel)
        wpos, ry = root_at(t)
        path.append({"t": round(t, 4), "p": [round(float(wpos[0]), 4), round(ry, 4), round(float(wpos[1]), 4)]})
        facing.append({"t": round(t, 4), "yaw": round(yaw_at(t), 2)})
    return {"t": ts, "rot": out_rot, "pelvis": out_pel}, path, facing, lands


def build(plans: list[Plan], out: Path = OUT):
    lib = Lib()
    clips = {"A_TPose": {"t": [0.0, 1 / FPS], "rot": {}, "pelvis": [lib.he_pel, lib.he_pel]}}
    meta = {}
    for pl in plans:
        clip, path, facing, lands = plan_clip(pl, lib)
        clips[pl.name] = clip
        meta[pl.name] = {"path": path, "facing": facing, "lands": lands}
    write_anim_glb(out, lib.rig, clips)
    return meta


def test_plan():
    return Plan("HE_TEST", 4.0, [0.0, -4.6], 0.0,
                [Hop(0.2, [0.3, -3.7], antic=0.62, hold=0.24, launch=0.07, air=0.5, h=0.95, land=0.2, recover=0.6, spin=20, roll=9),
                 Hop(2.25, [0.5, -2.8], antic=0.45, hold=0.2, launch=0.07, air=0.56, h=1.1, land=0.2, recover=0.6, spin=-24, roll=-11)],
                seed=3)


if __name__ == "__main__":
    import json
    meta = build([test_plan()])
    print(json.dumps({k: {"lands": v["lands"], "n": len(v["path"])} for k, v in meta.items()}))
