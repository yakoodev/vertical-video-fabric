"""Музыка под голосом: способ ducking и компрессор sidechain (идея vox-explainer-skill, MIT; docs/NOTICE-motion.md).

Способы (``render_settings.mix.duck_mode``):

* нет поля — как было: мягкий sidechain рендера (``render_music._music_sidechain``, глубина ``duck_amount``) и
  ручные отрезки ``audio.music_duck``; ``mix.sidechain false`` — без мягкого sidechain;
* ``spans`` — ducking по фразам: отрезки громкости под речью (так делает ``auto_mix`` по умолчанию);
* ``sidechain`` — компрессор ffmpeg ``sidechaincompress``: музыку давит сам голос клипа, без отрезков. Ручки
  ``mix.sidechain_params``: ``threshold_db`` (порог по голосу, −26 дБ), ``ratio`` (6), ``attack_ms`` (20),
  ``release_ms`` (300), ``knee`` (2.8), ``makeup`` (1 — без подъёма). Компрессор ловит и паузы короче фразы,
  отпускает музыку сразу после слова — живее отрезков, но глубина зависит от громкости голоса.

Ключ компрессора — звук клипа до музыки (голос, звуки слоёв, исходник), тот же ``[0:a]``, что у мягкого sidechain.
"""

from __future__ import annotations

import math
from typing import Any

DUCK_MODES = ("spans", "sidechain")
SIDECHAIN_DEFAULTS = {"threshold_db": -26.0, "ratio": 6.0, "attack_ms": 20.0, "release_ms": 300.0, "knee": 2.8,
                      "makeup": 1.0}
# Пределы самого ffmpeg (af_sidechaincompress): threshold 0.000976563..1, ratio 1..20, attack 0.01..2000 мс,
# release 0.01..9000 мс, knee 1..8, makeup 1..64.
SIDECHAIN_RANGES = {"threshold_db": (-60.0, 0.0), "ratio": (1.0, 20.0), "attack_ms": (0.01, 2000.0),
                    "release_ms": (0.01, 9000.0), "knee": (1.0, 8.0), "makeup": (1.0, 64.0)}


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def sidechain_params(raw: Any = None) -> dict:
    """Ручки компрессора: умолчания + присланное в пределах ffmpeg (чужие ключи отбрасываются)."""
    src = raw if isinstance(raw, dict) else {}
    out = dict(SIDECHAIN_DEFAULTS)
    for key, (lo, hi) in SIDECHAIN_RANGES.items():
        value = _num(src.get(key))
        if value is not None:
            out[key] = round(min(hi, max(lo, value)), 3)
    return out


def duck_mode(mix: dict | None) -> str | None:
    mode = str((mix or {}).get("duck_mode") or "").strip().lower()
    return mode if mode in DUCK_MODES else None


def _ff(value: float) -> str:
    text = f"{float(value):.6f}".rstrip("0").rstrip(".")
    return text or "0"


def sidechain_duck_filter(music_label: str, key_label: str, out_label: str, params: dict | None = None) -> str:
    """Граф ffmpeg: музыка ``[music_label]`` тише под ключом ``[key_label]`` (голос) → ``[out_label]``."""
    p = sidechain_params(params)
    threshold = max(0.000976563, min(1.0, 10 ** (p["threshold_db"] / 20)))
    return (f"[{music_label}][{key_label}]sidechaincompress=threshold={_ff(threshold)}:ratio={_ff(p['ratio'])}:"
            f"attack={_ff(p['attack_ms'])}:release={_ff(p['release_ms'])}:knee={_ff(p['knee'])}:"
            f"makeup={_ff(p['makeup'])}:detection=rms:link=maximum[{out_label}]")


def normalize_duck(src: dict, out: dict) -> None:
    """``normalize_mix``: способ и ручки компрессора. Режим ``sidechain`` сильнее ``sidechain: false``."""
    mode = duck_mode(src)
    if mode:
        out["duck_mode"] = mode
    if mode == "sidechain":
        out.pop("sidechain", None)
        out["sidechain_params"] = sidechain_params(src.get("sidechain_params"))


def music_fields(mix: dict | None) -> dict:
    """Сведение → поля музыки для рендера и модели: компрессор вместо мягкого sidechain."""
    if duck_mode(mix) != "sidechain":
        return {}
    return {"duck": True, "sidechain_params": sidechain_params((mix or {}).get("sidechain_params"))}


__all__ = ["DUCK_MODES", "SIDECHAIN_DEFAULTS", "duck_mode", "music_fields", "normalize_duck", "sidechain_duck_filter",
           "sidechain_params"]
