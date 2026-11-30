"""Текст на телефоне и «названное — показано» (проверки ``phone_text`` и ``entities`` у ``lint_clip``; идеи
bang-motion, код свой; пороги — ``app/motion_lint.py``).

* ``phone_text`` — кегль при ширине кадра 1080 (другой формат — пересчёт по ширине опорного кадра): главный текст
  (самый крупный в свой момент, субтитры) ≥ 44 px, подписи (мельче соседа в 1.25+ раза, подписи графиков/схем,
  текст карточки) ≥ 34, мельче 30 — брак; тонкое начертание (≤ 400) — на 4 px крупнее. Обводка и тень: обводка
  толще 20 % кегля слепляет буквы; «голый» текст (без обводки, плашки, тени, backdrop) мельче 80 px на картинке
  (видео основа или фото во весь кадр) теряется.
* ``entities`` — в словах речи (субтитры клипа; у озвучки текст тот же) названо конкретное: слово с заглавной не в
  начале фразы, латиница в русской речи (бренд), КАПС-аббревиатура, «в кавычках», число с единицей (300 ₽, 40 %);
  в ±1.5 с должен быть слой, где это видно: текст слоя, имя/подпись слоя, подпись файла монтажа или вставки. Картинка
  без подписи, вошедшая в это окно, — засчитана (проверить нечем). Нет — предупреждение P2. Без LLM, по словам.
"""

from __future__ import annotations

import math
import re
from typing import Any

from app import motion_lint as M
from app.quality_lint_base import _finding, _num

# ---------------------------------------------------------------- читаемость


def _stroke_w(props: dict) -> float:
    stroke = props.get("stroke")
    return _num(stroke.get("width"), 0.0) if isinstance(stroke, dict) else 0.0


def _has_shadow(layer: dict) -> bool:
    sh = layer.get("shadow") if isinstance(layer.get("shadow"), dict) else None
    return bool(sh) and _num(sh.get("opacity"), 0.6) > 0.05 and (
        _num(sh.get("blur")) > 0 or abs(_num(sh.get("x"))) > 0 or abs(_num(sh.get("y"))) > 0)


def _supported(layer: dict) -> bool:
    """У текста есть опора на пёстром фоне: обводка, плашка, затемнение или тень."""
    props = M._props(layer)
    return _stroke_w(props) >= 1.5 or bool(props.get("bg")) or bool(props.get("backdrop")) or _has_shadow(layer)


def _text_items(layers: list[dict]) -> list[dict]:
    """Текст слоёв: [{layer, px (опорн.), scale, size, role main|label, what, window}]."""
    from app.layout_lint import font_px, settled_window
    from app.quality_lint_zones import caption_look

    items: list[dict] = []
    for layer in layers:
        if layer.get("hidden"):
            continue
        kind = layer.get("type")
        lo, hi = settled_window(layer)
        scale = max(0.0, _num(layer.get("scale"), 1.0))
        if kind == "captions":
            size = caption_look(M._props(layer))["size"]
            items.append({"layer": layer, "px": size * scale, "size": size, "scale": scale, "role": "main",
                          "what": "субтитры", "window": (lo, hi)})
            continue
        if kind == "text" and sum(ch.isalnum() for ch in str(M._props(layer).get("text") or "")) < 2:
            continue  # украшение (✦, →) — не текст для чтения
        got = font_px(layer)
        if not got:
            continue
        px, what = got
        size = _num(M._props(layer).get("size"), 96.0) if kind in ("text", "counter") else px / max(scale, 1e-6)
        role = "main" if kind in ("text", "counter") else "label"
        items.append({"layer": layer, "px": px, "size": size, "scale": px / max(size, 1e-6), "role": role,
                      "what": "кегль" if kind in ("text", "counter") else what, "window": (lo, hi)})
    # Текст мельче соседа (одновременно на экране) в LABEL_RATIO+ раз — подпись, а не главный.
    for it in items:
        if it["role"] != "main" or it["layer"].get("type") == "captions":
            continue
        lo, hi = it["window"]
        for other in items:
            if other is it or other["layer"].get("type") not in ("text", "counter"):
                continue
            olo, ohi = other["window"]
            if min(hi, ohi) - max(lo, olo) > 0.1 and other["px"] >= it["px"] * M.LABEL_RATIO:
                it["role"] = "label"
                break
    return items


def _picture_under(layer: dict, layers: list[dict], canvas: bool) -> bool:
    """Под текстом картинка: видео основа или фото/видео/страница во весь кадр в его момент."""
    if not canvas:
        return True
    t = (_num(layer.get("start")) + _num(layer.get("end"))) / 2
    return any(l is not layer and l.get("type") in M.PICTURE_TYPES and _num(l.get("start")) <= t < _num(l.get("end"))
               and M.camera_like(l) for l in layers)


def phone_text_findings(layers: list[dict], duration: float, canvas: bool, ref_w: float = 1080.0) -> list[dict]:
    factor = M.PHONE_REF_W / max(1.0, ref_w)
    out: list[dict] = []
    for it in _text_items(layers):
        layer = it["layer"]
        lid = str(layer.get("id") or "")
        start = _num(layer.get("start"))
        if duration and start >= duration:
            continue
        props = M._props(layer)
        eff = it["px"] * factor
        need = M.TEXT_MAIN_MIN if it["role"] == "main" else M.TEXT_LABEL_MIN
        thin = layer.get("type") in ("text", "counter") and _num(props.get("weight"), 700) <= M.THIN_WEIGHT
        if thin:
            need += M.THIN_EXTRA_PX
        role = "главный текст" if it["role"] == "main" else "подпись"
        size_need = math.ceil(max(need, M.TEXT_HARD_MIN) / factor / max(it["scale"], 1e-6))
        how = (f"props.size {it['size']:.0f} → ≥ {size_need}" if layer.get("type") in ("text", "counter", "captions")
               else f"scale {it['scale']:.2f} → ≥ {it['scale'] * need / max(eff, 1e-6):.2f}")
        width_note = "" if abs(factor - 1) < 1e-3 else f" (пересчёт на ширину 1080: ×{factor:.2f})"
        if eff < M.TEXT_HARD_MIN:
            out.append(_finding(
                "phone_text", "warn", f"{lid}: {it['what']} {eff:.0f} px{width_note} — на телефоне не прочитать "
                                      f"(мельче {M.TEXT_HARD_MIN:g} px — брак)",
                f"{role} ≥ {need:g} px: {how}" + (" (тонкое начертание — +4 px или weight ≥ 600)" if thin else ""),
                t=start, layer=lid, priority="P1", where=role, kind="size", mark="✗", px=round(eff, 1)))
            continue
        if eff < need:
            out.append(_finding(
                "phone_text", "warn", f"{lid}: {role} {eff:.0f} px{width_note} — мелко для телефона "
                                      f"(нужно ≥ {need:g} px" + (", начертание тонкое" if thin else "") + ")",
                f"{how}" + (" или weight ≥ 600" if thin else ""), t=start, layer=lid, priority="P2", where=role,
                kind="size", mark="!", px=round(eff, 1)))
            continue
        if layer.get("type") not in ("text", "counter"):
            continue
        sw = _stroke_w(props)
        size = it["size"]
        if sw > M.STROKE_MAX_SHARE * size:
            out.append(_finding(
                "phone_text", "info", f"{lid}: обводка {sw:.0f} px при кегле {size:.0f} px ({sw / size * 100:.0f} %) — "
                                      "буквы слипаются",
                f"обводка {M.STROKE_GOOD_SHARE * size:.0f}–{0.12 * size:.0f} px (props.stroke.width)", t=start,
                layer=lid, priority="P2", where=role, kind="stroke"))
        elif eff < M.BARE_TEXT_MAX_PX and not _supported(layer) and _picture_under(layer, layers, canvas):
            out.append(_finding(
                "phone_text", "info", f"{lid}: голый текст {eff:.0f} px на картинке — без обводки, плашки и тени "
                                      "теряется на пёстром",
                f"обводка #000000 {max(3, round(M.STROKE_GOOD_SHARE * size))} px, или тень blur 12 opacity 0.6, или "
                "backdrop: true", t=start, layer=lid, priority="P2", where=role, kind="support"))
    return out[:M.MAX_PER_CHECK * 2]


# ---------------------------------------------------------------- названное — показано

_EDGE = ".,!?;:…()[]—–-\"'“”„«»"
_LATIN = re.compile(r"[A-Za-z][A-Za-z0-9+.'&-]{2,}")
_DIGITS = re.compile(r"^([+−-]?\d[\d.,]*)(.*)$")
_UNIT = re.compile(r"^(%|₽|\$|€|руб\w*|долл\w*|евро|тысяч\w*|тыс\.?|млн|миллион\w*|миллиард\w*|млрд|кг|км|км/ч|"
                   r"литр\w*|час\w*|минут\w*|секунд\w*|лет|год\w*|дн(я|ей)|недел\w*|месяц\w*|процент\w*|раз\w*|"
                   r"человек|подписчик\w*|просмотр\w*|гб|мб|fps|k|к)$", re.I)
_ENGLISH_STOP = set("the and you for are wow lol omg yes not but ok okay hey hello bro".split())
_RU_STOP = {"я", "мы", "ты", "вы", "он", "она", "оно", "они", "это", "вот", "так", "да", "нет", "ну", "но", "а",
            "и", "или", "если", "когда", "потом", "тогда", "здесь", "там", "все", "всё", "его", "её", "их"}


def _norm(text: Any) -> str:
    return re.sub(r"[^0-9a-zа-я%₽$€]+", " ", str(text or "").lower().replace("ё", "е")).strip()


def _word_rows(words: list[dict]) -> list[dict]:
    rows = []
    for w in words or []:
        if not isinstance(w, dict):
            continue
        text = str(w.get("w") if w.get("w") is not None else w.get("word") or "").strip()
        t0 = _num(w.get("t0") if w.get("t0") is not None else w.get("start"))
        t1 = _num(w.get("t1") if w.get("t1") is not None else w.get("end"), t0)
        if text:
            rows.append({"raw": text, "tok": text.strip(_EDGE), "t0": t0, "t1": max(t0, t1)})
    return sorted(rows, key=lambda r: r["t0"])


def extract_entities(words: list[dict]) -> list[dict]:
    """Названное в речи: [{text, t, kind name|brand|abbr|quote|number, norm, value?}] — по одному на упоминание."""
    rows = _word_rows(words)
    if not rows:
        return []
    cyr = sum(1 for r in rows if re.search(r"[а-яё]", r["tok"], re.I))
    russian = cyr >= 0.5 * len(rows)
    caps_share = sum(1 for r in rows if r["tok"].isupper() and len(r["tok"]) > 1) / len(rows)
    out: list[dict] = []
    i = 0
    while i < len(rows):
        r = rows[i]
        tok = r["tok"]
        prev = rows[i - 1] if i else None
        sentence_start = prev is None or re.search(r"[.!?…]$", prev["raw"]) is not None or r["t0"] - prev["t1"] > 0.8
        # «в кавычках»
        if r["raw"][:1] in "«\"“„" and len(r["raw"]) > 1:
            j, parts = i, []
            while j < len(rows) and j < i + 6:
                parts.append(rows[j]["tok"])
                if rows[j]["raw"][-1:] in "»\"”“" and (j > i or len(rows[j]["raw"]) > 2):
                    break
                j += 1
            text = " ".join(p for p in parts if p)
            if len(text) >= 2:
                out.append({"text": text, "t": r["t0"], "kind": "quote"})
                i = j + 1
                continue
        m = _DIGITS.match(tok)
        if m and re.search(r"\d", m.group(1)):
            unit = m.group(2).strip() or (rows[i + 1]["tok"] if i + 1 < len(rows) else "")
            if unit and _UNIT.match(unit):
                value = m.group(1).replace(",", ".").rstrip(".")
                out.append({"text": f"{m.group(1)} {unit}".strip(), "t": r["t0"], "kind": "number", "value": value})
            i += 1
            continue
        letters = sum(ch.isalpha() for ch in tok)
        if letters >= 2 and tok.isupper() and caps_share < 0.6 and tok.lower() not in _RU_STOP:
            out.append({"text": tok, "t": r["t0"], "kind": "abbr"})
            i += 1
            continue
        if russian and _LATIN.fullmatch(tok) and tok.lower() not in _ENGLISH_STOP:
            j = i + 1
            while j < len(rows) and _LATIN.fullmatch(rows[j]["tok"]) and rows[j]["tok"].lower() not in _ENGLISH_STOP:
                j += 1
            out.append({"text": " ".join(x["tok"] for x in rows[i:j]), "t": r["t0"], "kind": "brand"})
            i = j
            continue
        if (letters >= M.ENTITY_MIN_LEN and tok[:1].isupper() and not sentence_start and caps_share < 0.6
                and tok.lower() not in _RU_STOP):
            j = i + 1
            while j < len(rows) and rows[j]["tok"][:1].isupper() and sum(c.isalpha() for c in rows[j]["tok"]) >= 2 \
                    and re.search(r"[.!?…]$", rows[j - 1]["raw"]) is None:
                j += 1
            out.append({"text": " ".join(x["tok"] for x in rows[i:j]), "t": r["t0"], "kind": "name"})
            i = j
            continue
        i += 1
    for e in out:
        e["norm"] = _norm(e["text"])
    return [e for e in out if e["norm"]]


def _strings(value: Any, depth: int = 0) -> list[str]:
    if depth > 3:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return [f"{value:g}" if isinstance(value, float) else str(value)]
    if isinstance(value, dict):
        return [s for k, v in value.items() if k not in ("color", "font", "gradient", "palette") for s in _strings(v, depth + 1)]
    if isinstance(value, list):
        return [s for v in value[:30] for s in _strings(v, depth + 1)]
    return []


def _layer_hay(layer: dict, labels: dict[str, str]) -> str:
    props = M._props(layer)
    parts = _strings(props) + [str(layer.get("id") or ""), str(layer.get("name") or "")]
    if props.get("asset_id") not in (None, ""):
        parts.append(labels.get(str(props.get("asset_id")), ""))
    return _norm(" ".join(parts))


def _stems(norm: str) -> list[str]:
    out = []
    for tok in norm.split():
        if len(tok) < 2:
            continue
        out.append(tok if len(tok) < 5 or not re.search(r"[а-я]", tok) else tok[:max(4, len(tok) - 2)])
    return out


def entity_shown(entity: dict, hays: list[str]) -> bool:
    if entity["kind"] == "number":
        digits = re.sub(r"\D", "", entity.get("value") or entity["text"])
        return bool(digits) and any(digits in re.sub(r"(?<=\d)[\s.,]+(?=\d)", "", h) for h in hays)
    stems = _stems(entity["norm"])
    return bool(stems) and any(any(s in h for s in stems) for h in hays)


_UNLABELED_PICTURES = ("image", "video", "emoji", "scene", "page", "pngtuber")


def entity_findings(words: list[dict], layers: list[dict], labels: dict[str, str] | None = None,
                    inserts: Any = None) -> tuple[list[dict], dict]:
    labels = labels or {}
    entities = extract_entities(words)
    visual = [l for l in layers if isinstance(l, dict) and not l.get("hidden")
              and l.get("type") not in ("captions", "audio", "transition", "fx")]
    hays = [(l, _layer_hay(l, labels)) for l in visual]
    ins = []
    for item in inserts or []:
        if isinstance(item, dict) and item.get("mode") != "sound":
            at = _num(item.get("at"))
            hay = _norm(" ".join(_strings({k: v for k, v in item.items() if k not in ("at", "duration")}))
                        + " " + labels.get(str(item.get("asset_id")), ""))
            ins.append((at, at + max(0.3, _num(item.get("duration"), 1.0)), hay))
    out: list[dict] = []
    seen: set[str] = set()
    shown = 0
    for e in entities:
        a, b = e["t"] - M.ENTITY_WINDOW, e["t"] + M.ENTITY_WINDOW
        near = [(l, h) for l, h in hays if _num(l.get("start")) < b and _num(l.get("end")) > a]
        texts = [h for _l, h in near] + [h for s, f, h in ins if s < b and f > a]
        unlabeled = any(l.get("type") in _UNLABELED_PICTURES and a <= _num(l.get("start")) <= b
                        and not labels.get(str(M._props(l).get("asset_id"))) for l, _h in near)
        if entity_shown(e, texts) or (unlabeled and e["kind"] != "number"):
            shown += 1
            continue
        if e["norm"] in seen:
            continue
        seen.add(e["norm"])
        t0 = max(0.0, e["t"] - 0.3)
        if e["kind"] == "number":
            fix = (f"покажи число: counter to {e.get('value')} или титр «{e['text']}» ≥ 96 px на "
                   f"{t0:.1f}–{e['t'] + M.ENTITY_WINDOW:.1f} с (add_layers)")
        else:
            fix = (f"покажи «{e['text']}» на {t0:.1f}–{e['t'] + M.ENTITY_WINDOW:.1f} с: логотип/фото/скрин "
                   f"(add_layers image, w ≥ 600 px) или титр со словом ≥ 64 px на ≥ 1.2 с; файлу дай подпись "
                   f"«{e['text']}»")
        what = {"name": "имя", "brand": "бренд", "abbr": "название", "quote": "название в кавычках",
                "number": "число"}[e["kind"]]
        out.append(_finding(
            "entities", "warn", f"{what} «{e['text']}» на {e['t']:.1f} с прозвучало, а в кадре ±{M.ENTITY_WINDOW:g} с "
                                "его нет — ни слоя, ни файла с таким названием", fix, t=e["t"], priority="P2",
            where="голос → кадр", kind=e["kind"], entity=e["text"]))
    info = {"named": len(entities), "shown": shown, "missing": len(entities) - shown}
    return out[:M.MAX_ENTITY_FINDINGS], info


__all__ = ["phone_text_findings", "extract_entities", "entity_findings", "entity_shown"]
