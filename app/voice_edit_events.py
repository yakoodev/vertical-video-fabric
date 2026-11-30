"""События голосового монтажа для открытой монтажки (SSE ``/api/voice-edit/clips/{id}/stream``).

Шина в памяти процесса, по клипу: у каждого события растущий номер, монтажка читает «всё после N». Держим последние
``KEEP`` событий клипа — после перезагрузки страницы монтажка берёт журнал и метки из базы, а живые события — с конца.

Виды событий (``type``):
* ``command`` — команда сменила статус (``status``, ``text``, ``reply``);
* ``cursor`` — каретка агента (``t`` — секунды клипа, ``label`` — что он там делает);
* ``step`` — шаг агента для журнала (``label``, ``ok``);
* ``changed`` — клип поменялся: перечитать таймлайн;
* ``markers`` — метки поменялись;
* ``confirm`` — опасное ждёт кнопки (``confirmation``);
* ``open_clip`` — агент открыл другой клип по прямой команде (``clip_id``);
* ``assets`` — в «Файлах для монтажа» новый файл (общая корзина ``GLOBAL_CLIP``: её видят все монтажки).
"""

from __future__ import annotations

import threading
import time
from typing import Any

KEEP = 300
GLOBAL_CLIP = 0  # события не про один клип (новый файл в библиотеке): поток монтажки отдаёт их любому клипу
_LOCK = threading.Condition()
_EVENTS: dict[int, list[dict]] = {}
_SEQ = 0
# Где каретка агента сейчас (по клипу): новая вкладка монтажки сразу её видит.
_CURSOR: dict[int, dict] = {}


def publish(clip_id: int, kind: str, **data: Any) -> dict:
    global _SEQ
    with _LOCK:
        _SEQ += 1
        event = {"seq": _SEQ, "type": kind, "clip_id": int(clip_id), "at": round(time.time(), 3), **data}
        bucket = _EVENTS.setdefault(int(clip_id), [])
        bucket.append(event)
        if len(bucket) > KEEP:
            del bucket[: len(bucket) - KEEP]
        if kind == "cursor":
            _CURSOR[int(clip_id)] = event
        _LOCK.notify_all()
    return event


def since(clip_id: int, seq: int) -> list[dict]:
    with _LOCK:
        return [e for e in _EVENTS.get(int(clip_id), []) if e["seq"] > seq]


def since_with_global(clip_id: int, seq: int) -> list[dict]:
    """События клипа и общие (``GLOBAL_CLIP``) после ``seq`` — по порядку номеров."""
    with _LOCK:
        mine = [e for e in _EVENTS.get(int(clip_id), []) if e["seq"] > seq]
        shared = [e for e in _EVENTS.get(GLOBAL_CLIP, []) if e["seq"] > seq] if int(clip_id) != GLOBAL_CLIP else []
    return sorted(mine + shared, key=lambda e: e["seq"]) if shared else mine


def last_seq() -> int:
    with _LOCK:
        return _SEQ


def cursor(clip_id: int) -> dict | None:
    with _LOCK:
        return _CURSOR.get(int(clip_id))


def wait(clip_id: int, seq: int, timeout: float) -> list[dict]:
    """События клипа после ``seq``; нет — подождать до ``timeout`` секунд (для тестов и MCP)."""
    deadline = time.monotonic() + timeout
    with _LOCK:
        while True:
            out = [e for e in _EVENTS.get(int(clip_id), []) if e["seq"] > seq]
            left = deadline - time.monotonic()
            if out or left <= 0:
                return out
            _LOCK.wait(left)


def clear(clip_id: int | None = None) -> None:
    with _LOCK:
        if clip_id is None:
            _EVENTS.clear()
            _CURSOR.clear()
        else:
            _EVENTS.pop(int(clip_id), None)
            _CURSOR.pop(int(clip_id), None)
