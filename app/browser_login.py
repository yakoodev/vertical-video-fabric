"""«Войти в браузере сервиса»: владелец сам входит в аккаунт площадки в Chromium сервиса, а не присылает cookie своего
браузера (docs/research/autoposting-2026-11-30.md, рекомендация 3).

Как это устроено:

* постоянный профиль Chromium аккаунта — тот же, каким потом ходят заход браузера и TikTok Studio
  (``<DATA_DIR>/browser_profiles/<id>/``, ``app/session_keepalive.py``); перед входом профиль стирается: вход свежий;
* Chromium идёт через прокси аккаунта (без своего — только разрешённое владельцем, ``app/account_session.py``), с
  часовым поясом и языком аккаунта (по стране выхода прокси), UA не подменяется — какой у этого Chromium, такой и
  сохраняется у аккаунта;
* окно настоящее — на виртуальном экране Xvfb (``Dockerfile``); нет Xvfb — Chromium без окна с UA этого же Chromium
  в окне (площадки такой вход принимают хуже, экран это пишет);
* экран владелец видит на странице сервиса: кадры CDP screencast (``node/browser-login.cjs``) по запросу
  ``frame`` (долгий опрос), его клики, колесо, клавиши и вставка — запросом ``input``. Всё только владельцу
  (``owner_only``), агентам — нет;
* **сервис ничего не вводит сам**: логин, пароль, код и капчу набирает владелец. События ввода не пишутся никуда;
* «Готово» — cookie площадки из профиля и UA в аккаунт (``save_browser_login``), засев профиля под них
  (``seed_after_login``), окно закрывается. Входа ещё нет — сохранение отказывает, окно остаётся;
* окно одно на сервис и держит замок Chromium (``app/browser_lock.py``), без ввода закрывается через
  ``IDLE_SECONDS``, в любом случае — через ``MAX_SECONDS``.

В журнал — только номер аккаунта, состояние и число cookie: ни значений, ни адреса прокси, ни ввода.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

from app import account_session as A
from app.settings import settings

log = logging.getLogger(__name__)

LOGIN_URLS = {
    "tiktok": "https://www.tiktok.com/login",
    "youtube": "https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fwww.youtube.com%2F",
    "instagram": "https://www.instagram.com/accounts/login/",
}
# Куда окно входа вообще пускает адресом (переходы по ссылкам страницы — как у браузера).
ALLOWED_HOSTS = {
    "tiktok": ["tiktok.com"],
    "youtube": ["youtube.com", "google.com"],
    "instagram": ["instagram.com"],
}
# Чьи cookie сохраняются у аккаунта: как у расширения — у YouTube также google.com, иначе RotateCookies
# (app/google_rotation.py) не может продлевать __Secure-*PSIDTS и вход умирает за день-два.
COOKIE_DOMAINS = {"tiktok": ["tiktok.com"], "youtube": ["youtube.com", "google.com"], "instagram": ["instagram.com"]}
PRIMARY_DOMAIN = {"tiktok": "tiktok.com", "youtube": "youtube.com", "instagram": "instagram.com"}
REQUIRED = {"tiktok": ("sessionid",), "youtube": ("SID", "SAPISID"), "instagram": ("sessionid",)}

IDLE_SECONDS = 5 * 60
MAX_SECONDS = 20 * 60
LOCK_WAIT_SECONDS = 20
COOKIES_WAIT_SECONDS = 20
FRAME_WAIT_MAX = 5.0
SCREEN = "1366x900x24"
DISPLAYS = range(90, 100)
MAX_EVENTS = 60
EVENT_TYPES = {"mouse", "wheel", "press", "text", "nav", "back", "reload"}
FRAME = {"maxWidth": 1024, "maxHeight": 640, "quality": 55}  # владелец за медленным каналом: кадры лёгкие
_SCRIPT = Path(__file__).resolve().parents[1] / "node" / "browser-login.cjs"
_SECRET_ENV = ("BL_PROXY", "BL_CONFIG")
FINISHED = ("saved", "failed", "cancelled", "expired")

_registry_lock = threading.Lock()
_current: "LoginSession | None" = None
_last: dict[int, dict] = {}


class LoginBusy(RuntimeError):
    """Окно входа уже открыто (другой аккаунт) или Chromium занят."""


def _playwright_dir() -> Path:
    return settings.tiktok_vendor_root / "tiktok_uploader" / "tiktok-signature" / "node_modules" / "playwright-chromium"


# --------------------------------------------------------------------------- #
# Виртуальный экран
# --------------------------------------------------------------------------- #


class VirtualDisplay:
    """Свой Xvfb на свободном номере экрана (только локальный сокет). Останавливается только свой процесс."""

    def __init__(self, popen: Callable[..., Any] = subprocess.Popen, which: Callable[[str], str | None] = shutil.which,
                 socket_dir: Path = Path("/tmp/.X11-unix")) -> None:
        self._popen = popen
        self._which = which
        self._socket_dir = socket_dir
        self.proc: Any = None
        self.display = ""

    def start(self, wait_seconds: float = 5.0) -> str:
        binary = self._which("Xvfb")
        if not binary:
            return ""
        for number in DISPLAYS:
            socket = self._socket_dir / f"X{number}"
            if socket.exists() or Path(f"/tmp/.X{number}-lock").exists():
                continue
            proc = self._popen([binary, f":{number}", "-screen", "0", SCREEN, "-nolisten", "tcp"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            deadline = time.monotonic() + wait_seconds
            while time.monotonic() < deadline and proc.poll() is None and not socket.exists():
                time.sleep(0.1)
            if proc.poll() is None:
                self.proc, self.display = proc, f":{number}"
                return self.display
        return ""

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


# --------------------------------------------------------------------------- #
# Окно входа
# --------------------------------------------------------------------------- #


def _clean_event(event: Any) -> dict | None:
    """Только известные события и только нужные поля: в браузер не уходит ничего лишнего."""
    if not isinstance(event, dict) or event.get("t") not in EVENT_TYPES:
        return None
    kind = event["t"]
    out: dict[str, Any] = {"t": kind}
    if kind in ("mouse", "wheel"):
        for key in ("x", "y"):
            try:
                out[key] = max(0.0, min(1.0, float(event.get(key) or 0)))
            except (TypeError, ValueError):
                return None
    if kind == "mouse":
        if event.get("kind") not in ("down", "up", "move"):
            return None
        out["kind"] = event["kind"]
        out["button"] = event.get("button") if event.get("button") in ("left", "right", "middle") else "left"
    elif kind == "wheel":
        for key in ("dx", "dy"):
            try:
                out[key] = max(-2000.0, min(2000.0, float(event.get(key) or 0)))
            except (TypeError, ValueError):
                out[key] = 0.0
    elif kind == "press":
        out["key"] = str(event.get("key") or "")[:32]
    elif kind == "text":
        text = str(event.get("text") or "")
        if not text:
            return None
        out["text"] = text[:4000]
    elif kind == "nav":
        out["url"] = str(event.get("url") or "")[:500]
    return out


def _records(platform: str, items: list) -> list:
    from app.cookies import CookieRecord, dedupe_cookies

    domains = COOKIE_DOMAINS[platform]
    out = []
    for item in items or []:
        if not isinstance(item, dict) or not item.get("name") or not isinstance(item.get("value"), str):
            continue
        partition = item.get("partitionKey")
        if isinstance(partition, dict) and partition:
            continue
        domain = str(item.get("domain") or "")
        host = domain.lstrip(".").lower()
        if not any(host == d or host.endswith(f".{d}") for d in domains):
            continue
        expires = item.get("expires")
        out.append(CookieRecord(
            name=str(item["name"]), value=item["value"], domain=domain, path=str(item.get("path") or "/"),
            secure=bool(item.get("secure", True)), http_only=bool(item.get("httpOnly", False)),
            expires=int(expires) if isinstance(expires, (int, float)) and expires > 0 else None))
    return dedupe_cookies(out)


def logged_in(platform: str, records: list) -> bool:
    primary = PRIMARY_DOMAIN[platform]
    names = {
        c.name for c in records
        if c.value and c.value not in ("deleted", '""')
        and (c.domain.lstrip(".").lower() == primary or c.domain.lstrip(".").lower().endswith(f".{primary}"))
    }
    return all(name in names for name in REQUIRED[platform])


def _real_ua(user_agent: str) -> str:
    """UA, каким его видит площадка от этого Chromium в окне. Без окна — тот же, без «Headless»."""
    return (user_agent or "").replace("HeadlessChrome/", "Chrome/").strip()


class LoginSession:
    def __init__(self, store: Any, account_id: int, *, popen: Callable[..., Any] = subprocess.Popen,
                 display: VirtualDisplay | None = None, clock: Callable[[], float] = time.monotonic,
                 lock: Any = None) -> None:
        from app.browser_lock import BROWSER_LOCK

        self.store = store
        self.account_id = int(account_id)
        self._popen = popen
        self._display = display if display is not None else VirtualDisplay()
        self._clock = clock
        self._lock = lock if lock is not None else BROWSER_LOCK
        self._locked = False
        self._cond = threading.Condition()
        self._write_lock = threading.Lock()
        self._cleanup_lock = threading.Lock()
        self.proc: Any = None
        self.state = "starting"
        self.message = ""
        self.page: dict = {}
        self.platform = ""
        self.headless = False
        self.timezone = ""
        self.locale = ""
        self.started = clock()
        self.started_at = A.now_text()
        self.last_activity = clock()
        self._seq = 0
        self._frame: dict | None = None
        self._cookies: dict | None = None
        self._stderr_tail = ""

    # ---- запуск ------------------------------------------------------------

    def start(self, *, check_ip: bool = True, ip_getter: Any = None) -> dict:
        account = self.store.get_account(self.account_id)
        self.platform = account["platform"]
        if self.platform not in LOGIN_URLS:
            raise ValueError(f"вход в браузере сервиса: площадка {self.platform} не поддерживается")
        proxy = self.store.get_account_proxy_url(self.account_id)  # AccountProxyMissing — окно не открываем
        if check_ip:
            try:  # пояс браузера — по стране выхода прокси
                A.check_exit(self.store, self.account_id, getter=ip_getter)
            except Exception as exc:  # noqa: BLE001 - без проверки адреса вход всё равно возможен
                log.info("browser login: account=%s exit check skipped (%s)", self.account_id, type(exc).__name__)
        from app import session_keepalive as K

        row = K._session_row(self.store, self.account_id) or {}
        self.timezone = A.browser_timezone(row, K.timezone_id())
        self.locale = A.browser_locale(row)
        if not self._lock.acquire(timeout=LOCK_WAIT_SECONDS):
            raise LoginBusy("Chromium сервиса занят (рендер, заход аккаунта или сбор статистики) — попробуйте через "
                            "минуту")
        self._locked = True
        try:
            K.remove_profile(self.account_id)  # вход свежий: от прошлого входа в профиле ничего
            folder = K.profile_dir(self.account_id)
            folder.mkdir(parents=True, exist_ok=True)
            display = self._display.start()
            self.headless = not display
            env = {key: value for key, value in os.environ.items() if key not in _SECRET_ENV}
            if display:
                env["DISPLAY"] = display
            if proxy:
                env["BL_PROXY"] = proxy
            env["BL_CONFIG"] = json.dumps({
                "profileDir": str(folder), "url": LOGIN_URLS[self.platform], "locale": self.locale,
                "timezoneId": self.timezone, "viewport": dict(K.VIEWPORT), "headless": self.headless,
                "userAgent": A.ua_for_version(A.chromium_version()) if self.headless else "",
                "allowedHosts": ALLOWED_HOSTS[self.platform], "cookieDomains": COOKIE_DOMAINS[self.platform],
                "frame": FRAME,
            })
            self.proc = self._popen([settings.node_bin, str(_SCRIPT), str(_playwright_dir())],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, bufsize=1, env=env)
        except Exception:
            self._cleanup()
            raise
        for target, name in ((self._read_stdout, "out"), (self._read_stderr, "err"), (self._watch, "watch")):
            threading.Thread(target=target, name=f"browser-login-{name}", daemon=True).start()
        log.info("browser login: account=%s platform=%s started%s", self.account_id, self.platform,
                 " (headless)" if self.headless else "")
        return self.status()

    # ---- потоки ------------------------------------------------------------

    def _read_stdout(self) -> None:
        proc = self.proc
        for line in iter(proc.stdout.readline, ""):
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                self._on_event(event)
        with self._cond:
            if self.state not in FINISHED:
                tail = self._stderr_tail or "браузер закрылся"
                self.state, self.message = "failed", f"Окно входа закрылось: {tail}"
            self._cond.notify_all()
        self._cleanup()

    def _read_stderr(self) -> None:
        from app.proxy_config import mask_secrets

        for line in iter(self.proc.stderr.readline, ""):
            if line.strip():
                self._stderr_tail = mask_secrets(line.strip())[:200]

    def _on_event(self, event: dict) -> None:
        from app.proxy_config import mask_secrets

        kind = event.get("t")
        with self._cond:
            if kind == "frame" and isinstance(event.get("data"), str):
                self._seq += 1
                self._frame = {"seq": self._seq, "w": event.get("w"), "h": event.get("h"), "data": event["data"]}
            elif kind == "ready":
                if self.state == "starting":
                    self.state = "running"
            elif kind == "page":
                self.page = {"url": str(event.get("url") or "")[:300], "title": str(event.get("title") or "")[:120]}
            elif kind == "cookies":
                self._cookies = event
            elif kind == "error":
                self.message = mask_secrets(event.get("message") or "")[:300]
            self._cond.notify_all()

    def _watch(self) -> None:
        while True:
            time.sleep(2)
            if self.state in FINISHED:
                return
            now = self._clock()
            if now - self.started > MAX_SECONDS:
                self.cancel("expired", "Окно входа закрыто: прошло 20 минут")
                return
            if now - self.last_activity > IDLE_SECONDS:
                self.cancel("expired", "Окно входа закрыто: 5 минут без действий")
                return

    # ---- владелец ----------------------------------------------------------

    def _write(self, command: dict) -> None:
        proc = self.proc
        if proc is None or proc.poll() is not None:
            raise RuntimeError("окно входа уже закрыто")
        with self._write_lock:
            proc.stdin.write(json.dumps(command, ensure_ascii=False) + "\n")
            proc.stdin.flush()

    def frame(self, after: int = 0, wait: float = 2.0) -> dict:
        """Кадр новее ``after`` (долгий опрос до ``wait`` с). Нового нет — без картинки."""
        self.last_activity = self._clock()
        deadline = time.monotonic() + max(0.0, min(FRAME_WAIT_MAX, float(wait)))
        with self._cond:
            while (self._frame is None or self._frame["seq"] <= after) and self.state not in FINISHED:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self._cond.wait(left)
            frame = self._frame
            if frame and frame["seq"] > after:
                return {**frame, "state": self.state, "page": dict(self.page)}
            return {"seq": frame["seq"] if frame else 0, "state": self.state, "page": dict(self.page)}

    def send(self, events: list) -> int:
        if self.state != "running":
            raise RuntimeError("окно входа не открыто")
        clean = [e for e in (_clean_event(e) for e in (events or [])[:MAX_EVENTS]) if e]
        for event in clean:
            self._write(event)
        self.last_activity = self._clock()
        return len(clean)

    def finish(self) -> dict:
        """«Готово»: cookie и UA из окна в аккаунт. Входа ещё нет — отказ, окно остаётся."""
        if self.state != "running":
            raise RuntimeError("окно входа не открыто")
        self.last_activity = self._clock()
        with self._cond:
            self._cookies = None
        self._write({"t": "cookies"})
        deadline = time.monotonic() + COOKIES_WAIT_SECONDS
        with self._cond:
            while self._cookies is None and self.state not in FINISHED:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self._cond.wait(left)
            answer, self._cookies = self._cookies, None
        if answer is None:
            raise RuntimeError("браузер не отдал cookie — попробуйте ещё раз")
        records = _records(self.platform, answer.get("cookies") or [])
        if not logged_in(self.platform, records):
            return {"saved": False, "error": "Входа ещё нет: войдите на странице до конца (до ленты или профиля) и "
                                             "нажмите «Готово» ещё раз", **self.status()}
        user_agent = _real_ua(str(answer.get("userAgent") or "")) or A.service_browser_ua(self.store)
        with self._cond:
            self.state = "saving"
        account = self.store.save_browser_login(self.account_id, records, user_agent)
        A.remember_service_browser(self.store, user_agent, str(answer.get("version") or ""))
        from app import session_keepalive as K

        row = K._session_row(self.store, self.account_id) or {}
        K.seed_after_login(self.account_id, row.get("cookies_set_at") or "", user_agent, self.timezone, self.locale)
        log.info("browser login: account=%s saved cookies=%d", self.account_id, len(records))
        self._close("saved", "Вход сохранён")
        return {"saved": True, "account": account, **self.status()}

    def cancel(self, state: str = "cancelled", message: str = "Окно входа закрыто") -> dict:
        self._close(state, message)
        return self.status()

    def _close(self, state: str, message: str) -> None:
        with self._cond:
            if self.state in FINISHED:
                return
            self.state, self.message = state, message
            self._cond.notify_all()
        try:
            self._write({"t": "close"})
        except Exception:  # noqa: BLE001 - уже закрыт
            pass
        proc = self.proc
        if proc is not None:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
        self._cleanup()

    def _cleanup(self) -> None:
        with self._cleanup_lock:  # зовут и поток вывода (браузер закрылся), и «Готово»/«Отмена»
            proc = self.proc
            if proc is not None and proc.poll() is None:
                proc.terminate()  # только свой процесс
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
            self._display.stop()
            if self._locked:
                self._locked = False
                self._lock.release()
        _forget(self)

    def status(self) -> dict:
        left = max(0, int(MAX_SECONDS - (self._clock() - self.started)))
        return {"account_id": self.account_id, "platform": self.platform, "state": self.state,
                "message": self.message, "page": dict(self.page), "seq": self._seq, "started_at": self.started_at,
                "seconds_left": left, "headless": self.headless, "timezone": self.timezone, "locale": self.locale}


def _forget(session: LoginSession) -> None:
    global _current
    with _registry_lock:
        _last[session.account_id] = session.status()
        if _current is session:
            _current = None


# --------------------------------------------------------------------------- #
# Для API
# --------------------------------------------------------------------------- #


def start(store: Any, account_id: int, *, factory: Callable[..., LoginSession] | None = None, **kwargs: Any) -> dict:
    global _current
    with _registry_lock:
        if _current is not None and _current.state not in FINISHED:
            if _current.account_id == int(account_id):
                return _current.status()
            raise LoginBusy("Уже открыто окно входа в другой аккаунт — закройте его")
        session = (factory or LoginSession)(store, int(account_id))
        _current = session
    try:
        return session.start(**kwargs)
    except Exception:
        _forget(session)
        raise


def current(account_id: int) -> LoginSession | None:
    with _registry_lock:
        session = _current
    if session is not None and session.account_id == int(account_id) and session.state not in FINISHED:
        return session
    return None


def status(account_id: int) -> dict:
    session = current(account_id)
    if session is not None:
        return session.status()
    with _registry_lock:
        return dict(_last.get(int(account_id)) or {"account_id": int(account_id), "state": "idle"})


def stop_all() -> None:
    with _registry_lock:
        session = _current
    if session is not None:
        session.cancel("cancelled", "Сервис остановлен")
