"""Демо рисованных 2D-эффектов (``animation.fx``, node/scene3d/src/anim/celfx*.ts) и линии действия
(``animation.lineOfAction``, anim/loa.ts) на герое серий (игрушка на скелете Quaternius):

    вихрь на отрыве → прыжок → приземление (пыль + кольцо дыма, autoFx) → мяч в грудь: звезда удара + фокус-линии
    (autoFx от удара), стоп-кадр, отлёт с полосами скорости → взрыв на заднем плане (вспышка, инверсный кадр,
    огненные шары с cel-тенью, дым) → искры.

    python tools/cel_fx_demo.py [--out D:/vvf-offload/tmp] [--preview 0.8,1.9] [--no-build] [--gl gpu]

Выход: cel_fx_demo.mp4 (540×960, 30 к/с), cel_fx_sheet.jpg (лист кадров: эффекты по фазам + линия действия
без усиления и с усилением на тех же позах), cel_fx_anim.jsonl (журнал кадров: линия действия, видимые эффекты).
Один браузер (``--workers 1``): памяти мало.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import series3d_scene as SS  # noqa: E402

MAIN_ROOT = ROOT.parent.parent.parent if ".claude" in str(ROOT) else ROOT
FONTS = MAIN_ROOT / "vendor" / "fonts"
PACKS = Path(r"D:\vvf-offload\packs3d")
W, H, FPS = 540, 960, 30
DUR = 5.6

# Хронометраж (с)
T_SWIRL = 0.45   # вихрь у ног перед прыжком
T_OFF = 0.86     # отрыв
T_APEX = 1.22
T_LAND = 1.62    # касание (autoFx: пыль)
T_HIT = 2.55     # мяч в грудь
T_BOOM = 3.35    # взрыв на заднем плане
T_SPARK = 4.75


def _r(x: float) -> float:
    return round(x, 4)


def hero_path() -> list[dict]:
    """Корень героя: стоит → прыжок по параболе (ключи на каждый кадр) → стоит → отлёт от удара назад."""
    keys = [{"t": 0, "p": [0.0, 0.0, 0.0]}, {"t": T_OFF, "p": [0.0, 0.0, 0.0]}]
    n = round((T_LAND - T_OFF) * FPS)
    for i in range(1, n + 1):
        t = T_OFF + i / FPS
        u = (t - T_OFF) / (T_LAND - T_OFF)
        # Зависание в апексе: выше середины — чуть дольше (сплющить параболу сверху).
        y = 0.62 * min(1.0, max(0.0, 4 * u * (1 - u)) ** 0.7)
        keys.append({"t": _r(t), "p": [0.0, _r(y if i < n else 0.0), _r(0.18 * u)], "ease": "linear"})
    keys.append({"t": T_HIT, "p": [0.0, 0.0, 0.18], "ease": "linear"})
    keys.append({"t": _r(T_HIT + 0.1), "p": [-0.28, 0.0, 0.18], "ease": "linear"})
    keys.append({"t": _r(T_HIT + 0.45), "p": [-0.62, 0.0, 0.18], "ease": "outQuad"})
    return keys


def hero() -> dict:
    look = dict(SS.HERO_DEFAULT)
    look.update({"top": "#e8433a", "hood": False, "coat": False, "backpack": False, "pants": "#26304a", "hair": "#1d1a24"})
    actions = [
        {"clip": "Idle_Loop", "start": 0, "end": T_OFF - 0.25, "fade": 0.2},
        {"clip": "Jump_Start", "start": T_OFF - 0.42, "end": T_OFF + 0.1, "fade": 0.12, "speed": 1.4},
        {"clip": "Jump_Loop", "start": T_OFF + 0.08, "end": T_LAND, "fade": 0.1},
        {"clip": "Jump_Land", "start": T_LAND - 0.04, "end": T_HIT - 0.3, "fade": 0.06, "speed": 1.1},
        {"clip": "Idle_Loop", "start": T_HIT - 0.45, "end": T_HIT, "fade": 0.2, "offset": 0.6},
        # Отлёт — только начало клипа (дальше он падает на спину), потом выпрямляется в стойку.
        {"clip": "Hit_Knockback", "start": T_HIT - 0.02, "end": T_HIT + 0.42, "fade": 0.04, "speed": 0.9},
        {"clip": "Idle_Loop", "start": T_HIT + 0.3, "fade": 0.3},
    ]
    poses = [
        # Ключевые позы (окна poses — для линии действия auto): присед перед прыжком, апекс, удар.
        {"start": T_OFF - 0.3, "end": T_OFF - 0.02, "fade": 0.08, "rotate": {"spine_02": [8, 0, 0]}},
        {"start": T_APEX - 0.14, "end": T_APEX + 0.14, "fade": 0.08, "aim": {"upperarm_r": [0.5, 0.85, 0.1], "upperarm_l": [-0.5, 0.85, 0.1]}},
        {"start": T_HIT + 0.02, "end": T_HIT + 0.4, "fade": 0.05, "rotate": {"Head": [-14, 0, 0]}},
    ]
    return {"id": "hero", "model": SS.CHAR_MODEL, "height": SS.HERO_HEIGHT, "style": "toy", "toy": look,
            "animations": list(SS.ANIMATIONS), "path": hero_path(), "facing": [{"t": 0, "yaw": 18}], "actions": actions, "poses": poses}


def stage() -> list[dict]:
    out = [
        {"id": "ground", "primitive": "rounded_box", "params": {"size": [40, 0.1, 40], "color": "#9aa6b8", "radius": 0.01}, "position": [0, -0.1, -6]},
        {"id": "ball", "primitive": "sphere", "params": {"size": [0.26, 0.26, 0.26], "color": "#f4f1e8"}, "position": [3, 1.1, 0.3],
         "keys": [{"t": 0, "position": [4.0, 1.1, 0.3]}, {"t": _r(T_HIT - 0.32), "position": [3.2, 1.1, 0.3]},
                  {"t": T_HIT, "position": [0.12, 1.08, 0.3], "ease": "linear"}, {"t": _r(T_HIT + 0.5), "position": [1.4, 2.4, 0.6], "ease": "outQuad"},
                  {"t": _r(T_HIT + 1.0), "position": [2.4, 0.13, 0.9], "ease": "inQuad"}]},
    ]
    # Задник: лоу-поли столбы и ящики на разной глубине — чтобы взрыв читался «далеко».
    for i, (x, z, h, c) in enumerate([(-2.6, -5, 3.2, "#6d7a93"), (2.9, -6.5, 4.2, "#5f6c86"), (-1.2, -9, 5.0, "#56627c"),
                                      (4.2, -10, 3.0, "#56627c"), (-4.5, -8, 2.4, "#5f6c86")]):
        out.append({"id": f"pillar{i}", "primitive": "box", "params": {"size": [0.9, h, 0.9], "color": c}, "position": [x, 0, z]})
    out.append({"id": "crate", "primitive": "rounded_box", "params": {"size": [0.7, 0.7, 0.7], "color": "#b98a5a", "radius": 0.03}, "position": [1.4, 0, -1.6], "rotation": [0, 20, 0]})
    return out


def animation(debug: bool = False, exaggeration: float = 0.7) -> dict:
    fx = [
        {"type": "swirl", "at": T_SWIRL, "char": "hero", "bone": "pelvis", "offset": [0, -0.25, 0], "scale": 1.5, "on": 2},
        {"type": "smoke_ring", "at": _r(T_LAND), "char": "hero", "scale": 2.2, "on": 2},
        {"type": "speedlines", "mode": "parallel", "at": _r(T_HIT + 0.06), "char": "hero", "bone": "spine_02", "offset": [0.35, 0, -0.2],
         "dir": [-1, 0], "scale": 1.8, "drawings": 6},
        {"type": "explosion", "at": T_BOOM, "pos": [1.0, 0, -7.0], "scale": 4.6, "shake": 0.035, "flash": 0.3},
        {"type": "sparkle", "at": T_SPARK, "char": "hero", "bone": "Head", "offset": [0, 0.12, 0], "scale": 0.9},
    ]
    impacts = [{"t": T_HIT, "char": "hero", "bone": "spine_03", "offset": [0.06, 0, 0.12], "size": 0.55, "freeze": 3, "shake": 0.03, "flash": 0.2}]
    loa = {"exaggeration": exaggeration, "auto": True, "debug": debug, "chars": ["hero"],
           "keys": [{"t": T_LAND + 0.12, "hold": 0.2}, {"t": T_HIT + 0.25, "hold": 0.25, "dir": 1}]}
    return {"fps": FPS, "on": 2, "impacts": impacts, "fx": fx, "autoFx": {"land": True, "hit": True}, "lineOfAction": loa}


def camera() -> dict:
    return {"fov": 34, "clamp": False, "keys": [
        {"t": 0, "position": [0.9, 1.5, 6.4], "target": [0.2, 1.05, -0.5], "ease": "linear"},
        {"t": T_HIT - 0.05, "position": [0.7, 1.45, 5.6], "target": [0.1, 1.0, -0.5], "ease": "linear"},
        {"t": T_HIT + 0.02, "position": [0.55, 1.25, 4.7], "target": [0.0, 1.0, -0.6], "cut": True},
        {"t": T_HIT + 0.6, "position": [0.45, 1.3, 5.0], "target": [-0.1, 1.05, -0.6], "ease": "linear"},
        {"t": T_BOOM - 0.15, "position": [0.1, 1.45, 6.6], "target": [0.25, 1.5, -2.0], "cut": True},
        {"t": DUR, "position": [0.05, 1.45, 6.2], "target": [0.25, 1.5, -2.0], "ease": "linear"},
    ]}


def build_spec(debug: bool = False, exaggeration: float = 0.7) -> dict:
    env = {"background": "#8ec5ea", "fog": {"color": "#a9d3ef", "near": 9, "far": 26}, "exposure": 1.0, "envIntensity": 0.0, "toneMapping": "neutral",
           "toon": {"preset": "ink", "outline": {"width": 2.6, "ref": 1.4}},
           "post": {"ao": 0, "bloom": {"strength": 0.12, "radius": 0.3, "threshold": 1.05}, "vignette": 0.12, "grain": 0.0, "ca": 0.0}}
    lights = [{"type": "hemisphere", "color": "#fff4e6", "ground": "#5e6a80", "intensity": 1.5},
              {"type": "directional", "color": "#fff1dc", "intensity": 2.3, "position": [-4, 7, 5], "target": [0, 0, -1], "castShadow": True,
               "shadow": {"size": 1024, "extent": 6}}]
    return {"width": W, "height": H, "fps": FPS, "duration": DUR, "environment": env, "lights": lights, "objects": stage(),
            "camera": camera(), "characters": [hero()], "animation": animation(debug, exaggeration),
            "quality": {"shadows": True, "shadowSize": 1024, "antialias": True}}


# --------------------------------------------------------------------------- рендер и лист


def run(args: list[str], what: str) -> str:
    p = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, check=False)
    if p.returncode != 0:
        raise RuntimeError(f"{what}: {p.stderr.strip()[-1500:]}")
    return p.stdout


def render_cmd(spec_path: Path, gl: str) -> list[str]:
    return ["node", str(ROOT / "node" / "scene3d" / "render.mjs"), "--spec", str(spec_path), "--packs", str(PACKS), "--gl", gl, "--workers", "1"]


def previews(spec: dict, times: list[float], work: Path, tag: str, gl: str) -> list[dict]:
    sp = work / f"scene_{tag}.json"
    sp.write_text(json.dumps(spec, ensure_ascii=False), "utf-8")
    d = work / f"prev_{tag}"
    shutil.rmtree(d, ignore_errors=True)
    out = run([*render_cmd(sp, gl), "--preview", ",".join(f"{t:.3f}" for t in times), "--preview-dir", str(d)], f"превью {tag}")
    return json.loads(out.strip().splitlines()[-1])["previews"]


def frame_at(video: Path, t: float, w: int) -> "object":
    from PIL import Image

    png = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1", "-vf", f"scale={w}:-2",
                          "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, check=True).stdout
    return Image.open(BytesIO(png)).convert("RGB")


SHEET_TIMES = [
    (T_SWIRL + 0.10, "вихрь"), (T_SWIRL + 0.30, "вихрь рвётся"), (T_LAND + 0.04, "касание: пыль"), (T_LAND + 0.2, "пыль + кольцо"),
    (T_HIT + 0.0, "удар: инверсия"), (T_HIT + 0.07, "звезда + фокус-линии"), (T_HIT + 0.2, "отлёт: полосы"), (T_HIT + 0.34, "осколки"),
    (T_BOOM + 0.0, "взрыв: вспышка"), (T_BOOM + 0.07, "инверсный кадр"), (T_BOOM + 0.3, "огненные шары"), (T_BOOM + 0.75, "дым"),
]
LOA_TIMES = [T_OFF - 0.16, T_APEX, T_LAND + 0.12, T_HIT + 0.25]


def sheet(video: Path, loa_off: list[dict], loa_on: list[dict], out: Path, tw: int = 270) -> None:
    from PIL import Image, ImageDraw, ImageFont

    th = int(tw * H / W)
    cols = 4
    cap = 30
    rows_fx = (len(SHEET_TIMES) + cols - 1) // cols
    head = 44
    total_h = rows_fx * (th + cap) + head + 2 * (th + cap)
    im = Image.new("RGB", (cols * tw, total_h), (14, 14, 18))
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(str(FONTS / "Montserrat-Bold.ttf"), 17)
    fh = ImageFont.truetype(str(FONTS / "Montserrat-ExtraBold.ttf"), 20)
    for i, (t, lab) in enumerate(SHEET_TIMES):
        x, y = (i % cols) * tw, (i // cols) * (th + cap)
        im.paste(frame_at(video, t, tw).resize((tw, th)), (x, y + cap))
        d.text((x + 6, y + 5), f"{t:.2f}s {lab}", font=f, fill=(255, 226, 120))
    y0 = rows_fx * (th + cap)
    d.text((8, y0 + 10), "Линия действия: сверху — только мера, снизу — усиление (exaggeration 0.7)", font=fh, fill=(140, 230, 190))
    for row, items in enumerate((loa_off, loa_on)):
        for i, p in enumerate(items):
            from PIL import Image as _I

            fr = _I.open(p["file"]).convert("RGB").resize((tw, th))
            x, y = i * tw, y0 + head + row * (th + cap)
            im.paste(fr, (x, y + cap))
            info = next(iter((p.get("anim") or {}).get("loa", {}).values()), {})
            txt = f"{p['t']:.2f}s {info.get('shape', '?')} {info.get('bend', 0):.2f} ж{info.get('stiffness', 0):.2f}"
            if info.get("push"):
                after = info.get("after") or {}
                txt += f" → {after.get('shape', '?')} {after.get('bend', 0):.2f}"
            d.text((x + 6, y + 5), txt, font=f, fill=(255, 226, 120))
    im.save(out, quality=88)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"D:\vvf-offload\tmp")
    ap.add_argument("--preview", help="только кадры PNG: секунды через запятую (с отладкой линии действия)")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--gl", default="gpu")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    out = Path(a.out)
    work = out / "cel_fx_work"
    work.mkdir(parents=True, exist_ok=True)
    if not a.no_build:
        run(["npm.cmd" if sys.platform == "win32" else "npm", "run", "build:scene3d"], "сборка движка")
    if a.preview:
        res = previews(build_spec(debug=True), [float(x) for x in a.preview.split(",")], work, "preview", a.gl)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0
    sp = work / "scene.json"
    sp.write_text(json.dumps(build_spec(), ensure_ascii=False), "utf-8")
    video = out / "cel_fx_demo.mp4"
    log = out / "cel_fx_anim.jsonl"
    res = run([*render_cmd(sp, a.gl), "--out", str(video), "--crf", "18", "--anim-log", str(log)], "рендер")
    summary = json.loads(res.strip().splitlines()[-1])
    loa_off = previews(build_spec(debug=True, exaggeration=0.0), LOA_TIMES, work, "loa_off", a.gl)
    loa_on = previews(build_spec(debug=True), LOA_TIMES, work, "loa_on", a.gl)
    sheet(video, loa_off, loa_on, out / "cel_fx_sheet.jpg")
    print(json.dumps({"video": str(video), "sheet": str(out / "cel_fx_sheet.jpg"), "log": str(log), "render": {k: summary.get(k) for k in
                      ("ok", "frames", "seconds", "anim", "warnings")}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
