"""Официальные API рядом с cookie: ключи владельца, вход OAuth (state/CSRF, PKCE), токены (обновление, отзыв,
ротация TikTok под замком), загрузка YouTube кусками, TikTok «во входящие», выбор способа у аккаунта.

В сеть — никогда: ``official_api.http_client`` подменён на ``httpx.MockTransport``."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app import official_api as O
from app.crypto import CookieCipher
from app.db import Database
from app.providers import tiktok_inbox, youtube_api
from app.providers.base import ProviderResult
from app.settings import settings
from app.store import AppStore
from app.worker import JobWorker

YT_COOKIE = "SID=a; HSID=b; SSID=c; APISID=d; SAPISID=e"
CLIENT_ID = "1234567890-abcdefghijklmnop.apps.googleusercontent.com"
CLIENT_SECRET = "GOCSPX-supersecretvalue"
TT_KEY = "awtiktokclientkey1"
TT_SECRET = "tiktokclientsecretvalue"


class FakeHttp:
    """Маршрутизатор подменных ответов: (метод, адрес без query) → функция(request) → httpx.Response."""

    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], object] = {}
        self.calls: list[httpx.Request] = []

    def on(self, method: str, url: str, handler) -> None:
        self.routes[(method, url)] = handler

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        key = (request.method, str(request.url).split("?")[0])
        handler = self.routes.get(key)
        if handler is None:
            raise AssertionError(f"unexpected request {key}")
        return handler(request) if callable(handler) else handler

    def client(self, proxy_url: str = "") -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self))

    def count(self, url: str) -> int:
        return sum(1 for r in self.calls if str(r.url).split("?")[0] == url)


@pytest.fixture
def fake(monkeypatch):
    http = FakeHttp()
    monkeypatch.setattr(O, "http_client", http.client)
    monkeypatch.setattr(O, "sleep", lambda _s: None)
    monkeypatch.setattr(tiktok_inbox, "POLL_SECONDS", 0.0)
    return http


@pytest.fixture(autouse=True)
def _public_url_env(monkeypatch):
    monkeypatch.setenv("VVF_PUBLIC_URL", "https://vvf.example")


def _store(tmp_path, monkeypatch) -> AppStore:
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "runtime_dir", tmp_path / "runtime")
    settings.ensure_dirs()
    db = Database(tmp_path / "app.sqlite")
    db.init()
    return AppStore(db, CookieCipher(tmp_path / "secret.key"))


def _connect(store, account_id, platform="youtube", **tokens):
    data = {"access_token": "at-1", "refresh_token": "rt-1", "expires_at": time.time() + 3600, **tokens}
    remote = f"UC{account_id:022d}" if platform == "youtube" else f"oid-{account_id}"
    return O.save_connection(store, account_id, data, remote, "Мой канал", "scope")


# --------------------------------------------------------------------------- #
# Ключи и адреса
# --------------------------------------------------------------------------- #


def test_keys_are_stored_encrypted_and_never_returned(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    status = O.save_config(store, "youtube", {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET})
    assert status["configured"] and status["secret_set"]
    assert CLIENT_SECRET not in json.dumps(status) and CLIENT_ID not in json.dumps(status)
    raw = store.db.query_one("SELECT value_json, encrypted FROM app_settings WHERE key = ?", (O.CONFIG_KEYS["youtube"],))
    assert raw["encrypted"] == 1 and CLIENT_SECRET not in raw["value_json"]
    # Пустое поле — прежнее значение остаётся.
    O.save_config(store, "youtube", {"client_id": "", "client_secret": ""})
    assert O.client_credentials(store, "youtube") == (CLIENT_ID, CLIENT_SECRET)
    assert status["redirect_uri"] == "https://vvf.example/api/oauth/youtube/callback"


def test_redirect_uri_uses_request_host_only_for_local_runs(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    assert O.redirect_uri_for(store, "tiktok", "http://localhost:8000") == "http://localhost:8000/api/oauth/tiktok/callback"
    assert O.redirect_uri_for(store, "youtube", "http://vvf-app:8000") == \
        "https://vvf.example/api/oauth/youtube/callback"
    status = O.config_status(store, "tiktok", "http://localhost:8000")
    assert status["redirect_uri_local"] == "http://localhost:8000/api/oauth/tiktok/callback"
    assert status["terms_url"].endswith("/legal/terms") and status["privacy_url"].endswith("/legal/privacy")


# --------------------------------------------------------------------------- #
# Вход: state, CSRF, callback
# --------------------------------------------------------------------------- #


@pytest.fixture
def api(tmp_path, monkeypatch, fake):
    from test_api_pipeline import _client

    client, store = _client(tmp_path, monkeypatch)
    O.save_public_url(store, "http://testserver")
    return client, store, fake


def _google_routes(fake, refresh_token="rt-google"):
    def token(request):
        form = parse_qs(request.content.decode())
        assert form["grant_type"] == ["authorization_code"] and form["client_secret"] == [CLIENT_SECRET]
        assert form["redirect_uri"] == ["http://testserver/api/oauth/youtube/callback"]
        body = {"access_token": "at-google", "expires_in": 3599, "scope": " ".join(youtube_api.SCOPES)}
        if refresh_token:
            body["refresh_token"] = refresh_token
        return httpx.Response(200, json=body)

    fake.on("POST", youtube_api.TOKEN_URL, token)
    fake.on("GET", f"{youtube_api.API}/channels", httpx.Response(200, json={
        "items": [{"id": "UCbrand00000000000000000", "snippet": {"title": "Бренд-канал"}}]}))


def test_youtube_connect_flow_with_state_and_csrf_cookie(api):
    client, store, fake = api
    account = store.upsert_account("youtube", "main", YT_COOKIE)
    assert client.put("/api/settings/official-api/youtube",
                      json={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}).status_code == 200
    body = client.get("/api/settings/official-api").json()
    assert CLIENT_SECRET not in json.dumps(body)

    started = client.post(f"/api/accounts/{account['id']}/oauth/start", json={"use_method": True})
    assert started.status_code == 200, started.text
    query = parse_qs(urlsplit(started.json()["auth_url"]).query)
    assert query["access_type"] == ["offline"] and "consent" in query["prompt"][0]
    assert set(query["scope"][0].split()) == set(youtube_api.SCOPES)
    state = query["state"][0]
    assert O.STATE_COOKIE in started.headers.get("set-cookie", "")

    # Чужой state — отказ, аккаунт не тронут.
    bad = client.get("/api/oauth/youtube/callback", params={"state": "forged", "code": "c"}, follow_redirects=False)
    assert bad.status_code == 303 and "oauth_status=error" in bad.headers["location"]
    assert fake.calls == []

    _google_routes(fake)
    ok = client.get("/api/oauth/youtube/callback", params={"state": state, "code": "the-code"}, follow_redirects=False)
    assert ok.status_code == 303 and "oauth_status=ok" in ok.headers["location"], ok.headers["location"]
    acc = store.get_account(account["id"])
    assert acc["oauth_connected"] and acc["oauth_remote_id"] == "UCbrand00000000000000000"
    assert acc["publish_method"] == "api" and acc["oauth_state"] == "ok"
    assert "oauth_secret" not in acc
    raw = store.db.query_one("SELECT oauth_secret FROM accounts WHERE id = ?", (account["id"],))["oauth_secret"]
    assert "rt-google" not in raw and O.load_tokens(store, account["id"])["refresh_token"] == "rt-google"
    listed = client.get("/api/accounts").json()
    assert listed[0]["oauth_connected"] is True and "rt-google" not in json.dumps(listed)

    # state одноразовый.
    again = client.get("/api/oauth/youtube/callback", params={"state": state, "code": "the-code"},
                       follow_redirects=False)
    assert "oauth_status=error" in again.headers["location"]

    # Повторный вход: без prompt=consent (лимит 100 токенов), Google не дал refresh — прежний остаётся.
    second = client.post(f"/api/accounts/{account['id']}/oauth/start", json={})
    query2 = parse_qs(urlsplit(second.json()["auth_url"]).query)
    assert "consent" not in query2["prompt"][0]
    _google_routes(fake, refresh_token="")
    done = client.get("/api/oauth/youtube/callback", params={"state": query2["state"][0], "code": "c2"},
                      follow_redirects=False)
    assert "oauth_status=ok" in done.headers["location"]
    assert O.load_tokens(store, account["id"])["refresh_token"] == "rt-google"


def test_callback_without_the_browser_cookie_is_refused(api):
    client, store, fake = api
    account = store.upsert_account("youtube", "main", YT_COOKIE)
    O.save_config(store, "youtube", {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET})
    started = client.post(f"/api/accounts/{account['id']}/oauth/start", json={})
    state = parse_qs(urlsplit(started.json()["auth_url"]).query)["state"][0]
    client.cookies.clear()
    res = client.get("/api/oauth/youtube/callback", params={"state": state, "code": "c"}, follow_redirects=False)
    assert "oauth_status=error" in res.headers["location"] and fake.calls == []


def test_consent_denied_returns_to_accounts(api):
    client, store, _fake = api
    res = client.get("/api/oauth/youtube/callback", params={"error": "access_denied", "state": "x"},
                     follow_redirects=False)
    assert res.status_code == 303 and "oauth_status=error" in res.headers["location"]


def test_tiktok_connect_uses_pkce_hex_challenge(api):
    client, store, fake = api
    account = store.upsert_account("tiktok", "tt", "sessionid=abc")
    O.save_config(store, "tiktok", {"client_key": TT_KEY, "client_secret": TT_SECRET})
    started = client.post(f"/api/accounts/{account['id']}/oauth/start", json={})
    query = parse_qs(urlsplit(started.json()["auth_url"]).query)
    assert query["scope"] == ["user.info.basic,video.upload"] and query["code_challenge_method"] == ["S256"]
    challenge = query["code_challenge"][0]
    seen = {}

    def token(request):
        form = parse_qs(request.content.decode())
        seen.update(form)
        return httpx.Response(200, json={"access_token": "act.1", "refresh_token": "rft.1", "expires_in": 7200,
                                         "refresh_expires_in": 15552000, "open_id": "open-1",
                                         "scope": "user.info.basic,video.upload"})

    fake.on("POST", tiktok_inbox.TOKEN_URL, token)
    fake.on("GET", tiktok_inbox.USER_INFO_URL, httpx.Response(200, json={
        "data": {"user": {"open_id": "open-1", "display_name": "Ник"}}}))
    res = client.get("/api/oauth/tiktok/callback", params={"state": query["state"][0], "code": "tt-code"},
                     follow_redirects=False)
    assert "oauth_status=ok" in res.headers["location"], res.headers["location"]
    verifier = seen["code_verifier"][0]
    assert hashlib.sha256(verifier.encode()).hexdigest() == challenge
    acc = store.get_account(account["id"])
    assert acc["oauth_remote_id"] == "open-1" and acc["oauth_remote_name"] == "Ник"
    assert acc["publish_method"] in ("", "cookies")  # способ не переключали — прежний


# --------------------------------------------------------------------------- #
# Токены
# --------------------------------------------------------------------------- #


def test_expired_token_is_refreshed_and_invalid_grant_marks_revoked_once(tmp_path, monkeypatch, fake):
    store = _store(tmp_path, monkeypatch)
    O.save_config(store, "youtube", {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET})
    acc = store.upsert_account("youtube", "main", YT_COOKIE)
    _connect(store, acc["id"], expires_at=time.time() - 10)
    fake.on("POST", youtube_api.TOKEN_URL, httpx.Response(200, json={"access_token": "at-2", "expires_in": 3600}))
    assert O.access_token(store, acc["id"], youtube_api.make_refresher(store)) == "at-2"
    assert O.load_tokens(store, acc["id"])["refresh_token"] == "rt-1"  # Google не прислал новый — прежний
    # Свежий — без запроса.
    assert O.access_token(store, acc["id"], youtube_api.make_refresher(store)) == "at-2"
    assert fake.count(youtube_api.TOKEN_URL) == 1

    alerts = []
    monkeypatch.setattr(O, "_send_alert", lambda _store, text: alerts.append(text) or True)
    fake.on("POST", youtube_api.TOKEN_URL, httpx.Response(400, json={"error": "invalid_grant",
                                                                      "error_description": "Token has been expired"}))
    for _ in range(2):
        with pytest.raises(O.TokenRevoked):
            O.access_token(store, acc["id"], youtube_api.make_refresher(store), force=True)
    after = store.get_account(acc["id"])
    assert after["oauth_state"] == "revoked" and after["oauth_connected"] is False
    assert len(alerts) == 1 and "переподключите" in alerts[0]
    assert fake.count(youtube_api.TOKEN_URL) == 2  # второй раз — без запроса: отозван


def test_tiktok_refresh_rotation_is_atomic_under_concurrency(tmp_path, monkeypatch, fake):
    store = _store(tmp_path, monkeypatch)
    O.save_config(store, "tiktok", {"client_key": TT_KEY, "client_secret": TT_SECRET})
    acc = store.upsert_account("tiktok", "tt", "sessionid=abc")
    _connect(store, acc["id"], platform="tiktok", expires_at=time.time() - 10, refresh_token="rft.old")
    used = []

    def token(request):
        form = parse_qs(request.content.decode())
        used.append(form["refresh_token"][0])
        time.sleep(0.05)
        if form["refresh_token"][0] != "rft.old":
            return httpx.Response(200, json={"error": "invalid_grant", "error_description": "refresh_token invalid"})
        return httpx.Response(200, json={"access_token": "act.new", "refresh_token": "rft.new", "expires_in": 7200})

    fake.on("POST", tiktok_inbox.TOKEN_URL, token)
    results, errors = [], []

    def worker():
        try:
            results.append(O.access_token(store, acc["id"], tiktok_inbox.make_refresher(store)))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [] and results == ["act.new"] * 6
    assert used == ["rft.old"]  # старый refresh — ровно один раз
    assert O.load_tokens(store, acc["id"])["refresh_token"] == "rft.new"


def test_one_channel_connects_to_one_account_only(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    first = store.upsert_account("youtube", "a", YT_COOKIE)
    second = store.upsert_account("youtube", "b", YT_COOKIE)
    O.save_connection(store, first["id"], {"refresh_token": "r"}, "UCsame", "Канал", "")
    with pytest.raises(O.OfficialApiError, match="«a»"):
        O.save_connection(store, second["id"], {"refresh_token": "r2"}, "UCsame", "Канал", "")
    O.disconnect(store, first["id"])
    assert O.save_connection(store, second["id"], {"refresh_token": "r2"}, "UCsame", "Канал", "")["oauth_connected"]


def test_concurrent_reconnect_wins_over_a_stale_refresh(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    acc = store.upsert_account("tiktok", "tt", "sessionid=abc")
    _connect(store, acc["id"], platform="tiktok", expires_at=0, refresh_token="rft.old")

    def refresher(_tokens):
        # Пока шло обновление, владелец переподключил аккаунт.
        _connect(store, acc["id"], platform="tiktok", access_token="act.reconnected", refresh_token="rft.reconnected")
        return {"access_token": "act.stale", "refresh_token": "rft.stale", "expires_at": time.time() + 7200}

    assert O.access_token(store, acc["id"], refresher) == "act.reconnected"
    assert O.load_tokens(store, acc["id"])["refresh_token"] == "rft.reconnected"


# --------------------------------------------------------------------------- #
# Загрузка YouTube кусками
# --------------------------------------------------------------------------- #


def _resumable_routes(fake, total, fail_once_at=None):
    received = bytearray()
    state = {"failed": False}
    session = "https://www.googleapis.com/upload/youtube/v3/videos/session-1"

    def start(request):
        meta = json.loads(request.content)
        assert meta["status"]["selfDeclaredMadeForKids"] is False
        assert request.headers["x-upload-content-length"] == str(total)
        return httpx.Response(200, headers={"Location": session + "?upload_id=xyz"})

    def put(request):
        rng = request.headers["content-range"]
        if rng.startswith("bytes */"):
            if not received:
                return httpx.Response(308)
            return httpx.Response(308, headers={"Range": f"bytes=0-{len(received) - 1}"})
        start_b = int(rng.split()[1].split("-")[0])
        if fail_once_at is not None and start_b == fail_once_at and not state["failed"]:
            state["failed"] = True
            return httpx.Response(503)
        assert start_b == len(received), (start_b, len(received))
        received.extend(request.content)
        if len(received) >= total:
            return httpx.Response(200, json={"id": "VID123", "status": {"privacyStatus": "public"}})
        return httpx.Response(308, headers={"Range": f"bytes=0-{len(received) - 1}"})

    fake.on("POST", youtube_api.UPLOAD_URL, start)
    fake.on("PUT", session, put)
    return received


def test_resumable_upload_sends_256k_aligned_chunks_and_resumes_after_5xx(tmp_path, fake):
    total = 600 * 1024
    path = tmp_path / "v.mp4"
    payload = bytes(range(256)) * (total // 256)
    path.write_bytes(payload)
    received = _resumable_routes(fake, total, fail_once_at=256 * 1024)
    meta = youtube_api.video_resource("Заголовок #shorts #котики", "Описание #мемы", "public", synthetic=True)
    with fake.client() as http:
        video = youtube_api.resumable_upload(http, "at", path, meta, chunk_size=300 * 1024)
    assert video["id"] == "VID123" and bytes(received) == payload
    ranges = [r.headers["content-range"] for r in fake.calls if r.method == "PUT"]
    assert ranges == ["bytes 0-262143/614400", "bytes 262144-524287/614400", "bytes */614400",
                      "bytes 262144-524287/614400", "bytes 524288-614399/614400"]
    assert meta["status"]["containsSyntheticMedia"] is True
    assert meta["snippet"]["tags"] == ["котики", "мемы"]


def test_upload_gives_up_with_maybe_posted_after_the_last_chunk(tmp_path, fake):
    path = tmp_path / "v.mp4"
    path.write_bytes(b"x" * 1000)
    session = "https://www.googleapis.com/upload/youtube/v3/videos/s"
    fake.on("POST", youtube_api.UPLOAD_URL, httpx.Response(200, headers={"Location": session}))
    fake.on("PUT", session, httpx.Response(503))
    with fake.client() as http, pytest.raises(youtube_api.UploadError) as err:
        youtube_api.resumable_upload(http, "at", path, {}, max_retries=2)
    assert err.value.maybe_posted


def test_quota_error_is_explained(tmp_path, fake):
    path = tmp_path / "v.mp4"
    path.write_bytes(b"x" * 10)
    fake.on("POST", youtube_api.UPLOAD_URL, httpx.Response(403, json={
        "error": {"code": 403, "message": "quota", "errors": [{"reason": "quotaExceeded"}]}}))
    with fake.client() as http, pytest.raises(youtube_api.UploadError) as err:
        youtube_api.resumable_upload(http, "at", path, {})
    assert "квота" in str(err.value)


# --------------------------------------------------------------------------- #
# Выбор способа у аккаунта: cookie-пути не тронуты
# --------------------------------------------------------------------------- #


def _run_job(store, tmp_path, account_ids, title="Ролик", description="Текст #тег", privacy="unlisted"):
    source = tmp_path / "video.mp4"
    source.write_bytes(b"v" * 4096)
    with source.open("rb") as fileobj:
        job = store.create_job(fileobj, "video.mp4", title, description, account_ids, privacy, True)
    assert JobWorker(store).process_once()
    return store.get_job(job["id"])


def test_worker_picks_official_or_cookie_path_per_account(tmp_path, monkeypatch, fake):
    monkeypatch.setattr(settings, "provider_mode", "real")
    store = _store(tmp_path, monkeypatch)
    O.save_config(store, "youtube", {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET})
    api_acc = store.upsert_account("youtube", "api", YT_COOKIE)
    _connect(store, api_acc["id"])
    O.set_method(store, api_acc["id"], "api")
    cookie_acc = store.upsert_account("youtube", "cookie", YT_COOKIE)
    _connect(store, cookie_acc["id"])  # подключён, но способ прежний — cookie
    tt = store.upsert_account("tiktok", "tt", "sessionid=abc")
    cookie_calls = []

    class Recorder:
        def __init__(self, platform):
            self.platform = platform

        def upload(self, **kwargs):
            cookie_calls.append((self.platform, kwargs["account_label"], bool(kwargs["cookies"])))
            return ProviderResult(status="succeeded", remote_id="c1", remote_url="https://example.invalid/c1")

    monkeypatch.setattr("app.worker.get_provider", Recorder)
    keepalive = []
    monkeypatch.setattr("app.worker.session_keepalive.before_upload",
                        lambda _store, account_id: keepalive.append(account_id))
    _resumable_routes(fake, 4096)
    done = _run_job(store, tmp_path, [api_acc["id"], cookie_acc["id"], tt["id"]], privacy="public")
    by_label = {t["account_label"]: t for t in done["targets"]}
    assert by_label["api"]["status"] == "succeeded" and by_label["api"]["remote_url"] == "https://youtu.be/VID123"
    assert json.loads(by_label["api"]["response_json"])["method"] == "api"
    assert sorted(cookie_calls) == [("tiktok", "tt", True), ("youtube", "cookie", True)]
    assert api_acc["id"] not in keepalive and cookie_acc["id"] in keepalive
    start = next(r for r in fake.calls if r.method == "POST" and str(r.url).startswith(youtube_api.UPLOAD_URL))
    assert json.loads(start.content)["status"]["privacyStatus"] == "public"


def test_mock_mode_never_uses_official_providers(tmp_path, monkeypatch, fake):
    monkeypatch.setattr(settings, "provider_mode", "mock")
    store = _store(tmp_path, monkeypatch)
    acc = store.upsert_account("youtube", "api", YT_COOKIE)
    _connect(store, acc["id"])
    O.set_method(store, acc["id"], "api")
    done = _run_job(store, tmp_path, [acc["id"]])
    assert done["targets"][0]["status"] == "succeeded" and fake.calls == []


def test_method_requires_connection_and_cookie_fallback_requires_cookies(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    acc = store.upsert_account("youtube", "main", YT_COOKIE)
    with pytest.raises(ValueError):
        O.set_method(store, acc["id"], "api")
    with pytest.raises(ValueError):
        O.set_method(store, acc["id"], "inbox")  # не для YouTube
    only_api = O.create_account(store, "youtube", "api-only")
    assert only_api["publish_method"] == "api" and only_api["keepalive"] is False
    with pytest.raises(ValueError):
        O.set_method(store, only_api["id"], "cookies")
    _connect(store, acc["id"])
    assert O.set_method(store, acc["id"], "api")["publish_method"] == "api"
    assert O.disconnect(store, acc["id"])["publish_method"] == "cookies"


def test_revoked_token_fails_the_post_without_cookie_reauth_alert(tmp_path, monkeypatch, fake):
    monkeypatch.setattr(settings, "provider_mode", "real")
    store = _store(tmp_path, monkeypatch)
    O.save_config(store, "youtube", {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET})
    acc = store.upsert_account("youtube", "api", YT_COOKIE)
    _connect(store, acc["id"], expires_at=0)
    O.set_method(store, acc["id"], "api")
    monkeypatch.setattr(O, "_send_alert", lambda _store, _text: True)
    fake.on("POST", youtube_api.TOKEN_URL, httpx.Response(400, json={"error": "invalid_grant"}))
    done = _run_job(store, tmp_path, [acc["id"]])
    target = done["targets"][0]
    assert target["status"] == "failed" and "переподключите" in target["error"]
    after = store.get_account(acc["id"])
    assert after["oauth_state"] == "revoked" and after["session_state"] == ""  # вход по cookie не трогали


# --------------------------------------------------------------------------- #
# TikTok «во входящие»
# --------------------------------------------------------------------------- #


def test_chunk_plan_follows_tiktok_rules():
    mib = 1024 * 1024
    assert tiktok_inbox.chunk_plan(3 * mib) == (3 * mib, 1)
    assert tiktok_inbox.chunk_plan(64 * mib) == (64 * mib, 1)
    chunk, count = tiktok_inbox.chunk_plan(105 * mib)
    assert chunk == 10 * mib and count == 10  # последний кусок забирает 15 МиБ
    ranges = tiktok_inbox._ranges(105 * mib, chunk, count)
    assert ranges[-1] == (90 * mib, 105 * mib - 1)


def test_inbox_upload_through_worker_sends_caption_to_owner(tmp_path, monkeypatch, fake):
    monkeypatch.setattr(settings, "provider_mode", "real")
    monkeypatch.setattr(tiktok_inbox, "MAX_SINGLE", 1024)
    monkeypatch.setattr(tiktok_inbox, "MIN_CHUNK", 1)
    monkeypatch.setattr(tiktok_inbox, "CHUNK_SIZE", 1500)
    store = _store(tmp_path, monkeypatch)
    acc = store.upsert_account("tiktok", "tt", "sessionid=abc")
    _connect(store, acc["id"], platform="tiktok")
    O.set_method(store, acc["id"], "inbox")
    notes = []
    monkeypatch.setattr(tiktok_inbox, "_notify_owner", lambda _store, text: notes.append(text) or True)
    upload_url = "https://open-upload.tiktokapis.com/video/?upload_id=1"

    def init(request):
        info = json.loads(request.content)["source_info"]
        assert info == {"source": "FILE_UPLOAD", "video_size": 4096, "chunk_size": 1500, "total_chunk_count": 2}
        return httpx.Response(200, json={"data": {"publish_id": "v_inbox_file~1", "upload_url": upload_url},
                                         "error": {"code": "ok"}})

    def put(request):
        rng = request.headers["content-range"]
        return httpx.Response(201 if rng.endswith("4095/4096") else 206)

    polls = iter(["PROCESSING_UPLOAD", "SEND_TO_USER_INBOX"])
    fake.on("POST", tiktok_inbox.INIT_URL, init)
    fake.on("PUT", upload_url.split("?")[0], put)
    fake.on("POST", tiktok_inbox.STATUS_URL, lambda _r: httpx.Response(200, json={"data": {"status": next(polls)}}))
    done = _run_job(store, tmp_path, [acc["id"]], title="Смешно", description="#мем <b>",
                    privacy="public")
    target = done["targets"][0]
    assert target["status"] == "succeeded", target["error"]
    response = json.loads(target["response_json"])
    assert response["inbox"] is True and response["publish_id"] == "v_inbox_file~1"
    ranges = [r.headers["content-range"] for r in fake.calls if r.method == "PUT"]
    assert ranges == ["bytes 0-1499/4096", "bytes 1500-4095/4096"]
    assert len(notes) == 1 and "24 часов" in notes[0]
    assert '<pre><code class="language-text">Смешно\n\n#мем &lt;b&gt;</code></pre>' in notes[0]


def test_inbox_pending_limit_is_a_clear_error(tmp_path, monkeypatch, fake):
    store = _store(tmp_path, monkeypatch)
    acc = store.upsert_account("tiktok", "tt", "sessionid=abc")
    _connect(store, acc["id"], platform="tiktok")
    fake.on("POST", tiktok_inbox.INIT_URL, httpx.Response(403, json={
        "error": {"code": "spam_risk_too_many_pending_share", "message": "pending"}}))
    path = tmp_path / "v.mp4"
    path.write_bytes(b"v" * 100)
    result = tiktok_inbox.TikTokInboxProvider(store, acc["id"]).upload(
        file_path=path, title="t", description="", account_label="tt")
    assert result.status == "failed" and "5 неопубликованных" in result.error


# --------------------------------------------------------------------------- #
# Публичные страницы и статистика
# --------------------------------------------------------------------------- #


def test_legal_pages_are_public(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as app_main

    monkeypatch.setattr(settings, "auth_enabled", True)
    client = TestClient(app_main.app)
    for path in ("/legal/terms", "/legal/privacy"):
        res = client.get(path, follow_redirects=False)
        assert res.status_code == 200 and "личный инструмент" in res.text and "personal tool" in res.text
    assert client.get("/api/settings/official-api", follow_redirects=False).status_code == 401


def test_youtube_stats_come_from_api_when_connected(tmp_path, monkeypatch, fake):
    from app import platform_stats

    store = _store(tmp_path, monkeypatch)
    O.save_config(store, "youtube", {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET})
    acc = store.upsert_account("youtube", "api", YT_COOKIE)
    _connect(store, acc["id"])
    fake.on("GET", f"{youtube_api.API}/videos", httpx.Response(200, json={
        "items": [{"statistics": {"viewCount": "120", "likeCount": "7", "commentCount": "2"}}]}))
    fake.on("GET", youtube_api.ANALYTICS_URL, httpx.Response(200, json={
        "columnHeaders": [{"name": "views"}, {"name": "shares"}, {"name": "averageViewPercentage"}],
        "rows": [[118, 3, 64.5]]}))
    target = {"account_id": acc["id"], "remote_id": "VID", "remote_url": "https://youtu.be/VID",
              "finished_at": "2026-11-29 10:00:00"}
    monkeypatch.setattr(platform_stats, "fetch_ytdlp_stats", lambda *_a, **_k: pytest.fail("fallback must not run"))
    stats = platform_stats._fetch_one(store, target, {})
    assert stats["views"] == 120 and stats["shares"] == 3 and stats["avg_retention"] == 0.645

    # API лёг — запасной путь yt-dlp.
    fake.on("GET", f"{youtube_api.API}/videos", httpx.Response(500))
    monkeypatch.setattr(platform_stats, "fetch_ytdlp_stats", lambda *_a, **_k: {"views": 5})
    assert platform_stats._fetch_one(store, target, {}) == {"views": 5}
