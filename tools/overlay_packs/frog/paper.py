"""Paper-cutout renderer: procedural paper, hand-cut / torn edges, layer shadows, puppet compositing.

Everything is drawn from hand-authored vector shapes (numpy + OpenCV + PIL only, no images, no AI).
Coordinates of a Shape are "design units"; a Piece is rendered to a sprite at a given px-per-unit scale.
Canvas = float32 HxWx4, premultiplied RGBA, 0..1.
"""
import math
import os

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

SS = 3                       # mask supersampling
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
FONT_DIR = os.path.join(REPO, "vendor", "fonts")      # OFL-1.1, see vendor/fonts/LICENSES.md


def hexc(h):
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)], np.float32)


def mix(a, b, t):
    return a * (1 - t) + b * t


# ----------------------------------------------------------------------------------------------- texture
_TEX = {}


def paper_texture(size=2048, seed=11):
    """Zero-centred luminance field: blotchy pulp + short fibres + fine grain (procedural)."""
    key = (size, seed)
    if key in _TEX:
        return _TEX[key]
    rng = np.random.default_rng(seed)
    # pulp blotches: 1/f noise via FFT -> tiles seamlessly
    fy = np.fft.fftfreq(size)[:, None]
    fx = np.fft.rfftfreq(size)[None, :]
    f = np.sqrt(fx * fx + fy * fy)
    f[0, 0] = 1
    spec = np.fft.rfft2(rng.standard_normal((size, size)))
    acc = np.fft.irfft2(spec * (1.0 / f ** 1.05) * np.exp(-(f * 90) ** 2), s=(size, size)).astype(np.float32)
    acc /= acc.std() + 1e-6
    grain = np.fft.irfft2(np.fft.rfft2(rng.standard_normal((size, size))) * np.exp(-(f * 4.5) ** 2),
                          s=(size, size)).astype(np.float32)
    grain /= grain.std() + 1e-6
    # fibres, drawn with wrap-around so the tile has no seam
    pad = 24
    fib = np.zeros((size + 2 * pad, size + 2 * pad), np.float32)
    n = size * size // 420
    p = rng.random((n, 2)) * size + pad
    a = rng.random(n) * math.pi
    ln = rng.uniform(3, 18, n)
    v = rng.choice([-1.0, 1.0], n) * rng.uniform(.35, 1.0, n)
    for i in range(n):
        dx, dy = math.cos(a[i]) * ln[i] / 2, math.sin(a[i]) * ln[i] / 2
        cv2.line(fib, (int(p[i, 0] - dx), int(p[i, 1] - dy)), (int(p[i, 0] + dx), int(p[i, 1] + dy)),
                 float(v[i]), 1, cv2.LINE_AA)
    fib[pad:2 * pad] += fib[-pad:]
    fib[-2 * pad:-pad] += fib[:pad]
    fib[:, pad:2 * pad] += fib[:, -pad:]
    fib[:, -2 * pad:-pad] += fib[:, :pad]
    fib = fib[pad:-pad, pad:-pad]
    fib = cv2.GaussianBlur(fib, (0, 0), .6)
    tex = .03 * acc + .05 * fib + .012 * grain
    _TEX[key] = tex
    return tex


def tex_patch(h, w, rng, size=2048):
    tex = paper_texture(size)
    y0, x0 = int(rng.integers(0, size)), int(rng.integers(0, size))
    ys = (np.arange(h) + y0) % size
    xs = (np.arange(w) + x0) % size
    return tex[np.ix_(ys, xs)]


# ----------------------------------------------------------------------------------------------- shapes
def catmull(pts, closed=True, n=14):
    pts = np.asarray(pts, np.float64)
    m = len(pts)
    out = []
    rng = range(m) if closed else range(m - 1)
    for i in rng:
        p0 = pts[(i - 1) % m] if closed or i > 0 else pts[0]
        p1 = pts[i]
        p2 = pts[(i + 1) % m]
        p3 = pts[(i + 2) % m] if closed or i + 2 < m else pts[-1]
        for k in range(n):
            t = k / n
            t2, t3 = t * t, t * t * t
            out.append(.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2
                             + (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
    if not closed:
        out.append(pts[-1])
    return np.array(out)


def ellipse_pts(cx, cy, rx, ry, rot=0.0, n=96, a0=0.0, a1=360.0):
    t = np.radians(np.linspace(a0, a1, n, endpoint=(a1 - a0) < 360))
    x, y = rx * np.cos(t), ry * np.sin(t)
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    return np.stack([cx + x * c - y * s, cy + x * s + y * c], 1)


class Shape:
    """Boolean stack of primitives in design units: ('add'|'sub'|'and', kind, args)."""

    def __init__(self):
        self.ops = []

    def _op(self, mode, kind, *a):
        self.ops.append((mode, kind, a))
        return self

    def poly(self, pts, mode="add"):
        return self._op(mode, "poly", np.asarray(pts, np.float64))

    def spline(self, pts, mode="add", n=14):
        return self._op(mode, "poly", catmull(pts, True, n))

    def ellipse(self, cx, cy, rx, ry, rot=0.0, mode="add"):
        return self._op(mode, "poly", ellipse_pts(cx, cy, rx, ry, rot))

    def circle(self, cx, cy, r, mode="add"):
        return self.ellipse(cx, cy, r, r, 0, mode)

    def rect(self, x0, y0, x1, y1, mode="add"):
        return self._op(mode, "poly", np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], np.float64))

    def stroke(self, pts, w0, w1=None, mode="add", smooth=True):
        """Tapered round stroke along a (spline) path."""
        pts = np.asarray(pts, np.float64)
        path = catmull(pts, False, 24) if smooth and len(pts) > 2 else pts
        return self._op(mode, "stroke", path, w0, w0 if w1 is None else w1)

    def glyphs(self, text, font, size, x, y, mode="add"):
        """Text (PIL font) with its left/baseline at (x, y)."""
        return self._op(mode, "text", text, font, size, x, y)

    def bounds(self):
        xs, ys = [], []
        for mode, kind, a in self.ops:
            if mode != "add":
                continue
            if kind == "poly":
                xs += [a[0][:, 0].min(), a[0][:, 0].max()]
                ys += [a[0][:, 1].min(), a[0][:, 1].max()]
            elif kind == "stroke":
                w = max(a[1], a[2]) / 2
                xs += [a[0][:, 0].min() - w, a[0][:, 0].max() + w]
                ys += [a[0][:, 1].min() - w, a[0][:, 1].max() + w]
            elif kind == "text":
                text, font, size, x, y = a
                f = get_font(font, size)
                l, t, r, b = f.getbbox(text, anchor="ls")
                xs += [x + l, x + r]
                ys += [y + t, y + b]
        return min(xs), min(ys), max(xs), max(ys)

    def raster(self, scale, x0, y0, w, h):
        """uint8 mask at SS*scale; (x0,y0) = design coord of pixel (0,0) / scale."""
        k = scale * SS
        m = np.zeros((h * SS, w * SS), np.uint8)
        for mode, kind, a in self.ops:
            tgt = m if mode in ("add", "sub") else np.zeros_like(m)
            val = 0 if mode == "sub" else 255
            if kind == "poly":
                p = ((a[0] * scale - [x0, y0]) * SS * 16).round().astype(np.int32)
                cv2.fillPoly(tgt, [p], val, cv2.LINE_8, 4)
            elif kind == "stroke":
                path, w0, w1 = a
                seg = np.hypot(*np.diff(path, axis=0).T)
                cum = np.concatenate([[0], np.cumsum(seg)])
                L = cum[-1] if cum[-1] > 0 else 1
                step = max(.5, min(w0, w1) * .12)
                ss = np.arange(0, L + step, step)
                xs = np.interp(ss, cum, path[:, 0])
                ys = np.interp(ss, cum, path[:, 1])
                rs = np.interp(ss / L, [0, 1], [w0 / 2, w1 / 2])
                for px, py, r in zip(xs, ys, rs):
                    c = ((np.array([px, py]) * scale - [x0, y0]) * SS * 16).round().astype(int)
                    cv2.circle(tgt, (int(c[0]), int(c[1])), int(r * k * 16), val, -1, cv2.LINE_8, 4)
            elif kind == "text":
                text, font, size, x, y = a
                f = get_font(font, size * k)
                im = Image.new("L", (m.shape[1], m.shape[0]), 0)
                ImageDraw.Draw(im).text(((x * scale - x0) * SS, (y * scale - y0) * SS), text, font=f,
                                        fill=255, anchor="ls")
                t = np.asarray(im)
                if mode == "add":
                    np.maximum(tgt, t, out=tgt)
                else:
                    tgt[...] = t
                    if mode == "sub":
                        m[t > 127] = 0
                        continue
            if mode == "and":
                np.minimum(m, tgt, out=m)
        return m


_FONTS = {}


def get_font(name, size):
    key = (name, int(round(size)))
    if key not in _FONTS:
        _FONTS[key] = ImageFont.truetype(os.path.join(FONT_DIR, name), max(1, int(round(size))))
    return _FONTS[key]


# ----------------------------------------------------------------------------------------------- edges
def _periodic_noise(s, L, rng, comps):
    out = np.zeros_like(s)
    for wl, amp in comps:
        M = max(3, int(round(L / wl)))
        knots = rng.standard_normal(M)
        u = s / L * M
        i = np.floor(u).astype(int)
        t = u - i
        p0, p1, p2, p3 = (knots[(i + d) % M] for d in (-1, 0, 1, 2))
        out += amp * .5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                           + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3)
    return out


def _resample(cnt, positions):
    c = np.vstack([cnt, cnt[:1]]).astype(np.float64)
    seg = np.hypot(*np.diff(c, axis=0).T)
    cum = np.concatenate([[0], np.cumsum(seg)])
    return np.stack([np.interp(positions, cum, c[:, 0]), np.interp(positions, cum, c[:, 1])], 1), cum[-1]


def _perturb(cnt, style, rng):
    """cnt in SS px. Returns perturbed polygon (SS px)."""
    c = cnt.reshape(-1, 2).astype(np.float64)
    if len(c) < 8:
        return c
    _, L = _resample(c, np.array([0.0]))
    Lf = L / SS                                         # perimeter in final px
    if style == "cut":                                  # scissors: chain of short straight snips + slow wobble
        snip = float(np.clip(Lf / 26, 2.2, 12.0))
        pos = [0.0]
        while True:
            nxt = pos[-1] + snip * rng.uniform(.55, 1.35) * SS
            if nxt >= L - snip * .4 * SS:
                break
            pos.append(nxt)
        pos = np.array(pos)
        amp = min(1.1, Lf / 160) * SS
        comps = ((70, 1.0), (19, .35))
    else:                                               # torn: fibrous ragged edge
        pos = np.arange(0, L, 1.1 * SS)
        amp = 2.1 * SS
        comps = ((60, 1.0), (17, .6), (6, .45), (2.3, .3))
    pts, _ = _resample(c, pos)
    if len(pts) < 4:
        return c
    d = np.roll(pts, -1, 0) - np.roll(pts, 1, 0)
    nrm = np.stack([d[:, 1], -d[:, 0]], 1)
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-9
    off = _periodic_noise(pos, L, rng, comps) * amp
    return pts + nrm * off[:, None]


def cut_mask(m, style, rng):
    if style in ("none", "punch"):
        return m
    cnts, hier = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    out = np.zeros_like(m)
    if hier is None:
        return out
    outers = [i for i in range(len(cnts)) if hier[0][i][3] < 0]
    holes = [i for i in range(len(cnts)) if hier[0][i][3] >= 0]
    for idx, val in [(i, 255) for i in outers] + [(i, 0) for i in holes]:
        if cv2.contourArea(cnts[idx]) < 4 * SS * SS:
            continue
        p = _perturb(cnts[idx], style, rng)
        cv2.fillPoly(out, [(p * 16).round().astype(np.int32)], val, cv2.LINE_8, 4)
    return out


# ----------------------------------------------------------------------------------------------- pieces
LIGHT = np.array([-.55, -.83])          # light from top-left (screen space)


class Sprite:
    __slots__ = ("rgba", "ox", "oy", "sh", "shx", "shy")


class Piece:
    """One cut piece of coloured paper."""

    def __init__(self, shape, color, style="cut", lift=5.0, seed=0, tex=1.0, emboss=1.0, opacity=1.0,
                 rim=None, shade=0.0):
        self.shape, self.color, self.style = shape, np.asarray(color, np.float32), style
        self.lift, self.seed, self.tex, self.emboss, self.opacity = lift, seed, tex, emboss, opacity
        self.rim = rim          # torn-paper fibre rim colour (white core of the sheet) or None
        self.shade = shade      # -..+ lightness shift of this sheet
        self._cache = {}

    def sprite(self, scale):
        key = round(scale, 4)
        if key not in self._cache:
            self._cache[key] = self._render(scale)
        return self._cache[key]

    def _render(self, scale):
        rng = np.random.default_rng(self.seed)
        bx0, by0, bx1, by1 = self.shape.bounds()
        pad = 8 + (6 if self.style == "torn" else 0)
        x0, y0 = math.floor(bx0 * scale) - pad, math.floor(by0 * scale) - pad
        w, h = math.ceil(bx1 * scale) - x0 + pad, math.ceil(by1 * scale) - y0 + pad
        base = self.shape.raster(scale, x0, y0, w, h)
        m = cut_mask(base, self.style, rng)
        a = cv2.resize(m, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
        col = self.color * (1 + self.shade)
        rgb = np.empty((h, w, 3), np.float32)
        rgb[...] = col
        tx = tex_patch(h, w, rng) * self.tex
        rgb *= (1 + tx)[..., None]
        if self.emboss:
            ab = cv2.GaussianBlur(a, (0, 0), 1.3)
            gy, gx = np.gradient(ab)
            d = (gx * LIGHT[0] + gy * LIGHT[1]) * 2.6       # >0 : edge facing away from light
            band = np.clip(1 - ab, 0, 1) * 0 + 1
            rgb *= (1 + np.clip(-d, 0, 1)[..., None] * .55 * self.emboss
                    - np.clip(d, 0, 1)[..., None] * .35 * self.emboss) * band[..., None]
        np.clip(rgb, 0, 1, out=rgb)
        if self.rim is not None:                             # white fibrous core showing on a torn edge
            rm = cv2.dilate(base, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5 * SS, 5 * SS)))
            rm = np.roll(rm, -int(1.2 * SS), axis=0)
            rm = cut_mask(rm, "torn", np.random.default_rng(self.seed + 991))
            ra = cv2.resize(rm, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
            rcol = np.empty((h, w, 3), np.float32)
            rcol[...] = np.asarray(self.rim, np.float32)
            rcol *= (1 + tx * 1.4)[..., None]
            rgb = rgb * a[..., None] + rcol * (ra * (1 - a))[..., None]
            a = np.maximum(a, ra)
        else:
            rgb = rgb * a[..., None]
        a = a * self.opacity
        rgb = rgb * self.opacity
        s = Sprite()
        s.rgba = np.dstack([rgb, a]).astype(np.float32)
        s.ox, s.oy = x0, y0
        # soft shadow mask
        sig = max(1.2, self.lift * .55)
        sp = int(sig * 3) + 2
        sa = np.pad(a, sp)
        s.sh = cv2.GaussianBlur(sa, (0, 0), sig)
        s.shx, s.shy = x0 - sp, y0 - sp
        return s


# ----------------------------------------------------------------------------------------------- affine
def T(x, y):
    return np.array([[1, 0, x], [0, 1, y], [0, 0, 1]], np.float64)


def R(deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], np.float64)


def S(sx, sy=None):
    return np.array([[sx, 0, 0], [0, sx if sy is None else sy, 0], [0, 0, 1]], np.float64)


def _blit(canvas, img, M):
    H, W = canvas.shape[:2]
    h, w = img.shape[:2]
    corners = M @ np.array([[0, w, w, 0], [0, 0, h, h], [1, 1, 1, 1]], np.float64)
    x0 = max(0, int(math.floor(corners[0].min())) - 1)
    y0 = max(0, int(math.floor(corners[1].min())) - 1)
    x1 = min(W, int(math.ceil(corners[0].max())) + 2)
    y1 = min(H, int(math.ceil(corners[1].max())) + 2)
    if x1 <= x0 or y1 <= y0:
        return None, None
    Mr = (T(-x0, -y0) @ M)[:2]
    if np.allclose(Mr[:, :2], np.eye(2)) and np.allclose(Mr[:, 2], np.round(Mr[:, 2])):
        out = np.zeros((y1 - y0, x1 - x0) + img.shape[2:], np.float32)
        tx, ty = int(round(Mr[0, 2])), int(round(Mr[1, 2]))
        sx0, sy0 = max(0, -tx), max(0, -ty)
        dx0, dy0 = max(0, tx), max(0, ty)
        cw = min(w - sx0, out.shape[1] - dx0)
        ch = min(h - sy0, out.shape[0] - dy0)
        if cw > 0 and ch > 0:
            out[dy0:dy0 + ch, dx0:dx0 + cw] = img[sy0:sy0 + ch, sx0:sx0 + cw]
    else:
        out = cv2.warpAffine(img, Mr, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR,
                             borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return (slice(y0, y1), slice(x0, x1)), out


SHADOW_RGB = np.array([.05, .09, .07], np.float32)


def place(canvas, piece, scale, M, shadow=0.42, shadow_rgb=None):
    """Draw piece (rendered at `scale` px/unit) with canvas transform M (3x3, design units -> canvas px)."""
    spr = piece.sprite(scale)
    # sprite px -> design units: p = (q + o) / scale
    P = S(1.0 / scale) @ T(spr.ox, spr.oy)
    if shadow and piece.lift > 0:
        lx, ly = piece.lift * .45, piece.lift * .8
        Psh = S(1.0 / scale) @ T(spr.shx, spr.shy)
        Msh = M @ Psh
        Msh = T(lx, ly) @ Msh
        roi, sh = _blit(canvas, spr.sh, Msh)
        if roi is not None:
            k = (sh * shadow * piece.opacity)[..., None]
            c = canvas[roi]
            col = SHADOW_RGB if shadow_rgb is None else shadow_rgb
            c[..., :3] = c[..., :3] * (1 - k) + col * k * 1.0
            c[..., 3:] = c[..., 3:] + k[..., :1] * (1 - c[..., 3:]) * .85
    roi, src = _blit(canvas, spr.rgba, M @ P)
    if roi is not None:
        c = canvas[roi]
        c *= (1 - src[..., 3:4])
        c += src


def over(dst, src):
    dst *= (1 - src[..., 3:4])
    dst += src


def to_u8(canvas, bg=None):
    """premult RGBA -> uint8 RGB (on bg colour) or RGBA (straight alpha)."""
    if bg is not None:
        rgb = canvas[..., :3] + np.asarray(bg, np.float32) * (1 - canvas[..., 3:4])
        return (np.clip(rgb, 0, 1) * 255 + .5).astype(np.uint8)
    a = canvas[..., 3:4]
    rgb = np.where(a > 1e-4, canvas[..., :3] / np.maximum(a, 1e-4), 0)
    return (np.clip(np.dstack([rgb, a]), 0, 1) * 255 + .5).astype(np.uint8)
