"""Якорь «на слове» (идея video-talkcraft): время слоя и ключа привязано к слову речи клипа, а не к секунде.

Слой хранит ``at_word`` (и, если нужно, ``until_word`` — держать до слова), ключ — свой ``at_word``::

    {"at_word": {"index": 12}}                          # 13-е слово субтитров клипа
    {"at_word": {"text": "цена", "nth": 2, "offset": -0.1}}   # второе «цена», на 0.1 с раньше
    {"at_word": {"index": 12, "text": "цена", "edge": "end"}} # конец слова; текст — проверка номера

Поля: ``index`` — номер в словах субтитров клипа (как ``store.get_clip_plan_subtitles()["words"]``), ``text`` +
``nth`` — по тексту (регистр, ё/е, пунктуация не важны; под звёздочками цензуры и словоформы тоже находятся),
``edge`` — start (по умолчанию) | end, ``offset`` — сдвиг, с. Служебные (пишет сервис): ``t`` — секунда слова на
шкале clip, ``word`` — каким словом оказалось, ``lost`` — слово не нашлось (слой стоит, где стоял).

Когда пересчитывается: при каждом сохранении настроек клипа (``store.set_clip_plan_render_settings``), при смене
субтитров (``set_clip_plan_subtitles`` — перераспознали, поправили слова) и при сдвиге времени вырезами, стоп-кадрами
и правкой кусков (``app/cuts_remap.remap_layers``: начало слоя — переведённая секунда слова + offset, длина та же).
Номер и текст вместе: если слово под номером уже другое (субтитры пересняли) — ищется ближайшее с тем же текстом.
"""

from __future__ import annotations

import math
import re
from typing import Any

EDGES = ("start", "end")
MAX_OFFSET = 10.0
_WORD_RE = re.compile(r"[^\wё*]+", re.UNICODE)


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def norm_word(text: Any) -> str:
    return _WORD_RE.sub("", str(text or "").lower().replace("ё", "е"))


def word_match(word: Any, want: Any) -> int:
    """4 — то же слово, 3 — оно под звёздочками цензуры, 2 — словоформа (общая основа ≥ 4), 1 — содержит, 0 — нет."""
    a, b = norm_word(word), norm_word(want)
    if not a or not b:
        return 0
    if a == b:
        return 4
    if "*" in a and len(a) == len(b) and a[0] == b[0]:
        return 3
    common = 0
    for x, y in zip(a, b):
        if x != y:
            break
        common += 1
    if min(len(a), len(b)) >= 4 and common >= max(4, min(len(a), len(b)) - 2):
        return 2
    return 1 if len(b) >= 3 and b in a else 0


# ---------------------------------------------------------------- нормализация


def normalize_anchor(raw: Any) -> dict | None:
    """Якорь в каноническом виде или None (нечего привязывать). Строка — это text."""
    if isinstance(raw, str):
        raw = {"text": raw}
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        raw = {"index": raw}
    if not isinstance(raw, dict):
        return None
    out: dict = {}
    index = _num(raw.get("index", raw.get("i")))
    if index is not None and index >= 0:
        out["index"] = int(index)
    text = raw.get("text", raw.get("word") if "index" not in raw and "i" not in raw else None)
    if isinstance(text, str) and text.strip():
        out["text"] = text.strip()[:60]
    nth = _num(raw.get("nth"))
    if nth is not None and nth >= 1 and "text" in out:
        out["nth"] = int(nth)
    if "index" not in out and "text" not in out:
        return None
    if raw.get("edge") in EDGES and raw.get("edge") != "start":
        out["edge"] = raw["edge"]
    offset = _num(raw.get("offset", raw.get("word_offset")))
    if offset:
        out["offset"] = round(max(-MAX_OFFSET, min(MAX_OFFSET, offset)), 3)
    t = _num(raw.get("t"))
    if t is not None and t >= 0:
        out["t"] = round(t, 3)
    if isinstance(raw.get("word"), str) and "index" in raw:
        out["word"] = raw["word"][:60]
    if raw.get("lost") is True:
        out["lost"] = True
    return out


def normalize_layer_anchors(layer: dict, raw: dict) -> None:
    """Перенести якоря из входа в нормализованный слой (поля ``at_word``/``until_word`` и ``at_word`` ключей)."""
    for name in ("at_word", "until_word"):
        anchor = normalize_anchor(raw.get(name)) if raw.get(name) is not None else None
        if anchor:
            layer[name] = anchor
        else:
            layer.pop(name, None)
    raw_keys = raw.get("keys") if isinstance(raw.get("keys"), dict) else {}
    for prop, points in (layer.get("keys") or {}).items():
        src = [p for p in raw_keys.get(prop) or [] if isinstance(p, dict) and _num(p.get("t")) is not None]
        by_t: dict[float, dict] = {}
        for point in src:
            anchor = normalize_anchor(point.get("at_word")) if point.get("at_word") is not None else None
            if anchor:
                by_t[round(float(point["t"]), 3)] = anchor
        for point in points:
            anchor = by_t.get(round(float(point["t"]), 3))
            if anchor:
                point["at_word"] = anchor


def has_anchors(layers: Any) -> bool:
    for layer in layers or []:
        if not isinstance(layer, dict):
            continue
        if layer.get("at_word") or layer.get("until_word"):
            return True
        if any(isinstance(p, dict) and p.get("at_word") for pts in (layer.get("keys") or {}).values() for p in pts or []):
            return True
    return False


# ---------------------------------------------------------------- поиск слова


def _clean(words: Any) -> list[dict]:
    out = []
    for w in words or []:
        if isinstance(w, dict) and _num(w.get("start")) is not None and _num(w.get("end")) is not None:
            out.append(w)
    return out


def find_word(anchor: dict, words: list[dict]) -> int | None:
    """Номер слова под якорем в ``words`` или None."""
    if not words:
        return None
    index = anchor.get("index")
    text = anchor.get("text")
    in_range = isinstance(index, int) and 0 <= index < len(words)
    if text is None:
        return index if in_range else None
    if in_range and word_match(words[index].get("word"), text) >= 2:
        return index
    scored = [(word_match(w.get("word"), text), i) for i, w in enumerate(words)]
    best = max((s for s, _i in scored), default=0)
    hits = [i for s, i in scored if s == best and best > 0]
    if not hits:
        return index if in_range else None
    if isinstance(index, int):
        return min(hits, key=lambda i: (abs(i - index), i))
    nth = int(anchor.get("nth") or 1)
    return hits[nth - 1] if len(hits) >= nth else None


def plain_to_clip(segments: Any, transition: Any) -> Any:
    """Функция «секунда кусков подряд (так хранятся субтитры) → секунда шкалы clip (с наплывами переходов)»."""
    from app.motion import clip_timeline
    from app.piece_speed import spans as speed_spans

    try:
        spans = speed_spans(segments or [])
        starts, _total = clip_timeline(spans, transition)
    except Exception:  # noqa: BLE001 - без кусков — шкалы совпадают
        return lambda t: round(t, 3)
    lengths = [max(0.0, float(s[1]) - float(s[0])) / (float(s[2]) if len(s) > 2 and float(s[2]) > 0 else 1.0)
               for s in spans]
    if not lengths:
        return lambda t: round(t, 3)

    def to_clip(t: float) -> float:
        cursor = 0.0
        for k, length in enumerate(lengths):
            if t < cursor + length or k == len(lengths) - 1:
                return round(starts[k] + (t - cursor), 3)
            cursor += length
        return round(t, 3)

    return to_clip


def anchor_time(anchor: dict, words: list[dict], to_clip: Any = None) -> tuple[float, int, str] | None:
    """(секунда слова на шкале clip БЕЗ offset, номер, слово) или None — слова нет."""
    index = find_word(anchor, words)
    if index is None:
        return None
    word = words[index]
    t = float(word["end"] if anchor.get("edge") == "end" else word["start"])
    if to_clip is not None:
        t = to_clip(t)
    return round(t, 3), index, str(word.get("word") or "")


# ---------------------------------------------------------------- применение


def _pin(anchor: dict, t: float, index: int, word: str) -> dict:
    out = {k: v for k, v in anchor.items() if k not in ("t", "word", "lost")}
    out.update(index=index, t=t, word=word[:60])
    return out


def resolve_layer(layer: dict, words: list[dict], to_clip: Any = None, notes: list[str] | None = None) -> dict:
    """Слой с пересчитанным по словам временем (новый dict; без якорей — тот же объект)."""
    if not (layer.get("at_word") or layer.get("until_word") or has_anchors([layer])):
        return layer
    out = dict(layer)
    start, end = float(layer.get("start") or 0.0), float(layer.get("end") or 0.0)
    length = max(0.1, end - start)
    lid = layer.get("id") or layer.get("type")
    if isinstance(layer.get("at_word"), dict):
        got = anchor_time(layer["at_word"], words, to_clip)
        if got is None:
            out["at_word"] = {**layer["at_word"], "lost": True}
            if notes is not None:
                notes.append(f"{lid}: слово якоря {layer['at_word'].get('text') or layer['at_word'].get('index')} не нашлось — "
                             "слой остался на месте")
        else:
            t, index, word = got
            out["at_word"] = _pin(layer["at_word"], t, index, word)
            start = max(0.0, round(t + float(layer["at_word"].get("offset") or 0.0), 3))
            out["start"], out["end"] = start, round(start + length, 3)
    if isinstance(layer.get("until_word"), dict):
        got = anchor_time(layer["until_word"], words, to_clip)
        if got is None:
            out["until_word"] = {**layer["until_word"], "lost": True}
        else:
            t, index, word = got
            out["until_word"] = _pin(layer["until_word"], t, index, word)
            until = round(t + float(layer["until_word"].get("offset") or 0.0), 3)
            if until >= float(out["start"]) + 0.1:
                out["end"] = until
            elif notes is not None:
                notes.append(f"{lid}: слово «{word}» (до него держится слой) раньше начала слоя — конец не тронут")
    keys = layer.get("keys") if isinstance(layer.get("keys"), dict) else {}
    if keys and any(isinstance(p, dict) and p.get("at_word") for pts in keys.values() for p in pts or []):
        fresh: dict = {}
        for prop, points in keys.items():
            moved = []
            for point in points or []:
                anchor = point.get("at_word") if isinstance(point, dict) else None
                if not isinstance(anchor, dict):
                    moved.append(point)
                    continue
                got = anchor_time(anchor, words, to_clip)
                if got is None:
                    moved.append({**point, "at_word": {**anchor, "lost": True}})
                    continue
                t, index, word = got
                local = max(0.0, round(t + float(anchor.get("offset") or 0.0) - float(out["start"]), 3))
                moved.append({**point, "t": local, "at_word": _pin(anchor, t, index, word)})
            fresh[prop] = sorted(moved, key=lambda p: float(p.get("t") or 0.0))
        out["keys"] = fresh
    return out


def resolve_layers(layers: list[dict], words: Any, to_clip: Any = None, notes: list[str] | None = None) -> list[dict]:
    clean = _clean(words)
    return [resolve_layer(l, clean, to_clip, notes) if isinstance(l, dict) else l for l in layers or []]


def _moved(anchor: dict, value: float, base: float = 0.0) -> float | None:
    """Новый offset, если время сдвинули руками: ``value`` (start/end слоя или t ключа + ``base``) не там, куда его
    ставит закреплённая секунда слова ``t`` + offset. None — не сдвигали (или якорь ещё не закреплён)."""
    if anchor.get("t") is None or anchor.get("lost"):
        return None
    t = float(anchor["t"])
    expected = max(0.0, t + float(anchor.get("offset") or 0.0))
    if abs(value + base - expected) <= 1e-3:
        return None
    return round(value + base - t, 3)


def _with_offset(anchor: dict, offset: float) -> dict | None:
    if abs(offset) > MAX_OFFSET:
        return None  # унесли далеко от слова — это уже не «на слове»
    out = {k: v for k, v in anchor.items() if k != "offset"}
    if offset:
        out["offset"] = offset
    return out


def keep_manual_moves(layers: list[dict], before: Any = None) -> list[dict]:
    """Слой «на слове» сдвинули руками (start/end/t ключа не там, куда их ставит закреплённая секунда слова ``t``) —
    сдвиг становится новым offset: слой остаётся там, куда его поставили, и дальше едет за словом с этим отступом.
    Сверка — по закреплённой секунде в самом слое (``before`` не нужен): у редактора могла остаться старая копия
    якоря без offset, а время слоя у него верное."""
    out = []
    for layer in layers:
        if not isinstance(layer, dict):
            out.append(layer)
            continue
        fresh = layer
        for name, edge in (("at_word", "start"), ("until_word", "end")):
            anchor = layer.get(name)
            if not isinstance(anchor, dict):
                continue
            offset = _moved(anchor, float(layer.get(edge) or 0.0))
            if offset is None:
                continue
            fresh = dict(fresh)
            moved = _with_offset(anchor, offset)
            if moved is None:
                fresh.pop(name)
            else:
                fresh[name] = moved
        keys = layer.get("keys") if isinstance(layer.get("keys"), dict) else {}
        if keys and any(isinstance(p, dict) and isinstance(p.get("at_word"), dict) for pts in keys.values() for p in pts or []):
            start = float(fresh.get("start") or 0.0)
            new_keys = {}
            for prop, points in keys.items():
                row = []
                for point in points or []:
                    ka = point.get("at_word") if isinstance(point, dict) else None
                    offset = _moved(ka, float(point.get("t") or 0.0), start) if isinstance(ka, dict) else None
                    if offset is not None:
                        moved = _with_offset(ka, offset)
                        point = {**point, "at_word": moved} if moved else {k: v for k, v in point.items() if k != "at_word"}
                    row.append(point)
                new_keys[prop] = row
            fresh = {**fresh, "keys": new_keys}
        out.append(fresh)
    return out


def anchor_render(store: Any, clip_plan_id: int, plan: dict, render: dict, notes: list[str] | None = None,
                  before_layers: Any = None) -> dict:
    """Настройки клипа с пересчитанными якорями слоёв (по сохранённым субтитрам клипа); без якорей — как есть.
    Сдвинутый руками слой с якорем получает новый offset (keep_manual_moves); ``before_layers`` — для совместимости."""
    if not has_anchors(render.get("layers")):
        return render
    layers = keep_manual_moves(render.get("layers") or [], before_layers)
    payload = store.get_clip_plan_subtitles(int(clip_plan_id)) or {}
    words = payload.get("words") or []
    if not words:
        return {**render, "layers": layers}
    to_clip = plain_to_clip(plan.get("segments") or [], render.get("transition"))
    return {**render, "layers": resolve_layers(layers, words, to_clip, notes)}


def remap_anchored(layer: dict, mapper: Any) -> dict | None:
    """Слой с якорем через перевод времени (вырез, стоп-кадр, правка куска): начало — переведённая секунда слова +
    offset, длина та же (или до переведённого until_word). None — у слоя нет закреплённого якоря (обычный путь),
    {} — слово вырезано, слоя нет."""
    anchor = layer.get("at_word")
    if not isinstance(anchor, dict) or anchor.get("t") is None or anchor.get("lost"):
        return None
    start, end = float(layer["start"]), float(layer["end"])
    length = max(0.1, end - start)
    if mapper.range(float(anchor["t"]), float(anchor["t"]) + 0.04, 0.005) is None:
        return {}  # слово вырезано — слой уходит вместе с ним (как всё, что целиком в вырезе)
    word_t = round(mapper.clamp(float(anchor["t"])), 3)
    new_start = max(0.0, round(word_t + float(anchor.get("offset") or 0.0), 3))
    fresh = {**layer, "start": new_start, "end": round(new_start + length, 3), "at_word": {**anchor, "t": word_t}}
    until = layer.get("until_word")
    if isinstance(until, dict) and until.get("t") is not None and not until.get("lost"):
        until_t = round(mapper.clamp(float(until["t"])), 3)
        stop = round(until_t + float(until.get("offset") or 0.0), 3)
        fresh["until_word"] = {**until, "t": until_t}
        if stop >= new_start + 0.1:
            fresh["end"] = stop
    keys = layer.get("keys") if isinstance(layer.get("keys"), dict) else {}
    if keys:
        moved: dict = {}
        for prop, points in keys.items():
            out = []
            for point in points or []:
                ka = point.get("at_word") if isinstance(point, dict) else None
                if isinstance(ka, dict) and ka.get("t") is not None and not ka.get("lost"):
                    kt = round(mapper.clamp(float(ka["t"])), 3)
                    out.append({**point, "t": max(0.0, round(kt + float(ka.get("offset") or 0.0) - new_start, 3)),
                                "at_word": {**ka, "t": kt}})
                else:
                    out.append(point)
            moved[prop] = sorted(out, key=lambda p: float(p.get("t") or 0.0))
        fresh["keys"] = moved
    return fresh


def refresh_after_subtitles(store: Any, clip_plan_id: int) -> bool:
    """Субтитры клипа поменялись — пересчитать якоря и записать настройки напрямую (без истории). True — меняли."""
    import json

    row = store.db.query_one("SELECT render_settings_json FROM clip_plans WHERE id = ?", (int(clip_plan_id),))
    if not row or not row["render_settings_json"]:
        return False
    try:
        render = json.loads(row["render_settings_json"])
    except (TypeError, ValueError):
        return False
    if not isinstance(render, dict) or not has_anchors(render.get("layers")):
        return False
    plan = store.get_clip_plan(int(clip_plan_id))
    fresh = anchor_render(store, clip_plan_id, plan, render)
    if fresh.get("layers") == render.get("layers"):
        return False
    store.db.execute("UPDATE clip_plans SET render_settings_json = ? WHERE id = ?",
                     (json.dumps(fresh, ensure_ascii=False), int(clip_plan_id)))
    return True

def global_index(payload: dict, line: int, word_i: int) -> int | None:
    """Номер слова в ``payload["words"]`` по строке и месту в ней (как get_clip.subtitles.lines[i].words[j])."""
    from app.clip_subtitles import words_by_line

    words = payload.get("words") or []
    try:
        target = words_by_line(payload.get("lines") or [], words)[int(line)][int(word_i)]
    except (IndexError, TypeError, ValueError, KeyError):
        return None
    return next((i for i, w in enumerate(words) if w is target), None)


def anchor_from_found(store: Any, clip_plan_id: int, found: dict, offset: Any = None) -> dict | None:
    """Якорь для хранения из найденного слова (``subtitle_tools.word_at``: line, word_i, word)."""
    payload = store.get_clip_plan_subtitles(int(clip_plan_id)) or {}
    index = global_index(payload, found.get("line", -1), found.get("word_i", -1))
    if index is None:
        return None
    return normalize_anchor({"index": index, "text": str(found.get("word") or ""), "offset": offset})

def line_of_index(payload: dict, index: Any) -> tuple[int, int] | None:
    """(строка, место в строке) слова ``payload["words"][index]`` — обратное ``global_index``."""
    from app.clip_subtitles import words_by_line

    words = payload.get("words") or []
    try:
        target = words[int(index)]
    except (IndexError, TypeError, ValueError):
        return None
    for li, own in enumerate(words_by_line(payload.get("lines") or [], words)):
        for wj, w in enumerate(own):
            if w is target:
                return li, wj
    return None
