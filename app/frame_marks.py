"""Пометки на кадре для ИИ-правок: владелец обводит на превью места («1A — сделай крупнее», «1B — убери»), ИИ правит.

Идея и форма — OpenCraft ``packages/browser-annotation`` (MIT-0), V2: у пометки номер, у каждой цели (selection) — свой
неизменный ``id`` и метка ``1A``, ``1B``…; удалённая цель не перенумеровывает остальные (буква не освобождается).
Плюс как там: ``style_intents`` (какое свойство и каким сделать) и ``text_replacements`` (было → стало, пусто — убрать).

Что лежит в пометке (таблица ``clip_frame_marks``, одна строка — один «кадр с пометками»):

* ``t`` — секунда клипа (шкала clip, как у слоёв и ``view_frame``), кадр ``fw × fh`` px и формат;
* ``comment`` — общая просьба, ``selections`` — цели: прямоугольник (``rect``) или точка (``point``) в пикселях кадра,
  своя заметка, статус ``open``/``resolved`` и слои под целью (``layers``: id, тип, подпись, текст, рамка, доля
  перекрытия) — монтажка считает их по рамкам слоёв в момент ``t`` (как попадание мышью);
* снимок кадра с нарисованными метками (PNG/JPEG/WebP) — файлом в ``DATA_DIR/frame_marks``.

Куда идёт: плашка ``kind: marks`` в чате клипа → полный блок пометки в реплике и снимок картинкой в первом запросе
ИИ-монтажёра (``app/ai/editor_agent.py``); открытые пометки клипа — коротким списком в его контексте. Инструменты
``frame_marks`` (прочитать, снимок — картинкой) и ``resolve_frame_marks`` (отметить сделанным) — у ИИ-монтажёра и по MCP.
Правки целят в «слой под пометкой»: ``update_layer(id="@1A")``, ``remove_layers(ids=["@1B"])`` — ``resolve_layer_refs``.
"""

from __future__ import annotations

import base64
import json
import re
import time
from pathlib import Path
from typing import Any

from app.settings import settings

SCHEMA_SQL = [
    """
    CREATE TABLE IF NOT EXISTS clip_frame_marks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        clip_plan_id INTEGER NOT NULL REFERENCES clip_plans(id) ON DELETE CASCADE,
        number INTEGER NOT NULL,
        t REAL NOT NULL DEFAULT 0,
        fw INTEGER NOT NULL,
        fh INTEGER NOT NULL,
        format TEXT NOT NULL DEFAULT '',
        comment TEXT NOT NULL DEFAULT '',
        payload TEXT NOT NULL DEFAULT '{}',
        screenshot TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'open',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        resolved_at TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_clip_frame_marks_clip ON clip_frame_marks(clip_plan_id, status)",
]

MAX_SELECTIONS = 12
MAX_LAYERS_PER_MARK = 8
MAX_NOTE = 600
MAX_COMMENT = 2000
MAX_TEXT = 2000
MAX_STYLE = 48
MAX_IMAGE_BYTES = 4 * 1024 * 1024
OPEN, RESOLVED = "open", "resolved"
STATUSES = (OPEN, RESOLVED)
LABEL_RE = re.compile(r"^(\d{1,4})([A-Z]{1,3})$")
# «Слой под пометкой»: @1A, mark:1A, пометка 1A — в id/ids/layer_id инструментов.
LAYER_REF_RE = re.compile(r"^\s*(?:@|mark:\s*|пометка:?\s*)(\d{1,4}[A-Za-z]{1,3})\s*$", re.IGNORECASE)
_IMAGE_KINDS = {"image/png": ("png", b"\x89PNG"), "image/jpeg": ("jpg", b"\xff\xd8"), "image/webp": ("webp", b"RIFF")}


def ensure_schema(conn) -> None:
    for sql in SCHEMA_SQL:
        conn.execute(sql)


def image_dir() -> Path:
    return settings.data_dir / "frame_marks"


# --------------------------------------------------------------------------- #
# Чистка входа
# --------------------------------------------------------------------------- #


def _num(value: Any, digits: int = 2) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if out != out or out in (float("inf"), float("-inf")):
        return None
    return round(out, digits)


def _text(value: Any, limit: int) -> str:
    """Текст владельца как есть (переводы строк и пробелы внутри сохраняем), только обрезка по краям и по длине."""
    return str(value if value is not None else "").replace("\r\n", "\n").strip()[:limit]


def _line(value: Any, limit: int = 120) -> str:
    return str(value or "").replace("\n", " ").strip()[:limit]


def next_label(number: int, issued: list[str] | tuple[str, ...]) -> str:
    """Следующая метка цели: ``1A``, ``1B``, … ``1Z``, ``1AA``. ``issued`` — все выданные (и удалённые тоже)."""
    prefix = str(int(number))
    ordinal = 0
    for label in issued:
        m = LABEL_RE.match(str(label or ""))
        if not m or m.group(1) != prefix:
            continue
        value = 0
        for ch in m.group(2):
            value = value * 26 + ord(ch) - 64
        ordinal = max(ordinal, value)
    value, suffix = ordinal + 1, ""
    while value > 0:
        value -= 1
        suffix = chr(65 + value % 26) + suffix
        value //= 26
    return prefix + suffix


def _clean_layer(raw: Any) -> dict | None:
    if not isinstance(raw, dict):
        return None
    ident = _line(raw.get("id"), 80)
    if not ident:
        return None
    out: dict = {"id": ident}
    for key, limit in (("type", 40), ("label", 80)):
        if raw.get(key):
            out[key] = _line(raw.get(key), limit)
    if raw.get("text"):
        out["text"] = _text(raw.get("text"), 300)
    cover = _num(raw.get("cover"), 3)
    if cover is not None:
        out["cover"] = max(0.0, min(1.0, cover))
    box = raw.get("box")
    if isinstance(box, dict):
        vals = [_num(box.get(k), 0) for k in ("x", "y", "w", "h")]
        if all(v is not None for v in vals):
            out["box"] = dict(zip(("x", "y", "w", "h"), (int(v) for v in vals)))  # type: ignore[arg-type]
    if raw.get("approx"):
        out["approx"] = True
    return out


def _clean_selection(raw: Any, fw: int, fh: int) -> dict | None:
    if not isinstance(raw, dict):
        return None
    kind = "point" if str(raw.get("kind") or "") == "point" else "rect"
    x, y = _num(raw.get("x"), 0), _num(raw.get("y"), 0)
    if x is None or y is None:
        return None
    x, y = max(0.0, min(float(fw), x)), max(0.0, min(float(fh), y))
    if kind == "rect":
        w, h = _num(raw.get("w"), 0), _num(raw.get("h"), 0)
        if w is None or h is None:
            return None
        w, h = max(1.0, min(fw - x, w)), max(1.0, min(fh - y, h))
    else:
        w = h = 0.0
    out = {"id": _line(raw.get("id"), 64), "label": _line(raw.get("label"), 8).upper(), "kind": kind,
           "x": int(x), "y": int(y), "w": int(w), "h": int(h), "note": _text(raw.get("note"), MAX_NOTE),
           "status": RESOLVED if raw.get("status") == RESOLVED else OPEN}
    layers = [p for p in (_clean_layer(v) for v in (raw.get("layers") or [])[:MAX_LAYERS_PER_MARK]) if p]
    out["layers"] = layers
    return out


def _decode_image(data_url: Any) -> tuple[bytes, str] | None:
    """``data:image/png;base64,...`` → (байты, расширение). Не картинка или больше предела — None."""
    text = str(data_url or "")
    m = re.match(r"^data:(image/[a-z]+);base64,(.+)$", text, re.S)
    if not m or m.group(1) not in _IMAGE_KINDS:
        return None
    if len(m.group(2)) > MAX_IMAGE_BYTES * 4 // 3 + 8:
        return None
    try:
        data = base64.b64decode(m.group(2), validate=False)
    except (ValueError, TypeError):
        return None
    ext, magic = _IMAGE_KINDS[m.group(1)]
    if not data.startswith(magic) or len(data) > MAX_IMAGE_BYTES:
        return None
    return data, ext


def clean_payload(raw: dict) -> dict:
    """Тело из монтажки (или MCP) → чистая пометка без номера. Ошибка формы — ValueError с понятным текстом."""
    if not isinstance(raw, dict):
        raise ValueError("пометка — объект")
    fw, fh = _num(raw.get("fw"), 0), _num(raw.get("fh"), 0)
    if not fw or not fh or fw < 16 or fh < 16 or fw > 8192 or fh > 8192:
        raise ValueError("нужен размер кадра fw × fh в пикселях")
    fw_i, fh_i = int(fw), int(fh)
    selections = [s for s in (_clean_selection(v, fw_i, fh_i) for v in (raw.get("selections") or [])[:MAX_SELECTIONS]) if s]
    if not selections:
        raise ValueError("нет ни одной цели: обведите место на кадре или поставьте точку")
    t = _num(raw.get("t"), 3)
    styles, replacements = [], []
    for item in (raw.get("style_intents") or [])[:MAX_STYLE]:
        if isinstance(item, dict) and _line(item.get("property"), 40) and _line(item.get("value"), 200):
            styles.append({"selection_id": _line(item.get("selection_id"), 64), "property": _line(item.get("property"), 40),
                           "value": _line(item.get("value"), 200)})
    for item in (raw.get("text_replacements") or [])[:MAX_SELECTIONS]:
        if isinstance(item, dict) and "after" in item:
            replacements.append({"selection_id": _line(item.get("selection_id"), 64),
                                 "layer_id": _line(item.get("layer_id"), 80),
                                 "before": _text(item.get("before"), MAX_TEXT), "after": _text(item.get("after"), MAX_TEXT)})
    return {"t": max(0.0, t or 0.0), "fw": fw_i, "fh": fh_i, "format": _line(raw.get("format"), 12),
            "comment": _text(raw.get("comment"), MAX_COMMENT), "selections": selections,
            "style_intents": styles, "text_replacements": replacements}


def _assign_labels(number: int, selections: list[dict]) -> None:
    """Метки целей с префиксом номера: свои (``1A``…) остаются как есть, чужие и повторы — следующей буквой.
    Цель без id получает id из номера и метки (он не меняется и после удаления соседей)."""
    issued: list[str] = []
    for sel in selections:
        m = LABEL_RE.match(sel.get("label") or "")
        if m and m.group(1) == str(number) and sel["label"] not in issued:
            issued.append(sel["label"])
        else:
            sel["label"] = ""
    for sel in selections:
        if not sel["label"]:
            sel["label"] = next_label(number, issued)
            issued.append(sel["label"])
    seen: set[str] = set()
    for sel in selections:
        if not sel["id"] or sel["id"] in seen:
            sel["id"] = f"m{number}-{sel['label']}"
        seen.add(sel["id"])


# --------------------------------------------------------------------------- #
# Слои под пометкой на сервере (если монтажка их не прислала: MCP, API)
# --------------------------------------------------------------------------- #


def _render_layers(store: Any, clip_id: int) -> list[dict]:
    from app.clip_settings import normalize_render_settings

    plan = store.get_clip_plan(int(clip_id), include_segments=False)
    layers = normalize_render_settings(plan.get("render_settings") or {}).get("layers")
    return [dict(layer) for layer in layers] if isinstance(layers, list) else []


def _layer_text(layer: dict) -> str:
    props = layer.get("props") if isinstance(layer.get("props"), dict) else {}
    return _text(props.get("text") or layer.get("text") or "", 300)


def approx_layers_under(layers: list[dict], sel: dict, t: float, fw: int, fh: int) -> list[dict]:
    """Грубо, без размеров содержимого: слои, активные в ``t``, чей центр (x, y — доли кадра) в цели (у точки —
    ближе 8 % кадра). Сверху вниз — по порядку списка (последний рисуется выше)."""
    out = []
    for layer in reversed(layers):
        start, end = _num(layer.get("start"), 3) or 0.0, _num(layer.get("end"), 3)
        if layer.get("hidden") or t < start - 1e-3 or (end is not None and t > end + 1e-3) or layer.get("type") == "audio":
            continue
        cx, cy = (_num(layer.get("x"), 4) or 0.5) * fw, (_num(layer.get("y"), 4) or 0.5) * fh
        if sel["kind"] == "point":
            hit = abs(cx - sel["x"]) <= 0.08 * fw and abs(cy - sel["y"]) <= 0.08 * fh
        else:
            hit = sel["x"] <= cx <= sel["x"] + sel["w"] and sel["y"] <= cy <= sel["y"] + sel["h"]
        if hit:
            entry = {"id": str(layer.get("id") or ""), "type": str(layer.get("type") or ""), "approx": True}
            text = _layer_text(layer)
            if text:
                entry["text"] = text
            if entry["id"]:
                out.append(entry)
        if len(out) >= MAX_LAYERS_PER_MARK:
            break
    return out


# --------------------------------------------------------------------------- #
# Хранение
# --------------------------------------------------------------------------- #


def _row_view(row: Any) -> dict:
    payload = json.loads(row["payload"] or "{}")
    item = {"id": int(row["id"]), "clip_plan_id": int(row["clip_plan_id"]), "number": int(row["number"]),
            "t": float(row["t"]), "fw": int(row["fw"]), "fh": int(row["fh"]), "format": row["format"] or "",
            "comment": row["comment"] or "", "status": row["status"], "created_at": row["created_at"],
            "resolved_at": row["resolved_at"], "selections": payload.get("selections") or [],
            "style_intents": payload.get("style_intents") or [], "text_replacements": payload.get("text_replacements") or [],
            "has_image": bool(row["screenshot"]),
            "image_url": f"/api/clip-plans/{int(row['clip_plan_id'])}/frame-marks/{int(row['id'])}/image"
            if row["screenshot"] else None}
    if payload.get("reply"):
        item["reply"] = payload["reply"]
    return item


def next_number(store: Any, clip_id: int) -> int:
    """Следующий номер пометки клипа (больше всех нынешних)."""
    row = store.db.query_one("SELECT MAX(number) AS n FROM clip_frame_marks WHERE clip_plan_id = ?", (int(clip_id),))
    return (int(row["n"] or 0) if row else 0) + 1


def create(store: Any, clip_id: int, raw: dict) -> dict:
    """Сохранить пометку. Номер — из тела, если он свободен у клипа, иначе следующий; метки целей — с этим номером."""
    store.get_clip_plan(int(clip_id), include_segments=False)  # KeyError → 404
    data = clean_payload(raw)
    number = next_number(store, clip_id)
    wanted = _num(raw.get("number"), 0)
    if wanted and int(wanted) >= number:
        number = int(wanted)
    _assign_labels(number, data["selections"])
    ids = {s["id"] for s in data["selections"]}
    data["style_intents"] = [s for s in data["style_intents"] if s["selection_id"] in ids]
    data["text_replacements"] = [r for r in data["text_replacements"] if r["selection_id"] in ids]
    layers = None
    for sel in data["selections"]:
        if not sel["layers"]:
            if layers is None:
                layers = _render_layers(store, clip_id)
            sel["layers"] = approx_layers_under(layers, sel, data["t"], data["fw"], data["fh"])
    payload = {k: data[k] for k in ("selections", "style_intents", "text_replacements")}
    cur = store.db.execute(
        "INSERT INTO clip_frame_marks (clip_plan_id, number, t, fw, fh, format, comment, payload) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (int(clip_id), number, data["t"], data["fw"], data["fh"], data["format"], data["comment"],
         json.dumps(payload, ensure_ascii=False)))
    mark_id = int(cur.lastrowid)
    image = _decode_image(raw.get("screenshot"))
    if image:
        folder = image_dir()
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{mark_id}.{image[1]}"
        (folder / name).write_bytes(image[0])
        store.db.execute("UPDATE clip_frame_marks SET screenshot = ? WHERE id = ?", (name, mark_id))
    _publish(clip_id, mark_id)
    return get(store, mark_id)


def get(store: Any, mark_id: int) -> dict:
    row = store.db.query_one("SELECT * FROM clip_frame_marks WHERE id = ?", (int(mark_id),))
    if not row:
        raise KeyError(f"пометка {mark_id}")
    return _row_view(row)


def list_marks(store: Any, clip_id: int, status: str | None = None) -> list[dict]:
    sql = "SELECT * FROM clip_frame_marks WHERE clip_plan_id = ?"
    params: list = [int(clip_id)]
    if status in STATUSES:
        sql += " AND status = ?"
        params.append(status)
    return [_row_view(r) for r in store.db.query_all(sql + " ORDER BY number", params)]


def image_path(store: Any, mark_id: int) -> Path | None:
    row = store.db.query_one("SELECT screenshot FROM clip_frame_marks WHERE id = ?", (int(mark_id),))
    if not row or not row["screenshot"]:
        return None
    path = image_dir() / Path(row["screenshot"]).name
    return path if path.is_file() else None


def set_status(store: Any, mark_id: int, status: str, labels: list[str] | None = None, reply: str = "",
               clip_id: int | None = None) -> dict:
    """Отметить цели (``labels``; пусто — все) сделанными или снова открытыми. Пометка решена, когда решены все цели."""
    if status not in STATUSES:
        raise ValueError("status: open или resolved")
    item = get(store, mark_id)
    if clip_id is not None and item["clip_plan_id"] != int(clip_id):
        raise KeyError(f"пометка {mark_id} не из клипа {clip_id}")
    wanted = {str(x).strip().upper() for x in (labels or []) if str(x).strip()}
    unknown = wanted - {s["label"] for s in item["selections"]}
    if unknown:
        raise ValueError(f"нет таких целей в пометке №{item['number']}: {', '.join(sorted(unknown))}")
    for sel in item["selections"]:
        if not wanted or sel["label"] in wanted:
            sel["status"] = status
    done = all(s["status"] == RESOLVED for s in item["selections"])
    payload = {"selections": item["selections"], "style_intents": item["style_intents"],
               "text_replacements": item["text_replacements"]}
    reply = _text(reply, MAX_NOTE)
    if reply:
        payload["reply"] = reply
    elif item.get("reply"):
        payload["reply"] = item["reply"]
    store.db.execute(
        "UPDATE clip_frame_marks SET payload = ?, status = ?, "
        "resolved_at = CASE WHEN ? THEN COALESCE(resolved_at, CURRENT_TIMESTAMP) ELSE NULL END WHERE id = ?",
        (json.dumps(payload, ensure_ascii=False), RESOLVED if done else OPEN, 1 if done else 0, int(mark_id)))
    _publish(item["clip_plan_id"], mark_id)
    return get(store, mark_id)


def delete(store: Any, clip_id: int, mark_id: int) -> bool:
    item = get(store, mark_id)
    if item["clip_plan_id"] != int(clip_id):
        raise KeyError(f"пометка {mark_id} не из клипа {clip_id}")
    path = image_path(store, mark_id)
    store.db.execute("DELETE FROM clip_frame_marks WHERE id = ?", (int(mark_id),))
    if path:
        try:
            path.unlink()
        except OSError:
            pass
    _publish(clip_id, mark_id)
    return True


def _publish(clip_id: int, mark_id: int) -> None:
    """Открытая монтажка перечитает список пометок (поток событий клипа)."""
    try:
        from app import voice_edit_events as EV

        EV.publish(int(clip_id), "frame_marks", mark_id=int(mark_id), at=round(time.time(), 3))
    except Exception:  # noqa: BLE001 - живое обновление не повод сорвать запись
        pass


# --------------------------------------------------------------------------- #
# Для агента
# --------------------------------------------------------------------------- #


def _sec(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _quote(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _target_line(item: dict, sel: dict) -> str:
    fw, fh = item["fw"], item["fh"]
    if sel["kind"] == "point":
        where = f"точка x={sel['x']} y={sel['y']} px (доли {sel['x'] / fw:.3f}, {sel['y'] / fh:.3f})"
    else:
        cx, cy = (sel["x"] + sel["w"] / 2) / fw, (sel["y"] + sel["h"] / 2) / fh
        where = (f"область x={sel['x']} y={sel['y']} w={sel['w']} h={sel['h']} px (центр {cx:.3f}, {cy:.3f}; "
                 f"размер {sel['w'] / fw:.3f}×{sel['h'] / fh:.3f} кадра)")
    status = " — СДЕЛАНО" if sel["status"] == RESOLVED else ""
    return f"• {sel['label']}{status}: {where}"


def prompt_block(item: dict) -> str:
    """Полный блок пометки для агента: просьбы владельца выше, сведения о кадре ниже."""
    lines = [f"Пометки на кадре №{item['number']} (annotation_id {item['id']}): t = {_sec(item['t'])} с клипа "
             f"(шкала clip, как у слоёв), кадр {item['fw']}×{item['fh']}"
             + (f", формат {item['format']}" if item["format"] else "") + "."]
    if item["comment"]:
        lines.append(f"Общая просьба: {item['comment']}")
    for sel in item["selections"]:
        lines.append(_target_line(item, sel))
        if sel["note"]:
            lines.append(f"  просьба: {sel['note']}")
        for style in item["style_intents"]:
            if style["selection_id"] == sel["id"]:
                lines.append(f"  стиль: {style['property']} → {_quote(style['value'])}")
        for rep in item["text_replacements"]:
            if rep["selection_id"] == sel["id"]:
                what = "убрать текст" if not rep["after"] else f"текст заменить на {_quote(rep['after'])}"
                was = f" (было {_quote(rep['before'])})" if rep["before"] else ""
                layer = f" в слое «{rep['layer_id']}»" if rep.get("layer_id") else ""
                lines.append(f"  {what}{layer}{was}")
        if sel["layers"]:
            parts = []
            for layer in sel["layers"]:
                bits = [layer.get("type") or "слой"]
                if layer.get("text"):
                    bits.append(_quote(layer["text"][:60]))
                if layer.get("cover") is not None:
                    bits.append(f"перекрытие {round(layer['cover'] * 100)}%")
                if layer.get("approx"):
                    bits.append("примерно")
                parts.append(f"«{layer['id']}» ({', '.join(bits)})")
            lines.append(f"  слои под целью (сверху вниз): {'; '.join(parts)} — «слой под {sel['label']}» = "
                         f"«{sel['layers'][0]['id']}», в инструментах можно писать id \"@{sel['label']}\"")
        else:
            lines.append("  слоёв под целью нет — речь о самом видео (кадрирование, камера, кусок) или о новом слое здесь")
    lines.append("Сделав цель, отметь её: resolve_frame_marks(annotation_id, labels). Снимок кадра с метками — "
                 "frame_marks(annotation_id, image=true).")
    return "\n".join(lines)


def attachment_line(store: Any, pointer: dict) -> str:
    """Плашка ``marks`` в чате → полный блок (из базы), а без базы/пометки — короткая строка."""
    try:
        item = get(store, int(pointer["id"]))
    except (KeyError, TypeError, ValueError):
        return f"[Пометки на кадре #{pointer.get('id')} не найдены — возможно, удалены]"
    return "[Прикреплены " + prompt_block(item) + "]"


MENTION_RE = re.compile(r"annotation_id (\d+)\)")


def mentioned_ids(text: str) -> list[int]:
    return list(dict.fromkeys(int(m) for m in MENTION_RE.findall(str(text or ""))))


def open_block(store: Any, clip_id: int, skip: set[int] | None = None, limit: int = 6) -> str:
    """Открытые пометки клипа коротко — в контекст ИИ-монтажёра (присланные в этой реплике — полностью, не здесь)."""
    try:
        items = [i for i in list_marks(store, clip_id, OPEN) if i["id"] not in (skip or set())]
    except Exception:  # noqa: BLE001 - таблицы может не быть в старой базе тестов
        return ""
    if not items:
        return ""
    lines = ["Открытые пометки владельца на кадре (ещё не сделаны; делай, если просьба про них, и отмечай "
             "resolve_frame_marks):"]
    for item in items[-limit:]:
        targets = ", ".join(
            f"{s['label']}{'' if s['status'] == OPEN else ' ✓'}"
            + (f" «{_line(s['note'], 60)}»" if s["note"] else "")
            + (f" → слой {s['layers'][0]['id']}" if s["layers"] else "")
            for s in item["selections"])
        comment = f" — {_line(item['comment'], 100)}" if item["comment"] else ""
        lines.append(f"№{item['number']} (annotation_id {item['id']}, t={_sec(item['t'])} с){comment}: {targets}")
    return "\n".join(lines)


def image_part(store: Any, mark_id: int) -> dict | None:
    """Снимок кадра с метками — частью запроса Gemini (inlineData)."""
    path = image_path(store, mark_id)
    if not path:
        return None
    mime = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}.get(path.suffix.lstrip("."), "image/png")
    return {"inlineData": {"mimeType": mime, "data": base64.b64encode(path.read_bytes()).decode("ascii")}}


def find_label(store: Any, clip_id: int, label: str) -> tuple[dict, dict] | None:
    """Цель по метке в пометках клипа (открытые важнее, свежие важнее)."""
    want = str(label or "").strip().upper()
    m = LABEL_RE.match(want)
    if not m:
        return None
    rows = store.db.query_all("SELECT * FROM clip_frame_marks WHERE clip_plan_id = ? AND number = ? ORDER BY id DESC",
                              (int(clip_id), int(m.group(1))))
    for row in rows:
        item = _row_view(row)
        for sel in item["selections"]:
            if sel["label"] == want:
                return item, sel
    return None


def resolve_layer_refs(store: Any, clip_id: int, args: dict) -> tuple[dict, list[str]]:
    """``id``/``layer_id``/``ids`` вида ``@1A`` → id верхнего слоя под целью 1A. Возвращает (аргументы, ошибки)."""
    problems: list[str] = []

    def one(value: Any) -> Any:
        if not isinstance(value, str):
            return value
        m = LAYER_REF_RE.match(value)
        if not m:
            return value
        found = find_label(store, clip_id, m.group(1))
        if not found:
            problems.append(f"{value}: нет цели {m.group(1).upper()} в пометках этого клипа (frame_marks)")
            return value
        _item, sel = found
        if not sel["layers"]:
            problems.append(f"{value}: под целью {sel['label']} нет слоёв — там само видео")
            return value
        return sel["layers"][0]["id"]

    if not any(isinstance(v, str) and LAYER_REF_RE.match(v) for v in _ref_values(args)):
        return args, []
    out = dict(args)
    for key in ("id", "layer_id"):
        if key in out:
            out[key] = one(out[key])
    if isinstance(out.get("ids"), list):
        out["ids"] = list(dict.fromkeys(one(v) for v in out["ids"]))
    return out, problems


def _ref_values(args: dict) -> list:
    values = [args.get("id"), args.get("layer_id")]
    if isinstance(args.get("ids"), list):
        values += list(args["ids"])
    return values
