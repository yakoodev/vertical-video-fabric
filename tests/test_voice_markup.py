"""Единая разметка реплик (app/voice_markup.py): разбор в промежуточное представление и строки каждого движка.

Платные и сетевые TTS не вызываются: синтез — тон ffmpeg-ом (FakeTTS из test_voiceover), Whisper подменён.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app import voice_markup as M
from app.agent_tools import ToolContext, run_tool
from app.dubbing import Speech
from test_voiceover import FakeTTS, _layers, canvas  # noqa: F401 - фикстура canvas

LINE = "Это [шёпотом] секрет [пауза 0.8] и *очень* важный +замок зам+ок… [медленно]тише едешь[/медленно] дальше."


# --------------------------------------------------------------------------- разбор


def test_plain_text_drops_markup_and_keeps_punctuation():
    line = M.parse(LINE)
    assert line.plain() == "Это секрет и очень важный замок замок… тише едешь дальше."
    assert line.emotion == "whisper" and line.marked and line.warnings == []


@pytest.mark.parametrize("tag, sec", [("[пауза]", 0.5), ("[пауза 0.8]", 0.8), ("[пауза 0,8]", 0.8),
                                      ("[пауза 300 мс]", 0.3), ("[пауза 1 с]", 1.0), ("[Пауза 2с]", 2.0)])
def test_pause_variants(tag, sec):
    line = M.parse(f"Раз {tag} два")
    pauses = [p for p in line.pieces if p.kind == "pause"]
    assert [p.sec for p in pauses] == [sec] and not pauses[0].soft
    assert line.plain() == "Раз два"


def test_pause_out_of_range_is_clamped_with_warning():
    line = M.parse("Раз [пауза 9] два")
    assert [p.sec for p in line.pieces if p.kind == "pause"] == [3.0]
    assert "вне 0.1–3 с" in line.warnings[0]


def test_ellipsis_is_soft_pause():
    for raw in ("Ну… да", "Ну... да"):
        line = M.parse(raw)
        assert [(p.kind, p.soft) for p in line.pieces if p.kind == "pause"] == [("pause", True)]
        assert line.plain() == raw  # мягкая пауза — та же пунктуация, что написана
        assert M.render(line, "gemini").text == raw


def test_edge_pauses_become_pause_before_and_after():
    line = M.parse("[пауза 1] Привет [пауза 0.7]")
    assert line.lead_pause == 1.0 and line.tail_pause == 0.7
    assert [p.kind for p in line.pieces] == ["text"] and line.plain() == "Привет"


def test_rate_spans_emphasis_and_stress():
    line = M.parse("[быстро]раз +два[/быстро] *три четыре* зам+ок замо́к")
    words = [(p.text, p.rate, p.emph, p.stress) for p in line.pieces if p.kind == "text" and p.text.strip()]
    assert ("два", "fast", True, None) in words
    assert ("три", None, True, None) in words and ("четыре", None, True, None) in words
    assert ("замок", None, False, 3) in [w for w in words if w[0] == "замок"][:1]
    assert [w[3] for w in words if w[0] == "замок"] == [3, 3]  # плюс и готовый знак ударения — одно и то же


def test_plus_not_before_vowel_stays_literal():
    line = M.parse("C++ и 18+ и зам+к")
    assert line.plain() == "C++ и 18+ и зам+к"
    assert all(p.stress is None and not p.emph for p in line.pieces)


def test_unknown_tag_and_second_emotion_warn():
    line = M.parse("[радостно] Привет [смех] мир [устало]")
    assert line.emotion == "happy" and line.plain() == "Привет мир"
    assert any("[смех] не знаю" in w for w in line.warnings)
    assert any("одна эмоция на реплику" in w for w in line.warnings)


def test_unclosed_rate_and_stray_closing():
    line = M.parse("[медленно]раз два")
    assert {p.rate for p in line.pieces if p.kind == "text"} == {"slow"}
    assert "не закрыт" in line.warnings[0]
    assert "без открывающего" in M.parse("раз[/быстро] два").warnings[0]


def test_no_markup_is_untouched():
    raw = "Хочешь стать витубером, но нет своей модели?"
    line = M.parse(raw)
    assert not line.marked and line.plain() == raw
    r = M.render(line, "gemini")
    assert r.simple() and r.signature() == raw and r.warnings == []


# --------------------------------------------------------------------------- движки


def _parts(engine: str, raw: str = LINE, **kw) -> list[dict]:
    return [p.as_dict() for p in M.render(M.parse(raw), engine, **kw).parts]


def test_render_elevenlabs_v2_ssml_breaks_and_acute():
    r = M.render(M.parse(LINE), "elevenlabs")
    assert [p.as_dict() for p in r.parts] == [
        {"text": 'Это секрет <break time="0.8s" /> и очень важный замок замо́к…'},
        {"text": "тише едешь", "tempo": 0.88}, {"text": "дальше."}]
    assert any("эмоций не понимает" in w for w in r.warnings)
    assert any("акцент" in w for w in r.warnings)


def test_render_elevenlabs_v3_tags_caps_and_split_pause():
    assert _parts("elevenlabs_v3") == [
        {"text": "[whispers] Это секрет"}, {"silence": 0.8},
        {"text": "[whispers] и ОЧЕНЬ важный ЗАМОК замо́к…"},
        {"text": "[whispers] тише едешь", "tempo": 0.88}, {"text": "[whispers] дальше."}]
    assert _parts("elevenlabs_v3", "Раз [пауза 0.3] два") == [{"text": "Раз — два"}]


def test_render_gemini_without_and_with_style_hints():
    off = M.render(M.parse(LINE), "gemini", style_hints=False)
    assert [p.as_dict() for p in off.parts] == [
        {"text": "Это секрет"}, {"silence": 0.8}, {"text": "и очень важный замок замо́к…"},
        {"text": "тише едешь", "tempo": 0.88}, {"text": "дальше."}]
    assert off.instruction == "" and any("GEMINI_TTS_STYLE_HINTS" in w for w in off.warnings)
    on = M.render(M.parse("[шёпотом] Тише, все спят."), "gemini", style_hints=True)
    assert on.instruction == "Say in a quiet whisper:"
    assert on.text == "Say in a quiet whisper: Тише, все спят."
    assert M.without_instruction(on).text == "Тише, все спят."


def test_render_local_plus_stress_and_silences():
    r = M.render(M.parse("Это зам+ок [пауза 0.3] и +дом [шёпотом]"), "local")
    assert [p.as_dict() for p in r.parts] == [{"text": "Это зам+ок"}, {"silence": 0.3}, {"text": "и дом"}]
    assert any("эмоций не понимает" in w for w in r.warnings) and any("акцент" in w for w in r.warnings)


def test_render_generic_strips_stress_with_warning():
    r = M.render(M.parse("Это зам+ок"), "generic")
    assert r.text == "Это замок" and any("ударение" in w for w in r.warnings)


def test_engine_of_providers():
    class T:
        def __init__(self, name, model):
            self.name, self.model = name, model

    assert M.engine_of(T("gemini", "gemini-3.8-flash-tts")) == "gemini"
    assert M.engine_of(T("polza", "elevenlabs/eleven-v4")) == "elevenlabs_v3"
    assert M.engine_of(T("polza", "elevenlabs/eleven_v3")) == "elevenlabs_v3"
    assert M.engine_of(T("polza", "elevenlabs/eleven-multilingual-v2")) == "elevenlabs"
    assert M.engine_of(T("polza", "openai/tts-1")) == "generic"
    assert M.engine_of(T("none", "dry-run")) == "local"


# --------------------------------------------------------------------------- синтез и инструменты


class ToneTTS(FakeTTS):
    texts: list[str] = []

    def synthesize(self, text: str, out_path: Path) -> Speech:
        ToneTTS.texts.append(text)
        return super().synthesize(text, out_path)


def test_speak_splits_and_inserts_silence(tmp_path):
    from test_api_pipeline import _require_ffmpeg

    from app.dubbing import probe_duration
    from test_voiceover import voiceover_len

    _require_ffmpeg()
    ToneTTS.texts = []
    r = M.render(M.parse("Первая часть фразы [пауза 1.5] вторая часть"), "local")
    speech = M.speak(ToneTTS(), r, tmp_path / "out.mp3")
    assert ToneTTS.texts == ["Первая часть фразы", "вторая часть"]
    want = voiceover_len("Первая часть фразы") + 1.5 + voiceover_len("вторая часть")
    assert abs(probe_duration(speech.path) - want) < 0.15


def test_add_voiceover_with_markup(canvas, monkeypatch):  # noqa: F811
    from app import voiceover

    store, clip_id = canvas
    ToneTTS.texts = []
    monkeypatch.setattr(voiceover, "_tts", lambda provider, voice, model: ToneTTS())
    lines = [{"text": "Привет, это зам+ок."}, {"text": "[пауза 1] [шёпотом] Никому ни слова."}]
    out, ok = run_tool(ToolContext(store=store, clip_plan_id=clip_id), "add_voiceover",
                       {"lines": lines, "voice": "Aoede"}, validate=True)
    assert ok, out
    assert "Привет, это зам+ок." in ToneTTS.texts  # локальный диалект: ударение плюсом
    assert [r["text"] for r in out["lines"]] == ["Привет, это замок.", "Никому ни слова."]
    assert any("фраза 2" in w and "[шёпотом]" in w for w in out["markup_warnings"])
    layers = _layers(store, clip_id)
    assert layers["vo_2"]["props"]["markup"] == "[пауза 1] [шёпотом] Никому ни слова."
    assert layers["vo_2"]["props"]["markup_warnings"]
    # [пауза 1] в начале реплики — пауза перед ней: 0.35 по умолчанию + 1 с
    assert out["lines"][1]["speech"][0] - out["lines"][0]["speech"][1] >= 1.3
    words = [w["word"] for w in store.get_clip_plan_subtitles(clip_id)["words"]]
    assert "замок." in words and not any("[" in w or "+" in w for w in words)
    from app.voice_check import check_voiceover, reset_cache

    reset_cache()
    report = check_voiceover(store, clip_id, levels=False)
    assert any(f["code"] == "markup" and f["layer"] == "vo_2" for f in report["findings"])


def test_tts_preview_renders_markup(tmp_path, monkeypatch):
    from test_api_pipeline import _require_ffmpeg
    from test_data_foundation import _store

    from app.dubbing import tts_preview

    _require_ffmpeg()
    store = _store(tmp_path, monkeypatch)
    monkeypatch.setattr("app.montage_assets.assets_dir", lambda: (tmp_path / "a").mkdir(exist_ok=True) or tmp_path / "a")
    ToneTTS.texts = []
    out = tts_preview(store, text="Да [пауза 0.6] нет [радостно]", tts=ToneTTS())
    assert ToneTTS.texts == ["Да", "нет"]
    assert out["spoken"] == "Да нет" and out["markup_warnings"]
    assert "Текст озвучки: «Да нет»" in store.get_montage_asset(out["asset_id"])["description"]
