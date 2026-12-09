"""Маскот в 4 позах: PNG 1024×1024 с прозрачностью + лист mascot_sheet.png.

    .venv/Scripts/python.exe tools/overlay_packs/kitten/mascot.py [--palette cream_rose] [--out D:/vvf-offload/overlay_packs/kitten]
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riso import PALETTES, Canvas, Pen, Textures, affine, draw_text, hexc  # noqa: E402
from kitten import kitten  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
FONT_TITLE = os.path.join(REPO, "vendor", "fonts", "Nunito-Black.ttf")
FONT_HAND = os.path.join(REPO, "vendor", "fonts", "Caveat-Bold.ttf")

POSES = [
    ("idle", "sit", dict(eyes="open", mouth="w", head_rot=-4, ear_r=4, tail=-6)),
    ("wave", "wave", dict(eyes="open", mouth="smile", head_rot=7, look=(4, -2), tail=10, ear_l=-6)),
    ("sleep", "sleep", dict(eyes="sleep", mouth="sleep", blush=0.4, z_phase=0.15)),
    ("joy", "joy", dict(eyes="happy", mouth="open", head_rot=-5, lift=40, tail=-14, ear_l=-10, ear_r=10)),
]


def render_pose(pose, P, pal, size=1024, lw=8.0, drawing=0, opaque=False, tex=None):
    tex = tex or Textures(size, size, pal, seed=11)
    cv = Canvas(tex, opaque=opaque)
    pen = Pen(cv, drawing, lw, amp=lw * 0.2)
    s = size / 1024.0
    M = affine(sx=s * 0.92, pivot=(0, 0), tx=size * 0.04, ty=size * 0.02)
    kitten(pen, M, pose, P)
    return cv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--palette", default="cream_rose")
    ap.add_argument("--out", default="D:/vvf-offload/overlay_packs/kitten")
    ap.add_argument("--only", default="")
    ap.add_argument("--preview", action="store_true", help="на бумаге, для проверки глазами")
    a = ap.parse_args()
    pal = PALETTES[a.palette]
    os.makedirs(a.out, exist_ok=True)
    tex = Textures(1024, 1024, pal, seed=11)
    imgs = []
    for name, pose, P in POSES:
        if a.only and name not in a.only.split(","):
            continue
        cv = render_pose(pose, P, pal, tex=tex, opaque=a.preview)
        suffix = "" if a.palette == "cream_rose" else "_" + a.palette
        fn = os.path.join(a.out, f"mascot_{name}{suffix}{'_preview' if a.preview else ''}.png")
        Image.fromarray(cv.rgba8(), "RGBA").save(fn, optimize=True)
        imgs.append((name, cv.rgba8()))
        print("saved", fn)
    if len(imgs) == 4 and not a.preview:
        sheet(imgs, pal, os.path.join(a.out, f"mascot_sheet{'' if a.palette == 'cream_rose' else '_' + a.palette}.png"))


def sheet(imgs, pal, fn):
    """Лист: 4 позы на бумаге набора, подписи рукописным шрифтом."""
    W, H = 2200, 720
    tex = Textures(W, H, pal, seed=5)
    cv = Canvas(tex, opaque=True)
    base = Image.fromarray(cv.rgb8(), "RGB").convert("RGBA")
    labels = {"idle": "idle", "wave": "hi!", "sleep": "brb", "joy": "yay"}
    for i, (name, rgba) in enumerate(imgs):
        im = Image.fromarray(rgba, "RGBA").resize((520, 520), Image.LANCZOS)
        base.alpha_composite(im, (30 + i * 540, 40))
    d = ImageDraw.Draw(base)
    f = ImageFont.truetype(FONT_HAND, 64)
    col = tuple(int(c * 255) for c in hexc(pal.line))
    for i, (name, _) in enumerate(imgs):
        t = labels.get(name, name)
        w = d.textlength(t, font=f)
        d.text((30 + i * 540 + 260 - w / 2, 590), t, font=f, fill=col)
    base.convert("RGB").save(fn, optimize=True)
    print("saved", fn)


if __name__ == "__main__":
    main()
