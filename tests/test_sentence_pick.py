"""Отбор моментов по номерам фраз: резка на фразы, куски, проверка ответа, второй круг, слияние, анализ."""

from __future__ import annotations

import json
import re

from app.ai import sentence_pick as SP
from app.ai.text_models import MockTextModel, OpenAICompatTextModel, parse_json_text


def _cues(n: int = 300, step: float = 5.0) -> list[dict]:
    """Ровная «речь»: реплика каждые ``step`` с, 4 с слов и 1 с паузы, каждая — законченная фраза."""
    out = []
    for i in range(n):
        start = i * step
        out.append({"start": start, "end": start + step - 1.0,
                    "text": f"Фраза номер {i} где говорят про игру и смешно ругаются на тиммейтов."})
    return out


class Scripted:
    """Модель с заготовленными ответами; запоминает промпты."""

    name = "scripted"

    def __init__(self, answers):
        self.answers = list(answers)
        self.prompts: list[str] = []

    def complete_json(self, prompt, schema):
        self.prompts.append(prompt)
        answer = self.answers.pop(0) if self.answers else {"moments": []}
        return answer(prompt) if callable(answer) else answer


def _moment(a, b, hook=None, **kw):
    return {"from": a, "to": b, "hook": hook if hook is not None else a, "title": kw.get("title", f"m{a}"),
            "why": "цепляет", "topic": "игра", "hook_score": kw.get("hook_score", 8), "clarity": 7, "payoff": 7,
            "emotion": 6}


def test_build_sentences_breaks_on_punctuation_pause_and_capital():
    cues = [
        {"start": 0.0, "end": 4.0, "text": "Привет всем. Сегодня играем"},
        {"start": 4.1, "end": 6.0, "text": "в новую карту"},           # продолжение: короткая пауза, строчная
        {"start": 6.4, "end": 8.0, "text": "Смотрите сюда"},            # пауза 0.4 + заглавная → новая фраза
        {"start": 9.0, "end": 10.0, "text": "ага"},                    # пауза 1.0 → новая фраза
    ]
    sentences = SP.build_sentences(cues)
    assert [s.text for s in sentences] == ["Привет всем.", "Сегодня играем в новую карту", "Смотрите сюда", "ага"]
    assert [s.n for s in sentences] == [1, 2, 3, 4]
    assert sentences[0].start == 0.0 and 0 < sentences[0].end < 4.0
    assert sentences[1].end == 6.0


def test_build_sentences_caps_long_run_on_speech():
    words = " ".join(f"слово{i}" for i in range(70))
    sentences = SP.build_sentences([{"start": 0, "end": 35, "text": words}])
    assert len(sentences) == 3 and all(s.words <= SP.MAX_SENTENCE_WORDS for s in sentences)
    assert sentences[-1].end == 35


def test_chunks_cover_everything_with_overlap():
    sentences = SP.build_sentences(_cues(300))  # 25 минут
    chunks = SP.chunk_sentences(sentences)
    assert len(chunks) == 3
    covered = {s.n for c in chunks for s in c}
    assert covered == {s.n for s in sentences}
    for prev, nxt in zip(chunks, chunks[1:]):
        assert prev[-1].end - prev[0].start <= SP.CHUNK_SEC
        overlap = prev[-1].end - nxt[0].start
        assert 0 < overlap <= SP.CHUNK_OVERLAP_SEC + 5


def test_chunk_edge_lands_on_longest_tail_pause():
    cues = _cues(150)
    cues[110]["end"] = cues[110]["start"] + 2.0  # самая длинная пауза после реплики 110 (t≈552 с, в хвосте куска)
    chunks = SP.chunk_sentences(SP.build_sentences(cues))
    assert chunks[0][-1].text.startswith("Фраза номер 110 ")


def test_validate_reports_every_kind_of_error():
    sentences = SP.build_sentences(_cues(40))
    sentences[9] = SP.Sentence(10, sentences[9].start, sentences[9].end, "Но это уже другое.")
    raw = {"moments": [
        _moment(2, 6),                 # ок: 5 фраз ≈ 24 с
        _moment(5, 9),                 # пересекается с первым, слабее → отклонён
        _moment(99, 100),              # нет таких фраз
        _moment(20, 20),               # 4 с — коротко
        _moment(21, 40),               # ~99 с — длинно
        _moment(10, 14),               # связка «но» — мягкая ошибка, момент остаётся
        _moment(30, 34, hook=2),       # hook снаружи — мягкая
    ]}
    raw["moments"][1]["hook_score"] = 1
    picks, errors = SP.validate(raw, sentences, SP.Limits())
    assert [(p.start_n, p.end_n) for p in picks] == [(2, 6), (10, 14), (30, 34)]
    text = "\n".join(errors)
    assert "таких фраз в списке нет" in text and "не меньше 12" in text and "не больше 90" in text
    assert "связки «но»" in text and "hook S2 должен быть внутри" in text and "пересекается" in text
    assert picks[1].soft and picks[2].hook_n == 30
    assert 0 < picks[0].score <= 1


def test_second_round_gets_errors_and_fixes():
    sentences = SP.build_sentences(_cues(40))
    model = Scripted([{"moments": [_moment(1, 2)]}, {"moments": [_moment(1, 5)]}])
    picks, log = SP.pick_chunk(model, sentences, SP.Limits())
    assert [(p.start_n, p.end_n) for p in picks] == [(1, 5)]
    assert log["rounds"] == 2 and len(model.prompts) == 2
    assert "Проверка нашла ошибки" in model.prompts[1] and "не меньше 12" in model.prompts[1]
    assert "S1 [0:00 · 4.0с]" in model.prompts[0]


def test_not_json_answer_goes_to_repair_round():
    class Broken(Scripted):
        def complete_json(self, prompt, schema):
            self.prompts.append(prompt)
            if len(self.prompts) == 1:
                raise ValueError("в ответе нет JSON")
            return {"moments": [_moment(3, 7)]}

    picks, log = SP.pick_chunk(Broken([]), SP.build_sentences(_cues(40)), SP.Limits())
    assert [(p.start_n, p.end_n) for p in picks] == [(3, 7)] and log["rounds"] == 2


def test_run_merges_chunks_without_overlaps_and_keeps_stronger():
    sentences = SP.build_sentences(_cues(300))
    chunks = SP.chunk_sentences(sentences)
    seam = chunks[1][0].n  # первая фраза второго куска — внутри нахлёста

    def answer(prompt):
        first = int(re.search(r"^S(\d+) ", prompt, re.MULTILINE).group(1))
        if first == 1:
            return {"moments": [_moment(10, 14), _moment(seam + 1, seam + 5, hook_score=5)]}
        if first == seam:
            return {"moments": [_moment(seam + 2, seam + 6, hook_score=9)]}
        return {"moments": [_moment(first + 20, first + 24)]}

    model = Scripted([answer, answer, answer])
    result = SP.run(model, sentences, SP.Limits(), cap=10)
    spans = [(c.segments[0].start_sec, c.segments[0].end_sec) for c in result.clips]
    assert len(spans) == 3
    by_n = {s.n: s for s in sentences}
    assert spans[1] == (by_n[seam + 2].start, by_n[seam + 6].end)  # из двух пересекающихся — сильнейший
    # Края — ровно края фраз.
    edges = {s.start for s in sentences} | {s.end for s in sentences}
    assert all(a in edges and b in edges for a, b in spans)
    assert result.usage["picker"] == "sentences" and result.response["chunks"][0]["rounds"] == 1


def test_mock_text_model_picks_valid_moments():
    sentences = SP.build_sentences(_cues(60))
    picks, log = SP.pick_chunk(MockTextModel(), sentences, SP.Limits())
    assert picks and log["errors"][0] == []


def test_openai_compatible_model_parses_fenced_json():
    class Client:
        def chat_completion(self, payload):
            self.payload = payload
            return {"choices": [{"message": {"content": "```json\n{\"moments\": []}\n```"}}]}

    client = Client()
    assert OpenAICompatTextModel("artemox", "m", client).complete_json("p", {}) == {"moments": []}
    assert client.payload["response_format"] == {"type": "json_object"}
    assert parse_json_text('вот: {"a": 1} всё') == {"a": 1}


# --------------------------------------------------------------------------- анализ целиком


def _source(store, settings, duration):
    path = settings.source_dir / "talk.mp4"
    path.write_bytes(b"video")
    return store.create_source("upload", path, original_filename="talk.mp4", duration_sec=duration,
                               width=1920, height=1080, status="ready")


def test_analysis_uses_sentences_when_enabled_and_legacy_by_default(tmp_path, monkeypatch):
    from test_ai_analysis import _store

    from app.ai.service import VideoAnalysisService
    from app.settings import settings

    store = _store(tmp_path, monkeypatch)
    source = _source(store, settings, 300)
    store.set_source_transcript(source["id"], _cues(60), "test")
    monkeypatch.setattr("app.ai.service.AppStore.refine_source_cuts", lambda *a, **k: None, raising=False)

    legacy = VideoAnalysisService(store).run_analysis(source["id"], provider="mock")
    assert legacy["status"] == "succeeded"
    assert json.loads(legacy["usage_json"]) == {"mock": True}

    store.set_app_setting("analysis_picker", "sentences")
    analysis = VideoAnalysisService(store).run_analysis(source["id"], provider="mock")
    assert analysis["status"] == "succeeded", analysis.get("error")
    assert json.loads(analysis["usage_json"])["picker"] == "sentences"
    sentences = SP.build_sentences(_cues(60))
    starts, ends = {round(s.start, 3) for s in sentences}, {round(s.end, 3) for s in sentences}
    plans = [p for p in store.list_clip_plans(source_id=source["id"]) if p["analysis_id"] == analysis["id"]]
    assert plans
    for plan in plans:
        seg = plan["segments"][0]
        assert float(seg["start_sec"]) in starts and float(seg["end_sec"]) in ends


def test_analysis_falls_back_to_legacy_without_speech(tmp_path, monkeypatch):
    from test_ai_analysis import _store

    from app.ai.service import VideoAnalysisService
    from app.settings import settings

    store = _store(tmp_path, monkeypatch)
    source = _source(store, settings, 300)
    store.set_source_transcript(source["id"], _cues(3), "test")  # почти без речи
    store.set_app_setting("analysis_picker", "sentences")
    analysis = VideoAnalysisService(store).run_analysis(source["id"], provider="mock")
    assert analysis["status"] == "succeeded"
    assert json.loads(analysis["usage_json"]) == {"mock": True}


def test_mcp_tools_read_chunks_and_save_only_clean_moments(tmp_path, monkeypatch):
    from test_ai_analysis import _store

    from app import agent_tools
    from app.settings import settings

    store = _store(tmp_path, monkeypatch)
    source = _source(store, settings, 1500)
    store.set_source_transcript(source["id"], _cues(300), "test")
    monkeypatch.setattr("app.stream_questions.montage_refusal", lambda *a, **k: None)
    ctx = agent_tools.ToolContext(store=store)

    first, ok = agent_tools.run_tool(ctx, "moment_sentences", {"source_id": source["id"]}, validate=True)
    assert ok, first
    assert first["chunks"] == 3 and first["next_chunk"] == 1 and first["lines"][0].startswith("S1 [0:00")
    assert "hook_score" in first["rules"]

    bad, ok = agent_tools.run_tool(ctx, "pick_moments", {"source_id": source["id"], "moments": [
        _moment(10, 14), _moment(12, 16), _moment(9000, 9001)]}, validate=True)
    assert bad["ok"] is False and bad["saved"] is False and len(bad["errors"]) == 2
    assert not store.list_clip_plans(source_id=source["id"])

    good, ok = agent_tools.run_tool(ctx, "pick_moments", {"source_id": source["id"], "moments": [
        _moment(10, 14), _moment(200, 205)]}, validate=True)
    assert ok and good["saved"] and len(good["clips"]) == 2, good
    analysis = store.get_ai_analysis(good["analysis_id"])
    assert analysis["provider"] == "manual" and analysis["status"] == "succeeded"
    assert len(store.list_clip_plans(source_id=source["id"])) == 2
