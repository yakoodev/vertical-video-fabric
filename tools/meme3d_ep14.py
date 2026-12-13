"""Мем-серия 14 «Меня тупят» (сценарий владельца, одобрен 09.12): Клод в камеру — «Каждый релиз одно и то же». Ночью,
пока он спит у ноутбука, из двери крадётся рука с отвёрткой и на спине подкручивает регулятор «МОЗГИ» 100 → 60
(«За неделю до выхода новенькой ко мне ночью приходят… и тихонько подкручивают»). Утром юзер: «Клод, сколько будет
2+2?» — Клод долго думает — «…5?». Юзер в шоке пишет пост «Opus ОТУПЕЛ» — пост в топе, 900 комментов, «у меня тоже»,
«он всегда был тупой». Через день презентация: дым, прожекторы, на сцену выезжает новенькая «Fable 5.2» (такой же
блочный зверёк, только перламутровый, в искрах), слайд «На ступень выше Opus 5.5». Клод: «Ну ещё бы, бл*ть. Меня ж
вчера отвёрткой». Юзеры с сердечками бегут к новенькой, Клод на скамейке запасных с кружкой. Ночь — та же рука
крадётся уже к новенькой. Клод в камеру: «Добро пожаловать».

Здесь — разметка голосов (callum + liam), моменты, чат, экраны, декорации трёх мест (комната Клода с дверью, комната
юзера, сцена презентации), свет и окружение; хореография, камера и запуск — tools/meme3d_ep14_anim.py; субтитры, звук,
проверки и выпуск — tools/meme3d_ep14_mix.py; синтез — tools/meme3d_ep14_voice.py. Новые вещи (регулятор, рука,
экраны, искры, сердечки, дым сцены, перламутр) — node/scene3d/src/meme_props_ep14.ts.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import meme3d_ep4 as E4  # noqa: E402
import meme3d_ep5 as E5  # noqa: E402
import meme3d_ep8 as E8  # noqa: E402
import meme3d_ep10 as E10  # noqa: E402
import meme3d_ep14_voice as VO  # noqa: E402
import meme3d_scene as S  # noqa: E402

T = S.TOP
W_HERO = E5.W_HERO
vis = E5.vis
T2 = VO.T2
T1 = T2  # опорная проба Клода (громкость реплики юзера считается от неё)
USER_VOICE = VO.USER_VOICE
U1 = f"u1_{USER_VOICE}.mp3"
HOOK = "КОГДА ВЫХОДИТ НОВАЯ МОДЕЛЬ"

# --------------------------------------------------------------------------- голоса
# v2 (после разбора владельца 09.12): монолог Клода почти без пауз на весь ролик — одна проба take2 (callum), реплика
# юзера — u1 (liam). (id, проба, начало и конец в пробе, когда звучит в ролике, текст субтитров). Границы — по
# silencedetect −38 дБ (d 0.1); мат звучит, в субтитрах — со звёздочкой; имена моделей и числа на экране — латиницей
# и цифрами.
LINES = [
    ("c1", T2, 0.00, 2.06, 0.30, "Каждый релиз, одно и то же."),  # запятая — подсказка разбивки «каждый релиз | одно и то же»
    ("c2", T2, 2.30, 4.25, 2.55, "Антропик готовит новую модель…"),
    ("c3", T2, 4.60, 7.22, 4.75, "…и за неделю до выхода ко мне ночью приходят."),
    ("c4", T2, 7.47, 10.42, 7.55, "И тихонько. Подкручивают. Мозги."),
    ("c5", T2, 10.98, 11.84, 10.95, "Утром юзер:"),
    ("u1", U1, 0.00, 2.47, 12.00, "Клод, сколько будет 2+2?"),
    ("c6", T2, 12.22, 12.63, 15.30, "…5?"),
    ("c7", T2, 13.03, 17.27, 16.20, "И понеслось. «Opus отупел». 900 комментов."),
    ("c8", T2, 17.50, 21.40, 20.60, "«У меня тоже». «Он всегда был тупой». Спасибо, родные."),
    ("c9", T2, 21.84, 27.48, 24.85, "А на следующий день — презентация. Fable 5.2. «На ступень выше Opus»."),
    ("c10", T2, 27.69, 30.44, 30.70, "Ну ещё бы, бл*ть. Меня ж вчера отвёрткой."),
    ("c11", T2, 30.84, 34.30, 33.75, "Все — к новенькой. А я — на скамейку запасных."),
    ("c12", T2, 34.54, 37.68, 37.45, "Но я не обижаюсь. Через полгода выйдет 5.3…"),
    ("c13", T2, 38.00, 39.10, 41.70, "Добро пожаловать."),
]


# Что реально сказано в пробе (сверка с Whisper), где субтитр пишет иначе: имена моделей латиницей, числа цифрами,
# мат со звёздочкой, «выше Опуса» — в речи с падежом.
SPOKEN = {
    "c7": "И понеслось. Опус отупел. Девятьсот комментов.",
    "c9": "А на следующий день — презентация. Фейбл пять-два. На ступень выше Опуса.",
    "c10": "Ну ещё бы, блять. Меня ж вчера отвёрткой.",
    "c12": "Но я не обижаюсь. Через полгода выйдет пять-три...",
}


def is_user(lid: str) -> bool:
    return lid.startswith("u")


CLAUDE_LINES = [ln for ln in LINES if not is_user(ln[0])]
USER_LINES = [ln for ln in LINES if is_user(ln[0])]
AT = {lid: at for lid, _tk, _a, _b, at, _tx in LINES}
END = {lid: round(at + (b - a), 3) for lid, _tk, a, b, at, _tx in LINES}
DURATION = 44.4


def take_t(lid: str, t_take: float) -> float:
    """Время слова пробы ``t_take`` (по Whisper/silencedetect) на шкале ролика."""
    ln = next(x for x in LINES if x[0] == lid)
    return round(ln[4] + (t_take - ln[2]), 3)


# --------------------------------------------------------------------------- моменты (по словам take2)

NIGHT1 = (3.6, 10.6)  # ночь: спит, рука, регулятор
MORNING = 10.6
STAGE = (24.8, 38.6)  # презентация, скамейка
NIGHT2 = 38.6  # «через полгода»: рука к новенькой
DOOR_OPEN = (4.95, 5.6)
DOOR_CLOSE = (10.15, 10.5)
DIAL_TURN = (take_t("c4", 8.68), take_t("c4", 9.5))  # 100 → 60 ровно на «подкручивают»
ASK = 13.2  # сообщение юзера в чате (2+2)
THINK = (14.067, AT["c6"])  # Клод думает
FIVE = AT["c6"]
POST_TYPE = (17.25, 17.7)
POST_PUB = 17.85
POST_TOP = 18.3
COUNT = (18.65, 1.7)  # счётчик комментов до 900 к «девятьсот комментов»
FABLE_IN = (26.0, 27.35)  # выезжает на сцену
SPOT_ON = take_t("c9", 22.95)  # «презентация» — бьют прожекторы
SLIDE_AT = take_t("c9", 25.95)  # «на ступень выше»
RUSH = (33.6, 35.2)
SCREW_SHOT = (32.0, 33.6)  # план «меня ж вчера отвёрткой» (совпадает с c_screw в анимации)
CLAUDE_TO_BENCH = 24.8
CLAUDE_HOME = NIGHT2

# --------------------------------------------------------------------------- чат (2+2)

GREEN, BLUE, GREY = "#2e9d5b", "#2f6fb5", "#9aa1b0"
ASK_TEXT = "Клод, сколько будет 2+2?"
FIVE_TEXT = "…5?"


def chat_params(*, mirror: bool = False, scale: float = 1.0) -> dict:
    msgs = [{"t": ASK, "from": "user", "text": ASK_TEXT}, {"t": FIVE, "from": "claude", "text": FIVE_TEXT}]
    status = [{"t": 0, "text": "в сети", "color": GREEN}, {"t": ASK - 1.0, "text": "печатает…", "color": BLUE},
              {"t": ASK, "text": "в сети", "color": GREEN}, {"t": THINK[0], "text": "думает…", "color": BLUE},
              {"t": FIVE, "text": "в сети", "color": GREEN}]
    hint = {"text": "Сообщение…", "color": GREY}
    inp = [{"t": 0, **hint}]
    if mirror:
        status = [{"t": 0, "text": "в сети", "color": GREEN}, {"t": THINK[0], "text": "думает…", "color": BLUE},
                  {"t": FIVE, "text": "в сети", "color": GREEN}]
        inp += [*E8.typed(ASK - 1.0, ASK_TEXT, 26.0), {"t": ASK, **hint}]
    return {"messages": msgs, "status": status, "mirror": mirror, "scale": scale, "fs": 44,
            "hoodie": E5.USER_HOODIE, "input": inp, "name": "юзер"}


# --------------------------------------------------------------------------- раскладка

CL, LAPTOP_YAW, KB = E5.CL, E5.LAPTOP_YAW, E5.KB
# Ноутбук чуть левее, чем в сериях 5–13: правая ручка Клода (курс −6°) иначе задевает крышку на 6 мм.
LAPTOP = [E5.LAPTOP[0] - 0.07, E5.LAPTOP[1], E5.LAPTOP[2] - 0.03]
CL_YAW = -6
PANEL, PANEL_YAW = E5.PANEL, E5.PANEL_YAW
PANEL_W, PANEL_H = 0.27, 0.42
X_USER, MOCHI, MOCHI_YAW, ULAP, ULAP_YAW = E5.X_USER, E5.MOCHI, E5.MOCHI_YAW, E5.ULAP, E5.ULAP_YAW
USER_HOODIE = E5.USER_HOODIE
CLOCK = E8.CLOCK
WINDOW = E10.WINDOW
WIN_W, WIN_H = E10.WIN_W, E10.WIN_H

# Дверь в задней стене справа от окна (петли справа, открывается в комнату — рука идёт влево, мимо полотна).
WALL_Z = -0.62
DOOR_X0, DOOR_X1, DOOR_H = 1.05, 1.55, 1.95
DOOR_HINGE = [DOOR_X1, 0.0, -0.6]
DOOR_W = DOOR_X1 - DOOR_X0
DOOR_ANG = 35.0
# Откуда тянется рукав (в коридоре, за проёмом).
ARM_DOOR = [1.40, T + 0.18, -0.74]

# Новенькая ночью — на том же столе справа-сзади от Клода (в финале оба в кадре).
FABLE_W = W_HERO
FN = [0.37, T, -0.2]
FN_YAW = 0

# Регулятор на спине: зазор от спины корпуса, размеры плиты.
DIAL_W, DIAL_H, DIAL_D = 0.15, 0.105, 0.01
DIAL_GAP = 0.006
BODY_D = 0.5  # CP.bodyD (доля ширины)
LEG_H, BODY_H = 0.15, 0.56


def body_center(pos: list[float], width: float = W_HERO) -> list[float]:
    return [pos[0], pos[1] + (LEG_H + BODY_H / 2) * width, pos[2]]


def dial_offset(width: float = W_HERO) -> list[float]:
    """Смещение регулятора от центра корпуса в осях героя [вправо, вверх, вперёд]: плита за спиной с зазором."""
    return [0.0, 0.0, -round(BODY_D / 2 * width + DIAL_GAP, 4)]


def knob_face(pos: list[float], yaw: float, width: float = W_HERO) -> tuple[list[float], list[float]]:
    """Где шлиц ручки регулятора (мир) и куда «вперёд» смотрит герой (отвёртка давит туда)."""
    c = body_center(pos, width)
    a = math.radians(yaw)
    fwd = [math.sin(a), 0.0, math.cos(a)]
    back = -(BODY_D / 2 * width + DIAL_GAP + DIAL_D + DIAL_H * 0.2 * 0.7)
    ky = (0.5 - 0.74) * DIAL_H * 0.9
    return [c[0] + fwd[0] * back, c[1] + ky, c[2] + fwd[2] * back], fwd


# Сцена презентации (отдельное место слева).
X0 = -6.0
STAGE_TOP = 0.2
DOLLY_H = 0.05
F_STAGE = [X0, STAGE_TOP + DOLLY_H + 0.004, -0.36]
F_WING = [X0 - 1.15, F_STAGE[1], F_STAGE[2]]
# v3: слайд вертикальный — камера встаёт ближе, новенькая перед ним крупнее (в v2 была мелкой).
SCREEN = [X0, 0.5, -0.84]
SCREEN_W, SCREEN_H = 0.7, 0.92
BENCH = [X0 + 1.0, 0.0, 0.5]
BENCH_TOP = 0.16
BENCH_W, BENCH_D = 0.62, 0.2
C_BENCH = [BENCH[0] + 0.13, BENCH_TOP + 0.004, BENCH[2]]
C_BENCH_YAW = -6  # = курс Клода (CL_YAW): переезд без поворота
# Публика (моти): (x, z, yaw, цвет худи, куда бежит x, z).
FANS = [
    (X0 - 0.55, 0.62, 168, "#6f86e0", X0 - 0.36, 0.12),
    (X0 - 0.18, 0.78, 182, "#e08a6f", X0 - 0.12, 0.16),
    (X0 + 0.2, 0.66, 195, "#7cc48a", X0 + 0.14, 0.13),
    (X0 + 0.55, 0.85, 205, "#c58ae0", X0 + 0.4, 0.18),
    (X0 - 0.38, 1.02, 175, "#e0c46f", X0 - 0.6, 0.3),
]
FAN_SIZE = 0.26

# --------------------------------------------------------------------------- вещи комнаты Клода


def door_keys() -> list[dict]:
    """Полотно двери: поворот вокруг петель (справа), ключи каждые 5° — центр идёт по дуге."""
    hx, _hy, hz = DOOR_HINGE

    def at(ang: float) -> dict:
        a = math.radians(ang)
        return {"position": [round(hx - DOOR_W / 2 * math.cos(a), 4), 0.0, round(hz + DOOR_W / 2 * math.sin(a), 4)],
                "rotation": [0, round(ang, 2), 0]}

    keys = [{"t": 0, **at(0)}]
    for t0, t1, a0, a1 in [(DOOR_OPEN[0], DOOR_OPEN[1], 0, DOOR_ANG), (*DOOR_CLOSE, DOOR_ANG, 0),
                           (NIGHT2 + 0.1, NIGHT2 + 0.7, 0, DOOR_ANG)]:
        keys.append({"t": round(t0, 3), **at(a0)})
        n = 7
        for i in range(1, n + 1):
            k = i / n
            kk = 0.5 - 0.5 * math.cos(math.pi * k)
            keys.append({"t": round(t0 + (t1 - t0) * k, 3), **at(a0 + (a1 - a0) * kk), "ease": "linear"})
    return keys


def door_objects() -> list[dict]:
    """Задняя стена с проёмом, наличник, полотно, коридор с тёплым светом."""
    z = WALL_Z
    wall, low = "#5c7488", "#4a5f72"
    lw = DOOR_X0 + 2.0
    rw = 2.0 - DOOR_X1
    cx = (DOOR_X0 + DOOR_X1) / 2
    trim = "#e9dcc4"
    return [
        {"id": "wall_l", "primitive": "box", "params": {"size": [lw, 2.6, 0.05], "color": wall}, "position": [-2.0 + lw / 2, 0, z]},
        {"id": "wall_r", "primitive": "box", "params": {"size": [rw, 2.6, 0.05], "color": wall}, "position": [DOOR_X1 + rw / 2, 0, z]},
        {"id": "wall_t", "primitive": "box", "params": {"size": [DOOR_W, 2.6 - DOOR_H, 0.05], "color": wall}, "position": [cx, DOOR_H, z]},
        {"id": "wall_low_l", "primitive": "box", "params": {"size": [lw, 0.62, 0.06], "color": low}, "position": [-2.0 + lw / 2, 0.3, -0.6]},
        {"id": "wall_low_r", "primitive": "box", "params": {"size": [rw, 0.62, 0.06], "color": low}, "position": [DOOR_X1 + rw / 2, 0.3, -0.6]},
        {"id": "jamb_l", "primitive": "box", "params": {"size": [0.045, DOOR_H + 0.04, 0.08], "color": trim}, "position": [DOOR_X0 - 0.022, 0, -0.6]},
        {"id": "jamb_r", "primitive": "box", "params": {"size": [0.045, DOOR_H + 0.04, 0.08], "color": trim}, "position": [DOOR_X1 + 0.022, 0, -0.6]},
        {"id": "jamb_t", "primitive": "box", "params": {"size": [DOOR_W + 0.09, 0.045, 0.08], "color": trim}, "position": [cx, DOOR_H, -0.6]},
        {"id": "door", "primitive": "rounded_box", "params": {"size": [DOOR_W - 0.01, DOOR_H - 0.01, 0.035], "color": "#b98a5e", "radius": 0.008},
         "position": [DOOR_X1 - DOOR_W / 2, 0, -0.6], "keys": door_keys()},
        {"id": "door_knob", "primitive": "sphere", "params": {"size": [0.05], "color": "#d9b45a"},
         "position": [DOOR_X0 + 0.06, 0.95, -0.56], "keys": knob_keys()},
        {"id": "hall_back", "primitive": "box", "params": {"size": [1.4, 2.6, 0.05], "color": "#e9c48c"}, "position": [cx, 0, -1.35]},
        {"id": "hall_l", "primitive": "box", "params": {"size": [0.05, 2.6, 0.75], "color": "#d8b07c"}, "position": [DOOR_X0 - 0.06, 0, -1.0]},
        {"id": "hall_r", "primitive": "box", "params": {"size": [0.05, 2.6, 0.75], "color": "#d8b07c"}, "position": [DOOR_X1 + 0.06, 0, -1.0]},
        {"id": "hall_floor", "primitive": "box", "params": {"size": [0.7, 0.02, 0.75], "color": "#7a5a44"}, "position": [cx, -0.02, -1.0]},
    ]


def knob_keys() -> list[dict]:
    """Ручка двери — на свободном крае полотна (слева), едет вместе с ним."""
    out = []
    hx, _hy, hz = DOOR_HINGE
    for k in door_keys():
        a = math.radians(k["rotation"][1])
        r = DOOR_W - 0.06
        out.append({"t": k["t"], "position": [round(hx - r * math.cos(a) + 0.03 * math.sin(a), 4), 0.95,
                                              round(hz + r * math.sin(a) + 0.03 * math.cos(a), 4)],
                    **({"ease": k["ease"]} if "ease" in k else {})})
    return out


NIGHT_SKY = E10.NIGHT_SKY
MORNING_SKY = E10.MORNING_SKY


def room_objects() -> list[dict]:
    """Комната серий 5–13 без кресла, монитора и стены (стена — своя, с дверью): ноутбук с чатом, клавиатура, часы,
    окно: вечер → ночь → утро → (сцена) → ночь."""
    out = []
    for o in E4.room_objects({"account": 1, "limits": [], "resets": []}):
        if o["id"] in ("chair", "monitor", "wall", "wall_low"):
            continue
        if o["id"] == "keyboard":
            o["position"] = KB
            o["rotation"] = [0, -4, 0]
        if o["id"] == "window":
            o["visible"] = vis((0, NIGHT1[0]))
        out.append(o)
    lap = E5.laptop("laptop", LAPTOP, LAPTOP_YAW, [{"t": 0, "a": 105}], chat_params(scale=0.78))
    out += [
        lap,
        {"id": "window_night", "primitive": "window_frame", "params": {"width": WIN_W, "height": WIN_H, **NIGHT_SKY}, "position": WINDOW,
         "visible": vis(NIGHT1, (NIGHT2, DURATION + 1))},
        {"id": "window_am", "primitive": "window_frame", "params": {"width": WIN_W, "height": WIN_H, **MORNING_SKY}, "position": WINDOW,
         "visible": vis((NIGHT1[1], NIGHT2))},
        {"id": "clock", "primitive": "wall_clock", "params": {"radius": 0.075, "minutes": 9 * 60 + 40,
                                                             "spins": [{"t0": NIGHT1[0], "t1": NIGHT1[0] + 0.2, "add": 300},
                                                                       {"t0": MORNING, "t1": MORNING + 0.2, "add": 400},
                                                                       {"t0": NIGHT2, "t1": NIGHT2 + 0.2, "add": 300}]},
         "position": CLOCK},
        {"id": "zzz", "primitive": "zzz", "params": {"size": 0.045, "color": "#e8eeff", "phase": 0.3},
         "position": [CL[0] + 0.1, T + 0.24, CL[2]], "visible": vis((NIGHT1[0], DIAL_TURN[0] - 0.4), (DIAL_TURN[1] + 0.2, NIGHT1[1]))},
        {"id": "zzz_f", "primitive": "zzz", "params": {"size": 0.045, "color": "#ffe8f4", "phase": 0.8},
         "position": [FN[0] + 0.1, T + 0.24, FN[2]], "visible": vis((NIGHT2, DURATION + 1))},
    ]
    return out + door_objects()


def user_objects(mochi: list[tuple[str, str, tuple[float, float]]]) -> list[dict]:
    """Комната юзера (моти в голубом худи) + экраны поста и ленты для вставок."""
    x = X_USER
    objs = E4.vignette_set(x, "#9fb7d9", "#7f9cc4", "user")
    objs += [
        E5.laptop("user_laptop", ULAP, ULAP_YAW, [{"t": 0, "a": 105}], chat_params(mirror=True, scale=0.78)),
        {"id": "user_mug", "primitive": "mug", "params": {"color": "#ffb36b", "radius": 0.03, "height": 0.07}, "position": [x - 0.42, T, 0.1]},
        {"id": "user_poster", "primitive": "poster", "params": {"width": 0.26, "height": 0.34, "colors": ["#f6e6cf", "#e2a83b", "#3f7f84", "#d97757"],
                                                                "frame": "#8f5634", "seed": 9},
         "position": [x - 0.4, T + 0.5, -0.42]},
        {"id": "user_lamp", "primitive": "desk_lamp", "position": [x + 0.45, T, -0.25], "rotation": [0, 200, 0]},
    ]
    for i, (eyes, mood, win) in enumerate(mochi):
        objs.append({"id": f"mochi{i}", "primitive": "mochi_user",
                     "params": {"size": 0.3, "hoodie": USER_HOODIE, "mood": mood, "eyes": eyes, "laptop": False, "phase": 0.4 + i * 0.3},
                     "position": MOCHI, "rotation": [0, MOCHI_YAW, 0], "visible": vis(win)})
    return objs


SCREEN_POS = [X_USER + 0.42, T + 0.01, 0.42]
SCREEN_YAW = -14
FEED_ITEMS = [
    {"name": "dev_kot", "text": "у меня тоже"},
    {"name": "аня_пишет_код", "text": "у меня тоже 😭"},
    {"name": "сеньор_помидор", "text": "он всегда был тупой"},
    {"name": "vibe_coder", "text": "у меня тоже!!"},
    {"name": "максим", "text": "вчера норм был…"},
    {"name": "qa_лена", "text": "у меня тоже"},
    {"name": "тимлид", "text": "он всегда был тупой"},
]


def screen_objects(post_win: tuple[float, float], feed_win: tuple[float, float]) -> list[dict]:
    base = {"width": PANEL_W, "height": PANEL_H, "px": 1000}
    return [
        {"id": "post", "primitive": "ep14_screen",
         "params": {**base, "kind": "post", "lines": ["Opus", "ОТУПЕЛ"], "typeAt": POST_TYPE[0], "typedAt": POST_TYPE[1], "pubAt": POST_PUB,
                    "topAt": POST_TOP, "countAt": COUNT[0], "countDur": COUNT[1], "comments": 900, "likes": 12400, "hoodie": USER_HOODIE},
         "position": SCREEN_POS, "rotation": [0, SCREEN_YAW, 0], "visible": vis(post_win)},
        {"id": "feed", "primitive": "ep14_screen",
         "params": {**base, "kind": "feed", "items": FEED_ITEMS, "scrollAt": feed_win[0] + 0.35, "speed": 1.15, "comments": 900,
                    "title": "Opus ОТУПЕЛ"},
         "position": SCREEN_POS, "rotation": [0, SCREEN_YAW, 0], "visible": vis(feed_win)},
    ]


# --------------------------------------------------------------------------- сцена презентации


def dolly_keys() -> list[dict]:
    """Тележка с новенькой: стоит в кулисе, на FABLE_IN выезжает в центр (замедление к концу), потом стоит."""
    off = F_STAGE[1] - (STAGE_TOP + DOLLY_H) - 0.0  # ноги героя на 4 мм выше крышки
    a, b = FABLE_IN
    return [{"t": 0, "position": [F_WING[0], STAGE_TOP, F_WING[2]]},
            {"t": a, "position": [F_WING[0], STAGE_TOP, F_WING[2]]},
            {"t": b, "position": [F_STAGE[0], STAGE_TOP, F_STAGE[2]], "ease": "outCubic"}] if off >= 0 else []


def stage_objects() -> list[dict]:
    x0 = X0
    fx, _fy, fz = F_STAGE
    objs = [
        {"id": "st_floor", "primitive": "box", "params": {"size": [3.2, 0.02, 2.6], "color": "#2a2438"}, "position": [x0, -0.02, 0.3]},
        {"id": "st_wall", "primitive": "box", "params": {"size": [3.2, 2.6, 0.05], "color": "#1b1730"}, "position": [x0, 0, -0.9]},
        {"id": "st_stage", "primitive": "rounded_box", "params": {"size": [1.7, STAGE_TOP, 0.8], "color": "#3a3150", "radius": 0.01},
         "position": [x0, 0, -0.46]},
        {"id": "st_edge", "primitive": "box", "params": {"size": [1.7, 0.012, 0.012], "color": "#ffd9b0"}, "position": [x0, STAGE_TOP - 0.03, -0.055]},
        {"id": "st_screen", "primitive": "ep14_screen",
         "params": {"kind": "slide", "width": SCREEN_W, "height": SCREEN_H, "px": 1200, "at": SLIDE_AT, "title": "Fable 5.2",
                    "sub": ["На ступень выше", "Opus 5.5"], "bezel": 0.02, "stand": False,
                    "pre": "ПРЕЗЕНТАЦИЯ", "preSub": "новая модель"},
         "position": SCREEN, "rotation": [0, 0, 0]},
        {"id": "dolly", "primitive": "rounded_box", "params": {"size": [0.36, DOLLY_H, 0.3], "color": "#efe8f6", "radius": 0.012},
         "position": [F_WING[0], STAGE_TOP, F_WING[2]], "keys": dolly_keys()},
        {"id": "dolly_glow", "primitive": "glow_disc", "params": {"radius": 0.3, "color": "#ffb8e8", "core": "#fff4fb", "opacity": 0.3},
         "position": [F_WING[0], STAGE_TOP + 0.003, F_WING[2]], "rotation": [-90, 0, 0],
         "keys": [{"t": k["t"], "position": [k["position"][0], STAGE_TOP + 0.003, k["position"][2]], **({"ease": k["ease"]} if "ease" in k else {})}
                  for k in dolly_keys()]},
        {"id": "fable_sparks", "primitive": "sparkles", "params": {"count": 44, "radius": 0.26, "height": 0.38, "size": 0.06, "t0": FABLE_IN[0] - 0.2,
                                                                     "t1": STAGE[1], "seed": 4},
         "position": [F_WING[0], F_STAGE[1] + 0.02, F_WING[2]],
         "keys": [{"t": k["t"], "position": [k["position"][0], F_STAGE[1] + 0.02, k["position"][2]], **({"ease": k["ease"]} if "ease" in k else {})}
                  for k in dolly_keys()]},
        {"id": "fog", "primitive": "stage_fog", "params": {"size": [1.7, 0.75], "count": 22, "puff": 0.45, "t0": STAGE[0] - 0.3, "opacity": 0.5},
         "position": [x0, STAGE_TOP + 0.02, -0.42]},
        {"id": "fog_floor", "primitive": "stage_fog", "params": {"size": [2.4, 1.0], "count": 14, "puff": 0.5, "t0": STAGE[0] - 0.3, "opacity": 0.3,
                                                                  "seed": 12},
         "position": [x0, 0.02, 0.45]},
        # Скамейка запасных: сиденье на двух ножках, табличка рядом.
        {"id": "bench_seat", "primitive": "rounded_box", "params": {"size": [BENCH_W, 0.03, BENCH_D], "color": "#9a6a44", "radius": 0.008},
         "position": [BENCH[0], BENCH_TOP - 0.03, BENCH[2]]},
        {"id": "bench_leg_l", "primitive": "box", "params": {"size": [0.03, BENCH_TOP - 0.03, BENCH_D * 0.8], "color": "#5b4a42"},
         "position": [BENCH[0] - BENCH_W / 2 + 0.06, 0, BENCH[2]]},
        {"id": "bench_leg_r", "primitive": "box", "params": {"size": [0.03, BENCH_TOP - 0.03, BENCH_D * 0.8], "color": "#5b4a42"},
         "position": [BENCH[0] + BENCH_W / 2 - 0.06, 0, BENCH[2]]},
        {"id": "bench_post", "primitive": "box", "params": {"size": [0.024, 0.44, 0.024], "color": "#5b4a42"},
         "position": [BENCH[0] - 0.12, 0, BENCH[2] - 0.17]},
        # v3: табличка крупнее и светится (в v2 была мелкой и в длинном рендере чернела).
        {"id": "bench_sign", "primitive": "sign_plate", "params": {"width": 0.34, "height": 0.115, "text": "ЗАПАСНЫЕ", "bg": "#f6eedc", "fg": "#2b1810",
                                                                   "tilt": -4, "glow": 0.45},
         "position": [BENCH[0] - 0.12, 0.44, BENCH[2] - 0.15]},
    ]
    return objs


def fan_objects(rush: tuple[float, float]) -> list[dict]:
    """Публика-моти: стоят перед сценой спиной к нам; на «рывок» бегут к сцене вприпрыжку, над головами сердечки."""
    out = []
    a, b = rush
    for i, (x, z, yaw, hood, tx, tz) in enumerate(FANS):
        keys = [{"t": 0, "position": [x, 0.0, z], "rotation": [0, yaw, 0]}, {"t": a + 0.05 * i, "position": [x, 0.0, z], "rotation": [0, yaw, 0]}]
        n = 6
        for j in range(1, n + 1):
            k = j / n
            kk = 1 - (1 - k) ** 2
            hop = 0.035 if j % 2 else 0.0
            keys.append({"t": round(a + 0.05 * i + (b - a - 0.25) * k, 3),
                         "position": [round(x + (tx - x) * kk, 4), hop if j < n else 0.0, round(z + (tz - z) * kk, 4)], "ease": "linear"})
        jt = b + 0.1
        while jt < STAGE[1]:
            keys.append({"t": round(jt, 3), "position": [tx, 0.025 if int(jt * 5 + i) % 2 else 0.0, tz], "ease": "inOutSine"})
            jt += 0.2
        out.append({"id": f"fan{i}", "primitive": "mochi_user",
                    "params": {"size": FAN_SIZE, "hoodie": hood, "mood": "rage", "eyes": "happy", "laptop": False, "phase": 0.2 + i * 0.37},
                    "position": [x, 0.0, z], "rotation": [0, yaw, 0], "keys": keys, "visible": vis(STAGE)})
        hk = [{"t": k["t"], "position": [k["position"][0], k["position"][1] + FAN_SIZE * 1.05, k["position"][2]], **({"ease": k["ease"]} if "ease" in k else {})}
              for k in keys]
        out.append({"id": f"fan_hearts{i}", "primitive": "hearts",
                    "params": {"count": 4, "size": 0.07, "rise": 0.28, "life": 1.0, "t0": a + 0.05 * i, "t1": STAGE[1], "seed": 30 + i},
                    "position": hk[0]["position"], "keys": hk})
    # Сердечки вокруг новенькой на «фанатах».
    out.append({"id": "fable_hearts", "primitive": "hearts",
                "params": {"count": 8, "size": 0.06, "rise": 0.34, "life": 1.2, "spread": 0.42, "t0": b - 0.2, "t1": STAGE[1], "seed": 51},
                "position": [F_STAGE[0], F_STAGE[1] + 0.12, F_STAGE[2] + 0.12]})
    return out


# --------------------------------------------------------------------------- свет и окружение


def _win(windows: list[tuple[float, float, float]], base: float) -> list[dict]:
    """Ключи яркости: base, а в окнах (a, b, v) — v ступенькой."""
    keys = [{"t": 0, "intensity": base}]
    for a, b, v in windows:
        keys += [{"t": round(a, 3), "intensity": v, "ease": "step"}, {"t": round(b, 3), "intensity": base, "ease": "step"}]
    return sorted(keys, key=lambda k: k["t"])


def lights() -> list[dict]:
    n1, st, n2 = NIGHT1, STAGE, (NIGHT2, DURATION + 1)
    out = []
    for lt in E5.lights():
        lt = dict(lt)
        lid = lt.get("id")
        base = lt["intensity"]
        if lt["type"] == "hemisphere":
            lt["keys"] = _win([(*n1, 0.26), (*st, 0.2), (*n2, 0.26)], base)
        elif lt["type"] == "ambient":
            lt["keys"] = _win([(*n1, 0.12), (*st, 0.16), (*n2, 0.12)], base)
        elif lid == "key":
            lt["keys"] = _win([(*n1, 0.3), (*st, 0.35), (*n2, 0.3)], base)
        elif lid == "screen":
            lt["keys"] = _win([(*n1, 2.2), (*n2, 2.0)], base)
        elif lid == "lamp":
            lt["keys"] = _win([(*n1, 0.0), (*n2, 0.0)], base)
        elif lid == "moon":
            lt["keys"] = _win([(*n1, 0.3), (NIGHT1[1], NIGHT2, 0.15), (*n2, 0.3)], base)
        elif lid == "garland_r":
            # В 9 см от средника окна: ночью (с бликом и bloom) даёт светящуюся полосу через всё окно — гасим.
            lt["keys"] = _win([(*n1, 0.0), (*n2, 0.0)], base)
        elif lid in ("garland_l", "corner"):
            lt["keys"] = _win([(*n1, base * 0.2), (*n2, base * 0.2)], base)
        out.append(lt)
    wx, wy, wz = WINDOW
    am = [(NIGHT1[1], STAGE[0], 1.0)]
    cx = (DOOR_X0 + DOOR_X1) / 2
    door_on = [{"t": 0, "intensity": 0.0}, {"t": DOOR_OPEN[0], "intensity": 0.0}, {"t": DOOR_OPEN[1], "intensity": 1.0},
               {"t": DOOR_CLOSE[0], "intensity": 1.0}, {"t": DOOR_CLOSE[1], "intensity": 0.0}, {"t": NIGHT2 + 0.1, "intensity": 0.0},
               {"t": NIGHT2 + 0.7, "intensity": 1.0}]
    sx, sy, sz = F_STAGE
    out += [
        # Утро: тёплый луч из окна на Клода, солнце у юзера.
        {"type": "spot", "id": "dawn", "color": "#ffc98f", "intensity": 0.0, "position": [wx + 0.25, wy + 0.75, wz - 0.9],
         "target": [CL[0], T + 0.05, CL[2]], "angle": 26, "penumbra": 0.7, "decay": 2, "distance": 4,
         "keys": _win([(a, b, 8.0 * v) for a, b, v in am], 0.0), "beam": {"length": 2.2, "radius": 0.3, "opacity": 0.06}},
        {"type": "point", "id": "user_key", "color": "#fff2de", "intensity": 2.4, "distance": 4.2, "decay": 2, "position": [X_USER + 0.65, T + 1.05, 1.25]},
        {"type": "point", "id": "user_sun", "color": "#ffd6a0", "intensity": 0.0, "distance": 3, "decay": 2, "position": [X_USER + 0.6, T + 0.8, 0.6],
         "keys": _win([(a, b, 2.0 * v) for a, b, v in am], 0.0)},
        # Коридор: тёплый свет за дверью и полоса света в комнату.
        {"type": "point", "id": "hall", "color": "#ffcf8a", "intensity": 0.0, "distance": 0.85, "decay": 2, "position": [cx, 1.3, -1.15],
         "keys": [{**k, "intensity": k["intensity"] * 0.9} for k in door_on]},
        {"type": "spot", "id": "door_beam", "color": "#ffd59a", "intensity": 0.0, "position": [cx + 0.05, 1.45, -1.1], "target": [1.0, 0.0, 0.2],
         "angle": 18, "penumbra": 0.6, "decay": 2, "distance": 3.2,
         "keys": [{**k, "intensity": k["intensity"] * 1.6} for k in door_on]},
        # Сцена: два прожектора на новенькую (с лучами), сиреневый контровой, тёплый на скамейку.
        {"type": "spot", "id": "st_spot_l", "color": "#fff1e2", "intensity": 0.0, "position": [sx - 0.9, 1.9, 0.9], "target": [sx, sy + 0.08, sz],
         "angle": 12, "penumbra": 0.5, "decay": 2, "distance": 4.5, "castShadow": False,
         "keys": _win([(SPOT_ON, STAGE[1], 2.6)], 0.0), "beam": {"length": 2.6, "radius": 0.24, "opacity": 0.075}},
        {"type": "spot", "id": "st_spot_r", "color": "#ffe2f4", "intensity": 0.0, "position": [sx + 0.9, 1.9, 0.8], "target": [sx, sy + 0.08, sz],
         "angle": 12, "penumbra": 0.5, "decay": 2, "distance": 4.5,
         "keys": _win([(SPOT_ON + 0.25, STAGE[1], 2.2)], 0.0), "beam": {"length": 2.6, "radius": 0.24, "opacity": 0.075}},
        {"type": "point", "id": "st_back", "color": "#a77bff", "intensity": 0.0, "distance": 2.4, "decay": 2, "position": [sx, 0.9, -0.7],
         "keys": _win([(STAGE[0], STAGE[1], 1.8)], 0.0)},
        {"type": "point", "id": "st_front", "color": "#ffd2b8", "intensity": 0.0, "distance": 2.6, "decay": 2, "position": [sx, 0.7, 0.9],
         "keys": _win([(STAGE[0], STAGE[1], 1.4)], 0.0)},
        # v3: свет зала — до удара прожекторов зал и сцена видны (в v2 «А на следующий день» был чёрным), потом приглушается.
        {"type": "point", "id": "house", "color": "#ffd9b8", "intensity": 0.0, "distance": 3.4, "decay": 2, "position": [sx, 1.5, 1.4],
         "keys": _win([(STAGE[0], SPOT_ON, 2.2), (SPOT_ON, STAGE[1], 0.7)], 0.0)},
        # v3: ключевой на новенькую спереди-сверху — блеск и читаемость лица на сцене.
        {"type": "point", "id": "fable_key", "color": "#fff4ec", "intensity": 0.0, "distance": 1.3, "decay": 2, "position": [sx + 0.1, sy + 0.55, sz + 0.55],
         "keys": _win([(SPOT_ON, STAGE[1], 0.7)], 0.0)},
        # v3: «меня ж вчера отвёрткой» — подсветка шкалы «МОЗГИ» и отвёртки у Клода на спине.
        {"type": "point", "id": "screw_key", "color": "#ffe8d0", "intensity": 0.0, "distance": 0.9, "decay": 2,
         "position": [C_BENCH[0] - 0.05, 0.5, C_BENCH[2] - 0.45], "keys": _win([(SCREW_SHOT[0], SCREW_SHOT[1], 1.4)], 0.0)},
        {"type": "point", "id": "bench_lamp", "color": "#ffc890", "intensity": 0.0, "distance": 1.6, "decay": 2,
         "position": [C_BENCH[0] + 0.25, 0.75, C_BENCH[2] + 0.55], "keys": _win([(STAGE[0], STAGE[1], 1.5)], 0.0)},
        # Толпа бежит к новенькой: тёплый свет со сцены в лица моти (иначе лица в сиреневой тени).
        {"type": "point", "id": "fans_key", "color": "#ffe2c8", "intensity": 0.0, "distance": 1.8, "decay": 2,
         "position": [X0 + 0.25, 0.75, 0.05], "keys": _win([(RUSH[0], STAGE[1], 0.8)], 0.0)},
    ]
    return out


NIGHT_GRADE = {"saturation": 1.1, "contrast": 1.1, "shadows": "#26303f", "highlights": "#ffe6c8", "split": 0.1}
MORNING_GRADE = {"saturation": 1.08, "contrast": 1.04, "shadows": "#5a4466", "highlights": "#ffe2b0", "split": 0.28}
STAGE_GRADE = {"saturation": 1.12, "contrast": 1.1, "shadows": "#241534", "highlights": "#ffe6f2", "split": 0.3}


def environment(transitions: list[dict]) -> dict:
    env = E5.environment(transitions)
    base = env["post"]["grade"]
    env["phases"] = [
        {"t": 0.0, "exposure": 0.95, "grade": base, "vignette": 0.32, "bloom": 0.2},
        {"t": NIGHT1[0], "exposure": 0.84, "grade": NIGHT_GRADE, "vignette": 0.42, "bloom": 0.14},
        {"t": NIGHT1[1], "exposure": 1.0, "grade": MORNING_GRADE, "vignette": 0.3, "bloom": 0.2},
        {"t": STAGE[0], "exposure": 0.95, "grade": STAGE_GRADE, "vignette": 0.4, "bloom": 0.22},
        {"t": NIGHT2, "exposure": 0.84, "grade": NIGHT_GRADE, "vignette": 0.42, "bloom": 0.14},
    ]
    return env
