"""Отбор моментов по номерам фраз для агента по MCP (Claude Code и любой другой клиент) — без модели в сервисе.

Те же фразы, куски и проверки, что у анализа (``app/ai/sentence_pick.py``):

* ``moment_sentences(source_id, chunk)`` — правила и пронумерованные фразы куска (~10 мин, нахлёст 60 с);
* ``pick_moments(source_id, moments)`` — номера фраз → проверка (номера есть, длина, речь, нахлёсты, связка в начале).
  Есть ошибки — ничего не записано, список ошибок обратно (это и есть «второй круг» агента). Чисто — новый анализ
  с черновиками на вкладке «Черновики»; секунды берёт сервис с краёв фраз.
"""

from __future__ import annotations

from typing import Any

from app.ai import sentence_pick as SP
from app.tool_core import _obj, Tool, ToolContext, ToolError

PROMPT_VERSION = "sentences-v1"


def _source_id(ctx: ToolContext, args: dict) -> int:
    try:
        source_id = int(args.get("source_id"))
    except (TypeError, ValueError) as exc:
        raise ToolError("нужен source_id (id из list_projects)") from exc
    source = ctx.store.get_source(source_id)
    if ctx.project_hint and source.get("project_id") not in (None, ctx.project_hint):
        raise ToolError(f"источник #{source_id} из другого проекта")
    return source_id


def _sentences(ctx: ToolContext, source_id: int) -> tuple[list[SP.Sentence] | None, dict]:
    from app.manual_clips import transcript_job

    try:
        out = transcript_job(ctx.store, source_id)
    except (KeyError, ValueError) as exc:
        raise ToolError(str(exc)) from exc
    if out.get("status") == "running":
        return None, {k: v for k, v in out.items() if k != "cues"}
    return SP.build_sentences(out.get("cues") or []), out


def _limits(ctx: ToolContext) -> SP.Limits:
    from app.ai.service_options import _analysis_output_format
    from app.ai.service_sentences import limits_for

    return limits_for(ctx.store, _analysis_output_format(ctx.store, None))


def h_moment_sentences(ctx: ToolContext, args: dict) -> dict:
    source_id = _source_id(ctx, args)
    sentences, status = _sentences(ctx, source_id)
    if sentences is None:
        return status
    if not sentences:
        return {"source_id": source_id, "chunks": 0, "no_speech": True,
                "note": "речи нет — по фразам выбирать нечего: analyze_source(provider=action) или source_loudness"}
    chunks = SP.chunk_sentences(sentences)
    try:
        index = int(args.get("chunk") or 0)
    except (TypeError, ValueError):
        index = 0
    if not 0 <= index < len(chunks):
        raise ToolError(f"chunk — от 0 до {len(chunks) - 1}")
    chunk = chunks[index]
    limits = _limits(ctx)
    rules = SP.RULES.format(per_chunk=limits.per_chunk, min_sec=limits.min_sec, max_sec=limits.max_sec,
                            min_words=limits.min_words, extra="").replace("\nФразы:\n", "").strip()
    return {
        "source_id": source_id, "chunk": index, "chunks": len(chunks), "sentences": len(sentences),
        "from": chunk[0].n, "to": chunk[-1].n, "next_chunk": index + 1 if index + 1 < len(chunks) else None,
        "rules": rules, "lines": [SP.sentence_line(s) for s in chunk],
        "note": "прочитай все куски (next_chunk), потом ОДИН pick_moments со всеми моментами; номера фраз сквозные",
    }


def h_pick_moments(ctx: ToolContext, args: dict) -> dict:
    from app.stream_questions import montage_refusal

    source_id = _source_id(ctx, args)
    paused = montage_refusal(ctx.store, source_id)
    if paused:
        return paused
    sentences, status = _sentences(ctx, source_id)
    if sentences is None:
        return status
    if not sentences:
        raise ToolError("в источнике нет речи — выбирать по фразам нечего")
    moments = args.get("moments")
    if not isinstance(moments, list) or not moments:
        raise ToolError("moments — список {from, to, hook, title, why, topic, hook_score, clarity, payoff, emotion}")
    limits = _limits(ctx)
    picks, errors = SP.validate({"moments": moments}, sentences, limits)
    if errors and not args.get("accept_valid"):
        return {"ok": False, "saved": False, "errors": errors, "valid": len(picks), "sent": len(moments),
                "note": "ничего не записано: исправь ошибки и пришли ВСЕ моменты заново (или accept_valid=true — "
                        "записать только прошедшие проверку)"}
    if not picks:
        raise ToolError("ни один момент не прошёл проверку: " + "; ".join(errors[:5]))
    return save_picks(ctx.store, source_id, picks, sentences, errors=errors)


def save_picks(store: Any, source_id: int, picks: list[SP.Pick], sentences: list[SP.Sentence], *,
               errors: list[str] | None = None, model: str = "agent:sentences") -> dict:
    """Моменты агента → анализ (поставщик ``manual``) с черновиками, как у обычной нарезки."""
    from app.ai.service import _persist_clip_plans

    source = store.get_source(source_id)
    result = SP.picks_to_result(sorted(picks, key=lambda p: p.start_n), sentences,
                                response={"picker": "sentences", "moments": [SP.pick_view(p) for p in picks]},
                                usage={"picker": "sentences", "model": model, "warnings": list(errors or [])})
    analysis = store.create_ai_analysis(source_id, "manual", model=model, prompt_version=PROMPT_VERSION,
                                        request={"picker": "sentences", "moments": len(picks)})
    store.mark_ai_analysis_running(analysis["id"])
    try:
        plans = _persist_clip_plans(store, source_id=source_id, analysis_id=analysis["id"], result=result,
                                    source_duration=float(source.get("duration_sec") or 0))
    except Exception as exc:
        store.delete_generated_outputs_for_analysis(analysis["id"])
        store.finish_ai_analysis(analysis["id"], "failed", response={"error": str(exc)}, error=str(exc)[:300])
        raise
    store.finish_ai_analysis(analysis["id"], "succeeded", response=result.response, usage=result.usage)
    if source.get("status") not in ("analyzing",):
        store.update_source(source_id, status="analyzed", error="")
    return {"ok": True, "saved": True, "analysis_id": analysis["id"],
            "clips": [{"clip_id": p["id"], "title": p.get("title") or ""} for p in plans],
            **({"warnings": errors} if errors else {}),
            "note": "черновики на вкладке «Черновики» проекта (list_clips по source_id)"}


def tools() -> list[Tool]:
    moment = _obj({
        "from": {"type": "integer", "description": "номер первой фразы (S…)"},
        "to": {"type": "integer", "description": "номер последней фразы"},
        "hook": {"type": "integer", "description": "самая цепляющая фраза внутри момента"},
        "title": {"type": "string"}, "why": {"type": "string"}, "topic": {"type": "string"},
        "hook_score": {"type": "number"}, "clarity": {"type": "number"},
        "payoff": {"type": "number"}, "emotion": {"type": "number"},
    }, ["from", "to", "title"])
    return [
        Tool(
            "moment_sentences", "Читаю фразы записи",
            "Пронумерованные фразы расшифровки источника (S12 [1:02:10 · 6.3с] текст) кусками по ~10 мин с нахлёстом "
            "60 с и правила отбора моментов — выбрать клипы самому, без анализа Gemini. source_id, chunk (с 0; "
            "next_chunk в ответе). Первый раз распознаёт Whisper фоном: status \"running\" — повтори через "
            "retry_after_sec. Дальше — pick_moments. / Numbered transcript sentences for picking moments.",
            _obj({"source_id": {"type": "integer"}, "chunk": {"type": "integer"}}, ["source_id"]),
            h_moment_sentences, scope="global",
        ),
        Tool(
            "pick_moments", "Записываю моменты",
            "Моменты НОМЕРАМИ ФРАЗ из moment_sentences → черновики клипов (секунды сервис берёт с краёв фраз). "
            "moments [{from, to, hook, title, why, topic, hook_score, clarity, payoff, emotion}] — оценки 0–10. "
            "Проверка: номера есть, from ≤ to, длина и речь в пределах правил, моменты не пересекаются, начало не со "
            "связки («и», «но», «ну»). Ошибки — ничего не записано, список ошибок: исправь и пришли все заново; "
            "accept_valid=true — записать только прошедшие. / Save moments picked by sentence numbers.",
            _obj({"source_id": {"type": "integer"}, "moments": {"type": "array", "items": moment},
                  "accept_valid": {"type": "boolean"}}, ["source_id", "moments"]),
            h_pick_moments, mutating=True, scope="global",
            label=lambda a: f"Записываю {len(a.get('moments') or [])} моментов источника #{a.get('source_id')}",
        ),
    ]
