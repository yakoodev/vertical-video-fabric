"""Кадр по говорящему: из нескольких лиц в плане выбрать того, у кого двигается рот.

Идея ClipsAI (``clipsai/resize/resizer.py``, MIT): подкаст или стрим с гостем — в кадре двое, окно 9:16 вмещает
одного, и держать надо того, кто сейчас говорит. Платной модели не нужно: у говорящего меняется область рта,
у слушающего — почти нет.

Как считаем (без сетки лица MediaPipe — в образе её нет; хватает YuNet из ``app/autofocus.py``):

1. Лица ищем на кадре повыше разрешением (``SPEAKER_W``): на 320 px рот гостя — 10 пикселей.
2. Лица связываем между соседними выборками в дорожки (ближайший центр, склейка обнуляет дорожки).
3. «Движение рта» дорожки — остаток после совмещения области рта прошлой выборки с текущей
   (``cv2.matchTemplate`` с поиском сдвига: голова качнулась — сдвиг съедает это, рот открылся — нет). Из него
   вычитаем такой же остаток области глаз и носа: поворот головы и смаз меняют обе области, речь — только рот.
   Точки рта берём у YuNet (уголки рта), без них (Haar) — нижняя треть рамки лица.
4. Энергию сглаживаем окном ~1 с; лидер — у кого больше в ``LEAD_RATIO`` раз и выше ``MIN_ENERGY``.
   Неуверенные выборки держат прежнего говорящего.
5. Отрезки говорящего короче ``MIN_HOLD_SEC`` вливаются в соседний — камера не мечется между собеседниками
   (то же правило 1,5–2 с, что у ``app/split_rules.hold_targets``). Склейка — новый план, всё с нуля.

Одно лицо или ни одной уверенной выборки — ``None``, автофокус работает как раньше.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from app.split_rules import MIN_HOLD_SEC

SPEAKER_W = 960          # ширина кадра для поиска лиц и ртов (не больше исходника)
PATCH_W, PATCH_H = 48, 32  # область рта после приведения к одному размеру
SEARCH_PAD = 4           # ± пикселей поиска сдвига при совмещении областей
REF_WEIGHT = 0.3         # сколько «движения головы» (глаза+нос) вычитать: 0.6 гасит жестикулирующего говорящего
SMOOTH_SEC = 1.5         # окно сглаживания энергии рта (1 с ловит одиночные всплески, замер 14.12)
LEAD_RATIO = 1.35        # лидер сильнее второго во столько раз — уверенный выбор
MIN_ENERGY = 0.02        # ниже — никто явно не говорит, держим прежнего
MIN_FACE_FRAC = 0.025    # лица уже этой доли ширины кадра не считаем (зрители на фоне, ложные срабатывания)
MATCH_DIST = 0.8         # центр лица сместился меньше чем на столько ширин лица — то же лицо
MULTI_SHARE = 0.3        # план «с несколькими лицами», если двое в кадре хотя бы в такой доле выборок


@dataclass
class Face:
    """Лицо на кадре: рамка в пикселях кадра поиска и 5 точек YuNet (глаза, нос, уголки рта) или ``None``."""

    x: float
    y: float
    w: float
    h: float
    landmarks: np.ndarray | None = None

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


def faces_from_yunet(rows) -> list[Face]:
    """Строки ``FaceDetectorYN.detect`` (x, y, w, h, 5×(x, y), score) → ``Face``."""
    out: list[Face] = []
    for r in rows if rows is not None else []:
        lm = np.asarray(r[4:14], dtype=np.float32).reshape(5, 2) if len(r) >= 14 else None
        out.append(Face(float(r[0]), float(r[1]), float(r[2]), float(r[3]), lm))
    return out


def _mouth_box(f: Face) -> tuple[float, float, float, float]:
    """Область рта (x0, y0, x1, y1): по уголкам рта, без точек — нижняя треть рамки."""
    if f.landmarks is not None:
        (rx, ry), (lx, ly) = f.landmarks[3], f.landmarks[4]
        mx, my = (rx + lx) / 2, (ry + ly) / 2
        mw = max(abs(lx - rx), 0.3 * f.w)
        return mx - 0.8 * mw, my - 0.45 * mw, mx + 0.8 * mw, my + 0.75 * mw
    return f.x + 0.2 * f.w, f.y + 0.62 * f.h, f.x + 0.8 * f.w, f.y + 0.97 * f.h


def _ref_box(f: Face) -> tuple[float, float, float, float]:
    """Область глаз и носа — «как двигается голова» без рта."""
    if f.landmarks is not None:
        (ex1, ey1), (ex2, ey2), (nx, ny) = f.landmarks[0], f.landmarks[1], f.landmarks[2]
        x0, x1 = min(ex1, ex2), max(ex1, ex2)
        pad = 0.25 * max(x1 - x0, 0.3 * f.w)
        return x0 - pad, min(ey1, ey2) - pad, x1 + pad, ny + 0.2 * pad
    return f.x + 0.15 * f.w, f.y + 0.2 * f.h, f.x + 0.85 * f.w, f.y + 0.55 * f.h


def _patch(gray: np.ndarray, box: tuple[float, float, float, float], pad: int = 0) -> np.ndarray | None:
    """Область кадра, приведённая к ``PATCH_W×PATCH_H`` (+``pad`` по краям для поиска сдвига), яркость
    нормирована (среднее 0, разброс 1) — вспышка света не считается речью."""
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    if bw < 4 or bh < 4:
        return None
    sx, sy = bw / PATCH_W, bh / PATCH_H
    x0, x1 = x0 - pad * sx, x1 + pad * sx
    y0, y1 = y0 - pad * sy, y1 + pad * sy
    h, w = gray.shape[:2]
    if x0 < 0 or y0 < 0 or x1 > w or y1 > h:
        return None
    crop = gray[int(y0):int(np.ceil(y1)), int(x0):int(np.ceil(x1))]
    if crop.size == 0:
        return None
    out = cv2.resize(crop, (PATCH_W + 2 * pad, PATCH_H + 2 * pad), interpolation=cv2.INTER_AREA).astype(np.float32)
    out -= float(out.mean())
    std = float(out.std())
    return out / std if std > 1e-3 else None


def _residual(prev: np.ndarray | None, cur_padded: np.ndarray | None) -> float | None:
    """Что осталось от разницы областей после лучшего сдвига (0 — совпали, ~1 — другое изображение)."""
    if prev is None or cur_padded is None:
        return None
    res = cv2.matchTemplate(cur_padded, prev, cv2.TM_SQDIFF)
    return float(res.min()) / float(prev.size) / 2.0


@dataclass
class _Track:
    id: int
    face: Face
    mouth: np.ndarray | None
    ref: np.ndarray | None


@dataclass
class SpeakerTracker:
    """Копит по выборкам лица и движение рта; ``segments()`` — кто говорит."""

    width: int = 0
    height: int = 0
    samples: list[dict] = field(default_factory=list)
    _tracks: list[_Track] = field(default_factory=list)
    _next_id: int = 0

    def update(self, t: float, gray: np.ndarray, faces: list[Face], cut: bool = False) -> None:
        """Выборка ``t`` (секунды): серый кадр поиска, его лица, склейка ли перед ним."""
        h, w = gray.shape[:2]
        self.width, self.height = w, h
        if cut:
            self._tracks = []
        faces = [f for f in faces if f.w >= MIN_FACE_FRAC * w]
        free = list(self._tracks)
        tracks: list[_Track] = []
        obs: list[dict] = []
        for f in sorted(faces, key=lambda f: -f.w):
            best = min(free, key=lambda tr: np.hypot(tr.face.cx - f.cx, tr.face.cy - f.cy), default=None)
            if best is not None and np.hypot(best.face.cx - f.cx, best.face.cy - f.cy) <= MATCH_DIST * max(best.face.w, f.w):
                free.remove(best)
                tid, prev_mouth, prev_ref = best.id, best.mouth, best.ref
            else:
                tid, prev_mouth, prev_ref = self._next_id, None, None
                self._next_id += 1
            mouth_box, ref_box = _mouth_box(f), _ref_box(f)
            mouth_e = _residual(prev_mouth, _patch(gray, mouth_box, SEARCH_PAD))
            ref_e = _residual(prev_ref, _patch(gray, ref_box, SEARCH_PAD))
            energy = None if mouth_e is None else max(0.0, mouth_e - REF_WEIGHT * (ref_e or 0.0))
            tracks.append(_Track(tid, f, _patch(gray, mouth_box), _patch(gray, ref_box)))
            obs.append({"id": tid, "x": f.cx / w, "y": f.cy / h, "e": energy, "m": mouth_e, "r": ref_e})
        self._tracks = tracks
        self.samples.append({"t": float(t), "cut": bool(cut), "faces": obs})

    def segments(self, **kw) -> list[dict] | None:
        return speaker_segments(self.samples, **kw)


def _shots(samples: list[dict]) -> list[list[int]]:
    shots: list[list[int]] = []
    for i, s in enumerate(samples):
        if s.get("cut") or not shots:
            shots.append([])
        shots[-1].append(i)
    return shots


def _smoothed(samples: list[dict], idx: list[int], window: float) -> list[dict[int, float]]:
    """Средняя энергия рта каждой дорожки в окне ``window`` вокруг выборки (внутри плана)."""
    out: list[dict[int, float]] = []
    for i in idx:
        t = samples[i]["t"]
        acc: dict[int, list[float]] = {}
        for j in idx:
            if abs(samples[j]["t"] - t) <= window / 2:
                for f in samples[j]["faces"]:
                    if f["e"] is not None:
                        acc.setdefault(f["id"], []).append(f["e"])
        present = {f["id"] for f in samples[i]["faces"]}
        out.append({k: _robust_mean(v) for k, v in acc.items() if k in present})
    return out


def _robust_mean(values: list[float]) -> float:
    """Среднее без самого большого всплеска: рука перед лицом слушателя или смаз дают одну выборку-выброс,
    речь — серию."""
    vals = sorted(values)
    if len(vals) >= 3:
        vals = vals[:-1]
    return float(np.mean(vals))


def _merge_short(labels: list[int], times: list[float], min_hold: float) -> list[int]:
    """Отрезки короче ``min_hold`` (по времени) вливаются в более длинного соседа — без пинг-понга."""
    labels = list(labels)
    while True:
        runs: list[list[int]] = []  # [label, lo, hi)
        for i, lab in enumerate(labels):
            if runs and runs[-1][0] == lab:
                runs[-1][2] = i + 1
            else:
                runs.append([lab, i, i + 1])
        if len(runs) < 2:
            return labels

        def span(r: list[int]) -> float:
            end = times[r[2]] if r[2] < len(times) else times[-1] + (times[-1] - times[0]) / max(1, len(times) - 1)
            return end - times[r[1]]

        k = min(range(len(runs)), key=lambda i: span(runs[i]))
        if span(runs[k]) >= min_hold:
            return labels
        left = runs[k - 1] if k > 0 else None
        right = runs[k + 1] if k + 1 < len(runs) else None
        into = left if right is None or (left is not None and span(left) >= span(right)) else right
        for i in range(runs[k][1], runs[k][2]):
            labels[i] = into[0]


def speaker_segments(
    samples: list[dict],
    *,
    window: float = SMOOTH_SEC,
    lead_ratio: float = LEAD_RATIO,
    min_energy: float = MIN_ENERGY,
    min_hold: float = MIN_HOLD_SEC,
) -> list[dict] | None:
    """По выборкам ``[{t, cut, faces: [{id, x, y, e}]}]`` — на каждую выборку ``{id, x, y}`` говорящего или
    ``None`` (план без двух лиц или без уверенного лидера). Весь ответ ``None`` — ни одного решения.

    ``x, y`` — медиана положения лица говорящего на его отрезке: одна рамка на реплику, без дрожи.
    """
    result: list[dict | None] = [None] * len(samples)
    decided = False
    for idx in _shots(samples):
        multi = sum(1 for i in idx if len(samples[i]["faces"]) >= 2)
        if multi < max(2, MULTI_SHARE * len(idx)):
            continue
        smooth = _smoothed(samples, idx, window)
        raw: list[int | None] = []
        for energies in smooth:
            ranked = sorted(energies.items(), key=lambda kv: -kv[1])
            if len(ranked) >= 2 and ranked[0][1] >= min_energy and ranked[0][1] >= lead_ratio * max(ranked[1][1], 1e-6):
                raw.append(ranked[0][0])
            else:
                raw.append(None)
        if sum(1 for r in raw if r is not None) < 2:  # одна уверенная выборка — случайность, не решение
            continue
        # Неуверенные выборки — за прежним говорящим; начало плана — за первым уверенным.
        first = next(r for r in raw if r is not None)
        labels: list[int] = []
        for r in raw:
            labels.append(r if r is not None else (labels[-1] if labels else first))
        times = [samples[i]["t"] for i in idx]
        labels = _merge_short(labels, times, min_hold)
        pos: dict[int, dict[int, tuple[float, float]]] = {}
        for k, i in enumerate(idx):
            for f in samples[i]["faces"]:
                pos.setdefault(k, {})[f["id"]] = (f["x"], f["y"])
        k = 0
        while k < len(idx):
            j = k
            while j < len(idx) and labels[j] == labels[k]:
                j += 1
            seen = [pos.get(m, {}).get(labels[k]) for m in range(k, j)]
            seen = [p for p in seen if p is not None]
            if seen:
                x = float(np.median([p[0] for p in seen]))
                y = float(np.median([p[1] for p in seen]))
                for m in range(k, j):
                    result[idx[m]] = {"id": labels[k], "x": round(x, 4), "y": round(y, 4)}
                decided = True
            k = j
    return result if decided else None


def speaker_changes(per_sample: list[dict | None], times: list[float]) -> list[float]:
    """Моменты смены говорящего (секунды) — для отчётов и тестов."""
    out: list[float] = []
    prev = None
    for s, t in zip(per_sample, times):
        cur = s["id"] if s else None
        if prev is not None and cur is not None and cur != prev:
            out.append(t)
        if cur is not None:
            prev = cur
    return out
