"""Инструменты «Склейки голоса» (app/voice_splice.py): ``voice_words`` — слова файла голоса с временем (по ним
выбирают куски), ``voice_splice`` — собрать куски в один файл и, если надо, поставить его в клип.

Куда идёт результат:

* всегда — файл библиотеки (audio, теги «озвучка, склейка голоса», в описании «Текст озвучки: «…»», если у всех
  кусков известны слова: по нему check_voiceover сверяет «услышано = написано»);
* ``to_layer: "vo_3"`` — в этот слой-голос клипа: склейка становится новым дублем слоя (``props.takes``; прежний
  файл остаётся дублем — вернуть можно voice_takes(layer, use: N)), конец слоя — по длине склейки;
* ``at: 4.2`` — новым слоем-голосом ``vo_N`` с этой секунды клипа (role voice, mode track, как у add_voiceover).

Клип — ``clip_id`` (MCP, API) или клип монтажёра. Файлы чужого проекта в клип не берутся (app/asset_scope.py).
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any
from uuid import uuid4

from app import voice_splice as S
from app.settings import settings
from app.tool_core import Tool, ToolContext, ToolError, _obj

LAYER_PREFIX = "vo_"
MAX_TAKES = 5  # дублей в слое (app/motion_schema.py, props.takes)


def _num(value: Any, default: float | None = None) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# --------------------------------------------------------------------------- клип и файлы


def clip_ctx(ctx: ToolContext, args: dict) -> ToolContext | None:
    """Контекст клипа: ``clip_id`` из аргументов (свой снимок истории) или клип монтажёра; клипа нет — None."""
    raw = args.get("clip_id")
    if raw in (None, ""):
        return ctx if getattr(ctx, "clip_plan_id", None) else None
    try:
        clip_id = int(raw)
    except (TypeError, ValueError):
        raise ToolError("clip_id — номер клипа") from None
    if getattr(ctx, "clip_plan_id", None) == clip_id:
        return ctx
    try:
        ctx.store.get_clip_plan(clip_id, include_segments=False)
    except KeyError:
        raise ToolError(f"клипа {clip_id} нет") from None
    from app.clip_history import snapshot

    return ToolContext(store=ctx.store, clip_plan_id=clip_id, project_hint=getattr(ctx, "project_hint", None),
                       on_first_change=lambda: snapshot(ctx.store, clip_id, "склейка голоса"))


def _layers(cctx: ToolContext | None) -> dict[str, dict]:
    if cctx is None:
        return {}
    from app.tool_core import _current_render, _layers_of

    return {str(l.get("id")): l for l in _layers_of(_current_render(cctx))}


def source_of(store: Any, piece: dict, layers: dict[str, dict]) -> tuple[dict, str]:
    """Файл куска: ``asset_id`` или слой клипа ``layer`` (``take`` — его дубль с 1). Ответ: (файл, подпись)."""
    from app import voice_layers as VL

    if piece.get("asset_id") not in (None, ""):
        row = VL.asset_row(store, piece["asset_id"])
        if row is None:
            raise ToolError(f"файла {piece['asset_id']} нет в библиотеке")
        label = f"файл {row['id']}"
    elif piece.get("layer"):
        layer = layers.get(str(piece["layer"]))
        if layer is None:
            raise ToolError(f"слоя {piece['layer']} нет" + ("" if layers else " (нужен clip_id)"))
        props = layer.get("props") or {}
        take = piece.get("take")
        if take not in (None, ""):
            takes = props.get("takes") or []
            if not 1 <= int(take) <= len(takes):
                raise ToolError(f"у слоя {piece['layer']} дублей {len(takes)}: take 1…{len(takes)}")
            ref = takes[int(take) - 1].get("asset_id")
            label = f"{piece['layer']} дубль {int(take)}"
        else:
            ref, label = props.get("asset_id"), str(piece["layer"])
        row = VL.asset_row(store, ref)
        if row is None:
            raise ToolError(f"у слоя {piece['layer']} нет файла библиотеки")
    else:
        raise ToolError("кусок: asset_id (файл) или layer (слой-голос клипа, take — дубль)")
    if not row.get("file_path") or not Path(row["file_path"]).is_file():
        raise ToolError(f"файл {row['id']} пропал с диска")
    return row, label


def _check_scope(store: Any, row: dict, cctx: ToolContext | None, project_hint: int | None) -> None:
    from app import asset_scope as AS

    if cctx is not None:
        project = AS.clip_project(store, cctx.plan_id)
        if not AS.allowed(row, project) and int(row["id"]) not in AS.render_asset_ids(
                store.get_clip_plan(cctx.plan_id, include_segments=False).get("render_settings")):
            raise ToolError(AS.refusal(store, row, project))
    elif project_hint is not None and not AS.allowed(row, project_hint):
        raise ToolError(AS.refusal(store, row, project_hint, "работа"))


def _words(row: dict) -> list[dict]:
    from app import voice_asr as A

    return A.transcribe(Path(row["file_path"]))


def resolve(store: Any, pieces: Any, layers: dict[str, dict], cctx: ToolContext | None = None,
            project_hint: int | None = None) -> list[S.Cut]:
    """Куски аргумента → что вырезать (секунды файла). По словам — Whisper файла (кэш app/voice_asr.py)."""
    from app import voice_layers as VL

    if not isinstance(pieces, list) or not pieces:
        raise ToolError("pieces: список кусков [{asset_id | layer, from/to | text | word_from/word_to}]")
    if len(pieces) > S.MAX_PIECES:
        raise ToolError(f"кусков больше {S.MAX_PIECES}")
    cuts = []
    for n, piece in enumerate(pieces, 1):
        if not isinstance(piece, dict):
            raise ToolError(f"кусок {n}: объект {{asset_id | layer, from/to | text}}")
        row, label = source_of(store, piece, layers)
        _check_scope(store, row, cctx, project_hint)
        duration = VL.asset_seconds(store, row["id"]) or 0.0
        text, meta = "", {"asset_id": int(row["id"])}
        if piece.get("text") or piece.get("word_from") not in (None, ""):
            words = _words(row)
            if not words:
                raise ToolError(f"кусок {n}: в {label} не распознано ни слова — бери from/to")
            if piece.get("text"):
                try:
                    i, j, share = S.find_words(words, str(piece["text"]))
                except S.SpliceError as exc:
                    raise ToolError(f"кусок {n} ({label}): {exc}") from None
                meta["match"] = share
            else:
                i = int(piece["word_from"]) - 1
                j = int(piece.get("word_to") or piece["word_from"]) - 1
                if not 0 <= i <= j < len(words):
                    raise ToolError(f"кусок {n}: слова 1…{len(words)} в {label} (word_from ≤ word_to)")
            start, end = S.word_window(words, i, j, duration or None, float(_num(piece.get("pad"), S.WORD_PAD_SEC)))
            text = " ".join(str(w.get("word") or "").strip() for w in words[i:j + 1])
            meta["words"] = [i + 1, j + 1]
        else:
            start = float(_num(piece.get("from"), 0.0) or 0.0)
            end = _num(piece.get("to"))
            end = float(end) if end is not None else (duration or None)
            if end is None:
                raise ToolError(f"кусок {n}: у {label} неизвестна длина — укажи to")
            if start < 0 or end <= start or (duration and start >= duration):
                raise ToolError(f"кусок {n}: from {start:g} – to {end:g} вне файла ({duration:.2f} с)")
            end = min(end, duration) if duration else end
        if end - start > S.MAX_PIECE_SEC:
            raise ToolError(f"кусок {n}: длиннее {S.MAX_PIECE_SEC:.0f} с")
        gap = _num(piece.get("gap_after"))
        if gap is not None and not 0 <= gap <= S.MAX_GAP_SEC:
            raise ToolError(f"кусок {n}: gap_after 0…{S.MAX_GAP_SEC:g} с")
        cuts.append(S.Cut(Path(row["file_path"]), round(start, 3), round(end, 3), label, text, gap,
                          float(_num(piece.get("gain_db"), 0.0) or 0.0), meta))
    return cuts


# --------------------------------------------------------------------------- сборка и раскладка


def _description(cuts: list[S.Cut], report: dict) -> str:
    from app.dubbing import VOICE_TEXT_MARK

    tail = f" · склейка голоса: {len(cuts)} кусков, {report['duration']:.1f} с"
    if all(c.text for c in cuts):
        body = VOICE_TEXT_MARK + " ".join(c.text for c in cuts) + "»"
        return (body + tail)[:500] if len(body) + len(tail) <= 500 else body[:500]
    return ("Склейка голоса из " + ", ".join(sorted({c.label for c in cuts})) + tail)[:500]


def make_file(store: Any, cuts: list[S.Cut], args: dict, project: int | None) -> tuple[dict, dict]:
    from app.montage_assets import assets_dir, probe_asset

    gap = _num(args.get("gap"), S.DEFAULT_GAP_SEC)
    if not 0 <= gap <= S.MAX_GAP_SEC:
        raise ToolError(f"gap: 0…{S.MAX_GAP_SEC:g} с")
    fade_ms = _num(args.get("fade_ms"), S.DEFAULT_FADE_MS)
    xfade = _num(args.get("crossfade_ms"), S.DEFAULT_CROSSFADE_MS)
    if not (0 <= fade_ms <= S.MAX_FADE_MS and 0 <= xfade <= S.MAX_FADE_MS):
        raise ToolError(f"fade_ms / crossfade_ms: 0…{S.MAX_FADE_MS:g}")
    target = args.get("target_lufs", S.TARGET_LUFS)
    target = None if target is False or target == "off" else _num(target, S.TARGET_LUFS)
    if target is not None and not -40 <= target <= -6:
        raise ToolError("target_lufs: −40…−6 (речь — около −16) или false — громкость не трогать")
    work = settings.tmp_dir / f"splice-{uuid4().hex}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        out = work / "splice.mp3"
        try:
            report = S.build(cuts, out, work, gap=gap, fade_ms=fade_ms, crossfade_ms=xfade, target_lufs=target,
                             trim_silence=args.get("trim_silence", True) is not False)
        except S.SpliceError as exc:
            raise ToolError(str(exc)) from None
        dest = assets_dir() / f"{uuid4().hex}-voice-splice.mp3"
        shutil.move(str(out), dest)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    meta = probe_asset(dest)
    label = str(args.get("label") or "").strip() or f"Склейка голоса: {len(cuts)} кусков"
    asset = store.create_montage_asset(
        kind="audio", label=label[:120], description=_description(cuts, report), tags="озвучка, склейка голоса",
        file_path=str(dest), original_filename=dest.name, mime_type="audio/mpeg", size_bytes=dest.stat().st_size,
        project_id=project, **{**meta, "width": 0, "height": 0})
    return asset, report


def place(cctx: ToolContext, asset: dict, seconds: float, args: dict) -> dict:
    """Склейка в клип: в слой ``to_layer`` (новым дублем) или новым слоем-голосом с секунды ``at``."""
    from app import agent_tools as T

    layers = _layers(cctx)
    target = str(args.get("to_layer") or "").strip()
    if target:
        layer = layers.get(target)
        if layer is None or layer.get("type") != "audio":
            raise ToolError(f"слоя-звука {target} нет в клипе")
        props = layer.get("props") or {}
        takes = [dict(t) for t in props.get("takes") or []] or [{"asset_id": props.get("asset_id")}]
        current = takes[min(len(takes), int(props.get("take") or 1)) - 1]
        takes = [t for t in takes if not t.get("splice") or t is current]  # прежняя склейка уступает новой
        if len(takes) >= MAX_TAKES:  # дублей в слое не больше 5: выбранный сейчас остаётся
            takes = takes[:MAX_TAKES - 1] if current in takes[:MAX_TAKES - 1] else takes[:MAX_TAKES - 2] + [current]
        takes.append({"asset_id": int(asset["id"]), "splice": True})
        start = float(layer.get("start") or 0.0)
        patch = {"end": round(start + seconds, 3), "props": {"asset_id": str(asset["id"]), "takes": takes,
                                                              "take": len(takes), "offset": 0}}
        layer_id = target
        result, ok = T.run_tool(cctx, "update_layer", {"id": target, "patch": patch})
    else:
        at = _num(args.get("at"))
        if at is None or at < 0:
            raise ToolError("at — секунда клипа (шкала clip), куда поставить склейку; или to_layer")
        numbers = [int(k[len(LAYER_PREFIX):]) for k in layers if k.startswith(LAYER_PREFIX) and k[len(LAYER_PREFIX):].isdigit()]
        layer_id = f"{LAYER_PREFIX}{max(numbers or [0]) + 1}"
        start = round(float(at), 3)
        result, ok = T.run_tool(cctx, "add_layers", {"layers": [{
            "id": layer_id, "type": "audio", "name": "Голос: склейка", "start": start, "end": round(start + seconds, 3),
            "props": {"asset_id": str(asset["id"]), "mode": "track", "role": "voice", "volume": 1.0,
                      "fadeOut": 0.03}}]})
    if not ok:
        raise ToolError(f"склейка не встала в клип: {(result or {}).get('error') if isinstance(result, dict) else result}")
    return {"layer": layer_id, "start": start, "end": round(start + seconds, 3), "clip_id": cctx.plan_id}


def h_voice_splice(ctx: ToolContext, args: dict) -> dict:
    from app.asset_scope import clip_project

    cctx = clip_ctx(ctx, args)
    placing = bool(args.get("to_layer") or args.get("at") not in (None, ""))
    if placing and cctx is None:
        raise ToolError("поставить в клип (to_layer / at) — нужен clip_id")
    hint = getattr(ctx, "project_hint", None)
    cuts = resolve(ctx.store, args.get("pieces"), _layers(cctx), cctx, hint)
    if args.get("dry_run"):
        return {"ok": True, "status": "plan", "pieces": [
            {"n": k + 1, "source": c.label, "from": c.start, "to": c.end, **({"text": c.text} if c.text else {}),
             **c.meta} for k, c in enumerate(cuts)],
                "note": "так будут вырезаны куски (до среза тишины); собрать — тот же вызов без dry_run"}
    project = clip_project(ctx.store, cctx.plan_id) if cctx is not None else hint
    if placing:
        cctx.before_change()
    asset, report = make_file(ctx.store, cuts, args, project)
    out = {"ok": True, "status": "done", "asset_id": int(asset["id"]), "url": asset.get("url"), **report}
    if placing:
        out["placed"] = place(cctx, asset, float(report["duration"]), args)
        out["next"] = ("субтитры — snap_subtitles_to_speech (встанут на склейку), потом check_voiceover; слой длиннее "
                       "прежнего — проверь, не наехал ли на следующую фразу")
        out["fix_calls"] = [{"tool": "snap_subtitles_to_speech", "args": {}}, {"tool": "check_voiceover", "args": {}}]
    else:
        out["next"] = ("послушай по url; в клип — тот же вызов с clip_id и to_layer (заменить голос слоя, прежний "
                       "останется дублем) или at (новым слоем), либо add_layers с asset_id")
    return out


def h_voice_words(ctx: ToolContext, args: dict) -> dict:
    cctx = clip_ctx(ctx, args)
    row, label = source_of(ctx.store, args, _layers(cctx))
    _check_scope(ctx.store, row, cctx, getattr(ctx, "project_hint", None))
    words = _words(row)
    return {"ok": True, "asset_id": int(row["id"]), "source": label, "url": row.get("url"),
            "duration": round(float(row.get("duration_sec") or 0), 2), "text": " ".join(str(w["word"]) for w in words),
            "words": [{"n": k + 1, "word": w["word"], "start": round(float(w["start"]), 2),
                       "end": round(float(w["end"]), 2)} for k, w in enumerate(words)],
            "note": "куски для voice_splice: word_from/word_to (номера n), text (слова подряд) или from/to (секунды)"}


_SOURCE = {
    "asset_id": {"type": ["integer", "string"], "description": "файл библиотеки (дубль tts_preview / add_voiceover, "
                                                               "запись голоса)"},
    "layer": {"type": "string", "description": "слой-голос клипа (vo_N) — его файл; нужен клип"},
    "take": {"type": "integer", "minimum": 1, "description": "дубль слоя (voice_takes) с 1"},
}
_PIECE = {"type": "object", "properties": {
    **_SOURCE,
    "from": {"type": "number", "minimum": 0, "description": "секунда файла, откуда брать"},
    "to": {"type": "number", "minimum": 0, "description": "секунда файла, докуда (нет — до конца)"},
    "text": {"type": "string", "description": "слова подряд, как в речи файла: найдутся распознаванием"},
    "word_from": {"type": "integer", "minimum": 1, "description": "номер первого слова (voice_words)"},
    "word_to": {"type": "integer", "minimum": 1, "description": "номер последнего слова (включительно)"},
    "pad": {"type": "number", "minimum": 0, "maximum": 0.5, "description": "запас вокруг слов, с (0.08)"},
    "gap_after": {"type": "number", "minimum": 0, "maximum": S.MAX_GAP_SEC,
                  "description": "пауза после этого куска, с (нет — общий gap; 0 — кроссфейд)"},
    "gain_db": {"type": "number", "minimum": -20, "maximum": 20, "description": "добавка громкости куска, дБ"}}}
_CLIP = {"type": "integer", "description": "клип: откуда брать layer и куда ставить (to_layer / at)"}


def tools() -> list[Tool]:
    return [
        Tool(
            "voice_splice", "Склеиваю голос",
            "Склейка голоса: удачные куски из нескольких дублей TTS, проб голоса или записи → ОДИН файл. pieces "
            "[{asset_id | layer (+take), from/to | text | word_from/word_to, gap_after?, gain_db?}] по порядку: "
            "кусок по секундам, по словам распознавания (text — слова подряд; номера — voice_words) — края по словам с "
            "запасом, чужой слог не захватывается. Сборка: тишина по краям кусков срезана, каждый кусок к одной "
            "громкости (target_lufs −16; false — не трогать), стыки без щелчков: gap (0.15 с) тишины с короткими "
            "затуханиями (fade_ms 12), gap 0 — кроссфейд crossfade_ms (40). Результат — файл библиотеки (url, "
            "asset_id, LUFS, пик, где лежит каждый кусок); с clip_id: to_layer «vo_3» — склейка становится голосом "
            "этого слоя (прежний файл остаётся дублем, voice_takes вернёт), at — новым слоем-голосом vo_N с этой "
            "секунды клипа. dry_run — только показать, что вырежется. Бесплатно (ffmpeg и Whisper локально). "
            "/ Splice the best parts of several voice takes into one track: crossfades, loudness match, no clicks.",
            _obj({"pieces": {"type": "array", "items": _PIECE, "minItems": 1, "maxItems": S.MAX_PIECES},
                  "gap": {"type": "number", "minimum": 0, "maximum": S.MAX_GAP_SEC,
                          "description": "пауза между кусками, с (0.15; 0 — кроссфейд)"},
                  "crossfade_ms": {"type": "number", "minimum": 0, "maximum": S.MAX_FADE_MS},
                  "fade_ms": {"type": "number", "minimum": 0, "maximum": S.MAX_FADE_MS},
                  "target_lufs": {"type": ["number", "boolean"], "description": "громкость каждого куска, LUFS "
                                                                                 "(−16); false — не выравнивать"},
                  "trim_silence": {"type": "boolean", "description": "срезать тишину по краям кусков (да)"},
                  "label": {"type": "string", "maxLength": 120},
                  "clip_id": _CLIP,
                  "to_layer": {"type": "string", "description": "слой-голос клипа, в который поставить склейку"},
                  "at": {"type": "number", "minimum": 0, "description": "секунда клипа: новым слоем-голосом"},
                  "dry_run": {"type": "boolean"}}, ["pieces"]),
            h_voice_splice, mutating=True, scope="global", cost=("cpu",),
            label=lambda a: f"Склеиваю голос: {len(a.get('pieces') or [])} кусков",
        ),
        Tool(
            "voice_words", "Слова в голосе",
            "Слова файла голоса с временем (Whisper локально, кэш): asset_id или layer (+take, нужен clip_id) → "
            "words [{n, word, start, end}] — по ним выбирать куски voice_splice (word_from/word_to или text). "
            "/ Words with timings of a voice file (for voice_splice).",
            _obj({**_SOURCE, "clip_id": _CLIP}),
            h_voice_words, scope="global", cost=("cpu",),
            label=lambda a: "Слушаю слова голоса",
        ),
    ]
