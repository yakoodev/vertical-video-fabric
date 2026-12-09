"""Движение дугой и пружина: кривая ``spring``, ``in/out.ease``, ``bend``/``handles`` у ключей x.

Движок — frontend/src/motion/easing.ts (springCurve), motionpath.ts, animate.ts (node/motion-gaps.test.mjs): здесь
нормализация, зеркало имён и разгруппировка с путём."""

from __future__ import annotations

import pathlib

from app import motion
from app.layer_groups import group_layers, ungroup_layer
from app.motion_fields import _Report
from app.motion_normalize import _normalize_layers

ROOT = pathlib.Path(__file__).resolve().parents[1]
MOTION = ROOT / "frontend" / "src" / "motion"


def _norm(layer: dict) -> tuple[dict, list[str]]:
    problems: list[str] = []
    out = _normalize_layers([layer], _Report(problems))
    return out[0][1], problems


def _dot(**kw) -> dict:
    return {"id": "d", "type": "shape", "start": 0, "end": 4, "x": 0.5, "y": 0.5,
            "props": {"kind": "ellipse", "w": 60, "h": 60, "fill": "#ffd43b"}, **kw}


def test_spring_easing_mirrors_engine():
    assert "spring" in motion.EASINGS
    easing = (MOTION / "easing.ts").read_text(encoding="utf-8")
    types = (MOTION / "types.ts").read_text(encoding="utf-8")
    assert "spring: springCurve(SPRING_DEFAULT_BOUNCE)" in easing and '| "spring";' in types
    layer, problems = _norm(_dot(keys={"scale": [
        {"t": 0, "v": 0.8, "ease": "spring"}, {"t": 1, "v": 1, "ease": "spring(0.5)"},
        {"t": 2, "v": 1.1, "ease": "spring( 170 , 12 )"}, {"t": 3, "v": 1, "ease": "spring(2)"}]}))
    eases = [p.get("ease") for p in layer["keys"]["scale"]]
    assert eases == ["spring", "spring(0.5)", "spring(170,12)", "spring(0.9)"]
    assert any("spring: 2 вне 0..0.9" in p for p in problems)
    layer, problems = _norm(_dot(keys={"x": [{"t": 0, "v": 0.2, "ease": "spring(a)"}, {"t": 1, "v": 0.6}]}))
    assert "ease" not in layer["keys"]["x"][0] and any("spring(отскок" in p for p in problems)


def test_in_out_ease_kept_and_checked():
    layer, problems = _norm(_dot(**{"in": {"type": "slideUp", "duration": 0.5, "ease": "spring(0.4)"},
                                    "out": {"type": "pop", "duration": 0.3, "ease": "power2.out"}}))
    assert layer["in"] == {"type": "slideUp", "duration": 0.5, "ease": "spring(0.4)"}
    assert layer["out"]["ease"] == "outCubic" and not problems
    layer, problems = _norm(_dot(**{"in": {"type": "fade", "ease": "boing"}}))
    assert "ease" not in layer["in"] and any("in.ease" in p for p in problems)
    # Старые слои без ease — как были.
    layer, problems = _norm(_dot(**{"in": {"type": "pop", "duration": 0.3}}))
    assert layer["in"] == {"type": "pop", "duration": 0.3} and not problems


def test_path_fields_on_x_keys_only():
    layer, problems = _norm(_dot(keys={
        "x": [{"t": 0, "v": 0.2, "bend": 0.4}, {"t": 1, "v": 0.8, "handles": [0.1, -0.2, 0, 4]},
              {"t": 2, "v": 0.5, "bend": 0}, {"t": 3, "v": 0.4, "handles": [1, 2]}],
        "y": [{"t": 0, "v": 0.3, "bend": 0.2}, {"t": 1, "v": 0.6}]}))
    x = layer["keys"]["x"]
    assert x[0]["bend"] == 0.4 and x[1]["handles"] == [0.1, -0.2, 0, 3]
    assert "bend" not in x[2] and "handles" not in x[3]
    assert "bend" not in layer["keys"]["y"][0]
    text = "\n".join(problems)
    assert "только у ключей x" in text and "4 числа" in text and "handles[3]" in text


def test_ungroup_keeps_path():
    kid = _dot(id="k", keys={"x": [{"t": 0, "v": 0.3, "bend": 0.4, "handles": [0.1, 0, 0, 0]}, {"t": 1, "v": 0.7}],
                             "y": [{"t": 0, "v": 0.5}, {"t": 1, "v": 0.6}]})
    grouped, _g = group_layers([kid, _dot(id="o", x=0.7)], ["k", "o"], "g")
    turned = [{**l, "rotation": 90} if l["id"] == "g" else l for l in grouped]
    back = next(l for l in ungroup_layer(turned, "g")[0] if l["id"] == "k")
    first = back["keys"]["x"][0]
    assert first["bend"] == 0.4
    # Ручка вправо на 0.1 кадра (108 px) после поворота на 90° смотрит вниз: 108 / 1920 по y.
    assert abs(first["handles"][0]) < 1e-3 and abs(first["handles"][1] - 108 / 1920) < 1e-3
