"""«Показать агенту»: плашки слоя/момента/отрезка/области в чате клипа доходят до агента точными числами, указатели
открытой монтажки читаются по MCP (editor_pointers), правки агента и новые файлы — событиями в поток монтажки,
ответ агента помнит, сколько он работал («Работал 3 мин · 11 шагов»)."""

from __future__ import annotations

import pytest

from app import editor_pointers as EP
from app import project_chat as C
from app import voice_edit_events as EV
from test_agent_chat import Scripted, _plan, env  # noqa: F401 - фикстура env

HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
LAYER = {"kind": "layer", "id": "t1", "label": "БАМ", "layer_type": "text", "start": 1, "end": 2.5, "track": 1}
AREA = {"kind": "area", "x": 108, "y": 192, "w": 432, "h": 384, "fw": 1080, "fh": 1920, "t": 3.2, "format": "9:16"}


@pytest.fixture(autouse=True)
def _clean():
    EV.clear()
    EP.clear()
    yield
    EV.clear()
    EP.clear()


def _rpc(client, name, arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    return client.post("/mcp", json=body, headers=HEADERS).json()["result"]


def test_pointer_lines_carry_exact_numbers():
    layer = EP.clean_pointer(LAYER)
    assert layer == {"kind": "layer", "label": "БАМ", "id": "t1", "layer_type": "text", "start": 1.0, "end": 2.5,
                     "track": 1}
    assert "layer_id «t1»" in EP.attachment_line(layer) and "1–2.5 с" in EP.attachment_line(layer)
    assert "t = 4.25 с" in EP.attachment_line(EP.clean_pointer({"kind": "moment", "t": 4.25}))
    rng = EP.clean_pointer({"kind": "range", "start": 6, "end": 2, "sel": {"kind": "piece", "index": 1}})
    assert (rng["start"], rng["end"], rng["sel"]) == (2.0, 6.0, {"kind": "piece", "index": 1})
    assert "2–6 с" in EP.attachment_line(rng) and "piece #2" in EP.attachment_line(rng)
    area = EP.clean_pointer(AREA)
    line = EP.attachment_line(area)
    assert "x=108 y=192 w=432 h=384 px в кадре 1080×1920" in line
    assert "центр x=0.300 y=0.200" in line and "t = 3.2 с" in line
    # Вылезшая за кадр область обрезается по кадру, мусор отбрасывается.
    big = EP.clean_pointer({**AREA, "x": 1000, "w": 500})
    assert big["x"] + big["w"] <= 1080
    for bad in ({"kind": "layer"}, {"kind": "moment", "t": "nan"}, {"kind": "area", "x": 1}, {"kind": "zzz"}, "x"):
        assert EP.clean_pointer(bad) is None


def test_chat_message_with_pointers_reaches_agent(env):  # noqa: F811
    _c, store, source, pid = env
    thread = C.create_thread(store, pid, title="Показ")
    gemini = Scripted([[{"text": "вижу"}]])
    C.send_to_thread(store, thread["id"], "убери вот это", client=gemini,
                     attachments=[LAYER, AREA, {"kind": "moment", "t": 2}, {"kind": "layer", "id": ""}])
    assert C.wait_thread(thread["id"], 10)
    prompt = gemini.requests[0]["contents"][-1]["parts"][0]["text"]
    assert "layer_id «t1»" in prompt and "x=108 y=192 w=432 h=384" in prompt and "t = 2 с" in prompt
    user, reply = C.thread_messages(store, thread["id"])[-2:]
    assert [a["kind"] for a in user["meta"]["attachments"]] == ["layer", "area", "moment"]
    assert reply["status"] == "done" and reply["meta"]["worked_sec"] >= 0
    # Только плашки, без текста — реплика не пустая и не «(файл)».
    C.send_to_thread(store, thread["id"], "", client=Scripted([[{"text": "ок"}]]), attachments=[AREA])
    assert C.wait_thread(thread["id"], 10)
    assert C.thread_messages(store, thread["id"])[-2]["text"] == "(показал в монтажке)"


def test_pointers_over_http_and_mcp(env):  # noqa: F811
    client, store, source, _pid = env
    plan = _plan(store, source["id"])
    tools = {t["name"]: t for t in client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                                                headers=HEADERS).json()["result"]["tools"]}
    assert tools["editor_pointers"]["annotations"]["readOnlyHint"] is True
    empty = _rpc(client, "editor_pointers", {})["structuredContent"]
    assert empty["pointers"] is None and "монтажка не открыта" in empty["note"]
    saved = client.put(f"/api/editor/pointers/{plan['id']}", json={
        "playhead": 3.456, "selection": LAYER, "items": [AREA, {"kind": "bogus"}], "playing": False}).json()
    assert saved["playhead"] == 3.46 and saved["selection"]["id"] == "t1" and len(saved["items"]) == 1
    assert client.get("/api/editor/pointers").json()["pointers"]["clip_id"] == plan["id"]
    got = _rpc(client, "editor_pointers", {"clip_id": plan["id"]})["structuredContent"]["pointers"]
    assert got["playhead"] == 3.46 and got["items"][0]["w"] == 432 and got["age_sec"] >= 0
    assert any("layer_id «t1»" in line for line in got["lines"])
    assert _rpc(client, "editor_pointers", {"clip_id": plan["id"] + 99})["structuredContent"]["pointers"] is None


def test_agent_edits_and_new_assets_reach_open_editor(env, tmp_path):  # noqa: F811
    _c, store, source, _pid = env
    plan = _plan(store, source["id"])
    EP.publish_change(plan["id"], "add_layers", True, "mcp")
    EP.publish_change(plan["id"], "get_clip", True, "mcp")  # чтение — не правка
    EP.publish_change(plan["id"], "add_layers", False, "mcp")  # ошибка — не правка
    events = EV.since_with_global(plan["id"], 0)
    assert [(e["type"], e.get("tool"), e.get("by")) for e in events] == [("changed", "add_layers", "mcp")]
    file = tmp_path / "cat.png"
    file.write_bytes(b"png")
    asset = store.create_montage_asset(kind="image", label="кот", file_path=file)
    events = EV.since_with_global(plan["id"], events[-1]["seq"])
    assert [(e["type"], e["asset_id"]) for e in events] == [("assets", asset["id"])]
    assert EV.since(plan["id"], 0)[-1]["type"] == "changed"  # общие события не сыплются в корзину клипа
