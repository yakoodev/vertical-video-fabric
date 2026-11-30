"""REST каталога стилей (app/style_catalog.py): галерея, свои стили, кадр-образец, выбор стиля у клипа и проекта."""

# Без from __future__ import annotations: FastAPI читает аннотации вида _auth: auth_dep в момент объявления.
from typing import Any, Callable

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app import style_catalog as SC


class StyleBody(BaseModel):
    id: str | None = Field(default=None, description="латиница, цифры, дефис; нет — придумается сам (my-xxxxxx)")
    based_on: str | None = Field(default=None, description="id стиля, с которого снять копию")
    name: str | None = None
    category: str | None = None
    summary: str | None = None
    look: str | None = Field(default=None, description="как выглядит: свет, цвет, фактура, кадр")
    sound: str | None = Field(default=None, description="как звучит: голос, музыка, звуки")
    do: list[str] | None = None
    dont: list[str] | None = None
    palette: list[str] | None = None
    demo: str | None = Field(default=None, description="ссылка на пример: /feed?work=… или клип")
    prompt: str | None = Field(default=None, description="готовый промпт для ассистента")
    apply: str | None = Field(default=None, description="карточка оформления для apply_style (news, marker…)")


class ChoiceBody(BaseModel):
    style_id: str | None = Field(default=None, description="id стиля; пусто — снять выбор")


def _dump(model: BaseModel, **kwargs: Any) -> dict:
    return model.model_dump(**kwargs) if hasattr(model, "model_dump") else model.dict(**kwargs)


def _call(fn: Callable, *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
    except ValueError as exc:  # StyleError — тоже ValueError
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def build_style_catalog_router(auth_dep: Any, get_store: Callable[[], Any]) -> APIRouter:
    router = APIRouter()

    @router.get("/api/style-catalog", tags=["Brands"],
                summary="Каталог стилей: встроенные и свои карточки, общие правила режиссуры и техники")
    def api_catalog(_auth: auth_dep) -> dict:
        return SC.catalog_view()

    @router.get("/api/style-catalog/{style_id}", tags=["Brands"], summary="Карточка стиля")
    def api_style(style_id: str, _auth: auth_dep) -> dict:
        return SC.view(_call(SC.get_style, style_id))

    @router.post("/api/style-catalog", tags=["Brands"], summary="Свой стиль (based_on — копия встроенного)")
    def api_create(payload: StyleBody, _auth: auth_dep) -> dict:
        return SC.view(_call(SC.create_user_style, _dump(payload, exclude_none=True)))

    @router.patch("/api/style-catalog/{style_id}", tags=["Brands"], summary="Поправить свой стиль")
    def api_update(style_id: str, payload: StyleBody, _auth: auth_dep) -> dict:
        return SC.view(_call(SC.update_user_style, style_id, _dump(payload, exclude_unset=True)))

    @router.delete("/api/style-catalog/{style_id}", tags=["Brands"], summary="Удалить свой стиль")
    def api_delete(style_id: str, _auth: auth_dep) -> dict:
        return _call(SC.delete_user_style, get_store(), style_id)

    @router.post("/api/style-catalog/{style_id}/frame", tags=["Brands"], summary="Кадр-образец своего стиля")
    async def api_frame(style_id: str, _auth: auth_dep, file: UploadFile = File(...)) -> dict:
        data = await file.read(SC.MAX_FRAME_BYTES + 1)
        return SC.view(_call(SC.set_user_frame, style_id, data, file.filename or ""))

    @router.get("/media/style-catalog/{style_id}/frame", include_in_schema=False)
    def media_frame(style_id: str, _auth: auth_dep) -> FileResponse:
        path = _call(SC.frame_path, style_id)
        if path is None:
            raise HTTPException(status_code=404, detail="кадра нет")
        return FileResponse(path, media_type=SC.frame_media_type(path), headers={"Cache-Control": "private, max-age=86400"})

    @router.get("/media/style-catalog/{style_id}/demo", include_in_schema=False)
    def media_demo(style_id: str, _auth: auth_dep) -> FileResponse:
        path = _call(SC.demo_path, style_id)
        if path is None:
            raise HTTPException(status_code=404, detail="демо нет")
        return FileResponse(path, media_type=SC.demo_media_type(path), headers={"Cache-Control": "private, max-age=86400"})

    @router.get("/api/clip-plans/{clip_plan_id}/catalog-style", tags=["Brands"],
                summary="Стиль клипа: свой, проекта и действующий")
    def api_clip_style(clip_plan_id: int, _auth: auth_dep) -> dict:
        _call(get_store().get_clip_plan, clip_plan_id, include_segments=False)
        return SC.plan_choice(get_store(), clip_plan_id)

    @router.put("/api/clip-plans/{clip_plan_id}/catalog-style", tags=["Brands"], summary="Выбрать стиль клипа")
    def api_set_clip_style(clip_plan_id: int, payload: ChoiceBody, _auth: auth_dep) -> dict:
        _call(SC.set_clip_style, get_store(), clip_plan_id, payload.style_id)
        return SC.plan_choice(get_store(), clip_plan_id)

    @router.get("/api/projects/{project_id}/catalog-style", tags=["Brands"], summary="Стиль проекта")
    def api_project_style(project_id: int, _auth: auth_dep) -> dict:
        return {"project_id": project_id, "style_id": SC.project_style(get_store(), project_id)}

    @router.put("/api/projects/{project_id}/catalog-style", tags=["Brands"],
                summary="Выбрать стиль проекта (клипам без своего)")
    def api_set_project_style(project_id: int, payload: ChoiceBody, _auth: auth_dep) -> dict:
        return {"project_id": project_id,
                "style_id": _call(SC.set_project_style, get_store(), project_id, payload.style_id)}

    return router
