"""Ноут-воркер: шлюз пускает только ручки воркера и подставляет токен, воркер работает через него (tools/)."""

from __future__ import annotations

import argparse
import http.client
import json
import os
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Annotated

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import render_gateway as GW  # noqa: E402
import render_worker as RW  # noqa: E402
from presenter import render as PR  # noqa: E402
from render_http import Http, HttpError  # noqa: E402

from app import render_queue as RQ  # noqa: E402
from test_render import _store  # noqa: E402

TOKEN = "test-token-not-a-secret"


@pytest.fixture()
def service(tmp_path, monkeypatch):
    """Настоящие ручки очереди с проверкой токена на своём порту и базе теста."""
    import uvicorn
    from fastapi import Depends, FastAPI, Header, HTTPException
    from fastapi.responses import PlainTextResponse

    store = _store(tmp_path, monkeypatch)
    app = FastAPI()
    app.state.seen = []

    def auth(authorization: str = Header("")) -> None:
        if authorization != f"Bearer {TOKEN}":
            raise HTTPException(401, "нет токена")

    app.include_router(RQ.build_render3d_router(Annotated[None, Depends(auth)], lambda: store))

    @app.get("/media/montage-assets/{asset_id}", dependencies=[Depends(auth)])
    def media(asset_id: int) -> PlainTextResponse:
        app.state.seen.append(asset_id)
        return PlainTextResponse("фото" * 1000)

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(.02)
    yield argparse.Namespace(store=store, url=f"http://127.0.0.1:{port}", seen=app.state.seen)
    server.should_exit = True
    thread.join(5)


@pytest.fixture()
def gate(service, tmp_path):
    token = tmp_path / "tok.txt"
    token.write_text(TOKEN + "\n", "utf-8")
    lines: list[str] = []
    g = GW.Gateway(0, service.url, token, log=lines.append).start()
    g.lines = lines
    yield g
    g.shutdown()


def raw(gate, method: str, path: str, headers: dict | None = None, body: bytes | None = None) -> tuple[int, str]:
    conn = http.client.HTTPConnection("127.0.0.1", gate.port, timeout=10)
    conn.request(method, path, body, {"X-VVF-Worker": "1", **(headers or {})})
    r = conn.getresponse()
    return r.status, r.read().decode("utf-8")


def test_gateway_listens_only_on_this_computer(gate):
    assert gate.server_address[0] == "127.0.0.1"
    with pytest.raises(ValueError):
        GW.Gateway(0, "http://example.com")


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/api/render3d/jobs"), ("GET", "/api/render3d/status"), ("GET", "/api/projects"), ("GET", "/"),
    ("POST", "/api/render3d/jobs/1/cancel"), ("POST", "/api/render3d/jobs/1/heartbeat"),
    ("POST", "/api/render3d/jobs/../../projects/heartbeat"), ("POST", "/api/render3d/claim?x=1"),
    ("GET", "/media/montage-assets/5"), ("GET", "/media/montage-assets/5/../../../api/projects")])
def test_gateway_refuses_everything_else(gate, method, path):
    status, text = raw(gate, method, path, body=b"{}" if method == "POST" else None)
    assert status == 404 and TOKEN not in text


@pytest.mark.parametrize("method", ["PUT", "DELETE", "PATCH", "OPTIONS"])
def test_gateway_knows_only_get_and_post(gate, method):
    assert raw(gate, method, "/api/render3d/claim")[0] == 501


def test_gateway_refuses_browser(gate):
    body = json.dumps({"worker": "x"}).encode()
    assert raw(gate, "POST", "/api/render3d/claim", {"X-VVF-Worker": "0"}, body)[0] == 403
    assert raw(gate, "POST", "/api/render3d/claim", {"Host": "evil.test:80"}, body)[0] == 403


def test_gateway_without_token_file_says_so(gate, tmp_path):
    (tmp_path / "tok.txt").unlink()
    with pytest.raises(HttpError, match="нет файла с токеном") as err:
        Http(f"http://127.0.0.1:{gate.port}").post_json("/api/render3d/claim", {"worker": "ноут"})
    assert err.value.status == 503


def test_dead_service_is_502(tmp_path):
    (tmp_path / "tok.txt").write_text(TOKEN)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        dead = s.getsockname()[1]
    g = GW.Gateway(0, f"http://127.0.0.1:{dead}", tmp_path / "tok.txt", log=lambda _l: None).start()
    assert raw(g, "POST", "/api/render3d/claim", body=b"{}")[0] == 502
    g.shutdown()


def test_job_goes_through_gateway_without_token_on_worker(service, gate, tmp_path, monkeypatch, capsys):
    job = RQ.enqueue(service.store, {"photo_assets": {"room": 7}, "cues": {}, "frames": 2}, key="presenter:abc", kind="presenter")

    def fake(payload, out, work, *, progress, should_stop, **_kw):
        api = RW.Api(f"http://127.0.0.1:{gate.port}", "")
        api.download("/media/montage-assets/7", Path(work) / "photo.png")  # файл своего задания — можно
        with pytest.raises(HttpError):
            api.download("/media/montage-assets/8", Path(work) / "other.png")
        progress(.5, "кадр 1/2")
        Path(out).write_bytes(b"\x1aE\xdf\xa3" + b"video" * 300_000)
        return {"frames": 2}

    monkeypatch.setattr(PR, "render", lambda p, o, w, **kw: (Path(w).mkdir(parents=True, exist_ok=True), fake(p, o, w, **kw))[1])
    monkeypatch.setattr(RW, "missing", lambda kind, args: "")
    monkeypatch.delenv("VVF_TOKEN", raising=False)
    work = tmp_path / "work"
    code = RW.main(["--server", f"http://127.0.0.1:{gate.port}", "--no-token", "--name", "ноут", "--work", str(work),
                    "--kinds", "presenter", "--once"])
    done = RQ.get(service.store, job["id"])
    assert code == 0 and done["status"] == "done" and done["worker"] == "ноут" and done["result"]["frames"] == 2
    result = RQ.result_file(done)
    assert result.suffix == ".webm" and result.stat().st_size == 1_500_004 and service.seen == [7]
    text = capsys.readouterr().out + "\n".join(gate.lines) + "".join(
        p.read_text("utf-8", "ignore") for p in work.rglob("*") if p.is_file())
    assert TOKEN not in text, "токен не попал ни в журналы, ни на диск воркера"


def test_series_job_still_renders_as_before(service, tmp_path, monkeypatch):
    from app import series3d_blender as SB

    job = RQ.enqueue(service.store, {"shots": [], "photo_assets": {"room": 7}}, key="s")

    def fake(payload, out, *, work, cache, progress, should_stop):
        assert Path(payload["photos"]["room"]).is_file() and not should_stop()
        Path(work).mkdir(parents=True, exist_ok=True)
        Path(out).write_bytes(b"mp4" * 1000)
        return {"frames": 5, "backend": "blender"}

    monkeypatch.setattr(SB, "render_local", fake)
    monkeypatch.setattr(RW, "missing", lambda kind, args: "")
    assert RW.main(["--server", service.url, "--token", TOKEN, "--work", str(tmp_path / "w"), "--once"]) == 0
    done = RQ.get(service.store, job["id"])
    assert done["status"] == "done" and done["result"]["frames"] == 5 and RQ.result_file(done).suffix == ".mp4"


def test_failed_render_returns_job_to_queue(service, gate, tmp_path, monkeypatch):
    job = RQ.enqueue(service.store, {}, key="p", kind="presenter")

    def broken(*_a, **_kw):
        raise PR.PresenterError("Blender упал")

    monkeypatch.setattr(PR, "render", broken)
    monkeypatch.setattr(RW, "missing", lambda kind, args: "")
    args = ["--server", f"http://127.0.0.1:{gate.port}", "--no-token", "--work", str(tmp_path / "w"), "--kinds", "presenter", "--once"]
    RW.main(args)
    got = RQ.get(service.store, job["id"])
    assert got["status"] == "queued" and "Blender упал" in got["note"]
    RW.main(args)
    RW.main(args)
    assert RQ.get(service.store, job["id"])["status"] == "failed", "после трёх попыток — ошибка владельцу"


def test_stop_file_returns_job(service, tmp_path, monkeypatch):
    job = RQ.enqueue(service.store, {}, key="p", kind="presenter")
    stop = tmp_path / "STOP"

    def slow(*_a, should_stop, **_kw):
        stop.touch()
        assert should_stop()
        raise PR.Stopped("стоп")

    monkeypatch.setattr(PR, "render", slow)
    monkeypatch.setattr(RW, "missing", lambda kind, args: "")
    assert RW.main(["--server", service.url, "--token", TOKEN, "--work", str(tmp_path / "w"), "--kinds", "presenter",
                    "--stop-file", str(stop)]) == 0
    got = RQ.get(service.store, job["id"])
    assert got["status"] == "queued" and "остановили" in got["note"]


def test_second_worker_in_same_folder_quits(service, tmp_path, monkeypatch):
    monkeypatch.setattr(RW, "missing", lambda kind, args: "")
    lock = RW.only_one(tmp_path / "worker.lock")
    assert RW.main(["--server", service.url, "--work", str(tmp_path), "--kinds", "presenter", "--once"]) == RW.ALREADY
    lock.close()


# --------------------------------------------------------------------------- рендер ведущей: без Blender


def test_missing_model_is_explained(tmp_path):
    with pytest.raises(PR.PresenterError, match="hero_v.blend.*presenter-pack"):
        PR.find_pack(tmp_path)


def test_worker_with_missing_model_does_not_start(tmp_path, capsys):
    assert RW.main(["--kinds", "presenter", "--presenter-pack", str(tmp_path / "no"), "--work", str(tmp_path / "w")]) == 2
    assert "нет модели ведущей" in capsys.readouterr().err


def test_frames_are_shared_between_processes():
    assert PR.spans(300, 2, 2) == [(0, 150), (150, 300)]
    assert PR.spans(301, 2, 2) == [(0, 152), (152, 301)] and PR.spans(20, 2, 4) == [(0, 20)]
    for total in (81, 640, 3959):
        got = PR.spans(total, 2, 3)
        frames = [f for a, b in got for f in range(a, b, 2)]
        assert frames == list(range(0, total, 2)), "все кадры, без повторов"


def test_ready_frames_become_transparent_video(tmp_path):
    from PIL import Image

    from app.anim_frames import alpha_decoder_of
    from app.montage_assets import probe_asset

    files = []
    for i in range(15):
        img = Image.new("RGBA", (130, 100), (0, 0, 0, 0))
        img.paste((255, 40, 120, 255), (10 + i * 4, 20, 50 + i * 4, 80))
        img.save(tmp_path / f"{i * 2:05d}.png")
        files.append(tmp_path / f"{i * 2:05d}.png")
    PR.encode(files, tmp_path / "o.webm", fps=30, step=2)
    assert alpha_decoder_of(tmp_path / "o.webm") == "libvpx-vp9"
    assert abs(probe_asset(tmp_path / "o.webm")["duration_sec"] - 1.0) < .05


def test_laptop_command_has_no_token():
    import laptop_render as LR

    text = LR.worker_cmd()
    assert "--no-token" in text and "--backends blender" in text and "token-file" not in text and "8088" not in text.replace("18088", "")


@pytest.mark.skipif(sys.platform != "win32", reason="команда для cmd")
def test_unpack_overwrites_existing_folder(tmp_path):
    """Повторный sync обновляет код: «if … mkdir & tar» без скобок у готовой папки tar не запускал."""
    import io
    import subprocess
    import tarfile

    import laptop_render as LR

    for text in (b"one", b"two"):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            item = tarfile.TarInfo("a.txt")
            item.size = len(text)
            tar.addfile(item, io.BytesIO(text))
        subprocess.run(f'cmd /s /c "{LR.unpack_cmd(str(tmp_path / "code"))}"', input=buf.getvalue(), check=True,
                       env={**os.environ, "PATH": r"C:\Windows\System32"})
        assert (tmp_path / "code" / "a.txt").read_bytes() == text
