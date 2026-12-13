"""Dev preview: all pose frames in one strip (x6) on a cream checker."""
import sys
import numpy as np
from PIL import Image
import pix, capy
from pal import palette

out = sys.argv[1]
theme = sys.argv[2] if len(sys.argv) > 2 else "autumn"
pal = palette(theme)
rows = []
for name, (fn, n) in capy.POSES.items():
    tiles = []
    for f in range(8):
        img = fn(f) if f < n else pix.canvas(64, 64)
        rgba = pix.to_rgba(img, pal)
        bg = np.full((64, 64, 3), (236, 226, 205), np.uint8)
        bg[pix.checker((64, 64))] = (226, 214, 190)
        a = rgba[..., 3:4] / 255.0
        tiles.append((rgba[..., :3] * a + bg * (1 - a)).astype(np.uint8))
    rows.append(np.concatenate(tiles, 1))
sheet = np.concatenate(rows, 0)
Image.fromarray(pix.upscale(sheet, 4)).save(out)
