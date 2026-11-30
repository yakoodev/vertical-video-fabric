"""Продление входа YouTube по cookie (RotateCookies): запрос через прокси аккаунта, слияние только сменившихся cookie
своих доменов, проверка входа не чаще раза в час, смерть входа — одно сообщение и пауза автопоста, разброс интервала.

В сеть — никогда: ``google_rotation.http_client`` подменён на ``httpx.MockTransport``, node — на подмену."""

from __future__ import annotations

import io
import json
import random
import subprocess
from datetime import datetime, timedelta

import httpx
import pytest

from app import google_rotation as GR
from app import publish_hold
from app import session_health as H
from app import session_keepalive as K
from app.crypto import CookieCipher
from app.db import Database
from app.settings import settings
from app.store import AppStore

PROXY = "http://user:s3cret@proxy.example:8080"
REAL_ENABLED = GR.enabled  # фикстура подменяет его на «включено»
NOW = datetime(2026, 11, 30, 12, 0, 0)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:140.0) Gecko/20100101 Firefox/140.0"
# Экспорт из приватного окна: youtube.com и google.com, одноимённые cookie со своими значениями.
JAR = [
    {"name": n, "value": f"yt-{n}", "domain": ".youtube.com"} for n in
    ("SID", "HSID", "SSID", "APISID", "SAPISID", "__Secure-1PSID", "__Secure-1PSIDTS", "__Secure-3PSIDTS", "SIDCC")
] + [
    {"name": n, "value": f"g-{n}", "domain": ".google.com"} for n in
    ("SID", "HSID", "SSID", "APISID", "SAPISID", "__Secure-1PSID", "__Secure-1PSIDTS", "__Secure-3PSIDTS", "SIDCC")
] + [{"name": "LSID", "value": "g-LSID", "domain": "accounts.google.com"}]
FRESH = [
    "__Secure-1PSIDTS=g-new1; expires=Tue, 30-Nov-2027 12:00:00 GMT; path=/; domain=.google.com; Secure; HttpOnly",
    "__Secure-3PSIDTS=g-new3; expires=Tue, 30-Nov-2027 12:00:00 GMT; path=/; domain=.google.com; Secure; HttpOnly",
    "SIDCC=g-SIDCC; expires=Tue, 30-Nov-2027 12:00:00 GMT; path=/; domain=.google.com",  # не сменилось
]


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "runtime_dir", tmp_path / "runtime")
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    settings.ensure_dirs()
    db = Database(tmp_path / "app.sqlite")
    db.init()
    monkeypatch.setattr(GR, "now", lambda: NOW)
    monkeypatch.setattr(K, "now", lambda: NOW)
    monkeypatch.setattr(GR, "enabled", lambda: True)
    return AppStore(db, CookieCipher(tmp_path / "secret.key"))


class Google:
    """Подмена accounts.google.com / accounts.youtube.com: пишет запросы и прокси, отвечает заданным."""

    def __init__(self, status=200, set_cookies=None, location="", yt_status=200, yt_cookies=None):
        self.status, self.set_cookies, self.location = status, set_cookies if set_cookies is not None else FRESH, location
        self.yt_status, self.yt_cookies = yt_status, yt_cookies or []
        self.calls: list[httpx.Request] = []
        self.proxies: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if str(request.url) == GR.ROTATE_URL:
            headers = [("set-cookie", c) for c in self.set_cookies]
            if self.location:
                headers.append(("location", self.location))
            return httpx.Response(self.status, headers=headers, text=")]}'\n[[\"identity.hfcr\",600]]")
        assert str(request.url) == GR.ROTATE_URL_YOUTUBE, request.url
        return httpx.Response(self.yt_status, headers=[("set-cookie", c) for c in self.yt_cookies], text="")

    def client(self, proxy_url: str) -> httpx.Client:
        self.proxies.append(proxy_url)
        return httpx.Client(transport=httpx.MockTransport(self.handler))


class Node:
    """Подмена node/youtube-session.mjs."""

    def __init__(self, answer=None):
        self.answer = answer or {"ok": True, "loggedIn": True, "signal": "menu", "channel": None,
                                 "channels": {"count": 1}, "refreshedCookies": {}}
        self.payloads: list[dict] = []

    def __call__(self, args, **kwargs):
        assert str(args[1]).endswith("youtube-session.mjs"), args
        self.payloads.append(json.loads(kwargs["input"]))
        return subprocess.CompletedProcess(args, 0, json.dumps(self.answer), "")


def _account(store, label="yakoodev yt", proxy=PROXY):
    acc = store.upsert_account("youtube", label, json.dumps(JAR), proxy_url=proxy, user_agent=UA)
    return acc["id"]


def _jar(store, account_id) -> dict:
    return {(c.domain, c.name): c.value for c in store.get_account_cookies(account_id)}


def _row(store, account_id) -> dict:
    return dict(store.db.query_one("SELECT * FROM accounts WHERE id = ?", (account_id,)))


@pytest.fixture
def google(monkeypatch):
    fake = Google()
    monkeypatch.setattr(GR, "http_client", fake.client)
    return fake


@pytest.fixture
def sent(monkeypatch):
    out: list[str] = []
    monkeypatch.setattr(H, "_send_telegram", lambda store_, text: out.append(text) or True)
    return out


# --------------------------------------------------------------------------- #
# Импорт и слияние cookie
# --------------------------------------------------------------------------- #


def test_import_keeps_google_com_cookies_with_their_domains(store):
    account_id = _account(store)
    jar = _jar(store, account_id)
    assert jar[(".google.com", "SID")] == "g-SID" and jar[(".youtube.com", "SID")] == "yt-SID"
    assert jar[("accounts.google.com", "LSID")] == "g-LSID"
    assert GR.has_google_login(store.get_account_cookies(account_id))


def test_set_cookie_parsing_domains_and_deletions():
    items = GR.parse_set_cookies([
        FRESH[0],
        "NID=abc; Max-Age=3600; Path=/",  # без Domain — домен ответа
        "OLD=x; Max-Age=0; Domain=.google.com",  # удаление
        "GONE=y; expires=Thu, 01-Jan-1970 00:00:01 GMT",  # удаление
        "EMPTY=; domain=.google.com",
        "garbage",
    ], "accounts.google.com", at=NOW)
    by_name = {i["name"]: i for i in items}
    assert set(by_name) == {"__Secure-1PSIDTS", "NID"}
    assert by_name["__Secure-1PSIDTS"]["domain"] == ".google.com" and by_name["__Secure-1PSIDTS"]["http_only"]
    assert by_name["NID"]["domain"] == "accounts.google.com" and by_name["NID"]["expires"] > 0


def test_merge_writes_only_changed_cookies_of_their_own_domain(store):
    account_id = _account(store)
    fresh = GR.parse_set_cookies(FRESH + ["NEWONE=n1; domain=.google.com", "SID=yt-evil; domain=.youtube.com"],
                                 "accounts.google.com", at=NOW)
    changed = store.merge_account_cookies(account_id, fresh, "google.com")
    assert changed == ["NEWONE", "__Secure-1PSIDTS", "__Secure-3PSIDTS"]  # SIDCC не сменилась, youtube.com — мимо
    jar = _jar(store, account_id)
    assert jar[(".google.com", "__Secure-1PSIDTS")] == "g-new1"
    assert jar[(".youtube.com", "__Secure-1PSIDTS")] == "yt-__Secure-1PSIDTS"
    assert jar[(".youtube.com", "SID")] == "yt-SID" and jar[(".google.com", "NEWONE")] == "n1"
    assert _row(store, account_id)["cookies_rotated_at"]


def test_youtube_write_back_by_name_never_touches_google_com(store):
    """Загрузка и проверка входа пишут «имя → значение» с youtube.com: одноимённые cookie google.com целы."""
    account_id = _account(store)
    assert store.update_account_cookie_values(account_id, {"SID": "yt-new", "__Secure-1PSIDTS": "yt-ts"})
    jar = _jar(store, account_id)
    assert jar[(".youtube.com", "SID")] == "yt-new" and jar[(".google.com", "SID")] == "g-SID"
    assert jar[(".google.com", "__Secure-1PSIDTS")] == "g-__Secure-1PSIDTS"


# --------------------------------------------------------------------------- #
# Продление
# --------------------------------------------------------------------------- #


def test_rotation_request_goes_through_the_account_proxy_with_google_cookies(store, google, sent):
    account_id = _account(store)
    node = Node()
    out = GR.run_account(store, account_id, health_runner=node, rng=random.Random(1))
    assert out["kind"] == "ok" and out["state"] == "ok" and out["health"] == "ok"
    first = google.calls[0]
    assert str(first.url) == GR.ROTATE_URL and first.method == "POST"
    assert first.content.decode() == '[000,"-0000000000000000000"]'
    assert first.headers["origin"] == "https://accounts.google.com"
    assert first.headers["content-type"] == "application/json" and first.headers["user-agent"] == UA
    cookie = first.headers["cookie"]
    assert "SID=g-SID" in cookie and "LSID=g-LSID" in cookie and "yt-" not in cookie
    # Второй запрос — youtube.com со своими cookie; всё через прокси аккаунта.
    assert str(google.calls[1].url) == GR.ROTATE_URL_YOUTUBE and "g-" not in google.calls[1].headers["cookie"]
    assert google.proxies and set(google.proxies) == {PROXY}
    assert _jar(store, account_id)[(".google.com", "__Secure-3PSIDTS")] == "g-new3"
    assert node.payloads[0]["listChannels"] is True and node.payloads[0]["proxyUrl"] == PROXY
    row = _row(store, account_id)
    assert row["gsession_state"] == "ok" and row["gsession_health_at"] and row["session_state"] == "ok"
    assert sent == []


def test_health_check_at_most_hourly_but_now_when_the_answer_looks_wrong(store, google, sent):
    account_id = _account(store)
    node = Node()
    GR.run_account(store, account_id, health_runner=node)
    GR.run_account(store, account_id, health_runner=node)  # только что проверяли — без проверки
    assert len(node.payloads) == 1
    google.set_cookies = []  # 200 без свежих PSIDTS — странно: проверить сразу
    out = GR.run_account(store, account_id, health_runner=node)
    assert len(node.payloads) == 2 and out["state"] == "warn"


def test_no_proxy_means_no_request_and_never_direct(store, google, monkeypatch):
    monkeypatch.setenv("ACCOUNT_PROXY_FALLBACK", "")  # боевое правило: без своего прокси — никуда
    account_id = _account(store, proxy="")
    out = GR.run_account(store, account_id, health_runner=Node())
    assert out["kind"] == "no_proxy" and google.calls == []


def test_jar_without_google_com_cookies_is_reported_not_sent(store, google):
    acc = store.upsert_account("youtube", "old", "SID=1; HSID=2; SSID=3; APISID=4; SAPISID=5", proxy_url=PROXY)
    out = GR.run_account(store, acc["id"], health_runner=Node())
    assert out["kind"] == "no_google" and google.calls == []
    assert "google.com" in _row(store, acc["id"])["gsession_reason"]


# --------------------------------------------------------------------------- #
# Смерть входа: одно сообщение, пауза автопоста
# --------------------------------------------------------------------------- #


def _scheduled_job(store, account_id, at="2026-11-30 10:00:00"):
    return store.create_job(io.BytesIO(b"fake video"), "clip.mp4", "Ролик", "", [account_id], "public", True,
                            scheduled_at=at)


def _clock(monkeypatch, moment):
    monkeypatch.setattr(GR, "now", lambda: moment)
    monkeypatch.setattr(K, "now", lambda: moment)


def test_death_sends_one_alert_and_pauses_the_accounts_autopost(store, google, sent, monkeypatch):
    account_id = _account(store)
    job = _scheduled_job(store, account_id)
    google.status, google.set_cookies = 401, []
    # Канал виден в шапке меню, а в списке каналов входа — ни одного (12–16.11).
    dead = Node({"ok": True, "loggedIn": True, "signal": "menu", "menuChannel": True, "channel": None,
                 "channels": {"count": 0}, "refreshedCookies": {}})
    out = GR.run_account(store, account_id, health_runner=dead, rng=random.Random(2))
    # Первый раз — только предупреждение и перепроверка через 5–7 минут: ни сообщения, ни паузы.
    assert out["state"] == "warn" and sent == []
    assert _row(store, account_id)["session_state"] == "suspect"
    assert "2026-11-30 12:05:00" <= out["next_at"] <= "2026-11-30 12:07:00"
    assert store.next_queued_job()["id"] == job["id"]
    _clock(monkeypatch, NOW + timedelta(minutes=6))
    out = GR.run_account(store, account_id, health_runner=dead)
    assert out["state"] == "dead"
    assert sent == ["Вход YouTube «yakoodev yt» умер — сними новые куки в приватном окне (инструкция в Настройках)"]
    assert _row(store, account_id)["session_state"] == "needs_reauth"
    # Автопост ждёт с понятной причиной, работник его не берёт.
    assert store.next_queued_job() is None
    target = store.get_job(job["id"])["targets"][0]
    assert target["status"] == "queued" and target["error"].startswith(publish_hold.REASON_PREFIX)
    # Больше не ходим и не пишем, пока не придут новые cookie.
    calls = len(google.calls)
    assert GR.tick(store, health_runner=dead) == [] and len(google.calls) == calls and len(sent) == 1
    # Новые cookie — пауза снята сама, продление снова идёт.
    _account(store)
    assert store.next_queued_job()["id"] == job["id"]
    assert [r["id"] for r in GR.eligible(store)] == [account_id]


def test_google_refusal_but_youtube_alive_is_a_warning_not_an_alarm(store, google, sent):
    account_id = _account(store)
    google.status, google.location = 302, "https://accounts.google.com/ServiceLogin?continue=x"
    out = GR.run_account(store, account_id, health_runner=Node())
    assert out["kind"] == "dead" and out["state"] == "warn" and sent == []
    assert _row(store, account_id)["session_state"] == "ok"


def test_google_refusal_and_check_failed_is_dead_only_after_a_recheck(store, google, sent, monkeypatch):
    account_id = _account(store)
    google.status = 403
    broken = Node({"ok": False, "error": "socket hang up", "refreshedCookies": {}})
    out = GR.run_account(store, account_id, health_runner=broken)
    assert out["state"] == "warn" and sent == [] and _row(store, account_id)["session_state"] == "suspect"
    _clock(monkeypatch, NOW + timedelta(minutes=6))
    out = GR.run_account(store, account_id, health_runner=broken)
    assert out["state"] == "dead" and len(sent) == 1


def test_one_negative_check_then_alive_is_never_dead(store, google, sent, monkeypatch):
    """30.11 «для скачивания»: одна проверка «без входа» записала «умер». Теперь — warn, перепроверка (её не
    пропускает и «проверка не чаще раза в час»), живой ответ снимает подозрение."""
    account_id = _account(store)
    guest = Node({"ok": True, "loggedIn": False, "signal": "yt_li", "refreshedCookies": {}})
    out = GR.run_account(store, account_id, health_runner=guest)
    assert out["kind"] == "ok" and out["state"] == "warn" and sent == []
    _clock(monkeypatch, NOW + timedelta(minutes=6))
    alive = Node()
    out = GR.run_account(store, account_id, health_runner=alive)
    assert len(alive.payloads) == 1 and out["state"] == "ok" and sent == []
    row = _row(store, account_id)
    assert row["session_state"] == "ok" and row["gsession_state"] == "ok" and row["session_suspect_at"] is None


def test_download_account_without_a_channel_is_alive(store, google, sent):
    """Вход есть, канала YouTube у аккаунта нет (шапка меню без UC…): для скачивания это норма, не «умер»."""
    account_id = _account(store, "для скачивания")
    no_channel = Node({"ok": True, "loggedIn": True, "signal": "menu", "menuChannel": False, "channel": None,
                       "channels": {"count": 0}, "refreshedCookies": {}})
    out = GR.run_account(store, account_id, health_runner=no_channel)
    assert out["state"] == "ok" and out["health"] == "ok" and sent == []
    assert _row(store, account_id)["session_state"] == "ok"


def test_duplicated_export_is_stored_and_sent_once(store, google, sent):
    """Экспорт 29.11 пришёл с каждой cookie дважды; Google на ``Cookie`` с двумя SID отвечает как без входа."""
    acc = store.upsert_account("youtube", "dup", json.dumps(JAR + JAR), proxy_url=PROXY, user_agent=UA)
    assert len(store.get_account_cookies(acc["id"])) == len(JAR) and acc["cookie_count"] == len(JAR)
    node = Node()
    GR.run_account(store, acc["id"], health_runner=node)
    names = [part.split("=", 1)[0] for part in google.calls[0].headers["cookie"].split("; ")]
    assert len(names) == len(set(names))
    studio = [part.split("=", 1)[0] for part in node.payloads[0]["cookie"].split("; ")]
    assert len(studio) == len(set(studio))


def test_manual_job_is_not_paused(store, google, sent):
    account_id = _account(store)
    H.record(store, account_id, "needs_reauth", "проверка")
    job = store.create_job(io.BytesIO(b"fake video"), "clip.mp4", "Ролик", "", [account_id], "public", True)
    assert store.next_queued_job()["id"] == job["id"]
    assert not publish_hold.is_held(store, account_id, scheduled=False)


def test_mixed_job_publishes_other_accounts_and_waits_for_the_dead_one(store, google, sent, monkeypatch):
    from app.providers.base import ProviderResult
    from app.worker import JobWorker

    yt = _account(store)
    tt = store.upsert_account("tiktok", "tt", "sessionid=S1", proxy_url=PROXY)["id"]
    H.record(store, yt, "needs_reauth", "проверка")
    job = store.create_job(io.BytesIO(b"fake video"), "clip.mp4", "Ролик", "", [yt, tt], "public", True,
                           scheduled_at="2026-11-30 10:00:00")
    calls: list[str] = []

    class Provider:
        def __init__(self, platform):
            self.platform = platform

        def upload(self, **kwargs):
            calls.append(self.platform)
            return ProviderResult(status="succeeded", remote_id="r1", remote_url="https://x/r1")

    monkeypatch.setattr("app.worker.get_provider", lambda platform: Provider(platform))
    monkeypatch.setattr("app.worker.session_keepalive.before_upload", lambda *a, **k: None)
    assert JobWorker(store).process_once()
    assert calls == ["tiktok"]
    fresh = store.get_job(job["id"])
    assert fresh["status"] == "queued" and fresh["error"].startswith(publish_hold.REASON_PREFIX)
    assert {t["platform"]: t["status"] for t in fresh["targets"]} == {"youtube": "queued", "tiktok": "succeeded"}
    assert store.next_queued_job() is None


# --------------------------------------------------------------------------- #
# Расписание и переключатель
# --------------------------------------------------------------------------- #


def test_interval_has_jitter_within_20_percent():
    rng = random.Random(7)
    gaps = [(GR.next_run(NOW, 10, rng) - NOW).total_seconds() / 60 for _ in range(200)]
    assert min(gaps) >= 8 and max(gaps) <= 12 and max(gaps) - min(gaps) > 2


def test_tick_runs_only_due_accounts_and_respects_the_toggle(store, google, monkeypatch):
    first = _account(store, "a")
    second = _account(store, "b")
    done = GR.tick(store, health_runner=Node(), rng=random.Random(3))
    assert sorted(r["account_id"] for r in done) == [first, second]
    assert GR.tick(store, health_runner=Node()) == []  # следующее — через 8–12 минут
    later = NOW + timedelta(minutes=13)
    monkeypatch.setattr(GR, "now", lambda: later)
    GR.set_rotation(store, second, False)
    assert [r["account_id"] for r in GR.tick(store, health_runner=Node())] == [first]
    account = store.get_account(second)
    assert account["gsession_rotate"] is False and account["gsession_on"] is False
    assert store.get_account(first)["gsession_on"] is True


def test_api_method_accounts_and_mock_mode_are_not_rotated(store, google, monkeypatch):
    account_id = _account(store)
    store.db.execute("UPDATE accounts SET publish_method = 'api' WHERE id = ?", (account_id,))
    assert GR.eligible(store) == []
    monkeypatch.setattr(settings, "provider_mode", "mock")
    assert REAL_ENABLED() is False
    monkeypatch.setattr(settings, "provider_mode", "real")
    monkeypatch.setenv("YT_COOKIE_ROTATION", "0")
    assert REAL_ENABLED() is False


def test_toggle_route_and_account_fields(tmp_path, monkeypatch):
    from test_api_pipeline import _client

    client, store = _client(tmp_path, monkeypatch)
    acc = store.upsert_account("youtube", "main", json.dumps(JAR), proxy_url=PROXY)
    listed = client.get("/api/accounts").json()[0]
    assert listed["gsession_on"] is True and listed["gsession_rotate"] is None
    res = client.put(f"/api/accounts/{acc['id']}/google-rotation", json={"enabled": False})
    assert res.status_code == 200 and res.json()["gsession_on"] is False
    tt = store.upsert_account("tiktok", "tt", "sessionid=1")
    assert client.put(f"/api/accounts/{tt['id']}/google-rotation", json={"enabled": True}).status_code == 400


def test_settings_bundle_keeps_cookie_domains(store, tmp_path):
    """Обмен конфигом: одноимённые cookie youtube.com и google.com не сливаются в одну."""
    account_id = _account(store)
    bundle = store.export_bundle(include_accounts=True)
    db = Database(tmp_path / "other.sqlite")
    db.init()
    other = AppStore(db, CookieCipher(tmp_path / "other.key"))
    assert other.import_bundle(bundle)["accounts"] == 1
    moved = other.list_accounts()[0]["id"]
    assert _jar(other, moved) == _jar(store, account_id)
