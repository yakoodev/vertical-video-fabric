"""Голосовой монтаж: таблицы и настройки (спека docs/specs/voice-editing.md).

* ``voice_edit_commands`` — команда = одна транзакция правок. Статусы: ``pending`` (ждёт мозга; у «Claude по подписке»
  — пока Claude Code не заберёт по MCP), ``taken`` (забрал Claude Code), ``running`` (работает Gemini / Claude API),
  ``done`` / ``failed``, ``undone`` (отменена целиком). ``before_json`` — клип до первой правки команды (по клипам),
  этим состоянием отмена и возвращает клип; ``steps_json`` — журнал для панели монтажки.
* ``clip_timeline_markers`` — общие метки клипа: ставят и юзер, и агент (``author``). Метки агента помнят команду:
  отмена команды убирает и их.
* ``voice_edit_confirmations`` — опасное (удалить клип, рендер, публикация) из команды: ждёт кнопки в монтажке.

Настройки (``app_settings``): ``voice_edit`` — распознавание, «мозг», ответ голосом; ``editor_hotkeys`` — клавиши
монтажки; ключ Claude API — отдельно и зашифрованно (``voice_edit_claude_key``).
"""

from __future__ import annotations

import json
from typing import Any

SCHEMA_SQL = (
    """
    CREATE TABLE IF NOT EXISTS voice_edit_commands (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        clip_plan_id INTEGER NOT NULL,
        text TEXT NOT NULL DEFAULT '',
        context_json TEXT NOT NULL DEFAULT '{}',
        brain TEXT NOT NULL DEFAULT 'gemini',
        asr TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending',
        reply TEXT NOT NULL DEFAULT '',
        error TEXT NOT NULL DEFAULT '',
        steps_json TEXT NOT NULL DEFAULT '[]',
        before_json TEXT NOT NULL DEFAULT '{}',
        taken_by TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_voice_edit_clip ON voice_edit_commands(clip_plan_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_voice_edit_status ON voice_edit_commands(status, id)",
    """
    CREATE TABLE IF NOT EXISTS clip_timeline_markers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        clip_plan_id INTEGER NOT NULL,
        t REAL NOT NULL,
        label TEXT NOT NULL DEFAULT '',
        author TEXT NOT NULL DEFAULT 'user',
        command_id INTEGER,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_clip_markers ON clip_timeline_markers(clip_plan_id, t)",
    """
    CREATE TABLE IF NOT EXISTS voice_edit_confirmations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        command_id INTEGER NOT NULL,
        clip_plan_id INTEGER NOT NULL,
        tool TEXT NOT NULL,
        args_json TEXT NOT NULL DEFAULT '{}',
        label TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending',
        result_json TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
)

STATUSES = ("pending", "taken", "running", "done", "failed", "undone")
ACTIVE = ("pending", "taken", "running")
AUTHORS = ("user", "agent")

ASR_PROVIDERS = ("whisper", "gemini", "browser")
BRAINS = ("gemini", "claude_api", "claude_sub")
REPLY_VOICES = ("off", "local", "gemini", "elevenlabs")
SETTINGS_KEY = "voice_edit"
HOTKEYS_KEY = "editor_hotkeys"
CLAUDE_KEY = "voice_edit_claude_key"
THINKING = ("low", "minimal", "medium", "high", "default")
# Модели Gemini на выбор в настройках (сервис их уже зовёт): замер 29.11 — flash-lite с thinking low ~5 с на команду,
# 3.8-flash без ограничения мысли — 15–56 с.
GEMINI_MODELS = ("gemini-3.1-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash", "gemini-4-neon")
# gemini_model пусто — settings.gemini_voice_model (быстрая модель, замер 29.11); gemini_thinking — уровень мысли Gemini.
DEFAULT_SETTINGS = {"asr": "whisper", "brain": "gemini", "reply_voice": "off", "claude_model": "claude-opus-5-5",
                    "gemini_model": "", "gemini_thinking": "low"}
# Клавиши монтажки: по коду клавиши (KeyboardEvent.code) — не зависят от раскладки. Голос — держать и говорить.
DEFAULT_HOTKEYS = {"voice_ptt": "Backquote"}
HOTKEY_ACTIONS = {"voice_ptt": "Голосовой монтаж: держать и говорить"}
MAX_TEXT = 2000


def ensure_schema(conn: Any) -> None:
    for sql in SCHEMA_SQL:
        conn.execute(sql)


def _loads(raw: Any, default: Any) -> Any:
    try:
        value = json.loads(raw or "")
    except (TypeError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


# ---- настройки -------------------------------------------------------------------------------------------


def get_settings(store: Any) -> dict:
    raw = store.get_app_setting_value(SETTINGS_KEY, {}) or {}
    out = {**DEFAULT_SETTINGS, **{k: v for k, v in raw.items() if k in DEFAULT_SETTINGS}}
    if out["asr"] not in ASR_PROVIDERS:
        out["asr"] = DEFAULT_SETTINGS["asr"]
    if out["brain"] not in BRAINS:
        out["brain"] = DEFAULT_SETTINGS["brain"]
    if out["reply_voice"] not in REPLY_VOICES:
        out["reply_voice"] = "off"
    if out["gemini_thinking"] not in THINKING:
        out["gemini_thinking"] = DEFAULT_SETTINGS["gemini_thinking"]
    out["claude_key_set"] = bool(claude_key(store))
    from app.settings import settings

    out["gemini_model_default"] = settings.gemini_voice_model
    out["gemini_models"] = list(dict.fromkeys([settings.gemini_voice_model, *GEMINI_MODELS]))
    return out


def save_settings(store: Any, patch: dict) -> dict:
    current = {k: v for k, v in get_settings(store).items() if k in DEFAULT_SETTINGS}
    for key, allowed in (("asr", ASR_PROVIDERS), ("brain", BRAINS), ("reply_voice", REPLY_VOICES),
                         ("gemini_thinking", THINKING)):
        if key in patch:
            value = str(patch[key] or "").strip()
            if value not in allowed:
                raise ValueError(f"{key}: одно из {', '.join(allowed)}")
            current[key] = value
    for key in ("claude_model", "gemini_model"):
        if key in patch:
            current[key] = str(patch[key] or "").strip()[:120]
    store.set_app_setting(SETTINGS_KEY, current)
    if "claude_key" in patch:
        key = str(patch.get("claude_key") or "").strip()
        store.set_app_setting(CLAUDE_KEY, key, encrypted=True)
    return get_settings(store)


def claude_key(store: Any) -> str:
    try:
        return str(store.get_app_setting_value(CLAUDE_KEY, "", include_secret=True) or "")
    except Exception:  # noqa: BLE001 - нет ключа шифрования или битая строка — ключа нет
        return ""


def get_hotkeys(store: Any) -> dict:
    raw = store.get_app_setting_value(HOTKEYS_KEY, {}) or {}
    keys = {**DEFAULT_HOTKEYS, **{k: str(v) for k, v in raw.items() if k in DEFAULT_HOTKEYS and v}}
    return {"keys": keys, "defaults": dict(DEFAULT_HOTKEYS), "actions": dict(HOTKEY_ACTIONS)}


def save_hotkeys(store: Any, keys: dict) -> dict:
    current = get_hotkeys(store)["keys"]
    for action, code in (keys or {}).items():
        if action not in DEFAULT_HOTKEYS:
            raise ValueError(f"нет действия {action}")
        code = str(code or "").strip()
        if not code or len(code) > 40 or not code.replace("_", "").isalnum():
            raise ValueError(f"{action}: нужен код клавиши (KeyboardEvent.code), например Backquote")
        current[action] = code
    store.set_app_setting(HOTKEYS_KEY, current)
    return get_hotkeys(store)


# ---- команды -----------------------------------------------------------------------------------------------


def _command(row: Any) -> dict:
    data = dict(row)
    data["context"] = _loads(data.pop("context_json", ""), {})
    data["steps"] = _loads(data.pop("steps_json", ""), [])
    data["before"] = _loads(data.pop("before_json", ""), {})
    return data


def create_command(store: Any, clip_plan_id: int, text: str, context: dict, *, brain: str, asr: str = "",
                   status: str = "pending") -> dict:
    cur = store.db.execute(
        "INSERT INTO voice_edit_commands (clip_plan_id, text, context_json, brain, asr, status) VALUES (?, ?, ?, ?, ?, ?)",
        (int(clip_plan_id), str(text or "")[:MAX_TEXT], _dumps(context or {}), brain, asr, status),
    )
    return get_command(store, int(cur.lastrowid))


def get_command(store: Any, command_id: int) -> dict:
    row = store.db.query_one("SELECT * FROM voice_edit_commands WHERE id = ?", (int(command_id),))
    if not row:
        raise KeyError(f"голосовой команды #{command_id} нет")
    return _command(row)


def update_command(store: Any, command_id: int, **fields: Any) -> dict:
    cols, values = [], []
    for key, value in fields.items():
        if key in ("steps", "before", "context"):
            cols.append(f"{key}_json = ?")
            values.append(_dumps(value))
        elif key in ("text", "status", "reply", "error", "taken_by", "brain", "asr"):
            if key == "status" and value not in STATUSES:
                raise ValueError(f"статус {value}")
            cols.append(f"{key} = ?")
            values.append(str(value or "")[:8000])
        else:
            raise ValueError(f"поле {key}")
    if cols:
        store.db.execute(
            f"UPDATE voice_edit_commands SET {', '.join(cols)}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (*values, int(command_id)),
        )
    return get_command(store, command_id)


def list_commands(store: Any, clip_plan_id: int, limit: int = 30) -> list[dict]:
    rows = store.db.query_all(
        "SELECT * FROM voice_edit_commands WHERE clip_plan_id = ? ORDER BY id DESC LIMIT ?",
        (int(clip_plan_id), max(1, min(200, int(limit)))),
    )
    return [_command(r) for r in rows]


def last_done(store: Any, clip_plan_id: int) -> dict | None:
    row = store.db.query_one(
        "SELECT * FROM voice_edit_commands WHERE clip_plan_id = ? AND status = 'done' AND brain != 'service' ORDER BY id DESC LIMIT 1",
        (int(clip_plan_id),),
    )
    return _command(row) if row else None


def active_for_clip(store: Any, clip_plan_id: int, statuses: tuple[str, ...] = ("taken",)) -> dict | None:
    marks = ",".join("?" for _ in statuses)
    row = store.db.query_one(
        f"SELECT * FROM voice_edit_commands WHERE clip_plan_id = ? AND status IN ({marks}) ORDER BY id DESC LIMIT 1",
        (int(clip_plan_id), *statuses),
    )
    return _command(row) if row else None


def take_next(store: Any, taker: str, clip_plan_id: int | None = None) -> dict | None:
    """Очередь «Claude по подписке»: самая старая ``pending`` команды с этим мозгом → ``taken``. Одна команда — один
    забравший: условие на статус в UPDATE, второй забирающий получит следующую."""
    for _attempt in range(5):
        sql = "SELECT id FROM voice_edit_commands WHERE status = 'pending' AND brain = 'claude_sub'"
        params: list[Any] = []
        if clip_plan_id:
            sql += " AND clip_plan_id = ?"
            params.append(int(clip_plan_id))
        row = store.db.query_one(sql + " ORDER BY id LIMIT 1", params)
        if not row:
            return None
        cur = store.db.execute(
            "UPDATE voice_edit_commands SET status = 'taken', taken_by = ?, updated_at = CURRENT_TIMESTAMP "
            "WHERE id = ? AND status = 'pending'", (str(taker or "")[:120], int(row["id"])))
        if cur.rowcount:
            return get_command(store, int(row["id"]))
    return None


# ---- метки -------------------------------------------------------------------------------------------------


def _marker(row: Any) -> dict:
    data = dict(row)
    data["t"] = round(float(data["t"]), 3)
    return data


def list_markers(store: Any, clip_plan_id: int) -> list[dict]:
    rows = store.db.query_all("SELECT * FROM clip_timeline_markers WHERE clip_plan_id = ? ORDER BY t, id",
                              (int(clip_plan_id),))
    return [_marker(r) for r in rows]


def add_marker(store: Any, clip_plan_id: int, t: float, label: str = "", *, author: str = "user",
               command_id: int | None = None) -> dict:
    if author not in AUTHORS:
        raise ValueError("author: user или agent")
    t = float(t)
    if t < 0:
        raise ValueError("t ≥ 0")
    cur = store.db.execute(
        "INSERT INTO clip_timeline_markers (clip_plan_id, t, label, author, command_id) VALUES (?, ?, ?, ?, ?)",
        (int(clip_plan_id), round(t, 3), str(label or "")[:120], author, command_id),
    )
    return _marker(store.db.query_one("SELECT * FROM clip_timeline_markers WHERE id = ?", (int(cur.lastrowid),)))


def update_marker(store: Any, marker_id: int, *, t: float | None = None, label: str | None = None) -> dict:
    row = store.db.query_one("SELECT * FROM clip_timeline_markers WHERE id = ?", (int(marker_id),))
    if not row:
        raise KeyError(f"метки #{marker_id} нет")
    store.db.execute(
        "UPDATE clip_timeline_markers SET t = ?, label = ? WHERE id = ?",
        (round(max(0.0, float(row["t"] if t is None else t)), 3), str(row["label"] if label is None else label)[:120],
         int(marker_id)),
    )
    return _marker(store.db.query_one("SELECT * FROM clip_timeline_markers WHERE id = ?", (int(marker_id),)))


def delete_marker(store: Any, marker_id: int) -> dict:
    row = store.db.query_one("SELECT * FROM clip_timeline_markers WHERE id = ?", (int(marker_id),))
    if not row:
        raise KeyError(f"метки #{marker_id} нет")
    store.db.execute("DELETE FROM clip_timeline_markers WHERE id = ?", (int(marker_id),))
    return _marker(row)


def delete_command_markers(store: Any, command_id: int) -> int:
    cur = store.db.execute("DELETE FROM clip_timeline_markers WHERE command_id = ? AND author = 'agent'",
                           (int(command_id),))
    return int(cur.rowcount or 0)


# ---- подтверждения ---------------------------------------------------------------------------------------


def _confirmation(row: Any) -> dict:
    data = dict(row)
    data["args"] = _loads(data.pop("args_json", ""), {})
    data["result"] = _loads(data.pop("result_json", ""), {})
    return data


def add_confirmation(store: Any, command_id: int, clip_plan_id: int, tool: str, args: dict, label: str) -> dict:
    cur = store.db.execute(
        "INSERT INTO voice_edit_confirmations (command_id, clip_plan_id, tool, args_json, label) VALUES (?, ?, ?, ?, ?)",
        (int(command_id), int(clip_plan_id), tool, _dumps(args), label[:200]),
    )
    return get_confirmation(store, int(cur.lastrowid))


def get_confirmation(store: Any, confirmation_id: int) -> dict:
    row = store.db.query_one("SELECT * FROM voice_edit_confirmations WHERE id = ?", (int(confirmation_id),))
    if not row:
        raise KeyError(f"подтверждения #{confirmation_id} нет")
    return _confirmation(row)


def pending_confirmations(store: Any, clip_plan_id: int) -> list[dict]:
    rows = store.db.query_all(
        "SELECT * FROM voice_edit_confirmations WHERE clip_plan_id = ? AND status = 'pending' ORDER BY id",
        (int(clip_plan_id),))
    return [_confirmation(r) for r in rows]


def decide_confirmation_row(store: Any, confirmation_id: int, status: str, result: Any = None) -> dict:
    cur = store.db.execute(
        "UPDATE voice_edit_confirmations SET status = ?, result_json = ? WHERE id = ? AND status = 'pending'",
        (status, _dumps(result) if result is not None else "", int(confirmation_id)),
    )
    if not cur.rowcount:
        raise ValueError("уже решено")
    return get_confirmation(store, confirmation_id)
