"""Правила темпа (app/pacing_rules.py): хук ≤ 9 слов, 3–8 сцен, сцена ≈ 1.2 + 0.37·слов с — предупреждения в обзоре
плана ИИ-монтажа и заготовки промо, правила в промптах, чек-лист листа кадров в плейбуке проверяющего."""

from __future__ import annotations

import copy
from pathlib import Path

from app import pacing_rules as P

ROOT = Path(__file__).resolve().parent.parent


def test_scene_duration_formula_and_clamp():
    assert P.scene_duration(0) == 2.5  # 1.2 → нижняя граница титровой сцены
    assert P.scene_duration(6) == round(1.2 + 0.37 * 6, 2)
    assert P.scene_duration(4, data=2) == round(1.2 + 0.37 * 4 + 0.25 * 2, 2)
    assert P.scene_duration(40) == 7.0
    assert P.scene_duration(40, clamp=False) == round(1.2 + 0.37 * 40, 2)


def test_word_count_and_hook():
    assert P.count_words("Новинка вышла? Не покупай — арендуй!") == 5
    assert P.count_words("Steam-Guard код 2FA") == 3
    assert P.hook_warning("раз два три четыре пять шесть семь восемь девять") is None
    warn = P.hook_warning("раз два три четыре пять шесть семь восемь девять десять")
    assert warn and "10 слов" in warn and "до 9" in warn
    assert P.first_sentence("Короткий хук. А дальше длинное объяснение") == "Короткий хук."


def _pieces(*spans):
    return [{"start_sec": a, "end_sec": b} for a, b in spans]


def test_scenes_join_jump_cuts_and_split_on_jumps():
    pieces = _pieces((10, 14), (14.8, 18), (40, 45), (45.5, 50), (20, 24))
    assert P.scenes_of(pieces) == [[0, 1], [2, 3], [4]]


def test_montage_flags_long_hook_slow_and_fast_scenes():
    cues = [
        {"start": 10.0, "end": 14.0, "text": "Сегодня я расскажу вам очень длинную историю про то, как мы сюда попали."},
        {"start": 14.5, "end": 16.0, "text": "Коротко."},
        {"start": 60.0, "end": 62.0, "text": "Тут два слова"},  # сцена 2: 25 с на три слова — вода
        {"start": 100.0, "end": 101.0, "text": " ".join(["слово"] * 20)},  # сцена 3: 20 слов за 1.2 с
    ]
    pieces = _pieces((10, 16), (60, 85), (100, 101.2))
    out = P.check_montage(pieces, cues)
    assert any(w.startswith("хук (первая фраза): 13 слов") for w in out), out
    assert any(w.startswith("сцена 2: 25.0 с на ~3 слов") and "подрежь" in w for w in out), out
    assert any(w.startswith("сцена 3: ~20 слов за 1.2 с") for w in out), out
    assert not any(w.startswith("сцена 1") for w in out)  # 6 с на ~15 слов — норма


def test_montage_is_quiet_for_good_and_wordless_clips():
    cues = [{"start": 10.0, "end": 12.0, "text": "Смотри, что сейчас будет!"},
            {"start": 12.2, "end": 16.0, "text": "Он прыгает прямо через пропасть и не долетает"}]
    assert P.check_montage(_pieces((10, 16)), cues) == []
    # бой без слов: темп задаёт действие
    assert P.check_montage(_pieces((0, 30), (50, 70)), []) == []
    many = _pieces(*[(i * 10.0, i * 10.0 + 2) for i in range(9)])
    assert P.check_montage(many, [])[0].startswith("сцен 9 — больше 8")


def test_promo_checks():
    scenes = [{"title": "Код Steam Guard — кнопкой", "start": 2.0, "end": 6.0},
              {"title": "Баланс сразу", "start": 6.0, "end": 8.5}]
    out = P.check_promo(["Новинка вышла?", "Не покупай.", "Арендуй."], scenes, 12.0)
    assert any("сцен 2 — меньше 3" in w for w in out)
    assert any("ролик 12.0 с — короче 20" in w for w in out)
    assert not any("хук" in w for w in out)
    fast = P.check_promo("хук", [{"title": "очень длинный титр сцены из многих слов подряд вот", "start": 0, "end": 1.5}]
                         * 3, 30)
    assert any("читают" in w for w in fast)
    slow = P.check_promo("хук", [{"title": "шаг", "start": 0, "end": 12}] * 3, 36)
    assert any("дольше 7 с" in w for w in slow)
    long_hook = P.check_promo(["раз два три четыре", "пять шесть семь", "восемь девять десять"], [], 30)
    assert any(w.startswith("хук: 10 слов") for w in long_hook)


def test_rules_are_in_the_prompts():
    from app.ai import editor_agent_prompts, montage

    assert P.PROMPT_RULES in montage.RULES and "7. ТЕМП" in montage.RULES
    assert montage.rules_for_format("16:9").count("7. ТЕМП") == 1
    text = Path(editor_agent_prompts.__file__).read_text(encoding="utf-8")
    line = "8) темп (app/pacing_rules.py): хук ≤ 9 слов на все удары; 3–8 сцен; сцена держится ≈ 1.2 + 0.37·слов титра с"
    assert line in text
    # числа в тексте те же, что в коде
    assert (P.HOOK_MAX_WORDS, P.SCENES_MIN, P.SCENES_MAX, P.SCENE_BASE_SEC, P.SCENE_PER_WORD_SEC) == (9, 3, 8, 1.2, 0.37)
    assert "(в пределах 2.5–7 с); ролик 20–45 с" in text


def test_gauntlet_playbook_has_the_sheet_checklist():
    text = (ROOT / "docs" / "playbooks" / "gauntlet.md").read_text(encoding="utf-8")
    assert "## Чек-лист листа кадров" in text
    for lens in ("Смысл", "Иерархия", "Честность чисел", "Темп", "Единый вид", "Телефон", "Финал"):
        assert f"| {lens} |" in text
    for row in ("1. ПЛИТКИ", "2. ПЕРВОЕ, ЧТО ВИДНО", "3. ГЛАВНЫЙ ТЕКСТ", "4. АКЦЕНТНЫЙ ЦВЕТ", "5. СТРАННОЕ",
                "6. ОДНОЙ ФРАЗОЙ"):
        assert row in text
    assert "три худшие проблемы" in text and "kasfulk" in text
    assert "kasfulk/effectcraft-motion-skills — MIT License" in (ROOT / "docs" / "NOTICE-motion.md").read_text(
        encoding="utf-8")


def test_ai_montage_proposal_carries_pacing(tmp_path, monkeypatch):
    from app.ai.montage import propose_montage
    from test_api_pipeline import _require_ffmpeg
    from test_clip_spec import _setup
    from test_montage import LoopClient

    _require_ffmpeg()
    _client, store, source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    store.set_source_transcript(source["id"], [
        {"start": 0.2, "end": 4.8, "text": "Это очень длинная первая фраза, в которой целых двенадцать слов подряд идут"}])
    answer = {"transition": {"type": "cut", "sfx": "none"}, "subtitles": True, "cover": {"piece": 0, "offset": 1},
              "pieces": [{"source_piece": 1, "start_sec": 0, "end_sec": 7, "title": "Хук"}], "rationale": ["ок"]}
    out = propose_montage(store, plan["id"], client=LoopClient(answer, answer), model="m")
    assert out["attempts"] == 1
    assert any(w.startswith("хук (первая фраза): 12 слов") for w in out["pacing"]), out["pacing"]
    request = LoopClient(answer, answer)
    propose_montage(store, plan["id"], client=request, model="m")
    assert "7. ТЕМП" in request.requests[0]["contents"][0]["parts"][0]["text"]


def test_build_app_promo_reports_pacing(tmp_path, monkeypatch):
    from app.agent_tools import ToolContext, run_tool
    from test_promo_scaffold import _canvas_with_assets

    store, plan, spec = _canvas_with_assets(tmp_path, monkeypatch)
    ctx = ToolContext(store=store, clip_plan_id=plan["id"])
    good, ok = run_tool(ctx, "build_app_promo", {"spec": spec, "dry_run": True})
    assert ok and "pacing" not in good, good.get("pacing")
    short = copy.deepcopy(spec)
    short["scenes"] = short["scenes"][:2]
    short["hook"] = ["Раз два три четыре", "пять шесть семь", "восемь девять десять"]
    out, ok = run_tool(ctx, "build_app_promo", {"spec": short, "dry_run": True})
    assert ok, out
    assert any("сцен 2 — меньше 3" in w for w in out["pacing"]), out["pacing"]
    assert any(w.startswith("хук: 10 слов") for w in out["pacing"]), out["pacing"]
