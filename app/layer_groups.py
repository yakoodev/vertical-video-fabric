"""Группы моушн-слоёв: сгруппировать и разгруппировать (инструменты ИИ-монтажёра ``group_layers``/``ungroup_layers``).

Зеркало ``frontend/src/motion/groupedit.ts`` (редактор). Группа — слой ``group``: сама не рисуется, двигает своих
детей (слои с ``parent`` = id группы) общим трансформом — позиция, масштаб, поворот, прозрачность, ключи, вход и
выход, петли (``frontend/src/motion/groups.ts``). Точка группы — её x/y: вокруг неё масштаб и поворот; в покое
(scale 1, rotation 0, без ключей) дети стоят там, где стояли, ключи x/y группы двигают её от точки покоя.
"""

from __future__ import annotations

import math
from typing import Any

from app import motion
from app.tool_core import _current_render, _layers_of, _save_render, Tool, ToolContext, ToolError, _obj

NOT_GROUPABLE = ("audio", "transition")
MAX_DEPTH = 8


def _num(value: Any, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def group_chain(layer: dict, layers: list[dict]) -> list[dict]:
    """Группы над слоем, от внешней к внутренней (как groupChain в groups.ts)."""
    by_id = {str(l.get("id")): l for l in layers}
    out: list[dict] = []
    seen = {str(layer.get("id"))}
    cur = layer
    while cur.get("parent") and len(out) < MAX_DEPTH:
        parent = by_id.get(str(cur["parent"]))
        if not parent or parent.get("type") != "group" or str(parent.get("id")) in seen:
            break
        seen.add(str(parent["id"]))
        out.insert(0, parent)
        cur = parent
    return out


def group_layers(layers: list[dict], ids: list[str], group_id: str, name: str = "") -> tuple[list[dict], dict | None]:
    """Сгруппировать слои ``ids``: группа на время всех, точка — средний центр, дорожка — верхняя из их, в списке —
    сразу за последним (рисуется там, где был верхний). Все слои из одной группы — новая ложится в неё же."""
    want = {str(i) for i in ids}
    members = [l for l in layers if str(l.get("id")) in want and l.get("type") not in NOT_GROUPABLE]
    if len(members) < 2:
        return layers, None
    parents = {str(l.get("parent") or "") for l in members}
    parent = next(iter(parents)) if len(parents) == 1 else ""
    group: dict = {
        "id": group_id, "type": "group", "name": name or "Группа",
        "start": round(min(_num(l.get("start"), 0) for l in members), 3),
        "end": round(max(_num(l.get("end"), 0) for l in members), 3),
        "track": max(int(_num(l.get("track"), 0)) for l in members),
        "x": round(sum(_num(l.get("x"), 0.5) for l in members) / len(members), 4),
        "y": round(sum(_num(l.get("y"), 0.5) for l in members) / len(members), 4),
        "props": {},
    }
    if parent:
        group["parent"] = parent
    picked = {id(m) for m in members}
    last = max(i for i, l in enumerate(layers) if id(l) in picked)
    out: list[dict] = []
    for index, layer in enumerate(layers):
        out.append({**layer, "parent": group_id} if id(layer) in picked else layer)
        if index == last:
            out.append(group)
    return out, group


def _interp(points: list[dict] | None, t: float, fallback: float) -> float:
    """Значение ключей в момент t — для смешивания осей при повороте (ease не важен: точки берутся в ключах)."""
    pts = sorted(points or [], key=lambda p: p["t"])
    if not pts:
        return fallback
    if t <= pts[0]["t"]:
        return pts[0]["v"]
    for a, b in zip(pts, pts[1:]):
        if a["t"] <= t < b["t"]:
            span = b["t"] - a["t"]
            return a["v"] + (b["v"] - a["v"]) * ((t - a["t"]) / span if span > 0 else 1)
    return pts[-1]["v"]


def ungroup_layer(layers: list[dict], group_id: str, ref: tuple[float, float] = (1080.0, 1920.0)) -> tuple[list[dict], list[str]]:
    """Разгруппировать: масштаб, поворот и прозрачность группы в покое запекаются в детей (база и ключи), дети
    переходят в группу уровнем выше. Ключи, вход/выход и петли самой группы теряются — их список во втором ответе."""
    group = next((l for l in layers if str(l.get("id")) == group_id and l.get("type") == "group"), None)
    if group is None:
        return layers, []
    s = _num(group.get("scale"), 1)
    rot = _num(group.get("rotation"), 0)
    op = _num(group.get("opacity"), 1)
    gx, gy = _num(group.get("x"), 0.5), _num(group.get("y"), 0.5)
    w, h = ref
    a = math.radians(rot)
    cos, sin = s * math.cos(a), s * math.sin(a)

    def move(x: float, y: float) -> tuple[float, float]:
        dx, dy = (x - gx) * w, (y - gy) * h
        return gx + (cos * dx - sin * dy) / w, gy + (sin * dx + cos * dy) / h

    def path(p: dict | None) -> dict:
        """Путь дугой (bend) поворот и масштаб не меняют; ручки Безье — векторы, их ведёт та же матрица."""
        if not p:
            return {}
        out = {"bend": p["bend"]} if p.get("bend") else {}
        if p.get("handles"):
            zx, zy = move(0, 0)
            ox, oy = move(p["handles"][0], p["handles"][1])
            ix, iy = move(p["handles"][2], p["handles"][3])
            out["handles"] = [round(v, 4) for v in (ox - zx, oy - zy, ix - zx, iy - zy)]
        return out

    lost = []
    if any((group.get("keys") or {}).values()):
        lost.append("ключи группы")
    for side, label in (("in", "вход группы"), ("out", "выход группы")):
        if isinstance(group.get(side), dict) and group[side].get("type") not in (None, "none"):
            lost.append(label)
    loops = group.get("loop") if isinstance(group.get("loop"), list) else [group.get("loop")]
    if any(isinstance(l, dict) and l.get("type") not in (None, "none") for l in loops):
        lost.append("петли группы")
    still = abs(s - 1) < 1e-9 and abs(rot) < 1e-9 and abs(op - 1) < 1e-9
    out: list[dict] = []
    for layer in layers:
        if layer is group:
            continue
        if str(layer.get("parent") or "") != group_id:
            out.append(layer)
            continue
        nxt = {k: v for k, v in layer.items() if k != "parent"}
        if group.get("parent"):
            nxt["parent"] = group["parent"]
        if not still:
            bx, by = _num(layer.get("x"), 0.5), _num(layer.get("y"), 0.5)
            nxt["x"], nxt["y"] = (round(v, 4) for v in move(bx, by))
            keys = dict(layer.get("keys") or {})
            kx, ky = keys.get("x") or [], keys.get("y") or []
            if kx or ky:
                if abs(rot) < 1e-9:
                    if kx:
                        keys["x"] = [{**p, "v": round(move(p["v"], by)[0], 4), **path(p)} for p in kx]
                    if ky:
                        keys["y"] = [{**p, "v": round(move(bx, p["v"])[1], 4)} for p in ky]
                else:
                    times = sorted({p["t"] for p in [*kx, *ky]})
                    ease = {p["t"]: p.get("ease") for p in [*ky, *kx] if p.get("ease")}
                    nx, ny = [], []
                    for t in times:
                        x, y = move(_interp(kx, t, bx), _interp(ky, t, by))
                        extra = {"ease": ease[t]} if t in ease else {}
                        nx.append({"t": t, "v": round(x, 4), **extra, **path(next((p for p in kx if p["t"] == t), None))})
                        ny.append({"t": t, "v": round(y, 4), **extra})
                    keys["x"], keys["y"] = nx, ny
            if keys.get("scale"):
                keys["scale"] = [{**p, "v": round(p["v"] * s, 4)} for p in keys["scale"]]
            if keys.get("rotation"):
                keys["rotation"] = [{**p, "v": round(p["v"] + rot, 2)} for p in keys["rotation"]]
            if keys.get("opacity"):
                keys["opacity"] = [{**p, "v": round(p["v"] * op, 4)} for p in keys["opacity"]]
            nxt["keys"] = keys
            nxt["scale"] = round(_num(layer.get("scale"), 1) * s, 4)
            nxt["rotation"] = round(_num(layer.get("rotation"), 0) + rot, 2)
            nxt["opacity"] = round(_num(layer.get("opacity"), 1) * op, 4)
        out.append(nxt)
    return out, lost


def _ref_of(render: dict) -> tuple[float, float]:
    from app.formats import settings_layers_format
    from app.layer_lint import _ref

    return _ref(settings_layers_format(render))


def h_group_layers(ctx: ToolContext, args: dict) -> dict:
    ids = [str(i) for i in args.get("ids") or []]
    if len(ids) < 2:
        raise ToolError("нужен ids — хотя бы два id слоёв (get_clip → layers[].id)")
    render = _current_render(ctx)
    layers = _layers_of(render)
    known = {str(l.get("id")): l for l in layers}
    missing = [i for i in ids if i not in known]
    if missing:
        raise ToolError(f"нет слоёв {', '.join(missing[:10])}", ["get_clip — id слоёв"])
    skipped = [i for i in ids if known[i].get("type") in NOT_GROUPABLE]
    group_id = str(args.get("group_id") or "") or motion.new_layer_id(set(known))
    if group_id in known:
        raise ToolError(f"id {group_id} уже занят — дай другой group_id или не задавай его")
    grouped, group = group_layers(layers, ids, group_id, str(args.get("name") or ""))
    if group is None:
        raise ToolError("в группе должно быть хотя бы два слоя (звук и переход в группу не кладутся)")
    patch = args.get("patch")
    if isinstance(patch, dict):
        # Сразу настроить группу: ключи, вход/выход, петли, масштаб… (как update_layer patch).
        index = grouped.index(group)
        grouped[index] = {**group, **{k: v for k, v in patch.items() if k not in ("id", "type", "parent")}}
    fresh = _save_render(ctx, {**render, "layers": motion.normalize_layers(grouped)})
    saved = next((l for l in _layers_of(fresh) if str(l.get("id")) == group_id), group)
    out = {"ok": True, "group": saved, "members": [i for i in ids if i not in skipped],
           "note": "x/y группы — её точка: вокруг неё масштаб и поворот; ключи x/y, in/out, loop группы двигают всех "
                   "детей разом, у детей остаются свои анимации. Править группу — update_layer id группы."}
    if skipped:
        out["skipped"] = [f"{i}: {known[i].get('type')} в группу не кладётся" for i in skipped]
    return out


def h_ungroup_layers(ctx: ToolContext, args: dict) -> dict:
    group_id = str(args.get("id") or "")
    render = _current_render(ctx)
    layers = _layers_of(render)
    group = next((l for l in layers if str(l.get("id")) == group_id), None)
    if group is None or group.get("type") != "group":
        groups = [str(l.get("id")) for l in layers if l.get("type") == "group"]
        raise ToolError(f"группы {group_id or '(нет id)'} нет", [f"группы клипа: {', '.join(groups) or 'нет'}"])
    members = [str(l.get("id")) for l in layers if str(l.get("parent") or "") == group_id]
    result, lost = ungroup_layer(layers, group_id, _ref_of(render))
    _save_render(ctx, {**render, "layers": motion.normalize_layers(result)})
    out: dict = {"ok": True, "released": members}
    if lost:
        out["warnings"] = [f"пропало вместе с группой: {', '.join(lost)} — задай их слоям, если нужно"]
    return out


def tools() -> list[Tool]:
    return [
        Tool(
            "group_layers", "Группирую слои",
            "Объединить слои в группу (слой type group): группа двигается, масштабируется, поворачивается, гаснет и "
            "появляется целиком (ключи x/y/scale/rotation/opacity, in/out, loop — как у слоя), а у слоёв остаются свои "
            "анимации. ids — id слоёв (≥ 2); name — подпись; group_id — свой id; patch — сразу настроить группу (keys, "
            "in, out, loop, scale…). Точка группы (x/y) — средний центр слоёв: вокруг неё масштаб и поворот. Вручную — "
            "add_layers слой {type: group, x, y, …} и parent: <id группы> у детей. / Group layers under one transform.",
            _obj({"ids": {"type": "array", "items": {"type": "string"}, "minItems": 2},
                  "name": {"type": "string"}, "group_id": {"type": "string"}, "patch": {"type": "object"}}, ["ids"]),
            h_group_layers, mutating=True, label=lambda a: f"Группирую слои: {', '.join(map(str, a.get('ids') or []))[:80]}",
        ),
        Tool(
            "ungroup_layers", "Разгруппировываю",
            "Убрать группу id: слои остаются на своих местах (масштаб, поворот, прозрачность группы запекаются в "
            "слои), ключи и анимации самой группы пропадают. / Ungroup: release the layers, keep them in place.",
            _obj({"id": {"type": "string"}}, ["id"]), h_ungroup_layers,
            mutating=True, label=lambda a: f"Разгруппировываю {a.get('id')}",
        ),
    ]
