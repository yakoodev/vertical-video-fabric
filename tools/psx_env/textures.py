"""Текстуры окружения «Прыг-скок» v3 — рисуются кодом (своё, CC0): двор панелек, кабинет, лес и изба.

    python tools/psx_env/textures.py OUT_DIR        — все PNG в OUT_DIR (+ лист tex_sheet.png)

Размеры 64–256 px, запечённые свет/грязь/потёки; в движке — ближайший фильтр, без огрубления (psxTexRes 0).
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paint import (blend, cracks, drips, edge_ao, fill, hexc, mask_draw, ramp, rect_mask, rng, shade, speckle,  # noqa: E402
                   text_lines, to_png, vgrad, vnoise)

T: dict = {}


def tex(name):
    def deco(fn):
        T[name] = fn
        return fn
    return deco


# =========================================================================== двор
@tex("asphalt")
def asphalt():
    w = h = 256
    n = vnoise(w, h, 8, 8, 1, 5)
    img = ramp(n, [(0, "#2e2e30"), (0.5, "#45454a"), (1, "#5a5a5e")])
    # заплатки: прямоугольники свежего (темнее) асфальта
    r = rng(2)
    for _ in range(4):
        x0, y0 = r.integers(0, 200), r.integers(0, 200)
        m = rect_mask(w, h, [(x0, y0, x0 + r.integers(30, 70), y0 + r.integers(20, 60))])
        img = blend(img, img * 0.72, m)
        img = blend(img, img * 0.6, np.clip(m - np.roll(m, 2, 0), 0, 1))  # шов заплатки
    img = blend(img, hexc("#8a8a8a"), speckle(w, h, 3, 0.06) * 0.5)
    img = blend(img, hexc("#1a1a1c"), speckle(w, h, 4, 0.05) * 0.6)
    c = cracks(w, h, 5, n=9, length=70)
    img = blend(img, hexc("#121214"), c * 0.95)
    img = blend(img, img * 1.25, np.roll(c, 1, 0) * (1 - c) * 0.4)
    wet = np.clip((vnoise(w, h, 3, 3, 6, 3) - 0.62) * 4, 0, 1)
    img = blend(img, hexc("#1d2026"), wet * 0.7)  # мокрые пятна
    return img


@tex("ground")
def ground():
    w = h = 256
    n = vnoise(w, h, 6, 6, 11, 5)
    img = ramp(n, [(0, "#2a2219"), (0.45, "#3d3224"), (0.75, "#4b3f2d"), (1, "#5a4c36")])
    r = rng(12)
    grass = np.zeros((h, w))

    def g(d, s):
        for _ in range(900):
            x, y = r.random() * w, r.random() * h
            if vnoise_cache[int(y) % h, int(x) % w] < 0.45:
                continue
            ln = 2 + r.random() * 5
            a = -math.pi / 2 + r.normal(0, 0.5)
            d.line([x, y, x + math.cos(a) * ln, y + math.sin(a) * ln], fill=int(120 + r.random() * 135))
    vnoise_cache = vnoise(w, h, 5, 5, 13, 3)
    grass = mask_draw(w, h, g)
    img = blend(img, hexc("#7a6a3e"), grass * 0.85)  # сухая трава
    leaves = speckle(w, h, 14, 0.012)
    img = blend(img, hexc("#6e3a1c"), leaves)
    img = blend(img, hexc("#8a8478"), speckle(w, h, 15, 0.01))  # камешки
    wet = np.clip((vnoise(w, h, 4, 4, 16, 3) - 0.6) * 4, 0, 1)
    img = blend(img, hexc("#1c1812"), wet * 0.65)
    return img


@tex("concrete")
def concrete():
    w = h = 128
    n = vnoise(w, h, 6, 6, 21, 5)
    img = ramp(n, [(0, "#5a5852"), (0.5, "#76736a"), (1, "#8e8a7f")])
    img = blend(img, hexc("#3a3833"), speckle(w, h, 22, 0.05) * 0.6)
    img = blend(img, hexc("#2a2925"), cracks(w, h, 23, n=3, length=30) * 0.8)
    img = shade(img, vgrad(w, h, 1.0, 0.75))  # грязь снизу
    img = blend(img, hexc("#2e3a24"), np.clip((vnoise(w, h, 4, 4, 24, 3) - 0.7) * 3, 0, 1) * 0.5)  # мох/плесень
    return img


@tex("panel")
def panel():
    """Фасад панельки: 2 пролёта × 2 этажа (6 × 5.6 м). Окно в каждой панели: тёмное стекло, рама, подоконник."""
    w = h = 256
    n = vnoise(w, h, 8, 8, 31, 5)
    img = ramp(n, [(0, "#8d8a82"), (0.5, "#a19d93"), (1, "#b2ada1")])
    r = rng(32)
    # тон панелей чуть разный
    for i in range(2):
        for j in range(2):
            k = 0.9 + 0.15 * r.random()
            img[j * 128:(j + 1) * 128, i * 128:(i + 1) * 128] *= k
    img = blend(img, hexc("#5e5b55"), speckle(w, h, 33, 0.04) * 0.4)
    # окна: 128×128 на панель, окно ~ 1.5 × 1.5 м → 64×68 px
    win = np.zeros((h, w))
    frame = np.zeros((h, w))
    sill = np.zeros((h, w))
    for i in range(2):
        for j in range(2):
            x0, y0 = i * 128 + 32, j * 128 + 30
            win += rect_mask(w, h, [(x0, y0, x0 + 64, y0 + 66)])
            frame += rect_mask(w, h, [(x0, y0, x0 + 64, y0 + 3), (x0, y0 + 63, x0 + 64, y0 + 66), (x0, y0, x0 + 3, y0 + 66),
                                      (x0 + 61, y0, x0 + 64, y0 + 66), (x0 + 30, y0, x0 + 34, y0 + 66),
                                      (x0 + 34, y0 + 22, x0 + 64, y0 + 25)])
            sill += rect_mask(w, h, [(x0 - 4, y0 + 66, x0 + 68, y0 + 70)])
    glass = ramp(vnoise(w, h, 4, 4, 34, 2), [(0, "#0e1218"), (1, "#1f2834")])
    # блик неба в стекле — диагональ
    yy, xx = np.mgrid[0:h, 0:w]
    glint = (np.sin((xx + yy) * 0.12) > 0.92).astype(float) * 0.35
    glass = blend(glass, hexc("#4a5a70"), glint)
    img = blend(img, glass, np.clip(win, 0, 1))
    img = blend(img, hexc("#d8d2c4"), np.clip(frame, 0, 1) * 0.9)
    img = blend(img, hexc("#6d6a64"), np.clip(sill, 0, 1))
    # швы панелей (герметик) — тёмные, с подтёками
    seams = rect_mask(w, h, [(0, 0, w, 3), (0, 127, w, 130), (0, 0, 3, h), (127, 0, 130, h)])
    img = blend(img, hexc("#3a3631"), seams * 0.9)
    # потёки из-под подоконников и из швов
    dr = drips(w, h, 35, n=26, x_range=(0, 1), y0_range=(0.0, 0.05), length=(0.1, 0.45), width=(2, 6), strength=0.45)
    dr2 = np.roll(drips(w, h, 36, n=10, y0_range=(0.0, 0.02), length=(0.2, 0.5), width=(3, 7), strength=0.5), 98, 0)
    dirt = np.clip(dr + dr2, 0, 1) * (1 - np.clip(win, 0, 1))
    img = blend(img, hexc("#4a4236"), dirt)
    img = blend(img, hexc("#3c362e"), cracks(w, h, 37, n=4, length=25) * 0.6 * (1 - np.clip(win, 0, 1)))
    return img


@tex("panel_base")
def panel_base():
    """Цоколь/первый этаж: тёмная штукатурка, продухи подвала, каракули."""
    w, h = 256, 128
    n = vnoise(w, h, 8, 4, 41, 5)
    img = ramp(n, [(0, "#4a4640"), (0.6, "#5e5850"), (1, "#6c665c")])
    img = shade(img, vgrad(w, h, 1.0, 0.7))
    vents = rect_mask(w, h, [(30, 96, 52, 108), (150, 96, 172, 108), (220, 96, 242, 108)])
    img = blend(img, hexc("#0c0c0c"), vents)
    r = rng(42)

    def scrib(d, s):
        for k in range(3):
            x, y = 60 + k * 50 + r.integers(-10, 10), 50 + r.integers(-15, 15)
            col = [180, 255, 220][k]
            pts = [(x + i * 3, y + r.integers(-6, 6)) for i in range(10)]
            d.line(pts, fill=col, width=2)
    sc = mask_draw(w, h, scrib)
    img = blend(img, hexc("#6a2a2a"), sc * 0.7)
    img = blend(img, hexc("#2a2622"), drips(w, h, 43, n=20, y0_range=(0, 0.2), length=(0.3, 0.8), width=(2, 6), strength=0.5))
    return img


@tex("win_lit")
def win_lit():
    """Атлас светящихся окон 128×128: 4 варианта по 64×64 (тёплые шторы, жёлтое с цветком, синий телевизор, силуэт)."""
    w = h = 128
    img = np.zeros((h, w, 3))
    variants = [("#ffb45a", "#c86a2a"), ("#ffd889", "#d8a050"), ("#7a9ad8", "#3a4a8a"), ("#ff9a4a", "#a84a1a")]
    for k, (c0, c1) in enumerate(variants):
        x0, y0 = (k % 2) * 64, (k // 2) * 64
        n = vnoise(64, 64, 4, 4, 50 + k, 3)
        yy, xx = np.mgrid[0:64, 0:64]
        g = np.clip(1 - np.hypot(xx - 32, yy - 26) / 46, 0, 1)
        cell = ramp(g * 0.8 + n * 0.2, [(0, c1), (1, c0)])
        if k == 0:  # шторы складками
            folds = (np.sin(xx * 0.55) * 0.5 + 0.5) * 0.35
            cell = shade(cell, 1 - folds)
        if k == 1:  # цветок на подоконнике
            m = mask_draw(64, 64, lambda d, s: (d.ellipse([22, 34, 42, 54], fill=255), d.rectangle([26, 50, 38, 62], fill=255)))
            cell = blend(cell, hexc("#2a1a10"), m)
        if k == 2:  # телевизор мерцает — тёмная комната, голубой квадрат
            cell = shade(cell, 0.55)
            m = rect_mask(64, 64, [(20, 30, 44, 50)])
            cell = blend(cell, hexc("#c8dcff"), m * 0.8)
        if k == 3:  # силуэт человека в окне
            m = mask_draw(64, 64, lambda d, s: (d.ellipse([26, 14, 38, 28], fill=255), d.polygon([(20, 64), (24, 30), (40, 30), (44, 64)], fill=255)))
            cell = blend(cell, hexc("#1a0e08"), m * 0.95)
        # рама (крест) и обвод
        fr = rect_mask(64, 64, [(0, 0, 64, 4), (0, 60, 64, 64), (0, 0, 4, 64), (60, 0, 64, 64), (30, 0, 34, 64), (34, 22, 64, 25)])
        cell = blend(cell, hexc("#d8cdb8") * 0.55, fr)
        img[y0:y0 + 64, x0:x0 + 64] = cell
    return img


@tex("balcony")
def balcony():
    """Фронт балкона: рифлёный лист (бледно-голубой), ржавчина, низ плиты; 128×64."""
    w, h = 128, 64
    xx = np.arange(w)
    rib = (np.sin(xx * 0.8) * 0.5 + 0.5)[None, :].repeat(h, 0)
    base = ramp(vnoise(w, h, 6, 3, 61, 4), [(0, "#7c8e94"), (1, "#9cb0b4")])
    img = shade(base, 0.82 + 0.25 * rib)
    rust = np.clip(drips(w, h, 62, n=10, y0_range=(0, 0.1), length=(0.3, 0.9), width=(2, 5), strength=0.8), 0, 1)
    img = blend(img, hexc("#6a3a1e"), rust)
    img = blend(img, hexc("#5a3018"), np.clip((vnoise(w, h, 5, 3, 63, 3) - 0.72) * 4, 0, 1))
    img = blend(img, hexc("#6f6b62"), rect_mask(w, h, [(0, 54, w, 64)]))  # торец плиты
    img = blend(img, hexc("#2a2723"), rect_mask(w, h, [(0, 52, w, 54), (0, 0, w, 3)]))
    return img


@tex("door_metal")
def door_metal():
    """Подъездная дверь: коричневый металл, домофон, ручка, номер, царапины; 64×128."""
    w, h = 64, 128
    img = ramp(vnoise(w, h, 4, 8, 71, 4), [(0, "#3a2418"), (1, "#56382a")])
    img = shade(img, edge_ao(w, h, 4, 0.5))
    panel = rect_mask(w, h, [(6, 8, 58, 60), (6, 66, 58, 120)])
    img = blend(img, img * 1.18, panel)
    img = blend(img, img * 0.6, rect_mask(w, h, [(6, 60, 58, 62), (6, 120, 58, 122)]))
    # домофон
    img = blend(img, hexc("#8a8a86"), rect_mask(w, h, [(42, 30, 56, 52)]))
    for i in range(3):
        for j in range(4):
            img = blend(img, hexc("#222222"), rect_mask(w, h, [(44 + i * 4, 36 + j * 4, 46 + i * 4, 38 + j * 4)]))
    img = blend(img, hexc("#30303a"), rect_mask(w, h, [(44, 31, 54, 34)]))
    # ручка
    img = blend(img, hexc("#9a948a"), rect_mask(w, h, [(8, 62, 12, 80)]))
    # царапины и ржавчина
    sc = cracks(w, h, 72, n=5, length=12, wrap=False)
    img = blend(img, hexc("#8a7a6a"), sc * 0.5)
    img = blend(img, hexc("#6a3a1a"), drips(w, h, 73, n=6, y0_range=(0.7, 0.9), length=(0.1, 0.3), strength=0.7))
    return img


def chipped(color, seed, rust="#5a2e16"):
    w = h = 64
    img = ramp(vnoise(w, h, 4, 4, seed, 4), [(0, color), (1, color)]) * (0.85 + 0.3 * vnoise(w, h, 8, 8, seed + 1, 3))[..., None]
    chips = np.clip((vnoise(w, h, 6, 6, seed + 2, 4) - 0.66) * 5, 0, 1)
    img = blend(img, ramp(vnoise(w, h, 8, 8, seed + 3, 3), [(0, "#3a1c0e"), (1, rust)]), chips)
    img = blend(img, hexc("#e8e0d0") * 0.75, np.clip(np.roll(chips, 1, 1) - chips, 0, 1) * 0.4)
    return np.clip(img, 0, 1)


@tex("metal_red")
def metal_red():
    return chipped("#a8322a", 81)


@tex("metal_blue")
def metal_blue():
    return chipped("#3a6a9a", 82)


@tex("metal_yellow")
def metal_yellow():
    return chipped("#c8a030", 83)


@tex("metal_green")
def metal_green():
    return chipped("#3a6a40", 84)


@tex("metal_dark")
def metal_dark():
    return chipped("#2c2e30", 85, rust="#4a2a18")


@tex("chain")
def chain():
    w, h = 16, 64
    img = fill(w, h, "#1a1612")

    def fn(d, s):
        for i in range(8):
            y = i * 8
            if i % 2 == 0:
                d.ellipse([4, y, 11, y + 9], outline=255, width=2)
            else:
                d.line([7, y, 7, y + 9], fill=255, width=2)
    img = blend(img, hexc("#7a7068"), mask_draw(w, h, fn))
    return img


@tex("wood_paint")
def wood_paint():
    """Доски, крашенные зелёным, облупились до серого дерева, щели; 128."""
    w = h = 128
    grain = vnoise(w, h, 2, 16, 91, 4)
    wood = ramp(grain, [(0, "#4a3e30"), (1, "#6e5e48")])
    paint = ramp(vnoise(w, h, 6, 6, 92, 3), [(0, "#2e5a36"), (1, "#41744a")])
    chips = np.clip((vnoise(w, h, 8, 8, 93, 4) - 0.55) * 4, 0, 1)
    img = blend(paint, wood, chips)
    for i in range(4):  # 4 доски
        img = blend(img, hexc("#0e0c0a"), rect_mask(w, h, [(0, i * 32, w, i * 32 + 2)]))
    img = blend(img, hexc("#1a1510"), rect_mask(w, h, [(10, 14, 12, 16), (114, 14, 116, 16), (10, 46, 12, 48), (114, 46, 116, 48)]))
    return img


@tex("wood_old")
def wood_old():
    """Серые старые доски с волокном и сучками; 128."""
    w = h = 128
    grain = vnoise(w, h, 3, 24, 101, 5)
    img = ramp(grain, [(0, "#3e3830"), (0.5, "#5a524a"), (1, "#7a7064")])
    for i in range(4):
        img = blend(img, hexc("#14110e"), rect_mask(w, h, [(0, i * 32, w, i * 32 + 2)]))
    knots = mask_draw(w, h, lambda d, s: [d.ellipse([x, y, x + 6, y + 4], fill=255) for x, y in ((30, 10), (90, 50), (60, 80), (12, 110))])
    img = blend(img, hexc("#2a2018"), knots * 0.8)
    img = shade(img, 0.9 + 0.2 * vnoise(w, h, 8, 8, 102, 3))
    return img


@tex("slide_steel")
def slide_steel():
    w, h = 64, 128
    img = ramp(vnoise(w, h, 2, 8, 111, 4), [(0, "#7a8088"), (1, "#a8b0b8")])
    xx = np.arange(w)
    img = shade(img, (0.85 + 0.3 * np.exp(-((xx - 32) / 10) ** 2))[None, :].repeat(h, 0))  # блик по середине
    img = blend(img, hexc("#5a3018"), np.clip(1 - np.minimum(xx, w - 1 - xx)[None, :].repeat(h, 0) / 8, 0, 1) * 0.6)
    img = blend(img, hexc("#3a3a3a"), cracks(w, h, 112, n=4, length=20) * 0.4)
    return img


@tex("sand")
def sand():
    w = h = 128
    img = ramp(vnoise(w, h, 8, 8, 121, 5), [(0, "#5a4c38"), (0.5, "#6e5e46"), (1, "#86745a")])
    img = blend(img, hexc("#3a3024"), speckle(w, h, 122, 0.08) * 0.6)
    img = blend(img, hexc("#c8b898"), speckle(w, h, 123, 0.01))
    img = blend(img, hexc("#2a2218"), np.clip((vnoise(w, h, 3, 3, 124, 3) - 0.6) * 3, 0, 1) * 0.6)
    return img


@tex("bark")
def bark():
    w = h = 128
    n = vnoise(w, h, 6, 2, 131, 5)
    img = ramp(n, [(0, "#1e1a16"), (0.5, "#3a342c"), (1, "#5a5246")])
    xx = np.arange(w)
    ridges = (np.sin(xx * 0.45 + 3 * vnoise(w, h, 2, 6, 132, 3)) > 0.3).astype(float)
    img = blend(img, hexc("#141210"), ridges * 0.55)
    img = blend(img, hexc("#4a5a3a"), np.clip((vnoise(w, h, 4, 4, 133, 3) - 0.68) * 4, 0, 1) * 0.6)  # лишайник
    return img


@tex("lamp_pole")
def lamp_pole():
    w, h = 64, 128
    img = ramp(vnoise(w, h, 4, 8, 141, 4), [(0, "#5a5852"), (1, "#7e7a70")])
    xx = np.arange(w)
    img = shade(img, (0.7 + 0.4 * np.sin(xx / w * math.pi))[None, :].repeat(h, 0))
    img = blend(img, hexc("#2e2a26"), drips(w, h, 142, n=8, y0_range=(0, 0.3), length=(0.3, 0.9), width=(1, 3), strength=0.6))
    img = blend(img, hexc("#3a3630"), rect_mask(w, h, [(0, 30, w, 32), (0, 90, w, 92)]))
    img = shade(img, vgrad(w, h, 1.0, 0.7))
    return img


@tex("glass_lit")
def glass_lit():
    w = h = 32
    yy, xx = np.mgrid[0:h, 0:w]
    g = np.clip(1 - np.hypot(xx - 16, yy - 16) / 20, 0, 1)
    return ramp(g, [(0, "#c88a40"), (1, "#fff4d0")])


@tex("puddle")
def puddle():
    w = h = 128
    yy, xx = np.mgrid[0:h, 0:w]
    img = ramp(vnoise(w, h, 3, 3, 151, 3) * 0.5 + yy / h * 0.5, [(0, "#1a2030"), (1, "#0a0c12")])
    rings = np.zeros((h, w))
    r = rng(152)
    for _ in range(9):
        cx, cy, rad = r.random() * w, r.random() * h, 3 + r.random() * 12
        d = np.hypot(xx - cx, yy - cy)
        rings = np.maximum(rings, np.clip(1 - np.abs(d - rad) / 1.0, 0, 1) * 0.5)
    img = blend(img, hexc("#5a6a80"), rings)
    # тёплый отсвет фонаря — вертикальная полоса
    streak = np.exp(-((xx - 80) / 6) ** 2) * (0.6 + 0.4 * vnoise(w, h, 2, 16, 153, 3))
    img = blend(img, hexc("#c8945a"), streak * 0.55)
    edge = np.clip(1 - np.minimum.reduce([xx, yy, w - 1 - xx, h - 1 - yy]) / 10, 0, 1)
    img = blend(img, hexc("#2a2620"), edge * 0.0)
    return img


@tex("trash")
def trash():
    """Мусорный контейнер: зелёный металл, ржавчина, надпись-трафарет (абстрактная)."""
    img = chipped("#2e5a44", 161)
    img = np.concatenate([img, img], 1)  # 128×64
    w, h = 128, 64
    img = blend(img, hexc("#d8d0b0"), text_lines(w, h, 162, (40, 26, 90, 36), gap=5) * 0.6)
    img = blend(img, hexc("#4a2a14"), drips(w, h, 163, n=8, y0_range=(0.4, 0.7), length=(0.3, 0.6), strength=0.7))
    return img


# =========================================================================== кабинет
@tex("office_wall")
def office_wall():
    """Стена: низ — зелёно-голубая масляная краска (1.5 м из 2.8), полоса, верх — побелка; облупилось. 256 = 2 м × 2.8 м."""
    w = h = 256
    split = int(h * (1 - 1.5 / 2.8))
    top = ramp(vnoise(w, h, 6, 6, 201, 5), [(0, "#a8a490"), (0.6, "#bcb8a2"), (1, "#c8c4ae")])
    low = ramp(vnoise(w, h, 6, 6, 202, 4), [(0, "#3e6a62"), (0.6, "#4c7a70"), (1, "#5a8a7e")])
    yy = np.arange(h)[:, None].repeat(w, 1)
    img = np.where((yy >= split)[..., None], low, top)
    # блеск масляной краски — светлые мазки
    img = blend(img, hexc("#7aa89a"), (yy >= split) * np.clip((vnoise(w, h, 3, 10, 203, 3) - 0.7) * 3, 0, 1) * 0.5)
    # полоса-разделитель
    img = blend(img, hexc("#2a3a34"), rect_mask(w, h, [(0, split - 3, w, split)]))
    # облупившаяся краска: пятна штукатурки с тёмным краем
    peel = np.clip((vnoise(w, h, 7, 7, 204, 5) - 0.7) * 6, 0, 1)
    peel_low = peel * (yy >= split)
    edge = np.clip(np.maximum.reduce([np.roll(peel_low, s, a) for s in (-1, 1) for a in (0, 1)]) - peel_low, 0, 1)
    img = blend(img, hexc("#b8b0a0"), peel_low)
    img = blend(img, hexc("#1e2a26"), edge * 0.8)
    peel_top = np.clip((vnoise(w, h, 9, 9, 205, 5) - 0.75) * 6, 0, 1) * (yy < split)
    img = blend(img, hexc("#8a8270"), peel_top * 0.7)
    # потёки и разводы на побелке, трещины
    img = blend(img, hexc("#7a6a4a"), drips(w, h, 206, n=7, y0_range=(0, 0.05), length=(0.15, 0.45), width=(3, 9), strength=0.35) * (yy < split))
    img = blend(img, hexc("#4a463c"), cracks(w, h, 207, n=3, length=40) * (yy < split) * 0.7)
    # грязь у пола и плинтус
    img = shade(img, 1 - 0.35 * np.clip((yy - (h - 40)) / 40, 0, 1))
    img = blend(img, hexc("#3a2a1e"), rect_mask(w, h, [(0, h - 10, w, h)]))
    img = blend(img, hexc("#1a120c"), rect_mask(w, h, [(0, h - 11, w, h - 10)]))
    # потолочный угол темнее
    img = shade(img, 1 - 0.3 * np.clip(1 - yy / 30, 0, 1))
    return img


@tex("lino")
def lino():
    """Линолеум «под паркет» (ёлочка), потёртая дорожка, швы; 256 = 2 × 2 м."""
    w = h = 256
    yy, xx = np.mgrid[0:h, 0:w]
    # ёлочка: плашки 32×8 под 45°
    u = (xx + yy) // 16
    v = (xx - yy) // 16
    chk = ((u + v) % 2).astype(float)
    tone = vnoise(w, h, 16, 16, 211, 2)
    img = ramp(0.35 * chk + 0.65 * tone, [(0, "#5a3a24"), (0.5, "#6e4a2e"), (1, "#86603c")])
    lines = (((xx + yy) % 16 == 0) | ((xx - yy) % 16 == 0)).astype(float)
    img = blend(img, hexc("#3a2414"), lines * 0.5)
    wear = np.clip(vnoise(w, h, 3, 3, 212, 3) - 0.35, 0, 1) * 1.2
    img = blend(img, hexc("#a08a6a"), wear * 0.45)  # протёрто до основы
    img = blend(img, hexc("#2a1c12"), speckle(w, h, 213, 0.03) * 0.5)
    img = blend(img, hexc("#1e140c"), rect_mask(w, h, [(0, 127, w, 129)]) * 0.8)  # шов полотна
    img = blend(img, hexc("#1a120a"), cracks(w, h, 214, n=2, length=30) * 0.5)
    return img


@tex("ceiling")
def ceiling():
    w = h = 128
    img = ramp(vnoise(w, h, 6, 6, 221, 4), [(0, "#a8a496"), (1, "#c4c0b0")])
    yy, xx = np.mgrid[0:h, 0:w]
    d = np.hypot(xx - 80, yy - 50)
    ring = np.clip(1 - np.abs(d - 26) / 3, 0, 1) * 0.6 + np.clip(1 - d / 26, 0, 1) * 0.25
    img = blend(img, hexc("#8a7448"), ring)
    img = blend(img, hexc("#5a5448"), cracks(w, h, 222, n=2, length=40) * 0.6)
    return img


@tex("desk_wood")
def desk_wood():
    w = h = 128
    grain = vnoise(w, h, 2, 20, 231, 5)
    img = ramp(grain, [(0, "#3a2214"), (0.5, "#5a361e"), (1, "#74482a")])
    yy, xx = np.mgrid[0:h, 0:w]
    for cx, cy, rr in ((40, 80, 9), (90, 30, 7)):
        d = np.hypot(xx - cx, yy - cy)
        img = blend(img, hexc("#24140a"), np.clip(1 - np.abs(d - rr) / 1.2, 0, 1) * 0.5)  # кольца от стаканов
    img = blend(img, hexc("#9a7a5a"), cracks(w, h, 232, n=6, length=14, wrap=True) * 0.35)  # царапины
    img = shade(img, edge_ao(w, h, 6, 0.3))
    return img


@tex("desk_front")
def desk_front():
    """Тумба стола: два ящика с ручками; 128×128."""
    img = desk_wood()
    w = h = 128
    for y0 in (8, 68):
        m = rect_mask(w, h, [(8, y0, 120, y0 + 52)])
        img = blend(img, img * 1.15, m)
        img = blend(img, hexc("#1a0e06"), rect_mask(w, h, [(8, y0, 120, y0 + 2), (8, y0 + 50, 120, y0 + 52), (8, y0, 10, y0 + 52), (118, y0, 120, y0 + 52)]))
        img = blend(img, hexc("#a89878"), rect_mask(w, h, [(52, y0 + 22, 76, y0 + 27)]))
        img = blend(img, hexc("#2a2018"), rect_mask(w, h, [(56, y0 + 12, 72, y0 + 18)]))  # табличка-скважина
    return img


@tex("paper")
def paper():
    w = h = 64
    img = ramp(vnoise(w, h, 4, 4, 241, 3), [(0, "#c8c2b0"), (1, "#e0dccc")])
    img = blend(img, hexc("#3a3a40"), text_lines(w, h, 242, (6, 8, 58, 56), gap=4) * 0.6)
    yy, xx = np.mgrid[0:h, 0:w]
    img = blend(img, hexc("#6a4aa0"), np.clip(1 - np.abs(np.hypot(xx - 44, yy - 46) - 7) / 1.2, 0, 1) * 0.6)  # печать
    img = shade(img, edge_ao(w, h, 3, 0.2))
    return img


@tex("folder")
def folder():
    """Картонная папка «Дело»: обложка, рамка, крупная надпись, завязки; 64×64."""
    w = h = 64
    img = ramp(vnoise(w, h, 4, 4, 251, 3), [(0, "#a8925e"), (1, "#c4ac74")])
    img = blend(img, hexc("#4a3a20"), rect_mask(w, h, [(6, 6, 58, 8), (6, 56, 58, 58), (6, 6, 8, 58), (56, 6, 58, 58)]) * 0.7)
    img = blend(img, hexc("#2a2010"), text_lines(w, h, 252, (16, 14, 48, 18), gap=5) * 0.9)
    img = blend(img, hexc("#2a2010"), text_lines(w, h, 253, (12, 26, 52, 46), gap=6) * 0.5)
    img = blend(img, hexc("#e8e0c8"), rect_mask(w, h, [(0, 30, 6, 32), (58, 30, 64, 32)]))
    img = shade(img, edge_ao(w, h, 3, 0.25))
    return img


@tex("phone")
def phone():
    """Телефон: верх — диск с отверстиями (центр 32,32), бока — слоновая кость; 64×64."""
    w = h = 64
    img = ramp(vnoise(w, h, 4, 4, 261, 3), [(0, "#b8ac90"), (1, "#d0c4a6")])
    yy, xx = np.mgrid[0:h, 0:w]
    d = np.hypot(xx - 32, yy - 32)
    img = blend(img, hexc("#2a2a2a"), (d < 18).astype(float))
    for k in range(10):
        a = -math.pi * 0.2 + k * math.pi * 1.5 / 9
        hx, hy = 32 + math.cos(a) * 13, 32 + math.sin(a) * 13
        img = blend(img, hexc("#d8d0c0"), (np.hypot(xx - hx, yy - hy) < 2.6).astype(float))
    img = blend(img, hexc("#e0d8c8"), (d < 6).astype(float))
    return img


@tex("cabinet")
def cabinet():
    """Картотечный шкаф: серо-бежевый металл, 4 ящика, рамки для ярлыков, ручки; 128×256 (фронт)."""
    w, h = 128, 256
    img = ramp(vnoise(w, h, 4, 8, 271, 4), [(0, "#6e6a5c"), (1, "#8a8574")])
    for i in range(4):
        y0 = 8 + i * 62
        img = blend(img, img * 1.12, rect_mask(w, h, [(8, y0, 120, y0 + 56)]))
        img = blend(img, hexc("#24221c"), rect_mask(w, h, [(8, y0 + 56, 120, y0 + 59)]))
        img = blend(img, hexc("#c8c0a0"), rect_mask(w, h, [(48, y0 + 10, 80, y0 + 20)]))  # ярлык
        img = blend(img, hexc("#3a3830"), text_lines(w, h, 272 + i, (50, y0 + 13, 78, y0 + 18), gap=3) * 0.7)
        img = blend(img, hexc("#b8b4a8"), rect_mask(w, h, [(50, y0 + 28, 78, y0 + 34)]))  # ручка
        img = blend(img, hexc("#2a2822"), rect_mask(w, h, [(50, y0 + 34, 78, y0 + 36)]))
    img = blend(img, hexc("#d8d4c4"), cracks(w, h, 276, n=6, length=10) * 0.35)
    img = blend(img, hexc("#5a3018"), drips(w, h, 277, n=6, y0_range=(0.85, 0.95), length=(0.05, 0.1), strength=0.6))
    img = shade(img, edge_ao(w, h, 5, 0.35))
    return img


@tex("metal_plain")
def metal_plain():
    w = h = 64
    img = ramp(vnoise(w, h, 4, 4, 281, 4), [(0, "#62604f"), (1, "#7c7966")])
    return shade(img, edge_ao(w, h, 4, 0.3))


@tex("safe")
def safe():
    """Сейф: тёмно-зелёный, круглый лимб, ручка-штурвал, латунная табличка, заклёпки; 128×128 (фронт)."""
    w = h = 128
    img = ramp(vnoise(w, h, 4, 4, 291, 4), [(0, "#26382e"), (1, "#36503e")])
    img = shade(img, edge_ao(w, h, 8, 0.45))
    img = blend(img, hexc("#141e18"), rect_mask(w, h, [(10, 10, 118, 12), (10, 116, 118, 118), (10, 10, 12, 118), (116, 10, 118, 118)]))
    yy, xx = np.mgrid[0:h, 0:w]
    d = np.hypot(xx - 64, yy - 56)
    img = blend(img, hexc("#b0a890"), ((d < 16) & (d > 12)).astype(float))
    img = blend(img, hexc("#1a1a18"), (d < 12).astype(float))
    for k in range(12):
        a = k * math.tau / 12
        img = blend(img, hexc("#d0c8b0"), (np.hypot(xx - 64 - math.cos(a) * 9, yy - 56 - math.sin(a) * 9) < 1.2).astype(float))
    img = blend(img, hexc("#a8a08a"), rect_mask(w, h, [(88, 50, 106, 62)]))  # ручка
    img = blend(img, hexc("#b08a3a"), rect_mask(w, h, [(44, 92, 84, 104)]))  # табличка
    img = blend(img, hexc("#5a4418"), text_lines(w, h, 292, (48, 95, 80, 102), gap=3) * 0.8)
    for x in (16, 112):
        for y in (16, 112):
            img = blend(img, hexc("#6a7a6a"), (np.hypot(xx - x, yy - y) < 2).astype(float))
    return img


@tex("chair_wood")
def chair_wood():
    w = h = 64
    img = ramp(vnoise(w, h, 2, 10, 301, 4), [(0, "#3a2416"), (1, "#5e3c22")])
    img = blend(img, hexc("#8a6a4a"), cracks(w, h, 302, n=3, length=8) * 0.4)
    return shade(img, edge_ao(w, h, 4, 0.35))


@tex("calendar")
def calendar():
    """Настенный календарь: сверху картинка (поле, берёзы — абстрактно), снизу сетка дней; 64×96."""
    w, h = 64, 96
    img = fill(w, h, "#d8d2c2")
    yy, xx = np.mgrid[0:h, 0:w]
    pic = rect_mask(w, h, [(4, 4, 60, 40)])
    sky = ramp(yy / 40, [(0, "#7aa0c8"), (1, "#c8d8e0")])
    field = ramp(vnoise(w, h, 6, 4, 311, 3), [(0, "#6a8a3a"), (1, "#9aaa4a")])
    land = (yy > 26 + 3 * np.sin(xx * 0.15)).astype(float)
    img = blend(img, blend(sky, field, land), pic)
    for bx in (14, 22, 46):
        img = blend(img, hexc("#e8e8e0"), rect_mask(w, h, [(bx, 12, bx + 2, 32)]) * pic)
    img = blend(img, hexc("#a02020"), rect_mask(w, h, [(4, 44, 60, 50)]))
    for i in range(7):
        for j in range(5):
            col = "#b02020" if i >= 5 else "#2a2a2a"
            img = blend(img, hexc(col), rect_mask(w, h, [(6 + i * 8, 54 + j * 8, 10 + i * 8, 58 + j * 8)]) * 0.8)
    img = blend(img, hexc("#8a7a5a"), drips(w, h, 312, n=3, y0_range=(0, 0.1), length=(0.3, 0.6), strength=0.25))
    return shade(img, edge_ao(w, h, 2, 0.2))


@tex("poster")
def poster():
    """Обычный плакат без флагов и портретов: красная шапка, схема-рисунок (дом, дерево, человек-пиктограмма), строки; 96×128."""
    w, h = 96, 128
    img = ramp(vnoise(w, h, 4, 4, 321, 3), [(0, "#c8bea4"), (1, "#ddd4ba")])
    img = blend(img, hexc("#a8281e"), rect_mask(w, h, [(0, 0, w, 22)]))
    img = blend(img, hexc("#e8e0c8"), text_lines(w, h, 322, (10, 7, 86, 16), gap=5))

    def pic(d, s):
        d.rectangle([14, 40, 46, 70], outline=255, width=2)
        d.polygon([(10, 40), (30, 28), (50, 40)], outline=255)
        d.ellipse([60, 34, 80, 54], outline=255, width=2)
        d.line([70, 54, 70, 72], fill=255, width=2)
        d.ellipse([50, 76, 56, 82], fill=255)
        d.line([53, 82, 53, 96], fill=255, width=2)
        d.line([47, 88, 59, 88], fill=255, width=2)
    img = blend(img, hexc("#2a2a2a"), mask_draw(w, h, pic) * 0.85)
    img = blend(img, hexc("#3a3a3a"), text_lines(w, h, 323, (10, 100, 86, 122), gap=4) * 0.6)
    img = blend(img, hexc("#7a6a4a"), drips(w, h, 324, n=4, y0_range=(0, 0.1), length=(0.3, 0.7), strength=0.3))
    img = blend(img, hexc("#8a826e"), rect_mask(w, h, [(80, 110, 96, 128)]) * 0.6)  # оторванный угол
    return shade(img, edge_ao(w, h, 2, 0.25))


@tex("window_wood")
def window_wood():
    w = h = 64
    img = ramp(vnoise(w, h, 4, 8, 331, 4), [(0, "#b8b2a0"), (1, "#d4ceba")])
    img = blend(img, hexc("#5a5040"), cracks(w, h, 332, n=5, length=14) * 0.6)  # трещины краски
    img = blend(img, hexc("#7a6a50"), np.clip((vnoise(w, h, 6, 6, 333, 3) - 0.72) * 4, 0, 1) * 0.6)
    return img


@tex("blinds")
def blinds():
    w = h = 64
    yy = np.arange(h)[:, None].repeat(w, 1)
    slat = (yy % 8) / 8
    img = ramp(slat, [(0, "#d0c4a0"), (0.7, "#b8ac88"), (1, "#5a5240")])
    img = blend(img, hexc("#7a6a4a"), np.clip((vnoise(w, h, 6, 6, 341, 3) - 0.7) * 3, 0, 1) * 0.5)
    return img


@tex("curtain")
def curtain():
    w = h = 128
    xx = np.arange(w)[None, :].repeat(h, 0)
    folds = 0.5 + 0.5 * np.sin(xx / w * math.tau * 6 + 0.6 * np.sin(xx * 0.07))
    img = ramp(vnoise(w, h, 4, 4, 351, 3) * 0.3 + folds * 0.7, [(0, "#2e1a14"), (0.6, "#5a3022"), (1, "#7a4430")])
    pat = ((np.arange(h)[:, None] % 16 < 2) & (xx % 16 < 2)).astype(float)
    img = blend(img, hexc("#8a6a3a"), pat * 0.4)
    img = shade(img, vgrad(w, h, 0.85, 1.0))
    return img


@tex("fluo")
def fluo():
    """Светильник ЛПО: корпус, решётка; трубки светятся (эмиссия — отдельная текстура fluo_e); 64×64."""
    w = h = 64
    img = ramp(vnoise(w, h, 4, 4, 361, 3), [(0, "#8a8676"), (1, "#a8a490")])
    tubes = rect_mask(w, h, [(0, 14, w, 24), (0, 40, w, 50)])
    img = blend(img, hexc("#f0f4ff"), tubes)
    img = blend(img, hexc("#3a3a36"), rect_mask(w, h, [(i * 8, 0, i * 8 + 2, h) for i in range(8)]) * 0.6)
    img = blend(img, hexc("#2a2420"), speckle(w, h, 362, 0.04) * 0.5)  # мухи
    return img


@tex("fluo_e")
def fluo_e():
    w = h = 64
    img = np.zeros((h, w, 3))
    tubes = rect_mask(w, h, [(0, 14, w, 24), (0, 40, w, 50)])
    img = blend(img, hexc("#e8f0ff"), tubes)
    img = blend(img, np.zeros(3), rect_mask(w, h, [(i * 8, 0, i * 8 + 2, h) for i in range(8)]) * 0.7)
    return img


@tex("radiator")
def radiator():
    w = h = 64
    xx = np.arange(w)[None, :].repeat(h, 0)
    rib = 0.5 + 0.5 * np.cos(xx / 8 * math.tau)
    img = shade(ramp(vnoise(w, h, 4, 4, 371, 3), [(0, "#b0a890"), (1, "#c8c0a6")]), 0.6 + 0.5 * rib)
    img = blend(img, hexc("#5a3a1e"), drips(w, h, 372, n=6, y0_range=(0.6, 0.9), length=(0.1, 0.4), strength=0.6))
    return img


@tex("door_padded")
def door_padded():
    """Дверь, обитая дерматином: стёганые ромбы с пуговицами, ручка; 128×256."""
    w, h = 128, 256
    yy, xx = np.mgrid[0:h, 0:w]
    u = ((xx + yy) % 32) / 32
    v = ((xx - yy) % 32) / 32
    quilt = 1 - 0.35 * (np.abs(u - 0.5) * 2) ** 2 - 0.35 * (np.abs(v - 0.5) * 2) ** 2
    img = shade(ramp(vnoise(w, h, 4, 8, 381, 3), [(0, "#3a2014"), (1, "#4e2c1c")]), quilt * 1.2)
    btn = ((u < 0.06) | (u > 0.94)) & ((v < 0.06) | (v > 0.94))
    img = blend(img, hexc("#b0a080"), btn.astype(float))
    img = blend(img, hexc("#a8a090"), rect_mask(w, h, [(104, 124, 110, 150)]))
    img = blend(img, hexc("#6a5a4a"), cracks(w, h, 382, n=3, length=12) * 0.6)  # порезы дерматина
    img = blend(img, hexc("#2a1810"), rect_mask(w, h, [(0, 0, 6, h), (122, 0, w, h), (0, 0, w, 6)]))
    return img


@tex("clock")
def clock():
    w = h = 64
    yy, xx = np.mgrid[0:h, 0:w]
    d = np.hypot(xx - 32, yy - 32)
    img = blend(fill(w, h, "#2a2a2a"), hexc("#e0dccc"), (d < 27).astype(float))
    for k in range(12):
        a = k * math.tau / 12
        img = blend(img, hexc("#1a1a1a"), (np.hypot(xx - 32 - math.cos(a) * 22, yy - 32 - math.sin(a) * 22) < 1.8).astype(float))
    hands = mask_draw(w, h, lambda d_, s: (d_.line([32, 32, 32, 14], fill=255, width=2), d_.line([32, 32, 44, 38], fill=255, width=3)))
    img = blend(img, hexc("#1a1a1a"), hands)
    return img


@tex("tube_metal")
def tube_metal():
    w = h = 32
    img = ramp(vnoise(w, h, 4, 4, 391, 3), [(0, "#4a4a48"), (1, "#7a7a76")])
    return img


@tex("lamp_shade")
def lamp_shade():
    return chipped("#1f5a2e", 395, rust="#2a2a26")


@tex("glass_cup")
def glass_cup():
    w = h = 32
    yy, xx = np.mgrid[0:h, 0:w]
    img = ramp(xx / w, [(0, "#8aa8b8"), (0.3, "#d8eef8"), (0.5, "#9ab8c8"), (1, "#7a98a8")])
    img = blend(img, hexc("#4a7a9a"), (yy > 12).astype(float) * 0.3)  # вода
    return img


@tex("glass_clear")
def glass_clear():
    """Пустой гранёный стакан (v4): холодные блики граней, без воды."""
    w = h = 32
    yy, xx = np.mgrid[0:h, 0:w]
    img = ramp(xx / w, [(0, "#7a909c"), (0.3, "#c8dce6"), (0.5, "#8ca2ae"), (1, "#6a808c")])
    img = blend(img, hexc("#e8f6ff"), ((xx % 8) < 1).astype(float) * 0.35)  # рёбра граней
    return img


@tex("glass_water")
def glass_water():
    """Стакан с водой (v4): ниже уровня воды (нижние 70 % по высоте) — темнее и синее, тонкая светлая линия уровня."""
    w = h = 32
    yy, xx = np.mgrid[0:h, 0:w]
    img = ramp(xx / w, [(0, "#7a909c"), (0.3, "#c8dce6"), (0.5, "#8ca2ae"), (1, "#6a808c")])
    img = blend(img, hexc("#e8f6ff"), ((xx % 8) < 1).astype(float) * 0.35)
    water = (yy < 22).astype(float)  # v у цилиндра — от дна вверх (geom.write переворачивает)
    img = blend(img, hexc("#3e6a88"), water * 0.45)
    img = blend(img, hexc("#e0f2ff"), ((yy >= 21) & (yy <= 22)).astype(float) * 0.6)
    return img


@tex("water_top")
def water_top():
    """Поверхность воды сверху: тёмная синева с бликом лампы."""
    w = h = 32
    yy, xx = np.mgrid[0:h, 0:w]
    img = ramp(vnoise(w, h, 3, 3, 171, 3), [(0, "#2a4a62"), (1, "#3e6a88")])
    d = np.hypot(xx - 20, yy - 11)
    img = blend(img, hexc("#f0f8ff"), np.clip(1 - d / 4, 0, 1) * 0.8)
    return img


@tex("water_spill")
def water_spill():
    """Пролитая вода на столе: мокрое тёмное пятно с бликами, края светлее (плёнка)."""
    w = h = 64
    yy, xx = np.mgrid[0:h, 0:w]
    img = ramp(vnoise(w, h, 4, 4, 181, 3), [(0, "#18242e"), (1, "#2c4456")])
    r = rng(182)
    for _ in range(5):
        cx, cy, rad = r.random() * w, r.random() * h, 2 + r.random() * 5
        d = np.hypot(xx - cx, yy - cy)
        img = blend(img, hexc("#b8d4e8"), np.clip(1 - d / rad, 0, 1) * 0.55)
    edge = np.clip(1 - np.hypot(xx - w / 2, yy - h / 2) / (w / 2), 0, 1)
    img = blend(img, hexc("#6a8aa2"), (1 - edge) * 0.5)
    return img


# =========================================================================== лес и изба
@tex("logs")
def logs():
    """Сруб: 4 бревна на высоту текстуры, скруглённая тень, кора, мох в пазах; 128×128 (≈ 1 м)."""
    w = h = 128
    yy, xx = np.mgrid[0:h, 0:w]
    ph = (yy % 32) / 32
    round_ = np.sin(ph * math.pi)
    grain = vnoise(w, h, 3, 24, 401, 5)
    img = ramp(grain, [(0, "#3a2616"), (0.5, "#5a3c22"), (1, "#7a5432")])
    img = shade(img, 0.35 + 0.75 * round_ ** 0.6)
    gap = (ph < 0.08) | (ph > 0.95)
    moss = ramp(vnoise(w, h, 8, 8, 402, 3), [(0, "#2a3418"), (1, "#4a5a26")])
    img = blend(img, moss, gap.astype(float) * 0.9)
    img = blend(img, hexc("#1a120a"), cracks(w, h, 403, n=6, length=20) * 0.5 * (~gap))
    img = blend(img, hexc("#4a5a2a"), np.clip((vnoise(w, h, 6, 6, 404, 3) - 0.74) * 4, 0, 1) * 0.6)
    return img


@tex("log_end")
def log_end():
    w = h = 64
    yy, xx = np.mgrid[0:h, 0:w]
    d = np.hypot(xx - 32, yy - 32)
    rings = 0.5 + 0.5 * np.sin(d * 1.3 + 2 * vnoise(w, h, 4, 4, 411, 3))
    img = ramp(rings * 0.6 + 0.4 * (d / 32), [(0, "#8a6a42"), (1, "#5a3e22")])
    img = blend(img, hexc("#2a1a0e"), (d > 28).astype(float))
    img = blend(img, hexc("#1e140a"), cracks(w, h, 412, n=2, length=12, wrap=False) * 0.7)
    return img


@tex("roof")
def roof():
    """Крыша: старые доски внахлёст, мох и лишайник; 128 (≈ 1.5 м)."""
    w = h = 128
    yy, xx = np.mgrid[0:h, 0:w]
    plank = ((xx // 16) % 2).astype(float)
    off = (xx // 16) * 7 % 32
    row = ((yy + off) % 32) / 32
    img = ramp(vnoise(w, h, 4, 16, 421, 4) * 0.6 + plank * 0.2, [(0, "#2a221a"), (1, "#4a3e30")])
    img = shade(img, 0.6 + 0.5 * row)
    img = blend(img, hexc("#0e0a08"), (xx % 16 < 1).astype(float))
    moss = np.clip((vnoise(w, h, 5, 5, 422, 4) - 0.5) * 3, 0, 1)
    img = blend(img, ramp(vnoise(w, h, 10, 10, 423, 3), [(0, "#2e3a1a"), (1, "#56662c")]), moss * 0.85)
    return img


@tex("hut_window")
def hut_window():
    w = h = 64
    yy, xx = np.mgrid[0:h, 0:w]
    g = np.clip(1 - np.hypot(xx - 32, yy - 36) / 40, 0, 1)
    img = ramp(g, [(0, "#a04a14"), (1, "#ffc86a")])
    # занавеска-«кружево» сверху
    lace = ((yy < 16) & ((xx + yy) % 6 < 2)).astype(float)
    img = blend(img, hexc("#d89a5a"), lace * 0.6)
    fr = rect_mask(w, h, [(0, 0, w, 4), (0, 60, w, h), (0, 0, 4, h), (60, 0, w, h), (30, 0, 34, h), (0, 30, w, 34)])
    img = blend(img, hexc("#2a1a0e"), fr)
    return img


@tex("planks_v")
def planks_v():
    """Дверь/крыльцо: вертикальные доски, кованые петли; 64×128."""
    w, h = 64, 128
    img = ramp(vnoise(w, h, 16, 3, 431, 4), [(0, "#3a2818"), (1, "#5a4028")])
    img = blend(img, hexc("#100a06"), rect_mask(w, h, [(i * 16, 0, i * 16 + 1, h) for i in range(4)]))
    img = blend(img, hexc("#1a1a1a"), rect_mask(w, h, [(4, 20, 40, 26), (4, 100, 40, 106)]))
    img = blend(img, hexc("#2a3a1a"), drips(w, h, 432, n=6, y0_range=(0.7, 0.9), length=(0.1, 0.3), strength=0.6))
    return img


@tex("stone")
def stone():
    w = h = 64
    r = rng(441)
    img = fill(w, h, "#1a1814")

    def fn(d, s):
        y = 0
        row = 0
        while y < h:
            x = -int(r.integers(0, 10)) if row % 2 else 0
            hh = int(r.integers(10, 16))
            while x < w:
                ww = int(r.integers(12, 22))
                d.rectangle([x + 1, y + 1, x + ww - 1, y + hh - 1], fill=int(120 + r.integers(0, 135)))
                x += ww
            y += hh
            row += 1
    m = mask_draw(w, h, fn)
    img = blend(img, ramp(vnoise(w, h, 8, 8, 442, 3) * 0.5 + m * 0.5, [(0, "#3a3630"), (1, "#7a746a")]), (m > 0).astype(float))
    img = blend(img, hexc("#121010"), drips(w, h, 443, n=8, y0_range=(0, 0.1), length=(0.3, 0.8), strength=0.5))
    return img


@tex("pine_needles")
def pine_needles():
    """Хвоя: тёмные гроздья с более светлыми кончиками (низ текстуры = край яруса); 128."""
    w = h = 128
    r = rng(451)
    yy, xx = np.mgrid[0:h, 0:w]
    img = ramp(vnoise(w, h, 6, 6, 452, 4), [(0, "#0e1c12"), (1, "#1e3222")])

    def fn(d, s):
        for _ in range(700):
            x, y = r.random() * w, r.random() * h
            a = math.pi / 2 + r.normal(0, 0.6)
            ln = 3 + r.random() * 6
            d.line([x, y, x + math.cos(a) * ln, y + math.sin(a) * ln], fill=int(100 + r.random() * 155))
    nd = mask_draw(w, h, fn)
    img = blend(img, ramp(yy / h, [(0, "#24442c"), (1, "#4e7a44")]), nd * 0.85)
    img = shade(img, 0.55 + 0.6 * (yy / h))  # к краю яруса светлее, у ствола темно
    return img


@tex("pine_bark")
def pine_bark():
    w, h = 64, 128
    img = ramp(vnoise(w, h, 6, 3, 461, 5), [(0, "#2a160c"), (0.5, "#4a2a16"), (1, "#6a3e22")])
    plates = cracks(w, h, 462, n=8, length=20)
    img = blend(img, hexc("#140a04"), plates * 0.8)
    img = shade(img, vgrad(w, h, 1.0, 0.75))
    return img


@tex("forest_floor")
def forest_floor():
    w = h = 256
    r = rng(471)
    img = ramp(vnoise(w, h, 6, 6, 472, 5), [(0, "#30261a"), (0.5, "#4a3a28"), (1, "#625036")])

    def fn(d, s):
        for _ in range(2200):
            x, y = r.random() * w, r.random() * h
            a = r.random() * math.pi
            ln = 2 + r.random() * 4
            d.line([x, y, x + math.cos(a) * ln, y + math.sin(a) * ln], fill=int(100 + r.random() * 155))
    nd = mask_draw(w, h, fn)
    img = blend(img, hexc("#8e6a3c"), nd * 0.6)  # опавшая хвоя
    moss = np.clip((vnoise(w, h, 5, 5, 473, 4) - 0.55) * 3, 0, 1)
    img = blend(img, ramp(vnoise(w, h, 12, 12, 474, 3), [(0, "#1e2a12"), (1, "#3a4a1e")]), moss * 0.8)

    def twigs(d, s):
        for _ in range(40):
            x, y = r.random() * w, r.random() * h
            a = r.random() * math.pi
            ln = 8 + r.random() * 16
            d.line([x, y, x + math.cos(a) * ln, y + math.sin(a) * ln], fill=255, width=1)
    img = blend(img, hexc("#14100a"), mask_draw(w, h, twigs) * 0.7)
    return img


@tex("rope")
def rope():
    w, h = 16, 64
    yy, xx = np.mgrid[0:h, 0:w]
    tw = 0.5 + 0.5 * np.sin((xx + yy) * 0.9)
    return ramp(tw * 0.7 + 0.3 * vnoise(w, h, 4, 8, 481, 2), [(0, "#3a2e1e"), (1, "#8a7650")])


@tex("candy")
def candy():
    """Атлас фантиков 64×64: 4×4 клетки разных цветов с полосками и бликом."""
    w = h = 64
    img = np.zeros((h, w, 3))
    cols = ["#c8202a", "#e8c030", "#3a9a50", "#e07a20", "#d04a90", "#4a70d0", "#e8e8e0", "#7a3a1a"]
    r = rng(491)
    for i in range(4):
        for j in range(4):
            c = cols[(i * 4 + j) % len(cols)]
            cell = fill(16, 16, c)
            st = ((np.arange(16)[None, :] + np.arange(16)[:, None]) % 6 < 2).astype(float)
            cell = blend(cell, hexc(cols[(i * 4 + j + 3) % len(cols)]), st * (0.5 if r.random() > 0.4 else 0))
            cell = blend(cell, hexc("#ffffff"), rect_mask(16, 16, [(3, 3, 6, 6)]) * 0.7)
            img[j * 16:(j + 1) * 16, i * 16:(i + 1) * 16] = cell
    return img


@tex("wax")
def wax():
    w = h = 32
    yy, xx = np.mgrid[0:h, 0:w]
    img = ramp(vnoise(w, h, 4, 4, 501, 2), [(0, "#d8c8a0"), (1, "#f0e4c4")])
    img = blend(img, hexc("#c8b080"), drips(w, h, 502, n=4, y0_range=(0, 0.1), length=(0.3, 0.7), strength=0.6))
    return img


@tex("flame")
def flame():
    w = h = 32
    yy, xx = np.mgrid[0:h, 0:w]
    g = np.clip(1 - np.hypot((xx - 16) * 1.6, yy - 18) / 16, 0, 1)
    return ramp(g, [(0, "#ff7a1a"), (1, "#fff0b0")])


@tex("dust")
def dust():
    w = h = 32
    return ramp(vnoise(w, h, 4, 4, 511, 3), [(0, "#4a4236"), (1, "#7a6e5a")])


def render_all(out: Path):
    out.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, fn in T.items():
        img = fn()
        p = out / f"{name}.png"
        to_png(img, p)
        paths[name] = p
    # лист для просмотра
    ims = [Image.open(paths[n]).convert("RGB") for n in T]
    cell = 128
    cols = 10
    rows = (len(ims) + cols - 1) // cols
    S = Image.new("RGB", (cols * cell, rows * (cell + 12)), (20, 20, 20))
    d = ImageDraw.Draw(S)
    for i, (n, im) in enumerate(zip(T, ims)):
        k = cell / max(im.size)
        im2 = im.resize((max(1, int(im.size[0] * k)), max(1, int(im.size[1] * k))), Image.NEAREST)
        x, y = (i % cols) * cell, (i // cols) * (cell + 12)
        S.paste(im2, (x, y + 12))
        d.text((x + 2, y), n, fill=(255, 255, 0))
    S.save(out / "tex_sheet.png")
    return paths


if __name__ == "__main__":
    render_all(Path(sys.argv[1] if len(sys.argv) > 1 else r"D:\vvf-offload\abaddon\env\tex"))
