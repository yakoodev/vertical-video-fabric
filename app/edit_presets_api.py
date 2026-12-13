"""REST пресетов монтажа (app/edit_presets.py): список, выбор у клипа (ставит образ, субтитры, музыку) и у проекта."""

# Без from __future__ import annotations: FastAPI читает аннотации вида _auth: auth_dep в момент объявления.
from typing import Any, Callable

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import edit_presets as EP


class ApplyEditPresetBody(BaseModel):
    preset: str = Field(description="id пресета монтажа (talk_stream, podcast, top_list…)")
    project_default: bool = Field(default=False, description="заодно сделать пресетом проекта клипа")


class ProjectEditPresetBody(BaseModel):
    preset: str | None = Field(default=None, description="id пресета; пусто — снять выбор")


def _call(fn: Callable, *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def build_edit_presets_router(auth_dep: Any, get_store: Callable[[], Any]) -> APIRouter:
    router = APIRouter()

    @router.get("/api/edit-presets", tags=["Render"], summary="Пресеты монтажа: шапка и правила словами")
    def api_edit_presets(_auth: auth_dep) -> list[dict]:
        return [{**EP.header(p), "rules": p["rules"]} for p in EP.presets()]

    @router.get("/api/clip-plans/{clip_plan_id}/edit-preset", tags=["Render"],
                summary="Пресет монтажа клипа: свой, проекта и действующий")
    def api_clip_edit_preset(clip_plan_id: int, _auth: auth_dep) -> dict:
        return _call(EP.plan_choice, get_store(), clip_plan_id)

    @router.post("/api/clip-plans/{clip_plan_id}/apply-edit-preset", tags=["Render"],
                 summary="Поставить клипу пресет монтажа: образ, субтитры, музыка, отметка")
    def api_apply_edit_preset(clip_plan_id: int, payload: ApplyEditPresetBody, _auth: auth_dep) -> dict:
        return _call(EP.apply_preset, get_store(), clip_plan_id, payload.preset,
                     project_default=payload.project_default)

    @router.get("/api/projects/{project_id}/edit-preset", tags=["Render"], summary="Пресет монтажа проекта")
    def api_project_edit_preset(project_id: int, _auth: auth_dep) -> dict:
        return {"project_id": project_id, "preset": EP.project_preset(get_store(), project_id)}

    @router.put("/api/projects/{project_id}/edit-preset", tags=["Render"],
                summary="Выбрать пресет монтажа проекта (клипам без своего)")
    def api_set_project_edit_preset(project_id: int, payload: ProjectEditPresetBody, _auth: auth_dep) -> dict:
        return {"project_id": project_id,
                "preset": _call(EP.set_project_preset, get_store(), project_id, payload.preset)}

    return router
