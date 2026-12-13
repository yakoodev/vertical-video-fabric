"""Журнал вызовов агента по клипу (JSONL), который можно проиграть заново — repro-скрипт ошибок агента.

Идея — правила MCP filmcraft (``docs/agents.md``, «repro script»): баг агента («после третьего add_layers пропал
хук») воспроизводится не пересказом, а теми же вызовами в том же порядке.

* Пишется в ``agent_tools.run_tool`` каждый вызов МОДЕЛИ (``validate=True``: MCP, чат, ИИ-монтажёр, голосовой
  монтаж) в контексте клипа: ``runtime/agent_calls/clip_<id>.jsonl``, строка ``{ts, source, tool, args, ok,
  mutating, ms, error?}``. Вызовы сервиса (API, сборки) не пишутся. Внутренние вызовы пакета ``command_batch`` не
  дублируются: в журнале — сам пакет с его командами.
* Файл держится не больше ``MAX_BYTES``: дальше старая половина отрезается. Строка с аргументами больше
  ``MAX_LINE`` — без аргументов (``truncated``), проиграть её нельзя.
* ``replay(store, clip_id, entries)`` — проиграть на клипе (обычно копии) по порядку правки (``mutating``) или все
  вызовы; одна отмена на весь прогон; ответ — где результат разошёлся с записанным (``ok`` был — стал другим).
  HTTP: ``GET /api/clip-plans/{id}/agent-calls`` (сам журнал), ``tools/agent_replay.py`` — проиграть его через MCP
  другого или того же сервиса.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import threading
import time
from pathlib import Path
from typing import Any, Iterator

MAX_BYTES = 4 * 1024 * 1024
MAX_LINE = 256 * 1024
_lock = threading.Lock()
SOURCE: contextvars.ContextVar[str] = contextvars.ContextVar("agent_repro_source", default="agent")
_SILENT: contextvars.ContextVar[bool] = contextvars.ContextVar("agent_repro_silent", default=False)


def log_path(clip_plan_id: int) -> Path:
    from app.settings import settings

    folder = Path(settings.runtime_dir) / "agent_calls"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"clip_{int(clip_plan_id)}.jsonl"


@contextlib.contextmanager
def source(name: str) -> Iterator[None]:
    """Кто зовёт инструменты в этом потоке: ``mcp``, ``chat``, ``voice``… (поле ``source`` строки)."""
    token = SOURCE.set(str(name or "agent"))
    try:
        yield
    finally:
        SOURCE.reset(token)


@contextlib.contextmanager
def silent() -> Iterator[None]:
    """Вызовы внутри не пишутся (команды пакета, проигрывание журнала)."""
    token = _SILENT.set(True)
    try:
        yield
    finally:
        _SILENT.reset(token)


def _error_of(result: Any) -> str:
    if isinstance(result, dict) and result.get("ok") is False:
        return str(result.get("error") or "")[:300]
    return ""


def log_call(clip_plan_id: Any, tool: str, args: dict, ok: bool, result: Any = None, *, mutating: bool = False,
             ms: float | None = None) -> None:
    """Дописать вызов в журнал клипа. Сбой записи не мешает работе."""
    if _SILENT.get() or clip_plan_id in (None, ""):
        return
    try:
        entry: dict = {"ts": round(time.time(), 3), "source": SOURCE.get(), "tool": str(tool), "args": args,
                       "ok": bool(ok), "mutating": bool(mutating)}
        if ms is not None:
            entry["ms"] = int(ms)
        error = _error_of(result)
        if error:
            entry["error"] = error
        line = json.dumps(entry, ensure_ascii=False, default=str)
        if len(line.encode("utf-8")) > MAX_LINE:
            entry["args"] = {}
            entry["truncated"] = True
            line = json.dumps(entry, ensure_ascii=False, default=str)
        path = log_path(int(clip_plan_id))
        with _lock:
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            if path.stat().st_size > MAX_BYTES:
                _shrink(path)
    except Exception:  # noqa: BLE001 - журнал — подспорье для разбора, не причина сорвать правку
        return


def _shrink(path: Path) -> None:
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    path.write_text("".join(lines[len(lines) // 2:]), encoding="utf-8")


def read_log(clip_plan_id: int, limit: int | None = None) -> list[dict]:
    """Строки журнала клипа по порядку (последние ``limit``); битые строки пропускаются."""
    path = log_path(int(clip_plan_id))
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("tool"):
            out.append(item)
    return out[-int(limit):] if limit else out


def parse_jsonl(text: str) -> list[dict]:
    out = []
    for line in str(text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("tool"):
            out.append(item)
    return out


def replay(store: Any, clip_plan_id: int, entries: list[dict], *, only_mutating: bool = True,
           stop_on_mismatch: bool = False) -> dict:
    """Проиграть вызовы на клипе ``clip_plan_id`` по порядку. Одна отмена (снимок истории) на весь прогон.
    → ``{played, skipped, mismatches: [{index, tool, was_ok, now_ok, error}], results}``."""
    from app import agent_tools
    from app.clip_history import snapshot

    ctx = agent_tools.ToolContext(
        store=store, clip_plan_id=int(clip_plan_id),
        on_first_change=lambda: snapshot(store, int(clip_plan_id), "агент: повтор журнала вызовов"),
    )
    played, skipped, mismatches, results = 0, 0, [], []
    with silent():
        for index, entry in enumerate(entries):
            tool = str(entry.get("tool") or "")
            if entry.get("truncated") or not tool or (only_mutating and not entry.get("mutating")):
                skipped += 1
                continue
            args = dict(entry.get("args") or {})
            args.pop("clip_id", None)
            result, ok = agent_tools.run_tool(ctx, tool, args, validate=True)
            played += 1
            row = {"index": index, "tool": tool, "ok": ok}
            if not ok:
                row["error"] = _error_of(result)
            results.append(row)
            if bool(entry.get("ok")) != ok:
                mismatches.append({"index": index, "tool": tool, "was_ok": bool(entry.get("ok")), "now_ok": ok,
                                   "error": _error_of(result), "was_error": str(entry.get("error") or "")})
                if stop_on_mismatch:
                    break
    return {"played": played, "skipped": skipped, "mismatches": mismatches, "results": results}
