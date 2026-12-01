"""Слёзы Вани (пилот «Прыг-скок» v3).

1) ``vanya_cry.glb`` — тот же Ваня (меш, скелет, развёртка), но в текстуре: мокрые дорожки слёз по щекам с бликом
   (блик — ещё и в карте свечения, чтобы читался в тёмном кабинете), красные припухшие веки, розовый нос.
   Тексели берутся по положению на теле (развёртка из рабочего vanya_mesh.npz, как в paint.py).
2) ``drop_paths()`` — пути капель по щекам в метрах сцены, относительно кости Head в позе привязки
   ([вправо, вверх, вперёд] персонажа): капли — объекты сцены, приклеенные к голове (attach с orient).

    python tools/psx_chars/tears.py      — пишет node/scene3d/assets/abaddon/vanya_cry.glb и печатает пути
"""
from __future__ import annotations

import io
import json
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from gltf_anim import Rig, read_glb  # noqa: E402
import paint as PT  # noqa: E402

REPO = HERE.parents[1]
SRC = REPO / "node" / "scene3d" / "assets" / "abaddon" / "vanya.glb"
OUT = REPO / "node" / "scene3d" / "assets" / "abaddon" / "vanya_cry.glb"
NPZ = Path(r"D:\vvf-offload\abaddon\models\work\vanya_mesh.npz")
HEIGHT = 1.05  # рост Вани в сцене (build2.HEIGHT)


def _lm(d):
    return {k[3:]: d[k] for k in d.files if k.startswith("LM_")}


def texels():
    d = np.load(NPZ)
    objs, OBJ, P, N, G = PT.rasterize(d)
    keys = [str(k) for k in d["group_keys"]]
    head = G[..., keys.index("head")] > 0.5
    body = OBJ == objs.index("Body")
    LM = _lm(d)
    front = head & body & (N[..., 1] < -0.1) & (P[..., 2] > LM["chin"][2] - 0.015) & (np.abs(P[..., 0]) < 0.11)
    return P, N, front, LM


def streak_curves(LM, side):
    """Дорожка слезы (Blender-оси: x — влево, z — вверх): от нижнего века к углу рта/подбородку, чуть наружу."""
    ex, ez = LM["eye_l"][0], LM["eye_l"][2]
    rx = (LM["eye_w"][0] - LM["eye_l"][0]) / 2
    ry = (LM["eye_w"][2] - LM["eye_l"][2]) / 2
    z0 = ez - ry * 1.0
    z1 = LM["chin"][2] + 0.012
    zs = np.linspace(z0, z1, 40)
    t = (z0 - zs) / (z0 - z1)
    xs = side * (ex + rx * (0.15 + 0.35 * t) + 0.004 * np.sin(t * 9))
    return np.stack([xs, zs], 1), rx, ry


def make_cry():
    j, binc = read_glb(SRC)
    img_i = j["textures"][j["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"]["index"]]["source"]
    bv = j["bufferViews"][j["images"][img_i]["bufferView"]]
    png = binc[bv.get("byteOffset", 0): bv.get("byteOffset", 0) + bv["byteLength"]]
    tex = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"), float) / 255
    H, W = tex.shape[:2]
    P, N, front, LM = texels()
    assert front.shape == (H, W), (front.shape, tex.shape)
    x, z = P[..., 0], P[..., 2]
    col = tex.copy()
    emit = np.zeros_like(col)
    ex, ez = LM["eye_l"][0], LM["eye_l"][2]
    rx = (LM["eye_w"][0] - LM["eye_l"][0]) / 2
    ry = (LM["eye_w"][2] - LM["eye_l"][2]) / 2
    for side in (1, -1):
        # покрасневшие, припухшие веки: розовое кольцо вокруг глаза, сильнее снизу
        dx = (x - side * ex) / (rx * 1.25)
        dz = (z - ez) / (ry * 1.25)
        r = np.sqrt(dx ** 2 + dz ** 2)
        ring = front * np.exp(-((r - 1.05) / 0.32) ** 2) * (1 + 0.6 * (dz < 0))
        col = col * (1 - 0.55 * np.clip(ring, 0, 1)[..., None]) + np.array([0.86, 0.38, 0.36]) * 0.55 * np.clip(ring, 0, 1)[..., None]
        # белок глаза — розоватый
        inner = front * (r < 0.62)
        bright = col.mean(-1) > 0.75
        col = np.where((inner & bright)[..., None], col * np.array([1.0, 0.82, 0.8]), col)
        # дорожка: тёмная мокрая полоса + блик по краю
        curve, _, _ = streak_curves(LM, side)
        d = np.full(x.shape, 9.0)
        for (cx, cz) in curve:
            d = np.minimum(d, np.hypot(x - cx, z - cz))
        wid = rx * 0.16
        wet = front * np.clip(1 - d / wid, 0, 1)
        col = col * (1 - 0.32 * wet[..., None]) + np.array([0.62, 0.42, 0.42]) * 0.15 * wet[..., None]
        glint = front & (d < wid * 0.42)
        col = np.where(glint[..., None], col * 0.45 + np.array([0.78, 0.86, 0.95]) * 0.55, col)
        spark = glint & ((np.round((z - ez) / (ry * 0.4)) % 3) == 0)
        emit = np.where(glint[..., None], np.array([0.12, 0.15, 0.2]), emit)
        emit = np.where(spark[..., None], np.array([0.4, 0.48, 0.58]), emit)
    # нос и щёки краснее
    nose = front * np.exp(-(x / (rx * 0.9)) ** 2 - ((z - LM["nose"][2]) / (ry * 0.8)) ** 2)
    col = col * (1 - 0.3 * nose[..., None]) + np.array([0.9, 0.45, 0.42]) * 0.3 * nose[..., None]
    out_png = io.BytesIO()
    Image.fromarray((np.clip(col, 0, 1) * 255 + 0.5).astype(np.uint8)).save(out_png, "PNG")
    em_png = io.BytesIO()
    Image.fromarray((np.clip(emit, 0, 1) * 255 + 0.5).astype(np.uint8)).save(em_png, "PNG")
    Image.fromarray((np.clip(col, 0, 1) * 255 + 0.5).astype(np.uint8)).resize((W * 3, H * 3), Image.NEAREST).save(
        r"D:\vvf-offload\abaddon\env\vanya_cry_tex_x3.png")
    # пересборка бинарника: все буферные представления как были, кроме картинки; + картинка свечения
    blob = bytearray()
    views = []
    for i, v in enumerate(j["bufferViews"]):
        data = binc[v.get("byteOffset", 0): v.get("byteOffset", 0) + v["byteLength"]]
        if i == j["images"][img_i]["bufferView"]:
            data = out_png.getvalue()
        while len(blob) % 4:
            blob.append(0)
        nv = dict(v)
        nv["byteOffset"] = len(blob)
        nv["byteLength"] = len(data)
        blob.extend(data)
        views.append(nv)
    while len(blob) % 4:
        blob.append(0)
    views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(em_png.getvalue())})
    blob.extend(em_png.getvalue())
    while len(blob) % 4:
        blob.append(0)
    j["bufferViews"] = views
    j["images"].append({"name": "vanya_cry_emit", "mimeType": "image/png", "bufferView": len(views) - 1})
    j["textures"].append({"sampler": j["textures"][0].get("sampler", 0), "source": len(j["images"]) - 1})
    body = j["materials"][0]
    body["emissiveTexture"] = {"index": len(j["textures"]) - 1}
    body["emissiveFactor"] = [1.0, 1.0, 1.0]
    j["buffers"] = [{"byteLength": len(blob)}]
    js = json.dumps(j, separators=(",", ":")).encode()
    while len(js) % 4:
        js += b" "
    total = 12 + 8 + len(js) + 8 + len(blob)
    OUT.write_bytes(struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(js), 0x4E4F534A) + js
                    + struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))
    return OUT


def drop_paths(n=6):
    """Пути капель: {'l'|'r': [[вправо, вверх, вперёд] м от кости Head]} — точки на поверхности щеки (+2 мм наружу)."""
    P, N, front, LM = texels()
    rig = Rig(SRC)
    _, Pp = rig.fk({})
    head = Pp["Head"]  # glTF-оси: (x, y вверх, z вперёд)
    j, _ = read_glb(SRC)
    acc = j["accessors"][j["meshes"][0]["primitives"][0]["attributes"]["POSITION"]]
    k = HEIGHT / (acc["max"][1] - acc["min"][1])
    Pf, Nf = P[front], N[front]
    out = {}
    for side, nm in ((1, "l"), (-1, "r")):
        curve, rx, ry = streak_curves(LM, side)
        pts = []
        for (cx, cz) in curve[:: max(1, len(curve) // n)]:
            i = int(np.argmin((Pf[:, 0] - cx) ** 2 + (Pf[:, 2] - cz) ** 2))
            p = Pf[i] - Nf[i] * 0.0 + np.array([0, -0.004, 0])  # чуть впереди кожи (лицо смотрит в −y Блендера)
            g = np.array([p[0], p[2], -p[1]])  # → glTF
            rel = (g - head) * k
            pts.append([round(float(-rel[0]), 4), round(float(rel[1]), 4), round(float(rel[2]), 4)])
        out[nm] = pts
    return out


if __name__ == "__main__":
    print(make_cry())
    dp = drop_paths(7)
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(r"D:\vvf-offload\abaddon\env\tear_paths.json")
    out.write_text(json.dumps(dp), "utf-8")
    print(json.dumps(dp))
