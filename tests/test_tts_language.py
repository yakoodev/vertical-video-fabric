"""Язык речи Polza TTS (language_code): без сети и без денег — HTTP подменён.

Промо витубики 07–08.12: eleven-v4 без ``language_code`` читал русскую фразу с латиницей («Live2D») с английским
акцентом; помогло только ``language_code: "ru"``. Сервис теперь шлёт его сам (auto — по тексту) и только моделям,
которые его принимают (GET /models: из TTS-моделей Polza — лишь elevenlabs/eleven-v4).
"""

from __future__ import annotations

import base64

import httpx
import pytest

from app import dubbing
from app import tts_language as TL


def _fake_post(calls: list[dict], status: int = 200, reject_language: bool = False):
    def post(url, headers=None, json=None, timeout=None):  # noqa: A002 - как у httpx
        calls.append(dict(json or {}))
        if reject_language and "language_code" in (json or {}):
            return httpx.Response(400, json={"error": {"message": "unknown parameter language_code"}},
                                  request=httpx.Request("POST", url))
        return httpx.Response(status, json={"audio": base64.b64encode(b"ID3fake").decode(), "contentType": "audio/mpeg",
                                            "usage": {"characters": len((json or {}).get("input", "")),
                                                      "cost_rub": 0.01}},
                              request=httpx.Request("POST", url))

    return post


def _tts(model="elevenlabs/eleven-v4", language=None):
    return dubbing.PolzaTTS(model=model, voice="brian", api_key="k", base_url="https://x/api/v1", language=language)


# --------------------------------------------------------------------------- правила


def test_detect_by_letters():
    assert TL.detect("Скачай Live2D модель прямо сейчас") == "ru"
    assert TL.detect("PNGTuber") == "en"
    assert TL.detect("Download the app from the Бут store please") == ""  # перевес латиницы — решает модель
    assert TL.detect("2026 — 10%") == ""


def test_normalize_aliases_and_refusal():
    assert TL.normalize(None) == "auto" and TL.normalize("Русский") == "ru" and TL.normalize("EN") == "en"
    with pytest.raises(ValueError, match="auto, ru, en"):
        TL.normalize("de")


def test_code_only_for_models_that_accept_it():
    assert TL.code_for("elevenlabs/eleven-v4", "auto", "Скачай Live2D") == "ru"
    assert TL.code_for("elevenlabs/eleven-v4", "en", "Скачай Live2D") == "en"  # явный выбор сильнее текста
    assert TL.code_for("openai/tts-1", "ru", "Скачай Live2D") == ""  # не принимает — не шлём
    assert TL.code_for("minimax/speech-2.8-hd", "auto", "Привет") == ""


# --------------------------------------------------------------------------- запрос


def test_polza_sends_ru_for_russian_text_with_latin(monkeypatch, tmp_path):
    calls: list[dict] = []
    monkeypatch.setattr(httpx, "post", _fake_post(calls))
    tts = _tts()
    speech = tts.synthesize("Скачай Live2D модель", tmp_path / "a.mp3")
    assert calls[0]["language_code"] == "ru" and speech.raw_usage["language_code"] == "ru"
    assert tts.last_language == "ru"


def test_polza_other_model_request_unchanged(monkeypatch, tmp_path):
    calls: list[dict] = []
    monkeypatch.setattr(httpx, "post", _fake_post(calls))
    _tts(model="openai/tts-1", language="ru").synthesize("Скачай Live2D модель", tmp_path / "a.mp3")
    assert "language_code" not in calls[0]
    assert set(calls[0]) == {"model", "input", "voice", "response_format"}


def test_polza_language_rejected_retries_without_it(monkeypatch, tmp_path):
    calls: list[dict] = []
    monkeypatch.setattr(httpx, "post", _fake_post(calls, reject_language=True))
    tts = _tts()
    speech = tts.synthesize("Привет, мир", tmp_path / "a.mp3")
    assert len(calls) == 2 and "language_code" in calls[0] and "language_code" not in calls[1]
    assert speech.path.read_bytes() == b"ID3fake" and tts.last_language == ""


def test_setting_default_and_bad_value(monkeypatch):
    monkeypatch.setattr(dubbing.settings, "polza_tts_language", "en")
    assert _tts().language == "en"
    with pytest.raises(dubbing.DubError, match="language"):
        _tts(language="klingon")


def test_pinned_keeps_phrase_language_for_markup_parts():
    """Разметка режет реплику: кусок «Live2D» отдельно ушёл бы как en — язык решается по всей реплике."""
    tts = _tts()
    assert tts.language_for("Live2D") == "en"
    pinned = TL.pinned(tts, "Скачай Live2D модель")
    assert pinned.language_for("Live2D") == "ru"
    assert TL.pinned(_tts(model="openai/tts-1"), "Скачай").language == "auto"  # без языка — тот же провайдер
    assert TL.cache_tag(tts, "Скачай Live2D") == "|lang:ru" and TL.cache_tag(object(), "x") == ""


def test_markup_speak_sends_one_language_for_all_parts(monkeypatch, tmp_path):
    from app import voice_markup as VM

    sent: list[str] = []

    class Rec(dubbing.PolzaTTS):
        def synthesize(self, text, out_path):
            sent.append(self.language_for(text))
            out_path.write_bytes(b"")
            raise RuntimeError("stop")  # сам звук не нужен: важен язык каждого куска

    tts = Rec(model="elevenlabs/eleven-v4", voice="brian", api_key="k", base_url="https://x")
    rendered = VM.Rendered("elevenlabs", [VM.Part("speech", "Скачай"), VM.Part("silence", "", sec=0.3),
                                          VM.Part("speech", "Live2D")])
    with pytest.raises(RuntimeError):
        VM.speak(tts, rendered, tmp_path / "x.mp3")
    assert sent == ["ru"]


# --------------------------------------------------------------------------- входы сервиса


def test_preview_estimate_shows_language_and_voice_catalog():
    out = dubbing.tts_preview(None, provider="polza", text="Скачай Live2D модель", tts=_tts())
    assert out["status"] == "estimate" and out["language"] == "ru"
    cat = dubbing.voice_catalog()
    assert [x["id"] for x in cat["language"]["languages"]] == ["auto", "ru", "en"]
    assert "elevenlabs/eleven-v4" in cat["language"]["models"]
    polza = next(p for p in cat["providers"] if p["id"] == "polza")
    assert polza["language_models"] == ["elevenlabs/eleven-v4"]


def test_get_tts_provider_passes_language():
    assert dubbing.get_tts_provider("polza", language="en").language == "en"
    assert dubbing.get_tts_provider("gemini", language="ru").name == "gemini"  # Gemini язык решает сам


def test_tools_have_language_argument():
    from app.agent_tools import get_tool

    for name in ("add_voiceover", "dub_clip", "tts_preview"):
        assert get_tool(name).parameters["properties"]["language"]["enum"] == ["auto", "ru", "en"]


def test_character_and_mascot_voice_keep_language():
    from app import aivideo_cast, explainer_mascots
    from app.aivideo_prompts import _line_key

    assert aivideo_cast._voice({"provider": "polza", "language": "Русский"})["language"] == "ru"
    assert "language" not in aivideo_cast._voice({"provider": "polza", "language": "auto"})
    assert explainer_mascots._voice({"provider": "polza", "language": "en"})["language"] == "en"
    voice = {"provider": "polza", "model": "elevenlabs/eleven-v4", "voice": "brian"}
    assert _line_key(voice, "x") == "polza|elevenlabs/eleven-v4|brian|x"  # старые записи находятся как раньше
    assert _line_key({**voice, "language": "ru"}, "x").endswith("|lang:ru")
    mascot = explainer_mascots.mascot_voice(None, {"voice": {"provider": "polza", "language": "ru"}})
    assert mascot["language"] == "ru"
