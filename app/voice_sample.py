"""Образец голоса для клона: «плоский» ли он и вариант с расширенной мелодией (docs/voice/markup.md, раздел 4).

Из разбора agent-video-toolkit (docs/research/repos-2026-12-01.md, §6, ``tools/voice_prosody.py``): клон повторяет
манеру образца — монотонный образец даёт монотонный, «читающий» клон. Меряем разброс высоты голоса в полутонах
(стандартное отклонение по озвученным кадрам): меньше ``FLAT_ST`` (2 полутона) — образец плоский. Тогда
предлагаем ВАРИАНТ: мелодия шире в ``widen`` раз (отклонение высоты от средней умножается, не больше
``MAX_SHIFT_ST``) и чуть медленнее (``tempo`` 0.93 — на 7 %), высота при замедлении не меняется (ffmpeg
``rubberband``; нет его — только ``atempo``, без расширения мелодии). Вариант — НОВЫЙ файл в библиотеке, оригинал не
трогаем; какой брать в клон, решает владелец — молча не применяется никогда.

Высота голоса — своей автокорреляцией на numpy (librosa/parselmouth в сервисе нет): кадр 40 мс, шаг 10 мс,
70–450 Гц, озвученный кадр — пик нормированной автокорреляции ≥ ``VOICED_MIN`` и громкость не ниже пика на 35 дБ.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any
from uuid import uuid4

RATE = 16000
FRAME_SEC = 0.04
HOP_SEC = 0.01
FMIN, FMAX = 70.0, 450.0
VOICED_MIN = 0.45
SILENCE_DB = 35.0  # кадр тише пика на столько — тишина
FLAT_ST = 2.0  # разброс высоты меньше — образец плоский
MIN_VOICED_SEC = 2.0  # меньше озвученного — судить нельзя
MAX_ANALYZE_SEC = 180.0
DEFAULT_WIDEN = 1.7
DEFAULT_TEMPO = 0.93
WIDEN_RANGE = (1.0, 2.5)
TEMPO_RANGE = (0.85, 1.0)
MAX_SHIFT_ST = 3.0
CMD_STEP_SEC = 0.05  # как часто менять высоту (asendcmd → rubberband pitch)
TARGET_WPM = 155.0


class SampleError(ValueError):
    """Образец не разобран: нет файла, нет речи, ffmpeg не справился."""


# --------------------------------------------------------------------------- звук


def decode(path: Path | str, rate: int = RATE, max_sec: float = MAX_ANALYZE_SEC) -> Any:
    """Файл → моно float32 numpy ``rate`` Гц (не длиннее ``max_sec``)."""
    import numpy as np

    proc = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-t", f"{max_sec:.1f}", "-ac", "1", "-ar", str(rate),
                           "-f", "f32le", "-"], capture_output=True, timeout=300, check=False)
    if proc.returncode != 0:
        raise SampleError(f"ffmpeg не прочитал звук: {(proc.stderr or b'').decode('utf-8', 'replace')[-200:]}")
    return np.frombuffer(proc.stdout, dtype=np.float32).copy()


def _frames(x: Any, n: int, hop: int) -> Any:
    import numpy as np

    if len(x) < n:
        return np.zeros((0, n), dtype=np.float32)
    count = 1 + (len(x) - n) // hop
    return np.lib.stride_tricks.as_strided(x, shape=(count, n), strides=(x.strides[0] * hop, x.strides[0]))


def f0_track(x: Any, rate: int = RATE) -> tuple[Any, Any]:
    """(f0 Гц по кадрам, озвучен ли кадр). Кадры по ``HOP_SEC``; неозвученные — f0 = 0."""
    import numpy as np

    n, hop = int(FRAME_SEC * rate), int(HOP_SEC * rate)
    frames = _frames(np.ascontiguousarray(x, dtype=np.float32), n, hop)
    if not len(frames):
        return np.zeros(0), np.zeros(0, dtype=bool)
    lag_min, lag_max = int(rate / FMAX), min(n - 1, int(rate / FMIN))
    window = np.hanning(n).astype(np.float32)
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1)) + 1e-12
    db = 20 * np.log10(rms)
    loud = db > (db.max() - SILENCE_DB)
    f0 = np.zeros(len(frames))
    voiced = np.zeros(len(frames), dtype=bool)
    for a in range(0, len(frames), 512):  # кусками: память
        block = frames[a:a + 512].astype(np.float32)
        block = (block - block.mean(axis=1, keepdims=True)) * window
        spec = np.fft.rfft(block, 2 * n, axis=1)
        ac = np.fft.irfft(np.abs(spec) ** 2, axis=1)[:, :n]
        ac = ac / (ac[:, :1] + 1e-12)
        part = ac[:, lag_min:lag_max + 1]
        for i in range(len(block)):
            row = part[i]
            peak = float(row.max())
            if peak < VOICED_MIN or not loud[a + i]:
                continue
            # Кратные периоды тоже дают пики — берём самый короткий лаг, почти равный максимуму.
            k = int(np.argmax(row >= peak * 0.9))
            while k + 1 < len(row) and row[k + 1] > row[k]:
                k += 1
            lag = float(k + lag_min)
            if 0 < k < len(row) - 1:  # параболическое уточнение пика
                y0, y1, y2 = row[k - 1], row[k], row[k + 1]
                den = y0 - 2 * y1 + y2
                if abs(den) > 1e-12:
                    lag += 0.5 * (y0 - y2) / den
            f0[a + i] = rate / lag
            voiced[a + i] = True
    return f0, voiced


def pitch_stats(f0: Any, voiced: Any) -> dict:
    """Разброс высоты: sd_st (полутона, стандартное отклонение), range_st (5–95 %), median_hz, voiced_sec."""
    import numpy as np

    values = f0[voiced]
    out = {"voiced_sec": round(len(values) * HOP_SEC, 2), "median_hz": None, "sd_st": None, "range_st": None}
    if len(values) < 10:
        return out
    med = float(np.median(values))
    st = 12 * np.log2(values / med)
    lo, hi = np.percentile(st, [2, 98])
    core = st[(st >= lo) & (st <= hi)]  # выбросы (ошибки октавы) — не мелодия
    p5, p95 = np.percentile(st, [5, 95])
    out.update(median_hz=round(med, 1), sd_st=round(float(core.std()), 2), range_st=round(float(p95 - p5), 2))
    return out


def analyze(path: Path | str, words: list[dict] | None = None) -> dict:
    """Разбор образца: высота, плоский ли, темп (если есть слова Whisper). Ничего не меняет."""
    x = decode(path)
    if not len(x):
        raise SampleError("в файле нет звука")
    f0, voiced = f0_track(x)
    stats = pitch_stats(f0, voiced)
    out: dict[str, Any] = {"duration_sec": round(len(x) / RATE, 2), **stats, "flat_below_st": FLAT_ST}
    if stats["sd_st"] is None or stats["voiced_sec"] < MIN_VOICED_SEC:
        out.update(flat=None, verdict=f"речи мало ({stats['voiced_sec']:.1f} с голоса) — нужен образец от 6–10 с")
        return out
    out["flat"] = stats["sd_st"] < FLAT_ST
    if words:
        from app import voice_pace as P

        value = P.wpm(len(words), P.speech_seconds(words))
        out["wpm"] = value
    out["verdict"] = verdict(out)
    return out


def verdict(report: dict) -> str:
    sd = report.get("sd_st")
    if report.get("flat"):
        text = (f"образец плоский: разброс высоты {sd:.1f} полутона (< {FLAT_ST:g}) — клон будет читать ровно; "
                "предлагаю вариант с шире мелодией и чуть медленнее (widen_voice_sample), выбирает владелец")
    else:
        text = f"образец живой: разброс высоты {sd:.1f} полутона (≥ {FLAT_ST:g})"
    if report.get("wpm") and report["wpm"] > 170:
        text += f"; темп {report['wpm']:.0f} сл/мин — быстро, вариант медленнее поможет"
    return text


def suggested_tempo(wpm: float | None) -> float:
    """Замедление: по умолчанию 0.93; известен быстрый темп — к ~155 сл/мин, но не больше чем на 10 %."""
    if not wpm or wpm <= TARGET_WPM:
        return DEFAULT_TEMPO
    return round(min(0.95, max(0.90, TARGET_WPM / wpm)), 3)


# --------------------------------------------------------------------------- вариант


def _smooth(values: Any, width: int) -> Any:
    import numpy as np

    if width <= 1 or len(values) < width:
        return values
    kernel = np.ones(width) / width
    pad = width // 2
    padded = np.pad(values, pad, mode="edge")
    return np.convolve(padded, kernel, mode="valid")[: len(values)]


def shift_plan(f0: Any, voiced: Any, widen: float) -> list[tuple[float, float]]:
    """[(секунда, во сколько раз поднять высоту)] через ``CMD_STEP_SEC``: отклонение от средней × (widen − 1)."""
    import numpy as np

    if not voiced.any():
        return []
    med = float(np.median(f0[voiced]))
    dev = np.zeros(len(f0))
    dev[voiced] = 12 * np.log2(f0[voiced] / med)
    idx = np.arange(len(f0))
    dev = np.interp(idx, idx[voiced], dev[voiced])  # паузы — плавный переход, без скачков
    dev = _smooth(dev, 9)
    shift = np.clip((widen - 1.0) * dev, -MAX_SHIFT_ST, MAX_SHIFT_ST)
    step = max(1, int(round(CMD_STEP_SEC / HOP_SEC)))
    return [(round(i * HOP_SEC, 3), round(float(2 ** (shift[i] / 12.0)), 4)) for i in range(0, len(shift), step)]


def has_rubberband() -> bool:
    try:
        proc = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, timeout=30,
                              check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return " rubberband " in (proc.stdout or "")


def widen(src: Path | str, dst: Path, widen_by: float = DEFAULT_WIDEN, tempo: float = DEFAULT_TEMPO) -> dict:
    """Вариант образца: мелодия шире в ``widen_by`` раз, темп ``tempo`` (высота сохраняется). Пишет ``dst``."""
    widen_by = min(WIDEN_RANGE[1], max(WIDEN_RANGE[0], float(widen_by)))
    tempo = min(TEMPO_RANGE[1], max(TEMPO_RANGE[0], float(tempo)))
    src, dst = Path(src), Path(dst)
    rubber = has_rubberband()
    work = dst.parent / f"widen-{uuid4().hex[:8]}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        if rubber:
            plan = shift_plan(*f0_track(decode(src)), widen_by) if widen_by > 1.0 else []
            (work / "cmds.txt").write_text("".join(f"{t:.3f} rubberband pitch {r:.4f};\n" for t, r in plan),
                                           encoding="utf-8")
            chain = (("asendcmd=f=cmds.txt," if plan else "")
                     + f"rubberband=tempo={tempo:.4f}:pitch=1:formant=preserved:pitchq=consistency")
        else:
            plan = []
            chain = f"atempo={tempo:.4f}"
        # cwd = work: путь к файлу команд без экранирования (Windows: «C\:/…»).
        proc = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src.resolve()), "-af", chain, "-ac", "1",
                               str(dst.resolve())], cwd=str(work), capture_output=True, text=True, timeout=600,
                              check=False)
        if proc.returncode != 0:
            raise SampleError(f"ffmpeg (вариант образца): {(proc.stderr or '')[-300:]}")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return {"widen": round(widen_by, 2), "tempo": round(tempo, 3), "rubberband": rubber, "pitch_steps": len(plan),
            **({} if rubber else {"note": "в ffmpeg нет rubberband: только замедление (atempo), мелодия та же"})}


# --------------------------------------------------------------------------- инструменты


def _sample_path(store: Any, asset_id: Any) -> tuple[dict, Path]:
    from app import voice_layers as VL

    row = VL.asset_row(store, asset_id)
    path = VL.asset_path(store, asset_id)
    if row is None or path is None:
        raise SampleError(f"файл asset_id {asset_id} не найден в библиотеке")
    if str(row.get("kind") or "") not in ("audio", "video"):
        raise SampleError(f"asset_id {asset_id} — не звук ({row.get('kind')})")
    return row, path


def _words(path: Path, asr: bool) -> list[dict] | None:
    if not asr:
        return None
    try:
        from app import voice_asr

        return voice_asr.transcribe(path)
    except Exception:  # noqa: BLE001 - нет Whisper — без темпа
        return None


def check_sample(store: Any, asset_id: Any, asr: bool = True) -> dict:
    row, path = _sample_path(store, asset_id)
    report = analyze(path, _words(path, asr))
    out = {"ok": True, "asset_id": int(row["id"]), "label": row.get("label"), **report}
    if report.get("flat") or (report.get("wpm") or 0) > 170:
        tempo = suggested_tempo(report.get("wpm"))
        out["suggest"] = {"tool": "widen_voice_sample",
                          "args": {"asset_id": int(row["id"]), "widen": DEFAULT_WIDEN, "tempo": tempo}}
    return out


def widen_sample(store: Any, asset_id: Any, widen_by: float | None = None, tempo: float | None = None,
                 asr: bool = True) -> dict:
    """Новый файл-вариант образца рядом с оригиналом (оригинал не меняется) + замеры до/после."""
    from app.montage_assets import assets_dir, probe_asset

    row, path = _sample_path(store, asset_id)
    before = analyze(path, _words(path, asr))
    tempo = tempo if tempo is not None else suggested_tempo(before.get("wpm"))
    widen_by = widen_by if widen_by is not None else DEFAULT_WIDEN
    dest = assets_dir() / f"{uuid4().hex}-voice-sample-wide-{int(row['id'])}.wav"
    info = widen(path, dest, widen_by, tempo)
    after = analyze(dest)
    meta = probe_asset(dest)
    asset = store.create_montage_asset(
        kind="audio", label=f"Образец голоса (шире мелодия): {row.get('label') or row['id']}"[:120],
        description=(f"Вариант образца #{row['id']} для клона: мелодия ×{info['widen']:g}, темп ×{info['tempo']:g}; "
                     f"разброс высоты {before.get('sd_st')} → {after.get('sd_st')} полутона. Оригинал не тронут")[:500],
        tags="образец голоса", file_path=str(dest), original_filename=dest.name, mime_type="audio/wav",
        size_bytes=dest.stat().st_size, project_id=row.get("project_id"), **{**meta, "width": 0, "height": 0},
    )
    keep = ("sd_st", "range_st", "median_hz", "duration_sec", "flat", "wpm")
    return {"ok": True, "original": {"asset_id": int(row["id"]), "url": row.get("url"),
                                     **{k: before.get(k) for k in keep}},
            "variant": {"asset_id": int(asset["id"]), "url": asset.get("url"), **{k: after.get(k) for k in keep}},
            **info,
            "note": ("вариант — новый файл, оригинал не тронут. Дай владельцу послушать оба (url) — какой брать в "
                     "клон, решает он; сам не подставляй")}


__all__ = ["analyze", "check_sample", "widen_sample", "widen", "f0_track", "pitch_stats", "shift_plan", "decode",
           "SampleError", "FLAT_ST"]
