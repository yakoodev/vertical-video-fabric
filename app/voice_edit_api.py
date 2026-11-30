"""HTTP голосового монтажа: настройки и хоткеи, команда (запись или текст), журнал, метки, отмена, подтверждения,
поток событий монтажке (SSE). Логика — ``app/voice_edit_agent.py`` и ``app/voice_edit_tx.py``.

Без ``from __future__ import annotations``: ``_auth: auth_dep`` — переменная замыкания, FastAPI должен видеть её саму."""

import asyncio
import json
from typing import Any, Callable

from fastapi import APIRouter, Body, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from app import voice_edit_agent as VA
from app import voice_edit_events as EV
from app import voice_edit_store as VS
from app import voice_edit_tx as TX
from app.voice_edit_asr import AsrError, suffix_for, transcribe

POLL_SEC = 0.25
KEEPALIVE_SEC = 15.0
CONTEXT_MAX = 20000


def _sse(event: dict) -> str:
    return f"id: {event['seq']}\nevent: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


def _context(raw: Any) -> dict:
    if isinstance(raw, dict):
        data = raw
    else:
        try:
            data = json.loads(str(raw or "{}")[:CONTEXT_MAX])
        except ValueError:
            raise HTTPException(status_code=400, detail="context — JSON") from None
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="context — объект")
    out: dict = {}
    if data.get("playhead") is not None:
        try:
            out["playhead"] = round(max(0.0, float(data["playhead"])), 3)
        except (TypeError, ValueError):
            pass
    for key in ("selected_layer", "selection"):
        if data.get(key) is not None:
            out[key] = data[key]
    if isinstance(data.get("markers"), list):
        out["markers"] = data["markers"][:50]
    return out


def _brief(command: dict) -> dict:
    """Команда для журнала: без снимка клипа до неё (он большой), только какие клипы она поменяла."""
    out = {k: v for k, v in command.items() if k != "before"}
    out["changed_clips"] = [int(k) for k in (command.get("before") or {})]
    return out


def clip_view(store: Any, clip_id: int) -> dict:
    store.get_clip_plan(int(clip_id), include_segments=False)
    return {
        "clip_id": int(clip_id),
        "commands": [_brief(c) for c in VS.list_commands(store, clip_id, 20)],
        "markers": VS.list_markers(store, clip_id),
        "confirmations": VS.pending_confirmations(store, clip_id),
        "cursor": EV.cursor(clip_id),
        "seq": EV.last_seq(),
        "settings": VS.get_settings(store),
    }


def build_voice_edit_router(auth_dep: Any, get_store: Callable[[], Any]) -> APIRouter:
    router = APIRouter(tags=["Voice edit"])

    def call(fn: Callable, *args: Any, **kwargs: Any) -> Any:
        try:
            return fn(get_store(), *args, **kwargs)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
        except (ValueError, AsrError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/api/voice-edit/settings", summary="Голосовой монтаж: распознавание, мозг, ответ голосом")
    def api_settings(_auth: auth_dep) -> dict:
        return call(VS.get_settings)

    @router.put("/api/voice-edit/settings", summary="Сохранить настройки голосового монтажа")
    def api_save_settings(_auth: auth_dep, payload: dict = Body(...)) -> dict:
        return call(VS.save_settings, payload)

    @router.post("/api/voice-edit/warm", summary="Монтажка открыта: прогреть локальный Whisper заранее (в фоне)")
    def api_warm(_auth: auth_dep) -> dict:
        from app.voice_edit_asr import warm_whisper

        cfg = VS.get_settings(get_store())
        return {"asr": cfg["asr"], "whisper": warm_whisper() if cfg["asr"] == "whisper" else "off"}

    @router.get("/api/editor/hotkeys", summary="Горячие клавиши монтажки (коды клавиш)")
    def api_hotkeys(_auth: auth_dep) -> dict:
        return call(VS.get_hotkeys)

    @router.put("/api/editor/hotkeys", summary="Сохранить горячие клавиши монтажки")
    def api_save_hotkeys(_auth: auth_dep, payload: dict = Body(...)) -> dict:
        return call(VS.save_hotkeys, payload.get("keys") if isinstance(payload.get("keys"), dict) else payload)

    @router.put("/api/editor/pointers/{clip_id}", summary="Что владелец показывает в монтажке (для агентов по MCP)")
    def api_put_pointers(clip_id: int, _auth: auth_dep, payload: dict = Body(...)) -> dict:
        from app import editor_pointers

        return editor_pointers.put(clip_id, payload if isinstance(payload, dict) else {})

    @router.get("/api/editor/pointers", summary="Указатели монтажки: клипа (clip_id) или где указывали последним")
    def api_get_pointers(_auth: auth_dep, clip_id: int | None = None) -> dict:
        from app import editor_pointers

        return {"pointers": editor_pointers.get(clip_id)}

    @router.post("/api/voice-edit/command", summary="Голосовая команда: запись (или текст) + контекст монтажки")
    def api_command(
        _auth: auth_dep,
        clip_id: int = Form(...),
        context: str = Form("{}"),
        text: str = Form(""),
        brain: str = Form(""),
        audio: UploadFile | None = File(None),
    ) -> dict:
        store = get_store()
        cfg = VS.get_settings(store)
        heard = " ".join(str(text or "").split())
        asr = "text" if heard else cfg["asr"]
        if not heard and audio is not None:
            data = audio.file.read()
            try:
                heard = transcribe(data, cfg["asr"] if cfg["asr"] != "browser" else "whisper",
                                   suffix=suffix_for(audio.content_type, audio.filename))
            except AsrError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except Exception as exc:  # noqa: BLE001 - распознавание не роняет монтажку
                raise HTTPException(status_code=502, detail=f"распознавание не вышло: {str(exc)[:200]}") from exc
        if not heard:
            return {"text": "", "command": None, "note": "ничего не распознано"}
        command = call(VA.submit, int(clip_id), heard, _context(context), brain=brain or None, asr=asr)
        return {"text": heard, "command": _brief(command)}

    @router.post("/api/voice-edit/text", summary="Команда текстом (без микрофона): то же, что голосом")
    def api_text(_auth: auth_dep, payload: dict = Body(...)) -> dict:
        command = call(VA.submit, int(payload.get("clip_id") or 0), str(payload.get("text") or ""),
                       _context(payload.get("context") or {}), brain=str(payload.get("brain") or "") or None,
                       asr="text")
        return {"text": command["text"], "command": _brief(command)}

    @router.get("/api/voice-edit/clips/{clip_id}", summary="Журнал команд, метки, карточки и каретка агента клипа")
    def api_clip(clip_id: int, _auth: auth_dep) -> dict:
        return call(clip_view, clip_id)

    @router.get("/api/voice-edit/commands/{command_id}", summary="Одна голосовая команда")
    def api_get_command(command_id: int, _auth: auth_dep) -> dict:
        return _brief(call(VS.get_command, command_id))

    @router.post("/api/voice-edit/commands/{command_id}/undo", summary="Отменить голосовую команду целиком")
    def api_undo(command_id: int, _auth: auth_dep) -> dict:
        return _brief(call(TX.undo_command, command_id, reason="Отменено кнопкой"))

    @router.post("/api/voice-edit/clips/{clip_id}/markers", summary="Поставить метку (общую для юзера и агента)")
    def api_add_marker(clip_id: int, _auth: auth_dep, payload: dict = Body(...)) -> dict:
        call(lambda store, cid: store.get_clip_plan(cid, include_segments=False), clip_id)
        marker = call(VS.add_marker, clip_id, float(payload.get("t") or 0), str(payload.get("label") or ""),
                      author="user")
        EV.publish(clip_id, "markers")
        return marker

    @router.patch("/api/voice-edit/markers/{marker_id}", summary="Сдвинуть/переименовать метку")
    def api_patch_marker(marker_id: int, _auth: auth_dep, payload: dict = Body(...)) -> dict:
        marker = call(VS.update_marker, marker_id, t=payload.get("t"), label=payload.get("label"))
        EV.publish(marker["clip_plan_id"], "markers")
        return marker

    @router.delete("/api/voice-edit/markers/{marker_id}", summary="Убрать метку")
    def api_delete_marker(marker_id: int, _auth: auth_dep) -> dict:
        marker = call(VS.delete_marker, marker_id)
        EV.publish(marker["clip_plan_id"], "markers")
        return marker

    @router.post("/api/voice-edit/confirmations/{confirmation_id}", summary="Подтвердить / отклонить опасное")
    def api_confirm(confirmation_id: int, _auth: auth_dep, payload: dict = Body(...)) -> dict:
        return call(TX.decide, confirmation_id, bool(payload.get("approve")))

    @router.get("/api/voice-edit/clips/{clip_id}/stream", summary="SSE: каретка агента, шаги, правки, метки")
    async def api_stream(clip_id: int, request: Request, _auth: auth_dep, after: int = -1) -> StreamingResponse:
        await run_in_threadpool(call, lambda store, cid: store.get_clip_plan(cid, include_segments=False), clip_id)
        start = EV.last_seq() if after < 0 else after

        async def events():
            seq = start
            idle = 0.0
            yield f"event: hello\ndata: {json.dumps({'seq': seq})}\n\n"
            while True:
                batch = EV.since_with_global(clip_id, seq)
                for event in batch:
                    seq = event["seq"]
                    yield _sse(event)
                if await request.is_disconnected():
                    return
                idle = 0.0 if batch else idle + POLL_SEC
                if idle >= KEEPALIVE_SEC:
                    idle = 0.0
                    yield ": keepalive\n\n"
                await asyncio.sleep(POLL_SEC)

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return router
