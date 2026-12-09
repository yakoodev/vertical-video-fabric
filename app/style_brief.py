"""Бриф стиля перед новым клипом проекта (идея bang-motion, MIT; docs/NOTICE-motion.md). Тексты и правила свои.

Перед новым клипом агент делает бриф: три кандидата вида, у каждого цвета палитры — откуда он (``reference`` —
референс владельца или карточка стиля, ``asset`` — файл из «Файлов для монтажа», ``brand`` — бренд), и проверка,
что новый клип отличается от ПРОШЛОГО клипа проекта хотя бы по 3 осям из 4:

* ``palette`` — цвета (слои, субтитры, фон): общих близких цветов меньше половины;
* ``typography`` — шрифты: ни одного общего (или прошлый без шрифтов);
* ``layout`` — раскладка: режим кадра, где стоят тексты (верх/середина/низ), вид субтитров, фон;
* ``motion`` — движение: переходы, входы/выходы, постоянное движение, камера, эффект кадра.

Ось сравнивается по токенам; если в прошлом клипе по оси пусто — повторять нечего, ось считается отличной.
Кандидаты — свои от агента (``candidates``) или собранные сервисом: карточки оформления (``app/style_cards.json``),
закреплённые референсы проекта с разобранной палитрой, бренд (``brand_id``), файл (``asset_id``).
Выбранный бриф (``choose``) хранится у клипа (``style_brief:clip:<id>``) и идёт ИИ-монтажёру в контекст
(``brief_block`` из ``app/style_catalog.block_for_plan``).
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

AXES = ("palette", "typography", "layout", "motion")
AXIS_LABELS = {"palette": "палитра", "typography": "шрифты", "layout": "раскладка", "motion": "движение"}
SOURCES = ("reference", "asset", "brand")
SOURCE_LABELS = {"reference": "референс", "asset": "файл", "brand": "бренд"}
MIN_DIFFERENT_AXES = 3
CLIP_KEY = "style_brief:clip:{id}"
NEAR_RGB = 48.0  # цвета ближе (евклид RGB) — один цвет
HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")
COLOR_KEYS = {"color", "fill", "bg", "background", "stroke", "activecolor", "activebg", "accent", "dimcolor",
              "plate", "highlight", "text", "colors", "palette", "glow", "gradient", "shadow", "outline", "ink", "paper"}
MAX_COLORS = 8


class BriefError(ValueError):
    pass


# --------------------------------------------------------------------------- #
# Оси клипа
# --------------------------------------------------------------------------- #


def _hex(value: Any) -> str | None:
    if not isinstance(value, str) or not HEX_RE.match(value.strip()):
        return None
    v = value.strip().lower()
    if len(v) == 4:
        v = "#" + "".join(ch * 2 for ch in v[1:])
    return v


def _colors_in(value: Any, key: str = "", out: list | None = None) -> list[str]:
    out = [] if out is None else out
    if isinstance(value, dict):
        for k, v in value.items():
            _colors_in(v, str(k).lower(), out)
    elif isinstance(value, list):
        for v in value:
            _colors_in(v, key, out)
    elif key in COLOR_KEYS or key.endswith("color"):
        c = _hex(value)
        if c:
            out.append(c)
    return out


def _top(colors: list[str]) -> list[str]:
    counts: dict[str, int] = {}
    for c in colors:
        counts[c] = counts.get(c, 0) + 1
    return [c for c, _n in sorted(counts.items(), key=lambda kv: -kv[1])][:MAX_COLORS]


def _band(y: Any) -> str | None:
    try:
        v = float(y)
    except (TypeError, ValueError):
        return None
    return "top" if v < 0.34 else ("bottom" if v > 0.66 else "middle")


def clip_axes(render: dict | None) -> dict:
    """Оси клипа по его ``render_settings``: ``{palette [hex], typography [шрифты], layout [токены], motion [токены]}``."""
    render = render if isinstance(render, dict) else {}
    layers = [l for l in render.get("layers") or [] if isinstance(l, dict)]
    colors: list[str] = []
    fonts: list[str] = []
    layout: set[str] = set()
    motion: set[str] = set()
    for layer in layers:
        props = layer.get("props") if isinstance(layer.get("props"), dict) else {}
        colors += _colors_in(props)
        if isinstance(layer.get("shadow"), dict):
            colors += _colors_in({"shadow": layer["shadow"].get("color")})
        for key in ("font", "fontFamily", "family"):
            if isinstance(props.get(key), str) and props[key].strip():
                fonts.append(props[key].strip())
        kind = str(layer.get("type") or "")
        if kind == "captions":
            layout.add(f"captions:{props.get('style') or 'default'}")
            band = _band(layer.get("y"))
            if band:
                layout.add(f"captions@{band}")
        elif kind in ("text", "shape", "image", "video", "figure", "page", "social", "scene"):
            band = _band(layer.get("y"))
            if band and kind == "text":
                layout.add(f"text@{band}")
            if kind in ("image", "video", "scene", "page") and float(props.get("w") or 0) >= 0.9:
                layout.add(f"{kind}:full")
        elif kind == "fx":
            motion.add(f"fx:{props.get('kind') or 'fx'}")
        for side in ("in", "out"):
            if isinstance(layer.get(side), dict) and layer[side].get("type") not in (None, "none"):
                motion.add(f"{side}:{layer[side]['type']}")
        loops = layer.get("loop") if isinstance(layer.get("loop"), list) else [layer.get("loop")]
        for loop in loops:  # loop — объект или список циклов
            if isinstance(loop, dict) and loop.get("type") not in (None, "none"):
                motion.add(f"loop:{loop['type']}")
        if layer.get("keys"):
            motion.add("keys")
    transition = render.get("transition") if isinstance(render.get("transition"), dict) else {}
    if transition.get("type") not in (None, "", "none", "cut"):
        motion.add(f"transition:{transition['type']}")
    camera = render.get("camera") if isinstance(render.get("camera"), list) else []
    if camera:
        motion.add("camera:moves" if len(camera) > 2 else "camera:push")
    backdrop = render.get("backdrop") if isinstance(render.get("backdrop"), dict) else {}
    if backdrop.get("kind"):
        layout.add(f"backdrop:{backdrop['kind']}")
        colors += _colors_in({"colors": backdrop.get("colors")})
    mode = (render.get("layout") or {}).get("mode") if isinstance(render.get("layout"), dict) else None
    layout.add(f"mode:{mode or 'full'}")
    style = render.get("style") if isinstance(render.get("style"), dict) else {}
    if style.get("id"):
        layout.add(f"style:{style['id']}")
    return {"palette": _top(colors), "typography": sorted({f.lower() for f in fonts}),
            "layout": sorted(layout), "motion": sorted(motion)}


def _rgb(hex_color: str) -> tuple[int, int, int]:
    v = _hex(hex_color) or "#000000"
    return int(v[1:3], 16), int(v[3:5], 16), int(v[5:7], 16)


def _near(a: str, b: str) -> bool:
    ra, rb = _rgb(a), _rgb(b)
    return sum((x - y) ** 2 for x, y in zip(ra, rb)) ** 0.5 <= NEAR_RGB


def _tokens(value: Any) -> set[str]:
    if isinstance(value, str):
        return {w for w in re.split(r"[\s,;]+", value.lower()) if w}
    if isinstance(value, (list, tuple, set)):
        return {str(v).strip().lower() for v in value if str(v).strip()}
    if isinstance(value, dict):
        return {f"{k}:{v}".lower() for k, v in value.items() if v not in (None, "", [])}
    return set()


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if (a | b) else 1.0


def axis_diff(prev: dict, cand: dict) -> dict:
    """Чем кандидат отличается от прошлого клипа: ``{axis: {differs, why}}`` + ``different`` (сколько осей)."""
    out: dict[str, Any] = {}
    pal_prev = [c for c in prev.get("palette") or [] if _hex(c)]
    pal_new = [c for c in cand.get("palette") or [] if _hex(c)]
    if not pal_prev or not pal_new:
        out["palette"] = {"differs": True, "why": "в прошлом клипе цветов нет" if not pal_prev else "у кандидата нет цветов"}
    else:
        shared = [c for c in pal_new if any(_near(c, p) for p in pal_prev)]
        share = len(shared) / min(len(pal_new), len(pal_prev))
        out["palette"] = {"differs": share < 0.5, "why": f"общих близких цветов {len(shared)} из {len(pal_new)}"
                          + (f" ({', '.join(shared[:4])})" if shared else "")}
    fonts_prev, fonts_new = _tokens(prev.get("typography")), _tokens(cand.get("typography"))
    common = fonts_prev & fonts_new
    out["typography"] = {"differs": not common, "why": ("шрифты те же: " + ", ".join(sorted(common))) if common
                         else ("в прошлом клипе шрифтов нет" if not fonts_prev else "шрифты другие")}
    for axis in ("layout", "motion"):
        a, b = _tokens(prev.get(axis)), _tokens(cand.get(axis))
        if not a:
            out[axis] = {"differs": True, "why": f"в прошлом клипе {AXIS_LABELS[axis]} не задана"}
            continue
        j = _jaccard(a, b)
        same = sorted(a & b)
        out[axis] = {"differs": j < 0.5, "why": f"совпадает {round(j * 100)}%" + (f": {', '.join(same[:4])}" if same else "")}
    out["different"] = sum(1 for axis in AXES if out[axis]["differs"])
    out["ok"] = out["different"] >= MIN_DIFFERENT_AXES
    return out


# --------------------------------------------------------------------------- #
# Прошлый клип проекта
# --------------------------------------------------------------------------- #


def previous_clip(store: Any, project_id: int, exclude: int | None = None) -> dict | None:
    """Прошлый клип проекта: последний по id (до ``exclude``, если он задан) с непустым монтажом."""
    from app.projects_core import project_plan_ids

    ids = [i for i in project_plan_ids(store, int(project_id)) if i != exclude]
    if exclude:
        ids = [i for i in ids if i < int(exclude)] or ids
    for plan_id in sorted(ids, reverse=True)[:20]:
        try:
            plan = store.get_clip_plan(int(plan_id), include_segments=False)
        except KeyError:
            continue
        render = plan.get("render_settings") or {}
        if render.get("layers") or render.get("style") or render.get("transition"):
            return {"clip_id": int(plan_id), "title": plan.get("title") or "", "axes": clip_axes(render)}
    return None


# --------------------------------------------------------------------------- #
# Кандидаты
# --------------------------------------------------------------------------- #


def _color(hex_color: str, source: str, origin: str) -> dict:
    return {"hex": _hex(hex_color), "source": source, "from": origin}


def _card_candidate(card: dict) -> dict:
    body, spec = card["card"], card["apply"]
    caps = spec.get("captions") or {}
    fonts = [*(((body.get("materials") or {}).get("fonts")) or []), caps.get("font")]
    motion = {f"transition:{(spec.get('transition') or {}).get('type')}"}
    motion |= {f"in:{v}" for v in (spec.get("entrances") or {}).values() if v}
    if spec.get("fx"):
        motion.add(f"fx:{spec['fx'].get('kind')}")
    layout = {"mode:full", f"captions:{caps.get('style') or 'default'}", f"style:{card['id']}"}
    if (spec.get("backdrop") or {}).get("kind"):
        layout.add(f"backdrop:{spec['backdrop']['kind']}")
    origin = f"карточка стиля «{card['short']}»"
    return {"name": card["name"], "style": card["id"], "kind": "card",
            "palette": [_color(c, "reference", origin) for c in (body.get("materials") or {}).get("palette") or []
                        if _hex(c)],
            "typography": sorted({f for f in fonts if f}), "layout": sorted(layout), "motion": sorted(motion),
            "why": body.get("essence") or ""}


def _reference_candidates(store: Any, project_id: int, base: dict) -> list[dict]:
    from app.references import list_references

    out = []
    try:
        refs = list_references(store, int(project_id))
    except Exception:  # noqa: BLE001 - нет таблицы/референсов — без них
        return []
    for ref in refs[:12]:
        palette = [p.get("hex") for p in ((ref.get("analysis") or {}).get("palette") or []) if isinstance(p, dict)]
        palette = [c for c in palette if _hex(c)][:5]
        if len(palette) < 2:
            continue
        origin = f"референс #{ref['id']} «{(ref.get('title') or '')[:40]}»"
        out.append({**base, "kind": "reference", "name": f"Палитра референса #{ref['id']}", "palette": [_color(c, "reference", origin)
                                                                                 for c in palette]})
        if len(out) >= 2:
            break
    return out


def _brand_candidate(store: Any, brand_id: int, base: dict) -> dict:
    brand = store.get_brand(int(brand_id))
    colors = brand.get("colors") or {}
    origin = f"бренд «{brand.get('name')}»"
    palette = [_color(colors[k], "brand", origin) for k in ("accent", "text", "plate", "highlight") if _hex(colors.get(k))]
    font = brand.get("font") or (brand.get("caption_style") or {}).get("font")
    return {**base, "kind": "brand", "name": f"Цвета бренда «{brand.get('name')}»", "palette": palette,
            "typography": [font] if font else base.get("typography") or []}


def asset_palette(path: str, k: int = 5) -> list[str]:
    """Главные цвета картинки (Pillow, квантование) — для цветов с источником «файл»."""
    from PIL import Image

    with Image.open(path) as img:
        small = img.convert("RGB")
        small.thumbnail((160, 160))
        quant = small.quantize(colors=k)
        pal = quant.getpalette() or []
        counts = sorted(quant.getcolors() or [], reverse=True)
    out = []
    for _n, idx in counts[:k]:
        r, g, b = pal[idx * 3: idx * 3 + 3]
        out.append(f"#{r:02x}{g:02x}{b:02x}")
    return out


def _asset_candidate(store: Any, asset_id: int, base: dict) -> dict:
    asset = store.get_montage_asset(int(asset_id))
    if asset.get("kind") != "image":
        raise BriefError(f"файл #{asset_id} — не картинка, палитру не взять")
    origin = f"файл #{asset_id} «{(asset.get('label') or '')[:40]}»"
    return {**base, "kind": "asset", "name": f"Палитра файла #{asset_id}",
            "palette": [_color(c, "asset", origin) for c in asset_palette(asset["file_path"])]}


def clean_candidate(raw: Any, n: int) -> tuple[dict, list[str]]:
    """Кандидат агента → вид брифа; проблемы — цвет без источника или источник не из трёх."""
    raw = raw if isinstance(raw, dict) else {}
    problems: list[str] = []
    palette = []
    for item in raw.get("palette") or []:
        if isinstance(item, str):
            item = {"hex": item}
        if not isinstance(item, dict):
            continue
        c = _hex(item.get("hex") or item.get("color"))
        if not c:
            problems.append(f"кандидат {n}: «{item.get('hex')}» — не цвет #rrggbb")
            continue
        source = str(item.get("source") or "").strip().lower()
        origin = " ".join(str(item.get("from") or "").split())[:120]
        if source not in SOURCES:
            problems.append(f"кандидат {n}: у цвета {c} нет источника (reference / asset / brand)")
        elif not origin:
            problems.append(f"кандидат {n}: у цвета {c} не сказано, откуда он (from: какой референс, файл или бренд)")
        palette.append({"hex": c, "source": source if source in SOURCES else None, "from": origin})
    if not palette:
        problems.append(f"кандидат {n}: нет палитры")

    def listed(key: str) -> list[str]:
        value = raw.get(key)
        return sorted(_tokens(value)) if value is not None else []

    style = str(raw.get("style") or "").strip() or None
    return ({"name": " ".join(str(raw.get("name") or f"Кандидат {n}").split())[:80], "style": style,
             "palette": palette, "typography": sorted(str(f).strip() for f in raw.get("typography") or raw.get("fonts")
                                                       or [] if str(f).strip()),
             "layout": listed("layout"), "motion": listed("motion"),
             "why": " ".join(str(raw.get("why") or "").split())[:300]}, problems)


def _axes_of(cand: dict) -> dict:
    return {"palette": [c["hex"] for c in cand.get("palette") or [] if c.get("hex")],
            "typography": [f.lower() for f in cand.get("typography") or []],
            "layout": cand.get("layout") or [], "motion": cand.get("motion") or []}


def _auto_candidates(store: Any, project_id: int | None, brand_id: Any, asset_id: Any,
                     prev_axes: dict | None) -> list[dict]:
    """Карточки оформления как есть + свои палитры (бренд, файл, референсы) на виде самой непохожей карточки."""
    from app.style_cards import styles

    cards = [_card_candidate(c) for c in styles()]
    ranked = sorted(cards, key=lambda c: -axis_diff(prev_axes or {}, _axes_of(c))["different"])
    base = dict(ranked[0]) if ranked else {"typography": [], "layout": [], "motion": [], "style": None}
    base.pop("why", None)
    extra: list[dict] = []
    if brand_id:
        extra.append(_brand_candidate(store, int(brand_id), base))
    if asset_id:
        extra.append(_asset_candidate(store, int(asset_id), base))
    if project_id:
        extra += _reference_candidates(store, int(project_id), base)
    return extra + cards


def _pick(cands: list[dict], prev_axes: dict | None, count: int = 3) -> list[dict]:
    """Три кандидата: сначала свои (бренд/файл/референс), дальше — самые непохожие на прошлый клип и друг на друга."""
    scored = []
    for n, cand in enumerate(cands):
        diff = axis_diff(prev_axes or {}, _axes_of(cand))
        scored.append((n, cand, diff))
    chosen: list[tuple[int, dict, dict]] = []
    for item in scored:  # свои палитры (бренд, файл, референс) — первыми, если отличаются от прошлого
        if item[1].get("kind") != "card" and item[2]["ok"] and len(chosen) < count:
            chosen.append(item)
    taken = {n for n, _c, _d in chosen}
    rest = sorted((s for s in scored if s[0] not in taken and s[1].get("kind") == "card"),
                  key=lambda s: (-s[2]["different"], s[0]))
    used_styles = {c.get("style") for _n, c, _d in chosen if c.get("kind") == "card"}
    for item in rest:
        if len(chosen) >= count:
            break
        if item[1].get("style") in used_styles:
            continue
        chosen.append(item)
        used_styles.add(item[1].get("style"))
    return [{**cand, "diff": diff} for _n, cand, diff in chosen]


# --------------------------------------------------------------------------- #
# Бриф
# --------------------------------------------------------------------------- #


def _project_of(store: Any, project_id: Any, clip_id: Any) -> int | None:
    if project_id:
        return int(project_id)
    if clip_id:
        from app.projects_core import project_of_plan

        return project_of_plan(store, int(clip_id))
    return None


def build_brief(store: Any, *, project_id: Any = None, clip_id: Any = None, candidates: Any = None,
                brand_id: Any = None, asset_id: Any = None) -> dict:
    """Бриф: прошлый клип проекта и его оси, три кандидата с источниками цветов и сверкой «≥ 3 из 4 осей»."""
    pid = _project_of(store, project_id, clip_id)
    if pid is None and not candidates:
        raise BriefError("нужен project_id или clip_id (клип в проекте)")
    prev = previous_clip(store, pid, int(clip_id) if clip_id else None) if pid else None
    problems: list[str] = []
    if isinstance(candidates, list) and candidates:
        cands = []
        for n, raw in enumerate(candidates[:3], 1):
            cand, bad = clean_candidate(raw, n)
            problems += bad
            cands.append({**cand, "diff": axis_diff((prev or {}).get("axes") or {}, _axes_of(cand))})
        if len(cands) < 3:
            problems.append(f"кандидатов {len(cands)} — нужно три разных вида")
        origin = "agent"
    else:
        prev_axes = (prev or {}).get("axes")
        cands = _pick(_auto_candidates(store, pid, brand_id, asset_id, prev_axes), prev_axes)
        origin = "service"
    for n, cand in enumerate(cands, 1):
        cand["n"] = n
        cand["sources_ok"] = all(c.get("source") in SOURCES and c.get("from") for c in cand["palette"])
        cand["ok"] = bool(cand["diff"]["ok"] and cand["sources_ok"])
    good = [c for c in cands if c["ok"]]
    rule = f"новый клип отличается от прошлого клипа проекта хотя бы по {MIN_DIFFERENT_AXES} из 4 осей"
    out = {"ok": bool(good) and not problems, "project_id": pid, "previous": prev, "candidates": cands,
           "rule": rule, "axes": AXIS_LABELS, "sources": SOURCE_LABELS, "origin": origin, "problems": problems,
           "recommended": good[0]["n"] if good else None}
    if not prev:
        out["note"] = "прошлого клипа в проекте нет — сравнивать не с чем, все оси считаются новыми"
    out["next"] = (f"выбери кандидата: style_brief(clip_id, choose: {out['recommended'] or 1}"
                   + (", candidates как в этом вызове" if origin == "agent" else "") + ") — бриф запишется к клипу"
                   if clip_id else "создай клип и запиши выбор: style_brief(clip_id, choose: N)")
    return out


def choose(store: Any, clip_id: int, brief: dict, pick: Any) -> dict:
    """Записать выбранного кандидата к клипу. Кандидат без источников цветов или похожий на прошлый — отказ."""
    cands = brief.get("candidates") or []
    cand = None
    if isinstance(pick, int) or (isinstance(pick, str) and pick.isdigit()):
        cand = next((c for c in cands if c.get("n") == int(pick)), None)
    elif isinstance(pick, str):
        cand = next((c for c in cands if c.get("name", "").lower() == pick.strip().lower()
                     or str(c.get("style") or "") == pick.strip()), None)
    if cand is None:
        raise BriefError(f"кандидата «{pick}» нет: choose — номер 1–{len(cands)} или имя")
    if not cand["sources_ok"]:
        raise BriefError(f"у кандидата {cand['n']} не у всех цветов указан источник — сначала поправь палитру")
    if not cand["diff"]["ok"]:
        same = [AXIS_LABELS[a] for a in AXES if not cand["diff"][a]["differs"]]
        raise BriefError(f"кандидат {cand['n']} повторяет прошлый клип: {', '.join(same)} — нужно отличие по "
                         f"{MIN_DIFFERENT_AXES} из 4 осей")
    store.get_clip_plan(int(clip_id), include_segments=False)  # нет клипа — KeyError
    saved = {"chosen": {k: cand.get(k) for k in ("n", "name", "style", "palette", "typography", "layout", "motion",
                                                  "why")},
             "diff": cand["diff"], "previous_clip_id": (brief.get("previous") or {}).get("clip_id"),
             "project_id": brief.get("project_id"), "origin": brief.get("origin"),
             "at": time.strftime("%Y-%m-%d %H:%M:%S")}
    store.set_app_setting(CLIP_KEY.format(id=int(clip_id)), saved)
    return saved


def get_brief(store: Any, clip_id: int) -> dict | None:
    """Выбранный бриф клипа (для следующих шагов) или None."""
    try:
        value = store.get_app_setting_value(CLIP_KEY.format(id=int(clip_id)))
    except Exception:  # noqa: BLE001 - нет настройки — нет брифа
        return None
    if isinstance(value, str) and value.strip().startswith("{"):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return value if isinstance(value, dict) and value.get("chosen") else None


def brief_block(store: Any, clip_id: int) -> str:
    """Выбранный бриф — строками в контекст ИИ-монтажёра. Нет — пусто."""
    saved = get_brief(store, clip_id)
    if not saved:
        return ""
    c = saved["chosen"]
    colors = ", ".join(f"{p['hex']} ({SOURCE_LABELS.get(p.get('source'), p.get('source'))}: {p.get('from')})"
                       for p in c.get("palette") or [])
    lines = [f"БРИФ СТИЛЯ КЛИПА — «{c.get('name')}» (style_brief): держись его, он отличается от прошлого клипа "
             f"проекта #{saved.get('previous_clip_id') or '—'} по {saved['diff']['different']} из 4 осей.",
             f"Палитра: {colors}"]
    if c.get("typography"):
        lines.append("Шрифты: " + ", ".join(c["typography"]))
    if c.get("layout"):
        lines.append("Раскладка: " + ", ".join(c["layout"]))
    if c.get("motion"):
        lines.append("Движение: " + ", ".join(c["motion"]))
    if c.get("style"):
        lines.append(f"Оформление одним вызовом: apply_style(style=\"{c['style']}\"), потом цвета брифа.")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Инструмент агента
# --------------------------------------------------------------------------- #


def tools() -> list:
    from app.tool_core import Tool, ToolError, _obj

    def h_brief(ctx: Any, args: dict) -> dict:
        clip_id = args.get("clip_id") or getattr(ctx, "clip_plan_id", None)
        try:
            brief = build_brief(ctx.store, project_id=args.get("project_id"), clip_id=clip_id,
                                candidates=args.get("candidates"), brand_id=args.get("brand_id"),
                                asset_id=args.get("asset_id"))
            if args.get("choose") not in (None, ""):
                if not clip_id:
                    raise BriefError("choose пишет бриф к клипу — нужен clip_id")
                brief["saved"] = choose(ctx.store, int(clip_id), brief, args["choose"])
                brief["next"] = "бриф записан к клипу: монтаж по нему (ИИ-монтажёр видит его в контексте)"
        except BriefError as exc:
            raise ToolError(str(exc)) from exc
        except KeyError as exc:
            raise ToolError(str(exc).strip("'\"")) from exc
        return brief

    color = _obj({"hex": {"type": "string"}, "source": {"type": "string", "enum": list(SOURCES)},
                  "from": {"type": "string", "description": "какой референс, файл или бренд"}}, ["hex", "source", "from"])
    cand = _obj({"name": {"type": "string"}, "style": {"type": "string", "description": "id из list_styles (если есть)"},
                 "palette": {"type": "array", "items": color},
                 "typography": {"type": "array", "items": {"type": "string"}},
                 "layout": {"type": "array", "items": {"type": "string"},
                            "description": "токены: mode:full|split|meme, text@top|middle|bottom, captions:<вид>, "
                                           "backdrop:<вид>"},
                 "motion": {"type": "array", "items": {"type": "string"},
                            "description": "токены: transition:<вид>, in:<вход>, loop:<вид>, camera:push|moves, fx:<вид>"},
                 "why": {"type": "string"}}, ["name", "palette"])
    return [
        Tool(
            "style_brief", "Делаю бриф стиля",
            "Бриф стиля ПЕРЕД новым клипом проекта: читает прошлый клип проекта (палитра, шрифты, раскладка, движение) и "
            "даёт 3 кандидата вида; у каждого цвета — источник (reference — референс или карточка стиля, asset — файл, "
            "brand — бренд) и сверка: новый клип отличается от прошлого хотя бы по 3 из 4 осей. Без candidates "
            "кандидатов соберёт сервис (карточки оформления, референсы проекта, brand_id, asset_id — палитра картинки); "
            "свои — candidates [{name, style, palette [{hex, source, from}], typography, layout, motion}]. choose N — "
            "записать выбранный бриф к клипу (clip_id), дальше его видит монтажёр. / Style brief: 3 looks with colour "
            "sources and a 3-of-4-axes diff vs the project's previous clip; choose stores it on the clip.",
            _obj({"project_id": {"type": "integer", "description": "проект-серия, из которого брать прошлый клип (по умолчанию проект клипа)"}, "clip_id": {"type": "integer"},
                  "candidates": {"type": "array", "items": cand}, "brand_id": {"type": "integer"},
                  "asset_id": {"type": "integer", "description": "картинка из «Файлов для монтажа» — палитра с источником asset"},
                  "choose": {"type": "integer", "description": "номер кандидата 1–3: записать к клипу"}}),
            h_brief, scope="global",
            label=lambda a: "Записываю бриф стиля" if a.get("choose") else "Делаю бриф стиля",
        ),
    ]


__all__ = ["AXES", "BriefError", "axis_diff", "brief_block", "build_brief", "choose", "clip_axes", "get_brief",
           "previous_clip", "tools"]
