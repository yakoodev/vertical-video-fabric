"""Игра ведущей по словам голоса: фразы → жесты, эмоции, кивки, наклоны, взгляд, моргание, дыхание.

Чистый Python без моделей. Числа и правила — с одобренного гайда 14 (``timing.py``): жестов мало (руки по умолчанию
опущены, не чаще одного за ``GESTURE_EVERY`` секунд), широкая улыбка глазами — короткая, дальше обычная; поза головы
меняется на каждом смысловом куске, вдохи — в паузах между фразами. Один и тот же текст даёт одну и ту же игру (зерно
случайности — от слов): перерендер не меняет ведущую.

Свои жесты и эмоции (``gestures`` / ``emotions``) заменяют автоматические целиком. ``at`` — секунда голоса или слово
реплики («привет»; второе такое — «привет#2»).

Готовое задание сцены (``build``) читает tools/presenter/blender_hero.py::

    {"size", "cam_v", "samples_v", "total", "lips": [[A,I,U,E,O], …], "talk": […], "gestures": [{k,a,b,side,wag?}],
     "emotions": [{k,a,b,w}], "nods", "acts", "look", "blinks", "breath", "ears", "gaze"}
"""

from __future__ import annotations

import random
import re
import zlib
from typing import Any

FPS = 30
STEP = 2  # кадры «на двойках», как одобрено
GESTURES = ("Wave", "Open", "Peace", "Point", "Shrug", "Fist")
EMOTIONS = ("happy", "smile", "surprise", "smirk", "sad", "angry")
SIDES = ("R", "L", "B")
GESTURE_SEC = 1.6
GESTURE_MIN, GESTURE_MAX = 0.55, 6.0
EMOTION_SEC = 1.8
GESTURE_EVERY = 14.0  # авто: не чаще одного жеста за столько секунд
PHRASE_GAP, PHRASE_MAX = 0.45, 9.0
CHUNK_GAP, CHUNK_MIN, CHUNK_MAX = 0.18, 0.9, 2.6

# Кадрирование: ортокамера, ``cam_v`` — центр (x, z) и ширина кадра в метрах. guide — кадр гайда 14 (по пояс, руки с
# жестами внутри), square — то же без полей по бокам.
FRAMINGS: dict[str, dict[str, Any]] = {
    "guide": {"size": [1300, 1000], "cam_v": [-0.0517, 1.395, 0.86667]},
    "square": {"size": [1000, 1000], "cam_v": [-0.0517, 1.395, 0.66667]},
}
DEFAULT_FRAMING = "guide"


class CueError(ValueError):
    """Не тот жест, эмоция или слово-якорь."""


# --------------------------------------------------------------------------- слова → звучание, фразы, куски

_HUNDREDS = "сто двести триста четыреста пятьсот шестьсот семьсот восемьсот девятьсот".split()
_THOUSANDS = {1: "одна", 2: "две"}


def _number(n: int) -> list[str]:
    from app.voice_asr import expand

    if n >= 1_000_000:
        return [w for d in str(n) for w in expand(d)]
    out: list[str] = []
    if n >= 1000:
        k = n // 1000
        head = _number(k)
        if k % 100 not in (11, 12) and k % 10 in _THOUSANDS:
            head[-1] = _THOUSANDS[k % 10]
        tail = "тысяч" if 10 < k % 100 < 20 or k % 10 in (0, 5, 6, 7, 8, 9) else "тысяча" if k % 10 == 1 else "тысячи"
        out += ([] if k == 1 else head) + [tail]
        n %= 1000
        if not n:
            return out
    if n >= 100:
        out.append(_HUNDREDS[n // 100 - 1])
        n %= 100
        if not n:
            return out
    return out + expand(str(n))


def spoken(word: Any) -> str:
    """Слово → как звучит по-русски, для рта: «2014» → «две тысячи четырнадцать», «OBS» → «обс»."""
    from app.voice_asr import expand

    text = re.sub(r"\d+", lambda m: " " + " ".join(_number(int(m.group()))) + " ", str(word or ""))
    # Ё сохраняем: рот у «ё» — «о» (expand сводит её к «е»).
    return " ".join(part if re.fullmatch(r"[а-яё]+", part) else " ".join(expand(part))
                    for part in re.findall(r"[а-яё]+|[a-z]+|%", text.lower()))


def clean_words(words: Any, total: float) -> list[dict]:
    """Слова с временем по порядку, внутри ``0…total``; без текста и без длины — прочь."""
    out = []
    for w in words or []:
        text = str((w or {}).get("word") or "").strip()
        try:
            a, b = float(w["start"]), float(w["end"])
        except (KeyError, TypeError, ValueError):
            continue
        a, b = max(0.0, a), min(total, b)
        if text and b - a > 0.005:
            out.append({"word": text, "start": round(a, 3), "end": round(b, 3)})
    return sorted(out, key=lambda w: w["start"])


def phrases(words: list[dict]) -> list[dict]:
    """Слова → фразы ``{a, b, text, say, words}``: граница — пауза ``PHRASE_GAP``, конец предложения или длина."""
    groups: list[list[dict]] = []
    for w in words:
        prev = groups[-1][-1] if groups else None
        gap = w["start"] - prev["end"] if prev else 0.0
        ended = bool(prev and re.search(r"[.!?…]$", prev["word"]) and gap > 0.05)
        if prev is None or gap >= PHRASE_GAP or ended or w["end"] - groups[-1][0]["start"] > PHRASE_MAX:
            groups.append([])
        groups[-1].append(w)
    return [{"a": g[0]["start"], "b": max(w["end"] for w in g), "text": " ".join(w["word"] for w in g),
             "say": " ".join(filter(None, (spoken(w["word"]) for w in g))), "words": g} for g in groups]


def chunks(phrase: dict) -> list[dict]:
    """Смысловые куски фразы (на них меняется поза): запятая или заминка, не короче ``CHUNK_MIN``."""
    out: list[list[dict]] = [[]]
    for w in phrase["words"]:
        cur = out[-1]
        if cur:
            length = cur[-1]["end"] - cur[0]["start"]
            split = re.search(r"[,;:—–]$", cur[-1]["word"]) or w["start"] - cur[-1]["end"] >= CHUNK_GAP
            if (split and length >= CHUNK_MIN) or length >= CHUNK_MAX:
                out.append([])
        out[-1].append(w)
    return [{"a": g[0]["start"], "b": g[-1]["end"], "words": g} for g in out if g]


# --------------------------------------------------------------------------- жесты и эмоции

_GREET = re.compile(r"\b(привет\w*|здравствуй\w*|пока[- ]пока|всем пока|до встречи|до связи|увидимся)\b")
_UNSURE = re.compile(r"\b(не знаю|непонятно|без понятия|увы|к сожалению|не получ\w*|не работа\w*)\b")
_SHOW = re.compile(r"\b(смотри\w*|вот так|вот здесь|вот тут|ссылк\w*|обрати внимание)\b")
_WIN = re.compile(r"\b(готово|получилось|ура|победа|всё работает|все работает)\b")
_BAD = re.compile(r"\b(не знаю|увы|к сожалению|жаль|проблем\w*|слома\w*|не получ\w*|не работа\w*|молчит)\b")


def _word_time(words: list[dict], anchor: str) -> dict:
    """«привет» → первое такое слово, «привет#2» — второе."""
    text, _, number = str(anchor).partition("#")
    key = re.sub(r"[^\w]", "", text.lower().replace("ё", "е"))
    nth = int(number) if number.isdigit() and int(number) > 0 else 1
    hits = [w for w in words if key and re.sub(r"[^\w]", "", w["word"].lower().replace("ё", "е")).startswith(key)]
    if len(hits) < nth:
        raise CueError(f"слова «{anchor}» в голосе нет — at: секунда или слово из речи")
    return hits[nth - 1]


def _span(cue: dict, words: list[dict], total: float, default: float, shortest: float, longest: float) -> tuple[float, float]:
    at = cue.get("at", cue.get("a"))
    if at in (None, ""):
        raise CueError("у жеста и эмоции нужен at — секунда голоса или слово")
    try:
        a = float(at)
    except (TypeError, ValueError):
        a = _word_time(words, str(at))["start"] - 0.1
    end = cue.get("end", cue.get("b"))
    try:
        b = float(end) if end not in (None, "") else a + float(cue.get("dur") or default)
    except (TypeError, ValueError) as exc:
        raise CueError("dur и end — секунды") from exc
    if a >= total or a < -2:
        raise CueError(f"at {a:.2f} с вне голоса (длина {total:.2f} с)")
    return round(a, 3), round(a + min(longest, max(shortest, b - a)), 3)


def norm_gestures(cues: Any, words: list[dict], total: float) -> list[dict]:
    out = []
    for cue in cues or []:
        if not isinstance(cue, dict):
            raise CueError("gestures — список {gesture, at, dur?, side?}")
        name = str(cue.get("gesture") or cue.get("k") or "").strip().capitalize()
        if name not in GESTURES:
            raise CueError(f"жест {name or cue!r} не знаю — {', '.join(GESTURES)}")
        side = str(cue.get("side") or ("B" if name == "Shrug" else "R")).upper()[:1]
        if side not in SIDES:
            raise CueError("side — R (правая), L (левая) или B (обе)")
        a, b = _span(cue, words, total, GESTURE_SEC, GESTURE_MIN, GESTURE_MAX)
        for s in "RL" if side == "B" else side:
            out.append({"k": name, "a": a, "b": b, "side": s, **({"wag": 1} if cue.get("wag") else {})})
    return no_overlap(out)


def no_overlap(gestures: list[dict]) -> list[dict]:
    """Жесты одной руки не накладываются: прошлый кончается, где начался следующий; огрызок выбрасываем."""
    out = []
    for side in "RL":
        mine = sorted((dict(g) for g in gestures if g["side"] == side), key=lambda g: g["a"])
        for x, y in zip(mine, mine[1:]):
            x["b"] = min(x["b"], y["a"])
        out += [g for g in mine if g["b"] - g["a"] >= GESTURE_MIN - 1e-6]
    return sorted(out, key=lambda g: (g["a"], g["side"]))


def _happy(a: float, b: float, w: float = 1.0) -> list[dict]:
    """Улыбка глазами — коротко, дальше обычная."""
    if b - a <= 1.5:
        return [{"k": "happy", "a": round(a, 3), "b": round(b, 3), "w": w}]
    return [{"k": "smile", "a": round(a + 1.1, 3), "b": round(b, 3), "w": 1},
            {"k": "happy", "a": round(a, 3), "b": round(a + 1.4, 3), "w": w}]


def norm_emotions(cues: Any, words: list[dict], total: float) -> list[dict]:
    out: list[dict] = []
    for cue in cues or []:
        if not isinstance(cue, dict):
            raise CueError("emotions — список {emotion, at, dur?, w?}")
        name = str(cue.get("emotion") or cue.get("k") or "").strip().lower()
        if name not in EMOTIONS:
            raise CueError(f"эмоцию {name or cue!r} не знаю — {', '.join(EMOTIONS)}")
        a, b = _span(cue, words, total, EMOTION_SEC, 0.4, 600.0)
        try:
            w = max(0.1, min(1.0, float(cue.get("w") or 1)))
        except (TypeError, ValueError) as exc:
            raise CueError("w — сила эмоции 0.1…1") from exc
        out += _happy(a, b, w) if name == "happy" else [{"k": name, "a": a, "b": b, "w": w}]
    return sorted(out, key=lambda e: e["a"])


def auto_gestures(ph: list[dict], total: float) -> list[dict]:
    """Немного жестов по словам: приветствие и прощание — взмах, показ — палец, развести руками, победа — кулак.
    Нет слова-повода — раскрытая ладонь на длинной фразе, не чаще одного за ``GESTURE_EVERY``."""
    out: list[dict] = []
    last = -GESTURE_EVERY / 2
    for p in ph:
        text = p["text"].lower()
        hello = _GREET.search(text)
        if p["a"] - last < (4.0 if hello else GESTURE_EVERY):
            continue
        for rx, name, side in ((_GREET, "Wave", "R"), (_UNSURE, "Shrug", "B"), (_SHOW, "Point", "R"), (_WIN, "Fist", "R")):
            hit = rx.search(text)
            if hit:
                word = p["words"][min(len(p["words"]) - 1, text[:hit.start()].count(" "))]
                a = word["start"] - 0.15
                break
        else:
            if p["b"] - p["a"] < 1.8:
                continue
            name, side = "Open", "L" if len(out) % 2 else "R"
            a = p["a"] + 0.25
        b = min(total, max(a + 1.1, min(a + (2.2 if name == "Wave" else 1.8), p["b"] + 0.3)))
        for s in "RL" if side == "B" else side:
            out.append({"k": name, "a": round(a, 3), "b": round(b, 3), "side": s})
        last = p["a"]
    return no_overlap(out)


def auto_emotions(ph: list[dict], rnd: random.Random) -> list[dict]:
    """Доброжелательное лицо: восклицание — радость, вопрос — удивление или усмешка, «увы» — грусть, иначе через
    фразу лёгкая улыбка."""
    out: list[dict] = []
    calm = 0
    for p in ph:
        text, a, b = p["text"].lower(), p["a"], p["b"]
        if _BAD.search(text):
            out.append({"k": "sad", "a": a, "b": b, "w": 0.6})
        elif text.endswith("!"):
            out += _happy(a, b)
        elif text.endswith("?"):
            out.append({"k": rnd.choice(("surprise", "smirk")), "a": a, "b": b, "w": 0.55})
        else:
            calm += 1
            if calm % 2:
                out.append({"k": "smile", "a": a, "b": b, "w": 0.7})
    return out


# --------------------------------------------------------------------------- сборка


def build(words: list[dict], total: float, lips: Any, talk: Any, *, framing: str = DEFAULT_FRAMING,
          gestures: Any = "auto", emotions: Any = "auto", samples: int = 20) -> dict:
    """Задание сцены. ``words`` — ``clean_words``; ``lips``/``talk`` — кривые рта на ``frames(total)`` кадрах."""
    if framing not in FRAMINGS:
        raise CueError(f"framing — {', '.join(FRAMINGS)}")
    ph = phrases(words)
    rnd = random.Random(zlib.crc32(" ".join(w["word"] for w in words).encode("utf-8")))
    pick = {"gestures": lambda: auto_gestures(ph, total), "emotions": lambda: auto_emotions(ph, rnd)}

    def chosen(name: str, value: Any, norm: Any) -> list[dict]:
        if value in (None, "", "auto"):
            return pick[name]()
        if value == "none":
            return []
        if not isinstance(value, list):
            raise CueError(f"{name} — auto, none или список")
        return norm(value, words, total)

    faces = chosen("emotions", emotions, norm_emotions)
    hands = chosen("gestures", gestures, norm_gestures)
    parts = [c for p in ph for c in chunks(p)]
    acts = _acts(parts, faces, rnd)
    return {**FRAMINGS[framing], "samples_v": int(samples), "total": round(total, 3), "gestures": hands,
            "emotions": faces, "lips": [[round(float(v), 3) for v in row] for row in lips],
            "talk": [round(float(v), 3) for v in talk], "breath": _breath(ph, total), "acts": acts,
            "look": _look(acts, total, rnd), "blinks": _blinks(total, rnd), "nods": _nods(parts, rnd),
            "ears": [a[0] for a in acts[2::3]], "gaze": []}


def frames(total: float, fps: int = FPS) -> int:
    return max(1, round(total * fps))


def _acts(parts: list[dict], faces: list[dict], rnd: random.Random) -> list[list[float]]:
    """Позы на кусках: ``[t, голова поворот/наклон/кивок, корпус поворот/наклон, сдвиг]`` — не чаще раза в 1.25 с."""
    out: list[list[float]] = []
    side = 1
    for c in parts:
        if out and c["a"] - out[-1][0] < 1.25:
            continue
        side = -side if rnd.random() < .8 else side
        mood = {e["k"] for e in faces if e["a"] <= c["a"] + .3 < e["b"]}
        pitch = rnd.uniform(-2.5, 2.5)
        pitch = 3.5 if "angry" in mood else -4.5 if "surprise" in mood else 5 if "sad" in mood else pitch
        out.append([round(c["a"] - .12, 3), round(side * rnd.uniform(3, 8), 1), round(side * rnd.uniform(1.5, 6), 1),
                    round(pitch * .85, 1), round(side * rnd.uniform(2, 6), 1), round(-side * rnd.uniform(.8, 3), 1),
                    round(side * rnd.uniform(.004, .014), 4)])
    return out or [[0.0, 3.0, 2.0, 0.0, 2.0, -1.0, 0.005]]


def _look(acts: list[list[float]], total: float, rnd: random.Random) -> list[list[float]]:
    """Глаза опережают поворот головы и возвращаются в камеру; между позами — мелкие взгляды."""
    out: list[list[float]] = []
    for a in acts:
        out += [[round(a[0] - .05, 3), round(a[1] / 26, 2), 0], [round(a[0] + rnd.uniform(.3, .5), 3), 0, 0]]
    t = 1.4
    while t < total:
        out += [[round(t, 2), round(rnd.uniform(-.3, .3), 2), round(rnd.uniform(-.1, .22), 2)],
                [round(t + rnd.uniform(.25, .6), 2), 0, 0]]
        t += rnd.uniform(1.6, 3.8)
    return sorted(out)


def _breath(ph: list[dict], total: float) -> list[float]:
    """Вдохи — в паузах между фразами, не чаще раза в 2.4 с."""
    out, last = [0.05], -9.0
    for p in ph[1:]:
        if p["a"] - last >= 2.4 and p["a"] > 0.5:
            out.append(round(p["a"] - .03, 3))
            last = p["a"]
    if ph and ph[-1]["b"] + .55 > out[-1]:
        out.append(round(ph[-1]["b"] + .55, 3))
    return out


def _blinks(total: float, rnd: random.Random) -> list[float]:
    out, t = [], 2.0
    while t < total:
        out.append(round(t, 2))
        t += rnd.uniform(1.9, 4.4)
    return out


def _nods(parts: list[dict], rnd: random.Random) -> list[dict]:
    """Кивок на самом длинном слове куска, не чаще раза в 2.2 с."""
    out: list[dict] = []
    for c in parts:
        word = max(c["words"], key=lambda w: (w["end"] - w["start"]) * (len(w["word"]) > 3))
        t = round(word["start"] + .12, 3)
        if len(word["word"]) > 3 and (not out or t - out[-1]["t"] >= 2.2):
            out.append({"t": t, "k": rnd.choice([.5, .8, 1])})
    return out
