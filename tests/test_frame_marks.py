"""Пометки на кадре для ИИ-правок (app/frame_marks.py): метки 1A, 1B… не перенумеровываются, хранение и статусы,
блок для агента (цели, просьбы, стиль, замена текста, слои под целью), «слой под 1A» в инструментах (@1A), снимок кадра
картинкой в первом запросе ИИ-монтажёра, HTTP и MCP."""

from __future__ import annotations

import base64

import pytest

from app import agent_tools
from app import editor_pointers as EP
from app import frame_marks as FM
from app import project_chat as C
from app import voice_edit_events as EV
from app.project_chat_threads import clip_thread
from test_agent_chat import Scripted, _plan, env  # noqa: F401 - фикстура env

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PNG_URL = "data:image/png;base64," + base64.b64encode(PNG).decode("ascii")
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
LAYERS = [
    {"id": "bg", "type": "image", "start": 0, "end": 30, "x": 0.5, "y": 0.5, "scale": 1, "props": {}},
    {"id": "hook", "type": "text", "start": 0, "end": 5, "x": 0.5, "y": 0.2, "props": {"text": "СМОТРИ"}},
]


@pytest.fixture(autouse=True)
def _clean():
    EV.clear()
    EP.clear()
    yield
    EV.clear()
    EP.clear()


def _body(**extra):
    body = {
        "number": 1, "t": 2.5, "fw": 1080, "fh": 1920, "format": "9:16", "comment": "поправь начало",
        "screenshot": PNG_URL,
        "selections": [
            {"id": "s1", "label": "1A", "kind": "rect", "x": 300, "y": 280, "w": 480, "h": 220, "note": "сделай крупнее",
             "layers": [{"id": "hook", "type": "text", "label": "СМОТРИ", "text": "СМОТРИ", "cover": 0.8,
                         "box": {"x": 320, "y": 300, "w": 440, "h": 160}},
                        {"id": "bg", "type": "image", "cover": 0.1}]},
            {"id": "s3", "label": "1C", "kind": "point", "x": 540, "y": 1500, "note": "убери"},
        ],
        "style_intents": [{"selection_id": "s1", "property": "цвет", "value": "#ffd400"},
                          {"selection_id": "nope", "property": "цвет", "value": "красный"}],
        "text_replacements": [{"selection_id": "s1", "layer_id": "hook", "before": "СМОТРИ", "after": "ГЛЯДИ"}],
    }
    body.update(extra)
    return body


def _with_layers(store, plan):
    store.set_clip_plan_render_settings(plan["id"], {"layers": LAYERS})


def test_labels_never_renumber():
    assert FM.next_label(1, []) == "1A"
    assert FM.next_label(1, ["1A", "1C"]) == "1D"  # удалённая 1B не освобождает букву
    assert FM.next_label(2, ["1A", "1B"]) == "2A"
    assert FM.next_label(3, [f"3{chr(65 + i)}" for i in range(26)]) == "3AA"
    sels = [{"id": "", "label": "1C"}, {"id": "", "label": "9A"}, {"id": "x", "label": "1C"}]
    FM._assign_labels(1, sels)
    assert [s["label"] for s in sels] == ["1C", "1D", "1E"]
    assert sels[0]["id"] == "m1-1C" and sels[2]["id"] == "x"


def test_store_status_and_prompt(env):  # noqa: F811
    _c, store, source, _pid = env
    plan = _plan(store, source["id"])
    _with_layers(store, plan)
    item = FM.create(store, plan["id"], _body())
    assert item["number"] == 1 and [s["label"] for s in item["selections"]] == ["1A", "1C"]
    assert item["has_image"] and FM.image_path(store, item["id"]).read_bytes() == PNG
    assert len(item["style_intents"]) == 1  # цель «nope» не из этой пометки
    # Точка без слоёв от монтажки: сервер прикинул сам по центрам слоёв (фон в центре — не у точки).
    point = item["selections"][1]
    assert point["kind"] == "point" and point["w"] == 0 and point["layers"] == []
    assert EV.since(plan["id"], 0)[-1]["type"] == "frame_marks"
    # Номер занят — следующий; метки берут новый номер, буквы — свои.
    second = FM.create(store, plan["id"], _body(number=1, screenshot=None))
    assert second["number"] == 2 and [s["label"] for s in second["selections"]] == ["2A", "2B"]
    assert FM.next_number(store, plan["id"]) == 3

    text = FM.prompt_block(item)
    assert "Пометки на кадре №1 (annotation_id" in text and "t = 2.5 с" in text
    assert "• 1A: область x=300 y=280 w=480 h=220 px" in text and "просьба: сделай крупнее" in text
    assert 'стиль: цвет → "#ffd400"' in text and 'текст заменить на "ГЛЯДИ"' in text and 'было "СМОТРИ"' in text
    assert "«hook» (text" in text and '"@1A"' in text
    assert "• 1C: точка x=540 y=1500" in text and "слоёв под целью нет" in text

    done = FM.set_status(store, item["id"], FM.RESOLVED, ["1a"], reply="крупнее")
    assert done["status"] == FM.OPEN and done["selections"][0]["status"] == FM.RESOLVED
    assert "1A — СДЕЛАНО" in FM.prompt_block(done)
    done = FM.set_status(store, item["id"], FM.RESOLVED)
    assert done["status"] == FM.RESOLVED and done["resolved_at"] and done["reply"] == "крупнее"
    with pytest.raises(ValueError):
        FM.set_status(store, item["id"], FM.RESOLVED, ["1Z"])
    assert [i["number"] for i in FM.list_marks(store, plan["id"], FM.OPEN)] == [2]
    opened = FM.open_block(store, plan["id"])
    assert "№2" in opened and "№1 " not in opened

    with pytest.raises(ValueError):
        FM.clean_payload({"fw": 1080, "fh": 1920, "selections": []})
    with pytest.raises(ValueError):
        FM.clean_payload({"fw": 0, "fh": 1920, "selections": [{"x": 1, "y": 1, "w": 5, "h": 5}]})
    # Не картинка вместо снимка — снимка нет, пометка есть.
    bad = FM.create(store, plan["id"], _body(screenshot="data:image/png;base64," + base64.b64encode(b"zzz").decode()))
    assert bad["has_image"] is False
    FM.delete(store, plan["id"], item["id"])
    assert FM.image_path(store, item["id"]) is None and len(FM.list_marks(store, plan["id"])) == 2


def test_server_hit_test_when_editor_sent_none(env):  # noqa: F811
    _c, store, source, _pid = env
    plan = _plan(store, source["id"])
    _with_layers(store, plan)
    item = FM.create(store, plan["id"], {"t": 1, "fw": 1080, "fh": 1920, "selections": [
        {"x": 200, "y": 200, "w": 700, "h": 300},  # центр «hook» (540, 384)
        {"x": 0, "y": 0, "w": 1080, "h": 1920}]})
    first, whole = item["selections"]
    assert [(l["id"], l.get("approx")) for l in first["layers"]] == [("hook", True)]
    assert first["layers"][0]["text"] == "СМОТРИ"
    assert [l["id"] for l in whole["layers"]] == ["hook", "bg"]  # сверху вниз
    late = FM.create(store, plan["id"], {"t": 10, "fw": 1080, "fh": 1920, "selections": [
        {"x": 0, "y": 0, "w": 1080, "h": 1920}]})
    assert [l["id"] for l in late["selections"][0]["layers"]] == ["bg"]  # «hook» кончился на 5 с


def test_layer_under_mark_in_tools(env):  # noqa: F811
    _c, store, source, _pid = env
    plan = _plan(store, source["id"])
    _with_layers(store, plan)
    FM.create(store, plan["id"], _body())
    args, problems = FM.resolve_layer_refs(store, plan["id"], {"id": "@1A", "patch": {}})
    assert args["id"] == "hook" and not problems
    args, problems = FM.resolve_layer_refs(store, plan["id"], {"ids": ["mark:1a", "bg", "@1A"]})
    assert args["ids"] == ["hook", "bg"] and not problems
    _args, problems = FM.resolve_layer_refs(store, plan["id"], {"id": "@1C"})
    assert "нет слоёв" in problems[0]
    _args, problems = FM.resolve_layer_refs(store, plan["id"], {"id": "@7A"})
    assert "нет цели 7A" in problems[0]
    assert FM.resolve_layer_refs(store, plan["id"], {"id": "t1"}) == ({"id": "t1"}, [])

    ctx = agent_tools.ToolContext(store=store, clip_plan_id=plan["id"])
    result, ok = agent_tools.run_tool(ctx, "update_layer", {"id": "@1A", "patch": {"scale": 1.4}}, validate=True)
    assert ok, result
    layers = store.get_clip_plan(plan["id"], include_segments=False)["render_settings"]["layers"]
    assert next(l for l in layers if l["id"] == "hook")["scale"] == 1.4
    result, ok = agent_tools.run_tool(ctx, "remove_layers", {"ids": ["@1C"]}, validate=True)
    assert not ok and "нет слоёв" in result["problems"][0]

    listed, ok = agent_tools.run_tool(ctx, "frame_marks", {}, validate=True)
    assert ok and listed["count"] == 1 and listed["annotations"][0]["selections"][0]["label"] == "1A"
    mark_id = listed["annotations"][0]["id"]
    image, ok = agent_tools.run_tool(ctx, "frame_marks", {"annotation_id": mark_id, "image": True}, validate=True)
    assert ok and isinstance(image, agent_tools.ImageResult) and image.data == PNG and image.info["t"] == 2.5
    done, ok = agent_tools.run_tool(ctx, "resolve_frame_marks", {"labels": ["1A", "1C"], "reply": "сделал"},
                                    validate=True)
    assert ok and done["annotations"][0]["status"] == "resolved"
    _r, ok = agent_tools.run_tool(ctx, "resolve_frame_marks", {"labels": ["5A"]}, validate=True)
    assert not ok


def test_clip_chat_gets_block_and_screenshot(env):  # noqa: F811
    _c, store, source, _pid = env
    plan = _plan(store, source["id"])
    _with_layers(store, plan)
    item = FM.create(store, plan["id"], _body())
    other = FM.create(store, plan["id"], _body(screenshot=None, comment="второе"))
    thread = clip_thread(store, plan["id"])
    gemini = Scripted([[{"text": "Сделал."}]])
    C.send_to_thread(store, thread["id"], "", client=gemini,
                     attachments=[{"kind": "marks", "id": item["id"], "number": 1, "t": 2.5, "count": 2}])
    assert C.wait_thread(thread["id"], 20)
    parts = gemini.requests[0]["contents"][-1]["parts"]
    text = parts[0]["text"]
    assert "[Прикреплены Пометки на кадре №1" in text and "просьба: сделай крупнее" in text
    assert f"№2 (annotation_id {other['id']}" in text  # другая открытая — коротким списком
    assert any("Снимок кадра пометок №1" in (p.get("text") or "") for p in parts)
    images = [p for p in parts if "inlineData" in p]
    assert len(images) == 1 and base64.b64decode(images[0]["inlineData"]["data"]) == PNG
    user = C.thread_messages(store, thread["id"])[-2]
    assert user["text"] == "(пометил на кадре)" and user["meta"]["attachments"][0]["kind"] == "marks"


def test_http_and_mcp(env):  # noqa: F811
    client, store, source, _pid = env
    plan = _plan(store, source["id"])
    base = f"/api/clip-plans/{plan['id']}/frame-marks"
    assert client.get(base).json() == {"items": [], "next_number": 1}
    created = client.post(base, json=_body()).json()
    assert created["number"] == 1 and created["image_url"].endswith(f"/{created['id']}/image")
    assert client.get(created["image_url"]).content == PNG
    assert client.post(base, json={"fw": 1080, "fh": 1920, "selections": []}).status_code == 400
    patched = client.patch(f"{base}/{created['id']}", json={"status": "resolved", "labels": ["1C"]}).json()
    assert [s["status"] for s in patched["selections"]] == ["open", "resolved"]
    assert client.get(base, params={"status": "open"}).json()["items"][0]["id"] == created["id"]
    assert client.get(f"/api/clip-plans/{plan['id'] + 50}/frame-marks").status_code == 404

    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "frame_marks", "arguments": {"clip_id": plan["id"]}}}
    res = client.post("/mcp", json=body, headers=HEADERS).json()["result"]
    assert res["structuredContent"]["count"] == 1
    body["params"] = {"name": "resolve_frame_marks", "arguments": {"clip_id": plan["id"], "annotation_id": created["id"]}}
    res = client.post("/mcp", json=body, headers=HEADERS).json()["result"]
    assert res["structuredContent"]["annotations"][0]["status"] == "resolved"
    assert client.delete(f"{base}/{created['id']}").json() == {"ok": True}
    assert client.get(base).json()["items"] == []
    # Плашка «пометки» в указателях монтажки.
    pointer = EP.clean_pointer({"kind": "marks", "id": 7, "number": 3, "t": 1.25, "count": 2})
    assert pointer == {"kind": "marks", "id": 7, "number": 3, "count": 2, "t": 1.25}
    assert "annotation_id 7" in EP.attachment_line(pointer)
    assert EP.clean_pointer({"kind": "marks", "id": 0}) is None
