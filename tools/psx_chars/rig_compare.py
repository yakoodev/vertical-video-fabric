"""Сверка скелета: локальные повороты костей GLB против исходного Quaternius (анимации UAL ставят повороты как есть).

    python tools/psx_chars/rig_compare.py base.gltf new.glb   → максимум расхождения поворота (°) по костям
"""
from __future__ import annotations

import json
import math
import struct
import sys


def load_json(path: str) -> dict:
    data = open(path, "rb").read()
    if data[:4] == b"glTF":
        n = struct.unpack("<I", data[12:16])[0]
        return json.loads(data[20:20 + n])
    return json.loads(data)


def bones(g: dict) -> dict:
    skin = g["skins"][0]
    out = {}
    for j in skin["joints"]:
        n = g["nodes"][j]
        out[n["name"]] = (n.get("rotation", [0, 0, 0, 1]), n.get("translation", [0, 0, 0]), n.get("scale", [1, 1, 1]))
    return out


def qangle(a, b) -> float:
    d = abs(sum(x * y for x, y in zip(a, b)))
    return math.degrees(2 * math.acos(min(1.0, d)))


def compare(a_path: str, b_path: str) -> dict:
    A, B = bones(load_json(a_path)), bones(load_json(b_path))
    res = {"missing": sorted(set(A) - set(B)), "extra": sorted(set(B) - set(A)), "rot": {}, "scale": {}}
    for k in A:
        if k in B:
            res["rot"][k] = round(qangle(A[k][0], B[k][0]), 4)
            res["scale"][k] = [round(x, 4) for x in B[k][2]]
    res["max_rot"] = max(res["rot"].values()) if res["rot"] else None
    return res


if __name__ == "__main__":
    r = compare(sys.argv[1], sys.argv[2])
    worst = sorted(r["rot"].items(), key=lambda kv: -kv[1])[:6]
    print(json.dumps({"missing": r["missing"], "extra": r["extra"], "max_rot_deg": r["max_rot"], "worst": worst,
                      "non_unit_scale": {k: v for k, v in r["scale"].items() if any(abs(x - 1) > 1e-3 for x in v)}},
                     ensure_ascii=False))
