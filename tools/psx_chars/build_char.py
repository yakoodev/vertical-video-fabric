"""Сборка лоу-поли персонажа PS1 из базового тела Quaternius (CC0) в Блендере 4.5.

    blender -b --factory-startup -P tools/psx_chars/build_char.py -- --char vanya --work DIR build
    blender -b --factory-startup -P tools/psx_chars/build_char.py -- --char vanya --work DIR export --out X.glb

build:
  1. Тело Superhero_* со скелетом UE-манекена (кости и повороты в покое — как у клипов UAL1/UAL2 движка).
  2. Пропорции: каждая кость — линейное отображение «вдоль кости × длина, поперёк × толщина» вокруг своей головы;
     суставы переезжают по иерархии, вершины — смешением по весам (LBS из старого покоя в новый). Повороты костей
     в покое не меняются — клипы библиотеки ложатся без пересчёта.
  3. Лицо: детское (короче низ лица, плоский нос, уже челюсть) или иссохшее (впалые щёки, глубокие глазницы).
  4. Одежда — само тело: сглаживание мышц под тканью (Таубин) и раздутие по нормали по областям.
  5. Прореживание до бюджета, причёска (шапка из скальпа низкополигональной головы с прядями-зубцами или
     прореженная Hair_Long), капюшон/воротник/лохмотья — отдельные объекты на расстоянии от тела.
  6. Развёртка в страницу 384×256: тело 256×256 слева, лицо (фронтальная проекция) 128×128 справа сверху,
     волосы/лохмотья 128×128 справа снизу; запечка AO в ту же страницу; данные для рисования — DIR/<char>_mesh.npz.
export: материалы с нарисованной страницей (paint.py), ближайший фильтр, экспорт GLB со скелетом.
"""
from __future__ import annotations

import math
import os
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import chars as C  # noqa: E402

PAGE_W, PAGE_H = 384, 256
BODY_U = 256 / 384  # тело — левые 256 px страницы


def argv():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    out = {"stage": None}
    i = 0
    while i < len(a):
        if a[i].startswith("--"):
            out[a[i][2:]] = a[i + 1]
            i += 2
        else:
            out["stage"] = a[i]
            i += 1
    return out


def smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3 - 2 * t)


# --------------------------------------------------------------------------- база

def import_base(cfg):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=os.path.join(C.PACK, C.BASES[cfg["base"]]), bone_heuristic='BLENDER')
    arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
    body = max((o for o in bpy.data.objects if o.type == 'MESH'), key=lambda o: len(o.data.vertices))
    for o in list(bpy.data.objects):
        if o.type == 'MESH' and o is not body:
            bpy.data.objects.remove(o, do_unlink=True)
    body.name = "Body"
    body.data.name = "Body"
    assert arm.matrix_world == Matrix.Identity(4), "ожидаю армутуру без трансформа"
    # Тело — в мировых координатах без собственного трансформа (проще считать).
    mw = body.matrix_world.copy()
    if mw != Matrix.Identity(4):
        body.data.transform(body.matrix_parent_inverse @ body.matrix_basis)
        body.matrix_basis = Matrix.Identity(4)
        body.matrix_parent_inverse = Matrix.Identity(4)
    return arm, body


def fill_head_holes(body, z_min):
    """Глазницы без глаз (глаза рисуем) — дыры в голове заделать."""
    bm = bmesh.new()
    bm.from_mesh(body.data)
    # Швы развёртки базы — разрезанные вершины: сварить, иначе раздутие и сглаживание раскрывают щели.
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=2e-5)
    edges = [e for e in bm.edges if e.is_boundary and min(v.co.z for v in e.verts) > z_min]
    n = len(edges)
    if edges:
        bmesh.ops.holes_fill(bm, edges=edges, sides=0)
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 4])
    bm.to_mesh(body.data)
    bm.free()
    return n


def mesh_arrays(obj, bone_names):
    me = obj.data
    n = len(me.vertices)
    P = np.empty(n * 3)
    me.vertices.foreach_get("co", P)
    P = P.reshape(n, 3)
    W = np.zeros((n, len(bone_names)))
    gidx = {g.index: bone_names.index(g.name) for g in obj.vertex_groups if g.name in bone_names}
    for v in me.vertices:
        for g in v.groups:
            j = gidx.get(g.group)
            if j is not None:
                W[v.index, j] += g.weight
    s = W.sum(1, keepdims=True)
    W = np.where(s > 1e-8, W / np.maximum(s, 1e-8), 0)
    E = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", E)
    return P, W, E.reshape(-1, 2)


def set_positions(obj, P):
    obj.data.vertices.foreach_set("co", P.astype(np.float64).ravel())
    obj.data.update()


def vertex_normals(obj):
    me = obj.data
    me.update()
    N = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("normal", N)
    return N.reshape(-1, 3)


def group_weights(W, bone_names):
    """(n, len(GROUPS)) веса групп костей по C.GROUPS; пальцы — в кисть."""
    keys = list(C.GROUPS)
    G = np.zeros((W.shape[0], len(keys)))
    for j, b in enumerate(bone_names):
        k = None
        for gi, g in enumerate(keys):
            if b in C.GROUPS[g]:
                k = gi
        if k is None and b.split("_")[0] in C.FINGERS:
            k = keys.index("hand")
        if k is not None:
            G[:, k] += W[:, j]
    return keys, G


# --------------------------------------------------------------------------- пропорции

class Reshape:
    def __init__(self, arm, cfg):
        self.names = [b.name for b in arm.data.bones]
        self.parent = {b.name: (b.parent.name if b.parent else None) for b in arm.data.bones}
        self.h = {b.name: np.array(b.head_local) for b in arm.data.bones}
        self.t = {b.name: np.array(b.tail_local) for b in arm.data.bones}
        self.L = {}
        for b in self.names:
            a = self.t[b] - self.h[b]
            a = a / max(1e-9, np.linalg.norm(a))
            if b == "Head":
                hs = cfg["head"]
                sl, st = (hs, hs) if not isinstance(hs, (tuple, list)) else hs
            else:
                sl, st = cfg["bones"].get(b, (1.0, 1.0))
            self.L[b] = st * np.eye(3) + (sl - st) * np.outer(a, a)
        self.h2, self.t2 = {}, {}
        for b in self.names:  # bones идут от родителя к детям
            p = self.parent[b]
            self.h2[b] = self.h[b].copy() if p is None else self.h2[p] + self.L[p] @ (self.h[b] - self.h[p])
            self.t2[b] = self.h2[b] + self.L[b] @ (self.t[b] - self.h[b])

    def point(self, b, x):
        return self.h2[b] + (np.asarray(x) - self.h[b]) @ self.L[b].T

    def deform(self, P, W):
        out = np.zeros_like(P)
        for j, b in enumerate(self.names):
            w = W[:, j]
            if not np.any(w > 0):
                continue
            out += w[:, None] * (self.h2[b] + (P - self.h[b]) @ self.L[b].T)
        none = W.sum(1) < 1e-6
        out[none] = P[none]
        return out

    def apply_bones(self, arm):
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode='EDIT')
        eb = arm.data.edit_bones
        for b in eb:
            b.use_connect = False
        for b in self.names:
            e = eb[b]
            roll = e.roll
            e.head = Vector(self.h2[b])
            e.tail = Vector(self.t2[b])
            e.roll = roll
        bpy.ops.object.mode_set(mode='OBJECT')


def landmarks(cfg, R: Reshape):
    lm = dict(C.LANDMARKS[cfg["base"]])
    ex, ey, ez = lm["eye"]
    pts = {"eye_l": (ex, ey, ez), "eye_r": (-ex, ey, ez), "brow": (0, ey, lm["brow_z"]), "nose": (0, lm["nose_y"], lm["nose_z"]),
           "mouth": (0, lm["face_y"], lm["mouth_z"]), "chin": (0, lm["face_y"] + 0.02, lm["chin_z"]), "top": (0, 0.01, lm["top_z"]),
           "eye_w": (ex + lm["eye_w"], ey, ez + lm["eye_h"])}
    out = {k: R.point("Head", v) for k, v in pts.items()}
    return out


def face_mods(P, wh, lm, kid=0.0, gaunt=0.0):
    """Детское / иссохшее лицо: правка вершин головы (вес головы wh) от ориентиров lm (уже после пропорций)."""
    if kid <= 0 and gaunt <= 0:
        return P
    P = P.copy()
    eye_z = lm["eye_l"][2]
    eye_y = lm["eye_l"][1]
    hs = lm["top"][2] - lm["chin"][2]  # высота головы
    x, y, z = P[:, 0], P[:, 1], P[:, 2]
    front = np.clip((eye_y + 0.18 * hs - y) / (0.2 * hs), 0, 1) * wh
    below = z < eye_z
    if kid > 0:
        # Низ лица короче (детское лицо — глаза ниже середины головы), челюсть уже, нос плоский, лоб выше.
        k = 0.2 * kid * front
        z2 = np.where(below, eye_z + (z - eye_z) * (1 - k), z)
        mz = lm["mouth"][2]
        x2 = x * np.where(z < mz + 0.02 * hs, 1 - 0.1 * kid * front, 1.0)
        nose = np.exp(-(x / (0.09 * hs)) ** 2) * smoothstep(lm["chin"][2], lm["nose"][2], z) * (1 - smoothstep(eye_z - 0.05 * hs, eye_z + 0.04 * hs, z))
        face_y = lm["mouth"][1]
        y2 = y + np.maximum(0, face_y - y) * 0.85 * kid * nose * front
        # Щёки круглее: вперёд-вбок под глазами.
        cheek = np.exp(-((np.abs(x) - 0.2 * hs) / (0.12 * hs)) ** 2) * np.exp(-((z - (eye_z - 0.2 * hs)) / (0.14 * hs)) ** 2) * front
        y2 = y2 - 0.035 * hs * kid * cheek
        P[:, 0], P[:, 1], P[:, 2] = x2, y2, z2
    if gaunt > 0:
        x, y, z = P[:, 0], P[:, 1], P[:, 2]
        cheek = np.exp(-((np.abs(x) - 0.2 * hs) / (0.1 * hs)) ** 2) * np.exp(-((z - (eye_z - 0.24 * hs)) / (0.12 * hs)) ** 2) * front
        sock = np.exp(-((np.abs(x) - abs(lm["eye_l"][0])) / (0.09 * hs)) ** 2) * np.exp(-((z - eye_z) / (0.07 * hs)) ** 2) * front
        P[:, 1] = y + (0.05 * hs * cheek + 0.03 * hs * sock) * gaunt
        # Нижняя часть лица длиннее, подбородок острый.
        P[:, 2] = np.where(below, eye_z + (z - eye_z) * (1 + 0.12 * gaunt * front), z)
        P[:, 0] = x * np.where(z < lm["mouth"][2], 1 - 0.18 * gaunt * front, 1.0)
    return P


def base_mods(P, W, bone_names, lm0):
    """Правки базы до пропорций: уши прижать (после прореживания торчат «эльфийскими» углами)."""
    wh = W[:, bone_names.index("Head")]
    ey = lm0["eye"][1]
    x, y, z = P[:, 0], P[:, 1], P[:, 2]
    ear = (wh > 0.4) & (np.abs(x) > 0.07) & (z > lm0["nose_z"] - 0.02) & (z < lm0["brow_z"] + 0.015) & (y > ey + 0.03) & (y < ey + 0.14)
    P = P.copy()
    ax = np.abs(x[ear])
    P[ear, 0] = np.sign(x[ear]) * (0.07 + (ax - 0.07) * 0.35)
    return P


def laplace(P, E, mask, iters, lam=0.5):
    n = len(P)
    deg = np.maximum(np.bincount(E.ravel(), minlength=n).astype(float), 1)
    for _ in range(iters):
        acc = np.zeros_like(P)
        np.add.at(acc, E[:, 0], P[E[:, 1]])
        np.add.at(acc, E[:, 1], P[E[:, 0]])
        P = P + (lam * mask)[:, None] * (acc / deg[:, None] - P)
    return P


def taubin(P, E, mask, iters, lam=0.55, mu=-0.58):
    if iters <= 0:
        return P
    n = len(P)
    deg = np.bincount(E.ravel(), minlength=n).astype(float)
    deg = np.maximum(deg, 1)
    for _ in range(iters):
        for f in (lam, mu):
            acc = np.zeros_like(P)
            np.add.at(acc, E[:, 0], P[E[:, 1]])
            np.add.at(acc, E[:, 1], P[E[:, 0]])
            P = P + (f * mask)[:, None] * (acc / deg[:, None] - P)
    return P


# --------------------------------------------------------------------------- объекты

def new_object(name, verts, faces, arm, weights: dict[str, np.ndarray], mat_name):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in verts], [], [tuple(f) for f in faces])
    me.update()
    obj = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(obj)
    obj.parent = arm
    for bname, w in weights.items():
        g = obj.vertex_groups.new(name=bname)
        for i, wi in enumerate(w):
            if wi > 1e-4:
                g.add([i], float(wi), 'REPLACE')
    mod = obj.modifiers.new("Armature", 'ARMATURE')
    mod.object = arm
    obj.data.materials.append(bpy.data.materials.get(mat_name) or bpy.data.materials.new(mat_name))
    for p in obj.data.polygons:
        p.use_smooth = True
    return obj


def decimate(obj, target_tris, symmetry=True, keep: np.ndarray | None = None, keep_factor=1.0):
    """Прореживание (collapse) до бюджета. keep — вес 0..1 на вершину: где 1, там сетка гуще (лицо — меньше
    «плывёт» аффинная текстура PS1 на крупных треугольниках)."""
    me = obj.data
    me.calc_loop_triangles()
    cur = len(me.loop_triangles)
    if cur <= target_tris:
        return cur
    bpy.context.view_layer.objects.active = obj
    for o in bpy.context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    mod = obj.modifiers.new("dec", 'DECIMATE')
    mod.ratio = target_tris / cur
    mod.use_symmetry = symmetry
    mod.symmetry_axis = 'X'
    mod.use_collapse_triangulate = True
    if keep is not None:
        g = obj.vertex_groups.get("_keep") or obj.vertex_groups.new(name="_keep")
        # Вес группы — «сколько можно прореживать»: 1 — как всё, keep_factor (0..1) — лицо; 0 заперло бы совсем.
        for i, w in enumerate(1.0 - np.clip(keep, 0, 1) * (1 - keep_factor)):
            g.add([i], float(w), 'REPLACE')
        mod.vertex_group = "_keep"
        mod.vertex_group_factor = 1.0
    bpy.ops.object.modifier_move_to_index(modifier="dec", index=0)
    bpy.ops.object.modifier_apply(modifier="dec")
    if obj.vertex_groups.get("_keep"):
        obj.vertex_groups.remove(obj.vertex_groups["_keep"])
    me.calc_loop_triangles()
    return len(me.loop_triangles)


def triangulate(obj):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bm.to_mesh(obj.data)
    bm.free()
    for p in obj.data.polygons:
        p.use_smooth = True


def weights_of(obj, bone_names):
    _, W, _ = mesh_arrays(obj, bone_names)
    return W


def hair_cap(body, arm, cfg, lm, bone_names):
    """Шапка волос из скальпа низкополигональной головы: отступ по нормали + «пряди» шумом + зубцы чёлки."""
    hc = cfg["hair"]
    P, W, _ = mesh_arrays(body, bone_names)
    N = vertex_normals(body)
    wh = W[:, bone_names.index("Head")] + W[:, bone_names.index("neck_01")] * 0.5
    eye_z = lm["eye_l"][2]
    hs = lm["top"][2] - lm["chin"][2]
    c = np.array([0.0, lm["eye_l"][1] + 0.42 * hs, eye_z + 0.05 * hs])  # центр черепа

    def zline(p):
        d = p - c
        f = -d[..., 1] / np.maximum(1e-6, np.linalg.norm(d[..., :2], axis=-1))  # 1 — лицо, −1 — затылок
        side = 1 - np.abs(f)
        line = np.where(f > 0, hc["side"] + (hc["front"] - hc["side"]) * smoothstep(0.25, 0.85, f),
                        hc["side"] + (hc["back"] - hc["side"]) * smoothstep(0.0, 0.8, -f))
        # Висок/бакенбард: у уха линия чуть ниже.
        line = line - 0.12 * np.exp(-((f - 0.25) / 0.18) ** 2) * side
        return eye_z + line * hs

    me = body.data
    keep = []
    for poly in me.polygons:
        vs = list(poly.vertices)
        cpos = P[vs].mean(0)
        if wh[vs].min() < 0.45:
            continue
        if cpos[2] > zline(cpos):
            keep.append(vs)
    used = sorted({v for f in keep for v in f})
    remap = {v: i for i, v in enumerate(used)}
    V = P[used].copy()
    NN = N[used].copy()
    F = [[remap[v] for v in f] for f in keep]
    Wsub = W[used]
    # Подразбиение (середины рёбер) — гуще силуэт под «пряди».
    for _ in range(hc.get("subdiv", 0)):
        V, NN, Wsub, F = subdivide(V, NN, Wsub, F)
    # Отступ: толщина растёт от линии роста волос к макушке; «пряди» — шум по углу вокруг макушки.
    up = smoothstep(0.0, 0.35 * hs, V[:, 2] - zline(V))
    d = V - c
    ang = np.arctan2(d[:, 0], -d[:, 1])
    elev = d[:, 2] / max(1e-6, hs)
    clump = 0.5 + 0.5 * np.sin(ang * 9 + 3 * elev) * np.cos(ang * 5 - 4 * elev + 1.3)
    off = 0.005 + hc["thick"] * (0.35 + 0.65 * up) + hc["clump"] * clump * up
    V = V + NN * off[:, None]
    # Зубцы по краю: спереди (чёлка) и сзади.
    if hc.get("spikes"):
        V, Wsub, F = add_spikes(V, NN, Wsub, F, c, hc["spikes"], hs)
    weights = {b: Wsub[:, j] for j, b in enumerate(bone_names) if Wsub[:, j].max() > 1e-4}
    obj = new_object("Hair", V, F, arm, weights, "Hair")
    return obj


def subdivide(V, N, W, F):
    V, N, W = list(V), list(N), list(W)
    mid = {}

    def m(a, b):
        k = (min(a, b), max(a, b))
        if k not in mid:
            mid[k] = len(V)
            V.append((V[a] + V[b]) / 2)
            n = N[a] + N[b]
            N.append(n / max(1e-9, np.linalg.norm(n)))
            W.append((W[a] + W[b]) / 2)
        return mid[k]
    out = []
    for f in F:
        if len(f) == 3:
            a, b, c = f
            ab, bc, ca = m(a, b), m(b, c), m(c, a)
            out += [[a, ab, ca], [ab, b, bc], [ca, bc, c], [ab, bc, ca]]
        else:
            # n-угольник → веер треугольников, потом делим
            for i in range(1, len(f) - 1):
                a, b, c = f[0], f[i], f[i + 1]
                ab, bc, ca = m(a, b), m(b, c), m(c, a)
                out += [[a, ab, ca], [ab, b, bc], [ca, bc, c], [ab, bc, ca]]
    return np.array(V), np.array(N), np.array(W), out


def add_spikes(V, N, W, F, c, spikes, hs):
    """Граничные рёбра шапки → треугольник-прядь вниз (чёлка спереди, вихры сзади)."""
    from collections import Counter
    cnt = Counter()
    for f in F:
        for i in range(len(f)):
            a, b = f[i], f[(i + 1) % len(f)]
            cnt[(min(a, b), max(a, b))] += 1
    # Ориентация граничного ребра — как в грани (нормаль наружу).
    V, W = list(V), list(W)
    F = list(F)
    for f in list(F):
        for i in range(len(f)):
            a, b = f[i], f[(i + 1) % len(f)]
            if cnt[(min(a, b), max(a, b))] != 1:
                continue
            pa, pb = np.asarray(V[a]), np.asarray(V[b])
            mid = (pa + pb) / 2
            d = mid - c
            front = -d[1] / max(1e-6, np.linalg.norm(d[:2]))
            if front > 0.35:
                ln = spikes.get("front", 0)
            elif front < -0.5:
                ln = spikes.get("back", 0)
            else:
                ln = spikes.get("side", 0) if "side" in spikes else 0
            if ln <= 0:
                continue
            # Разная длина зубцов — детерминированно по положению.
            k = 0.55 + 0.45 * abs(math.sin(mid[0] * 211 + mid[2] * 97))
            n = (np.asarray(N[a]) + np.asarray(N[b]))
            n = n / max(1e-9, np.linalg.norm(n))
            down = np.array([0, 0, -1.0]) - n * n[2]
            down /= max(1e-9, np.linalg.norm(down))
            tip = mid + down * ln * k + n * 0.004
            V.append(tip)
            W.append((np.asarray(W[a]) + np.asarray(W[b])) / 2)
            F.append([b, a, len(V) - 1])
    return np.array(V), np.array(W), F


def shell_pad(body, arm, pick, offset, name, mat, bone_names):
    """Накладка из граней тела (pick по центру грани): верх — отступ offset(p, край) по нормали, по краю — стенка
    до тела. Веса — как у тела под ней (двигается вместе)."""
    P, W, _ = mesh_arrays(body, bone_names)
    N = vertex_normals(body)
    faces = [list(p.vertices) for p in body.data.polygons if pick(np.array(p.center))]
    if not faces:
        return None
    from collections import Counter
    cnt = Counter()
    for f in faces:
        for i in range(len(f)):
            a, b = f[i], f[(i + 1) % len(f)]
            cnt[(min(a, b), max(a, b))] += 1
    bverts = {v for (a, b), c in cnt.items() if c == 1 for v in (a, b)}
    used = sorted({v for f in faces for v in f})
    remap = {v: i for i, v in enumerate(used)}
    n = len(used)
    top = np.array([P[v] + N[v] * offset(P[v], 1.0 if v in bverts else 0.0) for v in used])
    bot = np.array([P[v] + N[v] * 0.002 for v in used])
    V = np.vstack([top, bot])
    F = [[remap[v] for v in f] for f in faces]
    for f in faces:
        for i in range(len(f)):
            a, b = f[i], f[(i + 1) % len(f)]
            if cnt[(min(a, b), max(a, b))] == 1:
                ra, rb = remap[a], remap[b]
                F.append([ra, ra + n, rb + n, rb])
    Wu = np.vstack([W[used], W[used]])
    weights = {b: Wu[:, j] for j, b in enumerate(bone_names) if Wu[:, j].max() > 1e-4}
    return new_object(name, V, F, arm, weights, mat)


def surface_bvh(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    return BVHTree.FromObject(obj, dg)


def ring_points(bvh, center, z, radius_out, a0, a1, n):
    """Точки поверхности тела по кругу на высоте z: луч снаружи к оси (угол 0 — затылок, +y)."""
    out = []
    for i in range(n):
        a = a0 + (a1 - a0) * i / (n - 1)
        d = np.array([math.sin(a), math.cos(a), 0.0])
        o = np.array([center[0], center[1], z]) + d * radius_out
        hit = bvh.ray_cast(Vector(o), Vector(-d), radius_out * 1.5)
        if hit[0] is None:
            out.append((np.array([center[0], center[1], z]) + d * 0.05, d))
        else:
            out.append((np.array(hit[0]), d))
    return out


def tube_along(pts, r_out, r_up, rad, segs=5, closed=False):
    """Трубка вдоль ломаной pts [(точка, наружу)]: сечение-эллипс (rad по наружу/вверх)."""
    V, F = [], []
    for p, d in pts:
        for s in range(segs):
            a = 2 * math.pi * s / segs
            V.append(p + d * (r_out + rad[0] * math.cos(a)) + np.array([0, 0, r_up + rad[1] * math.sin(a)]))
    n = len(pts)
    for i in range(n - 1 + (1 if closed else 0)):
        for s in range(segs):
            a = i * segs + s
            b = i * segs + (s + 1) % segs
            c2 = ((i + 1) % n) * segs + (s + 1) % segs
            d2 = ((i + 1) % n) * segs + s
            F += [[a, b, c2], [a, c2, d2]]
    if not closed:  # торцы
        F += [[0, s, s + 1] for s in range(1, segs - 1)]
        base = (n - 1) * segs
        F += [[base, base + s + 1, base + s] for s in range(1, segs - 1)]
    return np.array(V), F


def strip_band(pts, h0, h1, flare, rows=2):
    """Стоячий воротник: лента над точками поверхности, от h0 до h1 по высоте, отступ растёт к верху (flare)."""
    V, F = [], []
    for p, d in pts:
        for r in range(rows + 1):
            k = r / rows
            V.append(p + d * (0.008 + flare * k) + np.array([0, 0, h0 + (h1 - h0) * k]))
    n = len(pts)
    for i in range(n - 1):
        for r in range(rows):
            a = i * (rows + 1) + r
            b = (i + 1) * (rows + 1) + r
            F += [[a, b, b + 1], [a, b + 1, a + 1]]
    return np.array(V), F


def extras(cfg, body, arm, R: Reshape, bone_names):
    bvh = surface_bvh(body)
    objs = []
    neck = R.h2["neck_01"]
    sp3 = R.h2["spine_03"]
    W1 = lambda n, **kw: {k: np.full(n, v) for k, v in kw.items()}  # noqa: E731
    for ex in cfg["extras"]:
        if ex == "hood":
            # Капюшон лежит на спине: «подушка» из граней верха спины за шеей, отступ с горбом посередине,
            # край опущен стенкой к телу (замкнутый объём — без щели и без изнанки).
            sx = abs(R.t2["clavicle_l"][0])
            span = R.h2["neck_01"][2] - R.h2["spine_02"][2]

            def pick(c):
                return c[1] > neck[1] + 0.01 and neck[2] - 0.75 * span < c[2] < neck[2] + 0.02 and abs(c[0]) < 0.6 * sx

            def offset(p, edge):
                u = 1 - min(1, abs(p[0]) / (0.6 * sx))
                v = 1 - min(1, abs(p[2] - (neck[2] - 0.3 * span)) / (0.5 * span))
                return 0.012 + 0.028 * (u * v) ** 0.6 * (1 - edge)
            o = shell_pad(body, arm, pick, offset, "Hood", "Cloth", bone_names)
            if o:
                objs.append(o)
        elif ex in ("collar", "collar_coat"):
            # Воротник — «валик» из граней тела вокруг основания шеи (свет и вес как у тела), спереди разрез.
            coat = ex == "collar_coat"
            span = R.h2["neck_01"][2] - R.h2["spine_02"][2]
            gap = (0.55 if coat else 0.3) * abs(R.h2["neck_01"][2] - R.h2["Head"][2] + 1e-6) + (0.025 if coat else 0.012)

            def pick(c, coat=coat, span=span, gap=gap):
                dz = c[2] - neck[2]
                r = math.hypot(c[0] - neck[0], c[1] - neck[1])
                if not (-0.3 * span < dz < 0.12 * span) or r > 0.55 * span + 0.04:
                    return False
                return not (c[1] < neck[1] - 0.01 and abs(c[0]) < gap)

            def offset(p, edge, coat=coat, span=span):
                up = min(1.0, max(0.0, (p[2] - (neck[2] - 0.3 * span)) / (0.42 * span)))
                return 0.008 + (0.02 if coat else 0.012) * up * (1 - 0.6 * edge)
            o = shell_pad(body, arm, pick, offset, "Collar", "Cloth", bone_names)
            if o:
                objs.append(o)
        elif ex == "rags":
            objs.append(rags(bvh, arm, R))
    return objs


def rags(bvh, arm, R: Reshape):
    """Лохмотья: полосы ткани с острыми рваными концами — с предплечий, плеч и с пояса до голеней."""
    V, F, WS = [], [], []
    names = []

    def strip(top, down, side, width, length, wts, segs=3, curl=0.0, seed=0.0):
        # Полоса: верх у поверхности (top), вниз по down, ширина по side; конец — зубец.
        base = len(V)
        for s in range(segs + 1):
            k = s / segs
            w = width * (1 - 0.35 * k)
            sway = curl * k * k
            c = top + down * length * k + np.cross(side, down) * sway
            V.append(c - side * w / 2)
            V.append(c + side * w / 2)
            WS.append(wts(k))
            WS.append(wts(k))
        tipk = 1 + 0.25 + 0.2 * abs(math.sin(seed * 7.3))
        V.append(top + down * length * tipk + side * width * 0.15 * math.sin(seed * 3.1))
        WS.append(wts(1.0))
        for s in range(segs):
            a = base + 2 * s
            F.append([a, a + 1, a + 3])
            F.append([a, a + 3, a + 2])
        F.append([base + 2 * segs, base + 2 * segs + 1, len(V) - 1])

    def wd(**kw):
        return lambda k: {b: (f(k) if callable(f) else f) for b, f in kw.items()}

    # Рукава в клочьях: полосы по окружности руки тянутся вдоль кости к кисти и чуть отходят от неё —
    # в любой позе висят «по руке», а не торчат поперёк.
    for s in "lr":
        for bone, child, ks, lens in ((f"upperarm_{s}", f"lowerarm_{s}", (0.15, 0.55), (0.14, 0.22)),
                                      (f"lowerarm_{s}", f"hand_{s}", (0.1, 0.45), (0.16, 0.3))):
            h, t = R.h2[bone], R.h2[child]
            ax = (t - h) / np.linalg.norm(t - h)
            ref = np.array([0, 0, 1.0])
            u = np.cross(ax, ref)
            u /= np.linalg.norm(u)
            v = np.cross(u, ax)
            for i, ang in enumerate(np.linspace(0, 2 * math.pi, 6, endpoint=False)):
                k = ks[i % 2]
                radial = u * math.cos(ang + i * 0.3) + v * math.sin(ang + i * 0.3)
                p = h + (t - h) * k
                hit = bvh.ray_cast(Vector(p + radial * 0.2), Vector(-radial), 0.3)
                top = np.array(hit[0]) + radial * 0.005 if hit[0] else p + radial * 0.02
                down = ax + radial * 0.22
                down /= np.linalg.norm(down)
                side = np.cross(radial, ax)
                ln = lens[0] + (lens[1] - lens[0]) * abs(math.sin(i * 2.3 + (1 if s == "l" else 2)))
                strip(top, down, side, 0.04 + 0.015 * (i % 2), ln, wd(**{bone: lambda k_: 1 - 0.5 * k_, child: lambda k_: 0.5 * k_}),
                      seed=i + (0 if s == "l" else 9) + (0 if bone.startswith("upper") else 30))
    # Пояс → до голеней: полосы вокруг бёдер, каждая на своей ноге (чтобы шаг не рвал ткань).
    pel = R.h2["pelvis"]
    knee = R.h2["calf_l"][2]
    z0 = pel[2] + 0.02
    for s, sgn in (("l", 1), ("r", -1)):
        thigh = R.h2[f"thigh_{s}"]
        for i in range(7):
            a = sgn * (0.35 + 2.4 * i / 6)  # от переда-бока к заду, мимо середины
            d = np.array([math.sin(a), math.cos(a), 0.0])
            o = np.array([thigh[0] * 0.6, pel[1], z0]) + d * 0.4
            hit = bvh.ray_cast(Vector(o), Vector(-d), 0.6)
            top = np.array(hit[0]) + d * 0.006 if hit[0] else o - d * 0.3
            side = np.cross(np.array([0, 0, 1.0]), d)
            ln = (z0 - knee) * (0.85 + 0.35 * abs(math.sin(i * 1.7 + sgn)))
            down = np.array([0, 0, -1.0]) + d * 0.08
            down /= np.linalg.norm(down)
            strip(top, down, side, 0.07, ln, wd(pelvis=lambda k: 1 - min(1, k * 1.6), **{f"thigh_{s}": lambda k: min(1, k * 1.6)}),
                  segs=4, seed=40 + i * sgn)
    # Плечи: рваная накидка спереди и сзади.
    sp = R.h2["spine_03"]
    for i in range(8):
        a = -2.6 + 5.2 * i / 7
        d = np.array([math.sin(a), math.cos(a), 0.0])
        o = np.array([sp[0], sp[1], sp[2] + 0.06]) + d * 0.5
        hit = bvh.ray_cast(Vector(o), Vector(-d), 0.7)
        if not hit[0]:
            continue
        top = np.array(hit[0]) + d * 0.008
        side = np.cross(np.array([0, 0, 1.0]), d)
        strip(top, np.array([0, 0, -1.0]) + d * 0.15, side, 0.08, 0.2 + 0.1 * abs(math.sin(i * 2.1)), wd(spine_03=1.0), seed=60 + i)
    V = np.array(V)
    names = sorted({b for w in WS for b in w})
    weights = {b: np.array([w.get(b, 0.0) for w in WS]) for b in names}
    return new_object("Rags", V, F, arm, weights, "Rags")


def mesh_hair(cfg, arm, R: Reshape, bone_names, body):
    """Причёска Quaternius (CC0) на тех же костях: деформация как у тела, прореживание, отступ от головы."""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=os.path.join(C.PACK, cfg["hair"]["file"]), bone_heuristic='BLENDER')
    new = set(bpy.data.objects) - before
    hair = max((o for o in new if o.type == 'MESH'), key=lambda o: len(o.data.vertices))
    hair.data.transform(hair.matrix_world)
    hair.parent = None
    hair.matrix_world = Matrix.Identity(4)
    for o in new:
        if o is not hair:
            bpy.data.objects.remove(o, do_unlink=True)
    hair.name = "Hair"
    hair.data.name = "Hair"
    P, W, _ = mesh_arrays(hair, bone_names)
    set_positions(hair, R.deform(P, W))
    hair.parent = arm
    for m in list(hair.modifiers):
        hair.modifiers.remove(m)
    mod = hair.modifiers.new("Armature", 'ARMATURE')
    mod.object = arm
    hair.data.materials.clear()
    hair.data.materials.append(bpy.data.materials.get("Hair") or bpy.data.materials.new("Hair"))
    return hair


def push_out_of(obj, body, margin):
    """Вершины obj, оказавшиеся ближе margin к телу (или внутри), — наружу по нормали тела."""
    bvh = surface_bvh(body)
    me = obj.data
    moved = 0
    for v in me.vertices:
        loc, nrm, _, dist = bvh.find_nearest(v.co)
        if loc is None:
            continue
        d = v.co - loc
        inside = d.dot(nrm) < 0
        if inside or dist < margin:
            v.co = loc + nrm * margin
            moved += 1
    me.update()
    return moved


# --------------------------------------------------------------------------- развёртка и AO

def uv_layout(body, others, second, lm):
    """Тело и прочее — смарт-проекция + упаковка в 256×256 слева; лицо — фронтальная проекция в правый верх;
    second (волосы или лохмотья) — в правый низ."""
    for o in bpy.data.objects:
        o.select_set(False)
    group1 = [body] + [o for o in others if o is not second]
    for o in [body] + others:
        if not o.data.uv_layers:
            o.data.uv_layers.new(name="UV")
    # Лицо: грани головы, смотрящие вперёд.
    me = body.data
    bone_names = [b.name for b in body.parent.data.bones]
    _, W, _ = mesh_arrays(body, bone_names)
    wh = W[:, bone_names.index("Head")]
    hs = lm["top"][2] - lm["chin"][2]
    face = set()
    for p in me.polygons:
        vs = list(p.vertices)
        c = np.array(p.center)
        if wh[vs].min() > 0.55 and p.normal.y < -0.28 and c[2] > lm["chin"][2] - 0.04 * hs and c[2] < lm["top"][2] - 0.18 * hs:
            face.add(p.index)
    # 1) группа 1: всё, кроме лица.
    bpy.context.view_layer.objects.active = body
    for o in group1:
        o.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    for o in group1:
        bm = bmesh.from_edit_mesh(o.data)
        for f in bm.faces:
            f.select_set(not (o is body and f.index in face))
        bmesh.update_edit_mesh(o.data)
    bpy.ops.uv.smart_project(angle_limit=math.radians(60), island_margin=0.004, area_weight=0.0, correct_aspect=True,
                             scale_to_bounds=False)
    bpy.ops.uv.select_all(action='SELECT')
    bpy.ops.uv.pack_islands(rotate=True, margin=0.012)
    bpy.ops.object.mode_set(mode='OBJECT')
    for o in group1:
        uv = o.data.uv_layers.active.data
        for poly in o.data.polygons:
            if o is body and poly.index in face:
                continue
            for li in poly.loop_indices:
                u, v = uv[li].uv
                uv[li].uv = (u * BODY_U, v)
    # 2) лицо: проекция спереди (x, z) в коробку 128×128 справа сверху.
    loops = [(li, np.array(me.vertices[me.loops[li].vertex_index].co)) for p in me.polygons if p.index in face for li in p.loop_indices]
    if loops:
        X = np.array([c[0] for _, c in loops])
        Z = np.array([c[2] for _, c in loops])
        span = max(X.max() - X.min(), Z.max() - Z.min())
        pad = 3 / PAGE_W
        box = (BODY_U + pad, 0.5 + 3 / PAGE_H, 1 - pad, 1 - 3 / PAGE_H)
        su = (box[2] - box[0]) / span
        sv = (box[3] - box[1]) / span
        cx, cz = (X.max() + X.min()) / 2, (Z.max() + Z.min()) / 2
        uv = me.uv_layers.active.data
        for li, c in loops:
            uv[li].uv = ((box[0] + box[2]) / 2 + (c[0] - cx) * su, (box[1] + box[3]) / 2 + (c[2] - cz) * sv)
    # 3) второе: своя упаковка в правый низ.
    if second is not None:
        for o in bpy.data.objects:
            o.select_set(False)
        bpy.context.view_layer.objects.active = second
        second.select_set(True)
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.uv.smart_project(angle_limit=math.radians(60), island_margin=0.006, area_weight=0.0, correct_aspect=True,
                                 scale_to_bounds=False)
        bpy.ops.uv.select_all(action='SELECT')
        bpy.ops.uv.pack_islands(rotate=True, margin=0.02)
        bpy.ops.object.mode_set(mode='OBJECT')
        uv = second.data.uv_layers.active.data
        for i in range(len(uv)):
            u, v = uv[i].uv
            uv[i].uv = (BODY_U + u * (1 - BODY_U), v * 0.5)
    return face


def bake_ao(objs, path):
    sc = bpy.context.scene
    sc.render.engine = 'CYCLES'
    sc.cycles.device = 'CPU'
    sc.cycles.samples = 48
    if not sc.world:
        sc.world = bpy.data.worlds.new("W")
    sc.world.light_settings.distance = 0.25
    img = bpy.data.images.new("AO", PAGE_W, PAGE_H, alpha=False, float_buffer=False)
    img.generated_color = (1, 1, 1, 1)
    saved = {}
    for o in objs:
        saved[o.name] = list(o.data.materials)
        m = bpy.data.materials.new("Bake_" + o.name)
        m.use_nodes = True
        n = m.node_tree.nodes.new("ShaderNodeTexImage")
        n.image = img
        m.node_tree.nodes.active = n
        o.data.materials.clear()
        o.data.materials.append(m)
    for o in bpy.data.objects:
        o.select_set(o in objs)
    bpy.context.view_layer.objects.active = objs[0]
    sc.render.bake.margin = 3
    sc.render.bake.use_clear = True
    bpy.ops.object.bake(type='AO')
    img.filepath_raw = path
    img.file_format = 'PNG'
    img.save()
    for o in objs:
        o.data.materials.clear()
        for m in saved[o.name]:
            o.data.materials.append(m)


def dump(objs, path, extra):
    bone_names = [b.name for b in objs[0].parent.data.bones]
    data = dict(extra)
    for o in objs:
        me = o.data
        me.calc_loop_triangles()
        n = len(me.vertices)
        P = np.empty(n * 3)
        me.vertices.foreach_get("co", P)
        N = vertex_normals(o)
        _, W, _ = mesh_arrays(o, bone_names)
        keys, G = group_weights(W, bone_names)
        T = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
        me.loop_triangles.foreach_get("vertices", T)
        L = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
        me.loop_triangles.foreach_get("loops", L)
        UV = np.empty(len(me.loops) * 2)
        me.uv_layers.active.data.foreach_get("uv", UV)
        UV = UV.reshape(-1, 2)
        data[f"{o.name}__P"] = P.reshape(-1, 3)
        data[f"{o.name}__N"] = N
        data[f"{o.name}__G"] = G
        data[f"{o.name}__T"] = T.reshape(-1, 3)
        data[f"{o.name}__UV"] = UV[L].reshape(-1, 3, 2)
    data["objects"] = np.array([o.name for o in objs])
    data["group_keys"] = np.array(list(C.GROUPS))
    np.savez(path, **data)


# --------------------------------------------------------------------------- стадии

def build(name, work):
    cfg = C.CHARS[name]
    arm, body = import_base(cfg)
    lm0 = C.LANDMARKS[cfg["base"]]
    holes = fill_head_holes(body, lm0["chin_z"] - 0.02)
    bone_names = [b.name for b in arm.data.bones]
    P, W, E = mesh_arrays(body, bone_names)
    P = base_mods(P, W, bone_names, lm0)
    R = Reshape(arm, cfg)
    P2 = R.deform(P, W)
    lm = landmarks(cfg, R)
    wh = W[:, bone_names.index("Head")]
    P2 = face_mods(P2, wh, lm, cfg.get("kid", 0), cfg.get("gaunt", 0))
    lmv = face_mods(np.array([lm[k] for k in lm]), np.ones(len(lm)), lm, cfg.get("kid", 0), cfg.get("gaunt", 0))
    lm = {k: lmv[i] for i, k in enumerate(lm)}
    keys, G = group_weights(W, bone_names)
    gi = {k: i for i, k in enumerate(keys)}
    sm = cfg.get("smooth", {})
    if sm.get("face"):
        # Гладкое лицо (дети): складки взрослой базы (носогубные, у рта) дают в AO «морщины».
        hsz0 = lm["top"][2] - lm["chin"][2]
        fm = (wh * np.exp(-(P2[:, 0] / (0.33 * hsz0)) ** 2) * (P2[:, 1] < lm["eye_l"][1] + 0.1 * hsz0)
              * (1 - smoothstep(lm["eye_l"][2] - 0.12 * hsz0, lm["eye_l"][2] - 0.02 * hsz0, P2[:, 2])))
        P2 = laplace(P2, E, fm, sm["face"], lam=0.4)
    if cfg.get("kid", 0) > 0:
        # Детские глаза: без надбровной дуги и глубоких глазниц взрослой базы (нарисованный глаз не уходит в тень).
        hsz0 = lm["top"][2] - lm["chin"][2]
        ex0, ez0 = abs(lm["eye_l"][0]), lm["eye_l"][2]
        em = (wh * np.exp(-((np.abs(P2[:, 0]) - ex0) / (0.16 * hsz0)) ** 2 - ((P2[:, 2] - ez0 - 0.03 * hsz0) / (0.13 * hsz0)) ** 2)
              * (P2[:, 1] < lm["eye_l"][1] + 0.08 * hsz0))
        P2 = laplace(P2, E, np.clip(em * 1.3, 0, 1), int(14 * cfg["kid"]), lam=0.5)
    torso = G[:, gi["spine"]] + G[:, gi["clav"]] + G[:, gi["pelvis"]] * 0.7
    arms = G[:, gi["uarm"]] + G[:, gi["larm"]] * 0.8
    legs = G[:, gi["thigh"]] + G[:, gi["calf"]] * 0.6
    P2 = taubin(P2, E, np.clip(torso, 0, 1), sm.get("torso", 0))
    P2 = taubin(P2, E, np.clip(arms, 0, 1), sm.get("arms", 0))
    P2 = taubin(P2, E, np.clip(legs, 0, 1), sm.get("legs", 0))
    # Пах — ровно (штаны/брюки, не анатомия).
    hip_z = R.h2["thigh_l"][2]
    leg = hip_z - R.h2["calf_l"][2]
    crotch = (np.exp(-(P2[:, 0] / (0.45 * abs(R.h2["thigh_l"][0]) + 1e-6)) ** 2) * (P2[:, 1] < R.h2["pelvis"][1] + 0.02)
              * smoothstep(hip_z - 0.45 * leg, hip_z - 0.25 * leg, P2[:, 2]) * (1 - smoothstep(hip_z + 0.02, hip_z + 0.08, P2[:, 2])))
    P2 = laplace(P2, E, crotch * (G[:, gi["pelvis"]] + G[:, gi["thigh"]]), 30)
    # Обувь: стопа без пальцев — сгладить и раздуть.
    if cfg.get("shoe"):
        ank = R.h2["foot_l"][2]
        foot = np.clip(G[:, gi["foot"]] + G[:, gi["calf"]] * (P2[:, 2] < ank + 0.02), 0, 1)
        P2 = laplace(P2, E, foot, 10)
    set_positions(body, P2)
    N = vertex_normals(body)
    inf = cfg.get("inflate", {})
    pel_z = R.h2["pelvis"][2]
    hem = cfg.get("hem", 1.0) * pel_z
    off = (inf.get("torso", 0) * (G[:, gi["spine"]] + G[:, gi["clav"]]) + inf.get("uarm", 0) * G[:, gi["uarm"]]
           + inf.get("larm", 0) * G[:, gi["larm"]] + inf.get("pelvis", 0) * G[:, gi["pelvis"]] + inf.get("calf", 0) * G[:, gi["calf"]])
    th = inf.get("thigh", 0) * G[:, gi["thigh"]]
    if cfg.get("coat"):
        th = th * (0.35 + 0.65 * smoothstep(hem - 0.03, hem + 0.05, P2[:, 2]))
    off = off + th
    if cfg.get("shoe"):
        ank = R.h2["foot_l"][2]
        off = off + cfg["shoe"] * np.clip(G[:, gi["foot"]] + G[:, gi["calf"]] * (P2[:, 2] < ank + 0.02), 0, 1)
    P2 = P2 + N * off[:, None]
    set_positions(body, P2)
    R.apply_bones(arm)
    N = vertex_normals(body)
    hsz = lm["top"][2] - lm["chin"][2]
    keep = (wh > 0.5) * (N[:, 1] < -0.15) * (P2[:, 2] > lm["chin"][2] - 0.05 * hsz) * (P2[:, 2] < lm["brow"][2] + 0.15 * hsz)
    decimate(body, cfg["tris"]["body"], keep=keep.astype(float), keep_factor=cfg.get("face_keep", 0.97))
    triangulate(body)
    _, Wd, _ = mesh_arrays(body, bone_names)
    nf = sum(1 for p in body.data.polygons if Wd[list(p.vertices), bone_names.index("Head")].min() > 0.5 and p.normal.y < -0.15
             and p.center.z > lm["chin"][2] - 0.05 * hsz and p.center.z < lm["brow"][2] + 0.15 * hsz)
    print("FACE_TRIS", nf)
    others = []
    hair = None
    if cfg.get("hair"):
        if cfg["hair"]["kind"] == "cap":
            hair = hair_cap(body, arm, cfg, lm, bone_names)
        else:
            hair = mesh_hair(cfg, arm, R, bone_names, body)
        decimate(hair, cfg["tris"]["hair"], symmetry=True)
        triangulate(hair)
        push_out_of(hair, body, 0.004 if cfg["hair"]["kind"] == "cap" else 0.006)
        others.append(hair)
    for o in extras(cfg, body, arm, R, bone_names):
        triangulate(o)
        others.append(o)
    second = hair if hair is not None else next((o for o in others if o.name == "Rags"), None)
    face = uv_layout(body, others, second, lm)
    objs = [body] + others
    ao = os.path.join(work, f"{name}_ao.png")
    bake_ao(objs, ao)
    joints = {f"J_{k}": v for k, v in R.h2.items()}
    lms = {f"LM_{k}": np.asarray(v) for k, v in lm.items()}
    dump(objs, os.path.join(work, f"{name}_mesh.npz"), {**joints, **lms, "face_polys": np.array(sorted(face)),
                                                         "hem_z": np.array(hem), "pelvis_z": np.array(pel_z)})
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(work, f"{name}.blend"))
    counts = {}
    for o in objs:
        o.data.calc_loop_triangles()
        counts[o.name] = len(o.data.loop_triangles)
    print("BUILD", name, "holes", holes, "tris", counts, "total", sum(counts.values()))


def export(name, work, out):
    cfg = C.CHARS[name]
    bpy.ops.wm.open_mainfile(filepath=os.path.join(work, f"{name}.blend"))
    tex = bpy.data.images.load(os.path.join(work, f"{name}_tex.png"))
    tex.name = f"{name}_page"
    emi_path = os.path.join(work, f"{name}_emit.png")
    emi = bpy.data.images.load(emi_path) if os.path.exists(emi_path) else None
    mats = {}
    for mname in ("Body", "Hair", "Cloth", "Rags"):
        m = bpy.data.materials.get(mname) or bpy.data.materials.new(mname)
        m.use_nodes = True
        nt = m.node_tree
        nt.nodes.clear()
        out_n = nt.nodes.new("ShaderNodeOutputMaterial")
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        img = nt.nodes.new("ShaderNodeTexImage")
        img.image = tex
        img.interpolation = 'Closest'
        nt.links.new(img.outputs["Color"], bsdf.inputs["Base Color"])
        bsdf.inputs["Roughness"].default_value = 1.0
        bsdf.inputs["Metallic"].default_value = 0.0
        if emi is not None and mname == "Body":
            e = nt.nodes.new("ShaderNodeTexImage")
            e.image = emi
            e.interpolation = 'Closest'
            nt.links.new(e.outputs["Color"], bsdf.inputs["Emission Color"])
            bsdf.inputs["Emission Strength"].default_value = 6.0
        nt.links.new(bsdf.outputs["BSDF"], out_n.inputs["Surface"])
        m.use_backface_culling = mname not in ("Rags", "Cloth", "Hair")
        m["psxTexRes"] = 0  # движок: текстура рисуется своими текселями, без огрубления texRes пресета
        mats[mname] = m
    body = bpy.data.objects["Body"]
    body.data.materials.clear()
    body.data.materials.append(mats["Body"])
    for o in bpy.data.objects:
        if o.type != 'MESH' or o is body:
            continue
        o.data.materials.clear()
        o.data.materials.append(mats["Hair" if o.name == "Hair" else ("Rags" if o.name == "Rags" else "Cloth")])
    bpy.ops.export_scene.gltf(filepath=out, export_format='GLB', export_animations=False, export_extras=True,
                              export_yup=True, export_skins=True, export_morph=False, export_image_format='AUTO',
                              export_materials='EXPORT', export_apply=False)
    print("EXPORT", out)


def main():
    a = argv()
    os.makedirs(a["work"], exist_ok=True)
    if a["stage"] == "build":
        build(a["char"], a["work"])
    elif a["stage"] == "export":
        export(a["char"], a["work"], a["out"])
    else:
        raise SystemExit("stage: build | export")


main()
