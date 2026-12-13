"""Модуль VST по HTTP (app/vst_client.py + app/audio_plugins.py при VST_URL, docker/vst/server.py).

Поддельный модуль — http.server в потоке: что сервис шлёт и как понимает ответы, ошибки и «модуль недоступен».
Сквозной тест с настоящим server.py (uvicorn в потоке) идёт, если pedalboard стоит локально.
"""

from __future__ import annotations

import importlib.util
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import pytest

from app import audio_plugins as P
from app import vst_client as C

ROOT = Path(__file__).resolve().parents[1]


class _Fake:
    """Поддельный модуль: запоминает запросы, отвечает по таблице ``routes[(метод, путь)] = (код, тело)``."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.routes: dict[tuple[str, str], tuple[int, object]] = {}
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a):  # тихо
                pass

            def _answer(self, method: str) -> None:
                url = urlparse(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                path = unquote(url.path)
                fake.calls.append({"method": method, "path": path, "query": parse_qs(url.query), "body": body})
                code, data = fake.routes.get((method, path), (404, {"detail": "нет такой ручки"}))
                raw = data.encode() if isinstance(data, str) else json.dumps(data, ensure_ascii=False).encode()
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except OSError:  # клиент уже ушёл по таймауту
                    pass

            def do_GET(self):  # noqa: N802
                self._answer("GET")

            def do_POST(self):  # noqa: N802
                self._answer("POST")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake(monkeypatch):
    srv = _Fake()
    monkeypatch.setenv("VST_URL", srv.url + "/")
    yield srv
    srv.close()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def down(monkeypatch):
    """VST_URL на порт, где никто не слушает."""
    monkeypatch.setenv("VST_URL", f"http://127.0.0.1:{_free_port()}")


# --------------------------------------------------------------------------- запросы и ответы


def test_list_and_describe_go_to_module(fake):
    listing = {"available": True, "dirs": ["/opt/vst3"], "user_dir": "/data/plugins/vst3", "problems": [],
               "plugins": [{"id": "vst3:Surge XT", "kind": "instrument"}]}
    fake.routes[("GET", "/plugins")] = (200, listing)
    fake.routes[("GET", "/plugins/vst3:lsp-plugins/Compressor Stereo")] = (200, {"id": "x", "params": [{"name": "r"}]})
    assert P.list_plugins(include_all=True) == listing
    assert fake.calls[-1]["query"] == {"all": ["true"], "refresh": ["false"]}
    assert P.describe("vst3:lsp-plugins/Compressor Stereo")["params"] == [{"name": "r"}]
    n = len(fake.calls)
    assert P.describe("builtin:Reverb")["params"]  # встроенные описываются без модуля
    assert len(fake.calls) == n


def test_render_jobs_map_to_module_routes(fake):
    fake.routes[("POST", "/render_chain")] = (200, {"ok": True, "duration": 1.0, "plugins": ["builtin:Gain"],
                                                    "warnings": [], "peak_db": -3.0, "seconds": 0.1})
    fake.routes[("POST", "/render_notes")] = (200, {"ok": True, "duration": 2.0, "plugins": ["vst3:Dexed"],
                                                    "warnings": [], "notes": 1, "beats": 4, "tempo": 92,
                                                    "seconds": 1.0, "preset": "dexed-fm", "peak_db": -3})
    out = P.run_job({"op": "effect", "in": "/data/tmp/a/in.wav", "chain": "робот", "tail": 1.5,
                     "out": "/data/tmp/a/out.wav"}, timeout=60)
    assert out["plugins"] == ["builtin:Gain"]
    body = fake.calls[-1]["body"]
    assert body == {"in_path": "/data/tmp/a/in.wav", "chain": "робот", "tail": 1.5, "out_path": "/data/tmp/a/out.wav",
                    "timeout": 60}
    notes = [{"pitch": 60, "start": 0, "dur": 1}]
    out = P.run_job({"op": "notes", "preset": "dexed-fm", "plugin": None, "params": {"program": "E.PIANO 1"},
                     "notes": notes, "tempo": 92, "length": 4, "tail": None, "out": "/data/tmp/b.wav"})
    assert out["tempo"] == 92
    body = fake.calls[-1]["body"]
    assert body["preset"] == "dexed-fm" and body["params"] == {"program": "E.PIANO 1"} and body["notes"] == notes
    assert body["out_path"] == "/data/tmp/b.wav" and body["timeout"] == P.JOB_TIMEOUT_SEC


def test_module_errors_are_plugin_errors_not_module_down(fake, monkeypatch):
    monkeypatch.setattr(P, "available", lambda: True)
    monkeypatch.setattr(P, "run_job_local", lambda *a, **k: pytest.fail("ошибка запроса — не повод считать локально"))
    fake.routes[("POST", "/render_chain")] = (400, {"detail": "шаг 1: пресета «x» нет"})
    with pytest.raises(P.PluginError, match="пресета «x» нет") as err:
        P.run_job({"op": "effect", "in": "/data/a.wav", "chain": "x", "out": "/data/b.wav"})
    assert not isinstance(err.value, C.ModuleDown)
    fake.routes[("POST", "/render_chain")] = (500, {"detail": "RuntimeError: boom"})
    with pytest.raises(P.PluginError, match="сбой — RuntimeError: boom"):
        P.run_job({"op": "effect", "in": "/data/a.wav", "chain": "робот", "out": "/data/b.wav"})
    fake.routes[("POST", "/render_chain")] = (200, {"ok": False, "error": "плагин упал (код -11)"})
    with pytest.raises(P.PluginError, match="плагин упал"):
        P.run_job({"op": "effect", "in": "/data/a.wav", "chain": "робот", "out": "/data/b.wav"})


def test_gateway_errors_mean_module_down(fake, monkeypatch):
    monkeypatch.setattr(P, "available", lambda: False)
    fake.routes[("POST", "/render_notes")] = (503, "")
    with pytest.raises(C.ModuleDown, match="модуль VST недоступен"):
        P.run_job({"op": "notes", "preset": "drums", "notes": [{"pitch": 36, "start": 0}], "out": "/data/x.wav"})


def test_read_timeout_is_clear(fake, monkeypatch):
    slow = threading.Event()

    def slow_route():  # ответ дольше таймаута клиента
        slow.wait(3)
        return 200, {"ok": True}

    class Lazy(dict):
        def get(self, key, default=None):
            return slow_route() if key == ("GET", "/plugins/vst3:Dexed") else super().get(key, default)

    fake.routes = Lazy()
    monkeypatch.setattr(C, "DESCRIBE_TIMEOUT_SEC", 0.5)
    started = time.time()
    with pytest.raises(P.PluginError, match="не ответил за"):
        P.describe("vst3:Dexed")
    assert time.time() - started < 3
    slow.set()


# --------------------------------------------------------------------------- модуль не отвечает


def test_module_down_without_local_pedalboard_is_russian_error(down, monkeypatch):
    monkeypatch.setattr(P, "available", lambda: False)
    with pytest.raises(C.ModuleDown, match="модуль VST недоступен"):
        P.run_job({"op": "effect", "in": "/data/a.wav", "chain": "робот", "out": "/data/b.wav"})
    with pytest.raises(P.PluginError, match="модуль VST недоступен"):
        P.describe("vst3:Surge XT")
    listing = P.list_plugins()  # список не падает: встроенные + причина
    assert listing["available"] is False and "модуль VST недоступен" in listing["problems"][0]
    assert any(p["id"] == "builtin:PitchShift" for p in listing["plugins"])
    assert P.describe("builtin:PitchShift")["params"]


def test_module_down_falls_back_to_local_pedalboard(down, monkeypatch):
    monkeypatch.setattr(P, "available", lambda: True)
    seen = []
    monkeypatch.setattr(P, "run_job_local", lambda job, timeout: seen.append(job["op"]) or {"ok": True, "local": True})
    assert P.run_job({"op": "effect", "in": "/data/a.wav", "chain": "робот", "out": "/data/b.wav"})["local"]
    assert seen == ["effect"]


def test_http_api_lists_when_module_down(down, monkeypatch):
    from typing import Annotated

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient

    from app import audio_plugins_api as API

    monkeypatch.setattr(P, "available", lambda: False)
    app = FastAPI()
    app.include_router(API.build_audio_plugins_router(Annotated[None, Depends(lambda: None)], lambda: None))
    client = TestClient(app)
    data = client.get("/api/audio-plugins").json()
    assert data["available"] is False and data["presets"]["voice"] and "модуль VST" in data["problems"][0]
    bad = client.get("/api/audio-plugins/describe", params={"plugin": "vst3:Surge XT"})
    assert bad.status_code == 400 and "модуль VST недоступен" in bad.json()["detail"]


# --------------------------------------------------------------------------- настоящий server.py


def _load_server(monkeypatch, data_dir: Path):
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    spec = importlib.util.spec_from_file_location("vst_module_server", ROOT / "docker" / "vst" / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_server_guards_paths(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    server = _load_server(monkeypatch, tmp_path)
    client = TestClient(server.app)
    assert client.get("/health").json()["ok"] is True
    outside = client.post("/render_chain", json={"in_path": str(ROOT / "README.md"), "chain": "робот",
                                                 "out_path": str(tmp_path / "o.wav")})
    assert outside.status_code == 400 and "вне" in outside.json()["detail"]
    missing = client.post("/render_chain", json={"in_path": str(tmp_path / "nope.wav"), "chain": "робот",
                                                 "out_path": str(tmp_path / "o.wav")})
    assert missing.status_code == 400 and "нет" in missing.json()["detail"]
    assert client.get("/plugins/builtin:Reverb").json()["params"]
    assert client.get("/plugins/rm -rf").status_code == 400


@pytest.mark.skipif(not P.available(), reason="pedalboard не установлен")
def test_end_to_end_through_real_server(tmp_path, monkeypatch):
    import uvicorn

    server = _load_server(monkeypatch, tmp_path)
    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if srv.started:
                break
            time.sleep(0.05)
        monkeypatch.setenv("VST_URL", f"http://127.0.0.1:{port}")
        assert C.health()["ok"]
        out = tmp_path / "drums.wav"
        report = P.run_job({"op": "notes", "preset": "drums", "notes": [{"pitch": 36, "start": b} for b in range(4)],
                            "tempo": 120, "length": 4, "out": str(out)}, timeout=120)
        assert out.is_file() and report["plugins"] == ["builtin:Drums"] and report["peak_db"] == pytest.approx(-3, abs=0.2)
        fx = P.run_job({"op": "effect", "in": str(out), "chain": "питч −3", "out": str(tmp_path / "fx.wav")}, timeout=120)
        assert fx["plugins"] == ["builtin:PitchShift"] and (tmp_path / "fx.wav").is_file()
        assert any(p["id"] == "builtin:Drums" for p in P.list_plugins()["plugins"])
    finally:
        srv.should_exit = True
        thread.join(10)
