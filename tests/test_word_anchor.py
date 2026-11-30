"""Якорь «на слове» (app/word_anchor.py): время слоя и ключа — по слову речи, пересчёт при смене субтитров и вырезах."""

from __future__ import annotations

from app import motion
from app.cuts import CutMap, remap_layers
from app.word_anchor import (
    find_word, keep_manual_moves, normalize_anchor, remap_anchored, resolve_layer, resolve_layers, word_match,
)

WORDS = [
    {"word": "Сегодня", "start": 0.5, "end": 0.9},
    {"word": "цена", "start": 1.0, "end": 1.4},
    {"word": "выросла", "start": 1.5, "end": 2.0},
    {"word": "Цена!", "start": 4.0, "end": 4.4},
    {"word": "о*********", "start": 5.0, "end": 5.6},
]


def _title(**extra):
    return {"id": "t", "type": "text", "start": 0.0, "end": 1.5, "props": {"text": "ЦЕНА"}, **extra}


def test_normalize_anchor_forms():
    assert normalize_anchor({"index": 12}) == {"index": 12}
    assert normalize_anchor("цена") == {"text": "цена"}
    assert normalize_anchor({"text": " цена ", "nth": 2, "offset": -0.1, "edge": "end"}) == {
        "text": "цена", "nth": 2, "offset": -0.1, "edge": "end"}
    assert normalize_anchor({"edge": "end"}) is None
    assert normalize_anchor({"index": 3, "offset": 99})["offset"] == 10.0


def test_normalizer_keeps_layer_and_key_anchors():
    layer = motion.normalize_layers([{
        "type": "text", "start": 1, "end": 3, "props": {"text": "x"},
        "at_word": {"text": "цена"}, "until_word": {"index": 2, "edge": "end"},
        "keys": {"scale": [{"t": 0, "v": 1}, {"t": 0.5, "v": 1.3, "at_word": {"text": "выросла"}}]},
    }])[0]
    assert layer["at_word"] == {"text": "цена"} and layer["until_word"] == {"index": 2, "edge": "end"}
    assert layer["keys"]["scale"][1]["at_word"] == {"text": "выросла"}
    assert "at_word" not in layer["keys"]["scale"][0]
    # Без якоря — поля не появляются (старые слои прежние).
    plain = motion.normalize_layers([{"type": "text", "start": 1, "end": 3, "props": {"text": "x"}}])[0]
    assert "at_word" not in plain and "until_word" not in plain


def test_find_word_by_index_text_and_censored():
    assert find_word({"index": 2}, WORDS) == 2
    assert find_word({"text": "цена", "nth": 2}, WORDS) == 3
    assert word_match("о*********", "обосралась") == 3
    assert find_word({"text": "обосралась"}, WORDS) == 4
    # Номер устарел (субтитры пересняли) — берётся ближайшее слово с тем же текстом.
    assert find_word({"index": 2, "text": "цена"}, WORDS) == 1
    assert find_word({"index": 99}, WORDS) is None
    assert find_word({"text": "нет такого"}, WORDS) is None


def test_resolve_layer_start_length_until_and_keys():
    layer = _title(at_word={"text": "цена", "offset": -0.1})
    out = resolve_layer(layer, WORDS)
    assert (out["start"], out["end"]) == (0.9, 2.4)  # длина 1.5 сохранена
    assert out["at_word"]["index"] == 1 and out["at_word"]["t"] == 1.0 and out["at_word"]["word"] == "цена"
    out = resolve_layer(_title(at_word={"index": 1}, until_word={"text": "цена", "nth": 2}), WORDS)
    assert (out["start"], out["end"]) == (1.0, 4.0)
    keyed = _title(at_word={"index": 0}, keys={"scale": [{"t": 0, "v": 1}, {"t": 0.2, "v": 1.4, "at_word": {"index": 2}}]})
    out = resolve_layer(keyed, WORDS)
    assert out["start"] == 0.5 and out["keys"]["scale"][1]["t"] == 1.0  # 1.5 − 0.5
    lost = resolve_layer(_title(at_word={"text": "нет такого"}), WORDS, notes=(notes := []))
    assert lost["start"] == 0.0 and lost["at_word"]["lost"] is True and notes


def test_resolve_follows_retranscribed_words():
    layer = resolve_layer(_title(at_word={"text": "выросла"}), WORDS)
    assert layer["start"] == 1.5
    moved = [dict(w, start=w["start"] + 0.7, end=w["end"] + 0.7) for w in WORDS]
    again = resolve_layers([layer], moved)[0]
    assert again["start"] == 2.2 and again["at_word"]["t"] == 2.2


def test_manual_move_becomes_offset():
    saved = resolve_layer(_title(at_word={"text": "цена"}), WORDS)
    dragged = {**saved, "start": saved["start"] + 0.3, "end": saved["end"] + 0.3}
    kept = keep_manual_moves([dragged], [saved])[0]
    assert kept["at_word"]["offset"] == 0.3
    assert resolve_layer(kept, WORDS)["start"] == 1.3
    # Унесли дальше 10 с от слова — якорь снят.
    far = {**saved, "start": 30.0, "end": 31.5}
    assert "at_word" not in keep_manual_moves([far], [saved])[0]


def test_cuts_reresolve_anchor_and_keep_length():
    layer = resolve_layer(_title(at_word={"text": "цена", "nth": 2}), WORDS)  # 4.0..5.5
    mapper = CutMap([{"start": 2.0, "end": 3.0}])
    out = remap_layers([layer], mapper)[0]
    assert (out["start"], out["end"]) == (3.0, 4.5) and out["at_word"]["t"] == 3.0
    # Вырез прошёл через сам слой: обычный слой укоротился бы, слой на слове держит длину.
    through = resolve_layer(_title(at_word={"index": 0}, end=3.0), WORDS)  # 0.5..3.5
    out = remap_layers([through], CutMap([{"start": 1.6, "end": 2.6}]))[0]
    assert (out["start"], out["end"]) == (0.5, 3.5)
    plain = remap_layers([{**through, "at_word": None}], CutMap([{"start": 1.6, "end": 2.6}]))[0]
    assert plain["end"] - plain["start"] < 3.0


def test_word_inside_cut_drops_layer():
    layer = resolve_layer(_title(at_word={"text": "выросла"}), WORDS)  # слово 1.5
    assert remap_anchored(layer, CutMap([{"start": 1.4, "end": 2.1}])) == {}
    assert remap_layers([layer], CutMap([{"start": 1.4, "end": 2.1}])) == []


def test_store_reanchors_on_subtitle_change_and_save(tmp_path, monkeypatch):
    from test_api_pipeline import _require_ffmpeg
    from test_clip_spec import _setup

    _require_ffmpeg()
    _client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    store.set_clip_plan_subtitles(plan["id"], {"words": WORDS, "lines": [{"start": 0.5, "end": 5.6, "text": "x"}],
                                               "duration": 10.0})
    render = dict(store.get_clip_plan(plan["id"])["render_settings"] or {})
    fresh = store.set_clip_plan_render_settings(plan["id"], {**render, "layers": [
        {**_title(), "at_word": {"text": "выросла", "offset": -0.2}}]})
    layer = fresh["render_settings"]["layers"][0]
    assert layer["start"] == 1.3 and layer["at_word"]["t"] == 1.5
    # Слова сдвинулись (перераспознали) — слой поехал за словом без пересохранения слоёв.
    store.set_clip_plan_subtitles(plan["id"], {
        "words": [dict(w, start=w["start"] + 1.0, end=w["end"] + 1.0) for w in WORDS],
        "lines": [{"start": 1.5, "end": 6.6, "text": "x"}], "duration": 10.0})
    layer = store.get_clip_plan(plan["id"])["render_settings"]["layers"][0]
    assert layer["start"] == 2.3 and layer["at_word"]["t"] == 2.5
    # Сдвинули руками — остаётся, где поставили (новый offset).
    render = store.get_clip_plan(plan["id"])["render_settings"]
    moved = {**layer, "start": 3.0, "end": 4.5}
    fresh = store.set_clip_plan_render_settings(plan["id"], {**render, "layers": [moved]})
    layer = fresh["render_settings"]["layers"][0]
    assert layer["start"] == 3.0 and layer["at_word"]["offset"] == 0.5


def test_agent_update_layer_anchors_to_word(tmp_path, monkeypatch):
    from test_agent_tools import TITLE, _ctx
    from test_api_pipeline import _require_ffmpeg
    from test_clip_spec import _setup

    from app.agent_tools import run_tool

    _require_ffmpeg()
    _client, store, _source, plan, _a, _b = _setup(tmp_path, monkeypatch)
    store.set_clip_plan_subtitles(plan["id"], {
        "words": WORDS, "lines": [{"start": 0.5, "end": 2.0, "text": "Сегодня цена выросла"},
                                  {"start": 4.0, "end": 5.6, "text": "Цена! о*********"}], "duration": 10.0})
    ctx = _ctx(store, plan["id"])
    out, ok = run_tool(ctx, "add_layers", {"layers": [{**TITLE, "id": "hook", "at_word": {"text": "выросла"}}]})
    assert ok, out
    layer = store.get_clip_plan(plan["id"])["render_settings"]["layers"][0]
    assert layer["start"] == 1.5 and layer["at_word"]["index"] == 2
    out, ok = run_tool(ctx, "update_layer", {"id": "hook", "patch": {"at_word": {"text": "цена", "nth": 2}}})
    assert ok, out
    assert out["layer"]["start"] == 4.0 and out["layer"]["at_word"]["index"] == 3
    out, ok = run_tool(ctx, "update_layer", {"id": "hook", "patch": {"at_word": None}})
    assert ok, out
    assert "at_word" not in out["layer"] and out["layer"]["start"] == 4.0
