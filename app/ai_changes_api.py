"""Панель «Изменения» по HTTP (``app/ai_changes.py``): что ИИ поменял в клипе с точки возврата, принять, откатить."""

# Без from __future__ import annotations: FastAPI читает аннотации вида _auth: auth_dep в момент объявления.
from typing import Any, Callable

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import ai_changes as AC
from app.clip_spec import SpecError


class AiChangesAction(BaseModel):
    session_id: int | None = Field(default=None, description="сессия из GET …/ai-changes (сверка, что список не устарел)")
    key: str | None = Field(default=None, max_length=200,
                            description="revert_key правки — откатить только её; пусто — всё")


def build_ai_changes_router(auth_dep: Any, get_store: Callable[[], Any]) -> APIRouter:
    router = APIRouter(tags=["Clip file"])

    @router.get("/api/clip-plans/{clip_plan_id}/ai-changes",
                summary="Изменения ИИ с точки возврата: добавлено / убрано / изменено")
    def api_ai_changes(clip_plan_id: int, _auth: auth_dep) -> dict:
        try:
            return AC.changes(get_store(), clip_plan_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/api/clip-plans/{clip_plan_id}/ai-changes/accept", summary="Принять всё, что сделал ИИ")
    def api_ai_changes_accept(clip_plan_id: int, _auth: auth_dep, payload: AiChangesAction | None = None) -> dict:
        try:
            return AC.accept(get_store(), clip_plan_id, payload.session_id if payload else None)
        except KeyError as exc:
            raise HTTPException(status_code=409, detail=str(exc).strip("'\"")) from exc

    @router.post("/api/clip-plans/{clip_plan_id}/ai-changes/revert",
                 summary="Откатить всё, что сделал ИИ, или одну правку (key)")
    def api_ai_changes_revert(clip_plan_id: int, _auth: auth_dep, payload: AiChangesAction | None = None) -> dict:
        payload = payload or AiChangesAction()
        try:
            return AC.revert(get_store(), clip_plan_id, payload.session_id, payload.key)
        except SpecError as exc:
            raise HTTPException(status_code=422, detail={"problems": exc.problems}) from exc
        except KeyError as exc:
            raise HTTPException(status_code=409, detail=str(exc).strip("'\"")) from exc

    return router
