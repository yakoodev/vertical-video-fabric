"""Начало ролика и «движение встало» в проверке готового файла (app/clip_qc_opening.py через app/clip_qc.check_file).

Синтетика ffmpeg lavfi: крошечные ролики 216×384, testsrc2 со scroll (движется весь кадр), sine (амплитуда по
умолчанию 1/8 — −18 dBFS).
"""

from __future__ import annotations

import pytest

from app import clip_qc as C
from app import clip_qc_opening as O
from test_clip_qc import SIZE, _by, _ffmpeg, _status

MOVING = f"testsrc2=s={SIZE}:r=30:d={{d}}"


def _with_audio(tmp_path, name: str, af: str, d: float = 5.0, size: str = SIZE) -> str:
    return _ffmpeg(tmp_path, name, "-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d={d}", "-f", "lavfi", "-i",
                   f"sine=f=440:d={d}:sample_rate=48000", "-af", af, "-c:a", "aac", "-shortest")


def test_first_sound_late_is_p1_for_vertical_and_p2_for_horizontal(tmp_path):
    late = C.check_file(_with_audio(tmp_path, "late.mp4", "adelay=1500,volume=8dB"), platforms="tiktok")
    item = _by(late, "first_sound")[0]
    assert item["status"] == "fail" and item["priority"] == "P1" and item["mark"] == "✗"
    assert item["value"] == pytest.approx(1.5, abs=0.05) and item["limit"] == 1.0
    assert "→" in item["text"] and "1.30 с" in item["text"], item["text"]

    wide = C.check_file(_with_audio(tmp_path, "wide.mp4", "adelay=1500,volume=8dB", size="384x216"), platforms="tiktok")
    item = _by(wide, "first_sound")[0]
    assert item["status"] == "warn" and item["priority"] == "P2"

    early = C.check_file(_with_audio(tmp_path, "early.mp4", "volume=8dB"), platforms="tiktok")
    assert _status(early, "first_sound") == {"ok"} and _status(early, "quiet_open") == {"ok"}

    mute = C.check_file(_ffmpeg(tmp_path, "mute.mp4", "-f", "lavfi", "-i", MOVING.format(d=3)), platforms="tiktok")
    assert not _by(mute, "first_sound") and any("первый звук" in s for s in mute["not_checked"])


def test_quiet_opening_against_clip_median(tmp_path):
    path = _with_audio(tmp_path, "quiet.mp4", "volume='if(lt(t,2.2),0.2,1.6)':eval=frame", d=6)
    result = C.check_file(path, platforms="tiktok")
    assert _status(result, "first_sound") == {"ok"}  # звук есть сразу, просто тихий
    item = _by(result, "quiet_open")[0]
    assert item["status"] == "warn" and item["priority"] == "P2" and item["value"] > O.QUIET_OPEN_LU
    assert item["t"] == 0.0 and item["until"] == O.OPEN_SEC and "дБ" in item["text"]


def test_opening_loudness_pure():
    series = [(round(0.1 * k, 1), -40.0 if k <= 20 else -14.0) for k in range(1, 80)]
    got = O.opening_loudness(series)
    assert got["median_lufs"] == -14.0 and got["open_lufs"] == pytest.approx(-40.0, abs=0.1)
    assert got["below_lu"] == pytest.approx(26.0, abs=0.1)
    assert O.opening_loudness(series[:10]) is None  # ролик не длиннее начала


def _part_freeze_video(tmp_path, name: str = "part.mp4") -> str:
    """Левая половина двигается 2.5 с и встаёт до конца (6 с), правая двигается всё время."""
    half = "testsrc2=s=108x384:r=30:d=6"
    graph = ("[0:v]scroll=h=0.01,trim=0:2.5,tpad=stop_mode=clone:stop_duration=3.5[a];[1:v]scroll=h=0.01[b];"
             "[a][b]hstack[v]")
    return _ffmpeg(tmp_path, name, "-f", "lavfi", "-i", half, "-f", "lavfi", "-i", half, "-filter_complex", graph,
                   "-map", "[v]")


def test_partial_freeze_reports_region_and_time_and_respects_ignore(tmp_path):
    path = _part_freeze_video(tmp_path)
    result = C.check_file(path, platforms="tiktok")
    items = _by(result, "part_freeze")
    assert [f["status"] for f in items] == ["warn"], result["lines"]
    item = items[0]
    assert item["t"] == pytest.approx(2.5, abs=0.15) and item["value"] == pytest.approx(3.5, abs=0.2)
    x0, _y0, x1, _y1 = item["region"]
    assert x0 == 0.0 and x1 <= 0.6 and "слева" in item["text"] and "px" in item["text"]
    assert "ignore_regions" in item["text"] and item["priority"] == "P2"
    assert _status(result, "freeze") == {"ok"}  # весь кадр не стоит — это не «застывшее»
    assert result["measures"]["part_freeze"]["runs"] == 1

    ignored = C.check_file(path, platforms="tiktok", ignore_regions=[[0.0, 0.0, 0.5, 1.0]])
    assert _status(ignored, "part_freeze") == {"ok"}
    assert ignored["measures"]["part_freeze"]["ignore_regions"] == [[0.0, 0.0, 0.5, 1.0]]


def test_no_partial_freeze_on_moving_or_fully_frozen_video(tmp_path):
    clean = C.check_file(_ffmpeg(tmp_path, "clean.mp4", "-f", "lavfi", "-i", MOVING.format(d=4),
                                 "-vf", "scroll=h=0.01"), platforms="tiktok")
    assert _status(clean, "part_freeze") == {"ok"}
    # Весь кадр встал — «Застывшие куски» (✗), а не «часть кадра»
    graph = "[0:v]scroll=h=0.01,trim=0:2,tpad=stop_mode=clone:stop_duration=2.5[v]"
    frozen = C.check_file(_ffmpeg(tmp_path, "frozen.mp4", "-f", "lavfi", "-i", MOVING.format(d=5),
                                  "-filter_complex", graph, "-map", "[v]"), platforms="tiktok")
    assert _status(frozen, "part_freeze") == {"ok"}


def test_static_masks_and_regions_pure():
    import numpy as np

    assert O.normalize_regions([[0.9, 0.1, 0.5, 0.3], {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1}, [1, 2], "x"]) == [
        [0.5, 0.1, 0.9, 0.3], [0.1, 0.1, 0.3, 0.2]]
    cells = np.full((30, 40, 40), 120, dtype=np.uint8)
    cells[:, :4, :] = 5  # чёрное поле сверху весь ролик
    mask, used = O.static_mask(cells, vertical=True, ignore=[])
    assert mask[:4].all() and mask[int(0.7 * 40)].all() and not mask[15, 20]
    assert any("чёрные поля" in u for u in used)
    assert O.region_name([0.0, 0.0, 0.2, 0.125]) == "вверху слева у края"
