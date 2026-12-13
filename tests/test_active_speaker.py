"""Кадр по говорящему (app/active_speaker.py): из двух лиц — то, у кого двигается рот; без пинг-понга.

Детектор лиц не нужен: лица подаём готовыми рамками, «рот» рисуем на сером кадре."""

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from app import active_speaker as A  # noqa: E402


def _samples(spec, fps=4.0):
    """spec: [(секунды, энергия левого, энергия правого)] → выборки трекера."""
    out, t = [], 0.0
    for dur, el, er in spec:
        for _ in range(int(round(dur * fps))):
            out.append({"t": round(t, 3), "cut": False, "faces": [
                {"id": 0, "x": 0.25, "y": 0.4, "e": el}, {"id": 1, "x": 0.75, "y": 0.45, "e": er}]})
            t += 1 / fps
    return out


def _who(seg):
    return ["L" if s and s["x"] < 0.5 else "R" if s else None for s in seg]


def test_talker_wins_and_turns_follow_speech():
    seg = A.speaker_segments(_samples([(4, 0.3, 0.01), (4, 0.01, 0.3), (4, 0.3, 0.01)]))
    who = _who(seg)
    assert who[:12] == ["L"] * 12 and who[20:28] == ["R"] * 8 and who[-8:] == ["L"] * 8
    assert seg[0] == {"id": 0, "x": 0.25, "y": 0.4}
    times = [i / 4 for i in range(len(seg))]
    changes = A.speaker_changes(seg, times)
    assert len(changes) == 2 and abs(changes[0] - 4) <= 1 and abs(changes[1] - 8) <= 1


def test_short_interjection_does_not_ping_pong():
    # Правый вставил «ага» на 0.75 с — камера остаётся на левом.
    seg = A.speaker_segments(_samples([(3, 0.3, 0.01), (0.75, 0.01, 0.4), (3, 0.3, 0.01)]))
    assert set(_who(seg)) == {"L"}


def test_turns_hold_at_least_min_hold():
    seg = A.speaker_segments(_samples([(1, 0.3, 0.0), (1, 0.0, 0.3)] * 5))
    times = [i / 4 for i in range(len(seg))]
    changes = [0.0] + A.speaker_changes(seg, times)
    assert all(b - a >= A.MIN_HOLD_SEC - 1e-6 for a, b in zip(changes, changes[1:]))


def test_quiet_or_single_face_falls_back():
    assert A.speaker_segments(_samples([(5, 0.005, 0.004)])) is None  # никто явно не говорит
    one = [{"t": i / 4, "cut": False, "faces": [{"id": 0, "x": 0.3, "y": 0.5, "e": 0.4}]} for i in range(20)]
    assert A.speaker_segments(one) is None


def test_cut_starts_fresh():
    a = _samples([(3, 0.3, 0.0)])
    b = _samples([(3, 0.0, 0.3)])
    for s in b:
        s["t"] += 3.0
    b[0]["cut"] = True
    who = _who(A.speaker_segments(a + b))
    assert who[:12] == ["L"] * 12 and who[12:] == ["R"] * 12  # смена ровно на склейке, без задержки


def _frame(mouth_open_left: float, mouth_open_right: float, sway: int = 0) -> np.ndarray:
    """Два «лица» 120×150 на сером фоне; рот — тёмный прямоугольник высотой ``mouth_open*30``."""
    img = np.full((360, 640), 90, np.uint8)
    for x0, open_ in ((80 + sway, mouth_open_left), (420 - sway, mouth_open_right)):
        cv2.rectangle(img, (x0, 80), (x0 + 120, 230), 200, -1)
        cv2.circle(img, (x0 + 35, 130), 8, 40, -1)  # глаза
        cv2.circle(img, (x0 + 85, 130), 8, 40, -1)
        cv2.line(img, (x0 + 60, 140), (x0 + 60, 165), 120, 3)  # нос
        h = max(2, int(open_ * 30))
        cv2.rectangle(img, (x0 + 38, 182), (x0 + 82, 182 + h), 30, -1)
    return img


def _faces(sway: int = 0):
    out = []
    for x0 in (80 + sway, 420 - sway):
        lm = np.array([[x0 + 35, 130], [x0 + 85, 130], [x0 + 60, 160], [x0 + 38, 184], [x0 + 82, 184]], np.float32)
        out.append(A.Face(x0, 80, 120, 150, lm))
    return out


def test_tracker_follows_moving_mouth_not_head_sway():
    tr = A.SpeakerTracker()
    rng = np.random.default_rng(1)
    for i in range(32):
        talk = float(rng.uniform(0.1, 1.0))
        left_talks = i < 16
        sway = int(6 * np.sin(i))  # оба качают головой, рот двигается у одного
        gray = _frame(talk if left_talks else 0.15, 0.15 if left_talks else talk, sway)
        tr.update(i / 4, gray, _faces(sway))
    who = _who(tr.segments())
    assert who[1:14] == ["L"] * 13 and who[19:] == ["R"] * 13


def test_mouth_box_from_landmarks_and_fallback():
    f = _faces()[0]
    x0, y0, x1, y1 = A._mouth_box(f)
    assert x0 < 118 < 162 < x1 and y0 < 184 < y1
    bare = A.Face(0, 0, 100, 100)
    assert A._mouth_box(bare)[1] > 50  # нижняя треть рамки
