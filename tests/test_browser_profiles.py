"""Тесты менеджера браузерных профилей: хранилище, шифрование прокси, автопорты и локальный прокси-мост."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from app.browser_profiles import BrowserProfileStore, CDP_PORT_START
from app.crypto import CookieCipher
from app.db import Database
from app.store import AppStore


def _make_store(tmp_path: Path) -> AppStore:
    db = Database(tmp_path / "test.sqlite")
    cipher = CookieCipher(tmp_path / "secret.key")
    return AppStore(db, cipher)


def test_profile_crud_and_proxy_encryption(tmp_path: Path):
    store = _make_store(tmp_path)
    ps = BrowserProfileStore(store)

    p1 = ps.create_profile(name="TikTok Main", browser="fingerprint-chromium", proxy_url="user1:pass99:1.2.3.4:8080")
    assert p1["cdp_port"] == CDP_PORT_START
    assert p1["proxy_mode"] == "custom"
    assert "pass99" not in p1["proxy_display"]
    assert "1.2.3.4:8080" in p1["proxy_display"]
    assert ps.resolve_proxy_url(p1["id"]) == "http://user1:pass99@1.2.3.4:8080"

    # Второй профиль автоматически получает следующий порт CDP и другой seed
    p2 = ps.create_profile(name="YT Reserve", browser="chrome", proxy_mode="direct")
    assert p2["cdp_port"] == CDP_PORT_START + 1
    assert p2["fingerprint_seed"] != p1["fingerprint_seed"]
    assert ps.resolve_proxy_url(p2["id"]) == ""

    # Конфликт порта отклоняется
    with pytest.raises(ValueError, match="уже закреплён"):
        ps.create_profile(name="DupPort", cdp_port=p1["cdp_port"], proxy_mode="direct")

    # Обновление на SOCKS5 с паролем
    u = ps.update_profile(p2["id"], proxy_url="socks5://alice:s3cr3t@5.6.7.8:1080")
    assert u["proxy_mode"] == "custom"
    assert "s3cr3t" not in u["proxy_display"]
    assert ps.resolve_proxy_url(p2["id"]) == "socks5://alice:s3cr3t@5.6.7.8:1080"

    ps.record_exit(p1["id"], "1.2.3.4", "NL", "Europe/Amsterdam")
    ps.record_warmup(p1["id"])
    refreshed = ps.get_profile(p1["id"])
    assert refreshed["last_exit_ip"] == "1.2.3.4"
    assert refreshed["last_exit_country"] == "NL"
    assert refreshed["warmed_at"] is not None

    ps.delete_profile(p2["id"])
    assert len(ps.list_profiles()) == 1


def test_local_proxy_bridge_injects_basic_auth():
    import browser_profiles_daemon as D

    captured: list[bytes] = []

    async def fake_upstream(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        head = await reader.readuntil(b"\r\n\r\n")
        captured.append(head)
        writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        await writer.drain()
        data = await reader.read(64)
        writer.write(b"ECHO:" + data)
        await writer.drain()
        writer.close()

    async def scenario():
        up_srv = await asyncio.start_server(fake_upstream, "127.0.0.1", 0)
        up_port = up_srv.sockets[0].getsockname()[1]
        bridge = D.LocalProxyBridge(f"http://demo:pw123@127.0.0.1:{up_port}", listen_port=0)
        local_port = await bridge.start()
        try:
            r, w = await asyncio.open_connection("127.0.0.1", local_port)
            w.write(b"CONNECT example.com:443 HTTP/1.1\r\nHost: example.com:443\r\n\r\n")
            await w.drain()
            resp = await r.readuntil(b"\r\n\r\n")
            assert b"200 Connection Established" in resp
            w.write(b"PING")
            await w.drain()
            echo = await r.read(32)
            assert echo == b"ECHO:PING"
            w.close()
        finally:
            await bridge.stop()
            up_srv.close()

    asyncio.run(scenario())
    assert captured and b"Proxy-Authorization: Basic ZGVtbzpwdzEyMw==" in captured[0]


def test_human_blocker_detection_and_publish_job_sync(tmp_path: Path):
    import browser_profile_publisher as PUB

    # YouTube login / 2FA / captcha
    assert "Google" in PUB.detect_human_blocker("youtube", "https://accounts.google.com/v3/signin", "")
    assert "капч" in PUB.detect_human_blocker("youtube", "https://studio.youtube.com/", "Verify to continue", False).lower()
    assert PUB.detect_human_blocker("youtube", "https://studio.youtube.com/channel/UC123", "Channel dashboard", False) == ""

    # TikTok login / captcha
    assert "TikTok" in PUB.detect_human_blocker("tiktok", "https://www.tiktok.com/login", "")
    assert "капч" in PUB.detect_human_blocker("tiktok", "https://www.tiktok.com/tiktokstudio/upload", "Drag the slider", True).lower()
    assert PUB.detect_human_blocker("tiktok", "https://www.tiktok.com/tiktokstudio/upload", "Upload video", False) == ""

    # DB publish job lifecycle + single alert on needs_human
    store = _make_store(tmp_path)
    ps = BrowserProfileStore(store)
    p = ps.create_profile(name="TestPub", proxy_mode="direct")
    j = ps.create_publish_job(
        profile_id=p["id"],
        daemon_job_id="abc123",
        platform="youtube",
        source_kind="host_path",
        source_id="",
        video_name="ep13.mp4",
        title="Test",
        description="Desc",
        visibility="unlisted",
        draft_only=True,
    )
    j1, newly1 = ps.sync_publish_job(j["id"], {"status": "needs_human", "step": "open_studio", "human_reason": "Вход в Google"})
    assert j1["status"] == "needs_human" and newly1 is True
    # Повторная синхронизация не должна слать дубль алерта
    j2, newly2 = ps.sync_publish_job(j["id"], {"status": "needs_human", "step": "open_studio", "human_reason": "Вход в Google"})
    assert j2["status"] == "needs_human" and newly2 is False
    j3, _ = ps.sync_publish_job(j["id"], {"status": "done", "step": "draft_ready", "published_url": "https://youtu.be/xyz"})
    assert j3["status"] == "done" and j3["published_url"] == "https://youtu.be/xyz"
