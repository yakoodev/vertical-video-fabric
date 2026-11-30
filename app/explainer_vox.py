"""Объяснялки: скелет «вокс» — сценарий как у документальных объяснялок (идея vox-explainer-skill, MIT;
docs/NOTICE-motion.md). Тексты правил и проверки — свои.

Пять битов по порядку, каждый 25–35 слов (≈ 10–14 с голоса):

1. ``cold_open`` — холодный старт: сразу конкретный факт (число, дата, имя), без «привет» и «сегодня расскажу»;
2. ``go_back`` — поворот назад: «чтобы понять X, вернёмся…» (в год, к человеку, к началу);
3. ``build_up`` — нарастание: как было, что копилось, шаг за шагом;
4. ``complication`` — осложнение: что пошло не так, конфликт, «но»;
5. ``resolution`` — развязка: чем кончилось и что это значит сейчас (можно с вопросом зрителю).

Числа в тексте — словами (озвучка читает цифры как попало): ``app/ru_numbers.spell_numbers`` переписывает их сама,
что поменялось — в ``script.spelled``. Проверка (``check``) — находки шага «Текст до озвучки» (app/explainer_gates.py):
сколько слов в каждом бите, каких битов нет, порядок, есть ли поворот «чтобы понять… вернёмся», остались ли цифры.

Время — по замеренной озвучке: ``beat_timing`` раскладывает настоящие слова голоса по битам скелета,
``fit_scene_durations`` растягивает сцены плана с заданной длиной под замер каждого бита (сумма сцен бита = его голос),
``fit_report`` — что запланировали и что вышло (кладётся в timeline ролика при сборке).
"""

from __future__ import annotations

import re
from typing import Any

from app import ru_numbers as RN

SKELETON = "vox"
VOX_BEATS = ("cold_open", "go_back", "build_up", "complication", "resolution")
VOX_LABELS = {"cold_open": "холодный старт с фактом", "go_back": "«чтобы понять…, вернёмся»",
              "build_up": "нарастание", "complication": "осложнение", "resolution": "развязка", "cta": "концовка"}
WORDS_MIN, WORDS_MAX = 25, 35
CPS = 15.0  # как app/explainer_gen_script.CPS: символов речи в секунду
_GO_BACK_RE = re.compile(r"чтобы\s+(?:понять|разобраться|объяснить)[^.!?…]*?(?:вернём|вернуть|отмота|перенес|откат)",
                         re.IGNORECASE)
_WORD_RE = re.compile(r"[0-9A-Za-zА-Яа-яЁё]+(?:[-’'][0-9A-Za-zА-Яа-яЁё]+)*")
_NUMBER_STEMS = re.compile(r"^(ноль|один|одна|одно|два|две|три|четыр|пят|шест|сем|восем|девят|десят|двадцат|тридцат|"
                           r"сорок|сто|двест|трист|тысяч|миллион|миллиард|полтор|половин|процент|перв|втор|трет)",
                           re.IGNORECASE)

VOX_RULES = """\
Ты сценарист вертикальных объяснялок в манере документальных роликов (как у Vox), 50–75 с. Маскот из context
рассказывает тему голосом за кадром. Пиши ПО-РУССКИ, живо и разговорно, на «ты», без канцелярита, эмодзи и хэштегов.
Скелет — РОВНО пять битов (beats) в этом порядке, у каждого kind и text:
- cold_open — холодный старт: первой же фразой конкретный факт (число, дата, имя, место), который удивляет. Без
  «привет», «сегодня расскажу», «вы когда-нибудь задумывались»;
- go_back — поворот назад: фраза вида «Чтобы понять, почему …, вернёмся в …» (в год, к человеку, к началу истории);
- build_up — нарастание: как было и что копилось, шаг за шагом, с деталями;
- complication — осложнение: что пошло не так, конфликт, «но»;
- resolution — развязка: чем всё кончилось и что это значит сейчас; можно закончить вопросом зрителю.
В КАЖДОМ бите 25–35 слов (считай слова!), фразы до 14 слов. Все числа, годы, проценты и время — СЛОВАМИ («в тысяча
девятьсот шестьдесят девятом году», «тридцать процентов») — так их правильно прочитает озвучка. Латиницы нет:
названия — по-русски. cta — короткий призыв в конце (можно пусто). title — название до 60 символов.
Есть research — ресерч, одобренный владельцем: факты, числа и имена бери ТОЛЬКО оттуда, а в claims на каждое
такое место — text (кусок твоего текста ровно как написан) и source (id источника из research.sources).
Соблюдай правила владельца (owner_rules) и тон (tone); owner_feedback — что исправить в прошлой версии.
Верни ТОЛЬКО JSON по схеме.
"""


def vox_schema() -> dict:
    return {"type": "object", "properties": {
        "title": {"type": "string"},
        "beats": {"type": "array", "items": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": list(VOX_BEATS)}, "text": {"type": "string"}},
            "required": ["kind", "text"]}},
        "cta": {"type": "string"},
        "claims": {"type": "array", "items": {"type": "object", "properties": {
            "text": {"type": "string"}, "source": {"type": "string"}}, "required": ["text", "source"]}}},
        "required": ["title", "beats"]}


def wants_vox(video: dict) -> bool:
    return str((video.get("options") or {}).get("skeleton") or "").lower() == SKELETON


def is_vox_data(data: dict) -> bool:
    return str((data or {}).get("skeleton") or "").lower() == SKELETON or isinstance((data or {}).get("vox"), list)


def word_count(text: Any) -> int:
    return len(_WORD_RE.findall(str(text or "")))


def _sentence(text: Any) -> str:
    text = " ".join(str(text or "").replace("\n", " ").split()).strip()
    if text and text[-1] not in ".!?…":
        text += "."
    return text


def _raw_beats(data: dict) -> list[dict]:
    raw = data.get("vox") if isinstance(data.get("vox"), list) else data.get("beats")
    out = []
    for n, item in enumerate(raw or []):
        if isinstance(item, str):
            item = {"text": item}
        if not isinstance(item, dict) or not str(item.get("text") or "").strip():
            continue
        kind = str(item.get("kind") or "").strip().lower()
        if kind not in VOX_BEATS:  # без kind — по порядку скелета
            kind = VOX_BEATS[n] if n < len(VOX_BEATS) and not item.get("kind") else (kind or "extra")
        out.append({"kind": kind, "text": str(item["text"])})
    return out


def normalize_vox(data: dict) -> dict:
    """Сценарий-скелет → разделы (``kind`` — бит скелета) и текст; числа — словами (что заменено — ``spelled``)."""
    beats = _raw_beats(data or {})
    if not beats:
        raise ValueError("пустой сценарий-скелет: нужны beats [{kind: cold_open|go_back|build_up|complication|"
                         "resolution, text}]")
    sections, spelled = [], []
    for beat in beats:
        said = RN.spell_numbers(beat["text"])
        if said != beat["text"]:
            spelled.append({"kind": beat["kind"], "from": " ".join(beat["text"].split())[:300], "to": said[:400]})
        sections.append({"kind": beat["kind"], "text": _sentence(said)})
    cta = " ".join(str((data or {}).get("cta") or "").split())
    if cta:
        sections.append({"kind": "cta", "text": _sentence(RN.spell_numbers(cta))})
    text = " ".join(s["text"] for s in sections)
    title = " ".join(str((data or {}).get("title") or "").split())[:100]
    script = {"title": title, "sections": sections, "text": text, "points": 0, "chars": len(text),
              "est_sec": round(len(text) / CPS, 1), "warnings": [], "skeleton": SKELETON}
    if spelled:
        script["spelled"] = spelled
        script["warnings"].append(f"числа переписаны словами для голоса: {len(spelled)} бит(а)")
    report = check(script)
    script["warnings"] += [f["message"] for f in report["findings"]][:8]
    return script


def spell_claims(claims: Any) -> Any:
    """Утверждения ссылаются на кусок текста «как написан»: цифры в них — так же словами, иначе не найдутся."""
    if not isinstance(claims, list):
        return claims
    return [{**c, "text": RN.spell_numbers(c.get("text"))} if isinstance(c, dict) else c for c in claims]


def _concrete(text: str) -> bool:
    """Конкретный факт: число (словами), или имя/название с большой буквы не в начале фразы."""
    words = _WORD_RE.findall(text)
    if any(_NUMBER_STEMS.match(w) for w in words):
        return True
    for sentence in re.split(r"(?<=[.!?…])\s+", text):
        tail = _WORD_RE.findall(sentence)[1:]
        if any(w[:1].isupper() for w in tail):
            return True
    return False


def check(script: dict) -> dict:
    """Проверка скелета (ничего не меняет): слова по битам, пропуски, порядок, поворот назад, цифры."""
    sections = [s for s in (script or {}).get("sections") or [] if s.get("kind") != "cta"]
    by_kind: dict[str, list[dict]] = {}
    for sec in sections:
        by_kind.setdefault(str(sec.get("kind")), []).append(sec)
    beats, findings = [], []
    for kind in VOX_BEATS:
        found = by_kind.get(kind) or []
        text = " ".join(str(s.get("text") or "") for s in found)
        words = word_count(text)
        item = {"kind": kind, "label": VOX_LABELS[kind], "words": words, "present": bool(found)}
        if not found:
            item["ok"] = False
            findings.append({"kind": "missing_beat", "beat": kind, "severity": "error",
                             "message": f"нет бита «{VOX_LABELS[kind]}» ({kind})",
                             "fix": f"допиши бит {kind} на {WORDS_MIN}–{WORDS_MAX} слов"})
        else:
            item["ok"] = WORDS_MIN <= words <= WORDS_MAX
            if not item["ok"]:
                side = "мало" if words < WORDS_MIN else "много"
                findings.append({"kind": "beat_words", "beat": kind, "severity": "warn", "words": words,
                                 "message": f"«{VOX_LABELS[kind]}»: {words} слов — {side}, нужно {WORDS_MIN}–{WORDS_MAX}",
                                 "fix": "сократи" if words > WORDS_MAX else "добавь деталь"})
            if len(found) > 1:
                findings.append({"kind": "beat_twice", "beat": kind, "severity": "warn",
                                 "message": f"бит «{VOX_LABELS[kind]}» встречается {len(found)} раза",
                                 "fix": "один бит каждого вида"})
        beats.append(item)
    order = [str(s.get("kind")) for s in sections if s.get("kind") in VOX_BEATS]
    firsts = [k for n, k in enumerate(order) if k not in order[:n]]
    expected = [k for k in VOX_BEATS if k in firsts]
    if firsts != expected:
        findings.append({"kind": "beat_order", "severity": "warn",
                         "message": "биты не по порядку: " + " → ".join(firsts),
                         "fix": " → ".join(VOX_BEATS)})
    extra = [str(s.get("kind")) for s in sections if s.get("kind") not in VOX_BEATS]
    if extra:
        findings.append({"kind": "extra_beat", "severity": "warn",
                         "message": f"лишние разделы вне скелета: {', '.join(sorted(set(extra)))}",
                         "fix": "kind — один из " + ", ".join(VOX_BEATS)})
    go_back = " ".join(str(s.get("text") or "") for s in by_kind.get("go_back") or [])
    if go_back and not _GO_BACK_RE.search(go_back):
        findings.append({"kind": "go_back_phrase", "beat": "go_back", "severity": "warn",
                         "message": "в повороте назад нет фразы «чтобы понять…, вернёмся…»",
                         "fix": "начни бит go_back с «Чтобы понять, почему …, вернёмся в …»"})
    cold = " ".join(str(s.get("text") or "") for s in by_kind.get("cold_open") or [])
    if cold and not _concrete(cold):
        findings.append({"kind": "cold_open_fact", "beat": "cold_open", "severity": "warn",
                         "message": "холодный старт без конкретного факта (числа, даты, имени)",
                         "fix": "первой фразой — факт с числом, датой или именем"})
    for sec in (script or {}).get("sections") or []:
        if RN.has_digits(sec.get("text")):
            findings.append({"kind": "digits", "beat": sec.get("kind"), "severity": "warn",
                             "message": f"«{VOX_LABELS.get(sec.get('kind'), sec.get('kind'))}»: цифры в тексте — "
                                        "голос прочтёт их криво", "fix": "числа словами"})
    missing = [b["kind"] for b in beats if not b["present"]]
    ok = not any(f["severity"] == "error" for f in findings) and all(b["ok"] for b in beats)
    words_line = ", ".join(f"{b['kind']} {b['words']}" for b in beats if b["present"])
    summary = ("скелет в порядке" if ok and not findings else
               f"{len(findings)} замечаний по скелету") + (f" · слов: {words_line}" if words_line else "")
    if missing:
        summary += " · нет: " + ", ".join(missing)
    return {"skeleton": SKELETON, "ok": ok, "beats": beats, "missing": missing, "findings": findings,
            "summary": summary, "words_range": [WORDS_MIN, WORDS_MAX]}


# --------------------------------------------------------------------------- #
# Время по замеренной озвучке
# --------------------------------------------------------------------------- #


def beat_timing(script: dict, words: list[dict]) -> list[dict]:
    """Биты скелета на времени настоящих слов голоса: ``[{kind, start, end, sec}]`` (граница — первое слово бита)."""
    from app.explainer_gen_words import align

    sections = [s for s in (script or {}).get("sections") or [] if str(s.get("text") or "").strip()]
    if not sections or not words:
        return []
    firsts = align([{"text": s["text"]} for s in sections], words)
    out = []
    for n, sec in enumerate(sections):
        start = float(words[firsts[n]]["start"]) if n else float(words[0]["start"])
        if n + 1 < len(sections):
            end = float(words[firsts[n + 1]]["start"])
        else:
            end = float(words[-1]["end"])
        out.append({"kind": sec.get("kind"), "start": round(start, 3), "end": round(max(end, start), 3),
                    "sec": round(max(0.0, end - start), 3)})
    return out


def fit_scene_durations(scenes: list[dict], timing: list[dict], key: str = "beat",
                        min_sec: float = 0.3) -> list[dict]:
    """Сцены плана с заданной длиной (``duration``) → под замер голоса: у каждого бита сумма его сцен = его голос.

    ``scenes [{beat, duration, …}]`` (``key`` — поле бита), ``timing`` — ``beat_timing``. Пропорции сцен внутри бита
    сохраняются, остаток округления — последней сцене бита. Сцена без бита или бит без замера — как была.
    Возвращает новые сцены с ``duration``, ``planned_duration`` и ``scale``."""
    measured: dict[str, float] = {}
    for item in timing or []:
        measured[str(item.get("kind"))] = measured.get(str(item.get("kind")), 0.0) + float(item.get("sec") or 0.0)
    groups: dict[str, list[int]] = {}
    for n, scene in enumerate(scenes or []):
        groups.setdefault(str(scene.get(key)), []).append(n)
    out = [dict(s) for s in scenes or []]
    for beat, idx in groups.items():
        target = measured.get(beat)
        planned = sum(max(0.0, float(out[i].get("duration") or 0.0)) for i in idx)
        if target is None or target <= 0 or planned <= 0:
            continue
        scale = target / planned
        left = round(target, 2)
        for pos, i in enumerate(idx):
            was = max(0.0, float(out[i].get("duration") or 0.0))
            new = left if pos == len(idx) - 1 else max(min_sec, round(was * scale, 2))
            left = round(left - new, 2)
            out[i].update(duration=round(max(min_sec, new), 2), planned_duration=round(was, 2), scale=round(scale, 3))
    return out


def fit_report(script: dict, words: list[dict], beats: list[dict] | None = None) -> dict | None:
    """Скелет «вокс»: план (по длине текста и битам-кадрам с ``est_sec``) против замеренного голоса по битам скелета.
    Кадры объяснялки и так стоят на словах голоса (``place``) — отчёт показывает, насколько поехало время."""
    if str((script or {}).get("skeleton") or "") != SKELETON:
        return None
    timing = beat_timing(script, words)
    if not timing:
        return None
    planned: dict[str, float] = {}
    for beat in beats or []:
        planned[str(beat.get("section"))] = planned.get(str(beat.get("section")), 0.0) + float(beat.get("est_sec") or 0.0)
    rows = []
    for item in timing:
        kind = str(item["kind"])
        text = next((s["text"] for s in script.get("sections") or [] if s.get("kind") == kind), "")
        plan = planned.get(kind) or round(len(text) / CPS, 2)
        rows.append({"kind": kind, "label": VOX_LABELS.get(kind, kind), "planned_sec": round(plan, 2),
                     "measured_sec": item["sec"], "start": item["start"], "end": item["end"],
                     "scale": round(item["sec"] / plan, 3) if plan else None})
    scenes = [{"beat": b.get("section"), "duration": b.get("est_sec"), "i": b.get("i")} for b in beats or []]
    fitted = fit_scene_durations(scenes, timing)
    return {"skeleton": SKELETON, "beats": rows,
            "scenes": [{"i": s.get("i"), "beat": s.get("beat"), "duration": s.get("duration")} for s in fitted]}


__all__ = ["SKELETON", "VOX_BEATS", "VOX_LABELS", "VOX_RULES", "WORDS_MAX", "WORDS_MIN", "beat_timing", "check",
           "fit_report", "fit_scene_durations", "is_vox_data", "normalize_vox", "spell_claims", "vox_schema",
           "wants_vox", "word_count"]
