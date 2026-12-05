"""Настройки рабочего пространства нового интерфейса (редизайн FABRIC 2.0) и флаг ``ui_v2``.

Флаг включает новый интерфейс; старый остаётся и работает, пока владелец не переключит. Сами настройки — свободный
JSON фронта (цель/пресет, скрытые разделы и вкладки, режим монтажа, акцент…): сервер их только хранит, проверяет
размер и отдаёт обратно. Фронт держит копию в localStorage и синхронизирует через ``/api/ui/prefs``.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any

FLAG_KEY = "ui_v2"
PREFS_KEY = "workspace_prefs"
PREFS_AT_KEY = "workspace_prefs_at"
MAX_PREFS_BYTES = 64 * 1024


def _default_flag() -> bool:
    return os.getenv("UI_V2_DEFAULT", "0").strip().lower() in ("1", "true", "yes", "on")


def status(store: Any) -> dict:
    flag = store.get_app_setting_value(FLAG_KEY, None)
    prefs = store.get_app_setting_value(PREFS_KEY, None)
    return {
        "ui_v2": _default_flag() if flag is None else bool(flag),
        "prefs": prefs if isinstance(prefs, dict) else {},
        "updated_at": store.get_app_setting_value(PREFS_AT_KEY, None),
    }


def set_flag(store: Any, value: bool) -> dict:
    store.set_app_setting(FLAG_KEY, bool(value))
    return status(store)


def save_prefs(store: Any, prefs: Any) -> dict:
    if not isinstance(prefs, dict):
        raise ValueError("настройки интерфейса: нужен JSON-объект")
    raw = json.dumps(prefs, ensure_ascii=False)
    if len(raw.encode("utf-8")) > MAX_PREFS_BYTES:
        raise ValueError(f"настройки интерфейса: больше {MAX_PREFS_BYTES // 1024} КБ")
    store.set_app_setting(PREFS_KEY, json.loads(raw))
    store.set_app_setting(PREFS_AT_KEY, datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return status(store)
