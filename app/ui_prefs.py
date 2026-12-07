"""Настройки рабочего пространства (и флаг нового интерфейса FABRIC 2.0) ``ui_v2``.

Для администратора (токен владельца) хранятся в ``app_settings``.
Для пользователей с личным кабинетом — индивидуально в ``users.ui_prefs_json`` (и ``ui_v2=True`` по умолчанию).
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any

from app.users import UserStore, scoped_user_id

FLAG_KEY = "ui_v2"
PREFS_KEY = "workspace_prefs"
PREFS_AT_KEY = "workspace_prefs_at"
MAX_PREFS_BYTES = 64 * 1024


def _default_flag() -> bool:
    return os.getenv("UI_V2_DEFAULT", "0").strip().lower() in ("1", "true", "yes", "on")


def status(store: Any) -> dict:
    uid = scoped_user_id()
    if uid is not None:
        prefs, updated_at = UserStore(store).get_ui_prefs(uid)
        flag = prefs.get("_ui_v2")
        clean_prefs = {k: v for k, v in prefs.items() if k != "_ui_v2"}
        return {
            "ui_v2": True if flag is None else bool(flag),
            "prefs": clean_prefs,
            "updated_at": updated_at,
        }
    flag = store.get_app_setting_value(FLAG_KEY, None)
    prefs = store.get_app_setting_value(PREFS_KEY, None)
    return {
        "ui_v2": _default_flag() if flag is None else bool(flag),
        "prefs": prefs if isinstance(prefs, dict) else {},
        "updated_at": store.get_app_setting_value(PREFS_AT_KEY, None),
    }


def set_flag(store: Any, value: bool) -> dict:
    uid = scoped_user_id()
    if uid is not None:
        us = UserStore(store)
        prefs, _ = us.get_ui_prefs(uid)
        prefs = {**prefs, "_ui_v2": bool(value)}
        us.save_ui_prefs(uid, prefs)
        return status(store)
    store.set_app_setting(FLAG_KEY, bool(value))
    return status(store)


def save_prefs(store: Any, prefs: Any) -> dict:
    if not isinstance(prefs, dict):
        raise ValueError("настройки рабочего пространства: нужен JSON-объект")
    raw = json.dumps(prefs, ensure_ascii=False)
    if len(raw.encode("utf-8")) > MAX_PREFS_BYTES:
        raise ValueError(f"настройки слишком большие: максимум {MAX_PREFS_BYTES // 1024} КБ")
    parsed = json.loads(raw)
    uid = scoped_user_id()
    if uid is not None:
        us = UserStore(store)
        existing, _ = us.get_ui_prefs(uid)
        if "_ui_v2" in existing and "_ui_v2" not in parsed:
            parsed["_ui_v2"] = existing["_ui_v2"]
        us.save_ui_prefs(uid, parsed)
        return status(store)
    store.set_app_setting(PREFS_KEY, parsed)
    store.set_app_setting(PREFS_AT_KEY, datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return status(store)
