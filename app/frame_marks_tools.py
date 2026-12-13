"""Инструменты пометок на кадре (``app/frame_marks.py``): прочитать открытые пометки владельца и отметить сделанное.

Общие для ИИ-монтажёра в чате клипа и для агентов по MCP (реестр ``app/agent_tools.py``). Правку саму делают обычные
инструменты слоёв: «слой под 1A» — ``update_layer(id="@1A")`` (подстановку делает ``agent_tools.run_tool``).
"""

from __future__ import annotations

from typing import Any

from app import frame_marks as FM
from app.tool_core import _num, _obj, ImageResult, Tool, ToolContext, ToolError


def h_frame_marks(ctx: ToolContext, args: dict) -> Any:
    clip_id = ctx.plan_id
    mark_id = _num(args.get("annotation_id"))
    if mark_id is not None:
        try:
            item = FM.get(ctx.store, int(mark_id))
        except KeyError as exc:
            raise ToolError(f"нет пометки {int(mark_id)}") from exc
        if item["clip_plan_id"] != clip_id:
            raise ToolError(f"пометка {int(mark_id)} — из другого клипа ({item['clip_plan_id']})")
        if args.get("image"):
            path = FM.image_path(ctx.store, item["id"])
            if not path:
                raise ToolError("у этой пометки нет снимка кадра — посмотри view_frame(t)", [f"t = {item['t']}"])
            mime = {".jpg": "image/jpeg", ".webp": "image/webp"}.get(path.suffix, "image/png")
            return ImageResult(path.read_bytes(), mime, {"t": item["t"], "annotation_id": item["id"],
                                                         "number": item["number"], "text": FM.prompt_block(item)})
        return {"ok": True, "annotation": _brief(item), "text": FM.prompt_block(item)}
    status = str(args.get("status") or FM.OPEN)
    items = FM.list_marks(ctx.store, clip_id, None if status == "all" else status)
    return {"ok": True, "count": len(items), "annotations": [_brief(i) for i in items],
            "note": "снимок кадра с метками — frame_marks(annotation_id, image=true); слой под целью — id \"@1A\""
            if items else "открытых пометок нет"}


def _brief(item: dict) -> dict:
    return {k: item[k] for k in ("id", "number", "t", "fw", "fh", "format", "comment", "status", "selections",
                                 "style_intents", "text_replacements", "has_image", "created_at")}


def h_resolve_frame_marks(ctx: ToolContext, args: dict) -> Any:
    clip_id = ctx.plan_id
    labels = [str(x) for x in (args.get("labels") or []) if str(x).strip()]
    mark_id = _num(args.get("annotation_id"))
    status = FM.OPEN if args.get("reopen") else FM.RESOLVED
    reply = str(args.get("reply") or "")
    if mark_id is None:
        if not labels:
            raise ToolError("нужен annotation_id или labels (метки целей, например [\"1A\"])")
        # По меткам: номер в метке — номер пометки клипа.
        groups: dict[int, list[str]] = {}
        for label in labels:
            found = FM.find_label(ctx.store, clip_id, label)
            if not found:
                raise ToolError(f"нет цели {label} в пометках клипа", ["список — frame_marks()"])
            groups.setdefault(found[0]["id"], []).append(found[1]["label"])
        done = [FM.set_status(ctx.store, mid, status, ls, reply, clip_id=clip_id) for mid, ls in groups.items()]
    else:
        try:
            done = [FM.set_status(ctx.store, int(mark_id), status, labels, reply, clip_id=clip_id)]
        except KeyError as exc:
            raise ToolError(str(exc)) from exc
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
    return {"ok": True, "annotations": [{"id": d["id"], "number": d["number"], "status": d["status"],
                                         "targets": {s["label"]: s["status"] for s in d["selections"]}} for d in done]}


def tools() -> list[Tool]:
    return [
        Tool(
            "frame_marks", "Смотрю пометки владельца",
            "Пометки владельца на кадре клипа: «1A — сделай крупнее», «1B — убери». У пометки — момент t (шкала clip), "
            "цели с метками 1A, 1B… (прямоугольник или точка в пикселях кадра fw×fh), просьба к каждой, желаемый стиль "
            "(style_intents), замена текста (text_replacements: after пусто — убрать) и слои под целью сверху вниз. "
            "Без annotation_id — список (status: open по умолчанию, resolved, all); с annotation_id — одна полностью; "
            "image=true — снимок кадра с нарисованными метками картинкой. Слой под целью в инструментах слоёв — "
            "id \"@1A\" (update_layer, remove_layers). / Owner's frame annotations (labelled marks) for this clip.",
            _obj({"annotation_id": {"type": "integer"},
                  "status": {"type": "string", "enum": ["open", "resolved", "all"]},
                  "image": {"type": "boolean", "description": "снимок кадра с метками (нужен annotation_id)"}}),
            h_frame_marks,
            label=lambda a: "Смотрю снимок пометок" if a.get("image") else "Смотрю пометки владельца",
        ),
        Tool(
            "resolve_frame_marks", "Отмечаю пометки сделанными",
            "Отметить цели пометок сделанными (после правки): labels — метки целей [\"1A\", \"1B\"]; annotation_id без "
            "labels — все цели пометки. reply — коротко, что сделано (владелец увидит в списке пометок). reopen=true — "
            "вернуть в открытые. Отмечай только сделанное. / Mark annotation targets resolved.",
            _obj({"annotation_id": {"type": "integer"},
                  "labels": {"type": "array", "items": {"type": "string"}},
                  "reply": {"type": "string"},
                  "reopen": {"type": "boolean"}}),
            h_resolve_frame_marks,
            label=lambda a: f"Отмечаю сделанным: {', '.join(map(str, a.get('labels') or [])) or 'пометку'}",
        ),
    ]
