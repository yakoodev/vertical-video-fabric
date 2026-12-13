"""Инструменты дублей (``app/takes.py``): посмотреть варианты, предложить новые, выбрать.

Общие для ИИ-монтажёра, чата и агентов по MCP (реестр ``app/agent_tools.py``) и для кнопок монтажки
(``app/takes_api.py`` зовёт те же функции). Правка — через ``_save_render``/``_apply_piece``: снимок истории перед
первой правкой, замки владельца, точка возврата панели «Изменения ИИ».
"""

from __future__ import annotations

from typing import Any

from app import takes as TK
from app.tool_core import (
    _apply_piece, _clip_duration, _current_render, _layers_of, _num, _obj, _save_render, clip_timeline, Tool, ToolContext,
    ToolError,
)

MAX_VARIANTS = TK.MAX_TAKES - 1


def _target(args: dict) -> tuple[str, Any]:
    """(layer, id) или (piece, номер куска)."""
    target = str(args.get("target") or ("piece" if args.get("piece") is not None and not args.get("id") else "layer"))
    if target not in TK.TARGETS:
        raise ToolError("target: layer (слой, нужен id) или piece (кусок, нужен piece — номер с 0)")
    if target == "layer":
        lid = str(args.get("id") or args.get("layer_id") or "").strip()
        if not lid:
            raise ToolError("нужен id слоя (get_clip → layers[].id)")
        return target, lid
    try:
        return target, int(args.get("piece"))
    except (TypeError, ValueError) as exc:
        raise ToolError("нужен piece — номер куска с 0 (get_clip.pieces[].index)") from exc


def _group_for(ctx: ToolContext, target: str, ref: Any) -> tuple[dict, dict | None, int | None]:
    """(настройки, группа, номер куска). У куска ``ref`` — номер, группа ищется по его segment_id."""
    render = _current_render(ctx)
    groups = TK.groups_of(render)
    if target == "layer":
        return render, TK.find_group(groups, "layer", ref), None
    pieces = clip_timeline(ctx.store, ctx.plan_id)["pieces"]
    if not 0 <= ref < len(pieces):
        raise ToolError(f"куска {ref} нет (0..{len(pieces) - 1})")
    group = TK.find_group(groups, "piece", pieces[ref]["segment_id"])
    return render, group, ref


def _layer_variant(ctx: ToolContext, live: dict | None, raw: dict, index: int, duration: float, lid: str) -> dict:
    from app.layer_tools_checks import _deep_merge, _layer_problems, _strip_emoji

    if isinstance(raw.get("layer"), dict):
        base = {k: live[k] for k in ("start", "end", "track", "parent") if live and k in live}
        layer = {**base, **raw["layer"]}
    elif isinstance(raw.get("patch"), dict) and live is not None:
        layer = _deep_merge(live, {k: v for k, v in raw["patch"].items() if k != "id"})
    else:
        raise ToolError(f"variants[{index}]: нужен layer (слой целиком) или patch (что поменять в нынешнем слое)")
    layer = _strip_emoji({**layer, "id": lid})
    problems = _layer_problems(ctx, layer, index, duration)
    if problems:
        raise ToolError("вариант не принят — дубли не добавлены", problems)
    content = TK._clean_layer_content(layer, lid)
    if content is None:
        raise ToolError(f"variants[{index}]: слой не разобрался (type, start, end, props)")
    return content


def _piece_variant(ctx: ToolContext, piece_index: int, current: dict, raw: dict, index: int) -> dict:
    from app.clip_spec import SpecError, export_spec, validate_spec

    content = dict(current)
    for key in ("start_sec", "end_sec", "focus", "fit", "title"):
        if key in raw:
            content[key] = raw[key]
    if content == current:
        raise ToolError(f"variants[{index}]: вариант куска такой же, как нынешний — дай start_sec/end_sec, focus или fit")
    spec = export_spec(ctx.store, ctx.plan_id)
    pieces = []
    for i, piece in enumerate(spec["pieces"]):
        piece = {k: v for k, v in piece.items() if k not in ("focus", "fit")}
        if i == piece_index:
            piece.update(content)
        pieces.append(piece)
    try:
        validate_spec(ctx.store, ctx.plan_id, {**spec, "pieces": pieces})
    except SpecError as exc:
        raise ToolError(f"variants[{index}]: кусок не принят", exc.problems) from exc
    clean = TK._clean_piece_content(content)
    if clean is None:
        raise ToolError(f"variants[{index}]: нужно 0 ≤ start_sec < end_sec")
    return clean


def add_takes(ctx: ToolContext, args: dict, origin: str = "ai") -> dict:
    target, ref = _target(args)
    variants = args.get("variants")
    if isinstance(variants, dict):
        variants = [variants]
    if not isinstance(variants, list) or not variants:
        raise ToolError("нужен variants — список вариантов (у слоя: layer или patch; у куска: start_sec/end_sec, focus, fit)")
    if len(variants) > MAX_VARIANTS:
        raise ToolError(f"не больше {MAX_VARIANTS} вариантов за вызов (всего у слоя/куска до {TK.MAX_TAKES})")
    render, group, piece_index = _group_for(ctx, target, ref)
    created_layer = None
    if target == "layer":
        layers = _layers_of(render)
        live = next((l for l in layers if str(l.get("id")) == ref), None)
        duration = _clip_duration(ctx)
        if live is None:
            # Нового слоя ещё нет: первый вариант встаёт в клип живым, остальные — дублями.
            first = variants[0] if isinstance(variants[0], dict) else {}
            if not isinstance(first.get("layer"), dict):
                raise ToolError(f"слоя {ref} нет — первый вариант дай целым слоем (layer), он встанет в клип",
                                [f"есть: {', '.join(str(l.get('id')) for l in layers) or 'ничего'}"])
            from app import motion

            if len(layers) >= motion.MAX_LAYERS:
                raise ToolError(f"в клипе уже {len(layers)} слоёв, предел {motion.MAX_LAYERS}")
            created_layer = {**_layer_variant(ctx, None, first, 0, duration, ref), "id": ref}
            live = created_layer
            first_label = first.get("label")
            variants = variants[1:]
            if not variants:
                raise ToolError("нужно хотя бы два варианта: первый встанет в клип, остальные — дублями")
        contents = [_layer_variant(ctx, live, v if isinstance(v, dict) else {}, i, duration, ref)
                    for i, v in enumerate(variants)]
    else:
        pieces = clip_timeline(ctx.store, ctx.plan_id)["pieces"]
        current = TK.piece_content(pieces[piece_index])
        contents = [_piece_variant(ctx, piece_index, current, v if isinstance(v, dict) else {}, i)
                    for i, v in enumerate(variants)]
    if group is None:
        live_label = (first_label if created_layer is not None else None) or args.get("current_label") or "Исходный"
        gid = ref if target == "layer" else pieces[piece_index]["segment_id"]
        group = {"target": target, "id": gid, "selected": "k1",
                 "items": [{"id": "k1", "label": TK._line(live_label, TK.MAX_LABEL) or "k1", "content": None,
                            **({"origin": origin} if created_layer is not None else {})}]}
        if target == "piece":
            group["piece"] = piece_index
    if len(group["items"]) + len(contents) > TK.MAX_TAKES:
        raise ToolError(f"у {'слоя' if target == 'layer' else 'куска'} уже {len(group['items'])} дублей, предел "
                        f"{TK.MAX_TAKES} — лишние убери (select_take keep_only или кнопкой в монтажке)")
    added = []
    for raw, content in zip(variants, contents):
        raw = raw if isinstance(raw, dict) else {}
        tid = TK.next_take_id(group)
        item = {"id": tid, "label": TK._line(raw.get("label"), TK.MAX_LABEL) or f"Вариант {len(group['items']) + 1}",
                "content": content, "origin": origin}
        if raw.get("note"):
            item["note"] = TK._line(raw.get("note"), TK.MAX_NOTE)
        group = {**group, "items": [*group["items"], item]}
        added.append(tid)
    if created_layer is not None:
        render = {**render, "layers": [*_layers_of(render), created_layer]}
    _save_render(ctx, TK.replace_group(render, group))
    select = args.get("select")
    if select not in (None, "", False):
        wanted = added[0] if select is True or select == "first" else str(select)
        select_take(ctx, {"target": target, "id": ref, "piece": ref, "take": wanted})
    out = {"ok": True, "added": added, **_group_brief(ctx, target, ref)}
    out["note"] = ("владелец переключает дубли клавишей T на блоке таймлайна; выбрать самому — select_take. "
                   "В рендер идёт только выбранный")
    return out


def _group_brief(ctx: ToolContext, target: str, ref: Any) -> dict:
    groups = TK.view(ctx.store, ctx.plan_id)["groups"]
    for g in groups:
        if g["target"] == target and (str(g["id"]) == str(ref) if target == "layer" else g.get("piece") == ref):
            return {"group": g}
    return {"group": None}


def select_take(ctx: ToolContext, args: dict) -> dict:
    target, ref = _target(args)
    render, group, piece_index = _group_for(ctx, target, ref)
    if group is None:
        raise ToolError(f"у {'слоя ' + str(ref) if target == 'layer' else 'куска ' + str(ref)} нет дублей — add_takes")
    ids = [i["id"] for i in group["items"]]
    take = args.get("take")
    step = _num(args.get("step"))
    if take in (None, "") and step:
        at = ids.index(group["selected"])
        take = ids[(at + (1 if step > 0 else -1)) % len(ids)]
    take = str(take or "")
    if take not in ids:
        # Номер варианта с 1 — как видит владелец («второй»).
        n = _num(take)
        if n is not None and 1 <= int(n) <= len(ids):
            take = ids[int(n) - 1]
        else:
            raise ToolError(f"нет дубля {take or '(пусто)'}", [f"есть: {', '.join(ids)} (или номер 1..{len(ids)})"])
    if target == "layer":
        try:
            new_render, new_group = TK.swap_layer(render, group, take)
        except KeyError as exc:
            raise ToolError(str(exc).strip("'\"")) from exc
        if args.get("keep_only"):
            new_render = TK.replace_group(new_render, None, drop=("layer", ref))
        if new_render is not render:
            _save_render(ctx, new_render)
    else:
        pieces = clip_timeline(ctx.store, ctx.plan_id)["pieces"]
        if take != group["selected"]:
            live = TK.piece_content(pieces[piece_index])
            want = next(i for i in group["items"] if i["id"] == take)["content"]
            fields = {k: want[k] for k in ("start_sec", "end_sec") if k in want}
            fields["focus"] = want.get("focus") or []
            fields["fit"] = want.get("fit")
            if want.get("title"):
                fields["title"] = want["title"]
            fresh_piece, _changes = _apply_piece(ctx, piece_index, **fields)
            items = []
            for item in group["items"]:
                if item["id"] == group["selected"]:
                    item = {**item, "content": live}
                elif item["id"] == take:
                    item = {**item, "content": None}
                items.append(item)
            new_group = {**group, "id": fresh_piece["segment_id"], "piece": piece_index, "selected": take, "items": items}
            render = _current_render(ctx)  # после правки куска слои уже сдвинуты за ним
            _save_render(ctx, TK.replace_group(render, None if args.get("keep_only") else new_group,
                                               drop=("piece", group["id"])))
        elif args.get("keep_only"):
            _save_render(ctx, TK.replace_group(render, None, drop=("piece", group["id"])))
    out = {"ok": True, "selected": take, **_group_brief(ctx, target, ref)}
    if args.get("keep_only"):
        out["note"] = "остальные дубли убраны — остался выбранный"
    return out


def keep_current(ctx: ToolContext, args: dict) -> dict:
    """«＋ Дубль» в монтажке: нынешнее остаётся вариантом, дальше владелец правит копию (она выбрана)."""
    target, ref = _target(args)
    render, group, piece_index = _group_for(ctx, target, ref)
    if target == "layer":
        live = next((l for l in _layers_of(render) if str(l.get("id")) == ref), None)
        if live is None:
            raise ToolError(f"слоя {ref} нет")
        content, gid = TK.layer_content(live), ref
    else:
        piece = clip_timeline(ctx.store, ctx.plan_id)["pieces"][piece_index]
        content, gid = TK.piece_content(piece), piece["segment_id"]
    if group is None:
        group = {"target": target, "id": gid, "selected": "k1",
                 "items": [{"id": "k1", "label": "Исходный", "content": None}]}
        if target == "piece":
            group["piece"] = piece_index
    if len(group["items"]) >= TK.MAX_TAKES:
        raise ToolError(f"дублей уже {len(group['items'])}, предел {TK.MAX_TAKES}")
    tid = TK.next_take_id(group)
    label = TK._line(args.get("label"), TK.MAX_LABEL) or f"Вариант {len(group['items']) + 1}"
    items = [{**i, "content": content} if i["id"] == group["selected"] else i for i in group["items"]]
    group = {**group, "selected": tid, "items": [*items, {"id": tid, "label": label, "content": None, "origin": "owner"}]}
    _save_render(ctx, TK.replace_group(render, group))
    return {"ok": True, "added": tid, **_group_brief(ctx, target, ref)}


def remove_take(ctx: ToolContext, args: dict) -> dict:
    """Убрать невыбранный дубль (кнопка монтажки). Остался один — группа распускается."""
    target, ref = _target(args)
    render, group, _index = _group_for(ctx, target, ref)
    if group is None:
        raise ToolError("дублей нет")
    take = str(args.get("take") or "")
    if take == group["selected"]:
        raise ToolError("выбранный дубль не убрать — сначала выбери другой")
    if take not in {i["id"] for i in group["items"]}:
        raise ToolError(f"нет дубля {take}")
    items = [i for i in group["items"] if i["id"] != take]
    new = {**group, "items": items} if len(items) > 1 else None
    _save_render(ctx, TK.replace_group(render, new, drop=(group["target"], group["id"])))
    return {"ok": True, "removed": take, **_group_brief(ctx, target, ref)}


def h_takes(ctx: ToolContext, args: dict) -> dict:
    data = TK.view(ctx.store, ctx.plan_id)
    return {"ok": True, **data, "note": "дублей нет — add_takes предложит варианты слоя или куска"
            if not data["groups"] else "▶ выбранный идёт в рендер; select_take(take) — сменить"}


def h_add_takes(ctx: ToolContext, args: dict) -> dict:
    return add_takes(ctx, args, origin="ai")


def h_select_take(ctx: ToolContext, args: dict) -> dict:
    return select_take(ctx, args)


_TARGET_PROPS = {
    "target": {"type": "string", "enum": ["layer", "piece"], "description": "layer (по умолчанию) или piece"},
    "id": {"type": "string", "description": "id слоя (target layer)"},
    "piece": {"type": "integer", "minimum": 0, "description": "номер куска с 0 (target piece)"},
}


def tools() -> list[Tool]:
    return [
        Tool(
            "takes", "Смотрю дубли",
            "Дубли (варианты) слоёв и кусков клипа: у каждого — группа вариантов, ▶ выбранный идёт в рендер, остальные "
            "лежат рядом. Владелец переключает их клавишей T на блоке таймлайна. Только чтение. / List takes "
            "(alternatives) of layers and pieces; only the selected one renders.",
            _obj({}), h_takes,
        ),
        Tool(
            "add_takes", "Предлагаю варианты",
            "Предложить владельцу варианты слоя или куска — он выберет клавишей T («три мема», «два титра», «кусок "
            "покороче»). Слой: variants[] — {layer: слой целиком} или {patch: что поменять в нынешнем (как "
            "update_layer)}, плюс label (коротко, что за вариант) и note. Слоя с таким id ещё нет — первый вариант "
            "встаёт в клип живым, остальные дублями. Кусок (target piece, piece): variants[] — {start_sec, end_sec, "
            "focus, fit, label}. Нынешнее остаётся вариантом k1 (current_label — его подпись). select: true — сразу "
            "выбрать первый новый, или id дубля. В рендер идёт только выбранный; правка выбранного правит живой "
            "слой. Отличие от update_layer: тот меняет слой, этот оставляет выбор владельцу. / Offer alternatives "
            "for a layer or piece; the owner switches with T.",
            _obj({**_TARGET_PROPS,
                  "variants": {"type": "array", "minItems": 1, "maxItems": MAX_VARIANTS, "items": {
                      "type": "object", "properties": {
                          "label": {"type": "string"}, "note": {"type": "string"},
                          "layer": {"type": "object", "description": "слой целиком (без id)"},
                          "patch": {"type": "object", "description": "поля нынешнего слоя, что поменять"},
                          "start_sec": {"type": "number"}, "end_sec": {"type": "number"},
                          "focus": {"type": "array", "items": {"type": "object"}},
                          "fit": {"type": ["object", "number", "null"]}, "title": {"type": "string"}}}},
                  "current_label": {"type": "string", "description": "подпись нынешнего варианта (по умолчанию «Исходный»)"},
                  "select": {"type": ["boolean", "string"], "description": "true — выбрать первый новый; или id дубля"}},
                 ["variants"]),
            h_add_takes, mutating=True,
            label=lambda a: f"Предлагаю {len(a.get('variants') or [])} вар. "
                            + (f"слоя {a.get('id')}" if (a.get("target") or "layer") == "layer" else f"куска {a.get('piece')}"),
        ),
        Tool(
            "select_take", "Выбираю дубль",
            "Выбрать дубль слоя или куска: take — id (k2) или номер с 1; step 1/-1 — следующий/предыдущий. "
            "keep_only=true — оставить только выбранный (остальные убрать). Выбор владельца не перебивай без его "
            "просьбы. / Select a take (alternative) of a layer or piece.",
            _obj({**_TARGET_PROPS, "take": {"type": "string"}, "step": {"type": "integer", "enum": [-1, 1]},
                  "keep_only": {"type": "boolean"}}),
            h_select_take, mutating=True,
            label=lambda a: f"Выбираю дубль {a.get('take') or ('следующий' if (a.get('step') or 0) > 0 else 'предыдущий')}",
        ),
    ]
