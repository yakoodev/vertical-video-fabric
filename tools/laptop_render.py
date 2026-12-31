"""Ноут рисует 3D для сервиса: одна команда поднимает шлюз, туннель и воркер на ноуте, одна — всё останавливает.

    python tools/laptop_render.py sync     # разложить на ноуте код, модель, Blender (один раз и после обновлений)
    python tools/laptop_render.py start    # запустить в фоне
    python tools/laptop_render.py status
    python tools/laptop_render.py stop     # текущее задание вернётся в очередь, готовые кадры на ноуте останутся

Запускать на главном компьютере. Как устроено: здесь живёт шлюз (tools/render_gateway.py, 127.0.0.1, токен сервиса
только тут), ssh пробрасывает его на ноут (``-R 127.0.0.1:18088``), по второму ssh там идёт tools/render_worker.py с
приоритетом ниже обычного. Связь пропала — поднимаем снова; воркер на ноуте дорисует начатое. На ноуте всё — в одной папке
``C:\\vvf_worker``; служб, автозапуска, задач планировщика и настроек сети не трогаем.

Настройки — переменные: ``LAPTOP_SSH`` (имя узла ssh, ``laptop``), ``LAPTOP_DIR`` (``C:\\vvf_worker``), ``LAPTOP_PYTHON``,
``LAPTOP_KINDS`` (``presenter,series3d``), ``VVF_SERVER``, ``VVF_TOKEN_FILE``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from render_gateway import DEFAULT_TOKEN_FILE, Gateway, Refused  # noqa: E402

HOST = os.environ.get("LAPTOP_SSH", "laptop")
FAR = os.environ.get("LAPTOP_DIR", r"C:\vvf_worker")
FAR_PYTHON = os.environ.get("LAPTOP_PYTHON", "py -3")
KINDS = os.environ.get("LAPTOP_KINDS", "presenter,series3d")
FAR_PORT = 18088
SERVICE = os.environ.get("VVF_SERVER", "http://localhost:8088")
TOKEN_FILE = os.environ.get("VVF_TOKEN_FILE", str(DEFAULT_TOKEN_FILE))
HERE = Path(os.environ.get("LAPTOP_RENDER_DIR", "D:/vvf-offload/presenter/laptop"))
STATE, STOP, LOG = HERE / "state.json", HERE / "STOP", HERE / "laptop_render.log"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4"]
RETRY_SEC = 20
SETTLE_SEC = 5
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Что лежит на ноуте. Код — каждый sync; тяжёлое — если там ещё нет: (папка на ноуте, файл-признак, откуда, что внутри).
CODE = ("app/*.py", "tools/render_worker.py", "tools/render_http.py", "tools/presenter/*.py", "tools/blender/*.py")
OFFLOAD = Path(os.environ.get("VVF_OFFLOAD", "D:/vvf-offload"))
PACKS = Path(os.environ.get("MOTION_PACKS_DIR", OFFLOAD / "packs3d"))
HEAVY = (
    ("blender-5.3", "blender.exe", OFFLOAD / "tools/blender/blender-5.3-portable/blender-5.3.0-windows-x64", ("presenter",)),
    ("blender-4.5", "blender.exe", OFFLOAD / "tools/blender/blender-4.5.15-windows-x64", ("series3d",)),
    (r"packs\kaykit-adventurers", "Rogue_Hooded.glb", PACKS / "kaykit-adventurers", ("series3d",)),
    (r"packs\kaykit-animations", "Rig_Medium_General.glb", PACKS / "kaykit-animations", ("series3d",)),
    (r"packs\kenney-furniture", "wall.glb", PACKS / "kenney-furniture", ("series3d",)),
)


def kinds() -> list[str]:
    return [k.strip() for k in KINDS.split(",") if k.strip()]


def worker_cmd() -> str:
    """``worker.cmd`` на ноуте: журнал — в файл, чтобы обрыв ssh не ронял воркер посреди кадра."""
    return "\r\n".join([
        "@echo off", f'cd /d "{FAR}"', "set PYTHONUTF8=1", f"set BLENDER_BIN={FAR}\\blender-4.5\\blender.exe",
        f"set MOTION_PACKS_DIR={FAR}\\packs",
        f"{FAR_PYTHON} -u code\\tools\\render_worker.py --server http://127.0.0.1:{FAR_PORT} --no-token --name laptop "
        f'--work work --kinds {",".join(kinds())} --backends blender --presenter-pack "{FAR}\\pack" '
        f'--presenter-blender "{FAR}\\blender-5.3\\blender.exe" --path bin --low-priority --stop-file STOP --quit-offline 10 '
        ">> worker.log 2>&1", ""])


def far(cmd: str, timeout: float = 60, **kw: Any) -> subprocess.CompletedProcess:
    """Команда cmd на ноуте."""
    kw.setdefault("stdin", subprocess.DEVNULL)
    return subprocess.run([*SSH, HOST, cmd], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                          creationflags=NO_WINDOW, **kw)


def far_has(path: str) -> bool:
    return b"yes" in far(f'if exist "{FAR}\\{path}" echo yes').stdout


def _why(p: subprocess.CompletedProcess) -> str:
    text = (p.stderr or b"").decode("cp866", "replace")
    return " ".join(x for x in text.splitlines() if x.strip() and not x.startswith("**"))[-300:]


# --------------------------------------------------------------------------- sync


def unpack_cmd(folder: str) -> str:
    """Скобки обязательны: без них «& tar» относится к if и у готовой папки не выполняется — код бы не обновлялся."""
    return f'(if not exist "{folder}" mkdir "{folder}") & tar -xf - -C "{folder}"'


def send(files: list[tuple[Path, str]], folder: str) -> None:
    """Файлы → папка ноута одним потоком tar (tar есть в Windows)."""
    p = subprocess.Popen([*SSH, HOST, unpack_cmd(f"{FAR}\\{folder}")],
                         stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    assert p.stdin is not None and p.stderr is not None
    try:
        with tarfile.open(fileobj=p.stdin, mode="w|") as tar:
            for path, name in files:
                tar.add(path, name, recursive=False)
        p.stdin.close()
    except OSError:
        pass  # причина — в ответе ssh
    err = p.stderr.read()
    if p.wait() != 0:
        raise RuntimeError(f"не скопировалось в {FAR}\\{folder}: "
                           + _why(subprocess.CompletedProcess([], p.returncode, b"", err)))


def code_stamp(files: list[tuple[Path, str]]) -> str:
    h = hashlib.sha256()
    for path, name in files:
        h.update(name.encode() + b"\0" + path.read_bytes())
    return h.hexdigest()[:12]


def tree(root: Path) -> list[tuple[Path, str]]:
    return [(p, p.relative_to(root).as_posix()) for p in sorted(root.rglob("*")) if p.is_file()]


def sync() -> int:
    from presenter import render as PR

    ssh_ok = far("ver")
    if ssh_ok.returncode != 0:
        print(f"ноут не отвечает по ssh ({HOST}): {_why(ssh_ok)}", file=sys.stderr)
        return 1
    code = [(p, p.relative_to(ROOT).as_posix()) for pattern in CODE for p in sorted(ROOT.glob(pattern))]
    send(code, "code")
    cmd = HERE / "worker.cmd"
    HERE.mkdir(parents=True, exist_ok=True)
    cmd.write_bytes(worker_cmd().encode("ascii"))
    send([(cmd, "worker.cmd")], ".")
    stamp = code_stamp(code)
    note = HERE / "code.txt"
    note.write_text(stamp, "ascii")
    send([(note, "code.txt")], "code")
    if stamp.encode() not in far(f'type "{FAR}\\code\\code.txt"').stdout or not far_has("worker.cmd"):
        print(f"код на ноуте не обновился ({FAR}\\code)", file=sys.stderr)
        return 1
    print(f"код: {len(code)} файлов, версия {stamp}")
    if "presenter" in kinds():
        pack = PR.find_pack()
        send([(pack / n, n) for n in ("hero_v.blend", *(f"ptex/{t}.png" for t in PR.TEXTURES))], "pack")
        print("модель ведущей: ок")
    lacks = []
    for folder, mark, src, need in HEAVY:
        if not set(need) & set(kinds()) or far_has(f"{folder}\\{mark}"):
            continue
        if not (src / mark).is_file():
            lacks.append(f"{folder}: нет {src}")
            continue
        print(f"{folder}: копирую из {src} …", flush=True)
        tmp = f"{folder}.part"
        send(tree(src), tmp)
        done = far(f'ren "{FAR}\\{tmp}" "{Path(folder.replace(chr(92), "/")).name}"')
        if done.returncode != 0:
            lacks.append(f"{folder}: {_why(done)}")
    for name in ("ffmpeg", "ffprobe"):  # ffprobe — проверке готовой 3D-серии
        if far_has(f"bin\\{name}.exe"):
            continue
        here = shutil.which(name)
        if here:
            print(f"bin: копирую {name} …", flush=True)
            send([(Path(here).resolve(), f"{name}.exe")], "bin")
        else:
            lacks.append(f"bin\\{name}.exe (сборка с libvpx-vp9 и libx264)")
    if far(f'cd /d "{FAR}" & {FAR_PYTHON} -c "import sys; sys.exit(sys.version_info < (3, 9))"').returncode != 0:
        lacks.append(f"Python 3.9+: «{FAR_PYTHON}» на ноуте не запустился (LAPTOP_PYTHON)")
    if state():
        print("воркер сейчас работает со старым кодом — перезапусти: stop, start")
    print("\n".join(["чего не хватает:", *lacks]) if lacks else "на ноуте всё есть — можно start")
    return 1 if lacks else 0


# --------------------------------------------------------------------------- фоновый процесс


class Link:
    """ssh, который должен жить: умер — поднимаем снова через ``RETRY_SEC``."""

    def __init__(self, name: str, args: list[str], quiet: tuple[int, ...] = ()) -> None:
        self.name, self.args, self.quiet = name, args, quiet
        self.proc: subprocess.Popen | None = None
        self.next = self.since = 0.0

    def tick(self) -> None:
        if self.proc is not None and (code := self.proc.poll()) is not None:
            if code not in self.quiet:
                say(f"{self.name}: ssh закрылся (код {code}) — подниму снова")
            self.proc, self.next = None, time.time() + RETRY_SEC
        if self.proc is None and time.time() >= self.next:
            self.since = time.time()
            self.proc = subprocess.Popen([*SSH, *self.args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)

    @property
    def up(self) -> bool:
        """Живёт дольше ``SETTLE_SEC``: до этого ssh ещё может вернуться с отказом."""
        return self.alive and time.time() - self.since > SETTLE_SEC

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def close(self) -> None:
        if self.alive:
            assert self.proc is not None
            self.proc.terminate()
            self.proc.wait(timeout=15)


_say_lock = threading.Lock()


def say(line: str) -> None:
    with _say_lock:
        print(f"{time.strftime('%d.%m %H:%M:%S')} {line}", flush=True)


def run() -> int:
    """Шлюз + туннель + воркер; живёт, пока не появится файл STOP (команда stop)."""
    HERE.mkdir(parents=True, exist_ok=True)
    STOP.unlink(missing_ok=True)
    gate = Gateway(0, SERVICE, TOKEN_FILE, log=say)
    try:
        gate.token()
    except Refused as exc:
        say(f"внимание: {exc}")  # не выходим: файл может появиться позже, а шлюз читает его на каждый запрос
    gate.start()
    # Туннель и воркер — отдельные ssh: воркер, переживший обрыв, продолжает через новый туннель, а второй при живом
    # первом сам выходит с кодом 3 (замок на папке работы).
    tunnel = Link("туннель", ["-N", "-o", "ExitOnForwardFailure=yes", "-R",
                              f"127.0.0.1:{FAR_PORT}:127.0.0.1:{gate.port}", HOST])
    worker = Link("воркер", [HOST, f'del /q "{FAR}\\STOP" 2>nul & "{FAR}\\worker.cmd"'], quiet=(3,))
    say(f"запущено: шлюз на порту {gate.port}, ноут {HOST}, задания {', '.join(kinds())}")
    try:
        while not STOP.exists():
            tunnel.tick()
            if tunnel.up:
                worker.tick()
            STATE.write_text(json.dumps({"pid": os.getpid(), "beat": time.time(), "tunnel": tunnel.up,
                                         "worker": time.time() - gate.last_seen < 45}),
                             "utf-8")
            time.sleep(1)
        say("останавливаю: воркер вернёт задание в очередь")
        try:
            told = far(f'type nul > "{FAR}\\STOP"', timeout=30).returncode == 0
        except subprocess.TimeoutExpired:
            told = False
        if not told:
            say("ноут не ответил — если воркер там жив, он выйдет сам, когда 10 мин не найдёт шлюз")
        until = time.time() + 60
        while worker.alive and time.time() < until:
            time.sleep(0.5)
        return 0
    finally:
        worker.close()
        tunnel.close()
        gate.shutdown()
        STATE.unlink(missing_ok=True)
        STOP.unlink(missing_ok=True)
        say("остановлено")


def state() -> dict | None:
    """Состояние фонового процесса; пульс старше 60 с — его уже нет."""
    try:
        data = json.loads(STATE.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return data if time.time() - float(data.get("beat") or 0) < 60 else None


def start() -> int:
    if state():
        print("уже работает — status")
        return 0
    HERE.mkdir(parents=True, exist_ok=True)
    flags = NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    with LOG.open("ab") as log:
        proc = subprocess.Popen([sys.executable, "-u", str(Path(__file__).resolve()), "run"], stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, creationflags=flags, cwd=str(ROOT),
                                env={**os.environ, "PYTHONUTF8": "1"})
    until = time.time() + 60
    while time.time() < until and proc.poll() is None:
        if (state() or {}).get("worker"):
            return status()
        time.sleep(0.5)
    if proc.poll() is not None:
        print(f"не запустилось — журнал {LOG}")
    else:
        print(f"работает, но ноут пока не отозвался — буду пробовать дальше, пока не stop; журнал {LOG}")
    return 1


def status() -> int:
    now = state()
    if not now:
        print("не запущено")
        return 1
    print(f"работает (pid {now['pid']}): туннель {'есть' if now['tunnel'] else 'поднимается'}, "
          f"воркер {'на связи' if now['worker'] else 'не на связи'}; журнал {LOG}")
    if not Path(TOKEN_FILE).is_file():
        print(f"внимание: нет файла с токеном сервиса ({TOKEN_FILE}) — заданий ноут не получит, пока он не появится")
    try:
        tail = far(f'powershell -NoProfile -Command "Get-Content -Encoding UTF8 -Tail 4 \'{FAR}\\worker.log\' | '
                   '% { [Console]::OutputEncoding=[Text.Encoding]::UTF8; $_ }"', timeout=30).stdout
        print("на ноуте:\n" + tail.decode("utf-8", "replace").strip())
    except subprocess.TimeoutExpired:
        print("ноут не ответил")
    return 0


def stop() -> int:
    if not state():
        print("не запущено")
        return 0
    STOP.touch()
    until = time.time() + 120
    while state() and time.time() < until:
        time.sleep(0.5)
    print("остановлено" if not state() else f"останавливается дольше обычного — журнал {LOG}")
    return 0 if not state() else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Ноут рисует 3D для сервиса")
    ap.add_argument("command", choices=("start", "stop", "status", "sync", "run"))
    return {"start": start, "stop": stop, "status": status, "sync": sync, "run": run}[ap.parse_args(argv).command]()


if __name__ == "__main__":
    raise SystemExit(main())
