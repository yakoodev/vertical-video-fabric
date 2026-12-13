"""Правила MCP для агента (filmcraft docs/agents.md): пакет правок command_batch, строгие аргументы, ход и отмена
рендера, журнал вызовов клипа с повтором (app/command_batch.py, app/tool_args.py, app/render_jobs.py,
app/agent_repro.py)."""

from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path

import pytest

from app import agent_repro, agent_tools, modules, render_jobs
from test_api_pipeline import _require_ffmpeg
from test_clip_spec import _setup

HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
ROOT = Path(__file__).resolve().parent.parent


def _call(client, name, arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    return client.post("/mcp", json=body, headers=HEADERS).json()["result"]


def _text(at: float, text: str) -> dict:
    return {"type": "text", "start": at, "end": at + 1.5, "y": 0.3, "props": {"text": text, "size": 90}}


def _layers(store, plan_id) -> list[dict]:
    return (store.get_clip_plan(plan_id)["render_settings"] or {}).get("layers") or []


@pytest.fixture(autouse=True)
def _clean():
    render_jobs.reset()
    modules.invalidate()
    yield
    render_jobs.reset()


# ---------------------------------------------------------------- command_batch


def test_command_batch_is_registered_core_and_mutating():
    tool = agent_tools.registry()["command_batch"]
    assert tool.mutating and tool.scope == "clip"
    assert {"command_batch", "render_cancel"} <= modules.CORE_TOOLS


def test_command_batch_applies_all_with_one_undo_step(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, store, _source, plan, *_ = _setup(tmp_path, monkeypatch)
    res = _call(client, "command_batch", {"clip_id": plan["id"], "commands": [
        {"name": "add_layers", "arguments": {"layers": [{**_text(0.5, "ОДИН"), "id": "t1"}]}},
        {"name": "add_layers", "arguments": {"layers": [{**_text(2.0, "ДВА"), "id": "t2"}]}},
        {"name": "update_layer", "arguments": {"id": "t1", "patch": {"props": {"text": "ПЕРВЫЙ"}}}},
    ]})
    assert res["isError"] is False, res
    data = res["structuredContent"]
    assert data["ok"] and data["applied"] == 3 and [r["ok"] for r in data["results"]] == [True, True, True]
    texts = sorted(l["props"]["text"] for l in _layers(store, plan["id"]))
    assert texts == ["ДВА", "ПЕРВЫЙ"]
    assert store.count_clip_plan_history(plan["id"]) == 1  # одна отмена на весь пакет
    # Ctrl+Z — клип как до пакета
    client.post(f"/api/clip-plans/{plan['id']}/undo").raise_for_status()
    assert _layers(store, plan["id"]) == []


def test_command_batch_rolls_back_when_a_command_fails(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, store, _source, plan, *_ = _setup(tmp_path, monkeypatch)
    _call(client, "add_layers", {"clip_id": plan["id"], "layers": [{**_text(0.2, "БЫЛО"), "id": "keep"}]})
    before = _layers(store, plan["id"])
    history = store.count_clip_plan_history(plan["id"])
    res = _call(client, "command_batch", {"clip_id": plan["id"], "commands": [
        {"name": "add_layers", "arguments": {"layers": [_text(1.0, "НОВЫЙ")]}},
        {"name": "update_layer", "arguments": {"id": "keep", "patch": {"props": {"text": "ИЗМЕНЁН"}}}},
        {"name": "add_layers", "arguments": {"layers": [{"type": "text", "start": 3, "end": 1}]}},  # конец раньше начала
    ]})
    data = res["structuredContent"]
    assert res["isError"] is True and data["rolled_back"] is True and data["failed_index"] == 2
    assert "откатан" in data["error"]
    assert _layers(store, plan["id"]) == before
    assert store.count_clip_plan_history(plan["id"]) == history  # снимок пакета не остался в истории


def test_command_batch_non_atomic_keeps_successes(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, store, _source, plan, *_ = _setup(tmp_path, monkeypatch)
    res = _call(client, "command_batch", {"clip_id": plan["id"], "atomic": False, "commands": [
        {"name": "add_layers", "arguments": {"layers": [{"type": "text", "start": 3, "end": 1}]}},
        {"name": "add_layers", "arguments": {"layers": [_text(1.0, "ОСТАЛСЯ")]}},
    ]})
    data = res["structuredContent"]
    assert data["ok"] is False and data["applied"] == 1 and data["failed"] == [0]
    assert [l["props"]["text"] for l in _layers(store, plan["id"])] == ["ОСТАЛСЯ"]


@pytest.mark.parametrize("command, needle", [
    ({"name": "add_layers", "arguments": {"layerz": []}}, "неизвестный аргумент layerz"),
    ({"name": "add_layerz", "arguments": {}}, "нет инструмента add_layerz"),
    ({"name": "render_clip", "arguments": {}}, "в пакете нельзя"),
    ({"name": "list_projects", "arguments": {}}, "не правка клипа"),
    ({"name": "add_layers", "args": {}}, "неизвестные поля args"),
])
def test_command_batch_checks_everything_before_first_edit(tmp_path, monkeypatch, command, needle):
    _require_ffmpeg()
    client, store, _source, plan, *_ = _setup(tmp_path, monkeypatch)
    res = _call(client, "command_batch", {"clip_id": plan["id"], "commands": [
        {"name": "add_layers", "arguments": {"layers": [_text(1.0, "НЕ ДОЛЖЕН")]}}, command]})
    data = res["structuredContent"]
    assert res["isError"] is True and data["applied"] == 0 and data["code"] == -32602
    assert any(needle in p for p in data["problems"]), data["problems"]
    assert _layers(store, plan["id"]) == [] and store.count_clip_plan_history(plan["id"]) == 0


# ---------------------------------------------------------------- строгие аргументы


def test_unknown_argument_is_refused_with_valid_names(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, _store, _source, plan, *_ = _setup(tmp_path, monkeypatch)
    bad = _call(client, "get_clip", {"clip_id": plan["id"], "verbose": True})
    data = bad["structuredContent"]
    assert bad["isError"] is True and data["code"] == -32602 and data["unknown"] == ["verbose"]
    # вне реестра — те же правила: find_tools, указатели монтажки, голосовой монтаж
    found = _call(client, "find_tools", {"query": "музыка", "qeury": "x"})
    assert found["isError"] is True and "неизвестный аргумент qeury" in found["structuredContent"]["error"]
    assert "Ожидаются" in found["structuredContent"]["error"] and "query" in found["structuredContent"]["expected"]
    pointers = _call(client, "editor_pointers", {"clip": 5})
    assert pointers["isError"] is True and pointers["structuredContent"]["code"] == -32602
    voice = _call(client, "voice_edit_done", {"command_id": 1, "answer": "да"})
    assert voice["isError"] is True and "неизвестный аргумент answer" in voice["structuredContent"]["error"]
    # call_tool: и arguments, и рядом лишнее — отказ, а не молчаливая потеря
    both = _call(client, "call_tool", {"name": "get_clip", "arguments": {"clip_id": plan["id"]}, "t": 1})
    assert both["isError"] is True and both["structuredContent"]["unknown"] == ["t"]
    # прежнее удобство осталось: аргументы рядом с name без arguments
    loose = _call(client, "call_tool", {"name": "get_clip", "clip_id": plan["id"]})
    assert loose["isError"] is False


# ---------------------------------------------------------------- журнал вызовов


def test_repro_log_records_model_edits_and_replays_them(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, store, source, plan, *_ = _setup(tmp_path, monkeypatch)
    _call(client, "add_layers", {"clip_id": plan["id"], "layers": [{**_text(0.5, "ХУК"), "id": "h"}]})
    _call(client, "get_clip", {"clip_id": plan["id"]})
    _call(client, "command_batch", {"clip_id": plan["id"], "commands": [
        {"name": "update_layer", "arguments": {"id": "h", "patch": {"props": {"text": "НОВЫЙ ХУК"}}}}]})
    _call(client, "update_layer", {"clip_id": plan["id"], "id": "nope", "patch": {"props": {"text": "x"}}})  # ошибка тоже в журнале
    text = client.get(f"/api/clip-plans/{plan['id']}/agent-calls").raise_for_status().text
    rows = agent_repro.parse_jsonl(text)
    assert [r["tool"] for r in rows] == ["add_layers", "get_clip", "command_batch", "update_layer"]  # без команд пакета
    assert all(r["source"] == "mcp" and "clip_id" not in r["args"] for r in rows)
    assert [r["mutating"] for r in rows] == [True, False, True, True] and rows[3]["ok"] is False

    analysis = store.create_ai_analysis(source["id"], "mock", status="succeeded")
    seg = store.create_ai_segment(analysis["id"], {"start_sec": 0, "end_sec": 5, "title": "A"})
    copy = store.create_clip_plan(source["id"], analysis["id"], "Копия", segment_ids=[seg["id"]])
    played = agent_repro.replay(store, copy["id"], rows)
    assert played["played"] == 3 and played["skipped"] == 1 and played["mismatches"] == []
    assert [l["props"]["text"] for l in _layers(store, copy["id"])] == ["НОВЫЙ ХУК"]
    assert store.count_clip_plan_history(copy["id"]) == 1  # одна отмена на весь повтор
    assert len(agent_repro.read_log(copy["id"])) == 0  # повтор не пишет сам себя


def test_repro_log_caps_size_and_skips_huge_args(tmp_path, monkeypatch):
    from app.settings import settings

    monkeypatch.setattr(settings, "runtime_dir", tmp_path)
    monkeypatch.setattr(agent_repro, "MAX_BYTES", 4000)
    for i in range(60):
        agent_repro.log_call(7, "add_layers", {"i": i, "pad": "x" * 50}, True, mutating=True)
    rows = agent_repro.read_log(7)
    assert agent_repro.log_path(7).stat().st_size <= 4000 + 200 and rows[-1]["args"]["i"] == 59
    agent_repro.log_call(7, "add_layers", {"blob": "y" * (agent_repro.MAX_LINE + 10)}, True, mutating=True)
    assert agent_repro.read_log(7)[-1]["truncated"] is True
    with agent_repro.silent():
        agent_repro.log_call(7, "add_layers", {"i": "тихо"}, True)
    assert agent_repro.read_log(7)[-1].get("truncated") is True


def test_replay_cli_plans_only_edits(tmp_path):
    spec = importlib.util.spec_from_file_location("agent_replay_cli", ROOT / "tools" / "agent_replay.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)  # type: ignore[union-attr]
    path = tmp_path / "calls.jsonl"
    rows = [{"tool": "get_clip", "args": {}, "ok": True, "mutating": False},
            {"tool": "add_layers", "args": {"layers": []}, "ok": True, "mutating": True},
            {"tool": "add_layers", "args": {}, "ok": True, "mutating": True, "truncated": True},
            {"tool": "set_camera", "args": {}, "ok": False, "mutating": True}]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows) + "битая строка\n", encoding="utf-8")
    loaded = cli.load(str(path))
    assert len(loaded) == 4
    assert [i for i, _ in cli.plan(loaded)] == [1, 3]
    assert [i for i, _ in cli.plan(loaded, everything=True, until=1)] == [0, 1]


# ---------------------------------------------------------------- ход и отмена рендера


def _slow(script: str) -> list[str]:
    return [sys.executable, "-c", script]


def test_render_progress_eta_and_cancel(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, _store, _source, plan, *_ = _setup(tmp_path, monkeypatch)
    from app.render_exec import _run_compositor

    def fake(_st, _clip_id):
        _run_compositor(_slow("import sys,time\nfor i in range(1,4):\n print(f'progress {i}/10', file=sys.stderr, "
                              "flush=True)\n time.sleep(0.05)\ntime.sleep(60)"), timeout=120)
        return {"id": 1, "status": "succeeded"}

    monkeypatch.setattr(render_jobs, "render_fn", fake)
    render_jobs._durations.append(100.0)  # прошлый рендер шёл 100 с — есть оценка
    job = _call(client, "render_clip", {"clip_id": plan["id"]})["structuredContent"]
    status = {}
    for _ in range(50):
        status = _call(client, "render_status", {"render_id": job["render_id"]})["structuredContent"]
        if status.get("stage_progress") == 0.3:
            break
        time.sleep(0.1)
    assert status["stage_progress"] == 0.3 and status["stage"].startswith("моушн-слои 3/10"), status
    assert status["eta_seconds"] is not None and status["eta_seconds"] <= 100 and "медиана" in status["eta_basis"]
    assert "render_cancel" in status["note"]
    started = time.monotonic()
    cancelled = _call(client, "render_cancel", {"render_id": job["render_id"]})
    assert cancelled["isError"] is False and cancelled["structuredContent"]["cancel_requested"] is True
    final = _call(client, "render_status", {"render_id": job["render_id"], "wait_sec": 15})["structuredContent"]
    assert final["status"] == "cancelled" and final["ok"] is True and "отменён" in final["note"]
    assert time.monotonic() - started < 12  # дочерний процесс (60 с сна) остановлен, а не дождан
    again = _call(client, "render_cancel", {"render_id": job["render_id"]})["structuredContent"]
    assert "уже закончено" in again["note"]
    assert _call(client, "render_cancel", {"render_id": "rnope"})["isError"] is True


def test_runner_keeps_ffmpeg_errors_and_counts_steps(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, _store, _source, plan, *_ = _setup(tmp_path, monkeypatch)
    from app.render_exec import _run_ffmpeg

    def fake(_st, _clip_id):
        _run_ffmpeg(_slow("pass"), timeout=30)
        _run_ffmpeg(_slow("import sys; sys.stderr.write('Invalid data found'); sys.exit(1)"), timeout=30)
        return {"id": 1, "status": "succeeded"}

    monkeypatch.setattr(render_jobs, "render_fn", fake)
    job = _call(client, "render_clip", {"clip_id": plan["id"]})["structuredContent"]
    final = _call(client, "render_status", {"render_id": job["render_id"], "wait_sec": 15})["structuredContent"]
    assert final["status"] == "failed" and "Invalid data found" in final["error"]
    assert render_jobs.get(job["render_id"])["steps_done"] == 2
