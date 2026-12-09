"""Мем-серия 14 «Меня тупят» — планы, хореография (Клод, новенькая Fable, юзер, публика), рука с отвёрткой,
регуляторы, кружка, камера и запуск.

    python tools/meme3d_ep14_anim.py D:/vvf-offload/memes/ep14 --shots --small     # по кадру с каждого плана
    python tools/meme3d_ep14_anim.py D:/vvf-offload/memes/ep14 --preview 0.3,7.0  # кадры PNG без субтитров
    python tools/meme3d_ep14_anim.py D:/vvf-offload/memes/ep14 --checks            # проникновения, зона кадра, текст/лица
    python tools/meme3d_ep14_anim.py D:/vvf-offload/memes/ep14                     # проверки + ролик + копия для TG + лист
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import meme3d_ep7_anim as A7  # noqa: E402
import meme3d_ep9_anim as A9  # noqa: E402
import meme3d_ep10_anim as A10  # noqa: E402
import meme3d_ep14 as E  # noqa: E402
import meme3d_hero_claude as H  # noqa: E402
import meme3d_pilot as P1  # noqa: E402

T = E.T
FPS = 30
DUR = E.DURATION
FY = H.face_height(E.W_HERO)
Keys = A7.Keys
vis = E.vis
AT, END = E.AT, E.END
MOUTH = A9.MOUTH
on_grid = A9.on_grid
wait_commit = A10.wait_commit

# Клод в комнате (ноги на 3 мм над столешницей — проверка проникновений), на скамейке, дома.
CL = [E.CL[0], T + 0.003, E.CL[2]]
CL_YAW = E.CL_YAW
FN = [E.FN[0], T + 0.003, E.FN[2]]
MUG_ARM = [6, 34, 0.15, 0]
MUG_SIP = [30, 30, 0.35, 0]  # глоток: ручка с кружкой выше к «рту»
CLAUDE_BODY, CLAUDE_SHADE = "#e0622f", "#c04c25"
MUG_OFFSET = [-0.072, -0.026, 0.004]

# --------------------------------------------------------------------------- планы
SHOT_STARTS = [
    # v2: голос идёт без пауз; склейки по смыслу фраз, 1–2 с, на сетке 1/15 с.
    (0.0, "cover"),  # «Каждый релиз…» + плашка «КОГДА ВЫХОДИТ НОВАЯ МОДЕЛЬ»
    (1.267, "c_same"),  # «…одно и то же»
    (2.467, "c_new"),  # «Антропик готовит новую модель…» — косится в сторону
    # За неделю до релиза: ночь, спит; дверь, рука с отвёрткой; «МОЗГИ» 100 → 60.
    (3.6, "n_wide"),
    (4.933, "n_door"),
    (6.2, "n_creep"),
    (7.6, "n_turn"),  # «И тихонько. Подкручивают.»
    (9.6, "n_brain"),  # «Мозги.» — стрелка на 60
    # Утро: 2+2 → «…5?».
    (10.6, "u_ask"),  # «Утром юзер:» → «Клод, сколько будет…»
    (12.533, "chat_ask"),
    (14.067, "c_think"),
    (15.267, "c_five"),  # «…Пять?»
    (16.2, "u_shock"),  # «И понеслось.»
    (17.2, "post"),  # «Opus отупел» → в топе
    (18.6, "post_cu"),  # «900 комментов»
    (20.533, "feed"),  # «У меня тоже.»
    (21.933, "feed2"),  # «Он всегда был тупой.»
    (23.2, "c_thanks"),  # «Спасибо, родные.»
    # Через день: презентация.
    (24.8, "stage_in"),  # «А на следующий день — презентация» (удар прожекторов)
    (26.8, "fable_cu"),  # «Fable 5.2»
    (28.8, "slide"),  # «На ступень выше Opus»
    (30.6, "c_yeah"),  # «Ну ещё бы, бл*ть.»
    (32.0, "c_screw"),  # «Меня ж вчера отвёрткой.»
    (33.6, "rush"),  # «Все — к новенькой.»
    (35.2, "bench"),  # «А я — на скамейку запасных.»
    (37.2, "c_sip"),  # «Но я не обижаюсь.»
    # Через полгода: ночь, рука — к новенькой.
    (38.6, "n2_wide"),  # «Через полгода выйдет 5.3…»
    (40.0, "n2_creep"),
    (41.6, "c_welcome"),  # «Добро пожаловать.»
    (42.867, "final"),
]


def _shots() -> list[tuple[float, float, str]]:
    a = [(on_grid(t0), name) for t0, name in SHOT_STARTS]
    return [(t0, a[i + 1][0] if i + 1 < len(a) else DUR, name) for i, (t0, name) in enumerate(a)]


SHOTS = _shots()
SH = {name: (a, b) for a, b, name in SHOTS}
FOV: dict[str, float] = {}

# --------------------------------------------------------------------------- голос → рот и «пружина»


# Где Клод говорит в кадре и не спит: рот и «пружина» тела только тут (ночью спит — голос за кадром).
def awake_windows() -> list[tuple[float, float]]:
    names = ("cover", "c_same", "c_new", "c_think", "c_five", "c_thanks", "c_yeah", "c_screw", "bench", "c_sip", "c_welcome", "final")
    return [(a, b) for a, b, n in SHOTS if n in names]


def claude_envelope(env: list[float]) -> list[float]:
    """Огибающая голоса Клода только там, где он в кадре и не спит."""
    win = awake_windows()
    return [v if any(a - 0.05 <= i / FPS < b + 0.05 for a, b in win) else 0.0 for i, v in enumerate(env)]


def onscreen_words(words: list[dict]) -> list[dict]:
    """Слова Клода в кадре (для визем): без юзера и без закадра."""
    win = awake_windows()
    return [w for w in words if w.get("s") != "B" and any(a - 0.05 <= w["t0"] < b for a, b in win)]


# --------------------------------------------------------------------------- герои


def claude(env: list[float], mouth_keys: list[dict]) -> dict:
    k = Keys(turn=0, tilt=0)
    s = lambda n: SH[n][0]  # noqa: E731
    # «Каждый релиз — одно и то же» — устало, в камеру.
    k.p(0, "step", lean=0, armL="rest", armR="rest", tilt=-2, turn=0)
    k.f(0, "meh", [0.05, 0.05])
    k.p(s("c_same"), "step", lean=1, tilt=0, armL="down", armR="down", squash=0.97)
    k.f(s("c_same"), "deadpan", [0.0, 0.03])
    # «Антропик готовит новую модель…» — косится вбок, подозрительно.
    k.p(s("c_new"), "step", tilt=3, armL="rest", armR="rest", squash=1.0)
    k.f(s("c_new"), "stare", [0.55, 0.05])
    # Ночь: спит у ноутбука (без наклона: регулятор на спине — плита с зазором).
    k.p(E.NIGHT1[0], "step", lean=0, tilt=0, turn=0, armL="rest", armR="rest", squash=0.98, deflate=0)
    k.f(E.NIGHT1[0], "sleep", [0, -0.3])
    k.f(E.DIAL_TURN[1] + 0.1, "sleep", [0, -0.5])
    # Утро: думает (бегут точки) → «…5?» довольный.
    k.p(E.MORNING, "step", lean=0, tilt=0, armL="rest", armR="rest", squash=1.0)
    k.f(E.MORNING, "neutral", [0, 0])
    k.p(s("c_think"), "step", lean=0, tilt=2, armL="rest", armR="point")
    k.f(s("c_think"), "working", [0.35, 0.55])
    k.p(s("c_five"), "step", tilt=-2, armL="rest", armR="rest", squash=1.03)
    k.f(s("c_five"), "happy", [0.0, 0.05])
    # «Спасибо, родные» — каменно.
    k.p(s("c_thanks"), "step", tilt=0, armL="rest", armR="rest", squash=0.98)
    k.f(s("c_thanks"), "deadpan", [0.0, 0.02])
    # Скамейка: кружка в левой ручке.
    k.p(E.CLAUDE_TO_BENCH, "step", lean=0, tilt=0, armL=MUG_ARM, armR="rest", squash=1.0)
    k.f(E.CLAUDE_TO_BENCH, "deadpan", [0.1, 0.0])
    k.f(s("c_yeah"), "annoyed", [0.0, 0.02])
    k.f(s("c_screw"), "annoyed", [0.0, 0.0])
    k.f(s("bench"), "doomed", [0.25, -0.1])
    # «Но я не обижаюсь» — глоток из кружки, смотрит в камеру.
    k.p(s("c_sip"), "step", armL=MUG_SIP, tilt=-2)
    k.p(s("c_sip") + 0.55, "inOutSine", dur=0.25, armL=MUG_ARM, tilt=0)
    k.f(s("c_sip"), "fake", [0.0, 0.02])
    # Через полгода, дома ночью: не спит, с кружкой; в камеру — «Добро пожаловать».
    k.p(E.CLAUDE_HOME, "step", lean=0, tilt=0, armL=MUG_ARM, armR="rest")
    k.f(E.CLAUDE_HOME, "deadpan", [0.4, 0.0])
    k.f(s("c_welcome"), "deadpan", [0.0, 0.02])
    k.f(END["c13"] + 0.3, "smug", [0.0, 0.02])
    pose, face = k.sorted()
    ch = H.hero(pose, face, claude_envelope(env), [s("c_same") + 0.5, s("c_yeah") + 0.4, s("c_welcome") + 0.9],
                position=CL, yaw=CL_YAW, width=E.W_HERO, label="Claude", char_id="claude", seed=7,
                glow=0.08, headset=True, mouth=True, mouth_keys=mouth_keys)
    ch["critter"]["mouth"] = dict(MOUTH)
    # Насыщеннее обычного: ночью тёплый свет из двери и сиреневый ambient иначе дают «розовую терракоту».
    ch["critter"]["body"], ch["critter"]["shade"] = CLAUDE_BODY, CLAUDE_SHADE
    ch["autoBlink"] = True
    ch["plantFeet"] = True
    ch["move"] = [{"t": 0, "position": CL}, {"t": E.CLAUDE_TO_BENCH, "position": [E.C_BENCH[0], E.C_BENCH[1], E.C_BENCH[2]], "ease": "step"},
                  {"t": E.CLAUDE_HOME, "position": CL, "ease": "step"}]
    return ch


FABLE_LOOK = {
    "body": "#f7d2c0", "shade": "#e6ab92", "eye": "#1b1214", "glow": 0.05, "headset": None,
    "label": "Fable", "cheeks": "#ff9fb8", "build": {"poly": "smooth"},
}


def fable_move() -> list[dict]:
    keys = [{"t": 0, "position": E.F_WING}, {"t": E.FABLE_IN[0], "position": E.F_WING},
            {"t": E.FABLE_IN[1], "position": E.F_STAGE, "ease": "outCubic"}, {"t": E.CLAUDE_HOME, "position": FN, "ease": "step"}]
    return keys


def fable() -> dict:
    k = Keys(turn=0, tilt=0)
    s = lambda n: SH[n][0]  # noqa: E731
    a, b = E.FABLE_IN
    k.p(0, "step", lean=0, armL="rest", armR="rest", squash=1.0)
    k.f(0, "cute", [0, 0.1])
    # Выезжает: ручки вверх «та-да».
    k.p(a, "step", armL="up", armR="up", tilt=-4)
    k.p(b + 0.2, "outCubic", dur=0.15, armL="up", armR="wave", tilt=3, squash=1.04)
    k.f(a, "happy", [0, 0.1])
    k.p(s("fable_cu"), "step", armL="rest", armR="wave", tilt=4, squash=1.0)
    k.f(s("fable_cu"), "cute", [0.0, 0.05])
    k.p(s("slide"), "step", armL="hips", armR="hips", tilt=-3)
    k.f(s("slide"), "smug", [0.0, 0.05])
    k.p(s("rush"), "step", armL="up", armR="wave", tilt=4)
    k.f(s("rush"), "happy", [0.0, 0.1])
    k.p(s("rush") + 0.8, "step", armL="wave", armR="up", tilt=-4)
    k.f(s("rush") + 0.8, "cute", [0.0, 0.1])
    # Ночью спит на столе рядом с Клодом (без наклона — регулятор на спине).
    k.p(E.CLAUDE_HOME, "step", lean=0, tilt=0, armL="rest", armR="rest", squash=0.98)
    k.f(E.CLAUDE_HOME, "sleep", [0, -0.3])
    pose, face = k.sorted()
    return {"id": "fable", "style": "critter", "width": E.FABLE_W, "position": E.F_WING, "yaw": 0, "critter": dict(FABLE_LOOK),
            "pose": pose, "face": face, "blinks": [], "stepFps": 15, "seed": 19, "autoBlink": True, "plantFeet": True,
            "move": fable_move()}


def mochi_windows() -> list[tuple[str, str, tuple[float, float]]]:
    marks = [
        (0.0, "normal", "type"),
        (E.ASK + 0.2, "normal", "idle"),
        (SH["u_shock"][0], "shock", "rage"),
        (SH["post"][0], "angry", "type"),
    ]
    return [(eyes, mood, (t0, marks[i + 1][0] if i + 1 < len(marks) else DUR + 1)) for i, (t0, eyes, mood) in enumerate(marks)]


# --------------------------------------------------------------------------- рука, регуляторы, кружка


def _norm(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _r(v: list[float]) -> list[float]:
    return [round(x, 4) for x in v]


def hand_path(knob: list[float], fwd: list[float], plan: list[tuple]) -> list[dict]:
    """Ключи руки: ("path", t, L) — кончик на расстоянии L от двери по прямой к ручке регулятора (отвёртка смотрит по
    пути); ("knob", t, d, twist) — кончик в d перед шлицем, отвёртка — вперёд герою (в спину)."""
    door = E.ARM_DOOR
    d = [knob[i] - door[i] for i in range(3)]
    dirv = _norm(d)
    keys = []
    for item in plan:
        kind, t = item[0], item[1]
        if kind == "path":
            L = item[2]
            keys.append({"t": round(t, 3), "at": _r([door[i] + dirv[i] * L for i in range(3)]), "aim": _r(dirv), "twist": 0.0})
        else:
            dd, tw = item[2], item[3]
            keys.append({"t": round(t, 3), "at": _r([knob[i] - fwd[i] * dd for i in range(3)]), "aim": _r(fwd), "twist": tw})
    return keys


def hand_keys() -> list[dict]:
    k1, f1 = E.knob_face(CL, CL_YAW)
    a, b = E.DIAL_TURN
    # Выглядывает из двери (5.2), крадётся с остановками (6.2–7.4), примеряется к шлицу, крутит ровно на «подкручивают»,
    # держит на «мозги» и уходит перед утром.
    plan1 = [("path", 0.0, 0.16), ("path", 5.2, 0.16), ("path", 5.75, 0.40), ("path", 6.2, 0.42), ("path", 6.75, 0.62),
             ("path", 7.0, 0.63), ("path", 7.45, 0.85), ("knob", 7.85, 0.09, 0.0), ("knob", 8.3, 0.012, 0.0), ("knob", a, 0.003, 0.0),
             ("knob", b, 0.003, -108.0), ("knob", b + 0.45, 0.003, -108.0), ("knob", b + 0.7, 0.05, -108.0), ("path", 10.3, 0.2)]
    k2, f2 = E.knob_face(FN, E.FN_YAW)
    n2 = E.NIGHT2
    plan2 = [("path", n2 + 0.3, 0.12), ("path", n2 + 1.0, 0.36), ("path", n2 + 1.5, 0.38), ("path", n2 + 2.9, 0.68),
             ("knob", n2 + 3.4, 0.08, 0.0), ("knob", HAND2_ENGAGE, 0.003, 0.0), ("knob", DUR, 0.003, -50.0)]
    keys = hand_path(k1, f1, plan1) + hand_path(k2, f2, plan2)
    # Переход между ночами — мгновенно (рука невидима).
    keys[len(plan1)]["ease"] = "step"
    return keys


HAND2_ENGAGE = 43.3  # кончик в шлиц новенькой — в финальном плане


def dial(oid: str, char: str, window: list[tuple[float, float]], value: list[dict]) -> dict:
    return {"id": oid, "primitive": "brain_dial",
            "params": {"width": E.DIAL_W, "height": E.DIAL_H, "depth": E.DIAL_D, "label": "МОЗГИ", "value": value, "knobColor": "#3d4a66"},
            "position": [0, 0, 0], "rotation": [0, 180, 0], "visible": vis(*window),
            "attach": [{"to": f"{char}:body", "start": 0, "end": DUR + 5, "fadeIn": 0, "fadeOut": 0, "offset": E.dial_offset(), "settle": False}]}


def objects() -> list[dict]:
    objs = E.room_objects() + E.user_objects(mochi_windows())
    objs.append(chat_panel())
    objs += E.screen_objects((SH["post"][0], SH["post_cu"][1]), (SH["feed"][0], SH["feed2"][1]))
    stage = E.stage_objects()
    for o in stage:  # табличка «ЗАПАСНЫЕ» — только в общем плане скамейки: в крупных её край лез в кадр обрезком (v1)
        if o["id"] in ("bench_sign", "bench_post"):
            o["visible"] = vis(SH["bench"])
        if o["id"] == "st_screen":  # слайд с надписью — только в сценических планах; за скамейкой торчал обрезком
            o["visible"] = vis((E.STAGE[0], SH["c_yeah"][0]))
    objs += stage + E.fan_objects(E.RUSH)
    a, b = E.DIAL_TURN
    cd = dial("claude_dial", "claude", [E.NIGHT1, (E.CLAUDE_TO_BENCH, DUR + 1)],
              [{"t": 0, "v": 100}, {"t": a, "v": 100}, {"t": b, "v": 60, "ease": "inOutSine"}])
    cd["params"]["driver"] = [E.STAGE[0], E.STAGE[1]]  # «вчера отвёрткой»: так и торчит в шлице весь день
    objs.append(cd)
    objs.append(dial("fable_dial", "fable", [(E.CLAUDE_HOME, DUR + 1)], [{"t": 0, "v": 100}, {"t": HAND2_ENGAGE, "v": 100}, {"t": DUR, "v": 70}]))
    objs.append({"id": "hand", "primitive": "sneaky_hand", "params": {"door": E.ARM_DOOR, "keys": hand_keys()},
                 "position": [0, 0, 0], "visible": vis((E.DOOR_OPEN[0] + 0.2, E.DOOR_CLOSE[0] + 0.3), (E.NIGHT2 + 0.2, DUR + 1))})
    objs.append({"id": "mug", "primitive": "mug", "params": {"color": "#f2efe8", "radius": 0.026, "height": 0.05},
                 "position": [E.C_BENCH[0], E.C_BENCH[1], E.C_BENCH[2] + 0.2], "rotation": [0, 180, 0],
                 "visible": vis((E.CLAUDE_TO_BENCH, DUR + 1)),
                 "attach": [{"to": "claude:hand_l", "start": E.CLAUDE_TO_BENCH, "end": DUR + 5, "fadeIn": 0, "fadeOut": 0, "offset": MUG_OFFSET,
                             "settle": False}]})
    objs.append({"id": "pearl", "primitive": "pearl_finish", "params": {"char": "fable", "amount": 0.55, "rim": 0.45, "glint": 0.75},
                 "position": [0, -5, 0]})
    return objs


def chat_panel() -> dict:
    return {"id": "chat", "primitive": "chat_panel",
            "params": {"width": E.PANEL_W, "height": E.PANEL_H, "screen": "rp_chat", "screenParams": E.chat_params(scale=1.3), "phase": 0.7, "px": 1000},
            "position": E.PANEL, "rotation": [0, E.PANEL_YAW, 0], "visible": vis(SH["chat_ask"])}


# --------------------------------------------------------------------------- камера


def camera() -> tuple[dict, list[dict]]:
    keys: list[dict] = []
    used: list[str] = []

    def shot(name, A, B=None, fov=34.0, dof=0.4, roll=0.0, ease="inOutSine"):
        used.append(name)
        FOV[name] = fov
        t0, t1 = SH[name]
        B = B or A
        k0 = {"t": round(t0, 3), "position": _r(A[0]), "target": _r(A[1]), "fov": fov, "dof": dof, "roll": roll}
        if keys:
            k0["cut"] = True
        keys.extend([k0, {"t": round(t1 - 0.001, 3), "position": _r(B[0]), "target": _r(B[1]), "fov": fov, "dof": dof, "roll": roll, "ease": ease}])

    def push(A, k=0.08):
        p, t = A
        return ([p[i] + (t[i] - p[i]) * k for i in range(3)], t)

    def front(c, yaw, dist, up=0.0, side=0.0):
        a = math.radians(yaw)
        return [c[0] + math.sin(a) * dist + math.cos(a) * side, c[1] + up, c[2] + math.cos(a) * dist - math.sin(a) * side]

    cx, cy, cz = CL
    fy = cy + FY
    C_CU = ([cx + 0.02, fy + 0.04, cz + 1.00], [cx - 0.01, fy - 0.01, cz])
    C_ECU = ([cx + 0.03, fy + 0.0, cz + 0.72], [cx, fy - 0.005, cz])
    COVER = ([cx + 0.08, fy + 0.05, cz + 1.15], [cx + 0.04, fy + 0.02, cz])
    # Ночь.
    N_WIDE = ([cx + 0.1, T + 0.4, cz + 1.5], [cx + 0.2, T + 0.02, cz - 0.5])
    dx = (E.DOOR_X0 + E.DOOR_X1) / 2
    N_DOOR = ([dx - 0.78, T + 0.3, 0.3], [dx - 0.08, T + 0.22, -0.62])
    bc = E.body_center(CL)
    kn, fw = E.knob_face(CL, CL_YAW)
    N_CREEP = ([0.65, T + 0.27, -0.5], [0.12, T + 0.1, -0.06])
    N_TURN = ([kn[0] - 0.27, kn[1] + 0.1, kn[2] - 0.4], [kn[0] + 0.01, kn[1] + 0.02, kn[2]])
    # Юзер.
    mx, _my, mz = E.MOCHI
    xu = E.X_USER
    USER_W = ([xu - 0.02, T + 0.32, 1.30], [xu - 0.03, T + 0.15, 0.0])
    USER_CU = ([mx + 0.18, T + 0.27, mz + 0.96], [mx + 0.05, T + 0.16, mz])
    USER_ECU = ([mx + 0.12, T + 0.24, mz + 0.72], [mx + 0.04, T + 0.17, mz])
    px, py, pz = E.PANEL
    a = math.radians(E.PANEL_YAW)
    pn = [math.sin(a), 0.0, math.cos(a)]
    pc = [px, py + E.PANEL_H * 0.5, pz]
    CHAT = ([pc[0] + pn[0] * 1.05, pc[1] - 0.06, pc[2] + pn[2] * 1.05], [pc[0], pc[1] - 0.06, pc[2]])
    sx, sy, sz = E.SCREEN_POS
    a = math.radians(E.SCREEN_YAW)
    sn = [math.sin(a), 0.0, math.cos(a)]
    scc = [sx, sy + 0.012 + E.PANEL_H / 2, sz]
    SCR = ([scc[0] + sn[0] * 0.95, scc[1] + 0.0, scc[2] + sn[2] * 0.95], scc)
    SCR_FAR = ([scc[0] + sn[0] * 1.02, scc[1] + 0.0, scc[2] + sn[2] * 1.02], scc)
    # Сцена.
    fx, fyy, fz = E.F_STAGE
    # Сверху: публика-моти мелко внизу кадра, не крупными пятнами на камере.
    # Из глубины зала, сверху: ряд зрителей-моти резко и мелко, сцена, дым, удар прожекторов, выезд новенькой.
    STAGE_W = ([E.X0 + 0.12, 0.95, 2.3], [E.X0 - 0.08, 0.55, -0.6])
    F_CU = ([fx + 0.08, fyy + 0.18, fz + 1.1], [fx, fyy + 0.11, fz])
    # v3: слайд вертикальный — камера ближе, новенькая в кадре крупнее.
    SLIDE = ([E.X0, 0.62, 1.25], [E.X0, 0.8, -0.84])
    bx, by, bz = E.C_BENCH
    bfy = by + FY
    # Табличка «ЗАПАСНЫЕ» левее и выше — в крупном плане её нет целиком (не резать надпись краем кадра).
    B_CU = (front([bx, bfy, bz], E.C_BENCH_YAW, 0.95, 0.04, 0.09), [bx + 0.05, bfy - 0.01, bz])
    bbc = E.body_center(E.C_BENCH)
    bkn, bfw = E.knob_face(E.C_BENCH, E.C_BENCH_YAW)
    # v3: сбоку-сзади, как ночью: шкала на 60 и торчащая из шлица отвёртка (в v2 — чёрный план со спины).
    B_SCREW = ([bkn[0] - 0.345, bkn[1] + 0.115, bkn[2] - 0.415], [bkn[0] + 0.0, bkn[1] + 0.03, bkn[2] + 0.02])
    # Сверху и издалека: моти-фанаты целиком и резко (вблизи под размытием глубины были «кашей»).
    # v3: сбоку и сверху — вереница моти с сердечками бежит к новенькой (в v2 — пятна на весь кадр).
    RUSH = ([E.X0 + 0.22, 1.1, -0.74], [E.X0 + 0.02, 0.12, 0.22])
    FANS = ([fx + 0.05, fyy + 0.75, fz + 0.8], [fx, fyy + 0.08, fz])
    BENCH = ([bx - 0.14, 0.47, bz + 1.5], [bx - 0.14, 0.25, bz - 0.05])
    # Ночь 2.
    # v3: видно и новенькую, и дверь, из которой крадётся рука.
    N2 = ([0.3, T + 0.45, 1.5], [0.78, T + 0.15, -0.45])
    # v3: финал — со спины новенькой: рука с отвёрткой у её «МОЗГОВ» (панч).
    k2, _f2 = E.knob_face(FN, E.FN_YAW)
    FINAL = ([k2[0] - 0.33, k2[1] + 0.14, -0.5], [k2[0] + 0.01, k2[1] + 0.02, k2[2] + 0.01])
    WELCOME = ([cx + 0.04, fy + 0.05, cz + 1.08], [cx + 0.0, fy - 0.025, cz])

    # v2: новые планы.
    C_SIDE = (front([cx, fy, cz], CL_YAW, 0.9, 0.03, -0.28), [cx - 0.02, fy - 0.01, cz])
    N_BRAIN = ([kn[0] - 0.2, kn[1] + 0.07, kn[2] - 0.32], [kn[0] + 0.005, kn[1] + 0.02, kn[2]])
    a2 = math.radians(E.SCREEN_YAW + 9)
    SCR_SIDE = ([scc[0] + math.sin(a2) * 1.04, scc[1] + 0.02, scc[2] + math.cos(a2) * 1.04], scc)
    a3 = math.radians(E.SCREEN_YAW - 8)
    SCR_SIDE2 = ([scc[0] + math.sin(a3) * 1.04, scc[1] - 0.01, scc[2] + math.cos(a3) * 1.04], scc)
    C_THANKS = ([cx + 0.0, fy + 0.02, cz + 0.85], [cx, fy - 0.01, cz])
    B_SIP = (front([bx, bfy, bz], E.C_BENCH_YAW, 1.05, 0.02, 0.18), [bx + 0.04, bfy - 0.03, bz])
    N2_WIDE = ([0.25, T + 0.42, 1.65], [0.3, T + 0.12, -0.2])

    shot("cover", COVER, push(COVER, 0.05), dof=0.3, roll=-2)
    shot("c_same", C_ECU, push(C_ECU, 0.08), dof=0.5)
    shot("c_new", C_SIDE, push(C_SIDE, 0.08), dof=0.45, roll=2)
    shot("n_wide", N_WIDE, push(N_WIDE, 0.06), fov=40, dof=0.3)
    shot("n_door", N_DOOR, push(N_DOOR, 0.06), fov=40, dof=0.3)
    shot("n_creep", N_CREEP, push(N_CREEP, 0.08), fov=46, dof=0.3)
    shot("n_turn", N_TURN, push(N_TURN, 0.08), fov=44, dof=0.4)
    shot("n_brain", N_BRAIN, push(N_BRAIN, 0.03), fov=50, dof=0.45)
    shot("u_ask", USER_W, push(USER_W, 0.08), fov=38, dof=0.25)
    shot("chat_ask", CHAT, push(CHAT, 0.05), dof=0.2)
    shot("c_think", C_CU, push(C_CU, 0.1), dof=0.45)
    shot("c_five", C_ECU, push(C_ECU, 0.04), dof=0.5)
    shot("u_shock", USER_ECU, push(USER_ECU, 0.14), dof=0.5, roll=-4)
    shot("post", SCR, push(SCR, 0.04), dof=0.2)
    shot("post_cu", SCR_SIDE, push(SCR_SIDE, 0.03), dof=0.2)
    shot("feed", SCR_FAR, push(SCR_FAR, 0.03), dof=0.2)
    shot("feed2", SCR_SIDE2, push(SCR_SIDE2, 0.03), dof=0.2)
    shot("c_thanks", C_THANKS, push(C_THANKS, 0.06), dof=0.5)
    shot("stage_in", STAGE_W, push(STAGE_W, 0.08), fov=36, dof=0.0)
    shot("fable_cu", F_CU, push(F_CU, 0.1), fov=34, dof=0.45)
    shot("slide", SLIDE, push(SLIDE, 0.03), fov=44, dof=0.1)
    shot("c_yeah", B_CU, push(B_CU, 0.06), dof=0.5)
    shot("c_screw", B_SCREW, push(B_SCREW, 0.05), fov=54, dof=0.3)
    shot("rush", RUSH, push(RUSH, 0.05), fov=44, dof=0.0)
    shot("bench", BENCH, push(BENCH, 0.05), fov=46, dof=0.3)
    shot("c_sip", B_SIP, push(B_SIP, 0.05), dof=0.5)
    shot("n2_wide", N2_WIDE, push(N2_WIDE, 0.05), fov=40, dof=0.3)
    shot("n2_creep", N2, push(N2, 0.06), fov=50, dof=0.3)
    shot("c_welcome", WELCOME, push(WELCOME, 0.07), fov=34, dof=0.45)
    shot("final", FINAL, push(FINAL, 0.05), fov=46, dof=0.3)

    if used != [n for _a, _b, n in SHOTS]:
        raise SystemExit(f"камера не совпадает с планами: {sorted(set(SH) ^ set(used))}")
    keys[-1]["t"] = DUR
    shake = [
        {"t": round(E.DIAL_TURN[1] - 0.05, 3), "amp": 0.003, "duration": 0.2},
        {"t": round(SH["u_shock"][0] + 0.05, 3), "amp": 0.007, "duration": 0.35},
        {"t": round(E.SPOT_ON, 3), "amp": 0.004, "duration": 0.25},
        {"t": round(E.POST_TOP, 3), "amp": 0.005, "duration": 0.3},
        {"t": round(E.FABLE_IN[1], 3), "amp": 0.004, "duration": 0.25},
        {"t": round(SH["rush"][0] + 0.1, 3), "amp": 0.005, "duration": 0.4},
    ]
    trans = [
        {"kind": "whip", "t": SH["n_wide"][0], "dir": 1},
        {"kind": "whip", "t": SH["u_ask"][0], "dir": -1},
        {"kind": "smash", "t": SH["post"][0]},
        {"kind": "glitch", "t": SH["stage_in"][0]},
        {"kind": "smash", "t": SH["rush"][0]},
        {"kind": "whip", "t": SH["n2_creep"][0], "dir": 1},
    ]
    return {"fov": 34, "keys": keys, "shake": shake, "clamp": False}, trans


def build_spec(env_c: list[float], mouth_keys: list[dict]) -> dict:
    cam, trans = camera()
    return {
        "width": 1080, "height": 1920, "fps": FPS, "duration": DUR,
        "environment": E.environment(trans),
        "lights": E.lights(),
        "objects": objects(),
        "characters": [claude(env_c, mouth_keys), fable()],
        "camera": cam,
        "quality": {"shadows": True, "shadowSize": 2048, "antialias": True},
    }


# --------------------------------------------------------------------------- запуск


def main() -> int:
    import meme3d_ep14_mix as M

    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir")
    ap.add_argument("--preview", help="кадры PNG сцены без субтитров: секунды через запятую")
    ap.add_argument("--shots", action="store_true", help="превью: по кадру из середины каждого плана")
    ap.add_argument("--checks", action="store_true", help="проникновения, зона кадра, текст/лица (work/checks.json, contacts.json)")
    ap.add_argument("--check-shots", help="--checks только по этим планам (через запятую) → work/checks_partial.json")
    ap.add_argument("--inspect", help="осмотр сцены в моменты t через запятую (work/inspect.json)")
    ap.add_argument("--small", action="store_true", help="превью 540×960")
    ap.add_argument("--gl", default="gpu")
    ap.add_argument("--name", default="ep14")
    ap.add_argument("--skip-render", action="store_true")
    ap.add_argument("--skip-checks", action="store_true")
    ap.add_argument("--no-build", action="store_true")
    a = ap.parse_args()
    os.environ.setdefault("MOTION_PACKS_DIR", str(P1.PACKS))
    out_dir = Path(a.out_dir).resolve()
    work = out_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    voice, voice_c, _lines, all_lines, spans = A9.assemble_voice(work, ep=E, dur=DUR)
    words = M.snap_to_speech(M.caption_words(all_lines), voice)
    mouth = H.viseme_keys_from_words(A9.syllable_words(onscreen_words(words)))
    spec = build_spec(P1.mouth_envelope(voice_c), mouth)
    if a.small:
        spec["width"], spec["height"] = 540, 960
        spec["quality"]["shadowSize"] = 1024
    sp = work / "scene.json"
    sp.write_text(json.dumps(spec, ensure_ascii=False), "utf-8")
    (work / "events.json").write_text(json.dumps({"spans": spans, "shots": SHOTS, "words": words, "fov": FOV}, ensure_ascii=False, indent=1), "utf-8")
    if not a.no_build:
        P1._run(["npm", "run", "build:scene3d"], "сборка движка", cwd=ROOT, shell=sys.platform == "win32")
    render = ["node", str(ROOT / "node" / "scene3d" / "render.mjs"), "--spec", str(sp), "--packs", str(P1.PACKS), "--gl", a.gl, "--workers", "1"]
    if a.inspect:
        r = P1._run([*render, "--inspect-list", a.inspect], "осмотр")
        (work / "inspect.json").write_text(r.stdout.strip().splitlines()[-1], "utf-8")
        print(work / "inspect.json")
        return 0
    if a.checks:
        wait_commit(4.0)
        res = M.scene_checks(render, words, work, only=a.check_shots.split(",") if a.check_shots else None)
        print(json.dumps({k: v for k, v in res.items() if k not in ("bad", "frame_bad_list")}, ensure_ascii=False, indent=1)[:5000])
        return 1 if res.get("bad_total") else 0
    if a.preview or a.shots:
        times = a.preview or ",".join(f"{(s0 + s1) / 2:.2f}" for s0, s1, _ in SHOTS)
        wait_commit(4.0)
        prev = work / "preview"
        shutil.rmtree(prev, ignore_errors=True)
        r = P1._run([*render, "--preview", times, "--preview-dir", str(prev)], "превью")
        print(r.stdout.strip().splitlines()[-1][:600])
        return 0
    if not a.skip_checks and not a.skip_render:
        wait_commit(4.0)
        res = M.scene_checks(render, words, work)
        if res.get("bad_total"):
            print(json.dumps({k: v for k, v in res.items() if k not in ("bad", "frame_bad_list")}, ensure_ascii=False, indent=1)[:5000])
            raise SystemExit("проверки сцены не пройдены — ролик не собираю")
    return M.release(render, work, out_dir, a.name, words, voice, skip_render=a.skip_render)


if __name__ == "__main__":
    sys.exit(main())
