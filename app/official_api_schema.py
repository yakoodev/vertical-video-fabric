"""Схема официальных API площадок (YouTube Data API, TikTok «во входящие») — колонки аккаунта и ожидающие входы.

Отдельно от ``app/official_api.py``: ``app/db.py`` зовёт ``ensure_schema`` при старте, а тяжёлых импортов
здесь нет. Поля аккаунта:

* ``publish_method`` — чем публиковать: ``''``/``cookies`` — как раньше (cookie: youtubei.js, TiktokAutoUploader),
  ``api`` — YouTube Data API, ``inbox`` — TikTok «во входящие»;
* ``oauth_secret`` — зашифрованный JSON токенов (refresh/access), наружу не отдаётся никогда;
* ``oauth_remote_id`` / ``oauth_remote_name`` — канал YouTube (UC…, имя) или ``open_id``/ник TikTok;
* ``oauth_state`` — ``''`` (не подключено) / ``ok`` / ``revoked`` (токен отозван — переподключить) / ``error``;
  ``oauth_alerted`` — о каком состоянии уже написали в Telegram (одно сообщение на случай);
* ``ai_label`` — YouTube: помечать ролики как созданные/изменённые ИИ (``status.containsSyntheticMedia``).
"""

from __future__ import annotations

import sqlite3

ACCOUNT_COLUMNS = (
    ("publish_method", "TEXT NOT NULL DEFAULT ''"),
    ("oauth_secret", "TEXT NOT NULL DEFAULT ''"),
    ("oauth_remote_id", "TEXT NOT NULL DEFAULT ''"),
    ("oauth_remote_name", "TEXT NOT NULL DEFAULT ''"),
    ("oauth_scope", "TEXT NOT NULL DEFAULT ''"),
    ("oauth_state", "TEXT NOT NULL DEFAULT ''"),
    ("oauth_reason", "TEXT NOT NULL DEFAULT ''"),
    ("oauth_checked_at", "TEXT"),
    ("oauth_connected_at", "TEXT"),
    ("oauth_alerted", "TEXT NOT NULL DEFAULT ''"),
    ("ai_label", "INTEGER NOT NULL DEFAULT 0"),
)

# Что из этого можно показывать (список аккаунтов, AccountRead). oauth_secret и oauth_alerted — нет.
PUBLIC_COLUMNS = ("publish_method", "oauth_remote_id", "oauth_remote_name", "oauth_scope", "oauth_state",
                  "oauth_reason", "oauth_checked_at", "oauth_connected_at", "ai_label")


def ensure_schema(conn: sqlite3.Connection) -> None:
    columns = {row[1] for row in conn.execute("PRAGMA table_info(accounts)")}
    for name, definition in ACCOUNT_COLUMNS:
        if name not in columns:
            conn.execute(f"ALTER TABLE accounts ADD COLUMN {name} {definition}")
    # Вход через площадку начат: state (хранится хэш) → аккаунт, адрес возврата, PKCE-verifier (зашифрован).
    # Одноразовый и живёт OAUTH_STATE_TTL (app/official_api.py).
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS oauth_pending (
            state_hash TEXT PRIMARY KEY,
            platform TEXT NOT NULL,
            account_id INTEGER NOT NULL,
            redirect_uri TEXT NOT NULL,
            secret TEXT NOT NULL DEFAULT '',
            use_method INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def public_view(data: dict) -> dict:
    """Строка аккаунта для ответа: токены убрать, добавить ``oauth_connected``. Меняет и возвращает ``data``."""
    secret = data.pop("oauth_secret", None)
    data.pop("oauth_alerted", None)
    if "oauth_state" in data or secret is not None:
        data["oauth_connected"] = bool(secret) and (data.get("oauth_state") or "") != "revoked"
    if "ai_label" in data:
        data["ai_label"] = bool(data["ai_label"])
    return data
