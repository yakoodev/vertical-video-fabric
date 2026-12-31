"""HTTP хост-воркера на стандартной библиотеке: на ноуте стоит голый Python, ставить туда httpx незачем.

JSON-запросы, скачивание файла частями и загрузка видео формой (multipart) потоком с диска — ролик в память не
читается. Прокси системы не используем: сервис и шлюз — всегда свой компьютер.
"""
from __future__ import annotations

import http.client
import json
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

CHUNK = 1 << 20


class HttpError(RuntimeError):
    def __init__(self, path: str, status: int, text: str = "") -> None:
        super().__init__(f"{path}: HTTP {status} {text[:300]}".rstrip())
        self.status = status


class Http:
    def __init__(self, base: str, token: str = "", timeout: float = 60.0) -> None:
        url = urllib.parse.urlsplit(base if "://" in base else f"http://{base}")
        if url.scheme not in ("http", "https") or not url.hostname:
            raise ValueError(f"адрес сервиса не понял: {base!r}")
        self.base = base.rstrip("/")
        self._url, self._prefix, self.timeout = url, url.path.rstrip("/"), timeout
        # X-VVF-Worker ждёт шлюз (tools/render_gateway.py): страница в браузере такой заголовок сама не поставит.
        self._headers = {"X-VVF-Worker": "1", **({"Authorization": f"Bearer {token}"} if token else {})}

    def _connect(self, timeout: float | None = None) -> http.client.HTTPConnection:
        cls = http.client.HTTPSConnection if self._url.scheme == "https" else http.client.HTTPConnection
        return cls(self._url.hostname, self._url.port, timeout=timeout or self.timeout)

    def _answer(self, conn: http.client.HTTPConnection, path: str) -> dict:
        r = conn.getresponse()
        text = r.read().decode("utf-8", "replace")
        if r.status >= 400:
            raise HttpError(path, r.status, text)
        return json.loads(text or "{}")

    def post_json(self, path: str, data: dict) -> dict:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        conn = self._connect()
        try:
            conn.request("POST", self._prefix + path, body, {**self._headers, "Content-Type": "application/json"})
            return self._answer(conn, path)
        finally:
            conn.close()

    def post_file(self, path: str, file: Path, mime: str, fields: dict[str, str]) -> dict:
        """Форма ``fields`` + файл ``file``; тело читается с диска по ходу отправки."""
        mark = uuid.uuid4().hex
        head = b"".join(f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8")
                        for k, v in fields.items())
        head += (f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="{file.name}"\r\n'
                 f"Content-Type: {mime}\r\n\r\n").encode("utf-8")
        tail = f"\r\n--{mark}--\r\n".encode("ascii")
        conn = self._connect(timeout=1800)
        try:
            conn.putrequest("POST", self._prefix + path)
            for k, v in {**self._headers, "Content-Type": f"multipart/form-data; boundary={mark}",
                         "Content-Length": str(len(head) + file.stat().st_size + len(tail))}.items():
                conn.putheader(k, v)
            conn.endheaders(head)
            with file.open("rb") as fh:
                while chunk := fh.read(CHUNK):
                    conn.send(chunk)
            conn.send(tail)
            return self._answer(conn, path)
        finally:
            conn.close()

    def download(self, path: str, dest: Path) -> None:
        tmp = dest.with_suffix(dest.suffix + ".part")
        conn = self._connect(timeout=600)
        try:
            conn.request("GET", self._prefix + path, headers=self._headers)
            r = conn.getresponse()
            if r.status >= 400:
                raise HttpError(path, r.status, r.read(2000).decode("utf-8", "replace"))
            size: Any = r.headers.get("Content-Length")
            with tmp.open("wb") as fh:
                while chunk := r.read(CHUNK):
                    fh.write(chunk)
            if size is not None and tmp.stat().st_size != int(size):
                raise OSError(f"{path}: скачалось {tmp.stat().st_size} из {size} байт")
        finally:
            conn.close()
        tmp.replace(dest)
