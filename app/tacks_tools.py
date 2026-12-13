"""Инструменты меток агента на таймлайне (``app/tacks.py``): поставить вопрос на отрезок, прочитать ответы, закрыть.

Общие для ИИ-монтажёра, чата и агентов по MCP (реестр ``app/agent_tools.py``). Клип метки не меняют — снимков
истории и панели «Изменения» нет: это переписка, а не правка.
"""

from __future__ import annotations

from typing import Any

from app import tacks as TC
from app.tool_core import _clip_time_arg, _num, _obj, Tool, ToolContext, ToolError


def h_tacks(ctx: ToolContext, args: dict) -> Any:
    clip_id = ctx.plan_id
    tack_id = _num(args.get("tack_id"))
    if tack_id is not None:
        try:
            item = TC.get(ctx.store, int(tack_id), clip_id)
        except KeyError as exc:
            raise ToolError(str(exc).strip("'\"")) from exc
        return {"ok": True, "tack": item, "text": TC.line(item)}
    status = str(args.get("status") or TC.OPEN)
    items = TC.list_tacks(ctx.store, clip_id, None if status == "all" else status)
    if args.get("awaiting") in (TC.AGENT, TC.OWNER):
        items = [i for i in items if i["awaiting"] == args["awaiting"]]
    answered = sum(1 for i in items if i["awaiting"] == TC.AGENT)
    return {"ok": True, "count": len(items), "awaiting_agent": answered, "tacks": items,
            "note": ("владелец ответил на " + str(answered) + " — сделай и закрой reply_tack(resolve=true)")
            if answered else ("меток нет" if not items else "ответов владельца пока нет")}


def h_pin_tack(ctx: ToolContext, args: dict) -> Any:
    raw = dict(args)
    if raw.get("final"):
        # Секунды готового ролика → шкала clip (как view_frame final=true).
        t0, _ = _clip_time_arg(ctx, {"t": raw.get("t0"), "final": True})
        if raw.get("t1") is not None:
            t1, _ = _clip_time_arg(ctx, {"t": raw.get("t1"), "final": True})
            raw["t1"] = t1
        raw["t0"] = t0
    try:
        item = TC.create(ctx.store, ctx.plan_id, raw, author=TC.AGENT)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    return {"ok": True, "tack": item,
            "note": "владелец увидит метку на таймлайне; ответ — tacks(awaiting=\"agent\") или tacks(tack_id)"}


def h_reply_tack(ctx: ToolContext, args: dict) -> Any:
    tack_id = _num(args.get("tack_id"))
    if tack_id is None:
        raise ToolError("нужен tack_id (tacks → tacks[].id)")
    status = TC.RESOLVED if args.get("resolve") else (TC.OPEN if args.get("reopen") else None)
    try:
        item = TC.reply(ctx.store, ctx.plan_id, int(tack_id), TC.AGENT, text=str(args.get("text") or ""),
                        status=status, reanchor=bool(args.get("reanchor")))
    except KeyError as exc:
        raise ToolError(str(exc).strip("'\"")) from exc
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    return {"ok": True, "tack": item}


def tools() -> list[Tool]:
    return [
        Tool(
            "tacks", "Смотрю метки и ответы",
            "Мои метки на таймлайне клипа и ответы владельца: вопрос, заметка или проблема на отрезке t0–t1 (шкала clip), "
            "ветка ответов (thread), нажатая кнопка-ответ (chosen). awaiting: agent — владелец ответил, ход за тобой; "
            "owner — ждём его. stale: true — содержимое под меткой поменяли (stale_why), lost — его нет. Без tack_id — "
            "список (status: open по умолчанию, resolved, all; awaiting — фильтр). Только чтение. / List my timeline "
            "tacks (questions to the owner) and the owner's replies.",
            _obj({"tack_id": {"type": "integer"},
                  "status": {"type": "string", "enum": ["open", "resolved", "all"]},
                  "awaiting": {"type": "string", "enum": ["agent", "owner"]}}),
            h_tacks,
            label=lambda a: "Смотрю ответ владельца" if a.get("tack_id") else "Смотрю метки на таймлайне",
        ),
        Tool(
            "pin_tack", "Ставлю метку владельцу",
            "Поставить метку на отрезок клипа — вопрос владельцу прямо в нужной секунде («тут резать паузу?», «держать "
            "дольше?»), заметку или найденную проблему, вместо длинной сводки в чате. t0 (и t1 для отрезка) — шкала "
            "clip, как у слоёв; final=true — секунды готового ролика. layer_id — метка держится за слой (едет за ним; "
            "без него — за кусок под t0). kind: question (по умолчанию), note, problem. choices — до 6 кнопок-ответов "
            "(«Резать», «Оставить»): владелец нажмёт одну. Правку содержимого метка отметит «устарела». Клип не "
            "меняет. Отличие от сводки в ответе: метка живёт в монтажке, ответ приходит в tacks. / Pin a question, "
            "note or problem to a time range of the clip for the owner.",
            _obj({"text": {"type": "string"},
                  "kind": {"type": "string", "enum": list(TC.KINDS)},
                  "t0": {"type": "number", "minimum": 0},
                  "t1": {"type": "number", "minimum": 0},
                  "final": {"type": "boolean", "description": "t0/t1 — секунды готового ролика (после вырезов)"},
                  "layer_id": {"type": "string"},
                  "choices": {"type": "array", "maxItems": TC.MAX_CHOICES, "items": {"type": "string"},
                              "description": "кнопки-ответы, коротко"}},
                 ["text", "t0"]),
            h_pin_tack,
            label=lambda a: f"Ставлю {TC.KIND_RU.get(a.get('kind') or 'question', 'метку')} на "
                            f"{(_num(a.get('t0'), 0.0) or 0.0):.1f} с",
        ),
        Tool(
            "reply_tack", "Отвечаю в метке",
            "Ответить в ветке своей метки (text), закрыть её (resolve=true — сделал или вопрос снят), открыть снова "
            "(reopen=true) или перепривязать к нынешнему содержимому (reanchor=true — снимает «устарела», если вопрос "
            "ещё в силе). / Reply to, resolve or re-anchor a timeline tack.",
            _obj({"tack_id": {"type": "integer"}, "text": {"type": "string"},
                  "resolve": {"type": "boolean"}, "reopen": {"type": "boolean"}, "reanchor": {"type": "boolean"}},
                 ["tack_id"]),
            h_reply_tack,
            label=lambda a: "Закрываю метку" if a.get("resolve") else "Отвечаю в метке",
        ),
    ]
