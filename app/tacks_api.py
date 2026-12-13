"""Метки агента на таймлайне и дубли по HTTP (``app/tacks.py``, ``app/takes.py``): монтажка читает, отвечает, выбирает.

Метки: список, поставить (для агентов по REST, ``tools/vvf.py``), ответ владельца в ветке или кнопкой, закрыть, удалить.
Дубли: список, выбрать (кнопка или клавиша T), оставить нынешнее вариантом («＋ Дубль»), убрать вариант — те же функции,
что у инструментов агента, со снимком истории перед правкой (Ctrl+Z возвращает прежний вариант).
"""

# Без from __future__ import annotations: FastAPI читает аннотации вида _auth: auth_dep в момент объявления.
from typing import Any, Callable

from fastapi import APIRouter, Body, HTTPException

from app import tacks as TC
from app import takes as TK


def build_tacks_router(auth_dep: Any, get_store: Callable[[], Any]) -> APIRouter:
    router = APIRouter(tags=["Clip file"])

    def _clip(clip_plan_id: int) -> None:
        try:
            get_store().get_clip_plan(clip_plan_id, include_segments=False)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/api/clip-plans/{clip_plan_id}/tacks", summary="📌 Метки агента на таймлайне: вопросы, заметки, ответы")
    def api_list(clip_plan_id: int, _auth: auth_dep, status: str | None = None) -> dict:
        _clip(clip_plan_id)
        return {"items": TC.list_tacks(get_store(), clip_plan_id, status)}

    @router.post("/api/clip-plans/{clip_plan_id}/tacks", summary="📌 Поставить метку на отрезок (агент по REST)")
    def api_create(clip_plan_id: int, _auth: auth_dep, payload: dict = Body(...)) -> dict:
        _clip(clip_plan_id)
        try:
            return TC.create(get_store(), clip_plan_id, payload, author=str(payload.get("author") or TC.AGENT))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/clip-plans/{clip_plan_id}/tacks/{tack_id}/reply",
                 summary="📌 Ответ владельца: текст, кнопка-ответ (choice), закрыть/открыть (status)")
    def api_reply(clip_plan_id: int, tack_id: int, _auth: auth_dep, payload: dict = Body(...)) -> dict:
        by = TC.AGENT if payload.get("by") == TC.AGENT else TC.OWNER
        try:
            return TC.reply(get_store(), clip_plan_id, tack_id, by, text=str(payload.get("text") or ""),
                            choice=payload.get("choice"), status=payload.get("status"),
                            reanchor=bool(payload.get("reanchor")))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/api/clip-plans/{clip_plan_id}/tacks/{tack_id}", summary="📌 Удалить метку")
    def api_delete(clip_plan_id: int, tack_id: int, _auth: auth_dep) -> dict:
        try:
            TC.delete(get_store(), clip_plan_id, tack_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
        return {"ok": True}

    # ------------------------------------------------------------------ дубли

    def _run(clip_plan_id: int, fn: Callable[[Any, dict], dict], args: dict, label: str) -> dict:
        from app.clip_history import snapshot
        from app.tool_core import ToolContext, ToolError

        _clip(clip_plan_id)
        store = get_store()
        ctx = ToolContext(store=store, clip_plan_id=clip_plan_id, on_first_change=lambda: snapshot(store, clip_plan_id, label))
        try:
            return fn(ctx, args)
        except ToolError as exc:
            detail = str(exc) + (f": {'; '.join(map(str, exc.problems))}" if exc.problems else "")
            raise HTTPException(status_code=400, detail=detail) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc

    @router.get("/api/clip-plans/{clip_plan_id}/takes", summary="🎬 Дубли слоёв и кусков: варианты, какой выбран")
    def api_takes(clip_plan_id: int, _auth: auth_dep) -> dict:
        _clip(clip_plan_id)
        return TK.view(get_store(), clip_plan_id)

    @router.post("/api/clip-plans/{clip_plan_id}/takes/select",
                 summary="🎬 Выбрать дубль: {target, id | piece, take | step}")
    def api_take_select(clip_plan_id: int, _auth: auth_dep, payload: dict = Body(...)) -> dict:
        from app.takes_tools import select_take

        args = {k: payload[k] for k in ("target", "id", "piece", "take", "step", "keep_only") if k in payload}
        return _run(clip_plan_id, select_take, args, "дубль: другой вариант")

    @router.post("/api/clip-plans/{clip_plan_id}/takes/keep",
                 summary="🎬 Оставить нынешний слой/кусок вариантом и править копию: {target, id | piece, label}")
    def api_take_keep(clip_plan_id: int, _auth: auth_dep, payload: dict = Body(...)) -> dict:
        from app.takes_tools import keep_current

        args = {k: payload[k] for k in ("target", "id", "piece", "label") if k in payload}
        return _run(clip_plan_id, keep_current, args, "дубль: новый вариант")

    @router.post("/api/clip-plans/{clip_plan_id}/takes/remove", summary="🎬 Убрать невыбранный дубль")
    def api_take_remove(clip_plan_id: int, _auth: auth_dep, payload: dict = Body(...)) -> dict:
        from app.takes_tools import remove_take

        args = {k: payload[k] for k in ("target", "id", "piece", "take") if k in payload}
        return _run(clip_plan_id, remove_take, args, "дубль убран")

    return router
