"""Лист-образец набора: надписи, кит, значки, мелочи и все позы Плюшки на одном листе.

    .venv/Scripts/python.exe tools/overlay_packs/kitten/kit_sheet.py [--palette cream_rose] [--out D:/vvf-offload/overlay_packs/kitten]
"""
from __future__ import annotations

import argparse
import os
import sys

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riso import PALETTES, Canvas, Pen, Textures, affine  # noqa: E402
from kitten import kitten  # noqa: E402
from lettering import block, letter  # noqa: E402
from kit import (ICONS, fish, frame_rect, frame_round, icon, label, mug, panel, paw_button, paw_print,  # noqa: E402
                 pill_button, pompom, snowflake, stitched_heart, strip, tape, yarn_ball)
from mascot import POSES, LABELS  # noqa: E402

W, H = 2600, 3560
LW = 4.6


def head(pen, text, y):
    letter(pen, text, 70, y, 30, style="pen", key="h/" + text, ink="accent", lw=LW * 1.15)
    pen.stroke("hl/" + text, [(70, y + 22), (700, y + 25), (1300, y + 21), (W - 70, y + 24)], ink="rose")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--palette", default="cream_rose")
    ap.add_argument("--out", default="D:/vvf-offload/overlay_packs/kitten")
    a = ap.parse_args()
    pal = PALETTES[a.palette]
    tex = Textures(W, H, pal, seed=3)
    cv = Canvas(tex, opaque=True)
    pen = Pen(cv, 0, LW, amp=1.05)

    # ---- надписи
    head(pen, "1. lettering - fat and pen, drawn by hand", 80)
    letter(pen, "abcdefghijklm", 70, 250, 84, key="a1")
    letter(pen, "nopqrstuvwxyz", 70, 440, 84, key="a2")
    letter(pen, "0123456789 !?.:-'", 1500, 250, 70, key="a3", fill="accent")
    letter(pen, "abcdefghijklmnopqrstuvwxyz 0123456789 !?.,:-'_+/", 1500, 350, 26, style="pen", key="a4")
    rows = [
        (600, [("starting soon", dict(shadow=("line", 0.28))), ("be right back", {}),
               ("stream ending", dict(fill_tint=0.5))]),
        (722, [("offline", dict(fill=None)), ("just chatting", dict(fill="accent")),
               ("new follower", dict(shadow=("line", 0.28))), ("raid!", dict(fill=None, shadow=("rose", 0.6)))]),
        (844, [("new subscriber", {}), ("donation", dict(fill_tint=0.5)), ("cheers", dict(fill=None)),
               ("socials", {})]),
    ]
    for y, items in rows:
        x = 70
        for txt, kw in items:
            x += letter(pen, txt, x, y, 50, key="w/" + txt, **kw) + 50 * 0.30 + 64
    letter(pen, "about me   schedule   rules   donate   discord   thank you for watching   see you soon!", 70, 930, 28,
           style="pen", key="t9")

    # ---- рамки
    head(pen, "2. frames - the opening is cut out in alpha", 1000)
    frame_rect(pen, 100, 1140, 640, 330, "f1")
    letter(pen, "frame_rect  tint", 110, 1548, 22, style="pen", key="c1")
    frame_rect(pen, 860, 1140, 480, 330, "f2", tint=None, tapes=False)
    letter(pen, "frame_rect  solid", 870, 1548, 22, style="pen", key="c2")
    frame_round(pen, 1640, 1330, 150, "f3")
    letter(pen, "frame_round  ears", 1500, 1548, 22, style="pen", key="c3")
    frame_round(pen, 2180, 1320, 150, "f4", ears=False, tint=None)
    letter(pen, "frame_round  plain", 2060, 1548, 22, style="pen", key="c4")
    kitten(pen, affine(sx=0.17, tx=560 - 512 * 0.17, ty=1114 + 5 - 800 * 0.17), "perch",
           dict(eyes="open", mouth="w", head_rot=-4, kick=0.7, look=(-3, 6), tail=6), key="kf")
    kitten(pen, affine(sx=0.3, tx=1100 - 512 * 0.3, ty=1470 + 2 - 600 * 0.3), "peek",
           dict(eyes="open", look=(6, -6), head_rot=3), key="kp")

    # ---- плашки и панели
    head(pen, "3. labels, twitch panels 320, strips, buttons", 1620)
    label(pen, 90, 1690, "@username", "l1", font=True)
    label(pen, 470, 1690, "live now", "l2")
    label(pen, 800, 1702, "top donator", "l3", h=70, tape_on=False)
    for i, (txt, deco, kw) in enumerate((("about me", "paw", {}), ("schedule", "clock", {}), ("rules", "yarn", {}),
                                         ("donate", "coin", {}), ("socials", "heart", dict(tint=None)),
                                         ("discord", "bubble", {}), ("youtube", "play", {}))):
        panel(pen, 90 + (i % 4) * 345, 1830 + (i // 4) * 118, txt, f"p{i}", deco=deco, **kw)
    panel(pen, 1480, 1700, "about me", "pbig", w=640, h=180)
    panel(pen, 1480, 1900, "schedule", "pbig2", w=640, h=180, deco="clock", text_fill="rose")
    strip(pen, 90, 2090, 1100, 64, "s1")
    letter(pen, "new follower: plushka", 140, 2090 + 41, 21, style="pen", key="s1t")
    icon(pen, "heart", 1140, 2122, 34, key="s1h")
    paw_button(pen, 2260, 1790, 150, "pb")
    pill_button(pen, 2170, 1900, "follow", "pl1")
    pill_button(pen, 2170, 1990, "discord", "pl2", tint=None)
    pill_button(pen, 1250, 2086, "subscribe", "pl3")

    # ---- значки и мелочи
    head(pen, "4. icons - no brand logos - and small bits", 2240)
    for i, n in enumerate(ICONS):
        icon(pen, n, 120 + i * 118, 2340, 76)
        letter(pen, n, 120 + i * 118, 2420, 15, style="pen", key="ic" + n, anchor="c", lw=LW * 0.8)
    yarn_ball(pen, 1560, 2350, 54, "y1", thread=[(1520, 2386), (1490, 2420), (1550, 2440), (1640, 2424)])
    fish(pen, 1740, 2350, 1.2, "fi", rot=-10)
    snowflake(pen, 1880, 2340, 76, "sn1")
    snowflake(pen, 1950, 2300, 38, "sn2", rot=20)
    snowflake(pen, 1965, 2385, 24, "sn3")
    for i in range(3):
        paw_print(pen, f"pp{i}", 2040 + i * 62, 2350 + (14 if i % 2 else 0), 1.0, rot=-10 + i * 8)
    stitched_heart(pen, 2290, 2345, 110, "h1")
    stitched_heart(pen, 2395, 2310, 58, "h2", ink="accent", rot=12)
    stitched_heart(pen, 2440, 2390, 76, "h3", tint=0.35)
    pompom(pen, 2540, 2400, 16, "pm", string=(2532, 2300))
    tape(pen, "tp", 1420, 2440)
    mug(pen, 1420, 2400, "mg", s=0.55)

    # ---- позы
    head(pen, "5. plushka - poses and emote faces", 2520)
    n = len(POSES)
    cell = 350
    for i, (name, pose, P) in enumerate(POSES):
        cx = 60 + (i % 7) * cell
        cy = 2560 + (i // 7) * (cell + 110)
        kitten(pen, affine(sx=cell / 1024 * 0.96, tx=cx + 8, ty=cy + 6), pose, P, key="k" + name)
        letter(pen, LABELS.get(name, name), cx + cell / 2, cy + cell + 44, 20, style="pen", key="kl" + name, anchor="c")
    letter(pen, "one line weight " + str(LW) + " px   12 drawings per second   paper + rose + line + one accent",
           70, H - 40, 20, style="pen", key="foot", ink="rose")
    fn = os.path.join(a.out, "kit_sheet%s.png" % ("" if a.palette == "cream_rose" else "_" + a.palette))
    Image.fromarray(cv.rgb8(), "RGB").save(fn, optimize=True)
    print("saved", fn)


if __name__ == "__main__":
    main()
