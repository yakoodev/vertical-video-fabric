"""Каталог визуальных стилей вертикальных роликов: карточка стиля — как ролик выглядит и звучит (не сюжет).

Идея структуры — из разбора lemo-opuscar (docs/research/repos-2026-11-30.md, пункт 2): у стиля карточка с описанием,
кадром-образцом, демо и готовым промптом, общие правила режиссуры и техники — одним файлом на всех. Их тексты под
CC BY-NC — здесь всё своё, по правилам владельца (``app/owner_rules.py``) и замерам движения (``app/motion_rules.py``).

Что где:

* встроенные стили — ``app/styles_catalog/catalog.json`` (в репозитории, обновляются вместе с сервисом); общие правила —
  ``DIRECTOR.md`` (история, ритм, камера, самопроверка, «сначала один кадр, потом весь клип») и ``TECHNIQUE.md`` (рендер,
  голос, музыка, сведение); кадр-образец — путь в репозитории (``docs/3d/img``, ``assets`` — они есть и в образе);
* карточки оформления ``app/style_cards.json`` (news, marker, riso…, их ставит ``apply_style``) входят в каталог
  категорией «оформление» с пометкой ``apply`` — одна галерея;
* свои стили владельца — ``DATA_DIR/styles/<id>.json`` (+ кадр ``DATA_DIR/styles/frames/<id>.<ext>``): обновление
  сервиса их не трогает; id своего стиля не совпадает со встроенным — «свою версию» встроенного делают копией;
* выбор стиля: у клипа и у проекта — настройки ``catalog_style:clip:<id>`` / ``catalog_style:project:<id>``; клипу без
  своего — стиль проекта. Выбранная карточка идёт ИИ-монтажёру в контекст (``block_for_plan``).

``seed_style_catalog`` при запуске проверяет встроенные карточки, заводит папку своих стилей и пишет версию каталога в
настройку ``style_catalog_version`` — как стартовый пак (``app/default_pack.py``): своё не трогается.
"""

from __future__ import annotations

import json
import logging
import re
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.settings import settings

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
BUILTIN_DIR = Path(__file__).with_name("styles_catalog")
CATALOG_PATH = BUILTIN_DIR / "catalog.json"
DIRECTOR_PATH = BUILTIN_DIR / "DIRECTOR.md"
TECHNIQUE_PATH = BUILTIN_DIR / "TECHNIQUE.md"
VERSION_KEY = "style_catalog_version"
CLIP_KEY = "catalog_style:clip:{id}"
PROJECT_KEY = "catalog_style:project:{id}"
DESIGN_CATEGORY = "оформление"
FIRST_FRAME_RULE = "Сначала один кадр на утверждение, после «ок» — весь клип."

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,47}$")
FRAME_EXTS = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
# Демо встроенного стиля — файл в репозитории (docs/, assets/): ролик или анимированная картинка.
DEMO_EXTS = {".mp4": "video/mp4", ".webm": "video/webm", ".png": "image/png", ".gif": "image/gif"}
# Необязательные разделы карточки: чем стиль НЕ является, камера можно/нельзя, грабли «проблема → исправление».
EXTRA_LISTS = ("not", "pitfalls")
MAX_FRAME_BYTES = 6 * 1024 * 1024
LIMITS = {"name": 80, "category": 40, "summary": 300, "look": 1500, "sound": 1000, "prompt": 2500, "demo": 500}
LIST_LIMIT, ITEM_LIMIT = 8, 240
TEXT_FIELDS = ("name", "category", "summary", "look", "sound", "prompt", "demo")


class StyleError(ValueError):
    """Плохие данные своего стиля (400)."""


# --------------------------------------------------------------------------- #
# Встроенные стили и общие правила
# --------------------------------------------------------------------------- #


@lru_cache(maxsize=1)
def _catalog() -> dict:
    return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def director_rules() -> str:
    return DIRECTOR_PATH.read_text(encoding="utf-8").strip()


@lru_cache(maxsize=1)
def technique_rules() -> str:
    return TECHNIQUE_PATH.read_text(encoding="utf-8").strip()


def catalog_version() -> int:
    return int(_catalog().get("version") or 1)


def categories() -> list[str]:
    known = list(_catalog().get("categories") or [])
    for card in all_styles():
        if card["category"] not in known:
            known.append(card["category"])
    return known


def _design_cards() -> list[dict]:
    """Карточки оформления (app/style_cards.json) в виде карточек каталога: их можно применить одним вызовом."""
    from app.style_cards import styles

    out = []
    for card in styles():
        body = card["card"]
        materials = body.get("materials") or {}
        look = " ".join(x for x in (body.get("motion"), body.get("camera"),
                                     f"Фактура: {materials.get('texture')}." if materials.get("texture") else "") if x)
        out.append({
            "id": card["id"], "version": int(card["version"]), "name": card["name"], "category": DESIGN_CATEGORY,
            "summary": body["essence"], "look": look, "sound": (body.get("sound") or {}).get("note") or "",
            "do": [f"{m['id']} — {m['fits']}" for m in body.get("native") or []][:6],
            "dont": [*(body.get("not") or []), *(body.get("pitfalls") or [])][:8],
            "frame": None, "palette": list(materials.get("palette") or [])[:6], "demo": None,
            "prompt": (f"Оформи клип стилем «{card['short']}»: apply_style(style=\"{card['id']}\"), потом проверь кадр "
                       f"(view_frame) и держись карточки list_styles(id=\"{card['id']}\"). {FIRST_FRAME_RULE}"),
            "apply": card["id"], "builtin": True,
        })
    return out


def builtin_styles() -> list[dict]:
    own = [{**card, "builtin": True, "apply": card.get("apply")} for card in _catalog()["styles"]]
    return own + _design_cards()


def builtin_ids() -> set[str]:
    return {card["id"] for card in builtin_styles()}


# --------------------------------------------------------------------------- #
# Свои стили (папка данных)
# --------------------------------------------------------------------------- #


def user_dir() -> Path:
    return Path(settings.data_dir) / "styles"


def _frames_dir() -> Path:
    return user_dir() / "frames"


def _user_path(style_id: str) -> Path:
    return user_dir() / f"{style_id}.json"


def _read_user(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("style catalog: unreadable user style %s", path)
        return None
    if not isinstance(data, dict) or not ID_RE.match(str(data.get("id") or "")):
        return None
    return {**data, "builtin": False}


def user_styles() -> list[dict]:
    folder = user_dir()
    if not folder.is_dir():
        return []
    out = [card for card in (_read_user(p) for p in sorted(folder.glob("*.json"))) if card]
    return sorted(out, key=lambda c: str(c.get("created_at") or ""))


def all_styles() -> list[dict]:
    builtin = builtin_styles()
    taken = {c["id"] for c in builtin}
    return builtin + [c for c in user_styles() if c["id"] not in taken]


def get_style(style_id: Any) -> dict:
    key = str(style_id or "").strip().lower()
    for card in all_styles():
        if card["id"] == key or card["name"].lower() == key:
            return card
    raise KeyError(f"стиля «{style_id}» нет в каталоге; есть: {', '.join(c['id'] for c in all_styles())}")


def _text(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit] if limit <= 300 else str(value or "").strip()[:limit]


def _items(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [line for line in value.splitlines()]
    if not isinstance(value, list):
        return []
    out = [" ".join(str(v or "").split())[:ITEM_LIMIT] for v in value]
    return [v.lstrip("-•· ").strip() for v in out if v.strip("-•· ")][:LIST_LIMIT]


def _palette(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(c) for c in value if isinstance(c, str) and re.match(r"^#[0-9a-fA-F]{6}$", c)][:6]


def _clean(data: dict, base: dict | None = None) -> dict:
    out = dict(base or {})
    for key in TEXT_FIELDS:
        if key in data:
            out[key] = _text(data[key], LIMITS[key])
    for key in ("do", "dont", *EXTRA_LISTS):
        if key in data:
            out[key] = _items(data[key])
    if isinstance(data.get("camera"), dict):
        out["camera"] = {k: _items(data["camera"].get(k)) for k in ("allowed", "forbidden")}
    if "palette" in data:
        out["palette"] = _palette(data["palette"])
    if "apply" in data:
        apply = str(data["apply"] or "").strip() or None
        if apply is not None:
            from app.style_cards import get_style as design_card

            try:
                apply = design_card(apply)["id"]
            except KeyError as exc:
                raise StyleError(f"apply — id карточки оформления (news, marker, riso, onebit, blueprint): {exc}") from exc
        out["apply"] = apply
    if not out.get("name"):
        raise StyleError("нужно название стиля")
    if not out.get("category"):
        raise StyleError("нужна категория стиля")
    out.setdefault("summary", "")
    for key in ("look", "sound", "prompt", "demo"):
        out.setdefault(key, "")
    for key in ("do", "dont"):
        out.setdefault(key, [])
    return out


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _write(card: dict) -> None:
    folder = user_dir()
    folder.mkdir(parents=True, exist_ok=True)
    stored = {k: v for k, v in card.items() if k != "builtin"}
    tmp = folder / f".{card['id']}.json.tmp"
    tmp.write_text(json.dumps(stored, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(_user_path(card["id"]))


def create_user_style(data: dict) -> dict:
    """Свой стиль. ``based_on`` — id встроенного или своего: недостающие поля берутся из него (копия «под себя»)."""
    data = dict(data or {})
    base: dict = {}
    if data.get("based_on"):
        source = get_style(data["based_on"])
        base = {k: source.get(k) for k in (*TEXT_FIELDS, "do", "dont", *EXTRA_LISTS, "camera", "palette", "apply")
                if source.get(k) is not None}
        base["demo"] = "" if _repo_demo(source) else base.get("demo") or ""  # демо встроенного — не ссылка, не копируем
        if "name" not in data:
            base["name"] = f"{source['name']} (своя версия)"[:LIMITS["name"]]
    style_id = str(data.get("id") or "").strip().lower()
    if style_id:
        if not ID_RE.match(style_id):
            raise StyleError("id — латиница в нижнем регистре, цифры и дефис, 2–48 знаков")
    else:
        style_id = f"my-{secrets.token_hex(3)}"
    if style_id in builtin_ids():
        raise StyleError(f"«{style_id}» — встроенный стиль: свою версию заводи под другим id (based_on)")
    if _user_path(style_id).exists():
        raise StyleError(f"свой стиль «{style_id}» уже есть")
    card = _clean(data, base)
    now = _now()
    card.update({"id": style_id, "version": 1, "based_on": str(data.get("based_on") or "") or None,
                 "frame": None, "created_at": now, "updated_at": now})
    if base and not data.get("frame"):
        source = get_style(data["based_on"])
        if source.get("frame") and source.get("builtin"):
            card["frame"] = source["frame"]  # кадр встроенного — путь в репозитории, копировать незачем
    _write(card)
    return get_style(style_id)


def _user_card(style_id: Any) -> dict:
    key = str(style_id or "").strip().lower()
    if key in builtin_ids():
        raise StyleError(f"«{key}» — встроенный стиль, его не меняют: сделай свою копию (based_on)")
    path = _user_path(key) if ID_RE.match(key) else None
    card = _read_user(path) if path and path.exists() else None
    if not card:
        raise KeyError(f"своего стиля «{style_id}» нет")
    return card


def update_user_style(style_id: Any, data: dict) -> dict:
    card = _user_card(style_id)
    data = {k: v for k, v in dict(data or {}).items() if k not in ("id", "builtin", "created_at", "frame", "based_on")}
    fresh = _clean(data, card)
    fresh["version"] = int(card.get("version") or 1) + 1
    fresh["updated_at"] = _now()
    _write(fresh)
    return get_style(card["id"])


def delete_user_style(store: Any, style_id: Any) -> dict:
    card = _user_card(style_id)
    _user_path(card["id"]).unlink(missing_ok=True)
    for path in _frames_dir().glob(f"{card['id']}.*"):
        path.unlink(missing_ok=True)
    cleared = 0
    if store is not None:  # выбор этого стиля у клипов и проектов больше ни на что не указывает
        rows = store.db.query_all("SELECT key FROM app_settings WHERE key LIKE 'catalog_style:%' AND value_json = ?",
                                  (json.dumps(card["id"], ensure_ascii=False),))
        for row in rows:
            store.set_app_setting(row["key"], "")
            cleared += 1
    return {"deleted": True, "id": card["id"], "cleared": cleared}


def set_user_frame(style_id: Any, data: bytes, filename: str) -> dict:
    card = _user_card(style_id)
    ext = Path(str(filename or "")).suffix.lower()
    if ext not in FRAME_EXTS:
        raise StyleError("кадр — картинка JPG, PNG или WebP")
    if not data:
        raise StyleError("пустой файл")
    if len(data) > MAX_FRAME_BYTES:
        raise StyleError("кадр больше 6 МБ")
    folder = _frames_dir()
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob(f"{card['id']}.*"):
        old.unlink(missing_ok=True)
    (folder / f"{card['id']}{ext}").write_bytes(data)
    card["frame"] = f"user:{card['id']}{ext}"
    card["updated_at"] = _now()
    _write(card)
    return get_style(card["id"])


def frame_path(style_id: Any) -> Path | None:
    """Файл кадра-образца: свой — в папке стилей, встроенный — в репозитории (только docs/ и assets/)."""
    card = get_style(style_id)
    raw = str(card.get("frame") or "")
    if not raw:
        return None
    if raw.startswith("user:"):
        path = (_frames_dir() / raw[5:]).resolve()
        root = _frames_dir().resolve()
    else:
        path = (ROOT / raw).resolve()
        root = ROOT
        if not (raw.startswith("docs/") or raw.startswith("assets/")):
            return None
    if root not in path.parents or path.suffix.lower() not in FRAME_EXTS or not path.is_file():
        return None
    return path


def frame_media_type(path: Path) -> str:
    return FRAME_EXTS.get(path.suffix.lower(), "application/octet-stream")


def _repo_demo(card: dict) -> bool:
    raw = str(card.get("demo") or "")
    return bool(card.get("builtin")) and (raw.startswith("docs/") or raw.startswith("assets/"))


def demo_path(style_id: Any) -> Path | None:
    """Файл демо встроенного стиля в репозитории (docs/ и assets/: mp4, webm, png, gif) или None."""
    card = get_style(style_id)
    if not _repo_demo(card):
        return None
    path = (ROOT / str(card["demo"])).resolve()
    if ROOT not in path.parents or path.suffix.lower() not in DEMO_EXTS or not path.is_file():
        return None
    return path


def demo_media_type(path: Path) -> str:
    return DEMO_EXTS.get(path.suffix.lower(), "application/octet-stream")


# --------------------------------------------------------------------------- #
# Вид для API и агентов
# --------------------------------------------------------------------------- #


def _frame_url(card: dict) -> str | None:
    if not card.get("frame"):
        return None
    path = frame_path(card["id"])
    if path is None:
        return None
    return f"/media/style-catalog/{card['id']}/frame?v={int(path.stat().st_mtime)}"


def _demo_url(card: dict) -> str:
    if not _repo_demo(card):
        return card.get("demo") or ""
    path = demo_path(card["id"])
    return f"/media/style-catalog/{card['id']}/demo?v={int(path.stat().st_mtime)}" if path else ""


def _extras(card: dict) -> dict:
    out: dict = {k: list(card[k]) for k in EXTRA_LISTS if card.get(k)}
    if isinstance(card.get("camera"), dict):
        out["camera"] = {k: list(card["camera"].get(k) or []) for k in ("allowed", "forbidden")}
    return out


def view(card: dict) -> dict:
    return {
        "id": card["id"], "version": int(card.get("version") or 1), "name": card["name"],
        "category": card["category"], "summary": card.get("summary") or "", "look": card.get("look") or "",
        "sound": card.get("sound") or "", "do": list(card.get("do") or []), "dont": list(card.get("dont") or []),
        "frame_url": _frame_url(card), "palette": list(card.get("palette") or []), "demo": _demo_url(card),
        "prompt": card.get("prompt") or "", "apply": card.get("apply"), "builtin": bool(card.get("builtin")),
        "based_on": card.get("based_on"), "updated_at": card.get("updated_at"), **_extras(card),
    }


def catalog_view() -> dict:
    return {"version": catalog_version(), "categories": categories(), "styles": [view(c) for c in all_styles()],
            "director": director_rules(), "technique": technique_rules(), "first_frame_rule": FIRST_FRAME_RULE}


def brief(card: dict) -> dict:
    out = {"id": card["id"], "name": card["name"], "category": card["category"], "summary": card.get("summary") or ""}
    if card.get("apply"):
        out["apply"] = card["apply"]
    if not card.get("builtin"):
        out["own"] = True
    return out


def _slot_guidance(card: dict) -> dict:
    """Слоты текста и самопроверка кадра из карточки оформления (app/style_cards.json) стиля с пометкой apply."""
    if not card.get("apply"):
        return {}
    try:
        from app.style_cards import get_style as styled, guidance

        return guidance(styled(str(card["apply"])))
    except KeyError:
        return {}


def agent_card(card: dict, rules: bool = False) -> dict:
    """Карточка для агента: вид, звук, можно/нельзя, промпт; ``rules`` — с общими правилами режиссуры и техники."""
    out = {**brief(card), "look": card.get("look") or "", "sound": card.get("sound") or "",
           "do": card.get("do") or [], "dont": card.get("dont") or [], "prompt": card.get("prompt") or "",
           "workflow": FIRST_FRAME_RULE, **_extras(card)}
    if card.get("demo"):
        out["demo"] = _demo_url(card) or card["demo"]
    if card.get("apply"):
        out["apply_hint"] = f"apply_style(style=\"{card['apply']}\") ставит образ, субтитры, переход, фон и эффект"
        out.update(_slot_guidance(card))
    if rules:
        out["director"] = director_rules()
        out["technique"] = technique_rules()
    else:
        out["rules_hint"] = "общие правила режиссуры и техники — get_style(id, rules: true)"
    return out


# --------------------------------------------------------------------------- #
# Выбор стиля у клипа и проекта
# --------------------------------------------------------------------------- #


def _setting(store: Any, key: str) -> str | None:
    try:
        value = store.get_app_setting_value(key)
    except Exception:  # noqa: BLE001 - нет настройки — нет стиля
        return None
    return str(value) if value else None


def _choice(store: Any, key: str, style_id: Any) -> str | None:
    sid = str(style_id or "").strip().lower() or None
    if sid:
        sid = get_style(sid)["id"]
    store.set_app_setting(key, sid or "")
    return sid


def clip_style(store: Any, clip_plan_id: int) -> str | None:
    return _setting(store, CLIP_KEY.format(id=int(clip_plan_id)))


def project_style(store: Any, project_id: int | None) -> str | None:
    return _setting(store, PROJECT_KEY.format(id=int(project_id))) if project_id else None


def set_clip_style(store: Any, clip_plan_id: int, style_id: Any) -> str | None:
    store.get_clip_plan(int(clip_plan_id), include_segments=False)  # нет клипа — KeyError
    return _choice(store, CLIP_KEY.format(id=int(clip_plan_id)), style_id)


def set_project_style(store: Any, project_id: int, style_id: Any) -> str | None:
    from app.projects_core import get_project

    get_project(store, int(project_id), include_sources=False)  # нет проекта — KeyError
    return _choice(store, PROJECT_KEY.format(id=int(project_id)), style_id)


def _plan_project(store: Any, clip_plan_id: int) -> int | None:
    from app.style_cards import plan_project

    return plan_project(store, int(clip_plan_id))


def plan_choice(store: Any, clip_plan_id: int) -> dict:
    """Стиль клипа: свой или проекта. ``{clip, project, project_id, effective, from}``; карточки нет — None."""
    own = clip_style(store, clip_plan_id)
    project_id = _plan_project(store, clip_plan_id)
    proj = project_style(store, project_id)
    effective, origin = (own, "clip") if own else ((proj, "project") if proj else (None, None))
    if effective:
        try:
            get_style(effective)
        except KeyError:
            effective, origin = None, None
    return {"clip": own, "project": proj, "project_id": project_id, "effective": effective, "from": origin}


def block_for_plan(store: Any, clip_plan_id: int) -> str:
    """Карточка выбранного стиля и бриф стиля клипа (app/style_brief.py) — в контекст ИИ-монтажёра. Нет — пусто."""
    try:
        from app.style_brief import brief_block

        brief = brief_block(store, clip_plan_id)
    except Exception:  # noqa: BLE001 - бриф — подсказка
        brief = ""
    card_text = _card_block(store, clip_plan_id)
    return "\n".join(x for x in (card_text, brief) if x)


def _card_block(store: Any, clip_plan_id: int) -> str:
    try:
        choice = plan_choice(store, clip_plan_id)
    except Exception:  # noqa: BLE001 - стиль — подсказка, не повод ронять ход
        return ""
    if not choice["effective"]:
        return ""
    card = get_style(choice["effective"])
    who = "клипа" if choice["from"] == "clip" else "проекта"
    lines = [f"СТИЛЬ {who.upper()} — «{card['name']}» ({card['category']}; карточка и общие правила — "
             f"get_style(\"{card['id']}\", rules: true)). Он про вид и звук, сюжет — из запроса и проекта.",
             f"Вид: {card.get('look') or card.get('summary')}"]
    if card.get("sound"):
        lines.append(f"Звук: {card['sound']}")
    if card.get("do"):
        lines.append("Делай: " + "; ".join(card["do"]))
    if card.get("dont"):
        lines.append("Не делай: " + "; ".join(card["dont"]))
    if card.get("not"):
        lines.append("Это НЕ: " + "; ".join(card["not"]))
    camera = card.get("camera") if isinstance(card.get("camera"), dict) else {}
    if camera.get("allowed") or camera.get("forbidden"):
        lines.append("Камера: можно — " + "; ".join(camera.get("allowed") or ["—"]) + "; нельзя — "
                     + "; ".join(camera.get("forbidden") or ["—"]))
    if card.get("pitfalls"):
        lines.append("Грабли (проблема → исправление): " + "; ".join(card["pitfalls"]))
    if card.get("apply"):
        lines.append(f"Оформление одним вызовом: apply_style(style=\"{card['apply']}\").")
        extra = _slot_guidance(card)
        if extra.get("slots"):
            lines.append("Слоты текста (лимиты, lint_clip slots): " + "; ".join(extra["slots"]))
        if extra.get("self_check"):
            lines.append("Самопроверка кадра (да/нет, по view_frame): " + " ".join(extra["self_check"]))
    lines.append(f"Порядок: {FIRST_FRAME_RULE} Правки и замки владельца главнее карточки.")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Запуск: проверка встроенного и папка своих стилей
# --------------------------------------------------------------------------- #


def check_builtin() -> list[str]:
    """Что не так со встроенными карточками (пусто — всё на месте)."""
    problems: list[str] = []
    seen: set[str] = set()
    for card in builtin_styles():
        cid = card.get("id") or "?"
        if cid in seen:
            problems.append(f"{cid}: id повторяется")
        seen.add(cid)
        if not ID_RE.match(cid):
            problems.append(f"{cid}: плохой id")
        for key in ("name", "category", "summary", "look", "sound", "prompt"):
            if not str(card.get(key) or "").strip():
                problems.append(f"{cid}: пусто поле {key}")
        if not card.get("do") or not card.get("dont"):
            problems.append(f"{cid}: нет правил do/dont")
        if card.get("frame") and frame_path(cid) is None:
            problems.append(f"{cid}: кадр {card['frame']} не найден")
        if _repo_demo(card) and demo_path(cid) is None:
            problems.append(f"{cid}: демо {card['demo']} не найдено")
    return problems


def seed_style_catalog(store: Any) -> dict:
    """Как стартовый пак: встроенное проверено, папка своих стилей есть, версия каталога записана; своё не трогается."""
    problems = check_builtin()
    for problem in problems:
        log.warning("style catalog: %s", problem)
    try:
        user_dir().mkdir(parents=True, exist_ok=True)
    except OSError:
        log.warning("style catalog: cannot create %s", user_dir(), exc_info=True)
    if store is not None:
        try:
            if store.get_app_setting_value(VERSION_KEY) != catalog_version():
                store.set_app_setting(VERSION_KEY, catalog_version())
        except Exception:  # noqa: BLE001 - версия — справка, запуск важнее
            log.warning("style catalog: version setting failed", exc_info=True)
    return {"builtin": len(builtin_styles()), "user": len(user_styles()), "problems": problems}


# --------------------------------------------------------------------------- #
# Инструменты агента
# --------------------------------------------------------------------------- #


def tools() -> list:
    from app.tool_core import _obj, Tool, ToolError

    def h_list(ctx: Any, args: dict) -> dict:
        sid = str(args.get("id") or "").strip()
        if sid:  # как раньше: list_styles(id) — карточка оформления целиком (с тем, что ставит apply_style)
            from app.style_cards import brief as design_brief
            from app.style_cards import get_style as design_card

            try:
                card = design_card(sid)
                return {"style": {**design_brief(card), "card": card["card"], "apply": card["apply"]}}
            except KeyError:
                return h_get(ctx, {"id": sid})
        category = str(args.get("category") or "").strip().lower()
        found = [c for c in all_styles() if not category or c["category"].lower() == category]
        out: dict = {"styles": [brief(c) for c in found], "categories": categories(),
                     "next": "get_style(id) — карточка: вид, звук, можно/нельзя, промпт; apply — оформление одним "
                             "вызовом apply_style(style)"}
        clip_id = getattr(ctx, "clip_plan_id", None) or args.get("clip_id")
        if clip_id:
            try:
                from app.style_cards import plan_project, project_style as design_project_style

                plan = ctx.store.get_clip_plan(int(clip_id), include_segments=False)
                # Выбранный в каталоге стиль (вид и звук) — свой у клипа или проекта.
                out["catalog_style"] = plan_choice(ctx.store, int(clip_id))
                # Как раньше: поставленное apply_style оформление клипа и оформление проекта по умолчанию.
                out["clip_style"] = (plan.get("render_settings") or {}).get("style")
                out["project_style"] = design_project_style(ctx.store, plan_project(ctx.store, int(clip_id)))
            except (KeyError, TypeError, ValueError):
                pass
        return out

    def h_get(ctx: Any, args: dict) -> dict:
        sid = str(args.get("id") or "").strip()
        if not sid:
            clip_id = getattr(ctx, "clip_plan_id", None) or args.get("clip_id")
            if clip_id:
                sid = plan_choice(ctx.store, int(clip_id))["effective"] or ""
            if not sid:
                raise ToolError("нужен id стиля (list_styles); у клипа и его проекта стиль не выбран")
        try:
            card = get_style(sid)
        except KeyError as exc:
            raise ToolError(str(exc).strip("'\"")) from exc
        return {"style": agent_card(card, rules=bool(args.get("rules")))}

    return [
        Tool(
            "list_styles", "Смотрю стили ролика",
            "Каталог стилей ролика: карточка — как ролик выглядит и звучит (не сюжет). Категории: мемы, аниме, "
            "лоу-поли 3D, бумага/коллаж, плоская графика, клип на песню, маскот-объяснялка, стрим-нарезка, "
            "оформление (их ставит apply_style), плюс свои стили владельца. category — фильтр; clip_id — какой стиль "
            "выбран у клипа и проекта. id — старый вызов: карточка оформления целиком. / List video style cards.",
            _obj({"category": {"type": "string"}, "clip_id": {"type": "integer"},
                  "id": {"type": "string", "description": "id карточки (оформление — с тем, что ставит apply_style)"}}),
            h_list, scope="global",
            label=lambda a: f"Смотрю стиль {a.get('id')}" if a.get("id") else "Смотрю стили ролика",
        ),
        Tool(
            "get_style", "Читаю карточку стиля",
            "Карточка стиля из каталога: вид, звук, делай / не делай, готовый промпт, демо; rules: true — ещё общие "
            "правила режиссуры (история, ритм, камера, самопроверка) и техники (рендер, голос, музыка, сведение). "
            "Без id — стиль, выбранный у клипа (или его проекта). Порядок: сначала один кадр на утверждение, потом "
            "весь клип. / Get one style card (+ shared director/technique rules).",
            _obj({"id": {"type": "string", "description": "id из list_styles"},
                  "rules": {"type": "boolean", "description": "добавить общие правила режиссуры и техники"},
                  "clip_id": {"type": "integer"}}),
            h_get, scope="global",
            label=lambda a: f"Читаю карточку стиля {a.get('id') or 'клипа'}",
        ),
    ]
