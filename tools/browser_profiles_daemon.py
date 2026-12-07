"""Хост-демон браузерных профилей для vertical-video-fabric (Windows / Linux).

Запускает изолированные постоянные профили браузеров (fingerprint-chromium, Chrome, Edge, Firefox) на закреплённых
CDP-портах под индивидуальными прокси (HTTP/HTTPS/SOCKS5 с логином и паролем) и отдаёт:
  * локальный аутентифицированный прокси-мост с kill-switch (прокси умер → браузер не стартует, IP не утечёт);
  * REST API запуска / остановки / статуса / прогрева кук;
  * CDP reverse-proxy (/cdp/{id}/...) для подключения Playwright/Patchright из Docker и с хоста;
  * живой WebSocket-экран (/profiles/{id}/screen) поверх CDP Page.startScreencast + Input.dispatch* для удалённого
    управления прямо из веб-интерфейса VVF без RDP и Guacamole.

Запуск на хосте:
    python tools/browser_profiles_daemon.py --host 0.0.0.0 --port 8099
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import random
import shutil
import socket
import struct
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import httpx
import uvicorn
import websockets
from fastapi import FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROFILES_DIR = Path(os.environ.get("VVF_BROWSER_PROFILES_DIR", r"D:\vvf-data\browser_profiles"))
DEFAULT_FP_DIR = Path(os.environ.get("VVF_FINGERPRINT_CHROMIUM_DIR", r"D:\vvf-data\runtime\fingerprint-chromium"))

WARMUP_SITES_DEFAULT = [
    "https://www.wikipedia.org/",
    "https://duckduckgo.com/",
    "https://www.bbc.com/",
    "https://github.com/explore",
    "https://www.youtube.com/",
    "https://www.reddit.com/",
]


# --------------------------------------------------------------------------- #
# Обнаружение установленных браузеров
# --------------------------------------------------------------------------- #


def detect_browsers(fp_dir: Path = DEFAULT_FP_DIR) -> dict[str, str]:
    found: dict[str, str] = {}
    if fp_dir.is_dir():
        for exe in sorted(fp_dir.rglob("chrome.exe" if os.name == "nt" else "chrome")):
            if exe.is_file():
                found["fingerprint-chromium"] = str(exe)
                break
    candidates: dict[str, list[str]] = {
        "chrome": [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
            "/usr/bin/google-chrome",
            "/usr/bin/chromium",
        ],
        "edge": [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            "/usr/bin/microsoft-edge",
        ],
        "firefox": [
            r"C:\Program Files\Mozilla Firefox\firefox.exe",
            r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
            "/usr/bin/firefox",
        ],
    }
    for name, paths in candidates.items():
        for raw in paths:
            if raw and Path(raw).is_file():
                found[name] = raw
                break
        if name not in found:
            w = shutil.which(name)
            if w:
                found[name] = w
    return found


def resolve_browser(requested: str, fp_dir: Path = DEFAULT_FP_DIR) -> tuple[str, str]:
    available = detect_browsers(fp_dir)
    req = (requested or "auto").strip().lower()
    if req == "auto":
        for pref in ("fingerprint-chromium", "chrome", "edge", "firefox"):
            if pref in available:
                return pref, available[pref]
        raise RuntimeError("На ПК не найден ни один поддерживаемый браузер (fingerprint-chromium / chrome / edge / firefox)")
    if req in available:
        return req, available[req]
    raise RuntimeError(f"Браузер '{req}' не найден на ПК. Доступны: {', '.join(sorted(available)) or 'нет'}")


# --------------------------------------------------------------------------- #
# Локальный аутентифицированный прокси-мост (HTTP/HTTPS + SOCKS5 → локальный HTTP)
# --------------------------------------------------------------------------- #


def _parse_upstream(proxy_url: str) -> dict[str, Any]:
    u = urlsplit(proxy_url.strip())
    scheme = (u.scheme or "http").lower()
    if scheme not in {"http", "https", "socks5", "socks5h"} or not u.hostname or not u.port:
        raise ValueError("Некорректный URL прокси (нужен http/https/socks5 с хостом и портом)")
    return {
        "scheme": scheme,
        "host": u.hostname,
        "port": int(u.port),
        "user": unquote(u.username) if u.username is not None else "",
        "password": unquote(u.password) if u.password is not None else "",
    }


def _basic_auth_header(user: str, password: str) -> str:
    tok = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
    return f"Basic {tok}"


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            chunk = await reader.read(65536)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    except Exception:
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def _socks5_connect(up: dict[str, Any], dst_host: str, dst_port: int, timeout: float = 15.0) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    r, w = await asyncio.wait_for(asyncio.open_connection(up["host"], up["port"]), timeout=timeout)
    try:
        has_auth = bool(up["user"] or up["password"])
        methods = bytes([0x05, 2, 0x00, 0x02]) if has_auth else bytes([0x05, 1, 0x00])
        w.write(methods)
        await w.drain()
        resp = await asyncio.wait_for(r.readexactly(2), timeout=timeout)
        if resp[0] != 0x05:
            raise ConnectionError("SOCKS5: неверная версия протокола")
        method = resp[1]
        if method == 0xFF:
            raise PermissionError("SOCKS5: сервер отверг методы авторизации")
        if method == 0x02:
            ub = up["user"].encode("utf-8")
            pb = up["password"].encode("utf-8")
            w.write(bytes([0x01, len(ub)]) + ub + bytes([len(pb)]) + pb)
            await w.drain()
            aresp = await asyncio.wait_for(r.readexactly(2), timeout=timeout)
            if aresp[1] != 0x00:
                raise PermissionError("SOCKS5: неверный логин или пароль прокси")
        hb = dst_host.encode("utf-8")
        req = bytes([0x05, 0x01, 0x00, 0x03, len(hb)]) + hb + struct.pack("!H", int(dst_port))
        w.write(req)
        await w.drain()
        hdr = await asyncio.wait_for(r.readexactly(4), timeout=timeout)
        if hdr[1] != 0x00:
            raise ConnectionError(f"SOCKS5: ошибка CONNECT (код {hdr[1]})")
        atyp = hdr[3]
        if atyp == 0x01:
            await r.readexactly(6)
        elif atyp == 0x03:
            ln = (await r.readexactly(1))[0]
            await r.readexactly(ln + 2)
        elif atyp == 0x04:
            await r.readexactly(18)
        return r, w
    except Exception:
        w.close()
        raise


class LocalProxyBridge:
    """Локальный HTTP-прокси на 127.0.0.1:<port>, прозрачно добавляющий авторизацию upstream HTTP/SOCKS5 прокси."""

    def __init__(self, upstream_url: str, listen_port: int = 0) -> None:
        self.upstream_url = upstream_url
        self.up = _parse_upstream(upstream_url)
        self.listen_port = listen_port
        self._server: asyncio.AbstractServer | None = None

    @property
    def local_url(self) -> str:
        return f"http://127.0.0.1:{self.listen_port}"

    async def start(self) -> int:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", self.listen_port)
        socks = self._server.sockets
        if socks:
            self.listen_port = int(socks[0].getsockname()[1])
        return self.listen_port

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            try:
                await self._server.wait_closed()
            except Exception:
                pass
            self._server = None

    async def _handle(self, cr: asyncio.StreamReader, cw: asyncio.StreamWriter) -> None:
        try:
            raw_head = await asyncio.wait_for(cr.readuntil(b"\r\n\r\n"), timeout=15.0)
        except Exception:
            cw.close()
            return
        lines = raw_head.decode("latin-1", errors="replace").split("\r\n")
        if not lines or " " not in lines[0]:
            cw.close()
            return
        parts = lines[0].split(" ", 2)
        if len(parts) < 3:
            cw.close()
            return
        method, target, version = parts
        headers = [ln for ln in lines[1:] if ln]
        is_socks = self.up["scheme"] in {"socks5", "socks5h"}

        try:
            if method.upper() == "CONNECT":
                dst_host, _, dst_port_s = target.rpartition(":")
                dst_port = int(dst_port_s) if dst_port_s.isdigit() else 443
                dst_host = dst_host.strip("[]")
                if is_socks:
                    ur, uw = await _socks5_connect(self.up, dst_host, dst_port)
                    cw.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                    await cw.drain()
                else:
                    ur, uw = await asyncio.wait_for(asyncio.open_connection(self.up["host"], self.up["port"]), timeout=15.0)
                    fwd = [f"CONNECT {target} HTTP/1.1", f"Host: {target}"]
                    for h in headers:
                        lo = h.lower()
                        if lo.startswith("proxy-authorization:") or lo.startswith("host:"):
                            continue
                        fwd.append(h)
                    if self.up["user"] or self.up["password"]:
                        fwd.append(f"Proxy-Authorization: {_basic_auth_header(self.up['user'], self.up['password'])}")
                    uw.write(("\r\n".join(fwd) + "\r\n\r\n").encode("latin-1"))
                    await uw.drain()
                    resp_head = await asyncio.wait_for(ur.readuntil(b"\r\n\r\n"), timeout=15.0)
                    cw.write(resp_head)
                    await cw.drain()
                    status_line = resp_head.split(b"\r\n", 1)[0]
                    if b" 200" not in status_line:
                        uw.close()
                        cw.close()
                        return
                await asyncio.gather(_pipe(cr, uw), _pipe(ur, cw))
            else:
                parsed = urlsplit(target)
                dst_host = parsed.hostname or ""
                dst_port = int(parsed.port or (443 if parsed.scheme == "https" else 80))
                if is_socks:
                    ur, uw = await _socks5_connect(self.up, dst_host, dst_port)
                    path = parsed.path or "/"
                    if parsed.query:
                        path = f"{path}?{parsed.query}"
                    fwd = [f"{method} {path} {version}"]
                    for h in headers:
                        if h.lower().startswith("proxy-"):
                            continue
                        fwd.append(h)
                    uw.write(("\r\n".join(fwd) + "\r\n\r\n").encode("latin-1"))
                    await uw.drain()
                else:
                    ur, uw = await asyncio.wait_for(asyncio.open_connection(self.up["host"], self.up["port"]), timeout=15.0)
                    fwd = [f"{method} {target} {version}"]
                    for h in headers:
                        if h.lower().startswith("proxy-authorization:"):
                            continue
                        fwd.append(h)
                    if self.up["user"] or self.up["password"]:
                        fwd.append(f"Proxy-Authorization: {_basic_auth_header(self.up['user'], self.up['password'])}")
                    uw.write(("\r\n".join(fwd) + "\r\n\r\n").encode("latin-1"))
                    await uw.drain()
                await asyncio.gather(_pipe(cr, uw), _pipe(ur, cw))
        except Exception:
            try:
                cw.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
                await cw.drain()
            except Exception:
                pass
            try:
                cw.close()
            except Exception:
                pass


async def verify_proxy_exit(local_proxy_url: str, timeout: float = 12.0) -> dict[str, str]:
    """Kill-switch проверка: проверяет реальный внешний IP, страну и таймзону через локальный прокси-мост."""
    async with httpx.AsyncClient(proxy=local_proxy_url, timeout=timeout, follow_redirects=True) as client:
        ip = ""
        country = ""
        tz = ""
        try:
            r = await client.get("http://ip-api.com/json/?fields=status,message,query,countryCode,timezone")
            if r.status_code == 200:
                d = r.json()
                if d.get("status") == "success":
                    ip = str(d.get("query") or "")
                    country = str(d.get("countryCode") or "")
                    tz = str(d.get("timezone") or "")
        except Exception:
            pass
        if not ip:
            r2 = await client.get("https://api.ipify.org?format=json")
            r2.raise_for_status()
            ip = str(r2.json().get("ip") or "")
        if not ip:
            raise RuntimeError("Не удалось определить внешний IP прокси")
        return {"exit_ip": ip, "country": country, "timezone": tz}


# --------------------------------------------------------------------------- #
# Менеджер процессов браузерных профилей
# --------------------------------------------------------------------------- #


@dataclass
class RunningProfile:
    profile_id: int
    browser_kind: str
    browser_exe: str
    profile_dir: Path
    cdp_port: int
    fingerprint_seed: int
    timezone: str
    locale: str
    headless: bool
    proc: subprocess.Popen[Any]
    bridge: LocalProxyBridge | None = None
    exit_ip: str = ""
    exit_country: str = ""
    exit_tz: str = ""
    started_at: float = field(default_factory=time.time)

    def alive(self) -> bool:
        return self.proc.poll() is None

    def info(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "running": self.alive(),
            "pid": self.proc.pid,
            "browser": self.browser_kind,
            "cdp_port": self.cdp_port if self.browser_kind != "firefox" else 0,
            "cdp_local_url": f"http://127.0.0.1:{self.cdp_port}" if self.browser_kind != "firefox" else "",
            "local_proxy_port": self.bridge.listen_port if self.bridge else 0,
            "fingerprint_seed": self.fingerprint_seed,
            "timezone": self.timezone,
            "locale": self.locale,
            "headless": self.headless,
            "exit_ip": self.exit_ip,
            "exit_country": self.exit_country,
            "exit_tz": self.exit_tz,
            "started_at": round(self.started_at, 1),
            "profile_dir": str(self.profile_dir),
            "supports_screen": self.browser_kind != "firefox",
        }


class StartRequest(BaseModel):
    browser: str = "auto"
    cdp_port: int = Field(ge=1024, le=65535)
    proxy_url: str = ""
    fingerprint_seed: int = Field(default=0, ge=0)
    timezone: str = ""
    locale: str = "ru-RU"
    headless: bool = True
    verify_proxy: bool = True
    start_url: str = "about:blank"
    strict_ip_guard: bool = True
    pinned_exit_ip: str = ""
    pinned_exit_country: str = ""


class WarmupRequest(BaseModel):
    urls: list[str] = Field(default_factory=list)
    dwell_sec: float = Field(default=3.0, ge=1.0, le=15.0)


class PublishStartRequest(BaseModel):
    platform: str = Field(pattern="^(youtube|tiktok|instagram)$")
    video_path: str
    title: str = ""
    description: str = ""
    visibility: str = "public"
    draft_only: bool = True
    cleanup_video: bool = False
    strip_metadata: bool = True
    autologin: dict[str, str] | None = None


def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _write_firefox_proxy_prefs(profile_dir: Path, local_port: int, locale: str) -> None:
    lines = [
        'user_pref("intl.accept_languages", "' + (locale or "ru-RU") + ', en-US, en");',
        'user_pref("dom.webdriver.enabled", false);',
        'user_pref("useAutomationExtension", false);',
    ]
    if local_port > 0:
        lines += [
            'user_pref("network.proxy.type", 1);',
            'user_pref("network.proxy.http", "127.0.0.1");',
            f'user_pref("network.proxy.http_port", {local_port});',
            'user_pref("network.proxy.ssl", "127.0.0.1");',
            f'user_pref("network.proxy.ssl_port", {local_port});',
            'user_pref("network.proxy.share_proxy_settings", true);',
            'user_pref("network.proxy.no_proxies_on", "localhost, 127.0.0.1");',
        ]
    else:
        lines.append('user_pref("network.proxy.type", 0);')
    (profile_dir / "user.js").write_text("\n".join(lines) + "\n", encoding="utf-8")


async def _wait_cdp(cdp_port: int, timeout: float = 15.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    async with httpx.AsyncClient(timeout=2.0) as client:
        while time.monotonic() < deadline:
            try:
                r = await client.get(f"http://127.0.0.1:{cdp_port}/json/version")
                if r.status_code == 200:
                    return r.json()
            except Exception:
                pass
            await asyncio.sleep(0.25)
    raise RuntimeError(f"Браузер не открыл CDP порт {cdp_port} за {timeout:.0f} с")


async def _list_pages(cdp_port: int) -> list[dict[str, Any]]:
    async with httpx.AsyncClient(timeout=3.0) as client:
        r = await client.get(f"http://127.0.0.1:{cdp_port}/json/list")
        r.raise_for_status()
        items = r.json()
        return [t for t in items if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]


async def _new_page(cdp_port: int, url: str = "about:blank") -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=5.0) as client:
        r = await client.put(f"http://127.0.0.1:{cdp_port}/json/new?{url}")
        if r.status_code >= 400:
            r = await client.get(f"http://127.0.0.1:{cdp_port}/json/new?{url}")
        r.raise_for_status()
        return r.json()


# --------------------------------------------------------------------------- #
# FastAPI приложение хост-демона
# --------------------------------------------------------------------------- #


def create_app(token: str, profiles_dir: Path = DEFAULT_PROFILES_DIR, fp_dir: Path = DEFAULT_FP_DIR) -> FastAPI:
    from browser_profile_publisher import PublishManager

    app = FastAPI(title="VVF Browser Profiles Host Daemon")
    running: dict[int, RunningProfile] = {}
    locks: dict[int, asyncio.Lock] = {}
    publisher = PublishManager()
    stage_dir = profiles_dir.parent / "runtime" / "staged_uploads"

    def get_lock(pid: int) -> asyncio.Lock:
        if pid not in locks:
            locks[pid] = asyncio.Lock()
        return locks[pid]

    def check_token(auth_header: str | None, query_token: str | None = None) -> None:
        if not token:
            return
        provided = ""
        if auth_header and auth_header.lower().startswith("bearer "):
            provided = auth_header[7:].strip()
        elif query_token:
            provided = query_token.strip()
        if provided != token:
            raise HTTPException(status_code=401, detail="Invalid daemon token")

    def prune_dead() -> None:
        for pid in list(running):
            if not running[pid].alive():
                rp = running.pop(pid)
                if rp.bridge is not None:
                    asyncio.create_task(rp.bridge.stop())

    @app.get("/health")
    async def health(authorization: str | None = Header(default=None)):
        check_token(authorization)
        prune_dead()
        return {
            "ok": True,
            "browsers": detect_browsers(fp_dir),
            "profiles_dir": str(profiles_dir),
            "running_count": len(running),
            "running": {str(k): v.info() for k, v in running.items()},
        }

    @app.get("/profiles")
    async def list_running(authorization: str | None = Header(default=None)):
        check_token(authorization)
        prune_dead()
        return {"running": {str(k): v.info() for k, v in running.items()}, "browsers": detect_browsers(fp_dir)}

    @app.post("/profiles/{profile_id}/start")
    async def start_profile(profile_id: int, req: StartRequest, authorization: str | None = Header(default=None)):
        check_token(authorization)
        prune_dead()
        async with get_lock(profile_id):
            if profile_id in running and running[profile_id].alive():
                return {"ok": True, "already_running": True, **running[profile_id].info()}

            try:
                browser_kind, browser_exe = resolve_browser(req.browser, fp_dir)
            except RuntimeError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            if browser_kind != "firefox" and _port_open(req.cdp_port):
                raise HTTPException(status_code=409, detail=f"Порт CDP {req.cdp_port} уже занят")

            bridge: LocalProxyBridge | None = None
            exit_ip, exit_country, exit_tz = "", "", ""
            if req.proxy_url.strip():
                try:
                    bridge = LocalProxyBridge(req.proxy_url.strip(), listen_port=0)
                    await bridge.start()
                    if req.verify_proxy:
                        ex = await verify_proxy_exit(bridge.local_url, timeout=14.0)
                        exit_ip = ex["exit_ip"]
                        exit_country = ex["country"]
                        exit_tz = ex["timezone"]
                except Exception as exc:
                    if bridge is not None:
                        await bridge.stop()
                    raise HTTPException(status_code=502, detail=f"Kill-switch: прокси не отвечает ({exc})") from exc

            # IP-Guard: защита от теневого бана при неожиданной смене IP / страны прокси
            if req.strict_ip_guard and exit_ip:
                pinned_c = (req.pinned_exit_country or "").strip().upper()
                cur_c = (exit_country or "").strip().upper()
                pinned_ip = (req.pinned_exit_ip or "").strip()
                if pinned_c and cur_c and pinned_c != cur_c:
                    if bridge is not None:
                        await bridge.stop()
                    raise HTTPException(
                        status_code=409,
                        detail=f"IP-Guard: сменилась страна прокси ({pinned_c} → {cur_c}, IP {exit_ip}). Запуск заблокирован для защиты от теневого бана — проверьте прокси или нажмите «Подтвердить новый IP».",
                    )
                if pinned_ip and pinned_ip != exit_ip:
                    if bridge is not None:
                        await bridge.stop()
                    raise HTTPException(
                        status_code=409,
                        detail=f"IP-Guard: сменился IP выхода прокси ({pinned_ip} → {exit_ip}, {cur_c or '?'}). Проверьте прокси или нажмите «Подтвердить новый IP».",
                    )

            tz = (req.timezone or exit_tz or "UTC").strip()
            locale = (req.locale or "ru-RU").strip()
            seed = int(req.fingerprint_seed or random.randint(100_000, 2_147_000_000))
            pdir = profiles_dir / f"profile_{profile_id}"
            pdir.mkdir(parents=True, exist_ok=True)

            if browser_kind == "firefox":
                _write_firefox_proxy_prefs(pdir, bridge.listen_port if bridge else 0, locale)
                cmd = [browser_exe, "-profile", str(pdir), "-no-remote"]
                if req.headless:
                    cmd.append("-headless")
                if req.start_url and req.start_url != "about:blank":
                    cmd.append(req.start_url)
            else:
                cmd = [
                    browser_exe,
                    f"--user-data-dir={pdir}",
                    f"--remote-debugging-port={req.cdp_port}",
                    f"--lang={locale}",
                    "--window-size=1280,720",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-background-timer-throttling",
                    "--disable-renderer-backgrounding",
                    "--disable-backgrounding-occluded-windows",
                    "--disable-blink-features=AutomationControlled",
                    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                    "--enforce-webrtc-ip-permission-check",
                    "--disable-features=AutomationControlled,WebRtcHideLocalIpsWithMdns",
                    "--disable-infobars",
                    "--no-pings",
                ]
                if browser_kind == "fingerprint-chromium":
                    cmd += [
                        f"--fingerprint={seed}",
                        "--fingerprint-platform=windows",
                        "--fingerprint-brand=Chrome",
                        f"--timezone={tz}",
                    ]
                if req.headless:
                    cmd.append("--headless=new")
                if bridge is not None:
                    cmd += [
                        f"--proxy-server={bridge.local_url}",
                        "--proxy-bypass-list=<-loopback>",
                    ]
                cmd.append(req.start_url or "about:blank")

            env = os.environ.copy()
            env["TZ"] = tz
            creation = subprocess.CREATE_NO_WINDOW if os.name == "nt" and req.headless else 0
            try:
                proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, creationflags=creation)
            except Exception as exc:
                if bridge is not None:
                    await bridge.stop()
                raise HTTPException(status_code=500, detail=f"Не удалось запустить браузер: {exc}") from exc

            if browser_kind != "firefox":
                try:
                    await _wait_cdp(req.cdp_port, timeout=18.0)
                except Exception as exc:
                    proc.terminate()
                    if bridge is not None:
                        await bridge.stop()
                    raise HTTPException(status_code=500, detail=str(exc)) from exc

            rp = RunningProfile(
                profile_id=profile_id,
                browser_kind=browser_kind,
                browser_exe=browser_exe,
                profile_dir=pdir,
                cdp_port=req.cdp_port,
                fingerprint_seed=seed,
                timezone=tz,
                locale=locale,
                headless=req.headless,
                proc=proc,
                bridge=bridge,
                exit_ip=exit_ip,
                exit_country=exit_country,
                exit_tz=exit_tz,
            )
            running[profile_id] = rp
            return {"ok": True, **rp.info()}

    @app.post("/profiles/{profile_id}/stop")
    async def stop_profile(profile_id: int, authorization: str | None = Header(default=None)):
        check_token(authorization)
        async with get_lock(profile_id):
            rp = running.pop(profile_id, None)
            if rp is None:
                return {"ok": True, "was_running": False}
            if rp.alive():
                # Даём браузеру закрыться мягко, чтобы куки и IndexedDB гарантированно записались на диск.
                if rp.browser_kind != "firefox":
                    try:
                        ver = await _wait_cdp(rp.cdp_port, timeout=2.0)
                        ws_url = ver.get("webSocketDebuggerUrl")
                        if ws_url:
                            async with websockets.connect(ws_url, open_timeout=3) as ws:
                                await ws.send(json.dumps({"id": 1, "method": "Browser.close"}))
                                await asyncio.sleep(0.5)
                    except Exception:
                        pass
                if rp.alive():
                    rp.proc.terminate()
                try:
                    await asyncio.to_thread(rp.proc.wait, 6)
                except Exception:
                    rp.proc.kill()
            if rp.bridge is not None:
                await rp.bridge.stop()
            return {"ok": True, "was_running": True}

    @app.delete("/profiles/{profile_id}/data")
    async def wipe_profile_data(profile_id: int, authorization: str | None = Header(default=None)):
        check_token(authorization)
        if profile_id in running and running[profile_id].alive():
            await stop_profile(profile_id, authorization=authorization)
        pdir = profiles_dir / f"profile_{profile_id}"
        if pdir.is_dir():
            shutil.rmtree(pdir, ignore_errors=True)
        return {"ok": True, "wiped": str(pdir)}

    @app.post("/profiles/{profile_id}/warmup")
    async def warmup_profile(profile_id: int, req: WarmupRequest, authorization: str | None = Header(default=None)):
        check_token(authorization)
        prune_dead()
        rp = running.get(profile_id)
        if not rp or not rp.alive():
            raise HTTPException(status_code=409, detail="Сначала запустите профиль")
        if rp.browser_kind == "firefox":
            raise HTTPException(status_code=400, detail="Автопрогрев через CDP доступен для Chromium-браузеров")
        urls = [u for u in req.urls if u.startswith(("http://", "https://"))] or WARMUP_SITES_DEFAULT
        pages = await _list_pages(rp.cdp_port)
        target = pages[0] if pages else await _new_page(rp.cdp_port)
        ws_url = target["webSocketDebuggerUrl"]
        visited: list[dict[str, Any]] = []
        cookie_count = 0
        async with websockets.connect(ws_url, max_size=8_000_000, open_timeout=8) as ws:
            mid = 1

            async def cdp(method: str, params: dict | None = None) -> dict:
                nonlocal mid
                cid = mid
                mid += 1
                await ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
                deadline = time.monotonic() + 12.0
                while time.monotonic() < deadline:
                    raw = await asyncio.wait_for(ws.recv(), timeout=12.0)
                    msg = json.loads(raw)
                    if msg.get("id") == cid:
                        return msg.get("result") or {}
                return {}

            await cdp("Page.enable")
            await cdp("Network.enable")
            for url in urls:
                t0 = time.monotonic()
                try:
                    await cdp("Page.navigate", {"url": url})
                    await asyncio.sleep(req.dwell_sec)
                    # Плавный человеческий скролл страницы
                    for _ in range(3):
                        await cdp("Input.dispatchMouseEvent", {
                            "type": "mouseWheel", "x": 640, "y": 360, "deltaX": 0, "deltaY": random.randint(180, 420),
                        })
                        await asyncio.sleep(random.uniform(0.35, 0.7))
                    visited.append({"url": url, "ok": True, "sec": round(time.monotonic() - t0, 1)})
                except Exception as exc:
                    visited.append({"url": url, "ok": False, "error": str(exc)[:120]})
            ck = await cdp("Network.getAllCookies")
            cookie_count = len(ck.get("cookies") or [])
        return {"ok": True, "visited": visited, "cookie_count": cookie_count}

    # --- Стадия файла и CDP-публикация с паузой «нужен человек» ---
    @app.put("/stage-video")
    async def stage_video(request: Request, filename: str = Query(default="video.mp4"), authorization: str | None = Header(default=None)):
        check_token(authorization)
        safe = Path(filename).name or "video.mp4"
        stage_dir.mkdir(parents=True, exist_ok=True)
        out = stage_dir / f"{int(time.time())}_{random.randint(1000,9999)}_{safe}"
        size = 0
        with out.open("wb") as f:
            async for chunk in request.stream():
                f.write(chunk)
                size += len(chunk)
        return {"ok": True, "path": str(out), "size_bytes": size}

    @app.post("/profiles/{profile_id}/publish")
    async def start_publish(profile_id: int, req: PublishStartRequest, authorization: str | None = Header(default=None)):
        check_token(authorization)
        prune_dead()
        rp = running.get(profile_id)
        if not rp or not rp.alive():
            raise HTTPException(status_code=409, detail="Сначала запустите профиль браузера")
        if rp.browser_kind == "firefox":
            raise HTTPException(status_code=400, detail="CDP-автопостинг поддерживается для Chromium-профилей")
        try:
            job = publisher.start_job(
                profile_id=profile_id,
                cdp_port=rp.cdp_port,
                platform=req.platform,
                video_path=req.video_path,
                title=req.title,
                description=req.description,
                visibility=req.visibility,
                draft_only=req.draft_only,
                cleanup_video=req.cleanup_video,
                strip_metadata=req.strip_metadata,
                autologin=req.autologin,
            )
            return {"ok": True, "job": job.to_dict()}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/publish-jobs")
    async def list_publish_jobs(authorization: str | None = Header(default=None)):
        check_token(authorization)
        return {"jobs": publisher.list_jobs()}

    @app.post("/publish-jobs/{job_id}/resume")
    async def resume_publish_job(job_id: str, authorization: str | None = Header(default=None)):
        check_token(authorization)
        try:
            job = publisher.resume(job_id)
            return {"ok": True, "job": job.to_dict()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/publish-jobs/{job_id}/cancel")
    async def cancel_publish_job(job_id: str, authorization: str | None = Header(default=None)):
        check_token(authorization)
        try:
            job = publisher.cancel(job_id)
            return {"ok": True, "job": job.to_dict()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # --- CDP HTTP Reverse Proxy (для Playwright из Docker) ---
    @app.api_route("/cdp/{profile_id}/{path:path}", methods=["GET", "PUT", "POST"])
    async def cdp_http_proxy(profile_id: int, path: str, request: Request, authorization: str | None = Header(default=None)):
        check_token(authorization)
        rp = running.get(profile_id)
        if not rp or not rp.alive() or rp.browser_kind == "firefox":
            raise HTTPException(status_code=404, detail="Профиль не запущен или не поддерживает CDP")
        qs = f"?{request.url.query}" if request.url.query else ""
        url = f"http://127.0.0.1:{rp.cdp_port}/{path}{qs}"
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.request(request.method, url)
        text = r.text
        host_hdr = request.headers.get("host") or f"host.docker.internal:8099"
        # Переписываем ws://127.0.0.1:<cdp_port>/devtools/... → ws://<host>/cdp/<id>/ws/devtools/...
        text = text.replace(f"ws://127.0.0.1:{rp.cdp_port}/", f"ws://{host_hdr}/cdp/{profile_id}/ws/")
        text = text.replace(f"ws://localhost:{rp.cdp_port}/", f"ws://{host_hdr}/cdp/{profile_id}/ws/")
        return Response(content=text, status_code=r.status_code, media_type=r.headers.get("content-type", "application/json"))

    @app.websocket("/cdp/{profile_id}/ws/{path:path}")
    async def cdp_ws_proxy(websocket: WebSocket, profile_id: int, path: str):
        rp = running.get(profile_id)
        if not rp or not rp.alive() or rp.browser_kind == "firefox":
            await websocket.close(code=4404)
            return
        await websocket.accept()
        upstream_url = f"ws://127.0.0.1:{rp.cdp_port}/{path}"
        try:
            async with websockets.connect(upstream_url, max_size=16_000_000) as up:
                async def c2u():
                    while True:
                        msg = await websocket.receive_text()
                        await up.send(msg)

                async def u2c():
                    async for msg in up:
                        if isinstance(msg, bytes):
                            await websocket.send_bytes(msg)
                        else:
                            await websocket.send_text(msg)

                t1 = asyncio.create_task(c2u())
                t2 = asyncio.create_task(u2c())
                done, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_COMPLETED)
                for p in pending:
                    p.cancel()
        except Exception:
            pass
        finally:
            try:
                await websocket.close()
            except Exception:
                pass

    # --- Живой интерактивный экран браузера поверх CDP Page.startScreencast ---
    @app.websocket("/profiles/{profile_id}/screen")
    async def screen_ws(websocket: WebSocket, profile_id: int, token_q: str = Query(default="", alias="token")):
        try:
            check_token(websocket.headers.get("authorization"), token_q)
        except HTTPException:
            await websocket.close(code=4401)
            return
        rp = running.get(profile_id)
        if not rp or not rp.alive() or rp.browser_kind == "firefox":
            await websocket.close(code=4404)
            return
        await websocket.accept()

        pages = await _list_pages(rp.cdp_port)
        if not pages:
            await _new_page(rp.cdp_port)
            pages = await _list_pages(rp.cdp_port)
        active_id = pages[0]["id"]

        while True:
            pages = await _list_pages(rp.cdp_port)
            target = next((p for p in pages if p["id"] == active_id), None) or (pages[0] if pages else None)
            if not target:
                target = await _new_page(rp.cdp_port)
                pages = await _list_pages(rp.cdp_port)
            active_id = target["id"]
            ws_url = target["webSocketDebuggerUrl"]
            switch_to: str | None = None

            try:
                async with websockets.connect(ws_url, max_size=16_000_000, open_timeout=8) as cdp_ws:
                    cmd_id = 1

                    async def send_cdp(method: str, params: dict | None = None) -> int:
                        nonlocal cmd_id
                        cid = cmd_id
                        cmd_id += 1
                        await cdp_ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
                        return cid

                    await send_cdp("Page.enable")
                    await send_cdp("Emulation.setDeviceMetricsOverride", {
                        "width": 1280, "height": 720, "deviceScaleFactor": 1, "mobile": False,
                    })
                    await send_cdp("Page.startScreencast", {
                        "format": "jpeg", "quality": 72, "maxWidth": 1280, "maxHeight": 720, "everyNthFrame": 1,
                    })

                    async def push_state() -> None:
                        try:
                            plist = await _list_pages(rp.cdp_port)
                            cur = next((p for p in plist if p["id"] == active_id), None)
                            await websocket.send_text(json.dumps({
                                "type": "state",
                                "active_tab": active_id,
                                "url": (cur or {}).get("url", ""),
                                "title": (cur or {}).get("title", ""),
                                "tabs": [{"id": p["id"], "title": p.get("title") or p.get("url") or "Tab", "url": p.get("url", "")} for p in plist],
                            }, ensure_ascii=False))
                        except Exception:
                            pass

                    await push_state()

                    async def cdp_reader() -> None:
                        last_state = 0.0
                        async for raw in cdp_ws:
                            msg = json.loads(raw)
                            m = msg.get("method")
                            if m == "Page.screencastFrame":
                                p = msg["params"]
                                sid = p["sessionId"]
                                await send_cdp("Page.screencastFrameAck", {"sessionId": sid})
                                await websocket.send_text(json.dumps({
                                    "type": "frame",
                                    "data": p["data"],
                                    "meta": p.get("metadata") or {},
                                }))
                                now = time.monotonic()
                                if now - last_state > 1.2:
                                    last_state = now
                                    await push_state()
                            elif m in ("Page.frameNavigated", "Page.navigatedWithinDocument"):
                                await push_state()

                    async def client_reader() -> None:
                        nonlocal switch_to
                        while True:
                            raw = await websocket.receive_text()
                            ev = json.loads(raw)
                            t = ev.get("t")
                            if t == "mouse":
                                kind_map = {"down": "mousePressed", "up": "mouseReleased", "move": "mouseMoved"}
                                et = kind_map.get(ev.get("kind"))
                                if et:
                                    btn = ev.get("button", "left")
                                    await send_cdp("Input.dispatchMouseEvent", {
                                        "type": et,
                                        "x": float(ev.get("x", 0)),
                                        "y": float(ev.get("y", 0)),
                                        "button": btn if et != "mouseMoved" else "none",
                                        "clickCount": int(ev.get("clicks", 1)) if et != "mouseMoved" else 0,
                                    })
                            elif t == "wheel":
                                await send_cdp("Input.dispatchMouseEvent", {
                                    "type": "mouseWheel",
                                    "x": float(ev.get("x", 640)),
                                    "y": float(ev.get("y", 360)),
                                    "deltaX": float(ev.get("dx", 0)),
                                    "deltaY": float(ev.get("dy", 0)),
                                })
                            elif t == "key":
                                et = "keyDown" if ev.get("kind") == "down" else "keyUp"
                                params: dict[str, Any] = {
                                    "type": et,
                                    "key": str(ev.get("key") or ""),
                                    "code": str(ev.get("code") or ""),
                                    "modifiers": int(ev.get("modifiers") or 0),
                                }
                                if ev.get("vk"):
                                    params["windowsVirtualKeyCode"] = int(ev["vk"])
                                    params["nativeVirtualKeyCode"] = int(ev["vk"])
                                if et == "keyDown" and ev.get("text"):
                                    params["text"] = str(ev["text"])
                                await send_cdp("Input.dispatchKeyEvent", params)
                            elif t == "text":
                                txt = str(ev.get("text") or "")
                                if txt:
                                    await send_cdp("Input.insertText", {"text": txt})
                            elif t == "navigate":
                                url = str(ev.get("url") or "").strip()
                                if url and "://" not in url and not url.startswith("about:"):
                                    url = "https://" + url
                                if url:
                                    await send_cdp("Page.navigate", {"url": url})
                            elif t == "reload":
                                await send_cdp("Page.reload")
                            elif t == "back":
                                await send_cdp("Runtime.evaluate", {"expression": "history.back()"})
                            elif t == "forward":
                                await send_cdp("Runtime.evaluate", {"expression": "history.forward()"})
                            elif t == "new_tab":
                                np = await _new_page(rp.cdp_port, str(ev.get("url") or "about:blank"))
                                switch_to = np["id"]
                                return
                            elif t == "switch_tab":
                                switch_to = str(ev.get("tab_id") or "")
                                return
                            elif t == "close_tab":
                                tid = str(ev.get("tab_id") or "")
                                if tid:
                                    async with httpx.AsyncClient(timeout=3.0) as cl:
                                        await cl.get(f"http://127.0.0.1:{rp.cdp_port}/json/close/{tid}")
                                    if tid == active_id:
                                        switch_to = "__next__"
                                        return
                                    await push_state()

                    t1 = asyncio.create_task(cdp_reader())
                    t2 = asyncio.create_task(client_reader())
                    done, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_COMPLETED)
                    for p in pending:
                        p.cancel()
                    if switch_to:
                        active_id = "" if switch_to == "__next__" else switch_to
                        continue
                    break
            except WebSocketDisconnect:
                break
            except Exception:
                break
        try:
            await websocket.close()
        except Exception:
            pass

    return app


def main() -> int:
    ap = argparse.ArgumentParser(description="VVF Browser Profiles Host Daemon")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--token-file", default="")
    ap.add_argument("--profiles-dir", default=str(DEFAULT_PROFILES_DIR))
    ap.add_argument("--fp-dir", default=str(DEFAULT_FP_DIR))
    args = ap.parse_args()

    token = os.environ.get("VVF_BROWSER_DAEMON_TOKEN", "").strip()
    if not token and args.token_file and Path(args.token_file).is_file():
        token = Path(args.token_file).read_text("utf-8").strip()
    app = create_app(token=token, profiles_dir=Path(args.profiles_dir), fp_dir=Path(args.fp_dir))
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
