"""Группы моушн-слоёв: слой ``group``, поле ``parent``, инструменты ``group_layers`` / ``ungroup_layers``.

Движок — frontend/src/motion/groups.ts, groupedit.ts (node/motion-gaps.test.mjs): здесь схема, нормализация,
зеркало «сгруппировать/разгруппировать» и инструменты ИИ-монтажёра."""

from __future__ import annotations

import pathlib

import pytest

from app import motion
from app.layer_groups import group_chain, group_layers, ungroup_layer

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _sq(i: str, x: float, y: float, **kw) -> dict:
    return {"id": i, "type": "shape", "start": 0, "end": 4, "x": x, "y": y,
            "props": {"kind": "rect", "w": 80, "h": 80, "fill": "#ff0000"}, **kw}


def test_group_type_and_parent_mirror_engine():
    assert "group" in motion.LAYER_TYPES and "group" not in motion.VISUAL_TYPES
    types = (ROOT / "frontend" / "src" / "motion" / "types.ts").read_text(encoding="utf-8")
    assert "group: GroupProps;" in types and "parent?: string | null;" in types


def test_parent_normalized_kept_or_dropped():
    out = motion.normalize_layers([
        _sq("a", 0.3, 0.3, parent="g"),
        {"id": "g", "type": "group", "start": 0, "end": 4, "x": 0.4, "in": "pop", "props": {"collapsed": True}},
        _sq("b", 0.6, 0.6, parent="a"),           # не группа — вынут
        _sq("c", 0.6, 0.6, parent="c"),           # сам себе — вынут
        _sq("d", 0.6, 0.6, parent="elsewhere"),   # группы нет в этом списке (правка одного слоя) — остаётся
        {"id": "g1", "type": "group", "start": 0, "end": 4, "parent": "g2", "props": {}},
        {"id": "g2", "type": "group", "start": 0, "end": 4, "parent": "g1", "props": {}},
        _sq("e", 0.5, 0.5, parent=""),
    ])
    by = {l["id"]: l for l in out}
    assert by["a"]["parent"] == "g"
    assert by["g"]["props"] == {"collapsed": True} and by["g"]["in"]["type"] == "pop"
    assert "parent" not in by["b"] and "parent" not in by["c"] and "parent" not in by["e"]
    assert by["d"]["parent"] == "elsewhere"
    # Цикл g1 ↔ g2: одна из групп вынута — цикла больше нет.
    assert not ("parent" in by["g1"] and "parent" in by["g2"])


def test_group_and_ungroup_mirror():
    layers = [_sq("bg", 0.5, 0.5), _sq("a", 0.4, 0.4), _sq("b", 0.6, 0.55, keys={"x": [{"t": 0, "v": 0.6}, {"t": 2, "v": 0.7}]})]
    grouped, g = group_layers(layers, ["a", "b"], "grp", "Титр")
    assert g is not None and g["x"] == pytest.approx(0.5) and g["y"] == pytest.approx(0.475) and g["name"] == "Титр"
    assert [l["id"] for l in grouped] == ["bg", "a", "b", "grp"]
    assert [l.get("parent") for l in grouped] == [None, "grp", "grp", None]
    assert [x["id"] for x in group_chain(grouped[1], grouped)] == ["grp"]
    assert group_layers(layers, ["a"], "g2")[1] is None
    # Повёрнутая на 90° группа: точка правее центра уходит вниз (в px опорного кадра).
    turned = [{**l, "rotation": 90} if l["id"] == "grp" else l for l in grouped]
    out, lost = ungroup_layer(turned, "grp", (1080.0, 1920.0))
    by = {l["id"]: l for l in out}
    assert "grp" not in by and all("parent" not in l for l in out) and lost == []
    # b: 0.1 кадра правее точки (108 px) → на 108 px ниже: y = 0.475 + 108 / 1920.
    assert by["b"]["x"] == pytest.approx(0.5 - (0.55 - 0.475) * 1920 / 1080, abs=1e-3)
    assert by["b"]["y"] == pytest.approx(0.475 + 108 / 1920, abs=1e-3)
    assert by["b"]["rotation"] == 90 and len(by["b"]["keys"]["x"]) == 2 and len(by["b"]["keys"]["y"]) == 2
    # Ключи группы пропадают — об этом говорят.
    keyed = [{**l, "keys": {"x": [{"t": 0, "v": 0.5}]}, "in": {"type": "pop"}} if l["id"] == "grp" else l for l in grouped]
    assert set(ungroup_layer(keyed, "grp")[1]) == {"ключи группы", "вход группы"}


def test_group_lint():
    from app.layer_lint import lint_layers

    layers = motion.normalize_layers([
        _sq("a", 0.3, 0.4, parent="g"), _sq("b", 0.3, 0.4, parent="g", end=5),
        {"id": "g", "type": "group", "start": 0, "end": 4, "props": {}},
        {"id": "empty", "type": "group", "start": 0, "end": 4, "props": {}},
        _sq("c", 0.5, 0.5, parent="zz"),
    ])
    text = "\n".join(lint_layers(layers, 6.0))
    assert "b: выходит за время группы g" in text and "c: группы zz нет" in text and "empty: пустая группа" in text
    assert "a:" not in text


def test_group_tools(tmp_path, monkeypatch):
    from app.agent_tools import registry, run_tool
    from test_agent_tools import _ctx
    from test_api_pipeline import _require_ffmpeg
    from test_clip_spec import _setup

    tools = registry()
    assert tools["group_layers"].mutating and tools["ungroup_layers"].mutating
    _require_ffmpeg()
    _client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    ctx = _ctx(store, plan["id"])
    out, ok = run_tool(ctx, "add_layers", {"layers": [_sq("a", 0.3, 0.4), _sq("b", 0.7, 0.6)]})
    assert ok, out
    out, ok = run_tool(ctx, "group_layers", {"ids": ["a", "b"], "name": "Пара", "group_id": "pair",
                                             "patch": {"in": {"type": "slideUp", "duration": 0.4},
                                                       "loop": {"type": "float"}}})
    assert ok, out
    layers = {l["id"]: l for l in store.get_clip_plan(plan["id"])["render_settings"]["layers"]}
    assert layers["pair"]["type"] == "group" and layers["pair"]["in"]["type"] == "slideUp"
    assert layers["a"]["parent"] == "pair" and layers["b"]["parent"] == "pair"
    out, ok = run_tool(ctx, "update_layer", {"id": "a", "patch": {"x": 0.35}})
    assert ok, out
    assert {l["id"]: l for l in store.get_clip_plan(plan["id"])["render_settings"]["layers"]}["a"]["parent"] == "pair"
    out, ok = run_tool(ctx, "ungroup_layers", {"id": "pair"})
    assert ok and sorted(out["released"]) == ["a", "b"], out
    assert any("вход группы" in w for w in out["warnings"])
    layers = store.get_clip_plan(plan["id"])["render_settings"]["layers"]
    assert [l["id"] for l in layers] == ["a", "b"] and all("parent" not in l for l in layers)
    out, ok = run_tool(ctx, "ungroup_layers", {"id": "nope"})
    assert not ok
