"""API пользователей, ролей, лимитов и управления доступом (app/users.py)."""

from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.settings import settings
from app.users import (
    AdminRequired,
    DEFAULT_LIMITS_BY_ROLE,
    ROLE_LABELS,
    ROLES,
    UserStore,
    current_user,
    owner_context,
    require_admin,
)


class LoginBody(BaseModel):
    username: str
    password: str


class PasswordChangeBody(BaseModel):
    current_password: str
    new_password: str = Field(min_length=4, max_length=200)


class AdminResetPasswordBody(BaseModel):
    new_password: str = Field(min_length=4, max_length=200)
    revoke_sessions: bool = True


class AdminUserCreateBody(BaseModel):
    username: str
    password: str = Field(min_length=4, max_length=200)
    display_name: str = ""
    role: str = "user"
    limits: dict[str, Any] | None = None
    allowed_modules: list[str] | None = None
    project_ids: list[int] | None = None
    notes: str = ""
    is_active: bool = True


class AdminUserUpdateBody(BaseModel):
    display_name: str | None = None
    role: str | None = None
    is_active: bool | None = None
    limits: dict[str, Any] | None = None
    allowed_modules: list[str] | None = None
    clear_allowed_modules: bool = False
    project_ids: list[int] | None = None
    notes: str | None = None


def _err(exc: Exception) -> HTTPException:
    if isinstance(exc, AdminRequired):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail=str(exc).strip("'\""))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


def build_users_router(auth_dep: Any, get_store: Callable[[], Any]) -> APIRouter:
    router = APIRouter(tags=["Users"])

    @router.get("/api/me", summary="Текущий пользователь, роль, лимиты и статистика использования")
    def api_me(_auth: auth_dep) -> dict[str, Any]:
        ctx = current_user() or owner_context()
        us = UserStore(get_store())
        usage = us.get_user_usage(ctx.id) if ctx.id > 0 else {}
        return ctx.to_public(usage=usage)

    @router.post("/api/auth/login", summary="Вход по логину и паролю (устанавливает session cookie)")
    def api_auth_login(body: LoginBody, request: Request) -> JSONResponse:
        us = UserStore(get_store())
        ctx = us.authenticate(body.username, body.password)
        if not ctx:
            raise HTTPException(status_code=401, detail="Неверный логин или пароль")
        cookie_val = us.create_session(ctx.id, user_agent=request.headers.get("user-agent", ""))
        resp = JSONResponse({"ok": True, "user": ctx.to_public(us.get_user_usage(ctx.id))})
        resp.set_cookie(
            settings.auth_cookie_name,
            cookie_val,
            httponly=True,
            samesite="lax",
            max_age=60 * 60 * 24 * 30,
        )
        return resp

    @router.post("/api/auth/logout", summary="Выход из текущей сессии")
    def api_auth_logout(request: Request) -> JSONResponse:
        cookie = request.cookies.get(settings.auth_cookie_name)
        if cookie:
            try:
                UserStore(get_store()).delete_session(cookie)
            except Exception:
                pass
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(settings.auth_cookie_name)
        return resp

    @router.post("/api/me/password", summary="Сменить собственный пароль")
    def api_change_my_password(body: PasswordChangeBody, _auth: auth_dep) -> dict[str, Any]:
        ctx = current_user()
        if not ctx or ctx.id <= 0:
            raise HTTPException(status_code=400, detail="Смена пароля недоступна для входа по токену владельца")
        us = UserStore(get_store())
        if not us.authenticate(ctx.username, body.current_password):
            raise HTTPException(status_code=401, detail="Текущий пароль неверен")
        try:
            us.set_password(ctx.id, body.new_password, revoke_sessions=False)
            return {"ok": True}
        except Exception as exc:
            raise _err(exc) from exc

    @router.get("/api/admin/users", summary="Список пользователей, ролей, лимитов и использования (только админ)")
    def api_admin_list_users(_auth: auth_dep) -> dict[str, Any]:
        try:
            require_admin()
            us = UserStore(get_store())
            return {
                "users": us.list_users(),
                "roles": [{"id": r, "label": ROLE_LABELS[r], "default_limits": DEFAULT_LIMITS_BY_ROLE[r]} for r in ROLES],
            }
        except Exception as exc:
            raise _err(exc) from exc

    @router.post("/api/admin/users", summary="Создать пользователя (только админ)")
    def api_admin_create_user(body: AdminUserCreateBody, _auth: auth_dep) -> dict[str, Any]:
        try:
            require_admin()
            us = UserStore(get_store())
            return us.create_user(
                username=body.username,
                password=body.password,
                display_name=body.display_name,
                role=body.role,
                limits=body.limits,
                allowed_modules=body.allowed_modules,
                project_ids=body.project_ids,
                notes=body.notes,
                is_active=body.is_active,
            )
        except Exception as exc:
            raise _err(exc) from exc

    @router.patch("/api/admin/users/{user_id}", summary="Обновить роль, лимиты, модули и доступ пользователя (только админ)")
    def api_admin_update_user(user_id: int, body: AdminUserUpdateBody, _auth: auth_dep) -> dict[str, Any]:
        try:
            require_admin()
            us = UserStore(get_store())
            allowed_arg: Any = ...
            if body.clear_allowed_modules:
                allowed_arg = None
            elif body.allowed_modules is not None:
                allowed_arg = body.allowed_modules
            return us.update_user(
                user_id,
                display_name=body.display_name,
                role=body.role,
                is_active=body.is_active,
                limits=body.limits,
                allowed_modules=allowed_arg,
                project_ids=body.project_ids,
                notes=body.notes,
            )
        except Exception as exc:
            raise _err(exc) from exc

    @router.post("/api/admin/users/{user_id}/password", summary="Сбросить пароль пользователя (только админ)")
    def api_admin_reset_password(user_id: int, body: AdminResetPasswordBody, _auth: auth_dep) -> dict[str, Any]:
        try:
            require_admin()
            us = UserStore(get_store())
            return us.set_password(user_id, body.new_password, revoke_sessions=body.revoke_sessions)
        except Exception as exc:
            raise _err(exc) from exc

    @router.delete("/api/admin/users/{user_id}", summary="Удалить пользователя (только админ)")
    def api_admin_delete_user(user_id: int, _auth: auth_dep) -> dict[str, Any]:
        try:
            ctx = require_admin()
            if ctx.id == int(user_id):
                raise ValueError("Нельзя удалить собственную учётную запись")
            us = UserStore(get_store())
            return us.delete_user(user_id)
        except Exception as exc:
            raise _err(exc) from exc

    return router
