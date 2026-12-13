"""Инструменты код-слоя (``add_code_layer``, ``code_layer_examples``): агент пишет страницу с ``render(t)`` и манифест
свойств, сервис проверяет её линтером (app/code_layer.py) и ставит слой ``code`` тем же путём, что add_layers /
update_layer. Договор страницы — docs/motion/code-layer.md."""

from __future__ import annotations

from typing import Any

from app.code_layer import MAX_HTML_BYTES, MAX_SEC, examples, example, lint_code, norm_manifest, norm_values
from app.tool_core import _current_render, _layers_of, _num, _obj, Tool, ToolContext, ToolError

CONTRACT = (
    "Страница: самодостаточный HTML/SVG/Canvas ≤ 64 КБ, прозрачный фон. Объяви function render(t, props, vvf) — "
    "рисует кадр ТОЛЬКО из t (секунды слоя); необязательно async function setup(props, vvf) — один раз (DOM, "
    "шрифты). props — значения манифеста; vvf: width, height, fps, duration, random('ключ'), progress(t, a, b), "
    "ease.{in,out,inOut,outBack,outExpo}, lerp, clamp. CSS @keyframes можно (их перематывают на t). Нельзя: fetch "
    "и сеть, Date.now / performance.now / new Date(), Math.random (бери vvf.random('ключ')), setTimeout / "
    "setInterval / requestAnimationFrame, eval, внешние src/url (только data:), video/audio/iframe внутри. Одна "
    "цель на слой (goal; «и» — это два слоя); моменты — свойства number cue_<имя>_s; лесенка появлений — "
    "несколькими слоями со сдвигом start, не задержками внутри страницы.")


def _code_props(args: dict, problems: list[str]) -> dict:
    manifest = norm_manifest(args.get("manifest"), problems)
    props: dict[str, Any] = {"html": str(args.get("html") or ""), "manifest": manifest,
                             "values": norm_values(manifest, args.get("values"), problems),
                             "goal": " ".join(str(args.get("goal") or "").split())[:160]}
    for key in ("w", "h"):
        value = _num(args.get(key))
        if value is not None:
            props[key] = value
    return props


def h_add_code_layer(ctx: ToolContext, args: dict) -> dict:
    from app.layer_tools import h_add_layers, h_update_layer

    notes: list[str] = []
    props = _code_props(args, notes)
    duration = min(MAX_SEC, max(0.3, _num(args.get("duration")) or 4.0))
    report = lint_code(props, duration)
    if args.get("dry_run"):
        return {"ok": not report["errors"], "errors": report["errors"], "warnings": report["warnings"],
                "manifest": props["manifest"], "notes": notes, "bytes": len(props["html"].encode("utf-8")),
                "limit_bytes": MAX_HTML_BYTES}
    if report["errors"]:
        raise ToolError("код-слой не принят — страница нарушает договор (docs/motion/code-layer.md)",
                        report["errors"] + notes)
    layer_id = str(args.get("layer_id") or "").strip()
    timing: dict[str, Any] = {}
    if _num(args.get("at")) is not None:
        timing["start"] = max(0.0, float(_num(args.get("at")) or 0.0))
        timing["end"] = timing["start"] + duration
    place = {k: args[k] for k in ("x", "y", "scale", "in", "out", "name") if args.get(k) is not None}
    if layer_id:
        patch: dict[str, Any] = {"props": props, **place}
        if "start" in timing:
            patch.update(start=timing["start"], end=timing["end"])
        elif _num(args.get("duration")) is not None:
            current = next((l for l in _layers_of(_current_render(ctx)) if str(l.get("id")) == layer_id), None)
            if current is not None:
                patch["end"] = float(current.get("start") or 0.0) + duration
        out = h_update_layer(ctx, {"id": layer_id, "patch": patch})
    else:
        layer: dict[str, Any] = {"type": "code", "name": args.get("name") or (props["goal"][:40] or "код"),
                                 "x": 0.5, "y": 0.42, "start": timing.get("start", 0.0),
                                 "end": timing.get("end", duration), "props": props,
                                 "in": {"type": "fade", "duration": 0.25}, "out": {"type": "fade", "duration": 0.25},
                                 **place}
        if args.get("at_word") is not None:
            layer["at_word"] = args["at_word"]
            layer.pop("start", None)
            layer.pop("end", None)
            layer["duration"] = duration
        out = h_add_layers(ctx, {"layers": [layer]})
    cues = [p["name"] for p in props["manifest"] if p["name"].startswith("cue_")]
    out["code_warnings"] = report["warnings"]
    if notes:
        out["notes"] = notes
    out["check"] = ("рендер страницы — нашими часами в headless Chromium, превью — та же страница в iframe; "
                    "посмотри view_frame в начале, на моментах " + (", ".join(cues) if cues else "входа") +
                    " и в конце слоя")
    return out


def h_code_layer_examples(ctx: ToolContext, args: dict) -> dict:
    name = str(args.get("name") or "").strip()
    if name:
        found = example(name)
        if found is None:
            raise ToolError(f"примера {name!r} нет", [f"есть: {', '.join(e['name'] for e in examples())}"])
        return {"ok": True, "contract": CONTRACT, **found,
                "use": "add_code_layer(html, manifest, goal, w, h, duration, values) — правь страницу под задачу"}
    return {"ok": True, "contract": CONTRACT, "doc": "docs/motion/code-layer.md",
            "examples": [{"name": e["name"], "title": e["title"], "goal": e["goal"], "w": e["w"], "h": e["h"],
                          "duration": e["duration"], "props": [p["name"] for p in e["manifest"]]} for e in examples()]}


def tools() -> list[Tool]:
    return [
        Tool(
            "add_code_layer", "Ставлю код-слой",
            "Код-слой («мотив»): графика, которой нет среди типов слоёв (своя диаграмма, маршрут по карте, терминал, "
            "схема процесса), — ты пишешь самодостаточную HTML/SVG/Canvas-страницу с function render(t, props, vvf) "
            "и манифест свойств [{name, type: number|color|string|enum|bool, default, min?, max?, step?, options?, "
            "label?}]; моменты — number-свойства cue_<имя>_s (секунды слоя), их двигают в инспекторе. Рендер "
            "покадрово нашими часами в headless Chromium, альфа поверх видео; превью — та же страница в iframe. "
            + CONTRACT + " Чем отличаюсь от add_layers: страница пишется кодом, а не свойствами готового типа — "
            "бери, только если готового типа нет. layer_id — заменить страницу/манифест/значения у своего код-слоя; "
            "dry_run — только проверка линтером. Образцы — code_layer_examples. / Code layer: agent-written page "
            "with render(t) and a props manifest, rendered frame by frame with our clock.",
            _obj({"html": {"type": "string", "description": "страница с render(t); ≤ 64 КБ"},
                  "manifest": {"type": "array", "items": {"type": "object"},
                               "description": "[{name, type, default, min?, max?, step?, options?, label?}]"},
                  "values": {"type": "object", "description": "значения свойств, если отличаются от default"},
                  "goal": {"type": "string", "description": "одна цель слоя одной строкой"},
                  "w": {"type": "number", "description": "ширина страницы, px кадра 1080×1920 (1080)"},
                  "h": {"type": "number", "description": "высота страницы, px (600)"},
                  "x": {"type": "number"}, "y": {"type": "number"}, "scale": {"type": "number"},
                  "at": {"type": "number", "description": "секунды клипа"},
                  "at_word": {"type": "object", "description": "{text} или {line, word} — как в add_layers"},
                  "duration": {"type": "number", "description": f"секунды слоя (≤ {MAX_SEC:g}), 4 по умолчанию"},
                  "name": {"type": "string"}, "in": {"type": "object"}, "out": {"type": "object"},
                  "layer_id": {"type": "string", "description": "заменить свой код-слой (тот же id и время)"},
                  "dry_run": {"type": "boolean", "description": "только проверить страницу"}}, ["html"]),
            h_add_code_layer, mutating=True,
            label=lambda a: "Ставлю код-слой" + (f": {a.get('goal')}" if a.get("goal") else ""),
        ),
        Tool(
            "code_layer_examples", "Смотрю примеры код-слоёв",
            "Примеры код-слоёв и договор страницы: без name — список (столбики, маршрут по карте, терминал с "
            "печатью), с name — страница целиком с манифестом, чтобы переделать под задачу и поставить "
            "add_code_layer. / Code layer examples and the page contract.",
            _obj({"name": {"type": "string"}}),
            h_code_layer_examples, scope="global",
        ),
    ]
