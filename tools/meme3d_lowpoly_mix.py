"""Мем «Лоу-поли Клодик» — рендер кусками по видам и склейка, проверка проникновений по всем кадрам, подписи (слова
голоса — хормози-капсы канала; шапка правила «N/6 …», печать промпта, счётчик треугольников, финальная карточка
с шестью правилами — картинками PIL), звук (голос, лоу-фай с приседанием, удары и «вжухи» из паков), выпуск (финал +
копия для TG < 19 МБ), лист «оригинал | наш» по правилам, caption.txt (хореография — meme3d_lowpoly_anim.py,
разметка — meme3d_lowpoly.py).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import sys
import time
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import meme3d_lowpoly as E  # noqa: E402
import meme3d_lowpoly_anim as A  # noqa: E402
import meme3d_pilot as P1  # noqa: E402

FPS = 30
W, H = 1080, 1920
NAME = "lowpoly_claude"
FONTS = ROOT / "vendor" / "fonts"
YELLOW, INK, CREAM = (255, 210, 63), (29, 20, 32), (246, 230, 207)


# --------------------------------------------------------------------------- рендер кусками


def segments(b: E.Beats) -> list[tuple[int, int, str]]:
    """Куски по видам в кадрах [a, b) (смены — на сетке 1/15 с)."""
    out = []
    for t0, t1, s in b.stages():
        a, c = int(round(t0 * FPS)), int(round(t1 * FPS))
        if c > a:
            out.append((a, c, s))
    return out


def _hash(p: Path) -> str:
    return hashlib.sha1(p.read_bytes()).hexdigest()[:12]


def render(b: E.Beats, sp: dict[str, Path], work: Path, gl: str) -> tuple[Path, dict]:
    """Каждый кусок — своим видом сцены (--frames A:B); готовый кусок с той же сценой не перерисовывается.
    Склейка — concat без пересжатия (одинаковые параметры x264)."""
    segd = work / "segs"
    segd.mkdir(exist_ok=True)
    files, info = [], {}
    for i, (a, c, s) in enumerate(segments(b)):
        f = segd / f"seg{i:02d}_{s}_{a}_{c}.mp4"
        tag = f.with_suffix(".hash")
        h = _hash(sp[s])
        if not (f.is_file() and tag.is_file() and tag.read_text() == h):
            P1.wait_ram(3.5)
            t0 = time.time()
            try:
                r = P1._run([*A.render_cmd(sp[s], gl), "--frames", f"{a}:{c}", "--out", str(f), "--crf", "14"], f"рендер куска {i} ({s})")
            except RuntimeError as e:  # браузер упал (память/GPU) — один повтор программным GL
                print(f"кусок {i}: {str(e)[-200:]} — повтор на swiftshader", flush=True)
                P1.wait_ram(4.0)
                r = P1._run([*A.render_cmd(sp[s], "swiftshader"), "--frames", f"{a}:{c}", "--out", str(f), "--crf", "14"], f"рендер куска {i} ({s})")
            res = json.loads(r.stdout.strip().splitlines()[-1])
            tag.write_text(h)
            info[f.name] = {"frames": res.get("frames"), "sec": round(time.time() - t0, 1), "black": res.get("black_frames")}
            print(f"кусок {i} {s} {a}:{c} — {info[f.name]}", flush=True)
        files.append(f)
    lst = work / "segs.txt"
    lst.write_text("".join(f"file '{f.as_posix()}'\n" for f in files), "utf-8")
    raw = work / "scene.mp4"
    P1._run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(raw)], "склейка кусков")
    return raw, info


# --------------------------------------------------------------------------- проникновения


def contact_targets(sp: Path, radius: float = 1.8) -> list[str]:
    """Вещи окружения в радиусе от героя (земля, цветы, трава, таблички) — по развёрнутой сцене пресетов."""
    r = P1._run(["node", str(ROOT / "node" / "scene3d" / "presets_dump.mjs"), "--expand", str(sp)], "развернуть пресеты")
    spec = json.loads(r.stdout.strip().splitlines()[-1])
    out = []
    for o in spec.get("objects", []):
        p = o.get("position") or [0, 0, 0]
        if math.hypot(p[0] - E.HERO[0], p[2] - E.HERO[2]) < radius or o["id"] in A.CONTACT_TARGETS:
            out.append(o["id"])
    return out


def contacts(b: E.Beats, sp: dict[str, Path], work: Path, gl: str, chunk: int = 150) -> dict:
    """Все кадры ролика, каждый — сценой своего вида (у гладкого и лоу-поли разные меши): вершины и центры
    треугольников Клодика против габаритов мешей окружения (spec.checks.contacts, node/scene3d/src/contacts.ts)."""
    targets = contact_targets(sp["s4"])
    bad, worst, n_all = [], {}, 0
    for a, c, s in segments(b):
        spec = json.loads(sp[s].read_text("utf-8"))
        spec["checks"] = {"contacts": {"chars": A.CONTACT_CHARS, "targets": targets}}
        chk = work / f"scene_checks_{s}.json"
        chk.write_text(json.dumps(spec, ensure_ascii=False), "utf-8")
        for k in range(a, c, chunk):
            ts = [i / FPS for i in range(k, min(c, k + chunk))]
            n_all += len(ts)
            r = P1._run([*A.render_cmd(chk, gl), "--inspect-list", ",".join(f"{t:.7f}" for t in ts)], f"проникновения {s}")
            for x in json.loads(r.stdout.strip().splitlines()[-1])["inspect"]:
                for cid, cc in (x.get("contacts") or {}).items():
                    if cc["points"]:
                        bad.append({"t": round(x["t"], 3), "stage": s, "char": cid, **cc})
                        if cc["depth"] > worst.get(cid, {}).get("depth", -1):
                            worst[cid] = {"t": round(x["t"], 3), "stage": s, **cc}
    res = {"frames": n_all, "frames_bad": len({x["t"] for x in bad}), "targets": len(targets), "worst": worst, "bad": bad[:200]}
    (work / "contacts.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    return res


# --------------------------------------------------------------------------- подписи


def caption_words(tl: dict) -> list[dict]:
    lines = [{"text": ln["text"], "heard": ln["heard"], "start": ln["start"], "end": ln["end"]} for ln in tl["lines"]]
    return P1.caption_words(lines)


def captions(video: Path, words: list[dict], out: Path, work: Path, dur: float) -> None:
    """Слова голоса — хормози-капсы канала (по слову, активное жёлтым), как в сериях 9–12."""
    from app.motion_render_comp import build_compositor_args, write_comp

    layers = [{"id": "caps", "type": "captions", "start": 0.0, "end": dur, "x": 0.5, "y": 0.8,
               "props": {"style": "hormozi", "size": 80, "activeColor": "#FFD23F", "uppercase": True, "maxWords": 1, "maxLines": 1,
                         "stroke": {"color": "#2b1810", "width": 11}}}]
    comp = write_comp(work / "comp.json", width=W, height=H, fps=FPS, duration=dur, layers=layers, camera=[], words=words)
    (work / "assets.json").write_text("{}", "utf-8")
    proc = subprocess.run(build_compositor_args(comp, work / "assets.json", input_path=video, output_path=out), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False, stdin=subprocess.DEVNULL)
    if proc.returncode != 0 or not out.is_file():
        raise RuntimeError(f"субтитры: {proc.stderr.strip()[-1200:]}")


def _font(name: str, size: int):
    from PIL import ImageFont

    return ImageFont.truetype(str(FONTS / name), size)


def _runs_png(lines: list[list[tuple[str, tuple]]], size: int, out: Path, *, y: float, font: str = "Montserrat-Black.ttf", stroke: int = 9,
              lead: float = 1.12) -> tuple[Path, tuple]:
    """Строки из цветных кусков (белый текст, жёлтые акценты) с тёмной обводкой и мягкой тенью — по центру, верх на y."""
    from PIL import Image, ImageDraw, ImageFilter

    f = _font(font, size)
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh = Image.new("L", (W, H), 0)
    d, ds = ImageDraw.Draw(im), ImageDraw.Draw(sh)
    cy = int(H * y)
    for ln in lines:
        total = sum(f.getlength(t) for t, _c in ln)
        x = (W - total) / 2
        for text, col in ln:
            ds.text((x, cy + size * 0.08), text, font=f, fill=200, stroke_width=stroke)
            d.text((x, cy), text, font=f, fill=col, stroke_width=stroke, stroke_fill=INK)
            x += f.getlength(text)
        cy += int(size * lead)
    shadow = sh.filter(ImageFilter.GaussianBlur(size * 0.12))
    base = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    base.putalpha(shadow.point(lambda v: int(v * 0.55)))
    base.alpha_composite(im)
    bbox = base.getbbox() or (0, 0, 2, 2)
    base.crop(bbox).save(out)
    return out, bbox


def _wrap(text: str, f, width: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        nxt = f"{cur} {w}".strip()
        if f.getlength(nxt) > width and cur:
            lines.append(cur)
            cur = w
        else:
            cur = nxt
    return lines + ([cur] if cur else [])


RULES = [("1", "лоу-поли: 300 треугольников, плоские грани"), ("2", "текстуры 64 px, рисуем кодом"), ("3", "кадр 270×480, без сглаживания"),
         ("4", "вершины к сетке + дизеринг"), ("5", "разрежь объект, подпиши деталь"), ("6", "новая поза на каждую фразу")]


def rule_header(n: int, out: Path) -> tuple[Path, tuple]:
    """«N/6 правило» — номер жёлтым, текст белым, до двух строк, сверху кадра."""
    f = _font("Montserrat-Black.ttf", 60)
    num, text = f"{n}/6 ", RULES[n - 1][1]
    rows = _wrap(text, f, W - 160 - int(f.getlength(num)))
    lines = [[(num, YELLOW), (rows[0], (255, 255, 255))]] + [[(r, (255, 255, 255))] for r in rows[1:]]
    return _runs_png(lines, 60, out, y=0.075)


def card_png(out: Path) -> tuple[Path, tuple]:
    """Финал: промпт целиком на кремовой карточке (как «full prompt» оригинала) — шаблон «про ___» и шесть правил."""
    from PIL import Image, ImageDraw

    cw, pad = 940, 44
    f, fb = _font("Montserrat-ExtraBold.ttf", 40), _font("Montserrat-Black.ttf", 44)
    rows: list[tuple[str, str, object]] = [(">", "сделай объяснялку про ___", fb)]
    for n, t in RULES:
        for i, r in enumerate(_wrap(t, f, cw - 2 * pad - 60)):
            rows.append((n if i == 0 else "", r, f))
    lh = 54
    ch = pad * 2 + lh * len(rows) + 12
    im = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, cw - 1, ch - 1), radius=34, fill=CREAM + (250,), outline=INK, width=6)
    y = pad
    for i, (n, t, ft) in enumerate(rows):
        d.text((pad, y), n, font=fb, fill=(216, 52, 44))
        d.text((pad + 56, y), t, font=ft, fill=INK)
        y += lh + (12 if i == 0 else 0)
    x0, y0 = (W - cw) // 2, int(H * 0.085)
    im.save(out)
    return out, (x0, y0, x0 + cw, y0 + ch)


def chip_png(text: str, out: Path, y: float, bg=(29, 20, 32), fg=(255, 255, 255)) -> tuple[Path, tuple]:
    from PIL import Image, ImageDraw

    f = _font("Montserrat-Black.ttf", 54)
    tw = int(f.getlength(text))
    w, h = tw + 64, 92
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=26, fill=bg + (235,))
    d.text((32, h / 2 + 2), text, font=f, fill=fg, anchor="lm")
    im.save(out)
    x0, y0 = (W - w) // 2, int(H * y)
    return out, (x0, y0, x0 + w, y0 + h)


def overlay_items(b: E.Beats, work: Path) -> list[dict]:
    """Надписи поверх ролика: крючок (3 строки как у оригинала), печать промпта, шапки правил, чипы, карточка."""
    d = work / "ovl"
    d.mkdir(exist_ok=True)
    L = b.L
    items = []

    def add(pb, t0, t1, pop=False):
        items.append({"png": pb[0], "box": pb[1], "t0": round(t0, 3), "t1": round(t1, 3), "pop": pop})

    wh = (255, 255, 255)
    add(_runs_png([[("Как сделать", wh)], [("лоу-поли видео", YELLOW)], [("с Клодом", wh)]], 92, d / "hook.png", y=0.07, lead=1.05), 0.0, b.S0)
    # Промпт печатается за время реплики «Пишем: сделай объяснялку про Клодика».
    text = "сделай объяснялку про Клодика"
    t0, t1 = L["prompt"]["heard"][1]["t0"] - 0.1, L["prompt"]["end"]
    steps = 12
    for k in range(1, steps + 1):
        part = text[: max(1, round(len(text) * k / steps))]
        cur = "|" if k < steps else ""  # курсор (у Montserrat нет «▌»)
        # Две строки, как у оригинала: «> сделай объяснялку» / «про Клодика» (одной строкой не влезает в 1080).
        cut = len("сделай объяснялку")
        rows = [[("> ", YELLOW), (part[:cut] + (cur if len(part) <= cut else ""), wh)]]
        if len(part) > cut:
            rows.append([(part[cut:].strip() + cur, wh)])
        pb = _runs_png(rows, 62, d / f"prompt{k:02d}.png", y=0.08)
        a = t0 + (t1 - t0) * (k - 1) / steps
        add(pb, b.S0 if k == 1 else a, (t0 + (t1 - t0) * k / steps) if k < steps else b.T1)
    # Шапки правил: с номера правила до следующего.
    spans = [(1, b.T1 - 0.45, b.T2 - 0.5), (2, b.T2 - 0.45, b.T3 - 0.5), (3, b.T3 - 0.45, b.T4 - 0.5), (4, b.T4 - 0.45, L["r5"]["start"]),
             (5, L["r5"]["start"], L["r6"]["start"]), (6, L["r6"]["start"], L["outro"]["start"] - 0.05)]
    for n, a, c in spans:
        add(rule_header(n, d / f"rule{n}.png"), a, c, pop=True)
    add(chip_png(f"△ {E.TRIS['smooth']:,} → {E.TRIS['low']}".replace(",", " "), d / "chip_tris.png", 0.24), b.wire0, b.T1 + 1.6, pop=True)
    add(chip_png("64 × 64 px", d / "chip_tex.png", 0.24), b.T2, b.T2 + 1.6, pop=True)
    add(chip_png("1080×1920 → 270×480", d / "chip_res.png", 0.24), b.T3, b.T3 + 1.8, pop=True)
    add(chip_png("snap · jitter · 15 бит", d / "chip_psx.png", 0.24), b.T4, b.T4 + 1.8, pop=True)
    add(card_png(d / "card.png"), L["outro"]["start"] - 0.05, b.dur, pop=True)
    return items


def overlays(video: Path, items: list[dict], out: Path, work: Path) -> None:
    """PNG поверх по времени; pop — первые 0.12 с картинка «впрыгивает» (масштаб 0.8 → 1)."""
    args = ["ffmpeg", "-y", "-v", "error", "-i", str(video)]
    for it in items:
        args += ["-framerate", str(FPS), "-loop", "1", "-i", str(it["png"])] if it["pop"] else ["-i", str(it["png"])]
    chain, last = [], "0:v"
    for n, it in enumerate(items, start=1):
        x0, y0, x1, y1 = it["box"]
        en = f"between(t,{it['t0']:.3f},{it['t1'] - 0.001:.3f})"
        src = f"[{n}:v]"
        if it["pop"]:
            # Впрыгивание: масштаб по времени (eval=frame; время зацикленной картинки — время ролика), центр на месте.
            w0, h0 = x1 - x0, y1 - y0
            k = f"max(0.8,min(1,0.8+0.2*(t-{it['t0']:.3f})/0.12))"
            chain.append(f"{src}scale=w='trunc({w0}*{k}/2)*2':h='trunc({h0}*{k}/2)*2':eval=frame[p{n}]")
            src = f"[p{n}]"
            xs, ys = f"{(x0 + x1) / 2:.1f}-overlay_w/2", f"{(y0 + y1) / 2:.1f}-overlay_h/2"
        else:
            xs, ys = str(x0), str(y0)
        chain.append(f"[{last}]{src}overlay=x='{xs}':y='{ys}':eval=frame:shortest=0:enable='{en}'[v{n}]")
        last = f"v{n}"
    script = work / "ovl_filter.txt"
    script.write_text(";\n".join(chain), "utf-8")
    args += ["-filter_complex_script", str(script), "-map", f"[{last}]", "-t", f"{_dur(video):.3f}", "-c:v", "libx264", "-crf", "14", "-preset", "medium",
             "-pix_fmt", "yuv420p", "-an", str(out)]
    P1._run(args, "надписи")


def _dur(video: Path) -> float:
    r = P1._run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)], "длина")
    return float(r.stdout.strip())


# --------------------------------------------------------------------------- звук


def sfx_list(b: E.Beats) -> list[dict]:
    """Только настоящие записи (freesound CC0, kenney); громкость — здесь."""
    fs, ki = P1.PACKS / "freesound", P1.PACKS / "kenney-interface"
    L = b.L
    out = [
        {"t": 0.02, "path": fs / "pop-cartoon.ogg", "volume": 0.3},
        {"t": L["prompt"]["heard"][1]["t0"] - 0.1, "path": fs / "typing.ogg", "volume": 0.2, "len": L["prompt"]["end"] - L["prompt"]["heard"][1]["t0"]},
        {"t": b.appear - 0.42, "path": fs / "whoosh-1.ogg", "volume": 0.25},
        {"t": b.appear - 0.02, "path": fs / "impact-low.ogg", "volume": 0.35, "len": 0.8},
        {"t": b.appear + 0.02, "path": fs / "boing.ogg", "volume": 0.14, "len": 0.5},
        {"t": b.wire0, "path": ki / "select_002.ogg", "volume": 0.3},
        {"t": b.T1 - 0.02, "path": fs / "hit-transition.ogg", "volume": 0.3, "len": 0.8},
        {"t": b.T2 - 0.02, "path": fs / "pop.ogg", "volume": 0.4},
        {"t": b.T2, "path": ki / "maximize_004.ogg", "volume": 0.3},
        {"t": b.T3 - 0.02, "path": fs / "glitch.ogg", "volume": 0.25, "len": 0.5},
        {"t": b.T4 - 0.02, "path": fs / "glitch-2.ogg", "volume": 0.25, "len": 0.6},
        {"t": b.CUT - 0.03, "path": fs / "chop.ogg", "volume": 0.4, "len": 0.6},
        {"t": b.CUT + 0.05, "path": fs / "whoosh-3.ogg", "volume": 0.2},
        {"t": L["r5c"]["heard"][2]["t0"], "path": fs / "ding.ogg", "volume": 0.22},
        {"t": L["r5w"]["heard"][2]["t0"], "path": fs / "sad-trombone.ogg", "volume": 0.12, "len": 1.3},
        {"t": b.CLOSE + 0.08, "path": fs / "punch.ogg", "volume": 0.3, "len": 0.5},
        {"t": L["r6"]["heard"][1]["t0"] - 0.05, "path": fs / "record-scratch.ogg", "volume": 0.2, "len": 0.5},
        {"t": L["outro"]["start"] - 0.08, "path": fs / "whoosh-2.ogg", "volume": 0.2},
    ]
    for i, t in enumerate(b.POSES):
        out.append({"t": t - 0.02, "path": fs / ("boing-2.ogg" if i in (2, 4) else "pop.ogg"), "volume": 0.18 if i in (2, 4) else 0.28, "len": 0.5})
    return out


def mix(b: E.Beats, video: Path, voice: Path, out: Path, work: Path, report: dict) -> None:
    import meme3d_ep9_anim as A9
    from app.audio_mix_model import ebur128
    from app.motion import asset_key
    from app.motion_render import build_audio_layers_args, speech_level_db
    from app.stories_3d import voice_lufs

    dur = b.dur
    music = P1.MUSIC_DIR / "lofi-beat.mp3"
    voice_db = voice_lufs(voice)
    m_lufs = float(ebur128(music)["i"])
    gain = round(voice_db - m_lufs, 2)
    spans = [(ln["start"], ln["end"]) for ln in b.tl["lines"]]
    music_file = ducked_music(music, spans, gain, work / "music_ducked.wav", dur, A9)
    layers = [{"id": "voice", "type": "audio", "start": 0.0, "end": dur, "props": {"asset_id": 9001, "mode": "track", "volume": 1.0, "role": "voice"}},
              {"id": "music", "type": "audio", "start": 0.0, "end": dur, "props": {"asset_id": 9002, "mode": "track", "volume": 1.0, "gain_db": 0.0, "role": "music"}}]
    assets = {asset_key(9001): str(voice), asset_key(9002): str(music_file)}
    report["music"] = {"file": music.name, "lufs": m_lufs, "voice_lufs": voice_db}
    notes: list[str] = []
    for n, s in enumerate(sfx_list(b)):
        if not Path(s["path"]).is_file():
            notes.append(f"нет звука {s['path']}")
            continue
        key = 9100 + n
        assets[asset_key(key)] = str(s["path"])
        end = s["t"] + float(s.get("len") or 2.5)
        layers.append({"id": f"sfx{n}", "type": "audio", "start": round(max(0.0, s["t"]), 3), "end": round(min(dur, end), 3),
                       "props": {"asset_id": key, "volume": s["volume"], "mode": "effect", **({"fadeOut": 0.05} if s.get("len") else {})}})
    pre = work / "mixed.mp4"
    args = build_audio_layers_args(video, pre, layers, assets, dur, clip_has_audio=False, speech_db=speech_level_db(voice), notes=notes)
    P1._run(args, "сведение")
    P1._run(["ffmpeg", "-y", "-v", "error", "-i", str(pre), "-c:v", "copy", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "192k",
             "-ar", "48000", str(out)], "громкость")
    report["mix_notes"] = notes


def ducked_music(music: Path, spans, gain_db: float, out: Path, dur: float, A9) -> Path:
    """Лоу-фай под весь ролик: приседает под голос (кривая серии 9), вход и уход плавные. Стерео 48 кГц."""
    import wave

    import numpy as np

    sr = 48000
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", str(music), "-ac", "2", "-ar", str(sr), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    src = np.frombuffer(pcm, dtype=np.float32).reshape(-1, 2)
    n = int(dur * sr)
    y = np.tile(src, (int(math.ceil(n / len(src))), 1))[:n].copy()
    t = np.arange(n) / sr
    edge = np.clip(t / 0.3, 0, 1) * np.clip((dur - t) / 0.8, 0, 1)
    curve = A9.duck_curve(spans, dur, A9.MUSIC_GAP_LU, A9.MUSIC_SPEECH_LU)
    db = np.interp(t, np.arange(len(curve)) / 100, curve) + gain_db
    y *= (edge * 10 ** (db / 20)).astype(np.float32)[:, None]
    q = (np.clip(y, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(q.tobytes())
    return out


# --------------------------------------------------------------------------- проверки, листы, выпуск


def script_tokens() -> list[str]:
    nums = {"300": "триста", "64": "шестьдесят четыре", "270": "двести семьдесят", "480": "четыреста восемьдесят", "whatsapp": "вотсап"}
    out = []
    for *_r, text, _g in E.LINES:
        for w in text.replace("—", " ").split():
            n = re.sub(r"[^а-яa-z0-9]", "", w.lower().replace("ё", "е"))
            if n:
                out += nums.get(n, n).split()
    return out


def check_words(final: Path, work: Path) -> dict:
    """Whisper по готовому ролику — сверка со сценарием (слова по порядку)."""
    import difflib

    import meme3d_voice as V

    probe = work / "final_check.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(final), "-ac", "1", "-ar", "16000", str(probe)], check=True)
    probe.with_suffix(".words.json").unlink(missing_ok=True)
    heard = [w for w in V.words(probe) if w["t1"] - w["t0"] > 0.02]
    nums = {"300": "триста", "64": "шестьдесят четыре", "270": "двести семьдесят", "480": "четыреста восемьдесят", "10": "десять", "whatsapp": "вотсап"}
    got = []
    for h in heard:
        n = re.sub(r"[^а-яa-z0-9]", "", h["w"].lower().replace("ё", "е"))
        if n:
            got += nums.get(n, n).split()
    want = script_tokens()
    sm = difflib.SequenceMatcher(a=want, b=got, autojunk=False)
    diffs = [(op, " ".join(want[i1:i2]), " ".join(got[j1:j2])) for op, i1, i2, j1, j2 in sm.get_opcodes() if op != "equal"]
    return {"ratio": round(sm.ratio(), 3), "script_words": len(want), "heard_words": len(got), "diffs": diffs}


# Пары «оригинал | наш» по правилам: (подпись, секунда оригинала, имя момента у нас).
PAIRS = [("крючок", 1.8, "hook"), ("промпт", 7.3, "prompt"), ("гладкий", 9.6, "soap"), ("1 лоу-поли", 13.6, "t1"), ("2 текстуры", 17.6, "t2"),
         ("3 270×480", 21.4, "t3"), ("4 дрожь", 24.4, "t4"), ("5 разрез", 28.6, "cut"), ("6 позы", 33.4, "poses"), ("финал", 40.0, "card")]


def our_time(b: E.Beats, key: str) -> float:
    L = b.L
    return {"hook": 1.6, "prompt": L["prompt"]["end"] - 0.3, "soap": L["soap"]["heard"][3]["t0"], "t1": L["r1c"]["start"] + 0.3,
            "t2": L["r2c"]["start"] + 0.3, "t3": L["r3c"]["start"] + 0.5, "t4": L["r4c"]["start"] + 0.4, "cut": L["r5w"]["start"] + 0.4,
            "poses": b.POSES[4] + 0.3, "card": L["outro"]["start"] + 1.2}[key]


def _frame(video: Path, t: float, w: int, h: int):
    from PIL import Image

    png = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1", "-vf", f"scale={w}:{h}", "-f", "image2pipe",
                          "-vcodec", "png", "-"], capture_output=True, check=True).stdout
    return Image.open(BytesIO(png)).convert("RGB")


def compare_sheet(b: E.Beats, final: Path, out: Path) -> None:
    """Лист сравнения: сверху — оригинал (video_45314), снизу — наш, по одному кадру на правило."""
    from PIL import Image, ImageDraw

    tw, th = 270, 480
    cols = len(PAIRS)
    im = Image.new("RGB", (cols * tw, 2 * th + 80), (12, 12, 16))
    d = ImageDraw.Draw(im)
    f = _font("Montserrat-Bold.ttf", 20)
    for i, (lab, tr, key) in enumerate(PAIRS):
        x = i * tw
        to = our_time(b, key)
        d.text((x + 6, 6), f"{lab}", font=f, fill=(255, 230, 120))
        d.text((x + 6, 30), f"реф {tr:.1f}s · наш {to:.1f}s", font=_font("Montserrat-Bold.ttf", 15), fill=(200, 200, 210))
        im.paste(_frame(E.REF, tr, tw, th), (x, 56))
        im.paste(_frame(final, to, tw, th), (x, 56 + th + 24))
    im.save(out, quality=88)


def caption_txt(out_dir: Path) -> Path:
    p = out_dir / "caption.txt"
    p.write_text("Шесть правил лоу-поли — показываю на себе 💀 Под конец я пустой внутри и без весов. Какое правило ударило сильнее? Пиши 👇\n\n"
                 "#claude #ии #нейросеть #lowpoly #3d #threejs #мем #юмор\n", "utf-8")
    return p


def release(b: E.Beats, sp: dict[str, Path], work: Path, out_dir: Path, gl: str, skip_render: bool = False) -> int:
    import meme3d_ep6_anim as A6
    import meme3d_ep8_anim as A8
    import meme3d_ep9_anim as A9

    report: dict = {"duration": b.dur, "stages": b.stages()}
    res = contacts(b, sp, work, gl)
    report["contacts"] = {k: v for k, v in res.items() if k != "bad"}
    if res["frames_bad"]:
        print(json.dumps(report["contacts"], ensure_ascii=False, indent=1))
        raise SystemExit("Клодик проходит сквозь вещи — см. work/contacts.json")
    raw = work / "scene.mp4"
    if not skip_render:
        t0 = time.time()
        raw, report["render"] = render(b, sp, work, gl)
        report["render_sec"] = round(time.time() - t0, 1)
    words = caption_words(b.tl)
    capped = work / "caps.mp4"
    captions(raw, words, capped, work, b.dur)
    ovl = work / "ovl.mp4"
    overlays(capped, overlay_items(b, work), ovl, work)
    mixed = work / "final_mix.mp4"
    mix(b, ovl, work / "voice.wav", mixed, work, report)
    final, tg = out_dir / f"{NAME}.mp4", out_dir / f"{NAME}_tg.mp4"
    A9.encode(mixed, final, tg, work, dur=b.dur)
    compare_sheet(b, final, out_dir / "compare_sheet.jpg")
    shots = A.shots(b)
    times = [round((s0 + s1) / 2, 2) for s0, s1, *_ in shots]
    P1.frame_sheet(final, times, [f"{t:.1f}s {lid}" for t, (_a, _b, lid, _k) in zip(times, shots)], out_dir / "contact_sheet.jpg", cols=9)
    caption_txt(out_dir)
    report.update({"video": str(final), "tg": str(tg), "size_mb": round(final.stat().st_size / 2**20, 2), "tg_mb": round(tg.stat().st_size / 2**20, 2),
                   "caption_check": str(A6.caption_check(final, words, out_dir)), "whisper": check_words(final, work)})
    report["sub_sync"] = A8.sub_sync(words, work)
    report["spend_rub"] = __import__("meme3d_lowpoly_voice").spent(out_dir / "spend.log")
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1)[:5000])
    return 0
