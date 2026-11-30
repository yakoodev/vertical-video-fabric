"""Бумага и рваный край: кремовая с волокном, крафт, газетная; рваный край с белой каймой волокон.

Рваный край — как у бумаги, а не «зубчики»: маска размывается, к ней прибавляются две октавы шума, потом порог
(``torn_mask``). Белая кайма разрыва (изнанка бумаги, 5–8 px) — только на части края: её включает крупный шум-ворота,
к концам участка она сужается.
"""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw

from app.paper.core import blur, clamp_size, dilate, erode, hex_rgb, octaves, rng, smoothstep, value_noise

#: Бумага: основной цвет, пятна (амплитуда, масштаб px), зерно, волокна (на сколько px² одно, светлые/тёмные, длина),
#: тёмные вкрапления (на сколько px² одно).
PAPERS: dict[str, dict] = {
    "cream": {"name": "кремовая", "base": "#f3ead6", "mottle": (0.035, 220.0), "grain": 0.030,
              "fibres": (7000, 0.65, (18, 70)), "fibre_alpha": (0.08, 0.20), "specks": 90000},
    "kraft": {"name": "крафт", "base": "#b98c5c", "mottle": (0.075, 160.0), "grain": 0.045,
              "fibres": (2600, 0.35, (25, 110)), "fibre_alpha": (0.10, 0.26), "specks": 9000},
    "newsprint": {"name": "газетная", "base": "#e8e4d8", "mottle": (0.028, 260.0), "grain": 0.055,
                  "fibres": (16000, 0.5, (10, 40)), "fibre_alpha": (0.06, 0.14), "specks": 30000},
}


def _fibres(h: int, w: int, conf: dict, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """Светлые и тёмные волокна: короткие изогнутые штрихи на прозрачном слое (доля 0..1)."""
    per, light_share, (lmin, lmax) = conf["fibres"]
    amin, amax = conf["fibre_alpha"]
    count = int(h * w / per)
    r = rng(seed, "fibres")
    light = Image.new("L", (w, h), 0)
    dark = Image.new("L", (w, h), 0)
    dl, dd = ImageDraw.Draw(light), ImageDraw.Draw(dark)
    for _ in range(count):
        x, y = r.random() * w, r.random() * h
        ang = r.random() * np.pi * 2
        length = lmin + r.random() * (lmax - lmin)
        bend = (r.random() - 0.5) * 1.6
        steps = 5
        pts = []
        for i in range(steps + 1):
            t = i / steps
            a = ang + bend * t
            pts.append((x, y))
            x += np.cos(a) * length / steps
            y += np.sin(a) * length / steps
        alpha = int(255 * (amin + r.random() * (amax - amin)))
        (dl if r.random() < light_share else dd).line(pts, fill=alpha, width=1)
    return (np.asarray(light, np.float32) / 255.0, np.asarray(dark, np.float32) / 255.0)


def paper(w: int, h: int, kind: str = "cream", seed: int = 1, tint: str | None = None) -> np.ndarray:
    """Лист бумаги ``kind`` (cream | kraft | newsprint) размером w×h — RGBA, непрозрачный. ``tint`` — свой цвет."""
    w, h = clamp_size(w, h)
    conf = PAPERS.get(kind) or PAPERS["cream"]
    base = np.asarray(hex_rgb(tint or conf["base"]), np.float32) / 255.0
    amp, scale = conf["mottle"]
    mottle = octaves(h, w, (scale, scale / 4.0), (1.0, 0.5), seed, "mottle") * (amp * 2.0)
    grain = rng(seed, "grain").normal(0.0, conf["grain"], (h, w)).astype(np.float32)
    grain = blur(grain, 0.5) * 1.6  # зерно бумаги чуть крупнее пикселя
    light, dark = _fibres(h, w, conf, seed)
    light, dark = blur(light, 0.45), blur(dark, 0.45)
    shade = 1.0 + mottle + grain
    rgb = base[None, None, :] * shade[..., None]
    rgb = rgb * (1 - dark[..., None] * 0.45)  # тёмные волокна
    rgb = rgb + (np.minimum(1.0, base * 1.12 + 0.05) - rgb) * light[..., None]  # светлые волокна
    if conf.get("specks"):
        r = rng(seed, "specks")
        n = int(h * w / conf["specks"])
        ys, xs = r.integers(0, h, n), r.integers(0, w, n)
        sp = np.zeros((h, w), np.float32)
        sp[ys, xs] = r.uniform(0.3, 0.8, n).astype(np.float32)
        sp = np.minimum(1.0, blur(sp, 0.7) * 4.0)
        rgb = rgb * (1 - sp[..., None] * 0.45)
    out = np.clip(rgb * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return np.concatenate([out, np.full((h, w, 1), 255, np.uint8)], -1)


# --------------------------------------------------------------------------- #
# Рваный край
# --------------------------------------------------------------------------- #

SIDES = "tblr"


def side_weights(mask: np.ndarray, sides: str, reach: float) -> np.ndarray:
    """Где рвать: 1 у выбранных сторон рамки маски (t, b, l, r), плавно к 0 за ``reach`` px от них."""
    sides = "".join(s for s in (sides or SIDES).lower() if s in SIDES) or SIDES
    if sides == SIDES:
        return np.ones(mask.shape, np.float32)
    ys, xs = np.nonzero(mask)
    h, w = mask.shape
    if not len(ys):
        return np.zeros((h, w), np.float32)
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dist = {"t": yy - y0, "b": y1 - yy, "l": xx - x0, "r": x1 - xx}
    near = np.min(np.stack([dist[s] for s in sides]), 0)
    return 1.0 - smoothstep(reach * 0.6, reach * 1.6, near)


def torn_mask(mask: np.ndarray, depth: float = 10.0, seed: int = 1, sides: str = SIDES,
              fibre: tuple[float, float] = (5.0, 8.0), fibre_share: float = 0.5) -> tuple[np.ndarray, np.ndarray]:
    """Рваный край маски: ``(body, fibre)`` — доля бумаги 0..1 и доля белой каймы разрыва 0..1 (вне body).

    ``depth`` — глубина рваности px (размытие + 2 октавы шума + порог), ``fibre`` — ширина каймы min..max px,
    ``fibre_share`` — какая доля края с каймой (0..1). Маске нужен запас пустоты ≥ depth + fibre px по краю."""
    m = np.asarray(mask, np.float32)
    if m.max() > 1.0:
        m = m / 255.0
    h, w = m.shape
    depth = max(1.0, float(depth))
    wmap = side_weights(m > 0.5, sides, depth * 2.0)
    soft = blur(m, depth * 0.55)
    noise = octaves(h, w, (depth * 3.2, depth * 0.9), (1.0, 0.45), seed, "torn") * 1.25
    near_edge = np.clip(4.0 * soft * (1.0 - soft), 0, 1)  # шум только у края: внутри листа дыр нет
    field = wmap * (soft + noise * near_edge) + (1 - wmap) * m
    hard = field > 0.5
    body = np.clip(blur(hard.astype(np.float32), 0.6), 0, 1)
    # Кайма волокон: ширина min..max px, только на части края (крупный шум-ворота), сужение к концам участка.
    gate = value_noise(h, w, max(h, w) / 3.0, seed, "fibre-gate")
    lo = np.quantile(gate, 1.0 - max(0.02, min(0.98, fibre_share))) if fibre_share < 1 else -1.0
    fmin, fmax = float(fibre[0]), float(fibre[1])
    levels = [(fmin * 0.45, lo - 0.03), (fmin * 0.75, lo - 0.015), (fmin, lo), ((fmin + fmax) / 2, lo + 0.03),
              (fmax, lo + 0.06)]
    band = np.zeros((h, w), bool)
    for radius, thr in levels:
        band |= dilate(hard, radius) & (gate > thr)
    fuzz = value_noise(h, w, 1.6, seed, "fuzz")
    outer = band & ~dilate(hard, max(1.0, fmin - 1.5))
    band &= ~outer | (fuzz > 0.42)  # внешний край каймы — волокнистый, не ровный
    band &= ~hard & (wmap > 0.5)
    fib = blur(band.astype(np.float32), 0.5) * (1 - body)
    return body.astype(np.float32), np.clip(fib, 0, 1).astype(np.float32)


def torn_piece(content: np.ndarray, depth: float = 10.0, seed: int = 1, sides: str = SIDES,
               fibre: tuple[float, float] = (5.0, 8.0), fibre_share: float = 0.5,
               fibre_color: str = "#fbf8f0") -> np.ndarray:
    """Оборвать края RGBA-куска (бумага, газета, фото): тело по рваной маске, белая кайма волокон под ним."""
    pad = int(depth + fibre[1] + 6)
    a = np.pad(content, ((pad, pad), (pad, pad), (0, 0)))
    alpha = a[..., 3].astype(np.float32) / 255.0
    # Под рваный край режем немного внутрь: края куска уходят под разрыв.
    inner = erode(alpha > 0.5, depth * 0.5)
    body, fib = torn_mask(inner, depth, seed, sides, fibre, fibre_share)
    out = a.astype(np.float32)
    # Тело — исходник там, где он есть; по рваному краю, вылезшему за исходник, — его ближайший цвет (размытие).
    fill = np.stack([blur(out[..., c] * alpha, depth) / np.maximum(blur(alpha, depth), 1e-3) for c in range(3)], -1)
    rgb = np.where(alpha[..., None] > 0.5, out[..., :3], fill)
    fc = np.asarray(hex_rgb(fibre_color), np.float32)
    shade = 0.93 + 0.07 * value_noise(*alpha.shape, 2.0, seed, "fibre-shade")
    fib_rgb = fc[None, None, :] * shade[..., None]
    a_body = body
    a_fib = fib * 0.97
    oa = a_body + a_fib * (1 - a_body)
    rgb = (rgb * a_body[..., None] + fib_rgb * (a_fib * (1 - a_body))[..., None]) / np.maximum(oa, 1e-6)[..., None]
    res = np.concatenate([np.clip(rgb, 0, 255), oa[..., None] * 255.0], -1)
    return np.clip(res + 0.5, 0, 255).astype(np.uint8)
