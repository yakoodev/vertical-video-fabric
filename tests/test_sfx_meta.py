"""Паспорт звука (app/sfx_meta.py, app/sfx_meta.json): замер точки синхронизации и размещение звука по ней."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

from app import sfx_meta as M
from app import sfx_rules as sx

ROOT = Path(__file__).resolve().parent.parent
RATE = M.RATE
rng = np.random.default_rng(7)


def _burst(at: float, total: float = 1.0, decay: float = 0.08) -> np.ndarray:
    """Тишина до ``at``, потом удар: шум с экспоненциальным спадом (как запись удара)."""
    n = int(total * RATE)
    x = np.zeros(n)
    i = int(at * RATE)
    t = np.arange(n - i) / RATE
    x[i:] = rng.standard_normal(n - i) * np.exp(-t / decay) * 0.5
    return x


def _swell(peak: float, total: float = 1.6) -> np.ndarray:
    """Нарастание шума до ``peak`` и быстрый спад (вжух / райзер / брам)."""
    n = int(total * RATE)
    t = np.arange(n) / RATE
    env = np.where(t <= peak, (t / peak) ** 3, np.exp(-(t - peak) / 0.05))
    return rng.standard_normal(n) * env * 0.5


# ---------------------------------------------------------------- замер


@pytest.mark.parametrize("at", [0.0, 0.12, 0.3])
def test_onset_finds_attack(at):
    got = M.analyze(_burst(at), how="onset")
    assert got["sync_at"] == pytest.approx(at, abs=0.012)
    assert got["how"] == "onset"
    assert got["timing"]["audible_start"] <= got["timing"]["peak"] <= got["timing"]["audible_end"]


def test_onset_only_in_first_window():
    # Атака на 0.8 с — за окном 0.5 с: поток в окне пуст, звук «с начала» (0), а не хвост
    got = M.onset_time(_burst(0.8, total=1.2))
    assert got <= M.ONSET_WINDOW_SEC


def test_auto_takes_peak_of_swell_and_onset_of_hit():
    swell = M.analyze(_swell(0.8), how="auto")
    assert swell["how"] == "peak" and swell["sync_at"] == pytest.approx(0.8, abs=0.04)
    hit = M.analyze(_burst(0.05), how="auto")
    assert hit["how"] == "onset" and hit["sync_at"] == pytest.approx(0.05, abs=0.012)
    # явный onset у нарастания остаётся атакой (реакции зала так и ставятся)
    assert M.analyze(_swell(0.8), how="onset")["sync_at"] < 0.5


def test_peak_and_loop_modes():
    assert M.analyze(_swell(0.4), how="peak")["sync_at"] == pytest.approx(0.4, abs=0.04)
    loop = M.analyze(_burst(0.2), how="loop")
    assert loop["sync_at"] == 0.0 and loop["how"] == "loop"
    with pytest.raises(ValueError):
        M.analyze(_burst(0.1), how="middle")


def test_silence_does_not_crash():
    got = M.analyze(np.zeros(RATE // 2), how="auto")
    assert got["sync_at"] == 0.0 and got["level"]["peak_db"] == M.SILENT_DB


def test_under_voice_db_bounds_and_order():
    lo, hi = M.UNDER_VOICE_RANGE_DB
    quiet_bass = M.under_voice_db(0.05, -30.0)
    loud_voice_band = M.under_voice_db(0.9, -6.0)
    assert lo <= loud_voice_band < quiet_bass <= hi
    assert M.under_voice_db(1.0, 20.0) == lo
    # шум почти весь в полосе речи, бас-тон — нет
    tone = np.sin(2 * np.pi * 60 * np.arange(RATE) / RATE)
    assert M.voice_band_share(rng.standard_normal(RATE)) > M.voice_band_share(tone)


# ---------------------------------------------------------------- данные в репозитории


def _meta() -> dict:
    return json.loads(M.META_PATH.read_text(encoding="utf-8"))


def test_committed_passport_covers_freesound_pack():
    spec = importlib.util.spec_from_file_location("fetch_sfx_for_test", ROOT / "tools" / "fetch_sfx.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    names = {f"{row[0]}.ogg" for row in module.FREESOUND_SFX}
    meta = _meta()
    assert names <= set(meta["packs"]["freesound"]), names - set(meta["packs"]["freesound"])
    assert {"tension", "kenney-impact"} <= set(meta["packs"])


def test_committed_passport_records_are_sane():
    for pack, items in _meta()["packs"].items():
        for file, rec in items.items():
            where = f"{pack}/{file}"
            assert rec["sync"]["meets"] in M.MEETS, where
            assert rec["sync"]["how"] in M.HOW, where
            assert 0.0 <= rec["sync"]["at"] <= rec["duration"] + 1e-6, where
            assert M.UNDER_VOICE_RANGE_DB[0] <= rec["level_under_voice"] <= M.UNDER_VOICE_RANGE_DB[1], where
            assert isinstance(rec["use_for"], list) and isinstance(rec["avoid_for"], list), where
            tm = rec["timing"]
            assert tm["audible_start"] <= tm["onset"] <= tm["body_end"] <= tm["audible_end"] + 1e-6, where


def test_committed_passport_matches_sound_roles():
    fs = _meta()["packs"]["freesound"]
    # вжух — пик пролёта, райзер — вершина в конце, бум — атака в начале, смех — с события
    assert fs["whoosh-soft.ogg"]["sync"]["meets"] == "move-peak" and fs["whoosh-soft.ogg"]["sync"]["at"] > 0.1
    assert fs["riser.ogg"]["sync"]["meets"] == "arrival" and fs["riser.ogg"]["sync"]["at"] > fs["riser.ogg"]["duration"] / 2
    assert fs["drama-boom.ogg"]["sync"]["at"] < 0.05 and "shout" in fs["drama-boom.ogg"]["use_for"]
    assert fs["laugh-sitcom.ogg"]["sync"]["meets"] == "action-start" and fs["laugh-sitcom.ogg"]["sync"]["at"] < 0.3
    assert "transition" in fs["whoosh-1.ogg"]["use_for"]
    assert all(r["sync"]["how"] == "loop" for f, r in _meta()["packs"]["tension"].items() if f.startswith("bed-"))


# ---------------------------------------------------------------- чтение и размещение


def test_lookup_follows_legacy_and_aliases():
    assert M.lookup("sfx:freesound/ding.ogg") == M.lookup("sfx:freesound/pop-soft.ogg") is not None
    assert M.lookup("sfx:generated/whoosh.ogg") == M.lookup("sfx:freesound/whoosh-1.ogg")
    assert M.lookup("sfx:nope/x.ogg") is None and M.lookup("sticker:x/y.png") is None
    assert M.sync_at("sfx:nope/x.ogg", 0.05) == 0.05


def test_placement_meets_event_and_clamps_at_zero():
    at = M.sync_at("sfx:freesound/riser.ogg")
    mid = M.placement("sfx:freesound/riser.ogg", 5.0)
    assert mid["start"] + mid["sync_at"] == pytest.approx(5.0, abs=1e-3) and mid["offset"] == 0
    early = M.placement("sfx:freesound/riser.ogg", 0.5)
    assert early["start"] == 0 and early["offset"] == pytest.approx(at - 0.5, abs=1e-3)


def test_sfx_rules_place_each_sound_by_its_sync_point():
    pack = {"whoosh-soft.ogg", "drama-boom.ogg"}
    old = sx.SOUNDS["transition"]
    sx.SOUNDS["transition"] = ("whoosh-soft.ogg",)
    try:
        res = sx.place_sfx([5.0], [(8.0, 9.5, "крик")], [], 20.0, available=pack)
    finally:
        sx.SOUNDS["transition"] = old
    layers = {l["props"]["asset_id"]: l for l in res["layers"] if l["type"] == "audio"}
    whoosh = layers["sfx:freesound/whoosh-soft.ogg"]
    boom = layers["sfx:freesound/drama-boom.ogg"]
    assert whoosh["start"] == pytest.approx(5.0 - M.sync_at("sfx:freesound/whoosh-soft.ogg"), abs=1e-3)
    assert whoosh["start"] != pytest.approx(5.0 - sx.CUT_LEAD, abs=1e-3)  # больше не общий сдвиг 50 мс
    assert boom["start"] == pytest.approx(8.0 - M.sync_at("sfx:freesound/drama-boom.ogg"), abs=1e-3)
    check = sx.check_sfx(res["layers"], [5.0], 20.0, res["dropped"], available=pack)
    assert check["ok"], check
    # негативный контроль: тот же вжух, поставленный по старому правилу (−50 мс), мимо склейки
    shifted = [{**whoosh, "start": 5.0 - sx.CUT_LEAD}]
    assert not sx.check_sfx(shifted, [5.0], 20.0, available=pack)["ok"]


def test_sfx_rules_offset_when_event_is_before_sync_point():
    pack = {"whoosh-soft.ogg"}
    old = sx.SOUNDS["transition"]
    sx.SOUNDS["transition"] = ("whoosh-soft.ogg",)
    try:
        layers = sx.sfx_layers([{"t": 0.05, "kind": "transition"}], pack, 10.0)
    finally:
        sx.SOUNDS["transition"] = old
    assert layers[0]["start"] == 0 and layers[0]["props"]["offset"] > 0
    assert sx.check_sfx(layers, [0.05], 10.0, available=pack)["ok"]


def test_unknown_sound_keeps_old_rule():
    assert sx.sound_sync("sfx:freesound/missing.ogg", "transition") == sx.CUT_LEAD
    assert sx.sound_sync("sfx:freesound/missing.ogg", "shout") == 0.0


# ---------------------------------------------------------------- инструмент замера


def _tool():
    spec = importlib.util.spec_from_file_location("sfx_meta_tool", ROOT / "tools" / "sfx_meta.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def test_tool_classifies_by_role():
    tool = _tool()
    assert tool.classify("tension", {"file": "bed-terror.ogg", "role": "music", "loop": True})["how"] == "loop"
    assert tool.classify("freesound", {"file": "whoosh-1.ogg", "tags": ["вжух"]})["meets"] == "move-peak"
    assert tool.classify("freesound", {"file": "riser.ogg", "tags": ["райзер"]})["meets"] == "arrival"
    assert tool.classify("freesound", {"file": "whip.ogg", "tags": ["хлыст", "вжух"]})["how"] == "auto"
    assert tool.classify("freesound", {"file": "laugh-small.ogg", "tags": ["смех"]})["how"] == "onset"
    assert "shout" in tool.classify("freesound", {"file": "drama-boom.ogg", "tags": ["бум"]})["kinds"]


def test_tool_dump_is_valid_json(tmp_path):
    tool = _tool()
    data = {"version": 1, "packs": {"p": {"a.ogg": {"sync": {"at": 0.1}}, "b.ogg": {"sync": {"at": 0.2}}}}}
    text = tool.dump(data)
    assert json.loads(text) == data and text.count("\n") >= 6
