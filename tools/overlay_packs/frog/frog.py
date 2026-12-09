"""The frog puppet: hand-placed cut-paper parts on pins (pivot joints) + replacement pieces (lids, mouths).

Design space: frog sits with its base at (0, 0), y grows down, ~560 units tall.
Character notes: heavy half-closed lids (unbothered, chill), horizontal frog pupils with a hole-punch glint,
asymmetric smirk, coral knitted scarf with fringe, fishing rod made of a twig with one leaf.
"""
import math

import numpy as np

from paper import Piece, Shape, T, R, S, place, mix, catmull

EYE = {"L": (-122.0, -458.0), "R": (122.0, -458.0)}
EYE_R = 57.0


def _mirror(pts):
    return [(-x, y) for x, y in pts]


class Frog:
    def __init__(self, pal, seed=100):
        self.pal = pal
        self.seed = seed
        self.parts = []          # (name, parent, pivot)
        self.pieces = {}         # name -> Piece or dict(variant -> Piece)
        self._lids = {}
        self._tongues = {}
        self._build()

    # -------------------------------------------------------------------- geometry
    def _add(self, name, parent, pivot, piece):
        self.parts.append((name, parent, pivot))
        self.pieces[name] = piece

    def _p(self, shape, slot, lift=5, style="cut", **kw):
        self.seed += 1
        return Piece(shape, self.pal[slot] if isinstance(slot, str) else slot, style=style, lift=lift,
                     seed=self.seed, **kw)

    def _build(self):
        P = self.pal
        # thighs (behind body) ------------------------------------------------
        for side, sg in (("L", -1), ("R", 1)):
            sh = Shape().spline([(sg * 70, -20), (sg * 150, -12), (sg * 238, -62), (sg * 262, -128),
                                 (sg * 236, -178), (sg * 170, -178), (sg * 95, -120), (sg * 60, -60)])
            self._add("thigh" + side, "root", (sg * 100, -60), self._p(sh, "moss", lift=4, shade=-.04))
            sp = Shape().ellipse(sg * 205, -118, 17, 11, sg * 30).ellipse(sg * 165, -150, 10, 7, sg * 10) \
                .ellipse(sg * 232, -80, 8, 6, 0)
            self._add("tspot" + side, "thigh" + side, (sg * 100, -60), self._p(sp, "moss_dk", lift=1.5, emboss=.6))
        # body ----------------------------------------------------------------
        body = Shape().spline([(0, -4), (140, -14), (196, -92), (184, -200), (136, -286), (0, -316),
                               (-136, -286), (-184, -200), (-196, -92), (-140, -14)])
        self._add("body", "root", (0, 0), self._p(body, "moss", lift=6))
        belly = Shape().spline([(0, -18), (92, -40), (118, -130), (92, -222), (0, -258), (-92, -222),
                                (-118, -130), (-92, -40)])
        self._add("belly", "body", (0, 0), self._p(belly, "cream", lift=3, shade=-.03))
        # feet -----------------------------------------------------------------
        for side, sg in (("L", -1), ("R", 1)):
            toes = [(sg * 232, -6), (sg * 196, 12), (sg * 150, 14)]
            sh = Shape().ellipse(sg * 158, -14, 44, 20, 0)
            sh.poly([(sg * 140, -24)] + toes + [(sg * 128, -4)])
            for tx, ty in toes:
                sh.stroke([(sg * 158, -14), (tx, ty)], 13, 10, smooth=False)
                sh.circle(tx, ty, 12)
            self._add("foot" + side, "root", (sg * 150, -10), self._p(sh, "moss", lift=4, shade=.03))
        # head -----------------------------------------------------------------
        head = Shape().ellipse(0, -362, 220, 106).circle(-122, -452, 80).circle(122, -452, 80)
        head.spline([(-150, -400), (0, -430), (150, -400), (0, -380)])
        self._add("head", "root", (0, -285), self._p(head, "moss", lift=7))
        ck = Shape().circle(-204, -346, 52).circle(204, -346, 52)
        self._add("cheeks", "head", (0, -340), self._p(ck, "moss", lift=5, shade=.06))
        hs = Shape().ellipse(-34, -412, 24, 15, 18).ellipse(24, -402, 12, 9, -10).ellipse(166, -356, 15, 10, 30) \
            .ellipse(-176, -380, 9, 7, 0).ellipse(150, -500, 10, 7, -20)
        self._add("hspots", "head", (0, -285), self._p(hs, "moss_dk", lift=1.5, emboss=.6))
        nos = Shape().ellipse(-24, -372, 8, 4.5, 8).ellipse(26, -372, 8, 4.5, -8)
        self._add("nostrils", "head", (0, -285), self._p(nos, "deep", lift=1, emboss=.3))
        for side in ("L", "R"):
            cx, cy = EYE[side]
            eb = Shape().circle(cx, cy, EYE_R)
            self._add("eye" + side, "head", (cx, cy), self._p(eb, "cream", lift=3))
            pu = Shape().ellipse(cx, cy + 2, 31, 17, 0)
            self._add("pupil" + side, "eye" + side, (cx, cy), self._p(pu, "deep", lift=2, emboss=.4))
            hl = Shape().circle(cx - 11, cy - 4, 6.5)
            self._add("glint" + side, "pupil" + side, (cx, cy),
                      Piece(hl, P["cream"], style="punch", lift=0, seed=self.seed, emboss=0, tex=.4))
            self._add("lid" + side, "eye" + side, (cx, cy), None)      # dynamic replacement
        # mouth variants -------------------------------------------------------------
        mouths = {}
        mouths["smirk"] = self._p(Shape().stroke([(-150, -334), (-82, -320), (0, -317), (78, -323), (136, -340),
                                                  (150, -356)], 10, 8), "deep", lift=1.5, emboss=.4)
        mouths["flat"] = self._p(Shape().stroke([(-140, -330), (-40, -324), (60, -325), (140, -331)], 9, 9),
                                 "deep", lift=1.5, emboss=.4)
        mouths["open"] = self._p(Shape().spline([(-120, -334), (0, -320), (120, -334), (92, -304), (0, -292),
                                                 (-92, -304)]), "deep", lift=1.5, emboss=.4)
        mouths["grin"] = self._p(Shape().spline([(-160, -338), (-80, -322), (0, -318), (80, -322), (160, -338),
                                                 (118, -300), (0, -288), (-118, -300)]), "deep", lift=1.5,
                                 emboss=.4)
        mouths["o"] = self._p(Shape().ellipse(18, -322, 17, 12, 0), "deep", lift=1.5, emboss=.4)
        mouths["pucker"] = self._p(Shape().stroke([(-30, -326), (4, -320), (40, -327)], 11, 10), "deep", lift=1.5,
                                   emboss=.4)
        self._add("mouth", "head", (0, -320), mouths)
        tongue = {"open": self._p(Shape().ellipse(10, -306, 46, 13, -3), "accent", lift=1.5, shade=-.05),
                  "grin": self._p(Shape().ellipse(16, -302, 60, 13, -2), "accent", lift=1.5, shade=-.05)}
        self._add("tongue_in", "head", (0, -320), tongue)
        # scarf --------------------------------------------------------------------------
        band = Shape().spline([(-182, -300), (-92, -284), (0, -279), (92, -284), (182, -300), (186, -262),
                               (92, -246), (0, -241), (-92, -246), (-186, -262)])
        self._add("scarf", "root", (0, -270), self._p(band, "accent", lift=5))
        rib = Shape()
        for x in (-150, -112, -74, -36, 2, 40, 112, 150):
            yb = -284 + abs(x) * abs(x) * .00042
            rib.stroke([(x, yb + 6), (x + 3, yb + 34)], 3.2, 3.2, smooth=False)
        self._add("sribs", "scarf", (0, -270), self._p(rib, "accent", lift=0, shade=-.2, emboss=0, tex=.5))
        tail_pts = [(48, -268), (98, -270), (128, -156), (74, -146)]
        tail = Shape().poly(tail_pts)
        for t in (.22, .42, .62, .80):
            x0 = 74 + (128 - 74) * t
            y0 = -146 + (-156 + 146) * t
            tail.stroke([(x0 - 4, y0 - 22), (x0, y0 + 4)], 4.5, 4.5, mode="sub", smooth=False)
        self._add("stail", "scarf", (72, -264), self._p(tail, "accent", lift=7))
        stripe = Shape().poly(tail_pts).poly([(40, -214), (140, -226), (140, -212), (40, -200)], mode="and")
        stripe2 = Shape().poly(tail_pts).poly([(40, -196), (140, -208), (140, -201), (40, -189)], mode="and")
        self._add("sstripe", "stail", (72, -264), self._p(stripe, "cream", lift=1.5, emboss=.5))
        self._add("sstripe2", "stail", (72, -264), self._p(stripe2, "cream", lift=1.5, emboss=.5))
        knot = Shape().spline([(50, -282), (86, -284), (100, -262), (84, -240), (52, -242), (42, -262)])
        self._add("sknot", "scarf", (72, -262), self._p(knot, "accent", lift=4, shade=.04))
        # arms: tapered upper arm, forearm with an elbow knob, hand on its own wrist pin ------------
        for side, sg in (("L", -1), ("R", 1)):
            up = Shape().stroke([(sg * 146, -246), (sg * 186, -204), (sg * 208, -150)], 50, 33)
            self._add("arm" + side, "root", (sg * 146, -240), self._p(up, "moss", lift=6, shade=.02))
            fo = Shape().circle(sg * 211, -149, 22)                       # elbow sticks out a little
            fo.stroke([(sg * 208, -150), (sg * 190, -114), (sg * 162, -90)], 35, 27)
            self._add("fore" + side, "arm" + side, (sg * 206, -150), self._p(fo, "moss", lift=6, shade=.05))
            wx, wy = sg * 160, -88
            ux, uy = -sg * .585, .811                                    # forearm direction at the wrist
            hands = {}
            for var, spread, lens, palm in (("rest", (-58, -22, 14, 50), (40, 42, 40, 36), 25),
                                            ("open", (-74, -27, 16, 60), (50, 60, 58, 46), 27)):
                cxh, cyh = wx + ux * 10, wy + uy * 10
                hd = Shape().circle(cxh, cyh, palm)
                for ang, ln in zip(spread, lens):
                    a = math.radians(ang * sg)
                    dx = ux * math.cos(a) - uy * math.sin(a)
                    dy = ux * math.sin(a) + uy * math.cos(a)
                    tx, ty = cxh + dx * ln, cyh + dy * ln
                    hd.stroke([(cxh, cyh), (tx, ty)], 13, 9, smooth=False)
                    hd.circle(tx, ty, 11.5 if var == "open" else 10.5)
                hands[var] = self._p(hd, "moss", lift=6, shade=.07)
            self._add("hand" + side, "fore" + side, (wx, wy), hands)
        # rod (held in right hand; drawn under the right forearm) -------------------------------------
        rod = Shape().stroke([(130, -40), (300, -250), (470, -470), (560, -590)], 15, 5)
        rod.stroke([(306, -258), (290, -300)], 4, 3, smooth=False)
        self.rod_tip = (560.0, -590.0)
        self._add("rod", "foreR", (152, -80), self._p(rod, "cream", lift=8, emboss=.8, shade=-.2))
        leaf = Shape().spline([(290, -300), (262, -330), (250, -366), (284, -340)], n=10)
        self._add("rleaf", "rod", (290, -300), self._p(leaf, "sage", lift=3))
        # draw order
        order = ["thighL", "thighR", "tspotL", "tspotR", "body", "belly", "footL", "footR", "head", "cheeks",
                 "hspots",
                 "nostrils", "eyeL", "eyeR", "pupilL", "pupilR", "glintL", "glintR", "lidL", "lidR", "mouth",
                 "tongue_in", "scarf", "sribs", "stail", "sstripe", "sstripe2", "sknot", "armL", "armR",
                 "rod", "rleaf", "foreL", "foreR", "handL", "handR"]
        self.order = order
        self.parent = {n: p for n, p, _ in self.parts}
        self.pivot = {n: v for n, _, v in self.parts}

    # -------------------------------------------------------------------- replacements
    def lid(self, side, cover):
        """Eyelid covering `cover` (0..1) of the eye from the top; 1 = closed (with lash curve)."""
        cover = round(float(cover) * 25) / 25
        key = (side, cover)
        if key in self._lids:
            return self._lids[key]
        cx, cy = EYE[side]
        r = EYE_R + 5
        sg = -1 if side == "L" else 1
        if cover <= 0.01:
            self._lids[key] = None
            return None
        if cover >= .99:
            lid = Shape().circle(cx, cy, r)
            lash = Shape().stroke([(cx - 46, cy + 4), (cx - 10, cy + 20), (cx + 22, cy + 18), (cx + 48, cy + 2)],
                                  7, 6)
        else:
            yl = cy - r + cover * 2 * r
            k = math.tan(math.radians(9)) * sg      # outer corner droops -> sleepy/unbothered, not angry
            xs = np.linspace(cx - r - 12, cx + r + 12, 30)
            edge = [(x, yl + k * (x - cx) + 7 * (1 - ((x - cx) / (r + 12)) ** 2)) for x in xs]
            lid = Shape().circle(cx, cy, r)
            lid.poly(edge + [(cx + r + 12, cy - r - 30), (cx - r - 12, cy - r - 30)], mode="and")
            pts = [(x, y) for x, y in edge if (x - cx) ** 2 + (y - cy) ** 2 < (r - 4) ** 2]
            lash = Shape().stroke(pts, 6.5, 6.5) if len(pts) > 2 else None
        self.seed += 1
        lp = Piece(lid, self.pal["moss"], lift=4, seed=self.seed, shade=.03)
        lsh = Piece(lash, self.pal["deep"], lift=1, seed=self.seed + 7, emboss=.3) if lash else None
        self._lids[key] = (lp, lsh)
        return self._lids[key]

    def tongue(self, target):
        """Tongue shot from the mouth to `target` (head-local design coords)."""
        tx, ty = round(target[0] / 6) * 6, round(target[1] / 6) * 6
        key = (tx, ty)
        if key not in self._tongues:
            sx, sy = 10.0, -312.0
            mx, my = (sx + tx) / 2, (sy + ty) / 2 - 18
            sh = Shape().stroke([(sx, sy), (mx, my), (tx, ty)], 20, 26).circle(tx, ty, 21)
            self._tongues[key] = Piece(sh, self.pal["accent"], lift=9, seed=777 + len(self._tongues),
                                       shade=-.03)
        return self._tongues[key]

    # -------------------------------------------------------------------- posing
    def world(self, pose, jit=None):
        W = {"root": pose.get("root_M", np.eye(3))}
        for name, _, _ in self.parts:
            par = self.parent[name]
            pv = self.pivot[name]
            rot, dx, dy, sx, sy = 0.0, 0.0, 0.0, 1.0, 1.0
            pp = pose.get(name)
            if isinstance(pp, dict):
                rot = pp.get("rot", 0.0)
                dx, dy = pp.get("dx", 0.0), pp.get("dy", 0.0)
                sx, sy = pp.get("sx", 1.0), pp.get("sy", 1.0)
            if name.startswith("pupil"):
                lx, ly = pose.get("look", (0.0, 0.0))
                dx += lx * 22
                dy += ly * 22
            if jit is not None and name not in ("glintL", "glintR", "lidL", "lidR", "sribs", "sstripe",
                                                "sstripe2", "nostrils", "hspots", "tspotL", "tspotR",
                                                "tongue_in", "mouth", "cheeks"):
                rot += jit.normal(0, .35)
                dx += jit.normal(0, .7)
                dy += jit.normal(0, .7)
            elif jit is not None:
                dx += jit.normal(0, .3)
                dy += jit.normal(0, .3)
            W[name] = W[par] @ T(pv[0] + dx, pv[1] + dy) @ R(rot) @ S(sx, sy) @ T(-pv[0], -pv[1])
        return W

    def draw(self, canvas, pose, M, scale, jit=None, shadow=.42, after=None):
        """Draw the puppet. M: design->canvas 3x3. `after(name, W)` hook lets the scene insert things."""
        W = self.world(pose, jit)
        hide = pose.get("hide", ())
        for name in self.order:
            if name in hide:
                continue
            pc = self.pieces[name]
            Wn = M @ W[name]
            if name.startswith("lid"):
                side = name[-1]
                cov = pose.get("lids", (.5, .44))[0 if side == "L" else 1]
                res = self.lid(side, cov)
                if res:
                    place(canvas, res[0], scale, Wn, shadow)
                    if res[1] is not None:
                        place(canvas, res[1], scale, Wn, shadow)
                continue
            if name == "mouth":
                place(canvas, pc[pose.get("mouth", "smirk")], scale, Wn, shadow)
                continue
            if name == "tongue_in":
                m = pose.get("mouth", "smirk")
                if m in pc:
                    place(canvas, pc[m], scale, Wn, shadow)
                if pose.get("tongue") is not None:
                    place(canvas, self.tongue(pose["tongue"]), scale, M @ W["head"], shadow)
                continue
            if name == "cheeks":
                if not pose.get("puff"):
                    continue
                k = pose["puff"]
                Wn = Wn @ T(0, -340) @ S(.9 + .1 * k, .92 + .08 * k) @ T(0, 340)
            if isinstance(pc, dict):
                pc = pc[pose.get(name + "_v", "rest")]
            place(canvas, pc, scale, Wn, shadow)
            if after:
                after(name, M @ W[name])
        return W

    # -------------------------------------------------------------------- lying / asleep on a lily pad
    HEAD_GROUP = ("head", "cheeks", "hspots", "nostrils", "eyeL", "eyeR", "pupilL", "pupilR", "glintL", "glintR",
                  "lidL", "lidR", "mouth", "tongue_in")

    def _lying(self):
        if getattr(self, "_lying_pcs", None):
            return self._lying_pcs
        L = {}
        # lily pad
        pad = Shape().ellipse(22, -34, 432, 98)
        a0, a1 = math.radians(18), math.radians(38)
        pad.poly([(10, -34), (10 + math.cos(a0) * 640, -34 + math.sin(a0) * 150),
                  (10 + math.cos(a1) * 640, -34 + math.sin(a1) * 150)], mode="sub")
        L["pad"] = self._p(pad, "sage", lift=6)
        v = Shape()
        for ang in range(70, 370, 34):
            a = math.radians(ang)
            v.stroke([(10 + math.cos(a) * 60, -34 + math.sin(a) * 14),
                      (10 + math.cos(a) * 350, -34 + math.sin(a) * 80)], 5, 3, smooth=False)
        L["veins"] = self._p(v, "sage", lift=1, shade=-.14, emboss=.3)
        # back: one low hump behind the head
        hump = [(-70, -34), (-40, -170), (40, -262), (150, -292), (262, -258), (338, -170), (366, -70),
                (300, -24), (120, -16)]
        L["back"] = self._p(Shape().spline(hump), "moss", lift=6)
        L["bspots"] = self._p(Shape().ellipse(330, -150, 11, 8, 30).ellipse(-14, -150, 9, 7, 0), "moss_dk",
                              lift=1.5, emboss=.6)
        # folded hind leg + foot tucked at the side
        thigh = Shape().ellipse(300, -92, 104, 74, -14)
        L["thigh"] = self._p(thigh, "moss", lift=5, shade=-.04)
        L["tspots"] = self._p(Shape().ellipse(350, -104, 16, 10, 20).ellipse(322, -132, 9, 6, 0)
                              .ellipse(372, -72, 7, 5, 0), "moss_dk", lift=1.5, emboss=.6)
        foot = Shape().ellipse(318, -22, 46, 18, 0)
        for tx, ty in ((392, -20), (378, 0), (346, 8)):
            foot.stroke([(318, -20), (tx, ty)], 13, 10, smooth=False)
            foot.circle(tx, ty, 12)
        L["foot"] = self._p(foot, "moss", lift=4, shade=.03)
        # the scarf, pulled over the back like a blanket
        cover = catmull([(x * 1.02 + (6 if x > 150 else -2), y * 1.03 - 4) for x, y in hump], True, 14)
        band = catmull([(18, -330), (116, -338), (212, -330), (270, -170), (304, 6), (200, 12), (96, 6), (40, -170)],
                       True, 10)                       # sides sag a little: knitted, not a plank

        def clip(sh):
            return sh.poly(cover, mode="and").poly(band, mode="and")
        L["blanket"] = self._p(clip(Shape().poly(band)), "accent", lift=7)
        rb = Shape()
        for k in range(8):
            t = (k + .5) / 8
            rb.stroke([(18 + (212 - 18) * t, -330), (96 + (304 - 96) * t, 6)], 3.4, 3.4, smooth=False)
        L["ribs"] = self._p(clip(rb), "accent", lift=0, shade=-.2, emboss=0, tex=.5)
        for i, (ya, yb) in enumerate(((-100, -80), (-66, -56))):
            st = Shape().poly([(0, ya - 14), (420, ya + 22), (420, yb + 22), (0, yb - 14)])
            L["stripe%d" % i] = self._p(clip(st), "cream", lift=1.5, emboss=.5)
        # fringe end lying on the pad
        fr = Shape().poly([(104, -30), (300, -30), (310, 26), (112, 30)])
        for t in (.1, .22, .34, .46, .58, .7, .82, .93):
            x0 = 112 + (310 - 112) * t
            fr.stroke([(x0 - 3, 4), (x0, 34)], 5, 5, mode="sub", smooth=False)
        L["fringe"] = self._p(fr, "accent", lift=5, shade=.03)
        # front hands tucked under the chin
        for nm, hx, hy, lean in (("handA", -292, -32, -18), ("handB", -64, -20, 14)):
            hd = Shape().circle(hx, hy - 6, 26)
            for ang in (-40, -8, 26, 56):
                a = math.radians(90 + ang + lean)
                tx, ty = hx + math.cos(a) * 44, hy + math.sin(a) * 36
                hd.stroke([(hx, hy - 4), (tx, ty)], 13, 9, smooth=False)
                hd.circle(tx, ty, 11)
            L[nm] = self._p(hd, "moss", lift=5, shade=.07)
        self._lying_pcs = L
        return L

    def draw_lying(self, canvas, M, scale, jit=None, shadow=.42, breath=1.0, pad=True):
        """Asleep: flat on the lily pad, chin on its hands, the scarf pulled over the back as a blanket."""
        L = self._lying()

        def put(name, Mx=None):
            Mi = M if Mx is None else M @ Mx
            if jit is not None:
                Mi = Mi @ T(jit.normal(0, .5), jit.normal(0, .5))
            place(canvas, L[name], scale, Mi, shadow)
        if pad:
            put("pad")
            put("veins")
        Br = T(150, -20) @ S(1.0, breath) @ T(-150, 20)          # back rises and falls
        for n in ("back", "bspots", "thigh", "tspots", "foot"):
            put(n, Br if n in ("back", "bspots") else None)
        put("fringe")
        for n in ("blanket", "ribs", "stripe0", "stripe1"):
            put(n, Br)
        put("handA")
        put("handB")
        pose = dict(lids=(1, 1), mouth="o", root_M=T(-150, 232), head=dict(rot=-8, sy=.96),
                    hide=tuple(n for n in self.order if n not in self.HEAD_GROUP))
        self.draw(canvas, pose, M, scale, jit, shadow)

