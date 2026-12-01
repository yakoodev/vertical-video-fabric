"""Звук стингера «Морозный» только из CC0-паков репо (vendor/packs/freesound и kenney-impact, оба CC0-1.0).
python frost_sfx.py <out.wav> [target_short_term_lufs=-14]"""
import os
import subprocess
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import sfx_util as u  # noqa: E402
from frost_stinger_v1 import DUR, T_FLASH, T_LAND, T_FALL0, T_ICE0, T_MELT0, T_MELT1  # noqa: E402

SR = u.SR
rng = np.random.default_rng(11)
SNOW = [f"kenney-impact/footstep_snow_{i:03d}.ogg" for i in range(5)]
GLASS_L = [f"kenney-impact/impactGlass_light_{i:03d}.ogg" for i in range(5)]
GLASS_M = [f"kenney-impact/impactGlass_medium_{i:03d}.ogg" for i in range(5)]
GLASS_H = [f"kenney-impact/impactGlass_heavy_{i:03d}.ogg" for i in range(5)]


def grain(src, dur, pf, off_max=0.08):
    x = u.load(src)
    o = int(rng.uniform(0, off_max) * SR)
    n = int(dur * SR * pf)
    g = x[o:o + n]
    g = u.pitch(g, pf)
    w = np.hanning(len(g)).astype(np.float32) ** 0.7
    return g * w[:, None]


def build():
    N = int(DUR * SR)
    dry = np.zeros((N, 2), np.float32)

    # 1. треск инея: гранулы снега и стекла, плотность растёт
    crk = np.zeros_like(dry)
    t = 0.04
    while t < T_FLASH - 0.05:
        rate = 14 + 46 * min(1, t / 1.3)
        src = SNOW[rng.integers(5)] if rng.random() < 0.6 else GLASS_L[rng.integers(5)]
        pf = rng.uniform(1.5, 2.7)
        g = grain(src, rng.uniform(0.02, 0.06), pf)
        env = min(1, t / 0.35) * (1 - 0.5 * max(0, (t - 1.2) / 0.35))
        u.place(crk, g, t, rng.uniform(0.10, 0.35) * env, rng.uniform(-0.8, 0.8))
        t += rng.exponential(1 / rate)
    crk = u.fft_filter(crk, hp=900)
    dry += crk * 0.9

    # 2. сосулька: тонкий «тиньк» при появлении, свист падения, кристаллизация
    u.place(dry, u.fft_filter(u.pitch(u.load(GLASS_L[2]), 2.2), hp=1500), T_ICE0, 0.18, 0.0)
    wf = u.fft_filter(u.pitch(u.load("freesound/whoosh-1.ogg"), 1.35), hp=700)
    wf = wf[::-1].copy()  # нарастает к приземлению
    u.place(dry, u.env_fade(wf, 0.02, 0.005), T_LAND - len(wf) / SR, 0.55, 0.0)
    u.place(dry, u.fft_filter(u.pitch(u.load(GLASS_M[1]), 1.7), hp=1200), T_LAND, 0.40, 0.0)
    u.place(dry, u.fft_filter(u.pitch(u.load("freesound/ding.ogg"), 1.5), hp=800), T_LAND - 0.03, 0.30, 0.0)

    # 3. ледяной вжух, пока снежинка растёт и крутится
    rs = u.fft_filter(u.load("freesound/riser-2.ogg"), hp=500)
    rise = np.zeros_like(dry)
    u.place(rise, rs, T_FLASH - 1.62, 1.0)
    tt = np.arange(N) / SR
    ramp = np.clip((tt - (T_LAND - 0.05)) / 0.45, 0, 1) * (tt < T_FLASH + 0.04)
    dry += rise * ramp[:, None].astype(np.float32) * 0.85
    wh = u.fft_filter(u.load("freesound/whoosh-3.ogg"), hp=900)
    u.place(dry, u.env_fade(wh, 0.2, 0.3), T_LAND - 0.30, 0.45, 0.0)

    # 4. вспышка: звонкий треугольник + ледяной удар
    tri = u.load("freesound/triangle.ogg")
    u.place(dry, tri, T_FLASH, 0.70, -0.1)
    u.place(dry, u.pitch(tri, 1.5), T_FLASH + 0.004, 0.45, 0.25)
    u.place(dry, u.fft_filter(u.load(GLASS_H[0]), hp=250), T_FLASH, 0.40, -0.15)
    u.place(dry, u.fft_filter(u.pitch(u.load(GLASS_H[3]), 1.25), hp=400), T_FLASH + 0.012, 0.28, 0.2)
    for k in range(10):  # россыпь осколков
        tk = T_FLASH + 0.03 + rng.uniform(0, 0.25)
        g = u.fft_filter(u.pitch(u.load(GLASS_L[rng.integers(5)]), rng.uniform(1.8, 3.0)), hp=2000)
        u.place(dry, g, tk, rng.uniform(0.08, 0.22) * (1 - (tk - T_FLASH) / 0.35), rng.uniform(-0.9, 0.9))

    # 5. таяние: мягкий вжух и искристая россыпь
    w2 = u.fft_filter(u.load("freesound/whoosh-2.ogg"), hp=600, lp=9000)
    u.place(dry, u.env_fade(w2, 0.05, 0.1), T_MELT0 - 0.12, 0.40, 0.0)
    u.place(dry, u.fft_filter(u.pitch(tri, 2.0), hp=1500), T_MELT0 + 0.02, 0.16, 0.3)
    for k in range(16):
        tk = T_MELT0 + rng.uniform(0.0, (T_MELT1 - T_MELT0) + 0.25)
        g = u.fft_filter(u.pitch(u.load(GLASS_L[rng.integers(5)]), rng.uniform(2.2, 3.4)), hp=2500)
        u.place(dry, g, tk, rng.uniform(0.05, 0.14), rng.uniform(-0.9, 0.9))

    wet = u.reverb(dry, rt60=1.3, wet=0.22)
    # хвост к концу файла
    fo = int(0.25 * SR)
    wet[-fo:] *= np.linspace(1, 0, fo)[:, None] ** 2
    return wet


def write_wav(path, x):
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", str(SR), "-ac", "2", "-i", "-", path],
                   input=pcm, check=True)


def main():
    out = sys.argv[1]
    target = float(sys.argv[2]) if len(sys.argv) > 2 else -14.0
    x = build()
    x = x / (np.abs(x).max() + 1e-9) * 0.5
    for it in range(6):
        y = u.limiter(x, -2.2)
        gr = 20 * np.log10(np.abs(y).max() / (np.abs(x).max() + 1e-9) + 1e-9)
        write_wav(out, y)
        st, integ, tp = u.measure(out)
        print(f"  проход {it}: short-term max {st} LUFS, integrated {integ}, true peak {tp} dBTP, лимитер срезал пик на {-gr:.1f} дБ")
        if st is not None and abs(st - target) < 0.3 and tp is not None and tp <= -1.0:
            break
        x = x * 10 ** ((target - st) / 20)
    print("ok", out)


if __name__ == "__main__":
    main()
