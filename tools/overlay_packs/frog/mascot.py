"""Mascot poses -> 1024x1024 transparent PNGs + mascot_sheet.png.

usage: python mascot.py [--palette pond] [--out D:/vvf-offload/overlay_packs/frog]
"""
import argparse
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paper import Piece, Shape, T, R, S, place, to_u8, mix, get_font  # noqa: E402
from palette import palette  # noqa: E402
from frog import Frog  # noqa: E402

OUT = r"D:\vvf-offload\overlay_packs\frog"

POSES = {
    "calm": dict(lids=(.5, .44), look=(.2, .55), mouth="smirk", hide=("rod", "rleaf")),
    "wave": dict(lids=(.26, .22), look=(-.1, .05), mouth="open", hide=("rod", "rleaf"),
                 head=dict(rot=5, dx=4), armR=dict(rot=-44), foreR=dict(rot=-160), handR=dict(rot=10, sx=1.14, sy=1.14),
                 handR_v="open", armL=dict(rot=5), stail=dict(rot=6)),
    "sleep": dict(lying=True),            # own drawing: Frog.draw_lying (flat on the pad under the scarf)
    "happy": dict(lids=(0, 0), look=(0, -.55), mouth="grin", hide=("rod", "rleaf"),
                  root_M=T(0, -46), head=dict(rot=-3, dy=-6),
                  armL=dict(rot=80), foreL=dict(rot=92), armR=dict(rot=-92), foreR=dict(rot=-108),
                  handL=dict(rot=-10), handR=dict(rot=16), handL_v="open", handR_v="open",
                  footL=dict(rot=-18, dy=-4), footR=dict(rot=18, dy=-4), thighL=dict(rot=-6),
                  thighR=dict(rot=6), stail=dict(rot=-30)),
}


def extras(pal, name):
    """Props that belong to a pose: sleep Zs, happy petals. Returns list of (piece, M_design)."""
    out = []
    if name == "sleep":
        for i, (x, y, sz, rot) in enumerate(((96, -438, 96, -10), (212, -556, 70, 8), (300, -648, 50, -6))):
            sh = Shape().glyphs("z", "Rubik-Black.ttf", sz, 0, 0)
            out.append((Piece(sh, pal["sage"], lift=5, seed=500 + i), T(x, y) @ R(rot)))
    if name == "happy":
        # two tosses, not a wallpaper: a big arc off the right hand that is already curling down,
        # a smaller late one off the left, one petal landed on the head.  (x, y, size, turn, pale)
        spots = [(214, -640, 1.35, 18, 0), (296, -716, 1.1, 48, 0), (372, -694, .85, 84, 1), (398, -600, .7, 128, 0),
                 (386, -486, .55, 165, 0),
                 (-250, -668, 1.15, -30, 1), (-326, -616, .8, -72, 0), (-388, -510, .55, -118, 0)]
        for i, (x, y, k, r, pale) in enumerate(spots):
            ln = 42 * k
            sh = Shape().spline([(0, -ln), (ln * .5, -ln * .28), (ln * .14, ln * .36), (-ln * .34, -ln * .08)], n=10)
            col = mix(pal["accent"], pal["cream"], .45) if pale else pal["accent"]
            out.append((Piece(sh, col, lift=3 + 3 * k, seed=600 + i), T(x, y) @ R(r)))
    return out


def render_pose(frog, pal, name, size=1024, scale=1.18, jit_seed=None):
    cv = np.zeros((size, size, 4), np.float32)
    M = T(size / 2, size * .93) @ S(scale)
    pose = POSES[name]
    jit = np.random.default_rng(jit_seed) if jit_seed is not None else None
    if pose.get("lying"):
        scale = 1.08
        M = T(size / 2, size * .93) @ S(scale)
        frog.draw_lying(cv, M, scale, jit)
    else:
        frog.draw(cv, pose, M, scale, jit)
    for pc, Md in extras(pal, name):
        place(cv, pc, scale, M @ Md)
    return cv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--palette", default="pond")
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    pal = palette(a.palette)
    frog = Frog(pal)
    suffix = "" if a.palette == "pond" else "_" + a.palette
    tiles = []
    names = [n for n in POSES if not a.only or n in a.only.split(",")]
    for n in names:
        cv = render_pose(frog, pal, n)
        rgba = to_u8(cv)
        cv2.imwrite(os.path.join(a.out, f"mascot_{n}{suffix}.png"), cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA))
        tiles.append(cv)
        print("pose", n)
    # sheet: 4 tiles on a cream paper card, labelled
    if len(tiles) == 4:
        tw = 720
        sheet = np.zeros((tw + 110, tw * 4 + 50, 4), np.float32)
        sheet[...] = np.append(pal["cream"] * .97, 1.0)
        from paper import tex_patch
        sheet[..., :3] *= (1 + tex_patch(sheet.shape[0], sheet.shape[1], np.random.default_rng(3)))[..., None]
        for i, (cv, n) in enumerate(zip(tiles, names)):
            small = cv2.resize(cv, (tw, tw), interpolation=cv2.INTER_AREA)
            x0 = 10 + i * (tw + 10)
            roi = sheet[20:20 + tw, x0:x0 + tw]
            roi *= (1 - small[..., 3:4])
            roi += small
            lab = Shape().glyphs(n, "Rubik-Bold.ttf", 38, 0, 0)
            pc = Piece(lab, pal["deep"], lift=0, seed=40 + i, emboss=0)
            w = lab.bounds()[2]
            place(sheet, pc, 1.0, T(x0 + tw / 2 - w / 2, tw + 78))
        out = to_u8(sheet, bg=pal["cream"])
        cv2.imwrite(os.path.join(a.out, f"mascot_sheet{suffix}.png"), cv2.cvtColor(out, cv2.COLOR_RGB2BGR))
        print("sheet ok")


if __name__ == "__main__":
    main()
