"""Хост плагинов: долгоживущий процесс-работник с кэшем загруженных VST3 (docs/audio-plugins.md, этап 2).

Этап 1 грузил плагин заново на каждую задачу (Surge XT — ~2,5 с загрузки + ~2 с старта процесса). Теперь:

* **Работник один и живёт долго** — ``python -m app.audio_plugin_host``; задания идут ему строками JSON в stdin,
  ответы — строками JSON в его исходный stdout (а stdout/printf самих плагинов перенаправлены в stderr, от которого
  хранится хвост для текста ошибки). Упал плагин — упал работник, а не модуль: ждущие задачи получают «плагин
  упал», следующая задача поднимает нового работника. Задача дольше лимита — работник убивается целиком.
* **Кэш экземпляров (LRU, по памяти)** — внутри работника. Экземпляр выдаётся задаче под замок (один экземпляр —
  одна задача), второй одновременной задаче на тот же плагин грузится второй экземпляр, если влезает в бюджет
  ``VST_CACHE_MB`` (по умолчанию 900 МБ; вес экземпляра — прирост памяти процесса при его загрузке), иначе она ждёт
  освобождения. Свободные экземпляры других плагинов выгружаются первыми (давно не нужные — раньше).
* **Чистое состояние**: при выдаче экземпляр возвращается к своему исходному состоянию (``raw_state``, снятому
  сразу после загрузки), сбрасывается и «прогревается» тишиной — загрузка состояния у Surge и Dexed идёт в
  звуковом потоке при следующей обработке, без прогрева первая нота тонула бы. Ручки прошлой задачи не протекают.
* Параллельно — до ``VST_THREADS`` задач (по умолчанию 2, по числу ядер контейнера). Работник разросся больше
  ``VST_RECYCLE_MB`` (1500 МБ) — перезапускается, когда задач нет.

Surge XT: в его начальном патче фильтры и вейвшейпер «выключены» (флаг ``deactivated`` — в интерфейсе их включает
клик по типу), и ручки ``a_filter_1_type``/``a_waveshaper_type`` через хост на звук не влияли вовсе. При загрузке
флаг снимается правкой состояния плагина (:func:`prepare_fresh`): тип «Off» звучит как раньше, а заданный тип
фильтра теперь работает (и автоматизация среза тоже).
"""

from __future__ import annotations

import gc
import json
import os
import re
import subprocess
import sys
import threading
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_RATE = 48000
WARM_SEC = 0.05
DEFAULT_WEIGHT_MB = 150
ACQUIRE_TIMEOUT_SEC = 300


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, "") or default))
    except ValueError:
        return default


def cache_budget_mb() -> int:
    return _env_int("VST_CACHE_MB", 900)


def threads() -> int:
    return _env_int("VST_THREADS", 2)


def recycle_mb() -> int:
    return _env_int("VST_RECYCLE_MB", 1500)


def rss_mb() -> int:
    """Память процесса (МБ): Linux — /proc, иначе psutil, если есть; не узнать — 0."""
    try:
        pages = int(Path("/proc/self/statm").read_text().split()[1])
        return pages * os.sysconf("SC_PAGE_SIZE") // 2**20
    except (OSError, ValueError, AttributeError, IndexError):
        pass
    try:
        import psutil

        return int(psutil.Process().memory_info().rss // 2**20)
    except Exception:  # noqa: BLE001
        return 0


# --------------------------------------------------------------------------- состояние плагинов (JUCE base64)

_JUCE_ALPHA = ".ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+"
_JUCE_INDEX = {c: i for i, c in enumerate(_JUCE_ALPHA)}
_ICOMPONENT_RE = re.compile(rb"<IComponent>(\d+)\.([^<]*)</IComponent>")


def juce_b64_decode(size: int, text: str) -> bytes:
    """``MemoryBlock::fromBase64Encoding`` JUCE: по 6 бит на символ, младшие биты первыми (4 символа = 3 байта)."""
    out = bytearray()
    for k in range(0, len(text), 4):
        group = text[k:k + 4]
        value = 0
        for j, ch in enumerate(group):
            value |= _JUCE_INDEX[ch] << (6 * j)
        out += value.to_bytes(3, "little")
    return bytes(out[:size]) + b"\0" * max(0, size - len(out))


def juce_b64_encode(data: bytes) -> str:
    count = (len(data) * 8 + 5) // 6
    chars: list[str] = []
    for k in range(0, len(data), 3):
        value = int.from_bytes(data[k:k + 3], "little")
        chars += [_JUCE_ALPHA[(value >> (6 * j)) & 63] for j in range(4)]
    return f"{len(data)}." + "".join(chars[:count])


def patch_component_state(state: bytes, fix: Any) -> bytes | None:
    """Состояние VST3 (обёртка JUCE ``<IComponent>размер.base64</IComponent>``) → ``fix(данные)`` → обратно.
    None — формат не тот или менять нечего."""
    m = _ICOMPONENT_RE.search(state)
    if not m:
        return None
    data = juce_b64_decode(int(m.group(1)), m.group(2).decode("ascii"))
    fixed = fix(data)
    if fixed is None or fixed == data:
        return None
    return state[:m.start(1)] + juce_b64_encode(fixed).encode("ascii") + state[m.end(2):]


def _surge_activate(data: bytes) -> bytes | None:
    return data.replace(b' deactivated="1"', b' deactivated="0"') if b' deactivated="1"' in data else None


def warm(plugin: Any, seconds: float = WARM_SEC) -> None:
    """Прогнать немного тишины: применить отложенные загрузку состояния/программы и ручки."""
    import numpy as np

    if getattr(plugin, "is_instrument", False):
        plugin([], duration=seconds, sample_rate=SAMPLE_RATE, num_channels=2, reset=False)
    elif hasattr(plugin, "process"):
        plugin.process(np.zeros((2, int(seconds * SAMPLE_RATE)), dtype=np.float32), SAMPLE_RATE, reset=False)


def prepare_fresh(plugin_id: str, plugin: Any) -> None:
    """Только что загруженный плагин → рабочее начальное состояние (Surge XT: включить фильтры и вейвшейпер)."""
    if plugin_id == "vst3:Surge XT":
        try:
            state = patch_component_state(plugin.raw_state, _surge_activate)
            if state is not None:
                plugin.raw_state = state
        except Exception:  # noqa: BLE001 - без правки Surge всё равно играет, только без фильтров
            pass
    try:
        warm(plugin)
    except Exception:  # noqa: BLE001
        pass


# --------------------------------------------------------------------------- кэш экземпляров (в работнике)


class _Entry:
    __slots__ = ("plugin_id", "plugin", "base_state", "weight_mb", "busy", "used", "dirty", "ready")

    def __init__(self, plugin_id: str) -> None:
        self.plugin_id = plugin_id
        self.plugin: Any = None
        self.base_state: bytes | None = None
        self.weight_mb = DEFAULT_WEIGHT_MB
        self.busy = True
        self.used = time.monotonic()
        self.dirty = False
        self.ready = False


class InstanceCache:
    """Загруженные плагины: выдача под замок, возврат к исходному состоянию, LRU-выгрузка по бюджету памяти."""

    def __init__(self, budget_mb: int | None = None, loader: Any = None, main: "MainThread | None" = None) -> None:
        self.budget_mb = budget_mb or cache_budget_mb()
        self._loader = loader
        self._main = main
        self._cond = threading.Condition()
        self._load_lock = threading.Lock()  # загрузки по одной — чтобы честно мерить прирост памяти
        self._entries: list[_Entry] = []
        self._weights: dict[str, int] = {}
        self.stats = {"loads": 0, "hits": 0, "evictions": 0}

    def _load(self, plugin_id: str) -> Any:
        if self._loader is not None:
            return self._loader(plugin_id)
        from app import audio_plugins as P

        def load() -> Any:
            plugin = P._load_vst(plugin_id)
            prepare_fresh(plugin_id, plugin)
            return plugin

        # pedalboard грузит второй экземпляр того же VST3 только в главном потоке процесса
        return self._on_main(load)

    def _dispose(self, entry: _Entry) -> None:
        plugin, entry.plugin = entry.plugin, None
        if plugin is not None and self._main is not None:
            self._main.discard(plugin)  # выгрузка — тоже в главном потоке

    def _total(self) -> int:
        return sum(e.weight_mb for e in self._entries)

    def _evict_for(self, need: int) -> bool:
        """Под замком: выгрузить свободные (давно не нужные первыми), пока ``need`` не влезет. Влезло ли."""
        while self._total() + need > self.budget_mb:
            idle = [e for e in self._entries if not e.busy and e.ready]
            if not idle:
                return False
            victim = min(idle, key=lambda e: e.used)
            self._entries.remove(victim)
            self._dispose(victim)
            self.stats["evictions"] += 1
        return True

    def acquire(self, plugin_id: str, timeout: float = ACQUIRE_TIMEOUT_SEC) -> _Entry:
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                idle = [e for e in self._entries if e.plugin_id == plugin_id and not e.busy and e.ready]
                if idle:
                    entry = max(idle, key=lambda e: e.used)
                    entry.busy = True
                    self.stats["hits"] += 1
                    break
                need = self._weights.get(plugin_id, DEFAULT_WEIGHT_MB)
                have_same = any(e.plugin_id == plugin_id for e in self._entries)
                if self._evict_for(need) or not have_same:
                    entry = _Entry(plugin_id)
                    entry.weight_mb = need
                    self._entries.append(entry)
                    break
                left = deadline - time.monotonic()
                if left <= 0:
                    from app.audio_plugins import PluginError

                    raise PluginError(f"{plugin_id}: все экземпляры заняты дольше {int(timeout)} с")
                self._cond.wait(min(left, 5.0))
        if entry.plugin is None:
            try:
                with self._load_lock:
                    gc.collect()
                    before = rss_mb()
                    plugin = self._load(plugin_id)
                    grown = rss_mb() - before
                    entry.base_state = _state_of(plugin)
            except BaseException:
                with self._cond:
                    if entry in self._entries:
                        self._entries.remove(entry)
                    self._cond.notify_all()
                raise
            with self._cond:
                entry.plugin = plugin
                entry.ready = True
                if grown > 0:  # память не узнать (нет /proc и psutil) — остаётся оценка
                    entry.weight_mb = self._weights[plugin_id] = max(20, grown)
                self.stats["loads"] += 1
        elif entry.dirty:
            try:  # reset() у VST3 pedalboard разрешает только в главном потоке (иначе Dexed после него молчит)
                self._on_main(lambda: _restore(entry))
            except BaseException:
                self.drop(entry)
                raise
        return entry

    def _on_main(self, fn: Any) -> Any:
        return self._main.call(fn) if self._main is not None else fn()

    def release(self, entry: _Entry) -> None:
        with self._cond:
            entry.busy = False
            entry.dirty = True
            entry.used = time.monotonic()
            self._cond.notify_all()

    def drop(self, entry: _Entry) -> None:
        """Экземпляр, на котором задача упала с ошибкой: больше не выдавать."""
        with self._cond:
            if entry in self._entries:
                self._entries.remove(entry)
            self._dispose(entry)
            self._cond.notify_all()

    def snapshot(self) -> dict:
        with self._cond:
            return {"budget_mb": self.budget_mb, "used_mb": self._total(), **self.stats,
                    "instances": [{"plugin": e.plugin_id, "mb": e.weight_mb, "busy": e.busy}
                                  for e in self._entries]}


def _state_of(plugin: Any) -> bytes | None:
    try:
        state = plugin.raw_state
    except Exception:  # noqa: BLE001 - встроенные обработки и плагины без состояния
        return None
    return bytes(state) if state else None


def _restore(entry: _Entry) -> None:
    """Экземпляр после чужой задачи → исходное состояние (в главном потоке работника)."""
    plugin = entry.plugin
    if entry.base_state is not None:
        plugin.raw_state = entry.base_state
    plugin.reset()
    warm(plugin)
    entry.dirty = False


# --------------------------------------------------------------------------- работник (дочерний процесс)


class MainThread:
    """Очередь дел для главного потока работника: загрузка и выгрузка плагинов (задачи идут в потоках пула)."""

    def __init__(self) -> None:
        import queue

        self._queue: Any = queue.Queue()
        self._trash: list[Any] = []

    def call(self, fn: Any) -> Any:
        fut: Future = Future()
        self._queue.put((fn, fut))
        return fut.result()

    def discard(self, plugin: Any) -> None:
        self._queue.put((None, plugin))

    def stop(self) -> None:
        self._queue.put(None)

    def serve(self) -> None:
        import queue

        while True:
            try:
                item = self._queue.get(timeout=2.0)
            except queue.Empty:
                self._trash.clear()
                gc.collect()
                continue
            if item is None:
                return
            fn, arg = item
            if fn is None:
                self._trash.append(arg)
                continue
            try:
                arg.set_result(fn())
            except BaseException as exc:  # noqa: BLE001 - ошибку загрузки — задаче, которая ждёт
                arg.set_exception(exc)


def _child_main() -> int:
    proto = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(2, 1)  # printf/stdout плагинов (Dexed пишет на каждую программу) — в stderr, протокол чистый
    sys.stdout = sys.stderr
    sys.path.insert(0, str(ROOT))
    from app import audio_plugins as P
    from app import audio_song  # noqa: F401 - всё тяжёлое импортируется до чтения stdin (см. ниже)

    try:  # Windows: импорт в потоке задачи, пока главный поток ждёт stdin, стоит до следующей строки
        import numpy  # noqa: F401
        import pedalboard  # noqa: F401
        import pedalboard.io  # noqa: F401
    except Exception:  # noqa: BLE001 - без pedalboard задачи вернут понятную ошибку
        pass

    main = MainThread()
    cache = InstanceCache(main=main)
    P.set_instance_cache(cache)
    pool = ThreadPoolExecutor(max_workers=threads())
    write_lock = threading.Lock()

    def answer(msg_id: Any, result: dict) -> None:
        line = json.dumps({"id": msg_id, "result": result}, ensure_ascii=True)
        with write_lock:
            proto.write(line + "\n")
            proto.flush()

    def run(msg: dict) -> None:
        job = msg.get("job") or {}
        try:
            if job.get("op") == "stats":
                result = {"ok": True, "cache": cache.snapshot()}
            else:
                result = {"ok": True, **P._dispatch(job)}
        except P.PluginError as exc:
            result = {"ok": False, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001 - ошибка плагина → текст в ответ
            result = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
        result["_rss_mb"] = rss_mb()
        answer(msg.get("id"), result)

    def read() -> None:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if (msg.get("job") or {}).get("op") == "stats":
                run(msg)  # сразу, не в очередь за тяжёлыми задачами
            else:
                pool.submit(run, msg)
        pool.shutdown(wait=True)
        main.stop()

    threading.Thread(target=read, daemon=True, name="vst-host-stdin").start()
    main.serve()
    proto.flush()
    os._exit(0)  # без деструкторов плагинов: некоторые VST3 падают при выгрузке


# --------------------------------------------------------------------------- сторона модуля/сервиса


class Host:
    """Связь с работником: отправить задание, дождаться ответа, пережить падение и зависание."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._pending: dict[int, tuple[Future, subprocess.Popen]] = {}
        self._next = 0
        self._stderr: deque[str] = deque(maxlen=40)
        self._killed: dict[int, str] = {}
        self.restarts = 0

    def _start(self) -> subprocess.Popen:
        # Один поток BLAS: параллель — пул заданий; иначе OpenBLAS на каждый поток просит свой буфер и при нехватке
        # памяти падает («Memory allocation still failed»).
        env = {**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
        proc = subprocess.Popen([sys.executable, "-m", "app.audio_plugin_host"], cwd=str(ROOT), env=env,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8", errors="replace", bufsize=1)
        threading.Thread(target=self._read, args=(proc,), daemon=True, name="vst-host-out").start()
        threading.Thread(target=self._read_err, args=(proc,), daemon=True, name="vst-host-err").start()
        self.restarts += 1
        return proc

    def _read(self, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            with self._lock:
                item = self._pending.pop(msg.get("id"), None)
            if item is not None and not item[0].done():
                item[0].set_result(msg.get("result") or {})
        code = proc.wait()
        from app.audio_plugins import PluginError

        with self._lock:
            reason = self._killed.pop(id(proc), None)
            tail = " | ".join(list(self._stderr)[-3:])[:400]
            dead = [k for k, (_, p) in self._pending.items() if p is proc]
            futures = [self._pending.pop(k)[0] for k in dead]
            if self._proc is proc:
                self._proc = None
        for fut in futures:
            if not fut.done():
                fut.set_exception(PluginError(reason or f"плагин упал (код {code}): {tail}"))

    def _read_err(self, proc: subprocess.Popen) -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            line = line.rstrip()
            if line and not line.startswith("Sending sysex"):
                self._stderr.append(line[:300])

    def submit(self, job: dict, *, timeout: float) -> dict:
        from app.audio_plugins import PluginError

        fut: Future = Future()
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                self._proc = self._start()
            proc = self._proc
            self._next += 1
            msg_id = self._next
            self._pending[msg_id] = (fut, proc)
            try:
                assert proc.stdin is not None
                # ASCII: кодировка канала (stdin работника на Windows — cp1251) не важна
                proc.stdin.write(json.dumps({"id": msg_id, "job": job}, ensure_ascii=True) + "\n")
                proc.stdin.flush()
            except OSError:
                self._pending.pop(msg_id, None)
                raise PluginError("модуль VST: работник плагинов не принимает задания (перезапускается)") from None
        try:
            result = fut.result(timeout=timeout)
        except FutureTimeout:
            self._kill(proc, f"обработка прервана: соседняя задача дольше {int(timeout)} с, работник перезапущен")
            raise PluginError(f"обработка дольше {int(timeout)} с — остановлена") from None
        if int(result.get("_rss_mb") or 0) > recycle_mb():
            self._recycle(proc)
        return result

    def _kill(self, proc: subprocess.Popen, reason: str) -> None:
        with self._lock:
            self._killed[id(proc)] = reason
            if self._proc is proc:
                self._proc = None
        try:
            proc.kill()
        except OSError:
            pass

    def _recycle(self, proc: subprocess.Popen) -> None:
        """Работник разросся: новые задачи — новому; старый закрывается, доделав свои."""
        with self._lock:
            if self._proc is not proc:
                return
            self._proc = None
        try:
            assert proc.stdin is not None
            proc.stdin.close()
        except OSError:
            pass

    def stats(self, *, query: bool = False) -> dict:
        """Жив ли работник, сколько задач в работе; ``query`` — ещё и кэш экземпляров и память (спросить работника)."""
        with self._lock:
            alive = self._proc is not None and self._proc.poll() is None
            pending = len(self._pending)
        out: dict = {"alive": alive, "pending": pending, "starts": self.restarts, "threads": threads(),
                     "cache_budget_mb": cache_budget_mb()}
        if alive and query:
            try:
                res = self.submit({"op": "stats"}, timeout=10)
                out.update(cache=res.get("cache"), rss_mb=res.get("_rss_mb"))
            except Exception as exc:  # noqa: BLE001
                out["error"] = str(exc)[:200]
        return out


_HOST: Host | None = None
_HOST_LOCK = threading.Lock()


def host() -> Host:
    global _HOST
    with _HOST_LOCK:
        if _HOST is None:
            _HOST = Host()
        return _HOST


if __name__ == "__main__":
    raise SystemExit(_child_main())
