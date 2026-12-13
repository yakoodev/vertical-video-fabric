"""Образец прозрачного оверлея: рамка вебки 640×360 с Плюшкой на верхнем крае. Петля 5 с, webm VP9 + альфа.
Заодно это проверка экспорта: файл декодируется обратно и считается доля прозрачных пикселей.

    .venv/Scripts/python.exe tools/overlay_packs/kitten/demo_overlay.py [--palette cream_rose] [--username @username]
"""
from __future__ import annotations

import argparse
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riso import PALETTES, Canvas, Pen, Textures, affine, hexc  # noqa: E402
from kitten import kitten  # noqa: E402
from kit import frame_rect, label  # noqa: E402
from poses_extra import PERCH_Y  # noqa: E402
from export import contact_sheet, preview_on_bg, render_loop, save_png, verify_alpha  # noqa: E402

W, H = 760, 700
LW = 4.2
LOOP = 5.0
N = int(LOOP * 12)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--palette", default="cream_rose")
    ap.add_argument("--username", default="@username")
    ap.add_argument("--out", default="D:/vvf-offload/overlay_packs/kitten")
    a = ap.parse_args()
    pal = PALETTES[a.palette]
    tex = Textures(W, H, pal, seed=4, variants=3)

    def draw(d):
        t = d / 12.0
        tex.use(d % 3)
        cv = Canvas(tex, opaque=False)
        pen = Pen(cv, d, LW, amp=1.0)
        fr = frame_rect(pen, 60, 236, 640, 360, "cam")
        P = dict(eyes="open", mouth="w", kick=math.sin(2 * math.pi * t / 2.5), tail=8 * math.sin(2 * math.pi * t / 5),
                 head_rot=-3 + 3 * math.sin(2 * math.pi * t / 5), breath=math.sin(2 * math.pi * t / 2.5), look=(-3, 6))
        for b in (1.5, 3.9):
            if b <= t < b + 0.09 or b + 0.25 <= t < b + 0.34:
                P["eyes"] = "half"
            elif b + 0.09 <= t < b + 0.25:
                P["eyes"] = "closed"
        s = 0.26
        kitten(pen, affine(sx=s, tx=500 - 512 * s, ty=fr["top"] + 6 - PERCH_Y * s), "perch", P)
        label(pen, 84, 596, a.username, "nick", h=70, font=True)
        return cv.rgba8()

    sfx = "" if a.palette == "cream_rose" else "_" + a.palette
    webm = os.path.join(a.out, f"sample_webcam_frame{sfx}.webm")
    paper = tuple(int(c * 255) for c in hexc(pal.paper))
    save_png(draw(0), os.path.join(a.out, f"sample_webcam_frame{sfx}.png"))
    render_loop(draw, N, webm, alpha=True, bleed_color=paper)
    print(verify_alpha(webm))
    preview_on_bg(webm, os.path.join(a.out, f"sample_webcam_frame{sfx}_preview.mp4"))
    contact_sheet(webm, os.path.join(a.out, f"sample_webcam_frame{sfx}_sheet.jpg"), every_s=1.0, cols=5, width=480)


if __name__ == "__main__":
    main()
