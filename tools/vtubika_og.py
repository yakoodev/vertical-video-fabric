"""Превью ссылок (og:image 1200x630) для vtubika.store в новом дизайне сайта.

Только настоящие арты владельца (F:/storeforge/output/owner-arts/кошкаN.png) + код:
фон, плашки, узоры, текст — HTML/SVG, рендер одним headless Chromium по CDP.

Запуск (python из .venv основного репо):
  python tools/vtubika_og.py ref      # скриншоты сайта (светлая/тёмная тема) -> OUT/ref
  python tools/vtubika_og.py render   # concept_a/*.png, concept_b/*.png, sheet_*.jpg, tg_mock_*.jpg
  python tools/vtubika_og.py render --only b --pages og-v4,catalog
"""
from __future__ import annotations

import argparse
import base64
import html
import io
import json
import os
import shutil
import subprocess
import tempfile
import time
from functools import lru_cache
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
FONTS = ROOT / "vendor" / "fonts"          # Manrope, Nunito — OFL, лежат локально
ARTS = Path("F:/storeforge/output/owner-arts")  # ТОЛЬКО кошка1..18 — арты художника
OUT = Path("D:/vvf-offload/vtubika/og")
SITE = "https://vtubika.store"
W, H = 1200, 630
MAX_PNG = 300 * 1024


# ---------------------------------------------------------------- Chromium по CDP
def find_chrome() -> Path:
    base = Path(os.environ["LOCALAPPDATA"]) / "ms-playwright"
    cands = sorted(base.glob("chromium-*/chrome-win*/chrome.exe"), key=lambda p: int(p.parts[-3].split("-")[1]))
    if not cands:
        raise SystemExit("не найден chromium в %LOCALAPPDATA%/ms-playwright")
    return cands[-1]


class Chrome:
    """Один headless Chromium на весь прогон; закрывается только свой PID."""

    def __init__(self):
        import warnings

        from websockets.sync.client import connect

        warnings.filterwarnings("ignore", message=r"connect\(\) must be used")

        self.prof = Path(tempfile.mkdtemp(prefix="vtog_"))
        self.proc = subprocess.Popen(
            [str(find_chrome()), "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.prof}",
             "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--hide-scrollbars",
             "--force-color-profile=srgb", "--allow-file-access-from-files", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port_file = self.prof / "DevToolsActivePort"
        for _ in range(200):
            if port_file.exists() and port_file.read_text().strip():
                break
            time.sleep(0.05)
        port = port_file.read_text().split()[0]
        import urllib.request

        for _ in range(100):
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json"))
                page = next(t for t in tabs if t["type"] == "page")
                break
            except Exception:
                time.sleep(0.1)
        self.ws = connect(page["webSocketDebuggerUrl"], max_size=None, open_timeout=20)
        self._id = 0
        self.send("Page.enable")
        self.send("Runtime.enable")

    def send(self, method, **params):
        self._id += 1
        my = self._id
        self.ws.send(json.dumps({"id": my, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv(timeout=120))
            if msg.get("id") == my:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def eval(self, expr, await_promise=True):
        r = self.send("Runtime.evaluate", expression=expr, awaitPromise=await_promise, returnByValue=True)
        return r.get("result", {}).get("value")

    def viewport(self, w, h, dpr=1, mobile=False):
        self.send("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=dpr, mobile=mobile)

    def goto(self, url, settle=1.5):
        self.send("Page.navigate", url=url)
        for _ in range(300):
            if self.eval("document.readyState") == "complete":
                break
            time.sleep(0.1)
        self.eval("document.fonts.ready.then(()=>1)")
        time.sleep(settle)

    def set_html(self, doc: str, settle=0.15):
        tree = self.send("Page.getFrameTree")
        self.send("Page.setDocumentContent", frameId=tree["frameTree"]["frame"]["id"], html=doc)
        self.eval("Promise.all([document.fonts.ready, ...[...document.images].map(i=>i.decode().catch(()=>0))]).then(()=>1)")
        time.sleep(settle)

    def shot(self, w=None, h=None, full=False) -> Image.Image:
        kw = {"format": "png"}
        if full:
            kw["captureBeyondViewport"] = True
            hh = self.eval("Math.min(document.documentElement.scrollHeight, 9000)")
            kw["clip"] = {"x": 0, "y": 0, "width": w, "height": hh, "scale": 1}
        elif w:
            kw["clip"] = {"x": 0, "y": 0, "width": w, "height": h, "scale": 1}
        data = self.send("Page.captureScreenshot", **kw)["data"]
        return Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")

    def close(self):
        try:
            self.send("Browser.close")
        except Exception:
            pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()  # только свой PID
        shutil.rmtree(self.prof, ignore_errors=True)


# ---------------------------------------------------------------- ref: снимки сайта
REF_PAGES = {
    "home": "/", "catalog": "/catalog", "guides": "/guides", "how": "/how-it-works",
    "request": "/request-model", "zakazat": "/zakazat-vtube-model", "for_authors": "/for-authors",
    "creators": "/creators", "partners": "/partners", "reviews": "/reviews", "support": "/support",
    "kupit_vtube": "/kupit-vtube-model", "kupit_live2d": "/kupit-live2d-model", "vts": "/modeli-dlya-vtube-studio",
}


def cmd_ref(args):
    out = OUT / "ref"
    out.mkdir(parents=True, exist_ok=True)
    c = Chrome()
    texts = {}
    try:
        c.viewport(1440, 900)
        c.goto(SITE + "/")
        model = c.eval("(()=>{const a=[...document.querySelectorAll('a[href^=\"/model/\"]')][0];return a&&a.getAttribute('href')})()")
        pages = dict(REF_PAGES)
        if model:
            pages["model"] = model
        for scheme in ("dark", "light"):
            c.eval(f"localStorage.setItem('sf-scheme','{scheme}')")
            for name, path in pages.items():
                c.goto(SITE + path, settle=2.0)
                c.shot(1440, 900).save(out / f"{name}_{scheme}.png")
                if scheme == "dark":
                    c.shot(1440, full=True).save(out / f"{name}_{scheme}_full.jpg", quality=80)
                    texts[name] = c.eval("""(()=>{const q=s=>[...document.querySelectorAll(s)].map(e=>e.innerText.trim()).filter(Boolean);
                        return {title:document.title, h1:q('h1'), h2:q('h2').slice(0,12), lead:q('main p').slice(0,8),
                        og:(document.querySelector('meta[property="og:image"]')||{}).content}})()""")
                print(scheme, name, flush=True)
        (out / "texts.json").write_text(json.dumps(texts, ensure_ascii=False, indent=1), encoding="utf-8")
    finally:
        c.close()


# ---------------------------------------------------------------- бренд (брендбук сайта)
# Шрифты и логотип C5 берутся с сайта (только чтение), кладутся в OUT/assets.
BRAND_SRC = Path("F:/storeforge/.claude/worktrees/agent-a1a742684e4fb6e67/apps/web/public/vtubika")
ASSETS = OUT / "assets"
BUILD = OUT / "_build"
BRAND_FILES = ["fonts/manrope-cyr-v1.woff2", "fonts/manrope-lat-v1.woff2", "fonts/nunito-cyr-v1.woff2",
               "fonts/nunito-lat-v1.woff2", "brand/logo-c5-dark.svg", "brand/logo-c5.svg",
               "brand/wordmark-c5-dark.svg", "brand/wordmark-c5.svg"]

INK = "#05080d"
DARK = dict(bg="#0b1018", glow="#17324f", surf="#141a24", surf2="#1c2432", text="#f4f6fa", text2="#b3bccb")
LIGHT = dict(bg="#f6f1e7", glow="#ffb38a", surf="#fffdf8", text="#1d1a16", text2="#5a5346", acc_text="#b23a0a")
ACC, ACC_HI, ACC_SHADE, ACC_DEEP = "#ff6a2b", "#ff8a4c", "#ee4f14", "#8f300b"
MINT, LILAC, SKY, PINK, LEMON, LIME = "#7fe6cf", "#bba3ff", "#8db8ff", "#ff9fc9", "#ffd84d", "#a5ec7c"
# UI-обводка/тень/скругление из брендбука (2px / 0 4px 0 / 22px) увеличены ~1.5x:
# превью смотрят уменьшенным до ~440 px, тонкие линии там пропадают.
OUTLINE, SHADOW, RADIUS, DOT = 3, 6, 30, 9


def sync_brand():
    for rel in BRAND_FILES:
        dst = ASSETS / Path(rel).name if rel.startswith("brand/") else ASSETS / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            src = BRAND_SRC / rel
            if not src.exists():
                raise SystemExit(f"нет файла бренда: {src}")
            shutil.copyfile(src, dst)


def uri(p: Path) -> str:
    return p.resolve().as_uri()


def font_css() -> str:
    f = ASSETS / "fonts"
    cyr = "U+301,U+400-45F,U+490-491,U+4B0-4B1,U+2116"
    lat = ("U+0000-00FF,U+131,U+152-153,U+2BB-2BC,U+2C6,U+2DA,U+2DC,U+304,U+308,U+329,U+2000-206F,"
           "U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD")
    out = []
    for fam, file, wt in (("VtManrope", "manrope", "200 800"), ("VtNunito", "nunito", "200 1000")):
        for sub, rng in (("cyr", cyr), ("lat", lat)):
            out.append(f"@font-face{{font-family:{fam};font-weight:{wt};font-display:block;"
                       f"src:url('{uri(f / f'{file}-{sub}-v1.woff2')}') format('woff2');unicode-range:{rng}}}")
    return "\n".join(out)


# ---------------------------------------------------------------- арт героини
def art_path(n: int) -> Path:
    if not 1 <= n <= 18:
        raise ValueError("героиня только из кошка1..кошка18")
    return ARTS / f"кошка{n}.png"


@lru_cache(maxsize=None)
def _art_cropped(n: int) -> Image.Image:
    im = Image.open(art_path(n)).convert("RGBA")
    if im.getchannel("A").getextrema()[0] == 255:
        raise ValueError(f"кошка{n}: без прозрачности, брать прозрачную версию (1,3,6,9,11,12,16,18)")
    bb = im.getchannel("A").point(lambda v: 255 if v > 16 else 0).getbbox()
    return im.crop(bb)


def art(n: int, h: int, crop=None) -> tuple[str, int, int]:
    """Арт, обрезанный по альфе (и по crop=(l,t,r,b) в долях), уменьшенный до высоты h. -> (uri, w, h).
    Обрезанный край ставить вплотную к краю превью, чтобы срез не висел в воздухе."""
    im = _art_cropped(n)
    if crop:
        l, t, r, b = crop
        im = im.crop((round(l * im.width), round(t * im.height), round(r * im.width), round(b * im.height)))
    w = round(im.width * h / im.height)
    tag = "_".join(f"{v:g}" for v in crop) if crop else "full"
    p = BUILD / f"art{n}_{tag}_{h}.png"
    if not p.exists():
        im.convert("RGBa").resize((w, h), Image.LANCZOS).convert("RGBA").save(p)
    return uri(p), w, h


# ---------------------------------------------------------------- SVG-мелочи (всё кодом)
SPARK = "M12 0c1 6.5 4.5 10 12 12-7.5 2-11 5.5-12 12-1-6.5-4.5-10-12-12 7.5-2 11-5.5 12-12Z"


def sparkle(x, y, s, color, rot=0, stroke=None):
    st = f' stroke="{stroke}" stroke-width="{2.2 * 24 / s:.2f}" stroke-linejoin="round"' if stroke else ""
    return (f'<svg class="abs" style="left:{x - s / 2}px;top:{y - s / 2}px;width:{s}px;height:{s}px;transform:rotate({rot}deg)"'
            f' viewBox="-2 -2 28 28"><path d="{SPARK}" fill="{color}"{st}/></svg>')


def paw(x, y, s, color, rot=0):
    return (f'<svg class="abs" style="left:{x - s / 2}px;top:{y - s / 2}px;width:{s}px;height:{s}px;transform:rotate({rot}deg)"'
            f' viewBox="0 0 40 40"><g fill="{color}"><ellipse cx="20" cy="27" rx="10" ry="8.5"/>'
            f'<ellipse cx="8" cy="16" rx="4.2" ry="5.4"/><ellipse cx="16" cy="9" rx="4.2" ry="5.6"/>'
            f'<ellipse cx="25" cy="9" rx="4.2" ry="5.6"/><ellipse cx="33" cy="16" rx="4.2" ry="5.4"/></g></svg>')


def dots_block(x, y, w, h, color, step=14, r=1.6):
    return (f'<div class="abs" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;'
            f'background-image:radial-gradient(circle,{color} {r}px,transparent {r + .6}px);'
            f'background-size:{step}px {step}px"></div>')


def logo(x, y, icon=88, dark=True, gap=14):
    """Логотип C5 как есть: значок + надпись, без перекраски."""
    sfx = "-dark" if dark else ""
    wm_h = icon * 0.62
    wm_w = wm_h * 172 / 48
    return (f'<div class="abs" style="left:{x}px;top:{y}px;display:flex;align-items:center;gap:{gap}px">'
            f'<img src="{uri(ASSETS / f"logo-c5{sfx}.svg")}" style="width:{icon}px;height:{icon}px">'
            f'<img src="{uri(ASSETS / f"wordmark-c5{sfx}.svg")}" style="width:{wm_w:.0f}px;height:{wm_h:.0f}px"></div>')


def page(body: str, w=W, h=H, extra_css="") -> str:
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
{font_css()}
*{{margin:0;padding:0;box-sizing:border-box}}
html,body{{width:{w}px;height:{h}px;overflow:hidden;background:#000}}
.stage{{position:relative;width:{w}px;height:{h}px;overflow:hidden;font-family:VtManrope,sans-serif;font-weight:700}}
.abs{{position:absolute}}
.disp{{font-family:VtNunito,sans-serif;font-weight:900;letter-spacing:-.01em}}
.plate{{border:{OUTLINE}px solid {INK};box-shadow:0 {SHADOW}px 0 {INK};border-radius:{RADIUS}px}}
.pill{{border:{OUTLINE}px solid {INK};box-shadow:0 {SHADOW - 1}px 0 {INK};border-radius:999px}}
{extra_css}
</style></head><body><div class="stage">{body}</div></body></html>"""


def halftone(color, x=0, y=0, w=W, h=H, mask=None):
    m = f"-webkit-mask-image:{mask};mask-image:{mask};" if mask else ""
    return (f'<div class="abs" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;'
            f'background-image:radial-gradient(circle at 50% 50%,{color} 1.5px,transparent 2.1px);'
            f'background-size:{DOT}px {DOT}px;{m}"></div>')


# ---------------------------------------------------------------- концепция A
# «Выглядывает из-за заголовка» — как кот в логотипе C5 выглядывает из-за «v»:
# героиня по центру, её нижний край прячется за лимонной плашкой с названием раздела.
def concept_a(s: dict) -> str:
    T = DARK
    a_uri, aw, ah = art(s["art"], s["art_h"], s.get("crop"))
    ax = s.get("art_cx", 600) - aw / 2 + s.get("art_dx", 0)
    ay = s["art_top"]
    py, ph = s.get("plate_y", 384), s.get("plate_h", 112)
    pw = s.get("plate_w", 900)
    title_fs = s.get("title_fs", 64)
    body = [
        f'<div class="abs" style="inset:0;background:radial-gradient(760px 420px at 50% 34%,{T["glow"]} 0%,transparent 70%),'
        f'radial-gradient(520px 300px at 50% 100%,#ff6a2b22,transparent 70%),{T["bg"]}"></div>',
        halftone("#ffffff14", mask="radial-gradient(640px 360px at 50% 40%,#000 30%,transparent 75%)"),
        # большой оранжевый круг-«прожектор» за героиней, с полутоном
        f'<div class="abs" style="left:{600 - 230}px;top:{s.get("disc_y", 44)}px;width:460px;height:460px;border-radius:50%;'
        f'background:radial-gradient(circle at 50% 40%,{ACC_HI},{ACC} 55%,{ACC_SHADE});border:{OUTLINE}px solid {INK}"></div>',
        halftone("#8f300b66", 600 - 230, s.get("disc_y", 44), 460, 460,
                 mask="radial-gradient(circle at 50% 50%,#000 0 228px,transparent 229px)"),
        dots_block(86, 150, 150, 120, "#ffffff30"), dots_block(965, 300, 150, 90, "#ffffff30"),
        sparkle(300, 150, 54, ACC, -8), sparkle(918, 112, 40, LEMON, 10), sparkle(250, 318, 26, MINT, 0),
        paw(940, 238, 50, ACC, 18), paw(258, 250, 38, LILAC, -16),
        f'<img class="abs" src="{a_uri}" style="left:{ax:.0f}px;top:{ay}px;width:{aw}px;height:{ah}px">',
        # плашка-заголовок: лимон, лёгкий наклон, обводка и жёсткая тень (UI-элемент, не героиня)
        f'<div class="abs plate disp" style="left:{600 - pw / 2}px;top:{py}px;width:{pw}px;height:{ph}px;'
        f'background:{LEMON};color:{INK};transform:rotate(-2deg);display:flex;align-items:center;justify-content:center;'
        f'font-size:{title_fs}px;line-height:1">{html.escape(s["title"])}</div>',
        f'<div class="abs" style="left:0;width:{W}px;top:{py + ph + 22}px;text-align:center;color:{T["text"]};'
        f'font-size:{s.get("line_fs", 36)}px;font-weight:800">{s["line"]}</div>',
        logo(60, 60, icon=76),
    ]
    return page("".join(body))


# ---------------------------------------------------------------- концепция B
# «Говорит с тобой»: крупный портрет слева на светлой теме, оранжевая диагональ со шнуровкой
# (как на главной сайта), справа название и реплика героини в комикс-пузыре.
def concept_b(s: dict) -> str:
    T = LIGHT
    a_uri, aw, ah = art(s["art"], s["art_h"], s.get("crop"))
    ax, ay = s.get("art_x", 20), H - ah + s.get("art_dy", 0)
    band_x = s.get("band_x", 360)
    # шнуровка по краю диагонали
    crosses = []
    for i in range(6):
        t = (i + 0.7) / 6.6
        x = band_x + 120 - 120 * t * 1.0 + 18
        y = t * H
        crosses.append(f'<path d="M{x - 9},{y - 9} L{x + 9},{y + 9} M{x + 9},{y - 9} L{x - 9},{y + 9}" '
                       f'stroke="{INK}" stroke-width="4.5" stroke-linecap="round"/>')
    band = (f'<svg class="abs" style="left:0;top:0" width="{W}" height="{H}">'
            f'<defs><pattern id="ht" width="{DOT}" height="{DOT}" patternUnits="userSpaceOnUse">'
            f'<circle cx="{DOT / 2}" cy="{DOT / 2}" r="1.7" fill="#8f300b55"/></pattern></defs>'
            f'<polygon points="0,0 {band_x + 120},0 {band_x},{H} 0,{H}" fill="{ACC}"/>'
            f'<polygon points="0,0 {band_x + 120},0 {band_x},{H} 0,{H}" fill="url(#ht)"/>'
            f'<line x1="{band_x + 120 + 16}" y1="0" x2="{band_x + 16}" y2="{H}" stroke="{INK}" stroke-width="5"/>'
            f'<line x1="{band_x + 120}" y1="0" x2="{band_x}" y2="{H}" stroke="{INK}" stroke-width="{OUTLINE + 1}"/>'
            f'{"".join(crosses)}</svg>')
    tx = s.get("text_x", 572)
    bub = s.get("bubble", {})
    bx, by, bw, bh = bub.get("x", tx - 10), bub.get("y", 392), bub.get("w", 520), bub.get("h", 112)
    tail_x, tail_y = bub.get("tail", (bx - 96, by + bh * 0.52))
    bubble = (f'<svg class="abs" style="left:0;top:0;overflow:visible" width="{W}" height="{H}">'
              f'<path d="M{bx + 4},{by + bh * 0.46} L{tail_x},{tail_y} L{bx + 4},{by + bh * 0.80} Z" fill="{INK}" transform="translate(0 {SHADOW})"/>'
              f'</svg>'
              f'<div class="abs plate" style="left:{bx}px;top:{by}px;width:{bw}px;height:{bh}px;background:#fff;'
              f'display:flex;align-items:center;padding:0 34px;font-size:{bub.get("fs", 36)}px;font-weight:800;color:{T["text"]};'
              f'line-height:1.15">{s["line"]}</div>'
              f'<svg class="abs" style="left:0;top:0;overflow:visible" width="{W}" height="{H}">'
              f'<path d="M{bx + 6},{by + bh * 0.46} L{tail_x},{tail_y} L{bx + 6},{by + bh * 0.80}" fill="#fff" '
              f'stroke="{INK}" stroke-width="{OUTLINE}" stroke-linejoin="round"/>'
              f'<rect x="{bx + OUTLINE}" y="{by + bh * 0.46 - 2}" width="10" height="{bh * 0.34 + 4}" fill="#fff"/></svg>')
    body = [
        f'<div class="abs" style="inset:0;background:radial-gradient(700px 420px at 85% 0%,#ffb38a55,transparent 65%),{T["bg"]}"></div>',
        halftone("#1d1a1614", mask="linear-gradient(90deg,transparent 35%,#000 70%)"),
        band,
        dots_block(1010, 470, 140, 110, "#1d1a1633"),
        sparkle(s.get("spark_x", 1120), 92, 50, ACC, 8, stroke=INK),
        paw(s.get("paw_x", 985), 150, 40, ACC, 20),
        f'<img class="abs" src="{a_uri}" style="left:{ax}px;top:{ay}px;width:{aw}px;height:{ah}px">',
        logo(tx, 64, icon=74, dark=False),
        f'<div class="abs disp" style="left:{tx}px;top:{s.get("title_y", 170)}px;width:{W - tx - 60}px;'
        f'font-size:{s.get("title_fs", 66)}px;line-height:1.04;white-space:nowrap;color:{T["text"]}">{s["title"]}</div>',
        bubble,
    ]
    return page("".join(body))


# ---------------------------------------------------------------- тексты и раскладки
CONCEPTS = {
    "a": {
        "fn": concept_a,
        "pages": {
            "og-v4": dict(art=12, art_h=470, art_top=6, art_dx=10, title="Магазин VTuber-моделей",
                          line="Live2D-модели с оплатой в рублях"),
        },
    },
    "b": {
        "fn": concept_b,
        # line — реплика героини в пузыре; на «вы», как на сайте
        "pages": {
            "og-v4": dict(art=9, art_h=590, art_x=0, title="Магазин<br>VTuber-моделей", title_y=178,
                          line="Платите в рублях<br>по СБП"),
            "catalog": dict(art=18, crop=(0, 0, 1, 0.5), art_h=560, art_x=20, title="Каталог моделей<br>и ассетов",
                            title_y=178, line="Live2D, 3D и PNGTuber<br>для стрима"),
            "guides": dict(art=3, art_h=500, art_x=-150, title="Гайды<br>и инструкции", title_y=178,
                           line="Покажем, как запустить<br>модель в VTube Studio"),
            "request": dict(art=6, art_h=580, art_x=-10, title="Не нашли модель<br>в каталоге?", title_y=178,
                            line="Пришлите ссылку<br>с Booth или VGen"),
            "for_authors": dict(art=12, crop=(0, 0, 1, 0.9), art_h=560, art_x=0, title="Продавайте<br>свои работы",
                                title_y=178, line="Покупатели из России<br>платят в рублях"),
        },
    },
}


BRAND_RGB = [INK, ACC, ACC_HI, ACC_SHADE, ACC_DEEP, MINT, LILAC, SKY, PINK, LEMON, LIME, "#ffffff",
             DARK["bg"], DARK["glow"], LIGHT["bg"], LIGHT["text"]]


def quantize(im: Image.Image, colors: int) -> Image.Image:
    """Median cut (ровные градиенты) + точные цвета бренда в палитре: иначе мелкие
    пастельные значки (сиреневая лапка) уезжают в серый."""
    base = im.quantize(colors=colors - len(BRAND_RGB), method=Image.Quantize.MEDIANCUT)
    pal = base.getpalette()[: 3 * (colors - len(BRAND_RGB))]
    for h in BRAND_RGB:
        pal += [int(h[i:i + 2], 16) for i in (1, 3, 5)]
    pimg = Image.new("P", (1, 1))
    pimg.putpalette(pal + [0] * (768 - len(pal)))
    return im.quantize(palette=pimg, dither=Image.Dither.FLOYDSTEINBERG)


def save_png(im: Image.Image, p: Path) -> str:
    im.save(p, optimize=True)
    note = "png"
    if p.stat().st_size > MAX_PNG:
        for colors in (256, 200, 160, 128):
            q = quantize(im, colors)
            q.save(p, optimize=True)
            note = f"png{colors}"
            if p.stat().st_size <= MAX_PNG:
                break
        im.save(p.with_suffix(".jpg"), quality=90, subsampling=0)
    return f"{p.name}: {p.stat().st_size // 1024} КБ ({note})"


def render_concept(c: Chrome, key: str, only_pages=None) -> list[Path]:
    cfg = CONCEPTS[key]
    out = OUT / f"concept_{key}"
    out.mkdir(parents=True, exist_ok=True)
    made = []
    for name, spec in cfg["pages"].items():
        if only_pages and name not in only_pages:
            continue
        hp = BUILD / f"{key}_{name}.html"
        hp.write_text(cfg["fn"](spec), encoding="utf-8")
        c.viewport(W, H)
        c.goto(uri(hp), settle=0.2)
        p = out / f"{name}.png"
        print(key, save_png(c.shot(W, H), p), flush=True)
        made.append(p)
    return made


def tg_mock(c: Chrome, key: str, items: list[tuple[str, Path]]):
    """Макет ленты Telegram (тёмная тема): превью уменьшено до 440x231, как в ленте."""
    msgs = []
    for (path, title, desc), p in items:
        small = BUILD / f"tg_{key}_{p.stem}.png"
        Image.open(p).convert("RGB").resize((440, 231), Image.LANCZOS).save(small)
        msgs.append(f"""<div class="msg"><div class="txt"><a>https://vtubika.store{path}</a></div>
<div class="lp"><div class="site">vtubika.store</div><div class="t">{html.escape(title)}</div>
<div class="d">{html.escape(desc)}</div>
<img src="{uri(small)}" width="440" height="231"></div><div class="time">12:{len(msgs) + 1:02d}</div></div>""")
    hh = 70 + 440 * len(items)
    css = """
body{background:#0e1621}.stage{font-family:'Segoe UI',Roboto,Arial,sans-serif;font-weight:400;background:#0e1621;
background-image:radial-gradient(circle,#ffffff08 1px,transparent 1.5px);background-size:22px 22px}
.top{height:56px;background:#17212b;display:flex;align-items:center;padding:0 18px;color:#fff;font-size:17px;font-weight:600;gap:12px}
.av{width:38px;height:38px;border-radius:50%;background:#5288c1;display:flex;align-items:center;justify-content:center;font-size:16px}
.top small{display:block;color:#7f91a4;font-size:13px;font-weight:400}
.msg{position:relative;margin:14px 0 0 18px;width:484px;background:#182533;border-radius:14px 14px 14px 4px;padding:9px 12px 26px}
.txt a{color:#6ab3f3;font-size:15px}
.lp{margin-top:7px;border-left:3px solid #6ab3f3;border-radius:4px;padding:5px 0 0 10px;background:#6ab3f314}
.site{color:#6ab3f3;font-weight:600;font-size:14px}.t{color:#fff;font-weight:600;font-size:14px;margin-top:2px}
.d{color:#d5dde6;font-size:13.5px;line-height:1.3;margin:2px 8px 7px 0;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.lp img{display:block;border-radius:6px;width:440px;height:231px}
.time{position:absolute;right:12px;bottom:6px;color:#6d7f8f;font-size:12px}"""
    doc = page(f'<div class="top"><div class="av">Ч</div><div>Чат<small>ссылка в ленте, превью 440×231</small></div></div>'
               + "".join(msgs), w=520, h=hh, extra_css=css)
    hp = BUILD / f"tg_{key}.html"
    hp.write_text(doc, encoding="utf-8")
    c.viewport(520, hh)
    c.goto(uri(hp), settle=0.2)
    real = c.eval("Math.ceil([...document.querySelectorAll('.msg')].pop().getBoundingClientRect().bottom) + 16")
    c.shot(520, min(hh, real)).save(OUT / f"tg_mock_{key}.jpg", quality=92)


def sheet(c: Chrome, key: str, files: list[Path]):
    """Лист превью концепции: каждое в полный размер (уменьшено до 560) и как в ленте (440)."""
    cells = []
    for p in files:
        cells.append(f'<div class="cell"><div class="cap">{p.stem}</div><div class="row">'
                     f'<img src="{uri(p)}" style="width:560px;height:294px">'
                     f'<img src="{uri(BUILD / f"tg_{key}_{p.stem}.png")}" style="width:440px;height:231px"></div></div>')
    hh = 40 + 340 * len(files)
    css = (".stage{background:#20242c;padding:20px;color:#e8ecf2}.cell{margin-bottom:22px}"
           ".cap{font-size:16px;margin-bottom:6px}.row{display:flex;gap:20px;align-items:flex-end}"
           ".row img{display:block;border-radius:8px}")
    hp = BUILD / f"sheet_{key}.html"
    hp.write_text(page("".join(cells), w=1060, h=hh, extra_css=css), encoding="utf-8")
    c.viewport(1060, hh)
    c.goto(uri(hp), settle=0.2)
    c.shot(1060, hh).save(OUT / f"sheet_{key}.jpg", quality=90)


# og:title и og:description, как их сейчас отдаёт сайт (для макета ленты)
TG_TITLES = {
    "og-v4": ("", "Купить VTuber-модель в России — Vtubika (Витубика)",
              "Витубика (vtubika) — купить VTuber-модель с оплатой в рублях: готовые Live2D-модели для VTube Studio. "
              "Автовыдача за пару минут, оплата по СБП — без переводов на карту продавца."),
    "catalog": ("/catalog", "Каталог VTuber-моделей",
                "Каталог готовых VTuber-моделей: Live2D для VTube Studio, PNGTuber и 3D. Оплата в рублях, "
                "официальная покупка у автора на ваш email или в Telegram."),
    "guides": ("/guides", "Гайды и инструкции — vtubika",
               "Пошаговые инструкции по покупке, скачиванию и использованию моделей — vtubika."),
    "request": ("/request-model", "VTuber-модель на заказ — купим любую модель за рубли — vtubika",
                "Витубер-моделька на заказ: нашли Live2D-модель на Booth, VGen, Gumroad? Пришлите ссылку — "
                "посчитаем цену в рублях и официально купим её, пришлём на email или в Telegram."),
    "for_authors": ("/for-authors", "Авторам: продавайте свои работы на vtubika — vtubika",
                    "vtubika продаёт модели и ассеты покупателям в России: оплата в рублях, поддержка на русском, "
                    "остальное берём на себя."),
}


def cmd_render(args):
    sync_brand()
    BUILD.mkdir(parents=True, exist_ok=True)
    keys = [args.only] if args.only else list(CONCEPTS)
    only_pages = set(args.pages.split(",")) if args.pages else None
    c = Chrome()
    try:
        for k in keys:
            files = render_concept(c, k, only_pages)
            if only_pages:
                continue
            tg_mock(c, k, [(TG_TITLES[f.stem], f) for f in files])
            sheet(c, k, files)
    finally:
        c.close()


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ref")
    r = sub.add_parser("render")
    r.add_argument("--only", choices=["a", "b"], default=None)
    r.add_argument("--pages", default=None, help="через запятую")
    args = ap.parse_args()
    {"ref": cmd_ref, "render": cmd_render}[args.cmd](args)


if __name__ == "__main__":
    main()
