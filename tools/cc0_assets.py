"""CC0-ассеты Poly Haven и ambientCG для 3D-движка сцен (node/scene3d): HDRI, PBR-текстуры, модели glTF.

Качает выбранные ассеты через официальные открытые API (без аккаунта):
  * Poly Haven — https://api.polyhaven.com (``/info/<id>``, ``/files/<id>``), лицензия CC0 у всех ассетов;
  * ambientCG — https://ambientcg.com/api/v2/full_json, лицензия CC0 у всех ассетов.

Куда: ``DATA_DIR/runtime/cc0/<источник>/<id>/`` — у владельца ``D:\\vvf-data\\runtime\\cc0`` (в контейнере
``/data/runtime/cc0``, тот же bind-mount, что у библиотеки моделей models3d), рядом с файлами — ``manifest.json``
ассета (источник, страница, лицензия, автор, разрешение, файлы, размеры), в корне — ``index.json`` (список всех).
Сцена ссылается на ассет как ``cc0:polyhaven/<id>`` / ``cc0:ambientcg/<id>`` (docs/3d/models.md, раздел CC0).

Разрешения по умолчанию маленькие: HDRI 1k и 2k (1k — свет и отражения, 2k — если HDRI виден фоном), текстуры 1k
JPG, модели glTF с текстурами 1k. Повторный запуск докачивает только недостающее (``--force`` — заново).

    python tools/cc0_assets.py                     # первая партия (BATCH1), ≤ --budget-mb
    python tools/cc0_assets.py --list              # что в партии и что уже скачано
    python tools/cc0_assets.py --only Bricks075A,brown_photostudio_02
    python tools/cc0_assets.py --add polyhaven:model:wooden_stool_02   # что-то вне партии
    python tools/cc0_assets.py --dry-run           # только размеры

Файлы из сети — данные (картинки, .hdr, .gltf/.bin): из архивов ambientCG берутся только карты по точному имени,
пути glTF-вложений проверяются (без «..» и абсолютных путей).
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import io
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

UA = "vvf-cc0-fetch/1.0 (scene3d asset cache)"
PH_API = "https://api.polyhaven.com"
ACG_API = "https://ambientcg.com/api/v2/full_json"
LICENSE = "CC0-1.0"
LICENSE_URL = "https://creativecommons.org/publicdomain/zero/1.0/"
SOURCES = ("polyhaven", "ambientcg")
KINDS = ("hdri", "texture", "model")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")

# Первая партия: интерьеры (офис, кухня, студия, ночь, кафе), ночная улица; дерево, кирпич, плитка, бетон, ткань,
# металл, штукатурка; вещи для стола и кухни. tile — размер тайла текстуры в метрах, если в API его нет.
BATCH1: list[dict[str, Any]] = [
    # --- HDRI (Poly Haven) ---
    {"source": "polyhaven", "kind": "hdri", "id": "brown_photostudio_02", "tags": ["studio", "kitchen", "warm", "day"]},
    {"source": "polyhaven", "kind": "hdri", "id": "studio_small_09", "tags": ["studio", "neutral"]},
    {"source": "polyhaven", "kind": "hdri", "id": "poly_haven_studio", "tags": ["office", "day", "window"]},
    {"source": "polyhaven", "kind": "hdri", "id": "small_empty_room_3", "tags": ["office", "room", "led"]},
    {"source": "polyhaven", "kind": "hdri", "id": "kiara_interior", "tags": ["kitchen", "evening", "warm"]},
    {"source": "polyhaven", "kind": "hdri", "id": "comfy_cafe", "tags": ["cafe", "night", "warm"]},
    {"source": "polyhaven", "kind": "hdri", "id": "fireplace", "tags": ["room", "night", "cozy"]},
    {"source": "polyhaven", "kind": "hdri", "id": "cobblestone_street_night", "tags": ["street", "night", "city"]},
    {"source": "polyhaven", "kind": "hdri", "id": "hansaplatz", "tags": ["street", "night", "city"]},
    # --- PBR-текстуры (ambientCG, 1K-JPG) ---
    {"source": "ambientcg", "kind": "texture", "id": "WoodFloor051", "tags": ["wood", "floor", "parquet"]},
    {"source": "ambientcg", "kind": "texture", "id": "WoodFloor043", "tags": ["wood", "floor", "planks"]},
    {"source": "ambientcg", "kind": "texture", "id": "Wood092", "tags": ["wood", "furniture"], "tile": 0.8},
    {"source": "ambientcg", "kind": "texture", "id": "Bricks075A", "tags": ["brick", "wall"]},
    {"source": "ambientcg", "kind": "texture", "id": "Tiles107", "tags": ["tile", "kitchen", "bathroom"]},
    {"source": "ambientcg", "kind": "texture", "id": "Tiles141", "tags": ["tile", "floor"]},
    {"source": "ambientcg", "kind": "texture", "id": "Concrete034", "tags": ["concrete", "wall"]},
    {"source": "ambientcg", "kind": "texture", "id": "Fabric061", "tags": ["fabric", "sofa"]},
    {"source": "ambientcg", "kind": "texture", "id": "Carpet016", "tags": ["fabric", "carpet", "floor"]},
    {"source": "ambientcg", "kind": "texture", "id": "Metal032", "tags": ["metal"], "tile": 1.0},
    {"source": "ambientcg", "kind": "texture", "id": "Metal049A", "tags": ["metal", "painted"], "tile": 1.0},
    {"source": "ambientcg", "kind": "texture", "id": "PaintedPlaster017", "tags": ["plaster", "wall"], "tile": 2.0},
    {"source": "ambientcg", "kind": "texture", "id": "Marble012", "tags": ["marble", "kitchen", "counter"], "tile": 1.0},
    # --- модели (Poly Haven, glTF 1k) ---
    {"source": "polyhaven", "kind": "model", "id": "WoodenChair_01", "tags": ["chair", "kitchen"]},
    {"source": "polyhaven", "kind": "model", "id": "painted_wooden_chair_01", "tags": ["chair", "kitchen"]},
    {"source": "polyhaven", "kind": "model", "id": "modern_arm_chair_01", "tags": ["chair", "office"]},
    {"source": "polyhaven", "kind": "model", "id": "metal_office_desk", "tags": ["table", "desk", "office"]},
    {"source": "polyhaven", "kind": "model", "id": "WoodenTable_01", "tags": ["table", "desk"]},
    {"source": "polyhaven", "kind": "model", "id": "round_wooden_table_01", "tags": ["table", "kitchen"]},
    {"source": "polyhaven", "kind": "model", "id": "potted_plant_04", "tags": ["plant", "desk"]},
    {"source": "polyhaven", "kind": "model", "id": "potted_plant_02", "tags": ["plant", "floor"]},
    {"source": "polyhaven", "kind": "model", "id": "desk_lamp_arm_01", "tags": ["lamp", "desk"]},
    {"source": "polyhaven", "kind": "model", "id": "modern_ceiling_lamp_01", "tags": ["lamp", "ceiling"]},
    {"source": "polyhaven", "kind": "model", "id": "classic_laptop", "tags": ["laptop", "computer", "office"]},
    {"source": "polyhaven", "kind": "model", "id": "Television_01", "tags": ["tv", "monitor"]},
    {"source": "polyhaven", "kind": "model", "id": "tea_set_01", "tags": ["cup", "mug", "kitchen"]},
    {"source": "polyhaven", "kind": "model", "id": "pot_enamel_01", "tags": ["pot", "kitchen"]},
    {"source": "polyhaven", "kind": "model", "id": "wooden_cutting_board", "tags": ["kitchen"]},
    {"source": "polyhaven", "kind": "model", "id": "electric_stove", "tags": ["kitchen", "stove"]},
    {"source": "polyhaven", "kind": "model", "id": "wall_clock", "tags": ["clock", "wall"]},
    {"source": "polyhaven", "kind": "model", "id": "Shelf_01", "tags": ["shelf", "wall"]},
]

# Карты текстур: имя в источнике → наше. ambientCG: <id>_1K-JPG_<Карта>.jpg; Poly Haven: ключ /files.
ACG_MAPS = {"Color": "color", "NormalGL": "normal", "Roughness": "roughness", "AmbientOcclusion": "ao",
            "Metalness": "metalness", "Opacity": "opacity"}
PH_MAPS = {"diffuse": "color", "diff": "color", "nor_gl": "normal", "rough": "roughness", "ao": "ao",
           "metal": "metalness", "opacity": "opacity"}


# --------------------------------------------------------------------------- #
# Чистые помощники (тесты: tests/test_cc0_assets.py)
# --------------------------------------------------------------------------- #


def default_root() -> Path:
    """Куда класть: SCENE3D_CC0_DIR; у владельца — D:/vvf-data/runtime/cc0; иначе runtime_dir сервиса/cc0."""
    env = os.environ.get("SCENE3D_CC0_DIR")
    if env:
        return Path(env)
    owner = Path("D:/vvf-data/runtime")
    if owner.is_dir():
        return owner / "cc0"
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from app.cc0_assets import cc0_dir

    return cc0_dir()


def safe_rel(path: str) -> str | None:
    """Относительный путь вложения glTF без выхода из каталога ассета, иначе None."""
    p = str(path).replace("\\", "/")
    if not p or p.startswith("/") or ":" in p or "\0" in p:
        return None
    parts = p.split("/")
    if any(x in ("", ".", "..") for x in parts) or not all(re.fullmatch(r"[A-Za-z0-9_.-]+", x) for x in parts):
        return None
    return p


def acg_map_name(member: str, asset_id: str, res: str = "1K") -> str | None:
    """Имя карты ambientCG из члена архива (``Bricks075A_1K-JPG_Color.jpg`` → ``color``), остальное — None."""
    m = re.fullmatch(re.escape(asset_id) + r"_" + re.escape(res) + r"-JPG_([A-Za-z]+)\.jpg", Path(member).name)
    return ACG_MAPS.get(m.group(1)) if m else None


def ph_map_name(key: str) -> str | None:
    return PH_MAPS.get(key.lower())


def ref_of(source: str, asset_id: str) -> str:
    return f"cc0:{source}/{asset_id}"


def parse_entry(text: str) -> dict:
    """``polyhaven:model:wooden_stool_02`` → элемент партии."""
    parts = text.split(":")
    if len(parts) != 3 or parts[0] not in SOURCES or parts[1] not in KINDS or not ID_RE.match(parts[2]):
        raise ValueError(f"--add: «источник:вид:id» (источник {'|'.join(SOURCES)}, вид {'|'.join(KINDS)}), а не {text!r}")
    return {"source": parts[0], "kind": parts[1], "id": parts[2], "tags": []}


# --------------------------------------------------------------------------- #
# Сеть
# --------------------------------------------------------------------------- #


#: Прокси для файлов (--proxy или CC0_PROXY_URL / DOWNLOAD_PROXY_URL): у провайдера владельца CDN обоих сайтов
#: (dl.polyhaven.org, acg-download…) режется до ~1 КБ/с, API — нет (29.11). None — напрямую.
_OPENER: urllib.request.OpenerDirector | None = None


def set_proxy(url: str | None) -> None:
    global _OPENER
    _OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({"http": url, "https": url})) if url else None


def _get(url: str, timeout: float = 60, tries: int = 3) -> bytes:
    last: Exception | None = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with (_OPENER.open(req, timeout=timeout) if _OPENER else urllib.request.urlopen(req, timeout=timeout)) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last = exc
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"не скачалось {url}: {last}")


def _json(url: str) -> Any:
    return json.loads(_get(url, timeout=30).decode("utf-8"))


# --------------------------------------------------------------------------- #
# План ассета: что качать и куда (сначала план — размеры, потом загрузка)
# --------------------------------------------------------------------------- #


def plan_polyhaven(item: dict, res: dict) -> dict:
    aid, kind = item["id"], item["kind"]
    info = _json(f"{PH_API}/info/{aid}")
    files = _json(f"{PH_API}/files/{aid}")
    want_type = {"hdri": 0, "texture": 1, "model": 2}[kind]
    if info.get("type") != want_type:
        raise RuntimeError(f"{aid}: на Poly Haven это не {kind} (type {info.get('type')})")
    downloads: list[dict] = []  # {url, size, md5, path}
    meta: dict[str, Any] = {}
    if kind == "hdri":
        meta["hdri"] = {}
        for r in res["hdri"]:
            f = (files.get("hdri") or {}).get(r, {}).get("hdr")
            if not f:
                continue
            name = f"{aid}_{r}.hdr"
            downloads.append({"url": f["url"], "size": f.get("size", 0), "md5": f.get("md5"), "path": name})
            meta["hdri"][r] = name
        if not meta["hdri"]:
            raise RuntimeError(f"{aid}: нет HDR {res['hdri']}")
    elif kind == "texture":
        meta["maps"] = {}
        r = res["texture"]
        for key, by_res in files.items():
            ours = ph_map_name(key)
            f = (by_res or {}).get(r, {}).get("jpg") if isinstance(by_res, dict) else None
            if not ours or not f or ours in meta["maps"]:
                continue
            downloads.append({"url": f["url"], "size": f.get("size", 0), "md5": f.get("md5"), "path": f"{ours}.jpg"})
            meta["maps"][ours] = f"{ours}.jpg"
        dims = info.get("dimensions")  # мм [w, h]
        if isinstance(dims, list) and len(dims) == 2 and all(isinstance(x, (int, float)) and x > 0 for x in dims):
            meta["tile"] = [round(dims[0] / 1000, 3), round(dims[1] / 1000, 3)]
    else:
        r = res["model"]
        g = (files.get("gltf") or {}).get(r, {}).get("gltf")
        if not g:
            raise RuntimeError(f"{aid}: нет glTF {r}")
        main = f"{aid}.gltf"
        downloads.append({"url": g["url"], "size": g.get("size", 0), "md5": g.get("md5"), "path": main})
        for rel, f in (g.get("include") or {}).items():
            safe = safe_rel(rel)
            if not safe:
                raise RuntimeError(f"{aid}: подозрительный путь вложения {rel!r}")
            downloads.append({"url": f["url"], "size": f.get("size", 0), "md5": f.get("md5"), "path": safe})
        meta["model"] = main
        if info.get("polycount"):
            meta["polycount"] = info["polycount"]
    authors = info.get("authors") or {}
    return {
        **item, "ref": ref_of("polyhaven", aid), "title": info.get("name") or aid,
        "author": ", ".join(authors) if isinstance(authors, dict) else str(authors),
        "page": f"https://polyhaven.com/a/{aid}", "api": f"{PH_API}/files/{aid}",
        "resolution": ",".join(res["hdri"]) if kind == "hdri" else res[kind],
        "source_tags": (info.get("tags") or [])[:12], "categories": info.get("categories") or [],
        "downloads": downloads, "meta": meta,
    }


def plan_ambientcg(item: dict, res: dict) -> dict:
    aid, kind = item["id"], item["kind"]
    if kind != "texture":
        raise RuntimeError(f"{aid}: из ambientCG берём только текстуры")
    data = _json(f"{ACG_API}?id={aid}&include=downloadData,displayData,dimensionsData,tagData")
    found = [a for a in data.get("foundAssets") or [] if a.get("assetId") == aid]
    if not found:
        raise RuntimeError(f"{aid}: нет на ambientCG")
    a = found[0]
    attr = f"{res['texture'].upper()}-JPG"
    zips = (((a.get("downloadFolders") or {}).get("default") or {}).get("downloadFiletypeCategories") or {}).get("zip") or {}
    dl = next((d for d in zips.get("downloads") or [] if d.get("attribute") == attr), None)
    if not dl:
        raise RuntimeError(f"{aid}: нет архива {attr}")
    meta: dict[str, Any] = {"maps": {}, "zip": {"url": dl["downloadLink"], "attr": attr}}
    dx, dy = a.get("dimensionX") or 0, a.get("dimensionY") or 0  # см
    if dx and dy:
        meta["tile"] = [round(dx / 100, 3), round(dy / 100, 3)]
    elif item.get("tile"):
        meta["tile"] = [float(item["tile"]), float(item["tile"])]
    return {
        **item, "ref": ref_of("ambientcg", aid), "title": a.get("displayName") or aid,
        "author": "ambientCG (Lennart Demes)", "page": a.get("shortLink") or f"https://ambientcg.com/a/{aid}",
        "api": f"{ACG_API}?id={aid}", "resolution": res["texture"], "source_tags": (a.get("tags") or [])[:12],
        "categories": [a.get("displayCategory")] if a.get("displayCategory") else [],
        "downloads": [{"url": dl["downloadLink"], "size": dl.get("size", 0), "zip": True, "path": None}],
        "meta": meta,
    }


def plan(item: dict, res: dict) -> dict:
    return plan_polyhaven(item, res) if item["source"] == "polyhaven" else plan_ambientcg(item, res)


# --------------------------------------------------------------------------- #
# Загрузка
# --------------------------------------------------------------------------- #


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    tmp.replace(path)


def fetch(p: dict, root: Path) -> dict:
    """Скачать ассет по плану в root/<источник>/<id>/ и записать manifest.json. Возвращает манифест."""
    d = root / p["source"] / p["id"]
    work = d.with_name(d.name + ".tmp")
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    files: dict[str, int] = {}
    meta = json.loads(json.dumps(p["meta"]))
    for dl in p["downloads"]:
        data = _get(dl["url"], timeout=180)
        if dl.get("zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for member in z.namelist():
                    ours = acg_map_name(member, p["id"], p["resolution"].upper())
                    if not ours or ours in meta["maps"]:
                        continue
                    blob = z.read(member)
                    _write(work / f"{ours}.jpg", blob)
                    meta["maps"][ours] = f"{ours}.jpg"
                    files[f"{ours}.jpg"] = len(blob)
            if "color" not in meta["maps"]:
                raise RuntimeError(f"{p['id']}: в архиве нет карты Color")
            continue
        if dl.get("md5") and hashlib.md5(data).hexdigest() != dl["md5"]:
            raise RuntimeError(f"{p['id']}: md5 не сошёлся у {dl['path']}")
        _write(work / dl["path"], data)
        files[dl["path"]] = len(data)
    meta.pop("zip", None)
    man = {
        "version": 1, "ref": p["ref"], "source": p["source"], "id": p["id"], "kind": p["kind"], "title": p["title"],
        "license": LICENSE, "license_url": LICENSE_URL, "author": p["author"], "page": p["page"], "api": p["api"],
        "resolution": p["resolution"], "tags": sorted(set(p.get("tags") or [])), "source_tags": p.get("source_tags") or [],
        "categories": p.get("categories") or [], "fetched": _dt.date.today().isoformat(),
        "files": files, "bytes": sum(files.values()), **meta,
    }
    (work / "manifest.json").write_text(json.dumps(man, ensure_ascii=False, indent=1), "utf-8")
    if d.exists():
        shutil.rmtree(d)
    work.replace(d)
    return man


def have(root: Path, item: dict) -> dict | None:
    """Манифест уже скачанного ассета (и все его файлы на месте) или None."""
    path = root / item["source"] / item["id"] / "manifest.json"
    try:
        man = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    if any(not (path.parent / f).is_file() for f in man.get("files") or {}):
        return None
    return man


def write_index(root: Path) -> dict:
    """index.json — все ассеты каталога (по манифестам на диске)."""
    assets: dict[str, dict] = {}
    for src in SOURCES:
        for man_path in sorted((root / src).glob("*/manifest.json")):
            try:
                m = json.loads(man_path.read_text("utf-8"))
            except (OSError, ValueError):
                continue
            assets[m["ref"]] = {k: m.get(k) for k in ("kind", "title", "tags", "resolution", "bytes", "author", "page", "license")}
    idx = {"version": 1, "generated": _dt.date.today().isoformat(), "doc": "docs/3d/models.md#cc0", "assets": assets,
           "bytes": sum(int(a.get("bytes") or 0) for a in assets.values())}
    (root / "index.json").write_text(json.dumps(idx, ensure_ascii=False, indent=1), "utf-8")
    return idx


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="CC0-ассеты Poly Haven / ambientCG для node/scene3d")
    ap.add_argument("--root", help="каталог (по умолчанию SCENE3D_CC0_DIR или D:/vvf-data/runtime/cc0)")
    ap.add_argument("--only", help="id через запятую (из партии)")
    ap.add_argument("--add", action="append", default=[], help="источник:вид:id вне партии (можно несколько)")
    ap.add_argument("--hdri-res", default="1k,2k")
    ap.add_argument("--tex-res", default="1k")
    ap.add_argument("--model-res", default="1k")
    ap.add_argument("--budget-mb", type=float, default=1500)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--proxy", help="прокси для загрузки (по умолчанию CC0_PROXY_URL или DOWNLOAD_PROXY_URL)")
    args = ap.parse_args(argv)
    set_proxy(args.proxy or os.environ.get("CC0_PROXY_URL") or os.environ.get("DOWNLOAD_PROXY_URL") or None)
    root = Path(args.root) if args.root else default_root()
    items = list(BATCH1) + [parse_entry(x) for x in args.add]
    if args.only:
        want = {x.strip() for x in args.only.split(",") if x.strip()}
        items = [i for i in items if i["id"] in want]
    res = {"hdri": [r.strip() for r in args.hdri_res.split(",") if r.strip()], "texture": args.tex_res, "model": args.model_res}
    if args.list:
        for i in items:
            m = have(root, i)
            print(f"{'+' if m else '-'} {ref_of(i['source'], i['id']):45s} {i['kind']:8s} "
                  f"{(m or {}).get('bytes', 0) / 1e6:6.1f} MB  {', '.join(i.get('tags') or [])}")
        return 0
    root.mkdir(parents=True, exist_ok=True)
    todo = [i for i in items if args.force or not have(root, i)]
    plans, total, failed = [], 0, []
    for i in todo:
        try:
            p = plan(i, res)
        except Exception as exc:  # noqa: BLE001 - один битый ассет не валит партию
            failed.append((i["id"], str(exc)))
            print(f"! {i['id']}: {exc}", flush=True)
            continue
        size = sum(int(d.get("size") or 0) for d in p["downloads"])
        total += size
        plans.append((p, size))
        print(f"  план {p['ref']:45s} {size / 1e6:6.1f} MB", flush=True)
    have_bytes = sum(int((have(root, i) or {}).get("bytes") or 0) for i in items if i not in todo)
    print(f"к загрузке {len(plans)} ассетов, {total / 1e6:.1f} MB (уже есть {have_bytes / 1e6:.1f} MB)", flush=True)
    if (total + have_bytes) / 1e6 > args.budget_mb:
        print(f"больше бюджета {args.budget_mb:g} MB — уменьши партию или --budget-mb", file=sys.stderr)
        return 2
    if args.dry_run:
        return 0
    for p, size in plans:
        try:
            man = fetch(p, root)
            print(f"+ {man['ref']:45s} {man['bytes'] / 1e6:6.1f} MB", flush=True)
        except Exception as exc:  # noqa: BLE001
            failed.append((p["id"], str(exc)))
            print(f"! {p['id']}: {exc}", flush=True)
    idx = write_index(root)
    print(json.dumps({"root": str(root), "assets": len(idx["assets"]), "mb": round(idx["bytes"] / 1e6, 1),
                      "failed": failed}, ensure_ascii=False))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
