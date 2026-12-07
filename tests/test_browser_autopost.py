"""Тесты браузерного автопостинга: TOTP 2FA, очистка метаданных, детектор блокеров IG/TT/YT,
IP-Guard, шифрование автологина, дневной лимит и BrowserProfileProvider в JobWorker."""

from __future__ import annotations

from pathlib import Path
import pytest

from app import browser_profiles, official_api
from app.crypto import CookieCipher
from app.db import Database
from app.settings import settings
from app.store import AppStore
from tools.browser_profile_publisher import (
    build_strip_metadata_cmd,
    detect_human_blocker,
    generate_totp,
    is_login_wall,
)


def _make_store(tmp_path):
    db = Database(tmp_path / "bp.db")
    db.init()
    cipher = CookieCipher(tmp_path / "secret.key")
    return AppStore(db, cipher)


def test_totp_rfc6238_vector():
    # RFC 6238 SHA-1 test vector for ASCII "12345678901234567890" -> Base32 GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ
    secret = "GEZD GNBV GY3T QOJQ GEZD GNBV GY3T QOJQ"
    # T = 59s -> 287082 (6 digits of 94287082)
    assert generate_totp(secret, for_time=59, digits=6) == "287082"
    # T = 1111111109s -> 081804 (6 digits of 07081804)
    assert generate_totp(secret, for_time=1111111109, digits=6) == "081804"


def test_strip_metadata_cmd():
    cmd = build_strip_metadata_cmd("in.mp4", "out.mp4", "ffmpeg")
    assert "-map_metadata" in cmd
    assert "-1" in cmd
    assert "+bitexact" in cmd
    assert "-c" in cmd and "copy" in cmd


def test_human_blocker_detection_all_platforms():
    assert "капчу" in (detect_human_blocker("tiktok", "https://tiktok.com/upload", "", has_captcha_dom=True) or "").lower()
    assert "instagram" in (detect_human_blocker("instagram", "https://www.instagram.com/accounts/login/", "Log in") or "").lower()
    assert "challenge" in (detect_human_blocker("instagram", "https://www.instagram.com/challenge/123", "Confirm it's you") or "").lower()
    assert "2fa" in (detect_human_blocker("instagram", "https://www.instagram.com/", "Two-Factor Authentication") or "").lower()
    assert detect_human_blocker("instagram", "https://www.instagram.com/", "Create Post Reels") == ""
    assert is_login_wall("youtube", "https://accounts.google.com/v3/signin", "Sign in") is True
    assert is_login_wall("instagram", "https://www.instagram.com/accounts/login/", "Log in") is True


def test_ip_guard_credentials_and_daily_limit(tmp_path):
    store = _make_store(tmp_path)
    acc = store.create_browser_account("instagram", "MyReels")
    ps = browser_profiles.BrowserProfileStore(store)

    prof = ps.create_profile(
        name="IG Edge Profile",
        account_id=acc["id"],
        browser="edge",
        proxy_mode="direct",
        strict_ip_guard=True,
        daily_publish_limit=1,
        auto_switch_method=True,
    )
    assert prof["browser"] == "edge"
    assert prof["strict_ip_guard"] is True
    assert prof["daily_publish_limit"] == 1
    assert store.get_account(acc["id"])["publish_method"] == "browser_profile"

    # Первый выход автоматически закрепляет IP-Guard
    ps.record_exit(prof["id"], "1.2.3.4", "DE", "Europe/Berlin")
    p2 = ps.get_profile(prof["id"])
    assert p2["pinned_exit_ip"] == "1.2.3.4"
    assert p2["pinned_exit_country"] == "DE"

    # Повторный record_exit НЕ перезатирает pinned_exit_ip без явного подтверждения
    ps.record_exit(prof["id"], "9.9.9.9", "US", "America/New_York")
    p3 = ps.get_profile(prof["id"])
    assert p3["last_exit_ip"] == "9.9.9.9"
    assert p3["pinned_exit_ip"] == "1.2.3.4"

    # Явное подтверждение нового IP
    p4 = ps.confirm_exit_ip(prof["id"], "9.9.9.9", "US")
    assert p4["pinned_exit_ip"] == "9.9.9.9"
    assert p4["pinned_exit_country"] == "US"

    # Шифрованные креды автологина (секреты не утекают в публичный вид!)
    p5 = ps.set_credentials(prof["id"], login="creator@example.com", password="SuperSecretPassword", totp_secret="JBSWY3DPEHPK3PXP", enabled=True)
    assert p5["autologin_enabled"] is True
    assert p5["autologin_has_password"] is True
    assert p5["autologin_has_totp"] is True
    assert "SuperSecretPassword" not in str(p5)
    assert "JBSWY3DPEHPK3PXP" not in str(p5)
    assert p5["autologin_login_hint"] == "cr***@example.com"

    resolved = ps.resolve_autologin(prof["id"])
    assert resolved == {"login": "creator@example.com", "password": "SuperSecretPassword", "totp_secret": "JBSWY3DPEHPK3PXP"}

    # Проверка дневного лимита (1 публикация -> вторая блокируется)
    ps.check_daily_limit(prof["id"])
    job = ps.create_publish_job(
        profile_id=prof["id"], daemon_job_id="dj1", platform="instagram",
        source_kind="worker_job", source_id="1", video_name="a.mp4",
        title="Test", description="", visibility="public", draft_only=False, status="done", step="published",
    )
    assert job["status"] == "done"
    with pytest.raises(ValueError, match="Антиспам-лимит"):
        ps.check_daily_limit(prof["id"])


def test_official_api_allows_browser_profile_method(tmp_path, monkeypatch):
    store = _make_store(tmp_path)
    acc = store.create_browser_account("tiktok", "TTMain")
    ps = browser_profiles.BrowserProfileStore(store)

    # Без привязанного профиля переключение на browser_profile отклоняется
    with pytest.raises(ValueError, match="привяжите"):
        official_api.set_method(store, acc["id"], "browser_profile")

    # Привязываем профиль и переключаем
    ps.create_profile(name="TT Edge", account_id=acc["id"], browser="edge", proxy_mode="direct")
    updated = official_api.set_method(store, acc["id"], "browser_profile")
    assert updated["publish_method"] == "browser_profile"

    # В режиме live provider_for возвращает BrowserProfileProvider
    monkeypatch.setattr(settings, "provider_mode", "live")
    prov = browser_profiles.provider_for(store, updated)
    assert isinstance(prov, browser_profiles.BrowserProfileProvider)
    assert prov.platform == "tiktok"
