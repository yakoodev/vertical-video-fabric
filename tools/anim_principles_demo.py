"""Демо слоя принципов анимации (node/scene3d/src/anim/, ``spec.animation``) — по планy на каждый принцип:

    а) на двойках + холды (слева — «на единицах», плавно; справа — на двойках, изинг только в холды);
    б) упреждение (замах-присед перед рывком и ударом);
    в) подмена смазом (полоса скорости + шлейф по земле на рывке, диск-вертушка на вращении);
    г) зависание в апексе прыжка;
    д) удар: ударные завитки, стоп-кадр 3 кадра, тряска камеры; ж) камера по событию — низкий голландский угол;
    е) захлёст: хохолок, ушки и шарф отстают от корпуса на 2–4 кадра.

    python tools/anim_principles_demo.py D:/vvf-offload/memes/anim_principles [--preview 1,4,7] [--small]

Выход: demo.mp4 (1280×720, 30 к/с, подписи сверху), demo_sheet.jpg (лист кадров по принципам).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import meme3d_hero_claude as H  # noqa: E402
import meme3d_pilot as P1  # noqa: E402

FPS = 30
W, H_ = 1280, 720
FONTS = (ROOT.parent.parent.parent if ".claude" in str(ROOT) else ROOT) / "vendor" / "fonts"
S = 0.3  # ширина корпуса Клода (м)
GAP = 3.0  # площадки принципов вдоль x
SECTIONS = [  # (код, подпись, t0, t1)
    ("a", "а) на двойках + холды", 0.0, 3.6),
    ("b", "б) упреждение", 3.6, 6.4),
    ("c", "в) подмена смазом: полоса, шлейф, диск", 6.4, 9.8),
    ("d", "г) зависание в апексе", 9.8, 12.4),
    ("e", "д) удар: завитки, стоп-кадр, тряска · ж) камера", 12.4, 15.6),
    ("f", "е) захлёст: хохолок, ушки, шарф", 15.6, 19.2),
]
DUR = SECTIONS[-1][3]
SEC = {k: (a, b) for k, _l, a, b in SECTIONS}


def X(code: str) -> float:
    return "abcdef".index(code) * GAP


def dangles(color: str = "#2b2230") -> list[dict]:
    """Хохолок (три пряди), два ушка-лепестка, шарф сзади — на корпусе Клода (якорь body: низ корпуса — y 0)."""
    top = 0.56 * S
    out = [
        {"anchor": "body", "at": [x, top - 0.004, -0.01], "dir": [dx, 1, -0.15], "length": 0.07, "segs": 3, "width": 0.018, "taper": 0.6,
         "color": color, "lag": 3, "name": f"tuft{i}", "seed": i}
        for i, (x, dx) in enumerate(((-0.018, -0.35), (0.0, 0.0), (0.018, 0.35)))
    ]
    out += [
        {"anchor": "body", "at": [sx * 0.11, top - 0.004, -0.02], "dir": [sx * 0.6, 1, 0], "length": 0.05, "segs": 2, "width": 0.032, "depth": 0.012,
         "taper": 0.45, "color": "#c15f3c", "tip": "#2b2230", "lag": 2, "name": f"ear{sx}", "freq": 4.0}
        for sx in (-1, 1)
    ]
    out += [{"anchor": "body", "at": [0.06, 0.05, -0.078], "dir": [0.3, -1, -0.5], "length": 0.11, "segs": 4, "width": 0.03, "depth": 0.008,
             "taper": 0.2, "color": "#3b7dd8", "tip": "#2f5fb0", "lag": 4, "name": "scarf", "freq": 2.6, "damping": 0.28}]
    return out


def claude(cid: str, x: float, pose: list[dict], face: list[dict] | None = None, move: list[dict] | None = None, yaw: float = 0) -> dict:
    ch = H.hero(pose, face or [{"t": 0, "expr": "focused", "look": [0, 0]}], None, position=[x, 0, 0], yaw=yaw, width=S, char_id=cid,
                label="Claude", glow=0.06, step_fps=0, seed=3)
    ch["plantFeet"] = True
    if move:
        ch["move"] = move
    return ch


def kodex(cid: str, x: float, pose: list[dict], move: list[dict] | None = None, yaw: float = -20) -> dict:
    out = {"id": cid, "style": "kodex2", "variant": "g", "width": 0.27, "position": [x, 0, 0], "yaw": yaw, "pose": pose,
           "face": [{"t": 0, "expr": "calm", "look": [-0.3, 0]}], "seed": 4, "plantFeet": True}
    if move:
        out["move"] = move
    return out


# --------------------------------------------------------------------------- хореография по площадкам


def sec_a() -> list[dict]:
    """Одинаковые ключи: слева на единицах, плавно; справа — «на двойках», холды, изинг только в холды."""
    t0 = SEC["a"][0]
    beats = [  # (t, поля) — машет, кивает, наклоняется
        (0.5, {"armR": "up", "lean": -6, "tilt": 8}), (1.1, {"armR": "wave", "armL": "hips", "tilt": -8}),
        (1.7, {"armR": "rest", "armL": "up", "lean": 10, "tilt": 0}), (2.4, {"armL": "rest", "lean": 0, "squash": 1.05}),
        (3.0, {"squash": 1.0, "armR": "point"}),
    ]
    smooth = [{"t": 0, "armL": "rest", "armR": "rest", "lean": 0, "tilt": 0, "squash": 1.0}] + \
             [{"t": t0 + t, "ease": "inOutSine", **f} for t, f in beats]
    stepped = [{"t": 0, "armL": "rest", "armR": "rest", "lean": 0, "tilt": 0, "squash": 1.0}] + \
              [{"t": t0 + t, "dur": 0.16, "hold": 0.3, **f} for t, f in beats]
    x = X("a")
    return [claude("a_smooth", x - 0.22, smooth, yaw=10), claude("a_stepped", x + 0.22, stepped, yaw=-10)]


def sec_b() -> list[dict]:
    """Рывок вперёд и удар ручкой: перед каждым — замах назад и присед (antic), удар с перелётом (overshoot)."""
    t0, x = SEC["b"][0], X("b")
    pose = [
        {"t": 0, "armL": "rest", "armR": "rest", "lean": 0, "squash": 1.0},
        {"t": t0 + 0.9, "dur": 0.32, "antic": {"amount": 0.9, "dur": 0.2, "crouch": 0.86}, "overshoot": 0.25, "hold": 0.35,
         "lean": 18, "armR": "jab", "armL": "back"},
        {"t": t0 + 1.7, "dur": 0.2, "hold": 0.2, "lean": 0, "armR": "rest", "armL": "rest"},
        {"t": t0 + 2.4, "dur": 0.3, "antic": {"amount": 1.0, "dur": 0.2, "crouch": 0.84}, "overshoot": 0.2, "hold": 0.3,
         "lean": -4, "tilt": 10, "armL": "up", "armR": "up"},
    ]
    face = [{"t": 0, "expr": "focused"}, {"t": t0 + 0.75, "expr": "angry"}, {"t": t0 + 2.2, "expr": "happy"}]
    return [claude("b_hero", x, pose, face)]


def sec_c() -> tuple[list[dict], list[dict]]:
    """Рывок на 0.9 м за 3 кадра: полоса скорости + шлейф; потом оборот на месте за 3 кадра — диск-вертушка."""
    t0, x = SEC["c"][0], X("c")
    td, ts = t0 + 0.9, t0 + 2.2
    move = [{"t": 0, "position": [x - 0.45, 0, 0]}, {"t": td, "position": [x - 0.45, 0, 0]},
            {"t": td + 3 / FPS, "position": [x + 0.45, 0, 0], "ease": "linear"}]
    pose = [
        {"t": 0, "lean": 0, "turn": 0, "armL": "rest", "armR": "rest", "squash": 1.0},
        {"t": td, "dur": 0.25, "antic": {"amount": 0.6, "crouch": 0.85}, "lean": 22, "armL": "back", "armR": "back"},
        {"t": td + 6 / FPS, "ease": "outBack", "hold": 0.4, "lean": -6, "armL": "rest", "armR": "rest", "squash": 1.0},
        {"t": ts, "ease": "step", "turn": 0},
        {"t": ts + 3 / FPS, "ease": "linear", "turn": 720},
        {"t": ts + 4 / FPS, "ease": "outBack", "turn": 720, "armL": "up", "armR": "up"},
    ]
    smears = [
        {"t": td, "kind": "streak", "char": "c_hero", "frames": 3, "size": 0.16, "hide": True},
        {"t": td + 1 / FPS, "kind": "trail", "char": "c_hero", "frames": 2, "size": 0.12, "fade": 0.7, "fromT": td},
        {"t": ts, "kind": "disc", "char": "c_hero", "frames": 3, "size": 0.36, "colors": ["#d97757", "#2b2230"], "spin": 40},
    ]
    return [claude("c_hero", x, pose, move=move)], smears


def sec_d() -> tuple[list[dict], dict]:
    t0, x = SEC["d"][0], X("d")
    pose = [{"t": 0, "armL": "rest", "armR": "rest", "lean": 0},
            {"t": t0 + 0.75, "dur": 0.1, "armL": "up", "armR": "up", "lean": -4},
            {"t": t0 + 1.6, "dur": 0.12, "armL": "rest", "armR": "rest", "lean": 0}]
    face = [{"t": 0, "expr": "focused"}, {"t": t0 + 0.6, "expr": "happy"}]
    return [claude("d_hero", x, pose, face)], {"jumps": [{"t": t0 + 0.7, "height": 0.55, "up": 0.26, "hang": 5, "down": 0.15}]}


def sec_e() -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """Клод подлетает к Кодексу и бьёт: завитки на Кодексе, стоп-кадр 3 кадра, тряска; на ударе — низкий
    голландский угол (камера по событию), Кодекс отлетает."""
    t0, x = SEC["e"][0], X("e")
    th = t0 + 1.2  # контакт
    move = [{"t": 0, "position": [x - 0.5, 0, 0]}, {"t": th - 0.25, "position": [x - 0.5, 0, 0]},
            {"t": th - 0.05, "position": [x - 0.14, 0, 0], "ease": "inQuad"}]
    pose = [{"t": 0, "lean": 0, "armR": "rest", "armL": "rest", "squash": 1.0},
            {"t": th - 0.05, "dur": 0.3, "antic": {"amount": 0.8, "crouch": 0.85}, "lean": 16, "armL": "jab", "armR": "back"},
            {"t": th + 0.6, "dur": 0.15, "hold": 0.3, "lean": 0, "armL": "rest", "armR": "rest"}]
    face = [{"t": 0, "expr": "focused"}, {"t": th - 0.4, "expr": "angry"}]
    kmove = [{"t": 0, "position": [x + 0.08, 0, 0]}, {"t": th, "position": [x + 0.08, 0, 0]},
             {"t": th + 0.25, "position": [x + 0.5, 0, 0.02], "ease": "outCubic"}]
    kpose = [{"t": 0, "lean": 0, "tilt": 0, "armL": "mug", "armR": "rest", "squash": 1.0},
             {"t": th, "ease": "step", "lean": -28, "tilt": -18, "armL": "up", "armR": "up", "squash": 0.86},
             {"t": th + 0.4, "ease": "outBack", "lean": -8, "tilt": -6, "squash": 1.0},
             {"t": th + 1.1, "dur": 0.2, "lean": 0, "tilt": 0, "armL": "mug", "armR": "rest"}]
    impacts = [{"t": th, "char": "e_kodex", "bone": "body", "offset": [-0.06, 0.04, 0.05], "style": "swirl", "size": 0.34, "frames": 6,
                "freeze": 3, "shake": 0.02, "shakeDur": 0.4, "flash": 0.35}]
    cam = [{"t": th - 0.12, "dur": 0.9, "kind": "dutch_low", "subject": "e_kodex", "side": -1, "dist": 0.75, "fov": 44}]
    return [claude("e_hero", x, pose, face, move=move), kodex("e_kodex", x, kpose, move=kmove)], impacts, cam, []


def sec_f() -> tuple[list[dict], dict]:
    """Резкие повороты и наклоны с холдами: корпус встаёт, хохолок, ушки и шарф доходят позже и пружинят."""
    t0, x = SEC["f"][0], X("f")
    pose = [{"t": 0, "turn": 0, "lean": 0, "tilt": 0, "armL": "rest", "armR": "rest"}]
    for i, (tt, f) in enumerate([(0.5, {"turn": -55, "tilt": 12}), (1.2, {"turn": 45, "tilt": -14, "lean": 8}),
                                 (1.9, {"turn": 0, "tilt": 0, "lean": -10}), (2.6, {"lean": 14, "tilt": 6}), (3.2, {"lean": 0, "tilt": 0})]):
        pose.append({"t": t0 + tt, "dur": 0.1, "hold": 0.45, **f})
    return [claude("f_hero", x, pose, yaw=-25)], {"jumps": [{"t": t0 + 2.95, "height": 0.25, "up": 0.16, "hang": 3, "down": 0.12}]}


# --------------------------------------------------------------------------- сцена


def stage() -> list[dict]:
    span = GAP * 6 + 2
    return [
        {"id": "floor", "primitive": "rounded_box", "params": {"size": [span, 0.06, 3.0], "color": "#d9c7b0", "radius": 0.01}, "position": [GAP * 2.5, -0.06, 0]},
        {"id": "wall", "primitive": "box", "params": {"size": [span, 6.0, 0.05], "color": "#7fa7c9"}, "position": [GAP * 2.5, -0.03, -0.7]},
    ] + [
        {"id": f"mat_{c}", "primitive": "rounded_box", "params": {"size": [1.4, 0.004, 0.7], "color": "#cbb79b", "radius": 0.002},
         "position": [X(c), 0, 0]} for c in "abcdef"
    ]


def camera() -> dict:
    keys = []
    frames = {"a": (1.2, 0.09), "b": (1.0, 0.1), "c": (1.85, 0.12), "d": (2.0, 0.36), "e": (1.6, 0.12), "f": (1.15, 0.16)}
    for code, _l, a, b in SECTIONS:
        d, y = frames[code]
        x = X(code)
        p, g = ([x + 0.8, y + 0.2, 0.95], [x, y + 0.06, 0]) if code == "f" else ([x, y + d * 0.28, d], [x, y, 0])
        k0 = {"t": a, "position": p, "target": g, "fov": 34, "roll": 0, "ease": "linear"}
        if keys:
            k0["cut"] = True
        keys.append(k0)
        keys.append({"t": round(b - 0.001, 3), "position": [p[0], p[1], p[2] * 0.96], "target": g, "fov": 34, "roll": 0, "ease": "linear"})
    return {"fov": 34, "keys": keys, "clamp": False}


def build_spec() -> dict:
    chars = sec_a() + sec_b()
    c_chars, smears = sec_c()
    d_chars, d_anim = sec_d()
    e_chars, impacts, cam, _ = sec_e()
    f_chars, f_anim = sec_f()
    chars += c_chars + d_chars + e_chars + f_chars
    per = {c["id"]: {} for c in chars if c["style"] == "critter"}
    for cid in per:
        per[cid]["overlap"] = dangles()
    per["a_smooth"].update({"on": 1, "holds": False})
    per["d_hero"].update(d_anim)
    per["f_hero"].update(f_anim)
    anim = {"fps": FPS, "on": 2, "characters": per, "smears": smears, "impacts": impacts, "camera": cam}
    env = {"background": "#2a3146", "fog": False, "exposure": 1.0, "envIntensity": 0.0, "toneMapping": "neutral",
           "toon": {"preset": "ink", "outline": {"width": 4.5, "ref": 1.9}},
           "post": {"ao": 0, "bloom": {"strength": 0.15, "radius": 0.3, "threshold": 1.05}, "vignette": 0.25, "grain": 0.03, "ca": 0.0,
                    "grade": {"saturation": 1.05, "contrast": 1.04}}}
    lights = [{"type": "hemisphere", "color": "#fff4e6", "ground": "#6a5a6e", "intensity": 1.4},
              {"type": "directional", "color": "#fff1dc", "intensity": 2.2, "position": [GAP * 2.5 + 9, 5, 1.5], "target": [GAP * 2.5, 0, 0],
               "castShadow": True, "shadow": {"size": 4096, "extent": 11}}]
    return {"width": W, "height": H_, "fps": FPS, "duration": DUR, "environment": env, "lights": lights, "objects": stage(),
            "camera": camera(), "characters": chars, "animation": anim, "quality": {"shadows": True, "shadowSize": 2048, "antialias": True}}


# --------------------------------------------------------------------------- подписи и лист


def label_png(text: str, out: Path, size: int = 38) -> Path:
    from PIL import Image, ImageDraw, ImageFont

    f = ImageFont.truetype(str(FONTS / "Montserrat-ExtraBold.ttf"), size)
    tw = int(f.getlength(text)) + 40
    im = Image.new("RGBA", (tw, size + 30), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, tw - 1, size + 29), radius=14, fill=(20, 18, 28, 200))
    d.text((20, 13), text, font=f, fill=(255, 240, 220, 255))
    im.save(out)
    return out


def with_labels(raw: Path, out: Path, work: Path) -> None:
    items = []
    for code, text, a, b in SECTIONS:
        items.append((label_png(text, work / f"lab_{code}.png"), a, b, "(W-w)/2", "24"))
    sub = [("на единицах, плавно", 0.0, 3.6, "W*0.25-w/2"), ("на двойках + холды", 0.0, 3.6, "W*0.75-w/2")]
    for i, (text, a, b, x) in enumerate(sub):
        items.append((label_png(text, work / f"sub_{i}.png", 30), a, b, x, "H-90"))
    args = ["ffmpeg", "-y", "-v", "error", "-i", str(raw)]
    for p, *_r in items:
        args += ["-i", str(p)]
    chain, last = [], "0:v"
    for n, (_p, a, b, x, y) in enumerate(items, start=1):
        chain.append(f"[{last}][{n}:v]overlay=x={x}:y={y}:enable='between(t,{a:.3f},{b - 0.001:.3f})'[v{n}]")
        last = f"v{n}"
    args += ["-filter_complex", ";".join(chain), "-map", f"[{last}]", "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
             "-movflags", "+faststart", str(out)]
    P1._run(args, "подписи")


def sheet(video: Path, times: list[tuple[float, str]], out: Path, cols: int = 4, tw: int = 480) -> None:
    import subprocess

    from PIL import Image, ImageDraw, ImageFont

    th = int(tw * H_ / W)
    rows = (len(times) + cols - 1) // cols
    im = Image.new("RGB", (cols * tw, rows * (th + 34)), (16, 16, 20))
    f = ImageFont.truetype(str(FONTS / "Montserrat-Bold.ttf"), 20)
    d = ImageDraw.Draw(im)
    for i, (t, lab) in enumerate(times):
        png = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1", "-vf", f"scale={tw}:{th}",
                              "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, check=True).stdout
        from io import BytesIO

        fr = Image.open(BytesIO(png)).convert("RGB")
        x, y = (i % cols) * tw, (i // cols) * (th + 34)
        im.paste(fr, (x, y + 34))
        d.text((x + 8, y + 6), f"{t:.2f}s {lab}", font=f, fill=(255, 230, 120))
    im.save(out, quality=88)


SHEET_TIMES = [
    (1.0, "а) плавно | на двойках"), (1.25, "а) холд справа"), (4.38, "б) замах-присед"), (4.55, "б) удар + перелёт"),
    (7.30, "в) полоса скорости"), (7.40, "в) шлейф"), (8.62, "в) диск 1"), (8.66, "в) диск 2"),
    (10.4, "г) замах"), (10.85, "г) апекс (зависание)"), (11.0, "г) падение"), (13.52, "ж) голландский угол"),
    (13.62, "д) удар: завитки"), (13.69, "д) стоп-кадр"), (16.13, "е) поворот: пряди отстают"), (16.27, "е) пряди доходят"), (18.62, "е) прыжок: пряди вниз"), (18.85, "е) приземление: пряди вверх"),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir")
    ap.add_argument("--preview", help="кадры PNG: секунды через запятую")
    ap.add_argument("--small", action="store_true")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--gl", default="gpu")
    a = ap.parse_args()
    os.environ.setdefault("MOTION_PACKS_DIR", str(P1.PACKS))
    out = Path(a.out_dir)
    work = out / "work"
    work.mkdir(parents=True, exist_ok=True)
    spec = build_spec()
    if a.small:
        spec["width"], spec["height"] = 640, 360
    sp = work / "scene.json"
    sp.write_text(json.dumps(spec, ensure_ascii=False), "utf-8")
    if not a.no_build:
        P1._run(["npm", "run", "build:scene3d"], "сборка движка", cwd=ROOT, shell=sys.platform == "win32")
    render = ["node", str(ROOT / "node" / "scene3d" / "render.mjs"), "--spec", str(sp), "--packs", str(P1.PACKS), "--gl", a.gl, "--workers", "1"]
    if a.preview:
        prev = work / "preview"
        shutil.rmtree(prev, ignore_errors=True)
        r = P1._run([*render, "--preview", a.preview, "--preview-dir", str(prev)], "превью")
        print(r.stdout.strip().splitlines()[-1][:800])
        return 0
    P1.wait_ram(4.0)
    raw = work / "raw.mp4"
    r = P1._run([*render, "--out", str(raw), "--crf", "16"], "рендер")
    print(r.stdout.strip().splitlines()[-1][:800])
    final = out / "demo.mp4"
    with_labels(raw, final, work)
    sheet(final, SHEET_TIMES, out / "demo_sheet.jpg")
    print(json.dumps({"video": str(final), "sheet": str(out / "demo_sheet.jpg")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
