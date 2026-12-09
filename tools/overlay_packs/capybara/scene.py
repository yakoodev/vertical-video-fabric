"""'Starting soon' scene: autumn hot spring at golden hour.

Drawn at 320x180, shown at x6 (1920x1080). Seamless 10 s loop: every moving
thing is a function of t mod its period, and all periods divide 10 s.

Story of the loop: Yuzu soaks with a tangerine on its head, its scarf hung on
the stone lantern. Leaves fall from the maple; one lands right next to it —
it glances at it, chews a bit, gets drowsy, eyes close for a moment, flicks an
ear and is back to calm. Birds cross once. Steam drifts. The lantern flickers.
"""
from __future__ import annotations

import math

import numpy as np

import pix
import font
import capy
from pal import C

W, H = 320, 180
LOOP = 10.0

INK, BARK, COCOA, CAR, RUST, PUMP, OCH, CREAM = (C[n] for n in (
    "ink", "bark", "cocoa", "caramel", "rust", "pumpkin", "ochre", "cream"))
STONE, TAUPE, DEEP, COOL = C["stone"], C["taupe"], C["deep"], C["cool"]

WATER_Y = 128          # waterline at the capybara
CAPY_CX = 216          # the hero: big, right of centre
CAPY_X, CAPY_Y = CAPY_CX - capy.BCX, WATER_Y - capy.BATH_WATERLINE   # sprite top-left
TITLE_SCALE = 2        # sign lettering (x2 of the 7 px font): the sign must not out-shout the capybara
rng = np.random.RandomState(7)


# ---------------------------------------------------------------- static parts
def bands(img, stops, y0=0, dz=3):
    """Horizontal colour bands with a short ordered-dither seam between them."""
    h, w = img.shape
    ys = np.arange(h)
    for (ya, ca), (yb, cb) in zip(stops, stops[1:]):
        for y in range(max(ya, 0), min(yb, h)):
            img[y, :] = ca
        # dither seam into the next band
        for k, y in enumerate(range(yb - dz, yb)):
            if 0 <= y < h:
                lvl = (k + 1) / (dz + 1)
                row = pix.bayer((1, w), lvl, oy=y)[0]
                img[y, row] = cb
    ya, ca = stops[-1]
    img[max(0, ya):, :] = ca
    return img


SUN = (266.5, 94.5, 24)     # low sun right behind the capybara's shoulder: its backlight
MOON = (270.5, 44.5, 11)
STARS = [(214, 8), (232, 30), (246, 14), (262, 6), (288, 20), (301, 9), (310, 36), (226, 52), (296, 58),
         (250, 62), (312, 70), (206, 40), (182, 46), (160, 58), (120, 70), (150, 84), (196, 72), (306, 84)]


def sky(img, layout='day'):
    if layout == 'night':
        # real night: dark top (bark) sinking into stone, a thin haze at the horizon
        bands(img, [(0, BARK), (58, STONE), (200, STONE)], dz=10)
        for y in range(80, 112):
            lvl = 0.3 * (y - 80) / 32
            row = pix.bayer((1, W), lvl, oy=y)[0]
            img[y, row] = TAUPE
        mx, my, mr = MOON
        moon = pix.ellipse(W, H, mx, my, mr, mr)
        halo = pix.ellipse(W, H, mx, my, mr + 5, mr + 5) & ~moon
        img[halo & pix.bayer(img.shape, 0.3)] = TAUPE
        img[moon] = CREAM
        img[pix.far_side(moon, 2, 2)] = OCH
        for (dx, dy) in ((-4, -3), (-3, -3), (2, 1), (-5, 3), (3, -5)):      # craters
            img[int(my) + dy, int(mx) + dx] = OCH
        for i, (x, y) in enumerate(STARS):                       # few, hand-placed, two sizes
            img[y, x] = CREAM if i % 3 else TAUPE
            if i in (2, 9):
                img[y - 1, x] = img[y + 1, x] = img[y, x - 1] = img[y, x + 1] = TAUPE
        for (x, y, n) in ((204, 24, 40), (150, 34, 26)):          # thin night clouds
            pix.hline(img, x + n // 4, x + n // 2 + 6, y - 1, STONE)
            pix.hline(img, x, x + n, y, STONE)
            pix.hline(img, x + 5, x + n - 4, y + 1, INK)
        return img
    bands(img, [(0, TAUPE), (14, CREAM), (62, OCH), (200, OCH)], dz=5)
    sx, sy, sr = SUN
    sun = pix.ellipse(W, H, sx, sy, sr, sr)
    img[sun] = CREAM
    halo = pix.ellipse(W, H, sx, sy, sr + 5, sr + 5) & ~sun & (img == OCH)
    img[halo & pix.bayer(img.shape, 0.5)] = CREAM
    # long flat clouds: cream tops, taupe bellies (hand-placed rows)
    for (x, y, n) in ((214, 22, 46), (40, 30, 28), (282, 46, 30), (140, 12, 24)):
        # sunset-lit: cream crown on top, ochre body, pumpkin underside
        top = CREAM if y < 14 else OCH
        pix.hline(img, x + n // 3, x + n // 3 + n // 4, y - 3, top)
        pix.hline(img, x + n // 4, x + n // 2 + 6, y - 2, top)
        pix.hline(img, x + 4, x + n - 6, y - 1, OCH)
        pix.hline(img, x, x + n, y, OCH)
        pix.hline(img, x + 2, x + n - 1, y + 1, PUMP)
        pix.hline(img, x + 7, x + n - 5, y + 2, PUMP)
    return img


def ridge(seed, base, amp, freq):
    r = np.random.RandomState(seed)
    xs = np.arange(W)
    ph = r.rand(3) * 6.28
    y = (base + amp * np.sin(xs * freq + ph[0]) + amp * 0.45 * np.sin(xs * freq * 2.7 + ph[1])
         + amp * 0.2 * np.sin(xs * freq * 6.1 + ph[2]))
    return np.round(y).astype(int)


def hills(img, layout='day'):
    far = ridge(3, 92, 6, 0.018)
    near = ridge(11, 108, 5, 0.026)
    FAR, NEAR = (STONE, BARK) if layout == 'night' else (TAUPE, STONE)
    for x in range(W):
        img[far[x]:, x] = FAR
        img[near[x]:, x] = NEAR
    # autumn forest on the near ridge: small round crowns along the crest
    r = np.random.RandomState(5)
    x = 0
    while x < W:
        w_ = r.randint(3, 10)
        if r.rand() < 0.3:          # gaps: bare hillside between groves
            x += w_ + r.randint(2, 9)
            continue
        y = near[min(W - 1, x + w_ // 2)]
        hgt = r.uniform(2.0, 4.5)
        m = pix.ellipse(W, H, x + w_ / 2, y + 1.5, w_ / 2 + 0.4, hgt)
        c = (RUST, BARK, RUST, BARK, PUMP)[r.randint(0, 5)]
        if layout == 'night' and c == BARK:
            c = STONE
        img[m] = c
        if c != BARK:
            img[pix.far_side(m, 1, 1) & m] = BARK if layout != 'night' else INK
        x += w_ - 1
    # tree-top bumps on the far ridge, irregular spacing
    r2 = np.random.RandomState(8)
    x = 1
    while x < W - 3:
        y = far[x]
        img[y - 1, x:x + 3] = FAR
        if r2.rand() < 0.6:
            img[y - 2, x + 1] = FAR
        x += r2.randint(4, 12)
    return img


def rock(img, cx, cy, rx, ry, leaves=0, r=None):
    m = pix.superellipse(W, H, cx + 0.5, cy + 0.5, rx, ry, 2.3)
    edge = pix.outline4(m)
    img[edge] = BARK
    img[m] = TAUPE
    img[pix.far_side(m, 2, 2)] = STONE
    hl = pix.far_side(m, -1, -1) & ~pix.far_side(m, 1, 1)
    hl &= pix.grid(W, H)[1] < cy - ry * 0.3
    img[hl & (pix.grid(W, H)[0] < cx)] = CREAM
    if leaves and r is not None:
        ys, xs = np.nonzero(m & ~pix.far_side(m, 0, 2))
        for _ in range(leaves):
            i = r.randint(0, len(ys))
            img[ys[i], xs[i]] = (RUST, PUMP, OCH)[r.randint(0, 3)]
    return m


def pool_mask():
    m = pix.superellipse(W, H, 228.5, 158.5, 114, 35, 2.4)
    return m


def ground(img):
    # earth bank on the left and under everything
    g = np.zeros((H, W), bool)
    g[121:, :] = True
    img[g] = COCOA
    # fallen-leaf carpet: a few small clusters, mostly near the trunk
    r = np.random.RandomState(21)
    for _ in range(70):
        x = int(abs(r.normal(0, 55)))
        y = r.randint(126, H - 2)
        if x >= W - 3:
            continue
        c = (RUST, PUMP, OCH, RUST)[r.randint(0, 4)]
        shape = (["##.", ".##"], ["##", "#."], [".##", "##."], ["##"])[r.randint(0, 4)]
        pix.stamp(img, shape, x, y, {'#': c})
    # soil darkens toward the bottom edge (dithered steps)
    for y in range(160, H):
        lvl = (y - 160) / 30
        img[y, :][pix.bayer((1, W), lvl, oy=y)[0] & (img[y, :] == COCOA)] = BARK
    # darker band right under the far rim
    return img


def trunk(img):
    # tapered trunk with roots
    for y in range(28, 150):
        t = (y - 28) / 122
        half = int(round(6 + 3 * t + (4 if y > 140 else 0) + (2 if y > 146 else 0)))
        cx = 18 + int(round(2 * math.sin(y * 0.05)))
        x0, x1 = cx - half, cx + half
        img[y, x0:x1 + 1] = COCOA
        img[y, x0] = INK
        img[y, x1] = INK
        img[y, x0 + 1] = CAR if y % 9 else COCOA          # lit edge
        img[y, x1 - 2:x1] = BARK                          # shade side
        # bark grain: broken vertical strokes
        for gx in (cx - 2, cx + 2):
            if (y * 7 + gx) % 11 < 6:
                img[y, gx] = BARK
    # knot hole
    pix.stamp(img, [".##.", "#bb#", "#bb#", ".##."], 15, 92, capy.KEY)
    return img


def branch(img):
    pts = [(20, 40), (60, 30), (110, 22), (160, 18), (196, 19)]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        for d in (-1, 0, 1):
            pix.line(img, x0, y0 + d, x1, y1 + d, COCOA)
        pix.line(img, x0, y0 - 2, x1, y1 - 2, INK)
        pix.line(img, x0, y0 + 2, x1, y1 + 2, INK)
        pix.line(img, x0, y0 + 1, x1, y1 + 1, BARK)
    # twig
    pix.line(img, 150, 18, 160, 10, INK)
    pix.line(img, 175, 18, 186, 26, INK)
    return img


CANOPY = [  # (cx, cy, r) clumps, back to front
    (30, 4, 22), (6, 18, 16), (58, 0, 20), (88, 6, 17), (116, 2, 16), (140, 6, 13),
    (162, 4, 11), (184, 10, 8), (44, 26, 13), (20, 34, 11), (72, 22, 12), (100, 18, 10),
    (126, 16, 9), (150, 14, 7), (196, 14, 5),
]


def canopy(img, under=False):
    union = np.zeros((H, W), bool)
    r = np.random.RandomState(9)
    layer = np.zeros((H, W), np.uint8)
    for (cx, cy, rad) in CANOPY:
        m = pix.ellipse(W, H, cx + 0.5, cy + 0.5, rad, rad * 0.8)
        # bumpy edge: knock out / add a few pixels on the rim for a leafy outline
        rim = pix.inner_edge(m)
        ys, xs = np.nonzero(rim)
        knock = r.rand(len(ys)) < 0.25
        m[ys[knock], xs[knock]] = False
        edge = pix.outline4(m) & (layer > 0)
        layer[edge] = BARK
        layer[m] = RUST
        layer[pix.far_side(m, -3, -3) & m] = PUMP
        layer[pix.far_side(m, -1, -1) & ~pix.far_side(m, -2, -2) & m & (pix.grid(W, H)[1] < cy)] = OCH
        layer[pix.far_side(m, 2, 3) & m] = BARK
        union |= m
    # scattered single leaves inside the crown
    ys, xs = np.nonzero(union & (layer == RUST))
    pick = r.rand(len(ys)) < 0.06
    layer[ys[pick], xs[pick]] = PUMP
    o = pix.outline4(union)
    layer[o] = BARK
    np.copyto(img, layer, where=layer > 0)
    return union


def lantern(img, x, y):
    """Stone lantern (toro), built from blocks. (x, y) = top-left of a 24x46
    cell. Returns the window rect (x0, y0, x1, y1)."""
    L = np.zeros((H, W), np.uint8)

    def block(x0, y0, x1, y1):
        m = pix.rect(W, H, x + x0, y + y0, x + x1, y + y1)
        L[pix.outline4(m) & (L == 0)] = INK
        L[m] = TAUPE
        L[pix.far_side(m, 3, 0)] = STONE
        L[pix.far_side(m, 0, 1) & m] = STONE
        return m

    # finial
    fm = pix.ellipse(W, H, x + 12, y + 2.5, 2.4, 2.4)
    L[pix.outline4(fm)] = INK
    L[fm] = TAUPE
    L[pix.far_side(fm, 1, 1)] = STONE
    # roof: widening rows with flicked-up eave tips
    for k in range(7):
        half = 3 + k * 1.6
        x0, x1 = int(x + 12 - half), int(x + 12 + half)
        L[y + 5 + k, x0:x1 + 1] = TAUPE
        L[y + 5 + k, x0] = INK
        L[y + 5 + k, x1] = INK
        L[y + 5 + k, x1 - 3:x1] = STONE
    L[y + 4, x + 10:x + 15] = INK
    L[y + 12, x:x + 25] = INK
    L[y + 11, x - 1] = INK
    L[y + 11, x + 25] = INK
    # fire box
    block(5, 13, 19, 24)
    win = (x + 8, y + 15, x + 16, y + 22)
    L[win[1] - 1:win[3] + 1, win[0] - 1:win[2] + 1] = INK
    # platform, post, base
    block(3, 25, 21, 28)
    block(8, 29, 16, 40)
    block(4, 41, 20, 45)
    np.copyto(img, L, where=L > 0)
    return win


img_last_end = [0, 0]


def sign_board(img, title_lines, x, y, pad=5, gap=3, k=TITLE_SCALE):
    """Wooden board with hand-pixel lettering. Returns (x0, y0, x1, y1)."""
    LH = 7 * k                                                   # cap height
    masks = [font.big_mask(s, k)[:LH + k] for s in title_lines]  # caps only (+ rows for desc.)
    tw = max(m.shape[1] for m in masks)
    th = sum(LH for _ in masks) + gap * (len(masks) - 1)
    bw, bh = tw + pad * 2 + 2, th + pad * 2 + 2
    x0, y0, x1, y1 = x, y, x + bw, y + bh
    # planks
    img[y0:y1, x0:x1] = COCOA
    for py in range(y0, y1):
        kk = (py - y0) % 13
        if kk == 0:
            img[py, x0:x1] = BARK
        elif kk == 1:
            img[py, x0:x1] = CAR
    # grain: long thin strokes, hand-ish
    r = np.random.RandomState(13)
    for _ in range(20):
        gy = r.randint(y0 + 2, y1 - 2)
        gx = r.randint(x0 + 2, x1 - 20)
        n = r.randint(6, 20)
        img[gy, gx:gx + n] = BARK
    # frame
    img[y0, x0:x1] = INK
    img[y1 - 1, x0:x1] = INK
    img[y0:y1, x0] = INK
    img[y0:y1, x1 - 1] = INK
    img[y0 + 1, x0 + 1:x1 - 1] = CAR
    img[y1 - 2, x0 + 1:x1 - 1] = BARK
    # chipped corners (deliberately not perfect)
    img[y0, x0] = 0
    img[y0, x1 - 1] = 0
    img[y1 - 1, x1 - 1] = 0
    img[y1 - 1, x1 - 2] = INK
    # nails
    for nx, ny in ((x0 + 3, y0 + 3), (x1 - 4, y0 + 3), (x0 + 3, y1 - 4), (x1 - 4, y1 - 4)):
        img[ny, nx] = TAUPE
    # lettering
    ty = y0 + pad + 1
    for m in masks:
        mm = m[:LH]
        tx = x0 + (bw - mm.shape[1]) // 2
        L = np.zeros((H, W), bool)
        L[ty:ty + LH, tx:tx + mm.shape[1]] = mm
        out = pix.outline4(L)
        shadow = pix.shift(L | out, 1, 1) & ~(L | out)
        img[shadow] = BARK
        img[out] = INK
        img[L] = CREAM
        # lower third of each letter in ochre: printed-sign feel, no gradient
        low = L & (pix.grid(W, H)[1] >= ty + (LH * 2) // 3)
        img[low] = OCH
        last = (tx + mm.shape[1], ty + LH)
        ty += LH + gap
    img_last_end[:] = last
    return (x0, y0, x1, y1)


def name_tag(img, text, cx, y):
    """Small wooden ema-style plaque with the channel name. Returns rect."""
    m = font.text_mask(text)
    tw = m.shape[1]
    bw, bh = tw + 12, 15
    x0 = cx - bw // 2
    x1 = x0 + bw
    y0, y1 = y, y + bh
    mask = np.zeros((H, W), bool)
    mask[y0:y1, x0:x1] = True
    # roof-cut top corners
    for k in range(3):
        mask[y0 + k, x0:x0 + 3 - k] = False
        mask[y0 + k, x1 - 3 + k:x1] = False
    img[pix.outline4(mask)] = INK
    img[mask] = OCH
    img[pix.far_side(mask, 0, 1)] = PUMP
    img[pix.far_side(mask, 0, -1) & mask] = CREAM
    # cord hole
    img[y0 + 2, cx] = INK
    # text
    tx = x0 + 6
    ty = y0 + 4
    T = np.zeros((H, W), bool)
    T[ty:ty + font.H, tx:tx + tw] = m
    img[T] = INK
    return (x0, y0, x1, y1)


def rope(img, x, y0, y1):
    for y in range(y0, y1):
        img[y, x] = OCH if (y % 3) else COCOA


# ---------------------------------------------------------------- moving parts
LEAF_SHAPES = [   # a tumbling leaf: face, turning, edge-on, other face ('s' = stem)
    ["..##.", ".####", "####.", ".##..", "s...."],
    [".##..", "####.", ".####", "..##.", "....s"],
    [".....", "...##", "####.", "s....", "....."],
    ["s....", ".##..", "####.", ".####", "..##."],
]


def leaf_sprite(frame, color):
    m = LEAF_SHAPES[frame % 4]
    return pix.from_ascii(m, {'#': color, 's': BARK})


def blit_leaf(img, x, y, frame, color, below=None):
    s = leaf_sprite(frame, color)
    # 1 px darker contour on its own shading side so the leaf reads on any bg
    if below is None:
        pix.blit(img, s, x, y)


# falling leaves: (x0, y0, drift px/s, sway amp, sway period, fall speed px/s,
#                  phase s, colour, end_y)
LEAVES = [
    (70, 30, 6, 7, 2.5, 22, 0.0, PUMP, 168),
    (130, 20, 4, 9, 5.0, 16, 3.3, OCH, 150),
    (40, 40, 9, 5, 2.0, 26, 6.1, RUST, 172),
    (160, 18, 3, 6, 2.5, 18, 1.7, RUST, 147),
    (100, 26, 5, 8, 5.0, 20, 7.9, PUMP, 165),
    (20, 46, 7, 4, 2.0, 24, 4.6, OCH, 176),
]

# the hero leaf: lands on the water right of the capybara at t = 4.8 s
HERO = dict(x0=262, y0=14, land=4.8, t0=0.6, color=PUMP)


def leaf_pos(L, t):
    x0, y0, drift, amp, per, vy, ph, col, endy = L
    u = (t + ph) % LOOP
    y = y0 + vy * u
    if y > endy:
        return None
    x = x0 + drift * u + amp * math.sin(2 * math.pi * u / per)
    fr = int(u * 6) % 4
    return int(round(x)), int(round(y)), fr, col


def hero_leaf(t):
    """Returns (x, y, frame, state) with state 'fall' | 'float' | None."""
    land, t0 = HERO['land'], HERO['t0']
    land_x, land_y = 272, WATER_Y + 6
    if t < t0:
        return None
    if t < land:
        k = (t - t0) / (land - t0)
        y = HERO['y0'] + (land_y - HERO['y0']) * k
        x = land_x - 18 * (1 - k) + 6 * math.sin(2 * math.pi * (t - t0) / 2.0) * (1 - k)
        return int(round(x)), int(round(y)), int(t * 6) % 4, 'fall'
    if t < 9.4:   # floats, drifting slowly away, then sinks out of sight
        x = land_x + (t - land) * 3.0
        return int(round(x)), land_y, 2 if int(t * 2) % 2 else 0, 'float'
    return None


def steam(img, t, x, y, phase, period=5.0, rise=40, length=12):
    """A puff of steam: solid cream core with a dithered rim. It rises, swells,
    the core shrinks away and only the dithered rim is left before it goes."""
    u = ((t + phase) % period) / period
    yy = y - rise * u
    xx = x + 3 * math.sin(2 * math.pi * (u + phase / period))
    r = 2.0 + length * 0.45 * u
    outer = pix.ellipse(W, H, xx, yy, r, r * 0.6)
    core_r = r * (0.8 - u)
    core = pix.ellipse(W, H, xx, yy, core_r, core_r * 0.6) if core_r > 0.8 else np.zeros_like(outer)
    dens = 0.5 if u < 0.7 else 0.5 * (1 - (u - 0.7) / 0.3)
    rim = outer & ~core & pix.bayer(outer.shape, dens)
    keep = img != INK
    img[(core | rim) & keep] = CREAM


def ripple(img, cx, cy, age, max_age=1.6, rmax=16, color=COOL, pool=None, r0=4):
    if age < 0 or age > max_age:
        return
    k = age / max_age
    rx = r0 + rmax * k
    ry = rx * 0.28
    m = pix.ellipse(W, H, cx + 0.5, cy + 0.5, rx, max(1.0, ry))
    ring = m & ~pix.erode4(m)
    if k > 0.5:
        ring &= pix.checker(ring.shape)
    if pool is not None:
        ring &= pool
    img[ring] = color if k < 0.6 else DEEP if color == CREAM else color


def birds(img, t, color=STONE):
    # three birds cross once per loop, high in the sky
    for i, (dy, dx) in enumerate(((0, 0), (5, -9), (-3, -16))):
        x = int(-30 + (t / LOOP) * (W + 60)) + dx
        y = 34 + dy + int(round(1.5 * math.sin(2 * math.pi * t / 2.5 + i)))
        up = (int(t * 8) + i) % 2
        rows = ["#.#", ".#."] if up else [".#.", "#.#"]
        rows = ["##.##", "..#.."] if up else ["#...#", ".#.#.", "..#.."]
        pix.stamp(img, rows, x, y, {'#': color})


# ---------------------------------------------------------------- capybara timeline
def capy_state(t):
    s = dict(eyes='calm', mouth='calm', ear_l=0, ear_r=0, look=0, bob=0, tilt=0)
    q = (t % 2.5)
    s['bob'] = 1 if 1.25 <= q < 2.5 else 0
    if 1.25 <= q < 1.45 or q < 0.2:
        s['tilt'] = 1 if s['bob'] else -1
    # glance at the leaf that lands next to it
    if 4.9 <= t < 6.3:
        s['eyes'] = 'side'
    # chewing
    if 2.6 <= t < 4.3:
        s['mouth'] = 'chew' if int((t - 2.6) / 0.2) % 2 == 0 else 'calm'
    # blinks
    for a, b in ((1.5, 1.65), (6.6, 6.72), (6.85, 6.97)):
        if a <= t < b:
            s['eyes'] = 'blink'
    # drowsy: eyes shut for a moment, then back to calm
    if 7.9 <= t < 9.2:
        s['eyes'] = 'blink'
    if 8.4 <= t < 8.6:
        s['ear_r'] = 1
    if 5.5 <= t < 5.62 or 9.6 <= t < 9.72:
        s['ear_l'] = 1
    return s


# ---------------------------------------------------------------- assemble
class Scene:
    def __init__(self, title=("STARTING", "SOON"), username="username", sky="day"):
        self.sky = sky          # sky layout: 'day' (sunset) | 'night' (dark sky, moon) — see pal.SKY_LAYOUT
        self.title = title
        self.username = username
        self.pool = pool_mask()
        self._build_static()

    def _build_static(self):
        bg = pix.canvas(W, H)
        sky(bg, self.sky)
        hills(bg, self.sky)
        ground(bg)
        pool = self.pool
        # back rim shadow + water body
        bg[pix.outline4(pool)] = BARK
        bg[pool] = DEEP
        self.back = bg.copy()

        fg = pix.canvas(W, H)       # things in front of the water/capybara
        r = np.random.RandomState(4)
        # back rim rocks (behind the capybara)
        mid = pix.canvas(W, H)
        for (cx, cy, rx, ry) in ((118, 136, 7, 6), (130, 129, 8, 5), (147, 125, 9, 5), (166, 123, 8, 4),
                                 (184, 122, 7, 4), (262, 122, 8, 4), (278, 123, 8, 4), (318, 126, 8, 5)):
            rock(mid, cx, cy, rx, ry, leaves=2, r=r)
        self.mid = mid
        # front rim rocks: the pool runs off the bottom edge, rocks only frame the corners
        for (cx, cy, rx, ry) in ((112, 150, 9, 8), (122, 166, 12, 9), (146, 177, 15, 7), (178, 181, 13, 5),
                                 (236, 182, 14, 5), (317, 150, 7, 8)):
            rock(fg, cx, cy, rx, ry, leaves=3, r=r)
        # the big rock in the right corner, with the scarf laid over it (clearly the mascot's scarf)
        RK = (286, 167, 27, 13)
        rm = rock(fg, *RK, leaves=0, r=r)
        ys, xs = np.nonzero(rm)
        crown = {x: int(ys[xs == x].min()) for x in np.unique(xs)}
        capy.scarf_draped(fg, W, H, 283, lambda x: crown.get(x, RK[1]) + 1, 19)
        # tree in front of everything on the left
        tree = pix.canvas(W, H)
        trunk(tree)
        branch(tree)
        self.canopy_mask = canopy(tree)
        self.tree = tree
        # stone lantern on the back bank
        lan = pix.canvas(W, H)
        rock(lan, 304, 131, 15, 6, leaves=3, r=r)
        self.win = lantern(lan, 292, 82)
        self.lantern = lan
        self.fg = fg
        # sign + name tag hanging from the branch (smaller than the capybara on purpose)
        sg = pix.canvas(W, H)
        bx0, by0, bx1, by1 = sign_board(sg, self.title, 36, 44)
        self.sign_rect = (bx0, by0, bx1, by1)
        self.title_end = tuple(img_last_end)
        rope(sg, bx0 + 8, 34, by0)
        rope(sg, bx1 - 9, 24, by0)
        cx = (bx0 + bx1) // 2
        rope(sg, cx, by1, by1 + 5)
        name_tag(sg, self.username, cx, by1 + 5)
        self.sign = sg

    def water(self, img, t):
        pool = self.pool
        # far-side glow: band of light water under the back rim
        ys, xs = np.nonzero(pool)
        top = np.full(W, 999)
        np.minimum.at(top, xs, ys)
        for x in range(W):
            if top[x] < 999:
                y0 = top[x]
                img[y0, x] = STONE
                img[y0 + 1, x] = COOL
                if (x // 3) % 2 == 0:
                    img[y0 + 2, x] = COOL
        # shimmering sky reflections: short dashes that slide back and forth
        r = np.random.RandomState(2)
        for i in range(34):
            x = r.randint(112, 330)
            y = r.randint(WATER_Y + 4, 178)
            n = r.randint(3, 9)
            per = (2.5, 5.0)[i % 2]
            dx = int(round(2 * math.sin(2 * math.pi * (t / per + r.rand()))))
            c = COOL if y > WATER_Y + 12 else CREAM
            for k in range(n):
                xx = x + dx + k
                if 0 <= xx < W and pool[y, xx]:
                    img[y, xx] = c

    def flicker(self, t):
        # deterministic flicker pattern, 10 fps, loops with the scene
        seq = "1111011111101111111110111101111111111011"
        return seq[int(t * 4) % len(seq)] == '1'

    def frame(self, t: float) -> np.ndarray:
        img = self.back.copy()
        birds(img, t, TAUPE if self.sky == 'night' else STONE)
        self.water(img, t)
        # rings around the capybara's neck
        for k in range(2):
            ripple(img, CAPY_CX, WATER_Y + 2, (t + k * 1.25) % 2.5, max_age=2.4, rmax=26, pool=self.pool, r0=36)
        # tea tray floating
        tb = 1 if (t % 2.5) >= 0.6 and (t % 2.5) < 1.85 else 0
        tray = [
            "..........#####.......",
            ".........#wwwww#......",
            "..##.....#rrrrr#......",
            ".#ww#....#wwwww#......",
            ".#ww#....#wwwwo#......",
            "######################",
            "#aaaaaaaaaaaaaaaaaaaac#",
            ".#cccccccccccccccccc#.",
            "..##################..",
        ]
        pix.stamp(img, tray, 138, WATER_Y + 12 + tb, capy.KEY)
        steam(img, t, 150, WATER_Y + 8 + tb, 0.4, period=2.5, rise=12, length=4)
        # back rocks
        pix.blit(img, self.mid, 0, 0)
        # steam off the water (several puffs, staggered)
        for (sx, sy, ph) in ((132, 140, 0.0), (172, 150, 1.7), (272, 142, 3.4), (300, 150, 2.6),
                             (160, 166, 4.2)):
            steam(img, t, sx, sy, ph, period=5.0, rise=34, length=15)
        # capybara
        s = capy_state(t)
        sp = capy.bath_big(**s)
        layer = pix.canvas(W, H)
        pix.blit(layer, sp, CAPY_X, CAPY_Y)
        under = np.zeros((H, W), bool)
        under[WATER_Y + 1 + s['bob'] * 0:, :] = True
        layer_vis = layer.copy()
        layer_vis[under] = 0
        np.copyto(img, layer_vis, where=layer_vis > 0)
        # soft shadow of the body just under the surface
        sub = (layer > 0) & under & self.pool
        subrow = sub & (pix.grid(W, H)[1] < WATER_Y + 6)
        img[subrow & pix.checker(sub.shape)] = STONE
        # waterline highlight hugging the neck
        wl = (layer > 0) & self.pool
        rowmask = np.zeros_like(wl)
        rowmask[WATER_Y + 1, :] = True
        ys, xs = np.nonzero(wl & rowmask)
        if len(xs):
            x0, x1 = xs.min() - 2, xs.max() + 2
            for xx in range(x0, x1 + 1):
                img[WATER_Y + 1, xx] = CREAM if (xx + int(t * 4)) % 4 else COOL
        # hero leaf
        hl = hero_leaf(t)
        if hl:
            x, y, fr, st = hl
            pix.blit(img, leaf_sprite(fr, PUMP), x, y)
            if st == 'float':
                ripple(img, x + 2, y + 2, t - HERO['land'], max_age=1.4, rmax=10, color=CREAM, pool=self.pool)
        # lantern (window light flickers)
        pix.blit(img, self.lantern, 0, 0)
        x0, y0, x1, y1 = self.win
        on = self.flicker(t)
        img[y0:y1, x0:x1] = OCH if on else PUMP
        img[y0 + 1:y1 - 1, x0 + 2:x1 - 2] = CREAM if on else OCH
        img[y0:y1, x0 + 3] = INK          # window bar

        # front rocks
        pix.blit(img, self.fg, 0, 0)
        # tree + sign
        pix.blit(img, self.tree, 0, 0)
        pix.blit(img, self.sign, 0, 0)
        # falling leaves (in front of everything)
        for L in LEAVES:
            p = leaf_pos(L, t)
            if p:
                x, y, fr, col = p
                pix.blit(img, leaf_sprite(fr, col), x, y)
        # 'SOON...' dots: appear one by one, 2 s cycle
        n = int((t % 2.0) / 0.5)
        ex, ey = self.title_end
        for k in range(n):
            dx = ex + 2 + k * 5
            dy = ey - 3
            pix.stamp(img, ["####", "#wo#", "#oo#", "####"], dx - 1, dy - 1, capy.KEY)
        return img
