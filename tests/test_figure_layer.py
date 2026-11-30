"""Слой figure — формула / график / схема (app/motion_schema_figure.py) — и проверка раскладки графики (app/layout_lint.py)."""

from __future__ import annotations

from app import motion
from app.layout_lint import layout_findings, layout_items, layout_warnings
from app.motion_schema_figure import figure_size, repair_tex, tex_estimate, tex_problems


def _fig(props, **extra):
    return {"type": "figure", "start": 0, "end": 4, "x": 0.5, "y": 0.4, "props": props, **extra}


# ---------------------------------------------------------------- нормализация и проверка


def test_figure_is_a_layer_type_and_defaults_stay_with_engine():
    assert "figure" in motion.LAYER_TYPES and "figure" in motion.VISUAL_TYPES
    layer = motion.normalize_layers([_fig({"kind": "formula", "tex": "E = mc^2"})])[0]
    # Необязательные поля не появляются — умолчания знает движок (panel — «тёмное стекло», size 110).
    assert layer["props"] == {"kind": "formula", "tex": "E = mc^2"}
    assert motion.validate_layers([_fig({"kind": "formula", "tex": "E = mc^2"})], 10) == []


def test_unknown_kind_and_values_are_clamped():
    problems: list[str] = []
    from app.motion_fields import _Report
    from app.motion_normalize import _normalize_layer

    layer = _normalize_layer(_fig({"kind": "hologram", "tex": "x", "size": 9999, "build": "zoom", "panel": None}),
                             0, set(), _Report(problems))
    assert layer["props"]["kind"] == "formula" and layer["props"]["size"] == 400
    assert layer["props"]["build"] == "write" and layer["props"]["panel"] is None
    assert any("kind" in p for p in problems) and any("size" in p for p in problems)


def test_json_single_backslashes_are_repaired():
    # "\frac" в JSON — form feed + «rac», "\times" — таб, "\nabla" — перенос строки.
    broken = "\x0crac{a}{b} \times \nabla f \neq 0 \beta\nx"
    fixed, changed = repair_tex(broken)
    assert changed and fixed == "\\frac{a}{b} \\times \\nabla f \\neq 0 \\beta\\\\x"
    layer = motion.normalize_layers([_fig({"kind": "formula", "tex": broken})])[0]
    assert layer["props"]["tex"] == fixed
    assert repair_tex("\\frac{1}{2}") == ("\\frac{1}{2}", False)


def test_tex_problems_reject_unknown_commands_and_unbalanced():
    assert tex_problems("S = P\\left(1+\\frac{r}{n}\\right)^{nt}") == []
    assert any("\\foo" in p for p in tex_problems("\\foo{x}"))
    assert any("скобки" in p for p in tex_problems("\\frac{a}{b"))
    assert any("\\left" in p for p in tex_problems("\\left( x"))
    problems = motion.validate_layers([_fig({"kind": "formula", "tex": "\\wat x"})], 10)
    assert problems and "\\wat" in problems[0]


def test_required_content_per_kind():
    for props, word in (({"kind": "formula", "tex": " "}, "tex"), ({"kind": "chart"}, "данных"),
                        ({"kind": "diagram"}, "блоков")):
        problems = motion.validate_layers([_fig(props)], 10)
        assert any(word in p for p in problems), (props, problems)


def test_chart_kind_and_diagram_links():
    chart = motion.normalize_layers([_fig({"kind": "chart", "chart": "line", "data": [
        {"label": "1\\nкв", "value": 3}, {"label": "2", "value": "x"}]})])[0]["props"]
    assert chart["chart"] == "line" and chart["data"][0]["label"] == "1\nкв" and chart["data"][1]["value"] == 0
    problems = motion.validate_layers([_fig({"kind": "diagram", "nodes": [{"id": "a", "label": "A"}, {"label": "Б"}],
                                             "edges": [{"from": "a", "to": "n2"}, {"from": "a", "to": "zz"}]})], 10)
    assert len(problems) == 1 and "'zz'" in problems[0]
    layer = motion.normalize_layers([_fig({"kind": "diagram", "nodes": [{"label": "A"}, {"label": "Б"}],
                                           "direction": "tb"})])[0]
    assert [n["id"] for n in layer["props"]["nodes"]] == ["n1", "n2"] and layer["props"]["direction"] == "tb"


def test_size_estimate_matches_engine_rules():
    assert figure_size({"kind": "chart"}) == (880.0, 700.0)
    assert figure_size({"kind": "diagram", "w": 500, "h": 400}) == (500.0, 400.0)
    w, h = figure_size({"kind": "formula", "tex": "E = mc^2"})
    assert 52 * 2 < w < 920 and h > 110
    # Длинная формула ужимается в предел ширины w.
    w, _h = figure_size({"kind": "formula", "tex": "a+b+c+d+e+f+g+h+i+j+k+l+m+n+o+p+q+r+s+t+u+v", "w": 600})
    assert w <= 600 + 1e-6
    tall = tex_estimate("\\frac{a}{b}", 100)[1]
    assert tall > tex_estimate("ab", 100)[1]
    from app.aspect import layer_size

    assert layer_size(_fig({"kind": "chart", "w": 700, "h": 500})) == (700.0, 500.0)


# ---------------------------------------------------------------- проверка раскладки


def _text(lid, y, size=96, start=0, end=4, text="ПРИВЕТ МИР"):
    return {"id": lid, "type": "text", "start": start, "end": end, "x": 0.5, "y": y, "props": {"text": text, "size": size}}


def test_layout_overlap_text_on_text_is_fail_and_graphic_is_warn():
    items = layout_items([_text("a", 0.4), _text("b", 0.41, start=1)], "9:16")
    over = [it for it in items if it["check"] == "overlap"]
    assert over and over[0]["status"] == "fail" and over[0]["mark"] == "✗" and over[0]["other"] == "b"
    assert 1.0 <= over[0]["t"] <= 4.0
    items = layout_items([_text("a", 0.4), _fig({"kind": "chart", "data": [{"label": "x", "value": 1}]}, id="g")],
                         "9:16")
    over = [it for it in items if it["check"] == "overlap"]
    assert over and over[0]["status"] == "warn" and over[0]["mark"] == "!"


def test_layout_no_overlap_when_apart_in_space_or_time():
    assert not [it for it in layout_items([_text("a", 0.3), _text("b", 0.6)], "9:16") if it["check"] == "overlap"]
    # Пересекаются только на входе/уходе (смена титров) — не наложение.
    a = {**_text("a", 0.4, end=2.0), "out": {"type": "fade", "duration": 0.3}}
    b = {**_text("b", 0.4, start=1.8, end=4), "in": {"type": "fade", "duration": 0.3}}
    assert not [it for it in layout_items([a, b], "9:16") if it["check"] == "overlap"]


def test_layout_out_of_frame_and_travelling_layers():
    items = layout_items([_fig({"kind": "formula", "tex": "a+b"}, id="f", x=1.3)], "9:16")
    assert any(it["check"] == "frame" and it["status"] == "fail" for it in items)
    edge = layout_items([_fig({"kind": "chart", "data": [{"label": "x", "value": 1}], "w": 1060}, id="c", x=0.53)], "9:16")
    assert any(it["check"] == "frame" and it["status"] == "warn" for it in edge)
    # Бегущая строка ключами уезжает за край нарочно — не трогаем.
    ticker = {**_text("t", 0.5), "keys": {"x": [{"t": 0, "v": 1.5}, {"t": 4, "v": -0.5}]}}
    assert not [it for it in layout_items([ticker], "9:16") if it["check"] == "frame"]


def test_layout_safe_zones_for_graphics_and_small_text():
    items = layout_items([_fig({"kind": "diagram", "nodes": [{"id": "a", "label": "A"}], "h": 600}, id="d", y=0.86)],
                         "9:16")
    assert any(it["check"] == "safe" and "ниже безопасной зоны" in it["text"] for it in items)
    small = layout_items([_text("s", 0.5, size=34), _text("x", 0.3, size=20)], "9:16")
    marks = {it["layer"]: it["status"] for it in small if it["check"] == "small"}
    assert marks == {"s": "warn", "x": "fail"}
    # Формула, ужатая по ширине, — по своему итоговому кеглю.
    long = _fig({"kind": "formula", "tex": "a+b+c+d+e+f+g+h+i+j+k+l+m+n+o+p+q+r+s+t+u+v+w+x+y+z", "w": 500}, id="lf")
    assert any(it["check"] == "small" and it["layer"] == "lf" for it in layout_items([long], "9:16"))


def test_layout_clean_scene_and_lint_clip_findings():
    layers = [_text("hook", 0.25), _fig({"kind": "formula", "tex": "E = mc^2"}, id="f", y=0.5)]
    assert layout_items(layers, "9:16") == []

    class Clock:
        clip_duration = 10.0

    out: dict = {}
    assert layout_findings({"layers": layers}, Clock(), out) == [] and out["layout"]["mark"] == "✓"
    bad = layers + [_text("dup", 0.26, start=0.5)]
    found = layout_findings({"layers": bad}, Clock(), out)
    assert out["layout"]["mark"] == "✗" and found[0]["check"] == "layout" and found[0]["priority"] == "P1"
    assert found[0]["message"].startswith("✗")
    lines = layout_warnings(bad, "9:16", only_ids={"dup"})
    assert lines and lines[0].startswith("✗ раскладка")


def test_lint_layers_reports_layout_for_new_layers_only():
    from app.layer_lint import lint_layers

    layers = [_text("a", 0.4), _text("b", 0.41, start=1)]
    assert any("раскладка" in w for w in lint_layers(layers, 10.0, only_ids={"b"}))
    assert not any("раскладка" in w for w in lint_layers(layers, 10.0))


def test_lint_check_registry_knows_layout():
    from app.quality_lint_base import CHECK_LABELS, CHECKS, normalize_checks

    assert "layout" in CHECKS and CHECK_LABELS["layout"]
    assert normalize_checks("overlap,inspect") == ["layout"]
