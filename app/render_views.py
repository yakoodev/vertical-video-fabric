"""«Сначала посмотри рендер»: сдача в «Ленту» только того рендера, который агент открыл глазами (идея ReelMimic — их
stop-хук «отрендерил и не открыл картинку — вернись»).

Смотрел — значит успешно вызвал на ЭТОТ рендер (версию файла: новый рендер — новый ``render_clip_id``) любое из:
``contact_sheet`` и ``view_frame`` (кадры — когда рендер свежий, не устарел правками), ``check_render``,
``critique_render``, ``reference_compare_sheet``, ``fix_proof``. Отметки пишет ``note_call`` из
``app/agent_tools.run_tool`` после каждого вызова; хранятся в ``runtime/render_views.json`` (рендер → кто и когда).

Сессий у инструментов нет (MCP-сервер один на всех), поэтому «в этой сессии» = «эту версию рендера»: перерендерил —
смотри снова. ``feed_add_version`` без отметки отказывает; ``force: true`` — сдать без просмотра по команде
владельца, каждый такой обход пишется в ``runtime/render_views_forced.jsonl`` и в лог сервиса.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

VIEW_TOOLS = ("contact_sheet", "view_frame", "check_render", "critique_render", "reference_compare_sheet", "fix_proof")
# Кадры этих инструментов собираются по плану, когда рендер устарел: тогда это не просмотр рендера.
PLAN_FRAME_TOOLS = ("contact_sheet", "view_frame")
MAX_RENDERS = 2000
MAX_MARKS = 6
_LOCK = threading.Lock()


def _path() -> Path:
    from app.settings import settings

    folder = Path(settings.runtime_dir)
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "render_views.json"


def _load() -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def mark(render_clip_id: int, tool: str, clip_plan_id: Any = None) -> None:
    """Отметить: рендер ``render_clip_id`` посмотрели инструментом ``tool``."""
    with _LOCK:
        data = _load()
        key = str(int(render_clip_id))
        marks = [m for m in data.get(key) or [] if isinstance(m, dict)]
        marks.append({"tool": tool, "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                      **({"clip_id": int(clip_plan_id)} if clip_plan_id not in (None, "") else {})})
        data[key] = marks[-MAX_MARKS:]
        if len(data) > MAX_RENDERS:
            for old in sorted(data, key=lambda k: int(k) if k.isdigit() else 0)[: len(data) - MAX_RENDERS]:
                data.pop(old, None)
        _path().write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def marks(render_clip_id: int) -> list[dict]:
    return list(_load().get(str(int(render_clip_id))) or [])


def _latest(store: Any, clip_plan_id: int) -> dict | None:
    return next((c for c in store.list_clips_for_plan(int(clip_plan_id))
                 if c.get("status") == "succeeded" and c.get("output_path")), None)


def _image_info(result: Any) -> dict:
    info = getattr(result, "info", None)
    if isinstance(info, dict):
        return info
    return result if isinstance(result, dict) else {}


def note_call(ctx: Any, name: str, args: dict, result: Any, ok: bool) -> None:
    """После вызова инструмента: если это просмотр рендера — отметить, какой рендер посмотрели. Никогда не бросает."""
    if not ok or name not in VIEW_TOOLS:
        return
    try:
        store = ctx.store
        plan_id = getattr(ctx, "clip_plan_id", None)
        info = _image_info(result)
        render_id = info.get("render_clip_id") or info.get("after_render_id")
        if name == "critique_render":
            if args.get("feed_version_id") not in (None, ""):
                return  # уже в ленте
            render_id = args.get("render_clip_id")
            plan_id = args.get("clip_id") or plan_id
        if render_id in (None, "") and plan_id is not None:
            clip = _latest(store, int(plan_id))
            if clip is None:
                return
            if name in PLAN_FRAME_TOOLS:
                from app.quality_lint import render_is_stale

                if render_is_stale(store, int(plan_id), clip):
                    return  # кадры по плану новее рендера — рендер не смотрели
            render_id = clip["id"]
        if render_id not in (None, ""):
            mark(int(render_id), name, plan_id)
    except Exception as exc:  # noqa: BLE001 - отметка не ломает вызов инструмента
        log.debug("render view mark failed: %s", exc)


def refusal(render_clip_id: int, clip_plan_id: Any = None) -> str | None:
    """Текст отказа сдачи, если рендер не смотрели; None — смотрели."""
    if marks(render_clip_id):
        return None
    where = f" клипа #{clip_plan_id}" if clip_plan_id not in (None, "") else ""
    return (f"сдача не принята: рендер #{render_clip_id}{where} ты не открывал после рендера. Сначала посмотри "
            f"его: contact_sheet (лучше mode cuts и phone), view_frame на ключевых местах, check_render или "
            f"critique_render — потом сдавай. Сдать без просмотра можно только по прямой команде владельца: "
            f"force=true (обход записывается)")


def log_forced(render_ids: list[int], work_id: Any, reason: str = "") -> None:
    from app.settings import settings

    entry = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "work_id": work_id, "render_clip_ids": render_ids,
             "reason": str(reason or "")[:300]}
    log.warning("feed_add_version force: сдача без просмотра рендера %s (работа %s)", render_ids, work_id)
    with _LOCK, (Path(settings.runtime_dir) / "render_views_forced.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


__all__ = ["VIEW_TOOLS", "mark", "marks", "note_call", "refusal", "log_forced"]
