"""Dev: one pose frame big. usage: zoom.py out.png pose frame [scale]"""
import sys
import numpy as np
from PIL import Image
import pix, capy
from pal import palette
out, pose, fr = sys.argv[1], sys.argv[2], int(sys.argv[3])
k = int(sys.argv[4]) if len(sys.argv) > 4 else 10
imgs = [capy.POSES[p][0](fr) for p in pose.split(',')]
tiles = []
for img in imgs:
    rgba = pix.to_rgba(img, palette())
    bg = np.full((64, 64, 3), (236, 226, 205), np.uint8)
    a = rgba[..., 3:4] / 255.0
    tiles.append((rgba[..., :3] * a + bg * (1 - a)).astype(np.uint8))
Image.fromarray(pix.upscale(np.concatenate(tiles, 1), k)).save(out)
