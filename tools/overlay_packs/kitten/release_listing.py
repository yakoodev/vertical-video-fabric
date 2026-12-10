"""Картинки витрины Etsy (10 шт., 3000×2250) и видео витрины для набора «Plushka Stream Pack».

    .venv/Scripts/python.exe tools/overlay_packs/kitten/release_listing.py images [--only 1,4]
    .venv/Scripts/python.exe tools/overlay_packs/kitten/release_listing.py video
    .venv/Scripts/python.exe tools/overlay_packs/kitten/release_listing.py sheet      # лист-обзор 10 картинок (для проверки)

Каждая картинка: кремовая бумага и рукописные надписи набора (riso + lettering) + вклеенные настоящие файлы товара.
Раскладки показаны на нарисованной заглушке игры (layouts.stub_game) — чужих скриншотов и логотипов нет,
программы названы только словами. Числа в подписях считаются по реальным файлам папки товара.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import release as R  # noqa: E402
from riso import PALETTES, Canvas, Pen, Textures  # noqa: E402
from lettering import fit_size, letter, measure  # noqa: E402
from kit import FONT_HAND, hand_rect, paw_print, stitches, tape  # noqa: E402

W, H = 3000, 2250
LW = 7.0
P = R.PRODUCT
BLUE = (74, 90, 120)
INK = (91, 58, 44)
OUT = R.LISTING


def count(sub, ext=None):
    n = 0
    for dp, _, fs in os.walk(os.path.join(P, sub)):
        n += sum(1 for f in fs if ext is None or f.endswith(ext))
    return n


class Sheet:
    """Нижний слой (бумага + декор) → вклейки → верхний прозрачный слой с надписями и обводками."""

    def __init__(self, tex, n):
        self.n = n
        self.base = Canvas(tex, opaque=True)
        self.pb = Pen(self.base, n, LW, amp=1.5)
        self.top = Canvas(tex, opaque=False)
        self.pt = Pen(self.top, n, LW, amp=1.5)
        self.pastes = []
        self.k = 0

    def key(self, s="k"):
        self.k += 1
        return f"s{self.n}/{s}{self.k}"

    def title(self, text, sub=None, size=170, y=275, fill="rose", x=130, sub_w=None):
        size = fit_size(text, W - 2 * x, size)
        w = letter(self.pt, text, x, y, size, key=self.key("T"), fill=fill, shadow=("line", 0.28))
        if sub:
            s2 = fit_size(sub, sub_w or (W - 2 * x), 52, style="pen")
            letter(self.pt, sub, x + 8, y + 190, s2, style="pen", key=self.key("S"), lw=LW * 1.1)
        return w

    def text(self, text, x, y, size, style="pen", max_w=None, **kw):
        kw.setdefault("key", self.key("t"))
        if max_w:
            size = fit_size(text, max_w, size, style=style)
        if style == "pen":
            kw.setdefault("lw", LW * (1.1 if size > 44 else 0.95))
        return letter(self.pt, text, x, y, size, style=style, **kw)

    def pic(self, im, x, y, w=None, h=None, frame=True, shadow=True, cap=None, cap_size=38):
        """Вклейка: im (PIL) в ширину w (или высоту h). Возвращает (w, h)."""
        if w is None:
            w = int(round(im.width * h / im.height))
        hh = int(round(im.height * w / im.width))
        im = im.resize((int(w), hh), Image.LANCZOS)
        x, y = int(x), int(y)
        if shadow:
            o = 20
            self.pb.blot(self.key("sh"), hand_rect(x + o, y + o, x + w + o, y + hh + o, 2.0, self.k), "rose", tint=0.55)
        self.pastes.append((im, x, y))
        if frame:
            self.pt.stroke(self.key("fr"), hand_rect(x - 2, y - 2, x + w + 2, y + hh + 2, 2.2, self.k), closed=True)
        if cap:
            self.text(cap, x + 6, y + hh + cap_size * 1.55, cap_size)
        return w, hh

    def save(self, name):
        im = Image.fromarray(self.base.rgb8(), "RGB").convert("RGBA")
        for p, x, y in self.pastes:
            if p.mode == "RGBA":
                im.alpha_composite(p, (x, y))
            else:
                im.paste(p, (x, y))
        im.alpha_composite(Image.fromarray(self.top.rgba8(), "RGBA"))
        os.makedirs(OUT, exist_ok=True)
        path = f"{OUT}/{name}.jpg"
        im.convert("RGB").save(path, quality=93, subsampling=0)
        print(path, os.path.getsize(path) // 1024, "KB", flush=True)


# ---------------------------------------------------------------- заготовки картинок

def on_blue(im, pad=0):
    bg = Image.new("RGBA", (im.width + 2 * pad, im.height + 2 * pad), BLUE + (255,))
    bg.alpha_composite(im.convert("RGBA"), (pad, pad))
    return bg.convert("RGB")


def coords():
    return json.load(open(R.BUILD + "/layout_coords.json"))


def layout_shot(name, nick="mimi_plays", png=None, game_caption="your game"):
    """Оверлей на нарисованной заглушке игры, с примерами текста покупателя."""
    import layouts as LY
    lc = coords()
    LY.COORDS[name].update({k: v for k, v in lc[name].items() if k != "canvas"})
    asset = next(a for a in LY.ASSETS if a.name == name)
    if asset.size == (1920, 1080) and name != "just_chatting":
        bg = LY.stub_game(caption=game_caption)
        C = LY.COORDS[name]
        if "webcam" in C:
            LY.stub_cam(bg, C["webcam"])
        if "chat" in C:
            LY.stub_chat(bg, C["chat"])
        if "avatar_zone" in C:
            bg, _ = LY.make_stub(asset)
            if game_caption != "your game":
                pass
        top = None
    else:
        bg, top = LY.make_stub(asset)
    src = png or (f"{R.BUILD}/layouts/{name}.png" if name in R.NICK_LAYOUTS else f"{R.PACK}/layouts/{name}.png")
    im = bg.convert("RGBA")
    ov = Image.open(src).convert("RGBA")
    im.alpha_composite(ov.crop((0, 0, im.width, im.height)))
    if top is not None:
        im.alpha_composite(top)
    C = lc[name]
    items = []
    if C.get("text_nick"):
        x, y, w, h = C["text_nick"]
        items.append(((x + 6, y, w, h), nick))
    if C.get("text_follower") and name != "just_chatting":
        items += [(C["text_follower"], "mittens"), (C["text_donation"], "yarn 5.00")]
    if items:
        im.alpha_composite(LY.stub_texts(im.size, items))
    return im.convert("RGB")


def alert_shot(name, viewer, compact=False):
    f = f"{R.PACK}/alerts/{name}{'_compact' if compact else ''}.png"
    im = on_blue(Image.open(f))
    d = ImageDraw.Draw(im)
    if compact:
        cx, cy, fs = 176 + 303, 160, 56
    else:
        cx, cy, fs = 400, 541, 54
    d.text((cx, cy - 4), viewer, font=ImageFont.truetype(FONT_HAND, fs), fill=INK, anchor="mm")
    return im


def frame_at(path, t, alpha=False, bg=None):
    fr = R.grab(path, t, alpha=alpha)
    if not alpha:
        return Image.fromarray(fr, "RGB")
    im = (bg.copy() if bg is not None else Image.new("RGB", (fr.shape[1], fr.shape[0]), BLUE)).convert("RGBA")
    im.alpha_composite(Image.fromarray(fr, "RGBA"))
    return im.convert("RGB")


def mascot(name, size):
    return Image.open(f"{R.ROOT}/mascot_{name}.png").convert("RGBA").resize((size, size), Image.LANCZOS)


# ---------------------------------------------------------------- 10 картинок

def p01_cover(s):
    w1 = letter(s.pt, "plushka", 130, 360, 250, key="c/t1", shadow=("line", 0.28))
    x2 = 130 + w1 + 120
    sz = fit_size("overlay pack", W - x2 - 120, 120)
    letter(s.pt, "stream", x2, 215, sz, key="c/t2", fill="accent")
    letter(s.pt, "overlay pack", x2, 215 + sz * 1.5, sz, key="c/t3", fill="accent")
    hero = Image.open(R.BUILD + "/masters/starting_soon.png")
    s.pic(hero, 120, 540, w=1960)
    s.pic(layout_shot("layout_facecam"), 2170, 540, w=710)
    s.pic(alert_shot("new_follower", "mimi_plays"), 2170, 1010, w=710)
    tape(s.pt, "c/tp1", 90, 520, w=170, h=70, rot=-14)
    tape(s.pt, "c/tp2", 2760, 990, w=150, h=62, rot=12)
    y = 1800
    s.text("animated screens - overlays - alerts", 130, y, 66)
    s.text("emotes - badges - panels - banners", 130, y + 112, 66)
    n = R.inventory()["_total"]["files"]
    wn = letter(s.pt, f"{n} files", 130, y + 330, 100, key="c/n", fill="rose", fill_tint=0.5)
    s.text("for obs studio and", 130 + wn + 90, y + 262, 50, ink="accent")
    s.text("streamlabs desktop", 130 + wn + 90, y + 346, 50, ink="accent")
    m = mascot("wave", 640)
    s.pastes.append((m, 2270, 1575))


def p02_inside(s):
    s.title("what's inside", "counted from the real files in the download")
    panels = count("08_Panels")
    rows = [
        (count("01_Screens/animated"), "animated screens", "starting, brb, ending, offline, 3 timers"),
        (count("02_Backgrounds/animated"), "looping backgrounds", "no text - for your own scenes"),
        (count("03_Overlays", ".webm"), "overlays and frames", "layouts, borders, webcam, chat"),
        (count("04_Alerts/big_800x600", ".webm") + count("04_Alerts/compact_800x220", ".webm"), "animated alerts",
         "6 events in 2 sizes + 6 sounds"),
        (2, "stinger transitions", "with sound, quiet or silent"),
        (count("06_Emotes/112px"), "emotes", "112, 56 and 28 px"),
        (count("07_Badges/sub_badges/72px") + count("07_Badges/bit_badges/72px"), "sub and bit badges",
         "72, 36 and 18 px"),
        (panels, "panels and dividers", "320 px wide, 2 heights + blanks"),
        (count("09_Branding"), "branding files", "avatar, banners, offline, schedule"),
        (count("10_Extras"), "extras", "icons, labels, buttons, poses"),
    ]
    x0, x1, y0, step = 130, 1620, 660, 290
    for i, (n, name, note) in enumerate(rows):
        x = x0 if i < 5 else x1
        y = y0 + (i % 5) * step
        letter(s.pt, str(n), x + 250, y, 112, key=f"in/n{i}", anchor="r", fill="accent" if i in (0, 3, 5) else "rose")
        s.text(name, x + 300, y - 46, 58, key=f"in/a{i}", max_w=1080)
        s.text(note, x + 302, y + 40, 36, key=f"in/b{i}", ink="rose", max_w=1080)
    stitches(s.pt, "in/sep", [(1560, 540), (1564, 1200), (1558, 1960)], False, ink="rose", dash=26, gap=18)
    tot = R.inventory()["_total"]
    s.text(f"{tot['files']} files  -  webm + png + mp3 / ogg  -  pdf install guide", 150, 2140, 52, ink="accent")
    s.pastes.append((mascot("joy", 400), 2540, 60))


def p03_screens(s):
    ns, nb = len(R.SCREENS), len(R.BGS)
    s.title("screens", f"{ns} animated screens + {nb} looping backgrounds  -  1920x1080  -  png stills included")
    names = R.SCREENS + R.BGS
    tw, gap, x0, y0, step = 670, 50, 85, 540, 545
    for i, n in enumerate(names):
        im = Image.open(f"{R.BUILD}/masters/{n}.png")
        s.pic(im, x0 + (i % 4) * (tw + gap), y0 + (i // 4) * step, w=tw, cap=n.replace("_", " "), cap_size=36)
    x, y = x0 + 3 * (tw + gap), y0 + 2 * step
    s.pastes.append((mascot("sleep", 400), x + 250, y - 20))
    s.text("10 second", x + 10, y + 120, 50, ink="accent")
    s.text("seamless", x + 10, y + 215, 50, ink="accent")
    s.text("loops", x + 10, y + 310, 50, ink="accent")


def p04_overlays(s):
    s.title("on your stream", "transparent overlays - your game, camera and chat show through")
    s.pic(layout_shot("layout_facecam"), 100, 520, w=1900)
    s.pic(layout_shot("layout_vtuber"), 2090, 520, w=800)
    s.pic(layout_shot("just_chatting"), 2090, 1050, w=800)
    import layouts as LY
    names = ["webcam_16x9", "webcam_4x3", "webcam_round_ears", "webcam_16x9_plushka", "chat_box", "only_screen_garland"]
    x, y, hh = 100, 1690, 360
    for n in names:
        if n == "only_screen_garland":
            w, _ = s.pic(layout_shot(n, game_caption=""), x, y, h=hh)
        else:
            w, _ = s.pic(layout_shot(n), x, y, h=hh, shadow=False)
        x += w + 44
    del LY
    s.text("2 game layouts - just chatting - 4 screen borders - 6 webcam frames - 2 chat boxes", 100, 2170, 50,
           ink="accent", max_w=2800)


def p05_alerts(s):
    s.title("alerts", "6 events  -  big and compact  -  animated webm with alpha  -  sounds included")
    evs = [("new_follower", "mimi_plays"), ("new_subscriber", "yarn_fan"), ("gift_sub", "cozy_owl"),
           ("donation", "mittens"), ("cheers", "pixel_tea"), ("raid", "night_cat")]
    tw, gap, x0, y0 = 720, 60, 360, 510
    for i, (n, v) in enumerate(evs):
        s.pic(alert_shot(n, v), x0 + (i % 3) * (tw + gap), y0 + (i // 3) * 590, w=tw)
    cw = 880
    for i, (n, v) in enumerate(evs[:3]):
        s.pic(alert_shot(n, v, compact=True), 105 + i * (cw + 75), 1720, w=cw)
    s.text("the name plate is empty in the files - your alert box writes the viewer's name", 105, 2130, 48, ink="accent", max_w=2790)
    s.pastes.append((mascot("donate_heart", 330), 20, 900))


def p06_emotes(s):
    ne = count("06_Emotes/112px")
    nsb, nbb = count("07_Badges/sub_badges/72px"), count("07_Badges/bit_badges/72px")
    s.title("emotes + badges", f"{ne} emotes  -  {nsb} sub badges  -  {nbb} bit badges  -  all twitch sizes")
    em = sorted(os.listdir(P + "/06_Emotes/112px"))
    faces = [f for f in em if "_txt_" not in f] + [f for f in em if "_txt_" in f]
    sz, gap, x0, y0 = 290, 60, 130, 520
    for i, f in enumerate(faces):
        im = Image.open(f"{P}/06_Emotes/112px/{f}").convert("RGBA").resize((sz, sz), Image.LANCZOS)
        s.pastes.append((im, x0 + (i % 8) * (sz + gap), y0 + (i // 8) * (sz + 70)))
    stitches(s.pt, "em/sep", [(130, 1290), (1500, 1296), (2870, 1288)], False, ink="rose", dash=26, gap=18)
    s.text("sub badges", 130, 1400, 56)
    subs = sorted(os.listdir(P + "/07_Badges/sub_badges/72px"))
    bits = sorted(os.listdir(P + "/07_Badges/bit_badges/72px"), key=lambda f: int(f.split("_")[1]))
    bs = 200
    for i, f in enumerate(subs):
        im = Image.open(f"{P}/07_Badges/sub_badges/72px/{f}").convert("RGBA").resize((bs, bs), Image.LANCZOS)
        s.pastes.append((im, 130 + i * (bs + 30), 1450))
        s.text(f.split("_")[1].lstrip("0").replace("m", " mo"), 130 + i * (bs + 30) + 46, 1450 + bs + 56, 34, ink="rose")
    s.text("bit badges", 1650, 1400, 56)
    for i, f in enumerate(bits):
        im = Image.open(f"{P}/07_Badges/bit_badges/72px/{f}").convert("RGBA").resize((bs, bs), Image.LANCZOS)
        s.pastes.append((im, 1650 + i * (bs + 34), 1450))
        s.text(f.split("_")[1], 1650 + i * (bs + 34) + 46, 1450 + bs + 56, 34, ink="rose")
    # настоящий размер на тёмном чате
    band = Image.new("RGBA", (2740, 300), (30, 30, 36, 255))
    x = 60
    for f in faces[:8] + faces[8:12]:
        for px in (112, 56, 28):
            im = Image.open(f"{P}/06_Emotes/{px}px/{f.replace('_112', f'_{px}')}").convert("RGBA")
            band.alpha_composite(im, (x, 150 - px // 2))
            x += px + 14
        x += 12
    s.pic(band.convert("RGB"), 130, 1830, w=2740, shadow=False)
    s.text("real size on a dark chat: 112, 56, 28 px", 130, 2200, 40, ink="accent")


def p07_panels(s):
    reg = sorted(os.listdir(P + "/08_Panels/regular_320x100"))
    tall = sorted(os.listdir(P + "/08_Panels/tall_320x160"))
    s.title("panels", f"{len(reg)} titles in 2 heights (320x100 and 320x160) + blank panels + dividers")
    pw, gap, x0, y0 = 640, 60, 130, 500
    for i, f in enumerate(reg[:20]):
        im = Image.open(f"{P}/08_Panels/regular_320x100/{f}").convert("RGBA").resize((pw, 200), Image.LANCZOS)
        s.pastes.append((im, x0 + (i % 4) * (pw + gap), y0 + (i // 4) * 236))
    y = y0 + 5 * 236 + 50
    stitches(s.pt, "pn/sep", [(130, y - 26), (1500, y - 20), (2870, y - 28)], False, ink="rose", dash=26, gap=18)
    picks = [f"{P}/08_Panels/tall_320x160/{tall[0]}", f"{P}/08_Panels/tall_320x160/{tall[len(tall) // 2]}",
             f"{P}/08_Panels/blank/panel_blank_1.png", f"{P}/08_Panels/blank/panel_blank_3.png"]
    for i, f in enumerate(picks):
        im = Image.open(f).convert("RGBA")
        im = im.resize((pw, im.height * 2), Image.LANCZOS)
        s.pastes.append((im, x0 + i * (pw + gap), y + 10))
    for i, f in enumerate(sorted(os.listdir(P + "/08_Panels/dividers"))):
        im = Image.open(f"{P}/08_Panels/dividers/{f}").convert("RGBA")
        im = im.resize((pw, im.height * 2), Image.LANCZOS)
        s.pastes.append((im, x0 + (2 + i) * (pw + gap), y + 230))
    s.text("tall version", x0 + 10, y + 392, 40, ink="accent")
    s.text("blank + dividers", x0 + 2 * (pw + gap) + 10, y + 392, 40, ink="accent")


def p08_branding(s):
    s.title("channel branding", "avatar - banners - offline screen - weekly schedule")
    B = P + "/09_Branding"
    s.pic(Image.open(B + "/avatar/avatar_round.png").convert("RGBA"), 130, 520, w=560, frame=False, shadow=False,
          cap="avatar")
    s.pic(Image.open(B + "/banners/banner_twitch_1200x480.png"), 800, 520, w=1400, cap="profile banner 1200x480")
    s.pic(Image.open(B + "/avatar/avatar_square.png"), 2330, 520, w=540)
    y = 1290
    s.pic(Image.open(B + "/banners/banner_youtube_2560x1440.png"), 130, y, w=880, cap="banner 2560x1440")
    s.pic(Image.open(B + "/offline_screen_1920x1080.png"), 1060, y, w=880, cap="offline screen")
    s.pic(Image.open(B + "/schedule/schedule_example_filled.png"), 1990, y, w=880, cap="schedule template")
    s.text("name plates are empty - add your own name", 130, 2150, 50, ink="accent")


def p09_animated(s):
    s.title("animated", "sketchy line that boils - 12 drawings per second - seamless loops")
    tw, gap, x0 = 670, 50, 85
    y = 520
    for i, t in enumerate((0.3, 2.4, 4.6, 7.3)):
        s.pic(frame_at(f"{P}/01_Screens/animated/stream_ending.webm", t), x0 + i * (tw + gap), y, w=tw)
    s.text("screens: 10 second loops", x0 + 6, y + 377 + 62, 42, ink="accent")
    y = 1010
    for i, t in enumerate((0.45, 1.0, 1.5, 2.6)):
        im = frame_at(f"{P}/04_Alerts/big_800x600/gift_sub.webm", t, alpha=True)
        s.pic(im.crop((0, 40, 800, 560)), x0 + i * (tw + gap), y, w=tw)
    s.text("alerts: pop in, play, leave - 4.5 seconds", x0 + 6, y + 436 + 62, 42, ink="accent")
    y = 1620
    import layouts as LY
    game = LY.stub_game(caption="")
    for i, t in enumerate((0.20, 0.40, 0.72, 1.25)):
        im = frame_at(f"{P}/05_Transitions/stinger_paw_no_sound_717ms.webm", t, alpha=True, bg=game)
        s.pic(im, x0 + i * (tw + gap), y, w=tw)
    s.text("stinger transitions: the paw covers the lens while the scene changes", x0 + 6, y + 377 + 62, 42, ink="accent")


def p10_setup(s):
    s.title("easy setup", "step-by-step pdf guide inside - you add the files by hand", sub_w=2250)
    steps = [("1", "unzip the pack"), ("2", "add webm files as media sources"), ("3", "put overlays above your game"),
             ("4", "type your name on the plates")]
    for i, (n, txt) in enumerate(steps):
        y = 640 + i * 230
        letter(s.pt, n, 150, y, 120, key=f"st/n{i}", fill="accent" if i % 2 else "rose")
        s.text(txt, 300, y - 20, 62, key=f"st/t{i}", max_w=1500)
    y = 1640
    s.text("made for", 150, y, 56, ink="accent")
    rows = ["obs studio", "streamlabs desktop", "streamelements + streamlabs alerts", "twitch emotes, badges and panels"]
    for i, r in enumerate(rows):
        paw_print(s.pt, f"st/p{i}", 170, y + 100 + i * 110 - 22, 0.9, rot=-8 + 7 * (i % 2))
        s.text(r, 260, y + 100 + i * 110, 56, key=f"st/r{i}", max_w=1520)
    pg = f"{R.BUILD}/docs/page_2.jpg"
    if os.path.exists(pg):
        s.pic(Image.open(pg), 1960, 560, w=900)
        tape(s.pt, "st/tp", 1930, 535, w=170, h=70, rot=-14)
    s.pastes.append((mascot("joy", 380), 2560, 70))
    s.text("webm vp9 + png + mp3 / ogg", 1960, 2040, 44, ink="rose")
    s.text("no extra plugins needed", 1960, 2120, 44, ink="rose")


PAGES = [("01_cover", p01_cover), ("02_whats_inside", p02_inside), ("03_screens", p03_screens),
         ("04_overlays_on_stream", p04_overlays), ("05_alerts", p05_alerts), ("06_emotes_badges", p06_emotes),
         ("07_panels", p07_panels), ("08_branding", p08_branding), ("09_animated", p09_animated),
         ("10_easy_setup", p10_setup)]


def cmd_images(a):
    tex = Textures(W, H, PALETTES["cream_rose"], seed=21)
    only = [int(x) for x in a.only.split(",")] if a.only else range(1, 11)
    for i in only:
        name, fn = PAGES[i - 1]
        s = Sheet(tex, i)
        fn(s)
        s.save(name)


def cmd_sheet(a):
    ims = [Image.open(f"{OUT}/{n}.jpg") for n, _ in PAGES]
    tw, th = 750, 562
    sh = Image.new("RGB", (5 * tw + 6 * 12, 2 * th + 3 * 12), (58, 42, 34))
    for i, im in enumerate(ims):
        sh.paste(im.resize((tw, th), Image.LANCZOS), (12 + (i % 5) * (tw + 12), 12 + (i // 5) * (th + 12)))
    sh.save(R.BUILD + "/listing_sheet.jpg", quality=88)
    th2 = Image.new("RGB", (5 * 250 + 6 * 8, 2 * 188 + 3 * 8), (255, 255, 255))     # как в миниатюрах поиска
    for i, im in enumerate(ims):
        th2.paste(im.resize((250, 188), Image.LANCZOS), (8 + (i % 5) * 258, 8 + (i // 5) * 196))
    th2.save(R.BUILD + "/listing_thumbs.jpg", quality=88)


# ---------------------------------------------------------------- видео витрины

def cmd_video(a):
    """16:9, 1920×1080, ~13 с, без звука: starting soon → (стингер) раскладка с алертом → (стингер) ending → обложка."""
    tmp = R.BUILD + "/video"
    os.makedirs(tmp, exist_ok=True)
    import layouts as LY
    lc = coords()["layout_facecam"]
    bg = LY.stub_game()
    LY.stub_cam(bg, lc["webcam"])
    LY.stub_chat(bg, lc["chat"])
    bg.save(tmp + "/game.png")
    x, y, w, h = lc["text_nick"]
    LY.stub_texts((1920, 1080), [((x + 6, y, w, h), "mimi_plays"), (lc["text_follower"], "mittens"),
                                 (lc["text_donation"], "yarn 5.00")]).save(tmp + "/texts.png")
    nm = Image.new("RGBA", (800, 600), (0, 0, 0, 0))
    ImageDraw.Draw(nm).text((400, 537), "mimi_plays", font=ImageFont.truetype(FONT_HAND, 54), fill=INK + (255,), anchor="mm")
    nm.save(tmp + "/name.png")
    cover = Image.open(f"{OUT}/01_cover.jpg")
    card = Image.new("RGB", (1920, 1080), (243, 231, 211))
    paper = Image.open(R.BUILD + "/masters/bg_embroidery.png").convert("RGB")
    card.paste(paper, (0, 0))
    c = cover.resize((1360, 1020), Image.LANCZOS)
    ImageDraw.Draw(card).rectangle([280 - 6, 30 - 6, 280 + 1360 + 5, 30 + 1020 + 5], fill=INK)
    card.paste(c, (280, 30))
    card.save(tmp + "/card.png")
    A, B, C_, D = 3.0, 4.6, 3.0, 2.6            # длительности частей
    vp = ["-c:v", "libvpx-vp9"]
    paw = f"{P}/05_Transitions/stinger_paw_no_sound_717ms.webm"
    blanket = f"{P}/05_Transitions/stinger_blanket_no_sound_733ms.webm"
    t1, t2, t3 = A - 0.717, A + B - 0.733, A + B + C_ - 0.717
    fc = (
        f"[0:v]trim=0:{A},setpts=PTS-STARTPTS,fps=30[a];"
        f"[3:v]setpts=PTS-STARTPTS+0.5/TB[al];"
        f"[1:v][2:v]overlay=shortest=1:format=auto[b0];[b0][4:v]overlay[b1];"
        f"[b1][al]overlay=x=330:y=170:eof_action=pass:format=auto[b2];"
        f"[b2][5:v]overlay=x=330:y=170:enable='between(t,1.15,4.35)'[b3];[b3]trim=0:{B},setpts=PTS-STARTPTS,fps=30[b];"
        f"[6:v]trim=2.0:{2.0 + C_},setpts=PTS-STARTPTS,fps=30[c];"
        f"[7:v]trim=0:{D},setpts=PTS-STARTPTS,fps=30[d];"
        f"[a][b][c][d]concat=n=4:v=1[m0];"
        f"[8:v]setpts=PTS-STARTPTS+{t1}/TB[s1];[9:v]setpts=PTS-STARTPTS+{t2}/TB[s2];[10:v]setpts=PTS-STARTPTS+{t3}/TB[s3];"
        f"[m0][s1]overlay=eof_action=pass:format=auto[m1];[m1][s2]overlay=eof_action=pass:format=auto[m2];"
        f"[m2][s3]overlay=eof_action=pass:format=auto,format=yuv420p[v]"
    )
    out = f"{OUT}/listing_video.mp4"
    cmd = ["ffmpeg", "-v", "error", "-y",
           "-i", f"{P}/01_Screens/animated/starting_soon.webm",
           "-loop", "1", "-framerate", "30", "-t", str(B + 1), "-i", tmp + "/game.png",
           *vp, "-stream_loop", "1", "-i", f"{R.BUILD}/layouts/layout_facecam.webm",
           *vp, "-i", f"{P}/04_Alerts/big_800x600/new_follower.webm",
           "-loop", "1", "-framerate", "30", "-t", str(B + 1), "-i", tmp + "/texts.png",
           "-loop", "1", "-framerate", "30", "-t", str(B + 1), "-i", tmp + "/name.png",
           "-i", f"{P}/01_Screens/animated/stream_ending.webm",
           "-loop", "1", "-framerate", "30", "-t", str(D + 1), "-i", tmp + "/card.png",
           *vp, "-i", paw, *vp, "-i", blanket, *vp, "-i", paw,
           "-filter_complex", fc, "-map", "[v]", "-an", "-t", str(A + B + C_ + D), "-c:v", "libx264", "-crf", "19",
           "-preset", "slow", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out]
    subprocess.run(cmd, check=True)
    from export import contact_sheet
    contact_sheet(out, R.BUILD + "/listing_video_sheet.jpg", every_s=0.5, cols=6, width=480)
    print(out, os.path.getsize(out) // 1024, "KB")


# ---------------------------------------------------------------- текст карточки товара

TITLE = ("Plushka Kitten Stream Overlay Pack, Animated Cozy Cat Twitch Overlays, Alerts, Emotes, Panels, "
         "Sketchy Pink Kawaii, OBS Streamlabs")
TAGS = ["stream overlay pack", "twitch overlay", "animated overlay", "cat stream overlay", "kitten overlay",
        "cozy stream pack", "kawaii overlay", "pink twitch overlay", "obs overlay", "twitch alerts", "twitch panels",
        "twitch emotes", "vtuber overlay"]


def cmd_text(a):
    assert len(TITLE) <= 140, len(TITLE)
    assert len(TAGS) == 13 and all(len(t) <= 20 for t in TAGS)
    inv = R.inventory()
    tot = inv["_total"]
    zmb = os.path.getsize(R.ZIP) / 2**20 if os.path.exists(R.ZIP) else tot["mb"]
    npan = count("08_Panels/regular_320x100")
    nov = count("03_Overlays", ".webm")
    d = f"""TITLE ({len(TITLE)} of 140 characters)
{TITLE}

TAGS (13, each up to 20 characters)
{", ".join(TAGS)}

DESCRIPTION

Meet Plushka - a small kitten with a notched ear, a pink patch over one eye and a teal scarf, who spends winter evenings on a windowsill. This is a complete animated stream pack built around her: screens, overlays, alerts, transitions, emotes, badges, panels and channel art, all in one sketchy line style with a limited palette of cream, rose, brown and one teal accent.

All the art is original and drawn programmatically, line by line - no image generators, no stock art. The line is redrawn for every drawing, so it gently "boils" like traditional animation, and the color is printed like a two-ink risograph.

WHAT YOU GET ({tot['files']} files, about {zmb:.0f} MB zip)

- {count("01_Screens/animated")} animated screens, 1920x1080, seamless 10 s loops: starting soon, be right back, stream ending, offline and 3 countdown screens (with an empty frame for your own timer text)
- {count("02_Backgrounds/animated")} looping backgrounds without text
- {nov} transparent overlay files: 2 full game layouts (with webcam + chat, and a VTuber version), a just chatting scene (2 versions), 4 screen borders, 6 webcam frames, 2 chat boxes
- 12 animated alerts: new follower, new subscriber, gift sub, donation, cheers, raid - each in a big (800x600) and a compact (800x220) size, 4.5 s, transparent
- 6 alert sounds and 2 transition sounds (MP3 + OGG)
- 2 stinger transitions (paw and knitted blanket), each with loud sound, quiet sound and no sound; transition points are in the file names
- {count("06_Emotes/112px")} emotes (8 faces + 8 word bubbles) in 112, 56, 28 px
- {count("07_Badges/sub_badges/72px")} subscriber badges and {count("07_Badges/bit_badges/72px")} bit badges in 72, 36, 18 px
- {npan} panels in two heights (320x100 and 320x160), blank panels and dividers
- Channel art: avatar (square, round, animated), Twitch profile banner 1200x480, YouTube banner 2560x1440, offline screen, weekly schedule template
- Extras: {count("10_Extras/icons")} icons, labels, strips, buttons and {count("10_Extras/plushka_poses_1024px")} Plushka poses as transparent PNG, to make your own things in the same style
- INSTALL.pdf and README.txt in simple English, with the exact positions of every window and name plate

Screens, backgrounds, overlays and alerts also come as static PNG files.

FORMATS

- Animated: WebM (VP9), 30 fps. Overlays, alerts and transitions have a transparent background (alpha channel).
- Static: PNG. Sounds: MP3 and OGG.
- Text on the art is in English and is part of the drawing.

WORKS WITH

- OBS Studio and Streamlabs Desktop (WebM as a media source)
- StreamElements and Streamlabs alert boxes (upload the WebM and the sound for each event)
- Twitch sizes for emotes, badges, panels and banners
You can stream to any platform your streaming program supports.

PLEASE READ BEFORE BUYING

- This is a digital download. Nothing will be shipped.
- There is no one-click import: you add the files to your scenes by hand. The PDF guide walks you through it.
- Name plates are empty: you add your own name with a text source (in OBS) or in an image editor (banners).
- The words on the screens ("starting soon", "be right back", "stream ending", "offline", "starting in") cannot be edited. For other wording use the text-free backgrounds.
- Countdown screens have an empty frame for the numbers; the countdown itself comes from a text source in your streaming program (the guide explains how).
- One color version is included (cream / rose / brown / teal).
- Because the file is larger than the marketplace download limit, you receive a small PDF with a download link to the full zip.

LICENSE

Personal use: for your own channels, including monetized streams and videos. You may not resell, share or redistribute the files, or use them in other products. Full text is in LICENSE.txt.

Sounds are CC0 recordings; credits are in CREDITS.txt.

Questions? Send a message before or after buying - happy to help with setup.
"""
    os.makedirs(OUT, exist_ok=True)
    open(f"{OUT}/etsy_listing.txt", "w", encoding="utf-8", newline="\r\n").write(d)
    print(len(TITLE), "chars title;", f"{OUT}/etsy_listing.txt")


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("images"); s.add_argument("--only", default="")
    sp.add_parser("video")
    sp.add_parser("sheet")
    sp.add_parser("text")
    a = ap.parse_args()
    globals()["cmd_" + a.cmd](a)


if __name__ == "__main__":
    main()
