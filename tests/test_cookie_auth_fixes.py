"""Регрессионные тесты фиксов куки-сессий YouTube и TikTok."""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
import requests
from requests_auth_aws_sigv4 import AWSSigV4

from app import browser_login as BL
from app import google_rotation as GR
from app import session_keepalive as K
from app.crypto import CookieCipher
from app.db import Database
from app.providers import tiktok
from app.providers.base import ProviderResult
from app.settings import settings
from app.store import AppStore
from app.worker import JobWorker

ROOT = Path(__file__).resolve().parent.parent
PROXY = "http://user:s3cret@proxy.example:8080"
NOW = datetime(2026, 12, 5, 10, 0, 0)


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
    GR._yt_backoff.clear()
    return AppStore(db, CookieCipher(tmp_path / "secret.key"))


def test_browser_login_youtube_keeps_google_cookies_and_requires_youtube_login():
    # Только google.com без youtube.com — входа на YouTube ещё нет.
    only_google = BL._records("youtube", [
        {"name": "SID", "value": "g-sid", "domain": ".google.com"},
        {"name": "SAPISID", "value": "g-sap", "domain": ".google.com"},
    ])
    assert not BL.logged_in("youtube", only_google)

    # После входа на YouTube: сохраняются и youtube.com, и google.com (для RotateCookies), без partitioned и дублей.
    both = BL._records("youtube", [
        {"name": "SID", "value": "yt-old", "domain": ".youtube.com"},
        {"name": "SID", "value": "yt-new", "domain": ".youtube.com"},
        {"name": "SAPISID", "value": "yt-sap", "domain": ".youtube.com"},
        {"name": "SID", "value": "g-sid", "domain": ".google.com"},
        {"name": "__Secure-1PSID", "value": "g-1psid", "domain": ".google.com"},
        {"name": "CHIPS", "value": "skip", "domain": ".youtube.com", "partitionKey": {"topLevelSite": "https://a.test"}},
        {"name": "OTHER", "value": "skip", "domain": ".example.com"},
    ])
    assert BL.logged_in("youtube", both)
    assert GR.has_google_login(both)
    by_key = {(c.domain, c.name): c.value for c in both}
    assert by_key == {
        (".youtube.com", "SID"): "yt-new",
        (".youtube.com", "SAPISID"): "yt-sap",
        (".google.com", "SID"): "g-sid",
        (".google.com", "__Secure-1PSID"): "g-1psid",
    }


def test_upsert_and_browser_login_reset_gsession_and_suspect(store):
    acc = store.upsert_account("youtube", "yt", "SID=1; HSID=2; SSID=3; APISID=4; SAPISID=5", proxy_url=PROXY)
    store.db.execute(
        "UPDATE accounts SET session_state = 'needs_reauth', session_suspect_at = '2026-12-04 10:00:00', "
        "gsession_state = 'dead', gsession_reason = 'old', gsession_next_at = '2026-12-06 00:00:00', "
        "gsession_health_at = '2026-12-04 10:00:00' WHERE id = ?",
        (acc["id"],),
    )
    store.upsert_account("youtube", "yt", "SID=9; HSID=2; SSID=3; APISID=4; SAPISID=5", proxy_url=PROXY)
    row = dict(store.db.query_one("SELECT * FROM accounts WHERE id = ?", (acc["id"],)))
    assert row["gsession_state"] == "" and row["gsession_reason"] == ""
    assert row["gsession_next_at"] is None and row["gsession_health_at"] is None
    assert row["session_suspect_at"] is None

    store.db.execute(
        "UPDATE accounts SET gsession_state = 'warn', session_suspect_at = '2026-12-04 12:00:00' WHERE id = ?",
        (acc["id"],),
    )
    store.save_browser_login(acc["id"], BL._records("youtube", [
        {"name": n, "value": "v", "domain": ".youtube.com"} for n in ("SID", "HSID", "SSID", "APISID", "SAPISID")
    ]), "Mozilla/5.0 Chrome/156.0.0.0")
    row2 = dict(store.db.query_one("SELECT * FROM accounts WHERE id = ?", (acc["id"],)))
    assert row2["gsession_state"] == "" and row2["session_suspect_at"] is None


def test_google_rotation_backs_off_youtube_domain_on_429_and_sends_browser_headers(store, monkeypatch):
    jar = [
        {"name": n, "value": f"yt-{n}", "domain": ".youtube.com"}
        for n in ("SID", "HSID", "SSID", "APISID", "SAPISID")
    ] + [
        {"name": n, "value": f"g-{n}", "domain": ".google.com"}
        for n in ("SID", "HSID", "SSID", "APISID", "SAPISID", "__Secure-1PSID")
    ]
    acc = store.upsert_account("youtube", "yt429", json.dumps(jar), proxy_url=PROXY)
    calls: list[httpx.Request] = []
    yt_status = {"code": 429}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if str(request.url) == GR.ROTATE_URL:
            return httpx.Response(200, headers=[
                ("set-cookie", "__Secure-1PSIDTS=fresh1; domain=.google.com; path=/; Secure; HttpOnly")
            ], text=")]}'\n[]")
        return httpx.Response(yt_status["code"], text="")

    monkeypatch.setattr(GR, "http_client", lambda _proxy: httpx.Client(transport=httpx.MockTransport(handler)))

    res1 = GR.rotate_once(store, acc["id"])
    assert res1["kind"] == "ok"
    assert len(calls) == 2
    assert calls[0].headers["sec-fetch-site"] == "same-origin"
    assert calls[0].headers["referer"] == "https://accounts.google.com/"

    # Через 10 минут accounts.youtube.com пропускается (бэкофф 60 мин после 429).
    monkeypatch.setattr(GR, "now", lambda: NOW + timedelta(minutes=10))
    res2 = GR.rotate_once(store, acc["id"])
    assert res2["kind"] == "ok"
    assert len(calls) == 3  # только accounts.google.com

    # Через 65 минут пробуем снова и при 200 бэкофф снимается.
    yt_status["code"] = 200
    monkeypatch.setattr(GR, "now", lambda: NOW + timedelta(minutes=65))
    res3 = GR.rotate_once(store, acc["id"])
    assert res3["kind"] == "ok"
    assert len(calls) == 5
    assert acc["id"] not in GR._yt_backoff


def test_tiktok_cookie_value_picks_latest_and_aws_sigv4_headers():
    s = requests.Session()
    s.cookies.set("msToken", "old_val", domain=".tiktok.com", path="/")
    s.cookies.set("msToken", "fresh_val", domain="www.tiktok.com", path="/")
    assert tiktok._cookie_value(s, "msToken") == "fresh_val"
    assert tiktok._impersonate_for_ua("Mozilla/5.0 Firefox/157.0") == "firefox"
    assert tiktok._impersonate_for_ua("Mozilla/5.0 Chrome/156.0.0.0") == "chrome"

    aws = AWSSigV4("vod", region="ap-singapore-1", aws_access_key_id="AK", aws_secret_access_key="SK",
                   aws_session_token="ST")
    kwargs = {"auth": aws, "headers": {"User-Agent": "UA"}}
    tiktok._apply_callable_auth("GET", "https://www.tiktok.com/top/v1?Action=ApplyUploadInner", kwargs)
    assert "auth" not in kwargs
    low = {k.lower(): v for k, v in kwargs["headers"].items()}
    assert low["authorization"].startswith("AWS4-HMAC-SHA256 ")
    assert "x-amz-date" in low and low["x-amz-security-token"] == "ST"


@pytest.mark.skipif(not shutil.which(settings.node_bin), reason="нет node")
def test_tiktok_sign_script_sets_stealth_and_webrtc_flags(tmp_path, monkeypatch):
    (tmp_path / "index.js").write_text(
        "class Signer {\n"
        "  constructor(url, ua) { this.options = {headless: true, args: ['--no-sandbox']}; }\n"
        "  async init() { require('fs').writeFileSync(process.env.STUB_OUT, JSON.stringify(this.options)); }\n"
        "  async sign() { return {'x-bogus': 'xb', signature: 'sig'}; }\n"
        "  async navigator() { return {}; }\n"
        "  async close() {}\n"
        "}\nmodule.exports = Signer;\n",
        encoding="utf-8",
    )
    out = tmp_path / "opts.json"
    monkeypatch.setenv("STUB_OUT", str(out))
    proc = subprocess.run(
        [settings.node_bin, str(ROOT / "node" / "tiktok-sign.cjs"), str(tmp_path), "https://www.tiktok.com/", "UA"],
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    opts = json.loads(out.read_text(encoding="utf-8"))
    assert "--enable-automation" in opts["ignoreDefaultArgs"]
    assert "--disable-blink-features=AutomationControlled" in opts["args"]
    assert "--force-webrtc-ip-handling-policy=disable_non_proxied_udp" in opts["args"]


def test_account_slot_serializes_same_account_and_allows_reentry():
    order: list[str] = []
    entered = threading.Event()

    def worker():
        with K.account_slot(42):
            order.append("second")

    with K.account_slot(42):
        # Реентерабельность на том же потоке (worker → before_upload → visit) не вешает дедлок.
        with K.account_slot(42):
            order.append("first")
        t = threading.Thread(target=worker)
        t.start()
        time.sleep(0.05)
        assert order == ["first"]
        entered.set()
    t.join(timeout=2)
    assert order == ["first", "second"]


def test_worker_marks_tiktok_visited_after_successful_cookie_upload(store, tmp_path, monkeypatch):
    acc = store.upsert_account("tiktok", "tt", "sessionid=S1", proxy_url=PROXY)
    video = tmp_path / "v.mp4"
    video.write_bytes(b"0" * 64)
    with video.open("rb") as fh:
        store.create_job(fh, "v.mp4", "t", "", [acc["id"]], "public", True)

    class Provider:
        def __init__(self, platform):
            self.platform = platform

        def upload(self, **kwargs):
            return ProviderResult(status="succeeded", remote_id="123", remote_url="https://www.tiktok.com/@/video/123")

    monkeypatch.setattr("app.worker.get_provider", Provider)
    monkeypatch.setattr("app.worker.session_keepalive.before_upload", lambda *a, **k: None)
    assert JobWorker(store).process_once()
    row = dict(store.db.query_one("SELECT keepalive_at, keepalive_next_at FROM accounts WHERE id = ?", (acc["id"],)))
    assert row["keepalive_at"] and row["keepalive_next_at"]
