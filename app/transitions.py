"""Joining montage parts with transitions and join sounds.

A clip plan with several segments is rendered part by part (same preset, same
size and fps), then joined here. The old join was a stream-copy concat: a hard
cut on picture AND sound, with an audible click where the waveform got chopped.

Then every join got the SAME effect — so a jump-cut inside one phrase dissolved
just like a jump to another scene half an hour later, and a 0.35 s dissolve on a
Shorts cut reads as slow. Now:

* the set is punchy: ``whip``, ``zoompunch``, ``glitch``, ``flash`` are forced
  short (0.12–0.16 s), the soft ones default to 0.25 s;
* joins are planned one by one (``plan_joins``): a jump-cut inside the same
  scene stays a hard cut, the effect is spent only where the scene really
  changes. Turn it off with ``smart: False`` to get the same effect everywhere.

Settings (all optional, see ``normalize_transition``):

* ``type``      — how the picture changes at a scene change (``cut`` = hard cut,
                  or an xfade transition such as ``whip``/``flash``/``fade``);
* ``duration``  — transition length in seconds (ignored for ``cut`` and for the
                  snappy types, which are forced short);
* ``smart``     — plan joins one by one instead of one effect everywhere;
* ``audio``     — ``smooth``: crossfade the sound under the transition (or a
                  30 ms de-click for hard cuts); ``hard``: cut the sound in the
                  middle of the transition;
* ``sfx``       — a short sound on every join: ``none``/``whoosh``/``click``/
                  ``pop``/``boom``, synthesised by ffmpeg itself, so no asset
                  files are needed;
* ``sfx_volume``— 0..1.
* ``motion_blur``— 0..1, затвор: у сдвиговых переходов (``whip``, ``slide``, ``smooth``) кадр под
                  переходом смазан по горизонтали на длину пути за затвор (gblur только на окне
                  перехода); нет поля — резко, как раньше. Значение клипа ``render.motion_blur``
                  подставляет ``settings_to_render_kwargs``.

Переходы фраг-мувика (одобрены владельцем 15.11 вместо белых вспышек и зум-панчей, реф
``movie2/ref/ref_transitions.mp4``): ``slash`` — диагональный срез со светящейся кромкой по движению
камеры, ``panels`` — 2–3 косые панели въезжают и забирают кадр, ``sparks`` — сноп искр от прицела, из него
вырастает следующий кадр; ``frag`` — смесь по стыкам (``FRAG_PATTERN`` или свой ``kinds``). Их кадры
рисует ``app/transitions_fx.py`` (numpy/OpenCV): окно перехода — отдельный короткий файл
(``app/transitions_fx_render.py``), граф здесь только вклеивает его вместо xfade. Нет файла (предпросмотр-
трансляция, сбой) — тот же стык простым xfade из ``TRANSITIONS``. Поля: ``angle`` — направление среза в
градусах (0 — вправо, 90 — вниз; нет — по движению камеры, иначе по очереди), ``color`` — цвет кромки
``#rrggbb``, ``kinds`` — виды по стыкам у ``frag``, ``panels`` — 2 или 3 панели.

``scope`` — где идёт переход-наплыв (xfade: вспышка, вжух, зум-панч…) в раскладке «полоса» (meme: видео
полосой на фоне): ``band`` (по умолчанию, когда полоса есть) — только в полосе видео, поля, фон и титры
меняются жёстко посередине перехода (пилот 17.11: белая вспышка заливала чёрные поля и место под
титры); ``frame`` — во весь кадр, как раньше. Поле хранится, только если задано. Окна кадрами (мувик и
переходы склеек ниже) — тоже только в полосе: вне её кадр окна — A до середины, B после.

Переходы склеек кадрами (одобрено владельцем 17.11, идеи HyperFrames/Remotion, код свой —
``app/transitions_fx_cut.py``): ``whippan`` — «хлыст», обе картинки уносит по ``direction`` (left/right/up/down)
со смазом по направлению (0.13–0.3 с); ``colorfill`` — «заливка цветом»: плашка ``color`` (нет — ``accent``
бренда, нет — фирменный фиолетовый) въезжает по ``direction``, закрывает кадр и уезжает, открывая B
(0.3–0.45 с); ``blurswap`` — A размывается, на пике размытия — B, B проясняется (0.25–0.4 с); ``dipblack`` —
«затемнение»: ~3 кадра A уходят в чёрный до склейки, B — сразу (0.1–0.3 с); ``zoomblur`` — радиальное
зум-размытие: A влетает в центр, B вылетает из него (0.2–0.45 с).

Переход на одном стыке (``joins``): ``[{join, type, duration?, direction?, color?, angle?, reason?}]`` — ``join``
номер стыка кусков (0 — между кусками 0 и 1, как в предупреждениях о речи); его вид, длина и параметры
вместо общих, и эффект ставится даже в той же сцене (явный выбор; джамп-каты внутри куска по-прежнему
встык). ``type: cut`` — этот стык встык. ``reason`` — почему здесь меняется направление движения (линт
``direction`` молчит). Хранится, только если задано.

Pure functions only (argument builders): the caller runs ffmpeg. That keeps the
filter graph testable without media.
"""

from __future__ import annotations

from pathlib import Path

from app.transitions_gl import GL_DIRECTIONAL, GL_KINDS, GL_RANGE, gl_xfade, resolve_gl

# key -> (label, xfade transition name or None for a hard cut)
TRANSITIONS: dict[str, tuple[str, str | None]] = {
    "cut": ("Встык", None),
    "whip": ("Вжух (whip)", "slideleft"),
    "zoompunch": ("Зум-панч", "zoomin"),
    "glitch": ("Глитч", "pixelize"),
    "flash": ("Вспышка", "fadewhite"),
    "fadeblack": ("Через чёрный", "fadeblack"),
    "fadewhite": ("Через белый", "fadewhite"),
    "fade": ("Наплыв", "fade"),
    "dissolve": ("Растворение", "dissolve"),
    "slide": ("Сдвиг", "slideleft"),
    "smooth": ("Плавный сдвиг", "smoothleft"),
    "wipe": ("Шторка", "wipeleft"),
    "zoom": ("Зум", "zoomin"),
    # Мувик игры: кадры рисует app/transitions_fx.py; xfade — запасной вид того же стыка.
    "slash": ("Слеш-вайп по движению", "wipetl"),
    "panels": ("Диагональные панели", "vuslice"),
    "sparks": ("Искры от прицела", "circleopen"),
    "frag": ("Мувик: слеш, панели, искры", "wipetl"),
    # Переходы склеек кадрами (app/transitions_fx_cut.py); xfade — запасной вид (у whippan — по direction).
    "whippan": ("Хлыст (смаз по направлению)", "slideleft"),
    "colorfill": ("Заливка цветом", "wipeleft"),
    "blurswap": ("Смена через размытие", "hblur"),
    "dipblack": ("Затемнение (3 кадра)", "fadeblack"),
    "zoomblur": ("Зум-размытие", "zoomin"),
    # Шейдерные переходы gl-transitions (app/transitions_gl.py, WebGL кадрами); xfade — запасной вид.
    **{key: (kind.label, kind.xfade) for key, kind in GL_KINDS.items()},
}

# Переходы мувика кадрами (app/transitions_fx.py) и их длина по умолчанию, с: срез — быстрый
# (как в одобренном BURN v4: 9–14 кадров при 60 к/с), панелям нужны въезд, пауза и захват кадра.
FX_DURATIONS: dict[str, float] = {"slash": 0.2, "panels": 0.4, "sparks": 0.3,
                                   "whippan": 0.2, "colorfill": 0.38, "blurswap": 0.32, "dipblack": 0.2,
                                   "zoomblur": 0.3, **{key: kind.duration for key, kind in GL_KINDS.items()}}
FX_MIN_DURATION, FX_MAX_DURATION = 0.1, 0.6
# Свой коридор длины у переходов склеек (короче — не читается, длиннее — вяло); у мувика — общий.
FX_RANGES: dict[str, tuple[float, float]] = {"whippan": (0.13, 0.3), "colorfill": (0.3, 0.45),
                                             "blurswap": (0.25, 0.4), "dipblack": (0.1, 0.3),
                                             "zoomblur": (0.2, 0.45), **{key: GL_RANGE for key in GL_KINDS}}
# Виды фраг-мувика (смесь ``frag``) — только они.
FRAG_KINDS = ("slash", "panels", "sparks")
# Переходы склеек кадрами (app/transitions_fx_cut.py).
CUT_FX = ("whippan", "colorfill", "blurswap", "dipblack", "zoomblur")
# Шейдерные переходы (app/transitions_gl.py): кадры рисует WebGL в headless Chromium.
GL_FX = tuple(GL_KINDS)
DIRECTIONS = ("left", "right", "up", "down")
_DIRECTION_ALIASES = {"left": "left", "влево": "left", "налево": "left", "l": "left", "right": "right",
                      "вправо": "right", "направо": "right", "r": "right", "up": "up", "вверх": "up", "u": "up",
                      "down": "down", "вниз": "down", "d": "down"}
# Цвет заливки без color и без accent бренда — фирменный фиолетовый (AD_ACCENT движка).
DEFAULT_ACCENT = "#6c5cff"
# Запасной xfade хлыста и заливки по направлению.
WHIP_XFADES = {"left": "slideleft", "right": "slideright", "up": "slideup", "down": "slidedown"}
WIPE_XFADES = {"left": "wipeleft", "right": "wiperight", "up": "wipeup", "down": "wipedown"}
MAX_JOIN_OVERRIDES = 200
# ``frag`` по стыкам: в основном срез, панели и искры — акцентами (как в BURN v4).
FRAG_PATTERN = ("slash", "slash", "panels", "slash", "slash", "sparks")
# Цвет кромки по умолчанию — тёплый (белое ядро + янтарь + розовый ореол, как в одобренном мувике).
FX_DEFAULT_COLOR = "#ffbe6e"
# Белые вспышки и зум-панчи владелец забраковал для мувиков игры (журнал монтажа 15.11).
FRAG_REJECTED = ("flash", "zoompunch", "fadewhite")

# Где идёт переход в раскладке «полоса»: только в видео полосы или во весь кадр.
SCOPES = ("band", "frame")
_SCOPE_ALIASES = {"полоса": "band", "полосе": "band", "band": "band", "video": "band", "весь кадр": "frame",
                  "кадр": "frame", "frame": "frame", "full": "frame", "all": "frame"}

SFX_KINDS: dict[str, str] = {
    "none": "Без звука",
    "whoosh": "Вжух",
    "click": "Щелчок",
    "pop": "Поп",
    "boom": "Удар",
}

AUDIO_MODES: dict[str, str] = {
    "smooth": "Плавно",
    "hard": "Резко",
}

DEFAULT_TRANSITION = {
    "type": "cut",
    "duration": 0.25,
    "smart": True,
    "audio": "smooth",
    "sfx": "none",
    "sfx_volume": 0.5,
}

# Резкие переходы читаются только короткими — длину для них не спрашиваем.
SNAP_DURATIONS = {
    "flash": 0.12,
    "whip": 0.14,
    "glitch": 0.14,
    "zoompunch": 0.16,
}
MIN_DURATION = 0.08
MAX_DURATION = 1.5
# Дырка в исходнике меньше этого — та же сцена (jump-cut по паузе): встык.
SAME_SCENE_GAP_SEC = 2.5
# De-click fade on hard cuts: long enough to kill the pop, too short to hear.
DECLICK_SEC = 0.03
# Джамп-кат (вырезанная пауза внутри куска, app/cuts.py): склейка посреди
# речи — фейд короче, чтобы не «проглотить» начало слога, но щелчка нет.
JUMP_DECLICK_SEC = 0.018
# Своё сглаживание стыков вырезов (voice_trim, app/voice_trim.py): transition.jump_fade, с — затухание и нарастание
# звука на стыке джамп-ката вместо 18 мс (стык лежит в тишине между словами — не слышно ни щелчка, ни провала).
JUMP_FADE_RANGE = (0.005, 0.12)


def jump_fade(transition: object) -> float:
    """Длина фейда звука на стыке джамп-ката: своя ``transition.jump_fade`` или JUMP_DECLICK_SEC."""
    value = transition.get("jump_fade") if isinstance(transition, dict) else None
    try:
        sec = float(value) if value is not None else 0.0
    except (TypeError, ValueError):
        sec = 0.0
    return min(JUMP_FADE_RANGE[1], max(JUMP_FADE_RANGE[0], sec)) if sec > 0 else JUMP_DECLICK_SEC


def normalize_transition(raw: object) -> dict:
    """Coerce stored/requested settings into a complete, safe dict."""
    src = raw if isinstance(raw, dict) else {}
    out = dict(DEFAULT_TRANSITION)
    kind = resolve_kind(src.get("type"))
    out["type"] = kind if kind in TRANSITIONS else "cut"
    try:
        duration = float(src.get("duration", DEFAULT_TRANSITION["duration"]))
    except (TypeError, ValueError):
        duration = float(DEFAULT_TRANSITION["duration"])
    out["duration"] = _kind_duration(out["type"], duration, src.get("duration") is None)
    if out["type"] in FX_DURATIONS or out["type"] == "frag":
        out.update(_fx_options(src))
    out["smart"] = bool(src.get("smart", True))
    audio = str(src.get("audio") or "smooth")
    out["audio"] = audio if audio in AUDIO_MODES else "smooth"
    sfx = str(src.get("sfx") or "none")
    out["sfx"] = sfx if sfx in SFX_KINDS else "none"
    try:
        volume = float(src.get("sfx_volume", DEFAULT_TRANSITION["sfx_volume"]))
    except (TypeError, ValueError):
        volume = float(DEFAULT_TRANSITION["sfx_volume"])
    out["sfx_volume"] = min(1.0, max(0.0, volume))
    try:
        blur = float(src.get("motion_blur") or 0)
    except (TypeError, ValueError):
        blur = 0.0
    if blur == blur and blur > 0:
        # Только если задан: прежние настройки перехода остаются ровно прежними.
        out["motion_blur"] = round(min(1.0, blur), 3)
    scope = _SCOPE_ALIASES.get(str(src.get("scope") or "").strip().lower())
    if scope:
        out["scope"] = scope
    accent = _hex(src.get("accent"))
    if accent:
        out["accent"] = accent  # цвет бренда (apply_brand) — заливке без своего color
    joins = _join_overrides(src.get("joins"))
    if joins:
        out["joins"] = joins
    if src.get("jump_fade") not in (None, "", 0):
        # Только если задано (voice_trim): прежние настройки перехода остаются ровно прежними.
        out["jump_fade"] = round(jump_fade(src), 3)
    return out


def resolve_kind(name: object) -> str:
    """Вид перехода по ключу; шейдерные — и по-русски («шторка», «стекло», ``app/transitions_gl.GL_ALIASES``)."""
    text = str(name or "cut").strip()
    if text in TRANSITIONS:
        return text
    return resolve_gl(text) or text


def _kind_duration(kind: str, duration: float, default: bool) -> float:
    """Длина перехода этого вида: резкие — свои, кадрами — их коридор (нет длины — их по умолчанию)."""
    if kind in SNAP_DURATIONS:
        return SNAP_DURATIONS[kind]
    if kind in FX_DURATIONS:
        # Срез/панели/искры — 6–12 кадров: длиннее смотрится вялым, короче — не читается.
        lo, hi = FX_RANGES.get(kind, (FX_MIN_DURATION, FX_MAX_DURATION))
        return round(min(hi, max(lo, FX_DURATIONS[kind] if default else duration)), 3)
    return min(MAX_DURATION, max(MIN_DURATION, duration))


def _hex(value: object) -> str | None:
    import re

    text = str(value or "").strip()
    return "#" + text.lstrip("#").lower() if re.fullmatch(r"#?[0-9a-fA-F]{6}", text) else None


def normalize_direction(value: object) -> str | None:
    """left/right/up/down (и по-русски) → ключ; иначе None."""
    return _DIRECTION_ALIASES.get(str(value or "").strip().lower())


def _join_overrides(raw: object) -> list[dict]:
    """Переходы отдельных стыков: годные записи по возрастанию ``join``, на стык — последняя."""
    if not isinstance(raw, (list, tuple)):
        return []
    found: dict[int, dict] = {}
    for item in list(raw)[:MAX_JOIN_OVERRIDES * 2]:
        if not isinstance(item, dict):
            continue
        try:
            index = int(item.get("join"))
        except (TypeError, ValueError):
            continue
        kind = resolve_kind(item.get("type"))
        if index < 0 or kind not in TRANSITIONS or kind == "frag":
            continue
        entry: dict = {"join": index, "type": kind}
        if kind != "cut":
            try:
                duration = float(item["duration"])
                given = duration == duration
            except (KeyError, TypeError, ValueError):
                duration, given = float(DEFAULT_TRANSITION["duration"]), False
            entry["duration"] = round(_kind_duration(kind, duration, not given), 3)
            entry.update(_fx_options({k: v for k, v in item.items() if k != "kinds"}))
        reason = " ".join(str(item.get("reason") or "").split())[:160]
        if reason:
            entry["reason"] = reason
        found[index] = entry
    return [found[k] for k in sorted(found)][:MAX_JOIN_OVERRIDES]


def transition_region(transition: dict, layout: object, width: int, height: int, source: dict | None = None,
                      parts: list[dict] | None = None) -> dict | None:
    """Прямоугольник (px выхода), где идёт переход-наплыв: полоса видео раскладки meme, если ``scope`` не
    ``frame``; иначе / без полосы / у кусков «шире окна» (``fit`` — своя основа) — None, весь кадр."""
    if transition.get("scope") == "frame" or not isinstance(layout, dict) or layout.get("mode") != "meme":
        return None
    if any(isinstance(p, dict) and p.get("fit") for p in parts or []):
        return None
    from app.stream_layout import meme_box

    src = source or {}
    return meme_box(layout, int(width), int(height), src.get("width"), src.get("height"), src.get("content_crop"))


def _fx_options(src: dict) -> dict:
    """Поля переходов мувика — только заданные и годные (прежние настройки не меняются)."""
    import math
    import re

    out: dict = {}
    angle = src.get("angle")
    if angle not in (None, "", "auto"):
        try:
            value = float(angle)
        except (TypeError, ValueError):
            value = math.nan
        if math.isfinite(value):
            out["angle"] = round(value % 360.0, 1)
    color = str(src.get("color") or "").strip()
    if re.fullmatch(r"#?[0-9a-fA-F]{6}", color):
        out["color"] = "#" + color.lstrip("#").lower()
    direction = normalize_direction(src.get("direction"))
    if direction:
        out["direction"] = direction
    kinds = src.get("kinds")
    if isinstance(kinds, (list, tuple)):
        clean = [str(k) for k in kinds if str(k) in FRAG_KINDS][:64]
        if clean:
            out["kinds"] = clean
    panels = src.get("panels")
    if panels is not None:
        try:
            out["panels"] = 2 if int(panels) <= 2 else 3
        except (TypeError, ValueError):
            pass
    return out


def piece_join(jump_joins: list[bool] | None, index: int) -> int | None:
    """Склейка частей ``index`` → номер стыка кусков (джамп-каты внутри куска не считаются); джамп — None."""
    if _is_jump(jump_joins, index):
        return None
    return sum(1 for i in range(index) if not _is_jump(jump_joins, i))


def join_override(transition: dict, index: int, jump_joins: list[bool] | None = None) -> dict | None:
    """Свой переход склейки частей ``index`` (``joins``), если задан."""
    joins = transition.get("joins") if isinstance(transition, dict) else None
    if not joins:
        return None
    number = piece_join(jump_joins, index)
    if number is None:
        return None
    return next((j for j in joins if isinstance(j, dict) and j.get("join") == number), None)


def join_param(transition: dict, index: int, name: str, jump_joins: list[bool] | None = None) -> object:
    """Параметр склейки (direction, color, angle, panels): свой у стыка; общий — если вид стыка общий."""
    own = join_override(transition, index, jump_joins)
    if own is not None and name in own:
        return own[name]
    return transition.get(name) if own is None or own.get("type") == transition.get("type") else None


def join_kind(transition: dict, index: int, jump_joins: list[bool] | None = None) -> str:
    """Вид перехода на склейке ``index``: свой у стыка (``joins``); у ``frag`` — по ``kinds`` (или
    ``FRAG_PATTERN``) по кругу."""
    own = join_override(transition, index, jump_joins)
    if own is not None:
        return str(own["type"])
    kind = str(transition.get("type") or "cut")
    if kind != "frag":
        return kind
    kinds = [k for k in transition.get("kinds") or [] if k in FRAG_KINDS] or list(FRAG_PATTERN)
    return kinds[index % len(kinds)]


def join_duration(transition: dict, index: int, jump_joins: list[bool] | None = None) -> float:
    """Желаемая длина перехода на склейке ``index`` (до урезания соседними частями)."""
    own = join_override(transition, index, jump_joins)
    if own is not None:
        return float(own.get("duration") or 0.0)
    if transition.get("type") == "frag":
        return FX_DURATIONS[join_kind(transition, index)]
    return float(transition["duration"])


def join_xfade(transition: dict, index: int, jump_joins: list[bool] | None = None) -> str | None:
    """Имя xfade склейки (у переходов кадрами — запасной вид): у хлыста и заливки — по направлению."""
    kind = join_kind(transition, index, jump_joins)
    direction = normalize_direction(join_param(transition, index, "direction", jump_joins)) or "left"
    if kind == "whippan":
        return WHIP_XFADES[direction]
    if kind == "colorfill":
        return WIPE_XFADES[direction]
    if kind in GL_KINDS:
        return gl_xfade(kind, normalize_direction(join_param(transition, index, "direction", jump_joins)))
    return TRANSITIONS.get(kind, (None, None))[1]


def join_color(transition: dict, index: int, jump_joins: list[bool] | None = None) -> str:
    """Цвет заливки склейки: свой color → общий color → accent бренда → фирменный."""
    return str(join_param(transition, index, "color", jump_joins) or transition.get("color")
               or transition.get("accent") or DEFAULT_ACCENT)


def is_fx(kind: str) -> bool:
    """Этот вид рисуется кадрами (app/transitions_fx.py), а не xfade."""
    return kind in FX_DURATIONS


def fx_frames(overlap: float, fps: float) -> int:
    """Окно перехода мувика в целых кадрах (≥ 2): файл окна и обрезки частей — ровно по кадрам."""
    return max(2, int(round(float(overlap) * float(fps or 30.0))))


# Переходы-сдвиги: картинка едет по горизонтали — их и смазывает motion_blur.
SLIDE_XFADES = ("slideleft", "smoothleft")


def whip_blur_sigma(shutter: float, overlap: float, width: int, fps: float) -> float:
    """Сигма горизонтального gblur под сдвиговым переходом: путь за затвор — ширина кадра за
    overlap с, × shutter кадра; гаусс ≈ коробка длины L при σ ≈ 0.3·L."""
    if shutter <= 0 or overlap <= 0 or width <= 0 or fps <= 0:
        return 0.0
    travel = width / (overlap * fps) * shutter
    return round(min(300.0, travel * 0.3), 2)


def is_plain_concat(transition: dict) -> bool:
    """Hard cut, hard sound, no join sound — the fast stream-copy path works."""
    return (transition["type"] == "cut" and transition["audio"] == "hard" and transition["sfx"] == "none"
            and not any(j.get("type") != "cut" for j in transition.get("joins") or []))


def effective_duration(transition: dict, durations: list[float]) -> float:
    """Transition length, clamped so it never eats more than 40% of any part."""
    if transition["type"] == "cut" or len(durations) < 2:
        return 0.0
    shortest = min(durations)
    return max(0.0, min(float(transition["duration"]), shortest * 0.4))


def _is_jump(jump_joins: list[bool] | None, index: int) -> bool:
    return bool(jump_joins) and index < len(jump_joins) and bool(jump_joins[index])


def plan_joins(
    transition: dict,
    durations: list[float],
    gaps: list[float | None] | None = None,
    jump_joins: list[bool] | None = None,
) -> list[float]:
    """Overlap for every join: 0 = hard cut, >0 = xfade of that length.

    ``gaps[i]`` — сколько секунд исходника выброшено между частями i и i+1.
    Маленькая дырка значит, что это та же сцена и склейка должна быть встык:
    наплыв посреди фразы выглядит как ошибка монтажа. Дырки нет (None) —
    считаем сменой сцены.

    ``jump_joins[i]`` — склейка i это джамп-кат (вырез внутри одного куска,
    app/cuts.py): всегда встык, что бы ни было в настройках перехода.
    """

    joins = max(0, len(durations) - 1)
    if joins == 0 or (transition["type"] == "cut" and not transition.get("joins")):
        return [0.0] * joins
    smart = bool(transition.get("smart", True))
    out: list[float] = []
    for index in range(joins):
        if _is_jump(jump_joins, index) or join_kind(transition, index, jump_joins) == "cut":
            out.append(0.0)
            continue
        if join_override(transition, index, jump_joins) is not None:
            # Свой переход стыка — явный выбор: и в той же сцене.
            room = min(durations[index], durations[index + 1]) * 0.4
            out.append(max(0.0, min(join_duration(transition, index, jump_joins), room)))
            continue
        gap = None
        if gaps is not None and index < len(gaps):
            gap = gaps[index]
        same_scene = smart and gap is not None and 0 <= gap <= SAME_SCENE_GAP_SEC
        if same_scene:
            out.append(0.0)
            continue
        # Переход не должен съедать больше 40% ни одной из двух соседних частей.
        room = min(durations[index], durations[index + 1]) * 0.4
        out.append(max(0.0, min(join_duration(transition, index, jump_joins), room)))
    return out


def part_overlaps(
    parts: list[dict],
    transition: object,
    jump_joins: list[bool] | None = None,
) -> list[float]:
    """Overlap каждой склейки этих частей — ровно как их спланирует рендер.

    ``parts`` — то, что рендерится подряд (куски клипа или под-куски после
    вырезов, app/cuts.py) с ``start_sec``/``end_sec`` исходника: длины частей
    и дырки в исходнике между ними — те же входы, что у ``render_montage``.
    """
    from app.piece_speed import seg_length

    durations = [seg_length(p) for p in parts]  # шкала клипа (скорость куска)
    gaps: list[float | None] = []
    for left, right in zip(parts, parts[1:]):
        gap = float(right["start_sec"]) - float(left["end_sec"])
        gaps.append(gap if gap >= 0 else None)
    return plan_joins(normalize_transition(transition), durations, gaps, jump_joins)


SPEECH_MARGIN_SEC = 0.05


def speech_under_joins(segments: list[dict], transition: object, words: list[dict]) -> dict:
    """Наплыв перехода на речь: где склейка уводит слова под переход и какой длины он не мешал бы.

    Агент стримов: fadeblack ложился на последние слова куска — речь звучала на чёрном.
    Наплыв длиной ``o`` занимает последние ``o`` секунд куска A и первые ``o`` куска B
    (картинка и звук перетекают). ``words`` — слова субтитров «кусками подряд».
    Возвращает ``{joins: [{join, overlap, safe, words_a, words_b, extend_a, extend_b}],
    safe_duration}``: ``safe`` — наплыв, который не задевает речь на этом стыке;
    ``extend_a``/``extend_b`` — на сколько продлить конец A / начало B, чтобы речь ушла из-под
    перехода при текущей длине."""
    overlaps = part_overlaps(segments, transition)
    joins = []
    bound = 0.0
    from app.piece_speed import seg_length

    lengths = [seg_length(s) for s in segments]
    clean = []
    for w in words or []:
        try:
            clean.append((float(w["start"]), float(w["end"]), str(w.get("word") or "").strip()))
        except (KeyError, TypeError, ValueError):
            continue
    for index, overlap in enumerate(overlaps):
        start_a = bound
        bound += lengths[index]
        end_b = bound + lengths[index + 1]
        if overlap <= 0:
            continue
        in_a = [w for w in clean if start_a <= w[0] < bound]
        in_b = [w for w in clean if bound <= w[0] < end_b]
        last_a = max((min(w[1], bound) for w in in_a), default=None)
        first_b = min((w[0] for w in in_b), default=None)
        room_a = bound - last_a if last_a is not None else lengths[index]
        room_b = first_b - bound if first_b is not None else lengths[index + 1]
        safe = max(0.0, min(room_a, room_b) - SPEECH_MARGIN_SEC)
        under_a = [w[2] for w in in_a if w[1] > bound - overlap]
        under_b = [w[2] for w in in_b if w[0] < bound + overlap]
        joins.append({
            "join": index, "overlap": round(overlap, 3), "safe": round(safe, 3),
            "words_a": under_a[-4:], "words_b": under_b[:4],
            "extend_a": round(max(0.0, overlap - room_a + SPEECH_MARGIN_SEC), 2) if under_a else 0.0,
            "extend_b": round(max(0.0, overlap - room_b + SPEECH_MARGIN_SEC), 2) if under_b else 0.0,
        })
    hit = [j for j in joins if j["words_a"] or j["words_b"]]
    return {"joins": joins, "hit": hit,
            "safe_duration": round(min((j["safe"] for j in joins), default=MAX_DURATION), 3)}


def speech_join_warnings(report: dict, transition: object) -> list[str]:
    """Человеческие предупреждения по ``speech_under_joins``."""
    kind = normalize_transition(transition)["type"]
    out = []
    for j in report.get("hit") or []:
        said = " / ".join(x for x in ("«" + " ".join(j["words_a"]) + "»" if j["words_a"] else "",
                                      "«" + " ".join(j["words_b"]) + "»" if j["words_b"] else "") if x)
        fix = []
        if j["safe"] >= MIN_DURATION:
            fix.append(f"короче: duration ≤ {j['safe']:.2f} (или set_transition fit_speech: true)")
        if j["extend_a"]:
            fix.append(f"продли кусок {j['join']} в конце на {j['extend_a']:.2f} с (trim_piece end_sec)")
        if j["extend_b"]:
            fix.append(f"начни кусок {j['join'] + 1} раньше на {j['extend_b']:.2f} с (trim_piece start_sec)")
        out.append(f"переход {kind} {j['overlap']:.2f} с на стыке кусков {j['join']}→{j['join'] + 1} ложится на речь "
                   f"{said} — слова уйдут под переход" + (": " + "; ".join(fix) if fix else ""))
    return out


def join_times(durations: list[float], overlaps: float | list[float]) -> list[float]:
    """Where each join lands on the OUTPUT timeline (middle of the transition)."""
    joins = max(0, len(durations) - 1)
    per_join = [float(overlaps)] * joins if isinstance(overlaps, (int, float)) else list(overlaps)
    times: list[float] = []
    elapsed = 0.0
    eaten = 0.0
    for index in range(joins):
        elapsed += durations[index]
        overlap = per_join[index] if index < len(per_join) else 0.0
        # Каждая предыдущая склейка укоротила таймлайн на свой overlap.
        times.append(elapsed - eaten - overlap / 2)
        eaten += overlap
    return times


# Звук стыка — настоящая запись из пака freesound (tools/fetch_sfx.py).
# Владелец: синтетика (шум + свип) звучала металлически — «убрать нахуй»;
# интерфейсный клик — дёшево, поэтому «щелчок» — механический затвор камеры.
# kind → (файл, громкость, сколько секунд до склейки начинается звук).
JOIN_SFX_FILES: dict[str, tuple[str, float, float]] = {
    "whoosh": ("whoosh-1.ogg", 0.7, 0.22),
    "boom": ("impact-low.ogg", 0.8, 0.03),
    "pop": ("pop.ogg", 0.7, 0.02),
    "click": ("camera-2.ogg", 0.7, 0.0),
}


def _filter_path(path: Path) -> str:
    """Путь для movie/amovie в графе фильтров: прямые слэши, «:» и «'» экранированы."""
    bs = chr(92)  # обратная косая
    text = path.resolve().as_posix()
    return text.replace(bs, bs * 2).replace(":", bs + ":").replace("'", bs + "'")


def _sfx_chain(kind: str, index_label: str) -> tuple[list[str], str, float]:
    """Filter statements making one join sound, its output label and its lead."""
    from app.settings import settings

    name, volume, lead = JOIN_SFX_FILES.get(kind, JOIN_SFX_FILES["click"])
    path = Path(settings.motion_packs_dir) / "freesound" / name
    if not path.exists():
        # Пака нет (локальная разработка без fetch_packs) — тишина, но граф цел.
        return ([f"anullsrc=r=48000:cl=stereo,atrim=0:0.05[{index_label}]"], index_label, 0.0)
    return (
        [f"amovie='{_filter_path(path)}',volume={volume:.2f}[{index_label}]"],
        index_label,
        lead,
    )


def join_picture_filters(
    n: int,
    durations: list[float],
    overlaps: list[float],
    transition: dict,
    width: int = 1080,
    fps: float = 30.0,
    fx_inputs: dict[int, int] | None = None,
    region: dict | None = None,
    jump_joins: list[bool] | None = None,
) -> list[str]:
    """Граф картинки склейки: входы ``[0:v]…[n-1:v]`` → ``[vout]``. Его же читает предпросмотр-трансляция.

    ``jump_joins`` — джамп-каты: по ним склейки частей нумеруются стыками кусков (свои переходы ``joins``).

    ``region`` — ``{x, y, w, h}`` px (``transition_region``): наплыв только в этом прямоугольнике — поверх
    жёсткой склейки посередине перехода кладётся вырезанный из xfade прямоугольник (поля и фон полосы не
    вспыхивают и не уезжают).

    ``fx_inputs`` — склейка → номер входа ffmpeg с готовым окном перехода мувика (``slash``/``panels``/
    ``sparks``, app/transitions_fx_render.py, ровно ``overlap`` секунд целыми кадрами): на такой склейке
    вместо xfade — конец части A до окна, окно, часть B после окна. Остальные склейки — как всегда."""
    fx_inputs = fx_inputs or {}
    filters: list[str] = []
    names = [join_xfade(transition, i, jump_joins) or "fade" for i in range(max(0, n - 1))]
    if n > 1 and any(o > 0 for o in overlaps):
        # Одна шкала времени у всех входов: concat (встык) отдаёт 1/1000000, а
        # сам кусок — 1/15360, и следующий xfade падает «timebase do not match».
        for k in range(n):
            filters.append(f"[{k}:v]settb=AVTB,setpts=PTS-STARTPTS[p{k}]")
        previous = "p0"
        elapsed = durations[0]
        # Motion blur сдвигового перехода (whip): горизонтальный gblur только на окнах сдвиговых xfade.
        shutter = float(transition.get("motion_blur") or 0)
        if not any(names[i] in SLIDE_XFADES and overlaps[i] > 0 and i not in fx_inputs for i in range(n - 1)):
            shutter = 0.0
        windows: list[tuple[float, float, float]] = []
        half = 0.5 / float(fps or 30.0)  # обрезка по середине между кадрами — без дрожи округления
        for k in range(1, n):
            overlap = overlaps[k - 1]
            label = ("vx" if shutter > 0 else "vout") if k == n - 1 else f"v{k}"
            if overlap > 0 and (k - 1) in fx_inputs:
                cut = elapsed - overlap
                filters.append(f"[{previous}]trim=end={cut - half:.4f},setpts=PTS-STARTPTS[fa{k}]")
                filters.append(f"[{fx_inputs[k - 1]}:v]settb=AVTB,setpts=PTS-STARTPTS[fx{k}]")
                filters.append(f"[p{k}]trim=start={overlap - half:.4f},setpts=PTS-STARTPTS[fb{k}]")
                filters.append(f"[fa{k}][fx{k}][fb{k}]concat=n=3:v=1:a=0[{label}]")
                elapsed += durations[k] - overlap
            elif overlap > 0 and region:
                # Переход только в полосе: жёсткая склейка посередине окна (та же длина, что у xfade), сверху —
                # прямоугольник полосы из xfade.
                name = names[k - 1]
                rx, ry, rw, rh = (int(region[key]) for key in ("x", "y", "w", "h"))
                mid = elapsed - overlap / 2
                filters.append(f"[{previous}]split=2[xa{k}][ca{k}]")
                filters.append(f"[p{k}]split=2[xb{k}][cb{k}]")
                filters.append(
                    f"[xa{k}][xb{k}]xfade=transition={name}:duration={overlap:.3f}:offset={elapsed - overlap:.3f},"
                    f"crop={rw}:{rh}:{rx}:{ry}[xr{k}]"
                )
                filters.append(f"[ca{k}]trim=end={mid:.4f},setpts=PTS-STARTPTS[ch{k}]")
                filters.append(f"[cb{k}]trim=start={overlap / 2:.4f},setpts=PTS-STARTPTS[ct{k}]")
                filters.append(f"[ch{k}][ct{k}]concat=n=2:v=1:a=0[cc{k}]")
                filters.append(f"[cc{k}][xr{k}]overlay=x={rx}:y={ry}:eof_action=pass[{label}]")
                if name in SLIDE_XFADES:
                    windows.append((elapsed - overlap, elapsed, overlap))
                elapsed += durations[k] - overlap
            elif overlap > 0:
                # У «frag» и своих переходов стыков вид свой на каждой склейке: без окна-файла — его xfade.
                name = names[k - 1]
                filters.append(
                    f"[{previous}][p{k}]xfade=transition={name}:"
                    f"duration={overlap:.3f}:offset={elapsed - overlap:.3f}[{label}]"
                )
                if name in SLIDE_XFADES:
                    windows.append((elapsed - overlap, elapsed, overlap))
                elapsed += durations[k] - overlap
            else:
                filters.append(f"[{previous}][p{k}]concat=n=2:v=1:a=0[{label}]")
                elapsed += durations[k]
            previous = label
        if shutter > 0:
            sigma = max((whip_blur_sigma(shutter, o, width, fps) for _a, _b, o in windows), default=0.0)
            if windows and sigma > 0.3:
                enable = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b, _o in windows)
                filters.append(f"[vx]gblur=sigma={sigma:.2f}:sigmaV=0:steps=2:enable='{enable}'[vout]")
            else:
                filters.append("[vx]null[vout]")
    else:
        # Метки времени каждого куска — с нуля: после -ss кусок начинается не с 0,
        # и concat оставлял щели (10 кусков — картинка на 0.16 с длиннее звука).
        for k in range(n):
            filters.append(f"[{k}:v]setpts=PTS-STARTPTS[c{k}]")
        inputs = "".join(f"[c{k}]" for k in range(n))
        filters.append(f"{inputs}concat=n={n}:v=1:a=0[vout]")
    return filters


def build_join_args(
    parts: list[Path],
    durations: list[float],
    output_path: Path,
    transition: dict,
    *,
    has_audio: bool,
    gaps: list[float | None] | None = None,
    video_codec: str = "libx264",
    video_bitrate: str = "",
    crf: object = None,
    x264_preset: str = "",
    audio_codec: str = "aac",
    audio_bitrate: str = "",
    jump_joins: list[bool] | None = None,
    jl: dict | None = None,
    width: int = 1080,
    fps: float = 30.0,
    fx_clips: dict[int, Path] | None = None,
    region: dict | None = None,
) -> list[str]:
    """ffmpeg args joining ``parts`` with the given transition settings.

    ``region`` — переход-наплыв только в этом прямоугольнике (px, раскладка «полоса», ``transition_region``).

    ``jump_joins`` — какие склейки это джамп-каты (app/cuts.py): встык, без
    звука стыка и всегда с коротким фейдом звука против щелчка.
    ``jl`` — J/L-склейки (app/audio_edit.py): ``{plan: plan_jl(...), handles: [(часть, "head"|"tail",
    путь)]}`` — звук собирается по плану, ручки звука — дополнительные входы; картинка как всегда.
    ``fx_clips`` — склейка → файл окна перехода мувика (``render_fx_joins``): его длина — целые кадры
    (``fx_frames``), и наплыв этой склейки (картинка и звук) берётся ровно такой же.
    """
    if len(parts) != len(durations) or not parts:
        raise ValueError("parts and durations must be non-empty and the same length")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    n = len(parts)
    overlaps = plan_joins(transition, durations, gaps, jump_joins)
    fx = {int(i): Path(p) for i, p in (fx_clips or {}).items() if 0 <= int(i) < n - 1 and overlaps[int(i)] > 0}
    for i in fx:
        overlaps[i] = fx_frames(overlaps[i], fps) / float(fps or 30.0)

    args = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for part in parts:
        args.extend(["-i", str(part)])
    handle_inputs: dict[tuple[int, str], int] = {}
    for k, side, path in (jl or {}).get("handles") or []:
        handle_inputs[(int(k), str(side))] = n + len(handle_inputs)
        args.extend(["-i", str(path)])
    fx_inputs: dict[int, int] = {}
    for i in sorted(fx):
        fx_inputs[i] = n + len(handle_inputs) + len(fx_inputs)
        args.extend(["-i", str(fx[i])])

    filters = join_picture_filters(n, durations, overlaps, transition, width, fps, fx_inputs, region, jump_joins)

    # ---- sound -----------------------------------------------------------
    audio_label = None
    if has_audio:
        smooth = transition["audio"] == "smooth"
        if jl and jl.get("plan"):
            from app.audio_edit import jl_audio_filters

            filters.extend(jl_audio_filters(n, durations, jl["plan"], handle_inputs, jump_joins, smooth))
        elif smooth and any(o > 0 for o in overlaps):
            # Плавно: кроссфейд под переходом, встык — микрофейд от щелчка.
            # Звук каждого куска — ровно длины его картинки (apad+atrim), иначе
            # склейки копят сдвиг звука относительно картинки.
            for k in range(n):
                filters.append(f"[{k}:a]apad,atrim=end={durations[k]:.3f},asetpts=PTS-STARTPTS[n{k}]")
            previous = "n0"
            for k in range(1, n):
                overlap = overlaps[k - 1]
                label = "amain" if k == n - 1 else f"a{k}"
                if overlap > 0:
                    filters.append(f"[{previous}][n{k}]acrossfade=d={overlap:.3f}:c1=tri:c2=tri[{label}]")
                else:
                    fade = jump_fade(transition) if _is_jump(jump_joins, k - 1) else DECLICK_SEC
                    filters.append(
                        f"[{previous}]afade=t=out:st={max(0.0, _elapsed(durations, overlaps, k) - fade):.3f}:"
                        f"d={fade}[{label}f]"
                    )
                    filters.append(f"[n{k}]afade=t=in:st=0:d={fade}[{label}i]")
                    filters.append(f"[{label}f][{label}i]concat=n=2:v=0:a=1[{label}]")
                previous = label
        else:
            # Резко: режем звук ровно посередине перехода (или на стыке).
            declick = smooth
            pieces = []
            for k in range(n):
                left = overlaps[k - 1] / 2 if k > 0 else 0.0
                right = overlaps[k] / 2 if k < n - 1 else 0.0
                start, end = left, durations[k] - right
                # apad: звук куска бывает короче картинки — добиваем тишиной до её
                # длины, иначе каждая склейка сдвигала звук раньше картинки.
                chain = f"[{k}:a]apad,atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS"
                length = max(0.0, end - start)
                jump_in = k > 0 and _is_jump(jump_joins, k - 1)
                jump_out = k < n - 1 and _is_jump(jump_joins, k)
                if k > 0 and (declick or jump_in):
                    fade = jump_fade(transition) if jump_in else DECLICK_SEC
                    chain += f",afade=t=in:st=0:d={fade}"
                if k < n - 1 and (declick or jump_out):
                    fade = jump_fade(transition) if jump_out else DECLICK_SEC
                    if length > fade:
                        chain += f",afade=t=out:st={length - fade:.3f}:d={fade}"
                pieces.append(f"{chain}[p{k}]")
            filters.extend(pieces)
            filters.append("".join(f"[p{k}]" for k in range(n)) + f"concat=n={n}:v=0:a=1[amain]")
        audio_label = "amain"

        sfx_joins = [i for i in range(n - 1) if not _is_jump(jump_joins, i)]
        if transition["sfx"] != "none" and sfx_joins and transition["sfx_volume"] > 0:
            times = join_times(durations, overlaps)
            delayed = []
            for i, t in enumerate(times):
                if i not in sfx_joins:
                    continue  # джамп-кат — не смена сцены, звук стыка не нужен
                chains, label, lead = _sfx_chain(transition["sfx"], f"x{i}")
                filters.extend(chains)
                ms = max(0, int(round((t - lead) * 1000)))
                filters.append(
                    f"[{label}]volume={transition['sfx_volume']:.3f},"
                    f"aformat=sample_rates=48000:channel_layouts=stereo,adelay={ms}|{ms}[sd{i}]"
                )
                delayed.append(f"[sd{i}]")
            filters.append(
                "[amain]aformat=sample_rates=48000:channel_layouts=stereo[am];"
                f"[am]{''.join(delayed)}amix=inputs={len(delayed) + 1}:duration=first:normalize=0[aout]"
            )
            audio_label = "aout"

    args.extend(["-filter_complex", ";".join(filters), "-map", "[vout]"])
    if audio_label:
        args.extend(["-map", f"[{audio_label}]", "-c:a", audio_codec or "aac"])
        if audio_bitrate:
            args.extend(["-b:a", audio_bitrate])
    else:
        args.append("-an")
    args.extend(["-c:v", video_codec or "libx264"])
    if video_bitrate:
        args.extend(["-b:v", video_bitrate])
    if x264_preset:
        args.extend(["-preset", x264_preset])
    if crf is not None:
        args.extend(["-crf", str(crf)])
    args.extend(["-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output_path)])
    return args


def _elapsed(durations: list[float], overlaps: list[float], upto: int) -> float:
    """Длина выходного таймлайна до начала части ``upto``."""
    return sum(durations[:upto]) - sum(overlaps[:upto])


def transition_options() -> dict:
    """What the UI offers — one source of truth for labels."""
    return {
        # group gl — шейдерные (редактор кладёт их отдельной группой списка).
        "types": [{"key": k, "label": v[0], **({"group": "gl"} if k in GL_KINDS else {})}
                  for k, v in TRANSITIONS.items()],
        "audio": [{"key": k, "label": v} for k, v in AUDIO_MODES.items()],
        "sfx": [{"key": k, "label": v} for k, v in SFX_KINDS.items()],
        # Раскладка «полоса» (meme): где идёт переход-наплыв.
        "scopes": [{"key": "band", "label": "в полосе видео"}, {"key": "frame", "label": "во весь кадр"}],
        "snap": dict(SNAP_DURATIONS),
        "default": dict(DEFAULT_TRANSITION),
        # Переходы мувика: своя длина по умолчанию; у «frag» длина у каждого вида своя (ползунка нет).
        "fx": {"durations": dict(FX_DURATIONS), "min": FX_MIN_DURATION, "max": FX_MAX_DURATION,
               "color": FX_DEFAULT_COLOR, "frag_pattern": list(FRAG_PATTERN), "fixed": ["frag"],
               # Переходы склеек кадрами: коридор длины, направление (хлыст, заливка), цвет заливки.
               "ranges": {k: list(v) for k, v in FX_RANGES.items()}, "directions": list(DIRECTIONS),
               "directional": ["whippan", "colorfill", *GL_DIRECTIONAL], "fill_color": DEFAULT_ACCENT,
               "gl": list(GL_KINDS)},
    }
