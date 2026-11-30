"""Короткий tools/list MCP (основа + find_tools/call_tool), сценарии MCP prompts и поле not_checked у правок.

app/mcp_catalog.py, app/mcp_prompts.py, app/tool_honesty.py; идея — kajisho5/ffmpeg-skill (MIT).
"""

from __future__ import annotations

import json
import re

from app import agent_api, agent_tools, mcp_catalog, mcp_prompts, playbooks, tool_honesty
from app.agent_api import mcp_handle
from app.settings import settings
from test_api_pipeline import _require_ffmpeg
from test_clip_spec import _setup

HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def _rpc(method, params=None, tools_mode=None):
    body = {"jsonrpc": "2.0", "id": 1, "method": method, **({"params": params} if params is not None else {})}
    return mcp_handle(None, body, None, tools_mode)


def _http(client, method, params=None, url="/mcp", headers=None):
    body = {"jsonrpc": "2.0", "id": 1, "method": method, **({"params": params} if params is not None else {})}
    return client.post(url, json=body, headers={**HEADERS, **(headers or {})}).json()


# --------------------------------------------------------------------------- #
# tools/list
# --------------------------------------------------------------------------- #


def test_default_tools_list_is_the_slim_core(monkeypatch):
    monkeypatch.setattr(settings, "mcp_tools", "core")
    listed = [t["name"] for t in _rpc("tools/list")["result"]["tools"]]
    catalog = agent_api.mcp_tool_list()
    assert len(catalog) > 150
    assert listed[:2] == list(mcp_catalog.META_NAMES)
    assert listed[2:] == [n for n in mcp_catalog.MCP_CORE_TOOLS if n in {t["name"] for t in catalog}]
    assert 12 <= len(listed) - len(mcp_catalog.META_NAMES) <= 17
    assert len(set(listed)) == len(listed)
    # Основа — существующие инструменты (опечатка в списке молча спрятала бы инструмент).
    assert set(mcp_catalog.MCP_CORE_TOOLS) <= {t["name"] for t in catalog}
    slim_bytes = len(json.dumps(_rpc("tools/list")["result"], ensure_ascii=False))
    full_bytes = len(json.dumps(_rpc("tools/list", tools_mode="all")["result"], ensure_ascii=False))
    assert slim_bytes < full_bytes / 5


def test_full_list_switches(monkeypatch):
    monkeypatch.setattr(settings, "mcp_tools", "core")
    total = len(agent_api.mcp_tool_list()) + len(mcp_catalog.META_NAMES)
    assert len(_rpc("tools/list", tools_mode="all")["result"]["tools"]) == total  # /mcp?tools=all, X-VVF-Tools
    assert len(_rpc("tools/list", {"_meta": {"vvf/tools": "all"}})["result"]["tools"]) == total
    monkeypatch.setattr(settings, "mcp_tools", "all")  # env MCP_TOOLS=all
    assert len(_rpc("tools/list")["result"]["tools"]) == total
    # Основа плюс группа и отдельное имя.
    names = {t["name"] for t in _rpc("tools/list", tools_mode="core,voice_edit,set_camera")["result"]["tools"]}
    assert {"voice_edit_next", "voice_edit_done", "set_camera", "get_clip", "find_tools"} <= names
    assert "set_music" not in names
    init = _rpc("initialize", {"protocolVersion": "2025-06-18"}, tools_mode="core")["result"]
    vvf = init["capabilities"]["experimental"]["vvf/tools"]
    assert vvf["mode"] == "core" and vvf["call_any"] is True and "tools=all" in vvf["full_list"]
    assert "find_tools" in init["instructions"] and "/mcp?tools=all" in init["instructions"]


def test_parse_mode():
    assert mcp_catalog.parse_mode("").everything is False and mcp_catalog.parse_mode("").extra == ()
    assert mcp_catalog.parse_mode("ALL").everything is True
    assert mcp_catalog.parse_mode("core, audio  set_camera").extra == ("audio", "set_camera")
    assert mcp_catalog.parse_mode("core,audio").label == "core,audio"


def test_new_tools_are_findable_without_touching_the_core_list():
    """Инструмент вне основы и вне групп чата всё равно в каталоге: группа other (новые инструменты других модулей)."""
    catalog = agent_api.mcp_tool_list()
    groups = mcp_catalog.tool_groups(catalog)
    grouped = {n for _d, members in groups.values() for n in members}
    assert grouped == {t["name"] for t in catalog}


# --------------------------------------------------------------------------- #
# find_tools / call_tool
# --------------------------------------------------------------------------- #


def _find(args):
    result = _rpc("tools/call", {"name": "find_tools", "arguments": args})["result"]
    assert result["isError"] is (result["structuredContent"].get("ok") is False)
    return result["structuredContent"]


def test_find_tools_overview_group_and_query():
    overview = _find({})
    groups = {g["group"]: g for g in overview["groups"]}
    assert {"core", "montage", "audio", "subtitles", "voice_edit"} <= set(groups)
    assert overview["total"] == len(agent_api.mcp_tool_list())
    assert "call_tool" in overview["note"]

    audio = _find({"group": "audio", "limit": 60})
    names = [t["name"] for t in audio["tools"]]
    assert "set_music" in names and "balance_sfx" in names
    assert all(t["listed"] is False for t in audio["tools"] if t["name"] not in mcp_catalog.MCP_CORE_TOOLS)
    assert all(len(t["summary"]) <= mcp_catalog.SUMMARY_LIMIT + 1 for t in audio["tools"])

    music = _find({"query": "музыку"})
    assert "set_music" in [t["name"] for t in music["tools"]][:4]
    camera = _find({"query": "наезд камеры"})
    assert camera["tools"][0]["name"] in ("set_camera", "camera_preset")
    mat = _find({"query": "мат"})
    assert mat["tools"][0]["name"] == "censor_profanity"
    assert "set_format" not in [t["name"] for t in mat["tools"]]  # «мат» — с начала слова, не «формат»

    exact = _find({"query": "set_camera"})
    top = exact["tools"][0]
    assert top["name"] == "set_camera" and top["inputSchema"]["required"][0] == "clip_id"  # мало находок — со схемой
    assert "inputSchema" in _find({"group": "audio", "schemas": True})["tools"][0]
    assert "inputSchema" not in _find({"group": "audio"})["tools"][0]

    bad = _find({"group": "audoi"})
    assert bad["ok"] is False and "audio" in bad["error"]
    assert _find({"query": "zzzqqqxx"})["tools"] == []


def test_find_tools_marks_what_the_client_lists():
    plus = _rpc("tools/call", {"name": "find_tools", "arguments": {"query": "set_camera"}},
                tools_mode="core,set_camera")["result"]["structuredContent"]
    assert plus["tools"][0]["listed"] is True


def test_unlisted_tool_is_callable_directly_and_via_call_tool(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "mcp_tools", "core")
    listed = {t["name"] for t in _http(client, "tools/list")["result"]["tools"]}
    assert "set_camera" not in listed

    # Клиент с закэшированным полным списком зовёт инструмент по имени — работает.
    keys = [{"t": 1, "zoom": 1}, {"t": 1.3, "zoom": 1.2}]
    direct = _http(client, "tools/call", {"name": "set_camera", "arguments": {"clip_id": plan["id"], "keys": keys}})
    assert direct["result"]["isError"] is False, direct
    assert [k["zoom"] for k in store.get_clip_plan(plan["id"])["render_settings"]["camera"]] == [1, 1.2]

    # Клиент, который даёт модели только tools/list (Claude Code), — через call_tool.
    keys = [{"t": 0.5, "zoom": 1}, {"t": 0.8, "zoom": 1.4}]
    via = _http(client, "tools/call", {"name": "call_tool", "arguments": {
        "name": "set_camera", "arguments": {"clip_id": plan["id"], "keys": keys}}})["result"]
    assert via["isError"] is False, via
    assert [k["zoom"] for k in store.get_clip_plan(plan["id"])["render_settings"]["camera"]] == [1, 1.4]
    assert store.count_clip_plan_history(plan["id"]) == 2  # снимок истории на каждую правку — как напрямую
    assert via["structuredContent"]["not_checked"]

    # Аргументы рядом с name (модель не завернула их в arguments) — тоже понятны.
    flat = _http(client, "tools/call", {"name": "call_tool", "arguments": {"name": "get_clip", "clip_id": plan["id"]}})
    assert flat["result"]["structuredContent"]["clip_id"] == plan["id"]

    # Картинка через call_tool — картинка.
    frame = _http(client, "tools/call", {"name": "call_tool", "arguments": {
        "name": "view_frame", "arguments": {"clip_id": plan["id"], "t": 1.0}}})["result"]
    assert frame["content"][0]["type"] == "image"

    nested = _http(client, "tools/call", {"name": "call_tool", "arguments": {"name": "call_tool"}})["result"]
    assert nested["isError"] is True
    unknown = _http(client, "tools/call", {"name": "call_tool", "arguments": {"name": "set_camra"}})["result"]
    assert unknown["isError"] is True and "set_camera" in unknown["content"][0]["text"]
    assert "find_tools" in unknown["content"][0]["text"]
    # Полный список по адресу подключения.
    full = {t["name"] for t in _http(client, "tools/list", url="/mcp?tools=all")["result"]["tools"]}
    assert "set_camera" in full
    header = {t["name"] for t in _http(client, "tools/list", headers={"X-VVF-Tools": "all"})["result"]["tools"]}
    assert header == full


# --------------------------------------------------------------------------- #
# prompts
# --------------------------------------------------------------------------- #


SCENARIO_NAMES = {"scenario-reel-from-stream", "scenario-pre-publish-check", "scenario-meme-from-template",
                  "scenario-mascot-explainer", "scenario-recut-by-owner-comments"}


def test_prompts_list_has_scenarios_and_playbooks():
    prompts = {p["name"]: p for p in _rpc("prompts/list")["result"]["prompts"]}
    assert SCENARIO_NAMES <= set(prompts)
    assert {p["name"] for p in playbooks.list_playbooks()} <= set(prompts)
    assert not SCENARIO_NAMES & {p["name"] for p in playbooks.list_playbooks()}
    check = prompts["scenario-pre-publish-check"]
    assert check["title"] == "Проверить перед выкладкой"
    assert {"name": "clip_id", "description": "id клипа (list_clips)", "required": True} in check["arguments"]
    for name in SCENARIO_NAMES:
        assert prompts[name]["description"] and isinstance(prompts[name]["arguments"], list)


def test_prompts_get_fills_arguments_and_requires_the_required():
    got = _rpc("prompts/get", {"name": "scenario-pre-publish-check", "arguments": {"clip_id": "123"}})["result"]
    text = got["messages"][0]["content"]["text"]
    assert got["messages"][0]["role"] == "user"
    assert "клип 123" in text and "check_render" in text and "gauntlet_log" in text and "call_tool" in text
    assert "{" not in re.sub(r"\{[a-z_, ]+\}", "", text) or "{label" in text  # плейсхолдеры подставлены
    assert "{clip_id}" not in text and "{call}" not in text and "{report}" not in text
    missing = _rpc("prompts/get", {"name": "scenario-pre-publish-check"})
    assert missing["error"]["code"] == -32602 and "clip_id" in missing["error"]["message"]
    reel = _rpc("prompts/get", {"name": "scenario-reel-from-stream"})["result"]  # все аргументы необязательные
    assert "list_stream_answers" in reel["messages"][0]["content"]["text"]
    assert _rpc("prompts/get", {"name": "app-promo"})["result"]["messages"][0]["content"]["text"] \
        == playbooks.get_playbook("app-promo")["text"]


def test_scenarios_name_only_real_tools():
    """Инструмент в сценарии — существующий: опечатка отправила бы агента искать то, чего нет."""
    callable_ = agent_tools.callable_tool_names() | {t["name"] for t in agent_api.mcp_tool_list()} \
        | set(mcp_catalog.META_NAMES)
    for scenario in mcp_prompts.SCENARIOS:
        text = mcp_prompts.render(scenario.name, {a.name: "1" for a in scenario.arguments})["messages"][0]["content"]["text"]
        called = set(re.findall(r"\b([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\(", text))
        assert called, scenario.name
        assert called <= callable_, (scenario.name, sorted(called - callable_))
        # Заглавные имена без скобок тоже: «… — lint_clip», «feed_create_work / feed_add_version».
        words = set(re.findall(r"\b([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\b", text))
        fields = {"source_id", "clip_id", "start_sec", "end_sec", "t_start", "t_end", "at_word", "mascot_id",
                  "video_id", "work_id", "render_clip_id", "narrator_voice", "voice_now", "agent_locked",
                  "human_pinned", "ui_zones", "sub_sync", "wait_sec", "project_id", "not_checked", "not_fixed"}
        assert words - fields <= callable_, (scenario.name, sorted(words - fields - callable_))


# --------------------------------------------------------------------------- #
# not_checked
# --------------------------------------------------------------------------- #


def test_not_checked_rules_name_real_tools():
    assert set(tool_honesty.NOT_CHECKED) <= agent_tools.callable_tool_names()
    for name in ("render_clip", "render_status", "add_layers", "update_layer", "set_music", "auto_mix",
                 "balance_sfx", "auto_sfx", "add_sound_from_url", "preview_scene_frame"):
        assert name in tool_honesty.NOT_CHECKED, name


def test_not_checked_helper_adds_a_field_only():
    out = tool_honesty.apply("add_layers", {}, {"ok": True, "added": [1]}, True)
    assert out["added"] == [1] and out["not_checked"] and all(isinstance(s, str) for s in out["not_checked"])
    own = tool_honesty.apply("add_layers", {}, {"ok": True, "not_checked": ["своё"]}, True)
    assert own["not_checked"] == ["своё"]
    failed = tool_honesty.apply("add_layers", {}, {"ok": False, "error": "x"}, False)
    assert "not_checked" not in failed
    assert "not_checked" not in tool_honesty.apply("get_clip", {}, {"ok": True}, True)
    running = tool_honesty.apply("render_status", {}, {"ok": True, "status": "rendering"}, True)
    assert "not_checked" not in running
    done = tool_honesty.apply("render_status", {}, {"ok": True, "status": "done"}, True)
    assert any("check_render" in s for s in done["not_checked"])
    image = agent_tools.ImageResult(b"x", "image/png", {"t": 1})
    assert tool_honesty.apply("preview_scene_frame", {}, image, True).info["not_checked"]


def test_add_layers_over_mcp_reports_not_checked(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, _store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    layer = {"type": "text", "start": 0.5, "end": 2.5, "y": 0.3, "props": {"text": "ПРИВЕТ", "size": 90}}
    added = _http(client, "tools/call", {"name": "add_layers", "arguments": {"clip_id": plan["id"],
                                                                             "layers": [layer]}})["result"]
    assert added["isError"] is False, added
    body = added["structuredContent"]
    assert any("view_frame" in s for s in body["not_checked"])
    assert any("lint_clip" in s for s in body["not_checked"])
    bad = _http(client, "tools/call", {"name": "add_layers", "arguments": {
        "clip_id": plan["id"], "layers": [{"type": "text", "start": 2, "end": 1}]}})["result"]
    assert bad["isError"] is True and "not_checked" not in bad["structuredContent"]
