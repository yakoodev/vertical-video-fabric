"""Надписи от руки — свой алфавит набора «котёнок» (никаких шрифтов).

Каждая буква — осевые штрихи, расставленные вручную (сплайны через точки, как у персонажа).
Из одного скелета два начертания:

- style="fat"  — пухлые буквы для заголовков: штрих утолщается «фломастером» (толщина чуть гуляет
  вдоль штриха), силуэт обводится той же линией единой толщины, внутри — плашка ризо-краски
  со сдвигом (misregistration), всё кипит вместе с персонажем;
- style="pen"  — тонкая надпись одной линией (подписи, подводки, мелкие ярлыки).

Знаки: a–z, 0–9, ! ? . , : - ' _ + / и пробел. Прописные приводятся к строчным, неизвестные
знаки пропускаются (для ников с произвольными символами есть kit.label(..., font=True) — Caveat, OFL).

Единицы скелета: высота строчной = 100, базовая линия y=0, вверх — минус.
size в вызовах = высота строчной буквы в px выхода.

    from lettering import letter, measure, fit_size, block
    letter(pen, "starting soon", x=120, y=400, size=120, key="title")              # пухлая, розовая
    letter(pen, "the stream is", 126, 214, 40, style="pen", key="note")           # одной линией
    block(pen, "starting|soon", 120, 330, 130, key="title", t=t, wave=6)           # несколько строк
"""
from __future__ import annotations

import math

import cv2
import numpy as np

from riso import SS, Mask, boil, key_seed, raster, spline

ASC, DESC = -168, 64


def D(x, y):
    return ("dot", x, y)


def C(pts):
    return ("closed", pts)


_BOWL_R = [(10, -62), (30, -91), (56, -96), (78, -72), (81, -42), (67, -12), (43, -1), (21, -10), (10, -28)]
_BOWL_L = [(72, -66), (54, -93), (30, -96), (8, -74), (4, -42), (14, -12), (36, -1), (58, -11), (72, -34)]

GLYPHS = {
    "a": [[(73, -70), (55, -95), (30, -97), (7, -75), (3, -42), (14, -12), (37, -1), (60, -13), (73, -40)],
          [(75, -97), (74, -50), (77, -18), (90, -3)]],
    "b": [[(8, -168), (10, -90), (9, -2)], _BOWL_R],
    "c": [[(72, -72), (52, -95), (28, -94), (8, -70), (4, -42), (14, -12), (38, -1), (60, -8), (75, -26)]],
    "d": [_BOWL_L, [(74, -168), (73, -80), (75, -20), (87, -3)]],
    "e": [[(9, -48), (40, -52), (72, -60), (67, -85), (45, -98), (21, -89), (6, -62), (7, -32), (21, -8), (45, 0),
           (66, -8), (77, -24)]],
    "f": [[(64, -152), (47, -168), (29, -158), (23, -130), (23, -60), (25, -1)], [(2, -95), (27, -98), (54, -103)]],
    "g": [[(72, -70), (54, -95), (30, -97), (6, -75), (3, -44), (14, -15), (36, -5), (58, -15), (72, -40)],
          [(74, -97), (74, -30), (72, 28), (58, 56), (34, 63), (10, 48)]],
    "h": [[(8, -168), (10, -80), (9, -1)], [(10, -56), (28, -87), (52, -95), (70, -78), (73, -40), (75, -1)]],
    "i": [[(8, -96), (10, -45), (8, -1)], D(9, -146)],
    "j": [[(34, -96), (35, -20), (32, 34), (17, 58), (-4, 52)], D(35, -146)],
    "k": [[(8, -168), (10, -80), (9, -1)], [(68, -97), (42, -66), (13, -44, "c"), (46, -27), (72, -1)]],
    "l": [[(8, -168), (9, -90), (11, -30), (23, -5), (40, -4)]],
    "m": [[(8, -96), (9, -1)], [(9, -58), (24, -87), (45, -94), (60, -76), (62, -1)],
          [(62, -60), (78, -87), (99, -94), (114, -76), (117, -40), (119, -1)]],
    "n": [[(8, -96), (9, -1)], [(9, -56), (28, -87), (52, -95), (70, -76), (73, -40), (75, -1)]],
    "o": [C([(40, -98), (14, -84), (3, -50), (12, -16), (38, -1), (64, -14), (77, -48), (66, -84)])],
    "p": [[(8, -96), (10, -20), (9, 62)], _BOWL_R],
    "q": [_BOWL_L, [(74, -97), (73, -20), (75, 62)]],
    "r": [[(8, -96), (9, -1)], [(9, -54), (24, -83), (44, -96), (64, -87)]],
    "s": [[(63, -78), (46, -96), (24, -96), (10, -80), (15, -60), (36, -48), (58, -37), (63, -17), (47, -1),
           (23, -1), (5, -17)]],
    "t": [[(26, -150), (26, -60), (31, -18), (47, -2), (66, -9)], [(2, -95), (30, -98), (60, -103)]],
    "u": [[(8, -96), (8, -40), (17, -12), (38, -1), (60, -14), (72, -40)], [(73, -96), (73, -40), (76, -14), (88, -3)]],
    "v": [[(4, -96), (22, -48), (38, -2, "c"), (56, -50), (73, -98)]],
    "w": [[(4, -96), (16, -48), (29, -2, "c"), (45, -44), (57, -80, "c"), (70, -44), (86, -2, "c"), (100, -50),
           (113, -98)]],
    "x": [[(6, -96), (38, -48), (71, -1)], [(69, -97), (38, -48), (5, -1)]],
    "y": [[(6, -96), (22, -50), (40, -6)], [(75, -97), (55, -40), (37, 20), (19, 54), (-2, 58)]],
    "z": [[(8, -93), (69, -96, "c"), (8, -4, "c"), (74, -1)]],
    "0": [C([(42, -142), (15, -120), (5, -70), (15, -22), (42, -1), (69, -22), (80, -70), (69, -120)])],
    "1": [[(6, -106), (36, -141, "c"), (38, -70), (39, -1)]],
    "2": [[(8, -108), (26, -136), (52, -141), (72, -118), (66, -84), (36, -44), (8, -3, "c"), (40, -5), (78, -2)]],
    "3": [[(9, -124), (34, -141), (60, -132), (68, -104), (52, -80), (30, -73, "c"), (58, -64), (72, -38), (60, -10),
           (34, -1), (8, -15)]],
    "4": [[(52, -141), (27, -90), (4, -43, "c"), (44, -45), (86, -48)], [(60, -102), (60, -50), (61, -1)]],
    "5": [[(72, -141), (20, -138, "c"), (14, -80, "c"), (38, -92), (62, -80), (73, -50), (62, -16), (38, -1),
           (9, -13)]],
    "6": [[(64, -137), (36, -128), (14, -96), (6, -52), (16, -14), (40, -1), (64, -14), (72, -44), (60, -74),
           (36, -82), (13, -64)]],
    "7": [[(6, -138), (40, -141), (75, -138, "c"), (52, -80), (32, -1)]],
    "8": [C([(40, -141), (17, -126), (17, -98), (40, -78), (63, -96), (63, -124)]),
          C([(40, -78), (11, -58), (8, -26), (40, -1), (71, -24), (69, -58)])],
    "9": [[(68, -98), (52, -70), (30, -64), (10, -82), (8, -112), (24, -136), (48, -141), (68, -120), (72, -80),
           (64, -36), (44, -6), (15, -3)]],
    "!": [[(11, -164), (12, -100), (10, -50)], D(10, -5)],
    "?": [[(5, -128), (22, -157), (50, -159), (66, -132), (58, -100), (38, -78), (36, -50)], D(36, -5)],
    ".": [D(8, -5)],
    ",": [[(12, -8), (10, 10), (1, 24)]],
    ":": [D(8, -76), D(8, -7)],
    "-": [[(4, -50), (26, -55), (50, -52)]],
    "'": [[(9, -164), (6, -132)]],
    "_": [[(0, 16), (32, 18), (64, 15)]],
    "+": [[(4, -56), (34, -59), (64, -57)], [(34, -90), (35, -58), (33, -24)]],
    "/": [[(52, -154), (28, -70), (4, 10)]],
}
SPACE = 44


def _glyph(ch):
    return GLYPHS.get(ch) or GLYPHS.get(ch.lower())


def _extent(g):
    xs = []
    for st in g:
        if st[0] == "dot":
            xs += [st[1] - 4, st[1] + 4]
        else:
            pts = st[1] if st[0] == "closed" else st
            xs += [p[0] for p in spline(pts, st[0] == "closed", 4.0)]
    return min(xs), max(xs)


_EXT = {ch: _extent(g) for ch, g in GLYPHS.items()}


def _gap(style, weight):
    return weight * 100 + 12 if style == "fat" else 24


def measure(text, size, style="fat", weight=0.30, track=0.0):
    """Ширина строки в px (по скелету, без утолщения)."""
    s = size / 100.0
    x = 0.0
    gap = _gap(style, weight) + track
    last = 0.0
    for ch in text:
        if ch == " ":
            x += SPACE
            continue
        if not _glyph(ch):
            continue
        a, b = _EXT[ch if ch in _EXT else ch.lower()]
        last = x + (b - a)
        x = last + gap
    return last * s


def fit_size(text, max_w, size, style="fat", weight=0.30, track=0.0):
    """Уменьшает size, чтобы строка влезла в max_w px."""
    extra = weight * size if style == "fat" else 0
    w = measure(text, size, style, weight, track) + extra
    return size if w <= max_w else size * max_w / w


def _layout(text, x, y, size, style, weight, track, key, anchor, rot, jitter, bounce):
    """Раскладка: список (i, ch, штрихи в px холста). Вариация каждой буквы — от сида (key, позиция),
    от кадра к кадру не меняется: два «t» в слове разные, но каждое стоит на месте."""
    s = size / 100.0
    total = measure(text, size, style, weight, track)
    ox = x - (total / 2 if anchor == "c" else total if anchor == "r" else 0.0)
    gap = _gap(style, weight) + track
    cx = 0.0
    out = []
    ca, sa = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    for i, ch in enumerate(text):
        if ch == " ":
            cx += SPACE
            continue
        g = _glyph(ch)
        if not g:
            continue
        a, b = _EXT[ch if ch in _EXT else ch.lower()]
        rng = np.random.default_rng(key_seed("lt", key, i, ch))
        r = math.radians(rng.uniform(-3.2, 3.2) * jitter)
        sc = 1.0 + rng.uniform(-0.045, 0.045) * jitter
        dy = rng.uniform(-4.5, 4.5) * jitter + (bounce(i) / s if bounce else 0.0)
        mx = (b - a) / 2
        strokes = []
        for st in g:
            if st[0] == "dot":
                pts, kind = [(st[1], st[2])], "dot"
            elif st[0] == "closed":
                pts, kind = st[1], "closed"
            else:
                pts, kind = st, "open"
            q = []
            for p in pts:
                px = p[0] - a - mx + rng.uniform(-2.2, 2.2) * jitter
                py = p[1] + 48 + rng.uniform(-2.2, 2.2) * jitter
                px, py = (px * math.cos(r) - py * math.sin(r)) * sc, (px * math.sin(r) + py * math.cos(r)) * sc
                lx, ly = (cx + mx + px) * s, (py - 48 + dy) * s
                q.append((ox + lx * ca - ly * sa, y + lx * sa + ly * ca) + tuple(p[2:]))
            strokes.append((kind, q, float(rng.uniform(0, 6.28)), float(rng.uniform(0.6, 1.4))))
        out.append((i, ch, strokes))
        cx += (b - a) + gap
    return out, total


def _contours(big, x0, y0, step=3.0):
    """Контуры бинарной маски (масштаб SS) → сглаженные замкнутые ломаные в px холста."""
    cs, _ = cv2.findContours((big > 127).astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    out = []
    for c in cs:
        if len(c) < 14 * SS:
            continue
        p = c[:, 0, :].astype(np.float32)
        k = 4 * SS + 1
        ker = cv2.getGaussianKernel(k, 1.1 * SS)[:, 0]
        pad = np.concatenate([p[-k:], p, p[:k]], 0)
        sm = np.stack([np.convolve(pad[:, j], ker, mode="same") for j in (0, 1)], 1)[k:-k]
        sm = sm[::max(1, int(step * SS))]
        if len(sm) >= 5:
            out.append(sm / SS + np.array([x0, y0], np.float32) + 0.25)
    return out


def letter(pen, text, x, y, size, style="fat", key="t", fill="rose", fill_tint=None, ink="line", anchor="l",
           weight=0.30, track=0.0, rot=0.0, jitter=1.0, bounce=None, t=None, wave=0.0, wave_period=2.5,
           shadow=None, lw=None, knock=True):
    """Рисует строку. (x, y) — левый край (или центр/правый — anchor 'c'/'r') и базовая линия.
    fat: fill — краска плашки ('rose' | 'accent' | None — только бумага и контур), fill_tint — растр 0..1;
         shadow — None | (ink, tint): растровая тень-оттиск под буквой.
    pen: ink — краска линии ('line' | 'rose' | 'accent'), lw — толщина (по умолчанию pen.lw).
    wave>0 и t — буквы покачиваются волной (px), период wave_period с (10 с петли кратны 2.5).
    Возвращает ширину строки в px."""
    if wave and t is not None and bounce is None:
        def bounce(i):
            return wave * math.sin(2 * math.pi * t / wave_period - i * 0.55)
    lay, total = _layout(text, x, y, size, style, weight, track, key, anchor, rot, jitter, bounce)
    cv = pen.cv
    W, H = cv.W, cv.H
    d = pen.drawing
    if style == "pen":
        lw_ = lw or pen.lw
        strokes, dots = [], []
        for i, ch, sts in lay:
            for j, (kind, pts, _, _) in enumerate(sts):
                if kind == "dot":
                    rng = np.random.default_rng(key_seed("dot", key, i, j, d))
                    cx_, cy_ = pts[0][0] + rng.uniform(-.5, .5), pts[0][1] + rng.uniform(-.5, .5)
                    r = lw_ * 0.85
                    dots.append(np.array([(cx_ + r * math.cos(a), cy_ + r * 0.95 * math.sin(a))
                                          for a in np.linspace(0, 6.28, 9)[:-1]], np.float32))
                else:
                    closed = kind == "closed"
                    p = boil(spline(pts, closed, 2.0), closed, f"{key}/{i}/{j}", d, pen.amp * 0.8)
                    strokes.append((p, closed))
        cv.ink(raster(W, H, fills=dots, strokes=strokes, lw=lw_), ink)
        return total
    # ---- fat
    wpx = weight * size
    mr = pen.misreg.get(fill, (0, 0)) if fill else (0, 0)
    for i, ch, sts in lay:
        allp = np.array([p[:2] for _, pts, _, _ in sts for p in pts], np.float32)
        pad = wpx * 0.75 + pen.lw + 6
        x0 = int(math.floor(allp[:, 0].min() - pad))
        y0 = int(math.floor(allp[:, 1].min() - pad))
        x1 = int(math.ceil(allp[:, 0].max() + pad))
        y1 = int(math.ceil(allp[:, 1].max() + pad))
        big = np.zeros(((y1 - y0) * SS, (x1 - x0) * SS), np.uint8)
        for j, (kind, pts, ph, fr) in enumerate(sts):
            if kind == "dot":
                c = np.array(pts[0][:2], np.float32)
                rr = wpx * 0.56
                cv2.circle(big, tuple(np.round((c - [x0, y0]) * SS * 16).astype(int)), int(rr * SS * 16), 255, -1,
                           cv2.LINE_AA, shift=4)
                continue
            closed = kind == "closed"
            p = boil(spline(pts, closed, 2.0), closed, f"{key}/{i}/{j}", d, pen.amp * 0.5)
            n = len(p)
            u = np.linspace(0, 1, n)
            # фломастер: толщина чуть гуляет вдоль штриха, начало плотнее
            rad = wpx / 2 * (1.0 + 0.07 * np.sin(u * 6.28 * fr + ph) + (0.0 if closed else 0.06 * (1 - 2 * u)))
            pi = np.round((p - [x0, y0]) * SS * 16).astype(int)
            for q, r_ in zip(pi, rad):
                cv2.circle(big, (int(q[0]), int(q[1])), int(r_ * SS * 16), 255, -1, cv2.LINE_AA, shift=4)
        small = cv2.resize(big, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0

        def put(arr, ink_, tint=None, shift=(0, 0), paper=False):
            mk = cv._clip(Mask(arr, int(round(x0 + shift[0])), int(round(y0 + shift[1]))))
            if mk is None:
                return
            if paper:
                cv.paper(mk)
            else:
                cv.ink(mk, ink_, tint)

        if shadow:
            off = max(pen.lw * 1.6, size * 0.075)
            put(small, shadow[0], shadow[1], shift=(off, off))
        if knock:
            put(small, None, paper=True)
        if fill:
            put(small, fill, fill_tint, shift=mr)
        cs = [(boil(c, True, f"{key}/{i}/c{k}", d, pen.amp * 0.55), True) for k, c in enumerate(_contours(big, x0, y0))]
        m = raster(W, H, strokes=cs, lw=lw or pen.lw)
        if m is not None:
            cv.ink(m, ink)
    return total


def block(pen, text, x, y, size, key="t", leading=1.42, indent=0.0, **kw):
    """Несколько строк через «|». y — базовая линия первой строки; indent — сдвиг каждой следующей строки, px."""
    w = 0.0
    for i, ln in enumerate(text.split("|")):
        w = max(w, letter(pen, ln, x + i * indent, y + i * size * leading, size, key=f"{key}/{i}", **kw))
    return w
