"""Ручки официальных API площадок: ключи приложений владельца, вход «Подключить» (OAuth), способ публикации.

* ``GET/PUT /api/settings/official-api`` — ключи YouTube (Client ID + секрет) и TikTok (client key + секрет)
  и публичный адрес сервиса для адреса возврата; секреты обратно не отдаются (только «задан» и маска).
* ``POST /api/accounts/official`` — аккаунт без cookie, только для официального API.
* ``POST /api/accounts/{id}/oauth/start`` — ссылка на окно согласия; ставит куку с хэшем state (CSRF).
* ``GET /api/oauth/{youtube|tiktok}/callback`` — возврат с площадки: state, токены, канал → «Аккаунты».
* ``PUT /api/accounts/{id}/publish-method`` — ``cookies`` / ``api`` / ``inbox``; ``PUT …/ai-label``;
  ``POST …/oauth/check`` — обновить токен сейчас; ``POST …/oauth/disconnect`` — забыть токен.
"""

# Без from __future__ import annotations: FastAPI читает аннотации ``_auth: auth_dep`` при объявлении.
from typing import Any, Callable, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from app import official_api as O
from app.agent_settings_api import owner_only

ACCOUNTS_PAGE = "/pubs"


class YouTubeKeys(BaseModel):
    client_id: str = Field(default="", description="OAuth Client ID (Web application). Empty keeps the stored one.")
    client_secret: str = Field(default="", description="OAuth client secret. Empty keeps the stored one.")
    clear: bool = False


class TikTokKeys(BaseModel):
    client_key: str = Field(default="", description="TikTok app client key. Empty keeps the stored one.")
    client_secret: str = Field(default="", description="TikTok app client secret. Empty keeps the stored one.")
    clear: bool = False


class PublicUrl(BaseModel):
    public_url: str = Field(default="", description="Service address as the owner opens it, e.g. https://video.d.yakoo.dev")


class OfficialAccountCreate(BaseModel):
    platform: Literal["youtube", "tiktok"]
    label: str


class OAuthStart(BaseModel):
    use_method: bool = Field(default=False, description="After connecting, publish this account via the official API.")
    force_consent: bool = Field(default=False, description="YouTube: show the consent screen again (new refresh token).")


class PublishMethod(BaseModel):
    method: Literal["cookies", "api", "inbox"]


class AiLabel(BaseModel):
    enabled: bool


def _settings_view(store: Any, request: Request) -> dict:
    base = O.request_base_url(request)
    return {"public_url": O.public_url(store), "youtube": O.config_status(store, "youtube", base),
            "tiktok": O.config_status(store, "tiktok", base)}


def _back(platform: str, account_id: int | None, ok: bool, message: str = "") -> RedirectResponse:
    """Назад в «Аккаунты». Куку state гасим, только когда вход наш и забран (``account_id`` известен): чужая ссылка
    с поддельным state не должна сорвать вход владельца, идущий в этом же браузере."""
    params: dict[str, Any] = {"tab": "accounts", "oauth": platform, "oauth_status": "ok" if ok else "error"}
    if account_id:
        params["account"] = account_id
    if message:
        params["oauth_message"] = message[:300]
    response = RedirectResponse(url=f"{ACCOUNTS_PAGE}?{urlencode(params)}", status_code=303)
    if account_id:
        response.delete_cookie(O.STATE_COOKIE, path="/api/oauth")
    return response


def build_official_api_router(auth_dep: Any, get_store: Callable[[], Any]) -> APIRouter:
    router = APIRouter()

    @router.get("/api/settings/official-api", tags=["Accounts"],
                summary="Official API keys status (YouTube Data API, TikTok inbox) and redirect URIs to register")
    def api_official_settings(request: Request, _auth: auth_dep) -> dict:
        return _settings_view(get_store(), request)

    @router.put("/api/settings/official-api", tags=["Accounts"], summary="Public service address for OAuth redirects")
    def api_official_public_url(payload: PublicUrl, request: Request, _auth: auth_dep) -> dict:
        owner_only(request, "Адрес сервиса для входа меняет владелец")
        try:
            O.save_public_url(get_store(), payload.public_url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _settings_view(get_store(), request)

    @router.put("/api/settings/official-api/youtube", tags=["Accounts"],
                summary="Save the owner's Google OAuth client (stored encrypted, never returned)")
    def api_official_youtube(payload: YouTubeKeys, request: Request, _auth: auth_dep) -> dict:
        owner_only(request, "Ключи приложения вставляет владелец")
        try:
            O.save_config(get_store(), "youtube", payload.model_dump(), clear=payload.clear)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _settings_view(get_store(), request)

    @router.put("/api/settings/official-api/tiktok", tags=["Accounts"],
                summary="Save the owner's TikTok app keys (stored encrypted, never returned)")
    def api_official_tiktok(payload: TikTokKeys, request: Request, _auth: auth_dep) -> dict:
        owner_only(request, "Ключи приложения вставляет владелец")
        try:
            O.save_config(get_store(), "tiktok", payload.model_dump(), clear=payload.clear)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _settings_view(get_store(), request)

    @router.post("/api/accounts/official", tags=["Accounts"],
                 summary="Create an account for the official API only (no cookies)")
    def api_official_account(payload: OfficialAccountCreate, request: Request, _auth: auth_dep) -> dict:
        owner_only(request, "Аккаунты добавляет владелец")
        try:
            return O.create_account(get_store(), payload.platform, payload.label)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/accounts/{account_id}/oauth/start", tags=["Accounts"],
                 summary="Start the official OAuth sign-in for an account: returns the consent URL")
    def api_oauth_start(account_id: int, request: Request, _auth: auth_dep, payload: OAuthStart | None = None) -> Any:
        owner_only(request, "Подключает аккаунт владелец")
        payload = payload or OAuthStart()
        store = get_store()
        try:
            account = store.get_account(account_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        platform = account["platform"]
        if platform not in O.OFFICIAL_METHODS:
            raise HTTPException(status_code=400, detail="Официальный API — только для YouTube и TikTok")
        try:
            ident, _secret = O.client_credentials(store, platform)
        except O.OfficialApiError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        redirect_uri = O.redirect_uri_for(store, platform, O.request_base_url(request))
        if platform == "youtube":
            from app.providers import youtube_api

            has_token = bool(O.load_tokens(store, account_id).get("refresh_token"))
            first = payload.force_consent or not has_token or account.get("oauth_state") == "revoked"
            state = O.create_pending(store, platform, account_id, redirect_uri, use_method=payload.use_method)
            url = youtube_api.auth_url(ident, redirect_uri, state, first_connect=first)
        else:
            from app.providers import tiktok_inbox

            verifier, challenge = O.new_pkce()
            state = O.create_pending(store, platform, account_id, redirect_uri, secret={"code_verifier": verifier},
                                     use_method=payload.use_method)
            url = tiktok_inbox.auth_url(ident, redirect_uri, state, challenge)
        response = JSONResponse({"auth_url": url, "redirect_uri": redirect_uri})
        response.set_cookie(O.STATE_COOKIE, O.state_cookie_value(state), max_age=int(O.OAUTH_STATE_TTL.total_seconds()),
                            httponly=True, samesite="lax", secure=redirect_uri.startswith("https://"),
                            path="/api/oauth")
        return response

    def _callback(platform: str, request: Request) -> RedirectResponse:
        store = get_store()
        params = request.query_params
        account_id: int | None = None
        if params.get("error"):
            # Отказ на площадке: state всё равно гасим, если он наш.
            try:
                account_id = int(O.consume_pending(store, platform, params.get("state") or "",
                                                   request.cookies.get(O.STATE_COOKIE) or "")["account_id"])
            except O.OfficialApiError:
                pass
            denied = params.get("error") in ("access_denied", "user_denied")
            return _back(platform, account_id, False, "Вход отменён" if denied else
                         O.safe_text(f"Площадка вернула ошибку: {params.get('error')}", 200))
        try:
            pending = O.consume_pending(store, platform, params.get("state") or "",
                                        request.cookies.get(O.STATE_COOKIE) or "")
            account_id = int(pending["account_id"])
            code = params.get("code") or ""
            if not code:
                raise O.OfficialApiError("Площадка не вернула код входа")
            if platform == "youtube":
                from app.providers import youtube_api

                account = youtube_api.connect(store, account_id, code, pending["redirect_uri"],
                                              use_method=bool(pending["use_method"]))
                name = account.get("oauth_remote_name") or account.get("oauth_remote_id") or ""
            else:
                from app.providers import tiktok_inbox

                account = tiktok_inbox.connect(store, account_id, code, pending["redirect_uri"],
                                               code_verifier=str(pending["secret"].get("code_verifier") or ""),
                                               use_method=bool(pending["use_method"]))
                name = account.get("oauth_remote_name") or ""
        except KeyError:
            return _back(platform, account_id, False, "Аккаунт удалён — подключать некуда")
        except O.OfficialApiError as exc:
            return _back(platform, account_id, False, str(exc))
        except Exception as exc:  # noqa: BLE001 - сеть/прокси: владельцу причина, а не 500
            return _back(platform, account_id, False, f"Не удалось связаться с площадкой ({type(exc).__name__})")
        return _back(platform, account_id, True, f"Подключено: {name}" if name else "Подключено")

    @router.get("/api/oauth/youtube/callback", include_in_schema=False)
    def api_youtube_callback(request: Request, _auth: auth_dep) -> RedirectResponse:
        return _callback("youtube", request)

    @router.get("/api/oauth/tiktok/callback", include_in_schema=False)
    def api_tiktok_callback(request: Request, _auth: auth_dep) -> RedirectResponse:
        return _callback("tiktok", request)

    @router.post("/api/accounts/{account_id}/oauth/check", tags=["Accounts"],
                 summary="Refresh the official API token now and report whether it is alive")
    def api_oauth_check(account_id: int, _auth: auth_dep) -> dict:
        store = get_store()
        try:
            account = store.get_account(account_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        proxy_url = store.get_account_proxy_url(account_id)
        if account["platform"] == "youtube":
            from app.providers.youtube_api import make_refresher
        elif account["platform"] == "tiktok":
            from app.providers.tiktok_inbox import make_refresher
        else:
            raise HTTPException(status_code=400, detail="Официальный API — только для YouTube и TikTok")
        try:
            O.access_token(store, account_id, make_refresher(store, proxy_url), force=True)
            ok, message = True, "Токен живой"
        except O.TokenRevoked as exc:
            ok, message = False, str(exc)
        except O.OfficialApiError as exc:
            O.mark_state(store, account_id, "error", str(exc))
            ok, message = False, str(exc)
        except Exception as exc:  # noqa: BLE001
            O.mark_state(store, account_id, "error", type(exc).__name__)
            ok, message = False, f"Не удалось связаться с площадкой ({type(exc).__name__})"
        return {"ok": ok, "message": message, "account": store.get_account(account_id)}

    @router.post("/api/accounts/{account_id}/oauth/disconnect", tags=["Accounts"],
                 summary="Forget the official API token (publishing goes back to cookies)")
    def api_oauth_disconnect(account_id: int, request: Request, _auth: auth_dep) -> dict:
        owner_only(request, "Отключает аккаунт владелец")
        try:
            return O.disconnect(get_store(), account_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.put("/api/accounts/{account_id}/publish-method", tags=["Accounts"],
                summary="Choose how this account publishes: cookies (as before), api (YouTube) or inbox (TikTok)")
    def api_publish_method(account_id: int, payload: PublishMethod, request: Request, _auth: auth_dep) -> dict:
        owner_only(request, "Способ публикации выбирает владелец")
        try:
            return O.set_method(get_store(), account_id, payload.method)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.put("/api/accounts/{account_id}/ai-label", tags=["Accounts"],
                summary="YouTube API: mark uploads as AI-generated/altered (status.containsSyntheticMedia)")
    def api_ai_label(account_id: int, payload: AiLabel, request: Request, _auth: auth_dep) -> dict:
        owner_only(request, "Это решает владелец")
        try:
            return O.set_ai_label(get_store(), account_id, payload.enabled)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    return router
