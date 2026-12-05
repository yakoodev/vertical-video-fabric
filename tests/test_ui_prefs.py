"""Флаг нового интерфейса (ui_v2) и настройки рабочего пространства редизайна FABRIC 2.0."""

from __future__ import annotations

import pytest

from app import ui_prefs
from app.settings import settings
from test_api_pipeline import _client


@pytest.fixture
def api(tmp_path, monkeypatch):
    return _client(tmp_path, monkeypatch)


def test_defaults_old_ui_and_empty_prefs(api, monkeypatch):
    client, _store = api
    monkeypatch.delenv("UI_V2_DEFAULT", raising=False)
    body = client.get("/api/ui/prefs").json()
    assert body == {"ui_v2": False, "prefs": {}, "updated_at": None}


def test_env_default_turns_new_ui_on_until_owner_switches(api, monkeypatch):
    client, store = api
    monkeypatch.setenv("UI_V2_DEFAULT", "1")
    assert client.get("/api/ui/prefs").json()["ui_v2"] is True
    ui_prefs.set_flag(store, False)
    assert client.get("/api/ui/prefs").json()["ui_v2"] is False


def test_flag_round_trip(api):
    client, _store = api
    assert client.put("/api/ui/flag", json={"ui_v2": True}).json()["ui_v2"] is True
    assert client.get("/api/ui/prefs").json()["ui_v2"] is True
    assert client.put("/api/ui/flag", json={"ui_v2": False}).json()["ui_v2"] is False


def test_prefs_replace_and_keep_flag(api):
    client, _store = api
    client.put("/api/ui/flag", json={"ui_v2": True})
    prefs = {"goal": "streamer", "hidden": ["publications"], "accent": "#FF6A1A", "nested": {"mode": "simple"}}
    saved = client.put("/api/ui/prefs", json={"prefs": prefs}).json()
    assert saved["prefs"] == prefs and saved["ui_v2"] is True and saved["updated_at"]
    replaced = client.put("/api/ui/prefs", json={"prefs": {"goal": "editor"}}).json()
    assert replaced["prefs"] == {"goal": "editor"}


def test_too_big_or_not_object_is_refused(api):
    client, store = api
    big = {"blob": "x" * (ui_prefs.MAX_PREFS_BYTES + 10)}
    response = client.put("/api/ui/prefs", json={"prefs": big})
    assert response.status_code == 400 and "КБ" in response.json()["detail"]
    assert client.put("/api/ui/prefs", json={"prefs": [1, 2]}).status_code == 422
    with pytest.raises(ValueError):
        ui_prefs.save_prefs(store, [1, 2])
    assert client.get("/api/ui/prefs").json()["prefs"] == {}


def test_needs_auth(api, monkeypatch):
    client, _store = api
    monkeypatch.setattr(settings, "auth_enabled", True)
    monkeypatch.setattr(settings, "api_token", "right-token")
    wrong = {"Authorization": "Bearer wrong"}
    assert client.get("/api/ui/prefs", headers=wrong).status_code == 401
    assert client.put("/api/ui/flag", json={"ui_v2": True}, headers=wrong).status_code == 401
    assert client.put("/api/ui/prefs", json={"prefs": {}}, headers=wrong).status_code == 401
