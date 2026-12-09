"""Riso-печать и «кипящая» ручная линия — общий движок набора «котёнок».

Модель: лист бумаги (кремовый, с волокном) + плашки красок, которые ложатся умножением
(как на ризографе): пыльная роза, тёплый коричневый (линия), один акцент. Каждая плашка
чуть сдвинута от линии (misregistration), у краски своё зерно, светлые тона — не прозрачность,
а растр той же краски (стохастическое зерно), как печатают тинты на ризо.

Линия — сплайн через вручную расставленные точки; каждый рисунок (12 в секунду, «на двойках»)
контур перерисовывается с новым сидом шума — boiling line. Толщина одна на весь набор
и задаётся в пикселях выхода, а не масштабом персонажа.

Никаких сторонних картинок: всё — точки, сплайны, шум.
"""
from __future__ import annotations

import math
import zlib
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------- палитра (sRGB 0..1)


def hexc(h: str) -> np.ndarray:
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)], np.float32)


@dataclass
class Palette:
    name: str
    paper: str = "#f3e7d3"   # крем — бумага, «белый» набора
    rose: str = "#d88e93"    # пыльная роза — основная плашка
    line: str = "#5b3a2c"    # тёплый коричневый — линия
    accent: str = "#3f8781"  # единственный акцент (пряжа, шарф, точка «live»)

    def inks(self) -> dict[str, np.ndarray]:
        return {"rose": hexc(self.rose), "line": hexc(self.line), "accent": hexc(self.accent)}


# Перекраска = другой объект Palette; геометрия, анимация и текст не меняются.
PALETTES = {
    "cream_rose": Palette("cream_rose"),
    "oat_lilac": Palette("oat_lilac", paper="#efe8da", rose="#a998c4", line="#3f3350", accent="#d9774a"),
    "milk_sage": Palette("milk_sage", paper="#f1ecdf", rose="#9fb68f", line="#3d4532", accent="#d0605e"),
    "night_peach": Palette("night_peach", paper="#f6e3cf", rose="#ee9f7c", line="#2f3550", accent="#4f7fbf"),
    "mono_cocoa": Palette("mono_cocoa", paper="#f2e9dc", rose="#c9a487", line="#4a3328", accent="#4a3328"),
}

SS = 2  # суперсэмплинг растеризации


def key_seed(*parts) -> int:
    return zlib.crc32("|".join(str(p) for p in parts).encode()) & 0x7FFFFFFF


# ---------------------------------------------------------------- геометрия


def xf_points(pts: np.ndarray, m: np.ndarray) -> np.ndarray:
    """Аффинное 2x3 преобразование массива точек (N,2)."""
    return pts @ m[:, :2].T + m[:, 2]


def affine(tx=0.0, ty=0.0, rot=0.0, sx=1.0, sy=None, pivot=(0.0, 0.0)) -> np.ndarray:
    """Матрица: поворот (град) и масштаб вокруг pivot, затем сдвиг."""
    sy = sx if sy is None else sy
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    px, py = pivot
    a = np.array([[c * sx, -s * sy], [s * sx, c * sy]], np.float32)
    t = np.array([px, py], np.float32) - a @ np.array([px, py], np.float32) + np.array([tx, ty], np.float32)
    return np.concatenate([a, t[:, None]], 1)


def compose(*ms: np.ndarray) -> np.ndarray:
    """compose(A, B) = сначала B, потом A."""
    out = np.eye(3, dtype=np.float32)
    for m in ms:
        out = out @ np.vstack([m, [0, 0, 1]]).astype(np.float32)
    return out[:2]


def spline(points, closed: bool, step: float = 2.0) -> np.ndarray:
    """Центростремительный Catmull-Rom через точки. Точка (x, y, 'c') — угол (излом)."""
    P, corner = [], []
    for p in points:
        P.append((float(p[0]), float(p[1])))
        corner.append(len(p) > 2)
    P = np.array(P, np.float32)
    n = len(P)
    if n < 2:
        return P
    out = []
    segs = n if closed else n - 1
    for i in range(segs):
        p1, p2 = P[i], P[(i + 1) % n]
        if closed:
            p0, p3 = P[(i - 1) % n], P[(i + 2) % n]
        else:
            p0 = P[i - 1] if i > 0 else p1 * 2 - p2
            p3 = P[i + 2] if i + 2 < n else p2 * 2 - p1
        if corner[i]:
            p0 = p1 * 2 - p2
        if corner[(i + 1) % n]:
            p3 = p2 * 2 - p1
        seg_len = float(np.linalg.norm(p2 - p1))
        k = max(2, int(seg_len / step))
        out.append(_cr_seg(p0, p1, p2, p3, k))
    pts = np.concatenate(out, 0)
    if not closed:
        pts = np.vstack([pts, P[-1:]])
    return pts


def _cr_seg(p0, p1, p2, p3, k):
    def tj(ti, a, b):
        return ti + max(1e-3, float(np.linalg.norm(b - a))) ** 0.5
    t0 = 0.0
    t1 = tj(t0, p0, p1)
    t2 = tj(t1, p1, p2)
    t3 = tj(t2, p2, p3)
    t = np.linspace(t1, t2, k, endpoint=False)[:, None]
    a1 = (t1 - t) / (t1 - t0) * p0 + (t - t0) / (t1 - t0) * p1
    a2 = (t2 - t) / (t2 - t1) * p1 + (t - t1) / (t2 - t1) * p2
    a3 = (t3 - t) / (t3 - t2) * p2 + (t - t2) / (t3 - t2) * p3
    b1 = (t2 - t) / (t2 - t0) * a1 + (t - t0) / (t2 - t0) * a2
    b2 = (t3 - t) / (t3 - t1) * a2 + (t - t1) / (t3 - t1) * a3
    return (t2 - t) / (t2 - t1) * b1 + (t - t1) / (t2 - t1) * b2


def ellipse_pts(cx, cy, rx, ry, rot=0.0, n=10):
    out = []
    for i in range(n):
        a = 2 * math.pi * i / n
        x, y = rx * math.cos(a), ry * math.sin(a)
        c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        out.append((cx + x * c - y * s, cy + x * s + y * c))
    return out


def boil(pts: np.ndarray, closed: bool, key: str, drawing: int, amp: float) -> np.ndarray:
    """Перерисовка контура: смещение по нормали двумя октавами шума вдоль длины + общий дрожок."""
    if amp <= 0 or len(pts) < 3:
        return pts
    rng = np.random.default_rng(key_seed(key, drawing))
    d = np.diff(pts, axis=0, append=pts[:1] if closed else pts[-1:] * 2 - pts[-2:-1])
    seg = np.linalg.norm(d, axis=1)
    s = np.concatenate([[0.0], np.cumsum(seg[:-1])])
    L = float(s[-1] + seg[-1]) if closed else float(max(s[-1], 1e-3))
    tang = d / np.maximum(seg[:, None], 1e-6)
    nrm = np.stack([-tang[:, 1], tang[:, 0]], 1)
    disp = np.zeros(len(pts), np.float32)
    for lam, a in ((150.0, 0.65), (52.0, 0.35)):
        ph = rng.uniform(0, 2 * math.pi)
        if closed:
            cyc = max(1, round(L / lam))
            disp += a * np.sin(2 * math.pi * cyc * s / L + ph)
        else:
            disp += a * np.sin(2 * math.pi * s / lam + ph)
    out = pts + nrm * (disp[:, None] * amp)
    out += rng.uniform(-0.45, 0.45, 2).astype(np.float32) * amp
    if not closed and len(out) > 4:
        # перо садится/отрывается чуть по-разному: подрезаем или продлеваем кончики
        for end in (0, -1):
            ext = rng.uniform(-1.2, 1.6) * amp
            i2 = 3 if end == 0 else -4
            v = out[end] - out[i2]
            v /= max(1e-6, float(np.linalg.norm(v)))
            out[end] = out[end] + v * ext
    return out


# ---------------------------------------------------------------- растеризация в кроп


def _bbox(polys, pad, W, H):
    allp = np.concatenate([p for p in polys if len(p)], 0)
    x0 = max(0, int(math.floor(allp[:, 0].min() - pad)))
    y0 = max(0, int(math.floor(allp[:, 1].min() - pad)))
    x1 = min(W, int(math.ceil(allp[:, 0].max() + pad)))
    y1 = min(H, int(math.ceil(allp[:, 1].max() + pad)))
    return x0, y0, x1, y1


def _to_cv(p, x0, y0):
    return np.round((p - [x0, y0]) * SS * 16).astype(np.int32).reshape(-1, 1, 2)


class Mask:
    """Маска в кропе холста: arr (h,w) float32 0..1, левый верх (x0,y0)."""
    __slots__ = ("arr", "x0", "y0")

    def __init__(self, arr, x0, y0):
        self.arr, self.x0, self.y0 = arr, x0, y0


def raster(W, H, fills=(), strokes=(), lw=4.0, value=1.0) -> Mask | None:
    """fills — замкнутые полигоны (even-odd нет: каждый заливается целиком), strokes — открытые/замкнутые линии.
    strokes: список (pts, closed)."""
    polys = [f for f in fills] + [s[0] for s in strokes]
    polys = [p for p in polys if p is not None and len(p) >= 2]
    if not polys:
        return None
    x0, y0, x1, y1 = _bbox(polys, lw + 3, W, H)
    if x1 <= x0 or y1 <= y0:
        return None
    big = np.zeros(((y1 - y0) * SS, (x1 - x0) * SS), np.uint8)
    if fills:
        cv2.fillPoly(big, [_to_cv(f, x0, y0) for f in fills if len(f) >= 3], 255, cv2.LINE_AA, shift=4)
    t = max(1, int(round(lw * SS)))
    for pts, closed in strokes:
        if len(pts) < 2:
            continue
        cv2.polylines(big, [_to_cv(pts, x0, y0)], closed, 255, t, cv2.LINE_AA, shift=4)
    small = cv2.resize(big, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    return Mask(small * value, x0, y0)


def dots(W, H, centers, r, value=1.0) -> Mask | None:
    if not centers:
        return None
    polys = [spline(ellipse_pts(x, y, r * (0.9 + 0.2 * ((i * 7) % 3) / 2), r, i * 37, 7), True, 1.0)
             for i, (x, y) in enumerate(centers)]
    return raster(W, H, fills=polys, value=value)


# ---------------------------------------------------------------- текстуры бумаги и краски


def _smooth(shape, cell, rng):
    h, w = shape
    gh, gw = max(2, int(h / cell) + 3), max(2, int(w / cell) + 3)
    g = rng.standard_normal((gh, gw)).astype(np.float32)
    big = cv2.resize(g, (int(gw * cell), int(gh * cell)), interpolation=cv2.INTER_CUBIC)
    return big[:h, :w]


def _rank_uniform(a):
    flat = a.ravel()
    order = np.argsort(flat, kind="stable")
    r = np.empty_like(order)
    r[order] = np.arange(len(flat))
    return (r.astype(np.float32) / len(flat)).reshape(a.shape)


def halftone(H, W, cell, angle):
    """Порог растра: классические точки под углом (у каждой краски свой угол, как на ризо)."""
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
    a = math.radians(angle)
    u = xs * math.cos(a) + ys * math.sin(a)
    v = -xs * math.sin(a) + ys * math.cos(a)
    s = 0.5 + 0.25 * (np.cos(2 * math.pi * u / cell) + np.cos(2 * math.pi * v / cell))
    return _rank_uniform(1.0 - s)


class Textures:
    """Статичные текстуры размера холста: бумага, зерно каждой краски, порог растра тинтов."""

    def __init__(self, W, H, pal: Palette, seed=7, grain=1.0, variants=1, cell=6.0):
        rng = np.random.default_rng(seed)
        self.cell = cell
        self._screens = {}
        self.W, self.H, self.pal = W, H, pal
        paper = hexc(pal.paper)
        fib = (_smooth((H, W), 90, rng) * 0.012 + _smooth((H, W), 7, rng) * 0.010
               + rng.standard_normal((H, W)).astype(np.float32) * 0.010)
        # редкие волокна
        fibers = np.zeros((H, W), np.float32)
        for _ in range(int(W * H / 9000)):
            x, y = rng.uniform(0, W), rng.uniform(0, H)
            a = rng.uniform(0, math.pi)
            l = rng.uniform(4, 16)
            cv2.line(fibers, (int(x), int(y)), (int(x + math.cos(a) * l), int(y + math.sin(a) * l)),
                     float(rng.uniform(0.3, 1.0)), 1, cv2.LINE_AA)
        fib -= fibers * 0.025
        self.paper = np.clip(paper[None, None, :] * (1.0 + fib[..., None]), 0, 1).astype(np.float32)
        self.grain = {}
        self.thr = {}
        self.variants = []
        for v in range(variants):
            self.grain, self.thr = {}, {}
            self._inks(seed + v * 1000, H, W, grain)
            self.variants.append((self.grain, self.thr))
        self.use(0)

    def use(self, v: int):
        """Каждый рисунок «перепечатан»: зерно краски меняется между вариантами."""
        self.grain, self.thr = self.variants[v % len(self.variants)]

    def _inks(self, seed, H, W, grain):
        for i, ink in enumerate(("rose", "line", "accent")):
            r2 = np.random.default_rng(seed * 31 + i)
            g = r2.standard_normal((H, W)).astype(np.float32)
            g = cv2.GaussianBlur(g, (0, 0), 0.8)
            g /= g.std() + 1e-6
            blot = _smooth((H, W), 26, r2)
            k = (0.07 if ink == "line" else 0.16) * grain
            gr = 1.0 - k * np.clip(g * 0.6 + 0.6, 0, 2) - 0.05 * grain * np.clip(blot, 0, 2)
            # выпавшие точки краски
            holes = (r2.random((H, W)) < (0.0008 if ink == "line" else 0.010) * grain).astype(np.float32)
            holes = cv2.GaussianBlur(holes, (0, 0), 0.7) * 3.0
            self.grain[ink] = np.clip(gr - holes, 0, 1).astype(np.float32)
            if ink not in self._screens:
                self._screens[ink] = halftone(H, W, self.cell, {"rose": 15, "line": 45, "accent": 75}[ink])
            self.thr[ink] = self._screens[ink]


# ---------------------------------------------------------------- холст-компоновщик


class Canvas:
    """Непредумноженный цвет U (H,W,3) + альфа A. Бумага — «нокаут» (вскрывает лист),
    краска — умножение с покрытием c."""

    def __init__(self, tex: Textures, opaque=True):
        self.tex = tex
        H, W = tex.H, tex.W
        self.W, self.H = W, H
        self.inks = tex.pal.inks()
        self.opaque = opaque
        if opaque:
            self.U = tex.paper.copy()
            self.A = np.ones((H, W), np.float32)
        else:
            self.U = np.ones((H, W, 3), np.float32)
            self.A = np.zeros((H, W), np.float32)
        self.clip = None  # (H,W) 0..1 — ограничивает все операции (окно, стекло)

    def _sl(self, m: Mask):
        h, w = m.arr.shape
        return slice(m.y0, m.y0 + h), slice(m.x0, m.x0 + w)

    def paper(self, m: Mask | None):
        if m is None:
            return
        ys, xs = self._sl(m)
        k = m.arr if self.clip is None else m.arr * self.clip[ys, xs]
        m = Mask(k, m.x0, m.y0)
        k = k[..., None]
        self.U[ys, xs] = self.U[ys, xs] * (1 - k) + self.tex.paper[ys, xs] * k
        self.A[ys, xs] = self.A[ys, xs] * (1 - m.arr) + m.arr

    def erase(self, m: Mask | None):
        """Вырезает дырку (альфа → 0): проём рамки под вебку/игру. На непрозрачном холсте вскрывает бумагу."""
        if m is None:
            return
        ys, xs = self._sl(m)
        k = m.arr if self.clip is None else m.arr * self.clip[ys, xs]
        if self.opaque:
            self.U[ys, xs] = self.U[ys, xs] * (1 - k[..., None]) + self.tex.paper[ys, xs] * k[..., None]
        else:
            self.A[ys, xs] = self.A[ys, xs] * (1 - k)

    def ink(self, m: Mask | None, ink: str, tint: float | None = None, grain=True, shift=(0.0, 0.0)):
        """tint=None — сплошная краска; 0..1 — растровый тинт той же краски."""
        if m is None:
            return
        if shift != (0.0, 0.0):
            m = Mask(m.arr, int(round(m.x0 + shift[0])), int(round(m.y0 + shift[1])))
            m = self._clip(m)
            if m is None:
                return
        ys, xs = self._sl(m)
        c = m.arr if self.clip is None else m.arr * self.clip[ys, xs]
        if tint is not None:
            thr = self.tex.thr[ink][ys, xs]
            c = c * np.clip((tint - thr) * 9.0 + 0.5, 0, 1)
        if grain:
            c = c * self.tex.grain[ink][ys, xs]
        col = self.inks[ink]
        a = self.A[ys, xs]
        a2 = a + c * (1 - a)
        U = self.U[ys, xs]
        mult = U * (1 - c[..., None] + c[..., None] * col)
        num = mult * a[..., None] + col * (c * (1 - a))[..., None]
        self.U[ys, xs] = np.where(a2[..., None] > 1e-5, num / np.maximum(a2[..., None], 1e-5), U)
        self.A[ys, xs] = a2

    def _clip(self, m: Mask):
        h, w = m.arr.shape
        x0, y0 = m.x0, m.y0
        cx0, cy0 = max(0, -x0), max(0, -y0)
        cx1, cy1 = min(w, self.W - x0), min(h, self.H - y0)
        if cx1 <= cx0 or cy1 <= cy0:
            return None
        return Mask(m.arr[cy0:cy1, cx0:cx1], x0 + cx0, y0 + cy0)

    def rgba8(self) -> np.ndarray:
        rgb = np.clip(self.U * 255 + 0.5, 0, 255).astype(np.uint8)
        a = np.clip(self.A * 255 + 0.5, 0, 255).astype(np.uint8)
        return np.dstack([rgb, a])

    def rgb8(self) -> np.ndarray:
        return np.clip(self.U * 255 + 0.5, 0, 255).astype(np.uint8)


# ---------------------------------------------------------------- рисовальщик «детали»


class Pen:
    """Рисует детали персонажа/сцены на холст: каждая деталь = нокаут бумаги + сдвинутые плашки + линия.
    drawing — номер рисунка (сид кипения), lw — единая толщина линии в px выхода."""

    def __init__(self, cv: Canvas, drawing: int, lw: float, amp: float = 1.1, misreg=None):
        self.cv, self.drawing, self.lw, self.amp = cv, drawing, lw, amp
        # сдвиг плашек относительно линии — фиксирован для тиража (как на ризо: барабан чуть уехал)
        self.misreg = misreg or {"rose": (lw * 1.15, -lw * 0.55), "accent": (-lw * 0.9, lw * 0.8),
                                 "line": (0.0, 0.0)}

    def part(self, key, outline=None, m=None, fill_ink=None, fill_tint=None, knock=True, lines=(),
             line_closed=True, extra_fills=(), draw_outline=True):
        """outline — точки замкнутого силуэта (в координатах автора), m — матрица в холст.
        fill_ink — плашка заливки силуэта (сдвинута misreg). lines — открытые штрихи внутри детали:
        список (точки, closed) или dict с ключами pts/closed/ink.
        extra_fills — список (точки, ink, tint) — пятна без контура (тоже сдвинуты)."""
        W, H = self.cv.W, self.cv.H
        if outline is not None:
            sil = xf_points(spline(outline, True), m) if m is not None else spline(outline, True)
            if knock:
                self.cv.paper(raster(W, H, fills=[sil]))
            if fill_ink:
                fb = boil(sil, True, key + "/fill", self.drawing, self.amp * 0.6)
                self.cv.ink(raster(W, H, fills=[fb]), fill_ink, fill_tint, shift=self.misreg.get(fill_ink, (0, 0)))
        for j, ef in enumerate(extra_fills):
            pts, ink, tint = ef[0], ef[1], ef[2] if len(ef) > 2 else None
            p = xf_points(spline(pts, True), m) if m is not None else spline(pts, True)
            p = boil(p, True, "%s/ef%d" % (key, j), self.drawing, self.amp * 0.6)
            self.cv.ink(raster(W, H, fills=[p]), ink, tint, shift=self.misreg.get(ink, (0, 0)))
        strokes = []
        if outline is not None and draw_outline:
            strokes.append((boil(sil, True, key, self.drawing, self.amp), True))
        for i, ln in enumerate(lines):
            pts, closed = ln[0], ln[1]
            p = xf_points(spline(pts, closed), m) if m is not None else spline(pts, closed)
            strokes.append((boil(p, closed, "%s/l%d" % (key, i), self.drawing, self.amp), closed))
        if strokes:
            self.cv.ink(raster(W, H, strokes=strokes, lw=self.lw), "line")

    def blot(self, key, pts, ink, m=None, tint=None, closed=True, solid_line=False):
        """Заливка без контура (пятно краски)."""
        W, H = self.cv.W, self.cv.H
        p = xf_points(spline(pts, True), m) if m is not None else spline(pts, True)
        p = boil(p, True, key, self.drawing, self.amp * 0.7)
        self.cv.ink(raster(W, H, fills=[p]), ink, tint, shift=self.misreg.get(ink, (0, 0)) if not solid_line else (0, 0))

    def stroke(self, key, pts, closed=False, m=None, ink="line", lw=None):
        W, H = self.cv.W, self.cv.H
        p = xf_points(spline(pts, closed), m) if m is not None else spline(pts, closed)
        p = boil(p, closed, key, self.drawing, self.amp)
        self.cv.ink(raster(W, H, strokes=[(p, closed)], lw=lw or self.lw), ink,
                    shift=(0, 0) if ink == "line" else self.misreg.get(ink, (0, 0)))


# ---------------------------------------------------------------- текст: маска → кипение → контур + плашка


def _noise_field(h, w, cell, seed, amp):
    rng = np.random.default_rng(seed)
    return _smooth((h, w), cell, rng) * amp


def text_mask(text, font_path, size, tracking=0.0):
    """Маска текста (SS-масштаб) и её размер в px выхода."""
    font = ImageFont.truetype(font_path, int(size * SS))
    pad = int(size * SS * 0.25)
    widths = [font.getlength(ch) for ch in text]
    total = sum(widths) + tracking * SS * max(0, len(text) - 1)
    asc, desc = font.getmetrics()
    w = int(total + pad * 2)
    h = int(asc + desc + pad * 2)
    img = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(img)
    x = pad
    for ch, cw in zip(text, widths):
        d.text((x, pad), ch, font=font, fill=255)
        x += cw + tracking * SS
    return np.asarray(img, np.float32) / 255.0, pad


def draw_text(cv: Canvas, text, font_path, size, x, y, drawing, lw, key, mode="outline", fill_ink="rose",
              fill_tint=None, line_ink="line", amp=1.2, anchor="lt", tracking=0.0, misreg=None, rot=0.0):
    """mode='outline': коричневый контур единой толщины + сдвинутая плашка; 'solid': текст сплошной краской."""
    m, pad = text_mask(text, font_path, size, tracking)
    h, w = m.shape
    if rot:
        M = cv2.getRotationMatrix2D((w / 2, h / 2), rot, 1.0)
        m = cv2.warpAffine(m, M, (w, h), flags=cv2.INTER_LINEAR)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)

    def boiled(seed, a):
        dx = _noise_field(h, w, 46 * SS, seed, a * SS)
        dy = _noise_field(h, w, 46 * SS, seed + 1, a * SS)
        return cv2.remap(m, xs + dx, ys + dy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)

    ox = x - (w / SS) / 2 if "c" in anchor[:1] else x - pad / SS
    oy = y - pad / SS
    mr = misreg or (lw * 1.15, -lw * 0.55)

    def put(arr, ink, tint=None, shift=(0, 0), paper=False):
        small = cv2.resize(arr, (int(w / SS), int(h / SS)), interpolation=cv2.INTER_AREA)
        mk = cv._clip(Mask(np.clip(small, 0, 1), int(round(ox + shift[0])), int(round(oy + shift[1]))))
        if mk is None:
            return
        if paper:
            cv.paper(mk)
        else:
            cv.ink(mk, ink, tint)

    if mode == "outline":
        b = boiled(key_seed(key, drawing), amp)
        bf = boiled(key_seed(key, "f", drawing), amp * 0.6)
        r = max(1, int(round(lw * SS / 2)))
        ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
        bin_ = (b > 0.5).astype(np.float32)
        ring = cv2.dilate(bin_, ker) - cv2.erode(bin_, ker)
        ring = cv2.GaussianBlur(ring, (0, 0), 0.6)
        put(bin_, None, paper=True)
        if fill_ink:
            put(bf, fill_ink, fill_tint, shift=mr)
        put(ring, line_ink)
    else:
        b = boiled(key_seed(key, drawing), amp)
        put(b, line_ink)
    return w / SS - 2 * pad / SS, h / SS
