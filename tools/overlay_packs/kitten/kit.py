"""UI-кит набора «котёнок»: рамки, плашки, панели, кнопки, значки, мелочи — всё той же кипящей линией.

Общий мотив — «сшито из фетра и бумаги»: лоскут с ручным стежком по краю, кусочек скотча из
бирюзовой краски, вязка, пряжа. Никаких окон-«интерфейсов», глянца и градиентов.

Все функции принимают pen (riso.Pen) и координаты в px холста; толщина линии берётся из pen.lw и
НЕ масштабируется вместе с элементом. key — уникальное имя детали (сид кипения): одинаковый key
у двух деталей = одинаковая дрожь, так делать не надо.

    from kit import frame_rect, frame_round, label, panel, strip, paw_button, pill_button, icon, \
        yarn_ball, fish, snowflake, paw_print, stitched_heart, pompom, mug
"""
from __future__ import annotations

import math
import os

import numpy as np

from lettering import fit_size, letter, measure
from riso import affine, boil, key_seed, draw_text, ellipse_pts, raster, spline, text_mask, xf_points

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
FONT_HAND = os.path.join(REPO, "vendor", "fonts", "Caveat-Bold.ttf")   # OFL — только ники и мелкий текст


# ---------------------------------------------------------------- базовые формы


def hand_rect(x0, y0, x1, y1, jitter=2.0, seed=0, r=0.0):
    """Прямоугольник «от руки»: углы чуть гуляют, стороны слегка выгнуты. r>0 — скруглённые углы."""
    rng = np.random.default_rng(seed)

    def j():
        return rng.uniform(-jitter, jitter)

    if r <= 0:
        return [(x0 + j(), y0 + j(), "c"), ((x0 + x1) / 2 + j(), y0 + j()), (x1 + j(), y0 + j(), "c"),
                (x1 + j(), (y0 + y1) / 2 + j()), (x1 + j(), y1 + j(), "c"), ((x0 + x1) / 2 + j(), y1 + j()),
                (x0 + j(), y1 + j(), "c"), (x0 + j(), (y0 + y1) / 2 + j())]
    k = r * 0.3
    return [(x0 + r + j(), y0 + j()), ((x0 + x1) / 2 + j(), y0 + j()), (x1 - r + j(), y0 + j()),
            (x1 - k + j(), y0 + k + j()),
            (x1 + j(), y0 + r + j()), (x1 + j(), (y0 + y1) / 2 + j()), (x1 + j(), y1 - r + j()),
            (x1 - k + j(), y1 - k + j()),
            (x1 - r + j(), y1 + j()), ((x0 + x1) / 2 + j(), y1 + j()), (x0 + r + j(), y1 + j()),
            (x0 + k + j(), y1 - k + j()),
            (x0 + j(), y1 - r + j()), (x0 + j(), (y0 + y1) / 2 + j()), (x0 + j(), y0 + r + j()),
            (x0 + k + j(), y0 + k + j())]


def stitches(pen, key, pts, closed=True, m=None, dash=15.0, gap=10.0, ink="line", lw=None, amp=0.5):
    """Ручной стежок вдоль сплайна: штрихи длиной dash с промежутком gap. ink='paper' — стежок выбран бумагой."""
    p = spline(pts, closed, 2.0)
    if m is not None:
        p = xf_points(p, m)
    if closed:
        p = np.vstack([p, p[:1]])
    seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
    s = np.concatenate([[0.0], np.cumsum(seg)])
    L = float(s[-1])
    n = max(1, int(round(L / (dash + gap))))
    per = L / n
    dl = per * dash / (dash + gap)
    rng = np.random.default_rng(key_seed(key))
    strokes = []
    for k in range(n):
        a = k * per + (0 if closed else gap / 2) + rng.uniform(-1.5, 1.5)
        b = min(L, a + dl * rng.uniform(0.85, 1.12))
        tt = np.linspace(max(0.0, a), b, 3)
        d = np.stack([np.interp(tt, s, p[:, 0]), np.interp(tt, s, p[:, 1])], 1).astype(np.float32)
        strokes.append((boil(d, False, f"{key}/{k}", pen.drawing, pen.amp * amp), False))
    mk = raster(pen.cv.W, pen.cv.H, strokes=strokes, lw=lw or pen.lw * 0.85)
    if ink == "paper":
        pen.cv.paper(mk)
    else:
        pen.cv.ink(mk, ink)


def tape(pen, key, x, y, w=78, h=38, rot=-12.0, tint=0.8, ink="accent"):
    """Кусочек скотча (центр x,y): плашка акцентной краски без контура, края надорваны зубчиком."""
    hw, hh = w / 2, h / 2
    pts = [(-hw, -hh, "c"), (0, -hh - 1), (hw, -hh, "c"), (hw - 4, -hh * 0.4, "c"), (hw, 0, "c"), (hw - 4, hh * 0.45, "c"),
           (hw, hh, "c"), (0, hh + 1), (-hw, hh, "c"), (-hw + 4, hh * 0.4, "c"), (-hw, 0, "c"), (-hw + 4, -hh * 0.45, "c")]
    pen.blot(key, pts, ink, m=affine(tx=x, ty=y, rot=rot), tint=tint)


# ---------------------------------------------------------------- рамки под видео


def frame_rect(pen, x, y, w, h, key="frame", band=26, tint=0.32, hole=True, stitch=True, tapes=True, r=16):
    """Рамка-окно под вебку/игру. (x, y, w, h) — ПРОЁМ (видимая область видео); лента рамки шириной band
    рисуется снаружи. hole=True вырезает проём в альфе. tint=None — сплошная розовая лента.
    Возвращает dict: top/bottom/left/right — внешние края рамки (на top удобно сажать kitten 'perch')."""
    cv = pen.cv
    ox0, oy0, ox1, oy1 = x - band, y - band, x + w + band, y + h + band
    outer = hand_rect(ox0, oy0, ox1, oy1, 2.2, key_seed(key) % 997, r=r + band * 0.5)
    inner = hand_rect(x, y, x + w, y + h, 1.6, key_seed(key) % 991 + 3, r=r)
    pen.part(key + "/band", outline=outer, fill_ink="rose", fill_tint=tint, draw_outline=False)
    if hole:
        cv.erase(raster(cv.W, cv.H, fills=[spline(inner, True)]))
    pen.part(key + "/out", outline=outer, knock=False)
    pen.part(key + "/in", outline=inner, knock=False)
    if stitch:
        mid = hand_rect(x - band / 2, y - band / 2, x + w + band / 2, y + h + band / 2, 1.2, key_seed(key) % 983 + 7,
                        r=r + band * 0.25)
        stitches(pen, key + "/st", mid, True, ink="rose" if tint is not None else "paper")
    if tapes:
        tape(pen, key + "/tp1", ox0 + 16, oy0 + 14, rot=-38)
        tape(pen, key + "/tp2", ox1 - 16, oy1 - 14, rot=-36)
    return dict(top=oy0, bottom=oy1, left=ox0, right=ox1)


def frame_round(pen, cx, cy, r, key="rframe", band=24, tint=0.32, hole=True, ears=True, stitch=True):
    """Круглая рамка (вебка в углу, аватар). r — радиус ПРОЁМА. ears=True — сверху кошачьи ушки,
    правое с зазубриной, как у Плюшки."""
    cv = pen.cv
    R = r + band
    rng = np.random.default_rng(key_seed(key) % 977)

    def ring(rad, n=18, jit=1.8):
        return [(cx + (rad + rng.uniform(-jit, jit)) * math.cos(a), cy + (rad + rng.uniform(-jit, jit)) * math.sin(a))
                for a in np.linspace(0, 2 * math.pi, n, endpoint=False)]

    inner = ring(r, 16, 1.4)

    def pol(a, rad):
        return (cx + rad * math.cos(math.radians(a)), cy + rad * math.sin(math.radians(a)))

    if ears:
        eh = R * 0.5
        # один общий контур: левое ухо, макушка, правое ухо с зазубриной, дальше по кругу
        outer = [pol(-143, R), pol(-129, R + eh) + ("c",), pol(-112, R + 1),
                 pol(-100, R), pol(-90, R - 1), pol(-80, R),
                 pol(-68, R + 1), pol(-52, R + eh) + ("c",), pol(-49.5, R + eh * 0.68),
                 pol(-53.5, R + eh * 0.56) + ("c",), pol(-46.5, R + eh * 0.42) + ("c",), pol(-37, R)]
        outer += [pol(a, R + rng.uniform(-1.8, 1.8)) for a in np.linspace(-20, 200, 12)]
    else:
        outer = ring(R)
    pen.part(key + "/band", outline=outer, fill_ink="rose", fill_tint=tint, draw_outline=False)
    if hole:
        cv.erase(raster(cv.W, cv.H, fills=[spline(inner, True)]))
    if ears:
        pen.blot(key + "/earLi", [pol(-138, R + 4), pol(-129, R + eh * 0.66), pol(-117, R + 4), pol(-127, R - 3)],
                 "rose", tint=0.8)
        pen.stroke(key + "/earRi", [pol(-63, R + 5), pol(-54, R + eh * 0.5)])
    pen.part(key + "/out", outline=outer, knock=False)
    pen.part(key + "/in", outline=inner, knock=False)
    if stitch:
        stitches(pen, key + "/st", ring(r + band / 2, 18, 1.0), True, ink="rose" if tint is not None else "paper")
    return dict(top=cy - R, bottom=cy + R, left=cx - R, right=cx + R)


# ---------------------------------------------------------------- плашки, панели, полосы


def label(pen, x, y, text, key="label", h=92, w=None, tape_on=True, font=False, tint=0.22, min_w=220):
    """Плашка-билетик со скотчем (левый верх x,y). Текст — рукописью набора (style pen);
    font=True — Caveat (для ников с любыми символами: @, заглавные, кириллица). Возвращает (w, h)."""
    cv = pen.cv
    size = h * 0.27
    if font:
        m, pad = text_mask(text, FONT_HAND, h * 0.62)
        tw = (m.shape[1] - 2 * pad) / 2
    else:
        tw = measure(text, size, "pen")
    w = w or max(min_w, tw + h * 0.95)
    tick = [(x, y, "c"), (x + w, y + 4, "c"), (x + w - 2, y + h * 0.35), (x + w - 14, y + h * 0.5, "c"),
            (x + w - 1, y + h * 0.65), (x + w + 2, y + h, "c"), (x + 2, y + h - 2, "c"), (x + 1, y + h * 0.65),
            (x + 13, y + h * 0.5, "c"), (x - 1, y + h * 0.35)]
    pen.part(key, outline=tick, fill_ink="rose", fill_tint=tint)
    if tape_on:
        tape(pen, key + "/tape", x + 16, y + 2, w=h * 0.9, h=h * 0.42, rot=-12)
    tx = x + (w - tw) / 2 + 2
    if font:
        draw_text(cv, text, FONT_HAND, h * 0.62, tx, y + h * 0.12, pen.drawing, pen.lw, key + "/t", mode="solid",
                  line_ink="line", amp=0.7)
    else:
        letter(pen, text, tx, y + h * 0.5 + size * 0.5, size, style="pen", key=key + "/t", lw=pen.lw * 1.08)
    return w, h


def panel(pen, x, y, text, key="panel", w=320, h=100, deco="paw", fill="rose", tint=0.2, text_fill="paper"):
    """Панель Twitch (ширина 320, высота любая): фетровый лоскут со стежком, пухлая надпись, значок слева.
    deco — None | имя из ICONS | 'paw' | 'yarn' | 'fish' | 'heart'. text_fill: 'paper' | 'rose' | 'accent'."""
    out = hand_rect(x + 5, y + 5, x + w - 5, y + h - 5, 1.8, key_seed(key) % 971, r=min(18, h * 0.2))
    pen.part(key, outline=out, fill_ink=fill, fill_tint=tint)
    ins = hand_rect(x + 15, y + 15, x + w - 15, y + h - 15, 1.2, key_seed(key) % 967 + 1, r=min(12, h * 0.14))
    stitches(pen, key + "/st", ins, True, dash=12, gap=9, ink="rose" if tint is not None else "paper")
    ih = min(h - 44, 54)
    tx0 = x + 26
    if deco:
        dcx, dcy = x + 30 + ih / 2, y + h / 2
        _deco(pen, key + "/d", deco, dcx, dcy, ih)
        tx0 = x + 38 + ih
    avail = x + w - 26 - tx0
    big = (h - 40) * 0.62 >= 46          # пухлые буквы — только когда им хватает места, иначе жирная линия
    if big:
        size = fit_size(text, avail, (h - 40) * 0.62, "fat", 0.30)
        tw = measure(text, size, "fat", 0.30)
        letter(pen, text, tx0 + (avail - tw) / 2, y + h / 2 + size * 0.48, size, key=key + "/t",
               fill=None if text_fill == "paper" else text_fill, jitter=0.8)
    else:
        size = fit_size(text, avail, min(34.0, (h - 36) * 0.5), "pen")
        tw = measure(text, size, "pen")
        letter(pen, text, tx0 + (avail - tw) / 2, y + h / 2 + size * 0.5, size, style="pen", key=key + "/t",
               lw=pen.lw * 1.25, ink="line" if text_fill in ("paper", "rose") else text_fill)
    return w, h


def strip(pen, x, y, w, h=64, key="strip", tint=0.32, ends="pinked", stitch=True):
    """Полоса-подложка (нижняя строка с последними событиями, подписи к рамке): лента с зубчатыми торцами."""
    n = max(2, int(h / 16))
    left, right = [], []
    for i in range(n * 2 + 1):
        yy = y + h * i / (n * 2)
        dx = 9 if (i % 2 and ends == "pinked") else 0
        left.append((x + dx, yy, "c"))
        right.append((x + w - dx, yy, "c"))
    out = left[:1] + [(x + w / 2, y - 1)] + right + [(x + w / 2, y + h + 1)] + left[:0:-1]
    pen.part(key, outline=out, fill_ink="rose", fill_tint=tint)
    if stitch:
        for k, yy in enumerate((y + 10, y + h - 10)):
            stitches(pen, f"{key}/st{k}", [(x + 22, yy), (x + w / 2, yy + 1), (x + w - 22, yy)], False, dash=12, gap=9,
                     ink="rose" if tint is not None else "paper")
    return w, h


def paw_print(pen, key, x, y, s=1.0, rot=0.0, ink="rose", tint=None):
    """Отпечаток лапки без контура (плашка краски). s=1 → ~50 px шириной."""
    m = affine(tx=x, ty=y, rot=rot, sx=s)
    pad = [(-17, 4), (0, -6), (17, 4), (13, 20), (0, 24), (-13, 20)]
    pen.blot(key, pad, ink, m=m, tint=tint)
    for j, (dx, dy) in enumerate(((-21, -14), (-7, -25), (8, -25), (22, -14))):
        pen.blot(f"{key}/t{j}", ellipse_pts(dx, dy, 6.5, 8, dx, 7), ink, m=m, tint=tint)


def paw_button(pen, cx, cy, s=120, key="pawbtn", fill="rose", tint=None, toes_tint=0.7):
    """Кнопка-лапка: большая подушечка и четыре пальчика, каждая с контуром. s — ширина кнопки в px."""
    k = s / 120.0
    m = affine(tx=cx, ty=cy, sx=k)
    for j, (dx, dy, rx, ry, rt) in enumerate(((-45, -16, 13, 17, -24), (-17, -41, 13.5, 18, -8), (17, -41, 13.5, 18, 8),
                                              (45, -16, 13, 17, 24))):
        pen.part(f"{key}/toe{j}", outline=ellipse_pts(dx, dy, rx, ry, rt, 9), m=m, fill_ink=fill, fill_tint=toes_tint)
    pad = [(-36, 14), (-22, -10), (0, -18), (22, -10), (36, 14), (30, 40), (12, 48), (0, 43), (-12, 48), (-30, 40)]
    pen.part(key + "/pad", outline=pad, m=m, fill_ink=fill, fill_tint=tint)


def pill_button(pen, x, y, text, key="pill", h=72, tint=0.32, w=None):
    """Кнопка-пилюля: отпечаток лапки слева + рукописный текст."""
    size = h * 0.30
    tw = measure(text, size, "pen")
    w = w or tw + h * 1.55
    out = hand_rect(x, y, x + w, y + h, 1.6, key_seed(key) % 953, r=h * 0.5)
    pen.part(key, outline=out, fill_ink="rose", fill_tint=tint)
    paw_print(pen, key + "/paw", x + h * 0.55, y + h * 0.52, s=h / 92.0, rot=-14)
    letter(pen, text, x + h * 1.0, y + h * 0.5 + size * 0.5, size, style="pen", key=key + "/t", lw=pen.lw * 1.08)
    return w, h


# ---------------------------------------------------------------- значки (нейтральные, не брендовые)

HEART = [(0, -0.42, "c"), (0.42, -0.86), (0.92, -0.58), (0.96, -0.02), (0.52, 0.5), (0, 0.94, "c"), (-0.52, 0.5),
         (-0.96, -0.02), (-0.92, -0.58), (-0.42, -0.86)]


def _sc(pts, k):
    return [(p[0] * k, p[1] * k) + tuple(p[2:]) for p in pts]


def icon(pen, name, cx, cy, s=64, key=None, fill="rose", tint=None):
    """Значок в квадрате s×s с центром (cx, cy). Имена — ICONS. Это не логотипы: сердце, реплика, конверт,
    «плей», нота, камера, колокольчик, подарок, монетка, часы, булавка. Соцсети подписываются словом."""
    key = key or f"ic/{name}/{int(cx)}/{int(cy)}"
    k = s / 2.0
    m = affine(tx=cx, ty=cy)

    def P(pts):
        return _sc(pts, k)

    if name == "heart":
        pen.part(key, outline=P(HEART), m=m, fill_ink=fill, fill_tint=tint)
    elif name == "bubble":
        b = [(-0.9, -0.5), (-0.6, -0.8), (0.6, -0.8), (0.9, -0.5), (0.9, 0.1), (0.6, 0.4), (-0.1, 0.42, "c"),
             (-0.55, 0.88, "c"), (-0.5, 0.42, "c"), (-0.66, 0.38), (-0.9, 0.1)]
        pen.part(key, outline=P(b), m=m, fill_ink=fill, fill_tint=0.3 if tint is None else tint)
        for i, dx in enumerate((-0.4, 0.0, 0.4)):
            pen.blot(f"{key}/d{i}", ellipse_pts(dx * k, -0.2 * k, 0.09 * k + 1.5, 0.09 * k + 1.5, 0, 6), "line", m=m,
                     solid_line=True)
    elif name == "mail":
        r_ = [(-0.92, -0.6, "c"), (0.92, -0.62, "c"), (0.94, 0.62, "c"), (-0.9, 0.6, "c")]
        pen.part(key, outline=P(r_), m=m, fill_ink=fill, fill_tint=0.3 if tint is None else tint,
                 lines=[(P([(-0.92, -0.6), (0, 0.12, "c"), (0.92, -0.62)]), False)])
        pen.part(key + "/h", outline=P(_sc(HEART, 0.2)), m=affine(tx=cx, ty=cy + 0.34 * k), fill_ink=fill)
    elif name == "play":
        sq = hand_rect(-0.88 * k, -0.7 * k, 0.88 * k, 0.7 * k, 1.2, 5, r=0.3 * k)
        pen.part(key, outline=sq, m=m, fill_ink=fill, fill_tint=0.3 if tint is None else tint)
        pen.part(key + "/t", outline=P([(-0.24, -0.36, "c"), (0.4, 0.0, "c"), (-0.24, 0.36, "c")]), m=m, fill_ink=fill)
    elif name == "note":
        pen.part(key + "/h1", outline=ellipse_pts(-0.42 * k, 0.6 * k, 0.3 * k, 0.22 * k, -20, 9), m=m, fill_ink=fill)
        pen.part(key + "/h2", outline=ellipse_pts(0.5 * k, 0.4 * k, 0.3 * k, 0.22 * k, -20, 9), m=m, fill_ink=fill)
        pen.stroke(key + "/s1", P([(-0.14, 0.56), (-0.12, -0.2), (-0.1, -0.7)]), m=m)
        pen.stroke(key + "/s2", P([(0.78, 0.36), (0.8, -0.3), (0.82, -0.9)]), m=m)
        pen.stroke(key + "/b", P([(-0.1, -0.7), (0.36, -0.84), (0.82, -0.9)]), m=m)
        pen.stroke(key + "/b2", P([(-0.1, -0.44), (0.36, -0.58), (0.82, -0.64)]), m=m)
    elif name == "camera":
        pen.part(key + "/top", outline=P([(-0.34, -0.5, "c"), (-0.22, -0.78, "c"), (0.22, -0.78, "c"), (0.34, -0.5, "c")]),
                 m=m, fill_ink=fill)
        body = hand_rect(-0.92 * k, -0.52 * k, 0.92 * k, 0.66 * k, 1.2, 4, r=0.2 * k)
        pen.part(key, outline=body, m=m, fill_ink=fill, fill_tint=0.3 if tint is None else tint)
        pen.part(key + "/lens", outline=ellipse_pts(0, 0.08 * k, 0.4 * k, 0.4 * k, 0, 10), m=m, fill_ink=fill)
        pen.blot(key + "/dot", ellipse_pts(0.66 * k, -0.28 * k, 0.07 * k + 1.5, 0.07 * k + 1.5, 0, 6), "line", m=m,
                 solid_line=True)
    elif name == "bell":
        b = [(-0.12, -0.78), (0.12, -0.78), (0.5, -0.4), (0.6, 0.2), (0.86, 0.5, "c"), (0, 0.56), (-0.86, 0.5, "c"),
             (-0.6, 0.2), (-0.5, -0.4)]
        pen.part(key + "/cl", outline=ellipse_pts(0, 0.68 * k, 0.2 * k, 0.18 * k, 0, 8), m=m, fill_ink="accent")
        pen.part(key, outline=P(b), m=m, fill_ink=fill, fill_tint=tint)
        pen.stroke(key + "/r", P([(-0.1, -0.78), (0, -0.96), (0.1, -0.78)]), m=m)
    elif name == "gift":
        box = [(-0.74, -0.12, "c"), (0.74, -0.14, "c"), (0.7, 0.88, "c"), (-0.7, 0.86, "c")]
        lid = [(-0.9, -0.5, "c"), (0.9, -0.52, "c"), (0.88, -0.12, "c"), (-0.88, -0.1, "c")]
        pen.part(key, outline=P(box), m=m, fill_ink=fill, fill_tint=0.3 if tint is None else tint,
                 lines=[(P([(-0.14, -0.1), (-0.13, 0.86)]), False), (P([(0.14, -0.1), (0.15, 0.86)]), False)])
        pen.part(key + "/lid", outline=P(lid), m=m, fill_ink=fill)
        for i, sx_ in enumerate((-1, 1)):
            bow = [(0, -0.52, "c"), (sx_ * 0.2, -0.9), (sx_ * 0.56, -0.92), (sx_ * 0.5, -0.62)]
            pen.part(f"{key}/bow{i}", outline=P(bow), m=m, fill_ink="accent")
    elif name == "coin":
        pen.part(key, outline=ellipse_pts(0, 0, 0.9 * k, 0.9 * k, 0, 14), m=m, fill_ink=fill, fill_tint=tint)
        stitches(pen, key + "/st", ellipse_pts(0, 0, 0.68 * k, 0.68 * k, 0, 12), True, m=m, dash=7, gap=6, ink="paper")
        paw_print(pen, key + "/p", cx, cy + 0.02 * k, s=k / 62.0, ink="line")
    elif name == "clock":
        pen.part(key, outline=ellipse_pts(0, 0, 0.9 * k, 0.9 * k, 0, 14), m=m, fill_ink=fill,
                 fill_tint=0.3 if tint is None else tint)
        pen.stroke(key + "/h", P([(0, 0), (0.0, -0.3), (0.02, -0.56)]), m=m)
        pen.stroke(key + "/m", P([(0, 0), (0.22, 0.12), (0.42, 0.22)]), m=m)
        for i, a in enumerate((0, 90, 180, 270)):
            ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
            pen.stroke(f"{key}/tk{i}", [(ca * 0.7 * k, sa * 0.7 * k), (ca * 0.8 * k, sa * 0.8 * k)], m=m)
    elif name == "pin":
        pen.stroke(key + "/n", P([(0, 0.1), (0.02, 0.5), (0, 0.92)]), m=m)
        pen.part(key, outline=ellipse_pts(0, -0.36 * k, 0.52 * k, 0.5 * k, 0, 12), m=m, fill_ink="accent")
    else:
        raise ValueError(name)


ICONS = ["heart", "bubble", "mail", "play", "note", "camera", "bell", "gift", "coin", "clock", "pin"]


def _deco(pen, key, name, cx, cy, s):
    if name == "paw":
        paw_button(pen, cx, cy + s * 0.06, s * 0.95, key)
    elif name == "yarn":
        yarn_ball(pen, cx, cy, s * 0.46, key)
    elif name == "fish":
        fish(pen, cx, cy, s / 100.0, key)
    else:
        icon(pen, name, cx, cy, s * 0.92, key)


# ---------------------------------------------------------------- декоративные мелочи


def yarn_ball(pen, bx, by, r=50, key="yarn", ink="accent", thread=None, roll=0.0):
    """Клубок пряжи. thread — список точек нитки от клубка (рисуется той же краской); roll — поворот намотки, град."""
    ball = ellipse_pts(bx, by, r, r * 0.96, 0, 12)
    m = affine(rot=roll, pivot=(bx, by))
    wraps = []
    for off in (-0.6 * r, -0.2 * r, 0.2 * r, 0.6 * r):
        wraps.append(([(bx + off + 0.16 * r * math.cos(math.radians(a)) - 0.5 * off * (1 - abs(math.sin(math.radians(a)))),
                        by + math.sqrt(max(0, r * r - off * off)) * 0.92 * math.sin(math.radians(a)))
                       for a in np.linspace(-70, 70, 6)], False))
    for off in (-0.32 * r, 0.28 * r):
        wraps.append(([(bx + math.sqrt(max(0, r * r - off * off)) * 0.9 * math.cos(math.radians(a)),
                        by + off + 0.12 * r * math.sin(math.radians(a * 2)))
                       for a in np.linspace(120, 230, 5)], False))
    if thread:
        pen.stroke(key + "/thread", thread, ink=ink, lw=pen.lw * 0.9)
    pen.part(key + "/sil", outline=ball, fill_ink=ink, draw_outline=False)
    pen.part(key, outline=None, m=m, lines=wraps)
    pen.part(key + "/ol", outline=ball, knock=False)


def fish(pen, cx, cy, s=1.0, key="fish", rot=0.0, ink="rose"):
    """Фетровая рыбка со швом (игрушка). s=1 → ~100 px длиной; голова влево при rot=0."""
    m = affine(tx=cx, ty=cy, rot=rot, sx=s)
    body = [(-40, 0), (-20, -20), (14, -22), (40, -6, "c"), (40, 6, "c"), (14, 22), (-20, 20)]
    tail = [(36, 0, "c"), (62, -22, "c"), (58, 0), (62, 22, "c")]
    pen.part(key + "/tail", outline=tail, m=m, fill_ink=ink)
    st = [([(-6 + 9 * k, -10), (-2 + 9 * k, -10)], False) for k in range(3)]
    pen.part(key, outline=body, m=m, fill_ink=ink, lines=st)
    pen.blot(key + "/eye", ellipse_pts(-22, -4, 3.5 + 1.5 / max(s, 0.3), 3.5 + 1.5 / max(s, 0.3), 0, 6), "line", m=m,
             solid_line=True)


def snowflake(pen, cx, cy, s=40, key="snow", rot=0.0, ink="rose", lw=None):
    """Снежинка от руки: три перекрещенных штриха с «галочками» на концах, лучи разной длины. s — размах."""
    rng = np.random.default_rng(key_seed(key))
    for i in range(3):
        a = math.radians(rot + i * 60 + rng.uniform(-5, 5))
        r1, r2 = s / 2 * rng.uniform(0.86, 1.05), s / 2 * rng.uniform(0.86, 1.05)
        ca, sa = math.cos(a), math.sin(a)
        pen.stroke(f"{key}/r{i}", [(cx - ca * r1, cy - sa * r1), (cx, cy), (cx + ca * r2, cy + sa * r2)], ink=ink, lw=lw)
        if s >= 30:
            for sg, rr in ((1, r2), (-1, r1)):
                bx_, by_ = cx + sg * ca * rr * 0.62, cy + sg * sa * rr * 0.62
                t_ = rr * 0.26
                v = []
                for da in (-52, 52):
                    b = a + math.radians(da) + (0 if sg > 0 else math.pi)
                    v.append((bx_ + math.cos(b) * t_, by_ + math.sin(b) * t_))
                pen.stroke(f"{key}/v{i}{sg}", [v[0], (bx_, by_, "c"), v[1]], ink=ink, lw=lw)


def stitched_heart(pen, cx, cy, s=80, key="heart", ink="rose", tint=None, rot=0.0, cross=True):
    """Сердечко-заплатка: плашка, контур и стежок внутри по краю; cross — крестик-штопка посередине."""
    k = s / 2.0
    m = affine(tx=cx, ty=cy, rot=rot)
    pen.part(key, outline=_sc(HEART, k), m=m, fill_ink=ink, fill_tint=tint)
    if s >= 46:
        stitches(pen, key + "/st", _sc(HEART, k * 0.7), True, m=affine(tx=cx, ty=cy + k * 0.02, rot=rot),
                 dash=max(6, s * 0.1), gap=max(5, s * 0.08), ink="paper" if tint is None else "rose")
    if cross and s >= 70:
        c = k * 0.13
        pen.stroke(key + "/x1", [(-c, -c - k * 0.08), (c, c - k * 0.08)], m=m)
        pen.stroke(key + "/x2", [(c, -c - k * 0.08), (-c, c - k * 0.08)], m=m)


def pompom(pen, cx, cy, r=14, key="pom", ink="rose", string=None):
    """Помпон на нитке. string — (x, y) точки подвеса."""
    if string:
        pen.stroke(key + "/s", [string, ((string[0] + cx) / 2 + 1, (string[1] + cy) / 2), (cx, cy - r * 0.6)])
    pen.part(key, outline=ellipse_pts(cx, cy, r, r * 0.94, 20, 9), fill_ink=ink)


def mug(pen, x, y, key="mug", t=None, s=1.0):
    """Кружка в полоску; (x, y) — середина донышка. t (сек) — пар бежит вверх, петля 2.5 с."""
    m = affine(tx=x, ty=y, sx=s)
    body = [(-52, -112, "c"), (52, -112, "c"), (48, -10), (30, 0, "c"), (-30, 0, "c"), (-48, -10)]
    handle = [(46, -92), (86, -88), (92, -56), (72, -30), (44, -32), (46, -46), (70, -50), (74, -72), (48, -76)]
    pen.part(key + "/h", outline=handle, m=m)
    stripes = [[(-51, -84), (51, -84), (50, -70), (-50, -70)], [(-49, -52), (49, -52), (48, -40), (-48, -40)]]
    pen.part(key, outline=body, m=m, extra_fills=[(s_, "rose", None) for s_ in stripes],
             lines=[([(-50, -112), (0, -102), (50, -112)], False)])
    if t is not None:
        for i in range(2):
            pts = []
            for k in range(6):
                yy = -126 - i * 14 - k * 24
                ph = 2 * math.pi * (k * 24 / 110.0 - t / 2.5) + i * 2.4
                pts.append((-14 + i * 26 + 13 * math.sin(ph) * (0.4 + k / 6), yy))
            p = boil(xf_points(spline(pts, False), m), False, f"{key}/steam{i}", pen.drawing, pen.amp)
            pen.cv.paper(raster(pen.cv.W, pen.cv.H, strokes=[(p, False)], lw=pen.lw * 1.7))
