"""Лист моделей через движок (node/scene3d, пресет psx, 360×640 — как в ролике): спереди, 3/4, сбоку + лицо.

    python tools/psx_chars/sheet.py render vanya,mark,mom,captain,he     → кадры в D:\\vvf-offload\\abaddon\\models\\frames
    python tools/psx_chars/sheet.py compose                              → D:\\vvf-offload\\abaddon\\models\\sheet.jpg
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parents[2]
PACKS = r"D:\vvf-offload\packs3d"
OUT = Path(r"D:\vvf-offload\abaddon\models")
FRAMES = OUT / "frames"
W, H = 360, 640
ANIMS = ["quaternius-animations/UAL1_Standard.glb", "quaternius-animations/UAL2_Standard.glb"]
NAMES = {"vanya": "Ваня, 5", "mark": "Марк, 8–9", "mom": "Мама, ~30", "captain": "Капитан Марцинов, ~45", "he": "«Он»"}
HEIGHT = {"vanya": 1.05, "mark": 1.30, "mom": 1.68, "captain": 1.82, "he": 2.35}
CLIP = {"he": "Zombie_Idle_Loop"}
# Виды: (имя, азимут камеры°, крупно ли)
VIEWS = [("front", 0, False), ("q34", 38, False), ("side", 90, False), ("face", 22, True)]


def psx_look():
    return {"name": "psx", "pixel": 3, "snap": 110, "jitter": 0.01, "texRes": 64, "animFps": 15}


def spec_for(char: str) -> tuple[dict, list[float]]:
    h = HEIGHT[char]
    keys, times = [], []
    for i, (nm, az, close) in enumerate(VIEWS):
        a = math.radians(az)
        fz = 0.0
        if close:
            ty = h * (0.93 if char not in ("vanya", "mark") else 0.9)
            if char == "he":  # сгорбленная поза: голова ниже и впереди
                ty, fz = h * 0.69, 0.5
            fov = 26
            d = (h * (0.19 if char != "he" else 0.15)) / math.tan(math.radians(fov / 2))
        else:
            ty = h * 0.52
            fov = 34
            d = (h * 1.12 / 2) / math.tan(math.radians(fov / 2))
        pos = [d * math.sin(a), ty + (0.05 * h if not close else 0.0), fz + d * math.cos(a)]
        tgt = [0, ty, fz]
        t0 = i * 1.0
        keys.append({"t": t0, "position": pos, "target": tgt, "fov": fov, "free": True})
        keys.append({"t": t0 + 0.999, "position": pos, "target": tgt, "fov": fov, "free": True})
        times.append(round(t0 + 0.5, 3))
    dur = len(VIEWS) * 1.0
    spec = {
        "version": 1, "width": W, "height": H, "fps": 30, "duration": dur,
        "objects": [{"id": "floor", "primitive": "box", "params": {"size": [8, 0.02, 8], "color": "#4a4b50", "roughness": 0.95, "flat": True},
                     "position": [0, -0.01, 0]}],
        "lights": [
            {"type": "ambient", "color": "#3a4048", "intensity": 0.7},
            {"type": "hemisphere", "color": "#6a7a90", "ground": "#2a2018", "intensity": 0.6},
            {"type": "directional", "id": "key", "color": "#ffe2bc", "intensity": 2.8, "position": [2.0, 3.0, 3.0], "target": [0, h * 0.5, 0]},
            {"type": "directional", "id": "rim", "color": "#a8bce0", "intensity": 1.4, "position": [-2.0, 2.5, -2.5], "target": [0, h * 0.5, 0]},
            {"type": "directional", "id": "fill", "color": "#c8d0e0", "intensity": 0.6, "position": [-2.5, 1.0, 2.0], "target": [0, h * 0.5, 0]},
        ],
        "characters": [{"id": char, "model": f"builtin/abaddon/{char}.glb", "height": h, "animations": ANIMS,
                        "path": [{"t": 0, "p": [0, 0]}], "facing": [{"t": 0, "yaw": 0}],
                        "actions": [{"clip": CLIP.get(char, "Idle_Loop"), "start": 0, "end": dur + 1, "fade": 0.0}]}],
        "environment": {"background": "#4a4e57", "fog": {"color": "#4a4e57", "near": 9, "far": 30}, "exposure": 1.0, "envIntensity": 0.03,
                        "post": {"grain": 0.04, "vignette": 0.3}},
        "presets": {"look": psx_look()},
        "camera": {"keys": keys, "clamp": False, "fill": {"intensity": 0.5, "color": "#aab4c8"}},
        "quality": {"antialias": False, "shadowSize": 512},
    }
    return spec, times


def node_render(spec: dict, name: str, times: list[float], out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / f"{name}.json"
    p.write_text(json.dumps(spec, ensure_ascii=False), "utf-8")
    cmd = ["node", str(REPO / "node" / "scene3d" / "render.mjs"), "--spec", str(p), "--packs", PACKS, "--gl", "swiftshader",
           "--workers", "1", "--preview", ",".join(str(t) for t in times), "--preview-dir", str(out_dir / name)]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(REPO))
    last = (res.stdout.strip().splitlines() or ["{}"])[-1]
    try:
        info = json.loads(last)
    except Exception:
        info = {"ok": False, "raw": res.stdout[-1500:]}
    if not info.get("ok"):
        info["err"] = res.stderr[-2500:]
    return info


def render(chars: list[str]):
    for ch in chars:
        spec, times = spec_for(ch)
        info = node_render(spec, ch, times, FRAMES)
        print(ch, info.get("ok"), [p.get("file") if isinstance(p, dict) else p for p in info.get("previews", [])][:4], (info.get("err") or "")[-800:])


def frame_files(ch: str) -> list[Path]:
    d = FRAMES / ch
    return sorted(d.glob("*.png"))


def font(sz):
    for f in (r"C:\Windows\Fonts\consola.ttf", r"C:\Windows\Fonts\arial.ttf"):
        try:
            return ImageFont.truetype(f, sz)
        except OSError:
            pass
    return ImageFont.load_default()


def compose(chars: list[str], out: Path, scale=1):
    cols = len(VIEWS)
    lab = 34
    sheet = Image.new("RGB", (cols * W * scale, len(chars) * (H * scale + lab)), (12, 12, 14))
    d = ImageDraw.Draw(sheet)
    f = font(22)
    for r, ch in enumerate(chars):
        files = frame_files(ch)
        y0 = r * (H * scale + lab)
        d.text((10, y0 + 6), f"{NAMES.get(ch, ch)}   (спереди · 3/4 · сбоку · лицо — psx, 360×640)", fill=(225, 220, 210), font=f)
        for c, fp in enumerate(files[:cols]):
            im = Image.open(fp).convert("RGB")
            if im.size != (W, H):
                im = im.resize((W, H), Image.NEAREST)
            if scale != 1:
                im = im.resize((W * scale, H * scale), Image.NEAREST)
            sheet.paste(im, (c * W * scale, y0 + lab))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=92)
    print("SHEET", out, sheet.size)


def main():
    cmd = sys.argv[1]
    chars = sys.argv[2].split(",") if len(sys.argv) > 2 else list(NAMES)
    if cmd == "render":
        render(chars)
    elif cmd == "compose":
        compose(chars, OUT / "sheet.jpg")


if __name__ == "__main__":
    main()
