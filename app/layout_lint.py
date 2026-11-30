"""Проверка раскладки графики до рендера (идея manimgx ``inspect``): ✗ брак · ! предупреждение · ✓ в норме.

Без медиа, по слоям клипа, за доли секунды. Что ищем — в моменты, когда слои уже вошли и ещё не уходят
(вход/уход нарочно двигают слой и через край, и через соседа):

* ``overlap`` — текст и графика (титр, счётчик, плашка, формула/график/схема ``figure``, ``chart``, плоский ``ui``,
  карточка соцсети, схема сделки…) налезают друг на друга одновременно: два текста ≥ 8 % меньшего — ✗, текст на
  графике ≥ 20 % — !, графика на графике ≥ 30 % — !;
* ``frame`` — слой вылез за кадр: больше четверти рамки снаружи — ✗, край за кадром на ≥ 1 % — !
  (слой, который ключами нарочно уезжает за край, — бегущая строка, свайп — не трогаем);
* ``safe`` — графика (не текст: текст под кнопками площадок ловит ``ui_zones``) заходит в зону интерфейса
  площадок формата (9:16 — верхние 10 %, нижние 20 %) — !;
* ``small`` — текст мельче ~40 px в опорном кадре 1080 по короткой стороне (на телефоне не прочитать): < 28 px — ✗,
  < 40 px — !; у формулы — кегль после ужатия по ширине, у схемы — подписи блоков и стрелок, у графика — подписи
  осей (≈30 px × scale).

Размеры — оценки без шрифтов (``app/aspect.layer_size``, ``app/promo_lint.text_size``), как у остальных проверок слоёв.
Вход: ``layout_items`` (сырой список с ``status``/``mark``) — для lint_clip (``app/quality_lint.py``, проверка
``layout``), коротко строками — ``layout_warnings`` (ответы add_layers / update_layer).
"""

from __future__ import annotations

import math
from typing import Any

FAIL, WARN, OK = "fail", "warn", "ok"
MARK = {FAIL: "✗", WARN: "!", OK: "✓"}

TEXT_TYPES = ("text", "counter", "callout")
GRAPHIC_TYPES = ("figure", "chart", "ui", "social", "flow_diagram", "bubbles", "carousel", "waveform", "progress",
                 "logo_reveal", "nameplate")
LAYOUT_TYPES = TEXT_TYPES + GRAPHIC_TYPES

TEXT_OVERLAP = 0.08
MIXED_OVERLAP = 0.20
GRAPHIC_OVERLAP = 0.30
FRAME_FAIL_SHARE = 0.25
FRAME_WARN_SHARE = 0.01
MIN_SETTLED_SEC = 0.15
MIN_FONT_WARN = 40.0
MIN_FONT_FAIL = 28.0
CHART_LABEL_PX = 30.0
MIN_CHART_LABEL = 26.0
MIN_OPACITY = 0.2
MAX_ITEMS = 24


def _num(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return default
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def _props(layer: dict) -> dict:
    return layer.get("props") if isinstance(layer.get("props"), dict) else {}


def _lid(layer: dict) -> str:
    return str(layer.get("id") or layer.get("type") or "?")


def _what(layer: dict) -> str:
    props = _props(layer)
    kind = layer.get("type")
    if kind == "figure":
        return {"formula": "формула", "chart": "график", "diagram": "схема"}.get(str(props.get("kind") or "formula"), "формула")
    return {"text": "титр", "counter": "счётчик", "callout": "плашка", "chart": "график", "ui": "карточка",
            "social": "карточка соцсети", "flow_diagram": "схема", "bubbles": "пузыри", "carousel": "карусель",
            "waveform": "волна", "progress": "полоса", "logo_reveal": "логотип", "nameplate": "плашка канала"}.get(
        str(kind), str(kind))


def _counter_text(props: dict) -> str:
    to = _num(props.get("to"), 100)
    decimals = int(_num(props.get("decimals"), 0))
    return f"{props.get('prefix') or ''}{to:,.{decimals}f}{props.get('suffix') or ''}"


def _size(layer: dict) -> tuple[float, float] | None:
    """Ширина и высота слоя в опорных px до scale (оценка)."""
    from app.aspect import layer_size
    from app.promo_lint import text_size

    kind = layer.get("type")
    props = _props(layer)
    if kind == "text":
        return text_size(layer)
    if kind == "counter":
        return text_size({"props": {**props, "text": _counter_text(props)}})
    if kind == "carousel":
        return _num(props.get("cardW"), 600.0), _num(props.get("cardH"), 780.0)
    return layer_size(layer)


def _anim_len(anim: Any) -> float:
    if not isinstance(anim, dict) or anim.get("type") in (None, "none"):
        return 0.0
    return max(0.0, _num(anim.get("duration"), 0.3))


def settled_window(layer: dict) -> tuple[float, float]:
    """Когда слой стоит: после входа и до ухода (секунды клипа)."""
    start, end = _num(layer.get("start")), _num(layer.get("end"))
    half = max(0.0, (end - start) / 2)
    a = start + min(half, _anim_len(layer.get("in")))
    b = end - min(half, _anim_len(layer.get("out")))
    return (a, b) if b > a else (start + half, start + half)


def _samples(layer: dict, lo: float, hi: float) -> list[float]:
    """Моменты проверки: края и середина окна плюс ключи x/y/scale внутри."""
    if hi - lo < 1e-6:
        return [lo]
    out = {round(lo + 0.02, 3), round((lo + hi) / 2, 3), round(hi - 0.02, 3)}
    keys = layer.get("keys") if isinstance(layer.get("keys"), dict) else {}
    start = _num(layer.get("start"))
    for prop in ("x", "y", "scale"):
        for point in keys.get(prop) or []:
            t = start + _num(point.get("t") if isinstance(point, dict) else None, -1)
            if lo < t < hi:
                out.add(round(t, 3))
    return sorted(out)


def _rect(layer: dict, t: float, ref: tuple[float, float], camera: Any = None) -> tuple[float, float, float, float] | None:
    """Прямоугольник слоя в опорном кадре (px) в момент ``t``; None — не виден или без места."""
    from app.promo_lint import _through_camera, layer_state

    size = _size(layer)
    if not size:
        return None
    st = layer_state(layer, t)
    if st["opacity"] < MIN_OPACITY or st["scale"] <= 0:
        return None
    w, h = size[0] * st["scale"], size[1] * st["scale"]
    cx, cy = st["x"] * ref[0], st["y"] * ref[1]
    rect = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
    if layer.get("followCamera") and camera:
        rect = _through_camera(rect, camera, t)
    return rect


def _area(r: tuple) -> float:
    return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])


def _inter(a: tuple, b: tuple) -> float:
    return _area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


def _travels_off(layer: dict) -> bool:
    """Ключи нарочно уводят слой за край (бегущая строка, свайп, въезд)."""
    keys = layer.get("keys") if isinstance(layer.get("keys"), dict) else {}
    for prop in ("x", "y"):
        for point in keys.get(prop) or []:
            v = _num(point.get("v") if isinstance(point, dict) else None, 0.5)
            if v < -0.02 or v > 1.02:
                return True
    return False


def _fullscreen(layer: dict) -> bool:
    props = _props(layer)
    return layer.get("type") == "ui" and props.get("component") == "hook" and props.get("variant") == "fill"


def font_px(layer: dict) -> tuple[float, str] | None:
    """Самый мелкий значимый кегль слоя в опорных px с учётом scale и что это; None — не меряем."""
    from app.promo_lint import key_value

    props = _props(layer)
    kind = layer.get("type")
    keys = layer.get("keys") if isinstance(layer.get("keys"), dict) else {}
    lo, hi = settled_window(layer)
    scale = key_value(keys.get("scale"), (lo + hi) / 2 - _num(layer.get("start")), _num(layer.get("scale"), 1.0))
    scale = max(0.0, scale)
    if kind in ("text", "counter"):
        return _num(props.get("size"), 96.0) * scale, "кегль"
    if kind == "social":
        return 44.0 * scale, "текст карточки"
    if kind == "chart":
        return CHART_LABEL_PX * scale, "подписи графика"
    if kind == "figure":
        fk = str(props.get("kind") or "formula")
        if fk == "formula":
            from app.motion_schema_figure import formula_font_px

            return formula_font_px(props) * scale, "кегль формулы (после ужатия по ширине)"
        if fk == "diagram":
            size = _num(props.get("size"), 40.0)
            labeled = any(isinstance(e, dict) and e.get("label") for e in props.get("edges") or [])
            return (size * 0.62 if labeled else size) * scale, ("подписи стрелок" if labeled else "подписи блоков")
        return CHART_LABEL_PX * scale, "подписи графика"
    return None


def _item(check: str, status: str, layer: dict, text: str, fix: str = "", t: float | None = None,
          until: float | None = None, other: dict | None = None) -> dict:
    out: dict[str, Any] = {"check": check, "status": status, "mark": MARK[status], "layer": _lid(layer), "text": text}
    if fix:
        out["fix"] = fix
    if t is not None:
        out["t"] = round(t, 2)
    if until is not None:
        out["until"] = round(until, 2)
    if other is not None:
        out["other"] = _lid(other)
    return out


def layout_items(layers: list[dict], fmt: Any = None, only_ids: set[str] | None = None, camera: Any = None,
                 duration: float | None = None) -> list[dict]:
    """Все находки раскладки: [{check overlap|frame|safe|small, status fail|warn, mark, layer, other?, t, text, fix}]."""
    from app.formats import ref_size, settings_format
    from app.safe_zones import safe_zone

    fmt = settings_format(fmt)
    ref = tuple(float(v) for v in ref_size(fmt))
    zone = safe_zone(fmt)
    shown = [l for l in layers or [] if isinstance(l, dict) and l.get("type") in LAYOUT_TYPES and not l.get("hidden")
             and not l.get("behind") and not _fullscreen(l)]
    if duration:
        shown = [l for l in shown if _num(l.get("start")) < duration]
    mine = (lambda l: True) if only_ids is None else (lambda l: _lid(l) in only_ids)
    items: list[dict] = []

    # ---- наложения
    for i, a in enumerate(shown):
        for b in shown[i + 1:]:
            if not (mine(a) or mine(b)):
                continue
            wa, wb = settled_window(a), settled_window(b)
            lo, hi = max(wa[0], wb[0]), min(wa[1], wb[1])
            if hi - lo < MIN_SETTLED_SEC:
                continue
            ta, tb = a.get("type") in TEXT_TYPES, b.get("type") in TEXT_TYPES
            limit = TEXT_OVERLAP if ta and tb else MIXED_OVERLAP if ta or tb else GRAPHIC_OVERLAP
            worst, when = 0.0, lo
            for t in sorted(set(_samples(a, lo, hi)) | set(_samples(b, lo, hi))):
                ra, rb = _rect(a, t, ref, camera), _rect(b, t, ref, camera)
                if not ra or not rb:
                    continue
                share = _inter(ra, rb) / max(1.0, min(_area(ra), _area(rb)))
                if share > worst:
                    worst, when = share, t
            if worst < limit:
                continue
            status = FAIL if ta and tb else WARN
            first, second = (a, b) if mine(a) or only_ids is None else (b, a)
            items.append(_item(
                "overlap", status, first,
                f"{_what(first)} {_lid(first)} налезает на {_what(second)} {_lid(second)} — перекрыто {worst:.0%} "
                f"меньшего ({lo:.1f}–{hi:.1f} с)",
                "разведи по высоте (y) или по времени (start/end), уменьши scale или сократи текст",
                t=when, until=hi, other=second))

    for layer in shown:
        if not mine(layer):
            continue
        lo, hi = settled_window(layer)
        times = _samples(layer, lo, hi)
        rects = [(t, r) for t in times if (r := _rect(layer, t, ref, camera))]

        # ---- за кадром
        if rects and not _travels_off(layer) and layer.get("type") != "nameplate":
            frame = (0.0, 0.0, ref[0], ref[1])
            t_out, r_out = max(rects, key=lambda tr: 1 - _inter(tr[1], frame) / max(1.0, _area(tr[1])))
            share = 1 - _inter(r_out, frame) / max(1.0, _area(r_out))
            edge = max(-r_out[0] / ref[0], -r_out[1] / ref[1], (r_out[2] - ref[0]) / ref[0], (r_out[3] - ref[1]) / ref[1])
            if share > FRAME_FAIL_SHARE:
                items.append(_item("frame", FAIL, layer, f"{_what(layer)} {_lid(layer)} за кадром на {share:.0%} рамки",
                                   "верни в кадр: x/y ближе к центру, меньше scale или w", t=t_out))
            elif edge > FRAME_WARN_SHARE:
                side = ["слева", "сверху", "справа", "снизу"][
                    [-r_out[0] / ref[0], -r_out[1] / ref[1], (r_out[2] - ref[0]) / ref[0], (r_out[3] - ref[1]) / ref[1]].index(edge)]
                items.append(_item("frame", WARN, layer,
                                   f"{_what(layer)} {_lid(layer)} обрезан краем кадра {side} (на {edge * 100:.0f}% кадра)",
                                   "сдвинь внутрь или уменьши scale", t=t_out))

        # ---- зоны интерфейса площадок (графика; текст — проверка ui_zones / add_layers)
        if rects and layer.get("type") in GRAPHIC_TYPES and layer.get("type") != "nameplate":
            for t, r in rects:
                y0, y1 = r[1] / ref[1], r[3] / ref[1]
                x0, x1 = r[0] / ref[0], r[2] / ref[0]
                where = None
                if y0 < zone["top"] - 0.005 and y1 > 0:
                    where = f"верх на {y0:.2f} — выше безопасной зоны {zone['top']:.2f} ({zone['top_reason']})"
                elif y1 > zone["bottom"] + 0.005 and y0 < 1:
                    where = f"низ на {y1:.2f} — ниже безопасной зоны {zone['bottom']:.2f} ({zone['bottom_reason']})"
                elif x0 < zone["left"] - 0.005 and x1 > 0:
                    where = f"левый край на {x0:.2f} — левее зоны {zone['left']:.2f}"
                elif x1 > zone["right"] + 0.005 and x0 < 1:
                    where = f"правый край на {x1:.2f} — правее зоны {zone['right']:.2f}"
                if where:
                    items.append(_item("safe", WARN, layer, f"{_what(layer)} {_lid(layer)}: {where}",
                                       f"держи графику в {zone['top']:.2f}–{zone['bottom']:.2f} по высоте "
                                       f"({fmt}, {zone['platforms']})", t=t))
                    break

        # ---- мелкий текст
        got = font_px(layer)
        if got:
            px, what = got
            # Кегль в px кадра с короткой стороной 1080 (опорный кадр любого формата — 1080 по короткой стороне).
            px *= 1080.0 / min(ref)
            if layer.get("type") == "chart" or (layer.get("type") == "figure" and _props(layer).get("kind") == "chart"):
                if px < MIN_CHART_LABEL:
                    items.append(_item("small", WARN, layer, f"{_what(layer)} {_lid(layer)}: {what} ≈{px:.0f} px — "
                                                             "на телефоне не прочитать", "scale ≥ 0.9 или крупнее рамка",
                                       t=lo))
            elif px < MIN_FONT_FAIL:
                items.append(_item("small", FAIL, layer, f"{_what(layer)} {_lid(layer)}: {what} {px:.0f} px — "
                                                         "на телефоне не прочитать", "≥ 40 px (scale или size больше)", t=lo))
            elif px < MIN_FONT_WARN:
                items.append(_item("small", WARN, layer, f"{_what(layer)} {_lid(layer)}: {what} {px:.0f} px — мелко для "
                                                         "телефона", "≥ 40 px (scale или size больше)", t=lo))
    order = {FAIL: 0, WARN: 1}
    items.sort(key=lambda it: (order.get(it["status"], 2), it.get("t", 0.0)))
    return items[:MAX_ITEMS]


def layout_line(item: dict) -> str:
    """«✗ раскладка · 3.20 с · title: …→ fix» — одна строка."""
    when = f" · {item['t']:.2f} с" if isinstance(item.get("t"), (int, float)) else ""
    fix = f" → {item['fix']}" if item.get("fix") else ""
    return f"{item['mark']} раскладка{when} · {item['text']}{fix}"


def layout_warnings(layers: list[dict], fmt: Any = None, only_ids: set[str] | None = None, camera: Any = None,
                    duration: float | None = None) -> list[str]:
    """Находки раскладки строками (для ответов инструментов слоёв)."""
    try:
        return [layout_line(it) for it in layout_items(layers, fmt, only_ids, camera, duration)]
    except Exception:  # noqa: BLE001 - проверка — подсказка, не должна ронять правку
        return []


def layout_findings(rs: dict, clock: Any, out: dict | None = None) -> list[dict]:
    """Находки для lint_clip (проверка ``layout``): ✗ — P1, ! — P2; в ``out['layout']`` — итог ✗/!/✓."""
    from app.formats import settings_layers_format
    from app.quality_lint_base import _finding

    layers = [l for l in rs.get("layers") or [] if isinstance(l, dict)]
    duration = getattr(clock, "clip_duration", None)
    items = layout_items(layers, settings_layers_format(rs), camera=rs.get("camera"), duration=duration)
    findings = []
    for it in items:
        findings.append(_finding(
            "layout", "warn" if it["status"] == FAIL else "info", f"{it['mark']} {it['text']}", it.get("fix", ""),
            t=it.get("t"), until=it.get("until"), layer=it.get("layer"), priority="P1" if it["status"] == FAIL else "P2",
            mark=it["mark"], kind=it["check"], other=it.get("other")))
    if out is not None:
        checked = sum(1 for l in layers if l.get("type") in LAYOUT_TYPES and not l.get("hidden"))
        fails = sum(1 for it in items if it["status"] == FAIL)
        warns = len(items) - fails
        out["layout"] = {"mark": MARK[FAIL] if fails else MARK[WARN] if warns else MARK[OK], "layers": checked,
                         "fail": fails, "warn": warns}
    return findings
