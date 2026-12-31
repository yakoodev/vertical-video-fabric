"""Рендер ведущей на компьютере с Blender: задание очереди (kind ``presenter``) → WebM VP9 с альфой.

Зовёт хост-воркер (tools/render_worker.py), можно руками::

    python tools/presenter/render.py --job job.json --out hero.webm [--pack ПАПКА] [--blender ПУТЬ] [--processes 2]

Только стандартная библиотека: на ноуте-воркере стоит голый Python. Модель и текстуры в git не лежат — это «пак»
(``PRESENTER_PACK``, по умолчанию ``D:/vvf-offload/presenter/pack``): ``hero_v.blend`` и рядом ``ptex/*.png``.
Кадры — в папке задания, готовые не перерисовываются: упал или выключили — повтор дорисует остальное.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
SCRIPTS = ("blender_hero.py", "hero_rig.py", "hero_stage.py")
DEFAULT_PACK = "D:/vvf-offload/presenter/pack"
DEFAULT_BLENDER = ("D:/vvf-offload/tools/blender/blender-5.3-portable/blender-5.3.0-windows-x64/blender.exe",)
TEXTURES = ("03", "11", "13", "14", "15", "16", "18", "19", "20", "21", "22", "23")
TIMEOUT_SEC = 4 * 3600
CRF = 22


class PresenterError(RuntimeError):
    pass


class Stopped(PresenterError):
    """Задание отменили — кадры остаются, ошибки в сервис не слать."""


def find_pack(explicit: str | Path | None = None) -> Path:
    """Папка с моделью; нет файла — понятная ошибка, чего и откуда не хватает."""
    root = Path(explicit or os.environ.get("PRESENTER_PACK") or DEFAULT_PACK)
    missing = [name for name in ("hero_v.blend", *(f"ptex/{t}.png" for t in TEXTURES)) if not (root / name).is_file()]
    if missing:
        raise PresenterError(f"нет модели ведущей: в {root} не хватает {', '.join(missing[:4])}"
                             f"{' …' if len(missing) > 4 else ''} — PRESENTER_PACK или --presenter-pack, что внутри: "
                             "docs/presenter.md")
    return root


def find_blender(explicit: str | Path | None = None) -> str:
    """Blender 5.3 (сцена сохранена им, 4.5 её не откроет)."""
    for path in (explicit, os.environ.get("PRESENTER_BLENDER"), *DEFAULT_BLENDER):
        if path and Path(path).is_file():
            return str(path)
    raise PresenterError("нет Blender 5.3 для ведущей — PRESENTER_BLENDER или --presenter-blender")


def spans(total: int, step: int, processes: int) -> list[tuple[int, int]]:
    """Кадры ``0…total`` → куски процессам; начало куска кратно шагу."""
    count = (total + step - 1) // step
    processes = max(1, min(processes, count // 40 or 1))
    edges = [round(count * k / processes) * step for k in range(processes)] + [total]
    return [(a, b) for a, b in zip(edges, edges[1:]) if b > a]


def _stamp(cues: dict, pack: Path) -> str:
    """Отпечаток того, что рисуем: другое задание, сцена или код — другая папка кадров."""
    h = hashlib.sha256(json.dumps(cues, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    for path in (*(HERE / s for s in SCRIPTS), pack / "hero_v.blend"):
        h.update(path.read_bytes())
    return h.hexdigest()[:16]


_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _draw(cmds: list[list[str]], logs: list[Path], on_frame: Callable[[int], Any], should_stop: Callable[[], bool]) -> None:
    """Процессы Blender рядом; прогресс — сумма готовых кадров. Отмена, лимит или падение одного — останавливаем только свои."""
    done = [0] * len(cmds)
    procs: list[subprocess.Popen] = []

    def read(i: int, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        with logs[i].open("w", encoding="utf-8", errors="replace") as log:
            for line in proc.stdout:
                log.write(line)
                log.flush()
                if line.startswith("PROGRESS "):
                    done[i] = int(line.split()[1])

    readers = []
    deadline = time.time() + TIMEOUT_SEC
    try:
        for i, cmd in enumerate(cmds):
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                    text=True, encoding="utf-8", errors="replace", creationflags=_FLAGS)
            procs.append(proc)
            readers.append(threading.Thread(target=read, args=(i, proc), daemon=True))
            readers[-1].start()
        while any(p.poll() is None for p in procs):
            time.sleep(0.5)
            on_frame(sum(done))
            if should_stop():
                raise Stopped("рендер остановлен (задание отменено) — готовые кадры остались")
            if time.time() > deadline:
                raise PresenterError("рендер дольше лимита — остановлен, повтор продолжит с готовых кадров")
            if any(p.poll() not in (None, 0) for p in procs):
                break
    finally:
        for proc in procs:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
        for th in readers:
            th.join(timeout=10)
    for proc, log in zip(procs, logs):
        # Ошибка Python в -P скрипте не меняет код выхода Blender — недостающие кадры ловит render().
        if proc.returncode not in (0, None):
            raise PresenterError(f"Blender упал (код {proc.returncode}): {_tail(log)}")
    on_frame(sum(done))


def _tail(log: Path) -> str:
    lines = [x for x in log.read_text("utf-8", errors="replace").splitlines() if x.strip() and "Saved:" not in x]
    return " | ".join(lines[-6:])[-700:]


def encode(files: list[Path], out: Path, *, fps: int, step: int, ffmpeg: str = "ffmpeg") -> None:
    """PNG с альфой → WebM VP9 с альфой, ``fps`` к/с (кадры «на двойках» повторяются) — формат слоя video сервиса."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f"part-{out.name}")
    log = out.with_suffix(".ffmpeg.log")
    cmd = [ffmpeg, "-y", "-v", "error", "-f", "image2pipe", "-framerate", f"{fps}/{step}", "-c:v", "png", "-i", "-",
           "-an", "-r", str(fps), "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", str(CRF), "-row-mt", "1",
           "-deadline", "good", "-cpu-used", "4", "-auto-alt-ref", "0", "-metadata:s:v:0", "alpha_mode=1", str(tmp)]
    with log.open("wb") as err:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=err, creationflags=_FLAGS)
        assert proc.stdin is not None
        try:
            for path in files:
                proc.stdin.write(path.read_bytes())
            proc.stdin.close()
        except OSError:
            pass  # ffmpeg закрылся сам — причина в его логе
        code = proc.wait(timeout=TIMEOUT_SEC)
    if code != 0 or not tmp.is_file() or tmp.stat().st_size < 500:
        raise PresenterError("ffmpeg не собрал WebM: " + log.read_text("utf-8", errors="replace")[-400:])
    os.replace(tmp, out)
    log.unlink(missing_ok=True)


def render(payload: dict, out: Path | str, work: Path | str, *, pack: str | Path | None = None,
           blender: str | Path | None = None, ffmpeg: str = "ffmpeg", processes: int = 2,
           progress: Callable[[float, str], Any] = lambda p, note: None,
           should_stop: Callable[[], bool] = lambda: False) -> dict:
    """Задание ``{cues, frames, fps, step}`` → ``out`` (WebM с альфой). → ``{frames, rendered, cached, seconds}``."""
    pack_dir, exe = find_pack(pack), find_blender(blender)
    cues, total = payload["cues"], int(payload["frames"])
    fps, step = int(payload.get("fps") or 30), int(payload.get("step") or 2)
    if fps != 30 or step not in (1, 2) or total < 1:
        raise PresenterError(f"странное задание: fps {fps}, step {step}, кадров {total}")
    t0 = time.time()
    work = Path(work)
    frames = work / f"frames-{_stamp(cues, pack_dir)}"
    frames.mkdir(parents=True, exist_ok=True)
    (work / "cues.json").write_text(json.dumps(cues, ensure_ascii=False), "utf-8")
    files = [frames / f"{f:05d}.png" for f in range(0, total, step)]
    cached = sum(_ready(p) for p in files)
    if cached < len(files):
        parts = spans(total, step, processes)
        progress(0.01, f"сцена Blender: {len(files) - cached} кадров, процессов {len(parts)}")
        cmds = [[exe, "-b", "--factory-startup", "--python-exit-code", "3", "-P", str(HERE / "blender_hero.py"), "--",
                 "--cues", str(work / "cues.json"), "--scene", str(pack_dir / "hero_v.blend"), "--out", str(frames),
                 "--from", str(a), "--to", str(b), "--step", str(step)] for a, b in parts]
        logs = [work / f"blender-{i}.log" for i in range(len(cmds))]
        _draw(cmds, logs, lambda n: progress(0.02 + 0.93 * n / len(files), f"кадр {n}/{len(files)}"), should_stop)
        lost = [p.name for p in files if not _ready(p)]
        if lost:
            raise PresenterError(f"Blender не дорисовал {len(lost)} кадров ({lost[0]}…): {_tail(logs[0])}")
    progress(0.96, "сборка WebM с прозрачностью")
    out = Path(out)
    encode(files, out, fps=fps, step=step, ffmpeg=ffmpeg)
    return {"frames": total, "rendered": len(files) - cached, "cached": cached, "size": cues.get("size"),
            "seconds": round(time.time() - t0, 1), "bytes": out.stat().st_size}


def _ready(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 1000


def clean(work: Path | str) -> None:
    """Сдали результат — кадры задания (сотни МБ) больше не нужны."""
    for path in Path(work).glob("frames-*"):
        shutil.rmtree(path, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Ведущая: задание JSON → WebM с альфой")
    ap.add_argument("--job", required=True, help="JSON {cues, frames, fps, step} (или строка очереди с payload)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--work")
    ap.add_argument("--pack")
    ap.add_argument("--blender")
    ap.add_argument("--ffmpeg", default="ffmpeg")
    ap.add_argument("--processes", type=int, default=2)
    args = ap.parse_args(argv)
    job = json.loads(Path(args.job).read_text("utf-8"))
    try:
        info = render(job.get("payload") or job, args.out, args.work or Path(args.out).with_suffix(".work"), pack=args.pack,
                      blender=args.blender, ffmpeg=args.ffmpeg, processes=args.processes,
                      progress=lambda p, note: print(f"{p * 100:5.1f}% {note}", flush=True))
    except PresenterError as exc:
        print(f"ошибка: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(info, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
