"""Клиент модуля VST (контейнер ``vst``, docker/vst/server.py) — docs/audio-plugins.md.

app/audio_plugins.py зовёт его сам, когда задан ``VST_URL`` (в docker-compose: ``http://vst:8000``). Сервису
pedalboard и плагины не нужны: модуль считает тем же кодом, файлы лежат в общем томе данных, по HTTP идут только
пути и параметры.

Ошибки:

* модуль не отвечает (нет соединения, контейнер упал/перезапускается, 502–504) — :class:`ModuleDown`
  «модуль VST недоступен …»; app/audio_plugins.py тогда считает локально, если здесь есть pedalboard;
* модуль ответил 4xx — :class:`~app.audio_plugins.PluginError` с его текстом (плохой запрос, нет плагина);
* модуль не уложился во время — PluginError «не ответил за N с» (без повтора: тяжёлую задачу не дублируем).
"""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import quote

import requests

from app.audio_plugins import JOB_TIMEOUT_SEC, PluginError

CONNECT_TIMEOUT_SEC = 5.0
LIST_TIMEOUT_SEC = 330  # первый скан плагинов модулем — до 300 с
DESCRIBE_TIMEOUT_SEC = 200
HEALTH_TIMEOUT_SEC = 5.0
_MARGIN_SEC = 30  # к таймауту задачи: модуль сам остановит работника по нему и успеет ответить


class ModuleDown(PluginError):
    """Модуль VST не отвечает."""


def base_url() -> str:
    url = os.getenv("VST_URL", "").strip().rstrip("/")
    if not url:
        raise ModuleDown("модуль VST недоступен: VST_URL не задан")
    return url


def _request(method: str, path: str, *, timeout: float, json: Any = None, params: dict | None = None) -> dict:
    url = base_url() + path
    try:
        resp = requests.request(method, url, json=json, params=params, timeout=(CONNECT_TIMEOUT_SEC, timeout))
    except requests.ReadTimeout:
        raise PluginError(f"модуль VST не ответил за {int(timeout)} с — задача остановлена") from None
    except (requests.ConnectionError, requests.Timeout) as exc:
        raise ModuleDown(f"модуль VST недоступен ({base_url()}): {_reason(exc)}") from None
    if resp.status_code in (502, 503, 504):
        raise ModuleDown(f"модуль VST недоступен ({base_url()}): HTTP {resp.status_code}")
    try:
        data = resp.json()
    except ValueError:
        data = None
    if resp.status_code >= 400:
        detail = data.get("detail") if isinstance(data, dict) else None
        if not isinstance(detail, str):
            detail = str(detail or resp.text or "").strip()[:400]
        if resp.status_code >= 500:
            raise PluginError(f"модуль VST: сбой — {detail or f'HTTP {resp.status_code}'}")
        raise PluginError(detail or f"модуль VST: HTTP {resp.status_code}")
    if not isinstance(data, dict):
        raise PluginError("модуль VST: ответ не JSON-объект")
    return data


def _reason(exc: Exception) -> str:
    text = str(exc)
    for hint, short in (("Connection refused", "соединение отклонено"), ("Name or service not known", "имя не найдено"),
                        ("getaddrinfo failed", "имя не найдено"), ("timed out", "нет ответа"),
                        ("Connection aborted", "соединение оборвано"), ("Connection reset", "соединение оборвано")):
        if hint in text:
            return short
    return text[:160]


def health() -> dict:
    return _request("GET", "/health", timeout=HEALTH_TIMEOUT_SEC)


def list_plugins(*, include_all: bool = False, refresh: bool = False) -> dict:
    return _request("GET", "/plugins", timeout=LIST_TIMEOUT_SEC,
                    params={"all": str(bool(include_all)).lower(), "refresh": str(bool(refresh)).lower()})


def describe(plugin_id: str) -> dict:
    return _request("GET", "/plugins/" + quote(str(plugin_id), safe=":/"), timeout=DESCRIBE_TIMEOUT_SEC)


def run_job(job: dict, *, timeout: int = JOB_TIMEOUT_SEC) -> dict:
    """Задание app/audio_plugins.py (``op`` effect | notes | song) → ручка модуля; ответ — как у локального run_job."""
    op = job.get("op")
    if op == "effect":
        path, body = "/render_chain", {"in_path": str(job["in"]), "chain": job.get("chain"), "tail": job.get("tail"),
                                       "out_path": str(job["out"])}
    elif op == "notes":
        path, body = "/render_notes", {
            "preset": job.get("preset"), "plugin": job.get("plugin"), "params": job.get("params") or {},
            "notes": job.get("notes"), "tempo": job.get("tempo", 120), "length": job.get("length"),
            "tail": job.get("tail"), "samples": job.get("samples"), "out_path": str(job["out"])}
    elif op == "song":
        path, body = "/render_song", {"song": job.get("song"), "track": job.get("track"), "out_path": str(job["out"])}
    else:
        raise PluginError(f"модуль VST: операция {op!r} не поддерживается")
    result = _request("POST", path, json={**body, "timeout": int(timeout)}, timeout=timeout + _MARGIN_SEC)
    if not result.get("ok"):
        raise PluginError(result.get("error") or "обработка не удалась")
    return result
