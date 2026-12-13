"""Панель «Изменения»: точка возврата сессии ИИ, список правок, принять, откатить всё и по одной."""

from __future__ import annotations

from app import ai_changes as AC
from app.agent_api import mcp_call_tool
from app.clip_history import capture, undo
from test_agent_tools import TITLE
from test_api_pipeline import _require_ffmpeg
from test_clip_spec import _setup


def _mcp(store, plan_id, name, args):
    out = mcp_call_tool(store, name, {"clip_id": plan_id, **args})
    assert not out.get("isError"), out
    return out.get("structuredContent") or {}


def _keys(session):
    return {(i["key"], i["change"]) for i in session["items"]}


def test_mcp_edits_open_one_session_and_list_changes(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    pid = plan["id"]
    assert client.get(f"/api/clip-plans/{pid}/ai-changes").json() == {"session": None}

    added = _mcp(store, pid, "add_layers", {"layers": [TITLE, {"type": "shape", "start": 3, "end": 4.5, "x": 0.7,
                                                               "y": 0.35, "props": {"kind": "star", "w": 200, "h": 200,
                                                                                    "fill": "#FFD600"}}]})
    first, second = [item["id"] for item in added["added"]]
    session = client.get(f"/api/clip-plans/{pid}/ai-changes").json()["session"]
    assert session and session["origins"] == [{"id": "mcp", "title": "Агент по MCP"}]
    assert _keys(session) == {(f"layer:{first}", "added"), (f"layer:{second}", "added")}
    assert session["counts"]["added"] == 2 and session["mixed"] is False

    # Второй вызов по MCP — шаг той же сессии, точка возврата прежняя.
    _mcp(store, pid, "update_layer", {"id": first, "patch": {"props": {"text": "НОВЫЙ"}}})
    again = client.get(f"/api/clip-plans/{pid}/ai-changes").json()["session"]
    assert again["id"] == session["id"] and len(again["steps"]) == 2
    assert _keys(again) == _keys(session)  # от точки возврата слой всё ещё «добавлен»

    # Откат одной правки: второй слой убран, первый остался.
    out = client.post(f"/api/clip-plans/{pid}/ai-changes/revert",
                      json={"session_id": session["id"], "key": f"layer:{second}"}).raise_for_status().json()
    assert out["status"] == "open" and _keys(out["session"]) == {(f"layer:{first}", "added")}
    layers = store.get_clip_plan(pid)["render_settings"]["layers"]
    assert [layer["id"] for layer in layers] == [first]

    # Принять: сессия закрыта, следующая правка ИИ откроет новую.
    client.post(f"/api/clip-plans/{pid}/ai-changes/accept", json={"session_id": session["id"]}).raise_for_status()
    assert client.get(f"/api/clip-plans/{pid}/ai-changes").json() == {"session": None}
    assert client.post(f"/api/clip-plans/{pid}/ai-changes/accept").status_code == 409


def test_revert_all_restores_point_and_ctrl_z_brings_ai_back(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    pid = plan["id"]
    before = capture(store, pid)
    _mcp(store, pid, "add_layers", {"layers": [TITLE]})
    after_ai = capture(store, pid)
    assert after_ai != before

    out = client.post(f"/api/clip-plans/{pid}/ai-changes/revert", json={}).raise_for_status().json()
    assert out["status"] == "reverted"
    assert capture(store, pid)["spec"] == before["spec"]
    assert client.get(f"/api/clip-plans/{pid}/ai-changes").json() == {"session": None}

    _fresh, _changes, label = undo(store, pid)
    assert label == "Откат изменений ИИ"
    assert capture(store, pid)["spec"]["render"]["layers"] == after_ai["spec"]["render"]["layers"]


def test_ctrl_z_of_everything_closes_session_and_human_edits_flag_mixed(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    pid = plan["id"]
    _mcp(store, pid, "add_layers", {"layers": [TITLE]})
    undo(store, pid)
    assert client.get(f"/api/clip-plans/{pid}/ai-changes").json() == {"session": None}

    _mcp(store, pid, "add_layers", {"layers": [TITLE]})
    # Ручная правка поверх правки ИИ: панель предупреждает, «Откатить всё» уберёт и её.
    spec = client.get(f"/api/clip-plans/{pid}/spec").json()
    spec["title"] = "Моё название"
    client.put(f"/api/clip-plans/{pid}/spec", json=spec).raise_for_status()
    session = client.get(f"/api/clip-plans/{pid}/ai-changes").json()["session"]
    assert session["mixed"] is True
    assert ("meta:title", "changed") in _keys(session)
    out = client.post(f"/api/clip-plans/{pid}/ai-changes/revert",
                      json={"key": "meta:title"}).raise_for_status().json()
    assert store.get_clip_plan(pid)["title"] == plan["title"] and out["session"]


def test_diff_pieces_subtitles_and_settings():
    before = {"spec": {"title": "a", "pieces": [{"segment_id": 1, "start_sec": 0, "end_sec": 5, "title": "A"},
                                                 {"segment_id": 2, "start_sec": 5, "end_sec": 9, "title": "B"}],
                       "render": {"transition": {"type": "cut"}, "layers": []}},
              "subtitles": {"lines": [{"start": 0, "end": 1, "text": "раз"}, {"start": 1, "end": 2, "text": "два"}]}}
    after = {"spec": {"title": "a", "pieces": [{"segment_id": 1, "start_sec": 1, "end_sec": 5, "title": "A"},
                                                {"start_sec": 20, "end_sec": 24, "title": "C"}],
                      "render": {"transition": {"type": "whip"}, "layers": [], "zoom": {"on": True}}},
             "subtitles": {"lines": [{"start": 0, "end": 1, "text": "раз"}, {"start": 1, "end": 2, "text": "три"}]}}
    items = AC.diff(before, after)
    keys = {(i["key"], i["change"]) for i in items}
    assert {("piece:1", "changed"), ("piece:new:1", "added"), ("piece:2", "removed"), ("set:transition", "changed"),
            ("set:zoom", "added"), ("sub:1", "changed")} <= keys
    changed_piece = next(i for i in items if i["key"] == "piece:1")
    assert changed_piece["t0"] == 0 and changed_piece["t1"] == 4 and changed_piece["revert_key"] == "pieces"
    patched = AC._patched(before, after, "set:zoom")
    assert "zoom" not in patched["spec"]["render"]
    assert AC._patched(before, after, "subtitles")["subtitles"] == before["subtitles"]
    assert AC.diff(before, before) == []
