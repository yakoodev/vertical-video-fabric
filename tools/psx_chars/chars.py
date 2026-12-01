"""Персонажи PS1-хоррора «Архивы КРЕСТ» (пилот «Прыг-скок»): пропорции, причёски, одежда, цвета.

Чистый Python (без bpy): общий конфиг для сборки в Блендере (build_char.py) и рисования текстур (paint.py).

База — Quaternius Universal Base Characters (CC0): тела Superhero_Male/Female_FullBody со скелетом UE-манекена,
тем же, что у анимаций UAL1/UAL2 движка. Пропорции меняются длиной и толщиной сегментов (bones), повороты костей
в покое не трогаем — клипы библиотеки ложатся как есть.

bones: кость → (длина, толщина): множители вдоль кости и поперёк. Head — масштаб головы вокруг её основания.
"""
from __future__ import annotations

PACK = r"D:\vvf-offload\packs3d\quaternius-characters"
BASES = {"male": "Superhero_Male_FullBody.gltf", "female": "Superhero_Female_FullBody.gltf"}

# Ориентиры лица базовых тел (Blender: z вверх, лицо в −y, левая сторона персонажа +x), метры.
LANDMARKS = {
    "male": {"eye": (0.0338, -0.0696, 1.6985), "eye_w": 0.030, "eye_h": 0.026, "brow_z": 1.722, "nose_z": 1.655,
             "nose_y": -0.115, "mouth_z": 1.617, "chin_z": 1.586, "top_z": 1.810, "face_y": -0.092},
    "female": {"eye": (0.0345, -0.0631, 1.6559), "eye_w": 0.033, "eye_h": 0.026, "brow_z": 1.680, "nose_z": 1.614,
               "nose_y": -0.111, "mouth_z": 1.577, "chin_z": 1.545, "top_z": 1.767, "face_y": -0.089},
}

# Группы костей для весов вершин (рисование по областям тела).
GROUPS = {
    "head": ["Head"], "neck": ["neck_01"], "spine": ["spine_01", "spine_02", "spine_03"], "pelvis": ["pelvis", "root"],
    "clav": ["clavicle_l", "clavicle_r"], "uarm": ["upperarm_l", "upperarm_r"], "larm": ["lowerarm_l", "lowerarm_r"],
    "hand": ["hand_l", "hand_r"], "thigh": ["thigh_l", "thigh_r"], "calf": ["calf_l", "calf_r"],
    "foot": ["foot_l", "foot_r", "ball_l", "ball_r", "ball_leaf_l", "ball_leaf_r"],
}
FINGERS = ("index", "middle", "ring", "pinky", "thumb")


def sym(d: dict) -> dict:
    """{'upperarm': x} → upperarm_l/upperarm_r; пальцы: 'fingers' → все фаланги."""
    out = {}
    for k, v in d.items():
        if k == "fingers":
            for f in FINGERS:
                for i in range(1, 5):
                    for s in "lr":
                        out[f"{f}_0{i}{'_leaf' if i == 4 else ''}_{s}"] = v
        elif k in ("clavicle", "upperarm", "lowerarm", "hand", "thigh", "calf", "foot", "ball"):
            out[f"{k}_l"] = v
            out[f"{k}_r"] = v
        else:
            out[k] = v
    return out


CHARS = {
    # 1. Ваня, 5 лет: голова ~1/4.8 роста (с волосами), короткие тонкие руки и ноги, узкие плечи и грудь, без мышц.
    # Красная толстовка, джинсы.
    "vanya": {
        "base": "male", "height": 1.05, "head": 1.36,
        "bones": sym({"pelvis": (0.9, 0.84), "spine_01": (0.88, 0.86), "spine_02": (0.86, 0.76), "spine_03": (0.84, 0.68),
                      "neck_01": (0.5, 0.8), "clavicle": (0.55, 0.72), "upperarm": (0.7, 0.66), "lowerarm": (0.68, 0.68),
                      "hand": (0.74, 0.8), "fingers": (0.74, 0.82), "thigh": (0.6, 0.8), "calf": (0.58, 0.78),
                      "foot": (0.72, 0.88), "ball": (0.72, 0.88)}),
        "kid": 1.0, "face_keep": 0.97, "smooth": {"torso": 22, "arms": 16, "legs": 10, "face": 16},
        "inflate": {"torso": 0.014, "uarm": 0.008, "larm": 0.007, "pelvis": 0.008, "thigh": 0.006, "calf": 0.005},
        "hem": 1.02, "shoe": 0.010,
        "hair": {"kind": "cap", "front": 0.42, "side": 0.12, "back": -0.46, "thick": 0.016, "clump": 0.010,
                 "spikes": {"front": 0.035, "back": 0.022}, "subdiv": 1},
        "extras": ["hood"], "tris": {"body": 1500, "hair": 360},
        "paint": {"skin": "#e9c4a6", "hair": "#d6b46a", "hair_dark": "#8e6c32", "iris": "#5f86a8", "top": "#b3161c",
                  "pants": "#3d5274", "shoe": "#56657e", "sole": "#f1eee6", "brows": "#b08c4c", "lips": "#c9837a",
                  "mood": "scared"},
    },
    # 2. Марк, 8–9 лет: голова ~1/5.8, руки и плечи мальчишечьи (тоньше взрослых), зелёная куртка на молнии, тёмные штаны.
    "mark": {
        "base": "male", "height": 1.30, "head": 1.21,
        "bones": sym({"pelvis": (0.95, 0.86), "spine_01": (0.94, 0.88), "spine_02": (0.93, 0.77), "spine_03": (0.9, 0.69),
                      "neck_01": (0.65, 0.82), "clavicle": (0.63, 0.72), "upperarm": (0.8, 0.68), "lowerarm": (0.8, 0.71),
                      "hand": (0.82, 0.83), "fingers": (0.82, 0.85), "thigh": (0.73, 0.8), "calf": (0.72, 0.78),
                      "foot": (0.84, 0.9), "ball": (0.84, 0.9)}),
        "kid": 0.8, "smooth": {"torso": 22, "arms": 16, "legs": 8, "face": 16},
        "inflate": {"torso": 0.016, "uarm": 0.010, "larm": 0.009, "pelvis": 0.011, "thigh": 0.006, "calf": 0.005},
        "hem": 1.0, "shoe": 0.012,
        "hair": {"kind": "cap", "front": 0.36, "side": 0.12, "back": -0.5, "thick": 0.013, "clump": 0.008,
                 "spikes": {"front": 0.026, "back": 0.012}, "subdiv": 1},
        "extras": ["collar"], "tris": {"body": 1550, "hair": 330},
        "paint": {"skin": "#e2b896", "hair": "#6b4a2a", "hair_dark": "#3a2614", "iris": "#6b4a2e", "top": "#4f6236",
                  "pants": "#3b3b3e", "shoe": "#2b2a2a", "sole": "#bdb8ae", "brows": "#4d341d", "lips": "#bf7f72",
                  "mood": "serious"},
    },
    # 3. Мама, ~30: усталое лицо, простой свитер под распахнутым пальто, каре (Quaternius Hair_Long, прорежено).
    "mom": {
        "base": "female", "height": 1.68, "head": 1.04,
        "bones": sym({"spine_01": (1.0, 1.08), "spine_02": (1.0, 1.04), "upperarm": (1.0, 0.95), "thigh": (0.97, 1.0),
                      "calf": (0.98, 1.0)}),
        "kid": 0.0, "smooth": {"torso": 10, "arms": 6, "legs": 4, "face": 6},
        "inflate": {"torso": 0.022, "uarm": 0.016, "larm": 0.013, "pelvis": 0.022, "thigh": 0.014, "calf": 0.006},
        "hem": 0.68, "coat": True, "shoe": 0.008,
        "hair": {"kind": "mesh", "file": "Hair_Long.gltf"},
        "extras": ["collar_coat"], "tris": {"body": 1450, "hair": 800},
        "paint": {"skin": "#dfb79a", "hair": "#5a3b25", "hair_dark": "#2e1c10", "iris": "#5a4630", "top": "#4f6a6a",
                  "coat": "#86705a", "pants": "#2d2b30", "shoe": "#231d1a", "sole": "#3a332e", "brows": "#3e2716",
                  "lips": "#b07a72", "mood": "tired"},
    },
    # 4. Капитан Марцинов, ~45: тёмно-серое пальто с воротником, рубашка с галстуком, строгое лицо, короткая стрижка.
    "captain": {
        "base": "male", "height": 1.82, "head": 1.03,
        "bones": sym({"spine_01": (1.0, 1.13), "spine_02": (1.0, 1.06), "neck_01": (0.95, 1.1), "thigh": (0.96, 1.02),
                      "calf": (0.97, 1.0), "upperarm": (1.0, 0.94)}),
        "kid": 0.0, "smooth": {"torso": 10, "arms": 6, "legs": 4},
        "inflate": {"torso": 0.026, "uarm": 0.018, "larm": 0.015, "pelvis": 0.026, "thigh": 0.016, "calf": 0.006},
        "hem": 0.64, "coat": True, "shoe": 0.01,
        "hair": {"kind": "cap", "front": 0.30, "side": 0.04, "back": -0.42, "thick": 0.009, "clump": 0.004,
                 "spikes": None, "subdiv": 1},
        "extras": ["collar_coat"], "tris": {"body": 1750, "hair": 160},
        "paint": {"skin": "#c9a48c", "hair": "#2c2622", "hair_dark": "#151210", "iris": "#4a5258", "top": "#5b5f66",
                  "coat": "#5b5f66", "pants": "#26272a", "shoe": "#121212", "sole": "#1c1c1c", "brows": "#221c18",
                  "lips": "#9c6a5e", "mood": "stern"},
    },
    # 5. «Он»: высокий слишком худой силуэт в чёрных лохмотьях, длинные руки и шея, узкая вытянутая голова,
    # красные светящиеся глаза. Немного неправильные пропорции: руки ниже колен, шея длинная, кисти огромные.
    "he": {
        "base": "male", "height": 2.35, "head": (1.18, 0.82),
        "bones": sym({"pelvis": (1.0, 0.72), "spine_01": (1.15, 0.66), "spine_02": (1.15, 0.62), "spine_03": (1.1, 0.66),
                      "neck_01": (1.9, 0.62), "clavicle": (1.2, 0.7), "upperarm": (1.45, 0.5), "lowerarm": (1.5, 0.5),
                      "hand": (1.55, 0.7), "fingers": (1.9, 0.62), "thigh": (1.18, 0.56), "calf": (1.28, 0.55),
                      "foot": (1.1, 0.7), "ball": (1.2, 0.7)}),
        "kid": 0.0, "gaunt": 1.0, "smooth": {"torso": 6, "arms": 4, "legs": 4},
        "inflate": {"torso": 0.004, "uarm": 0.003, "larm": 0.002, "pelvis": 0.006, "thigh": 0.003, "calf": 0.002},
        "hem": 0.0,
        "hair": None,
        "extras": ["rags"], "tris": {"body": 1500, "rags": 420},
        "paint": {"skin": "#8d8a86", "rag": "#16161a", "rag_hi": "#3a3c45", "eye": "#ff2416", "mood": "creature"},
    },
}
