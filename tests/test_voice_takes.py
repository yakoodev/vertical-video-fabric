"""Дубли реплик и темп озвучки (app/voice_takes.py, app/voice_pace.py, check_voiceover pace).

Платный провайдер не вызывается: «синтез» — тон ffmpeg-ом, длина дубля задаётся тестом; «Whisper» раскладывает слова
текста по длине файла — так у каждого дубля свой темп.
"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
import pytest

from app import voice_asr, voice_check, voice_pace as P, voice_takes as VT, voiceover
from app.agent_tools import ToolContext, run_tool
from app.dubbing import Speech, probe_duration
from test_voiceover import _layers, _tone, canvas  # noqa: F401 - фикстура canvas

TEN = "Раз два три четыре пять шесть семь восемь девять десять."  # 10 слов: 4 с — 150 сл/мин


# --------------------------------------------------------------------------- темп


def test_parse_target_forms():
    assert P.parse_target("140-160") == (140.0, 160.0)
    assert P.parse_target("160–140") == (140.0, 160.0)
    assert P.parse_target([130, 150]) == (130.0, 150.0)
    assert P.parse_target({"min": 120, "max": 150}) == (120.0, 150.0)
    for bad in ("быстро", [10, 20], "150-152", None, ""):
        assert P.parse_target(bad) is None


def test_speech_seconds_skip_long_pauses():
    words = [{"start": 0.0, "end": 0.4}, {"start": 0.5, "end": 1.0}, {"start": 2.0, "end": 2.5}]
    assert P.speech_seconds(words) == pytest.approx(1.5)  # 2.5 − дыра 1.0 с
    assert P.line_wpm("раз два три", words) == (120.0, 1.5, 3)


def test_severity_and_advice_text():
    target = (140.0, 160.0)
    assert P.severity(150, target) is None
    assert P.severity(170, target) == "info" and P.severity(190, target) == "warn"
    assert P.severity(125, target) == "info" and P.severity(105, target) == "warn"
    problem, fix = P.advice(7, 190.0, target)
    assert problem == "реплика 7: 190 сл/мин — быстрее цели 140–160"
    assert "разбей" in fix and "[пауза" in fix
    assert "медленнее" in P.advice(3, 100.0, target)[0]


def test_pace_findings_per_line_and_clip():
    def words(n, sec, t0=0.0):
        step = sec / n
        return [{"word": "слово", "start": t0 + i * step, "end": t0 + (i + 1) * step - 0.02} for i in range(n)]

    lines = [{"n": 1, "layer": "vo_1", "t": 0.0, "text": TEN, "heard": words(10, 4.0)},
             {"n": 2, "layer": "vo_2", "t": 5.0, "text": TEN, "heard": words(10, 3.0, 5.0)},  # 200 сл/мин
             {"n": 3, "layer": "vo_3", "t": 9.0, "text": "Коротко и ясно.", "heard": words(3, 0.6, 9.0)}]
    found, summary = P.findings(lines, (140.0, 160.0), "по умолчанию", voice_check._finding)
    assert [(f["code"], f["severity"], f["layer"]) for f in found if f["code"] == "pace"] == [("pace", "warn", "vo_2")]
    assert found[0]["message"].startswith("реплика 2: 20") and found[0]["fix"]
    assert summary["lines"][2]["judged"] is False  # 3 слова — не судим
    assert summary["target"] == [140.0, 160.0]


def test_target_order_and_brief_field(monkeypatch):
    from app.projects_brief import merge_brief, normalize_brief

    assert P.target_for(override="120-140") == ((120.0, 140.0), "pace_wpm")
    assert P.target_for()[0] == P.DEFAULT_WPM
    monkeypatch.setitem(P.VOICE_WPM, "aoede", (130.0, 150.0))
    assert P.target_for(voice="Aoede") == ((130.0, 150.0), "голос Aoede")
    with pytest.raises(ValueError):
        merge_brief({}, {"narrator_pace": "очень быстро"})
    assert merge_brief({}, {"narrator_pace": "130–150"})["narrator_pace"] == "130-150"
    assert normalize_brief({"narrator_pace": "мусор"})["narrator_pace"] == ""


# --------------------------------------------------------------------------- брак звука и выбор


def _wav(path: Path, x: np.ndarray, rate: int = 16000) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
    return path


def test_artefacts_clipping_lead_silence_and_hole(tmp_path):
    from test_api_pipeline import _require_ffmpeg

    _require_ffmpeg()
    rate = 16000
    t = np.arange(rate * 3) / rate
    clean = 0.5 * np.sin(2 * np.pi * 200 * t)
    assert VT.artefacts(_wav(tmp_path / "clean.wav", clean)) == []
    loud = np.clip(3.0 * np.sin(2 * np.pi * 200 * t), -1, 1)
    assert any("клиппинг" in a for a in VT.artefacts(_wav(tmp_path / "clip.wav", loud)))
    lead = np.concatenate([np.zeros(rate * 1), clean])
    assert any("тишина в начале" in a for a in VT.artefacts(_wav(tmp_path / "lead.wav", lead)))
    hole = np.concatenate([clean, np.zeros(int(rate * 2.0)), clean])
    assert any("дыра" in a for a in VT.artefacts(_wav(tmp_path / "hole.wav", hole)))
    assert VT.artefacts(_wav(tmp_path / "hole2.wav", hole), allowed_pause=1.5) == []  # пауза разметки — не дыра


def test_rank_prefers_clean_then_words_then_pace():
    base = {"asset_id": 1, "lead": 0, "heard_share": 1.0}
    takes = [{**base, "wer": 0.0, "pace_off": 0.0, "artefacts": ["клиппинг"]},
             {**base, "wer": 0.3, "pace_off": 0.0, "artefacts": []},
             {**base, "wer": 0.05, "pace_off": 30.0, "artefacts": []},
             {**base, "wer": 0.0, "pace_off": 10.0, "artefacts": []}]
    assert VT.pick(takes) == 3  # чистые; WER 0 и 0.05 — одна ступень; темп ближе
    assert VT.pick(takes[:3]) == 2
    assert "дубль 4 из 4" in VT.why(takes, 3)


# --------------------------------------------------------------------------- add_voiceover takes


class TakeTTS:
    """Дубль k одной фразы длиной LENGTHS[k] с (тон)."""

    name, paid, model, voice = "fake", False, "fake-1", "Aoede"
    LENGTHS = [6.4, 4.0, 2.8]  # 94, 150, 214 сл/мин на 10 словах
    calls: list[str] = []

    def price_rub_per_char(self) -> float:
        return 0.0

    def synthesize(self, text: str, out_path: Path) -> Speech:
        k = len([c for c in TakeTTS.calls if c == text]) % len(self.LENGTHS)
        TakeTTS.calls.append(text)
        _tone(out_path, self.LENGTHS[k])
        return Speech(out_path, 0.0)


def _spread_transcribe(store):
    def transcribe(path: Path) -> list[dict]:
        from app.voice_layers import intended_text

        row = store.db.query_one("SELECT id FROM montage_assets WHERE file_path = ?", (str(path),))
        text = intended_text(store.get_montage_asset(int(row["id"])))[0] if row else ""
        words = text.split()
        sec = probe_duration(path)
        step = sec / max(1, len(words))
        return [{"word": w, "start": round(i * step + 0.01, 3), "end": round((i + 1) * step - 0.01, 3)}
                for i, w in enumerate(words)]

    return transcribe


@pytest.fixture
def takes_canvas(canvas, monkeypatch):  # noqa: F811
    store, clip_id = canvas
    TakeTTS.calls = []
    monkeypatch.setattr(voiceover, "_tts", lambda provider, voice, model: TakeTTS())
    monkeypatch.setattr(voice_asr, "TRANSCRIBE", _spread_transcribe(store))
    return store, clip_id


def test_add_voiceover_three_takes_picks_target_pace(takes_canvas):
    store, clip_id = takes_canvas
    out, ok = run_tool(ToolContext(store=store, clip_plan_id=clip_id), "add_voiceover",
                       {"lines": [{"text": TEN}], "takes": 3}, validate=True)
    assert ok, out
    assert len(TakeTTS.calls) == 3
    row = out["lines"][0]
    assert row["take"] == 2 and "дубль 2 из 3" in row["take_why"]
    assert 140 <= row["wpm"] <= 160
    props = _layers(store, clip_id)["vo_1"]["props"]
    assert props["take"] == 2 and len(props["takes"]) == 3
    assert [round(t["wpm"]) for t in props["takes"]] == pytest.approx([94, 150, 214], abs=6)
    assert out["takes"]["per_line"] == 3

    # Владелец выбрал другой дубль: слой — другой файл, конец по его длине.
    ctx = ToolContext(store=store, clip_plan_id=clip_id)
    listed, ok = run_tool(ctx, "voice_takes", {"layer": "vo_1"})
    assert ok and [t["chosen"] for t in listed["takes"]] == [False, True, False]
    swapped, ok = run_tool(ctx, "voice_takes", {"layer": "vo_1", "use": 1})
    assert ok, swapped
    layer = _layers(store, clip_id)["vo_1"]
    assert layer["props"]["take"] == 1 and layer["props"]["asset_id"] == str(props["takes"][0]["asset_id"])
    assert layer["end"] - layer["start"] == pytest.approx(6.4, abs=0.1)

    # Повтор того же вызова — дубли из библиотеки, новых синтезов нет.
    run_tool(ToolContext(store=store, clip_plan_id=clip_id), "add_voiceover",
             {"lines": [{"text": TEN}], "takes": 3, "replace": True}, validate=True)
    assert len(TakeTTS.calls) == 3


def test_takes_bounds_and_single_take_has_no_list(takes_canvas):
    store, clip_id = takes_canvas
    ctx = ToolContext(store=store, clip_plan_id=clip_id)
    bad, ok = run_tool(ctx, "add_voiceover", {"lines": [{"text": TEN}], "takes": 9})
    assert not ok
    out, ok = run_tool(ctx, "add_voiceover", {"lines": [{"text": TEN}]}, validate=True)
    assert ok and "takes" not in _layers(store, clip_id)["vo_1"]["props"]
    _res, ok = run_tool(ctx, "voice_takes", {"layer": "vo_1"})
    assert not ok


def test_paid_estimate_counts_takes(canvas, monkeypatch):  # noqa: F811
    store, clip_id = canvas

    class PaidTTS(TakeTTS):
        name, paid, model, voice = "polza", True, "elevenlabs/eleven-v4", "brian"

        def price_rub_per_char(self) -> float:
            return 0.01

    TakeTTS.calls = []
    monkeypatch.setattr(voiceover, "_tts", lambda provider, voice, model: PaidTTS())
    ctx = ToolContext(store=store, clip_plan_id=clip_id)
    one, ok = run_tool(ctx, "add_voiceover", {"lines": [{"text": TEN}], "provider": "polza"})
    three, ok3 = run_tool(ctx, "add_voiceover", {"lines": [{"text": "[шёпотом] " + TEN}], "provider": "polza",
                                                 "takes": 3})
    assert ok and ok3 and one["status"] == three["status"] == "estimate"
    assert TakeTTS.calls == []  # без confirm ничего не синтезировано
    # три дубля, и в каждом — тег эмоции диалекта ElevenLabs v3+
    assert three["estimate"]["chars"] == 3 * (one["estimate"]["chars"] + len("[whispers] "))
    assert three["estimate"]["takes"] == 3 and "×3" in three["note"]


# --------------------------------------------------------------------------- check_voiceover: темп


def test_check_voiceover_reports_fast_line(canvas, monkeypatch):  # noqa: F811
    store, clip_id = canvas
    TakeTTS.calls = []

    class FastTTS(TakeTTS):
        LENGTHS = [2.8]

    monkeypatch.setattr(voiceover, "_tts", lambda provider, voice, model: FastTTS())
    monkeypatch.setattr(voice_asr, "TRANSCRIBE", _spread_transcribe(store))
    out, ok = run_tool(ToolContext(store=store, clip_plan_id=clip_id), "add_voiceover",
                       {"lines": [{"text": TEN}]}, validate=True)
    assert ok, out
    voice_check.reset_cache()
    report, ok = run_tool(ToolContext(store=store, clip_plan_id=clip_id), "check_voiceover", {"levels": False})
    assert ok
    pace = [f for f in report["findings"] if f["code"] == "pace"]
    assert pace and pace[0]["severity"] == "warn" and pace[0]["message"].startswith("реплика 1: 2")
    assert "разбей" in pace[0]["fix"]
    assert report["pace"]["target"] == [140.0, 160.0]
    voice_check.reset_cache()
    loose, _ = run_tool(ToolContext(store=store, clip_plan_id=clip_id), "check_voiceover",
                        {"levels": False, "pace_wpm": "180-240"})
    assert not [f for f in loose["findings"] if f["code"] == "pace"]
