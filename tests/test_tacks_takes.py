"""Метки агента на таймлайне (app/tacks.py) и дубли слоёв/кусков (app/takes.py).

Метки: держатся за слой или кусок, едут за ним, «устарели» после правки содержимого, ветка ответов, кнопки-ответы,
агент видит ответы (awaiting agent); HTTP и MCP. Дубли: нормализация, add_takes/select_take меняют живой слой местами с
вариантом, Ctrl+Z возвращает, панель «Изменения ИИ» видит смену варианта и откатывает её вместе со слоем, автосохранение
монтажки дубли не стирает, кусок переключается таймкодами."""

from __future__ import annotations

import pytest

from app import agent_tools, ai_changes
from app import editor_pointers as EP
from app import tacks as TC
from app import takes as TK
from app import voice_edit_events as EV
from app.clip_history import snapshot
from test_agent_chat import _plan, env  # noqa: F401 - фикстура env

HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
LAYERS = [
    {"id": "hook", "type": "text", "start": 1, "end": 4, "x": 0.5, "y": 0.2, "props": {"text": "СМОТРИ"}},
    {"id": "meme", "type": "text", "start": 6, "end": 8, "x": 0.5, "y": 0.6, "props": {"text": "КОТ"}},
]


@pytest.fixture(autouse=True)
def _clean():
    EV.clear()
    EP.clear()
    yield
    EV.clear()
    EP.clear()


def _setup(store, source):
    plan = _plan(store, source["id"])  # один кусок 10–25 с исходника → 15 с клипа
    store.set_clip_plan_render_settings(plan["id"], {"layers": LAYERS})
    return plan


def _render(store, plan_id) -> dict:
    return store.get_clip_plan(plan_id, include_segments=False)["render_settings"]


def _layer(store, plan_id, lid) -> dict:
    return next(l for l in _render(store, plan_id)["layers"] if l["id"] == lid)


def _ctx(store, plan_id, origin="mcp"):
    return agent_tools.ToolContext(store=store, clip_plan_id=plan_id,
                                   on_first_change=lambda: snapshot(store, plan_id, "агент", origin=origin))


def _mcp(client, name, arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    return client.post("/mcp", json=body, headers=HEADERS).json()["result"]


# ------------------------------------------------------------------ метки


def test_tack_follows_layer_and_goes_stale(env):  # noqa: F811
    _c, store, source, _pid = env
    plan = _setup(store, source)
    tack = TC.create(store, plan["id"], {"text": "Держать дольше?", "t0": 2, "t1": 3, "layer_id": "hook",
                                         "choices": ["Да", "Нет", ""]})
    assert tack["kind"] == "question" and tack["anchor"] == {"type": "layer", "id": "hook"}
    assert [c["label"] for c in tack["choices"]] == ["Да", "Нет"] and tack["awaiting"] == "owner"
    assert (tack["t0"], tack["t1"], tack["stale"]) == (2, 3, False)
    # Слой сдвинули на 2 с — метка едет за ним и не устаревает.
    layers = [{**l, "start": l["start"] + 2, "end": l["end"] + 2} if l["id"] == "hook" else l for l in LAYERS]
    store.set_clip_plan_render_settings(plan["id"], {"layers": layers})
    moved = TC.get(store, tack["id"])
    assert (moved["t0"], moved["t1"], moved["stale"]) == (4, 5, False)
    # Поменяли текст слоя — метка «устарела».
    layers = [{**l, "props": {"text": "ГЛЯДИ"}} if l["id"] == "hook" else l for l in layers]
    store.set_clip_plan_render_settings(plan["id"], {"layers": layers})
    stale = TC.get(store, tack["id"])
    assert stale["stale"] and stale["stale_why"] == "слой поправили" and not stale["lost"]
    # Перепривязка к нынешнему содержимому снимает «устарела».
    fresh = TC.reply(store, plan["id"], tack["id"], TC.AGENT, reanchor=True)
    assert not fresh["stale"] and fresh["t0"] == 4
    # Слой удалили — метка потеряла опору.
    store.set_clip_plan_render_settings(plan["id"], {"layers": [l for l in layers if l["id"] != "hook"]})
    lost = TC.get(store, tack["id"])
    assert lost["lost"] and lost["stale"] and "больше нет" in lost["stale_why"]


def test_tack_on_piece_and_cuts(env):  # noqa: F811
    _c, store, source, _pid = env
    plan = _setup(store, source)
    tack = TC.create(store, plan["id"], {"text": "Тут резать паузу?", "t0": 5, "t1": 6, "kind": "question"})
    assert tack["anchor"]["type"] == "piece" and not tack["stale"]
    # Вырез лёг на отрезок метки — устарела.
    render = _render(store, plan["id"])
    store.set_clip_plan_render_settings(plan["id"], {**render, "cuts": [{"start": 5.2, "end": 5.8}]})
    assert TC.get(store, tack["id"])["stale_why"] == "на этом отрезке поменялись вырезы"
    store.set_clip_plan_render_settings(plan["id"], {**render, "cuts": []})
    assert not TC.get(store, tack["id"])["stale"]
    # Подрезали начало куска на 2 с: метка на том же кадре исходника — на 2 с раньше, кусок поправлен.
    from app.clip_spec import apply_spec, export_spec

    spec = export_spec(store, plan["id"])
    spec["pieces"][0]["start_sec"] = 12
    apply_spec(store, plan["id"], spec)
    moved = TC.get(store, tack["id"])
    assert moved["t0"] == 3 and moved["stale"] and moved["stale_why"] == "кусок поправили"
    with pytest.raises(ValueError):
        TC.create(store, plan["id"], {"text": "мимо", "t0": 99})
    with pytest.raises(ValueError):
        TC.create(store, plan["id"], {"text": "нет слоя", "t0": 1, "layer_id": "nope"})


def test_tack_thread_tools_http_and_mcp(env):  # noqa: F811
    client, store, source, _pid = env
    plan = _setup(store, source)
    ctx = agent_tools.ToolContext(store=store, clip_plan_id=plan["id"])
    pinned, ok = agent_tools.run_tool(ctx, "pin_tack", {"text": "Оставить мем?", "t0": 6, "layer_id": "meme",
                                                        "choices": ["Оставить", "Убрать"]}, validate=True)
    assert ok, pinned
    tack_id = pinned["tack"]["id"]
    assert EV.since(plan["id"], 0)[-1]["type"] == "tacks"  # монтажка перечитает метки
    assert store.count_clip_plan_history(plan["id"]) == 0  # метка — не правка клипа

    base = f"/api/clip-plans/{plan['id']}/tacks"
    items = client.get(base).json()["items"]
    assert [i["id"] for i in items] == [tack_id] and items[0]["awaiting"] == "owner"
    chosen = client.post(f"{base}/{tack_id}/reply", json={"choice": "c2"}).json()
    assert chosen["chosen"] == "c2" and chosen["thread"][-1] == {**chosen["thread"][-1], "by": "owner", "text": "Убрать"}
    assert chosen["awaiting"] == "agent"
    assert client.post(f"{base}/{tack_id}/reply", json={"choice": "c9"}).status_code == 400
    assert client.post(f"{base}/{tack_id}/reply", json={}).status_code == 400

    listed, ok = agent_tools.run_tool(ctx, "tacks", {"awaiting": "agent"}, validate=True)
    assert ok and listed["awaiting_agent"] == 1 and listed["tacks"][0]["chosen"] == "c2"
    assert "владелец" in TC.open_block(store, plan["id"])
    done, ok = agent_tools.run_tool(ctx, "reply_tack", {"tack_id": tack_id, "text": "Убрал", "resolve": True},
                                    validate=True)
    assert ok and done["tack"]["status"] == "resolved" and done["tack"]["awaiting"] is None
    # Владелец ответил в закрытой — снова открыта.
    again = client.post(f"{base}/{tack_id}/reply", json={"text": "А верни"}).json()
    assert again["status"] == "open" and again["awaiting"] == "agent"

    res = _mcp(client, "pin_tack", {"clip_id": plan["id"], "text": "Слабый хук", "kind": "problem", "t0": 0.5})
    assert res["isError"] is False and res["structuredContent"]["tack"]["kind"] == "problem"
    res = _mcp(client, "tacks", {"clip_id": plan["id"], "status": "all"})
    assert res["structuredContent"]["count"] == 2
    assert client.post(base, json={"text": "", "t0": 1}).status_code == 400
    assert client.delete(f"{base}/{tack_id}").json() == {"ok": True}
    assert len(client.get(base).json()["items"]) == 1
    assert client.get(f"/api/clip-plans/{plan['id'] + 50}/tacks").status_code == 404


# ------------------------------------------------------------------ дубли


def test_normalize_takes_drops_junk():
    layers = [{"id": "a", "type": "text"}]
    good = {"target": "layer", "id": "a", "selected": "k1",
            "items": [{"id": "k1", "label": "Был", "content": None},
                      {"id": "k2", "label": "Стал", "content": {"type": "text", "start": 0, "end": 2, "props": {"text": "Б"}}}]}
    out = TK.normalize_takes([good, {**good, "id": "gone"}, {**good, "items": good["items"][:1]}, "мусор"], layers)
    assert [g["id"] for g in out] == ["a"] and out[0]["items"][1]["content"]["props"]["text"] == "Б"
    # Выбранного нет среди «живых» — живым становится тот, у кого нет содержимого.
    assert TK.normalize_takes([{**good, "selected": "k2"}], layers)[0]["selected"] == "k1"
    assert TK.normalize_takes(None, layers) == []


def test_layer_takes_switch_undo_and_ai_changes(env):  # noqa: F811
    client, store, source, _pid = env
    plan = _setup(store, source)
    pid = plan["id"]
    ctx = _ctx(store, pid)
    out, ok = agent_tools.run_tool(ctx, "add_takes", {"id": "meme", "current_label": "Кот", "variants": [
        {"label": "Пёс", "patch": {"props": {"text": "ПЁС"}}},
        {"label": "Ёж", "layer": {"type": "text", "start": 0, "end": 3, "y": 0.6, "props": {"text": "ЁЖ"}}}]},
        validate=True)
    assert ok, out
    assert out["added"] == ["k2", "k3"] and out["group"]["selected"] == "k1"
    assert _layer(store, pid, "meme")["props"]["text"] == "КОТ"  # живой не тронут: выбирает владелец
    assert store.count_clip_plan_history(pid) == 1

    # Владелец жмёт T: следующий вариант встаёт на место живого (начало 6 с, длина варианта).
    res = client.post(f"/api/clip-plans/{pid}/takes/select", json={"id": "meme", "step": 1})
    assert res.status_code == 200, res.text
    meme = _layer(store, pid, "meme")
    assert meme["props"]["text"] == "ПЁС" and (meme["start"], meme["end"]) == (6, 8)
    client.post(f"/api/clip-plans/{pid}/takes/select", json={"id": "meme", "take": "3"}).raise_for_status()
    meme = _layer(store, pid, "meme")
    assert meme["props"]["text"] == "ЁЖ" and (meme["start"], meme["end"]) == (6, 9)
    view = client.get(f"/api/clip-plans/{pid}/takes").json()["groups"][0]
    assert view["key"] == "layer:meme" and view["index"] == 2 and [i["label"] for i in view["items"]] == ["Кот", "Пёс", "Ёж"]
    assert "КОТ" in view["items"][0]["summary"]

    # Ctrl+Z — прежний вариант вместе с выбором.
    client.post(f"/api/clip-plans/{pid}/undo").raise_for_status()
    assert _layer(store, pid, "meme")["props"]["text"] == "ПЁС"
    assert TK.groups_of(_render(store, pid))[0]["selected"] == "k2"

    # Автосохранение монтажки без поля takes дубли не стирает.
    render = _render(store, pid)
    panel = {k: v for k, v in render.items() if k != "takes"}
    client.patch(f"/api/clip-plans/{pid}/render-settings", json={"settings": panel}).raise_for_status()
    assert TK.groups_of(_render(store, pid))

    # Панель «Изменения ИИ»: добавление дублей — правка слоя; откат слоя возвращает и дубли.
    session = ai_changes.changes(store, pid)["session"]
    item = next(i for i in session["items"] if i["key"] == "layer:meme")
    assert item["change"] == "changed" and "дубл" in item["detail"]
    ai_changes.revert(store, pid, key="layer:meme")
    assert _layer(store, pid, "meme")["props"]["text"] == "КОТ"
    assert "takes" not in _render(store, pid)


def test_new_layer_from_takes_keep_remove_and_piece(env):  # noqa: F811
    client, store, source, _pid = env
    plan = _setup(store, source)
    pid = plan["id"]
    ctx = _ctx(store, pid)
    text = {"type": "text", "start": 2, "end": 4, "y": 0.4}
    out, ok = agent_tools.run_tool(ctx, "add_takes", {"id": "title", "select": True, "variants": [
        {"label": "Один", "layer": {**text, "props": {"text": "ОДИН"}}},
        {"label": "Два", "layer": {**text, "props": {"text": "ДВА"}}}]}, validate=True)
    assert ok, out
    assert _layer(store, pid, "title")["props"]["text"] == "ДВА" and out["group"]["selected"] == "k2"
    bad, ok = agent_tools.run_tool(ctx, "add_takes", {"id": "nope", "variants": [{"patch": {"x": 1}}]}, validate=True)
    assert not ok and "первый вариант" in bad["error"]

    # «＋ Дубль» владельца: нынешнее — вариантом, правится копия; лишний вариант убирается.
    base = f"/api/clip-plans/{pid}/takes"
    kept = client.post(f"{base}/keep", json={"id": "hook", "label": "Моя правка"}).json()
    assert kept["group"]["count"] == 2 and kept["group"]["selected"] == "k2"
    assert client.post(f"{base}/remove", json={"id": "hook", "take": "k2"}).status_code == 400  # выбранный
    client.post(f"{base}/remove", json={"id": "hook", "take": "k1"}).raise_for_status()
    assert not any(g["id"] == "hook" for g in TK.groups_of(_render(store, pid)))  # остался один — группа распущена

    # Кусок: вариант покороче, переключение меняет таймкоды; keep_only оставляет выбранный.
    out, ok = agent_tools.run_tool(ctx, "add_takes", {"target": "piece", "piece": 0, "variants": [
        {"label": "Короче", "start_sec": 12, "end_sec": 20}]}, validate=True)
    assert ok, out
    seg = store.get_clip_plan(pid)["segments"][0]
    assert (seg["start_sec"], seg["end_sec"]) == (10, 25)
    picked, ok = agent_tools.run_tool(ctx, "select_take", {"target": "piece", "piece": 0, "take": "k2"}, validate=True)
    assert ok, picked
    seg = store.get_clip_plan(pid)["segments"][0]
    assert (seg["start_sec"], seg["end_sec"]) == (12, 20)
    assert picked["group"]["items"][0]["summary"].startswith("10.0–25.0")
    back, ok = agent_tools.run_tool(ctx, "select_take", {"target": "piece", "piece": 0, "step": -1, "keep_only": True},
                                    validate=True)
    assert ok, back
    seg = store.get_clip_plan(pid)["segments"][0]
    assert (seg["start_sec"], seg["end_sec"]) == (10, 25) and back["group"] is None
    block = TK.prompt_block(store, pid)
    assert "слой title" in block and "кусок" not in block
