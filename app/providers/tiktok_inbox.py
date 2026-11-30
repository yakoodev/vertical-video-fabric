"""TikTok Content Posting API «во входящие» (scope ``video.upload``, ``FILE_UPLOAD``).

Сервис кладёт черновик во входящие приложения TikTok, владелец открывает уведомление и жмёт «Опубликовать» сам
(в течение 24 часов, не больше 5 черновиков за сутки). Альтернатива TiktokAutoUploader по cookie
(``app/providers/tiktok.py``) — выбирается у аккаунта (``publish_method = "inbox"``, ``app/official_api.py``).

Вход — Login Kit с PKCE (``code_challenge`` — SHA256 в hex, как в документации TikTok). Access-токен живёт 2 ч,
refresh — 180 дней и МЕНЯЕТСЯ при каждом обновлении (старый сразу умирает): обновление под замком аккаунта и
одной записью (``official_api.access_token``).

Загрузка: init (размер, кусок, число кусков) → PUT кусков на ``upload_url`` (206 — дальше, 201 — всё) →
опрос статуса до ``SEND_TO_USER_INBOX``. Подпись во входящие не уходит — она приходит владельцу в Telegram
блоком для копирования.
"""

from __future__ import annotations

import html
import logging
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from app import official_api as O
from app.cookies import tiktok_caption
from app.providers.base import ProviderResult

log = logging.getLogger(__name__)

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
USER_INFO_URL = "https://open.tiktokapis.com/v2/user/info/"
INIT_URL = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
STATUS_URL = "https://open.tiktokapis.com/v2/post/publish/status/fetch/"
SCOPES = ("user.info.basic", "video.upload")

MIB = 1024 * 1024
MIN_CHUNK = 5 * MIB       # меньше — файл целиком одним куском
MAX_SINGLE = 64 * MIB     # до стольких — одним куском
CHUNK_SIZE = 10 * MIB     # иначе куски по 10 МиБ, последний забирает остаток (≤ 128 МиБ)
MAX_CHUNKS = 1000
CHUNK_RETRIES = 4
RETRY_BASE_SECONDS = 2.0
POLL_SECONDS = 5.0
POLL_TIMEOUT_SECONDS = 300.0

INBOX_NOTE = "черновик во входящих — опубликуйте в приложении TikTok в течение 24 часов"

_ERROR_TEXT = {
    "spam_risk_too_many_pending_share": ("TikTok: во входящих уже 5 неопубликованных черновиков за сутки — "
                                         "опубликуйте или удалите их в приложении, потом повторите"),
    "spam_risk_user_banned_from_posting": "TikTok запретил этому аккаунту новые публикации",
    "spam_risk_too_many_posts": "TikTok: дневной лимит публикаций аккаунта исчерпан — повторите завтра",
    "rate_limit_exceeded": "TikTok: слишком часто (лимит 6 запросов в минуту) — повторите через минуту",
    "scope_not_authorized": "У токена TikTok нет права video.upload — переподключите аккаунт",
    "access_token_invalid": "TikTok не принял токен — переподключите аккаунт",
    "invalid_param": "TikTok не принял параметры загрузки",
}


# --------------------------------------------------------------------------- #
# OAuth
# --------------------------------------------------------------------------- #


def auth_url(client_key: str, redirect_uri: str, state: str, code_challenge: str = "") -> str:
    params = {"client_key": client_key, "response_type": "code", "scope": ",".join(SCOPES),
              "redirect_uri": redirect_uri, "state": state}
    if code_challenge:
        params["code_challenge"] = code_challenge
        params["code_challenge_method"] = "S256"
    return f"{AUTH_URL}?{urlencode(params)}"


def _token_error(response: httpx.Response) -> O.OfficialApiError:
    data = O.json_or_empty(response)
    code = str(data.get("error") or "")
    desc = str(data.get("error_description") or "")
    if code == "invalid_grant" or "refresh_token" in desc.lower() and "invalid" in desc.lower():
        return O.TokenRevoked("TikTok отозвал доступ (invalid_grant) — переподключите аккаунт")
    if code in ("invalid_client", "unauthorized_client"):
        return O.OfficialApiError("TikTok не принял ключи приложения (client key / secret)")
    return O.OfficialApiError(O.safe_text(f"TikTok token: {response.status_code} {code} {desc}".strip(), 300))


def _token_fields(data: dict) -> dict:
    if not data.get("access_token"):
        raise _token_error_from(data)
    return {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token") or "",
        "expires_at": O.expires_at(data.get("expires_in")),
        "refresh_expires_at": O.expires_at(data["refresh_expires_in"]) if data.get("refresh_expires_in") else 0,
        "open_id": data.get("open_id") or "",
        "scope": data.get("scope") or "",
    }


def _token_error_from(data: dict) -> O.OfficialApiError:
    code = str(data.get("error") or "")
    if code == "invalid_grant":
        return O.TokenRevoked("TikTok отозвал доступ (invalid_grant) — переподключите аккаунт")
    return O.OfficialApiError(O.safe_text(f"TikTok не вернул токен: {code} {data.get('error_description') or ''}"))


def exchange_code(store: Any, code: str, redirect_uri: str, code_verifier: str = "", proxy_url: str = "") -> dict:
    client_key, client_secret = O.client_credentials(store, "tiktok")
    form = {"client_key": client_key, "client_secret": client_secret, "code": code,
            "grant_type": "authorization_code", "redirect_uri": redirect_uri}
    if code_verifier:
        form["code_verifier"] = code_verifier
    with O.http_client(proxy_url) as http:
        response = http.post(TOKEN_URL, data=form)
    if response.status_code != 200:
        raise _token_error(response)
    return _token_fields(O.json_or_empty(response))


def make_refresher(store: Any, proxy_url: str = ""):
    def refresh(tokens: dict) -> dict:
        client_key, client_secret = O.client_credentials(store, "tiktok")
        try:
            with O.http_client(proxy_url) as http:
                response = http.post(TOKEN_URL, data={
                    "client_key": client_key, "client_secret": client_secret,
                    "grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]})
        except httpx.HTTPError as exc:
            raise O.OfficialApiError(f"TikTok token: сеть ({type(exc).__name__})") from exc
        if response.status_code != 200:
            raise _token_error(response)
        fresh = _token_fields(O.json_or_empty(response))
        if not fresh["refresh_token"]:
            fresh.pop("refresh_token")  # не затирать прежний пустым
        return fresh

    return refresh


def user_info(access_token: str, proxy_url: str = "") -> dict:
    with O.http_client(proxy_url) as http:
        response = http.get(USER_INFO_URL, params={"fields": "open_id,display_name"},
                            headers={"Authorization": f"Bearer {access_token}"})
    user = (O.json_or_empty(response).get("data") or {}).get("user") or {}
    return {"open_id": user.get("open_id") or "", "display_name": user.get("display_name") or ""}


def connect(store: Any, account_id: int, code: str, redirect_uri: str, code_verifier: str = "",
            use_method: bool = False) -> dict:
    proxy_url = store.get_account_proxy_url(int(account_id))
    tokens = exchange_code(store, code, redirect_uri, code_verifier, proxy_url)
    scope = tokens.pop("scope", "")
    if scope and "video.upload" not in scope.replace(" ", "").split(","):
        raise O.OfficialApiError("Не выдано право video.upload — при входе разрешите загрузку видео")
    if not tokens.get("refresh_token"):
        raise O.OfficialApiError("TikTok не выдал refresh-токен — повторите вход")
    try:
        info = user_info(tokens["access_token"], proxy_url)
    except httpx.HTTPError:
        info = {}
    open_id = tokens.get("open_id") or info.get("open_id") or ""
    return O.save_connection(store, int(account_id), tokens, open_id, info.get("display_name") or "", scope,
                             use_method="inbox" if use_method else "")


# --------------------------------------------------------------------------- #
# Загрузка во входящие
# --------------------------------------------------------------------------- #


def chunk_plan(size: int) -> tuple[int, int]:
    """(chunk_size, total_chunk_count) по правилам TikTok: < 5 МиБ и до 64 МиБ — одним куском; больше — куски
    CHUNK_SIZE, число — вниз, последний кусок забирает остаток."""
    if size <= 0:
        raise ValueError("пустой файл")
    if size <= MAX_SINGLE:
        return size, 1
    chunk = max(MIN_CHUNK, CHUNK_SIZE)
    count = size // chunk
    if count > MAX_CHUNKS:
        chunk = -(-size // MAX_CHUNKS)
        count = size // chunk
    return chunk, count


def _ranges(size: int, chunk: int, count: int) -> list[tuple[int, int]]:
    out = []
    for index in range(count):
        start = index * chunk
        end = size - 1 if index == count - 1 else start + chunk - 1
        out.append((start, end))
    return out


class InboxError(Exception):
    def __init__(self, message: str, auth: bool = False, revoked: bool = False) -> None:
        super().__init__(message)
        self.auth = auth
        self.revoked = revoked


def _api_error(response: httpx.Response, what: str) -> InboxError:
    data = O.json_or_empty(response)
    err = data.get("error") if isinstance(data.get("error"), dict) else {}
    code = str(err.get("code") or "")
    text = _ERROR_TEXT.get(code) or O.safe_text(
        f"TikTok {what}: {response.status_code} {code} {err.get('message') or ''}".strip(), 300)
    return InboxError(text, auth=code == "access_token_invalid", revoked=code == "scope_not_authorized")


def init_upload(http: httpx.Client, token: str, size: int) -> dict:
    chunk, count = chunk_plan(size)
    response = http.post(INIT_URL, json={"source_info": {"source": "FILE_UPLOAD", "video_size": size,
                                                         "chunk_size": chunk, "total_chunk_count": count}},
                         headers={"Authorization": f"Bearer {token}",
                                  "Content-Type": "application/json; charset=UTF-8"})
    if response.status_code != 200:
        raise _api_error(response, "init")
    data = O.json_or_empty(response).get("data") or {}
    if not data.get("upload_url") or not data.get("publish_id"):
        raise InboxError("TikTok не выдал адрес загрузки")
    return {"publish_id": data["publish_id"], "upload_url": data["upload_url"], "chunk": chunk, "count": count}


def _content_type(path: Path) -> str:
    return {".mov": "video/quicktime", ".webm": "video/webm"}.get(path.suffix.lower(), "video/mp4")


def put_chunks(http: httpx.Client, upload_url: str, path: Path, chunk: int, count: int) -> int:
    size = path.stat().st_size
    kind = _content_type(path)
    sent = 0
    with path.open("rb") as fh:
        for index, (start, end) in enumerate(_ranges(size, chunk, count)):
            fh.seek(start)
            data = fh.read(end - start + 1)
            last = index == count - 1
            for attempt in range(CHUNK_RETRIES + 1):
                try:
                    response = http.put(upload_url, content=data, headers={
                        "Content-Type": kind, "Content-Range": f"bytes {start}-{end}/{size}"})
                    status = response.status_code
                except httpx.HTTPError:
                    status = 0
                if status in (201, 206) or (status == 200 and last):
                    break
                if status and status < 500:
                    if status == 403:
                        raise InboxError("TikTok: адрес загрузки истёк (дольше часа) — повторите публикацию")
                    raise InboxError(f"TikTok не принял кусок {index + 1}/{count} (код {status})")
                if attempt >= CHUNK_RETRIES:
                    raise InboxError(f"TikTok: кусок {index + 1}/{count} не ушёл после {CHUNK_RETRIES} повторов")
                O.sleep(RETRY_BASE_SECONDS * (2 ** attempt))
            sent += 1
    return sent


def poll_status(http: httpx.Client, token: str, publish_id: str) -> dict:
    """До ``SEND_TO_USER_INBOX`` / ``PUBLISH_COMPLETE`` / ``FAILED`` или таймаута (тогда — ``PROCESSING_UPLOAD``)."""
    waited = 0.0
    last: dict = {}
    while True:
        try:
            response = http.post(STATUS_URL, json={"publish_id": publish_id},
                                 headers={"Authorization": f"Bearer {token}",
                                          "Content-Type": "application/json; charset=UTF-8"})
            if response.status_code == 200:
                last = O.json_or_empty(response).get("data") or {}
        except httpx.HTTPError:
            pass
        status = str(last.get("status") or "")
        if status in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE", "FAILED"):
            return last
        if waited >= POLL_TIMEOUT_SECONDS:
            return last or {"status": "PROCESSING_UPLOAD"}
        O.sleep(POLL_SECONDS)
        waited += POLL_SECONDS


def inbox_message(account_label: str, caption: str, title: str) -> str:
    """Владельцу в Telegram (HTML): что сделать и подпись блоком для копирования."""
    head = (f"📥 TikTok «{html.escape(account_label)}»: {INBOX_NOTE}.\n"
            f"Ролик: «{html.escape(title or 'без названия')}». Откройте уведомление TikTok → вставьте подпись → "
            "«Опубликовать».")
    return f"{head}\n\nПодпись:\n<pre><code class=\"language-text\">{html.escape(caption)}</code></pre>"


def _notify_owner(store: Any, text: str) -> bool:
    from app import notify_tg

    try:
        if not notify_tg.is_enabled(store):
            return False
        return notify_tg.send_text(store, text, purpose="tiktok_inbox", parse_mode="HTML") is not None
    except Exception as exc:  # noqa: BLE001 - уведомление не валит публикацию
        log.info("tiktok inbox telegram note failed: %s", type(exc).__name__)
        return False


class TikTokInboxProvider:
    platform = "tiktok"

    def __init__(self, store: Any, account_id: int) -> None:
        self.store = store
        self.account_id = int(account_id)

    def _token(self, proxy_url: str, force: bool = False) -> str:
        return O.access_token(self.store, self.account_id, make_refresher(self.store, proxy_url), force=force)

    def upload(self, *, file_path: Path, title: str, description: str, account_label: str, proxy_url: str = "",
               **_ignored: Any) -> ProviderResult:
        path = Path(file_path)
        caption = tiktok_caption(title, description)
        try:
            size = path.stat().st_size
            token = self._token(proxy_url)
            with O.http_client(proxy_url) as http:
                try:
                    init = init_upload(http, token, size)
                except InboxError as exc:
                    if not exc.auth:
                        raise
                    token = self._token(proxy_url, force=True)
                    init = init_upload(http, token, size)
                put_chunks(http, init["upload_url"], path, init["chunk"], init["count"])
                status = poll_status(http, token, init["publish_id"])
        except O.TokenRevoked as exc:
            return ProviderResult(status="failed", error=f"TikTok API отключён — переподключите аккаунт ({exc})")
        except O.OfficialApiError as exc:
            O.mark_state(self.store, self.account_id, "error", str(exc))
            return ProviderResult(status="failed", error=str(exc))
        except InboxError as exc:
            if exc.revoked:
                O.mark_state(self.store, self.account_id, "revoked", str(exc))
            return ProviderResult(status="failed", error=str(exc))
        except OSError as exc:
            return ProviderResult(status="failed", error=f"Файл ролика не прочитать: {type(exc).__name__}")
        O.mark_state(self.store, self.account_id, "ok")
        state = str(status.get("status") or "")
        if state == "FAILED":
            reason = str(status.get("fail_reason") or "неизвестно")
            return ProviderResult(status="failed", error=f"TikTok не принял ролик: {reason}",
                                  response={"method": "inbox", "publish_id": init["publish_id"], "status": state})
        sent = _notify_owner(self.store, inbox_message(account_label, caption, title))
        log.info("tiktok inbox upload ok: account=%s publish_id=%s status=%s telegram=%s", account_label,
                 init["publish_id"], state or "?", sent)
        response = {"method": "inbox", "inbox": True, "publish_id": init["publish_id"], "status": state,
                    "note": INBOX_NOTE, "caption": caption, "telegram": sent}
        if state not in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
            response["note"] = "TikTok ещё обрабатывает ролик — черновик появится во входящих; опубликуйте за 24 часа"
        return ProviderResult(status="succeeded", response=response)
