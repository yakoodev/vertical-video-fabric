"""Каталог стилей (app/style_catalog.py): встроенные карточки полные и с кадрами, общие правила на месте, свои стили
живут в папке данных и переживают обновление каталога, выбор стиля у клипа и проекта доходит до ИИ-монтажёра, API и
инструменты агента."""

from __future__ import annotations

import json

import pytest

from app import style_catalog as S
from app.settings import settings

REQUIRED_CATEGORIES = {"мемы", "аниме", "лоу-поли 3D", "бумага/коллаж", "плоская графика", "клип на песню",
                       "маскот-объяснялка", "стрим-нарезка"}
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
       b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x9a\xa0\xa0\x00\x00\x00\x00IEND\xaeB`\x82")


@pytest.fixture(autouse=True)
def _fresh_catalog():
    """Подмена встроенного каталога в тесте не утекает в соседние: кэш — после каждого теста заново."""
    S._catalog.cache_clear()
    yield
    S._catalog.cache_clear()


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    return tmp_path / "data"


def test_builtin_catalogue_is_complete_with_frames_and_shared_rules():
    assert S.check_builtin() == []
    cards = S.builtin_styles()
    assert REQUIRED_CATEGORIES <= {c["category"] for c in cards}
    assert REQUIRED_CATEGORIES <= set(S.categories())
    for card in cards:
        assert len(card["summary"]) > 30 and card["look"] and card["sound"] and card["prompt"], card["id"]
        assert card["do"] and card["dont"], card["id"]
    own = [c for c in cards if c["category"] != S.DESIGN_CATEGORY]
    assert sum(1 for c in own if S.frame_path(c["id"])) >= 6  # кадры — из существующих рендеров (docs/3d/img, assets)
    for card in own:
        assert "один кадр на утверждение" in card["prompt"], card["id"]  # «сначала кадр, потом клип»
    # Карточки оформления (apply_style) — в той же галерее, с пометкой apply.
    design = {c["id"]: c for c in cards if c["category"] == S.DESIGN_CATEGORY}
    assert {"news", "marker", "riso", "onebit", "blueprint"} <= set(design)
    assert all(c["apply"] == cid for cid, c in design.items())
    director, technique = S.director_rules(), S.technique_rules()
    assert "Сначала один кадр на утверждение" in director
    for word in ("0.6 с", "0.6–1.4 с", "25 %", "lint_clip", "contact_sheet", "critique_render", "безопасной зоне"):
        assert word in director, word
    for word in ("ИИ-музыки", "без английских слов", "freesound", "balance_sfx", "не сплошная заливка"):
        assert word in technique, word


def test_seed_makes_user_dir_and_records_version(data_dir):
    class Settings:  # настройки сервиса (store.get/set_app_setting) — без базы
        def __init__(self) -> None:
            self.values: dict = {}

        def get_app_setting_value(self, key, default=None):
            return self.values.get(key, default)

        def set_app_setting(self, key, value):
            self.values[key] = value

    store = Settings()
    out = S.seed_style_catalog(store)
    assert out["problems"] == [] and out["builtin"] >= 14 and out["user"] == 0
    assert S.user_dir().is_dir() and str(S.user_dir()).startswith(str(data_dir))
    assert store.values[S.VERSION_KEY] == S.catalog_version()


def test_user_styles_live_in_data_dir_and_survive_catalogue_update(data_dir, tmp_path, monkeypatch):
    own = S.create_user_style({"based_on": "lowpoly-toy", "category": "лоу-поли 3D"})
    assert own["id"].startswith("my-") and not own["builtin"] and own["based_on"] == "lowpoly-toy"
    assert own["look"] == S.get_style("lowpoly-toy")["look"] and own["name"].endswith("(своя версия)")
    assert own["frame"] == S.get_style("lowpoly-toy")["frame"]  # кадр встроенного не копируется
    path = data_dir / "styles" / f"{own['id']}.json"
    assert path.is_file() and json.loads(path.read_text(encoding="utf-8"))["id"] == own["id"]

    edited = S.update_user_style(own["id"], {"look": "свой свет", "do": "раз\n- два\n\n", "name": "Мой лоу-поли"})
    assert edited["look"] == "свой свет" and edited["do"] == ["раз", "два"] and edited["version"] == 2
    named = S.create_user_style({"id": "paper-mine", "name": "Бумага моя", "category": "бумага/коллаж",
                                 "apply": "marker"})
    assert named["apply"] == "marker"

    with pytest.raises(S.StyleError):
        S.update_user_style("lowpoly-toy", {"look": "x"})  # встроенный не меняют
    with pytest.raises(S.StyleError):
        S.create_user_style({"id": "news", "name": "x", "category": "y"})  # id встроенного занят
    with pytest.raises(S.StyleError):
        S.create_user_style({"id": "paper-mine", "name": "x", "category": "y"})  # уже есть
    with pytest.raises(S.StyleError):
        S.create_user_style({"name": "без категории"})
    with pytest.raises(S.StyleError):
        S.create_user_style({"name": "x", "category": "y", "apply": "nope"})

    # «Обновление сервиса»: встроенный каталог другой — свои стили на месте и не тронуты.
    fresh = tmp_path / "catalog.json"
    fresh.write_text(json.dumps({"version": 99, "categories": ["мемы"], "styles": []}, ensure_ascii=False),
                     encoding="utf-8")
    monkeypatch.setattr(S, "CATALOG_PATH", fresh)
    S._catalog.cache_clear()
    ids = {c["id"] for c in S.all_styles()}
    assert {own["id"], "paper-mine"} <= ids and "lowpoly-toy" not in ids
    assert S.get_style(own["id"])["look"] == "свой свет" and S.catalog_version() == 99
    monkeypatch.undo()
    monkeypatch.setattr(settings, "data_dir", data_dir)
    S._catalog.cache_clear()

    with_frame = S.set_user_frame("paper-mine", PNG, "frame.png")
    assert with_frame["frame"] == "user:paper-mine.png"
    frame = S.frame_path("paper-mine")
    assert frame is not None and frame.parent == data_dir / "styles" / "frames"
    with pytest.raises(S.StyleError):
        S.set_user_frame("paper-mine", b"x", "frame.gif")
    assert S.delete_user_style(None, "paper-mine")["deleted"]
    assert not frame.exists() and not (data_dir / "styles" / "paper-mine.json").exists()
    with pytest.raises(KeyError):
        S.get_style("paper-mine")


def test_frame_path_stays_inside_repo_docs_and_assets(data_dir, monkeypatch):
    card = S.create_user_style({"name": "Хитрый", "category": "мемы"})
    path = data_dir / "styles" / f"{card['id']}.json"
    for bad in ("../../etc/passwd.png", "app/main.py", "user:../../secret.key"):
        raw = json.loads(path.read_text(encoding="utf-8"))
        raw["frame"] = bad
        path.write_text(json.dumps(raw), encoding="utf-8")
        assert S.frame_path(card["id"]) is None, bad


# --------------------------------------------------------------------------- #
# Выбор стиля, ИИ-монтажёр, API и инструменты (нужен ffmpeg — холст)
# --------------------------------------------------------------------------- #


@pytest.fixture
def env(tmp_path, monkeypatch):
    from test_api_pipeline import _client, _require_ffmpeg

    _require_ffmpeg()
    import app.canvas as canvas

    monkeypatch.setattr(canvas, "CANVAS_WIDTH", 108)
    monkeypatch.setattr(canvas, "CANVAS_HEIGHT", 192)
    return _client(tmp_path, monkeypatch)


def _canvas_in_project(store):
    from app import projects as P
    from app.agent_tools import ToolContext, run_tool

    project = P.create_project(store, "Лоу-поли канал")
    out, ok = run_tool(ToolContext(store=store), "create_canvas_clip",
                       {"duration": 6, "title": "Проба", "project_id": project["id"]}, validate=True)
    assert ok, out
    return project["id"], out["clip_id"]


def test_clip_and_project_choice_reach_agent_context_and_tools(env):
    from app.agent_tools import ToolContext, run_tool

    _client, store = env
    project_id, clip_id = _canvas_in_project(store)
    assert S.block_for_plan(store, clip_id) == ""
    S.set_project_style(store, project_id, "lowpoly-toy")
    block = S.block_for_plan(store, clip_id)
    assert "СТИЛЬ ПРОЕКТА" in block and "Лоу-поли игрушка" in block and "один кадр на утверждение" in block
    S.set_clip_style(store, clip_id, "psx-horror")
    assert S.plan_choice(store, clip_id)["from"] == "clip" and "PS1-хоррор" in S.block_for_plan(store, clip_id)
    with pytest.raises(KeyError):
        S.set_clip_style(store, clip_id, "nope")

    ctx = ToolContext(store=store, clip_plan_id=clip_id)
    got, ok = run_tool(ctx, "get_style", {}, validate=True)
    assert ok and got["style"]["id"] == "psx-horror" and "director" not in got["style"]
    full, ok = run_tool(ctx, "get_style", {"id": "mascot-explainer", "rules": True}, validate=True)
    assert ok and "Сначала один кадр" in full["style"]["director"] and full["style"]["technique"]
    listed, ok = run_tool(ToolContext(store=store), "list_styles", {"clip_id": clip_id}, validate=True)
    assert ok and listed["catalog_style"]["effective"] == "psx-horror" and listed["clip_style"] is None
    assert {"мемы", "оформление"} <= set(listed["categories"])
    assert any(s.get("apply") == "news" for s in listed["styles"])
    legacy, ok = run_tool(ToolContext(store=store), "list_styles", {"id": "news"}, validate=True)
    assert ok and legacy["style"]["apply"]["render_look"]  # старый вызов — карточка оформления целиком
    refused, ok = run_tool(ctx, "apply_style", {"style": "psx-horror"}, validate=True)
    assert not ok and "нет оформления" in refused["error"]

    S.set_clip_style(store, clip_id, None)
    assert S.plan_choice(store, clip_id)["effective"] == "lowpoly-toy"  # снова стиль проекта


def test_style_catalog_api(env):
    client, store = env
    project_id, clip_id = _canvas_in_project(store)
    catalog = client.get("/api/style-catalog").raise_for_status().json()
    assert REQUIRED_CATEGORIES <= set(catalog["categories"]) and catalog["director"] and catalog["technique"]
    lowpoly = next(s for s in catalog["styles"] if s["id"] == "lowpoly-toy")
    frame = client.get(lowpoly["frame_url"])
    assert frame.status_code == 200 and frame.headers["content-type"] == "image/jpeg"

    created = client.post("/api/style-catalog", json={"name": "Мой мем", "category": "мемы", "do": ["крупно"],
                                                      "based_on": "meme-toon3d"}).raise_for_status().json()
    assert not created["builtin"] and created["do"] == ["крупно"] and created["frame_url"]
    assert client.patch("/api/style-catalog/meme-toon3d", json={"look": "x"}).status_code == 400
    patched = client.patch(f"/api/style-catalog/{created['id']}", json={"summary": "коротко"}).raise_for_status().json()
    assert patched["summary"] == "коротко" and patched["do"] == ["крупно"]
    up = client.post(f"/api/style-catalog/{created['id']}/frame",
                     files={"file": ("f.png", PNG, "image/png")}).raise_for_status().json()
    assert "/media/style-catalog/" in up["frame_url"]
    assert client.get(up["frame_url"]).content == PNG

    chosen = client.put(f"/api/clip-plans/{clip_id}/catalog-style", json={"style_id": created["id"]}).json()
    assert chosen["effective"] == created["id"] and chosen["from"] == "clip"
    assert client.put(f"/api/clip-plans/{clip_id}/catalog-style", json={"style_id": "nope"}).status_code == 404
    proj = client.put(f"/api/projects/{project_id}/catalog-style", json={"style_id": "anime-soft"}).json()
    assert proj["style_id"] == "anime-soft"
    assert client.get(f"/api/projects/{project_id}/catalog-style").json()["style_id"] == "anime-soft"

    deleted = client.delete(f"/api/style-catalog/{created['id']}").raise_for_status().json()
    assert deleted["cleared"] == 1  # выбор у клипа снят
    assert client.get(f"/api/clip-plans/{clip_id}/catalog-style").json()["effective"] == "anime-soft"
    assert client.get(f"/api/style-catalog/{created['id']}").status_code == 404
