"""Объяснялки: проверка по главам (docs/playbooks/gauntlet.md, «Объяснялки по главам»).

Глава — раздел сценария: «Начало» (крючок и вступление), «Пункт N», «Концовка»; текст без пунктов — одна глава
«Весь ролик». Время главы — по битам собранного клипа (до сборки — оценка по длине текста).

Порядок на каждую главу: свежий проверяющий (сабагент без контекста монтажа) смотрит только её отрезок
(``contact_sheet times`` из ``reviewer``, ``check_render`` / ``lint_clip`` — находки этой главы здесь же) и пишет
круг ``gauntlet_log(chapter=<ключ>, items…)`` → монтажёр правит открытые P0/P1 → НОВЫЙ проверяющий той же главы
(круг 2…). Глава сдана — последний круг «сдавать»; после ``MAX_ROUNDS`` кругов — неси владельцу как есть, с
остатком. Все главы сданы (или исчерпаны) — шаг «Готовый ролик» уходит владельцу (app/explainer_gates.py).

Пары «плохо / хорошо» для проверяющего — ``docs/explainers/contrast/`` (``pairs.json``): что именно не так на кадре
и каким числом это меряется.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app import explainer as E
from app import gauntlet as GL

CONTRAST_DIR = Path(__file__).resolve().parents[1] / "docs" / "explainers" / "contrast"
SHEET_MAX = 16
SHEET_STEP = 0.25
CHAPTER_STATES = {"not_checked": "не проверена", "needs_fix": "правки, потом новый проверяющий",
                  "passed": "сдана", "exhausted": f"{GL.MAX_ROUNDS} круга — к владельцу как есть"}


def _key(beat: dict) -> tuple[str, str]:
    section = beat.get("section") or "body"
    if section in ("hook", "intro"):
        return "intro", "Начало"
    if section == "point":
        return f"p{beat.get('point')}", f"Пункт {beat.get('point')}"
    if section == "cta":
        return "cta", "Концовка"
    return "body", "Весь ролик"


def chapters(video: dict) -> list[dict]:
    """Главы ролика: ключ, название, биты, отрезок времени (по клипу или оценка)."""
    beats = video.get("beats") or []
    timeline = video.get("timeline") or {}
    placed: dict[int, tuple[float, float]] = {}
    for p in timeline.get("beats") or []:
        if p.get("i") is None or p.get("start") is None:
            continue
        a, b = float(p["start"]), float(p.get("end") or p["start"])
        old = placed.get(int(p["i"]))
        placed[int(p["i"])] = (min(a, old[0]), max(b, old[1])) if old else (a, b)
    estimated = not placed
    clock = 0.0
    out: list[dict] = []
    titles = {s.get("n"): s.get("title") for s in (video.get("script") or {}).get("sections") or [] if s.get("n")}
    for beat in beats:
        key, label = _key(beat)
        if estimated:
            start, end = clock, clock + float(beat.get("est_sec") or 0)
            clock = end
        else:
            start, end = placed.get(int(beat.get("i") or 0), (None, None))
        if not out or out[-1]["key"] != key:
            title = titles.get(beat.get("point")) if key.startswith("p") else ""
            out.append({"key": key, "label": label + (f": {title}" if title else ""), "beats": [], "text": [],
                        "start": start, "end": end})
        ch = out[-1]
        ch["beats"].append(int(beat.get("i") or 0))
        ch["text"].append(str(beat.get("text") or ""))
        if start is not None:
            ch["start"] = start if ch["start"] is None else min(ch["start"], start)
        if end is not None:
            ch["end"] = end if ch["end"] is None else max(ch["end"], end)
    total = timeline.get("duration")
    if out and total and not estimated:
        out[-1]["end"] = float(total)  # хвост ролика — у последней главы
    for n, ch in enumerate(out):
        if n and out[n - 1]["end"] is not None and ch["start"] is not None and not estimated:
            ch["start"] = out[n - 1]["end"]  # главы встык: склейка — граница
        ch["start"] = round(float(ch["start"] or 0.0), 2)
        ch["end"] = round(float(ch["end"] or ch["start"]), 2)
        ch["text"] = " ".join(ch["text"])
        ch["estimated"] = estimated
    return out


def sheet_times(start: float, end: float, limit: int = SHEET_MAX) -> list[float]:
    """Моменты листа кадров главы: шаг ≥ 0.25 с, не больше ``limit`` (contact_sheet times)."""
    span = max(0.0, end - start)
    if span <= 0:
        return [round(start, 2)]
    step = max(SHEET_STEP, span / limit)
    out, t = [], start + min(step / 2, span / 2)
    while t < end and len(out) < limit:
        out.append(round(t, 2))
        t += step
    return out


def contrast_pairs() -> list[dict]:
    """Пары «плохо / хорошо» (пути к кадрам — в репозитории)."""
    try:
        data = json.loads((CONTRAST_DIR / "pairs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for pair in data.get("pairs") or []:
        item = dict(pair)
        for side in ("bad", "good"):
            if item.get(side):
                path = CONTRAST_DIR / str(item[side])
                item[f"{side}_path"] = str(path) if path.is_file() else None
                item[side] = f"docs/explainers/contrast/{item[side]}"
        out.append(item)
    return out


def _rounds(data: dict, key: str) -> list[dict]:
    return [r for r in data.get("rounds") or [] if r.get("chapter") == key]


def _state(rounds: list[dict]) -> str:
    if not rounds:
        return "not_checked"
    if rounds[-1].get("verdict") == "сдавать":
        return "passed"
    return "exhausted" if len(rounds) >= GL.MAX_ROUNDS else "needs_fix"


def _open_rows(entry: dict | None) -> list[dict]:
    if not entry:
        return []
    return [{k: i.get(k) for k in ("id", "finding", "severity", "status", "t", "regression")}
            for i in entry.get("items") or [] if i.get("status") != "fixed"]


def summary(store: Any, video: dict) -> dict:
    """Коротко: сколько глав сдано, полная ли проверка, что дальше (для шага «Готовый ролик»)."""
    chs = chapters(video)
    data = GL.load(int(video["clip_id"])) if video.get("clip_id") else {"rounds": []}
    states = []
    for ch in chs:
        rounds = _rounds(data, ch["key"])
        states.append({"key": ch["key"], "label": ch["label"], "state": _state(rounds), "rounds": len(rounds),
                       "start": ch["start"], "end": ch["end"]})
    done = sum(1 for s in states if s["state"] in ("passed", "exhausted"))
    complete = bool(states) and done == len(states)
    pending = next((s for s in states if s["state"] not in ("passed", "exhausted")), None)
    nxt = None
    if pending:
        verb = "свежий проверяющий" if pending["state"] == "not_checked" else "правки по таблице, потом новый проверяющий"
        nxt = (f"{pending['label']} ({pending['start']:.1f}–{pending['end']:.1f} с): {verb} — "
               f"explainer_chapter_qc, gauntlet_log(chapter=\"{pending['key']}\")")
    exhausted = [s["label"] for s in states if s["state"] == "exhausted"]
    return {"chapters": states, "complete": complete, "done": done, "total": len(states),
            "label": f"{done} из {len(states)} глав сданы" + (f" (без правок до конца: {', '.join(exhausted)})"
                                                           if exhausted else ""),
            "next": nxt}


def _by_chapter(findings: list[dict], chs: list[dict], key: str = "t") -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {c["key"]: [] for c in chs}
    for f in findings:
        t = f.get(key, f.get("t"))
        if t is None:
            continue
        ch = next((c for c in chs if c["start"] <= float(t) < c["end"]), chs[-1] if chs else None)
        if ch:
            out[ch["key"]].append(f)
    return out


def qc(store: Any, video_id: int, lint: bool = False, check: bool = False) -> dict:
    """Проверка по главам: отрезки, задания проверяющим, круги таблицы по главам, находки автопроверок по отрезкам."""
    video = E.get_video(store, video_id)
    chs = chapters(video)
    clip_id = video.get("clip_id")
    data = GL.load(int(clip_id)) if clip_id else {"rounds": [], "brief": ""}
    notes: list[str] = []
    lint_by: dict[str, list[dict]] = {}
    check_by: dict[str, list[dict]] = {}
    if lint and clip_id:
        try:
            from app.quality_lint import lint_clip
            from app.quality_lint_base import finding_line, priority_of

            res = lint_clip(store, int(clip_id))
            items = [{"t": f.get("t"), "priority": priority_of(f), "line": finding_line(f)}
                     for f in res.get("findings") or [] if f.get("severity") != "ok"]
            lint_by = _by_chapter(items, chs)
        except Exception as exc:  # noqa: BLE001 - линт — подсказка
            notes.append(f"lint_clip не вышел: {str(exc)[:200]}")
    if check and clip_id:
        try:
            from app.clip_qc import check_clip, finding_line as check_line

            res = check_clip(store, int(clip_id))
            items = [{"t": f.get("clip_t", f.get("t")), "status": f.get("status"), "line": check_line(f)}
                     for f in res.get("findings") or [] if f.get("status") != "ok"]
            check_by = _by_chapter(items, chs)
        except Exception as exc:  # noqa: BLE001 - нет рендера и т.п.
            notes.append(f"check_render не вышел: {str(exc)[:200]}")
    pairs = contrast_pairs()
    cuts = sorted({float(p["start"]) for p in (video.get("timeline") or {}).get("beats") or [] if p.get("start")})
    out_chapters = []
    for ch in chs:
        rounds = _rounds(data, ch["key"])
        state = _state(rounds)
        item = {"key": ch["key"], "label": ch["label"], "start": ch["start"], "end": ch["end"],
                "estimated": ch["estimated"], "beats": ch["beats"], "state": state, "state_label": CHAPTER_STATES[state],
                "rounds": len(rounds), "last_verdict": rounds[-1].get("verdict") if rounds else None,
                "open": _open_rows(rounds[-1] if rounds else None)}
        if lint:
            item["lint"] = lint_by.get(ch["key"], [])
        if check:
            item["check_render"] = check_by.get(ch["key"], [])
        if state in ("not_checked", "needs_fix") and clip_id:
            # Задание проверяющему этой главы: только кадры, бриф и пары — без плана монтажа и объяснений.
            item["reviewer"] = {
                "clip_id": int(clip_id), "chapter": ch["key"], "round": len(rounds) + 1,
                "range_sec": [ch["start"], ch["end"]], "contact_sheet_times": sheet_times(ch["start"], ch["end"]),
                "cuts": [c for c in cuts if ch["start"] < c < ch["end"]][:12],
                "brief": f"Тема: {video.get('topic')}. Что звучит в главе: {ch['text'][:600]}",
                "previous": [r for r in GL.table(int(clip_id), data)["rows"] if r.get("chapter") == ch["key"]],
                "log": f"gauntlet_log(chapter=\"{ch['key']}\", items=[…], verdict, reviewer, render_clip_id)"}
        out_chapters.append(item)
    total = summary(store, video)
    return {"video_id": int(video_id), "clip_id": clip_id, "multi": len(chs) > 1, "chapters": out_chapters,
            "complete": total["complete"], "label": total["label"], "next": total["next"],
            "max_rounds": GL.MAX_ROUNDS, "contrast_pairs": pairs, "notes": notes,
            "rule": ("На главу — свежий проверяющий: ему reviewer этой главы и пары contrast_pairs (Read по путям), "
                     "без твоего плана и объяснений. Он пишет gauntlet_log(chapter=…). Ты правишь открытые P0/P1, "
                     "перерендер — и НОВЫЙ проверяющий той же главы. Сам себе «сдавать» не пишешь.")}


__all__ = ["CONTRAST_DIR", "chapters", "contrast_pairs", "qc", "sheet_times", "summary"]
