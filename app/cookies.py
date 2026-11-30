from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Iterable


DEFAULT_DOMAINS = {
    "youtube": ".youtube.com",
    "tiktok": ".tiktok.com",
    "instagram": ".instagram.com",
}


@dataclass(frozen=True)
class CookieRecord:
    name: str
    value: str
    domain: str = ""
    path: str = "/"
    secure: bool = True
    http_only: bool = False
    expires: int | None = None


def parse_cookie_input(raw: str, platform: str) -> list[CookieRecord]:
    text = raw.strip()
    if not text:
        raise ValueError("cookie is empty")
    default_domain = DEFAULT_DOMAINS.get(platform, "")
    if text[0] in "[{":
        return dedupe_cookies(_parse_json(text, default_domain))
    if _looks_like_netscape(text):
        return dedupe_cookies(_parse_netscape(text, default_domain))
    return _parse_cookie_header(_extract_cookie_header(text), default_domain)


def cookie_key(cookie: CookieRecord) -> tuple[str, str, str]:
    """Одна cookie в браузере — имя + домен + путь (как у браузера и у cookiejar yt-dlp)."""
    return cookie.name, (cookie.domain or "").strip().lower(), cookie.path or "/"


def dedupe_cookies(cookies: Iterable[CookieRecord]) -> list[CookieRecord]:
    """Без повторов по ``cookie_key``: место — первой записи, значение — последней (она новее).

    Зачем: экспорт 29.11 («для скачивания», приватное окно) пришёл с каждой cookie дважды. Браузер такого не
    шлёт, а Google на ``Cookie`` с двумя ``SID``/``SAPISID`` отвечает как без входа: accounts.google.com — 401
    (RotateCookies → «вход умер»), youtube.com — ``yt_li=0`` и переадресация на CookieMismatch. yt-dlp при этом
    работал: его cookiejar сам схлопывает повторы."""
    out: list[CookieRecord] = []
    where: dict[tuple[str, str, str], int] = {}
    for cookie in cookies:
        key = cookie_key(cookie)
        if key in where:
            out[where[key]] = cookie
        else:
            where[key] = len(out)
            out.append(cookie)
    return out


def cookies_to_jsonable(cookies: Iterable[CookieRecord]) -> list[dict]:
    return [asdict(cookie) for cookie in cookies]


def cookies_from_jsonable(items: Iterable[dict]) -> list[CookieRecord]:
    return [
        CookieRecord(
            name=str(item["name"]),
            value=str(item["value"]),
            domain=str(item.get("domain") or ""),
            path=str(item.get("path") or "/"),
            secure=bool(item.get("secure", True)),
            http_only=bool(item.get("http_only", False)),
            expires=item.get("expires"),
        )
        for item in items
    ]


def to_cookie_header(cookies: Iterable[CookieRecord]) -> str:
    return "; ".join(f"{cookie.name}={cookie.value}" for cookie in cookies if cookie.name)


def to_cookie_header_for_host(cookies: Iterable[CookieRecord], host: str) -> str:
    return "; ".join(
        f"{cookie.name}={cookie.value}"
        for cookie in cookies
        if cookie.name and _domain_matches_host(cookie.domain, host)
    )


def required_cookie_status(platform: str, cookies: Iterable[CookieRecord]) -> tuple[bool, list[str]]:
    names = {cookie.name for cookie in cookies}
    if platform == "tiktok":
        required = {"sessionid"}
    elif platform == "instagram":
        required = {"sessionid"}
    elif platform == "youtube":
        required = {"SID", "HSID", "SSID", "APISID", "SAPISID"}
    else:
        required = set()
    missing = sorted(required - names)
    return not missing, missing


TIKTOK_CAPTION_LIMIT = 2200


def tiktok_full_caption(title: str, description: str) -> str:
    """Подпись TikTok целиком: заголовок, пустая строка, описание."""
    caption = title.strip()
    description = description.strip()
    if description:
        caption = f"{caption}\n\n{description}" if caption else description
    return caption


def tiktok_caption(title: str, description: str) -> str:
    """Подпись в пределах TikTok. Длиннее задание не ставится (app/publish_format.platform_refusal); обрезка — запас для
    уже стоящих в очереди."""
    return tiktok_full_caption(title, description)[:TIKTOK_CAPTION_LIMIT]


def _looks_like_netscape(text: str) -> bool:
    if "Netscape HTTP Cookie File" in text:
        return True
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if len(line.split("\t")) >= 7:
            return True
    return False


def _parse_netscape(text: str, default_domain: str) -> list[CookieRecord]:
    cookies: list[CookieRecord] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") and not line.startswith("#HttpOnly_"):
            continue
        http_only = line.startswith("#HttpOnly_")
        if http_only:
            line = line.removeprefix("#HttpOnly_")
        parts = line.split("\t")
        if len(parts) < 7:
            continue
        domain, _include_subdomains, path, secure, expires, name, value = parts[:7]
        if not name:
            continue
        cookies.append(
            CookieRecord(
                name=name,
                value=value,
                domain=domain or default_domain,
                path=path or "/",
                secure=secure.upper() == "TRUE",
                http_only=http_only,
                expires=_safe_int(expires),
            )
        )
    if not cookies:
        raise ValueError("no cookies found in Netscape input")
    return cookies


def _parse_json(text: str, default_domain: str) -> list[CookieRecord]:
    """JSON-экспорт: Cookie-Editor и EditThisCookie (список ``{name, value, domain, path, secure, httpOnly,
    expirationDate}``), storage state Playwright (``{"cookies": [...]}``) или просто ``{"имя": "значение"}``."""
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError("cookie: JSON не разобрать — вставьте экспорт целиком") from None
    if isinstance(data, dict):
        data = data["cookies"] if isinstance(data.get("cookies"), list) else [
            {"name": name, "value": value} for name, value in data.items() if isinstance(value, str)]
    cookies: list[CookieRecord] = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict) or not item.get("name") or not isinstance(item.get("value"), str):
            continue
        expires = item.get("expirationDate", item.get("expires", item.get("expiry")))
        cookies.append(CookieRecord(
            name=str(item["name"]),
            value=item["value"],
            domain=str(item.get("domain") or default_domain),
            path=str(item.get("path") or "/"),
            secure=bool(item.get("secure", True)),
            http_only=bool(item.get("httpOnly", item.get("http_only", False))),
            expires=int(expires) if isinstance(expires, (int, float)) and expires > 0 else None,
        ))
    if not cookies:
        raise ValueError("no cookies found in JSON input")
    return cookies


def _parse_cookie_header(header: str, default_domain: str) -> list[CookieRecord]:
    cookies_by_name: dict[str, CookieRecord] = {}
    for part in header.replace("\n", ";").split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, value = part.split("=", 1)
        name = name.strip()
        if not name:
            continue
        cookies_by_name[name] = CookieRecord(name=name, value=value.strip(), domain=default_domain)
    cookies = list(cookies_by_name.values())
    if not cookies:
        raise ValueError("no cookies found in Cookie header")
    return cookies


def _extract_cookie_header(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    cookie_lines = []
    for line in lines:
        if line.lower().startswith("cookie:"):
            cookie_lines.append(line.split(":", 1)[1].strip())
    if cookie_lines:
        return "; ".join(cookie_lines)
    if text.lower().startswith("cookie:"):
        return text.split(":", 1)[1].strip()
    return text


def _safe_int(value: str) -> int | None:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed or None


def _domain_matches_host(domain: str, host: str) -> bool:
    normalized_domain = (domain or "").lstrip(".").lower()
    normalized_host = host.lower()
    if not normalized_domain:
        return True
    return normalized_host == normalized_domain or normalized_host.endswith(f".{normalized_domain}")
