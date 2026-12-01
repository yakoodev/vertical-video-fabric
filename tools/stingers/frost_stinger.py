#!/usr/bin/env python
"""Стингер-переход «Морозный» для OBS: всё рисуется кодом (numpy + OpenCV), без готовых текстур.

Такты v2 (секунды; v1 с сосулькой — frost_stinger_v1.py):
  0.10–2.15  иней мягко ползёт от краёв: ветвистые «папоротники» (60° ветвление, путь ведёт шум) + светлая подложка
  0.25–1.62  снежный вихрь: искры по спирали с краёв в центр, прилетая, дорисовывают лучи снежинки
  0.90–2.38  снежинка (своя 6-лучевая, гранёная) плавно разгоняется, крутится и растёт
  2.38       вспышка, лёд разлетается радиальными папоротниками, к ~2.43 экран закрыт целиком
  2.43–3.2   полное закрытие (матовое стекло), точка перехода 2.80
  3.02–4.08  лёд тает кругами от центра (+ вторичные проталины), кромка с преломлением
  до 4.39    мелкие снежинки и снежная пыль дрейфуют и гаснут
Пишет PNG RGBA (straight alpha, цвет под нулевой альфой — светлый лёд, без тёмной каймы).
python tools/stingers/frost_stinger.py --w 1920 --h 1080 --out D:/.../frames
"""
import argparse
import math
import os
import sys
import time

import cv2
import numpy as np

FPS = 60
DUR = 4.45
NFR = int(round(DUR * FPS))

# v2: медленнее и плавнее (просьба владельца), вместо сосульки — снежный вихрь
T_CREEP0, T_CREEP1 = 0.10, 2.15  # иней ползёт (ease-in-out)
T_SWIRL0 = 0.25                  # искры начинают закручиваться с краёв
T_FORM = 0.90                    # в центре проявляется снежинка
T_ARMS1 = 1.62                   # лучи дорисованы прилетевшими искрами
T_LAND = T_FORM                  # (совместимость имён)
T_FLASH = 2.38
T_FULL = 2.52
T_CUT = 2.80
T_MELT0, T_MELT1 = 3.02, 4.08
T_END = 4.39

FALLBACK = np.array([0.86, 0.94, 1.0], np.float32)
ICE_DEEP = np.array([0.50, 0.70, 0.90], np.float32)
ICE_WHITE = np.array([0.95, 0.98, 1.0], np.float32)
LIGHT = np.array([-0.55, -0.83]) / np.hypot(0.55, 0.83)


def c01(x):
    return np.clip(x, 0.0, 1.0)


def sstep(e0, e1, x):
    t = c01((x - e0) / (e1 - e0))
    return t * t * (3 - 2 * t)


def ease_out_cubic(u):
    u = float(np.clip(u, 0, 1))
    return 1 - (1 - u) ** 3


def ease_in_out_cubic(u):
    u = float(np.clip(u, 0, 1))
    return 4 * u ** 3 if u < 0.5 else 1 - (-2 * u + 2) ** 3 / 2


# ----------------------------------------------------------------------------- шум
def value_noise(h, w, cells, rng):
    gh = int(math.ceil(cells * h / max(h, w))) + 3
    gw = int(math.ceil(cells * w / max(h, w))) + 3
    g = rng.random((gh, gw)).astype(np.float32)
    big = cv2.resize(g, (w, h), interpolation=cv2.INTER_CUBIC)
    sig = max(w, h) / cells * 0.30
    if sig > 0.6:
        big = cv2.GaussianBlur(big, (0, 0), sig)
    return big


def fbm(h, w, cells, octaves, rng, gain=0.5):
    out = np.zeros((h, w), np.float32)
    amp, tot = 1.0, 0.0
    for o in range(octaves):
        out += amp * value_noise(h, w, cells * 2 ** o, rng)
        tot += amp
        amp *= gain
    out /= tot
    lo, hi = np.percentile(out[::4, ::4], [0.5, 99.5])
    return c01((out - lo) / (hi - lo + 1e-6)).astype(np.float32)


# ----------------------------------------------------------------------------- текстура матового льда
def voronoi(H, W, cell, rng):
    n = max(8, int(W * H / (cell * cell)))
    seeds = np.full((H, W), 255, np.uint8)
    px = rng.integers(0, W, n)
    py = rng.integers(0, H, n)
    seeds[py, px] = 0
    _, lab = cv2.distanceTransformWithLabels(seeds, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    nl = int(lab.max()) + 1
    sx = np.zeros(nl, np.float32)
    sy = np.zeros(nl, np.float32)
    sx[lab[py, px]] = px
    sy[lab[py, px]] = py
    edge = ((lab != np.roll(lab, 1, 0)) | (lab != np.roll(lab, 1, 1))).astype(np.float32)
    edge = cv2.GaussianBlur(edge, (0, 0), 0.7)
    ang = rng.uniform(0, 2 * np.pi, nl).astype(np.float32)
    bri = rng.uniform(-1, 1, nl).astype(np.float32)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    grad = ((xx - sx[lab]) * np.cos(ang)[lab] + (yy - sy[lab]) * np.sin(ang)[lab]) / cell
    return edge, bri[lab], np.clip(grad, -1, 1)


def build_frost_texture(W, H, s, rng):
    h1 = fbm(H, W, 4, 6, rng)
    h2 = fbm(H, W, 36, 3, rng)
    grain = cv2.GaussianBlur(rng.random((H, W)).astype(np.float32), (0, 0), 0.8)
    grain = (grain - grain.mean()) / (grain.std() + 1e-6)
    e1, b1, g1 = voronoi(H, W, 95 * s, rng)
    e2, b2, g2 = voronoi(H, W, 30 * s, rng)
    rid = fbm(H, W, 9, 4, rng)
    veins = (1 - np.abs(2 * rid - 1)) ** 14
    height = 0.55 * h1 + 0.25 * h2 + 0.06 * g1 + 0.04 * g2 + 0.01 * grain
    hb = cv2.GaussianBlur(height, (0, 0), 1.5 * s)
    gx = cv2.Sobel(hb, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(hb, cv2.CV_32F, 0, 1, ksize=3)
    sh = -(gx * LIGHT[0] + gy * LIGHT[1])
    sh = sh / (np.percentile(np.abs(sh[::4, ::4]), 98) + 1e-6)
    lum = (0.62 + 0.26 * (h1 - 0.5) + 0.10 * (h2 - 0.5) + 0.12 * np.clip(sh, -1, 1)
           + 0.05 * b1 + 0.03 * b2 + 0.035 * grain + 0.20 * e1 + 0.10 * e2 + 0.22 * veins)
    lum = c01(lum)
    tex = ICE_DEEP[None, None, :] + (ICE_WHITE - ICE_DEEP)[None, None, :] * lum[..., None]
    # блики на гранях кристаллов
    spec = c01(sh - 0.55) * 0.35
    tex = c01(tex + spec[..., None])
    return tex.astype(np.float32), h2


# ----------------------------------------------------------------------------- дендриты (ледяные папоротники)
class Ferns:
    def __init__(self, W, H, s, field):
        self.W, self.H, self.s, self.field = W, H, s, field
        self.segs = []

    def grow(self, x, y, ang, length, t0, speed, level, rng, maxlevel, inten, width, spacing, blen, ease=False):
        s = self.s
        step = 4.0 * s
        n = max(1, int(length / step))
        nb = rng.uniform(*spacing) * s * (1.0 + 0.8 * level)
        pos, t = 0.0, t0
        W, H, f = self.W, self.H, self.field
        m = 40 * s
        for i in range(n):
            fx = f[int(min(max(y, 0), H - 1)), int(min(max(x, 0), W - 1))]
            ang += (fx - 0.5) * 0.09 + rng.normal(0, 0.03)
            nx = x + math.cos(ang) * step
            ny = y + math.sin(ang) * step
            if nx < -m or ny < -m or nx > W + m or ny > H + m:
                break
            frac = i / n
            self.segs.append((x, y, nx, ny, t, width, inten * (1 - 0.5 * frac)))
            x, y = nx, ny
            pos += step
            # главный стебель: мягкий разгон и торможение (ease-in-out по длине)
            t += step / (speed * ((0.30 + 1.35 * math.sin(math.pi * min(frac, 1.0))) if (level == 0 and ease) else 1.0))
            if level < maxlevel and pos >= nb:
                rem = length - pos
                if rem > 8 * s:
                    bl = rem * rng.uniform(*blen)
                    sides = (1, -1) if rng.random() < 0.8 else ((1,) if rng.random() < 0.5 else (-1,))
                    for sd in sides:
                        self.grow(x, y, ang + sd * math.pi / 3 + rng.normal(0, 0.06), bl, t, speed * 0.85,
                                  level + 1, rng, maxlevel, inten * 0.78, max(1, width - 1), spacing, blen)
                nb = pos + rng.uniform(*spacing) * s * (1.0 + 0.8 * level)

    def raster(self):
        W, H = self.W, self.H
        a = np.array(self.segs, np.float64)
        order = np.argsort(-a[:, 4])  # поздние первыми, ранние сверху (минимум времени рождения)
        L = np.zeros((H, W), np.uint8)
        B = np.full((H, W), 1e6, np.float32)
        sh = 16.0
        for k in order:
            x0, y0, x1, y1, t, w, it = a[k]
            p0 = (int(x0 * sh), int(y0 * sh))
            p1 = (int(x1 * sh), int(y1 * sh))
            cv2.line(B, p0, p1, float(t), int(w) + 2, cv2.LINE_8, 4)
            cv2.line(L, p0, p1, int(min(255, it * 255)), int(w), cv2.LINE_AA, 4)
        return L.astype(np.float32) / 255.0, B


# ----------------------------------------------------------------------------- снежинка
def _dir(a):
    return np.array([math.cos(a), math.sin(a)])


def _bar(P, a, length, w, tip, out):
    if length <= 1e-4:
        return
    tip = min(tip, length * 0.6)
    u, n = _dir(a), _dir(a + math.pi / 2)
    hw = w * 0.5
    b1 = P + u * min(hw, length * 0.3)
    t0 = P + u * max(length - tip, min(hw, length * 0.3))
    t1 = P + u * length
    out.append((np.array([P, b1 + n * hw, t0 + n * hw, t1]), n))
    out.append((np.array([P, b1 - n * hw, t0 - n * hw, t1]), -n))


MAIN_FLAKE = dict(core=0.17, spine0=0.10, spine_w=0.075, tip=0.13,
                  branches=[(0.30, 0.25, 0.060, True), (0.50, 0.29, 0.056, True),
                            (0.68, 0.19, 0.048, False), (0.83, 0.10, 0.038, False)],
                  sub=(0.45, 0.30))
SMALL_FLAKE = dict(core=0.20, spine0=0.12, spine_w=0.13, tip=0.18,
                   branches=[(0.45, 0.32, 0.11, False), (0.72, 0.20, 0.10, False)], sub=(0.5, 0.3))


def flake_facets(g, D, arm_angles=None, spine_g=None):
    out = []
    c = D["core"] * float(np.clip(g / 0.2, 0, 1))
    if c > 0:
        for k in range(6):
            a0, a1 = k * math.pi / 3, (k + 1) * math.pi / 3
            out.append((np.array([[0, 0], _dir(a0) * c, _dir(a1) * c]), _dir((a0 + a1) / 2)))
    for k in range(6):
        A = arm_angles[k] if arm_angles is not None else k * math.pi / 3
        u = _dir(A)
        Lsp = float(np.clip((g if spine_g is None else spine_g) - D["spine0"], 0, 1 - D["spine0"]))
        _bar(u * D["spine0"], A, Lsp, D["spine_w"], D["tip"], out)
        for (p, lb, w, has_sub) in D["branches"]:
            grown = float(np.clip((g - p) * 1.15, 0, lb))
            if grown <= 0:
                continue
            P = u * p
            for sg in (1, -1):
                b = A + sg * math.pi / 3
                _bar(P, b, grown, w, w * 1.6, out)
                if has_sub:
                    q, ls = D["sub"][0] * lb, D["sub"][1] * lb
                    sgl = float(np.clip((grown - q) * 1.2, 0, ls))
                    if sgl > 0:
                        Q = P + _dir(b) * q
                        for s2 in (1, -1):
                            _bar(Q, b + s2 * math.pi / 3, sgl, w * 0.75, w * 1.2, out)
    return out


def render_flake(S, theta, g, D, whiten=0.0, ss=2, alpha=0.9, outline=0.75, arm_angles=None, spine_g=None):
    """Возвращает (P premult HxWx3, A HxW) спрайта снежинки с центром в середине."""
    half = int(math.ceil(S * 1.08)) + 4
    size = 2 * half
    cs = size * ss
    rgb = np.zeros((cs, cs, 3), np.uint8)
    al = np.zeros((cs, cs), np.uint8)
    ct, st = math.cos(theta), math.sin(theta)
    R = np.array([[ct, -st], [st, ct]])
    sc = S * ss
    facets = flake_facets(g, D, arm_angles, spine_g)
    polys = []
    for poly, n in facets:
        p = (poly @ R.T) * sc + cs / 2
        nn = R @ n
        lam = float(nn @ LIGHT)
        spec = max(lam, 0) ** 10 * 0.35
        col = ICE_DEEP + (ICE_WHITE - ICE_DEEP) * (0.5 + 0.5 * lam) + spec
        col = np.clip(col * (1 - whiten) + whiten, 0, 1)
        a = alpha * (0.86 + 0.14 * max(lam, 0))
        pi = np.round(p * 16).astype(np.int32)
        cv2.fillPoly(rgb, [pi], tuple(float(v) for v in col * a * 255), cv2.LINE_AA, 4)
        cv2.fillPoly(al, [pi], float(a * 255), cv2.LINE_AA, 4)
        polys.append(pi)
    if outline > 0:
        lw = max(1, int(round(ss * S / 260)))
        v = 255 * outline
        cv2.polylines(rgb, polys, True, (v, v, v), lw, cv2.LINE_AA, 4)
        cv2.polylines(al, polys, True, v, lw, cv2.LINE_AA, 4)
    rgb = cv2.resize(rgb, (size, size), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    al = cv2.resize(al, (size, size), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    rgb = np.minimum(rgb, al[..., None])
    return rgb, al


def paste_over(P, A, p, a, cx, cy):
    """Наложить premult-патч с центром (cx, cy) поверх кадра (over)."""
    h, w = a.shape
    x0 = int(round(cx - w / 2))
    y0 = int(round(cy - h / 2))
    H, W = A.shape
    sx0, sy0 = max(0, -x0), max(0, -y0)
    dx0, dy0 = max(0, x0), max(0, y0)
    dx1, dy1 = min(W, x0 + w), min(H, y0 + h)
    if dx1 <= dx0 or dy1 <= dy0:
        return
    pw, ph = dx1 - dx0, dy1 - dy0
    pa = a[sy0:sy0 + ph, sx0:sx0 + pw]
    pp = p[sy0:sy0 + ph, sx0:sx0 + pw]
    inv = 1 - pa
    P[dy0:dy1, dx0:dx1] = pp + P[dy0:dy1, dx0:dx1] * inv[..., None]
    A[dy0:dy1, dx0:dx1] = pa + A[dy0:dy1, dx0:dx1] * inv


def glow_of(p, a, sigma, k, col=(0.78, 0.92, 1.0)):
    g = cv2.GaussianBlur(a, (0, 0), sigma) * k
    g = np.clip(g, 0, 1)
    return np.asarray(col, np.float32)[None, None, :] * g[..., None], g


# ----------------------------------------------------------------------------- сцена
class Frost:
    def __init__(self, W, H, seed=7):
        t_0 = time.time()
        self.W, self.H = W, H
        self.m = m = min(W, H)
        self.s = s = m / 1080.0
        rng = np.random.default_rng(seed)
        self.rng = rng
        self.cx, self.cy = W / 2, H / 2
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        self.xx, self.yy = xx, yy
        self.rr = np.hypot(xx - self.cx, yy - self.cy)
        self.tex, self.h2 = build_frost_texture(W, H, s, rng)
        # иней от краёв: мягкий минимум расстояний -> углы глубже
        dx = np.minimum(xx, W - 1 - xx)
        dy = np.minimum(yy, H - 1 - yy)
        k = 70 * s
        d = -k * np.log(np.exp(-dx / k) + np.exp(-dy / k) + 1e-12)
        n1 = fbm(H, W, 5, 4, rng)
        n2 = fbm(H, W, 22, 3, rng)
        n3 = fbm(H, W, 90, 2, rng)
        self.deff = (d * (0.72 + 0.56 * n1) + 70 * s * (n2 - 0.5) + 28 * s * (n3 - 0.5)).astype(np.float32)
        self.Fmax = 0.22 * m
        self.edge_dens = (c01(0.95 - 0.70 * self.deff / self.Fmax) * (0.62 + 0.38 * self.h2)).astype(np.float32)
        # v2: мягкий иней светлее и голубее, чтобы над тёмной сценой не было серой дымки
        self.tex_soft = (self.tex * 0.5 + np.array([0.84, 0.93, 1.0], np.float32) * 0.5).astype(np.float32)
        # заливка от центра при вспышке
        self.cov_noise = (fbm(H, W, 7, 4, rng) - 0.5) * 2
        self.cov_amp = 90 * s
        self.cov_feather = 40 * s
        self.R_cov_max = float(self.rr.max()) + self.cov_amp + self.cov_feather + 10
        # папоротники
        field = fbm(H, W, 6, 3, rng)
        fe = Ferns(W, H, s, field)
        spacing_e, blen_e = (8, 15), (0.32, 0.55)
        per = 52 * s
        edges = []
        for x in np.arange(per / 2, W, per):
            edges.append((x, -2, math.pi / 2))
            edges.append((x, H + 1, -math.pi / 2))
        for y in np.arange(per / 2, H, per):
            edges.append((-2, y, 0.0))
            edges.append((W + 1, y, math.pi))
        for (x, y, a) in edges:
            x += rng.uniform(-0.4, 0.4) * per if abs(a) in (math.pi / 2,) else 0
            y += rng.uniform(-0.4, 0.4) * per if a in (0.0, math.pi) else 0
            L = m * rng.uniform(0.09, 0.27)
            dur = rng.uniform(1.45, 2.0)
            fe.grow(x, y, a + rng.normal(0, 0.42), L, rng.uniform(0.02, 0.45), L / dur, 0, rng, 2, 1.0,
                    max(1, int(round(2 * s))), spacing_e, blen_e, ease=True)
        for (x, y, a) in ((0, 0, math.pi / 4), (W, 0, 3 * math.pi / 4), (0, H, -math.pi / 4), (W, H, -3 * math.pi / 4)):
            for j in range(3):
                L = m * rng.uniform(0.28, 0.38)
                fe.grow(x, y, a + rng.normal(0, 0.25), L, rng.uniform(0.0, 0.25), L / rng.uniform(1.6, 2.1), 0, rng,
                        2, 1.0, max(1, int(round(2 * s))), spacing_e, blen_e, ease=True)
        # радиальные при вспышке
        r0 = 0.30 * m
        nrad = 44
        for j in range(nrad):
            a = 2 * math.pi * j / nrad + rng.normal(0, 0.05)
            x, y = self.cx + math.cos(a) * r0, self.cy + math.sin(a) * r0
            L = float(np.hypot(W, H)) * 0.55
            fe.grow(x, y, a + rng.normal(0, 0.08), L, T_FLASH + rng.uniform(0.0, 0.025), 7200 * s, 0, rng, 2,
                    0.95, max(1, int(round(2 * s))), (14, 24), (0.22, 0.38))
        print(f"  сегментов папоротника: {len(fe.segs)}", flush=True)
        self.L, self.B = fe.raster()
        del fe
        # искры
        ns = int(800 * W * H / (1920 * 1080))
        self.sp_x = rng.integers(0, W, ns)
        self.sp_y = rng.integers(0, H, ns)
        self.sp_f = rng.uniform(1.5, 4.5, ns)
        self.sp_ph = rng.uniform(0, 1, ns)
        self.sp_i = rng.uniform(0.4, 1.0, ns) ** 2
        ks = int(2 * round(13 * s) + 1)
        kk = np.zeros((ks, ks), np.float32)
        c = ks // 2
        g1 = np.exp(-((np.arange(ks) - c) / (ks / 7.0)) ** 2)
        g0 = np.exp(-((np.arange(ks) - c) / 0.9) ** 2)
        kk += np.outer(g0, g1) + np.outer(g1, g0)
        yk, xk = np.mgrid[0:ks, 0:ks] - c
        kk += 1.6 * np.exp(-(xk ** 2 + yk ** 2) / (2 * 1.2 ** 2))
        self.sp_kernel = (kk / kk.max()).astype(np.float32)
        # таяние: проталины
        self.melt_noise = ((fbm(H, W, 4, 3, rng) - 0.5) * 2 * 55 * s + (fbm(H, W, 40, 2, rng) - 0.5) * 2 * 14 * s)
        self.melt_amp = 69 * s
        self.melt_e = 11 * s
        holes = [(self.cx, self.cy, T_MELT0, None)]
        for j in range(6):
            ang = 2 * math.pi * j / 6 + rng.uniform(-0.4, 0.4)
            rad = rng.uniform(0.25, 0.42) * np.array([W, H])
            hx, hy = self.cx + math.cos(ang) * rad[0], self.cy + math.sin(ang) * rad[1]
            holes.append((hx, hy, T_MELT0 + rng.uniform(0.15, 0.42), rng.uniform(520, 800) * s))
        self.holes = holes
        self.hole_d = [np.hypot(xx - hx, yy - hy).astype(np.float32) for (hx, hy, _, _) in holes]
        self.R_main_max = float(self.rr.max()) + 2 * self.melt_amp + 6 * self.melt_e + 10
        # частицы
        self.small_flake = render_flake(40, 0.0, 1.0, SMALL_FLAKE, ss=4, alpha=0.95, outline=0.6)
        self._init_particles()
        self._init_swirl()
        print(f"  подготовка {time.time() - t_0:.1f} с", flush=True)

    def _init_particles(self):
        rng, W, H, s, m = self.rng, self.W, self.H, self.s, self.m
        # пыль вокруг снежинки
        nd = 70
        a = rng.uniform(0, 2 * np.pi, nd)
        r = rng.uniform(0.12, 0.55, nd) * m
        self.dust = dict(x=self.cx + np.cos(a) * r, y=self.cy + np.sin(a) * r * 0.9, vx=np.cos(a) * rng.uniform(10, 40, nd) * s,
                         vy=np.sin(a) * rng.uniform(10, 40, nd) * s - 10 * s, rad=rng.uniform(0.8, 2.0, nd) * s,
                         t0=T_LAND + rng.uniform(0.03, 0.50, nd), ph=rng.uniform(0, 6.28, nd), sm=rng.random(nd) < 0.15)
        # снег в конце
        nf = int(110 * W * H / (1920 * 1080))
        x = rng.uniform(0, W, nf)
        y = rng.uniform(-0.05 * H, 0.95 * H, nf)
        dist = np.hypot(x - self.cx, y - self.cy) / float(self.rr.max())
        tr = T_MELT0 + 0.12 + 0.70 * dist ** 0.8 + rng.uniform(0, 0.14, nf)
        life = rng.uniform(0.70, 1.20, nf)
        tend = np.minimum(tr + life, T_END - rng.uniform(0.0, 0.06, nf))
        kind = rng.random(nf) < 0.42  # True = снежинка-спрайт, False = пушинка
        self.snow = dict(x=x, y=y, tr=tr, tend=tend, kind=kind,
                         size=np.where(kind, rng.uniform(7, 24, nf), rng.uniform(1.0, 3.2, nf)) * s,
                         vy=rng.uniform(35, 95, nf) * s, sway=rng.uniform(8, 26, nf) * s,
                         fr=rng.uniform(0.5, 1.3, nf), ph=rng.uniform(0, 6.28, nf),
                         rot0=rng.uniform(0, 6.28, nf), rotv=rng.uniform(-2.5, 2.5, nf),
                         amax=rng.uniform(0.55, 0.95, nf),
                         vr=rng.uniform(20, 70, nf) * s)
        # осколки вспышки
        ns = 64
        self.shards = dict(a=rng.uniform(0, 2 * np.pi, ns), v=rng.uniform(900, 2400, ns) * s,
                           l=rng.uniform(8, 30, ns) * s, w=rng.integers(1, 3, ns), i=rng.uniform(0.5, 1.0, ns))

    # ------------------------------------------------------------------ кадр
    def F_at(self, t):
        u = (t - T_CREEP0) / (T_CREEP1 - T_CREEP0)
        return self.Fmax * float(sstep(0.0, 1.0, u)) * (1 + 0.12 * float(sstep(1.7, T_FLASH, t)))

    def flake_state(self, t):
        m = self.m
        T = T_FLASH - T_FORM
        uu = float(np.clip((t - T_FORM) / T, 0, 1))
        spine_g = ease_in_out_cubic((t - T_FORM) / (T_ARMS1 - T_FORM))
        g = 0.10 + 0.90 * ease_in_out_cubic((t - T_FORM - 0.15) / 0.80)
        S0, S1 = 0.12 * m, 0.31 * m
        S = S0 + (S1 - S0) * (1.8 * uu ** 2 - 0.8 * uu ** 3)   # плавный рост, без рывка к вспышке
        w0, w1 = 0.6, 4.6                                      # рад/с, разгон по smoothstep
        theta = -math.pi / 2 + T * (w0 * uu + (w1 - w0) * (uu ** 3 - uu ** 4 / 2))
        whiten = float(sstep(T_FLASH - 0.12, T_FLASH, t)) * 0.6
        alpha = float(sstep(T_FORM - 0.06, T_FORM + 0.12, t))
        if t > T_FLASH:
            e = (t - T_FLASH) / 0.12
            S *= 1 + 0.7 * float(np.clip(e, 0, 1.5))
            theta += w1 * (t - T_FLASH)
            alpha = 1 - float(sstep(T_FLASH, T_FLASH + 0.11, t))
        return S, theta, g, whiten, alpha, spine_g

    def _init_swirl(self):
        rng, W, H, s, m = self.rng, self.W, self.H, self.s, self.m
        n = int(600 * math.sqrt(W * H / (1920 * 1080)))
        k = rng.integers(0, 6, n)
        rho = np.clip(rng.uniform(0.10, 1.0, n) ** 0.8, 0.1, 1.0)
        # время прилёта = когда растущий луч дотягивается до rho
        tab_u = np.linspace(0, 1, 200)
        tab_g = np.array([ease_in_out_cubic(x) for x in tab_u])
        ta = T_FORM + (T_ARMS1 - T_FORM) * np.interp(rho, tab_g, tab_u) + rng.uniform(-0.03, 0.03, n)
        dur = np.minimum(rng.uniform(0.95, 1.40, n), ta - T_SWIRL0)
        ts = ta - dur
        r1 = np.empty(n)
        th1 = np.empty(n)
        for j in range(n):
            S, theta, *_ = self.flake_state(float(ta[j]))
            r1[j] = rho[j] * S
            th1[j] = theta + k[j] * math.pi / 3 + rng.normal(0, 0.03)
        phi = rng.uniform(0, 2 * np.pi, n)
        x0 = self.cx + np.cos(phi) * 0.47 * W * rng.uniform(0.80, 1.0, n)
        y0 = self.cy + np.sin(phi) * 0.45 * H * rng.uniform(0.80, 1.0, n)
        r0 = np.hypot(x0 - self.cx, y0 - self.cy)
        th0 = np.arctan2(y0 - self.cy, x0 - self.cx)
        dth = np.mod(th1 - th0, 2 * np.pi) + 2 * np.pi * (rng.random(n) < 0.35)
        spark = rng.random(n) < 0.22
        self.sw = dict(ts=ts, ta=ta, r0=r0, r1=r1, th0=th0, dth=dth, br=rng.uniform(0.45, 1.0, n), spark=spark,
                       w=np.where(rng.random(n) < 0.2, 2, 1), ph=rng.uniform(0, 6.28, n), fr=rng.uniform(4, 9, n))

    def _swirl_pos(self, t):
        sw = self.sw
        u = np.clip((t - sw["ts"]) / (sw["ta"] - sw["ts"]), 0, 1)
        r = sw["r1"] + (sw["r0"] - sw["r1"]) * (1 - u) ** 1.3
        th = sw["th0"] + sw["dth"] * (u * u * (3 - 2 * u))  # мягкий вход и мягкая посадка в луч
        return self.cx + r * np.cos(th), self.cy + r * np.sin(th), u

    def _draw_swirl(self, P, A, t):
        s, sw = self.s, self.sw
        H, W = A.shape
        x, y, u = self._swirl_pos(t)
        trail = [self._swirl_pos(t - d)[:2] for d in (0.024, 0.016, 0.008)]  # хвост-комета, гаснет к концу
        live = (t >= sw["ts"]) & (t <= sw["ta"] + 0.02)
        if not live.any():
            return
        tw = 0.65 + 0.35 * np.sin(sw["fr"] * t * 6.28 + sw["ph"])
        inten = sw["br"] * tw * sstep(0.0, 0.18, u) * (1 + 0.6 * sstep(0.8, 1.0, u))
        lay = np.zeros((H, W), np.uint8)
        pts = np.zeros((H, W), np.float32)
        heads = np.zeros((H, W), np.float32)
        for j in np.nonzero(live)[0]:
            seg = trail + [(x, y)]
            for q, kq in enumerate((0.25, 0.5, 0.85)):
                v = int(min(255, 130 * kq * inten[j]))
                (xa, ya), (xb, yb) = seg[q], seg[q + 1]
                cv2.line(lay, (int(xa[j] * 16), int(ya[j] * 16)), (int(xb[j] * 16), int(yb[j] * 16)), v, int(sw["w"][j]), cv2.LINE_AA, 4)
            xi, yi = int(x[j]), int(y[j])
            if 0 <= xi < W and 0 <= yi < H:
                heads[yi, xi] += inten[j]
                if sw["spark"][j]:
                    pts[yi, xi] = inten[j] * (0.5 + 0.5 * math.sin(sw["fr"][j] * t * 9 + sw["ph"][j]) ** 2)
        lf = lay.astype(np.float32) / 255
        glow = cv2.GaussianBlur(lf, (0, 0), 3.0 * s)
        star = cv2.filter2D(pts, -1, self.sp_kernel)
        hd = cv2.GaussianBlur(heads, (0, 0), 1.2 * s) * 9.0
        lf = np.clip(lf * 0.9 + glow * 1.0 + hd + star, 0, 1)
        col = np.array([0.86, 0.95, 1.0], np.float32)
        P[:] = P * (1 - lf[..., None]) + lf[..., None] * col
        A[:] = lf + A * (1 - lf)
    def frame(self, fi):
        t = fi / FPS
        W, H, s, m = self.W, self.H, self.s, self.m
        P = np.zeros((H, W, 3), np.float32)
        A = np.zeros((H, W), np.float32)

        # --- иней от краёв + заливка
        F = self.F_at(t)
        fa = c01((F - self.deff) / (38 * s))
        fa = fa * fa * (3 - 2 * fa) * self.edge_dens * float(np.clip(F / (25 * s), 0, 1))
        if t >= T_FLASH:
            if t >= T_FULL:
                fa[:] = 1.0
                front = None
            else:
                u = (t - T_FLASH) / (T_FULL - T_FLASH)
                R = 0.25 * m + (self.R_cov_max - 0.25 * m) * (1 - (1 - u) ** 2)
                cov = c01((R - (self.rr + self.cov_amp * self.cov_noise)) / self.cov_feather)
                front = cov * (1 - cov) * 4
                fa = np.maximum(fa, cov)
        else:
            front = None
        if t < T_FLASH:
            texm = self.tex_soft
        elif t >= T_FULL:
            texm = self.tex
        else:
            kk_ = float(sstep(T_FLASH, T_FULL, t))
            texm = self.tex_soft * (1 - kk_) + self.tex * kk_
        P += texm * fa[..., None]
        A += fa

        # --- папоротники
        age = t - self.B
        grow = c01(age / 0.045)
        Lf = self.L * grow
        if t < T_MELT1 + 0.05:
            glow = cv2.GaussianBlur(Lf, (0, 0), 3.2 * s)
            tip = self.L * np.where(age > 0, np.exp(-np.maximum(age, 0) / 0.09), 0).astype(np.float32)
            al = c01(0.88 * Lf + 0.50 * glow) * (1 - 0.45 * float(sstep(T_FLASH, T_FULL, t)))
            col = np.array([0.93, 0.97, 1.0], np.float32)
            P = col * al[..., None] + P * (1 - al[..., None])
            A = al + A * (1 - al)
            tipg = (cv2.GaussianBlur(tip, (0, 0), 2.0 * s) * 0.9 + tip * 0.5) * (1 - 0.8 * float(sstep(T_FLASH - 0.05, T_FLASH + 0.02, t)))
            P += tipg[..., None]
            A += tipg
        if front is not None:
            fr = front * 0.55
            P += fr[..., None]
            A += fr

        # --- блик-прожилка по закрытому стеклу
        if T_FLASH + 0.08 < t < T_MELT1:
            pos = (t - (T_FLASH + 0.08)) / 0.75
            proj = (self.xx * 0.8 + self.yy * 0.6) / (0.8 * W + 0.6 * H)
            band = np.exp(-((proj - (pos * 1.4 - 0.2)) / 0.07) ** 2) * 0.09 * A
            P += band[..., None]

        # --- искры
        w_sp = A[self.sp_y, self.sp_x]
        tw = np.maximum(0, np.sin(2 * np.pi * (self.sp_f * t + self.sp_ph))) ** 6
        img = np.zeros((H, W), np.float32)
        img[self.sp_y, self.sp_x] = (w_sp ** 1.5) * tw * self.sp_i
        sp = cv2.filter2D(img, -1, self.sp_kernel)
        sp = np.clip(sp, 0, 1) * 0.9
        P += sp[..., None]
        A += sp * 0.8
        A = np.minimum(A, 1.0)
        P = np.minimum(P, A[..., None])

        # --- таяние
        if t >= T_MELT0:
            sd = None
            for (hx, hy, ts, v), dd in zip(self.holes, self.hole_d):
                if v is None:
                    um = float(np.clip((t - T_MELT0) / (T_MELT1 - T_MELT0), 0, 1))
                    R = self.R_main_max * (0.5 - 0.5 * math.cos(math.pi * um))
                else:
                    R = (0.0 if t < ts else self.melt_amp + v * (t - ts))
                d = dd - R
                sd = d if sd is None else np.minimum(sd, d)
            sd = sd + self.melt_noise + self.melt_amp + self.melt_e
            e = self.melt_e
            keep = sstep(-e, e, sd).astype(np.float32)
            sdb = cv2.GaussianBlur(sd, (0, 0), 3 * s)
            gx = cv2.Sobel(sdb, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(sdb, cv2.CV_32F, 0, 1, ksize=3)
            gn = np.sqrt(gx * gx + gy * gy) + 1e-6
            rim = np.exp(-((sd - 1.3 * e) / (1.7 * e)) ** 2)
            disp = 30 * s * rim
            mx = self.xx + gx / gn * disp
            my = self.yy + gy / gn * disp
            PA = np.dstack([P, A[..., None]])
            PA = cv2.remap(PA, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
            P, A = PA[..., :3] * keep[..., None], PA[..., 3] * keep
            # кромка-мениск + лёгкая подсветка толщи у края
            hi = np.exp(-((sd - 0.25 * e) / (0.45 * e)) ** 2) * 0.75 + rim * 0.14 * keep
            fade = 1 - float(sstep(T_MELT1 - 0.25, T_MELT1, t))
            hi = hi * fade
            P += hi[..., None] * np.array([0.92, 0.97, 1.0], np.float32)
            A += hi
            # круги «воды», отстающие от кромки
            prog = (t - T_MELT0) / (T_MELT1 - T_MELT0)
            ring = (0.10 * np.exp(-((sd + 55 * s) / (8 * s)) ** 2) + 0.06 * np.exp(-((sd + 125 * s) / (10 * s)) ** 2))
            ring = ring * (1 - keep) * (1 - float(sstep(0.55, 1.0, prog)))
            P += ring[..., None] * np.array([0.86, 0.95, 1.0], np.float32)
            A += ring
            A = np.minimum(A, 1.0)
            P = np.minimum(P, A[..., None])

        # --- снежный вихрь: искры по спирали с краёв в центр, рисуют лучи снежинки
        if T_SWIRL0 <= t < T_ARMS1 + 0.1:
            self._draw_swirl(P, A, t)
        # --- снежинка
        if T_LAND - 0.03 <= t < T_FLASH + 0.13:
            S, theta, g, whiten, alpha, spine_g = self.flake_state(t)
            fp, fa_ = render_flake(S, theta, g, MAIN_FLAKE, whiten=whiten, alpha=0.9, spine_g=spine_g)
            fp *= alpha
            fa_ *= alpha
            gk = 0.55 + 0.6 * float(sstep(T_FLASH - 0.4, T_FLASH, t))
            pad = int(S * 0.25)
            fpp = np.pad(fp, ((pad, pad), (pad, pad), (0, 0)))
            fap = np.pad(fa_, pad)
            gp, ga = glow_of(fpp, fap, max(2.0, S * 0.07), gk)
            paste_over(P, A, gp, ga, self.cx, self.cy)
            paste_over(P, A, fpp, fap, self.cx, self.cy)

        # --- пыль вокруг снежинки
        dd = self.dust
        if T_LAND <= t < T_FLASH + 0.1:
            img = np.zeros((H, W), np.float32)
            age = t - dd["t0"]
            vis = (age > 0)
            fade = c01(age / 0.15) * (1 - float(sstep(T_FLASH - 0.05, T_FLASH + 0.08, t)))
            tw = 0.5 + 0.5 * np.sin(t * 9 + dd["ph"])
            x = (dd["x"] + dd["vx"] * np.maximum(age, 0)).astype(int)
            y = (dd["y"] + dd["vy"] * np.maximum(age, 0)).astype(int)
            ok = vis & (x >= 0) & (x < W) & (y >= 0) & (y < H)
            img[y[ok], x[ok]] = (fade * tw)[ok]
            dimg = cv2.GaussianBlur(img, (0, 0), 1.4 * s) * 9 * s
            dimg = np.clip(dimg, 0, 1)
            P = P * (1 - dimg[..., None]) + dimg[..., None]
            A = dimg + A * (1 - dimg)

        # --- вспышка + осколки
        if T_FLASH - 0.10 <= t < T_FLASH + 0.35:
            I = 0.95 * float(sstep(T_FLASH - 0.06, T_FLASH + 0.01, t)) * (1 - float(sstep(T_FLASH + 0.02, T_FLASH + 0.16, t)))
            Rb = m * 0.22 + float(self.rr.max()) * 1.1 * ease_out_cubic((t - T_FLASH) / 0.11)
            I0 = I if t >= T_FLASH else 0.0
            bl = np.clip(1.5 * np.exp(-(self.rr / Rb) ** 4), 0, 1) * I0
            bl = np.maximum(bl, np.exp(-(self.rr / (0.16 * m)) ** 2) * I * 0.7)
            bl = np.clip(bl, 0, 1).astype(np.float32)
            P += bl[..., None]
            A += bl
            A = np.minimum(A, 1)
            P = np.minimum(P, A[..., None])
        if T_FLASH <= t < T_FLASH + 0.28:
            sh = self.shards
            k = t - T_FLASH
            lay = np.zeros((H, W), np.uint8)
            S0 = self.m * 0.31 * 0.75
            fade = 1 - k / 0.28
            for a, v, l, w, it in zip(sh["a"], sh["v"], sh["l"], sh["w"], sh["i"]):
                r1 = S0 + v * k
                r0 = r1 - l - v / FPS * 0.8
                p0 = (int((self.cx + math.cos(a) * r0) * 16), int((self.cy + math.sin(a) * r0) * 16))
                p1 = (int((self.cx + math.cos(a) * r1) * 16), int((self.cy + math.sin(a) * r1) * 16))
                cv2.line(lay, p0, p1, int(255 * it * fade), int(w), cv2.LINE_AA, 4)
            lf = lay.astype(np.float32) / 255
            lf = np.clip(lf + cv2.GaussianBlur(lf, (0, 0), 2.5 * s) * 0.8, 0, 1)
            P = P * (1 - lf[..., None]) + lf[..., None]
            A = lf + A * (1 - lf)

        # --- снег в конце
        if t >= T_MELT0:
            sn = self.snow
            fp, fa_ = self.small_flake
            dots = np.zeros((H, W), np.float32)
            for j in np.nonzero((t >= sn["tr"]) & (t < sn["tend"]))[0]:
                age = t - sn["tr"][j]
                life = sn["tend"][j] - sn["tr"][j]
                av = sn["amax"][j] * min(1.0, age / 0.10) * min(1.0, (sn["tend"][j] - t) / (0.45 * life))
                dx_ = sn["x"][j] - self.cx
                dy_ = sn["y"][j] - self.cy
                dn = math.hypot(dx_, dy_) + 1e-3
                outw = sn["vr"][j] * (1 - math.exp(-age * 3)) / 3
                x = sn["x"][j] + dx_ / dn * outw + sn["sway"][j] * math.sin(2 * math.pi * sn["fr"][j] * age + sn["ph"][j])
                y = sn["y"][j] + dy_ / dn * outw + sn["vy"][j] * age
                if sn["kind"][j]:
                    size = sn["size"][j]
                    sc = size / 40.0
                    rot = sn["rot0"][j] + sn["rotv"][j] * age
                    hs = int(math.ceil(size * 1.2)) + 2
                    M = cv2.getRotationMatrix2D((fa_.shape[1] / 2, fa_.shape[0] / 2), math.degrees(rot), sc)
                    M[0, 2] += hs - fa_.shape[1] / 2
                    M[1, 2] += hs - fa_.shape[0] / 2
                    pp = cv2.warpAffine(fp, M, (2 * hs, 2 * hs), flags=cv2.INTER_LINEAR)
                    aa = cv2.warpAffine(fa_, M, (2 * hs, 2 * hs), flags=cv2.INTER_LINEAR)
                    gp, ga = glow_of(pp, aa, max(1.0, size * 0.15), 0.35)
                    paste_over(P, A, (gp * 0.5 + pp) * av, np.clip(ga * 0.5 + aa, 0, 1) * av, x, y)
                else:
                    xi, yi = int(x), int(y)
                    if 0 <= xi < W and 0 <= yi < H:
                        dots[yi, xi] += av * sn["size"][j] ** 2
            if dots.any():
                dimg = np.clip(cv2.GaussianBlur(dots, (0, 0), 1.3 * s) * 2.2, 0, 0.95)
                P = P * (1 - dimg[..., None]) + dimg[..., None] * np.array([0.95, 0.98, 1.0], np.float32)
                A = dimg + A * (1 - dimg)

        A = np.clip(A, 0, 1)
        P = np.minimum(np.clip(P, 0, None), A[..., None])
        return P, A


def to_bgra8(P, A):
    safe = np.maximum(A, 1e-6)[..., None]
    rgb = np.where(A[..., None] > 1 / 512, P / safe, FALLBACK)
    rgb = np.clip(rgb, 0, 1)
    out = np.empty(A.shape + (4,), np.uint8)
    out[..., 0] = np.round(rgb[..., 2] * 255)
    out[..., 1] = np.round(rgb[..., 1] * 255)
    out[..., 2] = np.round(rgb[..., 0] * 255)
    out[..., 3] = np.round(A * 255)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--w", type=int, default=1920)
    ap.add_argument("--h", type=int, default=1080)
    ap.add_argument("--out", required=True)
    ap.add_argument("--frames", default="", help="список кадров через запятую (проба)")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    fr = Frost(args.w, args.h)
    idx = [int(x) for x in args.frames.split(",")] if args.frames else range(NFR)
    t0 = time.time()
    for i in idx:
        P, A = fr.frame(i)
        cv2.imwrite(os.path.join(args.out, f"f{i:04d}.png"), to_bgra8(P, A), [cv2.IMWRITE_PNG_COMPRESSION, 1])
        if i % 20 == 0:
            print(f"  кадр {i}/{NFR}  {time.time() - t0:.1f} с", flush=True)
    print(f"готово: {len(idx)} кадров за {time.time() - t0:.1f} с; точка перехода {int(round(T_CUT * 1000))} мс")


if __name__ == "__main__":
    sys.exit(main())
