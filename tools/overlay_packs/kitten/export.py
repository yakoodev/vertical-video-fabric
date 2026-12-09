"""Экспорт набора: PNG с альфой, webm VP9 с альфой (yuva420p) для оверлеев, непрозрачный webm/mp4 для сцен,
лист кадров, проверка альфы обратным декодированием.

Рисунков 12 в секунду («на двойках»), видео 30 fps — ffmpeg повторяет рисунки 3-2-3-2.
Кадры идут в ffmpeg по трубе: на диск ничего промежуточного не пишется, в памяти один кадр.

    from export import render_loop, save_png, verify_alpha, contact_sheet, preview_on_bg

    def draw(d):                      # d — номер рисунка 0..n-1, вернуть uint8 (H, W, 4) RGBA или (H, W, 3) RGB
        ...
        return cv.rgba8()
    render_loop(draw, 120, "D:/.../alert_follow.webm", alpha=True)     # 10 с, VP9 + альфа
    print(verify_alpha("D:/.../alert_follow.webm"))                    # {'transparent': 0.83, 'opaque': 0.15, ...}
    preview_on_bg("D:/.../alert_follow.webm", "D:/.../alert_follow_preview.mp4")   # как это выглядит поверх игры
"""
from __future__ import annotations

import json
import os
import subprocess

import numpy as np
from PIL import Image

FPS_DRAW = 12
FPS = 30


def bleed(rgba: np.ndarray, color=(243, 231, 211)) -> np.ndarray:
    """Под полностью прозрачными пикселями ставит цвет бумаги — чтобы у кромок после сжатия не было белой каймы."""
    out = rgba.copy()
    z = out[..., 3] == 0
    out[z, 0], out[z, 1], out[z, 2] = color
    return out


def save_png(rgba: np.ndarray, path: str):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "RGBA" if rgba.shape[2] == 4 else "RGB"
    Image.fromarray(rgba, mode).save(path, optimize=True)


def render_loop(draw, n_draw: int, path: str, alpha=True, crf=None, fps_draw=FPS_DRAW, fps=FPS, on_progress=None,
                bleed_color=(243, 231, 211)):
    """Рендерит петлю из n_draw рисунков в файл. Расширение решает кодек:
    .webm → VP9 (alpha=True → yuva420p, прозрачный оверлей; alpha=False → yuv420p), .mp4 → H.264 (без альфы).
    Петля бесшовная, если draw(n_draw) совпал бы с draw(0) — следи за периодами в анимации."""
    first = draw(0)
    h, w, ch = first.shape
    if alpha and ch != 4:
        raise ValueError("alpha=True, а draw вернул RGB")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    src = ["-f", "rawvideo", "-pix_fmt", "rgba" if ch == 4 else "rgb24", "-s", f"{w}x{h}", "-framerate", str(fps_draw),
           "-i", "-"]
    dur = n_draw / fps_draw
    if path.endswith(".webm"):
        enc = ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", str(crf or (28 if alpha else 30)), "-row-mt", "1",
               "-deadline", "good", "-cpu-used", "2", "-pix_fmt", "yuva420p" if alpha else "yuv420p"]
        if alpha:
            enc += ["-auto-alt-ref", "0", "-metadata:s:v:0", "alpha_mode=1"]
    else:
        enc = ["-c:v", "libx264", "-crf", str(crf or 20), "-preset", "slow", "-tune", "animation", "-pix_fmt", "yuv420p",
               "-movflags", "+faststart"]
    cmd = ["ffmpeg", "-v", "error", "-y", *src, "-vf", f"fps={fps}", "-t", f"{dur:.4f}", *enc, path]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for d in range(n_draw):
            fr = first if d == 0 else draw(d)
            if ch == 4 and alpha:
                fr = bleed(fr, bleed_color)
            p.stdin.write(np.ascontiguousarray(fr).tobytes())
            if on_progress:
                on_progress(d)
        p.stdin.close()
        if p.wait() != 0:
            raise RuntimeError("ffmpeg упал: " + path)
    finally:
        if p.poll() is None:
            p.kill()          # только свой процесс
    return path


def probe(path: str) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=codec_name,pix_fmt,width,height,r_frame_rate,nb_frames:stream_tags=alpha_mode:"
                          "format=duration", "-of", "json", path], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def decode_frame(path: str, t=0.0, alpha=True) -> np.ndarray:
    """Декодирует кадр обратно. Для VP9 с альфой нужен именно декодер libvpx-vp9 — встроенный альфу теряет."""
    info = probe(path)["streams"][0]
    w, h = info["width"], info["height"]
    pre = ["-c:v", "libvpx-vp9"] if (alpha and info["codec_name"] == "vp9") else []
    raw = subprocess.run(["ffmpeg", "-v", "error", *pre, "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1", "-f", "rawvideo",
                          "-pix_fmt", "rgba", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(h, w, 4)


def verify_alpha(path: str, times=(0.0, 1.0)) -> dict:
    """Проверка, что альфа дожила до файла: доли прозрачных / полупрозрачных / непрозрачных пикселей."""
    info = probe(path)
    res = dict(codec=info["streams"][0]["codec_name"], tag_alpha_mode=info["streams"][0].get("tags", {}).get(
        "alpha_mode") or info["streams"][0].get("tags", {}).get("ALPHA_MODE"), duration=float(info["format"]["duration"]))
    tr, op, semi = [], [], []
    for t in times:
        a = decode_frame(path, t)[..., 3]
        tr.append(float((a < 8).mean()))
        op.append(float((a > 247).mean()))
        semi.append(float(((a >= 8) & (a <= 247)).mean()))
    res.update(transparent=round(float(np.mean(tr)), 4), opaque=round(float(np.mean(op)), 4),
               semi=round(float(np.mean(semi)), 4))
    res["ok"] = res["transparent"] > 0.01 and res["opaque"] > 0.001
    return res


def preview_on_bg(webm: str, out_mp4: str, bg="0x4a5a78"):
    """Прозрачный webm поверх ровного «игрового» фона → mp4 для просмотра (Telegram/плеер альфу не покажут)."""
    info = probe(webm)["streams"][0]
    w, h = info["width"] // 2 * 2, info["height"] // 2 * 2
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={bg}:s={w}x{h}:r={FPS}", "-c:v",
                    "libvpx-vp9", "-i", webm, "-filter_complex", "[0][1]overlay=shortest=1:format=auto", "-c:v",
                    "libx264", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_mp4], check=True)
    return out_mp4


def contact_sheet(video: str, out_jpg: str, every_s=1.0, cols=5, width=640, bg="0x4a5a78"):
    """Лист кадров (по одному в every_s секунд). Прозрачные webm кладутся на фон bg."""
    info = probe(video)
    st = info["streams"][0]
    dur = float(info["format"]["duration"])
    n = max(1, int(round(dur / every_s)))
    rows = (n + cols - 1) // cols
    step = int(round(FPS * every_s))
    tile = f"select='not(mod(n\\,{step}))',scale={width}:-2,tile={cols}x{rows}:padding=6:color=0x3a2a22"
    if st["codec_name"] == "vp9":
        cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={bg}:s={st['width']}x{st['height']}:r={FPS}",
               "-c:v", "libvpx-vp9", "-i", video, "-filter_complex", f"[0][1]overlay=shortest=1:format=auto,{tile}",
               "-frames:v", "1", "-fps_mode", "passthrough", "-q:v", "2", out_jpg]
    else:
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", video, "-vf", tile, "-frames:v", "1", "-fps_mode", "passthrough",
               "-q:v", "2", out_jpg]
    subprocess.run(cmd, check=True)
    return out_jpg
