"""Губы ведущей по записи голоса: выравнивание букв текста по звуку → кривые рта A/I/U/E/O по кадрам.

Перенос одобренного владельцем метода (модель hero_vroid, гайд 14) без изменения чисел:

* ``align`` — маленькая HMM учится на самой дорожке: текст фразы → звуки (``phones``), начальная разметка равномерно по
  звучащей части, дальше ``ITERATIONS`` проходов Витерби. Безударные «о → а», «е → и» выбирает звук. Готовые модели
  и сеть не нужны — только numpy;
* ``curves`` — мимика по опорным гласным, а не по каждой букве (согласная берёт форму соседних гласных); на п/б/м губы
  сомкнуты ровно на кадре звука; ``talk`` — «сейчас говорит» (эмоция не открывает рот посреди речи).

Выход идёт в сцену Blender (tools/presenter): порядок кривых — A, I, U, E, O, как у ключей лица VRoid.
Рот VRM-героинь считает другой модуль — app/lipsync.py (там выражения VRM и профиль гласных по MFCC).
"""

from __future__ import annotations

from typing import Any

import numpy as np

FPS = 30
SR = 16000
ITERATIONS = 14
STATES = 3  # состояний HMM на звук
VOWELS = dict(а="a", я="a", о="o", ё="o", у="u", ю="u", и="i", ы="y", э="e", е="e")
CONSONANTS = dict(п="p", б="b", м="m", ф="f", в="v", т="t", д="d", н="n", с="s", з="z", ц="s", ш="S", ж="Z", щ="S",
                  ч="S", к="k", г="g", х="h", л="l", р="r", й="j")
REDUCED = {"o": "a", "e": "i"}  # безударные гласные: звук может оказаться другим
LIPS_SHUT = "pbm"

# Форма рта гласной: веса A, I, U, E, O. Согласная — доля формы соседних гласных.
SHAPES = {"a": (1, 0, 0, 0, 0), "o": (.08, 0, 0, 0, .84), "u": (0, 0, .78, 0, 0), "i": (.05, .80, 0, .12, 0),
          "y": (.05, .62, 0, .28, 0), "e": (.18, 0, 0, .88, 0)}
CONSONANT_OPEN = {"f": .10, "v": .12, "s": .42, "z": .42, "t": .50, "d": .50, "n": .52, "l": .62, "r": .60, "j": .75,
                  "k": .72, "g": .72, "h": .72, "S": .40, "Z": .40}

Phone = tuple[str, float, float]


def phones(text: str) -> list[str]:
    """Текст фразы → звуки; ``_`` — возможная пауза (на границах слов и по краям)."""
    out, prev = ["_"], " "
    for c in text.lower():
        if c in VOWELS:
            if c in "яюёе" and (prev in VOWELS or prev in "ъь" or not prev.isalpha()):
                out.append("j")
            out.append(VOWELS[c])
        elif c in CONSONANTS:
            if out[-1] != CONSONANTS[c]:
                out.append(CONSONANTS[c])
        elif c not in "ьъ" and out[-1] != "_":
            out.append("_")
        prev = c
    if out[-1] != "_":
        out.append("_")
    return out


def features(x: np.ndarray, sr: int = SR) -> np.ndarray:
    """MFCC (13) и их скорость на кадрах 10 мс."""
    hop, win, nfft = int(sr * .01), int(sr * .025), 2048
    if len(x) < win + hop:
        x = np.pad(x, (0, win + hop - len(x)))
    n = 1 + max(0, (len(x) - win) // hop)
    x = np.append(x[0], x[1:] - .97 * x[:-1])
    frames = np.stack([x[i * hop:i * hop + win] for i in range(n)]) * np.hanning(win)
    power = np.abs(np.fft.rfft(frames, nfft)) ** 2
    low, high = (2595 * np.log10(1 + f / 700) for f in (80, 7600))
    points = 700 * (10 ** (np.linspace(low, high, 30) / 2595) - 1)
    freqs = np.fft.rfftfreq(nfft, 1 / sr)
    bank = np.stack([np.clip(np.minimum((freqs - a) / (b - a), (c - freqs) / (c - b)), 0, None)
                     for a, b, c in zip(points, points[1:], points[2:])])
    logs = np.log(power @ bank.T + 1e-9)
    dct = np.cos(np.pi / 28 * (np.arange(28) + .5)[None] * np.arange(13)[:, None])
    ceps = logs @ dct.T / 14
    return np.hstack([ceps, np.gradient(ceps, axis=0) * 2.5])


def _first_labels(y: np.ndarray, ph: list[str], index: dict[str, int]) -> np.ndarray:
    """Начальная разметка фразы: звуки равномерно по звучащей части, гласная длиннее согласной."""
    energy = y[:, 0]
    loud = np.where(energy > np.percentile(energy, 15))[0]
    lo, hi = (loud[0], loud[-1] + 1) if len(loud) else (0, len(y))
    weights = [.4 if p == "_" else 1.6 if p in "aeiouy" else 1 for p in ph]
    weights[0] = weights[-1] = 0
    edges = lo + (hi - lo) * np.concatenate([[0], np.cumsum(weights)]) / sum(weights)
    edges[0], edges[-1] = 0, len(y)
    edges[1], edges[-2] = max(1, lo), min(len(y) - 1, hi)
    labels = np.zeros(len(y), int)
    for k, p in enumerate(ph):
        s0, s1 = int(edges[k]), max(int(edges[k]) + 1, int(edges[k + 1]))
        for f in range(s0, min(s1, len(y))):
            labels[f] = index[p] + min(STATES - 1, int(STATES * (f - s0) / (s1 - s0)))
    return labels


def _viterbi(score: np.ndarray, ph: list[str], index: dict[str, int], reduce: bool) -> tuple[np.ndarray, np.ndarray]:
    """Лучший путь по звукам фразы; необязательную паузу между словами можно перепрыгнуть. → (звук кадра, состояние)."""
    states = np.array([index[p] + j for p in ph for j in range(STATES)])
    owner = np.array([k for k in range(len(ph)) for _ in range(STATES)])
    n, total = len(states), len(score)
    emit = score[:, states].copy()
    if reduce:
        for k, p in enumerate(ph):
            alt = REDUCED.get(p)
            if alt in index:
                for j in range(STATES):
                    q = k * STATES + j
                    emit[:, q] = np.maximum(emit[:, q], score[:, index[alt] + j] - .5)
    skip = np.array([i % STATES == 0 and owner[i] >= 2 and ph[owner[i] - 1] == "_" for i in range(n)])
    best = np.full(n, -1e18)
    best[0] = emit[0, 0]
    if n > STATES:
        best[STATES] = emit[0, STATES]
    back = np.zeros((total, n), int)
    for t in range(1, total):
        cand = np.full((3, n), -1e18)
        cand[0] = best - .15
        cand[1, 1:] = best[:-1] - .5
        cand[2, STATES + 1:] = np.where(skip[STATES + 1:], best[:-STATES - 1] - .5, -1e18)
        move = cand.argmax(0)
        best = cand[move, np.arange(n)] + emit[t]
        back[t] = move
    at = n - 1 if best[n - 1] > best[n - 1 - STATES] else n - 1 - STATES
    path = [at]
    for t in range(total - 1, 0, -1):
        at -= (0, 1, STATES + 1)[back[t, at]]
        path.append(at)
    path_arr = np.array(path[::-1])
    return owner[path_arr], states[path_arr]


def align(x: np.ndarray, sr: int, phrases: list[tuple[float, float, str]], iterations: int = ITERATIONS) -> list[list[Phone]]:
    """Фразы ``(начало, конец, текст)`` → звуки с временем ``[(звук, t0, t1)]`` по фразам (секунды записи).
    Фраза без русских букв или короче 0.1 с — пустой список (рот закрыт)."""
    feats = features(x, sr)
    feats = (feats - feats.mean(0)) / (feats.std(0) + 1e-9)
    units: list[tuple[np.ndarray, list[str], int]] = []
    slots: list[int | None] = []
    for a, b, text in phrases:
        i0, i1 = max(0, int((a - .06) * 100)), min(len(feats), int((b + .10) * 100))
        ph = phones(text)
        if len(ph) < 3 or i1 - i0 < 10:
            slots.append(None)
            continue
        slots.append(len(units))
        units.append((feats[i0:i1], ph, i0))
    if not units:
        return [[] for _ in phrases]
    names = sorted({p for _y, ph, _i in units for p in ph})
    index = {p: k * STATES for k, p in enumerate(names)}
    count = len(names) * STATES
    labels = [_first_labels(y, ph, index) for y, ph, _i in units]
    every = np.vstack([u[0] for u in units])
    spread = every.var(0)
    found: list[tuple[np.ndarray, np.ndarray]] = []
    for step in range(iterations):
        mean, var = np.zeros((count, feats.shape[1])), np.ones((count, feats.shape[1]))
        joined = np.concatenate(labels)
        for k in range(count):
            mask = joined == k
            if mask.sum() >= 3:
                own = every[mask]
                mean[k] = own.mean(0)
                var[k] = (own.var(0) * mask.sum() + spread * 8) / (mask.sum() + 8)
            else:
                var[k] = spread
        base = -.5 * np.log(var).sum(1)
        labels, found = [], []
        for y, ph, _i in units:
            score = base - .5 * (((y[:, None] - mean[None]) ** 2) / var[None]).sum(2)
            owner, states = _viterbi(score, ph, index, step >= 4)
            labels.append(states)
            found.append((owner, score))
    out: list[list[Phone]] = []
    for slot in slots:
        out.append([] if slot is None else _spans(*found[slot], units[slot][1], units[slot][2], index))
    return out


def _spans(owner: np.ndarray, score: np.ndarray, ph: list[str], i0: int, index: dict[str, int]) -> list[Phone]:
    spans: list[Phone] = []
    for k, p in enumerate(ph):
        at = np.where(owner == k)[0]
        if not len(at):
            continue
        part = slice(at[0], at[-1] + 1)

        def heard(name: str, part: slice = part) -> float:
            return score[part][:, index[name]:index[name] + STATES].max(1).sum()

        alt = REDUCED.get(p)
        if alt in index and heard(alt) > heard(p):
            p = alt
        spans.append((p, (i0 + at[0]) / 100 + .0125, (i0 + at[-1] + 1) / 100 + .0125))
    return spans


def _blur(sigma: float) -> np.ndarray:
    k = np.exp(-.5 * (np.arange(-int(4 * sigma), int(4 * sigma) + 1) / sigma) ** 2)
    return k / k.sum()


def _same(x: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    """Свёртка той же длины, даже когда ряд короче ядра."""
    pad = (len(kernel) - 1) // 2
    return np.convolve(x, kernel, "full")[pad:pad + len(x)]


def curves(x: np.ndarray, sr: int, spans: list[list[Phone]], n: int, fps: int = FPS, lead: float = .042
           ) -> tuple[np.ndarray, np.ndarray]:
    """Звуки фраз → ``(n × 5 весов рта, n × «говорит»)`` по кадрам; ``lead`` — губы чуть раньше звука."""
    up = 4
    fine = n * up
    times = np.arange(fine) / (fps * up)
    hop = int(sr * .01)
    level = np.sqrt(_same(x.astype(np.float64) ** 2, np.ones(3 * hop) / (3 * hop))[::hop])
    loud = level[level > level.max() * .05]
    ref = float(np.percentile(loud, 80)) if len(loud) else 1.0
    ph = [s for phrase in spans for s in phrase]
    shape = np.zeros((fine, 5))
    target: dict[int, np.ndarray] = {}
    for i, (p, a, b) in enumerate(ph):
        if p in SHAPES:
            part = level[int(a * 100):max(int(a * 100) + 1, int(b * 100))]
            loudness = (float(part.max()) if len(part) else 0.0) / ref
            target[i] = np.array(SHAPES[p]) * np.clip(.38 + .70 * loudness, .42, 1.08) * np.clip((b - a) / .07, .72, 1.05)

    def near(i: int, step: int) -> np.ndarray | None:
        j = i + step
        while 0 <= j < len(ph) and ph[j][0] != "_":
            if j in target:
                return target[j]
            j += step
        return None

    for i, (p, a, b) in enumerate(ph):
        if p == "_" or p in LIPS_SHUT:
            continue
        mask = (times >= a) & (times < b)
        if p in target or p in SHAPES:
            shape[mask] = target[i]
            continue
        left, right = near(i, -1), near(i, 1)
        if left is None and right is None:
            mix = np.zeros(5)
        elif left is None or right is None:
            mix = right if left is None else left
        else:
            mix = .4 * left + .6 * right
        v = mix * CONSONANT_OPEN.get(p, .6)
        if p in "SZ":
            v = v + np.array([0, 0, .30, 0, 0])
        if p in "sztdn":
            v = v + np.array([0, .14, 0, 0, 0])
        shape[mask] = v
    kernel = _blur(.023 * fps * up)
    shape = np.stack([_same(shape[:, j], kernel) for j in range(5)], 1)
    out = shape[np.minimum(fine - 1, ((np.arange(n) / fps + lead) * fps * up).astype(int))]
    out = out * _lips_shut(ph, n, fps)[:, None]
    talk = np.zeros(fine)
    for p, a, b in ph:
        if p != "_":
            talk[(times >= a - .10) & (times < b + .22)] = 1
    talk = _same(talk, _blur(.05 * fps * up))[np.arange(n) * up]
    return np.clip(out, 0, 1.1), np.clip(talk, 0, 1)


def _lips_shut(ph: list[Phone], n: int, fps: int) -> np.ndarray:
    """Множитель открытия: на кадре п/б/м — 0, на соседних — не больше 0.62."""
    gate = np.ones(n)
    for p, a, b in ph:
        if p not in LIPS_SHUT:
            continue
        cover = [(max(0.0, min(b, (f + 1) / fps) - max(a, f / fps)), f) for f in range(int(a * fps), int(b * fps) + 1)]
        best = max(cover)[1]
        for part, f in cover:
            if f < n and (f == best or part > .5 / fps):
                gate[f] = 0
        for f in (best - 1, best + 1):
            if 0 <= f < n:
                gate[f] = min(gate[f], .62)
    return gate


def lips(x: Any, sr: int, phrases: list[tuple[float, float, str]], n: int, fps: int = FPS) -> tuple[np.ndarray, np.ndarray]:
    """Голос + фразы → ``(кривые рта n × 5, talk n)`` — одним вызовом."""
    x = np.asarray(x, np.float32)
    if not len(x) or float(np.abs(x).max()) < 1e-5:
        return np.zeros((n, 5)), np.zeros(n)
    return curves(x, sr, align(x, sr, phrases), n, fps)
