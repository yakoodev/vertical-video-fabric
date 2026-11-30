"""Gauntlet — таблица кругов независимого проверяющего клипа (идея motion-video-kit ``references/gauntlet.md``, MIT).

Кто монтировал, тот свою работу не судит. Проверяющий — свежий агент без контекста монтажа (сабагент, другой
прогон; ``critique_render`` — то же через Gemini): получает только рендер, бриф и референсы, сам режет листы
кадров, меряет громкость (``check_render``) и пишет круг сюда. Порядок — ``docs/playbooks/gauntlet.md``.

Круг: ``{round, at, reviewer, render_clip_id, verdict, items, note, chapter?}`` (``chapter`` — глава объяснялки,
номер круга тогда — внутри главы). Пункт: ``{id, finding, severity P0|P1|P2,
t, status fixed|partial|not_fixed, regression}`` — первый круг пишет найденное (``not_fixed``), следующий
отмечает прошлые пункты и добавляет новые; ``regression: true`` — сломалось правкой прошлого круга. Больше
``MAX_ROUNDS`` кругов — сигнал: нести владельцу как есть, с остатком.

Хранится файлом ``runtime/gauntlet/clip_<id>.json`` (не в спеке клипа: история правок и откат клипа его не
трогают). HTTP — ``app/clip_qc_api.py``, MCP — ``gauntlet_log`` (``app/clip_qc_tools.py``).
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

MAX_ROUNDS = 3
MAX_ITEMS = 30
MAX_TEXT = 500
SEVERITIES = ("P0", "P1", "P2")
STATUSES = ("fixed", "partial", "not_fixed")
STATUS_LABELS = {"fixed": "исправлено", "partial": "частично", "not_fixed": "не исправлено"}
VERDICTS = ("сдавать", "ещё проход")
_STATUS_ALIASES = {
    "fixed": "fixed", "исправлено": "fixed", "done": "fixed", "ok": "fixed",
    "partial": "partial", "частично": "partial", "partly": "partial",
    "not_fixed": "not_fixed", "not fixed": "not_fixed", "open": "not_fixed", "new": "not_fixed",
    "не исправлено": "not_fixed", "осталось": "not_fixed", "новое": "not_fixed",
}
_VERDICT_ALIASES = {"сдавать": "сдавать", "ship": "сдавать", "pass": "сдавать", "ещё проход": "ещё проход",
                    "еще проход": "ещё проход", "again": "ещё проход", "fail": "ещё проход", "another pass": "ещё проход"}


class GauntletError(ValueError):
    pass


def log_path(clip_plan_id: int) -> Path:
    from app.settings import settings

    folder = settings.runtime_dir / "gauntlet"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"clip_{int(clip_plan_id)}.json"


def load(clip_plan_id: int) -> dict:
    try:
        data = json.loads(log_path(clip_plan_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("clip_id", int(clip_plan_id))
    data.setdefault("brief", "")
    data["rounds"] = [r for r in data.get("rounds") or [] if isinstance(r, dict)]
    return data


def _text(value: Any, limit: int = MAX_TEXT) -> str:
    return str(value or "").strip()[:limit]


def normalize_item(raw: Any, index: int) -> dict:
    if isinstance(raw, str):
        raw = {"finding": raw}
    if not isinstance(raw, dict):
        raise GauntletError(f"пункт {index + 1}: нужен объект {{finding, severity, status}} или строка")
    text = _text(raw.get("finding") or raw.get("problem") or raw.get("text"))
    if not text:
        raise GauntletError(f"пункт {index + 1}: пустой finding — что не так")
    severity = str(raw.get("severity") or raw.get("priority") or "P1").strip().upper()
    if severity not in SEVERITIES:
        raise GauntletError(f"пункт {index + 1}: severity — {'/'.join(SEVERITIES)}")
    status = _STATUS_ALIASES.get(str(raw.get("status") or "not_fixed").strip().lower())
    if status is None:
        raise GauntletError(f"пункт {index + 1}: status — fixed / partial / not_fixed")
    item = {"id": _text(raw.get("id") or index + 1, 20), "finding": text, "severity": severity, "status": status,
            "regression": bool(raw.get("regression"))}
    if raw.get("t") not in (None, ""):
        item["t"] = _text(raw.get("t"), 30)
    if raw.get("fix"):
        item["fix"] = _text(raw.get("fix"))
    return item


def add_round(clip_plan_id: int, *, items: Any, verdict: Any = None, reviewer: Any = None, brief: Any = None,
              render_clip_id: Any = None, note: Any = None, measures: Any = None, chapter: Any = None) -> dict:
    """Дописать круг → {round, entry, rounds, warning?}. Пункты без статуса — ``not_fixed`` (открытые).
    ``chapter`` — глава объяснялки (app/explainer_qc.py): круги считаются по главе, своя тройка на главу."""
    if not isinstance(items, list) or not items:
        raise GauntletError("items — непустой список пунктов {finding, severity P0|P1|P2, status, t, regression}")
    if len(items) > MAX_ITEMS:
        raise GauntletError(f"items — до {MAX_ITEMS} пунктов")
    normalized = [normalize_item(raw, i) for i, raw in enumerate(items)]
    open_items = [i for i in normalized if i["status"] != "fixed"]
    if verdict in (None, ""):
        verdict = "ещё проход" if any(i["severity"] in ("P0", "P1") for i in open_items) else "сдавать"
    verdict = _VERDICT_ALIASES.get(str(verdict).strip().lower())
    if verdict is None:
        raise GauntletError(f"verdict — {' / '.join(VERDICTS)}")
    data = load(clip_plan_id)
    if brief:
        data["brief"] = _text(brief, 3000)
    chapter = _text(chapter, 40) or None
    entry = {"round": sum(1 for r in data["rounds"] if (r.get("chapter") or None) == chapter) + 1,
             "at": time.strftime("%Y-%m-%d %H:%M:%S"),
             "reviewer": _text(reviewer or "проверяющий", 80), "verdict": verdict, "items": normalized}
    if chapter:
        entry["chapter"] = chapter
    try:
        if render_clip_id not in (None, ""):
            entry["render_clip_id"] = int(render_clip_id)
    except (TypeError, ValueError) as exc:
        raise GauntletError("render_clip_id — число") from exc
    if note:
        entry["note"] = _text(note, 2000)
    if isinstance(measures, dict) and measures:
        entry["measures"] = {str(k)[:40]: v for k, v in list(measures.items())[:20]
                             if isinstance(v, (int, float, str, bool)) or v is None}
    data["rounds"].append(entry)
    log_path(clip_plan_id).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    out = {"round": entry["round"], "entry": entry, **table(clip_plan_id, data)}
    if entry["round"] > MAX_ROUNDS:
        out["warning"] = (f"это круг {entry['round']}" + (f" главы {chapter}" if chapter else "")
                          + f" — больше {MAX_ROUNDS}: дальше не крути, неси владельцу как есть и назови, что осталось")
    return out


def table(clip_plan_id: int, data: dict | None = None) -> dict:
    """Таблица кругов: строки (круг, пункт, важность, статус, регрессия) + сводка последнего круга."""
    data = data or load(clip_plan_id)
    rows = []
    for entry in data["rounds"]:
        for item in entry.get("items") or []:
            rows.append({"round": entry.get("round"), "chapter": entry.get("chapter"), "id": item.get("id"),
                         "finding": item.get("finding"),
                         "severity": item.get("severity"), "status": item.get("status"),
                         "status_label": STATUS_LABELS.get(item.get("status"), item.get("status")),
                         "regression": bool(item.get("regression")), "t": item.get("t")})
    last = data["rounds"][-1] if data["rounds"] else None
    summary = None
    if last:
        items = last.get("items") or []
        open_items = [i for i in items if i.get("status") != "fixed"]
        summary = {"round": last.get("round"), "chapter": last.get("chapter"), "verdict": last.get("verdict"),
                   "reviewer": last.get("reviewer"),
                   "open": len(open_items), "open_p0": sum(1 for i in open_items if i.get("severity") == "P0"),
                   "open_p1": sum(1 for i in open_items if i.get("severity") == "P1"),
                   "regressions": sum(1 for i in items if i.get("regression")),
                   "fixed": sum(1 for i in items if i.get("status") == "fixed")}
    lines = [(f"глава {r['chapter']} · " if r.get("chapter") else "")
             + f"круг {r['round']} · {r['severity']} · {r['status_label']}" + (" · регрессия" if r["regression"] else "")
             + (f" · t={r['t']}" if r.get("t") else "") + f" · {r['finding']}" for r in rows]
    return {"clip_id": int(clip_plan_id), "brief": data.get("brief") or "", "rounds": data["rounds"], "rows": rows,
            "lines": lines, "summary": summary, "max_rounds": MAX_ROUNDS}


__all__ = ["MAX_ROUNDS", "SEVERITIES", "STATUSES", "GauntletError", "add_round", "load", "table"]
