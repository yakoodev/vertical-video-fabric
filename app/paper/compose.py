"""Свои векторные сцены (без чужих картинок) и кадр-образец «Editorial-коллаж (Vox)» с демо.

* ``scene_factory`` — небо, солнце, холмы и завод с трубами: «фото», которое потом станет растром или старым фото;
* ``figure_silhouette`` — силуэт человека с прозрачностью: вход для вырезки;
* ``vox_layers`` — кадр коллажа слоями (бумага, газета, фото, ленты, вырезки, штамп) с глубиной для параллакса;
* ``vox_frame`` — плоский кадр-образец; ``vox_demo`` — кадры демо: вырезки ложатся по одной на двойках, потом
  медленный наезд 4 % с параллаксом слоёв и одна живая деталь (кружок акцента обводится от руки).

Всё нарисовано кодом этого пакета: лицензия — своя.
"""

from __future__ import annotations

from collections.abc import Iterator

import numpy as np
from PIL import Image, ImageDraw

from app.paper import pieces as P
from app.paper import scissors as C
from app.paper import textures as T
from app.paper.core import blur, hex_rgb, octaves, over, rotate_rgba, rng
from app.paper.presets import get_preset


def scene_factory(w: int = 720, h: int = 480, seed: int = 3) -> np.ndarray:
    """Пейзаж с заводом: градиент неба, солнце, два плана холмов, корпуса, трубы, клубы дыма. RGBA непрозрачный."""
    yy = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    sky = np.asarray(hex_rgb("#9fb7c9"), np.float32) * (1 - yy) + np.asarray(hex_rgb("#e9dcc3"), np.float32) * yy
    img = Image.fromarray(np.repeat(sky[:, None, :], w, 1).astype(np.uint8), "RGB")
    d = ImageDraw.Draw(img)
    r = rng(seed, "scene")
    d.ellipse([w * 0.68, h * 0.12, w * 0.84, h * 0.12 + w * 0.16], fill=hex_rgb("#f6ead0"))
    for k, (base, color) in enumerate(((0.62, "#8a9a86"), (0.74, "#5d6b58"))):
        pts = [(0, h)]
        for i in range(13):
            x = w * i / 12
            pts.append((x, h * (base + 0.05 * np.sin(i * 0.9 + k * 2 + r.random()))))
        pts.append((w, h))
        d.polygon(pts, fill=hex_rgb(color))
    ground = h * 0.78
    blocks = [(0.12, 0.30, 0.18), (0.30, 0.52, 0.26), (0.52, 0.66, 0.15), (0.66, 0.86, 0.22)]
    for x0, x1, top in blocks:
        d.rectangle([w * x0, ground - h * top, w * x1, ground], fill=hex_rgb("#3b3a3a"))
        for wx in np.arange(x0 + 0.02, x1 - 0.015, 0.035):  # окна
            d.rectangle([w * wx, ground - h * top * 0.7, w * (wx + 0.015), ground - h * top * 0.55],
                        fill=hex_rgb("#c9b98f"))
    for cx, top in ((0.22, 0.52), (0.40, 0.62), (0.47, 0.56), (0.75, 0.48)):  # трубы
        d.rectangle([w * (cx - 0.018), ground - h * top, w * (cx + 0.018), ground], fill=hex_rgb("#2f2e2e"))
        sx, sy = w * cx, ground - h * top
        for j in range(5):  # дым уходит вправо-вверх
            rad = w * (0.025 + 0.012 * j)
            sx += w * 0.03 + r.random() * w * 0.01
            sy -= h * 0.045
            tone = int(200 + j * 9)
            d.ellipse([sx - rad, sy - rad, sx + rad, sy + rad], fill=(tone, tone, tone - 6))
    d.rectangle([0, ground, w, h], fill=hex_rgb("#4a4b44"))
    arr = np.asarray(img, np.uint8)
    tex = (octaves(h, w, (40.0, 9.0), (1.0, 0.6), seed, "scene-tex") * 30.0)[..., None]
    arr = np.clip(arr.astype(np.float32) + tex, 0, 255).astype(np.uint8)
    return np.concatenate([arr, np.full((h, w, 1), 255, np.uint8)], -1)


def figure_silhouette(w: int = 360, h: int = 520, color: str = "#2b2a2a") -> np.ndarray:
    """Силуэт человека по пояс (голова, шея, плечи, пальто) — RGBA с прозрачностью."""
    ss = 3
    img = Image.new("L", (w * ss, h * ss), 0)
    d = ImageDraw.Draw(img)
    W, H = w * ss, h * ss
    d.ellipse([W * 0.36, H * 0.04, W * 0.64, H * 0.27], fill=255)  # голова
    d.rectangle([W * 0.45, H * 0.24, W * 0.55, H * 0.33], fill=255)  # шея
    d.polygon([(W * 0.06, H), (W * 0.07, H * 0.50), (W * 0.13, H * 0.39), (W * 0.36, H * 0.32),
               (W * 0.64, H * 0.32), (W * 0.87, H * 0.39), (W * 0.93, H * 0.50), (W * 0.94, H)], fill=255)
    d.ellipse([W * 0.33, H * 0.015, W * 0.67, H * 0.12], fill=255)  # кепка
    d.rectangle([W * 0.30, H * 0.085, W * 0.74, H * 0.11], fill=255)
    m = np.asarray(img.resize((w, h), Image.BOX), np.float32) / 255.0
    out = np.zeros((h, w, 4), np.uint8)
    out[..., :3] = hex_rgb(color)
    out[..., 3] = (m * 255).astype(np.uint8)
    return out


# --------------------------------------------------------------------------- #
# Кадр-образец Vox
# --------------------------------------------------------------------------- #


def _circle_scribble(size: int, color: str, progress: float, seed: int) -> np.ndarray:
    """Кружок от руки маркером акцента (живая деталь): ``progress`` 0..1 — сколько обведено."""
    img = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(img)
    r = rng(seed, "scribble")
    turns = 1.15
    n = 90
    pts = []
    for i in range(int(n * max(0.0, min(1.0, progress))) + 1):
        t = i / n * turns * 2 * np.pi - np.pi * 0.7
        k = 0.42 + 0.03 * np.sin(t * 2.3 + r.random() * 0.1) + 0.012 * i / n
        pts.append((size / 2 + np.cos(t) * size * k, size / 2 + np.sin(t) * size * k * 0.82))
    if len(pts) > 1:
        d.line(pts, fill=255, width=max(3, size // 34), joint="curve")
    m = blur(np.asarray(img, np.float32) / 255.0, 0.7)
    out = np.zeros((size, size, 4), np.uint8)
    out[..., :3] = hex_rgb(color)
    out[..., 3] = np.clip(m * 235, 0, 255).astype(np.uint8)
    return out


def vox_layers(w: int = 1080, h: int = 1920, seed: int = 7) -> dict:
    """Кадр «Editorial-коллаж (Vox)» слоями. ``{background, pieces: [{name, img, x, y, depth}], accent, scribble}``.

    Палитра: кремовая бумага, чёрная краска, ОДИН акцент (#e8412c). Важное — в средней части кадра 9:16
    (зоны интерфейса площадок сверху ~12 % и снизу ~22 % свободны от смысла)."""
    pr = get_preset("vox")
    accent, ink = pr["accent"], pr["ink"]
    k = w / 1080.0

    def px(v: float) -> int:
        return int(round(v * k))

    bg = T.paper(w, h, "cream", seed)
    pieces: list[dict] = []

    def add(name: str, img: np.ndarray, cx: float, cy: float, depth: float) -> None:
        pieces.append({"name": name, "img": img, "x": int(cx - img.shape[1] / 2), "y": int(cy - img.shape[0] / 2),
                       "depth": depth})

    # 1. Газета на заднем плане, оборвана сверху и снизу.
    news = P.newspaper(px(760), px(1040), "ГОРОД, КОТОРЫЙ ИСЧЕЗ", 2, seed, "PT Serif",
                       "Заводы ушли — что осталось", photo=False, ink=ink)
    news = T.torn_piece(news, depth=px(9), seed=seed + 1, sides="tb")
    news = C.drop_shadow(rotate_rgba(news, -4.0), px(5), px(7), px(8), 0.28)
    add("газета", news, w * 0.40, h * 0.40, 0.3)
    # 2. Акцентная рваная полоска под заголовок-вырезку.
    strip = T.torn_piece(T.paper(px(640), px(150), "cream", seed + 2, tint=accent), depth=px(7), seed=seed + 3,
                         sides="lr", fibre_share=0.7)
    strip = C.drop_shadow(rotate_rgba(strip, 3.0), px(4), px(6), px(7), 0.25)
    add("полоса акцента", strip, w * 0.56, h * 0.705, 0.55)
    # 3. Старое фото завода с белым полем, наклон, две полоски ленты по углам.
    photo = P.old_photo(P.halftone(scene_factory(px(640), px(440), seed), lpi=48, angle=45, ink=ink,
                                   paper_color="#efe6d2"), seed, emboss=0.35, sepia=0.55, scratches=10,
                        vignette=0.35, frame=px(22))
    ph_w, ph_h, ph_rot, ph_c = photo.shape[1], photo.shape[0], 5.0, (w * 0.55, h * 0.47)

    def on_photo(fx: float, fy: float) -> tuple[float, float]:
        """Точка фото (доли его рамки до поворота) → кадр: поворот против часовой, как у PIL rotate."""
        x, y = (fx - 0.5) * ph_w, (fy - 0.5) * ph_h
        a = np.radians(ph_rot)
        return ph_c[0] + x * np.cos(a) + y * np.sin(a), ph_c[1] - x * np.sin(a) + y * np.cos(a)

    photo = C.drop_shadow(rotate_rgba(photo, ph_rot), px(7), px(9), px(10), 0.34)
    add("фото", photo, *ph_c, 0.6)
    for (fx, fy, ang, s) in ((0.0, 0.0, 40.0, 11), (1.0, 1.0, 44.0, 12)):  # ленты на углах фото
        strip_t = P.tape(px(250), px(70), pr["tape"]["color"], pr["tape"]["opacity"], seed + s)
        strip_t = C.drop_shadow(rotate_rgba(strip_t, ang), px(1), px(2), px(2), 0.14)
        add("лента", strip_t, *on_photo(fx, fy), 0.62)
    chimney = on_photo((px(22) + px(640) * 0.40) / ph_w, (px(22) + px(440) * 0.13) / ph_h)  # верх высокой трубы
    # 4. Вырезка-силуэт человека: растр + белая кайма + рез ножницами.
    fig = P.halftone(figure_silhouette(px(300), px(440), "#4b4744"), lpi=40, angle=45, ink=ink, paper_color="#e9e2d2")
    fig[..., 3] = figure_silhouette(px(300), px(440))[..., 3]
    fig = C.drop_shadow(C.cutout(fig, border=px(5), scissor=True, scissor_tol=px(7), seed=seed + 4), px(6), px(8),
                        px(9), 0.36)
    add("вырезка", fig, w * 0.24, h * 0.60, 0.8)
    # 5. Слово-вырезка на акцентной полосе.
    word = C.fill_mask(C.text_mask("1971", px(190), "Oswald", 700), ink)
    word = C.drop_shadow(rotate_rgba(C.cutout(word, border=px(5), seed=seed + 5), -2.0), px(5), px(7), px(7), 0.34)
    add("слово", word, w * 0.60, h * 0.70, 0.9)
    # 6. Штамп акцентом.
    st = rotate_rgba(P.stamp("АРХИВ", px(300), accent, seed + 6, "ring", None, "Oswald", "фонд завода · 1971"), 12.0)
    add("штамп", st, w * 0.80, h * 0.33, 0.7)
    return {"background": bg, "pieces": pieces, "accent": accent,
            "scribble": {"size": px(230), "cx": chimney[0] + px(20), "cy": chimney[1] - px(10)}}


def flatten(layers: dict, scribble_progress: float = 1.0) -> np.ndarray:
    frame = layers["background"].copy()
    for p in layers["pieces"]:
        over(frame, p["img"], p["x"], p["y"])
    sc = layers.get("scribble")
    if sc and scribble_progress > 0:
        s = _circle_scribble(sc["size"], layers["accent"], scribble_progress, 1)
        over(frame, s, int(sc["cx"] - sc["size"] / 2), int(sc["cy"] - sc["size"] / 2))
    return frame


def vox_frame(w: int = 1080, h: int = 1920, seed: int = 7) -> np.ndarray:
    """Плоский кадр-образец (RGBA непрозрачный)."""
    return flatten(vox_layers(w, h, seed))


def vox_demo(w: int = 540, h: int = 960, seed: int = 7, fps: int = 24, seconds: float = 6.0,
             push: float = 0.04) -> Iterator[np.ndarray]:
    """Кадры демо (RGB uint8): сборка по одной вырезке на двойках → наезд ``push`` (4 %) с параллаксом слоёв →
    живая деталь (кружок акцента обводится). Камера не крутится, не трясётся и не морфит."""
    layers = vox_layers(w, h, seed)
    bg = layers["background"]
    pieces = layers["pieces"]
    n = int(fps * seconds)
    per_piece = max(2, int(fps * 0.25))  # вырезка ложится каждые 0.25 с, кадры держатся по два (на двойках)
    built = len(pieces) * per_piece
    scribble_from, scribble_len = built + fps // 2, fps
    cx, cy = w / 2, h * 0.5
    for i in range(n):
        held = i - (i % 2)  # на двойках: каждый рисованный кадр показан дважды
        shown = min(len(pieces), held // per_piece + 1)
        t = max(0.0, (held - built) / max(1, n - built))
        ease = t * t * (3 - 2 * t)
        frame = np.zeros((h, w, 4), np.uint8)

        def place(img: np.ndarray, x: float, y: float, depth: float) -> None:
            s = 1.0 + push * ease * (0.5 + depth * 0.6)  # ближние слои растут сильнее — параллакс
            if abs(s - 1.0) > 1e-4:
                im = Image.fromarray(img, "RGBA")
                im = im.resize((max(1, int(img.shape[1] * s)), max(1, int(img.shape[0] * s))), Image.BICUBIC)
                img = np.asarray(im, np.uint8)
            over(frame, img, int(round(cx + (x - cx) * s)), int(round(cy + (y - cy) * s)))

        place(bg, 0, 0, 0.0)
        for j, p in enumerate(pieces[:shown]):
            lift = 1.0
            if j == shown - 1 and held < built and (held % per_piece) < 2:
                lift = 1.04  # кадр «на весу»: вырезка чуть крупнее, потом ложится
            img = p["img"]
            if lift != 1.0:
                img = np.asarray(Image.fromarray(img, "RGBA").resize(
                    (int(img.shape[1] * lift), int(img.shape[0] * lift)), Image.BICUBIC), np.uint8)
            place(img, p["x"] - (img.shape[1] - p["img"].shape[1]) / 2,
                  p["y"] - (img.shape[0] - p["img"].shape[0]) / 2 - (lift - 1) * 120, p["depth"])
        prog = (held - scribble_from) / scribble_len
        sc = layers["scribble"]
        if prog > 0:
            s_img = _circle_scribble(sc["size"], layers["accent"], min(1.0, prog), 1)
            place(s_img, sc["cx"] - sc["size"] / 2, sc["cy"] - sc["size"] / 2, 0.75)
        yield frame[..., :3].copy()
