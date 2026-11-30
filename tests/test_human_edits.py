"""Правки человека отдельно от агента и замки для агентов (app/human_edits.py, docs/specs/human-overrides.md)."""

from __future__ import annotations

import pytest

from app import human_edits as H
from app.agent_tools import ToolContext, run_tool
from app.clip_history import snapshot, undo
from app.clip_settings import normalize_render_settings
from test_api_pipeline import _require_ffmpeg
from test_clip_spec import _setup

AGENT_HEADERS = {"Authorization": "Bearer whatever"}

TITLE = {"id": "hook", "type": "text", "name": "Хук", "start": 0.0, "end": 2.0, "x": 0.5, "y": 0.25,
         "props": {"text": "ОН ЭТО СДЕЛАЛ", "size": 96, "color": "#FFFFFF"}}
STAR = {"id": "star", "type": "shape", "start": 3, "end": 4.5, "x": 0.7, "y": 0.35, "track": 1,
        "props": {"kind": "star", "w": 200, "h": 200, "fill": "#FFD600"}}


def _render(layers, **extra) -> dict:
    return normalize_render_settings({"layers": layers, **extra})


def _layer(render: dict, layer_id: str) -> dict:
    return next(l for l in render["layers"] if l["id"] == layer_id)


def _patched(render: dict, layer_id: str, **patch) -> dict:
    layers = []
    for layer in render["layers"]:
        if layer["id"] == layer_id:
            layer = {**layer, **{k: v for k, v in patch.items() if k != "props"}}
            if "props" in patch:
                layer["props"] = {**layer["props"], **patch["props"]}
        layers.append(layer)
    return normalize_render_settings({**render, "layers": layers})


# --------------------------------------------------------------------------- чистая логика


def test_clip_without_marks_normalizes_exactly_as_before():
    render = _render([TITLE])
    assert "overrides" not in render and "locks" not in render
    # Закрепления и замки исчезнувших слоёв и чужие ключи дорожек выкидываются.
    render = _render([TITLE], overrides={"hook": ["props.text", "id"], "gone": ["x"]},
                     locks={"layers": ["gone"], "tracks": ["g1", "bogus", "camera"]})
    assert render["overrides"] == {"hook": ["props.text"]}
    assert render["locks"] == {"tracks": ["camera", "g1"]}


def test_human_write_records_changed_paths():
    stored = _render([TITLE, STAR])
    incoming = _patched(stored, "hook", props={"text": "ВАУ", "color": "#FF0000"}, x=0.4)
    with H.acting_as(H.HUMAN):
        out = H.guard_render_write(stored, incoming)
    assert out["overrides"] == {"hook": ["props.color", "props.text", "x"]}
    # Агент или сервис — правкой человека не считаются.
    assert "overrides" not in H.guard_render_write(stored, incoming)


def test_agent_write_keeps_human_values_and_changes_the_rest():
    stored = _render([TITLE, STAR], overrides={"hook": ["props.text", "x"]})
    incoming = _patched(stored, "hook", props={"text": "АГЕНТ", "size": 120}, x=0.1, y=0.6)
    with H.collect_notes() as notes, H.acting_as(H.AGENT):
        out = H.guard_render_write(stored, incoming)
    hook = _layer(out, "hook")
    assert hook["props"]["text"] == "ОН ЭТО СДЕЛАЛ" and hook["x"] == 0.5  # закреплено человеком
    assert hook["props"]["size"] == 120 and hook["y"] == 0.6  # остальное — как сказал агент
    assert out["overrides"] == {"hook": ["props.text", "x"]}
    assert notes and "оставлено как у человека" in notes[0] and "текст" in notes[0]


def test_agent_cannot_rewrite_or_drop_marks():
    stored = _render([TITLE], overrides={"hook": ["x"]}, locks={"tracks": ["camera"]})
    incoming = {**stored, "overrides": {}, "locks": {}}
    incoming["layers"] = [{**stored["layers"][0], "locked": True}]
    with H.acting_as(H.AGENT):
        out = H.guard_render_write(stored, normalize_render_settings(incoming))
    assert out["overrides"] == {"hook": ["x"]} and out["locks"] == {"tracks": ["camera"]}
    assert _layer(out, "hook")["locked"] is False  # «🔒 на кадре» меняет только человек


def test_timing_pins_yield_to_cuts_in_same_write():
    stored = _render([TITLE], overrides={"hook": ["start", "end"]})
    incoming = normalize_render_settings({**_patched(stored, "hook", start=0.5, end=2.5),
                                          "cuts": [{"start": 0.2, "end": 0.7}]})
    with H.acting_as(H.AGENT):
        out = H.guard_render_write(stored, incoming)
    assert _layer(out, "hook")["start"] == 0.5  # время едет за вырезом
    with H.acting_as(H.AGENT):
        out = H.guard_render_write(stored, _patched(stored, "hook", start=0.5, end=2.5))
    assert (_layer(out, "hook")["start"], _layer(out, "hook")["end"]) == (0.0, 2.0)


@pytest.mark.parametrize("change", ["edit", "delete", "move"])
def test_locked_layer_refuses_agent(change):
    stored = _render([TITLE, STAR], locks={"layers": ["hook"]})
    if change == "edit":
        incoming = _patched(stored, "hook", props={"text": "НЕТ"})
    elif change == "delete":
        incoming = normalize_render_settings({**stored, "layers": [_layer(stored, "star")]})
    else:
        incoming = _patched(stored, "hook", track=3)
    with H.acting_as(H.AGENT), pytest.raises(H.AgentLockError) as err:
        H.guard_render_write(stored, incoming)
    assert "hook" in err.value.problems[0] and "заперт" in err.value.problems[0]
    # Человек правит запертое как обычно.
    with H.acting_as(H.HUMAN):
        H.guard_render_write(stored, incoming)


def test_locked_tracks_refuse_agent():
    stored = _render([TITLE, STAR], locks={"tracks": ["g1", "camera"]})
    # Слой на запертой дорожке «Графика 2» — заперт.
    with H.acting_as(H.AGENT), pytest.raises(H.AgentLockError):
        H.guard_render_write(stored, _patched(stored, "star", x=0.2))
    # Новый слой на запертую дорожку — нельзя, на свободную — можно.
    new = {"id": "new", "type": "emoji", "start": 1, "end": 2, "track": 1, "props": {"char": "🔥"}}
    with H.acting_as(H.AGENT), pytest.raises(H.AgentLockError) as err:
        H.guard_render_write(stored, normalize_render_settings({**stored, "layers": [*stored["layers"], new]}))
    assert "Графика 2" in err.value.problems[0]
    with H.acting_as(H.AGENT):
        H.guard_render_write(stored, normalize_render_settings({**stored, "layers": [*stored["layers"], {**new, "track": 2}]}))
    # Камера заперта.
    with H.acting_as(H.AGENT), pytest.raises(H.AgentLockError) as err:
        H.guard_render_write(stored, normalize_render_settings({**stored, "camera": [{"t": 1, "zoom": 1.5}]}))
    assert "Камера" in err.value.problems[0]
    # Свободный слой — сколько угодно.
    with H.acting_as(H.AGENT):
        out = H.guard_render_write(stored, _patched(stored, "hook", x=0.2))
    assert _layer(out, "hook")["x"] == 0.2


def test_agent_cannot_delete_pinned_layer_but_soft_rebuild_keeps_it():
    stored = _render([TITLE, STAR], overrides={"hook": ["props.text"]}, locks={"tracks": ["g1"]})
    rebuilt = normalize_render_settings({**stored, "layers": [
        {**TITLE, "id": "other", "props": {"text": "НОВЫЙ ХУК"}},
        {"id": "new", "type": "emoji", "start": 1, "end": 2, "track": 1, "props": {"char": "🔥"}},
    ]})
    with H.acting_as(H.AGENT), pytest.raises(H.AgentLockError) as err:
        H.guard_render_write(stored, rebuilt)
    assert any("правил человек" in p for p in err.value.problems)
    with H.collect_notes() as notes, H.acting_as(H.AGENT, soft=True):
        out = H.guard_render_write(stored, rebuilt)
    assert [l["id"] for l in out["layers"]] == ["hook", "star", "other"]
    assert _layer(out, "hook")["props"]["text"] == "ОН ЭТО СДЕЛАЛ"
    assert any("не добавлен" in n for n in notes)


def test_agent_view_lists_pins_and_locks():
    render = _render([TITLE, STAR], overrides={"hook": ["props.text"]}, locks={"tracks": ["g1"]})
    view = H.agent_view(render)
    assert view["pinned"]["hook"]["what"] == "текст"
    assert view["locked_layers"] == ["star"] and view["locked_tracks"][0]["title"] == "Графика 2"
    annotated = {l["id"]: l for l in H.annotate_layers(render, render["layers"])}
    assert annotated["hook"]["human_pinned"] == ["props.text"] and annotated["star"]["agent_locked"] is True
    assert H.agent_view(_render([TITLE])) is None


# --------------------------------------------------------------------------- через сервис


def _ctx(store, plan_id):
    return ToolContext(store=store, clip_plan_id=plan_id, on_first_change=lambda: snapshot(store, plan_id, "ИИ: тест"))


def _settings(client, plan_id) -> dict:
    return client.get(f"/api/clip-plans/{plan_id}/spec").raise_for_status().json()["render"]


def _human_save(client, plan_id, render):
    panel = {k: v for k, v in render.items() if k not in ("overrides", "locks")}  # панель их не шлёт
    return client.patch(f"/api/clip-plans/{plan_id}/render-settings", json={"settings": panel})


def test_human_edit_survives_agent_tools_and_undo(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    pid = plan["id"]
    out, ok = run_tool(_ctx(store, pid), "add_layers", {"layers": [TITLE]}, validate=True)
    assert ok, out
    render = _settings(client, pid)
    assert "overrides" not in render  # слой агента — не правка человека

    # Владелец поправил текст в инспекторе.
    hook = {**_layer(render, "hook"), "props": {**_layer(render, "hook")["props"], "text": "МОЙ ТЕКСТ"}}
    _human_save(client, pid, {**render, "layers": [hook]}).raise_for_status()
    render = _settings(client, pid)
    assert render["overrides"] == {"hook": ["props.text"]}
    state, _ok = run_tool(_ctx(store, pid), "get_clip", {})
    assert state["human"]["pinned"]["hook"]["paths"] == ["props.text"]

    # Агент переписывает слой: текст остаётся человеческим, остальное — его.
    out, ok = run_tool(_ctx(store, pid), "update_layer",
                       {"id": "hook", "patch": {"props": {"text": "ТЕКСТ АГЕНТА", "size": 120}}}, validate=True)
    assert ok, out
    assert out["layer"]["props"]["text"] == "МОЙ ТЕКСТ" and out["layer"]["props"]["size"] == 120
    assert out["human_kept"] and "текст" in out["human_kept"][0]
    # Удалить слой с правками человека агенту нельзя.
    out, ok = run_tool(_ctx(store, pid), "remove_layers", {"ids": ["hook"]}, validate=True)
    assert not ok and out["locked"] and "правил человек" in out["problems"][0]

    # Снять закрепление — агент снова может менять текст.
    client.post(f"/api/clip-plans/{pid}/agent-guard/unpin", json={"layer_id": "hook"}).raise_for_status()
    out, ok = run_tool(_ctx(store, pid), "update_layer", {"id": "hook", "patch": {"props": {"text": "ТЕПЕРЬ МОЖНО"}}},
                       validate=True)
    assert ok and out["layer"]["props"]["text"] == "ТЕПЕРЬ МОЖНО" and "human_kept" not in out

    # Шаг назад: снятое закрепление остаётся снятым (это не правка монтажа)…
    undo(store, pid)
    render = _settings(client, pid)
    assert _layer(render, "hook")["props"]["text"] == "МОЙ ТЕКСТ" and "overrides" not in render
    # …а шаг до снятия возвращает закрепление вместе со значением.
    undo(store, pid)
    render = _settings(client, pid)
    assert _layer(render, "hook")["props"]["text"] == "МОЙ ТЕКСТ" and render["overrides"] == {"hook": ["props.text"]}


def test_lock_blocks_agents_everywhere_but_not_the_owner(tmp_path, monkeypatch):
    _require_ffmpeg()
    client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    pid = plan["id"]
    run_tool(_ctx(store, pid), "add_layers", {"layers": [TITLE, STAR]}, validate=True)
    lock = client.post(f"/api/clip-plans/{pid}/agent-guard/lock", json={"layer_id": "hook"}).raise_for_status().json()
    assert lock["locks"]["layers"] == ["hook"]
    client.post(f"/api/clip-plans/{pid}/agent-guard/lock", json={"track": "camera"}).raise_for_status()
    # Агент по токену замки не ставит и не снимает.
    assert client.post(f"/api/clip-plans/{pid}/agent-guard/lock", json={"layer_id": "hook", "locked": False},
                       headers=AGENT_HEADERS).status_code == 403

    for name, args in (("update_layer", {"id": "hook", "patch": {"x": 0.1}}), ("remove_layers", {"ids": ["hook"]}),
                       ("set_camera", {"keys": [{"t": 1, "zoom": 1.4}]})):
        out, ok = run_tool(_ctx(store, pid), name, args, validate=True)
        assert not ok and out.get("locked"), (name, out)
    out, ok = run_tool(_ctx(store, pid), "update_layer", {"id": "star", "patch": {"x": 0.2}}, validate=True)
    assert ok, out

    # Внешний агент файлом клипа — отказ до записи; владелец тем же файлом — можно.
    spec = client.get(f"/api/clip-plans/{pid}/spec").json()
    spec["render"]["layers"] = [l for l in spec["render"]["layers"] if l["id"] != "hook"]
    res = client.put(f"/api/clip-plans/{pid}/spec", json=spec, headers=AGENT_HEADERS)
    assert res.status_code == 422 and any("заперт" in p for p in res.json()["detail"]["problems"])
    res = client.patch(f"/api/clip-plans/{pid}/render-settings", json={"settings": spec["render"]}, headers=AGENT_HEADERS)
    assert res.status_code == 423
    assert any(l["id"] == "hook" for l in _settings(client, pid)["layers"])
    client.put(f"/api/clip-plans/{pid}/spec", json=spec).raise_for_status()
    render = _settings(client, pid)
    assert [l["id"] for l in render["layers"]] == ["star"] and render["locks"] == {"tracks": ["camera"]}

    # Шаг назад замок не снимает.
    undo(store, pid)
    assert _settings(client, pid)["locks"] == {"layers": ["hook"], "tracks": ["camera"]}
