"""Проверки моушна по плану клипа (до рендера): анти-презентация, читаемость на телефоне, «названное — показано»,
живость кадра. Идеи — bang-motion (MIT), код и числа свои.

Четыре проверки ``lint_clip`` (``app/quality_lint.py``), всё по слоям и камере клипа, без медиа и без сети:

* ``anti_ppt`` — ролик не должен выглядеть презентацией (``app/motion_lint_ppt.py``): три сцены подряд только с
  проявлением/затуханием, больше двух уровней кегля на экране сразу, единственное движение ролика — Ken Burns
  (медленный наезд/панорама по картинке), один вид перехода на ≥ 4 сцены, «невидимый» наезд слабее ×1.08,
  шаблонный скелет «крючок → фича → фича → обещание → логотип → CTA»;
* ``phone_text`` — кегль на телефоне при ширине кадра 1080 (``app/motion_lint_text.py``): главный текст ≥ 44 px,
  подписи ≥ 34, ничего мельче 30 (брак); тонкое начертание, обводка толще 20 % кегля, голый текст на картинке;
* ``entities`` — голос/субтитры назвали конкретное (имя, бренд, «в кавычках», число с единицей), а в кадре в ±1.5 с
  этого нет (``app/motion_lint_text.py``); дёшево, без LLM;
* ``liveness`` — сцена дольше 2.5 с, где ничего не меняет место, размер или поворот (проявление не движение), и
  мягкая подсказка: в плотной сцене (≥ 5 объектов) движутся меньше 3.

Сцены: стыки кусков, смена фона во весь кадр, слой-переход ``transition`` и на холсте — полная смена содержимого
(всё прежнее ушло, новое вошло). У видео основы картинка движется сама: Ken Burns, «только проявления» и живость
судятся только на холсте (графическая сцена без видео основы).

Все пороги — один блок констант ниже. Находки — формат ``lint_clip`` (``_finding``: check, severity warn|info,
message, fix с числами, t/until — шкала clip, priority P0–P2, where).
"""

from __future__ import annotations

from typing import Any

from app.quality_lint_base import _finding, _num

# =============================================================== пороги (один блок)
# -- сцены
SCENE_MIN_SEC = 0.5          # метки сцен ближе — одна метка
SWAP_TOL_SEC = 0.2           # «всё прежнее ушло» — конец не позже входа нового на столько
# -- анти-презентация (anti_ppt)
PPT_FADE_RUN = 3             # столько сцен подряд только с проявлением/затуханием — слайд-шоу
PPT_MAX_TEXT_TIERS = 2       # уровней кегля на экране одновременно
PPT_TIER_RATIO = 1.2         # кегли ближе этого отношения — один уровень
PPT_TIER_STEP = 0.25         # шаг выборки по времени, с
PPT_TIER_MIN_SEC = 0.5       # три уровня держатся дольше — находка
KB_MIN_SEC = 1.5             # медленное движение картинки не короче — Ken Burns
KB_SCALE_RATE = 0.06         # |Δscale| в секунду не больше — медленный наезд
KB_PAN_RATE = 0.05           # сдвиг (доля кадра) в секунду не больше — медленная панорама
PPT_MIN_SCENES = 4           # с этого числа сцен — нужен второй вид перехода
PPT_MIN_TRANSITION_TYPES = 2
ZOOM_MIN = 1.08              # наезд слабее — «невидимый»
ZOOM_NOISE = 1.005           # слабее этого — не наезд вовсе
ZOOM_PUNCH_MAX_SEC = 1.5     # длиннее — медленный дрейф-«живость» (0.5–5 %), его не судим
# -- читаемость на телефоне (phone_text), px при ширине кадра 1080
PHONE_REF_W = 1080.0
TEXT_MAIN_MIN = 44.0
TEXT_LABEL_MIN = 34.0
TEXT_HARD_MIN = 30.0
LABEL_RATIO = 1.25           # текст мельче соседнего во столько раз — подпись, не главный
THIN_WEIGHT = 400            # начертание тоньше/равно — нужно на столько px крупнее
THIN_EXTRA_PX = 4.0
STROKE_MAX_SHARE = 0.2       # обводка толще этой доли кегля «съедает» буквы
STROKE_GOOD_SHARE = 0.08
BARE_TEXT_MAX_PX = 80.0      # голый текст (без обводки, плашки, тени) мельче — на картинке теряется
# -- названное — показано (entities)
ENTITY_WINDOW = 1.5          # ± с от слова
ENTITY_MIN_LEN = 3
MAX_ENTITY_FINDINGS = 8
# -- живость (liveness)
LIVE_STILL_SEC = 2.5         # сцена/кусок без движения дольше — мёртво
LIVE_DENSE_LAYERS = 5        # объектов в сцене от стольких — «плотная»
LIVE_MIN_MOVING = 3          # и движутся меньше стольких — подсказка
MAX_PER_CHECK = 10

MOTION_CHECKS = ("anti_ppt", "phone_text", "entities", "liveness")

# =============================================================== что движется

MOVE_PROPS = {"x": 0.002, "y": 0.002, "scale": 0.003, "rotation": 0.5, "z": 2.0, "rotX": 0.5, "rotY": 0.5}
MOVING_ANIMS = ("pop", "zoom", "slideUp", "slideDown", "slideLeft", "slideRight", "drop", "spin", "words", "rise",
                "stomp", "letters", "slot", "glitch", "animator", "cardFlip", "lensPop")
FADE_ANIMS = ("fade",)
MOVING_LOOPS = ("pulse", "float", "shake", "wiggle", "spin", "wave", "glitch", "orbit", "figureEight", "pendulum",
                "heartbeat", "breathe", "rubberBand", "bouncingBall", "sway", "wobble", "jitterScale")
# Циклы-мигания: слой не движется, а проявляется и гаснет (как blink).
FADE_LOOPS = ("blink", "strobe", "flicker", "fadePulse")
MOVING_REACT = ("scale", "y", "shake")
# Слои, у которых картинка меняется сама (видео, 3D, частицы, физика, волна, карусель, чат…).
SELF_MOVING = ("video", "scene", "particles", "physics", "waveform", "carousel", "tile_wall", "chat", "bubbles",
               "pngtuber")
# Не объекты сцены: фон-эффекты и служебное.
NOT_OBJECTS = ("fx", "audio", "transition", "captions", "nameplate")
PICTURE_TYPES = ("image", "video", "page", "scene")


def _props(layer: dict) -> dict:
    return layer.get("props") if isinstance(layer.get("props"), dict) else {}


def _anim_type(layer: dict, key: str) -> str | None:
    anim = layer.get(key) if isinstance(layer.get(key), dict) else None
    kind = anim.get("type") if anim else None
    return kind if kind not in (None, "", "none") else None


def _move(t0: float, t1: float, what: str, *, slow: bool = False, prop: str = "", ratio: float | None = None,
          layer: dict | None = None, source: str = "layer") -> dict:
    return {"t0": float(t0), "t1": float(max(t0, t1)), "what": what, "slow": slow, "prop": prop, "ratio": ratio,
            "layer": layer, "source": source}


def layer_motion(layer: dict) -> dict:
    """Что делает слой: ``moves`` — отрезки, где он меняет место/размер/поворот (или картинка движется сама),
    ``fades`` — есть проявление/затухание (вход/уход fade, ключи opacity, мигание), ``other`` — иные входы
    (blur, wipe, typewriter, draw, focus…), которые не движение, но и не «только fade»."""
    from app.quality_lint_delivery import in_span, out_span

    start, end = _num(layer.get("start")), _num(layer.get("end"))
    kind = layer.get("type")
    moves: list[dict] = []
    fades = other = False
    name = str(layer.get("id") or kind or "слой")
    if kind in SELF_MOVING and not (kind == "video" and _props(layer).get("hold")):
        moves.append(_move(start, end, f"{kind} {name} движется сам", layer=layer, source="self"))
    if kind == "page" and (len(_props(layer).get("scroll") or []) >= 2 or len(_props(layer).get("zoom") or []) >= 2):
        moves.append(_move(start, end, f"страница {name} листается", layer=layer, source="self"))
    for key, span in (("in", in_span(layer)), ("out", out_span(layer))):
        anim = _anim_type(layer, key)
        if not anim:
            continue
        a, b = (start, start + span) if key == "in" else (end - span, end)
        if anim in MOVING_ANIMS:
            moves.append(_move(a, b, f"{'вход' if key == 'in' else 'уход'} {anim} у {name}", layer=layer,
                               source=key))
        elif anim in FADE_ANIMS:
            fades = True
        else:
            other = True
    raw_loop = layer.get("loop")
    for loop in raw_loop if isinstance(raw_loop, list) else [raw_loop]:  # loop — объект или список циклов
        if not isinstance(loop, dict):
            continue
        if loop.get("type") in MOVING_LOOPS and _num(loop.get("amount"), 1.0) > 0:
            moves.append(_move(start, end, f"цикл {loop['type']} у {name}", layer=layer, source="loop"))
        elif loop.get("type") in FADE_LOOPS:
            fades = True
    react = layer.get("react") if isinstance(layer.get("react"), dict) else {}
    if react.get("prop") in MOVING_REACT and _num(react.get("amount"), 1.0) > 0:
        moves.append(_move(start, end, f"реакция на звук ({react['prop']}) у {name}", layer=layer, source="react"))
    keys = layer.get("keys") if isinstance(layer.get("keys"), dict) else {}
    for prop, eps in MOVE_PROPS.items():
        pts = sorted((p for p in keys.get(prop) or [] if isinstance(p, dict)), key=lambda p: _num(p.get("t")))
        for a, b in zip(pts, pts[1:]):
            ta, tb = _num(a.get("t")), _num(b.get("t"))
            va, vb = _num(a.get("v"), 1.0 if prop == "scale" else 0.0), _num(b.get("v"), 1.0 if prop == "scale" else 0.0)
            if abs(vb - va) <= eps or tb <= ta:
                continue
            dur = tb - ta
            rate = abs(vb - va) / dur
            slow = dur >= KB_MIN_SEC and ((prop == "scale" and rate <= KB_SCALE_RATE)
                                          or (prop in ("x", "y") and rate <= KB_PAN_RATE))
            ratio = (max(va, vb) / max(1e-3, min(va, vb))) if prop == "scale" and min(va, vb) > 0 else None
            moves.append(_move(start + ta, start + tb, f"ключи {prop} у {name}", slow=slow, prop=prop, ratio=ratio,
                               layer=layer, source="keys"))
    op = sorted((p for p in keys.get("opacity") or [] if isinstance(p, dict)), key=lambda p: _num(p.get("t")))
    if len(op) >= 2 and max(_num(p.get("v"), 1) for p in op) - min(_num(p.get("v"), 1) for p in op) > 0.05:
        fades = True
    return {"moves": moves, "fades": fades, "other": other}


def camera_moves(camera: Any) -> list[dict]:
    """Отрезки камеры с переменой (наезд, сдвиг, наклон): slow — медленный дрейф, ratio — во сколько раз зум."""
    keys = sorted((k for k in camera or [] if isinstance(k, dict)), key=lambda k: _num(k.get("t")))
    out = []
    for a, b in zip(keys, keys[1:]):
        t0, t1 = _num(a.get("t")), _num(b.get("t"))
        if t1 <= t0:
            continue
        za, zb = max(1e-3, _num(a.get("zoom"), 1.0)), max(1e-3, _num(b.get("zoom"), 1.0))
        dx = abs(_num(b.get("x"), 0.5) - _num(a.get("x"), 0.5))
        dy = abs(_num(b.get("y"), 0.5) - _num(a.get("y"), 0.5))
        turn = max(abs(_num(b.get(f)) - _num(a.get(f))) for f in ("rotation", "rotX", "rotY", "z"))
        ratio = max(za, zb) / min(za, zb)
        if ratio <= 1 + 1e-4 and max(dx, dy) < 0.002 and turn < 0.5:
            continue
        dur = t1 - t0
        slow = dur >= KB_MIN_SEC and (ratio - 1) / dur <= KB_SCALE_RATE and max(dx, dy) / dur <= KB_PAN_RATE \
            and turn < 0.5
        out.append(_move(t0, t1, f"камера {t0:.1f}–{t1:.1f} с", slow=slow, prop="zoom", ratio=ratio, source="camera"))
    return out


# =============================================================== сцены


def is_object(layer: dict) -> bool:
    return isinstance(layer, dict) and not layer.get("hidden") and layer.get("type") not in NOT_OBJECTS


def camera_like(layer: dict) -> bool:
    """Слой во весь кадр (фон, «камера»): по рамке или картинка/видео во всю ширину (размер файла линт не знает)."""
    from app.quality_lint_delivery import frame_size, is_full_frame

    if is_full_frame(layer):
        return True
    return layer.get("type") in PICTURE_TYPES and \
        _num(_props(layer).get("w"), 0.0) * _num(layer.get("scale"), 1.0) >= 0.9 * frame_size()[0]

def split_scenes(layers: list[dict], duration: float, joins: list[tuple[float, int]] | None = None,
                 canvas: bool = False) -> list[dict]:
    """Сцены клипа: [{index, start, end, into: {kind, label, join?}, layers}] (секунды клипа).

    Метки: стыки кусков (``joins`` — [(t, номер стыка)]), начало фона во весь кадр, слой-переход ``transition``
    (его начало) и на холсте — полная смена содержимого. ``into`` — чем сцена начинается (переход в неё)."""
    from app.quality_lint_delivery import is_full_frame

    if duration <= 0:
        return []
    marks: dict[float, dict] = {}

    def mark(t: float, into: dict) -> None:
        if not (SCENE_MIN_SEC / 2 < t < duration - SCENE_MIN_SEC / 2):
            return
        near = next((m for m in marks if abs(m - t) < SCENE_MIN_SEC), None)
        if near is not None:
            # Стык кусков и слой-переход важнее догадки по слоям.
            if _MARK_RANK[into["source"]] > _MARK_RANK[marks[near]["source"]]:
                marks[near] = into
            return
        marks[round(t, 3)] = into

    for t, index in joins or []:
        mark(t, {"source": "join", "join": index})
    objects = [l for l in layers if is_object(l)]
    for layer in layers:
        if isinstance(layer, dict) and layer.get("type") == "transition" and not layer.get("hidden"):
            kind = str(_props(layer).get("kind") or "flow")
            mark(_num(layer.get("start")), {"source": "flow", "kind": f"flow:{kind}"})
    for layer in objects:
        if layer.get("type") in PICTURE_TYPES and is_full_frame(layer):
            mark(_num(layer.get("start")), {"source": "background", "layer": layer})
    if canvas:
        content = [l for l in objects if not is_full_frame(l) and l.get("type") not in ("particles", "physics")]
        for s in sorted({round(_num(l.get("start")), 3) for l in content}):
            before = [l for l in content if _num(l.get("start")) < s - 0.05 and _num(l.get("end")) > s - 1.0]
            if before and all(_num(l.get("end")) <= s + SWAP_TOL_SEC for l in before):
                mark(s, {"source": "swap"})
    bounds = [0.0, *sorted(marks), float(duration)]
    scenes = []
    for i, (a, b) in enumerate(zip(bounds, bounds[1:])):
        mid = (a + b) / 2
        own = [l for l in objects if (a - 0.15 <= _num(l.get("start")) < b - 0.1)
               or (_num(l.get("start")) <= mid < _num(l.get("end")))]
        into = marks.get(a, {"source": "start"}) if i else {"source": "start"}
        scenes.append({"index": i, "start": a, "end": b, "layers": own,
                       "into": _transition_kind(into, own, a)})
    return scenes


_MARK_RANK = {"swap": 0, "background": 1, "flow": 2, "join": 3}


def _transition_kind(into: dict, layers: list[dict], at: float) -> dict:
    """Вид перехода в сцену: стык кусков — вид стыка, слой-переход — его kind, смена слоёв — вход нового."""
    src = into.get("source")
    out = {"source": src}
    if src == "join":
        out.update(kind=f"join:{into.get('kind_name') or 'cut'}", join=into.get("join"))
    elif src == "flow":
        out["kind"] = into["kind"]
    elif src == "start":
        out["kind"] = "start"
    else:
        entering = [l for l in layers if abs(_num(l.get("start")) - at) <= 0.25]
        kinds = [_anim_type(l, "in") or "cut" for l in entering]
        main = max(set(kinds), key=kinds.count) if kinds else "cut"
        out["kind"] = "cut" if main == "cut" else f"in:{main}"
    return out


def resolve_join_kinds(scenes: list[dict], transition: Any) -> None:
    """Подписать стыки кусков видом перехода (список видов читается из app/transitions на ходу)."""
    from app.transitions import join_kind, normalize_transition

    tr = normalize_transition(transition)
    for scene in scenes:
        into = scene["into"]
        if into.get("source") == "join":
            try:
                kind = join_kind(tr, int(into.get("join") or 0))
            except Exception:  # noqa: BLE001 - чужой формат — встык
                kind = "cut"
            into["kind"] = "cut" if kind == "cut" else f"join:{kind}"


def transition_family(kind: str) -> str:
    """Один «вид» для подсчёта разнообразия: встык — cut, проявления всех сортов — fade, прочее — как есть."""
    name = kind.split(":", 1)[-1]
    if kind in ("cut", "start") or name in ("cut", "none"):
        return "cut"
    if name in ("fade", "dissolve", "fadeblack", "fadewhite", "blur", "dipblack"):
        return "fade"
    return name


def transition_label(kind: str) -> str:
    from app.transitions import TRANSITIONS

    family, name = (kind.split(":", 1) + [""])[:2] if ":" in kind else (kind, "")
    if family == "join":
        return TRANSITIONS.get(name, (name, None))[0].lower()
    if family == "flow":
        return f"перетекание {name}"
    if family == "in":
        return f"смена слоёв со входом {name}"
    return "встык"


def scene_where(scenes: list[dict]) -> str:
    if len(scenes) == 1:
        return f"сцена {scenes[0]['index'] + 1}"
    return f"сцены {scenes[0]['index'] + 1}–{scenes[-1]['index'] + 1}"


def _in_window(m: dict, a: float, b: float) -> bool:
    return m["t1"] > a + 1e-6 and m["t0"] < b - 1e-6


# =============================================================== живость


def liveness_findings(scenes: list[dict], camera: Any, canvas: bool, duration: float) -> list[dict]:
    """Сцена дольше 2.5 с, где ничего не меняет место/размер/поворот (или самый длинный неподвижный кусок сцены
    ≥ 2.5 с), и подсказка про плотную сцену, где движется меньше 3 объектов. Только холст: видео основа движется
    сама."""
    if not canvas:
        return []
    cam = camera_moves(camera)
    out: list[dict] = []
    for scene in scenes:
        a, b = scene["start"], min(scene["end"], duration)
        if b - a < LIVE_STILL_SEC:
            continue
        moves = [m for l in scene["layers"] for m in layer_motion(l)["moves"] if _in_window(m, a, b)]
        moves += [m for m in cam if _in_window(m, a, b)]
        if not moves:
            out.append(_finding(
                "liveness", "warn", f"сцена {b - a:.1f} с: ничего не меняет место, размер или поворот — кадр-картинка",
                f"дай движение дольше {LIVE_STILL_SEC:g} с не стоять: наезд камеры ×1.08–1.25 за {min(b - a, 2.0):.1f} с "
                "(camera_preset), дрейф главного объекта 1–3 px/кадр (ключи x/y), или вход slideUp 12 к (0.4 с) "
                "вместо проявления", t=a, until=b, priority="P1", where=scene_where([scene])))
            continue
        cursor, longest, at = a, 0.0, a
        for m in sorted(moves, key=lambda m: m["t0"]):
            if m["t0"] - cursor > longest:
                longest, at = m["t0"] - cursor, cursor
            cursor = max(cursor, m["t1"])
        if b - cursor > longest:
            longest, at = b - cursor, cursor
        if longest >= LIVE_STILL_SEC:
            out.append(_finding(
                "liveness", "warn", f"{longest:.1f} с подряд в сцене ничего не движется (с {at:.1f} с) — "
                                    "после входов кадр замер",
                f"разбей паузу: на {at + longest / 2:.1f} с — наезд камеры ×1.08+ или ключ x/y у главного "
                f"объекта (дрейф 1–3 px/кадр); неподвижно — не дольше {LIVE_STILL_SEC:g} с",
                t=at, until=at + longest, priority="P2", where=scene_where([scene])))
        objects = [l for l in scene["layers"] if l.get("type") not in ("particles", "physics")]
        if len(objects) >= LIVE_DENSE_LAYERS:
            moving = {id(m["layer"]) for m in moves if m.get("layer") is not None}
            if len(moving) < LIVE_MIN_MOVING:
                out.append(_finding(
                    "liveness", "info", f"плотная сцена: {len(objects)} объектов, движутся {len(moving)}",
                    f"пусть движутся хотя бы {LIVE_MIN_MOVING}: второстепенным — дрейф 1–3 px/кадр или наезд "
                    "0.5–1 % за сцену (ключи scale/x), декору — цикл float amount 0.3", t=a, until=b,
                    priority="P2", where=scene_where([scene])))
    return out[:MAX_PER_CHECK]


# =============================================================== прогон для lint_clip


def plan_scenes(rs: dict, clock: Any, canvas: bool) -> list[dict]:
    duration = float(getattr(clock, "clip_duration", 0.0) or 0.0)
    starts = list(getattr(clock, "clip_starts", []) or [])[1:]
    layers = [l for l in rs.get("layers") or [] if isinstance(l, dict)]
    scenes = split_scenes(layers, duration, [(t, i) for i, t in enumerate(starts)], canvas)
    resolve_join_kinds(scenes, rs.get("transition"))
    return scenes


def asset_labels(store: Any, layers: list[dict], inserts: Any = None) -> dict[str, str]:
    """Подписи файлов монтажа у слоёв и вставок: {asset_id: «label description tags имя файла»}."""
    ids = {str(_props(l).get("asset_id")) for l in layers if _props(l).get("asset_id") not in (None, "")}
    ids |= {str(i.get("asset_id")) for i in inserts or [] if isinstance(i, dict) and i.get("asset_id") not in (None, "")}
    out: dict[str, str] = {}
    getter = getattr(store, "get_montage_asset", None)
    for aid in list(ids)[:80]:
        if getter is None:
            break
        try:
            row = getter(int(aid))
        except Exception:  # noqa: BLE001 - нет файла — без подписи
            continue
        out[aid] = " ".join(str(row.get(k) or "") for k in ("label", "description", "tags", "original_filename"))
    return out


def motion_lint_findings(store: Any, plan: dict, rs: dict, clock: Any, wanted: list[str], *, words: list[dict],
                         out: dict, skipped: dict) -> list[dict]:
    """Все четыре проверки по плану клипа (секунды клипа)."""
    from app import motion_lint_ppt as PPT
    from app import motion_lint_text as TXT
    from app.formats import ref_size, settings_layers_format
    from app.promo_lint import frame_of
    from app.quality_lint_delivery import is_canvas_plan

    findings: list[dict] = []
    duration = float(clock.clip_duration)
    fmt = settings_layers_format(rs)
    layers = [l for l in rs.get("layers") or [] if isinstance(l, dict) and not l.get("hidden")]
    canvas = is_canvas_plan(store, plan)
    with frame_of(fmt):
        scenes = plan_scenes(rs, clock, canvas)
        out["scenes"] = {"count": len(scenes), "canvas": canvas,
                         "transitions": sorted({transition_family(s["into"]["kind"]) for s in scenes[1:]})}
        if "anti_ppt" in wanted:
            findings += PPT.anti_ppt_findings(scenes, layers, rs.get("camera"), canvas, duration)
        if "phone_text" in wanted:
            findings += TXT.phone_text_findings(layers, duration, canvas, ref_w=float(ref_size(fmt)[0]))
        if "entities" in wanted:
            if not words:
                skipped["entities"] = "нет слов речи (субтитров клипа) — не с чем сверять"
            else:
                labels = asset_labels(store, layers, rs.get("inserts"))
                found, info = TXT.entity_findings(words, layers, labels, inserts=rs.get("inserts"))
                findings += found
                out["entities"] = info
        if "liveness" in wanted:
            if not canvas:
                skipped["liveness"] = "видео основа движется сама — живость кадра судится только на холсте"
            findings += liveness_findings(scenes, rs.get("camera"), canvas, duration)
    return findings


def dedupe(findings: list[dict]) -> list[dict]:
    """Не повторять одно и то же разными проверками: мелкий текст раскладки (``layout`` small) у слоя, который уже
    назвала ``phone_text``; «живость» в окне, которое уже назвал ``dead`` (там больше 3 с без событий вообще)."""
    phone_layers = {f.get("layer") for f in findings if f.get("check") == "phone_text" and f.get("kind") == "size"}
    dead = [(f.get("t", 0.0), f.get("until", f.get("t", 0.0))) for f in findings if f.get("check") == "dead"]
    out = []
    for f in findings:
        if f.get("check") == "layout" and f.get("kind") == "small" and f.get("layer") in phone_layers:
            continue
        if f.get("check") == "liveness" and f.get("severity") == "warn" and dead:
            a, b = _num(f.get("t")), _num(f.get("until"), _num(f.get("t")))
            if any(min(b, db) - max(a, da) >= 0.5 * max(b - a, 1e-6) for da, db in dead):
                continue
        out.append(f)
    return out


__all__ = ["MOTION_CHECKS", "layer_motion", "camera_moves", "split_scenes", "liveness_findings",
           "motion_lint_findings", "dedupe", "transition_family", "transition_label"]
