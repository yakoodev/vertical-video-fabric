"""Продление входа YouTube по cookie: раз в ~10 минут — POST accounts.google.com/RotateCookies, свежие cookie обратно.

Почему (docs/research/youtube-autoupload-2026-11-30.md): короткая часть входа Google — ``__Secure-1PSIDTS`` /
``__Secure-3PSIDTS`` и семейство ``*SIDCC`` — живёт минуты; браузер сам перевыпускает её примерно раз в 10 минут
через RotateCookies, а старые значения Google потом отвергает. Сервис этого не делал, и вход умирал за день-два
(10–16.11: 401, потом «канал не найден у этого входа»). Браузером YouTube сервис не ходит (``node/session-keepalive.cjs``:
страница YouTube без cookie Google стирает вход), поэтому продление — одним HTTP-запросом, без браузера.

Запрос — как в notebooklm-py #345 и Gemini-API (Google его не документирует)::

    POST https://accounts.google.com/RotateCookies
    Content-Type: application/json
    Origin: https://accounts.google.com
    Cookie: <cookie аккаунта для accounts.google.com: .google.com и accounts.google.com>
    [000,"-0000000000000000000"]

Ответ 200 — тело ``)]}'`` + ``[["identity.hfcr",600],…]`` и Set-Cookie со свежими ``__Secure-*PSIDTS`` (и ``*SIDCC``).
Вслед за ним, как в downtify (PR #613), — тот же запрос на accounts.youtube.com с cookie youtube.com
(``YT_ROTATE_YOUTUBE_DOMAIN=0`` выключает); его сбой ничего не решает.

Правила:

* только аккаунты YouTube со способом публикации «cookie», вход жив (не ``needs_reauth``), переключатель аккаунта
  (``accounts.gsession_rotate``: NULL — включено, 0/1 — своё);
* всегда через прокси аккаунта по его правилу (``store.get_account_proxy_url``: свой прокси или явно разрешённое
  владельцем); без него — не ходим, напрямую — никогда. UA — сохранённый у аккаунта;
* интервал ``YT_ROTATION_MINUTES`` (10) ± 20 %;
* свежие cookie — обратно в зашифрованную банку одной транзакцией, только изменившиеся и только своих доменов
  (``store.merge_account_cookies``); в журнал — только имена;
* проверка «вход жив» — прежняя (``node/youtube-session.mjs`` через ``session_keepalive.visit``, со списком каналов):
  не чаще раза в ``YT_ROTATION_HEALTH_MINUTES`` (60) и сразу, если ответ RotateCookies странный;
* первый признак смерти (401/403, переадресация на вход, у входа ни одного канала) — подтверждаем проверкой входа;
  один отрицательный ответ — только ``warn`` и перепроверка через ``session_health.CONFIRM_MINUTES`` (5) минут
  (``session_health.record_negative``); умер — когда и перепроверка без входа: ``needs_reauth``
  (``app/session_health.py``), одно сообщение в Telegram, пауза автопоста аккаунта (``app/publish_hold.py``).
  Новых сообщений нет, пока не придут новые cookie. Google отказал, а YouTube пускает — не тревожим (ложное
  «вылетел» 11.11 хуже), пишем предупреждение у аккаунта. 30.11 «для скачивания» так ложно «умер»: в банке каждая
  cookie была дважды, и Google отвечал на такой ``Cookie`` как без входа (теперь ``cookies.dedupe_cookies``).
"""

from __future__ import annotations

import logging
import os
import random
import threading
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Iterable

import httpx

from app.cookies import CookieRecord

log = logging.getLogger(__name__)

ROTATE_URL = "https://accounts.google.com/RotateCookies"
ROTATE_URL_YOUTUBE = "https://accounts.youtube.com/RotateCookies"
ROTATE_BODY = '[000,"-0000000000000000000"]'
GOOGLE_HOST = "accounts.google.com"
YOUTUBE_HOST = "accounts.youtube.com"
FRESH_NAMES = ("__Secure-1PSIDTS", "__Secure-3PSIDTS")
LOGIN_NAMES = ("SID", "__Secure-1PSID", "__Secure-3PSID")
SIGNIN_MARKERS = ("servicelogin", "/signin", "interactivelogin", "/v3/signin", "accountchooser")
JITTER = 0.2
TICK_SECONDS = 60
FIRST_DELAY_SECONDS = 90
RETRY_MINUTES = 60  # нет прокси / нет cookie google.com — посмотреть снова через час
HTTP_TIMEOUT = httpx.Timeout(30.0, connect=15.0)
TIME_FMT = "%Y-%m-%d %H:%M:%S"
REASON_MAX = 300
_DEAD_VALUES = {"", "deleted", '""'}
# Бэкофф на accounts.youtube.com/RotateCookies при 429: не спамим каждые 10 мин (04.12 акк #7 ловил 429 подряд).
YT_429_BASE_MINUTES = 60.0
YT_429_MAX_MINUTES = 360.0
_yt_backoff: dict[int, tuple[datetime, int]] = {}

COLUMNS = (
    ("gsession_rotate", "INTEGER"),  # NULL — включено (YouTube по cookie), 0/1 — своё значение аккаунта
    ("gsession_at", "TEXT"),  # последнее продление
    ("gsession_next_at", "TEXT"),
    ("gsession_health_at", "TEXT"),  # последняя проверка «вход жив» после продления
    ("gsession_state", "TEXT NOT NULL DEFAULT ''"),  # ok / warn / error / dead / no_google / no_proxy
    ("gsession_reason", "TEXT NOT NULL DEFAULT ''"),
)
STATE_TEXT = {
    "ok": "вход продлевается",
    "warn": "вход под вопросом (Google не продлил или проверка без входа) — следим, перепроверка",
    "error": "продление не удалось (сеть) — повтор",
    "dead": "вход умер — нужны новые куки",
    "no_google": "в куках нет google.com — сними куки заново по инструкции",
    "no_proxy": "нет прокси аккаунта — продление не идёт",
}


def ensure_schema(conn: Any) -> None:
    have = {row[1] for row in conn.execute("PRAGMA table_info(accounts)")}
    for name, definition in COLUMNS:
        if name not in have:
            conn.execute(f"ALTER TABLE accounts ADD COLUMN {name} {definition}")


# Подмены для тестов: часы (наивное UTC, как CURRENT_TIMESTAMP), HTTP-клиент с прокси.
now: Callable[[], datetime] = lambda: datetime.now(timezone.utc).replace(tzinfo=None)  # noqa: E731


class _CffiHeaders:
    """Адаптер заголовков curl_cffi под интерфейс httpx.Headers (get + get_list('set-cookie'))."""

    def __init__(self, raw_headers: Any) -> None:
        self._headers = raw_headers

    def get(self, name: str, default: str = "") -> str:
        val = self._headers.get(name)
        return default if val is None else str(val)

    def get_list(self, name: str) -> list[str]:
        if hasattr(self._headers, "get_list"):
            return list(self._headers.get_list(name))
        target = name.lower()
        items = self._headers.multi_items() if hasattr(self._headers, "multi_items") else self._headers.items()
        return [str(v) for k, v in items if str(k).lower() == target]


class _CffiResponse:
    def __init__(self, resp: Any) -> None:
        self.status_code = int(resp.status_code)
        self.headers = _CffiHeaders(resp.headers)


class _CffiClient:
    """curl_cffi с TLS-имперсонацией браузера под интерфейс httpx.Client (для RotateCookies без палевного OpenSSL TLS)."""

    def __init__(self, proxy_url: str, impersonate: str = "chrome") -> None:
        from curl_cffi import requests as cffi_requests

        self._session = cffi_requests.Session(impersonate=impersonate)
        self._proxy = proxy_url or None

    def __enter__(self) -> "_CffiClient":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self._session.close()

    def post(self, url: str, *, content: str, headers: dict[str, str]) -> _CffiResponse:
        try:
            resp = self._session.post(
                url,
                data=content,
                headers=headers,
                proxy=self._proxy,
                allow_redirects=False,
                timeout=30.0,
            )
        except Exception as exc:  # noqa: BLE001 - единый тип сетевых ошибок для вызывающего кода
            raise httpx.TransportError(f"{type(exc).__name__}: {exc}") from exc
        return _CffiResponse(resp)


def _default_client(proxy_url: str) -> Any:
    try:
        import curl_cffi  # noqa: F401

        return _CffiClient(proxy_url)
    except ImportError:
        kwargs: dict[str, Any] = {"timeout": HTTP_TIMEOUT, "follow_redirects": False}
        if proxy_url:
            kwargs["proxy"] = proxy_url
        return httpx.Client(**kwargs)


http_client: Callable[[str], httpx.Client] = _default_client


# --------------------------------------------------------------------------- #
# Настройки и правила
# --------------------------------------------------------------------------- #


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


def enabled() -> bool:
    from app.settings import settings

    if settings.provider_mode == "mock":
        return False  # тесты и разработка к Google не ходят
    return os.getenv("YT_COOKIE_ROTATION", "1").strip().lower() not in ("0", "false", "no", "off")


def interval_minutes() -> float:
    return max(3.0, _env_float("YT_ROTATION_MINUTES", 10.0))


def health_minutes() -> float:
    return max(10.0, _env_float("YT_ROTATION_HEALTH_MINUTES", 60.0))


def rotate_youtube_domain() -> bool:
    return os.getenv("YT_ROTATE_YOUTUBE_DOMAIN", "1").strip().lower() not in ("0", "false", "no", "off")


def _parse(text: Any) -> datetime | None:
    try:
        return datetime.strptime(str(text or "").strip().replace("T", " ")[:19], TIME_FMT)
    except ValueError:
        return None


def _fmt(moment: datetime) -> str:
    return moment.strftime(TIME_FMT)


def rotation_on(row: dict) -> bool:
    own = row.get("gsession_rotate")
    return bool(own) if own is not None else True


def cookie_method(row: dict) -> bool:
    return str(row.get("publish_method") or "").strip().lower() in ("", "cookies")


def candidate(row: dict) -> bool:
    """YouTube по cookie, вход есть и не «вылетел» (ждём новых cookie), продление не выключено."""
    return (row.get("platform") == "youtube" and not row.get("deleted_at") and bool(row.get("has_required_cookies"))
            and cookie_method(row) and (row.get("session_state") or "") != "needs_reauth" and rotation_on(row))


def next_run(at: datetime, minutes: float, rng: random.Random | None = None) -> datetime:
    """Следующее продление: ``minutes`` ± 20 % — не по часам."""
    return at + timedelta(minutes=minutes * (rng or random).uniform(1 - JITTER, 1 + JITTER))


def health_due(row: dict, at: datetime) -> bool:
    last = _parse(row.get("gsession_health_at"))
    return last is None or at - last >= timedelta(minutes=health_minutes())


# --------------------------------------------------------------------------- #
# Cookie: что послать и что пришло
# --------------------------------------------------------------------------- #


def _family(domain: str, family: str) -> bool:
    host = str(domain or "").strip().lstrip(".").lower()
    return bool(host) and (host == family or host.endswith(f".{family}"))


def _host_match(domain: str, host: str) -> bool:
    d = str(domain or "").strip().lstrip(".").lower()
    return bool(d) and (host == d or host.endswith(f".{d}"))


def cookie_header(cookies: Iterable[CookieRecord], host: str) -> str:
    """Cookie для ``host``: только записи с доменом, который этому адресу подходит (пустой домен — нет: такие
    записи — youtube.com по умолчанию, Google их не ждёт)."""
    return "; ".join(f"{c.name}={c.value}" for c in cookies if c.name and _host_match(c.domain, host))


def has_google_login(cookies: Iterable[CookieRecord]) -> bool:
    names = {c.name for c in cookies if _family(c.domain, "google.com") and c.value}
    return any(name in names for name in LOGIN_NAMES)


def parse_set_cookies(headers: Iterable[str], host: str, at: datetime | None = None) -> list[dict]:
    """Set-Cookie → ``{name, value, domain, expires, secure, http_only}``. Без Domain — домен ответа (host-only).
    Удаление (пустое значение, Max-Age ≤ 0, срок в прошлом) — мимо: оно не продление."""
    moment = (at or now()).replace(tzinfo=timezone.utc)
    out: list[dict] = []
    for header in headers or []:
        parts = [p.strip() for p in str(header or "").split(";")]
        if not parts or "=" not in parts[0]:
            continue
        name, value = parts[0].split("=", 1)
        name, value = name.strip(), value.strip()
        item: dict[str, Any] = {"name": name, "value": value, "domain": host, "expires": None,
                                "secure": False, "http_only": False}
        dead = not name or value in _DEAD_VALUES
        for attr in parts[1:]:
            key, _, raw = attr.partition("=")
            key, raw = key.strip().lower(), raw.strip()
            if key == "domain" and raw:
                item["domain"] = raw if raw.startswith(".") else f".{raw}"
            elif key == "max-age":
                try:
                    seconds = int(raw)
                except ValueError:
                    continue
                if seconds <= 0:
                    dead = True
                else:
                    item["expires"] = int(moment.timestamp()) + seconds
            elif key == "expires" and item["expires"] is None:
                try:
                    when = parsedate_to_datetime(raw)
                except (TypeError, ValueError, IndexError):
                    continue
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
                if when <= moment:
                    dead = True
                else:
                    item["expires"] = int(when.timestamp())
            elif key == "secure":
                item["secure"] = True
            elif key == "httponly":
                item["http_only"] = True
        if not dead:
            out.append(item)
    return out


def classify(status: int, location: str, fresh_names: Iterable[str]) -> tuple[str, str]:
    """Ответ RotateCookies → (``ok`` / ``dead`` / ``suspicious`` / ``error``, причина)."""
    names = set(fresh_names or [])
    if status == 200:
        if names & set(FRESH_NAMES):
            return "ok", ""
        return "suspicious", "Google ответил без свежих __Secure-*PSIDTS"
    if status in (401, 403):
        return "dead", f"Google не продлил вход ({status})"
    if 300 <= status < 400:
        if any(marker in (location or "").lower() for marker in SIGNIN_MARKERS):
            return "dead", "Google отправил на страницу входа"
        return "suspicious", f"Google ответил переадресацией ({status})"
    if status == 429 or status >= 500:
        return "error", f"Google не ответил ({status})"
    return "suspicious", f"Google ответил {status}"


# --------------------------------------------------------------------------- #
# Продление одного аккаунта
# --------------------------------------------------------------------------- #


def _account(store: Any, account_id: int) -> dict | None:
    row = store.db.query_one(
        "SELECT id, platform, label, user_agent, handle, has_required_cookies, deleted_at, publish_method, "
        "session_state, gsession_rotate, gsession_at, gsession_next_at, gsession_health_at, gsession_state "
        "FROM accounts WHERE id = ?", (int(account_id),))
    return dict(row) if row else None


def _user_agent(store: Any, row: dict) -> str:
    own = str(row.get("user_agent") or "").strip()
    if own:
        return own
    from app.account_session import service_browser_ua

    return service_browser_ua(store) or ""


def _post(http: httpx.Client, url: str, origin: str, cookie: str, user_agent: str) -> httpx.Response:
    headers = {
        "Content-Type": "application/json",
        "Origin": origin,
        "Referer": f"{origin}/",
        "Cookie": cookie,
        "Accept": "*/*",
        "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty",
    }
    if user_agent:
        headers["User-Agent"] = user_agent
    return http.post(url, content=ROTATE_BODY, headers=headers)


def rotate_once(store: Any, account_id: int) -> dict:
    """Один RotateCookies через прокси аккаунта и запись свежих cookie. ``{"kind", "reason", "rotated"}``:
    kind — ``ok`` / ``dead`` / ``suspicious`` / ``error`` / ``no_proxy`` / ``no_google``."""
    from app.account_session import AccountProxyMissing

    row = _account(store, account_id) or {}
    try:
        proxy = store.get_account_proxy_url(int(account_id))
    except AccountProxyMissing:
        return {"kind": "no_proxy", "reason": STATE_TEXT["no_proxy"], "rotated": []}
    cookies = store.get_account_cookies(int(account_id))
    if not has_google_login(cookies):
        return {"kind": "no_google", "reason": STATE_TEXT["no_google"], "rotated": []}
    user_agent = _user_agent(store, row)
    rotated: list[str] = []
    try:
        with http_client(proxy) as http:
            response = _post(http, ROTATE_URL, "https://accounts.google.com", cookie_header(cookies, GOOGLE_HOST),
                             user_agent)
            fresh = parse_set_cookies(response.headers.get_list("set-cookie"), GOOGLE_HOST)
            kind, reason = classify(response.status_code, response.headers.get("location", ""),
                                    [c["name"] for c in fresh])
            if response.status_code == 200:
                rotated += store.merge_account_cookies(int(account_id), fresh, "google.com")
            if kind == "ok" and rotate_youtube_domain():
                rotated += _rotate_youtube(store, int(account_id), http, user_agent)
    except httpx.HTTPError as exc:
        return {"kind": "error", "reason": f"сеть или прокси ({type(exc).__name__})", "rotated": []}
    return {"kind": kind, "reason": reason, "rotated": sorted(set(rotated))}


def _rotate_youtube(store: Any, account_id: int, http: httpx.Client, user_agent: str) -> list[str]:
    """Тот же запрос для youtube.com (downtify PR #613). Не вышло — не беда: решает ответ google.com.
    На 429 ставим паузу с ростом (60 → 120 → 240 → 360 мин), чтобы не долбить accounts.youtube.com каждые 10 мин."""
    at = now()
    paused = _yt_backoff.get(int(account_id))
    if paused and at < paused[0]:
        return []
    cookies = store.get_account_cookies(account_id)
    try:
        response = _post(http, ROTATE_URL_YOUTUBE, "https://accounts.youtube.com",
                         cookie_header(cookies, YOUTUBE_HOST), user_agent)
    except httpx.HTTPError as exc:
        log.info("google rotation: account=%s youtube.com skipped (%s)", account_id, type(exc).__name__)
        return []
    if response.status_code == 429:
        streak = (paused[1] if paused else 0) + 1
        delay = min(YT_429_MAX_MINUTES, YT_429_BASE_MINUTES * (2 ** (streak - 1)))
        _yt_backoff[int(account_id)] = (at + timedelta(minutes=delay), streak)
        log.info("google rotation: account=%s youtube.com answered 429 (backoff %dm)", account_id, int(delay))
        return []
    if response.status_code != 200:
        log.info("google rotation: account=%s youtube.com answered %s", account_id, response.status_code)
        return []
    _yt_backoff.pop(int(account_id), None)
    return store.merge_account_cookies(account_id, parse_set_cookies(response.headers.get_list("set-cookie"),
                                                                     YOUTUBE_HOST), "youtube.com")


def _health(store: Any, account_id: int, runner: Callable[..., Any] | None) -> dict:
    """Прежняя проверка входа YouTube (youtubei.js), со списком каналов. Сама пишет состояние и шлёт сообщение."""
    from app import session_keepalive as K

    return K.visit(store, int(account_id), why="rotation", runner=runner, list_channels=True)


def run_account(store: Any, account_id: int, *, health_runner: Callable[..., Any] | None = None,
                rng: random.Random | None = None, force_health: bool = False) -> dict:
    """Продлить вход аккаунта, при нужде проверить его и записать итог (``gsession_*``)."""
    from app import session_health

    row = _account(store, account_id)
    if not row or row.get("platform") != "youtube" or row.get("deleted_at"):
        return {"account_id": int(account_id), "skipped": "не YouTube или аккаунта нет"}
    rotation = rotate_once(store, account_id)
    kind, reason = rotation["kind"], rotation["reason"]
    at = now()
    health: dict | None = None
    state = {"ok": "ok", "suspicious": "warn", "dead": "dead"}.get(kind, kind)
    # Прошлый проход оставил подозрение (одна отрицательная проверка) — проверку входа не пропускаем: она и есть
    # перепроверка.
    pending = (row.get("gsession_state") or "") == "warn" or (row.get("session_state") or "") == "suspect"
    recheck = False
    if kind in ("ok", "suspicious", "dead") and (force_health or kind != "ok" or pending or health_due(row, at)):
        health = _health(store, account_id, health_runner)
        checked = health.get("state")
        if checked == "needs_reauth":
            # «Вылетел» ставит только подтверждённая проверка (session_health.record_negative).
            state, reason = "dead", health.get("reason") or reason
        elif checked == "suspect":
            state, reason, recheck = "warn", health.get("reason") or reason, True
        elif kind == "dead" and checked == "error":
            # Google отказал, а проверка не ответила: один отказ — подозрение, «умер» — если подтвердится.
            verdict = session_health.record_negative(store, int(account_id), reason, source="google-rotation", at=at)
            if verdict.get("state") == "needs_reauth":
                state = "dead"
            else:
                state, reason, recheck = "warn", f"{reason}, проверка YouTube не ответила — перепроверка", True
        elif kind == "dead":
            state, reason = "warn", f"{reason}, но YouTube пускает — следим"
        elif kind == "ok" and checked == "ok":
            reason = ""
    minutes = interval_minutes() if kind in ("ok", "suspicious", "dead", "error") else RETRY_MINUTES
    if recheck:
        # Перепроверка — через несколько минут (не раньше CONFIRM_MINUTES), а не через обычный интервал.
        nxt = at + timedelta(minutes=session_health.CONFIRM_MINUTES * (rng or random).uniform(1.0, 1.4))
    else:
        nxt = next_run(at, minutes, rng)
    sets = ["gsession_state = ?", "gsession_reason = ?", "gsession_next_at = ?"]
    params: list[Any] = [state, str(reason or "")[:REASON_MAX], _fmt(nxt)]
    if kind in ("ok", "suspicious"):
        sets.append("gsession_at = ?")
        params.append(_fmt(at))
    if health is not None and health.get("state") in ("ok", "needs_reauth"):
        sets.append("gsession_health_at = ?")
        params.append(_fmt(at))
    store.db.execute(f"UPDATE accounts SET {', '.join(sets)} WHERE id = ?", (*params, int(account_id)))
    log.info("google rotation: account=%s kind=%s state=%s rotated=%s%s", account_id, kind, state,
             ",".join(rotation["rotated"]) or "-", " health" if health is not None else "")
    return {"account_id": int(account_id), "kind": kind, "state": state, "reason": reason,
            "rotated": rotation["rotated"], "health": (health or {}).get("state"), "next_at": _fmt(nxt)}


def eligible(store: Any) -> list[dict]:
    rows = store.db.query_all(
        "SELECT id, platform, label, has_required_cookies, deleted_at, publish_method, session_state, gsession_rotate, "
        "gsession_next_at FROM accounts WHERE deleted_at IS NULL AND platform = 'youtube' ORDER BY id")
    return [dict(r) for r in rows if candidate(dict(r))]


def tick(store: Any, *, health_runner: Callable[..., Any] | None = None,
         rng: random.Random | None = None) -> list[dict]:
    """Один проход: все аккаунты, которым пора, по очереди (запрос лёгкий)."""
    if not enabled():
        return []
    at = now()
    out = []
    for row in eligible(store):
        due = _parse(row.get("gsession_next_at"))
        if due is not None and due > at:
            continue
        try:
            out.append(run_account(store, int(row["id"]), health_runner=health_runner, rng=rng))
        except Exception:  # noqa: BLE001 - один аккаунт не должен остановить остальные
            log.exception("google rotation failed: account=%s", row["id"])
    return out


def set_rotation(store: Any, account_id: int, enabled_value: bool | None) -> dict:
    """Переключатель аккаунта: True/False; None — по умолчанию (включено у YouTube по cookie)."""
    account = store.get_account(int(account_id))
    if account["platform"] != "youtube":
        raise ValueError("Продление входа Google — только для YouTube")
    value = None if enabled_value is None else int(bool(enabled_value))
    store.db.execute("UPDATE accounts SET gsession_rotate = ?, gsession_next_at = NULL WHERE id = ?",
                     (value, int(account_id)))
    return store.get_account(int(account_id))


def public_fields(data: dict) -> dict:
    """Для ответа об аккаунте: действует ли продление и что с ним. Меняет и возвращает ``data``."""
    if "gsession_rotate" in data:
        own = data["gsession_rotate"]
        data["gsession_rotate"] = None if own is None else bool(own)
        data["gsession_on"] = (data.get("platform") == "youtube" and cookie_method(data)
                               and (bool(own) if own is not None else True))
    return data


class GoogleCookieRotator:
    """Фон, как ``SessionKeeper``: раз в минуту — аккаунты, которым пора продлить вход."""

    def __init__(self, store: Any) -> None:
        self.store = store
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive() and not self._stop.is_set():
            return
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(self._stop,), name="google-rotation", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _run(self, stop: threading.Event) -> None:
        if stop.wait(FIRST_DELAY_SECONDS):
            return
        while not stop.is_set():
            try:
                tick(self.store)
            except Exception:  # noqa: BLE001 - фон не должен умирать
                log.exception("google rotation tick failed")
            stop.wait(TICK_SECONDS)
