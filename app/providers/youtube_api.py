"""YouTube Data API v3: вход владельца по OAuth, загрузка ``videos.insert`` (resumable), миниатюра, статистика.

Альтернатива cookie-пути (``app/providers/youtube.py``, youtubei.js) — выбирается у аккаунта
(``publish_method = "api"``, ``app/official_api.py``). Ключи приложения (OAuth client «Web application») владелец
вставляет в «Публикации → Аккаунты → YouTube API»; refresh-токен канала хранится зашифрованным у аккаунта.

Загрузка — по протоколу resumable: сессия (POST с метаданными) → куски PUT с ``Content-Range`` (кратны 256 КиБ) →
308 с ``Range`` до последнего куска → 200/201 с ресурсом видео. 5xx и обрыв сети — пауза и запрос
«сколько дошло» (``Content-Range: bytes */N``), затем дальше с того места. 401 — обновить токен один раз.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from app import official_api as O
from app.providers.base import ProviderResult
from app.publish_format import is_regular_video, youtube_texts
from app.settings import settings

log = logging.getLogger(__name__)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
THUMBNAIL_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
ANALYTICS_URL = "https://youtubeanalytics.googleapis.com/v2/reports"
SCOPES = (
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
)
UPLOAD_SCOPE = SCOPES[0]

CHUNK_SIZE = 8 * 1024 * 1024  # кратно 256 КиБ, как требует протокол
CHUNK_UNIT = 256 * 1024
MAX_RETRIES = 6
RETRY_BASE_SECONDS = 2.0
DEFAULT_CATEGORY = "22"  # People & Blogs — как у YouTube по умолчанию
TITLE_MAX = 100
TAGS_MAX_CHARS = 450  # у YouTube 500 на все теги вместе, с запасом на кавычки
_HASHTAG_RE = re.compile(r"#([\wЀ-ӿ]+)", re.UNICODE)

MAYBE_POSTED = "Ответа от YouTube не дождались после последнего куска: ролик мог выйти — проверьте канал"


# --------------------------------------------------------------------------- #
# OAuth
# --------------------------------------------------------------------------- #


def auth_url(client_id: str, redirect_uri: str, state: str, first_connect: bool) -> str:
    """Окно согласия Google. ``prompt=consent`` — только при первом входе (или после отзыва): каждое согласие —
    новый refresh-токен, а у клиента их не больше 100 на аккаунт Google (старые тихо умирают). Выбор аккаунта
    показываем всегда: у одного входа бывает несколько каналов (Brand Account), Google спросит, какой."""
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "include_granted_scopes": "true",
        "state": state,
        "prompt": "consent select_account" if first_connect else "select_account",
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def _token_error(response: httpx.Response) -> O.OfficialApiError:
    data = O.json_or_empty(response)
    code = str(data.get("error") or "")
    desc = str(data.get("error_description") or "")
    if code == "invalid_grant":
        return O.TokenRevoked("Google отозвал доступ (invalid_grant) — переподключите канал")
    if code in ("invalid_client", "unauthorized_client"):
        return O.OfficialApiError("Google не принял ключи приложения (invalid_client) — проверьте Client ID и секрет")
    if code == "redirect_uri_mismatch":
        return O.OfficialApiError("Адрес возврата не зарегистрирован в Google Cloud (redirect_uri_mismatch)")
    return O.OfficialApiError(O.safe_text(f"Google token: {response.status_code} {code} {desc}".strip(), 300))


def exchange_code(store: Any, code: str, redirect_uri: str, proxy_url: str = "") -> dict:
    client_id, client_secret = O.client_credentials(store, "youtube")
    with O.http_client(proxy_url) as http:
        response = http.post(TOKEN_URL, data={
            "code": code, "client_id": client_id, "client_secret": client_secret,
            "redirect_uri": redirect_uri, "grant_type": "authorization_code"})
    if response.status_code != 200:
        raise _token_error(response)
    data = O.json_or_empty(response)
    if not data.get("access_token"):
        raise O.OfficialApiError("Google не вернул access-токен")
    return {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token") or "",
        "expires_at": O.expires_at(data.get("expires_in")),
        "scope": data.get("scope") or "",
    }


def make_refresher(store: Any, proxy_url: str = ""):
    def refresh(tokens: dict) -> dict:
        client_id, client_secret = O.client_credentials(store, "youtube")
        try:
            with O.http_client(proxy_url) as http:
                response = http.post(TOKEN_URL, data={
                    "client_id": client_id, "client_secret": client_secret,
                    "refresh_token": tokens["refresh_token"], "grant_type": "refresh_token"})
        except httpx.HTTPError as exc:
            raise O.OfficialApiError(f"Google token: сеть ({type(exc).__name__})") from exc
        if response.status_code != 200:
            raise _token_error(response)
        data = O.json_or_empty(response)
        if not data.get("access_token"):
            raise O.OfficialApiError("Google не вернул access-токен")
        # Google обычно refresh-токен не меняет; пришёл новый — берём его.
        out = {"access_token": data["access_token"], "expires_at": O.expires_at(data.get("expires_in"))}
        if data.get("refresh_token"):
            out["refresh_token"] = data["refresh_token"]
        return out

    return refresh


def my_channel(access_token: str, proxy_url: str = "") -> dict:
    """Канал, на который выдан токен: ``channels.list(mine=true)``."""
    with O.http_client(proxy_url) as http:
        response = http.get(f"{API}/channels", params={"part": "snippet", "mine": "true"},
                            headers={"Authorization": f"Bearer {access_token}"})
    if response.status_code != 200:
        raise O.OfficialApiError(_api_error_text(response, "channels.list"))
    items = O.json_or_empty(response).get("items") or []
    if not items:
        raise O.OfficialApiError("У выбранного аккаунта Google нет канала YouTube — создайте канал или выберите другой")
    item = items[0]
    return {"id": item.get("id") or "", "title": (item.get("snippet") or {}).get("title") or ""}


def connect(store: Any, account_id: int, code: str, redirect_uri: str, use_method: bool = False) -> dict:
    """Код из окна согласия → токены → канал → сохранить у аккаунта. Google не дал refresh-токен (согласие
    уже было) — берём прежний, если он есть; нет — просим войти с согласием."""
    proxy_url = store.get_account_proxy_url(int(account_id))
    tokens = exchange_code(store, code, redirect_uri, proxy_url)
    scope = tokens.pop("scope", "")
    if scope and UPLOAD_SCOPE not in scope.split():
        raise O.OfficialApiError("Не выдано право на загрузку видео — при входе отметьте все галочки")
    if not tokens.get("refresh_token"):
        previous = O.load_tokens(store, int(account_id))
        if not previous.get("refresh_token"):
            raise O.OfficialApiError("Google не выдал refresh-токен — нажмите «Переподключить» (с согласием)")
        tokens["refresh_token"] = previous["refresh_token"]
    channel = my_channel(tokens["access_token"], proxy_url)
    return O.save_connection(store, int(account_id), tokens, channel["id"], channel["title"], scope,
                             use_method="api" if use_method else "")


# --------------------------------------------------------------------------- #
# Загрузка
# --------------------------------------------------------------------------- #


def _api_error(response: httpx.Response) -> tuple[str, str]:
    data = O.json_or_empty(response)
    err = data.get("error") if isinstance(data.get("error"), dict) else {}
    reasons = [str(e.get("reason") or "") for e in (err.get("errors") or []) if isinstance(e, dict)]
    return (reasons[0] if reasons else str(err.get("status") or "")), str(err.get("message") or "")


_REASON_TEXT = {
    "quotaExceeded": "Исчерпана дневная квота YouTube API — повторите завтра",
    "uploadLimitExceeded": "YouTube: канал исчерпал лимит загрузок на сегодня — повторите позже",
    "rateLimitExceeded": "YouTube: слишком часто — повторите через несколько минут",
    "invalidTitle": "YouTube не принял заголовок (пустой, длиннее 100 символов или с < >)",
    "invalidDescription": "YouTube не принял описание (длиннее 5000 байт или с < >)",
    "invalidTags": "YouTube не принял теги",
    "invalidCategoryId": "YouTube не принял категорию (YOUTUBE_CATEGORY_ID)",
    "forbidden": "YouTube запретил загрузку этим токеном",
    "insufficientPermissions": "У токена нет права на загрузку — переподключите канал со всеми галочками",
    "youtubeSignupRequired": "У аккаунта Google нет канала YouTube",
}


def _api_error_text(response: httpx.Response, what: str) -> str:
    reason, message = _api_error(response)
    if reason in _REASON_TEXT:
        return _REASON_TEXT[reason]
    return O.safe_text(f"YouTube {what}: {response.status_code} {reason} {message}".strip(), 400)


def tags_from_text(*texts: str) -> list[str]:
    """Хэштеги из заголовка и описания → теги видео (без #, без повторов, в пределах лимита YouTube)."""
    seen: dict[str, str] = {}
    for text in texts:
        for tag in _HASHTAG_RE.findall(text or ""):
            key = tag.lower()
            if key not in seen and key != "shorts":
                seen[key] = tag
    out: list[str] = []
    total = 0
    for tag in seen.values():
        if total + len(tag) + 1 > TAGS_MAX_CHARS:
            break
        out.append(tag)
        total += len(tag) + 1
    return out


def video_resource(title: str, description: str, privacy: str, *, synthetic: bool, category: str = "",
                   made_for_kids: bool = False) -> dict:
    title = re.sub(r"[<>]", "", title or "").strip()[:TITLE_MAX] or "Видео"
    description = re.sub(r"[<>]", "", description or "")
    privacy = (privacy or "public").lower()
    if privacy not in ("public", "unlisted", "private"):
        privacy = "public"
    snippet: dict[str, Any] = {"title": title, "description": description,
                               "categoryId": str(category or DEFAULT_CATEGORY)}
    tags = tags_from_text(title, description)
    if tags:
        snippet["tags"] = tags
    return {
        "snippet": snippet,
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": bool(made_for_kids),
                   "containsSyntheticMedia": bool(synthetic)},
    }


def _next_offset(response: httpx.Response) -> int:
    """308 Resume Incomplete: ``Range: bytes=0-N`` → следующий байт N+1; нет заголовка — ничего не дошло."""
    rng = response.headers.get("range") or ""
    match = re.search(r"bytes=\d+-(\d+)", rng)
    return int(match.group(1)) + 1 if match else 0


class UploadError(Exception):
    def __init__(self, message: str, maybe_posted: bool = False, auth: bool = False) -> None:
        super().__init__(message)
        self.maybe_posted = maybe_posted
        self.auth = auth


def resumable_upload(http: httpx.Client, token: str, file_path: Path, metadata: dict,
                     chunk_size: int | None = None, max_retries: int | None = None) -> dict:
    """Весь протокол resumable на одном клиенте. Возвращает ресурс видео. ``UploadError(auth=True)`` — 401 на старте
    (токен обновить и повторить). После последнего куска без ответа — ``maybe_posted``."""
    chunk_size = int(chunk_size or CHUNK_SIZE)
    chunk_size = max(CHUNK_UNIT, chunk_size - chunk_size % CHUNK_UNIT)
    max_retries = MAX_RETRIES if max_retries is None else int(max_retries)
    total = file_path.stat().st_size
    if total <= 0:
        raise UploadError("Файл ролика пустой")
    auth = {"Authorization": f"Bearer {token}"}
    try:
        start = http.post(UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"}, json=metadata,
                          headers={**auth, "X-Upload-Content-Length": str(total), "X-Upload-Content-Type": "video/*"})
    except httpx.HTTPError as exc:
        raise UploadError(f"YouTube: сессия загрузки не открылась ({type(exc).__name__})") from exc
    if start.status_code == 401:
        raise UploadError("YouTube: токен не принят", auth=True)
    if start.status_code != 200 or not start.headers.get("location"):
        raise UploadError(_api_error_text(start, "videos.insert"))
    session = start.headers["location"]
    offset = 0
    retries = 0
    sent_last = False
    with file_path.open("rb") as fh:
        while True:
            fh.seek(offset)
            data = fh.read(chunk_size)
            end = offset + len(data) - 1
            sent_last = end >= total - 1
            try:
                response = http.put(session, content=data, headers={
                    **auth, "Content-Range": f"bytes {offset}-{end}/{total}"})
                status = response.status_code
            except httpx.HTTPError as exc:
                response, status = None, 0
                log.info("youtube api chunk failed: offset=%s %s", offset, type(exc).__name__)
            if status in (200, 201):
                body = O.json_or_empty(response)
                if not body.get("id"):
                    raise UploadError("YouTube принял файл, но не вернул id видео", maybe_posted=True)
                return body
            if status == 308:
                offset = _next_offset(response)
                retries = 0
                continue
            if status and status < 500 and status not in (408, 429):
                raise UploadError(_api_error_text(response, "upload"))
            # 5xx / 408 / 429 / сеть: пауза и спросить, сколько дошло.
            retries += 1
            if retries > max_retries:
                raise UploadError(f"YouTube: загрузка оборвалась после {max_retries} повторов",
                                  maybe_posted=sent_last)
            O.sleep(min(60.0, RETRY_BASE_SECONDS * (2 ** (retries - 1))))
            try:
                probe = http.put(session, content=b"", headers={**auth, "Content-Range": f"bytes */{total}"})
            except httpx.HTTPError:
                continue  # повторим тот же кусок
            if probe.status_code in (200, 201):
                body = O.json_or_empty(probe)
                if body.get("id"):
                    return body
            elif probe.status_code == 308:
                offset = _next_offset(probe)
            elif probe.status_code in (404, 410):
                raise UploadError("YouTube: сессия загрузки истекла — повторите публикацию")


def set_thumbnail(http: httpx.Client, token: str, video_id: str, path: Path) -> str:
    """Миниатюра обычного (16:9) видео. Не вышло — не беда: текст причины в ответ, ролик уже на канале."""
    try:
        if not path.is_file():
            return "файла обложки нет"
        kind = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
        response = http.post(THUMBNAIL_URL, params={"videoId": video_id, "uploadType": "media"},
                             content=path.read_bytes(), headers={"Authorization": f"Bearer {token}",
                                                                 "Content-Type": kind})
    except (OSError, httpx.HTTPError) as exc:
        return type(exc).__name__
    if response.status_code == 200:
        return ""
    return _api_error_text(response, "thumbnails.set")


def _made_for_kids() -> bool:
    return str(settings.youtube_made_for_kids or "").strip().lower() in ("true", "yes", "1", "on")


class YouTubeApiProvider:
    platform = "youtube"

    def __init__(self, store: Any, account_id: int) -> None:
        self.store = store
        self.account_id = int(account_id)

    def _token(self, proxy_url: str, force: bool = False) -> str:
        return O.access_token(self.store, self.account_id, make_refresher(self.store, proxy_url), force=force)

    def upload(self, *, file_path: Path, title: str, description: str, privacy: str, account_label: str,
               proxy_url: str = "", video_format: str = "9:16", thumbnail_path: str = "", channel: str = "",
               **_ignored: Any) -> ProviderResult:
        account = self.store.get_account(self.account_id)
        remote_channel = account.get("oauth_remote_id") or ""
        # Канал у аккаунта задан UC-id (для cookie-пути), а токен выдан на другой — не грузим не туда.
        if channel.startswith("UC") and remote_channel and channel != remote_channel:
            return ProviderResult(status="failed", error=(
                f"Токен API выдан на канал {account.get('oauth_remote_name') or remote_channel}, а у аккаунта указан "
                f"{channel} — переподключите нужный канал или поправьте поле «Канал YouTube»"))
        title, description = youtube_texts(video_format, title, description)
        metadata = video_resource(title, description, privacy, synthetic=bool(account.get("ai_label")),
                                  category=settings.youtube_category_id, made_for_kids=_made_for_kids())
        try:
            token = self._token(proxy_url)
            with O.http_client(proxy_url) as http:
                try:
                    video = resumable_upload(http, token, Path(file_path), metadata)
                except UploadError as exc:
                    if not exc.auth:
                        raise
                    token = self._token(proxy_url, force=True)
                    video = resumable_upload(http, token, Path(file_path), metadata)
                video_id = str(video.get("id") or "")
                thumb_error = ""
                if thumbnail_path and is_regular_video(self.platform, video_format):
                    thumb_error = set_thumbnail(http, token, video_id, Path(thumbnail_path))
        except O.TokenRevoked as exc:
            return ProviderResult(status="failed", error=f"YouTube API отключён — переподключите канал ({exc})")
        except O.OfficialApiError as exc:
            O.mark_state(self.store, self.account_id, "error", str(exc))
            return ProviderResult(status="failed", error=str(exc))
        except UploadError as exc:
            return ProviderResult(status="failed", error=O.safe_text(str(exc)), maybe_posted=exc.maybe_posted)
        O.mark_state(self.store, self.account_id, "ok")
        status = video.get("status") or {}
        log.info("youtube api upload ok: account=%s video_id=%s channel=%s privacy=%s", account_label, video_id,
                 remote_channel or "?", status.get("privacyStatus"))
        response: dict[str, Any] = {"method": "api", "videoId": video_id, "channel": {
            "id": remote_channel, "name": account.get("oauth_remote_name") or ""},
            "privacyStatus": status.get("privacyStatus") or "", "uploadStatus": status.get("uploadStatus") or ""}
        if thumb_error:
            response["thumbnailError"] = thumb_error
        if video_format != "9:16":
            response["publish_as"] = "video" if is_regular_video(self.platform, video_format) else "shorts"
        return ProviderResult(status="succeeded", remote_id=video_id,
                              remote_url=f"https://youtu.be/{video_id}" if video_id else "", response=response)


# --------------------------------------------------------------------------- #
# Статистика (запасной путь — yt-dlp в app/platform_stats.py)
# --------------------------------------------------------------------------- #


def fetch_stats(store: Any, account_id: int, video_id: str, published: str = "") -> dict:
    """Просмотры/лайки/комментарии — Data API (свежие), репосты и средний % просмотра — Analytics API
    (с задержкой в сутки-двое; нет данных — без них). Ошибка — исключение: сбор возьмёт yt-dlp."""
    if not video_id:
        raise O.OfficialApiError("нет id видео")
    proxy_url = store.get_account_proxy_url(int(account_id))
    token = O.access_token(store, int(account_id), make_refresher(store, proxy_url))
    auth = {"Authorization": f"Bearer {token}"}
    with O.http_client(proxy_url) as http:
        response = http.get(f"{API}/videos", params={"part": "statistics", "id": video_id}, headers=auth)
        if response.status_code != 200:
            raise O.OfficialApiError(_api_error_text(response, "videos.list"))
        items = O.json_or_empty(response).get("items") or []
        if not items:
            raise O.OfficialApiError("YouTube не нашёл видео (удалено или скрыто?)")
        raw = items[0].get("statistics") or {}
        stats: dict[str, Any] = {"views": _int(raw.get("viewCount")), "likes": _int(raw.get("likeCount")),
                                 "comments": _int(raw.get("commentCount")), "shares": None, "source": "youtube_api"}
        start = (published or "")[:10] or "2020-01-01"
        try:
            report = http.get(ANALYTICS_URL, headers=auth, params={
                "ids": "channel==MINE", "startDate": start, "endDate": date.today().isoformat(),
                "metrics": "views,shares,averageViewPercentage", "filters": f"video=={video_id}"})
            if report.status_code == 200:
                body = O.json_or_empty(report)
                names = [h.get("name") for h in body.get("columnHeaders") or []]
                rows = body.get("rows") or []
                if rows:
                    row = dict(zip(names, rows[0]))
                    stats["shares"] = _int(row.get("shares"))
                    pct = row.get("averageViewPercentage")
                    if isinstance(pct, (int, float)):
                        stats["avg_retention"] = round(float(pct) / 100.0, 4)
        except httpx.HTTPError:
            pass
    return stats


def _int(value: Any) -> int | None:
    try:
        return None if value is None else max(0, int(value))
    except (TypeError, ValueError):
        return None
