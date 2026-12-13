"""Раскладки поверх игры и рамки набора «котёнок» (шаг 2, группа layouts).

Что делает:
  layout_facecam, layout_vtuber          — оверлеи игры 1920×1080, webm с альфой, петля 5 с
  only_screen_stitch/_tape/_garland/_knit — минималистичные рамки кадра 1920×1080, альфа, 5 с
  just_chatting                           — сцена 1920×1080, петля 10 с (вариант с вырезанным кругом и непрозрачный)
  webcam_16x9, webcam_4x3, webcam_round_ears, webcam_round (+ *_plushka) — рамки вебки по размеру рамки
  chat_box, chat_box_paper                — рамка окна чата под браузерный источник

    .venv/Scripts/python.exe tools/overlay_packs/kitten/layouts.py                    # всё
    .venv/Scripts/python.exe tools/overlay_packs/kitten/layouts.py --only layout_facecam,chat_box
    .venv/Scripts/python.exe tools/overlay_packs/kitten/layouts.py --only just_chatting --test 0,40   # отдельные рисунки
    .venv/Scripts/python.exe tools/overlay_packs/kitten/layouts.py --overview        # только лист-обзор

Координаты проёмов (x, y, w, h) лежат в COORDS и пишутся в layouts_coords.json рядом с файлами.
Подложка-«игра» в превью нарисована здесь же (stub_game) — в набор не входит.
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
from riso import PALETTES, Canvas, Pen, Textures, affine, boil, ellipse_pts, hexc, key_seed, raster, spline  # noqa: E402
from kitten import kitten  # noqa: E402
from kit import (FONT_HAND, fish, frame_rect, frame_round, hand_rect, icon, label, mug, paw_print, pompom,  # noqa: E402
                 snowflake, stitched_heart, stitches, tape, yarn_ball)
from lettering import block, fit_size, letter, measure  # noqa: E402
from poses_extra import PEEK_Y, PERCH_Y  # noqa: E402
from export import FPS, bleed, probe, render_loop, save_png, verify_alpha  # noqa: E402

W, H = 1920, 1080
LW = 4.6           # сцены 1920×1080
LW_S = 4.2         # мелкие ассеты (рамки вебки, чат)
OUT = "D:/vvf-offload/overlay_packs/kitten/pack/layouts"

# ---------------------------------------------------------------- координаты проёмов (для инструкции покупателю)

EDGE = 18                                    # тонкая рамка по краю кадра
BAND_Y = 976                                 # верх нижней полосы

COORDS = {
    "layout_facecam": dict(
        canvas=(W, H),
        game=(EDGE, EDGE, W - 2 * EDGE, BAND_Y - EDGE),          # чистая область игры внутри рамки
        webcam=(1470, 180, 400, 225),
        chat=(1490, 500, 380, 420),
        text_nick=None, text_follower=None, text_donation=None,   # заполняются при рисовании
    ),
    "layout_vtuber": dict(
        canvas=(W, H),
        game=(EDGE, EDGE, W - 2 * EDGE, H - 2 * EDGE),
        chat=(1500, 96, 370, 400),
        avatar_zone=(1410, 540, 492, 522),                        # свободно: аватар ставится сюда
        text_nick=None, text_follower=None, text_donation=None,
    ),
    "only_screen_stitch": dict(canvas=(W, H), game=(20, 20, 1880, 1040)),
    "only_screen_tape": dict(canvas=(W, H), game=(18, 18, 1884, 1044)),
    "only_screen_garland": dict(canvas=(W, H), game=(0, 0, 1920, 1080), note="гирлянда занимает верхние ~150 px"),
    "only_screen_knit": dict(canvas=(W, H), game=(40, 40, 1840, 1000), note="по вершинам фестонов; между фестонами кромка отступает до 20 px от края"),
    "just_chatting": dict(
        canvas=(W, H),
        avatar_circle=dict(cx=560, cy=545, r=330, box=(230, 215, 660, 660)),
        chat=(1190, 330, 560, 560),
        text_nick=None, text_follower=None, text_donation=None,
    ),
    "webcam_16x9": dict(canvas=(900, 550), opening=(50, 50, 800, 450)),
    "webcam_4x3": dict(canvas=(700, 550), opening=(50, 50, 600, 450)),
    "webcam_round_ears": dict(canvas=(540, 590), opening_circle=dict(cx=270, cy=320, r=220, box=(50, 100, 440, 440))),
    "webcam_round": dict(canvas=(540, 540), opening_circle=dict(cx=270, cy=270, r=220, box=(50, 50, 440, 440))),
    "webcam_16x9_plushka": dict(canvas=(900, 760), opening=(50, 230, 800, 450), text_nick=None),
    "webcam_4x3_plushka": dict(canvas=(700, 760), opening=(50, 230, 600, 450), text_nick=None),
    "chat_box": dict(canvas=(480, 800), opening=(40, 90, 400, 670)),
    "chat_box_paper": dict(canvas=(480, 800), opening=(40, 90, 400, 670)),
}


def _r(v):
    return tuple(int(round(x)) for x in v)


# ---------------------------------------------------------------- общие детали


def blink(P, t, times):
    for b in times:
        if b <= t < b + 0.09 or b + 0.25 <= t < b + 0.34:
            P["eyes"] = "half"
        elif b + 0.09 <= t < b + 0.25:
            P["eyes"] = "closed"
    return P


def ease(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def env(t, a, b, fade=0.25):
    return ease((t - a) / fade) * (1 - ease((t - (b - fade)) / fade))


def perch_params(t, base_look=(-3, 6), glance=(6, 2), glance_at=(2.0, 3.3), blinks=(1.5, 3.9), rot0=-3.0):
    """Плюшка на рамке, петля 5 с: болтает лапками, один раз переводит взгляд, моргает."""
    g = env(t, glance_at[0], glance_at[1], 0.25)
    P = dict(eyes="open", mouth="w", kick=math.sin(2 * math.pi * t / 2.5), tail=8 * math.sin(2 * math.pi * t / 5),
             tail_curl=5 * math.sin(2 * math.pi * t / 2.5 + 1), head_rot=rot0 + 3 * math.sin(2 * math.pi * t / 5) + 5 * g,
             breath=math.sin(2 * math.pi * t / 2.5), scarf_swing=3 * math.sin(2 * math.pi * t / 5 + 0.6),
             look=(base_look[0] + (glance[0] - base_look[0]) * g, base_look[1] + (glance[1] - base_look[1]) * g))
    if g > 0.6:
        P["mouth"] = "smile"
    if glance_at[0] - 0.42 <= t < glance_at[0] - 0.1:        # ухо дёрнулось перед тем, как посмотреть
        P["ear_r"] = 14 if t < glance_at[0] - 0.26 else 6
    return blink(P, t, blinks)


def perch(pen, x, top, s, P, key="k"):
    kitten(pen, affine(sx=s, tx=x - 512 * s, ty=top + 6 - PERCH_Y * s), "perch", P, key=key)


def edge_frame(pen, key, inner, tint=0.32, r=18, stitch=True, off=9.0, hole=True, ink_fill="rose"):
    """Рамка по краю кадра: всё снаружи inner (x0, y0, x1, y1) — лента, внутри — проём."""
    cv = pen.cv
    x0, y0, x1, y1 = inner
    outer = [(-30, -30, "c"), (cv.W + 30, -30, "c"), (cv.W + 30, cv.H + 30, "c"), (-30, cv.H + 30, "c")]
    inn = hand_rect(x0, y0, x1, y1, 1.8, key_seed(key) % 991 + 3, r=r)
    pen.part(key + "/band", outline=outer, fill_ink=ink_fill, fill_tint=tint, draw_outline=False)
    if hole:
        cv.erase(raster(cv.W, cv.H, fills=[spline(inn, True)]))
    pen.part(key + "/in", outline=inn, knock=False)
    if stitch:
        mid = hand_rect(x0 - off, y0 - off, x1 + off, y1 + off, 1.0, key_seed(key) % 983 + 7, r=r + off * 0.5)
        stitches(pen, key + "/st", mid, True, ink="paper" if (tint is None and ink_fill) else "rose")
    return inn


def plate(pen, x, y, w, h, key, icon_name, caption):
    """Пустая плашка под текстовый источник: бумажный лоскут, значок, подпись; справа — место под текст.
    Возвращает (x, y, w, h) свободной области."""
    out = hand_rect(x, y, x + w, y + h, 1.6, key_seed(key) % 941, r=h * 0.3)
    pen.part(key, outline=out)
    icon(pen, icon_name, x + h * 0.56, y + h * 0.5, h * 0.58, key=key + "/ic")
    size = h * 0.24
    tx = x + h * 1.0
    tw = letter(pen, caption, tx, y + h * 0.5 + size * 0.5, size, style="pen", key=key + "/c", lw=pen.lw * 0.95)
    sx = tx + tw + 12
    stitches(pen, key + "/sep", [(sx, y + 12), (sx + 1, y + h / 2), (sx, y + h - 12)], False, dash=7, gap=6, ink="rose")
    return _r((sx + 12, y + 8, x + w - (sx + 12) - 14, h - 16))


def live_label(pen, x, y, t, key="live", h=76, text="live now", tint=0.1):
    """Билетик «live now» с акцентной точкой, которая раз в 1.25 с «вспыхивает» ободком."""
    size = h * 0.27
    w = measure(text, size, "pen") + h * 0.95 + 44
    label(pen, x, y, text, key, h=h, w=w, tape_on=False, tint=tint)
    ph = (t % 1.25) / 1.25
    cx, cy = x + 36, y + h * 0.5
    pen.blot(key + "/dot", ellipse_pts(cx, cy, 9, 9, 0, 8), "accent", solid_line=True)
    if ph < 0.34:
        rr = 13 + 10 * ph / 0.34
        pen.stroke(key + "/ring", ellipse_pts(cx, cy, rr, rr, 0, 10), closed=True, ink="accent", lw=pen.lw * 0.8)
    return w, h


def nick_label(pen, x, y, username, key="nick", h=76, tint=0.1):
    w, _ = label(pen, x, y, username, key, h=h, font=True, tint=tint)
    return w, _r((x + 22, y + 8, w - 44, h - 16))


def chat_frame(pen, x, y, w, h, key="chat", band=16, tint=0.32, r=14, hole=True, paper=False, title="chat", tab=True,
               tab_h=62):
    """Рамка окна чата: тонкая лента со стежком и ярлычок-закладка сверху. (x, y, w, h) — проём."""
    cv = pen.cv
    outer = hand_rect(x - band, y - band, x + w + band, y + h + band, 2.0, key_seed(key) % 997, r=r + band * 0.5)
    inner = hand_rect(x, y, x + w, y + h, 1.5, key_seed(key) % 991 + 3, r=r)
    pen.part(key + "/band", outline=outer, fill_ink="rose", fill_tint=tint, draw_outline=False)
    m = raster(cv.W, cv.H, fills=[spline(inner, True)])
    if paper:
        cv.paper(m)
    elif hole:
        cv.erase(m)
    pen.part(key + "/out", outline=outer, knock=False)
    pen.part(key + "/in", outline=inner, knock=False)
    mid = hand_rect(x - band / 2, y - band / 2, x + w + band / 2, y + h + band / 2, 1.0, key_seed(key) % 983 + 7,
                    r=r + band * 0.25)
    stitches(pen, key + "/st", mid, True, dash=11, gap=8, ink="rose" if tint is not None else "paper")
    if tab:
        ty = y - band - tab_h + 6
        tw_, _ = label(pen, x + 14, ty, title, key + "/tab", h=tab_h, tape_on=False, tint=0.1, min_w=0,
                       w=measure(title, tab_h * 0.27, "pen") + tab_h * 1.9)
        icon(pen, "bubble", x + 14 + tab_h * 0.56, ty + tab_h * 0.5, tab_h * 0.5, key=key + "/tabic")
    return dict(top=y - band, bottom=y + h + band, left=x - band, right=x + w + band)


def garland_span(pen, key, a, b, sag, t, items, lw):
    """Нитка пряжи между точками a и b с провисом, на ней фетровые фигурки. items: (u, kind, size)."""
    n = 18

    def pt(u):
        return (a[0] + (b[0] - a[0]) * u,
                a[1] + (b[1] - a[1]) * u + sag * 4 * u * (1 - u) + 2.0 * math.sin(2 * math.pi * t / 5 + u * 5 + a[0] * 0.01)
                * 4 * u * (1 - u))

    pen.stroke(key + "/str", [pt(i / n) for i in range(n + 1)], ink="accent", lw=lw * 0.9)
    for i, (u, kind, size) in enumerate(items):
        ax, ay = pt(u)
        ph = key_seed(key, i) % 100 / 16.0
        sw = 5.0 * math.sin(2 * math.pi * t / 5 + ph) + 2.2 * math.sin(2 * math.pi * t / 2.5 + ph * 1.7)
        drop = 14 + (key_seed(key, i, "d") % 12)
        an = math.radians(sw)
        half = size * 0.5
        cx, cy = ax + math.sin(an) * (drop + half), ay + math.cos(an) * (drop + half)
        pen.stroke(f"{key}/s{i}", [(ax, ay), (ax + math.sin(an) * (drop + 4), ay + math.cos(an) * (drop + 4))])
        k = f"{key}/{i}"
        if kind == "heart":
            stitched_heart(pen, cx, cy, size, key=k, rot=-sw, cross=False)
        elif kind == "heart2":
            stitched_heart(pen, cx, cy, size, key=k, rot=-sw, tint=0.4, cross=False)
        elif kind == "fish":
            fish(pen, cx, cy + 2, size / 84.0, key=k, rot=90 - sw)
        elif kind == "pom":
            pompom(pen, cx, cy - half + size * 0.36, size * 0.36, key=k)
        elif kind == "flake":
            pen.part(k, outline=ellipse_pts(cx, cy, half, half * 0.97, 0, 12), fill_ink="rose", fill_tint=0.3)
            snowflake(pen, cx, cy, size * 0.62, key=k + "/f", rot=-sw, ink="line")
        elif kind == "paw":
            pen.part(k, outline=ellipse_pts(cx, cy, half, half * 0.97, 0, 12))
            paw_print(pen, k + "/p", cx, cy + 2, s=size / 78.0, rot=-sw)


def paw_trail(pen, key, x0, y, n=4, step=74, s=0.62):
    for i in range(n):
        paw_print(pen, f"{key}/{i}", x0 + i * step, y + (7 if i % 2 else -7), s=s, rot=78 + (6 if i % 2 else -8))


def band_strip(pen, key, y, x_end=None, tint=0.32):
    """Нижняя полоса-лента от левого края до x_end (зубчатый торец). x_end=None — во всю ширину."""
    cv = pen.cv
    if x_end is None:
        out = [(-30, y, "c"), (cv.W / 2, y + 1), (cv.W + 30, y, "c"), (cv.W + 30, cv.H + 30, "c"), (-30, cv.H + 30, "c")]
        st = [(10, y + 12), (cv.W / 2, y + 13), (cv.W - 10, y + 12)]
    else:
        zig = []
        n = 5
        hh = (cv.H + 30 - y) / (n * 2)
        for i in range(n * 2 + 1):
            zig.append((x_end - (11 if i % 2 else 0), y + hh * i, "c"))
        out = [(-30, y, "c"), (x_end / 2, y + 1)] + zig + [(-30, cv.H + 30, "c")]
        st = [(10, y + 12), (x_end / 2, y + 13), (x_end - 26, y + 12)]
    pen.part(key, outline=out, fill_ink="rose", fill_tint=tint)
    stitches(pen, key + "/st", st, False, ink="rose")


# ---------------------------------------------------------------- 1–2. раскладки поверх игры


def draw_facecam(pen, t, cfg):
    C = COORDS["layout_facecam"]
    edge_frame(pen, "edge", (EDGE, EDGE, W - EDGE, BAND_Y), r=20)
    # нижняя полоса — часть рамки: билетики и пустые плашки
    y = BAND_Y + 15
    w_n, C["text_nick"] = nick_label(pen, 46, y, cfg.username)
    x = 46 + w_n + 26
    w_l, _ = live_label(pen, x, y, t)
    x += w_l + 60
    C["text_follower"] = plate(pen, 1060, y + 6, 390, 64, "pl_f", "heart", "follower")
    C["text_donation"] = plate(pen, 1478, y + 6, 390, 64, "pl_d", "coin", "donation")
    n = int((1060 - 40 - x) // 74)
    if n >= 2:
        paw_trail(pen, "trail", x + (1060 - 40 - x - (n - 1) * 74) / 2, y + 38, n=min(n, 5))
    # чат
    cx, cy, cw, ch = C["chat"]
    chat_frame(pen, cx, cy, cw, ch, "chat")
    # вебка с Плюшкой
    wx, wy, ww, wh = C["webcam"]
    fr = frame_rect(pen, wx, wy, ww, wh, "cam", band=22)
    # помпон на нитке под рамкой
    sw = 7 * math.sin(2 * math.pi * t / 5) + 3 * math.sin(2 * math.pi * t / 2.5 + 1)
    ax, ay = wx + ww - 44, fr["bottom"] - 2
    ln = 40
    pompom(pen, ax + math.sin(math.radians(sw)) * ln, ay + math.cos(math.radians(sw)) * ln, 13, "pom", string=(ax, ay))
    perch(pen, wx + ww - 128, fr["top"], 0.22, perch_params(t, base_look=(-5, 7), glance=(2, 2)))


def draw_vtuber(pen, t, cfg):
    C = COORDS["layout_vtuber"]
    edge_frame(pen, "edge", (EDGE, EDGE, W - EDGE, H - EDGE), r=20)
    X_END = 1392
    # Плюшка выглядывает из-за ленты — рисуется до ленты не нужно: голова обрезана по краю, лапки поверх
    band_strip(pen, "band", BAND_Y, X_END)
    y = BAND_Y + 15
    w_n, C["text_nick"] = nick_label(pen, 46, y, cfg.username)
    x = 46 + w_n + 24
    w_l, _ = live_label(pen, x, y, t)
    x += w_l + 26
    pw = (X_END - 40 - x - 18) / 2
    C["text_follower"] = plate(pen, x, y + 6, pw, 64, "pl_f", "heart", "follower")
    C["text_donation"] = plate(pen, x + pw + 18, y + 6, pw, 64, "pl_d", "coin", "donation")
    cx, cy, cw, ch = C["chat"]
    fr = chat_frame(pen, cx, cy, cw, ch, "chat")
    # помпон под чатом
    sw = 7 * math.sin(2 * math.pi * t / 5) + 3 * math.sin(2 * math.pi * t / 2.5 + 1)
    ax, ay = cx + cw - 30, fr["bottom"] - 2
    pompom(pen, ax + math.sin(math.radians(sw)) * 44, ay + math.cos(math.radians(sw)) * 44, 13, "pom", string=(ax, ay))
    # Плюшка: выглядывает из-за верхнего края ленты и поглядывает на аватар справа
    g = env(t, 1.6, 3.6, 0.3)
    rise = 26 * env(t, 1.3, 4.2, 0.45)
    P = dict(eyes="open", look=(2 + 7 * g, -4 - 3 * g), head_rot=2 + 4 * g, rise=rise,
             ear_l=0.0, ear_r=0.0)
    if 1.25 <= t < 1.6:
        P["ear_r"] = 14 if t < 1.42 else 6
    if g > 0.9:
        P["eyes"] = "wide" if 2.2 <= t < 2.6 else "open"
    blink(P, t, (0.5, 3.0, 4.5))
    s = 0.3
    kitten(pen, affine(sx=s, tx=1236 - 512 * s, ty=BAND_Y + 2 - PEEK_Y * s), "peek", P)


# ---------------------------------------------------------------- 3. only screen ×4


def draw_only_stitch(pen, t, cfg):
    """Сплошная розовая лента, стежок выбран бумагой; в углу пришита заплатка-сердечко."""
    edge_frame(pen, "edge", (20, 20, W - 20, H - 20), tint=None, r=24, off=10)
    stitched_heart(pen, W - 62, H - 60, 78, key="patch", tint=0.25, rot=14)
    # хвостик нитки с узелком в левом верхнем углу
    wob = 5 * math.sin(2 * math.pi * t / 2.5)
    pen.stroke("tail", [(24, 60), (40, 86), (34 + wob * 0.4, 112), (48 + wob, 134)], ink="accent", lw=LW * 0.9)
    pen.blot("knot", ellipse_pts(24, 58, 6, 6, 0, 7), "accent", solid_line=True)


def draw_only_tape(pen, t, cfg):
    """Бумажное паспарту в одну линию, по углам — скотч внахлёст."""
    edge_frame(pen, "edge", (18, 18, W - 18, H - 18), ink_fill=None, tint=None, r=6, stitch=False)
    for i, (x, y, rot, tw) in enumerate(((58, 54, -43, 168), (W - 60, 52, 41, 150), (62, H - 54, 47, 150),
                                         (W - 56, H - 56, -40, 172))):
        tape(pen, f"tp{i}", x, y, w=tw, h=48, rot=rot)
    paw_print(pen, "pp0", W - 150, H - 60, s=0.55, rot=-18)
    paw_print(pen, "pp1", W - 206, H - 44, s=0.55, rot=-30)


def draw_only_garland(pen, t, cfg):
    """Только гирлянда на нитке пряжи вдоль верха; держится на трёх кусочках скотча."""
    anchors = [(-24, 14), (640, 20), (1286, 16), (W + 24, 12)]
    spans = [
        [(0.16, "heart", 56), (0.42, "fish", 60), (0.68, "flake", 54), (0.88, "pom", 44)],
        [(0.14, "paw", 54), (0.38, "heart2", 52), (0.62, "pom", 40), (0.86, "fish", 58)],
        [(0.12, "flake", 54), (0.36, "heart", 58), (0.62, "paw", 52), (0.84, "heart2", 50)],
    ]
    for i in range(3):
        garland_span(pen, f"g{i}", anchors[i], anchors[i + 1], 34 + i * 3, t, spans[i], LW)
    for i, (x, y, rot) in enumerate(((640, 18, -8), (1286, 14, 10), (22, 16, -36), (W - 22, 14, 34))):
        tape(pen, f"gt{i}", x, y, w=84, h=36, rot=rot)


KNIT_D0, KNIT_D1 = 20, 40


def _knit_inner():
    d0, d1 = KNIT_D0, KNIT_D1
    dq = d0 + (d1 - d0) * 0.82
    nx, ny = 34, 19
    px, py = (W - 2 * d0) / nx, (H - 2 * d0) / ny
    pts, vs = [], []
    for i in range(nx):                                   # верх, слева направо
        pts += [(d0 + i * px, d0, "c"), (d0 + (i + 0.2) * px, dq), (d0 + (i + 0.5) * px, d1), (d0 + (i + 0.8) * px, dq)]
        vs.append(((d0 + (i + 0.5) * px, 0), (0, 1)))
    for j in range(ny):                                   # право, сверху вниз
        pts += [(W - d0, d0 + j * py, "c"), (W - dq, d0 + (j + 0.2) * py), (W - d1, d0 + (j + 0.5) * py),
                (W - dq, d0 + (j + 0.8) * py)]
        vs.append(((W, d0 + (j + 0.5) * py), (-1, 0)))
    for i in range(nx):                                   # низ, справа налево
        pts += [(W - d0 - i * px, H - d0, "c"), (W - d0 - (i + 0.2) * px, H - dq), (W - d0 - (i + 0.5) * px, H - d1),
                (W - d0 - (i + 0.8) * px, H - dq)]
        vs.append(((W - d0 - (i + 0.5) * px, H), (0, -1)))
    for j in range(ny):                                   # лево, снизу вверх
        pts += [(d0, H - d0 - j * py, "c"), (dq, H - d0 - (j + 0.2) * py), (d1, H - d0 - (j + 0.5) * py),
                (dq, H - d0 - (j + 0.8) * py)]
        vs.append(((0, H - d0 - (j + 0.5) * py), (1, 0)))
    return pts, vs


def draw_only_knit(pen, t, cfg):
    """Вязаная кромка: фестоны внутрь кадра, в каждом — петелька-«галочка»; в углу клубок, от которого она связана."""
    cv = pen.cv
    outer = [(-30, -30, "c"), (W + 30, -30, "c"), (W + 30, H + 30, "c"), (-30, H + 30, "c")]
    inner, vs = _knit_inner()
    pen.part("knit/band", outline=outer, fill_ink="rose", fill_tint=0.32, draw_outline=False)
    cv.erase(raster(W, H, fills=[spline(inner, True)]))
    pen.part("knit/in", outline=inner, knock=False)
    strokes = []
    rng = np.random.default_rng(31)
    for i, ((bx, by), (nx_, ny_)) in enumerate(vs):
        tx_, ty_ = -ny_, nx_
        a, b, hw = 7 + rng.uniform(-1, 1), 24 + rng.uniform(-1.5, 1.5), 8.5 + rng.uniform(-1, 1)
        p = [(bx + nx_ * a - tx_ * hw, by + ny_ * a - ty_ * hw), (bx + nx_ * b, by + ny_ * b, "c"),
             (bx + nx_ * a + tx_ * hw, by + ny_ * a + ty_ * hw)]
        strokes.append((boil(spline(p, False), False, f"knit/v{i}", pen.drawing, pen.amp * 0.6), False))
    cv.ink(raster(W, H, strokes=strokes, lw=LW * 0.85), "rose")
    # клубок в левом нижнем углу, нитка уходит в кромку и чуть шевелится
    wob = 6 * math.sin(2 * math.pi * t / 2.5)
    bx, by, r = 92, H - 84, 44
    thread = [(bx + r * 0.7, by + r * 0.6), (bx + 92, by + 50 + wob * 0.3), (bx + 150, by + 30 - wob), (bx + 208, by + 56),
              (bx + 262, by + 62)]
    yarn_ball(pen, bx, by, r, "yarn", thread=thread, roll=4 * math.sin(2 * math.pi * t / 5))


# ---------------------------------------------------------------- 4. just chatting

JC_WAIN = 984


def jc_wall(pen, zones):
    cv = pen.cv
    strokes = []
    rng = np.random.default_rng(9)
    for row, y in enumerate(range(44, JC_WAIN - 30, 92)):
        for col, x in enumerate(range(40 + (48 if row % 2 else 0), W, 96)):
            if any(zx0 < x < zx1 and zy0 < y < zy1 for zx0, zy0, zx1, zy1 in zones):
                continue
            s = 7 + rng.uniform(-1, 1.5)
            a = rng.uniform(-12, 12)
            for k, ang in enumerate((45 + a, -45 + a)):
                dx, dy = s * math.cos(math.radians(ang)), s * math.sin(math.radians(ang))
                p = boil(spline([(x - dx, y - dy), (x + dx, y + dy)], False), False, f"x{row}/{col}/{k}",
                         pen.drawing, pen.amp * 0.6)
                strokes.append((p, False))
    cv.ink(raster(W, H, strokes=strokes, lw=LW * 0.8), "rose")
    panel = [(-10, JC_WAIN, "c"), (W + 10, JC_WAIN, "c"), (W + 10, H + 10, "c"), (-10, H + 10, "c")]
    pen.part("wainscot", outline=panel, fill_ink="rose", fill_tint=0.30, knock=False,
             lines=[([(-10, JC_WAIN + 14), (W / 2, JC_WAIN + 16), (W + 10, JC_WAIN + 13)], False)])


def jc_kitten_params(t):
    """10 с: смотрит на гостя в круге, дёргает ухом, зевает, машет хвостом."""
    look = env(t, 1.8, 4.4, 0.3)
    P = dict(eyes="open", mouth="w", kick=math.sin(2 * math.pi * t / 2.5), tail=9 * math.sin(2 * math.pi * t / 5),
             tail_curl=6 * math.sin(2 * math.pi * t / 2.5 + 1), breath=math.sin(2 * math.pi * t / 2.5),
             head_rot=2 + 2.5 * math.sin(2 * math.pi * t / 10) - 8 * look, scarf_swing=3 * math.sin(2 * math.pi * t / 5 + 0.6),
             look=(-2 - 8 * look, 5 - 1 * look))
    if look > 0.7:
        P["mouth"] = "smile"
    if 3.0 <= t < 3.34:
        P["ear_r"] = 16 if t < 3.17 else 7
    yawn = env(t, 6.0, 7.5, 0.35)
    if yawn > 0.15:
        P["eyes"] = "squeeze" if yawn > 0.6 else "half"
        P["mouth"] = "yawn" if yawn > 0.6 else "open"
        P["head_rot"] += 7 * yawn
        P["head_dy"] = -10 * yawn
        P["ear_l"] = P["ear_r"] = 8 * yawn
        P["kick"] *= 1 - yawn
    return blink(P, t, (1.2, 5.3, 8.4, 8.75))


def draw_just_chatting(pen, t, cfg):
    C = COORDS["just_chatting"]
    cv = pen.cv
    A = C["avatar_circle"]
    cx, cy, r = A["cx"], A["cy"], A["r"]
    hx, hy, hw, hh = C["chat"]
    zones = [(cx - 410, 60, cx + 410, cy + 440), (hx - 70, 20, hx + hw + 70, hy + hh + 50)]
    jc_wall(pen, zones)
    # кружка и клубок на поручне между кругом и чатом
    mug(pen, 1040, JC_WAIN + 2, "mug", t=t, s=0.74)
    # заголовок над чатом
    lines = cfg.title.split("|")
    size = min(fit_size(ln, 350, 74) for ln in lines)
    for i, ln in enumerate(lines):
        letter(pen, ln, hx - 14 + (34 if i == 0 else 0), 132 + i * size * 1.6, size, key=f"title{i}", fill="accent",
               shadow=("line", 0.28), t=t, wave=2.5)
    # окно чата (бумага внутри — текст читается)
    fr = chat_frame(pen, hx, hy, hw, hh, "chat", band=22, paper=True, tab=False, r=18)
    tape(pen, "chat/tp", fr["right"] - 14, fr["bottom"] - 12, rot=-36)
    # Плюшка сидит на окне чата
    perch(pen, hx + hw - 100, fr["top"], 0.34, jc_kitten_params(t))
    # круглая рамка с ушками
    frame_round(pen, cx, cy, r, "ava", band=32)
    cv.ink(raster(W, H, fills=[spline(ellipse_pts(cx, cy, r - 3, r - 3, 0, 24), True)]), "rose", 0.5)
    for i, (dx, dy, s, rot) in enumerate(((-70, 30, 2.3, -16), (92, -74, 1.5, 12))):
        m = None
        # бумажные отпечатки лапок — заглушка, пока под рамкой нет вебки/аватара
        pad = [(-17, 4), (0, -6), (17, 4), (13, 20), (0, 24), (-13, 20)]
        M = affine(tx=cx + dx, ty=cy + dy, rot=rot, sx=s)
        polys = [boil(_xf(spline(pad, True), M), True, f"ph{i}", pen.drawing, pen.amp * 0.7)]
        for j, (ex, ey) in enumerate(((-21, -14), (-7, -25), (8, -25), (22, -14))):
            polys.append(boil(_xf(spline(ellipse_pts(ex, ey, 6.5, 8, ex, 7), True), M), True, f"ph{i}/{j}", pen.drawing,
                              pen.amp * 0.7))
        cv.paper(raster(W, H, fills=polys))
        del m
    # ник под кругом, «live now» рядом
    w_n, C["text_nick"] = nick_label(pen, cx - 318, cy + r - 2, cfg.username, h=84, tint=0.18)
    live_label(pen, cx + 44, cy + r + 8, t, h=76, tint=0.18)
    # клубок у стены
    wob = 6 * math.sin(2 * math.pi * t / 2.5)
    bx, by, br = 132, JC_WAIN - 46, 48
    thread = [(bx + br * 0.7, by + br * 0.7), (bx + 110, JC_WAIN - 8 + wob * 0.3), (bx + 190, JC_WAIN - 26 - wob),
              (bx + 270, JC_WAIN - 6), (bx + 330, JC_WAIN - 10)]
    yarn_ball(pen, bx, by, br, "yarn", thread=thread, roll=5 * math.sin(2 * math.pi * t / 5))
    # плашки на панели
    C["text_follower"] = plate(pen, hx - 22, JC_WAIN + 22, 330, 62, "pl_f", "heart", "follower")
    C["text_donation"] = plate(pen, hx + 320, JC_WAIN + 22, 330, 62, "pl_d", "coin", "donation")
    paw_trail(pen, "trail", 560, JC_WAIN + 56, n=5, step=80, s=0.6)


def _xf(p, m):
    return p @ m[:, :2].T + m[:, 2]


def jc_hole_alpha():
    A = COORDS["just_chatting"]["avatar_circle"]
    m = raster(W, H, fills=[spline(ellipse_pts(A["cx"], A["cy"], A["r"], A["r"], 0, 24), True)])
    a = np.ones((H, W), np.float32)
    a[m.y0:m.y0 + m.arr.shape[0], m.x0:m.x0 + m.arr.shape[1]] -= m.arr
    return np.clip(a * 255 + 0.5, 0, 255).astype(np.uint8)


# ---------------------------------------------------------------- 5–6. рамки вебки и чат (по размеру рамки)


def draw_webcam_16x9(pen, t, cfg):
    x, y, w, h = COORDS["webcam_16x9"]["opening"]
    frame_rect(pen, x, y, w, h, "cam", band=26)


def draw_webcam_4x3(pen, t, cfg):
    x, y, w, h = COORDS["webcam_4x3"]["opening"]
    frame_rect(pen, x, y, w, h, "cam43", band=26, tint=None, tapes=False)


def draw_webcam_round_ears(pen, t, cfg):
    c = COORDS["webcam_round_ears"]["opening_circle"]
    frame_round(pen, c["cx"], c["cy"], c["r"], "rnd_e", band=26)


def draw_webcam_round(pen, t, cfg):
    c = COORDS["webcam_round"]["opening_circle"]
    frame_round(pen, c["cx"], c["cy"], c["r"], "rnd", band=26, ears=False)
    tape(pen, "rnd/tp", c["cx"] - 176, c["cy"] - 176, rot=-45)


def draw_webcam_16x9_plushka(pen, t, cfg):
    C = COORDS["webcam_16x9_plushka"]
    x, y, w, h = C["opening"]
    fr = frame_rect(pen, x, y, w, h, "cam", band=26)
    perch(pen, x + w - 150, fr["top"], 0.3, perch_params(t))
    w_n, C["text_nick"] = nick_label(pen, x + 22, y + h - 4, cfg.username, h=72, tint=0.22)


def draw_webcam_4x3_plushka(pen, t, cfg):
    C = COORDS["webcam_4x3_plushka"]
    x, y, w, h = C["opening"]
    fr = frame_rect(pen, x, y, w, h, "cam43", band=26, tint=None, tapes=False)
    perch(pen, x + 150, fr["top"], 0.3, perch_params(t, base_look=(4, 6), glance=(-5, 3), glance_at=(2.6, 3.9),
                                                    blinks=(0.9, 4.3), rot0=3.0))
    w_n, C["text_nick"] = nick_label(pen, x + w - 250, y + h - 4, cfg.username, h=72, tint=0.22)


def draw_chat_box(pen, t, cfg, paper=False):
    x, y, w, h = COORDS["chat_box"]["opening"]
    fr = chat_frame(pen, x, y, w, h, "chat", band=18, paper=paper, hole=not paper, tab_h=66)
    tape(pen, "chat/tp", fr["right"] - 16, fr["bottom"] - 14, w=70, h=34, rot=-36)
    sw = 7 * math.sin(2 * math.pi * t / 5) + 3 * math.sin(2 * math.pi * t / 2.5 + 1)
    ax, ay = fr["right"] - 60, fr["top"] + 2
    # сердечко-заплатка на правом верхнем углу
    stitched_heart(pen, ax + 18, ay - 4, 56, key="chat/h", tint=0.25, rot=12 + sw * 0.3)


def draw_chat_box_paper(pen, t, cfg):
    draw_chat_box(pen, t, cfg, paper=True)


# ---------------------------------------------------------------- подложка-«игра» для превью (в набор не входит)

G = dict(sky=(86, 102, 132), far=(78, 93, 123), mid=(70, 84, 113), ground=(60, 73, 100), dark=(52, 63, 88),
         hud=(104, 120, 150), cam=(98, 110, 136), cam2=(74, 86, 112), txt=(126, 141, 168))


def _font(size):
    return ImageFont.truetype(FONT_HAND, size)


def stub_game(w=W, h=H, caption="your game"):
    """Серо-синяя «игра»: холмы, платформы, намёк на интерфейс. Нарисована примитивами, без чужих картинок."""
    im = Image.new("RGB", (w, h), G["sky"])
    d = ImageDraw.Draw(im)
    k = w / 1920.0

    def P(pts):
        return [(x * k, y * k) for x, y in pts]

    d.ellipse([1380 * k, 150 * k, 1500 * k, 270 * k], fill=G["far"])
    d.polygon(P([(0, 620), (220, 470), (420, 560), (700, 400), (980, 560), (1240, 450), (1560, 600), (1920, 480),
                 (1920, 1080), (0, 1080)]), fill=G["far"])
    d.polygon(P([(0, 760), (300, 640), (620, 730), (900, 650), (1300, 760), (1640, 680), (1920, 740), (1920, 1080),
                 (0, 1080)]), fill=G["mid"])
    d.rectangle([0, 860 * k, w, h], fill=G["ground"])
    for x0, y0, x1 in ((260, 700, 560), (700, 590, 940), (1060, 720, 1380), (420, 480, 620)):
        d.rounded_rectangle([x0 * k, y0 * k, x1 * k, (y0 + 34) * k], 8 * k, fill=G["dark"])
    # герой и пара «монеток»
    d.rounded_rectangle([790 * k, 510 * k, 840 * k, 590 * k], 14 * k, fill=G["hud"])
    d.ellipse([795 * k, 470 * k, 835 * k, 512 * k], fill=G["hud"])
    for cx_ in (330, 400, 470, 1150, 1220):
        cy_ = 650 if cx_ < 600 else 670
        d.ellipse([(cx_ - 13) * k, (cy_ - 13) * k, (cx_ + 13) * k, (cy_ + 13) * k], fill=G["txt"])
    # намёк на HUD
    d.rounded_rectangle([70 * k, 70 * k, 420 * k, 98 * k], 12 * k, fill=G["dark"])
    d.rounded_rectangle([74 * k, 74 * k, 330 * k, 94 * k], 10 * k, fill=G["hud"])
    d.rounded_rectangle([70 * k, 112 * k, 300 * k, 130 * k], 9 * k, fill=G["dark"])
    d.ellipse([70 * k, 760 * k, 230 * k, 920 * k], fill=G["dark"])
    d.ellipse([82 * k, 772 * k, 218 * k, 908 * k], fill=G["mid"])
    f = _font(int(84 * k))
    tw = d.textlength(caption, font=f)
    d.text(((w * 0.42 - tw / 2), 250 * k), caption, font=f, fill=G["txt"])
    return im


def stub_cam(im, box, circle=False, caption="cam"):
    d = ImageDraw.Draw(im)
    x, y, w, h = box
    layer = Image.new("RGB", im.size, G["cam"])
    ld = ImageDraw.Draw(layer)
    s = min(w, h)
    cx, cy = x + w / 2, y + h / 2
    ld.ellipse([cx - s * 0.17, cy - s * 0.30, cx + s * 0.17, cy + s * 0.04], fill=G["cam2"])
    ld.ellipse([cx - s * 0.36, cy + s * 0.10, cx + s * 0.36, cy + s * 0.95], fill=G["cam2"])
    f = _font(max(18, int(s * 0.13)))
    ld.text((x + s * 0.07, y + s * 0.04), caption, font=f, fill=G["txt"])
    mask = Image.new("L", im.size, 0)
    md = ImageDraw.Draw(mask)
    if circle:
        md.ellipse([x, y, x + w, y + h], fill=255)
    else:
        md.rectangle([x, y, x + w, y + h], fill=255)
    im.paste(layer, (0, 0), mask)
    del d
    return im


def stub_chat(im, box, light=False):
    """Строчки чата: цветная «имя»-плашка и серые полоски текста."""
    d = ImageDraw.Draw(im, "RGBA")
    x, y, w, h = box
    rng = np.random.default_rng(5)
    yy = y + h - 34
    names = ((216, 142, 147), (63, 135, 129), (201, 164, 135))
    i = 0
    while yy > y + 24:
        nw = int(rng.uniform(56, 110))
        lw_ = int(rng.uniform(0.3, 0.62) * w)
        col = names[i % 3]
        d.rounded_rectangle([x + 18, yy, x + 18 + nw, yy + 16], 8, fill=col + (255,))
        tc = (91, 58, 44, 150) if light else (230, 236, 246, 170)
        d.rounded_rectangle([x + 26 + nw, yy, min(x + w - 18, x + 26 + nw + lw_), yy + 16], 8, fill=tc)
        if i % 3 == 1:
            d.rounded_rectangle([x + 18, yy - 26, x + 18 + int(lw_ * 0.9), yy - 10], 8, fill=tc)
            yy -= 26
        yy -= 40
        i += 1
    return im


def stub_texts(size, items):
    """Прозрачный слой с образцами текста покупателя в плашках (только для превью)."""
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for box, text in items:
        if not box:
            continue
        x, y, w, h = box
        f = _font(int(h * 0.7))
        d.text((x + 2, y + h / 2), text, font=f, fill=(91, 58, 44, 255), anchor="lm")
    return im


# ---------------------------------------------------------------- реестр ассетов


class Asset:
    def __init__(self, name, draw, loop=5.0, lw=None, opaque=False, seed=4):
        self.name, self.draw_fn, self.loop, self.opaque, self.seed = name, draw, loop, opaque, seed
        self.size = COORDS[name]["canvas"]
        self.lw = lw or (LW if self.size == (W, H) else LW_S)
        self.n = int(round(loop * 12))


ASSETS = [
    Asset("layout_facecam", draw_facecam),
    Asset("layout_vtuber", draw_vtuber),
    Asset("only_screen_stitch", draw_only_stitch),
    Asset("only_screen_tape", draw_only_tape),
    Asset("only_screen_garland", draw_only_garland),
    Asset("only_screen_knit", draw_only_knit),
    Asset("just_chatting", draw_just_chatting, loop=10.0, opaque=True, seed=3),
    Asset("webcam_16x9", draw_webcam_16x9),
    Asset("webcam_4x3", draw_webcam_4x3),
    Asset("webcam_round_ears", draw_webcam_round_ears),
    Asset("webcam_round", draw_webcam_round),
    Asset("webcam_16x9_plushka", draw_webcam_16x9_plushka),
    Asset("webcam_4x3_plushka", draw_webcam_4x3_plushka),
    Asset("chat_box", draw_chat_box),
    Asset("chat_box_paper", draw_chat_box_paper),
]

_TEX = {}


def get_tex(size, pal, seed):
    k = (size, pal.name, seed if size != (W, H) else 4)
    if k not in _TEX:
        _TEX[k] = Textures(size[0], size[1], pal, seed=k[2], variants=3)
    return _TEX[k]


def make_draw(a: Asset, cfg, pal):
    tex = get_tex(a.size, pal, a.seed)
    hole = jc_hole_alpha() if a.name == "just_chatting" else None

    def draw(d):
        tex.use(d % 3)
        cv = Canvas(tex, opaque=a.opaque)
        pen = Pen(cv, d, a.lw, amp=a.lw * 0.225)
        a.draw_fn(pen, d / 12.0, cfg)
        if hole is not None:
            return np.dstack([cv.rgb8(), hole])
        return cv.rgba8()

    return draw


def make_stub(a: Asset):
    """Подложка превью и слой образцов текста для ассета."""
    C = COORDS[a.name]
    w, h = a.size
    top = None
    if a.size == (W, H) and a.name != "just_chatting":
        im = stub_game()
        if "webcam" in C:
            stub_cam(im, C["webcam"])
        if "chat" in C:
            stub_chat(im, C["chat"])
        if "avatar_zone" in C:
            x, y, zw, zh = C["avatar_zone"]
            d = ImageDraw.Draw(im)
            s = zh
            cx = x + zw / 2
            d.ellipse([cx - s * 0.2, y + s * 0.08, cx + s * 0.2, y + s * 0.48], fill=G["hud"])
            d.ellipse([cx - s * 0.4, y + s * 0.52, cx + s * 0.4, y + s * 1.5], fill=G["hud"])
            d.text((cx, y + s * 0.74), "avatar", font=_font(54), fill=G["dark"], anchor="mm")
        if C.get("text_follower"):
            top = stub_texts(a.size, [(C["text_follower"], "mittens"), (C["text_donation"], "yarn 5.00")])
    elif a.name == "just_chatting":
        im = Image.new("RGB", (w, h), G["sky"])
        stub_cam(im, C["avatar_circle"]["box"], circle=True, caption="")
        top = stub_texts(a.size, [(C["text_follower"], "mittens"), (C["text_donation"], "yarn 5.00")])
        stub_chat(top, C["chat"], light=True)
    else:
        im = Image.new("RGB", (w // 2 * 2, h // 2 * 2), (74, 90, 120))
        if "opening" in C and a.name.startswith("webcam"):
            stub_cam(im, C["opening"])
        elif "opening_circle" in C:
            stub_cam(im, C["opening_circle"]["box"], circle=True, caption="")
        elif a.name == "chat_box":
            stub_chat(im, C["opening"])
        elif a.name == "chat_box_paper":
            top = Image.new("RGBA", im.size, (0, 0, 0, 0))
            stub_chat(top, C["opening"], light=True)
    return im, top


def composite(rgba, bg, top=None):
    im = bg.convert("RGBA").copy()
    fr = Image.fromarray(rgba, "RGBA")
    im.alpha_composite(fr.crop((0, 0, im.size[0], im.size[1])))
    if top is not None:
        im.alpha_composite(top)
    return im.convert("RGB")


def preview(webm, out_mp4, bg_png, top_png=None):
    """Прозрачный webm на подложке-заглушке → mp4 (≤ 8 МБ)."""
    cmd = ["ffmpeg", "-v", "error", "-y", "-loop", "1", "-framerate", str(FPS), "-i", bg_png, "-c:v", "libvpx-vp9", "-i",
           webm]
    fc = "[0][1]overlay=shortest=1:format=auto"
    if top_png:
        cmd += ["-loop", "1", "-framerate", str(FPS), "-i", top_png]
        fc += "[a];[a][2]overlay=shortest=1:format=auto"
    dur = float(probe(webm)["format"]["duration"])
    cmd += ["-filter_complex", fc, "-t", f"{dur:.3f}", "-c:v", "libx264", "-crf", "22", "-maxrate", "5500k", "-bufsize",
            "11M", "-preset", "slow", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_mp4]
    subprocess.run(cmd, check=True)
    return out_mp4


def sheet(mp4, out_jpg, width):
    info = probe(mp4)
    dur = float(info["format"]["duration"])
    n = max(1, int(round(dur)))
    cols = 5 if n >= 5 else n
    rows = (n + cols - 1) // cols
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", mp4, "-vf",
                    f"select='not(mod(n\\,{FPS}))',scale={width}:-2,tile={cols}x{rows}:padding=6:color=0x3a2a22",
                    "-frames:v", "1", "-fps_mode", "passthrough", "-q:v", "2", out_jpg], check=True)


def render_dual(draw, n, path_alpha, path_opaque, bleed_color):
    """Одним проходом два файла: с альфой (yuva420p) и непрозрачный (yuv420p)."""
    first = draw(0)
    h, w, _ = first.shape

    def enc(path, pix_in, pix_out, extra):
        return subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", pix_in, "-s", f"{w}x{h}",
                                 "-framerate", "12", "-i", "-", "-vf", f"fps={FPS}", "-t", f"{n / 12:.4f}", "-c:v",
                                 "libvpx-vp9", "-b:v", "0", "-crf", "30", "-row-mt", "1", "-deadline", "good", "-cpu-used",
                                 "2", "-pix_fmt", pix_out, *extra, path], stdin=subprocess.PIPE)

    pa = enc(path_alpha, "rgba", "yuva420p", ["-auto-alt-ref", "0", "-metadata:s:v:0", "alpha_mode=1"])
    po = enc(path_opaque, "rgb24", "yuv420p", [])
    try:
        for d in range(n):
            fr = first if d == 0 else draw(d)
            po.stdin.write(np.ascontiguousarray(fr[..., :3]).tobytes())
            pa.stdin.write(np.ascontiguousarray(bleed(fr, bleed_color)).tobytes())
            if d % 10 == 0:
                print(f"   рисунок {d}/{n}", flush=True)
        for p in (pa, po):
            p.stdin.close()
            if p.wait() != 0:
                raise RuntimeError("ffmpeg упал")
    finally:
        for p in (pa, po):
            if p.poll() is None:
                p.kill()


def produce(a: Asset, cfg, pal, out):
    t0 = time.time()
    draw = make_draw(a, cfg, pal)
    paper = tuple(int(c * 255) for c in hexc(pal.paper))
    webm = os.path.join(out, a.name + ".webm")
    first = draw(0)
    save_png(first, os.path.join(out, a.name + ".png"))
    if a.name == "just_chatting":
        save_png(first[..., :3].copy(), os.path.join(out, a.name + "_opaque.png"))
        render_dual(draw, a.n, webm, os.path.join(out, a.name + "_opaque.webm"), paper)
    else:
        render_loop(draw, a.n, webm, alpha=True, bleed_color=paper)
    va = verify_alpha(webm)
    bg, top = make_stub(a)
    tmp = os.path.join(out, "_tmp")
    os.makedirs(tmp, exist_ok=True)
    bgp = os.path.join(tmp, a.name + "_bg.png")
    bg.save(bgp)
    tp = None
    if top is not None:
        tp = os.path.join(tmp, a.name + "_top.png")
        top.save(tp)
    mp4 = os.path.join(out, a.name + "_preview.mp4")
    preview(webm, mp4, bgp, tp)
    sheet(mp4, os.path.join(out, a.name + "_sheet.jpg"), 640 if a.size == (W, H) else 420)
    # кадр для листа-обзора
    composite(first, bg, top).save(os.path.join(tmp, a.name + "_still.jpg"), quality=92)
    print(f"{a.name}: {time.time() - t0:.0f} c, альфа {va}", flush=True)
    return va


def overview(out):
    """Лист-обзор группы: все ассеты мелко, с подписями."""
    tmp = os.path.join(out, "_tmp")
    names = [a.name for a in ASSETS if os.path.exists(os.path.join(tmp, a.name + "_still.jpg"))]
    big = [n for n in names if COORDS[n]["canvas"] == (W, H)]
    small = [n for n in names if n not in big]
    cw, ch, gap, cap = 620, 349, 26, 44
    cols = 3
    rows_b = (len(big) + cols - 1) // cols
    sh = 300
    Wd = cols * cw + (cols + 1) * gap
    Hd = 90 + rows_b * (ch + cap + gap) + 2 * (sh + cap + gap) + 20
    im = Image.new("RGB", (Wd, Hd), (243, 231, 211))
    d = ImageDraw.Draw(im)
    d.text((gap, 18), "plushka pack - layouts & frames", font=_font(52), fill=(91, 58, 44))
    for i, n in enumerate(big):
        x = gap + (i % cols) * (cw + gap)
        y = 90 + (i // cols) * (ch + cap + gap)
        t = Image.open(os.path.join(tmp, n + "_still.jpg")).resize((cw, ch), Image.LANCZOS)
        im.paste(t, (x, y))
        d.text((x + 4, y + ch + 2), n, font=_font(34), fill=(91, 58, 44))
    y0 = 90 + rows_b * (ch + cap + gap)
    x = gap
    for n in small:
        t = Image.open(os.path.join(tmp, n + "_still.jpg"))
        k = min(sh / t.size[1], 1.0)
        t = t.resize((int(t.size[0] * k), int(t.size[1] * k)), Image.LANCZOS)
        if x + t.size[0] + gap > Wd:
            x = gap
            y0 += sh + cap + gap
        im.paste(t, (x, y0))
        d.text((x + 2, y0 + sh + 2), n, font=_font(30), fill=(91, 58, 44))
        x += max(t.size[0], int(d.textlength(n, font=_font(30)))) + gap
    im = im.crop((0, 0, Wd, y0 + sh + cap + gap))
    p = os.path.join(out, "layouts_overview.jpg")
    im.save(p, quality=90)
    print("saved", p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--palette", default="cream_rose")
    ap.add_argument("--username", default="@username")
    ap.add_argument("--title", default="just|chatting")
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--only", default="")
    ap.add_argument("--test", default="", help="номера рисунков через запятую: сохранить кадры на подложке в _test/")
    ap.add_argument("--overview", action="store_true")
    cfg = ap.parse_args()
    pal = PALETTES[cfg.palette]
    os.makedirs(cfg.out, exist_ok=True)
    todo = [a for a in ASSETS if not cfg.only or a.name in cfg.only.split(",")]
    if cfg.overview:
        overview(cfg.out)
        return
    if cfg.test:
        td = os.path.join(cfg.out, "_test")
        os.makedirs(td, exist_ok=True)
        for a in todo:
            draw = make_draw(a, cfg, pal)
            for d in [int(x) for x in cfg.test.split(",")]:
                t0 = time.time()
                fr = draw(d)
                bg, top = make_stub(a)
                composite(fr, bg, top).save(os.path.join(td, f"{a.name}_{d:03d}.jpg"), quality=92)
                print(a.name, d, f"{time.time() - t0:.1f} c", flush=True)
        return
    for a in todo:
        produce(a, cfg, pal, cfg.out)
    cj = os.path.join(cfg.out, "layouts_coords.json")
    old = {}
    if os.path.exists(cj):
        with open(cj, encoding="utf-8") as f:
            old = json.load(f)
    for a in todo:
        old[a.name] = COORDS[a.name]
    with open(cj, "w", encoding="utf-8") as f:
        json.dump(old, f, ensure_ascii=False, indent=1)
    overview(cfg.out)


if __name__ == "__main__":
    main()
