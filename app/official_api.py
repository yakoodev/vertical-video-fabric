"""Официальные API площадок как ещё один способ публикации — рядом с cookie, не вместо.

* YouTube — Data API v3 (``videos.insert``) по OAuth-токену канала (``app/providers/youtube_api.py``);
* TikTok — Content Posting API «во входящие» (``video.upload``): черновик в приложении, владелец жмёт
  «Опубликовать» сам (``app/providers/tiktok_inbox.py``).

Старые пути (youtubei.js по cookie, TiktokAutoUploader) остаются и выбираются у аккаунта: ``publish_method``
``''``/``cookies`` — как раньше, ``api`` / ``inbox`` — официальный (``provider_for``). Существующие аккаунты сами
никуда не переключаются.

Здесь общее: ключи приложений владельца (``app_settings``, зашифрованы), адрес возврата, одноразовый ``state``
входа (CSRF), токены аккаунта (зашифрованы, обновление под замком и сравнением-с-заменой: refresh-токен TikTok
меняется при каждом обновлении, старый сразу умирает), состояние токена и одно сообщение владельцу, когда токен
отозван. Секреты в журнал и в ответы не попадают.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx

log = logging.getLogger(__name__)

PLATFORM_METHODS = {"youtube": ("cookies", "api", "browser_profile"), "tiktok": ("cookies", "inbox", "browser_profile"), "instagram": ("cookies", "browser_profile")}
OFFICIAL_METHODS = {"youtube": "api", "tiktok": "inbox"}
METHOD_LABELS = {"cookies": "cookie (как раньше)", "api": "YouTube Data API (официальный)",
                 "inbox": "TikTok API: черновик во входящие", "browser_profile": "Браузерный профиль (Edge / Chrome / Антидетект)"}

CONFIG_KEYS = {"youtube": "official_api_youtube", "tiktok": "official_api_tiktok"}
PUBLIC_URL_KEY = "official_api_public_url"
# Публичный адрес по умолчанию: поле «Адрес сервиса» в настройках, иначе VVF_PUBLIC_URL; пусто — адрес запроса.
PUBLIC_URL_ENV = "VVF_PUBLIC_URL"
CALLBACK_PATHS = {"youtube": "/api/oauth/youtube/callback", "tiktok": "/api/oauth/tiktok/callback"}
STATE_COOKIE = "vvf_oauth_state"
OAUTH_STATE_TTL = timedelta(minutes=20)
# Токен считаем протухшим чуть раньше срока: загрузка не должна упереться в 401 посередине.
EXPIRY_MARGIN_SECONDS = 120
HTTP_TIMEOUT = httpx.Timeout(60.0, connect=20.0)
REASON_MAX = 300
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1", "[::1]")


class OfficialApiError(Exception):
    """Понятная владельцу ошибка официального API (без секретов)."""


class TokenRevoked(OfficialApiError):
    """Площадка отозвала токен (invalid_grant): нужен новый вход «Переподключить»."""


class NotConnected(OfficialApiError):
    """У аккаунта нет токена официального API."""


# --------------------------------------------------------------------------- #
# HTTP (тесты подменяют http_client на httpx.MockTransport — в сеть ни шагу)
# --------------------------------------------------------------------------- #


def _default_client(proxy_url: str = "") -> httpx.Client:
    kwargs: dict[str, Any] = {"timeout": HTTP_TIMEOUT, "follow_redirects": False}
    if proxy_url:
        kwargs["proxy"] = proxy_url
    return httpx.Client(**kwargs)


http_client: Callable[[str], httpx.Client] = _default_client
sleep: Callable[[float], None] = time.sleep


# --------------------------------------------------------------------------- #
# Ключи приложений владельца
# --------------------------------------------------------------------------- #

_FIELDS = {"youtube": ("client_id", "client_secret"), "tiktok": ("client_key", "client_secret")}


def load_config(store: Any, platform: str) -> dict:
    try:
        value = store.get_app_setting_value(CONFIG_KEYS[platform], None, include_secret=True)
    except Exception:  # noqa: BLE001 - битая запись — как будто не задано
        return {}
    return value if isinstance(value, dict) else {}


def save_config(store: Any, platform: str, values: dict, clear: bool = False) -> dict:
    """Пустое значение поля — оставить прежнее (секрет обратно не показываем, вставлять заново не нужно)."""
    if platform not in CONFIG_KEYS:
        raise ValueError(f"нет официального API для {platform}")
    if clear:
        store.set_app_setting(CONFIG_KEYS[platform], {}, encrypted=True)
        return config_status(store, platform)
    current = load_config(store, platform)
    if platform == "youtube":
        values = _youtube_client_values(values, current)
    for field in _FIELDS[platform]:
        value = str(values.get(field) or "").strip()
        if value:
            if len(value) > 512 or any(ord(ch) < 33 or ord(ch) == 127 for ch in value):
                raise ValueError(f"{field}: одна строка без пробелов")
            current[field] = value
    store.set_app_setting(CONFIG_KEYS[platform], current, encrypted=True)
    return config_status(store, platform)


def _youtube_client_values(values: dict, current: dict) -> dict:
    """YouTube: файл ключа из консоли (``client_json``) вместо двух полей и тип клиента — ``web`` (адрес возврата
    сервиса) или ``desktop`` (личный режим Google, loopback). Тип из файла важнее выбранного руками. Меняет
    ``current`` (тип) и возвращает поля ключа."""
    from app import youtube_personal as YP

    values = dict(values or {})
    kind = str(values.get("client_type") or "").strip().lower()
    raw = str(values.get("client_json") or "").strip()
    if raw:
        parsed = YP.parse_client_json(raw)
        values["client_id"], values["client_secret"] = parsed["client_id"], parsed["client_secret"]
        kind = parsed["client_type"] or kind
    if kind:
        if kind not in YP.CLIENT_TYPES:
            raise ValueError("client_type: web или desktop")
        current["client_type"] = kind
    return values


def client_credentials(store: Any, platform: str) -> tuple[str, str]:
    cfg = load_config(store, platform)
    ident = str(cfg.get(_FIELDS[platform][0]) or "").strip()
    secret = str(cfg.get("client_secret") or "").strip()
    if not ident or not secret:
        name = "YouTube API" if platform == "youtube" else "TikTok API"
        raise OfficialApiError(f"{name}: ключи приложения не заданы — «Публикации → Аккаунты → {name}»")
    return ident, secret


def mask(value: str) -> str:
    """Начало и конец, середина скрыта: узнать свой ключ можно, переписать — нет."""
    value = str(value or "")
    if not value:
        return ""
    if len(value) <= 10:
        return "•••"
    return f"{value[:6]}…{value[-4:]}"


def config_status(store: Any, platform: str, request_base: str = "") -> dict:
    cfg = load_config(store, platform)
    ident_field = _FIELDS[platform][0]
    public = public_url(store)
    out = {
        "configured": bool(cfg.get(ident_field) and cfg.get("client_secret")),
        ident_field: mask(cfg.get(ident_field) or ""),
        "secret_set": bool(cfg.get("client_secret")),
        "redirect_uri": public + CALLBACK_PATHS[platform],
        "redirect_uri_local": (request_base + CALLBACK_PATHS[platform]) if request_base and
        request_base != public else "",
    }
    if platform == "tiktok":
        out["terms_url"] = public + "/legal/terms"
        out["privacy_url"] = public + "/legal/privacy"
    if platform == "youtube":
        from app import youtube_personal as YP

        out["client_type"] = YP.client_type(store)
        out["desktop_redirect_uri"] = YP.LOOPBACK_REDIRECT
        out.update(YP.personal_links())
    return out


def public_url(store: Any) -> str:
    try:
        value = str(store.get_app_setting_value(PUBLIC_URL_KEY, "") or "").strip().rstrip("/")
    except Exception:  # noqa: BLE001
        value = ""
    return value or os.getenv(PUBLIC_URL_ENV, "").strip().rstrip("/")


def save_public_url(store: Any, value: str) -> str:
    value = str(value or "").strip().rstrip("/")
    if value:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.path or parts.query:
            raise ValueError("public_url: нужен адрес вида https://домен (без пути)")
    store.set_app_setting(PUBLIC_URL_KEY, value)
    return public_url(store)


def request_base_url(request: Any) -> str:
    """Адрес сервиса, как его видит браузер владельца (за прокси — X-Forwarded-*)."""
    headers = request.headers
    host = (headers.get("x-forwarded-host") or headers.get("host") or request.url.netloc or "").split(",")[0].strip()
    proto = (headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",")[0].strip()
    return f"{proto}://{host}" if host else ""


def is_local_base(base: str) -> bool:
    host = (urlsplit(base).hostname or "").lower()
    return host in LOCAL_HOSTS or host.endswith(".localhost")


def redirect_uri_for(store: Any, platform: str, request_base: str = "") -> str:
    """Локальный запуск (localhost) — адрес запроса; иначе публичный адрес сервиса (за прокси владельца
    сервис сам себя видит под внутренним именем)."""
    base = request_base if request_base and is_local_base(request_base) else (public_url(store) or request_base)
    return base.rstrip("/") + CALLBACK_PATHS[platform]


# --------------------------------------------------------------------------- #
# Способ публикации аккаунта
# --------------------------------------------------------------------------- #


def account_method(account: dict) -> str:
    method = str(account.get("publish_method") or "").strip().lower()
    return method if method in PLATFORM_METHODS.get(account.get("platform") or "", ()) else "cookies"


def is_official(account: dict) -> bool:
    return account_method(account) in ("api", "inbox")


def set_method(store: Any, account_id: int, method: str) -> dict:
    account = store.get_account(int(account_id))
    method = str(method or "").strip().lower() or "cookies"
    allowed = PLATFORM_METHODS.get(account["platform"], ("cookies",))
    if method not in allowed:
        raise ValueError(f"publish_method: для {account['platform']} — {', '.join(allowed)}")
    if method == "browser_profile":
        from app.browser_profiles import BrowserProfileStore

        if not BrowserProfileStore(store).get_profile_for_account(int(account_id)):
            raise ValueError("Сначала привяжите к аккаунту браузерный профиль (в разделе «Браузерный автопостинг»)")
    elif method != "cookies" and not account.get("oauth_connected"):
        raise ValueError("Сначала подключите аккаунт через официальный API (кнопка «Подключить»)")
    if method == "cookies" and not account.get("has_required_cookies"):
        raise ValueError("У аккаунта нет рабочих cookie — сначала вставьте их, потом переключайте")
    store.db.execute("UPDATE accounts SET publish_method = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                     (method, int(account_id)))
    return store.get_account(int(account_id))


def set_ai_label(store: Any, account_id: int, enabled: bool) -> dict:
    store.get_account(int(account_id))
    store.db.execute("UPDATE accounts SET ai_label = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                     (int(bool(enabled)), int(account_id)))
    return store.get_account(int(account_id))


def create_account(store: Any, platform: str, label: str) -> dict:
    """Аккаунт только для официального API — без cookie. Проверка входа браузером его не трогает
    (нет cookie), публикация — тем способом, что даст «Подключить»."""
    platform = str(platform or "").strip().lower()
    label = str(label or "").strip()
    if platform not in OFFICIAL_METHODS:
        raise ValueError("Официальный API — только для youtube и tiktok")
    if not label or len(label) > 100:
        raise ValueError("label: от 1 до 100 символов")
    existing = store.db.query_one("SELECT id, deleted_at FROM accounts WHERE platform = ? AND label = ?",
                                  (platform, label))
    if existing and not existing["deleted_at"]:
        raise ValueError(f"Аккаунт {platform} «{label}» уже есть — подключите его кнопкой у аккаунта")
    empty = store.cipher.encrypt_json([])
    if existing:
        store.db.execute(
            "UPDATE accounts SET encrypted_cookies = ?, cookie_count = 0, has_required_cookies = 0, missing_cookies = '',"
            " deleted_at = NULL, publish_method = ?, keepalive = 0, oauth_secret = '', oauth_state = '',"
            " updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (empty, OFFICIAL_METHODS[platform], existing["id"]))
        return store.get_account(existing["id"])
    cur = store.db.execute(
        "INSERT INTO accounts (platform, label, encrypted_cookies, cookie_count, has_required_cookies, missing_cookies,"
        " publish_method, keepalive) VALUES (?, ?, ?, 0, 0, '', ?, 0)",
        (platform, label, empty, OFFICIAL_METHODS[platform]))
    return store.get_account(cur.lastrowid)


# --------------------------------------------------------------------------- #
# Вход: одноразовый state (CSRF) и PKCE
# --------------------------------------------------------------------------- #


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def state_cookie_value(state: str) -> str:
    """Что лежит в куке ``STATE_COOKIE``: хэш state — привязка входа к браузеру, начавшему его."""
    return _hash(state)


def new_pkce() -> tuple[str, str]:
    """verifier и challenge для TikTok: ``code_challenge`` — SHA256 в hex, как в документации TikTok Login Kit."""
    verifier = secrets.token_urlsafe(48)[:64]
    return verifier, hashlib.sha256(verifier.encode("ascii")).hexdigest()


def pkce_s256(verifier: str) -> str:
    """Классический RFC 7636 (base64url без «=»). Google принимает и его; TikTok ждёт hex — см. ``new_pkce``."""
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")


def create_pending(store: Any, platform: str, account_id: int, redirect_uri: str, secret: dict | None = None,
                   use_method: bool = False) -> str:
    """Начать вход: случайный state (в базе только хэш), привязка к аккаунту и адресу возврата."""
    _purge_pending(store)
    state = secrets.token_urlsafe(32)
    store.db.execute(
        "INSERT INTO oauth_pending (state_hash, platform, account_id, redirect_uri, secret, use_method)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (_hash(state), platform, int(account_id), redirect_uri,
         store.cipher.encrypt_json(secret) if secret else "", int(bool(use_method))))
    return state


def consume_pending(store: Any, platform: str, state: str, browser_state: str = "") -> dict:
    """Забрать вход по state: ровно один раз, не старше OAUTH_STATE_TTL, той же площадки и того же браузера
    (кука ``STATE_COOKIE`` с хэшем state ставится при старте входа)."""
    state = str(state or "")
    if not state or len(state) > 200:
        raise OfficialApiError("Вход не начат из сервиса (нет state) — нажмите «Подключить» ещё раз")
    digest = _hash(state)
    if not browser_state or not secrets.compare_digest(str(browser_state), digest):
        raise OfficialApiError("Вход начат в другом браузере или устарел — нажмите «Подключить» ещё раз")
    with store.db.transaction() as conn:
        row = conn.execute("SELECT * FROM oauth_pending WHERE state_hash = ?", (digest,)).fetchone()
        if row:
            conn.execute("DELETE FROM oauth_pending WHERE state_hash = ?", (digest,))
    if not row or row["platform"] != platform:
        raise OfficialApiError("Вход не найден или уже использован — нажмите «Подключить» ещё раз")
    created = _parse_ts(row["created_at"])
    if created is None or _utcnow() - created > OAUTH_STATE_TTL:
        raise OfficialApiError("Вход устарел (дольше 20 минут) — нажмите «Подключить» ещё раз")
    data = dict(row)
    data["secret"] = store.cipher.decrypt_json(row["secret"]) if row["secret"] else {}
    return data


def _purge_pending(store: Any) -> None:
    cutoff = (_utcnow() - OAUTH_STATE_TTL * 3).strftime("%Y-%m-%d %H:%M:%S")
    store.db.execute("DELETE FROM oauth_pending WHERE created_at < ?", (cutoff,))


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _parse_ts(text: Any) -> datetime | None:
    try:
        return datetime.strptime(str(text)[:19], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# Токены аккаунта
# --------------------------------------------------------------------------- #

_locks: dict[int, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(account_id: int) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(int(account_id), threading.Lock())


def _row(store: Any, account_id: int) -> Any:
    row = store.db.query_one(
        "SELECT id, platform, label, oauth_secret, oauth_state, oauth_alerted FROM accounts"
        " WHERE id = ? AND deleted_at IS NULL", (int(account_id),))
    if not row:
        raise KeyError(f"account not found: {account_id}")
    return row


def load_tokens(store: Any, account_id: int) -> dict:
    row = _row(store, account_id)
    return store.cipher.decrypt_json(row["oauth_secret"]) if row["oauth_secret"] else {}


def save_connection(store: Any, account_id: int, tokens: dict, remote_id: str, remote_name: str, scope: str,
                    use_method: str = "") -> dict:
    """Итог входа: токены (зашифрованы), канал/пользователь, состояние ok. ``use_method`` — сразу публиковать им.
    Один токен на канал: тот же канал/пользователь уже подключён к другому аккаунту — отказ (два аккаунта сервиса
    грузили бы в одно место, а лишний токен съедает лимит Google в 100 токенов)."""
    if remote_id:
        other = store.db.query_one(
            "SELECT label FROM accounts WHERE oauth_remote_id = ? AND id != ? AND oauth_secret != ''"
            " AND deleted_at IS NULL AND platform = (SELECT platform FROM accounts WHERE id = ?)",
            (str(remote_id), int(account_id), int(account_id)))
        if other:
            raise OfficialApiError(f"Этот канал уже подключён к аккаунту «{other['label']}» — подключите там "
                                   "или отключите API у него")
    sets = ("oauth_secret = ?, oauth_remote_id = ?, oauth_remote_name = ?, oauth_scope = ?, oauth_state = 'ok',"
            " oauth_reason = '', oauth_alerted = '', oauth_checked_at = CURRENT_TIMESTAMP,"
            " oauth_connected_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP")
    params: list[Any] = [store.cipher.encrypt_json(tokens), str(remote_id or "")[:200], str(remote_name or "")[:200],
                         str(scope or "")[:500]]
    if use_method:
        sets += ", publish_method = ?"
        params.append(use_method)
    store.db.execute(f"UPDATE accounts SET {sets} WHERE id = ?", (*params, int(account_id)))
    return store.get_account(int(account_id))


def disconnect(store: Any, account_id: int) -> dict:
    """Забыть токен у себя (в Google/TikTok доступ отзывается в их настройках). Способ — обратно cookie."""
    store.get_account(int(account_id))
    store.db.execute(
        "UPDATE accounts SET oauth_secret = '', oauth_state = '', oauth_reason = '', oauth_alerted = '',"
        " oauth_scope = '', publish_method = CASE WHEN publish_method IN ('api', 'inbox') THEN 'cookies'"
        " ELSE publish_method END, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (int(account_id),))
    return store.get_account(int(account_id))


def expires_at(expires_in: Any, now: float | None = None) -> float:
    try:
        seconds = float(expires_in)
    except (TypeError, ValueError):
        seconds = 3600.0
    return (now if now is not None else time.time()) + max(0.0, seconds)


def access_token(store: Any, account_id: int, refresher: Callable[[dict], dict], force: bool = False) -> str:
    """Действующий access-токен аккаунта; протух (или ``force``) — обновить через ``refresher(tokens) -> new``.

    Обновление под замком аккаунта, а запись — сравнением-с-заменой по прежнему шифртексту: два потока не
    обновят один refresh-токен дважды (у TikTok второй вызов со старым токеном уже отказ), а новый refresh-токен
    сохраняется одной записью сразу после ответа. ``refresher`` бросает ``TokenRevoked`` на invalid_grant."""
    with _lock_for(account_id):
        row = _row(store, account_id)
        if not row["oauth_secret"]:
            raise NotConnected("Аккаунт не подключён к официальному API — нажмите «Подключить»")
        if row["oauth_state"] == "revoked":
            raise TokenRevoked("API отключён — переподключите аккаунт")
        tokens = store.cipher.decrypt_json(row["oauth_secret"])
        if not force and tokens.get("access_token") and \
                float(tokens.get("expires_at") or 0) - EXPIRY_MARGIN_SECONDS > time.time():
            return str(tokens["access_token"])
        if not tokens.get("refresh_token"):
            mark_state(store, account_id, "revoked", "нет refresh-токена")
            raise TokenRevoked("Нет refresh-токена — переподключите аккаунт")
        try:
            fresh = refresher(dict(tokens))
        except TokenRevoked as exc:
            mark_state(store, account_id, "revoked", str(exc))
            raise
        merged = {**tokens, **{k: v for k, v in fresh.items() if v not in (None, "")}}
        cur = store.db.execute(
            "UPDATE accounts SET oauth_secret = ?, oauth_checked_at = CURRENT_TIMESTAMP WHERE id = ? AND oauth_secret = ?",
            (store.cipher.encrypt_json(merged), int(account_id), row["oauth_secret"]))
        if not cur.rowcount:
            # Токен сменил кто-то ещё (переподключение во время загрузки) — берём его запись.
            current = load_tokens(store, account_id)
            if current.get("access_token"):
                return str(current["access_token"])
            raise OfficialApiError("Токен аккаунта сменился во время обновления — повторите")
        mark_state(store, account_id, "ok")
        return str(merged["access_token"])


# --------------------------------------------------------------------------- #
# Состояние токена и сообщение владельцу
# --------------------------------------------------------------------------- #

PLATFORM_NAMES = {"youtube": "YouTube", "tiktok": "TikTok"}


def alert_text(row: Any) -> str:
    name = PLATFORM_NAMES.get(row["platform"], row["platform"])
    return (f"{name} «{row['label']}»: API отключён — переподключите в «Публикации → Аккаунты» "
            "(кнопка «Переподключить»). Пока не переподключите, публикация этим способом не пойдёт.")


def _send_alert(store: Any, text: str) -> bool:
    from app import notify_tg

    if not notify_tg.is_enabled(store):
        return False
    return notify_tg.send_text(store, text, purpose="account_api") is not None


def mark_state(store: Any, account_id: int, state: str, reason: str = "",
               sender: Callable[[Any, str], bool] | None = None) -> dict:
    """``ok`` / ``revoked`` / ``error``. Отзыв — одно сообщение в Telegram на случай (``oauth_alerted``)."""
    row = _row(store, account_id)
    alerted = row["oauth_alerted"] or ""
    sent = False
    if state == "revoked" and alerted != "revoked":
        try:
            sent = bool((sender or _send_alert)(store, alert_text(row)))
        except Exception as exc:  # noqa: BLE001 - Telegram лёг — состояние всё равно пишем
            log.info("official api alert failed: account=%s %s", account_id, type(exc).__name__)
        if sent:
            alerted = "revoked"
    elif state == "ok":
        alerted = ""
    if state == "error" and row["oauth_state"] == "revoked":
        state = "revoked"  # сбой сети не отменяет отзыв
    store.db.execute(
        "UPDATE accounts SET oauth_state = ?, oauth_reason = ?, oauth_alerted = ?, oauth_checked_at = CURRENT_TIMESTAMP"
        " WHERE id = ?", (state, str(reason or "")[:REASON_MAX], alerted, int(account_id)))
    if state != (row["oauth_state"] or ""):
        log.info("official api state: account=%s %s -> %s", account_id, row["oauth_state"] or "-", state)
    return {"state": state, "sent": sent}


# --------------------------------------------------------------------------- #
# Выбор поставщика публикации
# --------------------------------------------------------------------------- #


def provider_for(store: Any, account: dict) -> Any | None:
    """Поставщик официального способа аккаунта или None — тогда прежний (``app/providers/registry.get_provider``).
    В режиме mock (тесты, разработка) — всегда None: в настоящие API не ходим."""
    from app.settings import settings

    if settings.provider_mode == "mock" or not is_official(account):
        return None
    method = account_method(account)
    if method == "api":
        from app.providers.youtube_api import YouTubeApiProvider

        return YouTubeApiProvider(store, int(account["id"]))
    if method == "inbox":
        from app.providers.tiktok_inbox import TikTokInboxProvider

        return TikTokInboxProvider(store, int(account["id"]))
    return None


def safe_text(message: Any, limit: int = 500) -> str:
    """Текст ошибки площадки без токенов и ключей."""
    from app.providers.base import safe_provider_error

    text = safe_provider_error(str(message or ""), "official api error", limit=limit)
    for marker in ("access_token", "refresh_token", "client_secret", "code_verifier"):
        if marker in text:
            text = _redact_param(text, marker)
    return text


def _redact_param(text: str, name: str) -> str:
    import re

    return re.sub(rf"({name}[\"']?\s*[:=]\s*[\"']?)[^\"'&\s,}}]+", r"\1***", text)


def json_or_empty(response: httpx.Response) -> dict:
    try:
        data = response.json()
    except (ValueError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}
