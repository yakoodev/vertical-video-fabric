"""MCP: ``check_render`` — проверка готового файла клипа ✗/!/✓ (app/clip_qc.py) и ``gauntlet_log`` — круги
независимого проверяющего (app/gauntlet.py). Оба ничего не меняют в клипе."""

from __future__ import annotations

from app.tool_core import ImageResult, Tool, ToolContext, ToolError, _obj

GAUNTLET_RULE = ("Свою работу не судишь сам: перед сдачей — свежий проверяющий без контекста монтажа (сабагент), ему только "
                 "рендер, бриф и референсы; он режет свои листы, меряет и пишет круг в gauntlet_log; ≤ 3 кругов "
                 "(get_playbook('gauntlet')).")


def h_check_render(ctx: ToolContext, args: dict):
    from app.clip_qc import check_clip, sheet_file

    try:
        result = check_clip(ctx.store, ctx.plan_id, holds=args.get("holds"), platforms=args.get("platforms"),
                            tiles=args.get("tiles"), tiles_per_sec=args.get("tiles_per_sec"),
                            faces=args.get("faces", True) is not False, ignore=args.get("ignore_regions"))
    except (ValueError, FileNotFoundError) as exc:
        raise ToolError(f"check_render: {exc}") from None
    except RuntimeError as exc:
        raise ToolError(f"check_render: файл не разобран — {str(exc)[:300]}") from None
    sheet = result.get("sheet") or {}
    info = {"passed": result["ok"], "summary": result["summary"], "lines": result["lines"],
            "not_checked": result["not_checked"], "render_clip_id": result.get("render_clip_id"),
            "duration_sec": result["duration_sec"], "size": f"{result['width']}×{result['height']}", "fps": result["fps"],
            "platforms": {p["platform"]: p["status"] for p in result["platforms"]},
            "sheet": {"path": sheet.get("path"), "url": sheet.get("url"), "times": sheet.get("times")} if sheet else None,
            "time": "t в строках — секунды готового файла; clip_t в findings — шкала клипа (view_frame)",
            "findings": [f for f in result["findings"] if f["status"] != "ok"],
            "hint": "✗ — до сдачи править; ! — поправь или назови владельцу; ✓ — замер в норме. " + GAUNTLET_RULE}
    if result.get("render_stale"):
        info["render_stale"] = result["render_stale"]
    path = sheet_file(ctx.plan_id)
    if args.get("image", True) is not False and sheet and path.is_file():
        return ImageResult(path.read_bytes(), "image/jpeg", info)
    return info


def h_gauntlet_log(ctx: ToolContext, args: dict) -> dict:
    from app import gauntlet as G

    if not args.get("items"):
        out = G.table(ctx.plan_id)
        out["note"] = (f"Кругов: {len(out['rounds'])} из {G.MAX_ROUNDS}. " + GAUNTLET_RULE
                       if out["rounds"] else "Кругов ещё нет. " + GAUNTLET_RULE)
        if any(r.get("proof", {}).get("url") for r in out["rows"]):
            out["proofs_first"] = ("у пунктов «исправлено» есть proof — кадры «до | после»: сначала посмотри их "
                                   "(fix_proof с теми же t), потом верь статусу")
        return out
    try:
        return G.add_round(ctx.plan_id, items=args.get("items"), verdict=args.get("verdict"),
                           reviewer=args.get("reviewer"), brief=args.get("brief"),
                           render_clip_id=args.get("render_clip_id"), note=args.get("note"),
                           measures=args.get("measures"), chapter=args.get("chapter"),
                           one_defect=args.get("one_defect"), store=ctx.store)
    except G.GauntletError as exc:
        raise ToolError(f"gauntlet_log: {exc}") from None


def tools() -> list[Tool]:
    return [
        Tool(
            "check_render", "Проверяю готовый файл",
            "Проверка ГОТОВОГО файла клипа (последний рендер) по пикселям и звуку: ✗ брак / ! предупреждение / ✓ норма, "
            "с числами и секундой. Застывшее ≥ 0.6 с и > 3 одинаковых кадров подряд, вспышка в 1 кадр, чёрные кадры, "
            "концовка 0.6–1.4 с после последнего события и последний план ≤ 25 %, крючок (перемена в первые 3 с), "
            "громкость (цель −14 LUFS), true peak ≤ −1 dBTP, скачки громкости, первый звук ≤ 1 с, тихое начало (первые "
            "2 с тише медианы на 8+ LU), «движение встало» (часть кадра стоит ≥ 2 с, а остальное идёт; нарочно "
            "неподвижное — ignore_regions, запоминается у клипа), требования TikTok/Shorts/Reels "
            "(1080×1920, fps, длина, кодек, вес), лист кадров с зонами интерфейса площадок и лица под ними (картинка "
            "в ответе). not_checked — чего проверка НЕ видела: это не «ок». holds — нарочные паузы [[a, b]] (секунды "
            "файла: пауза перед панчлайном); стоп-кадры клипа учтены сами. Дополняет lint_clip (тот — по плану и слоям). "
            + GAUNTLET_RULE + " / Render-level QC of the finished file.",
            _obj({"holds": {"type": "array", "items": {"type": "array", "items": {"type": "number"}},
                            "description": "нарочные паузы [[начало, конец]] в секундах готового файла"},
                  "platforms": {"type": "array", "items": {"type": "string",
                                                           "enum": ["tiktok", "shorts", "reels", "youtube", "instagram"]}},
                  "tiles": {"type": "integer", "minimum": 2, "maximum": 48, "description": "плиток листа (12)"},
                  "tiles_per_sec": {"type": "number", "description": "плиток в секунду вместо tiles (до 48)"},
                  "faces": {"type": "boolean", "description": "искать лица под интерфейсом (true)"},
                  "ignore_regions": {"type": "array", "items": {"type": "array", "items": {"type": "number"}},
                                     "description": "нарочно неподвижные части кадра [[x0, y0, x1, y1]] в долях 0..1 "
                                                    "(логотип, плашка): «движение встало» их не судит; запоминается у "
                                                    "клипа, [] — очистить"},
                  "image": {"type": "boolean", "description": "вернуть лист картинкой (true)"}}),
            h_check_render,
            cost=("cpu",),
        ),
        Tool(
            "gauntlet_log", "Таблица кругов проверяющего",
            "Круги независимого проверяющего клипа (Gauntlet): без items — прочитать таблицу (круг, пункт, P0/P1/P2, "
            "статус fixed/partial/not_fixed, регрессии) и сводку; с items — дописать круг: items [{finding, severity "
            "P0|P1|P2, t, status (прошлые пункты — fixed/partial/not_fixed, новые — not_fixed), regression (сломано "
            "правкой)}], verdict «сдавать» / «ещё проход» (по умолчанию — по открытым P0/P1), reviewer, render_clip_id, "
            "measures {lufs, true_peak…}, chapter — глава объяснялки (explainer_chapter_qc: круги по главе). Пишет ПРОВЕРЯЮЩИЙ, не монтажёр. Больше 3 кругов — неси владельцу как есть. "
            "Пункт fixed/partial с t (и region [x0, y0, x1, y1] в долях) получает proof — кадры «до | после» из рендера "
            "прошлого круга и этого: следующий проверяющий смотрит их первыми. "
            "Пункт — «проблема → правка с числами»: finding со стрелкой («титр под кнопками → поднять на 140 px») или "
            "problem + fix; правка без чисел — строка в format_notes ответа. one_defect=true — режим «один дефект за "
            "круг»: в круг идёт только самый тяжёлый новый пункт (остальные — deferred), режим запоминается у клипа. "
            "/ Independent reviewer rounds table.",
            _obj({"items": {"type": "array", "maxItems": 30, "items": {"type": ["object", "string"]}},
                  "verdict": {"type": "string", "enum": ["сдавать", "ещё проход"]},
                  "reviewer": {"type": "string"}, "brief": {"type": "string"},
                  "render_clip_id": {"type": "integer"}, "note": {"type": "string"},
                  "measures": {"type": "object"}, "chapter": {"type": "string"},
                  "one_defect": {"type": "boolean",
                                 "description": "один дефект за круг: только самый тяжёлый новый пункт"}}),
            h_gauntlet_log,
            label=lambda a: "Пишу круг проверяющего" if a.get("items") else "Смотрю круги проверяющего",
        ),
    ]
