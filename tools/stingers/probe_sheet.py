"""Лист проб: PNG RGBA кадров стингера поверх тёмной сцены, плиткой. python probe_sheet.py <dir> <out.jpg> [cols] [tile_w]"""
import glob
import os
import sys

import cv2
import numpy as np

d, out = sys.argv[1], sys.argv[2]
cols = int(sys.argv[3]) if len(sys.argv) > 3 else 4
tw = int(sys.argv[4]) if len(sys.argv) > 4 else 640
files = sorted(glob.glob(os.path.join(d, "f*.png")))
tiles = []
for f in files:
    im = cv2.imread(f, cv2.IMREAD_UNCHANGED).astype(np.float32) / 255
    h, w = im.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    bg = np.dstack([0.16 + 0.10 * xx / w, 0.12 + 0.06 * yy / h, 0.10 + 0.0 * xx])  # BGR тёмный
    a = im[..., 3:4]
    comp = im[..., :3] * a + bg * (1 - a)
    th = int(tw * h / w)
    t = cv2.resize((comp * 255).astype(np.uint8), (tw, th), interpolation=cv2.INTER_AREA)
    cv2.putText(t, os.path.basename(f)[1:5], (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
    tiles.append(t)
while len(tiles) % cols:
    tiles.append(np.zeros_like(tiles[0]))
rows = [np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)]
cv2.imwrite(out, np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 90])
