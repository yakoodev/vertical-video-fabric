"""Слоты с лимитами и самопроверка кадра для шаблонов моушна и карточек стилей ролика.

Идея LumReels ``templates/GUIDANCE-SPEC.md`` и OpenMotion Motion.md «Replace» (числа и тексты свои): у шаблона —
таблица слотов («заголовок до 14 знаков, одно слово цветом»), у кадра — 5–8 вопросов «да/нет», которые агент задаёт
себе, глядя на view_frame. Лимиты — по ширине вёрстки шаблона в кадре 1080 px: длиннее — текст лезет в перенос,
кегль падает или строка уезжает за край.

* ``TEMPLATE_SLOTS`` — слоты шаблонов галереи по id (``param`` — параметр шаблона; ``role``/``path`` — где текст
  лежит у вставленного слоя, если шаблон помечает слои ролью, ``app/motion_template_tools.role_matches``);
* ``CATEGORY_CHECKS`` — самопроверка кадра по категории шаблона (+ ``COMMON_CHECKS`` для любого);
* ``check_params`` — проверка параметров при ``add_motion_template``;
* ``slot_findings`` — проверка ``slots`` линта (``lint_clip``): тексты слоёв клипа против слотов карточки стиля
  клипа (``render_settings.style``, слоты в ``app/style_cards.json``) и против слотов помеченных шаблонов.
"""

from __future__ import annotations

from typing import Any

# Слот: label — как называть в подсказке; max_chars — знаков на весь текст (без пробелов по краям);
# max_line_chars — знаков в строке (``\n`` — перенос); max_lines, max_words; accent_words — слов цветом (highlight).
# У слотов карточки стиля (``slot``: title — текст от 110 px, text — мельче, captions — субтитры) ``applies: plate`` —
# только текст на плашке (``props.bg``).
TEMPLATE_SLOTS: dict[str, list[dict]] = {
    "title-pop": [{"param": "text", "label": "титр", "max_chars": 18, "max_words": 3}],
    "keyword-big": [{"param": "text", "label": "ключевое слово", "max_chars": 12, "max_words": 1}],
    "punchline": [{"param": "text", "label": "панчлайн", "max_chars": 40}],
    "quote-card": [{"param": "text", "label": "цитата", "max_chars": 80},
                   {"param": "author", "label": "автор", "max_chars": 24}],
    "meme-caption": [{"param": "top", "label": "подпись сверху", "max_chars": 40},
                     {"param": "bottom", "label": "подпись снизу", "max_chars": 30}],
    "lower-third-bar": [{"param": "title", "label": "имя", "max_chars": 22},
                        {"param": "subtitle", "label": "подпись", "max_chars": 28}],
    "lower-third-box": [{"param": "title", "label": "имя", "max_chars": 22},
                        {"param": "subtitle", "label": "подпись", "max_chars": 28}],
    "lower-third-pill": [{"param": "title", "label": "имя", "max_chars": 22},
                         {"param": "subtitle", "label": "подпись", "max_chars": 28}],
    "lower-third-neon": [{"param": "title", "label": "имя", "max_chars": 22},
                         {"param": "subtitle", "label": "подпись", "max_chars": 28}],
    "news-ticker": [{"param": "label", "label": "плашка", "max_chars": 10, "role": "label", "path": "props.text"},
                    {"param": "text", "label": "бегущая строка", "max_chars": 90}],
    "counter": [{"param": "label", "label": "подпись числа", "max_chars": 18},
                {"param": "suffix", "label": "единица", "max_chars": 6}],
    "alert": [{"param": "text", "label": "заголовок", "max_chars": 12, "max_words": 2},
              {"param": "subtitle", "label": "подпись", "max_chars": 28}],
    "boom": [{"param": "text", "label": "надпись удара", "max_chars": 8, "max_words": 1}],
    "top-3": [{"param": "title", "label": "заголовок", "max_chars": 14},
              {"param": "item1", "label": "пункт 1", "max_chars": 22},
              {"param": "item2", "label": "пункт 2", "max_chars": 22},
              {"param": "item3", "label": "пункт 3", "max_chars": 22}],
    "flat-hook": [{"param": "word", "label": "хук-слово", "max_line_chars": 12, "max_lines": 2},
                  {"param": "sub", "label": "подпись", "max_chars": 32}],
    "flat-error": [{"param": "chip", "label": "чип", "max_chars": 14},
                   {"param": "title", "label": "заголовок", "max_chars": 24},
                   {"param": "sub", "label": "подзаголовок", "max_chars": 40}],
    "word-slam": [{"param": "words", "label": "слова через |", "max_chars": 60}],
    "word-push": [{"param": "from", "label": "было", "max_chars": 12}, {"param": "to", "label": "стало", "max_chars": 12}],
    "word-swap": [{"param": "lead", "label": "строка сверху", "max_chars": 14},
                  {"param": "words", "label": "слова через |", "max_chars": 60}],
    "spring-message": [{"param": "text", "label": "сообщение", "max_chars": 60},
                       {"param": "name", "label": "имя", "max_chars": 16}],
    "sticker-burst": [{"param": "text", "label": "слово", "max_chars": 10, "max_words": 1}],
    "app-crash": [{"param": "app", "label": "программа", "max_chars": 18},
                  {"param": "error", "label": "ошибка", "max_chars": 36},
                  {"param": "text", "label": "фраза на экране", "max_chars": 40}],
    "type-machine": [{"param": "text", "label": "фраза", "max_chars": 60}],
    "look-here": [{"param": "text", "label": "подпись", "max_chars": 12}],
    "subscribe": [{"param": "text", "label": "кнопка", "max_chars": 14}],
    "before-after": [{"param": "left", "label": "слева", "max_chars": 10},
                     {"param": "right", "label": "справа", "max_chars": 10}],
    "comment-card": [{"param": "name", "label": "ник", "max_chars": 20},
                     {"param": "text", "label": "комментарий", "max_chars": 90}],
}

COMMON_CHECKS = [
    "Текст успевает прочитаться за время показа (≈ 3 слова в секунду)?",
    "Лицо и главный объект кадра открыты?",
    "Ни одна надпись не уходит под кнопки и подпись площадки (lint_clip ui_zones)?",
    "Графика появляется на событии речи или кадра, а не в случайный момент?",
    "В кадре один главный акцент, а не три спорящих?",
]
CATEGORY_CHECKS: dict[str, list[str]] = {
    "Титры": ["Главное слово крупнее остального текста?", "Титр входит движением, а не только проявлением?"],
    "Плашки": ["Плашка не спорит с субтитрами по высоте?", "Имя и подпись влезли в одну строку каждая?"],
    "Инфографика": ["Число видно крупно и с единицей?", "Цифры — факты, без обещаний сумм и бонусов?"],
    "Призывы": ["Призыв один и в конце, а не поверх развязки?", "Кнопка не закрывает лицо?"],
    "Акценты": ["Акцент стоит на настоящем событии в кадре?", "Звук и тряска не повторяются чаще раза на сцену?"],
    "Списки": ["Пункты одной длины и читаются по порядку?", "Номер текущего пункта виден, пока о нём говорят?"],
    "Мемы": ["Подпись мема понятна без контекста ролика?", "Мем не длиннее реплики, к которой он относится?"],
    "Плоский UI": ["Одна тема (red/dark/light/brand) на весь ролик?", "Хук-слово читается на кадре 0?"],
    "Кинетика": ["Слово успевает прочитаться до следующего удара?", "Полный кадр закрыт только там, где под ним нет важного?"],
    "Эффекты": ["Эффект короче секунды или на одном ударном слове?", "Лицо видно сквозь эффект?"],
}


def template_guidance(template: dict) -> dict:
    """Слоты и самопроверка шаблона (``template`` — запись ``list_templates``): только непустое."""
    tid = str(template.get("id") or "")
    out: dict = {}
    slots = TEMPLATE_SLOTS.get(tid)
    if slots:
        out["slots"] = [slot_line(s) for s in slots]
    checks = COMMON_CHECKS + CATEGORY_CHECKS.get(str(template.get("category") or ""), [])
    out["self_check"] = checks[:8]
    return out


def slot_line(slot: dict) -> str:
    """«заголовок: до 14 знаков, одно слово цветом» — слот одной строкой для агента."""
    parts = []
    if slot.get("max_chars"):
        parts.append(f"до {slot['max_chars']} знаков")
    if slot.get("max_line_chars"):
        parts.append(f"до {slot['max_line_chars']} знаков в строке")
    if slot.get("max_lines"):
        parts.append(f"строк до {slot['max_lines']}")
    if slot.get("max_words"):
        parts.append("одно слово" if slot["max_words"] == 1 else f"до {slot['max_words']} слов")
    if slot.get("accent_words") is not None:
        n = int(slot["accent_words"])
        parts.append("без слов цветом" if n == 0 else "одно слово цветом" if n == 1 else f"цветом до {n} слов")
    if slot.get("note"):
        parts.append(str(slot["note"]))
    name = slot.get("param") or slot.get("slot") or ""
    return f"{slot.get('label') or name}{f' ({name})' if name and name != slot.get('label') else ''}: " + ", ".join(parts)


def text_problems(text: str, slot: dict) -> list[str]:
    """Что в тексте нарушает лимиты слота (пусто — влез)."""
    value = str(text or "").replace("\\n", "\n").strip()
    if not value:
        return []
    out: list[str] = []
    lines = [s.strip() for s in value.split("\n")]
    flat = " ".join(lines)
    if slot.get("max_chars") and len(flat) > int(slot["max_chars"]):
        out.append(f"{len(flat)} знаков > {slot['max_chars']}")
    if slot.get("max_line_chars"):
        longest = max(lines, key=len)
        if len(longest) > int(slot["max_line_chars"]):
            out.append(f"строка «{longest[:20]}» {len(longest)} знаков > {slot['max_line_chars']}")
    if slot.get("max_lines") and len(lines) > int(slot["max_lines"]):
        out.append(f"{len(lines)} строк > {slot['max_lines']}")
    words = flat.split()
    if slot.get("max_words") and len(words) > int(slot["max_words"]):
        out.append(f"{len(words)} слов > {slot['max_words']}")
    return out


def check_params(template: dict, params: dict) -> list[str]:
    """Параметры ``add_motion_template`` против слотов шаблона (нет параметра — значение по умолчанию)."""
    defaults = {p.get("name"): p.get("default") for p in template.get("params") or []}
    out = []
    for slot in TEMPLATE_SLOTS.get(str(template.get("id") or ""), []):
        name = slot["param"]
        value = params.get(name, defaults.get(name))
        bad = text_problems(str(value or ""), slot)
        if bad:
            out.append(f"{slot.get('label') or name} ({name}): " + ", ".join(bad) + f" — лимит: {slot_line(slot)}")
    return out


# --------------------------------------------------------------------------- #
# Линт: проверка «slots»
# --------------------------------------------------------------------------- #

TITLE_SIZE = 110  # кегль текста, с которого он «заголовок» (как вход стиля, app/style_cards._entrance_kind)


def _layer_kind(layer: dict) -> tuple[str, str] | None:
    """(вид слота, текст) слоя: title / text / captions; не текстовый — None."""
    props = layer.get("props") if isinstance(layer.get("props"), dict) else {}
    kind = layer.get("type")
    if kind == "text":
        size = float(props.get("size") or 0)
        return ("title" if size >= TITLE_SIZE else "text", str(props.get("text") or ""))
    if kind == "ui":
        return ("title", str(props.get("title") or "")) if props.get("title") else None
    if kind == "captions":
        return ("captions", "")
    return None


def _read(layer: dict, path: str) -> Any:
    cur: Any = layer
    for part in path.split("."):
        cur = cur.get(part) if isinstance(cur, dict) else None
    return cur


def _accent_count(layer: dict) -> int:
    props = layer.get("props") if isinstance(layer.get("props"), dict) else {}
    hl = props.get("highlight") if isinstance(props.get("highlight"), dict) else {}
    words = hl.get("words") if isinstance(hl.get("words"), list) else []
    return len(words)


def style_slot_findings(layers: list[dict], card: dict) -> list[dict]:
    """Тексты клипа против слотов карточки стиля: заголовок, текст, субтитры (слов на странице)."""
    from app.quality_lint_base import _finding

    slots = {s["slot"]: s for s in (card.get("card") or {}).get("slots") or [] if isinstance(s, dict) and s.get("slot")}
    out: list[dict] = []
    for layer in layers:
        got = _layer_kind(layer)
        if not got or got[0] not in slots:
            continue
        kind, text = got
        slot = slots[kind]
        ref = layer.get("template") if isinstance(layer.get("template"), dict) else {}
        if ref.get("id") in TEMPLATE_SLOTS:
            continue  # у шаблона свои слоты по вёрстке — судит template_slot_findings
        props = layer.get("props") if isinstance(layer.get("props"), dict) else {}
        if slot.get("applies") == "plate" and not props.get("bg"):
            continue  # слот «плашка» — только текст на плашке
        lid = str(layer.get("id") or "")
        at = float(layer.get("start") or 0)
        if kind == "captions":
            props = layer.get("props") if isinstance(layer.get("props"), dict) else {}
            words = props.get("maxWords")
            if slot.get("max_words") and isinstance(words, (int, float)) and words > int(slot["max_words"]):
                out.append(_finding("slots", "warn", f"субтитры по {int(words)} слов на странице — стиль «{card['short']}» "
                                    f"держит до {slot['max_words']}",
                                    f"update_layer {lid}: props.maxWords = {slot['max_words']}", t=at, layer=lid,
                                    slot=kind, priority="P2"))
            continue
        bad = text_problems(text, slot)
        accents = _accent_count(layer)
        if slot.get("accent_words") is not None and accents > int(slot["accent_words"]):
            bad.append(f"слов цветом {accents} > {slot['accent_words']}")
        if bad:
            out.append(_finding("slots", "warn",
                                f"{slot.get('label') or kind} «{text[:24]}»: " + ", ".join(bad)
                                + f" — слот стиля «{card['short']}»",
                                f"сократи до лимита ({slot_line(slot)}) или раздели на два слоя", t=at, layer=lid,
                                slot=kind, priority="P1" if kind == "title" else "P2"))
    return out


def template_slot_findings(layers: list[dict]) -> list[dict]:
    """Слои помеченных шаблонов (``template: {id, uid}``) против слотов с ``role``/``path``."""
    from app.motion_template_tools import role_matches
    from app.quality_lint_base import _finding

    out: list[dict] = []
    for layer in layers:
        ref = layer.get("template") if isinstance(layer.get("template"), dict) else None
        if not ref:
            continue
        for slot in TEMPLATE_SLOTS.get(str(ref.get("id") or ""), []):
            if not slot.get("role") or not role_matches(ref.get("uid"), slot["role"]):
                continue
            text = _read(layer, slot.get("path") or "props.text")
            bad = text_problems(str(text or ""), slot)
            if bad:
                lid = str(layer.get("id") or "")
                out.append(_finding("slots", "warn",
                                    f"{ref['id']}: {slot['label']} «{str(text)[:24]}» — " + ", ".join(bad),
                                    f"set_template_controls(inst: {ref.get('inst')!r}, values: {{{slot['param']}: "
                                    f"короче}}) — лимит: {slot_line(slot)}", t=float(layer.get("start") or 0),
                                    layer=lid, slot=slot["param"], priority="P1"))
    return out


def slot_findings(store: Any, rs: dict, layers: list[dict]) -> list[dict]:
    """Проверка ``slots``: карточка стиля клипа (если поставлена) и помеченные шаблоны."""
    out = template_slot_findings(layers)
    style = rs.get("style") if isinstance(rs.get("style"), dict) else None
    if style and style.get("id"):
        from app.style_cards import get_style

        try:
            out += style_slot_findings(layers, get_style(str(style["id"])))
        except KeyError:
            pass
    return out
