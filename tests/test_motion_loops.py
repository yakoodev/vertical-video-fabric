"""Несколько циклов на слой: ``loop`` объектом (как раньше) или списком до 4 циклов, идущих разом.

Движок — frontend/src/motion/animate.ts (layerLoops, applyLoops; node/motion-gaps.test.mjs): здесь нормализация,
читатели loop на бэкенде и idle_drift со списком."""

from __future__ import annotations

import pathlib

from app import motion
from app.motion_fields import _Report
from app.motion_normalize import _normalize_layers

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _norm(layer: dict) -> tuple[dict, list[str]]:
    problems: list[str] = []
    return _normalize_layers([layer], _Report(problems))[0][1], problems


def _dot(**kw) -> dict:
    return {"id": "d", "type": "shape", "start": 0, "end": 4, "x": 0.5, "y": 0.5,
            "props": {"kind": "ellipse", "w": 60, "h": 60, "fill": "#ffd43b"}, **kw}


def test_loop_list_normalized_old_single_unchanged():
    assert motion.MAX_LOOPS == 4
    animate = (ROOT / "frontend" / "src" / "motion" / "animate.ts").read_text(encoding="utf-8")
    assert "export const MAX_LOOPS = 4;" in animate
    # Старый слой: объект как был.
    layer, problems = _norm(_dot(loop={"type": "float", "speed": 1.2, "amount": 0.5}))
    assert layer["loop"] == {"type": "float", "speed": 1.2, "amount": 0.5} and not problems
    layer, _ = _norm(_dot())
    assert layer["loop"] == {"type": "none", "speed": 1, "amount": 1}
    # Список: none и повтор типа выброшены, псевдонимы — наши.
    layer, problems = _norm(_dot(loop=[{"type": "float"}, {"type": "wiggle", "amount": 0.3},
                                       {"type": "float", "amount": 2}, "idle"]))
    assert [l["type"] for l in layer["loop"]] == ["float", "wiggle", "drift"]
    assert any("второй цикл float" in p for p in problems)
    # Остался один — объектом; ни одного — none.
    layer, _ = _norm(_dot(loop=[{"type": "pulse"}, {"type": "none"}]))
    assert layer["loop"] == {"type": "pulse", "speed": 1, "amount": 1}
    layer, _ = _norm(_dot(loop=[]))
    assert layer["loop"]["type"] == "none"
    # Больше четырёх — лишние с пометкой; буквенные циклы у не-текста — похожие.
    layer, problems = _norm(_dot(loop=["float", "wiggle", "pulse", "shake", "blink"]))
    assert len(layer["loop"]) == 4 and any("предел 4" in p for p in problems)
    layer, _ = _norm(_dot(loop=["wave", "wiggle"]))
    assert [l["type"] for l in layer["loop"]] == ["float", "wiggle"]
    assert [l["type"] for l in motion.layer_loops(layer)] == ["float", "wiggle"]
    assert motion.layer_loops({"loop": {"type": "none"}}) == [] and motion.layer_loops({}) == []


def test_loop_list_readers():
    from app.motion_lint import layer_motion
    from app.style_brief import clip_axes

    layer, _ = _norm(_dot(loop=["float", "blink"]))
    axes = clip_axes({"layers": [layer]})
    assert "loop:float" in axes["motion"] and "loop:blink" in axes["motion"]
    info = layer_motion(layer)
    assert any("цикл float" in m["what"] for m in info["moves"]) and info["fades"]


def test_idle_drift_with_loop_list(tmp_path, monkeypatch):
    from app.agent_tools import run_tool
    from test_agent_tools import _ctx
    from test_api_pipeline import _require_ffmpeg
    from test_clip_spec import _setup

    _require_ffmpeg()
    _client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    ctx = _ctx(store, plan["id"])
    out, ok = run_tool(ctx, "add_layers", {"layers": [
        _dot(id="a", loop=[{"type": "drift"}, {"type": "wiggle", "amount": 0.3}]), _dot(id="b", loop=["pulse", "spin"])]})
    assert ok, out
    out, ok = run_tool(ctx, "idle_drift", {"layer_ids": ["a", "b"]})
    assert not ok or out["changed"] == ["a"], out
    out, ok = run_tool(ctx, "idle_drift", {"layer_ids": ["a"], "remove": True})
    assert ok and out["changed"] == ["a"], out
    layers = {l["id"]: l for l in store.get_clip_plan(plan["id"])["render_settings"]["layers"]}
    # Снят только дрейф — покачивание осталось.
    assert layers["a"]["loop"] == {"type": "wiggle", "speed": 1, "amount": 0.3}
    assert [l["type"] for l in layers["b"]["loop"]] == ["pulse", "spin"]
