"""«Рисуется по шагам»: N кадров проявления ассета и сборка коллажа по одной вырезке.

Движок уже умеет анимированные картинки с альфой (APNG/GIF/webm-alpha, docs/motion/spec.md «Анимированные картинки»):
слой ``image`` играет файл с начала слоя. Поэтому шаги пишутся APNG: кадры на двойках (по умолчанию 83 мс ≈ 12 к/с),
у последнего кадра — долгая выдержка (60 с), так что после «дорисовки» картинка стоит, а не начинается заново.
Тем, кому нужна маска, а не кадры, — ``reveal_masks`` (доля 0..1 на кадр).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from app.paper.core import blur, erode, octaves, over, rng, smoothstep

MODES = ("wipe", "brush", "outline")
DIRECTIONS = ("left", "right", "top", "bottom")
FRAME_MS = 83  # на двойках: 12 кадров в секунду
HOLD_MS = 60000  # последний кадр стоит (предел задержки APNG — 65 535 мс)
MAX_FRAMES = 48


def _bbox(alpha: np.ndarray) -> tuple[int, int, int, int]:
    ys, xs = np.nonzero(alpha > 0.02)
    if not len(ys):
        return 0, 0, alpha.shape[1], alpha.shape[0]
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _coord(h: int, w: int, box: tuple[int, int, int, int], direction: str) -> np.ndarray:
    x0, y0, x1, y1 = box
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u = {"left": (xx - x0) / max(1, x1 - x0), "right": (x1 - xx) / max(1, x1 - x0),
         "top": (yy - y0) / max(1, y1 - y0), "bottom": (y1 - yy) / max(1, y1 - y0)}[direction]
    return np.clip(u, 0, 1)


def _wipe(alpha: np.ndarray, n: int, seed: int, direction: str) -> list[np.ndarray]:
    h, w = alpha.shape
    u = _coord(h, w, _bbox(alpha), direction)
    u = u + octaves(h, w, (max(h, w) / 6, max(h, w) / 24), (1.0, 0.5), seed, "wipe") * 0.12
    out = []
    for i in range(n):
        p = (i + 1) / n * 1.16 - 0.08
        out.append(smoothstep(p + 0.02, p - 0.02, u) if i < n - 1 else np.ones_like(alpha))
    return out


def _brush(alpha: np.ndarray, n: int, seed: int, direction: str) -> list[np.ndarray]:
    """Широкая кисть змейкой по рамке ассета: к кадру i закрашена доля пути (i+1)/n."""
    h, w = alpha.shape
    x0, y0, x1, y1 = _bbox(alpha)
    horizontal = direction in ("top", "bottom")
    span = (y1 - y0) if horizontal else (x1 - x0)
    rows = max(2, min(9, int(round(span / max(40.0, max(h, w) / 7)))))
    step = span / rows
    r = rng(seed, "brush")
    path: list[tuple[float, float]] = []
    for k in range(rows):
        c = (y0 if horizontal else x0) + step * (k + 0.5)
        a, b = (x0 - step * 0.3, x1 + step * 0.3) if horizontal else (y0 - step * 0.3, y1 + step * 0.3)
        if k % 2:
            a, b = b, a
        wob = r.uniform(-0.15, 0.15) * step
        pts = [(a, c), (b, c + wob)] if horizontal else [(c, a), (c + wob, b)]
        path += pts
    if direction in ("bottom", "right"):
        path = [(x0 + x1 - x, y) for x, y in path] if direction == "right" else [(x, y0 + y1 - y) for x, y in path]
    seg = [float(np.hypot(path[i + 1][0] - path[i][0], path[i + 1][1] - path[i][1])) for i in range(len(path) - 1)]
    total = sum(seg) or 1.0
    width = int(step * 1.35)
    rough = octaves(h, w, (step * 0.5, step * 0.15), (1.0, 0.5), seed, "brush-edge")
    out = []
    for i in range(n):
        if i == n - 1:
            out.append(np.ones_like(alpha))
            break
        left = total * (i + 1) / n
        img = Image.new("L", (w, h), 0)
        d = ImageDraw.Draw(img)
        for j, length in enumerate(seg):
            if left <= 0:
                break
            (ax, ay), (bx, by) = path[j], path[j + 1]
            t = min(1.0, left / max(1e-6, length))
            d.line([(ax, ay), (ax + (bx - ax) * t, ay + (by - ay) * t)], fill=255, width=width)
            d.ellipse([ax + (bx - ax) * t - width / 2, ay + (by - ay) * t - width / 2,
                       ax + (bx - ax) * t + width / 2, ay + (by - ay) * t + width / 2], fill=255)
            left -= length
        m = blur(np.asarray(img, np.float32) / 255.0, 2.0) + rough * 0.6
        out.append(smoothstep(0.42, 0.58, m))
    return out


def _outline(alpha: np.ndarray, n: int, seed: int, direction: str) -> list[np.ndarray]:
    """Сначала контур (обходом по кругу от центра), потом заливка шторкой."""
    h, w = alpha.shape
    hard = alpha > 0.5
    ring = (hard & ~erode(hard, max(2.0, min(h, w) / 140))).astype(np.float32)
    ring = blur(ring, 0.6)
    x0, y0, x1, y1 = _bbox(alpha)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    ang = (np.arctan2(yy - (y0 + y1) / 2, xx - (x0 + x1) / 2) + np.pi / 2) % (2 * np.pi) / (2 * np.pi)
    n_line = max(1, int(round(n * 0.55)))
    fills = _wipe(alpha, max(1, n - n_line), seed, direction)
    out = []
    for i in range(n_line):
        p = (i + 1) / n_line
        out.append(ring * smoothstep(p + 0.01, p - 0.01, ang))
    for f in fills:
        out.append(np.maximum(ring, f))
    out[-1] = np.ones_like(alpha)
    return out[:n]


def reveal_masks(alpha: np.ndarray, frames: int = 12, mode: str = "wipe", seed: int = 1,
                 direction: str = "left") -> list[np.ndarray]:
    """Маски проявления 0..1 на каждый кадр (последний — целиком)."""
    n = max(2, min(MAX_FRAMES, int(frames)))
    a = np.asarray(alpha, np.float32)
    if a.max() > 1.0:
        a = a / 255.0
    direction = direction if direction in DIRECTIONS else "left"
    fn = {"brush": _brush, "outline": _outline}.get(mode, _wipe)
    return fn(a, n, seed, direction)


def stages(rgba: np.ndarray, frames: int = 12, mode: str = "wipe", seed: int = 1,
           direction: str = "left") -> list[np.ndarray]:
    """Кадры проявления RGBA-ассета: альфа кадра = альфа ассета × маска шага."""
    alpha = rgba[..., 3].astype(np.float32) / 255.0
    out = []
    for m in reveal_masks(alpha, frames, mode, seed, direction):
        f = rgba.copy()
        f[..., 3] = np.clip(alpha * m * 255.0 + 0.5, 0, 255).astype(np.uint8)
        out.append(f)
    return out


def assemble(background: np.ndarray, pieces: list[dict], frames_per_piece: int = 2,
             lift: float = 1.05) -> list[np.ndarray]:
    """Сборка коллажа: вырезки ложатся по одной (кадр «на весу» — крупнее на ``lift`` и выше, потом на месте).

    ``pieces`` — ``[{img: RGBA, x, y}]`` в порядке укладки (x, y — левый верх на фоне)."""
    frames = [background.copy()]
    placed = background.copy()
    for p in pieces:
        img, x, y = p["img"], int(p["x"]), int(p["y"])
        h, w = img.shape[:2]
        for k in range(max(0, int(frames_per_piece) - 1)):
            s = lift - (lift - 1.0) * k / max(1, frames_per_piece - 1)
            big = np.asarray(Image.fromarray(img, "RGBA").resize((int(w * s), int(h * s)), Image.BICUBIC))
            f = placed.copy()
            over(f, big, x - (big.shape[1] - w) // 2, y - (big.shape[0] - h) // 2 - int(h * (s - 1) * 0.6))
            frames.append(f)
        over(placed, img, x, y)
        frames.append(placed.copy())
    return frames


def save_apng(frames: list[np.ndarray], path: str | Path, frame_ms: int = FRAME_MS, hold_ms: int = HOLD_MS) -> Path:
    """APNG с альфой: кадры по ``frame_ms``, последний держится ``hold_ms`` (слой image не начинает заново)."""
    path = Path(path)
    imgs = [Image.fromarray(f, "RGBA") for f in frames]
    durations = [int(frame_ms)] * (len(imgs) - 1) + [int(min(65000, max(frame_ms, hold_ms)))]
    imgs[0].save(path, format="PNG", save_all=True, append_images=imgs[1:], duration=durations, loop=0,
                 disposal=0, blend=0)
    return path


def save_sequence(frames: list[np.ndarray], folder: str | Path, stem: str = "frame") -> list[Path]:
    """Кадры отдельными PNG ``<stem>_00001.png`` — для своих сборок и проверки глазами."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for i, f in enumerate(frames, 1):
        p = folder / f"{stem}_{i:05d}.png"
        Image.fromarray(f, "RGBA").save(p)
        out.append(p)
    return out
