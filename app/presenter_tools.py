"""Инструменты агента «Ведущая» (app/presenter.py): заказать 3D-героиню под голос клипа и поставить её слоем."""

from __future__ import annotations

from typing import Any

from app import presenter as P
from app import presenter_cues as C
from app.tool_core import ASSET_OWNER_PARAMS, Tool, ToolContext, ToolError, _assets_project, _obj


def _call(fn: Any, *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except KeyError as exc:
        raise ToolError(str(exc).strip("'\"")) from exc
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


def h_create(ctx: ToolContext, args: dict) -> dict:
    clip_id = ctx.clip_plan_id if ctx.clip_plan_id is not None else args.get("clip_id")
    project_id = _assets_project(ctx, args)
    if args.get("asset_id") not in (None, ""):
        from app.asset_scope import allowed, refusal

        asset = _call(ctx.store.get_montage_asset, int(args["asset_id"]))
        if not ctx.trusted_assets and not allowed(asset, project_id):
            raise ToolError(refusal(ctx.store, asset, project_id))
    given = {k: args[k] for k in ("asset_id", "start", "end", "at", "words", "text", "framing", "label") if args.get(k) is not None}
    cues = {k: args[k] for k in ("gestures", "emotions") if args.get(k) is not None}
    if args.get("auto") is False:
        cues = {"gestures": "none", "emotions": "none", **cues}
    job = _call(P.create, ctx.store, clip_id=clip_id, project_id=project_id, **given, **cues)
    return {"ok": True, **job, "next": _next(job)}


def h_status(ctx: ToolContext, args: dict) -> dict:
    project_id = _assets_project(ctx, args)
    if args.get("job_id") in (None, "", 0):
        return {"jobs": P.list_jobs(ctx.store, project_id, limit=int(args.get("limit") or 10))}
    job = _call(P.view, ctx.store, int(args["job_id"]))
    if project_id is not None and job["project_id"] is not None and int(job["project_id"]) != int(project_id):
        raise ToolError(f"задание #{job['job_id']} из другого проекта")
    return {**job, "next": _next(job)}


def _next(job: dict) -> str:
    if job["status"] == "done":
        return "поставь layers через add_layers (место и размер можно менять, start и from — нет: рот попадёт мимо голоса)"
    if job["status"] in ("failed", "cancelled"):
        return "исправь причину и закажи снова presenter_create — готовые кадры не перерисуются"
    return f"рисует компьютер с моделью (≈ {max(1, round(job['duration_sec'] * 0.15))} мин); статус — " \
           f"presenter_status(job_id: {job['job_id']})"


_AT = {"description": "секунда от начала взятого голоса или слово из речи («привет», второе такое — «привет#2»)",
       "type": ["number", "string"]}


def tools() -> list[Tool]:
    return [
        Tool("presenter_create", "Ведущая под голос",
             "3D-ведущая vtubika.store говорит голосом клипа (clip_id: речь клипа, start/end — секунды клипа) или файла "
             "со звуком (asset_id; at — где он звучит в клипе): рот по звуку, моргание, дыхание, кивки, немного жестов и "
             "эмоций по словам. Результат — видео с прозрачным фоном и готовые слои. gestures и emotions заменяют "
             "автоматические; жестов давай мало — один на 12–15 секунд, к слову. text — точный сценарий, если голос "
             "читает его (иначе слова из субтитров клипа или распознаются). Кадры рисует компьютер с моделью через "
             "очередь — жди presenter_status. / Order the 3D presenter lip-synced to a clip or an audio asset "
             "(transparent video).",
             _obj({**ASSET_OWNER_PARAMS, "asset_id": {"type": "integer", "description": "файл со звуком вместо речи клипа"},
                   "start": {"type": "number", "minimum": 0}, "end": {"type": "number"},
                   "at": {"type": "number", "minimum": 0, "description": "с asset_id: секунда клипа, где звучит голос"},
                   "text": {"type": "string"},
                   "words": {"type": "array", "items": {"type": "object", "properties": {
                       "word": {"type": "string"}, "start": {"type": "number"}, "end": {"type": "number"}},
                       "required": ["word", "start", "end"]}},
                   "gestures": {"type": "array", "items": {"type": "object", "properties": {
                       "gesture": {"type": "string", "enum": list(C.GESTURES)}, "at": _AT,
                       "dur": {"type": "number", "minimum": C.GESTURE_MIN, "maximum": C.GESTURE_MAX},
                       "side": {"type": "string", "enum": list(C.SIDES), "description": "рука: R, L или B — обе"},
                       "wag": {"type": "boolean", "description": "покачивать рукой"}}, "required": ["gesture", "at"]}},
                   "emotions": {"type": "array", "items": {"type": "object", "properties": {
                       "emotion": {"type": "string", "enum": list(C.EMOTIONS)}, "at": _AT, "dur": {"type": "number"},
                       "w": {"type": "number", "minimum": 0.1, "maximum": 1}}, "required": ["emotion", "at"]}},
                   "auto": {"type": "boolean", "description": "false — без автоматических жестов и эмоций"},
                   "framing": {"type": "string", "enum": list(C.FRAMINGS)}, "label": {"type": "string"}}),
             h_create, scope="global", cost=("cpu", "ram"),
             label=lambda a: "Ведущая под голос" + (f" файла {a['asset_id']}" if a.get("asset_id") else " клипа")),
        Tool("presenter_status", "Ведущая: статус",
             "Задание ведущей: status, progress, у готового asset_id и layers — слои для add_layers. Без job_id — "
             "последние задания проекта. / 3D presenter job status.",
             _obj({**ASSET_OWNER_PARAMS, "job_id": {"type": "integer"}, "limit": {"type": "integer"}}),
             h_status, scope="global"),
    ]
