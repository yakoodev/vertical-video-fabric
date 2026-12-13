"""Слоты текста и самопроверка кадра: таблица шаблонов, карточки стилей, линт ``slots`` и ответы агенту."""

from __future__ import annotations

import re
from pathlib import Path

from app import style_cards as S
from app import template_slots as TS
from test_style_cards import canvas_env  # noqa: F401 - фикстура холста со стилем

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES_DIR = ROOT / "frontend" / "src" / "motion" / "templates"


def _ts_templates() -> dict[str, dict]:
    """id → {category, params: {name: default}} из исходников шаблонов (строковые параметры)."""
    out: dict[str, dict] = {}
    for path in TEMPLATES_DIR.glob("*.ts"):
        text = path.read_text(encoding="utf-8")
        starts = [m for m in re.finditer(r'^  id: "([a-z0-9-]+)",', text, re.MULTILINE)]
        for i, m in enumerate(starts):
            body = text[m.end(): starts[i + 1].start() if i + 1 < len(starts) else len(text)]
            body = body.split("build(", 1)[0]
            cat = re.search(r'category: "([^"]+)"', body)
            params = {p.group(1): p.group(2) for p in re.finditer(
                r'\{ name: "([a-zA-Z0-9]+)", label: "[^"]*", type: "text", default: "((?:[^"\\]|\\.)*)"', body)}
            out[m.group(1)] = {"id": m.group(1), "category": cat.group(1) if cat else "", "params": params}
        if "lower-third-${style}" in text:  # плашки нижней трети — одна фабрика на четыре вида
            for style in ("bar", "box", "pill", "neon"):
                out[f"lower-third-{style}"] = {"id": f"lower-third-{style}", "category": "Плашки",
                                               "params": {"title": "Лучший момент", "subtitle": "Стрим · 12 марта"}}
    return out


def test_template_slots_match_real_templates_and_defaults_fit():
    templates = _ts_templates()
    for tid, slots in TS.TEMPLATE_SLOTS.items():
        assert tid in templates, tid
        params = templates[tid]["params"]
        for slot in slots:
            assert slot["param"] in params, (tid, slot["param"])
            assert TS.slot_line(slot).count(":") >= 1
        # Текст по умолчанию самого шаблона укладывается в его слоты (лимиты не выдуманы меньше вёрстки).
        tpl = {"id": tid, "params": [{"name": k, "default": v.replace("\\n", "\n")} for k, v in params.items()]}
        assert TS.check_params(tpl, {}) == [], tid
    guide = TS.template_guidance({"id": "alert", "category": "Призывы"})
    assert guide["slots"][0].startswith("заголовок (text): до 12 знаков")
    assert 5 <= len(guide["self_check"]) <= 8 and all(q.endswith("?") for q in guide["self_check"])


def test_check_params_and_text_limits():
    tpl = {"id": "keyword-big", "params": [{"name": "text", "default": "Невероятно"}]}
    bad = TS.check_params(tpl, {"text": "Совершенно невероятно"})
    assert bad and "21 знаков > 12" in bad[0] and "2 слов > 1" in bad[0]
    hook = {"max_line_chars": 12, "max_lines": 2}
    assert TS.text_problems("НАБИРАЮТ\nПРОСМОТРЫ", hook) == []
    assert TS.text_problems("НАБИРАЮТ\nПРОСМОТРЫ\nБЫСТРО", hook) == ["3 строк > 2"]


def test_style_cards_have_slots_and_self_check():
    for card in S.styles():
        body = card["card"]
        kinds = {s["slot"] for s in body["slots"]}
        assert kinds == {"title", "text", "captions"}, card["id"]
        title = next(s for s in body["slots"] if s["slot"] == "title")
        assert title["max_chars"] <= 16 and title.get("accent_words") is not None
        caps = next(s for s in body["slots"] if s["slot"] == "captions")
        assert caps["max_words"] == card["apply"]["captions"]["maxWords"], card["id"]
        assert 5 <= len(body["self_check"]) <= 8 and all(q.endswith("?") for q in body["self_check"])
    guide = S.guidance(S.get_style("news"))
    assert guide["slots"][0] == "заголовок (title): до 14 знаков, до 2 слов, одно слово цветом, цветом — слово-факт"


def test_assistant_sees_slots_in_style_card_and_prompt():
    from app import style_catalog as C

    card = C.agent_card(C.get_style("riso"))
    assert card["slots"] and card["self_check"]
    assert card["slots"][0].startswith("крупное слово (title): до 12 знаков")
    assert C._slot_guidance({"id": "x", "apply": None}) == {}


def test_lint_slots_style_and_template(canvas_env):  # noqa: F811
    from app import agent_tools as T

    _client, store, clip_id = canvas_env
    ctx = T.ToolContext(store=store, clip_plan_id=clip_id)
    result, ok = T.run_tool(ctx, "apply_style", {"style": "riso"})
    assert ok and result["slots"] and len(result["self_check"]) == 6 and "self_check" in result["next"]
    T.run_tool(ctx, "add_layers", {"layers": [
        {"id": "big", "type": "text", "start": 0, "end": 3, "y": 0.3,
         "props": {"text": "Очень длинный заголовок", "size": 140, "highlight": {"words": [0, 1], "color": "#f00"}}},
        {"id": "ok", "type": "text", "start": 3, "end": 5, "y": 0.3, "props": {"text": "Коротко", "size": 140}},
        {"id": "caps", "type": "captions", "start": 0, "end": 10, "y": 0.7, "props": {"style": "box", "maxWords": 5}},
        # Слой шаблона «Бегущая строка» с ролью label: плашка длиннее 10 знаков.
        {"id": "tick", "type": "text", "start": 0, "end": 8, "y": 0.84,
         "template": {"id": "news-ticker", "inst": "t1", "uid": "label"},
         "props": {"text": "Главные новости", "size": 46, "bg": {"color": "#e11d2e", "opacity": 1}}}]})
    out, ok = T.run_tool(ctx, "lint_clip", {"checks": ["slots"], "media": False})
    assert ok, out
    found = {(f["layer"], f["check"]): f for f in out["findings"]}
    assert ("ok", "slots") not in found
    big = found[("big", "slots")]
    assert "23 знаков > 12" in big["message"] and "слов цветом 2 > 1" in big["message"] and big["priority"] == "P1"
    assert "maxWords = 2" in found[("caps", "slots")]["fix"]
    tick = found[("tick", "slots")]
    assert "news-ticker" in tick["message"] and "set_template_controls" in tick["fix"]
