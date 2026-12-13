"""Шаг 3 набора «котёнок Плюшка»: сборка товара (release/Plushka_Stream_Pack) и облегчение видео.

    .venv/Scripts/python.exe tools/overlay_packs/kitten/release.py masters [--only bg_knit,offline]   # экраны без ника → lossless
    .venv/Scripts/python.exe tools/overlay_packs/kitten/release.py crftest bg_knit                    # сравнение crf на глаз
    .venv/Scripts/python.exe tools/overlay_packs/kitten/release.py encode                             # мастера → webm товара
    .venv/Scripts/python.exe tools/overlay_packs/kitten/release.py assemble                           # папка товара
    .venv/Scripts/python.exe tools/overlay_packs/kitten/release.py zip

Инструкции — release_docs.py, картинки и видео витрины — release_listing.py.

Экраны перерисовываются из исходника (а не пережимаются из готового webm): плашка под ник в товаре ПУСТАЯ,
покупатель кладёт на неё свой текст; координаты плашек пишутся в _build/plates.json и попадают в инструкцию.
Общие модули не меняются: подмена label делается здесь, на копии имени в модуле сцены.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import types
import zipfile

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

ROOT = "D:/vvf-offload/overlay_packs/kitten"
PACK = ROOT + "/pack"
REL = ROOT + "/release"
BUILD = REL + "/_build"
PRODUCT = REL + "/Plushka_Stream_Pack"
LISTING = REL + "/listing"
ZIP = REL + "/Plushka_Stream_Pack.zip"

W, H = 1920, 1080
NAME_W = 360            # ширина пустой плашки под ник на экранах
SCREENS = ["starting_soon", "be_right_back", "stream_ending", "offline", "timer_perch", "timer_clock", "timer_sleepy"]
BGS = ["bg_windowsill", "bg_knit", "bg_night_window", "bg_embroidery"]
STILL_AT = {"starting_soon": 55}
TARGET_MAX = 11.5 * 1024 * 1024     # потолок размера экрана/фона
CRF = 36


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)


# ---------------------------------------------------------------- мастера экранов (без ника)

def _blank_label(store):
    import kit

    def label(pen, x, y, text, key="label", h=92, w=None, tape_on=True, font=False, tint=0.22, min_w=220):
        if font:                                   # плашка под ник покупателя: пустая и фиксированной ширины
            store["name_plate"] = [int(round(x)), int(round(y)), NAME_W, int(h)]
            return kit.label(pen, x, y, "", key=key, h=h, w=NAME_W, tape_on=tape_on, font=False, tint=tint)
        return kit.label(pen, x, y, text, key=key, h=h, w=w, tape_on=tape_on, font=font, tint=tint, min_w=min_w)
    return label


def scene_drawer(name, store):
    """Возвращает draw(d) → RGB uint8 и число рисунков."""
    from riso import PALETTES, Textures
    tex = Textures(W, H, PALETTES["cream_rose"], seed=3, variants=3)
    if name == "starting_soon":
        import scene_starting as SS
        SS.label = _blank_label(store)
        cfg = types.SimpleNamespace(username="", title="starting|soon", note="the stream is")
        return (lambda d: SS.draw(d, cfg, tex)), SS.N_DRAW
    import scenes_more as SM
    SM.label = _blank_label(store)
    cfg = types.SimpleNamespace(username="", palette="cream_rose", digits="05:00", brb_title="be right|back",
                                brb_note="gone to chase the yarn", end_title="stream|ending",
                                end_note="thank you for watching!", off_title="offline", off_note="see you soon!",
                                off_screen="zzz", timer_title="starting in")

    def draw(d):
        tex.use(d % 3)
        cv, pen, plate = SM.SCENES[name][0](d, cfg, tex)
        if plate:
            store["timer_plate"] = [int(round(v)) for v in plate]
        return cv.rgb8()
    return draw, SM.N_DRAW


def still_index(name):
    if name in STILL_AT:
        return STILL_AT[name]
    import scenes_more as SM
    return SM.SCENES[name][1]


def cmd_masters(a):
    os.makedirs(BUILD + "/masters", exist_ok=True)
    pj = BUILD + "/plates.json"
    plates = json.load(open(pj)) if os.path.exists(pj) else {}
    names = a.only.split(",") if a.only else SCREENS + BGS
    for name in names:
        store = {}
        draw, n = scene_drawer(name, store)
        if a.test:
            for d in [int(x) for x in a.test.split(",")]:
                Image.fromarray(draw(d), "RGB").save(f"{BUILD}/test_{name}_{d:03d}.jpg", quality=92)
            print(name, store, flush=True)
            continue
        mk = f"{BUILD}/masters/{name}.mkv"
        p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                              "-framerate", "12", "-i", "-", "-c:v", "ffv1", "-level", "3", "-pix_fmt", "bgr0", mk],
                             stdin=subprocess.PIPE)
        t0 = time.time()
        try:
            si = still_index(name)
            for d in range(n):
                fr = draw(d)
                p.stdin.write(np.ascontiguousarray(fr).tobytes())
                if d == si:
                    Image.fromarray(fr, "RGB").save(f"{BUILD}/masters/{name}.png", optimize=True)
                if d % 30 == 0:
                    print(f"{name}: {d}/{n} ({time.time() - t0:.0f}s)", flush=True)
            p.stdin.close()
            if p.wait() != 0:
                raise RuntimeError("ffmpeg: " + name)
        finally:
            if p.poll() is None:
                p.kill()        # только свой процесс
        plates[name] = store
        json.dump(plates, open(pj, "w"), indent=1)
        print("  ", mk, os.path.getsize(mk) // 2**20, "MB", store, flush=True)


# ---------------------------------------------------------------- раскладки с пустой плашкой ника

NICK_LAYOUTS = ["layout_facecam", "layout_vtuber", "just_chatting", "webcam_16x9_plushka", "webcam_4x3_plushka"]
NICK_W = 300


def cmd_layouts(a):
    """Перерисовывает раскладки, где ник был «запечён»: плашка пустая, фиксированной ширины."""
    import kit
    import layouts as LY
    from export import bleed, render_loop, save_png, verify_alpha
    from riso import PALETTES, hexc

    def label(pen, x, y, text, key="label", h=92, w=None, tape_on=True, font=False, tint=0.22, min_w=220):
        if font:
            return kit.label(pen, x, y, "", key=key, h=h, w=cur["w"], tape_on=tape_on, font=False, tint=tint)
        return kit.label(pen, x, y, text, key=key, h=h, w=w, tape_on=tape_on, font=font, tint=tint, min_w=min_w)
    cur = {"w": NICK_W}
    LY.label = label
    pal = PALETTES["cream_rose"]
    paper = tuple(int(c * 255) for c in hexc(pal.paper))
    cfg = types.SimpleNamespace(username="", title="just|chatting", palette="cream_rose")
    out = BUILD + "/layouts"
    os.makedirs(out, exist_ok=True)
    os.makedirs(BUILD + "/masters", exist_ok=True)
    coords = json.load(open(PACK + "/layouts/layouts_coords.json", encoding="utf-8"))
    names = a.only.split(",") if a.only else NICK_LAYOUTS
    for asset in LY.ASSETS:
        if asset.name not in names:
            continue
        cur["w"] = 240 if asset.name == "webcam_4x3_plushka" else NICK_W     # у 4:3 плашка стоит у правого края
        draw = LY.make_draw(asset, cfg, pal)
        if a.test:
            fr = draw(int(a.test))
            bg, top = LY.make_stub(asset)
            LY.composite(fr, bg, None).save(f"{BUILD}/test_{asset.name}.jpg", quality=92)
            print(asset.name, LY.COORDS[asset.name], flush=True)
            continue
        t0 = time.time()
        webm = f"{out}/{asset.name}.webm"
        if asset.name == "just_chatting":
            w, h = asset.size
            first = draw(0)
            save_png(first, f"{out}/just_chatting.png")
            save_png(first[..., :3].copy(), f"{out}/just_chatting_opaque.png")
            src = ["-f", "rawvideo", "-s", f"{w}x{h}", "-framerate", "12"]
            pa = subprocess.Popen(["ffmpeg", "-v", "error", "-y", *src, "-pix_fmt", "rgba", "-i", "-", "-vf", "fps=30",
                                   "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "30", "-row-mt", "1", "-deadline", "good",
                                   "-cpu-used", "2", "-pix_fmt", "yuva420p", "-auto-alt-ref", "0", "-metadata:s:v:0",
                                   "alpha_mode=1", webm], stdin=subprocess.PIPE)
            po = subprocess.Popen(["ffmpeg", "-v", "error", "-y", *src, "-pix_fmt", "rgb24", "-i", "-", "-c:v", "ffv1",
                                   "-level", "3", "-pix_fmt", "bgr0", f"{BUILD}/masters/just_chatting_opaque.mkv"],
                                  stdin=subprocess.PIPE)
            try:
                for d in range(asset.n):
                    fr = first if d == 0 else draw(d)
                    po.stdin.write(np.ascontiguousarray(fr[..., :3]).tobytes())
                    pa.stdin.write(np.ascontiguousarray(bleed(fr, paper)).tobytes())
                for p in (pa, po):
                    p.stdin.close()
                    if p.wait() != 0:
                        raise RuntimeError("ffmpeg")
            finally:
                for p in (pa, po):
                    if p.poll() is None:
                        p.kill()    # только свои процессы
        else:
            save_png(draw(0), f"{out}/{asset.name}.png")
            render_loop(draw, asset.n, webm, alpha=True, bleed_color=paper)
        coords[asset.name] = json.loads(json.dumps(LY.COORDS[asset.name]))
        json.dump(coords, open(BUILD + "/layout_coords.json", "w"), indent=1)
        print(asset.name, f"{time.time() - t0:.0f}s", verify_alpha(webm), flush=True)


# ---------------------------------------------------------------- кодирование

def vp9(src, dst, crf=CRF, bitrate=None, alpha=False, src_args=()):
    """Мастер/исходник → webm VP9 30 fps. bitrate=None — постоянное качество (crf); иначе два прохода с целевым битрейтом."""
    base = ["ffmpeg", "-v", "error", "-y", *src_args, "-i", src, "-vf", "fps=30", "-an", "-c:v", "libvpx-vp9", "-row-mt", "1",
            "-tile-columns", "2", "-g", "150", "-pix_fmt", "yuva420p" if alpha else "yuv420p"]
    if alpha:
        base += ["-auto-alt-ref", "0", "-metadata:s:v:0", "alpha_mode=1"]
    if bitrate is None:
        run(base + ["-b:v", "0", "-crf", str(crf), "-deadline", "good", "-cpu-used", "2", dst])
    else:
        log = dst + ".2pass"
        q = ["-b:v", str(int(bitrate)), "-minrate", str(int(bitrate * 0.5)), "-maxrate", str(int(bitrate * 1.45))]
        run(base + q + ["-deadline", "good", "-cpu-used", "4", "-pass", "1", "-passlogfile", log, "-f", "null", "-"])
        run(base + q + ["-deadline", "good", "-cpu-used", "2", "-pass", "2", "-passlogfile", log, dst])
        for f in os.listdir(os.path.dirname(dst)):
            if f.startswith(os.path.basename(log)):
                os.remove(os.path.join(os.path.dirname(dst), f))
    return os.path.getsize(dst)


def encode_capped(src, dst, crf=CRF, cap=TARGET_MAX, dur=10.0, **kw):
    """Сначала постоянное качество; если файл тяжелее потолка — два прохода с битрейтом под потолок."""
    size = vp9(src, dst, crf=crf, **kw)
    mode = f"crf{crf}"
    if size > cap:
        br = cap * 0.93 * 8 / dur
        size = vp9(src, dst, bitrate=br, **kw)
        mode = f"2pass {br / 1e6:.1f}M"
    return size, mode


def grab(path, t, alpha=False):
    pre = ["-c:v", "libvpx-vp9"] if alpha else []
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                      "stream=width,height", "-of", "json", path], capture_output=True, text=True,
                                     check=True).stdout)["streams"][0]
    raw = subprocess.run(["ffmpeg", "-v", "error", *pre, "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1", "-f", "rawvideo",
                          "-pix_fmt", "rgba" if alpha else "rgb24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(info["height"], info["width"], 4 if alpha else 3)


def ssim(enc, master):
    """Средний SSIM всего ролика против мастера (мастер 12 рис/с → 30 кадров/с тем же фильтром)."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", enc, "-i", master, "-filter_complex",
                        "[1:v]fps=30[r];[0:v][r]ssim=stats_file=-:eof_action=endall", "-f", "null", "-"],
                       capture_output=True, text=True)
    vals = [float(tok.split(":")[1]) for ln in r.stdout.splitlines() for tok in ln.split() if tok.startswith("All:")]
    return round(sum(vals) / max(1, len(vals)), 4)


def psnr(a, b):
    mse = np.mean((a.astype(np.float32) - b.astype(np.float32)) ** 2)
    return 99.0 if mse == 0 else float(10 * np.log10(255 ** 2 / mse))


def cmd_crftest(a):
    """Кодирует мастер с разными crf и кладёт рядом крупные вырезки одного кадра: оригинал | crf.. — смотреть глазами."""
    name = a.name
    src = f"{BUILD}/masters/{name}.mkv"
    out = BUILD + "/crftest"
    os.makedirs(out, exist_ok=True)
    t = 3.4
    ref = grab(src, t)
    crops = [(a.cx, a.cy, 480, 360)]
    cols, rep = [("master", ref)], []
    variants = [("crf", int(c)) for c in a.crfs.split(",")] + ([("br", float(a.br))] if a.br else [])
    for kind, v in variants:
        dst = f"{out}/{name}_{kind}{v}.webm"
        size = vp9(src, dst, crf=v) if kind == "crf" else vp9(src, dst, bitrate=v * 1e6)
        fr = grab(dst, t)
        rep.append((kind, v, round(size / 2**20, 2), round(psnr(ref, fr), 2)))
        cols.append((f"{kind}{v} {size / 2**20:.1f}MB", fr))
        print(rep[-1], flush=True)
    for i, (x, y, w, h) in enumerate(crops):
        strip = np.concatenate([c[1][y:y + h, x:x + w] for c in cols], axis=1)
        Image.fromarray(strip).resize((strip.shape[1] * 2, strip.shape[0] * 2), Image.NEAREST).save(
            f"{out}/{name}_cmp{i}.png")
    print([c[0] for c in cols])


def cmd_encode(a):
    out = BUILD + "/enc"
    os.makedirs(out, exist_ok=True)
    rj = BUILD + "/encode_report.json"
    rep = json.load(open(rj)) if os.path.exists(rj) else {}
    names = a.only.split(",") if a.only else SCREENS + BGS + ["just_chatting_opaque"]
    for name in names:
        if name == "just_chatting_opaque":
            src, old = f"{BUILD}/masters/{name}.mkv", PACK + "/layouts/just_chatting_opaque.webm"
        else:
            src = f"{BUILD}/masters/{name}.mkv"
            old = ROOT + "/starting_soon.webm" if name == "starting_soon" else f"{PACK}/screens/{name}.webm"
        dst = f"{out}/{name}.webm"
        size, mode = encode_capped(src, dst)
        rep[name] = dict(before=os.path.getsize(old), after=size, mode=mode, ssim=ssim(dst, src))
        json.dump(rep, open(rj, "w"), indent=1)
        print(name, rep[name], flush=True)


# ---------------------------------------------------------------- папка товара

def _cp(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)


def _stinger_meta(name):
    return json.load(open(f"{PACK}/alerts/{name}.json"))


def cmd_assemble(a):
    P = PRODUCT
    if os.path.exists(P):
        shutil.rmtree(P)
    enc, ms = BUILD + "/enc", BUILD + "/masters"
    # 01 экраны, 02 фоны
    for n in SCREENS:
        _cp(f"{enc}/{n}.webm", f"{P}/01_Screens/animated/{n}.webm")
        _cp(f"{ms}/{n}.png", f"{P}/01_Screens/static/{n}.png")
    for n in BGS:
        _cp(f"{enc}/{n}.webm", f"{P}/02_Backgrounds/animated/{n}.webm")
        _cp(f"{ms}/{n}.png", f"{P}/02_Backgrounds/static/{n}.png")
    # 03 оверлеи
    L = PACK + "/layouts"
    groups = {
        "game_layouts": ["layout_facecam", "layout_vtuber"],
        "screen_borders": ["only_screen_stitch", "only_screen_tape", "only_screen_garland", "only_screen_knit"],
        "webcam_frames": ["webcam_16x9", "webcam_4x3", "webcam_round", "webcam_round_ears", "webcam_16x9_plushka",
                          "webcam_4x3_plushka"],
        "chat_boxes": ["chat_box", "chat_box_paper"],
        "just_chatting": ["just_chatting"],
    }
    for g, names in groups.items():
        for n in names:
            src = BUILD + "/layouts" if n in NICK_LAYOUTS else L
            _cp(f"{src}/{n}.webm", f"{P}/03_Overlays/{g}/{n}.webm")
            _cp(f"{src}/{n}.png", f"{P}/03_Overlays/{g}/{n}.png")
    _cp(f"{enc}/just_chatting_opaque.webm", f"{P}/03_Overlays/just_chatting/just_chatting_solid_background.webm")
    _cp(f"{BUILD}/layouts/just_chatting_opaque.png", f"{P}/03_Overlays/just_chatting/just_chatting_solid_background.png")
    # 04 алерты
    A = PACK + "/alerts"
    for ev in ["new_follower", "new_subscriber", "gift_sub", "donation", "cheers", "raid"]:
        _cp(f"{A}/{ev}.webm", f"{P}/04_Alerts/big_800x600/{ev}.webm")
        _cp(f"{A}/{ev}.png", f"{P}/04_Alerts/big_800x600/{ev}.png")
        _cp(f"{A}/{ev}_compact.webm", f"{P}/04_Alerts/compact_800x220/{ev}_compact.webm")
        _cp(f"{A}/{ev}_compact.png", f"{P}/04_Alerts/compact_800x220/{ev}_compact.png")
        for ext in ("mp3", "ogg"):
            _cp(f"{PACK}/sounds/alert_{ev}.{ext}", f"{P}/04_Alerts/sounds/alert_{ev}.{ext}")
    # 05 переходы
    lines = ["Stinger transitions - 1920x1080, 30 fps, transparent WebM (VP9 + alpha).",
             "Transition point = the moment the screen is fully covered; your scene switches there.", ""]
    for st in ["stinger_paw", "stinger_blanket"]:
        m = _stinger_meta(st)
        tp = m["transition_point_ms"]
        _cp(f"{A}/{st}_sound.webm", f"{P}/05_Transitions/{st}_sound_loud_{tp}ms.webm")
        _cp(f"{A}/{st}_quiet.webm", f"{P}/05_Transitions/{st}_sound_quiet_{tp}ms.webm")
        _cp(f"{A}/{st}.webm", f"{P}/05_Transitions/{st}_no_sound_{tp}ms.webm")
        for ext in ("mp3", "ogg"):
            _cp(f"{PACK}/sounds/{st}.{ext}", f"{P}/05_Transitions/sound_only/{st}.{ext}")
        lines += [f"{st}: length {m['duration_ms']} ms, transition point {tp} ms "
                  f"(screen fully covered from {m['full_from_ms']} to {m['full_to_ms']} ms)"]
    lines += ["", "OBS: Scene Transitions > + > Stinger > pick the file > Transition Point Type: Time (milliseconds)",
              "> type the number above. Audio Monitoring: Monitor and Output if you want to hear the sound yourself."]
    os.makedirs(f"{P}/05_Transitions", exist_ok=True)
    open(f"{P}/05_Transitions/transition_points.txt", "w", encoding="utf-8", newline="\r\n").write("\n".join(lines) + "\n")
    # 06 смайлы, 07 значки
    for f in sorted(os.listdir(A + "/emotes")):
        size = f.rsplit("_", 1)[1].split(".")[0]
        _cp(f"{A}/emotes/{f}", f"{P}/06_Emotes/{size}px/{f}")
    for kind, folder in (("badges_sub", "sub_badges"), ("badges_bits", "bit_badges")):
        for f in sorted(os.listdir(f"{A}/{kind}")):
            size = f.rsplit("_", 1)[1].split(".")[0]
            _cp(f"{A}/{kind}/{f}", f"{P}/07_Badges/{folder}/{size}px/{f}")
    # 08 панели, 09 оформление канала, 10 кит
    Pn = PACK + "/panels"
    for f in sorted(os.listdir(Pn)):
        if f.startswith("panel_") and f.endswith(".png"):
            sub = "tall_320x160" if "_tall" in f or f == "panel_blank_2.png" else "regular_320x100"
            if f.startswith("panel_blank"):
                sub = "blank"
            _cp(f"{Pn}/{f}", f"{P}/08_Panels/{sub}/{f}")
        if f.startswith("divider_"):
            _cp(f"{Pn}/{f}", f"{P}/08_Panels/dividers/{f}")
    B = f"{P}/09_Branding"
    _cp(f"{Pn}/avatar.png", f"{B}/avatar/avatar_square.png")
    _cp(f"{Pn}/avatar_round.png", f"{B}/avatar/avatar_round.png")
    _cp(f"{Pn}/avatar_anim.webm", f"{B}/avatar/avatar_animated.webm")
    _cp(f"{Pn}/banner_twitch_blank.png", f"{B}/banners/banner_twitch_1200x480.png")
    _cp(f"{Pn}/banner_youtube_blank.png", f"{B}/banners/banner_youtube_2560x1440.png")
    _cp(f"{BUILD}/offline_blank.png", f"{B}/offline_screen_1920x1080.png")
    _cp(f"{Pn}/schedule_template.png", f"{B}/schedule/schedule_template.png")
    _cp(f"{Pn}/schedule_sample.png", f"{B}/schedule/schedule_example_filled.png")
    for f in sorted(os.listdir(Pn + "/kit")):
        kind = f.split("_")[0].split(".")[0]
        sub = {"icon": "icons", "label": "labels", "strip": "strips", "paw": "buttons", "pill": "buttons",
               "tape": "labels"}[kind]
        _cp(f"{Pn}/kit/{f}", f"{P}/10_Extras/{sub}/{f}")
    for f in sorted(os.listdir(ROOT)):
        if f.startswith("mascot_") and f.endswith(".png") and "sheet" not in f:
            _cp(f"{ROOT}/{f}", f"{P}/10_Extras/plushka_poses_1024px/{f.replace('mascot_', 'plushka_')}")
    # документы
    for f in ("README.txt", "LICENSE.txt", "CREDITS.txt", "INSTALL.pdf"):
        if os.path.exists(f"{BUILD}/docs/{f}"):
            _cp(f"{BUILD}/docs/{f}", f"{P}/{f}")
    print(json.dumps(inventory(), indent=1))


BAD = ("_preview", "_sheet", "overview", "wip", "_tmp", ".json", ".log", "_check", "sample")


def inventory():
    """Считает реальные файлы товара — этими числами пользуются инструкция, витрина и описание."""
    inv, total, n = {}, 0, 0
    for dp, _, fs in os.walk(PRODUCT):
        for f in fs:
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, PRODUCT).replace("\\", "/")
            if any(b in rel for b in BAD):
                raise RuntimeError("служебный файл в товаре: " + rel)
            top = rel.split("/")[0] if "/" in rel else "_root"
            d = inv.setdefault(top, dict(files=0, bytes=0, webm=0, png=0, audio=0))
            d["files"] += 1
            d["bytes"] += os.path.getsize(p)
            ext = f.rsplit(".", 1)[-1]
            d["webm"] += ext == "webm"
            d["png"] += ext == "png"
            d["audio"] += ext in ("mp3", "ogg")
            total += os.path.getsize(p)
            n += 1
    inv["_total"] = dict(files=n, bytes=total, mb=round(total / 2**20, 1))
    return inv


def cmd_verify(a):
    """Альфа у всех прозрачных webm товара + длительность/кодек; отчёт в _build/verify.json."""
    from export import probe, verify_alpha
    res, bad = {}, []
    for dp, _, fs in os.walk(PRODUCT):
        for f in fs:
            if not f.endswith(".webm"):
                continue
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, PRODUCT).replace("\\", "/")
            st = probe(p)["streams"][0]
            tags = {k.lower(): v for k, v in st.get("tags", {}).items()}
            opaque = rel.startswith(("01_", "02_")) or "solid_background" in rel or "avatar_animated" in rel
            if opaque:
                res[rel] = dict(alpha=False, codec=st["codec_name"], size=[st["width"], st["height"]])
                if tags.get("alpha_mode") == "1":
                    res[rel]["note"] = "has alpha tag"
                continue
            times = (0.75, 0.9) if "05_Transitions" in rel else ((1.5, 2.5) if "04_Alerts" in rel else (0.0, 1.0))
            v = verify_alpha(p, times=times)
            if "05_Transitions" in rel:          # в начале пусто, в точке перехода закрыто целиком
                a0 = verify_alpha(p, times=(0.0,))
                v["ok"] = a0["transparent"] > 0.99 and v["opaque"] > 0.95
                v["start_transparent"] = a0["transparent"]
            res[rel] = v
            if not v["ok"]:
                bad.append(rel)
    json.dump(res, open(BUILD + "/verify.json", "w"), indent=1)
    print(len(res), "webm; alpha checked:", sum(1 for v in res.values() if v.get("ok") is not None), "bad:", bad)


def cmd_zip(a):
    if os.path.exists(ZIP):
        os.remove(ZIP)
    with zipfile.ZipFile(ZIP, "w") as z:
        for dp, _, fs in os.walk(PRODUCT):
            for f in sorted(fs):
                p = os.path.join(dp, f)
                arc = "Plushka_Stream_Pack/" + os.path.relpath(p, PRODUCT).replace("\\", "/")
                comp = zipfile.ZIP_STORED if f.rsplit(".", 1)[-1] in ("webm", "png", "mp3", "ogg") else zipfile.ZIP_DEFLATED
                z.write(p, arc, compress_type=comp)
    with zipfile.ZipFile(ZIP) as z:
        assert z.testzip() is None
        print(ZIP, len(z.namelist()), "files", round(os.path.getsize(ZIP) / 2**20, 1), "MB")


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("masters"); s.add_argument("--only", default=""); s.add_argument("--test", default="")
    s = sp.add_parser("crftest"); s.add_argument("name"); s.add_argument("--crfs", default="30,34,38,42")
    s.add_argument("--br", default=""); s.add_argument("--cx", type=int, default=700); s.add_argument("--cy", type=int, default=420)
    s = sp.add_parser("encode"); s.add_argument("--only", default="")
    s = sp.add_parser("layouts"); s.add_argument("--only", default=""); s.add_argument("--test", default="")
    for n in ("assemble", "verify", "zip"):
        sp.add_parser(n)
    a = ap.parse_args()
    globals()["cmd_" + a.cmd](a)


if __name__ == "__main__":
    main()
