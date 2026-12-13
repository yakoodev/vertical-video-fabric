"""Короткий ``tools/list`` MCP: основа по умолчанию, остальное — ``find_tools`` и вызов по имени.

Зачем. Инструментов под 300, полный ``tools/list`` — сотни килобайт: клиент держит их в контексте модели на каждом
ходе, и модель теряется в похожих именах. Идея — kajisho5/ffmpeg-skill (MIT): по умолчанию сервер показывает ~16
основных инструментов и мета-инструмент поиска, а вызвать по имени можно ЛЮБОЙ (``tools/call`` не сверяется со
списком — клиент со старым закэшированным полным списком работает как раньше).

* ``MCP_CORE_TOOLS`` — основа: одно место, новые инструменты других модулей сюда не нужно добавлять — они сразу
  находятся ``find_tools`` (группа из ``app/chat_tools.GROUPS`` или ``other``) и вызываются по имени.
* ``find_tools(query | group)`` — поиск по имени, подписи и описанию; без аргументов — группы со списком имён.
  Немного находок (или ``schemas: true``) — сразу со схемами аргументов.
* ``call_tool(name, arguments)`` — вызвать неперечисленный инструмент для клиентов, которые дают модели только
  инструменты из ``tools/list`` (Claude Code, Codex). Ответ — ответ самого инструмента.
* Полный список: ``/mcp?tools=all`` (или заголовок ``X-VVF-Tools: all``, env ``MCP_TOOLS=all``, или
  ``params._meta["vvf/tools"]`` у ``tools/list``). Основа плюс группы/имена: ``?tools=core,voice_edit,set_camera``.
  Сервер stateless: настройку из ``initialize`` запомнить негде, поэтому — адрес подключения клиента.

Встроенный чат и ИИ-монтажёр этот модуль не трогает: у них свои наборы (``app/chat_tools.py`` BASE/GROUPS).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

# Основа tools/list (порядок — как в списке). Выбор — по плейбукам (docs/playbooks, docs/AGENTS.md: чаще всего названы
# view_frame, lint_clip, get_clip, contact_sheet, add_layers, render_status, update_layer) и по общему порядку любой
# работы: найти клип → посмотреть → поправить слоями → рендер → проверить → сдать в «Ленту».
MCP_CORE_TOOLS: tuple[str, ...] = (
    "list_projects", "list_clips", "get_clip",         # найти работу
    "view_frame", "contact_sheet",                     # посмотреть глазами
    "add_layers", "update_layer", "list_assets",       # поправить (слои — основной способ правки)
    "render_clip", "render_status",                    # готовый mp4
    "lint_clip", "check_render",                       # проверить перед сдачей (числа, не «смотрится хорошо»)
    "get_playbook", "get_motion_rules",                # как делать: шаги заказа, правила движения
    "editor_pointers",                                 # на что владелец указывает в монтажке
    "feed_add_version",                                # сдать версию владельцу
    "describe_tool",                                   # полное описание любого инструмента
    "voice_edit_next", "voice_edit_progress", "voice_edit_done",  # голосовой монтаж через Claude по подписке
)
FIND_TOOLS = "find_tools"
CALL_TOOL = "call_tool"
META_NAMES: tuple[str, ...] = (FIND_TOOLS, CALL_TOOL)
CORE_GROUP = "core"
ALL_WORDS = ("all", "full", "*")
FIND_LIMIT_DEFAULT = 12
FIND_LIMIT_MAX = 60
SCHEMAS_INLINE_MAX = 5  # столько находок и меньше — сразу со схемами (можно звать call_tool без describe_tool)
SUMMARY_LIMIT = 170


@dataclass(frozen=True)
class ToolsMode:
    """Что перечислять в tools/list: ``everything`` или основа + ``extra`` (группы и имена)."""

    everything: bool = False
    extra: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        return "all" if self.everything else ",".join((CORE_GROUP, *self.extra))


def parse_mode(raw: Any) -> ToolsMode:
    """``core`` | ``all`` | «core,группа,имя_инструмента» через запятую; пусто — основа."""
    tokens = [t.strip().lower() for t in re.split(r"[,\s]+", str(raw or "")) if t.strip()]
    if any(t in ALL_WORDS for t in tokens):
        return ToolsMode(everything=True)
    return ToolsMode(extra=tuple(dict.fromkeys(t for t in tokens if t != CORE_GROUP)))


def resolve_mode(request_value: Any = None, list_params: dict | None = None) -> ToolsMode:
    """Режим списка: ``params._meta["vvf/tools"]`` у tools/list → адрес/заголовок клиента → ``settings.mcp_tools``."""
    from app.settings import settings

    if isinstance(request_value, ToolsMode):
        return request_value
    meta =(list_params or {}).get("_meta") if isinstance(list_params, dict) else None
    for value in ((meta or {}).get("vvf/tools") if isinstance(meta, dict) else None, request_value):
        if value not in (None, ""):
            return parse_mode(value)
    return parse_mode(getattr(settings, "mcp_tools", "core"))


# --------------------------------------------------------------------------- #
# Группы
# --------------------------------------------------------------------------- #


def tool_groups(catalog: list[dict]) -> dict[str, tuple[str, list[str]]]:
    """{группа: (описание, [имена из catalog])}. Группы — те же, что у чата (``app/chat_tools.GROUPS``), плюс
    основа, проектные, свои MCP (голосовой монтаж, монтажка) и ``other`` — всё, что никуда не попало."""
    from app import agent_tools, chat_tools, editor_pointers, voice_edit_mcp

    names = [t["name"] for t in catalog]
    known = set(names)
    out: dict[str, tuple[str, list[str]]] = {
        CORE_GROUP: ("основа: всегда в tools/list", [n for n in MCP_CORE_TOOLS if n in known]),
    }
    for group, (desc, members) in chat_tools.GROUPS.items():
        out[group] = (desc, [n for n in dict.fromkeys(members) if n in known])
    taken = {n for _d, members in out.values() for n in members}
    project = [t.name for t in agent_tools._project_tools() if t.name in known and t.name not in taken]
    out["project"] = ("проекты-серии: бриф, правила, гипотезы, статистика, одобрение, расписание, автопилот, "
                      "вопросы по стриму", project)
    out["voice_edit"] = ("голосовой монтаж «Claude по подписке»: взять команду из монтажки, журнал, закрыть",
                         [n for n in voice_edit_mcp.NAMES if n in known])
    out["editor"] = ("открытая монтажка: на что указывает владелец, его пометки на кадре (1A, 1B…), твои метки-вопросы "
                     "на таймлайне и дубли (варианты слоёв и кусков)",
                     [n for n in (*editor_pointers.NAMES, "frame_marks", "resolve_frame_marks", "tacks", "pin_tack",
                                  "reply_tack", "takes", "add_takes", "select_take") if n in known])
    taken = {n for _d, members in out.values() for n in members}
    out["other"] = ("остальное", [n for n in names if n not in taken])
    return {g: v for g, v in out.items() if v[1]}


def group_of(name: str, groups: dict[str, tuple[str, list[str]]]) -> str:
    """Главная группа инструмента: первая не «основа», где он есть (основа — если больше нигде)."""
    for group, (_d, members) in groups.items():
        if group != CORE_GROUP and name in members:
            return group
    return CORE_GROUP if name in groups.get(CORE_GROUP, ("", []))[1] else "other"


# --------------------------------------------------------------------------- #
# tools/list
# --------------------------------------------------------------------------- #


def meta_tools() -> list[dict]:
    return [
        {
            "name": FIND_TOOLS,
            "title": "Найти инструмент",
            "description": (
                "В tools/list — только основа; ещё ~250 инструментов (субтитры, звук и музыка, камера, вырезы, мемы, "
                "обложки, озвучка, проекты, 3D, объяснялки, AMV…) находятся здесь. query — слова (рус/англ: «музыка», "
                "«наезд камеры», «мат», «субтитры»), group — группа целиком; без аргументов — группы и имена. "
                f"До {SCHEMAS_INLINE_MAX} находок — сразу со схемой аргументов (schemas: true — всегда). Вызов "
                "найденного — call_tool(name, arguments) или tools/call по имени: вызвать можно любой инструмент, "
                "даже не из списка. / Search the full tool catalogue (only core tools are listed); call any tool by "
                "name or via call_tool."),
            "inputSchema": {"type": "object", "properties": {
                "query": {"type": "string", "description": "что нужно сделать, словами (рус/англ) или часть имени"},
                "group": {"type": "string", "description": "группа: montage, subtitles, audio, cuts, voice, screens, "
                                                           "assets, sources, feed, web, game, motion, project, "
                                                           "voice_edit, other… (список — без аргументов)"},
                "limit": {"type": "integer", "minimum": 1, "maximum": FIND_LIMIT_MAX},
                "schemas": {"type": "boolean", "description": "дать схемы аргументов у всех находок"},
            }},
            "annotations": {"title": "Найти инструмент", "readOnlyHint": True, "destructiveHint": False,
                            "idempotentHint": True, "openWorldHint": False},
        },
        {
            "name": CALL_TOOL,
            "title": "Вызвать инструмент по имени",
            "description": (
                "Вызвать любой инструмент сервиса, которого нет в tools/list (нашёлся через find_tools или назван в "
                "плейбуке): name — имя, arguments — его аргументы (клиповым — clip_id внутри arguments). Ответ — ответ "
                "самого инструмента; правила те же (проверка аргументов, замки владельца, платное — только с его «да», "
                "снимок истории на правку). / Call any tool by name with its arguments."),
            "inputSchema": {"type": "object", "properties": {
                "name": {"type": "string", "description": "имя инструмента (find_tools)"},
                "arguments": {"type": "object", "description": "аргументы инструмента, как в его схеме"},
            }, "required": ["name"]},
            "annotations": {"title": "Вызвать инструмент по имени", "readOnlyHint": False, "destructiveHint": True,
                            "idempotentHint": False, "openWorldHint": True},
        },
    ]


def listed_tools(catalog: list[dict], mode: ToolsMode) -> list[dict]:
    """tools/list по режиму: мета-инструменты + основа (+ добавленные группы и имена) или всё."""
    if mode.everything:
        return [*meta_tools(), *catalog]
    by_name = {t["name"]: t for t in catalog}
    names = list(MCP_CORE_TOOLS)
    if mode.extra:
        groups = tool_groups(catalog)
        for token in mode.extra:
            names += groups[token][1] if token in groups else [token]
    return [*meta_tools(), *(by_name[n] for n in dict.fromkeys(names) if n in by_name)]


# --------------------------------------------------------------------------- #
# find_tools
# --------------------------------------------------------------------------- #


def _summary(text: str) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    head = text.split(" … ", 1)[0]
    if len(head) <= SUMMARY_LIMIT:
        return head
    cut = head[:SUMMARY_LIMIT]
    stop = cut.rfind(". ")
    if stop > SUMMARY_LIMIT // 3:
        return cut[:stop + 1]
    space = cut.rfind(" ")
    return (cut[:space] if space > SUMMARY_LIMIT // 2 else cut).rstrip(" ,;:(") + "…"


def _stems(query: str) -> list[str]:
    out = []
    for word in re.findall(r"\w+", str(query or "").lower()):
        if len(word) < 2:
            continue
        # Русские окончания: «музыку», «музыка» → «музык»; короткое слово — как есть.
        out.append(word if len(word) <= 4 else word[:max(4, len(word) - 2)])
    return list(dict.fromkeys(out))


def _full_description(name: str, fallback: str) -> str:
    from app import agent_tools

    try:
        return agent_tools.get_tool(name).description
    except KeyError:
        return fallback


def _score(entry: dict, stems: list[str], raw: str) -> int:
    name = entry["name"].lower()
    if raw and name == raw:
        return 1000
    title = str(entry.get("title") or "").lower()
    desc = _full_description(entry["name"], entry.get("description") or "").lower()
    parts = name.split("_")
    score = matched = 0
    for stem in stems:
        # С начала слова: «мат» — мат, а не «формат»; в имени — с начала части (set_music → music).
        word = re.compile(r"(?<![^\W_])" + re.escape(stem))
        hit = 0
        if any(p.startswith(stem) for p in parts) or (len(stem) >= 5 and stem in name):
            hit += 8
        if word.search(title):
            hit += 5
        found = len(word.findall(desc))
        if found:
            hit += 1 + min(2, found // 3)
        score += hit
        matched += 1 if hit else 0
    if not matched:
        return 0
    return score + (6 * matched if matched == len(stems) and len(stems) > 1 else 0)


def _row(entry: dict, groups: dict, listed: set[str], with_schema: bool) -> dict:
    row = {"name": entry["name"], "title": entry.get("title") or entry["name"],
           "group": group_of(entry["name"], groups), "summary": _summary(entry.get("description") or ""),
           "listed": entry["name"] in listed}
    annotations = entry.get("annotations") or {}
    if annotations.get("readOnlyHint"):
        row["read_only"] = True
    cost = (entry.get("_meta") or {}).get("vvf/cost")
    if cost:
        row["cost"] = cost
    if with_schema:
        row["inputSchema"] = entry.get("inputSchema") or {"type": "object", "properties": {}}
    return row


def find_tools(catalog: list[dict], args: dict, listed_names: set[str]) -> dict:
    """Ответ find_tools: группы (без аргументов), группа целиком или поиск по словам."""
    groups = tool_groups(catalog)
    by_name = {t["name"]: t for t in catalog}
    query = str(args.get("query") or "").strip()
    group = str(args.get("group") or "").strip().lower()
    try:
        limit = max(1, min(FIND_LIMIT_MAX, int(args.get("limit") or FIND_LIMIT_DEFAULT)))
    except (TypeError, ValueError):
        limit = FIND_LIMIT_DEFAULT
    schemas = bool(args.get("schemas"))
    how = ("вызов: call_tool(name, arguments) или tools/call по имени; полное описание — describe_tool(name); "
           "полный tools/list — адрес /mcp?tools=all")
    if not query and not group:
        return {"ok": True, "total": len(catalog), "listed": sorted(listed_names & set(by_name)),
                "groups": [{"group": g, "description": d, "count": len(m), "tools": m} for g, (d, m) in groups.items()],
                "note": "find_tools(group=…) — группа с описаниями, find_tools(query=…) — поиск. " + how}
    if group and group not in groups:
        import difflib

        near = difflib.get_close_matches(group, list(groups), n=3, cutoff=0.4)
        return {"ok": False, "error": f"нет группы {group}" + (f" — может, {', '.join(near)}?" if near else ""),
                "groups": list(groups)}
    pool = [by_name[n] for n in groups[group][1]] if group else list(catalog)
    if query:
        stems, raw = _stems(query), query.lower().strip()
        scored = [(s, i, e) for i, e in enumerate(pool) if (s := _score(e, stems, raw)) > 0]
        scored.sort(key=lambda x: (-x[0], x[1]))
        found = [e for _s, _i, e in scored]
    else:
        found = pool
    total = len(found)
    found = found[:limit]
    with_schema = schemas or len(found) <= SCHEMAS_INLINE_MAX
    out: dict = {"ok": True, "query": query or None, "group": group or None, "total": total,
                 "tools": [_row(e, groups, listed_names, with_schema) for e in found], "note": how}
    if total > len(found):
        out["truncated"] = True
        out["note"] = f"показано {len(found)} из {total}: уточни query или limit. " + how
    if not found:
        out["note"] = "ничего не нашлось: другие слова (рус/англ) или find_tools() — все группы. " + how
    return out
