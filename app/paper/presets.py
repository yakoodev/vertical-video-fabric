"""Пресеты бумажного коллажа, их грабли «проблема → исправление с числами» и маршрутизатор «тема → пресет».

Пресет — набор умолчаний для ``make_paper_asset`` (бумага, краска, ОДИН акцент, кайма, тень, растр, лента, штамп)
и список граблей в формате поля ``pitfalls`` карточек оформления (app/style_cards.json): строка «что не так → как
исправить, с числом». Маршрутизатор подсказывает ассистенту пресет по словам темы ролика (рус/англ, по основам).
"""

from __future__ import annotations

import re

PRESETS: dict[str, dict] = {
    "vox": {
        "name": "Editorial-коллаж (Vox)", "paper": "cream", "ink": "#1d1b18", "accent": "#e8412c",
        "border": 4, "shadow": {"dx": 6, "dy": 8, "sigma": 9, "opacity": 0.34},
        "halftone": {"lpi": 45, "angle": 45}, "tape": {"color": "#dcc68e", "opacity": 0.62, "pattern": "plain"},
        "stamp": {"frame": "ring", "family": "Oswald"}, "headline_font": "PT Serif",
        "elements": ["cutout", "halftone", "tape", "newspaper", "torn", "stamp"],
        "pitfalls": [
            "кайма вырезки пропадает после сжатия площадки → border 4–6 px при ширине кадра 1080 (не 2)",
            "тень обнимает вырезку со всех сторон, как свечение → сдвиг 5–8 px вниз-вправо, размытие 8–10 px, "
            "непрозрачность 0.30–0.38",
            "растр рябит и «плывёт» после сжатия → шаг точки ≥ 6 px (lpi ≤ 50 при dpi 300), угол 45°",
            "два-три ярких цвета спорят → один акцент на ролик (по умолчанию #e8412c), остальное — бумага, чёрная "
            "краска и серый",
            "лента как пластырь → opacity 0.55–0.7, концы рваные, длина 1.4–2× ширины угла фото",
            "кремовая бумага на весь кадр выглядит заливкой → зерно 0.03 + волокна и 1–2 обрывка газеты по краю",
        ],
    },
    "archive": {
        "name": "Архив и старые фото", "paper": "kraft", "ink": "#2b1a0e", "accent": "#b0352a",
        "border": 5, "shadow": {"dx": 5, "dy": 7, "sigma": 8, "opacity": 0.38},
        "halftone": {"lpi": 40, "angle": 45}, "tape": {"color": "#efe3b8", "opacity": 0.55, "pattern": "plain"},
        "stamp": {"frame": "ring", "family": "PT Serif"}, "headline_font": "PT Serif",
        "elements": ["old_photo", "torn", "stamp", "tape", "newspaper"],
        "pitfalls": [
            "сепия съедает лица → emboss ≤ 0.6, fade 0.10–0.15, виньетка ≤ 0.5",
            "царапин так много, что фото — шум → 8–16 царапин на кадр 1080, тёмных не больше четверти",
            "штамп читается как логотип → неровная краска ink 0.75–0.9 и поворот 6–14°",
            "крафт под тёмным фото сливается → белое поле фото frame 18–28 px или кайма 5 px",
        ],
    },
    "tabloid": {
        "name": "Таблоид: газета и крупные буквы", "paper": "newsprint", "ink": "#151515", "accent": "#ffd400",
        "border": 5, "shadow": {"dx": 7, "dy": 9, "sigma": 8, "opacity": 0.36},
        "halftone": {"lpi": 30, "angle": 45}, "tape": {"color": "#f3f0e6", "opacity": 0.65, "pattern": "plain"},
        "stamp": {"frame": "box", "family": "Oswald"}, "headline_font": "PT Serif",
        "elements": ["newspaper", "cutout", "halftone", "torn"],
        "pitfalls": [
            "буквы-вырезки разной высоты не читаются → 3–6 букв на слово, кегль 140–220 px, наклон ±6°",
            "жёлтый акцент на газетной бумаге тусклый → плашка за ключевым словом (заливка 100 %, наклон 2–4°), текст на ней чёрный",
            "псевдотекст похож на настоящий и отвлекает → серые плашки 50–60 % непрозрачности, без букв",
            "крупный растр смотрится браком → lpi 28–35 только на одном фото кадра",
        ],
    },
    "kraft": {
        "name": "Крафт и ручная работа", "paper": "kraft", "ink": "#2a211a", "accent": "#2f7d4a",
        "border": 4, "shadow": {"dx": 5, "dy": 7, "sigma": 9, "opacity": 0.32},
        "halftone": {"lpi": 40, "angle": 30}, "tape": {"color": "#f1ead2", "opacity": 0.7, "pattern": "plain"},
        "stamp": {"frame": "ring", "family": "Oswald"}, "headline_font": "Oswald",
        "elements": ["cutout", "tape", "stamp", "torn"],
        "pitfalls": [
            "тень на крафте не видна → непрозрачность 0.32–0.40, цвет тени тёмно-коричневый #22180c",
            "зелёный акцент на крафте грязнеет → только на кремовых вырезках с каймой 4–5 px, не прямо на крафте",
            "волокна крафта мельтешат под текстом → под текст — кремовая вырезка с каймой 4 px",
        ],
    },
    "scrapbook": {
        "name": "Скрапбук: личная история", "paper": "cream", "ink": "#262321", "accent": "#e2557f",
        "border": 6, "shadow": {"dx": 5, "dy": 8, "sigma": 10, "opacity": 0.3},
        "halftone": {"lpi": 45, "angle": 45}, "tape": {"color": "#f4c9d4", "opacity": 0.62, "pattern": "stripes"},
        "stamp": {"frame": "ring", "family": "Caveat"}, "headline_font": "Caveat",
        "elements": ["torn", "tape", "cutout", "old_photo"],
        "pitfalls": [
            "узорная лента везде — пестрит → узор максимум у 1–2 лент в кадре, остальные plain",
            "рукописный шрифт мелко не читается → Caveat от 90 px на ширине 1080",
            "фото рвутся одинаково → разный seed на каждый обрывок, рвать 1–2 стороны (sides «tb», «r»)",
        ],
    },
    "bureau": {
        "name": "Документы и бюрократия", "paper": "newsprint", "ink": "#1f2430", "accent": "#2a4bd7",
        "border": 4, "shadow": {"dx": 5, "dy": 6, "sigma": 7, "opacity": 0.3},
        "halftone": {"lpi": 50, "angle": 45}, "tape": {"color": "#e9e6dc", "opacity": 0.6, "pattern": "plain"},
        "stamp": {"frame": "box", "family": "PT Serif"}, "headline_font": "PT Serif",
        "elements": ["newspaper", "stamp", "cutout", "tape"],
        "pitfalls": [
            "синий штамп спорит с синими ссылками интерфейса → штамп один на сцену, поворот 8–15°",
            "колонки псевдотекста выглядят как настоящий документ с ошибками → без настоящих слов, серые плашки 35–40 % непрозрачности",
            "мелкий растр в документах рябит → lpi 50 максимум, шаг точки ≥ 6 px",
        ],
    },
}

#: Тема → пресет: основы слов (рус/англ), по которым узнаётся тема. Порядок — приоритет при равенстве.
ROUTES: list[tuple[str, tuple[str, ...]]] = [
    ("archive", ("истори", "архив", "войн", "ссср", "совет", "ретро", "прошл", "век", "древн", "царь", "импери",
                 "history", "archive", "war", "retro", "vintage", "century", "ancient", "soviet")),
    ("tabloid", ("сканд", "сенсац", "слух", "звезд", "шоу", "скандал", "криминал", "преступ", "таблоид", "хайп",
                 "gossip", "scandal", "celebrity", "crime", "tabloid", "rumor", "rumour")),
    ("bureau", ("закон", "налог", "документ", "бюрократ", "суд", "штраф", "паспорт", "виза", "договор", "госуслуг",
                "law", "tax", "court", "visa", "contract", "permit", "legal")),
    ("kraft", ("еда", "рецепт", "эколог", "природ", "ремесл", "ручн", "своими руками", "огород", "кофе", "переработ",
               "food", "recipe", "eco", "craft", "diy", "garden", "coffee", "recycl")),
    ("scrapbook", ("путешеств", "личн", "дневник", "семь", "отпуск", "воспомин", "детств", "любов", "свадьб",
                   "travel", "diary", "family", "memory", "childhood", "wedding", "vlog")),
    ("vox", ("почему", "как работает", "объясн", "эконом", "политик", "наук", "деньг", "рынок", "город", "технолог",
             "explain", "why", "how", "economy", "politic", "science", "money", "market", "city", "tech")),
]
DEFAULT_PRESET = "vox"


def get_preset(preset_id: str | None) -> dict:
    key = str(preset_id or DEFAULT_PRESET).strip().lower()
    if key not in PRESETS:
        raise KeyError(f"пресета бумаги «{preset_id}» нет; есть: {', '.join(PRESETS)}")
    return {"id": key, **PRESETS[key]}


def suggest(topic: str | None) -> dict:
    """Пресет по теме: ``{preset, name, matched, why, alternatives}``. Ничего не узнали — Vox (объясняющий)."""
    text = " " + re.sub(r"\s+", " ", str(topic or "").lower().replace("ё", "е")) + " "
    scored = []
    for rank, (pid, stems) in enumerate(ROUTES):
        hits = [s for s in stems if s in text]
        if hits:
            scored.append((-len(hits), rank, pid, hits))
    scored.sort()
    if not scored:
        return {"preset": DEFAULT_PRESET, "name": PRESETS[DEFAULT_PRESET]["name"], "matched": [],
                "why": "тема не узнана — объясняющий коллаж по умолчанию", "alternatives": []}
    _n, _r, pid, hits = scored[0]
    return {"preset": pid, "name": PRESETS[pid]["name"], "matched": hits,
            "why": "слова темы: " + ", ".join(hits),
            "alternatives": [s[2] for s in scored[1:3]]}


def routes_table() -> list[dict]:
    return [{"preset": pid, "name": PRESETS[pid]["name"], "keywords": list(stems)} for pid, stems in ROUTES]
