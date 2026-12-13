"""Общие кирпичи бумажного генератора: случайность по seed, шум, размытие, расширение маски, контур, шрифты.

Всё на numpy + Pillow, без моделей и без scipy. Массивы — float32 0..1, картинки — RGBA uint8 (H, W, 4).
Один и тот же ``seed`` и те же аргументы дают тот же пиксель: случайность только из ``rng(seed, salt)``.
"""

from __future__ import annotations

import json
import zlib
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

MAX_SIDE = 2160  # больше не рисуем: память ПК и размер слоя в кадре 1080×1920


# --------------------------------------------------------------------------- #
# Случайность и шум
# --------------------------------------------------------------------------- #


def rng(seed: int, salt: str = "") -> np.random.Generator:
    """Генератор по seed и «соли» шага: у каждого шага свой поток, порядок вызовов не влияет на результат."""
    return np.random.default_rng([int(seed) & 0xFFFFFFFF, zlib.crc32(salt.encode("utf-8"))])


def value_noise(h: int, w: int, scale: float, seed: int, salt: str = "noise") -> np.ndarray:
    """Гладкий шум 0..1: случайная сетка шагом ``scale`` px, растянутая бикубически."""
    scale = max(1.0, float(scale))
    gh, gw = max(2, int(np.ceil(h / scale)) + 2), max(2, int(np.ceil(w / scale)) + 2)
    grid = rng(seed, salt).random((gh, gw), dtype=np.float32)
    img = Image.fromarray(grid, mode="F").resize((int(round(gw * scale)), int(round(gh * scale))), Image.BICUBIC)
    out = np.asarray(img, dtype=np.float32)[:h, :w]
    return np.clip(out, 0.0, 1.0)


def octaves(h: int, w: int, scales: tuple[float, ...], weights: tuple[float, ...], seed: int,
            salt: str = "oct") -> np.ndarray:
    """Сумма октав шума, центрированная к 0 (примерно −0.5..0.5 при сумме весов 1)."""
    out = np.zeros((h, w), np.float32)
    for i, (sc, wt) in enumerate(zip(scales, weights)):
        out += (value_noise(h, w, sc, seed, f"{salt}:{i}") - 0.5) * float(wt)
    return out


# --------------------------------------------------------------------------- #
# Размытие и маски
# --------------------------------------------------------------------------- #


def _box1d(a: np.ndarray, r: int, axis: int) -> np.ndarray:
    if r <= 0:
        return a
    pad = [(0, 0)] * a.ndim
    pad[axis] = (r + 1, r)
    c = np.cumsum(np.pad(a, pad, mode="edge"), axis=axis, dtype=np.float64)
    n = a.shape[axis]
    hi = np.take(c, np.arange(2 * r + 1, 2 * r + 1 + n), axis=axis)
    lo = np.take(c, np.arange(0, n), axis=axis)
    return ((hi - lo) / (2 * r + 1)).astype(np.float32)


def blur(a: np.ndarray, sigma: float) -> np.ndarray:
    """Почти гауссово размытие массива (три прохода коробкой; края — продолжение края). sigma в px."""
    a = np.asarray(a, np.float32)
    if sigma <= 0.3:
        return a.copy()
    if sigma < 2.0:  # малое размытие — точным гауссовым ядром (коробки радиуса 1 дают σ≈1.4 — слишком много)
        k = int(np.ceil(sigma * 3))
        wts = np.exp(-0.5 * (np.arange(-k, k + 1) / sigma) ** 2)
        wts = (wts / wts.sum()).astype(np.float32)
        out = a
        for axis in (0, 1):
            pad = [(0, 0)] * a.ndim
            pad[axis] = (k, k)
            p = np.pad(out, pad, mode="edge")
            n = out.shape[axis]
            out = sum(wt * np.take(p, np.arange(i, i + n), axis=axis) for i, wt in enumerate(wts))
        return out.astype(np.float32)
    r = max(1, int(round((np.sqrt(4.0 * sigma * sigma + 1.0) - 1.0) / 2.0)))  # 3 коробки 2r+1: σ² = (n²−1)/4
    out = a
    for _ in range(3):
        out = _box1d(_box1d(out, r, 0), r, 1)
    return out


def blur_zero(a: np.ndarray, sigma: float) -> np.ndarray:
    """Размытие маски с нулём за краем (тень и кайма не «натекают» с края картинки)."""
    pad = int(np.ceil(sigma * 3)) + 2
    return blur(np.pad(np.asarray(a, np.float32), pad), sigma)[pad:-pad, pad:-pad]


def _hdilate(m: np.ndarray, w: int) -> np.ndarray:
    if w <= 0:
        return m.copy()
    c = np.cumsum(np.pad(m.astype(np.int32), ((0, 0), (w + 1, w))), axis=1)
    n = m.shape[1]
    return (c[:, 2 * w + 1:2 * w + 1 + n] - c[:, :n]) > 0


def dilate(mask: np.ndarray, radius: float) -> np.ndarray:
    """Расширение бинарной маски кругом радиуса ``radius`` (точно: строки круга — горизонтальные отрезки)."""
    m = np.asarray(mask, bool)
    r = int(np.floor(radius))
    if r <= 0:
        return m.copy()
    h = m.shape[0]
    out = np.zeros_like(m)
    for dy in range(-r, r + 1):
        half = int(np.floor(np.sqrt(max(0.0, radius * radius - dy * dy))))
        row = _hdilate(m, half)
        if dy >= 0:
            out[dy:] |= row[:h - dy]
        else:
            out[:h + dy] |= row[-dy:]
    return out


def erode(mask: np.ndarray, radius: float) -> np.ndarray:
    return ~dilate(~np.asarray(mask, bool), radius)


def shift(a: np.ndarray, dx: int, dy: int) -> np.ndarray:
    """Сдвиг массива на (dx, dy) px с нулями на освободившемся месте."""
    out = np.zeros_like(a)
    h, w = a.shape[:2]
    if abs(dx) >= w or abs(dy) >= h:
        return out
    ys, yd = (slice(0, h - dy), slice(dy, h)) if dy >= 0 else (slice(-dy, h), slice(0, h + dy))
    xs, xd = (slice(0, w - dx), slice(dx, w)) if dx >= 0 else (slice(-dx, w), slice(0, w + dx))
    out[yd, xd] = a[ys, xs]
    return out


def smoothstep(e0: float, e1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


# --------------------------------------------------------------------------- #
# Картинки
# --------------------------------------------------------------------------- #


def hex_rgb(value: str | None, default: str = "#000000") -> tuple[int, int, int]:
    raw = str(value or default).strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(c * 2 for c in raw)
    try:
        return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
    except (ValueError, IndexError):
        return hex_rgb(default)


def to_rgba(img: Image.Image | np.ndarray) -> np.ndarray:
    if isinstance(img, np.ndarray):
        a = img
        if a.ndim == 2:
            a = np.stack([a, a, a, np.full_like(a, 255)], -1)
        elif a.shape[2] == 3:
            a = np.concatenate([a, np.full(a.shape[:2] + (1,), 255, a.dtype)], -1)
        return a.astype(np.uint8)
    return np.asarray(img.convert("RGBA"), dtype=np.uint8).copy()


def fit_side(img: Image.Image, max_side: int = MAX_SIDE) -> Image.Image:
    """Картинка не больше ``max_side`` по длинной стороне (пропорции те же)."""
    w, h = img.size
    k = max_side / max(w, h)
    if k >= 1:
        return img
    return img.resize((max(1, int(w * k)), max(1, int(h * k))), Image.LANCZOS)


def clamp_size(w: int, h: int, max_side: int = MAX_SIDE) -> tuple[int, int]:
    w, h = max(8, int(w)), max(8, int(h))
    k = min(1.0, max_side / max(w, h))
    return max(8, int(w * k)), max(8, int(h * k))


def over(dst: np.ndarray, src: np.ndarray, x: int = 0, y: int = 0, opacity: float = 1.0) -> np.ndarray:
    """Положить RGBA ``src`` на RGBA ``dst`` в (x, y) — «поверх» с альфой (на месте и возвращает dst)."""
    H, W = dst.shape[:2]
    h, w = src.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    if x0 >= x1 or y0 >= y1:
        return dst
    s = src[y0 - y:y1 - y, x0 - x:x1 - x].astype(np.float32) / 255.0
    d = dst[y0:y1, x0:x1].astype(np.float32) / 255.0
    sa = s[..., 3:4] * float(opacity)
    da = d[..., 3:4]
    oa = sa + da * (1 - sa)
    rgb = np.where(oa > 1e-6, (s[..., :3] * sa + d[..., :3] * da * (1 - sa)) / np.maximum(oa, 1e-6), 0)
    dst[y0:y1, x0:x1] = np.clip(np.concatenate([rgb, oa], -1) * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return dst


def rotate_rgba(a: np.ndarray, degrees: float) -> np.ndarray:
    if abs(degrees) < 0.01:
        return a
    img = Image.fromarray(a, "RGBA").rotate(float(degrees), resample=Image.BICUBIC, expand=True)
    return np.asarray(img, dtype=np.uint8).copy()


def trim_alpha(a: np.ndarray, pad: int = 0) -> np.ndarray:
    """Обрезать прозрачные поля (оставив ``pad`` px)."""
    ys, xs = np.nonzero(a[..., 3] > 0)
    if not len(ys):
        return a
    y0, y1 = max(0, ys.min() - pad), min(a.shape[0], ys.max() + 1 + pad)
    x0, x1 = max(0, xs.min() - pad), min(a.shape[1], xs.max() + 1 + pad)
    return a[y0:y1, x0:x1].copy()


def luminance(rgb: np.ndarray) -> np.ndarray:
    f = rgb[..., :3].astype(np.float32) / 255.0
    return f[..., 0] * 0.299 + f[..., 1] * 0.587 + f[..., 2] * 0.114


# --------------------------------------------------------------------------- #
# Контур маски → ломаная (ножницы)
# --------------------------------------------------------------------------- #

_MOORE = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]  # (dy, dx) по часовой


def components(mask: np.ndarray) -> list[np.ndarray]:
    """Связные области бинарной маски (8-связность) — списком масок, крупные первыми. Для маленьких масок."""
    m = np.asarray(mask, bool)
    label = np.zeros(m.shape, np.int32)
    h, w = m.shape
    out: list[np.ndarray] = []
    cur = 0
    for y0, x0 in zip(*np.nonzero(m)):
        if label[y0, x0]:
            continue
        cur += 1
        stack = [(y0, x0)]
        label[y0, x0] = cur
        while stack:
            y, x = stack.pop()
            for dy, dx in _MOORE:
                ny, nx = y + dy, x + dx
                if 0 <= ny < h and 0 <= nx < w and m[ny, nx] and not label[ny, nx]:
                    label[ny, nx] = cur
                    stack.append((ny, nx))
        out.append(label == cur)
    return sorted(out, key=lambda c: -int(c.sum()))


def trace_outer(mask: np.ndarray) -> list[tuple[float, float]]:
    """Внешний контур одной связной области (обход Мура): точки (x, y) по часовой."""
    m = np.pad(np.asarray(mask, bool), 1)
    ys, xs = np.nonzero(m)
    if not len(ys):
        return []
    start = (int(ys[0]), int(xs[0]))  # верхняя-левая точка: слева от неё — фон
    b0 = (start[0], start[1] - 1)
    cur, b = start, b0
    pts = [start]
    for _ in range(m.size * 2):
        i0 = _MOORE.index((b[0] - cur[0], b[1] - cur[1]))
        prev, nxt = b, None
        for k in range(1, 9):
            d = (i0 + k) % 8
            p = (cur[0] + _MOORE[d][0], cur[1] + _MOORE[d][1])
            if m[p]:
                nxt = p
                break
            prev = p
        if nxt is None:  # одиночная точка
            break
        cur, b = nxt, prev
        if cur == start and b == b0:  # критерий Джейкоба: вошли в старт так же, как вначале
            break
        if cur != start:
            pts.append(cur)
    return [(float(x - 1), float(y - 1)) for y, x in pts]


def simplify(pts: list[tuple[float, float]], tol: float) -> list[tuple[float, float]]:
    """Дуглас–Пекер для замкнутого контура: прямые «резы» вместо пиксельной лесенки."""
    n = len(pts)
    if n < 4:
        return list(pts)
    a = np.asarray(pts, np.float64)
    far = int(np.argmax(((a - a[0]) ** 2).sum(1)))
    keep = np.zeros(n, bool)
    keep[[0, far]] = True
    stack = [(0, far), (far, n)]
    while stack:
        i, j = stack.pop()
        if j - i < 2:
            continue
        p, q = a[i], a[j % n]
        seg = a[i + 1:j]
        d = q - p
        ln = float(np.hypot(*d))
        if ln < 1e-9:
            dist = np.hypot(*(seg - p).T)
        else:
            dist = np.abs(d[0] * (seg[:, 1] - p[1]) - d[1] * (seg[:, 0] - p[0])) / ln
        k = int(np.argmax(dist))
        if dist[k] > tol:
            mid = i + 1 + k
            keep[mid] = True
            stack += [(i, mid), (mid, j)]
    return [tuple(p) for p in a[keep]]


def polygon_mask(h: int, w: int, pts: list[tuple[float, float]], ss: int = 2) -> np.ndarray:
    """Заливка многоугольника, сглаженная (суперсэмплинг ``ss``) — float 0..1."""
    img = Image.new("L", (w * ss, h * ss), 0)
    if len(pts) >= 3:
        ImageDraw.Draw(img).polygon([(x * ss + ss / 2, y * ss + ss / 2) for x, y in pts], fill=255)
    if ss > 1:
        img = img.resize((w, h), Image.BOX)
    return np.asarray(img, np.float32) / 255.0


# --------------------------------------------------------------------------- #
# Шрифты библиотеки (vendor/fonts и свои data/fonts — тот же реестр fonts.json)
# --------------------------------------------------------------------------- #

REPO_FONTS = Path(__file__).resolve().parents[2] / "vendor" / "fonts"


def _font_dirs() -> list[Path]:
    dirs: list[Path] = []
    try:
        from app.settings import settings

        dirs.append(Path(settings.motion_fonts_dir))
    except Exception:  # noqa: BLE001 - без настроек — шрифты репозитория
        pass
    try:
        from app.user_fonts import user_fonts_dir

        dirs.append(Path(user_fonts_dir()))
    except Exception:  # noqa: BLE001
        pass
    dirs.append(REPO_FONTS)
    return dirs


@lru_cache(maxsize=64)
def font_path(family: str, weight: int = 700) -> str | None:
    """Файл шрифта семейства ``family`` с ближайшей толщиной; нет такого — None."""
    want = str(family or "").strip().lower()
    best: tuple[int, str] | None = None
    # fonts.json — комплект/свои; catalog-fonts.json — каталог, скачанный при сборке (app/font_catalog.py).
    registries = [(folder, name) for folder in _font_dirs() for name in ("fonts.json", "catalog-fonts.json")]
    for folder, name in registries:
        try:
            fonts = json.loads((folder / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for f in fonts if isinstance(fonts, list) else []:
            if not isinstance(f, dict) or str(f.get("family", "")).lower() != want:
                continue
            path = folder / str(f.get("file") or "")
            if not path.is_file():
                continue
            score = abs(int(f.get("weight") or 400) - int(weight))
            if best is None or score < best[0]:
                best = (score, str(path))
    return best[1] if best else None


def load_font(family: str, size: int, weight: int = 700,
              fallbacks: tuple[str, ...] = ("PT Serif", "Oswald", "Montserrat")) -> ImageFont.ImageFont:
    for fam in (family, *fallbacks):
        path = font_path(fam, weight)
        if path:
            return ImageFont.truetype(path, max(4, int(size)))
    return ImageFont.load_default()
