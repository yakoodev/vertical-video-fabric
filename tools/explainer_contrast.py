"""Пары кадров «плохо / хорошо» для проверяющего объяснялок: docs/explainers/contrast/ (app/explainer_qc.py).

Кадры наши, нарисованы кодом (Pillow): маскот-кружок в цветах пилота, субтитры Montserrat, зоны интерфейса
площадок из app/safe_zones.py. Числа в описаниях пар — те же, что меряют lint_clip / check_render.

    python tools/explainer_contrast.py            # перерисовать кадры и pairs.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

OUT = ROOT / "docs" / "explainers" / "contrast"
W, H = 540, 960  # половина 1080×1920: все доли кадра те же
BG = (42, 27, 71)  # #2A1B47 — фон пилота «Ух»
ACCENT = (255, 212, 71)  # #FFD447
CHIP = (122, 111, 240)  # #7A6FF0
OUTLINE = (27, 16, 48)
FONT = ROOT / "vendor" / "fonts" / "Montserrat-Black.ttf"


def font(px: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT), px)


def canvas(color=BG) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), color)
    return img, ImageDraw.Draw(img)


def mascot(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, body=(86, 150, 230)) -> None:
    """Свой простой маскот: круглое тело, глаза, клюв, крылья (без чужих персонажей)."""
    d.ellipse((cx - r, cy - r, cx + r, cy + r * 1.1), fill=body, outline=OUTLINE, width=4)
    d.ellipse((cx - r * 0.75, cy + r * 0.05, cx + r * 0.75, cy + r * 1.0), fill=(200, 220, 250))
    for side in (-1, 1):
        ex = cx + side * r * 0.38
        d.ellipse((ex - r * 0.26, cy - r * 0.55, ex + r * 0.26, cy - r * 0.03), fill="white", outline=OUTLINE, width=3)
        d.ellipse((ex - r * 0.1, cy - r * 0.36, ex + r * 0.1, cy - r * 0.16), fill=OUTLINE)
        d.polygon([(cx + side * r * 0.9, cy - r * 0.1), (cx + side * r * 1.35, cy + r * 0.35),
                   (cx + side * r * 0.85, cy + r * 0.6)], fill=body, outline=OUTLINE)
    d.polygon([(cx - r * 0.12, cy - r * 0.05), (cx + r * 0.12, cy - r * 0.05), (cx, cy + r * 0.18)], fill=ACCENT,
              outline=OUTLINE)


def caption(d: ImageDraw.ImageDraw, text: str, y: float, px: int, fill=(255, 255, 255), emph: str = "",
            stroke: int = 0, margin: int = 50) -> None:
    """Субтитр по центру; не влезает в ширину кадра минус поля — переносится на следующую строку."""
    f = font(px)
    lines: list[list[str]] = [[]]
    for w in text.split():
        trial = " ".join(lines[-1] + [w])
        if lines[-1] and d.textlength(trial, font=f) > W - 2 * margin:
            lines.append([w])
        else:
            lines[-1].append(w)
    for row, words in enumerate(lines):
        widths = [d.textlength(w + " ", font=f) for w in words]
        x = (W - sum(widths) + d.textlength(" ", font=f)) / 2
        for w, ww in zip(words, widths):
            color = ACCENT if emph and w.strip(",.!?").lower() == emph.lower() else fill
            d.text((x, y + row * px * 1.15), w, font=f, fill=color, stroke_width=stroke, stroke_fill=OUTLINE)
            x += ww


def chip(d: ImageDraw.ImageDraw, text: str, cx: float, cy: float, px: int = 40) -> None:
    f = font(px)
    tw = d.textlength(text, font=f)
    d.rounded_rectangle((cx - tw / 2 - 18, cy - px * 0.75, cx + tw / 2 + 18, cy + px * 0.75), radius=px // 2, fill=CHIP)
    d.text((cx - tw / 2, cy - px * 0.62), text, font=f, fill="white")


def badge(d: ImageDraw.ImageDraw, text: str, cx: float, cy: float, px: int = 85) -> None:
    f = font(px)
    tw = d.textlength(text, font=f)
    d.text((cx - tw / 2, cy - px / 2), text, font=f, fill=ACCENT, stroke_width=5, stroke_fill=OUTLINE)


def tiktok_ui(img: Image.Image) -> None:
    """Интерфейс TikTok поверх кадра (доли кадра — app/safe_zones.PLATFORM_UI), полупрозрачный."""
    from app.safe_zones import PLATFORM_UI

    ui = PLATFORM_UI["tiktok"]
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    x0, y0, y1 = ui["right"]["x0"] * W, ui["right"]["y0"] * H, ui["right"]["y1"] * H
    d.rectangle((x0, y0, W, y1), fill=(255, 60, 90, 70), outline=(255, 60, 90, 200), width=2)
    for n in range(5):
        cy = y0 + 30 + n * (y1 - y0 - 60) / 4
        d.ellipse((x0 + 12, cy - 20, x0 + 52, cy + 20), fill=(255, 255, 255, 190))
    by = ui["bottom"]["y0"] * H
    d.rectangle((0, by, W, H), fill=(255, 60, 90, 60), outline=(255, 60, 90, 200), width=2)
    small = font(18)
    d.text((20, by + 18), "@channel · описание ролика…", font=small, fill=(255, 255, 255, 230))
    d.text((20, by + 48), "звук · оригинал", font=small, fill=(255, 255, 255, 200))
    d.rectangle((0, 0, W, ui["top"]["y1"] * H), fill=(255, 60, 90, 50))
    img.paste(Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB"))


def label(img: Image.Image, text: str, good: bool) -> None:
    d = ImageDraw.Draw(img)
    color = (63, 185, 80) if good else (248, 81, 73)
    d.rounded_rectangle((10, 10, 170, 50), radius=10, fill=color)
    d.text((22, 16), ("ХОРОШО" if good else "ПЛОХО"), font=font(24), fill="white")


def pair_text_size() -> tuple[Image.Image, Image.Image]:
    bad, d = canvas()
    mascot(d, W / 2, H * 0.45, 120)
    caption(d, "кофеин держится в теле часами", H * 0.83, 16, emph="кофеин")
    good, d = canvas()
    mascot(d, W / 2, H * 0.45, 120)
    caption(d, "КОФЕИН ДЕРЖИТСЯ", H * 0.74, 46, emph="кофеин", stroke=3)
    return bad, good


def pair_clutter() -> tuple[Image.Image, Image.Image]:
    bad, d = canvas()
    mascot(d, W / 2, H * 0.47, 120)
    for n, (x, y, t) in enumerate([(120, 170, "8 ч"), (410, 190, "07:00"), (130, 300, "−30%"), (420, 330, "2 л"),
                                   (270, 260, "23:00"), (110, 620, "5 мин"), (430, 640, "#3")]):
        chip(d, t, x, y, 30 + (n % 2) * 6)
    badge(d, "#1", 270, 120, 70)
    caption(d, "ЛОЖИСЬ В ОДНО ВРЕМЯ КАЖДЫЙ ДЕНЬ", H * 0.74, 30, emph="время", stroke=2)
    good, d = canvas()
    mascot(d, W / 2, H * 0.47, 120)
    badge(d, "#1", 270, 150)
    chip(d, "23:00", 270, 250, 38)
    caption(d, "В ОДНО ВРЕМЯ", H * 0.74, 46, emph="время", stroke=3)
    return bad, good


def pair_ui_zones() -> tuple[Image.Image, Image.Image]:
    bad, d = canvas()
    mascot(d, W * 0.66, H * 0.66, 120)
    caption(d, "ПОДПИШИСЬ НА СОВУ", H * 0.84, 44, emph="сову", stroke=3, margin=10)
    tiktok_ui(bad)
    good, d = canvas()
    mascot(d, W * 0.45, H * 0.40, 110)
    caption(d, "ПОДПИШИСЬ НА СОВУ", H * 0.64, 44, emph="сову", stroke=3, margin=80)
    tiktok_ui(good)
    return bad, good


def pair_contrast() -> tuple[Image.Image, Image.Image]:
    light = (236, 226, 196)
    bad, d = canvas(light)
    mascot(d, W / 2, H * 0.45, 120)
    caption(d, "СПИШЬ ВОСЕМЬ ЧАСОВ?", H * 0.74, 46, fill=(255, 236, 150), emph="восемь")
    good, d = canvas()
    mascot(d, W / 2, H * 0.45, 120)
    caption(d, "СПИШЬ ВОСЕМЬ ЧАСОВ?", H * 0.74, 46, emph="восемь", stroke=3)
    return bad, good


PAIRS = [
    {"id": "text_size", "title": "Субтитр мелкий / читается", "draw": pair_text_size,
     "bad_why": "строка 16 px из 540 (≈ 32 px на 1080): с телефона на ходу не прочесть, 5 слов в строке",
     "good_why": "≈ 92 px на 1080, капсом, ≤ 3 слова, ключевое слово цветом акцента, с обводкой",
     "measure": "высота букв субтитра ≥ 4 % высоты кадра; ≤ 3 слова на странице (lint_clip reading)"},
    {"id": "clutter", "title": "Перегружено / одна мысль на кадр", "draw": pair_clutter,
     "bad_why": "7 чипов и плашка разом: глазу не за что зацепиться, числа спорят с маскотом и субтитром",
     "good_why": "одна плашка #N, один чип с числом этого бита, маскот и короткий субтитр",
     "measure": "на кадре ≤ 1 чип и ≤ 1 плашка; новый элемент — только на ключевой фразе"},
    {"id": "ui_zones", "title": "Лицо и текст под интерфейсом / в безопасной зоне", "draw": pair_ui_zones,
     "bad_why": "голова маскота под колонкой кнопок справа, субтитр под подписью внизу — их закроет TikTok",
     "good_why": "маскот по центру выше колонки кнопок, субтитр над нижней подписью (y ≤ 0.80)",
     "measure": "лист check_render с зонами площадок, lint_clip ui_zones: текст и лица вне зон right / bottom / top"},
    {"id": "contrast", "title": "Текст сливается с фоном / контраст", "draw": pair_contrast,
     "bad_why": "светло-жёлтый текст без обводки на светлом фоне: контраст ≈ 1.1:1, не читается",
     "good_why": "белый с обводкой на фоне маскота, ключевое слово акцентом: контраст ≥ 4.5:1",
     "measure": "контраст текста к фону ≥ 4.5:1 (у обводки — к цвету обводки)"},
]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    index = []
    for pair in PAIRS:
        bad, good = pair["draw"]()
        label(bad, pair["title"], False)
        label(good, pair["title"], True)
        bad.save(OUT / f"{pair['id']}_bad.png", optimize=True)
        good.save(OUT / f"{pair['id']}_good.png", optimize=True)
        index.append({"id": pair["id"], "title": pair["title"], "bad": f"{pair['id']}_bad.png",
                      "good": f"{pair['id']}_good.png", "bad_why": pair["bad_why"], "good_why": pair["good_why"],
                      "measure": pair["measure"]})
    data = {"about": "Пары кадров «плохо / хорошо» для проверяющего объяснялок (docs/playbooks/gauntlet.md). Кадры "
                     "наши, нарисованы tools/explainer_contrast.py; 540×960 = половина 1080×1920, доли кадра те же.",
            "pairs": index}
    (OUT / "pairs.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(index)} пар: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
