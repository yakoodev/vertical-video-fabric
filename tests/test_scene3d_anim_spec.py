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


# --------------------------------------------------------------------------- огонь, дым, свет эффектов, «плёнка»


def test_fire_smoke_column_and_fx_light_pass():
    h = hero()
    spec = base({"fx": [
        {"type": "fire", "t": 0.5, "pos": [0, 0, -3], "scale": 3, "grow": 0.4, "dir": [0.3, 1],
         "light": {"intensity": 40, "color": "#ff9a3a", "radius": 20, "decay": 1.6, "lift": 0.35, "offset": [0, 0.2, 0],
                   "flicker": 0.4, "spill": 0.1, "halo": 1.5, "shadow": True}},
        {"type": "fire", "t": 0.5, "duration": 2, "fade": 0.5, "loop": True, "char": h, "light": False},
        {"type": "smoke_column", "t": 1, "pos": [0, 2, -4], "scale": 4, "dir": [0.5, 1]},
        {"type": "explosion", "t": 1, "pos": [0, 0, -3], "light": {"halo": False}},
        {"type": "dust", "t": 1, "char": h, "light": True},
    ]})
    spec["objects"] = (spec.get("objects") or []) + [{"id": "barrel", "primitive": "cylinder", "params": {"size": [0.5, 0.9, 0.5]}, "position": [1, 0, -2]}]
    spec["animation"]["fx"].append({"type": "fire", "t": 0.2, "obj": "barrel", "offset": [0, 0.9, 0], "scale": 0.8})
    spec["environment"]["post"] = {**(spec["environment"].get("post") or {}), "look": "vhs", "lookStrength": 0.8}
    assert validate_spec(spec, check_assets=False)["warnings"] == []
    spec["environment"]["post"]["look"] = {"preset": "camcorder", "strength": 1.2, "grain": 0.1, "scan": 0.05}
    assert validate_spec(spec, check_assets=False)["warnings"] == []


@pytest.mark.parametrize("patch, msg", [
    ({"fx": [{"type": "dust", "t": 1, "pos": [0, 0, 0], "duration": 2}]}, "только у зацикленных"),
    ({"fx": [{"type": "fire", "t": 1, "pos": [0, 0, 0], "duration": 0}]}, "duration"),
    ({"fx": [{"type": "fire", "t": 1, "pos": [0, 0, 0], "loop": "yes"}]}, "loop"),
    ({"fx": [{"type": "fire", "t": 1, "obj": "nothing"}]}, "нет объекта"),
    ({"fx": [{"type": "fire", "t": 1, "pos": [0, 0, 0], "light": "bright"}]}, "light"),
    ({"fx": [{"type": "fire", "t": 1, "pos": [0, 0, 0], "light": {"color": "orange"}}]}, "#rrggbb"),
    ({"fx": [{"type": "fire", "t": 1, "pos": [0, 0, 0], "light": {"flicker": 2}}]}, "flicker"),
    ({"fx": [{"type": "fire", "t": 1, "pos": [0, 0, 0], "light": {"glow": 1}}]}, "light.glow"),
    ({"fx": [{"type": "fire", "t": 1, "pos": [0, 0, 0], "light": {"shadow": "on"}}]}, "shadow"),
    ({"fx": [{"type": "speedlines", "t": 1, "light": True}]}, "нет точки"),
])
def test_bad_fire_and_light_fields_are_rejected(patch, msg):
    with pytest.raises(SceneSpecError, match=msg):
        validate_spec(base(patch), check_assets=False)


@pytest.mark.parametrize("look, msg", [
    ("betamax", "vhs | camcorder"),
    ({"preset": "film"}, "preset"),
    ({"preset": "vhs", "strength": 3}, "strength"),
    ({"preset": "vhs", "scanlines": 0.2}, "look.scanlines"),
    ({"preset": "vhs", "grain": 5}, "grain"),
    (12, "имя пресета"),
])
def test_bad_post_look_is_rejected(look, msg):
    spec = base({})
    spec["environment"]["post"] = {"look": look}
    with pytest.raises(SceneSpecError, match=msg):
        validate_spec(spec, check_assets=False)
    spec["environment"]["post"] = {"look": "vhs", "lookStrength": 2}
    with pytest.raises(SceneSpecError, match="lookStrength"):
        validate_spec(spec, check_assets=False)


def test_soft_warnings_for_fire_past_the_end_and_many_shadowed_lights():
    fx = [{"type": "fire", "t": 1, "pos": [i, 0, -3], "duration": 99, "light": {"shadow": True}} for i in range(3)]
    w = validate_spec(base({"fx": fx}), check_assets=False)["warnings"]
    assert any("дольше сцены" in x for x in w)
    assert any("тени у 3" in x and "только первый" in x for x in w)


def test_cel_fire_demo_scene_is_valid():
    sys.path.insert(0, str(ROOT / "tools"))
    import cel_fire_demo as D

    spec = D.build_spec()
    res = validate_spec(spec, check_assets=False)
    assert res["width"] == 540 and res["height"] == 960 and res["warnings"] == []
    fx = spec["animation"]["fx"]
    assert {"explosion", "fire", "smoke_column"} <= {f["type"] for f in fx}
    assert spec["environment"]["post"]["look"] == "vhs"
    assert any(f["type"] == "fire" and isinstance(f.get("light"), dict) for f in fx)
    # Огонь кустами (как в рефе) и позы лица на крупных планах.
    assert any(f["type"] == "fire" and f.get("clumps", 0) >= 3 for f in fx)
    faces = {cid: [k["pose"] for k in a["face"]] for cid, a in spec["animation"]["characters"].items()}
    assert faces == {"him": ["shock", "deadpan"], "her": ["skeptic", "rage"]}


def test_face_keys_and_fire_clumps():
    """Позы лица (animation.characters[id].face и characters[i].anim.face) и кусты огня (clumps 1..6)."""
    h = hero()
    keys = [{"at": 0.5, "pose": "shock", "hold": 1.0}, {"at": 2.0, "pose": "skeptic"}]
    anim = {"characters": {h: {"face": keys}}, "fx": [{"type": "fire", "t": 0.2, "pos": [0, 0, -3], "clumps": 5}]}
    assert validate_spec(base(anim), check_assets=False)["warnings"] == []
    spec = base({})
    spec["characters"][0]["anim"] = {"face": keys}
    assert validate_spec(spec, check_assets=False)["warnings"] == []
    for bad, msg in [([{"at": 1, "pose": "smile"}], "pose"), ([{"at": -1, "pose": "grin"}], "at"),
                     ([{"at": 1, "pose": "grin", "hold": 0}], "hold"),
                     ([{"at": 2, "pose": "grin"}, {"at": 1, "pose": "rage"}], "возрастанию"),
                     ([{"at": 1, "pose": "grin", "dur": 1}], "лишние"), ("shock", "список")]:
        with pytest.raises(SceneSpecError, match=msg):
            validate_spec(base({"characters": {h: {"face": bad}}}), check_assets=False)
    w = validate_spec(base({"characters": {h: {"face": [{"at": 1, "pose": "grin"}, {"at": 1.1, "pose": "rage"}]}}}),
                      check_assets=False)["warnings"]
    assert any("чаще 0.2" in x for x in w)
    w = validate_spec(base({"characters": {"ghost": {"face": [{"at": 1, "pose": "grin"}]}}}), check_assets=False)["warnings"]
    assert any("ghost" in x for x in w)
    for bad in (0, 7, 2.5, True):
        with pytest.raises(SceneSpecError, match="clumps"):
            validate_spec(base({"fx": [{"type": "fire", "t": 0.2, "pos": [0, 0, -3], "clumps": bad}]}), check_assets=False)
    with pytest.raises(SceneSpecError, match="только у fire"):
        validate_spec(base({"fx": [{"type": "smoke_column", "t": 0.2, "pos": [0, 0, -3], "clumps": 3}]}), check_assets=False)


def test_face_poses_sheet_scenes_are_valid():
    sys.path.insert(0, str(ROOT / "tools"))
    import face_poses_sheet as F

    for who in (F.HIM, F.HER):
        for fire in (False, True):
            spec = F.spec_for(who, fire)
            assert validate_spec(spec, check_assets=False)["warnings"] == []
            assert [k["pose"] for k in spec["animation"]["characters"][who[0]]["face"]] == F.POSES
    assert [k["pose"] for k in F.vrm_spec()["timeline"]["comic"]] == F.POSES
