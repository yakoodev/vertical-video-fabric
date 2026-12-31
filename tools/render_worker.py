"""Хост-воркер 3D-рендера: берёт у сервиса задания, рендерит Blender'ом на этом компьютере, отдаёт видео.

Роды заданий (``--kinds``): ``series3d`` — 3D-серии (задание с ``render_backend: threejs``: Blender только ставит позы,
кадры рисует three.js в headless Chromium на GPU, нужен node; ``--backends blender`` — такие не брать), ``music_video`` —
«клип на песню» (tools/music_video/remote.py), ``presenter`` — ведущая (tools/presenter/render.py, webm с альфой).

В Docker сервиса нет GPU и Blender — поэтому рендер идёт здесь (Windows-хост, RTX). Сервис ставит задание,
воркер забирает его, шлёт пульс с процентом (в UI: «рендер на компьютере… N%»), кадры кладёт в свой кэш
(упал/выключили — следующий запуск дорисует), склеивает и загружает видео.

    python tools/render_worker.py --server http://localhost:8088 [--token-file %TEMP%\\vvtok.txt]
        [--work D:/vvf-offload/render3d] [--name pc] [--kinds series3d,presenter] [--poll 10] [--once]

Токен — тот же Bearer, что у MCP (``--token``/``--token-file``/``VVF_TOKEN``); в репозиторий не кладём. Ноут ходит через
шлюз (tools/render_gateway.py), токена у него нет. Хватает стандартной библиотеки Python (кроме ``music_video``).
Нужны: Blender 4.5 LTS (``BLENDER_BIN`` или portable в D:/vvf-offload/tools/blender) и паки ``kaykit-adventurers``,
``kaykit-animations`` (``tools/fetch_packs.py``) — сериям; Blender 5.3 и папка с моделью — ведущей (docs/presenter.md); ffmpeg.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import socket
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from render_http import Http  # noqa: E402

DEFAULT_TOKEN_FILE = Path(os.environ.get("TEMP", "/tmp")) / "vvtok.txt"
KINDS = ("series3d", "music_video", "presenter")
MIME = {".webm": "video/webm"}
ALREADY = 3  # код выхода: в этой папке воркер уже работает


class Api:
    """Тонкий клиент ручек ``/api/render3d/*``."""

    def __init__(self, server: str, token: str, timeout: float = 60.0, kinds: tuple[str, ...] = KINDS,
                 backends: tuple[str, ...] = ()) -> None:
        self.http = Http(server, token, timeout)
        self.kinds, self.backends = kinds, backends

    def claim(self, worker: str, info: dict) -> dict | None:
        return self.http.post_json("/api/render3d/claim", {"worker": worker, "info": info, "kinds": list(self.kinds),
                                                           "backends": list(self.backends)}).get("job")

    def download(self, path: str, dest: Path) -> None:
        """Файл сервиса (архив задания «клип на песню») — на диск, частями."""
        self.http.download(path, dest)

    def heartbeat(self, job_id: int, worker: str, progress: float | None, note: str = "") -> dict:
        return self.http.post_json(f"/api/render3d/jobs/{job_id}/heartbeat",
                                   {"worker": worker, "progress": progress, "note": note})

    def complete(self, job_id: int, worker: str, video: Path, result: dict) -> dict:
        """Загрузить готовое; сеть мигнула — ещё две попытки (рендер дороже загрузки)."""
        for left in (2, 1, 0):
            try:
                return self.http.post_file(f"/api/render3d/jobs/{job_id}/complete", video,
                                           MIME.get(video.suffix, "video/mp4"),
                                           {"worker": worker, "result": json.dumps(result, ensure_ascii=False)})
            except OSError as exc:
                if not left:
                    raise
                print(f"загрузка оборвалась ({exc}) — ещё раз", flush=True)
                time.sleep(5)
        raise AssertionError("не доходит")

    def fail(self, job_id: int, worker: str, error: str, retry: bool = False) -> dict:
        return self.http.post_json(f"/api/render3d/jobs/{job_id}/fail", {"worker": worker, "error": error, "retry": retry})


class Pulse:
    """Пульс в фоне (и пока Blender строит сцену): последний процент, не чаще раза в ``every`` с; задание отменили —
    ``stop`` = True. ``quit`` — воркер просят остановиться (файл ``--stop-file``)."""

    def __init__(self, api: Api, job_id: int, worker: str, every: float = 8.0,
                 quit: Callable[[], bool] = lambda: False) -> None:  # noqa: A002
        self.api, self.job_id, self.worker, self.every, self.quit = api, job_id, worker, every, quit
        self.progress, self.note = 0.0, "сцена Blender"
        self.stop = False
        self._sent = 0.0
        self._done = threading.Event()
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def update(self, progress: float, note: str) -> None:
        self.progress, self.note = progress, note
        if time.time() - self._sent >= self.every:
            self._send()

    def should_stop(self) -> bool:
        return self.stop or self.quit()

    def _send(self) -> None:
        self._sent = time.time()
        try:
            r = self.api.heartbeat(self.job_id, self.worker, self.progress, self.note)
            if r.get("stop"):
                self.stop = True
        except Exception as exc:  # noqa: BLE001 - сеть мигнула — следующий пульс
            print(f"пульс не ушёл: {exc}", flush=True)

    def _loop(self) -> None:
        while not self._done.wait(self.every):
            if time.time() - self._sent >= self.every:
                self._send()

    def close(self) -> None:
        self._done.set()


def localize_photos(api: Any, payload: dict, cache: Path) -> dict:
    """Фото переписки (``photo_assets``: ключ → id ассета) — файлы сервиса, здесь их нет: скачать в ``cache/photos``
    (имя по id — хэш кадров между запусками тот же) и подставить путь в ``photos``. Файл уже есть — как есть."""
    ids = payload.get("photo_assets") or {}
    if not ids:
        return payload
    photos = dict(payload.get("photos") or {})
    folder = cache / "photos"
    folder.mkdir(parents=True, exist_ok=True)
    for key, aid in ids.items():
        cur = photos.get(key)
        if cur and Path(cur).is_file():
            continue
        dest = folder / f"asset-{int(aid)}{Path(str(cur or '')).suffix or '.png'}"
        if not dest.is_file():
            api.download(f"/media/montage-assets/{int(aid)}", dest)
        photos[key] = str(dest)
    payload["photos"] = photos
    return payload


# --------------------------------------------------------------------------- роды заданий: (видео, что записать в результат)

Progress = Callable[[float, str], Any]


def render_music_video(api: Api, job: dict, opts: argparse.Namespace, pulse: Pulse, show: Progress) -> tuple[Path, dict]:
    """«Клип на песню»: архив задания → кадры Blender → mp4 (tools/music_video/remote.py)."""
    sys.path.insert(0, str(ROOT / "tools" / "music_video"))
    import remote as MV  # noqa: E402 - модуль инструмента клипа на песню

    from app import series3d_blender as SB

    payload = job["payload"]
    out = opts.work / f"mv-{payload.get('mv_job')}-job-{int(job['id'])}"
    video = MV.render_bundle(api.download, payload, out, SB.find_blender() or "", progress=show,
                             should_stop=pulse.should_stop)
    return video, {"frames": payload.get("nf")}


def render_series(api: Api, job: dict, opts: argparse.Namespace, pulse: Pulse, show: Progress) -> tuple[Path, dict]:
    from app import series3d_blender as SB

    payload, work = job["payload"], opts.work / f"job-{int(job['id'])}"
    localize_photos(api, payload, opts.cache)
    info = SB.render_local(payload, work / "series.mp4", work=work, cache=opts.cache, progress=show,
                           should_stop=pulse.should_stop)
    return work / "series.mp4", {k: info.get(k) for k in ("seconds", "frames", "rendered", "cached", "chunks", "backend")}


def render_presenter(api: Api, job: dict, opts: argparse.Namespace, pulse: Pulse, show: Progress) -> tuple[Path, dict]:
    from presenter import render as PR

    # Папка — по ключу задания: упавшее и заказанное заново (новый номер) дорисует, а не начнёт с начала.
    work = opts.work / f"presenter-{str(job.get('key') or job['id']).rpartition(':')[2]}"
    info = PR.render(job["payload"], work / "presenter.webm", work, pack=opts.presenter_pack, blender=opts.presenter_blender,
                     processes=opts.presenter_processes, progress=show, should_stop=pulse.should_stop)
    return work / "presenter.webm", info


RENDERERS = {"music_video": render_music_video, "series3d": render_series, "presenter": render_presenter}


def run_job(api: Api, job: dict, worker: str, opts: argparse.Namespace) -> dict:
    """Задание целиком: рендер, загрузка, а любое падение — ошибкой в сервис; воркер живёт дальше."""
    jid, kind = int(job["id"]), job.get("kind") or "series3d"
    pulse = Pulse(api, jid, worker, quit=opts.quit)

    said = [0.0]

    def show(p: float, note: str) -> None:
        pulse.update(p, note)
        if time.time() - said[0] >= 5:
            said[0] = time.time()
            print(f"  {p * 100:5.1f}% {note}", flush=True)

    t0 = time.time()
    try:
        print(f"задание {jid} ({kind}): {job.get('title') or ''}", flush=True)
        video, info = RENDERERS[kind](api, job, opts, pulse, show)
        pulse.update(1.0, "загрузка видео")
        result = {**info, "worker": worker, "wall_sec": round(time.time() - t0, 1)}
        api.complete(jid, worker, video, result)
        if kind == "presenter":
            from presenter import render as PR

            PR.clean(video.parent)
        print(f"задание {jid} готово за {result['wall_sec']} с", flush=True)
        return result
    except Exception as exc:  # noqa: BLE001 - любое падение — в сервис
        err = f"{type(exc).__name__}: {exc}"
        if pulse.quit():
            err = "воркер остановили — кадры остались, задание вернулось в очередь"
        print(f"задание {jid} не закончено: {err}\n{traceback.format_exc()[-1500:]}", flush=True)
        if not pulse.stop:
            retry = pulse.quit() or isinstance(exc, OSError) or (type(exc).__name__ in ("RenderError", "PresenterError")
                                                                  and "отменено" not in err)
            try:
                api.fail(jid, worker, err[:1800], retry=retry)
            except Exception as exc2:  # noqa: BLE001
                print(f"не сообщил об ошибке: {exc2}", flush=True)
        return {"error": err}
    finally:
        pulse.close()


# --------------------------------------------------------------------------- запуск


def _token(args: argparse.Namespace) -> str:
    if args.no_token:
        return ""
    if args.token:
        return args.token.strip()
    if os.environ.get("VVF_TOKEN"):
        return os.environ["VVF_TOKEN"].strip()
    path = Path(args.token_file) if args.token_file else DEFAULT_TOKEN_FILE
    return path.read_text("utf-8").strip() if path.is_file() else ""


def missing(kind: str, args: argparse.Namespace) -> str:
    """Чего не хватает здесь, чтобы брать задания этого рода; пусто — всё есть."""
    if kind == "presenter":
        from presenter import render as PR

        try:
            PR.find_pack(args.presenter_pack)
            PR.find_blender(args.presenter_blender)
        except PR.PresenterError as exc:
            return str(exc)
        return ""
    from app import series3d_blender as SB

    if not SB.find_blender():
        return "нет Blender: задай BLENDER_BIN (portable 4.5 LTS с blender.org)"
    if kind == "series3d" and not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        return "нет ffmpeg и ffprobe в PATH (--path ПАПКА)"
    if kind == "series3d" and not (SB.packs_root() / "kaykit-adventurers" / "Rogue_Hooded.glb").is_file():
        return f"в {SB.packs_root()} нет моделей героя: python tools/fetch_packs.py или MOTION_PACKS_DIR"
    return ""


def choose_kinds(args: argparse.Namespace) -> tuple[tuple[str, ...], list[str]]:
    """→ (что берём, чего не хватает — тогда не стартуем). ``--kinds`` — ровно эти; без него — всё, что получится."""
    asked = tuple(k.strip() for k in (args.kinds or "").split(",") if k.strip())
    unknown = [k for k in asked if k not in KINDS]
    if unknown:
        return (), [f"--kinds: не знаю {', '.join(unknown)} — есть {', '.join(KINDS)}"]
    lacks = {k: missing(k, args) for k in asked or KINDS}
    if asked:
        return asked, [f"{k}: {why}" for k, why in lacks.items() if why]
    ready = tuple(k for k, why in lacks.items() if not why)
    skipped = [f"{k}: {why}" for k, why in lacks.items() if why]
    if ready and skipped:
        print("не беру — " + "; ".join(skipped), flush=True)
    return ready, [] if ready else skipped


def only_one(path: Path) -> Any:
    """Замок на рабочую папку: второй воркер в ней рисовал бы те же кадры. None — занято; отпускает система при выходе."""
    fh = path.open("a+")
    try:
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    return fh


def low_priority() -> None:
    """Приоритет «ниже обычного» — себе и всем, кого запустим (Blender, ffmpeg наследуют): ноутом можно пользоваться."""
    if os.name == "nt":
        import ctypes

        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.SetPriorityClass(ctypes.c_void_p(kernel.GetCurrentProcess()), 0x4000)
    else:
        os.nice(5)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Хост-воркер 3D-рендера (Blender) для сервиса")
    ap.add_argument("--server", default=os.environ.get("VVF_SERVER", "http://localhost:8088"))
    ap.add_argument("--token")
    ap.add_argument("--token-file")
    ap.add_argument("--no-token", action="store_true", help="через шлюз tools/render_gateway.py: токен подставляет он")
    ap.add_argument("--name", default=os.environ.get("RENDER_WORKER_NAME") or socket.gethostname())
    ap.add_argument("--work", type=Path, default=Path(os.environ.get("RENDER_WORKER_DIR", "D:/vvf-offload/render3d")))
    ap.add_argument("--poll", type=float, default=10.0)
    ap.add_argument("--once", action="store_true", help="одно задание (или выйти, если очереди нет)")
    ap.add_argument("--kinds", help=f"какие задания брать, через запятую: {', '.join(KINDS)} (по умолчанию — все, "
                                    "для которых здесь есть Blender и модель)")
    ap.add_argument("--backends", help="чем рисовать 3D-серии: blender, threejs (по умолчанию — любые)")
    ap.add_argument("--presenter-pack", help="папка с моделью ведущей (PRESENTER_PACK)")
    ap.add_argument("--presenter-blender", help="Blender 5.3 для ведущей (PRESENTER_BLENDER)")
    ap.add_argument("--presenter-processes", type=int, default=2, help="процессов Blender на ведущую (по ~1 ГБ видеопамяти)")
    ap.add_argument("--path", help="папка с ffmpeg — в начало PATH")
    ap.add_argument("--low-priority", action="store_true", help="приоритет ниже обычного себе и Blender'у")
    ap.add_argument("--stop-file", type=Path, help="появился этот файл — остановиться (и посреди задания)")
    ap.add_argument("--quit-offline", type=float, default=0, metavar="МИН",
                    help="сервис недоступен столько минут — выйти (ноут: туннель закрыли)")
    args = ap.parse_args(argv)
    args.work = args.work.resolve()
    args.work.mkdir(parents=True, exist_ok=True)
    lock = only_one(args.work / "worker.lock")
    if lock is None:
        print(f"в папке {args.work} воркер уже работает", file=sys.stderr)
        return ALREADY
    if args.path:
        os.environ["PATH"] = os.path.abspath(args.path) + os.pathsep + os.environ.get("PATH", "")
    if args.low_priority:
        low_priority()
    args.quit = lambda: bool(args.stop_file and args.stop_file.exists())
    kinds, lacks = choose_kinds(args)
    if lacks:
        print("\n".join(lacks), file=sys.stderr)
        return 2
    backends = tuple(b.strip() for b in (args.backends or "").split(",") if b.strip())
    api = Api(args.server, _token(args), kinds=kinds, backends=backends)
    args.cache = args.work / "cache"
    args.cache.mkdir(parents=True, exist_ok=True)
    info = {"host": platform.node(), "python": platform.python_version(), "pid": os.getpid()}
    print(f"воркер {args.name}: {args.server}, берёт {', '.join(kinds)}, папка {args.work}", flush=True)
    silent, seen = False, time.time()
    while not args.quit():
        try:
            job = api.claim(args.name, info)
            silent, seen = False, time.time()
        except Exception as exc:  # noqa: BLE001 - сервис недоступен — подождать
            if not silent:
                print(f"сервис недоступен: {exc}", flush=True)
            silent, job = True, None
            if args.once:
                return 1
            if args.quit_offline and time.time() - seen > args.quit_offline * 60:
                print("сервис давно недоступен — выхожу", flush=True)
                return 0
        if job:
            run_job(api, job, args.name, args)
            seen = time.time()
            if args.once:
                return 0
            continue
        if args.once:
            print("очередь пуста", flush=True)
            return 0
        until = time.time() + args.poll
        while time.time() < until and not args.quit():
            time.sleep(min(1.0, args.poll))
    print("остановлен", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
