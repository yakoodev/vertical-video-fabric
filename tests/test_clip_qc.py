"""Проверка готового файла (app/clip_qc.py) и круги проверяющего (app/gauntlet.py).

Синтетика ffmpeg lavfi (testsrc2/color/sine), крошечные ролики 216×384 во временной папке теста — секунда на тест.
"""

from __future__ import annotations

import subprocess

import pytest

from app import clip_qc as C
from app import gauntlet as G
from app.clip_qc_platforms import platform_table

SIZE = "216x384"


def _ffmpeg(tmp_path, name: str, *args: str) -> str:
    from test_api_pipeline import _require_ffmpeg

    _require_ffmpeg()
    out = tmp_path / name
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    str(out)], check=True, capture_output=True)
    return str(out)


def _moving(tmp_path, name: str, d: float = 4.0, vf: str | None = None) -> str:
    args = ["-f", "lavfi", "-i", f"testsrc2=s={SIZE}:r=30:d={d}"]
    if vf:
        args += ["-vf", vf]
    return _ffmpeg(tmp_path, name, *args)


def _by(result: dict, check: str) -> list[dict]:
    return [f for f in result["findings"] if f["check"] == check]


def _status(result: dict, check: str) -> set[str]:
    return {f["status"] for f in _by(result, check)}


# ---------------------------------------------------------------- кадры


def test_freeze_in_the_middle_fails_and_marked_pause_is_skipped(tmp_path):
    graph = ("[0:v]split[x][y];[x]trim=0:2,tpad=stop_mode=clone:stop_duration=1[a];"
             "[y]trim=2:5,setpts=PTS-STARTPTS[b];[a][b]concat=n=2:v=1[v]")
    path = _ffmpeg(tmp_path, "freeze.mp4", "-f", "lavfi", "-i", f"testsrc2=s={SIZE}:r=30:d=5",
                   "-filter_complex", graph, "-map", "[v]")
    result = C.check_file(path, platforms="tiktok")
    frozen = _by(result, "freeze")
    assert [f["status"] for f in frozen] == ["fail"], result["lines"]
    assert frozen[0]["t"] == pytest.approx(2.0, abs=0.1) and frozen[0]["value"] == pytest.approx(1.0, abs=0.15)
    assert frozen[0]["unit"] == "с" and frozen[0]["mark"] == "✗" and not result["ok"]
    assert any(line.startswith("✗ Застывшие куски · 1.9") or line.startswith("✗ Застывшие куски · 2.0")
               for line in result["lines"]), result["lines"]

    held = C.check_file(path, platforms="tiktok", holds=[[1.9, 3.1]])
    assert _status(held, "freeze") == {"ok"} and held["holds"] == [[1.9, 3.1]]


def test_more_than_three_identical_frames_as_cadence(tmp_path):
    # 6 к/с в 30 к/с — каждый кадр 5 раз: «спотыкается», одной строкой про каденцию
    path = _ffmpeg(tmp_path, "cadence.mp4", "-f", "lavfi", "-i", f"testsrc2=s={SIZE}:r=6:d=3", "-vf", "fps=30")
    result = C.check_file(path, platforms="tiktok")
    item = _by(result, "identical")[0]
    assert item["status"] == "warn" and "повторами по 5" in item["text"], item
    assert _status(result, "freeze") == {"ok"}


def test_one_frame_flash_and_clean_video(tmp_path):
    flash = _moving(tmp_path, "flash.mp4", vf="drawbox=c=white:t=fill:enable='eq(n,45)'")
    result = C.check_file(flash, platforms="tiktok")
    item = _by(result, "flash")[0]
    assert item["status"] == "fail" and item["t"] == pytest.approx(1.5, abs=0.05) and item["value"] == 1

    clean = C.check_file(_moving(tmp_path, "clean.mp4"), platforms="tiktok")
    assert _status(clean, "flash") == {"ok"} and _status(clean, "black") == {"ok"}
    assert _status(clean, "identical") == {"ok"} and _status(clean, "hook") == {"ok"}


def test_black_frames_first_middle_and_short_dip(tmp_path):
    path = _moving(tmp_path, "black.mp4", vf="drawbox=c=black:t=fill:enable='between(n,60,64)+lt(n,3)'")
    items = _by(C.check_file(path, platforms="tiktok"), "black")
    assert [(f["status"], f["t"]) for f in items] == [("fail", 0.0), ("fail", 2.0)], items
    assert items[1]["value"] == 5 and items[1]["unit"] == "кадров"

    dip = _moving(tmp_path, "dip.mp4", vf="drawbox=c=black:t=fill:enable='between(n,60,61)'")
    assert [f["status"] for f in _by(C.check_file(dip, platforms="tiktok"), "black")] == ["warn"]


def test_ending_hold_length_and_final_shot_share(tmp_path):
    good = C.check_file(_moving(tmp_path, "end1.mp4", d=4, vf="tpad=stop_mode=clone:stop_duration=1"), platforms="tiktok")
    ending = _by(good, "ending")[0]
    assert ending["status"] == "ok" and ending["value"] == pytest.approx(1.0, abs=0.1)
    assert _status(good, "freeze") == {"ok"}  # финальное удержание судит концовка, не «застывшее»

    long_tail = C.check_file(_moving(tmp_path, "end2.mp4", d=3, vf="tpad=stop_mode=clone:stop_duration=2.5"),
                             platforms="tiktok")
    item = _by(long_tail, "ending")[0]
    assert item["status"] == "warn" and item["value"] == pytest.approx(2.5, abs=0.1) and item["limit"] == 1.4

    abrupt = C.check_file(_moving(tmp_path, "end3.mp4", d=3), platforms="tiktok")
    assert _by(abrupt, "ending")[0]["status"] == "warn" and _by(abrupt, "ending")[0]["value"] < 0.6

    def cut(name: str, a: float, b: float) -> dict:
        path = _ffmpeg(tmp_path, name, "-f", "lavfi", "-i", f"testsrc2=s={SIZE}:r=30:d={a}", "-f", "lavfi",
                       "-i", f"color=c=blue:s={SIZE}:r=30:d={b}", "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]",
                       "-map", "[v]")
        return _by(C.check_file(path, platforms="tiktok"), "final_shot")[0]

    short_final = cut("cut1.mp4", 4.0, 1.0)
    assert short_final["status"] == "ok" and short_final["value"] == pytest.approx(20, abs=2)
    long_final = cut("cut2.mp4", 2.0, 3.0)
    assert long_final["status"] == "warn" and long_final["value"] == pytest.approx(60, abs=2)


def test_hook_needs_a_visible_change_in_three_seconds(tmp_path):
    static = _ffmpeg(tmp_path, "static.mp4", "-f", "lavfi", "-i", f"color=c=gray:s={SIZE}:r=30:d=4")
    hook = _by(C.check_file(static, platforms="tiktok"), "hook")[0]
    assert hook["status"] == "fail" and hook["t"] == 0.0 and hook["until"] == 3.0
    late = _ffmpeg(tmp_path, "late.mp4", "-f", "lavfi", "-i", f"color=c=gray:s={SIZE}:r=30:d=2", "-f", "lavfi",
                   "-i", f"testsrc2=s={SIZE}:r=30:d=2", "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]")
    hook = _by(C.check_file(late, platforms="tiktok"), "hook")[0]
    assert hook["status"] == "ok" and hook["value"] == pytest.approx(2.0, abs=0.05)


# ---------------------------------------------------------------- звук


def test_loudness_target_true_peak_and_jumps(tmp_path):
    sine = "sine=f=440:d=4:sample_rate=48000"
    ok = C.check_file(_ffmpeg(tmp_path, "l1.mp4", "-f", "lavfi", "-i", f"testsrc2=s={SIZE}:r=30:d=4", "-f", "lavfi",
                              "-i", sine, "-af", "volume=7.8dB", "-c:a", "aac", "-shortest"), platforms="tiktok")
    loud = _by(ok, "loudness")[0]
    assert loud["status"] == "ok" and loud["value"] == pytest.approx(-14.0, abs=1.0) and loud["unit"] == "LUFS"
    assert _status(ok, "true_peak") == {"ok"} and _status(ok, "loud_jump") == {"ok"}

    hot = C.check_file(_ffmpeg(tmp_path, "l2.mp4", "-f", "lavfi", "-i", f"testsrc2=s={SIZE}:r=30:d=4", "-f", "lavfi",
                               "-i", sine, "-af", "volume=19dB", "-c:a", "aac", "-shortest"), platforms="tiktok")
    assert _by(hot, "loudness")[0]["status"] in ("warn", "fail") and _by(hot, "loudness")[0]["value"] > -9
    peak = _by(hot, "true_peak")[0]
    assert peak["status"] in ("warn", "fail") and peak["value"] > -1.0 and peak["unit"] == "dBTP"

    jump = C.check_file(_ffmpeg(tmp_path, "l3.mp4", "-f", "lavfi", "-i", f"testsrc2=s={SIZE}:r=30:d=5", "-f", "lavfi",
                                "-i", "sine=f=440:d=5:sample_rate=48000",
                                "-af", "volume='if(lt(t,2.5),0.03,1.6)':eval=frame", "-c:a", "aac", "-shortest"),
                        platforms="tiktok")
    item = _by(jump, "loud_jump")[0]
    assert item["status"] == "warn" and 2.4 <= item["t"] <= 3.2 and item["value"] >= 10

    mute = C.check_file(_moving(tmp_path, "mute.mp4"), platforms="tiktok")
    assert _by(mute, "loudness")[0]["status"] == "warn" and any("звука нет" in s for s in mute["not_checked"])


def test_parse_loudness_and_jumps_pure():
    log = ("[Parsed_ebur128_0] t: 0.1  TARGET:-23 LUFS    M: -40.0 S:-120.7     I: -70.0 LUFS\n"
           "Summary:\n  Integrated loudness:\n    I:         -14.2 LUFS\n  Loudness range:\n    LRA:         3.1 LU\n"
           "  True peak:\n    Peak:       -0.4 dBFS\n")
    info = C.parse_loudness(log)
    assert info["integrated_lufs"] == -14.2 and info["lra_lu"] == 3.1 and info["true_peak_dbtp"] == -0.4
    assert info["momentary"] == [(0.1, -40.0)]
    # речь с паузами между фразами — не скачок; тишина 3 с и удар — скачок
    speech = [(k / 10, -14.0 if (k // 5) % 2 else -45.0) for k in range(60)]
    assert C.loud_jumps(speech, -16.0) == []
    boom = [(k / 10, -50.0) for k in range(30)] + [(3.0 + k / 10, -10.0) for k in range(10)]
    assert C.loud_jumps(boom, -14.0)[0]["t"] == pytest.approx(3.0)
    assert C.normalize_holds([[1, 2], {"start": 3, "end": 4}, {"at": 5, "duration": 0.5}, "x", [3, 1]]) == [
        (1.0, 2.0), (3.0, 4.0), (5.0, 5.5)]


# ---------------------------------------------------------------- площадки и лист


def _info(**over):
    base = {"width": 1080, "height": 1920, "fps": 30.0, "duration": 45.0, "size_bytes": 20 * 1024 * 1024,
            "container": "mov,mp4,m4a,3gp,3g2,mj2", "vcodec": "h264", "pix_fmt": "yuv420p", "acodec": "aac",
            "has_audio": True}
    base.update(over)
    return base


def test_platform_table():
    table = platform_table(_info())
    assert [t["platform"] for t in table] == ["tiktok", "shorts", "reels"] and {t["status"] for t in table} == {"ok"}

    long = {t["platform"]: t for t in platform_table(_info(duration=200.0))}
    assert long["tiktok"]["status"] == "ok" and long["shorts"]["status"] == "fail" and long["reels"]["status"] == "fail"
    row = next(r for r in long["shorts"]["rows"] if r["what"] == "длина")
    assert row["value"] == "200.0 с" and row["need"] == "≤ 180 с" and row["mark"] == "✗"

    wide = {t["platform"]: t for t in platform_table(_info(width=1920, height=1080), "youtube,tt")}
    assert list(wide) == ["shorts", "tiktok"] and wide["shorts"]["status"] == "fail" and wide["tiktok"]["status"] == "warn"

    odd = {t["platform"]: t for t in platform_table(_info(width=720, height=1280, fps=120.0, acodec="mp3",
                                                         vcodec="prores", size_bytes=400 * 1024 * 1024))}
    rows = {r["what"]: r["status"] for r in odd["reels"]["rows"]}
    assert rows == {"кадр": "warn", "fps": "warn", "длина": "ok", "контейнер": "ok", "видео": "fail", "цвет": "ok",
                    "звук": "warn", "вес": "fail"}
    assert {r["what"]: r["status"] for r in odd["shorts"]["rows"]}["вес"] == "ok"


def test_platform_rows_from_a_real_file_and_contact_sheet(tmp_path):
    path = _ffmpeg(tmp_path, "real.mp4", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30:d=2", "-f", "lavfi",
                   "-i", "sine=f=440:d=2:sample_rate=48000", "-c:a", "aac", "-shortest")
    sheet = tmp_path / "sheet.jpg"
    result = C.check_file(path, sheet_path=sheet, tiles=6)
    shorts = next(p for p in result["platforms"] if p["platform"] == "shorts")
    rows = {r["what"]: r for r in shorts["rows"]}
    assert rows["кадр"]["value"] == "1080×1920" and rows["кадр"]["status"] == "ok"
    assert rows["контейнер"]["status"] == "ok" and rows["видео"]["value"] == "H.264" and rows["звук"]["value"] == "AAC"
    assert sheet.is_file() and result["sheet"]["tiles"] == 6 and len(result["sheet"]["times"]) == 6
    assert set(result["sheet"]["zones"]) == {"tiktok", "shorts", "reels"}
    from PIL import Image

    with Image.open(sheet) as img:
        assert img.size == (6 * 216, 30 + 384)
    assert _by(result, "faces") or any("лица" in s for s in result["not_checked"])
    assert any("текст под интерфейсом" in s for s in result["not_checked"])


# ---------------------------------------------------------------- Gauntlet


def test_gauntlet_rounds_table(tmp_path, monkeypatch):
    from app.settings import settings

    monkeypatch.setattr(settings, "runtime_dir", tmp_path / "runtime")
    assert G.table(7)["rounds"] == [] and G.table(7)["summary"] is None
    first = G.add_round(7, items=[{"finding": "титр под кнопками TikTok → поднять", "severity": "P0", "t": "3.2"},
                                  "концовка обрывается"], reviewer="сабагент-1", render_clip_id=11,
                        brief="мем для TikTok", measures={"lufs": -14.3, "true_peak": -1.6, "junk": [1]})
    assert first["round"] == 1 and first["entry"]["verdict"] == "ещё проход"
    assert first["entry"]["measures"] == {"lufs": -14.3, "true_peak": -1.6}
    assert first["summary"]["open_p0"] == 1 and first["summary"]["open_p1"] == 1
    second = G.add_round(7, items=[{"id": "1", "finding": "титр под кнопками", "severity": "P0", "status": "исправлено"},
                                   {"id": "2", "finding": "концовка", "status": "partial", "severity": "P2"},
                                   {"finding": "титр закрыл лицо", "severity": "P1", "regression": True}])
    assert second["entry"]["verdict"] == "ещё проход" and second["summary"]["regressions"] == 1
    assert second["summary"]["fixed"] == 1 and "warning" not in second
    third = G.add_round(7, items=[{"finding": "титр закрыл лицо", "status": "fixed"}])
    assert third["entry"]["verdict"] == "сдавать"
    fourth = G.add_round(7, items=["ещё мелочь"], verdict="сдавать")
    assert "больше 3" in fourth["warning"]
    data = G.table(7)
    assert [r["round"] for r in data["rows"]] == [1, 1, 2, 2, 2, 3, 4] and data["brief"] == "мем для TikTok"
    assert data["rows"][4]["regression"] is True and data["rows"][2]["status_label"] == "исправлено"
    assert data["lines"][0].startswith("круг 1 · P0 · не исправлено · t=3.2")
    for bad in ([], [{"finding": ""}], [{"finding": "x", "severity": "P9"}], [{"finding": "x", "status": "maybe"}]):
        with pytest.raises(G.GauntletError):
            G.add_round(7, items=bad)
    with pytest.raises(G.GauntletError):
        G.add_round(7, items=["x"], verdict="может быть")


# ---------------------------------------------------------------- клип сервиса: HTTP и MCP


def test_clip_qc_api_and_tools_on_latest_render(tmp_path, monkeypatch):
    from app.agent_tools import ImageResult, ToolContext, run_tool
    from app.settings import settings
    from test_clip_spec import _setup

    client, store, source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    assert client.post(f"/api/clip-plans/{plan['id']}/qc", json={}).status_code == 400  # рендера ещё нет
    clip = store.create_clip(source["id"], clip_plan_id=plan["id"], status="queued")
    settings.clip_dir.mkdir(parents=True, exist_ok=True)
    video = _moving(settings.clip_dir, f"qc-{clip['id']}.mp4", d=3, vf="drawbox=c=white:t=fill:enable='eq(n,30)'")
    store.finish_clip_render(clip["id"], "succeeded", output_path=video, duration_sec=3.0)

    res = client.post(f"/api/clip-plans/{plan['id']}/qc", json={"tiles": 4, "platforms": ["tiktok"]})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["render_clip_id"] == clip["id"] and body["sheet"]["url"].startswith(f"/api/clip-plans/{plan['id']}/qc/")
    flash = next(f for f in body["findings"] if f["check"] == "flash")
    assert flash["status"] == "fail" and "clip_t" in flash
    assert client.get(f"/api/clip-plans/{plan['id']}/qc").json()["result"]["summary"] == body["summary"]
    sheet = client.get(f"/api/clip-plans/{plan['id']}/qc/sheet.jpg")
    assert sheet.status_code == 200 and sheet.headers["content-type"] == "image/jpeg"

    added = client.post(f"/api/clip-plans/{plan['id']}/gauntlet/rounds",
                        json={"items": [{"finding": "вспышка на 1.0 с", "severity": "P0", "t": "1.0"}]})
    assert added.status_code == 200 and added.json()["round"] == 1
    assert client.post(f"/api/clip-plans/{plan['id']}/gauntlet/rounds", json={"items": []}).status_code == 400
    assert client.get(f"/api/clip-plans/{plan['id']}/gauntlet").json()["summary"]["open_p0"] == 1

    ctx = ToolContext(store=store, clip_plan_id=plan["id"])
    out, ok = run_tool(ctx, "check_render", {"tiles": 4, "platforms": ["tiktok"]}, validate=True)
    assert ok and isinstance(out, ImageResult) and out.mime_type == "image/jpeg"
    assert any(line.startswith("✗ Вспышки в 1 кадр") for line in out.info["lines"]) and out.info["not_checked"]
    out, ok = run_tool(ctx, "check_render", {"image": False, "faces": False}, validate=True)
    assert ok, out
    assert isinstance(out, dict) and out["sheet"]["url"] and "gauntlet_log" in out["hint"]
    table, ok = run_tool(ctx, "gauntlet_log", {}, validate=True)
    assert ok and table["summary"]["round"] == 1 and "Кругов: 1 из 3" in table["note"]
    more, ok = run_tool(ctx, "gauntlet_log", {"items": [{"finding": "вспышка", "status": "fixed"}]}, validate=True)
    assert ok and more["round"] == 2 and more["entry"]["verdict"] == "сдавать"
