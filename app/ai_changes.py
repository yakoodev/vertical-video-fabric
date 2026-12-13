"""Панель «Изменения»: что сделал ИИ с клипом с точки возврата — принять, откатить всё или по одному.

Идея WeftCut (MIT, ``docs/mcp.md`` — Agent editing): любая серия правок агента начинается с точки возврата, а монтажка
показывает добавлено / убрано / изменено. Своего механизма отмены тут нет — всё на ``app/clip_history.py``:

* **Точка возврата.** ``clip_history.snapshot(..., origin=…)`` у ИИ-путей (ИИ-монтаж, голосовые команды, ассистент
  в чате клипа, ИИ-монтажёр, инструменты по MCP) зовёт ``record``: первый снимок открывает сессию с состоянием клипа
  ДО правки (``before``), следующие правки ИИ, пока сессию не приняли и не откатили, — шаги той же сессии.
* **Что изменилось** считается вживую: ``before`` против клипа сейчас (``diff``) — слои, куски, субтитры, настройки
  рендера, название. Отменили правку Ctrl+Z — она пропадает из списка; ничего не осталось — сессия закрывается сама.
* **После шага ИИ** (``touch``) запоминается отпечаток клипа: если потом клип правили руками, панель предупреждает —
  «Откатить всё» уберёт и эти правки.
* **Откат** — через ``clip_history.restore`` и сам кладёт снимок в историю: Ctrl+Z возвращает откаченное.
  По одному: слой и настройка — по одному, куски и субтитры — целиком (их правки связаны: субтитры едут за кусками).
"""

from __future__ import annotations

import difflib
import hashlib
import json
from typing import Any

ORIGINS = {
    "montage": "ИИ-монтаж",
    "voice": "Голос",
    "chat": "Ассистент",
    "agent": "ИИ-монтажёр",
    "mcp": "Агент по MCP",
}
OPEN = "open"
MAX_STEPS = 60
MAX_SUB_ITEMS = 12
# Служебные поля настроек: не правки монтажа. Дубли (app/takes.py) — часть своего слоя или куска: смена варианта
# видна правкой слоя, откат слоя возвращает и его дубли.
_SKIP_RENDER = {"layers", "locks", "overrides", "takes"}
_META = {"title": "Название", "description": "Описание", "notes": "Заметки"}
_SETTING_RU = {
    "transition": "Переход", "subs_on": "Субтитры вкл.", "inserts": "Вставки", "camera": "Камера",
    "music": "Музыка", "zoom": "Наезды", "look": "Вид", "cover": "Обложка", "audio": "Звук", "speed": "Скорость",
    "framing": "Кадрирование", "subtitle_profile_id": "Стиль субтитров", "banner_id": "Баннер", "crop": "Обрезка",
    "end_screen": "Концовка", "background": "Фон", "layout": "Раскладка",
}


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def fingerprint(state: dict) -> str:
    return hashlib.sha256(_dumps(state).encode()).hexdigest()


def _row(store: Any, session_id: int) -> dict | None:
    row = store.db.query_one("SELECT * FROM clip_ai_sessions WHERE id = ?", (int(session_id),))
    return dict(row) if row else None


def open_session(store: Any, clip_plan_id: int) -> dict | None:
    row = store.db.query_one(
        "SELECT * FROM clip_ai_sessions WHERE clip_plan_id = ? AND status = ? ORDER BY id DESC LIMIT 1",
        (int(clip_plan_id), OPEN))
    return dict(row) if row else None


# --------------------------------------------------------------------------- запись


def record(store: Any, clip_plan_id: int, label: str, origin: str, before: dict | None) -> int | None:
    """Правка ИИ вот-вот начнётся: открыть сессию с точкой возврата ``before`` или добавить шаг к открытой.
    Ошибка записи не мешает правке (панель — удобство)."""
    try:
        return _record(store, int(clip_plan_id), str(label or ""), str(origin or "agent"), before)
    except Exception:  # noqa: BLE001
        return None


def _record(store: Any, clip_plan_id: int, label: str, origin: str, before: dict | None) -> int | None:
    if before is None:
        from app.clip_history import capture

        before = capture(store, clip_plan_id)
    step = {"label": label[:120], "origin": origin}
    with store.db.transaction():
        session = open_session(store, clip_plan_id)
        if session is not None:
            steps = json.loads(session["steps_json"] or "[]")
            if not steps or steps[-1] != step:
                steps = [*steps, step][-MAX_STEPS:]
            mixed = int(session["mixed"] or 0)
            if session["after_fp"] and fingerprint(before) != session["after_fp"]:
                mixed = 1  # между шагами ИИ клип правили руками
            store.db.execute(
                "UPDATE clip_ai_sessions SET steps_json = ?, mixed = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (_dumps(steps), mixed, session["id"]))
            return int(session["id"])
        cur = store.db.execute(
            "INSERT INTO clip_ai_sessions (clip_plan_id, origin, label, steps_json, before_json) VALUES (?, ?, ?, ?, ?)",
            (clip_plan_id, origin, label[:120], _dumps([step]), _dumps(before)))
        return int(cur.lastrowid)


def touch(store: Any, clip_plan_id: int) -> None:
    """Шаг ИИ закончился: запомнить, каким он оставил клип (чтобы потом узнать ручные правки поверх)."""
    try:
        session = open_session(store, int(clip_plan_id))
        if session is None:
            return
        from app.clip_history import capture

        store.db.execute(
            "UPDATE clip_ai_sessions SET after_fp = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (fingerprint(capture(store, int(clip_plan_id))), session["id"]))
    except Exception:  # noqa: BLE001
        pass


# --------------------------------------------------------------------------- что изменилось


def _layer_label(layer: dict) -> str:
    props = layer.get("props") if isinstance(layer.get("props"), dict) else {}
    name = str(layer.get("name") or "").strip()
    text = " ".join(str(props.get("text") or props.get("title") or "").split())
    kind = str(layer.get("type") or "слой")
    if name:
        return f"{name} ({kind})"
    return f"«{text[:32]}» ({kind})" if text else f"{kind} {layer.get('id')}"


def _num(value: Any) -> float | None:
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def _takes_map(render: dict, target: str) -> dict[str, dict]:
    """Группы дублей (app/takes.py) одного вида: {id: группа}."""
    return {str(g.get("id")): g for g in render.get("takes") or []
            if isinstance(g, dict) and g.get("target") == target}


def _takes_detail(old: dict | None, new: dict | None) -> str:
    if old == new:
        return ""
    if not old:
        return f"дубли: {len((new or {}).get('items') or [])} вар."
    if not new:
        return "дубли убраны"
    if old.get("selected") != new.get("selected"):
        label = next((i.get("label") for i in new.get("items") or [] if i.get("id") == new.get("selected")), "")
        return f"выбран дубль «{label}»" if label else "выбран другой дубль"
    return f"дубли: {len(new.get('items') or [])} вар."


def _layer_items(old: list, new: list, old_takes: dict | None = None, new_takes: dict | None = None) -> list[dict]:
    from app.human_edits import changed_paths, path_title

    def by_id(layers: Any) -> dict[str, dict]:
        return {str(l.get("id")): l for l in layers or [] if isinstance(l, dict) and l.get("id") is not None}

    a, b = by_id(old), by_id(new)
    old_takes, new_takes = old_takes or {}, new_takes or {}
    items: list[dict] = []
    for lid, layer in b.items():
        base = {"group": "layers", "key": f"layer:{lid}", "revert_key": f"layer:{lid}", "revertable": True,
                "t0": _num(layer.get("start")), "t1": _num(layer.get("end"))}
        takes = _takes_detail(old_takes.get(lid), new_takes.get(lid))
        if lid not in a:
            items.append({**base, "change": "added", "label": _layer_label(layer), **({"detail": takes} if takes else {})})
        elif a[lid] != layer or takes:
            paths = changed_paths(a[lid], layer) if a[lid] != layer else []
            detail = ", ".join(dict.fromkeys(path_title(p) for p in paths[:6])) if paths else (
                "" if takes else "порядок или служебные поля")
            detail = takes if not detail else (f"{takes}: {detail}" if takes else detail)
            items.append({**base, "change": "changed", "label": _layer_label(layer), "detail": detail})
    order_a = [i for i in a if i in b]
    order_b = [i for i in b if i in a]
    for lid, layer in a.items():
        if lid not in b:
            items.append({"group": "layers", "key": f"layer:{lid}", "revert_key": f"layer:{lid}", "revertable": True,
                          "change": "removed", "label": _layer_label(layer),
                          "t0": _num(layer.get("start")), "t1": _num(layer.get("end"))})
    if order_a != order_b and not any(i["change"] == "changed" for i in items):
        items.append({"group": "layers", "key": "layers:order", "revert_key": "layers:order", "revertable": True,
                      "change": "changed", "label": "Порядок слоёв"})
    return items


def _piece_items(old: list, new: list) -> list[dict]:
    def span(p: dict) -> tuple[float, float]:
        return round(float(p.get("start_sec") or 0), 2), round(float(p.get("end_sec") or 0), 2)

    def label(p: dict) -> str:
        a, b = span(p)
        title = str(p.get("title") or "").strip()
        return f"{title + ' · ' if title else ''}{a:.1f}–{b:.1f} с исходника"

    def clip_times(pieces: list) -> list[tuple[float, float]]:
        out, t = [], 0.0
        for p in pieces:
            a, b = span(p)
            out.append((round(t, 2), round(t + max(0.0, b - a), 2)))
            t += max(0.0, b - a)
        return out

    old_ids = {p.get("segment_id"): p for p in old if p.get("segment_id") is not None}
    new_ids = {p.get("segment_id") for p in new if p.get("segment_id") is not None}
    items: list[dict] = []
    base = {"group": "pieces", "revert_key": "pieces", "revertable": True}
    for i, (p, (t0, t1)) in enumerate(zip(new, clip_times(new))):
        sid = p.get("segment_id")
        prev = old_ids.get(sid)
        if prev is None:
            items.append({**base, "key": f"piece:new:{i}", "change": "added", "label": label(p), "t0": t0, "t1": t1})
        elif span(prev) != span(p):
            items.append({**base, "key": f"piece:{sid}", "change": "changed", "label": label(p), "t0": t0, "t1": t1,
                          "detail": f"было {span(prev)[0]:.1f}–{span(prev)[1]:.1f} с"})
    for sid, p in old_ids.items():
        if sid not in new_ids:
            items.append({**base, "key": f"piece:{sid}", "change": "removed", "label": label(p)})
    for p in old:
        if p.get("segment_id") is None and not any(span(p) == span(q) for q in new):
            items.append({**base, "key": f"piece:old:{span(p)}", "change": "removed", "label": label(p)})
    if not items and [p.get("segment_id") for p in old] != [p.get("segment_id") for p in new]:
        items.append({**base, "key": "pieces:order", "change": "changed", "label": "Порядок кусков"})
    return items


def _sub_items(old: dict | None, new: dict | None) -> list[dict]:
    def lines(payload: dict | None) -> list[dict]:
        return [l for l in (payload or {}).get("lines") or [] if isinstance(l, dict)]

    a, b = lines(old), lines(new)
    base = {"group": "subtitles", "revert_key": "subtitles", "revertable": True}
    if not a and not b:
        return [] if (old or None) == (new or None) else [{**base, "key": "subs", "change": "changed",
                                                           "label": "Субтитры (служебные поля)"}]
    if not a or not b:
        return [{**base, "key": "subs", "change": "added" if b else "removed",
                 "label": f"Субтитры: {len(b or a)} строк"}]
    ta = [" ".join(str(l.get("text") or "").split()) for l in a]
    tb = [" ".join(str(l.get("text") or "").split()) for l in b]
    items: list[dict] = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=ta, b=tb, autojunk=False).get_opcodes():
        if op == "equal":
            for i, j in zip(range(i1, i2), range(j1, j2)):
                if (_num(a[i].get("start")), _num(a[i].get("end"))) != (_num(b[j].get("start")), _num(b[j].get("end"))):
                    items.append({**base, "key": f"sub:{j}", "change": "changed", "label": f"«{tb[j][:48]}»",
                                  "detail": "время строки", "t0": _num(b[j].get("start")), "t1": _num(b[j].get("end"))})
            continue
        if op in ("replace", "insert"):
            for j in range(j1, j2):
                items.append({**base, "key": f"sub:{j}", "change": "changed" if op == "replace" else "added",
                              "label": f"«{tb[j][:48]}»", "t0": _num(b[j].get("start")), "t1": _num(b[j].get("end")),
                              **({"detail": "было «" + " / ".join(ta[i1:i2])[:60] + "»"} if op == "replace" else {})})
        if op == "delete":
            for i in range(i1, i2):
                items.append({**base, "key": f"sub:del:{i}", "change": "removed", "label": f"«{ta[i][:48]}»"})
    if not items and _dumps(old) != _dumps(new):
        items.append({**base, "key": "subs", "change": "changed", "label": "Субтитры: слова и стиль"})
    if len(items) > MAX_SUB_ITEMS:
        rest = len(items) - MAX_SUB_ITEMS + 1
        items = items[:MAX_SUB_ITEMS - 1] + [{**base, "key": "subs:more", "change": "changed",
                                              "label": f"…и ещё {rest} строк субтитров"}]
    return items


def diff(before: dict, after: dict) -> list[dict]:
    """Состояния ``clip_history.capture`` → список правок для панели (по группам)."""
    old_spec, new_spec = dict(before.get("spec") or {}), dict(after.get("spec") or {})
    old_render = old_spec.get("render") if isinstance(old_spec.get("render"), dict) else {}
    new_render = new_spec.get("render") if isinstance(new_spec.get("render"), dict) else {}
    items = _layer_items(old_render.get("layers") or [], new_render.get("layers") or [],
                         _takes_map(old_render, "layer"), _takes_map(new_render, "layer"))
    pieces = _piece_items(list(old_spec.get("pieces") or []), list(new_spec.get("pieces") or []))
    old_pt, new_pt = _takes_map(old_render, "piece"), _takes_map(new_render, "piece")
    if old_pt != new_pt and not pieces:
        # Дубли кусков без правки самих кусков (агент предложил варианты): откат — вместе с кусками.
        details = [d for d in (_takes_detail(old_pt.get(k), new_pt.get(k)) for k in dict.fromkeys([*old_pt, *new_pt])) if d]
        pieces = [{"group": "pieces", "key": "pieces:takes", "revert_key": "pieces", "revertable": True,
                   "change": "changed", "label": "Дубли кусков", "detail": "; ".join(details)[:120]}]
    items += pieces
    if "subtitles" in before or "subtitles" in after:
        items += _sub_items(before.get("subtitles"), after.get("subtitles"))
    for key in sorted((set(old_render) | set(new_render)) - _SKIP_RENDER):
        a, b = old_render.get(key), new_render.get(key)
        if _dumps(a) != _dumps(b):
            change = "added" if a in (None, [], {}, "") else "removed" if b in (None, [], {}, "") else "changed"
            items.append({"group": "settings", "key": f"set:{key}", "revert_key": f"set:{key}", "revertable": True,
                          "change": change, "label": _SETTING_RU.get(key, key)})
    for key, title in _META.items():
        if old_spec.get(key) != new_spec.get(key) and (key in old_spec or key in new_spec):
            items.append({"group": "meta", "key": f"meta:{key}", "revert_key": f"meta:{key}", "revertable": True,
                          "change": "changed", "label": title, "detail": str(new_spec.get(key) or "")[:80]})
    return items


# --------------------------------------------------------------------------- панель


def _view(session: dict, items: list[dict], current_fp: str) -> dict:
    steps = json.loads(session["steps_json"] or "[]")
    origins = list(dict.fromkeys(s.get("origin") for s in steps if s.get("origin")))
    after_fp = session["after_fp"] or ""
    counts = {k: sum(1 for i in items if i["change"] == k) for k in ("added", "removed", "changed")}
    return {
        "id": int(session["id"]), "origin": session["origin"], "label": session["label"],
        "origins": [{"id": o, "title": ORIGINS.get(o, o)} for o in origins],
        "steps": steps, "created_at": session["created_at"], "updated_at": session["updated_at"],
        "mixed": bool(session["mixed"]) or bool(after_fp and after_fp != current_fp),
        "counts": counts, "items": items,
    }


def changes(store: Any, clip_plan_id: int) -> dict:
    """Открытая сессия ИИ этого клипа и что она изменила. Пусто (всё отменено) — сессия закрывается сама."""
    from app.clip_history import capture

    store.get_clip_plan(int(clip_plan_id), include_segments=False)
    session = open_session(store, clip_plan_id)
    if session is None:
        return {"session": None}
    current = capture(store, int(clip_plan_id))
    items = diff(json.loads(session["before_json"]), current)
    if not items:
        _close(store, int(session["id"]), "empty")
        return {"session": None}
    return {"session": _view(session, items, fingerprint(current))}


def _close(store: Any, session_id: int, status: str) -> None:
    store.db.execute("UPDATE clip_ai_sessions SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                     (status, int(session_id)))


def _own_open(store: Any, clip_plan_id: int, session_id: int | None) -> dict:
    session = open_session(store, int(clip_plan_id))
    if session is None or (session_id is not None and int(session["id"]) != int(session_id)):
        raise KeyError("нет открытых изменений ИИ (их уже приняли или откатили)")
    return session


def accept(store: Any, clip_plan_id: int, session_id: int | None = None) -> dict:
    session = _own_open(store, clip_plan_id, session_id)
    _close(store, int(session["id"]), "accepted")
    return {"ok": True, "session_id": int(session["id"]), "status": "accepted"}


def _patched(before: dict, current: dict, key: str) -> dict:
    """Текущее состояние, где правка ``key`` возвращена к точке возврата."""
    state = json.loads(_dumps(current))
    spec = state.setdefault("spec", {})
    old_spec = before.get("spec") or {}
    render = spec.get("render") if isinstance(spec.get("render"), dict) else {}
    spec["render"] = render
    old_render = old_spec.get("render") if isinstance(old_spec.get("render"), dict) else {}
    if key.startswith("layer:"):
        lid = key.split(":", 1)[1]
        layers = [l for l in render.get("layers") or [] if isinstance(l, dict)]
        old_layers = [l for l in old_render.get("layers") or [] if isinstance(l, dict)]
        old = next((l for l in old_layers if str(l.get("id")) == lid), None)
        index = next((i for i, l in enumerate(layers) if str(l.get("id")) == lid), None)
        if old is None and index is not None:
            layers.pop(index)  # добавлено ИИ — убрать
        elif old is not None and index is not None:
            layers[index] = old  # изменено — вернуть как было
        elif old is not None:
            # убрано ИИ — вернуть на прежнее место среди тех, что остались
            before_ids = [str(l.get("id")) for l in old_layers]
            pos = before_ids.index(lid)
            prev_ids = set(before_ids[:pos])
            at = max((i + 1 for i, l in enumerate(layers) if str(l.get("id")) in prev_ids), default=0)
            layers.insert(at, old)
        else:
            raise KeyError(f"слоя {lid} нет ни в клипе, ни в точке возврата")
        render["layers"] = layers
        _restore_takes(render, old_render, "layer", lid)
    elif key == "layers:order":
        rank = {str(l.get("id")): i for i, l in enumerate(old_render.get("layers") or []) if isinstance(l, dict)}
        render["layers"] = sorted(render.get("layers") or [], key=lambda l: rank.get(str(l.get("id")), len(rank)))
    elif key == "pieces":
        spec["pieces"] = old_spec.get("pieces") or []
        _restore_takes(render, old_render, "piece", None)
    elif key == "subtitles":
        state["subtitles"] = before.get("subtitles")
    elif key.startswith("set:"):
        name = key.split(":", 1)[1]
        if name in old_render:
            render[name] = old_render[name]
        else:
            render.pop(name, None)
    elif key.startswith("meta:"):
        name = key.split(":", 1)[1]
        if name not in _META:
            raise KeyError(f"неизвестная правка: {key}")
        spec[name] = old_spec.get(name, "")
    else:
        raise KeyError(f"неизвестная правка: {key}")
    return state


def _restore_takes(render: dict, old_render: dict, target: str, gid: str | None) -> None:
    """Дубли слоя ``gid`` (или все дубли кусков) — как в точке возврата: вариант и его дубли откатываются вместе."""
    def mine(g: Any) -> bool:
        return isinstance(g, dict) and g.get("target") == target and (gid is None or str(g.get("id")) == gid)

    groups = [g for g in render.get("takes") or [] if not mine(g)]
    groups += [g for g in old_render.get("takes") or [] if mine(g)]
    if groups:
        render["takes"] = groups
    else:
        render.pop("takes", None)


def revert(store: Any, clip_plan_id: int, session_id: int | None = None, key: str | None = None) -> dict:
    """Откатить всё (``key`` не задан) или одну правку. Прежнее состояние — в историю: Ctrl+Z вернёт откаченное."""
    from app.clip_history import capture, restore, snapshot

    clip_plan_id = int(clip_plan_id)
    session = _own_open(store, clip_plan_id, session_id)
    before = json.loads(session["before_json"])
    current = capture(store, clip_plan_id)
    if key:
        if not any(i["revert_key"] == key for i in diff(before, current)):
            raise KeyError("этой правки уже нет — список устарел, обнови")
        target = _patched(before, current, key)
        label = f"Откат правки ИИ: {key}"
    else:
        target = before
        label = "Откат изменений ИИ"
    with store.db.transaction():
        snapshot(store, clip_plan_id, label)
        fresh, changed = restore(store, clip_plan_id, target)
        if not key:
            _close(store, int(session["id"]), "reverted")
    out = changes(store, clip_plan_id)
    return {"ok": True, "spec": fresh, "changes": changed, "session": out.get("session"),
            "status": "reverted" if not key else ("open" if out.get("session") else "empty")}
