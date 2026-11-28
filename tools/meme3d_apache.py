"""Мем «Апач» по катсцене Yakuza (русский дубляж, 21.4 с): юзер и Клодик пилят «GTA 7» — код летит, монитор горит,
сборка ползёт к 99 %; на «желании маленького мальчика» — падающая звезда и свечка; на «вертолёт Апач» в окно влетает
лоу-поли вертолёт «USAGE LIMIT · лимиты кончились»; на «пулемётами и ракетами» — разгон стволов «rate limit»,
«context window» и ракетные блоки «weekly cap»; на «машине смерти» — очередь по монитору, взрыв, Клодик седеет:
«resets in 3 days». Звук — оригинал без изменений.

Здесь — разметка оригинала (слова, склейки), декорации, свет; хореография и камера — meme3d_apache_anim.py; подписи,
выпуск, листы — meme3d_apache_mix.py.

Разметка: оригинал D:/vvf-offload/memes/apache/work/ref/ref.mp4 (960×720, 30 к/с). Слова — faster-whisper
large-v3-turbo со словами (work/ref/ref.words.json); склейки — scene-detect (порог 0.25), на сетке 1/15 с.
"""

from __future__ import annotations

import math
from pathlib import Path

REF = Path(r"D:\vvf-offload\memes\apache\work\ref\ref.mp4")
DURATION = 21.4
HEADER = "делаем GTA 7 с Клодом"

# --------------------------------------------------------------------------- слова (подписи — как в оригинале, капсом)
WORDS = [
    ("А", 0.00, 0.36), ("как", 0.36, 0.60), ("вы", 0.60, 0.78), ("знаете,", 0.78, 1.26), ("и", 1.44, 1.52), ("это", 1.52, 1.70),
    ("чистая", 1.70, 2.20), ("правда,", 2.20, 2.60), ("на", 2.94, 3.12), ("свете", 3.12, 3.58), ("нет", 3.58, 3.96),
    ("ничего", 3.96, 4.48), ("сильнее,", 4.48, 5.12), ("чем", 5.30, 5.42), ("желание,", 5.42, 6.06), ("загаданное", 6.08, 6.84),
    ("маленьким", 6.84, 7.56), ("мальчиком.", 7.56, 8.28), ("Разве", 8.48, 9.12), ("что…", 9.12, 9.32), ("вертолёт", 9.32, 10.06),
    ("«Апач».", 10.06, 11.00), ("Вертолёт", 11.00, 11.74), ("«Апач»,", 11.74, 12.44), ("оснащён", 12.44, 13.08),
    ("пулемётами", 13.08, 13.74), ("и", 13.74, 13.86), ("ракетами,", 13.86, 14.38), ("это", 14.64, 14.82),
    ("выдающееся", 14.82, 15.88), ("достижение", 15.88, 16.60), ("оборонной", 16.60, 17.12), ("промышленности.", 17.12, 17.61),
    ("Наикрутейшая", 18.50, 19.48), ("машина", 19.48, 20.28), ("смерти.", 20.28, 20.94),
]


def words() -> list[dict]:
    return [{"w": w, "t0": a, "t1": b} for w, a, b in WORDS]


def on_grid(t: float) -> float:
    return math.floor(round(t * 15) / 15 * 1000) / 1000


# --------------------------------------------------------------------------- планы (склейки оригинала: 5.2, 6.13, 7.63,
# 8.7, 12.53, 13.3, 14.53, 15.0, 15.23, 15.73, 16.23, 16.87, 17.97, 18.37, 19.2 — берём те, что ложатся на наши биты)
SHOTS_RAW = [
    (0.0, "wide"),  # «А как вы знаете, и это чистая правда» — ночь, юзер и Клодик пилят GTA 7, код летит
    (2.6, "monitor"),  # «на свете нет ничего сильнее» — экран: логотип, сборка ползёт к 99 %
    (5.2, "user_dream"),  # «чем желание» — юзер мечтательно прикрыл глаза
    (6.133, "window_star"),  # «загаданное маленьким» — оба смотрят в окно: падающая звезда
    (7.6, "claude_wish"),  # «мальчиком» — Клодик сложил ручки, загадывает, свечка
    (8.7, "window"),  # «Разве что… вертолёт» — в окне поднимается вертолёт, прожектор; на «Апач» — врывается
    (11.0, "heli_hero"),  # «Вертолёт Апач» — снизу, с завалом: USAGE LIMIT
    (12.533, "gun_top"),  # «оснащён» — пулемёт сверху: «rate limit», стволы раскручиваются
    (13.3, "pods"),  # «пулемётами и ракетами» — ракетный блок «weekly cap», ракеты выдвигаются
    (14.533, "user_fear"),  # «это выдающееся» — юзер в ужасе
    (15.2, "gun_front"),  # «достижение» — стволы спереди, смаз-диск, «context window»
    (16.2, "claude_fear"),  # Клодик в ужасе
    (16.867, "fire"),  # «оборонной промышленности» — очередь по монитору, трассеры
    (17.933, "boom"),  # монитор: 429, на 18.37 — взрыв
    (19.2, "final"),  # «Наикрутейшая машина смерти» — дым, Клодик седой: resets in 3 days
]


def _shots():
    a = [(on_grid(t), n) for t, n in SHOTS_RAW]
    return [(t0, a[i + 1][0] if i + 1 < len(a) else DURATION, n) for i, (t0, n) in enumerate(a)]


SHOTS = _shots()
SH = {n: (a, b) for a, b, n in SHOTS}

# Биты: звезда, разгон стволов, ракеты, очередь, взрыв, «седеет».
T_STAR = 6.45
T_HELI_UP, T_BREAK = 8.75, 10.0
T_GUN, T_PODS = 12.6, 13.86
FIRE = [[16.9, 17.9]]
T_CRASH, T_BOOM, T_GREY = 17.0, 18.37, 19.35

# --------------------------------------------------------------------------- раскладка (м): мир стола героев
T = 0.75
WALL_Z = -0.62
WIN_X0, WIN_X1, WIN_Y0, WIN_Y1 = 0.0, 1.0, T + 0.12, T + 0.82
WIN_CX = (WIN_X0 + WIN_X1) / 2
MONITOR = [-0.1, T, -0.38]
MONITOR_YAW = 8
SCREEN_C = [-0.1 + 0.0, T + 0.13 + 0.2, -0.36]  # центр экрана (standH 0.13 + половина высоты с рамкой)
CLAUDE = [0.3, T, -0.02]
CLAUDE_YAW = -20
W_CLAUDE = 0.27
USER = [-0.35, 0.68, 0.62]
USER_YAW = 162
W_USER = 0.34
CANDLE = [0.54, T, 0.1]
HELI_L = 0.9
HELI_HOVER = [WIN_CX, T + 0.42, -1.1]
HELI_GUN_TIP = [WIN_CX, T + 0.42 - 0.13 * HELI_L, -1.1 + 0.67 * HELI_L]


def set_objects() -> list[dict]:
    """Комната ночью: стена с проёмом окна (4 куска), рама, стекло-осколки, город за окном, стол, монитор «GTA 7»,
    клавиатура, свечка, кружка; вертолёт снаружи."""
    z = WALL_Z
    wall, low = "#4b5876", "#3e4a66"
    top_h = 2.6 - WIN_Y1
    return [
        {"id": "floor", "primitive": "box", "params": {"size": [6, 0.02, 4], "color": "#5a4a52"}, "position": [0.3, -0.02, 0.6]},
        {"id": "wall_l", "primitive": "box", "params": {"size": [2.0, 2.6, 0.05], "color": wall}, "position": [WIN_X0 - 1.0, 0, z]},
        {"id": "wall_r", "primitive": "box", "params": {"size": [2.0, 2.6, 0.05], "color": wall}, "position": [WIN_X1 + 1.0, 0, z]},
        {"id": "wall_b", "primitive": "box", "params": {"size": [WIN_X1 - WIN_X0, WIN_Y0, 0.05], "color": low}, "position": [WIN_CX, 0, z]},
        {"id": "wall_t", "primitive": "box", "params": {"size": [WIN_X1 - WIN_X0, top_h, 0.05], "color": wall}, "position": [WIN_CX, WIN_Y1, z]},
        {"id": "window", "primitive": "window_open", "params": {"width": WIN_X1 - WIN_X0, "height": WIN_Y1 - WIN_Y0, "frame": 0.035},
         "position": [WIN_CX, WIN_Y0, z + 0.02]},
        {"id": "glass", "primitive": "glass_shards", "params": {"width": WIN_X1 - WIN_X0 - 0.01, "height": WIN_Y1 - WIN_Y0 - 0.01, "t0": T_BREAK,
                                                                 "count": 56, "push": 1.4, "floor": T - WIN_Y0 + 0.005},
         "position": [WIN_CX, WIN_Y0, z + 0.01]},
        {"id": "city", "primitive": "night_city", "params": {"size": [10, 5.5], "seed": 4}, "position": [WIN_CX, -0.9, -4.2]},
        {"id": "star", "primitive": "shooting_star", "params": {"t0": T_STAR, "dur": 0.85, "from": [0.7, 2.75, -4.1], "to": [3.4, 1.8, -4.1],
                                                                "tail": 2.0}, "position": [0, 0, 0]},
        {"id": "poster", "primitive": "sign_plate", "params": {"width": 0.36, "height": 0.2, "text": "GTA 7", "sub": "COMING SOON", "bg": "#ff6b9a",
                                                              "fg": "#14102a", "tilt": -4}, "position": [-0.5, T + 0.62, z + 0.03]},
        {"id": "desk", "primitive": "rounded_box", "params": {"size": [1.8, 0.06, 0.85], "color": "#a8774f", "radius": 0.02},
         "position": [0.1, T - 0.06, -0.17]},
        {"id": "desk_front", "primitive": "box", "params": {"size": [1.8, T - 0.06, 0.04], "color": "#8a5e3c"}, "position": [0.1, 0, 0.24]},
        {"id": "monitor", "primitive": "monitor", "params": {"width": 0.56, "height": 0.35, "standH": 0.13, "color": "#2b2f3a", "stand": "#3a3f4c",
                                                             "px": 1280, "notes": ["#ffe27a"], "panel": "gta7", "glow": 1.0,
                                                             "panelParams": {"progress": [[0, 12], [2.6, 34], [5.2, 99], [16, 99]],
                                                                             "crash": T_CRASH, "dead": T_BOOM + 0.05}},
         "position": MONITOR, "rotation": [0, MONITOR_YAW, 0]},
        {"id": "keyboard", "primitive": "keyboard", "params": {"width": 0.4, "depth": 0.13}, "position": [-0.11, T, -0.08], "rotation": [0, 6, 0]},
        {"id": "candle", "primitive": "candle", "params": {"height": 0.08}, "position": CANDLE, "state": [{"t": 0, "lit": True}, {"t": T_BREAK + 0.05, "lit": False}]},
        {"id": "mug", "primitive": "mug", "params": {"color": "#3f7f84", "radius": 0.035, "height": 0.08}, "position": [-0.5, T, -0.1]},
        {"id": "code", "primitive": "code_burst", "params": {"t0": 0.2, "t1": 5.1, "rate": 6, "speed": 0.45, "spread": 2.6, "life": 1.4, "size": 0.032},
         "position": [SCREEN_C[0], SCREEN_C[1], SCREEN_C[2] + 0.05]},
        {"id": "smoke", "primitive": "smoke_puffs", "params": {"t0": T_BOOM, "count": 16, "size": 0.07}, "position": [SCREEN_C[0], SCREEN_C[1] - 0.05, SCREEN_C[2]]},
        {"id": "tracers", "primitive": "tracers", "params": {"from": HELI_GUN_TIP, "to": SCREEN_C, "fire": FIRE}, "position": [0, 0, 0]},
        {"id": "limit_sign", "primitive": "sign_plate", "params": {"width": 0.3, "height": 0.1, "text": "resets in 3 days", "sub": "USAGE LIMIT", "bg": "#e23a2c",
                                                                  "string": 0.06},
         "position": [CLAUDE[0] - 0.1, T + 0.33, CLAUDE[2]], "rotation": [0, CLAUDE_YAW, 0],
         "visible": [{"t": 0, "on": False}, {"t": T_GREY + 0.25, "on": True}],
         "keys": [{"t": T_GREY + 0.25, "position": [CLAUDE[0] - 0.1, T + 0.5, CLAUDE[2]], "scale": 0.2},
                  {"t": T_GREY + 0.45, "position": [CLAUDE[0] - 0.1, T + 0.31, CLAUDE[2]], "scale": 1.08, "ease": "outBack"},
                  {"t": T_GREY + 0.6, "position": [CLAUDE[0] - 0.1, T + 0.33, CLAUDE[2]], "scale": 1.0}]},
        heli(),
    ]


def heli() -> dict:
    """Вертолёт снаружи: поднимается из-под окна (8.75–9.75), замах назад, бросок носом в стекло на 10.0, дальше висит
    (лёгкая болтанка), после взрыва чуть отваливает назад."""
    hx, hy, hz = HELI_HOVER
    keys = [{"t": 0, "position": [hx + 0.4, hy - 1.4, hz - 0.8]}, {"t": T_HELI_UP, "position": [hx + 0.4, hy - 1.4, hz - 0.8]},
            {"t": 9.6, "position": [hx + 0.05, hy, hz - 0.5], "ease": "outCubic"},
            {"t": 9.85, "position": [hx, hy + 0.03, hz - 0.58], "ease": "outQuad"},  # замах назад
            {"t": T_BREAK, "position": [hx, hy, hz], "ease": "inQuad"}]
    t = T_BREAK + 0.2
    i = 0
    while t < DURATION:
        keys.append({"t": round(t, 3), "position": [hx + (0.012 if i % 2 else -0.012), hy + (0.015 if i % 2 else -0.01), hz], "ease": "inOutSine"})
        t += 0.6
        i += 1
    return {"id": "heli", "primitive": "apache_heli", "params": {"length": HELI_L, "rotorHz": 4.5, "gun": {"start": T_GUN, "ramp": 0.9, "hz": 14},
                                                                  "fire": FIRE, "pods": {"out": T_PODS}},
            "position": [hx, hy, hz], "keys": keys}


def lights() -> list[dict]:
    sx, sy, sz = SCREEN_C
    return [
        {"type": "hemisphere", "color": "#b4b4d4", "ground": "#4a3a40", "intensity": 0.5},
        {"type": "ambient", "color": "#b8a0c8", "intensity": 0.3},
        {"type": "directional", "id": "moon", "color": "#c0c8ff", "intensity": 0.7, "position": [1.2, 2.4, -2.0], "target": [0.2, T, 0],
         "castShadow": True, "shadow": {"extent": 1.6, "size": 2048, "bias": -0.0006, "normalBias": 0.015}},
        # Свет экрана: розово-голубой, до взрыва.
        {"type": "point", "id": "screen", "color": "#e6dcff", "intensity": 0.7, "distance": 2.0, "decay": 2, "position": [sx, sy, sz + 0.25],
         "keys": [{"t": 0, "intensity": 0.9}, {"t": T_BOOM, "intensity": 0.9, "ease": "step"}, {"t": T_BOOM + 0.05, "intensity": 0.0}]},
        {"type": "point", "id": "candle", "color": "#ffb060", "intensity": 0.25, "distance": 0.6, "decay": 2, "position": [CANDLE[0], T + 0.12, CANDLE[2]],
         "keys": [{"t": 0, "intensity": 0.25}, {"t": T_BREAK, "intensity": 0.25, "ease": "step"}, {"t": T_BREAK + 0.05, "intensity": 0.0}],
         "flicker": [{"t": x / 2, "amount": 0.25, "duration": 0.5} for x in range(0, 20)]},
        # Прожектор вертолёта: включается при подъёме, бьёт в комнату.
        {"type": "spot", "id": "searchlight", "color": "#fff0dc", "intensity": 0.0, "position": [HELI_HOVER[0] + 0.12, HELI_HOVER[1] - 0.1, HELI_HOVER[2] + 0.45],
         "target": [-0.35, T + 0.3, 0.5], "angle": 20, "penumbra": 0.5, "decay": 1.5, "distance": 5,
         "keys": [{"t": 0, "intensity": 0.0}, {"t": 9.1, "intensity": 0.0}, {"t": 9.6, "intensity": 1.3}, {"t": DURATION, "intensity": 1.3}]},
        # Тёплая заливка у стола: Клодик остаётся терракотовым под синим светом ночи и прожектора.
        {"type": "point", "id": "warm", "color": "#ffc89a", "intensity": 0.2, "distance": 1.6, "decay": 2, "position": [0.25, T + 0.5, 0.45]},
        # Подсветка вертолёта снаружи (иначе тёмный на тёмном небе): холодный контр сверху-справа.
        {"type": "point", "id": "heli_rim", "color": "#9fc0ff", "intensity": 1.6, "distance": 2.2, "decay": 2, "position": [HELI_HOVER[0] + 0.7, HELI_HOVER[1] + 0.6, HELI_HOVER[2] - 0.2]},
        # Вспышка взрыва монитора — оранжевая.
        {"type": "point", "id": "boom", "color": "#ffa040", "intensity": 0.0, "distance": 2.5, "decay": 2, "position": [sx, sy, sz + 0.2],
         "keys": [{"t": 0, "intensity": 0}, {"t": T_BOOM, "intensity": 0, "ease": "step"}, {"t": T_BOOM + 0.03, "intensity": 8},
                  {"t": T_BOOM + 0.6, "intensity": 1.2}, {"t": DURATION, "intensity": 0.6}]},
        # Дульные вспышки.
        {"type": "point", "id": "muzzle", "color": "#ffd080", "intensity": 0.0, "distance": 1.6, "decay": 2, "position": HELI_GUN_TIP,
         "keys": [{"t": 0, "intensity": 0}] + [{"t": round(FIRE[0][0] + k / 15, 3), "intensity": 4 if k % 2 == 0 else 0.5, "ease": "step"}
                                               for k in range(int((FIRE[0][1] - FIRE[0][0]) * 15))] + [{"t": FIRE[0][1], "intensity": 0, "ease": "step"}]},
    ]


def environment() -> dict:
    return {
        "background": "#151a30", "fog": False, "exposure": 1.0, "envIntensity": 0.0, "toneMapping": "neutral",
        "toon": {"preset": "ink", "outline": {"width": 4.5, "ref": 1.9}, "spec": False},
        "post": {"ao": 0, "bloom": {"strength": 0.35, "radius": 0.4, "threshold": 0.95}, "vignette": 0.3, "grain": 0.04, "ca": 0.15, "dof": True,
                 "grade": {"saturation": 1.12, "contrast": 1.06}},
    }


CONTACT_CHARS = ["claude", "user"]
CONTACT_TARGETS = ["desk", "desk_front", "monitor", "keyboard", "candle", "mug", "wall_l", "wall_r", "wall_b", "wall_t", "window", "heli", "floor"]
