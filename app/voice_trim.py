"""voice_trim — почистить живую запись голоса (идея video-talkcraft): слова-паразиты, фальстарты и длинные паузы
→ список вырезов → вырезы клипа (``render.cuts``: не трогают файл, Ctrl+Z, видно на таймлайне).

Всё по сохранённым пословным субтитрам клипа (без новой транскрипции) и, если есть, по сценарию — тексту, который
диктор должен был сказать:

* паразиты — «э», «ээ», «эм», «ну» отдельно, «типа», «короче», «как бы», «в общем», «это самое», «значит» отдельно
  (слова из ``app/cuts_suggest.py`` и свои); слово, которое есть в сценарии на этом месте, — не паразит;
* фальстарты — повтор начала фразы («я пошёл в… я пошёл в магазин»: первое вхождение режется, остаётся последнее),
  оборванное слово перед тем же словом целиком («мага… магазин»), заикание («я я я»); со сценарием — дубль фразы
  сценария (дубль режется, остаётся последний полный) и вставки не из сценария (короткие — режутся, длинные —
  только предлагаются: может, это нарочно);
* паузы — тишина между оставшимися словами длиннее ``max_pause`` ужимается до ``keep_pad`` с каждой стороны,
  тишина до первого и после последнего слова — тоже.

Стыки ложатся в тишину между словами (``keep_pad`` у каждого слова), звук на стыке сглаживается фейдом ``fade_ms``
(``transition.jump_fade``, app/transitions.py). Время — шкала «куски подряд», как ``render.cuts`` и субтитры.

``plan_trim`` — только расчёт (предпросмотр: что уйдёт и почему, сколько секунд); ``apply_trim`` — сохранить вырезы
клипа со снимком для отмены. HTTP — ``POST /api/clip-plans/{id}/cuts/voice-trim`` (app/cuts_api.py), MCP —
``voice_trim`` (app/cut_tools.py), кнопка — «Почистить голос» в разделе вырезов.
"""

from __future__ import annotations

import difflib
import re
from typing import Any

from app.cuts_map import MIN_CUT_SEC, MERGE_GAP_SEC, cuts_total, normalize_cuts
from app.cuts_suggest import (
    EMPHATIC_REPEATS, FILLER_PHRASES, FILLER_WORDS, HESITATION_RE, STANDALONE_GAP_SEC, STANDALONE_ONLY, _clean_words,
    _norm_word,
)

# Свои паразиты сверх cuts_suggest: отдельно стоящие «значит», «вот», «так» в начале — только между паузами.
TRIM_FILLERS = FILLER_WORDS | {"типо", "короч", "кароче", "эээ", "ммм", "хм", "мм"}
TRIM_STANDALONE = STANDALONE_ONLY | {"значит", "вот", "ой"}
TRIM_PHRASES = FILLER_PHRASES + (("так", "сказать"), ("скажем", "так"), ("ну", "вот"), ("как", "бы"))
DEFAULT_MAX_PAUSE = 0.6
DEFAULT_KEEP_PAD = 0.12
DEFAULT_FADE_MS = 40
FALSE_START_GAP_SEC = 2.0
MAX_REPEAT_NGRAM = 5
MAX_EXTRA_CUT_WORDS = 4  # вставка не из сценария длиннее — только предложить
EDGE_KEEP_SEC = 0.15  # тишины до первого/после последнего слова оставить


def _stem(token: str) -> str:
    """Основа для сравнения со сценарием: первые 5 букв (словоформы «магазин»/«магазине» совпадают)."""
    return token[:5]


def script_tokens(script: Any) -> list[str]:
    return [t for t in (_norm_word(w) for w in re.split(r"\s+", str(script or ""))) if t]


def align_to_script(tokens: list[str], script: list[str]) -> list[int | None]:
    """Для каждого слова записи — номер слова сценария (или None — слова в сценарии нет). Совпадения ищутся по
    основам; при дубле фразы берётся ПОСЛЕДНИЙ дубль (сравнение с конца — у равных блоков выигрывает поздний)."""
    a = [_stem(t) for t in tokens][::-1]
    b = [_stem(t) for t in script][::-1]
    out: list[int | None] = [None] * len(tokens)
    matcher = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    n, m = len(tokens), len(script)
    for block in matcher.get_matching_blocks():
        for k in range(block.size):
            out[n - 1 - (block.a + k)] = m - 1 - (block.b + k)
    return out


def _gap_before(words: list[dict], i: int) -> float:
    return words[i]["start"] - words[i - 1]["end"] if i > 0 else float("inf")


def _gap_after(words: list[dict], i: int) -> float:
    return words[i + 1]["start"] - words[i]["end"] if i + 1 < len(words) else float("inf")


def _filler_marks(words: list[dict], in_script: list[bool]) -> dict[int, str]:
    """Номера слов-паразитов → причина. Слово, совпавшее со сценарием, паразитом не считается."""
    out: dict[int, str] = {}
    n = len(words)
    i = 0
    while i < n:
        token = words[i]["norm"]
        if i + 1 < n and (token, words[i + 1]["norm"]) in TRIM_PHRASES and not (in_script[i] or in_script[i + 1]):
            pause = max(_gap_before(words, i), _gap_after(words, i + 1))
            if pause >= 0.2 or (token, words[i + 1]["norm"]) in (("как", "бы"), ("так", "сказать")):
                out[i] = out[i + 1] = f"паразит «{words[i]['word'].strip()} {words[i + 1]['word'].strip()}»"
                i += 2
                continue
        if not in_script[i]:
            if token in TRIM_FILLERS or (token and HESITATION_RE.match(token)):
                out[i] = f"паразит «{words[i]['word'].strip() or token}»"
            elif token in TRIM_STANDALONE and min(_gap_before(words, i), _gap_after(words, i)) >= STANDALONE_GAP_SEC:
                out[i] = f"паразит «{words[i]['word'].strip()}» между паузами"
        i += 1
    return out


def _false_start_marks(words: list[dict], skip: set[int]) -> dict[int, str]:
    """Фальстарты без сценария: повтор начала фразы, оборванное слово, заикание — режется первое, остаётся последнее."""
    out: dict[int, str] = {}
    toks = [w["norm"] for w in words]
    n = len(toks)
    i = 0
    while i < n:
        if i in skip or not toks[i]:
            i += 1
            continue
        # Повтор n-граммы: words[i:i+k] == words[i+k:i+2k] рядом по времени.
        hit = 0
        for k in range(min(MAX_REPEAT_NGRAM, (n - i) // 2), 0, -1):
            a, b = toks[i:i + k], toks[i + k:i + 2 * k]
            if a == b and words[i + k]["start"] - words[i + k - 1]["end"] <= FALSE_START_GAP_SEC:
                if k == 1 and toks[i] in EMPHATIC_REPEATS:
                    break
                hit = k
                break
        if hit:
            text = " ".join(w["word"].strip() for w in words[i:i + hit])
            for j in range(i, i + hit):
                out[j] = f"фальстарт «{text}» (повтор)" if hit > 1 else f"заикание «{text}»"
            i += hit
            continue
        # Оборванное слово: «мага… магазин» — начало следующего слова.
        if i + 1 < n and 2 <= len(toks[i]) < len(toks[i + 1]) and toks[i + 1].startswith(toks[i]) \
                and words[i + 1]["start"] - words[i]["end"] <= FALSE_START_GAP_SEC:
            out[i] = f"оборванное слово «{words[i]['word'].strip()}» перед «{words[i + 1]['word'].strip()}»"
        i += 1
    return out


def _extra_marks(words: list[dict], match: list[int | None], skip: set[int]) -> tuple[dict[int, str], set[int]]:
    """Со сценарием: слова не из сценария. Короткие вставки — режутся (фальстарт, дубль, оговорка), длинные — risky."""
    out: dict[int, str] = {}
    risky: set[int] = set()
    i = 0
    n = len(words)
    while i < n:
        if match[i] is not None or i in skip:
            i += 1
            continue
        j = i
        while j + 1 < n and match[j + 1] is None and j + 1 not in skip:
            j += 1
        text = " ".join(w["word"].strip() for w in words[i:j + 1])
        size = j - i + 1
        reason = f"нет в сценарии: «{text}»" + (" — дубль/оговорка" if size <= MAX_EXTRA_CUT_WORDS else " — проверь сам")
        for k in range(i, j + 1):
            out[k] = reason
            if size > MAX_EXTRA_CUT_WORDS:
                risky.add(k)
        i = j + 1
    return out, risky


def _span(words: list[dict], first: int, last: int, keep_pad: float, duration: float) -> tuple[float, float]:
    """Вырез под слова first..last: от конца предыдущего слова + pad до начала следующего − pad (стык в тишине)."""
    prev_end = words[first - 1]["end"] if first > 0 else 0.0
    next_start = words[last + 1]["start"] if last + 1 < len(words) else max(duration, words[last]["end"])
    start = min(words[first]["start"], prev_end + keep_pad) if first > 0 else words[first]["start"] - min(
        keep_pad, words[first]["start"])
    end = max(words[last]["end"], next_start - keep_pad) if last + 1 < len(words) else max(duration, words[last]["end"])
    return round(max(prev_end, start), 3), round(min(next_start, end), 3)


def plan_trim(words: Any, duration: float, script: str | None = None, *, fillers: bool = True,
              false_starts: bool = True, pauses: bool = True, max_pause: float = DEFAULT_MAX_PAUSE,
              keep_pad: float = DEFAULT_KEEP_PAD) -> dict:
    """Что вырезать из записи голоса. Ничего не сохраняет.

    Ответ: ``cuts`` [{start, end}] (рекомендованные), ``items`` [{start, end, kind filler|false_start|extra|pause,
    reason, words, risky?}] (всё найденное — для предпросмотра), ``removed_words`` [номера слов], ``saved_sec``,
    ``before_sec``, ``after_sec``, ``script`` {words, matched, missing [слова сценария, которых не слышно]}."""
    clean = _clean_words(words)
    duration = max(float(duration or 0.0), clean[-1]["end"] if clean else 0.0)
    keep_pad = max(0.02, min(0.5, float(keep_pad)))
    max_pause = max(0.2, float(max_pause))
    stoks = script_tokens(script) if script and str(script).strip() else []
    match: list[int | None] = align_to_script([w["norm"] for w in clean], stoks) if stoks else [None] * len(clean)
    in_script = [m is not None for m in match]

    reasons: dict[int, tuple[str, str]] = {}
    risky_words: set[int] = set()
    if fillers:
        for i, why in _filler_marks(clean, in_script).items():
            reasons[i] = ("filler", why)
    if false_starts:
        if stoks:
            extra, risky_words = _extra_marks(clean, match, set(reasons))
            for i, why in extra.items():
                reasons.setdefault(i, ("extra", why))
        for i, why in _false_start_marks(clean, set(reasons)).items():
            if not stoks or not in_script[i] or _dup_of_next(clean, match, i):
                reasons.setdefault(i, ("false_start", why))

    items: list[dict] = []
    removed = sorted(reasons)
    k = 0
    while k < len(removed):
        first = last = removed[k]
        while k + 1 < len(removed) and removed[k + 1] == last + 1 and reasons[removed[k + 1]][0] == reasons[first][0]:
            k += 1
            last = removed[k]
        start, end = _span(clean, first, last, keep_pad, duration)
        if end - start >= MIN_CUT_SEC:
            item = {"start": start, "end": end, "kind": reasons[first][0], "reason": reasons[first][1],
                    "words": " ".join(w["word"].strip() for w in clean[first:last + 1]), "first": first, "last": last}
            if any(i in risky_words for i in range(first, last + 1)):
                item["risky"] = True
            items.append(item)
        k += 1

    if pauses and clean:
        kept = [i for i in range(len(clean)) if i not in reasons or any(
            it.get("risky") and it["first"] <= i <= it["last"] for it in items)]
        bounds: list[tuple[float, float, str]] = []
        if kept:
            bounds.append((0.0, clean[kept[0]]["start"], "lead"))
            for a, b in zip(kept, kept[1:]):
                bounds.append((clean[a]["end"], clean[b]["start"], "mid"))
            bounds.append((clean[kept[-1]]["end"], duration, "tail"))
        for left, right, where in bounds:
            gap = right - left
            if where == "lead":
                start, end = 0.0, right - min(EDGE_KEEP_SEC, gap)
            elif where == "tail":
                start, end = left + min(EDGE_KEEP_SEC, gap), duration
            else:
                if gap <= max_pause:
                    continue
                start, end = left + keep_pad, right - keep_pad
            if end - start >= MIN_CUT_SEC and (where != "mid" or gap > max_pause):
                label = {"lead": "тишина до первого слова", "tail": "тишина после последнего слова"}.get(
                    where, f"пауза {gap:.1f} с".replace(".", ","))
                items.append({"start": round(start, 3), "end": round(end, 3), "kind": "pause", "reason": label,
                              "words": ""})

    items.sort(key=lambda it: (it["start"], it["end"]))
    for it in items:
        it.pop("first", None)
        it.pop("last", None)
    cuts = normalize_cuts(_merge([it for it in items if not it.get("risky")]))
    saved = cuts_total(cuts)
    out = {
        "cuts": cuts,
        "items": items,
        "removed_words": [i for i in removed if i not in risky_words],
        "saved_sec": saved,
        "before_sec": round(duration, 3),
        "after_sec": round(max(0.0, duration - saved), 3),
        "counts": {kind: sum(1 for it in items if it["kind"] == kind) for kind in ("filler", "false_start", "extra", "pause")},
    }
    if stoks:
        heard = {m for m in match if m is not None}
        missing = [stoks[i] for i in range(len(stoks)) if i not in heard]
        out["script"] = {"words": len(stoks), "matched": len(heard), "missing": missing[:40]}
    return out


def _dup_of_next(words: list[dict], match: list[int | None], i: int) -> bool:
    """Со сценарием: слово совпало со сценарием, но это дубль — то же слово сценария совпало и позже."""
    return match[i] is not None and any(m == match[i] for m in match[i + 1:])


def _merge(items: list[dict]) -> list[dict]:
    out: list[dict] = []
    for it in sorted(items, key=lambda x: (x["start"], x["end"])):
        if out and it["start"] <= out[-1]["end"] + MERGE_GAP_SEC:
            out[-1]["end"] = max(out[-1]["end"], it["end"])
        else:
            out.append({"start": it["start"], "end": it["end"]})
    return out


# ---------------------------------------------------------------- клип сервиса


def plan_for_clip(store: Any, clip_plan_id: int, script: str | None = None, **options: Any) -> dict:
    """``plan_trim`` по словам субтитров клипа (шкала «куски подряд», как render.cuts)."""
    from app.cuts import plan_duration

    plan = store.get_clip_plan(int(clip_plan_id))
    payload = store.get_clip_plan_subtitles(int(clip_plan_id)) or {}
    words = payload.get("words") or []
    if not words:
        raise ValueError("у клипа нет пословных субтитров — сначала сделайте субтитры (вкладка «Субтитры»)")
    out = plan_trim(words, plan_duration(plan), script, **options)
    existing = normalize_cuts((plan.get("render_settings") or {}).get("cuts"))
    if existing:
        out["existing_cuts"] = existing
    return out


def apply_trim(store: Any, clip_plan_id: int, cuts: list[dict], *, merge: bool = True,
               fade_ms: float | None = DEFAULT_FADE_MS, label: str | None = "почистить голос") -> dict:
    """Сохранить вырезы чистки в клип (со снимком для отмены, ``label`` None — без снимка): ``merge`` — вместе с
    прежними вырезами клипа, иначе — вместо них. ``fade_ms`` — сглаживание звука на стыках (transition.jump_fade),
    None/0 — как было."""
    from app.clip_history import snapshot
    from app.cuts import check_cuts_for_plan, cuts_total, plan_duration
    from app.transitions import normalize_transition

    plan = store.get_clip_plan(int(clip_plan_id))
    rs = dict(plan.get("render_settings") or {})
    wanted = (normalize_cuts(rs.get("cuts")) if merge else []) + list(cuts or [])
    clean, problems = check_cuts_for_plan(plan, normalize_cuts(wanted))
    if problems:
        raise ValueError("; ".join(problems))
    if label:
        snapshot(store, int(clip_plan_id), label)  # Ctrl+Z; у агента снимок делает сам цикл (before_change)
    rs["cuts"] = clean
    if fade_ms:
        rs["transition"] = {**normalize_transition(rs.get("transition")), "jump_fade": round(float(fade_ms) / 1000, 3)}
    fresh = store.set_clip_plan_render_settings(int(clip_plan_id), rs)
    before = plan_duration(plan)
    saved = cuts_total(clean)
    return {"cuts": clean, "saved_sec": saved, "before_sec": before, "after_sec": round(max(0.0, before - saved), 3),
            "jump_fade": ((fresh.get("render_settings") or {}).get("transition") or {}).get("jump_fade"),
            "render_settings": fresh.get("render_settings")}
