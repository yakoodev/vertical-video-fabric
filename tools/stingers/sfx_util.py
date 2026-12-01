"""Общие функции звука для стингеров: чтение CC0-паков через ffmpeg, питч, фильтры, реверб, лимитер, громкость."""
import os
import re
import subprocess

import cv2
import numpy as np

SR = 48000
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PACKS = os.path.join(REPO, "vendor", "packs")
_cache = {}


def load(rel):
    """rel = 'freesound/triangle.ogg' или 'kenney-impact/impactGlass_light_000.ogg' -> float32 (N, 2)."""
    if rel in _cache:
        return _cache[rel]
    path = os.path.join(PACKS, rel)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
                         capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32).reshape(-1, 2).copy()
    _cache[rel] = x
    return x


def pitch(x, f):
    """Переразбор частоты (меняет и высоту, и длину)."""
    if abs(f - 1) < 1e-6:
        return x
    n = int(len(x) / f)
    src = np.arange(n) * f
    i = np.arange(len(x))
    return np.stack([np.interp(src, i, x[:, c]) for c in range(x.shape[1])], 1).astype(np.float32)


def fft_filter(x, hp=None, lp=None, order=2):
    n = len(x)
    X = np.fft.rfft(x, axis=0)
    fr = np.fft.rfftfreq(n, 1 / SR)
    g = np.ones_like(fr)
    if hp:
        g *= 1 / np.sqrt(1 + (hp / np.maximum(fr, 1e-3)) ** (2 * order))
    if lp:
        g *= 1 / np.sqrt(1 + (fr / lp) ** (2 * order))
    return np.fft.irfft(X * g[:, None], n=n, axis=0).astype(np.float32)


def env_fade(x, fi=0.003, fo=0.01):
    n = len(x)
    e = np.ones(n, np.float32)
    a, b = int(fi * SR), int(fo * SR)
    if a > 0:
        e[:min(a, n)] = np.linspace(0, 1, min(a, n))
    if b > 0:
        e[-min(b, n):] *= np.linspace(1, 0, min(b, n))
    return x * e[:, None]


def place(buf, x, t, gain=1.0, pan=0.0):
    i = int(round(t * SR))
    if i < 0:
        x = x[-i:]
        i = 0
    n = min(len(x), len(buf) - i)
    if n <= 0:
        return
    l = math.cos((pan + 1) * math.pi / 4) * math.sqrt(2)
    r = math.sin((pan + 1) * math.pi / 4) * math.sqrt(2)
    buf[i:i + n, 0] += x[:n, 0] * gain * l
    buf[i:i + n, 1] += x[:n, 1] * gain * r


def reverb(x, rt60=1.2, wet=0.2, seed=1, hp=300):
    rng = np.random.default_rng(seed)
    n = int(rt60 * SR)
    tt = np.arange(n) / SR
    ir = rng.normal(0, 1, (n, 2)).astype(np.float32) * np.exp(-6.9 * tt / rt60)[:, None]
    ir[: int(0.012 * SR)] = 0  # предзадержка
    ir = fft_filter(ir, hp=hp, lp=9000)
    ir /= np.sqrt((ir ** 2).sum(0, keepdims=True)) + 1e-9
    m = len(x) + n
    L = 1 << int(np.ceil(np.log2(m)))
    X = np.fft.rfft(x, L, axis=0)
    I = np.fft.rfft(ir, L, axis=0)
    y = np.fft.irfft(X * I, L, axis=0)[: len(x)].astype(np.float32)
    return x * (1 - wet) + y * wet * 1.6


def limiter(x, ceil_db=-1.2, look_ms=4.0, rel_ms=60.0):
    thr = 10 ** (ceil_db / 20)
    pk = np.abs(x).max(1)
    g = np.minimum(1.0, thr / np.maximum(pk, 1e-9)).astype(np.float32)
    k = int(look_ms * SR / 1000) * 2 + 1
    g = cv2.erode(g.reshape(1, -1), np.ones((1, k), np.uint8)).ravel()
    r = int(rel_ms * SR / 1000) | 1
    g2 = cv2.blur(g.reshape(1, -1), (k, 1)).ravel()
    g = np.minimum(g, g2)
    # медленное восстановление
    out = np.empty_like(g)
    a = np.exp(-1.0 / (rel_ms * SR / 1000))
    cur = 1.0
    for i in range(len(g)):  # 160k отсчётов, приемлемо
        cur = g[i] if g[i] < cur else a * cur + (1 - a) * g[i]
        out[i] = cur
    return x * out[:, None]


def measure(path):
    """-> (max short-term LUFS, integrated LUFS, true peak dBTP). Короткий файл обкладывается тишиной, чтобы окно 3 с прошло по всему звуку."""
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-v", "verbose", "-i", path, "-af",
                        "adelay=3000|3000,apad=pad_dur=3,ebur128=peak=true:framelog=verbose",
                        "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    txt = p.stderr
    st = [float(v) for v in re.findall(r"S:\s*(-?[\d.]+)", txt) if float(v) > -120]
    integ = re.findall(r"I:\s*(-?[\d.]+) LUFS", txt)
    tp = re.findall(r"Peak:\s*(-?[\d.]+|-inf) dBFS", txt)
    return (max(st) if st else None, float(integ[-1]) if integ else None, float(tp[-1]) if tp else None)


import math  # noqa: E402
