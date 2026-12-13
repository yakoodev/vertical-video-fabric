"""Набор «котёнок», шаг 2, группа «панели и баннеры»: статичные PNG для страницы канала.

Что делает (всё — в D:/vvf-offload/overlay_packs/kitten/pack/panels/):
  panels    — 20 панелей Twitch 320×100 со своим значком + 3 пустых + 2 разделителя
  avatar    — аватарка 800×800 (квадрат под обрезку площадкой + круглая с альфой), --anim — петля 2.5 с
  banners   — баннер Twitch 1200×480 и YouTube 2560×1440 (важное в зоне 1546×423), с ником и пустые
  offline   — офлайн-картинка канала 1920×1080
  schedule  — шаблон расписания 1920×1080 (пустой + пример заполнения)
  kit       — «лист» деталей по отдельности: ярлыки, полосы, кнопки, значки в четырёх слотах цвета
  overview  — лист-обзор группы panels_overview.jpg
  recolor   — проверка перекраски (три ассета в oat_lilac и milk_sage)

    .venv/Scripts/python.exe tools/overlay_packs/kitten/panels.py all [--palette cream_rose] [--nick @username]

Общие модули не меняются: свои значки и варианты плашек с выбором краски лежат здесь.
"""
from __future__ import annotations

import argparse
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riso import (PALETTES, Canvas, Mask, Pen, Textures, affine, boil, draw_text, ellipse_pts, hexc,  # noqa: E402
                  key_seed, raster, spline, text_mask)
from kitten import kitten  # noqa: E402
from lettering import fit_size, letter, measure  # noqa: E402
import kit  # noqa: E402
from kit import (FONT_HAND, HEART, fish, frame_rect, hand_rect, mug, paw_button, paw_print, pompom,  # noqa: E402
                 snowflake, stitched_heart, stitches, tape, yarn_ball)
from export import contact_sheet, render_loop, save_png  # noqa: E402

OUT = "D:/vvf-offload/overlay_packs/kitten/pack/panels"
LW_S = 4.2      # мелкие ассеты
LW = 4.6        # сцены 1920×1080


def studio(W, H, pal, opaque=False, lw=LW_S, seed=3, d=0, tex=None):
    tex = tex or Textures(W, H, pal, seed=seed)
    cv = Canvas(tex, opaque=opaque)
    return cv, Pen(cv, d, lw, amp=lw * 0.23)


def _sc(pts, k):
    return [(p[0] * k, p[1] * k) + tuple(p[2:]) for p in pts]


# ---------------------------------------------------------------- свои значки (не логотипы)

P_ICONS = ["rules", "megaphone", "tshirt", "faq", "monitor", "keycap", "catface", "hearts", "headphones", "gamepad"]


def p_icon(pen, name, cx, cy, s=54, key=None):
    """Значок в квадрате s×s. Имена: P_ICONS + всё из kit.ICONS + 'paw' 'yarn' 'fish' 'mug'."""
    key = key or f"pi/{name}/{int(cx)}/{int(cy)}"
    k = s / 2.0
    m = affine(tx=cx, ty=cy)

    def P(pts):
        return _sc(pts, k)

    if name == "rules":            # листок со списком и галочками
        sheet = [(-0.66, -0.9, "c"), (0.36, -0.92, "c"), (0.7, -0.56, "c"), (0.68, 0.9, "c"), (-0.68, 0.88, "c")]
        pen.part(key, outline=P(sheet), m=m, fill_ink="rose", fill_tint=0.3,
                 lines=[(P([(0.36, -0.92), (0.38, -0.56, "c"), (0.7, -0.56)]), False)])
        for i, y in enumerate((-0.3, 0.14, 0.56)):
            pen.stroke(f"{key}/c{i}", P([(-0.46, y - 0.04), (-0.34, y + 0.1, "c"), (-0.14, y - 0.18)]), m=m, ink="rose",
                       lw=pen.lw * 1.1)
            pen.stroke(f"{key}/l{i}", P([(0.04, y), (0.42, y - 0.02)]), m=m)
    elif name == "megaphone":      # рупор — «короткие новости»
        pen.part(key + "/h", outline=P([(-0.52, 0.2, "c"), (-0.2, 0.22, "c"), (-0.1, 0.84, "c"), (-0.4, 0.86, "c")]), m=m)
        horn = [(-0.86, -0.3, "c"), (-0.3, -0.34), (0.5, -0.84, "c"), (0.56, 0.72, "c"), (-0.3, 0.26), (-0.86, 0.22, "c")]
        pen.part(key, outline=P(horn), m=m, fill_ink="rose", lines=[(P([(-0.3, -0.34), (-0.28, 0.26)]), False)])
        for i, (a, b) in enumerate((((0.78, -0.42), (0.96, -0.6)), ((0.82, -0.06), (1.04, -0.08)),
                                    ((0.78, 0.3), (0.96, 0.46)))):
            pen.stroke(f"{key}/s{i}", P([a, b]), m=m)
    elif name == "tshirt":
        sh = [(-0.36, -0.82), (-0.96, -0.42, "c"), (-0.72, 0.0, "c"), (-0.5, -0.16, "c"), (-0.52, 0.86, "c"),
              (0.52, 0.88, "c"), (0.5, -0.16, "c"), (0.72, 0.0, "c"), (0.96, -0.42, "c"), (0.36, -0.82), (0, -0.56)]
        pen.part(key, outline=P(sh), m=m, fill_ink="rose", fill_tint=0.3)
        pen.part(key + "/h", outline=_sc(HEART, k * 0.26), m=affine(tx=cx, ty=cy + 0.2 * k), fill_ink="rose")
    elif name == "faq":            # реплика с вопросом
        b = [(-0.9, -0.5), (-0.6, -0.84), (0.6, -0.84), (0.9, -0.5), (0.9, 0.14), (0.6, 0.44), (0.1, 0.46, "c"),
             (0.52, 0.92, "c"), (-0.22, 0.46, "c"), (-0.66, 0.42), (-0.9, 0.14)]
        pen.part(key, outline=P(b), m=m, fill_ink="rose", fill_tint=0.3)
        letter(pen, "?", cx, cy + 0.2 * k, 0.56 * k, style="pen", key=key + "/q", anchor="c", lw=pen.lw * 1.15)
    elif name == "monitor":
        pen.part(key + "/b", outline=P([(-0.5, 0.9, "c"), (-0.3, 0.72), (0.3, 0.72), (0.5, 0.9, "c")]), m=m,
                 fill_ink="rose")
        pen.stroke(key + "/n", P([(0, 0.44), (0.01, 0.72)]), m=m)
        pen.part(key, outline=hand_rect(-0.94 * k, -0.84 * k, 0.94 * k, 0.46 * k, 1.2, 8, r=0.16 * k), m=m,
                 fill_ink="rose", fill_tint=0.5)
        pen.stroke(key + "/z", P([(-0.4, -0.42), (0.0, -0.44, "c"), (-0.38, 0.06, "c"), (0.06, 0.04)]), m=m)
        pen.blot(key + "/d", ellipse_pts(0.5 * k, -0.18 * k, 0.1 * k + 1.5, 0.1 * k + 1.5, 0, 6), "line", m=m,
                 solid_line=True)
    elif name == "keycap":         # клавиша с «!» — команды чата
        pen.part(key + "/o", outline=hand_rect(-0.9 * k, -0.78 * k, 0.9 * k, 0.9 * k, 1.2, 6, r=0.24 * k), m=m,
                 fill_ink="rose", fill_tint=0.3)
        pen.part(key, outline=hand_rect(-0.64 * k, -0.7 * k, 0.64 * k, 0.5 * k, 1.0, 9, r=0.18 * k), m=m, fill_ink="rose")
        letter(pen, "!", cx, cy + 0.26 * k, 0.5 * k, style="pen", key=key + "/q", anchor="c", lw=pen.lw * 1.15)
    elif name == "catface":        # мордочка с пятном и зазубриной — эмоуты
        hd = [(-0.86, -0.3), (-0.78, -0.92, "c"), (-0.4, -0.62), (0, -0.7), (0.4, -0.62), (0.8, -0.94, "c"),
              (0.82, -0.66), (0.72, -0.6, "c"), (0.86, -0.5, "c"), (0.88, -0.3), (0.94, 0.2), (0.6, 0.7), (0, 0.84),
              (-0.6, 0.7), (-0.94, 0.2)]
        patch = [(0.2, -0.64), (0.76, -0.86), (0.9, -0.2), (0.74, 0.14), (0.4, 0.16), (0.2, -0.2)]
        pen.part(key, outline=P(hd), m=m, extra_fills=[(P(patch), "rose", None)])
        for i, sx_ in enumerate((-0.4, 0.4)):
            pen.blot(f"{key}/e{i}", ellipse_pts(sx_ * k, 0.06 * k, 0.1 * k + 1.6, 0.13 * k + 1.6, 0, 7), "line", m=m,
                     solid_line=True)
        pen.stroke(key + "/m", P([(-0.16, 0.36), (-0.06, 0.46), (0, 0.36, "c"), (0.06, 0.46), (0.16, 0.36)]), m=m,
                   lw=pen.lw * 0.85)
    elif name == "hearts":         # два сердечка внахлёст — партнёры
        pen.part(key + "/a", outline=_sc(HEART, k * 0.6), m=affine(tx=cx + 0.36 * k, ty=cy - 0.22 * k, rot=14),
                 fill_ink="rose", fill_tint=0.35)
        pen.part(key + "/b", outline=_sc(HEART, k * 0.68), m=affine(tx=cx - 0.26 * k, ty=cy + 0.2 * k, rot=-10),
                 fill_ink="rose")
    elif name == "headphones":
        arc = [(-0.74, 0.3), (-0.76, -0.3), (-0.4, -0.8), (0, -0.9), (0.4, -0.8), (0.76, -0.3), (0.74, 0.3)]
        pen.stroke(key + "/arc", P(arc), m=m)
        for i, sx_ in enumerate((-1, 1)):
            cup = hand_rect(sx_ * 0.74 * k - 0.22 * k, 0.04 * k, sx_ * 0.74 * k + 0.22 * k, 0.86 * k, 1.0, 11 + i,
                            r=0.2 * k)
            pen.part(f"{key}/c{i}", outline=cup, m=m, fill_ink="rose")
    elif name == "gamepad":
        body = [(-0.92, 0.1), (-0.78, -0.46), (-0.34, -0.58), (0.34, -0.58), (0.78, -0.46), (0.92, 0.1), (0.88, 0.6),
                (0.56, 0.64), (0.32, 0.26), (-0.32, 0.26), (-0.56, 0.64), (-0.88, 0.6)]
        pen.part(key, outline=P(body), m=m, fill_ink="rose", fill_tint=0.3)
        pen.stroke(key + "/h", P([(-0.62, -0.14), (-0.3, -0.14)]), m=m)
        pen.stroke(key + "/v", P([(-0.46, -0.3), (-0.46, 0.02)]), m=m)
        for i, (dx, dy) in enumerate(((0.34, -0.06), (0.6, -0.26))):
            pen.blot(f"{key}/d{i}", ellipse_pts(dx * k, dy * k, 0.11 * k + 1.5, 0.11 * k + 1.5, 0, 7), "rose", m=m)
    elif name == "mug":
        s_ = s / 132.0
        mug(pen, cx - 18 * s_, cy + 56 * s_, key, s=s_)
    else:
        kit._deco(pen, key, name, cx, cy, s)


# ---------------------------------------------------------------- панели Twitch

PANELS = [  # (файл, надпись, значок, скотч)
    ("about_me", "about me", "paw", True), ("schedule", "schedule", "clock", False), ("rules", "rules", "rules", False),
    ("donate", "donate", "coin", True), ("socials", "socials", "heart", False), ("discord", "discord", "bubble", False),
    ("youtube", "youtube", "play", False), ("tiktok", "tiktok", "note", True), ("instagram", "instagram", "camera", False),
    ("x", "x", "megaphone", False), ("merch", "merch", "tshirt", True), ("faq", "faq", "faq", False),
    ("specs", "specs", "monitor", False), ("commands", "commands", "keycap", False), ("support", "support", "mug", True),
    ("emotes", "emotes", "catface", False), ("partners", "partners", "hearts", False),
    ("contact", "contact", "mail", False), ("setup", "setup", "headphones", True), ("games", "games", "gamepad", False),
]


def _lappet(pen, key, x, y, w, h, ink="rose", tint=0.2, stitch_ink=None):
    out = hand_rect(x + 5, y + 5, x + w - 5, y + h - 5, 1.8, key_seed(key) % 971, r=min(18, h * 0.2))
    pen.part(key, outline=out, fill_ink=ink, fill_tint=tint)
    ins = hand_rect(x + 15, y + 15, x + w - 15, y + h - 15, 1.2, key_seed(key) % 967 + 1, r=min(12, h * 0.14))
    stitches(pen, key + "/st", ins, True, dash=12, gap=9,
             ink=stitch_ink or ("rose" if (ink is None or tint is not None) else "paper"))


def tw_panel(pen, x, y, text, key, icon_name, w=320, h=100, tape_on=False):
    """Панель 320×h, надпись жирной линией (пухлые буквы на 320 px выходят мельче 46 px и не читаются).
    h < 130 — значок слева, слово справа; выше — значок сверху, слово под ним."""
    _lappet(pen, key, x, y, w, h)
    if h < 130:
        ih = 46
        p_icon(pen, icon_name, x + 30 + ih / 2, y + h / 2 + 1, ih, key + "/i")
        tx0 = x + 44 + ih
        avail = x + w - 30 - tx0
        size = fit_size(text, avail, 29.0, "pen")
        tw = measure(text, size, "pen")
        letter(pen, text, tx0 + (avail - tw) / 2, y + h / 2 + size * 0.52, size, style="pen", key=key + "/t",
               lw=pen.lw * 1.25)
    else:
        ih = 58
        p_icon(pen, icon_name, x + w / 2, y + 24 + ih / 2, ih, key + "/i")
        size = fit_size(text, w - 76, 34.0, "pen")
        letter(pen, text, x + w / 2, y + h - 34, size, style="pen", key=key + "/t", anchor="c", lw=pen.lw * 1.3)
    if tape_on:
        tape(pen, key + "/tape", x + w - 36, y + 15, w=44, h=20, rot=30)


def blank_panel(pen, kind, w=320, h=100):
    """Три пустые панели: только оформление, середина свободна под текст покупателя."""
    if kind == 1:      # лоскут с растром и скотчем
        _lappet(pen, "bl1", 0, 0, w, h)
        tape(pen, "bl1/t1", 30, 11, w=50, h=22, rot=-24)
        tape(pen, "bl1/t2", w - 30, h - 11, w=50, h=22, rot=-22)
    elif kind == 2:    # бумажный лист, клубок в углу, нитка вдоль низа
        _lappet(pen, "bl2", 0, 0, w, h, ink=None, tint=None)
        th = [(w - 62, h - 30), (w - 110, h - 22), (w - 180, h - 29), (w - 250, h - 23), (34, h - 27), (26, h - 40)]
        yarn_ball(pen, w - 44, h - 42, 22, "bl2/y", thread=th)
    else:              # плотный розовый, бумажный стежок, лапки в углу
        _lappet(pen, "bl3", 0, 0, w, h, tint=None)
        for i in range(3):
            c = (w - 96 + i * 30, h - 34 - (9 if i % 2 else 0))
            pm = affine(tx=c[0], ty=c[1], rot=70 + i * 6, sx=0.4)
            pad = [(-17, 4), (0, -6), (17, 4), (13, 20), (0, 24), (-13, 20)]
            polys = [boil(np.asarray(spline(pad, True)) @ pm[:, :2].T + pm[:, 2], True, f"bl3/p{i}", 0, 0.5)]
            for dx, dy in ((-21, -14), (-7, -25), (8, -25), (22, -14)):
                polys.append(np.asarray(spline(ellipse_pts(dx, dy, 6.5, 8, dx, 7), True)) @ pm[:, :2].T + pm[:, 2])
            pen.cv.paper(raster(pen.cv.W, pen.cv.H, fills=polys))


def divider(pen, kind, w=320, h=48):
    """Разделители. Только роза и акцент — читаются и на светлой, и на тёмной странице Twitch."""
    y = h / 2
    if kind == 1:      # нитка пряжи с клубком
        th = [(w - 40, y + 6), (w - 80, y + 10), (w - 140, y - 4), (w - 200, y + 8), (w - 262, y - 3), (10, y + 4)]
        yarn_ball(pen, w - 28, y, 20, "dv1/y", thread=th)
    else:              # стежок с сердечком-заплаткой посередине
        for i, (a, b) in enumerate(((12, w / 2 - 32), (w / 2 + 32, w - 12))):
            stitches(pen, f"dv2/s{i}", [(a, y + 1), ((a + b) / 2, y - 1), (b, y + 1)], False, dash=13, gap=9, ink="rose",
                     lw=pen.lw)
        stitched_heart(pen, w / 2, y, 38, "dv2/h", cross=False)


def make_panels(pal, out, sfx=""):
    files = []
    for name, text, ic, tp in PANELS:
        for h, tall in ((100, ""), (160, "_tall")):
            cv, pen = studio(320, h, pal, seed=key_seed(name) % 50)
            tw_panel(pen, 0, 0, text, "p_" + name, ic, h=h, tape_on=tp)
            fn = f"{out}/panel_{name}{tall}{sfx}.png"
            save_png(cv.rgba8(), fn)
            files.append(fn)
    for k, h in ((1, 100), (2, 160), (3, 100)):
        cv, pen = studio(320, h, pal, seed=20 + k)
        blank_panel(pen, k, h=h)
        fn = f"{out}/panel_blank_{k}{sfx}.png"
        save_png(cv.rgba8(), fn)
        files.append(fn)
    for k in (1, 2):
        cv, pen = studio(320, 48, pal, seed=30 + k)
        divider(pen, k)
        fn = f"{out}/divider_{k}{sfx}.png"
        save_png(cv.rgba8(), fn)
        files.append(fn)
    return files


# ---------------------------------------------------------------- общие куски сцен


def wall_crosses(pen, W, H, avoid=(), step=96, y1=None, s=7.0):
    """Редкие крестики-вышивка розовой краской (полудроп). avoid — прямоугольники без крестиков."""
    strokes = []
    rng = np.random.default_rng(9)
    for row, y in enumerate(range(int(step * 0.42), int(y1 or H), step)):
        for col, x in enumerate(range(int(step * 0.42) + (step // 2 if row % 2 else 0), W, step)):
            if any(a[0] < x < a[2] and a[1] < y < a[3] for a in avoid):
                continue
            ss = s + rng.uniform(-1, 1.5)
            a = rng.uniform(-12, 12)
            for k, ang in enumerate((45 + a, -45 + a)):
                dx, dy = ss * math.cos(math.radians(ang)), ss * math.sin(math.radians(ang))
                strokes.append((boil(spline([(x - dx, y - dy), (x + dx, y + dy)], False), False, f"x{row}/{col}/{k}",
                                     pen.drawing, pen.amp * 0.6), False))
    pen.cv.ink(raster(W, H, strokes=strokes, lw=pen.lw * 0.8), "rose")


def garland(pen, x0, y0, x1, y1, sag, items, k=1.0, key="garl"):
    """Нитка пряжи с фетровыми фигурками. items — [(u 0..1, 'heart'|'heart2'|'fish'|'flake')]."""
    def pt(u):
        return (x0 + (x1 - x0) * u, y0 + (y1 - y0) * u + sag * 4 * u * (1 - u))

    pen.stroke(key + "/str", [pt(i / 24) for i in range(25)], ink="accent", lw=pen.lw * 0.9)
    for i, (u, kind) in enumerate(items):
        ax, ay = pt(u)
        sw = 5.0 * math.sin(i * 1.3) + 2.0 * math.sin(i * 2.1)
        drop = (24 + (i % 2) * 10) * k
        a = math.radians(sw)
        cx, cy = ax + math.sin(a) * (drop + 34 * k), ay + math.cos(a) * (drop + 34 * k)
        pen.stroke(f"{key}/s{i}", [(ax, ay), (ax + math.sin(a) * drop, ay + math.cos(a) * drop)])
        if kind == "heart":
            stitched_heart(pen, cx, cy, 70 * k, key=f"{key}/{i}", rot=-sw)
        elif kind == "heart2":
            stitched_heart(pen, cx, cy, 62 * k, key=f"{key}/{i}", rot=-sw, tint=0.4, cross=False)
        elif kind == "fish":
            fish(pen, cx, cy + 4 * k, 0.82 * k, key=f"{key}/{i}", rot=90 - sw)
        else:
            pen.part(f"{key}/{i}", outline=ellipse_pts(cx, cy, 36 * k, 35 * k, 0, 12), fill_ink="rose", fill_tint=0.3)
            snowflake(pen, cx, cy, 44 * k, key=f"{key}/{i}/f", rot=-sw, ink="line")


def nick_label(pen, x, y, nick, key, h=120, min_w=300):
    """Билетик под ник. nick='' — пустой (покупатель впишет сам), ширина min_w."""
    if nick:
        return kit.label(pen, x, y, nick, key, h=h, font=True, min_w=min_w)
    return kit.label(pen, x, y, " ", key, h=h, w=min_w)


def wainscot(pen, W, H, y, tint=0.30):
    p = [(-10, y, "c"), (W + 10, y, "c"), (W + 10, H + 10, "c"), (-10, H + 10, "c")]
    pen.part("wainscot", outline=p, fill_ink="rose", fill_tint=tint, knock=False,
             lines=[([(-10, y + 3 * pen.lw), (W / 2, y + 3.5 * pen.lw), (W + 10, y + 2.8 * pen.lw)], False)])


def shelf(pen, x0, x1, y, key="shelf", th=None):
    """Полка: доска с торцом и двумя кронштейнами."""
    th = th or pen.lw * 5
    for i, bx in enumerate((x0 + (x1 - x0) * 0.16, x0 + (x1 - x0) * 0.84)):
        pen.part(f"{key}/br{i}", outline=[(bx - th * 0.5, y + th, "c"), (bx + th * 0.5, y + th, "c"),
                                          (bx + th * 0.3, y + th * 2.6), (bx - th * 0.3, y + th * 2.6)],
                 fill_ink="rose", fill_tint=0.7)
    pen.part(key, outline=[(x0, y, "c"), ((x0 + x1) / 2, y - 1), (x1, y + 1, "c"), (x1 - 2, y + th, "c"),
                           ((x0 + x1) / 2, y + th + 1), (x0 + 2, y + th, "c")], fill_ink="rose", fill_tint=0.3)


# ---------------------------------------------------------------- аватарка


def avatar_draw(pal, d=0, round_=False, size=800, tex=None, lw=10.0):
    """Плюшка крупно: голова на весь круг, шарф внизу, за ней — вечернее окно со снегом."""
    cv, pen = studio(size, size, pal, opaque=not round_, lw=lw, seed=13, d=d, tex=tex)
    k = size / 800.0
    c = size / 2
    full = np.array([(0, 0), (size, 0), (size, size), (0, size)], np.float32)
    if round_:
        cv.paper(raster(size, size, fills=[full]))
    cv.ink(raster(size, size, fills=[full]), "rose", tint=0.56)
    rng = np.random.default_rng(5)
    flakes = []
    for i in range(26):
        a, r = rng.uniform(0, 6.28), rng.uniform(250, 400) * k
        fx, fy = c + r * math.cos(a), c + r * math.sin(a) * 0.95 - 30 * k
        if fy > 560 * k:
            continue
        rr = rng.uniform(7, 13) * k
        flakes.append(spline(ellipse_pts(fx, fy, rr * 1.1, rr, i * 30, 7), True, 1.0))
    cv.paper(raster(size, size, fills=flakes))
    t = d / 12.0
    P = dict(eyes="open", mouth="smile", head_rot=-5, look=(3, 2), ear_r=3, breath=math.sin(2 * math.pi * t / 2.5),
             blush=0.7)
    if d in (13, 16):
        P["eyes"] = "half"
    elif d in (14, 15):
        P["eyes"] = "closed"
    if d in (22, 23):
        P["ear_l"] = -9
    s = 1.06 * k
    if round_:
        ring = [(c + (c - lw) * math.cos(a), c + (c - lw) * math.sin(a)) for a in np.linspace(0, 6.283, 28)[:-1]]
        ys, xs = np.mgrid[0:size, 0:size].astype(np.float32)
        outside = np.clip(np.hypot(xs - c + 0.5, ys - c + 0.5) - (c - lw) + 0.5, 0, 1)
    kitten(pen, affine(sx=s, tx=c - 508 * s, ty=412 * k - 402 * s), "sit", P)
    if round_:
        cv.erase(Mask(outside, 0, 0))
        pen.part("ring", outline=ring, knock=False)
    return cv


def make_avatar(pal, out, sfx="", anim=False):
    files = []
    for round_, nm in ((False, "avatar"), (True, "avatar_round")):
        cv = avatar_draw(pal, round_=round_)
        fn = f"{out}/{nm}{sfx}.png"
        save_png(cv.rgba8() if round_ else cv.rgb8(), fn)
        files.append(fn)
    # проверка читаемости: как это выглядит в кружке 70 / 50 / 28 px на тёмной и светлой странице
    im = Image.open(f"{out}/avatar_round{sfx}.png")
    chk = Image.new("RGB", (560, 150), (24, 24, 27))
    ImageDraw.Draw(chk).rectangle((280, 0, 560, 150), fill=(247, 247, 248))
    for j in (0, 1):
        x = 20 + j * 280
        for sz in (70, 50, 28):
            chk.paste(im.resize((sz, sz), Image.LANCZOS), (x, 75 - sz // 2), im.resize((sz, sz), Image.LANCZOS))
            x += sz + 24
    chk = chk.resize((1120, 300), Image.NEAREST)
    chk.save(f"{out}/avatar_check_70px{sfx}.png")
    if anim:
        tex = Textures(800, 800, pal, seed=13, variants=3)

        def draw(d):
            tex.use(d % 3)
            return avatar_draw(pal, d=d, tex=tex).rgb8()

        webm = f"{out}/avatar_anim{sfx}.webm"
        render_loop(draw, 30, webm, alpha=False)
        render_loop(draw, 30, f"{out}/avatar_anim{sfx}_preview.mp4", alpha=False)
        contact_sheet(webm, f"{out}/avatar_anim{sfx}_sheet.jpg", every_s=0.5, cols=5, width=320)
        files.append(webm)
    return files


# ---------------------------------------------------------------- баннеры


def banner_core(pen, x0, y0, x1, y1, nick, tagline, key="bn"):
    """Содержимое баннера в прямоугольнике: слева подводка и билетик с ником, справа Плюшка на полке."""
    h = y1 - y0
    u = h / 423.0
    # полка и котёнок
    sy = y1 - 56 * u
    sx0, sx1 = x1 - 610 * u, x1 - 30 * u
    shelf(pen, sx0, sx1, sy, key + "/shelf")
    ks = (sy - y0 - 4 * u) / 800.0
    kx = (sx0 + sx1) / 2 + 10 * u
    mug(pen, sx0 + 96 * u, sy + 1, key + "/mug", s=0.62 * u)
    th = [(sx1 - 96 * u, sy - 10 * u), (sx1 - 60 * u, sy + 30 * u), (sx1 - 78 * u, sy + 74 * u),
          (sx1 - 52 * u, sy + 108 * u)]
    yarn_ball(pen, sx1 - 76 * u, sy - 38 * u, 40 * u, key + "/yarn", thread=th)
    kitten(pen, affine(sx=ks, tx=kx - 512 * ks, ty=sy + 2 - 946 * ks), "wave",
           dict(eyes="open", mouth="smile", head_rot=6, look=(-5, 1), tail=8, ear_l=-5), key=key + "/k")
    # текст
    lh = 132 * u
    ty = y0 + h * 0.5 - lh * 0.34 + 14 * u
    tx = x0 + 44 * u
    letter(pen, tagline, tx + 118 * u, ty - 20 * u, fit_size(tagline, sx0 - tx - 150 * u, 30 * u, "pen"), style="pen",
           key=key + "/tag", lw=pen.lw * 1.08)
    w, _ = nick_label(pen, tx, ty, nick, key + "/nick", h=lh, min_w=520 * u)
    for i in range(4):
        paw_print(pen, f"{key}/pp{i}", tx + 46 * u + i * 58 * u, ty + lh + 44 * u + (12 * u if i % 2 else 0),
                  (0.66 - i * 0.05) * u, rot=78 + (i % 2) * 14)


def banner_twitch(pal, nick, tagline):
    W, H = 1200, 480
    cv, pen = studio(W, H, pal, opaque=True, lw=LW_S, seed=41)
    wall_crosses(pen, W, H, avoid=[(40, 150, 640, 400), (560, 0, 1200, 480)], step=80, s=6)
    garland(pen, -20, 34, 600, 52, 26, [(0.1, "heart"), (0.3, "fish"), (0.5, "flake"), (0.7, "heart2"), (0.9, "fish")],
            k=0.62)
    banner_core(pen, 20, 44, 1180, 470, nick, tagline)
    return cv


YT_SAFE = (507, 508, 2053, 931)       # 1546×423 по центру 2560×1440


def banner_youtube(pal, nick, tagline):
    W, H = 2560, 1440
    cv, pen = studio(W, H, pal, opaque=True, lw=6.0, seed=43)
    x0, y0, x1, y1 = YT_SAFE
    FL = 1190
    wall_crosses(pen, W, H, avoid=[(x0 - 30, y0 - 10, x1 + 30, y1 + 60), (20, 520, 350, 960), (2200, 470, 2540, 900)],
                 step=128, y1=FL - 30, s=9)
    wainscot(pen, W, H, FL)
    garland(pen, -30, 110, W + 30, 130, 78,
            [(0.05, "heart"), (0.15, "fish"), (0.25, "flake"), (0.35, "heart2"), (0.45, "fish"), (0.55, "heart"),
             (0.65, "flake"), (0.75, "fish"), (0.85, "heart2"), (0.95, "heart")], k=1.3)
    # картинки на стене — только для телевизора (вне безопасной зоны)
    frame_rect(pen, 84, 590, 204, 270, "pic1", band=26, hole=False, tapes=False)
    fish(pen, 184, 726, 1.5, "pic1/f", rot=-14)
    frame_rect(pen, 2262, 550, 204, 270, "pic2", band=26, hole=False, tint=None, tapes=False)
    stitched_heart(pen, 2364, 688, 136, "pic2/h")
    # пол: клубок с ниткой, рыбка-игрушка
    th = [(420, 1330), (560, 1362), (760, 1316), (960, 1350), (1180, 1318), (1380, 1346)]
    yarn_ball(pen, 350, 1296, 72, "fl/yarn", thread=th)
    fish(pen, 2080, 1330, 1.9, "fl/fish", rot=-8)
    for i in range(5):
        paw_print(pen, f"fl/pp{i}", 1500 + i * 96, 1320 + (22 if i % 2 else 0), 1.0, rot=80 + (i % 2) * 14, ink="rose",
                  tint=None)
    banner_core(pen, x0, y0, x1, y1, nick, tagline, key="yt")
    return cv


def yt_safe_preview(png, out_jpg):
    """Превью с пунктиром безопасной зоны и полос «десктоп» / «планшет»."""
    im = Image.open(png).convert("RGB")
    dr = ImageDraw.Draw(im)

    def dashed(box, col, wd=6, dash=34):
        xa, ya, xb, yb = box
        for a in range(int(xa), int(xb), dash * 2):
            dr.line((a, ya, min(a + dash, xb), ya), fill=col, width=wd)
            dr.line((a, yb, min(a + dash, xb), yb), fill=col, width=wd)
        for a in range(int(ya), int(yb), dash * 2):
            dr.line((xa, a, xa, min(a + dash, yb)), fill=col, width=wd)
            dr.line((xb, a, xb, min(a + dash, yb)), fill=col, width=wd)

    dashed((3, 508, 2556, 931), (70, 110, 160))         # десктоп 2560×423
    dashed((352, 508, 2207, 931), (60, 140, 90))        # планшет 1855×423
    dashed(YT_SAFE, (200, 40, 40), wd=8)                # безопасная зона 1546×423
    im.resize((1280, 720), Image.LANCZOS).save(out_jpg, quality=90)


def make_banners(pal, out, nick, tagline, sfx=""):
    files = []
    for nm, fn_ in (("banner_twitch", banner_twitch), ("banner_youtube", banner_youtube)):
        for blank in (False, True):
            cv = fn_(pal, "" if blank else nick, tagline)
            fn = f"{out}/{nm}{'_blank' if blank else ''}{sfx}.png"
            save_png(cv.rgb8(), fn)
            files.append(fn)
    yt_safe_preview(f"{out}/banner_youtube{sfx}.png", f"{out}/banner_youtube_safezone_preview{sfx}.jpg")
    return files


# ---------------------------------------------------------------- офлайн-картинка


def offline(pal, nick, note="the stream is", title="offline", bye="see you soon!"):
    """Тот же подоконник, что в «starting soon», но ночь: Плюшка спит на подушке, кружка остыла."""
    import scene_starting as S
    W, H = S.W, S.H
    cv, pen = studio(W, H, pal, opaque=True, lw=LW, seed=3)
    wall_crosses(pen, W, H, avoid=[(90, 250, 960, 930), (0, 0, S.WIN[0], 250), (S.WIN[0] - 80, 0, W, S.SILL_Y + 60)],
                 y1=S.WAINSCOT_Y - 30)
    wainscot(pen, W, H, S.WAINSCOT_Y)
    garland(pen, -30, 50, S.WIN[0] + 6, 92, 70,
            [(0.10, "heart"), (0.25, "fish"), (0.40, "flake"), (0.55, "heart2"), (0.70, "fish"), (0.86, "heart")])
    part = pen.part                      # ночь: трубу не топят — клубы дыма из общей сцены не рисуем
    pen.part = lambda key, *a_, **k_: None if str(key).startswith("smoke") else part(key, *a_, **k_)
    S.window(pen, 3.1)
    pen.part = part
    mug(pen, 1040, S.SILL_Y - 12, "mug")
    S.sill_and_blanket(pen, 0.0)
    S.cushion(pen)
    th = [(1690, S.SILL_Y - 20), (1640, S.SILL_Y - 12), (1600, S.SILL_Y - 26), (1570, S.SILL_Y - 16)]
    yarn_ball(pen, 1730, S.SILL_Y - 62, 48, "yarn", thread=th, roll=30)
    ks = 0.60
    kitten(pen, affine(sx=ks, tx=1392 - 530 * ks, ty=S.SILL_Y - 40 - 944 * ks), "sleep",
           dict(eyes="sleep", mouth="sleep", blush=0.45, z_phase=0.2))
    x = 118
    letter(pen, note, x + 8, 372, 36, style="pen", key="note", lw=LW * 1.05)
    size = fit_size(title, 760, 150, "fat", 0.30)
    letter(pen, title, x, 372 + 50 + size * 1.55, size, key="title", fill=None, shadow=("rose", 0.6))
    y = 372 + 50 + size * 1.55 + size * 0.62 + 40
    letter(pen, bye, x + 70, y + 36, 40, style="pen", key="bye", ink="accent", lw=LW * 1.1)
    nick_label(pen, x + 12, y + 96, nick, "plate", h=96, min_w=330)
    return cv


# ---------------------------------------------------------------- расписание

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
SAMPLE = ["19:00   just chatting + art", "day off", "19:00   cozy games", "20:00   new game, first try",
          "day off", "16:00   long stream with friends", "14:00   movie night with chat"]


def schedule(pal, nick, rows=None, title="schedule", note="this week", memo=None):
    """Неделя по дням: ярлык дня + пустая полоса под текст. rows — 7 строк примера (шрифт Caveat) или None."""
    W, H = 1920, 1080
    cv, pen = studio(W, H, pal, opaque=True, lw=LW, seed=47)
    wall_crosses(pen, W, H, avoid=[(60, 0, 1500, H), (1480, 250, W, H)], step=96)
    size = 104
    letter(pen, title, 96, 196, size, key="title", shadow=("line", 0.28))
    tw = measure(title, size, "fat") + size * 0.3
    letter(pen, note, 96 + tw + 44, 190, 38, style="pen", key="note", ink="accent", lw=LW * 1.1)
    y0, rh, gap = 262, 92, 20
    X0, X1 = 330, 1470
    for i, dname in enumerate(DAYS):
        y = y0 + i * (rh + gap)
        wk = i >= 5
        jx = (4, -5, 2, -3, 5, -2, 3)[i]
        kit.strip(pen, X0 + jx, y + 8, X1 - X0, rh - 16, f"row{i}", tint=0.34 if wk else 0.16)
        kit.label(pen, 96 - jx, y, dname, f"day{i}", h=rh, w=214, tape_on=i % 2 == 0, tint=None if wk else 0.22)
        if rows and rows[i]:
            off = rows[i].strip().lower() == "day off"
            if off:
                letter(pen, "day off", X0 + 56, y + rh / 2 + 15, 30, style="pen", key=f"off{i}", ink="rose",
                       lw=LW * 1.15)
                for j in range(3):
                    letter(pen, "z", X0 + 290 + j * 38, y + rh / 2 + 12 - j * 9, 20 + j * 5, style="pen",
                           key=f"z{i}{j}", ink="rose")
            else:
                draw_text(cv, rows[i], FONT_HAND, 54, X0 + 52, y + 14, 0, LW, f"rt{i}", mode="solid", amp=0.7)
    # правая колонка: Плюшка на рамке-памятке
    fr = frame_rect(pen, 1560, 520, 270, 330, "memo", band=24, hole=False)
    for j, ln in enumerate(memo or ()):         # памятка (часовой пояс); в пустом шаблоне — свободна
        letter(pen, ln, 1695, 620 + j * 54, fit_size(ln, 220, 30, "pen"), style="pen", key=f"m{j}", anchor="c",
               lw=LW * 1.1)
    stitched_heart(pen, 1695, 768 if memo else 690, 84 if memo else 120, "m3")
    s = 0.34
    kitten(pen, affine(sx=s, tx=1700 - 512 * s, ty=fr["top"] + 6 - 800 * s), "perch",
           dict(eyes="open", mouth="smile", head_rot=-6, kick=0.8, look=(-6, 5), tail=6), key="kp")
    nick_label(pen, 1540, 930, nick, "plate", h=84, min_w=310)
    garland(pen, 1100, -6, W + 20, 40, 44, [(0.3, "heart"), (0.52, "fish"), (0.74, "flake"), (0.93, "heart2")], k=0.8)
    return cv


# ---------------------------------------------------------------- «лист» деталей по отдельности

SLOTS = {  # имя → (краска заливки, растр, краска стежка)
    "rose_tint": ("rose", 0.24, "rose"), "rose_solid": ("rose", None, "paper"),
    "paper": (None, None, "rose"), "accent": ("accent", None, "paper"),
}


def p_label(pen, x, y, w, h, key, slot="rose_tint", tape_on=False, text=None):
    ink, tint, _ = SLOTS[slot]
    tick = [(x, y, "c"), (x + w, y + 4, "c"), (x + w - 2, y + h * 0.35), (x + w - 14, y + h * 0.5, "c"),
            (x + w - 1, y + h * 0.65), (x + w + 2, y + h, "c"), (x + 2, y + h - 2, "c"), (x + 1, y + h * 0.65),
            (x + 13, y + h * 0.5, "c"), (x - 1, y + h * 0.35)]
    pen.part(key, outline=tick, fill_ink=ink, fill_tint=tint)
    if tape_on:
        tape(pen, key + "/tape", x + 16, y + 2, w=h * 0.9, h=h * 0.42, rot=-12, ink="rose" if slot == "accent" else "accent")
    if text:
        size = h * 0.27
        letter(pen, text, x + w / 2, y + h * 0.5 + size * 0.5, size, style="pen", key=key + "/t", anchor="c",
               lw=pen.lw * 1.08)


def p_strip(pen, x, y, w, h, key, slot="rose_tint"):
    ink, tint, st = SLOTS[slot]
    n = max(2, int(h / 16))
    left, right = [], []
    for i in range(n * 2 + 1):
        yy = y + h * i / (n * 2)
        dx = 9 if i % 2 else 0
        left.append((x + dx, yy, "c"))
        right.append((x + w - dx, yy, "c"))
    out = left[:1] + [(x + w / 2, y - 1)] + right + [(x + w / 2, y + h + 1)] + left[:0:-1]
    pen.part(key, outline=out, fill_ink=ink, fill_tint=0.32 if slot == "rose_tint" else tint)
    for k, yy in enumerate((y + 10, y + h - 10)):
        stitches(pen, f"{key}/st{k}", [(x + 22, yy), (x + w / 2, yy + 1), (x + w - 22, yy)], False, dash=12, gap=9, ink=st)


def p_pill(pen, x, y, w, h, key, slot="rose_tint", text=None):
    ink, tint, st = SLOTS[slot]
    pen.part(key, outline=hand_rect(x, y, x + w, y + h, 1.6, key_seed(key) % 953, r=h * 0.5), fill_ink=ink,
             fill_tint=0.32 if slot == "rose_tint" else tint)
    px, py, ps = x + h * 0.55, y + h * 0.52, h / 92.0
    if st == "paper":      # отпечаток выбран бумагой
        pm = affine(tx=px, ty=py, rot=-14, sx=ps)
        polys = [np.asarray(spline([(-17, 4), (0, -6), (17, 4), (13, 20), (0, 24), (-13, 20)], True)) @ pm[:, :2].T
                 + pm[:, 2]]
        for dx, dy in ((-21, -14), (-7, -25), (8, -25), (22, -14)):
            polys.append(np.asarray(spline(ellipse_pts(dx, dy, 6.5, 8, dx, 7), True)) @ pm[:, :2].T + pm[:, 2])
        pen.cv.paper(raster(pen.cv.W, pen.cv.H, fills=polys))
    else:
        paw_print(pen, key + "/paw", px, py, s=ps, rot=-14)
    if text:
        size = h * 0.30
        letter(pen, text, x + h * 1.0, y + h * 0.5 + size * 0.5, size, style="pen", key=key + "/t", lw=pen.lw * 1.08)


def _piece(pal, w, h, fn, drawf, seed=0):
    cv, pen = studio(int(w), int(h), pal, seed=50 + seed % 40)
    drawf(pen)
    save_png(cv.rgba8(), fn)
    return fn


def make_kit(pal, out, sfx=""):
    kd = out + "/kit"
    files = []
    M = 14  # поле вокруг детали
    for si, slot in enumerate(SLOTS):
        for nm, (w, h) in (("s", (220, 70)), ("m", (320, 92)), ("l", (480, 112))):
            files.append(_piece(pal, w + 2 * M, h + 2 * M, f"{kd}/label_{nm}_{slot}{sfx}.png",
                                lambda pen: p_label(pen, M, M, w, h, f"lb{nm}{slot}", slot), si))
        files.append(_piece(pal, 320 + 2 * M + 16, 92 + 2 * M + 20, f"{kd}/label_m_tape_{slot}{sfx}.png",
                            lambda pen: p_label(pen, M + 16, M + 20, 320, 92, f"lbt{slot}", slot, tape_on=True), si))
        for nm, w in (("s", 480), ("m", 800), ("l", 1100)):
            files.append(_piece(pal, w + 2 * M, 64 + 2 * M, f"{kd}/strip_{nm}_{slot}{sfx}.png",
                                lambda pen: p_strip(pen, M, M, w, 64, f"st{nm}{slot}", slot), si))
        ink, tint, _ = SLOTS[slot]
        files.append(_piece(pal, 190, 180, f"{kd}/paw_button_{slot}{sfx}.png",
                            lambda pen: paw_button(pen, 95, 96, 150, f"pw{slot}", fill=ink,
                                                   tint=0.3 if slot == "rose_tint" else tint,
                                                   toes_tint=0.3 if slot == "rose_tint" else (0.7 if ink else None)), si))
        for nm, w in (("s", 200), ("m", 280)):
            files.append(_piece(pal, w + 2 * M, 72 + 2 * M, f"{kd}/pill_button_{nm}_{slot}{sfx}.png",
                                lambda pen: p_pill(pen, M, M, w, 72, f"pl{nm}{slot}", slot), si))
    for txt in ("follow", "subscribe", "donate", "discord"):
        w = measure(txt, 72 * 0.30, "pen") + 72 * 1.55
        files.append(_piece(pal, w + 2 * M, 72 + 2 * M, f"{kd}/pill_button_{txt}{sfx}.png",
                            lambda pen: p_pill(pen, M, M, w, 72, "plt" + txt, "rose_tint", text=txt)))
    for txt in ("live now", "top donator", "new follower", "last sub"):
        files.append(_piece(pal, 320 + 2 * M, 92 + 2 * M, f"{kd}/label_{txt.replace(' ', '_')}{sfx}.png",
                            lambda pen: p_label(pen, M, M, 320, 92, "lbx" + txt, "rose_tint", text=txt)))
    for nm in kit.ICONS + ["paw", "yarn", "fish", "mug"] + P_ICONS:
        files.append(_piece(pal, 128, 128, f"{kd}/icon_{nm}{sfx}.png", lambda pen: p_icon(pen, nm, 64, 64, 96, "ic" + nm)))
    files.append(_piece(pal, 120, 80, f"{kd}/tape{sfx}.png", lambda pen: tape(pen, "tp", 60, 40)))
    return files


# ---------------------------------------------------------------- обзорные листы


def _tile(files, out_jpg, cell_w, cols, pal, bg=None, scale=1.0, label_h=26, pad=14, dark_half=False):
    """Лист: картинки по сетке с подписями рукописью набора. dark_half — правая половина на тёмном (страница Twitch)."""
    ims = [(os.path.basename(f).rsplit(".", 1)[0], Image.open(f).convert("RGBA")) for f in files]
    ims = [(n, im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.LANCZOS)) for n, im in ims]
    rows, cur, y = [], [], pad
    for it in ims:
        cur.append(it)
        if len(cur) == cols:
            rows.append(cur)
            cur = []
    if cur:
        rows.append(cur)
    hs = [max(im.height for _, im in r) + label_h + pad for r in rows]
    W, H = cols * (cell_w + pad) + pad, sum(hs) + pad
    cv, pen = studio(W, H, pal, opaque=True, lw=3.0, seed=2)
    base = Image.fromarray(cv.rgb8(), "RGB").convert("RGBA")
    if dark_half:
        ImageDraw.Draw(base).rectangle((W // 2, 0, W, H), fill=(24, 24, 27, 255))
    lab = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lab)
    from PIL import ImageFont
    f = ImageFont.truetype(FONT_HAND, 20)
    for r, hh in zip(rows, hs):
        for c, (n, im) in enumerate(r):
            x = pad + c * (cell_w + pad)
            base.alpha_composite(im, (x + (cell_w - im.width) // 2, y))
            dark = dark_half and x >= W // 2
            ld.text((x + cell_w // 2, y + hh - pad - label_h + 2), n, font=f, anchor="ma",
                    fill=(230, 220, 205, 255) if dark else tuple(int(v * 255) for v in hexc(pal.line)) + (255,))
        y += hh
    base.alpha_composite(lab)
    base.convert("RGB").save(out_jpg, quality=90)
    return out_jpg


def make_overview(pal, out, sfx=""):
    pn = [f"{out}/panel_{n}{sfx}.png" for n, *_ in PANELS]
    extra = [f"{out}/panel_blank_1{sfx}.png", f"{out}/panel_blank_3{sfx}.png", f"{out}/divider_1{sfx}.png",
             f"{out}/divider_2{sfx}.png"]
    # панели: слева на бумаге, справа те же на тёмной странице
    _tile(pn + extra + pn + extra, f"{out}/panels_sheet{sfx}.jpg", 320, 8, pal, dark_half=True)
    tall = [f"{out}/panel_{n}_tall{sfx}.png" for n, *_ in PANELS] + [f"{out}/panel_blank_2{sfx}.png"]
    _tile(tall, f"{out}/panels_tall_sheet{sfx}.jpg", 320, 7, pal)
    kd = out + "/kit"
    kf = sorted(f for f in os.listdir(kd) if f.endswith(".png") and (sfx in f if sfx else not any(
        p in f for p in PALETTES if p != "cream_rose")))
    _tile([f"{kd}/{f}" for f in kf if not f.startswith(("strip_m", "strip_l", "label_l"))], f"{out}/kit_pieces_sheet{sfx}.jpg",
          250, 8, pal, scale=0.5)
    big = [("avatar", 0.3), ("avatar_round", 0.3), ("banner_twitch", 0.4), ("banner_twitch_blank", 0.4),
           ("banner_youtube", 0.1875), ("banner_youtube_blank", 0.1875), ("offline", 0.25), ("schedule_template", 0.25),
           ("schedule_sample", 0.25)]
    tmp = []
    for n, sc in big:
        im = Image.open(f"{out}/{n}{sfx}.png").convert("RGBA")
        im = im.resize((int(im.width * sc), int(im.height * sc)), Image.LANCZOS)
        os.makedirs(f"{out}/_tmp", exist_ok=True)
        p = f"{out}/_tmp/{n}.png"
        im.save(p)
        tmp.append(p)
    _tile(tmp, f"{out}/_tmp_big.jpg", 480, 3, pal)
    parts = [Image.open(f"{out}/_tmp_big.jpg"), Image.open(f"{out}/panels_sheet{sfx}.jpg"),
             Image.open(f"{out}/kit_pieces_sheet{sfx}.jpg")]
    Wm = 1800
    parts = [p.resize((Wm, int(p.height * Wm / p.width)), Image.LANCZOS) for p in parts]
    ov = Image.new("RGB", (Wm, sum(p.height for p in parts)), (243, 231, 211))
    y = 0
    for p in parts:
        ov.paste(p, (0, y))
        y += p.height
    ov.save(f"{out}/panels_overview{sfx}.jpg", quality=88)
    for p in tmp + [f"{out}/_tmp_big.jpg"]:
        os.remove(p)
    os.rmdir(f"{out}/_tmp")
    return f"{out}/panels_overview{sfx}.jpg"


# ---------------------------------------------------------------- запуск


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", nargs="?", default="all",
                    help="panels | avatar | banners | offline | schedule | kit | overview | recolor | all")
    ap.add_argument("--palette", default="cream_rose")
    ap.add_argument("--nick", default="@username")
    ap.add_argument("--tagline", default="cozy streams, warm paws")
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--anim", action="store_true", help="аватарка: ещё и петля 2.5 с")
    a = ap.parse_args()
    pal = PALETTES[a.palette]
    sfx = "" if a.palette == "cream_rose" else "_" + a.palette
    out = a.out
    os.makedirs(out + "/kit", exist_ok=True)
    w = a.what

    if w in ("panels", "all"):
        make_panels(pal, out, sfx)
    if w in ("avatar", "all"):
        make_avatar(pal, out, sfx, anim=a.anim or w == "all")
    if w in ("banners", "all"):
        make_banners(pal, out, a.nick, a.tagline, sfx)
    if w in ("offline", "all"):
        save_png(offline(pal, a.nick).rgb8(), f"{out}/offline{sfx}.png")
    if w in ("schedule", "all"):
        save_png(schedule(pal, "").rgb8(), f"{out}/schedule_template{sfx}.png")
        save_png(schedule(pal, a.nick, SAMPLE, memo=("all times", "are local")).rgb8(), f"{out}/schedule_sample{sfx}.png")
    if w in ("kit", "all"):
        make_kit(pal, out, sfx)
    if w in ("overview", "all"):
        make_overview(pal, out, sfx)
    if w == "recolor":
        rd = out + "/recolor_check"
        os.makedirs(rd, exist_ok=True)
        for pn in ("oat_lilac", "milk_sage"):
            p2 = PALETTES[pn]
            fs = []
            for name, text, ic, tp in PANELS[:8]:
                cv, pen = studio(320, 100, p2, seed=key_seed(name) % 50)
                tw_panel(pen, 0, 0, text, "p_" + name, ic, tape_on=tp)
                fs.append(f"{rd}/panel_{name}_{pn}.png")
                save_png(cv.rgba8(), fs[-1])
            _tile(fs + fs, f"{rd}/panels_{pn}.jpg", 320, 4, p2, dark_half=True)
            for f in fs:
                os.remove(f)
            save_png(banner_twitch(p2, a.nick, a.tagline).rgb8(), f"{rd}/banner_twitch_{pn}.png")
            make_avatar(p2, rd, "_" + pn)
    print("done", w, a.palette)


if __name__ == "__main__":
    main()
