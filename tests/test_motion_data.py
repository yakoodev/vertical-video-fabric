"""Данные движения из разбора репозиториев (волна 2b): 12 замеренных кривых (motionmaxxing, Apache-2.0),
правила движения агенту (get_motion_rules), вход музыки с середины без щелчка и громкость звуков-эффектов в своей
полосе (motion-video-kit, MIT) — app/motion_easings.py, app/motion_rules.py, app/music_fit.py, app/sfx_gain.py."""

from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from app import motion_easings as me
from app import sfx_gain as sg

ROOT = Path(__file__).resolve().parents[1]

# Доля пути при 10/25/50/75 % времени — таблица motionmaxxing references/motion.md §2.
PUBLISHED = {
    "cruise": (10, 25, 50, 75), "glide": (16, 39, 69, 91), "softInOut": (4, 17, 50, 83),
    "softLand": (30, 59, 85, 95), "gentleIn": (1, 6, 24, 55), "snapSettle": (54, 84, 96, 98),
    "whip": (23, 52, 83, 97), "accelExit": (0, 3, 16, 47), "crashOut": (0, 0, 6, 32),
    "popOver": (10, 46, 96, 108), "crashIn": (91, 118, 110, 103), "bounceHard": (13, 62, 138, 139),
}


# ---------------------------------------------------------------- кривые


def test_measured_easings_match_published_shape_table():
    assert set(me.NAMES) == set(PUBLISHED) and len(me.NAMES) == 12
    for name, shape in PUBLISHED.items():
        got = [round(me.ease(name, t) * 100) for t in (0.1, 0.25, 0.5, 0.75)]
        assert all(abs(g - w) <= 1 for g, w in zip(got, shape)), (name, got, shape)
        assert me.ease(name, 0) == 0.0 and me.ease(name, 1) == 1.0
        assert me.ease(name, -3) == 0.0 and me.ease(name, 9) == 1.0


def test_overshoot_peaks_and_monotone_curves():
    assert me.peak("crashIn") == (0.27, pytest.approx(1.18, abs=0.005))
    t, v = me.peak("popOver")
    assert abs(t - 0.72) <= 0.01 and v == pytest.approx(1.08, abs=0.005)
    assert me.peak("bounceHard")[1] == pytest.approx(1.48, abs=0.01)
    for name in me.NAMES:
        if name in ("crashIn", "popOver", "bounceHard"):
            continue
        vals = [me.ease(name, k / 200) for k in range(201)]
        assert all(b >= a - 1e-12 for a, b in zip(vals, vals[1:])), name


def test_defaults_from_stats():
    assert me.default_move_sec(30) == pytest.approx(0.333, abs=1e-3)
    assert me.default_move_sec(60) == pytest.approx(0.333, abs=1e-3)  # 20 кадров при 60 к/с — то же время
    assert me.default_move_sec(25) == pytest.approx(0.32, abs=1e-3)   # 8 кадров при 25 к/с
    assert me.frames_sec("softLand", 30) == pytest.approx(0.4)
    assert me.FRAMES_AT_30["accelExit"] == 13 and me.DEFAULT_ENTER_EASE == "softLand"


def test_names_accepted_by_spec_normalizer_and_old_names_kept():
    from app import motion

    for name in (*me.NAMES, "inOutCubic", "outBack", "step"):
        assert name in motion.EASINGS
    layers = motion.normalize_layers([{"type": "text", "start": 0, "end": 2, "props": {"text": "Привет"},
                                       "keys": {"y": [{"t": 0, "v": 1.2, "ease": "softLand"}, {"t": 0.4, "v": 0.5}],
                                                "x": [{"t": 0, "v": 0.5, "ease": "inOutCubic"}, {"t": 1, "v": 0.6}]}}])
    assert layers[0]["keys"]["y"][0]["ease"] == "softLand"
    assert layers[0]["keys"]["x"][0]["ease"] == "inOutCubic"


def test_promo_lint_uses_measured_curve():
    from app.promo_lint import key_value

    pts = [{"t": 0, "v": 0.0, "ease": "softLand"}, {"t": 1, "v": 1.0}]
    assert key_value(pts, 0.25, 0.0) == pytest.approx(me.ease("softLand", 0.25), abs=1e-6)


def _node_values(module: Path, export: str) -> dict | None:
    node = shutil.which("node")
    if not node:
        return None
    code = (f"import({json.dumps(module.as_uri())}).then(m => console.log(JSON.stringify(Object.fromEntries("
            f"Object.keys(m.{export}).map(k => [k, [0.05, 0.1, 0.27, 0.5, 0.72, 0.9].map(m.{export}[k])])))))")
    proc = subprocess.run([node, "-e", code], capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        pytest.skip(f"node не прочитал TypeScript: {proc.stderr[-200:]}")
    return json.loads(proc.stdout)


@pytest.mark.parametrize("rel, export", [("frontend/src/motion/measuredEasings.ts", "MEASURED_EASINGS"),
                                         ("node/scene3d/src/timeline.ts", "MEASURED_EASE")])
def test_typescript_copies_compute_the_same_curves(rel, export):
    """Превью/рендер 2D и 3D-движок считают ту же кривую, что Python-зеркало (одни формулы в трёх местах)."""
    got = _node_values(ROOT / rel, export)
    if got is None:
        pytest.skip("нет node")
    assert set(got) == set(me.NAMES)
    for name, vals in got.items():
        want = [me.ease(name, t) for t in (0.05, 0.1, 0.27, 0.5, 0.72, 0.9)]
        assert vals == pytest.approx(want, abs=1e-9), name


# ---------------------------------------------------------------- правила агенту


def test_motion_rules_topics_and_size():
    from app.motion_rules import TOPICS, motion_rules, pointer_line

    full = motion_rules()
    assert full["topic"] == "all" and set(full["topics"]) == set(TOPICS)
    assert "motionmaxxing" in full["text"] and "motion-video-kit" in full["text"]  # авторство в ответе
    for name in TOPICS:
        text = motion_rules(name)["text"]
        assert 400 < len(text) < 4000, (name, len(text))
    assert "softLand" in motion_rules("easing")["text"] and "НЕ СДАВАТЬ" in motion_rules("never_ship")["text"]
    with pytest.raises(KeyError):
        motion_rules("нет-такой")
    assert len(pointer_line()) < 400


def test_reference_points_to_rules_tool_and_tool_is_registered():
    from app.agent_tools import ToolContext, run_tool
    from app.layer_tools_reference import _motion_reference_text

    text = _motion_reference_text()
    assert "get_motion_rules" in text and "softLand" in text
    out, ok = run_tool(ToolContext(store=None, clip_plan_id=None), "get_motion_rules", {"topic": "pacing"})
    assert ok, out
    assert "0.6" in out["text"] and out["topic"] == "pacing"


# ---------------------------------------------------------------- музыка: вход с середины трека


def test_cut_in_fade_only_for_new_fits_with_mid_track_start():
    from app import music_fit as F
    from app.render_music import _music_chain

    assert F.normalize_fit({"mode": "end", "cut_in": 0.04})["cut_in"] == 0.04
    assert "cut_in" not in F.normalize_fit({"mode": "end", "cut_in": 9})
    assert F.cut_in_sec({"music_fit": {"mode": "end", "cut_in": 0.04}, "music_start_sec": 31.2}) == 0.04
    assert F.cut_in_sec({"music_fit": {"mode": "end", "cut_in": 0.04}, "music_start_sec": 0}) == 0.0
    # Старый клип: подбора без cut_in — звук как был.
    assert F.cut_in_sec({"music_fit": {"mode": "end", "start": 31.2}, "music_start_sec": 31.2}) == 0.0
    base = {"volume": 0.3, "start_sec": 12.5, "duration_sec": 20}
    assert "afade=t=in" not in _music_chain(base)[2]
    assert "afade=t=in:st=0:d=0.04" in _music_chain({**base, "cut_in_sec": 0.04})[2]
    assert "afade=t=in" not in _music_chain({**base, "start_sec": 0, "cut_in_sec": 0.04})[2]
    # Свой фейд пресета длиннее — остаётся он.
    assert "afade=t=in:st=0:d=1.5" in _music_chain({**base, "fade_in_sec": 1.5, "cut_in_sec": 0.04})[2]


def _require_ffmpeg():
    if not shutil.which("ffmpeg"):
        pytest.skip("нет ffmpeg")


def test_backtime_sine_with_clear_ending_lands_on_clip_end(tmp_path):
    """Тон 440 Гц с ударом на 30 с и звоном: старт трека = удар − (длина ролика − хвост), удар — у конца ролика."""
    from app import music_fit as F

    _require_ffmpeg()
    path = tmp_path / "end.wav"
    expr = "if(lt(t,30),0.25*sin(2*PI*440*t),0.9*sin(2*PI*220*t)*exp(-3*(t-30)))"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc='{expr}':s=22050:d=33", str(path)],
                   check=True)
    fit = F.fit_for_track({"file_path": str(path)}, 15.0, 0.0)
    assert fit["ok"], fit
    ending = fit["ending"]
    assert ending["kind"] in ("hit", "fade") and 29.5 <= ending["anchor"] <= 31.5, ending
    assert fit["start_sec"] == pytest.approx(ending["anchor"] - fit["lands_at"], abs=0.02)
    assert 0.0 <= 15.0 - fit["lands_at"] <= 1.0, fit  # хвост удара — на последней секунде


# ---------------------------------------------------------------- звуки-эффекты в своей полосе

R = sg.RATE


def _tone(freq: float, sec: float, amp: float, decay: float = 0.0) -> np.ndarray:
    t = np.arange(int(sec * R)) / R
    return amp * np.sin(2 * np.pi * freq * t) * (np.exp(-decay * t) if decay else 1.0)


def _noise(sec: float, amp: float, seed: int = 1) -> np.ndarray:
    return amp * np.random.default_rng(seed).standard_normal(int(sec * R))


def test_band_of_and_bandpass_linearity():
    lo, hi = sg.band_of(_tone(1000, 0.3, 0.5), R)
    assert lo <= 1000 <= hi and hi >= 2 * lo
    a, b = _noise(0.3, 0.1, 1), _tone(3000, 0.3, 0.2)
    left = sg.bandpass(a + 0.7 * b, R, 500, 5000)
    right = sg.bandpass(a, R, 500, 5000) + 0.7 * sg.bandpass(b, R, 500, 5000)
    assert np.allclose(left, right, atol=1e-9)
    # Вне полосы почти ничего не проходит.
    assert sg.peak_db(sg.bandpass(_tone(200, 0.3, 0.5), R, 2000, 8000), R) < sg.peak_db(_tone(200, 0.3, 0.5), R) - 40


def test_solver_hits_target_lift_in_band():
    bed = _noise(0.5, 0.05)
    sfx = _tone(600, 0.3, 0.5, decay=8)
    got = sg.solve_gain(bed, sfx, R, target_db=3.5, cap_db=40, peak_cap_db=40)
    assert got["limited_by"] == "target"
    assert got["lift_db"] == pytest.approx(3.5, abs=0.05)
    # Подложка громче на 6 дБ — множитель вдвое больше (линейность): +6 дБ к gain_db.
    louder = sg.solve_gain(bed * 2, sfx, R, target_db=3.5, cap_db=40, peak_cap_db=40)
    assert louder["gain_db"] - got["gain_db"] == pytest.approx(6.02, abs=0.1)


def test_solver_caps_harsh_hf_and_full_peak():
    # Музыка плотная в полосе звука (400 Гц), а в 2–8 кГц почти пусто; у звука есть призвук 5 кГц (щелчок):
    # поднять его на +3.5 дБ в своей полосе можно только ценой +20 дБ в 2–8 кГц — держит предел.
    t = np.arange(int(0.5 * R)) / R
    bed = 0.3 * np.sin(2 * np.pi * 400 * t) + _noise(0.5, 0.005)
    t3 = t[: int(0.3 * R)]
    sfx = (0.3 * np.sin(2 * np.pi * 400 * t3) + 0.1 * np.sin(2 * np.pi * 5000 * t3)) * np.exp(-8 * t3)
    free = sg.solve_gain(bed, sfx, R, target_db=3.5, cap_db=40, peak_cap_db=40)
    assert free["limited_by"] == "target" and free["hf_lift_db"] > 10
    got = sg.solve_gain(bed, sfx, R, target_db=3.5, cap_db=4.0, peak_cap_db=40)
    assert got["limited_by"] == "hf" and got["hf_lift_db"] <= 4.0 + 0.05 and got["gain_db"] < free["gain_db"]
    boom = _tone(100, 0.3, 0.5)
    capped = sg.solve_gain(_noise(0.5, 0.05), boom, R, target_db=30, cap_db=40, peak_cap_db=3)
    assert capped["limited_by"] == "peak" and capped["peak_over_db"] <= 3.05
    silent = sg.solve_gain(np.zeros(int(0.5 * R)), boom, R)
    assert silent["limited_by"] == "silence" and silent["gain_db"] == 0.0


def test_plan_gains_keeps_repeats_consistent_and_softens_clusters():
    rng_bed = np.concatenate([_noise(2, 0.05, 2), _noise(2, 0.003, 3), _noise(2, 0.05, 4)])  # тихое место 2–4 с
    whoosh = _tone(800, 0.3, 0.3, decay=6)
    events = [{"id": "a1", "key": "whoosh", "start": 0.5, "samples": whoosh},
              {"id": "a2", "key": "whoosh", "start": 2.5, "samples": whoosh},   # в тишине музыки — «провалится»
              {"id": "a3", "key": "whoosh", "start": 4.5, "samples": whoosh},
              {"id": "b1", "key": "pop", "start": 4.55, "samples": _tone(1500, 0.2, 0.3, decay=20)}]
    rows = {r["id"]: r for r in sg.plan_gains(events, rng_bed, R)}
    assert "повтор" in rows["a2"].get("adjust", "")
    assert abs(rows["a2"]["gain_db"] - rows["a1"]["gain_db"]) <= 1.0
    assert "0.6" in rows["b1"].get("adjust", "")  # ближе 0.15 с к a3 — ×0.6
    assert all(r["gain_db"] * 2 == round(r["gain_db"] * 2) for r in rows.values())  # шаг 0.5 дБ


def test_harshness_and_soften_props():
    hiss = _noise(0.3, 0.3)
    assert sg.harshness(hiss, R)["harsh"] is True
    assert sg.harshness(_tone(300, 0.3, 0.3), R)["harsh"] is False
    props = sg.soften_props({"asset_id": 1}, 0.4)
    assert props["fx"] == sg.SOFTEN_CHAIN and props["fadeIn"] == 0.01 and props["fadeOut"] == pytest.approx(0.12)
    assert sg.soften_props({"fx": [{"fx": "eq"}], "fadeIn": 0.02, "fadeOut": 0.2}, 1.0) is None
    from app.audio_fx import PRESETS, normalize_chain

    assert normalize_chain(PRESETS["soft_sfx"]["chain"])  # пресет собирается цепочкой эффектов


def test_balance_sfx_tool_is_registered():
    from app.agent_tools import registry

    tools = registry()
    assert "balance_sfx" in tools and "get_motion_rules" in tools
    assert tools["auto_mix"].parameters["properties"]["sfx_mode"]["enum"] == ["voice", "band"]
    assert math.isfinite(sg.TARGET_DB)


from test_audio_mix import owl  # noqa: E402,F401 - холст: озвучка + музыка + вжух (та же сборка клипа)


def test_balance_sfx_on_canvas_clip_writes_layer_gain(owl):
    """balance_sfx подбирает вжуху поправку в своей полосе и пишет её в mix.layer_gains; soften — срезы и фейды;
    auto_mix(sfx_mode band) — сначала музыка, потом звуки над новой подложкой."""
    from app.agent_tools import ToolContext, run_tool

    store, plan_id = owl["store"], owl["plan_id"]
    ctx = ToolContext(store=store, clip_plan_id=plan_id)
    dry, ok = run_tool(ctx, "balance_sfx", {"dry_run": True})
    assert ok, dry
    assert not dry["applied"] and [r["id"] for r in dry["rows"]] == ["wh01"]
    row = dry["rows"][0]
    assert row["limited_by"] in ("target", "hf", "peak", "range") and "lift_db" in row
    assert not (store.get_clip_plan(plan_id)["render_settings"].get("mix") or {}).get("layer_gains")
    out, ok = run_tool(ctx, "balance_sfx", {"soften": "all"})
    assert ok, out
    rs = store.get_clip_plan(plan_id)["render_settings"]
    assert rs["mix"]["layer_gains"]["wh01"] == pytest.approx(row["gain_db"], abs=0.01)
    wh = next(l for l in rs["layers"] if l["id"] == "wh01")
    assert wh["props"]["fx"] and wh["props"]["fadeOut"] > 0
    band, ok = run_tool(ctx, "auto_mix", {"sfx_mode": "band"})
    assert ok, band
    assert "wh01" in (band.get("sfx_band") or {}) and any("полосе" in c for c in band["changes"])
