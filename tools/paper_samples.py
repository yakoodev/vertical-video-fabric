"""Образцы бумажного генератора (app/paper) и кадр-образец карточки «Editorial-коллаж (Vox)».

    python tools/paper_samples.py --out-dir D:\\vvf-offload\\tmp\\paper_samples
    python tools/paper_samples.py --card          # + docs/paper/vox_collage.jpg и docs/paper/vox_collage_demo.mp4

Всё рисуется кодом пакета (свои векторные сцены, бумага, шрифты библиотеки) — без чужих картинок и без сети.
Образцы — в папку вне репозитория; в репозиторий идут только кадр и демо карточки (--card).
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from app.paper import make, save_apng, shape_mask  # noqa: E402
from app.paper.compose import figure_silhouette, scene_factory, vox_demo, vox_frame  # noqa: E402

CARD_FRAME = ROOT / "docs" / "paper" / "vox_collage.jpg"
CARD_DEMO = ROOT / "docs" / "paper" / "vox_collage_demo.mp4"


def samples(out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    scene = scene_factory(720, 480, 3)
    fig = figure_silhouette(360, 520)
    blob = (shape_mask("blob", 720, 480, 5) * 255).astype(np.uint8)  # маска отдельным входом
    cases: list[tuple[str, str, dict, np.ndarray | None]] = [
        ("paper_cream", "paper", {"width": 720, "height": 1280, "paper": "cream"}, None),
        ("paper_kraft", "paper", {"width": 720, "height": 720, "paper": "kraft"}, None),
        ("paper_newsprint", "paper", {"width": 720, "height": 720, "paper": "newsprint"}, None),
        ("cutout_figure_scissor", "cutout", {"scissor": True, "cut_line": True, "halftone": True, "border": 5}, fig),
        ("cutout_scene_mask", "cutout", {"border": 4, "scissor": True}, scene),
        ("cutout_word", "cutout", {"text": "ПОЧЕМУ?", "fill": "#1d1b18", "size": 200, "border": 5}, None),
        ("cutout_star_accent", "cutout", {"shape": "star", "width": 420}, None),
        ("cutout_arrow_kraft", "cutout", {"shape": "arrow", "width": 520, "height": 260, "fill": "kraft",
                                          "scissor": True}, None),
        ("torn_cream", "torn", {"width": 640, "height": 420}, None),
        ("torn_photo_top_bottom", "torn", {"sides": "tb", "fibre_share": 0.6}, scene),
        ("tape_plain", "tape", {"width": 420, "height": 100}, None),
        ("tape_stripes", "tape", {"pattern": "stripes", "color": "#f4c9d4", "rotate": -30}, None),
        ("stamp_ring", "stamp", {"text": "АРХИВ", "sub": "фонд завода · 1971", "rotate": 12}, None),
        ("stamp_box_bureau", "stamp", {"preset": "bureau", "text": "ОДОБРЕНО", "frame": "box", "rotate": -8}, None),
        ("halftone_mono", "halftone", {"lpi": 40}, scene),
        ("halftone_duotone", "halftone", {"lpi": 40, "duotone": "#e8412c"}, scene),
        ("old_photo", "old_photo", {"frame": 24}, scene),
        ("newspaper", "newspaper", {"width": 760, "height": 1100, "headline": "ГОРОД, КОТОРЫЙ ИСЧЕЗ",
                                    "sub": "Заводы ушли — что осталось"}, None),
    ]
    written: list[Path] = []
    for name, kind, params, src in cases:
        t = time.time()
        mask = blob if name == "cutout_scene_mask" else None
        res = make(kind, {"seed": 7, **params}, source=src, mask=mask)
        path = out / f"{name}.png"
        Image.fromarray(res["image"], "RGBA").save(path)
        written.append(path)
        print(f"{name}: {res['width']}x{res['height']} за {time.time() - t:.2f} с")
    for mode in ("wipe", "brush", "outline"):
        res = make("cutout", {"seed": 7, "scissor": True, "halftone": True, "stages": {"frames": 12, "mode": mode}},
                   source=fig)
        path = out / f"stages_{mode}.png"
        save_apng(res["frames"], path)
        sheet = np.concatenate([f for f in res["frames"][::3]], 1)
        Image.fromarray(sheet, "RGBA").save(out / f"stages_{mode}_sheet.png")
        written += [path, out / f"stages_{mode}_sheet.png"]
        print(f"stages_{mode}: {len(res['frames'])} кадров APNG")
    return written


def card(out: Path) -> None:
    CARD_FRAME.parent.mkdir(parents=True, exist_ok=True)
    full = vox_frame(1080, 1920, 7)
    Image.fromarray(full, "RGBA").save(out / "vox_collage_1080.png")
    Image.fromarray(full[..., :3]).resize((540, 960), Image.LANCZOS).save(CARD_FRAME, quality=84, optimize=True)
    print(f"кадр: {CARD_FRAME} ({CARD_FRAME.stat().st_size // 1024} КБ)")
    w, h, fps = 540, 960, 24
    proc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps),
         "-i", "-", "-c:v", "libx264", "-preset", "slow", "-crf", "27", "-pix_fmt", "yuv420p", "-movflags",
         "+faststart", str(CARD_DEMO)], stdin=subprocess.PIPE)
    assert proc.stdin is not None
    for frame in vox_demo(w, h, 7, fps, 6.0):
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    proc.wait()
    print(f"демо: {CARD_DEMO} ({CARD_DEMO.stat().st_size // 1024} КБ)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=r"D:\vvf-offload\tmp\paper_samples")
    ap.add_argument("--card", action="store_true", help="кадр-образец и демо карточки в docs/paper")
    ap.add_argument("--no-samples", action="store_true")
    args = ap.parse_args()
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if not args.no_samples:
        samples(out)
    if args.card:
        card(out)


if __name__ == "__main__":
    main()
