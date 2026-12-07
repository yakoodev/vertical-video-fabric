"""Хранилище, клиент хост-демона браузерных профилей и провайдер публикации для JobWorker.

Каждый профиль в SQLite (`browser_profiles`) закрепляет за собой:
  * постоянную папку на хосте (`profile_<id>`) с живыми куками и сессией;
  * выделенный порт CDP (`cdp_port`, с 9301+);
  * зашифрованный URL прокси (`http://u:p@h:p`, `socks5://u:p@h:p` или `u:p:h:p`) либо `service` / `direct`;
  * IP-Guard (`strict_ip_guard`, `pinned_exit_ip`, `pinned_exit_country`) — защита от теневого бана при дрейфе прокси;
  * зашифрованные данные автологина (`login`, `password`, `totp_secret`) — при разлогине входит сам, а при капче
    ставит паузу `needs_human` для человека на живом экране VVF;
  * дневной лимит публикаций (`daily_publish_limit`) и плавающий джиттер (`jitter_minutes`);
  * опциональную привязку к аккаунту `accounts.id` и владельцу `owner_user_id` (RBAC).
"""

from __future__ import annotations

import logging
import os
import random
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from app import proxy_config
from app.providers.base import ProviderResult
from app.settings import settings

log = logging.getLogger(__name__)

VALID_BROWSERS = {"auto", "fingerprint-chromium", "chrome", "edge", "firefox"}
VALID_PROXY_MODES = {"service", "custom", "direct"}
VALID_BP_PLATFORMS = {"youtube", "tiktok", "instagram"}
CDP_PORT_START = 9301
CDP_PORT_MAX = 9999

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS browser_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    account_id INTEGER NULL,
    owner_user_id INTEGER NULL,
    browser TEXT NOT NULL DEFAULT 'auto',
    cdp_port INTEGER NOT NULL UNIQUE,
    proxy_mode TEXT NOT NULL DEFAULT 'service',
    encrypted_proxy_url TEXT NOT NULL DEFAULT '',
    fingerprint_seed INTEGER NOT NULL,
    timezone TEXT NOT NULL DEFAULT '',
    locale TEXT NOT NULL DEFAULT 'ru-RU',
    headless INTEGER NOT NULL DEFAULT 1,
    notes TEXT NOT NULL DEFAULT '',
    last_exit_ip TEXT NOT NULL DEFAULT '',
    last_exit_country TEXT NOT NULL DEFAULT '',
    last_exit_tz TEXT NOT NULL DEFAULT '',
    strict_ip_guard INTEGER NOT NULL DEFAULT 1,
    pinned_exit_ip TEXT NOT NULL DEFAULT '',
    pinned_exit_country TEXT NOT NULL DEFAULT '',
    autologin_enabled INTEGER NOT NULL DEFAULT 0,
    encrypted_login_json TEXT NOT NULL DEFAULT '',
    daily_publish_limit INTEGER NOT NULL DEFAULT 6,
    jitter_minutes INTEGER NOT NULL DEFAULT 10,
    warmup_interval_hours INTEGER NOT NULL DEFAULT 24,
    last_publish_at TEXT NULL,
    warmed_at TEXT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS browser_publish_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL,
    daemon_job_id TEXT NOT NULL DEFAULT '',
    platform TEXT NOT NULL,
    source_kind TEXT NOT NULL DEFAULT 'host_path',
    source_id TEXT NOT NULL DEFAULT '',
    video_name TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    visibility TEXT NOT NULL DEFAULT 'public',
    draft_only INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'queued',
    step TEXT NOT NULL DEFAULT '',
    human_reason TEXT NOT NULL DEFAULT '',
    published_url TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    alerted_human INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

_MIGRATE_COLS: tuple[tuple[str, str], ...] = (
    ("owner_user_id", "INTEGER NULL"),
    ("strict_ip_guard", "INTEGER NOT NULL DEFAULT 1"),
    ("pinned_exit_ip", "TEXT NOT NULL DEFAULT ''"),
    ("pinned_exit_country", "TEXT NOT NULL DEFAULT ''"),
    ("autologin_enabled", "INTEGER NOT NULL DEFAULT 0"),
    ("encrypted_login_json", "TEXT NOT NULL DEFAULT ''"),
    ("daily_publish_limit", "INTEGER NOT NULL DEFAULT 6"),
    ("jitter_minutes", "INTEGER NOT NULL DEFAULT 10"),
    ("warmup_interval_hours", "INTEGER NOT NULL DEFAULT 24"),
    ("last_publish_at", "TEXT NULL"),
)


def daemon_base_url() -> str:
    return os.environ.get("VVF_BROWSER_DAEMON_URL", "http://host.docker.internal:8099").rstrip("/")


def daemon_token() -> str:
    env_tok = os.environ.get("VVF_BROWSER_DAEMON_TOKEN", "").strip()
    if env_tok:
        return env_tok
    try:
        return settings.ensure_api_token()
    except Exception:
        return ""


def _daemon_headers() -> dict[str, str]:
    tok = daemon_token()
    return {"Authorization": f"Bearer {tok}"} if tok else {}


def _mask_login(login: str) -> str:
    s = str(login or "").strip()
    if not s:
        return ""
    if "@" in s:
        head, tail = s.split("@", 1)
        vis = head[:2] + "***" if len(head) > 2 else "***"
        return f"{vis}@{tail}"
    if len(s) <= 3:
        return s[0] + "***"
    return s[:2] + "***" + s[-1]


class BrowserProfileStore:
    """CRUD-обёртка поверх `store.db` и `store.cipher`."""

    def __init__(self, store: Any) -> None:
        self.store = store
        self.db = store.db
        self.cipher = store.cipher
        self.ensure_table()

    def ensure_table(self) -> None:
        for stmt in SCHEMA_SQL.strip().split(";"):
            stmt = stmt.strip()
            if stmt:
                self.db.execute(stmt)
        cols = {str(r["name"]) for r in self.db.query_all("PRAGMA table_info(browser_profiles)")}
        for col, ddl in _MIGRATE_COLS:
            if col not in cols:
                self.db.execute(f"ALTER TABLE browser_profiles ADD COLUMN {col} {ddl}")

    def _next_free_port(self) -> int:
        rows = self.db.query_all("SELECT cdp_port FROM browser_profiles ORDER BY cdp_port ASC")
        used = {int(r["cdp_port"]) for r in rows}
        for p in range(CDP_PORT_START, CDP_PORT_MAX + 1):
            if p not in used:
                return p
        raise RuntimeError("Свободные порты CDP (9301–9999) закончились")

    def _decrypt_proxy(self, raw: str) -> str:
        if not raw:
            return ""
        try:
            val = self.cipher.decrypt_json(raw)
            if isinstance(val, str):
                return val
            if isinstance(val, dict):
                return str(val.get("url") or val.get("proxy_url") or "")
            return ""
        except Exception:
            return ""

    def _encrypt_proxy(self, url: str) -> str:
        if not url:
            return ""
        return self.cipher.encrypt_json(url)

    def _decrypt_creds(self, raw: str) -> dict[str, str]:
        if not raw:
            return {}
        try:
            val = self.cipher.decrypt_json(raw)
            if isinstance(val, dict):
                return {
                    "login": str(val.get("login") or ""),
                    "password": str(val.get("password") or ""),
                    "totp_secret": str(val.get("totp_secret") or ""),
                }
        except Exception:
            pass
        return {}

    def _public_row(self, row: Any) -> dict[str, Any]:
        d = dict(row)
        raw_proxy = self._decrypt_proxy(d.pop("encrypted_proxy_url", ""))
        creds = self._decrypt_creds(d.pop("encrypted_login_json", ""))
        mode = d.get("proxy_mode") or "service"
        if mode == "custom":
            proxy_display = proxy_config.masked(raw_proxy) if raw_proxy else "не задан"
        elif mode == "service":
            svc = (proxy_config.download_proxy() or proxy_config.gemini_proxy())
            proxy_display = f"прокси сервиса ({proxy_config.masked(svc)})" if svc else "прокси сервиса (не задан)"
        else:
            proxy_display = "напрямую (direct)"
        d["proxy_configured"] = bool(raw_proxy) if mode == "custom" else (mode == "service")
        d["proxy_display"] = proxy_display
        d["headless"] = bool(d.get("headless"))
        d["strict_ip_guard"] = bool(d.get("strict_ip_guard", 1))
        d["autologin_enabled"] = bool(d.get("autologin_enabled", 0))
        d["autologin_login_hint"] = _mask_login(creds.get("login", ""))
        d["autologin_has_password"] = bool(creds.get("password"))
        d["autologin_has_totp"] = bool(creds.get("totp_secret"))
        d["daily_publish_limit"] = int(d.get("daily_publish_limit") or 6)
        d["jitter_minutes"] = int(d.get("jitter_minutes") or 0)
        d["warmup_interval_hours"] = int(d.get("warmup_interval_hours") or 24)
        d["publishes_today"] = self.publishes_today(int(d["id"]))
        return d

    def publishes_today(self, profile_id: int) -> int:
        today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d") + "%"
        row = self.db.query_one(
            "SELECT COUNT(*) AS n FROM browser_publish_jobs WHERE profile_id = ? AND status = 'done' AND draft_only = 0 AND created_at LIKE ?",
            (int(profile_id), today_prefix),
        )
        return int(row["n"]) if row else 0

    def check_daily_limit(self, profile_id: int) -> None:
        row = self.db.query_one("SELECT name, daily_publish_limit FROM browser_profiles WHERE id = ?", (int(profile_id),))
        if not row:
            return
        cap = int(row["daily_publish_limit"] or 0)
        if cap <= 0:
            return
        used = self.publishes_today(int(profile_id))
        if used >= cap:
            raise ValueError(
                f"Антиспам-лимит профиля «{row['name']}»: уже опубликовано {used}/{cap} роликов за сегодня. "
                "Увеличьте лимит в настройках профиля или дождитесь завтра."
            )

    def list_profiles(self) -> list[dict[str, Any]]:
        from app.users import scoped_user_id

        uid = scoped_user_id()
        if uid is not None:
            rows = self.db.query_all("SELECT * FROM browser_profiles WHERE owner_user_id = ? ORDER BY id ASC", (uid,))
        else:
            rows = self.db.query_all("SELECT * FROM browser_profiles ORDER BY id ASC")
        return [self._public_row(r) for r in rows]

    def get_profile(self, profile_id: int) -> dict[str, Any]:
        from app.users import scoped_user_id

        row = self.db.query_one("SELECT * FROM browser_profiles WHERE id = ?", (profile_id,))
        if not row:
            raise KeyError(f"Профиль #{profile_id} не найден")
        uid = scoped_user_id()
        if uid is not None and row["owner_user_id"] != uid:
            raise KeyError(f"Профиль #{profile_id} не найден")
        return self._public_row(row)

    def get_profile_for_account(self, account_id: int) -> dict[str, Any] | None:
        row = self.db.query_one(
            "SELECT * FROM browser_profiles WHERE account_id = ? ORDER BY id ASC LIMIT 1",
            (int(account_id),),
        )
        return self._public_row(row) if row else None

    def resolve_proxy_url(self, profile_id: int) -> str:
        row = self.db.query_one(
            "SELECT proxy_mode, encrypted_proxy_url, account_id FROM browser_profiles WHERE id = ?",
            (profile_id,),
        )
        if not row:
            raise KeyError(f"Профиль #{profile_id} не найден")
        mode = row["proxy_mode"] or "service"
        if mode == "direct":
            return ""
        if mode == "custom":
            url = self._decrypt_proxy(row["encrypted_proxy_url"] or "")
            if not url:
                raise ValueError("Для профиля выбран свой прокси, но URL не задан")
            return url
        if row["account_id"]:
            try:
                acc_proxy = self.store.get_account_proxy_url(int(row["account_id"]))
                if acc_proxy:
                    return acc_proxy
            except Exception:
                pass
        return proxy_config.download_proxy() or proxy_config.gemini_proxy() or ""

    def resolve_autologin(self, profile_id: int) -> dict[str, str] | None:
        row = self.db.query_one(
            "SELECT autologin_enabled, encrypted_login_json FROM browser_profiles WHERE id = ?",
            (int(profile_id),),
        )
        if not row or not bool(row["autologin_enabled"]):
            return None
        creds = self._decrypt_creds(row["encrypted_login_json"] or "")
        if not creds.get("login") or not creds.get("password"):
            return None
        return creds

    def set_credentials(
        self,
        profile_id: int,
        *,
        login: str | None = None,
        password: str | None = None,
        totp_secret: str | None = None,
        enabled: bool | None = None,
        clear: bool = False,
    ) -> dict[str, Any]:
        self.get_profile(profile_id)
        if clear:
            self.db.execute(
                "UPDATE browser_profiles SET autologin_enabled = 0, encrypted_login_json = '', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (int(profile_id),),
            )
            return self.get_profile(profile_id)
        row = self.db.query_one("SELECT autologin_enabled, encrypted_login_json FROM browser_profiles WHERE id = ?", (int(profile_id),))
        current = self._decrypt_creds(row["encrypted_login_json"] or "") if row else {}
        if login is not None:
            current["login"] = str(login).strip()
        if password is not None and str(password) != "":
            current["password"] = str(password)
        if totp_secret is not None:
            cleaned_totp = str(totp_secret).strip()
            if cleaned_totp == "-":
                current["totp_secret"] = ""
            elif cleaned_totp:
                current["totp_secret"] = cleaned_totp
        enc = self.cipher.encrypt_json(current) if (current.get("login") or current.get("password")) else ""
        en_val = int(bool(row["autologin_enabled"])) if enabled is None else int(bool(enabled))
        self.db.execute(
            "UPDATE browser_profiles SET autologin_enabled = ?, encrypted_login_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (en_val, enc, int(profile_id)),
        )
        return self.get_profile(profile_id)

    def create_profile(
        self,
        *,
        name: str,
        account_id: int | None = None,
        browser: str = "auto",
        cdp_port: int | None = None,
        proxy_mode: str = "service",
        proxy_url: str = "",
        fingerprint_seed: int | None = None,
        timezone: str = "",
        locale: str = "ru-RU",
        headless: bool = True,
        notes: str = "",
        strict_ip_guard: bool = True,
        daily_publish_limit: int = 6,
        jitter_minutes: int = 10,
        warmup_interval_hours: int = 24,
        auto_switch_method: bool = False,
    ) -> dict[str, Any]:
        from app.users import scoped_user_id

        name = (name or "").strip()
        if not name:
            raise ValueError("Укажите название профиля")
        browser = (browser or "auto").strip().lower()
        if browser not in VALID_BROWSERS:
            raise ValueError(f"Неизвестный браузер: {browser}")
        proxy_mode = (proxy_mode or "service").strip().lower()
        if proxy_mode not in VALID_PROXY_MODES:
            raise ValueError(f"Неизвестный режим прокси: {proxy_mode}")
        norm_proxy = ""
        if proxy_url and proxy_url.strip():
            norm_proxy = proxy_config.normalize_url(proxy_url.strip())
            if proxy_mode == "service":
                proxy_mode = "custom"
        if proxy_mode == "custom" and not norm_proxy:
            raise ValueError("Для режима custom укажите URL прокси")

        port = int(cdp_port) if cdp_port else self._next_free_port()
        if not (1024 <= port <= 65535):
            raise ValueError("cdp_port должен быть в диапазоне 1024–65535")
        dup = self.db.query_one("SELECT id FROM browser_profiles WHERE cdp_port = ?", (port,))
        if dup:
            raise ValueError(f"Порт CDP {port} уже закреплён за профилем #{dup['id']}")

        seed = int(fingerprint_seed) if fingerprint_seed else random.randint(100_000, 2_147_000_000)
        uid = scoped_user_id()
        cur = self.db.execute(
            """
            INSERT INTO browser_profiles
              (name, account_id, owner_user_id, browser, cdp_port, proxy_mode, encrypted_proxy_url,
               fingerprint_seed, timezone, locale, headless, notes,
               strict_ip_guard, daily_publish_limit, jitter_minutes, warmup_interval_hours)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                name,
                int(account_id) if account_id else None,
                uid,
                browser,
                port,
                proxy_mode,
                self._encrypt_proxy(norm_proxy),
                seed,
                (timezone or "").strip(),
                (locale or "ru-RU").strip() or "ru-RU",
                int(bool(headless)),
                (notes or "").strip(),
                int(bool(strict_ip_guard)),
                max(0, min(100, int(daily_publish_limit))),
                max(0, min(120, int(jitter_minutes))),
                max(0, min(168, int(warmup_interval_hours))),
            ),
        )
        pid = int(cur.lastrowid)
        if account_id and auto_switch_method:
            try:
                self.db.execute(
                    "UPDATE accounts SET publish_method = 'browser_profile', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (int(account_id),),
                )
            except Exception:
                pass
        return self.get_profile(pid)

    def update_profile(self, profile_id: int, **fields: Any) -> dict[str, Any]:
        self.get_profile(profile_id)
        sets: list[str] = []
        vals: list[Any] = []
        if "name" in fields and fields["name"] is not None:
            name = str(fields["name"]).strip()
            if not name:
                raise ValueError("Название профиля не может быть пустым")
            sets.append("name = ?")
            vals.append(name)
        if "account_id" in fields:
            sets.append("account_id = ?")
            vals.append(int(fields["account_id"]) if fields["account_id"] else None)
        if "browser" in fields and fields["browser"] is not None:
            br = str(fields["browser"]).strip().lower()
            if br not in VALID_BROWSERS:
                raise ValueError(f"Неизвестный браузер: {br}")
            sets.append("browser = ?")
            vals.append(br)
        if "cdp_port" in fields and fields["cdp_port"] is not None:
            port = int(fields["cdp_port"])
            if not (1024 <= port <= 65535):
                raise ValueError("cdp_port должен быть в диапазоне 1024–65535")
            dup = self.db.query_one("SELECT id FROM browser_profiles WHERE cdp_port = ? AND id != ?", (port, profile_id))
            if dup:
                raise ValueError(f"Порт CDP {port} уже закреплён за профилем #{dup['id']}")
            sets.append("cdp_port = ?")
            vals.append(port)
        if "proxy_mode" in fields and fields["proxy_mode"] is not None:
            pm = str(fields["proxy_mode"]).strip().lower()
            if pm not in VALID_PROXY_MODES:
                raise ValueError(f"Неизвестный режим прокси: {pm}")
            sets.append("proxy_mode = ?")
            vals.append(pm)
        if "proxy_url" in fields and fields["proxy_url"] is not None:
            raw = str(fields["proxy_url"]).strip()
            if raw:
                norm = proxy_config.normalize_url(raw)
                sets.append("encrypted_proxy_url = ?")
                vals.append(self._encrypt_proxy(norm))
                if "proxy_mode" not in fields:
                    sets.append("proxy_mode = ?")
                    vals.append("custom")
            else:
                sets.append("encrypted_proxy_url = ?")
                vals.append("")
        if "fingerprint_seed" in fields and fields["fingerprint_seed"] is not None:
            sets.append("fingerprint_seed = ?")
            vals.append(int(fields["fingerprint_seed"]))
        if "timezone" in fields and fields["timezone"] is not None:
            sets.append("timezone = ?")
            vals.append(str(fields["timezone"]).strip())
        if "locale" in fields and fields["locale"] is not None:
            sets.append("locale = ?")
            vals.append(str(fields["locale"]).strip() or "ru-RU")
        if "headless" in fields and fields["headless"] is not None:
            sets.append("headless = ?")
            vals.append(int(bool(fields["headless"])))
        if "notes" in fields and fields["notes"] is not None:
            sets.append("notes = ?")
            vals.append(str(fields["notes"]).strip())
        if "strict_ip_guard" in fields and fields["strict_ip_guard"] is not None:
            sets.append("strict_ip_guard = ?")
            vals.append(int(bool(fields["strict_ip_guard"])))
        if "autologin_enabled" in fields and fields["autologin_enabled"] is not None:
            sets.append("autologin_enabled = ?")
            vals.append(int(bool(fields["autologin_enabled"])))
        if "daily_publish_limit" in fields and fields["daily_publish_limit"] is not None:
            sets.append("daily_publish_limit = ?")
            vals.append(max(0, min(100, int(fields["daily_publish_limit"]))))
        if "jitter_minutes" in fields and fields["jitter_minutes"] is not None:
            sets.append("jitter_minutes = ?")
            vals.append(max(0, min(120, int(fields["jitter_minutes"]))))
        if "warmup_interval_hours" in fields and fields["warmup_interval_hours"] is not None:
            sets.append("warmup_interval_hours = ?")
            vals.append(max(0, min(168, int(fields["warmup_interval_hours"]))))
        if sets:
            sets.append("updated_at = CURRENT_TIMESTAMP")
            vals.append(profile_id)
            self.db.execute(f"UPDATE browser_profiles SET {', '.join(sets)} WHERE id = ?", vals)
        return self.get_profile(profile_id)

    def record_exit(self, profile_id: int, exit_ip: str, exit_country: str, exit_tz: str) -> None:
        # Если закреплённого IP ещё не было — закрепляем первый проверенный выход для IP-Guard
        self.db.execute(
            """UPDATE browser_profiles
               SET last_exit_ip = ?,
                   last_exit_country = ?,
                   last_exit_tz = ?,
                   pinned_exit_ip = CASE WHEN pinned_exit_ip = '' THEN ? ELSE pinned_exit_ip END,
                   pinned_exit_country = CASE WHEN pinned_exit_country = '' THEN ? ELSE pinned_exit_country END,
                   updated_at = CURRENT_TIMESTAMP
               WHERE id = ?""",
            (exit_ip or "", exit_country or "", exit_tz or "", exit_ip or "", exit_country or "", profile_id),
        )

    def confirm_exit_ip(self, profile_id: int, exit_ip: str = "", exit_country: str = "") -> dict[str, Any]:
        """Явно подтверждает новый IP/страну прокси (или сбрасывает закрепление, если поля пустые)."""
        self.get_profile(profile_id)
        self.db.execute(
            "UPDATE browser_profiles SET pinned_exit_ip = ?, pinned_exit_country = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (str(exit_ip or "").strip(), str(exit_country or "").strip().upper(), int(profile_id)),
        )
        return self.get_profile(profile_id)

    def record_warmup(self, profile_id: int) -> None:
        self.db.execute(
            "UPDATE browser_profiles SET warmed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (profile_id,),
        )

    def record_publish(self, profile_id: int) -> None:
        self.db.execute(
            "UPDATE browser_profiles SET last_publish_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (profile_id,),
        )

    def delete_profile(self, profile_id: int) -> None:
        self.get_profile(profile_id)
        cur = self.db.execute("DELETE FROM browser_profiles WHERE id = ?", (profile_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Профиль #{profile_id} не найден")

    # --- Журнал задач CDP-публикации ---

    def create_publish_job(
        self,
        *,
        profile_id: int,
        daemon_job_id: str,
        platform: str,
        source_kind: str,
        source_id: str,
        video_name: str,
        title: str,
        description: str,
        visibility: str,
        draft_only: bool,
        status: str = "queued",
        step: str = "queued",
    ) -> dict[str, Any]:
        cur = self.db.execute(
            """INSERT INTO browser_publish_jobs
               (profile_id, daemon_job_id, platform, source_kind, source_id, video_name, title, description, visibility, draft_only, status, step)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (profile_id, daemon_job_id, platform, source_kind, source_id, video_name, title, description, visibility, int(bool(draft_only)), status, step),
        )
        return self.get_publish_job(int(cur.lastrowid))

    def get_publish_job(self, job_id: int) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM browser_publish_jobs WHERE id = ?", (job_id,))
        if not row:
            raise KeyError(f"Задача публикации #{job_id} не найдена")
        d = dict(row)
        d["draft_only"] = bool(d.get("draft_only"))
        d["alerted_human"] = bool(d.get("alerted_human"))
        return d

    def list_publish_jobs(self, limit: int = 30) -> list[dict[str, Any]]:
        from app.users import scoped_user_id

        uid = scoped_user_id()
        if uid is not None:
            rows = self.db.query_all(
                """SELECT j.* FROM browser_publish_jobs j
                   JOIN browser_profiles p ON p.id = j.profile_id
                   WHERE p.owner_user_id = ?
                   ORDER BY j.id DESC LIMIT ?""",
                (uid, int(limit)),
            )
        else:
            rows = self.db.query_all("SELECT * FROM browser_publish_jobs ORDER BY id DESC LIMIT ?", (int(limit),))
        out = []
        for r in rows:
            d = dict(r)
            d["draft_only"] = bool(d.get("draft_only"))
            d["alerted_human"] = bool(d.get("alerted_human"))
            out.append(d)
        return out

    def sync_publish_job(self, job_id: int, remote: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """Обновляет статус задачи из хост-демона; возвращает (задача, впервые_ли_needs_human)."""
        prev = self.get_publish_job(job_id)
        new_status = str(remote.get("status") or prev["status"])
        newly_human = new_status == "needs_human" and not prev["alerted_human"]
        self.db.execute(
            """UPDATE browser_publish_jobs
               SET status = ?, step = ?, human_reason = ?, published_url = ?, error = ?,
                   alerted_human = CASE WHEN ? = 1 THEN 1 ELSE alerted_human END,
                   updated_at = CURRENT_TIMESTAMP
               WHERE id = ?""",
            (
                new_status,
                str(remote.get("step") or prev["step"]),
                str(remote.get("human_reason") or ""),
                str(remote.get("published_url") or prev["published_url"]),
                str(remote.get("error") or prev["error"]),
                1 if newly_human else 0,
                job_id,
            ),
        )
        if new_status == "done" and prev["status"] != "done" and not prev["draft_only"]:
            self.record_publish(int(prev["profile_id"]))
        return self.get_publish_job(job_id), newly_human


# --------------------------------------------------------------------------- #
# HTTP-клиент к хост-демону (async + sync для JobWorker)
# --------------------------------------------------------------------------- #


async def daemon_get_health() -> dict[str, Any]:
    url = f"{daemon_base_url()}/health"
    try:
        async with httpx.AsyncClient(timeout=4.0) as cl:
            r = await cl.get(url, headers=_daemon_headers())
            if r.status_code == 200:
                return r.json()
            return {"ok": False, "error": f"HTTP {r.status_code}", "browsers": {}, "running": {}}
    except Exception as exc:
        return {"ok": False, "error": f"Хост-демон недоступен ({exc.__class__.__name__})", "browsers": {}, "running": {}}


async def daemon_post(path: str, payload: dict[str, Any] | None = None, timeout: float = 45.0) -> dict[str, Any]:
    url = f"{daemon_base_url()}{path}"
    async with httpx.AsyncClient(timeout=timeout) as cl:
        r = await cl.post(url, json=payload or {}, headers=_daemon_headers())
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail") or r.text
        except Exception:
            detail = r.text
        raise RuntimeError(str(detail))
    return r.json()


async def daemon_delete(path: str, timeout: float = 15.0) -> dict[str, Any]:
    url = f"{daemon_base_url()}{path}"
    async with httpx.AsyncClient(timeout=timeout) as cl:
        r = await cl.delete(url, headers=_daemon_headers())
    if r.status_code >= 400:
        raise RuntimeError(r.text)
    return r.json()


async def daemon_get(path: str, timeout: float = 10.0) -> dict[str, Any]:
    url = f"{daemon_base_url()}{path}"
    async with httpx.AsyncClient(timeout=timeout) as cl:
        r = await cl.get(url, headers=_daemon_headers())
    if r.status_code >= 400:
        raise RuntimeError(r.text)
    return r.json()


async def daemon_stage_file(local_path: str, filename: str) -> str:
    """Переливает видеофайл из Docker-контейнера на хост-демон для загрузки через DOM.setFileInputFiles."""
    p = Path(local_path)
    if not p.is_file():
        raise FileNotFoundError(f"Файл не найден в контейнере: {local_path}")
    url = f"{daemon_base_url()}/stage-video?filename={quote(filename or p.name)}"
    headers = {**_daemon_headers(), "Content-Type": "application/octet-stream"}

    async def chunks():
        with p.open("rb") as f:
            while True:
                buf = f.read(1024 * 1024)
                if not buf:
                    break
                yield buf

    async with httpx.AsyncClient(timeout=300.0) as cl:
        r = await cl.put(url, content=chunks(), headers=headers)
    if r.status_code >= 400:
        raise RuntimeError(f"Не удалось передать видео на хост-демон: {r.text}")
    return str(r.json()["path"])


def _sync_daemon_request(method: str, path: str, *, json_body: dict[str, Any] | None = None, content: Any = None, extra_headers: dict[str, str] | None = None, timeout: float = 45.0) -> dict[str, Any]:
    url = f"{daemon_base_url()}{path}"
    headers = {**_daemon_headers(), **(extra_headers or {})}
    with httpx.Client(timeout=timeout) as cl:
        r = cl.request(method, url, json=json_body, content=content, headers=headers)
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail") or r.text
        except Exception:
            detail = r.text
        raise RuntimeError(f"HTTP {r.status_code}: {detail}")
    return r.json()


# --------------------------------------------------------------------------- #
# Провайдер публикации для основного JobWorker (app/worker.py)
# --------------------------------------------------------------------------- #


class BrowserProfileProvider:
    """Интеграция браузерного профиля напрямую в основной конвейер JobWorker (PublishDialog, расписание, автопилот)."""

    POLL_INTERVAL_SEC = 2.0
    MAX_WAIT_SEC = 600.0

    def __init__(self, store: Any, account_id: int, platform: str) -> None:
        self.store = store
        self.account_id = int(account_id)
        self.platform = str(platform).lower()

    def upload(
        self,
        *,
        cookies: Any = None,
        file_path: Path,
        title: str,
        description: str,
        privacy: str,
        allow_comments: bool,
        account_label: str,
        proxy_url: str = "",
        **extras: Any,
    ) -> ProviderResult:
        ps = BrowserProfileStore(self.store)
        prof = ps.get_profile_for_account(self.account_id)
        if not prof:
            return ProviderResult(
                status="failed",
                error=f"К аккаунту «{account_label}» не привязан браузерный профиль. Привяжите профиль в Публикации → Аккаунты.",
            )
        pid = int(prof["id"])
        try:
            ps.check_daily_limit(pid)
        except ValueError as exc:
            return ProviderResult(status="failed", error=str(exc))

        # Небольшой антипаттерн-джиттер (2–6 с), чтобы пачки публикаций не стартовали секунда-в-секунду
        if prof.get("jitter_minutes"):
            time.sleep(random.uniform(1.5, 5.0))

        resolved_proxy = ps.resolve_proxy_url(pid)
        try:
            st = _sync_daemon_request(
                "POST",
                f"/profiles/{pid}/start",
                json_body={
                    "browser": prof["browser"],
                    "cdp_port": prof["cdp_port"],
                    "proxy_url": resolved_proxy,
                    "fingerprint_seed": prof["fingerprint_seed"],
                    "timezone": prof["timezone"],
                    "locale": prof["locale"],
                    "headless": prof["headless"],
                    "verify_proxy": True,
                    "strict_ip_guard": prof["strict_ip_guard"],
                    "pinned_exit_ip": prof.get("pinned_exit_ip") or "",
                    "pinned_exit_country": prof.get("pinned_exit_country") or "",
                },
                timeout=45.0,
            )
            if st.get("exit_ip"):
                ps.record_exit(pid, st.get("exit_ip", ""), st.get("exit_country", ""), st.get("exit_tz", ""))
        except Exception as exc:
            msg = str(exc)
            if "IP-Guard" in msg:
                return ProviderResult(status="needs_reauth", error=msg[:450], response={"ip_guard": True, "profile_id": pid})
            return ProviderResult(status="failed", error=f"Не удалось запустить браузерный профиль #{pid}: {msg[:400]}")

        # Передаём видео на хост-демон
        p = Path(file_path)
        if not p.is_file():
            return ProviderResult(status="failed", error=f"Видеофайл не найден: {file_path}")
        try:
            with p.open("rb") as f:
                staged = _sync_daemon_request(
                    "PUT",
                    f"/stage-video?filename={quote(p.name)}",
                    content=f.read(),
                    extra_headers={"Content-Type": "application/octet-stream"},
                    timeout=300.0,
                )
            host_video_path = str(staged["path"])
        except Exception as exc:
            return ProviderResult(status="failed", error=f"Не удалось передать видео на хост-демон: {exc}")

        autologin = ps.resolve_autologin(pid)
        vis = str(privacy or "public").lower()
        if vis not in ("public", "unlisted", "private"):
            vis = "public"
        try:
            res = _sync_daemon_request(
                "POST",
                f"/profiles/{pid}/publish",
                json_body={
                    "platform": self.platform,
                    "video_path": host_video_path,
                    "title": title,
                    "description": description,
                    "visibility": vis,
                    "draft_only": False,
                    "cleanup_video": True,
                    "strip_metadata": True,
                    "autologin": autologin,
                },
                timeout=30.0,
            )
            rjob = res["job"]
            djid = str(rjob["job_id"])
            saved = ps.create_publish_job(
                profile_id=pid,
                daemon_job_id=djid,
                platform=self.platform,
                source_kind="worker_job",
                source_id=str(self.account_id),
                video_name=p.name,
                title=title,
                description=description,
                visibility=vis,
                draft_only=False,
                status=rjob.get("status", "queued"),
                step=rjob.get("step", "queued"),
            )
        except Exception as exc:
            return ProviderResult(status="failed", error=f"Не удалось запустить публикацию в браузере: {exc}")

        deadline = time.monotonic() + self.MAX_WAIT_SEC
        while time.monotonic() < deadline:
            time.sleep(self.POLL_INTERVAL_SEC)
            try:
                cur = _sync_daemon_request("GET", f"/publish-jobs/{djid}", timeout=10.0)
                rem = cur.get("job") or cur
            except Exception:
                continue
            updated, _ = ps.sync_publish_job(int(saved["id"]), rem)
            st_val = updated["status"]
            if st_val == "done":
                return ProviderResult(
                    status="succeeded",
                    remote_id=djid,
                    remote_url=updated.get("published_url") or "",
                    response={"method": "browser_profile", "profile_id": pid, "step": updated.get("step", "")},
                )
            if st_val == "needs_human":
                reason = updated.get("human_reason") or "Требуется действие человека на экране браузерного профиля"
                return ProviderResult(
                    status="needs_reauth",
                    error=f"{reason} (Публикации → Аккаунты → профиль #{pid} → Экран)",
                    response={"method": "browser_profile", "profile_id": pid, "browser_job_id": saved["id"]},
                )
            if st_val in ("failed", "cancelled"):
                return ProviderResult(
                    status="failed",
                    error=updated.get("error") or f"Публикация в браузере завершилась со статусом {st_val}",
                    response={"method": "browser_profile", "profile_id": pid, "step": updated.get("step", "")},
                )

        return ProviderResult(
            status="failed",
            error="Превышено время ожидания публикации через браузерный профиль (10 мин)",
            response={"method": "browser_profile", "profile_id": pid},
        )


def provider_for(store: Any, account: dict[str, Any]) -> BrowserProfileProvider | None:
    """Возвращает BrowserProfileProvider, если у аккаунта выбран publish_method='browser_profile'."""
    if settings.provider_mode == "mock":
        return None
    method = str(account.get("publish_method") or "").strip().lower()
    platform = str(account.get("platform") or "").strip().lower()
    if method != "browser_profile" or platform not in VALID_BP_PLATFORMS:
        return None
    return BrowserProfileProvider(store, int(account["id"]), platform)
