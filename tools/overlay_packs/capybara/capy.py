"""The mascot: 'Yuzu' the capybara — built pixel by pixel on a 64x64 grid.

Character details (the things that make it *this* capybara):
- deadpan half-lidded eyes (capybara zen), big dark nose pad, two buck teeth;
- a notch in the left ear (old scuffle — deliberate imperfection);
- a tangerine on the head with one cold-accent leaf;
- a striped knitted scarf with a fringed tail.

Shapes are rasterised from simple implicit forms, then hand-authored ASCII
stamps put the face on top. Every part paints its own inner contour line so
overlaps read clearly; the outer silhouette gets one 4-connected ink line.
"""
from __future__ import annotations

import numpy as np

import pix
from pal import C

W = H = 64

INK, BARK, COCOA, CAR, RUST, PUMP, OCH, CREAM = (C[n] for n in (
    "ink", "bark", "cocoa", "caramel", "rust", "pumpkin", "ochre", "cream"))
COOL, DEEP, TAUPE, STONE = C["cool"], C["deep"], C["taupe"], C["stone"]


# ------------------------------------------------------------------ helpers
def part(img, mask, base, shadow=None, light=None, sh=(3, 3), li=(-2, -2),
         line=INK, dither_band=False):
    """Paint one body part: inner contour where it overlaps earlier parts,
    then base fill, light crescent top-left, shadow crescent bottom-right."""
    edge = pix.outline4(mask) & (img > 0)
    img[edge] = line
    img[mask] = base
    if light is not None:
        img[pix.far_side(mask, *li) & ~pix.far_side(mask, -li[0] - 1, -li[1] - 1) & mask] = base
        img[pix.far_side(mask, *li)] = light
    if shadow is not None:
        s = pix.far_side(mask, *sh)
        img[s] = shadow
        if dither_band:
            band = pix.far_side(mask, sh[0] + 2, sh[1] + 2) & ~s & pix.checker(mask.shape)
            img[band] = shadow
    return img


def finish(img):
    """Outer silhouette line + jaggy cleanup of that line."""
    sil = img > 0
    o = pix.outline4(sil)
    img[o] = INK
    return img


KEY = {
    '#': INK, 'b': BARK, 'c': COCOA, 'a': CAR, 'r': RUST, 'p': PUMP,
    'o': OCH, 'w': CREAM, 't': COOL, 'd': DEEP, 'g': TAUPE, 's': STONE,
}

EYES = {
    # 4 px wide eyes, drawn at (x, y) = top-left
    'calm':   ["####", ".##."],                 # half-lidded, the signature look
    'open':   [".##.", "#w##", "####", ".##."],
    'blink':  ["....", "####"],
    'sleep':  ["#..#", ".##."],
    'joy':    [".##.", "#..#"],
    'side':   ["####", "..##"],                 # half-lidded, glancing right
}

MUZZLE = {
    # wide nose pad with slit nostrils, split lip, two buck teeth (12 wide)
    'calm': [
        "..bbbbbbbb..",
        ".b#bbbbbb#b.",
        ".bb#bbbb#bb.",
        "..bbbbbbbb..",
        ".....##.....",
        "...##ww##...",
        ".....ww.....",
    ],
    'chew': [
        "..bbbbbbbb..",
        ".b#bbbbbb#b.",
        ".bb#bbbb#bb.",
        "..bbbbbbbb..",
        ".....##.....",
        "....#..#....",
        ".....##.....",
    ],
    'open': [
        "..bbbbbbbb..",
        ".b#bbbbbb#b.",
        ".bb#bbbb#bb.",
        "..bbbbbbbb..",
        "....#ww#....",
        "...#rwwr#...",
        "....#rr#....",
        ".....##.....",
    ],
    'sleep': [
        "..bbbbbbbb..",
        ".b#bbbbbb#b.",
        ".bb#bbbb#bb.",
        "..bbbbbbbb..",
        ".....##.....",
        "....#ww#....",
        "............",
    ],
}


# ------------------------------------------------------------------ parts
def head(img, cx, cy, eyes='calm', mouth='calm', ear_l=0, ear_r=0, look=0):
    """Capybara head: tall boxy block, tiny high ears, eyes near the top
    corners, a big blunt snout with a wide dark nose. (cx, cy) = centre."""
    top = cy - 13
    # ears first (behind head): tiny, set on the top corners
    for ex, lift, notch in ((cx - 10, ear_l, True), (cx + 11, ear_r, False)):
        em = pix.ellipse(W, H, ex + 0.5, top + 0.5 - lift, 3.1, 2.9)
        part(img, em, CAR, shadow=COCOA, sh=(1, 1))
        img[top - lift, ex] = BARK
        img[top - lift, ex + (1 if ex > cx else -1)] = BARK
        if notch:  # chipped ear — a scar from some old argument over a melon
            img[top - 2 - lift, ex - 1] = 0
            img[top - 2 - lift, ex - 2] = 0
    hm = pix.superellipse(W, H, cx + 0.5, cy, 13.5, 13.0, 3.2)
    part(img, hm, CAR, shadow=COCOA, sh=(3, 3))
    # soft inner highlight on the top-left (one row in from the line, dithered)
    gx, gy = pix.grid(W, H)
    hl = pix.far_side(hm, -2, -2) & ~pix.far_side(hm, -1, -1)
    hl &= (gy < cy - 7) & (gx < cx - 1) & (gx > cx - 12)
    img[hl & (img == CAR)] = OCH
    # cheek/jaw shading under the eyes
    for (dx, dy) in ((-11, 3), (-11, 4), (11, 4), (-10, 6), (10, 6)):
        if hm[cy + dy, cx + dx]:
            img[cy + dy, cx + dx] = COCOA
    # fur ticks (hand-placed, deliberately not symmetric)
    for (dx, dy) in ((-6, -9), (-5, -8), (5, -10), (8, -7), (-3, -11)):
        x, y = cx + dx, cy + dy
        if hm[y, x] and img[y, x] in (CAR, OCH):
            img[y, x] = COCOA
    # eyes: high and wide apart
    e = EYES[eyes]
    pix.stamp(img, e, cx - 10 + look, cy - 6, KEY)
    pix.stamp(img, e, cx + 7 + look, cy - 6, KEY)
    # snout
    pix.stamp(img, MUZZLE[mouth], cx - 6, cy + 1, KEY)
    return hm


def tangerine(img, cx, cy, tilt=0):
    m = pix.ellipse(W, H, cx + 0.5, cy + 0.5, 5.0, 4.4)
    part(img, m, PUMP, shadow=RUST, light=OCH, sh=(2, 2), li=(-1, -1))
    # peel dimples
    img[cy - 1, cx + 2] = OCH
    img[cy + 2, cx - 2] = RUST
    # stem + leaf (the one cold accent on the character)
    leaf = {0: [".##..", "####.", ".###"],
            1: ["..##.", ".###", "###."],
            -1: ["##...", "####.", ".##."]}[tilt]
    img[cy - 5, cx] = BARK
    pix.stamp(img, leaf, cx + 1, cy - 7, {'#': COOL})
    img[cy - 6, cx + 1] = DEEP
    return m


def scarf(img, cx, top, tail_dx=0, width=17, tail=True):
    """Knitted striped scarf around the neck."""
    outer = pix.ellipse(W, H, cx + 0.5, top - 3, width, 8.5)
    inner = pix.ellipse(W, H, cx + 0.5, top - 6, width - 1, 8.0)
    band = outer & ~inner & (pix.grid(W, H)[1] > top - 3)
    m = band
    if tail:
        tx = cx + 7 + tail_dx
        t = pix.rect(W, H, tx, top + 1, tx + 6, top + 13)
        # taper the tail end a touch
        t[top + 12, tx] = False
        m = m | t
    part(img, m, RUST, shadow=BARK, sh=(1, 2))
    # stripes: cream rows on band, knit ribs (every other column darker)
    ys, xs = np.nonzero(m)
    for y, x in zip(ys, xs):
        if img[y, x] == RUST and (x % 2 == 0):
            img[y, x] = RUST if (y % 3) else BARK
    if tail:
        for yy in (top + 4, top + 5, top + 9, top + 10):
            for xx in range(tx, tx + 6):
                if m[yy, xx]:
                    img[yy, xx] = CREAM if xx % 2 else OCH
        # fringe
        for xx in range(tx, tx + 6, 2):
            img[top + 13, xx] = RUST
            img[top + 14, xx] = BARK
    # band stripe follows the curve
    ys2, xs2 = np.nonzero(band)
    if len(ys2):
        for x in range(xs2.min(), xs2.max() + 1):
            col = ys2[xs2 == x]
            if len(col) >= 3:
                img[col.min() + 1, x] = CREAM if x % 2 else OCH
    return m


def paw(img, x, y):
    """Stubby front leg standing on the floor: a short pillar from the chest
    with its own contour, two toe notches at the bottom. (x, y) = top-left."""
    m = pix.capsule(W, H, x + 3, y - 4, x + 3, FLOOR - 3, 2.6)
    m &= pix.grid(W, H)[1] < FLOOR
    part(img, m, CAR, shadow=COCOA, sh=(1, 0), line=COCOA)
    img[FLOOR - 1, x + 2] = COCOA
    img[FLOOR - 1, x + 4] = COCOA


def arm(img, sx, sy, hx, hy):
    """Raised front leg: capsule from shoulder (sx,sy) to paw (hx,hy), paw pad
    facing the viewer. Painted in front of head/body with its own contour."""
    m = pix.capsule(W, H, sx + 0.5, sy + 0.5, hx + 0.5, hy + 0.5, 2.3)
    m |= pix.ellipse(W, H, hx + 0.5, hy + 0.5, 3.2, 3.0)
    part(img, m, CAR, shadow=COCOA, sh=(1, 1) if hx >= sx else (-1, 1))
    # three toe beans
    for dx in (-1, 0, 1):
        img[hy - 1, hx + dx] = COCOA if dx else BARK
    img[hy + 1, hx] = COCOA
    return m


def body(img, cx, cy, rx, ry, floor):
    m = pix.ellipse(W, H, cx + 0.5, cy, rx, ry) & (pix.grid(W, H)[1] < floor)
    part(img, m, CAR, shadow=COCOA, sh=(3, 3), dither_band=True)
    return m


def hind_feet(img, cx, y, spread=15):
    for fx in (cx - spread - 2, cx + spread - 4):
        fm = pix.ellipse(W, H, fx + 3, y, 4, 2.2)
        part(img, fm, CAR, shadow=COCOA, sh=(1, 1), line=COCOA)


# ------------------------------------------------------------------ poses
FLOOR = 60      # first row below the feet
CX = 31


def idle(frame=0):
    """Sitting calm. 8 frames @ 8 fps: breathe, chew on 2-3, ear flick on 3,
    blink on 6."""
    img = pix.canvas(W, H)
    br = 1 if frame % 4 in (1, 2) else 0
    body(img, CX, 47 + br * 0.5, 19.5, 12.5 - br * 0.5, FLOOR)
    hind_feet(img, CX, FLOOR - 2)
    paw(img, CX - 8, FLOOR - 5)
    paw(img, CX + 3, FLOOR - 5)
    hy = 27 + br
    head(img, CX, hy, eyes='blink' if frame == 6 else 'calm',
         mouth='chew' if frame in (2, 3) else 'calm', ear_r=1 if frame == 3 else 0)
    scarf(img, CX, hy + 12, width=15, tail_dx=(0 if frame % 4 < 2 else 1))
    tangerine(img, CX + 1, hy - 16, tilt=0 if frame % 4 < 2 else 1)
    return finish(img)


def wave(frame=0):
    """Waving hello. 4 frames."""
    img = pix.canvas(W, H)
    body(img, CX, 47, 19.5, 12.5, FLOOR)
    hind_feet(img, CX, FLOOR - 2)
    paw(img, CX - 8, FLOOR - 5)
    hy = 27
    head(img, CX, hy, eyes='open', mouth='open' if frame % 2 == 0 else 'calm',
         ear_r=1 if frame % 2 else 0)
    scarf(img, CX, hy + 12, width=15, tail_dx=frame % 2)
    tangerine(img, CX + 1, hy - 16, tilt=(-1, 0, 1, 0)[frame % 4])
    hand = ((CX + 19, hy - 3), (CX + 21, hy - 4), (CX + 19, hy - 3), (CX + 17, hy - 2))[frame % 4]
    arm(img, CX + 14, hy + 16, *hand)
    return finish(img)


def sleep(frame=0):
    """Asleep ('be right back'): lying loaf seen 3/4, chin on the paws, the
    tangerine parked on its back. 4 frames: slow breathing (the back rises)."""
    img = pix.canvas(W, H)
    br = (0, 1, 1, 0)[frame % 4]
    # long back/rump going off to the right behind the head
    back = pix.ellipse(W, H, CX + 9.5, 50 - br * 0.5, 22.5, 10.5 + br * 0.5) & (pix.grid(W, H)[1] < FLOOR)
    part(img, back, CAR, shadow=COCOA, sh=(3, 3), dither_band=True)
    hind = pix.ellipse(W, H, CX + 24, FLOOR - 2, 5, 2.4)
    part(img, hind, CAR, shadow=COCOA, sh=(1, 1), line=COCOA)
    hy = 46
    hx = CX - 8
    head(img, hx, hy, eyes='sleep', mouth='sleep', ear_l=-1, ear_r=-1)
    for px in (hx - 11, hx + 4):
        pm = pix.superellipse(W, H, px + 4, FLOOR - 2.5, 4.5, 2.6, 2.4)
        part(img, pm, CAR, shadow=COCOA, sh=(1, 1))
        img[FLOOR - 1, px + 3] = COCOA
        img[FLOOR - 1, px + 5] = COCOA
    # tangerine resting on its back, rising and falling with the breath
    tangerine(img, CX + 15, 35 - br, tilt=1)
    return finish(img)


def joy(frame=0):
    """Happy hop for alerts. 6 frames: crouch, rise, apex, apex, fall, land."""
    img = pix.canvas(W, H)
    lift = (0, 2, 3, 3, 2, 0)[frame % 6]
    sq = 1 if frame % 6 in (0, 5) else 0
    if lift:
        hind_feet(img, CX, FLOOR - 2, spread=12)
    body(img, CX, 47 - lift + sq, 19.5 + sq, 12.5 - sq, FLOOR - lift)
    if not lift:
        hind_feet(img, CX, FLOOR - 2)
    hy = 29 - lift + sq
    head(img, CX, hy, eyes='joy', mouth='open')
    scarf(img, CX, hy + 12, width=15, tail_dx=(1 if lift else 0))
    up = 2 if lift >= 2 else 0
    arm(img, CX + 13, hy + 15, CX + 19, hy - 2 - up)
    arm(img, CX - 12, hy + 15, CX - 18, hy - 2 - up)
    pop = (0, 1, 2, 2, 1, 0)[frame % 6]
    lift = lift  # keep sprite inside the 64 px cell
    tangerine(img, CX + 1, hy - 16 - pop, tilt=(0, 1, 1, -1, -1, 0)[frame % 6])
    return finish(img)


POSES = {
    'idle': (idle, 8),
    'wave': (wave, 4),
    'sleep': (sleep, 4),
    'joy': (joy, 6),
}


# ------------------------------------------------------------------ in the bath
def bath(eyes='calm', mouth='calm', ear_l=0, ear_r=0, look=0, bob=0, tilt=0):
    """Head + shoulders for the hot-spring scene (no scarf — it is hanging on
    the lantern). The scene clips everything under its waterline."""
    img = pix.canvas(W, H)
    sh = pix.ellipse(W, H, CX + 0.5, 47 + bob, 20.5, 11.5)
    part(img, sh, CAR, shadow=COCOA, sh=(3, 3))
    hy = 25 + bob
    head(img, CX, hy, eyes=eyes, mouth=mouth, ear_l=ear_l, ear_r=ear_r, look=look)
    # wet fur: a darker band of neck fur just above the water
    tangerine(img, CX + 1, hy - 16 + (1 if bob else 0), tilt=tilt)
    return finish(img)


# ------------------------------------------------------------------ big bath sprite (scene hero)
# Drawn natively at ~2x the mascot size (no pixel doubling: every pixel is a
# scene pixel), so the capybara can be the main figure of the 320x180 frame.
BW, BH = 96, 96
BCX, BCY = 47, 52
BATH_WATERLINE = 80        # sprite row that sits on the scene's waterline

EYES_BIG = {
    'calm':  ["########", "#w######", ".######.", "..####.."],     # heavy lid, small glint
    'blink': ["........", "#......#", "########", ".######."],
    'side':  ["########", "#####w##", "..######", "...####."],     # glancing right
}

MUZZLE_BIG = {
    'calm': [
        "....bbbbbbbbbbbbbbb....",
        "..bbccbbbbbbbbbbbbbbb..",
        ".bbb##bbbbbbbbbbb##bbb.",
        ".bbbb##bbbbbbbbb##bbbb.",
        ".bbbbb#bbbbbbbbb#bbbbb.",
        "..bbbbbbbbbbbbbbbbbbb..",
        "....bbbbbbbbbbbbbbb....",
        "...........#...........",
        "...........#...........",
        ".....####ww#ww####.....",
        ".........ww#ww.........",
        ".........ww.ww.........",
    ],
    'chew': [
        "....bbbbbbbbbbbbbbb....",
        "..bbccbbbbbbbbbbbbbbb..",
        ".bbb##bbbbbbbbbbb##bbb.",
        ".bbbb##bbbbbbbbb##bbbb.",
        ".bbbbb#bbbbbbbbb#bbbbb.",
        "..bbbbbbbbbbbbbbbbbbb..",
        "....bbbbbbbbbbbbbbb....",
        "...........#...........",
        "...........#...........",
        ".......#########.......",
        "........#cccccc#.......",
        ".........######........",
    ],
}


def head_big(img, cx, cy, eyes='calm', mouth='calm', ear_l=0, ear_r=0, look=0):
    top = cy - 25
    gx, gy = pix.grid(BW, BH)
    for ex, lift, notch in ((cx - 20, ear_l * 2, True), (cx + 21, ear_r * 2, False)):
        em = pix.ellipse(BW, BH, ex + 0.5, top + 1.5 - lift, 6.2, 5.6)
        part(img, em, CAR, shadow=COCOA, sh=(2, 2))
        img[pix.ellipse(BW, BH, ex + 0.5 + (1 if ex > cx else -1), top + 1.5 - lift, 3.0, 2.6)] = BARK
        if notch:  # the chipped ear, same scar as on the mascot
            img[top - 4 - lift:top - 2 - lift, ex - 3:ex - 1] = 0
            img[top - 3 - lift, ex - 5:ex - 3] = 0
    hm = pix.superellipse(BW, BH, cx + 0.5, cy, 26.5, 25.0, 3.2)
    part(img, hm, CAR, shadow=COCOA, sh=(5, 5), dither_band=True)
    hl = pix.far_side(hm, -3, -3) & ~pix.far_side(hm, -1, -1)
    hl &= (gy < cy - 13) & (gx < cx - 2) & (gx > cx - 23)
    img[hl & (img == CAR)] = OCH
    for (ccx, ccy) in ((cx - 19, cy + 9), (cx + 20, cy + 9)):      # cheek shade, dithered
        ch = pix.ellipse(BW, BH, ccx + 0.5, ccy + 0.5, 5.5, 3.2) & pix.checker((BH, BW)) & hm
        img[ch & (img == CAR)] = COCOA
    for (dx, dy) in ((-12, -18), (-9, -16), (10, -20), (16, -14), (-4, -22), (4, -17), (-17, -3), (19, 0)):
        x, y = cx + dx, cy + dy
        for k in (0, 1):
            if hm[y, x + k] and img[y, x + k] in (CAR, OCH):
                img[y, x + k] = COCOA
    e = EYES_BIG[eyes]
    pix.stamp(img, e, cx - 20 + look, cy - 12, KEY)
    pix.stamp(img, e, cx + 13 + look, cy - 12, KEY)
    pix.stamp(img, MUZZLE_BIG[mouth], cx - 11, cy + 2, KEY)
    for (dx, dy) in ((-15, 10), (-17, 13), (-14, 14), (15, 10), (17, 13), (14, 14)):   # whisker dots
        img[cy + dy, cx + dx] = COCOA
    return hm


def tangerine_big(img, cx, cy, tilt=0):
    m = pix.ellipse(BW, BH, cx + 0.5, cy + 0.5, 9.6, 8.6)
    part(img, m, PUMP, shadow=RUST, light=OCH, sh=(3, 3), li=(-2, -2))
    for (dx, dy, c) in ((4, -3, OCH), (-4, 4, RUST), (5, 1, RUST), (-1, -2, OCH), (1, 5, RUST)):
        img[cy + dy, cx + dx] = c
    img[cy - 10:cy - 8, cx:cx + 2] = BARK
    leaf = [".####....", "#######..", ".dddd###.", "..######.", "....###.."]
    pix.stamp(img, leaf, cx + 2 + tilt, cy - 14 - (1 if tilt > 0 else 0), {'#': COOL, 'd': DEEP})
    return m


def bath_big(eyes='calm', mouth='calm', ear_l=0, ear_r=0, look=0, bob=0, tilt=0):
    """Head + wet shoulders, native big size. Rows below BATH_WATERLINE are
    under water (the scene clips them)."""
    img = pix.canvas(BW, BH)
    sh = pix.ellipse(BW, BH, BCX + 0.5, BCY + 40 + bob, 40.5, 22.0)
    part(img, sh, CAR, shadow=COCOA, sh=(4, 4), dither_band=True)
    hy = BCY + bob
    head_big(img, BCX, hy, eyes=eyes, mouth=mouth, ear_l=ear_l, ear_r=ear_r, look=look)
    tangerine_big(img, BCX + 2, hy - 32 + (1 if bob else 0), tilt=tilt)
    return finish(img)


def scarf_draped(img, w, h, cx, top_y, rx, drop=17):
    """The mascot's striped scarf laid over a rock: a band following the rock's
    crown, one fringed end hanging down the front. top_y(x) -> crown row."""
    m = np.zeros((h, w), bool)
    x0, x1 = cx - rx, cx + rx
    for x in range(x0, x1 + 1):
        y = top_y(x)
        m[y - 3:y + 4, x] = True
    tx = x0 + 3                                   # hanging end, 8 px wide
    ty = top_y(tx + 4)
    m[ty:ty + drop, tx:tx + 8] = True
    img[pix.outline4(m)] = INK
    img[m] = RUST
    ys, xs = np.nonzero(m)
    for y, x in zip(ys, xs):                       # knit ribs
        if x % 2 == 0 and y % 3 == 0:
            img[y, x] = BARK
    for x in range(x0, x1 + 1):                    # cream stripe along the band
        y = top_y(x)
        if not (tx <= x < tx + 8):
            img[y, x] = CREAM if x % 2 else OCH
    for yy in (ty + drop - 9, ty + drop - 8, ty + drop - 5, ty + drop - 4):   # two stripes on the end
        for xx in range(tx, tx + 8):
            img[yy, xx] = CREAM if xx % 2 else OCH
    img[m & ~pix.shift(m, -1, 0) & (img == RUST)] = BARK        # shade on the right edge
    for xx in range(tx, tx + 8, 2):                # fringe
        img[ty + drop, xx] = RUST
        img[ty + drop + 1, xx] = BARK
    return m
