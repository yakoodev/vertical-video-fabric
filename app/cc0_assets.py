"""CC0-ассеты Poly Haven и ambientCG для движка сцен (docs/3d/models.md, раздел CC0).

Файлы — ``DATA_DIR/runtime/cc0/<источник>/<id>/`` с ``manifest.json`` (у владельца D:/vvf-data/runtime/cc0, в образе
/data/runtime/cc0 — bind-mount runtime, как у библиотеки models3d; наполняет ``tools/cc0_assets.py``). Ссылка в сцене —
``cc0:polyhaven/<id>`` или ``cc0:ambientcg/<id>``:

* ``environment.hdri`` — HDRI (свет, отражения, по просьбе фон);
* ``room.materials.{floor|walls|wall_back|…|ceiling}``, ``objects[].materials.<имя|*>``, ``objects[].params.surface`` —
  PBR-текстура (строка или ``{ref, tile, color, bump, normalToon, detail, rotation, uv}``);
* ``objects[].model`` — модель glTF.

Движок (``node/scene3d/src/cc0.ts``) разбирает ссылки так же. Здесь — проверка ссылок сцены до рендера и справка для
агента (``list_3d_presets category=cc0``). Плохая ссылка — ошибка; не скачанный ассет — предупреждение (движок оставит
свой материал / замену объекта).
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

#: Ссылка: «cc0:источник/id», id — латиница, цифры, «_» и «-» (как имена ассетов в API источников).
REF = re.compile(r"^cc0:(polyhaven|ambientcg)/([A-Za-z0-9_-]{1,80})$")
KINDS = ("hdri", "texture", "model")
ROOM_KEYS = re.compile(r"^(floor|ceiling|walls?|wall_(back|front|left|right))$")


def cc0_dir() -> Path:
    """Каталог ассетов: SCENE3D_CC0_DIR или runtime_dir/cc0 (как у render.mjs)."""
    env = os.environ.get("SCENE3D_CC0_DIR")
    if env:
        return Path(env)
    from app.settings import settings

    return Path(settings.runtime_dir) / "cc0"


def is_cc0_ref(ref: Any) -> bool:
    return isinstance(ref, str) and bool(REF.match(ref))


def parse_ref(ref: Any) -> tuple[str, str] | None:
    m = REF.match(ref) if isinstance(ref, str) else None
    return (m.group(1), m.group(2)) if m else None


def manifest(ref: str, root: Path | None = None) -> dict | None:
    """Манифест скачанного ассета или None (нет каталога/файла, битый JSON, не CC0, чужая ссылка)."""
    parsed = parse_ref(ref)
    if not parsed:
        return None
    path = (root or cc0_dir()) / parsed[0] / parsed[1] / "manifest.json"
    try:
        m = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(m, dict) or m.get("version") != 1 or m.get("ref") != ref or str(m.get("license", "")).upper() != "CC0-1.0":
        return None
    return m


def material_ref(v: Any) -> str | None:
    """CC0-ссылка значения материала: строка «cc0:…» или {ref|cc0: «cc0:…»}; иначе None."""
    if isinstance(v, str):
        return v if v.startswith("cc0:") else None
    if isinstance(v, dict):
        r = v.get("ref", v.get("cc0"))
        return r if isinstance(r, str) and r.startswith("cc0:") else None
    return None


def spec_refs(spec: dict) -> list[tuple[str, str, str]]:
    """Все CC0-ссылки сцены: (место, ссылка, нужный вид). Как ``specRefs`` движка."""
    out: list[tuple[str, str, str]] = []
    env = spec.get("environment") or {}
    h = env.get("hdri")
    h = h.get("ref") if isinstance(h, dict) else h
    if isinstance(h, str):
        out.append(("environment.hdri", h, "hdri"))
    for k, v in ((spec.get("room") or {}).get("materials") or {}).items():
        r = material_ref(v)
        if r:
            out.append((f"room.materials.{k}", r, "texture"))

    def walk(items: Any, at: str) -> None:
        for i, o in enumerate(items or []):
            if not isinstance(o, dict):
                continue
            p = f"{at}[{i}]"
            if isinstance(o.get("model"), str) and o["model"].startswith("cc0:"):
                out.append((f"{p}.model", o["model"], "model"))
            for k, v in (o.get("materials") or {}).items():
                r = material_ref(v)
                if r:
                    out.append((f"{p}.materials.{k}", r, "texture"))
            r = material_ref((o.get("params") or {}).get("surface"))
            if r:
                out.append((f"{p}.params.surface", r, "texture"))
            walk(o.get("fallback"), f"{p}.fallback")
            for j, mt in enumerate(o.get("mounts") or []):
                walk((mt or {}).get("parts"), f"{p}.mounts[{j}].parts")

    walk(spec.get("objects"), "objects")
    return out


def check_spec(spec: dict, root: Path | None = None, check_files: bool = True) -> tuple[list[str], list[str]]:
    """(ошибки, предупреждения) по CC0-ссылкам сцены. Ошибка — формат ссылки, вид не тот, ключ комнаты; не скачан — предупреждение."""
    errors: list[str] = []
    warnings: list[str] = []
    for k in ((spec.get("room") or {}).get("materials") or {}):
        if not ROOM_KEYS.match(str(k)):
            errors.append(f"room.materials.{k}: ключ — floor, walls, wall_back|front|left|right, ceiling")
    for where, ref, kind in spec_refs(spec):
        if not is_cc0_ref(ref):
            errors.append(f"{where}: CC0-ссылка — «cc0:polyhaven/<id>» или «cc0:ambientcg/<id>», а не {ref!r}")
            continue
        if not check_files:
            continue
        m = manifest(ref, root)
        if m is None:
            warnings.append(f"{where}: {ref} не скачан (python tools/cc0_assets.py --add …) — движок оставит замену")
        elif m.get("kind") != kind:
            errors.append(f"{where}: {ref} — это {m.get('kind')}, а здесь нужен {kind}")
    return errors, warnings


def list_assets(kind: str | None = None, q: str | None = None, root: Path | None = None) -> dict:
    """Справка для агента: скачанные ассеты (ссылка, вид, название, теги, тайл/полигоны)."""
    base = root or cc0_dir()
    try:
        idx = json.loads((base / "index.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {"available": False, "assets": [], "note": f"CC0-ассетов нет ({base}) — python tools/cc0_assets.py"}
    words = [w for w in (q or "").lower().split() if w]
    found = []
    for ref, a in sorted((idx.get("assets") or {}).items()):
        if kind and a.get("kind") != kind:
            continue
        text = " ".join([ref, str(a.get("title") or ""), *(a.get("tags") or [])]).lower()
        if words and not all(w in text for w in words):
            continue
        found.append({"ref": ref, "kind": a.get("kind"), "title": a.get("title"), "tags": a.get("tags") or [],
                      "resolution": a.get("resolution")})
    return {
        "available": True, "assets": found, "count": len(found), "license": "CC0-1.0 (без атрибуции, коммерция можно)",
        "how": "environment.hdri: \"cc0:polyhaven/<id>\" | {ref, intensity, background: true|0..1, rotation, light}; "
               "room.materials: {floor|walls|wall_back|ceiling: \"cc0:ambientcg/<id>\" | {ref, tile, color, bump, detail}}; "
               "objects[].materials: {\"*\": \"cc0:…\"}, params.surface: \"cc0:…\" (UV в метрах); objects[].model: "
               "\"cc0:polyhaven/<id>\" + fitMax/fit, fallback/primitive на случай, если файла нет.",
    }
