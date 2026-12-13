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

``at`` числом — время (как ``t``), списком — точка мира (как у ``impacts``). Ошибки — ``SceneSpecError`` с полем,
которое надо поправить; мягкие замечания — в список предупреждений.
"""

from __future__ import annotations

import math
import re
from typing import Any

CEL_FX_TYPES = ("impact", "speedlines", "dust", "swirl", "sparkle", "smoke_ring", "explosion")
GROUND_FX = {"dust", "smoke_ring", "explosion"}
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


def validate_fx(fx: Any, *, duration: float, chars: set[str], warnings: list[str]) -> None:
    if not isinstance(fx, list):
        raise _err("animation.fx: нужен список эффектов")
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
        screen = f["type"] == "speedlines" and f.get("mode", "radial") == "radial"
        if not screen and f.get("pos") is None and not isinstance(at, list) and f.get("char") is None:
            raise _err(f"{name}: где — pos [x, y, z] или char (герой, кость bone)")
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


def validate_animation(anim: Any, *, duration: float, chars: set[str], warnings: list[str]) -> None:
    """Блок ``animation``: общие поля + fx / autoFx / lineOfAction (остальное проверяет движок)."""
    if anim is None:
        return
    if not isinstance(anim, dict):
        raise _err("animation: объект слоя принципов анимации")
    _opt(anim, "fps", "animation", 1, 120)
    _opt(anim, "on", "animation", 1, 4)
    if anim.get("fx") is not None:
        validate_fx(anim["fx"], duration=duration, chars=chars, warnings=warnings)
    if anim.get("autoFx") is not None:
        validate_auto_fx(anim["autoFx"])
    if anim.get("lineOfAction") is not None:
        validate_line_of_action(anim["lineOfAction"], duration=duration, chars=chars, warnings=warnings)
