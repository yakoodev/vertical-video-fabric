"""Вопросы агента на таймлайне («кнопки», tacks): метка на отрезке клипа с вопросом, заметкой или проблемой.

Идея — WeftCut Tacks (``docs/mcp.md``, MIT): вместо длинной сводки в чате агент ставит метку прямо в нужную секунду
(«тут резать паузу?», «держать дольше?»), владелец отвечает в ветке, жмёт предложенную кнопку-ответ или закрывает.
Пара к «Показать агенту» (``app/editor_pointers.py``): там владелец указывает агенту, здесь агент — владельцу.

Что лежит в метке (таблица ``clip_tacks``):

* ``kind`` — ``question`` (ждёт ответа), ``note`` (к сведению), ``problem`` (нашёл проблему); ``text``;
* ``t0``/``t1`` — отрезок на шкале clip (как у слоёв) в момент постановки; ``choices`` — кнопки-ответы
  ``[{id, label}]``, ``chosen`` — что нажал владелец; ``thread`` — ветка ``[{by: agent|owner, text, choice?, at}]``;
* ``anchor`` — за что метка держится. Слой (``layer_id``): сдвиг от начала слоя — слой подвинули, метка едет за ним.
  Иначе — кусок под ``t0``: секунда исходника внутри куска — куски перед ним вырезали или подрезали начало, метка
  остаётся на том же кадре. ``fp`` — отпечаток содержимого: слой поправили (не только сдвинули), кусок подрезали,
  на отрезок легли вырезы — метка «устарела» (``stale``), видно в монтажке и агенту. Содержимого нет — ``lost``.

Агент: ``tacks`` (список и ответы владельца, ``awaiting: agent`` — владелец ответил), ``pin_tack``, ``reply_tack``
(ответить, закрыть, перепривязать к нынешнему содержимому). Монтажка — ``app/tacks_api.py``; живое обновление —
событие ``tacks`` в потоке клипа.
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any

SCHEMA_SQL = [
    """
    CREATE TABLE IF NOT EXISTS clip_tacks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        clip_plan_id INTEGER NOT NULL REFERENCES clip_plans(id) ON DELETE CASCADE,
        kind TEXT NOT NULL DEFAULT 'question',
        text TEXT NOT NULL DEFAULT '',
        t0 REAL NOT NULL DEFAULT 0,
        t1 REAL NOT NULL DEFAULT 0,
        anchor TEXT NOT NULL DEFAULT '{}',
        choices TEXT NOT NULL DEFAULT '[]',
        chosen TEXT NOT NULL DEFAULT '',
        thread TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'open',
        author TEXT NOT NULL DEFAULT 'agent',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        resolved_at TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_clip_tacks_clip ON clip_tacks(clip_plan_id, status)",
]

KINDS = ("question", "note", "problem")
KIND_RU = {"question": "вопрос", "note": "заметка", "problem": "проблема"}
OPEN, RESOLVED = "open", "resolved"
STATUSES = (OPEN, RESOLVED)
AGENT, OWNER = "agent", "owner"
MAX_TEXT = 1000
MAX_REPLY = 1000
MAX_CHOICES = 6
MAX_CHOICE = 60
MAX_THREAD = 60
MAX_OPEN_PER_CLIP = 60
# Поля слоя, что не «содержимое»: сдвиг по времени и дорожке не делает метку устаревшей.
_LAYER_PLACE = {"start", "end", "track"}


def ensure_schema(conn) -> None:
    for sql in SCHEMA_SQL:
        conn.execute(sql)


def _num(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out and out not in (float("inf"), float("-inf")) else None


def _text(value: Any, limit: int) -> str:
    return str(value if value is not None else "").replace("\r\n", "\n").strip()[:limit]


def _fp(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())


# --------------------------------------------------------------------------- #
# Привязка к содержимому
# --------------------------------------------------------------------------- #


def _state(store: Any, clip_plan_id: int) -> dict:
    """Куски на шкале clip, слои и вырезы клипа сейчас."""
    from app.tool_core import clip_timeline

    timeline = clip_timeline(store, int(clip_plan_id))
    render = timeline["render"]
    return {"pieces": timeline["pieces"], "duration": float(timeline["duration"]),
            "layers": {str(l.get("id")): l for l in render.get("layers") or [] if isinstance(l, dict)},
            "cuts": [c for c in render.get("cuts") or [] if isinstance(c, dict)]}


def _layer_fp(layer: dict) -> str:
    return _fp({k: v for k, v in layer.items() if k not in _LAYER_PLACE})


def _piece_fp(piece: dict) -> str:
    keys = ("start_sec", "end_sec", "focus", "fit", "speed", "reverse", "color_fix")
    return _fp({k: piece.get(k) for k in keys})


def _cuts_fp(cuts: list[dict], t0: float, t1: float) -> str:
    """Вырезы, что задевают отрезок метки (точка — ±0.05 с)."""
    lo, hi = t0 - 0.05, max(t1, t0) + 0.05
    hit = [(round(float(c.get("start") or 0), 2), round(float(c.get("end") or 0), 2)) for c in cuts
           if float(c.get("end") or 0) > lo and float(c.get("start") or 0) < hi]
    return _fp(hit) if hit else ""


def _speed(piece: dict) -> float:
    speed = _num(piece.get("speed")) or 1.0
    return speed if speed > 0 else 1.0


def _piece_at(pieces: list[dict], t: float) -> dict | None:
    for piece in pieces:
        if piece["clip_start"] - 1e-6 <= t < piece["clip_end"]:
            return piece
    return pieces[-1] if pieces and t >= pieces[-1]["clip_start"] else (pieces[0] if pieces else None)


def make_anchor(state: dict, t0: float, t1: float, layer_id: str | None) -> dict:
    span = round(max(0.0, t1 - t0), 3)
    if layer_id:
        layer = state["layers"].get(str(layer_id))
        if layer is None:
            raise KeyError(f"слоя {layer_id} нет в клипе")
        offset = round(t0 - float(layer.get("start") or 0), 3)
        return {"type": "layer", "id": str(layer_id), "offset": offset, "span": span, "fp": _layer_fp(layer),
                "cuts": _cuts_fp(state["cuts"], t0, t1)}
    piece = _piece_at(state["pieces"], t0)
    if piece is None:
        return {"type": "clip", "span": span, "cuts": _cuts_fp(state["cuts"], t0, t1)}
    if piece.get("reverse"):
        src = float(piece["end_sec"]) - (t0 - piece["clip_start"]) * _speed(piece)
    else:
        src = float(piece["start_sec"]) + (t0 - piece["clip_start"]) * _speed(piece)
    return {"type": "piece", "id": int(piece["segment_id"]), "src": round(src, 3), "span": span,
            "fp": _piece_fp(piece), "cuts": _cuts_fp(state["cuts"], t0, t1)}


def locate(item: dict, state: dict) -> dict:
    """Где метка сейчас и не устарела ли: {t0, t1, stale, lost, why}."""
    anchor = item["anchor"]
    span = float(anchor.get("span") or max(0.0, item["t1_set"] - item["t0_set"]))
    t0, lost, why = item["t0_set"], False, ""
    stale_content = False
    kind = anchor.get("type")
    if kind == "layer":
        layer = state["layers"].get(str(anchor.get("id")))
        if layer is None:
            lost, why = True, f"слоя {anchor.get('id')} больше нет"
        else:
            t0 = float(layer.get("start") or 0) + float(anchor.get("offset") or 0)
            if _layer_fp(layer) != anchor.get("fp"):
                stale_content, why = True, "слой поправили"
    elif kind == "piece":
        piece = next((p for p in state["pieces"] if str(p["segment_id"]) == str(anchor.get("id"))), None)
        if piece is None:
            lost, why = True, "кусок убрали из клипа"
        else:
            src = float(anchor.get("src") or 0)
            inside = float(piece["start_sec"]) - 0.01 <= src <= float(piece["end_sec"]) + 0.01
            if piece.get("reverse"):
                t0 = piece["clip_start"] + (float(piece["end_sec"]) - src) / _speed(piece)
            else:
                t0 = piece["clip_start"] + (src - float(piece["start_sec"])) / _speed(piece)
            if not inside:
                lost, why = True, "это место куска подрезали"
                t0 = min(max(t0, piece["clip_start"]), piece["clip_end"])
            elif _piece_fp(piece) != anchor.get("fp"):
                stale_content, why = True, "кусок поправили"
    t0 = round(max(0.0, min(t0, state["duration"])), 3)
    t1 = round(min(t0 + span, state["duration"]), 3)
    cuts_now = _cuts_fp(state["cuts"], t0, t1)
    stale_cuts = not lost and cuts_now != (anchor.get("cuts") or "")
    if stale_cuts and not why:
        why = "на этом отрезке поменялись вырезы"
    return {"t0": t0, "t1": max(t0, t1), "stale": bool(lost or stale_content or stale_cuts), "lost": lost, "why": why}


# --------------------------------------------------------------------------- #
# Хранение
# --------------------------------------------------------------------------- #


def _clean_choices(raw: Any) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for n, item in enumerate(raw if isinstance(raw, list) else []):
        if isinstance(item, dict):
            label = _text(item.get("label") or item.get("text"), MAX_CHOICE)
            cid = _text(item.get("id"), 24) or f"c{n + 1}"
        else:
            label, cid = _text(item, MAX_CHOICE), f"c{n + 1}"
        if not label or cid in seen:
            continue
        seen.add(cid)
        out.append({"id": cid, "label": label})
        if len(out) >= MAX_CHOICES:
            break
    return out


def _row_view(row: Any) -> dict:
    thread = json.loads(row["thread"] or "[]")
    return {"id": int(row["id"]), "clip_plan_id": int(row["clip_plan_id"]), "kind": row["kind"], "text": row["text"],
            "t0_set": float(row["t0"]), "t1_set": float(row["t1"]), "anchor": json.loads(row["anchor"] or "{}"),
            "choices": json.loads(row["choices"] or "[]"), "chosen": row["chosen"] or None, "thread": thread,
            "status": row["status"], "author": row["author"], "created_at": row["created_at"],
            "updated_at": row["updated_at"], "resolved_at": row["resolved_at"]}


def _awaiting(item: dict) -> str | None:
    if item["status"] == RESOLVED:
        return None
    last = item["thread"][-1]["by"] if item["thread"] else AGENT
    if last == OWNER:
        return AGENT
    return OWNER if item["kind"] == "question" or item["choices"] else None


def _public(item: dict, state: dict | None) -> dict:
    out = {k: item[k] for k in ("id", "clip_plan_id", "kind", "text", "choices", "chosen", "thread", "status",
                                "author", "created_at", "updated_at", "resolved_at")}
    anchor = item["anchor"]
    out["anchor"] = {"type": anchor.get("type") or "clip",
                     **({"id": anchor["id"]} if anchor.get("id") is not None else {})}
    where = locate(item, state) if state is not None else {"t0": item["t0_set"], "t1": item["t1_set"],
                                                             "stale": False, "lost": False, "why": ""}
    out.update(t0=where["t0"], t1=where["t1"], stale=where["stale"], lost=where["lost"])
    if where["why"]:
        out["stale_why"] = where["why"]
    out["awaiting"] = _awaiting(item)
    return out


def _get_row(store: Any, tack_id: int) -> dict:
    row = store.db.query_one("SELECT * FROM clip_tacks WHERE id = ?", (int(tack_id),))
    if not row:
        raise KeyError(f"метки {tack_id} нет")
    return _row_view(row)


def get(store: Any, tack_id: int, clip_plan_id: int | None = None) -> dict:
    item = _get_row(store, tack_id)
    if clip_plan_id is not None and item["clip_plan_id"] != int(clip_plan_id):
        raise KeyError(f"метка {tack_id} не из клипа {clip_plan_id}")
    return _public(item, _safe_state(store, item["clip_plan_id"]))


def _safe_state(store: Any, clip_plan_id: int) -> dict | None:
    try:
        return _state(store, clip_plan_id)
    except Exception:  # noqa: BLE001 - без кусков (пустой клип) метки видны там, где их поставили
        return None


def list_tacks(store: Any, clip_plan_id: int, status: str | None = None) -> list[dict]:
    sql = "SELECT * FROM clip_tacks WHERE clip_plan_id = ?"
    params: list = [int(clip_plan_id)]
    if status in STATUSES:
        sql += " AND status = ?"
        params.append(status)
    rows = [_row_view(r) for r in store.db.query_all(sql + " ORDER BY t0, id", params)]
    state = _safe_state(store, clip_plan_id) if rows else None
    return sorted((_public(i, state) for i in rows), key=lambda i: (i["t0"], i["id"]))


def create(store: Any, clip_plan_id: int, raw: dict, author: str = AGENT) -> dict:
    """Поставить метку. ``raw``: text, kind, t0, t1?, layer_id?, choices?. Ошибка формы — ValueError."""
    store.get_clip_plan(int(clip_plan_id), include_segments=False)  # KeyError → 404
    if not isinstance(raw, dict):
        raise ValueError("метка — объект")
    text = _text(raw.get("text"), MAX_TEXT)
    if not text:
        raise ValueError("нужен text — вопрос, заметка или проблема словами")
    kind = str(raw.get("kind") or "question")
    if kind not in KINDS:
        raise ValueError(f"kind: {', '.join(KINDS)}")
    t0 = _num(raw.get("t0", raw.get("t")))
    if t0 is None or t0 < 0:
        raise ValueError("нужен t0 — секунда клипа (шкала clip, как у слоёв), ≥ 0")
    t1 = _num(raw.get("t1"))
    t1 = t0 if t1 is None else t1
    if t1 < t0:
        raise ValueError("t1 раньше t0")
    count = store.db.query_one("SELECT COUNT(*) AS n FROM clip_tacks WHERE clip_plan_id = ? AND status = ?",
                               (int(clip_plan_id), OPEN))
    if count and int(count["n"]) >= MAX_OPEN_PER_CLIP:
        raise ValueError(f"открытых меток в клипе уже {MAX_OPEN_PER_CLIP} — закрой ненужные (reply_tack resolve)")
    state = _state(store, clip_plan_id)
    if t0 > state["duration"] + 0.05:
        raise ValueError(f"t0 {t0:g} за концом клипа ({state['duration']:.2f} с)")
    t1 = min(t1, state["duration"])
    layer_id = _text(raw.get("layer_id"), 32) or None
    try:
        anchor = make_anchor(state, round(t0, 3), round(t1, 3), layer_id)
    except KeyError as exc:
        raise ValueError(str(exc).strip("'\"") + " — layer_id из get_clip → layers[].id или без него") from exc
    choices = _clean_choices(raw.get("choices"))
    cur = store.db.execute(
        "INSERT INTO clip_tacks (clip_plan_id, kind, text, t0, t1, anchor, choices, author) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (int(clip_plan_id), kind, text, round(t0, 3), round(t1, 3), json.dumps(anchor, ensure_ascii=False),
         json.dumps(choices, ensure_ascii=False), _text(author, 20) or AGENT))
    tack_id = int(cur.lastrowid)
    _publish(clip_plan_id, tack_id)
    return get(store, tack_id)


def _save(store: Any, item: dict, **fields: Any) -> None:
    sets = ", ".join(f"{k} = ?" for k in fields)
    values = [json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v for v in fields.values()]
    store.db.execute(f"UPDATE clip_tacks SET {sets}, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (*values, item["id"]))


def reply(store: Any, clip_plan_id: int, tack_id: int, by: str, text: str = "", choice: str | None = None,
          status: str | None = None, reanchor: bool = False) -> dict:
    """Ответ в ветке (владелец или агент), кнопка-ответ владельца, закрыть/открыть, перепривязать к содержимому."""
    item = _get_row(store, tack_id)
    if item["clip_plan_id"] != int(clip_plan_id):
        raise KeyError(f"метка {tack_id} не из клипа {clip_plan_id}")
    if by not in (AGENT, OWNER):
        raise ValueError("by: agent или owner")
    fields: dict[str, Any] = {}
    thread = list(item["thread"])
    text = _text(text, MAX_REPLY)
    entry: dict | None = None
    if choice not in (None, ""):
        picked = next((c for c in item["choices"] if c["id"] == str(choice)), None)
        if picked is None:
            raise ValueError(f"нет такого ответа: {choice} (есть {', '.join(c['id'] for c in item['choices']) or 'ничего'})")
        fields["chosen"] = picked["id"]
        entry = {"by": by, "choice": picked["id"], "text": text or picked["label"], "at": _now()}
    elif text:
        entry = {"by": by, "text": text, "at": _now()}
    if entry:
        thread = [*thread, entry][-MAX_THREAD:]
        fields["thread"] = thread
    if reanchor:
        state = _state(store, clip_plan_id)
        where = locate(item, state)
        layer_id = item["anchor"].get("id") if item["anchor"].get("type") == "layer" and not where["lost"] else None
        fields["anchor"] = make_anchor(state, where["t0"], where["t1"], layer_id)
        fields["t0"], fields["t1"] = where["t0"], where["t1"]
    if status is not None:
        if status not in STATUSES:
            raise ValueError("status: open или resolved")
        fields["status"] = status
        fields["resolved_at"] = _now() if status == RESOLVED else None
    elif entry and item["status"] == RESOLVED and by == OWNER:
        fields["status"], fields["resolved_at"] = OPEN, None  # владелец ответил в закрытой — снова открыта
    if not fields:
        raise ValueError("нечего менять: text, choice, status или reanchor")
    _save(store, item, **fields)
    _publish(clip_plan_id, tack_id)
    return get(store, tack_id)


def delete(store: Any, clip_plan_id: int, tack_id: int) -> bool:
    item = _get_row(store, tack_id)
    if item["clip_plan_id"] != int(clip_plan_id):
        raise KeyError(f"метка {tack_id} не из клипа {clip_plan_id}")
    store.db.execute("DELETE FROM clip_tacks WHERE id = ?", (int(tack_id),))
    _publish(clip_plan_id, tack_id)
    return True


def _publish(clip_plan_id: int, tack_id: int) -> None:
    """Открытая монтажка перечитает метки (поток событий клипа)."""
    try:
        from app import voice_edit_events as EV

        EV.publish(int(clip_plan_id), "tacks", tack_id=int(tack_id), at=round(time.time(), 3))
    except Exception:  # noqa: BLE001 - живое обновление не повод сорвать запись
        pass


# --------------------------------------------------------------------------- #
# Для агента
# --------------------------------------------------------------------------- #


def _sec(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def line(item: dict) -> str:
    where = f"{_sec(item['t0'])} с" + (f"–{_sec(item['t1'])} с" if item["t1"] > item["t0"] + 0.01 else "")
    head = f"#{item['id']} {KIND_RU.get(item['kind'], item['kind'])} на {where}"
    if item["anchor"]["type"] == "layer":
        head += f" (слой {item['anchor'].get('id')})"
    if item["stale"]:
        head += f" — УСТАРЕЛА: {item.get('stale_why') or 'содержимое поменялось'}"
    out = f"{head}: {item['text'][:160]}"
    owner = [e for e in item["thread"] if e["by"] == OWNER]
    if owner:
        out += f" · владелец: «{owner[-1]['text'][:160]}»"
    return out


def open_block(store: Any, clip_plan_id: int, limit: int = 8) -> str:
    """Открытые метки агента коротко — в контекст ИИ-монтажёра: где владелец ответил, а агент ещё нет — первыми."""
    try:
        items = list_tacks(store, clip_plan_id, OPEN)
    except Exception:  # noqa: BLE001 - таблицы может не быть в старой базе тестов
        return ""
    if not items:
        return ""
    items.sort(key=lambda i: (i["awaiting"] != AGENT, i["t0"]))
    lines = ["Метки агента на таймлайне (вопросы владельцу; ответил — сделай и закрой reply_tack resolve):"]
    lines += [("→ " if i["awaiting"] == AGENT else "  ") + line(i) for i in items[:limit]]
    return "\n".join(lines)
