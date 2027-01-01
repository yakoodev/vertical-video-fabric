#!/usr/bin/env python3
"""Stem Fission (Meta, MIT) вместо demucs: принимает ту же команду и кладёт файлы туда же.

Запуск — python окружения Stem Fission (на ПК владельца D:/vvf-offload/tools/stem_fission/env), отсюда и подстановка
в MV_DEMUCS / --demucs / DEMUCS_CMD:

  D:/vvf-offload/tools/stem_fission/env/Scripts/python.exe|<репозиторий>/tools/stem_fission_cli.py

Понимает ``-n МОДЕЛЬ --two-stems vocals -j N -o ПАПКА файл.wav…`` и пишет ``ПАПКА/<МОДЕЛЬ>/<имя>/vocals.wav`` и
``no_vocals.wav`` (16 бит, частота исходника). Имя модели — только имя папки: код ищет ``htdemucs``.
Веса: STEM_FISSION_WEIGHTS (по умолчанию папка weights рядом с окружением). Качество: STEM_FISSION_QUALITY —
medium (по умолчанию, 99 с песни ≈ 30 с на RTX 4070 Ti) | high | highest. Нужно ~8 ГБ свободной видеопамяти: если
её меньше (идёт игра или рендер), выходим с кодом 3 и ничего не запускаем; STEM_FISSION_MIN_FREE_GB меняет порог.
"""
from __future__ import annotations

import argparse
import os
import sys
import wave
from pathlib import Path

NO_VRAM = 3


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-n", "--name", default="htdemucs", help="имя папки с результатом")
    ap.add_argument("--two-stems", default="vocals", choices=["vocals"])
    ap.add_argument("-j", "--jobs", default="1", help="принимается для совместимости, не используется")
    ap.add_argument("-o", "--out", type=Path, default=Path("separated"))
    ap.add_argument("files", nargs="+", type=Path)
    return ap.parse_args(argv)


def targets(args: argparse.Namespace, source: Path) -> tuple[Path, Path]:
    folder = args.out / args.name / source.stem
    return folder / "vocals.wav", folder / "no_vocals.wav"


def save_pcm16(path: Path, samples, sample_rate: int) -> None:
    """samples — тензор [каналы, отсчёты] в диапазоне ±1."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (samples.clamp(-1, 1) * 32767).round().short().t().contiguous().cpu().numpy().astype("<i2")
    tmp = path.with_suffix(".tmp")
    with wave.open(str(tmp), "wb") as out:
        out.setnchannels(data.shape[1])
        out.setsampwidth(2)
        out.setframerate(sample_rate)
        out.writeframes(data.tobytes())
    os.replace(tmp, path)


def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    import torch
    from stem_fission import StemSeparator, load_audio

    need = float(os.getenv("STEM_FISSION_MIN_FREE_GB", "8"))
    if torch.cuda.is_available():
        free = torch.cuda.mem_get_info()[0] / 2**30
        if free < need:
            print(f"Stem Fission: свободно {free:.1f} ГБ видеопамяти, нужно {need:g}. Закрой игру/рендер или возьми demucs.",
                  file=sys.stderr)
            return NO_VRAM
    weights = os.getenv("STEM_FISSION_WEIGHTS") or str(Path(sys.prefix).parent / "weights")
    separator = StemSeparator.from_pretrained(
        "v1-Large", stems=["vocals"], quality=os.getenv("STEM_FISSION_QUALITY", "medium"), weights_dir=weights)
    for source in args.files:
        mix, rate = load_audio(source)
        vocals = separator.separate(mix, rate)["vocals"].cpu()
        if mix.shape[0] == 1:
            mix = mix.expand(2, -1)
        length = min(mix.shape[1], vocals.shape[1])
        voice, rest = targets(args, source)
        save_pcm16(voice, vocals[:, :length], rate)
        save_pcm16(rest, mix[:, :length] - vocals[:, :length], rate)
        print(voice)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
