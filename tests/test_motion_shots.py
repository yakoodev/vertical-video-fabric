"""Камера по планам (ключ frameOn, MCP frame_shots), «живой» дрейф (loop drift, MCP idle_drift), переходы push_through
и shift, правила alive/shots — идеи bang-motion (MIT, docs/NOTICE-motion.md).

Движок — frontend/src/motion/shots.ts, flow.ts, animate.ts (node/motion-shots.test.mjs): здесь схема, нормализация,
зеркала чисел, правила и инструменты."""

from __future__ import annotations

import pathlib
import re

import pytest

from app import motion
from app.motion_flow import FLOW_DEFAULT_SEC, FLOW_KINDS, KIND_LABELS
from app.motion_rules import ALIVE, SHOTS, TOPICS, TRANSITION_NUMBERS, motion_rules

ROOT = pathlib.Path(__file__).resolve().parents[1]
MOTION = ROOT / "frontend" / "src" / "motion"


def _ts(name: str) -> str:
    return (MOTION / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------- схема и нормализация


def test_shot_key_normalized_with_aliases_and_limits():
    keys = motion.normalize_camera([
        {"t": 2, "frame_on": "card", "shot": "Крупный", "move": 5, "push": 1.5, "text_after_arrival": True,
         "texts": ["t1", "bad id!", 3], "ease": "power2.inOut"},
        {"t": 0, "frameOn": "bg"},
        {"t": 4, "frameOn": "x", "shot": "huge", "fill": 0.01},
    ])
    a, b, c = keys
    assert a == {"t": 0.0, "zoom": 1, "x": 0.5, "y": 0.5, "frameOn": "bg", "shot": "medium"}  # без крупности — средний
    assert b["frameOn"] == "card" and b["shot"] == "close" and b["move"] == 2 and b["push"] == 1.15
    assert b["textAfterArrival"] is True and b["texts"] == ["t1"] and b["ease"] == "inOutCubic"
    assert c["shot"] == "medium" and c["fill"] == 0.1
    problems = motion.validate_camera([{"t": 1, "frameOn": "x", "shot": "huge"}, {"t": 2, "frameOn": "a b"}])
    assert any("shot" in p for p in problems) and any("frameOn" in p for p in problems)
    # Старые ключи — ровно прежние (полей плана нет).
    assert motion.normalize_camera([{"t": 1, "zoom": 1.3}]) == [{"t": 1.0, "zoom": 1.3, "x": 0.5, "y": 0.5}]


def test_schema_describes_shot_fields_and_mirrors_engine_numbers():
    cam = motion.schema_summary()["camera"]
    assert {"frameOn", "shot", "fill", "move", "push", "textAfterArrival", "texts"} <= set(cam)
    assert cam["shot"]["options"] == list(motion.SHOT_SIZES)
    shots = _ts("shots.ts")
    fill = re.search(r"SHOT_FILL: Record<ShotSize, number> = \{([^}]*)\}", shots).group(1)
    assert {k: float(v) for k, v in re.findall(r"(\w+): ([\d.]+)", fill)} == motion.SHOT_FILL == SHOTS["fill"]
    assert f"SHOT_MOVE_SEC = {SHOTS['move_default']}" in shots and f"SHOT_PUSH = {SHOTS['push_default']}" in shots
    assert 'SHOT_MOVE_EASE: Easing = "inOutCubic"' in shots and 'SHOT_PUSH_EASE: Easing = "inOutSine"' in shots
    lo, hi = motion.SHOT_FIELDS["move"].lo, motion.SHOT_FIELDS["move"].hi
    assert f"SHOT_MOVE_RANGE: [number, number] = [{lo:g}, {hi:g}]" in shots
    types = _ts("shotTypes.ts")
    assert 'export type ShotSize = "wide" | "medium" | "close" | "extreme_close";' in types


def test_new_easings_and_gsap_names():
    for name in ("inSine", "outSine", "inOutSine", "inQuart", "outQuart", "inOutQuart"):
        assert name in motion.EASINGS and f"{name}: (p)" in _ts("easing.ts")
    layer = motion.normalize_layers([{"type": "text", "start": 0, "end": 2, "props": {"text": "А"},
                                      "keys": {"y": [{"t": 0, "v": 0.6, "ease": "power3.out"}, {"t": 0.5, "v": 0.5}],
                                               "x": [{"t": 0, "v": 0.4, "ease": "sine.inOut"}, {"t": 1, "v": 0.5}]}}])[0]
    assert layer["keys"]["y"][0]["ease"] == "outQuart" and layer["keys"]["x"][0]["ease"] == "inOutSine"
    # GSAP power2 — куб, power3 — 4-я степень: та же таблица в движке.
    ts = _ts("easing.ts")
    from app.motion_limits import GSAP_EASE_ALIASES

    for gsap, ours in GSAP_EASE_ALIASES.items():
        assert f'"{gsap}": "{ours}"' in ts, gsap
    from app.promo_lint import _ease

    assert _ease("outQuart", 0.5) == pytest.approx(0.9375) and _ease("inOutSine", 0.25) == pytest.approx(0.1464466, abs=1e-6)


def test_drift_loop_normalized_and_mirrored():
    assert "drift" in motion.LOOPS and '| "drift"' in _ts("types.ts")
    loop = motion.normalize_layers([{"type": "emoji", "start": 0, "end": 3, "props": {"emoji": "⭐"},
                                     "loop": {"type": "idle_drift", "amount": 0.5}}])[0]["loop"]
    assert loop == {"type": "drift", "speed": 1, "amount": 0.5}
    animate = _ts("animate.ts")
    d = ALIVE["drift"]
    assert f"amp: [{d['amp_px'][0]}, {d['amp_px'][1]}]" in animate
    assert f"halfPeriod: [{d['half_period_sec'][0]}, {d['half_period_sec'][1]}]" in animate
    assert f"rotation: {d['rotation_deg']}" in animate and "grow: 0.06" in animate


def test_flow_kinds_and_numbers_mirror_engine():
    flow = _ts("flow.ts")
    line = next(l for l in flow.splitlines() if l.startswith("export const FLOW_KINDS ="))
    assert all(f'"{k}"' in line for k in FLOW_KINDS) and {"push_through", "shift"} <= set(FLOW_KINDS)
    assert KIND_LABELS["push_through"] == "Пролёт сквозь" and KIND_LABELS["shift"] == "Сдвиг"
    for kind, label in KIND_LABELS.items():
        assert f'{kind}: "{label}"' in flow
    pt, sh = TRANSITION_NUMBERS["push_through"], TRANSITION_NUMBERS["shift"]
    assert f"PUSH_THROUGH = {{ inSec: {pt['in_sec']}, outSec: {pt['out_sec']}, peak: {pt['peak']} }}" in flow
    assert (f"SHIFT = {{ outSec: {sh['out_sec']}, inSec: {sh['in_sec']}, dx: {sh['dx_px']}, dy: {sh['dy_px']}, "
            f"fadeSec: {sh['fade_sec']} }}") in flow
    assert FLOW_DEFAULT_SEC["push_through"] == pytest.approx(pt["in_sec"] + pt["out_sec"])
    assert FLOW_DEFAULT_SEC["shift"] == pytest.approx(sh["out_sec"] + sh["in_sec"])
    clean = motion.normalize_layers([{"type": "transition", "start": 1, "end": 2.45,
                                      "props": {"kind": "push_through", "from": ["a"], "to": ["b"]}}])[0]
    assert clean["props"]["kind"] == "push_through"


# ---------------------------------------------------------------- правила


def test_rules_topics_alive_shots_and_transitions():
    assert {"alive", "shots"} <= set(TOPICS)
    for name in ("alive", "shots", "transitions"):
        text = motion_rules(name)["text"]
        assert 400 < len(text) < 4000, (name, len(text))
        assert "bang-motion" in text
    alive = motion_rules("alive")["text"]
    for bit in ("±22–28 px", "1.3–1.8 с", "±1.5°", "1 → 1.06", "≥ 10", "±1.1° за 1.7 с", "±1.7° за 2.3 с",
                "~3.5 с", "0.13 с", "sin(t·8)", "бедро ±15°", "голень ±18°", 'loop {type: "drift"}', "idle_drift"):
        assert bit in alive, bit
    shots = motion_rules("shots")["text"]
    for bit in ("0.35", "0.6", "0.9", "1.4", "0.6–0.9 с", "power2.inOut", "×1.04–1.08", "sine", "text_after_arrival",
                "followCamera", "frame_shots"):
        assert bit in shots, bit
    tr = motion_rules("transitions")["text"]
    for bit in ("push_through", "shift", "1 → 1.5", "power2.in", "0.5 с", "power3.out", "0.95 с", "−d·q²", "0.28 с",
                "+d·(1 − q)³", "0.42 с", "96 px", "72 px"):
        assert bit in tr, bit
    tool_enum = None
    from app.agent_tools import registry

    tool_enum = registry()["get_motion_rules"].parameters["properties"]["topic"]["enum"]
    assert {"alive", "shots"} <= set(tool_enum) and set(TOPICS) <= set(tool_enum)


def test_new_tools_classified():
    from app import modules
    from app.agent_tools import registry

    tools = registry()
    for name in ("frame_shots", "idle_drift"):
        assert name in tools and tools[name].mutating
        assert modules.module_of_tool(name) == modules.module_of_tool("set_camera")
    flow_enum = tools["flow_transition"].parameters["properties"]["kind"]["enum"]
    assert {"push_through", "shift"} <= set(flow_enum)


# ---------------------------------------------------------------- инструменты


def test_frame_shots_and_idle_drift_tools(tmp_path, monkeypatch):
    from app.agent_tools import run_tool
    from test_agent_tools import _ctx
    from test_api_pipeline import _require_ffmpeg
    from test_clip_spec import _setup

    _require_ffmpeg()
    _client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    ctx = _ctx(store, plan["id"])
    dot = lambda i, x, y, **kw: {"id": i, "type": "shape", "start": 0, "end": 4, "x": x, "y": y,  # noqa: E731
                                 "props": {"kind": "ellipse", "w": 60, "h": 60, "fill": "#ffd43b"}, **kw}
    out, ok = run_tool(ctx, "add_layers", {"layers": [
        {"id": "card", "type": "shape", "start": 0, "end": 4, "x": 0.3, "y": 0.4, "followCamera": True,
         "props": {"kind": "rect", "w": 300, "h": 200, "fill": "#12eeda"}},
        dot("dot", 0.7, 0.6),
        dot("s1", 0.2, 0.2),
        dot("s2", 0.8, 0.2, loop={"type": "pulse"}),
        dot("s3", 0.5, 0.15),
        {"id": "cap", "type": "text", "start": 1.2, "end": 3.5, "props": {"text": "КАРТОЧКА"}},
    ]})
    assert ok, out
    assert {l["id"] for l in store.get_clip_plan(plan["id"])["render_settings"]["layers"]} == {
        "card", "dot", "s1", "s2", "s3", "cap"}
    out, ok = run_tool(ctx, "set_camera", {"keys": [{"t": 0.5, "zoom": 1.2}, {"t": 3.5, "zoom": 1.1}]})
    assert ok, out
    out, ok = run_tool(ctx, "frame_shots", {"shots": [
        {"at": 0, "target": "card", "shot": "wide"},
        {"at": 1, "target": "dot", "shot": "close", "move": 0.8},
    ], "text_after_arrival": True})
    assert ok, out
    assert [s["target"] for s in out["shots"]] == ["card", "dot"] and out["shots"][1]["arrive"] == 1.8
    assert out["shots"][1]["texts_after_arrival"] == ["cap"]
    # Ключ 0.5 на отрезке планов заменён, 3.5 — после него — остался.
    camera = store.get_clip_plan(plan["id"])["render_settings"]["camera"]
    assert [k["t"] for k in camera] == [0.0, 1.0, 3.5] and out["replaced"] == 1
    assert camera[1]["frameOn"] == "dot" and camera[1]["shot"] == "close" and camera[1]["textAfterArrival"] is True
    # dot без followCamera — предупреждение.
    assert any("dot" in w and "followCamera" in w for w in out["warnings"])
    out, ok = run_tool(ctx, "frame_shots", {"shots": [{"at": 1, "target": "nope"}]})
    assert not ok and "nope" in out["error"]
    # Дрейф: ассеты на отрезке, текст и чужой цикл — мимо.
    out, ok = run_tool(ctx, "idle_drift", {"start": 0, "end": 4, "amount": 0.8})
    assert ok, out
    assert set(out["changed"]) == {"card", "dot", "s1", "s3"} and any("s2" in s for s in out.get("skipped", []))
    layers = {l["id"]: l for l in store.get_clip_plan(plan["id"])["render_settings"]["layers"]}
    assert layers["s1"]["loop"] == {"type": "drift", "speed": 1, "amount": 0.8}
    assert layers["cap"]["loop"]["type"] == "none" and layers["s2"]["loop"]["type"] == "pulse"
    assert out["moving"] == 5 and out["visual_layers"] == 6 and "≥10" in out["warnings"][0]
    out, ok = run_tool(ctx, "idle_drift", {"layer_ids": ["s1"], "remove": True})
    assert ok and out["changed"] == ["s1"], out
    layers = {l["id"]: l for l in store.get_clip_plan(plan["id"])["render_settings"]["layers"]}
    assert layers["s1"]["loop"]["type"] == "none"
