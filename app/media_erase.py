"""Стереть надпись или логотип с картинки: LaMa (big-lama, Apache-2.0, app/media_models.py) дорисовывает место.

Только стоп-кадры и обложки (видео — нет). Что стирать:

* ``boxes`` — прямоугольники ``[x, y, w, h]`` в пикселях или в долях картинки (все числа ≤ 1);
* ``auto_text`` — простой поиск надписей без OCR (в сервисе распознавания текста нет): контрастные штрихи
  (морфологический градиент + Оцу), слитые по строке, с пропорциями строки текста. С ``boxes`` ищет только внутри
  них. Находит крупные титры, подписи и водяные знаки; мелкий текст в сцене и рукописное — пропускает. Найденные рамки
  возвращаются в ответе — их видно и можно поправить ``boxes``.

Модель видит квадрат 512×512: вокруг каждой области вырезается окно с запасом контекста, дорисовывается и
вклеивается обратно по мягкой маске — остальная картинка не меняется ни на пиксель.
"""

from __future__ import annotations

import contextlib
from typing import Any, Callable, Iterator

from app.media_models import Deadline, MediaModelError, session

SIDE = 512
CONTEXT = 2.2  # окно вокруг области: её большая сторона × CONTEXT
MIN_WINDOW = 192
GROW_SHARE = 0.006  # расширить маску на долю большей стороны (края букв, тень)
MAX_MASK_SHARE = 0.35
MAX_BOXES = 32
MAX_SIDE = 4096


class EraseError(MediaModelError):
    pass


class _Inpainter:
    """Обёртка сессии: окно RGB 512×512 и маска (0/255) → дорисованное окно RGB."""

    def __init__(self, sess: Any):
        self.sess = sess
        names = [i.name for i in sess.get_inputs()]
        self.image_name = "image" if "image" in names else names[0]
        self.mask_name = "mask" if "mask" in names else names[1]

    def __call__(self, rgb: Any, mask: Any) -> Any:
        import numpy as np

        img = np.ascontiguousarray((rgb.astype(np.float32) / 255.0).transpose(2, 0, 1)[None])
        m = np.ascontiguousarray((mask > 0).astype(np.float32)[None, None])
        out = self.sess.run(None, {self.image_name: img, self.mask_name: m})[0][0].transpose(1, 2, 0)
        if float(out.max()) <= 1.5:  # сборки LaMa отдают 0..1 или 0..255
            out = out * 255.0
        return (out + 0.5).clip(0, 255).astype(np.uint8)


@contextlib.contextmanager
def open_inpainter(label: str = "") -> Iterator[Any]:
    """Модель дорисовки на время задачи (тесты подменяют эту функцию)."""
    with session("lama", label or "стереть надпись") as sess:
        yield _Inpainter(sess)


def normalize_boxes(raw: Any, width: int, height: int) -> list[tuple[int, int, int, int]]:
    """``[[x, y, w, h], …]`` или ``[{x, y, w, h}]`` (пиксели или доли) → пиксельные рамки внутри картинки."""
    if raw in (None, ""):
        return []
    if not isinstance(raw, list):
        raise EraseError("boxes — список [x, y, w, h] (пиксели или доли 0..1)")
    out = []
    for item in raw[:MAX_BOXES]:
        if isinstance(item, dict):
            item = [item.get("x"), item.get("y"), item.get("w"), item.get("h")]
        try:
            x, y, w, h = (float(v) for v in item)
        except (TypeError, ValueError) as exc:
            raise EraseError("рамка boxes — четыре числа [x, y, w, h]") from exc
        if max(abs(x), abs(y), abs(w), abs(h)) <= 1.0:
            x, w = x * width, w * width
            y, h = y * height, h * height
        x0, y0 = max(0, int(round(x))), max(0, int(round(y)))
        x1, y1 = min(width, int(round(x + w))), min(height, int(round(y + h)))
        if x1 - x0 >= 2 and y1 - y0 >= 2:
            out.append((x0, y0, x1 - x0, y1 - y0))
    return out


def _merge_lines(rects: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    """Слова одной строки → одна рамка: похожая высота, общая середина по вертикали, зазор меньше высоты букв."""
    out: list[list[int]] = []
    for x, y, w, h in sorted(rects, key=lambda r: (r[0], r[1])):
        for line in out:
            lx, ly, lw, lh = line
            same_row = abs((y + h / 2) - (ly + lh / 2)) < 0.5 * max(h, lh) and 0.5 < h / max(1, lh) < 2.0
            if same_row and x - (lx + lw) < 1.2 * max(h, lh):
                x0, y0 = min(lx, x), min(ly, y)
                line[:] = [x0, y0, max(lx + lw, x + w) - x0, max(ly + lh, y + h) - y0]
                break
        else:
            out.append([x, y, w, h])
    return [tuple(r) for r in out]


def detect_text_boxes(rgb: Any, within: list[tuple[int, int, int, int]] | None = None) -> list[tuple[int, int, int, int]]:
    """Строки крупного текста эвристикой (без OCR): рамки (x, y, w, h) в пикселях."""
    import cv2
    import numpy as np

    h, w = rgb.shape[:2]
    k = 1024.0 / max(w, h) if max(w, h) > 1024 else 1.0
    small = cv2.resize(rgb, (max(1, int(w * k)), max(1, int(h * k))), interpolation=cv2.INTER_AREA) if k < 1 else rgb
    sh, sw = small.shape[:2]
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
    grad = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    _t, bw = cv2.threshold(grad, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    # Буквы строки сливаются в полосу: ядро шире, чем выше.
    kw = max(5, sw // 64)
    joined = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (kw, 3)))
    if within:
        region = np.zeros_like(joined)
        for x, y, bw_, bh in within:
            region[int(y * k):int((y + bh) * k) + 1, int(x * k):int((x + bw_) * k) + 1] = 255
        joined = cv2.bitwise_and(joined, region)
    contours, _h = cv2.findContours(joined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    rects = [cv2.boundingRect(c) for c in contours]
    boxes = []
    for x, y, bw_, bh in _merge_lines([r for r in rects if sh * 0.012 <= r[3] <= sh * 0.2]):
        if bw_ < bh * 1.3 or bw_ > sw * 0.98:
            continue
        fill = float((bw[y:y + bh, x:x + bw_] > 0).mean())
        if not 0.12 <= fill <= 0.85:
            continue
        # У строки текста много переходов «штрих → фон» по горизонтали; у края предмета — один-два.
        row = bw[y + bh // 2, x:x + bw_] > 0
        if int(np.count_nonzero(row[1:] != row[:-1])) < 6:
            continue
        boxes.append((int(x / k), int(y / k), int(bw_ / k) + 1, int(bh / k) + 1))
    return boxes[:MAX_BOXES]


def build_mask(width: int, height: int, boxes: list[tuple[int, int, int, int]], grow: int) -> Any:
    import cv2
    import numpy as np

    mask = np.zeros((height, width), np.uint8)
    for x, y, w, h in boxes:
        mask[y:y + h, x:x + w] = 255
    if grow > 0:
        mask = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * grow + 1, 2 * grow + 1)))
    return mask


def _windows(mask: Any) -> list[tuple[int, int, int, int]]:
    """Окна для модели: по одному на связную область маски (близкие сливаются), с запасом контекста."""
    import cv2

    h, w = mask.shape[:2]
    count, _labels, stats, _c = cv2.connectedComponentsWithStats((mask > 0).astype("uint8"), connectivity=8)
    rects = [tuple(int(v) for v in stats[i][:4]) for i in range(1, count)]
    out: list[tuple[int, int, int, int]] = []
    for x, y, bw, bh in rects:
        side = int(max(bw, bh) * CONTEXT)
        side = min(max(side, MIN_WINDOW), max(w, h))
        ww, wh = min(side, w), min(side, h)
        cx, cy = x + bw / 2, y + bh / 2
        x0 = int(min(max(0, cx - ww / 2), w - ww))
        y0 = int(min(max(0, cy - wh / 2), h - wh))
        # Область целиком в окне соседа — второй проход не нужен (сосед её уже дорисует).
        inside = any(x >= ox and y >= oy and x + bw <= ox + ow and y + bh <= oy + oh for ox, oy, ow, oh in out)
        if not inside:
            out.append((x0, y0, ww, wh))
    return out


def inpaint(rgb: Any, mask: Any, painter: Any, deadline: Deadline | None = None) -> Any:
    """Картинка + маска (255 — стереть) → картинка, где под маской дорисовано; остальное без изменений."""
    import cv2
    import numpy as np

    result = rgb.copy()
    for x, y, w, h in _windows(mask):
        if deadline is not None:
            deadline.check()
        crop = result[y:y + h, x:x + w]
        cmask = mask[y:y + h, x:x + w]
        interp = cv2.INTER_AREA if max(w, h) > SIDE else cv2.INTER_CUBIC
        filled = painter(cv2.resize(crop, (SIDE, SIDE), interpolation=interp),
                         cv2.resize(cmask, (SIDE, SIDE), interpolation=cv2.INTER_NEAREST))
        filled = cv2.resize(filled, (w, h), interpolation=cv2.INTER_CUBIC)
        # Мягкий край вклейки: внутри маски — дорисованное, у края — плавный переход за 2–3 px.
        soft = cv2.GaussianBlur(cmask.astype(np.float32) / 255.0, (0, 0), sigmaX=max(1.0, max(w, h) / 400.0))
        soft = np.maximum(soft, (cmask > 0).astype(np.float32))[..., None]
        result[y:y + h, x:x + w] = (filled.astype(np.float32) * soft + crop.astype(np.float32) * (1 - soft)
                                    + 0.5).clip(0, 255).astype(np.uint8)
    return result


def erase(rgb: Any, *, boxes: Any = None, auto_text: bool = False, grow: int | None = None,
          deadline: Deadline | None = None, label: str = "", opener: Callable[[str], Any] | None = None) -> dict:
    """Стереть рамки и/или найденный текст. Ответ: картинка, рамки, доля маски."""
    h, w = rgb.shape[:2]
    if max(w, h) > MAX_SIDE:
        raise EraseError(f"картинка {w}×{h} — до {MAX_SIDE} px по большей стороне")
    given = normalize_boxes(boxes, w, h)
    found: list[tuple[int, int, int, int]] = []
    if auto_text:
        found = detect_text_boxes(rgb, given or None)
        targets = found
    else:
        targets = given
    if not targets:
        raise EraseError("нечего стирать: " + ("надписей не нашлось — задай boxes" if auto_text
                                                else "дай boxes [[x, y, w, h]] или auto_text: true"))
    grow = int(grow) if grow is not None else max(2, int(max(w, h) * GROW_SHARE))
    mask = build_mask(w, h, targets, max(0, min(grow, 64)))
    share = float((mask > 0).mean())
    if share > MAX_MASK_SHARE:
        raise EraseError(f"стереть {share:.0%} картинки — слишком много (потолок {MAX_MASK_SHARE:.0%}): LaMa "
                         "дорисовывает надписи и логотипы, а не полкадра")
    deadline = deadline or Deadline(what="стереть надпись")
    with (opener or open_inpainter)(label) as painter:
        image = inpaint(rgb, mask, painter, deadline)
    return {"image": image, "boxes": [list(b) for b in targets], "detected": bool(auto_text),
            "mask_share": round(share, 4), "grow": grow, "seconds": round(deadline.elapsed(), 1)}
