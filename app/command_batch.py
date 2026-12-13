"""``command_batch`` — несколько правок клипа одним вызовом, одной транзакцией и одной отменой.

Правило MCP из filmcraft (``docs/agents.md``, «Conventions»: ``command_batch``): агент, который ставит десять слоёв
и двигает камеру, делает это одним вызовом — меньше кругов и нет «полуправки», если пятая команда не прошла.

* Каждая команда — ``{name, arguments}`` инструмента клипа (того же клипа: ``clip_id`` внутри не нужен). Аргументы
  всех команд сверяются со схемами ДО первой правки (app/tool_args.py): неизвестный инструмент или аргумент — отказ
  всего пакета с номером команды и перечнем допустимого, клип не тронут.
* Команды идут по порядку тем же ``run_tool``, что и одиночные вызовы (замки человека, паузы монтажа, честность
  ``not_checked`` — всё как обычно), в одном контексте: снимок истории — один, перед первой правкой, поэтому Ctrl+Z
  в монтажке откатывает весь пакет. Голосовая команда («Claude по подписке») ведёт пакет своей транзакцией.
* ``atomic`` (по умолчанию да): команда не прошла — клип возвращается к состоянию до пакета (app/clip_history.restore),
  снимок пакета убирается из истории, в ответе — какая команда и почему. ``atomic: false`` — успешные остаются,
  ответ перечисляет не прошедшие.
* Внутри пакета нельзя: сам ``command_batch``, рендер, удаление и публикацию, платные инструменты — их зовут отдельно
  (у них свои подтверждения и очереди).
"""

from __future__ import annotations

from typing import Any

from app.tool_core import ImageResult, Tool, ToolContext, ToolError, _obj

NAME = "command_batch"
MAX_COMMANDS = 40
LABEL = "пакет правок"
# Не внутри пакета: свои очереди, подтверждения и деньги (их отмена — не откат клипа).
FORBIDDEN = {NAME, "render_clip", "render_cancel", "delete_clip", "approve_publication", "submit_for_approval",
             "publish_clip", "feed_add_version", "feed_mark_posted"}
COMMAND_KEYS = ("name", "arguments")


def _commands(args: dict) -> list[dict]:
    raw = args.get("commands")
    if not isinstance(raw, list) or not raw:
        raise ToolError("commands — непустой список [{name, arguments}]")
    if len(raw) > MAX_COMMANDS:
        raise ToolError(f"в пакете {len(raw)} команд — не больше {MAX_COMMANDS}; раздели на несколько пакетов")
    return raw


def _prepare(ctx: ToolContext, raw: list) -> tuple[list[tuple[str, dict]], list[str]]:
    """Сверить все команды до первой правки → (команды, проблемы)."""
    from app import agent_tools, modules
    from app.tool_args import check_args, expected_text

    prepared: list[tuple[str, dict]] = []
    problems: list[str] = []
    for i, item in enumerate(raw):
        where = f"commands[{i}]"
        if not isinstance(item, dict):
            problems.append(f"{where}: объект {{name, arguments}}")
            continue
        extra = sorted(set(item) - set(COMMAND_KEYS))
        if extra:
            problems.append(f"{where}: неизвестные поля {', '.join(extra)} — команда это {{name, arguments}} "
                            "(аргументы инструмента — внутри arguments)")
            continue
        name = str(item.get("name") or "").strip()
        arguments = item.get("arguments") if item.get("arguments") is not None else {}
        if not isinstance(arguments, dict):
            problems.append(f"{where}.arguments: объект с аргументами инструмента {name}")
            continue
        if not name:
            problems.append(f"{where}.name: имя инструмента (find_tools)")
            continue
        if name in FORBIDDEN:
            problems.append(f"{where}: {name} в пакете нельзя — зови его отдельно")
            continue
        try:
            tool = agent_tools.get_tool(name)
        except KeyError:
            import difflib

            near = difflib.get_close_matches(name, sorted(agent_tools.callable_tool_names()), n=3, cutoff=0.6)
            problems.append(f"{where}: нет инструмента {name}" + (f" — может, {', '.join(near)}?" if near else ""))
            continue
        if tool.scope != "clip":
            problems.append(f"{where}: {name} — не правка клипа (scope {tool.scope}); в пакете только инструменты клипа")
            continue
        if "paid" in (tool.cost or ()):
            problems.append(f"{where}: {name} платный — зови отдельно (у платного своё подтверждение)")
            continue
        if not modules.tool_enabled(name, getattr(ctx, "store", None)):
            problems.append(f"{where}: {name} — модуль выключен")
            continue
        arguments = dict(arguments)
        target = arguments.pop("clip_id", None)
        if target not in (None, "") and str(target) != str(ctx.clip_plan_id):
            problems.append(f"{where}: clip_id {target} — пакет правит один клип ({ctx.clip_plan_id}); clip_id внутри не нужен")
            continue
        bad = check_args(tool, dict(arguments))
        if bad:
            schema = tool.parameters if isinstance(tool.parameters, dict) else {}
            props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
            problems.append(f"{where} ({name}): " + "; ".join(bad.get("problems") or [bad.get("error", "")])
                            + f". Ожидаются: {expected_text(props, list(schema.get('required') or []))}")
            continue
        prepared.append((name, arguments))
    return prepared, problems


def _brief(result: Any) -> Any:
    if isinstance(result, ImageResult):
        return {"image": True, **(result.info or {}), "note": "картинка в пакете не передаётся — view_frame отдельно"}
    return result


def _history_top(store: Any, clip_id: int) -> int:
    try:
        row = store.db.query_one("SELECT MAX(id) AS id FROM clip_plan_history WHERE clip_plan_id = ?", (clip_id,))
        return int(row["id"] or 0) if row else 0
    except Exception:  # noqa: BLE001 - фейковые хранилища тестов
        return 0


def _drop_batch_snapshots(store: Any, clip_id: int, after_id: int) -> None:
    """Снимки, что пакет положил в историю (откат вернул клип как был — шаг назад тут ни к чему). Снимок голосовой
    команды («Голос #N») остаётся: его ждёт отмена команды целиком."""
    try:
        store.db.execute("DELETE FROM clip_plan_history WHERE clip_plan_id = ? AND id > ? AND label NOT LIKE 'Голос #%'",
                         (clip_id, int(after_id)))
    except Exception:  # noqa: BLE001
        pass


def h_command_batch(ctx: ToolContext, args: dict) -> dict:
    from app import agent_repro, agent_tools
    from app.clip_history import capture, restore

    raw = _commands(args)
    atomic = args.get("atomic") is not False
    prepared, problems = _prepare(ctx, raw)
    if problems:
        return {"ok": False, "error": f"пакет не принят — клип не тронут: {problems[0]}", "problems": problems,
                "applied": 0, "code": -32602}
    clip_id = ctx.plan_id
    before = capture(ctx.store, clip_id) if atomic else None
    top = _history_top(ctx.store, clip_id)
    results: list[dict] = []
    failed: dict | None = None
    with agent_repro.silent():  # в журнал клипа идёт сам пакет, а не его команды
        for index, (name, arguments) in enumerate(prepared):
            result, ok = agent_tools.run_tool(ctx, name, arguments, validate=True)
            row = {"index": index, "name": name, "ok": ok, "result": _brief(result)}
            results.append(row)
            if not ok and failed is None:
                failed = row
                if atomic:
                    break
    if failed is not None and atomic:
        if ctx.changed and before is not None:
            restore(ctx.store, clip_id, before)
            _drop_batch_snapshots(ctx.store, clip_id, top)
        err = failed["result"].get("error") if isinstance(failed["result"], dict) else ""
        return {"ok": False, "rolled_back": True, "applied": 0,
                "error": f"команда {failed['index']} ({failed['name']}) не прошла: {err} — весь пакет откатан, клип как был",
                "failed_index": failed["index"], "results": results,
                "next": "исправь эту команду и пришли пакет целиком снова"}
    bad = [r for r in results if not r["ok"]]
    out: dict = {"ok": not bad, "applied": len(results) - len(bad), "results": results,
                 "undo": "одна отмена: Ctrl+Z в монтажке вернёт клип как до пакета"}
    if bad:
        out["error"] = f"не прошли команды {', '.join(str(r['index']) for r in bad)} (atomic: false — остальные применены)"
        out["failed"] = [r["index"] for r in bad]
    return out


def tools() -> list[Tool]:
    command = _obj({"name": {"type": "string", "description": "инструмент клипа (add_layers, update_layer, set_camera…)"},
                    "arguments": {"type": "object", "description": "его аргументы, без clip_id"}}, ["name"])
    return [
        Tool(
            NAME, "Пакет правок",
            "Несколько правок ЭТОГО клипа одним вызовом: commands [{name, arguments}] — инструменты клипа по порядку "
            "(add_layers, update_layer, remove_layers, set_camera, trim_piece…; clip_id внутри не нужен). Все "
            "аргументы сверяются ДО первой правки: ошибка в любой — отказ пакета с номером команды, клип не тронут. "
            "Одна отмена на пакет (Ctrl+Z). atomic (по умолчанию true): команда не прошла — весь пакет откатывается; "
            "false — успешные остаются. Нельзя внутри: рендер, удаление, публикация, платное. До 40 команд. "
            "/ Several clip edits in one call, validated up front, one undo step, all-or-nothing by default.",
            _obj({"commands": {"type": "array", "items": command, "minItems": 1, "maxItems": MAX_COMMANDS},
                  "atomic": {"type": "boolean", "description": "true (по умолчанию) — всё или ничего"}}, ["commands"]),
            h_command_batch, mutating=True,
            label=lambda a: f"Пакет правок ({len(a.get('commands') or [])})",
        ),
    ]
