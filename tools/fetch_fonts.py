"""Каталог шрифтов (``app/font_catalog.json``): скачивание при сборке образа и пересборка индекса.

Каталог — все шрифты моушн-текста, субтитров и шаблонов: OFL-1.1, с полной кириллицей. Часть семейств
лежит в репозитории (``vendor/fonts``, ``bundled: true``, собирает ``tools/build_fonts.py``), остальные
качаются этим скриптом при сборке образа — статические TTF Google Fonts по закреплённым ссылкам
(в пути версия шрифта, ``/s/lora/v37/…``) со сверкой sha256. Stdlib only, ничего скачанного не исполняется.

Сборка образа (Dockerfile) — кладёт файлы рядом с комплектом и пишет реестр ``catalog-fonts.json``
той же схемы, что ``fonts.json`` (его читают app/motion_assets.py, компоновщик node/motion-render,
SVG → webm и libass через ``fontsdir``)::

    python3 tools/fetch_fonts.py /app/vendor/fonts

Уже лежащий файл с верным sha256 не качается заново. Не скачалось или sha256 не сошёлся — семейство
становится псевдонимом своего ``fallback`` (файлы комплекта под чужим именем семейства): сборка не
падает, слой с этим шрифтом рисуется похожим, превью и рендер совпадают. ``--strict`` — падать.
``--offline`` — ничего не качать (только псевдонимы для отсутствующих).

Разработчик, пересборка индекса (нужен fontTools: проверка кириллицы и имён)::

    python -m pip install --target <tmp>/pylib fonttools
    python tools/fetch_fonts.py <пустой tmp-каталог> --resolve --pylib <tmp>/pylib

``--resolve`` спрашивает у Google Fonts CSS API статические TTF нужных насыщенностей, качает их,
проверяет кириллицу (А–я, Ё, ё — обязательно; покрытие блока U+0400–U+045F пишется в индекс), берёт
копирайт из ``OFL.txt`` в google/fonts (нет OFL.txt в ``ofl/`` — семейство не OFL, выкидывается)
и переписывает ``url``/``sha256``/``bytes``/``ass_name`` в каталоге. Комплектные семейства — sha256 файлов
из ``vendor/fonts``, копирайт из ``vendor/fonts/LICENSES.md``. Заодно пишет ``vendor/fonts/.gitignore``
(скачанное локально не коммитится) и ``docs/NOTICE-fonts.md`` (только его — ``--notice``, без сети).
Новое семейство — дописать в каталог ``family``/``category``/``tags``/``hint``/``fallback``/``weights``
и прогнать ``--resolve``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "app" / "font_catalog.json"
VENDOR = ROOT / "vendor" / "fonts"
REGISTRY = "catalog-fonts.json"
LICENSES = "catalog-LICENSES.md"

# Коммит google/fonts, как в tools/build_fonts.py; семейства новее него — с main на момент пересборки.
GF_SHA = "47d54ca1ebb14fd864695f1d39dc734f39017c33"
CSS_API = "https://fonts.googleapis.com/css2"
# Простой агент без поддержки woff2/unicode-range — Google отдаёт один полный TTF на насыщенность.
UA = "Wget/1.21 (font-catalog)"
FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")
URL_RE = re.compile(r"^https://fonts\.gstatic\.com/s/[a-z0-9]+/v\d+/[A-Za-z0-9_-]+\.ttf$")
RUSSIAN = [*range(0x410, 0x450), 0x401, 0x451]
CYRILLIC_BLOCK = range(0x400, 0x460)

WEIGHT_NAMES = {
    100: ("Thin", "Тонкий"), 200: ("ExtraLight", "Сверхсветлый"), 300: ("Light", "Светлый"),
    400: ("Regular", "Обычный"), 500: ("Medium", "Средний"), 600: ("SemiBold", "Полужирный"),
    700: ("Bold", "Жирный"), 800: ("ExtraBold", "Сверхжирный"), 900: ("Black", "Чёрный"),
}
CATEGORIES = [
    {"id": "sans", "label": "Гротески"},
    {"id": "display", "label": "Акцидентные"},
    {"id": "meme", "label": "Мемы и «Impact»"},
    {"id": "condensed", "label": "Узкие"},
    {"id": "rounded", "label": "Округлые"},
    {"id": "handwritten", "label": "Рукописные"},
    {"id": "serif", "label": "С засечками"},
    {"id": "mono", "label": "Моноширинные"},
    {"id": "pixel", "label": "Пиксельные"},
]


def log(msg: str) -> None:
    print(f"[fonts] {msg}", flush=True)


def _get(url: str, timeout: int = 60, tries: int = 3) -> bytes:
    last: Exception | None = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - https из каталога
                return resp.read()
        except urllib.error.HTTPError as exc:
            if 400 <= exc.code < 500:
                raise
            last = exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = exc
        time.sleep(1.5 * (attempt + 1))
    raise last or OSError(url)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_catalog(path: Path = CATALOG) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def stem(family: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", family)


def file_name(family: str, weight: int, style: str = "normal") -> str:
    return f"{stem(family)}-{WEIGHT_NAMES[weight][0]}{'Italic' if style == 'italic' else ''}.ttf"


def registry_entry(fam: dict, file: str, weight: int, style: str = "normal", alias_of: str | None = None) -> dict:
    entry = {
        "family": fam["family"], "file": file, "weight": weight, "style": style, "cyrillic": True,
        "tags": list(fam.get("tags") or []), "label": f"{fam['family']} · {WEIGHT_NAMES.get(weight, ('', str(weight)))[1]}",
        "hint": fam.get("hint") or "", "category": fam.get("category") or "", "catalog": True,
    }
    if alias_of:
        entry["alias_of"] = alias_of
        entry["hint"] = f"не скачан — рисуется {alias_of}"
    return entry


# --------------------------------------------------------------------------- #
# Сборка образа: скачать, сверить, записать реестр
# --------------------------------------------------------------------------- #


def _install_file(dest: Path, item: dict, offline: bool) -> str:
    """'have' — уже был, 'got' — скачан, иначе текст ошибки."""
    file, url, want = item["file"], item.get("url") or "", item.get("sha256") or ""
    if not FILE_RE.match(file) or not URL_RE.match(url) or not re.fullmatch(r"[0-9a-f]{64}", want):
        return f"{file}: плохая запись каталога"
    path = dest / file
    if path.is_file() and sha256(path.read_bytes()) == want:
        return "have"
    if offline:
        return f"{file}: нет файла (--offline)"
    try:
        data = _get(url)
    except Exception as exc:  # noqa: BLE001 - любая сетевая беда = псевдоним
        return f"{file}: {exc}"
    if sha256(data) != want:
        return f"{file}: sha256 не сходится ({sha256(data)[:12]}…)"
    tmp = path.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(path)
    return "got"


def install(dest: Path, catalog: dict, *, offline: bool = False, strict: bool = False, workers: int = 6) -> int:
    dest.mkdir(parents=True, exist_ok=True)
    try:
        bundled_reg = json.loads((dest / "fonts.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        bundled_reg = []
    by_family: dict[str, list[dict]] = {}
    for f in bundled_reg if isinstance(bundled_reg, list) else []:
        if isinstance(f, dict) and f.get("family") and (dest / str(f.get("file") or "")).is_file():
            by_family.setdefault(str(f["family"]), []).append(f)

    todo = [(fam, item) for fam in catalog["families"] if not fam.get("bundled") for item in fam.get("files") or []]
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        results = list(pool.map(lambda pair: _install_file(dest, pair[1], offline), todo))

    entries: list[dict] = []
    failed: list[str] = []
    got = have = 0
    ok_files: dict[str, list[dict]] = {}
    for (fam, item), res in zip(todo, results):
        if res == "got":
            got += 1
        elif res == "have":
            have += 1
        else:
            log(f"!! {fam['family']}: {res}")
            continue
        ok_files.setdefault(fam["family"], []).append(item)

    licenses: list[dict] = []
    for fam in catalog["families"]:
        if fam.get("bundled"):
            continue
        files = ok_files.get(fam["family"]) or []
        if files:
            entries += [registry_entry(fam, i["file"], int(i["weight"]), i.get("style") or "normal") for i in files]
            licenses.append(fam)
            continue
        failed.append(fam["family"])
        fallback = by_family.get(str(fam.get("fallback") or "")) or by_family.get("Montserrat") or []
        for f in fallback:
            entries.append(registry_entry(fam, str(f["file"]), int(f.get("weight") or 400), str(f.get("style") or "normal"),
                                          alias_of=str(f["family"])))

    body = ",\n".join(" " + json.dumps(e, ensure_ascii=False) for e in entries)
    (dest / REGISTRY).write_text("[\n" + body + "\n]\n" if entries else "[]\n", encoding="utf-8", newline="\n")
    _write_licenses(dest / LICENSES, licenses)
    families = len({e["family"] for e in entries if not e.get("alias_of")})
    log(f"каталог: {families} семейств, файлов скачано {got}, уже было {have}; псевдонимы: {', '.join(failed) or 'нет'}")
    return 1 if (strict and failed) else 0


def _write_licenses(path: Path, families: list[dict]) -> None:
    lines = [
        "# Шрифты каталога (app/font_catalog.json) — лицензии",
        "",
        "Все — SIL Open Font License 1.1, текст — `OFL.txt` рядом. Файлы — статические TTF Google Fonts",
        "без изменений (sha256 в каталоге). Полный список с комплектом — docs/NOTICE-fonts.md.",
        "",
        "| Семейство | Copyright | Источник |",
        "|---|---|---|",
    ]
    lines += [f"| {f['family']} | {f.get('copyright') or ''} | {f.get('source') or ''} |" for f in families]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


# --------------------------------------------------------------------------- #
# Разработчик: пересобрать индекс
# --------------------------------------------------------------------------- #


def _css_faces(family: str, weights: list[int]) -> dict[int, str]:
    """{weight: url} статических TTF из CSS API. Нет какой-то насыщенности — спрашиваем по одной."""
    def ask(ws: list[int]) -> dict[int, str]:
        spec = quote(family).replace("%20", "+")
        if ws != [400]:
            spec += ":wght@" + ";".join(str(w) for w in ws)
        css = _get(f"{CSS_API}?family={spec}").decode("utf-8")
        out: dict[int, str] = {}
        for block in re.findall(r"@font-face\s*{(.*?)}", css, re.S):
            if "font-style: normal" not in block:
                continue
            w = re.search(r"font-weight:\s*(\d+)", block)
            u = re.search(r"url\((https://fonts\.gstatic\.com/[^)]+\.ttf)\)", block)
            if w and u:
                out[int(w.group(1))] = u.group(1)
        return out

    try:
        return ask(weights)
    except urllib.error.HTTPError:
        out: dict[int, str] = {}
        for w in weights:
            try:
                out.update(ask([w]))
            except urllib.error.HTTPError:
                log(f"   {family}: нет насыщенности {w}")
        return out


def _gf_license(family: str) -> tuple[str, str] | None:
    """(copyright, url OFL.txt) из google/fonts/ofl/<dir>; нет — None (семейство не OFL)."""
    d = re.sub(r"[^a-z0-9]", "", family.lower())
    for ref in (GF_SHA, "main"):
        url = f"https://raw.githubusercontent.com/google/fonts/{ref}/ofl/{d}/OFL.txt"
        try:
            text = _get(url).decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
        except urllib.error.HTTPError:
            continue
        head = text.strip().split("\n\n", 1)[0]
        return " ".join(head.split()), f"https://github.com/google/fonts/blob/{ref}/ofl/{d}/OFL.txt"
    return None


def _bundled_licenses() -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    try:
        text = (VENDOR / "LICENSES.md").read_text(encoding="utf-8")
    except OSError:
        return out
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 3 and cells[2].startswith("https://"):
            out[cells[0]] = (cells[1], cells[2])
    return out


def resolve(cache: Path, catalog_path: Path, pylib: str = "") -> int:
    if pylib:
        sys.path.insert(0, pylib)
    from fontTools.ttLib import TTFont

    catalog = load_catalog(catalog_path)
    cache.mkdir(parents=True, exist_ok=True)
    vendor_reg = json.loads((VENDOR / "fonts.json").read_text(encoding="utf-8"))
    bundled_lic = _bundled_licenses()
    kept: list[dict] = []
    for fam in catalog["families"]:
        name = fam["family"]
        fam.update({"styles": ["normal"], "cyrillic": True, "license": "OFL-1.1"})
        if fam.get("bundled"):
            files = [f for f in vendor_reg if f.get("family") == name]
            if not files:
                log(f"!! {name}: нет в vendor/fonts — выкидываю")
                continue
            fam["files"] = [{"file": f["file"], "weight": f["weight"], "style": f.get("style") or "normal",
                             "ass_name": _legacy_family(TTFont(VENDOR / f["file"], lazy=True)), "url": None,
                             "sha256": sha256((VENDOR / f["file"]).read_bytes()),
                             "bytes": (VENDOR / f["file"]).stat().st_size} for f in files]
            fam["weights"] = sorted({f["weight"] for f in files})
            cr, src = bundled_lic.get(name, ("", ""))
            fam["copyright"] = cr
            fam["license_url"] = "vendor/fonts/OFL.txt"
            fam["source"] = src
            fam["cyrillic_block"] = _block_coverage(TTFont(VENDOR / files[0]["file"], lazy=True))
            kept.append(fam)
            continue
        lic = _gf_license(name)
        if not lic:
            log(f"!! {name}: нет OFL.txt в google/fonts/ofl — выкидываю")
            continue
        faces = _css_faces(name, list(fam.get("weights") or [400]))
        files = []
        bad = ""
        for weight, url in sorted(faces.items()):
            data = _get(url)
            path = cache / file_name(name, weight)
            path.write_bytes(data)
            font = TTFont(path, lazy=True)
            cmap = font.getBestCmap() or {}
            missing = [c for c in RUSSIAN if c not in cmap]
            if missing:
                bad = f"нет кириллицы ({len(missing)} букв)"
                break
            fam_name = _legacy_family(font)
            log(f"   {name} {weight}: {len(data) // 1024} КБ, name1={fam_name!r} wght={font['OS/2'].usWeightClass}")
            files.append({"file": path.name, "weight": weight, "style": "normal", "ass_name": fam_name, "url": url,
                          "sha256": sha256(data), "bytes": len(data)})
            fam["cyrillic_block"] = _block_coverage(font)
        if bad or not files:
            log(f"!! {name}: {bad or 'Google Fonts не отдал файлов'} — выкидываю")
            continue
        fam["files"] = files
        fam["weights"] = [f["weight"] for f in files]
        fam["copyright"], fam["license_url"] = lic
        fam["source"] = f"https://fonts.google.com/specimen/{quote(name).replace('%20', '+')}"
        kept.append(fam)
        log(f"ok {name}: {fam['weights']}, кириллица блока {fam['cyrillic_block']:.0%}")

    order = ("family", "category", "tags", "hint", "weights", "styles", "cyrillic", "cyrillic_block", "license",
             "copyright", "source", "license_url", "fallback", "bundled", "files")
    out = {
        "version": 1,
        "about": "Каталог шрифтов моушн-текста, субтитров и шаблонов: OFL-1.1, полная кириллица. "
                 "bundled — лежит в vendor/fonts; остальные качает tools/fetch_fonts.py при сборке образа.",
        "sample": "Съешь же ещё этих мягких французских булок",
        "categories": CATEGORIES,
        "families": [{k: fam[k] for k in order if k in fam} for fam in kept],
    }
    known = {f["family"] for f in kept}
    for fam in out["families"]:
        if fam.get("fallback") and fam["fallback"] not in known:
            log(f"!! {fam['family']}: fallback {fam['fallback']} не в каталоге")
    catalog_path.write_text(dump_catalog(out), encoding="utf-8", newline="\n")
    # Локально каталог можно скачать прямо в vendor/fonts — эти файлы не коммитятся (в образе их качает сборка).
    ignore = ["# Шрифты каталога (app/font_catalog.json), скачанные tools/fetch_fonts.py, — не коммитятся.",
              "# Файл пишет tools/fetch_fonts.py --resolve.", f"/{REGISTRY}", f"/{LICENSES}", "/*.part",
              *(f"/{f['file']}" for fam in kept if not fam.get("bundled") for f in fam["files"])]
    (VENDOR / ".gitignore").write_text("\n".join(ignore) + "\n", encoding="utf-8", newline="\n")
    write_notice(out)
    log(f"каталог: {len(kept)} семейств -> {catalog_path}")
    return 0


NOTICE = ROOT / "docs" / "NOTICE-fonts.md"


def write_notice(catalog: dict, path: Path = NOTICE) -> None:
    """docs/NOTICE-fonts.md — лицензии всех шрифтов каталога (пишется из app/font_catalog.json)."""
    labels = {c["id"]: c["label"] for c in catalog.get("categories") or []}
    fams = catalog["families"]
    lines = [
        "# Шрифты — лицензии (NOTICE)",
        "",
        "Файл собирается из `app/font_catalog.json` командой `python tools/fetch_fonts.py <tmp> --notice`",
        "(и заново при `--resolve`) — руками не править.",
        "",
        f"Все {len(fams)} семейств каталога распространяются по **SIL Open Font License 1.1** (OFL-1.1,",
        "https://openfontlicense.org; текст — `vendor/fonts/OFL.txt`, он же кладётся рядом со шрифтами в образе).",
        "",
        "Что это значит для сервиса:",
        "",
        "- шрифты можно встраивать в приложение и распространять вместе с ним (образ Docker);",
        "- готовые ролики, обложки и субтитры, нарисованные этими шрифтами, под OFL не попадают —",
        "  указывать шрифт или автора в видео не нужно;",
        "- продавать сами файлы шрифтов отдельно нельзя; изменённый шрифт с Reserved Font Name нельзя",
        "  выпускать под тем же именем (мы такие не меняем, только переименовываем файлы).",
        "",
        "Откуда файлы:",
        "",
        "- **в репозитории** (`vendor/fonts`, отметка «комплект») — собраны `tools/build_fonts.py` из google/fonts,",
        "  подробности о модификациях (разрезка вариативных на статику, прореживание CJK) — `vendor/fonts/LICENSES.md`;",
        "- **каталог** — статические TTF Google Fonts без изменений, качаются при сборке образа",
        "  (`tools/fetch_fonts.py`, ссылка с версией шрифта + sha256 в `app/font_catalog.json`); в образе рядом",
        "  лежит `catalog-LICENSES.md` с копирайтами скачанного.",
        "",
        "| Семейство | Категория | Откуда | Copyright | Источник |",
        "|---|---|---|---|---|",
    ]
    for f in fams:
        where = "комплект" if f.get("bundled") else "каталог"
        lines.append(f"| {f['family']} | {labels.get(f.get('category'), f.get('category') or '')} | {where} | "
                     f"{(f.get('copyright') or '').replace('|', '/')} | {f.get('source') or ''} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def dump_catalog(out: dict) -> str:
    """JSON каталога: поле семейства — строка, файл — строка (диф читается глазами)."""
    one = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
    lines = ["{"]
    for key in ("version", "about", "sample", "categories"):
        lines.append(f" {one(key)}: {one(out[key])},")
    lines.append(' "families": [')
    for i, fam in enumerate(out["families"]):
        lines.append("  {")
        keys = list(fam)
        for k in keys:
            if k == "files":
                lines.append('   "files": [')
                lines.append(",\n".join(f"    {one(f)}" for f in fam["files"]))
                lines.append("   ]" + ("," if k != keys[-1] else ""))
            else:
                lines.append(f"   {one(k)}: {one(fam[k])}" + ("," if k != keys[-1] else ""))
        lines.append("  }" + ("," if i < len(out["families"]) - 1 else ""))
    lines += [" ]", "}"]
    text = "\n".join(lines) + "\n"
    assert json.loads(text) == out
    return text


def _legacy_family(font) -> str:
    """Имя семейства для libass: он ищет по nameID 1 (как GDI/VSFilter), а не по типографскому 16.
    У статики Google Fonts вне четвёрки Regular/Bold/Italic оно с насыщенностью: «Manrope ExtraBold»."""
    return str(font["name"].getName(1, 3, 1, 0x409) or font["name"].getName(1, 1, 0, 0) or "")


def _block_coverage(font) -> float:
    cmap = font.getBestCmap() or {}
    return round(sum(1 for c in CYRILLIC_BLOCK if c in cmap) / len(CYRILLIC_BLOCK), 3)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("dest", help="каталог шрифтов (в образе /app/vendor/fonts); для --resolve — пустой tmp-каталог")
    ap.add_argument("--catalog", default=str(CATALOG))
    ap.add_argument("--offline", action="store_true", help="ничего не качать")
    ap.add_argument("--strict", action="store_true", help="падать, если семейство не скачалось")
    ap.add_argument("--resolve", action="store_true", help="разработчик: пересобрать url/sha256 каталога")
    ap.add_argument("--pylib", default="", help="каталог с fontTools (для --resolve)")
    ap.add_argument("--notice", action="store_true", help="только переписать docs/NOTICE-fonts.md из каталога")
    args = ap.parse_args()
    if args.notice:
        write_notice(load_catalog(Path(args.catalog)))
        return 0
    if args.resolve:
        return resolve(Path(args.dest), Path(args.catalog), args.pylib)
    return install(Path(args.dest), load_catalog(Path(args.catalog)), offline=args.offline, strict=args.strict)


if __name__ == "__main__":
    raise SystemExit(main())
