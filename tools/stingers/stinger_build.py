"""Сборка стингера из PNG RGBA: ProRes 4444 + WebM VP9 alpha (+Opus), превью над сценами A/B, копия для TG,
лист кадров и проверки (покрытие в точке перехода, кайма, ровность). Превью и проверки идут по ДЕКОДИРОВАННОМУ webm.

python stinger_build.py --frames DIR --wav sfx.wav --out OUTDIR --name frost_stinger_1080p60 --w 1920 --h 1080 --cut-ms 1800
"""
import argparse
import json
import os
import subprocess

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FPS = 60


def run(cmd):
    subprocess.run(cmd, check=True)


def scene(W, H, letter, top, bottom, ink):
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    k = (0.75 * yy / H + 0.25 * xx / W)[..., None]
    img = (np.array(top, np.float32) * (1 - k) + np.array(bottom, np.float32) * k)
    vign = 1 - 0.18 * (((xx - W / 2) / W) ** 2 + ((yy - H / 2) / H) ** 2)[..., None] * 2
    img = np.clip(img * vign, 0, 255).astype(np.uint8)
    im = Image.fromarray(img)
    d = ImageDraw.Draw(im)
    font = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", int(min(W, H) * 0.34))
    bb = d.textbbox((0, 0), letter, font=font)
    x = (W - (bb[2] - bb[0])) / 2 - bb[0]
    y = (H - (bb[3] - bb[1])) / 2 - bb[1]
    d.text((x + 6, y + 8), letter, font=font, fill=tuple(int(c * 0.6) for c in top))
    d.text((x, y), letter, font=font, fill=ink)
    return np.asarray(im).astype(np.float32) / 255


def decode_rgba(path, W, H):
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-c:v", "libvpx-vp9", "-i", path, "-f", "rawvideo", "-pix_fmt", "rgba", "-"],
                         stdout=subprocess.PIPE)
    n = W * H * 4
    while True:
        b = p.stdout.read(n)
        if len(b) < n:
            break
        yield np.frombuffer(b, np.uint8).reshape(H, W, 4)
    p.wait()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", required=True)
    ap.add_argument("--wav", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--w", type=int, required=True)
    ap.add_argument("--h", type=int, required=True)
    ap.add_argument("--cut-ms", type=int, required=True)
    ap.add_argument("--hold-a", type=float, default=0.7)
    ap.add_argument("--hold-b", type=float, default=0.8)
    ap.add_argument("--preview-name", default="frost_stinger_preview")
    ap.add_argument("--sheet-name", default="")
    ap.add_argument("--skip-mov", action="store_true")
    a = ap.parse_args()
    W, H = a.w, a.h
    os.makedirs(a.out, exist_ok=True)
    pat = os.path.join(a.frames, "f%04d.png")
    mov = os.path.join(a.out, a.name + "_prores4444.mov")
    webm = os.path.join(a.out, a.name + ".webm")

    if not a.skip_mov:
      run(["ffmpeg", "-v", "error", "-y", "-framerate", str(FPS), "-i", pat, "-i", a.wav,
         "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", "-alpha_bits", "16", "-vendor", "apl0",
         "-c:a", "pcm_s16le", "-map", "0:v", "-map", "1:a", mov])
    # ключевой кадр в начале полного закрытия: иначе межкадровое предсказание VP9 оставляет единичные пиксели с альфой 254
    import glob
    key = 0
    for k, pth in enumerate(sorted(glob.glob(os.path.join(a.frames, "f*.png")))):
        if cv2.imread(pth, cv2.IMREAD_UNCHANGED)[..., 3].min() == 255:
            key = k
            break
    print("ключевой кадр VP9:", key)
    run(["ffmpeg", "-v", "error", "-y", "-framerate", str(FPS), "-i", pat, "-i", a.wav,
         "-force_key_frames", f"expr:eq(n,{key})",
         "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "18", "-row-mt", "1", "-deadline", "good",
         "-cpu-used", "2", "-auto-alt-ref", "0", "-metadata:s:v:0", "alpha_mode=1",
         "-c:a", "libopus", "-b:a", "160k", "-map", "0:v", "-map", "1:a", webm])

    # --- проверки и превью по декодированному webm
    A_img = scene(W, H, "A", (40, 92, 110), (22, 38, 70), (235, 242, 248))
    B_img = scene(W, H, "B", (238, 196, 160), (176, 104, 128), (255, 250, 245))
    cut_f = int(round(a.cut_ms / 1000 * FPS))
    na, nb = int(a.hold_a * FPS), int(a.hold_b * FPS)
    prev = os.path.join(a.out, a.preview_name + ".mp4")
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                            "-r", str(FPS), "-i", "-", "-i", a.wav, "-filter_complex",
                            f"[1:a]adelay={int(a.hold_a * 1000)}|{int(a.hold_a * 1000)},apad[a]",
                            "-map", "0:v", "-map", "[a]", "-shortest", "-c:v", "libx264", "-preset", "slow", "-crf", "16",
                            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", prev],
                           stdin=subprocess.PIPE)
    a8 = (A_img * 255).astype(np.uint8)
    b8 = (B_img * 255).astype(np.uint8)
    for _ in range(na):
        enc.stdin.write(a8.tobytes())
    stats = []
    sheet_src = {}
    prev_alpha = None
    for i, fr in enumerate(decode_rgba(webm, W, H)):
        al = fr[..., 3].astype(np.float32) / 255
        rgb = fr[..., :3].astype(np.float32) / 255
        base = A_img if i < cut_f else B_img
        comp = rgb * al[..., None] + base * (1 - al[..., None])
        c8 = (np.clip(comp, 0, 1) * 255 + 0.5).astype(np.uint8)
        enc.stdin.write(c8.tobytes())
        semi = (fr[..., 3] > 12) & (fr[..., 3] < 243)
        lum = float((rgb[semi] @ np.array([0.2126, 0.7152, 0.0722])).mean()) if semi.any() else None
        dmin = float(((rgb[semi] @ np.array([0.2126, 0.7152, 0.0722])) < 0.45).mean()) if semi.any() else 0.0
        change = float(np.abs(al - prev_alpha).mean()) if prev_alpha is not None else 0.0
        prev_alpha = al
        stats.append(dict(f=i, t=round(i / FPS, 4), amin=int(fr[..., 3].min()), amax=int(fr[..., 3].max()),
                          cover=float((fr[..., 3] == 255).mean()), semi_lum=lum, semi_dark_share=dmin,
                          alpha_change=change))
        sheet_src[i] = cv2.resize(c8, (W // 5, H // 5), interpolation=cv2.INTER_AREA)
    for _ in range(nb):
        enc.stdin.write(b8.tobytes())
    enc.stdin.close()
    enc.wait()

    # TG-копия
    tg = os.path.join(a.out, a.preview_name + "_tg.mp4")
    run(["ffmpeg", "-v", "error", "-y", "-i", prev, "-c:v", "libx264", "-preset", "slow", "-crf", "22",
         "-maxrate", "12M", "-bufsize", "24M", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
         "-movflags", "+faststart", tg])

    # лист кадров: 24 кадра стингера
    n = len(stats)
    idx = np.linspace(0, n - 1, 24).round().astype(int)
    if cut_f not in idx:
        idx[np.argmin(np.abs(idx - cut_f))] = cut_f
    tiles = []
    for i in idx:
        t = sheet_src[int(i)].copy()
        lab = f"{i / FPS * 1000:.0f} ms" + ("  CUT" if i == cut_f else "")
        cv2.putText(t, lab, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(t, lab, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 120), 1, cv2.LINE_AA)
        tiles.append(cv2.cvtColor(t, cv2.COLOR_RGB2BGR))
    cols = 6 if W > H else 8
    while len(tiles) % cols:
        tiles.append(np.zeros_like(tiles[0]))
    rows = [np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)]
    cv2.imwrite(os.path.join(a.out, a.sheet_name or ("sheet.jpg" if W > H else "sheet_vertical.jpg")), np.vstack(rows),
                [cv2.IMWRITE_JPEG_QUALITY, 90])

    full = [s["f"] for s in stats if s["amin"] == 255]
    # непрерывный отрезок полного покрытия вокруг точки перехода
    run_lo = run_hi = None
    if cut_f in full:
        run_lo = run_hi = cut_f
        while run_lo - 1 in full:
            run_lo -= 1
        while run_hi + 1 in full:
            run_hi += 1
    semi_l = [s["semi_lum"] for s in stats if s["semi_lum"] is not None]
    rep = dict(file=webm, frames=n, duration_s=n / FPS, cut_frame=cut_f, cut_ms=a.cut_ms,
               full_cover_frames=[run_lo, run_hi],
               full_cover_ms=None if run_lo is None else [round(run_lo / FPS * 1000), round((run_hi + 1) / FPS * 1000)],
               full_cover_len_ms=None if run_lo is None else round((run_hi - run_lo + 1) / FPS * 1000),
               first_frame_alpha_max=stats[0]["amax"], last_frame_alpha_max=stats[-1]["amax"],
               semi_transparent_mean_luma_min=min(semi_l) if semi_l else None,
               semi_transparent_dark_share_max=max(s["semi_dark_share"] for s in stats),
               alpha_change_max=max(s["alpha_change"] for s in stats))
    with open(os.path.join(a.out, "_check_" + a.name + ".json"), "w", encoding="utf-8") as f:
        json.dump(dict(summary=rep, frames=stats), f, ensure_ascii=False, indent=1)
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    for p in (mov, webm, prev, tg):
        if os.path.exists(p):
            print(f"{os.path.getsize(p) / 1e6:8.2f} MB  {p}")


if __name__ == "__main__":
    main()
