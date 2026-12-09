"""Алерты и переходы набора «котёнок» (группа ALERTS). Смайлы и значки — в alerts_icons.py.

Алерты — НЕ петли: пусто → появление → держится → уход → пусто, 4.5 с (54 рисунка), webm VP9 с альфой.
У каждого события своя поза Плюшки и своё действие:

    new_follower    — пришла по следам (отпечатки лапок) и машет
    new_subscriber  — присела, подпрыгнула от радости, над головой выскочило сердечко-заплатка
    donation        — сверху, покачиваясь, падает сердечко; тянется лапкой, ловит и прижимает
    raid            — с двух сторон набегают следы, Плюшка всполошилась: лапы вверх, хвост распушён
    cheers          — подбрасывает монетку, следит глазами, ловит (два раза)
    gift_sub        — коробка трясётся, крышка отлетает, Плюшка выскакивает из коробки

Два размера: большой 800×600 (персонаж + надпись + плашка под имя) и компактный 800×220
(мордочка + надпись + лента под имя). Плашка под имя ПУСТАЯ — туда StreamElements/Streamlabs ставит свой текст;
для показа рядом рендерится превью с примером имени (--name).

Переходы (стингеры) 1920×1080, 1.6 с, 30 кадров/с (движение «на единицах», линия кипит на двойках):
    stinger_paw     — лапа Плюшки ложится на объектив
    stinger_blanket — сверху вниз пролетает вязаный плед с лапками

    .venv/Scripts/python.exe tools/overlay_packs/kitten/alerts.py --alerts [--only raid,cheers_compact] [--name mimi_plays]
    .venv/Scripts/python.exe tools/overlay_packs/kitten/alerts.py --stingers
    .venv/Scripts/python.exe tools/overlay_packs/kitten/alerts.py --test raid:0,6,20,48     # отдельные рисунки в wip
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kit  # noqa: E402
import kitten as K  # noqa: E402
from export import contact_sheet, probe, save_png, bleed  # noqa: E402
from kit import hand_rect, paw_button, paw_print, stitched_heart, stitches, tape  # noqa: E402
from lettering import fit_size, letter, measure  # noqa: E402
from riso import (PALETTES, Canvas, Pen, Textures, affine, compose, draw_text, ellipse_pts, hexc,  # noqa: E402
                  key_seed, xf_points)

OUT = "D:/vvf-offload/overlay_packs/kitten/pack/alerts"
BG = (0x4a, 0x5a, 0x78)      # ровный «игровой» фон для превью

W, H = 800, 600              # большой алерт
CW, CH = 800, 220            # компактный
LW = 4.2
AMP = 0.95
N = 54                       # 4.5 с по 12 рисунков
HOLD = 26                    # рисунок для статичного PNG

# общий таймлайн (в рисунках)
PLATE_IN, PLATE_OUT = 1, 49
TITLE_IN, TITLE_OUT = 4, 47
K_OUT = 48
NAME_IN, NAME_OUT = 7, 47

POP_IN = (0.5, 0.92, 1.08, 0.98)
POP_OUT = (1.08, 0.75, 0.4)


def pop(d, d_in, d_out):
    """Масштаб появления/ухода «хлопком»: 0 — детали в кадре нет."""
    if d < d_in or d >= d_out + len(POP_OUT):
        return 0.0
    if d - d_in < len(POP_IN):
        return POP_IN[d - d_in]
    if d >= d_out:
        return POP_OUT[d - d_out]
    return 1.0


def blink(P, d, at):
    for b in at:
        if d in (b, b + 3):
            P["eyes"] = "half"
        elif d in (b + 1, b + 2):
            P["eyes"] = "closed"


def tab(d, d0, values, default=0.0):
    """Значение из таблицы по рисункам, начиная с d0; вне таблицы — default."""
    i = d - d0
    return values[i] if 0 <= i < len(values) else default


def kM(cx, floor, s, k=1.0, rot=0.0, sy=1.0, dy=0.0):
    """Лист позы 1024 → кадр; масштаб k, поворот и сплющивание sy — вокруг точки пола под котёнком."""
    return compose(affine(tx=cx, ty=floor + dy), affine(rot=rot), affine(sx=s * k, sy=s * k * sy),
                   affine(tx=-512, ty=-946))


def fM(cx, cy, s, k=1.0, rot=0.0):
    """Лист позы 'face' → кадр, вокруг центра мордочки."""
    return compose(affine(tx=cx, ty=cy), affine(rot=rot), affine(sx=s * k), affine(tx=-512, ty=-585))


# ---------------------------------------------------------------- свои детали группы


def plate(pen, cx, cy, w, h, key, k=1.0, rot=-1.0, tape_on=True):
    """Пустая бумажная плашка-билетик под имя (центр cx, cy). Сюда сервис алертов ставит свой текст."""
    m = affine(tx=cx, ty=cy, rot=rot, sx=k)
    hw, hh = w / 2, h / 2
    nt = min(14.0, hw * 0.4)
    tick = [(-hw, -hh, "c"), (hw, -hh + 4, "c"), (hw - 2, -hh * 0.3), (hw - nt, 0, "c"), (hw - 1, hh * 0.3),
            (hw + 2, hh, "c"), (-hw + 2, hh - 2, "c"), (-hw + 1, hh * 0.3), (-hw + nt, 0, "c"), (-hw - 1, -hh * 0.3)]
    pen.part(key, outline=tick, m=m)
    if w > 120:
        ins = hand_rect(-hw + 24, -hh + 10, hw - 24, hh - 10, 1.0, key_seed(key) % 911, r=8)
        stitches(pen, key + "/st", ins, True, m=m, dash=12, gap=9, ink="rose")
    if tape_on and k > 0.9 and w > 160:
        c = xf_points(np.array([[-hw + 18, -hh + 2]], np.float32), m)[0]
        tape(pen, key + "/tape", c[0], c[1], w=h * 0.82, h=h * 0.38, rot=-13 + rot)


def title(pen, text, cx, y, size, key, d, per=2, anchor="c", wave=0.0, **kw):
    """Заголовок события: буквы выписываются по per за рисунок, уходят по четыре с конца."""
    n = len(text)
    vis = min(n, (d - TITLE_IN + 1) * per)
    if d >= TITLE_OUT:
        vis = n - (d - TITLE_OUT + 1) * 4
    if vis <= 0:
        return
    while vis < n and text[vis - 1] == " ":
        vis += 1
    writing = (d - TITLE_IN + 1) * per < n
    newest = vis - 1 if writing else -1

    def bounce(i):
        if i >= newest - (per - 1) and newest >= 0:
            return -size * 0.13
        if wave and not writing:
            return wave * math.sin(2 * math.pi * d / 12.0 - i * 0.9)
        return 0.0

    x0 = cx - measure(text, size, "fat") / 2 if anchor == "c" else cx
    kw.setdefault("shadow", ("line", 0.28))
    letter(pen, text[:vis], x0, y, size, key=key, bounce=bounce, **kw)


def coin(pen, cx, cy, s, key, wx=1.0, rot=0.0):
    """Монетка с лапкой; wx — видимая ширина при вращении (1 — плашмя, ~0.2 — ребром)."""
    k = s / 2.0
    m = compose(affine(tx=cx, ty=cy, rot=rot), affine(sx=wx, sy=1.0))
    pen.part(key, outline=ellipse_pts(0, 0, 0.9 * k, 0.9 * k, 0, 14), m=m, fill_ink="rose")
    if wx > 0.6:
        stitches(pen, key + "/st", ellipse_pts(0, 0, 0.68 * k, 0.68 * k, 0, 12), True, m=m, dash=7, gap=6, ink="paper")
    if wx > 0.4:
        mp = compose(m, affine(sx=k / 62.0))
        pen.blot(key + "/p", [(-17, 4), (0, -6), (17, 4), (13, 20), (0, 24), (-13, 20)], "line", m=mp, solid_line=True)
        for j, (dx, dy) in enumerate(((-21, -14), (-7, -25), (8, -25), (22, -14))):
            pen.blot(f"{key}/p{j}", ellipse_pts(dx, dy, 6.5, 8, dx, 7), "line", m=mp, solid_line=True)
    else:
        pen.stroke(key + "/edge", [(0, -0.6 * k), (0, 0.6 * k)], m=compose(affine(tx=cx, ty=cy, rot=rot)))


def gift_front(pen, cx, floor, w, h, key, k=1.0, rot=0.0):
    """Передняя стенка коробки (низ по центру — cx, floor) с лентой."""
    m = affine(tx=cx, ty=floor, rot=rot, sx=k)
    pen.part(key, outline=hand_rect(-w / 2, -h, w / 2, 0, 2.0, 21), m=m, fill_ink="rose", fill_tint=0.3)
    pen.part(key + "/rib", outline=[(-17, -h + 1, "c"), (17, -h, "c"), (16, -1, "c"), (-16, 0, "c")], m=m,
             fill_ink="accent")
    for i, x in enumerate((-w / 2 + 16, w / 2 - 16)):
        stitches(pen, f"{key}/st{i}", [(x, -h + 14), (x + 1, -h / 2), (x, -12)], False, m=m, dash=10, gap=8, ink="rose")


def gift_lid(pen, cx, cy, w, key, k=1.0, rot=0.0):
    """Крышка с бантом (центр cx, cy)."""
    m = affine(tx=cx, ty=cy, rot=rot, sx=k)
    hw = w / 2
    for i, s in enumerate((-1, 1)):
        loop = [(0, -16, "c"), (s * 16, -52), (s * 56, -58), (s * 52, -24)]
        pen.part(f"{key}/bow{i}", outline=loop, m=m, fill_ink="accent")
    pen.part(key, outline=hand_rect(-hw, -18, hw, 18, 1.6, 22, r=5), m=m, fill_ink="rose")
    pen.part(key + "/rib", outline=[(-18, -19, "c"), (18, -19, "c"), (17, 19, "c"), (-17, 19, "c")], m=m, fill_ink="accent")
    pen.part(key + "/knot", outline=ellipse_pts(0, -20, 11, 9, 0, 8), m=m, fill_ink="accent")


def pose_hold(pen, M, P, key="k"):
    """Как поза 'donate', но предмет рисует вызывающий (P['item_fn'](pen, x, y, масштаб) или None — лапы пустые)."""
    Q = dict(K.DEFAULT)
    Q.update(P)
    P = Q
    br = P["breath"]
    Mb = compose(M, affine(sy=1 + br * 0.018, sx=1 - br * 0.006, pivot=(512, 946)))
    K.tail_part(pen, Mb, key + "/tail", P, K.SIT_TAIL)
    spot = [(330, 800), (362, 770), (396, 800), (404, 862), (372, 904), (334, 892)]
    pen.part(key + "/body", outline=K.SIT_BODY, m=Mb, extra_fills=[(spot, "rose", None)],
             lines=[([(366, 780), (398, 840), (392, 904)], False), ([(658, 780), (628, 840), (636, 904)], False)])
    K.paw(pen, Mb, key + "/pawL", 448, 922)
    K.paw(pen, Mb, key + "/pawR", 578, 922)
    K.scarf(pen, Mb, key + "/scarf", swing=P.get("scarf_swing", 0.0), end_side=-1)
    Mh = compose(Mb, affine(tx=512 + P["head_dx"], ty=402 + P["head_dy"]), affine(rot=P["head_rot"], pivot=(0, 150)))
    K.head(pen, Mh, P, key + "/head")
    iy = 748 + P.get("bob", 0.0)
    spread = P.get("spread", 0.0)      # лапы разведены (предмет в воздухе)
    for s, k in ((-1, "L"), (1, "R")):
        sil, _ = K.tube([(512 + s * 118, 660), (512 + s * (132 + spread), 720), (512 + s * (112 + spread), iy + 12)], 27, 29)
        pen.part(f"{key}/arm{k}", outline=sil, m=Mb)
    fn = P.get("item_fn")
    if fn:
        c = xf_points(np.array([[512, iy]], np.float32), Mb)[0]
        fn(pen, float(c[0]), float(c[1]), float(np.linalg.norm(Mb[:, 0])))
    for s, k in ((-1, "L"), (1, "R")):
        K.paw(pen, Mb, f"{key}/hold{k}", 512 + s * (98 + spread), iy + 14, 36, 30, rot=s * 62)


def kit_kitten(pen, M, pose, P):
    K.kitten(pen, M, pose, P)


# ---------------------------------------------------------------- большие алерты: действие Плюшки

KX, FLOOR, KS = 400, 362, 0.40
TITLE_Y, PLATE_CY, PLATE_W, PLATE_H = 452, 541, 440, 80


def sc_follower(pen, d):
    # пришла по следам слева
    steps = [(96, 350), (144, 326), (194, 352), (242, 328)]
    for i, (x, y) in enumerate(steps):
        if 1 + i <= d < 13 + i * 2:
            paw_print(pen, f"fp{i}", x, y, 0.62, rot=82 + (9 if i % 2 else -9))
    k = pop(d, 5, K_OUT)
    if not k:
        return
    P = dict(eyes="open", mouth="smile", head_rot=6, tail=9 * math.sin(2 * math.pi * d / 30), look=(3, -1),
             breath=math.sin(2 * math.pi * d / 30))
    P["wave_angle"] = -136
    if 9 <= d < 27 or 35 <= d < 43:
        P["wave_angle"] = -136 + (-15, 0, 15, 0)[(d - 9) % 4]
        P["scarf_swing"] = (4, 0, -4, 0)[(d - 9) % 4]
    if d < 9:
        P.update(mouth="w", head_rot=0)
    if 18 <= d < 27:
        P.update(eyes="happy", mouth="open", head_rot=9)
    if 27 <= d < 35:
        P.update(head_rot=3, look=(0, 0))
    if d in (15, 16):
        P["ear_r"] = 13
    if 35 <= d < 43:
        P.update(mouth="open", head_rot=8)
    blink(P, d, (30, 44))
    kit_kitten(pen, kM(KX + 10, FLOOR, KS, k), "wave", P)


def sc_subscriber(pen, d):
    k = pop(d, 2, K_OUT)
    if k:
        if d < 8:
            sq = 0.9 if d in (6, 7) else 1.0
            P = dict(eyes="wide", mouth="o", ear_l=-8, ear_r=-8, head_dy=6 if d in (6, 7) else -4)
            kit_kitten(pen, kM(KX, FLOOR, KS, k, sy=sq), "sit", P)
        else:
            lift = tab(d, 8, (40, 64, 72, 64, 40, 0)) or tab(d, 22, (38, 62, 62, 38, 0)) or tab(d, 34, (38, 62, 62, 38, 0))
            land = d in (13, 26, 38)
            a = 7 if (d // 2) % 2 else -7
            P = dict(eyes="happy", mouth="open", lift=lift, armL=-147 + a, armR=-33 - a, head_rot=-5 + a * 0.5,
                     ear_l=-10, ear_r=10, tail=-14 + a, scarf_swing=18 + lift * 0.1)
            if 15 <= d < 21 or 40 <= d < 47:
                P.update(eyes="open", mouth="smile", head_rot=4, look=(5, -6))
                blink(P, d, (17, 43))
            kit_kitten(pen, kM(KX, FLOOR + 14, KS, k, sy=0.93 if land else 1.0), "joy", P)
    # сердечко-заплатка выскочило над ухом (подписка); второе, поменьше — на втором прыжке
    kh = pop(d, 10, K_OUT)
    if kh:
        bob = 5 * math.sin(2 * math.pi * d / 15)
        stitched_heart(pen, 604, 92 + bob, 72 * kh, key="subh", rot=10 + 5 * math.sin(2 * math.pi * d / 30))
    kh2 = pop(d, 24, K_OUT)
    if kh2:
        stitched_heart(pen, 200, 128 - 4 * math.sin(2 * math.pi * d / 15), 46 * kh2, key="subh2", rot=-14, cross=False)


def sc_donation(pen, d):
    k = pop(d, 2, K_OUT)
    hx, hy = KX, FLOOR - KS * (946 - 748)          # где сердечко лежит в лапах
    if 4 <= d < 13:
        # сердечко падает, покачиваясь как лист
        t = max(0.0, (d - 6) / 6.0)
        y = 58 + (hy - 58) * t * t
        x = KX + 150 * (1 - t ** 3) + 14 * math.sin(math.pi * 3 * t)
        rot = 24 * (1 - t) * math.sin(math.pi * 2.2 * t + 0.6) - 5
        kh = tab(d, 4, POP_IN, 1.0)
    if not k:
        return
    if d < 13:
        P = dict(eyes="open", mouth="w", head_rot=-3, tail=6)
        if d >= 5:
            P.update(eyes="wide", mouth="o", look=(9, -8), head_rot=7, head_dy=-5, ear_l=-8, ear_r=-8)
        if 9 <= d < 13:
            P["arm"] = dict(angle=(-24, -40, -46, -30)[d - 9], reach=(180, 236, 250, 200)[d - 9], bend=-16)
        kit_kitten(pen, kM(KX, FLOOR, KS, k), "sit", P)
        if d >= 4:
            stitched_heart(pen, x, y, 216 * KS * kh, key="dh", rot=rot)
        return
    P = dict(eyes="happy", mouth="smile", head_rot=5, item="heart", bob=tab(d, 13, (16, -9, 4)), blush=0.7,
             tail=8 * math.sin(2 * math.pi * d / 30), item_rot=-5)
    if 20 <= d < 29:
        P.update(head_rot=-6, item_rot=4, mouth="open")
    if 29 <= d < 38:      # прижала к себе
        P.update(eyes="closed", mouth="smile", bob=-26 + (3 if d % 4 < 2 else 0), head_rot=8, head_dy=6, blush=0.9,
                 item_rot=-9, ear_l=8, ear_r=8)
    if d >= 38:
        P.update(eyes="open", mouth="smile", head_rot=-3, bob=tab(d, 38, (-12, -3)))
        blink(P, d, (42,))
    kit_kitten(pen, kM(KX, FLOOR, KS, k), "donate", P)


def sc_raid(pen, d):
    # следы набегают с двух сторон тремя волнами
    for wv, d0 in enumerate((1, 17, 33)):
        for i in range(5):
            if d0 + i <= d < d0 + i + 7 and d < K_OUT + 1:
                yy = 306 if i % 2 else 280
                paw_print(pen, f"rl{wv}{i}", 44 + i * 44, yy, 0.6, rot=84 + (8 if i % 2 else -8))
                paw_print(pen, f"rr{wv}{i}", 756 - i * 44, yy + 8, 0.6, rot=-84 - (8 if i % 2 else -8))
    k = pop(d, 4, K_OUT)
    if not k:
        return
    active = 6 <= d < 19 or 24 <= d < 35 or 39 <= d < 46
    wv = (0, 1, 0, -1)[d % 4] if active else 0.0
    P = dict(eyes="wide", mouth="o", ear_l=-8, ear_r=-8, head_dy=-6, wave=wv, puff=min(1.0, 0.4 + (d - 4) * 0.2),
             head_rot=(-3, 0, 3, 0)[d % 4] if active else 0, look=((-6, 0, 6, 0)[(d // 2) % 4], 0))
    if d >= 19:
        P.update(eyes="happy", mouth="open", ear_l=-4, ear_r=-4, look=(0, 0))
    if 35 <= d < 39:
        P.update(eyes="open", mouth="smile")
    hop = 10 if active and d % 4 == 1 else 0
    kit_kitten(pen, kM(KX, FLOOR, KS, k, dy=-hop), "raid", P)


def _flip(d, d0, n=9):
    """Полёт монетки: доля 0..1 или None, если монетка в лапах."""
    if d0 <= d < d0 + n:
        return (d - d0 + 1) / (n + 1.0)
    return None


def sc_cheers(pen, d):
    k = pop(d, 2, K_OUT)
    if not k:
        return
    M = kM(KX, FLOOR, KS, k)
    u = _flip(d, 9)
    d0 = 9
    if u is None:
        u, d0 = _flip(d, 30), 30
    P = dict(eyes="open", mouth="smile", head_rot=-4, look=(0, 5), tail=7 * math.sin(2 * math.pi * d / 30))
    if d in (7, 8, 28, 29):                       # замах: присела, монетка ниже
        P.update(bob=14, head_dy=5, look=(0, 8), mouth="w")
    if u is not None:
        arc = 4 * u * (1 - u)
        sx_, sy_ = 512 + 430 * math.sin(math.pi * u) ** 0.7, 748 - 560 * arc
        P.update(eyes="wide", mouth="o", spread=16, bob=-18 if d == d0 else 0, head_rot=5 + 5 * arc,
                 look=(8 * arc + 2, -9 * arc), ear_l=-6, ear_r=-6, head_dy=-4 * arc)
        pose_hold(pen, M, P)
        c = xf_points(np.array([[sx_, sy_]], np.float32), M)[0]
        ph = (d - d0) * 65.0
        wx = max(0.3, abs(math.cos(math.radians(ph))))
        coin(pen, c[0], c[1], 200 * KS * k, "coin", wx=wx)
        return
    caught = d in range(18, 27) or d >= 39
    if caught:
        P.update(eyes="happy", mouth="open", head_rot=(6, -6)[(d // 3) % 2], bob=tab(d, 18, (12, -6, 2)) or
                 tab(d, 39, (12, -6, 2)), look=(0, 0), blush=0.75)
    if 27 <= d < 28:
        P.update(eyes="open", mouth="smile")
    blink(P, d, (4,))
    P["item_fn"] = lambda pen_, x, y, sc: coin(pen_, x, y, 200 * sc, "coin")
    pose_hold(pen, M, P)
    if caught and (d - 18) % 21 < 6:              # короткие штрихи вокруг пойманной монетки
        c = xf_points(np.array([[512, 748]], np.float32), M)[0]
        for i, a in enumerate((-150, -90, -30)):
            ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
            pen.stroke(f"cs{i}", [(c[0] + ca * 52, c[1] + sa * 52), (c[0] + ca * 70, c[1] + sa * 70)])


LID_PATH = [(436, 150, 15), (524, 84, 70), (600, 76, 150), (634, 120, 240), (626, 190, 330), (604, 232, 420),
            (594, 250, 440), (596, 244, 435), (594, 246, 438)]
BOX_W, BOX_H = 262, 128


def sc_gift(pen, d):
    cv = pen.cv
    floor = FLOOR + 4
    rim = floor - BOX_H
    kb = pop(d, 1, K_OUT + 1)
    if not kb:
        return
    shake = tab(d, 6, (5, -5, 4, -4, 2, 0))
    hop = 8 if d in (6, 8) else 0
    # Плюшка выскакивает: видна только над краем коробки
    if 12 <= d < K_OUT - 1:
        dy = tab(d, 12, (130, -26, 8)) or tab(d, 23, (-16, -22, -8)) or tab(d, 34, (-16, -22, -8)) or \
            tab(d, K_OUT - 3, (70, 190))
        a = 7 if (d // 2) % 2 else -7
        P = dict(eyes="happy", mouth="open", armL=-147 + a, armR=-33 - a, head_rot=-4, ear_l=-8, ear_r=8, tail=-10,
                 lift=0)
        if 18 <= d < 23 or 27 <= d < 34:
            P.update(eyes="open", mouth="smile", head_rot=7, look=(8, 5), armL=-140, armR=-40)
            blink(P, d, (29,))
        if d >= 38:
            P.update(eyes="open", mouth="smile", head_rot=-3, armL=-140 + a * 0.5, armR=-40)
            blink(P, d, (41,))
        clip = np.zeros((cv.H, cv.W), np.float32)
        clip[:int(rim) + 4, :] = 1.0
        cv.clip = clip
        kit_kitten(pen, kM(KX, floor + 6, KS, 1.0, dy=dy), "joy", P)
        cv.clip = None
    gift_front(pen, KX, floor - hop, BOX_W, BOX_H, "gbox", kb, rot=shake)
    # крышка: на коробке → отлетает → лежит справа
    if d < 12:
        m = affine(tx=KX, ty=floor - hop, rot=shake, sx=kb)
        c = xf_points(np.array([[0, -BOX_H - 14]], np.float32), m)[0]
        gift_lid(pen, c[0], c[1], BOX_W + 26, "glid", kb, rot=shake)
    else:
        x, y, r = LID_PATH[min(d - 12, len(LID_PATH) - 1)]
        gift_lid(pen, x, y, BOX_W + 26, "glid", kb, rot=r)


BIG = {
    "new_follower": dict(title="new follower", scene=sc_follower, size=56),
    "new_subscriber": dict(title="new subscriber", scene=sc_subscriber, size=56),
    "donation": dict(title="donation", scene=sc_donation, size=60),
    "raid": dict(title="raid!", scene=sc_raid, size=78, wave=5.0, front=True),
    "cheers": dict(title="cheers", scene=sc_cheers, size=62),
    "gift_sub": dict(title="gift sub", scene=sc_gift, size=58, front=True),
}


def draw_big(name, tex, d, sample_name=None):
    cfg = BIG[name]
    tex.use(d % 3)
    cv = Canvas(tex, opaque=False)
    pen = Pen(cv, d, LW, amp=AMP)
    size = fit_size(cfg["title"], 640, cfg["size"])
    ty = TITLE_Y + (10 if name == "raid" else 0)
    if not cfg.get("front"):
        title(pen, cfg["title"], 400, ty, size, "ttl/" + name, d, wave=cfg.get("wave", 0.0))
    cfg["scene"](pen, d)
    if cfg.get("front"):
        title(pen, cfg["title"], 400, ty, size, "ttl/" + name, d, wave=cfg.get("wave", 0.0))
    kp = pop(d, PLATE_IN, PLATE_OUT)
    if kp:
        plate(pen, 400, PLATE_CY, PLATE_W, PLATE_H, "plate/" + name, kp)
    clean = cv.rgba8()
    if sample_name and NAME_IN <= d < NAME_OUT:
        fs = PLATE_H * 0.62
        draw_text(cv, sample_name, kit.FONT_HAND, fs, 400, PLATE_CY - PLATE_H / 2 + PLATE_H * 0.1, d, LW, "nm", mode="solid",
                  anchor="c", amp=0.6)
    return clean, cv.rgba8()


# ---------------------------------------------------------------- компактные алерты

FX, FY, FS = 98, 124, 0.2
C_PLATE = (176, 160, 606, 84)        # левый край, центр y, ширина, высота
C_TITLE_X, C_TITLE_Y = 204, 98
C_ICON = (724, 62)
UNROLL = (0.16, 0.5, 0.86, 1.04)
ROLLUP = (1.03, 0.6, 0.2)


def _face(pen, d, P, k_in=3, rot=0.0, dy=0.0):
    k = pop(d, k_in, K_OUT)
    if k:
        Q = dict(emo=None)
        Q.update(P)
        kit_kitten(pen, fM(FX, FY + dy, FS, k, rot), "face", Q)


def cs_follower(pen, d):
    ki = pop(d, 8, TITLE_OUT)
    if ki:
        tap = 1.16 if d in (12, 13, 18, 19, 34, 35) else 1.0
        paw_button(pen, C_ICON[0], C_ICON[1] + 6, 74 * ki * tap, "cpaw")
    P = dict(eyes="open", mouth="smile", head_rot=5, look=(4, 0))
    nod = 9 if d in (10, 11, 16, 17) else 0
    if 20 <= d < 30:
        P.update(eyes="happy", mouth="open", head_rot=-4)
    if d in (32, 33):
        P["ear_r"] = 13
    blink(P, d, (37,))
    return P, dict(dy=nod)


def cs_subscriber(pen, d):
    ki = pop(d, 8, TITLE_OUT)
    if ki:
        pulse = 1.14 if d in (14, 15, 24, 25, 36, 37) else 1.0
        stitched_heart(pen, C_ICON[0], C_ICON[1] + 4, 72 * ki * pulse, key="ch", rot=8)
    P = dict(emo="love", head_rot=(-5, -5, 3, 3)[(d // 3) % 4])
    if d < 8:
        P = dict(eyes="wide", mouth="o")
    return P, dict(dy=-6 if d in (9, 10, 24, 25) else 0)


def cs_donation(pen, d):
    if d >= 6 and pop(d, 6, TITLE_OUT):
        t = min(1.0, (d - 6) / 5.0)
        y = 8 + (C_ICON[1] + 4 - 8) * t * t + tab(d, 11, (0, -9, -3))
        rot = 22 * (1 - t) * math.sin(math.pi * 2 * t + 0.5) - 6
        kh = tab(d, 6, POP_IN, 1.0) if d < TITLE_OUT else pop(d, 6, TITLE_OUT)
        stitched_heart(pen, C_ICON[0] + 30 * (1 - t), y, 70 * kh, key="cdh", rot=rot)
    P = dict(eyes="happy", mouth="smile", head_rot=4, blush=0.75)
    if d < 12:
        P = dict(eyes="wide", mouth="o", look=(9, -7), head_rot=6)
    if 24 <= d < 34:
        P.update(eyes="closed", head_rot=-6, blush=0.9)
    return P, {}


def cs_raid(pen, d):
    for wv, d0 in enumerate((6, 22, 36)):
        for i in range(4):
            if d0 + i <= d < d0 + i + 6 and d < TITLE_OUT:
                paw_print(pen, f"cr{wv}{i}", 772 - i * 40, 44 + (14 if i % 2 else 0), 0.5, rot=-82 - (8 if i % 2 else -8))
    active = 6 <= d < 18 or 22 <= d < 32 or 36 <= d < 44
    P = dict(eyes="wide", mouth="o", ear_l=-9, ear_r=-9, look=((-7, 0, 7, 0)[(d // 2) % 4], 0))
    if 18 <= d < 22 or d >= 32:
        P.update(eyes="happy", mouth="open", look=(0, 0))
    return P, dict(rot=(-4, 0, 4, 0)[d % 4] if active else 0)


def cs_cheers(pen, d):
    ki = pop(d, 8, TITLE_OUT)
    u = _flip(d, 12, 8)
    if u is None:
        u = _flip(d, 30, 8)
    if ki:
        if u is not None:
            d0 = 12 if d < 24 else 30
            wx = max(0.3, abs(math.cos(math.radians((d - d0) * 65.0))))
            coin(pen, C_ICON[0], C_ICON[1] + 8 - 30 * 4 * u * (1 - u), 68, "cc", wx=wx)
        else:
            land = 3 if d in (20, 38) else 0
            coin(pen, C_ICON[0], C_ICON[1] + 8 + land, 68 * ki, "cc")
    P = dict(eyes="open", mouth="smile", look=(8, -2), head_rot=4)
    if u is not None:
        P.update(eyes="wide", mouth="o", look=(9, -8 * 4 * u * (1 - u)))
    elif d >= 20 and not (27 <= d < 30):
        P.update(eyes="happy", mouth="open", look=(0, 0), head_rot=(-5, 5)[(d // 3) % 2])
    return P, {}


def cs_gift(pen, d):
    ki = pop(d, 8, TITLE_OUT)
    if ki:
        sh = tab(d, 13, (4, -4, 3, -3)) or tab(d, 30, (4, -4, 3, -3))
        hop = 10 if d in (12, 29) else 0
        kit.icon(pen, "gift", C_ICON[0] + sh, C_ICON[1] + 4 - hop, 74 * ki, key="cg")
    P = dict(eyes="open", mouth="smile", look=(8, -3), head_rot=5)
    if 17 <= d < 28 or d >= 34:
        P.update(eyes="happy", mouth="open", look=(0, 0), head_rot=-4)
    blink(P, d, (9,))
    return P, dict(dy=-7 if d in (17, 18, 34, 35) else 0)


COMPACT = {
    "new_follower": cs_follower, "new_subscriber": cs_subscriber, "donation": cs_donation, "raid": cs_raid,
    "cheers": cs_cheers, "gift_sub": cs_gift,
}


def draw_compact(name, tex, d, sample_name=None):
    tex.use(d % 3)
    cv = Canvas(tex, opaque=False)
    pen = Pen(cv, d, LW, amp=AMP)
    x0, cy, w, h = C_PLATE
    f = tab(d, PLATE_IN, UNROLL, 1.0) if d < PLATE_OUT else tab(d, PLATE_OUT, ROLLUP, 0.0)
    if d < PLATE_IN:
        f = 0.0
    if f:
        plate(pen, x0 + w * f / 2, cy, w * f, h, "cplate/" + name, rot=0.0, tape_on=False)
    ttl = BIG[name]["title"]
    size = fit_size(ttl, 486, 44)
    title(pen, ttl, C_TITLE_X, C_TITLE_Y, size, "cttl/" + name, d, anchor="l", wave=3.0 if name == "raid" else 0.0)
    P, kw = COMPACT[name](pen, d)
    _face(pen, d, P, **kw)
    clean = cv.rgba8()
    if sample_name and NAME_IN <= d < NAME_OUT:
        fs = h * 0.64
        draw_text(cv, sample_name, kit.FONT_HAND, fs, x0 + w / 2 + 14, cy - h / 2 + h * 0.08, d, LW, "nm", mode="solid",
                  anchor="c", amp=0.6)
    return clean, cv.rgba8()


# ---------------------------------------------------------------- рендер алерта: чистый webm + превью с именем


def _on_bg(rgba, bg=BG):
    a = rgba[..., 3:4].astype(np.float32) / 255.0
    return (rgba[..., :3].astype(np.float32) * a + np.array(bg, np.float32) * (1 - a) + 0.5).astype(np.uint8)


def render_alert(draw, n, base, paper=(243, 231, 211), hold=HOLD):
    """draw(d) → (чистый RGBA, RGBA с примером имени). Пишет base.webm (альфа, без имени), base_preview.mp4
    (с именем, на фоне), base.png (статичный кадр без имени), base_sheet.jpg."""
    first = draw(0)
    h, w = first[0].shape[:2]
    os.makedirs(os.path.dirname(base), exist_ok=True)
    if first[0][..., 3].max() != 0:
        raise RuntimeError("первый рисунок не пустой: " + base)
    src = ["-f", "rawvideo", "-s", f"{w}x{h}", "-framerate", "12"]
    dur = f"{n / 12.0:.4f}"
    p1 = subprocess.Popen(["ffmpeg", "-v", "error", "-y", *src, "-pix_fmt", "rgba", "-i", "-", "-vf", "fps=30", "-t", dur,
                           "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "28", "-row-mt", "1", "-deadline", "good",
                           "-cpu-used", "2", "-pix_fmt", "yuva420p", "-auto-alt-ref", "0", "-metadata:s:v:0",
                           "alpha_mode=1", base + ".webm"], stdin=subprocess.PIPE)
    p2 = subprocess.Popen(["ffmpeg", "-v", "error", "-y", *src, "-pix_fmt", "rgb24", "-i", "-", "-vf", "fps=30", "-t", dur,
                           "-c:v", "libx264", "-crf", "20", "-preset", "slow", "-tune", "animation", "-pix_fmt",
                           "yuv420p", "-movflags", "+faststart", base + "_preview.mp4"], stdin=subprocess.PIPE)
    try:
        for d in range(n):
            clean, named = first if d == 0 else draw(d)
            p1.stdin.write(np.ascontiguousarray(bleed(clean, paper)).tobytes())
            p2.stdin.write(np.ascontiguousarray(_on_bg(named)).tobytes())
            if d == hold:
                save_png(clean, base + ".png")
            if d == n - 1 and clean[..., 3].max() != 0:
                raise RuntimeError("последний рисунок не пустой: " + base)
        for p in (p1, p2):
            p.stdin.close()
            if p.wait() != 0:
                raise RuntimeError("ffmpeg упал: " + base)
    finally:
        for p in (p1, p2):
            if p.poll() is None:
                p.kill()          # только свои процессы
    contact_sheet(base + "_preview.mp4", base + "_sheet.jpg", every_s=0.5, cols=5, width=400)


def decode_alpha_stats(path):
    """По каждому кадру webm: доля непрозрачных (>250) и прозрачных (<5) пикселей."""
    st = probe(path)["streams"][0]
    w, h = st["width"], st["height"]
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-c:v", "libvpx-vp9", "-i", path, "-f", "rawvideo", "-pix_fmt", "rgba",
                          "-"], stdout=subprocess.PIPE)
    out = []
    sz = w * h * 4
    while True:
        buf = p.stdout.read(sz)
        if len(buf) < sz:
            break
        a = np.frombuffer(buf, np.uint8).reshape(h, w, 4)[..., 3]
        out.append((float((a > 250).mean()), float((a < 5).mean()), int(a.min())))
    p.wait()
    return out


# ---------------------------------------------------------------- стингеры 1920×1080

SW, SH = 1920, 1080
SLW = 4.6
SN = 48                      # 1.6 с при 30 кадрах/с


def _ease(u, p=2.0):
    u = min(1.0, max(0.0, u))
    return u ** p


def stinger_paw(pen, f):
    """Лапа поднимается снизу и ложится подушечками на объектив; кадр закрыт мехом и подушечкой."""
    if f < 1 or f > 44:
        return
    K_FULL = 11.8
    if f <= 15:
        u = f / 15.0
        k = 1.3 + (K_FULL - 1.3) * _ease(u, 2.3)
        cy = 1330 - (1330 - 566) * _ease(u, 1.5)
        cx = 960 + 120 * (1 - u)
        rot = -10 * (1 - u)
    elif f <= 27:
        press = (1.0, 1.03, 1.045, 1.05, 1.05, 1.05, 1.05, 1.05, 1.05, 1.045, 1.03, 1.0)[f - 16]
        k, cx, cy, rot = K_FULL * press, 960, 566, 0.0
    else:
        u = (f - 27) / 17.0
        k = K_FULL - (K_FULL - 1.3) * (1 - _ease(1 - u, 2.3))
        cy = 566 + (1350 - 566) * (1 - _ease(1 - u, 1.5))
        cx = 960 - 150 * u
        rot = 12 * u
    m = affine(tx=cx, ty=cy, rot=rot, sx=k)
    # мех: ладошка + лапа, уходящая вниз за кадр
    fur = [(-96, -60), (-70, -112), (0, -132), (70, -112), (96, -60), (104, 10), (100, 90), (112, 400, "c"),
           (-112, 400, "c"), (-100, 90), (-104, 10)]
    pen.part("sp/fur", outline=fur, m=m)
    sq = 1.0 + (0.05 if 16 <= f <= 27 else 0.0)
    for j, (dx, dy, rx, ry, rt) in enumerate(((-56, -44, 15, 20, -24), (-20, -74, 16, 21, -8), (20, -74, 16, 21, 8),
                                              (56, -44, 15, 20, 24))):
        pen.part(f"sp/toe{j}", outline=ellipse_pts(dx, dy, rx * sq, ry * sq, rt, 10), m=m, fill_ink="rose", fill_tint=0.7)
    pad = [(-44, 22), (-27, -8), (0, -18), (27, -8), (44, 22), (37, 54), (15, 64), (0, 58), (-15, 64), (-37, 54)]
    pad = [(x * sq, y * sq) for x, y in pad]
    pen.part("sp/pad", outline=pad, m=m, fill_ink="rose")
    # шерстинки по краю ладошки
    for i, (x, y, a) in enumerate(((-90, -84, -130), (-36, -124, -100), (40, -122, -78), (92, -80, -48))):
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        pen.stroke(f"sp/h{i}", [(x - ca * 5, y - sa * 5), (x + ca * 7, y + sa * 7)], m=m)


def stinger_blanket(pen, f):
    """Вязаный плед с лапками пролетает сверху вниз; посередине закрывает кадр целиком."""
    if f < 1 or f > 44:
        return
    HB = 1560
    keys = [(1, -HB - 70), (13, -HB + 1080 + 70), (29, -70), (44, 1160)]
    for (f0, y0), (f1, y1) in zip(keys, keys[1:]):
        if f0 <= f <= f1:
            u = (f - f0) / (f1 - f0)
            if f1 == 13:
                u = 1 - (1 - u) ** 1.6       # влетает и тормозит
            elif f0 == 29:
                u = u ** 1.7                 # сползает, ускоряясь
            top = y0 + (y1 - y0) * u
            break
    bot = top + HB
    ph = f * 0.55
    xs = np.linspace(-70, SW + 70, 12)

    def edge(y, amp, k):
        return [(float(x), y + amp * math.sin(x / 260.0 * k + ph)) for x in xs]

    eb = edge(bot, 16, 1.0)
    et = edge(top, 9, 1.3)
    out = [(xs[0], top, "c")] + et[1:-1] + [(xs[-1], top, "c"), (xs[-1], bot, "c")] + eb[-2:0:-1] + [(xs[0], bot, "c")]
    pen.part("sb/cloth", outline=out, fill_ink="rose", fill_tint=0.3)
    # полосы: сплошная роза с бумажным стежком, между ними ряд лапок
    period = 390
    n = int(HB / period)
    for i in range(n):
        y = top + 150 + i * period
        if -90 < y < SH + 90 and y < bot - 70:
            band = [(-80, y - 36, "c"), (SW / 2, y - 34 + 4 * math.sin(ph + i)), (SW + 80, y - 36, "c"),
                    (SW + 80, y + 36, "c"), (SW / 2, y + 38 + 4 * math.sin(ph + i)), (-80, y + 36, "c")]
            pen.part(f"sb/band{i}", outline=band, fill_ink="rose")
            stitches(pen, f"sb/bst{i}", [(-40, y), (SW / 2, y + 3), (SW + 40, y)], False, dash=30, gap=22, ink="paper",
                     lw=SLW * 1.2)
        yp = y + period / 2
        if -120 < yp < SH + 120 and yp < bot - 110:
            for j in range(6):
                x = 150 + j * 330 + (165 if i % 2 else 0)
                if j == 2 and i == 1:
                    kit.yarn_ball(pen, x, yp, 62, f"sb/yarn{i}", roll=f * 5)
                else:
                    paw_print(pen, f"sb/p{i}{j}", x, yp, 2.3, rot=(-16, 10, -6, 18, -12, 8)[j])
    # бахрома по нижнему и верхнему краю
    for nm, e, sg in (("b", eb, 1), ("t", et, -1)):
        ex = np.array(e, np.float32)
        for j, x in enumerate(np.arange(-40, SW + 40, 46)):
            y = float(np.interp(x, ex[:, 0], ex[:, 1]))
            if -80 < y < SH + 80:
                sway = 7 * math.sin(ph + j * 0.7)
                pen.stroke(f"sb/fr{nm}{j}", [(x, y), (x + sway * 0.4, y + sg * 26), (x + sway, y + sg * 52)])


STINGERS = {"stinger_paw": stinger_paw, "stinger_blanket": stinger_blanket}


def draw_stinger(name, tex, f):
    b = f * 12 // 30                      # линия и зерно кипят на двойках, движение — каждый кадр
    tex.use(b % 3)
    cv = Canvas(tex, opaque=False)
    pen = Pen(cv, b, SLW, amp=1.05)
    STINGERS[name](pen, f)
    return cv.rgba8()


def render_stinger(name, pal, out=OUT):
    from export import preview_on_bg, render_loop
    tex = Textures(SW, SH, pal, seed=5, variants=3)
    paper = tuple(int(c * 255) for c in hexc(pal.paper))
    base = os.path.join(out, name)
    render_loop(lambda f: draw_stinger(name, tex, f), SN, base + ".webm", alpha=True, fps_draw=30, fps=30,
                bleed_color=paper, crf=30)
    stats = decode_alpha_stats(base + ".webm")
    full = [i for i, (op, tr, mn) in enumerate(stats) if mn > 250]
    info = dict(name=name, frames=len(stats), fps=30, duration_ms=round(len(stats) / 30 * 1000),
                first_empty=stats[0][1] > 0.999, last_empty=stats[-1][1] > 0.999)
    if full:
        mid = (full[0] + full[-1] + 1) / 2.0 / 30 * 1000
        info.update(full_from_ms=round(full[0] / 30 * 1000), full_to_ms=round((full[-1] + 1) / 30 * 1000),
                    transition_point_ms=int(round(mid)), full_frames=[full[0], full[-1]])
        save_png(draw_stinger(name, tex, (full[0] + full[-1]) // 2), base + ".png")
    preview_on_bg(base + ".webm", base + "_preview.mp4")
    contact_sheet(base + ".webm", base + "_sheet.jpg", every_s=0.1, cols=6, width=420)
    with open(base + ".json", "w", encoding="utf-8") as fh:
        json.dump(info, fh, ensure_ascii=False, indent=1)
    return info


# ---------------------------------------------------------------- запуск


def alert_jobs():
    jobs = []
    for nm in BIG:
        jobs.append((nm, "big"))
    for nm in COMPACT:
        jobs.append((nm + "_compact", "compact"))
    return jobs


def make_draw(job, pal, sample_name):
    name, kind = job
    if kind == "big":
        tex = Textures(W, H, pal, seed=3, variants=3)
        return lambda d: draw_big(name, tex, d, sample_name)
    tex = Textures(CW, CH, pal, seed=3, variants=3)
    base = name[:-len("_compact")]
    return lambda d: draw_compact(base, tex, d, sample_name)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--palette", default="cream_rose")
    ap.add_argument("--name", default="mimi_plays", help="пример имени для превью (в webm плашка пустая)")
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--alerts", action="store_true")
    ap.add_argument("--stingers", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--test", default="", help="имя:рисунок,рисунок — PNG на фоне в wip/")
    a = ap.parse_args()
    pal = PALETTES[a.palette]
    paper = tuple(int(c * 255) for c in hexc(pal.paper))
    only = [x for x in a.only.split(",") if x]
    if a.test:
        nm, ds = a.test.split(":")
        ds = [int(x) for x in ds.split(",")]
        wip = os.path.join(a.out, "wip")
        os.makedirs(wip, exist_ok=True)
        if nm in STINGERS:
            tex = Textures(SW, SH, pal, seed=5, variants=3)
            ims = [_on_bg(draw_stinger(nm, tex, f)) for f in ds]
            ims = [np.asarray(Image.fromarray(i).resize((640, 360), Image.LANCZOS)) for i in ims]
        else:
            job = (nm, "compact" if nm.endswith("_compact") else "big")
            draw = make_draw(job, pal, a.name)
            ims = [_on_bg(draw(d)[1]) for d in ds]
        cols = min(len(ims), 4)
        rows = (len(ims) + cols - 1) // cols
        h, w = ims[0].shape[:2]
        sheet = np.zeros((rows * h, cols * w, 3), np.uint8)
        for i, im in enumerate(ims):
            sheet[(i // cols) * h:(i // cols + 1) * h, (i % cols) * w:(i % cols + 1) * w] = im
        fn = os.path.join(wip, f"t_{nm}.jpg")
        Image.fromarray(sheet).save(fn, quality=90)
        print(fn)
        return
    if a.alerts:
        for job in alert_jobs():
            if only and job[0] not in only:
                continue
            render_alert(make_draw(job, pal, a.name), N, os.path.join(a.out, job[0]), paper)
            st = decode_alpha_stats(os.path.join(a.out, job[0] + ".webm"))
            print(job[0], "frames", len(st), "first_empty", st[0][1] > 0.999, "last_empty", st[-1][1] > 0.999,
                  "hold_opaque", round(st[len(st) // 2][0], 3), flush=True)
    if a.stingers:
        for nm in STINGERS:
            if only and nm not in only:
                continue
            print(render_stinger(nm, pal, a.out), flush=True)


if __name__ == "__main__":
    main()
