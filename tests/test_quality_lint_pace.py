"""Линт ``pace``: места, где графический ролик почти не меняется (идея Cinetic Studio, app/quality_lint_pace.py)."""

from __future__ import annotations

import subprocess

import numpy as np

from app import quality_lint_base as B
from app import quality_lint_pace as P

S = P.PACE_SIZE


def _frames(spec):
    """``spec`` — список (секунд, вид): busy — половина кадра меняется каждый кадр; still — стоит;
    caret — мигает уголок 4×4 (мелочь); панель кадра остаётся та же."""
    rng = np.random.default_rng(3)
    out = []
    for sec, kind in spec:
        for i in range(int(round(sec * P.PACE_FPS))):
            frame = np.full((S, S, 3), 40, np.uint8)
            if kind == "busy":
                frame[:, : S // 2] = rng.integers(0, 255, (S, S // 2, 3), dtype=np.uint8)
            elif kind == "caret" and i % 4 < 2:
                frame[2:6, 2:6] = 255
            out.append(frame)
    return np.stack(out)


def _report(spec, **kw):
    scanner = P.PaceScanner()
    frames = _frames(spec)
    scanner.feed(frames[:7])  # пачками, как из ffmpeg
    scanner.feed(frames[7:])
    return P.summarize(scanner.rows, len(frames) / P.PACE_FPS, **kw)


def test_changed_share_ignores_grain_and_splits_center():
    a = np.full((S, S, 3), 100, np.uint8)
    b = a.copy()
    b[..., 0] += 10  # ниже порога 16 — зерно
    assert P.changed_share(a, b) == (0.0, 0.0)
    b[: S // 4] = 255  # верхняя четверть — вне центра
    area, center = P.changed_share(a, b)
    assert abs(area - 0.25) < 0.01 and center == 0.0


def test_quiet_run_found_between_busy_parts():
    report = _report([(2.0, "busy"), (2.4, "caret"), (2.0, "busy"), (1.2, "still")])
    runs = report["quiet_runs"]
    assert len(runs) == 1
    assert 1.9 <= runs[0]["start"] <= 2.3 and 4.2 <= runs[0]["end"] <= 4.5 and runs[0]["duration"] >= 2.0
    assert runs[0]["mean_area"] < 0.01  # мигает только уголок
    assert report["strongest"]["mean_area"] > 0.3
    assert report["weakest"][0]["mean_area"] < 0.01


def test_tail_and_short_pause_are_not_findings():
    # Пауза 1 с — обычное чтение; хвост 1.2 с стоит нарочно.
    report = _report([(2.0, "busy"), (1.0, "still"), (2.0, "busy"), (1.2, "still")])
    assert report["quiet_runs"] == []
    # Тот же хвост без скидки — находка.
    assert _report([(3.0, "busy"), (2.5, "still")], tail=0.0)["quiet_runs"]


def test_too_short_clip_has_note():
    report = _report([(0.8, "busy")])
    assert report["quiet_runs"] == [] and "note" in report
    assert P.report_lines("x.mp4", report)[0].startswith("x.mp4:")


def test_findings_are_info_with_clip_time():
    class Clock:
        def final_to_clip(self, t):
            return t + 10.0

    report = _report([(2.0, "busy"), (3.0, "still"), (2.0, "busy"), (1.2, "still")])
    items = P.pace_findings(report, Clock())
    assert len(items) == 1
    item = items[0]
    assert item["check"] == "pace" and item["severity"] == "info" and B.priority_of(item) == "P2"
    assert item["t"] == round(item["final_t"] + 10.0, 2) and item["until"] > item["t"]
    assert "живое" in item["message"] and "режь" in item["fix"]


def test_check_is_registered():
    assert "pace" in B.CHECKS and B.normalize_checks("tempo") == ["pace"] and "pace" in B.CHECK_LABELS


def test_analyze_file(tmp_path):
    from test_api_pipeline import _require_ffmpeg

    _require_ffmpeg()
    out = tmp_path / "pace.mp4"
    # 2 с едет тестовая таблица, 2.5 с стоит кадр, 2 с снова едет.
    graph = ("[0:v]crop=216:384:x='mod(t*90\\,216)':y=0,loop=loop=75:size=1:start=60,setpts=N/30/TB,"
             "trim=duration=6.5[v]")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=432x384:r=30:d=8",
                    "-filter_complex", graph, "-map", "[v]", "-pix_fmt", "yuv420p", str(out)], check=True)
    report = P.analyze_pace(out, tail=0.5)
    assert report["frames"] >= 60 and len(report["quiet_runs"]) == 1
    run = report["quiet_runs"][0]
    assert 1.7 <= run["start"] <= 2.3 and 4.2 <= run["end"] <= 4.8
    assert P.main([str(out), "--tail", "0.5"]) == 0


def test_lint_clip_pace_only_for_canvas(tmp_path, monkeypatch):
    from app import quality_lint as Q
    from app import quality_lint_delivery as D
    from app.settings import settings
    from test_api_pipeline import _require_ffmpeg
    from test_clip_spec import _setup

    _require_ffmpeg()
    _client, store, source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    clip = store.create_clip(source["id"], clip_plan_id=plan["id"], status="queued")
    settings.clip_dir.mkdir(parents=True, exist_ok=True)
    video = settings.clip_dir / f"pace-{clip['id']}.mp4"
    graph = ("[0:v]crop=216:384:x='mod(t*90\\,216)':y=0,loop=loop=75:size=1:start=60,setpts=N/30/TB,"
             "trim=duration=8[v]")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=432x384:r=30:d=8",
                    "-filter_complex", graph, "-map", "[v]", "-pix_fmt", "yuv420p", str(video)], check=True)
    store.finish_clip_render(clip["id"], "succeeded", output_path=video, duration_sec=8.0)

    # Клип с видео основой — темп графики не меряем.
    base = Q.lint_clip(store, plan["id"], checks=["pace"])
    assert "видео основа" in base["skipped"]["pace"] and not base["findings"]

    monkeypatch.setattr(D, "is_canvas_plan", lambda _store, _plan: True)
    result = Q.lint_clip(store, plan["id"], checks=["pace"])
    found = [f for f in result["findings"] if f["check"] == "pace"]
    assert len(found) == 1 and found[0]["severity"] == "info", result
    assert 1.7 <= found[0]["final_t"] <= 2.3
    assert result["pace"]["quiet"] == 1 and result["pace"]["weakest"] and result["pace"]["strongest"]

    off = Q.lint_clip(store, plan["id"], checks=["pace"], media=False)
    assert "pace" in off["skipped"] and not off["findings"]


def test_big_changes_and_compare_with_reference():
    # Образец: каждые 0.5 с — другой кадр целиком («склейки»); наш — те же перемены раз в 2 с и долгая тишина.
    def cuts(period, total):
        rng = np.random.default_rng(5)
        frames, frame = [], None
        for i in range(int(total * P.PACE_FPS)):
            if i % int(period * P.PACE_FPS) == 0:
                frame = rng.integers(0, 255, (S, S, 3), dtype=np.uint8)
            frames.append(frame)
        scanner = P.PaceScanner()
        scanner.feed(np.stack(frames))
        return P.summarize(scanner.rows, total, tail=0.0)

    ref, ours = cuts(0.5, 8.0), cuts(2.0, 8.0)
    assert ref["big_changes"] >= 14 and ours["big_changes"] in (3, 4)
    assert ref["big_gap_median"] == 0.5 and ours["big_gap_median"] == 2.0
    assert ours["quiet_share"] > 0.5 and ref["quiet_share"] == 0.0

    result = P.compare_pace(ours, ref)
    text = " ".join(result["lines"])
    assert "режь чаще" in text and "тихих местах" in text
    assert [row["key"] for row in result["rows"]][:2] == ["median_area", "broad_share"]
    assert "близок к образцу" in P.compare_pace(ref, ref)["lines"][0]
    lines = P.compare_lines("наш.mp4", ours, "образец.mp4", ref)
    assert lines[0].startswith("наш.mp4 рядом с образцом") and any(line.startswith("  →") for line in lines)
