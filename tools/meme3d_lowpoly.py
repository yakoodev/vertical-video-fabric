"""Мем «Лоу-поли Клодик» — ремейк объяснялки «How to make low poly videos with Claude» (реф video_45314, енот на
three.js): шесть правил лоу-поли, и каждое применяется к Клодику вживую. Он начинает гладким глянцевым («Я что,
мыльница?»), дальше по правилу: плоские грани и ~180 треугольников → лицо и корпус текстурой 64 px → кадр 270×480 без
сглаживания → вершины к сетке, дрожь и дизеринг 15-битного цвета → разрез (внутри пусто: «А где мои веса?») → новая
поза на каждую фразу («Я что, всё время стоял столбом?»). Крючок — готовый лоу-поли Клодик в первые 3 с.

Здесь — реплики (пробы callum, синтез — meme3d_lowpoly_voice.py), сборка голосовой дорожки (сжатие пауз внутри
реплик, темп), моменты (смены вида, разрез, позы), виды по времени (STAGES) и декорации; хореография, камера и
рендер по виду — meme3d_lowpoly_anim.py; подписи, звук, листы и выпуск — meme3d_lowpoly_mix.py.

Ролик рендерится кусками: у каждого вида своя сцена (материалы, разрешение, дрожь — вещи всего кадра), а хореография,
камера и время — общие; куски склеиваются по кадрам ровно на сменах вида (там же склейка плана и удар).
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import meme3d_lowpoly_voice as VO  # noqa: E402

T1, T2 = VO.T1, VO.T2
REF = Path(r"C:\Users\Yakoo\.claude\tg\media\video_45314.mp4")
SR = 48000
FPS = 30
TEMPO = 1.1  # голос чуть быстрее пробы: ролик в 45–50 с, темп канала
SQUEEZE_MIN, SQUEEZE_TO = 0.2, 0.14  # паузы внутри реплики длиннее — сжимаются до …, с

# --------------------------------------------------------------------------- реплики
# (id, проба, начало, конец в пробе, текст субтитров, пауза после, с). Границы — по тишине проб (silencedetect −38 дБ,
# d 0.12 с) с запасом ~0.03 с. Субтитры — текст сценария; числа цифрами там, где Whisper слышит их одним словом.
LINES = [
    ("hook", T1, 0.00, 3.04, "Шесть правил — и лоу-поли с Клодом готово.", 0.3),
    ("prompt", T1, 3.45, 6.25, "Пишем: сделай объяснялку про Клодика.", 0.55),
    ("soap", T1, 6.53, 8.48, "Фу. Я что, мыльница?", 0.3),
    ("r1", T1, 8.90, 12.24, "Раз: 300 треугольников, плоские грани.", 0.15),
    ("r1c", T1, 12.58, 15.13, "Ай. Об меня теперь можно порезаться.", 0.3),
    ("r2", T1, 15.51, 18.78, "Два: текстуры — 64 пикселя.", 0.15),
    ("r2c", T1, 19.10, 21.62, "Глаза и так квадратные. Куда ещё?!", 0.3),
    ("r3", T1, 22.06, 25.69, "Три: кадр 270 на 480.", 0.15),
    ("r3c", T1, 26.02, 28.72, "Меня будто десять раз переслали в WhatsApp.", 0.3),
    ("r4", T2, 0.00, 4.10, "Четыре: вершины — к сетке, плюс дизеринг.", 0.15),
    ("r4c", T2, 4.55, 8.20, "Я дрожу. Это не баг, это девяносто восьмой.", 0.3),
    ("r5", T2, 8.71, 11.37, "Пять: что объясняешь — разрежь.", 0.55),
    ("r5c", T2, 11.83, 14.08, "Подожди… я пустой внутри?!", 0.2),
    ("r5w", T2, 14.49, 15.57, "А где мои веса?", 0.35),
    ("r6", T2, 16.02, 19.76, "Шесть… Стоп. Я что, всё время стоял столбом?", 0.2),
    ("r6p", T2, 20.14, 22.41, "Новая поза — на каждую фразу.", 0.15),
    ("r6c", T2, 22.87, 25.11, "Вот. Так. И вот так!", 0.35),
    ("outro", T2, 25.51, 28.30, "Теперь подставь своё. Только меня не заменяй.", 0.0),
]
START = 0.2
TAIL = 1.0


def _silences(x, rate: int = 100, thr_db: float = -38.0) -> list[tuple[float, float]]:
    """Тихие отрезки (с) по RMS окон 10 мс ниже порога."""
    import numpy as np

    hop = SR // rate
    n = len(x) // hop
    rms = np.sqrt(np.mean(x[:n * hop].reshape(n, hop) ** 2, axis=1) + 1e-12)
    quiet = 20 * np.log10(rms) < thr_db
    out, i = [], 0
    while i < n:
        if quiet[i]:
            j = i
            while j < n and quiet[j]:
                j += 1
            out.append((i / rate, j / rate))
            i = j
        else:
            i += 1
    return out


def _tempo(seg, factor: float, work: Path, tag: str):
    """Темп без смены высоты (ffmpeg atempo)."""
    import subprocess

    import meme3d_pilot as P1

    if abs(factor - 1) < 1e-3:
        return seg
    a, b = work / f"_t_{tag}_in.wav", work / f"_t_{tag}_out.wav"
    P1.write_wav(a, seg)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(a), "-af", f"atempo={factor}", "-ar", str(SR), "-ac", "1", str(b)], check=True)
    y = P1.decode(b)
    a.unlink()
    b.unlink()
    return y


def assemble(work: Path) -> dict:
    """Реплики проб → дорожка ролика: паузы внутри реплики длиннее SQUEEZE_MIN сжимаются, темп TEMPO, реплики подряд с
    паузами из LINES. Слова Whisper проб переносятся тем же отображением времени. Пишет work/voice.wav и
    work/timeline.json: {lines: [{id, text, start, end, heard}], duration}."""
    import numpy as np

    import meme3d_pilot as P1

    takes = {}
    for _lid, take, *_r in LINES:
        if take not in takes:
            takes[take] = (P1.decode(work / take), json.loads((work / take).with_suffix(".words.json").read_text("utf-8")))
    fade = int(0.012 * SR)
    pieces, lines = [], []
    t = START
    for lid, take, a, b, text, gap in LINES:
        src, heard = takes[take]
        seg = src[int(a * SR):int(b * SR)].copy()
        # Карта времени: оставленные куски [(s0, s1)] в секундах отрезка.
        keep, cur = [], 0.0
        for s0, s1 in _silences(seg):
            if s0 <= 0.02 or s1 >= len(seg) / SR - 0.02 or s1 - s0 < SQUEEZE_MIN:
                continue
            m = (s0 + s1) / 2
            keep.append((cur, m - SQUEEZE_TO / 2))
            cur = m + SQUEEZE_TO / 2
        keep.append((cur, len(seg) / SR))
        parts = [seg[int(k0 * SR):int(k1 * SR)] for k0, k1 in keep]
        for p in parts[1:]:
            k = min(len(p), int(0.006 * SR))
            if k:
                p[:k] *= np.linspace(0, 1, k)
        sq = np.concatenate(parts)

        def tmap(x: float, keep=keep) -> float:
            out = 0.0
            for k0, k1 in keep:
                if x <= k0:
                    break
                out += min(x, k1) - k0
            return out / TEMPO

        y = _tempo(sq, TEMPO, work, lid)
        y[:fade] *= np.linspace(0, 1, fade)
        y[-fade:] *= np.linspace(1, 0, fade)
        dur = len(y) / SR
        got = [w for w in heard if a - 0.12 <= (w["t0"] + w["t1"]) / 2 <= b + 0.05]
        hw = [{**w, "t0": round(t + tmap(max(w["t0"], a) - a), 3), "t1": round(t + tmap(min(w["t1"], b) - a), 3)} for w in got]
        lines.append({"id": lid, "text": text, "start": round(t, 3), "end": round(t + dur, 3), "heard": hw})
        pieces.append((t, y))
        t += dur + gap
    duration = round(math.ceil((t + TAIL) * 15) / 15, 3)
    out = np.zeros(int(duration * SR), dtype=np.float32)
    for t0, y in pieces:
        k = int(t0 * SR)
        out[k:k + len(y)] += y[:len(out) - k]
    P1.write_wav(work / "voice.wav", out)
    tl = {"lines": lines, "duration": duration}
    (work / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False, indent=1), "utf-8")
    return tl


def load(work: Path) -> dict:
    p = work / "timeline.json"
    return json.loads(p.read_text("utf-8")) if p.is_file() else assemble(work)


# --------------------------------------------------------------------------- моменты и виды


def on_grid(t: float) -> float:
    """На сетку 1/15 с (шаг «на двойках»), с усечением вниз — склейка не на 2-м кадре позы."""
    return math.floor(round(t * 15, 6)) / 15


class Beats:
    """Моменты ролика из разметки голоса (всё — секунды ролика)."""

    def __init__(self, tl: dict):
        self.tl = tl
        self.L = {ln["id"]: ln for ln in tl["lines"]}
        self.dur = tl["duration"]
        w = lambda lid, i: self.L[lid]["heard"][i]["t0"]  # noqa: E731
        # Смена вида — на слове после номера правила («Раз: | триста…»), на сетке 1/15 с.
        self.appear = on_grid(self.L["prompt"]["end"] + 0.12)  # гладкий Клодик появляется после промпта
        self.S0 = on_grid(self.L["prompt"]["start"] - 0.1)  # с промпта — сцена гладкого вида
        self.T1 = on_grid(w("r1", 1) - 0.04)
        self.T2 = on_grid(w("r2", 1) - 0.04)
        self.T3 = on_grid(w("r3", 1) - 0.04)
        self.T4 = on_grid(w("r4", 1) - 0.04)
        self.wire0 = on_grid(self.L["r1"]["start"])  # густая сетка гладкого — с «Раз»
        self.CUT = on_grid(self.L["r5"]["end"] + 0.05)  # «разрежь» — чик
        self.CLOSE = on_grid(self.L["r6"]["start"] - 0.02)  # «Шесть…» — половинки схлопываются
        self.STIFF = on_grid(self.L["r6"]["heard"][2]["t0"])  # «Я что, всё время стоял столбом?» — оглядывает себя
        # Позы — на каждой фразе: «Новая поза | на каждую фразу», «Вот. | Так. | И вот так!», финал.
        p = self.L["r6p"]["heard"]
        c = self.L["r6c"]["heard"]
        o = self.L["outro"]["heard"]
        self.POSES = [on_grid(p[0]["t0"] - 0.05), on_grid(p[2]["t0"] - 0.05), on_grid(c[0]["t0"] - 0.05), on_grid(c[1]["t0"] - 0.05),
                      on_grid(c[2]["t0"] - 0.05), on_grid(o[0]["t0"] - 0.05), on_grid(o[3]["t0"] - 0.05)]

    def stages(self) -> list[tuple[float, float, str]]:
        """Куски ролика: (t0, t1, вид). Крючок — уже готовый лоу-поли Клодик (вид s4)."""
        b = [(0.0, self.S0, "s4"), (self.S0, self.T1, "s0"), (self.T1, self.T2, "s1"), (self.T2, self.T3, "s2"), (self.T3, self.T4, "s3"),
             (self.T4, self.dur, "s4")]
        return [(round(a, 4), round(c, 4), n) for a, c, n in b]


# Вид по номеру: что включено (накопительно, как в правилах).
STAGE_LOOK = {
    "s0": {"poly": "smooth", "tex": 0, "pixel": 0, "psx": False, "wire": True},
    "s1": {"poly": "low", "tex": 0, "pixel": 0, "psx": False, "wire": True},
    "s2": {"poly": "low", "tex": 64, "pixel": 0, "psx": False, "wire": False},
    "s3": {"poly": "low", "tex": 64, "pixel": 4, "psx": False, "wire": False},
    "s4": {"poly": "low", "tex": 64, "pixel": 4, "psx": True, "wire": False},
}
TRIS = {"smooth": 17460, "low": 180}  # треугольников у Клодика (critter.ts: RoundedBox 10/6 сегментов vs фаска + коробки)


def environment(stage: str) -> dict:
    """Окружение вида: s0 — «дорогой» рендер (сглаживание, мягкие тени, глубина резкости), s1+ — плоские грани
    (matstyle psx без дрожи), s3+ — крупный пиксель 270×480, s4 — дрожь вершин, аффинные текстуры, 15-битный цвет."""
    L = STAGE_LOOK[stage]
    env: dict = {"toneMapping": "neutral", "exposure": 1.0,
                 "post": {"ao": 0.8 if stage == "s0" else 0, "bloom": {"strength": 0.18, "radius": 0.4, "threshold": 0.9}, "vignette": 0.18, "grain": 0.0,
                          "ca": 0.0, "dof": stage == "s0", "grade": {"saturation": 1.1, "contrast": 1.04}}}
    if L["poly"] == "low":
        ms = {"kind": "psx", "flat": True, "snap": 0, "jitter": 0, "affine": 0, "subdivide": 0, "texRes": 0, "animFps": 0, "camFps": 0}
        if L["tex"]:
            ms.update({"texRes": L["tex"], "affine": 0.6, "subdivide": 1})
        if L["psx"]:
            ms.update({"snap": 110, "jitter": 0.014, "jitterCell": 2.2, "affine": 1, "animFps": 15})
        env["matstyle"] = ms
    st: dict = {}
    if L["pixel"]:
        st["pixel"] = L["pixel"]
    if L["psx"]:
        st.update({"posterize": 32, "dither": 1})
    if st:
        env["stylize"] = st
    return env


def quality(stage: str) -> dict:
    s0 = stage == "s0"
    return {"shadows": True, "shadowSize": 2048 if s0 else 1024, "antialias": not STAGE_LOOK[stage]["pixel"]}


# --------------------------------------------------------------------------- декорации

HERO = [0.0, 0.0, 0.0]
W_HERO = 0.9  # ширина корпуса, м (высота героя ~0.64 м) — «зверёк» на лесной поляне
# Без костра (он перед героем) и тропинки; цветы у боков — там, где раскрываются половинки разреза.
ROOM = {"name": "forest_clearing", "params": {"hide": ["fire", "path", "flowers.1", "flowers.1.stem", "flowers.15", "flowers.15.stem"], "seed": 2}}

# Подписи для разреза (таблички над половинками).
EMPTY_TEXT, EMPTY_SUB = "ПУСТО", "0 байт"
WEIGHTS_TEXT, WEIGHTS_SUB = "ВЕСА: 404", "not found"


def presets() -> dict:
    return {"room": {"name": ROOM["name"], **ROOM["params"]}, "light": "noon_sun", "subject": [HERO[0], 0.35, HERO[2]]}
