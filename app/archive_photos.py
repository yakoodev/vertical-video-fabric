"""Архивные фото с Wikimedia Commons и NASA — только CC0 и общественное достояние (идея bang-motion, MIT;
docs/NOTICE-motion.md). Код и правила свои.

Правило владельца: «открытая лицензия» = CC0 / Public Domain, без подписи автора. CC BY, CC BY-SA, GFDL и всё прочее
не предлагаем вовсе — в поиске они уходят в ``rejected`` с причиной. Проверка строгая и повторяется при скачивании
(лицензию из аргументов не верим):

* Commons (публичный MediaWiki API, ``prop=imageinfo|templates``): берём, если лицензия файла CC0 или PD
  (``extmetadata.License`` cc0/pd, ``LicenseShortName`` CC0 / Public domain, шаблоны ``Cc-zero``, ``PD-…``:
  ``PD-USGov``, ``PD-USGov-NASA``, ``PD-old``…), подпись не обязательна (``AttributionRequired`` не true), нет
  шаблонов CC BY / BY-SA / GFDL / FAL, нет пометки «товарный знак». Двойная лицензия «PD или CC BY» — тоже отказ;
* NASA (images-api.nasa.gov): материалы NASA — ``PD-USGov-NASA``; отказ, если в описании или авторе видна чужая
  сторона (©, copyright, ESA, JAXA, Getty, Reuters, AP, «courtesy of …» не NASA). Логотипы NASA и люди — предупреждение.

Скачанное ложится в «Файлы для монтажа» (картинка, проект клипа) с лицензией в описании и тегах; полная запись —
таблица ``asset_licenses`` (шаблон, ссылка на страницу, автор, если есть). ``treatment`` — простая обработка тут же,
numpy: ``duotone`` (две краски по яркости) или ``halftone`` (растровые точки на бумаге); без зависимостей от
``app/paper/``.
"""

from __future__ import annotations

import html
import io
import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import numpy as np

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
NASA_API = "https://images-api.nasa.gov"
DOWNLOAD_HOSTS = ("upload.wikimedia.org", "images-assets.nasa.gov")
# Wikimedia просит понятный User-Agent у автоматических клиентов — общий, без данных владельца.
USER_AGENT = "vertical-video-fabric/1.0 (archive photo search; CC0/PD only)"
MAX_BYTES = 30 * 1024 * 1024
MAX_SIDE = 2048
THUMB_WIDTH = 1600
TIMEOUT = 25.0
PROVIDERS = ("commons", "nasa")
TREATMENTS = ("none", "halftone", "duotone")

_ACCEPT_TPL = re.compile(r"^(cc-zero|cc0(?:-1\.0)?|pd(?:-[\w.-]+)?|pd-usgov(?:-[\w-]+)?|public[ _]domain(?:[ _].*)?)$",
                         re.IGNORECASE)
_REJECT_TPL = re.compile(r"^(cc-by[\w.-]*|cc-sa[\w.-]*|self[\w.-]*cc-by.*|gfdl[\w.-]*|fal|free[ _]art[ _]licen[cs]e|"
                         r"attribution[\w .-]*|copyrighted[ _]free[ _]use[\w .-]*|gpl[\w.-]*|lgpl[\w.-]*|"
                         r"cc-by-nc[\w.-]*|non-free[\w .-]*|fair[ _]use[\w .-]*)$", re.IGNORECASE)
_TRADEMARK_TPL = re.compile(r"^(trademarked|trademark)$", re.IGNORECASE)
_WARN_TPL = {"personality rights": "на фото люди: для рекламы нужно их согласие (личные права)",
             "insignia": "знаки различия/эмблемы: нельзя для рекламы", "nasa logo": "логотип NASA: нельзя для рекламы"}
_NASA_THIRD = re.compile(r"©|\(c\)\s*\d{4}|copyright|\bESA\b|\bJAXA\b|\bCSA\b|Roscosmos|Getty|Reuters|\bAFP\b|"
                         r"Associated Press|\bAP Photo|courtesy(?:\s+of)?\s+(?!(?:the\s+)?NASA)|used with permission|all rights reserved",
                         re.IGNORECASE)
_NASA_LOGO = re.compile(r"\b(insignia|meatball|worm logo|nasa logo|emblem)\b", re.IGNORECASE)

LICENSE_SQL = """
CREATE TABLE IF NOT EXISTS asset_licenses (
    asset_id INTEGER PRIMARY KEY REFERENCES montage_assets(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    item_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    license TEXT NOT NULL,
    template TEXT NOT NULL DEFAULT '',
    author TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    file_url TEXT NOT NULL DEFAULT '',
    treatment TEXT NOT NULL DEFAULT 'none',
    meta_json TEXT NOT NULL DEFAULT '{}',
    checked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""


class ArchiveError(ValueError):
    pass


# --------------------------------------------------------------------------- #
# Сеть (тесты подменяют _get_json / _get_bytes)
# --------------------------------------------------------------------------- #


def _get_json(url: str, params: dict | None = None) -> dict:
    import httpx

    resp = httpx.get(url, params=params, timeout=TIMEOUT, follow_redirects=True, headers={"User-Agent": USER_AGENT})
    resp.raise_for_status()
    return resp.json()


def _get_bytes(url: str) -> bytes:
    import httpx

    data = bytearray()
    with httpx.stream("GET", url, timeout=TIMEOUT, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as resp:
        resp.raise_for_status()
        for chunk in resp.iter_bytes(256 * 1024):
            data += chunk
            if len(data) > MAX_BYTES:
                raise ArchiveError("файл больше 30 МБ")
    return bytes(data)


def _download_url_ok(url: str) -> str:
    url = str(url or "").strip()
    if url.startswith("http://"):
        url = "https://" + url[len("http://"):]
    host = (urlparse(url).hostname or "").lower()
    if not url.startswith("https://") or host not in DOWNLOAD_HOSTS:
        raise ArchiveError(f"ссылка не с {', '.join(DOWNLOAD_HOSTS)} — такое не качаю")
    return url


# --------------------------------------------------------------------------- #
# Лицензия
# --------------------------------------------------------------------------- #


def _ext(meta: dict, key: str) -> str:
    value = (meta or {}).get(key)
    if isinstance(value, dict):
        value = value.get("value")
    return str(value or "").strip()


def _plain(text: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(text or ""))).split())[:200]


def judge_commons(meta: dict, templates: list[str] | None = None) -> dict:
    """Лицензия файла Commons по ``extmetadata`` и шаблонам страницы: ``{ok, license, template, reason, warnings}``."""
    names = [re.sub(r"^(template|шаблон):", "", str(t), flags=re.IGNORECASE).strip() for t in templates or []]
    lic = _ext(meta, "License").lower()
    short = _ext(meta, "LicenseShortName")
    attribution = _ext(meta, "AttributionRequired").lower() == "true"
    restrictions = _ext(meta, "Restrictions").lower()
    out: dict[str, Any] = {"ok": False, "license": short or lic or "?", "template": "", "warnings": [],
                           "author": _plain(_ext(meta, "Artist")), "credit": _plain(_ext(meta, "Credit")),
                           "license_url": _ext(meta, "LicenseUrl")}
    bad = [n for n in names if _REJECT_TPL.match(n)]
    if bad or re.match(r"^(cc-by|cc by|gfdl|fal|attribution)", lic) or re.match(r"(?i)^(cc[ -]by|gfdl|fal)", short):
        what = bad[0] if bad else (short or lic)
        out["reason"] = (f"лицензия «{what}» требует подписи автора (CC BY / BY-SA / GFDL) — не берём: открытая "
                         "лицензия для нас — только CC0 или общественное достояние")
        return out
    if attribution:
        out["reason"] = f"лицензия «{short or lic}»: подпись автора обязательна — не берём (нужны CC0/PD без подписи)"
        return out
    if "trademark" in restrictions or any(_TRADEMARK_TPL.match(n) for n in names):
        out["reason"] = "товарный знак (Trademarked): даже в общественном достоянии логотип в ролик не берём"
        return out
    pd_tpl = next((n for n in names if _ACCEPT_TPL.match(n)), "")
    is_cc0 = lic in ("cc0", "cc-zero") or short.lower() in ("cc0", "cc0 1.0", "cc-zero") or pd_tpl.lower() in (
        "cc-zero", "cc0", "cc0-1.0")
    is_pd = lic == "pd" or short.lower().startswith("public domain") or pd_tpl.lower().startswith("pd") or \
        pd_tpl.lower().startswith("public")
    if not (is_cc0 or is_pd):
        out["reason"] = f"лицензия «{short or lic or 'не указана'}» — не CC0 и не общественное достояние"
        return out
    out.update(ok=True, license="CC0" if is_cc0 else "Public Domain", template=pd_tpl or ("CC0" if is_cc0 else "PD"))
    for key, note in _WARN_TPL.items():
        if any(n.lower().startswith(key) for n in names) or key.split()[0] in restrictions:
            out["warnings"].append(note)
    return out


def judge_nasa(data: dict) -> dict:
    """Лицензия снимка NASA: PD-USGov-NASA, если не видно чужих прав."""
    text = " ".join(str(data.get(k) or "") for k in ("title", "description", "photographer", "secondary_creator",
                                                     "description_508"))
    out: dict[str, Any] = {"ok": False, "license": "Public Domain", "template": "PD-USGov-NASA", "warnings": [],
                           "author": _plain(data.get("photographer") or data.get("secondary_creator") or ""),
                           "credit": _plain(data.get("center") or "NASA")}
    hit = _NASA_THIRD.search(text)
    if hit:
        out["reason"] = (f"в описании чужая сторона («{hit.group(0)}») — у таких снимков NASA бывают чужие права, "
                         "не берём")
        return out
    out["ok"] = True
    if _NASA_LOGO.search(text) or any(_NASA_LOGO.search(str(k)) for k in data.get("keywords") or []):
        out["warnings"].append("логотип/эмблема NASA: нельзя для рекламы и как одобрение NASA")
    out["warnings"].append("NASA: нельзя выдавать ролик за одобренный NASA; люди на снимке — без рекламы")
    return out


# --------------------------------------------------------------------------- #
# Поиск
# --------------------------------------------------------------------------- #


def _commons_pages(params: dict) -> list[dict]:
    base = {"action": "query", "format": "json", "formatversion": "2", "prop": "imageinfo|templates",
            "iiprop": "url|size|mime|extmetadata", "iiurlwidth": str(THUMB_WIDTH), "tlnamespace": "10",
            "tllimit": "max"}
    data = _get_json(COMMONS_API, {**base, **params})
    pages = ((data or {}).get("query") or {}).get("pages") or []
    return sorted(pages, key=lambda p: int(p.get("index") or 0))


def _commons_item(page: dict) -> dict | None:
    info = (page.get("imageinfo") or [{}])[0]
    if not info or not str(info.get("mime") or "").startswith("image/") or info.get("mime") == "image/svg+xml":
        return None
    meta = info.get("extmetadata") or {}
    verdict = judge_commons(meta, [t.get("title") for t in page.get("templates") or [] if isinstance(t, dict)])
    title = str(page.get("title") or "")
    return {"provider": "commons", "id": title, "title": re.sub(r"^File:|\.\w+$", "", title).strip(),
            "width": info.get("width"), "height": info.get("height"), "thumb": info.get("thumburl") or info.get("url"),
            "file_url": info.get("thumburl") or info.get("url"), "original_url": info.get("url"),
            "page_url": info.get("descriptionurl") or f"https://commons.wikimedia.org/wiki/{title.replace(' ', '_')}",
            "description": _plain(_ext(meta, "ImageDescription"))[:200], "date": _plain(_ext(meta, "DateTimeOriginal")),
            **{k: verdict.get(k) for k in ("ok", "license", "template", "reason", "warnings", "author")}}


def search_commons(query: str, count: int = 8) -> dict:
    q = " ".join(str(query or "").split())
    pages = _commons_pages({"generator": "search", "gsrsearch": f"{q} filetype:bitmap", "gsrnamespace": "6",
                            "gsrlimit": str(max(10, min(50, count * 4)))})
    items = [x for x in (_commons_item(p) for p in pages) if x]
    return {"results": [x for x in items if x["ok"]][:count], "rejected": [x for x in items if not x["ok"]]}


def _nasa_item(item: dict) -> dict | None:
    data = (item.get("data") or [{}])[0]
    if data.get("media_type") not in (None, "image") or not data.get("nasa_id"):
        return None
    verdict = judge_nasa(data)
    thumb = next((l.get("href") for l in item.get("links") or [] if l.get("rel") == "preview"), None)
    nid = str(data["nasa_id"])
    return {"provider": "nasa", "id": nid, "title": _plain(data.get("title")), "thumb": thumb,
            "page_url": f"https://images.nasa.gov/details/{nid}", "description": _plain(data.get("description"))[:200],
            "date": str(data.get("date_created") or "")[:10], "center": data.get("center"),
            **{k: verdict.get(k) for k in ("ok", "license", "template", "reason", "warnings", "author")}}


def search_nasa(query: str, count: int = 8) -> dict:
    data = _get_json(f"{NASA_API}/search", {"q": " ".join(str(query or "").split()), "media_type": "image",
                                            "page_size": str(max(10, min(100, count * 3)))})
    items = [x for x in (_nasa_item(i) for i in ((data or {}).get("collection") or {}).get("items") or []) if x]
    return {"results": [x for x in items if x["ok"]][:count], "rejected": [x for x in items if not x["ok"]]}


def search(query: str, provider: str = "all", count: int = 8) -> dict:
    """Кандидаты (ничего не качает): ``results`` — только CC0/PD, ``rejected`` — с причиной отказа."""
    if len(" ".join(str(query or "").split())) < 2:
        raise ArchiveError("нужен запрос query (лучше по-английски: «apollo 11 moon landing»)")
    provider = str(provider or "all").lower()
    if provider not in (*PROVIDERS, "all"):
        raise ArchiveError("provider — commons, nasa или all")
    count = max(1, min(12, int(count or 8)))
    out: dict[str, Any] = {"query": query, "results": [], "rejected": [], "errors": []}
    for name, fn in (("commons", search_commons), ("nasa", search_nasa)):
        if provider not in (name, "all"):
            continue
        try:
            got = fn(query, count)
        except ArchiveError:
            raise
        except Exception as exc:  # noqa: BLE001 - сеть / API: второй источник ещё может ответить
            out["errors"].append(f"{name}: {str(exc)[:160]}")
            continue
        out["results"] += got["results"]
        out["rejected"] += [{k: r.get(k) for k in ("provider", "id", "title", "license", "reason")} for r in got["rejected"]]
    out["results"] = out["results"][:count * (2 if provider == "all" else 1)]
    out["rejected"] = out["rejected"][:20]
    out["rule"] = "только CC0 и общественное достояние (PD), без обязательной подписи; CC BY / BY-SA не предлагаем"
    return out


# --------------------------------------------------------------------------- #
# Обработка: две краски и растр (numpy, свой минимум)
# --------------------------------------------------------------------------- #


def _rgb(hex_color: str, default: str) -> np.ndarray:
    v = str(hex_color or default).strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", v):
        v = default.lstrip("#")
    return np.array([int(v[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float32)


def _luma(img: np.ndarray) -> np.ndarray:
    """Яркость 0..1 с автоконтрастом по 2–98 перцентилям."""
    lum = (0.2126 * img[..., 0] + 0.7152 * img[..., 1] + 0.0722 * img[..., 2]) / 255.0
    lo, hi = np.percentile(lum, 2), np.percentile(lum, 98)
    return np.clip((lum - lo) / max(1e-3, hi - lo), 0.0, 1.0)


def duotone(img: np.ndarray, dark: str = "#1d2340", light: str = "#f2e8d5") -> np.ndarray:
    """Две краски: тёмная — в тенях, светлая — в светах (RGB uint8 → RGB uint8)."""
    lum = _luma(img.astype(np.float32))[..., None]
    a, b = _rgb(dark, "#1d2340"), _rgb(light, "#f2e8d5")
    return np.clip(a + (b - a) * lum, 0, 255).astype(np.uint8)


def _box_blur(a: np.ndarray, k: int) -> np.ndarray:
    if k <= 1:
        return a
    pad = k // 2
    p = np.pad(a, pad, mode="edge")
    c = np.cumsum(np.cumsum(p, axis=0), axis=1)
    c = np.pad(c, ((1, 0), (1, 0)))
    h, w = a.shape
    s = c[k:k + h, k:k + w] - c[:h, k:k + w] - c[k:k + h, :w] + c[:h, :w]
    return s / float(k * k)


def halftone(img: np.ndarray, cell: int = 8, ink: str = "#1b1b1b", paper: str = "#f3ecdc",
             angle: float = 45.0) -> np.ndarray:
    """Растр: круглые точки краски на бумаге, площадь точки ∝ темноте; сетка под углом (по умолчанию 45°)."""
    cell = int(max(3, min(40, cell)))
    darkness = 1.0 - _box_blur(_luma(img.astype(np.float32)), cell)
    h, w = darkness.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    rad = np.deg2rad(angle)
    u = (xx * np.cos(rad) + yy * np.sin(rad)) / cell
    v = (-xx * np.sin(rad) + yy * np.cos(rad)) / cell
    du, dv = u - np.floor(u) - 0.5, v - np.floor(v) - 0.5
    dist = np.sqrt(du * du + dv * dv)
    d = np.clip(darkness, 0.0, 1.0)
    # Площадь точки = темнота, пока точка внутри клетки (r ≤ 0.5); дальше — до углов клетки (0.707), чтобы
    # самое тёмное заливалось сплошь.
    quarter = np.pi / 4
    radius = np.where(d < quarter, np.sqrt(d / np.pi), 0.5 + (0.7072 - 0.5) * (d - quarter) / (1 - quarter))
    cover = np.clip((radius - dist) * cell + 0.5, 0.0, 1.0)[..., None]  # мягкий край точки на 1 px
    a, b = _rgb(ink, "#1b1b1b"), _rgb(paper, "#f3ecdc")
    return np.clip(b + (a - b) * cover, 0, 255).astype(np.uint8)


def treat(data: bytes, treatment: str, colors: dict | None = None, cell: int = 8) -> tuple[bytes, str]:
    """Картинка → (байты PNG, расширение) после обработки; ``none`` — как скачано."""
    from PIL import Image

    if treatment not in TREATMENTS:
        raise ArchiveError("treatment — none, halftone или duotone")
    if treatment == "none":
        return data, ""
    colors = colors or {}
    with Image.open(io.BytesIO(data)) as im:
        im = im.convert("RGB")
        im.thumbnail((MAX_SIDE, MAX_SIDE))
        arr = np.asarray(im)
    if treatment == "duotone":
        out = duotone(arr, colors.get("dark") or colors.get("ink") or "#1d2340",
                      colors.get("light") or colors.get("paper") or "#f2e8d5")
    else:
        out = halftone(arr, cell, colors.get("ink") or colors.get("dark") or "#1b1b1b",
                       colors.get("paper") or colors.get("light") or "#f3ecdc")
    buf = io.BytesIO()
    Image.fromarray(out).save(buf, format="PNG", optimize=True)
    return buf.getvalue(), ".png"


# --------------------------------------------------------------------------- #
# Скачать в «Файлы для монтажа»
# --------------------------------------------------------------------------- #


def _one_commons(item_id: str) -> tuple[dict, str]:
    title = item_id if item_id.lower().startswith("file:") else f"File:{item_id}"
    pages = _commons_pages({"titles": title})
    item = _commons_item(pages[0]) if pages else None
    if not item:
        raise ArchiveError(f"на Commons нет картинки «{title}»")
    return item, item["file_url"]


def _one_nasa(item_id: str) -> tuple[dict, str]:
    data = _get_json(f"{NASA_API}/search", {"nasa_id": item_id, "media_type": "image"})
    items = [x for x in (_nasa_item(i) for i in ((data or {}).get("collection") or {}).get("items") or []) if x]
    item = next((x for x in items if x["id"] == item_id), None)
    if not item:
        raise ArchiveError(f"у NASA нет снимка «{item_id}»")
    files = [str(f.get("href") or "") for f in ((_get_json(f"{NASA_API}/asset/{item_id}") or {}).get("collection") or {})
             .get("items") or []]
    pics = [f for f in files if re.search(r"\.(jpe?g|png)$", f, re.IGNORECASE)]
    best = next((f for size in ("~large", "~medium", "~orig") for f in pics if size in f), pics[0] if pics else None)
    if not best:
        raise ArchiveError(f"у снимка NASA «{item_id}» нет файла JPG/PNG")
    return item, best


def _ensure_table(store: Any) -> None:
    store.db.execute(LICENSE_SQL)


def save_license(store: Any, asset_id: int, item: dict, file_url: str, treatment: str) -> None:
    _ensure_table(store)
    meta = {k: item.get(k) for k in ("warnings", "description", "date", "center", "width", "height")}
    store.db.execute(
        "INSERT OR REPLACE INTO asset_licenses (asset_id, provider, item_id, title, license, template, author, "
        "source_url, file_url, treatment, meta_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (int(asset_id), item["provider"], str(item["id"])[:300], str(item.get("title") or "")[:300], item["license"],
         str(item.get("template") or "")[:80], str(item.get("author") or "")[:200], str(item.get("page_url") or "")[:500],
         file_url[:500], treatment, json.dumps(meta, ensure_ascii=False)))


def asset_license(store: Any, asset_id: int) -> dict | None:
    """Лицензия архивного файла (или None — файл не из архива)."""
    _ensure_table(store)
    row = store.db.query_one("SELECT * FROM asset_licenses WHERE asset_id = ?", (int(asset_id),))
    if not row:
        return None
    out = dict(row)
    try:
        out["meta"] = json.loads(out.pop("meta_json") or "{}")
    except ValueError:
        out["meta"] = {}
    return out


def fetch(store: Any, provider: str, item_id: str, *, project_id: int | None = None, treatment: str = "none",
          colors: dict | None = None, cell: int = 8, label: str = "") -> dict:
    """Проверить лицензию заново, скачать, обработать (по желанию) и положить в «Файлы для монтажа»."""
    from app.montage_assets import assets_dir, probe_asset

    provider = str(provider or "").lower()
    if provider not in PROVIDERS:
        raise ArchiveError("provider — commons или nasa (из archive_photo_search)")
    item_id = " ".join(str(item_id or "").split())
    if not item_id:
        raise ArchiveError("нужен id из archive_photo_search")
    treatment = str(treatment or "none").lower()
    if treatment not in TREATMENTS:
        raise ArchiveError("treatment — none, halftone или duotone")
    item, url = _one_commons(item_id) if provider == "commons" else _one_nasa(item_id)
    if not item["ok"]:
        raise ArchiveError(f"не беру: {item['reason']}")
    url = _download_url_ok(url)
    raw = _get_bytes(url)
    data, ext = treat(raw, treatment, colors, cell)
    ext = ext or (Path(urlparse(url).path).suffix.lower() if Path(urlparse(url).path).suffix.lower() in (
        ".jpg", ".jpeg", ".png", ".webp") else ".jpg")
    safe = re.sub(r"[^\w.-]+", "_", str(item.get("title") or item_id))[:60] or "archive"
    dest = assets_dir() / f"{uuid4().hex}-{safe}{ext}"
    dest.write_bytes(data)
    lic = item["license"] + (f" ({item['template']})" if item.get("template") and item["template"] not in (
        "CC0", "PD") else "")
    where = "Wikimedia Commons" if provider == "commons" else "NASA Images"
    description = (f"Архив: {where}, {lic}, подпись не нужна. " + (f"Автор: {item['author']}. " if item.get("author")
                                                                    else "") + f"{item.get('page_url') or ''}")[:500]
    tags = ",".join(["archive", provider, "cc0" if item["license"] == "CC0" else "public-domain",
                     *([treatment] if treatment != "none" else [])])
    asset = store.create_montage_asset(
        kind="image", label=(label or item.get("title") or item_id)[:120], description=description, tags=tags,
        file_path=str(dest), original_filename=Path(urlparse(url).path).name[:200],
        mime_type="image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg"),
        size_bytes=len(data), project_id=project_id, **probe_asset(dest))
    save_license(store, int(asset["id"]), item, url, treatment)
    return {"ok": True, "asset_id": int(asset["id"]), "label": asset["label"], "width": asset.get("width"),
            "height": asset.get("height"), "treatment": treatment,
            "license": {"license": item["license"], "template": item.get("template"), "author": item.get("author") or "",
                        "source_url": item.get("page_url"), "provider": provider, "checked_at": time.strftime("%Y-%m-%d")},
            "warnings": item.get("warnings") or [],
            "next": "слой image с asset_id; подпись автора не обязательна (CC0/PD)"}


# --------------------------------------------------------------------------- #
# Инструменты агента
# --------------------------------------------------------------------------- #


def tools() -> list:
    from app.tool_core import ASSET_OWNER_PARAMS, Tool, ToolError, _assets_project, _obj

    def h_search(_ctx: Any, args: dict) -> dict:
        try:
            out = search(str(args.get("query") or ""), str(args.get("provider") or "all"), int(args.get("count") or 8))
        except ArchiveError as exc:
            raise ToolError(str(exc)) from exc
        out["hint"] = "понравившееся — archive_photo_fetch(provider, id); лицензия проверится ещё раз при скачивании"
        return out

    def h_fetch(ctx: Any, args: dict) -> dict:
        try:
            return fetch(ctx.store, str(args.get("provider") or ""), str(args.get("id") or ""),
                         project_id=_assets_project(ctx, args), treatment=str(args.get("treatment") or "none"),
                         colors=args.get("colors") if isinstance(args.get("colors"), dict) else None,
                         cell=int(args.get("cell") or 8), label=str(args.get("label") or ""))
        except ArchiveError as exc:
            raise ToolError(str(exc)) from exc
        except ToolError:
            raise
        except Exception as exc:  # noqa: BLE001 - сеть / удалённый сайт
            raise ToolError(f"не удалось скачать: {str(exc)[:200]}") from exc

    return [
        Tool(
            "archive_photo_search", "Ищу архивное фото",
            "Архивные фото без подписи автора: Wikimedia Commons и NASA Images (публичные API). Только CC0 и "
            "общественное достояние (PD, PD-USGov, PD-NASA); CC BY, CC BY-SA, GFDL и прочее уходит в rejected с "
            "причиной — их не предлагай. Ничего не скачивает. query — лучше по-английски; provider commons | nasa | "
            "all. Ответ: results [{provider, id, title, license, template, author, page_url, thumb, warnings}]. "
            "/ Search CC0/public-domain archive photos (Commons, NASA).",
            _obj({"query": {"type": "string"}, "provider": {"type": "string", "enum": ["all", "commons", "nasa"]},
                  "count": {"type": "integer", "minimum": 1, "maximum": 12}}, ["query"]),
            h_search, scope="global", cost=("network",),
            label=lambda a: f"Ищу архивное фото «{str(a.get('query') or '')[:30]}»",
        ),
        Tool(
            "archive_photo_fetch", "Скачиваю архивное фото",
            "Скачать архивное фото из archive_photo_search в «Файлы для монтажа» (картинка проекта клипа): лицензия "
            "проверяется заново (только CC0/PD), запись лицензии (шаблон, страница, автор) хранится с файлом. "
            "treatment — none | duotone (две краски по яркости: colors {dark, light}) | halftone (растровые точки: "
            "colors {ink, paper}, cell — шаг растра в px). Ответ: asset_id для слоя image, license, warnings. "
            "/ Download a CC0/PD archive photo into the asset library (optional duotone/halftone).",
            _obj({"provider": {"type": "string", "enum": list(PROVIDERS)}, "id": {"type": "string"},
                  "treatment": {"type": "string", "enum": list(TREATMENTS)},
                  "colors": _obj({"dark": {"type": "string"}, "light": {"type": "string"}, "ink": {"type": "string"},
                                  "paper": {"type": "string"}}),
                  "cell": {"type": "integer", "minimum": 3, "maximum": 40}, "label": {"type": "string"},
                  **ASSET_OWNER_PARAMS}, ["provider", "id"]),
            h_fetch, scope="global", cost=("network",),
            label=lambda a: f"Скачиваю архивное фото {str(a.get('id') or '')[:40]}",
        ),
    ]


__all__ = ["ArchiveError", "asset_license", "duotone", "fetch", "halftone", "judge_commons", "judge_nasa", "search",
           "tools", "treat"]
