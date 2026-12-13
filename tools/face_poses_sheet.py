"""Лист поз лица (node/scene3d/src/anim/face.ts, рисованное лицо игрушки toy_face.ts): крупные планы двух героев
демо огня (он и она) во всех позах — neutral, shock, skeptic, grin, rage, deadpan; по желанию — в свете огня; третий ряд —
VRM-героиня (node/vrm, ``timeline.comic``: выражения + размер радужек костями глаз, node/vrm/src/comicface.ts).

    python tools/face_poses_sheet.py [--out D:/vvf-offload/tmp/face_poses_sheet.jpg] [--fire] [--no-vrm] [--no-build] [--gl gpu]

Один браузер на героя (превью кадров), сборка листа — PIL. Позы ставятся ключами ``animation.characters[id].face``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from app import series3d_scene as SS  # noqa: E402
import cel_fx_demo as FX  # noqa: E402

POSES = ["neutral", "shock", "skeptic", "grin", "rage", "deadpan"]
LABELS = {"neutral": "neutral", "shock": "shock — шок", "skeptic": "skeptic — скепсис", "grin": "grin — ухмылка",
          "rage": "rage — ярость", "deadpan": "deadpan — каменное"}
W, H = 540, 960
STEP = 1.0  # секунд на позу


def hero(cid: str, female: bool, look: dict) -> dict:
    toy = dict(SS.HERO_DEFAULT)
    toy.update({"hood": False, "coat": False, "backpack": False, **look})
    if female:
        toy["female"] = True
    return {"id": cid, "model": SS.CHAR_MODEL_FEMALE if female else SS.CHAR_MODEL, "height": 1.66 if female else SS.HERO_HEIGHT,
            "style": "toy", "toy": toy, "animations": list(SS.ANIMATIONS), "path": [{"t": 0, "p": [0, 0, 0]}],
            "facing": [{"t": 0, "yaw": 0, "dur": 0.01}], "actions": [{"clip": "Idle_Loop", "start": 0, "fade": 0.01}]}


HIM = ("him", False, {"top": "#5a6fb0", "pants": "#1f2330", "hair": "#1b1614", "skin": "#c98e6a"})
HER = ("her", True, {"top": "#2c2a30", "pants": "#1d1b22", "hair": "#ece8e2", "skin": "#e8b49a"})


def spec_for(who: tuple, fire: bool) -> dict:
    cid, female, look = who
    ch = hero(cid, female, look)
    face_y = 1.47 if female else 1.56
    keys = [{"at": round(0.2 + i * STEP, 3), "pose": p} for i, p in enumerate(POSES)]
    dur = 0.2 + len(POSES) * STEP
    if fire:
        env = {"background": "#070a14", "exposure": 1.0, "envIntensity": 0.0, "toneMapping": "neutral", "fog": False,
               "toon": {"preset": "ink", "outline": {"width": 2.4, "ref": 1.4}, "spec": False},
               "post": {"ao": 0, "bloom": False, "vignette": 0.15, "look": "vhs", "lookStrength": 0.7}}
        lights = [{"type": "hemisphere", "color": "#41507e", "ground": "#141018", "intensity": 0.7}]
        fx = [{"type": "fire", "at": 0, "pos": [0.9, 0, -2.6], "scale": 3.0, "grow": 0.01, "seed": 11,
               "light": {"intensity": 30, "radius": 12, "spill": 0.1, "flicker": 0.4}}]
        cam_pos = [0.3, face_y + 0.03, 1.4]
    else:
        env = {"background": "#2a2f3a", "exposure": 1.0, "envIntensity": 0.2, "toneMapping": "neutral", "fog": False,
               "toon": {"preset": "ink", "outline": {"width": 2.4, "ref": 1.4}, "spec": False}, "post": {"ao": 0, "bloom": False, "vignette": 0.1}}
        lights = [{"type": "hemisphere", "color": "#dfe6ff", "ground": "#3a3030", "intensity": 1.2},
                  {"type": "directional", "color": "#fff1dc", "intensity": 1.6, "position": [1.5, 3, 3], "target": [0, 1.4, 0]}]
        fx = []
        cam_pos = [0.0, face_y + 0.03, 1.4]
    anim = {"fps": 30, "on": 2, "characters": {cid: {"face": keys}}}
    if fx:
        anim["fx"] = fx
    return {"width": W, "height": H, "fps": 30, "duration": dur, "environment": env, "lights": lights, "objects": [],
            "camera": {"fov": 30, "clamp": False, "keys": [{"t": 0, "position": cam_pos, "target": [0, face_y, 0]}]},
            "characters": [ch], "animation": anim, "quality": {"shadows": False, "antialias": True}}


VRM_PACKS = Path("D:/vvf-offload/vtubika/vrm/vendor")


def vrm_spec() -> dict:
    """Крупный план VRM-героини (сцена-образец node/vrm/examples/s3d_smoke.json): позы ключами timeline.comic."""
    d = json.loads((ROOT / "node" / "vrm" / "examples" / "s3d_smoke.json").read_text("utf-8"))
    d["width"], d["height"] = W, H
    d["duration"] = 0.2 + len(POSES) * STEP
    tl = d["timeline"]
    tl["speech"] = []
    tl["faces"] = [{"t": -1.0, "dur": 0.3, "expr": {"neutral": 1}}]
    tl["comic"] = [{"at": round(0.2 + i * STEP, 3), "pose": p} for i, p in enumerate(POSES)]
    tl["look"] = [{"t": -3, "target": [0, 1.4, 2.6], "head": 0.5}]
    for tr in tl["tracks"]:
        tr["end"] = d["duration"] + 1
    sh = d["shots"][0]
    sh["t0"], sh["t1"] = 0, d["duration"]
    cam = {"pos": [-0.03, 1.42, 2.6], "target": [-0.03, 1.40, 0], "fov": 7.0, "roll": 0}
    sh["camKeys"] = [{"t": 0, **cam}, {"t": d["duration"], **cam}]
    d["shots"] = [sh]
    return d


def vrm_row(work: Path, gl: str, times: list[float]) -> list:
    from PIL import Image

    sp = work / "scene_vrm.json"
    sp.write_text(json.dumps(vrm_spec(), ensure_ascii=False), "utf-8")
    d = work / "prev_vrm"
    out = FX.run(["node", str(ROOT / "node" / "scene3d" / "render.mjs"), "--spec", str(sp), "--bundle", str(ROOT / "node" / "vrm" / "dist" / "vrm.js"),
                  "--packs", str(VRM_PACKS), "--gl", gl, "--preview", ",".join(f"{t:.3f}" for t in times), "--preview-dir", str(d)], "превью VRM")
    return [Image.open(p["file"]).convert("RGB") for p in json.loads(out.strip().splitlines()[-1])["previews"]]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"D:\vvf-offload\tmp\face_poses_sheet.jpg")
    ap.add_argument("--fire", action="store_true", help="в свете огня (ночь, VHS)")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--no-vrm", action="store_true", help="без ряда VRM-героини")
    ap.add_argument("--gl", default="gpu")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    from PIL import Image, ImageDraw, ImageFont

    out = Path(a.out)
    work = out.parent / "face_poses_work"
    work.mkdir(parents=True, exist_ok=True)
    if not a.no_build:
        FX.run(["npm.cmd" if sys.platform == "win32" else "npm", "run", "build:scene3d"], "сборка движка")
        if not a.no_vrm:
            FX.run(["npm.cmd" if sys.platform == "win32" else "npm", "run", "build:vrm"], "сборка VRM")
    tw, crop = 240, (25, 140, 445, 700)  # лицо крупно: вырез 420×560 из кадра
    th = int(tw * (crop[3] - crop[1]) / (crop[2] - crop[0]))
    cap = 24
    rows = []
    times = [0.2 + i * STEP + 0.6 for i in range(len(POSES))]
    for who in (HIM, HER):
        res = FX.previews(spec_for(who, a.fire), times, work, f"{who[0]}{'_fire' if a.fire else ''}", a.gl)
        rows.append([Image.open(p["file"]).convert("RGB") for p in res])
        poses = [p.get("anim", {}).get("face", {}).get(who[0]) for p in res]
        assert poses == POSES, f"позы в журнале кадра: {poses}"
    crops = [crop] * len(rows)
    if not a.no_vrm and VRM_PACKS.exists():
        rows.append(vrm_row(work, a.gl, times))
        crops.append((0, 150, 540, 870))
    sheet = Image.new("RGB", (tw * len(POSES), (th + cap) * len(rows)), (14, 14, 18))
    d = ImageDraw.Draw(sheet)
    f = ImageFont.truetype(str(FX.FONTS / "Montserrat-Bold.ttf"), 13)
    for r, row in enumerate(rows):
        for i, im in enumerate(row):
            x, y = i * tw, r * (th + cap)
            sheet.paste(im.crop(crops[r]).resize((tw, th)), (x, y + cap))
            d.text((x + 5, y + 5), LABELS[POSES[i]], font=f, fill=(255, 226, 120))
    sheet.save(out, quality=90)
    print(json.dumps({"sheet": str(out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
