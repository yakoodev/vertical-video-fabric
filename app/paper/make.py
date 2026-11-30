"""Один вход для всех видов бумажных ассетов: ``make(kind, params, source, mask)`` → RGBA (или кадры шагов).

Его зовут инструмент ``make_paper_asset`` (app/paper_tools.py) и скрипт образцов (tools/paper_samples.py).
Умолчания берутся из пресета (app/paper/presets.py), явные параметры главнее. Всё детерминированно по ``seed``.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image

from app.paper import scissors as C
from app.paper import pieces as P
from app.paper import steps as ST
from app.paper import textures as T
from app.paper.core import MAX_SIDE, clamp_size, fit_side, rotate_rgba, to_rgba, trim_alpha
from app.paper.presets import get_preset

KINDS = ("cutout", "torn", "paper", "tape", "stamp", "halftone", "old_photo", "newspaper")
NEEDS_SOURCE = ("halftone", "old_photo")
KIND_NAMES = {"cutout": "вырезка", "torn": "рваный обрывок", "paper": "бумага", "tape": "лента",
              "stamp": "штамп", "halftone": "растр", "old_photo": "старое фото", "newspaper": "газета"}
DEFAULT_SHADOW = {"cutout": True, "torn": True, "newspaper": True}


class PaperError(ValueError):
    """Плохие параметры ассета (сообщение — владельцу и агенту)."""


def _num(params: dict, key: str, default: float, lo: float, hi: float) -> float:
    try:
        value = float(params.get(key, default))
    except (TypeError, ValueError):
        value = float(default)
    if value != value:  # NaN
        value = float(default)
    return min(hi, max(lo, value))


def _int(params: dict, key: str, default: int, lo: int, hi: int) -> int:
    return int(round(_num(params, key, default, lo, hi)))


def _bool(params: dict, key: str, default: bool) -> bool:
    value = params.get(key, default)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "да")
    return bool(value)


def _mask_channel(mask: np.ndarray) -> np.ndarray:
    """Маска из картинки: серая — как есть; с прозрачностью — альфа; иначе яркость (белое — объект)."""
    if mask.ndim == 2:
        return mask
    if mask.shape[2] == 4 and mask[..., 3].min() < 250:
        return mask[..., 3]
    return mask[..., :3].mean(-1)


def _source_alpha(source: np.ndarray, mask: np.ndarray | None) -> np.ndarray:
    """Альфа вырезки: маска (если дана) → своя прозрачность картинки → фон по цвету рамки."""
    src = source.copy()
    if mask is not None:
        m = _mask_channel(mask)
        if m.shape != src.shape[:2]:
            m = np.asarray(Image.fromarray(m.astype(np.uint8)).resize((src.shape[1], src.shape[0]), Image.BILINEAR))
        src[..., 3] = np.minimum(src[..., 3], m.astype(np.uint8))
    elif src[..., 3].min() >= 250:
        src[..., 3] = C.key_background(src)
    return src


def _fill_for(params: dict, preset: dict, h: int, w: int, seed: int) -> tuple[str, np.ndarray | None]:
    fill = str(params.get("fill") or params.get("color") or preset["accent"])
    if fill in T.PAPERS:
        return preset["ink"], T.paper(w, h, fill, seed)
    return fill, None


def _cutout(params: dict, preset: dict, seed: int, source: np.ndarray | None, mask: np.ndarray | None) -> np.ndarray:
    if source is not None:
        obj = _source_alpha(source, mask)
        if _bool(params, "halftone", False):
            ht = preset["halftone"]
            obj = P.halftone(obj, lpi=_num(params, "lpi", ht["lpi"], 10, 120), angle=_num(params, "angle", ht["angle"],
                             -90, 90), ink=preset["ink"], paper_color="#f4efe2", duotone=params.get("duotone"))
    elif params.get("text"):
        size = _int(params, "size", 180, 24, 900)
        m = C.text_mask(str(params["text"])[:60], size, str(params.get("font") or "Oswald"),
                        _int(params, "weight", 700, 100, 900), pad=2)
        color, tex = _fill_for(params, preset, *m.shape, seed)
        obj = C.fill_mask(m, color, tex)
    else:
        shape = str(params.get("shape") or "circle")
        if shape not in C.SHAPES:
            raise PaperError(f"shape — одна из: {', '.join(C.SHAPES)}")
        w, h = clamp_size(params.get("width", 480), params.get("height", params.get("width", 480)), MAX_SIDE - 64)
        m = C.shape_mask(shape, w, h, seed)
        color, tex = _fill_for(params, preset, h, w, seed)
        obj = C.fill_mask(m, color, tex)
    return C.cutout(obj, border=_num(params, "border", preset["border"], 0, 24),
                    border_color=str(params.get("border_color") or "#ffffff"),
                    scissor=_bool(params, "scissor", False), min_border=_num(params, "min_border", 3, 1, 12),
                    scissor_tol=_num(params, "scissor_tol", 6, 1, 30), scissor_jitter=_num(params, "jitter", 2, 0, 8),
                    cut_line=_bool(params, "cut_line", False), seed=seed)


def _sized(params: dict, w: int, h: int) -> tuple[int, int]:
    return clamp_size(params.get("width", w), params.get("height", h))


def make(kind: str, params: dict | None = None, source: np.ndarray | None = None,
         mask: np.ndarray | None = None) -> dict[str, Any]:
    """Нарисовать ассет: ``{image: RGBA}`` или ``{frames: [RGBA…], image: последний}`` при ``params.stages``.

    ``source`` / ``mask`` — RGBA/L numpy входной картинки (вырезка, обрывок, растр, старое фото)."""
    params = dict(params or {})
    kind = str(kind or "").strip().lower()
    if kind not in KINDS:
        raise PaperError(f"kind — один из: {', '.join(KINDS)}")
    try:
        preset = get_preset(params.get("preset"))
    except KeyError as exc:
        raise PaperError(str(exc).strip("'\"")) from exc
    seed = _int(params, "seed", 1, 0, 2**31 - 1)
    if kind in NEEDS_SOURCE and source is None:
        raise PaperError(f"для «{KIND_NAMES[kind]}» нужна картинка: asset_id")
    if source is not None:
        source = to_rgba(source)
        if max(source.shape[:2]) > MAX_SIDE:
            source = np.asarray(fit_side(Image.fromarray(source, "RGBA")), np.uint8).copy()
    accent = str(params.get("color") or preset["accent"])
    if kind == "paper":
        w, h = _sized(params, 1080, 1920)
        img = T.paper(w, h, str(params.get("paper") or preset["paper"]), seed, params.get("tint"))
    elif kind == "cutout":
        img = _cutout(params, preset, seed, source, mask)
    elif kind == "torn":
        if source is not None:
            content = source
        else:
            w, h = _sized(params, 720, 520)
            content = T.paper(w, h, str(params.get("paper") or preset["paper"]), seed, params.get("tint"))
        img = T.torn_piece(content, depth=_num(params, "depth", 10, 2, 40), seed=seed,
                           sides=str(params.get("sides") or "tblr"),
                           fibre=(_num(params, "fibre_min", 5, 2, 12), _num(params, "fibre_max", 8, 3, 16)),
                           fibre_share=_num(params, "fibre_share", 0.5, 0, 1))
    elif kind == "tape":
        tp = preset["tape"]
        w, h = _sized(params, 360, 90)
        img = P.tape(w, h, str(params.get("color") or tp["color"]), _num(params, "opacity", tp["opacity"], 0.1, 1),
                     seed, str(params.get("pattern") or tp["pattern"]), params.get("pattern_color"))
    elif kind == "stamp":
        st = preset["stamp"]
        shape = params.get("shape")
        if shape and shape not in C.SHAPES:
            raise PaperError(f"shape — одна из: {', '.join(C.SHAPES)}")
        img = P.stamp(str(params.get("text") or "АРХИВ")[:40], _int(params, "size", 420, 64, 2000), accent, seed,
                      str(params.get("frame") or st["frame"]), shape, str(params.get("font") or st["family"]),
                      str(params.get("sub") or "")[:40], _num(params, "ink", 0.85, 0.2, 1))
    elif kind == "halftone":
        ht = preset["halftone"]
        img = P.halftone(source, lpi=_num(params, "lpi", ht["lpi"], 10, 120), dpi=_num(params, "dpi", 300, 72, 600),
                         angle=_num(params, "angle", ht["angle"], -90, 90), ink=str(params.get("ink") or preset["ink"]),
                         paper_color=str(params.get("paper_color") or "#f1e9d6"), duotone=params.get("duotone"),
                         contrast=_num(params, "contrast", 1.15, 0.5, 2.5))
    elif kind == "old_photo":
        img = P.old_photo(source, seed, emboss=_num(params, "emboss", 0.55, 0, 2), sepia=_num(params, "sepia", 0.9, 0, 1),
                          scratches=_int(params, "scratches", 14, 0, 80), vignette=_num(params, "vignette", 0.45, 0, 1),
                          grain=_num(params, "grain", 0.07, 0, 0.3), fade=_num(params, "fade", 0.12, 0, 0.4),
                          frame=_int(params, "frame", 0, 0, 120))
    else:  # newspaper
        w, h = _sized(params, 760, 1100)
        img = P.newspaper(w, h, str(params.get("text") or params.get("headline") or "ГОРОД, КОТОРЫЙ ИСЧЕЗ")[:120],
                          _int(params, "columns", 2, 1, 4), seed,
                          str(params.get("font") or preset["headline_font"]), str(params.get("sub") or "")[:120],
                          _bool(params, "photo", True), str(params.get("ink") or preset["ink"]))
        if _bool(params, "torn", True):
            img = T.torn_piece(img, depth=_num(params, "depth", 9, 2, 40), seed=seed,
                               sides=str(params.get("sides") or "tb"), fibre_share=_num(params, "fibre_share", 0.5, 0, 1))
    rot = _num(params, "rotate", 0, -45, 45)
    if rot:
        img = rotate_rgba(img, rot)
    shadow = params.get("shadow", DEFAULT_SHADOW.get(kind, False))
    if shadow:
        sh = {**preset["shadow"], **(shadow if isinstance(shadow, dict) else {})}
        img = C.drop_shadow(img, int(_num(sh, "dx", 6, -40, 40)), int(_num(sh, "dy", 8, -40, 40)),
                            _num(sh, "sigma", 9, 0, 40), _num(sh, "opacity", 0.34, 0, 1),
                            str(sh.get("color") or "#22180c"))
    if kind != "paper":
        img = trim_alpha(img, pad=2)
    if max(img.shape[:2]) > MAX_SIDE:
        img = np.asarray(fit_side(Image.fromarray(img, "RGBA")), np.uint8).copy()
    out: dict[str, Any] = {"image": img, "kind": kind, "preset": preset["id"], "seed": seed,
                           "width": int(img.shape[1]), "height": int(img.shape[0]), "accent": accent}
    stg = params.get("stages")
    if stg:
        cfg = stg if isinstance(stg, dict) else {"frames": stg if isinstance(stg, int) and stg > 1 else 12}
        mode = str(cfg.get("mode") or "wipe")
        if mode not in ST.MODES:
            raise PaperError(f"stages.mode — один из: {', '.join(ST.MODES)}")
        frames = ST.stages(img, _int(cfg, "frames", 12, 2, ST.MAX_FRAMES), mode, seed, str(cfg.get("direction") or "left"))
        out.update({"frames": frames, "frame_ms": _int(cfg, "frame_ms", ST.FRAME_MS, 20, 1000), "mode": mode})
    return out
