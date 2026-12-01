"""Ручная (процедурная) роспись страницы текстуры PS1-персонажа: 384×256, ближайший фильтр.

    python tools/psx_chars/paint.py vanya [--work D:\\vvf-offload\\abaddon\\models\\work]

Каждый тексель знает свою точку на теле в позе покоя (растеризация треугольников в развёртке, данные —
<char>_mesh.npz из build_char.py): цвет — функция этой точки, нормали, весов костей и ориентиров лица. Поэтому швы
развёртки не видны (по обе стороны шва одна и та же точка тела), а лицо, складки, швы, карманы и тени рисуются
«в пространстве тела»: глаза — эллипсы с белком, радужкой, зрачком, бликом и веком; брови, тень носа, рот, румянец;
складки — тёмные дуги на локтях/коленях; запечённый AO (Cycles) + свет сверху — как на текстурах тех лет.
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import chars as C  # noqa: E402

PW, PH = 384, 256
BODY_U = 256 / 384


def hexc(s: str) -> np.ndarray:
    s = s.lstrip("#")
    return np.array([int(s[i:i + 2], 16) / 255 for i in (0, 2, 4)])


def sst(a, b, x):
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def band(x, lo, hi, soft):
    return sst(lo - soft, lo + soft, x) * (1 - sst(hi - soft, hi + soft, x))


# --------------------------------------------------------------------------- шум

def _h(ix, iy, iz):
    v = np.sin(ix * 127.1 + iy * 311.7 + iz * 74.7) * 43758.5453
    return v - np.floor(v)


def vnoise(P, f):
    p = P * f
    i = np.floor(p)
    t = p - i
    t = t * t * (3 - 2 * t)
    out = 0
    for dx in (0, 1):
        for dy in (0, 1):
            for dz in (0, 1):
                w = (t[:, 0] if dx else 1 - t[:, 0]) * (t[:, 1] if dy else 1 - t[:, 1]) * (t[:, 2] if dz else 1 - t[:, 2])
                out = out + w * _h(i[:, 0] + dx, i[:, 1] + dy, i[:, 2] + dz)
    return out


def fbm(P, f, octaves=3):
    s, a, tot = 0, 1.0, 0
    for o in range(octaves):
        s = s + a * vnoise(P + 17.3 * o, f * 2 ** o)
        tot += a
        a *= 0.5
    return s / tot


# --------------------------------------------------------------------------- растеризация

def rasterize(data):
    objs = [str(o) for o in data["objects"]]
    k = data["Body__G"].shape[1]
    OBJ = -np.ones((PH, PW), int)
    P = np.zeros((PH, PW, 3))
    N = np.zeros((PH, PW, 3))
    G = np.zeros((PH, PW, k))
    for oi, name in enumerate(objs):
        Pv, Nv, Gv, T, UV = (data[f"{name}__{s}"] for s in ("P", "N", "G", "T", "UV"))
        for t in range(len(T)):
            uv = UV[t]
            xs = uv[:, 0] * PW - 0.5
            ys = (1 - uv[:, 1]) * PH - 0.5
            x0, x1 = int(np.floor(xs.min())), int(np.ceil(xs.max()))
            y0, y1 = int(np.floor(ys.min())), int(np.ceil(ys.max()))
            x0, y0 = max(0, x0), max(0, y0)
            x1, y1 = min(PW - 1, x1), min(PH - 1, y1)
            if x1 < x0 or y1 < y0:
                continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
            (ax, bx, cx), (ay, by, cy) = xs, ys
            den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
            if abs(den) < 1e-12:
                continue
            l1 = ((by - cy) * (gx - cx) + (cx - bx) * (gy - cy)) / den
            l2 = ((cy - ay) * (gx - cx) + (ax - cx) * (gy - cy)) / den
            l3 = 1 - l1 - l2
            ins = (l1 >= -1e-4) & (l2 >= -1e-4) & (l3 >= -1e-4)
            if not ins.any():
                continue
            yy, xx = gy[ins], gx[ins]
            L = np.stack([l1[ins], l2[ins], l3[ins]], 1)
            vi = T[t]
            OBJ[yy, xx] = oi
            P[yy, xx] = L @ Pv[vi]
            n = L @ Nv[vi]
            N[yy, xx] = n / np.maximum(1e-9, np.linalg.norm(n, axis=1, keepdims=True))
            G[yy, xx] = L @ Gv[vi]
    # Растянуть атрибуты за края островов (цвет за краем = цвет той же точки тела: без швов при выборке).
    for _ in range(6):
        empty = OBJ < 0
        if not empty.any():
            break
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            src = np.roll(np.roll(OBJ, dy, 0), dx, 1)
            take = empty & (src >= 0) & (OBJ < 0)
            if not take.any():
                continue
            OBJ[take] = src[take]
            P[take] = np.roll(np.roll(P, dy, 0), dx, 1)[take]
            N[take] = np.roll(np.roll(N, dy, 0), dx, 1)[take]
            G[take] = np.roll(np.roll(G, dy, 0), dx, 1)[take]
    return objs, OBJ, P, N, G


# --------------------------------------------------------------------------- роспись

class Ctx:
    def __init__(self, name, data, objs, OBJ, P, N, G, ao):
        self.cfg = C.CHARS[name]
        self.pal = {k: (hexc(v) if isinstance(v, str) and v.startswith("#") else v) for k, v in self.cfg["paint"].items()}
        self.objs = objs
        m = OBJ >= 0
        self.mask = m
        self.obj = OBJ[m]
        self.P, self.N, self.G = P[m], N[m], G[m]
        self.ao = ao[m]
        self.keys = [str(k) for k in data["group_keys"]]
        self.J = {k[2:]: data[k] for k in data.files if k.startswith("J_")}
        self.LM = {k[3:]: data[k] for k in data.files if k.startswith("LM_")}
        self.hem = float(data["hem_z"])
        self.col = np.zeros((len(self.P), 3))
        self.emit = np.zeros((len(self.P), 3))
        Pb = data["Body__P"]
        self.zmin, self.zmax = Pb[:, 2].min(), Pb[:, 2].max()
        self.H = self.zmax - self.zmin
        lm = self.LM
        self.hs = lm["top"][2] - lm["chin"][2]

    def g(self, *names):
        return sum(self.G[:, self.keys.index(n)] for n in names)

    def on(self, name):
        return self.obj == (self.objs.index(name) if name in self.objs else -99)


def paint_char(name, work):
    data = np.load(os.path.join(work, f"{name}_mesh.npz"))
    objs, OBJ, P, N, G = rasterize(data)
    ao_img = Image.open(os.path.join(work, f"{name}_ao.png")).convert("L").resize((PW, PH))
    ao = np.asarray(ao_img, float) / 255
    c = Ctx(name, data, objs, OBJ, P, N, G, ao)
    if c.cfg["paint"]["mood"] == "creature":
        paint_creature(c)
    else:
        paint_human(c)
    img = np.zeros((PH, PW, 3))
    img[c.mask] = np.clip(c.col, 0, 1)
    out = Image.fromarray((img * 255 + 0.5).astype(np.uint8))
    out.save(os.path.join(work, f"{name}_tex.png"))
    if c.emit.any():
        e = np.zeros((PH, PW, 3))
        e[c.mask] = np.clip(c.emit, 0, 1)
        Image.fromarray((e * 255 + 0.5).astype(np.uint8)).save(os.path.join(work, f"{name}_emit.png"))
    out.resize((PW * 3, PH * 3), Image.NEAREST).save(os.path.join(work, f"{name}_tex_x3.png"))
    print("PAINT", name, "texels", int(c.mask.sum()))


def light(c, strength=1.0, ao_k=None):
    """Запечённый свет: сверху светлее, AO в складках и подмышках (ao_k — доля AO по текселям)."""
    up = 0.80 + 0.20 * c.N[:, 2]
    side = 1 + 0.06 * c.N[:, 0]  # свет чуть слева от персонажа (+x)
    ao = np.clip(c.ao, 0, 1) ** 0.9
    k = 0.55 if ao_k is None else ao_k
    return (up * side * (1 - k + k * ao)) ** strength


def lay(col, paint, a):
    a = np.clip(a, 0, 1)[:, None]
    return col * (1 - a) + paint * a


def paint_human(c: Ctx):
    pal = c.pal
    P, N = c.P, c.N
    x, y, z = P[:, 0], P[:, 1], P[:, 2]
    J, LM = c.J, c.LM
    H, hs = c.H, c.hs
    body = c.on("Body")
    hair_o = c.on("Hair")
    cloth_o = c.on("Hood") | c.on("Collar")
    coat = bool(c.cfg.get("coat"))
    top_col = pal.get("coat", pal["top"]) if coat else pal["top"]
    n1 = fbm(P, 9.0, 3)
    n2 = vnoise(P, 40.0)

    # ---- области тела (поза покоя: руки по оси x, ноги вниз)
    wrist_x = abs(J["hand_l"][0])
    shoulder_x = abs(J["upperarm_l"][0])
    ankle_z = J["foot_l"][2]
    neck_z = J["neck_01"][2]
    head_w = c.g("head")
    neck_w = c.g("neck")
    # Вырез горловины: ровная линия (спереди ниже, сзади выше), а не граница весов костей.
    neckline = neck_z + (0.1 + 0.5 * np.clip((y - J["neck_01"][1]) / 0.05, -1, 1)) * (J["Head"][2] - neck_z)
    is_head = ((head_w + neck_w) > 0.3) & (z > neckline) | (head_w > 0.85)
    is_hand = (np.abs(x) > wrist_x - 0.004) & (z > J["pelvis"][2])
    is_arm = (np.abs(x) > shoulder_x) & ~is_hand & (z > J["pelvis"][2])
    is_shoe = z < ankle_z + 0.025 * H / 1.8
    is_leg = (z < c.hem) & ~is_shoe & ~is_arm & ~is_hand
    is_torso = ~is_head & ~is_hand & ~is_arm & ~is_leg & ~is_shoe

    col = np.tile(pal["skin"], (len(P), 1))
    # ---- верх: толстовка / куртка / пальто
    cloth = top_col * (0.92 + 0.12 * n1[:, None]) * (1 - 0.05 * n2[:, None])
    col = np.where((is_torso | is_arm)[:, None], cloth, col)
    # Складки на рукавах у локтя и подмышек, горизонтальные складки на животе.
    elbow = abs(J["lowerarm_l"][0])
    fold_e = np.exp(-((np.abs(x) - elbow) / 0.02) ** 2) * (0.5 + 0.5 * np.sin(np.abs(x) * 260 + z * 80)) * is_arm
    col = col * (1 - 0.28 * fold_e)[:, None]
    belly = is_torso & (z < J["spine_02"][2]) & (N[:, 1] < -0.2)
    col = col * (1 - 0.16 * belly * np.exp(-((np.sin(z * 120 + x * 25)) ** 2) * 4) * (n1 > 0.45))[:, None]
    # Боковые швы и плечевые.
    side_seam = is_torso & (np.abs(np.abs(x) - 0.92 * shoulder_x * 0.8) < 0.004) & (np.abs(N[:, 0]) > 0.6)
    col = lay(col, top_col * 0.6, side_seam * 0.7)
    shoulder_seam = is_arm & (np.abs(np.abs(x) - shoulder_x - 0.015) < 0.004)
    col = lay(col, top_col * 0.62, shoulder_seam * 0.8)
    # Манжеты.
    cuff = is_arm & (np.abs(x) > wrist_x - 0.035 * H / 1.2)
    rib = 0.88 + 0.12 * np.sin(np.arctan2(z - J["hand_l"][2], y - J["hand_l"][1]) * 18)
    col = np.where(cuff[:, None], top_col[None] * 0.82 * rib[:, None], col)
    col = lay(col, top_col * 0.5, cuff * band(np.abs(x), wrist_x - 0.035 * H / 1.2 - 0.002, wrist_x - 0.035 * H / 1.2 + 0.002, 0.001))
    # Нижний край (резинка/подол).
    hem_band = is_torso & (z < c.hem + 0.04 * H / 1.2) & (not coat)
    col = np.where(hem_band[:, None], top_col[None] * 0.84 * (0.9 + 0.1 * np.sin(np.arctan2(x, y) * 40))[:, None], col)
    col = lay(col, top_col * 0.48, is_torso * band(z, c.hem + 0.04 * H / 1.2 - 0.002, c.hem + 0.04 * H / 1.2 + 0.002, 0.001) * (not coat))

    mood = c.cfg["paint"]["mood"]
    front = N[:, 1] < -0.25
    if mood == "scared":  # Ваня: толстовка с карманом-кенгуру и шнурками капюшона
        hip_x = abs(J["thigh_l"][0])
        pk = is_torso & front & (np.abs(x) < 1.25 * hip_x) & (z > c.hem + 0.05 * H / 1.2) & (z < c.hem + 0.05 * H / 1.2 + 0.11 * H) \
            & (np.abs(x) < 1.25 * hip_x - (z - c.hem - 0.05 * H / 1.2) * 0.5)
        col = lay(col, top_col * 0.9, pk * 0.6)
        edge = is_torso & front & ~pk & np.isin(np.arange(len(P)), np.arange(len(P)))
        pk_ring = is_torso & front & (np.abs(x) < 1.25 * hip_x + 0.004) & (z > c.hem + 0.05 * H / 1.2 - 0.004) & \
            (z < c.hem + 0.05 * H / 1.2 + 0.11 * H + 0.004) & ~pk
        col = lay(col, top_col * 0.6, pk_ring * 0.7)
        for sx in (-1, 1):
            cord = is_torso & front & (np.abs(x - sx * 0.022 * H / 1.2) < 0.0035) & (z < neck_z) & (z > neck_z - 0.11 * H)
            col = lay(col, hexc("#ece6da"), cord * 0.95)
            tip = is_torso & front & (np.abs(x - sx * 0.022 * H / 1.2) < 0.005) & (np.abs(z - (neck_z - 0.115 * H)) < 0.006)
            col = lay(col, hexc("#d8cfbf"), tip)
        _ = edge
    if mood == "serious":  # Марк: куртка на молнии, нагрудные карманы
        zip_ = is_torso & front & (np.abs(x) < 0.006)
        col = lay(col, hexc("#1d1f18"), zip_ * 0.9)
        teeth = is_torso & front & (np.abs(x) < 0.0025) & (np.sin(z * 900) > 0)
        col = lay(col, hexc("#9a9a8a"), teeth * 0.6)
        for sx in (-1, 1):
            cx = sx * 0.42 * shoulder_x
            pz = J["spine_03"][2] - 0.02 * H
            flap = is_torso & front & (np.abs(x - cx) < 0.05 * H / 1.3) & (np.abs(z - pz) < 0.016 * H / 1.3)
            col = lay(col, top_col * 0.78, flap)
            fl = is_torso & front & (np.abs(x - cx) < 0.05 * H / 1.3) & (np.abs(z - pz + 0.016 * H / 1.3) < 0.0035)
            col = lay(col, top_col * 0.45, fl)
            btn = is_torso & front & (((x - cx) ** 2 + (z - pz + 0.006) ** 2) < 0.005 ** 2)
            col = lay(col, hexc("#26281e"), btn)
        # Стёжка-пояс на талии
        col = lay(col, top_col * 0.6, is_torso * band(z, J["spine_01"][2] - 0.003, J["spine_01"][2] + 0.003, 0.001) * 0.6)
    if coat:
        # Пальто: полы распахнуты (мама) или застёгнуто (капитан); лацканы, пуговицы, карманы.
        open_ = mood == "tired"
        chest_z = J["spine_03"][2]
        waist_z = J["spine_01"][2]
        lap_w = np.where(z > chest_z - 0.06 * H, 0.0 + (z - (chest_z - 0.06 * H)) * 0.55, 0.0)
        if open_:
            gap = 0.055 * H / 1.7 + lap_w
            inner = (is_torso | (is_leg & (z > c.hem))) & front & (np.abs(x) < gap) & (z > c.hem)
            sweater = pal["top"] * (0.92 + 0.1 * np.sin(x * 420)[:, None]) * (0.95 + 0.1 * n1[:, None])
            col = np.where(inner[:, None], sweater, col)
            edge = (is_torso | is_leg) & front & (np.abs(np.abs(x) - gap) < 0.004) & (z > c.hem)
            col = lay(col, top_col * 0.42, edge)
            neckline = inner & (z > neck_z - 0.035 * H)
            col = lay(col, pal["top"] * 0.7, neckline * band(z, neck_z - 0.037 * H, neck_z - 0.03 * H, 0.002))
        else:
            # Застёгнуто: борт чуть левее центра, два ряда пуговиц; V у шеи — рубашка и галстук.
            vz = chest_z + 0.035 * H
            v_w = np.clip((z - (vz - 0.08 * H)) * 0.32, 0, None)
            shirt = is_torso & front & (np.abs(x) < v_w) & (z > vz - 0.08 * H)
            col = np.where(shirt[:, None], hexc("#b8b5ae")[None] * (0.9 + 0.1 * n1[:, None]), col)
            tie_w = 0.012 * H / 1.8 + np.clip(vz - z, 0, None) * 0.08
            tie = shirt & (np.abs(x) < tie_w) & (z < neck_z - 0.004)
            col = np.where(tie[:, None], hexc("#2b2e3a")[None] * (0.9 + 0.1 * (np.sin(z * 300 + x * 300) > 0))[:, None], col)
            lap = is_torso & front & ~shirt & (np.abs(np.abs(x) - v_w) < 0.006) & (z > vz - 0.08 * H)
            col = lay(col, top_col * 0.45, lap)
            plack = (is_torso | is_leg) & front & (np.abs(x + 0.01) < 0.003) & (z < vz - 0.08 * H) & (z > c.hem)
            col = lay(col, top_col * 0.5, plack)
            for bz in np.linspace(vz - 0.11 * H, c.hem + 0.09 * H, 4):
                for bx in (-0.05 * H / 1.8, 0.03 * H / 1.8):
                    b = (is_torso | is_leg) & front & (((x - bx) ** 2 + (z - bz) ** 2) < (0.007 * H / 1.8) ** 2)
                    col = lay(col, hexc("#141516"), b)
            # Пояс пальто
            belt = is_torso * band(z, waist_z - 0.012 * H, waist_z + 0.012 * H, 0.002)
            col = lay(col, top_col * 0.7, belt * 0.8)
            col = lay(col, top_col * 0.4, is_torso * band(z, waist_z - 0.013 * H, waist_z - 0.011 * H, 0.001))
        # Карманы с клапанами на бёдрах
        for sx in (-1, 1):
            pz = J["pelvis"][2] - 0.01 * H
            cx = sx * 0.95 * abs(J["thigh_l"][0])
            flap = (is_torso | is_leg) & front & (np.abs(x - cx) < 0.045 * H / 1.7) & (np.abs(z - pz) < 0.009 * H)
            col = lay(col, top_col * 0.62, flap * 0.8)
        # Подол пальто на бёдрах
        coat_leg = is_leg & (z > c.hem)
        col = np.where(coat_leg[:, None] & ~((mood == "tired") & front & (np.abs(x) < 0.055 * H / 1.7))[:, None],
                       top_col[None] * (0.9 + 0.12 * n1[:, None]), col)
        col = lay(col, top_col * 0.4, is_leg * band(z, c.hem - 0.002, c.hem + 0.004, 0.001))
        # Вертикальные складки полы
        col = col * (1 - 0.12 * (coat_leg * (np.sin(np.arctan2(x - np.sign(x) * abs(J["thigh_l"][0]), y) * 5 + n1 * 3) > 0.6)))[:, None]

    # ---- штаны
    pants = pal["pants"] * (0.9 + 0.14 * n1[:, None]) * (1 - 0.06 * n2[:, None])
    legs_pants = is_leg & ~(coat & (z > c.hem))
    col = np.where(legs_pants[:, None], pants, col)
    knee = J["calf_l"][2]
    if mood == "scared":  # джинсы: потёртость на колене, строчка по боку
        wear = (legs_pants & front) * np.exp(-((z - knee) / (0.03 * H)) ** 2)
        col = lay(col, pal["pants"] * 1.45, wear * 0.45 * (n1 > 0.4))
    kf = legs_pants * np.exp(-((z - knee) / (0.012 * H)) ** 2) * (np.sin(x * 600 + z * 200) > 0.2)
    col = col * (1 - 0.22 * kf)[:, None]
    leg_seam = legs_pants & (np.abs(N[:, 0]) > 0.75) & (np.sign(N[:, 0]) == np.sign(x))
    col = lay(col, pal["pants"] * 1.5 if mood == "scared" else pal["pants"] * 0.7,
              leg_seam * band(np.abs(y - J["thigh_l"][1]), -1, 0.004, 0.001) * 0.7)
    ank = legs_pants & (z < ankle_z + 0.06 * H)
    col = col * (1 - 0.18 * ank * (np.sin(z * 500 + x * 90) > 0.3))[:, None]
    # ---- обувь
    sole = z < c.zmin + 0.018 * H / 1.2
    shoe = np.where(sole[:, None], pal["sole"][None], pal["shoe"][None] * (0.92 + 0.1 * n1[:, None]))
    col = np.where(is_shoe[:, None], shoe, col)
    lace = is_shoe & ~sole & (N[:, 2] > 0.3) & (y < J["foot_l"][1] - 0.02) & (np.abs(np.abs(x) - abs(J["foot_l"][0])) < 0.012)
    col = lay(col, pal["sole"] * 0.9, lace * (np.sin(y * 500) > 0.2))
    # ---- кисти
    col = np.where(is_hand[:, None], pal["skin"][None] * (0.95 + 0.06 * n1[:, None]), col)
    knuck = (is_hand & (N[:, 2] > 0.3)) * np.exp(-((np.abs(x) - abs(J["middle_01_l"][0])) / 0.006) ** 2)
    col = col * (1 - 0.12 * knuck)[:, None]
    nails = is_hand & (np.abs(x) > abs(J["middle_03_l"][0]) + 0.006) & (N[:, 2] > 0.2)
    col = lay(col, pal["skin"] * 1.1 + 0.05, nails * 0.5)

    # ---- голова: кожа, скальп под волосами, лицо
    col = np.where(is_head[:, None] & body[:, None], pal["skin"][None] * (0.96 + 0.05 * n1[:, None]), col)
    neck_shadow = is_head & (z < LM["chin"][2]) & (N[:, 1] < 0.3)
    col = col * (1 - 0.18 * neck_shadow * sst(LM["chin"][2] - 0.08 * hs, LM["chin"][2], z))[:, None]
    face(c, col, is_head & body)
    col = c.col_face
    # скальп под шапкой волос — цветом волос (без просветов)
    hc = c.cfg.get("hair") or {}
    if hc.get("kind") == "cap":
        eye_z = LM["eye_l"][2]
        cen = np.array([0.0, LM["eye_l"][1] + 0.42 * hs, eye_z + 0.05 * hs])
        d = P - cen
        f = -d[:, 1] / np.maximum(1e-6, np.linalg.norm(d[:, :2], axis=1))
        side = 1 - np.abs(f)
        line = np.where(f > 0, hc["side"] + (hc["front"] - hc["side"]) * sst(0.25, 0.85, f),
                        hc["side"] + (hc["back"] - hc["side"]) * sst(0.0, 0.8, -f))
        line = line - 0.12 * np.exp(-((f - 0.25) / 0.18) ** 2) * side
        scalp = is_head & body & (z > eye_z + (line - 0.03) * hs)
        col = np.where(scalp[:, None], hair_color(c, P, pal) * 0.8, col)
    elif hc.get("kind") == "mesh":
        scalp = is_head & body & (z > LM["brow"][2] + 0.1 * hs) & (y > LM["eye_l"][1] - 0.02)
        col = np.where(scalp[:, None], hair_color(c, P, pal) * 0.7, col)
    # ---- волосы
    col = np.where(hair_o[:, None], hair_color(c, P, pal), col)
    # ---- капюшон / воротник
    hood_col = top_col * (0.9 + 0.1 * n1[:, None])
    col = np.where(cloth_o[:, None], hood_col, col)
    if "Hood" in c.objs:
        rim = c.on("Hood") & (N[:, 2] > 0.5)
        col = lay(col, top_col * 0.55, rim * (np.sin(x * 160) > 0.7) * 0.5)
        under = c.on("Hood") & (N[:, 2] < -0.3)
        col = lay(col, top_col * 0.35, under)
    if "Collar" in c.objs:
        inner = c.on("Collar") & ((N[:, 0] * x + N[:, 1] * (y - J["neck_01"][1])) < 0)
        col = lay(col, top_col * 0.6, inner)
        if mood == "stern":  # белый воротничок рубашки над воротником пальто спереди
            pass
    face_zone = is_head & body
    c.col = col * light(c, ao_k=np.where(face_zone, 0.25, np.where(cloth_o, 0.25, 0.55)))[:, None]


def hair_color(c, P, pal):
    LM = c.LM
    hs = c.hs
    cen = np.array([0.0, LM["eye_l"][1] + 0.55 * hs, LM["eye_l"][2] + 0.75 * hs])  # макушка
    d = P - cen
    ang = np.arctan2(d[:, 0], -d[:, 1])
    r = np.linalg.norm(d, axis=1)
    strands = 0.5 + 0.5 * np.sin(ang * 34 + fbm(P, 30, 2) * 6 + r * 30)
    clumps = fbm(P, 14, 2)
    base = pal["hair"][None] * (0.78 + 0.3 * strands[:, None] * (0.6 + 0.4 * clumps[:, None]))
    dark = pal["hair_dark"][None]
    low = sst(LM["eye_l"][2] + 0.4 * hs, LM["eye_l"][2] - 0.1 * hs, P[:, 2])
    col = base * (1 - 0.5 * low[:, None]) + dark * 0.5 * low[:, None]
    # блик-полоса на макушке спереди
    sheen = np.exp(-((P[:, 2] - (LM["eye_l"][2] + 0.62 * hs)) / (0.06 * hs)) ** 2) * (d[:, 1] < 0.03)
    col = col + 0.18 * (sheen * strands)[:, None] * pal["hair"][None]
    return col


def face(c: Ctx, col, head):
    """Глаза, брови, нос, рот, щёки — в проекции спереди (x, z) от ориентиров."""
    P, N = c.P, c.N
    x, y, z = P[:, 0], P[:, 1], P[:, 2]
    LM, pal, hs = c.LM, c.pal, c.hs
    mood = c.cfg["paint"]["mood"]
    kid = c.cfg.get("kid", 0)
    fr = head & (N[:, 1] < -0.15)
    ex, ez = abs(LM["eye_l"][0]), LM["eye_l"][2]
    rx = (LM["eye_w"][0] - LM["eye_l"][0]) / 2 * (1 + 0.22 * kid)
    ry = (LM["eye_w"][2] - LM["eye_l"][2]) / 2 * (1 + 0.35 * kid)
    if mood == "scared":
        ry *= 1.12
    ax = np.abs(x)
    dx = (ax - ex) / rx
    dz = (z - ez) / ry
    # Миндалина: верх выпуклее, внешний угол чуть выше.
    lid_top = 1.0 - 0.15 * dx
    if mood == "tired":
        lid_top = 0.62 - 0.1 * dx
    elif mood == "stern":
        lid_top = 0.7 + 0.12 * dx
    lid_bot = -0.85 + 0.1 * dx
    eye_in = fr & (np.abs(dx) < 1) & (dz < lid_top * np.sqrt(np.clip(1 - dx ** 2, 0, 1))) & (dz > lid_bot * np.sqrt(np.clip(1 - dx ** 2, 0, 1)))
    # Глазная впадина — мягкая тень вокруг.
    socket = fr * np.exp(-(dx / 1.5) ** 2 - ((dz - 0.2) / 1.6) ** 2)
    col = col * (1 - 0.12 * socket)[:, None]
    if mood == "tired":  # мешки под глазами
        bag = fr * np.exp(-(dx / 1.1) ** 2 - ((dz + 1.25) / 0.4) ** 2)
        col = lay(col, hexc("#a07a76"), bag * 0.2)
    if mood == "stern":
        bag = fr * np.exp(-(dx / 1.0) ** 2 - ((dz + 1.15) / 0.35) ** 2)
        col = lay(col, pal["skin"] * 0.72, bag * 0.5)
    sclera = hexc("#ebe5da")
    col = np.where(eye_in[:, None], sclera[None] * (1 - 0.18 * sst(-0.2, 0.9, dz))[:, None], col)
    # радужка
    look_x = 0.06 if mood != "scared" else 0.0
    ir = 0.62 if kid > 0 else 0.55
    if mood == "scared":
        ir = 0.56
    di = np.sqrt(((dx + look_x) * rx / ry) ** 2 + (dz + 0.05) ** 2)
    iris = eye_in & (di < ir)
    icol = pal["iris"][None] * (0.75 + 0.45 * sst(ir, 0.2, di))[:, None]
    col = np.where(iris[:, None], icol, col)
    col = lay(col, pal["iris"] * 0.45, eye_in & (di < ir) & (di > ir * 0.82))
    pupil = eye_in & (di < ir * 0.42)
    col = np.where(pupil[:, None], hexc("#0d0b0b")[None], col)
    hl = eye_in & (np.sqrt(((dx + look_x - 0.22) * rx / ry) ** 2 + (dz - 0.25) ** 2) < 0.17)
    col = np.where(hl[:, None], np.array([1.0, 1.0, 0.98])[None], col)
    # верхнее веко — тёмная линия ресниц; нижнее — тонкая
    rim_t = fr & (np.abs(dx) < 1.08) & (np.abs(dz - lid_top * np.sqrt(np.clip(1 - np.clip(dx, -1, 1) ** 2, 0, 1)) - 0.08) < 0.17)
    col = lay(col, hexc("#2a1c18"), rim_t * 0.95)
    lid_area = fr & (np.abs(dx) < 1.05) & (dz > lid_top * np.sqrt(np.clip(1 - np.clip(dx, -1, 1) ** 2, 0, 1)) + 0.2) & (dz < 1.0 + 0.4)
    col = lay(col, pal["skin"] * 0.82, lid_area * 0.5)
    rim_b = fr & (np.abs(dx) < 0.9) & (np.abs(dz - lid_bot * np.sqrt(np.clip(1 - np.clip(dx, -1, 1) ** 2, 0, 1)) + 0.05) < 0.1)
    col = lay(col, pal["skin"] * 0.6, rim_b * 0.7)
    # брови
    bz0 = ez + ry * (2.0 if kid else 1.75)
    tilt = {"scared": 0.9, "serious": 0.0, "tired": 0.45, "stern": -0.9}.get(mood, 0)
    bx = (ax - ex) / (rx * 1.35)
    bz = bz0 + ry * (-tilt * bx * 0.6 + 0.25 * (1 - bx ** 2))
    bthick = ry * (0.28 if mood != "stern" else 0.38) * (1 - 0.35 * np.clip(bx, 0, 1))
    brow = fr & (np.abs(bx) < 1.0) & (np.abs(z - bz) < bthick)
    col = lay(col, pal["brows"], brow * 0.92)
    if mood == "stern":  # морщина между бровей, складки у носа, лоб
        glab = fr & (ax < 0.006) & (z > ez + ry * 0.8) & (z < bz0 + ry * 0.6)
        col = lay(col, pal["skin"] * 0.62, glab * 0.7)
        for k in range(2):
            fl = fr & (np.abs(z - (bz0 + ry * (1.6 + 0.9 * k)) - 0.002 * np.sin(x * 120)) < 0.0018) & (ax < rx * 2.2)
            col = lay(col, pal["skin"] * 0.72, fl * 0.6)
    # нос: тень снизу и с теневой стороны, ноздри
    nz = LM["nose"][2]
    nw = 0.11 * hs * (0.8 if kid else 1.0)
    under = fr & (ax < nw) & (np.abs(z - (nz - 0.03 * hs)) < 0.018 * hs)
    col = lay(col, pal["skin"] * 0.68, under * 0.6 * (1 - ax / nw))
    side_sh = fr & (x < 0) & (ax < nw * 0.7) & (z > nz) & (z < ez - 0.02 * hs) & (N[:, 0] < -0.2)
    col = lay(col, pal["skin"] * 0.78, side_sh * 0.5)
    for sx in (-1, 1):
        nos = fr & (((x - sx * 0.03 * hs) / (0.016 * hs)) ** 2 + ((z - (nz - 0.028 * hs)) / (0.009 * hs)) ** 2 < 1)
        col = lay(col, pal["skin"] * 0.55, nos * 0.6)
    if mood == "stern" or mood == "tired":
        for sx in (-1, 1):
            nl = fr & (np.abs((x - sx * (0.14 * hs + (nz - z) * 0.35))) < 0.0028) & (z < nz - 0.01 * hs) & (z > LM["mouth"][2] - 0.02 * hs)
            col = lay(col, pal["skin"] * 0.7, nl * (0.65 if mood == "stern" else 0.12))
    # рот
    mz = LM["mouth"][2]
    mw = 0.2 * hs * (0.6 if kid else 1.0)
    curve = {"scared": -0.012, "serious": 0.0, "tired": -0.003, "stern": -0.008}.get(mood, 0) * hs / 0.23
    mline = mz + curve * (ax / mw) ** 2 * 4 - 0.004 * hs
    # Губы: верхняя чуть темнее (в тени), нижняя светлее; линия рта.
    up_lip = fr & ((ax / (mw * 0.9)) ** 2 + ((z - mline - 0.012 * hs) / (0.014 * hs)) ** 2 < 1)
    lo_lip = fr & ((ax / (mw * 0.75)) ** 2 + ((z - mline + 0.017 * hs) / (0.018 * hs)) ** 2 < 1)
    lip_a = 0.25 if mood == "stern" else 0.45
    col = lay(col, pal["lips"] * 0.85, up_lip * lip_a)
    col = lay(col, pal["lips"] * 1.05, lo_lip * lip_a * 0.8)
    if mood == "scared":  # рот приоткрыт: маленький тёмный овал
        mo = fr & ((x / (0.05 * hs)) ** 2 + ((z - mline + 0.002 * hs) / (0.02 * hs)) ** 2 < 1)
        col = lay(col, hexc("#3a1715"), mo * 0.95)
    ml = fr & (ax < mw * 0.85) & (np.abs(z - mline) < 0.0045 * hs + 0.0008)
    col = lay(col, hexc("#5a2a24"), ml * (0.55 if kid else 0.8) * (1 - 0.6 * (ax / mw) ** 2))
    # подбородок, щёки
    chin_sh = fr & (ax < 0.12 * hs) & (np.abs(z - (LM["chin"][2] + 0.09 * hs)) < 0.025 * hs)
    col = lay(col, pal["skin"] * 0.8, chin_sh * 0.35)
    if kid or mood == "tired":
        blush = fr * np.exp(-((ax - (ex + 0.15 * hs)) / (0.1 * hs)) ** 2 - ((z - (ez - 0.17 * hs)) / (0.07 * hs)) ** 2)
        col = lay(col, hexc("#e48f84"), blush * (0.35 if kid else 0.12))
    if mood == "stern":  # щетина
        stub = fr & (z < mz + 0.04 * hs) & (z > LM["chin"][2] + 0.01 * hs) & (ax < 0.4 * hs) & ~(up_lip | lo_lip)
        col = col * (1 - 0.12 * stub * (fbm(P, 220, 1) > 0.45))[:, None]
        col = lay(col, hexc("#6a5a50"), stub * 0.16)
    if mood == "scared":  # заплаканные глаза: покрасневшие нижние веки
        for sx in (-1, 1):
            red = fr * np.exp(-((x - sx * ex) / (1.1 * rx)) ** 2 - ((z - (ez - 1.05 * ry)) / (0.35 * ry)) ** 2)
            col = lay(col, hexc("#d9837a"), red * 0.35)
    c.col_face = col


def paint_creature(c: Ctx):
    pal = c.pal
    P, N = c.P, c.N
    x, y, z = P[:, 0], P[:, 1], P[:, 2]
    J, LM, hs, H = c.J, c.LM, c.hs, c.H
    body = c.on("Body")
    rags_o = c.on("Rags")
    wrist_x = abs(J["hand_l"][0])
    neck_z = J["neck_01"][2]
    is_head = (c.g("head") > 0.5) | ((c.g("neck") > 0.3) & (z > neck_z))
    is_hand = (np.abs(x) > wrist_x - 0.01) & (z > J["pelvis"][2])
    is_foot = z < J["foot_l"][2] + 0.02
    n1 = fbm(P, 7.0, 3)
    n2 = fbm(P, 31.0, 2)
    skin = pal["skin"][None] * (0.82 + 0.25 * n1[:, None]) * np.array([0.97, 0.98, 1.03])[None]
    # Ткань: почти чёрная, полосы-обмотки, рваные дыры, редкие светлые кромки.
    wrap = 0.5 + 0.5 * np.sin(z * 70 + np.sin(x * 23 + y * 17) * 2.0 + n1 * 5)
    rag = pal["rag"][None] * (0.75 + 0.5 * wrap[:, None]) + pal["rag_hi"][None] * (0.35 * (n2 > 0.62))[:, None]
    seam = np.abs(np.sin(z * 70 + np.sin(x * 23 + y * 17) * 2.0 + n1 * 5)) < 0.08
    rag = rag * (1 - 0.45 * seam)[:, None]
    hole = (fbm(P * np.array([1, 1, 0.5]), 11.0, 3) > 0.66) & ~is_head & ~is_hand
    col = np.where((~is_head & ~is_hand & ~is_foot)[:, None], rag, skin)
    col = np.where(hole[:, None], skin * 0.55, col)
    # кромки дыр
    hole_rim = (np.abs(fbm(P * np.array([1, 1, 0.5]), 11.0, 3) - 0.66) < 0.02) & ~is_head & ~is_hand & ~is_foot
    col = lay(col, pal["rag_hi"] * 1.3, hole_rim * 0.6)
    # Кисти и ступни: длинные серые пальцы, тёмные ногти/кончики, суставы.
    tips = is_hand & (np.abs(x) > abs(J["middle_03_l"][0]))
    col = lay(col, hexc("#1d1716"), tips * 0.75)
    knuck = is_hand & (np.sin(np.abs(x) * 260) > 0.75)
    col = col * (1 - 0.25 * knuck)[:, None]
    toes = is_foot & (y < J["ball_l"][1])
    col = lay(col, hexc("#2a2220"), toes * 0.6 * (np.sin(x * 400) > 0))
    # Голова: серая кожа, впалые щёки, тёмные глазницы, рот-щель почти до ушей, рёбра шеи.
    fr = is_head & (N[:, 1] < -0.1) & body
    ex, ez = abs(LM["eye_l"][0]), LM["eye_l"][2]
    ax = np.abs(x)
    sock = fr * np.exp(-((ax - ex) / (0.13 * hs)) ** 2 - ((z - ez) / (0.075 * hs)) ** 2)
    col = col * (1 - 0.92 * np.clip(sock * 1.25, 0, 1))[:, None]
    cheek = fr * np.exp(-((ax - 0.21 * hs) / (0.08 * hs)) ** 2 - ((z - (ez - 0.24 * hs)) / (0.12 * hs)) ** 2)
    col = col * (1 - 0.45 * cheek)[:, None]
    # глаза: маленькие красные зрачки (светятся — карта свечения)
    for sx in (-1, 1):
        e = fr & (((x - sx * ex * 0.98) / (0.034 * hs)) ** 2 + ((z - ez + 0.004 * hs) / (0.022 * hs)) ** 2 < 1)
        core = fr & (((x - sx * ex * 0.98) / (0.017 * hs)) ** 2 + ((z - ez + 0.004 * hs) / (0.013 * hs)) ** 2 < 1)
        col = np.where(e[:, None], pal["eye"][None] * 0.7, col)
        col = np.where(core[:, None], np.array([1.0, 0.75, 0.6])[None], col)
        c.emit = np.where(e[:, None], pal["eye"][None], c.emit)
        c.emit = np.where(core[:, None], np.array([1.0, 0.6, 0.45])[None], c.emit)
    mz = LM["mouth"][2]
    mw = 0.33 * hs
    mline = mz + 0.02 * hs * (ax / mw) ** 2 - 0.006 * hs  # уголки вверх — улыбка
    mouth = fr & (ax < mw) & (np.abs(z - mline) < 0.006 * hs + 0.001)
    col = lay(col, hexc("#0a0606"), mouth)
    teeth = fr & (ax < mw * 0.85) & (np.abs(z - mline) < 0.016 * hs) & (np.sin(x * 900) > 0.55) & ~mouth
    col = lay(col, hexc("#6d665a"), teeth * 0.7)
    nos = fr & (np.abs(ax - 0.022 * hs) < 0.007 * hs) & (np.abs(z - (LM["nose"][2] - 0.01 * hs)) < 0.016 * hs)
    col = lay(col, hexc("#141010"), nos * 0.85)
    veins = is_head & body & (np.abs(fbm(P, 45, 2) - 0.5) < 0.015) & ~fr
    col = lay(col, hexc("#5a5660"), veins * 0.2)
    # шея — тени жил
    neck = is_head & (z < LM["chin"][2]) & body
    col = col * (1 - 0.1 * neck * (np.sin(x * 260) > 0.5))[:, None]
    # лохмотья (отдельный объект): чёрные полосы с серыми кромками, к концам темнее
    rc = pal["rag"][None] * (0.8 + 0.5 * (0.5 + 0.5 * np.sin(x * 140 + y * 140 + n1 * 6)))[:, None] + pal["rag_hi"][None] * (0.25 * (n2 > 0.6))[:, None]
    col = np.where(rags_o[:, None], rc, col)
    c.col = col * light(c, 0.9)[:, None]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("char")
    ap.add_argument("--work", default=r"D:\vvf-offload\abaddon\models\work")
    a = ap.parse_args()
    paint_char(a.char, a.work)


if __name__ == "__main__":
    main()
