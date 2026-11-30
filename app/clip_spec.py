"""The clip file (``vvf.clip/1``): one editable JSON document per clip.

Why a file: the service cuts and renders on its own, but the owner wants two
more ways in — edit a clip by hand before rendering, and let an outside agent
(Claude / Codex, see ``docs/AGENTS.md`` and ``tools/vvf.py``) improve a clip
without knowing the service's internals. Both use the same document:

    GET  /api/clip-plans/{id}/spec     → the file
    PUT  /api/clip-plans/{id}/spec     → validate the whole file, then apply it
    POST /api/clip-plans/{id}/render   → render with what the file says
    GET  /api/clips/{id}               → result, incl. the QC report

One edit, one file; everything else is derived from it. Read-only parts
(``source``, ``renders``) are there so the editor of the file sees context —
they are ignored on PUT.

Pieces (``pieces``) are the ordered parts of the clip, cut from the source:
* keep ``segment_id`` to edit an existing piece,
* drop ``segment_id`` (or set null) to add a new piece,
* leave a piece out to remove it from the clip.
A piece shared with another clip is copied before its timing changes, so an
edit never leaks into a clip you did not open.

The PUT is all-or-nothing: every check runs before the first write.
"""

from __future__ import annotations

import re
from typing import Any

from app.clip_settings import normalize_render_settings
from app.cuts import MAX_CUTS, MIN_CUT_SEC, normalize_cuts, validate_cuts
from app.motion import normalize_camera, normalize_layers, validate_camera, validate_layers
from app.store import MAX_SEGMENT_DURATION_SEC, MIN_PIECE_DURATION_SEC, AppStore
from app.video_crop import FIT_MIN_W, fit_problem, normalize_fit

_MISSING = object()  # ключа нет в файле — поле куска не трогаем

SCHEMA_ID = "vvf.clip/1"
# Кусков в клипе. Было 12 — ручному мем-эдиту на 50 с (рубка геймплея + врезки) понадобилось 13+.
# Рендер режет каждый кусок своим ffmpeg и склеивает concat/xfade — граф растёт линейно, 40 проверено
# тестом (tests/test_piece_limit.py).
MAX_PIECES = 40
MAX_TITLE = 100
MAX_DESCRIPTION = 2000
MAX_NOTES = 4000


class SpecError(ValueError):
    """The file is invalid; ``problems`` lists every problem, not just the first."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def export_spec(store: AppStore, clip_plan_id: int) -> dict:
    plan = store.get_clip_plan(clip_plan_id)
    source = store.get_source(plan["source_id"])
    renders = [
        {
            "clip_id": c["id"],
            "status": c["status"],
            "duration_sec": c.get("duration_sec"),
            "url": f"/media/clips/{c['id']}" if c["status"] == "succeeded" else None,
            "error": c.get("error") or None,
            "qc": c.get("qc"),
            "cover_url": c.get("cover_url"),
            "finished_at": c.get("finished_at"),
        }
        for c in store.list_clips_for_plan(clip_plan_id)
    ]
    return {
        "schema": SCHEMA_ID,
        "clip_id": plan["id"],
        "source": {
            "id": source["id"],
            "name": source.get("original_filename") or "",
            "duration_sec": source.get("duration_sec"),
            "width": source.get("width"),
            "height": source.get("height"),
            "video_url": f"/media/sources/{source['id']}",
        },
        "title": plan["title"],
        "description": plan["description"],
        "favorite": bool(plan.get("favorite")),
        "notes": plan.get("notes") or "",
        "pieces": [
            {
                "segment_id": seg["id"],
                "title": seg["title"],
                "start_sec": float(seg["start_sec"]),
                "end_sec": float(seg["end_sec"]),
                "focus": seg.get("focus") or [],
                "fit": seg.get("fit"),
            }
            for seg in plan.get("segments") or []
        ],
        "render": normalize_render_settings(plan.get("render_settings") or {}),
        "renders": renders,
    }


def _num(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # NaN guard


_LAYER_WHERE_RE = re.compile(r"^layers\[(\d+)\]")


def _changed_layer_problems(raw_layers: Any, stored_layers: list[dict]) -> list[str]:
    """Проблемы слоёв, кроме тех, что относятся к слоям без изменений.

    Слой «без изменений» — после нормализации ровно такой же, как сохранённый.
    Проблемы всего списка (не про конкретный слой) остаются блокирующими.
    """
    problems = validate_layers(raw_layers)
    if not problems or not isinstance(raw_layers, list):
        return problems
    unchanged: set[int] = set()
    for index, raw in enumerate(raw_layers):
        clean = normalize_layers([raw])
        if clean and clean[0] in stored_layers:
            unchanged.add(index)
    kept = []
    for problem in problems:
        match = _LAYER_WHERE_RE.match(problem)
        if match and int(match.group(1)) in unchanged:
            continue
        kept.append(problem)
    return kept


def _foreign_asset_problems(store: AppStore, clip_plan_id: int, render: dict, stored: dict) -> list[str]:
    """Новый файл чужого проекта в слоях и вставках (app/asset_scope.py); стоящие в клипе файлы не проверяем."""
    from app.asset_scope import clip_project, new_foreign_assets, refusal, render_asset_ids

    wanted = render_asset_ids({"layers": normalize_layers(render.get("layers")), "inserts": render.get("inserts")})
    foreign = new_foreign_assets(store, clip_plan_id, wanted, stored)
    return [f"render: {refusal(store, a, clip_project(store, clip_plan_id))}" for a in foreign]


def validate_spec(store: AppStore, clip_plan_id: int, spec: Any, *, check_motion: bool = True) -> dict:
    """Check the whole file; return the normalized operations or raise SpecError.

    ``check_motion=False`` — моушн-слои только нормализуются, без отказа: так
    работает отмена (Ctrl+Z), которая обязана вернуть снимок как есть.
    """
    plan = store.get_clip_plan(clip_plan_id)
    source = store.get_source(plan["source_id"])
    duration = float(source.get("duration_sec") or 0)
    problems: list[str] = []

    if not isinstance(spec, dict):
        raise SpecError(["файл клипа должен быть JSON-объектом"])
    if spec.get("schema") not in (None, SCHEMA_ID):
        problems.append(f"schema: ожидается {SCHEMA_ID!r}, пришло {spec.get('schema')!r}")

    title = spec.get("title", plan["title"])
    if not isinstance(title, str) or not title.strip():
        problems.append("title: нужна непустая строка")
    description = spec.get("description", plan["description"])
    if not isinstance(description, str):
        problems.append("description: нужна строка")
    notes = spec.get("notes", plan.get("notes") or "")
    if not isinstance(notes, str):
        problems.append("notes: нужна строка")

    own_ids = {seg["id"] for seg in plan.get("segments") or []}
    raw_pieces = spec.get("pieces")
    pieces: list[dict] = []
    if not isinstance(raw_pieces, list) or not raw_pieces:
        problems.append("pieces: нужен непустой список кусков")
        raw_pieces = []
    if len(raw_pieces) > MAX_PIECES:
        problems.append(f"pieces: не больше {MAX_PIECES} кусков в одном клипе")
    seen: set[int] = set()
    for index, raw in enumerate(raw_pieces[:MAX_PIECES]):
        where = f"pieces[{index}]"
        if not isinstance(raw, dict):
            problems.append(f"{where}: нужен объект")
            continue
        seg_id = raw.get("segment_id")
        if seg_id is not None:
            if not isinstance(seg_id, int) or seg_id not in own_ids:
                problems.append(f"{where}.segment_id: {seg_id!r} не из этого клипа (для нового куска уберите поле)")
                continue
            if seg_id in seen:
                problems.append(f"{where}.segment_id: кусок {seg_id} указан дважды")
                continue
            seen.add(seg_id)
        # source_start/source_end — прежние имена из get_clip (алиасы start_sec/end_sec).
        start = _num(raw.get("start_sec", raw.get("source_start")))
        end = _num(raw.get("end_sec", raw.get("source_end")))
        if start is None or end is None:
            problems.append(f"{where}: start_sec и end_sec должны быть числами")
            continue
        if start < 0 or end <= start:
            problems.append(f"{where}: нужно 0 ≤ start_sec < end_sec (пришло {start}–{end})")
            continue
        length = end - start
        if length < MIN_PIECE_DURATION_SEC - 1e-6 or length > MAX_SEGMENT_DURATION_SEC:
            problems.append(
                f"{where}: длина куска {length:.1f} с, допустимо {MIN_PIECE_DURATION_SEC:g}–{MAX_SEGMENT_DURATION_SEC} с"
            )
            continue
        if duration and end > duration + 0.05:
            problems.append(f"{where}: end_sec {end} за концом исходника ({duration:.1f} с)")
            continue
        focus = raw.get("focus")
        if focus is not None and not isinstance(focus, list):
            problems.append(f"{where}.focus: список точек [{{t, x}}] или не указывать")
            continue
        # Shorthand for a fixed frame: manual_x → a one-point focus track (the
        # track is the single source of truth for framing; see _segment_reframe_x).
        if raw.get("manual_x") is not None:
            manual_x = _num(raw.get("manual_x"))
            if manual_x is None or not 0 <= manual_x <= 1:
                problems.append(f"{where}.manual_x: число 0..1 (фиксированный кадр) или не указывать")
                continue
            focus = [{"t": 0.0, "x": manual_x}]
        # «Шире окна 9:16» для куска: ключа нет — не трогаем, null — обычный кадр.
        fit = _MISSING
        if "fit" in raw:
            fit = raw.get("fit")
            problem = fit_problem(fit)
            if problem:
                problems.append(f"{where}.fit: {problem} (null — обычный кадр, {{w {FIT_MIN_W}..1, bg blur|aurora|grid|bokeh|waves|{{фон}}|black|#rrggbb}})")
                continue
            fit = normalize_fit(fit)
        piece_title = raw.get("title")
        pieces.append(
            {
                "segment_id": seg_id,
                "title": piece_title.strip()[:MAX_TITLE] if isinstance(piece_title, str) and piece_title.strip() else None,
                "start_sec": round(start, 3),
                "end_sec": round(end, 3),
                "focus": focus,
                "fit": fit,
            }
        )

    render = spec.get("render")
    if render is not None and not isinstance(render, dict):
        problems.append("render: нужен объект настроек (или не указывать)")
    elif isinstance(render, dict) and check_motion:
        # Слои правят руками и агенты: молча чинить их нельзя — человек должен
        # узнать, что «end 2 при start 3» не сработает. Проверяем только форму:
        # слой за концом клипа не ошибка (ИИ-монтаж может укоротить клип).
        # Но блокируем только то, что меняется в этом PUT: автосохранение
        # хранит недоделанные слои (пустой текст, картинка без файла), и из-за
        # них не должна ломаться правка кусков, откат или ИИ-монтаж.
        stored = normalize_render_settings(plan.get("render_settings") or {})
        problems.extend(f"render.{p}" for p in _changed_layer_problems(render.get("layers"), stored["layers"]))
        problems.extend(_foreign_asset_problems(store, clip_plan_id, render, stored))
        if normalize_camera(render.get("camera")) != stored["camera"]:
            problems.extend(f"render.{p}" for p in validate_camera(render.get("camera")))
        if normalize_cuts(render.get("cuts")) != stored["cuts"]:
            problems.extend(f"render.{p}" for p in validate_cuts(render.get("cuts")))
    if isinstance(render, dict):
        # Агент тронул запертое человеком (app/human_edits.py) — отказ до первой записи.
        from app.human_edits import agent_spec_problems

        stored = normalize_render_settings(plan.get("render_settings") or {})
        problems.extend(f"render: {p}" for p in agent_spec_problems(stored, normalize_render_settings(render)))

    if problems:
        raise SpecError(problems)
    return {
        "title": title.strip()[:MAX_TITLE],
        "description": description.strip()[:MAX_DESCRIPTION],
        "notes": notes[:MAX_NOTES],
        "favorite": spec.get("favorite"),
        "pieces": pieces,
        "render": normalize_render_settings(render) if isinstance(render, dict) else None,
    }


def apply_spec(
    store: AppStore, clip_plan_id: int, spec: Any, *, check_motion: bool = True
) -> tuple[dict, list[str]]:
    """Validate everything, then apply. Returns (fresh file, human-readable changes)."""
    ops = validate_spec(store, clip_plan_id, spec, check_motion=check_motion)
    plan = store.get_clip_plan(clip_plan_id)
    current = {seg["id"]: seg for seg in plan.get("segments") or []}
    changes: list[str] = []

    if (ops["title"], ops["description"], ops["notes"]) != (plan["title"], plan["description"], plan.get("notes") or ""):
        store.update_clip_plan_text(clip_plan_id, ops["title"], ops["description"], ops["notes"])
        changes.append("текст клипа")
    if isinstance(ops["favorite"], bool) and ops["favorite"] != bool(plan.get("favorite")):
        store.set_clip_plan_flags(clip_plan_id, favorite=ops["favorite"])
        changes.append("избранное")

    ordered_ids: list[int] = []
    for index, piece in enumerate(ops["pieces"], start=1):
        seg_id = piece["segment_id"]
        if seg_id is None:
            seg = store.create_segment_for_plan(
                clip_plan_id, piece["start_sec"], piece["end_sec"], piece["title"] or f"Кусок {index}"
            )
            seg_id = seg["id"]
            changes.append(f"кусок {index}: добавлен {piece['start_sec']}–{piece['end_sec']} с")
        else:
            seg = current[seg_id]
            moved = (piece["start_sec"], piece["end_sec"]) != (round(float(seg["start_sec"]), 3), round(float(seg["end_sec"]), 3))
            if moved:
                if store.segment_plan_count(seg_id) > 1:
                    # Shared with another clip: copy, so the other clip stays as it was.
                    seg = store.create_segment_for_plan(
                        clip_plan_id, piece["start_sec"], piece["end_sec"], piece["title"] or seg["title"]
                    )
                    changes.append(f"кусок {index}: таймкоды → копия (кусок общий с другим клипом)")
                    seg_id = seg["id"]
                else:
                    store.update_ai_segment_timecodes(seg_id, piece["start_sec"], piece["end_sec"])
                    changes.append(f"кусок {index}: таймкоды {piece['start_sec']}–{piece['end_sec']} с")
            if piece["title"] and piece["title"] != seg["title"]:
                store.update_segment_title(seg_id, piece["title"])
                changes.append(f"кусок {index}: название")
        if piece["focus"] is not None and piece["focus"] != (seg.get("focus") or []):
            store.update_ai_segment_focus(seg_id, piece["focus"])
            changes.append(f"кусок {index}: кадрирование")
        if piece["fit"] is not _MISSING and piece["fit"] != seg.get("fit"):
            store.update_ai_segment_fit(seg_id, piece["fit"])
            changes.append(f"кусок {index}: " + ("кадр шире окна" if piece["fit"] else "обычный кадр"))
        ordered_ids.append(seg_id)

    if ordered_ids != [seg["id"] for seg in plan.get("segments") or []]:
        store.set_clip_plan_segments(clip_plan_id, ordered_ids)
        if set(ordered_ids) != set(current):
            changes.append("состав кусков")
        else:
            changes.append("порядок кусков")

    stored_render = normalize_render_settings(plan.get("render_settings") or {})
    if ops["render"] is not None and ops["render"] != stored_render:
        store.set_clip_plan_render_settings(clip_plan_id, ops["render"])
        changes.append("настройки рендера")
    else:
        # Куски поменяли, монтаж не трогали — его времена едут за кусками
        # (подрезка начала не сдвигает титры на чужие фразы).
        from app.human_edits import acting_as
        from app.piece_remap import remap_render

        after = store.get_clip_plan(clip_plan_id).get("segments") or []
        moved, note = remap_render(stored_render, plan.get("segments") or [], after)
        if moved is not stored_render and moved != stored_render:
            # Сдвиг за кусками делает сервис: не правка человека и не нарушение замка агентом.
            with acting_as(None):
                store.set_clip_plan_render_settings(clip_plan_id, moved)
        if note:
            changes.append(note)

    return export_spec(store, clip_plan_id), changes


def json_schema() -> dict:
    """JSON Schema of the file — for agents and editors with validation."""
    focus_point = {
        "type": "object",
        "properties": {
            "t": {"type": "number", "minimum": 0, "description": "секунды от начала куска"},
            "x": {"type": "number", "minimum": 0, "maximum": 1, "description": "центр кадра 9:16 по ширине исходника"},
            "y": {"type": "number", "minimum": 0, "maximum": 1},
            "cut": {"type": "boolean", "description": "резкий переход кадра в этой точке"},
        },
        "required": ["t", "x"],
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_ID,
        "title": "Файл клипа Vertical Video Fabric",
        "type": "object",
        "required": ["pieces"],
        "properties": {
            "schema": {"const": SCHEMA_ID},
            "clip_id": {"type": "integer", "readOnly": True},
            "source": {"type": "object", "readOnly": True},
            "renders": {"type": "array", "readOnly": True},
            "title": {"type": "string", "maxLength": MAX_TITLE},
            "description": {"type": "string", "maxLength": MAX_DESCRIPTION},
            "favorite": {"type": "boolean"},
            "notes": {"type": "string", "maxLength": MAX_NOTES, "description": "свободные заметки: почему так смонтировано"},
            "pieces": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_PIECES,
                "items": {
                    "type": "object",
                    "required": ["start_sec", "end_sec"],
                    "properties": {
                        "segment_id": {"type": ["integer", "null"], "description": "не указывать для нового куска"},
                        "title": {"type": "string"},
                        "start_sec": {"type": "number", "minimum": 0},
                        "end_sec": {"type": "number"},
                        "focus": {"type": "array", "items": focus_point, "description": "трек кадра; одна точка = фиксированный кадр"},
                        "manual_x": {"type": "number", "minimum": 0, "maximum": 1, "writeOnly": True,
                                     "description": "сокращение: фиксированный кадр = focus [{t:0, x}]"},
                        "fit": {"type": ["object", "number", "null"],
                                "description": "кадр шире окна 9:16 на весь кусок (двое по краям): {w 0.35..1 — доля "
                                               "ширины исходника в кадре, bg blur | анимированный фон (aurora|grid|bokeh|waves или "
                                               "{kind, colors, speed, intensity}) | black|#rrggbb}; null — обычный кадр"},
                    },
                },
                "description": f"куски по порядку; каждый {MIN_PIECE_DURATION_SEC:g}–{MAX_SEGMENT_DURATION_SEC} с",
            },
            "render": {
                "type": "object",
                "description": (
                    "настройки рендера клипа, см. GET /api/render/transition-options; "
                    "render.layers (моушн-слои) и render.camera (наезды) — схема в GET /api/motion/schema "
                    "и docs/motion/spec.md"
                ),
                "properties": {
                    "layers": {"type": "array", "description": "моушн-слои: text/shape/image/emoji/counter/"
                               "progress/chart/callout/nameplate/audio; время — секунды готового клипа"},
                    "camera": {"type": "array", "description": "ключи камеры {t, zoom 1..4, x, y, ease?, shake?}"},
                    "overrides": {"type": "object", "readOnly": True,
                                  "description": "{id слоя: [путь]} — свойства, что владелец поставил руками; правка агента "
                                                 "по ним вернётся как было (docs/specs/human-overrides.md)"},
                    "locks": {"type": "object", "readOnly": True,
                              "description": "{layers: [id], tracks: [g0…g7|audio|camera|inserts]} — заперто владельцем: "
                                             "агенту менять/удалять нельзя (отказ 423/422)"},
                    "cuts": {
                        "type": "array",
                        "maxItems": MAX_CUTS,
                        "description": (
                            "джамп-каты: вырезанные паузы/слова-паразиты {start, end} в секундах клипа "
                            f"ДО вырезов (куски подряд), по порядку, без пересечений, каждый ≥ {MIN_CUT_SEC} с; "
                            "подсказки — POST /api/clip-plans/{id}/cuts/suggest"
                        ),
                        "items": {
                            "type": "object",
                            "required": ["start", "end"],
                            "properties": {"start": {"type": "number", "minimum": 0}, "end": {"type": "number"}},
                        },
                    },
                    "layout": {
                        "type": "object",
                        "description": "раскладка: mode single|split|pip_cam|meme; cam {x,y,w,h} — вебка в долях "
                        "исходника; ratio 0.2..0.6 (split, доля высоты под вебку); cam_pos top|bottom; "
                        "pip {x,y,w} — центр/ширина окошка в долях выхода; border {color,width}; gap (px 1080×1920); "
                        "meme — горизонтальное видео целиком сверху во всю ширину, ниже фон bg (анимированный "
                        "{kind aurora|grid|bokeh|waves, colors, speed, intensity}; #rrggbb — заливка) под "
                        "картинки и титры; video_y 0..0.6 — верх видео в долях высоты",
                    },
                },
            },
        },
    }
