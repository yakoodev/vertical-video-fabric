"""Пресеты монтажа (app/edit_presets.py + app/edit_styles/*.md): файл = JSON-шапка + правила словами; один выбор
ставит образ, субтитры и музыку, suggest_cuts и auto_focus берут из него паузы и пресет кадра, агенты видят правила."""

from __future__ import annotations

import pytest

from app import edit_presets as EP
from app.default_pack import DEFAULT_FFMPEG_PRESETS, DEFAULT_SUBTITLE_PROFILES
from test_api_pipeline import _client, _require_ffmpeg

REQUIRED = {"talk_stream", "podcast", "top_list"}


def test_preset_files_are_valid_and_use_the_starter_pack():
    looks = {p["label"] for p in DEFAULT_FFMPEG_PRESETS}
    subs = {p["label"] for p in DEFAULT_SUBTITLE_PROFILES}
    found = {p["id"] for p in EP.presets()}
    assert REQUIRED <= found
    for p in EP.presets():
        assert EP.check_preset(p) == [], p["id"]
        assert p["render_look"] in looks and p["subtitles"]["profile"] in subs, p["id"]
        assert "Правила:" in EP.rules_text(p) and p["rules"] in EP.rules_text(p)
    assert EP.get_preset("Подкаст")["id"] == "podcast"  # по имени тоже
    with pytest.raises(KeyError):
        EP.get_preset("nope")


def test_parse_and_check_catch_broken_files():
    with pytest.raises(ValueError):
        EP.parse_preset("без шапки")
    with pytest.raises(ValueError):
        EP.parse_preset("---\n{не json}\n---\nправила")
    p = EP.parse_preset('---\r\n{"id": "x", "pauses": {"min_pause": 50}}\r\n---\r\nТекст правил\r\n')
    assert p["rules"] == "Текст правил"
    problems = EP.check_preset(p)
    assert any("min_pause" in s for s in problems) and any("length" in s for s in problems)
    assert EP.normalize_mark({"id": "podcast"}) == {"id": "podcast", "version": EP.get_preset("podcast")["version"]}
    assert EP.normalize_mark({"id": "nope"}) is None and EP.normalize_mark("podcast") is None


@pytest.fixture
def canvas_env(tmp_path, monkeypatch):
    _require_ffmpeg()
    import app.canvas as canvas

    monkeypatch.setattr(canvas, "CANVAS_WIDTH", 108)
    monkeypatch.setattr(canvas, "CANVAS_HEIGHT", 192)
    client, store = _client(tmp_path, monkeypatch)
    from app.default_pack import seed_default_pack

    seed_default_pack(store)
    plan = client.post("/api/canvas-clips", json={"duration": 10, "background": "aurora", "title": "пресет"}).json()
    return client, store, plan["id"]


def test_apply_sets_look_subtitles_music_and_agents_see_rules(canvas_env):
    from app import agent_tools as T

    client, store, clip_id = canvas_env
    ctx = T.ToolContext(store=store, clip_plan_id=clip_id)
    result, ok = T.run_tool(ctx, "apply_edit_preset", {"id": "podcast"})
    assert ok, result
    rs = store.get_clip_plan(clip_id)["render_settings"]
    looks = {p["id"]: p["label"] for p in store.list_ffmpeg_presets()}
    subs = {p["id"]: p["label"] for p in store.list_subtitle_profiles()}
    assert looks[rs["preset_id"]] == "Тёплый" and subs[rs["sub_id"]] == "Классика" and rs["subs_on"] is True
    assert rs["edit_preset"] == {"id": "podcast", "version": 1}
    assert any("трек" in w for w in result["warnings"])  # музыка по пресету, но трека нет — не включаем молча
    assert any("короче 30" in w for w in result["warnings"])  # клип 10 с, подкаст — от 30 с
    assert result["rules"] and "suggest_cuts" in result["next"]
    # get_clip (его читают ИИ-монтажёр и MCP) — пресет с правилами словами.
    clip, ok = T.run_tool(ctx, "get_clip", {})
    assert ok and clip["edit_preset"]["id"] == "podcast" and clip["edit_preset"]["from"] == "clip"
    assert "говорящ" in clip["edit_preset"]["rules"]
    assert "Пресет монтажа «Подкаст»" in EP.block_for_plan(store, clip_id)
    # Повтор — тот же результат; другой пресет — меняет образ и выключает музыку.
    T.run_tool(ctx, "apply_edit_preset", {"id": "podcast"})
    T.run_tool(ctx, "apply_edit_preset", {"id": "talk_stream"})
    rs = store.get_clip_plan(clip_id)["render_settings"]
    assert looks[rs["preset_id"]] == "Чистый 9:16" and subs[rs["sub_id"]] == "TikTok жёлтый"
    assert rs["music_on"] is False and rs["edit_preset"]["id"] == "talk_stream"
    # Автосохранение редактора без поля не стирает пресет.
    settings = {k: v for k, v in rs.items() if k != "edit_preset"}
    resp = client.patch(f"/api/clip-plans/{clip_id}/render-settings", json={"settings": settings})
    assert resp.status_code == 200, resp.text
    assert store.get_clip_plan(clip_id)["render_settings"]["edit_preset"]["id"] == "talk_stream"
    listed, ok = T.run_tool(T.ToolContext(store=store), "list_edit_presets", {})
    assert ok and REQUIRED <= {p["id"] for p in listed["presets"]}
    got, ok = T.run_tool(ctx, "get_edit_preset", {})
    assert ok and got["preset"]["id"] == "talk_stream" and got["rules"]


def test_api_and_project_default(canvas_env):
    from app import projects as P

    client, store, clip_id = canvas_env
    items = client.get("/api/edit-presets").json()
    assert REQUIRED <= {p["id"] for p in items} and all(p["rules"] for p in items)
    assert client.post(f"/api/clip-plans/{clip_id}/apply-edit-preset", json={"preset": "nope"}).status_code == 404
    pid = P.create_project(store, "Подкасты")["id"]
    P.assign_plan_project(store, clip_id, pid)
    resp = client.put(f"/api/projects/{pid}/edit-preset", json={"preset": "top_list"})
    assert resp.status_code == 200 and resp.json()["preset"] == "top_list"
    choice = client.get(f"/api/clip-plans/{clip_id}/edit-preset").json()
    assert choice["own"] is None and choice["project"] == "top_list" and choice["effective"] == "top_list"
    assert EP.plan_focus_preset(store, clip_id) == "balanced"
    resp = client.post(f"/api/clip-plans/{clip_id}/apply-edit-preset", json={"preset": "podcast", "project_default": True})
    assert resp.status_code == 200, resp.text
    assert resp.json()["project_default"] == pid and EP.project_preset(store, pid) == "podcast"
    assert client.put(f"/api/projects/{pid}/edit-preset", json={"preset": None}).json()["preset"] is None


def test_suggest_cuts_follows_preset_pauses(monkeypatch):
    from types import SimpleNamespace

    from app import cut_tools_cuts as C

    seen = {}

    def fake_suggest(store, plan_id, mode, min_pause, keep_pad):
        seen.update(mode=mode, min_pause=min_pause, keep_pad=keep_pad)
        return {"cuts": [], "items": [], "saved_sec": 0}

    monkeypatch.setattr("app.cuts.suggest_for_plan", fake_suggest)
    monkeypatch.setattr(C, "_clock", lambda ctx: SimpleNamespace(clip_duration=10.0))
    monkeypatch.setattr(C, "plain_cuts_to_clip", lambda clock, cuts: cuts)
    monkeypatch.setattr(EP, "plan_preset", lambda store, plan_id: EP.get_preset("top_list"))
    ctx = SimpleNamespace(store=None, plan_id=1)
    out = C.h_suggest_cuts(ctx, {})
    assert seen == {"mode": "both", "min_pause": 0.3, "keep_pad": 0.08} and out["edit_preset"] == "top_list"
    C.h_suggest_cuts(ctx, {"min_pause": 1.2})  # свои аргументы главнее пресета
    assert seen["min_pause"] == 1.2 and seen["keep_pad"] == 0.12
