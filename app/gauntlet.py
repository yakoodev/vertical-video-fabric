"""Gauntlet — таблица кругов независимого проверяющего клипа (идея motion-video-kit ``references/gauntlet.md``, MIT).

Кто монтировал, тот свою работу не судит. Проверяющий — свежий агент без контекста монтажа (сабагент, другой
прогон; ``critique_render`` — то же через Gemini): получает только рендер, бриф и референсы, сам режет листы
кадров, меряет громкость (``check_render``) и пишет круг сюда. Порядок — ``docs/playbooks/gauntlet.md``.

Круг: ``{round, at, reviewer, render_clip_id, verdict, items, note, chapter?}`` (``chapter`` — глава объяснялки,
номер круга тогда — внутри главы). Пункт: ``{id, finding, severity P0|P1|P2,
t, status fixed|partial|not_fixed, regression}`` — первый круг пишет найденное (``not_fixed``), следующий
отмечает прошлые пункты и добавляет новые; ``regression: true`` — сломалось правкой прошлого круга. Больше
``MAX_ROUNDS`` кругов — сигнал: нести владельцу как есть, с остатком.

Формат пункта (идея bang-motion): «проблема → правка с числами» — ``finding`` со стрелкой или ``problem`` + ``fix``;
правка без чисел («поднять» вместо «поднять на 140 px») — подсказка в ``format_notes`` ответа. Режим «один дефект
за круг» (``one_defect``): в круг идёт только самый тяжёлый новый пункт, остальное — в ``deferred``; правится по
одному, и следующий свежий проверяющий ищет следующий худший.

Доказательство правки (идея ReelMimic): пункт со статусом fixed/partial и секундой ``t`` получает ``proof`` — лист
«до | после» того же момента (и рамку ``region`` [x0, y0, x1, y1], если дана) из рендера прошлого круга и рендера
этого (``app/fix_proof.py``). Следующий проверяющий сначала смотрит доказательства.

Хранится файлом ``runtime/gauntlet/clip_<id>.json`` (не в спеке клипа: история правок и откат клипа его не
трогают). HTTP — ``app/clip_qc_api.py``, MCP — ``gauntlet_log`` (``app/clip_qc_tools.py``).
"""

from __future__ import annotations

import json
import re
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


def split_defect(text: str) -> tuple[str, str]:
    """«что не так → что поменять» → (проблема, правка); без стрелки — правки нет."""
    for arrow in ("→", "->", "=>"):
        if arrow in text:
            problem, _, fix = text.partition(arrow)
            return problem.strip(" ·—-"), fix.strip()
    return text.strip(), ""


def defect_line(problem: str, fix: str) -> str:
    """Формат пункта проверяющего: «проблема → правка с числами»."""
    return f"{problem} → {fix}" if fix else problem


def has_numbers(text: str) -> bool:
    """В правке есть числа (px, с, %, кадры, ×1.2): «поднять» — не правка, «поднять на 140 px» — правка."""
    return bool(re.search(r"\d", text or ""))


def format_notes(items: list[dict]) -> list[str]:
    """Пункты, где правка без чисел или её нет вовсе (только открытые: у исправленных правка уже не нужна)."""
    out = []
    for i, item in enumerate(items):
        if item.get("status") == "fixed":
            continue
        if not item.get("fix"):
            out.append(f"пункт {item.get('id') or i + 1}: нет правки — пиши «что не так → что поменять» с числами "
                       "(px, с, %, кадры)")
        elif not has_numbers(item["fix"]):
            out.append(f"пункт {item.get('id') or i + 1}: в правке «{item['fix'][:60]}» нет чисел — на сколько? "
                       "(px, с, %, кадры, ×)")
    return out


def worst_first(items: list[dict]) -> list[dict]:
    """Порядок важности: P0 → P2, регрессия раньше, потом как написал проверяющий."""
    rank = {s: i for i, s in enumerate(SEVERITIES)}
    return sorted(items, key=lambda it: (rank.get(it.get("severity"), 9), not it.get("regression")))


def normalize_item(raw: Any, index: int) -> dict:
    if isinstance(raw, str):
        raw = {"finding": raw}
    if not isinstance(raw, dict):
        raise GauntletError(f"пункт {index + 1}: нужен объект {{finding, severity, status}} или строка")
    text = _text(raw.get("finding") or raw.get("problem") or raw.get("text"))
    if not text:
        raise GauntletError(f"пункт {index + 1}: пустой finding — что не так")
    problem, fix = split_defect(text)
    fix = _text(raw.get("fix") or raw.get("change")) or fix
    if fix and not split_defect(text)[1]:
        text = _text(defect_line(problem, fix))
    severity = str(raw.get("severity") or raw.get("priority") or "P1").strip().upper()
    if severity not in SEVERITIES:
        raise GauntletError(f"пункт {index + 1}: severity — {'/'.join(SEVERITIES)}")
    status = _STATUS_ALIASES.get(str(raw.get("status") or "not_fixed").strip().lower())
    if status is None:
        raise GauntletError(f"пункт {index + 1}: status — fixed / partial / not_fixed")
    item = {"id": _text(raw.get("id") or index + 1, 20), "finding": text, "severity": severity, "status": status,
            "regression": bool(raw.get("regression")), "problem": problem}
    if raw.get("id") not in (None, ""):
        item["own_id"] = True
    if raw.get("t") not in (None, ""):
        item["t"] = _text(raw.get("t"), 30)
    region = raw.get("region")
    if isinstance(region, (list, tuple)) and len(region) == 4 and all(isinstance(v, (int, float)) for v in region):
        item["region"] = [round(min(1.0, max(0.0, float(v))), 3) for v in region]
    if fix:
        item["fix"] = fix
        item["numbers"] = has_numbers(fix)
    return item


def one_defect_items(items: list[dict], previous_ids: set[str]) -> tuple[list[dict], list[dict]]:
    """Режим «один дефект за круг»: отметки прошлых пунктов (статус или id прошлого круга) — все, из новых открытых —
    только самый тяжёлый. → (оставленные, отложенные)."""
    marks = {id(i) for i in items if i["status"] != "not_fixed" or (i.get("own_id") and i["id"] in previous_ids)}
    new = [i for i in items if id(i) not in marks]
    if len(new) <= 1:
        return items, []
    keep = worst_first(new)[0]
    return [i for i in items if id(i) in marks or i is keep], [i for i in new if i is not keep]


def add_round(clip_plan_id: int, *, items: Any, verdict: Any = None, reviewer: Any = None, brief: Any = None,
              render_clip_id: Any = None, note: Any = None, measures: Any = None, chapter: Any = None,
              one_defect: Any = None, store: Any = None) -> dict:
    """Дописать круг → {round, entry, rounds, warning?, format_notes?, deferred?}. Пункты без статуса — ``not_fixed``
    (открытые). ``chapter`` — глава объяснялки (app/explainer_qc.py): круги считаются по главе, своя тройка на главу.

    Пункт — «проблема → правка с числами» (``finding`` со стрелкой или ``problem`` + ``fix``); правка без чисел —
    строка в ``format_notes``. ``one_defect`` — режим «один дефект за круг»: из новых открытых пунктов в круг идёт
    только самый тяжёлый (P0 → P2, регрессия раньше), остальные — в ``deferred`` ответа; отметки прошлых пунктов
    остаются все. Режим запоминается у клипа (``one_defect: false`` — выключить). ``store`` — тогда к пунктам
    fixed/partial с секундой прикладывается ``proof`` (кадры «до | после»)."""
    if not isinstance(items, list) or not items:
        raise GauntletError("items — непустой список пунктов {finding, severity P0|P1|P2, status, t, regression}")
    if len(items) > MAX_ITEMS:
        raise GauntletError(f"items — до {MAX_ITEMS} пунктов")
    normalized = [normalize_item(raw, i) for i, raw in enumerate(items)]
    data = load(clip_plan_id)
    chapter = _text(chapter, 40) or None
    if one_defect is not None:
        data["one_defect"] = bool(one_defect)
    deferred: list[dict] = []
    if data.get("one_defect"):
        previous = {str(it.get("id")) for r in data["rounds"] if (r.get("chapter") or None) == chapter
                    for it in r.get("items") or []}
        normalized, deferred = one_defect_items(normalized, previous)
    for item in normalized + deferred:
        item.pop("own_id", None)
    notes = format_notes(normalized)
    open_items = [i for i in normalized if i["status"] != "fixed"]
    if verdict in (None, ""):
        verdict = "ещё проход" if any(i["severity"] in ("P0", "P1") for i in open_items) else "сдавать"
    verdict = _VERDICT_ALIASES.get(str(verdict).strip().lower())
    if verdict is None:
        raise GauntletError(f"verdict — {' / '.join(VERDICTS)}")
    if deferred and verdict == "сдавать" and any(i["severity"] in ("P0", "P1") for i in deferred):
        verdict = "ещё проход"
    if brief:
        data["brief"] = _text(brief, 3000)
    entry = {"round": sum(1 for r in data["rounds"] if (r.get("chapter") or None) == chapter) + 1,
             "at": time.strftime("%Y-%m-%d %H:%M:%S"),
             "reviewer": _text(reviewer or "проверяющий", 80), "verdict": verdict, "items": normalized}
    if chapter:
        entry["chapter"] = chapter
    if data.get("one_defect"):
        entry["mode"] = "one_defect"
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
    if store is not None:
        attach_proofs(store, clip_plan_id, data["rounds"], entry)
    data["rounds"].append(entry)
    log_path(clip_plan_id).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    out = {"round": entry["round"], "entry": entry, **table(clip_plan_id, data)}
    if entry["round"] > MAX_ROUNDS:
        out["warning"] = (f"это круг {entry['round']}" + (f" главы {chapter}" if chapter else "")
                          + f" — больше {MAX_ROUNDS}: дальше не крути, неси владельцу как есть и назови, что осталось")
    if notes:
        out["format_notes"] = notes
    if deferred:
        out["deferred"] = [defect_line(i["problem"], i.get("fix", "")) for i in deferred]
        out["one_defect_note"] = (f"режим «один дефект за круг»: в круг взят самый тяжёлый, ещё {len(deferred)} "
                                  "отложено — следующий проверяющий найдёт их сам, если они останутся")
    return out


def attach_proofs(store: Any, clip_plan_id: int, rounds: list[dict], entry: dict) -> int:
    """Пункты fixed/partial с секундой → ``proof``: «до» — рендер круга, где пункт был в последний раз, «после» —
    рендер этого круга (или последний готовый). Не вышло — ``proof.error`` (пункт всё равно пишется)."""
    from app.fix_proof import ProofError, clip_proof, parse_t

    made = 0
    chapter = entry.get("chapter")
    for item in entry["items"]:
        if item.get("status") not in ("fixed", "partial") or parse_t(item.get("t")) is None:
            continue
        before = next((r.get("render_clip_id") for r in reversed(rounds)
                       if (r.get("chapter") or None) == chapter and r.get("render_clip_id")
                       and any(str(i.get("id")) == str(item["id"]) for i in r.get("items") or [])), None)
        if before is not None and before == entry.get("render_clip_id"):
            before = None  # тот же рендер — «до» возьмём предыдущий готовый
        try:
            proof = clip_proof(store, clip_plan_id, item["t"], before_render_id=before,
                               after_render_id=entry.get("render_clip_id"), region=item.get("region"))
            item["proof"] = {k: proof[k] for k in ("url", "t", "before_render_id", "after_render_id")}
            made += 1
        except ProofError as exc:
            item["proof"] = {"error": str(exc)}
        except Exception as exc:  # noqa: BLE001 - без доказательства круг всё равно пишется
            item["proof"] = {"error": f"кадры не сняты: {str(exc)[:160]}"}
    return made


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
                         "regression": bool(item.get("regression")), "t": item.get("t"),
                         **({"fix": item["fix"]} if item.get("fix") else {}),
                         **({"proof": item["proof"]} if item.get("proof") else {})})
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


__all__ = ["MAX_ROUNDS", "SEVERITIES", "STATUSES", "GauntletError", "add_round", "attach_proofs", "load", "table",
           "defect_line",
           "split_defect", "has_numbers", "format_notes", "worst_first", "one_defect_items"]
