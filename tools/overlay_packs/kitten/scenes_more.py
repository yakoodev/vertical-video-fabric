"""Экраны и фоны набора «котёнок Плюшка» (шаг 2, группа «экраны и фоны»). 1920×1080, петля 10 с = 120 рисунков.

Экраны с сюжетом:
    be_right_back   — Плюшка утащила нитку в корзину: нитка дёргается, клубок крутится, она выглядывает и прячется
    stream_ending   — машет на прощание и дёргает шнурок лампы: свет гаснет (и зажигается к началу петли)
    offline         — ночь, тёмная комната, спит на мониторе, лунный свет на стене, густой снег
Пустые фоны (без текста и персонажа):
    bg_windowsill   — широкое окно и подоконник, снег, дым, пар
    bg_knit         — вязаный жаккард: полосы узора едут по петле
    bg_night_window — ночное окно во весь кадр, луна, крыши, снег в два слоя, гирлянда
    bg_embroidery   — обои-вышивка: мелкие мотивы оживают волной, бежит акцентный стежок
Таймеры «starting in» (плашка под цифры пустая, цифры ставит OBS; в превью — пример «05:00»):
    timer_perch     — Плюшка сидит на плашке, болтает лапками, следит за рыбкой на нитке
    timer_clock     — Плюшка под лампой рядом с будильником, стрелка шагает, она трогает его лапкой
    timer_sleepy    — Плюшка спит на подоконнике, табличка висит на окне, приоткрывает глаз

    .venv/Scripts/python.exe tools/overlay_packs/kitten/scenes_more.py --scene all --encode
        [--only 0,40,80] [--username "@username"] [--palette cream_rose] [--digits 05:00]
        [--out D:/vvf-offload/overlay_packs/kitten/pack/screens]

Тексты — параметры (--brb-title, --end-title, ... строки через «|»), перекраска — --palette.
Общие модули не менялись; всё своё — здесь.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riso import PALETTES, Canvas, Pen, Textures, affine, compose, ellipse_pts, raster, spline, boil  # noqa: E402
import kitten as K  # noqa: E402
from kitten import kitten  # noqa: E402
import kit  # noqa: E402
from kit import fish, frame_rect, hand_rect, label, mug, paw_print, snowflake, stitched_heart, stitches, tape, yarn_ball  # noqa: E402
from lettering import fit_size, letter  # noqa: E402
from scene_starting import ease, env, rect  # noqa: E402
import export  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
FONT_HAND = os.path.join(REPO, "vendor", "fonts", "Caveat-Bold.ttf")

W, H = 1920, 1080
FPS_DRAW = 12
LOOP = 10.0
N_DRAW = 120
LW = 4.6
AMP = 1.05
TAU = 2 * math.pi


# ================================================================ общие приёмы


def KM(cx, floor, s):
    """Матрица листа позы: центр по x и пол (y=946 листа) в кадре."""
    return affine(sx=s, tx=cx - 512 * s, ty=floor - 946 * s)


def clip_of(polys):
    clip = np.zeros((H, W), np.float32)
    for p in polys:
        m = raster(W, H, fills=[p])
        if m is None:
            continue
        sl = (slice(m.y0, m.y0 + m.arr.shape[0]), slice(m.x0, m.x0 + m.arr.shape[1]))
        clip[sl] = np.maximum(clip[sl], m.arr)
    return clip


def quad(x0, y0, x1, y1):
    return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], np.float32)


def blink(P, t, times):
    for b in times:
        if b <= t < b + 0.09:
            P["eyes"] = "half"
        elif b + 0.09 <= t < b + 0.25:
            P["eyes"] = "closed"
        elif b + 0.25 <= t < b + 0.34:
            P["eyes"] = "half"


def wall_crosses(pen, skip=None, y_max=954, paper=False, seed=9):
    """Крестики «вышивки» на стене. paper=True — выбраны бумагой (на тонированной стене)."""
    strokes = []
    rng = np.random.default_rng(seed)
    for row, y in enumerate(range(40, y_max, 92)):
        for col, x in enumerate(range(40 + (48 if row % 2 else 0), W, 96)):
            s = 7 + rng.uniform(-1, 1.5)
            a = rng.uniform(-12, 12)
            if skip and skip(x, y):
                continue
            for k, ang in enumerate((45 + a, -45 + a)):
                dx, dy = s * math.cos(math.radians(ang)), s * math.sin(math.radians(ang))
                p = boil(spline([(x - dx, y - dy), (x + dx, y + dy)], False), False, f"x{row}/{col}/{k}",
                         pen.drawing, AMP * 0.6)
                strokes.append((p, False))
    m = raster(W, H, strokes=strokes, lw=LW * 0.8)
    if paper:
        pen.cv.paper(m)
    else:
        pen.cv.ink(m, "rose")


def wainscot(pen, y=984, tint=0.30):
    panel = [(-10, y, "c"), (W + 10, y, "c"), (W + 10, H + 10, "c"), (-10, H + 10, "c")]
    pen.part("wainscot", outline=panel, fill_ink="rose", fill_tint=tint, knock=True,
             lines=[([(-10, y + 14), (W / 2, y + 16), (W + 10, y + 13)], False)])


def snow(cv, t, box, n, seed=42, rmin=2.6, rmax=4.2, speeds=(1, 1, 2), sway=14.0):
    """Снег бумагой: каждая снежинка за петлю проходит ровно k высот — шва нет."""
    x0, y0, x1, y1 = box
    rng = np.random.default_rng(seed)
    span = (y1 - y0) + 40
    flakes = []
    for i in range(n):
        k = speeds[i % len(speeds)]
        fx = rng.uniform(x0, x1)
        fy0 = rng.uniform(0, span)
        r = rng.uniform(rmin, rmax) * (1.35 if k >= 2 else 1.0)
        y = y0 - 20 + (fy0 + span * k * t / LOOP) % span
        x = fx + sway * math.sin(TAU * (t / LOOP * (1 + i % 2)) + i)
        flakes.append(spline(ellipse_pts(x, y, r * 1.1, r, i * 30, 6), True, 1.0))
    return flakes


ROOF = [(0, 0), (.095, 0), (.1575, -60), (.2325, 0), (.2825, 0), (.2825, -40), (.4075, -40), (.4075, -90), (.435, -90),
        (.435, -40), (.47, -40), (.5825, -110), (.695, -40), (.745, -40), (.745, -20), (.87, -20), (.9325, -68), (1, -30)]
HOUSE_WIN = [(.135, 30), (.1825, 30), (.3325, 0), (.5525, -40), (.6125, -40), (.8075, 20)]
MOON = [(-28, -64), (12, -42), (28, 0), (12, 44), (-24, 64), (2, 30), (6, -2), (-4, -36)]


def window(pen, t, box, cols=2, rows=2, key="win", night=False, n_snow=78, moon=None, reps=1, frame=36, gap=24,
           seed=42, base=None, lit=None, big_snow=0):
    """Окно: рама box, створки cols×rows, небо в два тона, месяц, крыши с дымом, снег. Возвращает створки."""
    cv = pen.cv
    x0, y0, x1, y1 = box
    pen.part(key + "/frame", outline=rect(x0, y0, x1, y1, 3, 1))
    ix0, iy0, ix1, iy1 = x0 + frame, y0 + frame, x1 - frame, y1 - 26
    pw = (ix1 - ix0 - gap * (cols - 1)) / cols
    ph = (iy1 - iy0 - gap * (rows - 1)) / rows
    panes = [(ix0 + c * (pw + gap), iy0 + r * (ph + gap), ix0 + c * (pw + gap) + pw, iy0 + r * (ph + gap) + ph)
             for r in range(rows) for c in range(cols)]
    cv.clip = clip_of([spline(rect(*p), True) for p in panes])
    cv.paper(raster(W, H, fills=[quad(x0, y0, x1, y1)]))
    hgt = y1 - y0
    wid = x1 - x0
    ys = y0 + hgt * 0.36
    wave = [(x0 + wid * u, ys + hgt * 0.02 * math.sin(u * 9 + 1)) for u in np.linspace(0, 1, 7)]
    top = [(x0, y0, "c")] + wave + [(x1, y0, "c")]
    bot = wave + [(x1, y1, "c"), (x0, y1, "c")]
    bt = boil(spline(wave, False, 4), False, key + "/sky", pen.drawing, AMP)
    a, b = (None, 0.80) if night else (0.52, 0.30)
    cv.ink(raster(W, H, fills=[np.vstack([[x0, y0], bt, [x1, y0]])]), "rose", tint=a)
    cv.ink(raster(W, H, fills=[np.vstack([bt, [x1, y1], [x0, y1]])]), "rose", tint=b)
    del top, bot
    if moon:
        mx, my, ms = moon
        pen.part(key + "/moon", outline=[(mx + px * ms, my + py * ms) for px, py in MOON])
    # крыши
    base = base if base is not None else y1 - 0.24 * hgt
    seg = wid / reps
    hs = seg / 800.0
    pts = []
    for r in range(reps):
        src = ROOF if r % 2 == 0 else [(1 - u, v) for u, v in reversed(ROOF)]
        for u, v in src:
            p = (x0 + seg * (r + u), base + v * hs, "c")
            if not pts or abs(pts[-1][0] - p[0]) + abs(pts[-1][1] - p[1]) > 1:
                pts.append(p)
    pts += [(x1, y1 + 20, "c"), (x0, y1 + 20, "c")]
    pen.part(key + "/roofs", outline=pts, fill_ink="rose")
    if night:
        cv.ink(raster(W, H, fills=[spline(pts, True)]), "line", tint=0.30)
    wins = []
    for r in range(reps):
        for i, (u, v) in enumerate(HOUSE_WIN):
            if lit and not lit(r * 10 + i):
                continue
            uu = u if r % 2 == 0 else 1 - u - 20 / 800.0
            wx, wy = x0 + seg * (r + uu), base + v * hs
            wins.append(boil(spline(rect(wx, wy, wx + 20 * hs, wy + 26 * hs), True), True, f"{key}/w{r}{i}",
                             pen.drawing, AMP * 0.5))
    cv.paper(raster(W, H, fills=wins))
    for r in range(reps):
        uc = .421 if r % 2 == 0 else 1 - .421
        sx, sy = x0 + seg * (r + uc), base - 90 * hs
        for i in range(4):
            ph_ = (t / LOOP * 2 + i / 4.0 + r * 0.37) % 1.0
            if ph_ < 0.9:
                cx = sx + (26 * ph_ + 8 * math.sin(ph_ * 6 + i)) * hs
                cy = sy - (20 + 150 * ph_) * hs
                rr = (10 + 16 * ph_) * hs
                pen.part(f"{key}/smoke{r}{i}", outline=ellipse_pts(cx, cy, rr * 1.15, rr, 10 * i, 9), knock=True)
    fl = snow(cv, t, box, n_snow, seed)
    if big_snow:
        fl += snow(cv, t, box, big_snow, seed + 5, rmin=6.5, rmax=9.5, speeds=(1,), sway=26)
    cv.paper(raster(W, H, fills=fl))
    cv.clip = None
    for i, p in enumerate(panes):
        pen.part(f"{key}/pane{i}", outline=rect(*p, jitter=2, seed=i + 5), knock=False)
    return panes


def sill(pen, x0, x1, y, key="sill"):
    top = [(x0 + 28, y - 14, "c"), (x1 - 28, y - 14, "c"), (x1, y + 14, "c"), (x0, y + 14, "c")]
    pen.part(key + "/top", outline=top, fill_ink="rose", fill_tint=0.30)
    face = [(x0, y + 14, "c"), (x1, y + 14, "c"), (x1, y + 50, "c"), (x0, y + 50, "c")]
    pen.part(key + "/face", outline=face, fill_ink="rose", fill_tint=0.62)


def knit_fill(pen, outline, box, key, dx=46, dy=38, ink_paper=True):
    """Петли вязки «V» внутри силуэта."""
    cv = pen.cv
    old = cv.clip
    c = clip_of([spline(outline, True)])
    cv.clip = c if old is None else c * old
    x0, y0, x1, y1 = box
    strokes = []
    for col, x in enumerate(range(int(x0), int(x1), dx)):
        for row, y in enumerate(range(int(y0), int(y1), dy)):
            yy = y + (8 if col % 2 else 0)
            p = boil(spline([(x - 14, yy - 10), (x, yy + 7, "c"), (x + 14, yy - 10)], False), False,
                     f"{key}/{col}/{row}", pen.drawing, AMP * 0.8)
            strokes.append((p, False))
    cv.paper(raster(W, H, strokes=strokes, lw=LW * 0.95))
    cv.clip = old


def blanket(pen, t, bx0, bx1, y, bottom=920, key="blanket"):
    hem = []
    n = max(3, int(round((bx1 - bx0) / 92)))
    for i in range(n + 1):
        x = bx1 + 16 - i * (bx1 - bx0 + 32) / n
        hem.append((x, bottom + (12 if i % 2 else -4)))
    mid = (bx0 + bx1) / 2
    bl = [(bx0 + 14, y + 6, "c"), (mid, y + 2), (bx1 - 14, y + 6, "c")] + hem
    w = bx1 - bx0
    pen.part(key, outline=bl, fill_ink="rose",
             lines=[([(bx0 + w * .27, y + 60), (bx0 + w * .26, bottom - 100), (bx0 + w * .275, bottom - 20)], False),
                    ([(bx0 + w * .72, y + 70), (bx0 + w * .735, bottom - 90), (bx0 + w * .72, bottom - 16)], False)])
    knit_fill(pen, bl, (bx0 + 10, y + 46, bx1, bottom + 20), key + "/k")
    for i, (hx, hy) in enumerate(hem[1:-1]):
        sw = 3.0 * math.sin(TAU * t / 5 + i * 0.9)
        pen.stroke(f"{key}/ps{i}", [(hx, hy + 2), (hx + sw * 0.5, hy + 18)])
        pen.part(f"{key}/pom{i}", outline=ellipse_pts(hx + sw, hy + 30, 12, 11, i * 20, 9), fill_ink="rose")


def cushion(pen, x0, x1, y, key="cushion", dent=False):
    mid = (x0 + x1) / 2
    if dent:
        c = [(x0, y - 6, "c"), (x0 + 6, y - 42), (x0 + 84, y - 56), (mid - 60, y - 44), (mid + 10, y - 36),
             (mid + 80, y - 44), (x1 - 84, y - 56), (x1 - 6, y - 42), (x1, y - 6, "c"), (x1 - 90, y + 4),
             (x0 + 90, y + 4)]
        lines = [([(mid - 78, y - 38), (mid - 56, y - 26), (mid - 44, y - 12)], False),
                 ([(mid + 96, y - 38), (mid + 74, y - 26), (mid + 64, y - 12)], False),
                 ([(mid - 4, y - 26), (mid + 18, y - 25)], False)]
    else:
        c = [(x0, y - 6, "c"), (x0 + 6, y - 40), (x0 + 84, y - 52), (x1 - 84, y - 52), (x1 - 6, y - 40), (x1, y - 6, "c"),
             (x1 - 90, y + 4), (x0 + 90, y + 4)]
        lines = []
    pen.part(key, outline=c, fill_ink="rose", fill_tint=0.7, lines=lines)


def garland(pen, t, x0=-30, y0=50, x1=1010, y1=92, sag=70, key="garl",
            items=((0.10, "heart"), (0.25, "fish"), (0.40, "flake"), (0.55, "heart2"), (0.70, "fish"), (0.86, "heart"))):
    n = 24

    def pt(u):
        return (x0 + (x1 - x0) * u, y0 + (y1 - y0) * u + sag * 4 * u * (1 - u) + 2.5 * math.sin(TAU * t / 5 + u * 5))

    pen.stroke(key + "/str", [pt(i / n) for i in range(n + 1)], ink="accent", lw=LW * 0.9)
    for i, (u, kind) in enumerate(items):
        ax, ay = pt(u)
        sw = 5.0 * math.sin(TAU * t / 5 + i * 1.3) + 2.0 * math.sin(TAU * t / 2.5 + i)
        drop = 24 + (i % 2) * 10
        a = math.radians(sw)
        cx, cy = ax + math.sin(a) * (drop + 34), ay + math.cos(a) * (drop + 34)
        pen.stroke(f"{key}/s{i}", [(ax, ay), (ax + math.sin(a) * drop, ay + math.cos(a) * drop)])
        if kind == "heart":
            stitched_heart(pen, cx, cy, 70, key=f"{key}/{i}", rot=-sw)
        elif kind == "heart2":
            stitched_heart(pen, cx, cy, 62, key=f"{key}/{i}", rot=-sw, tint=0.4, cross=False)
        elif kind == "fish":
            fish(pen, cx, cy + 4, 0.82, key=f"{key}/{i}", rot=90 - sw)
        else:
            pen.part(f"{key}/{i}", outline=ellipse_pts(cx, cy, 36, 35, 0, 12), fill_ink="rose", fill_tint=0.3)
            snowflake(pen, cx, cy, 44, key=f"{key}/{i}/f", rot=-sw, ink="line")


def title_block(pen, text, x, y, max_w, t, key="title", size=132.0, indent=64, fill="rose", leading=1.42, **kw):
    """Пухлый заголовок в несколько строк; возвращает (size, y последней базовой линии)."""
    lines = text.split("|")
    for ln in lines:
        size = min(size, fit_size(ln, max_w, size, "fat", 0.30))
    n0 = 0
    for i, ln in enumerate(lines):
        def bounce(j, n0=n0):
            return 6 * math.sin(TAU * t / 2.5 - (n0 + j) * 0.55)
        letter(pen, ln, x + i * indent, y + i * size * leading, size, key=f"{key}{i}", fill=fill, bounce=bounce,
               shadow=("line", 0.28), **kw)
        n0 += len(ln)
    return size, y + (len(lines) - 1) * size * leading


def basket_back(pen, cx, rim_y, hw, key="bsk"):
    pen.part(key + "/in", outline=ellipse_pts(cx, rim_y, hw, 27, 0, 14), fill_ink="rose", fill_tint=0.62)


def basket_front(pen, cx, rim_y, hw, bottom, key="bsk", m=None):
    b = bottom
    body = [(cx - hw, rim_y, "c"), (cx - hw * .7, rim_y + 20), (cx, rim_y + 27), (cx + hw * .7, rim_y + 20),
            (cx + hw, rim_y, "c"), (cx + hw * .9, b - 60), (cx + hw * .76, b - 8), (cx, b), (cx - hw * .76, b - 8),
            (cx - hw * .9, b - 60)]
    pen.part(key + "/body", outline=body, m=m, fill_ink="rose", fill_tint=0.34, draw_outline=False)
    if m is None:
        knit_fill(pen, body, (cx - hw + 20, rim_y + 96, cx + hw, b + 10), key + "/k", dx=44, dy=36)
    band = [(cx - hw, rim_y, "c"), (cx - hw * .7, rim_y + 20), (cx, rim_y + 27), (cx + hw * .7, rim_y + 20),
            (cx + hw, rim_y, "c"), (cx + hw * .975, rim_y + 44, "c"), (cx + hw * .68, rim_y + 66), (cx, rim_y + 74),
            (cx - hw * .68, rim_y + 66), (cx - hw * .975, rim_y + 44, "c")]
    pen.part(key + "/band", outline=band, m=m, fill_ink="rose")
    stitches(pen, key + "/st", [(cx - hw * .93, rim_y + 26), (cx - hw * .68, rim_y + 44), (cx, rim_y + 52),
                                (cx + hw * .68, rim_y + 44), (cx + hw * .93, rim_y + 26)], False, m=m, ink="paper")
    pen.part(key + "/ol", outline=body, m=m, knock=False)


def head_behind(pen, cx, cy, s, P, edge_y, key="pk"):
    """Голова Плюшки, видимая только выше линии edge_y (выглядывает из-за края)."""
    cv = pen.cv
    old = cv.clip
    c = np.zeros((H, W), np.float32)
    c[:max(0, int(edge_y))] = 1.0
    cv.clip = c if old is None else c * old
    Q = dict(K.DEFAULT)
    Q.update(P)
    Mh = compose(affine(sx=s, tx=cx, ty=cy), affine(rot=Q["head_rot"], pivot=(0, 150)))
    K.head(pen, Mh, Q, key + "/head")
    cv.clip = old


def pouf(pen, cx, top, rx=250, key="pouf"):
    o = [(cx - rx, top + 34), (cx - rx * .8, top + 4), (cx, top - 6), (cx + rx * .8, top + 4), (cx + rx, top + 34),
         (cx + rx * 1.02, top + 84), (cx + rx * .8, top + 114), (cx, top + 122), (cx - rx * .8, top + 114),
         (cx - rx * 1.02, top + 84)]
    pen.part(key, outline=o, fill_ink="rose")
    knit_fill(pen, o, (cx - rx + 14, top + 24, cx + rx + 10, top + 130), key + "/k", dx=44, dy=34)
    pen.part(key + "/ol", outline=o, knock=False)


def lamp(pen, x, on, key="lamp", cone=None):
    """Подвесная лампа: провод, фетровый абажур со стежком, лампочка. cone — (y_низ, полуширина) пятна света."""
    if on and cone:
        yb, hw = cone
        pen.cv.paper(raster(W, H, fills=[boil(spline([(x - 82, 200, "c"), (x + 82, 200, "c"), (x + hw, yb, "c"),
                                                      (x - hw, yb, "c")], True), True, key + "/cone", pen.drawing,
                                              AMP * 0.6)]))
        pen.cv.paper(raster(W, H, fills=[boil(spline(ellipse_pts(x, yb + 4, hw + 24, 46, 0, 14), True), True,
                                              key + "/pool", pen.drawing, AMP * 0.6)]))
    pen.stroke(key + "/wire", [(x, -10), (x + 1, 50), (x, 100)])
    pen.part(key + "/bulb", outline=ellipse_pts(x, 214, 23, 22, 0, 9), fill_ink=None if on else "rose",
             fill_tint=None if on else 0.62)
    shade = [(x - 36, 98, "c"), (x + 36, 98, "c"), (x + 62, 150), (x + 86, 204, "c"), (x, 210), (x - 86, 204, "c"),
             (x - 62, 150)]
    pen.part(key + "/shade", outline=shade, fill_ink="rose")
    stitches(pen, key + "/st", [(x - 72, 190), (x, 196), (x + 72, 190)], False, ink="paper")
    if on:
        for i, a in enumerate((118, 90, 62)):
            ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
            pen.stroke(f"{key}/ray{i}", [(x + ca * 44, 214 + sa * 44), (x + ca * 66, 214 + sa * 66)])


def alarm_clock(pen, cx, cy, r, t, key="clk", shake=0.0, ring=False):
    m = affine(rot=shake, pivot=(cx, cy + r))
    for s in (-1, 1):
        pen.part(f"{key}/foot{s}", outline=[(cx + s * r * .42, cy + r * .78), (cx + s * r * .74, cy + r * 1.14, "c"),
                                           (cx + s * r * .94, cy + r * 1.1, "c"), (cx + s * r * .72, cy + r * .58)],
                 m=m, fill_ink="rose")
    pen.stroke(key + "/ham", [(cx, cy - r * .96), (cx, cy - r * 1.3)], m=m)
    pen.part(key + "/hamk", outline=ellipse_pts(cx, cy - r * 1.34, r * .09, r * .08, 0, 7), m=m, fill_ink="rose")
    for s in (-1, 1):
        bell = [(cx + s * r * .30, cy - r * .88), (cx + s * r * .44, cy - r * 1.20), (cx + s * r * .78, cy - r * 1.14),
                (cx + s * r * .96, cy - r * .74), (cx + s * r * .62, cy - r * .66)]
        pen.part(f"{key}/bell{s}", outline=bell, m=m, fill_ink="rose")
    pen.part(key + "/rim", outline=ellipse_pts(cx, cy, r, r * .98, 0, 16), m=m, fill_ink="rose")
    ticks = []
    for i in range(12):
        a = TAU * i / 12
        r0 = r * (0.60 if i % 3 == 0 else 0.67)
        ticks.append(([(cx + math.sin(a) * r0, cy - math.cos(a) * r0), (cx + math.sin(a) * r * .73, cy - math.cos(a) * r * .73)],
                      False))
    pen.part(key + "/face", outline=ellipse_pts(cx, cy, r * .82, r * .80, 0, 16), m=m, lines=ticks)
    # минутная стрелка шагает раз в секунду (10 шагов = круг), с маленьким перелётом на первом рисунке шага
    step = int(t) % 10
    over = 5.0 if (t - int(t)) < 0.09 else 0.0
    am = math.radians(36 * step + over)
    ah = math.radians(-58)
    pen.stroke(key + "/hh", [(cx, cy), (cx + math.sin(ah) * r * .40, cy - math.cos(ah) * r * .40)], m=m, lw=LW * 1.25)
    pen.stroke(key + "/mh", [(cx - math.sin(am) * r * .1, cy + math.cos(am) * r * .1),
                             (cx + math.sin(am) * r * .62, cy - math.cos(am) * r * .62)], m=m, ink="accent", lw=LW * 1.1)
    pen.blot(key + "/pin", ellipse_pts(cx, cy, 7, 7, 0, 7), "line", m=m, solid_line=True)
    if ring:
        for s in (-1, 1):
            for i, rr in enumerate((1.36, 1.56)):
                arc = [(cx + s * r * rr * math.cos(math.radians(a_)), cy - r * .2 - r * rr * math.sin(math.radians(a_)))
                       for a_ in (22, 36, 50)]
                pen.stroke(f"{key}/ring{s}{i}", arc)


def digits_on_plate(pen, plate, text):
    x, y, w, h = plate
    size = min(h * 0.40, fit_size(text, w * 0.78, h * 0.40, "fat", 0.30))
    letter(pen, text, x + w / 2, y + h / 2 + size * 0.72, size, key="digits", fill="rose", anchor="c",
           shadow=("line", 0.28))


# ================================================================ 1. be right back

BRB_T = (1.0, 2.0, 3.0, 8.4)          # рывки нитки
BSK = dict(cx=1600, rim=856, hw=205, bottom=1046)


def _tug(dt):
    if dt < 0:
        return 0.0
    if dt < 0.17:
        return 1.0
    return math.exp(-(dt - 0.17) * 3.6) * math.cos((dt - 0.17) * 10.5)


def brb_peek(t):
    """0 — спряталась, 1 — выглянула."""
    return ease((t - 4.4) / 0.42) * (1 - ease((t - 7.5) / 0.25))


def draw_brb(d, cfg, tex):
    t = d / FPS_DRAW
    cv = Canvas(tex, opaque=True)
    pen = Pen(cv, d, LW, amp=AMP)
    wall_crosses(pen, skip=lambda x, y: (900 < x and 130 < y < 760) or (1340 < x < 1860 and y >= 760))
    wainscot(pen)
    window(pen, t, (116, 64, 816, 716), moon=(300, 214, 1.0), seed=17)
    sill(pen, 56, 890, 700)
    mug(pen, 170, 692, key="mug", t=t)
    blanket(pen, t, 250, 640, 700)
    cushion(pen, 270, 624, 700, dent=True)
    pull = sum(_tug(t - T) for T in BRB_T)
    roll = sum(90 * ease((t - T) / 0.4) for T in BRB_T)
    bx, by = 762 + 5 * max(0.0, pull), 652
    c = BSK
    sag = max(8.0, 132 - 122 * pull)
    ax, ay, ex, ey = 884, 714, c["cx"] - 150, c["rim"] + 6
    hang = [(ax + (ex - ax) * u, ay + (ey - ay) * u + sag * 4 * u * (1 - u)) for u in np.linspace(0, 1, 8)[1:]]
    shake = 2.2 * pull if t > 0.9 else 0.0
    basket_back(pen, c["cx"], c["rim"], c["hw"])
    yarn_ball(pen, bx, by, 47, key="yarn", roll=roll,
              thread=[(bx + 26, by + 36), (840, 696), (876, 700), (ax, ay)] + hang)
    # Плюшка в корзине
    up = brb_peek(t)
    s = 0.62
    if up > 0.01:
        P = dict(eyes="open", mouth="w", head_rot=0.0, look=(0.0, 0.0))
        lk = env(t, 4.85, 5.65, 0.2)
        rk = env(t, 5.8, 6.7, 0.2)
        P["look"] = (-10 * lk + 10 * rk, -2 * rk)
        P["head_rot"] = -7 * lk + 6 * rk
        if 5.25 <= t < 5.5:
            P["ear_r"] = 15
        if t >= 6.95:
            P["eyes"] = "wide"
            P["ear_l"] = P["ear_r"] = -8
            P["look"] = (0, 2)
        blink(P, t, (6.72,))
        cy = c["rim"] + (1 - up) * (254 * s + 40) - up * 52 * s
        head_behind(pen, c["cx"] + 10, cy, s, P, c["rim"] + 26, key="pk")
    basket_front(pen, c["cx"] + round(shake * 2.5), c["rim"], c["hw"], c["bottom"])   # корзина вздрагивает от рывка
    if up > 0.6:
        for sg, kx in ((-1, "L"), (1, "R")):
            K.paw(pen, affine(), f"pk/paw{kx}", c["cx"] + 10 + sg * 112, c["rim"] + 22 - abs(sg) * 2, 32, 21, rot=sg * 6)
    # текст
    size, yl = title_block(pen, cfg.brb_title, 968, 268, 800, t, key="brb", size=104, leading=1.96)
    letter(pen, cfg.brb_note, 968 + 8, yl + size * 0.62 + 62, 38, style="pen", key="note", lw=LW * 1.05)
    label(pen, 980, yl + size * 0.62 + 96, cfg.username, key="plate", h=92, font=True)
    return cv, pen, None


# ================================================================ 2. stream ending

LAMP_X = 1420
OFF_T, ON_T = 5.05, 9.0
CORD_X, CORD_Y = 1662, 520


def lamp_on(t):
    return t < OFF_T or t >= ON_T


def cord_pull(t):
    """Насколько шнурок оттянут вниз, px: два рывка + затухающий отскок."""
    v = 0.0
    for T in (OFF_T, ON_T):
        dt = t - (T - 0.17)
        if 0 <= dt < 0.17:
            v += 34 * ease(dt / 0.17)
        elif dt >= 0.17:
            v += 34 * math.exp(-(dt - 0.17) * 4.5) * math.cos((dt - 0.17) * 11)
    return v


def ending_params(t):
    P = dict(eyes="open", mouth="smile")
    P["tail"] = 8 * math.sin(TAU * t / 5)
    P["tail_curl"] = 5 * math.sin(TAU * t / 2.5 + 1)
    P["breath"] = math.sin(TAU * t / 2.5)
    P["head_rot"] = -2.0
    P["scarf_swing"] = 3 * math.sin(TAU * t / 5 + 0.6)
    pose = "sit"
    if 0.75 <= t < 3.6:                       # машет
        pose = "wave"
        k = int((t - 0.75) / 0.25)
        P["wave_angle"] = -136 + (15 if k % 2 else -13)
        P["head_rot"] = 6 + (2 if k % 2 else 0)
        P["eyes"] = "happy" if 1.5 <= t < 2.9 else "open"
        P["mouth"] = "open" if 1.5 <= t < 2.9 else "smile"
    up = env(t, 3.8, 5.5, 0.3) + env(t, 8.3, 9.4, 0.25)
    if up > 0:
        P["look"] = (9 * up, -8 * up)
        P["head_rot"] += 7 * up
    pull = cord_pull(t)
    for T in (OFF_T, ON_T):
        k = t - (T - 0.6)
        if 0 <= k < 0.26:
            P["arm"] = dict(angle=10, reach=150, bend=-18)
            P["ear_l"] = P["ear_r"] = -7
        elif 0.26 <= k < 0.9:
            dx, dy = 181, -(161 - pull)
            P["arm"] = dict(angle=math.degrees(math.atan2(dy, dx)), reach=math.hypot(dx, dy) / 0.74 + 4, bend=-12)
            P["mouth"] = "open" if k < 0.62 else "smile"
        elif 0.9 <= k < 1.1:
            P["arm"] = dict(angle=14, reach=160, bend=-16)
    if not lamp_on(t):
        P["mouth"] = "w"
        yawn = env(t, 6.0, 7.4, 0.35)
        if yawn > 0.15:
            P["eyes"] = "squeeze" if yawn > 0.6 else "half"
            P["mouth"] = "yawn" if yawn > 0.6 else "open"
            P["head_rot"] -= 7 * yawn
            P["head_dy"] = -9 * yawn
            P["ear_l"] = P["ear_r"] = 8 * yawn
        elif 7.4 <= t < 8.3:
            P["eyes"] = "half"
    blink(P, t, (0.3, 4.3, 9.55))
    return pose, P


def draw_ending(d, cfg, tex):
    t = d / FPS_DRAW
    cv = Canvas(tex, opaque=True)
    pen = Pen(cv, d, LW, amp=AMP)
    on = lamp_on(t)
    cv.ink(raster(W, H, fills=[quad(0, 0, W, H)]), "rose", tint=0.22 if on else 0.46)
    wall_crosses(pen, skip=lambda x, y: (90 < x < 960 and 230 < y < 900), y_max=960, paper=True)
    lamp(pen, LAMP_X, on, cone=(984, 392))
    pen.stroke("floor", [(-10, 984), (W / 2, 986), (W + 10, 983)])
    garland(pen, t, x1=LAMP_X, y1=44, sag=64,
            items=((0.10, "heart"), (0.24, "fish"), (0.38, "flake"), (0.52, "heart2"), (0.66, "fish"), (0.79, "heart")))
    # шнурок-выключатель
    pull = cord_pull(t)
    py = CORD_Y + pull
    sway = 0.0
    pen.stroke("cord", [(CORD_X, -10), (CORD_X + sway * .5, py / 2), (CORD_X + sway, py - 16)], ink="accent", lw=LW * 0.9)
    pen.part("cord/pom", outline=ellipse_pts(CORD_X + sway, py, 17, 16, 20, 9), fill_ink="rose")
    for T in (OFF_T, ON_T):                    # «щёлк»
        if T <= t < T + 0.26:
            for i, a in enumerate((-150, -180, 150)):
                ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
                pen.stroke(f"click{i}", [(CORD_X + ca * 34, py + sa * 34), (CORD_X + ca * 58, py + sa * 58)])
    mug(pen, 1108, 1016, key="mug", t=t, s=0.9)
    yarn_ball(pen, 1770, 1000, 44, key="yarn",
              thread=[(1740, 1034), (1700, 1046), (1650, 1040), (1610 + 4 * math.sin(TAU * t / 5), 1052)])
    pouf(pen, LAMP_X, 886)
    pose, P = ending_params(t)
    kitten(pen, KM(LAMP_X, 900, 0.74), pose, P)
    size, yl = title_block(pen, cfg.end_title, 118, 400, 780, t, key="end", size=112, leading=1.8)
    letter(pen, cfg.end_note, 118 + 8, yl + size * 0.62 + 66, 40, style="pen", key="note", lw=LW * 1.05)
    label(pen, 130, yl + size * 0.62 + 100, cfg.username, key="plate", h=92, font=True)
    return cv, pen, None


# ================================================================ 3. offline


def draw_offline(d, cfg, tex):
    t = d / FPS_DRAW
    cv = Canvas(tex, opaque=True)
    pen = Pen(cv, d, LW, amp=AMP)
    cv.ink(raster(W, H, fills=[quad(0, 0, W, H)]), "rose", tint=0.40)
    wall_crosses(pen, skip=lambda x, y: (90 < x < 900 and 480 < y), y_max=930, paper=True)
    # лунный свет на стене: скошенные створки, по ним падают тени снежинок
    panes = []
    for r in range(2):
        for c in range(2):
            x0, y0 = 1040 + c * 338, 150 + r * 300
            x1, y1 = x0 + 312, y0 + 276
            sh = lambda x, y: (x + (y - 150) * 0.17, y)  # noqa: E731
            panes.append([sh(x0, y0) + ("c",), sh(x1, y0) + ("c",), sh(x1, y1) + ("c",), sh(x0, y1) + ("c",)])
    lit = [boil(spline(p, True), True, f"ml{i}", d, AMP * 0.6) for i, p in enumerate(panes)]
    cv.paper(raster(W, H, fills=lit))
    cv.clip = clip_of(lit)
    cv.ink(raster(W, H, fills=snow(cv, t, (1040, 150, 1810, 730), 30, seed=5, rmin=5, rmax=8, speeds=(1,), sway=18)),
           "rose", tint=0.40)
    cv.clip = None
    window(pen, t, (110, 56, 800, 470), night=True, n_snow=150, moon=(628, 172, 0.95), seed=23,
           lit=lambda i: not (i == 3 and 4.0 <= t < 8.2), big_snow=16)
    # стол
    pen.part("desk/top", outline=[(-10, 946, "c"), (W + 10, 944, "c"), (W + 10, 976, "c"), (-10, 978, "c")])
    pen.part("desk/face", outline=[(-10, 978, "c"), (W + 10, 976, "c"), (W + 10, H + 10, "c"), (-10, H + 10, "c")],
             fill_ink="rose", fill_tint=0.70)
    yarn_ball(pen, 1030, 902, 44, key="yarn",
              thread=[(1000, 934), (960, 950), (900, 944), (850, 956), (800 + 3 * math.sin(TAU * t / 5), 950)])
    mug(pen, 1792, 950, key="mug", s=0.9)
    P = dict(eyes="sleep", mouth="sleep", screen=cfg.off_screen)
    P["breath"] = math.sin(TAU * t / 5)
    P["z_phase"] = (t / 5) % 1
    P["tail"] = 5 * math.sin(TAU * t / 10)
    if 6.0 <= t < 6.7:
        P["tail"] += 16 * math.sin((t - 6.0) / 0.7 * math.pi)
    if 3.17 <= t < 3.5:
        P["ear_r"] = 15 if t < 3.34 else 7
    if 7.0 <= t < 8.0:
        P["mouth"] = "smile"
        P["head_rot"] = 2
    s = 0.95
    kitten(pen, affine(sx=s, tx=1410 - 512 * s, ty=962 - 968 * s), "sleep_monitor", P)
    size = fit_size(cfg.off_title, 720, 132, "fat", 0.30)
    w = letter(pen, cfg.off_title, 124, 708, size, key="off", fill=None, shadow=("line", 0.34), t=t, wave=4,
               wave_period=5)
    letter(pen, cfg.off_note, 132, 796, 42, style="pen", key="note", lw=LW * 1.05)
    label(pen, 132, 832, cfg.username, key="plate", h=90, font=True)
    del w
    return cv, pen, None


# ================================================================ 4. пустые фоны


def draw_bg_windowsill(d, cfg, tex):
    t = d / FPS_DRAW
    cv = Canvas(tex, opaque=True)
    pen = Pen(cv, d, LW, amp=AMP)
    wall_crosses(pen, skip=lambda x, y: y < 860, y_max=960)
    wainscot(pen, 1000)
    window(pen, t, (150, -70, 1770, 806), cols=4, rows=2, n_snow=230, moon=(1500, 120, 1.15), reps=2, seed=31,
           base=640, big_snow=20)
    sill(pen, 70, 1850, 790)
    blanket(pen, t, 150, 520, 790, bottom=960)
    mug(pen, 640, 782, key="mug", t=t)
    sw = 9 * math.sin(TAU * t / 5)
    yarn_ball(pen, 1650, 742, 48, key="yarn",
              thread=[(1616, 772), (1570, 784), (1540, 790), (1534, 806), (1536 + sw * .4, 870), (1530 + sw, 930),
                      (1535 + sw * 1.3, 972)])
    fish(pen, 1760, 768, 0.9, key="toy", rot=12)
    return cv, pen, None


HEART_PX = [".XX.XX.", "XXXXXXX", "XXXXXXX", ".XXXXX.", "..XXX..", "...X...", "......."]
FISH_PX = [".......", "..XX..X", ".XXXXXX", "X.XXXX.", ".XXXXXX", "..XX..X", "......."]
FLAKE_PX = ["X..X..X", ".X.X.X.", "..XXX..", "XXX.XXX", "..XXX..", ".X.X.X.", "X..X..X"]
DIAM_PX = ["...X...", "..XXX..", ".XX.XX.", "XX...XX", ".XX.XX.", "..XXX..", "...X..."]
KNIT_COLS, KNIT_ROWS = 48, 30


def knit_cell(row, col, t):
    """Что вязать в ячейке: 0 — фон, 1 — узор, 2 — акцентная нитка."""
    step8 = int(t / 1.25)                 # 8 шагов за петлю = один раппорт
    step16 = int(t / 0.625)
    if row in (9, 19):
        return 2
    if row in (0, 8, 10, 18, 20, 28):
        return 1 if (col + row // 2) % 2 == 0 else 0
    if 1 <= row <= 7:
        c = (col - step8) % 8
        return 1 if c < 7 and HEART_PX[row - 1][c] == "X" else 0
    if 11 <= row <= 17:
        c = (col + step16) % 16
        pat = FISH_PX if c < 8 else FLAKE_PX
        c %= 8
        return 1 if c < 7 and pat[row - 11][c] == "X" else 0
    if 21 <= row <= 27:
        c = (col - step8 + 4) % 8
        return 1 if c < 7 and DIAM_PX[row - 21][c] == "X" else 0
    return 0


def draw_bg_knit(d, cfg, tex):
    t = d / FPS_DRAW
    cv = Canvas(tex, opaque=True)
    pen = Pen(cv, d, LW, amp=AMP)
    cv.ink(raster(W, H, fills=[quad(0, 0, W, H)]), "rose", tint=0.36)
    cw, ch = W / KNIT_COLS, H / KNIT_ROWS
    groups = {0: [], 1: [], 2: []}
    for row in range(KNIT_ROWS):
        for col in range(KNIT_COLS):
            x = (col + 0.5) * cw
            y = (row + 0.5) * ch
            v = [(x - cw * .40, y - ch * .34), (x, y + ch * .30, "c"), (x + cw * .40, y - ch * .34)]
            p = boil(spline(v, False), False, f"kn{row}/{col}", d, AMP * 0.8)
            groups[knit_cell(row, col, t)].append((p, False))
    cv.paper(raster(W, H, strokes=groups[0], lw=LW * 1.5))
    cv.ink(raster(W, H, strokes=groups[1], lw=LW * 2.7), "rose")
    cv.ink(raster(W, H, strokes=groups[1], lw=LW * 0.8), "line")
    cv.ink(raster(W, H, strokes=groups[2], lw=LW * 2.0), "accent")
    return cv, pen, None


def draw_bg_night(d, cfg, tex):
    t = d / FPS_DRAW
    cv = Canvas(tex, opaque=True)
    pen = Pen(cv, d, LW, amp=AMP)
    window(pen, t, (-36, -40, 1956, 1016), cols=2, rows=2, night=True, n_snow=300, moon=(1400, 330, 1.7), reps=2,
           seed=77, base=800, big_snow=46, frame=44, gap=34, lit=lambda i: not (i == 12 and 3.0 <= t < 7.5))
    sill(pen, -40, W + 40, 1010)
    garland(pen, t, x0=-30, y0=30, x1=W + 30, y1=30, sag=74, key="g",
            items=((0.06, "heart"), (0.16, "fish"), (0.27, "flake"), (0.38, "heart2"), (0.62, "heart2"),
                   (0.73, "flake"), (0.84, "fish"), (0.94, "heart")))
    return cv, pen, None


def draw_bg_embroidery(d, cfg, tex):
    t = d / FPS_DRAW
    cv = Canvas(tex, opaque=True)
    pen = Pen(cv, d, LW, amp=AMP)
    # мелкий крестик между мотивами
    strokes = []
    rng = np.random.default_rng(4)
    for row, y in enumerate(range(0, H + 1, 90)):
        for col, x in enumerate(range(0 if row % 2 else 80, W + 1, 160)):
            s = 6.5 + rng.uniform(-1, 1)
            a = rng.uniform(-10, 10)
            for k, ang in enumerate((45 + a, -45 + a)):
                dx, dy = s * math.cos(math.radians(ang)), s * math.sin(math.radians(ang))
                strokes.append((boil(spline([(x - dx, y - dy), (x + dx, y + dy)], False), False, f"e{row}/{col}/{k}", d,
                                     AMP * 0.6), False))
    cv.ink(raster(W, H, strokes=strokes, lw=LW * 0.8), "rose")
    # бегущий акцентный стежок между рядами мотивов
    for li, y0 in enumerate((270, 810)):
        sts = []
        per = 48.0
        shift = (t / LOOP) * per * 4 * (1 if li == 0 else -1)
        n = int(W / per) + 4
        for k in range(-2, n):
            xa = k * per + shift % per
            seg = [(x, y0 + 22 * math.sin(TAU * x / 640 + li * 2)) for x in (xa, xa + 13, xa + 26)]
            sts.append((boil(spline(seg, False), False, f"run{li}/{k}", d, AMP * 0.5), False))
        cv.ink(raster(W, H, strokes=sts, lw=LW * 0.9), "accent")
    kinds = ("fish", "heart", "flake", "yarn", "paw", "mug")
    for j in range(4):
        y = 135 + 270 * j
        for i in range(7):
            x = (160 if j % 2 == 0 else 0) + 320 * i
            if x > W + 60:
                continue
            kind = kinds[(i + 2 * j) % 6]
            ph = (t / 5 - (x / W * 0.7 + y / H * 0.3)) % 1.0
            wig = math.sin(TAU * ph / 0.24) * (1 - ph / 0.24) if ph < 0.24 else 0.0
            key = f"m{j}{i}"
            if (i + j) % 2 == 0:
                stitches(pen, key + "/hoop", ellipse_pts(x, y, 96, 92, 0, 14), True, ink="rose", dash=13, gap=11)
            if kind == "fish":
                fish(pen, x, y, 1.15, key=key, rot=-8 + 13 * wig)
            elif kind == "heart":
                stitched_heart(pen, x, y, 100 + 8 * abs(wig), key=key, rot=-6 + 9 * wig)
            elif kind == "flake":
                snowflake(pen, x, y, 96, key=key, rot=18 * wig, ink="line")
            elif kind == "yarn":
                yarn_ball(pen, x, y, 40, key=key, roll=40 * wig,
                          thread=[(x + 24, y + 30), (x + 52, y + 44), (x + 74, y + 36 + 5 * wig)])
            elif kind == "paw":
                paw_print(pen, key + "a", x - 24, y + 12, 1.0 + 0.2 * max(0, wig), rot=-14)
                paw_print(pen, key + "b", x + 26, y - 16, 1.0 + 0.2 * max(0, -wig), rot=10)
            else:
                mug(pen, x - 8, y + 44, key=key, t=t, s=0.72)
    return cv, pen, None


# ================================================================ 5. таймеры «starting in»

T1_PLATE = (580, 520, 760, 300)
T1_DIGITS = (580, 520, 560, 300)     # чистая зона под цифры: справа свисают лапки


def toy_angle(t):
    return 6.0 * math.sin(TAU * t / 5) + 2.0 * math.sin(TAU * t / 2.5 + 1)


def draw_timer_perch(d, cfg, tex):
    t = d / FPS_DRAW
    cv = Canvas(tex, opaque=True)
    pen = Pen(cv, d, LW, amp=AMP)
    px, py, pw, ph = T1_PLATE
    wall_crosses(pen, skip=lambda x, y: (px - 80 < x < px + pw + 80 and 90 < y < 990) or (x > 1480 and y < 560))
    wainscot(pen, 1004)
    window(pen, t, (96, 120, 470, 610), n_snow=44, moon=(196, 226, 0.7), seed=51)
    sill(pen, 60, 506, 596)
    mug(pen, 150, 588, key="mug", t=t, s=0.8)
    yarn_ball(pen, 420, 552, 36, key="yarn",
              thread=[(398, 578), (372, 586), (350, 592), (346 + 2 * math.sin(TAU * t / 5), 640),
                      (350 + 6 * math.sin(TAU * t / 5), 700)])
    # рыбка на нитке справа
    a = math.radians(toy_angle(t))
    ax, ay, ln = 1640, -10, 470
    fx, fy = ax + ln * math.sin(a), ay + ln * math.cos(a)
    pen.stroke("toy/str", [(ax, ay), ((ax + fx) / 2 + (fx - ax) * 0.08, (ay + fy) / 2), (fx, fy - 20)], ink="accent",
               lw=LW * 0.9)
    fish(pen, fx, fy + 26, 1.25, key="toy", rot=90 - toy_angle(t) * 0.6)
    paw_print(pen, "pp0", 1560, 880, 1.0, rot=-12)
    paw_print(pen, "pp1", 1640, 912, 1.0, rot=8)
    fr = frame_rect(pen, px, py, pw, ph, "plate", band=30)
    # заголовок — над плашкой слева, чуть внахлёст на ленту
    size = fit_size(cfg.timer_title, 470, 84, "fat", 0.30)
    letter(pen, cfg.timer_title, px - 26, py - 62, size, key="tt", fill="rose", shadow=("line", 0.28), rot=-3, t=t,
           wave=4)
    P = dict(eyes="open", mouth="w")
    P["kick"] = math.sin(TAU * t / 2.5)
    P["tail"] = 9 * math.sin(TAU * t / 5)
    P["breath"] = math.sin(TAU * t / 2.5)
    P["scarf_swing"] = 3 * math.sin(TAU * t / 5 + .6)
    P["head_rot"] = 2.0
    f = env(t, 0.9, 3.0, 0.3)
    P["look"] = (10 * f, -3 * f + 2)
    P["head_rot"] += 5 * f
    yawn = env(t, 3.5, 4.9, 0.35)
    if yawn > 0.15:
        P["eyes"] = "squeeze" if yawn > 0.6 else "half"
        P["mouth"] = "yawn" if yawn > 0.6 else "open"
        P["head_rot"] -= 7 * yawn
        P["head_dy"] = -9 * yawn
        P["ear_l"] = P["ear_r"] = 8 * yawn
    if 6.17 <= t < 6.5:
        P["ear_r"] = 15 if t < 6.34 else 7
    dn = env(t, 7.0, 8.9, 0.3)                  # заглядывает вниз — сколько там осталось
    if dn > 0:
        P["look"] = (-4 * dn, 10 * dn)
        P["head_rot"] -= 8 * dn
        P["head_dy"] = 10 * dn
        P["mouth"] = "o" if 7.5 <= t < 8.5 else P["mouth"]
    blink(P, t, (0.4, 5.4, 9.3))
    s = 0.56
    kitten(pen, affine(sx=s, tx=px + pw - 112 - 512 * s, ty=fr["top"] + 6 - 800 * s), "perch", P)
    label(pen, px + 40, py + ph + 62, cfg.username, key="nick", h=88, font=True)
    return cv, pen, T1_DIGITS


T2_PLATE = (150, 510, 660, 270)
CLK = (1614, 866, 108)
TAP_T = 7.4


def draw_timer_clock(d, cfg, tex):
    t = d / FPS_DRAW
    cv = Canvas(tex, opaque=True)
    pen = Pen(cv, d, LW, amp=AMP)
    lx = 1400
    cv.ink(raster(W, H, fills=[quad(0, 0, W, H)]), "rose", tint=0.22)
    wall_crosses(pen, skip=lambda x, y: (70 < x < 940 and 250 < y < 1000), y_max=960, paper=True)
    lamp(pen, lx, True, cone=(984, 430))
    pen.stroke("floor", [(-10, 984), (W / 2, 986), (W + 10, 983)])
    garland(pen, t, x1=lx, y1=44, sag=64,
            items=((0.10, "fish"), (0.24, "heart"), (0.38, "heart2"), (0.52, "flake"), (0.66, "heart"), (0.79, "fish")))
    dt = t - TAP_T
    shake = 7 * math.exp(-dt * 3.2) * math.sin(dt * 15) * (1 - ease((t - 9.0) / 0.8)) if dt >= 0 else 0.0
    kx = 1270
    pouf(pen, kx, 886, rx=230)
    cx, cy, r = CLK
    alarm_clock(pen, cx, cy, r, t, shake=shake, ring=0 <= dt < 0.5)
    P = dict(eyes="open", mouth="w")
    P["tail"] = 9 * math.sin(TAU * t / 5)
    P["tail_curl"] = 6 * math.sin(TAU * t / 2.5 + 1)
    P["breath"] = math.sin(TAU * t / 2.5)
    P["scarf_swing"] = 3 * math.sin(TAU * t / 5 + .6)
    P["head_rot"] = 3.0
    P["look"] = (9, 7)                              # смотрит на будильник
    # голова кивает в такт секундной стрелке — чуть-чуть, на первом рисунке шага
    if (t - int(t)) < 0.17:
        P["head_dy"] = 4
    v = env(t, 4.2, 5.6, 0.25)                      # оглянулась на зрителя
    if v > 0.5:
        P["look"] = (0, 0)
        P["head_rot"] = -4
        P["mouth"] = "smile"
    k = t - (TAP_T - 0.5)
    if 0 <= k < 0.3:
        P["arm"] = dict(angle=-12, reach=150, bend=-18)
        P["ear_l"] = P["ear_r"] = -8
    elif 0.3 <= k < 0.72:
        P["arm"] = dict(angle=29, reach=268, bend=-12)
        P["mouth"] = "open"
    elif 0.72 <= k < 1.0:
        P["arm"] = dict(angle=14, reach=170, bend=-16)
    if 0.5 <= k < 1.5:
        P["eyes"] = "wide" if k < 1.0 else "open"
        P["mouth"] = "o" if k < 1.0 else "smile"
    blink(P, t, (2.3, 6.2, 9.4))
    kitten(pen, KM(kx, 900, 0.76), "sit", P)
    size = fit_size(cfg.timer_title, 720, 118, "fat", 0.30)
    letter(pen, cfg.timer_title, 122, 404, size, key="tt", fill="rose", shadow=("line", 0.28), t=t, wave=5)
    px, py, pw, ph = T2_PLATE
    frame_rect(pen, px, py, pw, ph, "plate", band=30)
    label(pen, px - 20, py + ph + 62, cfg.username, key="nick", h=88, font=True)
    return cv, pen, T2_PLATE


T3_PLATE = (1060, 372, 640, 264)


def draw_timer_sleepy(d, cfg, tex):
    t = d / FPS_DRAW
    cv = Canvas(tex, opaque=True)
    pen = Pen(cv, d, LW, amp=AMP)
    wall_crosses(pen, skip=lambda x, y: y < 880, y_max=960)
    wainscot(pen, 1010)
    window(pen, t, (110, -60, 1810, 826), cols=3, rows=2, n_snow=210, moon=(420, 130, 1.1), reps=2, seed=63, base=650,
           big_snow=16)
    sill(pen, 50, 1870, 810)
    blanket(pen, t, 250, 800, 810, bottom=980)
    cushion(pen, 280, 780, 810)
    mug(pen, 1740, 802, key="mug", t=t)
    yarn_ball(pen, 930, 764, 46, key="yarn",
              thread=[(900, 796), (870, 804), (846, 808), (842, 826), (844 + 3 * math.sin(TAU * t / 5), 890),
                      (840 + 8 * math.sin(TAU * t / 5), 950)])
    # табличка висит на двух нитках с рамы
    px, py, pw, ph = T3_PLATE
    for i, x in enumerate((px + 90, px + pw - 90)):
        pen.stroke(f"hang{i}", [(x + (30 if i == 0 else -30), -10), (x + (12 if i == 0 else -12), py / 2 - 60),
                                (x, py - 30)], ink="accent", lw=LW * 0.9)
    frame_rect(pen, px, py, pw, ph, "plate", band=30)
    size = fit_size(cfg.timer_title, 560, 92, "fat", 0.30)
    letter(pen, cfg.timer_title, px + pw / 2, py - 66, size, key="tt", fill="rose", shadow=("line", 0.28), anchor="c",
           t=t, wave=4)
    P = dict(eyes="sleep", mouth="sleep")
    P["breath"] = math.sin(TAU * t / 5)
    P["z_phase"] = (t / 5) % 1
    P["tail"] = 4 * math.sin(TAU * t / 10)
    if 2.17 <= t < 2.5:
        P["ear_r"] = 15 if t < 2.34 else 7
    pk = env(t, 5.6, 8.0, 0.2)                    # приоткрыла глаз: не пора ли?
    if pk > 0.4:
        P["eyes"] = "half"
        P["head_rot"] = 5 * pk
        P["ear_l"] = P["ear_r"] = -6
        P["z_phase"] = 0.95                        # «z» на это время пропадают
        P["mouth"] = "w"
    if 8.2 <= t < 8.9:
        P["tail"] += 14 * math.sin((t - 8.2) / 0.7 * math.pi)
    if pk > 0.4:
        P["z_hide"] = True
    kitten(pen, KM(520, 800, 0.62), "sleep", P)
    label(pen, px + 190, 886, cfg.username, key="nick", h=84, font=True)
    return cv, pen, T3_PLATE


# ================================================================ рендер

SCENES = {
    "be_right_back": (draw_brb, 70),
    "stream_ending": (draw_ending, 27),
    "offline": (draw_offline, 12),
    "bg_windowsill": (draw_bg_windowsill, 30),
    "bg_knit": (draw_bg_knit, 0),
    "bg_night_window": (draw_bg_night, 20),
    "bg_embroidery": (draw_bg_embroidery, 8),
    "timer_perch": (draw_timer_perch, 24),
    "timer_clock": (draw_timer_clock, 58),
    "timer_sleepy": (draw_timer_sleepy, 78),
}
TITLES = {"be_right_back": "be right back", "stream_ending": "stream ending", "offline": "offline",
          "bg_windowsill": "bg: windowsill", "bg_knit": "bg: knit", "bg_night_window": "bg: night window",
          "bg_embroidery": "bg: embroidery", "timer_perch": "timer: perch", "timer_clock": "timer: clock",
          "timer_sleepy": "timer: sleepy"}


def frame_of(name, d, cfg, tex, with_digits=False):
    tex.use(d % 3)
    cv, pen, plate = SCENES[name][0](d, cfg, tex)
    clean = cv.rgb8()
    if plate and with_digits:
        digits_on_plate(pen, plate, cfg.digits)
        return clean, cv.rgb8(), plate
    return clean, clean, plate


def _ff(args, w=W, h=H):
    src = ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-framerate", str(FPS_DRAW), "-i", "-"]
    return subprocess.Popen(["ffmpeg", "-v", "error", "-y", *src, "-vf", "fps=30", "-t", f"{LOOP:.3f}", *args],
                            stdin=subprocess.PIPE)


def render_scene(name, cfg, tex):
    out = cfg.out
    os.makedirs(out, exist_ok=True)
    sfx = "" if cfg.palette == "cream_rose" else "_" + cfg.palette
    base = os.path.join(out, name + sfx)
    if cfg.only:
        wip = os.path.join(out, "_wip")
        os.makedirs(wip, exist_ok=True)
        for d in [int(x) for x in cfg.only.split(",")]:
            t0 = time.time()
            _, prev, _ = frame_of(name, d, cfg, tex, True)
            Image.fromarray(prev, "RGB").save(os.path.join(wip, f"{name}_d{d:03d}.jpg"), quality=90)
            print(name, d, f"{time.time() - t0:.1f}s", flush=True)
        return
    webm, mp4 = base + ".webm", base + "_preview.mp4"
    p1 = _ff(["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "30", "-row-mt", "1", "-deadline", "good", "-cpu-used", "3",
              "-pix_fmt", "yuv420p", webm])
    p2 = _ff(["-c:v", "libx264", "-crf", "22", "-maxrate", "5800k", "-bufsize", "11M", "-preset", "medium", "-tune",
              "animation", "-pix_fmt", "yuv420p", "-movflags", "+faststart", mp4])
    t0 = time.time()
    plate = None
    try:
        for d in range(N_DRAW):
            clean, prev, plate = frame_of(name, d, cfg, tex, True)
            p1.stdin.write(np.ascontiguousarray(clean).tobytes())
            p2.stdin.write(np.ascontiguousarray(prev).tobytes())
            if d == SCENES[name][1]:
                export.save_png(clean, base + ".png")
            if d % 20 == 0:
                print(f"{name}: drawing {d} ({time.time() - t0:.0f}s)", flush=True)
        for p in (p1, p2):
            p.stdin.close()
            if p.wait() != 0:
                raise RuntimeError("ffmpeg упал: " + name)
    finally:
        for p in (p1, p2):
            if p.poll() is None:
                p.kill()            # только свои процессы
    export.contact_sheet(mp4, base + "_sheet.jpg")
    if plate:
        meta_path = os.path.join(out, "timer_digits.json")
        meta = json.load(open(meta_path, encoding="utf-8")) if os.path.exists(meta_path) else {}
        x, y, w, h = plate
        meta[name] = dict(x=x, y=y, w=w, h=h, note="clear area for the OBS countdown text source, px in 1920x1080")
        json.dump(meta, open(meta_path, "w", encoding="utf-8"), indent=1)
    for f in (webm, mp4, base + ".png", base + "_sheet.jpg"):
        print("  ", f, os.path.getsize(f) // 1024, "KB", flush=True)


def overview(cfg):
    out = cfg.out
    names = [n for n in SCENES if os.path.exists(os.path.join(out, n + ".png"))]
    cols, tw, th, pad, cap = 4, 600, 338, 18, 44
    rows = (len(names) + cols - 1) // cols
    sheet = Image.new("RGB", (pad + cols * (tw + pad), pad + rows * (th + cap + pad)), (58, 42, 34))
    dr = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(FONT_HAND, 34)
    for i, n in enumerate(names):
        im = Image.open(os.path.join(out, n + ".png")).convert("RGB").resize((tw, th), Image.LANCZOS)
        x, y = pad + (i % cols) * (tw + pad), pad + (i // cols) * (th + cap + pad)
        sheet.paste(im, (x, y))
        dr.text((x + 4, y + th + 2), n, font=font, fill=(243, 231, 211))
    sheet.save(os.path.join(out, "screens_overview.jpg"), quality=90)
    print(os.path.join(out, "screens_overview.jpg"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", default="all", help="имя сцены, несколько через запятую или all")
    ap.add_argument("--username", default="@username")
    ap.add_argument("--palette", default="cream_rose")
    ap.add_argument("--out", default="D:/vvf-offload/overlay_packs/kitten/pack/screens")
    ap.add_argument("--only", default="", help="номера рисунков через запятую — проверочные jpg в _wip")
    ap.add_argument("--encode", action="store_true", help="совместимость: рендер идёт всегда, если нет --only")
    ap.add_argument("--overview", action="store_true")
    ap.add_argument("--skip-render", dest="skip_render", action="store_true", help="только лист-обзор из готовых PNG")
    ap.add_argument("--digits", default="05:00", help="пример цифр в превью таймеров (в webm/png плашка пустая)")
    ap.add_argument("--brb-title", dest="brb_title", default="be right|back")
    ap.add_argument("--brb-note", dest="brb_note", default="gone to chase the yarn")
    ap.add_argument("--end-title", dest="end_title", default="stream|ending")
    ap.add_argument("--end-note", dest="end_note", default="thank you for watching!")
    ap.add_argument("--off-title", dest="off_title", default="offline")
    ap.add_argument("--off-note", dest="off_note", default="see you soon!")
    ap.add_argument("--off-screen", dest="off_screen", default="zzz")
    ap.add_argument("--timer-title", dest="timer_title", default="starting in")
    cfg = ap.parse_args()
    names = list(SCENES) if cfg.scene == "all" else cfg.scene.split(",")
    if not cfg.skip_render:
        tex = Textures(W, H, PALETTES[cfg.palette], seed=3, variants=3)
        for n in names:
            render_scene(n, cfg, tex)
    if cfg.overview:
        overview(cfg)


if __name__ == "__main__":
    main()
