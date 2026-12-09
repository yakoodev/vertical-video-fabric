"""Dev: render scene frames at given times. usage: scene_peek.py out.png k t1 t2 ..."""
import sys
import numpy as np
from PIL import Image
import pix, scene
from pal import palette
out, k = sys.argv[1], int(sys.argv[2])
ts = [float(a) for a in sys.argv[3:]]
import os
from pal import SKY_LAYOUT
th = os.environ.get('THEME', 'autumn')
sc = scene.Scene(sky=SKY_LAYOUT.get(th, 'day'))
pal = palette(th)
tiles = [pix.to_rgb(sc.frame(t), pal) for t in ts]
Image.fromarray(pix.upscale(np.concatenate(tiles, 0), k)).save(out)
