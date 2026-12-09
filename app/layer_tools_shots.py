"""Камера по планам (``frame_shots``) и «живой» дрейф ассетов (``idle_drift``).

Идеи — bang-motion (MIT, ``docs/NOTICE-motion.md``), код и модель свои. План — обычный ключ камеры с полем
``frameOn``: зум и центр по рамке слоя считает движок (``frontend/src/motion/shots.ts``), одинаково в превью и
рендере; здесь — только какие ключи записать и что проверить. Дрейф — цикл слоя ``loop: {type: "drift"}``
(``frontend/src/motion/animate.ts``), фазы от id слоя. Числа и правила — ``app/motion_rules.py`` (темы alive, shots).
Входит в реестр через ``app/layer_tools.py``.
"""

from __future__ import annotations

from app import motion
from app.motion_rules import ALIVE
from app.tool_core import (
    _camera_of, _clip_duration, _current_render, _layers_of, _num, _obj, _save_render, Tool, ToolContext, ToolError
)

# Плану нужен слой с рамкой: эти слои рамки на кадре не имеют или ведут себя сами.
NO_FRAME_TYPES = ("captions", "audio", "fx", "transition", "chat")
TEXT_SLACK = 0.05  # как TEXT_SLACK в shots.ts
# Дрейфуют ассеты; тексты и интерфейс после посадки стоят (правило «встал — замер»).
DRIFT_TYPES = ("image", "emoji", "shape", "video", "pngtuber", "particles", "scene", "logo_reveal")
MOVING_KEYS = ("x", "y", "scale", "rotation", "z", "rotX", "rotY")
DENSE_MIN_MOVING = int(ALIVE["drift"]["min_moving_dense"])


def _f(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _shot_key(raw: dict, by_id: dict, after_arrival: bool) -> dict:
    at = _num(raw.get("at", raw.get("t")))
    if at is None or at < 0:
        raise ToolError("у плана нужен at — секунда клипа, где начинается смена плана")
    target = raw.get("target", raw.get("frameOn", raw.get("layer_id")))
    if not target or str(target) not in by_id:
        raise ToolError(f"план на {at:g} с: target {target!r} — нет такого слоя", ["get_clip — id слоёв"])
    layer = by_id[str(target)]
    if layer.get("type") in NO_FRAME_TYPES:
        raise ToolError(f"план на {at:g} с: слой {target} ({layer.get('type')}) не имеет рамки на кадре — выбери "
                        "картинку, текст, фигуру")
    key: dict = {"t": round(at, 3), "frameOn": str(target)}
    for name in ("shot", "fill", "move", "push", "ease", "motionBlur"):
        if raw.get(name) is not None:
            key[name] = raw[name]
    if raw.get("texts") is not None:
        key["texts"] = raw["texts"]
    if raw.get("text_after_arrival", after_arrival):
        key["textAfterArrival"] = True
    return key


def _bound_texts(layers: list[dict], key: dict) -> list[str]:
    """Тексты, что войдут после прибытия камеры (как delayTextsAfterArrival в shots.ts)."""
    if not key.get("textAfterArrival"):
        return []
    t = float(key["t"])
    arrive = t + _f(key.get("move"), 0.75)
    if arrive <= t + 1e-6:
        return []
    if key.get("texts"):
        return [str(i) for i in key["texts"]]
    return [str(l["id"]) for l in layers if l.get("type") == "text"
            and t - TEXT_SLACK <= _f(l.get("start")) < arrive - 1e-6]


def h_frame_shots(ctx: ToolContext, args: dict) -> dict:
    shots = args.get("shots")
    if isinstance(shots, dict):
        shots = [shots]
    if not isinstance(shots, list) or not shots:
        raise ToolError("нужен непустой список shots [{at, target, shot|fill}]")
    render = _current_render(ctx)
    layers = _layers_of(render)
    by_id = {str(l.get("id")): l for l in layers}
    after = bool(args.get("text_after_arrival", False))
    keys = sorted((_shot_key(s if isinstance(s, dict) else {}, by_id, after) for s in shots), key=lambda k: k["t"])
    duration = _clip_duration(ctx)
    first = keys[0]["t"]
    last_end = keys[-1]["t"] + _f(keys[-1].get("move"), 0.75)
    old = _camera_of(render)
    if args.get("clear"):
        kept = []
    else:
        # Ключи на отрезке планов заменяются, снаружи — остаются (как у camera_preset).
        kept = [k for k in old if not (first - 0.01 <= _f(k.get("t")) <= last_end + 0.01)]
    merged = sorted(kept + keys, key=lambda k: _f(k.get("t")))
    problems = motion.validate_camera(merged, duration)
    if problems:
        raise ToolError("планы не поставлены", problems)
    fresh = _save_render(ctx, {**render, "camera": motion.normalize_camera(merged)})
    camera = _camera_of(fresh)
    saved = [k for k in camera if k.get("frameOn")]
    warnings: list[str] = []
    still = sorted({k["frameOn"] for k in saved if not by_id[k["frameOn"]].get("followCamera")
                    and by_id[k["frameOn"]].get("z") is None})
    if still:
        warnings.append(f"слои {', '.join(still)} без followCamera: камера двигает основу и followCamera-слои, а эти "
                        "стоят на экране — план наедет на их место на основе. Слоям сцены (фон, ассеты, подписи при "
                        "объектах) — update_layer patch {followCamera: true}; титры поверх — без")
    for k in saved:
        target = by_id[k["frameOn"]]
        if not (_f(target.get("start")) - 0.05 <= float(k["t"]) + _f(k.get("move"), 0.75) <= _f(target.get("end")) + 0.05):
            warnings.append(f"план на {k['t']:g} с: слой {k['frameOn']} в момент прибытия не виден — рамку движок "
                            "возьмёт у ближайшего видимого момента")
    mode = (fresh.get("layout") or {}).get("mode")
    if mode in ("pip_cam", "split"):
        warnings.append(f"раскладка {mode}: камера двигает только окно игры — план по слою считает весь кадр")
    plan = [{"at": k["t"], "target": k["frameOn"], "shot": k.get("shot"), "fill": k.get("fill"),
             "arrive": round(float(k["t"]) + _f(k.get("move"), 0.75), 3), "texts_after_arrival": _bound_texts(layers, k)}
            for k in saved]
    check = ", ".join(f"{p['arrive'] + 0.1:.2f}" for p in plan[:4])
    return {"ok": True, "shots": plan, "camera_keys": len(camera), "replaced": len(old) - len(kept),
            "warnings": warnings, "check": f"view_frame на {check} с — слой в кадре нужной крупности"}


def _moving(layer: dict) -> bool:
    if motion.layer_loops(layer):
        return True
    if layer.get("react"):
        return True
    keys = layer.get("keys") or {}
    return any(isinstance(keys.get(k), list) and len(keys[k]) >= 2 for k in MOVING_KEYS)


def _active(layer: dict, start: float | None, end: float | None) -> bool:
    if start is None and end is None:
        return True
    s, e = _f(layer.get("start")), _f(layer.get("end"))
    lo = start if start is not None else -1e9
    hi = end if end is not None else 1e9
    return s < hi and e > lo


def h_idle_drift(ctx: ToolContext, args: dict) -> dict:
    render = _current_render(ctx)
    layers = _layers_of(render)
    by_id = {str(l.get("id")): l for l in layers}
    start, end = _num(args.get("start")), _num(args.get("end"))
    ids = args.get("layer_ids")
    if isinstance(ids, str):
        ids = [ids]
    prefix = args.get("layer_prefix")
    include_text = bool(args.get("include_text"))
    overwrite = bool(args.get("overwrite"))
    remove = bool(args.get("remove"))
    if ids is not None:
        missing = [str(i) for i in ids if str(i) not in by_id]
        if missing:
            raise ToolError(f"нет слоёв {', '.join(missing[:10])}", ["get_clip — id слоёв"])
        pool = [by_id[str(i)] for i in ids]
    else:
        pool = [l for l in layers if (not prefix or str(l.get("id")).startswith(str(prefix))) and _active(l, start, end)]
    amount = _num(args.get("amount"), 1.0)
    speed = _num(args.get("speed"), 1.0)
    if not (0 < amount <= 3 and 0.1 <= speed <= 5):
        raise ToolError("amount 0..3 (1 — ±22–28 px, ±1.5°, рост ×1.06), speed 0.1..5 (1 — полупериод 1.3–1.8 с)")
    changed, skipped = [], []
    for layer in pool:
        lid = str(layer.get("id"))
        kind = layer.get("type")
        types = [l["type"] for l in motion.layer_loops(layer)]  # loop — объект или список циклов
        if remove:
            if "drift" in types:
                changed.append(lid)
            continue
        if kind not in DRIFT_TYPES and not (include_text and kind == "text"):
            if ids is not None:
                skipped.append(f"{lid}: {kind} не дрейфует (текст и интерфейс после посадки стоят; текст — include_text)")
            continue
        if layer.get("tracking") or layer.get("hidden"):
            skipped.append(f"{lid}: слой ведётся треком или скрыт")
            continue
        other = [t for t in types if t != "drift"]
        if other and not overwrite:
            skipped.append(f"{lid}: уже цикл {', '.join(other)} (overwrite — заменить; оба разом — update_layer loop списком)")
            continue
        changed.append(lid)
    if not changed:
        raise ToolError("дрейфовать нечему" if not remove else "дрейфа ни у кого нет",
                        skipped[:8] or ["layer_ids / layer_prefix, или start/end — отрезок сцены"])
    new_loop = {"type": "none"} if remove else {"type": "drift", "amount": amount, "speed": speed}

    def _patched(layer: dict) -> dict:
        if not remove:
            return {**layer, "loop": new_loop}
        # Снять только дрейф: остальные циклы списка остаются.
        rest = [l for l in motion.layer_loops(layer) if l["type"] != "drift"]
        return {**layer, "loop": rest[0] if len(rest) == 1 else rest or new_loop}

    patched = [_patched(l) if str(l.get("id")) in changed else l for l in layers]
    fresh = _save_render(ctx, {**render, "layers": patched})
    saved = _layers_of(fresh)
    window = [l for l in saved if _active(l, start, end) and l.get("type") not in NO_FRAME_TYPES and not l.get("hidden")]
    moving = sum(1 for l in window if _moving(l))
    out = {"ok": True, "changed": changed, "loop": new_loop, "moving": moving, "visual_layers": len(window)}
    if skipped:
        out["skipped"] = skipped[:20]
    if not remove and moving < DENSE_MIN_MOVING and len(window) >= 6:
        out["warnings"] = [f"в сцене движется {moving} из {len(window)} слоёв — плотной сцене нужно ≥{DENSE_MIN_MOVING} "
                           "(дрейф, цикл, ключи): добавь ассетов или дрейф декору"]
    return out


def shot_tools() -> list[Tool]:
    return [
        Tool(
            "frame_shots", "Ставлю планы камеры",
            "Камера по планам (крупность кадра): shots [{at, target, shot?|fill?, move?, push?, texts?}] — с секунды at "
            "камера за move с (0.75; 0.6–0.9 — «оператор», 0 — склейка) переезжает кривой power2.inOut на слой target "
            "так, что его тесная сторона занимает fill кадра: shot wide 0.35 | medium 0.6 | close 0.9 | "
            "extreme_close 1.4 (fill 0.1..2 — своё); до следующего плана — медленный наезд ×push (1.06, 1.04–1.08) "
            "синусом. Зум и центр считает движок по рамке слоя в момент прибытия (превью = рендер), край мира (кадр "
            "основы) в кадр не попадает — у края слой не по центру. text_after_arrival (или у плана) — тексты, что "
            "начинаются на переезде (или texts — id), входят после прибытия камеры. Камера двигает основу и слои "
            "followCamera: слоям сцены ставь followCamera, титрам поверх — нет (ответ предупредит). Ключи камеры на "
            "отрезке планов заменяются, снаружи — остаются; clear — убрать все. Правила — get_motion_rules shots. "
            "/ Camera by shot sizes: frame a layer at a fill fraction, slow push-in inside the shot.",
            _obj({"shots": {"type": "array", "items": _obj({
                      "at": {"type": "number", "description": "секунда клипа: начало смены плана"},
                      "target": {"type": "string", "description": "id слоя, на который план"},
                      "shot": {"type": "string", "enum": list(motion.SHOT_SIZES)},
                      "fill": {"type": "number", "description": "доля кадра 0.1..2 вместо shot"},
                      "move": {"type": "number", "description": "переезд, с (0.75; 0 — склейка)"},
                      "push": {"type": "number", "description": "медленный наезд за план, раз (1.06)"},
                      "texts": {"type": "array", "items": {"type": "string"},
                                "description": "id текстов, что ждут прибытия камеры"},
                      "text_after_arrival": {"type": "boolean"}}, ["at", "target"])},
                  "text_after_arrival": {"type": "boolean", "description": "всем планам: тексты входят после прибытия"},
                  "clear": {"type": "boolean", "description": "убрать все прежние ключи камеры"}},
                 ["shots"]),
            h_frame_shots, mutating=True,
            label=lambda a: f"Ставлю планы камеры: {len(a.get('shots') or [])}",
        ),
        Tool(
            "idle_drift", "Оживляю ассеты дрейфом",
            "«Живой» дрейф ассетам сцены: loop drift — x/y ±22–28 px с полупериодом 1.3–1.8 с, поворот ±1.5°, масштаб "
            "1 → 1.06 за жизнь слоя; период, размах и фаза — от id слоя (соседи не ходят в ногу, превью = рендер). "
            "Кому: layer_ids, или layer_prefix, или все слои на отрезке start..end; по умолчанию только ассеты "
            "(image, emoji, shape, video, pngtuber, particles, scene, logo_reveal) — тексты и интерфейс после посадки "
            "стоят (include_text — и тексты); слои с другим циклом пропускаются (overwrite — заменить). amount 0..3 "
            "(1), speed 0.1..5 (1); remove — снять дрейф. Ответ: moving — сколько слоёв сцены движется (плотной сцене "
            "≥10). Правила — get_motion_rules alive. / Desynced idle drift for scene assets.",
            _obj({"layer_ids": {"type": "array", "items": {"type": "string"}},
                  "layer_prefix": {"type": "string"},
                  "start": {"type": "number", "description": "отрезок сцены, с"},
                  "end": {"type": "number", "description": "отрезок сцены, с"},
                  "amount": {"type": "number"}, "speed": {"type": "number"},
                  "include_text": {"type": "boolean"}, "overwrite": {"type": "boolean"},
                  "remove": {"type": "boolean"}}),
            h_idle_drift, mutating=True,
            label=lambda a: "Снимаю дрейф" if a.get("remove") else "Оживляю ассеты дрейфом",
        ),
    ]
