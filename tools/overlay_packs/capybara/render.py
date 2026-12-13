"""Build the capybara pilot pack.

usage:
  python render.py [--out D:/vvf-offload/overlay_packs/capybara]
                   [--title "STARTING|SOON"] [--username username]
                   [--theme autumn] [--only mascot|scene|variants]

Everything is drawn in code (pix/capy/scene/font). Text is a parameter:
--title lines are split by '|', --username goes on the hanging name tag.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

import numpy as np
from PIL import Image

import pix
import capy
import font
import scene
from pal import palette, THEMES, C, SKY_LAYOUT

FPS = 30
SCALE = 6          # 320x180 -> 1920x1080
MASCOT_SCALE = 16  # 64x64  -> 1024x1024

KEYFRAME = {'idle': 0, 'wave': 1, 'sleep': 0, 'joy': 2}
LABEL = {'idle': 'chill', 'wave': 'hello', 'sleep': 'brb', 'joy': 'yay!'}


def save_rgba(img, pal, path, k):
    Image.fromarray(pix.upscale(pix.to_rgba(img, pal), k), 'RGBA').save(path, optimize=True)


def mascot(out, pal, theme):
    os.makedirs(out, exist_ok=True)
    poses = list(capy.POSES)
    keys = []
    for p in poses:
        fn, n = capy.POSES[p]
        img = fn(KEYFRAME[p])
        if p == 'sleep':
            img = with_z(img, 0)
        keys.append(img)
        save_rgba(img, pal, os.path.join(out, f'mascot_{p}.png'), MASCOT_SCALE)
        # animation strip for alerts/brb (all frames side by side, x8)
        frames = [fn(f) if p != 'sleep' else with_z(fn(f), f) for f in range(n)]
        save_rgba(np.concatenate(frames, 1), pal, os.path.join(out, f'mascot_{p}_frames.png'), 8)
    sheet(out, keys, poses, pal, f'mascot_sheet.png' if theme == 'autumn' else f'mascot_sheet_{theme}.png')


Z_BIG = ["#########", "#########", "......##.", ".....##..", "....##...", "...##....", "..##.....", ".##......",
         "#########", "#########"]
Z_MID = ["#######", "#######", "....##.", "...##..", "..##...", ".##....", "#######", "#######"]
Z_SMALL = ["######", "######", "...##.", "..##..", ".##...", "######", "######"]


def with_z(img, frame):
    """Sleep 'z z z': three letters of growing size drifting up-left. Thick
    2 px strokes so the ink contour follows the letter (no box around it)."""
    img = img.copy()
    z = np.zeros_like(img)
    for i, (x, y, rows) in enumerate(((16, 20, Z_BIG), (7, 11, Z_MID), (1, 2, Z_SMALL))):
        dy = ((frame + i * 2) % 4) // 2
        pix.stamp(z, rows, x, y - dy, {'#': C['cream']})
    zm = z > 0
    o = pix.outline4(zm) & (img == 0)
    img[o] = C['ink']
    np.copyto(img, z, where=zm)
    return img


def sheet(out, keys, poses, pal, name):
    """Mascot sheet: 4 poses on a paper card with hand-pixel labels. Drawn at
    low-res like everything else, then x8."""
    cw, ch = 64 + 8, 64 + 20
    Wd, Hd = cw * len(keys) + 8, ch + 22
    img = pix.canvas(Wd, Hd)
    img[:, :] = C['cream']
    # paper grain: sparse ordered dots
    img[pix.bayer(img.shape, 0.06) & pix.checker(img.shape)] = C['ochre']
    title = font.text_mask("YUZU THE CAPYBARA")
    T = np.zeros(img.shape, bool)
    T[5:5 + font.H, 8:8 + title.shape[1]] = title
    img[T] = C['ink']
    sub = font.text_mask("mascot sheet")
    S = np.zeros(img.shape, bool)
    S[5:5 + font.H, Wd - 8 - sub.shape[1]:Wd - 8] = sub
    img[S] = C['cocoa']
    for i, (k, p) in enumerate(zip(keys, poses)):
        x0, y0 = 4 + i * cw, 18
        card = pix.rect(Wd, Hd, x0 + 2, y0, x0 + cw - 2, y0 + ch - 2)
        img[pix.outline4(card)] = C['ink']
        img[card] = C['ochre'] if i % 2 == 0 else C['taupe']
        img[pix.far_side(card, 0, -1) & card] = C['cream']
        img[pix.far_side(card, 0, 2) & card] = C['pumpkin'] if i % 2 == 0 else C['stone']
        sh = pix.ellipse(Wd, Hd, x0 + cw / 2, y0 + 62, 24, 2.6) & card
        img[sh & pix.checker(img.shape)] = C['pumpkin'] if i % 2 == 0 else C['stone']
        pix.blit(img, k, x0 + 4, y0 + 2)
        lab = font.text_mask(LABEL[p])
        L = np.zeros(img.shape, bool)
        lx = x0 + (cw - lab.shape[1]) // 2
        L[y0 + 68:y0 + 68 + font.H, lx:lx + lab.shape[1]] = lab
        img[pix.outline4(L) & card] = C['cream']
        img[L] = C['ink']
    Image.fromarray(pix.upscale(pix.to_rgb(img, pal), 8)).save(os.path.join(out, name), optimize=True)


def render_scene(out, pal, title, username, frames_dir=None, sky='day'):
    sc = scene.Scene(title=title, username=username, sky=sky)
    n = int(scene.LOOP * FPS)
    W, H = scene.W * SCALE, scene.H * SCALE
    webm = os.path.join(out, 'starting_soon.webm')
    mp4 = os.path.join(out, 'starting_soon_tg.mp4')
    # one raw pass -> two encoders reading the same frames (frames are cheap,
    # so simply render twice; avoids holding 300 big frames in RAM)
    encoders = [
        ['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}',
         '-r', str(FPS), '-i', '-', '-c:v', 'libvpx-vp9', '-pix_fmt', 'yuv420p', '-b:v', '0', '-crf', '18',
         '-row-mt', '1', '-deadline', 'good', '-cpu-used', '2', webm],
        ['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}',
         '-r', str(FPS), '-i', '-', '-c:v', 'libx264', '-preset', 'slow', '-tune', 'animation', '-crf', '14',
         '-pix_fmt', 'yuv420p', '-movflags', '+faststart', mp4],
    ]
    procs = [subprocess.Popen(cmd, stdin=subprocess.PIPE) for cmd in encoders]
    sheet_frames = []
    for f in range(n):
        t = f / FPS
        low = sc.frame(t)
        rgb = pix.to_rgb(low, pal)
        if f % FPS == 0:
            sheet_frames.append((t, rgb))
        big = pix.upscale(rgb, SCALE)
        buf = big.tobytes()
        for p in procs:
            p.stdin.write(buf)
    for p in procs:
        p.stdin.close()
        p.wait()
    # loop check: frame n must equal frame 0
    a, b = sc.frame(0.0), sc.frame(scene.LOOP)
    print('loop seam identical:', bool((a == b).all()))
    contact(out, sheet_frames, pal)
    # a still for the listing
    Image.fromarray(pix.upscale(sheet_frames[5][1], SCALE)).save(os.path.join(out, 'starting_soon_still.png'), optimize=True)
    for pth in (webm, mp4):
        print(pth, round(os.path.getsize(pth) / 1e6, 2), 'MB')


def contact(out, frames, pal):
    """Contact sheet: one frame per second, 2 columns, x3 (960x540 tiles)."""
    k = 3
    tw, th = scene.W * k, scene.H * k
    cols = 2
    rows = (len(frames) + cols - 1) // cols
    gap = 12
    sheet_img = np.full((rows * (th + gap + 30) + gap, cols * (tw + gap) + gap, 3), 30, np.uint8)
    for i, (t, rgb) in enumerate(frames):
        r, c = divmod(i, cols)
        x = gap + c * (tw + gap)
        y = gap + r * (th + gap + 30) + 30
        sheet_img[y:y + th, x:x + tw] = pix.upscale(rgb, k)
        lab = font.text_mask(f"t = {t:.0f} s")
        lab = pix.upscale(lab.astype(np.uint8), 3).astype(bool)
        sheet_img[y - 28:y - 28 + lab.shape[0], x:x + lab.shape[1]][lab] = (240, 230, 200)
    Image.fromarray(sheet_img).save(os.path.join(out, 'starting_soon_sheet.jpg'), quality=90)


def variants(out):
    """Same sources, other palettes: mascot sheets + a still per theme."""
    vdir = os.path.join(out, 'recolor')
    os.makedirs(vdir, exist_ok=True)
    for th in THEMES:
        sc = scene.Scene(sky=SKY_LAYOUT.get(th, 'day'))
        pal = palette(th)
        keys = []
        for p in capy.POSES:
            img = capy.POSES[p][0](KEYFRAME[p])
            keys.append(with_z(img, 0) if p == 'sleep' else img)
        sheet(vdir, keys, list(capy.POSES), pal, f'mascot_sheet_{th}.png')
        Image.fromarray(pix.upscale(pix.to_rgb(sc.frame(5.0), pal), 3)).save(
            os.path.join(vdir, f'starting_soon_{th}.png'), optimize=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='D:/vvf-offload/overlay_packs/capybara')
    ap.add_argument('--title', default='STARTING|SOON')
    ap.add_argument('--username', default='username')
    ap.add_argument('--theme', default='autumn')
    ap.add_argument('--only', default='')
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    pal = palette(a.theme)
    if a.only in ('', 'mascot'):
        mascot(a.out, pal, a.theme)
    if a.only in ('', 'scene'):
        render_scene(a.out, pal, tuple(a.title.split('|')), a.username, sky=SKY_LAYOUT.get(a.theme, 'day'))
    if a.only in ('', 'variants'):
        variants(a.out)


if __name__ == '__main__':
    main()
