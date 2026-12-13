"""Смайлы и значки набора «котёнок» (группа ALERTS): PNG с прозрачностью в размерах Twitch.

    смайлы   112 / 56 / 28 px — 8 мордочек Плюшки + 8 надписей-стикеров
    значки подписчиков 72 / 36 / 18 px — 6 ступеней (1, 3, 6, 9, 12, 24 мес.)
    значки-биты 72 / 36 / 18 px — 5 пуговиц (1, 100, 1000, 5000, 10000)

Мелкие размеры НЕ уменьшены из крупного, а нарисованы заново проще (уровень lv): 0 — полный рисунок,
1 — без мелочей, черты крупнее, 2 — силуэт, пятно, глаза и рот, 3 — (только значки 18 px) силуэт и глаза.
Рисуется в 4× и сводится усреднением, толщина линии задана в px итогового размера.

    .venv/Scripts/python.exe tools/overlay_packs/kitten/alerts_icons.py [--palette cream_rose] [--only emotes|sub|bits]
"""
from __future__ import annotations

import argparse
import math
import os
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kit  # noqa: E402
import kitten as K  # noqa: E402
from kit import HEART, hand_rect, paw_button, paw_print, stitches  # noqa: E402
from lettering import letter, measure  # noqa: E402
from riso import PALETTES, Canvas, Pen, Textures, affine, compose, ellipse_pts, raster, spline, xf_points  # noqa: E402

OUT = "D:/vvf-offload/overlay_packs/kitten/pack/alerts"
UP = 4
LINE_PX = {112: 3.0, 56: 2.1, 28: 1.45, 72: 2.5, 36: 1.8, 18: 1.25}
LEVEL = {112: 0, 56: 1, 28: 2, 72: 0, 36: 1, 18: 2}
_TEX = {}


def new_pen(size, pal):
    R = size * UP
    lv = LEVEL[size]
    if (R, pal.name) not in _TEX:
        _TEX[(R, pal.name)] = Textures(R, R, pal, seed=9, grain=(1.0, 0.7, 0.45)[lv])
    cv = Canvas(_TEX[(R, pal.name)], opaque=False)
    lw = LINE_PX[size] * UP
    mk = (1.0, 0.6, 0.3)[lv]            # сдвиг плашек на мелком размере почти убран — иначе каша
    pen = Pen(cv, 0, lw, amp=lw * (0.2, 0.14, 0.08)[lv],
              misreg={"rose": (lw * 1.15 * mk, -lw * 0.55 * mk), "accent": (-lw * 0.9 * mk, lw * 0.8 * mk),
                      "line": (0.0, 0.0)})
    return pen, R, lv


def finish(pen, size):
    """4× → итоговый размер усреднением по предумноженной альфе (без светлой каймы)."""
    cv = pen.cv
    a = cv.A[..., None]
    pm = cv2.resize(cv.U * a, (size, size), interpolation=cv2.INTER_AREA)
    al = cv2.resize(cv.A, (size, size), interpolation=cv2.INTER_AREA)
    rgb = np.where(al[..., None] > 1e-4, pm / np.maximum(al[..., None], 1e-4), 1.0)
    return np.dstack([np.clip(rgb * 255 + 0.5, 0, 255), np.clip(al * 255 + 0.5, 0, 255)]).astype(np.uint8)


def _scale(pts, cx, cy, f):
    return [(cx + (p[0] - cx) * f, cy + (p[1] - cy) * f) + tuple(p[2:]) for p in pts]


def paper_stroke(pen, pts, m=None, lw=None, closed=False):
    p = spline(pts, closed)
    if m is not None:
        p = xf_points(p, m)
    pen.cv.paper(raster(pen.cv.W, pen.cv.H, strokes=[(p, closed)], lw=lw or pen.lw))


# ---------------------------------------------------------------- мордочка для мелких размеров

EMO = {
    "love": dict(eyes="heart", mouth="smile", blush=0.75, rot=-5, ears=(-4, 4), fit=(0.88, 0.0, 0.03)),
    "lol": dict(eyes="squeeze", mouth="yawn", blush=0.6, rot=7, ears=(6, 6)),
    "sad": dict(eyes="teary", mouth="frown", blush=0.35, rot=-3, ears=(16, 16)),
    "grr": dict(eyes="angry", mouth="pout", blush=0.85, rot=4, ears=(-12, -10), fit=(0.9, -0.02, 0.05)),
    "sleepy": dict(eyes="sleep", mouth="yawn", blush=0.4, rot=-8, ears=(13, 13), fit=(0.8, -0.07, 0.03)),
    "hype": dict(eyes="wide", mouth="open", blush=0.7, rot=0, ears=(-10, -10), fit=(0.8, 0.0, 0.08)),
    "shy": dict(eyes="closed", mouth="w", blush=1.0, rot=6, ears=(10, 10)),
    "yay": dict(eyes="happy", mouth="open", blush=0.7, rot=-4, ears=(-6, 6), fit=(0.92, 0.0, -0.03)),
}
FACES = list(EMO)


def head_matrix(R, lv, spec):
    fs, fx, fy = spec.get("fit", (1.0, 0.0, 0.0))
    if lv >= 2:
        fs = 1.0 - (1.0 - fs) * 0.75
        sc = R * 0.97 / 500.0 * fs
    else:
        sc = R * 0.95 / 518.0 * fs
    return compose(affine(tx=R / 2 + fx * R, ty=R / 2 + fy * R), affine(rot=spec.get("rot", 0.0)), affine(sx=sc),
                   affine(tx=0, ty=44))


def _eye(pen, Mh, k, kind, ex, ey, f, side, lv):
    so = -1 if side == "L" else 1
    if kind in ("open", "dot"):
        pen.blot(k, ellipse_pts(ex, ey, 24 * f, 30 * f, 0, 12), "line", m=Mh, solid_line=True)
        if lv == 1:
            pen.cv.paper(K._rast(pen, [ellipse_pts(ex - 8 * f, ey - 11 * f, 8.5 * f, 9.5 * f, 0, 8)], Mh))
    elif kind == "happy":
        pen.stroke(k, [(ex - 25 * f, ey + 13 * f), (ex, ey - 10 * f), (ex + 25 * f, ey + 13 * f)], m=Mh)
    elif kind in ("closed", "sleep"):
        pen.stroke(k, [(ex - 25 * f, ey + 2), (ex, ey + 15 * f), (ex + 25 * f, ey + 2)], m=Mh)
        if kind == "sleep" and lv == 1:
            pen.stroke(k + "/lash", [(ex - 22 * f, ey + 9 * f), (ex - 34 * f, ey + 20 * f)], m=Mh)
    elif kind == "heart":
        hp = [(ex + px * 33 * f, ey + 2 + py * 33 * f) + tuple(r_) for px, py, *r_ in HEART]
        pen.blot(k, hp, "line", m=Mh, solid_line=True)
    elif kind == "squeeze":
        s = 1 if side == "L" else -1
        pen.stroke(k, [(ex - 22 * f * s, ey - 15 * f), (ex + 18 * f * s, ey + 4, "c"), (ex - 22 * f * s, ey + 23 * f)], m=Mh)
    elif kind == "angry":
        lid = _scale([(ex + so * 30, ey - 20, "c"), (ex - so * 24, ey - 2, "c"), (ex - so * 20, ey + 20), (ex, ey + 30),
                      (ex + so * 24, ey + 16)], ex, ey, f)
        pen.blot(k, lid, "line", m=Mh, solid_line=True)
        pen.stroke(k + "/brow", _scale([(ex + so * 40, ey - 44), (ex + so * 6, ey - 26), (ex - so * 30, ey - 10)],
                                       ex, ey, f), m=Mh)
    elif kind == "teary":
        pen.blot(k, ellipse_pts(ex, ey + 4, 26 * f, 30 * f, 0, 12), "line", m=Mh, solid_line=True)
        pen.cv.paper(K._rast(pen, [ellipse_pts(ex - 7 * f, ey - 8 * f, 11 * f, 12 * f, 0, 8)], Mh))
        if lv <= 2:
            pen.stroke(k + "/brow", _scale([(ex + so * 32, ey - 46), (ex + so * 6, ey - 56), (ex - so * 20, ey - 66)],
                                           ex, ey, min(f, 1.3)), m=Mh)
    elif kind == "wide":
        pen.part(k, outline=ellipse_pts(ex, ey - 2, 30 * f, 33 * f, 0, 12), m=Mh)
        pen.blot(k + "/i", ellipse_pts(ex, ey - 2, 11 * f, 12 * f, 0, 8), "line", m=Mh, solid_line=True)


def _mouth(pen, Mh, key, kind, f, lv):
    def S(pts):
        return _scale(pts, 0, 60, f)
    pen.part(key + "/nose", outline=S([(-15, 42), (15, 42, "c"), (0, 58, "c")]), m=Mh, fill_ink="rose", knock=False)
    if kind == "w":
        pen.stroke(key + "/m1", S([(-32, 66), (-16, 80), (0, 70, "c"), (16, 80), (32, 66)]), m=Mh)
    elif kind == "smile":
        pen.part(key + "/mo", outline=S([(-30, 70), (0, 68), (30, 70), (22, 94), (0, 104), (-22, 94)]), m=Mh,
                 fill_ink="rose")
    elif kind in ("open", "yawn"):
        hgt = 54 if kind == "open" else 76
        o = S([(-34, 70), (0, 64), (34, 70), (26, 70 + hgt * 0.7), (0, 70 + hgt), (-26, 70 + hgt * 0.7)])
        if lv >= 2:
            pen.part(key + "/mo", outline=o, m=Mh, fill_ink="rose")
        else:
            pen.part(key + "/mo", outline=o, m=Mh)
            pen.blot(key + "/tg", S([(-22, 70 + hgt * 0.55), (0, 70 + hgt * 0.4), (22, 70 + hgt * 0.55),
                                     (12, 70 + hgt * 0.92), (-12, 70 + hgt * 0.92)]), "rose", m=Mh)
            pen.part(key + "/mo2", outline=o, m=Mh, knock=False)
    elif kind == "o":
        pen.part(key + "/mo", outline=S(ellipse_pts(0, 84, 13, 17, 0, 9)), m=Mh)
    elif kind == "frown":
        pen.stroke(key + "/m1", S([(-26, 90), (-13, 76), (0, 72), (13, 76), (26, 90)]), m=Mh)
    elif kind == "pout":
        pen.stroke(key + "/m1", S([(-26, 82), (-13, 70), (0, 80, "c"), (13, 70), (26, 82)]), m=Mh)


def mini_head(pen, Mh, spec, lv, key="h"):
    """Голова Плюшки для 56 / 28 / 18 px: те же приметы (зазубрина, пятно, хохолок), но черты крупнее и без мелочей."""
    f = {1: 1.22, 2: 1.5, 3: 1.85}[lv]
    el, er = spec.get("ears", (0, 0))
    pts = K._rot_pts(K.HEAD, K.EAR_L, K.EAR_L_PIVOT, -el)
    pts = K._rot_pts(pts, K.EAR_R, K.EAR_R_PIVOT, er)
    pen.part(key, outline=pts, m=Mh, draw_outline=False)
    pen.blot(key + "/patch", K._rot_pts(K.PATCH, (1, 5), K.EAR_R_PIVOT, er * 0.8), "rose", m=Mh)
    if lv == 1:
        earl = K._rot_pts([(-186, -146), (-208, -222), (-136, -170), (-160, -150)], (0, 4), K.EAR_L_PIVOT, -el)
        pen.blot(key + "/earL", earl, "rose", m=Mh, tint=0.7)
    pen.part(key + "/ol", outline=pts, m=Mh, knock=False)
    if lv == 1:
        pen.stroke(key + "/t1", [(-12, -186), (-18, -214), (-32, -238)], m=Mh)
        pen.stroke(key + "/t2", [(12, -188), (20, -216), (16, -246)], m=Mh)
    elif lv == 2:
        pen.stroke(key + "/t1", [(0, -186), (5, -218), (-3, -250)], m=Mh)
    ex = {1: 90, 2: 94, 3: 98}[lv]
    for side, sx in (("L", -ex), ("R", ex)):
        _eye(pen, Mh, f"{key}/eye{side}", spec.get("eyes", "open"), sx, 8, f, side, lv)
    bl = spec.get("blush", 0.0)
    if bl and (lv == 1 or (lv == 2 and bl >= 0.7)):
        for cx in (-150, 150):
            pen.blot(f"{key}/bl{cx}", ellipse_pts(cx, 70, 32 * (1 + 0.25 * (lv - 1)), 17 * (1 + 0.25 * (lv - 1)), 0, 10),
                     "rose", m=Mh, tint=min(1.0, bl + 0.1))
    if lv <= 2:
        _mouth(pen, Mh, key, spec.get("mouth", "w"), f if lv == 1 else 1.42, lv)
    if lv == 1:
        for s in (-1, 1):
            pen.stroke(f"{key}/wh{s}", [(s * 178, 52), (s * 218, 48), (s * 256, 50)], m=Mh)


def _drop(pen, Mh, key, x, y, s, rot=0.0, tint=0.55):
    d = [(0, -22 * s, "c"), (10 * s, -2 * s), (10 * s, 10 * s), (0, 18 * s), (-10 * s, 10 * s), (-10 * s, -2 * s)]
    pen.part(key, outline=d, m=compose(Mh, affine(tx=x, ty=y, rot=rot)), fill_ink="accent", fill_tint=tint)


def _up_paw(pen, Mh, key, cx, cy, s, rot, lv):
    """Поднятая лапка подушечками к зрителю."""
    m = compose(Mh, affine(tx=cx, ty=cy, rot=rot, sx=s))
    pen.part(key, outline=ellipse_pts(0, 0, 52, 46, 0, 12), m=m)
    pen.blot(key + "/pad", ellipse_pts(0, 12, 22, 17, 0, 8), "rose", m=m)
    if lv <= 1:
        for j, dx in enumerate((-24, 0, 24)):
            pen.blot(f"{key}/b{j}", ellipse_pts(dx, -16 + abs(dx) * 0.25, 8.5, 10, dx, 7), "rose", m=m)


def emote_extras(pen, Mh, emo, lv):
    sc = float(np.linalg.norm(Mh[:, 0]))
    if emo == "love":
        hearts = ((-236, -150, 44, -14), (250, -96, 30, 12)) if lv == 0 else ((-232, -160, 52, -14),) if lv == 1 else ()
        for i, (x, y, s_, r) in enumerate(hearts):
            c = xf_points(np.array([[x, y]], np.float32), Mh)[0]
            pen.part(f"lv{i}", outline=[(p[0] * s_ * sc, p[1] * s_ * sc) + tuple(p[2:]) for p in HEART],
                     m=affine(tx=c[0], ty=c[1], rot=r), fill_ink="rose")
    elif emo == "lol":
        if lv == 0:
            _drop(pen, Mh, "tearL", -152, -6, 1.5, rot=70)
            _drop(pen, Mh, "tearR", 152, -6, 1.5, rot=-70)
    elif emo == "sad":
        s_, x, y = ((1.1, -100, 74), (1.7, -106, 86), (2.5, -112, 100))[lv]
        _drop(pen, Mh, "tear", x, y, s_, tint=0.55 if lv == 0 else None)
    elif emo == "grr":
        if lv <= 1:
            k = 1.0 if lv == 0 else 1.35
            scr = [(150 + 26 * k * math.cos(a * 1.9) * (0.5 + a / 9), -262 + 22 * k * math.sin(a * 1.9) * (0.5 + a / 9))
                   for a in np.linspace(0, 6.2, 16)]
            pen.stroke("scr", scr, m=Mh, ink="accent")
        if lv == 0:
            for s in (-1, 1):
                pen.stroke(f"huff{s}", [(s * 262, 96), (s * 286, 104), (s * 300, 124)], m=Mh)
                pen.stroke(f"huff2{s}", [(s * 258, 118), (s * 276, 130), (s * 282, 146)], m=Mh)
    elif emo == "sleepy":
        zs = (((300, -206, 64), (244, -296, 42)), ((288, -240, 86),), ((268, -236, 108),))[lv]
        for i, (x, y, s) in enumerate(zs):
            z = [(x - s / 2, y - s / 2), (x + s / 2, y - s / 2, "c"), (x - s / 2, y + s / 2, "c"), (x + s / 2, y + s / 2)]
            pen.stroke(f"z{i}", z, m=compose(Mh, affine(rot=8, pivot=(x, y))), ink="accent", lw=pen.lw * (1.0, 1.1, 1.25)[lv])
    elif emo == "hype":
        angs = ((-158, -138, -116, -64, -42, -22), (-150, -122, -58, -30), (-142, -38))[lv]
        r0, r1 = (286, 340) if lv < 2 else (278, 338)
        for i, a in enumerate(angs):
            ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
            ln = r1 - (18 if i % 2 else 0)
            pen.stroke(f"hy{i}", [(ca * r0, -30 + sa * r0), (ca * ln, -30 + sa * ln)], m=Mh, ink="rose",
                       lw=pen.lw * (1.15, 1.25, 1.5)[lv])
    elif emo == "shy":
        if lv <= 1:
            for s, k in ((-1, "L"), (1, "R")):
                K.paw(pen, Mh, f"shy{k}", s * 104, 128, 64, 50, rot=s * 24)
    elif emo == "yay":
        for s, k in ((-1, "L"), (1, "R")):
            _up_paw(pen, Mh, f"yay{k}", s * 196, 122, 1.0 if lv < 2 else 1.12, s * 14, lv)


def draw_face(emo, size, pal):
    pen, R, lv = new_pen(size, pal)
    spec = EMO[emo]
    Mh = head_matrix(R, lv, spec)
    if lv == 0:
        P = dict(K.DEFAULT, eyes=spec["eyes"], mouth=spec["mouth"], blush=spec["blush"], ear_l=spec["ears"][0],
                 ear_r=spec["ears"][1])
        if emo == "shy":
            P["look"] = (0, 6)
        K.head(pen, Mh, P, "h")
    else:
        if lv == 2 and emo == "hype":
            spec = dict(spec, eyes="open")          # кольца-глаза на 28 px слипаются
        mini_head(pen, Mh, spec, lv)
    emote_extras(pen, Mh, emo, lv)
    return finish(pen, size)


# ---------------------------------------------------------------- стикеры-надписи

#          текст   форма     заливка   поворот  центр строки по высоте (в долях size, от базовой линии)
STICKERS = {
    "gg": ("gg", "round", "rose", -6, -0.20, 1.64),
    "brb": ("brb", "ticket", "rose", 4, -0.84, 1.68),
    "lol": ("lol", "bubble", "rose", -5, -0.84, 1.68),
    "hi": ("hi!", "bubble_r", "accent", 5, -0.84, 1.68),
    "bye": ("bye", "patch", "rose", -4, -0.56, 2.32),
    "mew": ("mew!", "burst", "accent", -3, -0.62, 1.68),
    "uwu": ("uwu", "patch", "rose", 3, -0.5, 1.0),
    "huh": ("?!", "round", "accent", 6, -0.8, 1.6),
}


def _backing(pen, R, shape, rot, lv):
    c = R / 2
    m = affine(tx=c, ty=c, rot=rot)
    a = R * 0.455
    if shape == "round":
        out = [(a * 1.0 * math.cos(t) * (1 + 0.03 * math.sin(3 * t)), a * 0.9 * math.sin(t)) for t in
               np.linspace(0, 2 * math.pi, 14, endpoint=False)]
    elif shape == "ticket":
        h = a * 0.74
        out = [(-a, -h, "c"), (a, -h + R * 0.02, "c"), (a - R * 0.01, -h * 0.3), (a - R * 0.09, 0, "c"), (a, h * 0.3),
               (a, h, "c"), (-a, h, "c"), (-a, h * 0.3), (-a + R * 0.09, 0, "c"), (-a, -h * 0.3)]
    elif shape in ("bubble", "bubble_r"):
        s = -1 if shape == "bubble" else 1
        h = a * 0.72
        out = [(-a * 0.7, -h), (a * 0.7, -h), (a, -h * 0.5), (a, h * 0.2), (a * 0.7, h * 0.66),
               (s * a * 0.30, h * 0.68, "c"), (s * a * 0.62, h * 1.3, "c"), (s * a * 0.02, h * 0.68, "c"),
               (-a * 0.7, h * 0.66), (-a, h * 0.2), (-a, -h * 0.5)]
        if s > 0:
            out = out[:5] + [out[7], out[6], out[5]] + out[8:]
            out[5], out[7] = (a * 0.30, h * 0.68, "c"), (a * 0.02, h * 0.68, "c")
            out[5], out[7] = out[5], out[7]
    elif shape == "burst":
        n = 11
        out = []
        for i in range(n * 2):
            t = 2 * math.pi * i / (n * 2) + 0.2
            r = a * (1.06 if i % 2 == 0 else 0.9)
            out.append((r * math.cos(t), r * 0.8 * math.sin(t), "c"))
    else:
        h = a * 0.78
        out = hand_rect(-a, -h, a, h, R * 0.008, 31, r=R * 0.16)
    pen.part("bk", outline=out, m=m)
    if lv == 0 and shape in ("patch", "round", "ticket"):
        stitches(pen, "bk/st", _scale([p[:2] + tuple(p[2:]) for p in out], 0, 0, 0.84), True, m=m, dash=R * 0.04,
                 gap=R * 0.032, ink="rose", lw=pen.lw * 0.8)
    return m


def draw_sticker(name, size, pal):
    text, shape, fill, rot, vmid, hf = STICKERS[name]
    pen, R, lv = new_pen(size, pal)
    if lv == 2 and name == "mew":
        text, vmid, hf = "mew", -0.5, 1.0          # на 28 px четыре знака не читаются
    hmax = R * (0.44 if shape.startswith("bubble") else 0.5 if shape in ("ticket", "burst") else 0.58)
    _backing(pen, R, shape if lv < 2 else {"bubble": "bubble", "bubble_r": "bubble_r", "round": "round"}.get(shape, "patch"),
             rot * 0.5 if lv < 2 else 0.0, lv)
    c = R / 2
    cy = c - (R * 0.05 if shape.startswith("bubble") else 0)
    if lv == 0:
        wt = 0.30
        sz = R * 0.36
        while measure(text, sz, "fat", wt) + wt * sz > R * (0.76 if len(text) > 3 else 0.70) or sz * hf + wt * sz > hmax * 1.12:
            sz *= 0.97
        letter(pen, text, c - measure(text, sz, "fat", wt) / 2, cy - vmid * sz, sz, key="s/" + name, fill=fill,
               weight=wt, rot=0, jitter=0.9)
    else:
        lw = pen.lw * (1.7 if lv == 1 else 1.3)
        tr = 10 if lv == 1 else 16
        sz = R * (0.36 if lv == 1 else 0.42)
        while measure(text, sz, "pen", track=tr) + lw > R * (0.68 if lv == 1 else 0.74) or sz * hf + lw > hmax:
            sz *= 0.97
        letter(pen, text, c - measure(text, sz, "pen", track=tr) / 2, cy - vmid * sz, sz, style="pen", key="s/" + name,
               ink="line", lw=lw, track=tr, jitter=0.7 if lv == 1 else 0.3)
    # мелочи только на крупном
    if name == "gg" and lv == 0:
        paw_print(pen, "gg/p", R * 0.76, R * 0.27, s=R / 420.0, rot=18)
    if name == "uwu" and lv <= 1:
        for i, sx in enumerate((-1, 1)):
            pen.blot(f"uwu/b{i}", ellipse_pts(c + sx * R * 0.3, c + R * 0.17, R * 0.055, R * 0.032, 0, 8), "rose", tint=0.8)
    if name == "brb" and lv <= 1:
        kit.tape(pen, "brb/t", R * 0.2, R * 0.2, w=R * 0.3, h=R * 0.13, rot=-32)
    if name == "bye" and lv == 0:
        pen.part("bye/h", outline=[(p[0] * R * 0.07, p[1] * R * 0.07) + tuple(p[2:]) for p in HEART],
                 m=affine(tx=R * 0.78, ty=R * 0.3, rot=12), fill_ink="rose")
    return finish(pen, size)


# ---------------------------------------------------------------- значки

SUBS = [("sub_01m", 1), ("sub_03m", 3), ("sub_06m", 6), ("sub_09m", 9), ("sub_12m", 12), ("sub_24m", 24)]
BITS = [("bits_1", 1), ("bits_100", 100), ("bits_1000", 1000), ("bits_5000", 5000), ("bits_10000", 10000)]


def _round(pen, R, key, fill=None, r=0.455, lv=0, stitch=True):
    c = R / 2
    out = ellipse_pts(c, c, R * r, R * r * 0.98, 0, 14)
    pen.part(key, outline=out, fill_ink=fill)
    if lv == 0 and stitch:
        stitches(pen, key + "/st", ellipse_pts(c, c, R * (r - 0.07), R * (r - 0.07), 0, 14), True, dash=R * 0.05,
                 gap=R * 0.04, ink="rose" if fill is None else "paper", lw=pen.lw * 0.8)


def _ear_badge(pen, R, key, fill, lv):
    """Круглый значок с кошачьими ушками (правое с зазубриной)."""
    cx, cy, r = R / 2, R * 0.56, R * 0.40
    eh = r * 0.52

    def pol(a, rad):
        return (cx + rad * math.cos(math.radians(a)), cy + rad * math.sin(math.radians(a)))

    out = [pol(-150, r), pol(-131, r + eh) + ("c",), pol(-110, r), pol(-90, r - 1), pol(-70, r),
           pol(-50, r + eh) + ("c",), pol(-47, r + eh * 0.66), pol(-52, r + eh * 0.54) + ("c",),
           pol(-44, r + eh * 0.4) + ("c",), pol(-32, r)]
    out += [pol(a, r) for a in np.linspace(-12, 192, 11)]
    pen.part(key, outline=out, fill_ink=fill)
    if lv == 0:
        stitches(pen, key + "/st", [pol(a, r - R * 0.06) for a in np.linspace(10, 170, 9)], False, dash=R * 0.05,
                 gap=R * 0.04, ink="paper", lw=pen.lw * 0.8)
    return cx, cy, r


def _simple_fish(pen, cx, cy, s, key, lv):
    m = affine(tx=cx, ty=cy, rot=-8, sx=s)
    pen.part(key + "/tail", outline=[(34, 0, "c"), (64, -26, "c"), (58, 0), (64, 26, "c")], m=m, fill_ink="rose")
    pen.part(key, outline=[(-42, 0), (-20, -23), (14, -24), (40, -6, "c"), (40, 6, "c"), (14, 24), (-20, 23)], m=m,
             fill_ink="rose")
    pen.blot(key + "/eye", ellipse_pts(-22, -4, 6, 6, 0, 6), "line", m=m, solid_line=True)


def draw_sub(months, size, pal):
    pen, R, lv = new_pen(size, pal)
    c = R / 2
    if months == 1:                      # отпечаток лапки
        _round(pen, R, "b", None, lv=lv)
        if lv < 2:
            paw_button(pen, c, c + R * 0.07, R * 0.56, "paw")
        else:
            paw_print(pen, "paw", c, c + R * 0.05, s=R * 0.62 / 50.0)
    elif months == 3:                    # клубок
        _round(pen, R, "b", None, lv=lv)
        if lv < 2:
            th = [(c + R * 0.2, c + R * 0.16), (c + R * 0.3, c + R * 0.26), (c + R * 0.16, c + R * 0.31),
                  (c - R * 0.1, c + R * 0.29)] if lv == 0 else None
            kit.yarn_ball(pen, c - R * 0.02, c - R * 0.02, R * 0.25, "yarn", thread=th, roll=-20)
        else:
            pen.part("yarn", outline=ellipse_pts(c, c, R * 0.27, R * 0.26, 0, 12), fill_ink="accent")
            for i, off in enumerate((-0.09, 0.09)):
                pen.stroke(f"yarn/w{i}", [(c - R * 0.2, c + R * (off + 0.06)), (c, c + R * off), (c + R * 0.2, c + R * (off - 0.08))])
    elif months == 6:                    # фетровая рыбка
        _round(pen, R, "b", None, lv=lv)
        if lv == 0:
            kit.fish(pen, c - R * 0.04, c, R * 0.62 / 100.0, "fish", rot=-8)
        else:
            _simple_fish(pen, c - R * 0.05, c, R * 0.60 / 100.0, "fish", lv)
    elif months == 9:                    # сердечко-заплатка на розовом
        _round(pen, R, "b", "rose", lv=lv)
        k = R * 0.27
        m = affine(tx=c, ty=c + R * 0.02, rot=-6)
        pen.part("heart", outline=[(p[0] * k, p[1] * k) + tuple(p[2:]) for p in HEART], m=m)
        if lv == 0:
            stitches(pen, "heart/st", [(p[0] * k * 0.68, p[1] * k * 0.68) + tuple(p[2:]) for p in HEART], True, m=m,
                     dash=R * 0.04, gap=R * 0.035, ink="rose", lw=pen.lw * 0.8)
        if lv <= 1:
            q = k * 0.16
            pen.stroke("heart/x1", [(-q, -q - k * 0.06), (q, q - k * 0.06)], m=m)
            pen.stroke("heart/x2", [(q, -q - k * 0.06), (-q, q - k * 0.06)], m=m)
    else:                                # сама Плюшка: 12 — мордочка, 24 — мордочка с глазами-сердечками на бирюзовом
        if months == 24:
            _round(pen, R, "b", "accent", lv=lv, stitch=False)
        spec = dict(eyes="happy", mouth="smile", blush=0.7, ears=(0, 0)) if months == 12 else             dict(eyes="heart", mouth="smile", blush=0.8, ears=(-4, 4))
        sc = R * (0.95 if months == 12 else 0.74) / 500.0
        Mh = compose(affine(tx=c, ty=c + (0 if months == 12 else R * 0.02)), affine(rot=-4 if months == 12 else 4),
                     affine(sx=sc), affine(tx=0, ty=44))
        mini_head(pen, Mh, spec, lv + 1)
    return finish(pen, size)


def _holes(pen, cx, cy, d, r, n, key, thread=True, m=None):
    pts = [(-d, 0), (d, 0)] if n == 2 else [(-d, -d), (d, -d), (d, d), (-d, d)]
    mm = affine(tx=cx, ty=cy) if m is None else m
    if thread:
        if n == 2:
            pen.stroke(key + "/th", [pts[0], pts[1]], m=mm)
        else:
            pen.stroke(key + "/th1", [pts[0], pts[2]], m=mm)
            pen.stroke(key + "/th2", [pts[1], pts[3]], m=mm)
    for i, (x, y) in enumerate(pts):
        pen.blot(f"{key}/h{i}", ellipse_pts(x, y, r, r, 0, 8), "line", m=mm, solid_line=True)


def draw_bits(value, size, pal):
    """Пуговицы: бумажная на 2 дырки → розовая на 4 → бирюзовая → сердечком → кошачья голова."""
    pen, R, lv = new_pen(size, pal)
    c = R / 2
    hr = R * (0.036, 0.045, 0.06)[lv]
    if value in (1, 100, 1000):
        r = {1: 0.36, 100: 0.41, 1000: 0.455}[value]
        fill = {1: None, 100: "rose", 1000: "accent"}[value]
        pen.part("btn", outline=ellipse_pts(c, c, R * r, R * r * 0.97, 0, 14), fill_ink=fill)
        if lv <= 1:
            rim = ellipse_pts(c, c, R * (r - 0.09), R * (r - 0.09), 0, 14)
            if value == 1000 and lv == 0:
                stitches(pen, "btn/rim", rim, True, dash=R * 0.05, gap=R * 0.04, ink="paper", lw=pen.lw * 0.8)
            else:
                pen.stroke("btn/rim", rim, closed=True)
        _holes(pen, c, c, R * (0.085 if value == 1 else 0.075), hr, 2 if value == 1 else 4, "btn", thread=lv == 0)
    elif value == 5000:
        k = R * 0.46
        m = affine(tx=c, ty=c + R * 0.01, rot=-5)
        pen.part("btn", outline=[(p[0] * k, p[1] * k) + tuple(p[2:]) for p in HEART], m=m, fill_ink="rose")
        if lv == 0:
            stitches(pen, "btn/st", [(p[0] * k * 0.76, p[1] * k * 0.76) + tuple(p[2:]) for p in HEART], True, m=m,
                     dash=R * 0.045, gap=R * 0.035, ink="paper", lw=pen.lw * 0.8)
        _holes(pen, 0, 0, R * 0.085, hr, 2, "btn", thread=lv == 0, m=compose(m, affine(ty=-R * 0.04)))
    else:
        sc = R * 0.95 / 500.0
        Mh = compose(affine(tx=c, ty=c), affine(rot=-4), affine(sx=sc), affine(tx=0, ty=44))
        pen.part("btn", outline=K.HEAD, m=Mh, fill_ink="accent")
        if lv == 0:
            stitches(pen, "btn/st", _scale(K.HEAD, 0, -30, 0.8), True, m=Mh, dash=22, gap=17, ink="paper", lw=pen.lw * 0.8)
        d = R * 0.085 / sc
        _holes(pen, 0, 0, d, hr / sc, 4, "btn", thread=lv == 0, m=compose(Mh, affine(ty=-10)))
    return finish(pen, size)


# ---------------------------------------------------------------- выгрузка и листы для проверки

DARK, LIGHT = (24, 24, 27), (247, 247, 248)


def _on(rgba, bg):
    a = rgba[..., 3:4].astype(np.float32) / 255.0
    return (rgba[..., :3] * a + np.array(bg, np.float32) * (1 - a) + 0.5).astype(np.uint8)


def _font(sz):
    return ImageFont.truetype(kit.FONT_HAND, sz)


def check_sheet(items, sizes, fn, title):
    """items: [(имя, {размер: rgba})]. Каждый — на тёмном и на светлом чате в настоящем размере + самый мелкий ×4."""
    big, small = sizes[0], sizes[-1]
    cw = big + sizes[1] + small + small * 4 + 50
    rowh = big + 34
    cols = 2
    rows = (len(items) + cols - 1) // cols
    W = cols * (cw * 2 + 40) + 20
    Hh = rows * rowh + 60
    img = Image.new("RGB", (W, Hh), (60, 60, 66))
    dr = ImageDraw.Draw(img)
    dr.text((16, 8), title, font=_font(30), fill=(240, 232, 215))
    for i, (name, d) in enumerate(items):
        x0 = 20 + (i % cols) * (cw * 2 + 40)
        y0 = 52 + (i // cols) * rowh
        for j, bg in enumerate((DARK, LIGHT)):
            x = x0 + j * cw
            dr.rectangle([x, y0, x + cw - 4, y0 + rowh - 8], fill=bg)
            xx = x + 8
            for s in sizes:
                img.paste(Image.fromarray(_on(d[s], bg)), (xx, y0 + 6 + (big - s) // 2))
                xx += s + 10
            z = Image.fromarray(_on(d[small], bg)).resize((small * 4, small * 4), Image.NEAREST)
            if j == 0 and os.environ.get("ICON_ZOOM"):
                zz = os.path.join(os.path.dirname(fn), "zoom")
                os.makedirs(zz, exist_ok=True)
                row = np.concatenate([np.asarray(Image.fromarray(_on(d[s_], b_)).resize((224, 224), Image.NEAREST))
                                      for b_ in (DARK, LIGHT) for s_ in sizes[1:]], 1)
                Image.fromarray(row).save(os.path.join(zz, name + ".png"))
            img.paste(z, (xx, y0 + 6 + (big - small * 4) // 2))
            dr.text((x + 8, y0 + rowh - 34), name, font=_font(20), fill=(150, 150, 150))
    img.save(fn, quality=92)


def export(group, pal, out=OUT):
    if group == "emotes":
        names = [(n, lambda s, n=n: draw_face(n, s, pal)) for n in FACES] + \
                [("txt_" + n, lambda s, n=n: draw_sticker(n, s, pal)) for n in STICKERS]
        sizes, sub, pre = (112, 56, 28), "emotes", "emote_"
    elif group == "sub":
        names = [(n, lambda s, v=v: draw_sub(v, s, pal)) for n, v in SUBS]
        sizes, sub, pre = (72, 36, 18), "badges_sub", ""
    else:
        names = [(n, lambda s, v=v: draw_bits(v, s, pal)) for n, v in BITS]
        sizes, sub, pre = (72, 36, 18), "badges_bits", ""
    d = os.path.join(out, sub)
    os.makedirs(d, exist_ok=True)
    items = []
    for n, fn in names:
        got = {}
        for s in sizes:
            got[s] = fn(s)
            Image.fromarray(got[s], "RGBA").save(os.path.join(d, f"{pre}{n}_{s}.png"), optimize=True)
        items.append((n, got))
    check_sheet(items, sizes, os.path.join(out, f"{sub}_sheet.jpg"), f"{sub}: {' / '.join(map(str, sizes))} px, dark + light chat, smallest x4")
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--palette", default="cream_rose")
    ap.add_argument("--only", default="")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    pal = PALETTES[a.palette]
    for g in ("emotes", "sub", "bits"):
        if a.only and g not in a.only.split(","):
            continue
        export(g, pal, a.out)
        print("ok", g, flush=True)




def overview(out=OUT):
    """Лист-обзор группы: все ассеты мелко с подписями → alerts_overview.jpg."""
    bg = (74, 90, 120)
    names = ["new_follower", "new_subscriber", "donation", "raid", "cheers", "gift_sub"]
    W = 1800
    img = Image.new("RGB", (W, 1500), bg)
    dr = ImageDraw.Draw(img)
    f = _font(26)
    ink = (243, 231, 211)

    def put(path, x, y, w):
        im = Image.open(path).convert("RGBA")
        h = int(im.height * w / im.width)
        im = im.resize((w, h), Image.LANCZOS)
        img.paste(im, (x, y), im)
        return h

    dr.text((20, 8), "alerts 800x600 (4.5 s, webm alpha) - name plate is empty", font=f, fill=ink)
    for i, n in enumerate(names):
        put(os.path.join(out, n + ".png"), 10 + i * 298, 40, 290)
        dr.text((20 + i * 298, 258), n, font=f, fill=ink)
    dr.text((20, 300), "compact alerts 800x220", font=f, fill=ink)
    for i, n in enumerate(names):
        x, y = 10 + (i % 3) * 596, 336 + (i // 3) * 200
        put(os.path.join(out, n + "_compact.png"), x, y, 580)
        dr.text((x + 10, y + 160), n + "_compact", font=f, fill=ink)
    y = 746
    dr.text((20, y), "stingers 1920x1080, 1.6 s (frame at the cut point)", font=f, fill=ink)
    for i, n in enumerate(("stinger_paw", "stinger_blanket")):
        put(os.path.join(out, n + ".png"), 10 + i * 420, y + 36, 400)
        dr.text((20 + i * 420, y + 266), n, font=f, fill=ink)
    dr.text((880, y), "sub badges 1 / 3 / 6 / 9 / 12 / 24 months and bit badges 1 / 100 / 1000 / 5000 / 10000  (72, 36, 18)", font=_font(22), fill=ink)
    for r, (sub, lst) in enumerate((("badges_sub", SUBS), ("badges_bits", BITS))):
        for i, (n, _) in enumerate(lst):
            x = 880 + i * 150
            yy = y + 40 + r * 120
            xx = x
            for s in (72, 36, 18):
                put(os.path.join(out, sub, f"{n}_{s}.png"), xx, yy + (72 - s) // 2, s)
                xx += s + 6
            dr.text((x, yy + 74), n, font=_font(20), fill=ink)
    y = 1060
    dr.text((20, y), "emotes 112 / 56 / 28", font=f, fill=ink)
    en = FACES + ["txt_" + n for n in STICKERS]
    for i, n in enumerate(en):
        x, yy = 14 + (i % 8) * 222, y + 40 + (i // 8) * 196
        xx = x
        for s in (112, 56, 28):
            put(os.path.join(out, "emotes", f"emote_{n}_{s}.png"), xx, yy + (112 - s) // 2, s)
            xx += s + 4
        dr.text((x, yy + 114), n, font=_font(22), fill=ink)
    img.save(os.path.join(out, "alerts_overview.jpg"), quality=90)


if __name__ == "__main__":
    if "--overview" in sys.argv:
        overview()
    else:
        main()
