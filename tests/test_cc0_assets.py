"""CC0-ассеты (app/cc0_assets.py, tools/cc0_assets.py): разбор ссылок «cc0:…», манифесты, проверка сцены."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from app import cc0_assets as cc
from app.scene3d import SceneSpecError, validate_spec

ROOT = Path(__file__).resolve().parent.parent


def _put(root: Path, ref: str, kind: str, **extra) -> dict:
    src, aid = cc.parse_ref(ref)
    d = root / src / aid
    d.mkdir(parents=True, exist_ok=True)
    man = {"version": 1, "ref": ref, "source": src, "id": aid, "kind": kind, "license": "CC0-1.0", "files": {}, **extra}
    (d / "manifest.json").write_text(json.dumps(man), "utf-8")
    return man


@pytest.fixture()
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("SCENE3D_CC0_DIR", str(tmp_path))
    _put(tmp_path, "cc0:polyhaven/kiara_interior", "hdri", hdri={"1k": "k_1k.hdr"}, title="Kiara Interior", tags=["kitchen"])
    _put(tmp_path, "cc0:ambientcg/Bricks075A", "texture", maps={"color": "color.jpg"}, tags=["brick"])
    _put(tmp_path, "cc0:polyhaven/WoodenChair_01", "model", model="WoodenChair_01.gltf", tags=["chair"])
    return tmp_path


def _spec(**over) -> dict:
    spec = {"width": 540, "height": 960, "fps": 30, "duration": 2, "camera": {"keys": [{"t": 0, "position": [0, 1.4, 3], "target": [0, 1, 0]}]}}
    spec.update(over)
    return spec


def test_parse_ref():
    assert cc.parse_ref("cc0:polyhaven/brown_photostudio_02") == ("polyhaven", "brown_photostudio_02")
    assert cc.parse_ref("cc0:ambientcg/Bricks075A") == ("ambientcg", "Bricks075A")
    for bad in ["cc0:sketchfab/x", "cc0:polyhaven/", "cc0:polyhaven/../x", "cc0:polyhaven/a/b", "polyhaven/x", "keyboard", None, 3]:
        assert cc.parse_ref(bad) is None, bad
        assert not cc.is_cc0_ref(bad)


def test_material_ref():
    assert cc.material_ref("cc0:ambientcg/Wood092") == "cc0:ambientcg/Wood092"
    assert cc.material_ref({"ref": "cc0:ambientcg/Wood092", "tile": 2}) == "cc0:ambientcg/Wood092"
    assert cc.material_ref({"cc0": "cc0:ambientcg/Wood092"}) == "cc0:ambientcg/Wood092"
    assert cc.material_ref("#ffffff") is None
    assert cc.material_ref({"color": "#fff"}) is None


def test_manifest_rejects_foreign_or_non_cc0(lib):
    assert cc.manifest("cc0:ambientcg/Bricks075A")["kind"] == "texture"
    assert cc.manifest("cc0:ambientcg/Nope") is None
    _put(lib, "cc0:ambientcg/ByTex", "texture", license="CC-BY-4.0")
    assert cc.manifest("cc0:ambientcg/ByTex") is None
    (lib / "ambientcg" / "Wrong").mkdir()
    (lib / "ambientcg" / "Wrong" / "manifest.json").write_text(json.dumps({"version": 1, "ref": "cc0:ambientcg/Other", "license": "CC0-1.0"}), "utf-8")
    assert cc.manifest("cc0:ambientcg/Wrong") is None


def test_spec_refs_cover_all_places():
    spec = _spec(
        environment={"hdri": {"ref": "cc0:polyhaven/kiara_interior", "background": True}},
        room={"width": 4, "depth": 4, "height": 2.7, "materials": {"walls": "cc0:ambientcg/Bricks075A"}},
        objects=[{"id": "c", "model": "cc0:polyhaven/WoodenChair_01", "fallback": [{"id": "b", "primitive": "box", "params": {"surface": "cc0:ambientcg/Wood092"}}]},
                 {"id": "d", "primitive": "box", "materials": {"*": {"ref": "cc0:ambientcg/Metal032"}}}],
    )
    assert cc.spec_refs(spec) == [
        ("environment.hdri", "cc0:polyhaven/kiara_interior", "hdri"),
        ("room.materials.walls", "cc0:ambientcg/Bricks075A", "texture"),
        ("objects[0].model", "cc0:polyhaven/WoodenChair_01", "model"),
        ("objects[0].fallback[0].params.surface", "cc0:ambientcg/Wood092", "texture"),
        ("objects[1].materials.*", "cc0:ambientcg/Metal032", "texture"),
    ]


def test_validate_spec_accepts_downloaded_assets(lib):
    spec = _spec(
        environment={"hdri": "cc0:polyhaven/kiara_interior", "toon": "ink"},
        room={"width": 4, "depth": 4, "height": 2.7, "materials": {"walls": "cc0:ambientcg/Bricks075A"}},
        objects=[{"id": "chair", "model": "cc0:polyhaven/WoodenChair_01", "fitMax": [0.5, 0.9, 0.5]}],
    )
    res = validate_spec(spec, check_assets=True, packs=lib)
    assert "cc0:polyhaven/WoodenChair_01" in res["models"]
    assert not [w for w in res["warnings"] if "cc0" in w]


def test_validate_spec_missing_is_warning_bad_is_error(lib):
    res = validate_spec(_spec(objects=[{"id": "x", "model": "cc0:polyhaven/not_here", "primitive": "box"}]), check_assets=True, packs=lib)
    assert any("not_here" in w and "не скачан" in w for w in res["warnings"])
    with pytest.raises(SceneSpecError, match="CC0-ссылка"):
        validate_spec(_spec(environment={"hdri": "cc0:sketchfab/x"}), check_assets=True, packs=lib)
    with pytest.raises(SceneSpecError, match="это texture, а здесь нужен hdri"):
        validate_spec(_spec(environment={"hdri": "cc0:ambientcg/Bricks075A"}), check_assets=True, packs=lib)
    with pytest.raises(SceneSpecError, match="room.materials.roof"):
        validate_spec(_spec(room={"width": 4, "depth": 4, "height": 2.7, "materials": {"roof": "cc0:ambientcg/Bricks075A"}}),
                      check_assets=True, packs=lib)
    # Без сверки файлов — только формат.
    res = validate_spec(_spec(environment={"hdri": "cc0:ambientcg/Bricks075A"}), check_assets=False)
    assert res["frames"] == 60


def test_list_assets(lib):
    assets = {}
    for man in lib.glob("*/*/manifest.json"):
        m = json.loads(man.read_text("utf-8"))
        assets[m["ref"]] = {"kind": m["kind"], "title": m.get("title"), "tags": m.get("tags") or []}
    (lib / "index.json").write_text(json.dumps({"version": 1, "assets": assets}), "utf-8")
    out = cc.list_assets()
    assert out["available"] and out["count"] == 3
    assert [a["ref"] for a in cc.list_assets("hdri")["assets"]] == ["cc0:polyhaven/kiara_interior"]
    assert [a["ref"] for a in cc.list_assets(q="chair")["assets"]] == ["cc0:polyhaven/WoodenChair_01"]


def _tool():
    path = ROOT / "tools" / "cc0_assets.py"
    if not path.is_file():
        pytest.skip("tools/cc0_assets.py нет (в образе сервиса tools/ не целиком)")
    spec = importlib.util.spec_from_file_location("cc0_tool", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_downloader_helpers():
    t = _tool()
    assert t.safe_rel("textures/a_diff_1k.jpg") == "textures/a_diff_1k.jpg"
    for bad in ["../a.jpg", "/a.jpg", "a/../b.jpg", "c:/a.jpg", "a//b.jpg", "a b.jpg", ""]:
        assert t.safe_rel(bad) is None, bad
    assert t.acg_map_name("Bricks075A_1K-JPG_Color.jpg", "Bricks075A") == "color"
    assert t.acg_map_name("sub/Bricks075A_1K-JPG_NormalGL.jpg", "Bricks075A") == "normal"
    assert t.acg_map_name("Bricks075A_1K-JPG_NormalDX.jpg", "Bricks075A") is None
    assert t.acg_map_name("Bricks075A_1K-JPG_Displacement.jpg", "Bricks075A") is None
    assert t.acg_map_name("Other_1K-JPG_Color.jpg", "Bricks075A") is None
    assert t.parse_entry("polyhaven:model:wooden_stool_02")["id"] == "wooden_stool_02"
    with pytest.raises(ValueError):
        t.parse_entry("sketchfab:model:x")
    assert len({(i["source"], i["id"]) for i in t.BATCH1}) == len(t.BATCH1)
    assert all(cc.is_cc0_ref(t.ref_of(i["source"], i["id"])) for i in t.BATCH1)
