"""Паспорт звука из паков: точка синхронизации, форма, уровень под голосом, когда ставить.

Идея схемы — SFX Kit из ``kasfulk/effectcraft-motion-skills`` (``assets/sfx-kit/sounds.schema.json``, MIT; см.
docs/NOTICE-motion.md). Сами звуки SFX Kit НЕ берём: они синтезированы кодом, а у нас только настоящие записи
(паки freesound, tension, kenney — tools/fetch_sfx.py, tools/fetch_packs.py). Берём только форму данных:

* ``sync.at`` — секунда от начала файла до того места звука, которое должно совпасть с событием. Правило одно на
  все звуки: звук ставится на ``событие − sync.at``. У «бума» это атака в самом начале, у вжуха — пик пролёта в
  середине, у райзера — вершина в конце. Раньше app/sfx_rules.py сдвигал все звуки одинаково (50 мс), и часть
  ударов проходила мимо склейки.
* ``sync.meets`` — что за момент: ``instant`` (удар, щелчок — атака), ``action-start`` (реакция зала: начинается
  на событии и нарастает сама), ``move-peak`` (вжух — пик пролёта), ``arrival`` (райзер, брам, удар в конце
  нарастания — вершина), ``loop`` (фон-петля — синхронизировать нечего, ``at`` = 0).
* ``sync.how`` — как найдено: ``onset`` (пик спектрального потока в первых ``ONSET_WINDOW_SEC``), ``peak`` (самое
  громкое место огибающей; ``auto`` выбирает его сам у звуков-нарастаний), ``loop``.
* ``timing`` — форма звука: ``audible_start``/``audible_end`` (−40 дБ от пика), ``onset``/``body_end`` (−20 дБ),
  ``peak``.
* ``level`` — ``peak_db`` (пик сэмпла, dBFS) и ``loud_db`` (самые громкие 150 мс по RMS, dBFS).
* ``level_under_voice`` — на сколько дБ звук опустить там, где его тело (onset…body_end) идёт под речью, чтобы
  голос остался чистым (≤ 0). Оценка: доля энергии в полосе речи (300–3400 Гц) и громкость записи.
* ``use_for`` / ``avoid_for`` / ``tags`` — когда ставить и когда нет: виды событий app/sfx_rules.py
  (``transition``, ``shout``, ``ding``, ``awkward``, ``build``…) плюс русские подсказки из тегов пака.

Данные — ``app/sfx_meta.json``: его пишет ``tools/sfx_meta.py`` по настоящим файлам паков (замер, не руками) и он
лежит в репозитории. Паков в репозитории нет (их качает сборка образа), поэтому паспорт — отдельным файлом рядом с
кодом, а не в ``packs.json``. Здесь же — сам замер (``analyze``), чтобы его можно было проверить тестом.
"""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path
from typing import Any

import numpy as np

META_PATH = Path(__file__).with_name("sfx_meta.json")
SCHEMA_VERSION = 1
RATE = 22050
ONSET_WINDOW_SEC = 0.5      # атаку ищем в начале файла: паки обрезаны по тишине в начале
FLUX_FRAME = 512            # ~23 мс при 22 050 Гц
FLUX_HOP = 128              # ~5.8 мс — точность точки синхронизации
ENV_WIN_SEC = 0.010         # огибающая для формы звука
ENV_HOP_SEC = 0.005
PEAK_SMOOTH_SEC = 0.050     # пик — по сглаженной огибающей, а не по одному отсчёту
LOUD_WIN_SEC = 0.150        # «громкость» звука — самые громкие 150 мс (как level.lufs в SFX Kit)
AUDIBLE_DB = 40.0
BODY_DB = 20.0
VOICE_BAND = (300.0, 3400.0)
SILENT_DB = -80.0
# level_under_voice: базовое приглушение + за долю энергии в полосе речи + за громкость выше опоры.
UNDER_VOICE_BASE_DB = 3.0
UNDER_VOICE_BAND_DB = 9.0
UNDER_VOICE_REF_LOUD_DB = -14.0
UNDER_VOICE_RANGE_DB = (-18.0, 0.0)
MEETS = ("instant", "action-start", "move-peak", "arrival", "loop")
HOW = ("auto", "onset", "peak", "loop")
# auto: звук-«нарастание» (пик позже атаки на SWELL_MIN_SEC и громче её на SWELL_MIN_DB) — синхронизация по пику
# (удар в конце нарастания, брам, райзер), иначе по атаке.
SWELL_MIN_SEC = 0.25
SWELL_MIN_DB = 12.0
SWELL_ATTACK_SEC = 0.1


# --------------------------------------------------------------------------- #
# Замер
# --------------------------------------------------------------------------- #


def decode(path: str | Path, rate: int = RATE) -> np.ndarray:
    """Файл → моно float64 ``rate`` Гц (ffmpeg, как app/sfx_gain.decode_mono)."""
    proc = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"],
                          capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or b"ffmpeg failed").decode("utf-8", "replace")[-300:])
    return np.frombuffer(proc.stdout, np.float32).astype(np.float64)


def _db(value: float) -> float:
    return 20.0 * math.log10(max(float(value), 1e-12))


def spectral_flux(x: np.ndarray, rate: int = RATE, frame: int = FLUX_FRAME, hop: int = FLUX_HOP) -> tuple[np.ndarray, np.ndarray]:
    """(времена центров кадров, поток): сумма положительных приростов логарифма спектра от кадра к кадру.
    Кадры центрированы (слева — тишина в полкадра), поэтому звук, начатый с первого отсчёта, даёт пик у нуля."""
    x = np.asarray(x, dtype=np.float64)
    padded = np.concatenate([np.zeros(frame // 2), x, np.zeros(frame)])
    n = max(1, (len(padded) - frame) // hop + 1)
    window = np.hanning(frame)
    idx = np.arange(frame)[None, :] + hop * np.arange(n)[:, None]
    mags = np.abs(np.fft.rfft(padded[idx] * window, axis=1))
    logmag = np.log1p(100.0 * mags)
    prev = np.vstack([np.zeros((1, logmag.shape[1])), logmag[:-1]])
    flux = np.maximum(logmag - prev, 0.0).sum(axis=1)
    times = np.arange(n) * hop / float(rate)
    return times, flux


def envelope(x: np.ndarray, rate: int = RATE, win: float = ENV_WIN_SEC, hop: float = ENV_HOP_SEC) -> tuple[np.ndarray, np.ndarray]:
    """(времена центров окон, RMS) — огибающая для формы звука."""
    x = np.asarray(x, dtype=np.float64)
    w = max(1, int(round(win * rate)))
    h = max(1, int(round(hop * rate)))
    if len(x) < w:
        x = np.concatenate([x, np.zeros(w - len(x))])
    csum = np.concatenate([[0.0], np.cumsum(x * x)])
    starts = np.arange(0, len(x) - w + 1, h)
    rms = np.sqrt(np.maximum((csum[starts + w] - csum[starts]) / w, 0.0))
    return (starts + w / 2.0) / rate, rms


def onset_time(x: np.ndarray, rate: int = RATE, window: float = ONSET_WINDOW_SEC) -> float:
    """Атака: пик спектрального потока в первых ``window`` секундах, уточнённый по огибающей (первое место в
    кадре потока, где огибающая 2 мс поднялась до половины своего местного максимума)."""
    head = np.asarray(x[:int((window + 0.1) * rate) + FLUX_FRAME], dtype=np.float64)  # дальше окна поток не нужен
    times, flux = spectral_flux(head, rate)
    mask = times <= window + 1e-9
    if not mask.any() or float(flux[mask].max()) <= 0.0:
        return 0.0
    i = int(np.argmax(np.where(mask, flux, -1.0)))
    t = float(times[i])
    # Уточнение: в пределах кадра потока ищем, где огибающая реально пошла вверх.
    half = FLUX_FRAME / 2.0 / rate
    lo = max(0, int((t - half) * rate))
    hi = min(len(x), int((t + half + 0.05) * rate))
    if hi - lo < 8:
        return round(max(0.0, t), 3)
    seg_t, seg_env = envelope(x[lo:hi], rate, win=0.002, hop=0.001)
    if not len(seg_env) or float(seg_env.max()) <= 0.0:
        return round(max(0.0, t), 3)
    above = np.nonzero(seg_env >= 0.5 * float(seg_env.max()))[0]
    refined = lo / rate + float(seg_t[above[0]]) - 0.001 if len(above) else t
    return round(max(0.0, min(refined, len(x) / rate)), 3)


def shape(x: np.ndarray, rate: int = RATE) -> dict:
    """Форма звука (секунды от начала файла) и уровни."""
    duration = len(x) / float(rate)
    times, env = envelope(x, rate)
    if not len(env) or float(env.max()) <= 0.0:
        return {"duration": round(duration, 3), "silent": True,
                "timing": {k: 0.0 for k in ("audible_start", "onset", "peak", "body_end", "audible_end")},
                "level": {"peak_db": SILENT_DB, "loud_db": SILENT_DB}}
    k = max(1, int(round(PEAK_SMOOTH_SEC / ENV_HOP_SEC)))
    smooth = np.convolve(env, np.ones(k) / k, mode="same")
    peak_i = int(np.argmax(smooth))
    top = float(env.max())
    audible = np.nonzero(env >= top * 10 ** (-AUDIBLE_DB / 20))[0]
    body = np.nonzero(env >= top * 10 ** (-BODY_DB / 20))[0]
    loud_t, loud = envelope(x, rate, win=LOUD_WIN_SEC, hop=ENV_HOP_SEC)
    return {
        "duration": round(duration, 3),
        "timing": {
            "audible_start": round(float(times[audible[0]]), 3),
            "onset": round(float(times[body[0]]), 3),
            "peak": round(float(times[peak_i]), 3),
            "body_end": round(float(times[body[-1]]), 3),
            "audible_end": round(float(times[audible[-1]]), 3),
        },
        "level": {"peak_db": round(_db(float(np.abs(x).max())), 1),
                  "loud_db": round(_db(float(loud.max()) if len(loud) else top), 1)},
    }


def voice_band_share(x: np.ndarray, rate: int = RATE, start: float = 0.0, end: float | None = None,
                     chunk: int = 4096, max_chunks: int = 64) -> float:
    """Доля мощности спектра в полосе речи (300–3400 Гц) на отрезке [start, end]. Спектр — средний по кускам
    ``chunk`` отсчётов (не больше ``max_chunks`` равномерно): длинная петля фона не съедает память."""
    a = max(0, int(start * rate))
    b = len(x) if end is None else max(a + 1, min(len(x), int(end * rate)))
    seg = np.asarray(x[a:b], dtype=np.float64)
    if len(seg) < 64:
        return 0.0
    n = min(chunk, len(seg))
    starts = np.linspace(0, len(seg) - n, num=min(max_chunks, max(1, len(seg) // n)), dtype=int)
    window = np.hanning(n)
    power = np.zeros(n // 2 + 1)
    for i in starts:
        power += np.abs(np.fft.rfft(seg[i:i + n] * window)) ** 2
    freqs = np.fft.rfftfreq(n, 1.0 / rate)
    total = float(power.sum())
    if total <= 0.0:
        return 0.0
    band = (freqs >= VOICE_BAND[0]) & (freqs <= VOICE_BAND[1])
    return float(power[band].sum()) / total


def under_voice_db(share: float, loud_db: float) -> float:
    """На сколько дБ опустить звук под речью: тем сильнее, чем больше его энергии в полосе голоса и чем он громче
    опоры (−14 dBFS за 150 мс). Шаг 0.5 дБ, пределы −18…0."""
    duck = UNDER_VOICE_BASE_DB + UNDER_VOICE_BAND_DB * max(0.0, min(1.0, share))
    duck += max(0.0, float(loud_db) - UNDER_VOICE_REF_LOUD_DB)
    lo, hi = UNDER_VOICE_RANGE_DB
    return float(max(lo, min(hi, -round(duck * 2) / 2)))


def _level_db(x: np.ndarray, rate: int, start: float, length: float) -> float:
    a = max(0, int(start * rate))
    seg = x[a:a + max(1, int(length * rate))]
    return _db(float(np.sqrt(np.mean(seg * seg)))) if len(seg) else SILENT_DB


def analyze(x: np.ndarray, rate: int = RATE, how: str = "auto") -> dict:
    """Паспорт по сигналу: форма, уровни, точка синхронизации по способу ``how`` (auto | onset | peak | loop).
    ``auto`` — по атаке, а у нарастания (пик позже атаки на ≥ 0.25 с и громче её на ≥ 12 дБ) — по пику.
    В ответе ``how`` — способ, которым точка взята на самом деле."""
    if how not in HOW:
        raise ValueError(f"how: одно из {', '.join(HOW)}")
    x = np.asarray(x, dtype=np.float64)
    out = shape(x, rate)
    timing = out["timing"]
    used = how
    if how == "loop" or out.get("silent"):
        at, used = 0.0, ("loop" if how == "loop" else "onset")
    elif how == "peak":
        at = timing["peak"]
    else:
        at = onset_time(x, rate)
        if at > timing["peak"] + 0.05:  # атака позже пика — поток поймал хвост, верим огибающей
            at = timing["onset"]
        used = "onset"
        if how == "auto" and timing["peak"] - at >= SWELL_MIN_SEC:
            rise = _level_db(x, rate, timing["peak"] - PEAK_SMOOTH_SEC / 2, PEAK_SMOOTH_SEC)                 - _level_db(x, rate, at, SWELL_ATTACK_SEC)
            if rise >= SWELL_MIN_DB:
                at, used = timing["peak"], "peak"
    out["sync_at"] = round(float(at), 3)
    out["how"] = used
    share = voice_band_share(x, rate, timing["onset"], max(timing["body_end"], timing["onset"] + 0.05))
    out["voice_share"] = round(share, 3)
    out["level_under_voice"] = under_voice_db(share, out["level"]["loud_db"])
    return out


# --------------------------------------------------------------------------- #
# Чтение паспорта
# --------------------------------------------------------------------------- #

_cache: dict[str, Any] = {"stamp": None, "data": None}


def load(path: Path | None = None) -> dict:
    """Весь паспорт ``{version, packs: {pack: {file: запись}}}``; нет файла — пустой."""
    p = Path(path) if path is not None else META_PATH
    try:
        st = p.stat()
    except OSError:
        return {"version": SCHEMA_VERSION, "packs": {}}
    stamp = (str(p), st.st_mtime_ns, st.st_size)
    if _cache["stamp"] == stamp:
        return _cache["data"]
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {"version": SCHEMA_VERSION, "packs": {}}
    if not isinstance(data.get("packs"), dict):
        data["packs"] = {}
    _cache.update(stamp=stamp, data=data)
    return data


def _split_ref(ref: str) -> tuple[str, str] | None:
    ref = str(ref or "").strip()
    if not ref.startswith("sfx:") or "/" not in ref:
        return None
    pack, _, file = ref[4:].partition("/")
    return (pack, file) if pack and file else None


def lookup(ref: str, meta: dict | None = None) -> dict | None:
    """Запись паспорта по ссылке ``sfx:<pack>/<file>``. Старые ссылки (убранные звуки и синтетические паки) ведут на
    ту запись, что реально играет (app/motion_assets.LEGACY_SFX / FREESOUND_ALIASES)."""
    parsed = _split_ref(ref)
    if not parsed:
        return None
    pack, file = parsed
    packs = (meta or load())["packs"]
    item = (packs.get(pack) or {}).get(file)
    if item is not None:
        return item
    from app.motion_assets import FREESOUND_ALIASES, LEGACY_SFX

    if pack in LEGACY_SFX:
        pack, file = "freesound", LEGACY_SFX[pack].get(file, LEGACY_SFX[pack]["*"])
        item = (packs.get(pack) or {}).get(file)
        if item is not None:
            return item
    if pack == "freesound" and file in FREESOUND_ALIASES:
        return (packs.get(pack) or {}).get(FREESOUND_ALIASES[file])
    return None


def sync_at(ref: str, default: float = 0.0) -> float:
    """Секунда файла, которая должна совпасть с событием; записи нет — ``default``."""
    item = lookup(ref)
    try:
        return float(((item or {}).get("sync") or {}).get("at", default))
    except (TypeError, ValueError):
        return float(default)


def placement(ref: str, event_t: float, default_sync: float = 0.0) -> dict:
    """Куда поставить звук, чтобы его точка синхронизации пришлась на ``event_t``:
    ``{start, offset, sync_at}``. Событие раньше точки синхронизации (начало ролика) — звук с 0 с, а начало файла
    пропускается (``offset`` — поле слоя audio «с какой секунды файла»)."""
    at = sync_at(ref, default_sync)
    start = float(event_t) - at
    offset = 0.0
    if start < 0:
        offset, start = -start, 0.0
    return {"start": round(start, 3), "offset": round(offset, 3), "sync_at": round(at, 3)}


def public(ref: str) -> dict:
    """Короткая выжимка для агента и браузера (поле ``passport`` элементов пака): точка синхронизации, когда
    ставить, приглушение под голосом. Пусто — записи нет."""
    item = lookup(ref)
    if not item:
        return {}
    keep = ("sync", "use_for", "avoid_for", "level_under_voice", "duration")
    return {k: item[k] for k in keep if k in item}
