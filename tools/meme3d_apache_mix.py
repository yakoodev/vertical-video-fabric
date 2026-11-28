"""Мем «Апач» — подписи в стиле канала (шапка сверху + белые жирные капсы по словам, как в серии 11 и в оригинале),
звук оригинала байт-в-байт, выпуск (финал + копия для TG), лист кадров «оригинал | наш», caption.txt, проверка
проникновений перед рендером (сцена и хореография — meme3d_apache_anim.py, разметка — meme3d_apache.py).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import meme3d_apache as E  # noqa: E402
import meme3d_contacts as C  # noqa: E402
import meme3d_ep11_mix as M11  # noqa: E402
import meme3d_pilot as P1  # noqa: E402

FPS = 30
DUR = E.DURATION
W, H = 1080, 1920
NAME = "apache"
FONTS = M11.FONTS
HOLD = 0.35


def _short(w: str) -> bool:
    core = re.sub(r"[^\wа-яё]", "", w.lower())
    return len(core) <= 3


def caption_chunks() -> list[dict]:
    """Короткие слова (а, как, вы, и, это, на, нет, чем, что) идут вместе со следующим, если пауза < 0.15 с."""
    ws = E.words()
    out: list[dict] = []
    i = 0
    while i < len(ws):
        text, t0, t1 = ws[i]["w"], ws[i]["t0"], ws[i]["t1"]
        while _short(text.split()[-1]) and not re.search(r"[?!,.…»]$", text) and i + 1 < len(ws) and ws[i + 1]["t0"] - t1 < 0.15 \
                and len(text) < 14:
            i += 1
            text, t1 = f"{text} {ws[i]['w']}", ws[i]["t1"]
        out.append({"text": text, "t0": t0, "t1": t1})
        i += 1
    for k, c in enumerate(out):
        nxt = out[k + 1]["t0"] if k + 1 < len(out) else DUR
        c["show0"], c["show1"] = round(c["t0"], 3), round(min(nxt, c["t1"] + HOLD, DUR), 3)
    return out


def captions(video: Path, out: Path, work: Path) -> list[dict]:
    d = work / "caps"
    d.mkdir(exist_ok=True)
    items = []
    png, box = M11._text_png(E.HEADER, M11.HEAD_FONT, M11.HEAD_SIZE, 0, M11.HEAD_Y, d / "header.png", upper=False)
    items.append({"png": png, "box": box, "t0": 0.0, "t1": DUR})
    chunks = caption_chunks()
    for k, c in enumerate(chunks):
        png, box = M11._text_png(c["text"], M11.CAP_FONT, M11.CAP_SIZE, M11.CAP_TRACK, 0.74, d / f"cap{k:02d}.png")
        items.append({"png": png, "box": box, "t0": c["show0"], "t1": c["show1"]})
    args = ["ffmpeg", "-y", "-v", "error", "-i", str(video)]
    for it in items:
        args += ["-i", str(it["png"])]
    chain, last = [], "0:v"
    for n, it in enumerate(items, start=1):
        x, y = it["box"][0], it["box"][1]
        chain.append(f"[{last}][{n}:v]overlay={x}:{y}:enable='between(t,{it['t0']:.3f},{it['t1'] - 0.001:.3f})'[v{n}]")
        last = f"v{n}"
    script = work / "caps_filter.txt"
    script.write_text(";\n".join(chain), "utf-8")
    args += ["-filter_complex_script", str(script), "-map", f"[{last}]", "-c:v", "libx264", "-crf", "14", "-preset", "medium", "-pix_fmt", "yuv420p",
             "-an", str(out)]
    P1._run(args, "подписи")
    return chunks


def encode(src: Path, final: Path, tg: Path) -> None:
    common = ["-fps_mode", "cfr", "-r", str(FPS), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.2", "-g", str(FPS)]
    amap = ["-map", "0:v:0", "-map", "1:a:0", "-c:a", "copy", "-t", f"{DUR:.3f}", "-movflags", "+faststart"]
    P1._run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-i", str(E.REF), *common, "-preset", "slow", "-crf", "17", "-maxrate", "12M",
             "-bufsize", "24M", *amap, str(final)], "финал")
    P1._run(["ffmpeg", "-y", "-v", "error", "-i", str(final), "-c:v", "libx264", "-preset", "slow", "-crf", "23", "-maxrate", "5M", "-bufsize", "10M",
             "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(tg)], "копия для Telegram")


def _frame(video: Path, t: float, w: int, h: int):
    from PIL import Image

    png = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1", "-vf", f"scale={w}:{h}", "-f", "image2pipe",
                          "-vcodec", "png", "-"], capture_output=True, check=True).stdout
    return Image.open(BytesIO(png)).convert("RGB")


def sheet(final: Path, out: Path, cols: int = 5) -> None:
    """По кадру из середины каждого плана: оригинал (сверху, 4:3) и наш (9:16) — в одни и те же моменты."""
    from PIL import Image, ImageDraw, ImageFont

    times = [round((a + b) / 2, 2) for a, b, _ in E.SHOTS]
    names = [n for _a, _b, n in E.SHOTS]
    tw, th, rh = 270, 480, 203
    rows = (len(times) + cols - 1) // cols
    cell = rh + th + 40
    im = Image.new("RGB", (cols * tw, rows * cell), (12, 12, 16))
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(str(FONTS / "Montserrat-Bold.ttf"), 18)
    for i, (t, n) in enumerate(zip(times, names)):
        x, y = (i % cols) * tw, (i // cols) * cell
        d.text((x + 6, y + 6), f"{t:.1f}s {n}", font=f, fill=(255, 230, 120))
        im.paste(_frame(E.REF, t, tw, rh), (x, y + 32))
        im.paste(_frame(final, t, tw, th), (x, y + 32 + rh + 4))
    im.save(out, quality=88)


def caption_txt(out_dir: Path) -> Path:
    p = out_dir / "caption.txt"
    p.write_text("Пилили с Клодом GTA 7, сборка 99%… и тут «Лимиты кончились». А следом — «Аккаунт заблокирован» 💀 На каком проценте тебя накрыло? Пиши 👇\n\n"
                 "#claude #ии #нейросеть #программист #gta7 #лимиты #бан #мем #юмор\n", "utf-8")
    return p


def release(render: list[str], work: Path, out_dir: Path, skip_render: bool = False) -> int:
    report: dict = {"contacts": {k: v for k, v in C.check(render, work, E.CONTACT_CHARS, E.CONTACT_TARGETS, DUR, FPS).items()
                                 if k != "bad"}}
    if report["contacts"]["frames_bad"]:
        print(json.dumps(report["contacts"], ensure_ascii=False, indent=1))
        raise SystemExit("герои проходят сквозь мебель/друг друга — см. work/contacts.json")
    raw = work / "scene.mp4"
    if not skip_render:
        P1.wait_ram(4.0)
        t0 = time.time()
        r = P1._run([*render, "--out", str(raw), "--crf", "14"], "рендер")
        report["render"] = json.loads(r.stdout.strip().splitlines()[-1])
        report["render_sec"] = round(time.time() - t0, 1)
    capped = work / "caps.mp4"
    report["captions"] = captions(raw, capped, work)
    final, tg = out_dir / f"{NAME}.mp4", out_dir / f"{NAME}_tg.mp4"
    encode(capped, final, tg)
    sheet(final, out_dir / "compare_sheet.jpg")
    caption_txt(out_dir)
    report.update({"video": str(final), "tg": str(tg), "size_mb": round(final.stat().st_size / 2**20, 2), "tg_mb": round(tg.stat().st_size / 2**20, 2)})
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "captions"}, ensure_ascii=False, indent=1))
    return 0
