"""Каталог шрифтов (app/font_catalog.json, app/font_catalog.py, tools/fetch_fonts.py): индекс без дыр,
скачивание при сборке со сверкой sha256 и псевдонимами, слияние реестров, имя для libass, list_fonts."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app import font_catalog, motion_assets as ma
from app.settings import settings
from tools import fetch_fonts

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "fonts"


def _catalog() -> dict:
    return json.loads((ROOT / "app" / "font_catalog.json").read_text(encoding="utf-8"))


# --- индекс -----------------------------------------------------------------


def test_catalog_index_is_complete_and_licensed():
    cat = _catalog()
    fams = cat["families"]
    names = [f["family"] for f in fams]
    assert 40 <= len(fams) <= 60 and len(set(names)) == len(names)
    assert cat["sample"] == "Съешь же ещё этих мягких французских булок"
    cats = {c["id"] for c in cat["categories"]}
    assert {"display", "meme", "handwritten", "pixel", "serif", "mono", "condensed", "rounded"} <= cats
    bundled = {f["family"] for f in fams if f["bundled"]}
    # Комплект vendor/fonts целиком в каталоге — одно место правды для выбора шрифта.
    assert {f["family"] for f in json.loads((VENDOR / "fonts.json").read_text(encoding="utf-8"))} == bundled
    files = set()
    for f in fams:
        assert f["license"] == "OFL-1.1" and f["cyrillic"] is True and f["category"] in cats, f["family"]
        assert f["copyright"] and f["source"].startswith("https://") and f["tags"] and f["hint"], f["family"]
        assert f["weights"] == [x["weight"] for x in f["files"]] or f["bundled"], f["family"]
        # Запасное семейство — из комплекта (оно есть всегда, даже если каталог не скачался).
        assert f["fallback"] is None or f["fallback"] in bundled, f["family"]
        for item in f["files"]:
            assert item["file"] not in files
            files.add(item["file"])
            assert re.fullmatch(r"[0-9a-f]{64}", item["sha256"]) and item["ass_name"]
            if f["bundled"]:
                data = (VENDOR / item["file"]).read_bytes()
                assert hashlib.sha256(data).hexdigest() == item["sha256"], item["file"]
            else:
                assert fetch_fonts.URL_RE.match(item["url"]), item["url"]
                assert not (VENDOR / item["file"]).exists() or item["file"] in (VENDOR / ".gitignore").read_text(
                    encoding="utf-8")
    assert sum(1 for f in fams if not f["bundled"]) >= 20


def test_notice_lists_every_family():
    notice = (ROOT / "docs" / "NOTICE-fonts.md").read_text(encoding="utf-8")
    for f in _catalog()["families"]:
        assert f"| {f['family']} |" in notice


# --- скачивание при сборке ----------------------------------------------------


def _mini_catalog(blob: bytes) -> dict:
    return {"families": [
        {"family": "Good Sans", "category": "sans", "tags": ["clean"], "hint": "тест", "fallback": "PT Serif",
         "bundled": False, "files": [{"file": "GoodSans-Bold.ttf", "weight": 700, "style": "normal",
                                      "url": "https://fonts.gstatic.com/s/goodsans/v1/abc.ttf",
                                      "sha256": hashlib.sha256(blob).hexdigest(), "ass_name": "Good Sans"}],
         "copyright": "Copyright Test", "source": "https://fonts.google.com/specimen/Good+Sans"},
        {"family": "Broken Serif", "category": "serif", "tags": ["book"], "hint": "тест", "fallback": "PT Serif",
         "bundled": False, "files": [{"file": "BrokenSerif-Regular.ttf", "weight": 400, "style": "normal",
                                      "url": "https://fonts.gstatic.com/s/brokenserif/v1/def.ttf",
                                      "sha256": "0" * 64, "ass_name": "Broken Serif"}]},
    ]}


@pytest.fixture()
def dest(tmp_path):
    d = tmp_path / "fonts"
    d.mkdir()
    for name in ("PTSerif-Regular.ttf", "PTSerif-Bold.ttf"):
        shutil.copy(VENDOR / name, d / name)
    reg = [f for f in json.loads((VENDOR / "fonts.json").read_text(encoding="utf-8")) if f["family"] == "PT Serif"]
    (d / "fonts.json").write_text(json.dumps(reg, ensure_ascii=False), encoding="utf-8")
    return d


def test_install_fetches_verifies_and_aliases(dest, monkeypatch):
    blob = b"\x00\x01\x00\x00good-font"
    calls: list[str] = []

    def fake_get(url, timeout=60, tries=3):
        calls.append(url)
        return blob if "goodsans" in url else b"tampered"

    monkeypatch.setattr(fetch_fonts, "_get", fake_get)
    cat = _mini_catalog(blob)
    assert fetch_fonts.install(dest, cat, strict=False) == 0
    assert (dest / "GoodSans-Bold.ttf").read_bytes() == blob
    assert not (dest / "BrokenSerif-Regular.ttf").exists()  # sha256 не сошёлся — файла нет
    reg = json.loads((dest / "catalog-fonts.json").read_text(encoding="utf-8"))
    good = [e for e in reg if e["family"] == "Good Sans"]
    assert good == [{**good[0], "file": "GoodSans-Bold.ttf", "weight": 700, "catalog": True, "category": "sans"}]
    broken = [e for e in reg if e["family"] == "Broken Serif"]
    assert {e["file"] for e in broken} == {"PTSerif-Regular.ttf", "PTSerif-Bold.ttf"}
    assert all(e["alias_of"] == "PT Serif" for e in broken)
    assert "Good Sans" in (dest / "catalog-LICENSES.md").read_text(encoding="utf-8")
    # Второй прогон: уже лежащий файл с верным sha256 не качается; --strict падает на сломанном.
    calls.clear()
    assert fetch_fonts.install(dest, cat, strict=True) == 1
    assert not any("goodsans" in c for c in calls)
    # --offline: ничего не качает вовсе.
    calls.clear()
    fetch_fonts.install(dest, cat, offline=True)
    assert calls == []


# --- реестры сервиса, превью, рендер ----------------------------------------


@pytest.fixture()
def fonts_dir(dest, monkeypatch):
    blob = (VENDOR / "Manrope-ExtraBold.ttf").read_bytes()
    (dest / "Manrope-ExtraBold.ttf").write_bytes(blob)
    reg = json.loads((dest / "fonts.json").read_text(encoding="utf-8"))
    reg.append({"family": "Manrope", "file": "Manrope-ExtraBold.ttf", "weight": 800, "style": "normal"})
    (dest / "fonts.json").write_text(json.dumps(reg, ensure_ascii=False), encoding="utf-8")
    (dest / "Lora-Bold.ttf").write_bytes(blob)  # файл каталога «скачан»
    (dest / "catalog-fonts.json").write_text(json.dumps([
        {"family": "Lora", "file": "Lora-Bold.ttf", "weight": 700, "style": "normal", "catalog": True,
         "category": "serif", "tags": ["story"]},
        {"family": "Oi", "file": "PTSerif-Bold.ttf", "weight": 700, "style": "normal", "catalog": True,
         "alias_of": "PT Serif"},
        {"family": "PT Serif", "file": "Lora-Bold.ttf", "weight": 900, "style": "normal"},  # комплект главнее
    ], ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(settings, "motion_fonts_dir", dest, raising=False)
    monkeypatch.setattr(settings, "user_fonts_dir", dest.parent / "user-fonts", raising=False)
    return dest


def test_vendor_fonts_merge_catalog_registry(fonts_dir):
    fonts = ma.load_vendor_fonts()
    fams = [f["family"] for f in fonts]
    assert {"PT Serif", "Manrope", "Lora", "Oi"} <= set(fams)
    assert not any(f["family"] == "PT Serif" and f["file"] == "Lora-Bold.ttf" for f in fonts)
    assert ma.font_path("Lora-Bold.ttf") == (fonts_dir / "Lora-Bold.ttf").resolve()
    listed = {f["family"]: f for f in ma.list_fonts()}
    assert listed["Lora"]["category"] == "serif" and listed["Lora"]["fallback"] == "PT Serif"
    assert listed["PT Serif"]["category"] == "serif"  # категория из каталога и у комплекта
    view = ma.font_catalog_view()
    rows = {r["family"]: r for r in view["families"]}
    assert rows["Lora"]["installed"] and not rows["Oi"]["installed"] and rows["Oi"]["alias_of"] == "PT Serif"
    assert not rows["Jost"]["installed"] and view["sample"].startswith("Съешь")
    from app.render_exec import subtitle_fonts_dir

    assert subtitle_fonts_dir("Lora") == fonts_dir  # libass ищет шрифт каталога в той же папке


def test_ass_family_resolves_libass_names(fonts_dir):
    assert font_catalog.ass_family("Manrope") == "Manrope ExtraBold"  # nameID 1 файла 800
    assert font_catalog.ass_family("PT Serif") == "PT Serif"
    assert font_catalog.ass_family("Lora") == "Lora"
    # Не скачан: псевдоним реестра или запасное семейство, чей файл на месте; не из каталога — как есть.
    assert font_catalog.ass_family("Oi") == "PT Serif"
    if not (VENDOR / "Lora-Bold.ttf").exists():  # каталог не скачан локально в vendor/fonts
        assert font_catalog.ass_family("Lora", VENDOR) == "PT Serif"  # Lora → fallback PT Serif (комплект)
        assert font_catalog.ass_family("Jost", VENDOR) == "Montserrat"
    assert font_catalog.ass_family("Jost") == "Jost"  # ни Jost, ни Montserrat в папке нет — имя как есть
    assert font_catalog.ass_family("Моя Гарнитура") == "Моя Гарнитура"
    assert font_catalog.ass_family("Inter", VENDOR) == "Inter SemiBold"
    assert font_catalog.ass_family("Montserrat", VENDOR) == "Montserrat"

    from app.subtitles.ass import _ass_header

    assert "Style: Karaoke,Manrope ExtraBold," in _ass_header({"font_family": "Manrope"}, 1080, 1920)
    assert "Style: Karaoke,Arial," in _ass_header({}, 1080, 1920)


def test_agent_list_fonts_category_and_search(fonts_dir):
    from app.agent_tools import ToolContext, run_tool

    ctx = ToolContext(store=None)
    out, ok = run_tool(ctx, "list_fonts", {})
    assert ok
    lora = next(f for f in out["fonts"] if f["family"] == "Lora")
    assert lora["category"] == "serif" and lora["weights"] == [700] and "story" in lora["tags"]
    assert next(f for f in out["fonts"] if f["family"] == "Oi")["alias_of"] == "PT Serif"
    assert {c["id"]: c["count"] for c in out["categories"]}["serif"] == 2
    serif, ok = run_tool(ctx, "list_fonts", {"category": "serif"})
    assert ok and {f["family"] for f in serif["fonts"]} == {"PT Serif", "Lora"} and "categories" not in serif
    found, ok = run_tool(ctx, "list_fonts", {"q": "story"})
    assert ok and [f["family"] for f in found["fonts"]] == ["Lora"]


def _libass_ffmpeg() -> bool:
    if not shutil.which("ffmpeg"):
        return False
    out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, errors="replace")
    return " ass " in out.stdout


@pytest.mark.skipif(not _libass_ffmpeg(), reason="нет ffmpeg с libass")
def test_libass_finds_weight_named_family(tmp_path):
    """Manrope в комплекте — только Medium и ExtraBold: по имени «Manrope» libass брал Arial."""
    from app.render_exec import ass_filter
    from app.subtitles.ass import _ass_header

    ass = _ass_header({"font_family": "Manrope", "font_size": 30}, 160, 120) + \
        "Dialogue: 0,0:00:00.00,0:00:01.00,Karaoke,,0,0,0,,ПРИВЕТ\n"
    (tmp_path / "t.ass").write_text(ass, encoding="utf-8")
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "info", "-f", "lavfi", "-i", "color=c=black:s=160x120:d=0.1",
         "-vf", ass_filter("t.ass"), "-frames:v", "1", "-y", "o.png"],
        cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert proc.returncode == 0, proc.stderr[-500:]
    picks = [line for line in proc.stderr.splitlines() if "fontselect" in line and "Manrope" in line]
    assert picks and "Manrope" in picks[0].split("->", 1)[1], proc.stderr[-800:]
