"""Tiny indexed-colour pixel-art toolkit (numpy only).

Everything is drawn into uint8 arrays of PALETTE INDICES (0 = transparent).
Colour is applied only at the very end (to_rgba), so a whole pack can be
recoloured by swapping the palette table — see pal.py.

Rules kept on purpose:
- integer coordinates only, no anti-aliasing, no sub-pixel offsets;
- 4-connected 1 px outlines (no doubled corners);
- ordered (Bayer) dithering instead of gradients;
- final upscale is integer nearest-neighbour (np.repeat).
"""
from __future__ import annotations

import numpy as np

BAYER4 = np.array([[0, 8, 2, 10],
                   [12, 4, 14, 6],
                   [3, 11, 1, 9],
                   [15, 7, 13, 5]], dtype=np.float32) / 16.0 + 1 / 32.0


def canvas(w: int, h: int) -> np.ndarray:
    return np.zeros((h, w), dtype=np.uint8)


def grid(w: int, h: int):
    """Pixel-centre coordinates."""
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    return xs + 0.5, ys + 0.5


# ---------------------------------------------------------------- masks
def ellipse(w, h, cx, cy, rx, ry):
    x, y = grid(w, h)
    return ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1.0


def superellipse(w, h, cx, cy, rx, ry, n=3.0):
    x, y = grid(w, h)
    return np.abs((x - cx) / rx) ** n + np.abs((y - cy) / ry) ** n <= 1.0


def rect(w, h, x0, y0, x1, y1):
    m = np.zeros((h, w), bool)
    m[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = True
    return m


def shift(mask, dx, dy):
    """out[y, x] = mask[y - dy, x - dx] (outside = False)."""
    h, w = mask.shape
    out = np.zeros_like(mask)
    xs0, xs1 = max(0, dx), min(w, w + dx)
    ys0, ys1 = max(0, dy), min(h, h + dy)
    out[ys0:ys1, xs0:xs1] = mask[ys0 - dy:ys1 - dy, xs0 - dx:xs1 - dx]
    return out


def dilate4(mask):
    return mask | shift(mask, 1, 0) | shift(mask, -1, 0) | shift(mask, 0, 1) | shift(mask, 0, -1)


def dilate8(mask):
    m = dilate4(mask)
    return m | shift(mask, 1, 1) | shift(mask, -1, 1) | shift(mask, 1, -1) | shift(mask, -1, -1)


def erode4(mask):
    return mask & shift(mask, 1, 0) & shift(mask, -1, 0) & shift(mask, 0, 1) & shift(mask, 0, -1)


def outline4(mask):
    """1 px outline outside `mask`, 4-connected (clean diagonals)."""
    return dilate4(mask) & ~mask


def inner_edge(mask):
    return mask & ~erode4(mask)


def far_side(mask, dx, dy):
    """Pixels of mask whose neighbour at (+dx,+dy) is outside: crescent on that side."""
    return mask & ~shift(mask, -dx, -dy)


def checker(shape, phase=0):
    h, w = shape
    ys, xs = np.mgrid[0:h, 0:w]
    return ((xs + ys + phase) & 1) == 0


def bayer(shape, level: float, ox=0, oy=0):
    """True where an ordered-dither of density `level` (0..1) is on."""
    h, w = shape
    ys, xs = np.mgrid[0:h, 0:w]
    return BAYER4[(ys + oy) & 3, (xs + ox) & 3] < level


def clean_jaggies(mask):
    """Remove 'L' corner pixels of a 1 px line so diagonals read as clean steps."""
    m = mask.copy()
    n = shift(m, 0, 1); s = shift(m, 0, -1); e = shift(m, -1, 0); w_ = shift(m, 1, 0)
    corner = m & ((n & e & ~s & ~w_) | (n & w_ & ~s & ~e) | (s & e & ~n & ~w_) | (s & w_ & ~n & ~e))
    # only drop a corner if the diagonal partner exists (keeps line connected 8-wise)
    ne = shift(m, -1, 1); nw = shift(m, 1, 1); se = shift(m, -1, -1); sw = shift(m, 1, -1)
    drop = corner & ~(ne | nw | se | sw)
    return m & ~drop


# ---------------------------------------------------------------- painting
def paint(img, mask, idx):
    img[mask] = idx
    return img


def blit(dst, src, x, y):
    """Paste indexed sprite (0 = transparent) at integer (x, y), clipped."""
    h, w = src.shape
    H, W = dst.shape
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + w), min(H, y + h)
    if x0 >= x1 or y0 >= y1:
        return dst
    s = src[y0 - y:y1 - y, x0 - x:x1 - x]
    d = dst[y0:y1, x0:x1]
    np.copyto(d, s, where=s != 0)
    return dst


def stamp(img, rows, x, y, key):
    """Draw a hand-authored ASCII sprite. `key` maps char -> palette idx; '.' = skip."""
    for j, row in enumerate(rows):
        for i, ch in enumerate(row):
            if ch == '.' or ch == ' ':
                continue
            yy, xx = y + j, x + i
            if 0 <= yy < img.shape[0] and 0 <= xx < img.shape[1]:
                img[yy, xx] = key[ch]
    return img


def from_ascii(rows, key):
    h = len(rows)
    w = max(len(r) for r in rows)
    img = canvas(w, h)
    return stamp(img, rows, 0, 0, key)


def flip_x(img):
    return img[:, ::-1].copy()


def hline(img, x0, x1, y, idx):
    if 0 <= y < img.shape[0]:
        img[y, max(0, x0):max(0, min(img.shape[1], x1 + 1))] = idx


def vline(img, x, y0, y1, idx):
    if 0 <= x < img.shape[1]:
        img[max(0, y0):max(0, min(img.shape[0], y1 + 1)), x] = idx


def line(img, x0, y0, x1, y1, idx):
    """Bresenham, integer only."""
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err = dx + dy
    while True:
        if 0 <= y0 < img.shape[0] and 0 <= x0 < img.shape[1]:
            img[y0, x0] = idx
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy; x0 += sx
        if e2 <= dx:
            err += dx; y0 += sy
    return img


# ---------------------------------------------------------------- output
def to_rgba(img, palette):
    """palette: list of (r,g,b) for idx 1..N (idx 0 = transparent)."""
    lut = np.zeros((256, 4), np.uint8)
    for i, c in enumerate(palette, start=1):
        lut[i, :3] = c
        lut[i, 3] = 255
    return lut[img]


def to_rgb(img, palette, bg=(0, 0, 0)):
    lut = np.zeros((256, 3), np.uint8)
    lut[0] = bg
    for i, c in enumerate(palette, start=1):
        lut[i] = c
    return lut[img]


def upscale(arr, k: int):
    return np.repeat(np.repeat(arr, k, axis=0), k, axis=1)


def capsule(w, h, x0, y0, x1, y1, r):
    """Segment (x0,y0)-(x1,y1) thickened by radius r."""
    x, y = grid(w, h)
    dx, dy = x1 - x0, y1 - y0
    L2 = dx * dx + dy * dy or 1e-6
    t = np.clip(((x - x0) * dx + (y - y0) * dy) / L2, 0, 1)
    px, py = x0 + t * dx, y0 + t * dy
    return (x - px) ** 2 + (y - py) ** 2 <= r * r
