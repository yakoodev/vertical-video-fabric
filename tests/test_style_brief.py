"""Бриф стиля перед новым клипом (app/style_brief.py): оси прошлого клипа, 3 кандидата с источниками цветов,
сверка «≥ 3 из 4 осей», запись выбора к клипу и в контекст монтажёра. Хранилище — подделка, без базы."""

from __future__ import annotations

import pytest

from app import style_brief as SB

PREV_RENDER = {
    "layers": [
        {"id": "t1", "type": "text", "y": 0.2, "in": {"type": "pop"}, "loop": {"type": "float"},
         "props": {"text": "Хук", "font": "Oswald", "color": "#ffffff", "stroke": {"color": "#0b1020", "width": 6}}},
        {"id": "cap", "type": "captions", "y": 0.78,
         "props": {"style": "box", "font": "Oswald", "activeBg": "#e11d2e", "color": "#ffffff"}},
        {"id": "fx", "type": "fx", "props": {"kind": "grain"}},
    ],
    "transition": {"type": "whippan", "duration": 0.18},
    "camera": [{"t": 0, "scale": 1}, {"t": 2, "scale": 1.1}],
    "backdrop": {"kind": "waves", "colors": ["#0b1020", "#e11d2e", "#ffd400"]},
    "style": {"id": "news", "version": 1},
}


class FakeStore:
    def __init__(self, plans: dict[int, dict]):
        self.plans = plans
        self.settings: dict[str, object] = {}

    def get_clip_plan(self, plan_id, include_segments=True):
        if int(plan_id) not in self.plans:
            raise KeyError(f"clip plan not found: {plan_id}")
        return self.plans[int(plan_id)]

    def set_app_setting(self, key, value):
        self.settings[key] = value

    def get_app_setting_value(self, key, default=None):
        return self.settings.get(key, default)

    def get_brand(self, brand_id):
        return {"id": brand_id, "name": "Сова", "font": "Montserrat",
                "colors": {"accent": "#7c3aed", "text": "#fdf4ff", "plate": "#1e0b3a"}, "caption_style": {}}


@pytest.fixture
def store(monkeypatch):
    plans = {10: {"id": 10, "title": "прошлый", "render_settings": PREV_RENDER},
             11: {"id": 11, "title": "новый", "render_settings": {}}}
    fake = FakeStore(plans)
    import app.projects_core as PC
    import app.references as R

    monkeypatch.setattr(PC, "project_plan_ids", lambda st, pid: [10, 11] if int(pid) == 5 else [])
    monkeypatch.setattr(PC, "project_of_plan", lambda st, cid: 5)
    monkeypatch.setattr(R, "list_references", lambda st, pid, **k: [
        {"id": 3, "title": "Закат", "analysis": {"palette": [{"hex": "#ff7a00", "share": 0.4},
                                                             {"hex": "#2b0f3a", "share": 0.3}]}}])
    return fake


def test_clip_axes_read_the_spec():
    axes = SB.clip_axes(PREV_RENDER)
    assert set(axes["palette"]) >= {"#ffffff", "#e11d2e", "#0b1020", "#ffd400"}
    assert axes["typography"] == ["oswald"]
    assert {"text@top", "captions:box", "captions@bottom", "backdrop:waves", "mode:full", "style:news"} <= set(
        axes["layout"])
    assert {"in:pop", "loop:float", "transition:whippan", "camera:push", "fx:grain"} <= set(axes["motion"])


def test_axis_diff_counts_axes():
    prev = SB.clip_axes(PREV_RENDER)
    same = SB.axis_diff(prev, prev)
    assert same["different"] == 0 and not same["ok"]
    other = {"palette": ["#22c55e", "#bbf7d0"], "typography": ["Rubik Mono One"],
             "layout": ["mode:split", "text@middle"], "motion": ["transition:dipblack", "in:typewriter"]}
    diff = SB.axis_diff(prev, other)
    assert diff["different"] == 4 and diff["ok"]
    close = {**other, "palette": ["#e01c2d", "#fefefe"]}  # почти те же красный и белый
    assert not SB.axis_diff(prev, close)["palette"]["differs"] and SB.axis_diff(prev, close)["ok"]


def test_service_brief_has_three_candidates_with_sources_and_skips_the_previous_look(store):
    brief = SB.build_brief(store, clip_id=11, brand_id=1)
    assert brief["previous"]["clip_id"] == 10 and brief["origin"] == "service"
    cands = brief["candidates"]
    assert len(cands) == 3 and [c["n"] for c in cands] == [1, 2, 3]
    for cand in cands:
        assert cand["palette"] and all(c["source"] in SB.SOURCES and c["from"] for c in cand["palette"])
        assert set(cand["diff"]) >= set(SB.AXES)
    assert cands[0]["name"].startswith("Цвета бренда") and cands[0]["palette"][0]["source"] == "brand"
    assert any(c["palette"][0]["source"] == "reference" and "референс #3" in c["palette"][0]["from"] for c in cands)
    assert "news" not in [c.get("style") for c in cands if c.get("kind") == "card"]  # прошлый клип был «Новости»
    assert brief["ok"] and brief["recommended"] == 1


def test_agent_candidates_are_validated_and_choice_is_stored(store):
    candidates = [
        {"name": "Зелёный терминал", "palette": [{"hex": "#22c55e", "source": "brand", "from": "бренд «Сова»"},
                                                 {"hex": "#bbf7d0", "source": "reference", "from": "референс #3"}],
         "typography": ["Rubik Mono One"], "layout": ["mode:split", "text@middle"],
         "motion": ["transition:dipblack", "in:typewriter"]},
        {"name": "Как в прошлый раз", "palette": [{"hex": "#e11d2e", "source": "brand", "from": "бренд"}],
         "typography": ["Oswald"], "layout": SB.clip_axes(PREV_RENDER)["layout"],
         "motion": SB.clip_axes(PREV_RENDER)["motion"]},
        {"name": "Без источника", "palette": [{"hex": "#123456"}], "typography": ["Inter"], "layout": ["mode:meme"],
         "motion": ["transition:zoom"]},
    ]
    brief = SB.build_brief(store, clip_id=11, candidates=candidates)
    assert brief["origin"] == "agent" and not brief["ok"]
    assert any("нет источника" in p for p in brief["problems"])
    ok, same, nosrc = brief["candidates"]
    assert ok["ok"] and not same["diff"]["ok"] and same["diff"]["different"] <= 1 and not nosrc["sources_ok"]
    with pytest.raises(SB.BriefError, match="повторяет прошлый клип"):
        SB.choose(store, 11, brief, 2)
    with pytest.raises(SB.BriefError, match="источник"):
        SB.choose(store, 11, brief, 3)
    saved = SB.choose(store, 11, brief, 1)
    assert saved["chosen"]["name"] == "Зелёный терминал" and saved["previous_clip_id"] == 10
    assert SB.get_brief(store, 11)["diff"]["different"] == 4
    block = SB.brief_block(store, 11)
    assert "БРИФ СТИЛЯ КЛИПА" in block and "#22c55e (бренд: бренд «Сова»)" in block and "Rubik Mono One" in block
    assert SB.brief_block(store, 10) == ""


def test_style_brief_tool(store):
    from app.agent_tools import ToolContext, run_tool

    ctx = ToolContext(store=store)
    out, ok = run_tool(ctx, "style_brief", {"clip_id": 11}, validate=True)
    assert ok and len(out["candidates"]) == 3 and "choose" in out["next"]
    out, ok = run_tool(ctx, "style_brief", {"clip_id": 11, "choose": out["recommended"]}, validate=True)
    assert ok and out["saved"]["chosen"]["n"] == out["recommended"]
    out, ok = run_tool(ctx, "style_brief", {"project_id": 5, "choose": 1}, validate=True)
    assert not ok and "clip_id" in out["error"]


def test_brief_without_previous_clip(store, monkeypatch):
    import app.projects_core as PC

    monkeypatch.setattr(PC, "project_plan_ids", lambda st, pid: [11])
    brief = SB.build_brief(store, project_id=5)
    assert brief["previous"] is None and "прошлого клипа" in brief["note"]
    assert all(c["diff"]["different"] == 4 for c in brief["candidates"])
