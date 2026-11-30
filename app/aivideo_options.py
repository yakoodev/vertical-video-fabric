"""ИИ-видео: настройки против артефактов и версия промптов (docs/research/freevideo-pipeline.md).

Настройки проекта (``aiv_projects.antiartifact_json``), все бесплатные сами по себе:

* ``tail_cut_sec`` — хвост перед сцепкой: старт продолжения берётся за столько секунд до конца видео прошлого
  плана (к концу модель «успокаивается» и роняет позу), в сборке этот хвост срезается (0 — как раньше, последний кадр);
* ``takes`` и ``takes_mode`` — дубли видео плана: ``fixed`` — N дублей сразу (по умолчанию 1, советуем 2),
  ``rescue`` — второй дубль, только если первый набрал меньше ``take_threshold`` (запас входит в карточку,
  не понадобился — не списывается);
* ``film_anchor`` — первый кадр сцены — якорь в каждом продолжающем плане («keep the same person, clothing,
  location, framing and colour tone»; не для больших движений камеры);
* ``cut_by_default`` — новый план по умолчанию склейка (свой свежий кадр из листа персонажа и плиты), сцепка
  с прошлым — только для непрерывного действия;
* ``face_min_px`` — лица главных героев не мельче этого на выходе (иначе «пластик»).

Версия промптов. Текст промпта входит в отпечаток запроса (``input_hash``), поэтому новые правила промптов
(общее описание отдельно от событий части, таблица непрерывности, утвердительные формулировки, якорь) идут
ТОЛЬКО в новые запуски: у запуска в параметрах ``prompt_v``. Запуски без него (заказаны раньше, в том числе
ждущие одобрения) строятся по-старому; готовые кадры и видео ничем не помечаются «устаревшими».
"""

from __future__ import annotations

import json
from typing import Any

PROMPT_VERSION = 2

TAKES_MODES = ("fixed", "rescue")
DEFAULTS: dict[str, Any] = {"tail_cut_sec": 0.7, "takes": 1, "takes_mode": "fixed", "take_threshold": 7.0,
                            "film_anchor": True, "cut_by_default": True, "face_min_px": 60}
LIMITS = {"tail_cut_sec": (0.0, 1.5), "takes": (1, 3), "take_threshold": (0.0, 10.0), "face_min_px": (20, 200)}


def prompt_version(job: dict | None) -> int:
    """Версия промпта запуска: ``prompt_v`` в параметрах запуска (или в элементе плана); нет — 1 (старые)."""
    job = job or {}
    raw = (job.get("params") or {}).get("prompt_v") if isinstance(job.get("params"), dict) else None
    raw = raw if raw is not None else job.get("prompt_v")
    try:
        return max(1, int(raw or 1))
    except (TypeError, ValueError):
        return 1


def normalize(raw: Any) -> dict:
    """Настройки → допустимые значения (мусор и неизвестные ключи — по умолчанию)."""
    data = raw if isinstance(raw, dict) else {}
    out = dict(DEFAULTS)
    for key, default in DEFAULTS.items():
        if key not in data or data[key] is None or data[key] == "":
            continue
        value = data[key]
        try:
            if isinstance(default, bool):
                out[key] = value if isinstance(value, bool) else str(value).strip().lower() in ("1", "true", "yes", "on")
            elif key == "takes_mode":
                out[key] = str(value) if str(value) in TAKES_MODES else default
            elif isinstance(default, int):
                lo, hi = LIMITS[key]
                out[key] = int(min(hi, max(lo, int(float(value)))))
            else:
                lo, hi = LIMITS[key]
                out[key] = round(float(min(hi, max(lo, float(value)))), 2)
        except (TypeError, ValueError):
            out[key] = default
    return out


def from_row(row: dict | None) -> dict:
    """Настройки из строки ``aiv_projects`` (колонка ``antiartifact_json``)."""
    raw = (row or {}).get("antiartifact_json") or ""
    try:
        data = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        data = {}
    return normalize(data)


def get_options(store: Any, project_id: int) -> dict:
    from app import aivideo as V

    return from_row(V._style_row(store, int(project_id)))


def update_options(store: Any, project_id: int, patch: dict) -> dict:
    """Правка настроек (бесплатно, ничего не перегенерирует и не помечает устаревшим)."""
    from app import aivideo as V

    V.require_project(store, project_id)
    current = get_options(store, project_id)
    merged = normalize({**current, **{k: v for k, v in (patch or {}).items() if k in DEFAULTS}})
    V._style_row(store, int(project_id))
    store.db.execute("UPDATE aiv_projects SET antiartifact_json = ?, updated_at = CURRENT_TIMESTAMP WHERE project_id = ?",
                     (json.dumps(merged, ensure_ascii=False), int(project_id)))
    return merged


def takes_plan(options: dict) -> list[dict]:
    """Дубли одного плана: [{take, rescue}]. fixed N — N дублей; rescue — дубль 1 и запасной дубль 2."""
    if options.get("takes_mode") == "rescue":
        return [{"take": 1, "rescue": False}, {"take": 2, "rescue": True}]
    n = int(options.get("takes") or 1)
    return [{"take": k, "rescue": False} for k in range(1, max(1, n) + 1)]
