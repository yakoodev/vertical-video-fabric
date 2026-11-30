"""🎙 Голосовой монтаж: команда = транзакция (отмена целиком голосом и Ctrl+Z), очередь «Claude по подписке» по MCP,
рамки «открытый клип + библиотека», карточки опасного, общие метки, настройки и хоткеи."""

from __future__ import annotations

import pytest

from app import voice_edit_agent as VA
from app import voice_edit_asr
from app import voice_edit_events as EV
from app import voice_edit_store as VS
from app import voice_edit_tx as TX
from test_api_pipeline import _require_ffmpeg
from test_clip_spec import _setup
from test_editor_agent import ScriptedGemini, _call

HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
TITLE = {"type": "text", "start": 1.0, "end": 2.5, "x": 0.5, "y": 0.3, "props": {"text": "БАМ", "size": 90}}
EMOJI = {"type": "text", "start": 3.0, "end": 4.0, "x": 0.5, "y": 0.6, "props": {"text": "ОГО", "size": 80}}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    EV.clear()
    monkeypatch.setattr(VA, "RUNNERS", {})
    yield
    EV.clear()


def _layers(store, plan_id):
    return (store.get_clip_plan(plan_id)["render_settings"] or {}).get("layers") or []


def _runner(*calls):
    def run(store, tx):
        for name, args in calls:
            tx.run(name, args)
        return "Поставил титры."
    return run


def _rpc(client, name, arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    return client.post("/mcp", json=body, headers=HEADERS).json()["result"]


def test_settings_and_hotkeys_defaults(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, store, *_ = _setup(tmp_path, monkeypatch)
    cfg = client.get("/api/voice-edit/settings").json()
    assert cfg["asr"] == "whisper" and cfg["brain"] == "gemini" and cfg["reply_voice"] == "off"
    assert cfg["claude_key_set"] is False
    saved = client.put("/api/voice-edit/settings", json={"asr": "browser", "brain": "claude_sub",
                                                         "claude_key": "sk-test"}).json()
    assert saved["asr"] == "browser" and saved["brain"] == "claude_sub" and saved["claude_key_set"] is True
    assert "sk-test" not in str(client.get("/api/voice-edit/settings").json())
    assert client.put("/api/voice-edit/settings", json={"brain": "gpt"}).status_code == 400
    keys = client.get("/api/editor/hotkeys").json()
    assert keys["keys"]["voice_ptt"] == "Backquote" and keys["defaults"]["voice_ptt"] == "Backquote"
    assert client.put("/api/editor/hotkeys", json={"keys": {"voice_ptt": "KeyV"}}).json()["keys"]["voice_ptt"] == "KeyV"
    assert client.put("/api/editor/hotkeys", json={"keys": {"voice_ptt": "Ctrl+!"}}).status_code == 400


def test_command_is_one_transaction_undone_by_voice(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    VA.RUNNERS["gemini"] = _runner(("add_layers", {"layers": [TITLE]}), ("add_layers", {"layers": [EMOJI]}),
                                   ("add_marker", {"t": 3.0, "label": "ого"}))
    history_before = store.count_clip_plan_history(plan["id"])
    out = client.post("/api/voice-edit/text", json={"clip_id": plan["id"], "text": "поставь титры",
                                                    "context": {"playhead": 1.2}}).json()
    assert VA.wait(out["command"]["id"], 20)
    command = VS.get_command(store, out["command"]["id"])
    assert command["status"] == "done" and command["reply"] == "Поставил титры."
    assert len(_layers(store, plan["id"])) == 2
    assert store.count_clip_plan_history(plan["id"]) == history_before + 1  # один шаг истории на всю команду
    assert str(plan["id"]) in command["before"]
    assert [m["author"] for m in VS.list_markers(store, plan["id"])] == ["agent"]
    kinds = [e["type"] for e in EV.since(plan["id"], 0)]
    assert "cursor" in kinds and "changed" in kinds and kinds[-1] == "command"
    cursor = [e for e in EV.since(plan["id"], 0) if e["type"] == "cursor"]
    assert cursor[0]["t"] == 1.0  # каретка агента — к началу слоя, который он ставит

    undo = client.post("/api/voice-edit/text", json={"clip_id": plan["id"], "text": "Отмени!"}).json()
    assert undo["command"]["brain"] == "service" and "Отменил" in undo["command"]["reply"]
    assert _layers(store, plan["id"]) == []
    assert VS.list_markers(store, plan["id"]) == []  # метки агента этой команды ушли с ней
    assert VS.get_command(store, command["id"])["status"] == "undone"
    again = client.post("/api/voice-edit/text", json={"clip_id": plan["id"], "text": "отмени"}).json()
    assert "нечего" in again["command"]["reply"]
    # «Отмени» — тот же шаг назад монтажки: Ctrl+Shift+Z возвращает команду, а не Ctrl+Z.
    assert store.count_clip_plan_history(plan["id"]) == history_before
    redo = client.post(f"/api/clip-plans/{plan['id']}/redo").json()
    assert redo["label"].startswith(f"Голос #{command['id']}:")
    assert len(_layers(store, plan["id"])) == 2
    assert VS.get_command(store, command["id"])["status"] == "done"


def test_ctrl_z_reverts_whole_command(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    VA.RUNNERS["gemini"] = _runner(("add_layers", {"layers": [TITLE]}), ("add_layers", {"layers": [EMOJI]}),
                                   ("add_marker", {"t": 1.0, "label": "тут"}))
    VS.add_marker(store, plan["id"], 2.0, "моя", author="user")
    command = VA.submit(store, plan["id"], "два титра", {}, background=False)
    assert len(_layers(store, plan["id"])) == 2
    undo = client.post(f"/api/clip-plans/{plan['id']}/undo").json()
    assert undo["label"].startswith(f"Голос #{command['id']}:")
    assert _layers(store, plan["id"]) == []  # оба слоя одним Ctrl+Z
    assert VS.get_command(store, command["id"])["status"] == "undone"
    assert [m["label"] for m in VS.list_markers(store, plan["id"])] == ["моя"]  # метку юзера не трогаем


def test_scope_guard(tmp_path, monkeypatch):
    _require_ffmpeg()
    _client, store, source, plan, a, b = _setup(tmp_path, monkeypatch)
    other = store.create_clip_plan(source["id"], a["analysis_id"], "Другой", segment_ids=[b["id"]])
    command = VS.create_command(store, plan["id"], "поставь титр", {}, brain="gemini", status="running")
    tx = TX.VoiceTx(store, command)
    assert tx.guard("update_project_brief", {}) is not None  # лор проекта — не голосом
    assert tx.guard("create_clip", {}) is not None
    assert tx.guard("make_compilation", {}) is not None  # глобальный, меняет не этот клип
    assert tx.guard("list_assets", {}) is None and tx.guard("add_image_from_url", {}) is None  # библиотека — можно
    assert tx.guard("add_layers", {"clip_id": plan["id"]}) is None
    assert "не открыт" in tx.guard("add_layers", {"clip_id": other["id"]})
    result, ok = tx.run("add_layers", {"clip_id": other["id"], "layers": [TITLE]})
    assert not ok and _layers(store, other["id"]) == []
    assert "открой клип" in tx.guard("open_clip", {"clip_id": other["id"]})

    opened = VS.create_command(store, plan["id"], f"открой клип {other['id']} и поставь титр", {}, brain="gemini",
                               status="running")
    tx2 = TX.VoiceTx(store, opened)
    _res, ok = tx2.run("open_clip", {"clip_id": other["id"]})
    assert ok and tx2.guard("add_layers", {"clip_id": other["id"]}) is None
    _res, ok = tx2.run("add_layers", {"clip_id": other["id"], "layers": [TITLE]})
    assert ok and len(_layers(store, other["id"])) == 1
    assert str(other["id"]) in VS.get_command(store, opened["id"])["before"]


def test_dangerous_actions_wait_for_the_editor_button(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    VA.RUNNERS["gemini"] = _runner(("render_clip", {}), ("delete_clip", {}))
    command = VA.submit(store, plan["id"], "отрендери и удали клип", {}, background=False)
    pending = VS.pending_confirmations(store, plan["id"])
    assert [c["tool"] for c in pending] == ["render_clip", "delete_clip"]
    assert [c["label"] for c in pending] == ["Запустить рендер", "Удалить клип"]
    assert any(e["type"] == "confirm" for e in EV.since(plan["id"], 0))
    assert store.list_clips_for_plan(plan["id"]) == []  # рендер не запущен

    view = client.get(f"/api/voice-edit/clips/{plan['id']}").json()
    assert len(view["confirmations"]) == 2
    rejected = client.post(f"/api/voice-edit/confirmations/{pending[0]['id']}", json={"approve": False}).json()
    assert rejected["confirmation"]["status"] == "rejected"
    done = client.post(f"/api/voice-edit/confirmations/{pending[1]['id']}", json={"approve": True}).json()
    assert done["ok"] and done["confirmation"]["status"] == "done"
    with pytest.raises(KeyError):
        store.get_clip_plan(plan["id"])
    steps = VS.get_command(store, command["id"])["steps"]
    assert any("Выполнено: Удалить клип" in s["label"] for s in steps)


def test_claude_subscription_queue_over_mcp(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    # Очередь — не в основе короткого tools/list: подключение /mcp?tools=core,voice_edit (или всё — tools=all);
    # с основой зовут по имени / call_tool (ниже — по имени).
    tools = {t["name"] for t in client.post("/mcp?tools=core,voice_edit", json={"jsonrpc": "2.0", "id": 1,
                                                                                "method": "tools/list"},
                                            headers=HEADERS).json()["result"]["tools"]}
    assert {"voice_edit_next", "voice_edit_progress", "voice_edit_done", "get_clip"} <= tools
    assert _rpc(client, "voice_edit_next", {})["structuredContent"]["command"] is None

    queued = client.post("/api/voice-edit/text", json={"clip_id": plan["id"], "text": "титр БАМ на второй метке",
                                                       "brain": "claude_sub", "context": {"playhead": 0.5}}).json()
    assert queued["command"]["status"] == "pending"
    taken = _rpc(client, "voice_edit_next", {"wait_sec": 1})["structuredContent"]["command"]
    assert taken["command_id"] == queued["command"]["id"] and taken["clip_id"] == plan["id"]
    assert taken["playhead"] == 0.5 and "voice_edit_done" in taken["instructions"]
    assert VS.take_next(store, "второй") is None  # одну команду забирает один
    assert VS.get_command(store, taken["command_id"])["status"] == "taken"

    _rpc(client, "voice_edit_progress", {"command_id": taken["command_id"], "text": "ставлю титр", "t": 1.0})
    for layer in (TITLE, EMOJI):
        out = _rpc(client, "add_layers", {"clip_id": plan["id"], "layers": [layer]})
        assert not out["isError"]
    refused = _rpc(client, "render_clip", {"clip_id": plan["id"]})
    assert refused["structuredContent"]["pending_confirmation"] is True  # рендер — кнопкой и при подписке
    done = _rpc(client, "voice_edit_done", {"command_id": taken["command_id"], "reply": "Поставил БАМ."})
    assert done["structuredContent"]["status"] == "done"
    command = VS.get_command(store, taken["command_id"])
    assert command["reply"] == "Поставил БАМ." and str(plan["id"]) in command["before"]
    assert any(s.get("tool") == "add_layers" for s in command["steps"])
    assert len(_layers(store, plan["id"])) == 2
    # Та же отмена: оба слоя одной командой.
    TX.undo_command(store, command["id"])
    assert _layers(store, plan["id"]) == []
    # Команда закрыта — дальше обычные вызовы MCP идут мимо транзакции.
    _rpc(client, "add_layers", {"clip_id": plan["id"], "layers": [TITLE]})
    assert VS.get_command(store, command["id"])["status"] == "undone"


def test_markers_api_and_audio_command(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    m = client.post(f"/api/voice-edit/clips/{plan['id']}/markers", json={"t": 2.5, "label": "мем"}).json()
    assert m["author"] == "user"
    assert client.patch(f"/api/voice-edit/markers/{m['id']}", json={"t": 3}).json()["t"] == 3.0
    assert [x["t"] for x in client.get(f"/api/voice-edit/clips/{plan['id']}").json()["markers"]] == [3.0]
    monkeypatch.setattr(voice_edit_asr, "TRANSCRIBE", lambda path, provider: "поставь титр БАМ")
    VA.RUNNERS["gemini"] = _runner(("add_layers", {"layers": [TITLE]}))
    out = client.post("/api/voice-edit/command", data={"clip_id": str(plan["id"]), "context": '{"playhead": 2}'},
                      files={"audio": ("cmd.webm", b"\x1aE\xdf\xa3fake", "audio/webm")}).json()
    assert out["text"] == "поставь титр БАМ"
    assert VA.wait(out["command"]["id"], 20)
    assert VS.get_command(store, out["command"]["id"])["context"]["playhead"] == 2.0
    assert len(_layers(store, plan["id"])) == 1
    assert client.delete(f"/api/voice-edit/markers/{m['id']}").status_code == 200
    monkeypatch.setattr(voice_edit_asr, "TRANSCRIBE", lambda path, provider: "")
    empty = client.post("/api/voice-edit/command", data={"clip_id": str(plan["id"])},
                        files={"audio": ("cmd.webm", b"x", "audio/webm")}).json()
    assert empty["command"] is None


def test_gemini_brain_runs_tools_through_the_transaction(tmp_path, monkeypatch):
    _require_ffmpeg()
    _client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    VS.add_marker(store, plan["id"], 1.0, "первая")
    VS.add_marker(store, plan["id"], 3.0, "вторая")
    fake = ScriptedGemini([
        [_call("move_cursor", {"t": 3.0, "note": "вторая метка"}, "c1")],
        [_call("add_layers", {"layers": [EMOJI]}, "c2"), _call("update_project_brief", {"text": "x"}, "c3")],
        [{"text": "Поставил «ОГО» на 3.0 с."}],
    ])
    monkeypatch.setattr("app.ai.editor_agent.client_factory", lambda: fake)
    monkeypatch.setattr("app.settings.settings.gemini_api_key", "test")
    command = VA.submit(store, plan["id"], "на второй метке поставь ого", {"playhead": 0.2}, background=False)
    assert command["status"] == "done" and command["reply"] == "Поставил «ОГО» на 3.0 с."
    assert len(_layers(store, plan["id"])) == 1
    from app.settings import settings

    assert fake.requests[0][0] == settings.gemini_voice_model == "gemini-3.1-flash-lite"  # быстрая модель по умолчанию
    first = fake.requests[0][1]
    assert first["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "low"}  # думать мало — отвечать быстро
    names = {d["name"] for d in first["tools"][0]["functionDeclarations"]}
    assert {"move_cursor", "add_marker", "add_layers", "load_tools"} <= names
    assert "update_project_brief" not in names
    text = first["contents"][0]["parts"][0]["text"]
    assert "вторая" in text and '"playhead": 0.2' in text
    refused = [s for s in command["steps"] if s["kind"] == "refused"]
    assert refused and refused[0]["tool"] == "update_project_brief"
    cursors = [e["t"] for e in EV.since(plan["id"], 0) if e["type"] == "cursor"]
    assert cursors[:2] == [3.0, 3.0]


def test_model_and_thinking_settings(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    cfg = client.get("/api/voice-edit/settings").json()
    assert cfg["gemini_thinking"] == "low" and cfg["gemini_model"] == ""
    assert cfg["gemini_model_default"] in cfg["gemini_models"]
    saved = client.put("/api/voice-edit/settings", json={"gemini_model": "gemini-3.8-flash",
                                                         "gemini_thinking": "default"}).json()
    assert saved["gemini_model"] == "gemini-3.8-flash" and saved["gemini_thinking"] == "default"
    assert client.put("/api/voice-edit/settings", json={"gemini_thinking": "max"}).status_code == 400
    fake = ScriptedGemini([[{"text": "Ничего не поменял."}]])
    monkeypatch.setattr("app.ai.editor_agent.client_factory", lambda: fake)
    monkeypatch.setattr("app.settings.settings.gemini_api_key", "test")
    VA.submit(store, plan["id"], "что тут", {}, background=False)
    assert fake.requests[0][0] == "gemini-3.8-flash"
    assert "thinkingConfig" not in fake.requests[0][1]["generationConfig"]  # «как решит модель»


def test_whisper_warm_up_loads_once_and_unloads_after_idle(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, _store, *_ = _setup(tmp_path, monkeypatch)
    from app.subtitles.whisper_local import WhisperSubtitleProvider as W

    loads = []
    monkeypatch.setattr(W, "_load", lambda self, size: loads.append(size) or object())
    monkeypatch.setattr("app.settings.settings.voice_whisper_idle_sec", 0.3)
    monkeypatch.setattr("app.settings.settings.whisper_idle_unload_sec", 0.1)
    W.unload()
    try:
        assert voice_edit_asr.warm_whisper(background=False) == "ready"
        assert voice_edit_asr.whisper_loaded() and len(loads) == 1
        assert client.post("/api/voice-edit/warm").json() == {"asr": "whisper", "whisper": "ready"}  # уже в памяти
        assert len(loads) == 1
        import time

        time.sleep(0.8)
        assert not voice_edit_asr.whisper_loaded()  # простой — модель выгружена
        client.put("/api/voice-edit/settings", json={"asr": "gemini"})
        assert client.post("/api/voice-edit/warm").json()["whisper"] == "off"
        assert len(loads) == 1
    finally:
        W.unload()