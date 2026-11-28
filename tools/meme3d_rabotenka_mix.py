"""Мем «работёнка» — кадр 9:16 как у оригинала (чёрное поле, сверху белая подпись в три строки, под ней полоса
картинки), звук оригинала байт-в-байт, выпуск (финал + копия для Telegram), лист сравнения «оригинал | наш» в одни и
те же моменты, caption.txt (сцена и хореография — meme3d_rabotenka_anim.py, разметка — meme3d_rabotenka.py).

Раскладка — оригинал × 1.5: полоса 1080×684 на y 656, строки подписи — центры на y 446 / 525 / 606, шрифт без засечек
(Inter Regular), белый.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import meme3d_pilot as P1  # noqa: E402
import meme3d_rabotenka as E  # noqa: E402

FPS = 30
DUR = E.DURATION
W, H = 1080, 1920
BAND_Y = 656
CAP_Y = [446, 525, 606]
CAP_SIZE = 60
FONTS = (ROOT.parent.parent.parent if ".claude" in str(ROOT) else ROOT) / "vendor" / "fonts"
NAME = "rabotenka"


def caption_png(out: Path) -> Path:
    from PIL import Image, ImageDraw, ImageFont

    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(str(FONTS / "Inter-Regular.ttf"), CAP_SIZE)
    for line, y in zip(E.CAPTION.split("\n"), CAP_Y):
        d.text((W / 2, y), line, font=f, fill=(255, 255, 255, 255), anchor="mm")
    im.save(out)
    return out


def compose(raw: Path, out: Path, work: Path) -> None:
    """Чёрное поле 9:16, полоса сцены на BAND_Y, подпись сверху; звук — дорожка оригинала как есть."""
    cap = caption_png(work / "caption.png")
    fc = (f"color=c=black:s={W}x{H}:r={FPS}:d={DUR:.3f}[bg];[0:v]scale={W}:-2,setsar=1[band];"
          f"[bg][band]overlay=0:{BAND_Y}:shortest=1[v0];[v0][1:v]overlay=0:0[v]")
    common = ["-fps_mode", "cfr", "-r", str(FPS), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.2", "-g", str(FPS)]
    P1._run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-loop", "1", "-i", str(cap), "-i", str(E.REF), "-filter_complex", fc,
             "-map", "[v]", "-map", "2:a:0", *common, "-preset", "slow", "-crf", "17", "-c:a", "copy", "-t", f"{DUR:.3f}", "-movflags", "+faststart",
             str(out)], "кадр 9:16 + звук")


def tg_copy(final: Path, tg: Path) -> None:
    """Копия для Telegram (≤ ~18 МБ): crf повыше, звук как есть."""
    P1._run(["ffmpeg", "-y", "-v", "error", "-i", str(final), "-c:v", "libx264", "-preset", "slow", "-crf", "22", "-maxrate", "4M", "-bufsize", "8M",
             "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(tg)], "копия для Telegram")


def _frame(video: Path, t: float, w: int, h: int):
    from PIL import Image

    png = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1", "-vf", f"scale={w}:{h}", "-f", "image2pipe",
                          "-vcodec", "png", "-"], capture_output=True, check=True).stdout
    return Image.open(BytesIO(png)).convert("RGB")


# Моменты сравнения: подъём (макушка, лоб, глаза), «Привет», «Что?», «работёнка», пауза с закрытыми глазами,
# «данные» (глаза-кружки), «Спасибо», уход вниз.
SHEET_TIMES = [0.4, 1.2, 1.8, 2.4, 3.4, 4.8, 6.5, 8.6, 12.0, 15.0, 17.6, 20.2, 22.9, 24.3, 25.0, 25.5]


def compare_sheet(final: Path, out: Path, cols: int = 4) -> None:
    """Оригинал | наш в одни и те же моменты (полоса картинки, без подписи), по парам."""
    from PIL import Image, ImageDraw, ImageFont

    bw, bh = 400, 253
    rows = (len(SHEET_TIMES) + cols - 1) // cols
    cell_w, cell_h = bw * 2 + 12, bh + 36
    im = Image.new("RGB", (cols * cell_w, rows * cell_h), (14, 14, 18))
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(str(FONTS / "Montserrat-Bold.ttf"), 20)
    for i, t in enumerate(SHEET_TIMES):
        x, y = (i % cols) * cell_w, (i // cols) * cell_h
        ref = _frame(E.REF, t, 720, 1280).crop((0, 437, 720, 893)).resize((bw, bh))
        ours = _frame(final, t, W, H).crop((0, BAND_Y, W, BAND_Y + 684)).resize((bw, bh))
        im.paste(ref, (x, y + 30))
        im.paste(ours, (x + bw + 4, y + 30))
        d.text((x + 6, y + 4), f"{t:.1f}s  оригинал | наш", font=f, fill=(255, 230, 120))
    im.save(out, quality=88)


def full_sheet(final: Path, out: Path) -> None:
    """Наш ролик целиком (9:16) в 8 моментов — как увидят в ленте."""
    from PIL import Image

    times = [0.5, 2.0, 3.5, 8.5, 14.5, 18.5, 20.2, 24.5]
    tw, th = 270, 480
    im = Image.new("RGB", (tw * len(times), th), (0, 0, 0))
    for i, t in enumerate(times):
        im.paste(_frame(final, t, tw, th), (i * tw, 0))
    im.save(out, quality=88)


def caption_txt(out_dir: Path) -> Path:
    p = out_dir / "caption.txt"
    p.write_text("Пришёл к Клоду и Кодексу с очередной идеей «на пять минут» 💀 Сколько у тебя таких проектов в заметках? Пиши 👇\n\n"
                 "#claude #codex #ии #нейросеть #программист #айти #pet_project #мем #юмор\n", "utf-8")
    return p


def contact_check(render: list[str], work: Path) -> dict:
    """Каждый кадр: меши героев (claude, kodex, user) против стола, мебели и друг друга (tools/meme3d_contacts.py)."""
    import meme3d_contacts as C

    return C.check(render, work, E.CONTACT_CHARS, E.CONTACT_TARGETS + E.CONTACT_CHARS, DUR, FPS)

def release(render: list[str], work: Path, out_dir: Path, skip_render: bool = False) -> int:
    report: dict = {}
    report["contacts"] = {k: v for k, v in contact_check(render, work).items() if k != "bad"}
    if report["contacts"]["frames_bad"]:
        print(json.dumps(report["contacts"], ensure_ascii=False, indent=1))
        raise SystemExit("герои проходят сквозь стол/мебель — см. work/contacts.json")
    raw = work / "scene.mp4"
    if not skip_render:
        P1.wait_ram(4.0)
        t0 = time.time()
        r = P1._run([*render, "--out", str(raw), "--crf", "14"], "рендер")
        report["render"] = json.loads(r.stdout.strip().splitlines()[-1])
        report["render_sec"] = round(time.time() - t0, 1)
    final, tg = out_dir / f"{NAME}.mp4", out_dir / f"{NAME}_tg.mp4"
    compose(raw, final, work)
    tg_copy(final, tg)
    compare_sheet(final, out_dir / "compare_sheet.jpg")
    full_sheet(final, out_dir / "contact_sheet.jpg")
    caption_txt(out_dir)
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(final)], capture_output=True,
                               text=True).stdout.strip() or 0)
    report.update({"video": str(final), "tg": str(tg), "size_mb": round(final.stat().st_size / 2**20, 2), "tg_mb": round(tg.stat().st_size / 2**20, 2),
                   "duration": dur})
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0
