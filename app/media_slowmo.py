"""Плавное слоу: промежуточные кадры дорисовывает RIFE v4.26 (app/media_models.py), а не повторяет ffmpeg.

Обычное слоу-мо (``set_segment_speed`` 0.5) на записи 30 к/с показывает каждый кадр дважды — движение «ступеньками».
Здесь между соседними кадрами модель рисует ``factor − 1`` промежуточных (2×, 4×, 8×), и движение остаётся плавным.

Два выхода:

* ``slowmo`` (инструмент ``slowmo``) — готовый замедленный файл: кадры исходника + дорисованные, проигранные на
  родной частоте (2× — вдвое медленнее). Звук: ``stretch`` — растянут без смены тона (atempo), ``mute`` — без звука,
  ``keep`` — звук записи идёт как есть с начала куска (музыка не тянется и не «плывёт»).
* ``highfps`` (рендер куска с ``smooth``) — тот же кусок в РЕАЛЬНОМ времени, но с частотой ``fps × factor`` и со всеми
  дорожками звука исходника (flac, без потерь): рендер подменяет им вход куска, а скорость, кадрирование, звук и
  субтитры считает как раньше (app/render_montage.py, ``smooth_input``). Файл кэшируется по куску.

На склейке внутри куска (кадры резко разные) кадры не дорисовываются — повтор, иначе выйдет «призрак» двух сцен.

Скорость (замер 01.12): CPU 8 потоков — ~1 с на дорисованный кадр 720p, ~2.4 с — 1080p; GPU (onnxruntime-gpu,
RTX 4070 Ti) — 0.02 / 0.05 с. Пределы: кусок до ``MAX_SOURCE_SEC`` с, не больше ``MAX_INFERENCES`` дорисованных кадров,
потолок времени ``MEDIA_JOB_TIMEOUT_SEC``.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import math
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from app.media_models import Deadline, MediaModelError, session

_log = logging.getLogger(__name__)

FACTORS = (2, 4, 8)
AUDIO_MODES = ("stretch", "mute", "keep")
MAX_SOURCE_SEC = 10.0
MAX_INFERENCES = 1500
MAX_SIDE = 1920  # выход инструмента: длинная сторона не больше (больше — уменьшаем)
MAX_RENDER_SIDE = 2560  # рендер подменяет вход куска файлом того же размера: 4K на CPU — слишком долго
PAD = 128  # RIFE v4.25+: стороны кратны 128 (как в Practical-RIFE inference_video.py)
SCENE_CUT = 0.16  # средняя разница соседних кадров (0..1) — склейка: не дорисовываем
CACHE_FILES = 24
VERSION = "rife426-v1"


class SlowmoError(MediaModelError):
    pass


# --------------------------------------------------------------------------- #
# Пробы и план
# --------------------------------------------------------------------------- #


def _rate(text: Any) -> float:
    try:
        num, _, den = str(text or "").partition("/")
        value = float(num) / float(den or 1)
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0
    return value if math.isfinite(value) else 0.0


def probe_video(path: Path) -> dict:
    """fps, размер, длина, число дорожек звука (ffprobe)."""
    path = Path(path)
    st = path.stat()
    return dict(_probe(str(path), st.st_mtime_ns, st.st_size))


@lru_cache(maxsize=64)
def _probe(path: str, _mtime: int, _size: int) -> dict:
    proc = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
                          capture_output=True, text=True, timeout=60, check=False)
    try:
        data = json.loads(proc.stdout or "{}")
    except ValueError:
        data = {}
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise SlowmoError("в файле нет видео")
    fps = _rate(video.get("avg_frame_rate")) or _rate(video.get("r_frame_rate"))
    if not 1.0 <= fps <= 240.0:
        fps = _rate(video.get("r_frame_rate"))
    if not 1.0 <= fps <= 240.0:
        raise SlowmoError("не понял частоту кадров файла")
    try:
        duration = float((data.get("format") or {}).get("duration") or video.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    return {"fps": round(fps, 4), "width": int(video.get("width") or 0), "height": int(video.get("height") or 0),
            "duration": duration, "audio_streams": sum(1 for s in streams if s.get("codec_type") == "audio")}


def plan_factor(src_fps: float, out_fps: float, speed: float) -> int | None:
    """Сколько раз умножить частоту, чтобы кусок со скоростью ``speed`` шёл без повторов кадров на ``out_fps``.
    None — кадров и так хватает (исходник 60 к/с на ×0.5 при 30 к/с выхода)."""
    if speed >= 1.0 or src_fps <= 0:
        return None
    need = out_fps / speed
    if src_fps >= need * 0.98:
        return None
    for factor in FACTORS:
        if src_fps * factor >= need * 0.98:
            return factor
    return FACTORS[-1]


def _even(value: float) -> int:
    return max(2, int(value) // 2 * 2)


def out_size(width: int, height: int, max_side: int | None) -> tuple[int, int]:
    if max_side and max(width, height) > max_side:
        k = max_side / float(max(width, height))
        return _even(width * k), _even(height * k)
    return _even(width), _even(height)


def estimate(frames: int, factor: int, width: int, height: int) -> dict:
    """Сколько кадров дорисовать и сколько это займёт на CPU (ориентир)."""
    inferences = max(0, frames - 1) * (factor - 1)
    per = 1.0 * (width * height) / (1280 * 720)
    return {"inferences": inferences, "cpu_sec": round(inferences * max(0.15, per)), "per_frame_sec": round(per, 2)}


# --------------------------------------------------------------------------- #
# Модель
# --------------------------------------------------------------------------- #


def scene_cut(a: Any, b: Any) -> bool:
    import numpy as np

    sa = a[::8, ::8].astype(np.float32).mean(axis=2)
    sb = b[::8, ::8].astype(np.float32).mean(axis=2)
    return float(np.abs(sa - sb).mean()) / 255.0 > SCENE_CUT


class _Rife:
    """Обёртка сессии: пара кадров (uint8 HxWx3) → кадр в момент t (0..1)."""

    def __init__(self, sess: Any):
        self.sess = sess
        self._pair: tuple[Any, Any] | None = None
        self._shape = (0, 0)

    def _tensor(self, frame: Any) -> Any:
        import numpy as np

        h, w = frame.shape[:2]
        ph, pw = (h + PAD - 1) // PAD * PAD, (w + PAD - 1) // PAD * PAD
        x = frame.astype(np.float32) / 255.0
        if (ph, pw) != (h, w):
            x = np.pad(x, ((0, ph - h), (0, pw - w), (0, 0)), mode="edge")
        return np.ascontiguousarray(x.transpose(2, 0, 1)[None])

    def pair(self, a: Any, b: Any) -> None:
        self._shape = a.shape[:2]
        self._pair = (self._tensor(a), self._tensor(b))

    def at(self, t: float) -> Any:
        import numpy as np

        assert self._pair is not None
        out = self.sess.run(None, {"img0": self._pair[0], "img1": self._pair[1],
                                   "timestep": np.full((1, 1, 1, 1), float(t), np.float32)})[0]
        h, w = self._shape
        return (out[0, :, :h, :w].transpose(1, 2, 0) * 255.0 + 0.5).clip(0, 255).astype(np.uint8)


@contextlib.contextmanager
def open_interpolator(label: str = "") -> Iterator[Any]:
    """Интерполятор на время задачи (тесты подменяют эту функцию)."""
    with session("rife", label or "плавное слоу") as sess:
        yield _Rife(sess)


def interpolate_stream(frames: Iterable[Any], factor: int, interp: Any, deadline: Deadline | None = None,
                       stats: dict | None = None) -> Iterator[Any]:
    """Кадры → кадры ×factor: исходный, потом ``factor − 1`` дорисованных до следующего; последний — повтором.
    Длина в кадрах — ровно N × factor (реальное время на частоте fps × factor)."""
    stats = stats if stats is not None else {}
    stats.setdefault("drawn", 0)
    stats.setdefault("cuts", 0)
    prev = None
    for cur in frames:
        if prev is not None:
            yield prev
            if scene_cut(prev, cur):
                stats["cuts"] += 1
                for _ in range(factor - 1):
                    yield prev
            else:
                interp.pair(prev, cur)
                for k in range(1, factor):
                    if deadline is not None:
                        deadline.check()
                    yield interp.at(k / factor)
                    stats["drawn"] += 1
        prev = cur
    if prev is not None:
        for _ in range(factor):
            yield prev


# --------------------------------------------------------------------------- #
# ffmpeg: чтение кадров и запись
# --------------------------------------------------------------------------- #


def _read_frames(proc: subprocess.Popen, width: int, height: int) -> Iterator[Any]:
    import numpy as np

    size = width * height * 3
    assert proc.stdout is not None
    while True:
        raw = proc.stdout.read(size)
        if not raw or len(raw) < size:
            return
        yield np.frombuffer(raw, np.uint8).reshape(height, width, 3)


def _decode_args(src: Path, start: float, length: float, fps: float, size: tuple[int, int]) -> list[str]:
    return ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src), "-map", "0:v:0",
            "-vf", f"fps={fps:.6g},scale={size[0]}:{size[1]}:flags=bicubic,format=rgb24", "-f", "rawvideo",
            "-pix_fmt", "rgb24", "-"]


def _atempo(rate: float) -> str:
    from app.piece_speed import atempo_chain

    return atempo_chain(rate)


def _encode_args(src: Path, out: Path, *, mode: str, start: float, length: float, fps: float, factor: int,
                 size: tuple[int, int], audio: str, audio_streams: int, out_fps: float | None) -> list[str]:
    raw = ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}"]
    if mode == "highfps":
        args = ["ffmpeg", "-y", "-v", "error", *raw, "-r", f"{fps * factor:.6g}", "-i", "-",
                "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src), "-map", "0:v:0"]
        if audio_streams:
            args += ["-map", "1:a?", "-c:a", "flac"]
        return args + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p", str(out)]
    total = length * factor
    args = ["ffmpeg", "-y", "-v", "error", *raw, "-r", f"{fps:.6g}", "-i", "-"]
    audio_args: list[str] = ["-an"]
    if audio_streams and audio == "stretch":
        args += ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src)]
        audio_args = ["-map", "1:a:0", "-af", f"{_atempo(1.0 / factor)},apad=whole_dur={total:.3f}",
                      "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    elif audio_streams and audio == "keep":
        args += ["-ss", f"{start:.3f}", "-t", f"{total:.3f}", "-i", str(src)]
        audio_args = ["-map", "1:a:0", "-af", f"apad=whole_dur={total:.3f}", "-c:a", "aac", "-b:a", "192k",
                      "-ar", "48000"]
    vf = ["-vf", f"fps={out_fps:.6g}"] if out_fps and abs(out_fps - fps) > 1e-3 else []
    return args + ["-map", "0:v:0", *vf, *audio_args, "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
                   "-pix_fmt", "yuv420p", "-t", f"{total:.3f}", "-movflags", "+faststart", str(out)]


def _stop(proc: subprocess.Popen | None) -> None:
    """Остановить СВОЙ процесс ffmpeg (по объекту Popen, не по имени)."""
    if proc is None or proc.poll() is not None:
        return
    with contextlib.suppress(OSError):
        proc.kill()
    with contextlib.suppress(Exception):
        proc.wait(timeout=10)


def run_interpolation(src: Path, start: float, end: float, factor: int, out: Path, *, mode: str = "slowmo",
                      audio: str = "stretch", out_fps: float | None = None, max_side: int | None = MAX_SIDE,
                      deadline: Deadline | None = None, label: str = "",
                      opener: Callable[[str], Any] | None = None) -> dict:
    """Кусок ``src`` [start, end] → ``out`` с дорисованными кадрами. ``mode``: ``slowmo`` (замедленный файл) или
    ``highfps`` (реальное время, частота × factor, все дорожки звука — для рендера куска)."""
    src, out = Path(src), Path(out)
    if factor not in FACTORS:
        raise SlowmoError(f"factor — {', '.join(map(str, FACTORS))}")
    if audio not in AUDIO_MODES:
        raise SlowmoError(f"audio — {', '.join(AUDIO_MODES)}")
    info = probe_video(src)
    start = max(0.0, float(start))
    end = min(float(end), info["duration"]) if info["duration"] > 0 else float(end)
    length = end - start
    if length < 0.1:
        raise SlowmoError("кусок короче 0.1 с — проверь start/end")
    if length > MAX_SOURCE_SEC + 1e-6:
        raise SlowmoError(f"кусок {length:.1f} с — плавное слоу до {MAX_SOURCE_SEC:g} с исходника за раз")
    fps = info["fps"]
    size = out_size(info["width"], info["height"], max_side)
    frames = max(1, int(round(length * fps)))
    plan = estimate(frames, factor, *size)
    if plan["inferences"] > MAX_INFERENCES:
        raise SlowmoError(f"дорисовать {plan['inferences']} кадров — больше потолка {MAX_INFERENCES}: возьми кусок "
                          f"короче или factor меньше (≈ {plan['cpu_sec'] // 60} мин на CPU)")
    deadline = deadline or Deadline(what="плавное слоу")
    out.parent.mkdir(parents=True, exist_ok=True)
    stats: dict = {}
    with tempfile.TemporaryFile() as dec_err, tempfile.TemporaryFile() as enc_err:
        decoder = encoder = None
        try:
            with (opener or open_interpolator)(label) as interp:
                decoder = subprocess.Popen(_decode_args(src, start, length, fps, size), stdout=subprocess.PIPE,
                                           stderr=dec_err)
                encoder = subprocess.Popen(
                    _encode_args(src, out, mode=mode, start=start, length=length, fps=fps, factor=factor, size=size,
                                 audio=audio, audio_streams=info["audio_streams"], out_fps=out_fps),
                    stdin=subprocess.PIPE, stderr=enc_err)
                assert encoder.stdin is not None
                written = 0
                for frame in interpolate_stream(_read_frames(decoder, *size), factor, interp, deadline, stats):
                    encoder.stdin.write(frame.tobytes())
                    written += 1
                encoder.stdin.close()
                decoder.wait(timeout=60)
                code = encoder.wait(timeout=max(60.0, deadline.seconds - deadline.elapsed()))
            if code != 0 or not out.is_file():
                enc_err.seek(0)
                raise SlowmoError("ffmpeg не собрал файл: " + enc_err.read().decode("utf-8", "replace")[-300:])
            if written == 0:
                dec_err.seek(0)
                raise SlowmoError("из куска не прочиталось ни одного кадра: "
                                  + dec_err.read().decode("utf-8", "replace")[-200:])
        except BaseException:
            _stop(decoder)
            _stop(encoder)
            out.unlink(missing_ok=True)
            raise
    return {"path": str(out), "fps_in": fps, "factor": factor, "frames_in": frames, "frames_out": written,
            "drawn": stats.get("drawn", 0), "scene_cuts": stats.get("cuts", 0), "width": size[0], "height": size[1],
            "source_sec": round(length, 3), "seconds": round(deadline.elapsed(), 1),
            "duration": round(length if mode == "highfps" else length * factor, 3), "mode": mode, "audio": audio}


# --------------------------------------------------------------------------- #
# Рендер куска с smooth: кэш «высокой частоты»
# --------------------------------------------------------------------------- #


def cache_dir() -> Path:
    from app.settings import settings

    path = settings.data_dir / "media-cache" / "slowmo"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _prune(folder: Path) -> None:
    files = sorted(folder.glob("*.mkv"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[CACHE_FILES:]:
        with contextlib.suppress(OSError):
            old.unlink()


def highfps_cached(src: Path, start: float, end: float, factor: int, *, label: str = "") -> Path:
    src = Path(src)
    st = src.stat()
    key = hashlib.sha1(f"{src.resolve()}|{st.st_size}|{st.st_mtime_ns}|{start:.3f}|{end:.3f}|{factor}|{VERSION}"
                       .encode("utf-8")).hexdigest()[:24]
    folder = cache_dir()
    path = folder / f"{key}.mkv"
    if path.is_file() and path.stat().st_size > 0:
        with contextlib.suppress(OSError):
            path.touch()
        return path
    tmp = folder / f"{key}.part.mkv"
    run_interpolation(src, start, end, factor, tmp, mode="highfps", max_side=None, label=label)
    tmp.replace(path)
    _prune(folder)
    return path


def smooth_input(source: dict, segment: dict, out_fps: float) -> dict | None:
    """Вход куска с ``smooth`` для рендера: ``{path, start, end, base_fps, factor}`` или None — тогда кусок
    рендерится как раньше (повтор кадров). Ошибка модели не роняет рендер: в лог и повтор кадров."""
    from app.piece_speed import is_reversed, seg_speed

    speed = seg_speed(segment)
    if not segment.get("speed_smooth") or speed >= 1.0 or is_reversed(segment):
        return None
    src = Path(str(source.get("local_path") or ""))
    start, end = float(segment["start_sec"]), float(segment["end_sec"])
    try:
        info = probe_video(src)
        factor = plan_factor(info["fps"], out_fps, speed)
        if factor is None:
            return None
        if max(info["width"], info["height"]) > MAX_RENDER_SIDE or info["width"] % 2 or info["height"] % 2:
            _log.warning("плавное слоу: исходник %sx%s не подходит — повтор кадров", info["width"], info["height"])
            return None
        path = highfps_cached(src, start, end, factor, label=f"плавное слоу куска {segment.get('id')}")
    except Exception as exc:  # noqa: BLE001 - нет модели/долго — кусок как раньше, рендер не падает
        _log.warning("плавное слоу куска %s не вышло (%s) — повтор кадров", segment.get("id"), str(exc)[:200])
        return None
    return {"path": path, "start": 0.0, "end": end - start, "base_fps": round(out_fps / speed, 4), "factor": factor}
