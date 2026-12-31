"""Риг ведущей: позы рук и пальцев, жесты, мимика, рот. X — её левая сторона, −Y — вперёд, Z — вверх.

Импортируется ВНУТРИ Blender после открытия ``hero_v.blend`` (читает кости и ключи лица). Числа — одобренная v5
(hero_vroid/src/rigv.py), менять только вместе с показом владельцу.
"""
import math

import bpy
from mathutils import Quaternion, Vector

arm = bpy.data.objects["Armature"]
FACE_KEYS = bpy.data.objects["Face"].data.shape_keys.key_blocks
REST = {b.name: b.bone.matrix_local.to_quaternion() for b in arm.pose.bones}
AXES = {"X": Vector((1, 0, 0)), "Y": Vector((0, 1, 0)), "Z": Vector((0, 0, 1))}
for _bone in arm.pose.bones:
    _bone.rotation_mode = "QUATERNION"
for _k in "AIUEO":
    FACE_KEYS["Fcl_MTH_" + _k].slider_max = 1.5


def quat(*ops):
    """Повороты по порядку: ``("Y", градусы)`` или ``((x, y, z), градусы)`` в осях покоя."""
    q = Quaternion()
    for axis, deg in ops:
        q = Quaternion(AXES[axis] if isinstance(axis, str) else Vector(axis), math.radians(deg)) @ q
    return q


def turn(name, q):
    arm.pose.bones[name].rotation_quaternion = REST[name].inverted() @ q @ REST[name]


def apply(pose):
    for name, q in pose.items():
        turn(name, q)


def blend(a, b, m):
    m = max(0, min(1, m))
    return {k: a[k].slerp(b[k], m) for k in a}


def hand(side, curl, thumb, spread=0):
    """Пальцы: ``curl`` — сгиб указательного…мизинца, ``thumb`` — большой (сгиб, отвод), ``spread`` — веер."""
    sg = 1 if side == "L" else -1
    pose = {}
    for finger, v, fan in zip(("Index", "Middle", "Ring", "Little"), curl, (-1, -.2, .3, 1)):
        for k, w in ((1, 1.0), (2, 1.15), (3, .8)):
            side_turn = (("Z", fan * spread * sg),) if k == 1 else ()
            pose[f"J_Bip_{side}_{finger}{k}"] = quat(("Y", v * w * sg), *side_turn)
    for k in (1, 2, 3):
        pose[f"J_Bip_{side}_Thumb{k}"] = quat(("X", thumb[0] * (1, .8, .7)[k - 1]), ("Z", thumb[1] * sg * (1, .5, .4)[k - 1]))
    return pose


def arm_pose(side, down, fwd, elbow, twist, wrist=0, eax=(0, -1, 0)):
    """Рука: опустить, вынести вперёд, согнуть локоть (вокруг ``eax``), довернуть предплечье и кисть."""
    sg = 1 if side == "L" else -1
    axis = tuple(Vector(eax) * sg)
    return {f"J_Bip_{side}_UpperArm": quat(("Y", down * sg), ("Z", -fwd * sg)),
            f"J_Bip_{side}_LowerArm": quat(("X", twist * .55), (axis, elbow)),
            f"J_Bip_{side}_Hand": quat(("X", twist * .45), ("Y", wrist * sg))}


# Жест → (рука: down, fwd, elbow, twist, wrist, ось локтя), (пальцы: curl, thumb, spread). wag качает локоть.
GESTURES = {
    "Relax": ((66, 4, 12, 0, 0, (0, 0, -1)), ((14, 18, 22, 26), (12, 6), 0)),
    "Point": ((58, 42, 134, -58, 0, (0, -1, -.12)), ((5, 80, 84, 86), (50, 35), 0)),
    "Fist": ((58, 44, 136, -40, 0, (0, -1, -.12)), ((80, 82, 84, 86), (50, 35), 0)),
    "Wave": ((58, 38, 134, -64, 0, (0, -1, -.08)), ((4, 2, 4, 8), (6, 14), 7)),
    "Peace": ((58, 40, 134, -60, 0, (0, -1, -.12)), ((2, 2, 82, 84), (52, 42), 11)),
    "Open": ((66, 34, 116, -86, -12, (0, -1, -.30)), ((8, 12, 16, 20), (8, -6), 6)),
    "Shrug": ((58, 28, 120, -96, -24, (0, -1, -.18)), ((6, 10, 14, 18), (4, -10), 8)),
}


def gesture(name, side="R", wag=0):
    (down, fwd, elbow, twist, wrist, eax), (curl, thumb, spread) = GESTURES[name]
    pose = arm_pose(side, down, fwd, elbow + (0 if name == "Relax" else wag), twist, wrist, eax)
    pose.update(hand(side, curl, thumb, spread))
    return pose


EMOTIONS = {
    "lift": (("BRW_Surprised", 1),),
    "surprise": (("BRW_Surprised", 1), ("EYE_Spread", .8), ("MTH_Surprised", .35)),
    "smile": (("BRW_Fun", .5), ("MTH_Fun", .8)),
    "happy": (("BRW_Joy", .7), ("EYE_Joy", 1), ("MTH_Joy", .45), ("MTH_Fun", .3)),
    "sad": (("BRW_Sorrow", 1), ("EYE_Sorrow", .6), ("MTH_Sorrow", .6)),
    "angry": (("BRW_Angry", .9), ("EYE_Angry", .6), ("MTH_Angry", .35)),
    "smirk": (("BRW_Fun", .8), ("EYE_Fun", .35), ("MTH_Fun", 1)),
}
MOUTH_MAX = {"A": 1.02, "I": 1., "U": .80, "E": 1., "O": .95}


def face(emotions, mouth, blink=0, look=(0, 0), talk=0):
    """Лицо кадра. Эмоция не открывает рот, пока она говорит (``talk``)."""
    v = {k.name: 0. for k in FACE_KEYS}
    v["Fcl_MTH_Fun"] = .22 * (1 - .6 * min(1, sum(mouth.values())))
    v["Fcl_BRW_Fun"] = .2
    for name, w in emotions.items():
        for key, x in EMOTIONS.get(name, ()):
            keep = 1 if not key.startswith("MTH") else 1 - .72 * talk if key == "MTH_Fun" else 1 - talk
            v["Fcl_" + key] = min(1, v["Fcl_" + key] + w * x * keep)
    for key, x in mouth.items():
        v["Fcl_MTH_" + key] = min(MOUTH_MAX[key], x)
    shut = max(v["Fcl_EYE_Joy"], v["Fcl_EYE_Fun"] * .5)
    v["Fcl_EYE_Close"] = min(1, blink) * (1 - shut)
    for key in FACE_KEYS:
        if key.name != "Basis":
            key.value = v[key.name]
    for side in ("L", "R"):
        name = f"J_Adj_{side}_FaceEye"
        if name in arm.pose.bones:
            turn(name, quat(("Z", look[0] * 14), ("X", -look[1] * 9)))
