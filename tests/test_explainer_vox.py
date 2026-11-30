"""Скелет «вокс» у объяснялок (app/explainer_vox.py) и числа словами для голоса (app/ru_numbers.py).

Сети нет: Gemini — подделка, сборка — сухой прогон (тон вместо голоса, слова по длине текста)."""

from __future__ import annotations

import json

import pytest

from app import explainer as E
from app import explainer_gates as GT
from app import explainer_gen as X
from app import explainer_vox as VX
from app import ru_numbers as RN
from test_explainer import _setup, env  # noqa: F401

VOX = [
    {"kind": "cold_open", "text": "В 1969 году двенадцать человек впервые увидели Землю целиком из окна корабля, и почти "
                                  "каждый из них потом говорил одно и то же: планета оказалась крошечной и хрупкой."},
    {"kind": "go_back", "text": "Чтобы понять, почему этот взгляд так меняет людей, вернёмся на шестьдесят лет назад, "
                                "когда никто ещё не видел планету со стороны, а карты рисовали по рассказам моряков и "
                                "путников."},
    {"kind": "build_up", "text": "Сначала люди поднимали камеры на воздушных шарах, потом на ракетах, и каждый новый "
                                 "снимок был выше прежнего. Горизонт понемногу изгибался, небо темнело, а Земля из "
                                 "плоской становилась круглой."},
    {"kind": "complication", "text": "Но фотографии не передавали главного. Астронавты возвращались и не могли "
                                     "объяснить, что почувствовали, а учёные спорили, не выдумка ли это, ведь приборы "
                                     "ничего необычного в их телах не находили."},
    {"kind": "resolution", "text": "Сегодня это называют эффектом обзора, и его изучают всерьёз: люди, увидевшие "
                                   "планету целиком, чаще берегут природу и друг друга. А ты бы полетел посмотреть на "
                                   "Землю со стороны?"},
]


# --------------------------------------------------------------------------- #
# Числа словами
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("n, words", [
    (0, "ноль"), (1, "один"), (12, "двенадцать"), (21, "двадцать один"), (40, "сорок"), (100, "сто"),
    (115, "сто пятнадцать"), (999, "девятьсот девяносто девять"), (1000, "тысяча"), (1001, "тысяча один"),
    (1969, "тысяча девятьсот шестьдесят девять"), (2000, "две тысячи"), (5000, "пять тысяч"),
    (21000, "двадцать одна тысяча"), (1_000_000, "один миллион"),
    (2_345_678, "два миллиона триста сорок пять тысяч шестьсот семьдесят восемь"),
])
def test_number_words(n, words):
    assert RN.number_words(n) == words


def test_feminine_and_plural_forms():
    assert RN.number_words(2, "f") == "две" and RN.number_words(1, "f") == "одна"
    assert [RN.plural(n, ("процент", "процента", "процентов")) for n in (1, 2, 5, 11, 21, 104, 112)] == [
        "процент", "процента", "процентов", "процентов", "процент", "процента", "процентов"]


@pytest.mark.parametrize("n, case, words", [
    (1969, "prep", "тысяча девятьсот шестьдесят девятом"), (1969, "nom", "тысяча девятьсот шестьдесят девятый"),
    (2003, "gen", "две тысячи третьего"), (1940, "prep", "тысяча девятьсот сороковом"),
    (2000, "prep", "двухтысячном"), (1900, "nom", "тысяча девятисотый"), (3, "nom", "третий"),
])
def test_ordinal_words(n, case, words):
    assert RN.ordinal_words(n, case) == words


def test_spell_numbers_in_text():
    said = RN.spell_numbers("В 1969 году сели 2 человека, 30% ждали с 07:30 до 9:05, это 7,5 часа и 10 000 км. 3D.")
    assert said == ("В тысяча девятьсот шестьдесят девятом году сели два человека, тридцать процентов ждали с семь "
                    "тридцать до девять ноль пять, это семь целых пять десятых часа и десять тысяч км. 3D.")
    assert RN.spell_numbers("с 2001 года, 2 года") == "с две тысячи первого года, два года"
    assert RN.spell_numbers("ровно 1%") == "ровно один процент"
    assert not RN.has_digits(RN.spell_numbers("12 и 1,25"))
    with pytest.raises(ValueError):
        RN.number_words(10 ** 16)


# --------------------------------------------------------------------------- #
# Скелет: нормализация и проверка
# --------------------------------------------------------------------------- #


def test_normalize_spells_numbers_and_checks_ok():
    script = VX.normalize_vox({"title": "Эффект обзора", "vox": VOX, "cta": "Подпишись!"})
    assert script["skeleton"] == "vox" and [s["kind"] for s in script["sections"]] == [*VX.VOX_BEATS, "cta"]
    assert "тысяча девятьсот шестьдесят девятом году" in script["sections"][0]["text"]
    assert script["spelled"][0]["kind"] == "cold_open" and not RN.has_digits(script["text"])
    report = VX.check(script)
    assert report["ok"] and report["findings"] == [] and report["missing"] == []
    assert all(VX.WORDS_MIN <= b["words"] <= VX.WORDS_MAX for b in report["beats"])
    assert "cold_open 31" in report["summary"]


def test_check_reports_word_counts_missing_and_order():
    beats = [VOX[1], {"kind": "cold_open", "text": "Коротко и без факта."}, VOX[3]]
    report = VX.check(VX.normalize_vox({"vox": beats}))
    kinds = {f["kind"] for f in report["findings"]}
    assert report["missing"] == ["build_up", "resolution"] and not report["ok"]
    assert {"missing_beat", "beat_words", "beat_order", "cold_open_fact"} <= kinds
    short = next(f for f in report["findings"] if f["kind"] == "beat_words")
    assert short["beat"] == "cold_open" and short["words"] == 4 and "мало" in short["message"]
    no_turn = VX.check(VX.normalize_vox({"vox": [*VOX[:1], {"kind": "go_back", "text": VOX[2]["text"]}, *VOX[2:]]}))
    assert any(f["kind"] == "go_back_phrase" for f in no_turn["findings"])


def test_beats_without_kind_follow_the_skeleton_order():
    script = VX.normalize_vox({"skeleton": "vox", "beats": [b["text"] for b in VOX]})
    assert [s["kind"] for s in script["sections"]] == list(VX.VOX_BEATS)


# --------------------------------------------------------------------------- #
# Время по замеренному голосу
# --------------------------------------------------------------------------- #


def _words(script: dict, sec_per_word: dict[str, float]) -> list[dict]:
    out, t = [], 0.2
    for sec in script["sections"]:
        for w in sec["text"].split():
            d = sec_per_word.get(sec["kind"], 0.4)
            out.append({"word": w, "start": round(t, 3), "end": round(t + d * 0.9, 3)})
            t += d
    return out


def test_beat_timing_and_scene_fit_follow_measured_voice():
    script = VX.normalize_vox({"vox": VOX})
    words = _words(script, {"cold_open": 0.5, "complication": 0.3})
    timing = VX.beat_timing(script, words)
    assert [t["kind"] for t in timing] == list(VX.VOX_BEATS)
    n_cold = len(script["sections"][0]["text"].split())
    assert timing[0]["sec"] == pytest.approx(n_cold * 0.5, abs=0.05)
    assert all(a["end"] == b["start"] for a, b in zip(timing, timing[1:]))
    # План: у каждого бита 2 сцены по 5 с (10 с) — после замера сумма сцен бита = его голос, пропорции те же.
    scenes = [{"beat": k, "duration": d} for k in VX.VOX_BEATS for d in (4.0, 6.0)]
    fitted = VX.fit_scene_durations(scenes, timing)
    for kind, item in zip(VX.VOX_BEATS, timing):
        mine = [s for s in fitted if s["beat"] == kind]
        assert sum(s["duration"] for s in mine) == pytest.approx(item["sec"], abs=0.02)
        assert mine[0]["duration"] / mine[1]["duration"] == pytest.approx(4 / 6, rel=0.02)
        assert mine[0]["planned_duration"] == 4.0 and mine[0]["scale"] == pytest.approx(item["sec"] / 10, abs=1e-3)
    # Сцена без бита — как была.
    assert VX.fit_scene_durations([{"beat": "other", "duration": 3}], timing)[0]["duration"] == 3


# --------------------------------------------------------------------------- #
# Конвейер: Gemini пишет скелетом, шаг «Текст до озвучки» видит находки, сборка — время по голосу
# --------------------------------------------------------------------------- #


class VoxGemini:
    def __init__(self, beats=VOX):
        self.beats = beats
        self.rules: list[str] = []

    def generate_content(self, model, payload):
        props = payload["generationConfig"]["responseSchema"]["properties"]
        self.rules.append(payload["contents"][0]["parts"][0]["text"])
        if "claims" in props and "beats" in props:  # схема скелета «вокс»
            data = {"title": "Эффект обзора", "beats": self.beats, "cta": "Подпишись!"}
        else:  # план битов: позы по тегам библиотеки (без новых)
            context = json.loads(payload["contents"][0]["parts"][1]["text"])
            first = context["library"][0]["id"]
            data = {"beats": [{"i": b["i"], "pose_id": (b.get("candidates") or [first])[0]} for b in context["beats"]]}
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(data, ensure_ascii=False)}]}}]}


def test_vox_video_from_gemini_to_assembled_timeline(env):
    _client, store, tmp = env
    ids = _setup(store, tmp)
    gemini = VoxGemini()
    video = X.create(store, ids["mascot_id"], "эффект обзора", 70, options={"skeleton": "vox"}, run=True,
                     client=gemini)
    assert video["status"] == "done", video["error"]
    assert gemini.rules[0] == VX.VOX_RULES
    script = video["script"]
    assert script["skeleton"] == "vox" and script["source"] == "gemini"
    assert not RN.has_digits(script["text"])
    vox = video["timeline"]["vox"]
    assert [b["kind"] for b in vox["beats"]] == [*VX.VOX_BEATS, "cta"]
    assert all(b["measured_sec"] > 0 and b["planned_sec"] > 0 for b in vox["beats"])
    assert vox["scenes"] and all(s["duration"] > 0 for s in vox["scenes"])
    state = GT.view(store, video["id"])
    assert state["skeleton"]["ok"] and next(g for g in state["gates"] if g["gate"] == "script")["findings"] == []


def test_gate_findings_for_a_broken_skeleton_and_long_duration_limit(env):
    _client, store, tmp = env
    ids = _setup(store, tmp)
    with pytest.raises(E.ExplError, match="30–60"):
        X.create(store, ids["mascot_id"], "тема", 80)
    video = X.create(store, ids["mascot_id"], "эффект обзора", 80, options={"skeleton": "vox"})
    X.set_script(store, video["id"], {"skeleton": "vox", "beats": VOX[:2]})
    state = GT.view(store, video["id"])
    findings = next(g for g in state["gates"] if g["gate"] == "script")["findings"]
    assert {f["beat"] for f in findings if f["kind"] == "missing_beat"} == {"build_up", "complication", "resolution"}
    assert "нет: build_up" in state["skeleton"]["summary"]
    question = GT._question(store, E.get_video(store, video["id"]),
                            {"gate": "script", "label": "Текст", "content": {"text": "…"}}, state["sources"], None)
    assert "Скелет «вокс»" in question and "нет бита" in question


def test_explainer_tools_take_vox_beats(env):
    from app.agent_tools import ToolContext, run_tool

    _client, store, tmp = env
    ids = _setup(store, tmp)
    out, ok = run_tool(ToolContext(store=store), "explainer_create",
                       {"mascot_id": ids["mascot_id"], "topic": "эффект обзора", "vox": VOX}, validate=True)
    assert ok, out
    video = E.get_video(store, out["video_id"])
    assert video["options"]["skeleton"] == "vox" and video["duration_target"] == 70
    assert video["script"]["skeleton"] == "vox" and len(video["script"]["sections"]) == 5
