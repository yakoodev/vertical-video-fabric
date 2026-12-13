"""🤖 ИИ-монтаж: an agent that re-edits one clip through its clip file.

The model sees the clip as the editor does — its pieces (source timecodes), the
spoken lines around each piece with exact times and the pauses between them,
and, once the clip was rendered, the QC report of the last render. It answers
with a new list of pieces (hook first, dead air and filler trimmed, long pieces
jump-cut at pauses), a transition, subtitles on/off, a cover frame and a short
rationale. The proposal goes through ``validate_spec`` — the same all-or-nothing
check a human edit goes through — and any problems are sent back to the model to
fix (the agent loop). Nothing is written until the owner applies it.

Framing survives the re-cut: every new piece takes the focus track of the
original piece(s) it overlaps, re-based to its own start (the tracks are stored
relative to piece start, the source timeline is absolute).
"""

from __future__ import annotations

import json
from typing import Any, Callable

from app.ai.gemini import GeminiClient, _extract_response_text
from app.clip_spec import MAX_PIECES, SpecError, export_spec, validate_spec
from app.pacing_rules import PROMPT_RULES as PACING_PROMPT
from app.settings import settings
from app.store import MAX_SEGMENT_DURATION_SEC, MIN_SEGMENT_DURATION_SEC
from app.transitions import FRAG_REJECTED, SFX_KINDS, TRANSITIONS

CONTEXT_PAD_SEC = 10.0  # the model may extend a piece this far to finish a phrase
# Клип короче этого не смотрят: агент любит резать «мусор» до огрызка на 15 с.
MIN_MONTAGE_TOTAL_SEC = 30.0
# И даже длинный клип нельзя ужимать сильнее, чем до этой доли исходного.
MIN_MONTAGE_KEEP_RATIO = 0.7
PAUSE_SEC = 0.8  # gaps between lines at least this long are listed as pauses
MAX_ATTEMPTS = 3
MAX_LINES = 400

RULES = f"""\
Ты — монтажёр вертикальных клипов (YouTube Shorts / TikTok / Reels). Тебе дан один клип:
его куски (таймкоды в секундах ИСХОДНОГО видео), реплики вокруг каждого куска с точным
временем, паузы между репликами и, если есть, отчёт QC последнего рендера.

Перемонтируй клип, чтобы его досматривали:
1. ХУК: первые 1–2 секунды должны цеплять — самая сильная фраза/реакция. Можно поставить
   сильный кусок первым или подрезать начало до момента, где уже что-то происходит.
2. Убери мёртвое: паузы, «эээ», повторы, уход в другую тему, тишину в начале и в конце.
   Длинный кусок с паузами внутри разрежь на несколько кусков по паузам (jump-cut).
3. Не режь посреди фразы: границы ставь на начало/конец реплик (±0.1 с).
4. Смысл и развязка должны остаться: не выкидывай панчлайн и контекст, без которого не смешно.
   Клип КОНЧАЕТСЯ развязкой (панчлайн, реакция, вывод) + ~0.5–1 с реакции после неё. Всё, что после
   развязки (нейтральная фраза, начало новой темы), — отрезай; финал «ни о чём» — брак.
5. Итоговая длина: 35–75 с — то, что досматривают. Никогда не больше 175 с и
   НИКОГДА короче 30 с (и не короче 70% исходной длины клипа): вырезать мусор —
   да, превращать клип в 15-секундный огрызок — нет. Если резать нечего, верни
   клип почти как есть.
6. Бой в игре — история целиком: от первого урона до последнего нока/убийства и реакции. Не выкидывай
   ноки из середины боя и его начало; режь только пробежку, лут, возрождение, камеру в пустоту.
{PACING_PROMPT}

Ограничения (иначе правка не пройдёт проверку):
- каждый кусок {MIN_SEGMENT_DURATION_SEC}–{MAX_SEGMENT_DURATION_SEC} с, не больше {MAX_PIECES} кусков;
- куски берутся только из переданных окон реплик (исходный кусок ± {CONTEXT_PAD_SEC:.0f} с);
- source_piece — номер исходного куска (с 0), из которого взят новый кусок.
- transition.type: одно из {", ".join(TRANSITIONS)}; sfx: одно из {", ".join(SFX_KINDS)}.
  Для одного куска переход не важен. Мемный монтаж — whip/zoompunch/glitch/flash + whoosh; запись
  игры и бои под песню (мувик) — frag (срез по движению камеры, косые панели, искры), без flash и zoompunch;
  «прошло время» — fadeblack. Склейки внутри одной сцены (вырезанная пауза) всё равно
  останутся встык — эффект тратится только на смену сцены, так что бери резкий.
- cover: номер НОВОГО куска и секунды от его начала — кадр с самой яркой эмоцией.
- rationale: 2–5 коротких пунктов по-русски, что и зачем изменил.
Если клип уже хорош — верни его почти без изменений и так и скажи в rationale.

«Файлы для монтажа» (library): если библиотека НЕ пуста — почти всегда стоит вставить 1–3 файла
в самые подходящие моменты (реакция на панчлайн, «bruh» на провал, мем-стоп-кадр). Вставка: asset_id из
library, piece — номер НОВОГО куска (с 0), offset — секунды от начала этого куска, duration
0.5–4 с (не длиннее самого файла, если это видео/звук), mode: full (мем на весь кадр), pip (окно
поверх клипа) или sound (только звук), reason — зачем. Не вставляй ради вставки: только где
файл по описанию реально усиливает момент; не перекрывай ключевую фразу мемом на весь кадр.
Если в библиотеке НЕТ подходящего файла, а картинка сильно усилила бы момент — закажи её в
wanted_images, и сервис добудет её сам: label (короткое название), when (когда уместна), куда
поставить (piece, offset, duration, mode) и ОДИН из двух способов:
• search_query — что найти в интернете. Так заказывай готовое: мем-реакцию, известную картинку,
  фото предмета или места («шокированный кот мем», «уставший кот gif», «знак стоп»). Пиши запрос
  так, как его вбивают в поиск картинок.
• prompt — что нарисовать, если готовой картинки не бывает или нужна своя простая графика
  (стрелка, подпись, табличка, схема). Рисуется ОРИГИНАЛ: никаких реальных людей, известных
  персонажей, логотипов и брендов.
Заполняй оба поля: search_query — чем искать, prompt — чем заменить, если не найдётся (пустая
строка, если способ не нужен). Максимум 2 заказа, только если правда нужно.
Верни ТОЛЬКО JSON по схеме.
"""

def _plan_format(store: Any, clip_plan_id: int) -> str:
    """Формат вывода клипа (render_settings.format; нет — 9:16)."""
    from app.formats import settings_render_format

    try:
        return settings_render_format(store.get_clip_plan(clip_plan_id).get("render_settings"))
    except Exception:  # noqa: BLE001 - фейковые хранилища тестов и старые планы — как 9:16
        return "9:16"


def rules_for_format(fmt: str, store: Any = None) -> str:
    """RULES под формат клипа: 9:16 / 1:1 / 4:5 — прежний текст; 16:9 — горизонтальное
    видео YouTube (не шортс), итоговая длина — сколько нужно истории, до потолка
    LANDSCAPE_MAX_CLIP_SECONDS (настройка landscape_max_clip_sec)."""
    if fmt != "16:9":
        return RULES
    from app.ai.service import _landscape_max_clip_sec

    limit = max(60.0, _landscape_max_clip_sec(store) if store is not None else settings.landscape_max_clip_seconds)
    return RULES.replace(
        "Ты — монтажёр вертикальных клипов (YouTube Shorts / TikTok / Reels).",
        "Ты — монтажёр роликов YouTube; этот клип выйдет ГОРИЗОНТАЛЬНЫМ видео 16:9 (обычное видео, не шортс).",
    ).replace(
        "5. Итоговая длина: 35–75 с — то, что досматривают. Никогда не больше 175 с и",
        "5. Итоговая длина: сколько нужно истории, без воды (горизонтальному ролику можно дольше\n"
        f"   шортса). Никогда не больше {limit:.0f} с и",
    )


MAX_AI_INSERTS = 3
MAX_WANTED_IMAGES = 2
MAX_LIBRARY = 60


def _schema() -> dict[str, Any]:
    piece = {
        "type": "object",
        "properties": {
            "source_piece": {"type": "integer"},
            "start_sec": {"type": "number"},
            "end_sec": {"type": "number"},
            "title": {"type": "string"},
        },
        "required": ["source_piece", "start_sec", "end_sec", "title"],
        "propertyOrdering": ["source_piece", "start_sec", "end_sec", "title"],
    }
    return {
        "type": "object",
        "properties": {
            "pieces": {"type": "array", "items": piece},
            "transition": {
                "type": "object",
                "properties": {"type": {"type": "string"}, "sfx": {"type": "string"}},
                "required": ["type", "sfx"],
            },
            "subtitles": {"type": "boolean"},
            "cover": {
                "type": "object",
                "properties": {"piece": {"type": "integer"}, "offset": {"type": "number"}},
                "required": ["piece", "offset"],
            },
            "rationale": {"type": "array", "items": {"type": "string"}},
            "wanted_images": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "prompt": {"type": "string"},
                        "search_query": {"type": "string"},
                        "label": {"type": "string"},
                        "when": {"type": "string"},
                        "piece": {"type": "integer"},
                        "offset": {"type": "number"},
                        "duration": {"type": "number"},
                        "mode": {"type": "string"},
                    },
                    "required": [
                        "prompt",
                        "search_query",
                        "label",
                        "when",
                        "piece",
                        "offset",
                        "duration",
                        "mode",
                    ],
                },
            },
            "inserts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "asset_id": {"type": "integer"},
                        "piece": {"type": "integer"},
                        "offset": {"type": "number"},
                        "duration": {"type": "number"},
                        "mode": {"type": "string"},
                        "reason": {"type": "string"},
                    },
                    "required": ["asset_id", "piece", "offset", "duration", "mode", "reason"],
                },
            },
        },
        "required": ["pieces", "transition", "subtitles", "cover", "rationale"],
        "propertyOrdering": ["pieces", "transition", "subtitles", "cover", "rationale"],
    }


def build_context(store: Any, clip_plan_id: int) -> tuple[dict, dict]:
    """(current clip file, what the model sees)."""
    from app.asset_scope import clip_project, visible_assets

    spec = export_spec(store, clip_plan_id)
    try:
        cues = store.get_source_transcript(int(spec["source"]["id"]))
    except KeyError:
        cues = []
    duration = float(spec["source"].get("duration_sec") or 0) or None
    pieces = []
    for index, piece in enumerate(spec["pieces"]):
        lo = max(0.0, piece["start_sec"] - CONTEXT_PAD_SEC)
        hi = piece["end_sec"] + CONTEXT_PAD_SEC
        if duration:
            hi = min(duration, hi)
        lines, pauses, prev_end = [], [], None
        for cue in cues:
            try:
                a, b = float(cue["start"]), float(cue["end"])
            except (KeyError, TypeError, ValueError):
                continue
            if b <= lo or a >= hi:
                continue
            if prev_end is not None and a - prev_end >= PAUSE_SEC:
                pauses.append([round(prev_end, 2), round(a, 2)])
            prev_end = b
            lines.append({"start": round(a, 2), "end": round(b, 2), "text": str(cue.get("text") or "").strip()})
        pieces.append(
            {
                "index": index,
                "title": piece["title"],
                "start_sec": piece["start_sec"],
                "end_sec": piece["end_sec"],
                "window": [round(lo, 2), round(hi, 2)],
                "lines": lines[:MAX_LINES],
                "pauses": pauses,
            }
        )
    last_qc = next((r.get("qc") for r in reversed(spec.get("renders") or []) if r.get("qc")), None)
    library = []
    if hasattr(store, "list_montage_assets"):
        # Только общие файлы и файлы проекта клипа (app/asset_scope.py): library_ids отсеют всё остальное.
        # Неодобренные видеомемы ИИ не видит (app/video_memes.py); у одобренных в описании — когда и что сказано.
        from app.video_memes import unapproved_asset_ids

        hidden = unapproved_asset_ids(store) if hasattr(store, "db") else set()
        usable = [a for a in visible_assets(store, clip_project(store, clip_plan_id)) if int(a["id"]) not in hidden]
        for a in usable[:MAX_LIBRARY]:
            library.append(
                {
                    "asset_id": a["id"],
                    "kind": a["kind"],
                    "label": a["label"],
                    "when": a.get("description") or "",
                    "tags": a.get("tags") or "",
                    "sec": round(float(a.get("duration_sec") or 0), 1),
                }
            )
    context = {
        "title": spec["title"],
        "description": spec["description"],
        "total_sec": round(sum(p["end_sec"] - p["start_sec"] for p in spec["pieces"]), 1),
        "pieces": pieces,
        "transition": spec["render"]["transition"],
        "subtitles_on": spec["render"]["subs_on"],
        "last_render_qc": last_qc,
        "has_transcript": bool(cues),
        "library": library,
        "current_inserts": spec["render"].get("inserts") or [],
    }
    return spec, context


def _abs_focus(spec: dict) -> list[tuple[float, float, float, list]]:
    """[(abs_start, abs_end, piece_start, focus)] of the original pieces."""
    return [(p["start_sec"], p["end_sec"], p["start_sec"], p.get("focus") or []) for p in spec["pieces"]]


def carry_focus(spec: dict, start: float, end: float) -> list[dict] | None:
    """Focus track for a new piece [start, end) from the original pieces it overlaps."""
    points: list[dict] = []
    for a, b, base, focus in _abs_focus(spec):
        if b <= start or a >= end:
            continue
        for p in focus:
            try:
                t_abs = base + float(p["t"])
                x = float(p["x"])
            except (KeyError, TypeError, ValueError):
                continue
            points.append({"abs": t_abs, "x": x, "cut": bool(p.get("cut"))})
    if not points:
        return None
    points.sort(key=lambda p: p["abs"])
    # value at the new piece's start: last point at/before it, else the first one
    before = [p for p in points if p["abs"] <= start]
    head = before[-1] if before else points[0]
    out = [{"t": 0.0, "x": round(head["x"], 4)}]
    for p in points:
        if start < p["abs"] < end:
            q = {"t": round(p["abs"] - start, 3), "x": round(p["x"], 4)}
            if p["cut"]:
                q["cut"] = True
            out.append(q)
    return out


def _inserts_on_timeline(pieces: list[dict], render: dict, raw: Any, library_ids: set[int] | None) -> list[dict]:
    """Place the model's (piece, offset) inserts on the new clip's own timeline.

    Pieces play back to back; a real transition overlaps neighbours by its
    duration, so every later piece starts that much earlier.
    """
    from app.montage_assets import normalize_inserts

    if not isinstance(raw, list) or not pieces:
        return list(render.get("inserts") or [])
    tr = render.get("transition") or {}
    overlap = float(tr.get("duration") or 0) if tr.get("type") not in (None, "cut") and len(pieces) > 1 else 0.0
    starts, t = [], 0.0
    for p in pieces:
        starts.append(t)
        t += (p["end_sec"] - p["start_sec"]) - overlap
    total = t + overlap
    out = []
    for item in raw[:MAX_AI_INSERTS]:
        try:
            aid = int(item["asset_id"])
            k = min(len(pieces) - 1, max(0, int(item.get("piece", 0))))
            at = starts[k] + max(0.0, float(item.get("offset", 0)))
        except (KeyError, TypeError, ValueError):
            continue
        if library_ids is not None and aid not in library_ids:
            continue  # never reference a file the owner doesn't have
        if at >= total - 0.3:
            continue
        out.append({**item, "asset_id": aid, "at": round(at, 2)})
    return normalize_inserts(out)


def to_spec(spec: dict, proposal: dict, library_ids: set[int] | None = None, gaming: bool = False) -> dict:
    """Turn the model's answer into a full clip file (keeps render settings).

    ``gaming`` — клип из записи игры: белую вспышку и зум-панч (владелец забраковал для мувиков) модель
    не получит — вместо них ``frag`` (срез по движению камеры, панели, искры)."""
    old = spec["pieces"]
    used: set[int] = set()
    pieces = []
    for raw in proposal.get("pieces") or []:
        try:
            start, end = float(raw["start_sec"]), float(raw["end_sec"])
            src = int(raw.get("source_piece", -1))
        except (KeyError, TypeError, ValueError):
            continue
        piece: dict[str, Any] = {"start_sec": round(start, 3), "end_sec": round(end, 3)}
        title = str(raw.get("title") or "").strip()
        if title:
            piece["title"] = title[:100]
        # Reuse the original segment for the FIRST piece cut from it — the rest
        # become new segments (a jump-cut splits one piece into several).
        if 0 <= src < len(old) and src not in used:
            used.add(src)
            piece["segment_id"] = old[src]["segment_id"]
        focus = carry_focus(spec, start, end)
        if focus is not None:
            piece["focus"] = focus
        pieces.append(piece)
    render = json.loads(json.dumps(spec["render"]))
    tr = proposal.get("transition") or {}
    if isinstance(tr, dict):
        if tr.get("type") in TRANSITIONS:
            render["transition"]["type"] = "frag" if gaming and tr["type"] in FRAG_REJECTED else tr["type"]
        if tr.get("sfx") in SFX_KINDS:
            render["transition"]["sfx"] = tr["sfx"]
    if isinstance(proposal.get("subtitles"), bool):
        render["subs_on"] = proposal["subtitles"]
    cover = proposal.get("cover") or {}
    if isinstance(cover, dict) and pieces:
        try:
            ci = min(len(pieces) - 1, max(0, int(cover.get("piece", 0))))
            offset = max(0.0, float(cover.get("offset", 0)))
            length = pieces[ci]["end_sec"] - pieces[ci]["start_sec"]
            render["cover"] = {
                **render.get("cover", {}),
                "mode": "frame",
                "piece": ci,
                "offset": round(min(offset, max(0.0, length - 0.1)), 2),
                "burn": True,
            }
        except (TypeError, ValueError):
            pass
    render["inserts"] = _inserts_on_timeline(pieces, render, proposal.get("inserts"), library_ids)
    wanted = []
    for item in (proposal.get("wanted_images") or [])[:MAX_WANTED_IMAGES]:
        if not isinstance(item, dict) or not str(item.get("prompt") or item.get("search_query") or "").strip():
            continue
        placed = _inserts_on_timeline(pieces, render, [{**item, "asset_id": 0}], None)
        if placed:
            wanted.append({**item, "at": placed[0]["at"], "duration": placed[0]["duration"], "mode": placed[0]["mode"]})
    notes = "🤖 ИИ-монтаж:\n" + "\n".join(f"• {r}" for r in proposal.get("rationale") or [] if str(r).strip())
    out = {
        "schema": spec["schema"],
        "title": spec["title"],
        "description": spec["description"],
        "notes": notes[:4000],
        "pieces": pieces,
        "render": render,
    }
    if wanted:
        # Not part of the clip file: the pictures are drawn when the owner applies.
        out["wanted_images"] = wanted
    return out


def _length_problems(old_spec: dict, new_spec: dict) -> list[str]:
    """Не даём агенту ужать клип до огрызка — это главная претензия к монтажу."""

    before = sum(p["end_sec"] - p["start_sec"] for p in old_spec["pieces"])
    after = sum(p["end_sec"] - p["start_sec"] for p in new_spec["pieces"])
    floor = before * MIN_MONTAGE_KEEP_RATIO
    if before > MIN_MONTAGE_TOTAL_SEC:
        # Клип был нормальной длины — ниже порога опускать его нельзя вообще.
        floor = max(floor, MIN_MONTAGE_TOTAL_SEC)
    if after + 0.5 < floor:
        return [
            f"итог {after:.1f} с — слишком коротко: было {before:.1f} с, "
            f"нужно минимум {floor:.1f} с (верни куски или не режь так сильно)"
        ]
    return []


def _in_windows(context: dict, new_spec: dict) -> list[str]:
    """Keep the agent inside the material it was shown."""
    windows = [p["window"] for p in context["pieces"]]
    problems = []
    for i, p in enumerate(new_spec["pieces"]):
        if not any(w[0] - 0.05 <= p["start_sec"] and p["end_sec"] <= w[1] + 0.05 for w in windows):
            problems.append(f"pieces[{i}]: {p['start_sec']}–{p['end_sec']} вне переданных окон реплик")
    return problems


def diff(old: dict, new: dict) -> dict:
    total = lambda s: round(sum(p["end_sec"] - p["start_sec"] for p in s["pieces"]), 1)  # noqa: E731
    return {
        "before": [{"start_sec": p["start_sec"], "end_sec": p["end_sec"], "title": p["title"]} for p in old["pieces"]],
        "after": [
            {"start_sec": p["start_sec"], "end_sec": p["end_sec"], "title": p.get("title") or ""} for p in new["pieces"]
        ],
        "total_before": total(old),
        "total_after": total(new),
        "transition": new["render"]["transition"]["type"],
        "sfx": new["render"]["transition"]["sfx"],
        "subtitles": new["render"]["subs_on"],
        "inserts": new["render"].get("inserts") or [],
        "wanted_images": new.get("wanted_images") or [],
    }


def pacing_review(store: Any, spec: dict, source_id: Any = None) -> list[str]:
    """Правила темпа (app/pacing_rules.py) для клипа-файла: сцены по кускам, хук и слова — по расшифровке
    источника (``source_id``; без него — из ``spec.source``)."""
    from app.pacing_rules import check_montage

    try:
        sid = source_id if source_id is not None else (spec.get("source") or {}).get("id")
        cues = store.get_source_transcript(int(sid))
    except Exception:  # noqa: BLE001 - без расшифровки проверяется только число сцен
        cues = []
    try:
        return check_montage(list(spec.get("pieces") or []), cues)
    except Exception:  # noqa: BLE001 - обзор — подсказка, а не причина сорвать предложение
        return []


def propose_montage(
    store: Any,
    clip_plan_id: int,
    goal: str = "",
    client: GeminiClient | None = None,
    model: str | None = None,
    on_attempt: Callable[[int, list[str]], None] | None = None,
) -> dict:
    """Ask the model for a re-edit; loop on validation problems. Writes nothing."""
    spec, context = build_context(store, clip_plan_id)
    used_model = model or settings.gemini_montage_model
    gemini = client or GeminiClient()
    from app.project_knowledge import block_for_plan

    request = rules_for_format(_plan_format(store, clip_plan_id), store)
    lore = block_for_plan(store, clip_plan_id)
    if lore:
        request += f"\n{lore}\n"
    from app.edit_presets import block_for_plan as edit_block

    edit_preset = edit_block(store, clip_plan_id)  # пресет монтажа (app/edit_presets.py): манера и правила словами
    if edit_preset:
        request += f"\n{edit_preset}\n"
    request += (f"\nПожелание владельца: {goal.strip()}\n" if goal.strip() else "") + "\nКлип (JSON):\n"
    request += json.dumps(context, ensure_ascii=False)
    contents: list[dict] = [{"role": "user", "parts": [{"text": request}]}]
    problems: list[str] = []
    try:
        from app.cut_tools_pieces import gaming_hint_for

        gaming = bool(gaming_hint_for(store, clip_plan_id))
    except Exception:  # noqa: BLE001 - фейковые хранилища тестов: не игра
        gaming = False
    for attempt in range(1, MAX_ATTEMPTS + 1):
        response = gemini.generate_content(
            used_model,
            {
                "contents": contents,
                "generationConfig": {
                    "temperature": 0.4,
                    "responseMimeType": "application/json",
                    "responseSchema": _schema(),
                },
            },
        )
        text = _extract_response_text(response)
        try:
            proposal = json.loads(text)
            new_spec = to_spec(spec, proposal, {a["asset_id"] for a in context["library"]}, gaming=gaming)
            problems = _in_windows(context, new_spec) + _length_problems(spec, new_spec)
            if not problems:
                validate_spec(store, clip_plan_id, new_spec)
        except json.JSONDecodeError:
            problems = ["ответ не JSON"]
        except SpecError as exc:
            problems = exc.problems
        if on_attempt:
            on_attempt(attempt, problems)
        if not problems:
            return {
                "spec": new_spec,
                "diff": diff(spec, new_spec),
                "rationale": [str(r) for r in proposal.get("rationale") or []],
                # Темп (хук, сцены, длина сцены по словам) — предупреждения для обзора, правку не валят.
                "pacing": pacing_review(store, new_spec, spec["source"].get("id")),
                "attempts": attempt,
                "model": used_model,
                "has_transcript": context["has_transcript"],
                "used_qc": context["last_render_qc"] is not None,
            }
        # The loop: show the model its own answer and exactly what failed.
        contents += [
            {"role": "model", "parts": [{"text": text}]},
            {"role": "user", "parts": [{"text": "Правка не прошла проверку:\n- " + "\n- ".join(problems)
                                         + "\nИсправь и верни JSON целиком."}]},
        ]
    raise RuntimeError("ИИ не смог выдать корректный монтаж: " + "; ".join(problems[:5]))


# ---- apply / undo / batch -------------------------------------------------

_EDITABLE = ("schema", "title", "description", "notes", "favorite", "pieces", "render")


def _draw_wanted(store: Any, spec: dict, clip_plan_id: int | None = None) -> dict:
    """Добываем заказанные ИИ картинки (поиск или рисунок) и ставим их вставками.

    Файлы остаются в библиотеке: следующий клип возьмёт их оттуда, не тратя
    ни поиск, ни генерацию.
    """
    from app.ai.asset_generate import obtain_assets
    from app.montage_assets import normalize_inserts

    wishes = spec.pop("wanted_images", None)
    if not wishes:
        return spec
    from app.formats import settings_render_format

    fmt = settings_render_format(spec.get("render"))
    from app.asset_scope import clip_project

    project_id = clip_project(store, clip_plan_id) if clip_plan_id is not None else None
    made = obtain_assets(store, wishes, project_id=project_id, **({"output_format": fmt} if fmt != "9:16" else {}))
    if not made:
        return spec
    extra = []
    for asset in made:
        wish = asset["wish"]
        name = wish.get("label") or wish.get("search_query") or wish.get("prompt", "")
        if asset["origin"] == "found":
            reason = f"ИИ нашёл в интернете ({asset['source']}): {name[:60]}"
        else:
            reason = f"ИИ нарисовал: {name[:60]}"
        extra.append(
            {
                "asset_id": asset["id"],
                "at": wish.get("at", 0),
                "duration": wish.get("duration", 1.5),
                "mode": wish.get("mode", "pip"),
                "reason": reason,
            }
        )
    render = spec.get("render") or {}
    render["inserts"] = normalize_inserts([*(render.get("inserts") or []), *extra])
    spec["render"] = render
    return spec


def apply_montage(store: Any, clip_plan_id: int, spec: dict) -> tuple[dict, list[str]]:
    """Apply an AI re-edit, keeping the pre-AI clip file for «↩ Откатить».

    Only the FIRST AI edit is backed up: after «Ещё вариант» → apply again, the
    undo still returns to the owner's own version, not to an earlier AI one.
    """
    from app.clip_spec import apply_spec

    spec = _draw_wanted(store, dict(spec), clip_plan_id)
    if store.get_clip_plan_montage_backup(clip_plan_id) is None:
        current = export_spec(store, clip_plan_id)
        store.set_clip_plan_montage_backup(clip_plan_id, {k: current[k] for k in _EDITABLE if k in current})
    # Недоделанные слои из автосохранения не должны блокировать применение:
    # моушн-часть только нормализуется (как при откате).
    from app.human_edits import AGENT, acting_as

    # Пересборка ИИ целиком: запертое и закреплённое человеком возвращается как было, без отказа.
    with acting_as(AGENT, soft=True):
        return apply_spec(store, clip_plan_id, spec, check_motion=False)


def undo_montage(store: Any, clip_plan_id: int) -> tuple[dict, list[str]]:
    from app.clip_spec import apply_spec

    backup = store.get_clip_plan_montage_backup(clip_plan_id)
    if backup is None:
        raise KeyError(f"no AI montage to undo for clip plan {clip_plan_id}")
    own = {seg["id"] for seg in store.get_clip_plan(clip_plan_id).get("segments") or []}
    # Pieces the AI dropped are no longer this clip's segments: restore them as
    # new pieces with the same timecodes, title and framing.
    pieces = []
    for piece in backup.get("pieces") or []:
        piece = dict(piece)
        if piece.get("segment_id") not in own:
            piece.pop("segment_id", None)
        pieces.append(piece)
    # Откат обязан вернуть снимок как есть (как Ctrl+Z), без отказа из-за слоёв.
    result = apply_spec(store, clip_plan_id, {**backup, "pieces": pieces}, check_motion=False)
    store.set_clip_plan_montage_backup(clip_plan_id, None)
    return result


import threading  # noqa: E402 - batch section
import time  # noqa: E402
import uuid  # noqa: E402

_JOBS: dict[str, dict] = {}
_JOBS_LOCK = threading.Lock()
BATCH_WORKERS = 3
# Моушн-монтаж агентом (хук, субтитры, панчлайны, звук, мемы) — по одному клипу
# за раз: агент может распознавать речь, а память машины небольшая.
_POLISH_LOCK = threading.Lock()
_RENDER_LOCK = threading.Lock()
POLISH_MESSAGE = (
    "Смонтируй этот клип по-взрослому: хук, субтитры, панчлайны, звук, наезды, "
    "мем или гифка из интернета на самой смешной реакции."
)


def polish_with_agent(store: Any, clip_plan_id: int, goal: str = "") -> dict:
    """Довести склеенный клип ИИ-монтажёром (app.ai.editor_agent), как владелец руками."""
    from app.ai.editor_agent import run_agent

    from app.agent_tools import refit_inserts

    message = POLISH_MESSAGE + (f" Цель: {goal}" if goal else "")
    with _POLISH_LOCK:
        report = run_agent(store, clip_plan_id, message)
    # Мемы первого шага ставились до субтитров — разводим их с текстом.
    refit_inserts(store, clip_plan_id)
    return report


def montage_many(
    store: Any,
    clip_plan_ids: list[int],
    goal: str = "",
    render: Callable[[int], Any] | None = None,
    progress: Callable[[dict], None] | None = None,
    propose: Callable[..., dict] | None = None,
    on_items: Callable[[list[dict]], None] | None = None,
    polish: Callable[..., dict] | None = None,
) -> list[dict]:
    """Propose + apply (+ polish) (+ render) for several clips, 3 at a time. Never raises:
    each clip's outcome is reported in its item.

    ``polish`` — второй проход: моушн-монтаж агентом (``polish_with_agent``).
    Его сбой клип не роняет — остаётся склейка, ошибка в ``polish_error``."""
    from concurrent.futures import ThreadPoolExecutor

    propose = propose or propose_montage
    items = []
    for pid in dict.fromkeys(int(p) for p in clip_plan_ids):
        try:
            title = store.get_clip_plan(pid, include_segments=False).get("title") or f"Клип #{pid}"
        except KeyError:
            title = f"Клип #{pid}"
        items.append({"plan_id": pid, "title": title, "status": "queued"})
    if on_items:
        on_items(items)  # the live list: callers watch it fill in

    def one(item: dict) -> None:
        item["status"] = "thinking"
        if progress:
            progress(item)
        try:
            proposal = propose(store, item["plan_id"], goal=goal)
            _, changes = apply_montage(store, item["plan_id"], proposal["spec"])
            item.update(
                total_before=proposal["diff"]["total_before"],
                total_after=proposal["diff"]["total_after"],
                pieces_after=len(proposal["diff"]["after"]),
                changes=changes,
                rationale=proposal.get("rationale") or [],
            )
            if polish:
                item["status"] = "polishing"
                if progress:
                    progress(item)
                try:
                    report = polish(store, item["plan_id"], goal=goal)
                    item["polish"] = str((report or {}).get("text") or "")[:1500]
                except Exception as exc:  # noqa: BLE001 - без моушна клип всё равно годен
                    item["polish_error"] = str(exc)[:300]
            if render:
                item["status"] = "rendering"
                if progress:
                    progress(item)
                with _RENDER_LOCK:  # рендер тяжёлый: по одному, иначе память машины кончается
                    clip = render(item["plan_id"])
                item["clip_id"] = (clip or {}).get("id") if isinstance(clip, dict) else None
            item["status"] = "done"
        except Exception as exc:  # noqa: BLE001 - one clip never stops the batch
            item["status"] = "failed"
            item["error"] = str(exc)[:300]
        if progress:
            progress(item)

    with ThreadPoolExecutor(max_workers=max(1, min(BATCH_WORKERS, len(items) or 1))) as pool:
        list(pool.map(one, items))
    return items


def start_montage_job(
    store: Any,
    source_id: int,
    clip_plan_ids: list[int],
    goal: str = "",
    render: Callable[[int], Any] | None = None,
    polish: bool = False,
) -> dict:
    from app import modules

    modules.require("ai_montage", store)  # «Авто» с ИИ-монтажом при выключенном модуле — понятная ошибка
    job = {
        "id": uuid.uuid4().hex[:12],
        "source_id": source_id,
        "goal": goal,
        "render": render is not None,
        "polish": polish,
        "status": "running",
        "started_at": time.time(),
        "items": [],
    }
    with _JOBS_LOCK:
        _JOBS[job["id"]] = job
        # Keep the registry small: the newest 20 jobs are plenty to look back at.
        for old in sorted(_JOBS.values(), key=lambda j: j["started_at"])[:-20]:
            _JOBS.pop(old["id"], None)

    def run() -> None:
        def on_progress(_item: dict) -> None:
            job["updated_at"] = time.time()

        try:
            items = montage_many(
                store,
                clip_plan_ids,
                goal=goal,
                render=render,
                progress=on_progress,
                on_items=lambda live: job.__setitem__("items", live),
                polish=polish_with_agent if polish else None,
            )
            job["items"] = items
            job["status"] = "done"
        except Exception as exc:  # noqa: BLE001
            job["status"] = "failed"
            job["error"] = str(exc)[:300]
        job["finished_at"] = time.time()

    # Items are visible (queued) immediately, and filled in as the workers go.
    job["items"] = [{"plan_id": int(p), "status": "queued"} for p in dict.fromkeys(clip_plan_ids)]
    threading.Thread(target=run, name=f"ai-montage-{job['id']}", daemon=True).start()
    return job_view(job["id"])


def job_view(job_id: str) -> dict:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            raise KeyError(f"ai montage job not found: {job_id}")
        view = json.loads(json.dumps(job, default=str))
    items = view.get("items") or []
    view["done"] = sum(1 for i in items if i.get("status") in {"done", "failed"})
    view["failed"] = sum(1 for i in items if i.get("status") == "failed")
    view["total"] = len(items)
    return view


def latest_job_for_source(source_id: int) -> dict | None:
    with _JOBS_LOCK:
        jobs = [j for j in _JOBS.values() if j["source_id"] == source_id]
    if not jobs:
        return None
    return job_view(max(jobs, key=lambda j: j["started_at"])["id"])
