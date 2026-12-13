"""Пресеты монтажа: одна манера монтажа — один файл ``app/edit_styles/<id>.md``.

Идея LumReels ``edit-styles/*.md`` (MIT), тексты свои. Файл — JSON-шапка между строками ``---`` и правила словами
ниже. Шапка — то, что сервис ставит и проверяет сам:

* ``pauses`` {min_pause, keep_pad, max_share} и ``fillers`` {remove} — что режет ``suggest_cuts`` без аргументов;
* ``length`` {min_sec, target_sec, max_sec} — длина готового ролика (предупреждение при выборе);
* ``subtitles`` {on, profile, max_words} — стиль субтитров дорожкой из библиотеки (по подписи стартового пака);
* ``zooms`` {punch_in, scale, min_gap_sec, when}, ``graphics`` {density, max_per_10s, kinds}, ``music`` {on, …} —
  наезды, плотность графики, музыка;
* ``render_look`` — образ рендера по подписи; ``focus_preset`` — пресет автофокуса (``auto_focus`` берёт его).

Правила словами читают ИИ-монтаж (``app/ai/montage.py``), ИИ-монтажёр чата (``app/ai/editor_agent.py``) и внешний агент
по MCP (``get_clip`` → ``edit_preset.rules``, ``get_edit_preset``). Выбор одним действием — ``apply_preset``
(кнопка в настройках клипа, инструмент ``apply_edit_preset``): образ, субтитры, музыка и отметка
``render_settings.edit_preset``. У проекта — пресет по умолчанию: клип без своего берёт его.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

PRESETS_DIR = Path(__file__).with_name("edit_styles")
PROJECT_KEY = "project_edit_preset:{pid}"
DENSITIES = ("none", "low", "medium", "high")
RULES_MAX_CHARS = 2400


def parse_preset(text: str, name: str = "") -> dict:
    """Текст файла → ``{**шапка, "rules": текст}``. Ошибка формата — ValueError."""
    body = text.lstrip("﻿").replace("\r\n", "\n")
    if not body.startswith("---\n"):
        raise ValueError(f"{name}: файл пресета начинается с «---» и JSON-шапки")
    end = body.find("\n---\n", 4)
    if end < 0:
        raise ValueError(f"{name}: шапка не закрыта строкой «---»")
    try:
        header = json.loads(body[4:end])
    except ValueError as exc:
        raise ValueError(f"{name}: шапка — не JSON ({exc})") from exc
    if not isinstance(header, dict):
        raise ValueError(f"{name}: шапка — JSON-объект")
    return {**header, "rules": body[end + 5:].strip()}


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def check_preset(p: dict) -> list[str]:
    """Проблемы шапки (пусто — годится). Подписи образа и субтитров сверяет тест со стартовым паком."""
    out: list[str] = []
    for key in ("id", "name", "short", "summary", "render_look", "focus_preset"):
        if not isinstance(p.get(key), str) or not p[key].strip():
            out.append(f"{key}: строка")
    if not isinstance(p.get("version"), int):
        out.append("version: целое")
    pauses = p.get("pauses") or {}
    mp, pad, share = (_num(pauses.get(k)) for k in ("min_pause", "keep_pad", "max_share"))
    if mp is None or not 0.1 <= mp <= 10:
        out.append("pauses.min_pause: 0.1–10 с")
    if pad is None or not 0 <= pad <= 1:
        out.append("pauses.keep_pad: 0–1 с")
    if share is None or not 0 < share <= 1:
        out.append("pauses.max_share: (0, 1]")
    if not isinstance((p.get("fillers") or {}).get("remove"), bool):
        out.append("fillers.remove: да/нет")
    length = p.get("length") or {}
    lo, mid, hi = (_num(length.get(k)) for k in ("min_sec", "target_sec", "max_sec"))
    if None in (lo, mid, hi) or not 0 < lo <= mid <= hi:  # type: ignore[operator]
        out.append("length: min_sec ≤ target_sec ≤ max_sec, секунды")
    subs = p.get("subtitles") or {}
    if not isinstance(subs.get("on"), bool) or not isinstance(subs.get("profile"), str):
        out.append("subtitles: {on, profile}")
    zooms = p.get("zooms") or {}
    if not isinstance(zooms.get("punch_in"), bool) or (_num(zooms.get("scale")) or 0) < 1:
        out.append("zooms: {punch_in, scale ≥ 1}")
    if not isinstance((p.get("music") or {}).get("on"), bool):
        out.append("music.on: да/нет")
    graphics = p.get("graphics") or {}
    if graphics.get("density") not in DENSITIES or _num(graphics.get("max_per_10s")) is None:
        out.append(f"graphics: density из {', '.join(DENSITIES)} и max_per_10s")
    if not str(p.get("rules") or "").strip():
        out.append("правила словами под шапкой пусты")
    elif len(p["rules"]) > RULES_MAX_CHARS:
        out.append(f"правила длиннее {RULES_MAX_CHARS} знаков — агент читает их каждый ход")
    try:
        from app.focus_presets import FOCUS_PRESETS

        if p.get("focus_preset") not in FOCUS_PRESETS:
            out.append(f"focus_preset: из {', '.join(FOCUS_PRESETS)}")
    except ImportError:  # pragma: no cover
        pass
    return out


@lru_cache(maxsize=1)
def presets() -> tuple[dict, ...]:
    out = []
    for path in sorted(PRESETS_DIR.glob("*.md")):
        preset = parse_preset(path.read_text(encoding="utf-8"), path.name)
        if preset.get("id") != path.stem:
            raise ValueError(f"{path.name}: id «{preset.get('id')}» не совпадает с именем файла")
        out.append(preset)
    return tuple(out)


def get_preset(preset_id: str) -> dict:
    key = str(preset_id or "").strip().lower()
    for p in presets():
        if key in (p["id"], p["name"].lower(), p["short"].lower()):
            return p
    raise KeyError(f"пресета монтажа «{preset_id}» нет; есть: {', '.join(p['id'] for p in presets())}")


def brief(p: dict) -> dict:
    return {"id": p["id"], "name": p["name"], "short": p["short"], "version": p["version"], "summary": p["summary"]}


def header(p: dict) -> dict:
    return {k: v for k, v in p.items() if k != "rules"}


def normalize_mark(raw: Any) -> dict | None:
    """Отметка в настройках клипа: ``{id, version}`` известного пресета или None."""
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
        return None
    try:
        p = get_preset(raw["id"])
    except KeyError:
        return None
    version = raw.get("version")
    return {"id": p["id"], "version": int(version) if isinstance(version, int) else int(p["version"])}


# --------------------------------------------------------------------------- #
# Проект и клип
# --------------------------------------------------------------------------- #


def project_preset(store: Any, project_id: int | None) -> str | None:
    if not project_id:
        return None
    try:
        value = store.get_app_setting_value(PROJECT_KEY.format(pid=int(project_id)))
    except Exception:  # noqa: BLE001 - нет настройки — нет пресета
        return None
    return str(value) if value else None


def set_project_preset(store: Any, project_id: int, preset_id: str | None) -> str | None:
    pid = get_preset(preset_id)["id"] if preset_id else ""
    store.set_app_setting(PROJECT_KEY.format(pid=int(project_id)), pid)
    return pid or None


def _plan_project(store: Any, clip_plan_id: int) -> int | None:
    from app.style_cards import plan_project

    return plan_project(store, clip_plan_id)


def plan_choice(store: Any, clip_plan_id: int) -> dict:
    """Пресет клипа: свой (``render_settings.edit_preset``), проекта и действующий."""
    plan = store.get_clip_plan(int(clip_plan_id), include_segments=False)
    own = normalize_mark((plan.get("render_settings") or {}).get("edit_preset"))
    project_id = _plan_project(store, int(clip_plan_id))
    proj = project_preset(store, project_id)
    try:
        proj = get_preset(proj)["id"] if proj else None
    except KeyError:
        proj = None
    effective = own["id"] if own else proj
    return {"clip_id": int(clip_plan_id), "own": own["id"] if own else None, "project_id": project_id,
            "project": proj, "effective": effective, "from": "clip" if own else ("project" if proj else None)}


def plan_preset(store: Any, clip_plan_id: int) -> dict | None:
    try:
        effective = plan_choice(store, clip_plan_id)["effective"]
        return get_preset(effective) if effective else None
    except Exception:  # noqa: BLE001 - пресет — подсказка: без него монтаж идёт как раньше
        return None


def plan_focus_preset(store: Any, clip_plan_id: int) -> str | None:
    p = plan_preset(store, clip_plan_id)
    return p["focus_preset"] if p else None


def pause_args(p: dict) -> dict:
    """Что ``suggest_cuts`` берёт из пресета: паузы, запас тишины, паразиты."""
    return {"mode": "both" if p["fillers"]["remove"] else "pauses", "min_pause": float(p["pauses"]["min_pause"]),
            "keep_pad": float(p["pauses"]["keep_pad"])}


def rules_text(p: dict) -> str:
    """Шапка коротко + правила — блок для подсказки агенту."""
    h = p
    zoom = h["zooms"]
    lines = [
        f"Пресет монтажа «{h['name']}» (v{h['version']}): {h['summary']}",
        f"Длина: {h['length']['min_sec']:g}–{h['length']['max_sec']:g} с, лучше ~{h['length']['target_sec']:g} с. "
        f"Паузы режь длиннее {h['pauses']['min_pause']:g} с"
        + (", слова-паразиты тоже" if h["fillers"]["remove"] else ", паразиты оставляй")
        + " (suggest_cuts без аргументов берёт это из пресета).",
        f"Субтитры: {'да' if h['subtitles']['on'] else 'нет'}, стиль «{h['subtitles']['profile']}», "
        f"до {h['subtitles'].get('max_words', 4)} слов в строке.",
        ("Наезды: " + (f"×{zoom['scale']:g}, не чаще раза в {zoom.get('min_gap_sec', 4):g} с — {zoom.get('when', '')}"
                       if zoom["punch_in"] else "без наездов")),
        f"Графика: {h['graphics']['density']}, до {h['graphics']['max_per_10s']:g} на 10 с"
        + (f" ({', '.join(h['graphics'].get('kinds') or [])})" if h["graphics"].get("kinds") else "") + ".",
        f"Музыка: {'да' if h['music']['on'] else 'нет'}" + (f" — {h['music']['note']}" if h["music"].get("note") else "")
        + ".",
        "Правила:",
        h["rules"],
    ]
    return "\n".join(lines)


def block_for_plan(store: Any, clip_plan_id: int) -> str:
    """Блок для первого запроса ИИ-монтажа и монтажёра чата; пусто — у клипа и проекта пресета нет."""
    p = plan_preset(store, clip_plan_id)
    return rules_text(p) if p else ""


def clip_view(store: Any, clip_plan_id: int) -> dict:
    """Поле ``edit_preset`` для get_clip: действующий пресет с правилами (откуда — клип или проект)."""
    try:
        choice = plan_choice(store, clip_plan_id)
        if not choice["effective"]:
            return {}
        p = get_preset(choice["effective"])
    except Exception:  # noqa: BLE001 - справка в get_clip, не повод его ронять
        return {}
    view = {**brief(p), "from": choice["from"], "pauses": pause_args(p), "length": p["length"],
            "subtitles": p["subtitles"], "zooms": p["zooms"], "graphics": p["graphics"], "music": p["music"],
            "focus_preset": p["focus_preset"], "rules": p["rules"]}
    if choice["from"] == "project":
        view["note"] = "пресет проекта: apply_edit_preset() поставит его клипу (образ, субтитры, музыка)"
    return {"edit_preset": view}


def _label_id(items: list[dict], label: str) -> int | None:
    found = next((i for i in items if i.get("label") == label), None)
    return int(found["id"]) if found else None


def apply_preset(store: Any, clip_plan_id: int, preset_id: str, *, before_change: Callable[[], None] | None = None,
                 project_default: bool = False) -> dict:
    """Поставить клипу пресет монтажа: образ, субтитры дорожкой, музыка, отметка. Повтор — тот же результат."""
    from app.tool_core import clip_timeline

    p = get_preset(preset_id)
    timeline = clip_timeline(store, clip_plan_id)
    render, duration = dict(timeline["render"]), float(timeline["duration"])
    changes: list[str] = []
    warnings: list[str] = []

    look = _label_id(store.list_ffmpeg_presets(), p["render_look"])
    if look:
        render["preset_id"] = look
        changes.append(f"образ «{p['render_look']}»")
    else:
        warnings.append(f"образа «{p['render_look']}» нет в библиотеке — образ не тронут")
    subs = p["subtitles"]
    render["subs_on"] = bool(subs["on"])
    if subs["on"]:
        sub = _label_id(store.list_subtitle_profiles(), subs["profile"])
        if sub:
            render["sub_id"] = sub
            changes.append(f"субтитры «{subs['profile']}»")
        else:
            warnings.append(f"стиля субтитров «{subs['profile']}» нет в библиотеке — стиль не тронут")
    else:
        changes.append("субтитры выключены")
    if p["music"]["on"]:
        if render.get("track_id"):
            render["music_on"] = True
            changes.append("музыка включена")
        else:
            warnings.append("пресет с музыкой, но трек клипа не выбран — выбери трек (music_on сам не включится)")
    else:
        render["music_on"] = False
        changes.append("музыка выключена")
    render["edit_preset"] = {"id": p["id"], "version": p["version"]}

    lo, hi = float(p["length"]["min_sec"]), float(p["length"]["max_sec"])
    if duration > hi + 0.5:
        warnings.append(f"клип {duration:.0f} с — длиннее {hi:g} с для «{p['short']}»: сократи (suggest_cuts, trim_piece)")
    elif 0 < duration < lo - 0.5:
        warnings.append(f"клип {duration:.0f} с — короче {lo:g} с для «{p['short']}»")

    if before_change is not None:
        before_change()
    else:
        from app.clip_history import snapshot

        snapshot(store, clip_plan_id, f"пресет монтажа «{p['short']}»")
    store.set_clip_plan_render_settings(clip_plan_id, render)
    out: dict = {"ok": True, "preset": brief(p), "changes": changes, "warnings": warnings,
                 "next": ("suggest_cuts() без аргументов — паузы и паразиты по пресету, затем apply_cuts; наезды и "
                          f"графика — по правилам (rules); auto_focus возьмёт пресет кадра «{p['focus_preset']}»"),
                 "rules": p["rules"]}
    if project_default:
        project_id = _plan_project(store, clip_plan_id)
        if project_id:
            set_project_preset(store, int(project_id), p["id"])
            out["project_default"] = int(project_id)
        else:
            warnings.append("клип вне проекта — пресет проекта не записан")
    return out


# --------------------------------------------------------------------------- #
# Инструменты агента
# --------------------------------------------------------------------------- #


def tools() -> list:
    from app.tool_core import Tool, ToolError, _obj

    def h_list(ctx: Any, _args: dict) -> dict:
        out: dict = {"presets": [brief(p) for p in presets()],
                     "next": "get_edit_preset(id) — шапка и правила; apply_edit_preset(id) — поставить клипу"}
        if ctx.clip_plan_id is not None:
            try:
                out["clip"] = plan_choice(ctx.store, int(ctx.clip_plan_id))
            except (KeyError, TypeError, ValueError):
                pass
        return out

    def h_get(ctx: Any, args: dict) -> dict:
        pid = str(args.get("id") or "").strip()
        if not pid and ctx.clip_plan_id is not None:
            pid = plan_choice(ctx.store, int(ctx.clip_plan_id))["effective"] or ""
        if not pid:
            raise ToolError("нужен id пресета (list_edit_presets); у клипа и проекта пресета нет")
        try:
            p = get_preset(pid)
        except KeyError as exc:
            raise ToolError(str(exc).strip("'\"")) from exc
        return {"preset": header(p), "rules": p["rules"]}

    def h_apply(ctx: Any, args: dict) -> dict:
        pid = str(args.get("id") or "").strip() or (plan_choice(ctx.store, ctx.plan_id)["project"] or "")
        if not pid:
            raise ToolError("нужен id из list_edit_presets (у проекта клипа своего пресета нет)")
        try:
            return apply_preset(ctx.store, ctx.plan_id, pid, before_change=ctx.before_change,
                                project_default=bool(args.get("project_default")))
        except (KeyError, ValueError) as exc:
            raise ToolError(str(exc).strip("'\"")) from exc

    return [
        Tool("list_edit_presets", "Смотрю пресеты монтажа",
             "Пресеты монтажа (манера: разговорный стрим, подкаст, топ-список): паузы, паразиты, длина, субтитры, "
             "наезды, музыка, плотность графики + правила словами. clip — пресет клипа и проекта. "
             "Чем отличается от list_styles: стиль — как ролик выглядит, пресет монтажа — как он смонтирован. "
             "/ List edit presets.",
             _obj({}), h_list, scope="global"),
        Tool("get_edit_preset", "Читаю пресет монтажа",
             "Шапка и правила пресета монтажа; без id — пресет клипа (свой или проекта). / Get an edit preset.",
             _obj({"id": {"type": "string", "description": "id из list_edit_presets"}}), h_get, scope="global"),
        Tool("apply_edit_preset", "Ставлю пресет монтажа",
             "Поставить клипу пресет монтажа одним вызовом: образ рендера, субтитры дорожкой, музыка вкл/выкл, отметка. "
             "Потом suggest_cuts() без аргументов режет паузы и паразиты по пресету, auto_focus берёт его пресет "
             "кадра. Ответ rules — правила монтажа словами. Повтор не плодит дублей, Ctrl+Z откатит. id — из "
             "list_edit_presets (нет — пресет проекта); project_default — сделать пресетом проекта. "
             "/ Apply an edit preset to the clip.",
             _obj({"id": {"type": "string", "description": "id из list_edit_presets"},
                   "project_default": {"type": "boolean", "description": "запомнить пресетом проекта клипа"}}),
             h_apply, mutating=True, label=lambda a: f"Ставлю пресет монтажа {a.get('id') or 'проекта'}"),
    ]
