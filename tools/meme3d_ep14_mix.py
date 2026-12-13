"""Мем-серия 14 «Меня тупят» — субтитры (Клод жёлтым, юзер голубым), обложка «МЕНЯ ТУПЯТ», плашки времени
(«НОЧЬ», «УТРО», «ЧЕРЕЗ ДЕНЬ»), звук (только записи пака freesound и kenney-impact), музыка с приседанием и паузами,
проверки сцены (проникновения мешей по всем кадрам, зона кадра, текст не на лицах) и выпуск ролика.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import meme3d_ep6_anim as A6  # noqa: E402
import meme3d_ep8_anim as A8  # noqa: E402
import meme3d_ep9_anim as A9  # noqa: E402
import meme3d_ep14 as E  # noqa: E402
import meme3d_ep14_anim as A  # noqa: E402
import meme3d_pilot as P1  # noqa: E402

FPS = A.FPS
DUR = A.DUR
SH = A.SH
AT, END = E.AT, E.END
HOOK_TEXT = "КОГДА ВЫХОДИТ\nНОВАЯ МОДЕЛЬ"
USER_COLOR = A8.USER_COLOR

# --------------------------------------------------------------------------- субтитры и надписи


def _aligned(ln: dict) -> list[dict] | None:
    """Слова строки на время Whisper, когда токен сценария — несколько произнесённых слов («2+2?» = «два плюс два»)."""
    toks = [w for w in ln["text"].replace("—", " ").split() if any(ch.isalnum() for ch in w)]
    heard = [w for w in ln["heard"] if any(ch.isalnum() for ch in w["w"])]
    need = [max(1, len(_tokens(t))) for t in toks]
    if not heard or sum(need) != len(heard):
        return None
    out, i = [], 0
    for tok, n in zip(toks, need):
        out.append({"t0": heard[i]["t0"], "t1": heard[i + n - 1]["t1"], "w": tok})
        i += n
    return out


def caption_words(lines: list[dict]) -> list[dict]:
    out = []
    for ln in sorted(lines, key=lambda ln: ln["start"]):
        ws = _aligned(ln) or P1.caption_words([ln])
        if ln["user"]:
            ws = [{**w, "s": "B"} for w in ws]
        out += ws
    return out


def speech_silences(voice: Path, db: float = -38.0, d: float = 0.1) -> list[tuple[float, float]]:
    proc = subprocess.run(["ffmpeg", "-v", "info", "-i", str(voice), "-af", f"silencedetect=noise={db}dB:d={d}", "-f", "null", "-"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    out, a = [], None
    for m in re.finditer(r"silence_(start|end): ([0-9.]+)", proc.stderr):
        if m.group(1) == "start":
            a = float(m.group(2))
        elif a is not None:
            out.append((a, float(m.group(2))))
            a = None
    return out


def snap_to_speech(words: list[dict], voice: Path) -> list[dict]:
    """Whisper тянет начало слова в паузу перед ним (особенно после точки) — подсветка слова убегала вперёд голоса
    на 0.3–0.4 с. Начало слова, попавшее в тишину, — на конец тишины; конец слова в тишине — на её начало."""
    sil = speech_silences(voice)
    out = []
    for w in words:
        t0, t1 = w["t0"], w["t1"]
        for a, b in sil:
            if a - 0.08 <= t0 < b and b < t1 or (t0 < a < t0 + 0.08 and b < t1 and b - a >= 0.15):
                t0 = b
            if t0 < a < t1 <= b + 0.02:
                t1 = a
        out.append({**w, "t0": round(t0, 3), "t1": round(max(t1, t0 + 0.08), 3)})
    return out


# Плашки-пояснения «когда это» (v2: коротко, по-человечески).
CHIPS = [("week", "за неделю до релиза", SH["n_wide"][0], SH["n_creep"][0]),
         ("morning", "на утро", SH["u_ask"][0], SH["u_ask"][0] + 1.6),
         ("day", "через день: презентация", SH["stage_in"][0], SH["fable_cu"][0]),
         ("later", "через полгода", SH["n2_wide"][0], SH["n2_creep"][0] + 0.6)]
HOOK_END = round(SH["c_new"][0] - 0.067, 3)


def caption_layers() -> list[dict]:
    chip = {"font": "Montserrat", "weight": 900, "size": 54, "color": "#2b1810", "align": "center", "uppercase": True,
            "bg": {"color": "#f6e6cf", "opacity": 1, "radius": 16, "padX": 30, "padY": 13}, "stroke": {"color": "#f6e6cf", "width": 0}}
    out = [
        {"id": "hook", "type": "text", "start": 0.0, "end": HOOK_END, "x": 0.5, "y": 0.15,
         "props": {"text": HOOK_TEXT, "font": "Montserrat", "weight": 900, "size": 86, "color": "#fff6e8", "align": "center", "uppercase": True,
                   "lineHeight": 1.05, "stroke": {"color": "#2b1810", "width": 14},
                   "bg": {"color": "#d8342c", "opacity": 1, "radius": 34, "padX": 40, "padY": 22}},
         "in": {"type": "pop", "duration": 0.2}, "out": {"type": "fade", "duration": 0.12}},
    ]
    for cid, text, a, b in CHIPS:
        out.append({"id": f"chip_{cid}", "type": "text", "start": round(a, 3), "end": round(b, 3), "x": 0.5, "y": 0.105,
                    "props": {"text": text, **chip}, "in": {"type": "pop", "duration": 0.15}, "out": {"type": "fade", "duration": 0.15}})
    # Субтитры фразами по 2–4 слова (разбивка движка по паузам/концу фразы и по говорящему).
    out.append({"id": "caps", "type": "captions", "start": 0.0, "end": DUR, "x": 0.5, "y": 0.79,
                "props": {"style": "hormozi", "size": 64, "activeColor": "#FFD23F", "uppercase": True, "maxWords": 4, "maxLines": 2,
                          "stroke": {"color": "#2b1810", "width": 10}, "speakerColors": [{"s": "B", "color": USER_COLOR}]}})
    return out


def overlay_share() -> dict:
    """Доля кадра под плашками (крючок, шапка, плашки времени) — потолок 40%."""
    from PIL import ImageFont

    font = ROOT / "vendor" / "fonts" / "Montserrat-Black.ttf"
    out = {}
    for ly in caption_layers():
        if ly["type"] != "text":
            continue
        p = ly["props"]
        f = ImageFont.truetype(str(font), int(p["size"]))
        rows = (p["text"].upper() if p.get("uppercase") else p["text"]).split("\n")
        boxes = [f.getbbox(r) for r in rows]
        bg = p.get("bg") or {}
        w = max(b[2] - b[0] for b in boxes) + 2 * bg.get("padX", 0) + 2 * (p.get("stroke") or {}).get("width", 0)
        h = int(p["size"] * p.get("lineHeight", 1.0) * (len(rows) - 1)) + (boxes[-1][3] - boxes[0][1]) \
            + 2 * bg.get("padY", 0) + 2 * (p.get("stroke") or {}).get("width", 0)
        out[ly["id"]] = {"share": round(w * h / (1080 * 1920), 3), "w_px": int(w), "fits": bool(w <= 1080 * 0.94)}
    return out


# v3: фразы, которые уже написаны на экране, субтитром не дублируются (и не ложатся на карточки ленты):
# пост «Opus ОТУПЕЛ» и счётчик 900, лента «у меня тоже» / «он всегда был тупой», слайд «На ступень выше Opus 5.5».
ON_SCREEN = [("«Opus", "комментов."), ("«У", "тупой»."), ("«На", "Opus».")]


def caption_shown(words: list[dict]) -> tuple[list[dict], list[str]]:
    out, hidden, skip_to = [], [], None
    for w in words:
        if skip_to is None:
            span = next((b for a, b in ON_SCREEN if w["w"] == a), None)
            if span:
                skip_to, cur = span, [w["w"]]
                continue
            out.append(w)
        else:
            cur.append(w["w"])
            if w["w"] == skip_to:
                hidden.append(" ".join(cur))
                skip_to = None
    return out, hidden


def captions(video: Path, words: list[dict], out: Path, work: Path) -> None:
    from app.motion_render_comp import build_compositor_args, write_comp

    words, _hidden = caption_shown(words)

    comp = write_comp(work / "comp.json", width=1080, height=1920, fps=FPS, duration=DUR, layers=caption_layers(), camera=[], words=words)
    (work / "assets.json").write_text("{}", "utf-8")
    proc = subprocess.run(
        build_compositor_args(comp, work / "assets.json", input_path=video, output_path=out),
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, stdin=subprocess.DEVNULL,
    )
    if proc.returncode != 0 or not out.is_file():
        raise RuntimeError(f"субтитры: {proc.stderr.strip()[-1200:]}")


# --------------------------------------------------------------------------- звук

SCRATCH = round(SH["u_shock"][0] - 0.1, 3)  # «И понеслось» — скретч, музыка встаёт
SCRATCH2 = round(SH["c_yeah"][0] - 0.05, 3)  # «Ну ещё бы, бл*ть» — скретч, тишина до толпы
# Музыка почти везде (лоу-фай), с краями-затуханиями; ночью тише (тикают часы), стоп на двух скретчах.
MUSIC_ON = [(0.0, SCRATCH), (SH["post"][0], SCRATCH2), (SH["rush"][0], DUR)]
MUSIC_NIGHT_DB = -5.0
# Кульминации: музыка дополнительно приседает (слышно удар/голос).
CLIMAX = [(E.DIAL_TURN[0], E.DIAL_TURN[1] + 0.8), (E.FIVE - 0.1, E.FIVE + 1.0), (E.SPOT_ON - 0.1, E.SPOT_ON + 0.7),
          (E.SLIDE_AT - 0.2, E.SLIDE_AT + 1.4), (SH["c_welcome"][0], DUR)]
CLIMAX_DB = -4.0
# v2: музыка под голосом на 12 LU тише голоса (бриф 10–14), в паузах — на 6 LU; звуки громче (v1 — «звуков нет»).
MUSIC_SPEECH_LU, MUSIC_GAP_LU = -12.0, -6.0
SFX_GAIN = 1.8

FS, KI, KF = P1.PACKS / "freesound", P1.PACKS / "kenney-impact", P1.PACKS / "kenney-interface"
# Каких записей нет в паках — чем заменены (честно в отчёт).
SUBSTITUTES = {
    "скрип двери": "impactPlank_medium (стук полотна) + scratch_002 (кенни) — записи скрипа нет",
    "тиканье часов": "tick_001/tick_002 (кенни) раз в 0.5 с — отдельной записи часов нет",
    "дыхание во сне": "нет записи — пропущено (видно «Zzz»)",
    "птицы/будильник": "bong_001 трижды (кенни) как будильник — птиц нет",
    "гул зала": "applause.ogg на −24 дБ как фон зала — записи гула нет",
    "шипение дыма": "whoosh-3.ogg тихо — записи шипения нет",
    "«ууу» зала": "cheer.ogg (freesound)",
    "глоток из кружки": "drop_001 (кенни, «кап») — записи глотка нет",
}


def _seq(t0: float, t1: float, step: float, files: list[Path], vol: float, tag: str, ln: float | None = None) -> list[dict]:
    out, t, i = [], t0, 0
    while t < t1 - 1e-6:
        out.append({"t": round(t, 3), "path": files[i % len(files)], "volume": vol, "tag": tag, **({"len": ln} if ln else {})})
        t += step if not callable(step) else step(i)
        i += 1
    return out


def sfx_list() -> list[dict]:
    """Звук на каждом плане — только настоящие записи из паков (freesound CC0, kenney). Громкость — в коде."""
    fs, ki, kf = FS, KI, KF
    a, b = E.DIAL_TURN
    n2 = E.NIGHT2
    tick = [kf / "tick_001.ogg", kf / "tick_002.ogg"]
    ratchet = [kf / f"click_00{i}.ogg" for i in (1, 3, 2, 4)]
    steps = [ki / f"footstep_carpet_00{i}.ogg" for i in range(5)]
    stampede = [ki / f"footstep_{m}_00{i}.ogg" for i in range(5) for m in ("wood", "concrete")]
    out = [
        # Вступление: удар под крючок.
        {"t": 0.0, "path": fs / "impact-low.ogg", "volume": 0.22, "len": 1.2, "tag": "удар под крючок"},
        {"t": 0.08, "path": fs / "pop.ogg", "volume": 0.22, "tag": "плашка-крючок"},
        {"t": SH["c_same"][0] - 0.03, "path": fs / "whoosh-1.ogg", "volume": 0.16, "tag": "склейка"},
        {"t": SH["c_new"][0], "path": fs / "riser-2.ogg", "volume": 0.12, "len": 1.15, "tag": "подозрительно"},
        # Ночь 1.
        {"t": SH["n_wide"][0] - 0.03, "path": fs / "whoosh-2.ogg", "volume": 0.18, "tag": "переход в ночь"},
        {"t": SH["n_wide"][0] + 0.05, "path": fs / "pop-cartoon.ogg", "volume": 0.14, "tag": "плашка времени"},
        {"t": E.DOOR_OPEN[0], "path": ki / "impactPlank_medium_001.ogg", "volume": 0.16, "len": 0.5, "tag": "дверь (защёлка)"},
        {"t": E.DOOR_OPEN[0] + 0.08, "path": kf / "scratch_002.ogg", "volume": 0.14, "len": 0.6, "tag": "дверь (скрип, замена)"},
        {"t": SH["n_creep"][0], "path": fs / "tension.ogg", "volume": 0.12, "len": 3.2, "tag": "напряжение"},
        {"t": 8.3, "path": ki / "impactMetal_light_001.ogg", "volume": 0.16, "len": 0.3, "tag": "отвёртка в шлиц"},
        {"t": take("c4", 9.95), "path": fs / "drama-boom.ogg", "volume": 0.2, "len": 1.2, "tag": "«Мозги» — бум"},
        {"t": E.DOOR_CLOSE[1] - 0.05, "path": ki / "impactWood_medium_001.ogg", "volume": 0.14, "len": 0.4, "tag": "дверь закрылась"},
        # Утро.
        {"t": SH["u_ask"][0] - 0.03, "path": fs / "whoosh-3.ogg", "volume": 0.14, "len": 0.7, "tag": "переход в утро"},
        {"t": E.ASK - 1.0, "path": fs / "typing.ogg", "volume": 0.2, "len": 1.0, "tag": "юзер печатает"},
        {"t": E.ASK, "path": fs / "pop.ogg", "volume": 0.26, "tag": "сообщение отправлено"},
        {"t": SH["chat_ask"][0] + 0.1, "path": fs / "typing-digital.ogg", "volume": 0.08, "len": 0.8, "tag": "чат"},
        {"t": E.FIVE + 0.02, "path": fs / "pop.ogg", "volume": 0.22, "tag": "ответ «…5?»"},
        {"t": E.FIVE + 0.45, "path": fs / "fail-horn.ogg", "volume": 0.17, "len": 0.75, "tag": "провал на «…пять?»"},
        {"t": SCRATCH, "path": fs / "record-scratch.ogg", "volume": 0.24, "len": 0.5, "tag": "скретч"},
        {"t": SH["u_shock"][0] + 0.05, "path": fs / "impact-big.ogg", "volume": 0.18, "len": 0.9, "tag": "шок юзера"},
        # Пост и лавина.
        {"t": SH["post"][0], "path": fs / "typing.ogg", "volume": 0.18, "len": E.POST_TYPE[1] - SH["post"][0], "tag": "пишет пост"},
        {"t": E.POST_PUB, "path": fs / "pop-cartoon.ogg", "volume": 0.28, "tag": "пост отправлен"},
        {"t": E.POST_TOP, "path": fs / "cha-ching.ogg", "volume": 0.12, "len": 0.8, "tag": "пост в топе"},
        # Сцена.
        {"t": SH["stage_in"][0] - 0.03, "path": fs / "glitch.ogg", "volume": 0.12, "len": 0.3, "tag": "переход на сцену"},
        {"t": SH["stage_in"][0], "path": fs / "applause.ogg", "volume": 0.06, "len": 1.4, "tag": "гул зала (замена)"},
        {"t": E.SPOT_ON, "path": fs / "impact-big.ogg", "volume": 0.22, "len": 1.2, "tag": "удар прожекторов"},
        {"t": E.SPOT_ON + 0.25, "path": ki / "impactMetal_heavy_002.ogg", "volume": 0.12, "len": 0.5, "tag": "второй прожектор"},
        {"t": E.SPOT_ON + 0.4, "path": fs / "whoosh-3.ogg", "volume": 0.08, "len": 1.6, "tag": "дым (замена)"},
        {"t": E.FABLE_IN[0] - 0.6, "path": fs / "riser.ogg", "volume": 0.12, "len": 0.75, "tag": "разгон к выезду"},
        {"t": E.FABLE_IN[0] + 0.1, "path": fs / "triangle.ogg", "volume": 0.16, "len": 1.6, "tag": "блёстки новенькой"},
        {"t": E.FABLE_IN[0] + 0.5, "path": kf / "glass_002.ogg", "volume": 0.12, "tag": "блеск"},
        {"t": E.FABLE_IN[1], "path": ki / "impactSoft_medium_000.ogg", "volume": 0.18, "len": 0.3, "tag": "тележка встала"},
        {"t": E.FABLE_IN[1] + 0.05, "path": fs / "cheer.ogg", "volume": 0.15, "len": 1.4, "tag": "«ууу» зала"},
        {"t": SH["slide"][0] + 0.05, "path": kf / "glass_004.ogg", "volume": 0.12, "tag": "слайд"},
        {"t": E.SLIDE_AT, "path": fs / "sting.ogg", "volume": 0.18, "len": 1.4, "tag": "«на ступень выше»"},
        {"t": E.SLIDE_AT + 0.9, "path": fs / "applause.ogg", "volume": 0.12, "len": 1.6, "tag": "аплодисменты"},
        {"t": SCRATCH2, "path": fs / "record-scratch-2.ogg", "volume": 0.2, "len": 0.5, "tag": "скретч «ну ещё бы»"},
        {"t": take("c10", 29.4), "path": fs / "punch.ogg", "volume": 0.14, "tag": "«отвёрткой» — удар"},
        # Толпа к новенькой.
        {"t": SH["rush"][0] - 0.03, "path": fs / "whoosh-4.ogg", "volume": 0.16, "len": 1.0, "tag": "переход"},
        {"t": SH["rush"][0] + 0.1, "path": fs / "cheer.ogg", "volume": 0.16, "len": 1.5, "tag": "толпа радуется"},
        # Скамейка.
        {"t": SH["bench"][0] + 0.1, "path": fs / "sad-trombone.ogg", "volume": 0.12, "len": 1.9, "tag": "грустный тромбон"},
        {"t": SH["c_sip"][0] + 0.2, "path": kf / "drop_001.ogg", "volume": 0.2, "tag": "глоток (замена)"},
        {"t": SH["c_sip"][0] + 0.45, "path": ki / "impactGlass_light_001.ogg", "volume": 0.08, "tag": "кружка"},
        # Через полгода.
        {"t": SH["n2_wide"][0] - 0.03, "path": fs / "whoosh-2.ogg", "volume": 0.16, "tag": "переход в ночь"},
        {"t": n2 + 0.1, "path": ki / "impactPlank_medium_002.ogg", "volume": 0.14, "len": 0.5, "tag": "дверь (защёлка)"},
        {"t": n2 + 0.18, "path": kf / "scratch_004.ogg", "volume": 0.13, "len": 0.6, "tag": "дверь (скрип, замена)"},
        {"t": SH["n2_creep"][0], "path": fs / "tension.ogg", "volume": 0.11, "len": 3.0, "tag": "напряжение"},
        {"t": A.HAND2_ENGAGE - 0.1, "path": ki / "impactMetal_light_002.ogg", "volume": 0.14, "len": 0.3, "tag": "отвёртка в шлиц новенькой"},
    ]
    # Часы тикают обе ночи.
    out += _seq(SH["n_wide"][0], E.MORNING, 0.5, tick, 0.09, "часы")
    out += _seq(E.NIGHT2, DUR, 0.5, tick, 0.09, "часы")
    # Крадущиеся шаги руки.
    for t in (5.2, 5.75, 6.2, 6.75, 7.0, 7.45):
        out.append({"t": t, "path": steps[int(t * 10) % 5], "volume": 0.13, "tag": "крадётся"})
    for dt in (0.3, 1.0, 1.5, 2.1, 2.9):
        out.append({"t": round(n2 + dt, 3), "path": steps[int(dt * 10) % 5], "volume": 0.12, "tag": "крадётся"})
    # Трещотка отвёртки — в такт стрелке (1 щелчок ≈ 13° поворота), и снова в финале.
    # тише, чем в v2: щелчки на «подкручивают» маскировали слово (Whisper слышал «откручивают»)
    out += _seq(a + 0.03, b, (b - a) / 8, ratchet, 0.1, "трещотка", 0.12)
    out += _seq(take("c10", 29.55), take("c10", 30.2), 0.11, ratchet, 0.12, "трещотка (вспомнил)", 0.12)
    out += _seq(A.HAND2_ENGAGE + 0.05, DUR - 0.05, 0.14, ratchet, 0.18, "трещотка", 0.12)
    # Утро: будильник и «думает» — бипы.
    out += _seq(SH["u_ask"][0] + 0.05, SH["u_ask"][0] + 0.9, 0.3, [kf / "bong_001.ogg"], 0.12, "будильник (замена)")
    out += _seq(E.THINK[0] + 0.05, E.THINK[1] - 0.1, 0.3, [kf / f"select_00{i}.ogg" for i in (1, 3, 2, 4)], 0.1, "думает — бипы")
    # Лавина уведомлений к «900 комментов»: всё чаще.
    c0, cd = E.COUNT
    t, i = c0, 0
    pings = [fs / "pop.ogg", kf / "select_002.ogg", fs / "ding.ogg", kf / "select_005.ogg", fs / "pop-cartoon.ogg"]
    while t < SH["feed2"][1] - 0.2:
        gap = max(0.06, 0.32 - 0.035 * i) if t < c0 + cd else 0.28
        out.append({"t": round(t, 3), "path": pings[i % len(pings)], "volume": 0.11 if t < c0 + cd else 0.08, "tag": "уведомления"})
        t += gap
        i += 1
    # Топот толпы к новенькой.
    out += _seq(SH["rush"][0] + 0.05, SH["rush"][1] - 0.1, 0.075, stampede, 0.09, "топот толпы")
    return out


def take(lid: str, t_take: float) -> float:
    return E.take_t(lid, t_take)


def sfx_report() -> dict:
    """Список звуков по таймингу + покрытие планов (на каждом плане — хоть один звук)."""
    lst = sorted(sfx_list(), key=lambda s: s["t"])
    shots = []
    for a, b, n in A.SHOTS:
        tags = sorted({s["tag"] for s in lst if a - 0.05 <= s["t"] < b})
        shots.append({"shot": n, "t": round(a, 3), "sfx": tags})
    return {"count": len(lst), "list": [{"t": s["t"], "file": f"{Path(s['path']).parent.name}/{Path(s['path']).name}", "vol": s["volume"],
                                          "what": s["tag"]} for s in lst],
            "shots_without_sfx": [x["shot"] for x in shots if not x["sfx"]], "by_shot": shots, "substitutes": SUBSTITUTES}


def ducked_music(music: Path, spans: list[tuple[float, float]], gain_db: float, out: Path) -> Path:
    import wave

    sr = 48000
    args = ["ffmpeg", "-v", "error", "-i", str(music), "-ac", "2", "-ar", str(sr), "-f", "f32le", "-"]
    src = np.frombuffer(subprocess.run(args, capture_output=True, check=True).stdout, dtype=np.float32).reshape(-1, 2)
    n = int(DUR * sr)
    reps = int(math.ceil(n / max(1, len(src))))
    y = np.tile(src, (reps, 1))[:n].copy()
    t = np.arange(n) / sr
    edge = np.zeros(n, dtype=np.float32)
    for a, b in MUSIC_ON:
        e = np.clip((t - a) / 0.25, 0, 1) * np.clip((b - t) / 0.12, 0, 1)
        if a <= 0:
            e = np.clip((t + 0.25) / 0.25, 0, 1) * np.clip((b - t) / 0.3, 0, 1)
        edge = np.maximum(edge, e)
    curve = A9.duck_curve(spans, DUR, MUSIC_GAP_LU, MUSIC_SPEECH_LU)
    db = np.interp(t, np.arange(len(curve)) / 100, curve) + gain_db
    # Ночью тише (тикают часы), кульминации — приседание.
    night = ((t >= E.NIGHT1[0]) & (t < E.NIGHT1[1])) | (t >= E.NIGHT2)
    db += np.where(night, MUSIC_NIGHT_DB, 0.0)
    for a, b in CLIMAX:
        db += CLIMAX_DB * np.clip((t - (a - 0.15)) / 0.15, 0, 1) * np.clip((b + 0.3 - t) / 0.3, 0, 1)
    y *= (edge * 10 ** (db / 20)).astype(np.float32)[:, None]
    q = (np.clip(y, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(q.tobytes())
    return out


def sfx_bus(out: Path, speech_db: float | None, notes: list[str]) -> Path:
    """Все звуки ролика одной стерео-дорожкой 48 кГц: громкость — effect_volume (как у слоя «эффект»), обрезка по len
    с затуханием 50 мс, иначе — 2.5 с (как раньше у слоёв)."""
    import wave

    from app.motion_render import effect_volume

    sr = 48000
    n = int(DUR * sr)
    bus = np.zeros((n, 2), dtype=np.float32)
    cache: dict[str, np.ndarray] = {}
    for s in sfx_list():
        path = str(s["path"])
        if not Path(path).is_file():
            notes.append(f"нет звука {path}")
            continue
        if path not in cache:
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "2", "-ar", str(sr), "-f", "f32le", "-"],
                                 capture_output=True, check=True).stdout
            cache[path] = np.frombuffer(raw, dtype=np.float32).reshape(-1, 2)
        x = cache[path]
        a = int(round(s["t"] * sr))
        ln = int(float(s.get("len") or 2.5) * sr)
        seg = x[:max(0, min(ln, len(x), n - a))].copy()
        if not len(seg):
            continue
        if s.get("len"):
            f = min(len(seg), int(0.05 * sr))
            seg[-f:] *= np.linspace(1, 0, f, dtype=np.float32)[:, None]
        bus[a:a + len(seg)] += seg * float(effect_volume(path, s["volume"] * SFX_GAIN, speech_db, False))
    q = (np.clip(bus, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(q.tobytes())
    return out


def speech_lufs(track: Path, spans: list[tuple[float, float]], out: Path) -> float:
    """Громкость дорожки только там, где звучит голос (склейка кусков под репликами) — «музыка под голосом»."""
    import wave

    from app.audio_mix_model import ebur128

    sr = 48000
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(track), "-ac", "2", "-ar", str(sr), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    x = np.frombuffer(raw, dtype=np.float32).reshape(-1, 2)
    y = np.concatenate([x[int(a * sr):int(b * sr)] for a, b in spans if b > a])
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(y, -1, 1) * 32767).astype(np.int16).tobytes())
    return float(ebur128(out)["i"])


def mix(video: Path, voice: Path, out: Path, work: Path, report: dict) -> None:
    from app.audio_mix_model import ebur128
    from app.motion import asset_key
    from app.motion_render import build_audio_layers_args, speech_level_db
    from app.stories_3d import voice_lufs

    music = P1.MUSIC_DIR / "lofi-beat.mp3"
    voice_db = voice_lufs(voice)
    m_lufs = float(ebur128(music)["i"])
    gain = round(voice_db - m_lufs, 2)
    spans = [(at, at + (b - a)) for _l, _tk, a, b, at, _tx in E.LINES]
    music_file = ducked_music(music, spans, gain, work / "music_ducked.wav")
    layers = [
        {"id": "voice", "type": "audio", "start": 0.0, "end": DUR, "props": {"asset_id": 9001, "mode": "track", "volume": 1.0, "role": "voice"}},
        {"id": "music", "type": "audio", "start": 0.0, "end": DUR, "props": {"asset_id": 9002, "mode": "track", "volume": 1.0, "gain_db": 0.0, "role": "music"}},
    ]
    assets = {asset_key(9001): str(voice), asset_key(9002): str(music_file)}
    m_mix = float(ebur128(music_file)["i"])
    m_speech = speech_lufs(music_file, spans, work / "music_under_speech.wav")
    report["music"] = {"file": music.name, "source_lufs": m_lufs, "music_in_mix_lufs": m_mix, "voice_lufs": voice_db,
                       "music_under_speech_lufs": m_speech, "voice_minus_music_under_speech_lu": round(voice_db - m_speech, 1),
                       "gap_lu": MUSIC_GAP_LU, "speech_lu": MUSIC_SPEECH_LU,
                       "night_db": MUSIC_NIGHT_DB, "climax_db": CLIMAX_DB, "on": MUSIC_ON}
    report["sfx"] = sfx_report()
    notes: list[str] = []
    # v2: ~150 звуков — слоями ffmpeg не влезает в командную строку Windows (32 К), поэтому звуки сводятся в одну
    # дорожку здесь, с той же подгонкой громкости эффекта под голос (effect_volume), что и у слоёв сервиса.
    sdb = speech_level_db(voice)
    assets[asset_key(9003)] = str(sfx_bus(work / "sfx_bus.wav", sdb, notes))
    report["sfx"]["bus_lufs"] = float(ebur128(work / "sfx_bus.wav")["i"])
    layers.append({"id": "sfx", "type": "audio", "start": 0.0, "end": DUR, "props": {"asset_id": 9003, "mode": "track", "volume": 1.0, "role": "sfx"}})
    pre = work / "mixed.mp4"
    args = build_audio_layers_args(video, pre, layers, assets, DUR, clip_has_audio=False, speech_db=sdb, notes=notes)
    P1._run(args, "сведение")
    P1._run(["ffmpeg", "-y", "-v", "error", "-i", str(pre), "-c:v", "copy", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
             "-c:a", "aac", "-b:a", "192k", "-ar", "48000", str(out)], "громкость")
    report["mix_notes"] = notes


# --------------------------------------------------------------------------- проверки

NUMS = {"2": ["два"], "5": ["пять"], "22": ["два", "плюс", "два"], "52": ["пять", "два"], "53": ["пять", "три"],
        "900": ["девятьсот"], "opus": ["опус"], "fable": ["фейбл"], "3": ["три"]}
UNMASK = {"блть": "блядь", "блять": "блядь"}


def _tokens(text: str) -> list[str]:
    out = []
    for x in text.lower().replace("ё", "е").replace("—", " ").replace("-", " ").split():
        w = re.sub(r"[^а-яa-z0-9]", "", x)
        if w:
            out += NUMS.get(w, [UNMASK.get(w, w)])
    return out


def script_words() -> list[str]:
    """Сценарий как сказан (E.SPOKEN там, где субтитр пишет латиницей/цифрами/со звёздочкой)."""
    return [w for ln in sorted(E.LINES, key=lambda ln: ln[4]) for w in _tokens(E.SPOKEN.get(ln[0], ln[5]))]


def check_words(final: Path, work: Path) -> dict:
    import difflib

    import meme3d_voice as V

    probe = work / "final_check.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(final), "-ac", "1", "-ar", "16000", str(probe)], check=True)
    probe.with_suffix(".words.json").unlink(missing_ok=True)
    heard = [w for w in V.words(probe) if w["t1"] - w["t0"] > 0.02]
    want = script_words()
    got = [w for h in heard for w in _tokens(h["w"])]
    sm = difflib.SequenceMatcher(a=want, b=got, autojunk=False)
    diffs = [(op, " ".join(want[i1:i2]), " ".join(got[j1:j2])) for op, i1, i2, j1, j2 in sm.get_opcodes() if op != "equal"]
    return {"ratio": round(sm.ratio(), 3), "script_words": len(want), "heard_words": len(got), "diffs": diffs, "text": " ".join(w["w"] for w in heard)}


def voice_provenance(work: Path) -> dict:
    issues, per = [], {}
    for lid, take, *_r in E.LINES:
        meta = work / Path(take).with_suffix(".json").name
        info = json.loads(meta.read_text("utf-8")) if meta.is_file() else {}
        want = E.USER_VOICE if E.is_user(lid) else "callum"
        per[lid] = info.get("voice")
        if info.get("voice") != want:
            issues.append(f"{lid}: голос {info.get('voice')}, ждали {want}")
        if info.get("language_code") != "ru":
            issues.append(f"{lid}: language_code {info.get('language_code')}")
    return {"voices": per, "issues": issues}


CONTACT_CHARS = ["claude", "fable"]
CONTACT_TARGETS = ["desk", "desk_front", "keyboard", "laptop", "hand", "claude_dial", "fable_dial", "mug", "bench_seat", "dolly", "st_stage",
                   "claude", "fable", "clock", "window", "window_night", "window_am", "wall_l", "door"]
# Зона кадра: вещь с текстом в своём плане целиком в кадре (x0, y0, x1, y1 в NDC; y вверх). Регулятор — над полосой
# субтитров; экраны-вставки и слайд — целиком в кадре.
FRAME_RULES = {
    "claude_dial": (["n_turn", "n_brain", "c_screw"], (-0.92, -0.5, 0.92, 0.8)),
    # в n2_creep шкала новенькой на спине, камера спереди — её не видно; читаемой она должна быть в финале
    "fable_dial": (["final"], (-0.95, -0.95, 0.95, 0.95)),
    "post": (["post", "post_cu"], (-0.97, -0.97, 0.97, 0.97)),
    "feed": (["feed", "feed2"], (-0.97, -0.97, 0.97, 0.97)),
    "chat": (["chat_ask"], (-0.97, -0.97, 0.97, 0.97)),
    "st_screen": (["slide"], (-0.97, -0.6, 0.97, 0.97)),
    "bench_sign": (["bench"], (-0.95, -0.55, 0.95, 0.85)),
}
# Вещи с надписями в ЛЮБОМ плане: либо целиком в кадре, либо целиком вне его (обрезанная надпись = брак, как
# «ЗАПАСНЫЕ» и «На ступень выше» в v1).
# Слайд до показа (SLIDE_AT) — пустое звёздное небо без надписей: обрезка его краем не брак.
NO_PARTIAL = {"bench_sign": 0.0, "st_screen": E.SLIDE_AT, "post": 0.0, "feed": 0.0, "chat": 0.0}
TEXT_BANDS = {"caps": (0.2, 0.755, 0.8, 0.845), "hook": (0.08, 0.055, 0.92, 0.235), "chip": (0.3, 0.07, 0.7, 0.14)}


def _project(p, cam, fwd, fov, roll=0.0):
    return A9.project(p, cam, fwd, fov=fov)


YAW = {"claude": A.CL_YAW, "fable": 0.0}


def face_boxes(t: float, s: dict, fov: float) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Лица героев в кадре (доли кадра): верхние 2/3 габарита героя спереди. Камера за спиной героя — лица нет."""
    out = []
    for cid, ch in (s.get("characters") or {}).items():
        if not ch.get("shown", True):
            continue
        lo, hi = ch["min"], ch["max"]
        a = math.radians(YAW.get(cid, 0.0))
        c = [(lo[i] + hi[i]) / 2 for i in range(3)]
        if (s["camera"][0] - c[0]) * math.sin(a) + (s["camera"][2] - c[2]) * math.cos(a) < 0:
            continue
        y0 = lo[1] + (hi[1] - lo[1]) * 0.3
        pts = [_project([x, y, z], s["camera"], s["cameraDir"], fov) for x in (lo[0], hi[0]) for y in (y0, hi[1]) for z in (lo[2], hi[2])]
        if any(p[2] <= 0.05 for p in pts):
            continue
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        box = (max(0.0, min(xs)), max(0.0, min(ys)), min(1.0, max(xs)), min(1.0, max(ys)))
        if box[0] < box[2] and box[1] < box[3]:
            out.append((cid, box))
    return out


def shot_at(t: float) -> str:
    for a, b, n in A.SHOTS:
        if a - 1e-6 <= t < b:
            return n
    return A.SHOTS[-1][2]


def text_samples(words: list[dict]) -> list[tuple[float, str]]:
    out = [(0.3, "hook")]
    for _cid, _txt, a, b in CHIPS:
        out.append((round((a + b) / 2, 3), "chip"))
    return out + [(round((w["t0"] + w["t1"]) / 2, 3), "caps") for w in words]


def _groups(bad: list[dict]) -> list[dict]:
    """Проникновения по парам «часть героя → вещь»: сколько кадров, первый/последний, глубина."""
    g: dict = {}
    for b in bad:
        for h in b.get("hits") or ["?"]:
            k = (b["char"], h)
            e = g.setdefault(k, {"char": b["char"], "hit": h, "frames": 0, "t0": b["t"], "t1": b["t"], "depth": 0.0})
            e["frames"] += 1
            e["t1"] = b["t"]
            e["depth"] = max(e["depth"], b["depth"])
    return sorted(g.values(), key=lambda e: -e["frames"])


def scene_checks(render: list[str], words: list[dict], work: Path, chunk: int = 180, only: list[str] | None = None) -> dict:
    """Проникновения мешей (Клод, новенькая) по ВСЕМ кадрам + зона кадра вещей с текстом + субтитры/крючок не на лицах."""
    sp = Path(render[render.index("--spec") + 1])
    spec = json.loads(sp.read_text("utf-8"))
    spec["checks"] = {"contacts": {"chars": CONTACT_CHARS, "targets": CONTACT_TARGETS}, "frame": {"objects": sorted(set(FRAME_RULES) | set(NO_PARTIAL))}}
    chk = work / "scene_checks.json"
    chk.write_text(json.dumps(spec, ensure_ascii=False), "utf-8")
    cmd = list(render)
    cmd[cmd.index("--spec") + 1] = str(chk)
    n = int(round(DUR * FPS))
    frames = [i / FPS for i in range(n)]
    texts = text_samples(caption_shown(words)[0])  # только субтитры, которые реально показаны
    extra = sorted({t for t, _ in texts})
    times = sorted(set([round(t, 7) for t in frames] + extra))
    if only:  # быстрая перепроверка выбранных планов
        times = [t for t in times if shot_at(t) in only]
    bad, worst, fbad, seen = [], {}, [], {}
    for a in range(0, len(times), chunk):
        ts = times[a:a + chunk]
        r = P1._run([*cmd, "--inspect-list", ",".join(f"{t:.7f}" for t in ts)], "проверка сцены")
        for s in json.loads(r.stdout.strip().splitlines()[-1])["inspect"]:
            t = round(s["t"], 3)
            seen[t] = {"camera": s["camera"], "cameraDir": s["cameraDir"], "characters": s.get("characters")}
            for cid, c in (s.get("contacts") or {}).items():
                if c["points"]:
                    bad.append({"t": t, "char": cid, **c})
                    if c["depth"] > worst.get(cid, {}).get("depth", -1):
                        worst[cid] = {"t": t, **c}
            name = shot_at(s["t"])
            for oid, f in (s.get("frame") or {}).items():
                if oid in NO_PARTIAL and s["t"] >= NO_PARTIAL[oid] and f.get("shown") and not f.get("behind"):
                    x0, y0, x1, y1 = f["ndc"]
                    overlaps = x1 > -1 and x0 < 1 and y1 > -1 and y0 < 1
                    full = x0 >= -1.0 and y0 >= -1.0 and x1 <= 1.0 and y1 <= 1.0
                    if overlaps and not full:
                        fbad.append({"t": t, "obj": oid, "shot": name, "ndc": f["ndc"], "partial": True})
                if oid not in FRAME_RULES:
                    continue
                shots, safe = FRAME_RULES[oid]
                if name not in shots or not f.get("shown"):
                    continue
                x0, y0, x1, y1 = f["ndc"]
                inside = not f.get("behind") and x0 >= safe[0] and y0 >= safe[1] and x1 <= safe[2] and y1 <= safe[3]
                if not inside:
                    fbad.append({"t": t, "obj": oid, "shot": name, "ndc": f["ndc"], "behind": f.get("behind")})
    over = []
    for t, band in texts:
        s = seen.get(round(t, 3))
        if not s:
            continue
        fov = A.FOV.get(shot_at(t), 34.0)
        for cid, fb in face_boxes(t, s, fov):
            bx0, by0, bx1, by1 = TEXT_BANDS[band]
            ox, oy = min(bx1, fb[2]) - max(bx0, fb[0]), min(by1, fb[3]) - max(by0, fb[1])
            if ox > 0 and oy > 0.01:
                over.append({"t": t, "band": band, "char": cid, "shot": shot_at(t), "face": [round(v, 3) for v in fb], "overlap_y": round(oy, 3)})
    res = {"frames": n, "contact_frames_bad": len({b["t"] for b in bad}), "contact_worst": worst, "frame_bad": len({b["t"] for b in fbad}),
           "frame_bad_shots": sorted({(b["obj"], b["shot"]) for b in fbad}), "text_over_face": over, "text_samples": len(texts),
           "contact_groups": _groups(bad), "bad": bad[:200], "frame_bad_list": fbad[:200]}
    res["bad_total"] = res["contact_frames_bad"] + res["frame_bad"] + len(over)
    (work / ("checks_partial.json" if only else "checks.json")).write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    return res


# --------------------------------------------------------------------------- выпуск


def release(render: list[str], work: Path, out_dir: Path, name: str, words: list[dict], voice: Path, *, skip_render: bool = False) -> int:
    report: dict = {}
    raw = work / "scene.mp4"
    if not skip_render:
        # Кусками по ~11 с, каждый — свежим браузером: в одном длинном прогоне (44 с) после ~24 с чернели
        # холст-текстуры (бирки, табличка, циферблат «МОЗГИ»).
        t0 = time.time()
        n = int(round(DUR * FPS))
        cuts = list(range(0, n, 333)) + [n]
        segs, info = [], []
        for i, (fa, fb) in enumerate(zip(cuts, cuts[1:])):
            A.wait_commit(4.0)
            seg = work / f"scene_seg{i}.mp4"
            r = P1._run([*render, "--out", str(seg), "--crf", "14", "--frames", f"{fa}:{fb}", "--timeout", "4000"], f"рендер {fa}:{fb}")
            info.append(json.loads(r.stdout.strip().splitlines()[-1]))
            segs.append(seg)
        lst = work / "scene_segs.txt"
        lst.write_text("".join(f"file '{x.as_posix()}'" + chr(10) for x in segs), "utf-8")
        P1._run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(raw)], "склейка кусков")
        report["render"] = info
        report["render_sec"] = round(time.time() - t0, 1)
    capped = work / "caps.mp4"
    captions(raw, words, capped, work)
    mixed = work / "final_mix.mp4"
    mix(capped, voice, mixed, work, report)
    final, tg = out_dir / f"{name}.mp4", out_dir / f"{name}_tg.mp4"
    A9.encode(mixed, final, tg, work, dur=DUR)
    rep_dir = out_dir / f"{name}_check"
    rep_dir.mkdir(parents=True, exist_ok=True)
    times = [round(a0 + (b0 - a0) / 2, 2) for a0, b0, _ in A.SHOTS]
    P1.frame_sheet(final, times, [f"{t:.1f}s {n}" for t, (_, _, n) in zip(times, A.SHOTS)], rep_dir / "contact_sheet.jpg", cols=7)
    x = P1.decode(voice)
    report.update({
        "video": str(final), "tg": str(tg),
        "size_mb": round(final.stat().st_size / 2**20, 2),
        "tg_mb": round(tg.stat().st_size / 2**20, 2),
        "duration": DUR, "shots": len(A.SHOTS),
        "caption_check": str(A6.caption_check(final, caption_shown(words)[0], rep_dir)),
        "captions_hidden_on_screen_text": caption_shown(words)[1],
        "whisper": check_words(final, work),
        "voice_joins": A9.voice_joins(x, lines=E.LINES),
        "voice_provenance": voice_provenance(work),
        "overlay_share": overlay_share(),
    })
    report["sub_sync"] = {"claude": A8.sub_sync([w for w in words if w.get("s") != "B"], work),
                          "user": A8.sub_sync([w for w in words if w.get("s") == "B"], work)}
    checks = work / "checks.json"
    if checks.is_file():
        c = json.loads(checks.read_text("utf-8"))
        report["scene_checks"] = {k: v for k, v in c.items() if k not in ("bad", "frame_bad_list")}
    (rep_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1)[:6000])
    return 0
