"""MCP: согласование объяснялки (app/explainer_gates.py) и проверка по главам (app/explainer_qc.py).

Агент читает состояние 4 шагов и ЖДЁТ решения владельца; инструмента «одобрить» нет — одобряет только владелец
(карточка «Одобрение» / Telegram / панель ролика). Ресерч и утверждения «кусок текста → источник» присылает агент.
"""

from __future__ import annotations

from typing import Any

from app import explainer_gates as GT
from app import explainer_qc as Q
from app.agent_tools import Tool, ToolContext, ToolError, _obj

RULE = ("Одобряет только владелец (карточка «Одобрение», Telegram или панель ролика); ты ждёшь: до «Одобрить» текста "
        "нет озвучки, до раскадровки — ни голоса, ни новых поз. Владельцу пересказывай next и summary, не догадки.")


def _vid(args: dict) -> int:
    if args.get("video_id") in (None, "", 0):
        raise ToolError("нужен video_id (explainer_create / explainer_overview)")
    return int(args["video_id"])


def _call(fn: Any, *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except KeyError as exc:
        raise ToolError(str(exc).strip("'\"")) from exc
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


def _brief(state: dict) -> dict:
    gates = []
    for g in state["gates"]:
        item = {k: g.get(k) for k in ("gate", "label", "state", "state_label", "comment", "decided_by", "decided_at",
                                      "approval_id", "note") if g.get(k) not in (None, "")}
        if g["gate"] == "research" and isinstance(g.get("content"), dict):
            item["sources"] = [{"id": s.get("id"), "title": s.get("title")} for s in g["content"].get("sources") or []]
        gates.append(item)
    src = state["sources"]
    out = {"video_id": state["video_id"], "enabled": state["enabled"], "waiting_for": state["waiting_for"],
           "next": state["next"], "gates": gates, "all_approved": state["all_approved"],
           "sources": {"ok": src["ok"], "summary": src["summary"], "issues": src["issues"][:20],
                       "warnings": src["warnings"][:10], "unused_sources": src["unused_sources"]},
           "rule": RULE}
    if state.get("qc"):
        out["qc"] = {k: state["qc"].get(k) for k in ("label", "complete", "next")}
    for key in ("waited_sec", "changed"):
        if key in state:
            out[key] = state[key]
    return out


def h_gates(ctx: ToolContext, args: dict) -> dict:
    vid = _vid(args)
    return _brief(_call(GT.wait, ctx.store, vid, args.get("wait_sec") or 0))


def h_set_research(ctx: ToolContext, args: dict) -> dict:
    vid = _vid(args)
    data = {k: args.get(k) for k in ("brief", "summary", "sources", "facts")}
    return _brief(_call(GT.set_research, ctx.store, vid, data, "agent"))


def h_mark_claims(ctx: ToolContext, args: dict) -> dict:
    vid = _vid(args)
    if not any(args.get(k) for k in ("claims", "terms", "exempt")):
        raise ToolError("нужен claims [{text, source}] (и/или terms, exempt [{text, why}])")
    data = {k: args.get(k) or [] for k in ("claims", "terms", "exempt")}
    return _brief(_call(GT.set_claims, ctx.store, vid, data, "agent", bool(args.get("merge"))))


def h_chapter_qc(ctx: ToolContext, args: dict) -> dict:
    vid = _vid(args)
    out = _call(Q.qc, ctx.store, vid, lint=bool(args.get("lint")), check=bool(args.get("check")))
    state = _call(GT.sync, ctx.store, vid)  # все главы сданы — «Готовый ролик» уходит владельцу
    out["gates"] = {"waiting_for": state["waiting_for"], "next": state["next"]}
    return out


_CLAIM = _obj({"text": {"type": "string", "description": "кусок текста ровно как в сценарии (с числом/термином)"},
               "source": {"type": "string", "description": "id источника из ресерча"}}, ["text", "source"])


def tools() -> list[Tool]:
    return [
        Tool("explainer_gates", "Согласование объяснялки",
             "4 точки согласования ролика владельцем: research (тема, бриф, ресерч с источниками) → script (текст ДО "
             "озвучки) → storyboard (раскадровка: биты, позы, плашки, чипы) → final (готовый ролик после проверки "
             "по главам). state шага: blocked / missing / sources (числа без источника) / qc / ready / pending (ждёт "
             "владельца) / changes (правки, comment) / approved. waiting_for и next — чего ждём и что делать. "
             "sources — проверка: у каждого числа и термина на экране источник. wait_sec (≤ 55) — подождать решения "
             "владельца прямо в вызове. Одобрять агент не может. / Owner approval points of an explainer.",
             _obj({"video_id": {"type": "integer"}, "wait_sec": {"type": "number", "minimum": 0, "maximum": 55}},
                  ["video_id"]),
             h_gates, scope="project"),
        Tool("explainer_set_research", "Пишу ресерч объяснялки",
             "Шаг 1 — ресерч к ролику: brief (о чём, для кого, угол), summary (выжимка 5–10 фраз), sources [{id «s1», "
             "title, url, note — что именно там сказано}], facts [{text — факт с числом или термином, source — id}]. "
             "Только проверенные источники: без них числа в текст не попадут. Уходит владельцу на одобрение; правка "
             "после одобрения — снова на одобрение. / Set the research (brief, summary, sources) for approval.",
             _obj({"video_id": {"type": "integer"}, "brief": {"type": "string"}, "summary": {"type": "string"},
                   "sources": {"type": "array", "items": _obj({"id": {"type": "string"}, "title": {"type": "string"},
                                                               "url": {"type": "string"}, "note": {"type": "string"}})},
                   "facts": {"type": "array", "items": _CLAIM}},
                  ["video_id", "summary", "sources"]),
             h_set_research, mutating=True, scope="project"),
        Tool("explainer_mark_claims", "Связываю числа с источниками",
             "Часть шага 2: claims [{text — кусок текста сценария ровно как написан, с числом или термином; source — id "
             "из ресерча}], terms — термины, которые на экране должны иметь источник («мелатонин»), exempt [{text, "
             "why}] — число без источника по понятной причине («три ошибки» — счёт пунктов), причину видит владелец. "
             "merge=true — добавить к прежним. Без этого текст с числами владельцу не уходит. / Link on-screen "
             "numbers and terms to research sources.",
             _obj({"video_id": {"type": "integer"}, "claims": {"type": "array", "items": _CLAIM},
                   "terms": {"type": "array", "items": {"type": "string"}},
                   "exempt": {"type": "array", "items": _obj({"text": {"type": "string"}, "why": {"type": "string"}},
                                                             ["text", "why"])},
                   "merge": {"type": "boolean"}}, ["video_id"]),
             h_mark_claims, mutating=True, scope="project"),
        Tool("explainer_chapter_qc", "Проверка объяснялки по главам",
             "Главы собранного ролика (Начало, Пункт N, Концовка): отрезок времени, состояние (не проверена / правки / "
             "сдана / 3 круга), круги таблицы gauntlet по главе и reviewer — задание СВЕЖЕМУ проверяющему этой главы "
             "(clip_id, отрезок, моменты contact_sheet, склейки, бриф главы, прошлые пункты). contrast_pairs — кадры "
             "«плохо / хорошо» для проверяющего. lint=true — находки lint_clip по главам, check=true — check_render "
             "по главам (нужен рендер). Проверяющий пишет gauntlet_log(chapter=key). Все главы сданы — «Готовый ролик» "
             "уходит владельцу сам. / Per-chapter review state of an explainer.",
             _obj({"video_id": {"type": "integer"}, "lint": {"type": "boolean"}, "check": {"type": "boolean"}},
                  ["video_id"]),
             h_chapter_qc, scope="project", cost=("cpu",)),
    ]


TOOL_NAMES = ("explainer_gates", "explainer_set_research", "explainer_mark_claims", "explainer_chapter_qc")
