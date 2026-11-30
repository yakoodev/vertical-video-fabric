"""Архивные фото (app/archive_photos.py): строгий фильтр лицензий, поиск и скачивание с подменённой сетью,
лицензия рядом с файлом, обработка duotone/halftone. Настоящей сети нет: _get_json/_get_bytes — подделки."""

from __future__ import annotations

import io

import numpy as np
import pytest
from PIL import Image

from app import archive_photos as AP


@pytest.fixture
def app_store(tmp_path, monkeypatch):
    from app.crypto import CookieCipher
    from app.db import Database
    from app.settings import settings
    from app.store import AppStore

    data_dir = tmp_path / "data"
    monkeypatch.setattr(settings, "data_dir", data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    store = AppStore(Database(data_dir / "app.sqlite"), CookieCipher(data_dir / "secret.key"))
    store.db.init()
    return store


def _meta(license="", short="", attribution="false", artist="", restrictions=""):
    return {"License": {"value": license}, "LicenseShortName": {"value": short},
            "AttributionRequired": {"value": attribution}, "Artist": {"value": artist},
            "Restrictions": {"value": restrictions}, "ImageDescription": {"value": "<b>Earthrise</b> photo"}}


def _page(title, meta, templates=(), index=1, mime="image/jpeg"):
    return {"pageid": index, "index": index, "title": title, "templates": [{"ns": 10, "title": f"Template:{t}"}
                                                                          for t in templates],
            "imageinfo": [{"url": f"https://upload.wikimedia.org/wikipedia/commons/a/ab/{title[5:]}",
                           "thumburl": f"https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/{title[5:]}/1600px.jpg",
                           "descriptionurl": f"https://commons.wikimedia.org/wiki/{title}", "width": 2400,
                           "height": 2400, "mime": mime, "extmetadata": meta}]}


PAGES = [
    _page("File:Earthrise.jpg", _meta("pd", "Public domain", artist="<a href='x'>William Anders</a>"),
          ["PD-USGov-NASA", "Information"], 1),
    _page("File:Moon CC0.jpg", _meta("cc0", "CC0"), ["Cc-zero"], 2),
    _page("File:Moon by.jpg", _meta("cc-by-4.0", "CC BY 4.0", "true", "Someone"), ["Cc-by-4.0"], 3),
    _page("File:Moon sa.jpg", _meta("cc-by-sa-3.0", "CC BY-SA 3.0", "true"), ["Cc-by-sa-3.0"], 4),
    _page("File:Dual.jpg", _meta("pd", "Public domain"), ["PD-self", "Cc-by-sa-4.0"], 5),
    _page("File:Logo.png", _meta("pd", "Public domain", restrictions="trademarked"), ["PD-textlogo", "Trademarked"], 6),
    _page("File:Gfdl.jpg", _meta("gfdl", "GFDL"), ["GFDL"], 7),
    _page("File:Free use.jpg", _meta("", "Copyrighted free use"), ["Copyrighted free use"], 8),
    _page("File:Vector.svg", _meta("pd", "Public domain"), ["PD-self"], 9, mime="image/svg+xml"),
]

NASA_ITEMS = [
    {"data": [{"nasa_id": "as11-40-5874", "title": "Apollo 11 bootprint", "media_type": "image", "center": "JSC",
               "description": "Buzz Aldrin's bootprint", "photographer": "Buzz Aldrin", "date_created": "1969-07-20"}],
     "links": [{"href": "https://images-assets.nasa.gov/image/as11-40-5874/as11-40-5874~thumb.jpg", "rel": "preview"}]},
    {"data": [{"nasa_id": "esa-1", "title": "Comet", "media_type": "image", "center": "JPL",
               "description": "Image credit: ESA/Rosetta. Copyright ESA."}], "links": []},
    {"data": [{"nasa_id": "getty-1", "title": "Launch crowd", "media_type": "image", "center": "KSC",
               "description": "Spectators watch the launch", "secondary_creator": "Getty Images"}], "links": []},
]


def _jpeg(size=(64, 48), color=(120, 160, 200)) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", size, color)
    for x in range(size[0]):  # градиент: есть что растрировать
        for y in range(0, size[1], 4):
            img.putpixel((x, y), (x * 4 % 256, 80, 255 - x * 4 % 256))
    img.save(buf, format="JPEG")
    return buf.getvalue()


@pytest.fixture
def net(monkeypatch):
    calls: list[tuple[str, dict]] = []
    downloads: list[str] = []

    def fake_json(url, params=None):
        params = dict(params or {})
        calls.append((url, params))
        if url == AP.COMMONS_API:
            if "titles" in params:
                return {"query": {"pages": [p for p in PAGES if p["title"] == params["titles"]]}}
            return {"query": {"pages": PAGES}}
        if url.endswith("/search"):
            items = NASA_ITEMS if "q" in params else [i for i in NASA_ITEMS if i["data"][0]["nasa_id"] == params["nasa_id"]]
            return {"collection": {"items": items}}
        if "/asset/" in url:
            nid = url.rsplit("/", 1)[1]
            base = f"http://images-assets.nasa.gov/image/{nid}/{nid}"
            return {"collection": {"items": [{"href": f"{base}~orig.jpg"}, {"href": f"{base}~large.jpg"},
                                             {"href": f"{base}~thumb.jpg"}, {"href": f"{base}.json"}]}}
        raise AssertionError(f"неожиданный запрос {url}")

    def fake_bytes(url):
        downloads.append(url)
        return _jpeg()

    monkeypatch.setattr(AP, "_get_json", fake_json)
    monkeypatch.setattr(AP, "_get_bytes", fake_bytes)
    return calls, downloads


# --------------------------------------------------------------------------- #
# Фильтр лицензий
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("meta, templates, ok, license, why", [
    (_meta("pd", "Public domain"), ["PD-USGov-NASA"], True, "Public Domain", None),
    (_meta("cc0", "CC0"), ["Cc-zero"], True, "CC0", None),
    (_meta("", ""), ["PD-old-100"], True, "Public Domain", None),
    (_meta("cc-by-4.0", "CC BY 4.0", "true"), ["Cc-by-4.0"], False, None, "подписи автора"),
    (_meta("cc-by-sa-4.0", "CC BY-SA 4.0", "true"), [], False, None, "CC BY"),
    (_meta("pd", "Public domain"), ["PD-self", "Cc-by-sa-4.0"], False, None, "Cc-by-sa-4.0"),
    (_meta("pd", "Public domain", restrictions="trademarked"), ["Trademarked"], False, None, "товарный знак"),
    (_meta("gfdl", "GFDL"), ["GFDL"], False, None, "GFDL"),
    (_meta("", "Copyrighted free use"), ["Copyrighted free use"], False, None, "подписи"),
    (_meta("", "Some licence"), [], False, None, "не CC0"),
    (_meta("pd", "Public domain", "true"), [], False, None, "обязательна"),
])
def test_commons_licence_filter_is_strict(meta, templates, ok, license, why):
    got = AP.judge_commons(meta, [f"Template:{t}" for t in templates])
    assert got["ok"] is ok
    if ok:
        assert got["license"] == license
    else:
        assert why in got["reason"]


def test_nasa_third_party_rights_are_rejected():
    assert AP.judge_nasa(NASA_ITEMS[0]["data"][0])["ok"]
    assert AP.judge_nasa({"title": "x", "description": "Image courtesy NASA/JPL"})["ok"]
    assert "ESA" in AP.judge_nasa(NASA_ITEMS[1]["data"][0])["reason"]
    assert "Getty" in AP.judge_nasa(NASA_ITEMS[2]["data"][0])["reason"]
    assert not AP.judge_nasa({"description": "Photo courtesy of SpaceX"})["ok"]
    logo = AP.judge_nasa({"title": "NASA insignia", "description": "the meatball"})
    assert logo["ok"] and any("логотип" in w for w in logo["warnings"])


# --------------------------------------------------------------------------- #
# Поиск и скачивание
# --------------------------------------------------------------------------- #


def test_search_offers_only_cc0_and_pd_and_explains_rejections(net):
    calls, downloads = net
    out = AP.search("moon", "all", 8)
    ids = [r["id"] for r in out["results"]]
    assert ids == ["File:Earthrise.jpg", "File:Moon CC0.jpg", "as11-40-5874"]
    assert all(r["license"] in ("CC0", "Public Domain") for r in out["results"])
    assert out["results"][0]["template"] == "PD-USGov-NASA" and out["results"][0]["author"] == "William Anders"
    rejected = {r["id"]: r["reason"] for r in out["rejected"]}
    assert set(rejected) == {"File:Moon by.jpg", "File:Moon sa.jpg", "File:Dual.jpg", "File:Logo.png", "File:Gfdl.jpg",
                             "File:Free use.jpg", "esa-1", "getty-1"}
    assert "CC BY" in rejected["File:Moon by.jpg"] or "подписи" in rejected["File:Moon by.jpg"]
    assert downloads == []  # поиск ничего не качает
    commons = next(p for u, p in calls if u == AP.COMMONS_API)
    assert commons["gsrsearch"] == "moon filetype:bitmap" and commons["prop"] == "imageinfo|templates"
    with pytest.raises(AP.ArchiveError):
        AP.search("x")


def test_search_survives_one_provider_failing(net, monkeypatch):
    real = AP._get_json

    def broken(url, params=None):
        if url == AP.COMMONS_API:
            raise RuntimeError("сеть упала")
        return real(url, params)

    monkeypatch.setattr(AP, "_get_json", broken)
    out = AP.search("moon", "all")
    assert [r["provider"] for r in out["results"]] == ["nasa"] and "commons" in out["errors"][0]


def test_fetch_saves_asset_with_licence_and_rechecks(app_store, net):
    store = app_store
    _calls, downloads = net
    got = AP.fetch(store, "commons", "File:Earthrise.jpg")
    asset = store.get_montage_asset(got["asset_id"])
    assert asset["kind"] == "image" and "archive" in asset["tags"] and "public-domain" in asset["tags"]
    assert "Public Domain" in asset["description"] and "William Anders" in asset["description"]
    lic = AP.asset_license(store, got["asset_id"])
    assert lic["license"] == "Public Domain" and lic["template"] == "PD-USGov-NASA" and lic["author"] == "William Anders"
    assert lic["source_url"].startswith("https://commons.wikimedia.org/wiki/") and lic["provider"] == "commons"
    assert downloads == ["https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Earthrise.jpg/1600px.jpg"]
    # Лицензию из аргументов не верим: CC BY по id не скачается.
    with pytest.raises(AP.ArchiveError, match="не беру"):
        AP.fetch(store, "commons", "File:Moon by.jpg")
    assert len(downloads) == 1
    # NASA: http → https, файл ~large, обработка растром — PNG.
    nasa = AP.fetch(store, "nasa", "as11-40-5874", treatment="halftone", colors={"ink": "#112233"}, cell=6)
    assert downloads[-1] == "https://images-assets.nasa.gov/image/as11-40-5874/as11-40-5874~large.jpg"
    path = store.get_montage_asset(nasa["asset_id"])["file_path"]
    assert path.endswith(".png") and nasa["license"]["template"] == "PD-USGov-NASA" and nasa["warnings"]
    assert AP.asset_license(store, nasa["asset_id"])["treatment"] == "halftone"
    with pytest.raises(AP.ArchiveError, match="не беру"):
        AP.fetch(store, "nasa", "esa-1")
    assert AP.asset_license(store, 999999) is None


def test_download_host_is_whitelisted():
    assert AP._download_url_ok("http://images-assets.nasa.gov/a.jpg") == "https://images-assets.nasa.gov/a.jpg"
    for bad in ("https://evil.example/a.jpg", "https://127.0.0.1/a.jpg", "file:///etc/passwd"):
        with pytest.raises(AP.ArchiveError):
            AP._download_url_ok(bad)


def test_tools_through_the_registry(app_store, net):
    from app.agent_tools import ToolContext, run_tool

    ctx = ToolContext(store=app_store)
    out, ok = run_tool(ctx, "archive_photo_search", {"query": "moon", "provider": "commons"}, validate=True)
    assert ok and [r["id"] for r in out["results"]] == ["File:Earthrise.jpg", "File:Moon CC0.jpg"]
    out, ok = run_tool(ctx, "archive_photo_fetch", {"provider": "commons", "id": "File:Moon CC0.jpg",
                                                    "treatment": "duotone"}, validate=True)
    assert ok and out["license"]["license"] == "CC0" and out["treatment"] == "duotone"
    out, ok = run_tool(ctx, "archive_photo_fetch", {"provider": "commons", "id": "File:Moon sa.jpg"}, validate=True)
    assert not ok and "не беру" in out["error"]


# --------------------------------------------------------------------------- #
# Обработка
# --------------------------------------------------------------------------- #


def test_duotone_maps_luminance_between_two_inks():
    img = np.zeros((4, 8, 3), np.uint8)
    img[:, 4:] = 255
    out = AP.duotone(img, "#102030", "#f0e0d0")
    assert tuple(out[0, 0]) == (0x10, 0x20, 0x30) and tuple(out[0, 7]) == (0xf0, 0xe0, 0xd0)


def test_halftone_dots_grow_with_darkness():
    grad = np.tile(np.linspace(0, 255, 96, dtype=np.float32), (48, 1))
    img = np.stack([grad] * 3, axis=-1).astype(np.uint8)
    out = AP.halftone(img, cell=6, ink="#000000", paper="#ffffff")
    ink = 1.0 - out[..., 0].astype(np.float32) / 255.0
    left, mid, right = ink[:, :24].mean(), ink[:, 36:60].mean(), ink[:, -24:].mean()
    assert left > 0.75 and right < 0.2 and 0.35 < mid < 0.65  # краски столько, сколько темноты
    assert set(np.unique(out[..., 0])) - {0, 255}  # мягкий край точек
    data, ext = AP.treat(_jpeg(), "halftone")
    assert ext == ".png" and Image.open(io.BytesIO(data)).size == (64, 48)
    assert AP.treat(b"raw", "none") == (b"raw", "")
    with pytest.raises(AP.ArchiveError):
        AP.treat(_jpeg(), "sepia")
