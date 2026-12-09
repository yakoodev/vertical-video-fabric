"""Мем-серия 14 — проверка новенькой (Fable) на протыкания и мерцание через tools/model_check.

Герой scene3d (блочный зверёк) выгружается в GLB прямо из движка: служебная вещь ``mesh_dump`` кладёт меши героя в
мировых координатах в ``window.__meshDump``, этот скрипт забирает их через render.mjs/openScene и пишет GLB (части по
материалам: корпус/ручки/ножки — skin, гарнитура и бирка — accessory, морда-канвас — face_detail). Потом — Блендер
model_check (облёт 72 ракурса, поза rest; у зверька нет скелета — позы задаёт сам движок, проверяем две: покой и «та-да»).

    python tools/meme3d_ep14_fable_check.py D:/vvf-offload/memes/ep14          # GLB + model_check
    python tools/meme3d_ep14_fable_check.py D:/vvf-offload/memes/ep14 --glb-only
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import meme3d_ep14 as E  # noqa: E402
import meme3d_ep14_anim as A  # noqa: E402
import meme3d_pilot as P1  # noqa: E402

CHECK_DIR = Path(r"D:\vvf-offload\model_check")

EXPORT_MJS = r"""
import fs from "node:fs";
import { pathToFileURL } from "node:url";
const [renderMjs, specPath, outDir, packs] = process.argv.slice(2);
const R = await import(pathToFileURL(renderMjs).href);
const spec = JSON.parse(fs.readFileSync(specPath, "utf8"));
const opts = R.parseArgs(["--spec", specPath, "--packs", packs, "--gl", "gpu", "--workers", "1", "--inspect", "0"]);
for (const [name, t] of JSON.parse(process.env.POSES || "[]")) {
  const sc = await R.openScene(opts, spec);
  try {
    await sc.render(t);
    const dump = await sc.evaluate("JSON.stringify(window.__meshDump || {})");
    fs.writeFileSync(`${outDir}/dump_${name}.json`, dump);
  } finally {
    await sc.close();
  }
}
console.log(JSON.stringify({ ok: true }));
"""

LAYER = {"critter:body": "skin", "critter:shade": "skin", "critter:inside": "ignore"}
ACCESSORY = ("critter:headset", "critter:accent", "critter:tag", "critter:badge", "critter:clip", "critter:stem")


def layer_of(material: str, name: str) -> str:
    """Слой части для model_check: корпус/ручки/ножки — skin, гарнитура и бирки — accessory, наклейки-канвасы без имени
    материала (морда, надпись бирки) — face_detail (их со skin не сравнивают: это декаль на 2 мм над гранью)."""
    if material in LAYER:
        return LAYER[material]
    if material in ACCESSORY:
        return "accessory"
    if material in ("", "mat"):
        return "face_detail"
    return "other"


def write_glb(parts: list[dict], out: Path) -> dict:
    """Минимальный GLB: по мешу на часть (позиции + индексы), материал — цвет и имя «<слой>_<материал>»."""
    import struct

    import numpy as np

    blob = bytearray()
    views, accs, meshes, nodes, mats, mat_ix = [], [], [], [], [], {}
    stats: dict[str, int] = {}
    for i, p in enumerate(parts):
        pos = np.asarray(p["positions"], np.float32).reshape(-1, 3)
        idx = np.asarray(p["indices"], np.uint32).reshape(-1, 3)
        if p.get("flip"):
            idx = idx[:, ::-1]
        if not len(idx):
            continue
        lay = p.get("layer") or layer_of(p["material"], p["name"])
        if lay == "ignore":
            continue
        stats[lay] = stats.get(lay, 0) + 1
        mname = f"{lay}_{p['material'].replace(':', '_')}"
        if mname not in mat_ix:
            c = p["color"].lstrip("#")
            rgb = [int(c[j:j + 2], 16) / 255 for j in (0, 2, 4)]
            mat_ix[mname] = len(mats)
            mats.append({"name": mname, "pbrMetallicRoughness": {"baseColorFactor": [*[x ** 2.2 for x in rgb], 1.0], "metallicFactor": 0.0,
                                                                  "roughnessFactor": 0.8}, "doubleSided": False})
        for arr, target in ((pos, 34962), (idx.reshape(-1), 34963)):
            while len(blob) % 4:
                blob.append(0)
            views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": arr.nbytes, "target": target})
            blob += arr.tobytes()
        accs.append({"bufferView": len(views) - 2, "componentType": 5126, "count": len(pos), "type": "VEC3",
                     "min": pos.min(0).tolist(), "max": pos.max(0).tolist()})
        accs.append({"bufferView": len(views) - 1, "componentType": 5125, "count": int(idx.size), "type": "SCALAR"})
        meshes.append({"name": f"{p['name']}_{i}", "primitives": [{"attributes": {"POSITION": len(accs) - 2}, "indices": len(accs) - 1,
                                                                   "material": mat_ix[mname]}]})
        nodes.append({"name": f"{lay}_{p['name'] or 'part'}_{i}".replace(":", "_"), "mesh": len(meshes) - 1})
    gl = {"asset": {"version": "2.0", "generator": "meme3d_ep14_fable_check"}, "scene": 0, "scenes": [{"nodes": list(range(len(nodes)))}],
          "nodes": nodes, "meshes": meshes, "materials": mats, "accessors": accs, "bufferViews": views, "buffers": [{"byteLength": len(blob)}]}
    js = json.dumps(gl).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    while len(blob) % 4:
        blob.append(0)
    total = 12 + 8 + len(js) + 8 + len(blob)
    out.write_bytes(struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(js), 0x4E4F534A) + js
                    + struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))
    return stats


def export(work: Path, char: str = "fable") -> list[Path]:
    ch = A.fable() if char == "fable" else A.claude([0.0] * int(A.DUR * A.FPS), [])
    ch["position"] = [0, 0, 0]
    ch["yaw"] = 0
    ch.pop("move", None)
    ch["id"] = char
    spec = {"width": 512, "height": 512, "fps": 30, "duration": 30.0, "environment": {"background": "#808080"},
            "lights": [{"type": "ambient", "intensity": 1.0}], "characters": [ch],
            "objects": [{"id": "dump", "primitive": "mesh_dump", "params": {"char": char}, "position": [0, 0, 0]}],
            "camera": {"fov": 34, "keys": [{"t": 0, "position": [0, 0.15, 1.2], "target": [0, 0.1, 0]}]}}
    sp = work / "fable_glb_spec.json"
    sp.write_text(json.dumps(spec, ensure_ascii=False), "utf-8")
    mjs = work / "fable_glb_export.mjs"
    mjs.write_text(EXPORT_MJS, "utf-8")
    # Позы: покой (t=0) и «та-да» на выезде (ручки вверх) — из ключей самой новенькой.
    poses = [("rest", 0.5), ("tada", round(A.E.FABLE_IN[1] + 0.6, 3)), ("hips", round(A.SH["slide"][0] + 0.5, 3))]
    if char != "fable":  # эталон для сравнения: Клод в покое
        poses = [("rest", 0.5)]
    env = {**os.environ, "POSES": json.dumps(poses)}
    P1._run(["node", str(mjs), str(ROOT / "node" / "scene3d" / "render.mjs"), str(sp), str(work), str(P1.PACKS)], "выгрузка новенькой", env=env)
    out = []
    for name, _t in poses:
        parts = json.loads((work / f"dump_{name}.json").read_text("utf-8")).get(char) or []
        glb = work / f"{char}_{name}.glb"
        st = write_glb(parts, glb)
        print(f"{glb}: частей {len(parts)}, слои {st}")
        out.append(glb)
    return out


USERS = {  # моти-юзеры ролика: обычный (утро), в шоке (2+2), фанат на сцене
    "user_normal": {"size": 0.3, "hoodie": None, "mood": "type", "eyes": "normal"},
    "user_shock": {"size": 0.3, "hoodie": None, "mood": "rage", "eyes": "shock"},
    "user_fan": {"size": None, "hoodie": "#f2b5c8", "mood": "rage", "eyes": "happy"},
}


def export_users(work: Path) -> list[Path]:
    """Моти — вещи сцены, не герои: выгружаем их тем же mesh_dump (obj=id). Слой по размеру части: корпус/капюшон/лицо-шар
    (больше четверти габарита) — skin, глаза/рот/брови/румянец — face_detail (наклейки на шаре)."""
    import numpy as np

    objs = []
    for oid, prm in USERS.items():
        params = {"size": prm["size"] or E.FAN_SIZE, "hoodie": prm["hoodie"] or E.USER_HOODIE, "mood": prm["mood"], "eyes": prm["eyes"],
                  "laptop": False, "phase": 0.4}
        objs.append({"id": oid, "primitive": "mochi_user", "params": params, "position": [0, 0, 0]})
        objs.append({"id": f"dump_{oid}", "primitive": "mesh_dump", "params": {"obj": oid}, "position": [0, 0, 0]})
    spec = {"width": 512, "height": 512, "fps": 30, "duration": 5.0, "environment": {"background": "#808080"},
            "lights": [{"type": "ambient", "intensity": 1.0}], "characters": [], "objects": objs,
            "camera": {"fov": 34, "keys": [{"t": 0, "position": [0, 0.15, 1.2], "target": [0, 0.1, 0]}]}}
    sp = work / "users_glb_spec.json"
    sp.write_text(json.dumps(spec, ensure_ascii=False), "utf-8")
    mjs = work / "fable_glb_export.mjs"
    mjs.write_text(EXPORT_MJS, "utf-8")
    env = {**os.environ, "POSES": json.dumps([["users", 0.5]])}
    P1._run(["node", str(mjs), str(ROOT / "node" / "scene3d" / "render.mjs"), str(sp), str(work), str(P1.PACKS)], "выгрузка моти", env=env)
    dump = json.loads((work / "dump_users.json").read_text("utf-8"))
    out = []
    for oid in USERS:
        parts = dump.get(oid) or []
        allp = np.concatenate([np.asarray(x["positions"], np.float32).reshape(-1, 3) for x in parts])
        diag = float(np.linalg.norm(allp.max(0) - allp.min(0)))
        for x in parts:
            q = np.asarray(x["positions"], np.float32).reshape(-1, 3)
            x["layer"] = "skin" if float(np.linalg.norm(q.max(0) - q.min(0))) > 0.25 * diag else "face_detail"
            x["name"] = x["name"] if x["name"] != "part" else ""
        glb = work / f"{oid}.glb"
        st = write_glb(parts, glb)
        print(f"{glb}: частей {len(parts)}, слои {st}")
        out.append(glb)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir")
    ap.add_argument("--glb-only", action="store_true")
    ap.add_argument("--char", default="fable", help="claude — эталон: тот же облёт на привычном герое")
    ap.add_argument("--skip-export", action="store_true", help="GLB уже выгружены — только model_check")
    a = ap.parse_args()
    work = Path(a.out_dir).resolve() / "work"
    work.mkdir(parents=True, exist_ok=True)
    if a.char == "users":
        glbs = [work / f"{oid}.glb" for oid in USERS] if a.skip_export else export_users(work)
    else:
        glbs = [work / f"{a.char}_{n}.glb" for n in ("rest", "tada", "hips")] if a.skip_export else export(work, a.char)
    if a.glb_only:
        return 0
    hints = work / "fable_hints.json"
    hints.write_text(json.dumps({"assign": {"skin_*": "skin", "*/skin_*": "skin", "accessory_*": "accessory", "*/accessory_*": "accessory",
                                            "face_detail_*": "face_detail", "*/face_detail_*": "face_detail"}}), "utf-8")
    res = {}
    for glb in glbs:
        out = CHECK_DIR / f"ep14_{glb.stem}"
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "model_check" / "run_check.py"), "--model", str(glb), "--out", str(out),
                            "--poses", "rest", "--hints", str(hints)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        rep = out / "report" / "report.json"
        if not rep.is_file():
            print(r.stdout[-1500:], r.stderr[-1500:])
            raise SystemExit(f"model_check не дал отчёт: {glb}")
        j = json.loads(rep.read_text("utf-8"))
        res[glb.stem] = {"score": j.get("score"), "clean": j.get("clean"),
                         "clusters": [(c.get("type"), c.get("severity"), c.get("parts")) for c in j.get("clusters", [])][:12],
                         "report": str(rep)}
    (work / f"{a.char}_model_check.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
