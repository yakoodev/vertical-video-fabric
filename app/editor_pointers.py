"""«Показать агенту»: на что владелец указывает в монтажке — слой, момент, отрезок, область кадра, пометки.

Два пути:

* **Ссылки в чате** (``attachment_line``): плашки в поле ввода чата клипа уходят вложениями сообщения
  (``kind`` = ``layer`` / ``moment`` / ``range`` / ``area``). Агент получает их строками «[Прикреплён …]» с точными
  числами: id слоя, секунда клипа, отрезок, прямоугольник в пикселях кадра и в долях (как ``x``/``y`` слоёв).
* **Указатели монтажки** (``put`` / ``get``): открытая монтажка сама сообщает серверу, что выделено и где курсор;
  агенты по MCP читают это инструментом ``editor_pointers`` («что владелец сейчас показывает»). Держим в памяти
  процесса: после перезапуска монтажка пришлёт заново при первом же выделении.

Плюс ``publish_change``: правка агента (чат, MCP) — событие ``changed`` в поток открытой монтажки
(``app/voice_edit_events.py``), чтобы она перечитала клип сразу, а не по опросу.
"""

from __future__ import annotations

import threading
import time
from typing import Any

POINTER_KINDS = ("layer", "moment", "range", "area", "marks")
NAMES = ("editor_pointers",)
KEEP_SEC = 6 * 3600  # указатели закрытой давно монтажки ни к чему
MAX_ITEMS = 12

_LOCK = threading.Lock()
_POINTERS: dict[int, dict] = {}


def _num(value: Any, digits: int = 2) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if out != out or out in (float("inf"), float("-inf")):  # NaN, бесконечность
        return None
    return round(out, digits)


def _text(value: Any, limit: int = 120) -> str:
    return str(value or "").replace("\n", " ").strip()[:limit]


def clean_pointer(item: Any) -> dict | None:
    """Ссылка из браузера → чистый словарь с нужными полями; мусор — None."""
    if not isinstance(item, dict):
        return None
    kind = str(item.get("kind") or "")
    if kind not in POINTER_KINDS:
        return None
    out: dict = {"kind": kind}
    label = _text(item.get("label") or item.get("name"))
    if label:
        out["label"] = label
    if kind == "layer":
        ident = _text(item.get("id"), 80)
        if not ident:
            return None
        out["id"] = ident
        for key in ("layer_type",):
            if item.get(key):
                out[key] = _text(item.get(key), 40)
        for key in ("start", "end"):
            v = _num(item.get(key))
            if v is not None:
                out[key] = v
        if item.get("track") is not None:
            v = _num(item.get("track"), 0)
            if v is not None:
                out["track"] = int(v)
        return out
    if kind == "marks":  # пометки на кадре (app/frame_marks.py): сама пометка лежит в базе, здесь — её id
        ident = _num(item.get("id"), 0)
        if not ident or ident < 1:
            return None
        out["id"] = int(ident)
        for key in ("number", "count"):
            v = _num(item.get(key), 0)
            if v is not None:
                out[key] = int(v)
        t = _num(item.get("t"))
        if t is not None:
            out["t"] = max(0.0, t)
        return out
    if kind == "moment":
        t = _num(item.get("t"))
        if t is None:
            return None
        out["t"] = max(0.0, t)
        return out
    if kind == "range":
        a, b = _num(item.get("start")), _num(item.get("end"))
        if a is None or b is None:
            return None
        a, b = sorted((max(0.0, a), max(0.0, b)))
        out.update(start=a, end=b)
        sel = item.get("sel")
        if isinstance(sel, dict) and str(sel.get("kind") or "") in ("piece", "insert", "sub", "cam", "mute"):
            idx = _num(sel.get("index"), 0)
            if idx is not None:
                out["sel"] = {"kind": str(sel["kind"]), "index": int(idx)}
        return out
    # area: прямоугольник в пикселях кадра (fw × fh) и момент клипа
    fw, fh = _num(item.get("fw"), 0), _num(item.get("fh"), 0)
    box = [_num(item.get(k), 1) for k in ("x", "y", "w", "h")]
    if not fw or not fh or any(v is None for v in box):
        return None
    x, y, w, h = box  # type: ignore[misc]
    x, y = max(0.0, min(fw, x)), max(0.0, min(fh, y))
    w, h = max(1.0, min(fw - x, w)), max(1.0, min(fh - y, h))
    out.update(x=round(x), y=round(y), w=round(w), h=round(h), fw=int(fw), fh=int(fh))
    t = _num(item.get("t"))
    if t is not None:
        out["t"] = max(0.0, t)
    if item.get("format"):
        out["format"] = _text(item.get("format"), 12)
    return out


def _sec(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def attachment_line(item: dict) -> str:
    """Строка для агента: что показано и точные числа."""
    kind = item["kind"]
    label = f" «{item['label']}»" if item.get("label") else ""
    if kind == "layer":
        bits = [f"layer_id «{item['id']}»"]
        if item.get("layer_type"):
            bits.append(f"тип {item['layer_type']}")
        if item.get("start") is not None and item.get("end") is not None:
            bits.append(f"{_sec(item['start'])}–{_sec(item['end'])} с клипа")
        if item.get("track") is not None:
            bits.append(f"дорожка {item['track']}")
        return f"[Прикреплён слой{label}: {', '.join(bits)} — «этот слой» = он]"
    if kind == "marks":
        at = f", t = {_sec(item['t'])} с" if item.get("t") is not None else ""
        return (f"[Прикреплены пометки на кадре №{item.get('number', '?')} (annotation_id {item['id']}){at} — "
                f"полностью: frame_marks(annotation_id={item['id']})]")
    if kind == "moment":
        return f"[Прикреплён момент клипа: t = {_sec(item['t'])} с — «здесь/в этот момент» = эта секунда клипа]"
    if kind == "range":
        sel = item.get("sel")
        what = f", это {sel['kind']} #{sel['index'] + 1} таймлайна" if sel else ""
        return (f"[Прикреплён отрезок клипа{label}: {_sec(item['start'])}–{_sec(item['end'])} с{what} — "
                f"«тут/этот кусок» = этот отрезок]")
    fw, fh = item["fw"], item["fh"]
    cx, cy = (item["x"] + item["w"] / 2) / fw, (item["y"] + item["h"] / 2) / fh
    at = f", момент t = {_sec(item['t'])} с" if item.get("t") is not None else ""
    return (f"[Прикреплён фрагмент кадра (область): x={item['x']} y={item['y']} w={item['w']} h={item['h']} px "
            f"в кадре {fw}×{fh}; в долях кадра центр x={cx:.3f} y={cy:.3f}, ширина {item['w'] / fw:.3f}, "
            f"высота {item['h'] / fh:.3f} (как x/y слоёв){at} — «вот тут/эта область» = она]")


# --------------------------------------------------------------------------- #
# Указатели открытой монтажки (для MCP)
# --------------------------------------------------------------------------- #


def put(clip_id: int, data: dict) -> dict:
    """Монтажка прислала, что выделено: playhead, выделение, плашки в поле чата."""
    playhead = _num((data or {}).get("playhead"))
    items = [p for p in (clean_pointer(x) for x in ((data or {}).get("items") or [])[:MAX_ITEMS]) if p]
    selection = clean_pointer((data or {}).get("selection"))
    entry = {"clip_id": int(clip_id), "playhead": playhead, "selection": selection, "items": items,
             "playing": bool((data or {}).get("playing")), "at": round(time.time(), 3)}
    with _LOCK:
        _POINTERS[int(clip_id)] = entry
        old = [cid for cid, e in _POINTERS.items() if time.time() - e["at"] > KEEP_SEC]
        for cid in old:
            _POINTERS.pop(cid, None)
    return entry


def get(clip_id: int | None = None) -> dict | None:
    """Указатели клипа; без клипа — монтажки, где владелец указывал последним."""
    with _LOCK:
        if clip_id is not None:
            entry = _POINTERS.get(int(clip_id))
        else:
            entry = max(_POINTERS.values(), key=lambda e: e["at"], default=None)
        if entry and time.time() - entry["at"] > KEEP_SEC:
            entry = None
        return dict(entry) if entry else None


def clear() -> None:
    with _LOCK:
        _POINTERS.clear()


def tool_list() -> list[dict]:
    return [{
        "name": "editor_pointers",
        "title": "Что владелец показывает в монтажке",
        "description": "На что владелец сейчас указывает в открытой монтажке: playhead (секунда клипа), выделенный "
                       "слой/кусок (selection), плашки «показать агенту» в поле чата (items: слой с layer_id, "
                       "момент t, отрезок start–end, область кадра x/y/w/h в px кадра fw×fh). Без clip_id — "
                       "монтажка, где указывали последним. Только чтение.",
        "inputSchema": {"type": "object", "properties": {"clip_id": {"type": "integer"}}},
        "annotations": {"title": "Что владелец показывает в монтажке", "readOnlyHint": True},
    }]


def call(name: str, args: dict) -> dict:
    if name != "editor_pointers":
        return {"ok": False, "error": f"нет инструмента {name}"}
    clip = args.get("clip_id")
    try:
        clip_id = int(clip) if clip not in (None, "") else None
    except (TypeError, ValueError):
        return {"ok": False, "error": "clip_id — число"}
    entry = get(clip_id)
    if entry is None:
        return {"ok": True, "pointers": None,
                "note": "монтажка не открыта или владелец ещё ничего не выделял" + (f" в клипе {clip_id}" if clip_id else "")}
    entry["age_sec"] = round(time.time() - entry.pop("at"), 1)
    entry["lines"] = [attachment_line(p) for p in ([entry["selection"]] if entry.get("selection") else []) + entry["items"]]
    return {"ok": True, "pointers": entry}


# --------------------------------------------------------------------------- #
# Правки агента → открытая монтажка
# --------------------------------------------------------------------------- #


def publish_change(clip_id: Any, tool_name: str, ok: bool, by: str) -> None:
    """Агент поменял клип (мутирующий клиповый инструмент) — монтажка клипа перечитает его сразу."""
    if not ok or not clip_id:
        return
    try:
        from app import agent_tools
        from app import voice_edit_events as EV

        tool = agent_tools.registry().get(tool_name)
        if tool is None or not tool.mutating:
            return
        EV.publish(int(clip_id), "changed", tool=tool_name, by=by)
    except Exception:  # noqa: BLE001 - живое обновление не повод сорвать ход агента
        pass


def publish_assets(asset_id: Any = None) -> None:
    """Новый файл в «Файлах для монтажа» — библиотеки открытых монтажек перечитают список."""
    try:
        from app import voice_edit_events as EV

        EV.publish(EV.GLOBAL_CLIP, "assets", asset_id=asset_id)
    except Exception:  # noqa: BLE001
        pass
