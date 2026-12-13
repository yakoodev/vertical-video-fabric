"""Пометки на кадре для ИИ-правок по HTTP (``app/frame_marks.py``): монтажка сохраняет, перечитывает, отмечает, удаляет."""

# Без from __future__ import annotations: FastAPI читает аннотации вида _auth: auth_dep в момент объявления.
from typing import Any, Callable

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse

from app import frame_marks as FM


def build_frame_marks_router(auth_dep: Any, get_store: Callable[[], Any]) -> APIRouter:
    router = APIRouter(tags=["Clip file"])

    def _clip(clip_plan_id: int) -> None:
        try:
            get_store().get_clip_plan(clip_plan_id, include_segments=False)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    def _own(clip_plan_id: int, mark_id: int) -> dict:
        try:
            item = FM.get(get_store(), mark_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if item["clip_plan_id"] != clip_plan_id:
            raise HTTPException(status_code=404, detail="пометка не из этого клипа")
        return item

    @router.get("/api/clip-plans/{clip_plan_id}/frame-marks", summary="✎ Пометки на кадре клипа и следующий номер")
    def api_list(clip_plan_id: int, _auth: auth_dep, status: str | None = None) -> dict:
        _clip(clip_plan_id)
        store = get_store()
        return {"items": FM.list_marks(store, clip_plan_id, status), "next_number": FM.next_number(store, clip_plan_id)}

    @router.post("/api/clip-plans/{clip_plan_id}/frame-marks", summary="✎ Сохранить пометки на кадре (цели, просьбы, снимок)")
    def api_create(clip_plan_id: int, _auth: auth_dep, payload: dict = Body(...)) -> dict:
        _clip(clip_plan_id)
        try:
            return FM.create(get_store(), clip_plan_id, payload)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/api/clip-plans/{clip_plan_id}/frame-marks/{mark_id}", summary="✎ Отметить цели сделанными / открыть")
    def api_status(clip_plan_id: int, mark_id: int, _auth: auth_dep, payload: dict = Body(...)) -> dict:
        _own(clip_plan_id, mark_id)
        labels = payload.get("labels") if isinstance(payload.get("labels"), list) else None
        try:
            return FM.set_status(get_store(), mark_id, str(payload.get("status") or ""), labels,
                                 str(payload.get("reply") or ""))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/api/clip-plans/{clip_plan_id}/frame-marks/{mark_id}", summary="✎ Удалить пометку")
    def api_delete(clip_plan_id: int, mark_id: int, _auth: auth_dep) -> dict:
        _own(clip_plan_id, mark_id)
        FM.delete(get_store(), clip_plan_id, mark_id)
        return {"ok": True}

    @router.get("/api/clip-plans/{clip_plan_id}/frame-marks/{mark_id}/image", summary="✎ Снимок кадра с метками")
    def api_image(clip_plan_id: int, mark_id: int, _auth: auth_dep) -> FileResponse:
        _own(clip_plan_id, mark_id)
        path = FM.image_path(get_store(), mark_id)
        if not path:
            raise HTTPException(status_code=404, detail="снимка нет")
        return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})

    return router
