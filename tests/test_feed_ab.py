"""Сравнение вслепую в «Ленте» (app/feed_ab.py): стороны случайны, до выбора подписей нет, выбор владельца хранится с
временем и виден потом; агент заказывает сравнение и читает итог, но не выбирает."""

from __future__ import annotations

import pytest

from app import feed as FEED
from app import feed_ab as AB
from app.settings import settings
from test_feed import _server_file, env  # noqa: F401 - фикстура ленты


def _two_versions(store):
    work = FEED.create_work(store, "Сова: хук", kind="series")
    v1 = FEED.add_version(store, work["id"], note="первый", variants=[{"path": str(_server_file("ab/v1.mp4")),
                                                                       "label": "9:16"}])
    v2 = FEED.add_version(store, work["id"], note="хук крупнее", variants=[{"path": str(_server_file("ab/v2.mp4")),
                                                                            "label": "9:16"}])
    return work, v1, v2


def test_blind_until_pick_then_stored_and_revealed(env):  # noqa: F811
    _client, store = env
    work, v1, v2 = _two_versions(store)
    ab = AB.create(store, version_a=v2["id"], version_b=v1["id"], question="где хук сильнее?")
    assert ab["status"] == "pending" and ab["work_id"] == work["id"] and ab["link"] == f"/feed?ab={ab['id']}"
    for side in (ab["left"], ab["right"]):
        assert "label" not in side and "side" not in side  # вслепую: где какая версия — не видно
    shown = {ab["left"]["variant_id"], ab["right"]["variant_id"]}
    assert shown == {v1["variants"][0]["id"], v2["variants"][0]["id"]}

    row = store.db.query_one("SELECT left_side FROM feed_ab WHERE id = ?", (ab["id"],))
    decided = AB.pick(store, ab["id"], "left", note="крупное слово читается")
    expected = row["left_side"]
    assert decided["status"] == "decided" and decided["winner"] == expected and decided["decided_at"]
    assert decided["picked"] == "left" and decided["left"]["side"] == expected.upper()
    assert decided["winner_label"] == ("v2 · 9:16" if expected == "a" else "v1 · 9:16")
    assert decided["result"].startswith("лучше ") and decided["note"] == "крупное слово читается"
    assert [x["id"] for x in AB.list_ab(store, status="decided")] == [ab["id"]]
    assert AB.list_ab(store, status="pending") == []
    assert [x["id"] for x in AB.list_ab(store, work_id=work["id"])] == [ab["id"]]

    # Вариант удалили — итог и подписи остались.
    FEED.delete_variant(store, v1["variants"][0]["id"])
    again = AB.get(store, ab["id"])
    assert again["status"] == "decided" and "v1 · 9:16" in again["result"]


def test_sides_are_random_and_bad_requests_refused(env):  # noqa: F811
    _client, store = env
    _work, v1, v2 = _two_versions(store)
    a, b = v1["variants"][0]["id"], v2["variants"][0]["id"]
    sides = {AB.create(store, variant_a=a, variant_b=b)["left"]["variant_id"] for _ in range(24)}
    assert sides == {a, b}  # A стоит то слева, то справа
    with pytest.raises(ValueError):
        AB.create(store, variant_a=a, variant_b=a)
    with pytest.raises(ValueError):
        AB.create(store, variant_a=a)
    with pytest.raises(KeyError):
        AB.create(store, variant_a=a, variant_b=99999)
    some = AB.create(store, variant_a=a, variant_b=b)
    with pytest.raises(ValueError):
        AB.pick(store, some["id"], "maybe")
    with pytest.raises(ValueError):
        AB.pick(store, some["id"], "left", by="agent")
    same = AB.pick(store, some["id"], "same")
    assert same["winner"] == "same" and same["picked"] == "same" and same["result"].startswith("одинаково")


def test_api_and_agent_tool(env, monkeypatch):  # noqa: F811
    from app.agent_tools import ToolContext, run_tool

    client, store = env
    work, v1, v2 = _two_versions(store)
    made, ok = run_tool(ToolContext(store), "feed_request_ab",
                        {"version_a": v2["id"], "version_b": v1["id"], "question": "что смешнее?"}, validate=True)
    assert ok and made["status"] == "pending" and made["link"].startswith("/feed?ab=")
    ab_id = made["ab_id"]
    pending = client.get("/api/feed/ab", params={"status": "pending"}).raise_for_status().json()["items"]
    assert [x["id"] for x in pending] == [ab_id] and pending[0]["requested_by"] == "agent"
    view = client.get(f"/api/feed/ab/{ab_id}").raise_for_status().json()
    assert "label" not in view["left"] and view["question"] == "что смешнее?"

    monkeypatch.setattr(settings, "auth_enabled", True)
    monkeypatch.setattr(settings, "api_token", "test-token-ab")
    agent = client.post(f"/api/feed/ab/{ab_id}/pick", json={"choice": "left"},
                        headers={"Authorization": "Bearer test-token-ab"})
    assert agent.status_code == 403  # решает владелец
    monkeypatch.setattr(settings, "auth_enabled", False)

    picked = client.post(f"/api/feed/ab/{ab_id}/pick", json={"choice": "right"}).raise_for_status().json()
    assert picked["status"] == "decided" and picked["picked"] == "right" and picked["right"]["label"]
    result, ok = run_tool(ToolContext(store), "feed_request_ab", {"ab_id": ab_id}, validate=True)
    assert ok and result["status"] == "decided" and result["winner_label"] == picked["winner_label"]
    listed, ok = run_tool(ToolContext(store), "feed_request_ab", {"work_id": work["id"]}, validate=True)
    assert ok and [c["ab_id"] for c in listed["comparisons"]] == [ab_id]
    bad = client.post("/api/feed/ab", json={"variant_a": v1["variants"][0]["id"]})
    assert bad.status_code == 400
    assert client.delete(f"/api/feed/ab/{ab_id}").raise_for_status().json()["deleted"]
    assert client.get(f"/api/feed/ab/{ab_id}").status_code == 404
