"""Тег базового образа по хэшу его входов (docs/deploy.md, «Базовый образ»).

Входы — всё, что docker/base/Dockerfile берёт из репозитория (его COPY-строки: requirements.txt, package*.json,
скрипты паков, модели, шрифты), сам Dockerfile и значение PACKS_SKIP (набор паков). Код app/, node/, frontend/
во входы не входит — его правка базу не устаревает.

    python docker/base/tag.py                         # хэш и тег: vertical-video-fabric-base:<ГГГГММДД>-<хэш>
    python docker/base/tag.py --packs-skip imgflip    # то же для сборки с --build-arg PACKS_SKIP=imgflip
    python docker/base/tag.py --hash                  # только хэш (для --build-arg BASE_INPUTS=…)
    python docker/base/tag.py --check vertical-video-fabric-base:latest
                                                      # совпадает ли метка vvf.base.inputs образа с текущими входами

Только стандартная библиотека. Переводы строк в текстовых файлах сводятся к \\n — хэш одинаков при autocrlf.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "docker" / "base" / "Dockerfile"
IMAGE = "vertical-video-fabric-base"
TEXT_SUFFIXES = {"", ".py", ".txt", ".json", ".md", ".toml", ".cfg"}


def copy_sources(dockerfile: Path = DOCKERFILE) -> list[str]:
    """Источники COPY из контекста (без COPY --from), в порядке появления."""
    text = re.sub(r"\\\r?\n", " ", dockerfile.read_text(encoding="utf-8"))
    out: list[str] = []
    for line in text.splitlines():
        parts = line.split()
        if not parts or parts[0].upper() != "COPY":
            continue
        args = [p for p in parts[1:] if not p.startswith("--")]
        if any(p.startswith("--from") for p in parts[1:]):
            continue
        out += [a for a in args[:-1] if a not in out]
    return out


def input_files(dockerfile: Path = DOCKERFILE) -> list[Path]:
    files: set[Path] = {dockerfile}
    for src in copy_sources(dockerfile):
        for path in ROOT.glob(src):
            if path.is_dir():
                files.update(p for p in path.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
            elif path.is_file():
                files.add(path)
    return sorted(files, key=lambda p: p.relative_to(ROOT).as_posix())


def inputs_hash(packs_skip: str = "", dockerfile: Path = DOCKERFILE) -> str:
    h = hashlib.sha256()
    skip = ",".join(sorted(s.strip() for s in packs_skip.split(",") if s.strip()))
    h.update(f"PACKS_SKIP={skip}\n".encode())
    for path in input_files(dockerfile):
        data = path.read_bytes()
        if path.suffix.lower() in TEXT_SUFFIXES:
            data = data.replace(b"\r\n", b"\n")
        h.update(path.relative_to(ROOT).as_posix().encode() + b"\0")
        h.update(hashlib.sha256(data).digest())
    return h.hexdigest()[:12]


def image_label(image: str) -> str | None:
    """Метка vvf.base.inputs образа (docker image inspect — только чтение); None — образа нет."""
    try:
        res = subprocess.run(["docker", "image", "inspect", image, "--format", "{{json .Config.Labels}}"],
                             capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if res.returncode != 0:
        return None
    labels = json.loads(res.stdout.strip() or "null") or {}
    return labels.get("vvf.base.inputs")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--packs-skip", default="", help="то же значение, что в --build-arg PACKS_SKIP")
    ap.add_argument("--hash", action="store_true", help="напечатать только хэш")
    ap.add_argument("--check", metavar="IMAGE", help="сверить метку образа с текущими входами")
    args = ap.parse_args(argv)
    digest = inputs_hash(args.packs_skip)
    if args.check:
        have = image_label(args.check)
        if have == digest:
            print(f"{args.check}: актуальна ({digest})")
            return 0
        print(f"{args.check}: УСТАРЕЛА или нет образа (метка {have!r}, входы {digest}) — пересобрать базу",
              file=sys.stderr)
        return 1
    if args.hash:
        print(digest)
    else:
        print(f"{IMAGE}:{_dt.date.today():%Y%m%d}-{digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
