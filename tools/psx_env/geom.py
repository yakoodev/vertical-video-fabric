"""Лоу-поли геометрия окружения кодом (без Блендера) и запись GLB с текстурами.

Координаты — как в движке (y вверх, метры). Каждая деталь копится в «части» (Part): материал → вершины, нормали,
UV, треугольники. Part.write(path) — GLB: свои PNG внутри, ближайший фильтр, extras psxTexRes 0 (тексели как есть),
двусторонние материалы, эмиссия (окна, лампы) — emissiveTexture + KHR_materials_emissive_strength.
"""
from __future__ import annotations

import io
import json
import math
import struct
from pathlib import Path

import numpy as np


def rot_matrix(rx=0.0, ry=0.0, rz=0.0):
    """Поворот (градусы) как Euler XYZ в three.js: M = Rx · Ry · Rz."""
    ax, ay, az = (math.radians(v) for v in (rx, ry, rz))
    cx, sx, cy, sy, cz, sz = math.cos(ax), math.sin(ax), math.cos(ay), math.sin(ay), math.cos(az), math.sin(az)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return Rx @ Ry @ Rz


class Mat:
    def __init__(self, name, tex, emissive=None, strength=1.0, color=(1, 1, 1), double=True):
        self.name, self.tex, self.emissive, self.strength, self.color, self.double = name, tex, emissive, strength, color, double


class Part:
    def __init__(self, name, ambient=None):
        """ambient (r, g, b) — «запечённый» свет: эмиссия = своя текстура × этот цвет у неэмиссивных материалов
        (как вершинный свет игр PS1 — текстура читается и в темноте, лампы сцены добавляют пятна света)."""
        self.name = name
        self.ambient = ambient
        self.geo: dict[str, dict] = {}
        self.mats: dict[str, Mat] = {}

    def _g(self, mat: Mat):
        self.mats[mat.name] = mat
        return self.geo.setdefault(mat.name, {"p": [], "n": [], "uv": [], "i": []})

    # ------------------------------------------------------------------ примитивы
    def tri_list(self, mat, pts, nrm, uvs):
        g = self._g(mat)
        base = len(g["p"])
        g["p"].extend(pts)
        g["n"].extend(nrm)
        g["uv"].extend(uvs)
        for k in range(0, len(pts), 3):
            g["i"].extend([base + k, base + k + 1, base + k + 2])

    def quad(self, mat, p, uv, n=None):
        """p: 4 точки по кругу (против часовой при взгляде с лицевой стороны), uv: 4 пары."""
        p = [np.asarray(x, float) for x in p]
        if n is None:
            n = np.cross(p[1] - p[0], p[2] - p[0])
            n = n / (np.linalg.norm(n) or 1)
        g = self._g(mat)
        base = len(g["p"])
        for k in range(4):
            g["p"].append(p[k])
            g["n"].append(n)
            g["uv"].append(uv[k])
        g["i"].extend([base, base + 1, base + 2, base, base + 2, base + 3])

    def box(self, mat, center, size, rot=(0, 0, 0), tile=None, fit=None, faces="all", mats=None, uvrect=None):
        """Коробка. tile=(м по u, м по v) — UV в метрах (тайлинг), иначе каждая грань целиком 0..1 (fit).
        mats: {'+x','-x','+y','-y','+z','-z'} → свой материал грани (с fit). faces: какие грани ('all' или строка
        из 'xXyYzZ' — x = −x, X = +x...). uvrect (u0, v0, u1, v1) — часть атласа для fit-граней."""
        c = np.asarray(center, float)
        sx, sy, sz = (v / 2 for v in size)
        R = rot_matrix(*rot)
        defs = {  # грань: (нормаль, ось u, ось v, полу-размеры)
            "+z": ((0, 0, 1), (1, 0, 0), (0, 1, 0)), "-z": ((0, 0, -1), (-1, 0, 0), (0, 1, 0)),
            "+x": ((1, 0, 0), (0, 0, -1), (0, 1, 0)), "-x": ((-1, 0, 0), (0, 0, 1), (0, 1, 0)),
            "+y": ((0, 1, 0), (1, 0, 0), (0, 0, -1)), "-y": ((0, -1, 0), (1, 0, 0), (0, 0, 1)),
        }
        half = np.array([sx, sy, sz])
        code = {"-x": "x", "+x": "X", "-y": "y", "+y": "Y", "-z": "z", "+z": "Z"}
        for key, (n, u, v) in defs.items():
            if faces != "all" and code[key] not in faces:
                continue
            n, u, v = np.array(n, float), np.array(u, float), np.array(v, float)
            hu = abs(np.dot(half, u))
            hv = abs(np.dot(half, v))
            fc = n * abs(np.dot(half, n))
            corners = [fc - u * hu - v * hv, fc + u * hu - v * hv, fc + u * hu + v * hv, fc - u * hu + v * hv]
            m = (mats or {}).get(key, mat)
            if m is None:
                continue
            if tile and not (mats and key in mats):
                tu, tv = tile
                uv = [((k @ u) / tu, (k @ v) / tv) for k in corners]
            else:
                u0, v0, u1, v1 = uvrect or (0, 0, 1, 1)
                uv = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
            pts = [c + R @ k for k in corners]
            self.quad(m, pts, uv, R @ n)

    def cyl(self, mat, p0, p1, r0, r1=None, seg=6, tile_u=1.0, tile_v=1.0, caps=True, smooth=True, cap_mat=None, twist=0.0):
        """Цилиндр/конус между точками p0 → p1. UV: u вокруг (tile_u повторов), v — по длине (метры / tile_v)."""
        r1 = r0 if r1 is None else r1
        p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
        ax = p1 - p0
        L = float(np.linalg.norm(ax))
        if L < 1e-6:
            return
        w = ax / L
        a = np.array([1.0, 0, 0]) if abs(w[0]) < 0.9 else np.array([0, 0, 1.0])
        e1 = np.cross(w, a)
        e1 /= np.linalg.norm(e1)
        e2 = np.cross(w, e1)
        slope = (r0 - r1) / L
        pts, nrm, uvs = [], [], []
        for k in range(seg):
            a0 = (k / seg) * math.tau + twist
            a1 = ((k + 1) / seg) * math.tau + twist
            d0 = math.cos(a0) * e1 + math.sin(a0) * e2
            d1 = math.cos(a1) * e1 + math.sin(a1) * e2
            q = [p0 + d0 * r0, p0 + d1 * r0, p1 + d1 * r1, p1 + d0 * r1]
            if smooth:
                n0 = d0 + w * slope
                n1 = d1 + w * slope
                n0 /= np.linalg.norm(n0)
                n1 /= np.linalg.norm(n1)
                ns = [n0, n1, n1, n0]
            else:
                f = np.cross(q[1] - q[0], q[3] - q[0])
                f /= (np.linalg.norm(f) or 1)
                ns = [f] * 4
            u0, u1 = k / seg * tile_u, (k + 1) / seg * tile_u
            uv = [(u0, 0), (u1, 0), (u1, L / tile_v), (u0, L / tile_v)]
            for idx in (0, 1, 2, 0, 2, 3):
                pts.append(q[idx])
                nrm.append(ns[idx])
                uvs.append(uv[idx])
        self.tri_list(mat, pts, nrm, uvs)
        if caps:
            cm = cap_mat or mat
            for (pc, rr, sgn) in ((p0, r0, -1), (p1, r1, 1)):
                if rr < 1e-5:
                    continue
                cp, cn, cu = [], [], []
                for k in range(seg):
                    a0 = (k / seg) * math.tau + twist
                    a1 = ((k + 1) / seg) * math.tau + twist
                    d0 = math.cos(a0) * e1 + math.sin(a0) * e2
                    d1 = math.cos(a1) * e1 + math.sin(a1) * e2
                    tri = [pc, pc + d0 * rr, pc + d1 * rr] if sgn > 0 else [pc, pc + d1 * rr, pc + d0 * rr]
                    for t_ in tri:
                        cp.append(t_)
                        cn.append(w * sgn)
                    cu += [(0.5, 0.5), (0.5 + 0.5 * math.cos(a0), 0.5 + 0.5 * math.sin(a0)),
                           (0.5 + 0.5 * math.cos(a1), 0.5 + 0.5 * math.sin(a1))] if sgn > 0 else \
                          [(0.5, 0.5), (0.5 + 0.5 * math.cos(a1), 0.5 + 0.5 * math.sin(a1)),
                           (0.5 + 0.5 * math.cos(a0), 0.5 + 0.5 * math.sin(a0))]
                self.tri_list(cm, cp, cn, cu)

    def blob(self, mat, center, radius, seg=6, rings=4, squash=(1, 1, 1), tile=1.0, seed=0, rough=0.15):
        """Кривой шар (камень, пыль): UV-сфера с шумом радиуса."""
        c = np.asarray(center, float)
        rs = np.random.default_rng(seed)
        jit = 1 + rough * (rs.random((rings + 1, seg + 1)) - 0.5) * 2
        jit[:, -1] = jit[:, 0]
        V = {}
        for i in range(rings + 1):
            th = math.pi * i / rings
            for j in range(seg + 1):
                ph = math.tau * j / seg
                d = np.array([math.sin(th) * math.cos(ph), math.cos(th), math.sin(th) * math.sin(ph)])
                V[i, j] = (c + d * radius * np.array(squash) * jit[i, j % seg if j < seg else 0], d, (j / seg * tile, i / rings * tile))
        pts, nrm, uvs = [], [], []
        for i in range(rings):
            for j in range(seg):
                a, b, cc, d = V[i, j], V[i, j + 1], V[i + 1, j + 1], V[i + 1, j]
                for q in (a, cc, b, a, d, cc):
                    pts.append(q[0])
                    nrm.append(q[1])
                    uvs.append(q[2])
        self.tri_list(mat, pts, nrm, uvs)

    def merge(self, other: "Part", offset=(0, 0, 0), rot=(0, 0, 0)):
        R = rot_matrix(*rot)
        o = np.asarray(offset, float)
        for mn, g in other.geo.items():
            m = other.mats[mn]
            pts = [o + R @ np.asarray(p) for p in g["p"]]
            ns = [R @ np.asarray(n) for n in g["n"]]
            G = self._g(m)
            base = len(G["p"])
            G["p"].extend(pts)
            G["n"].extend(ns)
            G["uv"].extend(g["uv"])
            G["i"].extend([base + i for i in g["i"]])

    def tri_count(self):
        return sum(len(g["i"]) // 3 for g in self.geo.values())

    # ------------------------------------------------------------------ GLB
    def write(self, path: Path, tex_dir: Path):
        j = {"asset": {"version": "2.0", "generator": "vvf psx_env geom.py"}, "scene": 0, "scenes": [{"nodes": []}],
             "nodes": [], "meshes": [], "materials": [], "textures": [], "images": [], "samplers": [
                 {"magFilter": 9728, "minFilter": 9728, "wrapS": 10497, "wrapT": 10497}],
             "accessors": [], "bufferViews": [], "buffers": [], "extensionsUsed": []}
        blob = bytearray()

        def view(data: bytes, target=None):
            while len(blob) % 4:
                blob.append(0)
            off = len(blob)
            blob.extend(data)
            v = {"buffer": 0, "byteOffset": off, "byteLength": len(data)}
            if target:
                v["target"] = target
            j["bufferViews"].append(v)
            return len(j["bufferViews"]) - 1

        def acc(arr, typ, ctype=5126, target=34962, minmax=False):
            arr = np.ascontiguousarray(arr)
            vi = view(arr.tobytes(), target)
            a = {"bufferView": vi, "componentType": ctype, "count": int(arr.shape[0]), "type": typ}
            if minmax:
                a["min"] = [float(x) for x in arr.min(0)]
                a["max"] = [float(x) for x in arr.max(0)]
            j["accessors"].append(a)
            return len(j["accessors"]) - 1

        img_idx = {}

        def texture(name):
            if name in img_idx:
                return img_idx[name]
            data = (tex_dir / f"{name}.png").read_bytes()
            vi = view(data)
            j["images"].append({"name": name, "mimeType": "image/png", "bufferView": vi})
            j["textures"].append({"sampler": 0, "source": len(j["images"]) - 1})
            img_idx[name] = len(j["textures"]) - 1
            return img_idx[name]

        prims = []
        for mi, (mn, g) in enumerate(self.geo.items()):
            m = self.mats[mn]
            mat = {"name": mn, "pbrMetallicRoughness": {"baseColorTexture": {"index": texture(m.tex)},
                                                          "baseColorFactor": [*m.color, 1.0], "metallicFactor": 0.0,
                                                          "roughnessFactor": 1.0},
                   "doubleSided": bool(m.double), "extras": {"psxTexRes": 0}}
            if not m.emissive and self.ambient:
                mat["emissiveTexture"] = {"index": texture(m.tex)}
                mat["emissiveFactor"] = [float(v) for v in self.ambient]
            if m.emissive:
                mat["emissiveTexture"] = {"index": texture(m.emissive)}
                mat["emissiveFactor"] = [1.0, 1.0, 1.0]
                if m.strength != 1.0:
                    mat["extensions"] = {"KHR_materials_emissive_strength": {"emissiveStrength": float(m.strength)}}
                    if "KHR_materials_emissive_strength" not in j["extensionsUsed"]:
                        j["extensionsUsed"].append("KHR_materials_emissive_strength")
            j["materials"].append(mat)
            P = np.asarray(g["p"], np.float32)
            N = np.asarray(g["n"], np.float32)
            UV = np.asarray(g["uv"], np.float32)
            UV[:, 1] = 1 - UV[:, 1]  # glTF: v сверху вниз
            I = np.asarray(g["i"], np.uint32)
            prims.append({"attributes": {"POSITION": acc(P, "VEC3", minmax=True), "NORMAL": acc(N, "VEC3"),
                                         "TEXCOORD_0": acc(UV, "VEC2")},
                          "indices": acc(I, "SCALAR", 5125, 34963), "material": mi})
        j["meshes"].append({"name": self.name, "primitives": prims})
        j["nodes"].append({"name": self.name, "mesh": 0})
        j["scenes"][0]["nodes"] = [0]
        if not j["extensionsUsed"]:
            del j["extensionsUsed"]
        while len(blob) % 4:
            blob.append(0)
        j["buffers"].append({"byteLength": len(blob)})
        js = json.dumps(j, separators=(",", ":")).encode()
        while len(js) % 4:
            js += b" "
        total = 12 + 8 + len(js) + 8 + len(blob)
        Path(path).write_bytes(struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(js), 0x4E4F534A) + js
                               + struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))
        return total
