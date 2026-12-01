"""Настоящие модели медиа-инструментов на маленьких образцах (RIFE, BiRefNet, LaMa).

Тяжело (минуты CPU, до ~2 ГБ памяти), поэтому только по запросу: ``VVF_MEDIA_SMOKE=1`` и веса на месте
(app/media_models.find). Без весов — skip. Образцы: ``VVF_MEDIA_SMOKE_INPUTS`` (clip.mp4 — 2 с видео, person.png —
картинка ~512 px, person.mp4 — 2 с с человеком, caption.png — кадр с надписью), иначе синтетика ffmpeg/OpenCV.
Результаты — в ``VVF_MEDIA_SMOKE_OUT`` (посмотреть глазами), иначе во временную папку.

    VVF_MEDIA_SMOKE=1 VVF_MEDIA_SMOKE_INPUTS=D:/vvf-offload/tmp/media_modules/inputs \
    VVF_MEDIA_SMOKE_OUT=D:/vvf-offload/tmp/media_modules pytest tests/test_media_models_smoke.py -s
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest

from app import media_models

pytestmark = pytest.mark.skipif(os.environ.get("VVF_MEDIA_SMOKE") != "1", reason="тяжёлый прогон: VVF_MEDIA_SMOKE=1")


def _need(model_id: str) -> None:
    if media_models.find(model_id) is None:
        pytest.skip(f"нет весов {model_id}: {media_models.missing_text(model_id)}")
    if not shutil.which("ffmpeg"):
        pytest.skip("нет ffmpeg")


@pytest.fixture
def out_dir(tmp_path) -> Path:
    path = Path(os.environ.get("VVF_MEDIA_SMOKE_OUT") or tmp_path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _input(name: str) -> Path | None:
    root = os.environ.get("VVF_MEDIA_SMOKE_INPUTS")
    path = Path(root) / name if root else None
    return path if path and path.is_file() else None


def _synthetic_clip(path: Path) -> Path:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=2",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(path)], check=True, capture_output=True)
    return path


def _rgb(path: Path) -> np.ndarray:
    from PIL import Image

    with Image.open(path) as img:
        return np.asarray(img.convert("RGB"), np.uint8).copy()


def test_rife_slowmo_on_two_seconds(out_dir, tmp_path):
    _need("rife")
    from app.media_slowmo import probe_video, run_interpolation

    clip = _input("clip.mp4") or _synthetic_clip(tmp_path / "clip.mp4")
    info = probe_video(clip)
    res = run_interpolation(clip, 0.0, 2.0, 2, out_dir / "slowmo_x2_rife.mp4", audio="stretch")
    frames = int(round(2.0 * info["fps"]))
    assert res["frames_out"] == frames * 2 and res["drawn"] + res["scene_cuts"] == frames - 1
    # Для сравнения глазами — то же замедление повтором кадров (как set_segment_speed без smooth).
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-t", "2", "-i", str(clip), "-vf", "setpts=2*PTS",
                    "-af", "atempo=0.5", "-r", f"{info['fps']:g}", str(out_dir / "slowmo_x2_repeat.mp4")],
                   check=True, capture_output=True)
    print(f"\nRIFE ×2: {res['drawn']} кадров за {res['seconds']} с ({res['seconds'] / max(1, res['drawn']):.2f} с/кадр, "
          f"{res['width']}×{res['height']})")


def test_birefnet_cutout_image_and_video(out_dir, tmp_path):
    _need("birefnet")
    from PIL import Image

    from app.media_cutout import cutout_image, cutout_video, open_matter

    person = _input("person.png")
    if person is None:
        import cv2

        img = np.full((512, 512, 3), (60, 120, 200), np.uint8)
        cv2.circle(img, (256, 256), 120, (230, 200, 40), -1)
        rgb = img
    else:
        rgb = _rgb(person)
    t0 = time.time()
    with open_matter("smoke") as matter:
        res = cutout_image(rgb, matter, crop=False)
    Image.fromarray(res["rgba"], "RGBA").save(out_dir / "cutout_image.png")
    assert 0.01 < res["share"] < 0.97, res
    print(f"\nBiRefNet картинка: {time.time() - t0:.1f} с, объект {res['share']:.0%}")
    clip = _input("person.mp4") or _input("clip.mp4") or _synthetic_clip(tmp_path / "clip.mp4")
    vid = cutout_video(clip, out_dir / "cutout_video.webm", start=0.0, end=2.0, png_dir=None)
    assert vid["frames"] >= 10
    # Превью: кадры WebM поверх пурпурного — видно, что фон прозрачный.
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-c:v", "libvpx-vp9", "-i", str(out_dir / "cutout_video.webm"),
                    "-filter_complex", f"color=c=0xff00ff:s={vid['width']}x{vid['height']}[bg];[bg][0:v]overlay="
                    "shortest=1,select='not(mod(n\\,15))',scale=320:-2,tile=4x1", "-frames:v", "1",
                    str(out_dir / "cutout_video_on_magenta.png")], check=True, capture_output=True)
    print(f"BiRefNet видео: {vid['frames']} кадров за {vid['seconds']} с, объект {vid['object_share']:.0%}")


def test_lama_erase_caption(out_dir):
    _need("lama")
    from PIL import Image

    from app.media_erase import erase

    caption = _input("caption.png")
    if caption is None:
        import cv2

        rgb = np.full((384, 512, 3), (50, 80, 70), np.uint8)
        cv2.putText(rgb, "ERASE ME PLEASE", (60, 320), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (255, 255, 255), 3)
    else:
        rgb = _rgb(caption)
    res = erase(rgb, auto_text=True)
    Image.fromarray(res["image"]).save(out_dir / "erase_auto_text.png")
    assert res["boxes"] and (res["image"] != rgb).any()
    print(f"\nLaMa: рамки {res['boxes']}, {res['mask_share']:.1%} картинки, {res['seconds']} с")
