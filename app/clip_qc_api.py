"""HTTP: проверка готового ролика (app/clip_qc.py) и таблица кругов проверяющего (app/gauntlet.py).

* ``POST /api/clip-plans/{id}/qc`` — проверить последний готовый рендер клипа: тело
  ``{holds?: [[a, b]], platforms?: [...], tiles?: 12, tiles_per_sec?: 4, faces?: true}`` → ✗/!/✓ находки,
  таблица площадок, лист кадров с зонами, что не проверено. Результат запоминается (``GET`` — последний).
* ``GET /api/clip-plans/{id}/qc/sheet.jpg`` — лист кадров последней проверки.
* ``GET /api/clip-plans/{id}/gauntlet`` — круги независимого проверяющего; ``POST …/gauntlet/rounds`` — дописать круг.
* ``POST /api/clip-plans/{id}/reference-compare`` ``{reference_id?}`` — клип против референса цифрами
  (app/reference_compare.py), ``GET`` — последнее сравнение и готовые видео-референсы проекта; ``POST
  …/reference-compare/sheet`` ``{reference_id?, rows?}`` — лист «референс и наш», ``GET …/sheet.jpg`` — он сам.
* ``GET /api/qc-proofs/{name}`` — кадры «до | после» правки (app/fix_proof.py).

Роутер собирается функцией, как ``app/quality_lint_api.py``.
"""

# Без from __future__ import annotations: FastAPI читает аннотации вида _auth: auth_dep при объявлении.
from typing import Any, Callable

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse


def build_clip_qc_router(auth_dep: Any, get_store: Callable[[], Any]) -> APIRouter:
    router = APIRouter(tags=["Clip plans"])

    def _plan(clip_plan_id: int) -> None:
        try:
            get_store().get_clip_plan(clip_plan_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/api/clip-plans/{clip_plan_id}/qc",
                 summary="🎞 Проверка готового ролика: застывшее, вспышки, чёрное, концовка, крючок, громкость, площадки")
    def api_run_qc(clip_plan_id: int, _auth: auth_dep, body: dict = Body(default={})) -> dict:  # type: ignore[valid-type]
        from app.clip_qc import check_clip

        _plan(clip_plan_id)
        body = body if isinstance(body, dict) else {}
        try:
            tiles = int(body["tiles"]) if body.get("tiles") not in (None, "") else None
            tps = float(body["tiles_per_sec"]) if body.get("tiles_per_sec") not in (None, "") else None
            return check_clip(get_store(), clip_plan_id, holds=body.get("holds"), platforms=body.get("platforms"),
                              tiles=tiles, tiles_per_sec=tps, faces=body.get("faces", True) is not False,
                              ignore=body.get("ignore_regions"))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (RuntimeError, FileNotFoundError) as exc:
            raise HTTPException(status_code=422, detail=f"не удалось проверить файл: {str(exc)[:300]}") from exc

    @router.get("/api/clip-plans/{clip_plan_id}/qc", summary="Последняя проверка готового ролика")
    def api_last_qc(clip_plan_id: int, _auth: auth_dep) -> dict:  # type: ignore[valid-type]
        from app.clip_qc import load_result

        _plan(clip_plan_id)
        return {"result": load_result(clip_plan_id)}

    @router.get("/api/clip-plans/{clip_plan_id}/qc/sheet.jpg", summary="Лист кадров с зонами площадок")
    def api_qc_sheet(clip_plan_id: int, _auth: auth_dep) -> FileResponse:  # type: ignore[valid-type]
        from app.clip_qc import sheet_file

        path = sheet_file(clip_plan_id)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="листа нет — сначала проверка (POST …/qc)")
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @router.get("/api/clip-plans/{clip_plan_id}/gauntlet", summary="Круги независимого проверяющего (Gauntlet)")
    def api_gauntlet(clip_plan_id: int, _auth: auth_dep) -> dict:  # type: ignore[valid-type]
        from app.gauntlet import table

        _plan(clip_plan_id)
        return table(clip_plan_id)

    @router.post("/api/clip-plans/{clip_plan_id}/gauntlet/rounds", summary="Дописать круг проверяющего")
    def api_gauntlet_add(clip_plan_id: int, _auth: auth_dep, body: dict = Body(...)) -> dict:  # type: ignore[valid-type]
        from app.gauntlet import GauntletError, add_round

        _plan(clip_plan_id)
        try:
            return add_round(clip_plan_id, items=body.get("items"), verdict=body.get("verdict"),
                             reviewer=body.get("reviewer"), brief=body.get("brief"),
                             render_clip_id=body.get("render_clip_id"), note=body.get("note"),
                             measures=body.get("measures"), chapter=body.get("chapter"),
                             one_defect=body.get("one_defect"), store=get_store())
        except GauntletError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/api/clip-plans/{clip_plan_id}/reference-compare", summary="Последнее сравнение клипа с референсом")
    def api_ref_compare_last(clip_plan_id: int, _auth: auth_dep) -> dict:  # type: ignore[valid-type]
        from app import reference_compare as RC

        _plan(clip_plan_id)
        return {"result": RC.load_result(clip_plan_id), "references": RC.project_video_refs(get_store(), clip_plan_id)}

    @router.post("/api/clip-plans/{clip_plan_id}/reference-compare",
                 summary="Клип против референса цифрами: склейки, план, камера, надписи, громкость")
    def api_ref_compare(clip_plan_id: int, _auth: auth_dep, body: dict = Body(default={})) -> dict:  # type: ignore[valid-type]
        from app import reference_compare as RC

        _plan(clip_plan_id)
        body = body if isinstance(body, dict) else {}
        try:
            result = RC.compare_to_reference(get_store(), clip_plan_id, body.get("reference_id"))
        except RC.CompareError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=422, detail=f"не удалось сравнить: {str(exc)[:300]}") from exc
        return {"result": result, "references": RC.project_video_refs(get_store(), clip_plan_id)}

    @router.post("/api/clip-plans/{clip_plan_id}/reference-compare/sheet", summary="Лист «референс и наш»")
    def api_ref_sheet(clip_plan_id: int, _auth: auth_dep, body: dict = Body(default={})) -> dict:  # type: ignore[valid-type]
        from app import reference_compare as RC

        _plan(clip_plan_id)
        body = body if isinstance(body, dict) else {}
        try:
            out = RC.compare_sheet(get_store(), clip_plan_id, body.get("reference_id"),
                                   int(body.get("rows") or RC.SHEET_ROWS))
        except (RC.CompareError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=422, detail=f"лист не собран: {str(exc)[:300]}") from exc
        return {k: v for k, v in out.items() if k != "path"}

    @router.get("/api/clip-plans/{clip_plan_id}/reference-compare/sheet.jpg", summary="Лист «референс и наш» (картинка)")
    def api_ref_sheet_jpg(clip_plan_id: int, _auth: auth_dep) -> FileResponse:  # type: ignore[valid-type]
        from app.reference_compare import sheet_path

        path = sheet_path(clip_plan_id)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="листа нет — сначала POST …/reference-compare/sheet")
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @router.get("/api/qc-proofs/{name}", summary="Кадры «до | после» правки находки")
    def api_qc_proof(name: str, _auth: auth_dep) -> FileResponse:  # type: ignore[valid-type]
        from app.fix_proof import proof_file

        path = proof_file(name)
        if path is None:
            raise HTTPException(status_code=404, detail="нет такого листа")
        return FileResponse(path, media_type="image/jpeg")

    return router
