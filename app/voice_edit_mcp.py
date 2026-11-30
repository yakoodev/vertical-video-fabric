"""Голосовой монтаж «Claude по подписке»: очередь команд для Claude Code через MCP (``/mcp``).

Монтажка кладёт команду (``brain = claude_sub``, статус ``pending``). Claude Code:

1. ``voice_edit_next(wait_sec)`` — забирает самую старую команду (``taken``): текст, клип, каретка, выделенный
   слой, метки;
2. правит клип ОБЫЧНЫМИ инструментами MCP с этим ``clip_id`` — пока команда ``taken``, ``mcp_call_tool`` пускает их
   через транзакцию команды (``app/voice_edit_tx.py``): одна отмена, рамки, карточки опасного, каретка агента и
   живые события в монтажку;
3. ``voice_edit_progress(command_id, text, t)`` — строка в журнал, каретка, метка;
4. ``voice_edit_done(command_id, reply, ok)`` — закрыть команду (ответ видно в панели).
"""

from __future__ import annotations

import time
from typing import Any

from app import voice_edit_events as EV
from app import voice_edit_store as VS
from app import voice_edit_tx as TX

NAMES = ("voice_edit_next", "voice_edit_progress", "voice_edit_done")
MAX_WAIT = 50.0
POLL = 0.5

INSTRUCTIONS = (
    "Голосовая команда владельца из монтажки. Правь ТОЛЬКО этот клип (clip_id) обычными инструментами MCP — "
    "все вызовы с этим clip_id сейчас идут одной транзакцией (Ctrl+Z/«отмени» откатит всё). Время — секунды клипа; "
    "«здесь» — playhead, «этот слой» — selected_layer, «этот кусок» — selection, «вторая метка» — markers[1]; "
    "указанное — точная цель, не соседнее. Закреплённое владельцем (pinned) и закрытые дорожки (locked) не меняй — "
    "скажи в reply, что мешает; о чём не просили, не трогай. Перед правкой — "
    "voice_edit_progress(command_id, text, t), чтобы каретка агента показала место. Рендер, удаление, публикация "
    "ждут кнопки владельца (pending_confirmation — не повторяй). В конце — voice_edit_done(command_id, reply) "
    "одной фразой по-русски: что изменил и на какой секунде, без похвалы себе."
)


def tool_list() -> list[dict]:
    return [
        {"name": "voice_edit_next", "title": "Голосовой монтаж: взять команду",
         "description": "Взять следующую голосовую команду из монтажки (очередь «Claude по подписке»): текст, clip_id, "
                        "каретка, выделенный слой, метки. wait_sec — ждать команду до 50 с; clip_id — только этого "
                        "клипа. Пусто — команд нет.",
         "inputSchema": {"type": "object", "properties": {"wait_sec": {"type": "number"},
                                                          "clip_id": {"type": "integer"}}},
         "annotations": {"title": "Голосовой монтаж: взять команду", "readOnlyHint": False}},
        {"name": "voice_edit_progress", "title": "Голосовой монтаж: ход работы",
         "description": "Строка в журнал монтажки по взятой команде; t — перевести каретку агента на секунду клипа; "
                        "marker — поставить метку агента с этой подписью на t.",
         "inputSchema": {"type": "object", "properties": {"command_id": {"type": "integer"}, "text": {"type": "string"},
                                                          "t": {"type": "number"}, "marker": {"type": "string"}},
                         "required": ["command_id"]},
         "annotations": {"title": "Голосовой монтаж: ход работы", "readOnlyHint": False}},
        {"name": "voice_edit_done", "title": "Голосовой монтаж: команда выполнена",
         "description": "Закрыть взятую команду: reply — одна фраза владельцу, ok=false — не вышло.",
         "inputSchema": {"type": "object", "properties": {"command_id": {"type": "integer"}, "reply": {"type": "string"},
                                                          "ok": {"type": "boolean"}}, "required": ["command_id"]},
         "annotations": {"title": "Голосовой монтаж: команда выполнена", "readOnlyHint": False}},
    ]


def _brief(store: Any, command: dict) -> dict:
    ctx = command.get("context") or {}
    try:
        plan = store.get_clip_plan(int(command["clip_plan_id"]), include_segments=False)
        title = plan.get("title") or ""
    except KeyError:
        title = ""
    markers = VS.list_markers(store, command["clip_plan_id"])
    return {
        "command_id": command["id"], "clip_id": command["clip_plan_id"], "clip_title": title, "text": command["text"],
        "playhead": ctx.get("playhead"), "selected_layer": ctx.get("selected_layer"), "selection": ctx.get("selection"),
        "markers": [{"n": i + 1, "id": m["id"], "t": m["t"], "label": m["label"], "author": m["author"]}
                    for i, m in enumerate(markers)],
        "instructions": INSTRUCTIONS,
    }


def _own(store: Any, args: dict) -> dict:
    try:
        command = VS.get_command(store, int(args.get("command_id")))
    except (TypeError, ValueError):
        raise ValueError("нужен command_id") from None
    if command["status"] != "taken":
        raise ValueError(f"команда #{command['id']} не взята (статус {command['status']})")
    return command


def call(store: Any, name: str, args: dict) -> dict:
    """Результат инструмента (dict); ошибка — ``{ok: false, error}``."""
    try:
        if name == "voice_edit_next":
            wait = max(0.0, min(MAX_WAIT, float(args.get("wait_sec") or 0)))
            clip = int(args["clip_id"]) if args.get("clip_id") else None
            deadline = time.monotonic() + wait
            while True:
                command = VS.take_next(store, "claude-code:mcp", clip)
                if command or time.monotonic() >= deadline:
                    break
                time.sleep(POLL)
            if command is None:
                return {"ok": True, "command": None, "note": "команд нет"}
            tx = TX.open_tx(store, command)
            tx.step("Claude Code взял команду", kind="taken")
            EV.publish(command["clip_plan_id"], "command", command_id=command["id"], status="taken",
                       text=command["text"], brain="claude_sub")
            return {"ok": True, "command": _brief(store, command)}
        if name == "voice_edit_progress":
            command = _own(store, args)
            tx = TX.open_tx(store, command)
            if args.get("t") is not None:
                if args.get("marker"):
                    TX.VOICE_TOOLS["add_marker"](tx, {"t": args["t"], "label": args["marker"]})
                else:
                    tx.move_cursor(float(args["t"]), str(args.get("text") or ""))
            if args.get("text"):
                tx.step(str(args["text"]), kind="say")
            return {"ok": True, "command_id": command["id"]}
        if name == "voice_edit_done":
            command = _own(store, args)
            ok = args.get("ok") is not False
            done = TX.finish(store, command["id"], ok=ok, reply=str(args.get("reply") or ("Готово." if ok else "")),
                             error="" if ok else str(args.get("reply") or "не вышло"))
            return {"ok": True, "command_id": done["id"], "status": done["status"]}
    except (KeyError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": False, "error": f"нет инструмента {name}"}


def route_clip_call(store: Any, name: str, clip_id: int, args: dict) -> tuple[Any, bool] | None:
    """Клиповый вызов MCP, пока Claude Code ведёт голосовую команду этого клипа, — в её транзакцию. None — команды нет."""
    try:
        tx = TX.live_tx_for_clip(store, clip_id)
    except Exception:  # noqa: BLE001 - нет таблицы/сбой — обычный вызов
        return None
    if tx is None:
        return None
    return tx.run(name, {**args, "clip_id": clip_id})
