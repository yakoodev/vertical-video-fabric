"""Объяснялки: 4 точки согласования владельца (app/explainer_gates.py), источники чисел (app/explainer_sources.py),
проверка по главам (app/explainer_qc.py, gauntlet с главами). Сети и платного нет: Gemini, TTS, Whisper — подделки."""

from __future__ import annotations

import pytest

from app import autopilot as A
from app import explainer as E
from app import explainer_gates as GT
from app import explainer_gen as X
from app import explainer_qc as Q
from app import explainer_sources as S
from app import gauntlet as GL
from test_explainer import PLAIN, SCRIPT, FakeGemini, _narration_job, _setup, env, real  # noqa: F401

RESEARCH = {"brief": "почему днём хочется спать — для тех, кто спит 8 часов и всё равно разбит",
            "summary": "Взрослым нужно 7–9 часов сна; важнее режим, чем длина.",
            "sources": [{"id": "s1", "title": "Рекомендации по сну для взрослых", "url": "https://example.org/sleep",
                         "note": "7–9 часов"}],
            "facts": [{"text": "взрослым нужно семь–девять часов сна", "source": "s1"}]}


def _gated(store, ids, script=PLAIN, client=None):
    return X.create(store, ids["mascot_id"], "почему хочется спать", 45, script=script, options={"gates": True},
                    run=True, client=client or FakeGemini())


def _state(store, vid):
    return {g["gate"]: g["state"] for g in GT.view(store, vid)["gates"]}


def _card(store, vid, gate):
    row = store.db.query_one("SELECT approval_id FROM expl_gates WHERE video_id = ? AND gate = ?", (vid, gate))
    return A.get_approval(store, int(row["approval_id"]))


# --------------------------------------------------------------------------- #
# Машина состояний: ни озвучки, ни поз до одобрения текста и раскадровки
# --------------------------------------------------------------------------- #


def test_voice_waits_for_script_and_storyboard_approval(real):
    client, store, tmp, spoken = real
    ids = _setup(store, tmp)
    video = _gated(store, ids)
    vid = video["id"]
    # Текст есть, ресерча нет: стоим, ничего не озвучено и не запрошено.
    assert video["status"] == "scripted" and video["options"]["gates"] is True
    assert _state(store, vid) == {"research": "missing", "script": "blocked", "storyboard": "blocked",
                                  "final": "blocked"}
    assert _narration_job(store, vid) is None and spoken == []
    assert "explainer_set_research" in GT.view(store, vid)["next"]

    # Ресерч → карточка «Одобрение» (тот же механизм, что Telegram).
    GT.set_research(store, vid, RESEARCH)
    assert _state(store, vid)["research"] == "pending"
    card = _card(store, vid, "research")
    assert card["kind"] == "other" and card["status"] == "pending" and "Источники (1)" in card["question"]
    assert [b[0] for b in A.buttons_for(card)] == ["approve", "changes"]
    GT.decide(store, vid, "research", "approve", actor="ui")

    # Текст с «восемь часов» без источника — владельцу не уходит, одобрить нельзя.
    X.advance(store, vid)
    assert _state(store, vid)["script"] == "sources" and X.advance(store, vid)["status"] == "scripted"
    with pytest.raises(GT.GateError, match="Без источника"):
        GT.decide(store, vid, "script", "approve")
    GT.set_claims(store, vid, {"claims": [{"text": "Спишь восемь часов", "source": "s1"}]})
    assert _state(store, vid)["script"] == "pending"
    assert _narration_job(store, vid) is None and spoken == []

    # Решение кнопкой карточки (как из Telegram) — тот же итог.
    A.decide(store, _card(store, vid, "script")["id"], "approve", "", actor="tg:owner")
    X.advance(store, vid)
    assert E.get_video(store, vid)["status"] == "planned"
    assert _state(store, vid)["storyboard"] == "pending"
    assert _narration_job(store, vid) is None and spoken == []  # раскадровка не одобрена — голоса нет

    GT.decide(store, vid, "storyboard", "approve")
    done = X.advance(store, vid)
    assert done["status"] == "done", done["error"]
    assert _narration_job(store, vid)["provider"] == "gemini" and spoken
    # Готовый ролик ждёт проверку по главам, карточки «Готовый ролик» ещё нет.
    state = GT.view(store, vid)
    assert {g["gate"]: g["state"] for g in state["gates"]}["final"] == "qc"
    assert state["qc"]["total"] == 4 and not state["qc"]["complete"]  # начало, 2 пункта, концовка
    for ch in state["qc"]["chapters"]:
        GL.add_round(done["clip_id"], items=[{"finding": "ок", "severity": "P2", "status": "fixed"}],
                     verdict="сдавать", reviewer="свежий", chapter=ch["key"])
    GT.sync(store, vid)
    assert _state(store, vid)["final"] == "pending"
    assert "Проверка по главам: 4 из 4" in _card(store, vid, "final")["question"]
    out = GT.decide(store, vid, "final", "approve")
    assert out["all_approved"] and out["waiting_for"] is None


def test_change_after_approval_reopens_the_step_and_the_chain(env):
    _c, store, tmp = env
    ids = _setup(store, tmp)
    video = _gated(store, ids, script={**PLAIN, "hook": "Спишь долго, а встаёшь разбитым?"})
    vid = video["id"]
    GT.decide(store, vid, "research", "approve")  # «без ресерча»: чисел в тексте нет
    X.advance(store, vid)
    GT.decide(store, vid, "script", "approve")
    X.advance(store, vid)
    assert _state(store, vid)["storyboard"] == "pending"
    # Текст поменяли после «Одобрить»: шаг снова ждёт владельца, раскадровка — опять после него.
    X.set_script(store, vid, {**PLAIN, "hook": "Спишь долго, а утром как зомби?"}, source="agent")
    X.advance(store, vid)
    assert _state(store, vid)["script"] == "pending" and _state(store, vid)["storyboard"] == "blocked"
    old_cards = [a for a in A.list_approvals(store, ids["project_id"]) if a["payload"].get("gate") == "script"]
    assert sorted(a["status"] for a in old_cards) == ["approved", "pending"]


def test_owner_changes_on_gemini_text_rewrite_it_with_the_comment(env):
    _c, store, tmp = env
    ids = _setup(store, tmp)
    gemini = FakeGemini({**SCRIPT, "hook": "Спишь долго, а встаёшь разбитым?", "intro": "",
                         "points": [{"title": "Ошибка номер один: телефон в кровати.", "body": "Убери его подальше."}],
                         "cta": "Подпишись!"})
    video = X.create(store, ids["mascot_id"], "сон", 45, options={"gates": True}, run=True, client=gemini)
    vid = video["id"]
    assert video["status"] == "new" and gemini.calls == []  # без ресерча сценарий не пишется
    GT.decide(store, vid, "research", "approve")
    X.advance(store, vid, client=gemini)
    assert gemini.calls == ["script"] and _state(store, vid)["script"] == "pending"
    # «Переделать» кнопкой в Telegram, а что переделать — ответом текстом позже.
    card = _card(store, vid, "script")
    A.decide(store, card["id"], "changes", "", actor="tg:owner")
    X.advance(store, vid, client=gemini)
    assert gemini.calls == ["script"]  # без комментария не переписываем вслепую
    A.add_comment(store, card["id"], "короче и без телефона", actor="tg:owner")
    assert GT.view(store, vid)["gates"][1]["comment"] == "короче и без телефона"
    gemini.script = {**gemini.script, "points": [{"title": "Ошибка номер один: свет в спальне.", "body": "Выключи."}]}
    X.advance(store, vid, client=gemini)
    assert gemini.calls == ["script", "script"]
    assert E.get_video(store, vid)["options"]["owner_feedback"] == "короче и без телефона"
    assert _state(store, vid)["script"] == "pending"
    X.advance(store, vid, client=gemini)
    assert gemini.calls == ["script", "script"]  # один комментарий — одна переделка


def test_ungated_and_channel_videos_keep_the_old_flow(env):
    _c, store, tmp = env
    ids = _setup(store, tmp)
    video = X.create(store, ids["mascot_id"], "сон", 45, script=PLAIN, run=True, client=FakeGemini())
    assert video["status"] == "done" and video["options"]["gates"] is False
    assert GT.view(store, video["id"])["next"].startswith("согласование выключено")


# --------------------------------------------------------------------------- #
# Источники чисел и терминов
# --------------------------------------------------------------------------- #


def _script(text):
    return {"sections": [{"kind": "body", "text": text}], "text": text}


def test_source_check_numbers_terms_chips_and_exemptions():
    research = {"sources": [{"id": "s1", "title": "Обзор"}, {"id": "s2", "title": "Ещё"}]}
    text = ("Ошибка номер два: кофе. Кофеин держится восемь часов, а мелатонин падает на 30%. "
            "Есть три ошибки. Исправь хотя бы одну.")
    beats = [{"i": 0, "text": "Кофеин держится восемь часов", "chip": {"text": "8 ч", "word": "восемь"}},
             {"i": 1, "text": "мелатонин падает на 30%", "graphic": {"template": "flat-counter", "params": {"value": "−30%"}}}]
    bare = S.check(_script(text), beats, research, {"terms": ["мелатонин"]})
    found = {(i["kind"], i["text"]) for i in bare["issues"]}
    # «номер два» и «одну» — не утверждения; остальное — без источника.
    assert ("number", "восемь") in found and ("number", "30%") in found and ("number", "три") in found
    assert ("term", "мелатонин") in found and ("chip", "8 ч") in found and ("number", "два") not in found
    assert not any(t in ("одну",) for _k, t in found) and not bare["ok"]
    claims = {"claims": [{"text": "держится восемь часов", "source": "s1"},
                         {"text": "мелатонин падает на 30%", "source": "s2"}],
              "terms": ["мелатонин"], "exempt": [{"text": "три ошибки", "why": "счёт пунктов ролика"}]}
    ok = S.check(_script(text), beats, research, claims)
    assert ok["ok"], ok["issues"]
    assert {c["source"] for c in ok["covered"] if c.get("source")} == {"s1", "s2"}
    assert any(c.get("exempt") == "счёт пунктов ролика" for c in ok["covered"])
    # Источник, которого нет в ресерче, и исключение без причины — ошибки; фраза не из текста — предупреждение.
    broken = S.check(_script(text), beats, research, {"claims": [{"text": "держится восемь часов", "source": "s9"},
                                                                  {"text": "нет такой фразы", "source": "s1"}],
                                                       "exempt": [{"text": "три ошибки"}]})
    kinds = {i["kind"] for i in broken["issues"]}
    assert {"claim_source", "exempt", "number"} <= kinds and any("нет такой фразы" in w for w in broken["warnings"])


def test_number_words_do_not_match_lookalikes():
    assert S.number_spans(S.norm("стол стоит у семьи, пятно на пятнице")) == []
    spans = [t for _a, _b, t in S.number_spans(S.norm("двадцать пять процентов и 07:00, полчаса"))]
    assert spans == ["двадцать пять процентов", "07:00", "полчаса"]


def test_render_is_skipped_when_screen_numbers_lack_sources(env, monkeypatch):
    _c, store, tmp = env
    ids = _setup(store, tmp)
    video = X.create(store, ids["mascot_id"], "сон", 45, script=PLAIN, options={"gates": True})
    called = []
    monkeypatch.setattr("app.render.ClipRenderService.render_clip_plan", lambda self, cid: called.append(cid))
    out = X.finish_publish(store, video["id"], 1)
    assert out["render"]["status"] == "skipped" and called == []
    assert any("рендер не сделан" in n for n in E.get_video(store, video["id"])["notes"])


# --------------------------------------------------------------------------- #
# Проверка по главам и таблица кругов с главами
# --------------------------------------------------------------------------- #


def test_gauntlet_rounds_are_numbered_per_chapter(tmp_path, monkeypatch):
    from app.settings import settings

    monkeypatch.setattr(settings, "runtime_dir", tmp_path)
    item = [{"finding": "3.2 с · титр под кнопками → выше", "severity": "P0"}]
    assert GL.add_round(7, items=item)["round"] == 1  # без главы — как раньше
    assert GL.add_round(7, items=item, chapter="p1")["round"] == 1
    out = GL.add_round(7, items=[{**item[0], "status": "fixed"}], chapter="p1", verdict="сдавать")
    assert out["round"] == 2 and out["entry"]["chapter"] == "p1" and out["summary"]["chapter"] == "p1"
    assert GL.add_round(7, items=item)["round"] == 2
    rows = GL.table(7)["rows"]
    assert [r["chapter"] for r in rows] == [None, "p1", "p1", None]
    assert GL.table(7)["lines"][1].startswith("глава p1 · круг 1")


def test_chapter_qc_bookkeeping(env, monkeypatch):
    _c, store, tmp = env
    ids = _setup(store, tmp)
    video = X.create(store, ids["mascot_id"], "сон", 45, script=SCRIPT, run=True, client=FakeGemini())
    assert video["status"] == "done"
    qc = Q.qc(store, video["id"])
    keys = [c["key"] for c in qc["chapters"]]
    assert keys == ["intro", "p1", "p2", "p3", "cta"] and qc["multi"] and not qc["complete"]
    chs = qc["chapters"]
    assert chs[0]["start"] <= 0.5 and all(a["end"] == b["start"] for a, b in zip(chs, chs[1:]))
    assert chs[-1]["end"] == video["timeline"]["duration"] and not chs[0]["estimated"]
    p1 = chs[1]
    assert p1["label"].startswith("Пункт 1: Ошибка номер один") and p1["state"] == "not_checked"
    rev = p1["reviewer"]
    assert rev["round"] == 1 and rev["range_sec"] == [p1["start"], p1["end"]]
    assert 1 <= len(rev["contact_sheet_times"]) <= 16 and all(p1["start"] <= t < p1["end"] for t in rev["contact_sheet_times"])
    assert "gauntlet_log(chapter=\"p1\"" in rev["log"]
    assert {p["id"] for p in qc["contrast_pairs"]} >= {"text_size", "clutter", "ui_zones"}
    assert all(p["bad_path"] and p["good_path"] for p in qc["contrast_pairs"])
    # Круг проверяющего главы 1: P0 открыт → правки; повторный круг сдан; глава 2 — три круга и к владельцу.
    clip = video["clip_id"]
    GL.add_round(clip, items=[{"finding": "титр под кнопками", "severity": "P0"}], chapter="p1")
    p1 = next(c for c in Q.qc(store, video["id"])["chapters"] if c["key"] == "p1")
    assert p1["state"] == "needs_fix" and p1["open"][0]["severity"] == "P0" and p1["reviewer"]["round"] == 2
    assert len(p1["reviewer"]["previous"]) == 1
    GL.add_round(clip, items=[{"finding": "титр под кнопками", "severity": "P0", "status": "fixed"}], chapter="p1")
    for _ in range(3):
        GL.add_round(clip, items=[{"finding": "застывший кадр 0.9 с", "severity": "P1"}], chapter="p2")
    states = {c["key"]: c["state"] for c in Q.qc(store, video["id"])["chapters"]}
    assert states == {"intro": "not_checked", "p1": "passed", "p2": "exhausted", "p3": "not_checked",
                      "cta": "not_checked"}
    summ = Q.summary(store, E.get_video(store, video["id"]))
    assert summ["done"] == 2 and "Начало" in summ["next"] and "Пункт 2" in summ["label"]
    for key in ("intro", "p3", "cta"):
        GL.add_round(clip, items=[{"finding": "ок", "severity": "P2", "status": "fixed"}], chapter=key)
    assert Q.summary(store, E.get_video(store, video["id"]))["complete"]
    # Находки lint по отрезкам глав (сам линт — подделка: настоящий sub_sync грузит Whisper).
    import app.quality_lint as QL

    t_p2 = (chs[2]["start"] + chs[2]["end"]) / 2
    monkeypatch.setattr(QL, "lint_clip", lambda store, clip_id, **k: {"findings": [
        {"check": "ui_zones", "severity": "warn", "message": "титр под кнопками", "t": t_p2}]})
    linted = {c["key"]: c["lint"] for c in Q.qc(store, video["id"], lint=True)["chapters"]}
    assert len(linted["p2"]) == 1 and "титр под кнопками" in linted["p2"][0]["line"]
    assert all(not v for k, v in linted.items() if k != "p2")


def test_chapters_before_assembly_are_estimated():
    video = {"beats": X.split_beats(X.normalize_script(SCRIPT)), "script": X.normalize_script(SCRIPT), "timeline": {}}
    chs = Q.chapters(video)
    assert [c["key"] for c in chs] == ["intro", "p1", "p2", "p3", "cta"] and all(c["estimated"] for c in chs)
    assert chs[1]["start"] == chs[0]["end"] > 0


# --------------------------------------------------------------------------- #
# MCP и REST
# --------------------------------------------------------------------------- #


def test_tools_and_rest(env):
    client, store, tmp = env
    from app.agent_tools import ToolContext, run_tool

    ids = _setup(store, tmp)
    r = client.post(f"/api/explainer/mascots/{ids['mascot_id']}/videos",
                    json={"topic": "почему хочется спать", "duration": 45, "gates": True})
    assert r.status_code == 200, r.text
    vid = r.json()["id"]
    assert r.json()["options"]["gates"] is True
    ctx = ToolContext(store=store)
    out, ok = run_tool(ctx, "explainer_gates", {"video_id": vid})
    assert ok and out["waiting_for"] == "research" and "Одобряет только владелец" in out["rule"]
    out, ok = run_tool(ctx, "explainer_set_research", {"video_id": vid, **RESEARCH})
    assert ok and out["gates"][0]["state"] == "pending" and out["gates"][0]["sources"][0]["id"] == "s1"
    out, ok = run_tool(ctx, "explainer_gates", {"video_id": vid, "wait_sec": 0})
    assert ok and out["changed"] is False
    from app.explainer_tools import TOOL_NAMES

    assert not any("approve" in t or "decide" in t for t in TOOL_NAMES)  # одобряет только владелец
    r = client.post(f"/api/explainer/videos/{vid}/gates/research/decide", json={"action": "changes",
                                                                                "comment": "добавь второй источник"})
    assert r.status_code == 200 and r.json()["gates"][0]["state"] == "changes"
    assert r.json()["gates"][0]["comment"] == "добавь второй источник"
    assert "добавь второй источник" in r.json()["next"]
    r = client.post(f"/api/explainer/videos/{vid}/gates/script/decide", json={"action": "approve"})
    assert r.status_code == 400 and "прошлый шаг" in r.json()["detail"]
    r = client.put(f"/api/explainer/videos/{vid}/claims", json={"claims": [{"text": "x", "source": "s1"}]})
    assert r.status_code == 200
    r = client.get(f"/api/explainer/videos/{vid}/gates")
    assert r.status_code == 200 and r.json()["enabled"]
    r = client.get(f"/api/explainer/videos/{vid}/chapters")
    assert r.status_code == 200 and "chapters" in r.json()
    out, ok = run_tool(ctx, "explainer_status", {"video_id": vid})
    assert ok and out["gates"]["waiting_for"] == "research" and "Согласование" in out["summary"]
    r = client.post(f"/api/explainer/videos/{vid}/gates/mode", json={"on": False})
    assert r.status_code == 200 and not r.json()["enabled"]
