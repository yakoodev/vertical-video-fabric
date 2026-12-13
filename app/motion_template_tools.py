"""Галерея шаблонов моушна для ИИ-монтажёра и MCP: список шаблонов и вставка шаблона в клип.

Шаблоны живут в движке (frontend/src/motion/templates*.ts) — одна правда для редактора и агента: сервис
спрашивает их у компоновщика (``node motion-render.mjs --list-templates`` / ``--build-template job.json``),
тот же ``buildTemplate`` с переносом в формат клипа, что у галереи редактора. Вставка — через
``add_layers`` (те же проверки, линт и предел слоёв); ключи камеры шаблона («Бум!») вливаются в
``render.camera``.

Ручки шаблона (``controls``, frontend/src/motion/templates/controls.ts): у вставленных слоёв ``template: {id, inst,
uid}``, ручка — роль слоя и путь параметра. ``set_template_controls`` ставит значения ручек во всём экземпляре —
тот же разбор путей, что у инспектора редактора (``_write_param`` ↔ ``writeParam``).
"""

from __future__ import annotations

import copy
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from app.template_slots import check_params, template_guidance
from app.tool_core import _current_render, _num, _obj, _save_render, Tool, ToolContext, ToolError

CLI_TIMEOUT = 30
_LIST_CACHE: dict[tuple, list[dict]] = {}


def _command() -> list[str]:
    from app.motion_render import CompositorMissing, compositor_command

    try:
        return compositor_command()
    except CompositorMissing as exc:
        raise ToolError(f"шаблоны недоступны: {exc}") from exc


def _run(args: list[str]) -> Any:
    command = _command()
    try:
        proc = subprocess.run([*command, *args], capture_output=True, text=True, encoding="utf-8",
                              timeout=CLI_TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ToolError(f"компоновщик не ответил: {exc}") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-1:] or ["?"]
        raise ToolError(f"шаблон не собран: {tail[0][:300]}")
    try:
        return json.loads(proc.stdout)
    except ValueError as exc:
        raise ToolError("компоновщик вернул не JSON") from exc


def list_templates() -> list[dict]:
    """Все шаблоны галереи (кэш на сборку компоновщика)."""
    command = _command()
    script = Path(command[-1])
    key = (str(script), script.stat().st_mtime if script.exists() else 0)
    if key not in _LIST_CACHE:
        _LIST_CACHE.clear()
        _LIST_CACHE[key] = _run(["--list-templates"])
    return _LIST_CACHE[key]


def build_template(template_id: str, params: dict | None, at: float, fmt: str | None = None) -> dict:
    """{layers, camera?} шаблона с параметрами (остальные — по умолчанию) в момент ``at`` клипа."""
    with tempfile.TemporaryDirectory(prefix="vvf-tpl-") as tmp:
        job = Path(tmp) / "job.json"
        job.write_text(json.dumps({"id": template_id, "params": params or {}, "at": at, "format": fmt},
                                  ensure_ascii=False), encoding="utf-8")
        return _run(["--build-template", str(job)])


def _brief(t: dict) -> dict:
    return {
        "id": t.get("id"), "name": t.get("name"), "category": t.get("category"), "description": t.get("description"),
        "duration": t.get("duration"), **({"place": t["place"]} if t.get("place") else {}),
        "params": [{k: p[k] for k in ("name", "label", "type", "default", "options", "min", "max") if k in p}
                   for p in t.get("params") or []],
        **_controls_brief(t),
        **_pitfalls(t),
        **template_guidance(t),
    }


def _controls_brief(t: dict) -> dict:
    """Ручки шаблона (id, имя, вид, min/max) и умное растяжение — только если есть."""
    out: dict = {}
    controls = [{k: c[k] for k in ("id", "name", "kind", "min", "max") if k in c} for c in t.get("controls") or []]
    if controls:
        out["controls"] = controls
    if isinstance(t.get("responsive"), dict):
        out["responsive"] = t["responsive"]
    return out


def _pitfalls(t: dict) -> dict:
    """«Известные грабли» шаблона (frontend/src/motion/templates/pitfalls.ts) — только если есть."""
    items = [str(p) for p in t.get("pitfalls") or [] if str(p).strip()]
    return {"pitfalls": items} if items else {}


def _slots_only(t: dict) -> dict:
    """Слоты шаблона (лимиты текста) для короткого списка; самопроверка — в list_motion_templates(q: id)."""
    slots = template_guidance(t).get("slots")
    return {"slots": slots} if slots else {}


def h_list_motion_templates(_ctx: ToolContext, args: dict) -> dict:
    templates = list_templates()
    category = str(args.get("category") or "").strip().lower()
    query = str(args.get("q") or "").strip().lower()
    found = [t for t in templates
             if (not category or str(t.get("category") or "").lower() == category)
             and (not query or query in f"{t.get('id')} {t.get('name')} {t.get('description')}".lower())]
    categories = sorted({str(t.get("category")) for t in templates})
    return {
        "templates": [_brief(t) for t in found] if (category or query) else
        [{**{k: t.get(k) for k in ("id", "name", "category", "description", "duration")}, **_pitfalls(t),
          **_slots_only(t)} for t in found],
        "categories": categories,
        "themes": FLAT_THEMES_HINT,
        "next": "add_motion_template(template, params?, at) — параметры, которых нет, берутся по умолчанию; "
                "список параметров шаблона — list_motion_templates(q: id)",
    }


FLAT_THEMES_HINT = ("theme шаблонов «Плоский UI» (и counter/progress/top-3/lower-third-*): red — чёрно-красная, "
                    "dark — графит + индиго, light — светлая, brand — цвета бренда проекта (accent/plate подставятся "
                    "сами); classic у старых шаблонов — прежний вид")


def _brand_colors(ctx: ToolContext) -> dict:
    """accent/plate бренда проекта клипа — для theme: brand без своих цветов; нет бренда — {}."""
    try:
        from app.cover_variants import clip_brand

        plan = ctx.store.get_clip_plan(ctx.plan_id, include_segments=False)
        brand = clip_brand(ctx.store, {"clip_plan_id": ctx.plan_id, "source_id": plan.get("source_id")}) or {}
    except Exception:  # noqa: BLE001 - без бренда — тема brand на своих умолчаниях
        return {}
    colors = brand.get("colors") if isinstance(brand.get("colors"), dict) else {}
    return {k: colors[k] for k in ("accent", "plate") if isinstance(colors.get(k), str)}


def with_brand(params: dict, brand: dict) -> dict:
    """theme: brand без своих accent/plate — цвета бренда проекта; заданные явно не трогаем."""
    if str(params.get("theme") or "") != "brand" or not brand:
        return params
    out = dict(params)
    for key, value in brand.items():
        if not str(out.get(key) or "").strip():
            out[key] = value
    return out


def _brand_logo(ctx: ToolContext) -> str:
    """id логотипа бренда проекта клипа (строкой) — для шаблонов с картинкой-логотипом; нет — ""."""
    try:
        from app.cover_variants import clip_brand

        plan = ctx.store.get_clip_plan(ctx.plan_id, include_segments=False)
        brand = clip_brand(ctx.store, {"clip_plan_id": ctx.plan_id, "source_id": plan.get("source_id")}) or {}
    except Exception:  # noqa: BLE001 - без бренда — логотип должен прийти в params
        return ""
    return str(brand["logo_asset_id"]) if brand.get("logo_asset_id") else ""


def with_images(template: dict, params: dict, ctx: ToolContext) -> dict:
    """Параметры-картинки (type image: логотип заставки) без значения — логотип бренда проекта; нет и его — ошибка."""
    out = dict(params)
    for prm in template.get("params") or []:
        name = prm.get("name")
        if prm.get("type") != "image" or str(out.get(name) or "").strip():
            continue
        logo = _brand_logo(ctx)
        if not logo:
            raise ToolError(f"шаблону «{template.get('id')}» нужна картинка {name} — id файла из «Файлов для монтажа» "
                            "(у бренда проекта логотипа нет)", ["list_assets(kind: image) — найти логотип"])
        out[name] = logo
    return out


def placed_at(template: dict, params: dict, at: float, clip_duration: float) -> float:
    """Концовка (place end) не вылезает за клип: начало сдвигается, чтобы кончиться на последнем кадре."""
    if template.get("place") != "end" or clip_duration <= 0:
        return at
    length = _num(params.get("duration"), None) or float(template.get("duration") or 0)
    if at + length > clip_duration - 0.05:
        return round(max(0.0, clip_duration - length), 3)
    return at


def h_add_motion_template(ctx: ToolContext, args: dict) -> dict:
    from app.formats import settings_layers_format
    from app.layer_tools import h_add_layers
    from app.motion import normalize_camera

    template_id = str(args.get("template") or "").strip()
    if not template_id:
        raise ToolError("нужен template — id из list_motion_templates")
    template = next((t for t in list_templates() if str(t.get("id")) == template_id), None)
    if template is None:
        raise ToolError(f"шаблона «{template_id}» нет", ["list_motion_templates — список с категориями"])
    params = args.get("params") if isinstance(args.get("params"), dict) else {}
    if args.get("duration") is not None:
        params = {**params, "duration": args["duration"]}
    if str(params.get("theme") or "") == "brand":
        params = with_brand(params, _brand_colors(ctx))
    params = with_images(template, params, ctx)
    at = max(0.0, _num(args.get("at"), 0.0) or 0.0)
    if template.get("place") == "end":
        from app.tool_core import _clip_duration

        at = placed_at(template, params, at, _clip_duration(ctx))
    render = _current_render(ctx)
    built = build_template(template_id, params, at, settings_layers_format(render))
    layers = [l for l in built.get("layers") or [] if isinstance(l, dict)]
    if not layers:
        raise ToolError(f"шаблон «{template_id}» не дал слоёв")
    out = h_add_layers(ctx, {"layers": layers})
    camera = built.get("camera") or []
    if camera:
        fresh = _current_render(ctx)
        merged = sorted([*(fresh.get("camera") or []), *camera], key=lambda k: float(k.get("t") or 0))
        _save_render(ctx, {**fresh, "camera": normalize_camera(merged)})
        out["camera_keys_added"] = len(camera)
    out["template"] = template_id
    inst = next((str((l.get("template") or {}).get("inst") or "") for l in layers if isinstance(l.get("template"), dict)), "")
    if inst and template.get("controls"):
        out["inst"] = inst
        out["controls"] = [c.get("id") for c in template["controls"]]
        out["next_controls"] = f"set_template_controls(inst: {inst!r}, values: {{id: значение}}) — правка без знания слоёв"
    out.update(_pitfalls(template))  # грабли — сразу после вставки, пока есть что поправить
    # Слоты: текст длиннее лимита вёрстки — предупреждение сразу; самопроверка кадра — что спросить у view_frame.
    over = check_params(template, params)
    if over:
        out["slot_warnings"] = over
    out.update(template_guidance(template))
    if template.get("place") == "end":
        out["at"] = at
    return out


# ---------------------------------------------------------------- ручки вставленного шаблона

_COLOR = re.compile(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")


def role_matches(uid: Any, pattern: str) -> bool:
    """Роль слоя подходит под ручку: точное имя или «префикс*» (как roleMatches в controls.ts)."""
    if not isinstance(uid, str) or not uid:
        return False
    return uid.startswith(pattern[:-1]) if pattern.endswith("*") else uid == pattern


def _read_param(layer: dict, param: str) -> Any:
    if param == "enabled":
        return not layer.get("hidden")
    cur: Any = layer
    for part in param.split("."):
        if isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


def _write_param(layer: dict, param: str, value: Any) -> dict:
    """Копия слоя с ``value`` по пути (``enabled`` — hidden наоборот); недостающие объекты по пути создаются."""
    out = copy.deepcopy(layer)
    if param == "enabled":
        if value:
            out.pop("hidden", None)
        else:
            out["hidden"] = True
        return out
    parts = param.split(".")
    cur: Any = out
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        if isinstance(cur, list) and part.isdigit():
            index = int(part)
            while len(cur) <= index:
                cur.append(None)
            if last:
                cur[index] = value
            else:
                if not isinstance(cur[index], (dict, list)):
                    cur[index] = {}
                cur = cur[index]
        elif isinstance(cur, dict):
            if last:
                cur[part] = value
            else:
                if not isinstance(cur.get(part), (dict, list)):
                    cur[part] = {}
                cur = cur[part]
        else:
            return layer
    return out


def coerce_control(control: dict, value: Any) -> Any:
    """Значение к виду ручки (как coerceControl): число в min..max, галочка, цвет #hex, строка; не годится — None."""
    kind = control.get("kind")
    if kind == "checkbox":
        return value is True or value in ("true", 1, "1")
    if kind == "slider":
        number = _num(value, None)
        if number is None:
            return None
        lo = _num(control.get("min"), None)
        hi = _num(control.get("max"), None)
        if lo is not None:
            number = max(lo, number)
        if hi is not None:
            number = min(hi, number)
        return number
    if kind == "color":
        text = str(value or "").strip()
        return text if _COLOR.match(text) else None
    return None if value is None else str(value)


def apply_controls(layers: list[dict], inst: str, controls: list[dict], values: dict) -> tuple[list[dict], dict, list[str]]:
    """Поставить ручки ``values`` экземпляру ``inst``: (слои, что применено, проблемы). Незнакомая ручка — проблема."""
    by_id = {str(c.get("id")): c for c in controls}
    applied: dict = {}
    problems: list[str] = []
    out = list(layers)
    for key, raw in values.items():
        control = by_id.get(str(key))
        if control is None:
            problems.append(f"ручки {key!r} нет; есть: {', '.join(by_id) or 'никаких'}")
            continue
        value = coerce_control(control, raw)
        if value is None:
            problems.append(f"{key}: {raw!r} не подходит к ручке вида {control.get('kind')}")
            continue
        binds = [{"layer": control.get("layer"), "param": control.get("param")}, *(control.get("also") or [])]
        for i, layer in enumerate(out):
            ref = layer.get("template") if isinstance(layer.get("template"), dict) else {}
            if ref.get("inst") != inst:
                continue
            for bind in binds:
                if role_matches(ref.get("uid"), str(bind.get("layer") or "")):
                    out[i] = layer = _write_param(layer, str(bind.get("param") or ""), value)
        applied[str(key)] = value
    return out, applied, problems


def control_values(layers: list[dict], inst: str, controls: list[dict]) -> dict:
    """Текущие значения ручек экземпляра (у первого слоя роли)."""
    out: dict = {}
    for control in controls:
        layer = next((l for l in layers if isinstance(l.get("template"), dict) and l["template"].get("inst") == inst
                      and role_matches(l["template"].get("uid"), str(control.get("layer") or ""))), None)
        if layer is not None:
            out[str(control.get("id"))] = _read_param(layer, str(control.get("param") or ""))
    return out


def h_set_template_controls(ctx: ToolContext, args: dict) -> dict:
    from app import motion
    from app.tool_core import _layers_of

    render = _current_render(ctx)
    layers = _layers_of(render)
    inst = str(args.get("inst") or "").strip()
    layer_id = str(args.get("layer_id") or "").strip()
    if not inst and layer_id:
        hit = next((l for l in layers if str(l.get("id")) == layer_id), None)
        if hit is None:
            raise ToolError(f"слоя {layer_id} нет")
        inst = str((hit.get("template") or {}).get("inst") or "") if isinstance(hit.get("template"), dict) else ""
    members = [l for l in layers if isinstance(l.get("template"), dict) and l["template"].get("inst") == inst] if inst else []
    if not members:
        found = sorted({f"{l['template'].get('inst')} ({l['template'].get('id')})" for l in layers
                        if isinstance(l.get("template"), dict) and l["template"].get("inst")})
        raise ToolError("нужен inst экземпляра шаблона с ручками (или layer_id его слоя)",
                        [f"в клипе: {', '.join(found) or 'нет шаблонов с ручками'}"])
    template_id = str(members[0]["template"].get("id") or "")
    template = next((t for t in list_templates() if str(t.get("id")) == template_id), None)
    controls = (template or {}).get("controls") or []
    if not controls:
        raise ToolError(f"у шаблона «{template_id}» нет ручек — правь слои update_layer")
    values = args.get("values")
    if not isinstance(values, dict) or not values:
        return {"ok": True, "template": template_id, "inst": inst,
                "controls": [{**{k: c[k] for k in ("id", "name", "kind", "min", "max") if k in c}} for c in controls],
                "values": control_values(layers, inst, controls)}
    changed, applied, problems = apply_controls(layers, inst, controls, values)
    if problems and not applied:
        raise ToolError("ни одна ручка не поставлена", problems)
    ids = {str(l.get("id")) for l in members}
    normalized = {str(l.get("id")): l for l in motion.normalize_layers([l for l in changed if str(l.get("id")) in ids])}
    final = [normalized.get(str(l.get("id")), l) for l in changed]
    fresh = _save_render(ctx, {**render, "layers": final})
    out = {"ok": True, "template": template_id, "inst": inst, "applied": applied,
           "values": control_values(_layers_of(fresh), inst, controls)}
    if problems:
        out["problems"] = problems
    return out


def tools() -> list[Tool]:
    return [
        Tool(
            "list_motion_templates", "Смотрю шаблоны графики",
            "Галерея готовых шаблонов моушна (те же, что в редакторе): титры, плашки, инфографика, призывы, промо, "
            "РЕКЛАМА (одометр «больше 2 000 000», облако пузырей с числами, рейтинг со звёздами, экран с наклоном и "
            "наездом, карусель карточек с кольцами, волна голоса, фраза по словам в карточке, наклонная стена "
            "плиток, схема безопасной сделки с замком и «Готово»), ПЛОСКИЙ UI (хук-слово во весь кадр, чип «ОШИБКА 1» + "
            "заголовок, карточка с числом, сравнение полосами, чек-лист в окне, уведомление, окно браузера/чата, "
            "счётчик-пилюля, чип, фон под плашками; theme red|dark|light|brand — одна палитра на ролик), БРЕНД "
            "(заставка и концовка логотипом кистью: logo-intro / logo-outro), 3D. Без аргументов — короткий список; category "
            "или q (слово/ id) — с параметрами (имя, подпись, тип, умолчание). pitfalls — известные грабли шаблона: "
            "прочти до вставки. Вставка — add_motion_template. "
            "/ List motion gallery templates.",
            _obj({"category": {"type": "string", "description": "категория: Титры, Плашки, Инфографика, Призывы, "
                                                                 "Акценты, Списки, Мемы, Промо, Реклама, Плоский UI, "
                                                                 "Эффекты, Бренд, 3D"},
                  "q": {"type": "string", "description": "поиск по id, имени и описанию"}}),
            h_list_motion_templates,
            label=lambda a: f"Смотрю шаблоны {a.get('category') or a.get('q') or ''}".strip(),
        ),
        Tool(
            "add_motion_template", "Вставляю шаблон",
            "Вставить шаблон галереи слоями в момент at (с, шкала clip): template — id из list_motion_templates, "
            "params — его параметры (нет — по умолчанию; списки «a | b | c; d | e | f»), duration? — длина. Слои "
            "встают как add_layers (проверки, линт, предел), дальше правятся update_layer. Слои подогнаны под "
            "формат клипа. Параметр-картинка (type image, логотип) без значения — логотип бренда проекта. Концовка "
            "(place end, logo-outro) кончается на последнем кадре: at дальше длина − duration сдвигается. Проверка — "
            "view_frame внутри шаблона. / Insert a gallery template as layers.",
            _obj({"template": {"type": "string"}, "at": {"type": "number"},
                  "params": {"type": "object", "description": "параметры шаблона: {имя: значение}"},
                  "duration": {"type": "number"}},
                 ["template", "at"]),
            h_add_motion_template, mutating=True,
            label=lambda a: f"Вставляю шаблон {a.get('template')} на {a.get('at')} с",
        ),
        Tool(
            "set_template_controls", "Правлю ручки шаблона",
            "Ручки вставленного шаблона (controls из list_motion_templates: текст, цвет #hex, число, галочка): поставить "
            "значения во всём экземпляре без знания его слоёв — inst из ответа add_motion_template (или layer_id любого "
            "его слоя), values {id ручки: значение}. Без values — список ручек и текущие значения. Незнакомая ручка — "
            "ошибка с перечнем допустимых. Плашки с пином (pin) сами подстроятся под новый текст. / Set template controls.",
            _obj({"inst": {"type": "string", "description": "экземпляр шаблона (template.inst у его слоёв)"},
                  "layer_id": {"type": "string", "description": "или id любого слоя экземпляра"},
                  "values": {"type": "object", "description": "{id ручки: значение}"}}),
            h_set_template_controls, mutating=True,
            label=lambda a: f"Правлю ручки шаблона {a.get('inst') or a.get('layer_id') or ''}".strip(),
        ),
    ]
