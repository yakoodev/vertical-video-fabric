"""Тесты многопользовательской ролевой системы (RBAC), изоляции кабинетов, лимитов и прав модулей."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.crypto import CookieCipher
from app.db import Database
from app.settings import settings
from app.store import AppStore
from app.users import (
    AdminRequired,
    LimitExceeded,
    UserStore,
    hash_password,
    reset_current_user,
    set_current_user,
    verify_password,
)


def _make_store(tmp_path):
    db = Database(tmp_path / "rbac.db")
    db.init()
    cipher = CookieCipher(tmp_path / "secret.key")
    return AppStore(db, cipher)


def test_password_hash_and_verify():
    h = hash_password("SecretPass123!")
    assert h.startswith("pbkdf2_sha256$")
    assert verify_password("SecretPass123!", h)
    assert not verify_password("wrong", h)


def test_user_isolation_and_limits(tmp_path):
    from app import feed, nav, projects_core, ui_prefs

    store = _make_store(tmp_path)
    us = UserStore(store)

    # Админ создаёт проект и аккаунт
    admin_proj = projects_core.create_project(store, "Admin Channel")
    store.create_browser_account("youtube", "AdminYT")
    feed.create_work(store, "Admin Work", project_id=admin_proj["id"])

    # Создаём обычного пользователя с лимитом 1 проект
    u = us.create_user(
        username="newbie",
        password="Password123",
        display_name="Новичок",
        role="user",
        limits={"max_projects": 1, "max_uploads_per_day": 1},
        allowed_modules=["series", "publishing"],
    )
    ctx = us.authenticate("newbie", "Password123")
    assert ctx is not None
    assert ctx.is_scoped

    tok = set_current_user(ctx)
    try:
        # Чистый кабинет: админских данных не видно вообще!
        assert projects_core.list_projects(store) == []
        assert store.list_accounts() == []
        assert store.list_sources() == []
        assert feed.list_feed(store)["items"] == []
        assert nav.nav_counts(store)["projects"] == []

        with pytest.raises(KeyError):
            projects_core.get_project(store, admin_proj["id"])

        # Создаёт свой 1-й проект — успешно
        own = projects_core.create_project(store, "My First Channel")
        assert len(projects_core.list_projects(store)) == 1
        assert nav.nav_counts(store)["projects"][0]["id"] == own["id"]

        # 2-й проект упирается в лимит max_projects=1
        with pytest.raises(LimitExceeded):
            projects_core.create_project(store, "Second Channel")

        # Модули ограничены whitelist
        from app import modules

        assert modules.is_enabled("series", store) is True
        assert modules.is_enabled("publishing", store) is True
        assert modules.is_enabled("ai_video", store) is False

        # ui_prefs индивидуальны и по умолчанию ui_v2=True
        st = ui_prefs.status(store)
        assert st["ui_v2"] is True
        ui_prefs.save_prefs(store, {"accent": "violet"})
        assert ui_prefs.status(store)["prefs"]["accent"] == "violet"

        # Не-админ не может вызвать require_admin
        from app.users import require_admin

        with pytest.raises(AdminRequired):
            require_admin()
    finally:
        reset_current_user(tok)

    # Админ видит и свои, и пользовательские проекты, а ui_prefs админа не тронуты
    all_projs = projects_core.list_projects(store)
    assert len(all_projs) == 2
    assert ui_prefs.status(store)["prefs"].get("accent") != "violet"


def test_http_login_sessions_and_admin_api(tmp_path, monkeypatch):
    import app.main as main_mod

    store = _make_store(tmp_path)
    monkeypatch.setattr(main_mod, "store", store)
    monkeypatch.setattr(settings, "auth_enabled", True)
    monkeypatch.setattr(settings, "api_token", "owner-secret-token")

    client = TestClient(main_mod.app)

    # 1. Владелец с Bearer-токеном — админ
    r_me = client.get("/api/me", headers={"Authorization": "Bearer owner-secret-token"})
    assert r_me.status_code == 200
    assert r_me.json()["is_admin"] is True
    assert r_me.json()["is_owner_token"] is True

    # 2. Админ создаёт нового пользователя через API
    r_create = client.post(
        "/api/admin/users",
        headers={"Authorization": "Bearer owner-secret-token"},
        json={
            "username": "tester",
            "password": "TestPass99",
            "display_name": "Тест Юзер",
            "role": "user",
            "limits": {"max_projects": 2},
        },
    )
    assert r_create.status_code == 200
    uid = r_create.json()["id"]

    # 3. Вход нового пользователя через /login (HTML form)
    user_client = TestClient(main_mod.app)
    r_bad = user_client.post("/login", data={"username": "tester", "password": "wrong"}, follow_redirects=False)
    assert r_bad.status_code == 401

    r_ok = user_client.post("/login", data={"username": "tester", "password": "TestPass99", "next": "/"}, follow_redirects=False)
    assert r_ok.status_code == 303
    assert settings.auth_cookie_name in user_client.cookies

    # 4. /api/me возвращает нового пользователя, а /api/admin/users — 403
    me_u = user_client.get("/api/me")
    assert me_u.status_code == 200
    assert me_u.json()["username"] == "tester"
    assert me_u.json()["is_admin"] is False

    r_forbidden = user_client.get("/api/admin/users")
    assert r_forbidden.status_code == 403

    # 5. Выход сбрасывает сессию
    r_out = user_client.post("/logout", follow_redirects=False)
    assert r_out.status_code == 303
    r_after = user_client.get("/api/me")
    assert r_after.status_code == 401

    # 6. Админ удаляет пользователя
    r_del = client.delete(f"/api/admin/users/{uid}", headers={"Authorization": "Bearer owner-secret-token"})
    assert r_del.status_code == 200
