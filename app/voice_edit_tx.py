"""Голосовая команда = одна транзакция правок клипа.

Через ``VoiceTx.run`` идут ВСЕ вызовы инструментов команды — от Gemini, от Claude по API-ключу и от Claude Code по
подписке (MCP, ``app/agent_api.mcp_call_tool``). Здесь:

* **Одна отмена на команду.** Перед первой правкой клипа снимаем его целиком (``clip_history.capture``) в
  ``before_json`` команды и кладём ОДИН снимок истории «Голос #N: …»: Ctrl+Z в монтажке откатывает команду целиком,
  а «отмени» голосом (``undo_command``) возвращает ``before_json`` и убирает метки агента этой команды.
* **Что можно трогать** (``guard``): открытый клип целиком + библиотека (глобальные инструменты, которые ничего не
  меняют, или кладут файл в библиотеку). Другой клип — только после ``open_clip`` по прямым словам «открой клип».
  Лор и правила проекта, нарезка исходников, компиляции — не голосом.
* **Опасное** (удалить клип, рендер, публикация, платная озвучка) не выполняется: карточка в монтажке
  (``voice_edit_confirmations``), выполнит её кнопка (``decide``).
* **Каретка агента.** Перед правкой — событие ``cursor`` на время, где агент работает (из аргументов вызова или по
  слою), после правки — ``changed``: монтажка перерисовывает таймлайн.
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Any

from app import agent_tools
from app import voice_edit_events as EV
from app import voice_edit_store as VS
from app.agent_tools import ImageResult, ToolContext

_log = logging.getLogger(__name__)

# Опасное: что владелец увидит на кнопке подтверждения.
DANGEROUS = {
    "delete_clip": "Удалить клип",
    "render_clip": "Запустить рендер",
    "amv_render": "Запустить рендер",
    "approve_publication": "Опубликовать",
    "submit_for_approval": "Отправить на публикацию",
}
PAID = ("dub_clip", "tts_preview", "add_voiceover")
# Глобальные инструменты, которые пишут: только те, что кладут файл в библиотеку проекта.
LIBRARY_WRITE = {
    "add_image_from_url", "add_music_from_url", "add_sound_from_url", "add_video_from_url", "add_video_from_source",
    "upload_image", "upload_video", "upload_font", "svg_to_webm", "page_snapshot", "page_edit",
}
OPEN_CLIP_RE = re.compile(r"\bоткр(ой|ыть|ою)\s+(клип|ролик|видео)", re.IGNORECASE)
UNDO_RE = re.compile(r"^\s*(отмени(ть)?|отмена|верни\s+(как\s+было|назад)|откати(сь)?|шаг\s+назад)\b[\s.!]*"
                     r"(последн\w*|это|всё|все|команду|правку)?[\s.!]*$", re.IGNORECASE)
MAX_STEPS_KEEP = 80
_TX_LOCK = threading.Lock()
_LIVE: dict[int, "VoiceTx"] = {}  # команда → её транзакция, пока команда не закрыта (MCP-вызовы идут сюда же)


def is_undo_request(text: str) -> bool:
    return bool(UNDO_RE.match(str(text or "")))


def _num(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out >= 0 else None


class VoiceTx:
    """Транзакция одной голосовой команды."""

    def __init__(self, store: Any, command: dict) -> None:
        self.store = store
        self.command_id = int(command["id"])
        self.clip_id = int(command["clip_plan_id"])
        self.text = str(command.get("text") or "")
        self.context = command.get("context") or {}
        self.steps: list[dict] = list(command.get("steps") or [])
        self.before: dict[str, dict] = dict(command.get("before") or {})
        self.allowed: set[int] = {self.clip_id}
        self.ctxs: dict[int, ToolContext] = {}
        self.changed: set[int] = set()
        self.cursor_t: float | None = _num(self.context.get("playhead"))
        self._lock = threading.Lock()

    # ---- контекст инструментов: один на клип, снимок — перед первой правкой --------------------------------

    def label(self) -> str:
        text = " ".join(self.text.split())
        return f"Голос #{self.command_id}: {text[:48] + '…' if len(text) > 49 else text}"

    def ctx(self, clip_id: int) -> ToolContext:
        if clip_id not in self.ctxs:
            def first_change(cid: int = clip_id) -> None:
                self._remember_before(cid)

            from app.asset_scope import clip_project

            try:
                project = clip_project(self.store, clip_id)
            except Exception:  # noqa: BLE001
                project = None
            self.ctxs[clip_id] = ToolContext(store=self.store, clip_plan_id=clip_id, on_first_change=first_change,
                                             request=self.text, project_hint=project)
        return self.ctxs[clip_id]

    def _remember_before(self, clip_id: int) -> None:
        from app.clip_history import capture, snapshot

        if str(clip_id) in self.before:
            return
        state = snapshot(self.store, clip_id, self.label(), origin="voice")  # Ctrl+Z в монтажке — вся команда
        if state is None:
            try:
                state = capture(self.store, clip_id)
            except Exception:  # noqa: BLE001
                return
        self.before[str(clip_id)] = state
        VS.update_command(self.store, self.command_id, before=self.before)

    # ---- журнал ---------------------------------------------------------------------------------------------

    def step(self, label: str, *, ok: bool | None = True, kind: str = "note", **extra: Any) -> dict:
        item = {"label": str(label)[:300], "ok": ok, "kind": kind, **extra}
        with self._lock:
            self.steps.append(item)
            del self.steps[:-MAX_STEPS_KEEP]
            VS.update_command(self.store, self.command_id, steps=self.steps)
        EV.publish(self.clip_id, "step", command_id=self.command_id, step=item)
        return item

    def move_cursor(self, t: float, note: str = "", clip_id: int | None = None) -> None:
        self.cursor_t = round(float(t), 3)
        EV.publish(clip_id or self.clip_id, "cursor", command_id=self.command_id, t=self.cursor_t, label=note[:120])

    # ---- что можно трогать ---------------------------------------------------------------------------------

    def guard(self, name: str, args: dict) -> str | None:
        """Текст отказа, если вызов вне голосового монтажа; None — можно."""
        if name in VOICE_TOOLS:
            if name == "open_clip" and not OPEN_CLIP_RE.search(self.text):
                return "другой клип открывается только по прямой команде «открой клип …»"
            return None
        try:
            tool = agent_tools.get_tool(name)
        except KeyError:
            return f"нет инструмента {name}"
        if name not in agent_tools.registry():
            return (f"{name} — не голосом: голосовой монтаж правит открытый клип и библиотеку проекта, "
                    "лор, правила, исходники и другие проекты — в чате проекта")
        if tool.scope == "clip":
            target = args.get("clip_id")
            if target not in (None, "") and int(target) not in self.allowed:
                return (f"клип #{target} не открыт: голосом правится открытый клип #{self.clip_id}; другой — "
                        "только по команде «открой клип …»")
            return None
        if tool.mutating and name not in LIBRARY_WRITE:
            return f"{name} меняет не этот клип: голосом можно править только открытый клип и класть файлы в библиотеку"
        return None

    def dangerous(self, name: str, args: dict, clip_id: int) -> str | None:
        if name in DANGEROUS:
            return DANGEROUS[name]
        if name in PAID:
            from app import chat_tools as CT

            if CT.is_dangerous(self.store, name, {**args, "clip_id": clip_id}, None):
                return CT.danger_label(name)
        return None

    # ---- где работает агент ------------------------------------------------------------------------------

    def where(self, name: str, args: dict, clip_id: int) -> float | None:
        for key in ("t", "at", "start", "time", "from", "start_sec", "punch_at"):
            value = args.get(key)
            if isinstance(value, list) and value:
                value = value[0]
            got = _num(value)
            if got is not None:
                return got
        for key in ("layers", "keys", "lines"):
            items = args.get(key)
            if isinstance(items, list) and items and isinstance(items[0], dict):
                got = _num(items[0].get("start", items[0].get("t")))
                if got is not None:
                    return got
        ids = [args.get("id")] if args.get("id") else list(args.get("ids") or [])
        if ids:
            try:
                render = agent_tools._current_render(self.ctx(clip_id))
                for layer in agent_tools._layers_of(render):
                    if str(layer.get("id")) == str(ids[0]):
                        return _num(layer.get("start"))
            except Exception:  # noqa: BLE001 - каретка — удобство
                return None
        index = args.get("index", args.get("piece"))
        if isinstance(index, int):
            try:
                segs = self.store.get_clip_plan(clip_id).get("segments") or []
                start = 0.0
                for i, seg in enumerate(segs):
                    if i == index:
                        return round(start, 3)
                    speed = float(seg.get("speed") or 1) or 1
                    start += max(0.0, float(seg["end_sec"]) - float(seg["start_sec"])) / abs(speed)
            except Exception:  # noqa: BLE001
                return None
        return None

    # ---- вызов ---------------------------------------------------------------------------------------------

    def run(self, name: str, args: dict | None, *, confirmed: bool = False) -> tuple[Any, bool]:
        """Выполнить вызов инструмента в этой команде. Никогда не бросает: ошибка — результат ``{ok: false}``."""
        args = dict(args or {})
        refusal = self.guard(name, args)
        if refusal:
            self.step(f"Отказ: {refusal}", ok=False, kind="refused", tool=name)
            return {"ok": False, "error": refusal, "scope": "voice_edit"}, False
        clip_id = self.clip_id
        if name in VOICE_TOOLS:
            return VOICE_TOOLS[name](self, args)
        tool = agent_tools.get_tool(name)
        if tool.scope == "clip" and args.get("clip_id") not in (None, ""):
            clip_id = int(args.pop("clip_id"))
        else:
            args.pop("clip_id", None)
        label = tool.step_label(args)
        danger = None if confirmed else self.dangerous(name, args, clip_id)
        if danger:
            return self.hold(name, args, clip_id, danger)
        if tool.mutating:
            t = self.where(name, args, clip_id)
            if t is not None:
                self.move_cursor(t, label, clip_id)
        ctx = self.ctx(clip_id) if tool.scope == "clip" else ToolContext(
            store=self.store, project_hint=self.ctx(self.clip_id).project_hint, request=self.text)
        result, ok = agent_tools.run_tool(ctx, name, args, validate=True)
        extra: dict = {"tool": name}
        if not ok and isinstance(result, dict):
            extra["error"] = str(result.get("error") or "")[:300]
        if tool.mutating:
            extra["t"] = self.cursor_t
        self.step(label, ok=ok, kind="tool", **extra)
        if ok and tool.mutating and tool.scope == "clip":
            self.changed.add(clip_id)
            EV.publish(clip_id, "changed", command_id=self.command_id, tool=name)
        return result, ok

    def hold(self, name: str, args: dict, clip_id: int, danger: str) -> tuple[dict, bool]:
        conf = VS.add_confirmation(self.store, self.command_id, clip_id, name, args, danger)
        self.step(f"Ждёт подтверждения: {danger}", ok=None, kind="confirm", tool=name, confirmation_id=conf["id"])
        EV.publish(self.clip_id, "confirm", command_id=self.command_id, confirmation=conf)
        return {"ok": False, "pending_confirmation": True, "confirmation_id": conf["id"],
                "note": "не выполнено: ждёт подтверждения кнопкой в монтажке; не повторяй вызов, скажи, что ждёшь "
                        "подтверждения"}, False


# --------------------------------------------------------------------------- #
# Свои инструменты голосового монтажа
# --------------------------------------------------------------------------- #


def _v_move_cursor(tx: VoiceTx, args: dict) -> tuple[Any, bool]:
    t = _num(args.get("t"))
    if t is None:
        return {"ok": False, "error": "t — секунды клипа, ≥ 0"}, False
    tx.move_cursor(t, str(args.get("note") or ""))
    return {"ok": True, "t": tx.cursor_t}, True


def _v_add_marker(tx: VoiceTx, args: dict) -> tuple[Any, bool]:
    t = _num(args.get("t", tx.cursor_t))
    if t is None:
        return {"ok": False, "error": "t — секунды клипа"}, False
    marker = VS.add_marker(tx.store, tx.clip_id, t, str(args.get("label") or ""), author="agent",
                           command_id=tx.command_id)
    tx.move_cursor(t, f"метка «{marker['label']}»")
    tx.step(f"Поставил метку «{marker['label'] or '—'}» на {t:.1f} с", kind="marker", t=t)
    EV.publish(tx.clip_id, "markers", command_id=tx.command_id)
    return {"ok": True, "marker": marker}, True


def _v_remove_marker(tx: VoiceTx, args: dict) -> tuple[Any, bool]:
    try:
        marker = VS.delete_marker(tx.store, int(args.get("marker_id")))
    except (KeyError, TypeError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}, False
    if int(marker["clip_plan_id"]) != tx.clip_id:
        VS.add_marker(tx.store, marker["clip_plan_id"], marker["t"], marker["label"], author=marker["author"],
                      command_id=marker.get("command_id"))
        return {"ok": False, "error": "метка другого клипа"}, False
    tx.step(f"Убрал метку «{marker['label'] or marker['id']}»", kind="marker")
    EV.publish(tx.clip_id, "markers", command_id=tx.command_id)
    return {"ok": True, "removed": marker["id"]}, True


def _v_open_clip(tx: VoiceTx, args: dict) -> tuple[Any, bool]:
    try:
        target = int(args.get("clip_id"))
        plan = tx.store.get_clip_plan(target, include_segments=False)
    except (KeyError, TypeError, ValueError):
        return {"ok": False, "error": "нет такого клипа"}, False
    tx.allowed.add(target)
    tx.step(f"Открываю клип #{target} «{plan.get('title') or ''}»", kind="open_clip", clip_id=target)
    EV.publish(tx.clip_id, "open_clip", command_id=tx.command_id, target=target, title=plan.get("title") or "")
    return {"ok": True, "clip_id": target, "note": "клип открыт: его clip_id можно давать клиповым инструментам"}, True


def _v_delete_clip(tx: VoiceTx, args: dict) -> tuple[Any, bool]:
    target = int(args.get("clip_id") or tx.clip_id)
    if target not in tx.allowed:
        return {"ok": False, "error": "удалить можно только открытый клип"}, False
    return tx.hold("delete_clip", {"clip_id": target}, target, DANGEROUS["delete_clip"])


def _v_approve_publication(tx: VoiceTx, args: dict) -> tuple[Any, bool]:
    if not args.get("approval_id"):
        return {"ok": False, "error": "нужен approval_id"}, False
    return tx.hold("approve_publication", {"approval_id": int(args["approval_id"])}, tx.clip_id,
                   DANGEROUS["approve_publication"])


VOICE_TOOLS = {
    "move_cursor": _v_move_cursor,
    "add_marker": _v_add_marker,
    "remove_marker": _v_remove_marker,
    "open_clip": _v_open_clip,
    "delete_clip": _v_delete_clip,
    "approve_publication": _v_approve_publication,
}

VOICE_DECLARATIONS = [
    {"name": "move_cursor", "description": "Перевести каретку агента на секунду клипа t — туда, где сейчас работаешь "
     "(владелец видит, куда ты полез). Перед правкой сервис ведёт её сам, если у вызова есть время.",
     "parameters": {"type": "object", "properties": {"t": {"type": "number"}, "note": {"type": "string"}},
                    "required": ["t"]}},
    {"name": "add_marker", "description": "Поставить свою метку на таймлайн (видна владельцу): t — секунды клипа, "
     "label — коротко.", "parameters": {"type": "object", "properties": {
         "t": {"type": "number"}, "label": {"type": "string"}}, "required": ["t"]}},
    {"name": "remove_marker", "description": "Убрать метку по marker_id (список меток — в контексте команды).",
     "parameters": {"type": "object", "properties": {"marker_id": {"type": "integer"}}, "required": ["marker_id"]}},
    {"name": "open_clip", "description": "Открыть другой клип — ТОЛЬКО если владелец прямо сказал «открой клип …». "
     "После этого его clip_id можно давать клиповым инструментам.",
     "parameters": {"type": "object", "properties": {"clip_id": {"type": "integer"}}, "required": ["clip_id"]}},
    {"name": "delete_clip", "description": "Удалить открытый клип. ОПАСНО: выполнится только после кнопки владельца.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "approve_publication", "description": "Одобрить карточку публикации approval_id. ОПАСНО: только после "
     "кнопки владельца.", "parameters": {"type": "object", "properties": {"approval_id": {"type": "integer"}},
                                         "required": ["approval_id"]}},
]


# --------------------------------------------------------------------------- #
# Живые транзакции, отмена, подтверждения
# --------------------------------------------------------------------------- #


def open_tx(store: Any, command: dict | int) -> VoiceTx:
    if not isinstance(command, dict):
        command = VS.get_command(store, int(command))
    with _TX_LOCK:
        tx = _LIVE.get(int(command["id"]))
        if tx is None:
            tx = VoiceTx(store, command)
            _LIVE[tx.command_id] = tx
        return tx


def close_tx(command_id: int) -> None:
    with _TX_LOCK:
        _LIVE.pop(int(command_id), None)


def live_tx_for_clip(store: Any, clip_id: int) -> VoiceTx | None:
    """Команда «Claude по подписке», которую сейчас ведёт Claude Code на этом клипе (MCP-вызовы идут в неё)."""
    command = VS.active_for_clip(store, clip_id, ("taken",))
    return open_tx(store, command) if command else None


def finish(store: Any, command_id: int, *, ok: bool, reply: str = "", error: str = "") -> dict:
    tx = _LIVE.get(int(command_id))
    fields: dict = {"status": "done" if ok else "failed", "reply": reply, "error": error}
    if tx is not None:
        fields["steps"] = tx.steps
    command = VS.update_command(store, command_id, **fields)
    close_tx(command_id)
    EV.publish(command["clip_plan_id"], "command", command_id=command["id"], status=command["status"],
               text=command["text"], reply=command["reply"], error=command["error"])
    return command


def undo_command(store: Any, command_id: int, *, reason: str = "") -> dict:
    """Откатить команду целиком: клипы — к состоянию до неё, метки агента этой команды — убрать.

    Снимок команды («Голос #N») сверху истории — это ровно шаг назад монтажки (``clip_history.undo``): отмена голосом и
    Ctrl+Z ведут себя одинаково, а Ctrl+Shift+Z вернёт команду. После команды клип правили ещё — возвращаем состояние
    до неё, а текущее кладём в историю: Ctrl+Z вернёт и те правки."""
    from app.clip_history import restore, snapshot, undo as history_undo

    command = VS.get_command(store, command_id)
    if command["status"] == "undone":
        raise ValueError(f"команда #{command_id} уже отменена")
    if command["status"] in VS.ACTIVE:
        raise ValueError(f"команда #{command_id} ещё выполняется")
    prefix = f"Голос #{command_id}:"
    for clip_key, state in (command.get("before") or {}).items():
        clip_id = int(clip_key)
        top = store.db.query_one(
            "SELECT label FROM clip_plan_history WHERE clip_plan_id = ? ORDER BY id DESC LIMIT 1", (clip_id,))
        if top and str(top["label"] or "").startswith(prefix):
            history_undo(store, clip_id)
        else:
            snapshot(store, clip_id, f"перед отменой голосовой #{command_id}")
            restore(store, clip_id, state)
        EV.publish(clip_id, "changed", command_id=command_id, tool="undo")
    removed = VS.delete_command_markers(store, command_id)
    steps = list(command.get("steps") or []) + [{"label": reason or "Отменено целиком", "ok": True, "kind": "undo"}]
    command = VS.update_command(store, command_id, status="undone", steps=steps)
    if removed:
        EV.publish(command["clip_plan_id"], "markers", command_id=command_id)
    EV.publish(command["clip_plan_id"], "command", command_id=command_id, status="undone", text=command["text"],
               reply=command["reply"])
    return command


def mark_undone_by_history(store: Any, clip_id: int, label: str) -> None:
    """Ctrl+Z в монтажке снял снимок «Голос #N: …» — команда N отменена (её метки агента тоже уходят)."""
    match = re.match(r"Голос #(\d+):", str(label or ""))
    if not match:
        return
    try:
        command = VS.get_command(store, int(match.group(1)))
    except KeyError:
        return
    if command["status"] != "done" or int(command["clip_plan_id"]) != int(clip_id):
        return
    VS.delete_command_markers(store, command["id"])
    steps = list(command.get("steps") or []) + [{"label": "Отменено (Ctrl+Z)", "ok": True, "kind": "undo"}]
    VS.update_command(store, command["id"], status="undone", steps=steps)
    EV.publish(clip_id, "markers", command_id=command["id"])
    EV.publish(clip_id, "command", command_id=command["id"], status="undone", text=command["text"])


def mark_redone_by_history(store: Any, clip_id: int, label: str) -> None:
    """Ctrl+Shift+Z вернул шаг «Голос #N: …» — команда N снова в силе (её метки агента не возвращаются)."""
    match = re.match(r"Голос #(\d+):", str(label or ""))
    if not match:
        return
    try:
        command = VS.get_command(store, int(match.group(1)))
    except KeyError:
        return
    if command["status"] != "undone" or int(command["clip_plan_id"]) != int(clip_id):
        return
    steps = list(command.get("steps") or []) + [{"label": "Возвращено (шаг вперёд)", "ok": True, "kind": "redo"}]
    VS.update_command(store, command["id"], status="done", steps=steps)
    EV.publish(clip_id, "command", command_id=command["id"], status="done", text=command["text"])


def decide(store: Any, confirmation_id: int, approve: bool) -> dict:
    """Кнопка владельца в монтажке: выполнить опасное (в той же транзакции команды) или отказать."""
    conf = VS.get_confirmation(store, confirmation_id)
    if conf["status"] != "pending":
        raise ValueError("уже решено")
    command = VS.get_command(store, conf["command_id"])
    if not approve:
        conf = VS.decide_confirmation_row(store, confirmation_id, "rejected")
        _note_after(store, command, f"Отклонено: {conf['label']}", ok=False)
        EV.publish(conf["clip_plan_id"], "confirm", command_id=command["id"], confirmation=conf)
        return {"confirmation": conf}
    tx = open_tx(store, command)
    try:
        if conf["tool"] == "delete_clip":
            from app.chat_tools import h_delete_clip

            result: Any = h_delete_clip(ToolContext(store=store), {"clip_id": conf["args"]["clip_id"]})
            ok = True
        elif conf["tool"] == "approve_publication":
            from app.chat_tools import h_approve_publication

            result = h_approve_publication(ToolContext(store=store), conf["args"])
            ok = True
        else:
            args = dict(conf["args"])
            if conf["clip_plan_id"] != tx.clip_id:
                args["clip_id"] = conf["clip_plan_id"]
            result, ok = tx.run(conf["tool"], args, confirmed=True)
    except Exception as exc:  # noqa: BLE001 - ошибку — в карточку
        result, ok = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}, False
    finally:
        if command["status"] not in VS.ACTIVE:
            close_tx(command["id"])
    body = agent_tools.result_for_json(result) if not isinstance(result, ImageResult) else {"ok": True}
    conf = VS.decide_confirmation_row(store, confirmation_id, "done" if ok else "failed", body)
    _note_after(store, command, f"{'Выполнено' if ok else 'Не вышло'}: {conf['label']}", ok=ok)
    EV.publish(conf["clip_plan_id"], "confirm", command_id=command["id"], confirmation=conf)
    if ok and conf["tool"] == "delete_clip":
        EV.publish(conf["clip_plan_id"], "clip_deleted", command_id=command["id"])
    return {"confirmation": conf, "result": body, "ok": ok}


def _note_after(store: Any, command: dict, text: str, *, ok: bool) -> None:
    tx = _LIVE.get(int(command["id"]))
    if tx is not None:
        tx.step(text, ok=ok, kind="confirm")
        return
    steps = list(VS.get_command(store, command["id"]).get("steps") or []) + [{"label": text, "ok": ok, "kind": "confirm"}]
    VS.update_command(store, command["id"], steps=steps)
    EV.publish(command["clip_plan_id"], "step", command_id=command["id"], step=steps[-1])
