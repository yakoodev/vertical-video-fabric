"""Демо CC0-ассетов (tools/cc0_assets.py) в движке сцен: кухня в toon-туши — HDRI kiara_interior для света, плитка,
кирпич и паркет ambientCG, стол, стулья, плита, полка, часы, растение и чайный сервиз Poly Haven, Клод на столе.

    python tools/cc0_demo.py D:/vvf-offload/memes/cc0_demo [--preview 0.5,3,5.5] [--small] [--gl swiftshader]

Выход: demo.mp4 (720×1280, 30 к/с, 6 с) и demo_sheet.jpg (лист кадров). Рендер лёгкий: один браузер, SwiftShader.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import meme3d_hero_claude as H  # noqa: E402
import meme3d_pilot as P1  # noqa: E402
import cc0_assets as C  # noqa: E402

W, HH, FPS, DUR = 720, 1280, 30, 6.0
TABLE_H = 0.76


def objects() -> list[dict]:
    ph = "cc0:polyhaven/"
    out = [
        # Кухонная тумба вдоль левой стены: корпус — дерево, столешница — мрамор (примитивы с CC0-поверхностью, UV в метрах).
        {"id": "counter", "primitive": "box", "params": {"size": [0.62, 0.86, 1.9], "color": "#ffffff",
         "surface": {"ref": "cc0:ambientcg/Wood092", "tile": 0.8, "detail": 0.7}}, "position": [-1.69, 0, -0.55]},
        {"id": "counter_top", "primitive": "box", "params": {"size": [0.66, 0.04, 1.94], "color": "#ffffff",
         "surface": {"ref": "cc0:ambientcg/Marble012", "tile": 0.9}}, "position": [-1.69, 0.86, -0.55]},
        {"id": "stove", "model": ph + "electric_stove", "fitMax": [0.6, 0, 0], "position": [0.95, 0, -1.42], "rotation": [0, 0, 0],
         "primitive": "box", "params": {"size": [0.6, 0.9, 0.6], "color": "#dddddd"}},
        {"id": "pot", "model": ph + "pot_enamel_01", "fitMax": [0.26, 0, 0], "position": [0.85, 0.9, -1.38]},
        {"id": "shelf", "model": ph + "Shelf_01", "fitMax": [0.7, 0, 0.35], "position": [-0.45, 0, -1.48]},
        {"id": "clock", "model": ph + "wall_clock", "fitMax": [0.36, 0, 0], "position": [0.3, 1.85, -1.66]},
        {"id": "board", "model": ph + "wooden_cutting_board", "fitMax": [0.36, 0, 0], "position": [-1.62, 0.9, -0.95], "rotation": [0, 90, 0]},
        {"id": "table", "model": ph + "round_wooden_table_01", "fitMax": [0, TABLE_H, 0], "position": [0, 0, 0]},
        {"id": "chair_l", "model": ph + "WoodenChair_01", "fitMax": [0, 0.95, 0], "position": [-0.78, 0, 0.12], "rotation": [0, 90, 0]},
        {"id": "chair_r", "model": ph + "painted_wooden_chair_01", "fitMax": [0, 0.92, 0], "position": [0.8, 0, 0.05], "rotation": [0, -100, 0]},
        {"id": "tea", "model": ph + "tea_set_01", "fitMax": [0.5, 0, 0], "position": [0.2, TABLE_H, -0.1], "rotation": [0, -20, 0]},
        {"id": "plant", "model": ph + "potted_plant_04", "fitMax": [0, 0.3, 0], "position": [-0.25, TABLE_H, -0.2]},
        {"id": "plant_floor", "model": ph + "potted_plant_02", "fitMax": [0, 0.9, 0], "position": [1.55, 0, -1.25]},
        {"id": "lamp", "model": ph + "modern_ceiling_lamp_01", "fitMax": [0.42, 0, 0], "position": [0, 2.15, 0],
         "light": {"type": "point", "color": "#ffd9a8", "intensity": 2.2, "distance": 5, "position": [0, 0.1, 0]}},
    ]
    for o in out:
        if str(o.get("model", "")).startswith("cc0:"):
            o.setdefault("detail", 0.6)
    return out


def build_spec() -> dict:
    pose = [{"t": 0, "lean": 0, "armL": "rest", "armR": "rest"}, {"t": 1.3, "armR": "rest"}, {"t": 1.6, "armR": "wave", "hop": 0.12},
            {"t": 2.6, "armR": "rest", "hop": 0}, {"t": 3.9, "armL": "rest"}, {"t": 4.2, "armL": "hips", "armR": "point", "lean": -6}]
    face = [{"t": 0, "expr": "happy", "look": [0.2, 0]}, {"t": 3.8, "expr": "smug", "look": [0, 0]}]
    hero = H.hero(pose, face, None, position=[-0.05, TABLE_H, 0.2], yaw=10, char_id="claude", label="Claude", glow=0.05, step_fps=15)
    return {
        "width": W, "height": HH, "fps": FPS, "duration": DUR,
        "environment": {"background": "#2a2230", "fog": False, "exposure": 1.05, "toon": "ink",
                        "hdri": {"ref": "cc0:polyhaven/kiara_interior", "intensity": 0.6, "light": 0.75}},
        "room": {"width": 3.6, "depth": 3.4, "height": 2.6, "open": ["front"], "extend": 2.5, "ceiling": {"color": "#efe3d2"},
                 "baseboard": {"color": "#efe6da"},
                 "openings": [{"wall": "right", "type": "window", "x": 0.1, "y": 0.95, "width": 1.0, "height": 1.1,
                               "curtains": {"color": "#d8a25e", "open": 0.8}}],
                 "materials": {"floor": {"ref": "cc0:ambientcg/WoodFloor051", "detail": 0.6},
                               "wall_back": {"ref": "cc0:ambientcg/Tiles107", "tile": 0.6, "detail": 0.6},
                               "wall_left": {"ref": "cc0:ambientcg/Bricks075A", "detail": 0.6},
                               "wall_right": {"ref": "cc0:ambientcg/PaintedPlaster017", "color": "#f3e2c8"}}},
        "lights": [
            {"type": "directional", "color": "#fff1dc", "intensity": 2.0, "position": [3.5, 4.2, 2.2], "target": [0, 0.6, -0.4],
             "castShadow": True},
            {"type": "point", "color": "#ffb36b", "intensity": 1.2, "distance": 4, "position": [-1.4, 1.7, 0.8]},
        ],
        "objects": objects(),
        "characters": [hero],
        "camera": {"fov": 50, "clamp": False, "keys": [
            {"t": 0, "position": [1.3, 1.7, 3.9], "target": [-0.1, 1.05, -0.4], "free": True},
            {"t": DUR, "position": [-0.8, 1.45, 3.1], "target": [0.1, 0.95, -0.3], "ease": "inOutSine", "free": True}]},
        "quality": {"shadowSize": 1024},
    }


def sheet(video: Path, out: Path, n: int = 6) -> None:
    from app.scene3d import contact_sheet

    contact_sheet(video, out, count=n, cols=3, width=360)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir")
    ap.add_argument("--preview")
    ap.add_argument("--small", action="store_true")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--gl", default="swiftshader")
    a = ap.parse_args()
    out = Path(a.out_dir)
    work = out / "work"
    work.mkdir(parents=True, exist_ok=True)
    spec = build_spec()
    if a.small:
        spec["width"], spec["height"] = 360, 640
    sp = work / "scene.json"
    sp.write_text(json.dumps(spec, ensure_ascii=False, indent=1), "utf-8")
    if not a.no_build:
        P1._run(["npm", "run", "build:scene3d"], "сборка движка", cwd=ROOT, shell=sys.platform == "win32")
    render = ["node", str(ROOT / "node" / "scene3d" / "render.mjs"), "--spec", str(sp), "--packs", str(P1.PACKS),
              "--gl", a.gl, "--workers", "1", "--cc0", str(C.default_root())]
    if a.preview:
        prev = work / "preview"
        shutil.rmtree(prev, ignore_errors=True)
        r = P1._run([*render, "--preview", a.preview, "--preview-dir", str(prev)], "превью")
        print(r.stdout.strip().splitlines()[-1][:1500])
        return 0
    P1.wait_ram(4.0)
    video = out / "demo.mp4"
    r = P1._run([*render, "--out", str(video), "--crf", "18"], "рендер")
    print(r.stdout.strip().splitlines()[-1][:1500])
    sheet(video, out / "demo_sheet.jpg")
    print(json.dumps({"video": str(video), "sheet": str(out / "demo_sheet.jpg")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
