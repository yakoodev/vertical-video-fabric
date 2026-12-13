"""Демо огня и света эффектов (node/scene3d/src/anim/celfx_fire.ts, celfx_light.ts) и «плёнки» VHS (post_vhs.ts)
по рефу владельца (мем: ночью взрывается дом, плоский рисованный огонь, герои освещены огнём, VHS):

    ночная улица, двое на тротуаре болтают → дом за дорогой взрывается (вспышка, тряска, крыша улетает) → дом горит
    (fire по кругу, столб дыма, угольки), герои оборачиваются — крупно лица в оранжевом мерцающем свете →
    общий план: силуэты на фоне огня. Весь ролик — post.look "vhs".

    python tools/cel_fire_demo.py [--out D:/vvf-offload/tmp] [--preview 1.2,3.0] [--no-build] [--gl gpu]

Выход: cel_fire_demo.mp4 (540×960, 30 к/с), cel_fire_sheet.jpg (кадры по фазам + ряд кадров рефа для сравнения),
cel_fire_anim.jsonl (журнал кадров: видимые эффекты, свет эффектов — сила и цвет по кадрам). Один браузер.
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

W, H, FPS = 540, 960, 30
DUR = 7.2
REF = Path(r"C:\Users\Yakoo\.claude\tg\media\video_53234.mp4")

T_BOOM = 1.35     # взрыв дома
T_FIRE = 1.7      # дом загорелся
T_TURN = 1.6      # герои оборачиваются
T_CLOSE = 2.7     # крупно лица
T_WIDE = 4.7      # общий план: силуэты на фоне огня

HOUSE_Z = -7.6


def _r(x: float) -> float:
    return round(x, 4)


def person(cid: str, x: float, z: float, look: dict, female: bool, talk_offset: float, yaw: float, turn_yaw: float) -> dict:
    toy = dict(SS.HERO_DEFAULT)
    toy.update({"hood": False, "coat": False, "backpack": False, **look})
    actions = [
        {"clip": "Idle_Talking_Loop", "start": 0, "end": T_BOOM + 0.05, "fade": 0.2, "offset": talk_offset},
        {"clip": "Hit_Head", "start": T_BOOM + 0.02, "end": T_BOOM + 0.55, "fade": 0.06, "speed": 1.1},
        {"clip": "Idle_Loop", "start": T_BOOM + 0.45, "end": T_WIDE - 0.2, "fade": 0.3, "offset": talk_offset},
        {"clip": "Idle_No_Loop" if female else "Idle_FoldArms_Loop", "start": T_WIDE - 0.4, "fade": 0.4},
    ]
    return {"id": cid, "model": SS.CHAR_MODEL_FEMALE if female else SS.CHAR_MODEL, "height": 1.66 if female else SS.HERO_HEIGHT,
            "style": "toy", "toy": {**toy, "female": female} if female else toy, "animations": list(SS.ANIMATIONS),
            "path": [{"t": 0, "p": [x, 0.0, z]}],
            "facing": [{"t": 0, "yaw": yaw, "dur": 0.01}, {"t": T_TURN, "yaw": turn_yaw, "dur": 0.55, "ease": "outCubic"}],
            "actions": actions}


def box(oid: str, pos, size, color, **kw) -> dict:
    o = {"id": oid, "primitive": kw.pop("prim", "box"), "params": {"size": size, "color": color, **kw.pop("params", {})}, "position": pos}
    o.update(kw)
    return o


def house(prefix: str, x: float, z: float, w: float, h: float, d: float, wall: str, roof: str, lit: bool, burn: bool = False) -> list[dict]:
    """Деревянный домик: коробка, двускатная крыша (две плиты), окна (тёплые — свет внутри), дверь."""
    vis_before = [{"t": 0, "on": True}, {"t": T_BOOM, "on": False}] if burn else None
    out = []
    body = box(f"{prefix}_body", [x, 0, z], [w, h, d], wall)
    roof_h = h + 0.02
    pitch = 32
    half = w / 2 / 0.86
    left = box(f"{prefix}_roofL", [x - w / 4, roof_h, z], [half, 0.16, d + 0.5], roof, rotation=[0, 0, pitch])
    right = box(f"{prefix}_roofR", [x + w / 4, roof_h, z], [half, 0.16, d + 0.5], roof, rotation=[0, 0, -pitch])
    if burn:
        # Крыша улетает при взрыве (ключи), стены — обгорают (подмена на тёмную коробку).
        left["keys"] = [{"t": 0, "position": [x - w / 4, roof_h, z], "rotation": [0, 0, pitch]},
                        {"t": T_BOOM, "position": [x - w / 4, roof_h, z], "rotation": [0, 0, pitch]},
                        {"t": T_BOOM + 0.6, "position": [x - w * 0.9, roof_h + 3.5, z + 1.5], "rotation": [40, 30, 120], "ease": "outQuad"},
                        {"t": T_BOOM + 1.2, "position": [x - w * 1.3, -0.4, z + 2.5], "rotation": [80, 60, 200], "ease": "inQuad"}]
        right["keys"] = [{"t": 0, "position": [x + w / 4, roof_h, z], "rotation": [0, 0, -pitch]},
                         {"t": T_BOOM, "position": [x + w / 4, roof_h, z], "rotation": [0, 0, -pitch]},
                         {"t": T_BOOM + 0.7, "position": [x + w * 1.0, roof_h + 4.2, z - 1.0], "rotation": [-30, 20, -160], "ease": "outQuad"},
                         {"t": T_BOOM + 1.4, "position": [x + w * 1.6, -0.4, z - 1.5], "rotation": [-70, 40, -260], "ease": "inQuad"}]
        body["visible"] = vis_before
        out.append(box(f"{prefix}_burnt", [x, 0, z], [w * 0.96, h * 0.7, d * 0.9], "#2a201c", visible=[{"t": 0, "on": False}, {"t": T_BOOM, "on": True}]))
    out += [body, left, right]
    win = "#ffcf7a" if lit else "#1d2233"
    for i, wx in enumerate((-w * 0.3, w * 0.3)):
        ww = box(f"{prefix}_win{i}", [x + wx, h * 0.42, z + d / 2 + 0.01], [0.7, 0.6, 0.04], win,
                 params={"emissive": win if lit else "#000000", "emissiveIntensity": 0.8 if lit else 0})
        if burn:
            ww["visible"] = vis_before
        out.append(ww)
    door = box(f"{prefix}_door", [x, 0, z + d / 2 + 0.01], [0.6, 1.25, 0.04], "#4a3424")
    if burn:
        door["visible"] = vis_before
    out.append(door)
    return out


def tree(oid: str, x: float, z: float, h: float) -> list[dict]:
    return [box(f"{oid}_trunk", [x, 0, z], [0.22, h, 0.22], "#3b2a20", prim="cylinder", params={"segments": 7}),
            box(f"{oid}_crown", [x, h - 0.3, z], [1.7, 1.7, 1.7], "#1f3324", prim="sphere", params={"segments": 8, "flat": True}),
            box(f"{oid}_crown2", [x + 0.45, h + 0.4, z - 0.2], [1.1, 1.1, 1.1], "#253b2a", prim="sphere", params={"segments": 8, "flat": True})]


def stage() -> list[dict]:
    out = [
        box("lawn", [0, -0.1, -12], [60, 0.1, 18], "#1e2a1d"),
        box("road", [0, -0.09, -2.6], [60, 0.1, 3.6], "#24252b"),
        box("stripe", [0, -0.035, -2.6], [60, 0.01, 0.08], "#8d8a74"),
        box("sidewalk", [0, -0.08, 1.2], [60, 0.1, 4.0], "#55524d"),
        box("curb", [0, -0.05, -0.78], [60, 0.12, 0.16], "#6d6962"),
        box("drive", [0, -0.085, -5.4], [2.2, 0.1, 2.2], "#3a3936"),
    ]
    out += house("home", 0.0, HOUSE_Z, 5.0, 2.7, 3.4, "#8c7a60", "#4a2f2a", lit=True, burn=True)
    out += house("nbL", -7.4, HOUSE_Z - 0.8, 4.4, 2.5, 3.2, "#7a7466", "#3e3a40", lit=False)
    out += house("nbR", 7.6, HOUSE_Z - 1.2, 4.6, 2.6, 3.2, "#857257", "#433033", lit=True)
    out += tree("treeL", -3.9, HOUSE_Z - 2.0, 3.6) + tree("treeR", 4.2, HOUSE_Z - 2.6, 4.0)
    # Дома за спиной героев (фон крупных планов; общему плану не мешают — вне узкого кадра 9:16), лицом к огню.
    for i, (x, z, c, rc) in enumerate([(4.6, 6.2, "#7d6f5c", "#3f2c2c"), (-4.4, 6.6, "#74705f", "#383542"), (9.6, 5.8, "#806a52", "#443034")]):
        for o in house(f"back{i}", x, z, 4.2, 2.5, 3.0, c, rc, lit=i != 1):
            if "_win" in o["id"] or "_door" in o["id"]:
                o["position"][2] = _r(2 * z - o["position"][2])  # окна и дверь — на сторону улицы (−z)
            out.append(o)
    out += tree("treeB", 1.6, 7.4, 3.4)
    # Машина у дома: кузов + кабина.
    out += [box("car", [-3.5, 0.18, -4.4], [2.3, 0.55, 1.1], "#7c1e1e", prim="rounded_box", params={"radius": 0.08}),
            box("car_top", [-3.6, 0.72, -4.4], [1.3, 0.42, 1.0], "#5a1616", prim="rounded_box", params={"radius": 0.06})]
    # Фонарь на тротуаре (холодный свет — контраст огню).
    out += [box("lamp_pole", [3.2, 0, 0.2], [0.09, 3.2, 0.09], "#2c2f36", prim="cylinder", params={"segments": 6}),
            box("lamp_head", [3.0, 3.15, 0.2], [0.5, 0.12, 0.22], "#c8d6ff", params={"emissive": "#c8d6ff", "emissiveIntensity": 1.2})]
    return out


def animation() -> dict:
    fx = [
        {"type": "explosion", "at": T_BOOM, "pos": [0.0, 0, HOUSE_Z + 1.5], "scale": 5.2, "shake": 0.045, "flash": 0.35, "seed": 3,
         "light": {"intensity": 60, "radius": 22}},
        # Дом горит до конца: большой огонь кустами (5 кустов с завитками, фон между ними) со светом и тенью (одна
        # дешёвая тень на сцену), два очага поменьше по краям (без своего света).
        {"type": "fire", "at": T_FIRE, "pos": [0.0, 0, HOUSE_Z + 1.85], "scale": 5.0, "grow": 0.5, "seed": 5, "clumps": 5,
         "light": {"intensity": 40, "radius": 24, "shadow": True, "spill": 0.1, "flicker": 0.4}},
        {"type": "fire", "at": T_FIRE + 0.25, "pos": [-3.3, 0, HOUSE_Z + 1.6], "scale": 2.4, "seed": 9, "clumps": 2, "light": False},
        {"type": "fire", "at": T_FIRE + 0.4, "pos": [3.5, 0, HOUSE_Z + 1.6], "scale": 2.2, "seed": 8, "clumps": 2, "light": False},
        {"type": "smoke_column", "at": T_FIRE + 0.3, "pos": [0.3, 1.9, HOUSE_Z - 0.4], "scale": 3.6, "dir": [0.45, 1], "seed": 2},
    ]
    # Позы лица на крупных планах (anim/face.ts): он — шок, потом каменное лицо; она — скепсис, потом ярость.
    t_her = _r((T_CLOSE + T_WIDE) / 2)
    chars = {"him": {"face": [{"at": T_CLOSE + 0.1, "pose": "shock"}, {"at": _r(T_CLOSE + 0.6), "pose": "deadpan"}]},
             "her": {"face": [{"at": _r(t_her + 0.08), "pose": "skeptic"}, {"at": _r(t_her + 0.55), "pose": "rage"}]}}
    return {"fps": FPS, "on": 2, "fx": fx, "characters": chars}


# Лица героев (после разворота к дому) — крупные планы с 3/4 со стороны огня.
FACE_HIM, FACE_HER = [-0.5, 1.56, 0.75], [0.55, 1.47, 0.45]


def _three_quarter(face: list[float], yaw: float, dist: float) -> list[float]:
    import math

    a = math.radians(yaw)
    return [_r(face[0] + math.sin(a) * dist), _r(face[1] + 0.06), _r(face[2] + math.cos(a) * dist)]


def camera() -> dict:
    t_her = _r((T_CLOSE + T_WIDE) / 2)
    return {"fov": 36, "clamp": False, "keys": [
        # 1. Двое болтают на тротуаре, дом за дорогой.
        {"t": 0, "position": [0.4, 1.5, 7.8], "target": [0.0, 1.8, -3.0], "ease": "linear"},
        {"t": T_CLOSE - 0.02, "position": [0.3, 1.45, 8.4], "target": [0.0, 1.9, -3.0], "ease": "linear"},
        # 2. Крупно: камера со стороны огня — лица в оранжевом свете (он, потом она).
        {"t": T_CLOSE, "position": _three_quarter(FACE_HIM, 252, 1.5), "target": FACE_HIM, "cut": True},
        {"t": t_her - 0.02, "position": _three_quarter(FACE_HIM, 248, 1.35), "target": FACE_HIM, "ease": "linear"},
        {"t": t_her, "position": _three_quarter(FACE_HER, 112, 1.45), "target": FACE_HER, "cut": True},
        {"t": T_WIDE - 0.02, "position": _three_quarter(FACE_HER, 116, 1.3), "target": FACE_HER, "ease": "linear"},
        # 3. Общий план снизу из-за спин: силуэты на фоне горящего дома.
        {"t": T_WIDE, "position": [0.2, 1.0, 8.6], "target": [0.0, 2.3, -5.0], "cut": True},
        {"t": DUR, "position": [0.1, 1.05, 7.9], "target": [0.0, 2.3, -5.0], "ease": "linear"},
    ]}


def build_spec(strength: float = 0.9) -> dict:
    env = {"background": "#070a14", "fog": {"color": "#0b0f1c", "near": 12, "far": 34}, "exposure": 1.0, "envIntensity": 0.0,
           "toneMapping": "neutral",
           "toon": {"preset": "ink", "outline": {"width": 2.4, "ref": 1.4}, "paper": {"strength": 0.2}},
           "post": {"ao": 0, "bloom": False, "vignette": 0.15, "grain": 0.0, "ca": 0.0, "look": "vhs", "lookStrength": strength}}
    lights = [{"type": "hemisphere", "color": "#41507e", "ground": "#141018", "intensity": 0.9},
              {"type": "directional", "color": "#8ea2d6", "intensity": 0.45, "position": [5, 8, -4], "target": [0, 0, 0]},
              {"type": "point", "id": "street", "color": "#b8c8ff", "intensity": 3.0, "distance": 7, "position": [3.0, 3.0, 0.4]},
              {"type": "point", "id": "porch", "color": "#ffc27a", "intensity": 1.0, "distance": 3, "position": [0, 2.0, HOUSE_Z + 2.3],
               "keys": [{"t": 0, "intensity": 1.0}, {"t": T_BOOM, "intensity": 1.0}, {"t": T_BOOM + 0.01, "intensity": 0}]}]
    chars = [
        person("him", -0.5, 0.75, {"top": "#5a6fb0", "pants": "#1f2330", "hair": "#1b1614", "skin": "#c98e6a"}, False, 0.0, 22, 196),
        person("her", 0.55, 0.45, {"top": "#2c2a30", "pants": "#1d1b22", "hair": "#ece8e2", "skin": "#e8b49a"}, True, 0.7, -24, 168),
    ]
    return {"width": W, "height": H, "fps": FPS, "duration": DUR, "environment": env, "lights": lights, "objects": stage(),
            "camera": camera(), "characters": chars, "animation": animation(),
            "quality": {"shadows": True, "shadowSize": 1024, "antialias": True}}


# --------------------------------------------------------------------------- лист кадров

SHEET_TIMES = [
    (0.6, "ночь: болтают"), (T_BOOM + 0.0, "взрыв: вспышка"), (T_BOOM + 0.12, "огненные шары"), (T_FIRE + 0.45, "дом горит"), (T_FIRE + 0.8, "кусты огня"),
    (T_CLOSE + 0.3, "крупно: шок"), (T_CLOSE + 0.8, "каменное лицо"), (T_CLOSE + 1.3, "она: скепсис"), (T_CLOSE + 1.85, "ярость"),
    (T_WIDE + 0.4, "силуэты"), (T_WIDE + 1.2, "огонь по кругу"), (DUR - 0.3, "конец"),
]
REF_TIMES = [(9.6, "реф: свет на лицах"), (10.8, "реф: огонь"), (11.6, "реф: огонь"), (22.2, "реф: крупно")]


def sheet(video: Path, out: Path, tw: int = 216) -> None:
    from PIL import Image, ImageDraw, ImageFont

    th = int(tw * H / W)
    cols, cap = 6, 26
    rows = (len(SHEET_TIMES) + cols - 1) // cols
    ref_rows = 1 if REF.exists() else 0
    im = Image.new("RGB", (cols * tw, (rows + ref_rows) * (th + cap)), (14, 14, 18))
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(str(FX.FONTS / "Montserrat-Bold.ttf"), 14)
    for i, (t, lab) in enumerate(SHEET_TIMES):
        x, y = (i % cols) * tw, (i // cols) * (th + cap)
        im.paste(FX.frame_at(video, t, tw).resize((tw, th)), (x, y + cap))
        d.text((x + 5, y + 5), f"{t:.2f}s {lab}", font=f, fill=(255, 226, 120))
    if ref_rows:
        y = rows * (th + cap)
        for i, (t, lab) in enumerate(REF_TIMES):
            fr = FX.frame_at(REF, t, tw)
            # Реф 9:16 с чёрными полями — вписать по высоте.
            fr = fr.resize((tw, int(fr.height * tw / fr.width)))
            im.paste(fr.crop((0, max(0, (fr.height - th) // 2), tw, max(0, (fr.height - th) // 2) + th)), (i * tw, y + cap))
            d.text((i * tw + 5, y + 5), lab, font=f, fill=(140, 230, 190))
    im.save(out, quality=88)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"D:\vvf-offload\tmp")
    ap.add_argument("--preview", help="только кадры PNG: секунды через запятую")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--gl", default="gpu")
    ap.add_argument("--strength", type=float, default=0.9, help="сила VHS")
    ap.add_argument("--frames", help="только кадры A:B (замер скорости)")
    ap.add_argument("--tag", default="", help="суффикс файлов (cel_fire_demo<tag>.mp4)")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    out = Path(a.out)
    work = out / "cel_fire_work"
    work.mkdir(parents=True, exist_ok=True)
    if not a.no_build:
        FX.run(["npm.cmd" if sys.platform == "win32" else "npm", "run", "build:scene3d"], "сборка движка")
    spec = build_spec(a.strength)
    if a.preview:
        res = FX.previews(spec, [float(x) for x in a.preview.split(",")], work, "fire", a.gl)
        print(json.dumps([{k: p.get(k) for k in ("t", "file", "anim")} for p in res], ensure_ascii=False, indent=1))
        return 0
    sp = work / "scene.json"
    sp.write_text(json.dumps(spec, ensure_ascii=False), "utf-8")
    video = out / f"cel_fire_demo{a.tag}.mp4"
    log = out / f"cel_fire_anim{a.tag}.jsonl"
    timing = out / f"cel_fire_timing{a.tag}.jsonl"
    cmd = [*FX.render_cmd(sp, a.gl), "--out", str(video), "--crf", "18", "--anim-log", str(log), "--timing-log", str(timing)]
    if a.frames:
        cmd += ["--frames", a.frames]
    res = FX.run(cmd, "рендер")
    summary = json.loads(res.strip().splitlines()[-1])
    sheet_path = out / f"cel_fire_sheet{a.tag}.jpg"
    if not a.frames:
        sheet(video, sheet_path)
    print(json.dumps({"video": str(video), "sheet": str(sheet_path), "log": str(log), "timing_log": str(timing),
                      "render": {k: summary.get(k) for k in ("ok", "frames", "seconds", "warnings", "timing")}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
