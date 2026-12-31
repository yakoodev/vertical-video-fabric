"""Шлюз рендера: ноут-воркер ходит через него, и токен сервиса на ноуте не лежит.

Слушает только 127.0.0.1 этого компьютера (ноут попадает сюда ssh-туннелем, tools/laptop_render.py) и пускает в сервис
ровно то, что нужно воркеру:

* ``POST /api/render3d/claim``;
* ``POST /api/render3d/jobs/{id}/heartbeat | complete | fail`` — только для заданий, взятых через этот шлюз;
* ``GET`` файла, который назван в самом задании (фото переписки серии, архив «клипа на песню»).

Остальное — 404, без обращения к сервису: ни проектов, ни клипов, ни публикаций ноут не увидит. Bearer подставляется из
файла (``--token-file``, по умолчанию ``%TEMP%\\vvtok.txt``) на каждый запрос; в журнал и ответы он не попадает. Запрос
без заголовка ``X-VVF-Worker`` или с чужим Host — отказ: страница в браузере до сервиса так не доберётся.

    python tools/render_gateway.py [--port 18080] [--service http://localhost:8088] [--token-file ПУТЬ]
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

DEFAULT_TOKEN_FILE = Path(os.environ.get("TEMP", "/tmp")) / "vvtok.txt"
CHUNK = 1 << 20
MAX_JSON = 256 * 1024
MAX_UPLOAD = 8 * 1024 ** 3
_JOB = re.compile(r"/api/render3d/jobs/(\d{1,12})/(heartbeat|complete|fail)")
_FILES = (re.compile(r"/api/music-video/\d{1,12}/bundle"), re.compile(r"/media/montage-assets/\d{1,12}"))
CLAIM_FIELDS = ("worker", "info", "kinds", "backends")


class Refused(Exception):
    def __init__(self, status: int, text: str) -> None:
        super().__init__(text)
        self.status = status


def files_of(payload: dict) -> set[str]:
    """Адреса файлов, которые воркер скачает для этого задания."""
    out = {f"/media/montage-assets/{int(v)}" for v in (payload.get("photo_assets") or {}).values()}
    bundle = str(payload.get("bundle") or "")
    return out | ({bundle} if _FILES[0].fullmatch(bundle) else set())


class Gateway(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int = 0, service: str = "http://localhost:8088", token_file: Path | str | None = None,
                 log: Any = None) -> None:
        self.service = urllib.parse.urlsplit(service)
        if self.service.hostname not in ("localhost", "127.0.0.1", "::1") or self.service.scheme != "http":
            raise ValueError("сервис — только на этом компьютере: http://localhost:<порт>")
        self.token_file = Path(token_file or DEFAULT_TOKEN_FILE)
        self.log = log or (lambda line: print(line, flush=True))
        self.jobs: dict[int, set[str]] = {}
        self.last_seen = 0.0  # когда воркер обращался последний раз
        self.lock = threading.Lock()
        super().__init__(("127.0.0.1", port), Handler)

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    def token(self) -> str:
        try:
            token = self.token_file.read_text("utf-8").strip()
        except OSError:
            token = ""
        if not token or not re.fullmatch(r"[\x21-\x7e]+", token):
            raise Refused(503, f"на главном компьютере нет файла с токеном сервиса ({self.token_file.name}) — ноуту "
                               "нечем представиться")
        return token

    def gave(self, job: dict) -> None:
        with self.lock:
            self.jobs[int(job["id"])] = files_of(job.get("payload") or {})
            for old in sorted(self.jobs)[:-50]:
                self.jobs.pop(old, None)

    def knows(self, job_id: int) -> bool:
        with self.lock:
            return job_id in self.jobs

    def may_download(self, path: str) -> bool:
        with self.lock:
            return any(path in files for files in self.jobs.values())

    def start(self) -> "Gateway":
        threading.Thread(target=self.serve_forever, name="render-gateway", daemon=True).start()
        return self

    def handle_error(self, request: Any, client_address: Any) -> None:
        exc = sys.exc_info()[1]
        self.log(f"шлюз: {type(exc).__name__}")  # оборванный туннель — обычное дело, без стека в журнал


class Handler(BaseHTTPRequestHandler):
    server: Gateway
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "vvf-render-gateway", ""
    timeout = 300

    def log_message(self, *_a: Any) -> None:  # своя строка — без заголовков
        pass

    def do_GET(self) -> None:  # noqa: N802
        self._serve(self._get)

    def do_POST(self) -> None:  # noqa: N802
        self._serve(self._post)

    def _serve(self, fn: Any) -> None:
        # Любой отказ закрывает соединение: непрочитанное тело не должно стать следующим запросом.
        self.close_connection = True
        try:
            host = (self.headers.get("Host") or "").rpartition(":")[0] or self.headers.get("Host") or ""
            if host not in ("127.0.0.1", "localhost") or self.headers.get("X-VVF-Worker") != "1":
                raise Refused(403, "только для воркера рендера")
            self.server.last_seen = time.time()
            status = fn()
        except Refused as exc:
            status = exc.status
            self._json(status, {"detail": str(exc)})
        except (OSError, http.client.HTTPException) as exc:
            status = 502
            self._json(status, {"detail": f"сервис на главном компьютере не отвечает ({type(exc).__name__})"})
        if not self.path.endswith(("/heartbeat", "/claim")) or status >= 400:
            self.server.log(f"шлюз: {self.command} {self.path[:120]!r} → {status}")

    # ------------------------------------------------------------------ что пускаем

    def _get(self) -> int:
        path = self.path
        if not any(rx.fullmatch(path) for rx in _FILES) or not self.server.may_download(path):
            raise Refused(404, "этого шлюз не отдаёт")
        conn, r = self._ask("GET", path)
        try:
            return self._stream(r)
        finally:
            conn.close()

    def _post(self) -> int:
        if self.path == "/api/render3d/claim":
            return self._claim()
        m = _JOB.fullmatch(self.path)
        if not m or not self.server.knows(int(m.group(1))):
            raise Refused(404, "этого шлюз не пускает (или задание взято не через него)")
        upload = m.group(2) == "complete"
        size = self._length(MAX_UPLOAD if upload else MAX_JSON)
        conn, r = self._ask("POST", self.path, self.headers.get("Content-Type") or "application/json", size)
        try:
            return self._stream(r)
        finally:
            conn.close()

    def _claim(self) -> int:
        try:
            asked = json.loads(self.rfile.read(self._length(MAX_JSON)) or b"{}")
            body = json.dumps({k: asked[k] for k in CLAIM_FIELDS if k in asked}, ensure_ascii=False).encode("utf-8")
        except (ValueError, TypeError) as exc:
            raise Refused(400, "claim: нужен JSON") from exc
        conn, r = self._ask("POST", self.path, "application/json", len(body), body)
        try:
            data = r.read()
        finally:
            conn.close()
        if r.status == 200:
            job = (json.loads(data) or {}).get("job")
            if job:
                self.server.gave(job)
                self.server.log(f"шлюз: ноут взял задание {job['id']} ({job.get('kind')})")
        self._send(r.status, "application/json", data)
        return r.status

    # ------------------------------------------------------------------ пересылка

    def _length(self, limit: int) -> int:
        try:
            size = int(self.headers["Content-Length"])
        except (KeyError, TypeError, ValueError) as exc:
            raise Refused(411, "нужен Content-Length") from exc
        if not 0 <= size <= limit:
            raise Refused(413, "слишком большой запрос")
        return size

    def _ask(self, method: str, path: str, mime: str = "", size: int = 0,
             body: bytes | None = None) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
        """Запрос в сервис с токеном; тело — готовое или потоком из запроса ноута."""
        token = self.server.token()
        url = self.server.service
        conn = http.client.HTTPConnection(url.hostname, url.port or 80, timeout=600)
        try:
            conn.putrequest(method, path)
            conn.putheader("Authorization", f"Bearer {token}")
            if method == "POST":
                conn.putheader("Content-Type", mime)
                conn.putheader("Content-Length", str(size))
            conn.endheaders()
            if body is not None:
                conn.send(body)
            else:
                while size > 0:
                    chunk = self.rfile.read(min(CHUNK, size))
                    if not chunk:
                        raise ConnectionError("ноут оборвал загрузку")
                    conn.send(chunk)
                    size -= len(chunk)
            r = conn.getresponse()
            if 300 <= r.status < 400:
                raise Refused(502, "сервис ответил переадресацией")
            return conn, r
        except BaseException:
            conn.close()
            raise

    def _stream(self, r: http.client.HTTPResponse) -> int:
        size = r.headers.get("Content-Length")
        mime = r.headers.get("Content-Type") or "application/octet-stream"
        if size is None:
            self._send(r.status, mime, r.read())
            return r.status
        self._head(r.status, mime, int(size))
        while chunk := r.read(CHUNK):
            self.wfile.write(chunk)
        return r.status

    def _head(self, status: int, mime: str, size: int) -> None:
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(size))
        self.send_header("Connection", "close")
        self.end_headers()

    def _send(self, status: int, mime: str, data: bytes) -> None:
        self._head(status, mime, len(data))
        self.wfile.write(data)

    def _json(self, status: int, data: dict) -> None:
        try:
            self._send(status, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False).encode("utf-8"))
        except OSError:
            pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Шлюз рендера: ручки воркера сервиса без токена на ноуте")
    ap.add_argument("--port", type=int, default=18080)
    ap.add_argument("--service", default="http://localhost:8088")
    ap.add_argument("--token-file")
    args = ap.parse_args(argv)
    gate = Gateway(args.port, args.service, args.token_file).start()
    print(f"шлюз: http://127.0.0.1:{gate.port} → {args.service}", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        gate.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
