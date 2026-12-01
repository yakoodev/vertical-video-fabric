"""Вырезать фон без зелёнки: маска объекта BiRefNet lite (MIT, app/media_models.py).

Хромакей (app/chroma_key.py) работает только на записи с зелёным/синим фоном. Здесь фон любой: модель находит главный
объект кадра (человек, персонаж, предмет) и даёт мягкую маску.

* Картинка → PNG с прозрачностью (по умолчанию обрезан по объекту с полями): стикер, персонаж на обложку, мем без фона.
* Короткое видео (до ``MAX_VIDEO_SEC`` с) → маска на каждый кадр со сглаживанием во времени (край не «кипит»), выход —
  WebM VP9 с альфой (как у svg_to_webm): слой ``video`` и вставки играют его с прозрачностью.

Модель — сборка с входом 512×512 (пик памяти ~1.7 ГБ; 1024-я просила ~6 ГБ). Скорость CPU: ~1.2–1.4 с на кадр при
любом размере, видео 2 с × 30 к/с ≈ 1.5 мин; GPU (onnxruntime-gpu) — ~0.06 с.
"""

from __future__ import annotations

import contextlib
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, Iterator

from app.media_models import Deadline, MediaModelError, session

SIDE = 512  # вход BiRefNet lite 512 (берётся из модели)
MEAN = (0.485, 0.456, 0.406)
STD = (0.229, 0.224, 0.225)
MAX_IMAGE_SIDE = 4096
MAX_VIDEO_SEC = 10.0
MAX_VIDEO_FRAMES = 300
MAX_VIDEO_SIDE = 1080  # выход видео: длинная сторона
MAX_VIDEO_FPS = 30.0
# Сглаживание маски во времени: там, где маска почти не меняется, — среднее с прошлым кадром (край не мерцает);
# резкое изменение (объект двинулся) — сразу новая маска, без шлейфа.
SMOOTH_KEEP = 0.45
SMOOTH_GATE = 0.25
EMPTY_SHARE = 0.005
FULL_SHARE = 0.97


class CutoutError(MediaModelError):
    pass


class _Matter:
    """Обёртка сессии: RGB uint8 HxWx3 → маска float32 HxW 0..1."""

    def __init__(self, sess: Any):
        self.sess = sess
        inp = sess.get_inputs()[0]
        self.input = inp.name
        self.side = inp.shape[2] if isinstance(inp.shape[2], int) else SIDE

    def __call__(self, rgb: Any) -> Any:
        import cv2
        import numpy as np

        h, w = rgb.shape[:2]
        side = self.side
        x = cv2.resize(rgb, (side, side), interpolation=cv2.INTER_AREA if max(h, w) > side else cv2.INTER_LINEAR)
        x = x.astype(np.float32) / 255.0
        x = (x - np.array(MEAN, np.float32)) / np.array(STD, np.float32)
        x = np.ascontiguousarray(x.transpose(2, 0, 1)[None])
        logits = self.sess.run(None, {self.input: x})[0][0, 0]
        mask = 1.0 / (1.0 + np.exp(-logits.astype(np.float32)))
        return cv2.resize(mask, (w, h), interpolation=cv2.INTER_LINEAR).clip(0.0, 1.0)


@contextlib.contextmanager
def open_matter(label: str = "") -> Iterator[Any]:
    """Модель маски на время задачи (тесты подменяют эту функцию)."""
    with session("birefnet", label or "вырезать фон") as sess:
        yield _Matter(sess)


def _alpha(mask: Any) -> Any:
    import numpy as np

    return (mask * 255.0 + 0.5).clip(0, 255).astype(np.uint8)


def content_box(alpha: Any, margin: float = 0.04) -> tuple[int, int, int, int] | None:
    """Рамка непрозрачного (x, y, w, h) с полями ``margin`` от большей стороны; None — пусто."""
    import numpy as np

    ys, xs = np.nonzero(alpha > 16)
    if len(xs) == 0:
        return None
    h, w = alpha.shape[:2]
    pad = int(max(w, h) * margin)
    x0, y0 = max(0, int(xs.min()) - pad), max(0, int(ys.min()) - pad)
    x1, y1 = min(w, int(xs.max()) + 1 + pad), min(h, int(ys.max()) + 1 + pad)
    return x0, y0, x1 - x0, y1 - y0


def mask_warnings(alpha: Any) -> list[str]:
    share = float((alpha > 128).mean())
    if share < EMPTY_SHARE:
        return ["модель почти не нашла объект — фон, похоже, и есть всё содержимое; проверь картинку"]
    if share > FULL_SHARE:
        return ["маска почти на весь кадр — главного объекта на фоне модель не отделила"]
    return []


def cutout_image(rgb: Any, matter: Any, *, crop: bool = True) -> dict:
    """RGB → RGBA с маской модели. ``crop`` — обрезать по объекту с полями."""
    import numpy as np

    alpha = _alpha(matter(rgb))
    rgba = np.dstack([rgb, alpha])
    box = content_box(alpha) if crop else None
    if box:
        x, y, w, h = box
        rgba = rgba[y:y + h, x:x + w]
    return {"rgba": np.ascontiguousarray(rgba), "box": box, "share": round(float((alpha > 128).mean()), 4),
            "warnings": mask_warnings(alpha)}


def smooth_mask(mask: Any, prev: Any | None) -> Any:
    """Маска кадра со сглаживанием во времени (см. SMOOTH_KEEP/SMOOTH_GATE)."""
    import numpy as np

    if prev is None or prev.shape != mask.shape:
        return mask
    calm = np.abs(mask - prev) < SMOOTH_GATE
    return np.where(calm, (1.0 - SMOOTH_KEEP) * mask + SMOOTH_KEEP * prev, mask)


def _video_size(width: int, height: int) -> tuple[int, int]:
    from app.media_slowmo import out_size

    return out_size(width, height, MAX_VIDEO_SIDE)


def cutout_video(src: Path, out: Path, *, start: float = 0.0, end: float | None = None, audio: bool = True,
                 deadline: Deadline | None = None, label: str = "", png_dir: Path | None = None,
                 opener: Callable[[str], Any] | None = None) -> dict:
    """Кусок видео → WebM VP9 с альфой (``out``); ``png_dir`` — ещё и кадры PNG с прозрачностью."""
    import numpy as np

    from app.media_slowmo import _read_frames, _stop, probe_video

    src, out = Path(src), Path(out)
    info = probe_video(src)
    start = max(0.0, float(start))
    stop = info["duration"] if end is None else min(float(end), info["duration"] or float(end))
    length = stop - start
    if length < 0.1:
        raise CutoutError("кусок короче 0.1 с — проверь start/end")
    if length > MAX_VIDEO_SEC + 1e-6:
        raise CutoutError(f"видео {length:.1f} с — вырезаю фон у кусков до {MAX_VIDEO_SEC:g} с (start/end)")
    fps = min(MAX_VIDEO_FPS, info["fps"])
    frames = int(round(length * fps))
    if frames > MAX_VIDEO_FRAMES:
        raise CutoutError(f"{frames} кадров — потолок {MAX_VIDEO_FRAMES}: возьми кусок короче")
    w, h = _video_size(info["width"], info["height"])
    deadline = deadline or Deadline(what="вырезать фон у видео")
    out.parent.mkdir(parents=True, exist_ok=True)
    if png_dir is not None:
        png_dir.mkdir(parents=True, exist_ok=True)
    decode = ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src), "-map", "0:v:0",
              "-vf", f"fps={fps:.6g},scale={w}:{h}:flags=bicubic,format=rgb24", "-f", "rawvideo", "-pix_fmt", "rgb24",
              "-"]
    encode = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}",
              "-r", f"{fps:.6g}", "-i", "-"]
    with_audio = bool(audio and info["audio_streams"])
    if with_audio:
        encode += ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src), "-map", "0:v:0", "-map", "1:a:0",
                   "-c:a", "libopus", "-b:a", "128k"]
    else:
        encode += ["-map", "0:v:0", "-an"]
    encode += ["-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "30", "-row-mt", "1",
               "-deadline", "good", "-cpu-used", "4", "-auto-alt-ref", "0", "-metadata:s:v:0", "alpha_mode=1",
               str(out)]
    shares: list[float] = []
    with tempfile.TemporaryFile() as dec_err, tempfile.TemporaryFile() as enc_err:
        decoder = encoder = None
        try:
            with (opener or open_matter)(label) as matter:
                decoder = subprocess.Popen(decode, stdout=subprocess.PIPE, stderr=dec_err)
                encoder = subprocess.Popen(encode, stdin=subprocess.PIPE, stderr=enc_err)
                assert encoder.stdin is not None
                prev = None
                for index, rgb in enumerate(_read_frames(decoder, w, h)):
                    deadline.check()
                    mask = smooth_mask(matter(rgb), prev)
                    prev = mask
                    alpha = _alpha(mask)
                    shares.append(float((alpha > 128).mean()))
                    rgba = np.ascontiguousarray(np.dstack([rgb, alpha]))
                    encoder.stdin.write(rgba.tobytes())
                    if png_dir is not None:
                        from PIL import Image

                        Image.fromarray(rgba, "RGBA").save(png_dir / f"frame_{index:04d}.png")
                encoder.stdin.close()
                decoder.wait(timeout=60)
                code = encoder.wait(timeout=600)
            if code != 0 or not out.is_file():
                enc_err.seek(0)
                raise CutoutError("ffmpeg не собрал WebM: " + enc_err.read().decode("utf-8", "replace")[-300:])
            if not shares:
                raise CutoutError("из видео не прочиталось ни одного кадра")
        except BaseException:
            _stop(decoder)
            _stop(encoder)
            out.unlink(missing_ok=True)
            raise
    warnings = []
    mean_share = sum(shares) / len(shares)
    if mean_share < EMPTY_SHARE:
        warnings.append("модель почти не нашла объект в кадрах — проверь, есть ли главный объект")
    elif mean_share > FULL_SHARE:
        warnings.append("маска почти на весь кадр — объект от фона не отделился")
    return {"path": str(out), "frames": len(shares), "fps": fps, "width": w, "height": h,
            "duration": round(len(shares) / fps, 3), "has_audio": with_audio, "seconds": round(deadline.elapsed(), 1),
            "object_share": round(mean_share, 4), "warnings": warnings,
            **({"png_dir": str(png_dir)} if png_dir is not None else {})}


def load_rgb(path: Path) -> Any:
    """Картинка (первый кадр гифки) → RGB uint8; слишком большая — уменьшена до MAX_IMAGE_SIDE."""
    import numpy as np
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(path) as img:
            img.seek(0)
            img = ImageOps.exif_transpose(img).convert("RGB")
            if max(img.size) > MAX_IMAGE_SIDE:
                img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
            return np.asarray(img, np.uint8).copy()
    except (OSError, UnidentifiedImageError) as exc:
        raise CutoutError("файл не читается как картинка") from exc
