"""'Starting soon' scene, 1920x1080, seamless 10 s loop, paper cut-out stop-motion.

Character drawings are on twos (15 per second), background boil on threes (10 per second).
Every drawing re-places the paper pieces with a tiny random jitter, like hand-animated cut-outs.

usage:
  python scene_starting.py --username "username" --title "starting soon" [--palette pond]
                           [--out D:/vvf-offload/overlay_packs/frog] [--still 4.9] [--workers 6]
"""
import argparse
import math
import os
import subprocess
import sys
import time

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paper import Piece, Shape, T, R, S, place, to_u8, mix, get_font, tex_patch, catmull  # noqa: E402
from palette import palette  # noqa: E402
from frog import Frog, EYE  # noqa: E402

W, H, FPS, DUR = 1920, 1080, 30, 10.0
NF = int(FPS * DUR)
OUT = r"D:\vvf-offload\overlay_packs\frog"

# ------------------------------------------------------------------ editable text (also CLI flags)
CFG = dict(username="username", title="starting soon", palette="pond")

FROG_BASE = (420.0, 905.0)
FROG_SCALE = .78
FLOAT_AT = (905.0, 872.0)
TITLE_FONT = "Rubik-Black.ttf"
LABEL_FONT = "Rubik-Bold.ttf"


def ease_out(x):
    return 1 - (1 - x) ** 3


def q(v, step):
    return round(v / step) * step


# ===================================================================== scene build
class Scene:
    def __init__(self, cfg):
        self.cfg = cfg
        P = self.P = palette(cfg["palette"])
        self.frog = Frog(P, seed=100)
        self.seed = 2000
        self._build_static()
        self._build_dynamic()

    def pc(self, shape, slot, **kw):
        self.seed += 1
        col = self.P[slot] if isinstance(slot, str) else slot
        return Piece(shape, col, seed=self.seed, **kw)

    # ---------------------------------------------------------------- static sheets (taped down)
    def _build_static(self):
        P = self.P
        cv = np.zeros((H, W, 4), np.float32)
        sky = np.empty((H, W, 3), np.float32)
        sky[...] = P["cream"]
        sky *= (1 + tex_patch(H, W, np.random.default_rng(1)) * 1.2)[..., None]
        cv[..., :3] = sky
        cv[..., 3] = 1
        rng = np.random.default_rng(5)
        # low sun: one torn disc of warmer paper, half sunk behind the tree line, a cloud strip crosses it
        sun = mix(P["cream"], P["accent"], .30)
        place(cv, self.pc(Shape().circle(760, 262, 128), sun, style="torn", lift=3,
                          rim=mix(P["cream"], np.ones(3), .6)), 1.0, T(0, 0))
        # flat torn clouds: a slightly darker cream sheet, white torn core showing
        for (cx, cy, ln) in ((330, 120, 420), (1180, 80, 300), (1560, 196, 520), (850, 236, 330)):
            sh = Shape().rect(cx - ln / 2, cy, cx + ln / 2, cy + 26)
            for k in range(3):
                sh.ellipse(cx - ln / 4 + k * ln / 4 + rng.uniform(-20, 20), cy + 6, ln * rng.uniform(.12, .2),
                           rng.uniform(18, 30))
            place(cv, self.pc(sh, "cream", style="torn", lift=4, shade=-.07, rim=mix(P["cream"], np.ones(3), .5)),
                  1.0, T(0, 0))
        # three far birds, hand-snipped ticks (different sizes, not a stamp)
        for (bx, by, k, tilt) in ((1326, 150, 1.0, -6), (1392, 128, .72, 8), (1268, 196, .58, -14)):
            b = Shape().stroke([(-30 * k, -6 * k), (-13 * k, -15 * k), (0, 0)], 3, 7.5 * k)
            b.stroke([(0, 0), (15 * k, -17 * k), (34 * k, -10 * k)], 7.5 * k, 3)
            place(cv, self.pc(b, "moss_dk", lift=2, emboss=.3), 1.0, T(bx, by) @ R(tilt))
        # far tree line (sage), soft bumps
        sh = Shape().rect(-40, 330, W + 40, 520)
        x = -40
        while x < W + 60:
            r = rng.uniform(38, 78)
            sh.circle(x, 352 - rng.uniform(0, 46) + r * .2, r)
            x += r * rng.uniform(1.0, 1.5)
        place(cv, self.pc(sh, "sage", style="torn", lift=5, rim=mix(P["cream"], np.ones(3), .3)), 1.0, T(0, 0))
        # near bank (moss_dk) lower, flatter bushes
        sh = Shape().rect(-40, 405, W + 40, 520)
        x = -30
        while x < W + 60:
            r = rng.uniform(22, 46)
            sh.ellipse(x, 412 - rng.uniform(0, 20), r * 1.4, r * .8)
            x += r * rng.uniform(1.6, 2.4)
        place(cv, self.pc(sh, "moss_dk", style="torn", lift=6, rim=mix(P["moss_dk"], P["cream"], .55)), 1.0,
              T(0, 0))
        # water sheet
        sh = Shape().rect(-40, 446, W + 40, H + 40)
        place(cv, self.pc(sh, "deep", style="torn", lift=9, rim=mix(P["deep"], P["cream"], .6), tex=1.3), 1.0,
              T(0, 0))
        # long calm water bands (darker / lighter sheets), torn
        for y, x0, x1, slot, sd in ((560, -40, 760, "water", 0), (700, 1250, W + 40, "water", 0),
                                    (1010, -40, 1100, "water", .06)):
            sh = Shape().rect(x0, y, x1, y + 26).ellipse(x1, y + 13, 30, 13)
            place(cv, self.pc(sh, slot, style="torn", lift=3, shade=sd), 1.0, T(0, 0))
        self.static = cv

    # ---------------------------------------------------------------- pieces that move / boil
    def _build_dynamic(self):
        P = self.P
        rng = np.random.default_rng(9)
        # ripple strips: 3 replacement cuts each -> boiling water
        self.ripples = []
        spots = [(140, 610, 190), (620, 655, 120), (1080, 600, 230), (1640, 640, 150), (300, 770, 140),
                 (1500, 790, 260), (760, 960, 180), (1250, 1000, 140), (1780, 930, 120), (90, 1040, 120),
                 (1060, 760, 90)]
        for i, (x, y, ln) in enumerate(spots):
            vs = []
            for k in range(3):
                l2 = ln * rng.uniform(.8, 1.1)
                xo = rng.uniform(-10, 10)
                pts = [(x + xo - l2 / 2, y + rng.uniform(-2, 2)), (x + xo, y + rng.uniform(-3, 3)),
                       (x + xo + l2 / 2, y + rng.uniform(-2, 2))]
                vs.append(self.pc(Shape().stroke(pts, 6.5, 5), "water", lift=2, shade=.12, emboss=.5))
            self.ripples.append(vs)
        # far lily pads
        self.pads = []
        for (x, y, rx, slot, notch) in ((960, 488, 40, "sage", 200), (720, 520, 50, "moss", 300),
                                        (1590, 990, 120, "moss", 215), (1030, 1050, 70, "sage", 300)):
            self.pads.append(((x, y), self.pad(x, y, rx, rx * .34, notch, slot), rng.uniform(0, 6)))
        self.far_flower = self.flower(1625, 978, .62)
        # reeds / cattails at the bank, left and right
        self.reeds = []
        for (x, y, hgt, lean, cat) in ((70, 520, 300, -4, True), (110, 520, 230, 6, False),
                                       (1850, 520, 330, 5, True), (1810, 520, 250, -7, False),
                                       (1880, 520, 200, 12, False), (36, 520, 190, -12, False)):
            self.reeds.append(self.reed(x, y, hgt, lean, cat))
        # frog's pad + near flower
        fx, fy = FROG_BASE
        self.frog_pad = self.pad(fx, fy + 4, 270, 82, 300, "sage", veins=True)
        self.near_flower = self.flower(fx + 270, fy + 30, 1.0)
        # foreground grass, bottom-left
        g = Shape()
        for i in range(9):
            x0 = -20 + i * 34 + rng.uniform(-8, 8)
            h = rng.uniform(110, 230) * (1 - i / 14)
            g.stroke([(x0, H + 20), (x0 + rng.uniform(4, 20), H - h * .55), (x0 + rng.uniform(18, 46), H - h)],
                     24, 4)
        self.fg_grass = self.pc(g, "moss_dk", lift=10, shade=-.05)
        g2 = Shape()
        for i in range(6):
            x0 = W - 210 + i * 40 + rng.uniform(-8, 8)
            h = rng.uniform(80, 170)
            g2.stroke([(x0, H + 20), (x0 - rng.uniform(4, 14), H - h * .55), (x0 - rng.uniform(16, 40), H - h)],
                      22, 4)
        self.fg_grass2 = self.pc(g2, "moss", lift=10, shade=-.08)
        # float (bobber) + rings
        fl = Shape().circle(0, -6, 14).rect(-20, -6, 20, 30, mode="sub").stroke([(0, -18), (0, -34)], 4.5, 3.5)
        self.float_top = self.pc(fl, "accent", lift=4)
        self.float_band = self.pc(Shape().ellipse(0, -3, 14, 6), "cream", lift=2)
        self.rings = []
        for k, (rx, ry) in enumerate(((26, 7), (44, 11), (64, 15))):
            sh = Shape().ellipse(0, 0, rx, ry).ellipse(0, 0, rx - 4, ry - 2.6, mode="sub")
            self.rings.append(self.pc(sh, "water", lift=1, shade=.35 - k * .1, emboss=.3))
        # title letters + label
        self._build_title()
        self._build_label()
        # dragonfly
        self._build_dragonfly()

    def pad(self, cx, cy, rx, ry, notch, slot, veins=False):
        a0, a1 = math.radians(notch - 11), math.radians(notch + 11)
        sh = Shape().ellipse(cx, cy, rx, ry)
        k = 1.4
        sh.poly([(cx, cy), (cx + math.cos(a0) * rx * k, cy + math.sin(a0) * ry * k),
                 (cx + math.cos(a1) * rx * k, cy + math.sin(a1) * ry * k)], mode="sub")
        pieces = [self.pc(sh, slot, lift=5)]
        if veins:
            v = Shape()
            for ang in range(int(notch) + 30, int(notch) + 340, 36):
                a = math.radians(ang)
                v.stroke([(cx + math.cos(a) * rx * .12, cy + math.sin(a) * ry * .12),
                          (cx + math.cos(a) * rx * .8, cy + math.sin(a) * ry * .8)], 5, 3, smooth=False)
            pieces.append(self.pc(v, slot, lift=1, shade=-.14, emboss=.3))
        return pieces

    def flower(self, cx, cy, s):
        def petal(ang, ln, wd):
            a = math.radians(ang - 90)
            ux, uy = math.cos(a), math.sin(a)
            px, py = -uy, ux
            return [(cx, cy), (cx + ux * ln * .5 + px * wd, cy + uy * ln * .5 + py * wd),
                    (cx + ux * ln, cy + uy * ln), (cx + ux * ln * .5 - px * wd, cy + uy * ln * .5 - py * wd)]
        back = Shape()
        for ang in (-78, -46, -16, 16, 46, 78):
            back.spline(petal(ang, 74 * s, 20 * s), n=10)
        front = Shape()
        for ang in (-58, -24, 8, 40):
            front.spline(petal(ang, 60 * s, 18 * s), n=10)
        base = Shape().ellipse(cx, cy + 4 * s, 46 * s, 14 * s)
        ctr = Shape().ellipse(cx + 2 * s, cy - 14 * s, 13 * s, 8 * s)
        return [self.pc(base, "moss_dk", lift=3), self.pc(back, "accent", lift=4, shade=-.1),
                self.pc(front, "accent", lift=5, shade=.06), self.pc(ctr, "cream", lift=2, shade=-.05)]

    def reed(self, x, y, hgt, lean, cat):
        tip = (x + lean * hgt / 40, y - hgt)
        st = Shape().stroke([(x, y + 10), (x + lean * hgt / 120, y - hgt * .5), tip], 12, 4)
        pcs = [self.pc(st, "moss_dk" if cat else "moss", lift=4, shade=-.04 if cat else -.1)]
        if cat:
            hx, hy = x + lean * hgt / 48, y - hgt * .78
            pcs.append(self.pc(Shape().ellipse(hx, hy, 13, 40, lean * .6), "deep", lift=4, shade=.35))
        return (x, y, pcs)

    def _build_title(self):
        words = self.cfg["title"].split()
        lines = [words[0], " ".join(words[1:])] if len(words) > 1 else [words[0]]
        size = 182
        f = get_font(TITLE_FONT, size)
        rng = np.random.default_rng(31)
        self.letters = []
        y = 610
        x_starts = [1000, 1170]
        for li, line in enumerate(lines):
            x = x_starts[min(li, 1)]
            for ch in line:
                if ch == " ":
                    x += size * .28
                    continue
                g = "\u0131" if ch == "i" else ch
                adv = f.getlength(g)
                sh = Shape().glyphs(g, TITLE_FONT, size, 0, 0)
                pcs = [self.pc(sh, "cream", lift=9, emboss=1.2)]
                if ch == "i":                          # the dot of the i is a lily bud
                    bx, by = adv / 2, -128
                    bud = Shape().spline([(bx + 2, by - 40), (bx + 22, by - 6), (bx, by + 16), (bx - 21, by - 6)], n=10)
                    pcs.append(self.pc(Shape().spline([(bx - 2, by + 6), (bx - 30, by - 2), (bx - 26, by + 12)],
                                                      n=8), "sage", lift=4))
                    pcs.append(self.pc(bud, "accent", lift=6))
                self.letters.append(dict(pcs=pcs, x=x, y=y + rng.uniform(-7, 7), rot=rng.uniform(-3.2, 3.2),
                                         piv=(adv / 2, -size * .32)))
                x += adv + size * .012
            y += 172

    def _build_label(self):
        name = self.cfg["username"]
        size = 46
        f = get_font(LABEL_FONT, size)
        tw = f.getlength(name)
        w, h = tw + 110, 78
        x0, y0 = 0.0, 0.0
        tag = Shape().spline([(x0 + 10, y0 + 4), (x0 + w / 2, y0 - 2), (x0 + w - 8, y0 + 3), (x0 + w + 2, y0 + h / 2),
                              (x0 + w - 6, y0 + h - 2), (x0 + w / 2, y0 + h + 2), (x0 + 6, y0 + h - 3),
                              (x0 - 4, y0 + h / 2)], n=10)
        self.label = dict(
            pcs=[self.pc(tag, "sage", lift=8),
                 self.pc(Shape().glyphs(name, LABEL_FONT, size, 70, h / 2 + 16), "deep", lift=0, emboss=0, tex=.4),
                 *self.pad(36, h / 2, 19, 15, 310, "moss")],
            x=1188, y=852, rot=-2.2, piv=(w / 2, h / 2))

    def _build_dragonfly(self):
        ab = Shape().stroke([(0, 0), (50, 3), (104, 9)], 11, 5)
        for k in range(5):
            xk = 24 + k * 16
            ab.stroke([(xk, -8), (xk + 2, 10)], 2.2, 2.2, mode="sub", smooth=False)
        body = Shape().ellipse(-6, -1, 18, 12, 4).circle(-28, -4, 11)
        self.df_body = [self.pc(ab, "sage", lift=6, shade=.04), self.pc(body, "sage", lift=6, shade=-.16),
                        self.pc(Shape().circle(-31, -7, 6.5), "deep", lift=2)]
        vel = mix(self.P["cream"], np.ones(3), .3)
        up = Shape().ellipse(4, -34, 11, 40, 24).ellipse(-12, -30, 10, 36, -14)
        dn = Shape().ellipse(18, -16, 9, 42, 64).ellipse(-22, -14, 9, 38, -60)
        self.df_wings = [self.pc(up, vel, lift=5, opacity=.62, emboss=.5, tex=1.5),
                         self.pc(dn, vel, lift=5, opacity=.62, emboss=.5, tex=1.5)]

    # ===================================================================== timeline
    DF_KEYS = [(0.0, (-240, 40)), (2.3, (2080, 230)), (2.75, (1720, 300)), (3.1, (1570, 226)),
               (3.5, (1360, 330)), (3.85, (1180, 280)), (4.25, (900, 400)), (4.6, (760, 560)),
               (4.93, (760, 560)), (5.25, (700, 250)), (5.6, (520, 150)), (5.95, (296, 224)),
               (6.4, (130, 120)), (6.8, (-180, 40)), (10.0, (-240, 40))]

    def dragonfly_at(self, t):
        ks = self.DF_KEYS
        for (t0, p0), (t1, p1) in zip(ks, ks[1:]):
            if t0 <= t < t1:
                u = (t - t0) / (t1 - t0)
                m = ease_out(min(1.0, u / .45))           # dart, then hover
                return (p0[0] + (p1[0] - p0[0]) * m, p0[1] + (p1[1] - p0[1]) * m), (p1[0] - p0[0])
        return ks[-1][1], 0

    def frog_pose(self, t, df):
        base = dict(lids=(.52, .46), look=(.45, .55), mouth="smirk")
        pose = dict(base)

        def blink(tb, n=2):
            return tb <= t < tb + n * 2 / FPS
        # where is the dragonfly relative to the eyes (canvas)
        ex = FROG_BASE[0]
        ey = FROG_BASE[1] - 458 * FROG_SCALE
        dx, dy = df[0] - ex, df[1] - ey
        d = math.hypot(dx, dy) + 1e-6
        look_df = (max(-1, min(1, dx / d * 1.1)), max(-1, min(1, dy / d * 1.1)))
        if 2.85 <= t < 4.6:
            pose.update(look=look_df, lids=(.2, .16) if t >= 2.98 else (.36, .3))
            pose["head"] = dict(rot=-2, dy=-4)
        elif 4.47 <= t < 4.6:                              # sinks: something is coming
            pose.update(look=look_df, lids=(.4, .36), mouth="flat", puff=.4)
            pose["root_M"] = R(-3)
            pose["head"] = dict(rot=-2, dy=6)
            pose["body"] = dict(sy=.97, sx=1.02)
            pose["armR"] = dict(rot=3)
        elif 4.6 <= t < 4.87:                              # wind-up: rocked back, cheeks full, aiming
            deep = t >= 4.72
            pose.update(look=look_df, lids=(.6, .5), mouth="pucker", puff=1.0 if deep else .8)
            pose["root_M"] = R(-10 if deep else -8)
            pose["head"] = dict(rot=-7, dy=12, dx=-8)
            pose["body"] = dict(sy=.94, sx=1.05)
            pose["armR"] = dict(rot=9)
            pose["armL"] = dict(rot=10)
            pose["foreL"] = dict(rot=-14)
            pose["stail"] = dict(rot=14)
        elif 4.87 <= t < 5.27:                             # SNAP: whole body thrown after the tongue
            i = int((t - 4.87) * 15 + 1e-6)
            k = {0: .55, 1: 1.0, 2: 1.0, 3: .5, 4: .2}.get(i, 0)
            lean = {0: 9, 1: 11, 2: 9, 3: 5, 4: 2}.get(i, 0)
            pose.update(look=(.9, -.6), lids=(.1, .06), mouth="open")
            pose["root_M"] = R(lean)
            pose["head"] = dict(rot=-4, dy=-12 if i < 3 else -5, dx=10)
            pose["body"] = dict(sy=1.05 if i < 3 else 1.01, sx=.97 if i < 3 else 1.0)
            pose["armR"] = dict(rot=-lean)
            pose["armL"] = dict(rot=-8)
            pose["stail"] = dict(rot=-16 if i < 3 else -6)
            hx, hy = self._to_head(self.DF_KEYS[7][1], pose)   # where it hovered
            sx, sy = 10.0, -312.0
            pose["tongue"] = (sx + (hx - sx) * k, sy + (hy - sy) * k)
        elif 5.27 <= t < 6.9:                              # missed: wide eyes follow it
            if t < 5.87:
                pose.update(look=look_df, lids=(0, 0), mouth="o")
            else:                                          # ...and the lids sink: not impressed
                pose.update(look=(look_df[0], max(look_df[1], .2)), lids=(.5, .46) if t >= 5.94 else (.3, .26),
                            mouth="flat")
            pose["head"] = dict(rot=-1 if t < 6 else -3, dy=-3)
        elif 6.9 <= t < 8.35:                              # deadpan to camera
            pose.update(look=(0, .12), lids=(.64, .6), mouth="flat")
            if blink(7.75, 3):
                pose["lids"] = (1, 1)
        elif 8.35 <= t < 8.5:
            pose.update(look=(.25, .35), lids=(.58, .52))
        if blink(1.2) or blink(9.25):
            pose["lids"] = (1, 1)
        # breathing in 2 held poses, tail of scarf flutters on its own
        b = 1.0 if math.sin(2 * math.pi * t / 2.5) > 0 else 1.012
        pose.setdefault("body", {})
        pose["body"] = dict(pose["body"], sy=pose["body"].get("sy", 1.0) * b)
        pose.setdefault("stail", dict(rot=[0, 2.5, -1.5, 1][int(t * 10 / 3) % 4]))
        pose["hide"] = ()
        return pose

    def _to_head(self, canvas_pt, pose=None):
        """canvas point -> head-local design coords (undoing the pose's root lean and head offset)."""
        v = np.array([(canvas_pt[0] - FROG_BASE[0]) / FROG_SCALE, (canvas_pt[1] - FROG_BASE[1]) / FROG_SCALE, 1.0])
        if pose:
            hp = pose.get("head", {})
            pv = self.frog.pivot["head"]
            Wh = pose.get("root_M", np.eye(3)) @ T(pv[0] + hp.get("dx", 0), pv[1] + hp.get("dy", 0))                 @ R(hp.get("rot", 0)) @ T(-pv[0], -pv[1])
            v = np.linalg.inv(Wh) @ v
        return float(v[0]), float(v[1])

    # ===================================================================== draw one frame
    def frame(self, f):
        t2 = (f // 2) * 2 / FPS          # character time (twos)
        t3 = (f // 3) * 3 / FPS          # background time (threes)
        j2 = np.random.default_rng(10_000 + f // 2)
        j3 = np.random.default_rng(20_000 + f // 3)
        cv = self.static.copy()

        def jit(rng, a=.7, r=.35):
            return T(rng.normal(0, a), rng.normal(0, a)) , rng.normal(0, r)

        def put(p, M, rng=None, a=.7, r=.35, piv=(0, 0)):
            if rng is not None:
                Tj, rj = jit(rng, a, r)
                M = Tj @ M @ T(piv[0], piv[1]) @ R(rj) @ T(-piv[0], -piv[1])
            place(cv, p, 1.0, M)
        # ripples boil
        for i, vs in enumerate(self.ripples):
            put(vs[(f // 3 + i) % 3], T(0, 0), j3, .4, 0)
        # far pads bob on threes
        for (c, pcs, ph) in self.pads:
            dy = round(2 * math.sin(2 * math.pi * t3 / 5 + ph))
            Mi = T(0, dy)
            for p in pcs:
                put(p, Mi, j3, .5, .2, piv=c)
            if c == (1590, 990):
                for p in self.far_flower:
                    put(p, Mi, j3, .5, .3, piv=c)
        # reeds sway in held poses
        for (x, y, pcs) in self.reeds:
            rot = q(1.6 * math.sin(2 * math.pi * t3 / 5 + x * .01), .8)
            for p in pcs:
                put(p, T(x, y) @ R(rot) @ T(-x, -y), j3, .4, .2, piv=(x, y))
        # title letters: boil on twos + one hop wave per loop
        for i, L in enumerate(self.letters):
            th = .35 + i * .075
            dyh = 0
            if th <= t2 < th + 2 / 15:
                dyh = -16
            elif th + 2 / 15 <= t2 < th + 3 / 15:
                dyh = -6
            Mi = T(L["x"], L["y"] + dyh) @ T(*L["piv"]) @ R(L["rot"]) @ T(-L["piv"][0], -L["piv"][1])
            for p in L["pcs"]:
                put(p, Mi, j2, .8, .45, piv=L["piv"])
        Lb = self.label
        Mi = T(Lb["x"], Lb["y"]) @ T(*Lb["piv"]) @ R(Lb["rot"]) @ T(-Lb["piv"][0], -Lb["piv"][1])
        jt = np.random.default_rng(30_000 + f // 3)
        Tj, rj = jit(jt, .6, .3)
        for p in Lb["pcs"]:
            place(cv, p, 1.0, Tj @ Mi)
        # float + rings
        fx, fy = FLOAT_AT
        bob = [0, -2, -3, -1, 1, 2, 3, 1][int(t3 * 10 / 3) % 8]
        ring_i = int(t3 * 10 / 4) % 4
        if ring_i < 3:
            put(self.rings[ring_i], T(fx, fy + 4), j3, .3, 0)
        put(self.float_band, T(fx, fy + bob), j2, .4, 1.5)
        put(self.float_top, T(fx, fy + bob), j2, .4, 1.5)
        # frog pad
        for p in self.frog_pad:
            put(p, T(0, 0), j3, .4, .1, piv=FROG_BASE)
        # frog
        df, dfdx = self.dragonfly_at(t2)
        pose = self.frog_pose(t2, df)
        M = T(*FROG_BASE) @ S(FROG_SCALE)
        Wd = self.frog.draw(cv, pose, M, FROG_SCALE, j2)
        # fishing line: rod tip -> float, sagging thread (real thread, not paper)
        tip = (M @ Wd["rod"] @ np.array([self.frog.rod_tip[0], self.frog.rod_tip[1], 1.0]))[:2]
        end = np.array([fx, fy + bob - 34])
        mid = (tip + end) / 2 + np.array([-22, 30])
        line = catmull([tip, tip * .5 + mid * .5, mid, mid * .5 + end * .5, end], False, 10)
        self.thread(cv, line)
        # near flower in front of the pad
        for p in self.near_flower:
            put(p, T(0, 0), j3, .5, .3, piv=(FROG_BASE[0] + 270, FROG_BASE[1] + 30))
        # dragonfly
        if -100 < df[0] < W + 100:
            ang = max(-18, min(18, (0 if dfdx == 0 else 0)))
            tilt = 8 if 4.95 <= t2 < 5.35 else (-4 if dfdx < 0 else 4)
            Md = T(df[0], df[1]) @ R(tilt + ang) @ S(1.25 if dfdx <= 0 else -1.25, 1.25)
            for p in self.df_body:
                put(p, Md, j2, .5, .6)
            put(self.df_wings[(f // 2) % 2], Md, j2, .5, .6)
        # foreground grass
        put(self.fg_grass, T(0, 0), j3, .5, .1)
        put(self.fg_grass2, T(0, 0), j3, .5, .1)
        # lighting: one soft key from top-left + tiny stop-motion exposure flicker
        img = cv[..., :3]
        img *= self.light()[..., None] * (1 + np.random.default_rng(40_000 + f // 2).normal(0, .006))
        return to_u8(cv, bg=self.P["cream"])

    _light = None

    def light(self):
        if Scene._light is None:
            yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
            d = (xx / W * .55 + yy / H * .45)
            Scene._light = (1.035 - .085 * d ** 1.4).astype(np.float32)
        return Scene._light

    def thread(self, cv, pts):
        k = 8
        m = np.zeros((H, W), np.uint8)
        p = (np.asarray(pts) * k).round().astype(np.int32)
        cv2.polylines(m, [p], False, 255, 2, cv2.LINE_AA, 3)
        a = (m.astype(np.float32) / 255 * .85)[..., None]
        col = mix(self.P["cream"], np.ones(3, np.float32), .2)
        cv[..., :3] = cv[..., :3] * (1 - a) + col * a


# ===================================================================== rendering
_SCENE = None


def _init(cfg):
    global _SCENE
    _SCENE = Scene(cfg)


def _render(f):
    return f, _SCENE.frame(f)


def contact_sheet(frames, path, P):
    tw, th = 640, 360
    cols, rows = 5, 2
    sheet = np.full((rows * (th + 44) + 14, cols * (tw + 14) + 14, 3), 245, np.uint8)
    for i, (t, img) in enumerate(frames):
        r, c = divmod(i, cols)
        x, y = 14 + c * (tw + 14), 14 + r * (th + 44)
        sheet[y:y + th, x:x + tw] = cv2.resize(img, (tw, th), interpolation=cv2.INTER_AREA)
        cv2.putText(sheet, f"{t:.0f}s", (x + 4, y + th + 30), cv2.FONT_HERSHEY_SIMPLEX, .8, (40, 50, 45), 2,
                    cv2.LINE_AA)
    cv2.imwrite(path, cv2.cvtColor(sheet, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--username", default=CFG["username"])
    ap.add_argument("--title", default=CFG["title"])
    ap.add_argument("--palette", default=CFG["palette"])
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--still", type=float, nargs="*")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--name", default="starting_soon")
    a = ap.parse_args()
    cfg = dict(username=a.username, title=a.title, palette=a.palette)
    os.makedirs(a.out, exist_ok=True)
    if a.still:
        _init(cfg)
        for t in a.still:
            f = int(round(t * FPS))
            img = _SCENE.frame(f)
            cv2.imwrite(os.path.join(a.out, f"still_{t:05.2f}.png"), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
            print("still", t)
        return
    import multiprocessing as mp
    webm = os.path.join(a.out, a.name + ".webm")
    mp4 = os.path.join(a.out, a.name + "_tg.mp4")
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-",
           "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "28", "-row-mt", "1", "-deadline", "good", "-cpu-used", "2",
           "-pix_fmt", "yuv420p", "-an", webm,
           "-c:v", "libx264", "-crf", "21", "-preset", "slow", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
           "-an", mp4]
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    t0 = time.time()
    picks = []
    keys = []                       # unique drawings: (f//2, f//3)
    for f in range(NF):
        k = (f // 2, f // 3)
        if not keys or keys[-1][0] != k:
            keys.append((k, f))
    with mp.Pool(a.workers, initializer=_init, initargs=(cfg,)) as pool:
        it = pool.imap(_render, [f for _, f in keys], chunksize=2)
        cur = None
        ki = 0
        for f in range(NF):
            k = (f // 2, f // 3)
            if cur is None or cur[0] != k:
                _, img = next(it)
                cur = (k, img)
                ki += 1
            ff.stdin.write(cur[1].tobytes())
            if f % FPS == 0:
                picks.append((f / FPS, cur[1].copy()))
            if f % 30 == 0:
                print(f"frame {f}/{NF}  {time.time() - t0:.0f}s", flush=True)
    ff.stdin.close()
    ff.wait()
    contact_sheet(picks, os.path.join(a.out, a.name + "_sheet.jpg"), None)
    print("done", time.time() - t0, "s;", webm, os.path.getsize(webm) // 1024, "KB;", mp4,
          os.path.getsize(mp4) // 1024, "KB")


if __name__ == "__main__":
    main()
