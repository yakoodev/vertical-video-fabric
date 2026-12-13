from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

from app.settings import settings
from app.subtitles.contracts import SubtitleResult, SubtitleWord


# How long the active word may stay highlighted after it stops being audible.
MAX_SUBTITLE_HOLD_AFTER_WORD_SEC = 0.2
# Words further apart than this start a new subtitle page (text disappears in the gap).
MAX_SUBTITLE_GAP_INSIDE_PAGE_SEC = 0.75
# Поля по бокам кадра (совпадают с MarginL/MarginR стиля).
SUBTITLE_SIDE_MARGIN = 80
# Сколько символов влезает в строку — считаем от ширины кадра и кегля, потому
# что при крупном шрифте «24 символа» уезжают далеко за край кадра.
MIN_SUBTITLE_CHARS_PER_LINE = 12
MAX_SUBTITLE_CHARS_PER_LINE = 42
# Средняя ширина символа в долях кегля — померено по жирному DejaVu Sans,
# которым кадр и рендерится: капс заметно шире строчных.
CHAR_WIDTH_RATIO = 0.58
CHAR_WIDTH_RATIO_UPPERCASE = 0.66
# Сколько строк показываем разом. Две: фраза целиком не влезает в одну, а
# читать вперёд звука не даёт прозрачность — несказанные слова не видно.
MAX_SUBTITLE_LINES_PER_PAGE = 2
# Горизонтальный кадр (16:9): строка субтитров не шире этой доли ширины — строка во всю
# ширину 1920 (40+ символов) читается хуже двух коротких, как у субтитров YouTube.
LANDSCAPE_LINE_SHARE = 0.64
# Эмфаза слова (app/word_emphasis.py): кегль ключевого слова на всей странице (%, раскладка
# страницы не прыгает) и прыжок в его момент — в EMPH_POP раза больше и назад за EMPH_POP_MS.
EMPH_SCALE = {1: 125, 2: 145}
EMPH_POP = 1.2
EMPH_POP_MS = (80, 240)


def format_style(profile: dict, fmt: Any, width: int, height: int) -> tuple[dict, int]:
    """Стиль и боковое поле (px) субтитров под формат кадра (app/formats.py).

    9:16 (или формат не задан) — как всегда: стиль как есть, поля 80 px; стиль задан под
    кадр 1080×1920. Другие форматы:

    * кегль, обводка и тень — от короткой стороны кадра, как px моушн-слоёв: у всех форматов
      она 1080 — те же px, что в вертикали (PlayResY = высота кадра, кегль ASS — px кадра);
    * поля по бокам — от ширины: в 16:9 строка не шире ``LANDSCAPE_LINE_SHARE`` кадра, и не
      уже безопасной зоны площадки (app/safe_zones.py); переносы и караоке-страницы считаются
      по этой ширине (``_chars_per_line``);
    * отступ снизу (``margin_v``, px кадра) — не ниже нижней безопасной зоны формата.
    """
    from app.formats import DEFAULT_FORMAT, settings_format
    from app.safe_zones import safe_zone

    if fmt is None or settings_format(fmt) == DEFAULT_FORMAT:
        return profile, SUBTITLE_SIDE_MARGIN
    fmt = settings_format(fmt)
    w, h = max(1, int(width or 1080)), max(1, int(height or 1080))
    k = min(w, h) / 1080
    out = dict(profile)
    out["font_size"] = max(8, round(int(profile.get("font_size") or 64) * k))
    out["outline_width"] = round(_style_number(profile.get("outline_width"), 5, minimum=0, maximum=20) * k, 2)
    out["shadow"] = round(_style_number(profile.get("shadow"), 1, minimum=0, maximum=20) * k, 2)
    zone = safe_zone(fmt)
    side = max(round(SUBTITLE_SIDE_MARGIN * k), round(zone["left"] * w))
    if w > h:
        side = max(side, round(w * (1 - LANDSCAPE_LINE_SHARE) / 2))
    out["margin_v"] = max(round((1 - zone["captions_bottom"]) * h), int(profile.get("margin_v") or 160))
    return out, side


def write_ass_subtitles(
    result: SubtitleResult,
    profile: dict,
    output_path: Path | None = None,
    width: int = 1080,
    height: int = 1920,
    fmt: Any = None,
) -> Path:
    """ASS-караоке на кадр ``width``×``height``. ``fmt`` — формат вывода (app/formats.py): у
    1:1, 4:5, 16:9 стиль подстраивается под кадр (``format_style``); 9:16 и None — как всегда."""
    if not result.words:
        raise ValueError("word-level subtitle timestamps are required")
    settings.subtitle_dir.mkdir(parents=True, exist_ok=True)
    path = output_path or settings.subtitle_dir / f"{uuid4().hex}.ass"
    if not path.is_absolute():
        path = settings.subtitle_dir / path
    path.parent.mkdir(parents=True, exist_ok=True)
    profile, side = format_style(profile, fmt, width, height)
    secondary = list((result.response or {}).get("secondary_lines") or [])
    text = _ass_header(profile, width, height, side, secondary=bool(secondary))
    events = _dialogue_events(result.words, profile, max_duration=float(result.duration or 0), width=width, side=side)
    if secondary:
        # Перевод с оригиналом (app/translation.py): строки оригинала стилем Original.
        offset = float((result.usage or {}).get("subtitleTimingOffsetSec") or 0.0)
        events += _secondary_events(secondary, offset, float(result.duration or 0))
    text += "\n".join(events)
    text += "\n"
    path.write_text(text, encoding="utf-8")
    return path


def _libass_family(family: str) -> str:
    """Семейство из каталога шрифтов → имя, которое libass найдёт в fontsdir (app/font_catalog.ass_family:
    «Manrope» → «Manrope ExtraBold», не скачан — запасное семейство). Свой шрифт и Arial — как есть."""
    try:
        from app.font_catalog import ass_family

        return ass_family(family) or family
    except Exception:  # noqa: BLE001 - без каталога — имя как есть
        return family


def _ass_header(profile: dict, width: int, height: int, side: int = SUBTITLE_SIDE_MARGIN,
                secondary: bool = False) -> str:
    font_family = _style_value(_libass_family(profile.get("font_family") or "Arial"))
    font_size = int(profile.get("font_size") or 64)
    alignment = int(profile.get("alignment") or 2)
    margin_v = int(profile.get("margin_v") or 160)
    primary = ass_color(profile.get("primary_color") or "#FFFFFF")
    outline = ass_color(profile.get("outline_color") or "#111827")
    back = ass_color(profile.get("back_color") or "#000000")
    outline_width = _style_number(profile.get("outline_width"), 5, minimum=0, maximum=20)
    shadow = _style_number(profile.get("shadow"), 1, minimum=0, maximum=20)
    return (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {int(width or 1080)}\n"
        f"PlayResY: {int(height or 1920)}\n"
        "ScaledBorderAndShadow: yes\n"
        "WrapStyle: 0\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Karaoke,{font_family},{font_size},{primary},{primary},{outline},{back},"
        f"-1,0,0,0,100,100,0,0,1,{_ass_number(outline_width)},{_ass_number(shadow)},{alignment},"
        f"{side},{side},{margin_v},1\n"
        + (_original_style(font_family, font_size, outline, back, outline_width, shadow, alignment, side, margin_v)
           if secondary else "")
        + "\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )


def _dialogue_events(
    words: list[SubtitleWord], profile: dict, max_duration: float = 0.0, width: int = 1080,
    side: int = SUBTITLE_SIDE_MARGIN,
) -> list[str]:
    primary = ass_color(profile.get("primary_color") or "#FFFFFF")
    active = ass_color(profile.get("active_word_color") or "#FACC15")
    max_words_per_line = max(1, int(profile.get("max_words_per_line") or 5))
    uppercase = bool(profile.get("uppercase"))
    chars_per_line = _chars_per_line(profile, width, uppercase, side)
    normalized = _normalized_words(words, uppercase)
    if not normalized:
        return []
    events: list[str] = []
    for page_indices in _subtitle_page_indices(normalized, max_words_per_line, chars_per_line):
        page = [normalized[index] for index in page_indices]
        lines = _pack_lines(page, max_words_per_line, chars_per_line)
        for local_index, word_index in enumerate(page_indices):
            word = normalized[word_index]
            next_start = normalized[word_index + 1].start if word_index + 1 < len(normalized) else None
            event_end = word.end + MAX_SUBTITLE_HOLD_AFTER_WORD_SEC
            if next_start is not None:
                event_end = min(event_end, next_start)
            event_end = max(word.end, event_end)
            if max_duration > 0:
                event_end = min(event_end, max_duration)
            if event_end <= word.start:
                event_end = word.start + 0.2
                if max_duration > 0:
                    event_end = min(event_end, max_duration)
            if event_end <= word.start:
                continue
            text = _page_text(page, lines, local_index, primary, active)
            events.append(
                "Dialogue: 0,"
                f"{ass_timestamp(word.start)},{ass_timestamp(event_end)},"
                f"Karaoke,,0,0,0,,{text}"
            )
    return events


# Перевод с оригиналом (app/translation.py): строка оригинала мельче, над караоке.
ORIGINAL_SIZE_SHARE = 0.55
ORIGINAL_COLOR = "#E5E7EB"


def _original_style(font_family: str, font_size: int, outline: str, back: str, outline_width: float,
                    shadow: float, alignment: int, side: int, margin_v: int) -> str:
    """Стиль ``Original``: кегль ×0.55, светло-серый, дальше от края кадра на две строки караоке."""
    size = max(8, round(font_size * ORIGINAL_SIZE_SHARE))
    margin = margin_v + round(font_size * 1.15 * MAX_SUBTITLE_LINES_PER_PAGE + size * 0.4)
    color = ass_color(ORIGINAL_COLOR)
    return (
        f"Style: Original,{font_family},{size},{color},{color},{outline},{back},"
        f"0,0,0,0,100,100,0,0,1,{_ass_number(round(outline_width * 0.7, 2))},{_ass_number(shadow)},{alignment},"
        f"{side},{side},{margin},1\n"
    )


def _secondary_events(lines: list[dict], offset: float = 0.0, max_duration: float = 0.0) -> list[str]:
    """Строки оригинала целиком на время своей фразы (без караоке: это подсказка к переводу)."""
    events = []
    for line in lines:
        try:
            start, end = float(line["start"]) + offset, float(line["end"]) + offset
        except (KeyError, TypeError, ValueError):
            continue
        start = max(0.0, start)
        if max_duration > 0:
            end = min(end, max_duration)
        text = _ass_text(" ".join(str(line.get("text") or "").split()))
        if end - start < 0.05 or not text:
            continue
        events.append(f"Dialogue: 1,{ass_timestamp(start)},{ass_timestamp(end)},Original,,0,0,0,,{text}")
    return events


def _chars_per_line(profile: dict, width: int, uppercase: bool, side: int = SUBTITLE_SIDE_MARGIN) -> int:
    """Сколько символов помещается в строку на этом кадре с этим кеглем.

    Раньше предел был жёстким (24 символа) и при крупном шрифте строка просто
    уезжала за край кадра — конец фразы обрезался. Теперь считаем от реальной
    ширины: кадр минус поля (``side`` — у формата свои, ``format_style``), делённые на
    среднюю ширину символа.
    """

    font_size = max(8, int(profile.get("font_size") or 64))
    frame = max(1, int(width or 1080))
    usable = max(int(frame * 0.4), frame - 2 * side)
    per_char = font_size * (CHAR_WIDTH_RATIO_UPPERCASE if uppercase else CHAR_WIDTH_RATIO)
    fits = int(usable / per_char)
    return max(MIN_SUBTITLE_CHARS_PER_LINE, min(MAX_SUBTITLE_CHARS_PER_LINE, fits))


def _pack_lines(page: list[SubtitleWord], max_words_per_line: int, chars_per_line: int) -> list[list[int]]:
    """Split a page into a fixed set of lines once, so layout never reflows.

    The whole page text is shown for the entire page lifetime; only the
    highlighted word changes between events. Because the line breaks are
    decided here a single time, the text block keeps a constant height and
    never jumps vertically while the karaoke highlight moves.
    """

    lines: list[list[int]] = []
    current: list[int] = []
    used = 0
    for index, word in enumerate(page):
        word_len = _weighted_len(word)
        if current and (len(current) >= max_words_per_line or used + 1 + word_len > chars_per_line):
            lines.append(current)
            current, used = [], 0
        if current:
            used += 1
        used += word_len
        current.append(index)
    if current:
        lines.append(current)
    return lines


def _weighted_len(word: SubtitleWord) -> int:
    """Длина слова в «символах» для переноса: слово с эмфазой крупнее — и шире."""
    scale = EMPH_SCALE.get(int(getattr(word, "emph", 0) or 0), 100)
    return -(-len(word.word) * scale // 100)


def _emph_tags(word: SubtitleWord, active: bool, has_emph: bool) -> str:
    """Масштаб слова на странице с эмфазой: у ключевого — свой кегль на всю страницу и прыжок
    в событии его слова; у остальных — явный 100% (тег масштаба действует до конца строки)."""
    if not has_emph:
        return ""
    level = int(getattr(word, "emph", 0) or 0)
    scale = EMPH_SCALE.get(level, 100)
    tags = rf"\fscx{scale}\fscy{scale}"
    if level and active:
        peak = round(scale * EMPH_POP)
        a, b = EMPH_POP_MS
        tags += rf"\t(0,{a},\fscx{peak}\fscy{peak})\t({a},{b},\fscx{scale}\fscy{scale})"
    return tags


def _page_text(
    page: list[SubtitleWord],
    lines: list[list[int]],
    active_index: int,
    primary: str,
    active: str,
) -> str:
    """Render the whole line with a fixed layout so it never reflows.

    Words after the active one are kept in the text (to reserve their layout
    space) but made fully transparent, so they only appear once they are
    actually spoken. Already-spoken words stay visible in the primary colour and
    the current word is drawn in the active colour. This gives an in-sync
    word-by-word reveal without any vertical or horizontal jumping.
    """

    rendered_lines: list[str] = []
    has_emph = any(getattr(w, "emph", 0) for w in page)
    for line in lines:
        parts: list[str] = []
        for local_index in line:
            word = page[local_index]
            if local_index > active_index:
                color, alpha = primary, "FF"
            elif local_index == active_index:
                color, alpha = active, "00"
            else:
                # Ключевое слово (эмфаза) и после того, как сказано, — цветом активного.
                color, alpha = (active if getattr(word, "emph", 0) else primary), "00"
            tags = _emph_tags(word, local_index == active_index, has_emph)
            parts.append(r"{\c" + color + r"\alpha&H" + alpha + "&" + tags + "}" + _ass_text(word.word))
        rendered_lines.append(" ".join(parts))
    return r"\N".join(rendered_lines)


def ass_color(css_hex: str) -> str:
    value = str(css_hex or "").strip()
    if len(value) != 7 or not value.startswith("#"):
        value = "#FFFFFF"
    red = value[1:3]
    green = value[3:5]
    blue = value[5:7]
    return f"&H00{blue}{green}{red}&"


def ass_timestamp(seconds: float) -> str:
    centiseconds = max(0, int(round(float(seconds) * 100)))
    hours, rem = divmod(centiseconds, 360000)
    minutes, rem = divmod(rem, 6000)
    secs, centis = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def _normalized_words(words: list[SubtitleWord], uppercase: bool) -> list[SubtitleWord]:
    normalized: list[SubtitleWord] = []
    previous_end = 0.0
    for word in sorted(words, key=lambda item: (float(item.start), float(item.end))):
        text = _normalize_word(word.word, uppercase)
        if not text:
            continue
        start = max(0.0, float(word.start))
        end = max(start + 0.05, float(word.end))
        if start < previous_end:
            start = previous_end
            end = max(end, start + 0.05)
        normalized.append(SubtitleWord(word=text, start=start, end=end, emph=int(getattr(word, "emph", 0) or 0)))
        previous_end = end
    return normalized


def _subtitle_page_indices(words: list[SubtitleWord], page_size: int, chars_per_line: int) -> list[list[int]]:
    """Страницы по фразам (app/subtitles/phrasing.py): фраза — между паузами длиннее
    ``MAX_SUBTITLE_GAP_INSIDE_PAGE_SEC`` и концами предложений; внутри неё разрыв — по запятой или паузе,
    не после предлога/союза, страница не короче секунды. Текст страницы помещается в её строки целиком."""
    from app.subtitles.phrasing import split_phrase

    phrases: list[list[int]] = []
    current: list[int] = []
    for index, word in enumerate(words):
        if current:
            previous = words[current[-1]]
            if word.start - previous.end > MAX_SUBTITLE_GAP_INSIDE_PAGE_SEC or _ends_sentence(previous.word):
                phrases.append(current)
                current = []
        current.append(index)
    if current:
        phrases.append(current)
    pages: list[list[int]] = []
    for phrase in phrases:
        items = [words[i] for i in phrase]

        def fits(a: int, b: int, items: list[SubtitleWord] = items) -> bool:
            return len(_pack_lines(items[a:b], page_size, chars_per_line)) <= MAX_SUBTITLE_LINES_PER_PAGE

        groups = split_phrase([w.word for w in items], [w.start for w in items], [w.end for w in items],
                              page_size * MAX_SUBTITLE_LINES_PER_PAGE, fits, MAX_SUBTITLE_HOLD_AFTER_WORD_SEC)
        pages.extend([phrase[k] for k in group] for group in groups)
    return pages


def _ends_sentence(word: str) -> bool:
    return str(word).strip().endswith((".", "!", "?", "…"))


def _normalize_word(word: str, uppercase: bool) -> str:
    text = " ".join(str(word).split())
    return text.upper() if uppercase else text


def _ass_text(text: str) -> str:
    return str(text).replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


def _style_value(text: str) -> str:
    return str(text).replace(",", " ").replace("\n", " ").strip() or "Arial"


def _style_number(value, default: float, *, minimum: float, maximum: float) -> float:
    if value is None or str(value).strip() == "":
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def _ass_number(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".")
