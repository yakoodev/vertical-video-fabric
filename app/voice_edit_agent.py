"""«Мозг» голосового монтажа: текст команды → правки открытого клипа.

Три мозга (настройка ``voice_edit.brain``):
* ``gemini`` (по умолчанию) — общий цикл ``app/ai/agent_loop.run_loop`` с политикой ``VoicePolicy``;
* ``claude_api`` — Claude по API-ключу (SDK ``anthropic``, цикл tool use здесь же);
* ``claude_sub`` — Claude по подписке: команда ждёт в очереди, Claude Code забирает её по MCP
  (``app/voice_edit_mcp.py``) и правит теми же инструментами.

Все вызовы инструментов — через ``VoiceTx.run`` (``app/voice_edit_tx.py``): отмена одной командой, рамки «открытый
клип + библиотека», карточки опасного, каретка агента. «Отмени» мозг не зовёт: откат последней команды сразу.
"""

from __future__ import annotations

import json
import logging
import threading
from typing import Any

from app import agent_tools
from app import voice_edit_events as EV
from app import voice_edit_store as VS
from app import voice_edit_tx as TX
from app.ai.agent_loop import TurnPolicy, TurnState, clean_reply, parts_text, run_loop
from app.settings import settings

_log = logging.getLogger(__name__)

MAX_ROUNDS = 12
CLIP_STATE_CHARS = 14000
RESULT_CHARS = 6000
LOAD_TOOLS = "load_tools"
# Всегда под рукой: посмотреть клип, слои, камера, мемы-вставки, звук, субтитры строками, обрезка куска.
BASE = ("get_clip", "view_frame", "add_layers", "update_layer", "remove_layers", "set_camera", "add_insert",
        "remove_insert", "list_assets", "search_video_memes", "place_video_meme", "trim_piece", "set_music",
        "list_music", "edit_subtitle_lines", "render_clip")

SYSTEM = """\
Ты — монтажёр в монтажке Vertical Video Fabric. Владелец держит клавишу и говорит команду голосом, ты сразу правишь
ОТКРЫТЫЙ клип инструментами. Команда распознана из речи — возможны ошибки распознавания, понимай по смыслу.

Как работать:
- Делай ровно то, что сказано, быстро: 1–5 вызовов. Не перемонтируй клип целиком, если не просили.
- Время — секунды клипа. «Здесь», «тут», «сейчас» — каретка владельца (playhead в контексте). «Этот слой» —
  выделенный слой (selected_layer). «Этот кусок», «отсюда досюда» — selection. «На второй метке» — вторая по времени
  метка из markers. Указанное — точная цель: этот слой, эта секунда, этот отрезок, не соседнее.
- Что владелец закрепил (pinned, правка руками) и закрытые дорожки (locked) не меняй и не обходи: скажи одной фразой,
  что мешает. Остальное, о чём не просили, не трогай — он это уже одобрил.
- Названа длительность («на полторы секунды», «на 2 с») — ровно она: end = start + длительность. Не названа —
  титр 1.5–2 с.
- Перед правкой веди свою каретку туда, где работаешь: move_cursor(t). Хочешь отметить место — add_marker.
- Клиповым инструментам clip_id не нужен: это открытый клип. Другой клип — только если владелец прямо сказал
  «открой клип …»: open_clip(clip_id), потом его clip_id.
- Можно: всё в открытом клипе (резка, сдвиг, субтитры, музыка, звуки, моушн-слои, камера, эффекты) и библиотека
  проекта (ассеты, шрифты, мемы, звуки). Лор, правила, другие клипы и проекты — нельзя.
- Опасное (удалить клип, рендер, публикация) сервис не выполняет сразу: владелец подтвердит кнопкой. Ответ
  pending_confirmation — скажи, что ждёшь подтверждения, и не повторяй вызов.
- Не хватает инструментов — load_tools(groups). Группы:
{groups}
- В конце — ОДНА короткая фраза по-русски, что сделал и на какой секунде («Поставил мем на 12.4 с»). Без списков,
  без английского, без похвалы себе. Не понял команду — спроси одной фразой, ничего не меняя.
- Правка отменяется голосом «отмени» или Ctrl+Z целиком — правь смело.
"""


def _registry_groups() -> dict[str, tuple[str, ...]]:
    from app import chat_tools as CT

    known = agent_tools.registry()
    out = {}
    for group in CT.GROUPS:
        names = tuple(n for n in CT.GROUPS[group][1] if n in known)
        if names:
            out[group] = names
    return out


def groups_hint() -> str:
    from app import chat_tools as CT

    return "\n".join(f"  • {g} — {CT.GROUPS[g][0]}" for g in _registry_groups())


def preload(text: str) -> list[str]:
    from app import chat_tools as CT

    groups = _registry_groups()
    return [g for g in CT.preload_for(text) if g in groups]


def active_names(groups: list[str]) -> list[str]:
    known = agent_tools.registry()
    names = [n for n in BASE if n in known]
    by_group = _registry_groups()
    for group in groups:
        names += [n for n in by_group.get(group, ()) if n not in names]
    from app import modules

    return [n for n in names if modules.tool_enabled(n, None)]


def tool_schema(name: str) -> dict:
    """Схема аргументов для мозга: клиповым — необязательный clip_id (по умолчанию открытый клип)."""
    tool = agent_tools.get_tool(name)
    schema = json.loads(json.dumps(tool.parameters or {"type": "object", "properties": {}}))
    schema.setdefault("type", "object")
    if tool.scope == "clip":
        schema["properties"] = {"clip_id": {"type": "integer", "description": "только клип, открытый open_clip; "
                                            "по умолчанию — открытый в монтажке"}, **(schema.get("properties") or {})}
    return schema


def _load_tools_decl() -> dict:
    return {"name": LOAD_TOOLS, "description": "Подгрузить группы инструментов, если базовых не хватает.",
            "parameters": {"type": "object", "properties": {"groups": {"type": "array", "items": {
                "type": "string", "enum": list(_registry_groups())}}}, "required": ["groups"]}}


def declarations(groups: list[str], json_schema: bool = True) -> list[dict]:
    from app.ai.editor_agent_contents import _openapi_schema

    out = []
    for decl in [*TX.VOICE_DECLARATIONS, _load_tools_decl()]:
        params = decl["parameters"]
        out.append({"name": decl["name"], "description": decl["description"],
                    ("parametersJsonSchema" if json_schema else "parameters"): params if json_schema
                    else _openapi_schema(params)})
    for name in active_names(groups):
        tool = agent_tools.get_tool(name)
        schema = tool_schema(name)
        out.append({"name": name, "description": tool.description,
                    ("parametersJsonSchema" if json_schema else "parameters"): schema if json_schema
                    else _openapi_schema(schema)})
    return out


def first_message(store: Any, tx: TX.VoiceTx) -> str:
    """Команда + общий таймлайн (каретка, выделенный слой, метки) + состояние клипа (get_clip)."""
    ctx = tx.context or {}
    markers = VS.list_markers(store, tx.clip_id)
    shared = {
        "clip_id": tx.clip_id,
        "playhead": ctx.get("playhead"),
        "selected_layer": ctx.get("selected_layer"),
        "selection": ctx.get("selection"),
        "markers": [{"n": i + 1, "id": m["id"], "t": m["t"], "label": m["label"], "author": m["author"]}
                    for i, m in enumerate(markers)],
    }
    state, _ok = agent_tools.run_tool(tx.ctx(tx.clip_id), "get_clip", {})
    clip = json.dumps(agent_tools.result_for_json(state), ensure_ascii=False, default=str)[:CLIP_STATE_CHARS]
    return (f"Команда владельца: «{tx.text}»\n\n---\nОбщий таймлайн:\n{json.dumps(shared, ensure_ascii=False)}"
            f"\n\n---\nОткрытый клип (get_clip):\n{clip}")


def _load(tx: TX.VoiceTx, groups: list[str], args: dict) -> tuple[dict, bool]:
    known = _registry_groups()
    asked = [str(g) for g in args.get("groups") or [] if str(g) in known]
    if not asked:
        return {"ok": False, "error": "groups: " + ", ".join(known)}, False
    for group in asked:
        if group not in groups:
            groups.append(group)
    tx.step("Подгружаю инструменты: " + ", ".join(asked), kind="load")
    return {"ok": True, "loaded": asked, "tools": {g: list(known[g]) for g in asked}}, True


# --------------------------------------------------------------------------- #
# Gemini
# --------------------------------------------------------------------------- #


class VoicePolicy(TurnPolicy):
    limit_text = "Лимит шагов исчерпан — одной фразой скажи, что успел."
    image_caption = "Кадр клипа на {t} с:"
    tool_config = {"functionCallingConfig": {"mode": "AUTO"}}

    def __init__(self, tx: TX.VoiceTx, groups: list[str], thinking: str = "") -> None:
        self.tx = tx
        self.groups = groups
        # Голосовая команда — 1–5 вызовов: думать модели почти не нужно, а каждая мысль — секунды ожидания.
        self.generation_config = thinking_config(thinking)

    def prompt(self, state: TurnState) -> str:
        return SYSTEM.format(groups=groups_hint())

    def declarations(self, json_schema: bool) -> list[dict]:
        return declarations(self.groups, json_schema)

    def run_call(self, state: TurnState, name: str, args: dict) -> tuple[Any, bool]:
        if name == LOAD_TOOLS:
            return _load(self.tx, self.groups, args)
        return self.tx.run(name, args)

    def on_answer(self, state: TurnState, parts: list[dict], calls: list[dict], tools_on: bool,
                  candidate: dict) -> str | None:
        return clean_reply(parts_text(parts))

    def on_blocked(self, state: TurnState, reason: Any) -> str:
        return f"Gemini остановился на своём фильтре ({reason}). Скажи иначе."


def _gemini_client() -> Any:
    from app.ai import editor_agent

    if editor_agent.client_factory:
        return editor_agent.client_factory()
    if not settings.gemini_api_key:
        return None
    from app.ai.gemini import GeminiClient

    return GeminiClient(timeout=300)


def thinking_config(level: str) -> dict | None:
    """generationConfig.thinkingConfig для уровня из настроек; ``default`` — как решит модель."""
    level = str(level or "").strip().lower()
    if not level or level == "default":
        return None
    return {"thinkingConfig": {"thinkingLevel": level}}


def voice_model(cfg: dict | None = None) -> str:
    """Модель Gemini для голосовых команд: из настроек, иначе GEMINI_VOICE_MODEL, иначе быстрая по умолчанию."""
    chosen = str((cfg or {}).get("gemini_model") or "").strip()
    return chosen or settings.gemini_voice_model


def run_gemini(store: Any, tx: TX.VoiceTx, model: str = "", thinking: str = "low") -> str:
    gemini = _gemini_client()
    if gemini is None:
        raise RuntimeError("не настроен GEMINI_API_KEY — мозгу Gemini нужен ключ сервиса")
    groups = preload(tx.text)
    contents = [{"role": "user", "parts": [{"text": first_message(store, tx)}]}]
    from app import gemini_usage

    policy = VoicePolicy(tx, groups, thinking)
    with gemini_usage.scope(default_purpose="voice_edit", clip_id=tx.clip_id):
        try:
            text, _state = run_loop(policy, gemini, model or settings.gemini_voice_model, contents, limit=MAX_ROUNDS)
        except RuntimeError as exc:
            if policy.generation_config is None or "thinking" not in str(exc).lower() or tx.changed:
                raise
            # Модель не знает уровень мысли (thinkingLevel) — тот же запрос без него.
            policy.generation_config = None
            contents[:] = contents[:1]
            text, _state = run_loop(policy, gemini, model or settings.gemini_voice_model, contents, limit=MAX_ROUNDS)
    return text


# --------------------------------------------------------------------------- #
# Claude по API-ключу
# --------------------------------------------------------------------------- #


def _claude_tools(groups: list[str]) -> list[dict]:
    out = [{"name": d["name"], "description": d["description"], "input_schema": d["parameters"]}
           for d in [*TX.VOICE_DECLARATIONS, _load_tools_decl()]]
    for name in active_names(groups):
        out.append({"name": name, "description": agent_tools.get_tool(name).description[:4000],
                    "input_schema": tool_schema(name)})
    return out


def _result_text(result: Any) -> str:
    if isinstance(result, agent_tools.ImageResult):
        return json.dumps({"ok": True, "note": "кадр снят (картинку этот мозг не видит)", **result.info},
                          ensure_ascii=False, default=str)
    return json.dumps(agent_tools.result_for_json(result), ensure_ascii=False, default=str)[:RESULT_CHARS]


def run_claude_api(store: Any, tx: TX.VoiceTx, key: str, model: str = "") -> str:
    """Цикл tool use на Messages API: модель зовёт инструменты, мы отвечаем tool_result, пока не ответит текстом."""
    try:
        import anthropic
    except ImportError as exc:  # пакет ставится в образ с requirements.txt
        raise RuntimeError("в сервисе не установлен пакет anthropic (pip install anthropic)") from exc
    if not key:
        raise RuntimeError("не задан ключ Claude API: Настройки → Голосовой монтаж")
    client = anthropic.Anthropic(api_key=key)
    groups = preload(tx.text)
    messages: list[dict] = [{"role": "user", "content": first_message(store, tx)}]
    used = model or VS.DEFAULT_SETTINGS["claude_model"]
    for _round in range(MAX_ROUNDS):
        response = client.beta.messages.create(
            model=used, max_tokens=16000, system=SYSTEM.format(groups=groups_hint()), tools=_claude_tools(groups),
            messages=messages, output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        )
        messages.append({"role": "assistant", "content": response.content})
        if response.stop_reason == "refusal":
            return "Claude отказался выполнять эту команду. Скажи иначе."
        calls = [b for b in response.content if b.type == "tool_use"]
        if response.stop_reason != "tool_use" or not calls:
            return " ".join(b.text for b in response.content if b.type == "text").strip()
        results = []
        for block in calls:
            args = block.input if isinstance(block.input, dict) else {}
            if block.name == LOAD_TOOLS:
                result, ok = _load(tx, groups, args)
            else:
                result, ok = tx.run(block.name, args)
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": _result_text(result),
                            "is_error": not ok})
        messages.append({"role": "user", "content": results})
    return "Лимит шагов исчерпан."


# --------------------------------------------------------------------------- #
# Команда целиком
# --------------------------------------------------------------------------- #

RUNNERS: dict[str, Any] = {}  # тесты подменяют мозг: brain → fn(store, tx) -> текст ответа
_THREADS: dict[int, threading.Thread] = {}


def submit(store: Any, clip_id: int, text: str, context: dict, *, brain: str | None = None, asr: str = "",
           background: bool = True) -> dict:
    """Новая команда. «Отмени» — откат последней команды клипа сразу; остальное — мозгу (в фоне)."""
    store.get_clip_plan(int(clip_id), include_segments=False)  # KeyError → 404
    text = " ".join(str(text or "").split())
    if not text:
        raise ValueError("пустая команда")
    cfg = VS.get_settings(store)
    brain = brain or cfg["brain"]
    if brain not in VS.BRAINS:
        raise ValueError(f"brain: одно из {', '.join(VS.BRAINS)}")
    if TX.is_undo_request(text):
        return undo_last(store, int(clip_id), text, context, asr=asr)
    command = VS.create_command(store, int(clip_id), text, context, brain=brain, asr=asr,
                                status="pending" if brain == "claude_sub" else "running")
    EV.publish(command["clip_plan_id"], "command", command_id=command["id"], status=command["status"], text=text,
               brain=brain)
    if brain == "claude_sub":
        TX.open_tx(store, command).step("В очереди: ждёт Claude Code (MCP voice_edit_next)", ok=None, kind="queue")
        return VS.get_command(store, command["id"])
    if background:
        thread = threading.Thread(target=run_command, args=(store, command["id"]), name=f"voice-edit-{command['id']}",
                                  daemon=True)
        _THREADS[command["id"]] = thread
        thread.start()
        return command
    return run_command(store, command["id"])


def undo_last(store: Any, clip_id: int, text: str, context: dict, *, asr: str = "") -> dict:
    target = VS.last_done(store, clip_id)
    command = VS.create_command(store, clip_id, text, context, brain="service", asr=asr, status="running")
    if target is None:
        return TX.finish(store, command["id"], ok=True, reply="Отменять нечего: голосовых правок у клипа нет.")
    TX.undo_command(store, target["id"], reason=f"Отменено голосом (#{command['id']})")
    TX.open_tx(store, command).step(f"Отменил команду #{target['id']} «{target['text']}»", kind="undo")
    return TX.finish(store, command["id"], ok=True, reply=f"Отменил: «{target['text']}».")


def run_command(store: Any, command_id: int) -> dict:
    command = VS.get_command(store, command_id)
    tx = TX.open_tx(store, command)
    cfg = VS.get_settings(store)
    brain = command["brain"]
    try:
        runner = RUNNERS.get(brain)
        if runner is not None:
            reply = runner(store, tx)
        elif brain == "gemini":
            reply = run_gemini(store, tx, voice_model(cfg), cfg.get("gemini_thinking") or "low")
        elif brain == "claude_api":
            reply = run_claude_api(store, tx, VS.claude_key(store), cfg.get("claude_model") or "")
        else:
            raise RuntimeError(f"мозг {brain} не запускается сервисом")
    except Exception as exc:  # noqa: BLE001 - ошибку — в журнал монтажки, сделанное остаётся (откат — «отмени»)
        _log.warning("voice edit #%s failed: %s", command_id, exc)
        tx.step(f"Ошибка: {str(exc)[:200]}", ok=False, kind="error")
        return TX.finish(store, command_id, ok=False, error=str(exc)[:500],
                         reply="Не получилось: " + str(exc)[:200])
    finally:
        _THREADS.pop(command_id, None)
    reply = (reply or "").strip() or ("Готово." if tx.changed else "Ничего не поменял.")
    return TX.finish(store, command_id, ok=True, reply=reply[:1000])


def wait(command_id: int, timeout: float = 30.0) -> bool:
    thread = _THREADS.get(int(command_id))
    if thread is None:
        return True
    thread.join(timeout)
    return not thread.is_alive()
