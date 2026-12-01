"""MCP: клип против референса цифрами (``compare_to_reference``), лист «референс против нашего»
(``reference_compare_sheet``) — ``app/reference_compare.py``; кадры «до | после» правки (``fix_proof``) —
``app/fix_proof.py``. Ничего не меняют в клипе."""

from __future__ import annotations

from pathlib import Path

from app.tool_core import ImageResult, Tool, ToolContext, ToolError, _obj

RULE = "референс — образец приёмов: бери темп, склейки и камеру цифрами, чужие кадры и музыку не переиспользуй"


def _bound(ctx: ToolContext, args: dict) -> None:
    """Чат проекта видит только свои референсы (как references_tools)."""
    from app import references as R

    if ctx.project_hint in (None, "") or args.get("reference_id") in (None, ""):
        return
    try:
        ref = R.get_reference(ctx.store, int(args["reference_id"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise ToolError("нет такого референса (references_list)") from exc
    if int(ref["project_id"]) != int(ctx.project_hint):
        raise ToolError(f"референс #{ref['id']} из проекта #{ref['project_id']} — здесь он недоступен")


def h_compare_to_reference(ctx: ToolContext, args: dict) -> dict:
    from app import reference_compare as RC

    _bound(ctx, args)
    try:
        result = RC.compare_to_reference(ctx.store, ctx.plan_id, args.get("reference_id"))
    except RC.CompareError as exc:
        raise ToolError(f"compare_to_reference: {exc}") from None
    except RuntimeError as exc:
        raise ToolError(f"compare_to_reference: файл не разобран — {str(exc)[:300]}") from None
    return {"ok": True, "summary": result["summary"], "lines": result["lines"],
            "findings": [f for f in result["findings"] if f["status"] != "ok"],
            "reference_id": result["reference_id"], "render_clip_id": result.get("render_clip_id"),
            "basis": result["basis"], "ours": result["ours"], "reference": result["reference"],
            "not_checked": result["not_checked"], **({"render_stale": result["render_stale"]}
                                                      if result.get("render_stale") else {}),
            "hint": "! — расхождение с рефом цифрами: правь, если владелец просил «как в рефе»; лист кадров рядом — "
                    "reference_compare_sheet. " + RULE}


def h_reference_compare_sheet(ctx: ToolContext, args: dict) -> object:
    from app import reference_compare as RC

    _bound(ctx, args)
    try:
        out = RC.compare_sheet(ctx.store, ctx.plan_id, args.get("reference_id"), int(args.get("rows") or RC.SHEET_ROWS))
    except RC.CompareError as exc:
        raise ToolError(f"reference_compare_sheet: {exc}") from None
    except RuntimeError as exc:
        raise ToolError(f"reference_compare_sheet: кадры не сняты — {str(exc)[:300]}") from None
    info = {k: out[k] for k in ("clip_id", "reference_id", "render_clip_id", "rows", "url")}
    info["how"] = "строка — та же доля длины: слева REF (референс), справа OURS (наш последний рендер). " + RULE
    return ImageResult(Path(out["path"]).read_bytes(), "image/jpeg", info)


def h_fix_proof(ctx: ToolContext, args: dict) -> object:
    from app.fix_proof import ProofError, clip_proof

    try:
        out = clip_proof(ctx.store, ctx.plan_id, args.get("t"), before_render_id=args.get("before_render_id"),
                         after_render_id=args.get("after_render_id"), region=args.get("region"))
    except ProofError as exc:
        raise ToolError(f"fix_proof: {exc}") from None
    except RuntimeError as exc:
        raise ToolError(f"fix_proof: кадры не сняты — {str(exc)[:300]}") from None
    info = {k: out[k] for k in ("before_render_id", "after_render_id", "t", "url") if k in out}
    info["how"] = ("слева BEFORE — прошлый рендер, справа AFTER — нынешний, та же секунда готового файла"
                   + (" и рамка области" if out.get("region") else "") + ". Пишешь «исправлено» в gauntlet_log — "
                   "дай тот же t (и region): доказательство приложится к пункту само")
    return ImageResult(Path(out["path"]).read_bytes(), "image/jpeg", info)


_REF = {"type": "integer", "description": "референс проекта (references_list); без него — главный или первый готовый "
                                          "видео-референс проекта клипа"}


def tools() -> list[Tool]:
    return [
        Tool(
            "compare_to_reference", "Сравниваю с референсом",
            "Наш клип против референса ЦИФРАМИ, одной меркой для обоих: склеек в минуту, средний план (склейка раз "
            "в N с), доля планов с движением камеры (наезд/отъезд/панорама/тряска — оптический поток по каждому "
            "плану), доля кадров с надписями (грубая оценка по картинке), громкость LUFS. Ответ — строки «у рефа "
            "склейка раз в 1.2 с, у тебя раз в 3.1 с → режь чаще: ≈ 25 склеек на твои 30 с». Наш — последний "
            "готовый рендер; рендера нет — по стыкам кусков плана (камера, надписи, громкость тогда не "
            "сравниваются). Ничего не меняет. / Compare the clip with a project reference by numbers.",
            _obj({"reference_id": _REF}),
            h_compare_to_reference, cost=("cpu",),
            label=lambda a: "Сравниваю с референсом" + (f" #{a['reference_id']}" if a.get("reference_id") else ""),
        ),
        Tool(
            "reference_compare_sheet", "Лист: референс и наш",
            "Лист «референс против нашего»: rows строк (6, до 12), в строке кадр референса (REF) и кадр нашего "
            "последнего рендера (OURS) на той же доле длины — видно, где у рефа крупнее, ярче, плотнее текст и "
            "где у нас пусто. Картинка в ответе; считается просмотром рендера перед сдачей. / Side-by-side "
            "contact sheet: reference frame vs our frame at matching relative times.",
            _obj({"reference_id": _REF, "rows": {"type": "integer", "minimum": 2, "maximum": 12}}),
            h_reference_compare_sheet, cost=("cpu",),
            label=lambda a: "Собираю лист «референс и наш»",
        ),
        Tool(
            "fix_proof", "Кадры до и после правки",
            "Доказательство правки находки QC: кадр прошлого рендера (BEFORE) и нынешнего (AFTER) в одну секунду "
            "готового файла t, рядом; region [x0, y0, x1, y1] в долях кадра — рамка вокруг места. По умолчанию "
            "«до» — рендер перед последним, «после» — последний (или before_render_id / after_render_id). Зови, "
            "когда пишешь «исправлено» (ИИ-монтажёр, MCP, проверяющий): в gauntlet_log пункт fixed с тем же t "
            "получает кадры сам. / Before/after frames of a fix at the finding's timecode.",
            _obj({"t": {"type": ["number", "string"], "description": "секунда готового файла находки (12.3 или «0:12»)"},
                  "region": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4,
                             "description": "[x0, y0, x1, y1] в долях кадра 0..1"},
                  "before_render_id": {"type": "integer"}, "after_render_id": {"type": "integer"}}, ["t"]),
            h_fix_proof, cost=("cpu",),
            label=lambda a: f"Кадры до и после на {a.get('t')} с",
        ),
    ]
