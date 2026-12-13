"""Разделение образа: база (docker/base/Dockerfile) + код сверху (Dockerfile). Проверки статические — без docker."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "docker" / "base" / "Dockerfile"
TOP = ROOT / "Dockerfile"


def _tag():
    """docker/base/tag.py по пути: имя docker занято пакетом docker SDK, если он стоит."""
    spec = importlib.util.spec_from_file_location("vvf_base_tag", ROOT / "docker" / "base" / "tag.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _instructions(path: Path) -> list[str]:
    text = re.sub(r"\\\r?\n", " ", path.read_text(encoding="utf-8"))
    return [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]


def _copies(path: Path, *, stage_from: str | None = None) -> list[tuple[list[str], str, str | None]]:
    """(источники, назначение, --from) для COPY/ADD финальной стадии (после последнего FROM)."""
    lines = _instructions(path)
    last_from = max(i for i, ln in enumerate(lines) if ln.upper().startswith("FROM "))
    out = []
    for ln in lines[last_from:]:
        parts = ln.split()
        if parts[0].upper() not in ("COPY", "ADD"):
            continue
        frm = next((p.split("=", 1)[1] for p in parts[1:] if p.startswith("--from=")), None)
        args = [p for p in parts[1:] if not p.startswith("--")]
        out.append((args[:-1], args[-1], frm))
    return out


def test_base_copy_sources_are_in_its_dockerignore():
    copy_sources = _tag().copy_sources

    allowed = {ln[1:].strip() for ln in (BASE.parent / "Dockerfile.dockerignore").read_text("utf-8").splitlines()
               if ln.startswith("!")}
    for src in copy_sources(BASE):
        assert src.rstrip("*") in allowed, f"{src}: нет в docker/base/Dockerfile.dockerignore"


def test_top_starts_from_base_and_does_not_touch_base_inputs():
    lines = _instructions(TOP)
    froms = [ln for ln in lines if ln.upper().startswith("FROM ")]
    assert froms[-1] == "FROM ${BASE_IMAGE}"
    assert any(ln.startswith("ARG BASE_IMAGE=") for ln in lines[: lines.index(froms[0])])
    text = "\n".join(lines)
    for heavy in ("pip install", "apt-get", "fetch_packs", "fetch_music", "fetch_sfx", "requirements.txt",
                  "package.json /app", "vendor/", "TiktokAutoUploader", "chown -R"):
        assert heavy not in text, f"{heavy!r} — место в базе, не в верхнем слое"


def test_base_pip_has_no_cache_and_torch_is_own_layer():
    runs = [ln for ln in _instructions(BASE) if ln.startswith("RUN ")]
    pip_runs = [ln for ln in runs if "pip install" in ln]
    assert pip_runs and all("--no-cache-dir" in ln for ln in pip_runs)
    torch = [ln for ln in pip_runs if " torch " in ln]
    assert len(torch) == 1 and "demucs==" not in torch[0] and "requirements" not in torch[0]
    assert "ARG MAKEFLAGS=-j2" in _instructions(BASE)
    # одна стадия — тяжёлые RUN не идут параллельно
    assert sum(ln.upper().startswith("FROM ") for ln in _instructions(BASE)) == 1


# Всё, что клал в образ прежний единый Dockerfile (до разделения), — должно лечь в базу или в верх.
OLD_RUNTIME_DESTS = {
    "/app/tools/fetch_packs.py", "/app/tools/fetch_music.py", "/app/tools/fetch_sfx.py", "/app/requirements.txt",
    "/opt/models/yunet.onnx", "/opt/models/yolox_nano.onnx", "/app/vendor/fonts", "/app/",
    "/app/app", "/app/tools/", "/app/tools/vtubika_plans", "/app/tools/meme3d_pilot.py", "/app/tools/music_video",
    "/app/tools/amv", "/app/assets", "/app/docs/playbooks", "/app/docs/3d/img", "/app/node", "/app/tests",
    "/app/pytest.ini", "/app/frontend/dist", "/app/node/motion-render.mjs", "/app/node/scene3d/dist/scene3d.js",
    "/app/node/vrm/dist/vrm.js",
}


def test_every_old_destination_lands_in_base_or_top():
    dests = {d for _, d, _ in _copies(BASE)} | {d for _, d, _ in _copies(TOP)}
    assert OLD_RUNTIME_DESTS <= dests, sorted(OLD_RUNTIME_DESTS - dests)
    base_text = "\n".join(_instructions(BASE))
    # каталоги, которые прежний образ собирал RUN-ами
    for marker in ("python3 -m venv /opt/venv", "python3 -m venv /opt/demucs", "/opt/TiktokAutoUploader",
                   "/opt/bgutil-pot/server", "npm install --omit=dev", "mkdir -p /app/vendor/packs /data",
                   "fetch_packs.py /app/vendor/packs --skip \"${PACKS_SKIP}\""):
        assert marker in base_text, marker


def test_tag_hash_tracks_packs_and_ignores_line_endings(tmp_path, monkeypatch):
    tag = _tag()

    a = tag.inputs_hash("")
    assert a == tag.inputs_hash("") and len(a) == 12
    assert tag.inputs_hash("imgflip") != a
    assert tag.inputs_hash("kenney-ui, imgflip") == tag.inputs_hash("imgflip,kenney-ui")

    df = tmp_path / "docker" / "base" / "Dockerfile"
    df.parent.mkdir(parents=True)
    (tmp_path / "requirements.txt").write_bytes(b"a==1\r\nb==2\r\n")
    df.write_text("FROM x\nCOPY requirements.txt /app/requirements.txt\n", encoding="utf-8")
    monkeypatch.setattr(tag, "ROOT", tmp_path)
    crlf = tag.inputs_hash("", df)
    (tmp_path / "requirements.txt").write_bytes(b"a==1\nb==2\n")
    assert tag.inputs_hash("", df) == crlf
    (tmp_path / "requirements.txt").write_bytes(b"a==1\nb==3\n")
    assert tag.inputs_hash("", df) != crlf


@pytest.mark.parametrize("arg", ["--hash", ""])
def test_tag_cli(capsys, arg):
    tag = _tag()

    assert tag.main([arg] if arg else []) == 0
    out = capsys.readouterr().out.strip()
    assert re.fullmatch(r"[0-9a-f]{12}" if arg else r"vertical-video-fabric-base:\d{8}-[0-9a-f]{12}", out)
