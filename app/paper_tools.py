"""Инструменты бумажного генератора (app/paper): ``make_paper_asset`` и ``paper_presets``.

``make_paper_asset`` рисует ассет кодом (numpy + Pillow, CPU, без сети) и кладёт его обычным файлом в «Файлы для
монтажа» — дальше это ``asset_id`` для слоя ``image`` (а шаги «рисуется по шагам» — APNG, который слой проигрывает и
держит на последнем кадре). Модуль сервиса — «Бумажные ассеты» (app/modules.py).
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import numpy as np

from app.tool_core import _assets_project, _obj, _short, ASSET_OWNER_PARAMS, Tool, ToolContext, ToolError

LAYER_MAX_W = 1000  # ширина слоя по умолчанию в опорных px кадра 1080


def _asset_rgba(ctx: ToolContext, asset_id: Any, project_id: int | None, what: str) -> np.ndarray:
    """Картинка из «Файлов для монтажа» как RGBA (у гифки — первый кадр); чужой файл проекта — отказ."""
    from PIL import Image, UnidentifiedImageError

    from app.asset_scope import allowed, refusal

    try:
        asset = ctx.store.get_montage_asset(int(asset_id))
    except (KeyError, TypeError, ValueError) as exc:
        raise ToolError(f"{what}: файла для монтажа {asset_id!r} нет — list_assets") from exc
    if not allowed(asset, project_id):
        raise ToolError(refusal(ctx.store, asset, project_id))
    if asset.get("kind") not in ("image", "gif"):
        raise ToolError(f"{what}: нужна картинка, а файл {asset_id} — {asset.get('kind')}")
    try:
        with Image.open(asset["file_path"]) as img:
            img.seek(0)
            from app.paper.core import fit_side

            return np.asarray(fit_side(img.convert("RGBA")), np.uint8).copy()
    except (OSError, UnidentifiedImageError) as exc:
        raise ToolError(f"{what}: файл {asset_id} не читается как картинка") from exc


def _params(args: dict) -> dict:
    params = dict(args.get("params") or {}) if isinstance(args.get("params"), dict) else {}
    for key in ("preset", "seed", "text", "shape", "color", "width", "height", "rotate", "scissor", "stages", "shadow"):
        if args.get(key) is not None:
            params[key] = args[key]
    return params


def h_make_paper_asset(ctx: ToolContext, args: dict) -> dict:
    from PIL import Image

    from app.montage_assets import assets_dir
    from app.paper import PaperError, get_preset, make, save_apng, suggest
    from app.paper.make import KIND_NAMES

    kind = str(args.get("kind") or "").strip().lower()
    params = _params(args)
    routed = None
    if not params.get("preset") and args.get("topic"):
        routed = suggest(str(args["topic"]))
        params["preset"] = routed["preset"]
    project_id = _assets_project(ctx, args)
    source = _asset_rgba(ctx, args["asset_id"], project_id, "asset_id") if args.get("asset_id") else None
    mask = _asset_rgba(ctx, args["mask_asset_id"], project_id, "mask_asset_id") if args.get("mask_asset_id") else None
    try:
        res = make(kind, params, source=source, mask=mask)
    except PaperError as exc:
        raise ToolError(str(exc)) from exc
    preset = get_preset(res["preset"])
    animated = bool(res.get("frames"))
    name = f"paper-{kind}-{res['seed']}.png"
    dest = assets_dir() / f"{uuid4().hex}-{name}"
    if animated:
        save_apng(res["frames"], dest, frame_ms=res["frame_ms"])
    else:
        Image.fromarray(res["image"], "RGBA").save(dest, optimize=True)
    label = str(args.get("label") or f"Бумага: {KIND_NAMES[kind]}" + (" (по шагам)" if animated else ""))[:120]
    duration = round(len(res["frames"]) * res["frame_ms"] / 1000.0, 3) if animated else 0.0
    asset = ctx.store.create_montage_asset(
        kind="image", label=label,
        description=(f"make_paper_asset: {kind}, пресет {preset['id']}, seed {res['seed']}. Свой процедурный ассет "
                     "(нарисован кодом сервиса) — лицензия своя.")[:500],
        tags=f"paper,{kind},{preset['id']}"[:200], file_path=str(dest), original_filename=name, mime_type="image/png",
        size_bytes=dest.stat().st_size, width=res["width"], height=res["height"], duration_sec=duration,
        has_audio=False, project_id=project_id,
    )
    w = min(LAYER_MAX_W, int(res["width"]))
    out: dict = {"ok": True, "asset_id": asset["id"], "kind": kind, "label": asset["label"], "width": res["width"],
                 "height": res["height"], "preset": preset["id"], "seed": res["seed"], "accent": res["accent"],
                 "layer": {"type": "image", "props": {"asset_id": asset["id"], "w": w}},
                 "pitfalls": preset["pitfalls"][:4],
                 "next": "поставь слоем image (add_layers) и проверь кадр view_frame; тот же seed — тот же ассет, "
                         "другой seed — другой обрыв/зерно"}
    if routed:
        out["routed"] = routed
    if animated:
        out["animation"] = {"frames": len(res["frames"]), "frame_ms": res["frame_ms"], "mode": res["mode"],
                            "draw_sec": duration}
        out["note"] = (f"рисуется по шагам: {len(res['frames'])} кадров по {res['frame_ms']} мс (на двойках) с начала "
                       "слоя, последний кадр держится 60 с — слой image не начинает заново")
    return out


def h_paper_presets(_ctx: ToolContext, args: dict) -> dict:
    from app.paper import KINDS, PAPERS, PRESETS, routes_table, suggest
    from app.paper.make import KIND_NAMES, NEEDS_SOURCE

    out: dict = {
        "presets": [{"id": pid, "name": p["name"], "paper": p["paper"], "accent": p["accent"], "ink": p["ink"],
                     "elements": p["elements"], "pitfalls": p["pitfalls"]} for pid, p in PRESETS.items()],
        "kinds": [{"kind": k, "name": KIND_NAMES[k], "needs_asset": k in NEEDS_SOURCE} for k in KINDS],
        "papers": {k: v["name"] for k, v in PAPERS.items()},
        "rule": "один акцент на ролик: color не меняй между ассетами одного клипа",
    }
    topic = str(args.get("topic") or "").strip()
    if topic:
        out["suggestion"] = suggest(topic)
    else:
        out["routes"] = routes_table()
    return out


_KINDS_ENUM = ["cutout", "torn", "paper", "tape", "stamp", "halftone", "old_photo", "newspaper"]  # = paper.make.KINDS


def tools() -> list[Tool]:
    return [
        Tool(
            "make_paper_asset", "Рисую бумажный ассет",
            "Бумажный ассет коллажа кодом (без ИИ и сети, CPU, одинаковый seed — тот же результат) → картинка с "
            "прозрачностью в «Файлы для монтажа» (ответ asset_id и готовый слой layer для add_layers). kind: cutout — "
            "вырезка с белой каймой 3–6 px и тенью без ореола (asset_id картинки, mask_asset_id маски, или своя "
            "фигура shape / буквы text; scissor — край резами ножниц, не заходит в объект; params.halftone — растром); "
            "torn — рваный обрывок (бумага или asset_id) с белой каймой волокон на части края (params.sides "
            "t/b/l/r); paper — лист cream/kraft/newsprint (params.paper); tape — малярная лента (params.pattern "
            "plain/stripes/dots/grid); stamp — штамп text (params.sub по кругу, params.frame ring/box/none); "
            "halftone — растр asset_id (params.lpi, angle, duotone); old_photo — старое фото asset_id (рельеф, "
            "сепия, царапины, виньетка); newspaper — газетная колонка с заголовком text и псевдотекстом. preset — "
            "vox/archive/tabloid/kraft/scrapbook/bureau (paper_presets) или topic — подберётся по теме; color — "
            "ОДИН акцент на ролик. stages — «рисуется по шагам»: число кадров или {frames, mode wipe/brush/outline, "
            "direction} → APNG, слой играет шаги и держит последний кадр. / Procedural paper collage asset.",
            _obj({"kind": {"type": "string", "enum": _KINDS_ENUM},
                  "asset_id": {"type": "integer", "description": "картинка-вход (вырезка, обрывок, растр, старое фото)"},
                  "mask_asset_id": {"type": "integer", "description": "маска вырезки: белое — объект"},
                  "preset": {"type": "string", "enum": ["vox", "archive", "tabloid", "kraft", "scrapbook", "bureau"]},
                  "topic": {"type": "string", "description": "тема ролика — пресет подберётся сам"},
                  "seed": {"type": "integer"}, "text": {"type": "string"},
                  "shape": {"type": "string", "enum": ["circle", "rect", "star", "burst", "heart", "arrow", "blob",
                                                       "bubble"]},
                  "color": {"type": "string", "description": "акцент #rrggbb (заливка фигуры, штамп)"},
                  "width": {"type": "integer"}, "height": {"type": "integer"},
                  "rotate": {"type": "number", "description": "наклон, градусы (−45..45)"},
                  "scissor": {"type": "boolean"}, "shadow": {"description": "true/false или {dx, dy, sigma, opacity}"},
                  "stages": {"description": "число кадров (2..48) или {frames, mode, direction, frame_ms}"},
                  "params": {"type": "object", "description": "остальное: border, depth, sides, fibre_share, paper, "
                             "pattern, opacity, frame, sub, lpi, angle, duotone, emboss, sepia, scratches, columns, "
                             "fill (цвет или cream/kraft/newsprint), font, halftone"},
                  "label": {"type": "string"}, **ASSET_OWNER_PARAMS}, ["kind"]),
            h_make_paper_asset, scope="global", cost=("cpu",),
            label=lambda a: f"Рисую бумажный ассет: {a.get('kind') or ''}"
            + (f" «{_short(a.get('text'), 24)}»" if a.get("text") else ""),
        ),
        Tool(
            "paper_presets", "Смотрю пресеты бумаги",
            "Пресеты бумажного коллажа для make_paper_asset: бумага, краска, ОДИН акцент, состав элементов и грабли "
            "«проблема → исправление с числами»; виды ассетов (что требует asset_id). topic — подсказать пресет по "
            "теме ролика (без topic — таблица «тема → пресет»). / Paper collage presets, pitfalls and topic router.",
            _obj({"topic": {"type": "string"}}), h_paper_presets, scope="global",
            label=lambda a: f"Подбираю бумагу под «{_short(a.get('topic'), 30)}»" if a.get("topic")
            else "Смотрю пресеты бумаги",
        ),
    ]
