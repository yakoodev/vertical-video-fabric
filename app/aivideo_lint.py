"""ИИ-видео: гигиена промптов плана (бесплатно, без сети; docs/research/freevideo-pipeline.md §4).

Проверяем то, что пишут сценарист (Gemini/агент) и владелец, — действие, движение, звук, image_prompt,
действия персонажей, карту личности, описание локации:

* утвердительные формулировки: «no / not / never / without», «не / нет / без / никогда» — модель видит
  слово и рисует его («no cat» → кот); пиши, что ЕСТЬ в кадре;
* надписи и бренды: логотипы, вывески, этикетки, марки — модель рисует кашу из букв; пиши «plain unmarked …»;
* лица главных героев не мельче ~60–80 px на выходе: общий план с ключевым лицом — «пластик».

Итог — список ``{field, level, code, text, fix}``; ``level`` — ``warn`` (поправить до оплаты) или ``info``.
Ничего не блокирует: показывается на раскадровке и в оценке этапа.
"""

from __future__ import annotations

import re
from typing import Any

NEG_EN = re.compile(r"\b(no|not|never|without|nothing|none|nobody|neither|nor|don'?t|doesn'?t|isn'?t|aren'?t|can'?t|"
                    r"won'?t)\b", re.IGNORECASE)
NEG_RU = re.compile(r"(?<![\w-])(не|нет|без|никогда|ничего|никого|ни)(?![\w-])", re.IGNORECASE)
BRANDS = ("coca-cola", "coca cola", "pepsi", "iphone", "ipad", "macbook", "samsung", "nike", "adidas",
          "mcdonald", "starbucks", "kfc", "burger king", "google", "youtube", "tiktok", "instagram", "facebook",
          "netflix", "disney", "marvel", "lego", "ikea", "tesla", "bmw", "mercedes", "toyota", "playstation", "xbox",
          "nintendo", "red bull", "nestle", "nutella", "kitkat", "oreo", "doritos", "gucci", "louis vuitton",
          "rolex", "sony", "nokia", "xiaomi", "huawei", "яндекс", "сбер", "кока-кол", "пепси", "макдональдс",
          "найк", "адидас", "айфон", "икеа", "старбакс", "нутелл", "эппл")
_BRAND_RE = re.compile("|".join(r"(?<![\w-])" + re.escape(b) for b in BRANDS), re.IGNORECASE)
MARKINGS = re.compile(r"(\b(?:logos?|labels?|sign(?:board|age)?s?|posters?|stickers?|brand(?:ed|s)?|lettering|"
                      r"inscriptions?|captions?|newspapers?|magazine cover|book cover|t-shirt print|printed text|"
                      r"text on)\b|"
                      r"логотип|этикетк|надпис|вывеск|плакат|постер|наклейк|бренд|принт|газет|обложк|буквы|текст на)",
                      re.IGNORECASE)
# Доля высоты кадра, которую занимает лицо, по крупности плана (9:16, человек в кадре).
FACE_FRACTION = {"extreme_wide": 0.02, "wide": 0.035, "full": 0.055, "medium": 0.1, "medium_close": 0.14,
                 "close": 0.22, "extreme_close": 0.4}
OUTPUT_HEIGHT = {"480p": 854, "720p": 1280, "768p": 1366, "1080p": 1920}
NO_FACE_STAND_INS = ("disc",)  # робот-диск — лица нет


def _negations(text: str) -> list[str]:
    found = [m.group(0) for m in NEG_EN.finditer(text)] + [m.group(0) for m in NEG_RU.finditer(text)]
    seen: list[str] = []
    for word in found:
        if word.lower() not in seen:
            seen.append(word.lower())
    return seen


def lint_text(text: str, field: str) -> list[dict]:
    """Одна строка промпта: отрицания, бренды, надписи."""
    text = str(text or "")
    if not text.strip():
        return []
    out: list[dict] = []
    neg = _negations(text)
    if neg:
        out.append({"field": field, "level": "warn", "code": "negation",
                    "text": f"{field}: отрицание «{', '.join(neg)}» — модель рисует названное слово",
                    "fix": "опиши утвердительно, что есть в кадре (вместо «без шапки» — «с открытой головой»)"})
    brands = sorted({m.group(0).lower() for m in _BRAND_RE.finditer(text)})
    if brands:
        out.append({"field": field, "level": "warn", "code": "brand",
                    "text": f"{field}: бренд «{', '.join(brands[:3])}» — модель рисует кашу из логотипа",
                    "fix": "замени на «plain unmarked …» (простая вещь без марки)"})
    marks = sorted({m.group(0).lower() for m in MARKINGS.finditer(text)})
    if marks:
        out.append({"field": field, "level": "warn", "code": "markings",
                    "text": f"{field}: надписи/знаки «{', '.join(marks[:3])}» — буквы выходят кашей",
                    "fix": "поверхности — «plain unmarked» (без букв и знаков), текст — нашими титрами"})
    return out


def face_px(shot_size: str, resolution: str = "720p") -> int:
    """Примерная высота лица в пикселях выходного кадра 9:16 при этой крупности."""
    frac = FACE_FRACTION.get(str(shot_size or "medium"), FACE_FRACTION["medium"])
    return int(round(OUTPUT_HEIGHT.get(str(resolution or "720p"), 1280) * frac))


def lint_shot(shot: dict, characters: dict[str, dict] | None = None, resolution: str = "720p",
              face_min_px: int = 60) -> list[dict]:
    """План: текстовые поля + крупность лиц. ``characters`` — slug → персонаж (для stand_in)."""
    out: list[dict] = []
    for field, label in (("action", "действие"), ("motion_prompt", "движение"), ("sound", "звук"),
                         ("image_prompt", "image_prompt")):
        out += lint_text(shot.get(field) or "", label)
    for member in shot.get("cast") or []:
        if member.get("action"):
            out += lint_text(member["action"], f"действие {member.get('id')}")
    from app.aivideo_blocking_spec import stand_in

    cast = [m for m in shot.get("cast") or []
            if stand_in((characters or {}).get(m.get("id")) or {"stand_in": "human"}) not in NO_FACE_STAND_INS]
    size = str((shot.get("camera") or {}).get("shot") or "medium")
    if cast:
        px = face_px(size, resolution)
        names = ", ".join((characters or {}).get(m["id"], {}).get("name") or m["id"] for m in cast)
        if px < face_min_px:
            out.append({"field": "camera", "level": "warn", "code": "tiny_face",
                        "text": f"крупность «{size}»: лицо {names} ≈ {px} px при {resolution} — меньше {face_min_px} px "
                                "выходит пластиком",
                        "fix": "крупнее (medium / medium_close) или главный герой ближе к камере"})
        elif px < max(80, face_min_px):
            out.append({"field": "camera", "level": "info", "code": "small_face",
                        "text": f"крупность «{size}»: лицо {names} ≈ {px} px при {resolution} — на грани (лучше ≥ 80 px)",
                        "fix": "если лицо важно — план крупнее"})
    return out


def lint_project_texts(characters: list[dict], locations: list[dict], passport: str = "") -> list[dict]:
    """Карты личности, описания локаций и стиль-паспорт — они дословно идут в каждый промпт."""
    out: list[dict] = []
    for c in characters:
        out += lint_text(c.get("identity_card") or "", f"карта {c.get('name') or c.get('slug')}")
    for loc in locations:
        out += lint_text(loc.get("description") or "", f"локация {loc.get('name') or loc.get('slug')}")
    out += lint_text(passport, "стиль-паспорт")
    return out


def summary(items: list[dict]) -> str:
    warn = [i for i in items if i.get("level") == "warn"]
    return "; ".join(i["text"] for i in warn[:4]) + (f" и ещё {len(warn) - 4}" if len(warn) > 4 else "")


def lint_script(store: Any, script: dict, resolution: str = "720p", face_min_px: int = 60) -> dict[int, list[dict]]:
    """shot_id → замечания по всем планам серии."""
    from app import aivideo as V

    chars = {c["slug"]: c for c in V.list_characters(store, int(script["project_id"]))}
    return {int(s["id"]): lint_shot(s, chars, resolution, face_min_px) for s in script.get("shots") or []}
