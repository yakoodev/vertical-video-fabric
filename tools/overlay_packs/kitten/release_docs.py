"""Документы товара «Plushka Stream Pack»: README.txt, INSTALL.pdf, LICENSE.txt, CREDITS.txt.

    .venv/Scripts/python.exe tools/overlay_packs/kitten/release_docs.py            # всё, в _build/docs и в папку товара
    .venv/Scripts/python.exe tools/overlay_packs/kitten/release_docs.py --pages    # ещё и страницы PDF как jpg (посмотреть)

Текст инструкции описан один раз (SECTIONS) и выводится и в README.txt, и в PDF. Числа и координаты берутся
из реальных файлов: release.inventory(), _build/plates.json, _build/layout_coords.json, pack/alerts/stinger_*.json.
PDF: страницы — кремовая бумага набора (riso), заголовки — рукопись lettering.py, основной текст — Nunito Bold (OFL).
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import release as R  # noqa: E402

DOCS = ("README.txt", "LICENSE.txt", "CREDITS.txt", "INSTALL.pdf")
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
F_BODY = os.path.join(REPO, "vendor", "fonts", "Nunito-Bold.ttf")
F_HAND = os.path.join(REPO, "vendor", "fonts", "Caveat-Bold.ttf")
INK = (91, 58, 44)
ROSE = (216, 142, 147)
TEAL = (63, 135, 129)
PW, PH = 1240, 1754          # A4, 150 dpi


def facts():
    plates = json.load(open(R.BUILD + "/plates.json"))
    lc = json.load(open(R.BUILD + "/layout_coords.json"))
    st = {n: json.load(open(f"{R.PACK}/alerts/{n}.json")) for n in ("stinger_paw", "stinger_blanket")}
    return plates, lc, st, R.inventory()


def box(v):
    x, y, w, h = [int(round(i)) for i in v]
    return f"x {x}, y {y}, {w} x {h}"


def sections():
    plates, lc, st, inv = facts()
    tot = dict(inv["_total"])
    missing = [f for f in DOCS if not os.path.exists(f"{R.PRODUCT}/{f}")]      # сами документы тоже входят в счёт
    tot["files"] += len(missing)
    npan = len(os.listdir(R.PRODUCT + "/08_Panels/regular_320x100"))
    nblank = len(os.listdir(R.PRODUCT + "/08_Panels/blank"))
    ndiv = len(os.listdir(R.PRODUCT + "/08_Panels/dividers"))
    nposes = len(os.listdir(R.PRODUCT + "/10_Extras/plushka_poses_1024px"))
    S = []
    S.append(("welcome", "Plushka Stream Pack", [
        ("p", "Thank you for getting this pack! Plushka is a sketchy little kitten who lives on a winter windowsill. "
              "All the art is original and drawn programmatically, line by line - no image generators, no stock art."),
        ("p", f"The pack has {tot['files']} files ({tot['mb']:.0f} MB unzipped). Animated files are WebM (VP9), "
              "static files are PNG, sounds are MP3 and OGG. Canvas size is 1920 x 1080."),
        ("h", "What is in the folders"),
        ("t", [("01_Screens", "starting soon, be right back, stream ending, offline + 3 countdown screens"),
               ("02_Backgrounds", "4 looping backgrounds without text"),
               ("03_Overlays", "game layouts, screen borders, webcam frames, chat boxes, just chatting"),
               ("04_Alerts", "6 events in 2 sizes + sounds"),
               ("05_Transitions", "2 stinger transitions (loud sound / quiet sound / no sound)"),
               ("06_Emotes", "16 emotes in 112, 56, 28 px"),
               ("07_Badges", "6 sub badges and 5 bit badges in 72, 36, 18 px"),
               ("08_Panels", f"{npan} panels 320 x 100, the same {npan} in 320 x 160, {nblank} blank panels, {ndiv} dividers"),
               ("09_Branding", "avatar, banners, offline screen, schedule"),
               ("10_Extras", "icons, labels, strips, buttons, Plushka poses - to build your own things")]),
        ("h", "Good to know before you start"),
        ("b", "There is no one-click import file. You add the files to your streaming program by hand, "
              "following this guide. It usually takes 15-30 minutes."),
        ("b", "Name plates are empty on purpose: you put your own name on them with a text source."),
        ("b", "Screens, backgrounds, overlays and alerts also come as static PNG files, in case you want a lighter setup."),
        ("b", "Menu names below are from OBS Studio, Streamlabs Desktop, StreamElements and Twitch as we know them. "
              "They change from time to time - look for the closest name if something moved."),
    ]))
    S.append(("screens", "Screens and backgrounds", [
        ("p", "Folders 01_Screens and 02_Backgrounds. Every screen is a seamless 10 second loop."),
        ("h", "OBS Studio"),
        ("n", "Make a scene (for example 'Starting soon')."),
        ("n", "Sources > + > Media Source > Create new."),
        ("n", "Local File > Browse > pick the .webm file. Tick 'Loop'. Press OK."),
        ("n", "If the picture does not fill the canvas: right click the source > Transform > Fit to screen."),
        ("h", "Streamlabs Desktop"),
        ("n", "Sources > + > Media File (some versions call it Media Source) > Add Source."),
        ("n", "Browse to the .webm file, turn on 'Loop', press Done."),
        ("h", "Static version"),
        ("p", "Use the PNG from the 'static' folder with an Image source instead. Same look, no motion."),
        ("h", "Your name on the plate"),
        ("p", "Add a Text source above the screen, type your name and move it onto the empty paper plate. "
              "Plate position on the 1920 x 1080 canvas (left top corner x, y, then width x height):"),
        ("t", [(n, box(plates[n]["name_plate"])) for n in R.SCREENS]),
        ("p", "Colors that match the pack: brown #5b3a2c (text), rose #d88e93, teal #3f8781, cream #f3e7d3. "
              "Any handwriting font looks right; we used the free Google font Caveat in our examples "
              "(the font file is not part of this pack)."),
        ("br", ""),
        ("h", "Countdown screens"),
        ("p", "timer_perch, timer_clock and timer_sleepy have a big empty frame for the numbers. "
              "The pack does not contain a timer itself - the numbers come from a text source that you place on top:"),
        ("n", "Add the timer screen as a looped Media Source (as above)."),
        ("n", "Add a Text source above it and place it inside the empty frame."),
        ("n", "Make the text count down. In OBS Studio: Tools > Scripts > + > countdown.lua (it comes with OBS), "
              "then choose your text source and the time. In Streamlabs Desktop use any countdown widget or app "
              "that writes into a text source."),
        ("t", [(n, "clear area: " + box(plates[n]["timer_plate"])) for n in ("timer_perch", "timer_clock", "timer_sleepy")]),
    ]))
    lay_rows = []
    names = {"game": "game", "webcam": "webcam", "chat": "chat", "avatar_zone": "avatar zone",
             "text_nick": "name plate", "text_follower": "latest follower text", "text_donation": "latest donation text"}
    for n in ("layout_facecam", "layout_vtuber", "just_chatting"):
        for k, lab in names.items():
            if lc[n].get(k):
                lay_rows.append((f"{n} - {lab}", box(lc[n][k])))
        if n == "just_chatting":
            c = lc[n]["avatar_circle"]
            lay_rows.append((f"{n} - round camera window", f"center x {c['cx']}, y {c['cy']}, radius {c['r']}"))
    brd = [(n, "game area: " + box(lc[n]["game"])) for n in ("only_screen_stitch", "only_screen_tape", "only_screen_knit")]
    brd.append(("only_screen_garland", "full screen; the garland covers about 150 px at the top"))
    cams = []
    for n in ("webcam_16x9", "webcam_4x3", "webcam_16x9_plushka", "webcam_4x3_plushka", "chat_box", "chat_box_paper"):
        c = lc[n]
        cams.append((n, f"file {c['canvas'][0]} x {c['canvas'][1]}, window " + box(c["opening"])))
    for n in ("webcam_round", "webcam_round_ears"):
        c = lc[n]
        o = c["opening_circle"]
        cams.append((n, f"file {c['canvas'][0]} x {c['canvas'][1]}, round window center x {o['cx']}, y {o['cy']}, "
                        f"radius {o['r']}"))
    S.append(("overlays", "Overlays on top of your game", [
        ("p", "Folder 03_Overlays. These files are transparent: the middle is empty and your game, camera and chat "
              "show through. Loops are 5 seconds (just chatting: 10 seconds)."),
        ("h", "How to add"),
        ("n", "Add the .webm as a looped Media Source (OBS Studio) or Media File (Streamlabs Desktop)."),
        ("n", "In the Sources list drag it ABOVE your game capture and camera, so it sits on top of them."),
        ("n", "Resize your camera and chat so they sit inside the windows. Numbers are below."),
        ("img", "layout"),
        ("h", "Full layouts 1920 x 1080 (x, y of the left top corner, then width x height)"),
        ("t", lay_rows),
        ("p", "'Latest follower' and 'latest donation' plates are empty: put a text source or a label widget from "
              "your alert service there. If you do not need them, just leave them empty."),
        ("p", "just_chatting comes in two versions: with a transparent round window for your camera, and "
              "'solid_background' with the circle filled - for avatars or pictures placed on top."),
        ("h", "Screen borders (no camera, only a frame around the game)"),
        ("t", brd),
        ("h", "Webcam frames and chat boxes"),
        ("p", "These are small files. Put the frame above your camera and scale both together. "
              "For the chat box, add your chat as a Browser source and place it inside the window. "
              "Window position inside each file:"),
        ("t", cams),
        ("p", "For round frames, crop your camera to a square and place it under the frame; in OBS Studio you can add "
              "an Image Mask/Blend filter with a circle if the corners stick out."),
    ]))
    tr = []
    for n in ("stinger_paw", "stinger_blanket"):
        m = st[n]
        tr.append((n, f"length {m['duration_ms']} ms, transition point {m['transition_point_ms']} ms"))
    S.append(("transitions", "Stinger transitions", [
        ("p", "Folder 05_Transitions. A stinger covers the whole screen for a moment while the scene changes behind it: "
              "Plushka's paw lands on the lens, or a knitted blanket flies across."),
        ("p", "Each one comes in three files: with a louder sound, with a quiet sound and with no sound. "
              "The transition point is written in the file name and in transition_points.txt."),
        ("t", tr),
        ("h", "OBS Studio"),
        ("n", "Scene Transitions dock > + > Stinger. Give it a name."),
        ("n", "Video File > Browse > pick the stinger .webm."),
        ("n", "Transition Point Type: Time (milliseconds). Transition Point: the number from the table."),
        ("n", "To hear the sound yourself set Audio Monitoring to 'Monitor and Output'. Press OK."),
        ("h", "Streamlabs Desktop"),
        ("n", "Scene Transitions (gear icon above the scenes) > Add Transition > Type: Stinger."),
        ("n", "Pick the .webm and type the transition point in milliseconds."),
        ("p", "Sounds are also included as separate MP3/OGG files in 'sound_only' if you prefer to mix them yourself."),
    ]))
    S.append(("alerts", "Alerts and sounds", [
        ("p", "Folder 04_Alerts. Six events: new follower, new subscriber, gift sub, donation, cheers, raid. "
              "Two sizes: big 800 x 600 (Plushka + title + name plate) and compact 800 x 220 (face + title + name ribbon). "
              "Each alert plays once for 4.5 seconds: it appears, holds, and leaves. Transparent WebM."),
        ("p", "The name plate is empty - your alert service writes the viewer's name there."),
        ("h", "StreamElements"),
        ("n", "Open your overlay editor, add or select the AlertBox widget."),
        ("n", "Open an event (Follower, Subscriber, Tip, Cheer, Raid) and its settings."),
        ("n", "Video/Image: upload the .webm for that event. Sound: upload the .mp3 from 'sounds'."),
        ("n", "Set the alert duration to about 4.5 seconds so the text leaves together with the animation."),
        ("n", "Choose the layout where text sits on top of the image, keep only the name in the message "
              "(for example {name}) and move the text down onto the plate."),
        ("h", "Streamlabs"),
        ("n", "Dashboard > Alert Box. Open an alert type (Follows, Subscriptions, Donations, Bits, Raids)."),
        ("n", "Image: upload the .webm. Sound: upload the .mp3. Alert Duration: 4.5 s."),
        ("n", "Layout: text over image. Message template: {name}. Adjust the text size and position to the plate."),
        ("h", "Where the name plate is"),
        ("t", [("big 800 x 600", "x 180, y 501, 440 x 80 (centered, near the bottom)"),
               ("compact 800 x 220", "x 176, y 118, 606 x 84 (right of the face, lower half)")]),
        ("p", "Alert editors position text in their own way, so the name may need a small nudge "
              "(text size, vertical offset or custom CSS) to land exactly on the plate. "
              "Dark brown text #5b3a2c reads best on it."),
        ("h", "Sounds"),
        ("p", "One sound per event (MP3 and OGG, same sound), 4.5 seconds long and timed to the animation. "
              "They are separate files, so you can use your own sounds instead or change the volume "
              "in the alert settings."),
    ]))
    S.append(("twitch", "Twitch and channel art", [
        ("h", "Emotes - 06_Emotes"),
        ("p", "16 emotes: 8 Plushka faces and 8 word bubbles. Sizes 112, 56 and 28 px, transparent PNG. "
              "Creator Dashboard > Viewer Rewards > Emotes > upload. "
              "Twitch lets you upload emotes when your channel is Affiliate or Partner."),
        ("h", "Badges - 07_Badges"),
        ("p", "Subscriber badges for 1, 3, 6, 9, 12 and 24 months and bit badges for 1, 100, 1000, 5000 and 10000 bits. "
              "Sizes 72, 36 and 18 px. Creator Dashboard > Viewer Rewards > Badges. "
              "Which badge slots you can fill depends on your Twitch status."),
        ("h", "Panels - 08_Panels"),
        ("p", "Go to your channel > About > turn on 'Edit Panels' > + > Add a Text or Image Panel > Add Image. "
              "'regular' panels are 320 x 100, 'tall' are 320 x 160. 'blank' panels have no text - "
              "add your own title in any image editor. Dividers are thin decorative lines for between sections."),
        ("h", "Branding - 09_Branding"),
        ("t", [("avatar_square / avatar_round", "800 x 800 profile picture"),
               ("avatar_animated.webm", "2.5 s loop, 800 x 800, for places that accept video"),
               ("banner_twitch_1200x480", "Twitch profile banner, name plate is empty"),
               ("banner_youtube_2560x1440", "YouTube channel banner; key content is kept in the central safe area"),
               ("offline_screen_1920x1080", "Twitch 'video player banner' shown when you are offline"),
               ("schedule_template", "empty weekly schedule 1920 x 1080 - type your times in an image editor"),
               ("schedule_example_filled", "only an example of how a filled schedule can look")]),
        ("p", "Twitch: Creator Dashboard > Settings > Channel > Brand for the profile picture, profile banner "
              "and video player banner. Banners and the offline screen have empty name plates - add your name "
              "in any image editor before uploading."),
        ("h", "Extras - 10_Extras"),
        ("p", f"Icons, labels, strips, buttons and {nposes} Plushka poses (1024 px, transparent). Use them to make your own "
              "panels, thumbnails or extra scenes in the same style."),
    ]))
    S.append(("faq", "Questions and answers", [
        ("q", "The overlay has a black background instead of being transparent."),
        ("p", "Make sure you used the .webm from 03_Overlays, 04_Alerts or 05_Transitions (screens and backgrounds "
              "are not transparent by design). In the Media Source settings try turning off "
              "'Use hardware decoding when available'. Update OBS Studio / Streamlabs Desktop to a recent version."),
        ("q", "The animation stops after one play."),
        ("p", "Tick 'Loop' in the source settings. Alerts and stingers are meant to play once."),
        ("q", "The picture is too small or does not fill the screen."),
        ("p", "The files are 1920 x 1080. If your canvas is a different size: right click > Transform > Fit to screen."),
        ("q", "My computer struggles with many animated sources."),
        ("p", "Use the static PNG versions for some of them (screens, backgrounds, overlays)."),
        ("q", "Can I change the texts 'starting soon', 'be right back' and so on?"),
        ("p", "These words are drawn into the picture and cannot be edited. For your own wording use a background "
              "from 02_Backgrounds and add your text on top."),
        ("q", "Can I change the colors?"),
        ("p", "The pack comes in one color set (cream, rose, brown, teal). You can add a Color Correction filter "
              "in OBS to shift the hue, but that is your own experiment."),
        ("q", "Does it work on Mac? With YouTube, Kick or other platforms?"),
        ("p", "The files are standard WebM, PNG, MP3 and OGG. Anything that OBS Studio or Streamlabs Desktop can show, "
              "you can stream to any platform. Emote, badge and panel sizes follow Twitch requirements."),
        ("q", "What am I allowed to do with the pack?"),
        ("p", "Use it on your own channels, including monetized streams and videos. Do not resell, share or "
              "re-upload the files. The full text is in LICENSE.txt."),
        ("q", "Something is missing or broken."),
        ("p", "Write to the shop where you bought the pack - please include the file name and what program you use."),
    ]))
    return S


LICENSE = """PLUSHKA STREAM PACK - LICENSE (personal use)

By downloading or using these files you agree to the terms below.

YOU MAY
- use the files on your own channels and profiles (Twitch, YouTube, Kick and similar),
  including monetized streams, videos, clips and channel pages;
- resize, crop, recolor and combine the files for your own channels;
- keep backup copies for yourself.

One purchase covers one streamer (one person or one channel brand).

YOU MAY NOT
- resell, sublicense, give away, share or re-upload the files, in original or edited form;
- include the files in another product, template, pack or asset library, free or paid;
- offer the files (or edits of them) as a service to other streamers;
- claim that you created the artwork, or register it as a trademark or logo;
- use the files to train or fine-tune machine learning / AI models;
- use the artwork on physical or digital merchandise for sale.

OWNERSHIP
The artwork, the Plushka character and all files remain the property of their creator.
You receive a non-exclusive, non-transferable license to use them as described above.

NO WARRANTY
The files are provided "as is". Streaming programs and platforms change over time;
the creator cannot guarantee that every file will work with every program version.

THIRD-PARTY MATERIAL
Fonts and sounds used in this pack are listed in CREDITS.txt together with their licenses.
"""


def credits_text():
    src = open(R.PACK + "/sounds/SOUND_CREDITS.txt", encoding="utf-8").read().strip().splitlines()
    snd = [ln for ln in src if " - " in ln]
    return "\n".join([
        "PLUSHKA STREAM PACK - CREDITS",
        "",
        "ARTWORK",
        "All artwork and animation is original: drawn programmatically, without image generators",
        "and without third-party images. Titles are the pack's own drawn alphabet, not a font.",
        "",
        "FONTS (SIL Open Font License 1.1 - https://openfontlicense.org)",
        "- Caveat Bold - Copyright 2014 The Caveat Project Authors (https://github.com/googlefonts/caveat).",
        "  Used only for the example text in 09_Branding/schedule/schedule_example_filled.png.",
        "- Nunito Bold - Copyright 2014 The Nunito Project Authors (https://github.com/googlefonts/nunito).",
        "  Used only for the body text of INSTALL.pdf.",
        "The fonts are rendered into the images; no font files are included in this pack.",
        "",
        "SOUNDS (all CC0 1.0 - public domain, https://creativecommons.org/publicdomain/zero/1.0/)",
        "The alert and transition sounds were mixed from these source recordings:",
        *["- " + ln for ln in snd],
        "",
    ]) + "\n"


# ---------------------------------------------------------------- README.txt

def readme_text(S):
    out = ["PLUSHKA STREAM PACK - README", "=" * 60, "",
           "A nicer looking version of this guide with pictures is in INSTALL.pdf.", ""]
    for _, title, items in S:
        out += ["", title.upper(), "-" * len(title)]
        num = 0
        for kind, v in items:
            if kind != "n":
                num = 0
            if kind == "p":
                out += ["", *wrap_txt(v)]
            elif kind == "h":
                out += ["", "## " + v]
            elif kind == "b":
                out += wrap_txt(v, "  - ", "    ")
            elif kind == "n":
                num += 1
                out += wrap_txt(v, f"  {num}. ", "     ")
            elif kind == "q":
                out += ["", *wrap_txt(v, "Q: ", "   ")]
            elif kind == "br":
                pass
            elif kind == "t":
                kw = max(len(k) for k, _ in v) + 2
                for k, val in v:
                    out += wrap_txt(val, "  " + k.ljust(kw), " " * (kw + 2))
    return "\r\n".join(out) + "\r\n"


def wrap_txt(text, first="", rest="", width=92):
    words, lines, cur = text.split(), [], first
    for w in words:
        if len(cur) + len(w) + 1 > width and cur.strip():
            lines.append(cur.rstrip())
            cur = rest
        cur += w + " "
    lines.append(cur.rstrip())
    return lines


# ---------------------------------------------------------------- INSTALL.pdf

class Pdf:
    """Страницы A4: бумага и рукописные заголовки — riso/lettering, основной текст — PIL поверх."""

    def __init__(self):
        from riso import PALETTES, Textures
        self.tex = Textures(PW, PH, PALETTES["cream_rose"], seed=11)
        self.pages = []
        self.n = 0

    def new_page(self, title, cont=False):
        from riso import Canvas, Pen
        from lettering import fit_size, letter
        from kit import paw_print, stitches, tape
        self.n += 1
        cv = Canvas(self.tex, opaque=True)
        pen = Pen(cv, self.n, 3.6, amp=0.8)
        size = fit_size(title.lower(), PW - 330, 44)
        letter(pen, title.lower(), 96, 150, size, key=f"T{self.n}", shadow=("line", 0.28))
        if cont:
            letter(pen, "continued", 100, 196, 17, style="pen", key=f"c{self.n}", ink="accent")
        stitches(pen, f"hr{self.n}", [(92, 214), (500, 217), (PW - 96, 213)], False, ink="rose", dash=16, gap=11)
        tape(pen, f"tp{self.n}", PW - 190, 70, w=110, h=44, rot=-10)
        paw_print(pen, f"pw{self.n}a", PW - 150, PH - 96, 0.55, rot=-10)
        paw_print(pen, f"pw{self.n}b", PW - 104, PH - 78, 0.55, rot=12)
        letter(pen, f"plushka stream pack  -  page {self.n}", 96, PH - 70, 15, style="pen", key=f"f{self.n}", ink="rose")
        self.im = Image.fromarray(cv.rgb8(), "RGB")
        self.d = ImageDraw.Draw(self.im)
        self.y = 250
        self.title = title
        self.pages.append(self.im)

    def need(self, h):
        if self.y + h > PH - 120:
            self.new_page(self.title, cont=True)

    def lines(self, text, font, width):
        words, out, cur = text.split(), [], ""
        for w in words:
            t = (cur + " " + w).strip()
            if self.d.textlength(t, font=font) > width and cur:
                out.append(cur)
                cur = w
            else:
                cur = t
        out.append(cur)
        return out

    def para(self, text, x=96, width=PW - 192, size=23, fill=INK, bullet=None, gap=12):
        f = ImageFont.truetype(F_BODY, size)
        lh = int(size * 1.42)
        ind = 40 if bullet else 0
        ls = self.lines(text, f, width - ind)
        self.need(lh * len(ls) + gap)
        if bullet == "dot":
            self.d.ellipse([x + 10, self.y + lh * 0.38, x + 21, self.y + lh * 0.38 + 11], fill=ROSE)
        elif bullet:
            self.d.text((x + 4, self.y), bullet, font=f, fill=TEAL)
        for ln in ls:
            self.d.text((x + ind, self.y), ln, font=f, fill=fill)
            self.y += lh
        self.y += gap

    def heading(self, text):
        f = ImageFont.truetype(F_BODY, 27)
        self.need(120)
        self.y += 12
        self.d.text((96, self.y), text, font=f, fill=TEAL)
        w = self.d.textlength(text, font=f)
        self.d.line([96, self.y + 40, 96 + w, self.y + 41], fill=ROSE, width=3)
        self.y += 54

    def table(self, rows):
        f1, f2 = ImageFont.truetype(F_BODY, 20), ImageFont.truetype(F_BODY, 20)
        kw = min(max(self.d.textlength(k, font=f1) for k, _ in rows) + 34, 520)
        lh = 29
        for i, (k, v) in enumerate(rows):
            ls = self.lines(v, f2, PW - 192 - kw - 30)
            kl = self.lines(k, f1, kw - 24)
            h = lh * max(len(ls), len(kl)) + 12
            self.need(h + 4)
            if i % 2 == 0:
                self.d.rounded_rectangle([96, self.y - 4, PW - 96, self.y + h - 6], 10, fill=(238, 214, 200))
            for j, ln in enumerate(kl):
                self.d.text((112, self.y + j * lh), ln, font=f1, fill=(150, 84, 90))
            for j, ln in enumerate(ls):
                self.d.text((112 + kw, self.y + j * lh), ln, font=f2, fill=INK)
            self.y += h
        self.y += 14

    def image(self, im, max_w=PW - 192, max_h=520):
        k = min(max_w / im.width, max_h / im.height, 1.0)
        im = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
        self.need(im.height + 30)
        x = (PW - im.width) // 2
        self.d.rectangle([x - 4, self.y - 4, x + im.width + 3, self.y + im.height + 3], outline=INK, width=4)
        self.im.paste(im.convert("RGB"), (x, self.y))
        self.y += im.height + 28


def layout_diagram():
    """layout_facecam на нарисованной заглушке игры + подписи окон (для PDF и витрины)."""
    import layouts as LY
    lc = json.load(open(R.BUILD + "/layout_coords.json"))["layout_facecam"]
    bg = LY.stub_game(caption="")
    LY.stub_cam(bg, lc["webcam"])
    LY.stub_chat(bg, lc["chat"])
    ov = Image.open(R.BUILD + "/layouts/layout_facecam.png").convert("RGBA")
    im = bg.convert("RGBA")
    im.alpha_composite(ov)
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(F_BODY, 44)
    for key, lab in (("game", "GAME"), ("webcam", "WEBCAM"), ("chat", "CHAT")):
        x, y, w, h = lc[key]
        cx, cy = (x + w / 2, y + h / 2) if key != "game" else (700, 480)
        tw = d.textlength(lab, font=f)
        d.rounded_rectangle([cx - tw / 2 - 18, cy - 34, cx + tw / 2 + 18, cy + 34], 14, fill=(243, 231, 211))
        d.text((cx, cy), lab, font=f, fill=INK, anchor="mm")
    f2 = ImageFont.truetype(F_BODY, 30)
    for key, lab in (("text_nick", "your name"), ("text_follower", "text"), ("text_donation", "text")):
        x, y, w, h = lc[key]
        d.text((x + w / 2, y + h / 2), lab, font=f2, fill=(150, 84, 90), anchor="mm")
    return im.convert("RGB")


def build_pdf(S, path, dump_pages=False):
    pdf = Pdf()
    for i, (key, title, items) in enumerate(S):
        pdf.new_page(title)
        if key == "welcome":
            m = Image.open(R.ROOT + "/mascot_wave.png").convert("RGBA")
            m = m.resize((300, 300), Image.LANCZOS)
            pdf.im.paste(m, (PW - 400, 228), m)
            f = ImageFont.truetype(F_BODY, 30)
            pdf.d.text((96, 258), "Install guide", font=f, fill=TEAL)
            pdf.y = 320
        num = 0
        for kind, v in items:
            if kind != "n":
                num = 0
            narrow = key == "welcome" and pdf.n == 1 and pdf.y < 520
            width = PW - 192 - (330 if narrow else 0)
            if kind == "p":
                pdf.para(v, width=width)
            elif kind == "h":
                pdf.heading(v)
            elif kind == "b":
                pdf.para(v, bullet="dot", gap=8)
            elif kind == "n":
                num += 1
                pdf.para(v, bullet=f"{num}.", gap=6)
            elif kind == "q":
                pdf.need(130)
                pdf.y += 8
                pdf.para(v, fill=(150, 84, 90), size=24, gap=2)
            elif kind == "t":
                pdf.table(v)
            elif kind == "img":
                pdf.y += 14
                pdf.image(layout_diagram())
            elif kind == "br":
                pdf.new_page(title, cont=True)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pdf.pages[0].save(path, save_all=True, append_images=pdf.pages[1:], resolution=150.0, quality=88,
                      title="Plushka Stream Pack - Install guide")
    if dump_pages:
        for i, p in enumerate(pdf.pages):
            p.resize((PW * 3 // 4, PH * 3 // 4), Image.LANCZOS).save(f"{R.BUILD}/docs/page_{i + 1}.jpg", quality=85)
    return len(pdf.pages)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", action="store_true")
    a = ap.parse_args()
    out = R.BUILD + "/docs"
    os.makedirs(out, exist_ok=True)
    S = sections()
    open(out + "/README.txt", "w", encoding="utf-8", newline="").write(readme_text(S))
    open(out + "/LICENSE.txt", "w", encoding="utf-8", newline="\r\n").write(LICENSE)
    open(out + "/CREDITS.txt", "w", encoding="utf-8", newline="\r\n").write(credits_text())
    n = build_pdf(S, out + "/INSTALL.pdf", a.pages)
    for f in ("README.txt", "LICENSE.txt", "CREDITS.txt", "INSTALL.pdf"):
        R._cp(f"{out}/{f}", f"{R.PRODUCT}/{f}")
    print("pdf pages:", n, "size", os.path.getsize(out + "/INSTALL.pdf") // 1024, "KB")


if __name__ == "__main__":
    main()
