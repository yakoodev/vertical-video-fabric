"""Вырезка: белая кайма 3–6 px, мягкая тень без «обнимания», рез ножницами ломаной, которая не заходит в объект.

* ``cutout(rgba)`` — объект по альфе (своей картинки, маски или фигуры) + белая бумага вокруг (``border`` px);
  ``scissor=True`` — край бумаги не повторяет контур, а режется прямыми «резами» (контур → Дуглас–Пекер → лёгкий
  сдвиг вершин); каймы меньше ``min_border`` px нигде не бывает — рез не кусает объект.
* ``drop_shadow(rgba)`` — тень сдвигом и размытием, но без ореола со стороны света: там её гасит «след» объекта,
  сдвинутого к свету (тень не обнимает вырезку со всех сторон, как свечение).
* ``shape_mask`` / ``text_mask`` — свои векторные фигуры и буквы шрифта библиотеки: вырезка без чужих картинок.
"""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw

from app.paper.core import (
    blur, blur_zero, components, dilate, erode, hex_rgb, load_font, over, polygon_mask, rng, shift, simplify,
    smoothstep, trace_outer, value_noise,
)

SHAPES = ("circle", "rect", "star", "burst", "heart", "arrow", "blob", "bubble")


# --------------------------------------------------------------------------- #
# Свои фигуры и буквы
# --------------------------------------------------------------------------- #


def _star(cx: float, cy: float, r1: float, r2: float, n: int, rot: float = -np.pi / 2) -> list[tuple[float, float]]:
    pts = []
    for i in range(n * 2):
        r = r1 if i % 2 == 0 else r2
        a = rot + i * np.pi / n
        pts.append((cx + np.cos(a) * r, cy + np.sin(a) * r))
    return pts


def shape_points(shape: str, w: int, h: int, seed: int = 1) -> list[tuple[float, float]]:
    """Многоугольник фигуры в рамке w×h (с полем 4 %)."""
    m = 0.04
    x0, y0, x1, y1 = w * m, h * m, w * (1 - m), h * (1 - m)
    cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
    t = np.linspace(0, 2 * np.pi, 160, endpoint=False)
    if shape == "rect":
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    if shape == "star":
        pts = _star(0, 0, 1.0, 0.45, 5)
        return [(cx + x * rx, cy + y * ry * 1.05 + ry * 0.05) for x, y in pts]
    if shape == "burst":
        r = rng(seed, "burst")
        pts = _star(0, 0, 1.0, 0.72, 12)
        return [(cx + x * rx * (0.94 + 0.06 * r.random()), cy + y * ry * (0.94 + 0.06 * r.random())) for x, y in pts]
    if shape == "heart":
        x = 16 * np.sin(t) ** 3
        y = -(13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t))
        x, y = x / 17.0, (y + 2.5) / 15.5
        return list(zip(cx + x * rx, cy + y * ry))
    if shape == "arrow":
        sh = 0.34  # толщина древка — доля высоты
        head = 0.42  # длина наконечника — доля ширины
        return [(x0, cy - ry * sh), (x1 - (x1 - x0) * head, cy - ry * sh), (x1 - (x1 - x0) * head, y0),
                (x1, cy), (x1 - (x1 - x0) * head, y1), (x1 - (x1 - x0) * head, cy + ry * sh), (x0, cy + ry * sh)]
    if shape == "blob":
        r = rng(seed, "blob")
        k = np.ones_like(t)
        for f in (2, 3, 5):
            k += r.uniform(0.04, 0.10) * np.sin(f * t + r.random() * 6.28)
        k /= k.max()
        return list(zip(cx + np.cos(t) * rx * k, cy + np.sin(t) * ry * k))
    if shape == "bubble":
        body = [(cx + np.cos(a) * rx, cy - ry * 0.12 + np.sin(a) * ry * 0.82) for a in t]
        tip = [(cx - rx * 0.30, cy + ry * 0.55), (cx - rx * 0.55, y1), (cx - rx * 0.05, cy + ry * 0.62)]
        k = int(len(body) * 0.30)
        return body[:k] + tip[::-1] + body[k:]
    return list(zip(cx + np.cos(t) * rx, cy + np.sin(t) * ry))  # circle


def shape_mask(shape: str, w: int, h: int, seed: int = 1) -> np.ndarray:
    return polygon_mask(int(h), int(w), shape_points(shape, int(w), int(h), seed), ss=3)


def text_mask(text: str, size: int = 160, family: str = "Oswald", weight: int = 700, pad: int = 4) -> np.ndarray:
    """Маска текста шрифтом библиотеки (многострочный — через \\n), обрезанная по буквам + ``pad``."""
    font = load_font(family, size, weight)
    probe = ImageDraw.Draw(Image.new("L", (8, 8)))
    box = probe.multiline_textbbox((0, 0), text, font=font, spacing=int(size * 0.08), align="center")
    w, h = box[2] - box[0] + pad * 2, box[3] - box[1] + pad * 2
    img = Image.new("L", (max(8, w), max(8, h)), 0)
    ImageDraw.Draw(img).multiline_text((pad - box[0], pad - box[1]), text, font=font, fill=255,
                                       spacing=int(size * 0.08), align="center")
    return np.asarray(img, np.float32) / 255.0


def fill_mask(mask: np.ndarray, color: str = "#111111", texture: np.ndarray | None = None) -> np.ndarray:
    """RGBA: маска, залитая цветом или текстурой (RGBA того же размера)."""
    h, w = mask.shape
    if texture is not None:
        rgb = texture[:h, :w, :3].astype(np.float32)
    else:
        rgb = np.broadcast_to(np.asarray(hex_rgb(color), np.float32), (h, w, 3))
    return np.concatenate([rgb, mask[..., None] * 255.0], -1).clip(0, 255).astype(np.uint8)


def key_background(rgba: np.ndarray, tolerance: float = 0.12) -> np.ndarray:
    """Альфа для картинки без прозрачности: фон — цвет её рамки (медиана по краю), объект — всё заметно иное."""
    rgb = rgba[..., :3].astype(np.float32) / 255.0
    edge = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    bg = np.median(edge, 0)
    dist = np.sqrt(((rgb - bg) ** 2).sum(-1))
    alpha = smoothstep(tolerance, tolerance * 2.0, dist)
    hard = alpha > 0.5
    hard = dilate(erode(hard, 1.5), 1.5)  # без «пыли» по фону
    return (np.minimum(alpha, blur(hard.astype(np.float32), 0.7)) * 255.0).astype(np.uint8)


# --------------------------------------------------------------------------- #
# Тень
# --------------------------------------------------------------------------- #


def shadow_alpha(alpha: np.ndarray, dx: int = 6, dy: int = 8, sigma: float = 9.0) -> np.ndarray:
    """Тень 0..1 без ореола со стороны света: сдвиг + размытие, минус «след» объекта, сдвинутого к свету."""
    a = np.asarray(alpha, np.float32)
    s = blur_zero(shift(a, dx, dy), sigma)
    length = max(1.0, float(np.hypot(dx, dy)))
    reach = max(2.0 * length, 2.2 * sigma)
    base = np.arctan2(-dy, -dx)  # «к свету»
    sweep = np.zeros_like(a)
    for turn in (-35.0, 0.0, 35.0):  # веер ±35°: гасит ореол и на боках со стороны света, не трогая тень
        ang = base + np.radians(turn)
        for k in (0.25, 0.5, 0.75, 1.0):
            sweep = np.maximum(sweep, shift(a, int(round(np.cos(ang) * reach * k)), int(round(np.sin(ang) * reach * k))))
    keep = 1.0 - np.clip(blur_zero(sweep, 1.2), 0, 1)
    return np.clip(s * keep, 0, 1)


def drop_shadow(rgba: np.ndarray, dx: int = 6, dy: int = 8, sigma: float = 9.0, opacity: float = 0.36,
                color: str = "#22180c") -> np.ndarray:
    """Положить вырезку на её тень (с полем под сдвиг и размытие). Возвращает новый RGBA побольше."""
    pad = int(abs(dx) + abs(dy) + sigma * 3 + 2)
    a = np.pad(rgba, ((pad, pad), (pad, pad), (0, 0)))
    sh = shadow_alpha(a[..., 3].astype(np.float32) / 255.0, dx, dy, sigma) * float(opacity)
    layer = np.zeros_like(a)
    layer[..., :3] = hex_rgb(color)
    layer[..., 3] = np.clip(sh * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return over(layer, a)


# --------------------------------------------------------------------------- #
# Вырезка
# --------------------------------------------------------------------------- #


def _scissor_paper(obj: np.ndarray, border: float, min_border: float, tol: float, jitter: float,
                   seed: int) -> np.ndarray:
    """Бумага вокруг объекта, вырезанная прямыми резами (доля 0..1). Не меньше ``min_border`` px нигде."""
    h, w = obj.shape
    outer = dilate(obj, border + tol * 0.5)
    k = max(1.0, max(h, w) / 420.0)  # контур ищем на уменьшенной маске
    small = np.asarray(Image.fromarray((outer * 255).astype(np.uint8)).resize(
        (max(4, int(w / k)), max(4, int(h / k))), Image.BOX), np.float32) > 127
    small = dilate(small, 1.0)  # уменьшение не «съедает» кайму
    r = rng(seed, "scissor")
    paper_mask = np.zeros((h, w), np.float32)
    parts = components(small)
    biggest = int(parts[0].sum()) if parts else 0
    for part in parts:
        if part.sum() < max(6, biggest * 0.004):
            continue
        pts = simplify(trace_outer(part), max(0.8, tol / k))
        if len(pts) < 3:
            continue
        cut = []
        for x, y in pts:
            ang = r.random() * 2 * np.pi
            amp = r.random() * jitter
            cut.append(((x + 0.5) * k + np.cos(ang) * amp, (y + 0.5) * k + np.sin(ang) * amp))
        paper_mask = np.maximum(paper_mask, polygon_mask(h, w, cut, ss=2))
    guard = blur(dilate(obj, min_border).astype(np.float32), 0.5)
    return np.maximum(paper_mask, guard)


def cutout(rgba: np.ndarray, border: float = 4.0, border_color: str = "#ffffff", scissor: bool = False,
           min_border: float = 3.0, scissor_tol: float = 6.0, scissor_jitter: float = 2.0, cut_line: bool = False,
           seed: int = 1) -> np.ndarray:
    """Вырезка по альфе ``rgba``: белая кайма ``border`` px (3–6), без тени — тень кладёт ``drop_shadow``.

    Пиксели объекта (альфа ≥ 0.5) остаются как были: кайма и линия реза ложатся только снаружи."""
    border = max(0.0, float(border))
    pad = int(border + scissor_tol + scissor_jitter + 4)
    a = np.pad(rgba, ((pad, pad), (pad, pad), (0, 0)))
    alpha = a[..., 3].astype(np.float32) / 255.0
    obj = alpha >= 0.5
    if not obj.any():
        return a
    if scissor:
        paper_a = _scissor_paper(obj, border, min(border, max(1.0, min_border)), scissor_tol, scissor_jitter, seed)
    else:
        paper_a = blur(dilate(obj, border).astype(np.float32), 0.6) if border > 0 else np.zeros_like(alpha)
    paper_a = np.maximum(paper_a, alpha)
    base = np.zeros_like(a)
    tone = 0.985 + 0.015 * value_noise(*alpha.shape, 3.0, seed, "border-tone")
    base[..., :3] = (np.asarray(hex_rgb(border_color), np.float32)[None, None, :] * tone[..., None]).astype(np.uint8)
    base[..., 3] = np.clip(paper_a * 255.0 + 0.5, 0, 255).astype(np.uint8)
    if cut_line and border > 0:
        hard = paper_a > 0.5
        ring = (hard & ~erode(hard, 1.0)) & ~dilate(obj, 1.0)
        line = blur(ring.astype(np.float32), 0.5) * 0.35
        base[..., :3] = (base[..., :3].astype(np.float32) * (1 - line[..., None])
                         + np.asarray(hex_rgb("#8c8578"), np.float32) * line[..., None]).astype(np.uint8)
    return over(base, a)  # объект сверху: непрозрачные пиксели объекта не тронуты ни каймой, ни линией реза
