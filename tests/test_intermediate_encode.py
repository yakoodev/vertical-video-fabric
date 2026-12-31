"""Основа под слоями: быстрое сжатие с запасом, без слоёв — всё как раньше."""
from pathlib import Path

from app.render_args import build_ffmpeg_render_args
from app.render_presets import intermediate_encode, needs_compositor
from app.transitions import build_join_args, normalize_transition

PRESET = {"output_width": 1080, "output_height": 1920, "fps": 30, "video_bitrate": "6M", "extra_json": '{"crf": 23, "note": 1}'}


def _args(preset, tmp_path):
    return build_ffmpeg_render_args(Path("s.mp4"), tmp_path / "p.mp4", 0, 2, preset)


def test_without_layers_unchanged(tmp_path):
    for motion in (None, {}, {"layers": [], "camera": []}):
        assert not needs_compositor(motion)
        assert intermediate_encode(PRESET, motion) is PRESET
    args = _args(PRESET, tmp_path)
    assert "-preset" not in args and args[args.index("-crf") + 1] == "23" and args[args.index("-b:v") + 1] == "6M"


def test_with_layers_fast_and_better(tmp_path):
    out = intermediate_encode(PRESET, {"layers": [{"id": "a"}]})
    assert PRESET["video_bitrate"] == "6M" and out["extra_json"]["note"] == 1  # исходный пресет не тронут
    args = _args(out, tmp_path)
    assert args[args.index("-preset") + 1] == "veryfast" and args[args.index("-crf") + 1] == "18" and "-b:v" not in args


def test_better_crf_kept_and_other_codec_untouched():
    layers = {"camera": [{"t": 0}]}
    assert intermediate_encode({"extra_json": {"crf": 12}}, layers)["extra_json"]["crf"] == 12
    other = {"video_codec": "libx265"}
    assert intermediate_encode(other, layers) is other


def test_join_passes_x264_preset(tmp_path):
    base = dict(has_audio=False, crf=18)
    parts, join = [Path("a.mp4"), Path("b.mp4")], normalize_transition({"type": "fade"})
    args = build_join_args(parts, [2.0, 2.0], tmp_path / "o.mp4", join, x264_preset="veryfast", **base)
    assert args[args.index("-preset") + 1] == "veryfast"
    assert "-preset" not in build_join_args(parts, [2.0, 2.0], tmp_path / "o.mp4", join, **base)
