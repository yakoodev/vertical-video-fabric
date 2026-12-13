"""Модуль VST: HTTP-обёртка над app/audio_plugins.py (тот же файл, что у сервиса) — docs/audio-plugins.md.

Сервис зовёт модуль по ``VST_URL`` (app/vst_client.py). Файлы не передаются по сети: и сервис, и модуль видят один
том данных в ``/data`` (docker-compose.yml), в запросе — пути внутри него.

* ``GET  /health`` — жив ли, есть ли pedalboard, какие бандлы найдены;
* ``GET  /plugins?all=false&refresh=false`` — список плагинов (как ``audio_plugins.list_plugins``, всегда локально);
* ``GET  /plugins/{id}`` — ручки плагина (``audio_plugins.describe``), id с «/» допустим: ``vst3:lsp-plugins/Gate Stereo``;
* ``POST /render_chain`` ``{in_path, chain, out_path, tail?}`` — звук через цепочку → WAV;
* ``POST /render_notes`` ``{plugin | preset, params?, notes, tempo, length?, out_path, tail?}`` — ноты → WAV.

Обработка идёт в отдельном процессе (``audio_plugins.run_job_local``) и по одной за раз: упавший плагин роняет процесс-
работника, а не сервер. Ошибка запроса — 400 ``{detail}`` по-русски, сбой — 500.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

os.environ.pop("VST_URL", None)  # модуль считает сам, а не зовёт сам себя

from fastapi import Body, FastAPI, Query, Request  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402

from app import audio_plugins as P  # noqa: E402

DATA_DIR = Path(os.getenv("DATA_DIR", "/data")).resolve()
app = FastAPI(title="vvf-vst", version="1")


@app.exception_handler(P.PluginError)
async def _plugin_error(_request: Request, exc: P.PluginError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)[:600]})


@app.exception_handler(Exception)
async def _crash(_request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=500, content={"detail": f"{type(exc).__name__}: {str(exc)[:400]}"})


def _path(raw: Any, what: str, *, must_exist: bool) -> str:
    """Путь из запроса — только внутри общего тома данных."""
    if not isinstance(raw, str) or not raw.strip():
        raise P.PluginError(f"{what}: нужен путь к файлу в {DATA_DIR}")
    path = Path(raw.strip()).resolve()
    if path != DATA_DIR and DATA_DIR not in path.parents:
        raise P.PluginError(f"{what}: путь вне {DATA_DIR} — у модуля VST общий с сервисом только том данных")
    if must_exist and not path.is_file():
        raise P.PluginError(f"{what}: файла {path} нет (том данных модуля VST смонтирован так же, как у сервиса?)")
    return str(path)


def _timeout(raw: Any) -> int:
    try:
        return max(10, min(P.JOB_TIMEOUT_SEC, int(raw)))
    except (TypeError, ValueError):
        return P.JOB_TIMEOUT_SEC


@app.get("/health")
def health() -> dict:
    version = None
    if P.available():
        import pedalboard

        version = getattr(pedalboard, "__version__", None)
    return {"ok": True, "pedalboard": version, "dirs": [str(p) for p in P.plugin_dirs()],
            "bundles": sorted(P.bundles()), "data_dir": str(DATA_DIR)}


@app.get("/plugins")
def plugins(all: bool = Query(False), refresh: bool = Query(False)) -> dict:  # noqa: A002
    return P.list_plugins_local(include_all=all, refresh=refresh)


@app.get("/plugins/{plugin_id:path}")
def plugin(plugin_id: str) -> dict:
    return P.describe(plugin_id) if plugin_id.startswith("builtin:") else P.describe_local(plugin_id)


@app.post("/render_chain")
def render_chain(payload: dict = Body(...)) -> dict:
    job = {"op": "effect", "in": _path(payload.get("in_path"), "in_path", must_exist=True),
           "chain": payload.get("chain"), "tail": payload.get("tail"),
           "out": _path(payload.get("out_path"), "out_path", must_exist=False)}
    return P.run_job_local(job, timeout=_timeout(payload.get("timeout")))


@app.post("/render_notes")
def render_notes(payload: dict = Body(...)) -> dict:
    job = {"op": "notes", "preset": payload.get("preset") or None, "plugin": payload.get("plugin") or None,
           "params": payload.get("params") or {}, "notes": payload.get("notes"),
           "tempo": payload.get("tempo") or 120, "length": payload.get("length"), "tail": payload.get("tail"),
           "out": _path(payload.get("out_path"), "out_path", must_exist=False)}
    return P.run_job_local(job, timeout=_timeout(payload.get("timeout")))
