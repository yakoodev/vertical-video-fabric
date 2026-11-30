"""Объяснялки: у каждого числа и термина на экране — источник из ресерча (docs/guides/explainer.md, «Согласование»).

Что на экране у объяснялки: весь текст сценария (субтитры), чипы битов («8 ч», «07:00»), текст графики бита.
Проверка простая и без ИИ:

* числа — цифры (``8``, ``7,5``, ``07:00``, ``30%``) и числительные словами («восемь», «двадцать пять»,
  «половина», «процентов»). Не считаются: номер пункта («номер два», плашка ``#2``) и «один/одна/одну» — это почти
  всегда не утверждение («хотя бы одну ошибку»);
* термины — список ``terms``, который агент (или владелец) отметил в сценарии («мелатонин», «быстрый сон»);
* утверждение (claim) ``{text, source}`` — кусок текста ровно как в сценарии и id источника из ресерча.
  Число или термин покрыт, если лежит внутри куска утверждения с живым источником;
* исключение (exempt) ``{text, why}`` — число без источника по понятной причине («три ошибки» — счёт пунктов
  ролика); причина видна владельцу на шаге «Текст до озвучки».

``check(...)`` → ``{ok, issues, warnings, covered, numbers, terms, sources}``; ``ok`` — нет ``issues``. Ошибки
блокируют отправку текста и раскадровки на одобрение (app/explainer_gates.py) и рендер.
"""

from __future__ import annotations

import re
from typing import Any

MAX_CLAIMS = 80
MAX_TERMS = 40
MAX_SOURCES = 40

_UNITS = ("два", "две", "двух", "двум", "двумя", "три", "трех", "трем", "тремя", "четыре", "четырех", "четырем",
          "четырьмя")
_BASES = ("пят", "шест", "сем", "восем", "девят", "десят", "одиннадцат", "двенадцат", "тринадцат", "четырнадцат",
          "пятнадцат", "шестнадцат", "семнадцат", "восемнадцат", "девятнадцат", "двадцат", "тридцат")
_TENS = ("сорок", "сорока", "пятьдесят", "пятидесяти", "шестьдесят", "шестидесяти", "семьдесят", "семидесяти",
         "восемьдесят", "восьмидесяти", "девяносто", "девяноста", "сто", "двести", "двухсот", "триста", "трехсот",
         "четыреста", "четырехсот", "пятьсот", "пятисот", "шестьсот", "семьсот", "восемьсот", "девятьсот")
_BIG = ("тысяча", "тысячи", "тысяч", "тысячу", "тысячей", "тысячам", "миллион", "миллиона", "миллионов", "миллиону",
        "миллиард", "миллиарда", "миллиардов")
_PARTS = ("ноль", "нуля", "нулю", "полтора", "полторы", "полутора", "половина", "половину", "половины", "половине",
          "треть", "трети", "четверть", "четверти", "полчаса", "полгода", "полдня", "полминуты", "процент", "процента",
          "процентов", "процентам", "восьми", "восемью", "восьмью")
# «семью» (семья) и «пятью»/«шестью» как слова-омонимы встречаются редко, но «семью» — почти всегда семья.
NUMBER_WORDS = frozenset(_UNITS + _TENS + _BIG + _PARTS + tuple(
    f"{b}{end}" for b in _BASES for end in ("ь", "и", "ью") if f"{b}{end}" != "семью"))
_TOKEN_RE = re.compile(r"\d+(?:[.,:]\d+)*\s?%?|[а-яёa-z]+", re.IGNORECASE)
_ORDINAL_BEFORE = ("номер",)


def norm(text: Any) -> str:
    """Для сравнения: нижний регистр, ё → е, одиночные пробелы, кавычки и тире как пробел не трогаем."""
    return " ".join(str(text or "").lower().replace("ё", "е").split())


def number_spans(text: str) -> list[tuple[int, int, str]]:
    """Числа в нормализованном тексте: ``(начало, конец, как написано)``; соседние числительные — одно число."""
    out: list[tuple[int, int, str]] = []
    prev_word = ""
    for m in _TOKEN_RE.finditer(text):
        token = m.group(0)
        is_digit = token[0].isdigit()
        is_number = is_digit or token in NUMBER_WORDS
        if is_number and prev_word in _ORDINAL_BEFORE:
            is_number = False
        if is_number:
            if out and not text[out[-1][1]:m.start()].strip():  # «двадцать пять», «восемь процентов»
                start = out[-1][0]
                out[-1] = (start, m.end(), text[start:m.end()])
            else:
                out.append((m.start(), m.end(), token))
        prev_word = "" if is_digit else token
    return [(a, b, t.strip()) for a, b, t in out]


def term_spans(text: str, term: str) -> list[tuple[int, int, str]]:
    """Термин в тексте: с начала слова, окончание может меняться («мелатонин» → «мелатонина»)."""
    t = norm(term)
    if len(t) < 2:
        return []
    stem = t[:-1] if len(t) > 5 and " " not in t else t
    pattern = re.compile(r"(?<![а-яa-z0-9])" + re.escape(stem) + r"[а-яa-z]*", re.IGNORECASE)
    return [(m.start(), m.end(), m.group(0)) for m in pattern.finditer(text)]


def _claim_spans(text: str, items: list[dict]) -> list[tuple[int, int, dict]]:
    spans = []
    for item in items:
        frag = norm(item.get("text"))
        if not frag:
            continue
        start = text.find(frag)
        while start >= 0:
            spans.append((start, start + len(frag), item))
            start = text.find(frag, start + 1)
    return spans


def _covered(spans: list[tuple[int, int, dict]], a: int, b: int) -> dict | None:
    return next((item for s, e, item in spans if s <= a and b <= e), None)


def _context(text: str, a: int, b: int) -> str:
    left = max(0, a - 30)
    right = min(len(text), b + 30)
    return ("…" if left else "") + text[left:right] + ("…" if right < len(text) else "")


SECTION_LABELS = {"hook": "крючок", "intro": "вступление", "cta": "концовка", "body": "текст",
                  # биты скелета «вокс» (app/explainer_vox.py)
                  "cold_open": "холодный старт", "go_back": "поворот назад", "build_up": "нарастание",
                  "complication": "осложнение", "resolution": "развязка"}


def screen_texts(script: dict, beats: list[dict]) -> list[dict]:
    """Всё, что зритель прочтёт в кадре: разделы сценария (субтитры), чипы и графика битов."""
    out: list[dict] = []
    for sec in (script or {}).get("sections") or []:
        label = f"пункт {sec.get('n')}" if sec.get("kind") == "point" else SECTION_LABELS.get(sec.get("kind"), "текст")
        out.append({"where": f"субтитры · {label}", "text": str(sec.get("text") or ""), "kind": "captions"})
    if not out and (script or {}).get("text"):
        out.append({"where": "субтитры", "text": str(script["text"]), "kind": "captions"})
    for beat in beats or []:
        chip = beat.get("chip")
        chip_text = chip.get("text") if isinstance(chip, dict) else chip
        if chip_text:
            word = (chip.get("word") if isinstance(chip, dict) else None) or beat.get("chip_word") or ""
            out.append({"where": f"чип бита {beat.get('i')}", "text": str(chip_text), "kind": "chip",
                        "word": str(word), "beat_text": str(beat.get("text") or "")})
        graphic = beat.get("graphic")
        if isinstance(graphic, dict):
            strings = [str(v) for v in (graphic.get("params") or {}).values() if isinstance(v, (str, int, float))]
            if strings:
                out.append({"where": f"графика бита {beat.get('i')}", "text": " · ".join(strings), "kind": "graphic"})
    return out


def clean_claims(raw: Any) -> dict:
    """``{claims [{text, source}], terms [..], exempt [{text, why}]}`` из того, что прислали (агент, владелец)."""
    raw = raw if isinstance(raw, dict) else {}
    claims, exempt, terms = [], [], []
    for item in raw.get("claims") or []:
        if isinstance(item, dict) and str(item.get("text") or "").strip():
            claims.append({"text": " ".join(str(item["text"]).split())[:300],
                           "source": str(item.get("source") or "").strip()[:40]})
    for item in raw.get("exempt") or []:
        if isinstance(item, str):
            item = {"text": item}
        if isinstance(item, dict) and str(item.get("text") or "").strip():
            exempt.append({"text": " ".join(str(item["text"]).split())[:300], "why": str(item.get("why") or "").strip()[:200]})
    for term in raw.get("terms") or []:
        term = " ".join(str(term or "").split())[:60]
        if term and term.lower() not in {t.lower() for t in terms}:
            terms.append(term)
    return {"claims": claims[:MAX_CLAIMS], "terms": terms[:MAX_TERMS], "exempt": exempt[:MAX_CLAIMS]}


def check(script: dict, beats: list[dict], research: dict | None, claims: dict | None) -> dict:
    """Числа и термины на экране без источника. Ничего не меняет и никуда не ходит."""
    research = research or {}
    sources = {str(s.get("id")): s for s in research.get("sources") or [] if isinstance(s, dict) and s.get("id")}
    marked = clean_claims(claims)
    issues: list[dict] = []
    warnings: list[str] = []
    live = []
    for claim in marked["claims"]:
        if claim["source"] in sources:
            live.append(claim)
        else:
            issues.append({"kind": "claim_source", "where": "утверждения", "text": claim["text"],
                           "message": f"источник «{claim['source'] or '—'}» не найден в ресерче",
                           "fix": "explainer_set_research — добавь источник, или поправь source у утверждения"})
    for item in marked["exempt"]:
        if not item["why"]:
            issues.append({"kind": "exempt", "where": "исключения", "text": item["text"],
                           "message": "исключение без причины", "fix": "why — почему без источника (видит владелец)"})
    exempt = [e for e in marked["exempt"] if e["why"]]
    texts = screen_texts(script, beats)
    all_text = norm(" ".join(t["text"] for t in texts))
    covered: list[dict] = []
    numbers = 0
    seen_claims: set[str] = set()

    def note(item: dict, what: str) -> None:
        if "source" in item:
            src = sources.get(item["source"]) or {}
            covered.append({"text": what, "claim": item["text"], "source": item["source"],
                            "title": src.get("title") or "", "url": src.get("url") or ""})
            seen_claims.add(norm(item["text"]))
        else:
            covered.append({"text": what, "claim": item["text"], "exempt": item["why"]})
            seen_claims.add(norm(item["text"]))

    for entry in texts:
        text = norm(entry["text"])
        if entry["kind"] == "chip":
            frag_ok = next((c for c in live if norm(entry["text"]) in norm(c["text"])
                            or (entry["word"] and norm(entry["word"]) in norm(c["text"])
                                and norm(c["text"]) in all_text)), None)
            frag_ok = frag_ok or next((e for e in exempt if norm(entry["text"]) in norm(e["text"])), None)
            if not number_spans(text):
                continue
            numbers += 1
            if frag_ok:
                note(frag_ok, entry["text"])
            else:
                issues.append({"kind": "chip", "where": entry["where"], "text": entry["text"],
                               "message": f"чип «{entry['text']}» без источника",
                               "context": entry.get("beat_text", ""),
                               "fix": "утверждение с источником на фразу бита (explainer_mark_claims) или убрать чип"})
            continue
        spans = _claim_spans(text, live) + _claim_spans(text, exempt)
        for a, b, token in number_spans(text):
            numbers += 1
            hit = _covered(spans, a, b)
            if hit is None and entry["kind"] == "graphic":
                # Графика повторяет число фразы («−30%» к «падает на 30%»): годится утверждение с тем же числом.
                hit = next((c for c in live + exempt if token in norm(c["text"]) and norm(c["text"]) in all_text), None)
            if hit:
                note(hit, token)
            else:
                issues.append({"kind": "number", "where": entry["where"], "text": token,
                               "message": f"число «{token}» без источника", "context": _context(text, a, b),
                               "fix": "explainer_mark_claims: claims [{text: фраза с числом как в тексте, source: id}] "
                                      "— или убрать число из текста"})
        for term in marked["terms"]:
            for a, b, token in term_spans(text, term):
                hit = _covered(spans, a, b)
                if hit:
                    note(hit, token)
                else:
                    issues.append({"kind": "term", "where": entry["where"], "text": token,
                                   "message": f"термин «{token}» без источника", "context": _context(text, a, b),
                                   "fix": "утверждение с источником на фразу с термином (explainer_mark_claims)"})
    for claim in marked["claims"] + marked["exempt"]:
        if norm(claim["text"]) not in all_text:
            warnings.append(f"фразы «{claim['text'][:80]}» нет в тексте на экране — поправь text утверждения")
    used = {c.get("source") for c in covered if c.get("source")}
    unused = [sid for sid in sources if sid not in used]
    out = {"ok": not issues, "issues": issues, "warnings": warnings, "covered": covered, "numbers": numbers,
           "terms": marked["terms"], "sources": len(sources), "unused_sources": unused}
    out["summary"] = (f"Все числа и термины на экране с источником ({len(covered)})." if not issues else
                      f"Без источника: {len(issues)} — " + "; ".join(f"{i['where']}: «{i['text']}»" for i in issues[:6])
                      + ("…" if len(issues) > 6 else ""))
    return out


__all__ = ["NUMBER_WORDS", "check", "clean_claims", "norm", "number_spans", "screen_texts", "term_spans"]
