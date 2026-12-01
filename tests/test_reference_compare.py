"""Камера по планам референса, клип против референса цифрами, лист «референс и наш», кадры «до | после» правки и
«сначала посмотри рендер» перед сдачей в ленту (app/references_camera.py, app/reference_compare.py,
app/fix_proof.py, app/render_views.py).

Синтетика ffmpeg lavfi: текстура (шум + размытие) — чтобы у потока было за что зацепиться; камера — crop/zoompan.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from app import references_camera as RC

TEX = "nullsrc=s=1600x900:d=1,geq=lum='random(1)*255':cb=128:cr=128,gblur=sigma=4,eq=contrast=6"
CAMERA_GRAPH = (
    "[0:v][1:v]overlay,split=3[a][b][c];"
    "[a]trim=0:1.5,setpts=PTS-STARTPTS,crop=480:270:x=300:y=300[s];"
    "[b]trim=0:1.5,setpts=PTS-STARTPTS,crop=480:270:x='300+n*5':y=300[p];"
    "[c]trim=0:1.5,setpts=PTS-STARTPTS,zoompan=z='1+0.012*on':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
    ":s=480x270:fps=30[z];[s][p][z]concat=n=3[v]"
)


def _ffmpeg(*args: str) -> None:
    from test_api_pipeline import _require_ffmpeg

    _require_ffmpeg()
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], check=True, timeout=120)


def _camera_video(folder: Path) -> Path:
    """Три плана по 1.5 с: камера стоит → панорама вправо (картинка едет влево) → наезд."""
    tex, out = folder / "tex.png", folder / "camera.mp4"
    if not tex.is_file():
        _ffmpeg("-f", "lavfi", "-i", TEX, "-frames:v", "1", str(tex))
    _ffmpeg("-f", "lavfi", "-i", "color=c=black:s=1600x900:r=30:d=4.5", "-i", str(tex), "-filter_complex",
            CAMERA_GRAPH, "-map", "[v]", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(out))
    return out


def _long_shot(path: Path, d: float = 6.0, extra: tuple[str, ...] = ()) -> Path:
    _ffmpeg("-f", "lavfi", "-i", f"testsrc2=s=360x640:r=30:d={d}", "-f", "lavfi", "-i",
            f"sine=f=440:d={d}:sample_rate=48000", *extra, "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path))
    return path


# --------------------------------------------------------------------------- #
# Камера и надписи
# --------------------------------------------------------------------------- #


def test_camera_moves_per_shot_static_pan_push_in(tmp_path):
    out = RC.shot_moves(_camera_video(tmp_path), [1.5, 3.0], 4.5)
    moves = [s["move"] for s in out["shots"]]
    assert moves == ["static", "pan_right", "push_in"], out["shots"]
    assert [s["label"] for s in out["shots"]] == ["стоит", "панорама вправо", "наезд"]
    assert out["shots"][1]["pan"][0] < -0.2 and out["shots"][2]["zoom"] > RC.ZOOM_MIN
    assert out["moving_share"] == pytest.approx(2 / 3, abs=0.01) and out["judged"] == 3
    assert out["summary"].startswith("камера двигается в 67 % планов")


def test_classify_shake_and_flat_pure():
    width, fps = 320, 30.0
    shaky = [[(6.0, 0.0, 0.0, 0.0), (-6.0, 1.0, 0.0, 0.0), (6.0, -1.0, 0.0, 0.0), (-6.0, 0.0, 0.0, 0.0)]]
    got = RC.classify(shaky, fps, width)
    assert got["move"] == "shake" and got["jitter"] > RC.SHAKE_JITTER
    tilt = [[(0.0, -2.0, 0.0, 0.0)] * 5]
    assert RC.classify(tilt, fps, width)["move"] == "tilt_down"
    assert RC.classify([[]], fps, width)["move"] is None


def test_text_area_finds_lines_of_text_not_flat_frames():
    import cv2
    import numpy as np

    plain = np.full((640, 360, 3), 40, np.uint8)
    text = plain.copy()
    for k, line in enumerate(("BIG HOOK", "LINE TWO")):
        cv2.putText(text, line, (20, 200 + 60 * k), cv2.FONT_HERSHEY_DUPLEX, 1.4, (255, 255, 255), 3, cv2.LINE_AA)
    assert RC.text_area(plain) == 0.0
    assert RC.text_area(text) >= RC.TEXT_MIN_AREA


# --------------------------------------------------------------------------- #
# Сравнение (чистое)
# --------------------------------------------------------------------------- #


def _fp(cuts: list[float], duration: float, moving: float, text: float, lufs: float) -> dict:
    from app.reference_compare import shot_stats

    return {"basis": "render", "duration": duration, "shots": shot_stats(cuts, duration),
            "camera": {"moving_share": moving, "share": {"push_in": moving, "static": 1 - moving}, "judged": 10},
            "text": {"frames_share": text}, "loudness": {"integrated_lufs": lufs}}


def test_compare_findings_have_numbers_and_fixes():
    from app.reference_compare import compare

    ref = _fp([1.2 * k for k in range(1, 25)], 30.0, 0.7, 0.8, -10.0)
    ours = _fp([3.1, 6.2, 9.3, 12.4, 15.5, 18.6, 21.7, 24.8, 27.9], 30.0, 0.2, 0.3, -20.0)
    findings, skipped = compare(ours, ref)
    by = {f["check"]: f for f in findings}
    assert set(by) == {"cut_rate", "shot_len", "camera", "text", "loudness"}
    assert all(f["status"] == "warn" for f in findings)
    assert "у рефа склейка раз в 1.2 с" in by["shot_len"]["text"] and "у тебя раз в 3.0 с" in by["shot_len"]["text"]
    assert "→ режь чаще" in by["shot_len"]["text"] and "≈ 24 склеек" in by["cut_rate"]["text"]
    assert "наезд" in by["camera"]["text"] and "в 5 из 10 планов" in by["camera"]["text"]
    assert "→ текста больше" in by["text"]["text"] and "громче на 10 дБ" in by["loudness"]["text"]
    assert any("не распознавание" in s for s in skipped)

    same, _ = compare(_fp([1.2 * k for k in range(1, 25)], 30.0, 0.7, 0.8, -14.5), ref)
    assert {f["check"]: f["status"] for f in same}["loudness"] == "ok"  # цель сервиса −14: не правим
    assert {f["status"] for f in same if f["check"] != "loudness"} == {"ok"}


# --------------------------------------------------------------------------- #
# Клип сервиса: инструменты, HTTP, доказательства, сдача
# --------------------------------------------------------------------------- #


@pytest.fixture
def env(tmp_path, monkeypatch):
    from app import projects as P
    from app import references as R
    from app.settings import settings
    from test_clip_spec import _setup
    from test_references import _video

    client, store, source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    monkeypatch.setenv("REFERENCES_DIR", str(tmp_path / "refs"))
    project = P.create_project(store, "Канал")
    P.set_source_project(store, source["id"], project["id"])
    ref = R.create_from_file(store, project["id"], _video(tmp_path / "ref.mp4"), title="Пример", pinned=True)
    assert R.process_pending(store) == 1
    ref = R.get_reference(store, ref["id"])
    assert ref["status"] == "ready", ref["error"]
    settings.clip_dir.mkdir(parents=True, exist_ok=True)

    def render(name: str, extra: tuple[str, ...] = ()) -> dict:
        clip = store.create_clip(source["id"], clip_plan_id=plan["id"], status="queued")
        path = _long_shot(settings.clip_dir / f"{name}-{clip['id']}.mp4", extra=extra)
        store.finish_clip_render(clip["id"], "succeeded", output_path=str(path), duration_sec=6.0)
        return store.get_clip(clip["id"])

    return client, store, plan, ref, render


def test_reference_analysis_has_camera_per_shot(env):
    _client, _store, _plan, ref, _render = env
    camera = ref["analysis"]["camera"]
    assert len(camera["shots"]) == 4 and {"move", "label", "speed_label"} <= set(camera["shots"][2])
    assert "share" in camera and "summary" in camera


def test_compare_tool_sheet_proof_and_feed_gate(env, tmp_path):
    from app import render_views as RV
    from app.agent_tools import ImageResult, ToolContext, run_tool
    from app.settings import settings

    client, store, plan, ref, render = env
    ctx = ToolContext(store=store, clip_plan_id=plan["id"])
    # Рендера нет — сравнение по плану, камера и прочее не сравниваются
    out, ok = run_tool(ctx, "compare_to_reference", {}, validate=True)
    assert ok, out
    assert out["basis"] == "plan" and out["reference_id"] == ref["id"]
    assert any("рендера нет" in s for s in out["not_checked"])

    first = render("before", ("-vf", "drawbox=x=0:y=0:w=360:h=200:c=red:t=fill"))
    out, ok = run_tool(ctx, "compare_to_reference", {"reference_id": ref["id"]}, validate=True)
    assert ok, out
    assert out["basis"] == "render" and out["render_clip_id"] == first["id"]
    shot = next(f for f in out["findings"] if f["check"] == "shot_len")
    assert "у рефа склейка раз в 1.5 с" in shot["text"] and "у тебя раз в 6.0 с" in shot["text"], shot
    assert any(line.startswith("! Склейки в минуту") for line in out["lines"])
    assert out["ours"]["camera"] is not None and out["reference"]["loudness"]["integrated_lufs"] is not None

    # Сдача без просмотра — отказ, понятный по-русски
    work, ok = run_tool(ToolContext(store=store), "feed_create_work", {"title": "Ролик"}, validate=True)
    assert ok, work
    add = {"work_id": work["work_id"], "variants": [{"render_clip_id": first["id"]}]}
    refused, ok = run_tool(ToolContext(store=store), "feed_add_version", add, validate=True)
    assert not ok and "не открывал" in refused["error"] and "force=true" in refused["error"]

    # Лист «референс и наш» — картинка и отметка «посмотрел»
    sheet, ok = run_tool(ctx, "reference_compare_sheet", {"rows": 4}, validate=True)
    assert ok and isinstance(sheet, ImageResult) and sheet.mime_type == "image/jpeg"
    assert len(sheet.info["rows"]) == 4 and sheet.info["render_clip_id"] == first["id"]
    assert RV.marks(first["id"])[0]["tool"] == "reference_compare_sheet"
    done, ok = run_tool(ToolContext(store=store), "feed_add_version", add, validate=True)
    assert ok and "forced" not in done

    # Новый рендер — снова не смотрели; force — проходит и пишется в журнал
    second = render("after")
    add2 = {"work_id": work["work_id"], "variants": [{"clip_plan_id": plan["id"]}]}
    refused, ok = run_tool(ToolContext(store=store), "feed_add_version", add2, validate=True)
    assert not ok and f"#{second['id']}" in refused["error"]
    forced, ok = run_tool(ToolContext(store=store), "feed_add_version",
                          {**add2, "force": True, "force_reason": "владелец: сдай так"}, validate=True)
    assert ok and "force" in forced["forced"]
    log = (Path(settings.runtime_dir) / "render_views_forced.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(log[-1])["render_clip_ids"] == [second["id"]]

    # Кадры «до | после»: прошлый рендер и нынешний в ту же секунду
    proof, ok = run_tool(ctx, "fix_proof", {"t": 1.0, "region": [0, 0, 1, 0.3]}, validate=True)
    assert ok and isinstance(proof, ImageResult), proof
    assert (proof.info["before_render_id"], proof.info["after_render_id"]) == (first["id"], second["id"])
    assert client.get(proof.info["url"]).status_code == 200
    assert client.get("/api/qc-proofs/..%2Fapp.sqlite").status_code == 404

    # Круг проверяющего: «исправлено» с t — доказательство прикладывается само
    r1, ok = run_tool(ctx, "gauntlet_log", {"items": [{"finding": "красная плашка закрыла верх → убрать",
                                                       "severity": "P1", "t": "1.0"}],
                                            "render_clip_id": first["id"]}, validate=True)
    assert ok, r1
    r2, ok = run_tool(ctx, "gauntlet_log", {"items": [{"id": "1", "finding": "плашка", "status": "fixed",
                                                       "t": "1.0"}], "render_clip_id": second["id"]}, validate=True)
    assert ok, r2
    item = r2["entry"]["items"][0]
    assert item["proof"]["before_render_id"] == first["id"] and item["proof"]["after_render_id"] == second["id"]
    table, ok = run_tool(ctx, "gauntlet_log", {}, validate=True)
    assert ok and "proofs_first" in table and table["rows"][-1]["proof"]["url"]


def test_reference_compare_http(env):
    client, _store, plan, ref, render = env
    base = f"/api/clip-plans/{plan['id']}/reference-compare"
    last = client.get(base).json()
    assert last["result"] is None and [r["id"] for r in last["references"]] == [ref["id"]]
    render("one")
    res = client.post(base, json={"reference_id": ref["id"]})
    assert res.status_code == 200, res.text
    body = res.json()["result"]
    assert body["basis"] == "render" and body["findings"] and body["lines"]
    assert client.get(base).json()["result"]["checked_at"] == body["checked_at"]
    sheet = client.post(f"{base}/sheet", json={"rows": 3})
    assert sheet.status_code == 200 and len(sheet.json()["rows"]) == 3
    jpg = client.get(f"{base}/sheet.jpg")
    assert jpg.status_code == 200 and jpg.headers["content-type"] == "image/jpeg"
    assert client.post(base, json={"reference_id": 99999}).status_code == 400


def test_critique_proofs_for_fixed_previous_items(tmp_path, monkeypatch):
    from app import fix_proof as FP
    from app.settings import settings

    monkeypatch.setattr(settings, "runtime_dir", tmp_path / "runtime")
    before = _long_shot(tmp_path / "b.mp4", d=3, extra=("-vf", "drawbox=x=0:y=0:w=360:h=200:c=red:t=fill"))
    after = _long_shot(tmp_path / "a.mp4", d=3)
    previous = [{"id": "1", "status": "исправлено"}, {"id": "2", "status": "осталось"}, {"id": "3", "status": "частично"}]
    items = [{"id": "1", "t": "1.5"}, {"id": "2", "t": "2"}, {"id": "3", "t": "что-то"}]
    assert FP.critique_proofs(previous, items, before, after, "critique_plan-1_x") == 1
    assert previous[0]["proof"]["url"].startswith("/api/qc-proofs/") and "proof" not in previous[1]
    assert FP.proof_file(previous[0]["proof"]["url"].rsplit("/", 1)[1]) is not None
    assert FP.parse_t("0:12,5 с") == 12.5 and FP.parse_t("12.3–14") == 12.3 and FP.parse_t("нет") is None
