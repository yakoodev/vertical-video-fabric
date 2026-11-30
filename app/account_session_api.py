"""Сессии аккаунтов: здоровье входа, правило адреса, проверка IP прокси, темп TikTok Studio и «Войти в браузере сервиса».

Всё — только владельцу (``owner_only``): агентам незачем видеть экран входа, вводить в него или менять адреса аккаунтов.
Логика — ``app/account_session.py`` и ``app/browser_login.py``; роутер собирается функцией, как ``app/publishing_api.py``.
"""

# Без from __future__ import annotations: FastAPI читает аннотации вида _auth: auth_dep в момент объявления.
from typing import Any, Callable, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.agent_settings_api import owner_only

OWNER = "Входом и адресами аккаунтов распоряжается владелец"


class SessionSettings(BaseModel):
    proxy_policy: Literal["", "global", "direct"] | None = Field(
        default=None, description="Без своего прокси: '' — запросы не идут, global — общий прокси сервиса, direct — "
                                  "адрес сервера.")
    browser_tz: str | None = Field(default=None, description="Часовой пояс браузера аккаунта (Asia/Tbilisi); пусто — "
                                                             "по стране выхода прокси.")
    browser_locale: str | None = Field(default=None, description="Язык браузера аккаунта (ru-RU); пусто — ru-RU.")
    studio_skip: bool | None = Field(default=None, description="TikTok: хрупкий аккаунт — Studio не собирать.")


class BrowserLoginStart(BaseModel):
    check_ip: bool = Field(default=True, description="Сначала узнать адрес выхода прокси (часовой пояс браузера).")


class BrowserAccountCreate(BaseModel):
    platform: Literal["youtube", "tiktok", "instagram"]
    label: str
    proxy_url: str = Field(default="", description="Прокси аккаунта: http://логин:пароль@хост:порт или "
                                                   "логин:пароль:хост:порт.")


class BrowserInput(BaseModel):
    events: list[dict] = Field(default_factory=list, max_length=60)


class StudioPace(BaseModel):
    account_interval_hours: float | None = Field(default=None, description="Не чаще раза в N часов на аккаунт (2–168).")


def _errors(exc: Exception) -> HTTPException:
    from app.account_session import AccountProxyMissing
    from app.browser_login import LoginBusy

    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail=str(exc).strip("'\""))
    if isinstance(exc, (AccountProxyMissing, LoginBusy)):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))


def build_account_session_router(auth_dep: Any, get_store: Callable[[], Any]) -> APIRouter:
    router = APIRouter(tags=["Accounts"])

    @router.get("/api/accounts/session-health", summary="Session health of every account (method, exit IP, warnings)")
    def api_session_health(request: Request, _auth: auth_dep) -> list[dict]:
        from app import account_session

        owner_only(request, OWNER)
        return account_session.health(get_store())

    @router.put("/api/accounts/{account_id}/session-settings", summary="Proxy rule, browser timezone/locale, Studio skip")
    def api_session_settings(account_id: int, payload: SessionSettings, request: Request, _auth: auth_dep) -> dict:
        from app import account_session

        owner_only(request, OWNER)
        try:
            return account_session.set_session_settings(get_store(), account_id, payload.model_dump(exclude_none=True))
        except (KeyError, ValueError) as exc:
            raise _errors(exc) from exc

    @router.post("/api/accounts/{account_id}/proxy-check", summary="Find the exit IP/country/timezone of the account proxy")
    def api_proxy_check(account_id: int, request: Request, _auth: auth_dep) -> dict:
        from app import account_session

        owner_only(request, OWNER)
        try:
            return account_session.check_exit(get_store(), account_id)
        except (KeyError, account_session.AccountProxyMissing) as exc:
            raise _errors(exc) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @router.get("/api/settings/tiktok-studio-pace", summary="TikTok Studio: how often one account is visited")
    def api_studio_pace(request: Request, _auth: auth_dep) -> dict:
        from app import tiktok_studio_collect

        owner_only(request, OWNER)
        return tiktok_studio_collect.pace(get_store())

    @router.put("/api/settings/tiktok-studio-pace", summary="Change how often TikTok Studio visits one account")
    def api_save_studio_pace(payload: StudioPace, request: Request, _auth: auth_dep) -> dict:
        from app import tiktok_studio_collect

        owner_only(request, OWNER)
        try:
            return tiktok_studio_collect.save_pace(get_store(), payload.model_dump(exclude_none=True))
        except ValueError as exc:
            raise _errors(exc) from exc

    # ---- «Войти в браузере сервиса» ----------------------------------------

    @router.post("/api/accounts/browser", summary="Create an account (no cookies) and open the service browser login")
    def api_browser_account(payload: BrowserAccountCreate, request: Request, _auth: auth_dep) -> dict:
        from app import browser_login

        owner_only(request, OWNER)
        try:
            account = get_store().create_browser_account(payload.platform, payload.label, payload.proxy_url)
            return {"account": account, "login": browser_login.start(get_store(), account["id"])}
        except Exception as exc:  # noqa: BLE001 - ответ владельцу
            raise _errors(exc) from exc

    @router.post("/api/accounts/{account_id}/browser-login", summary="Open the service browser login for an account")
    def api_browser_login(account_id: int, request: Request, _auth: auth_dep,
                          payload: BrowserLoginStart | None = None) -> dict:
        from app import browser_login

        owner_only(request, OWNER)
        try:
            return browser_login.start(get_store(), account_id, check_ip=payload.check_ip if payload else True)
        except Exception as exc:  # noqa: BLE001
            raise _errors(exc) from exc

    @router.get("/api/accounts/{account_id}/browser-login", summary="State of the service browser login window")
    def api_browser_login_status(account_id: int, request: Request, _auth: auth_dep) -> dict:
        from app import browser_login

        owner_only(request, OWNER)
        return browser_login.status(account_id)

    @router.get("/api/accounts/{account_id}/browser-login/frame",
                summary="Next screen frame of the login window (long poll), JPEG base64")
    def api_browser_login_frame(account_id: int, request: Request, _auth: auth_dep, after: int = 0,
                                wait: float = 2.0) -> dict:
        from app import browser_login

        owner_only(request, OWNER)
        session = browser_login.current(account_id)
        if session is None:
            return {"seq": 0, **browser_login.status(account_id)}
        return session.frame(after=after, wait=wait)

    @router.post("/api/accounts/{account_id}/browser-login/input",
                 summary="Owner's clicks, wheel, keys and paste for the login window")
    def api_browser_login_input(account_id: int, payload: BrowserInput, request: Request, _auth: auth_dep) -> dict:
        from app import browser_login

        owner_only(request, OWNER)
        session = browser_login.current(account_id)
        if session is None:
            raise HTTPException(status_code=409, detail="Окно входа не открыто")
        try:
            return {"sent": session.send(payload.events)}
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/api/accounts/{account_id}/browser-login/finish",
                 summary="Save the login: cookies and the real UA of the service browser go to the account")
    def api_browser_login_finish(account_id: int, request: Request, _auth: auth_dep) -> dict:
        from app import browser_login

        owner_only(request, OWNER)
        session = browser_login.current(account_id)
        if session is None:
            raise HTTPException(status_code=409, detail="Окно входа не открыто")
        try:
            return session.finish()
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.delete("/api/accounts/{account_id}/browser-login", summary="Close the login window without saving")
    def api_browser_login_cancel(account_id: int, request: Request, _auth: auth_dep) -> dict:
        from app import browser_login

        owner_only(request, OWNER)
        session = browser_login.current(account_id)
        return session.cancel() if session is not None else browser_login.status(account_id)

    return router
