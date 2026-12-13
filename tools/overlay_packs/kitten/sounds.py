"""Звуки набора «котёнок»: алерты и стингеры из CC0-записей (freesound-пак сервиса + Kenney Interface).

Выход: D:\\vvf-offload\\overlay_packs\\kitten\\pack\\sounds\\  (ogg + mp3 на каждый звук)
  + alerts\\<event>_sound_preview.mp4 — превью алерта со звуком
  + alerts\\stinger_<name>_{sound,quiet}.webm — стингер с дорожкой (громкий/тихий), исходный без звука остаётся.

Запуск: .venv\\Scripts\\python.exe tools\\overlay_packs\\kitten\\sounds.py
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
FS = REPO / "vendor" / "packs" / "freesound"
KI = Path(r"D:\vvf-offload\packs_ctx\packs_add\kenney-interface")
PACK = Path(r"D:\vvf-offload\overlay_packs\kitten\pack")
OUT = PACK / "sounds"
ALERTS = PACK / "alerts"

# (файл, время старта в с, усиление в дБ). Тайминги — по листам кадров алертов (4.5 с, появление ~0.3 с).
ALERT_SFX: dict[str, list[tuple[Path, float, float]]] = {
    "new_follower": [(KI / "pluck_002.ogg", 0.25, -2), (FS / "triangle.ogg", 0.55, -10)],
    "new_subscriber": [(KI / "drop_002.ogg", 0.30, -4), (KI / "confirmation_002.ogg", 0.75, -2),
                       (FS / "ding.ogg", 0.95, -9)],
    "donation": [(KI / "pluck_001.ogg", 0.30, -4), (FS / "ding.ogg", 0.95, -6), (FS / "cha-ching.ogg", 1.05, -10)],
    "raid": [(FS / "pop-cartoon.ogg", 0.25, -4), (FS / "cheer.ogg", 0.40, -14), (KI / "confirmation_001.ogg", 0.90, -3)],
    "cheers": [(KI / "glass_002.ogg", 0.55, -3), (KI / "glass_003.ogg", 1.05, -4), (KI / "glass_001.ogg", 1.75, -4),
               (KI / "glass_002.ogg", 2.30, -5)],
    "gift_sub": [(KI / "drop_001.ogg", 0.30, -4), (KI / "drop_002.ogg", 0.55, -5), (FS / "pop.ogg", 0.95, -4),
                 (KI / "confirmation_002.ogg", 1.15, -3)],
}
ALERT_LEN = 4.5

STINGER_SFX: dict[str, list[tuple[Path, float, float]]] = {
    "paw": [(FS / "whoosh-2.ogg", 0.12, -3), (KI / "drop_002.ogg", 0.47, -2), (FS / "whoosh-1.ogg", 0.95, -7)],
    "blanket": [(FS / "whoosh-4.ogg", 0.0, -4), (KI / "pluck_002.ogg", 0.40, -6)],
}
STINGER_LEN = 1.6


def run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def mix(layers: list[tuple[Path, float, float]], length: float, out_wav: Path) -> None:
    cmd = ["ffmpeg", "-v", "error", "-y"]
    for f, _, _ in layers:
        cmd += ["-i", str(f)]
    parts, labels = [], []
    for i, (_, t, g) in enumerate(layers):
        ms = int(t * 1000)
        parts.append(f"[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={g}dB,"
                     f"adelay={ms}|{ms}[a{i}]")
        labels.append(f"[a{i}]")
    fade_st = max(0.0, length - 0.35)
    parts.append(f"{''.join(labels)}amix=inputs={len(layers)}:normalize=0:duration=longest,"
                 f"apad=whole_dur={length},atrim=0:{length},afade=t=out:st={fade_st}:d=0.35,"
                 f"alimiter=limit=0.89[out]")
    cmd += ["-filter_complex", ";".join(parts), "-map", "[out]", "-ar", "48000", str(out_wav)]
    run(cmd)


def peak_norm(wav: Path, out: Path, peak_db: float) -> None:
    r = subprocess.run(["ffmpeg", "-v", "info", "-i", str(wav), "-af", "volumedetect", "-f", "null", "-"],
                       capture_output=True, text=True)
    mx = 0.0
    for line in r.stderr.splitlines():
        if "max_volume" in line:
            mx = float(line.split(":")[1].replace("dB", ""))
    run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-af", f"volume={peak_db - mx}dB", str(out)])


def export(wav: Path, stem: str) -> None:
    run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-c:a", "libvorbis", "-q:a", "6", str(OUT / f"{stem}.ogg")])
    run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-c:a", "libmp3lame", "-b:a", "192k", str(OUT / f"{stem}.mp3")])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = OUT / "_tmp"
    tmp.mkdir(exist_ok=True)
    credits: set[str] = set()

    for ev, layers in ALERT_SFX.items():
        raw, norm = tmp / f"{ev}_raw.wav", tmp / f"{ev}.wav"
        mix(layers, ALERT_LEN, raw)
        peak_norm(raw, norm, -3.0)
        export(norm, f"alert_{ev}")
        credits.update(str(f) for f, _, _ in layers)
        prev = ALERTS / f"{ev}_preview.mp4"
        if prev.exists():
            run(["ffmpeg", "-v", "error", "-y", "-i", str(prev), "-i", str(norm), "-map", "0:v", "-map", "1:a",
                 "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart",
                 str(ALERTS / f"{ev}_sound_preview.mp4")])

    for name, layers in STINGER_SFX.items():
        raw, norm = tmp / f"st_{name}_raw.wav", tmp / f"st_{name}.wav"
        mix(layers, STINGER_LEN, raw)
        peak_norm(raw, norm, -3.0)
        export(norm, f"stinger_{name}")
        credits.update(str(f) for f, _, _ in layers)
        src = ALERTS / f"stinger_{name}.webm"
        for tag, gain in (("sound", 0.0), ("quiet", -12.0)):
            run(["ffmpeg", "-v", "error", "-y", "-c:v", "libvpx-vp9", "-i", str(src), "-i", str(norm),
                 "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-af", f"volume={gain}dB", "-c:a", "libopus",
                 "-b:a", "128k", "-shortest", str(ALERTS / f"stinger_{name}_{tag}.webm")])

    items = {x["file"]: x["source_url"] for x in json.loads((FS / "items.json").read_text(encoding="utf-8"))}
    lines = ["Sounds: all CC0 1.0 (public domain).", ""]
    for c in sorted(credits):
        p = Path(c)
        if p.parent == FS:
            lines.append(f"{p.name} - freesound.org, CC0 - {items.get(p.name, '')}")
        else:
            lines.append(f"{p.name} - Kenney 'Interface Sounds' (kenney.nl), CC0")
    (OUT / "SOUND_CREDITS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for f in tmp.iterdir():
        f.unlink()
    tmp.rmdir()
    print("done", len(ALERT_SFX), "alerts,", len(STINGER_SFX), "stingers")


if __name__ == "__main__":
    main()
