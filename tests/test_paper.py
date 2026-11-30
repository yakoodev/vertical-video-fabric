"""Бумажный генератор (app/paper): форма и альфа ассетов, детерминизм по seed, кайма и рез вне объекта, тень без
ореола, рваный край с каймой волокон на части края, шаги проявления и APNG, пресеты и маршрутизатор темы,
инструменты make_paper_asset / paper_presets и карточка стиля «Editorial-коллаж (Vox)».

Картинки маленькие (≤ 720 px): память ПК общая."""

from __future__ import annotations

import hashlib
import re

import numpy as np
import pytest
from PIL import Image

from app import paper as PA
from app.paper import core
from app.paper.make import KINDS
from app.paper.scissors import fill_mask, shape_mask, text_mask
from app.paper.steps import reveal_masks


def _digest(a: np.ndarray) -> str:
    return hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()


def _disc(size: int = 160, r: float = 50, color: str = "#c02020") -> np.ndarray:
    yy, xx = np.mgrid[0:size, 0:size]
    m = ((xx - size / 2) ** 2 + (yy - size / 2) ** 2 <= r * r).astype(np.float32)
    return fill_mask(m, color)


def _locate(out: np.ndarray, src: np.ndarray) -> tuple[int, int]:
    """Где исходник лежит внутри результата с полями: поле одинаково со всех сторон."""
    return (out.shape[0] - src.shape[0]) // 2, (out.shape[1] - src.shape[1]) // 2


# --------------------------------------------------------------------------- #
# Кирпичи
# --------------------------------------------------------------------------- #


def test_dilate_is_a_disc_and_noise_is_seeded():
    m = np.zeros((41, 41), bool)
    m[20, 20] = True
    d = core.dilate(m, 6)
    assert d[20, 26] and d[26, 20] and not d[20, 27] and not d[25, 25]  # 5²+5² > 6²: угол не залит — круг, не квадрат
    a, b = core.value_noise(64, 80, 12, 3), core.value_noise(64, 80, 12, 3)
    assert a.shape == (64, 80) and np.array_equal(a, b) and not np.array_equal(a, core.value_noise(64, 80, 12, 4))


def test_trace_and_simplify_give_a_closed_outline_of_straight_cuts():
    m = np.zeros((60, 60), bool)
    m[10:50, 15:45] = True
    pts = core.trace_outer(m)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    assert min(xs) == 15 and max(xs) == 44 and min(ys) == 10 and max(ys) == 49
    simple = core.simplify(pts, 1.0)
    assert 4 <= len(simple) <= 6  # прямоугольник — четыре реза


def test_fonts_come_from_the_library():
    assert core.font_path("PT Serif", 700) and core.font_path("Oswald", 700)
    assert core.font_path("Нет такого шрифта") is None


# --------------------------------------------------------------------------- #
# Бумага и рваный край
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("kind", list(PA.PAPERS))
def test_paper_is_opaque_textured_and_seeded(kind):
    a = PA.paper(200, 300, kind, seed=5)
    assert a.shape == (300, 200, 4) and a.dtype == np.uint8 and (a[..., 3] == 255).all()
    assert a[..., :3].std() > 2.0  # зерно и волокна, не заливка
    assert _digest(a) == _digest(PA.paper(200, 300, kind, seed=5))
    assert _digest(a) != _digest(PA.paper(200, 300, kind, seed=6))


def test_kraft_is_darker_than_cream():
    assert PA.paper(120, 120, "kraft")[..., :3].mean() < PA.paper(120, 120, "cream")[..., :3].mean() - 40


def test_torn_edge_is_ragged_solid_inside_and_fibres_only_outside_on_part_of_the_edge():
    m = np.zeros((360, 480), np.float32)
    m[60:300, 60:420] = 1.0
    body, fib = PA.torn_mask(m, depth=10, seed=3)
    assert body.shape == fib.shape == m.shape
    assert body[100:260, 100:380].min() > 0.99  # внутри листа дыр нет
    hard = body > 0.5
    tops = [int(np.argmax(hard[:, x])) for x in range(120, 360, 4)]
    assert np.std(tops) > 1.0  # край рваный, не ровный
    assert (fib * body).max() < 0.5 and not ((fib > 0.5) & hard).any()  # кайма — снаружи бумаги
    edge = core.dilate(hard, 3) & ~hard
    share = ((fib > 0.3) & edge).sum() / edge.sum()
    assert 0.12 < share < 0.9  # белая кайма — только на части края
    assert not ((fib > 0.3) & ~core.dilate(hard, 8 + 1.5)).any()  # ширина каймы ≤ 8 px
    wide = core.dilate(hard, 4) & ~hard & (fib > 0.3)
    assert wide.any()  # где кайма есть, она шире 4 px (5–8)
    body2, fib2 = PA.torn_mask(m, depth=10, seed=3)
    assert np.array_equal(body, body2) and np.array_equal(fib, fib2)


def test_torn_only_on_chosen_sides():
    m = np.zeros((300, 300), np.float32)
    m[50:250, 50:250] = 1.0
    body, _fib = PA.torn_mask(m, depth=10, seed=2, sides="tb")
    hard = body > 0.5
    lefts = [int(np.argmax(hard[y])) for y in range(110, 190, 4)]
    tops = [int(np.argmax(hard[:, x])) for x in range(110, 190, 4)]
    assert np.std(lefts) < 0.5 and np.std(tops) > 1.0  # бока ровные, верх рваный


def test_torn_piece_keeps_content_and_adds_white_fibre():
    content = PA.paper(300, 200, "kraft", seed=1)
    piece = PA.torn_piece(content, depth=8, seed=4)
    assert piece.shape[2] == 4 and piece.shape[0] > 200 and piece.shape[1] > 300
    alpha = piece[..., 3]
    assert alpha.max() == 255 and alpha[0, 0] == 0
    white = (piece[..., :3].min(-1) > 230) & (alpha > 128)
    assert white.sum() > 50  # кайма волокон видна


# --------------------------------------------------------------------------- #
# Вырезка и тень
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("scissor", [False, True])
def test_cutout_border_stays_outside_the_object(scissor):
    src = _disc()
    out = PA.cutout(src, border=4, scissor=scissor, cut_line=True, seed=2)
    oy, ox = _locate(out, src)
    obj = src[..., 3] == 255
    inner = out[oy:oy + src.shape[0], ox:ox + src.shape[1]]
    assert np.array_equal(inner[obj], src[obj])  # объект не тронут ни каймой, ни линией реза
    big = np.zeros(out.shape[:2], bool)
    big[oy:oy + src.shape[0], ox:ox + src.shape[1]] = obj
    ring = core.dilate(big, 3) & ~core.dilate(big, 1)
    assert (out[..., 3][ring] > 200).all()  # кайма ≥ 3 px есть по всему контуру (рез не кусает объект)
    assert (out[..., :3][ring].min(-1) > 150).all()  # и она белая (линия реза — только на краю бумаги)
    far = ~core.dilate(big, 4 + (12 if scissor else 2))
    assert out[..., 3][far].max() == 0  # дальше каймы — пусто


def test_scissor_cut_is_polygonal_not_a_copy_of_the_contour():
    src = _disc(200, 70)
    smooth = PA.cutout(src, border=5, seed=1)
    cut = PA.cutout(src, border=5, scissor=True, scissor_tol=8, seed=1)
    assert cut[..., 3].astype(int).sum() > smooth[..., 3].astype(int).sum()  # прямые резы снаружи дуг
    assert _digest(cut) == _digest(PA.cutout(src, border=5, scissor=True, scissor_tol=8, seed=1))
    assert _digest(cut) != _digest(PA.cutout(src, border=5, scissor=True, scissor_tol=8, seed=2))


def test_shadow_has_no_wrap_around():
    a = np.zeros((200, 200), np.float32)
    a[60:140, 60:140] = 1.0
    sh = PA.shadow_alpha(a, dx=6, dy=8, sigma=9)
    assert sh[50:58, 70:130].max() < 0.03  # над верхним краем (сторона света) тени нет
    assert sh[70:130, 50:58].max() < 0.03  # и слева
    assert sh[142:150, 80:130].mean() > 0.25  # снизу — есть
    assert sh[80:130, 142:148].mean() > 0.25  # и справа


def test_drop_shadow_grows_canvas_and_keeps_object():
    src = _disc(120, 40)
    out = PA.drop_shadow(src, 6, 8, 9, 0.4)
    oy, ox = _locate(out, src)
    obj = src[..., 3] == 255
    assert np.array_equal(out[oy:oy + 120, ox:ox + 120][obj], src[obj])
    assert out[..., 3].max() == 255 and out.shape[0] > 120


def test_shapes_and_text_masks():
    for shape in ("circle", "rect", "star", "burst", "heart", "arrow", "blob", "bubble"):
        m = shape_mask(shape, 120, 100, seed=1)
        assert m.shape == (100, 120) and 0.15 < m.mean() < 0.95, shape
    t = text_mask("ДА", 80, "Oswald", 700)
    assert t.max() > 0.99 and t.shape[0] < 120


# --------------------------------------------------------------------------- #
# Детали коллажа
# --------------------------------------------------------------------------- #


def test_tape_is_semi_transparent_with_torn_ends():
    t = PA.tape(300, 80, opacity=0.6, seed=3)
    assert t.shape == (80, 300, 4)
    mid = t[20:60, 60:240, 3].astype(float) / 255
    assert 0.4 < mid.mean() < 0.85 and mid.max() < 0.95  # полупрозрачная
    lefts = [int(np.argmax(t[y, :, 3] > 60)) for y in range(5, 75)]
    assert np.std(lefts) > 0.7 and min(lefts) > 0  # конец оторван неровно
    assert _digest(t) == _digest(PA.tape(300, 80, opacity=0.6, seed=3))
    striped = PA.tape(300, 80, seed=3, pattern="stripes", pattern_color="#ffffff")
    assert not np.array_equal(striped[..., :3], t[..., :3])


@pytest.mark.parametrize("kw", [{"text": "АРХИВ", "sub": "фонд 1971"}, {"text": "ОК", "frame": "box"},
                                {"shape": "star"}])
def test_stamp_has_uneven_ink(kw):
    s = PA.stamp(size=200, seed=2, **kw)
    assert s.shape == (200, 200, 4)
    ink = s[..., 3][s[..., 3] > 10].astype(float) / 255
    assert ink.size > 400 and ink.std() > 0.05  # краска неровная
    assert _digest(s) == _digest(PA.stamp(size=200, seed=2, **kw))


def test_halftone_dots_follow_tone_and_keep_alpha():
    g = np.tile(np.linspace(0, 255, 240, dtype=np.uint8), (120, 1))
    src = np.stack([g, g, g, np.full_like(g, 200)], -1)
    h = PA.halftone(src, lpi=40, dpi=300, angle=45)
    assert h.shape == src.shape and (h[..., 3] == 200).all()
    ink = 1.0 - core.luminance(h)
    assert ink[:, :60].mean() > ink[:, -60:].mean() + 0.3  # тёмная сторона — крупные точки
    a15 = PA.halftone(src, lpi=40, angle=15)
    assert not np.array_equal(a15, h)
    duo = PA.halftone(src, lpi=40, duotone="#e8412c")
    red = (duo[..., 0].astype(int) - duo[..., 2].astype(int)) > 60
    assert red.mean() > 0.02  # вторая краска легла


def test_old_photo_is_sepia_with_vignette():
    from app.paper.compose import scene_factory

    src = scene_factory(240, 160, 3)
    p = PA.old_photo(src, seed=1, frame=10)
    assert p.shape == (180, 260, 4)
    core_ = p[10:-10, 10:-10].astype(float)
    assert core_[..., 0].mean() > core_[..., 2].mean() + 8  # тёплый тон сепии
    assert core_[:20, :20, :3].mean() < core_[60:100, 100:140, :3].mean() + 5  # углы не светлее центра
    assert _digest(p) == _digest(PA.old_photo(src, seed=1, frame=10))


def test_newspaper_has_headline_columns_and_newsprint():
    n = PA.newspaper(360, 520, "ГОРОД ИСЧЕЗ", columns=2, seed=1)
    assert n.shape == (520, 360, 4) and (n[..., 3] == 255).all()
    lum = core.luminance(n)
    assert lum[20:80].min() < 0.2  # заголовок чёрной краской
    assert 0.6 < lum.mean() < 0.95


# --------------------------------------------------------------------------- #
# Шаги
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("mode", ["wipe", "brush", "outline"])
def test_stages_reveal_progressively_and_end_complete(mode):
    src = _disc(140, 55)
    frames = PA.stages(src, frames=8, mode=mode, seed=1)
    assert len(frames) == 8 and all(f.shape == src.shape for f in frames)
    assert np.array_equal(frames[-1], src)
    cover = [int(f[..., 3].astype(int).sum()) for f in frames]
    assert cover[0] < cover[-1] * 0.5 and cover[-2] < cover[-1]
    assert all(b >= a * 0.97 for a, b in zip(cover, cover[1:]))  # почти монотонно растёт
    masks = reveal_masks(src[..., 3], 8, mode, 1)
    assert len(masks) == 8 and masks[-1].min() == 1.0


def test_apng_plays_steps_and_holds_last_frame(tmp_path):
    frames = PA.stages(_disc(80, 30), frames=5, seed=1)
    path = PA.save_apng(frames, tmp_path / "s.png", frame_ms=83, hold_ms=60000)
    with Image.open(path) as im:
        assert getattr(im, "n_frames", 1) == 5
        im.seek(4)
        assert im.info.get("duration") == 60000
        assert im.convert("RGBA").getpixel((40, 40))[3] == 255


def test_assemble_adds_pieces_one_by_one():
    bg = PA.paper(160, 160, "cream")
    pieces = [{"img": _disc(40, 15), "x": 10, "y": 10}, {"img": _disc(40, 15, "#2040c0"), "x": 90, "y": 90}]
    frames = PA.assemble(bg, pieces, frames_per_piece=2)
    assert len(frames) == 5 and np.array_equal(frames[0], bg)
    assert not np.array_equal(frames[2], frames[4])


# --------------------------------------------------------------------------- #
# Один вход make()
# --------------------------------------------------------------------------- #

CASES = {
    "cutout": {"shape": "heart", "width": 160}, "torn": {"width": 200, "height": 140}, "paper": {"width": 120,
    "height": 200}, "tape": {"width": 200, "height": 60}, "stamp": {"text": "ДА", "size": 160},
    "halftone": {"lpi": 40}, "old_photo": {}, "newspaper": {"width": 300, "height": 420},
}


@pytest.mark.parametrize("kind", KINDS)
def test_make_every_kind_is_rgba_and_deterministic(kind):
    src = _disc(160, 60, "#556677") if kind in ("halftone", "old_photo") else None
    a = PA.make(kind, {"seed": 4, **CASES[kind]}, source=src)
    b = PA.make(kind, {"seed": 4, **CASES[kind]}, source=src)
    img = a["image"]
    assert img.ndim == 3 and img.shape[2] == 4 and img.dtype == np.uint8 and max(img.shape[:2]) <= core.MAX_SIDE
    assert img[..., 3].max() == 255 or kind in ("tape", "stamp")  # лента и штамп полупрозрачны сами
    assert img[..., 3].max() > 100
    if kind not in ("paper", "halftone", "old_photo", "newspaper"):
        assert img[..., 3].min() == 0  # у вырезок, лент и штампов есть прозрачность
    assert _digest(img) == _digest(b["image"]) and a["width"] == img.shape[1]


def test_make_cutout_from_image_and_mask_and_stages():
    src = np.zeros((120, 120, 4), np.uint8)
    src[..., :3] = 90
    src[..., 3] = 255
    mask = (shape_mask("star", 120, 120) * 255).astype(np.uint8)
    res = PA.make("cutout", {"seed": 1, "stages": {"frames": 6, "mode": "brush"}}, source=src, mask=mask)
    assert len(res["frames"]) == 6 and res["mode"] == "brush"
    assert res["image"][..., 3].min() == 0  # фон по маске вырезан
    keyed = PA.make("cutout", {"seed": 1}, source=_disc(120, 40, "#203040")[..., :3].copy())
    assert keyed["image"][..., 3].min() == 0  # без маски и прозрачности фон снят по цвету рамки


def test_make_rejects_bad_input():
    with pytest.raises(PA.PaperError):
        PA.make("sticker")
    with pytest.raises(PA.PaperError):
        PA.make("halftone")  # нужна картинка
    with pytest.raises(PA.PaperError):
        PA.make("cutout", {"shape": "octopus"})
    with pytest.raises(PA.PaperError):
        PA.make("paper", {"preset": "nope"})


# --------------------------------------------------------------------------- #
# Пресеты и маршрутизатор
# --------------------------------------------------------------------------- #


def test_presets_pitfalls_are_problem_arrow_fix_with_numbers():
    for pid, p in PA.PRESETS.items():
        assert p["paper"] in PA.PAPERS and re.match(r"^#[0-9a-f]{6}$", p["accent"]), pid
        assert len(p["pitfalls"]) >= 3, pid
        for line in p["pitfalls"]:
            assert "→" in line and re.search(r"\d", line.split("→", 1)[1]), (pid, line)


@pytest.mark.parametrize("topic,preset", [
    ("История СССР в архивных фото", "archive"), ("Налоги и штрафы: что нового в законе", "bureau"),
    ("Скандал со звездой шоу", "tabloid"), ("Рецепт кофе своими руками", "kraft"),
    ("Наше путешествие всей семьёй", "scrapbook"), ("Почему дорожает жильё: экономика", "vox"), ("", "vox"),
])
def test_topic_router(topic, preset):
    assert PA.suggest(topic)["preset"] == preset
    assert {r["preset"] for r in PA.routes_table()} == set(PA.PRESETS)


# --------------------------------------------------------------------------- #
# Инструменты и карточка стиля
# --------------------------------------------------------------------------- #


@pytest.fixture
def store(tmp_path, monkeypatch):
    from app.crypto import CookieCipher
    from app.db import Database
    from app.settings import settings
    from app.store import AppStore

    data = tmp_path / "data"
    monkeypatch.setattr(settings, "data_dir", data)
    data.mkdir(parents=True)
    st = AppStore(Database(data / "app.sqlite"), CookieCipher(data / "secret.key"))
    st.db.init()
    return st


def test_tools_are_registered_in_a_module():
    from app import agent_tools, chat_tools, modules
    from app.paper_tools import _KINDS_ENUM

    reg = agent_tools.registry()
    assert {"make_paper_asset", "paper_presets"} <= set(reg)
    assert modules.module_of_tool("make_paper_asset") == modules.module_of_tool("paper_presets") == "paper_assets"
    assert reg["make_paper_asset"].scope == "global" and reg["make_paper_asset"].cost == ("cpu",)
    assert _KINDS_ENUM == list(KINDS)
    assert {"make_paper_asset", "paper_presets"} <= set(chat_tools.GROUPS["assets"][1])


def test_make_paper_asset_tool_registers_a_library_image(store):
    from app.agent_tools import ToolContext, ToolError
    from app.paper_tools import h_make_paper_asset, h_paper_presets

    ctx = ToolContext(store=store)
    out = h_make_paper_asset(ctx, {"kind": "cutout", "shape": "star", "width": 200, "seed": 3, "topic": "история"})
    asset = store.get_montage_asset(out["asset_id"])
    assert out["ok"] and asset["kind"] == "image" and out["preset"] == "archive" and out["routed"]["preset"] == "archive"
    assert out["layer"] == {"type": "image", "props": {"asset_id": out["asset_id"], "w": out["width"]}}
    with Image.open(asset["file_path"]) as im:
        assert im.mode == "RGBA" and im.size == (out["width"], out["height"])
        assert im.getextrema()[3][0] == 0
    # вход — картинка библиотеки, выход — шаги APNG
    photo = store.get_montage_asset(out["asset_id"])
    st = h_make_paper_asset(ctx, {"kind": "halftone", "asset_id": photo["id"], "stages": 4, "label": "Растр"})
    assert st["animation"]["frames"] == 4 and st["label"] == "Растр"
    with Image.open(store.get_montage_asset(st["asset_id"])["file_path"]) as im:
        assert getattr(im, "n_frames", 1) == 4
    with pytest.raises(ToolError):
        h_make_paper_asset(ctx, {"kind": "old_photo"})
    with pytest.raises(ToolError):
        h_make_paper_asset(ctx, {"kind": "cutout", "asset_id": 99999})
    presets = h_paper_presets(ctx, {"topic": "суд и налоги"})
    assert presets["suggestion"]["preset"] == "bureau" and len(presets["presets"]) == len(PA.PRESETS)
    assert "routes" in h_paper_presets(ctx, {})


def test_vox_card_is_in_the_catalogue_with_frame_demo_and_sections():
    from app import style_catalog as S

    S._catalog.cache_clear()
    assert S.check_builtin() == []
    card = S.get_style("vox-collage")
    assert card["category"] == "бумага/коллаж" and card["name"] == "Editorial-коллаж (Vox)"
    assert S.frame_path("vox-collage") and S.demo_path("vox-collage").suffix == ".mp4"
    view = S.view(card)
    assert view["demo"].startswith("/media/style-catalog/vox-collage/demo") and view["frame_url"]
    assert len(view["not"]) >= 3 and view["camera"]["allowed"] and view["camera"]["forbidden"]
    assert any("3–5 %" in c for c in view["camera"]["allowed"])
    assert all("→" in p for p in view["pitfalls"])
    text = " ".join([card["look"], *card["do"]]).lower()
    for word in ("3–6 px", "кремов", "растр", "лент", "один акцент"):
        assert word in text, word
    agent = S.agent_card(card)
    assert agent["pitfalls"] and agent["camera"] and "make_paper_asset" in agent["prompt"]


def test_vox_demo_and_frame_are_served():
    from typing import Annotated

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient

    from app.style_catalog_api import build_style_catalog_router

    def no_auth() -> None:
        return None

    app = FastAPI()
    app.include_router(build_style_catalog_router(Annotated[None, Depends(no_auth)], lambda: None))
    client = TestClient(app)
    demo = client.get("/media/style-catalog/vox-collage/demo")
    assert demo.status_code == 200 and demo.headers["content-type"] == "video/mp4" and len(demo.content) > 10_000
    assert client.get("/media/style-catalog/vox-collage/frame").headers["content-type"] == "image/jpeg"
    assert client.get("/media/style-catalog/paper-collage/demo").status_code == 404
