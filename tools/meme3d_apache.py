"""Мем «Апач» v2 по катсцене Yakuza (русский дубляж, 21.4 с): наш юзер (моти в синем худи) и Клодик пилят «GTA 7» —
код летит, монитор горит, сборка ползёт к 99 %; на «желании маленького мальчика» — падающая звезда и свечка; «вертолёт
Апач» — это уведомление: на «Апач» снизу с ударом встаёт огромное «Лимиты кончились»; на «оснащён пулемётами и
ракетами» — его «оружие»: таймер «сброс через» и счётчик 429; эскалация — «Аккаунт заблокирован» с печатью BANNED;
на «машине смерти» экран гаснет, Клодик седеет, юзер обмякает, обе карточки висят. Владелец 29.11: вертолёт не нужен,
нужна надпись про лимиты и бан. Звук — оригинал без изменений.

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
    (8.7, "notice_rise"),  # «Разве что… вертолёт Апач» — снизу поднимается огромное «Лимиты кончились»; на «Апач» — удар
    (11.0, "notice_hero"),  # «Вертолёт Апач» — снизу, с завалом: карточка висит над героями
    (12.533, "timer"),  # «оснащён» — таймер «сброс через» бешено крутится и встаёт на 72:00:00
    (13.3, "counter"),  # «пулемётами и ракетами» — счётчик 429 разгоняется
    (14.533, "user_fear"),  # «это выдающееся» — юзер в ужасе
    (15.2, "ban_in"),  # «достижение» — влетает вторая: «Аккаунт заблокирован»
    (16.2, "claude_fear"),  # Клодик в ужасе
    (16.867, "stamp"),  # «оборонной промышленности» — печать BANNED
    (17.933, "crash"),  # монитор: 429, на 18.37 — экран гаснет
    (19.2, "final"),  # «Наикрутейшая машина смерти» — обе карточки, Клодик седой, юзер в отчаянии
]


def _shots():
    a = [(on_grid(t), n) for t, n in SHOTS_RAW]
    return [(t0, a[i + 1][0] if i + 1 < len(a) else DURATION, n) for i, (t0, n) in enumerate(a)]


SHOTS = _shots()
SH = {n: (a, b) for a, b, n in SHOTS}

# Биты: звезда, подъём и удар «лимитов», таймер, счётчик, «бан», печать, экран гаснет, «седеет».
T_STAR = 6.45
T_RISE, T_HIT = 8.75, 10.06
T_TIMER, T_COUNTER = 12.6, 13.4
T_BAN = 15.5
T_STAMP = 17.2
T_CRASH, T_BOOM, T_GREY = 17.2, 18.37, 19.35

# --------------------------------------------------------------------------- раскладка (м): мир стола героев
T = 0.75
WALL_Z = -0.62
WIN_X0, WIN_X1, WIN_Y0, WIN_Y1 = 0.0, 1.0, T + 0.12, T + 0.82
WIN_CX = (WIN_X0 + WIN_X1) / 2
MONITOR = [0.0, T, -0.4]
MONITOR_YAW = 0
SCREEN_C = [0.0, T + 0.33, -0.38]
# Юзер — наш стандартный моти в синем худи (mochi_user серий 4–12), рядом с Клодиком перед монитором, лицом к зрителю.
MOCHI = [-0.24, T, 0.04]
MOCHI_YAW = 20
MOCHI_SIZE = 0.3
USER_HOODIE = "#6f86e0"
CLAUDE = [0.23, T, 0.02]
CLAUDE_YAW = -20
W_CLAUDE = 0.27
CANDLE = [0.47, T, 0.1]
# Карточки (v3, владелец: «нихуя не видно, всё за кадр лезет»): почти квадратные, крупный текст, целиком в кадре в каждом
# плане (mix — проверка зоны кадра). «Лимиты» поднимается спереди (z 0.42), встаёт с ударом и на склейке 11.0 висит над
# героями; «бан» влетает справа и висит ниже-правее, перед героями.
LIMIT_W, LIMIT_H = 0.42, 0.36
LIMIT_FRONT = [0.0, T + 0.47, 0.42]
LIMIT_UP = [0.0, T + 0.68, 0.1]
LIMIT_FRONT_Z = LIMIT_FRONT[2]
BAN_W, BAN_H = 0.42, 0.34
BAN_AT = [0.1, T + 0.5, 0.32]
# Счётчик лимита (HUD под шапкой, mix): (t, %) — тикает вверх, пока пилят; на «Апач» — 100 % с ударом, на «ракетах» —
# разгон за край: 100 → 429 %.
METER = [(0.0, 71), (1.3, 76), (2.6, 82), (3.9, 88), (5.2, 93), (6.133, 96), (7.6, 98), (8.7, 99)]
T_METER_FULL = T_HIT
METER_OVER = (13.4, 14.4, 429)
# Моти: (глаза, настроение, окно показа) — выражение меняется подменой (как в сериях 4–10).
MOCHI_STATES = [
    ("happy", "rub", (0.0, 5.2)),  # хайп: потирает ручки
    ("sleep", "idle", (5.2, 6.133)),  # мечтает
    ("normal", "idle", (6.133, 7.6)),  # смотрит на звезду
    ("sleep", "rub", (7.6, 8.7)),  # загадывает желание
    ("normal", "idle", (8.7, T_HIT)),
    ("shock", "idle", (T_HIT, T_BAN)),
    ("shock", "rage", (T_BAN, T_GREY)),  # бан — ручки вверх, трясётся
    ("shock", "sleep", (T_GREY, DURATION + 1)),  # отчаяние: обмяк
]


def vis(win: tuple[float, float]) -> list[dict]:
    a, b = win
    return [{"t": 0, "on": a <= 0}, {"t": a, "on": True}, {"t": b, "on": False}] if a > 0 else [{"t": 0, "on": True}, {"t": b, "on": False}]


def mochi_objects() -> list[dict]:
    return [{"id": f"mochi{i}", "primitive": "mochi_user", "params": {"size": MOCHI_SIZE, "hoodie": USER_HOODIE, "mood": mood, "eyes": eyes,
                                                                       "laptop": False, "phase": 0.4 + i * 0.3},
             "position": MOCHI, "rotation": [0, MOCHI_YAW, 0], "visible": vis(win)} for i, (eyes, mood, win) in enumerate(MOCHI_STATES)]


def notice_objects() -> list[dict]:
    """«Лимиты кончились»: поднимается снизу перед столом (замах вниз перед броском), на «Апач» встаёт с ударом, на
    склейке 11.0 — над героями и висит; «Аккаунт заблокирован» влетает справа с перелётом и печатью BANNED. До выхода
    карточки скрыты (не торчат из-под стола)."""
    fx, fy, fz = LIMIT_FRONT
    lx, ly, lz = LIMIT_UP
    limit_keys = [
        {"t": 0, "position": [fx, T - 0.6, fz], "rotation": [0, 0, 0], "scale": 1.0},
        {"t": T_RISE, "position": [fx, T - 0.6, fz]},
        {"t": 9.7, "position": [fx, fy - 0.05, fz], "rotation": [-8, 0, 2], "ease": "outCubic"},
        {"t": 9.92, "position": [fx, fy - 0.09, fz], "rotation": [-12, 0, 3], "ease": "outQuad"},  # замах вниз
        {"t": T_HIT, "position": [fx, fy + 0.015, fz], "rotation": [0, 0, 0], "scale": 1.05, "ease": "inQuad"},
        {"t": T_HIT + 0.15, "position": [fx, fy, fz], "scale": 1.0, "ease": "outBack"},
        {"t": 11.0, "position": [lx, ly, lz], "ease": "step"},  # на склейке — уже над героями
    ]
    t, i = 11.3, 0
    while t < DURATION:
        limit_keys.append({"t": round(t, 3), "position": [lx, ly + (0.006 if i % 2 else -0.005), lz], "rotation": [0, 0, 1 if i % 2 else -1],
                           "ease": "inOutSine"})
        t += 0.7
        i += 1
    bx, by, bz = BAN_AT
    ban_keys = [
        {"t": 0, "position": [bx + 1.6, by + 0.1, bz], "rotation": [0, -20, -25]},
        {"t": T_BAN - 0.3, "position": [bx + 1.6, by + 0.1, bz], "rotation": [0, -20, -25]},
        {"t": T_BAN - 0.2, "position": [bx + 1.7, by + 0.12, bz], "rotation": [0, -20, -28], "ease": "outQuad"},  # замах
        {"t": T_BAN, "position": [bx - 0.03, by, bz], "rotation": [0, 0, -8], "ease": "inQuad"},
        {"t": T_BAN + 0.18, "position": [bx, by, bz], "rotation": [0, 0, -5], "ease": "outBack"},
    ]
    t, i = T_BAN + 0.6, 0
    while t < DURATION:
        ban_keys.append({"t": round(t, 3), "position": [bx, by + (0.005 if i % 2 else -0.005), bz], "rotation": [0, 0, -5 + (1 if i % 2 else -1)],
                         "ease": "inOutSine"})
        t += 0.8
        i += 1
    return [
        {"id": "limit", "primitive": "notice_card", "position": [fx, T - 0.6, fz], "keys": limit_keys,
         "visible": [{"t": 0, "on": False}, {"t": T_RISE + 0.3, "on": True}],
         "params": {"kind": "limit", "minimal": True, "width": LIMIT_W, "height": LIMIT_H, "lines": ["Лимиты", "кончились"],
                    "timer": {"t0": T_TIMER, "spin": 0.55, "from": "72:00:00"}}},
        {"id": "ban", "primitive": "notice_card", "position": [bx + 1.6, by + 0.1, bz], "keys": ban_keys,
         "visible": [{"t": 0, "on": False}, {"t": T_BAN - 0.32, "on": True}],
         "params": {"kind": "ban", "minimal": True, "width": BAN_W, "height": BAN_H, "lines": ["Аккаунт", "заблокирован"],
                    "stamp": {"t": T_STAMP, "text": "BANNED"}}},
    ]

def set_objects() -> list[dict]:
    """Комната ночью: стена с проёмом окна (4 куска), рама и целое стекло, город за окном, стол, монитор «GTA 7»,
    клавиатура, свечка, кружка; юзер-моти и карточки уведомлений."""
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
        {"id": "glass", "primitive": "glass_shards", "params": {"width": WIN_X1 - WIN_X0 - 0.01, "height": WIN_Y1 - WIN_Y0 - 0.01, "t0": 1e9, "count": 0},
         "position": [WIN_CX, WIN_Y0, z + 0.01]},
        {"id": "city", "primitive": "night_city", "params": {"size": [10, 5.5], "seed": 4}, "position": [WIN_CX, -0.9, -4.2]},
        {"id": "star", "primitive": "shooting_star", "params": {"t0": T_STAR, "dur": 0.85, "from": [0.7, 2.75, -4.1], "to": [3.4, 1.8, -4.1], "tail": 2.0},
         "position": [0, 0, 0]},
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
        {"id": "keyboard", "primitive": "keyboard", "params": {"width": 0.36, "depth": 0.12}, "position": [0.0, T, -0.24]},
        {"id": "candle", "primitive": "candle", "params": {"height": 0.08}, "position": CANDLE,
         "state": [{"t": 0, "lit": True}, {"t": T_HIT + 0.05, "lit": False}]},
        {"id": "mug", "primitive": "mug", "params": {"color": "#3f7f84", "radius": 0.035, "height": 0.08}, "position": [-0.52, T, -0.1]},
        {"id": "code", "primitive": "code_burst", "params": {"t0": 0.2, "t1": 5.1, "rate": 6, "speed": 0.45, "spread": 2.6, "life": 1.4, "size": 0.032},
         "position": [SCREEN_C[0], SCREEN_C[1], SCREEN_C[2] + 0.05]},
        {"id": "smoke", "primitive": "smoke_puffs", "params": {"t0": T_BOOM, "count": 12, "size": 0.05},
         "position": [SCREEN_C[0], SCREEN_C[1] + 0.12, SCREEN_C[2] - 0.02]},
        *mochi_objects(),
        *notice_objects(),
    ]


def lights() -> list[dict]:
    sx, sy, sz = SCREEN_C
    return [
        {"type": "hemisphere", "color": "#b4b4d4", "ground": "#4a3a40", "intensity": 0.5},
        {"type": "ambient", "color": "#b8a0c8", "intensity": 0.3},
        {"type": "directional", "id": "moon", "color": "#c0c8ff", "intensity": 0.7, "position": [1.2, 2.4, -2.0], "target": [0.2, T, 0],
         "castShadow": True, "shadow": {"extent": 1.6, "size": 2048, "bias": -0.0006, "normalBias": 0.015}},
        {"type": "point", "id": "screen", "color": "#e6dcff", "intensity": 0.7, "distance": 2.0, "decay": 2, "position": [sx, sy, sz + 0.25],
         "keys": [{"t": 0, "intensity": 0.7}, {"t": T_BOOM, "intensity": 0.7, "ease": "step"}, {"t": T_BOOM + 0.05, "intensity": 0.0}]},
        {"type": "point", "id": "candle", "color": "#ffb060", "intensity": 0.25, "distance": 0.6, "decay": 2, "position": [CANDLE[0], T + 0.12, CANDLE[2]],
         "keys": [{"t": 0, "intensity": 0.25}, {"t": T_HIT, "intensity": 0.25, "ease": "step"}, {"t": T_HIT + 0.05, "intensity": 0.0}],
         "flicker": [{"t": x / 2, "amount": 0.25, "duration": 0.5} for x in range(0, 20)]},
        {"type": "point", "id": "warm", "color": "#ffc89a", "intensity": 0.2, "distance": 1.6, "decay": 2, "position": [0.0, T + 0.5, 0.45]},
        # Экран погас: оранжевая вспышка у монитора и тлеющий отсвет (кадр не уходит в черноту).
        {"type": "point", "id": "boom", "color": "#ffa040", "intensity": 0.0, "distance": 2.2, "decay": 2, "position": [sx + 0.15, sy + 0.05, sz + 0.3],
         "keys": [{"t": 0, "intensity": 0}, {"t": T_BOOM, "intensity": 0, "ease": "step"}, {"t": T_BOOM + 0.03, "intensity": 6},
                  {"t": T_BOOM + 0.6, "intensity": 1.6}, {"t": DURATION, "intensity": 1.0}]},
        # Тревожный свет карточек: янтарный с подъёма «лимитов», красный с «бана».
        {"type": "point", "id": "limit_glow", "color": "#ffb24a", "intensity": 0.0, "distance": 1.8, "decay": 2,
         "position": [LIMIT_UP[0], LIMIT_UP[1] - 0.15, LIMIT_UP[2] + 0.35],
         "keys": [{"t": 0, "intensity": 0}, {"t": 9.3, "intensity": 0}, {"t": T_HIT, "intensity": 0.8}, {"t": DURATION, "intensity": 0.7}]},
        {"type": "point", "id": "ban_glow", "color": "#ff3a2a", "intensity": 0.0, "distance": 1.8, "decay": 2, "position": [BAN_AT[0], BAN_AT[1] - 0.1, BAN_AT[2] + 0.3],
         "keys": [{"t": 0, "intensity": 0}, {"t": T_BAN, "intensity": 0, "ease": "step"}, {"t": T_BAN + 0.05, "intensity": 1.2}, {"t": DURATION, "intensity": 0.9}]},
    ]


def environment() -> dict:
    return {
        "background": "#151a30", "fog": False, "exposure": 1.0, "envIntensity": 0.0, "toneMapping": "neutral",
        "toon": {"preset": "ink", "outline": {"width": 4.5, "ref": 1.9}, "spec": False},
        "post": {"ao": 0, "bloom": {"strength": 0.35, "radius": 0.4, "threshold": 0.95}, "vignette": 0.3, "grain": 0.04, "ca": 0.15, "dof": True,
                 "grade": {"saturation": 1.12, "contrast": 1.06}},
    }


MOCHI_IDS = [f"mochi{i}" for i in range(len(MOCHI_STATES))]
CONTACT_CHARS = ["claude", *MOCHI_IDS]
CONTACT_TARGETS = ["desk", "desk_front", "monitor", "keyboard", "candle", "mug", "wall_l", "wall_r", "wall_b", "wall_t", "window", "floor", "limit", "ban",
                   "claude", *MOCHI_IDS]

# Проверка зоны кадра: карточки целиком в кадре, кроме въезда (подъём «лимитов», бросок «бана»).
FRAME_OBJECTS = ["limit", "ban"]
FRAME_EXEMPT = [(T_RISE, T_HIT + 0.2), (T_BAN - 0.35, T_BAN + 0.25), (T_STAMP - 0.13, T_STAMP + 0.07)]  # + падение печати
