"""Проверка блока ``animation`` сцены scene3d — рисованные 2D-эффекты (``fx``, ``autoFx``) и линия действия
(``lineOfAction``). Движок: node/scene3d/src/anim/celfx_shapes.ts, celfx.ts, loa.ts.

    "animation": {
      "fps": 30, "on": 2,
      "fx": [{"type": "impact", "at": 1.2, "char": "hero", "bone": "spine_03", "scale": 0.8},
             {"type": "explosion", "t": 3.4, "pos": [2, 0, -7], "scale": 5, "shake": 0.03, "flash": 0.4},
             {"type": "speedlines", "mode": "radial", "t": 2.5}],
      "autoFx": {"land": true, "hit": true, "dash": false},
      "lineOfAction": {"exaggeration": 0.6, "auto": true, "keys": [{"t": 1.2, "hold": 0.3}], "debug": false}
    }

``at`` числом — время (как ``t``), списком — точка мира (как у ``impacts``). Зацикленные ``fire`` / ``smoke_column``
(celfx_fire.ts): ``duration`` (без — до конца сцены), ``grow``/``fade`` (с), ``dir`` [ветер, 1]; где — ещё ``obj`` (id
объекта сцены). Свет эффекта ``light`` (celfx_light.ts): по умолчанию у explosion и fire, ``false`` — выкл., объект —
``{intensity, color, radius, decay, lift, offset, flicker, spill, halo, shadow}``.

Позы лица крупных планов (anim/face.ts, toy_face.ts): ``animation.characters[id].face`` или ``characters[i].anim.face`` —
``[{at, pose: shock|skeptic|grin|rage|deadpan|neutral, hold?}]`` (``validate_face_keys``); огонь кустами — ``clumps`` 1..6.

«Плёнка» постобработки (``environment.post.look``, post_vhs.ts) — ``validate_post_look``: ``"vhs" | "camcorder"`` или
``{preset, strength, …поправки}``, сила ``lookStrength`` 0..1.5.

Ошибки — ``SceneSpecError`` с полем, которое надо поправить; мягкие замечания — в список предупреждений.
"""

from __future__ import annotations

import math
import re
from typing import Any

CEL_FX_TYPES = ("impact", "speedlines", "dust", "swirl", "sparkle", "smoke_ring", "explosion", "fire", "smoke_column")
GROUND_FX = {"dust", "smoke_ring", "explosion", "fire", "smoke_column"}
LOOP_FX = {"fire", "smoke_column"}
LIGHT_DEFAULT_ON = {"explosion", "fire"}
LOOK_PRESETS = ("vhs", "camcorder")
LOOK_PARAMS = {"blur": (0, 20), "bleed": (0, 30), "chroma": (-20, 20), "scan": (0, 1), "jitter": (0, 20), "band": (0, 1),
               "grain": (0, 1), "vignette": (0, 1), "lift": (0, 0.3), "saturation": (0, 2), "warm": (-1, 1), "rolloff": (0, 1)}
LIGHT_FIELDS = {"intensity", "color", "radius", "decay", "lift", "offset", "flicker", "spill", "halo", "shadow"}
FACE_POSES = ("neutral", "shock", "skeptic", "grin", "rage", "deadpan")
LOA_LEAD = {"head", "hand_l", "hand_r"}
LOA_BASE = {"foot_l", "foot_r"}
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _err(msg: str) -> Exception:
    from app.scene3d import SceneSpecError

    return SceneSpecError(msg)


def _num(v: Any, name: str, lo: float | None = None, hi: float | None = None) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        raise _err(f"{name}: нужно число, а не {v!r}")
    v = float(v)
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise _err(f"{name}: {v:g} вне [{lo:g}; {hi:g}]")
    return v


def _vec(v: Any, name: str, n: tuple[int, ...] = (3,)) -> list[float]:
    if not isinstance(v, list) or len(v) not in n:
        raise _err(f"{name}: нужен список из {'/'.join(map(str, n))} чисел")
    return [_num(x, f"{name}[{i}]") for i, x in enumerate(v)]


def _opt(d: dict, key: str, name: str, lo: float, hi: float) -> None:
    if d.get(key) is not None:
        _num(d[key], f"{name}.{key}", lo, hi)


def fx_start(f: dict) -> float | None:
    """Время эффекта: ``at`` числом или ``t``."""
    at = f.get("at")
    if isinstance(at, (int, float)) and not isinstance(at, bool):
        return float(at)
    t = f.get("t")
    return float(t) if isinstance(t, (int, float)) and not isinstance(t, bool) else None


def validate_fx_light(v: Any, name: str, ftype: str, warnings: list[str]) -> bool:
    """``light`` эффекта; True — свет будет (для подсчёта теней)."""
    if v is None:
        return ftype in LIGHT_DEFAULT_ON
    if isinstance(v, bool):
        return v
    if not isinstance(v, dict):
        raise _err(f"{name}.light: true | false | {{intensity, color, radius, …}}")
    for k in v:
        if k not in LIGHT_FIELDS:
            raise _err(f"{name}.light.{k}: поля {', '.join(sorted(LIGHT_FIELDS))}")
    _opt(v, "intensity", f"{name}.light", 0, 10000)
    _opt(v, "radius", f"{name}.light", 0, 500)
    _opt(v, "decay", f"{name}.light", 0, 4)
    _opt(v, "lift", f"{name}.light", -3, 3)
    _opt(v, "flicker", f"{name}.light", 0, 1)
    _opt(v, "spill", f"{name}.light", 0, 3)
    if v.get("color") is not None and (not isinstance(v["color"], str) or not _HEX.match(v["color"])):
        raise _err(f"{name}.light.color: цвет #rrggbb")
    if v.get("offset") is not None:
        _vec(v["offset"], f"{name}.light.offset")
    halo = v.get("halo")
    if halo is not None and not isinstance(halo, bool):
        _num(halo, f"{name}.light.halo", 0, 6)
    if v.get("shadow") is not None and not isinstance(v["shadow"], bool):
        raise _err(f"{name}.light.shadow: true | false")
    return True


def validate_fx(fx: Any, *, duration: float, chars: set[str], warnings: list[str], objects: set[str] | None = None) -> None:
    if not isinstance(fx, list):
        raise _err("animation.fx: нужен список эффектов")
    shadows = 0
    for i, f in enumerate(fx):
        name = f"animation.fx[{i}]"
        if not isinstance(f, dict):
            raise _err(f"{name}: эффект — объект {{type, t, …}}")
        if f.get("type") not in CEL_FX_TYPES:
            raise _err(f"{name}.type: одно из {', '.join(CEL_FX_TYPES)}")
        at = f.get("at")
        if isinstance(at, list):
            _vec(at, f"{name}.at")
            if f.get("t") is None:
                raise _err(f"{name}: at — точка, нужно ещё время t")
        t = fx_start(f)
        if t is None:
            raise _err(f"{name}: нужно время — t или at (секунды)")
        _num(t, f"{name}.t", 0, duration)
        if f.get("pos") is not None:
            _vec(f["pos"], f"{name}.pos")
        if f.get("offset") is not None:
            _vec(f["offset"], f"{name}.offset")
        if f.get("char") is not None and f["char"] not in chars:
            raise _err(f"{name}.char: нет персонажа «{f['char']}»")
        if f.get("bone") is not None and not isinstance(f["bone"], str):
            raise _err(f"{name}.bone: имя кости строкой")
        if f.get("obj") is not None:
            if not isinstance(f["obj"], str):
                raise _err(f"{name}.obj: id объекта строкой")
            if objects is not None and f["obj"] not in objects:
                raise _err(f"{name}.obj: нет объекта «{f['obj']}»")
        screen = f["type"] == "speedlines" and f.get("mode", "radial") == "radial"
        if not screen and f.get("pos") is None and not isinstance(at, list) and f.get("char") is None and f.get("obj") is None:
            raise _err(f"{name}: где — pos [x, y, z], obj (объект сцены) или char (герой, кость bone)")
        loop = f["type"] in LOOP_FX
        for k in ("duration", "grow", "fade", "loop"):
            if f.get(k) is not None and not loop:
                raise _err(f"{name}.{k}: только у зацикленных (fire, smoke_column)")
        _opt(f, "duration", name, 0.05, 3600)
        _opt(f, "grow", name, 0, 30)
        _opt(f, "fade", name, 0, 30)
        if f.get("loop") is not None and not isinstance(f["loop"], bool):
            raise _err(f"{name}.loop: true | false")
        if loop and f.get("duration") is not None and t + float(f["duration"]) > duration + 1e-6:
            warnings.append(f"{name}: {f['type']} горит дольше сцены — обрежется на {duration:g} с")
        lit = validate_fx_light(f.get("light"), name, f["type"], warnings)
        if f.get("light") and screen:
            raise _err(f"{name}.light: у фокус-линий нет точки — свет не к чему привязать")
        if lit and isinstance(f.get("light"), dict) and f["light"].get("shadow"):
            shadows += 1
        if f.get("mode") is not None:
            if f["type"] != "speedlines" or f["mode"] not in ("radial", "parallel"):
                raise _err(f"{name}.mode: только у speedlines — radial | parallel")
        if f.get("dir") is not None:
            _vec(f["dir"], f"{name}.dir", (2,))
        _opt(f, "scale", name, 0.02, 60)
        _opt(f, "on", name, 1, 4)
        _opt(f, "drawings", name, 2, 40)
        _opt(f, "hold", name, 0, 30)
        _opt(f, "density", name, 0.1, 4)
        if f.get("clumps") is not None:
            if f["type"] != "fire":
                raise _err(f"{name}.clumps: только у fire (кусты пламени)")
            if isinstance(f["clumps"], bool) or not isinstance(f["clumps"], int) or not 1 <= f["clumps"] <= 6:
                raise _err(f"{name}.clumps: целое 1..6")
        _opt(f, "shake", name, 0, 0.5)
        _opt(f, "flash", name, 0, 1)
        _opt(f, "seed", name, -1e9, 1e9)
        cols = f.get("colors")
        if cols is not None:
            if not isinstance(cols, dict):
                raise _err(f"{name}.colors: объект {{fill, light, shade, ink, rim, core}}")
            for k, v in cols.items():
                if k not in {"fill", "light", "shade", "ink", "rim", "core"} or not isinstance(v, str) or not _HEX.match(v):
                    raise _err(f"{name}.colors.{k}: цвет #rrggbb (fill, light, shade, ink, rim, core)")
        if f["type"] in GROUND_FX and f.get("bone"):
            warnings.append(f"{name}: {f['type']} стоит на земле — кость {f['bone']} берётся только для следящих эффектов")
        if f.get("on") is not None and float(f["on"]) == 1:
            warnings.append(f"{name}: on 1 — рисунок меняется каждый кадр, «на двойках» (2) читается рисованнее")
    if shadows > 1:
        warnings.append(f"animation.fx: тени у {shadows} светов эффектов — тень даёт только первый (point-тень — 6 проходов сцены)")


def validate_post_look(post: Any) -> None:
    """``environment.post.look`` / ``lookStrength`` — «плёнка» последним проходом (post_vhs.ts)."""
    if not isinstance(post, dict):
        return
    _opt(post, "lookStrength", "environment.post", 0, 1.5)
    look = post.get("look")
    if look is None or look is False:
        return
    name = "environment.post.look"
    if isinstance(look, str):
        if look not in LOOK_PRESETS:
            raise _err(f"{name}: {' | '.join(LOOK_PRESETS)}")
        return
    if not isinstance(look, dict):
        raise _err(f"{name}: имя пресета ({' | '.join(LOOK_PRESETS)}) или {{preset, strength, …}}")
    if look.get("preset") is not None and look["preset"] not in LOOK_PRESETS:
        raise _err(f"{name}.preset: {' | '.join(LOOK_PRESETS)}")
    _opt(look, "strength", name, 0, 1.5)
    for k, v in look.items():
        if k in ("preset", "strength"):
            continue
        if k not in LOOK_PARAMS:
            raise _err(f"{name}.{k}: поля preset, strength, {', '.join(LOOK_PARAMS)}")
        lo, hi = LOOK_PARAMS[k]
        _num(v, f"{name}.{k}", lo, hi)


def validate_auto_fx(v: Any) -> None:
    if isinstance(v, bool):
        return
    if not isinstance(v, dict):
        raise _err("animation.autoFx: true | {land, hit, dash}")
    for k, x in v.items():
        if k not in ("land", "hit", "dash"):
            raise _err(f"animation.autoFx.{k}: только land (пыль), hit (звезда удара), dash (полосы)")
        if not isinstance(x, (bool, dict)):
            raise _err(f"animation.autoFx.{k}: true/false или поля эффекта")


def validate_line_of_action(v: Any, *, duration: float, chars: set[str], warnings: list[str]) -> None:
    name = "animation.lineOfAction"
    if not isinstance(v, dict):
        raise _err(f"{name}: объект {{exaggeration, keys, auto, debug}}")
    _opt(v, "exaggeration", name, 0, 1.5)
    _opt(v, "maxDeg", name, 0, 90)
    _opt(v, "ramp", name, 0, 2)
    _opt(v, "stiff", name, 0, 1)
    if v.get("shape") is not None and v["shape"] not in ("C", "S"):
        raise _err(f"{name}.shape: C | S")
    if v.get("dir") is not None and v["dir"] not in (1, -1):
        raise _err(f"{name}.dir: 1 | -1")
    if v.get("lead") is not None and v["lead"] not in LOA_LEAD:
        raise _err(f"{name}.lead: {' | '.join(sorted(LOA_LEAD))}")
    if v.get("base") is not None and v["base"] not in LOA_BASE:
        raise _err(f"{name}.base: {' | '.join(sorted(LOA_BASE))}")
    for k in ("auto", "always", "debug"):
        if v.get(k) is not None and not isinstance(v[k], bool):
            raise _err(f"{name}.{k}: true | false")
    for c in v.get("chars") or []:
        if c not in chars:
            raise _err(f"{name}.chars: нет персонажа «{c}»")
    keys = v.get("keys")
    if keys is not None:
        if not isinstance(keys, list):
            raise _err(f"{name}.keys: список ключевых поз [{{t, hold}}]")
        for i, k in enumerate(keys):
            kn = f"{name}.keys[{i}]"
            if not isinstance(k, dict):
                raise _err(f"{kn}: объект {{t, hold, exaggeration, shape, dir}}")
            _num(k.get("t"), f"{kn}.t", 0, duration)
            _opt(k, "hold", kn, 0, duration)
            _opt(k, "exaggeration", kn, 0, 1.5)
            if k.get("shape") is not None and k["shape"] not in ("C", "S"):
                raise _err(f"{kn}.shape: C | S")
            if k.get("dir") is not None and k["dir"] not in (1, -1):
                raise _err(f"{kn}.dir: 1 | -1")
            if k.get("char") is not None and k["char"] not in chars:
                raise _err(f"{kn}.char: нет персонажа «{k['char']}»")
    if (v.get("exaggeration") or 0) > 0 and not keys and not v.get("auto") and not v.get("always"):
        warnings.append(f"{name}: exaggeration без ключевых поз (keys, auto или always) — поза только мерится")
    if v.get("debug"):
        warnings.append(f"{name}.debug: линия действия будет нарисована на кадрах (только для проверки)")


def validate_face_keys(keys: Any, name: str, *, duration: float, warnings: list[str]) -> None:
    """Ключи поз лица ``[{at, pose, hold?}]``: время в сцене, поза из FACE_POSES, hold > 0; по возрастанию at."""
    if not isinstance(keys, list):
        raise _err(f"{name}: список ключей {{at, pose, hold?}}")
    prev = -math.inf
    for i, k in enumerate(keys):
        kn = f"{name}[{i}]"
        if not isinstance(k, dict):
            raise _err(f"{kn}: объект {{at, pose, hold?}}")
        extra = set(k) - {"at", "pose", "hold"}
        if extra:
            raise _err(f"{kn}: лишние поля {sorted(extra)} (есть at, pose, hold)")
        at = _num(k.get("at"), f"{kn}.at", 0, 1e6)
        if k.get("pose") not in FACE_POSES:
            raise _err(f"{kn}.pose: одно из {', '.join(FACE_POSES)}")
        if k.get("hold") is not None:
            _num(k["hold"], f"{kn}.hold", 0.1, 600)
        if at < prev:
            raise _err(f"{kn}.at: ключи лица — по возрастанию времени")
        if at > duration:
            warnings.append(f"{kn}: поза лица после конца сцены ({at:g} > {duration:g} с) — не видна")
        if at - prev < 0.2:
            warnings.append(f"{kn}: позы лица чаще 0.2 с — смена на двойках не успеет дойти до позы (3 рисунка по 2 кадра)")
        prev = at


def validate_animation(anim: Any, *, duration: float, chars: set[str], warnings: list[str], objects: set[str] | None = None) -> None:
    """Блок ``animation``: общие поля + fx / autoFx / lineOfAction (остальное проверяет движок)."""
    if anim is None:
        return
    if not isinstance(anim, dict):
        raise _err("animation: объект слоя принципов анимации")
    _opt(anim, "fps", "animation", 1, 120)
    _opt(anim, "on", "animation", 1, 4)
    if anim.get("fx") is not None:
        validate_fx(anim["fx"], duration=duration, chars=chars, warnings=warnings, objects=objects)
    if anim.get("autoFx") is not None:
        validate_auto_fx(anim["autoFx"])
    if anim.get("lineOfAction") is not None:
        validate_line_of_action(anim["lineOfAction"], duration=duration, chars=chars, warnings=warnings)
    per = anim.get("characters")
    if per is not None:
        if not isinstance(per, dict):
            raise _err("animation.characters: объект {id героя: настройки}")
        for cid, a in per.items():
            if cid not in chars:
                warnings.append(f"animation.characters.{cid}: нет такого героя — настройки не применятся")
            if isinstance(a, dict) and a.get("face") is not None:
                validate_face_keys(a["face"], f"animation.characters.{cid}.face", duration=duration, warnings=warnings)
