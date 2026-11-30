"""Сравнение вслепую в «Ленте» (app/feed.py): владелец смотрит два варианта без подписей и выбирает лучший.

Зачем (разбор motionmaxxing, docs/research/repos-2026-11-30-backlog.md, пункт 10): агент не судит свою работу сам, а
«какая версия лучше» решает взгляд владельца без подсказок — подпись «v4» или «новая» тянет выбор к себе.

Модель: ``feed_ab`` — пара вариантов ленты A и B (обычно разные версии одной работы), вопрос («где хук сильнее?»),
сторона, на которой показан A (``left_side`` — случайно при создании, чтобы новая версия не стояла всегда справа),
выбор владельца ``winner``: ``a`` / ``b`` / ``same`` (одинаково) и время решения. До решения вид сравнения не говорит,
где какая версия; после — раскрывает. Подписи вариантов сохраняются снимком: вариант удалят — итог останется.

Решает только владелец (не агент): агент сравнение заказывает (``feed_request_ab``) и читает итог.
"""

from __future__ import annotations

import secrets
from typing import Any

from app import feed as FEED
from app.projects_core import _long_text, _text

CHOICES = {"a": "A", "b": "B", "same": "одинаково"}
SCHEMA_SQL = [
    """
    CREATE TABLE IF NOT EXISTS feed_ab (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        work_id INTEGER REFERENCES feed_works(id) ON DELETE CASCADE,
        variant_a INTEGER REFERENCES feed_variants(id) ON DELETE SET NULL,
        variant_b INTEGER REFERENCES feed_variants(id) ON DELETE SET NULL,
        label_a TEXT NOT NULL DEFAULT '',
        label_b TEXT NOT NULL DEFAULT '',
        left_side TEXT NOT NULL DEFAULT 'a',
        question TEXT NOT NULL DEFAULT '',
        winner TEXT NOT NULL DEFAULT '',
        note TEXT NOT NULL DEFAULT '',
        requested_by TEXT NOT NULL DEFAULT 'owner',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        decided_at TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_feed_ab_work ON feed_ab(work_id)",
]


def ensure_ab_schema(conn) -> None:
    for sql in SCHEMA_SQL:
        conn.execute(sql)


def _row(store: Any, ab_id: int) -> dict:
    row = store.db.query_one("SELECT * FROM feed_ab WHERE id = ?", (int(ab_id),))
    if not row:
        raise KeyError(f"сравнения {ab_id} нет")
    return dict(row)


def _variant_label(store: Any, variant: dict) -> tuple[int, str]:
    version = FEED._version_row(store, int(variant["version_id"]))
    name = version["label"] or f"v{version['n']}"
    return int(version["work_id"]), f"{name} · {variant['label']}" if variant.get("label") else name


def _pick_variant(store: Any, version_id: int, like: str = "") -> dict:
    rows = [dict(r) for r in store.db.query_all(
        "SELECT * FROM feed_variants WHERE version_id = ? ORDER BY position, id", (int(version_id),))]
    if not rows:
        FEED._version_row(store, version_id)  # нет версии — KeyError
        raise ValueError(f"в версии {version_id} нет файлов")
    same = next((r for r in rows if like and r["label"] == like), None)
    return same or rows[0]


def create(store: Any, variant_a: Any = None, variant_b: Any = None, version_a: Any = None, version_b: Any = None,
           question: str = "", requested_by: str = "owner") -> dict:
    """Новое сравнение. Варианты — id вариантов ленты или версий (из версии — вариант с той же подписью, что у другой
    стороны, иначе первый). Обе стороны — разные файлы; стороны на экране — случайно."""
    if variant_a not in (None, "", 0):
        a = FEED._variant_row(store, int(variant_a))
    elif version_a not in (None, "", 0):
        a = None
    else:
        raise ValueError("нужен вариант A: variant_a или version_a")
    if variant_b not in (None, "", 0):
        b = FEED._variant_row(store, int(variant_b))
    elif version_b not in (None, "", 0):
        b = None
    else:
        raise ValueError("нужен вариант B: variant_b или version_b")
    if a is None:
        a = _pick_variant(store, int(version_a), b["label"] if b else "")
    if b is None:
        b = _pick_variant(store, int(version_b), a["label"])
    if int(a["id"]) == int(b["id"]):
        raise ValueError("сравнивают два разных файла — A и B совпадают")
    work_a, label_a = _variant_label(store, a)
    work_b, label_b = _variant_label(store, b)
    if label_a == label_b:
        label_a, label_b = f"{label_a} (#{a['id']})", f"{label_b} (#{b['id']})"
    work_id = work_a if work_a == work_b else None
    who = "agent" if str(requested_by) == "agent" else "owner"
    cur = store.db.execute(
        """INSERT INTO feed_ab (work_id, variant_a, variant_b, label_a, label_b, left_side, question, requested_by)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (work_id, int(a["id"]), int(b["id"]), label_a, label_b, secrets.choice(("a", "b")), _text(question, 200),
         who))
    if work_id:
        FEED._touch(store, work_id)
    return get(store, int(cur.lastrowid))


def _side_media(store: Any, variant_id: Any) -> dict | None:
    if variant_id is None:
        return None
    try:
        variant = FEED.get_variant(store, int(variant_id))
    except KeyError:
        return None
    return {"variant_id": variant["id"], "preview_url": variant["preview"]["url"],
            "preview_status": variant["preview"]["status"], "poster_url": variant["poster_url"],
            "file_url": variant["download_url"], "duration_sec": variant["duration_sec"],
            "orientation": variant["orientation"]}


def get(store: Any, ab_id: int, reveal: bool | None = None) -> dict:
    """Вид сравнения: левая и правая сторона; до решения — без подписей (кто A, кто B — не видно)."""
    row = _row(store, ab_id)
    decided = bool(row["winner"])
    show = decided if reveal is None else bool(reveal)
    sides = {"a": ("variant_a", "label_a"), "b": ("variant_b", "label_b")}
    order = ("a", "b") if row["left_side"] == "a" else ("b", "a")
    out: dict = {"id": int(row["id"]), "work_id": row["work_id"], "question": row["question"],
                 "status": "decided" if decided else "pending", "requested_by": row["requested_by"],
                 "created_at": row["created_at"], "decided_at": row["decided_at"], "link": f"/feed?ab={row['id']}"}
    for place, key in zip(("left", "right"), order):
        media = _side_media(store, row[sides[key][0]]) or {"variant_id": None, "missing": True}
        if show:
            media = {**media, "side": key.upper(), "label": row[sides[key][1]]}
        out[place] = media
    if decided:
        winner = row["winner"]
        out.update({
            "winner": winner, "note": row["note"],
            "winner_label": row[f"label_{winner}"] if winner in ("a", "b") else "одинаково",
            "picked": ("same" if winner == "same" else ("left" if winner == row["left_side"] else "right")),
            "result": _result_text(row),
        })
    if row["work_id"]:
        try:
            out["work_title"] = FEED._work_row(store, int(row["work_id"]))["title"]
        except KeyError:
            pass
    return out


def _result_text(row: dict) -> str:
    if row["winner"] == "same":
        return f"одинаково: {row['label_a']} = {row['label_b']}"
    win, lose = ("a", "b") if row["winner"] == "a" else ("b", "a")
    return f"лучше {row[f'label_{win}']}, чем {row[f'label_{lose}']}"


def pick(store: Any, ab_id: int, choice: str, note: str = "", by: str = "owner") -> dict:
    """Выбор владельца: ``left`` / ``right`` / ``same`` (или прямо ``a`` / ``b``). Агент не выбирает."""
    if str(by) == "agent":
        raise ValueError("сравнение вслепую решает владелец — агент только заказывает его и читает итог")
    row = _row(store, ab_id)
    key = str(choice or "").strip().lower()
    aliases = {"левый": "left", "правый": "right", "одинаково": "same", "равно": "same"}
    key = aliases.get(key, key)
    if key == "left":
        winner = row["left_side"]
    elif key == "right":
        winner = "b" if row["left_side"] == "a" else "a"
    elif key in CHOICES:
        winner = key
    else:
        raise ValueError("выбор — left, right или same")
    store.db.execute("UPDATE feed_ab SET winner = ?, note = ?, decided_at = CURRENT_TIMESTAMP WHERE id = ?",
                     (winner, _long_text(note, 1000), int(ab_id)))
    if row["work_id"]:
        FEED._touch(store, int(row["work_id"]))
    return get(store, ab_id)


def delete(store: Any, ab_id: int) -> dict:
    _row(store, ab_id)
    store.db.execute("DELETE FROM feed_ab WHERE id = ?", (int(ab_id),))
    return {"deleted": True, "id": int(ab_id)}


def list_ab(store: Any, work_id: Any = None, status: str = "", limit: int = 50) -> list[dict]:
    """Сравнения: ``status`` pending / decided; ``work_id`` — одной работы. Свежие сверху."""
    where, params = [], []
    if work_id not in (None, "", 0):
        where.append("work_id = ?")
        params.append(int(work_id))
    if status == "pending":
        where.append("winner = ''")
    elif status == "decided":
        where.append("winner != ''")
    sql = "SELECT id FROM feed_ab" + (f" WHERE {' AND '.join(where)}" if where else "") + " ORDER BY id DESC LIMIT ?"
    rows = store.db.query_all(sql, (*params, max(1, min(200, int(limit or 50)))))
    return [get(store, int(r["id"])) for r in rows]


def brief(item: dict) -> dict:
    """Коротко для агента: без ссылок на файлы (агенту смотреть не нужно), с итогом, если он есть."""
    out = {"ab_id": item["id"], "status": item["status"], "question": item["question"], "link": item["link"]}
    if item["work_id"]:
        out["work_id"] = item["work_id"]
    if item["status"] == "decided":
        out.update({"winner": item["winner"], "winner_label": item["winner_label"], "result": item["result"],
                    "decided_at": item["decided_at"]})
        if item.get("note"):
            out["note"] = item["note"]
    return out
