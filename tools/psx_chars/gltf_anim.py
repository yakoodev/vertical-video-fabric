"""Скелет glTF без Блендера: чтение покоя костей и клипов, прямая кинематика, запись GLB «только анимации».

Кватернионы — как в glTF: (x, y, z, w). Мир — оси модели (y вверх, лицо в +z, левая сторона персонажа +x).
"""
from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np


# --------------------------------------------------------------------------- кватернионы
def qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return np.array([aw * bx + ax * bw + ay * bz - az * by,
                     aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw,
                     aw * bw - ax * bx - ay * by - az * bz])


def qinv(q):
    return np.array([-q[0], -q[1], -q[2], q[3]])


def qrot(q, v):
    p = np.array([v[0], v[1], v[2], 0.0])
    return qmul(qmul(q, p), qinv(q))[:3]


def qaxis(axis, deg):
    a = np.asarray(axis, float)
    a = a / (np.linalg.norm(a) or 1)
    h = np.radians(deg) / 2
    return np.array([*(a * np.sin(h)), np.cos(h)])


def qeuler(x=0.0, y=0.0, z=0.0):
    """Поворот в осях модели: сначала z (крен), потом x (наклон), потом y (курс)."""
    return qmul(qaxis([0, 1, 0], y), qmul(qaxis([1, 0, 0], x), qaxis([0, 0, 1], z)))


def qbetween(u, v):
    u = np.asarray(u, float) / (np.linalg.norm(u) or 1)
    v = np.asarray(v, float) / (np.linalg.norm(v) or 1)
    d = float(np.dot(u, v))
    if d < -0.99999:
        ax = np.cross([1, 0, 0], u)
        if np.linalg.norm(ax) < 1e-6:
            ax = np.cross([0, 1, 0], u)
        return qaxis(ax, 180)
    c = np.cross(u, v)
    q = np.array([c[0], c[1], c[2], 1 + d])
    return q / np.linalg.norm(q)


def qslerp(a, b, t):
    a = np.asarray(a, float)
    b = np.asarray(b, float)
    d = float(np.dot(a, b))
    if d < 0:
        b, d = -b, -d
    if d > 0.9995:
        q = a + (b - a) * t
        return q / np.linalg.norm(q)
    th = np.arccos(d)
    return (np.sin((1 - t) * th) * a + np.sin(t * th) * b) / np.sin(th)


# --------------------------------------------------------------------------- GLB
def read_glb(p: Path):
    b = Path(p).read_bytes()
    jl = struct.unpack("<I", b[12:16])[0]
    j = json.loads(b[20:20 + jl])
    rest = b[20 + jl:]
    binc = b""
    if len(rest) >= 8:
        bl = struct.unpack("<I", rest[:4])[0]
        binc = rest[8:8 + bl]
    return j, binc


def accessor(j, binc, i):
    a = j["accessors"][i]
    bv = j["bufferViews"][a["bufferView"]]
    n = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[a["type"]]
    off = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    arr = np.frombuffer(binc, np.float32, a["count"] * n, off)
    return arr.reshape(a["count"], n) if n > 1 else arr


def sample_clip(path: Path, clip: str, t: float) -> dict:
    """Локальные повороты (и положение таза) клипа библиотеки в момент t: {кость: quat}, {'pelvis.pos': vec}."""
    j, binc = read_glb(path)
    anim = next(a for a in j["animations"] if a["name"] == clip)
    out = {}
    for ch in anim["channels"]:
        node = j["nodes"][ch["target"]["node"]]["name"]
        s = anim["samplers"][ch["sampler"]]
        ts = accessor(j, binc, s["input"])
        vs = accessor(j, binc, s["output"])
        k = int(np.clip(np.searchsorted(ts, t), 0, len(ts) - 1))
        if ch["target"]["path"] == "rotation":
            out[node] = np.array(vs[k], float)
        elif ch["target"]["path"] == "translation" and node == "pelvis":
            out["pelvis.pos"] = np.array(vs[k], float)
    return out


class Clip:
    """Клип библиотеки целиком: выборка в любой момент (повороты — slerp между ключами, таз — линейно)."""

    def __init__(self, path: Path, name: str):
        j, binc = read_glb(path)
        anim = next(a for a in j["animations"] if a["name"] == name)
        self.name = name
        self.rot, self.pos = {}, None
        self.dur = 0.0
        for ch in anim["channels"]:
            node = j["nodes"][ch["target"]["node"]]["name"]
            s = anim["samplers"][ch["sampler"]]
            ts = np.array(accessor(j, binc, s["input"]), float)
            vs = np.array(accessor(j, binc, s["output"]), float)
            self.dur = max(self.dur, float(ts[-1]))
            if ch["target"]["path"] == "rotation":
                self.rot[node] = (ts, vs)
            elif ch["target"]["path"] == "translation" and node == "pelvis":
                self.pos = (ts, vs)

    @staticmethod
    def _at(ts, vs, t, quat):
        t = min(max(t, float(ts[0])), float(ts[-1]))
        k = int(np.searchsorted(ts, t, side="right")) - 1
        k = max(0, min(k, len(ts) - 2)) if len(ts) > 1 else 0
        if len(ts) == 1:
            return vs[0].copy()
        u = (t - ts[k]) / max(1e-9, ts[k + 1] - ts[k])
        u = min(1.0, max(0.0, u))
        return qslerp(vs[k], vs[k + 1], u) if quat else vs[k] + (vs[k + 1] - vs[k]) * u

    def sample(self, t, loop=False):
        if loop and self.dur > 0:
            t = t % self.dur
        out = {b: self._at(ts, vs, t, True) for b, (ts, vs) in self.rot.items()}
        pel = self._at(*self.pos, t, False) if self.pos else None
        return out, pel


def blend_pose(a, b, w):
    """Смесь двух поз (повороты slerp, таз lerp): w = 0 → a, 1 → b. Кости, которых нет в одной позе, берутся из другой."""
    (ra, pa), (rb, pb) = a, b
    r = {}
    for k in set(ra) | set(rb):
        if k in ra and k in rb:
            r[k] = qslerp(ra[k], rb[k], w)
        else:
            r[k] = (ra.get(k) if k in ra else rb[k]).copy()
    p = pa if pb is None else (pb if pa is None else pa + (pb - pa) * w)
    return r, p


class Rig:
    """Покой скелета из GLB персонажа: родители, локальные TRS; прямая кинематика по локальным поворотам."""

    def __init__(self, glb: Path):
        self.j, _ = read_glb(glb)
        self.nodes = self.j["nodes"]
        self.parent = {}
        for i, n in enumerate(self.nodes):
            for c in n.get("children", []):
                self.parent[c] = i
        self.idx = {n["name"]: i for i, n in enumerate(self.nodes)}
        self.T = {n["name"]: np.array(n.get("translation", [0, 0, 0]), float) for n in self.nodes}
        self.R = {n["name"]: np.array(n.get("rotation", [0, 0, 0, 1]), float) for n in self.nodes}
        self.S = {n["name"]: np.array(n.get("scale", [1, 1, 1]), float) for n in self.nodes}
        # порядок «родитель раньше ребёнка», только кости (от root вниз)
        self.order = []
        root = self.idx["root"]

        def walk(i):
            self.order.append(self.nodes[i]["name"])
            for c in self.nodes[i].get("children", []):
                walk(c)
        walk(root)
        self.pname = {self.nodes[i]["name"]: (self.nodes[self.parent[i]]["name"] if i in self.parent else None)
                      for i in range(len(self.nodes))}

    def fk(self, local: dict, pelvis_pos=None):
        """Мировые (оси модели) повороты и положения костей. local — {кость: quat}, недостающие — покой."""
        W, P = {}, {}
        for name in self.order:
            par = self.pname[name]
            q = local.get(name, self.R[name])
            t = pelvis_pos if (name == "pelvis" and pelvis_pos is not None) else self.T[name]
            if par is None or par not in W:
                # над root — Armature без поворота
                W[name] = q
                P[name] = t.copy()
            else:
                W[name] = qmul(W[par], q)
                P[name] = P[par] + qrot(W[par], t * self.S[par])
        return W, P


def write_anim_glb(out: Path, rig: Rig, clips: dict, fps: int = 30):
    """clips: {имя: {"t": [..], "rot": {кость: [[x,y,z,w], ..]}, "pelvis": [[x,y,z], ..]}} → GLB с узлами скелета и клипами."""
    nodes = []
    for n in rig.nodes:
        m = {k: n[k] for k in ("name", "translation", "rotation", "scale", "children") if k in n}
        nodes.append(m)
    keep = set(rig.order) | {"Armature"}
    # узлы без мешей/скинов: оставляем всё (дети Armature, которые не кости, — пустые узлы)
    j = {"asset": {"version": "2.0", "generator": "vvf gltf_anim.py"}, "scene": 0,
         "scenes": [{"nodes": [rig.idx["Armature"]]}], "nodes": nodes, "animations": [], "accessors": [],
         "bufferViews": [], "buffers": []}
    blob = bytearray()

    def add(arr: np.ndarray, typ: str, minmax=False):
        arr = np.ascontiguousarray(arr, np.float32)
        while len(blob) % 4:
            blob.append(0)
        off = len(blob)
        blob.extend(arr.tobytes())
        j["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": arr.nbytes})
        a = {"bufferView": len(j["bufferViews"]) - 1, "componentType": 5126, "count": int(arr.shape[0]), "type": typ}
        if minmax:
            a["min"] = [float(arr.min())]
            a["max"] = [float(arr.max())]
        j["accessors"].append(a)
        return len(j["accessors"]) - 1

    for name, c in clips.items():
        ti = add(np.asarray(c["t"], np.float32), "SCALAR", minmax=True)
        anim = {"name": name, "samplers": [], "channels": []}
        for bone, qs in c["rot"].items():
            oi = add(np.asarray(qs, np.float32).reshape(-1, 4), "VEC4")
            anim["samplers"].append({"input": ti, "output": oi, "interpolation": "LINEAR"})
            anim["channels"].append({"sampler": len(anim["samplers"]) - 1, "target": {"node": rig.idx[bone], "path": "rotation"}})
        if c.get("pelvis") is not None:
            oi = add(np.asarray(c["pelvis"], np.float32).reshape(-1, 3), "VEC3")
            anim["samplers"].append({"input": ti, "output": oi, "interpolation": "LINEAR"})
            anim["channels"].append({"sampler": len(anim["samplers"]) - 1, "target": {"node": rig.idx["pelvis"], "path": "translation"}})
        j["animations"].append(anim)
    while len(blob) % 4:
        blob.append(0)
    j["buffers"].append({"byteLength": len(blob)})
    js = json.dumps(j, separators=(",", ":")).encode()
    while len(js) % 4:
        js += b" "
    total = 12 + 8 + len(js) + 8 + len(blob)
    data = struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(js), 0x4E4F534A) + js \
        + struct.pack("<II", len(blob), 0x004E4942) + bytes(blob)
    Path(out).write_bytes(data)
