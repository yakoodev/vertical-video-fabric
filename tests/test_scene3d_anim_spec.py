"""Блок ``animation`` сцены scene3d (app/scene3d_anim_spec.py через validate_spec): рисованные 2D-эффекты
(``fx``, ``autoFx``) и линия действия (``lineOfAction``); демо tools/cel_fx_demo.py — валидная сцена."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

from app.scene3d import SceneSpecError, validate_spec
from app.scene3d_anim_spec import CEL_FX_TYPES, fx_start

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "node" / "scene3d" / "examples" / "bedroom.json"


def base(anim: dict) -> dict:
    spec = json.loads(EXAMPLE.read_text("utf-8"))
    spec["animation"] = anim
    return spec


def hero() -> str:
    return json.loads(EXAMPLE.read_text("utf-8"))["characters"][0]["id"]


def test_all_effect_types_and_line_of_action_pass():
    h = hero()
    fx = [{"type": t, "t": 0.5 + i * 0.3, "char": h} for i, t in enumerate(CEL_FX_TYPES)]
    fx += [{"type": "speedlines", "mode": "radial", "at": 1.0},  # фокус-линии на весь кадр — без точки
           {"type": "explosion", "at": 2.0, "pos": [1, 0, -3], "scale": 4, "shake": 0.03, "flash": 0.4,
            "colors": {"fill": "#ffc43a", "rim": "#e0186a"}},
           {"type": "impact", "t": 1.5, "at": [0, 1, 0]}]
    anim = {"fps": 30, "on": 2, "fx": fx, "autoFx": {"land": True, "hit": {"scale": 1.2}},
            "lineOfAction": {"exaggeration": 0.6, "auto": True, "keys": [{"t": 1.2, "hold": 0.3, "shape": "S", "dir": -1}],
                             "chars": [h], "lead": "hand_r", "base": "foot_l"}}
    res = validate_spec(base(anim), check_assets=False)
    assert res["warnings"] == []


@pytest.mark.parametrize("patch, msg", [
    ({"fx": [{"type": "fireworks", "t": 1, "pos": [0, 0, 0]}]}, "type"),
    ({"fx": [{"type": "dust", "pos": [0, 0, 0]}]}, "нужно время"),
    ({"fx": [{"type": "dust", "t": 99, "pos": [0, 0, 0]}]}, "вне"),
    ({"fx": [{"type": "dust", "t": 1}]}, "где"),
    ({"fx": [{"type": "dust", "t": 1, "char": "nobody"}]}, "нет персонажа"),
    ({"fx": [{"type": "impact", "at": [0, 1, 0]}]}, "нужно ещё время"),
    ({"fx": [{"type": "dust", "t": 1, "pos": [0, 0, 0], "mode": "radial"}]}, "только у speedlines"),
    ({"fx": [{"type": "dust", "t": 1, "pos": [0, 0, 0], "on": 7}]}, "on"),
    ({"fx": [{"type": "dust", "t": 1, "pos": [0, 0, 0], "colors": {"fill": "red"}}]}, "#rrggbb"),
    ({"fx": {"type": "dust"}}, "список"),
    ({"autoFx": {"boom": True}}, "autoFx.boom"),
    ({"lineOfAction": {"exaggeration": 3}}, "exaggeration"),
    ({"lineOfAction": {"shape": "Z"}}, "C | S"),
    ({"lineOfAction": {"keys": [{"hold": 0.2}]}}, r"keys\[0\]\.t"),
    ({"lineOfAction": {"chars": ["nobody"]}}, "нет персонажа"),
    ({"lineOfAction": {"lead": "tail"}}, "lead"),
    ({"lineOfAction": {"debug": "yes"}}, "debug"),
])
def test_bad_animation_blocks_are_rejected_with_the_field(patch, msg):
    with pytest.raises(SceneSpecError, match=msg):
        validate_spec(base(patch), check_assets=False)


def test_soft_warnings_for_debug_overlay_and_exaggeration_without_key_poses():
    w = validate_spec(base({"lineOfAction": {"exaggeration": 0.5, "debug": True}}), check_assets=False)["warnings"]
    assert any("без ключевых поз" in x for x in w)
    assert any("нарисована на кадрах" in x for x in w)
    w = validate_spec(base({"fx": [{"type": "dust", "t": 1, "char": hero(), "bone": "pelvis", "on": 1}]}), check_assets=False)["warnings"]
    assert any("стоит на земле" in x for x in w) and any("на двойках" in x for x in w)


def test_fx_start_reads_at_as_time_or_falls_back_to_t():
    assert fx_start({"at": 1.5}) == 1.5
    assert fx_start({"at": [0, 1, 0], "t": 2}) == 2.0
    assert fx_start({}) is None


def test_scene_without_animation_is_unchanged():
    spec = base({})
    del spec["animation"]
    assert validate_spec(copy.deepcopy(spec), check_assets=False)["warnings"] == []


def test_cel_fx_demo_scene_is_valid():
    sys.path.insert(0, str(ROOT / "tools"))
    import cel_fx_demo as D

    for debug in (False, True):
        spec = D.build_spec(debug=debug)
        res = validate_spec(spec, check_assets=False)
        assert res["width"] == 540 and res["height"] == 960
        assert any("нарисована" in w for w in res["warnings"]) == debug
    types = {f["type"] for f in D.build_spec()["animation"]["fx"]}
    assert {"swirl", "smoke_ring", "speedlines", "explosion", "sparkle"} <= types
