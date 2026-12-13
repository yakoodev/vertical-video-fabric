"""Каталог шрифтов (``app/font_catalog.json``): категории, теги, лицензии, запасные семейства.

Каталог — индекс всех шрифтов сервиса для моушн-текста, субтитров и шаблонов (OFL-1.1, полная
кириллица). Файлы бывают двух видов:

* ``bundled: true`` — лежат в репозитории (``vendor/fonts``, реестр ``fonts.json``, tools/build_fonts.py);
* остальные качает ``tools/fetch_fonts.py`` при сборке образа в ту же папку и пишет рядом реестр
  ``catalog-fonts.json`` той же схемы. Не скачалось — записи-псевдонимы (``alias_of``): семейство
  рисуется файлами своего ``fallback``.

Одна папка на всех — так шрифт находят и превью (``/api/motion/fonts`` → ``@font-face``), и компоновщик
(node/motion-render: ``registerFromPath`` по обоим реестрам), и libass (``fontsdir``). У libass своя
тонкость: он ищет семейство по legacy-имени (nameID 1), а у статики вне Regular/Bold оно с
насыщенностью — «Manrope ExtraBold»; :func:`ass_family` переводит имя семейства в такое имя.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

CATALOG_PATH = Path(__file__).with_name("font_catalog.json")
REGISTRY_NAME = "catalog-fonts.json"

_cache: dict[str, tuple[tuple[int, int], Any]] = {}


def _load(path: Path, default: Any) -> Any:
    try:
        st = path.stat()
    except OSError:
        return default
    stamp = (st.st_mtime_ns, st.st_size)
    hit = _cache.get(str(path))
    if hit and hit[0] == stamp:
        return hit[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    _cache[str(path)] = (stamp, data)
    return data


def load_catalog() -> dict:
    data = _load(CATALOG_PATH, {})
    return data if isinstance(data, dict) else {}


def families() -> list[dict]:
    return [f for f in load_catalog().get("families") or [] if isinstance(f, dict) and f.get("family")]


def categories() -> list[dict]:
    return [c for c in load_catalog().get("categories") or [] if isinstance(c, dict) and c.get("id")]


def family_info(family: str | None) -> dict | None:
    want = str(family or "").strip().lower()
    return next((f for f in families() if f["family"].lower() == want), None) if want else None


def load_registry(fonts_dir: Path) -> list[dict]:
    """Записи ``catalog-fonts.json`` (что скачал tools/fetch_fonts.py); нет файла — пусто."""
    raw = _load(Path(fonts_dir) / REGISTRY_NAME, [])
    return [f for f in raw if isinstance(f, dict) and isinstance(f.get("file"), str) and f.get("family")] \
        if isinstance(raw, list) else []


def enrich(entry: dict) -> dict:
    """Запись реестра + категория и запасное семейство из каталога (для выбора шрифта в редакторе)."""
    info = family_info(entry.get("family"))
    if not info:
        return entry
    out = {**entry, "category": entry.get("category") or info.get("category") or ""}
    if info.get("fallback"):
        out["fallback"] = info["fallback"]
    return out


def ass_family(family: str | None, fonts_dir: Path | None = None, weight: int = 700) -> str:
    """Имя для ``Fontname`` ASS-стиля, которое libass найдёт в ``fontsdir``.

    Семейство из каталога → legacy-имя файла с насыщенностью, ближайшей к ``weight`` (стиль субтитров
    жирный: Bold=-1); при равенстве — светлее (Inter: SemiBold, а не ExtraBold). Файла нет на диске
    (каталог не скачан, загрузка сорвалась) — то же для ``fallback``. Не из каталога (свой шрифт,
    Arial) — как есть."""
    name = str(family or "").strip()
    folder = Path(fonts_dir) if fonts_dir is not None else _fonts_dir()
    seen: set[str] = set()
    info = family_info(name)
    # Не скачан при сборке — реестр знает, чем его рисуют превью и компоновщик; libass — тем же.
    if info and folder is not None:
        entries = [f for f in load_registry(folder) if str(f.get("family") or "").lower() == name.lower()]
        if entries and all(f.get("alias_of") for f in entries):
            info = family_info(entries[0]["alias_of"]) or info
    while info and info["family"] not in seen:
        seen.add(info["family"])
        files = [f for f in info.get("files") or [] if f.get("ass_name") and f.get("file")]
        present = [f for f in files if folder is None or (folder / f["file"]).is_file()]
        if present:
            best = min(present, key=lambda f: (abs(int(f.get("weight") or 400) - weight), int(f.get("weight") or 400)))
            return str(best["ass_name"])
        if not info.get("fallback"):
            break
        info = family_info(info["fallback"])
    return name


def _fonts_dir() -> Path | None:
    try:
        from app.settings import settings

        return Path(settings.motion_fonts_dir)
    except Exception:  # noqa: BLE001 - без настроек — не проверяем диск
        return None


def picker_families(installed: list[dict]) -> list[dict]:
    """Семейства для агента/редактора: установленные записи реестров, сгруппированные, с данными каталога."""
    from app.user_fonts import font_weights

    out: dict[str, dict] = {}
    for font in installed:
        family = str(font.get("family") or "").strip()
        if not family:
            continue
        info = family_info(family) or {}
        row = out.setdefault(family, {
            "family": family, "category": info.get("category") or ("user" if font.get("user") else ""),
            "weights": [], "cyrillic": True, "tags": list(info.get("tags") or []), "hint": info.get("hint") or "",
        })
        weights = font_weights(font) if font.get("variable") else ([font["weight"]] if font.get("weight") is not None else [])
        row["weights"].extend(w for w in weights if w not in row["weights"])
        if font.get("user"):
            row["user"] = True
        if font.get("variable"):
            row["variable"] = True
        if font.get("alias_of"):
            row["alias_of"] = font["alias_of"]
        row["cyrillic"] = row["cyrillic"] and bool(font.get("cyrillic", True))
        for tag in [] if info else font.get("tags") or []:  # теги каталога главнее старых тегов fonts.json
            if tag not in row["tags"] and tag != "user":
                row["tags"].append(tag)
        if font.get("hint") and not row["hint"]:
            row["hint"] = str(font["hint"])[:120]
    for row in out.values():
        row["weights"].sort()
    return list(out.values())
