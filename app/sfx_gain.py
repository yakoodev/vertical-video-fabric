"""Громкость звуковых эффектов «в своей полосе» над подложкой (голос + исходник + музыка + звук видео).

Порт идеи ``solve-sfx-gains.py`` и ``soften-sfx.sh`` из motion-video-kit (echris6, MIT,
https://github.com/echris6/motion-video-kit, business-motion-film/scripts; авторство — docs/NOTICE-motion.md).
Переписано на numpy без scipy и встроено в сведение клипа (MCP ``balance_sfx``, ``auto_mix(sfx_mode: "band")``).

Почему не общая громкость: вжух или «тук» почти не двигают LUFS ролика, зато в 2–8 кГц может выстрелить на
12–17 дБ — звучит резко. Поэтому для каждого эффекта:

* его полоса — где лежат 20–80 % энергии спектра (``band_of``);
* цель — пик в этой полосе (окна 50 мс, первые 0.3 с звука) на ``target_db`` (+3.5) громче подложки в той же
  полосе («слышно, но не торчит»);
* пределы: подъём в ухо-чувствительных 2–8 кГц ≤ ``cap_db`` (+4) — относительно пола ``HF_FLOOR_DB``, иначе басовое
  вступление не пропустит ничего; пик всего звука ≤ ``peak_cap_db`` (+6) над пиком подложки;
* повторы одного файла — одинаково: если подбор «провалился» из-за тихого места музыки (на 6+ дБ тише медианы
  этого файла), ставится медиана; звуки ближе 0.15 с друг к другу — ×0.6 (не складываются в один удар).

Смягчение (``SOFTEN_CHAIN``): срез низа 150 Гц, верха 6.5 кГц и фейды без щелчка (10 мс вход, 150 мс выход) — для
шипящих/щёлкающих записей (> 40 % энергии выше 6 кГц или пик-фактор > 18 дБ).

Числа — дБ; «LU» сведения клипа — те же дБ поправки слоя (``render_settings.mix.layer_gains``).
"""

from __future__ import annotations

import math
import subprocess
from pathlib import Path
from typing import Any, Iterable

import numpy as np

RATE = 24000                 # Найквист 12 кГц — 2–8 кГц и полосы эффектов помещаются; вдвое быстрее 48 кГц
WINDOW_SEC = 0.3             # окно замера от начала звука
PEAK_WIN_SEC = 0.05          # пик — по окнам 50 мс, шаг 25 мс
BODY_WIN_SEC = 0.15          # «тело» — 150 мс (короткий тук по 50 мс завышается)
TARGET_DB = 3.5              # подъём в своей полосе над подложкой
CAP_DB = 4.0                 # подъём 2–8 кГц не больше
PEAK_CAP_DB = 6.0            # пик всего звука над пиком подложки не больше
HF_BAND = (2000.0, 8000.0)
HF_FLOOR_DB = -60.0          # пол для 2–8 кГц: под басовым вступлением там почти ноль
SILENT_DB = -90.0
GAIN_DB_RANGE = (-30.0, 12.0)  # как LAYER_DB_RANGE сведения
CLUSTER_SEC = 0.15
CLUSTER_FACTOR = 0.6
CONSISTENCY_DB = 6.0
HISS_SHARE = 0.4             # доля энергии выше 6 кГц — «шипит/щёлкает»
BOOM_SHARE = 0.5             # доля ниже 150 Гц — «бубнит»
CREST_DB = 18.0              # пик-фактор (пик / RMS) — резкая атака
SOFTEN_CHAIN = [{"fx": "highpass", "f": 150.0}, {"fx": "lowpass", "f": 6500.0}]
SOFTEN_FADE_IN = 0.01
SOFTEN_FADE_OUT = 0.15
MAX_EVENTS = 80


# --------------------------------------------------------------------------- #
# Сигнал
# --------------------------------------------------------------------------- #


def decode_mono(path: str | Path, rate: int = RATE) -> np.ndarray:
    """Файл → моно float32 ``rate`` Гц (ffmpeg)."""
    proc = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"],
                          capture_output=True, stdin=subprocess.DEVNULL, timeout=300)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or b"ffmpeg failed").decode("utf-8", "replace")[-300:])
    return np.frombuffer(proc.stdout, np.float32).astype(np.float64)


def db(power: float) -> float:
    return 10.0 * math.log10(power + 1e-12)


def band_of(samples: np.ndarray, rate: int = RATE) -> tuple[float, float]:
    """Полоса эффекта: частоты, между которыми 20 % … 80 % энергии спектра (низ ≥ 40 Гц, ширина ≥ октавы)."""
    x = np.asarray(samples, np.float64)
    if x.size < 16 or not np.any(x):
        return 200.0, 4000.0
    spec = np.abs(np.fft.rfft(x * np.hanning(x.size))) ** 2
    freqs = np.fft.rfftfreq(x.size, 1.0 / rate)
    cum = np.cumsum(spec) / max(float(spec.sum()), 1e-20)
    lo = max(float(freqs[min(np.searchsorted(cum, 0.2), freqs.size - 1)]), 40.0)
    hi = float(freqs[min(np.searchsorted(cum, 0.8), freqs.size - 1)])
    hi = min(max(hi, lo * 2.0), rate / 2.0 - 200.0)
    return round(lo, 1), round(hi, 1)


def bandpass(x: np.ndarray, rate: int, lo: float, hi: float) -> np.ndarray:
    """Полосовой фильтр без фазы (FFT-маска с косинусными скатами в 1/6 октавы) — линейный: bp(a+b) = bp(a)+bp(b)."""
    x = np.asarray(x, np.float64)
    if x.size == 0:
        return x
    n = int(2 ** math.ceil(math.log2(max(16, x.size))))
    spec = np.fft.rfft(x, n)
    f = np.fft.rfftfreq(n, 1.0 / rate)
    edge = 2 ** (1 / 6)
    mask = np.zeros_like(f)
    mask[(f >= lo) & (f <= hi)] = 1.0
    low = (f >= lo / edge) & (f < lo)
    mask[low] = 0.5 - 0.5 * np.cos(np.pi * np.log(f[low] / (lo / edge)) / np.log(edge))
    high = (f > hi) & (f <= hi * edge)
    mask[high] = 0.5 + 0.5 * np.cos(np.pi * np.log(f[high] / hi) / np.log(edge))
    return np.fft.irfft(spec * mask, n)[: x.size]


def peak_db(y: np.ndarray, rate: int = RATE, win: float = PEAK_WIN_SEC) -> float:
    """Самое громкое окно ``win`` (шаг — половина окна), дБ RMS-мощности."""
    y = np.asarray(y, np.float64)
    h = max(1, int(win * rate))
    if y.size <= h:
        return db(float(np.mean(y ** 2))) if y.size else SILENT_DB
    step = max(1, h // 2)
    sq = np.concatenate([[0.0], np.cumsum(y ** 2)])
    starts = np.arange(0, y.size - h + 1, step)
    power = (sq[starts + h] - sq[starts]) / h
    return db(float(power.max()))


def harshness(samples: np.ndarray, rate: int = RATE) -> dict:
    """Чем звук резкий: доли энергии выше 6 кГц и ниже 150 Гц, пик-фактор (дБ)."""
    x = np.asarray(samples, np.float64)
    if x.size < 16 or not np.any(x):
        return {"hf_share": 0.0, "low_share": 0.0, "crest_db": 0.0, "harsh": False, "boomy": False}
    spec = np.abs(np.fft.rfft(x)) ** 2
    f = np.fft.rfftfreq(x.size, 1.0 / rate)
    total = max(float(spec.sum()), 1e-20)
    hf = float(spec[f >= 6000].sum()) / total
    low = float(spec[f < 150].sum()) / total
    rms = math.sqrt(float(np.mean(x ** 2)))
    crest = 20 * math.log10(float(np.abs(x).max()) / max(rms, 1e-12))
    return {"hf_share": round(hf, 3), "low_share": round(low, 3), "crest_db": round(crest, 1),
            "harsh": hf > HISS_SHARE or crest > CREST_DB, "boomy": low > BOOM_SHARE}


# --------------------------------------------------------------------------- #
# Подбор громкости одного звука
# --------------------------------------------------------------------------- #


def _fit(x: np.ndarray, n: int) -> np.ndarray:
    out = np.zeros(n)
    out[: min(n, x.size)] = x[:n]
    return out


def _largest_gain(fn, limit: float, lo: float = 1e-3, hi: float = 16.0) -> float:
    """Наибольший множитель g в [lo, hi], при котором fn(g) ≤ limit (fn растёт с g); бисекция по логарифму."""
    if fn(hi) <= limit:
        return hi
    if fn(lo) > limit:
        return lo
    a, b = math.log(lo), math.log(hi)
    for _ in range(40):
        m = (a + b) / 2
        if fn(math.exp(m)) <= limit:
            a = m
        else:
            b = m
    return math.exp(a)


def solve_gain(bed: np.ndarray, sfx: np.ndarray, rate: int = RATE, *, target_db: float = TARGET_DB,
               cap_db: float = CAP_DB, peak_cap_db: float = PEAK_CAP_DB) -> dict:
    """Множитель громкости эффекта ``sfx`` (как прозвучит сейчас), чтобы в своей полосе он поднялся над подложкой
    ``bed`` (тот же отрезок времени, с начала звука) на ``target_db``; пределы — 2–8 кГц и общий пик.

    → {gain, gain_db, band, lift_db, hf_lift_db, peak_over_db, body_lift_db, limited_by}. ``limited_by``:
    target (цель), hf (2–8 кГц), peak (общий пик), silence (под звуком тишина — громкость не трогаю), range."""
    n = max(int(WINDOW_SEC * rate), 1)
    bed_w, sfx_w = _fit(np.asarray(bed, np.float64), n), _fit(np.asarray(sfx, np.float64), n)
    lo, hi = band_of(np.asarray(sfx, np.float64)[: max(n, int(0.5 * rate))], rate)
    out: dict[str, Any] = {"band": [lo, hi]}
    if not np.any(sfx_w):
        return {**out, "gain": 1.0, "gain_db": 0.0, "limited_by": "silent_sfx"}
    bb, sb = bandpass(bed_w, rate, lo, hi), bandpass(sfx_w, rate, lo, hi)
    bh, sh = bandpass(bed_w, rate, *HF_BAND), bandpass(sfx_w, rate, *HF_BAND)
    b0 = peak_db(bb, rate)
    if b0 <= SILENT_DB + 20:
        return {**out, "gain": 1.0, "gain_db": 0.0, "limited_by": "silence"}
    h0 = max(peak_db(bh, rate), HF_FLOOR_DB)
    p0 = peak_db(bed_w, rate)

    def lift(g: float) -> float:
        return peak_db(bb + g * sb, rate) - b0

    def hf(g: float) -> float:
        return peak_db(bh + g * sh, rate) - h0

    def pk(g: float) -> float:
        return peak_db(bed_w + g * sfx_w, rate) - p0

    candidates = {"target": _largest_gain(lift, target_db), "hf": _largest_gain(hf, cap_db),
                  "peak": _largest_gain(pk, peak_cap_db)}
    why = min(candidates, key=lambda k: candidates[k])
    g = candidates[why]
    g_db = 20 * math.log10(g)
    lo_db, hi_db = GAIN_DB_RANGE
    if not lo_db <= g_db <= hi_db:
        g_db = min(hi_db, max(lo_db, g_db))
        g, why = 10 ** (g_db / 20), "range"
    body_b = peak_db(bb, rate, BODY_WIN_SEC)
    return {**out, "gain": round(g, 4), "gain_db": round(g_db, 2), "lift_db": round(lift(g), 2),
            "hf_lift_db": round(hf(g), 2), "peak_over_db": round(pk(g), 2),
            "body_lift_db": round(peak_db(bb + g * sb, rate, BODY_WIN_SEC) - body_b, 2), "limited_by": why}


# --------------------------------------------------------------------------- #
# Все звуки клипа
# --------------------------------------------------------------------------- #


def plan_gains(events: Iterable[dict], bed: np.ndarray, rate: int = RATE, *, target_db: float = TARGET_DB,
               cap_db: float = CAP_DB, peak_cap_db: float = PEAK_CAP_DB) -> list[dict]:
    """``events`` — [{id, key (файл: повторы одного звука), start (с), samples (как звучит сейчас)}] →
    [{id, start, gain_db, …замер, adjust?}]: подбор каждого + повторы одинаково + скопления тише."""
    rows: list[dict] = []
    for ev in list(events)[:MAX_EVENTS]:
        i0 = max(0, int(round(float(ev["start"]) * rate)))
        n = max(np.asarray(ev["samples"]).size, int(WINDOW_SEC * rate))
        seg = np.asarray(bed, np.float64)[i0:i0 + n]
        got = solve_gain(seg, ev["samples"], rate, target_db=target_db, cap_db=cap_db, peak_cap_db=peak_cap_db)
        rows.append({"id": ev["id"], "key": ev.get("key") or ev["id"], "start": round(float(ev["start"]), 3),
                     **got, "harsh": harshness(np.asarray(ev["samples"]), rate)})
    by_key: dict[str, list[dict]] = {}
    for r in rows:
        if r["limited_by"] not in ("silence", "silent_sfx"):
            by_key.setdefault(r["key"], []).append(r)
    for group in by_key.values():
        if len(group) < 2:
            continue
        med = float(np.median([r["gain_db"] for r in group]))
        for r in group:
            if r["limited_by"] in ("target", "range") and r["gain_db"] < med - CONSISTENCY_DB:
                r["adjust"] = f"повтор того же звука: {r['gain_db']:+.1f} → {med:+.1f} дБ (как остальные)"
                r["gain_db"] = round(med, 2)
    rows.sort(key=lambda r: r["start"])
    cut = 20 * math.log10(CLUSTER_FACTOR)
    for prev, r in zip(rows, rows[1:]):
        if r["start"] - prev["start"] < CLUSTER_SEC and r["limited_by"] not in ("silence", "silent_sfx"):
            r["gain_db"] = round(r["gain_db"] + cut, 2)
            r["adjust"] = ((r.get("adjust") + "; ") if r.get("adjust") else "") + \
                f"ближе {CLUSTER_SEC:g} с к соседнему — ×{CLUSTER_FACTOR:g} ({cut:+.1f} дБ)"
    for r in rows:
        r["gain_db"] = round(min(GAIN_DB_RANGE[1], max(GAIN_DB_RANGE[0], r["gain_db"])) * 2) / 2
    return rows


def soften_props(props: dict, length: float) -> dict | None:
    """Смягчение слоя-эффекта: цепочка срезов (если своей нет) и фейды без щелчка. None — менять нечего."""
    out = dict(props)
    changed = False
    if not out.get("fx"):
        out["fx"] = [dict(e) for e in SOFTEN_CHAIN]
        changed = True
    fin = float(out.get("fadeIn") or 0)
    if fin < SOFTEN_FADE_IN:
        out["fadeIn"] = SOFTEN_FADE_IN
        changed = True
    fout = min(SOFTEN_FADE_OUT, max(0.0, length * 0.3))
    if float(out.get("fadeOut") or 0) < fout - 1e-6:
        out["fadeOut"] = round(fout, 3)
        changed = True
    return out if changed else None


def describe(rows: list[dict], target_db: float, cap_db: float) -> list[str]:
    why = {"target": "цель", "hf": "упёрся в 2–8 кГц", "peak": "упёрся в общий пик", "silence": "под ним тишина",
           "silent_sfx": "звук немой", "range": "предел поправки"}
    out = [f"звуки в своей полосе на +{target_db:g} дБ над подложкой (голос, музыка, исходник), 2–8 кГц ≤ +{cap_db:g} дБ"]
    for r in rows[:30]:
        line = (f"{r['id']} @{r['start']:g} с: {r['gain_db']:+.1f} дБ, полоса {r['band'][0]:.0f}–{r['band'][1]:.0f} Гц"
                + (f", подъём {r['lift_db']:+.1f} / 2–8 кГц {r['hf_lift_db']:+.1f}" if "lift_db" in r else "")
                + f" — {why.get(r['limited_by'], r['limited_by'])}")
        if r.get("adjust"):
            line += f" ({r['adjust']})"
        if r["harsh"]["harsh"]:
            line += " · резкий"
        out.append(line)
    return out


# --------------------------------------------------------------------------- #
# Клип: модель сведения → поправки layer_gains
# --------------------------------------------------------------------------- #


def balance_clip(store: Any, plan_id: int, *, target_db: float = TARGET_DB, cap_db: float = CAP_DB,
                 peak_cap_db: float = PEAK_CAP_DB, soften: str = "off", apply: bool = True,
                 save: Any = None) -> dict:
    """Подбор громкости звуков-эффектов клипа в своей полосе над подложкой. ``soften``: off | auto (резким) | all.
    Пишет ``render_settings.mix.layer_gains`` (поправки звуков-эффектов; остальные поправки остаются)."""
    import shutil
    from datetime import datetime, timezone
    from uuid import uuid4

    from app.audio_mix_model import _items_stem, build_model, layer_role, mix_wavs, normalize_mix
    from app.settings import settings

    plan = store.get_clip_plan(int(plan_id))
    raw_rs = plan.get("render_settings") or {}
    layers = list(raw_rs.get("layers") or [])
    sfx_ids = {str(l.get("id")) for l in layers
               if isinstance(l, dict) and l.get("type") == "audio" and layer_role(l) == "sfx"}
    current = normalize_mix(raw_rs.get("mix"))
    neutral = dict(current)
    neutral["layer_gains"] = {k: v for k, v in (current.get("layer_gains") or {}).items() if k not in sfx_ids}
    work = Path(settings.tmp_dir) / f"sfxgain-{uuid4().hex[:12]}"
    try:
        model = build_model(store, plan_id, work, {"mix": neutral})
        items = [it for it in model["items"] if it["role"] == "sfx" and it.get("layer_id")]
        if not items:
            return {"ok": True, "clip_id": int(plan_id), "applied": False, "rows": [],
                    "note": "в клипе нет звуков-эффектов (audio-слоёв с ролью sfx)"}
        bed_parts = [p for k, p in model["stems"].items() if k in ("voice", "source", "music", "video")]
        bed_path = mix_wavs(bed_parts, work / "bed.wav", model["duration"])
        bed = decode_mono(bed_path)
        events = []
        for n, item in enumerate(items[:MAX_EVENTS]):
            stem = _items_stem([item], model["duration"], work / f"sfx{n}.wav")
            full = decode_mono(stem)
            a = int(round(float(item["start"]) * RATE))
            b = int(round(float(item["end"]) * RATE))
            events.append({"id": item["layer_id"], "key": f"{item['path']}|{round(float(item['offset']), 2)}",
                           "start": float(item["start"]), "samples": full[a:max(b, a + int(WINDOW_SEC * RATE))]})
    finally:
        shutil.rmtree(work, ignore_errors=True)
    rows = plan_gains(events, bed, RATE, target_db=target_db, cap_db=cap_db, peak_cap_db=peak_cap_db)
    gains = dict(neutral.get("layer_gains") or {})
    for r in rows:
        if r["limited_by"] in ("silence", "silent_sfx"):
            old = (current.get("layer_gains") or {}).get(r["id"])
            if old is not None:
                gains[r["id"]] = old  # под звуком тишина — прежняя поправка остаётся
            continue
        if abs(r["gain_db"]) >= 0.5:
            gains[r["id"]] = r["gain_db"]
    new_mix = dict(current)
    new_mix["layer_gains"] = gains
    if isinstance(current.get("auto"), dict):
        new_mix["auto"] = {**current["auto"], "sfx_band_db": float(target_db),
                           "sfx_band_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    new_mix = normalize_mix(new_mix)
    softened: list[str] = []
    new_layers = layers
    if soften in ("auto", "all"):
        harsh = {r["id"] for r in rows if soften == "all" or r["harsh"]["harsh"]}
        new_layers = []
        for layer in layers:
            if isinstance(layer, dict) and str(layer.get("id")) in harsh:
                length = float(layer.get("end") or 0) - float(layer.get("start") or 0)
                props = soften_props(layer.get("props") or {}, length)
                if props is not None:
                    layer = {**layer, "props": props}
                    softened.append(str(layer["id"]))
            new_layers.append(layer)
    out = {"ok": True, "clip_id": int(plan_id), "applied": bool(apply), "rows": rows,
           "layer_gains": {r["id"]: gains.get(r["id"]) for r in rows},
           "changes": describe(rows, target_db, cap_db)
           + ([f"смягчены (срез 150 Гц / 6.5 кГц, фейды): {', '.join(softened)}"] if softened else [])}
    if apply:
        fresh = {**raw_rs, "mix": new_mix, **({"layers": new_layers} if softened else {})}
        if save is not None:
            save(fresh)
        else:
            store.set_clip_plan_render_settings(int(plan_id), fresh)
        out["note"] = "поправки записаны в render_settings.mix.layer_gains — перерендерь и проверь audio_mix_report"
    else:
        out["note"] = "dry run: ничего не записано"
    return out
