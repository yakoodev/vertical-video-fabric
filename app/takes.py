"""Дубли на таймлайне: у слоя или куска несколько вариантов, в рендер идёт выбранный.

Идея — BananaV takes (GPL: только идея, кода оттуда нет). ИИ предлагает три мема или два титра, владелец переключает
их клавишей T (Shift+T — назад) или стрелками на блоке таймлайна; агент по MCP добавляет варианты (``add_takes``) и
может выбрать сам (``select_take``).

Где лежит. ``render.takes`` в настройках клипа — список групп::

    {"target": "layer", "id": "meme1", "selected": "k2",
     "items": [{"id": "k1", "label": "Котик", "origin": "ai", "content": {...слой без id...}},
               {"id": "k2", "label": "Пёс", "origin": "ai", "content": null}]}

* **Выбранный дубль — это живой слой/кусок** (``content: null``): рендер и монтажка не знают о дублях вообще, правка
  руками или агентом правит выбранный вариант. Остальные лежат целиком в ``content``.
* **Переключение** меняет местами: живое уходит в свой дубль, выбранное становится живым. Слой встаёт на то же место
  (начало, дорожка, группа) с длиной своего варианта; кусок — таймкоды, кадрирование и «шире окна» варианта.
* **Отмена и «Изменения ИИ»** — бесплатно: дубли часть настроек клипа, снимок истории берёт их вместе со слоями, а
  панель «Изменения» показывает смену варианта правкой слоя (``app/ai_changes.py``).
* Группа слоя, которого больше нет, отбрасывается при нормализации; группа куска держится за ``segment_id`` (кусок
  перекопировали — за номер куска ``piece``).
"""

from __future__ import annotations

import json
import re
from typing import Any

TARGETS = ("layer", "piece")
MAX_GROUPS = 40
MAX_TAKES = 8
MAX_LABEL = 60
MAX_NOTE = 200
TAKE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,16}$")
PIECE_FIELDS = ("start_sec", "end_sec", "focus", "fit", "title")
# Что у слоя остаётся от места на таймлайне при смене варианта (вариант несёт только своё содержимое и длину).
LAYER_PLACE = ("start", "track", "parent")


def _line(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _num(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out and out not in (float("inf"), float("-inf")) else None


# --------------------------------------------------------------------------- #
# Нормализация (зовётся из normalize_render_settings)
# --------------------------------------------------------------------------- #


def _clean_layer_content(raw: Any, layer_id: str) -> dict | None:
    if not isinstance(raw, dict):
        return None
    from app.motion import normalize_layers

    clean = normalize_layers([{**raw, "id": layer_id}])
    if not clean:
        return None
    out = dict(clean[0])
    out.pop("id", None)
    return out


def _clean_piece_content(raw: Any) -> dict | None:
    if not isinstance(raw, dict):
        return None
    start, end = _num(raw.get("start_sec")), _num(raw.get("end_sec"))
    if start is None or end is None or start < 0 or end <= start:
        return None
    out: dict = {"start_sec": round(start, 3), "end_sec": round(end, 3)}
    if isinstance(raw.get("focus"), list):
        out["focus"] = [p for p in raw["focus"] if isinstance(p, dict)][:200]
    if "fit" in raw and (raw.get("fit") is None or isinstance(raw.get("fit"), (dict, int, float))):
        out["fit"] = raw.get("fit")
    if isinstance(raw.get("title"), str) and raw["title"].strip():
        out["title"] = raw["title"].strip()[:100]
    return out


def _clean_group(raw: Any, layer_ids: set[str] | None) -> dict | None:
    if not isinstance(raw, dict) or raw.get("target") not in TARGETS:
        return None
    target = raw["target"]
    if target == "layer":
        gid: Any = _line(raw.get("id"), 32)
        if not gid or (layer_ids is not None and gid not in layer_ids):
            return None
    else:
        try:
            gid = int(raw.get("id"))
        except (TypeError, ValueError):
            return None
    items: list[dict] = []
    seen: set[str] = set()
    selected = str(raw.get("selected") or "")
    for item in (raw.get("items") or [])[:MAX_TAKES] if isinstance(raw.get("items"), list) else []:
        if not isinstance(item, dict):
            continue
        tid = str(item.get("id") or "")
        if not TAKE_ID_RE.match(tid) or tid in seen:
            continue
        content = item.get("content")
        if content is not None:
            content = _clean_layer_content(content, gid) if target == "layer" else _clean_piece_content(content)
            if content is None:
                continue
        seen.add(tid)
        entry = {"id": tid, "label": _line(item.get("label"), MAX_LABEL) or tid, "content": content}
        for key, limit in (("origin", 20), ("note", MAX_NOTE)):
            if item.get(key):
                entry[key] = _line(item.get(key), limit)
        items.append(entry)
    live = [i for i in items if i["content"] is None]
    if selected not in {i["id"] for i in live}:
        selected = live[0]["id"] if live else ""
    if not selected:
        return None  # без живого варианта группа бессмысленна: живое — это слой/кусок клипа
    # Живой ровно один — выбранный; другие «пустые» (битые) не держим.
    items = [i for i in items if i["content"] is not None or i["id"] == selected]
    if len(items) < 2:
        return None
    group = {"target": target, "id": gid, "selected": selected, "items": items}
    if target == "piece":
        try:
            group["piece"] = max(0, int(raw.get("piece") or 0))
        except (TypeError, ValueError):
            group["piece"] = 0
    return group


def normalize_takes(raw: Any, layers: list[dict] | None = None) -> list[dict]:
    """Группы дублей в каноническом виде; ``layers`` — слои клипа (группа пропавшего слоя отбрасывается)."""
    if not raw or not isinstance(raw, list):
        return []
    layer_ids = {str(l.get("id")) for l in layers if isinstance(l, dict)} if layers is not None else None
    out: list[dict] = []
    keys: set[tuple] = set()
    for item in raw[:MAX_GROUPS]:
        group = _clean_group(item, layer_ids)
        if group is None or (group["target"], group["id"]) in keys:
            continue
        keys.add((group["target"], group["id"]))
        out.append(group)
    return out


# --------------------------------------------------------------------------- #
# Чтение
# --------------------------------------------------------------------------- #


def groups_of(render: dict) -> list[dict]:
    return [dict(g) for g in render.get("takes") or [] if isinstance(g, dict)]


def group_key(group: dict) -> str:
    return f"{group['target']}:{group['id']}"


def find_group(groups: list[dict], target: str, gid: Any) -> dict | None:
    want = str(gid)
    return next((g for g in groups if g["target"] == target and str(g["id"]) == want), None)


def piece_index(group: dict, pieces: list[dict]) -> int | None:
    """Номер куска группы в клипе сейчас: по ``segment_id``, кусок перекопировали — по сохранённому номеру."""
    for i, piece in enumerate(pieces):
        if str(piece.get("segment_id")) == str(group["id"]):
            return i
    return None


def _layer_summary(layer: dict) -> str:
    props = layer.get("props") if isinstance(layer.get("props"), dict) else {}
    text = " ".join(str(props.get("text") or props.get("title") or "").split())
    bits = [str(layer.get("type") or "слой")]
    if text:
        bits.append(f"«{text[:40]}»")
    if props.get("asset_id") not in (None, ""):
        bits.append(f"файл {props['asset_id']}")
    start, end = _num(layer.get("start")), _num(layer.get("end"))
    if start is not None and end is not None:
        bits.append(f"{end - start:.1f} с")
    return ", ".join(bits)


def _piece_summary(content: dict) -> str:
    return f"{content['start_sec']:.1f}–{content['end_sec']:.1f} с исходника"


def view(store: Any, clip_plan_id: int) -> dict:
    """Все группы дублей клипа для монтажки и агента: где стоят, какой выбран, что в каждом."""
    from app.clip_settings import normalize_render_settings
    from app.tool_core import clip_timeline

    timeline = clip_timeline(store, int(clip_plan_id))
    render = timeline["render"] if isinstance(timeline.get("render"), dict) else normalize_render_settings({})
    layers = {str(l.get("id")): l for l in render.get("layers") or [] if isinstance(l, dict)}
    pieces = timeline["pieces"]
    out = []
    for group in groups_of(render):
        entry: dict = {"key": group_key(group), "target": group["target"], "id": group["id"],
                       "selected": group["selected"], "count": len(group["items"])}
        if group["target"] == "layer":
            live = layers.get(str(group["id"]))
            if live is None:
                continue
            entry.update(t0=live.get("start"), t1=live.get("end"))
            live_summary = _layer_summary(live)
        else:
            index = piece_index(group, pieces)
            entry["piece"] = index
            entry["lost"] = index is None
            if index is not None:
                entry.update(t0=pieces[index]["clip_start"], t1=pieces[index]["clip_end"])
                live_summary = _piece_summary(pieces[index])
            else:
                live_summary = "кусок убран из клипа"
        items = []
        for n, item in enumerate(group["items"]):
            selected = item["id"] == group["selected"]
            content = item["content"]
            summary = live_summary if selected else (
                _layer_summary(content) if group["target"] == "layer" else _piece_summary(content))
            row = {"id": item["id"], "n": n + 1, "label": item["label"], "selected": selected, "summary": summary}
            for key in ("origin", "note"):
                if item.get(key):
                    row[key] = item[key]
            items.append(row)
        entry["items"] = items
        entry["index"] = next(i for i, it in enumerate(items) if it["selected"])
        out.append(entry)
    return {"clip_id": int(clip_plan_id), "groups": out}


def prompt_block(store: Any, clip_plan_id: int) -> str:
    """Коротко для ИИ-монтажёра: где есть дубли и какой выбран."""
    try:
        groups = view(store, clip_plan_id)["groups"]
    except Exception:  # noqa: BLE001 - контекст — удобство
        return ""
    if not groups:
        return ""
    lines = ["Дубли (варианты) в клипе — в рендер идёт выбранный; переключить select_take, добавить add_takes:"]
    for g in groups[:12]:
        where = f"слой {g['id']}" if g["target"] == "layer" else f"кусок {g.get('piece')}"
        names = ", ".join(f"{'▶' if i['selected'] else ''}{i['id']} «{i['label']}»" for i in g["items"])
        lines.append(f"• {where}: {names}")
    return "\n".join(lines)


def fingerprint_group(group: dict | None) -> str:
    return json.dumps(group, ensure_ascii=False, sort_keys=True, default=str) if group else ""


def next_take_id(group: dict) -> str:
    taken = {i["id"] for i in group["items"]}
    n = len(group["items"]) + 1
    while f"k{n}" in taken:
        n += 1
    return f"k{n}"


# --------------------------------------------------------------------------- #
# Смена варианта (общая для инструментов и HTTP)
# --------------------------------------------------------------------------- #


def layer_content(layer: dict) -> dict:
    return {k: v for k, v in layer.items() if k != "id"}


def placed_layer(live: dict, content: dict) -> dict:
    """Вариант на месте живого слоя: то же начало, дорожка и группа, длина — своя."""
    start, end = _num(content.get("start")), _num(content.get("end"))
    length = (end - start) if start is not None and end is not None and end > start else None
    out = {**content, "id": live["id"]}
    for key in LAYER_PLACE:
        if key in live:
            out[key] = live[key]
        else:
            out.pop(key, None)
    live_start = _num(live.get("start")) or 0.0
    if length is not None:
        out["end"] = round(live_start + length, 3)
    return out


def swap_layer(render: dict, group: dict, take_id: str) -> tuple[dict, dict]:
    """Новые настройки (слой = вариант ``take_id``, живое — в свой дубль) и новая группа."""
    layers = [dict(l) for l in render.get("layers") or [] if isinstance(l, dict)]
    index = next((i for i, l in enumerate(layers) if str(l.get("id")) == str(group["id"])), None)
    if index is None:
        raise KeyError(f"слоя {group['id']} нет в клипе")
    target = next((i for i in group["items"] if i["id"] == take_id), None)
    if target is None:
        raise KeyError(f"нет дубля {take_id}")
    if take_id == group["selected"]:
        return render, group
    live = layers[index]
    items = []
    for item in group["items"]:
        if item["id"] == group["selected"]:
            item = {**item, "content": layer_content(live)}
        elif item["id"] == take_id:
            item = {**item, "content": None}
        items.append(item)
    layers[index] = placed_layer(live, target["content"])
    new_group = {**group, "selected": take_id, "items": items}
    return {**render, "layers": layers, "takes": _replace(render, new_group)}, new_group


def _replace(render: dict, group: dict) -> list[dict]:
    groups = groups_of(render)
    for i, g in enumerate(groups):
        if g["target"] == group["target"] and str(g["id"]) == str(group["id"]):
            groups[i] = group
            return groups
    return [*groups, group]


def replace_group(render: dict, group: dict | None, *, drop: tuple[str, Any] | None = None) -> dict:
    """Настройки с группой ``group`` на её месте (или новой в конце); ``drop`` — убрать группу (target, id)."""
    groups = groups_of(render)
    if drop is not None:
        groups = [g for g in groups if not (g["target"] == drop[0] and str(g["id"]) == str(drop[1]))]
    if group is not None:
        groups = [g for g in groups if not (g["target"] == group["target"] and str(g["id"]) == str(group["id"]))]
        groups.append(group)
    return {**render, "takes": groups}


def piece_content(piece: dict) -> dict:
    """Кусок клипа (``export_spec``/``clip_timeline``) → содержимое дубля."""
    out = {"start_sec": round(float(piece["start_sec"]), 3), "end_sec": round(float(piece["end_sec"]), 3),
           "focus": list(piece.get("focus") or []), "fit": piece.get("fit")}
    if piece.get("title"):
        out["title"] = str(piece["title"])[:100]
    return out
