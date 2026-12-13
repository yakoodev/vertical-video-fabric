"""Ключи «скорость + влияние», ровная скорость по пути, умное растяжение, пины и ручки шаблонов — схема бэкенда.

Движок — frontend/src/motion/temporal.ts, motionpath.ts, responsive.ts, pins.ts, templates/controls.ts
(node/motion-keyframes.test.mjs): здесь нормализация полей, схема для агента и ручки шаблона по MCP."""

from __future__ import annotations

from app.layer_tools_reference import _layer_schema
from app.motion_fields import _Report
from app.motion_normalize import _normalize_layers
from app.motion_template_tools import _brief, apply_controls, coerce_control, control_values


def _norm(layer: dict) -> tuple[dict, list[str]]:
    problems: list[str] = []
    out = _normalize_layers([layer], _Report(problems))
    return out[0][1], problems


def _shape(**kw) -> dict:
    return {"id": "s", "type": "shape", "start": 0, "end": 4, "props": {"kind": "rect", "w": 100, "h": 60}, **kw}


def test_temporal_sides_kept_and_clamped():
    layer, problems = _norm(_shape(keys={"x": [
        {"t": 0, "v": 0.2, "easeOut": {"speed": 0, "influence": 0.33}},
        {"t": 1, "v": 0.8, "easeIn": {"speed": 2.5, "influence": 7}},
    ]}))
    xs = layer["keys"]["x"]
    assert xs[0]["easeOut"] == {"speed": 0, "influence": 0.33}
    assert xs[1]["easeIn"] == {"speed": 2.5, "influence": 1}
    assert any("influence" in p for p in problems)


def test_temporal_snake_case_and_garbage():
    layer, problems = _norm(_shape(keys={"opacity": [
        {"t": 0, "v": 0, "ease_out": {"speed": 1}},
        {"t": 1, "v": 1, "easeIn": "fast"},
    ]}))
    pts = layer["keys"]["opacity"]
    assert pts[0]["easeOut"] == {"speed": 1, "influence": 0.3333}
    assert "easeIn" not in pts[1]
    assert any("easeIn" in p for p in problems)


def test_old_keys_unchanged():
    raw = {"t": 0, "v": 0.5, "ease": "outCubic"}
    layer, _ = _norm(_shape(keys={"y": [raw, {"t": 1, "v": 0.6}]}))
    assert layer["keys"]["y"][0] == raw
    assert "pathConstant" not in layer and "responsive" not in layer and "pin" not in layer and "template" not in layer


def test_layer_fields_responsive_pin_template_path():
    layer, problems = _norm(_shape(
        pathConstant=True,
        responsive={"intro": 0.4, "outro": 0.3, "base": 3},
        pin={"to": "quote", "edges": ["left", "right", "middle"], "pad": [10, 20, 30, 40]},
        template={"id": "quote-card", "inst": "t_abc123", "uid": "card"},
    ))
    assert layer["pathConstant"] is True
    assert layer["responsive"] == {"intro": 0.4, "outro": 0.3, "base": 3}
    assert layer["pin"]["to"] == "quote"
    assert layer["pin"]["pad"] == [10, 20, 30, 40]
    assert layer["pin"]["edges"][:2] == ["left", "right"]
    assert any("middle" in p for p in problems)
    assert layer["template"] == {"id": "quote-card", "inst": "t_abc123", "uid": "card"}
    # null — поле убрано (как «без пина»)
    cleared, _ = _norm(_shape(pin=None, responsive=None))
    assert cleared.get("pin") is None and cleared.get("responsive") is None


def test_agent_schema_describes_new_fields():
    schema = _layer_schema()
    props = schema["properties"]
    for name in ("pathConstant", "responsive", "pin"):
        assert name in props, name
    key = props["keys"]["additionalProperties"]["items"]["properties"]
    assert "easeIn" in key and "easeOut" in key
    assert key["easeOut"]["properties"]["influence"]["minimum"] == 0.001


CONTROLS = [
    {"id": "text", "name": "Текст", "kind": "text", "layer": "button", "param": "props.text"},
    {"id": "color", "name": "Цвет", "kind": "color", "layer": "button", "param": "props.bg.color",
     "also": [{"layer": "button", "param": "props.bg.gradient.0"}, {"layer": "button", "param": "shadow.color"}]},
    {"id": "size", "name": "Кегль", "kind": "slider", "layer": "button", "param": "props.size", "min": 40, "max": 120},
    {"id": "sparks", "name": "Искры", "kind": "checkbox", "layer": "spark*", "param": "enabled"},
]


def _inst_layers() -> list[dict]:
    ref = {"id": "subscribe", "inst": "t_1"}
    return [
        {"id": "b", "type": "text", "template": {**ref, "uid": "button"},
         "props": {"text": "Подписаться", "size": 74, "bg": {"color": "#FF1F4B", "gradient": ["#FF1F4B", "#FF5A3C"]}},
         "shadow": {"color": "#FF1F4B"}},
        {"id": "s0", "type": "shape", "template": {**ref, "uid": "spark0"}, "props": {}},
        {"id": "s1", "type": "shape", "template": {**ref, "uid": "spark1"}, "props": {}},
        {"id": "other", "type": "text", "template": {"id": "subscribe", "inst": "t_2", "uid": "button"},
         "props": {"text": "чужой"}},
    ]


def test_apply_controls_paths_and_instance():
    layers = _inst_layers()
    out, applied, problems = apply_controls(layers, "t_1", CONTROLS,
                                            {"text": "Жми", "color": "#00AA55", "size": 999, "sparks": False,
                                             "nope": 1})
    assert applied == {"text": "Жми", "color": "#00AA55", "size": 120, "sparks": False}
    assert problems and "nope" in problems[0] and "text" in problems[0]
    button = out[0]
    assert button["props"]["text"] == "Жми"
    assert button["props"]["bg"]["color"] == "#00AA55"
    assert button["props"]["bg"]["gradient"] == ["#00AA55", "#FF5A3C"]
    assert button["shadow"]["color"] == "#00AA55"
    assert button["props"]["size"] == 120
    assert out[1]["hidden"] is True and out[2]["hidden"] is True
    assert out[3]["props"]["text"] == "чужой", "другой экземпляр не тронут"
    assert layers[0]["props"]["text"] == "Подписаться", "исходные слои не изменились"
    assert control_values(out, "t_1", CONTROLS) == {"text": "Жми", "color": "#00AA55", "size": 120, "sparks": False}


def test_coerce_control_rejects_bad_values():
    assert coerce_control({"kind": "color"}, "красный") is None
    assert coerce_control({"kind": "slider", "min": 0, "max": 1}, "x") is None
    assert coerce_control({"kind": "checkbox"}, "true") is True


def test_brief_lists_controls():
    brief = _brief({"id": "x", "params": [], "controls": CONTROLS, "responsive": {"intro": 1.4, "outro": 0.3}})
    assert [c["id"] for c in brief["controls"]] == ["text", "color", "size", "sparks"]
    assert "param" not in brief["controls"][0]
    assert brief["responsive"] == {"intro": 1.4, "outro": 0.3}
