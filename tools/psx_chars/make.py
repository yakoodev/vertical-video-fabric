"""Конвейер персонажей «Архивов КРЕСТ»: сборка в Блендере → роспись → GLB в node/scene3d/assets/abaddon → кадры листа.

    python tools/psx_chars/make.py vanya,mark [--from build|paint|export|sheet] [--to export|sheet]

Блендер — по одному процессу за раз (память). Рабочие файлы — D:\\vvf-offload\\abaddon\\models\\work.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
BLENDER = os.environ.get("PSX_BLENDER", r"D:\vvf-offload\tools\blender\blender-4.5.15-windows-x64\blender.exe")
WORK = Path(r"D:\vvf-offload\abaddon\models\work")
ASSETS = REPO / "node" / "scene3d" / "assets" / "abaddon"
STAGES = ["build", "paint", "export", "sheet"]


def blender(*args) -> str:
    r = subprocess.run([BLENDER, "-b", "--factory-startup", "-P", str(HERE / "build_char.py"), "--", *args],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = r.stdout + r.stderr
    keep = [ln for ln in out.splitlines() if ln.startswith(("BUILD", "EXPORT", "FACE_TRIS")) or "Error" in ln or "Traceback" in ln or 'File "' in ln]
    print("\n".join(keep[-20:]))
    if r.returncode != 0 or "Traceback" in out:
        raise SystemExit(f"blender {args}: ошибка")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("chars")
    ap.add_argument("--from", dest="frm", default="build", choices=STAGES)
    ap.add_argument("--to", default="sheet", choices=STAGES)
    a = ap.parse_args()
    s0, s1 = STAGES.index(a.frm), STAGES.index(a.to)
    ASSETS.mkdir(parents=True, exist_ok=True)
    chars = a.chars.split(",")
    for ch in chars:
        if s0 <= 0 <= s1:
            blender("--char", ch, "--work", str(WORK), "build")
        if s0 <= 1 <= s1:
            subprocess.run([sys.executable, str(HERE / "paint.py"), ch, "--work", str(WORK)], check=True)
        if s0 <= 2 <= s1:
            blender("--char", ch, "--work", str(WORK), "export", "--out", str(ASSETS / f"{ch}.glb"))
    if s0 <= 3 <= s1:
        subprocess.run([sys.executable, str(HERE / "sheet.py"), "render", ",".join(chars)], check=True)
        subprocess.run([sys.executable, str(HERE / "sheet.py"), "compose", ",".join(chars)], check=True)


if __name__ == "__main__":
    main()
