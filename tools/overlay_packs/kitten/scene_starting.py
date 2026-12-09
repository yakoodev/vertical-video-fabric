"""Сцена «Starting soon» 1920×1080: подоконник зимним вечером, котёнок на вязаной подушке.

Петля 10 с = 120 рисунков (12 в секунду, «на двойках»); видео 30 fps получается повтором
рисунков 3-2-3-2 (как телесин). Всё кипит: линия каждого рисунка перерисована с новым сидом.

    .venv/Scripts/python.exe tools/overlay_packs/kitten/scene_starting.py \
        --username "@username" --title "starting|soon" --note "the stream is" \
        [--palette cream_rose] [--out D:/vvf-offload/overlay_packs/kitten] [--only 0,30,60] [--encode]

Текст меняется параметрами (--title: строки через «|»), перекраска — --palette.
"""
from __future__ import annotations

import argparse
import math
import os
import shutil
import subprocess
import sys
import time

import numpy as np
from PIL import Image, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riso import (PALETTES, Canvas, Pen, Textures, affine, draw_text, ellipse_pts, raster, spline,  # noqa: E402
                  text_mask, xf_points, boil, key_seed)
from kitten import kitten  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
FONT_TITLE = os.path.join(REPO, "vendor", "fonts", "Nunito-Black.ttf")
FONT_HAND = os.path.join(REPO, "vendor", "fonts", "Caveat-Bold.ttf")

W, H = 1920, 1080
FPS_DRAW = 12
LOOP = 10.0
N_DRAW = int(LOOP * FPS_DRAW)
LW = 4.6          # единая толщина линии всей сцены, px
AMP = 1.05        # сила кипения, px

# окно
WIN = (1004, 64, 1804, 716)          # внешняя рама x0,y0,x1,y1
PANES = [(1040, 100, 1392, 384), (1416, 100, 1768, 384), (1040, 408, 1392, 690), (1416, 408, 1768, 690)]
SILL_Y = 700


def rect(x0, y0, x1, y1, jitter=0.0, seed=0):
    rng = np.random.default_rng(seed)
    j = lambda: rng.uniform(-jitter, jitter)  # noqa: E731
    return [(x0 + j(), y0 + j(), "c"), ((x0 + x1) / 2 + j(), y0 + j()), (x1 + j(), y0 + j(), "c"),
            (x1 + j(), (y0 + y1) / 2 + j()), (x1 + j(), y1 + j(), "c"), ((x0 + x1) / 2 + j(), y1 + j()),
            (x0 + j(), y1 + j(), "c"), (x0 + j(), (y0 + y1) / 2 + j())]


def ease(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def env(t, a, b, fade=0.25):
    """1 внутри [a,b] с мягкими краями — для «событий» таймлайна."""
    return ease((t - a) / fade) * (1 - ease((t - (b - fade)) / fade))


# ---------------------------------------------------------------- фон


WAINSCOT_Y = 984


def wall(pen: Pen):
    """Стена: редкие крестики «вышивки» розовой краской (полудроп), внизу — панель с поручнем."""
    cv = pen.cv
    strokes = []
    rng = np.random.default_rng(9)
    for row, y in enumerate(range(40, WAINSCOT_Y - 30, 92)):
        for col, x in enumerate(range(40 + (48 if row % 2 else 0), W, 96)):
            # возле текста крестиков нет — у надписи свой воздух
            if 90 < x < 900 and 170 < y < 900:
                continue
            s = 7 + rng.uniform(-1, 1.5)
            a = rng.uniform(-12, 12)
            for k, ang in enumerate((45 + a, -45 + a)):
                dx, dy = s * math.cos(math.radians(ang)), s * math.sin(math.radians(ang))
                p = boil(spline([(x - dx, y - dy), (x + dx, y + dy)], False), False, f"x{row}/{col}/{k}",
                         pen.drawing, AMP * 0.6)
                strokes.append((p, False))
    cv.ink(raster(W, H, strokes=strokes, lw=LW * 0.8), "rose")
    panel = [(-10, WAINSCOT_Y, "c"), (W + 10, WAINSCOT_Y, "c"), (W + 10, H + 10, "c"), (-10, H + 10, "c")]
    pen.part("wainscot", outline=panel, fill_ink="rose", fill_tint=0.30, knock=False,
             lines=[([(-10, WAINSCOT_Y + 14), (W / 2, WAINSCOT_Y + 16), (W + 10, WAINSCOT_Y + 13)], False)])


def window(pen: Pen, t: float):
    cv = pen.cv
    x0, y0, x1, y1 = WIN
    pen.part("win/frame", outline=rect(x0, y0, x1, y1, 3, 1))
    clip = np.zeros((H, W), np.float32)
    for i, p in enumerate(PANES):
        m = raster(W, H, fills=[spline(rect(*p), True)])
        clip[m.y0:m.y0 + m.arr.shape[0], m.x0:m.x0 + m.arr.shape[1]] = np.maximum(
            clip[m.y0:m.y0 + m.arr.shape[0], m.x0:m.x0 + m.arr.shape[1]], m.arr)
    cv.clip = clip
    cv.paper(raster(W, H, fills=[spline(rect(x0 + 20, y0 + 20, x1 - 20, y1 - 20), True)]))
    # небо: две ступени растра, без градиентов
    cv.ink(raster(W, H, fills=[spline(rect(x0, y0, x1, y1), True)]), "rose", tint=0.52)
    band = [(x0, 300), (1200, 290), (1420, 312), (1640, 296), (x1, 306), (x1, y1), (x0, y1)]
    cv.ink(raster(W, H, fills=[boil(spline(band, True, 4), True, "sky2", pen.drawing, AMP)]), "rose", tint=0.30)
    # месяц
    moon = [(1660, 150), (1700, 172), (1716, 214), (1700, 258), (1664, 278), (1690, 244), (1694, 212), (1684, 178)]
    pen.part("moon", outline=moon)
    # крыши за окном
    roofs = [(x0, 560), (1080, 560, "c"), (1130, 500, "c"), (1190, 560, "c"), (1230, 560, "c"), (1230, 520, "c"),
             (1330, 520, "c"), (1330, 470, "c"), (1352, 470, "c"), (1352, 520, "c"), (1380, 520, "c"),
             (1470, 450, "c"), (1560, 520, "c"), (1600, 520, "c"), (1600, 540, "c"), (1700, 540, "c"),
             (1750, 492, "c"), (x1, 530, "c"), (x1, y1, "c"), (x0, y1, "c")]
    pen.part("roofs", outline=roofs, fill_ink="rose")
    # окошки в домах — тёплые (бумага)
    for i, (wx, wy) in enumerate(((1112, 590), (1150, 590), (1270, 560), (1446, 520), (1494, 520), (1650, 580))):
        wnd = rect(wx, wy, wx + 20, wy + 26)
        cv.paper(raster(W, H, fills=[boil(spline(wnd, True), True, f"wnd{i}", pen.drawing, AMP * 0.5)]))
    # дым из трубы — бумажные клубы, поднимаются (петля 10 с)
    for i in range(4):
        ph = (t / LOOP * 2 + i / 4.0) % 1.0
        cx = 1341 + 26 * ph + 8 * math.sin(ph * 6 + i)
        cy = 450 - 150 * ph
        r = 10 + 16 * ph
        if ph < 0.9:
            pen.part(f"smoke{i}", outline=ellipse_pts(cx, cy, r * 1.15, r, 10 * i, 9), knock=True)
    # снег: петля — каждая снежинка за 10 с проходит ровно k высот
    rng = np.random.default_rng(42)
    span = (y1 - y0) + 40
    flakes = []
    for i in range(78):
        k = 1 if i % 3 else 2
        fx = rng.uniform(x0, x1)
        fy0 = rng.uniform(0, span)
        r = rng.uniform(2.6, 4.2) * (1.35 if k == 2 else 1.0)
        y = y0 - 20 + (fy0 + span * k * t / LOOP) % span
        x = fx + 14 * math.sin(2 * math.pi * (t / LOOP * (1 + i % 2)) + i)
        flakes.append(spline(ellipse_pts(x, y, r * 1.1, r, i * 30, 6), True, 1.0))
    cv.paper(raster(W, H, fills=flakes))
    cv.clip = None
    # стекло: контуры створок
    for i, p in enumerate(PANES):
        pen.part(f"pane{i}", outline=rect(*p, jitter=2, seed=i + 5), knock=False)


def sill_and_blanket(pen: Pen, t: float):
    cv = pen.cv
    # подоконник: верх и торец
    top = [(968, SILL_Y - 14, "c"), (1840, SILL_Y - 14, "c"), (1868, SILL_Y + 14, "c"), (940, SILL_Y + 14, "c")]
    pen.part("sill/top", outline=top, fill_ink="rose", fill_tint=0.30)
    face = [(940, SILL_Y + 14, "c"), (1868, SILL_Y + 14, "c"), (1868, SILL_Y + 50, "c"), (940, SILL_Y + 50, "c")]
    pen.part("sill/face", outline=face, fill_ink="rose", fill_tint=0.62)
    # вязаный плед свисает с подоконника под подушкой: волнистый низ, складки, кисточки
    bx0, bx1 = 1150, 1700
    hem = []
    n = 6
    for i in range(n + 1):
        x = bx1 + 16 - i * (bx1 - bx0 + 32) / n
        hem.append((x, 920 + (12 if i % 2 else -4)))
    blanket = [(bx0 + 14, SILL_Y + 6, "c"), (1420, SILL_Y + 2), (bx1 - 14, SILL_Y + 6, "c")] + hem
    pen.part("blanket", outline=blanket, fill_ink="rose",
             lines=[([(1300, SILL_Y + 60), (1294, 820), (1302, 900)], False),
                    ([(1548, SILL_Y + 70), (1556, 830), (1548, 904)], False)])
    # петли вязки — бумажные «V» столбиками, только внутри пледа
    m = raster(W, H, fills=[spline(blanket, True)])
    clip = np.zeros((H, W), np.float32)
    clip[m.y0:m.y0 + m.arr.shape[0], m.x0:m.x0 + m.arr.shape[1]] = m.arr
    cv.clip = clip
    strokes = []
    for col, x in enumerate(range(bx0 + 10, bx1, 46)):
        for row, y in enumerate(range(SILL_Y + 46, 940, 38)):
            yy = y + (8 if col % 2 else 0)
            p = boil(spline([(x - 14, yy - 10), (x, yy + 7, "c"), (x + 14, yy - 10)], False), False,
                     f"knit{col}/{row}", pen.drawing, AMP * 0.8)
            strokes.append((p, False))
    cv.paper(raster(W, H, strokes=strokes, lw=LW * 0.95))
    cv.clip = None
    # помпоны по низу на коротких нитках
    for i, (hx, hy) in enumerate(hem[1:-1]):
        sw = 3.0 * math.sin(2 * math.pi * t / 5 + i * 0.9)
        pen.stroke(f"pomstr{i}", [(hx, hy + 2), (hx + sw * 0.5, hy + 18)])
        pen.part(f"pom{i}", outline=ellipse_pts(hx + sw, hy + 30, 12, 11, i * 20, 9), fill_ink="rose")


def mug(pen: Pen, t: float, x=1050, y=SILL_Y - 8):
    body = [(x - 52, y - 112, "c"), (x + 52, y - 112, "c"), (x + 48, y - 10), (x + 30, y, "c"), (x - 30, y, "c"),
            (x - 48, y - 10)]
    handle = [(x + 46, y - 92), (x + 86, y - 88), (x + 92, y - 56), (x + 72, y - 30), (x + 44, y - 32),
              (x + 46, y - 46), (x + 70, y - 50), (x + 74, y - 72), (x + 48, y - 76)]
    pen.part("mug/h", outline=handle)
    stripes = [[(x - 51, y - 84), (x + 51, y - 84), (x + 50, y - 70), (x - 50, y - 70)],
               [(x - 49, y - 52), (x + 49, y - 52), (x + 48, y - 40), (x - 48, y - 40)]]
    pen.part("mug", outline=body, extra_fills=[(s, "rose", None) for s in stripes],
             lines=[([(x - 50, y - 112), (x, y - 102), (x + 50, y - 112)], False)])
    # пар: три волнистые нити розовой краски, бегут вверх (петля 2.5 с)
    for i in range(2):
        pts = []
        for k in range(6):
            yy = y - 126 - i * 14 - k * 24
            ph = 2 * math.pi * (k * 24 / 110.0 - t / 2.5) + i * 2.4
            pts.append((x - 14 + i * 26 + 13 * math.sin(ph) * (0.4 + k / 6), yy))
        p = boil(spline(pts, False), False, f"steam{i}", pen.drawing, AMP)
        pen.cv.paper(raster(W, H, strokes=[(p, False)], lw=LW * 1.7))


def yarn(pen: Pen, t: float, hit: float):
    """Клубок (акцент) и нитка, свисающая с подоконника; hit — сила удара лапкой (затухающее качание)."""
    bx, by, r = 1712, SILL_Y - 50, 50
    wob = 0.0
    ball = ellipse_pts(bx + wob, by, r, r * 0.96, 0, 12)
    wraps = []
    # намотка: дуги одного направления + две поперёк
    for i, off in enumerate((-30, -10, 10, 30)):
        wraps.append(([(bx + wob + off + 8 * math.cos(math.radians(a)) - 0.5 * off * (1 - abs(math.sin(math.radians(a)))),
                        by + math.sqrt(max(0, r * r - off * off)) * 0.92 * math.sin(math.radians(a)))
                       for a in np.linspace(-70, 70, 6)], False))
    for i, off in enumerate((-16, 14)):
        wraps.append(([(bx + wob + math.sqrt(max(0, r * r - off * off)) * 0.9 * math.cos(math.radians(a)),
                        by + off + 6 * math.sin(math.radians(a * 2)))
                       for a in np.linspace(120, 230, 5)], False))
    # нитка: от клубка по подоконнику к краю и вниз, качается
    swing = 8 * math.sin(2 * math.pi * t / 5)
    thread = [(bx - r * 0.8 + wob, by + 30), (1630, SILL_Y - 6), (1590, SILL_Y - 2), (1584, SILL_Y + 12),
              (1586 + swing * 0.4, SILL_Y + 70), (1580 + swing, SILL_Y + 130), (1584 + swing * 1.3, SILL_Y + 176)]
    pen.stroke("thread", thread, ink="accent", lw=LW * 0.9)
    pen.part("yarn", outline=ball, fill_ink="accent", lines=wraps)


POM_ANCHOR = (1606, 86)
POM_LEN = 352


def pompom_angle(t: float):
    """Маятник игрушки: тихое качание + удар лапкой в 7.65 с, к концу петли гаснет в ноль."""
    a = 3.0 * math.sin(2 * math.pi * t / 5)
    if t >= 7.65:
        dt = t - 7.65
        a += 24 * math.exp(-dt * 1.5) * math.sin(dt * 6.2) * (1 - ease((t - 9.0) / 1.0))
    return a


def pompom_pos(t: float):
    a = math.radians(pompom_angle(t))
    return POM_ANCHOR[0] + POM_LEN * math.sin(a), POM_ANCHOR[1] + POM_LEN * math.cos(a)


def pompom(pen: Pen, t: float):
    """Игрушка на нитке с ручки окна: бирюзовая нить (та же пряжа), розовый помпон."""
    px, py = pompom_pos(t)
    ax, ay = POM_ANCHOR
    mid = ((ax + px) / 2 + (px - ax) * 0.08, (ay + py) / 2)
    pen.stroke("pom/str", [(ax, ay), mid, (px, py - 18)], ink="accent", lw=LW * 0.9)
    pen.part("pom/knot", outline=ellipse_pts(ax, ay, 9, 7, 0, 8), fill_ink="accent")
    # рыбка из фетра: тело, хвост, глаз, шов
    ang = pompom_angle(t) * 0.6
    Mf = affine(tx=px, ty=py + 24, rot=90 - ang)
    body = [(-40, 0), (-20, -20), (14, -22), (40, -6, "c"), (40, 6, "c"), (14, 22), (-20, 20)]
    tail = [(36, 0, "c"), (62, -22, "c"), (58, 0), (62, 22, "c")]
    pen.part("fish/tail", outline=tail, m=Mf, fill_ink="rose")
    stitches = [([(-6 + 9 * k, -10), (-2 + 9 * k, -10)], False) for k in range(3)]
    pen.part("fish", outline=body, m=Mf, fill_ink="rose", lines=stitches)
    eye = ellipse_pts(-22, -4, 5, 5, 0, 6)
    pen.blot("fish/eye", eye, "line", m=Mf, solid_line=True)


def cushion(pen: Pen):
    c = [(1216, SILL_Y - 6, "c"), (1222, SILL_Y - 40), (1300, SILL_Y - 52), (1480, SILL_Y - 52), (1562, SILL_Y - 40),
         (1570, SILL_Y - 6, "c"), (1480, SILL_Y + 4), (1300, SILL_Y + 4)]
    lines = []
    for i, x in enumerate(range(1244, 1550, 34)):
        lines.append(([(x - 10, SILL_Y - 34), (x, SILL_Y - 22, "c"), (x + 10, SILL_Y - 34)], False))
    pen.part("cushion", outline=c, fill_ink="rose", fill_tint=0.7)


# ---------------------------------------------------------------- котёнок: таймлайн 10 с


def kitten_params(t: float):
    P = dict(eyes="open", mouth="w")
    P["tail"] = 9 * math.sin(2 * math.pi * t / 5)
    P["tail_curl"] = 6 * math.sin(2 * math.pi * t / 2.5 + 1)
    P["breath"] = math.sin(2 * math.pi * t / 2.5)
    P["head_rot"] = -3 + 2.5 * math.sin(2 * math.pi * t / 10)
    P["scarf_swing"] = 3 * math.sin(2 * math.pi * t / 5 + 0.6)
    look = env(t, 2.2, 4.0, 0.3)
    P["look"] = (7 * look, -9 * look)
    P["head_rot"] += 7 * look
    # ухо дёрнулось (снежинка «звякнула»)
    if 3.17 <= t < 3.5:
        P["ear_r"] = 16 if t < 3.34 else 7
    # зевок
    yawn = env(t, 4.4, 5.8, 0.35)
    if yawn > 0.15:
        P["eyes"] = "squeeze" if yawn > 0.6 else "half"
        P["mouth"] = "yawn" if yawn > 0.6 else "open"
        P["head_rot"] -= 8 * yawn
        P["head_dy"] = -10 * yawn
        P["ear_l"] = 8 * yawn
        P["ear_r"] = 8 * yawn
    # котёнок следит за помпоном и бьёт его лапкой: замах → удар → дотянулся → убрал
    follow = env(t, 6.1, 9.4, 0.4)
    if follow > 0:
        P["look"] = (10 * follow, -4 * follow)
        P["head_rot"] += 5 * follow
    if 7.2 <= t < 8.7:
        k = (t - 7.2) / 1.5
        if k < 0.3:
            P["arm"] = dict(angle=14, reach=150, bend=-18)
            P["head_rot"] -= 3
            P["ear_l"] = P["ear_r"] = -8
        elif k < 0.48:
            P["arm"] = dict(angle=-26, reach=282, bend=-14)
            P["head_rot"] += 4
            P["mouth"] = "open"
        elif k < 0.72:
            P["arm"] = dict(angle=-42, reach=246, bend=-10)
            P["mouth"] = "smile"
        else:
            P["arm"] = dict(angle=18, reach=160, bend=-16)
            P["mouth"] = "smile"
    # моргания
    for b in (1.5, 6.6, 6.95, 9.3):
        if b <= t < b + 0.09:
            P["eyes"] = "half"
        elif b + 0.09 <= t < b + 0.25:
            P["eyes"] = "closed"
        elif b + 0.25 <= t < b + 0.34:
            P["eyes"] = "half"
    return P


def bat_hit(t: float):
    """Затухающее качание нитки после удара в 7.75 с; к концу петли — ноль."""
    if t < 7.65:
        return 0.0
    return math.exp(-(t - 7.65) * 1.4)


# ---------------------------------------------------------------- текст и плашка


def text_block(pen: Pen, cfg, t: float):
    cv = pen.cv
    lines = cfg.title.split("|")
    x = 120
    y = 214
    # рукописная подводка
    draw_text(cv, cfg.note, FONT_HAND, 66, x + 6, y, pen.drawing, LW, "note", mode="solid", line_ink="line", amp=0.9)
    y += 86
    size = 200
    # подобрать кегль, чтобы строка влезла в 800 px
    for ln in lines:
        m, pad = text_mask(ln, FONT_TITLE, size)
        wpx = (m.shape[1] - 2 * pad) / 2
        if wpx > 800:
            size = int(size * 800 / wpx)
    font = ImageFont.truetype(FONT_TITLE, size)
    n = 0
    for i, ln in enumerate(lines):
        cx = x + i * 70
        for j, ch in enumerate(ln):
            adv = font.getlength(ch) - 2
            if ch.strip():
                # буквы от руки: свой наклон и посадка у каждой + волна «на двойках» бежит по слову
                rng = np.random.default_rng(key_seed("ch", i, j))
                rot = rng.uniform(-4, 4)
                dy = rng.uniform(-6, 6) + 7 * math.sin(2 * math.pi * (t / 2.5) - n * 0.55)
                draw_text(cv, ch, FONT_TITLE, size, cx, y + i * size * 0.86 + dy, pen.drawing, LW, f"title{i}/{j}",
                          mode="outline", fill_ink="rose", amp=1.3, rot=rot)
            cx += adv
            n += 1
    y += size * 0.86 * (len(lines) - 1) + size * 1.12 + 40
    # «загрузка» — лапки ступают по одной (петля)
    for i in range(6):
        appear = 0.9 + i * 1.05
        if appear <= t < 8.9:
            px = x + 30 + i * 74
            py = y + (16 if i % 2 else 0)
            pop = 1.25 if t - appear < 0.17 else 1.0
            paw_print(pen, f"print{i}", px, py, pop)
    y += 92
    plate(pen, cfg, x + 10, y)


def paw_print(pen, key, x, y, s=1.0):
    pad = [(x - 17 * s, y + 4 * s), (x, y - 6 * s), (x + 17 * s, y + 4 * s), (x + 13 * s, y + 20 * s), (x, y + 24 * s),
           (x - 13 * s, y + 20 * s)]
    pen.blot(key, pad, "rose")
    for j, (dx, dy) in enumerate(((-21, -14), (-7, -25), (8, -25), (22, -14))):
        pen.blot(f"{key}/t{j}", ellipse_pts(x + dx * s, y + dy * s, 6.5 * s, 8 * s, dx, 7), "rose")


def plate(pen: Pen, cfg, x, y):
    """Плашка-билетик с ником: бумага, контур, бирюзовый кусочек скотча."""
    cv = pen.cv
    m, pad = text_mask(cfg.username, FONT_TITLE, 58)
    tw = (m.shape[1] - 2 * pad) / 2
    w = max(300, tw + 84)
    h = 92
    tick = [(x, y, "c"), (x + w, y + 4, "c"), (x + w - 2, y + h * 0.35), (x + w - 14, y + h * 0.5, "c"),
            (x + w - 1, y + h * 0.65), (x + w + 2, y + h, "c"), (x + 2, y + h - 2, "c"), (x + 1, y + h * 0.65),
            (x + 13, y + h * 0.5, "c"), (x - 1, y + h * 0.35)]
    pen.part("plate", outline=tick, fill_ink="rose", fill_tint=0.22)
    tape = [(x - 26, y - 12, "c"), (x + 50, y - 26, "c"), (x + 60, y + 14, "c"), (x - 16, y + 28, "c")]
    cv.ink(raster(W, H, fills=[boil(spline(tape, True), True, "tape", pen.drawing, AMP * 0.6)]), "accent", tint=0.8)
    draw_text(cv, cfg.username, FONT_TITLE, 58, x + 42, y + 8, pen.drawing, LW, "uname", mode="solid",
              line_ink="line", amp=0.8)


# ---------------------------------------------------------------- рисунок


def draw(d: int, cfg, tex: Textures):
    t = d / FPS_DRAW
    tex.use(d % 3)
    cv = Canvas(tex, opaque=True)
    pen = Pen(cv, d, LW, amp=AMP)
    wall(pen)
    window(pen, t)
    mug(pen, t)
    sill_and_blanket(pen, t)
    cushion(pen)
    yarn(pen, t, 0.0)
    pompom(pen, t)
    KS = 0.62
    M = affine(sx=KS, tx=1392 - 512 * KS, ty=SILL_Y - 18 - 946 * KS)
    kitten(pen, M, "sit", kitten_params(t))
    text_block(pen, cfg, t)
    return cv.rgb8()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--username", default="@username")
    ap.add_argument("--title", default="starting|soon")
    ap.add_argument("--note", default="the stream is")
    ap.add_argument("--palette", default="cream_rose")
    ap.add_argument("--out", default="D:/vvf-offload/overlay_packs/kitten")
    ap.add_argument("--only", default="", help="номера рисунков через запятую — для проверки")
    ap.add_argument("--encode", action="store_true")
    ap.add_argument("--keep-frames", action="store_true")
    cfg = ap.parse_args()
    pal = PALETTES[cfg.palette]
    sfx = "" if cfg.palette == "cream_rose" else "_" + cfg.palette
    frames_dir = os.path.join(cfg.out, "frames" + sfx)
    os.makedirs(frames_dir, exist_ok=True)
    tex = Textures(W, H, pal, seed=3, variants=3)
    todo = [int(x) for x in cfg.only.split(",")] if cfg.only else list(range(N_DRAW))
    t0 = time.time()
    for d in todo:
        img = draw(d, cfg, tex)
        Image.fromarray(img, "RGB").save(os.path.join(frames_dir, f"d{d:04d}.png"), compress_level=1)
        if d % 10 == 0:
            print(f"drawing {d} ({time.time() - t0:.0f}s)", flush=True)
    if cfg.encode:
        encode(cfg.out, frames_dir, sfx)
        if not cfg.keep_frames:
            shutil.rmtree(frames_dir, ignore_errors=True)


def encode(out, frames_dir, sfx):
    src = ["-framerate", str(FPS_DRAW), "-i", os.path.join(frames_dir, "d%04d.png")]
    webm = os.path.join(out, f"starting_soon{sfx}.webm")
    mp4 = os.path.join(out, f"starting_soon{sfx}_tg.mp4")
    sheet = os.path.join(out, f"starting_soon{sfx}_sheet.jpg")
    vf = "fps=30"
    run(["ffmpeg", "-v", "error", "-y", *src, "-vf", vf, "-t", str(LOOP), "-c:v", "libvpx-vp9", "-b:v", "0",
         "-crf", "30", "-row-mt", "1", "-pix_fmt", "yuv420p", "-deadline", "good", "-cpu-used", "2", webm])
    run(["ffmpeg", "-v", "error", "-y", *src, "-vf", vf, "-t", str(LOOP), "-c:v", "libx264", "-crf", "20",
         "-preset", "slow", "-tune", "animation", "-pix_fmt", "yuv420p", "-movflags", "+faststart", mp4])
    if os.path.getsize(mp4) > 15 * 1024 * 1024:
        run(["ffmpeg", "-v", "error", "-y", *src, "-vf", vf, "-t", str(LOOP), "-c:v", "libx264", "-b:v", "10M",
             "-maxrate", "11M", "-bufsize", "20M", "-preset", "slow", "-tune", "animation", "-pix_fmt", "yuv420p",
             "-movflags", "+faststart", mp4])
    # лист кадров: каждую секунду, 5×2
    run(["ffmpeg", "-v", "error", "-y", "-i", mp4, "-vf",
         "select='not(mod(n\\,30))',scale=640:-2,tile=5x2:padding=6:color=0x3a2a22", "-frames:v", "1",
         "-fps_mode", "passthrough", "-q:v", "2", sheet])
    for f in (webm, mp4, sheet):
        print(f, os.path.getsize(f) // 1024, "KB")


def run(cmd):
    subprocess.run(cmd, check=True)


if __name__ == "__main__":
    main()
