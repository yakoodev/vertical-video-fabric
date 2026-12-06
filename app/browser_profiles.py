"""Хранилище и клиент хост-демона браузерных профилей (Playwright / CDP / антидетект).

Каждый профиль в SQLite (`browser_profiles`) закрепляет за собой:
  * постоянную папку на хосте (`profile_<id>`);
  * выделенный порт CDP (`cdp_port`, с 9301+);
  * зашифрованный URL прокси (`http://u:p@h:p`, `socks5://u:p@h:p` или `u:p:h:p`) либо режим `service` (общий прокси
    сервиса) / `direct`;
  * постоянный `fingerprint_seed` (для `fingerprint-chromium`), язык и часовой пояс (или авто по IP прокси);
  * опциональную привязку к аккаунту `accounts.id`.
"""

from __future__ import annotations

import os
import random
from typing import Any

import httpx

from app import proxy_config
from app.settings import settings

VALID_BROWSERS = {"auto", "fingerprint-chromium", "chrome", "edge", "firefox"}
VALID_PROXY_MODES = {"service", "custom", "direct"}
CDP_PORT_START = 9301
CDP_PORT_MAX = 9999

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS browser_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    account_id INTEGER NULL,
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


class BrowserProfileStore:
    """CRUD-обёртка поверх `store.db` и `store.cipher` (без миграций старых таблиц)."""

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

    def _public_row(self, row: Any) -> dict[str, Any]:
        d = dict(row)
        raw_proxy = self._decrypt_proxy(d.pop("encrypted_proxy_url", ""))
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
        return d

    def list_profiles(self) -> list[dict[str, Any]]:
        rows = self.db.query_all("SELECT * FROM browser_profiles ORDER BY id ASC")
        return [self._public_row(r) for r in rows]

    def get_profile(self, profile_id: int) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM browser_profiles WHERE id = ?", (profile_id,))
        if not row:
            raise KeyError(f"Профиль #{profile_id} не найден")
        return self._public_row(row)

    def resolve_proxy_url(self, profile_id: int) -> str:
        row = self.db.query_one("SELECT proxy_mode, encrypted_proxy_url, account_id FROM browser_profiles WHERE id = ?", (profile_id,))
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
        # mode == "service": если привязан аккаунт со своим прокси — берём его, иначе общий прокси сервиса
        acc_id = row["account_id"]
        if acc_id:
            try:
                acc_row = self.db.query_one("SELECT encrypted_proxy_url FROM accounts WHERE id = ?", (int(acc_id),))
                if acc_row and acc_row["encrypted_proxy_url"]:
                    acc_proxy = self._decrypt_proxy(acc_row["encrypted_proxy_url"])
                    if acc_proxy:
                        return acc_proxy
            except Exception:
                pass
        svc = (proxy_config.download_proxy() or proxy_config.gemini_proxy())
        if not svc:
            raise ValueError("В профиле выбран «прокси сервиса», но общий прокси не задан в настройках")
        return svc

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
    ) -> dict[str, Any]:
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Укажите название профиля")
        br = (browser or "auto").strip().lower()
        if br not in VALID_BROWSERS:
            raise ValueError(f"Неизвестный браузер: {br}")
        pm = (proxy_mode or "service").strip().lower()
        if pm not in VALID_PROXY_MODES:
            raise ValueError(f"Неизвестный режим прокси: {pm}")
        enc_proxy = ""
        if proxy_url.strip():
            norm = proxy_config.normalize_url(proxy_url.strip())
            enc_proxy = self._encrypt_proxy(norm)
            pm = "custom"
        elif pm == "custom":
            raise ValueError("Укажите URL прокси (http://u:p@h:p, socks5://u:p@h:p или u:p:h:p)")

        port = int(cdp_port) if cdp_port else self._next_free_port()
        if not (1024 <= port <= 65535):
            raise ValueError("cdp_port должен быть в диапазоне 1024–65535")
        dup = self.db.query_one("SELECT id FROM browser_profiles WHERE cdp_port = ?", (port,))
        if dup:
            raise ValueError(f"Порт CDP {port} уже закреплён за профилем #{dup['id']}")

        seed = int(fingerprint_seed) if fingerprint_seed else random.randint(100_000, 2_147_000_000)
        cur = self.db.execute(
            """INSERT INTO browser_profiles
               (name, account_id, browser, cdp_port, proxy_mode, encrypted_proxy_url, fingerprint_seed, timezone, locale, headless, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (clean_name, account_id, br, port, pm, enc_proxy, seed, (timezone or "").strip(), (locale or "ru-RU").strip(), int(bool(headless)), (notes or "").strip()),
        )
        return self.get_profile(int(cur.lastrowid))

    def update_profile(self, profile_id: int, **fields: Any) -> dict[str, Any]:
        existing = self.db.query_one("SELECT * FROM browser_profiles WHERE id = ?", (profile_id,))
        if not existing:
            raise KeyError(f"Профиль #{profile_id} не найден")
        sets: list[str] = []
        vals: list[Any] = []
        if "name" in fields and fields["name"] is not None:
            nm = str(fields["name"]).strip()
            if not nm:
                raise ValueError("Название профиля не может быть пустым")
            sets.append("name = ?")
            vals.append(nm)
        if "account_id" in fields:
            sets.append("account_id = ?")
            vals.append(fields["account_id"])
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
                raise ValueError(f"Порт CDP {port} уже занят профилем #{dup['id']}")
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
        if sets:
            sets.append("updated_at = CURRENT_TIMESTAMP")
            vals.append(profile_id)
            self.db.execute(f"UPDATE browser_profiles SET {', '.join(sets)} WHERE id = ?", vals)
        return self.get_profile(profile_id)

    def record_exit(self, profile_id: int, exit_ip: str, exit_country: str, exit_tz: str) -> None:
        self.db.execute(
            "UPDATE browser_profiles SET last_exit_ip = ?, last_exit_country = ?, last_exit_tz = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (exit_ip or "", exit_country or "", exit_tz or "", profile_id),
        )

    def record_warmup(self, profile_id: int) -> None:
        self.db.execute("UPDATE browser_profiles SET warmed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (profile_id,))

    def delete_profile(self, profile_id: int) -> None:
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
        return self.get_publish_job(job_id), newly_human


# --------------------------------------------------------------------------- #
# HTTP-клиент к хост-демону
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
    from pathlib import Path
    from urllib.parse import quote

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
        raise RuntimeError(f"Не удалось передать видео на хост: {r.text}")
    return str(r.json()["path"])
