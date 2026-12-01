"""Личный режим Google (Personal mode) для YouTube: файл ключа «для компьютера», вход через вставленный адрес
``http://127.0.0.1:8765/?code=…&state=…``, state/PKCE и понятные ошибки. Веб-вход не меняется (test_official_api.py).

В сеть — никогда: ``official_api.http_client`` подменён на ``httpx.MockTransport``."""

from __future__ import annotations

import base64
import hashlib
import json
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest

from app import official_api as O
from app import youtube_personal as YP
from app.providers import youtube_api
from test_official_api import CLIENT_ID, CLIENT_SECRET, YT_COOKIE, FakeHttp

DESKTOP_JSON = json.dumps({"installed": {
    "client_id": CLIENT_ID, "project_id": "vvf-personal", "auth_uri": "https://accounts.google.com/o/oauth2/auth",
    "token_uri": "https://oauth2.googleapis.com/token", "client_secret": CLIENT_SECRET,
    "redirect_uris": ["http://localhost"]}})
CHANNEL = {"id": "UCowner000000000000000000", "snippet": {"title": "Мой канал", "customUrl": "@mychannel"}}


@pytest.fixture
def fake(monkeypatch):
    http = FakeHttp()
    monkeypatch.setattr(O, "http_client", http.client)
    return http


@pytest.fixture
def api(tmp_path, monkeypatch, fake):
    from test_api_pipeline import _client

    client, store = _client(tmp_path, monkeypatch)
    O.save_public_url(store, "http://testserver")
    return client, store, fake


# --------------------------------------------------------------------------- #
# Файл ключа и ссылка на личный режим
# --------------------------------------------------------------------------- #


@pytest.fixture(autouse=True)
def _public_url_env(monkeypatch):
    monkeypatch.setenv("VVF_PUBLIC_URL", "https://vvf.example")


def test_client_json_desktop_and_web_are_parsed():
    assert YP.parse_client_json(DESKTOP_JSON) == {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
                                                  "client_type": "desktop"}
    web = json.dumps({"web": {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}})
    assert YP.parse_client_json(web)["client_type"] == "web"
    # Обрывок без обёртки — тоже годится, тип тогда выбирают руками.
    bare = json.dumps({"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET})
    assert YP.parse_client_json(bare)["client_type"] == ""


@pytest.mark.parametrize("raw, word", [
    ("", "пусто"),
    ("{not json " + CLIENT_SECRET, "не JSON"),
    (json.dumps({"installed": {"client_id": "abc", "client_secret": CLIENT_SECRET}}), "client_id"),
    (json.dumps({"installed": {"client_id": CLIENT_ID}}), "client_secret"),
    (json.dumps([1, 2]), "объект"),
])
def test_bad_client_json_is_explained_without_the_secret(raw, word):
    with pytest.raises(ValueError) as err:
        YP.parse_client_json(raw)
    assert word in str(err.value) and CLIENT_SECRET not in str(err.value)


def test_client_json_is_stored_encrypted_and_switches_to_desktop(api):
    client, store, _fake = api
    res = client.put("/api/settings/official-api/youtube", json={"client_json": DESKTOP_JSON})
    assert res.status_code == 200, res.text
    body = res.json()["youtube"]
    assert body["configured"] and body["client_type"] == "desktop"
    assert CLIENT_SECRET not in res.text and CLIENT_ID not in res.text
    assert body["desktop_redirect_uri"] == "http://127.0.0.1:8765/"
    raw = store.db.query_one("SELECT value_json, encrypted FROM app_settings WHERE key = ?", (O.CONFIG_KEYS["youtube"],))
    assert raw["encrypted"] == 1 and CLIENT_SECRET not in raw["value_json"]
    assert O.client_credentials(store, "youtube") == (CLIENT_ID, CLIENT_SECRET)
    # Ссылка на личный режим: имена параметров как у gogcli (#1360), плюс простой адрес и библиотека API.
    link = urlsplit(body["personal_deep_link"])
    assert f"{link.scheme}://{link.netloc}{link.path}" == YP.PERSONAL_URL == body["personal_url"]
    query = parse_qs(link.query)
    assert query["clientType"] == ["desktop"]
    assert query["apis"] == ["youtube.googleapis.com,youtubeanalytics.googleapis.com"]
    assert [a["url"].rsplit("/", 1)[1] for a in body["api_library"]] == list(YP.PERSONAL_APIS)
    # Тип можно сменить и без новых ключей; плохой — отказ.
    assert client.put("/api/settings/official-api/youtube", json={"client_type": "web"}).json()["youtube"][
        "client_type"] == "web"
    assert client.put("/api/settings/official-api/youtube", json={"client_type": "tv"}).status_code == 422
    bad = client.put("/api/settings/official-api/youtube", json={"client_json": "{oops"})
    assert bad.status_code == 400 and "не JSON" in bad.json()["detail"]


# --------------------------------------------------------------------------- #
# Вставленный адрес
# --------------------------------------------------------------------------- #


def test_pasted_address_variants():
    full = YP.parse_pasted("http://127.0.0.1:8765/?state=S1&code=4/0AbC&scope=x")
    assert (full["code"], full["state"], full["error"]) == ("4/0AbC", "S1", "")
    assert YP.parse_pasted("127.0.0.1:8765/?code=C&state=S")["code"] == "C"
    assert YP.parse_pasted("  state=S&code=C  ")["state"] == "S"
    assert YP.parse_pasted("http://localhost:8765/?error=access_denied&state=S")["error"] == "access_denied"
    with pytest.raises(O.OfficialApiError, match="127.0.0.1"):
        YP.parse_pasted("https://vvf.example/api/oauth/youtube/callback?code=C&state=S")
    with pytest.raises(O.OfficialApiError, match="нет кода"):
        YP.parse_pasted("http://127.0.0.1:8765/")
    with pytest.raises(O.OfficialApiError, match="целиком"):
        YP.parse_pasted("")


# --------------------------------------------------------------------------- #
# Вход «для компьютера» целиком
# --------------------------------------------------------------------------- #


def _desktop(client, store, handle: str = ""):
    O.save_config(store, "youtube", {"client_json": DESKTOP_JSON})
    account = store.upsert_account("youtube", "main", YT_COOKIE)
    if handle:
        store.set_account_channel(account["id"], handle)
    started = client.post(f"/api/accounts/{account['id']}/oauth/start", json={"use_method": True})
    assert started.status_code == 200, started.text
    body = started.json()
    assert body["mode"] == "desktop" and body["redirect_uri"] == YP.LOOPBACK_REDIRECT
    query = parse_qs(urlsplit(body["auth_url"]).query)
    assert query["redirect_uri"] == [YP.LOOPBACK_REDIRECT] and query["code_challenge_method"] == ["S256"]
    assert query["access_type"] == ["offline"] and set(query["scope"][0].split()) == set(youtube_api.SCOPES)
    return account, query["state"][0], query["code_challenge"][0]


def _google(fake, challenge: str, token_error: dict | None = None, channels: list | None = None):
    def token(request):
        form = parse_qs(request.content.decode())
        assert form["grant_type"] == ["authorization_code"] and form["redirect_uri"] == [YP.LOOPBACK_REDIRECT]
        assert form["client_secret"] == [CLIENT_SECRET] and form["code"] == ["4/0code"]
        verifier = form["code_verifier"][0]
        digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        assert digest == challenge, "PKCE: verifier не от этого challenge"
        if token_error:
            return httpx.Response(400, json=token_error)
        return httpx.Response(200, json={"access_token": "at-d", "refresh_token": "rt-d", "expires_in": 3599,
                                         "scope": " ".join(youtube_api.SCOPES)})

    fake.on("POST", youtube_api.TOKEN_URL, token)
    fake.on("GET", f"{youtube_api.API}/channels",
            httpx.Response(200, json={"items": [CHANNEL] if channels is None else channels}))


def _paste(client, **params):
    return client.post("/api/oauth/youtube/desktop", json={"url": f"{YP.LOOPBACK_REDIRECT}?{urlencode(params)}"})


def test_desktop_flow_paste_address_connects_like_the_web_flow(api):
    client, store, fake = api
    account, state, challenge = _desktop(client, store)
    _google(fake, challenge)
    res = _paste(client, state=state, code="4/0code", scope=" ".join(youtube_api.SCOPES))
    assert res.status_code == 200, res.text
    assert res.json()["message"] == "Подключено: Мой канал" and "rt-d" not in res.text
    acc = store.get_account(account["id"])
    assert acc["oauth_connected"] and acc["oauth_remote_id"] == CHANNEL["id"] and acc["publish_method"] == "api"
    assert O.load_tokens(store, account["id"])["refresh_token"] == "rt-d"
    # Адрес одноразовый: второй раз — отказ, в Google не идём.
    calls = len(fake.calls)
    again = _paste(client, state=state, code="4/0code")
    assert again.status_code == 400 and len(fake.calls) == calls


def test_desktop_state_mismatch_is_refused_without_calling_google(api):
    client, store, fake = api
    _account, _state, _challenge = _desktop(client, store)
    res = _paste(client, state="forged", code="4/0code")
    assert res.status_code == 400 and "state не совпал" in res.json()["detail"]
    assert fake.calls == []
    client.cookies.clear()
    other = _paste(client, state=_state, code="4/0code")
    assert other.status_code == 400 and "другом браузере" in other.json()["detail"] and fake.calls == []


def test_desktop_wrong_google_account_and_denied_consent(api):
    client, store, fake = api
    _account, state, _challenge = _desktop(client, store)
    res = _paste(client, state=state, error="client_user_mismatch")
    assert res.status_code == 400 and "создал" in res.json()["detail"] and fake.calls == []
    # Тот же вход уже погашен — нужно начать заново.
    _account, state2, challenge2 = _desktop(client, store)
    _google(fake, challenge2, token_error={"error": "client_user_mismatch"})
    res2 = _paste(client, state=state2, code="4/0code")
    assert res2.status_code == 400 and "client_user_mismatch" in res2.json()["detail"]
    _account, state3, _c3 = _desktop(client, store)
    denied = _paste(client, state=state3, error="access_denied")
    assert denied.status_code == 400 and "отменён" in denied.json()["detail"]


def test_desktop_expired_or_used_code_is_explained(api):
    client, store, fake = api
    account, state, challenge = _desktop(client, store)
    _google(fake, challenge, token_error={"error": "invalid_grant", "error_description": "Bad Request"})
    res = _paste(client, state=state, code="4/0code")
    assert res.status_code == 400 and "Код входа не подошёл" in res.json()["detail"]
    acc = store.get_account(account["id"])
    assert not acc["oauth_connected"] and acc["oauth_state"] != "revoked"  # это не отзыв доступа


def test_desktop_expected_channel_missing_suggests_the_web_route(api):
    client, store, fake = api
    account, state, challenge = _desktop(client, store, handle="UCbrand00000000000000000")
    _google(fake, challenge)
    res = _paste(client, state=state, code="4/0code")
    assert res.status_code == 400
    detail = res.json()["detail"]
    assert "UCbrand00000000000000000" in detail and "веб-ключ" in detail
    assert not store.get_account(account["id"])["oauth_connected"]
    # Канала у входа нет совсем — тоже совет про бренд-каналы.
    _acc, state2, challenge2 = _desktop(client, store)
    store.set_account_channel(account["id"], "")
    _google(fake, challenge2, channels=[])
    none = _paste(client, state=state2, code="4/0code")
    assert none.status_code == 400 and "бренд" in none.json()["detail"]


def test_desktop_channel_by_handle_matches():
    assert YP.channel_matches("@MyChannel", {"id": "UC1", "title": "x", "handle": "@mychannel"})
    assert YP.channel_matches("", {"id": "UC1"})
    assert not YP.channel_matches("UC2", {"id": "UC1"})
    assert YP.channel_matches("Мой канал", {"id": "UC1", "title": "мой канал"})


def test_web_client_keeps_the_service_callback(api):
    client, store, _fake = api
    O.save_config(store, "youtube", {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET})
    account = store.upsert_account("youtube", "main", YT_COOKIE)
    body = client.post(f"/api/accounts/{account['id']}/oauth/start", json={}).json()
    assert body["mode"] == "web" and body["redirect_uri"] == "http://testserver/api/oauth/youtube/callback"
    assert "code_challenge" not in parse_qs(urlsplit(body["auth_url"]).query)
