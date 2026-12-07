"""Многопользовательская ролевая система (RBAC), изоляция кабинетов и лимиты.

* Роли: ``admin`` (полный доступ ко всем данным и управлению пользователями),
  ``editor`` (расширенные лимиты, свои и выданные проекты),
  ``user`` (изолированный кабинет: только свои проекты, видео, клипы, лента, аккаунты, профили).
* Обратная совместимость: прежний токен владельца (``api_token.txt``, Bearer или cookie)
  всегда распознаётся как ``admin`` (``id=0``, ``is_owner_token=True``), поэтому MCP, скрипты,
  фоновые работники и существующие тесты продолжают работать без изменений.
* Контекст запроса хранится в ``contextvars.ContextVar`` (``current_user``) и очищается
  после каждого HTTP/WebSocket-запроса.
"""

from __future__ import annotations

import base64
import contextvars
import hashlib
import hmac
import json
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

ROLES = ("admin", "editor", "user")
ROLE_LABELS = {
    "admin": "Администратор",
    "editor": "Монтажёр",
    "user": "Пользователь",
}

DEFAULT_LIMITS_BY_ROLE: dict[str, dict[str, int]] = {
    "admin": {},
    "editor": {
        "max_projects": 20,
        "max_uploads_per_day": 100,
        "max_renders_per_day": 150,
        "max_publishes_per_day": 60,
        "max_ai_rub_month": 3000,
    },
    "user": {
        "max_projects": 5,
        "max_uploads_per_day": 20,
        "max_renders_per_day": 30,
        "max_publishes_per_day": 15,
        "max_ai_rub_month": 500,
    },
}

LIMIT_KEYS = (
    "max_projects",
    "max_uploads_per_day",
    "max_renders_per_day",
    "max_publishes_per_day",
    "max_ai_rub_month",
)

USERNAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,47}$")
PBKDF2_ITERS = 210_000
SESSION_TTL_DAYS = 30
USER_TOKEN_PREFIX = "u."

OWNED_TABLES = ("projects", "sources", "accounts", "jobs", "feed_works", "browser_profiles")

SCHEMA_SQL = [
    """
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE COLLATE NOCASE,
        display_name TEXT NOT NULL DEFAULT '',
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'user',
        is_active INTEGER NOT NULL DEFAULT 1,
        limits_json TEXT NOT NULL DEFAULT '{}',
        allowed_modules_json TEXT NOT NULL DEFAULT 'null',
        ui_prefs_json TEXT NOT NULL DEFAULT '{}',
        notes TEXT NOT NULL DEFAULT '',
        last_login_at TEXT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS user_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        token_hash TEXT NOT NULL UNIQUE,
        expires_at TEXT NOT NULL,
        user_agent TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_user_sessions_user ON user_sessions(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_user_sessions_expires ON user_sessions(expires_at)",
    """
    CREATE TABLE IF NOT EXISTS user_project_access (
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        access_level TEXT NOT NULL DEFAULT 'editor',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, project_id)
    )
    """,
]


class AdminRequired(PermissionError):
    """Действие доступно только администратору."""


class LimitExceeded(PermissionError):
    """Пользователь достиг заданного администратором лимита."""

    def __init__(self, limit_key: str, message: str) -> None:
        self.limit_key = limit_key
        super().__init__(message)


@dataclass(frozen=True)
class UserContext:
    id: int
    username: str
    display_name: str
    role: str
    is_owner_token: bool = False
    is_active: bool = True
    limits: dict[str, int] = field(default_factory=dict)
    allowed_modules: list[str] | None = None

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def is_scoped(self) -> bool:
        return not self.is_admin and self.id > 0

    def to_public(self, usage: dict[str, Any] | None = None) -> dict[str, Any]:
        return {
            "id": self.id,
            "username": self.username,
            "display_name": self.display_name or self.username,
            "role": self.role,
            "role_label": ROLE_LABELS.get(self.role, self.role),
            "is_admin": self.is_admin,
            "is_owner_token": self.is_owner_token,
            "is_active": self.is_active,
            "limits": dict(self.limits),
            "allowed_modules": list(self.allowed_modules) if self.allowed_modules is not None else None,
            "usage": usage or {},
        }


_current_user_var: contextvars.ContextVar[UserContext | None] = contextvars.ContextVar(
    "vvf_current_user", default=None
)


def owner_context() -> UserContext:
    return UserContext(
        id=0,
        username="owner",
        display_name="Владелец",
        role="admin",
        is_owner_token=True,
        is_active=True,
        limits={},
        allowed_modules=None,
    )


def current_user() -> UserContext | None:
    return _current_user_var.get()


def set_current_user(ctx: UserContext | None) -> contextvars.Token[UserContext | None]:
    return _current_user_var.set(ctx)


def reset_current_user(token: contextvars.Token[UserContext | None]) -> None:
    _current_user_var.reset(token)


def scoped_user_id() -> int | None:
    """ID текущего не-админ пользователя для фильтрации данных, или None (админ / фоновый воркер)."""
    ctx = _current_user_var.get()
    if ctx is not None and ctx.is_scoped:
        return ctx.id
    return None


def require_admin() -> UserContext:
    ctx = _current_user_var.get()
    if ctx is None:
        return owner_context()
    if not ctx.is_admin:
        raise AdminRequired("Доступно только администратору")
    return ctx


def allowed_modules_for_current_user() -> set[str] | None:
    """None = без ограничений (админ или разрешены все модули), иначе множество разрешённых ID модулей."""
    ctx = _current_user_var.get()
    if ctx is None or not ctx.is_scoped or ctx.allowed_modules is None:
        return None
    return set(ctx.allowed_modules)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _utc_str(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def hash_password(password: str) -> str:
    pw = str(password or "")
    if len(pw) < 4:
        raise ValueError("Пароль должен быть не короче 4 символов")
    if len(pw) > 200:
        raise ValueError("Пароль слишком длинный")
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, PBKDF2_ITERS)
    return "pbkdf2_sha256$%d$%s$%s" % (
        PBKDF2_ITERS,
        base64.urlsafe_b64encode(salt).decode("ascii"),
        base64.urlsafe_b64encode(dk).decode("ascii"),
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iters_s, salt_b64, dk_b64 = str(stored or "").split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iters = int(iters_s)
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(dk_b64.encode("ascii"))
        actual = hashlib.pbkdf2_hmac("sha256", str(password or "").encode("utf-8"), salt, iters)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _token_hash(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _normalize_limits(raw: Any, role: str) -> dict[str, int]:
    if raw is None:
        return dict(DEFAULT_LIMITS_BY_ROLE.get(role, {}))
    if not isinstance(raw, dict):
        raise ValueError("limits должен быть объектом")
    out: dict[str, int] = {}
    for key in LIMIT_KEYS:
        if key not in raw or raw[key] in (None, ""):
            continue
        val = int(raw[key])
        if val < 0:
            raise ValueError(f"{key}: не может быть отрицательным")
        if val > 0:
            out[key] = val
    return out


def _normalize_allowed_modules(raw: Any) -> list[str] | None:
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise ValueError("allowed_modules должен быть списком или null")
    cleaned: list[str] = []
    for item in raw:
        s = str(item or "").strip()
        if s and s not in cleaned:
            cleaned.append(s)
    return cleaned


def _parse_json(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    try:
        val = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return default
    return val


def ensure_users_schema(conn: Any) -> None:
    """Создаёт таблицы пользователей/сессий/доступа и добавляет owner_user_id к основным таблицам."""
    for sql in SCHEMA_SQL:
        conn.execute(sql)
    existing_tables = {
        str(r[0])
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    }
    for table in OWNED_TABLES:
        if table not in existing_tables:
            continue
        cols = {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if "owner_user_id" not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN owner_user_id INTEGER NULL")


def _get_db(store_or_db: Any) -> Any:
    return store_or_db.db if hasattr(store_or_db, "db") else store_or_db


def accessible_project_ids(store: Any, user_id: int) -> list[int]:
    db = _get_db(store)
    rows = db.query_all(
        """
        SELECT id FROM projects WHERE owner_user_id = ?
        UNION
        SELECT project_id AS id FROM user_project_access WHERE user_id = ?
        """,
        (int(user_id), int(user_id)),
    )
    return [int(r["id"]) for r in rows]


def user_can_access_project(store: Any, project_id: int, user_id: int | None = None) -> bool:
    uid = scoped_user_id() if user_id is None else user_id
    if uid is None:
        return True
    db = _get_db(store)
    row = db.query_one(
        """
        SELECT 1 FROM projects WHERE id = ? AND owner_user_id = ?
        UNION
        SELECT 1 FROM user_project_access WHERE project_id = ? AND user_id = ?
        LIMIT 1
        """,
        (int(project_id), int(uid), int(project_id), int(uid)),
    )
    return row is not None


def check_limit(store: Any, kind: str) -> None:
    """Проверяет дневной/общий лимит текущего пользователя. Для админа и фоновых задач — без ограничений."""
    ctx = current_user()
    if ctx is None or not ctx.is_scoped:
        return
    limits = ctx.limits or {}
    db = _get_db(store)
    today_prefix = _utc_now().strftime("%Y-%m-%d") + "%"

    if kind == "projects":
        cap = int(limits.get("max_projects") or 0)
        if cap > 0:
            row = db.query_one("SELECT COUNT(*) AS n FROM projects WHERE owner_user_id = ?", (ctx.id,))
            used = int(row["n"]) if row else 0
            if used >= cap:
                raise LimitExceeded(
                    "max_projects",
                    f"Достигнут лимит проектов ({used}/{cap}). Обратитесь к администратору для увеличения лимита.",
                )
    elif kind == "uploads_day":
        cap = int(limits.get("max_uploads_per_day") or 0)
        if cap > 0:
            row = db.query_one(
                "SELECT COUNT(*) AS n FROM sources WHERE owner_user_id = ? AND created_at LIKE ?",
                (ctx.id, today_prefix),
            )
            used = int(row["n"]) if row else 0
            if used >= cap:
                raise LimitExceeded(
                    "max_uploads_per_day",
                    f"Достигнут дневной лимит загрузок видео ({used}/{cap}). Попробуйте завтра или попросите администратора увеличить лимит.",
                )
    elif kind == "renders_day":
        cap = int(limits.get("max_renders_per_day") or 0)
        if cap > 0:
            row = db.query_one(
                """
                SELECT COUNT(*) AS n FROM clips c
                JOIN clip_plans cp ON cp.id = c.clip_plan_id
                JOIN sources s ON s.id = cp.source_id
                WHERE s.owner_user_id = ? AND c.created_at LIKE ?
                """,
                (ctx.id, today_prefix),
            )
            used = int(row["n"]) if row else 0
            if used >= cap:
                raise LimitExceeded(
                    "max_renders_per_day",
                    f"Достигнут дневной лимит рендеров ({used}/{cap}).",
                )
    elif kind == "publishes_day":
        cap = int(limits.get("max_publishes_per_day") or 0)
        if cap > 0:
            row = db.query_one(
                "SELECT COUNT(*) AS n FROM jobs WHERE owner_user_id = ? AND created_at LIKE ?",
                (ctx.id, today_prefix),
            )
            used = int(row["n"]) if row else 0
            if used >= cap:
                raise LimitExceeded(
                    "max_publishes_per_day",
                    f"Достигнут дневной лимит публикаций ({used}/{cap}).",
                )


class UserStore:
    def __init__(self, store_or_db: Any) -> None:
        self.db = _get_db(store_or_db)
        with self.db.transaction() as conn:
            ensure_users_schema(conn)

    def _row_to_context(self, row: Any) -> UserContext:
        limits_raw = _parse_json(row["limits_json"], {})
        limits = {k: int(v) for k, v in limits_raw.items() if isinstance(v, (int, float)) and int(v) > 0} if isinstance(limits_raw, dict) else {}
        mods_raw = _parse_json(row["allowed_modules_json"], None)
        mods = [str(m) for m in mods_raw] if isinstance(mods_raw, list) else None
        return UserContext(
            id=int(row["id"]),
            username=str(row["username"]),
            display_name=str(row["display_name"] or row["username"]),
            role=str(row["role"] or "user"),
            is_owner_token=False,
            is_active=bool(row["is_active"]),
            limits=limits,
            allowed_modules=mods,
        )

    def _public_user(self, row: Any, *, with_usage: bool = True) -> dict[str, Any]:
        ctx = self._row_to_context(row)
        data = ctx.to_public(self.get_user_usage(ctx.id) if with_usage else None)
        data["notes"] = str(row["notes"] or "")
        data["last_login_at"] = row["last_login_at"]
        data["created_at"] = row["created_at"]
        data["updated_at"] = row["updated_at"]
        data["project_ids"] = [
            int(r["project_id"])
            for r in self.db.query_all("SELECT project_id FROM user_project_access WHERE user_id = ? ORDER BY project_id", (ctx.id,))
        ]
        return data

    def get_user_usage(self, user_id: int) -> dict[str, int]:
        uid = int(user_id)
        today_prefix = _utc_now().strftime("%Y-%m-%d") + "%"
        def _c(sql: str, params: tuple) -> int:
            try:
                r = self.db.query_one(sql, params)
                return int(r["n"]) if r else 0
            except Exception:
                return 0
        return {
            "projects": _c("SELECT COUNT(*) AS n FROM projects WHERE owner_user_id = ?", (uid,)),
            "sources": _c("SELECT COUNT(*) AS n FROM sources WHERE owner_user_id = ?", (uid,)),
            "accounts": _c("SELECT COUNT(*) AS n FROM accounts WHERE owner_user_id = ? AND deleted_at IS NULL", (uid,)),
            "uploads_today": _c("SELECT COUNT(*) AS n FROM sources WHERE owner_user_id = ? AND created_at LIKE ?", (uid, today_prefix)),
            "renders_today": _c(
                "SELECT COUNT(*) AS n FROM clips c JOIN clip_plans cp ON cp.id = c.clip_plan_id "
                "JOIN sources s ON s.id = cp.source_id WHERE s.owner_user_id = ? AND c.created_at LIKE ?",
                (uid, today_prefix),
            ),
            "publishes_today": _c("SELECT COUNT(*) AS n FROM jobs WHERE owner_user_id = ? AND created_at LIKE ?", (uid, today_prefix)),
        }

    def list_users(self) -> list[dict[str, Any]]:
        rows = self.db.query_all("SELECT * FROM users ORDER BY id ASC")
        return [self._public_user(r) for r in rows]

    def get_user(self, user_id: int) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM users WHERE id = ?", (int(user_id),))
        if not row:
            raise KeyError(f"Пользователь #{user_id} не найден")
        return self._public_user(row)

    def get_user_by_username(self, username: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM users WHERE username = ? COLLATE NOCASE", (str(username or "").strip(),))
        return self._public_user(row) if row else None

    def create_user(
        self,
        *,
        username: str,
        password: str,
        display_name: str = "",
        role: str = "user",
        limits: dict[str, Any] | None = None,
        allowed_modules: list[str] | None = None,
        project_ids: list[int] | None = None,
        notes: str = "",
        is_active: bool = True,
    ) -> dict[str, Any]:
        uname = str(username or "").strip()
        if not USERNAME_RE.match(uname):
            raise ValueError("Логин: от 2 до 48 символов (латиница, цифры, ., _, -)")
        role_clean = str(role or "user").strip().lower()
        if role_clean not in ROLES:
            raise ValueError(f"Роль: одно из {', '.join(ROLES)}")
        existing = self.db.query_one("SELECT id FROM users WHERE username = ? COLLATE NOCASE", (uname,))
        if existing:
            raise ValueError(f"Пользователь «{uname}» уже существует")
        pw_hash = hash_password(password)
        norm_limits = _normalize_limits(limits, role_clean)
        norm_mods = _normalize_allowed_modules(allowed_modules)
        disp = " ".join(str(display_name or "").split())[:80] or uname
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO users
                    (username, display_name, password_hash, role, is_active, limits_json, allowed_modules_json, ui_prefs_json, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, '{}', ?)
                """,
                (
                    uname,
                    disp,
                    pw_hash,
                    role_clean,
                    int(bool(is_active)),
                    json.dumps(norm_limits, ensure_ascii=False),
                    json.dumps(norm_mods, ensure_ascii=False),
                    str(notes or "").strip()[:500],
                ),
            )
            uid = int(cur.lastrowid)
            if project_ids:
                for pid in project_ids:
                    conn.execute(
                        "INSERT OR IGNORE INTO user_project_access (user_id, project_id, access_level) VALUES (?, ?, 'editor')",
                        (uid, int(pid)),
                    )
        return self.get_user(uid)

    def update_user(
        self,
        user_id: int,
        *,
        display_name: str | None = None,
        role: str | None = None,
        is_active: bool | None = None,
        limits: dict[str, Any] | None = None,
        allowed_modules: Any = ...,
        project_ids: list[int] | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM users WHERE id = ?", (int(user_id),))
        if not row:
            raise KeyError(f"Пользователь #{user_id} не найден")
        updates: dict[str, Any] = {}
        new_role = str(row["role"])
        if role is not None:
            role_clean = str(role).strip().lower()
            if role_clean not in ROLES:
                raise ValueError(f"Роль: одно из {', '.join(ROLES)}")
            updates["role"] = role_clean
            new_role = role_clean
        if display_name is not None:
            disp = " ".join(str(display_name).split())[:80]
            updates["display_name"] = disp or str(row["username"])
        if is_active is not None:
            updates["is_active"] = int(bool(is_active))
        if limits is not None:
            updates["limits_json"] = json.dumps(_normalize_limits(limits, new_role), ensure_ascii=False)
        if allowed_modules is not ...:
            updates["allowed_modules_json"] = json.dumps(_normalize_allowed_modules(allowed_modules), ensure_ascii=False)
        if notes is not None:
            updates["notes"] = str(notes).strip()[:500]
        with self.db.transaction() as conn:
            if updates:
                sets = ", ".join(f"{k} = ?" for k in updates)
                conn.execute(
                    f"UPDATE users SET {sets}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (*updates.values(), int(user_id)),
                )
            if is_active is False:
                conn.execute("DELETE FROM user_sessions WHERE user_id = ?", (int(user_id),))
            if project_ids is not None:
                conn.execute("DELETE FROM user_project_access WHERE user_id = ?", (int(user_id),))
                for pid in project_ids:
                    conn.execute(
                        "INSERT OR IGNORE INTO user_project_access (user_id, project_id, access_level) VALUES (?, ?, 'editor')",
                        (int(user_id), int(pid)),
                    )
        return self.get_user(int(user_id))

    def set_password(self, user_id: int, new_password: str, *, revoke_sessions: bool = True) -> dict[str, Any]:
        row = self.db.query_one("SELECT id FROM users WHERE id = ?", (int(user_id),))
        if not row:
            raise KeyError(f"Пользователь #{user_id} не найден")
        pw_hash = hash_password(new_password)
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE users SET password_hash = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (pw_hash, int(user_id)),
            )
            if revoke_sessions:
                conn.execute("DELETE FROM user_sessions WHERE user_id = ?", (int(user_id),))
        return self.get_user(int(user_id))

    def delete_user(self, user_id: int) -> dict[str, Any]:
        row = self.db.query_one("SELECT id, username FROM users WHERE id = ?", (int(user_id),))
        if not row:
            raise KeyError(f"Пользователь #{user_id} не найден")
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM user_sessions WHERE user_id = ?", (int(user_id),))
            conn.execute("DELETE FROM user_project_access WHERE user_id = ?", (int(user_id),))
            conn.execute("DELETE FROM users WHERE id = ?", (int(user_id),))
        return {"deleted": True, "id": int(user_id), "username": str(row["username"])}

    def authenticate(self, username: str, password: str) -> UserContext | None:
        uname = str(username or "").strip()
        if not uname or not password:
            return None
        row = self.db.query_one("SELECT * FROM users WHERE username = ? COLLATE NOCASE", (uname,))
        if not row or not bool(row["is_active"]):
            return None
        if not verify_password(password, str(row["password_hash"])):
            return None
        self.db.execute(
            "UPDATE users SET last_login_at = CURRENT_TIMESTAMP WHERE id = ?",
            (int(row["id"]),),
        )
        return self._row_to_context(row)

    def create_session(self, user_id: int, user_agent: str = "") -> str:
        raw = secrets.token_urlsafe(32)
        th = _token_hash(raw)
        expires = _utc_str(_utc_now() + timedelta(days=SESSION_TTL_DAYS))
        self.db.execute(
            "INSERT INTO user_sessions (user_id, token_hash, expires_at, user_agent) VALUES (?, ?, ?, ?)",
            (int(user_id), th, expires, str(user_agent or "")[:240]),
        )
        return f"{USER_TOKEN_PREFIX}{raw}"

    def resolve_session(self, raw_cookie_or_token: str | None) -> UserContext | None:
        tok = str(raw_cookie_or_token or "").strip()
        if not tok.startswith(USER_TOKEN_PREFIX):
            return None
        raw = tok[len(USER_TOKEN_PREFIX):]
        if len(raw) < 16:
            return None
        th = _token_hash(raw)
        row = self.db.query_one(
            """
            SELECT u.*, s.expires_at, s.id AS session_id
            FROM user_sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ?
            """,
            (th,),
        )
        if not row:
            return None
        if not bool(row["is_active"]):
            return None
        if str(row["expires_at"]) < _utc_str(_utc_now()):
            try:
                self.db.execute("DELETE FROM user_sessions WHERE id = ?", (int(row["session_id"]),))
            except Exception:
                pass
            return None
        return self._row_to_context(row)

    def delete_session(self, raw_cookie_or_token: str | None) -> None:
        tok = str(raw_cookie_or_token or "").strip()
        if not tok.startswith(USER_TOKEN_PREFIX):
            return
        raw = tok[len(USER_TOKEN_PREFIX):]
        if not raw:
            return
        self.db.execute("DELETE FROM user_sessions WHERE token_hash = ?", (_token_hash(raw),))

    def get_ui_prefs(self, user_id: int) -> tuple[dict[str, Any], str | None]:
        row = self.db.query_one("SELECT ui_prefs_json, updated_at FROM users WHERE id = ?", (int(user_id),))
        if not row:
            return {}, None
        val = _parse_json(row["ui_prefs_json"], {})
        return (val if isinstance(val, dict) else {}), row["updated_at"]

    def save_ui_prefs(self, user_id: int, prefs: dict[str, Any]) -> None:
        self.db.execute(
            "UPDATE users SET ui_prefs_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (json.dumps(prefs, ensure_ascii=False), int(user_id)),
        )
