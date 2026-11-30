"""Моушн по плану (app/motion_lint*.py, идеи bang-motion): анти-презентация, кегль на телефоне, «названное —
показано», живость кадра; формат критика «проблема → правка с числами» и режим «один дефект за круг».

Синтетические слои без медиа: каждая проверка — случай, где находка есть, и случай, где её нет."""

from __future__ import annotations

import pytest

from app import gauntlet as G
from app import motion
from app import motion_lint as M
from app import motion_lint_ppt as PPT
from app import motion_lint_text as TXT
from app import render_critique as RC
from app.promo_lint import frame_of
from app.timebase import ClipClock


def _text(lid, text, start=0.0, end=3.0, size=100, anim="fade", out="fade", y=0.4, **extra):
    layer = {"id": lid, "type": "text", "start": start, "end": end, "x": 0.5, "y": y,
             "props": {"text": text, "size": size, **extra.pop("props", {})}, **extra}
    if anim:
        layer["in"] = {"type": anim, "duration": 0.4}
    if out:
        layer["out"] = {"type": out, "duration": 0.25}
    return layer


def _img(lid, start=0.0, end=6.0, w=1080, src="pack:pic", **extra):
    return {"id": lid, "type": "image", "start": start, "end": end, "x": 0.5, "y": 0.5,
            "props": {"src": src, "w": w, **extra.pop("props", {})}, **extra}


def _norm(layers):
    return motion.normalize_layers(layers)


def _scenes(layers, duration, canvas=True, joins=None, transition=None):
    with frame_of("9:16"):
        scenes = M.split_scenes(_norm(layers), duration, joins, canvas)
        M.resolve_join_kinds(scenes, transition)
    return scenes


def _ppt(layers, duration, canvas=True, camera=None, joins=None, transition=None):
    layers = _norm(layers)
    with frame_of("9:16"):
        scenes = M.split_scenes(layers, duration, joins, canvas)
        M.resolve_join_kinds(scenes, transition)
        return PPT.anti_ppt_findings(scenes, layers, motion.normalize_camera(camera or []), canvas, duration)


def _kinds(found):
    return [f.get("kind") for f in found]


# ---------------------------------------------------------------- сцены


def test_scenes_split_on_full_content_swap_and_joins():
    layers = [_text("a", "Раз", 0, 3), _text("b", "Два", 3, 6), _text("c", "Три", 6, 9)]
    scenes = _scenes(layers, 9.0)
    assert [(s["start"], s["end"]) for s in scenes] == [(0.0, 3.0), (3.0, 6.0), (6.0, 9.0)]
    assert scenes[1]["into"]["kind"] == "in:fade"
    # Перекрываются — одна сцена; стык кусков — своя метка с видом перехода стыка.
    one = _scenes([_text("a", "Раз", 0, 4), _text("b", "Два", 2, 6)], 6.0)
    assert len(one) == 1
    video = _scenes([_text("a", "Раз", 0, 6)], 6.0, canvas=False, joins=[(3.0, 0)],
                    transition={"type": "whippan"})
    assert len(video) == 2 and video[1]["into"]["kind"] == "join:whippan"


# ---------------------------------------------------------------- анти-презентация


def test_three_fade_only_scenes_read_as_slideshow():
    layers = [_text("a", "Раз", 0, 3), _text("b", "Два", 3, 6), _text("c", "Три", 6, 9)]
    found = [f for f in _ppt(layers, 9.0) if f["kind"] == "fade_run"]
    assert len(found) == 1 and found[0]["priority"] == "P1" and found[0]["scenes"] == 3
    assert found[0]["t"] == 0.0 and found[0]["until"] == 9.0 and "0.4 с" in found[0]["fix"]
    moving = [_text("a", "Раз", 0, 3), _text("b", "Два", 3, 6, anim="slideUp"), _text("c", "Три", 6, 9)]
    assert "fade_run" not in _kinds(_ppt(moving, 9.0))
    # У видео основы картинка движется сама — не судим.
    assert "fade_run" not in _kinds(_ppt(layers, 9.0, canvas=False))


def test_more_than_two_text_tiers_at_once():
    three = [_text("h", "Заголовок", 0, 3, size=140, anim=None), _text("s", "Подзаголовок", 0, 3, size=90, anim=None, y=0.55),
             _text("n", "сноска мелко", 0, 3, size=50, anim=None, y=0.7)]
    found = [f for f in _ppt(three, 3.0) if f["kind"] == "tiers"]
    assert found and found[0]["tiers"] == [140, 90, 50] and found[0]["layer"] == "s"
    assert "140" in found[0]["fix"] and "50" in found[0]["fix"]
    two = [_text("h", "Заголовок", 0, 3, size=140, anim=None), _text("s", "Почти такой же", 0, 3, size=125, anim=None, y=0.55),
           _text("n", "подпись", 0, 3, size=60, anim=None, y=0.7)]
    assert "tiers" not in _kinds(_ppt(two, 3.0))
    assert PPT.tiers_of([140, 125, 60]) == [[140, 125], [60]]


def test_ken_burns_as_the_only_motion():
    bg = _img("bg", 0, 6, keys={"scale": [{"t": 0, "v": 1.0}, {"t": 6, "v": 1.15}]})
    layers = [bg, _text("t", "Подпись", 0.5, 5.5)]
    found = [f for f in _ppt(layers, 6.0) if f["kind"] == "ken_burns"]
    assert len(found) == 1 and found[0]["priority"] == "P1" and "×1.25" in found[0]["fix"]
    real = [bg, _text("t", "Подпись", 0.5, 5.5, anim="slideUp")]
    assert "ken_burns" not in _kinds(_ppt(real, 6.0))


def test_one_transition_kind_for_four_scenes():
    cut = [_text(c, c, i * 2, i * 2 + 2, anim=None, out=None) for i, c in enumerate("abcd")]
    found = [f for f in _ppt(cut, 8.0) if f["kind"] == "transitions"]
    assert found and found[0]["transition"] == "cut" and "whippan 0.2 с" in found[0]["fix"]
    # Один стык — перетекание (слой transition): видов уже два.
    mixed = [_text("a", "a", 0, 2.55, anim=None, out=None),
             {"id": "tr", "type": "transition", "start": 2.0, "end": 2.55, "props": {"kind": "push_slide"}},
             _text("b", "b", 2.0, 4, anim=None, out=None), _text("c", "c", 4, 6, anim=None, out=None),
             _text("d", "d", 6, 8, anim=None, out=None)]
    scenes = _scenes(mixed, 8.0)
    assert len(scenes) == 4 and scenes[1]["into"]["kind"] == "flow:push_slide"
    assert "transitions" not in _kinds(_ppt(mixed, 8.0))
    # Три сцены — рано судить.
    assert "transitions" not in _kinds(_ppt(cut[:3], 6.0))


def test_invisible_zoom_below_1_08():
    weak = [{"t": 1.0, "zoom": 1.0}, {"t": 1.5, "zoom": 1.04}]
    found = [f for f in _ppt([_text("a", "Раз", 0, 3)], 3.0, camera=weak) if f["kind"] == "invisible_zoom"]
    assert found and found[0]["ratio"] == 1.04 and "×1.25 за 6 к" in found[0]["fix"]
    strong = [{"t": 1.0, "zoom": 1.0}, {"t": 1.5, "zoom": 1.25}]
    drift = [{"t": 0.0, "zoom": 1.0}, {"t": 3.0, "zoom": 1.04}]  # медленный дрейф-«живость» — можно
    for cam in (strong, drift):
        assert "invisible_zoom" not in _kinds(_ppt([_text("a", "Раз", 0, 3)], 3.0, camera=cam))
    # Наезд фоном во весь кадр — тоже камера.
    bg = _img("bg", 0, 3, keys={"scale": [{"t": 0, "v": 1.0}, {"t": 0.4, "v": 1.03}]})
    assert "invisible_zoom" in _kinds(_ppt([bg], 3.0))


def test_template_skeleton_hook_feature_feature_promise_logo_cta():
    texts = ["Устал от отчётов?", "✓ Отчёт за 1 клик", "✓ Экспорт в Excel", "Забудь о рутине навсегда", None,
             "Скачай сейчас"]
    layers = []
    for i, text in enumerate(texts):
        a, b = i * 2.0, i * 2.0 + 2.0
        layers.append(_img("brand_logo", a, b, w=300, src="pack:brand_logo") if text is None
                      else _text(f"s{i}", text, a, b, anim="slideUp"))
    with frame_of("9:16"):
        scenes = M.split_scenes(_norm(layers), 12.0, None, True)
        assert "".join(PPT.scene_role(s, i == 0) for i, s in enumerate(scenes)) == "HFFPLC"
    found = [f for f in _ppt(layers, 12.0) if f["kind"] == "skeleton"]
    assert found and found[0]["roles"] == "HFFPLC" and "CTA ≤ 1.4 с" in found[0]["fix"]
    story = list(layers)
    story[5] = _text("s5", "А потом он ушёл домой", 10, 12, anim="slideUp")
    assert "skeleton" not in _kinds(_ppt(story, 12.0))


# ---------------------------------------------------------------- текст на телефоне


def _phone(layers, canvas=True, ref_w=1080.0, duration=6.0):
    with frame_of("9:16"):
        return TXT.phone_text_findings(_norm(layers), duration, canvas, ref_w=ref_w)


def test_phone_text_sizes_main_label_and_hard_floor():
    hard = _phone([_text("tiny", "Совсем мелко", size=26)])
    assert hard[0]["priority"] == "P1" and hard[0]["mark"] == "✗" and "≥ 44" in hard[0]["fix"]
    small_main = _phone([_text("m", "Главная мысль", size=40)])
    assert small_main[0]["priority"] == "P2" and small_main[0]["kind"] == "size" and "props.size 40 → ≥ 44" in \
        small_main[0]["fix"]
    assert not _phone([_text("m", "Главная мысль", size=48)])
    label = _phone([_text("h", "Заголовок", size=120), _text("l", "подпись", size=32, y=0.6)])
    assert [f["layer"] for f in label] == ["l"] and "подпись" in label[0]["message"]
    assert not _phone([_text("h", "Заголовок", size=120), _text("l", "подпись", size=36, y=0.6)])


def test_phone_text_scales_other_widths_and_thin_weight():
    wide = _phone([_text("m", "Главная мысль", size=60)], ref_w=1920.0)
    assert wide and "×0.56" in wide[0]["message"]
    assert not _phone([_text("m", "Главная мысль", size=60)], ref_w=1080.0)
    thin = _phone([_text("m", "Тонкий шрифт", size=46, props={"weight": 300})])
    assert thin and "тонк" in thin[0]["message"] and "weight ≥ 600" in thin[0]["fix"]
    assert not _phone([_text("m", "Жирный шрифт", size=46, props={"weight": 800})])


def test_phone_text_stroke_and_bare_text_on_picture():
    thick = _phone([_text("m", "Толстая обводка", size=100, props={"stroke": {"color": "#000000", "width": 30}})])
    assert thick and thick[0]["kind"] == "stroke" and "8–12 px" in thick[0]["fix"]
    bare = _phone([_text("m", "Голый текст", size=60)], canvas=False)
    assert bare and bare[0]["kind"] == "support" and "обводка #000000 5 px" in bare[0]["fix"]
    stroked = _text("m", "С обводкой", size=60, props={"stroke": {"color": "#000000", "width": 4}})
    assert not _phone([stroked], canvas=False)
    assert not _phone([_text("m", "На ровном фоне", size=60)], canvas=True)


# ---------------------------------------------------------------- названное — показано


def _words(text, start=1.0, step=0.4):
    out = []
    for i, w in enumerate(text.split()):
        out.append({"t0": round(start + i * step, 2), "t1": round(start + i * step + 0.35, 2), "w": w})
    return out


def test_entities_extracted_by_cheap_heuristics():
    found = TXT.extract_entities(_words("Привет мы перешли на Notion и звонили Илону Маску это стоит 300 рублей "
                                        "смотри «Игра года» и МЧС"))
    kinds = {e["kind"]: e["text"] for e in found}
    assert kinds["brand"] == "Notion" and kinds["name"] == "Илону Маску" and kinds["number"] == "300 рублей"
    assert kinds["quote"] == "Игра года" and kinds["abbr"] == "МЧС"
    assert all(e["text"] != "Привет" for e in found)  # начало фразы с заглавной — не имя


def test_named_entity_must_be_shown():
    words = _words("мы перешли на Notion в прошлом году")
    missing, info = TXT.entity_findings(words, [])
    assert len(missing) == 1 and missing[0]["entity"] == "Notion" and missing[0]["priority"] == "P2"
    assert missing[0]["severity"] == "warn" and "add_layers image" in missing[0]["fix"] and info["missing"] == 1
    t = missing[0]["t"]
    titled = _norm([_text("brand", "Notion", t - 1.0, t + 1.0)])
    assert not TXT.entity_findings(words, titled)[0]
    picture = _norm([_img("shot", t - 0.5, t + 2.0, props={"asset_id": 7})])
    assert not TXT.entity_findings(words, picture, {"7": "логотип notion.png"})[0]
    # Подписанная картинка про другое — не засчитана; слой далеко по времени — тоже.
    assert TXT.entity_findings(words, picture, {"7": "кот на диване"})[0]
    far = _norm([_text("brand", "Notion", t + 3.0, t + 5.0)])
    assert TXT.entity_findings(words, far)[0]


def test_named_number_and_inflected_name():
    words = _words("это стоит 300 рублей а звонил Илону Маску")
    missing, _ = TXT.entity_findings(words, [])
    assert {f["kind"] for f in missing} == {"number", "name"}
    number = next(f for f in missing if f["kind"] == "number")
    assert "counter to 300" in number["fix"]
    shown = _norm([{"id": "c", "type": "counter", "start": 0, "end": 6, "props": {"to": 300, "suffix": " ₽"}},
                   _text("n", "Илон Маск", 2.0, 6.0)])
    assert not TXT.entity_findings(words, shown)[0]


# ---------------------------------------------------------------- живость


def _live(layers, duration, canvas=True, camera=None):
    layers = _norm(layers)
    with frame_of("9:16"):
        scenes = M.split_scenes(layers, duration, None, canvas)
        return M.liveness_findings(scenes, motion.normalize_camera(camera or []), canvas, duration)


def test_liveness_scene_without_motion():
    found = _live([_text("a", "Стоит и проявляется", 0, 4)], 4.0)
    assert found and found[0]["severity"] == "warn" and found[0]["priority"] == "P1"
    assert "ничего не меняет место" in found[0]["message"] and "×1.08" in found[0]["fix"]
    cam = [{"t": 0, "zoom": 1.0}, {"t": 4.0, "zoom": 1.06}]
    assert not _live([_text("a", "Стоит", 0, 4)], 4.0, camera=cam)
    assert not _live([_text("a", "Стоит", 0, 4)], 4.0, canvas=False)
    assert not _live([_text("a", "Короткая", 0, 2.4)], 2.4)


def test_liveness_long_still_after_entrance_and_dense_hint():
    found = _live([_text("a", "Въехал и замер", 0, 5, anim="slideUp")], 5.0)
    assert found and found[0]["priority"] == "P2" and "подряд" in found[0]["message"]
    floating = _text("a", "Плывёт", 0, 5, anim="slideUp", loop={"type": "float", "amount": 1})
    assert not _live([floating], 5.0)
    dense = [floating] + [_img(f"i{k}", 0, 5, w=200) for k in range(5)]
    hint = [f for f in _live(dense, 5.0) if f["severity"] == "info"]
    assert hint and "движутся 1" in hint[0]["message"]
    busy = [_img(f"i{k}", 0, 5, w=200, loop={"type": "float", "amount": 1}) for k in range(5)]
    assert not [f for f in _live(busy, 5.0) if f["severity"] == "info"]


def test_dedupe_layout_small_and_dead_overlap():
    items = [{"check": "phone_text", "kind": "size", "layer": "t", "t": 1.0},
             {"check": "layout", "kind": "small", "layer": "t", "t": 1.0},
             {"check": "layout", "kind": "small", "layer": "other", "t": 1.0},
             {"check": "dead", "t": 0.0, "until": 4.0},
             {"check": "liveness", "severity": "warn", "t": 0.5, "until": 4.0},
             {"check": "liveness", "severity": "warn", "t": 6.0, "until": 9.0}]
    kept = M.dedupe(items)
    assert [(f["check"], f.get("layer"), f.get("t")) for f in kept] == [
        ("phone_text", "t", 1.0), ("layout", "other", 1.0), ("dead", None, 0.0), ("liveness", None, 6.0)]


# ---------------------------------------------------------------- весь прогон lint_clip, HTTP и MCP


def test_lint_clip_runs_motion_checks(tmp_path, monkeypatch):
    from app import quality_lint as Q
    from app.agent_tools import ToolContext, run_tool
    from test_clip_spec import _setup

    client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    rs = dict(store.get_clip_plan(plan["id"])["render_settings"] or {})
    rs["layers"] = [_text("tiny", "Совсем мелко", 0, 2, size=24)]
    store.set_clip_plan_render_settings(plan["id"], rs)
    result = Q.lint_clip(store, plan["id"], checks=["anti_ppt", "phone_text", "entities", "liveness", "layout"],
                         media=False)
    phone = [f for f in result["findings"] if f["check"] == "phone_text"]
    assert phone and phone[0]["priority"] == "P1" and phone[0]["line"].startswith("P1 · t=")
    assert not [f for f in result["findings"] if f["check"] == "layout" and f.get("kind") == "small"]
    assert "liveness" in result["skipped"] and "scenes" in result
    body = client.get(f"/api/clip-plans/{plan['id']}/lint", params={"checks": "phone_text,ppt", "media": "false"})
    assert body.status_code == 200 and body.json()["checks"] == ["phone_text", "anti_ppt"]
    out, ok = run_tool(ToolContext(store=store, clip_plan_id=plan["id"]), "lint_clip",
                       {"checks": ["phone_text"], "media": False}, validate=True)
    assert ok and out["by_check"]["phone_text"] >= 1


# ---------------------------------------------------------------- критик: формат и один дефект


def test_gauntlet_items_problem_fix_with_numbers(tmp_path, monkeypatch):
    from app.settings import settings

    monkeypatch.setattr(settings, "runtime_dir", tmp_path / "runtime")
    out = G.add_round(5, items=[{"problem": "титр под кнопками TikTok", "fix": "поднять на 140 px", "severity": "P0"},
                                {"finding": "концовка обрывается → продлить", "severity": "P2"},
                                {"finding": "музыка громкая", "severity": "P1"}])
    items = out["entry"]["items"]
    assert items[0]["finding"] == "титр под кнопками TikTok → поднять на 140 px" and items[0]["numbers"] is True
    assert items[1]["fix"] == "продлить" and items[1]["numbers"] is False
    assert len(out["format_notes"]) == 2 and "нет чисел" in out["format_notes"][0]
    assert "нет правки" in out["format_notes"][1]
    assert out["rows"][0]["fix"] == "поднять на 140 px"
    clean = G.add_round(6, items=[{"finding": "голос тихий → +4 дБ", "severity": "P1"}])
    assert "format_notes" not in clean


def test_gauntlet_one_defect_per_round(tmp_path, monkeypatch):
    from app.settings import settings

    monkeypatch.setattr(settings, "runtime_dir", tmp_path / "runtime")
    first = G.add_round(8, one_defect=True, items=[
        {"finding": "мелкий титр → 44 px", "severity": "P2"},
        {"finding": "вспышка на 1.0 с → убрать кадр 31", "severity": "P0"},
        {"finding": "субтитры под лицом → y 0.7", "severity": "P1"}])
    assert [i["severity"] for i in first["entry"]["items"]] == ["P0"] and first["entry"]["mode"] == "one_defect"
    assert len(first["deferred"]) == 2 and "один дефект" in first["one_defect_note"]
    # Режим запомнен: прошлый пункт отмечается, из новых — один худший.
    second = G.add_round(8, items=[{"id": "2", "finding": "вспышка", "status": "fixed"},
                                   {"finding": "мелкий титр → 44 px", "severity": "P2"},
                                   {"finding": "субтитры под лицом → y 0.7", "severity": "P1", "regression": True}])
    kept = second["entry"]["items"]
    assert [(i["status"], i["severity"]) for i in kept] == [("fixed", "P1"), ("not_fixed", "P1")]
    assert second["entry"]["verdict"] == "ещё проход"
    off = G.add_round(8, one_defect=False, items=["а", "б"])
    assert len(off["entry"]["items"]) == 2 and "deferred" not in off
    assert G.worst_first([{"severity": "P1"}, {"severity": "P1", "regression": True}])[0]["regression"]


def test_critic_one_defect_and_numbers():
    raw = {"verdict": "ещё проход", "summary": "s", "issues": [
        {"priority": "P2", "t": "5", "where": "титр", "problem": "мелко", "change": "крупнее"},
        {"priority": "P0", "t": "1", "where": "кадр", "problem": "вспышка", "change": "убрать кадр 31"},
        {"priority": "P1", "t": "3", "where": "звук", "problem": "тихо", "change": "+4 дБ"}]}
    one = RC.clean_report(raw, [], one_defect=True)
    assert [x["priority"] for x in one["issues"]] == ["P0"] and one["deferred"] == 2 and one["mode"] == "one_defect"
    assert one["issues"][0]["numbers"] is True and "format_note" not in one
    full = RC.clean_report(raw, [])
    assert len(full["issues"]) == 3 and "deferred" not in full and "пункт(ов) 3" in full["format_note"]
    prompt = RC.build_prompt("бриф", {"rules": "r"}, {}, 10.0, [], one_defect=True)
    assert "ОДИН ДЕФЕКТ" in prompt and "с числами" in prompt
    assert "ОДИН ДЕФЕКТ" not in RC.build_prompt("бриф", {"rules": "r"}, {}, 10.0, [])


@pytest.mark.parametrize("name", ["ppt", "readability", "named", "alive"])
def test_check_aliases(name):
    from app.quality_lint_base import normalize_checks

    assert normalize_checks([name])[0] in M.MOTION_CHECKS
