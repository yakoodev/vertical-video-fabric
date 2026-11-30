"""ИИ-видео: таблица непрерывности, блокинг кадра, промпт видео по частям и якорь фильма
(docs/research/freevideo-pipeline.md §2, §3, §6–7). Всё бесплатно и без сети.

* **Таблица непрерывности** — на каждый план, кто в кадре и КАК он выглядит: одна и та же формулировка
  (карта личности + одежда) в каждом промпте кадра и видео. Смена состояния (облик по сюжету, ``clothing`` в
  state) действует С того плана, где объявлена, и заменяет запись таблицы дальше.
* **Блокинг словами** — лево/право считаются ОТ КАМЕРЫ (screen-left / screen-right); в той же сцене
  действует правило 180°: камера по ту же сторону линии действия, стороны персонажей не меняются (кроме
  плана с тегом ``cross_line``).
* **Проверка плана до оплаты** (``plan_check``) — переворот сторон без ``cross_line``, похожие персонажи в
  одинаковых цветах, пустая карта, смена состояния без действия, гигиена промптов (``app/aivideo_lint.py``).
* **Промпт видео по частям** (v2) — общее неизменное описание (кто, как выглядит, где, свет, кадр, стиль)
  отдельно; событие части — только своё; продолжение начинается с «Continuing from the previous moment.» —
  сцена не пересказывается заново (иначе модель переигрывает начало: сел → встал → снова сел).
* **Якорь фильма** — стартовый кадр первого плана этой сцены как референс продолжающих планов с фразой
  «keep the same person, clothing, location, framing and colour tone» (не при больших движениях камеры).
"""

from __future__ import annotations

import colorsys
import re
from pathlib import Path
from typing import Any

ANCHOR_PHRASE = "keep the same person, clothing, location, framing and colour tone"
CONTINUE_PHRASE = "Continuing from the previous moment."
# Утвердительная замена «No text, no letters…» (v2): модель видит, что ЕСТЬ, а не что запрещено.
CLEAN_SURFACES = ("Clean picture: every surface, wall, screen, package and piece of clothing is plain and unmarked, "
                  "the image itself carries only the scene.")
PHYSICS_V2 = ("Physically plausible: every character and object rests on the floor or on furniture or is held, each "
              "character and prop appears exactly once.")
BIG_MOVES = ("orbit", "dolly_zoom", "tilt_reveal")
SIZE_ORDER = ("extreme_wide", "wide", "full", "medium", "medium_close", "close", "extreme_close")
SIDE_WORDS = {"left": ("left", "слева", "лев"), "right": ("right", "справа", "прав"),
              "center": ("center", "centre", "middle", "центр", "посередин")}
_ADJ = r"(?:ый|ий|ой|ая|яя|ое|ее|ые|ие|ого|его|ому|ему|ую|юю|ым|им|ых|их|ей)"
# Регулярки цветов: английские — словом, русские — основа + окончание прилагательного («серый», не «сердце»).
COLOUR_WORDS = {
    "red": (r"red\b", "красн" + _ADJ, r"алы[йе]", "алая"), "orange": (r"orange\b", "оранжев" + _ADJ, "рыж" + _ADJ),
    "yellow": (r"yellow\b", "ж[её]лт" + _ADJ), "green": (r"green\b", r"mint\b", "зел[её]н" + _ADJ, "мятн" + _ADJ),
    "teal": (r"teal\b", r"turquoise\b", "бирюзов" + _ADJ), "blue": (r"blue\b", r"navy\b", "голуб" + _ADJ, "син" + _ADJ),
    "purple": (r"purple\b", r"violet\b", "фиолетов" + _ADJ, "сиренев" + _ADJ, "лилов" + _ADJ),
    "pink": (r"pink\b", "розов" + _ADJ), "brown": (r"brown\b", r"beige\b", "коричнев" + _ADJ, "бежев" + _ADJ),
    "black": (r"black\b", "ч[её]рн" + _ADJ), "white": (r"white\b", "бел" + _ADJ), "grey": (r"gr[ae]y\b", "сер" + _ADJ),
    "burgundy": (r"burgundy\b", "бордов" + _ADJ),
}
HEX_RE = re.compile(r"#[0-9a-fA-F]{6}\b")


# --------------------------------------------------------------------------- #
# Таблица непрерывности
# --------------------------------------------------------------------------- #


def appearance_text(c: dict) -> str:
    """Внешность персонажа — дословно одна и та же во всех кадрах и видео."""
    out = f"{c['name']} — {c.get('identity_card') or ''}".strip()
    if c.get("constraints"):
        out += f"; physical constraints (always): {c['constraints']}"
    return out


def character_line(entry: dict) -> str:
    """Строка таблицы для промпта: внешность + одежда (с того плана, где она объявлена)."""
    line = f"{entry['appearance']}"
    if entry.get("outfit"):
        line += f"; outfit: {entry['outfit']}"
    return line + " (identical wording in every shot)"


def continuity_table(store: Any, project_id: int, shots: list[dict]) -> list[dict[str, dict]]:
    """По плану: slug → {id, name, appearance, outfit, outfit_since, look}. Одежда переносится вперёд и меняется
    только там, где объявлена (облик плана или ``state.clothing``) — новая запись заменяет старую."""
    from app import aivideo as V

    current: dict[str, dict] = {}
    out: list[dict[str, dict]] = []
    cache: dict[str, dict | None] = {}
    for shot in shots:
        row: dict[str, dict] = {}
        states = {c.get("id"): c for c in (shot.get("state") or {}).get("characters") or []}
        for member in shot.get("cast") or []:
            slug = member.get("id") or ""
            if slug not in cache:
                cache[slug] = V.character_by_slug(store, project_id, slug)
            c = cache[slug]
            if not c:
                continue
            look = next((l for l in c["looks"] if l["slug"] == member.get("look")), None) if member.get("look") else None
            entry = dict(current.get(slug) or {"id": slug, "name": c["name"], "appearance": appearance_text(c),
                                               "outfit": "", "outfit_since": int(shot["idx"]), "look": ""})
            entry["appearance"] = appearance_text(c)
            clothing = str((states.get(slug) or {}).get("clothing") or "").strip()
            if look and look["slug"] != entry.get("look"):
                entry.update({"outfit": look["outfit_text"], "outfit_since": int(shot["idx"]), "look": look["slug"]})
            elif not look and entry.get("look"):
                entry.update({"outfit": "", "outfit_since": int(shot["idx"]), "look": ""})
            if clothing and clothing.casefold() != str(entry.get("outfit") or "").casefold():
                entry.update({"outfit": clothing, "outfit_since": int(shot["idx"])})
            current[slug] = entry
            row[slug] = dict(entry)
        out.append(row)
    return out


# --------------------------------------------------------------------------- #
# Блокинг словами: стороны от камеры, правило 180°
# --------------------------------------------------------------------------- #


def screen_side(position: Any) -> str | None:
    text = str(position or "").casefold()
    for side, words in SIDE_WORDS.items():
        if any(w in text for w in words):
            return side
    return None


def side_phrase(side: str) -> str:
    return {"left": "on the left side of the frame as seen from the camera (screen-left)",
            "right": "on the right side of the frame as seen from the camera (screen-right)",
            "center": "in the centre of the frame"}[side]


def _sides(state: dict) -> dict[str, str]:
    out = {}
    for c in (state or {}).get("characters") or []:
        side = screen_side(c.get("position"))
        if side:
            out[c["id"]] = side
    return out


def _same_scene(shot: dict, prev: dict | None) -> bool:
    return bool(prev and (shot.get("location") or "") and shot.get("location") == prev.get("location"))


def _crosses(shot: dict, prev: dict | None) -> bool:
    tags = list((shot.get("camera") or {}).get("tags") or []) + list(((prev or {}).get("camera") or {}).get("tags") or [])
    return "cross_line" in tags


def blocking_notes(names: dict[str, str], shots: list[dict], n: int, which: str = "start") -> list[str]:
    """Предложения для промпта: кто где ОТ КАМЕРЫ и правило 180° относительно прошлого плана сцены."""
    from app.aivideo_shots import end_state_of

    shot = shots[n]
    nxt = shots[n + 1] if n + 1 < len(shots) else None
    state = end_state_of(shot, nxt) if which == "end" else (shot.get("state") or {})
    out = []
    for cid, side in _sides(state).items():
        out.append(f"{names.get(cid, cid)} is {side_phrase(side)}.")
    prev = shots[n - 1] if n else None
    if _same_scene(shot, prev) and not _crosses(shot, prev):
        before = _sides(prev.get("end_state") or prev.get("state") or {})
        keep = [f"{names.get(cid, cid)} stays screen-{side}" for cid, side in before.items() if side != "center"]
        out.append("Keep the 180-degree rule: the camera stays on the same side of the action line as the previous "
                   "shot" + (f" — {', '.join(keep)}" if keep else "") + ".")
    return out


# --------------------------------------------------------------------------- #
# Проверка плана до оплаты
# --------------------------------------------------------------------------- #


def _hex_name(value: str) -> str:
    r, g, b = (int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    if v < 0.18:
        return "black"
    if s < 0.15:
        return "white" if v > 0.85 else "grey"
    deg = h * 360
    for limit, name in ((15, "red"), (40, "orange"), (65, "yellow"), (160, "green"), (195, "teal"), (255, "blue"),
                        (290, "purple"), (345, "pink"), (361, "red")):
        if deg < limit:
            return name
    return "red"


def colours(text: str) -> list[str]:
    """Цвета из текста по порядку появления: hex → ближайшее имя, слова (ru/en) → имя."""
    low = str(text or "").casefold()
    found: list[tuple[int, str]] = [(m.start(), _hex_name(m.group(0))) for m in HEX_RE.finditer(low)]
    for name, words in COLOUR_WORDS.items():
        for w in words:
            for m in re.finditer(r"(?<![\w#])" + w + r"(?!\w)", low):
                found.append((m.start(), name))
    out: list[str] = []
    for _pos, name in sorted(found):
        if name not in out:
            out.append(name)
    return out


def _similar(a: dict, b: dict) -> bool:
    """Похожие силуэты: один и тот же манекен блокинга (свой stand_in или по карте: человек, диск, зверь, шар)."""
    from app.aivideo_blocking_spec import stand_in

    return stand_in(a) == stand_in(b)


def plan_check(store: Any, project_id: int, shots: list[dict], options: dict | None = None,
               resolution: str = "720p") -> list[dict]:
    """Замечания до оплаты: ``[{idx, level warn|error|info, what, detail}]``. Ничего не блокирует само."""
    from app import aivideo as V
    from app.aivideo_lint import lint_shot

    options = options or {}
    chars = {c["slug"]: c for c in V.list_characters(store, project_id)}
    names = {slug: c["name"] for slug, c in chars.items()}
    table = continuity_table(store, project_id, shots)
    out: list[dict] = []
    for n, shot in enumerate(shots):
        idx = int(shot["idx"])
        prev = shots[n - 1] if n else None
        for member in shot.get("cast") or []:
            c = chars.get(member.get("id"))
            if c and not str(c.get("identity_card") or "").strip():
                out.append({"idx": idx, "level": "error", "what": "table",
                            "detail": f"у {c['name']} пустая карта личности — описывать внешность нечем"})
        # Похожие персонажи в одном кадре — разные цвета одежды.
        row = table[n]
        cast = [m.get("id") for m in shot.get("cast") or [] if m.get("id") in chars]
        for i, a in enumerate(cast):
            for b in cast[i + 1:]:
                if not _similar(chars[a], chars[b]):
                    continue
                ca = colours((row.get(a) or {}).get("outfit") or chars[a].get("identity_card") or "")
                cb = colours((row.get(b) or {}).get("outfit") or chars[b].get("identity_card") or "")
                if not ca or not cb:
                    out.append({"idx": idx, "level": "warn", "what": "colours",
                                "detail": f"{names[a]} и {names[b]} похожи силуэтом, а цвета одежды не заданы — дай "
                                          "каждому свой цвет (иначе модель их перепутает)"})
                elif ca[0] == cb[0] or set(ca) == set(cb):
                    out.append({"idx": idx, "level": "warn", "what": "colours",
                                "detail": f"{names[a]} и {names[b]} оба в «{ca[0]}» — разведи цвета одежды"})
        # Правило 180°: стороны персонажей от камеры в той же сцене.
        if _same_scene(shot, prev) and not _crosses(shot, prev):
            # Конец прошлого плана — СВОЙ (у продолжения end_state_of вернул бы старт этого же плана).
            before = _sides(prev.get("end_state") or prev.get("state") or {})
            now = _sides(shot.get("state") or {})
            for cid, side in now.items():
                old = before.get(cid)
                if old and side != old and "center" not in (side, old):
                    out.append({"idx": idx, "level": "warn", "what": "axis_180",
                                "detail": f"{names.get(cid, cid)}: в плане {prev['idx']} {old} от камеры, здесь {side} "
                                          "— камера перескочила ось (правило 180°); поменяй position или поставь тег "
                                          "cross_line, если так задумано"})
    from app.aivideo_shots import continuity_warnings

    for text in continuity_warnings(shots):
        m = re.match(r"план (\d+)", text)
        out.append({"idx": int(m.group(1)) if m else 0, "level": "warn", "what": "state", "detail": text})
    face_min = int(options.get("face_min_px") or 60)
    for shot in shots:
        for item in lint_shot(shot, chars, resolution, face_min):
            out.append({"idx": int(shot["idx"]), "level": item["level"], "what": item["code"],
                        "detail": f"{item['text']} → {item['fix']}"})
    return out


# --------------------------------------------------------------------------- #
# Якорь фильма
# --------------------------------------------------------------------------- #


def big_camera_move(shot: dict, anchor: dict | None) -> bool:
    """Большое движение камеры (облёт, Хичкок, раскрытие) или скачок крупности на 3+ ступени от якоря."""
    cam = shot.get("camera") or {}
    if (cam.get("move") or "static") in BIG_MOVES:
        return True
    if anchor is None:
        return False
    a, b = (str((anchor.get("camera") or {}).get("shot") or "medium"), str(cam.get("shot") or "medium"))
    if a in SIZE_ORDER and b in SIZE_ORDER and abs(SIZE_ORDER.index(a) - SIZE_ORDER.index(b)) >= 3:
        return True
    return False


def anchor_shot(shots: list[dict], n: int) -> dict | None:
    """Первый план этой же сцены (та же локация) раньше ``shots[n]`` — его старт и есть якорь."""
    here = shots[n].get("location") or ""
    if not here or n <= 0:
        return None
    first = None
    for k in range(n - 1, -1, -1):
        if (shots[k].get("location") or "") != here:
            break
        first = shots[k]
    return first


def film_anchor(store: Any, project_id: int, shots: list[dict], n: int, options: dict | None = None) -> Path | None:
    """Файл якоря для продолжающего плана ``shots[n]`` (None — нет якоря, выключено или большое движение)."""
    from app.aivideo_jobs import _is_chain
    from app.aivideo_prompts import _asset_path, start_frame_ref

    if options is not None and not options.get("film_anchor", True):
        return None
    shot = shots[n]
    if not _is_chain(shot, shots[n - 1] if n else None):
        return None
    anchor = anchor_shot(shots, n)
    if anchor is None or big_camera_move(shot, anchor):
        return None
    k = next(i for i, s in enumerate(shots) if int(s["id"]) == int(anchor["id"]))
    return _asset_path(store, start_frame_ref(store, project_id, shots, k)[0])


# --------------------------------------------------------------------------- #
# Промпт видео по частям (v2)
# --------------------------------------------------------------------------- #


def video_prompt_parts(store: Any, job: dict, shot: dict, mode: str = "start", anchor: bool = False) -> dict:
    """{shared — неизменное описание, part — только события этого плана, prompt — вместе}. ``anchor`` — модели
    отдан якорь фильма референсом (фраза про якорь)."""
    from app import aivideo as V
    from app.aivideo_jobs import _is_chain
    from app.aivideo_prompts import GENTLE_CAMERA, LOCATION_VIDEO_HINT, STYLE_BASE, location_text, shot_location, \
        speech_of

    project_id = int(job["project_id"])
    style = V.get_style(store, project_id)
    shots = V.list_shots(store, int(shot["script_id"]))
    n = next((i for i, s in enumerate(shots) if int(s["id"]) == int(shot["id"])), 0)
    shot = shots[n] if shots else shot
    prev = shots[n - 1] if n else None
    nxt = shots[n + 1] if n + 1 < len(shots) else None
    continuing = _is_chain(shot, prev)
    row = continuity_table(store, project_id, shots)[n] if shots else {}
    shared = [f"{STYLE_BASE.get(style['style_kind'], STYLE_BASE['anime'])} animation, vertical 9:16, one continuous "
              "take from a single camera."]
    if style.get("passport_text"):
        shared.append(f"Style: {style['passport_text']}.")
    loc = shot_location(store, project_id, shot)
    if loc:
        shared.append(f"{location_text(loc)} {LOCATION_VIDEO_HINT}")
    cam = shot.get("camera") or {}
    size = str(cam.get("shot") or "medium").replace("_", " ")
    shared.append(f"Framing: {size} shot; camera: {GENTLE_CAMERA.get(cam.get('move') or 'static', 'locked-off camera')}.")
    names: dict[str, str] = {}
    for member in shot.get("cast") or []:
        entry = row.get(member.get("id"))
        if not entry:
            continue
        names[entry["id"]] = entry["name"]
        shared.append(character_line(entry) + f"; exactly one {entry['name']} in frame.")
    count = len(names)
    if count:
        shared.append(f"Exactly {count} character{'s' if count != 1 else ''} in frame.")
    shared += blocking_notes(names, shots, n, "start")
    props = V.prop_counts(shot.get("state") or {}) or V.prop_counts(V.end_state_of(shot, nxt))
    if props:
        shared.append(f"Props: {props} — the count stays the same.")
    shared.append(PHYSICS_V2)
    shared.append(CLEAN_SURFACES)
    if anchor:
        shared.append(f"The anchor reference is the first frame of this scene: {ANCHOR_PHRASE}.")
    part: list[str] = []
    if continuing:
        part.append(CONTINUE_PHRASE)
    if mode == "first_last":
        part.append("Animate smoothly from the given first frame to the given last frame; the final frame matches the "
                    "given last frame exactly (same positions, poses, props).")
    else:
        part.append("Start exactly from the given first frame: same characters, faces, clothing, props, lighting and "
                    "background.")
    if not continuing:
        start = V.state_text(store, project_id, shot.get("state") or {})
        if start:
            part.append(f"Starting arrangement: {start}.")
    if shot.get("action"):
        part.append(f"In this part only: {shot['action']}.")
    for member in shot.get("cast") or []:
        if member.get("action") and member.get("id") in names:
            part.append(f"{names[member['id']]}: {member['action']}.")
    if shot.get("motion_prompt"):
        part.append(f"Motion: {shot['motion_prompt']}.")
    end = V.state_text(store, project_id, V.end_state_of(shot, nxt))
    if end and end != V.state_text(store, project_id, shot.get("state") or {}):
        part.append(f"By the end of this part: {end}.")
    talkers = [d for d in shot.get("dialogue") or [] if speech_of(store, project_id, d["who"])[1] == "voice"]
    if talkers:
        emotions = ", ".join(d["emotion"] for d in talkers if d.get("emotion"))
        part.append("The character talks" + (f" ({emotions})" if emotions else "") + ", natural mouth movement.")
    sound = shot.get("sound") or ""
    part.append((f"Sound: {sound}; " if sound else "Sound: natural ambient room tone and effects of the action; ")
                + "only ambience and effects.")
    note = str(((job.get("params") or {}).get("fix_note")) or "").strip()
    if note:
        part.append(f"Fix from the previous take: {note}.")
    shared_text, part_text = " ".join(shared), " ".join(part)
    prompt = f"Shared description (the same in every part): {shared_text} This part: {part_text}"
    return {"shared": shared_text, "part": part_text, "prompt": prompt[:3600], "continuing": continuing}
