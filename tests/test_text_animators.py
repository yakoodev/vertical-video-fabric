"""Текстовый аниматор «свойства + диапазон», маски-переходы и поведения-циклы: схема и нормализация на бэкенде.

Движок — frontend/src/motion/textanim.ts, masks.ts, behaviors.ts (рендер — node/motion-textanim.test.mjs). Здесь:
списки бэкенда совпадают с данными движка, нормализация in/out и loop, старые слои не меняются, справка агентам."""

from __future__ import annotations

import json
import pathlib
import re

from app import motion
from app.motion_fields import _Report
from app.motion_normalize import _normalize_layers

ROOT = pathlib.Path(__file__).resolve().parents[1]
MOTION = ROOT / "frontend" / "src" / "motion"


def _norm(layer: dict) -> tuple[dict, list[str]]:
    problems: list[str] = []
    return _normalize_layers([layer], _Report(problems))[0][1], problems


def _text(**kw) -> dict:
    return {"id": "t", "type": "text", "start": 0, "end": 5, "props": {"text": "Привет, мир"}, **kw}


def _box(**kw) -> dict:
    return {"id": "b", "type": "shape", "start": 0, "end": 5, "props": {"kind": "rect", "w": 200, "h": 200}, **kw}


def _ts_keys(path: pathlib.Path, const: str) -> list[str]:
    """Ключи объекта-константы ``export const NAME = { key: ..., }`` верхнего уровня (без вложенных)."""
    src = path.read_text(encoding="utf-8")
    body = src[src.index(f"export const {const} = {{"):]
    keys, depth = [], 0
    for line in body.splitlines()[1:]:
        if depth == 0:
            m = re.match(r"\s*(\w+): ", line)
            if m:
                keys.append(m.group(1))
            if line.startswith("}"):
                break
        depth += line.count("[") + line.count("{") - line.count("]") - line.count("}")
    return keys


def test_lists_match_engine_data():
    presets = json.loads((MOTION / "textAnimators.json").read_text(encoding="utf-8"))["presets"]
    assert {p["id"]: p["duration"] for p in presets} == motion.TEXT_ANIMATOR_PRESETS
    assert motion.DEFAULT_TEXT_ANIMATOR in motion.TEXT_ANIMATOR_PRESETS
    for p in presets:
        assert p["unit"] in motion.TEXT_ANIM_UNITS and p.get("order", "forward") in motion.TEXT_ANIM_ORDERS
        assert 0 <= p["overlap"] <= 1 and 1 <= len(p["parts"]) <= motion.MAX_TEXT_ANIM_PARTS
        for part in p["parts"]:
            assert part.get("shape", "rampUp") in motion.TEXT_ANIM_SHAPES
            assert set(part["props"]) <= {"opacity", "x", "y", "scale", "rotation", "blur", "tracking"}
    # Перенесённые из effectcraft помечены источником.
    assert sum(1 for p in presets if str(p.get("from", "")).startswith("effectcraft:")) == 6
    assert _ts_keys(MOTION / "behaviors.ts", "BEHAVIORS") == list(motion.BEHAVIOR_LOOPS)
    assert _ts_keys(MOTION / "masks.ts", "MASK_TRANSITIONS") == list(motion.MASK_ANIMATIONS)
    types = (MOTION / "types.ts").read_text(encoding="utf-8")
    assert '| "animator"' in types and "| MaskKind;" in types and "| BehaviorName;" in types
    for name in ("animator", *motion.MASK_ANIMATIONS):
        assert name in motion.ANIMATIONS
    assert "animator" in motion.TEXT_ONLY_ANIMATIONS
    for name in motion.BEHAVIOR_LOOPS:
        assert name in motion.LOOPS


def test_old_animations_unchanged():
    layer, problems = _norm(_text(**{"in": {"type": "words", "duration": 0.6}, "out": "fade",
                                     "loop": {"type": "pulse", "speed": 1.2, "amount": 0.5}}))
    assert layer["in"] == {"type": "words", "duration": 0.6}
    assert layer["out"] == {"type": "fade", "duration": 0.3}
    assert layer["loop"] == {"type": "pulse", "speed": 1.2, "amount": 0.5}
    assert not problems
    layer, _ = _norm(_text(**{"in": {"type": "pop", "duration": 0.3, "ease": "spring(0.4)"}}))
    assert layer["in"] == {"type": "pop", "duration": 0.3, "ease": "spring(0.4)"}


def test_animator_normalized():
    # Полная запись: поля поверх пресета, псевдонимы единицы и порядка.
    layer, problems = _norm(_text(**{"in": {"type": "animator", "duration": 1.5, "animator": {
        "preset": "riseWords", "unit": "words", "order": "reverse", "overlap": 0.4, "seed": 7, "ease": "power2.out",
        "props": {"y": 120, "blur": 999}, "shape": "triangle", "easeHigh": 0.5}}}))
    a = layer["in"]
    assert a["type"] == "animator" and a["duration"] == 1.5
    assert a["animator"] == {"preset": "riseWords", "unit": "word", "order": "backward", "seed": 7, "overlap": 0.4,
                             "ease": "outCubic", "props": {"y": 120.0, "blur": 120.0}, "shape": "triangle",
                             "easeHigh": 0.5}
    assert any("'words' — это 'word'" in p for p in problems)
    assert any("blur" in p and "вне" in p for p in problems)
    # Краткая запись именем пресета; длительность — пресетная.
    layer, problems = _norm(_text(**{"in": "bounceWords"}))
    assert layer["in"] == {"type": "animator", "duration": 1.2, "animator": {"preset": "bounceWords"}}
    assert any("пресет текстового аниматора" in p for p in problems)
    # type animator без настроек — пресет по умолчанию; псевдоним типа.
    layer, _ = _norm(_text(**{"in": {"type": "textAnimator"}}))
    assert layer["in"]["animator"] == {"preset": motion.DEFAULT_TEXT_ANIMATOR}
    assert layer["in"]["duration"] == motion.TEXT_ANIMATOR_PRESETS[motion.DEFAULT_TEXT_ANIMATOR]
    # Неизвестный пресет — по умолчанию, с пометкой.
    layer, problems = _norm(_text(**{"in": {"type": "animator", "animator": {"preset": "nope"}}}))
    assert layer["in"]["animator"]["preset"] == motion.DEFAULT_TEXT_ANIMATOR and problems
    # Свои дорожки; кривое окно отброшено.
    layer, problems = _norm(_text(**{"out": {"type": "animator", "duration": 0.8, "animator": {"parts": [
        {"props": {"opacity": 0, "x": -60}, "shape": "rampDown", "window": [0.2, 0.9], "amount": 0.5},
        {"props": {"scale": 1.3}, "shape": "round", "width": 0.3, "window": [0.9, 0.1]}]}}}))
    parts = layer["out"]["animator"]["parts"]
    assert parts[0] == {"props": {"opacity": 0.0, "x": -60.0}, "shape": "rampDown", "window": [0.2, 0.9],
                        "amount": 0.5}
    assert "window" not in parts[1] and any("window" in p for p in problems)
    # Аниматор при другом типе — отброшен; длинный аниматор — не длиннее половины слоя.
    layer, problems = _norm(_text(**{"in": {"type": "fade", "animator": {"preset": "typeOn"}}}))
    assert layer["in"] == {"type": "fade", "duration": 0.3}
    assert any("не действуют" in p for p in problems)
    layer, _ = _norm(_text(end=1.0, **{"in": "trackingIn"}))
    assert layer["in"]["duration"] == 0.5


def test_animator_only_for_text():
    layer, problems = _norm(_box(**{"in": {"type": "animator", "animator": {"preset": "typeOn"}}}))
    assert layer["in"] == {"type": "fade", "duration": 0.3}
    assert any("только у текста" in p for p in problems)


def test_masks_and_aliases():
    layer, problems = _norm(_box(**{"in": {"type": "clock", "duration": 0.8, "ease": "outCubic"}, "out": "venetian"}))
    assert layer["in"] == {"type": "clockWipe", "duration": 0.8, "ease": "outCubic"}
    assert layer["out"]["type"] == "blinds"
    assert len(problems) == 2
    for name in motion.MASK_ANIMATIONS:
        layer, problems = _norm(_text(**{"in": name}))
        assert layer["in"]["type"] == name and not problems
    # У эффекта кадра — только проявление.
    fx = {"id": "f", "type": "fx", "start": 0, "end": 3, "props": {"kind": "vhs"}, "in": "cardFlip"}
    layer, _ = _norm(fx)
    assert layer["in"]["type"] == "fade"


def test_behavior_loops():
    layer, problems = _norm(_box(loop=["heart", "figure8", {"type": "rubberBand", "amount": 0.5}, "lamp"]))
    assert [l["type"] for l in layer["loop"]] == ["heartbeat", "figureEight", "rubberBand", "flicker"]
    assert layer["loop"][2]["amount"] == 0.5
    # breathe и flicker теперь свои циклы, а не псевдонимы pulse/glitch.
    layer, problems = _norm(_text(loop="breathe"))
    assert layer["loop"]["type"] == "breathe" and not problems
    layer, problems = _norm(_text(loop="flicker"))
    assert layer["loop"]["type"] == "flicker" and not problems


def test_lint_knows_new_motion():
    from app.motion_lint import layer_motion

    orbit, _ = _norm(_box(loop="orbit"))
    assert layer_motion(orbit)["moves"]
    strobe, _ = _norm(_box(loop="strobe"))
    m = layer_motion(strobe)
    assert not m["moves"] and m["fades"]
    anim, _ = _norm(_text(**{"in": "bounceWords"}))
    assert layer_motion(anim)["moves"]
    mask, _ = _norm(_box(**{"in": "blinds"}))
    assert layer_motion(mask)["other"]


def test_agent_reference_describes_animator():
    from app.layer_tools_reference import _layer_schema, motion_reference

    text = motion_reference()
    assert "текстовый аниматор" in text and "bounceWords" in text and "clockWipe" in text and "pendulum" in text
    schema = _layer_schema()
    animator = schema["properties"]["in"]["properties"]["animator"]["properties"]
    assert animator["preset"]["enum"] == list(motion.TEXT_ANIMATOR_PRESETS)
    assert animator["order"]["enum"] == list(motion.TEXT_ANIM_ORDERS)
    summary = json.dumps(motion.schema_summary(), ensure_ascii=False)
    assert "text_animator" in summary and "behavior_loops" in summary
    ref = motion.schema_summary()["layer"]["in"]["fields"]["animator"]
    assert ref["optional"] is True and "preset" in ref["fields"]


def test_notice_mentions_effectcraft():
    notice = (ROOT / "docs" / "NOTICE-motion.md").read_text(encoding="utf-8")
    assert "storytold/effectcraft" in notice and "ArtCraft Team and the EffectCraft contributors" in notice
    assert "MIT" in notice
