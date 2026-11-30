"""Числа словами по-русски — для озвучки: TTS читает «1969» и «30%» как попало, словами — правильно.

``number_words(1969)`` → «тысяча девятьсот шестьдесят девять» (одна тысяча — просто «тысяча»);
``ordinal_words(1969, "prep")`` → «тысяча девятьсот шестьдесят девятом» («в 1969 году»);
``spell_numbers(text)`` — все числа текста словами: целые, дроби («7,5» → «семь целых пять десятых»), проценты
(«30%» → «тридцать процентов»), время («07:30» → «семь тридцать»), годы перед «год/году/года» — порядковым.
Род целого — мужской (существительное после числа не разбирается); «одна/две» — у тысяч и дробей.

Своё (свой маленький помощник вместо зависимости): вариант ``app/voice_asr._number_words`` умеет только до 99.
"""

from __future__ import annotations

import re

_UNITS_M = ("ноль", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять")
_UNITS_F = ("ноль", "одна", "две", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять")
_TEENS = ("десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать", "шестнадцать",
          "семнадцать", "восемнадцать", "девятнадцать")
_TENS = ("", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят", "девяносто")
_HUNDREDS = ("", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот", "восемьсот", "девятьсот")
# (одна, две–четыре, пять+), род
_SCALES = ((("тысяча", "тысячи", "тысяч"), "f"), (("миллион", "миллиона", "миллионов"), "m"),
           (("миллиард", "миллиарда", "миллиардов"), "m"), (("триллион", "триллиона", "триллионов"), "m"))

# Порядковые: последнее слово числа (мужской род, именительный).
_ORD_UNITS = ("нулевой", "первый", "второй", "третий", "четвёртый", "пятый", "шестой", "седьмой", "восьмой", "девятый")
_ORD_TEENS = ("десятый", "одиннадцатый", "двенадцатый", "тринадцатый", "четырнадцатый", "пятнадцатый", "шестнадцатый",
              "семнадцатый", "восемнадцатый", "девятнадцатый")
_ORD_TENS = ("", "", "двадцатый", "тридцатый", "сороковой", "пятидесятый", "шестидесятый", "семидесятый",
             "восьмидесятый", "девяностый")
_ORD_HUNDREDS = ("", "сотый", "двухсотый", "трёхсотый", "четырёхсотый", "пятисотый", "шестисотый", "семисотый",
                 "восьмисотый", "девятисотый")
_ORD_SCALES = ("тысячный", "миллионный", "миллиардный", "триллионный")
_ORD_SCALE_PREFIX = {1: "", 2: "двух", 3: "трёх", 4: "четырёх", 5: "пяти", 6: "шести", 7: "семи", 8: "восьми", 9: "девяти",
                     10: "десяти", 20: "двадцати", 30: "тридцати", 40: "сорока", 50: "пятидесяти", 100: "сто"}

MAX = 10 ** 15 - 1


def plural(n: int, forms: tuple[str, str, str]) -> str:
    """Форма слова после числа: 1 процент, 2 процента, 5 процентов (11–14 — «процентов»)."""
    n = abs(int(n))
    if n % 100 in (11, 12, 13, 14):
        return forms[2]
    if n % 10 == 1:
        return forms[0]
    if n % 10 in (2, 3, 4):
        return forms[1]
    return forms[2]


def _triad(n: int, gender: str) -> list[str]:
    """0–999 словами (0 — пусто)."""
    out: list[str] = []
    if n >= 100:
        out.append(_HUNDREDS[n // 100])
    rest = n % 100
    if 10 <= rest < 20:
        out.append(_TEENS[rest - 10])
        return out
    if rest >= 20:
        out.append(_TENS[rest // 10])
    unit = rest % 10
    if unit:
        out.append((_UNITS_F if gender == "f" else _UNITS_M)[unit])
    return out


def number_words(n: int, gender: str = "m") -> str:
    """Целое словами: ``gender`` — род единиц (m — «один, два», f — «одна, две»)."""
    n = int(n)
    if abs(n) > MAX:
        raise ValueError(f"число {n} слишком большое для озвучки словами")
    if n == 0:
        return "ноль"
    if n < 0:
        return "минус " + number_words(-n, gender)
    words: list[str] = []
    triads = []
    while n:
        triads.append(n % 1000)
        n //= 1000
    for power in range(len(triads) - 1, 0, -1):
        part = triads[power]
        if not part:
            continue
        forms, scale_gender = _SCALES[power - 1]
        if power == 1 and part == 1:
            words.append("тысяча")  # «тысяча девятьсот», а не «одна тысяча девятьсот»
            continue
        words += _triad(part, scale_gender)
        words.append(plural(part, forms))
    words += _triad(triads[0], gender)
    return " ".join(w for w in words if w)


def _ordinal_last(n: int) -> list[str]:
    """Порядковое для 1–999 (последняя тройка): «девятьсот шестьдесят девятый»."""
    head: list[str] = []
    if n % 100 == 0:
        return [_ORD_HUNDREDS[n // 100]]
    if n >= 100:
        head.append(_HUNDREDS[n // 100])
    rest = n % 100
    if 10 <= rest < 20:
        return head + [_ORD_TEENS[rest - 10]]
    if rest % 10 == 0:
        return head + [_ORD_TENS[rest // 10]]
    if rest >= 20:
        head.append(_TENS[rest // 10])
    return head + [_ORD_UNITS[rest % 10]]


def _decline(word: str, case: str) -> str:
    """Порядковое мужского рода в падеж: nom «третий», gen «третьего», prep «третьем»."""
    if case == "nom":
        return word
    if word.endswith("третий"):
        return word[:-2] + ("ьего" if case == "gen" else "ьем")
    stem = word[:-2]
    return stem + ("ого" if case == "gen" else "ом")


def ordinal_words(n: int, case: str = "nom") -> str:
    """Порядковое мужского рода: ``case`` — nom (1969 год), gen (с 1969 года), prep (в 1969 году)."""
    n = int(n)
    if n <= 0 or n > MAX:
        raise ValueError("порядковое — от 1")
    low = n % 1000
    high = n - low
    if low:
        words = (number_words(high).split() if high else []) + _ordinal_last(low)
    else:  # круглое: «двухтысячный», «тысячный», «трёхмиллионный»
        power, k = 0, n
        while k % 1000 == 0:
            k //= 1000
            power += 1
        lead = k % 1000
        rest = k - lead
        # «двухтысячный», «стотысячный»; редкое составное («двадцатипятитысячный») — словами через пробел.
        prefix = _ORD_SCALE_PREFIX.get(lead) if lead in _ORD_SCALE_PREFIX else number_words(lead) + " "
        words = (number_words(rest * 1000 ** power).split() if rest else []) + [prefix + _ORD_SCALES[power - 1]]
    words[-1] = _decline(words[-1], case)
    return " ".join(words)


_FRACTION = {1: ("десятая", "десятых", "десятых"), 2: ("сотая", "сотых", "сотых"), 3: ("тысячная", "тысячных", "тысячных")}
_PERCENT = ("процент", "процента", "процентов")
_YEAR_CASE = {"год": "nom", "году": "prep", "года": "gen"}

_NUMBER_RE = re.compile(
    r"(?<![\w.,:])(?P<time>(?P<hh>[01]?\d|2[0-3]):(?P<mm>[0-5]\d))(?![\w:])"
    r"|(?<![\w.,:])(?P<num>\d{1,3}(?:[ \u00a0]\d{3})+|\d+)(?:[.,](?P<frac>\d{1,3}))?(?![\w])(?P<pct>\s?%)?"
    r"(?P<year>\s+(?:год|году|года)\b)?",
)


def decimal_words(whole: int, frac: str) -> str:
    """«7,5» → «семь целых пять десятых»; «1,25» → «одна целая двадцать пять сотых»."""
    digits = len(frac)
    value = int(frac)
    head = number_words(whole, "f") + " " + plural(whole, ("целая", "целых", "целых"))
    return f"{head} {number_words(value, 'f')} {plural(value, _FRACTION[digits])}"


def _replace(m: re.Match) -> str:
    if m.group("time"):
        hh, mm = int(m.group("hh")), int(m.group("mm"))
        tail = "ноль-ноль" if mm == 0 else (f"ноль {number_words(mm)}" if mm < 10 else number_words(mm))
        return f"{number_words(hh)} {tail}"
    raw = re.sub(r"[ \u00a0]", "", m.group("num"))
    whole = int(raw)
    frac = m.group("frac")
    pct = m.group("pct")
    year = m.group("year")
    if frac:
        text = decimal_words(whole, frac)
        return text + (" процента" if pct else "") + (year or "")
    if year and 1000 <= whole <= 2999 and not pct:
        word = year.strip()
        return ordinal_words(whole, _YEAR_CASE[word]) + " " + word
    text = number_words(whole)
    if pct:
        text += " " + plural(whole, _PERCENT)
    return text + (year or "")


def spell_numbers(text: str) -> str:
    """Все числа текста — словами (для голоса). Буквы, знаки и пробелы вокруг — как были."""
    return _NUMBER_RE.sub(_replace, str(text or ""))


def has_digits(text: str) -> bool:
    return bool(re.search(r"\d", str(text or "")))


__all__ = ["decimal_words", "has_digits", "number_words", "ordinal_words", "plural", "spell_numbers"]
