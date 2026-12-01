"""Кисть для текстур окружения в духе PS1: тайлящийся шум, цветовые растяжки, трещины, потёки, грязь, швы.

Всё детерминировано (сиды), результат — numpy RGB 0..1 → PNG 64–256 px (ближайший фильтр в движке).
"""
from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageDraw


def rng(seed):
    return np.random.default_rng(seed)


def _smooth(f):
    return f * f * (3 - 2 * f)


def vnoise(w, h, cx, cy, seed, octaves=4, pers=0.55):
    """Тайлящийся шум значений [0, 1]: cx×cy клеток по ширине/высоте, октавы удваивают сетку."""
    r = rng(seed)
    out = np.zeros((h, w))
    amp, tot = 1.0, 0.0
    for _ in range(octaves):
        g = r.random((cy, cx))
        xs = np.arange(w) * cx / w
        ys = np.arange(h) * cy / h
        x0 = np.floor(xs).astype(int)
        y0 = np.floor(ys).astype(int)
        fx = _smooth(xs - x0)
        fy = _smooth(ys - y0)
        x1 = (x0 + 1) % cx
        y1 = (y0 + 1) % cy
        a = g[np.ix_(y0, x0)]
        b = g[np.ix_(y0, x1)]
        c = g[np.ix_(y1, x0)]
        d = g[np.ix_(y1, x1)]
        top = a + (b - a) * fx[None, :]
        bot = c + (d - c) * fx[None, :]
        out += amp * (top + (bot - top) * fy[:, None])
        tot += amp
        amp *= pers
        cx, cy = cx * 2, cy * 2
    out /= tot
    lo, hi = out.min(), out.max()
    return (out - lo) / max(1e-6, hi - lo)


def hexc(c):
    c = c.lstrip("#")
    return np.array([int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)])


def ramp(f, stops):
    """Поле f [0,1] → цвет по растяжке [(позиция, '#rrggbb'), ...]."""
    pos = np.array([s[0] for s in stops])
    cols = np.array([hexc(s[1]) for s in stops])
    out = np.zeros(f.shape + (3,))
    for ch in range(3):
        out[..., ch] = np.interp(f, pos, cols[:, ch])
    return out


def fill(w, h, color):
    return np.ones((h, w, 3)) * hexc(color)


def blend(base, top, mask):
    m = np.clip(mask, 0, 1)[..., None]
    if np.ndim(top) == 1:
        top = np.asarray(top)[None, None, :]
    return base * (1 - m) + top * m


def shade(img, k):
    """Умножить яркость на поле k (h×w) или число."""
    k = np.asarray(k)
    return np.clip(img * (k[..., None] if k.ndim == 2 else k), 0, 1)


def mask_draw(w, h, fn, supersample=1):
    """Маска [0,1] нарисованная PIL (fn(draw, s) — s множитель координат)."""
    s = supersample
    im = Image.new("L", (w * s, h * s), 0)
    fn(ImageDraw.Draw(im), s)
    if s > 1:
        im = im.resize((w, h), Image.BILINEAR)
    return np.asarray(im, float) / 255


def cracks(w, h, seed, n=6, length=60, width=1, branch=0.3, wrap=True):
    """Сеть трещин: случайные блуждания с ответвлениями → маска."""
    r = rng(seed)

    def fn(d, s):
        for _ in range(n):
            x, y = r.random() * w, r.random() * h
            ang = r.random() * math.tau
            stack = [(x, y, ang, length)]
            while stack:
                x, y, ang, ln = stack.pop()
                for _ in range(int(ln)):
                    ang += r.normal(0, 0.35)
                    nx, ny = x + math.cos(ang) * 2, y + math.sin(ang) * 2
                    for ox in ((-w, 0, w) if wrap else (0,)):
                        for oy in ((-h, 0, h) if wrap else (0,)):
                            d.line([(x + ox) * s, (y + oy) * s, (nx + ox) * s, (ny + oy) * s], fill=255, width=max(1, int(width * s)))
                    x, y = nx, ny
                    if r.random() < branch * 0.04 and ln > 8:
                        stack.append((x, y, ang + r.choice([-1, 1]) * (0.6 + r.random()), ln * 0.45))
    return mask_draw(w, h, fn)


def drips(w, h, seed, n=12, x_range=(0, 1), y0_range=(0, 0.3), length=(0.2, 0.7), width=(1, 4), strength=0.5):
    """Потёки вниз (грязь с подоконников, ржавчина): маска с затуханием вниз."""
    r = rng(seed)
    m = np.zeros((h, w))
    ys = np.arange(h)
    for _ in range(n):
        x = int((x_range[0] + r.random() * (x_range[1] - x_range[0])) * w)
        y0 = int((y0_range[0] + r.random() * (y0_range[1] - y0_range[0])) * h)
        ln = int((length[0] + r.random() * (length[1] - length[0])) * h)
        wd = int(width[0] + r.random() * (width[1] - width[0]))
        a = strength * (0.5 + 0.5 * r.random())
        prof = np.clip(1 - (ys - y0) / max(1, ln), 0, 1) * (ys >= y0)
        for dx in range(-wd // 2, wd // 2 + 1):
            xx = (x + dx) % w
            k = 1 - abs(dx) / (wd / 2 + 1)
            m[:, xx] = np.maximum(m[:, xx], prof * a * k)
    return m


def speckle(w, h, seed, density=0.05, light=True):
    r = rng(seed)
    return (r.random((h, w)) < density).astype(float) * (0.5 + 0.5 * r.random((h, w)))


def edge_ao(w, h, px=6, strength=0.35, sides="tblr"):
    """Затемнение у краёв (запечённая тень в углах)."""
    k = np.ones((h, w))
    yy, xx = np.mgrid[0:h, 0:w]
    if "t" in sides:
        k *= 1 - strength * np.clip(1 - yy / px, 0, 1)
    if "b" in sides:
        k *= 1 - strength * np.clip(1 - (h - 1 - yy) / px, 0, 1)
    if "l" in sides:
        k *= 1 - strength * np.clip(1 - xx / px, 0, 1)
    if "r" in sides:
        k *= 1 - strength * np.clip(1 - (w - 1 - xx) / px, 0, 1)
    return k


def vgrad(w, h, top, bottom):
    """Вертикальная растяжка множителя (сверху top, снизу bottom)."""
    return np.repeat(np.linspace(top, bottom, h)[:, None], w, 1)


def quantize(img, levels=48):
    return np.round(img * (levels - 1)) / (levels - 1)


def to_png(img, path, levels=48):
    a = (np.clip(quantize(np.asarray(img), levels), 0, 1) * 255).astype(np.uint8)
    Image.fromarray(a).save(path)


def rect_mask(w, h, boxes, val=1.0):
    m = np.zeros((h, w))
    for (x0, y0, x1, y1) in boxes:
        m[int(y0):int(y1), int(x0):int(x1)] = val
    return m


def text_lines(w, h, seed, box, rows=6, gap=3, color=0.25):
    """Строки «текста» (штрихи разной длины) в маску."""
    r = rng(seed)
    x0, y0, x1, y1 = box

    def fn(d, s):
        y = y0
        while y < y1:
            x = x0
            while x < x1 - 2:
                ln = int(2 + r.random() * 6)
                if x + ln > x1:
                    break
                d.line([x, y, x + ln, y], fill=255)
                x += ln + 1 + int(r.random() * 2)
            y += gap
    return mask_draw(w, h, fn)
