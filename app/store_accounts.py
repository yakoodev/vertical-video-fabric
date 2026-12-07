"""Хранилище: аккаунты площадок, их куки и прокси. Часть ``AppStore``."""

from __future__ import annotations

import re
from dataclasses import replace as _dc_replace
from urllib.parse import unquote, urlsplit, urlunsplit

from app.account_session import effective_policy, resolve_proxy
from app.cookies import (
    CookieRecord, cookies_from_jsonable, cookies_to_jsonable, dedupe_cookies, DEFAULT_DOMAINS, parse_cookie_input,
    required_cookie_status,
)
from app.store_common import VALID_PLATFORMS
from app.official_api_schema import public_view
from app.google_rotation import public_fields as rotation_view


def _valid_proxy_url(proxy_url: str) -> bool:
    scheme = urlsplit(proxy_url).scheme.lower()
    return scheme in {"http", "https"}


def _account_proxy(raw: str) -> str:
    """Прокси аккаунта из формы: ``http://логин:пароль@хост:порт`` или ``логин:пароль:хост:порт`` (как дают продавцы).
    Только http/https: браузер подписи TikTok не умеет socks5 с паролем. Без порта и с мусором — отказ сразу, а не
    сломанный список аккаунтов потом."""
    from app.proxy_config import normalize_url

    try:
        url = normalize_url(raw)
    except ValueError:
        raise ValueError("proxy_url: нужен вид http://логин:пароль@хост:порт или логин:пароль:хост:порт") from None
    if not _valid_proxy_url(url):
        raise ValueError("proxy_url must start with http:// or https://")
    return url


def _redact_proxy_url(proxy_url: str) -> str:
    parts = urlsplit(proxy_url)
    host = parts.hostname or ""
    try:
        port = f":{parts.port}" if parts.port else ""
    except ValueError:  # сохранён до проверки адреса: список аккаунтов не должен из-за него падать
        port = ""
    if not host:
        return "configured"
    netloc = f"***@{host}{port}" if parts.username or parts.password else f"{host}{port}"
    return urlunsplit((parts.scheme, netloc, "", "", ""))


USER_AGENT_MAX = 512
GOOGLE_FAMILY = "google.com"
_DEAD_COOKIE_VALUES = {"", "deleted", '""'}


def _in_family(domain: str, family: str) -> bool:
    host = str(domain or "").strip().lstrip(".").lower()
    return bool(host) and (host == family or host.endswith(f".{family}"))


def _live_value(value) -> bool:
    return isinstance(value, str) and value.strip() not in _DEAD_COOKIE_VALUES


def _account_user_agent(raw: str) -> str:
    """UA браузера, из которого сняты cookie. Уходит заголовком в TikTok: перевод строки и мусор — отказ."""
    user_agent = (raw or "").strip()
    if len(user_agent) > USER_AGENT_MAX or any(ord(ch) < 32 or ord(ch) == 127 for ch in user_agent):
        raise ValueError(f"user_agent: одна строка до {USER_AGENT_MAX} символов")
    return user_agent


YOUTUBE_CHANNEL_MAX = 100
_CHANNEL_ID_RE = re.compile(r"UC[\w-]{22}")


def youtube_channel(raw: str) -> str:
    """Канал YouTube аккаунта: ``UC…`` (лучше всего), ``@ник``, ссылка на канал или точное имя.
    Ссылка сводится к id или @нику. Пусто — канал по умолчанию у входа Google."""
    value = (raw or "").strip()
    if not value:
        return ""
    if len(value) > YOUTUBE_CHANNEL_MAX or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError(f"channel: одна строка до {YOUTUBE_CHANNEL_MAX} символов")
    if "youtube.com/" in value or "youtu.be/" in value:
        path = unquote(urlsplit(value if "://" in value else f"https://{value}").path)
        parts = [part for part in path.split("/") if part]
        if len(parts) >= 2 and parts[0] == "channel" and _CHANNEL_ID_RE.fullmatch(parts[1]):
            return parts[1]
        if parts and parts[0].startswith("@") and len(parts[0]) > 1:
            return parts[0]
        raise ValueError("channel: нужна ссылка вида youtube.com/channel/UC… или youtube.com/@ник")
    if _CHANNEL_ID_RE.fullmatch(value):
        return value
    if value.startswith("@") and len(value) < 2:
        raise ValueError("channel: пустой @ник")
    return value


class AccountsStore:
    def upsert_account(self, platform: str, label: str, raw_cookie: str, proxy_url: str = "",
                       clear_proxy: bool = False, user_agent: str = "") -> dict:
        """Новый аккаунт или свежие cookie старого (тот же платформа + метка). Пустой ``proxy_url`` у старого прокси не
        трогает: иначе обновление cookie молча пускало аккаунт напрямую. Убрать прокси — ``clear_proxy``.

        ``user_agent`` — браузер, выдавший эти cookie: он идёт вместе с ними и заменяется вместе с ними. Свежие cookie
        без UA (вставка руками) стирают прежний UA — TikTok тогда берёт ``TIKTOK_USER_AGENT``, как раньше."""
        platform = platform.lower().strip()
        label = label.strip()
        proxy_url = _account_proxy(proxy_url) if proxy_url.strip() else ""
        user_agent = _account_user_agent(user_agent)
        if platform not in VALID_PLATFORMS:
            raise ValueError(f"unsupported platform: {platform}")
        if not label:
            raise ValueError("label is required")
        cookies = parse_cookie_input(raw_cookie, platform)
        ok, missing = required_cookie_status(platform, cookies)
        encrypted = self.cipher.encrypt_json(cookies_to_jsonable(cookies))
        encrypted_proxy_url = self.cipher.encrypt_json(proxy_url) if proxy_url else ""
        existing = self.db.query_one(
            "SELECT id, encrypted_proxy_url FROM accounts WHERE platform = ? AND label = ?",
            (platform, label),
        )
        if existing and not proxy_url and not clear_proxy:
            encrypted_proxy_url = existing["encrypted_proxy_url"] or ""
        before = existing["encrypted_proxy_url"] if existing else ""
        before_proxy = str(self.cipher.decrypt_json(before)).strip() if before else ""
        proxy_changed = not existing or (proxy_url or (before_proxy if not clear_proxy else "")) != before_proxy
        # Присланные владельцем cookie: способ «cookie из своего браузера», UA — того браузера (только HTTP-пути).
        ua_source = "import" if user_agent else ""
        if existing:
            self.db.execute(
                """
                UPDATE accounts
                SET encrypted_cookies = ?, encrypted_proxy_url = ?, user_agent = ?, cookie_count = ?,
                    has_required_cookies = ?, missing_cookies = ?, deleted_at = NULL, updated_at = CURRENT_TIMESTAMP,
                    cookies_set_at = CURRENT_TIMESTAMP, keepalive_next_at = NULL,
                    session_state = '', session_reason = '', session_alerted = '', session_suspect_at = NULL,
                    gsession_state = '', gsession_reason = '', gsession_next_at = NULL, gsession_health_at = NULL,
                    session_method = 'cookies', ua_source = ?
                WHERE id = ?
                """,
                (encrypted, encrypted_proxy_url, user_agent, len(cookies), int(ok), ",".join(missing), ua_source,
                 existing["id"]),
            )
            account_id = existing["id"]
        else:
            cur = self.db.execute(
                """
                INSERT INTO accounts
                    (platform, label, encrypted_cookies, encrypted_proxy_url, user_agent, cookie_count,
                     has_required_cookies, missing_cookies, cookies_set_at, session_method, ua_source, owner_user_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, 'cookies', ?, ?)
                """,
                (platform, label, encrypted, encrypted_proxy_url, user_agent, len(cookies), int(ok),
                 ",".join(missing), ua_source, __import__('app.users', fromlist=['scoped_user_id']).scoped_user_id()),
            )
            account_id = cur.lastrowid
        if proxy_changed:
            self._proxy_changed(account_id)
        return self.get_account(account_id, include_secret=False)

    def create_browser_account(self, platform: str, label: str, proxy_url: str = "") -> dict:
        """Аккаунт без cookie — под вход владельца в браузере сервиса (``app/browser_login.py``). Тот же платформа +
        метка уже есть — он и остаётся (cookie не трогаем); прокси меняется, только если задан."""
        platform = platform.lower().strip()
        label = label.strip()
        if platform not in VALID_PLATFORMS:
            raise ValueError(f"unsupported platform: {platform}")
        if not label:
            raise ValueError("label is required")
        proxy_url = _account_proxy(proxy_url) if proxy_url.strip() else ""
        existing = self.db.query_one("SELECT id, deleted_at FROM accounts WHERE platform = ? AND label = ?",
                                     (platform, label))
        if existing and not existing["deleted_at"]:
            account_id = existing["id"]
        else:
            empty = self.cipher.encrypt_json([])
            if existing:
                self.db.execute(
                    "UPDATE accounts SET encrypted_cookies = ?, cookie_count = 0, has_required_cookies = 0, "
                    "missing_cookies = '', user_agent = '', deleted_at = NULL, session_method = 'browser', "
                    "ua_source = '', session_state = '', session_reason = '', session_alerted = '', "
                    "session_suspect_at = NULL, gsession_state = '', gsession_reason = '', gsession_next_at = NULL, "
                    "gsession_health_at = NULL, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (empty, existing["id"]))
                account_id = existing["id"]
            else:
                account_id = self.db.execute(
                    "INSERT INTO accounts (platform, label, encrypted_cookies, encrypted_proxy_url, cookie_count, "
                    "has_required_cookies, missing_cookies, session_method, owner_user_id) VALUES (?, ?, ?, '', 0, 0, '', 'browser', ?)",
                    (platform, label, empty, __import__('app.users', fromlist=['scoped_user_id']).scoped_user_id())).lastrowid
        if proxy_url:
            self.set_account_proxy(account_id, proxy_url)
        return self.get_account(account_id)

    def save_browser_login(self, account_id: int, cookies: list[CookieRecord], user_agent: str) -> dict:
        """Вход владельца в браузере сервиса: cookie профиля и настоящий UA этого Chromium. Новый случай входа —
        состояние «вход живой», заход браузера только что был (профиль — тот же)."""
        account = self.get_account(account_id)
        user_agent = _account_user_agent(user_agent)
        ok, missing = required_cookie_status(account["platform"], cookies)
        self.db.execute(
            """
            UPDATE accounts
            SET encrypted_cookies = ?, user_agent = ?, cookie_count = ?, has_required_cookies = ?, missing_cookies = ?,
                updated_at = CURRENT_TIMESTAMP, cookies_set_at = CURRENT_TIMESTAMP, browser_login_at = CURRENT_TIMESTAMP,
                session_method = 'browser', ua_source = 'service_browser',
                session_state = 'ok', session_reason = '', session_alerted = '', session_suspect_at = NULL,
                gsession_state = '', gsession_reason = '', gsession_next_at = NULL, gsession_health_at = NULL,
                session_checked_at = CURRENT_TIMESTAMP, session_ok_at = CURRENT_TIMESTAMP,
                keepalive_at = CURRENT_TIMESTAMP, keepalive_next_at = NULL
            WHERE id = ?
            """,
            (self.cipher.encrypt_json(cookies_to_jsonable(cookies)), user_agent, len(cookies), int(ok),
             ",".join(missing), int(account_id)),
        )
        return self.get_account(account_id)

    def _proxy_changed(self, account_id: int) -> None:
        """Прокси аккаунта сменился: прежняя проверка адреса выхода больше не про него."""
        self.db.execute(
            "UPDATE accounts SET proxy_set_at = CURRENT_TIMESTAMP, proxy_ip = '', proxy_country = '', proxy_tz = '', "
            "proxy_checked_at = NULL WHERE id = ?", (int(account_id),))

    def list_accounts(self) -> list[dict]:
        from app.users import scoped_user_id
        uid = scoped_user_id()
        where_user = " AND owner_user_id = ?" if uid is not None else ""
        params: tuple = (uid,) if uid is not None else ()
        rows = self.db.query_all(
            f"""
            SELECT id, platform, label, encrypted_proxy_url, user_agent, handle, cookie_count, has_required_cookies,
                   missing_cookies, created_at, updated_at, keepalive, keepalive_at, session_state, session_reason,
                   session_checked_at, proxy_policy, session_method, publish_method, oauth_secret, oauth_remote_id, oauth_remote_name, oauth_scope,
                   oauth_state, oauth_reason, oauth_checked_at, oauth_connected_at, ai_label,
                   gsession_rotate, gsession_at, gsession_state, gsession_reason
            FROM accounts
            WHERE deleted_at IS NULL{where_user}
            ORDER BY platform, label
            """,
            params,
        )
        return [self._account_from_row(row, include_secret=False) for row in rows]

    def get_account(self, account_id: int, include_secret: bool = False, include_deleted: bool = False) -> dict:
        from app.users import scoped_user_id
        row = self.db.query_one("SELECT * FROM accounts WHERE id = ?", (account_id,))
        if not row or (row["deleted_at"] and not include_deleted):
            raise KeyError(f"account not found: {account_id}")
        uid = scoped_user_id()
        if uid is not None and (row["owner_user_id"] if "owner_user_id" in row.keys() else None) != uid:
            raise KeyError(f"account not found: {account_id}")
        data = self._account_from_row(row, include_secret=include_secret)
        if include_secret:
            data["cookies"] = self._stored_cookies(row["encrypted_cookies"])
        return data

    def delete_account(self, account_id: int) -> dict:
        account = self.get_account(account_id, include_deleted=False)
        self.db.execute(
            """
            UPDATE accounts
            SET deleted_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP, oauth_secret = ''
            WHERE id = ?
            """,
            (account_id,),
        )
        return account

    def set_account_proxy(self, account_id: int, proxy_url: str) -> dict:
        """Только прокси аккаунта, cookie не трогаем (вставлять их заново ради прокси неудобно).
        Пусто — убрать прокси: публикация пойдёт с адреса сервера."""
        self.get_account(account_id)
        proxy_url = _account_proxy(proxy_url) if proxy_url.strip() else ""
        encrypted = self.cipher.encrypt_json(proxy_url) if proxy_url else ""
        before = self.db.query_one("SELECT encrypted_proxy_url FROM accounts WHERE id = ?", (account_id,))
        self.db.execute(
            "UPDATE accounts SET encrypted_proxy_url = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (encrypted, account_id),
        )
        old = before["encrypted_proxy_url"] if before else ""
        if (str(self.cipher.decrypt_json(old)).strip() if old else "") != proxy_url:
            self._proxy_changed(account_id)
        return self.get_account(account_id)

    def set_account_channel(self, account_id: int, channel: str) -> dict:
        """Канал YouTube, куда грузить (``accounts.handle``): у одного входа Google их бывает
        несколько, без выбора ролик уходит на канал по умолчанию. Пусто — канал по умолчанию."""
        account = self.get_account(account_id)
        if account["platform"] != "youtube":
            raise ValueError("channel: только для аккаунтов YouTube")
        self.db.execute(
            "UPDATE accounts SET handle = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (youtube_channel(channel), account_id),
        )
        return self.get_account(account_id)

    def set_account_keepalive(self, account_id: int, enabled: bool | None) -> dict:
        """Поддержка входа браузером для аккаунта (app/session_keepalive.py): True/False; None — по умолчанию
        (включена, если у аккаунта свой прокси)."""
        self.get_account(account_id)
        value = None if enabled is None else int(bool(enabled))
        self.db.execute("UPDATE accounts SET keepalive = ?, keepalive_next_at = NULL WHERE id = ?", (value, account_id))
        return self.get_account(account_id)

    def _stored_cookies(self, encrypted: str) -> list[CookieRecord]:
        """Банка аккаунта без повторов (``dedupe_cookies``): банки, сохранённые до 30.11, могли прийти с каждой
        cookie дважды — Google с повторами в ``Cookie`` видит «без входа». Слияния ниже пишут уже без повторов."""
        return dedupe_cookies(cookies_from_jsonable(self.cipher.decrypt_json(encrypted)))

    def dedupe_account_cookies(self, account_id: int) -> int:
        """Переписать банку аккаунта без повторов (одной транзакцией). Вернуть, сколько повторов убрано (0 — не
        трогали). Значения не меняются: только лишние копии тех же имени + домена + пути."""
        with self.db.transaction():
            row = self.db.query_one("SELECT platform, encrypted_cookies FROM accounts WHERE id = ?", (account_id,))
            if not row:
                raise KeyError(f"account not found: {account_id}")
            raw = cookies_from_jsonable(self.cipher.decrypt_json(row["encrypted_cookies"]))
            cookies = dedupe_cookies(raw)
            removed = len(raw) - len(cookies)
            if removed:
                ok, missing = required_cookie_status(row["platform"], cookies)
                self.db.execute(
                    "UPDATE accounts SET encrypted_cookies = ?, cookie_count = ?, has_required_cookies = ?, "
                    "missing_cookies = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (self.cipher.encrypt_json(cookies_to_jsonable(cookies)), len(cookies), int(ok),
                     ",".join(missing), account_id))
        return removed

    def get_account_cookies(self, account_id: int):
        row = self.db.query_one("SELECT encrypted_cookies FROM accounts WHERE id = ?", (account_id,))
        if not row:
            raise KeyError(f"account not found: {account_id}")
        return self._stored_cookies(row["encrypted_cookies"])

    def update_account_cookie_values(self, account_id: int, updates: dict[str, str]) -> bool:
        """Merge refreshed cookie values (name -> value) into the stored jar so a
        rotating session stays alive. Existing records keep their domain/flags;
        unknown names are appended with the platform default domain. Returns True
        if anything changed."""
        if not updates:
            return False
        # Чтение, слияние и запись — одной транзакцией: загрузка, заход браузера и Studio пишут ротации из разных
        # потоков, и без неё одна запись затирала бы другую.
        with self.db.transaction():
            return self._merge_cookie_values(account_id, updates)

    def _merge_cookie_values(self, account_id: int, updates: dict[str, str]) -> bool:
        row = self.db.query_one(
            "SELECT platform, encrypted_cookies FROM accounts WHERE id = ? AND deleted_at IS NULL",
            (account_id,),
        )
        if not row:
            return False
        cookies = self._stored_cookies(row["encrypted_cookies"])
        default_domain = DEFAULT_DOMAINS.get(row["platform"], "")
        seen: set[str] = set()
        out: list[CookieRecord] = []
        changed = False
        for cookie in cookies:
            # YouTube: «имя → значение» приходят с youtube.com (загрузка, проверка, yt-dlp). Одноимённые cookie
            # google.com (SID, SIDCC, __Secure-*PSIDTS там свои) этим не перетираем — их продлевает
            # app/google_rotation.py через merge_account_cookies с доменом.
            if row["platform"] == "youtube" and _in_family(cookie.domain, GOOGLE_FAMILY):
                out.append(cookie)
                continue
            new_value = updates.get(cookie.name)
            if new_value and new_value != cookie.value:
                out.append(_dc_replace(cookie, value=new_value))
                changed = True
            else:
                out.append(cookie)
            seen.add(cookie.name)
        for name, value in updates.items():
            if name not in seen and value:
                out.append(CookieRecord(name=name, value=value, domain=default_domain))
                changed = True
        if not changed:
            return False
        ok, missing = required_cookie_status(row["platform"], out)
        self.db.execute(
            """
            UPDATE accounts
            SET encrypted_cookies = ?, cookie_count = ?, has_required_cookies = ?,
                missing_cookies = ?, updated_at = CURRENT_TIMESTAMP, cookies_rotated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                self.cipher.encrypt_json(cookies_to_jsonable(out)),
                len(out),
                int(ok),
                ",".join(missing),
                account_id,
            ),
        )
        return True

    def merge_account_cookies(self, account_id: int, fresh: list[dict], family: str) -> list[str]:
        """Свежие cookie с доменами (``{name, value, domain, expires?}``, например из Set-Cookie) — в банку аккаунта,
        только домены ``family`` (``google.com`` / ``youtube.com``): запись того же имени и домена, иначе того же имени
        в этом семействе; нет — новая запись с её доменом. Пустые и ``deleted`` — мимо. Одной транзакцией, как
        ``update_account_cookie_values``. Вернуть имена изменённых (значения — никогда)."""
        items = [i for i in fresh or [] if isinstance(i, dict) and i.get("name") and _live_value(i.get("value"))
                 and _in_family(str(i.get("domain") or ""), family)]
        if not items:
            return []
        with self.db.transaction():
            row = self.db.query_one("SELECT platform, encrypted_cookies FROM accounts WHERE id = ? AND deleted_at IS NULL",
                                    (account_id,))
            if not row:
                return []
            cookies = self._stored_cookies(row["encrypted_cookies"])
            changed: list[str] = []
            for item in items:
                name, value = str(item["name"]), str(item["value"])
                domain = str(item.get("domain") or "").strip().lower()
                host = domain.lstrip(".")
                same = [i for i, c in enumerate(cookies) if c.name == name and c.domain.lower().lstrip(".") == host]
                near = same or [i for i, c in enumerate(cookies) if c.name == name and _in_family(c.domain, family)]
                expires = item.get("expires") if isinstance(item.get("expires"), int) and item["expires"] > 0 else None
                if near:
                    index = near[0]
                    old = cookies[index]
                    if old.value == value:
                        continue
                    cookies[index] = _dc_replace(old, value=value, expires=expires or old.expires)
                else:
                    cookies.append(CookieRecord(name=name, value=value, domain=domain or f".{family}",
                                                secure=bool(item.get("secure", True)),
                                                http_only=bool(item.get("http_only", False)), expires=expires))
                changed.append(name)
            if not changed:
                return []
            ok, missing = required_cookie_status(row["platform"], cookies)
            self.db.execute(
                "UPDATE accounts SET encrypted_cookies = ?, cookie_count = ?, has_required_cookies = ?, "
                "missing_cookies = ?, updated_at = CURRENT_TIMESTAMP, cookies_rotated_at = CURRENT_TIMESTAMP "
                "WHERE id = ?",
                (self.cipher.encrypt_json(cookies_to_jsonable(cookies)), len(cookies), int(ok), ",".join(missing),
                 account_id))
        return sorted(set(changed))

    def get_account_proxy_url(self, account_id: int) -> str:
        """Адрес, через который ходят запросы площадки от имени аккаунта: свой прокси; нет — только то, что владелец
        разрешил (``accounts.proxy_policy``: общий прокси сервиса или адрес сервера). Иначе ``AccountProxyMissing``:
        запрос не идёт, молча на чужой адрес — никогда (app/account_session.py)."""
        row = self.db.query_one("SELECT label, encrypted_proxy_url, proxy_policy FROM accounts WHERE id = ?",
                                (account_id,))
        if not row:
            raise KeyError(f"account not found: {account_id}")
        own = self.get_account_own_proxy_url(account_id)
        policy = effective_policy(row["proxy_policy"] or "")
        return resolve_proxy(own, policy, self.get_global_proxy_url() if not own and policy == "global" else "",
                             row["label"] or "")

    def get_account_own_proxy_url(self, account_id: int) -> str:
        """Только свой прокси аккаунта (пусто — нет): для выгрузки настроек, не для запросов."""
        row = self.db.query_one("SELECT encrypted_proxy_url FROM accounts WHERE id = ?", (account_id,))
        if not row:
            raise KeyError(f"account not found: {account_id}")
        encrypted = row["encrypted_proxy_url"] or ""
        return str(self.cipher.decrypt_json(encrypted)).strip() if encrypted else ""

    def _account_from_row(self, row, include_secret: bool) -> dict:
        data = dict(row)
        encrypted_proxy_url = data.get("encrypted_proxy_url") or ""
        proxy_url = ""
        if encrypted_proxy_url:
            proxy_url = str(self.cipher.decrypt_json(encrypted_proxy_url)).strip()
        data["has_required_cookies"] = bool(data["has_required_cookies"])
        data["proxy_configured"] = bool(proxy_url)
        if "keepalive" in data:
            # Своё значение аккаунта или по умолчанию: браузер поддерживает вход, если у аккаунта свой прокси.
            own = data["keepalive"]
            data["keepalive"] = None if own is None else bool(own)
            data["keepalive_on"] = bool(own) if own is not None else bool(proxy_url)
        data.pop("session_alerted", None)
        # Официальные API (app/official_api_schema.py): токены не отдаём, только «подключено» и канал.
        public_view(data)
        # Продление входа YouTube по cookie (app/google_rotation.py): своё значение и что действует.
        rotation_view(data)
        # Тот же выбор, что у get_account_proxy_url: без своего прокси — только разрешённое владельцем.
        policy = effective_policy(data.get("proxy_policy") or "")
        if proxy_url:
            data["proxy_display"] = _redact_proxy_url(proxy_url)
        elif policy == "global":
            data["proxy_display"] = "global proxy" if self.get_global_proxy_url() else "no proxy"
        elif policy == "direct":
            data["proxy_display"] = "direct"
        else:
            data["proxy_display"] = "no proxy"
        if include_secret:
            data["proxy_url"] = proxy_url
        data.pop("encrypted_cookies", None)
        data.pop("encrypted_proxy_url", None)
        return data
