from __future__ import annotations

import hmac
from http.cookies import SimpleCookie
from typing import Annotated, Any, Callable
from urllib.parse import quote

from fastapi import Request, Security
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.settings import settings
from app.users import (
    USER_TOKEN_PREFIX,
    UserContext,
    UserStore,
    current_user,
    owner_context,
    reset_current_user,
    set_current_user,
)

bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="BearerAuth",
    description="Use the service token as: Bearer <token>.",
)

_get_store_fn: Callable[[], Any] | None = None


def register_auth_store(getter: Callable[[], Any]) -> None:
    global _get_store_fn
    _get_store_fn = getter


class AuthRequired(Exception):
    pass


def token_is_valid(token: str | None) -> bool:
    if not settings.auth_enabled:
        return True
    expected = settings.ensure_api_token()
    return bool(token and expected and hmac.compare_digest(token, expected))


def _resolve_user_token(token: str | None, store: Any = None) -> UserContext | None:
    if not token or not str(token).startswith(USER_TOKEN_PREFIX):
        return None
    st = store or (_get_store_fn() if _get_store_fn else None)
    if st is None:
        return None
    try:
        return UserStore(st).resolve_session(token)
    except Exception:
        return None


def resolve_user_from_tokens(bearer_token: str | None, cookie_token: str | None, store: Any = None) -> UserContext | None:
    if not settings.auth_enabled:
        return owner_context()
    if token_is_valid(bearer_token) or token_is_valid(cookie_token):
        return owner_context()
    for candidate in (bearer_token, cookie_token):
        if candidate and str(candidate).startswith(USER_TOKEN_PREFIX):
            u = _resolve_user_token(candidate, store)
            if u is not None:
                return u
    return None


def is_agent_request(request: Request) -> bool:
    """Агент ходит с Bearer-токеном (vvf.py), владелец и пользователи — с cookie-сессией."""
    header = request.headers.get("authorization", "")
    cookie = request.cookies.get(settings.auth_cookie_name)
    has_cookie_auth = bool(cookie and (token_is_valid(cookie) or _resolve_user_token(cookie) is not None))
    return header.lower().startswith("bearer ") and not has_cookie_auth


def _extract_tokens_from_scope(scope: dict[str, Any]) -> tuple[str | None, str | None]:
    bearer_token: str | None = None
    cookie_token: str | None = None
    for k_b, v_b in scope.get("headers") or ():
        k = k_b.decode("latin-1").lower()
        if k == "authorization":
            val = v_b.decode("latin-1", errors="ignore").strip()
            if val.lower().startswith("bearer "):
                bearer_token = val[7:].strip()
        elif k == "cookie":
            raw = v_b.decode("latin-1", errors="ignore")
            sc = SimpleCookie()
            try:
                sc.load(raw)
                morsel = sc.get(settings.auth_cookie_name)
                if morsel is not None:
                    cookie_token = morsel.value
            except Exception:
                pass
    return bearer_token, cookie_token


class AuthContextMiddleware:
    """Чистый ASGI-middleware: выставляет current_user() для каждого HTTP/WS запроса и гарантированно очищает его."""

    def __init__(self, app: Any, get_store: Callable[[], Any]) -> None:
        self.app = app
        self.get_store = get_store

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        bearer_token, cookie_token = _extract_tokens_from_scope(scope)
        ctx = resolve_user_from_tokens(bearer_token, cookie_token, self.get_store())
        tok = set_current_user(ctx)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_current_user(tok)


async def require_auth(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(bearer_scheme)] = None,
) -> None:
    if not settings.auth_enabled:
        if current_user() is None:
            set_current_user(owner_context())
        return
    if current_user() is not None:
        return
    bearer_token = credentials.credentials if credentials else None
    cookie_token = request.cookies.get(settings.auth_cookie_name)
    ctx = resolve_user_from_tokens(bearer_token, cookie_token)
    if ctx is not None:
        set_current_user(ctx)
        return
    raise AuthRequired()


async def auth_required_handler(request: Request, _exc: AuthRequired):
    if _expects_json(request):
        return JSONResponse(
            {"detail": "Authentication required"},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
    next_url = request.url.path
    if request.url.query:
        next_url = f"{next_url}?{request.url.query}"
    return RedirectResponse(url=f"/login?next={quote(next_url, safe='')}", status_code=303)


def _expects_json(request: Request) -> bool:
    if request.url.path.startswith("/api/") or request.url.path == "/openapi.json":
        return True
    accept = request.headers.get("accept", "")
    return "application/json" in accept and "text/html" not in accept
