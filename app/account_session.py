"""Сессия аккаунта площадки: откуда вход, через какой адрес он ходит и каким браузером (docs/research/autoposting-2026-11-30.md,
рекомендация 3).

* **Способ входа** (``accounts.session_method``): ``cookies`` — владелец прислал cookie своего браузера (расширение,
  вставка); ``browser`` — владелец сам вошёл в браузере сервиса (``app/browser_login.py``): постоянный профиль Chromium
  аккаунта, тот же прокси, настоящий UA этого Chromium.
* **Один адрес на аккаунт.** Все запросы площадки от имени аккаунта (вход, загрузка, заход браузера, проверка входа,
  TikTok Studio, числа ручной ссылки) идут через его прокси. Своего нет — запросы НЕ идут, пока владелец не разрешит
  явно (``accounts.proxy_policy``): ``global`` — общий прокси сервиса, ``direct`` — адрес сервера. Иначе
  ``AccountProxyMissing``. Аккаунты, что уже были до этой версии, получили то, чем ходили (``migrate_proxy_policy``,
  ``proxy_policy_auto`` = 1): IP сессии не сменился молча, а экран просит подтвердить.
* **Настоящий UA.** Браузерные пути (заход, Studio) идут Chromium сервиса — и с его UA; UA браузера, из которого
  сняты импортированные cookie, остаётся только для HTTP-путей (загрузка TikTok и её подпись). Несовпадение — предупреждение.
* **Здоровье входа** — ``health``: способ, адрес выхода прокси, последний удачный вход, последняя ротация cookie,
  предупреждения и «нужен повторный вход».

В журнал не попадают ни cookie, ни адреса прокси, ни адрес выхода.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

METHODS = ("cookies", "browser")
PROXY_POLICIES = ("", "global", "direct")
UA_SOURCES = ("", "import", "service_browser")
SERVICE_BROWSER_KEY = "service_browser"
POLICY_MIGRATION_KEY = "account_proxy_policy_migrated"
DEFAULT_LOCALE = "ru-RU"
TZ_MAX = 64
LOCALE_RE = re.compile(r"^[a-z]{2,3}(-[A-Z]{2})?$")
TZ_RE = re.compile(r"^[A-Za-z_]+(/[A-Za-z0-9_+\-]+){0,2}$")

# Часовой пояс по стране выхода прокси, если проверка адреса не назвала пояс сама.
COUNTRY_TZ = {
    "GE": "Asia/Tbilisi", "AM": "Asia/Yerevan", "AZ": "Asia/Baku", "RU": "Europe/Moscow", "KZ": "Asia/Almaty",
    "BY": "Europe/Minsk", "UA": "Europe/Kyiv", "TR": "Europe/Istanbul", "DE": "Europe/Berlin", "NL": "Europe/Amsterdam",
    "FI": "Europe/Helsinki", "PL": "Europe/Warsaw", "GB": "Europe/London", "FR": "Europe/Paris", "US": "America/New_York",
    "RS": "Europe/Belgrade", "KG": "Asia/Bishkek", "UZ": "Asia/Tashkent", "CY": "Asia/Nicosia", "AE": "Asia/Dubai",
}

COLUMNS = (
    # Способ входа: cookies (прислал владелец) / browser (вошёл в браузере сервиса).
    ("session_method", "TEXT NOT NULL DEFAULT 'cookies'"),
    # Откуда UA: '' (неизвестно — вставка руками), import (браузер, из которого сняты cookie), service_browser.
    ("ua_source", "TEXT NOT NULL DEFAULT ''"),
    # Нет своего прокси: '' — запросы аккаунта не идут; global — общий прокси сервиса; direct — адрес сервера.
    ("proxy_policy", "TEXT NOT NULL DEFAULT ''"),
    ("proxy_policy_auto", "INTEGER NOT NULL DEFAULT 0"),  # 1 — выставлено при обновлении, не владельцем
    ("proxy_set_at", "TEXT"),
    # Профиль браузера аккаунта: пояс и язык (пусто — по прокси / по умолчанию).
    ("browser_tz", "TEXT NOT NULL DEFAULT ''"),
    ("browser_locale", "TEXT NOT NULL DEFAULT ''"),
    # Последняя проверка адреса выхода прокси (кнопка владельца, вход в браузере сервиса).
    ("proxy_ip", "TEXT NOT NULL DEFAULT ''"),
    ("proxy_country", "TEXT NOT NULL DEFAULT ''"),
    ("proxy_tz", "TEXT NOT NULL DEFAULT ''"),
    ("proxy_checked_at", "TEXT"),
    ("browser_login_at", "TEXT"),
    ("session_ok_at", "TEXT"),  # последняя проверка/заход, где вход был живой
    # Первый отрицательный ответ проверки YouTube (session_state = suspect): «вылетел» — только если перепроверка
    # не раньше чем через несколько минут тоже без входа (app/session_health.py, record_negative).
    ("session_suspect_at", "TEXT"),
    ("cookies_rotated_at", "TEXT"),  # последняя запись свежих cookie от площадки
    # TikTok Studio: «хрупкий аккаунт — не собирать», когда ходили и когда можно снова.
    ("studio_skip", "INTEGER NOT NULL DEFAULT 0"),
    ("studio_at", "TEXT"),
    ("studio_next_at", "TEXT"),
)


class AccountProxyMissing(RuntimeError):
    """У аккаунта нет своего прокси, а другой адрес владелец не разрешил: запрос от имени аккаунта не идёт."""

    def __init__(self, label: str = "", detail: str = "") -> None:
        name = f"«{label}»" if label else "аккаунта"
        super().__init__(detail or (f"У аккаунта {name} нет своего прокси: запросы площадки от его имени не идут. "
                                    "Задайте прокси аккаунта или разрешите общий прокси / адрес сервера в его карточке"))


def ensure_schema(conn: Any) -> None:
    have = {row[1] for row in conn.execute("PRAGMA table_info(accounts)")}
    for name, definition in COLUMNS:
        if name not in have:
            conn.execute(f"ALTER TABLE accounts ADD COLUMN {name} {definition}")


def now_text() -> str:
    return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")


# --------------------------------------------------------------------------- #
# Адрес аккаунта
# --------------------------------------------------------------------------- #


def default_policy() -> str:
    """Правило для аккаунтов, которым владелец своё не выбрал: ``ACCOUNT_PROXY_FALLBACK`` (по умолчанию пусто —
    без своего прокси запросы не идут; ``global`` / ``direct`` — явное разрешение на весь сервис)."""
    value = os.getenv("ACCOUNT_PROXY_FALLBACK", "").strip().lower()
    return value if value in PROXY_POLICIES else ""


def effective_policy(policy: str) -> str:
    return (policy or "") or default_policy()


def resolve_proxy(own: str, policy: str, global_proxy: str, label: str = "") -> str:
    """Чистое правило: свой прокси → он; иначе только то, что разрешил владелец. Пусто в ответе — адрес сервера
    (только при ``direct``)."""
    if own:
        return own
    policy = effective_policy(policy)
    if policy == "direct":
        return ""
    if policy == "global":
        if not global_proxy:
            raise AccountProxyMissing(label, f"Аккаунту «{label}» разрешён общий прокси сервиса, но он не задан: "
                                             "задайте его в настройках или свой прокси аккаунта")
        return global_proxy
    raise AccountProxyMissing(label)


def proxy_identity(proxy_url: str) -> str:
    """Чем один прокси отличается от другого: хост, порт и логин (у ротационных прокси логин выбирает адрес выхода).
    Только для сравнения в памяти: ни на экран, ни в журнал."""
    if not proxy_url:
        return ""
    parts = urlsplit(proxy_url)
    try:
        port = parts.port or ""
    except ValueError:
        port = ""
    return f"{(parts.hostname or '').lower()}:{port}:{parts.username or ''}"


def migrate_proxy_policy(store: Any) -> list[int] | None:
    """Один раз (зовётся при старте): аккаунтам без своего прокси — то, чем они ходили до строгого правила (общий прокси
    сервиса, если он задан, иначе адрес сервера), с пометкой «выставлено автоматически». Иначе после обновления их
    загрузки встали бы, а смена адреса у живой сессии — ровно то, от чего лечим. Уже делали — None."""
    if store.get_app_setting_value(POLICY_MIGRATION_KEY, None):
        return None
    global_proxy = store.get_global_proxy_url()
    policy = "global" if global_proxy else "direct"
    changed = []
    for row in store.db.query_all(
            "SELECT id FROM accounts WHERE deleted_at IS NULL AND COALESCE(encrypted_proxy_url, '') = '' "
            "AND proxy_policy = ''"):
        store.db.execute("UPDATE accounts SET proxy_policy = ?, proxy_policy_auto = 1 WHERE id = ?",
                         (policy, int(row["id"])))
        changed.append(int(row["id"]))
    store.set_app_setting(POLICY_MIGRATION_KEY, {"done_at": now_text(), "accounts": changed, "policy": policy})
    if changed:
        log.info("account proxy policy: %s for accounts without own proxy: %s", policy, ",".join(map(str, changed)))
    return changed


# --------------------------------------------------------------------------- #
# Браузер аккаунта: пояс, язык, UA
# --------------------------------------------------------------------------- #


def clean_tz(raw: Any) -> str:
    value = str(raw or "").strip()
    if value and (len(value) > TZ_MAX or not TZ_RE.match(value)):
        raise ValueError("browser_tz: нужен пояс вида Asia/Tbilisi")
    return value


def clean_locale(raw: Any) -> str:
    value = str(raw or "").strip().replace("_", "-")
    if value and not LOCALE_RE.match(value):
        raise ValueError("browser_locale: нужен язык вида ru-RU")
    return value


def browser_timezone(row: dict, fallback: str = "") -> str:
    """Пояс профиля: свой у аккаунта → названный проверкой прокси → по стране прокси → запасной."""
    country = str(row.get("proxy_country") or "").upper()
    return (str(row.get("browser_tz") or "").strip() or str(row.get("proxy_tz") or "").strip()
            or COUNTRY_TZ.get(country, "") or fallback)


def browser_locale(row: dict) -> str:
    return str(row.get("browser_locale") or "").strip() or DEFAULT_LOCALE


def _chromium_binary() -> str:
    path = os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", "").strip()
    if path and os.path.exists(path):
        return path
    return shutil.which("chromium") or shutil.which("chromium-browser") or ""


_version_cache: dict[str, str] = {}


def chromium_version() -> str:
    """Версия Chromium сервиса (``chromium --version``), один раз за процесс. Нет Chromium — пусто."""
    forced = os.getenv("SERVICE_CHROMIUM_VERSION")
    if forced is not None:  # тесты и особые сборки: «none» — версия неизвестна
        return "" if forced.strip().lower() in ("", "none") else forced.strip()
    if "version" in _version_cache:
        return _version_cache["version"]
    version = ""
    binary = _chromium_binary()
    if binary:
        try:
            proc = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=20, check=False)
            found = re.search(r"(\d+)\.(\d+)\.(\d+)\.(\d+)", proc.stdout or "")
            version = found.group(0) if found else ""
        except (OSError, subprocess.TimeoutExpired):
            version = ""
    _version_cache["version"] = version
    return version


def ua_for_version(version: str) -> str:
    """UA, который этот Chromium шлёт сам в окне (Linux, сокращённый UA Chrome ≥ 110: «Chrome/131.0.0.0»)."""
    major = (version or "").split(".")[0]
    if not major.isdigit():
        return ""
    return (f"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 "
            "Safari/537.36")


def service_browser_ua(store: Any) -> str:
    """Настоящий UA браузера сервиса: снятый при входе владельца (тот же Chromium), иначе по его версии."""
    version = chromium_version()
    try:
        saved = store.get_app_setting_value(SERVICE_BROWSER_KEY, None) or {}
    except Exception:  # noqa: BLE001 - нет базы — по версии
        saved = {}
    if isinstance(saved, dict) and saved.get("user_agent"):
        if not version or str(saved.get("version") or "").split(".")[0] == version.split(".")[0]:
            return str(saved["user_agent"])
    return ua_for_version(version)


def remember_service_browser(store: Any, user_agent: str, version: str = "") -> None:
    if user_agent:
        store.set_app_setting(SERVICE_BROWSER_KEY, {"user_agent": user_agent, "version": version or chromium_version(),
                                                    "measured_at": now_text()})


def browser_user_agent(store: Any, row: dict, legacy: str = "") -> str:
    """UA для браузерных путей аккаунта (заход, Studio). Вход в браузере сервиса — его UA; иначе — UA Chromium сервиса,
    а не браузера, из которого сняли cookie (Chromium с UA Firefox — явная подделка). Chromium не найден — как раньше."""
    own = str(row.get("user_agent") or "").strip()
    if row.get("session_method") == "browser" and row.get("ua_source") == "service_browser" and own:
        return own
    return service_browser_ua(store) or own or legacy


_UA_FAMILIES = (("Edg/", "Edge"), ("OPR/", "Opera"), ("YaBrowser/", "Яндекс Браузер"), ("Firefox/", "Firefox"),
                ("HeadlessChrome/", "Chromium без окна"), ("Chrome/", "Chrome"), ("Version/", "Safari"))


def ua_summary(user_agent: str) -> str:
    """«Firefox 157 · Linux» — для экрана."""
    text = user_agent or ""
    family = ""
    for marker, name in _UA_FAMILIES:
        found = re.search(re.escape(marker) + r"(\d+)", text)
        if found:
            family = f"{name} {found.group(1)}"
            break
    system = next((name for marker, name in (("Android", "Android"), ("iPhone", "iPhone"), ("Windows", "Windows"),
                                             ("Mac OS X", "macOS"), ("Linux", "Linux")) if marker in text), "")
    return " · ".join(part for part in (family, system) if part) or (text[:40] if text else "")


def ua_family(user_agent: str) -> tuple[str, str]:
    summary = ua_summary(user_agent)
    name = summary.split(" · ")[0].rsplit(" ", 1)[0] if summary else ""
    system = summary.split(" · ")[1] if " · " in summary else ""
    return name, system


def ua_mismatch(import_ua: str, service_ua: str) -> bool:
    """Браузер, из которого сняты cookie, — не Chromium/Chrome на Linux, как у сервиса."""
    if not import_ua or not service_ua:
        return bool(service_ua) and not import_ua
    a, b = ua_family(import_ua), ua_family(service_ua)
    same_family = a[0] in ("Chrome", "Chromium без окна") and b[0] in ("Chrome", "Chromium без окна")
    return not (same_family and a[1] == b[1])


# --------------------------------------------------------------------------- #
# Здоровье входа для экрана
# --------------------------------------------------------------------------- #

BROWSER_PATH_PLATFORMS = ("tiktok",)  # заход и Studio идут браузером только у TikTok
LOGIN_PLATFORMS = ("tiktok", "youtube", "instagram")


def _warn(key: str, text: str, level: str = "warn") -> dict:
    return {"key": key, "text": text, "level": level}


def _account_rows(store: Any) -> list[dict]:
    return [dict(r) for r in store.db.query_all(
        "SELECT * FROM accounts WHERE deleted_at IS NULL ORDER BY platform, label")]


def health(store: Any) -> list[dict]:
    """По аккаунту: способ входа, адрес выхода, последний удачный вход и ротация, предупреждения, нужен ли вход заново.
    Без секретов: адрес прокси — только хост, адрес выхода — как его назвала проверка."""
    from app.proxy_config import masked

    rows = _account_rows(store)
    global_proxy = store.get_global_proxy_url()
    service_ua = service_browser_ua(store)
    owns: dict[int, str] = {}
    for row in rows:
        encrypted = row.get("encrypted_proxy_url") or ""
        owns[int(row["id"])] = str(store.cipher.decrypt_json(encrypted)).strip() if encrypted else ""
    by_identity: dict[str, list[dict]] = {}
    by_ip: dict[str, list[dict]] = {}
    for row in rows:
        try:
            effective = resolve_proxy(owns[int(row["id"])], row.get("proxy_policy") or "", global_proxy)
        except AccountProxyMissing:
            effective = None
        row["_effective"] = effective
        if effective:
            by_identity.setdefault(proxy_identity(effective), []).append(row)
        if row.get("proxy_ip"):
            by_ip.setdefault(str(row["proxy_ip"]), []).append(row)
    out = []
    for row in rows:
        account_id = int(row["id"])
        own = owns[account_id]
        effective = row.pop("_effective")
        policy = effective_policy(row.get("proxy_policy") or "")
        warnings: list[dict] = []
        if not own:
            auto = " (выставлено при обновлении — подтвердите или задайте свой прокси)" if row.get(
                "proxy_policy_auto") else ""
            if effective is None:
                warnings.append(_warn("no_proxy", "Нет своего прокси: публикация, проверки входа и сбор статистики "
                                                  "этого аккаунта не идут, пока не зададите прокси или не разрешите "
                                                  "другой адрес", "error"))
            elif policy == "global":
                warnings.append(_warn("global_proxy", "Нет своего прокси: ходит через общий прокси сервиса" + auto))
            else:
                warnings.append(_warn("direct", "Нет своего прокси: ходит с адреса сервера" + auto))
        mates = set()
        if effective:
            mates |= {int(r["id"]) for r in by_identity.get(proxy_identity(effective), [])}
        if row.get("proxy_ip"):
            mates |= {int(r["id"]) for r in by_ip.get(str(row["proxy_ip"]), [])}
        mates.discard(account_id)
        if mates:
            labels = ", ".join(f"«{r['label']}»" for r in rows if int(r["id"]) in mates)
            warnings.append(_warn("shared_proxy", f"Тот же прокси или адрес выхода, что у {labels}: площадка может "
                                                  "связать аккаунты — лучше у каждого свой"))
        method = row.get("session_method") or "cookies"
        if row["platform"] in BROWSER_PATH_PLATFORMS and method != "browser":
            imported = str(row.get("user_agent") or "")
            if not imported:
                warnings.append(_warn("ua_unknown", "Неизвестно, из какого браузера cookie: загрузка идёт с запасным "
                                                    "UA. Надёжнее «Войти в браузере сервиса»"))
            elif ua_mismatch(imported, service_ua):
                warnings.append(_warn("ua_mismatch", f"Cookie сняты в {ua_summary(imported)}, а заходы сервиса идут "
                                                     f"{ua_summary(service_ua) or 'Chromium'}: браузеры разные. "
                                                     "Загрузка идёт с UA импорта, заходы — с UA Chromium. Надёжнее "
                                                     "«Войти в браузере сервиса»"))
        login_at = row.get("browser_login_at") or ""
        if method == "browser" and login_at and (row.get("proxy_set_at") or "") > login_at:
            warnings.append(_warn("proxy_changed", "Прокси сменили после входа в браузере сервиса: для площадки это "
                                                   "вход с нового адреса. Лучше войти заново"))
        state = row.get("session_state") or ""
        needs_login = state in ("needs_reauth", "captcha") or not row.get("has_required_cookies")
        out.append({
            "account_id": account_id,
            "platform": row["platform"],
            "label": row["label"],
            "method": method,
            "method_text": "вход в браузере сервиса" if method == "browser" else "cookie из своего браузера",
            "proxy": {"own": bool(own), "policy": policy, "policy_auto": bool(row.get("proxy_policy_auto")),
                      "display": masked(own) if own else ("общий прокси сервиса" if policy == "global" and effective
                                                          else "адрес сервера" if policy == "direct" else "нет"),
                      "ip": row.get("proxy_ip") or "", "country": row.get("proxy_country") or "",
                      "tz": row.get("proxy_tz") or "", "checked_at": row.get("proxy_checked_at")},
            "browser": {"tz": browser_timezone(row, ""), "tz_own": row.get("browser_tz") or "",
                        "locale": browser_locale(row), "locale_own": row.get("browser_locale") or "",
                        "user_agent": ua_summary(str(row.get("user_agent") or "")),
                        "ua_source": row.get("ua_source") or "",
                        "service_ua": ua_summary(service_ua)},
            "session": {"state": state, "reason": row.get("session_reason") or "",
                        "checked_at": row.get("session_checked_at"), "ok_at": row.get("session_ok_at"),
                        "rotated_at": row.get("cookies_rotated_at"), "login_at": login_at or None,
                        "keepalive_at": row.get("keepalive_at"), "keepalive_next_at": row.get("keepalive_next_at")},
            "studio": {"skip": bool(row.get("studio_skip")), "at": row.get("studio_at"),
                       "next_at": row.get("studio_next_at")} if row["platform"] == "tiktok" else None,
            "needs_login": needs_login,
            "can_browser_login": row["platform"] in LOGIN_PLATFORMS,
            "warnings": warnings,
        })
    return out


def set_session_settings(store: Any, account_id: int, patch: dict) -> dict:
    """Настройки сессии аккаунта: что делать без своего прокси, пояс и язык профиля, «не собирать Studio»."""
    row = store.db.query_one("SELECT id, platform FROM accounts WHERE id = ? AND deleted_at IS NULL", (int(account_id),))
    if not row:
        raise KeyError(f"account not found: {account_id}")
    sets: list[str] = []
    params: list[Any] = []
    if "proxy_policy" in patch and patch["proxy_policy"] is not None:
        policy = str(patch["proxy_policy"] or "")
        if policy not in PROXY_POLICIES:
            raise ValueError("proxy_policy: '', global или direct")
        sets += ["proxy_policy = ?", "proxy_policy_auto = 0"]
        params.append(policy)
    if "browser_tz" in patch and patch["browser_tz"] is not None:
        sets.append("browser_tz = ?")
        params.append(clean_tz(patch["browser_tz"]))
    if "browser_locale" in patch and patch["browser_locale"] is not None:
        sets.append("browser_locale = ?")
        params.append(clean_locale(patch["browser_locale"]))
    if "studio_skip" in patch and patch["studio_skip"] is not None:
        if row["platform"] != "tiktok":
            raise ValueError("studio_skip: только для TikTok")
        sets.append("studio_skip = ?")
        params.append(int(bool(patch["studio_skip"])))
    if sets:
        store.db.execute(f"UPDATE accounts SET {', '.join(sets)}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                         (*params, int(account_id)))
    return next(item for item in health(store) if item["account_id"] == int(account_id))


# --------------------------------------------------------------------------- #
# Адрес выхода прокси
# --------------------------------------------------------------------------- #

IP_CHECK_URL = "https://ipinfo.io/json"
IP_CHECK_TIMEOUT = 20


def fetch_exit(proxy_url: str, getter: Any = None) -> dict:
    """Адрес выхода через прокси: {ip, country, tz}. Не площадка — сервис «какой у меня IP» (ipinfo.io)."""
    from app.proxy_config import mask_secrets

    def default_getter(url: str, proxy: str) -> dict:
        import httpx

        response = httpx.get(url, proxy=proxy or None, timeout=IP_CHECK_TIMEOUT, follow_redirects=False,
                             headers={"Accept": "application/json"})
        response.raise_for_status()
        return response.json()

    try:
        data = (getter or default_getter)(IP_CHECK_URL, proxy_url)
    except Exception as exc:  # noqa: BLE001 - отчёт владельцу, а не падение
        detail = re.sub(r"\s+", " ", mask_secrets(exc))[:160]
        raise RuntimeError(f"адрес выхода не узнать: {detail}") from None
    if not isinstance(data, dict) or not data.get("ip"):
        raise RuntimeError("адрес выхода не узнать: сервис проверки не назвал IP")
    tz = str(data.get("timezone") or "")
    return {"ip": str(data["ip"])[:64], "country": str(data.get("country") or "")[:2].upper(),
            "tz": tz if TZ_RE.match(tz or "-") else ""}


def check_exit(store: Any, account_id: int, getter: Any = None) -> dict:
    """Узнать и сохранить адрес выхода аккаунта (через его прокси по его правилу)."""
    proxy = store.get_account_proxy_url(int(account_id))
    found = fetch_exit(proxy, getter)
    store.db.execute("UPDATE accounts SET proxy_ip = ?, proxy_country = ?, proxy_tz = ?, "
                     "proxy_checked_at = CURRENT_TIMESTAMP WHERE id = ?",
                     (found["ip"], found["country"], found["tz"], int(account_id)))
    return next(item for item in health(store) if item["account_id"] == int(account_id))
