"""ИИ-видео против артефактов (docs/research/freevideo-pipeline.md): хвост перед сцепкой, промпт по частям,
таблица непрерывности, гигиена промптов, локальная проверка дубля, выбор дублей, лист из поворота.

Ни одного настоящего платного вызова и ни одного настоящего Gemini: «платные» провайдеры и Gemini — подделки
(как в tests/test_aivideo.py), остальное — сухой прогон (0 ₽)."""

from __future__ import annotations

import json

import numpy as np
import pytest

from app import aivideo as V
from app import aivideo_continuity as C
from app import aivideo_gen as G
from app import aivideo_options as AO
from app import aivideo_takes as T
from app import aivideo_turnsheet as TS
from app import autopilot as A
from app.aivideo_lint import face_px, lint_shot, lint_text
from app.aivideo_takecheck import analyze
from app.settings import settings
from test_aivideo import FakeVideoVision, _motion, _paid_frames, _project, env, paid, paid_video  # noqa: F401


# --------------------------------------------------------------------------- #
# 1. Хвост перед сцепкой
# --------------------------------------------------------------------------- #


def test_tail_cut_anchor_frame_selection():
    # 5 с при 24 к/с: 120 кадров, хвост 0.7 с ≈ 17 кадров → кадр 102 (4.25 с).
    assert G.anchor_frame_index(120, 24, 0.7) == 102
    assert G.anchor_frame_index(120, 24, 0.0) == 119  # 0 — последний кадр, как раньше
    assert G.anchor_frame_index(10, 24, 0.7) == 4  # короткое видео — не раньше середины
    assert G.anchor_frame_index(0, 24, 0.7) == 0
    assert G.tail_anchor_of({"prompt": "source=video_tail; video_ref=5; at=4.250"}) == pytest.approx(4.25)
    assert G.tail_anchor_of({"prompt": "source=video_tail; video_ref=5"}) is None  # старая пометка — последний кадр


def test_tail_cut_start_and_assembly_window(env):
    """H3 (только старт): старт продолжения — кадр за 0.7 с до конца видео плана 1, сборка срезает этот хвост.
    Старая пометка (последний кадр) по-прежнему подходит и хвост не режет — готовое не переделывается."""
    _client_, store = env
    pid, sid = _project(store)
    G.request_stage(store, pid, "refs")
    _motion(store, sid, 1)
    G.request_stage(store, pid, "keyframes", sid)
    G.request_stage(store, pid, "video", sid)
    G.request_stage(store, pid, "voice", sid)
    shots = V.get_script(store, sid)["shots"]
    video = V.selected_ref(store, pid, "shot", shots[0]["id"], "shot_video")
    duration = float(store.get_montage_asset(video["asset_id"])["duration_sec"])
    tail = V.selected_ref(store, pid, "shot", shots[1]["id"], "keyframe")
    at = G.tail_anchor_of(tail)
    assert tail["prompt"].startswith(f"source=video_tail; video_ref={video['id']}; at=")
    assert at == pytest.approx(duration - 0.7, abs=0.1)
    from app.aivideo_assemble import timeline

    plan = timeline(store, V.get_script(store, sid))
    first = plan["shots"][0]["video"]
    assert first["window"] == pytest.approx(at, abs=1e-3) and first["tail_cut"] == pytest.approx(duration - at, abs=1e-3)
    # Старая сцепка (пометка без at=): тот же старт подходит, хвост не режется.
    store.db.execute("UPDATE aiv_refs SET prompt = ? WHERE id = ?", (f"source=video_tail; video_ref={video['id']}",
                                                                     tail["id"]))
    again = G.start_frame_ref(store, pid, V.get_script(store, sid)["shots"], 1)[0]
    assert again["id"] == tail["id"]
    plan = timeline(store, V.get_script(store, sid))
    assert plan["shots"][0]["video"]["tail_cut"] is None
    assert plan["shots"][0]["video"]["window"] == pytest.approx(duration, abs=1e-3)
    # Ничего готового не «устарело» и не перезаказывается.
    assert G.estimate(store, pid, "video", sid)["count"] == 0
    assert G.estimate(store, pid, "keyframes", sid)["count"] == 0


# --------------------------------------------------------------------------- #
# 2. Промпт видео по частям, версия промпта
# --------------------------------------------------------------------------- #


def _chain_project(store):
    pid, sid = _project(store)
    V.update_script(store, sid, {"shots": [
        {"duration": 4, "location": "kitchen", "needs_motion": True, "characters": [{"id": "mira"}],
         "camera": {"shot": "medium", "move": "static"}, "action": "Мира садится на стул", "dialogue": [],
         "state": {"characters": [{"id": "mira", "pose": "standing", "facing": "camera", "position": "left"}]},
         "end_state": {"characters": [{"id": "mira", "pose": "sitting", "facing": "camera", "position": "left"}]}},
        {"duration": 4, "location": "kitchen", "needs_motion": True, "continues_from_prev": True,
         "characters": [{"id": "mira"}], "camera": {"shot": "medium", "move": "static"},
         "action": "Мира берёт чашку со стола", "dialogue": [],
         "state": {"characters": [{"id": "mira", "pose": "sitting", "facing": "camera", "position": "left"}]}},
    ]})
    return pid, sid


def test_per_part_video_prompt_only_own_events(env):
    _client_, store = env
    pid, sid = _chain_project(store)
    s1, s2 = V.get_script(store, sid)["shots"]
    job = {"project_id": pid, "target_id": s2["id"], "params": {"prompt_v": 2}}
    parts = C.video_prompt_parts(store, job, s2)
    assert parts["continuing"] and parts["part"].startswith("Continuing from the previous moment.")
    assert "берёт чашку" in parts["part"]
    # Событие прошлого плана не пересказывается ни в общем описании, ни в части.
    assert "садится" not in parts["part"] and "садится" not in parts["shared"]
    # Общее неизменное описание: кто и как выглядит (дословно), где, кадр, стороны от камеры, правило 180°.
    assert "родинка над губой" in parts["shared"] and "Кухня ночью" in parts["shared"]
    assert "screen-left" in parts["shared"] and "180-degree rule" in parts["shared"]
    assert parts["prompt"].startswith("Shared description") and " This part: " in parts["prompt"]
    first = C.video_prompt_parts(store, {**job, "target_id": s1["id"]}, s1)
    assert not first["continuing"] and "Continuing" not in first["part"] and "садится" in first["part"]
    # Заметка пересъёмки — в части.
    fixed = C.video_prompt_parts(store, {**job, "params": {"prompt_v": 2, "fix_note": "keep the hands still"}}, s2)
    assert "Fix from the previous take: keep the hands still." in fixed["part"]
    # Запуск без prompt_v (заказан до 30.11) — старый промпт, отпечаток запроса тот же.
    old = G.build_video_prompt(store, {"project_id": pid, "target_id": s2["id"], "params": {}}, s2)
    assert old.startswith("2D anime") and "Single continuous shot" in old and "Shared description" not in old


def test_new_jobs_carry_prompt_version(env):
    _client_, store = env
    pid, sid = _project(store)
    est = G.estimate(store, pid, "keyframes", sid)
    assert est["items"] and all(i["prompt_v"] == AO.PROMPT_VERSION for i in est["items"])
    out = G.request_stage(store, pid, "refs")
    job = G.get_job(store, out["run"]["done"][0]["job_id"])
    assert job["params"]["prompt_v"] == AO.PROMPT_VERSION
    assert AO.prompt_version({"params": {}}) == 1 and AO.prompt_version({"prompt_v": 2}) == 2


# --------------------------------------------------------------------------- #
# 3. Таблица непрерывности, стороны от камеры, проверка до оплаты
# --------------------------------------------------------------------------- #


def test_continuity_table_change_applies_from_its_shot_and_goes_into_every_frame(env):
    _client_, store = env
    pid, sid = _project(store)
    V.update_script(store, sid, {"shots": [
        {"duration": 3, "location": "kitchen", "characters": [{"id": "mira"}], "camera": {"shot": "medium"},
         "action": "Мира стоит у окна", "dialogue": []},
        {"duration": 3, "location": "kitchen", "characters": [{"id": "mira", "look": "pajamas"}],
         "camera": {"shot": "medium"}, "action": "Мира зевает", "dialogue": []},
        {"duration": 3, "location": "kitchen", "characters": [{"id": "mira", "look": "pajamas"}],
         "camera": {"shot": "medium"}, "action": "Мира смотрит в окно", "dialogue": [],
         "state": {"characters": [{"id": "mira", "pose": "standing", "facing": "left",
                                   "clothing": "мокрая голубая пижама"}]}},
        {"duration": 3, "location": "kitchen", "characters": [{"id": "mira", "look": "pajamas"}],
         "camera": {"shot": "medium"}, "action": "Мира садится", "dialogue": []},
    ]})
    shots = V.get_script(store, sid)["shots"]
    table = C.continuity_table(store, pid, shots)
    outfits = [(row["mira"]["outfit"], row["mira"]["outfit_since"]) for row in table]
    assert outfits[0] == ("", 1)
    assert outfits[1][0].startswith("голубая пижама в звёздочку") and outfits[1][1] == 2
    assert outfits[2] == ("мокрая голубая пижама", 3) and outfits[3] == ("мокрая голубая пижама", 3)
    # Одна и та же строка таблицы — в промптах кадров тех планов, где запись действует.
    G.request_stage(store, pid, "refs")
    run = G.request_stage(store, pid, "keyframes", sid)["run"]["done"]
    prompts = {G.get_job(store, d["job_id"])["target_id"]: G.get_job(store, d["job_id"])["prompt"] for d in run}
    line = C.character_line(table[2]["mira"])
    assert line in prompts[shots[2]["id"]] and line in prompts[shots[3]["id"]]
    assert line not in prompts[shots[0]["id"]] and C.character_line(table[0]["mira"]) in prompts[shots[0]["id"]]
    # v2 — утвердительно: без «No text, no letters…».
    assert "No text" not in prompts[shots[0]["id"]] and C.CLEAN_SURFACES in prompts[shots[0]["id"]]


def test_plan_check_flags_axis_jump_and_same_colour_lookalikes(env):
    _client_, store = env
    pid, sid = _project(store)
    V.save_character(store, pid, "Лена", "девушка 22 лет, рыжие волосы, оранжевая куртка", slug="lena")
    shot = {"duration": 3, "location": "kitchen", "camera": {"shot": "medium"}, "dialogue": []}
    V.update_script(store, sid, {"shots": [
        {**shot, "characters": [{"id": "mira"}, {"id": "lena"}], "action": "болтают",
         "state": {"characters": [{"id": "mira", "pose": "standing", "facing": "right", "position": "left"},
                                  {"id": "lena", "pose": "standing", "facing": "left", "position": "right"}]}},
        {**shot, "characters": [{"id": "mira"}, {"id": "lena"}], "action": "смеются",
         "state": {"characters": [{"id": "mira", "pose": "standing", "facing": "left", "position": "right"},
                                  {"id": "lena", "pose": "standing", "facing": "right", "position": "left"}]}},
    ]})
    shots = V.get_script(store, sid)["shots"]
    checks = C.plan_check(store, pid, shots, AO.get_options(store, pid))
    axis = [c for c in checks if c["what"] == "axis_180"]
    assert {c["idx"] for c in axis} == {2} and len(axis) == 2
    colours = [c for c in checks if c["what"] == "colours"]
    assert colours and all("разведи цвета" in c["detail"] for c in colours)  # Мира и Лена — обе рыжие/оранжевые
    # Тег cross_line — переход оси задуман: замечания нет.
    V.update_shot(store, shots[1]["id"], {"camera": {"shot": "medium", "move": "static", "tags": ["cross_line"]}})
    checks = C.plan_check(store, pid, V.get_script(store, sid)["shots"], {})
    assert not [c for c in checks if c["what"] == "axis_180"]
    # В оценке этапа и в карточке — до оплаты.
    est = G.estimate(store, pid, "keyframes", sid)
    assert est["plan_check"] and any("план до оплаты" in n for n in est["notes"])
    # Кот и Мира — разные силуэты (зверь и человек): цвета не сравниваются.
    assert C._similar(V.character_by_slug(store, pid, "mira"), V.character_by_slug(store, pid, "lena"))
    assert not C._similar(V.character_by_slug(store, pid, "mira"), V.character_by_slug(store, pid, "kot"))
    assert C.colours("синяя куртка, #ff0000") == ["blue", "red"] and C.colours("серьёзный взгляд, сердце") == []


def test_continuity_check_sends_table_to_gemini_and_returns_local_check(env):
    _client_, store = env
    pid, sid = _project(store)
    seen = []

    class Vision:
        def generate_content(self, model, payload):
            seen.append(payload)
            return {"candidates": [{"content": {"parts": [{"text": json.dumps({"checks": []})}]}}]}

    out = G.check_continuity(store, sid, client=Vision())
    assert "plan_check" in out
    G.request_stage(store, pid, "refs")
    G.request_stage(store, pid, "keyframes", sid)
    G.check_continuity(store, sid, client=Vision())
    texts = [p.get("text") or "" for p in seen[-1]["contents"][0]["parts"]]
    assert "screen_side" in texts[0] and "axis_180" in texts[0]
    assert texts[1].startswith("ТАБЛИЦА НЕПРЕРЫВНОСТИ") and "родинка над губой" in texts[1]


# --------------------------------------------------------------------------- #
# 4. Гигиена промптов
# --------------------------------------------------------------------------- #


def test_prompt_lint_negations_brands_markings_and_tiny_faces():
    codes = {i["code"] for i in lint_text("кот не двигается, no hat, without shoes", "действие")}
    assert codes == {"negation"}
    assert {i["code"] for i in lint_text("пьёт Coca-Cola у плаката", "действие")} == {"brand", "markings"}
    assert lint_text("a poster with a logo on the wall", "x")[0]["code"] == "markings"
    assert lint_text("плавно садится, легонько улыбается, clean design", "x") == []  # «легонько», «design» — ок
    human = {"mira": {"name": "Мира", "identity_card": "девушка"}, "beep": {"name": "Бип", "stand_in": "disc"}}
    wide = {"camera": {"shot": "wide"}, "cast": [{"id": "mira"}], "action": "Мира идёт"}
    tiny = [i for i in lint_shot(wide, human, "720p") if i["code"] == "tiny_face"]
    assert tiny and face_px("wide", "720p") < 60
    assert not [i for i in lint_shot({**wide, "camera": {"shot": "medium"}}, human, "720p") if "face" in i["code"]]
    assert not lint_shot({**wide, "cast": [{"id": "beep"}]}, human, "720p")  # у робота-диска лица нет


# --------------------------------------------------------------------------- #
# 5. Локальная проверка дубля (синтетические кадры)
# --------------------------------------------------------------------------- #

FPS = 24.0


def _moving(n: int, h: int = 36, w: int = 64) -> np.ndarray:
    """Плавное движение: синусоида сдвигается на 2 px за кадр (разница соседних ≈ 15 из 255)."""
    x = np.arange(w)[None, :]
    return np.stack([np.repeat(128 + 60 * np.sin((x + 2 * i) / 5.0), h, axis=0) for i in range(n)]).astype(np.float32)


def _codes(res: dict) -> dict[str, str]:
    return {line["code"]: line["mark"] for line in res["lines"]}


def test_take_check_clean_freeze_and_frozen_end():
    clean = analyze(_moving(96), FPS)
    assert clean["verdict"] == "✓" and clean["score"] == 8.0 and "clean" in _codes(clean)
    frames = _moving(120)
    frames[20:60] = frames[20]  # 40 одинаковых кадров = 39 переходов = 1.63 с > 1.5 с
    res = analyze(frames, FPS)
    assert _codes(res).get("freeze") == "✗" and res["score"] == 3.0
    frames = _moving(120)
    frames[20:50] = frames[20]  # 1.21 с — ещё не застывание
    assert "freeze" not in _codes(analyze(frames, FPS))
    frames = _moving(96)
    frames[-15:] = frames[-15]  # в конце замер 14/24 = 0.58 с — «успокоилась»
    res = analyze(frames, FPS)
    assert _codes(res) == {"frozen_end": "!"} and res["trim"]["tail_sec"] == pytest.approx(14 / FPS, abs=0.01)
    assert res["verdict"] == "!" and res["score"] == 6.0


def test_take_check_black_broken_edges_cuts_and_first_frame():
    assert _codes(analyze(np.zeros((48, 36, 64), np.float32), FPS)) == {"black": "✗"}
    frames = _moving(96)
    frames[40] = 0
    assert _codes(analyze(frames, FPS)).get("black") == "✗"
    frames = _moving(96)
    frames[0] = 255 - frames[1]  # битый первый кадр: скачок ≫ движения соседей
    res = analyze(frames, FPS)
    assert _codes(res).get("broken_first") == "!" and res["trim"]["head_frames"] == 1
    frames = _moving(96)
    frames[-1] = 255 - frames[-2]
    assert _codes(analyze(frames, FPS)).get("broken_last") == "!"
    frames = _moving(96)
    frames[48:] = 255 - frames[48:]  # склейка на 2.0 с
    assert _codes(analyze(frames, FPS)).get("cut") == "✗"
    assert "cut" not in _codes(analyze(frames, FPS, expected_cuts=[2.3]))  # ожидалась (±0.6 с) — ок
    assert _codes(analyze(_moving(96), FPS, expected_cuts=[3.0])).get("missing_cut") == "✗"
    frames = _moving(96)
    big = np.kron(frames[0], np.ones((2, 2), np.float32))  # тот же старт, другое разрешение
    assert _codes(analyze(frames, FPS, first_frame=big))["first_frame"] == "✓"
    assert _codes(analyze(frames, FPS, first_frame=255 - big))["first_frame"] == "✗"


# --------------------------------------------------------------------------- #
# 8. Дубли: выбор лучшего, сочетание цепочки, запасной дубль
# --------------------------------------------------------------------------- #


def test_takes_selection_best_and_chain_maximizes_worst_score():
    assert T.choose_best([{"score": 6, "take": 1}, {"score": 8, "take": 2}])["take"] == 2
    assert T.choose_best([{"score": 7, "take": 1}, {"score": 7, "take": 2}])["take"] == 1
    assert T.choose_best([{"score": None, "take": 1}]) is None
    a, b = {"ref_id": 1, "score": 9}, {"ref_id": 2, "score": 5}
    c, d = {"ref_id": 3, "score": 4, "parent": 1}, {"ref_id": 4, "score": 8, "parent": 2}
    compat = lambda p, t: not t.get("parent") or t["parent"] == p["ref_id"]  # noqa: E731
    # Лучший по отдельности (9) тянет худшее продолжение (4): берём пару с худшей оценкой 5, а не 4.
    assert T.choose_chain([[a, b], [c, d]], compat) == [b, d]
    assert T.choose_chain([[a, b], [c, d]]) == [a, d]  # без связи по хвосту — лучшие по отдельности
    x, y = {"ref_id": 5, "score": 7}, {"ref_id": 6, "score": 7}
    z, w = {"ref_id": 7, "score": 7, "parent": 5}, {"ref_id": 8, "score": 9, "parent": 6}
    assert T.choose_chain([[x, y], [z, w]], compat) == [y, w]  # худшая равна — больше сумма
    assert T.choose_chain([[a], [d]], compat) is None
    score, extra = T.apply_rubric({"faces": 9, "hands": 3, "motion": 9, "appearance": 9, "fix": "steady hands"}, 9)
    assert score == 7.5 and extra["fix"] == "steady hands" and not extra["text_present"]
    assert T.apply_rubric({"text_present": True}, 9)[0] == 3.0  # субтитры/надписи в кадре — не выше 3
    assert T.take_score({"score": {"kind": "video_qa", "score": 9}, "takecheck": {"verdict": "✗", "score": 3}})[
        "score"] == T.LOCAL_FAIL_CAP


def test_fixed_two_takes_chain_picks_best_combination(env, monkeypatch):
    """Два дубля, план 2 продолжает план 1 хвостом (H3): дубль k плана 2 снят с хвоста дубля k плана 1; выбрано
    сочетание с наибольшей худшей оценкой, старт плана 2 — хвост выбранного видео плана 1."""
    _client_, store = env
    pid, sid = _project(store)
    AO.update_options(store, pid, {"takes": 2})
    G.request_stage(store, pid, "refs")
    _motion(store, sid, 1, 2)
    G.request_stage(store, pid, "keyframes", sid)
    est = G.estimate(store, pid, "video", sid)
    assert [i["take"] for i in est["items"]] == [1, 2, 1, 2] and any("дубли: +2 шт." in n for n in est["notes"])
    table = {(1, 1): 9.0, (1, 2): 5.0, (2, 1): 4.0, (2, 2): 8.0}
    real = T.take_score

    def fake(ref):
        out = real(ref)
        job = G.get_job(store, int(ref["job_id"])) if ref and ref.get("job_id") else None
        if job and job["ref_kind"] == "shot_video":
            idx = V.get_shot(store, job["target_id"])["idx"]
            out["score"] = table.get((idx, int(job["params"].get("take") or 1)), out["score"])
        return out

    monkeypatch.setattr(T, "take_score", fake)
    out = G.request_stage(store, pid, "video", sid)
    assert out["status"] == "done" and len(out["run"]["done"]) == 4, out["run"]
    s1, s2 = V.get_script(store, sid)["shots"][:2]
    jobs = {(V.get_shot(store, j["target_id"])["idx"], G.get_job(store, j["id"])["params"].get("take")): j
            for j in G.list_jobs(store, project_id=pid) if j["ref_kind"] == "shot_video"}
    parent = G.get_job(store, jobs[(2, 2)]["id"])["params"]["parent_video_ref_id"]
    assert parent == jobs[(1, 2)]["result_ref_id"]  # дубль 2 продолжения — с хвоста дубля 2
    sel1 = V.selected_ref(store, pid, "shot", s1["id"], "shot_video")
    sel2 = V.selected_ref(store, pid, "shot", s2["id"], "shot_video")
    assert sel1["id"] == jobs[(1, 2)]["result_ref_id"] and sel2["id"] == jobs[(2, 2)]["result_ref_id"]
    start = G.start_frame_ref(store, pid, V.get_script(store, sid)["shots"], 1)[0]
    assert start["prompt"].startswith(f"source=video_tail; video_ref={sel1['id']}; at=")
    view = V.script_view(store, sid)
    assert [t["take"] for t in view["shots"][0]["takes"]] == [1, 2]
    assert view["shots"][0]["take_check"]["lines"]  # локальная проверка выбранного видео — на раскадровке
    assert not any(v["stale"] for v in V.list_refs(store, pid, "shot", s2["id"], "shot_video"))


class RubricVision(FakeVideoVision):
    """Gemini-оценка дубля: по очереди отдаёт оценки ``scores`` с пунктами и заметкой fix."""

    def __init__(self, scores):
        super().__init__()
        self.scores = list(scores)

    def generate_content(self, model, payload):
        parts = payload["contents"][0]["parts"]
        if parts[0].get("text") == G.VIDEO_QA_PROMPT:
            self.video_calls += 1
            s = self.scores.pop(0) if self.scores else 9
            body = {"score": s, "ok": s >= 7, "issues": [], "faces": s, "hands": s, "motion": s, "appearance": s,
                    "text_present": False, "fix": "" if s >= 7 else "keep the face sharp and still"}
            return {"candidates": [{"content": {"parts": [{"text": json.dumps(body)}]}}]}
        return super().generate_content(model, payload)


@pytest.mark.parametrize("first_score, rescued", [(5, True), (9, False)])
def test_rescue_take_only_when_first_scores_below_threshold(paid_video, monkeypatch, first_score, rescued):
    (_client_, store), img, vid = paid_video
    vid.uncertain = False
    vision = RubricVision([first_score, 9])
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(G, "_vision_client", lambda: vision)
    pid, sid = _project(store, provider="polza")
    V.update_style(store, pid, {"video_model": "bytedance/seedance-2-fast"})
    AO.update_options(store, pid, {"takes_mode": "rescue"})
    _paid_frames(store, sid, pid)
    req = G.request_stage(store, pid, "video", sid)
    items = req["estimate"]["items"]
    assert [i.get("rescue", False) for i in items] == [False, True]
    # Запасной дубль — в сумме карточки (владелец видит максимум) и в её тексте.
    assert req["estimate"]["total_rub"] == pytest.approx(2 * items[0]["estimate_rub"])
    card = A.get_approval(store, req["approval_id"])
    assert "запасные дубли" in card["question"]
    posts = vid.posts
    A.decide(store, req["approval_id"], "approve", actor="ui")
    G.run_pending(store)
    jobs = G.list_jobs(store, approval_id=req["approval_id"])
    rescue = next(j for j in jobs if G.get_job(store, j["id"])["params"].get("rescue"))
    spent = G.spent_approval(store, req["approval_id"])
    if rescued:
        assert vid.posts == posts + 2 and rescue["status"] == "done"
        assert "keep the face sharp and still" in G.get_job(store, rescue["id"])["prompt"]  # заметка оценки
        shot = V.get_script(store, sid)["shots"][0]
        assert V.selected_ref(store, pid, "shot", shot["id"], "shot_video")["id"] == rescue["result_ref_id"]
        assert spent == pytest.approx(2 * vid.cost)
    else:
        assert vid.posts == posts + 1 and rescue["status"] == "cancelled" and "не понадобился" in rescue["error"]
        assert spent == pytest.approx(vid.cost)  # запасной не списан


def test_reshoot_takes_dependent_continuations_and_needs_approval(paid_video, monkeypatch):
    (_client_, store), img, vid = paid_video
    vid.uncertain = False
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(G, "_vision_client", lambda: RubricVision([4, 9, 9, 9]))
    pid, sid = _project(store, provider="polza")
    V.update_style(store, pid, {"video_model": "minimax/hailuo-3-max"}, owner=True)  # хвост — старт продолжения
    _paid_frames(store, sid, pid, motion=(1, 2))
    req = G.request_stage(store, pid, "video", sid)
    A.decide(store, req["approval_id"], "approve", actor="ui")
    G.run_pending(store)
    s1, s2 = V.get_script(store, sid)["shots"][:2]
    assert T.reshoot_items(store, s1["id"]) == [f"shot:{s1['id']}:shot_video", f"shot:{s2['id']}:shot_video"]
    posts = vid.posts
    out = T.reshoot(store, s1["id"])
    assert out["status"] == "awaiting_approval" and out["estimate"]["count"] == 2  # без «Разрешить» — ни POST
    assert vid.posts == posts
    first = next(i for i in out["estimate"]["items"] if i["target_id"] == s1["id"])
    assert first["fix_note"] == "keep the face sharp and still"


# --------------------------------------------------------------------------- #
# 7. Лист персонажа из поворота
# --------------------------------------------------------------------------- #


def test_sheet_composition_and_turn_progress_synthetic():
    from PIL import Image

    colours = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (0, 255, 255), (255, 0, 255)]
    sheet = TS.compose_sheet([Image.new("RGB", (90, 160), c) for c in colours])
    assert sheet.size == (2400, 1800)
    for k, c in enumerate(colours):
        cx, cy = (k % 3) * 800 + 400, (k // 3) * 900 + 450
        assert sheet.getpixel((cx, cy)) == c
    assert sheet.getpixel((5, 5)) == TS.SHEET_BG  # поля — светло-серый фон
    half = TS.compose_sheet([Image.new("RGB", (100, 100), (1, 2, 3))] + [None] * 5)
    assert half.getpixel((1200, 450)) == TS.SHEET_BG  # пустая ячейка — фон
    # Ход поворота — по накопленному движению: стояние в начале и в конце не считается.
    still = np.full((10, 18, 32), 100.0, np.float32)
    x = np.arange(32)[None, :]
    turn = np.stack([np.repeat(128 + 60 * np.sin((x + 2 * i) / 5.0), 18, axis=0) for i in range(40)]).astype(np.float32)
    frames = np.concatenate([still, turn, np.repeat(turn[-1:], 10, axis=0)])
    times = TS.turn_progress_times(frames, 10.0)
    assert times == sorted(times) and times[2] == pytest.approx(3.0, abs=0.3) and times[4] == pytest.approx(4.9, abs=0.2)
    assert TS.turn_progress_times(np.repeat(still[:1], 11, axis=0), 10.0) == [0.0, 0.25, 0.5, 0.75, 1.0]


def test_sheets_stage_dry_run_builds_sheet_and_v2_frames_use_it(env):
    _client_, store = env
    pid, sid = _project(store)
    G.request_stage(store, pid, "refs")
    mira = V.character_by_slug(store, pid, "mira")
    est = G.estimate(store, pid, "sheets", items=[f"character:{mira['id']}"])
    assert [i["ref_kind"] for i in est["items"]] == ["turn_clip", "face_clip"] and est["total_rub"] == 0
    out = G.request_stage(store, pid, "sheets", items=[f"character:{mira['id']}"])
    assert out["status"] == "done" and len(out["run"]["done"]) == 2, out
    sheet = V.selected_ref(store, pid, "character", mira["id"], TS.SHEET_KIND)
    asset = store.get_montage_asset(sheet["asset_id"])
    assert (asset["width"], asset["height"]) == (2400, 1800) and sheet["prompt"].startswith("turn=")
    start = V.selected_ref(store, pid, "character", mira["id"], TS.START_KIND)
    assert start is not None  # своих картинок нет — старт поворота: передний вид из разворота
    # Новые кадры (v2) берут лист из поворота каноном; ничего готового не «устарело».
    kf = G.request_stage(store, pid, "keyframes", sid)
    job = G.get_job(store, kf["run"]["done"][0]["job_id"])
    assert "mira: лист из поворота" in job["params"]["ref_roles"]


def test_sheets_paid_estimate_shows_cost_and_goes_through_card(paid_video):
    (_client_, store), img, vid = paid_video
    pid, sid = _project(store, provider="polza")
    req = G.request_stage(store, pid, "refs")
    A.decide(store, req["approval_id"], "approve", actor="ui")
    G.run_pending(store)
    mira = V.character_by_slug(store, pid, "mira")
    est = G.estimate(store, pid, "sheets", items=[f"character:{mira['id']}"])
    from app.aivideo_providers import video_price

    want = sum(video_price(i["model"], i["resolution"], i["seconds"], "polza")["rub"] for i in est["items"])
    assert est["paid"] and est["total_rub"] == pytest.approx(want) and est["total_rub"] > 0
    posts = vid.posts
    out = G.request_stage(store, pid, "sheets", items=[f"character:{mira['id']}"])
    assert out["status"] == "awaiting_approval"
    G.run_pending(store)
    assert vid.posts == posts  # без «Разрешить» владельца — ни одного POST
    card = A.get_approval(store, out["approval_id"])
    assert "лист персонажа из видео-поворота" in card["question"]
