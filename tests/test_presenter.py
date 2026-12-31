"""Ведущая: игра по словам, рот по звуку, задание в очереди, готовый webm — файлом и слоем (app/presenter*.py)."""

from __future__ import annotations

import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

from app import presenter as P
from app import presenter_cues as C
from app import render_queue as RQ
from app.presenter_lipsync import lips
from app.settings import settings
from test_render import _store

WORDS = [{"word": w, "start": a, "end": b} for w, a, b in (
    ("Всем", 0.2, 0.5), ("привет!", 0.5, 1.0), ("Сегодня", 1.6, 2.1), ("соберём", 2.1, 2.6), ("оверлей", 2.6, 3.2),
    ("за", 3.2, 3.4), ("десять", 3.4, 3.8), ("минут.", 3.8, 4.3), ("Не", 5.0, 5.2), ("получилось?", 5.2, 5.9))]


def tone(path: Path, sec: float = 6.4) -> Path:
    """«Голос»: громко на словах, тихо между ними."""
    t = np.arange(int(sec * 16000)) / 16000
    x = np.zeros_like(t)
    for w in WORDS:
        on = (t >= w["start"]) & (t < w["end"])
        x[on] = .3 * np.sin(2 * np.pi * 180 * t[on]) * (1 + .5 * np.sin(2 * np.pi * 900 * t[on]))
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(16000)
        fh.writeframes((x * 32767).astype("<i2").tobytes())
    return path


@pytest.fixture()
def store(tmp_path, monkeypatch):
    return _store(tmp_path, monkeypatch)


@pytest.fixture()
def voice(store, tmp_path):
    path = tone(tmp_path / "voice.wav")
    return store.create_montage_asset(kind="audio", label="реплика", file_path=str(path), duration_sec=6.4, has_audio=True)


@pytest.fixture()
def clip(store, tmp_path):
    """Клип 9:16: два куска одной записи (0–3 и 3–6.4 с), слова субтитров — «куски подряд»."""
    path = tone(settings.source_dir / "rec.wav")
    source = store.create_source("upload", path, duration_sec=6.4)
    analysis = store.create_ai_analysis(source["id"], "mock", status="succeeded")
    segs = [store.create_ai_segment(analysis["id"], {"start_sec": a, "end_sec": b, "title": "кусок"}, min_duration=1)
            for a, b in ((0, 3), (3, 6.4))]
    plan = store.create_clip_plan(source["id"], analysis["id"], "Гайд", segment_ids=[s["id"] for s in segs])
    store.set_clip_plan_subtitles(plan["id"], {"words": WORDS})
    return plan


def webm(path: Path, sec: float = 6.4) -> Path:
    """Маленький WebM с альфой, как отдаёт воркер."""
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=red@0.0:s=130x100:r=30:d={sec},format=rgba",
                    "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "200k", "-auto-alt-ref", "0",
                    "-metadata:s:v:0", "alpha_mode=1", str(path)], check=True)
    return path


# --------------------------------------------------------------------------- игра


def test_spoken_turns_numbers_and_latin_into_russian_sounds():
    assert C.spoken("2014,") == "две тысячи четырнадцать"
    assert C.spoken("«OBS»") == "обс" and C.spoken("Ёлка!") == "ёлка"
    assert C.spoken("10%") == "десять процентов" and C.spoken("—") == ""


def test_phrases_break_on_pauses_and_sentence_ends():
    ph = C.phrases(WORDS)
    assert [p["text"] for p in ph] == ["Всем привет!", "Сегодня соберём оверлей за десять минут.", "Не получилось?"]
    assert ph[1]["say"] == "сегодня соберём оверлей за десять минут"


def test_auto_play_is_modest_and_repeatable():
    n = C.frames(6.4)
    one = C.build(WORDS, 6.4, [[0] * 5] * n, [0] * n)
    assert one == C.build(WORDS, 6.4, [[0] * 5] * n, [0] * n)
    assert one["gestures"][0]["k"] == "Wave" and len(one["gestures"]) == 1, "жест — один на приветствие"
    happy = [e for e in one["emotions"] if e["k"] == "happy"]
    assert happy and all(e["b"] - e["a"] <= 1.5 for e in happy)
    assert one["breath"] and one["blinks"] and one["acts"] and one["size"] == [1300, 1000]


def test_long_talk_gets_a_gesture_at_most_every_14_seconds():
    words = [{"word": f"слово{'.' if i % 8 == 7 else ''}", "start": i * .5, "end": i * .5 + .4} for i in range(240)]
    starts = [g["a"] for g in C.auto_gestures(C.phrases(words), 120.0)]
    assert 4 <= len(starts) <= 9 and min(b - a for a, b in zip(starts, starts[1:])) >= C.GESTURE_EVERY


def test_own_cues_by_second_and_by_word():
    got = C.norm_gestures([{"gesture": "point", "at": "оверлей"}, {"gesture": "Shrug", "at": 5.0, "dur": 1}], WORDS, 6.4)
    assert got[0] == {"k": "Point", "a": 2.5, "b": 4.1, "side": "R"}
    assert {g["side"] for g in got if g["k"] == "Shrug"} == {"R", "L"}
    faces = C.norm_emotions([{"emotion": "happy", "at": 0, "dur": 3}], WORDS, 6.4)
    assert [(e["k"], e["a"], e["b"]) for e in faces] == [("happy", 0.0, 1.4), ("smile", 1.1, 3.0)]


def test_same_hand_gestures_do_not_overlap():
    got = C.norm_gestures([{"gesture": "Open", "at": 1, "dur": 3}, {"gesture": "Fist", "at": 2, "dur": 2},
                           {"gesture": "Peace", "at": 1.5, "dur": 1, "side": "L"}], [], 10)
    assert [(g["k"], g["b"]) for g in got] == [("Open", 2.0), ("Peace", 2.5), ("Fist", 4.0)]


@pytest.mark.parametrize("cue", [{"gesture": "Dab", "at": 1}, {"gesture": "Open"}, {"gesture": "Open", "at": "кекс"},
                                 {"gesture": "Open", "at": 99}, {"gesture": "Open", "at": 1, "side": "Q"}])
def test_wrong_gesture_is_explained(cue):
    with pytest.raises(C.CueError):
        C.norm_gestures([cue], WORDS, 6.4)


def test_mouth_opens_on_words_and_shuts_in_pauses(tmp_path):
    from app.audio_map import _pcm_f32

    x = _pcm_f32(tone(tmp_path / "v.wav"))
    n = C.frames(6.4)
    mouth, talk = lips(x, 16000, [(p["a"], p["b"], p["say"]) for p in C.phrases(WORDS)], n)
    assert mouth.shape == (n, 5) and mouth[20:28].sum(1).max() > .2, "«привет» — рот открыт"
    assert mouth[int(4.65 * 30)].sum() < .05 and talk[int(4.7 * 30)] < .5, "пауза — закрыт"


# --------------------------------------------------------------------------- задание и результат


def test_asset_voice_goes_to_queue_and_back_as_layer(store, voice, tmp_path):
    seen = []
    RQ.on_done(lambda: seen.append(P.collect(store)))
    try:
        job = P.create(store, asset_id=voice["id"], words=WORDS, at=12.5)
        assert job["status"] == "queued" and job["words_from"] == "words" and "laptop_render.py" in job["note"]
        assert P.create(store, asset_id=voice["id"], words=WORDS, at=12.5)["job_id"] == job["job_id"], "то же — не второй раз"
        got = RQ.claim(store, "ноут", {"host": "x"}, ("presenter",), ("blender",))
        assert got["payload"]["frames"] == 192 and len(got["payload"]["cues"]["lips"]) == 192
        assert str(tmp_path) not in str(got["payload"]), "путей этого компьютера в задании нет"
        assert "привет" not in str(got["payload"]["cues"]), "слов реплики — тоже"
        RQ.complete(store, got["id"], "ноут", webm(tmp_path / "out.webm"), {"frames": 192})
    finally:
        RQ._on_done.pop()  # noqa: SLF001
    assert seen == [1] and P.collect(store) == 0
    done = P.view(store, job["job_id"])
    asset = store.get_montage_asset(done["asset_id"])
    assert asset["kind"] == "video" and asset["mime_type"] == "video/webm" and asset["has_audio"], "голос вшит"
    assert done["layers"] == [{"type": "video", "start": 12.5, "end": 18.9, "x": 0.5, "y": 0.7837,
                               "props": {"asset_id": asset["id"], "w": 1080, "audio": True}}]
    again = P.create(store, asset_id=voice["id"], words=WORDS, at=12.5)
    assert again["reused"] and again["asset_id"] == asset["id"]


def test_deleted_result_can_be_ordered_again(store, voice, tmp_path):
    job = P.create(store, asset_id=voice["id"], words=WORDS)
    RQ.claim(store, "pc", {"host": "x"}, ("presenter",))
    RQ.complete(store, job["job_id"], "pc", webm(tmp_path / "out.webm"))
    done = P.view(store, job["job_id"])
    Path(store.get_montage_asset(done["asset_id"])["file_path"]).unlink()
    assert P.view(store, job["job_id"])["status"] == "failed"
    assert P.create(store, asset_id=voice["id"], words=WORDS)["job_id"] != job["job_id"]


def test_opaque_result_is_refused(store, voice, tmp_path):
    job = P.create(store, asset_id=voice["id"], words=WORDS)
    RQ.claim(store, "pc", {"host": "x"}, ("presenter",))
    flat = tmp_path / "flat.webm"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=130x100:d=1", "-c:v", "libvpx-vp9", str(flat)],
                   check=True)
    RQ.complete(store, job["job_id"], "pc", flat)
    got = P.view(store, job["job_id"])
    assert got["status"] == "failed" and "без прозрачности" in got["error"]


def test_clip_voice_uses_subtitles_and_clip_time(store, clip, tmp_path):
    job = P.create(store, clip_id=clip["id"], start=1.5, end=4.5, gestures="none")
    assert job["words_from"] == "субтитры клипа" and job["duration_sec"] == 3.0 and job["gestures"] == []
    RQ.claim(store, "pc", {"host": "x"}, ("presenter",))
    RQ.complete(store, job["job_id"], "pc", webm(tmp_path / "out.webm", 3))
    done = P.view(store, job["job_id"])
    assert not done["has_audio"], "голос в клипе уже есть"
    (layer,) = done["layers"]
    assert (layer["start"], layer["end"]) == (1.5, 4.5) and "audio" not in layer["props"]


def test_layer_is_split_by_cuts_so_lips_stay_in_sync(store, clip, tmp_path):
    store.set_clip_plan_render_settings(clip["id"], {"cuts": [{"start": 2.0, "end": 2.5}]})
    target = {"clip_id": clip["id"], "asset_id": None, "start": 1.0, "end": 5.0, "at": None}
    got = P.layers(store, target, {"id": 7, "width": 1300, "height": 1000})
    assert [(x["start"], x["end"], x["props"].get("from")) for x in got] == [(1.0, 2.0, None), (2.5, 5.0, 1.5)]


def test_clip_voice_follows_piece_speed(store, clip):
    from app.audio_map import _pcm_f32

    plan = store.get_clip_plan(clip["id"])
    plain = P.clip_voice(store, plan)
    raw = _pcm_f32(Path(store.get_source(plan["source_id"])["local_path"]))
    assert abs(len(plain) / 16000 - 6.4) < .01 and np.corrcoef(plain[:len(raw)][:100000], raw[:100000])[0, 1] > .99
    plan["segments"][1]["speed"] = 2.0
    fast = P.clip_voice(store, plan)
    assert abs(len(fast) / 16000 - 4.7) < .01, "второй кусок вдвое короче"


def test_nothing_to_say_is_a_clear_error(store, voice, monkeypatch):
    with pytest.raises(P.PresenterError, match="clip_id"):
        P.create(store)
    with pytest.raises(P.PresenterError, match="меньше"):
        P.create(store, asset_id=voice["id"], start=6.3, words=WORDS)
    monkeypatch.setattr("app.explainer_gen.transcribe_words", lambda path: [])
    with pytest.raises(P.PresenterError, match="не слышно речи"):
        P.create(store, asset_id=voice["id"])


def test_script_text_takes_timing_from_speech(store, voice, monkeypatch):
    monkeypatch.setattr("app.explainer_gen.transcribe_words", lambda path: WORDS)
    assert P.create(store, asset_id=voice["id"], text="Всем привет!")["words_from"] == "text на времени речи"


def test_list_is_filtered_by_clip(store, clip, voice):
    own = P.create(store, clip_id=clip["id"])
    P.create(store, asset_id=voice["id"], words=WORDS)
    assert [j["job_id"] for j in P.list_jobs(store, clip_id=clip["id"])] == [own["job_id"]]
    assert len(P.list_jobs(store)) == 2 and len(P.list_jobs(store, limit=1)) == 1


def test_tools_order_and_report(store, clip, voice):
    from app.agent_tools import run_tool
    from app.tool_core import ToolContext

    ctx = ToolContext(store=store, clip_plan_id=clip["id"])
    job, ok = run_tool(ctx, "presenter_create", {"gestures": [{"gesture": "Fist", "at": "привет"}]}, validate=True)
    assert ok, job
    assert [g["k"] for g in job["gestures"]] == ["Fist"] and "presenter_status" in job["next"]
    got, ok = run_tool(ctx, "presenter_status", {"job_id": job["job_id"]}, validate=True)
    assert ok and got["status"] == "queued"
    bad, ok = run_tool(ctx, "presenter_create", {"gestures": [{"gesture": "Fist", "at": "кекс"}]}, validate=True)
    assert not ok and "кекс" in bad["error"]


# --------------------------------------------------------------------------- очередь: кто что берёт


def test_worker_takes_only_its_kinds_and_backends(store):
    RQ.enqueue(store, {"render_backend": "threejs"}, key="a")
    RQ.enqueue(store, {"x": 1}, key="b", kind="music_video")
    RQ.enqueue(store, {"render_backend": "blender"}, key="c")
    RQ.enqueue(store, {}, key="d", kind="presenter")
    got = [RQ.claim(store, "ноут", {"host": "x"}, ("presenter", "series3d"), ("blender",)) for _ in range(3)]
    assert [j and j["key"] for j in got] == ["c", "d", None]
    assert RQ.claim(store, "pc", {"host": "y"}, ("series3d", "music_video"))["key"] == "a"


def test_waiting_label_knows_who_can_take_it(store):
    job = RQ.enqueue(store, {}, key="d", kind="presenter")
    RQ.touch_worker(store, "старый", {"host": "pc"})
    assert RQ.worker_online(store, "series3d") and not RQ.worker_online(store, "presenter")
    assert "ждёт компьютер" in RQ.wait_label(store, job)[0]
    RQ.claim(store, "ноут", {"host": "x"}, ("presenter",))
    assert RQ.worker_online(store, "presenter")
