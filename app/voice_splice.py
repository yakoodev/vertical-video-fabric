"""«Склейка голоса»: удачные куски из нескольких дублей TTS (или озвучки и живой записи) → одна дорожка.

Зачем. В промо витубики 07–08.12 голос собирали вручную: в одном дубле хорошо легло «лайв два дэ», в другом — конец
фразы, третий — запись владельца. Сервис так не умел: дубль слоя (voice_takes) меняется только целиком.

Кусок — файл библиотеки (``asset_id``) или слой-голос клипа (``layer`` vo_N, ``take`` — его дубль) и что из него взять:

* ``from`` / ``to`` — секунды файла;
* ``text`` — слова, как их распознал Whisper (app/voice_asr.py): берётся самый похожий подряд идущий кусок речи;
* ``word_from`` / ``word_to`` — номера слов (с 1, включительно) из ``voice_words``.

Сборка (всё в numpy, 48 кГц моно):

1. кусок вырезается ffmpeg-ом; края по словам — с запасом ``WORD_PAD_SEC``, но не дальше середины паузы до соседнего
   слова (чужой слог не захватываем);
2. тишина по краям срезается (``trim``; тише пика куска на ``TRIM_DB`` — тишина, оставляем ``TRIM_KEEP_SEC``):
   пауза между кусками тогда ровно та, что задана;
3. громкость: каждый кусок — к ``target_lufs`` (BS.1770, ffmpeg ebur128; короткий кусок меряется повторённым до 3 с),
   подъём не больше ``MAX_GAIN_DB`` — дубли и запись звучат одним уровнем;
4. стыки: ``gap`` > 0 — короткие затухания краёв (``fade_ms``, косинус: без щелчка на обрыве волны) и тишина между;
   ``gap`` = 0 — кроссфейд ``crossfade_ms`` (равная мощность); у каждого куска свой ``gap_after``;
5. пик выше −1 dBFS — вся дорожка тише (без лимитера, чтобы не «качало»); итоговые LUFS и пик — в отчёте.

Файл, слой клипа, инструменты MCP и ручки API — app/voice_splice_tools.py.
"""

from __future__ import annotations

import math
import re
import subprocess
import tempfile
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

RATE = 48000
MAX_PIECES = 40
MAX_PIECE_SEC = 120.0
MAX_TOTAL_SEC = 600.0
DEFAULT_GAP_SEC = 0.15
MAX_GAP_SEC = 5.0
DEFAULT_FADE_MS = 12.0
DEFAULT_CROSSFADE_MS = 40.0
MAX_FADE_MS = 500.0
TARGET_LUFS = -16.0
MAX_GAIN_DB = 15.0
WORD_PAD_SEC = 0.08
TRIM_DB = 40.0
TRIM_FLOOR_DBFS = -60.0
TRIM_KEEP_SEC = 0.04
TRIM_WIN_SEC = 0.01
PEAK_CEIL_DBFS = -1.0
MEASURE_MIN_SEC = 3.0
TEXT_MATCH_MIN = 0.6  # доля слов ``text``, которые должны найтись в куске речи


class SpliceError(ValueError):
    """Склейка не собрана: нет куска, слова не нашлись, файл не читается."""


@dataclass
class Cut:
    """Что взять из файла: секунды ``start``–``end`` и подписи для отчёта."""

    path: Path
    start: float
    end: float
    label: str = ""
    text: str = ""
    gap_after: float | None = None
    gain_db: float = 0.0
    meta: dict = field(default_factory=dict)


# --------------------------------------------------------------------------- слова


def _norm(word: Any) -> str:
    from app.voice_asr import norm

    return norm(word)


def word_window(words: list[dict], first: int, last: int, duration: float | None = None,
                pad: float = WORD_PAD_SEC) -> tuple[float, float]:
    """Секунды куска со словами ``first..last`` (индексы с 0, включительно): запас ``pad``, но не за середину паузы
    до соседнего слова."""
    w0, w1 = words[first], words[last]
    start = float(w0["start"]) - pad
    end = float(w1["end"]) + pad
    if first > 0:
        start = max(start, (float(words[first - 1]["end"]) + float(w0["start"])) / 2)
    if last + 1 < len(words):
        end = min(end, (float(w1["end"]) + float(words[last + 1]["start"])) / 2)
    start = max(0.0, start)
    if duration:
        end = min(float(duration), end)
    return round(start, 3), round(max(end, start + 0.05), 3)


def find_words(words: list[dict], text: str) -> tuple[int, int, float]:
    """Где в распознанном звучит ``text``: (первое, последнее слово — индексы с 0; доля совпавших слов). Окно той же
    длины, что текст (±1 слово), с наибольшим числом похожих слов по порядку."""
    from app.voice_asr import similar

    want = [w for w in (_norm(x) for x in re.split(r"[\s—–/-]+", str(text or ""))) if w]
    heard = [_norm(w.get("word")) for w in words]
    if not want:
        raise SpliceError("text пустой: какие слова взять из файла")
    if not heard:
        raise SpliceError("в файле не распознано ни слова")
    best = (-1.0, 0, 0)
    n = len(want)
    for size in (n, n - 1, n + 1):
        if size < 1 or size > len(heard):
            continue
        for i in range(0, len(heard) - size + 1):
            window = heard[i:i + size]
            k = j = hits = 0
            while k < len(want) and j < len(window):  # жадно по порядку: пропуски допустимы с обеих сторон
                if similar(want[k], window[j]):
                    hits, k, j = hits + 1, k + 1, j + 1
                elif j + 1 < len(window) and similar(want[k], window[j + 1]):
                    j += 1
                else:
                    k += 1
            score = hits / n - 0.01 * abs(size - n)
            if score > best[0]:
                best = (score, i, i + size - 1)
    share = max(0.0, best[0])
    if share < TEXT_MATCH_MIN:
        raise SpliceError(f"«{text}» не нашлось в распознанной речи файла (совпало {share:.0%} слов). Слова файла — "
                          "voice_words; возьми куски по word_from/word_to или from/to")
    return best[1], best[2], round(min(1.0, share), 2)


# --------------------------------------------------------------------------- звук


def decode(path: Path | str, start: float = 0.0, end: float | None = None) -> Any:
    """Отрезок файла → моно float32 numpy 48 кГц."""
    import numpy as np

    args = ["ffmpeg", "-v", "error", "-nostdin"]
    if start > 0:
        args += ["-ss", f"{start:.3f}"]
    args += ["-i", str(path)]
    if end is not None:
        args += ["-t", f"{max(0.01, end - start):.3f}"]
    args += ["-vn", "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"]
    proc = subprocess.run(args, capture_output=True, timeout=300, check=False)
    if proc.returncode != 0:
        raise SpliceError(f"ffmpeg не прочитал {Path(path).name}: {(proc.stderr or b'').decode('utf-8', 'replace')[-200:]}")
    return np.frombuffer(proc.stdout, dtype=np.float32).copy()


def _db(value: float) -> float:
    return 20 * math.log10(max(float(value), 1e-9))


def trim(x: Any, db: float = TRIM_DB, keep: float = TRIM_KEEP_SEC) -> tuple[Any, float, float]:
    """Срезать тишину по краям: (звук, срезано в начале с, срезано в конце с). Тишина — окна 10 мс тише пика куска
    на ``db`` (и не громче ``TRIM_FLOOR_DBFS`` — шум записи тоже тишина)."""
    import numpy as np

    win = max(1, int(RATE * TRIM_WIN_SEC))
    n = len(x) // win
    if n < 3:
        return x, 0.0, 0.0
    rms = np.sqrt(np.mean(np.square(x[: n * win].reshape(n, win)), axis=1) + 1e-12)
    level = 20 * np.log10(rms)
    threshold = max(float(level.max()) - db, TRIM_FLOOR_DBFS)
    loud = np.nonzero(level > threshold)[0]
    if not len(loud):
        return x, 0.0, 0.0
    margin = int(RATE * keep)
    a = max(0, int(loud[0]) * win - margin)
    b = min(len(x), (int(loud[-1]) + 1) * win + margin)
    return x[a:b], a / RATE, (len(x) - b) / RATE


def write_wav(path: Path, x: Any) -> Path:
    import numpy as np

    pcm = (np.clip(x, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(RATE)
        fh.writeframes(pcm.tobytes())
    return path


def loudness(x: Any, work: Path) -> float | None:
    """Интегральная громкость куска, LUFS (ffmpeg ebur128). Короче 3 с — меряется повторённым: блок BS.1770 — 400 мс,
    у короткой фразы иначе нет ни одного полного блока. Тишина — None."""
    import numpy as np

    from app.clip_qc import measure_loudness

    if not len(x) or float(np.max(np.abs(x))) < 1e-5:
        return None
    reps = max(1, math.ceil(MEASURE_MIN_SEC * RATE / len(x)))
    with tempfile.NamedTemporaryFile(suffix=".wav", dir=work, delete=False) as fh:
        tmp = Path(fh.name)
    try:
        write_wav(tmp, np.tile(x, reps))
        info = measure_loudness(tmp, timeout=120)
    finally:
        tmp.unlink(missing_ok=True)
    value = (info or {}).get("integrated_lufs")
    return float(value) if value is not None else None


def _ramp(n: int) -> Any:
    import numpy as np

    return (0.5 - 0.5 * np.cos(np.linspace(0.0, math.pi, n, dtype=np.float32))).astype(np.float32)


def fade(x: Any, fade_in: float, fade_out: float) -> Any:
    """Косинусные затухания краёв (с): обрыв волны на стыке не щёлкает."""
    y = x.copy()
    n_in = min(len(y), int(RATE * fade_in))
    n_out = min(len(y), int(RATE * fade_out))
    if n_in > 1:
        y[:n_in] *= _ramp(n_in)
    if n_out > 1:
        y[-n_out:] *= _ramp(n_out)[::-1]
    return y


def join(chunks: list[Any], gaps: list[float], fade_ms: float = DEFAULT_FADE_MS,
         crossfade_ms: float = DEFAULT_CROSSFADE_MS) -> tuple[Any, list[tuple[float, float]]]:
    """Склеить куски: после куска k — ``gaps[k]`` с тишины (0 — кроссфейд). Ответ: звук и где лежит каждый кусок."""
    import numpy as np

    if not chunks:
        return np.zeros(0, dtype=np.float32), []
    edge = fade_ms / 1000.0
    out = fade(chunks[0], edge, 0.0)
    spans = [(0.0, len(out) / RATE)]
    for k in range(1, len(chunks)):
        gap = float(gaps[k - 1])
        nxt = chunks[k]
        if gap > 0:
            out = np.concatenate([fade(out, 0.0, edge), np.zeros(int(RATE * gap), dtype=np.float32),
                                  fade(nxt, edge, 0.0)])
            spans.append(((len(out) - len(nxt)) / RATE, len(out) / RATE))
            continue
        n = min(int(RATE * crossfade_ms / 1000.0), len(out) // 2, len(nxt) // 2)
        if n < 2:
            out = np.concatenate([fade(out, 0.0, edge), fade(nxt, edge, 0.0)])
        else:
            t = np.linspace(0.0, math.pi / 2, n, dtype=np.float32)
            mixed = out[-n:] * np.cos(t) + nxt[:n] * np.sin(t)  # равная мощность
            out = np.concatenate([out[:-n], mixed, nxt[n:]])
        spans.append(((len(out) - len(nxt)) / RATE, len(out) / RATE))
    out = fade(out, 0.0, edge)
    return out.astype(np.float32), [(round(a, 3), round(b, 3)) for a, b in spans]


def build(cuts: list[Cut], out_path: Path, work: Path, gap: float = DEFAULT_GAP_SEC, fade_ms: float = DEFAULT_FADE_MS,
          crossfade_ms: float = DEFAULT_CROSSFADE_MS, target_lufs: float | None = TARGET_LUFS,
          trim_silence: bool = True) -> dict:
    """Куски → один файл ``out_path`` (.mp3 / .wav). Ответ: длина, LUFS, пик и по куску — откуда, сколько срезано
    тишины, громкость до и подъём."""
    import numpy as np

    if not cuts:
        raise SpliceError("нет кусков")
    chunks, rows, total = [], [], 0.0
    for k, cut in enumerate(cuts):
        x = decode(cut.path, cut.start, cut.end)
        if not len(x):
            raise SpliceError(f"кусок {k + 1}: пусто ({cut.label} {cut.start:.2f}–{cut.end:.2f} с)")
        lead = tail = 0.0
        if trim_silence:
            x, lead, tail = trim(x)
        before = loudness(x, work) if target_lufs is not None else None
        gain = float(cut.gain_db or 0.0)
        if before is not None and target_lufs is not None:
            gain += max(-MAX_GAIN_DB, min(MAX_GAIN_DB, float(target_lufs) - before))
        if gain:
            x = x * np.float32(10 ** (gain / 20))
        total += len(x) / RATE
        if total > MAX_TOTAL_SEC:
            raise SpliceError(f"склейка длиннее {MAX_TOTAL_SEC:.0f} с — раздели на части")
        chunks.append(x)
        rows.append({"n": k + 1, "source": cut.label, "from": round(cut.start + lead, 3),
                     "to": round(cut.start + lead + len(x) / RATE, 3),
                     "trimmed_sec": [round(lead, 3), round(tail, 3)],
                     "lufs_before": round(before, 1) if before is not None else None, "gain_db": round(gain, 1),
                     **({"text": cut.text} if cut.text else {}), **cut.meta})
    gaps = [float(c.gap_after) if c.gap_after is not None else float(gap) for c in cuts[:-1]]
    audio, spans = join(chunks, gaps, fade_ms, crossfade_ms)
    peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
    lowered = 0.0
    if peak > 10 ** (PEAK_CEIL_DBFS / 20):
        lowered = PEAK_CEIL_DBFS - _db(peak)
        audio = audio * np.float32(10 ** (lowered / 20))
    for row, (a, b) in zip(rows, spans):
        row["at"] = [a, b]
    wav = write_wav(work / "splice.wav", audio)
    if out_path.suffix.lower() == ".wav":
        wav.replace(out_path)
    else:
        proc = subprocess.run(["ffmpeg", "-y", "-v", "error", "-nostdin", "-i", str(wav), "-c:a", "libmp3lame",
                               "-b:a", "192k", str(out_path)], capture_output=True, timeout=300, check=False)
        if proc.returncode != 0:
            raise SpliceError(f"ffmpeg не записал mp3: {(proc.stderr or b'').decode('utf-8', 'replace')[-200:]}")
    final = loudness(audio, work)
    return {"duration": round(len(audio) / RATE, 3), "lufs": round(final, 1) if final is not None else None,
            "peak_dbfs": round(_db(float(np.max(np.abs(audio))) if len(audio) else 0.0), 1),
            "lowered_db": round(lowered, 1), "pieces": rows, "gaps": [round(g, 3) for g in gaps]}
