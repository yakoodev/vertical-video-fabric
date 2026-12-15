"""Код-слой («мотив», app/code_layer.py): манифест и значения, линтер договора страницы, документ для браузера,
обвязка = копия превью, код-слой → анимированная картинка в рендере, инструменты add_code_layer / code_layer_examples.
Сам покадровый рендер в Chromium — node/code-layer.test.mjs."""

from __future__ import annotations

import re
from pathlib import Path

from app import code_layer as cl
from app import motion

ROOT = Path(__file__).resolve().parent.parent
PAGE = "<script>function render(t, props) { document.body.style.opacity = props.k * t; }</script>"


def _props(html: str = PAGE, **over) -> dict:
    return {"html": html, "manifest": [{"name": "k", "type": "number", "default": 1, "min": 0, "max": 2}],
            "values": {}, "goal": "кружок пульсирует", "w": 400, "h": 300, **over}


def test_manifest_normalizes_types_ranges_and_cues():
    problems: list[str] = []
    out = cl.norm_manifest([
        {"name": "size", "type": "int", "default": 50, "min": 100, "max": 10},
        {"name": "cue_hit_s", "type": "number", "default": -2},
        {"name": "on", "type": "boolean", "default": True},
        {"name": "mode", "type": "select", "options": ["a", "b"], "default": "z"},
        {"name": "Bad Name", "type": "number", "default": 1},
        {"name": "size", "type": "number", "default": 1},
        {"name": "cue_bad_s", "type": "string", "default": "x"},
    ], problems)
    names = [p["name"] for p in out]
    assert names == ["size", "cue_hit_s", "on", "mode", "cue_bad_s"]
    size, cue, on, mode = out[:4]
    assert size["min"] == 10 and size["max"] == 100 and size["default"] == 50
    assert cue["min"] == 0 and cue["default"] == 0  # момент не раньше начала слоя
    assert on == {"name": "on", "type": "bool", "default": True}
    assert mode["default"] == "a"
    assert any("Bad Name" in p for p in problems) and any("повтор" in p for p in problems)
    assert any("cue_bad_s" in p and "number" in p for p in problems)


def test_values_clamped_by_manifest_in_layer_normalization():
    raw = [{"id": "c1", "type": "code", "start": 1, "end": 4,
            "props": {**_props(), "values": {"k": 9, "nope": 1}}}]
    problems = motion.validate_layers(raw, 10)
    layer = motion.normalize_layers(raw)[0]
    assert layer["type"] == "code" and layer["props"]["values"] == {"k": 2}
    assert any("nope" in p for p in problems) and any("вне" in p for p in problems)
    assert cl.resolved_values(layer["props"]) == {"k": 2}
    empty = motion.validate_layers([{"type": "code", "props": {}}], 10)
    assert any("нет html" in p for p in empty)


def test_examples_are_clean_and_follow_contract():
    found = cl.examples()
    assert {e["name"] for e in found} == {"bar_chart", "route_map", "terminal", "type_machine"}
    for e in found:
        props = {"html": e["html"], "manifest": e["manifest"], "goal": e["goal"], "w": e["w"], "h": e["h"]}
        report = cl.lint_code(props, e["duration"])
        assert report == {"errors": [], "warnings": []}, (e["name"], report)
        assert any(p["name"].startswith("cue_") for p in e["manifest"]), e["name"]
        assert len(e["html"].encode("utf-8")) < cl.MAX_HTML_BYTES


def test_lint_forbidden_apis_and_rules():
    bad = ("<video src='a.mp4'></video><img src='https://x.test/a.png'><script>"
           "fetch('/x'); setTimeout(f, 10); const n = Date.now(); Math.random(); "
           "function render(t) {}</script>")
    errors = cl.lint_code(_props(bad))["errors"]
    for word in ("fetch", "таймеры", "часы", "Math.random", "видео", "внешние"):
        assert any(word in e for e in errors), (word, errors)
    # Слово в комментарии — не нарушение; без render — ошибка.
    report = cl.lint_code(_props("<script>// setTimeout тут не нужен\nfunction draw(t) {}</script>"))
    assert report["errors"] == ["страница не объявляет render(t) — function render(t, props, vvf) { … } рисует кадр из t"]
    assert cl.lint_code(_props("<script>render = (t) => 0;</script>"))["errors"] == []
    # Размер, одна цель, лесенка задержками.
    assert any("КБ" in e for e in cl.lint_code(_props(PAGE + "x" * cl.MAX_HTML_BYTES))["errors"])
    warns = cl.lint_code(_props(PAGE.replace("</script>", "const delay = 0.2;</script>"), goal="титр и стрелка"))["warnings"]
    assert any("два слоя" in w for w in warns) and any("сдвигом слоёв" in w for w in warns)
    calm = cl.lint_code(_props(PAGE.replace("</script>", "// interaction: части связаны\nconst delay = 0.2;</script>")))
    assert not any("сдвигом слоёв" in w for w in calm["warnings"])
    # Свойство манифеста не читается / страница читает чужое; момент после конца слоя.
    odd = _props("<script>function render(t, props) { return props.zz; }</script>",
                 manifest=[{"name": "cue_end_s", "type": "number", "default": 9}])
    warns = cl.lint_code(odd, 4)["warnings"]
    assert any("cue_end_s" in w and "не читает" in w for w in warns)
    assert any("props.zz" in w for w in warns) and any("позже конца слоя" in w for w in warns)


def test_document_has_csp_runtime_init_and_strips_wrappers():
    html = "<!doctype html><html><head><title>x</title></head><body class='a'>" + PAGE + "</body></html>"
    doc = cl.document_html(_props(html, values={"k": 1.5}), width=400, height=300, fps=30, duration=2, layer_id="c1")
    assert doc.count("<body>") == 1 and "class='a'" not in doc and "<!doctype html><html><head>" in doc
    assert "default-src 'none'" in doc and "connect-src 'none'" in doc and "'unsafe-eval'" not in doc
    assert 'window.__VVF_INIT={"id": "c1", "width": 400' in doc and '"k": 1.5' in doc
    assert cl.runtime_js() in doc
    sneaky = cl.document_html(_props(values={}, manifest=[{"name": "s", "type": "string", "default": "</script><b>"}]),
                              width=10, height=10)
    assert "</script><b>" not in sneaky.split("<script>window.__VVF_INIT=")[1].split(";</script>")[0]


def test_runtime_is_the_same_text_as_preview_mirror():
    ts = (ROOT / "frontend" / "src" / "motion" / "coderuntime.ts").read_text("utf-8")
    body = re.search(r"String\.raw`(.*?)`;", ts, re.S)
    assert body and body.group(1) == cl.runtime_js(), "обвязка превью и рендера разошлась — правь оба файла"


def test_cache_key_depends_on_page_values_and_length():
    base = cl.cache_key(_props(), 3.0)
    assert base == cl.cache_key(_props(), 3.0) and re.fullmatch(r"[0-9a-f]{32}", base)
    assert base != cl.cache_key(_props(values={"k": 2}), 3.0)
    assert base != cl.cache_key(_props(), 4.0)
    assert base != cl.cache_key(_props(PAGE + " "), 3.0)
    assert cl.frame_count(2.0) == 61 and cl.frame_count(999) == int(cl.MAX_SEC * cl.FPS) + 1


def test_expand_code_layers_into_animated_image(tmp_path):
    calls: list[tuple[float, str]] = []

    def fake_render(props, duration, layer_id=""):
        calls.append((duration, layer_id))
        return {"ref": cl.code_ref("a" * 32), "violations": ["Math.random"]}

    layers = motion.normalize_layers([
        {"id": "t1", "type": "text", "start": 0, "end": 2, "props": {"text": "hi"}},
        {"id": "c1", "type": "code", "start": 1, "end": 3.5, "x": 0.3, "keys": {"scale": [{"t": 0, "v": 1}]},
         "props": _props()},
        {"id": "c2", "type": "code", "start": 0, "end": 1, "props": _props("<p>нет render</p>")},
        {"id": "c3", "type": "code", "start": 0, "end": 1, "hidden": True, "props": _props()},
    ])
    notes: list[str] = []
    out = cl.expand_code_layers(layers, notes, render=fake_render)
    assert [l["id"] for l in out] == ["t1", "c1"]
    image = out[1]
    assert image["type"] == "image" and image["props"]["asset_id"] == "codelayer:" + "a" * 32
    assert image["props"]["w"] == 400 and image["start"] == 1 and image["end"] == 3.5 and image["x"] == 0.3
    assert image["keys"] == layers[1]["keys"] and image["code_layer"] is True
    assert calls == [(2.5, "c1")]
    assert any("c2" in n and "render" in n for n in notes) and any("Math.random" in n for n in notes)
    plain = layers[:1]
    assert cl.expand_code_layers(plain, []) is plain


def test_code_ref_resolves_only_cached_webm(tmp_path, monkeypatch):
    monkeypatch.setattr(cl, "cache_dir", lambda: tmp_path)
    key = "b" * 32
    assert cl.ref_path(cl.code_ref(key)) is None
    (tmp_path / f"{key}.webm").write_bytes(b"x")
    assert cl.ref_path(cl.code_ref(key)) == tmp_path / f"{key}.webm"
    assert cl.ref_path("codelayer:../../etc") is None and cl.ref_path("emoji:1f525") is None
    from app.motion_render import _resolve_ref

    assert _resolve_ref(None, cl.code_ref(key), "image") == tmp_path / f"{key}.webm"


def test_render_webm_caches_and_builds_args(tmp_path, monkeypatch):
    monkeypatch.setattr(cl, "cache_dir", lambda: tmp_path)
    monkeypatch.setattr("app.svg_webm.chromium_path", lambda: "/usr/bin/chromium")
    monkeypatch.setattr(cl, "renderer_command", lambda: ["node", "node/code-layer.mjs"])
    seen: list[list[str]] = []

    def run(args, timeout):
        seen.append(args)
        Path(args[args.index("--out") + 1]).write_bytes(b"webm")
        return '{"ok": true, "frames": 61, "width": 400, "height": 300, "violations": []}\n'

    first = cl.render_webm(_props(), 2.0, run=run, layer_id="c1")
    again = cl.render_webm(_props(), 2.0, run=run)
    assert first["cached"] is False and again["cached"] is True and len(seen) == 1
    args = seen[0]
    assert args[args.index("--frames") + 1] == "61" and args[args.index("--width") + 1] == "400"
    doc = Path(args[args.index("--in") + 1]).read_text("utf-8")
    assert "font-src data: file:" in doc and '"id": "c1"' in doc
    assert first["ref"] == cl.code_ref(first["key"]) and cl.ref_path(first["ref"]) is not None


def test_add_code_layer_and_examples_tools(tmp_path, monkeypatch):
    from app.agent_tools import ToolContext, run_tool
    from app.clip_history import snapshot
    from test_cuts import _two_pieces

    store, _service, plan, _preset = _two_pieces(tmp_path, monkeypatch)
    ctx = ToolContext(store=store, clip_plan_id=plan["id"], on_first_change=lambda: snapshot(store, plan["id"], "тест"))
    out, ok = run_tool(ctx, "code_layer_examples", {})
    assert ok and {e["name"] for e in out["examples"]} == {"bar_chart", "route_map", "terminal", "type_machine"}
    ex, ok = run_tool(ctx, "code_layer_examples", {"name": "terminal"})
    assert ok and "function render" in ex["html"] and ex["manifest"]
    out, ok = run_tool(ctx, "add_code_layer", {"html": "<script>fetch('x')</script>", "goal": "x"})
    assert not ok and any("fetch" in p for p in out["problems"])
    dry, ok = run_tool(ctx, "add_code_layer", {"html": ex["html"], "manifest": ex["manifest"], "dry_run": True})
    assert ok and dry["ok"] and not dry["errors"] and any("goal" in w for w in dry["warnings"])
    out, ok = run_tool(ctx, "add_code_layer", {"html": ex["html"], "manifest": ex["manifest"], "goal": ex["goal"],
                                               "w": ex["w"], "h": ex["h"], "at": 0.5, "duration": 2,
                                               "values": {"cps": 40}})
    assert ok, out
    saved = (store.get_clip_plan(plan["id"]).get("render_settings") or {}).get("layers") or []
    code = [l for l in saved if l.get("type") == "code"]
    assert len(code) == 1 and code[0]["props"]["values"] == {"cps": 40} and code[0]["start"] == 0.5
    assert "код-слой" in out["added"][0]["summary"] and "cue_type_s" in out["check"]
    lid = code[0]["id"]
    out, ok = run_tool(ctx, "add_code_layer", {"layer_id": lid, "html": ex["html"], "manifest": ex["manifest"],
                                               "goal": ex["goal"], "values": {"cps": 10}, "duration": 1.5})
    assert ok, out
    saved = (store.get_clip_plan(plan["id"]).get("render_settings") or {}).get("layers") or []
    code = [l for l in saved if l.get("type") == "code"]
    assert len(code) == 1 and code[0]["props"]["values"] == {"cps": 10} and code[0]["end"] == 2.0
