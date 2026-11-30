"""Замки и закрепления человека по HTTP: инспектор слоя и заголовки дорожек таймлайна (docs/specs/human-overrides.md).

Ставит и снимает их только владелец: запрос агента (токен без куки входа) — 403. Записи идут от имени сервиса
(``acting_as(None)``) и без снимка истории: замок — не правка монтажа, Ctrl+Z его не трогает.
"""

# Без from __future__ import annotations: FastAPI читает аннотации вида _auth: auth_dep в момент объявления.
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth import is_agent_request
from app.clip_settings import normalize_render_settings
from app.human_edits import acting_as, clear_pins, marks_of, set_lock


class LockRequest(BaseModel):
    layer_id: str | None = Field(default=None, max_length=32)
    track: str | None = Field(default=None, max_length=16, description="g0…g7, audio, camera, inserts")
    locked: bool = True


class UnpinRequest(BaseModel):
    layer_id: str = Field(min_length=1, max_length=32)
    paths: list[str] | None = Field(default=None, description="нет — снять все закрепления слоя")


def build_human_edits_router(auth_dep: Any, get_store: Callable[[], Any]) -> APIRouter:
    router = APIRouter(tags=["Clip file"])

    def _render(clip_plan_id: int) -> dict:
        try:
            plan = get_store().get_clip_plan(clip_plan_id, include_segments=False)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return normalize_render_settings(plan.get("render_settings") or {})

    def _view(render: dict) -> dict:
        overrides, locks = marks_of(render)
        return {"overrides": overrides, "locks": {"layers": locks.get("layers") or [], "tracks": locks.get("tracks") or []}}

    def _owner_only(request: Request) -> None:
        if is_agent_request(request):
            raise HTTPException(status_code=403, detail="замки и закрепления ставит и снимает только владелец")

    def _save(clip_plan_id: int, render: dict) -> dict:
        with acting_as(None):
            get_store().set_clip_plan_render_settings(clip_plan_id, render)
        return _view(_render(clip_plan_id))

    @router.get("/api/clip-plans/{clip_plan_id}/agent-guard",
                summary="🔒 Что агентам трогать нельзя и какие свойства закрепил человек")
    def api_agent_guard(clip_plan_id: int, _auth: auth_dep) -> dict:
        return _view(_render(clip_plan_id))

    @router.post("/api/clip-plans/{clip_plan_id}/agent-guard/lock",
                 summary="🔒 Запереть/отпереть слой или дорожку для агентов")
    def api_agent_guard_lock(clip_plan_id: int, payload: LockRequest, request: Request, _auth: auth_dep) -> dict:
        _owner_only(request)
        render = _render(clip_plan_id)
        try:
            render = set_lock(render, locked=payload.locked, layer_id=payload.layer_id, track=payload.track)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _save(clip_plan_id, render)

    @router.post("/api/clip-plans/{clip_plan_id}/agent-guard/unpin",
                 summary="📌 Снять закрепление свойств слоя: агент снова может их менять")
    def api_agent_guard_unpin(clip_plan_id: int, payload: UnpinRequest, request: Request, _auth: auth_dep) -> dict:
        _owner_only(request)
        return _save(clip_plan_id, clear_pins(_render(clip_plan_id), payload.layer_id, payload.paths))

    return router
