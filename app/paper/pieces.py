"""Детали коллажа: малярная лента (washi), резиновый штамп, растр (halftone), «старое фото», газетная колонка.

Всё — RGBA numpy, детерминированно по ``seed``. Шрифты — из библиотеки сервиса (``core.load_font``).
"""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw

from app.paper.core import (
    blur, clamp_size, hex_rgb, load_font, luminance, octaves, over, rng, smoothstep, value_noise,
)
from app.paper.scissors import shape_points
from app.paper.textures import paper

# --------------------------------------------------------------------------- #
# Малярная лента
# --------------------------------------------------------------------------- #

TAPE_PATTERNS = ("plain", "stripes", "dots", "grid")


def tape(w: int = 360, h: int = 90, color: str = "#e9d9a6", opacity: float = 0.62, seed: int = 1,
         pattern: str = "plain", pattern_color: str | None = None) -> np.ndarray:
    """Полоска ленты: полупрозрачная, концы оторваны мелким неровным зубцом, лёгкие складки вдоль."""
    w, h = clamp_size(w, h)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    r = rng(seed, "tape")
    # Оторванные концы: зубцы 2–4 px с шагом 3–6 px, плюс медленный «увод» линии отрыва.
    ends = []
    for side in ("l", "r"):
        period = r.uniform(3.0, 6.0)
        phase = r.random() * period
        saw = np.abs(((yy[:, 0] + phase) % period) / period - 0.5) * 2.0
        drift = (value_noise(h, 1, max(8.0, h / 2.5), seed, f"tape-{side}")[:, 0] - 0.5) * h * 0.18
        jag = r.uniform(2.0, 4.0) * saw + (value_noise(h, 1, 2.0, seed, f"tape-j{side}")[:, 0]) * 2.0
        ends.append(4.0 + np.abs(drift) + jag)
    left, right = ends
    inside = (xx >= left[:, None]) & (xx <= (w - 1 - right)[:, None])
    alpha = blur(inside.astype(np.float32), 0.55)
    # Неровная плотность и складки вдоль ленты.
    density = 0.88 + 0.12 * value_noise(h, w, max(h, w) / 3.0, seed, "tape-dens")
    # Складки — 1–3 длинные светлые морщинки ВДОЛЬ ленты (медленно гуляют по высоте), не «карта высот».
    wrinkle = np.zeros((h, w), np.float32)
    for k in range(int(r.integers(1, 4))):
        y0 = h * r.uniform(0.2, 0.8)
        wander = (value_noise(1, w, max(40.0, w / 2.0), seed, f"tape-wr{k}")[0] - 0.5) * h * 0.35
        wrinkle += np.exp(-((yy - (y0 + wander[None, :])) / max(1.2, h * 0.035)) ** 2) * r.uniform(0.06, 0.14)
    edge = np.maximum(smoothstep(h * 0.12, 0, yy), smoothstep(h * 0.88, h, yy)) * 0.12  # края чуть плотнее
    a = alpha * float(opacity) * density + alpha * edge
    rgb = np.broadcast_to(np.asarray(hex_rgb(color), np.float32), (h, w, 3)).copy()
    rgb += wrinkle[..., None] * 255.0 * 0.5
    pat = str(pattern or "plain")
    if pat != "plain":
        pc = np.asarray(hex_rgb(pattern_color or "#ffffff"), np.float32)
        cell = max(6.0, h / 5.0)
        if pat == "stripes":
            on = (((xx + yy) / cell) % 1.0) < 0.35
        elif pat == "dots":
            fx, fy = (xx / cell) % 1.0 - 0.5, (yy / cell) % 1.0 - 0.5
            on = fx * fx + fy * fy < 0.07
        else:  # grid
            on = ((xx / cell) % 1.0 < 0.12) | ((yy / cell) % 1.0 < 0.12)
        k = blur(on.astype(np.float32), 0.6)[..., None] * 0.85
        rgb = rgb * (1 - k) + pc * k
    out = np.concatenate([np.clip(rgb, 0, 255), np.clip(a, 0, 1)[..., None] * 255.0], -1)
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


# --------------------------------------------------------------------------- #
# Резиновый штамп
# --------------------------------------------------------------------------- #

STAMP_FRAMES = ("ring", "box", "none")


def stamp(text: str = "АРХИВ", size: int = 420, color: str = "#c8322b", seed: int = 1, frame: str = "ring",
          shape: str | None = None, family: str = "Oswald", sub: str = "", ink: float = 0.85) -> np.ndarray:
    """Оттиск штампа: текст (и надпись по кругу ``sub``) или фигура; краска неровная — пропуски, пятна, рваный край."""
    size = int(min(max(64, size), 2000))
    ss = 2
    S = size * ss
    img = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(img)
    cx = cy = S / 2
    lw = max(3, int(S * 0.028))
    if shape:
        d.polygon(shape_points(shape, S, S, seed), fill=255)
    else:
        lines = [t for t in str(text or "").split("\n") if t.strip()][:3] or ["OK"]
        ring_sub = bool(sub) and frame == "ring"
        r_out = S / 2 - lw  # внешнее кольцо
        r_in = S * (0.36 if ring_sub else 0.41)  # внутреннее; между ними — надпись по кругу
        if frame == "ring":
            d.ellipse([cx - r_out, cy - r_out, cx + r_out, cy + r_out], outline=255, width=lw)
            d.ellipse([cx - r_in, cy - r_in, cx + r_in, cy + r_in], outline=255, width=max(2, lw // 2))
            box_w, box_h = r_in * 1.45, r_in * 1.05
        elif frame == "box":
            d.rectangle([lw, S * 0.28, S - lw, S * 0.72], outline=255, width=lw)
            box_w, box_h = S * 0.84, S * 0.38
        else:
            box_w, box_h = S * 0.92, S * 0.8
        fsize = int(S * 0.22)
        font = load_font(family, fsize, 700)
        for _ in range(12):  # кегль под рамку: по ширине самой длинной строки и по высоте всех строк
            widest = max(d.textlength(t, font=font) for t in lines)
            k = min(box_w / max(1.0, widest), box_h / (fsize * 1.08 * len(lines)))
            if k >= 1:
                break
            fsize = max(8, int(fsize * k * 0.98))
            font = load_font(family, fsize, 700)
        y = cy - fsize * 1.08 * len(lines) / 2 - fsize * 0.1
        for t in lines:
            tw = d.textlength(t, font=font)
            d.text((cx - tw / 2, y), t, font=font, fill=255)
            y += fsize * 1.08
        if ring_sub:
            band = r_out - lw / 2 - (r_in + lw / 4)
            small = load_font(family, max(8, int(band * 0.62)), 700)
            rad = (r_out - lw / 2 + r_in + lw / 4) / 2  # середина полосы между кольцами
            chars = list(str(sub).upper())
            widths = [d.textlength(ch, font=small) + band * 0.08 for ch in chars]
            span = min(np.pi * 1.7, sum(widths) / rad)
            a = -np.pi / 2 - span / 2
            gs = int(band * 1.4)
            for ch, cw in zip(chars, widths):
                step = cw / sum(widths) * span
                mid = a + step / 2
                glyph = Image.new("L", (gs, gs), 0)
                ImageDraw.Draw(glyph).text((gs / 2, gs / 2), ch, font=small, fill=255, anchor="mm")
                glyph = glyph.rotate(-np.degrees(mid) - 90, resample=Image.BICUBIC)
                gx, gy = cx + np.cos(mid) * rad - gs / 2, cy + np.sin(mid) * rad - gs / 2
                img.paste(255, (int(round(gx)), int(round(gy))), glyph)
                a += step
    m = np.asarray(img.resize((size, size), Image.BOX), np.float32) / 255.0
    # Краска: неровная плотность (крупный шум), пропуски (мелкий шум), рваный край оттиска.
    dens = 0.55 + 0.75 * value_noise(size, size, size / 5.0, seed, "ink")
    holes = value_noise(size, size, 2.2, seed, "holes")
    edge = blur(m, 1.2) + octaves(size, size, (6.0, 2.0), (0.5, 0.3), seed, "stamp-edge")
    shape_a = smoothstep(0.42, 0.58, edge) * (m > 0.05)
    a = shape_a * np.clip(dens, 0, 1) * (1 - smoothstep(0.62, 0.8, holes) * 0.9) * float(ink)
    rgb = np.broadcast_to(np.asarray(hex_rgb(color), np.float32), (size, size, 3))
    out = np.concatenate([rgb, np.clip(a, 0, 1)[..., None] * 255.0], -1)
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


# --------------------------------------------------------------------------- #
# Растр (halftone)
# --------------------------------------------------------------------------- #


def _dots(dark: np.ndarray, cell: float, angle: float) -> np.ndarray:
    """Доля краски 0..1: круглые точки сетки шагом ``cell`` px под углом ``angle``°, площадь точки = темнота."""
    h, w = dark.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    a = np.radians(angle)
    u = (xx * np.cos(a) + yy * np.sin(a)) / cell
    v = (-xx * np.sin(a) + yy * np.cos(a)) / cell
    fu, fv = u - np.round(u), v - np.round(v)
    dist = np.sqrt(fu * fu + fv * fv)
    radius = np.sqrt(np.clip(dark, 0, 1) / np.pi)  # площадь круга радиуса r в ячейке 1×1 = темнота
    radius = np.where(dark > 0.785, radius + (dark - 0.785) * 0.8, radius)  # тёмное сливается в сплошное
    aa = 0.75 / cell
    return smoothstep(radius + aa, radius - aa, dist)


def halftone(rgba: np.ndarray, lpi: float = 45.0, dpi: float = 300.0, angle: float = 45.0, ink: str = "#1b1b1b",
             paper_color: str = "#f1e9d6", duotone: str | None = None, duo_angle: float | None = None,
             contrast: float = 1.15) -> np.ndarray:
    """Растр: точки ``lpi`` линий на дюйм при ``dpi`` (шаг = dpi/lpi px) под углом ``angle``°.

    Одна краска ``ink`` по бумаге ``paper_color``; ``duotone`` — вторая краска (акцент) своим углом (+30°) по светам
    и полутонам, как двухкрасочная печать. Прозрачность исходника сохраняется."""
    cell = max(2.5, float(dpi) / max(1.0, float(lpi)))
    lum = luminance(rgba)
    lum = blur(lum, cell * 0.35)
    lum = np.clip((lum - 0.5) * float(contrast) + 0.5, 0, 1)
    dark = 1.0 - lum
    ink_k = _dots(dark ** 1.1, cell, angle)
    pc = np.asarray(hex_rgb(paper_color), np.float32)
    rgb = np.broadcast_to(pc, lum.shape + (3,)).copy()
    if duotone:
        dc = np.asarray(hex_rgb(duotone), np.float32)
        mid = np.clip(1.0 - np.abs(lum - 0.5) * 2.4, 0, 1) * 0.7  # акцент — только по полутонам
        duo_k = _dots(mid, cell * 1.05, angle + 30.0 if duo_angle is None else duo_angle)
        rgb = rgb * (1 - duo_k[..., None]) + rgb * dc / 255.0 * duo_k[..., None]  # краски перемножаются
        ink_k = _dots(np.clip(dark - 0.25, 0, 1) ** 1.2 * 1.3, cell, angle)
    ic = np.asarray(hex_rgb(ink), np.float32)
    rgb = rgb * (1 - ink_k[..., None]) + rgb * ic / 255.0 * ink_k[..., None]
    out = np.concatenate([rgb, rgba[..., 3:4].astype(np.float32)], -1)
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


# --------------------------------------------------------------------------- #
# Старое фото
# --------------------------------------------------------------------------- #


def old_photo(rgba: np.ndarray, seed: int = 1, emboss: float = 0.55, sepia: float = 0.9, scratches: int = 14,
              vignette: float = 0.45, grain: float = 0.07, fade: float = 0.12, frame: int = 0) -> np.ndarray:
    """«Старое фото»: рельеф по карте высот (яркость), сепия, царапины, пыль, зерно, виньетка; ``frame`` — белое поле."""
    h, w = rgba.shape[:2]
    lum = luminance(rgba)
    height_map = blur(lum, 1.6)
    gy, gx = np.gradient(height_map)
    shade = (-gx - gy) * 6.0  # свет сверху-слева
    lum2 = np.clip(lum + shade * float(emboss), 0, 1)
    lum2 = fade + lum2 * (1 - fade * 1.6)  # приподнятые тени, приглушённые света
    noise = rng(seed, "photo-grain").normal(0, grain, (h, w)).astype(np.float32)
    lum2 = np.clip(lum2 + blur(noise, 0.6) * 1.4, 0, 1)
    dark, light = np.asarray(hex_rgb("#2b1a0e"), np.float32), np.asarray(hex_rgb("#f2e2c2"), np.float32)
    tone = dark + (light - dark) * lum2[..., None]
    grey = np.repeat(lum2[..., None] * 255.0, 3, -1)
    rgb = grey * (1 - sepia) + tone * sepia
    # Царапины: тонкие длинные почти вертикальные линии (светлые и редкие тёмные) и пылинки.
    r = rng(seed, "scratch")
    layer_l, layer_d = Image.new("L", (w, h), 0), Image.new("L", (w, h), 0)
    dl, dd = ImageDraw.Draw(layer_l), ImageDraw.Draw(layer_d)
    for i in range(int(scratches)):
        x = r.random() * w
        y0 = r.random() * h * 0.6
        length = h * r.uniform(0.15, 0.8)
        pts, steps = [], 8
        for k in range(steps + 1):
            pts.append((x + np.sin(k * 0.7 + i) * r.uniform(0.5, 3.0), y0 + length * k / steps))
            x += r.normal(0, 1.2)
        (dd if r.random() < 0.25 else dl).line(pts, fill=int(r.uniform(90, 200)), width=1)
    for _ in range(int(w * h / 9000)):
        x, y, rad = r.random() * w, r.random() * h, r.uniform(0.6, 2.2)
        (dl if r.random() < 0.5 else dd).ellipse([x - rad, y - rad, x + rad, y + rad], fill=int(r.uniform(80, 180)))
    sl = blur(np.asarray(layer_l, np.float32) / 255.0, 0.5)
    sd = blur(np.asarray(layer_d, np.float32) / 255.0, 0.5)
    rgb = rgb + (255.0 - rgb) * sl[..., None] * 0.8
    rgb = rgb * (1 - sd[..., None] * 0.6)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    rr = np.sqrt(((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2) / np.sqrt(2)
    vig = 1.0 - float(vignette) * smoothstep(0.35, 1.0, rr) - 0.06 * value_noise(h, w, max(h, w) / 4, seed, "vig")
    rgb = rgb * vig[..., None]
    out = np.concatenate([rgb, rgba[..., 3:4].astype(np.float32)], -1)
    out = np.clip(out + 0.5, 0, 255).astype(np.uint8)
    if frame > 0:
        f = int(frame)
        card = np.zeros((h + f * 2, w + f * 2, 4), np.uint8)
        card[..., :3] = hex_rgb("#f4eedf")
        card[..., 3] = 255
        out = over(card, out, f, f)
    return out


# --------------------------------------------------------------------------- #
# Газетная колонка
# --------------------------------------------------------------------------- #


def _text_lines(draw: ImageDraw.ImageDraw, x: float, y: float, width: float, lines: int, line_h: float,
                r: np.random.Generator, color: tuple[int, int, int, int], indent: bool = True) -> float:
    """Псевдотекст: серые «слова»-плашки по строкам, выключка по ширине, абзацы с отступом."""
    xh = line_h * 0.52
    for i in range(lines):
        para_end = r.random() < 0.13 or i == lines - 1
        start = x + (line_h * 1.2 if indent else 0)
        end = x + width * (r.uniform(0.35, 0.8) if para_end else 1.0)
        words = []
        cx = start
        while cx < end - line_h * 0.8:
            ww = line_h * r.choice([0.9, 1.3, 1.8, 2.4, 3.1, 3.8, 4.6])
            words.append(min(ww, end - cx))
            cx += ww + line_h * 0.42
        if not words:
            y += line_h
            continue
        gap = line_h * 0.42 if para_end else (end - start - sum(words)) / max(1, len(words) - 1)
        cx = start
        for ww in words:
            draw.rounded_rectangle([cx, y + (line_h - xh) / 2, cx + ww, y + (line_h + xh) / 2],
                                   radius=xh * 0.25, fill=color)
            cx += ww + gap
        y += line_h
        indent = para_end
    return y


def newspaper(w: int = 760, h: int = 1100, headline: str = "ГОРОД, КОТОРЫЙ ИСЧЕЗ", columns: int = 2,
              seed: int = 1, family: str = "PT Serif", sub: str = "", photo: bool = True,
              ink: str = "#1d1b18") -> np.ndarray:
    """Газетная колонка: заголовок шрифтом библиотеки (PT Serif), линейки, колонки псевдотекста, место под фото."""
    w, h = clamp_size(w, h)
    base = paper(w, h, "newsprint", seed)
    img = Image.fromarray(base[..., :3], "RGB")  # рисуем по RGB: полупрозрачная краска не делает дыр в альфе листа
    d = ImageDraw.Draw(img, "RGBA")
    r = rng(seed, "news")
    m = int(w * 0.06)
    ic = hex_rgb(ink)
    y = m * 0.8
    # Заголовок: кегль под ширину, до 3 строк.
    fsize = int(w * 0.12)
    words = str(headline or "").split()
    lines: list[str] = []
    for _ in range(14):
        font = load_font(family, fsize, 700)
        lines, cur = [], ""
        for wd in words:
            test = (cur + " " + wd).strip()
            if d.textlength(test, font=font) <= w - 2 * m or not cur:
                cur = test
            else:
                lines.append(cur)
                cur = wd
        if cur:
            lines.append(cur)
        if len(lines) <= 3 and all(d.textlength(t, font=font) <= w - 2 * m for t in lines):
            break
        fsize = int(fsize * 0.9)
    font = load_font(family, fsize, 700)
    d.line([m, y, w - m, y], fill=ic + (255,), width=max(2, w // 240))
    y += fsize * 0.28
    for t in lines:
        d.text((m, y), t, font=font, fill=ic + (255,))
        y += fsize * 1.08
    y += fsize * 0.12
    if sub:
        sfont = load_font(family, int(fsize * 0.36), 400)
        d.text((m, y), sub, font=sfont, fill=ic + (230,))
        y += fsize * 0.5
    d.line([m, y, w - m, y], fill=ic + (255,), width=max(1, w // 480))
    d.line([m, y + 5, w - m, y + 5], fill=ic + (255,), width=max(1, w // 480))
    y += fsize * 0.35
    cols = max(1, min(4, int(columns)))
    gutter = w * 0.035
    cw = (w - 2 * m - gutter * (cols - 1)) / cols
    line_h = max(7.0, w * 0.021)
    grey = ic + (96,)  # псевдотекст — серый, не чёрный: читается как «текст», не спорит с заголовком
    top = y
    photo_box = None
    if photo and h - top > w * 0.6:
        pw = cw * min(2, cols) + gutter * (min(2, cols) - 1)
        ph = pw * 0.62
        photo_box = (int(m), int(top), int(m + pw), int(top + ph))
    for c in range(cols):
        x = m + c * (cw + gutter)
        yy = top
        if photo_box and x < photo_box[2]:
            yy = photo_box[3] + line_h * 0.9
        n = int((h - m - yy) / line_h)
        if n > 0:
            _text_lines(d, x, yy, cw, n, line_h, r, grey)
        if c:
            gx = x - gutter / 2
            d.line([gx, top, gx, h - m], fill=ic + (90,), width=1)
    out = np.concatenate([np.asarray(img, np.uint8), np.full((h, w, 1), 255, np.uint8)], -1)
    if photo_box:
        x0, y0, x1, y1 = photo_box
        pw, ph = x1 - x0, y1 - y0
        yy, xx = np.mgrid[0:ph, 0:pw].astype(np.float32)
        scene = 0.35 + 0.5 * (yy / ph) + 0.25 * octaves(ph, pw, (pw / 3, pw / 9), (1.0, 0.5), seed, "news-photo")
        scene = np.clip(scene, 0, 1)
        g = (scene * 255).astype(np.uint8)
        pic = halftone(np.stack([g, g, g, np.full_like(g, 255)], -1), lpi=55, dpi=300, angle=45, ink=ink,
                       paper_color="#e8e4d8")
        out = over(out, pic, x0, y0)
    return out

