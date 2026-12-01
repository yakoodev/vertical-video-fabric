"""Медиа-инструменты (app/media_*.py): плавное слоу, фон без зелёнки, стереть надпись — модели подменены.

Настоящие модели — tests/test_media_models_smoke.py (только при весах и VVF_MEDIA_SMOKE=1)."""

from __future__ import annotations

import contextlib
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from app.agent_tools import ToolContext, run_tool
from app.clip_history import snapshot


def _ffmpeg() -> None:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("нет ffmpeg")


def _video(path: Path, seconds: float = 1.0, fps: int = 10, size: str = "64x48", audio: bool = True) -> Path:
    args = ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s={size}:r={fps}:d={seconds}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={seconds}", "-c:a", "aac",
                 "-shortest"]
    subprocess.run([*args, "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True, capture_output=True)
    return path


def _streams(path: Path) -> list[dict]:
    out = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_entries",
                          "stream=codec_type,codec_name,nb_read_frames,avg_frame_rate,duration:stream_tags",
                          "-of", "json", str(path)], check=True, capture_output=True, text=True).stdout
    return json.loads(out)["streams"]


class _FakeRife:
    """Вместо RIFE — смесь двух кадров (проверяем конвейер, а не модель)."""

    def __init__(self):
        self.calls = 0

    def pair(self, a, b):
        self.a, self.b = a.astype(np.float32), b.astype(np.float32)

    def at(self, t):
        self.calls += 1
        return (self.a * (1 - t) + self.b * t).astype(np.uint8)


def _fake_opener(obj):
    @contextlib.contextmanager
    def opener(_label=""):
        yield obj

    return opener


def _circle_matter(rgb):
    h, w = rgb.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    return (((xx - w / 2) ** 2 + (yy - h / 2) ** 2) < (min(w, h) / 4) ** 2).astype(np.float32)


@pytest.fixture
def store(tmp_path, monkeypatch):
    from app.crypto import CookieCipher
    from app.db import Database
    from app.settings import settings
    from app.store import AppStore

    data = tmp_path / "data"
    monkeypatch.setattr(settings, "data_dir", data)
    data.mkdir(parents=True)
    st = AppStore(Database(data / "app.sqlite"), CookieCipher(data / "secret.key"))
    st.db.init()
    return st


# ------------------------------------------------------------------ реестр, модули, модели


def test_tools_live_in_media_module_and_chat_groups():
    from app import agent_tools, chat_tools, modules

    reg = agent_tools.registry()
    names = {"slowmo", "cutout", "erase_region", "media_job_status"}
    assert names <= set(reg)
    assert {modules.module_of_tool(n) for n in names} == {"media_tools"}
    assert all(reg[n].scope == "global" for n in names)
    assert "slowmo" in chat_tools.GROUPS["cuts"][1] and "cutout" in chat_tools.GROUPS["cuts"][1]
    assert {"cutout", "erase_region"} <= set(chat_tools.GROUPS["assets"][1])
    assert "smooth" in reg["set_segment_speed"].parameters["properties"]


def test_models_are_permissive_pinned_and_found_by_env_dir(tmp_path, monkeypatch):
    from app import media_models as mm

    assert {s.licence for s in mm.MODELS.values()} <= {"MIT", "Apache-2.0"}
    for spec in mm.MODELS.values():
        if spec.repo:
            assert len(spec.revision) == 40 and len(spec.sha256) == 64, spec.id
    assert mm.MODELS["lama"].gpu is False
    monkeypatch.setenv(mm.ENV_DIR, str(tmp_path))
    monkeypatch.setattr(mm, "HOST_DIR", tmp_path / "none")
    assert mm.models_dirs()[0] == tmp_path
    assert mm.find("lama") is None
    target = tmp_path / mm.MODELS["lama"].file
    target.parent.mkdir(parents=True)
    target.write_bytes(b"0" * (2 * 1024 * 1024))
    assert mm.find("lama") == target
    assert {row["id"]: row["present"] for row in mm.status()}["lama"] is True


def test_rife_is_never_downloaded_and_says_where_to_put_it(tmp_path, monkeypatch):
    from app import media_models as mm

    monkeypatch.setenv(mm.ENV_DIR, str(tmp_path))
    monkeypatch.setattr(mm, "HOST_DIR", tmp_path / "none")
    with pytest.raises(mm.MediaModelError, match="export_rife_onnx"):
        mm.ensure("rife")


def test_download_refuses_wrong_checksum_and_cleans_up(tmp_path, monkeypatch):
    from app import media_models as mm

    monkeypatch.setenv(mm.ENV_DIR, str(tmp_path))
    monkeypatch.setattr(mm, "HOST_DIR", tmp_path / "none")

    def fake_fetch(url, dest, spec, proxy=""):
        assert "huggingface.co/opencv/inpainting_lama/resolve/" in url
        dest.write_bytes(b"x")
        raise mm.MediaModelError("контрольная сумма не совпала")

    monkeypatch.setattr(mm, "_fetch", fake_fetch)
    with pytest.raises(mm.MediaModelError, match="сумма"):
        mm.ensure("lama")
    assert not list(tmp_path.rglob("*.part"))
    monkeypatch.setenv(mm.ENV_DOWNLOAD, "0")
    with pytest.raises(mm.MediaModelError, match="загрузка выключена"):
        mm.ensure("lama")


# ------------------------------------------------------------------ слоу


def test_plan_factor_picks_the_smallest_power_of_two():
    from app.media_slowmo import plan_factor

    assert plan_factor(30, 30, 0.5) == 2
    assert plan_factor(30, 30, 0.25) == 4
    assert plan_factor(30, 30, 0.3) == 4
    assert plan_factor(24, 30, 0.5) == 4
    assert plan_factor(60, 30, 0.5) is None  # кадров и так хватает
    assert plan_factor(30, 30, 1.0) is None


def test_interpolate_stream_draws_between_and_repeats_on_cuts():
    from app.media_slowmo import interpolate_stream

    frames = [np.full((8, 8, 3), v, np.uint8) for v in (0, 20, 40, 250)]  # 40 → 250 — склейка
    fake, stats = _FakeRife(), {}
    out = list(interpolate_stream(frames, 2, fake, stats=stats))
    assert len(out) == len(frames) * 2
    assert [int(f[0, 0, 0]) for f in out] == [0, 10, 20, 30, 40, 40, 250, 250]
    assert stats == {"drawn": 2, "cuts": 1} and fake.calls == 2


def test_run_interpolation_slowmo_and_highfps(tmp_path):
    _ffmpeg()
    from app.media_slowmo import run_interpolation

    src = _video(tmp_path / "src.mp4", seconds=1.0, fps=10)
    slow = run_interpolation(src, 0.0, 1.0, 2, tmp_path / "slow.mp4", audio="stretch",
                             opener=_fake_opener(_FakeRife()))
    assert slow["frames_out"] == 20 and slow["drawn"] == 9 and slow["duration"] == pytest.approx(2.0)
    kinds = {s["codec_type"]: s for s in _streams(tmp_path / "slow.mp4")}
    assert int(kinds["video"]["nb_read_frames"]) == 20 and float(kinds["video"]["duration"]) == pytest.approx(2.0, 0.1)
    assert float(kinds["audio"]["duration"]) == pytest.approx(2.0, abs=0.15)  # звук растянут
    high = run_interpolation(src, 0.0, 1.0, 4, tmp_path / "high.mkv", mode="highfps", max_side=None,
                             opener=_fake_opener(_FakeRife()))
    assert high["frames_out"] == 40 and high["duration"] == pytest.approx(1.0)
    streams = {s["codec_type"]: s for s in _streams(tmp_path / "high.mkv")}
    assert streams["video"]["avg_frame_rate"] == "40/1" and streams["audio"]["codec_name"] == "flac"
    mute = run_interpolation(src, 0.0, 0.5, 2, tmp_path / "mute.mp4", audio="mute", opener=_fake_opener(_FakeRife()))
    assert mute["audio"] == "mute" and {s["codec_type"] for s in _streams(tmp_path / "mute.mp4")} == {"video"}


def test_run_interpolation_limits(tmp_path):
    _ffmpeg()
    from app.media_slowmo import MAX_SOURCE_SEC, SlowmoError, run_interpolation

    src = _video(tmp_path / "src.mp4", seconds=1.0, fps=10)
    with pytest.raises(SlowmoError, match="factor"):
        run_interpolation(src, 0, 1, 3, tmp_path / "x.mp4", opener=_fake_opener(_FakeRife()))
    with pytest.raises(SlowmoError, match="короче"):
        run_interpolation(src, 0.5, 0.55, 2, tmp_path / "x.mp4", opener=_fake_opener(_FakeRife()))
    long_src = _video(tmp_path / "long.mp4", seconds=MAX_SOURCE_SEC + 1, fps=5, audio=False)
    with pytest.raises(SlowmoError, match="до 10"):
        run_interpolation(long_src, 0, MAX_SOURCE_SEC + 1, 2, tmp_path / "x.mp4", opener=_fake_opener(_FakeRife()))


def test_smooth_flag_is_stored_only_for_forward_slowdown():
    from app.piece_speed import attach, describe, normalize_speed

    assert normalize_speed([{"piece": 1, "speed": 0.5, "smooth": True}]) == [{"piece": 1, "speed": 0.5, "smooth": True}]
    assert normalize_speed([{"piece": 1, "speed": 2, "smooth": True}]) == [{"piece": 1, "speed": 2.0}]
    assert "smooth" not in normalize_speed([{"piece": 1, "speed": 0.5, "reverse": True, "smooth": True}])[0]
    seg = attach([{"id": 1, "start_sec": 0, "end_sec": 2}], {"speed": [{"piece": 1, "speed": 0.5, "smooth": True}]})[0]
    assert seg["speed_smooth"] is True and describe(seg) == "×0.5 плавно"


def test_set_segment_speed_smooth_through_the_tool(tmp_path, monkeypatch):
    from test_cuts import _mock_render

    store, _service, plan, _preset, _calls = _mock_render(tmp_path, monkeypatch, [(0, 6), (10, 16)])
    ctx = ToolContext(store=store, clip_plan_id=plan["id"], on_first_change=lambda: snapshot(store, plan["id"], "т"))
    out, ok = run_tool(ctx, "set_segment_speed", {"piece": 0, "speed": 0.5, "smooth": True})
    assert ok, out
    assert out["smooth"] is True and "smooth_note" in out
    fresh = store.get_clip_plan(plan["id"])
    assert fresh["segments"][0]["speed_smooth"] is True
    out, ok = run_tool(ctx, "set_segment_speed", {"piece": 1, "speed": 2, "smooth": True})
    assert not ok and "только замедление" in out["error"]
    out, ok = run_tool(ctx, "set_segment_speed", {"piece": 0, "speed": 0.4})
    assert ok and any("smooth: true" in w for w in out.get("warnings", []))


def test_render_feeds_smooth_piece_from_interpolated_file(tmp_path, monkeypatch):
    from test_cuts import _mock_render

    store, service, plan, preset, calls = _mock_render(tmp_path, monkeypatch, [(0, 6)])
    seg_id = plan["segments"][0]["id"]
    store.set_clip_plan_render_settings(plan["id"], {"speed": [{"piece": seg_id, "speed": 0.5, "smooth": True}]})
    high = tmp_path / "high.mkv"
    seen = {}

    def fake_smooth(source, segment, fps):
        seen.update(fps=fps, smooth=segment.get("speed_smooth"))
        return {"path": high, "start": 0.0, "end": 6.0, "base_fps": 50.0, "factor": 2}

    monkeypatch.setattr("app.render_montage._smooth_input", fake_smooth)
    service.render_clip_plan(plan["id"], ffmpeg_preset_id=preset["id"])
    part = next(c for c in calls if any("part-000" in str(a) for a in c))
    assert part[part.index("-i") + 1] == str(high) and part[part.index("-ss") + 1].startswith("0")
    graph = part[part.index("-filter_complex") + 1]
    assert "fps=50" in graph and "setpts=(PTS-STARTPTS)/0.5,fps=25" in graph
    assert part[part.index("-frames:v") + 1] == str(12 * 25)
    assert seen == {"fps": 25.0, "smooth": True}


def test_smooth_input_falls_back_when_model_fails(tmp_path, monkeypatch):
    _ffmpeg()
    from app import media_slowmo

    src = _video(tmp_path / "src.mp4", seconds=1.0, fps=10)
    seg = {"id": 3, "start_sec": 0.0, "end_sec": 1.0, "speed": 0.5, "speed_smooth": True}
    monkeypatch.setattr(media_slowmo, "highfps_cached", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("нет")))
    assert media_slowmo.smooth_input({"local_path": str(src)}, seg, 30.0) is None
    monkeypatch.setattr(media_slowmo, "highfps_cached", lambda *a, **k: tmp_path / "h.mkv")
    got = media_slowmo.smooth_input({"local_path": str(src)}, seg, 30.0)
    assert got["factor"] == 8 and got["base_fps"] == 60.0  # 10 к/с → нужно 60: ×8
    assert media_slowmo.smooth_input({"local_path": str(src)}, {**seg, "speed_smooth": False}, 30.0) is None


# ------------------------------------------------------------------ фон


def test_cutout_image_crops_to_object_and_warns_on_empty():
    from app.media_cutout import cutout_image

    rgb = np.full((100, 200, 3), 90, np.uint8)
    res = cutout_image(rgb, _circle_matter)
    h, w = res["rgba"].shape[:2]
    assert res["rgba"].shape[2] == 4 and w < 200 and h <= 100 and not res["warnings"]
    empty = cutout_image(rgb, lambda x: np.zeros(x.shape[:2], np.float32))
    assert empty["warnings"] and empty["box"] is None


def test_smooth_mask_keeps_calm_edges_but_follows_motion():
    from app.media_cutout import smooth_mask

    prev = np.zeros((2, 2), np.float32)
    now = np.array([[0.1, 0.9], [0.0, 1.0]], np.float32)
    out = smooth_mask(now, prev)
    assert out[0, 0] < 0.1 and out[0, 1] == pytest.approx(0.9)


def test_cutout_video_writes_webm_with_alpha(tmp_path):
    _ffmpeg()
    from app.media_cutout import cutout_video
    from app.montage_assets import alpha_decoder, asset_matte

    src = _video(tmp_path / "src.mp4", seconds=0.5, fps=10, size="96x64")
    out = tmp_path / "cut.webm"
    res = cutout_video(src, out, opener=_fake_opener(_circle_matter), png_dir=tmp_path / "png")
    assert res["frames"] == 5 and res["has_audio"] and len(list((tmp_path / "png").glob("*.png"))) == 5
    video = next(s for s in _streams(out) if s["codec_type"] == "video")
    assert video["codec_name"] == "vp9" and (video.get("tags") or {}).get("ALPHA_MODE") == "1"
    assert alpha_decoder(out) == ["-c:v", "libvpx-vp9"] and asset_matte(out) == "alpha"


def test_cutout_tool_registers_png_asset(store, monkeypatch):
    import app.media_cutout as mc
    from app.tool_core import ImageResult
    from PIL import Image

    from app.media_tools import h_cutout
    from app.montage_assets import assets_dir

    src = assets_dir() / "in.png"
    Image.fromarray(np.full((80, 120, 3), 200, np.uint8)).save(src)
    asset = store.create_montage_asset(kind="image", label="фото", file_path=str(src), original_filename="in.png",
                                       mime_type="image/png", size_bytes=src.stat().st_size, width=120, height=80)
    monkeypatch.setattr(mc, "open_matter", _fake_opener(_circle_matter))
    out = h_cutout(ToolContext(store=store), {"asset_id": asset["id"]})
    assert isinstance(out, ImageResult) and out.mime_type == "image/jpeg"
    made = store.get_montage_asset(out.info["asset_id"])
    assert made["kind"] == "image" and made["file_path"].endswith(".png") and "cutout" in made["tags"]
    with Image.open(made["file_path"]) as img:
        assert img.mode == "RGBA" and img.getextrema()[3][0] == 0


# ------------------------------------------------------------------ надпись


def _caption_image() -> np.ndarray:
    import cv2

    img = np.full((360, 640, 3), (40, 70, 60), np.uint8)
    cv2.rectangle(img, (0, 0), (640, 120), (90, 60, 40), -1)
    cv2.putText(img, "HELLO WORLD TEXT", (90, 300), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (255, 255, 255), 4)
    return img


def test_normalize_boxes_pixels_and_fractions():
    from app.media_erase import EraseError, normalize_boxes

    assert normalize_boxes([[0.1, 0.5, 0.5, 0.25]], 200, 100) == [(20, 50, 100, 25)]
    assert normalize_boxes([{"x": 10, "y": 10, "w": 500, "h": 30}], 200, 100) == [(10, 10, 190, 30)]
    with pytest.raises(EraseError):
        normalize_boxes([["a", 1, 2, 3]], 10, 10)


def test_detect_text_finds_caption_line_not_flat_shapes():
    from app.media_erase import detect_text_boxes

    boxes = detect_text_boxes(_caption_image())
    assert boxes, "надпись не нашлась"
    x, y, w, h = max(boxes, key=lambda b: b[2] * b[3])
    assert 60 <= x <= 120 and 240 <= y + h // 2 <= 310 and w > 300
    assert all(b[1] > 120 for b in boxes)  # край плашки — не текст


def test_erase_changes_only_masked_area_and_caps_mask():
    from app.media_erase import EraseError, erase

    img = _caption_image()

    def painter(rgb, mask):
        out = rgb.copy()
        out[mask > 0] = (40, 70, 60)
        return out

    res = erase(img, auto_text=True, opener=_fake_opener(painter))
    after = res["image"]
    assert after[300 - 15, 200].tolist() != img[300 - 15, 200].tolist() or (after != img).any()
    assert (after[:120] == img[:120]).all()  # плашку сверху не трогали
    assert res["detected"] and res["mask_share"] < 0.2
    with pytest.raises(EraseError, match="слишком много"):
        erase(img, boxes=[[0, 0, 1.0, 0.9]], opener=_fake_opener(painter))
    with pytest.raises(EraseError, match="нечего"):
        erase(np.full((50, 50, 3), 128, np.uint8), auto_text=True, opener=_fake_opener(painter))


def test_erase_tool_needs_target_and_keeps_original(store, monkeypatch):
    import app.media_erase as me
    from PIL import Image

    from app.media_tools import h_erase_region
    from app.montage_assets import assets_dir
    from app.tool_core import ToolError

    src = assets_dir() / "cover.png"
    Image.fromarray(_caption_image()).save(src)
    asset = store.create_montage_asset(kind="image", label="обложка", file_path=str(src), original_filename="c.png",
                                       mime_type="image/png", size_bytes=src.stat().st_size, width=640, height=360)
    monkeypatch.setattr(me, "open_inpainter", _fake_opener(lambda rgb, mask: np.zeros_like(rgb)))
    ctx = ToolContext(store=store)
    with pytest.raises(ToolError, match="boxes"):
        h_erase_region(ctx, {"asset_id": asset["id"]})
    before = src.read_bytes()
    out = h_erase_region(ctx, {"asset_id": asset["id"], "boxes": [[80, 260, 420, 60]]})
    assert out.info["asset_id"] != asset["id"] and src.read_bytes() == before
    assert store.get_montage_asset(out.info["asset_id"])["tags"] == "erased,lama"


def test_long_job_goes_to_background_and_reports(store, monkeypatch):
    import app.media_tools as mt

    monkeypatch.setattr(mt, "SYNC_LIMIT_SEC", -1.0)
    started = mt._run("slowmo", "тест", 10.0, False, lambda: {"ok": True, "asset_id": 7})
    job_id = started["job_id"]
    for _ in range(100):
        view = mt.h_media_job_status(ToolContext(store=store), {"job_id": job_id})
        if view["status"] != "running":
            break
        import time

        time.sleep(0.02)
    assert view["status"] == "done" and view["result"]["asset_id"] == 7
    assert "models" in mt.h_media_job_status(ToolContext(store=store), {})
