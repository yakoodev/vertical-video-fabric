"""CDP-автопостинг в YouTube Studio, TikTok Studio и Instagram Reels с автологином (TOTP 2FA),
очисткой метаданных видео и паузой «нужен человек» при капче / незнакомом 2FA.

Работает поверх уже запущенного постоянного профиля браузера (fingerprint-chromium / Chrome / Edge)
через прямой CDP WebSocket — без драйвера Playwright и без флагов автоматизации.

Защита от теневого бана:
  * Очистка метаданных MP4 перед заливкой (ffmpeg -map_metadata -1 -c copy — убирает Lavf/теги);
  * Человекоподобный ввод текста (чанки с плавающими паузами) и естественные паузы между шагами;
  * При разлогине — однократный автологин (+ RFC 6238 TOTP 2FA, если задан секрет);
  * При капче / SMS / челлендже — НИКОГДА не пытается обходить защиту: сразу ставит задачу на
    паузу ``needs_human``, чтобы владелец прошёл проверку на живом экране VVF и нажал «Продолжить».
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import random
import re
import shutil
import struct
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import websockets


# --------------------------------------------------------------------------- #
# RFC 6238 TOTP 2FA (stdlib, без внешних зависимостей)
# --------------------------------------------------------------------------- #


def generate_totp(secret: str, for_time: int | None = None, step: int = 30, digits: int = 6) -> str:
    """Генерирует 6-значный TOTP-код по Base32-секрету (Google Authenticator / 2FA)."""
    cleaned = re.sub(r"[^A-Za-z2-7]", "", str(secret or "")).upper()
    if not cleaned:
        raise ValueError("Пустой TOTP-секрет")
    pad = (-len(cleaned)) % 8
    key = base64.b32decode(cleaned + ("=" * pad), casefold=True)
    ts = int(time.time()) if for_time is None else int(for_time)
    counter = ts // int(step)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code_int % (10**digits)).zfill(digits)


# --------------------------------------------------------------------------- #
# Очистка метаданных MP4 (убирает Lavf/FFmpeg-теги перед публикацией)
# --------------------------------------------------------------------------- #


def build_strip_metadata_cmd(src_path: str, dst_path: str, ffmpeg_bin: str = "ffmpeg") -> list[str]:
    return [
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        src_path,
        "-map",
        "0",
        "-map_metadata",
        "-1",
        "-fflags",
        "+bitexact",
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        dst_path,
    ]


def clean_video_copy(src_path: str) -> tuple[str, bool]:
    """Создаёт чистую копию видео без служебных метаданных (Lavf/encoder).
    Возвращает ``(path, is_temp_copy)``. При отсутствии ffmpeg безопасно возвращает исходник."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return src_path, False
    src = Path(src_path)
    if not src.is_file():
        return src_path, False
    suffix = src.suffix.lower() if src.suffix else ".mp4"
    if suffix not in {".mp4", ".mov", ".m4v"}:
        return src_path, False
    fd, tmp_name = tempfile.mkstemp(prefix="vvf_clean_", suffix=suffix)
    os.close(fd)
    cmd = build_strip_metadata_cmd(str(src), tmp_name, ffmpeg)
    try:
        creation = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90, creationflags=creation)
        if res.returncode == 0 and Path(tmp_name).is_file() and Path(tmp_name).stat().st_size > 1024:
            return tmp_name, True
    except Exception:
        pass
    try:
        Path(tmp_name).unlink(missing_ok=True)
    except Exception:
        pass
    return src_path, False


# --------------------------------------------------------------------------- #
# Детектор блокеров (капча / разлогин / 2FA) — для YouTube, TikTok, Instagram
# --------------------------------------------------------------------------- #


def detect_human_blocker(platform: str, url: str, body_text: str, has_captcha_dom: bool = False) -> str:
    """Возвращает человекопонятную причину паузы ``needs_human`` или None."""
    u = (url or "").lower()
    t = (body_text or "").lower()

    if has_captcha_dom or any(
        w in t
        for w in (
            "verify to continue",
            "drag the slider",
            "solve the puzzle",
            "подтвердите, что вы не робот",
            "пройдите проверку",
            "select all images",
            "unusual traffic",
            "security check",
            "captcha",
        )
    ):
        return "Площадка показала капчу или проверку безопасности — пройдите её на экране профиля и нажмите «Продолжить»"

    if platform == "youtube":
        if "accounts.google.com" in u or "/signin" in u:
            if any(w in t for w in ("2-step", "2-step verification", "двухэтапн", "enter code", "введите код", "verify it's you", "подтвердите, что это вы")):
                return "Google запросил подтверждение входа (2FA / код) — подтвердите вход на экране профиля и нажмите «Продолжить»"
            return "Сессия YouTube/Google разлогинена — войдите в аккаунт на экране профиля и нажмите «Продолжить»"
        if "verify it's you" in t or "подтвердите, что это вы" in t:
            return "YouTube запросил подтверждение личности — подтвердите на экране профиля и нажмите «Продолжить»"

    if platform == "tiktok":
        if "/login" in u or "log in to tiktok" in t or "войдите в tiktok" in t:
            return "Сессия TikTok разлогинена — войдите в аккаунт на экране профиля и нажмите «Продолжить»"
        if "2-step verification" in t or "verification code" in t or "код подтверждения" in t:
            return "TikTok запросил код подтверждения — введите его на экране профиля и нажмите «Продолжить»"

    if platform == "instagram":
        if "/accounts/login" in u or "/challenge/" in u or "/accounts/suspended" in u:
            if "/challenge/" in u or "suspicious" in t or "confirm it's you" in t or "подтвердите" in t:
                return "Instagram запросил проверку безопасности (challenge) — пройдите её на экране профиля и нажмите «Продолжить»"
            return "Сессия Instagram разлогинена — войдите в аккаунт на экране профиля и нажмите «Продолжить»"
        if any(w in t for w in ("two-factor authentication", "security code", "двухфакторная аутентификация", "введите 6-значный код")):
            return "Instagram запросил код 2FA — подтвердите вход на экране профиля и нажмите «Продолжить»"

    return ""


def is_login_wall(platform: str, url: str, body_text: str) -> bool:
    u = (url or "").lower()
    t = (body_text or "").lower()
    if platform == "youtube":
        return "accounts.google.com" in u or "/signin" in u
    if platform == "tiktok":
        return "/login" in u or "log in to tiktok" in t or "войдите в tiktok" in t
    if platform == "instagram":
        return "/accounts/login" in u or ("log in" in t and "sign up" in t and "password" in t)
    return False


async def human_delay(lo: float = 0.6, hi: float = 1.6) -> None:
    await asyncio.sleep(random.uniform(lo, hi))


# --------------------------------------------------------------------------- #
# Минимальный CDP-клиент (одна вкладка, без Playwright)
# --------------------------------------------------------------------------- #


class CdpTab:
    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self._id = 0

    async def call(self, method: str, params: dict[str, Any] | None = None, timeout: float = 20.0) -> dict[str, Any]:
        self._id += 1
        cid = self._id
        await self.ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            raw = await asyncio.wait_for(self.ws.recv(), timeout=max(0.5, deadline - time.monotonic()))
            msg = json.loads(raw)
            if msg.get("id") == cid:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method}: {msg['error']}")
                return msg.get("result") or {}
        raise TimeoutError(f"CDP {method} timeout")

    async def eval_js(self, expr: str, *, await_promise: bool = False, timeout: float = 15.0) -> Any:
        res = await self.call(
            "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": await_promise},
            timeout=timeout,
        )
        if "exceptionDetails" in res:
            raise RuntimeError(f"JS error: {res['exceptionDetails']}")
        return (res.get("result") or {}).get("value")

    async def eval_object_id(self, expr: str) -> str | None:
        res = await self.call("Runtime.evaluate", {"expression": expr, "returnByValue": False})
        return (res.get("result") or {}).get("objectId")

    async def set_file_input(self, js_find_input: str, file_path: str) -> bool:
        obj_id = await self.eval_object_id(js_find_input)
        if not obj_id:
            return False
        node = await self.call("DOM.describeNode", {"objectId": obj_id})
        backend_id = (node.get("node") or {}).get("backendNodeId")
        if not backend_id:
            return False
        await self.call("DOM.setFileInputFiles", {"backendNodeId": backend_id, "files": [file_path]})
        return True

    async def click_center_of(self, js_find_el: str) -> bool:
        pt = await self.eval_js(
            f"(() => {{ const el = ({js_find_el}); if (!el) return null; el.scrollIntoView({{block:'center'}}); "
            f"const r = el.getBoundingClientRect(); if (!r.width || !r.height) return null; "
            f"return {{x: r.left + r.width/2, y: r.top + r.height/2}}; }})()"
        )
        if not isinstance(pt, dict):
            return False
        x = float(pt["x"]) + random.uniform(-2.5, 2.5)
        y = float(pt["y"]) + random.uniform(-2.5, 2.5)
        await self.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none"})
        await asyncio.sleep(random.uniform(0.04, 0.12))
        await self.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
        await asyncio.sleep(random.uniform(0.03, 0.09))
        await self.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})
        return True

    async def type_into(self, js_find_el: str, text: str, *, clear: bool = True, human: bool = True) -> bool:
        ok = await self.click_center_of(js_find_el)
        if not ok:
            return False
        await asyncio.sleep(random.uniform(0.12, 0.25))
        if clear:
            await self.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "a", "code": "KeyA", "modifiers": 2, "windowsVirtualKeyCode": 65})
            await self.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "a", "code": "KeyA", "modifiers": 2, "windowsVirtualKeyCode": 65})
            await self.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Backspace", "code": "Backspace", "windowsVirtualKeyCode": 8})
            await self.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Backspace", "code": "Backspace", "windowsVirtualKeyCode": 8})
            await asyncio.sleep(random.uniform(0.08, 0.16))
        if text:
            if not human or len(text) > 400:
                await self.call("Input.insertText", {"text": text})
            else:
                idx = 0
                while idx < len(text):
                    step = random.randint(2, 6)
                    chunk = text[idx : idx + step]
                    await self.call("Input.insertText", {"text": chunk})
                    idx += step
                    await asyncio.sleep(random.uniform(0.035, 0.11))
        return True

    async def press_enter(self) -> None:
        await self.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13})
        await self.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13})

    async def probe_page(self) -> tuple[str, str, bool]:
        data = await self.eval_js(
            """(() => {
                const cap = !!document.querySelector(
                    'iframe[src*="recaptcha"], iframe[src*="captcha"], iframe[src*="hcaptcha"], ' +
                    '#captcha-verify-container, .captcha_verify_container, [id*="secsdk-captcha"], [class*="captcha"]'
                );
                return {
                    url: location.href || '',
                    text: (document.body && document.body.innerText ? document.body.innerText : '').slice(0, 2500),
                    cap,
                };
            })()"""
        )
        if not isinstance(data, dict):
            return "", "", False
        return str(data.get("url") or ""), str(data.get("text") or ""), bool(data.get("cap"))


# --------------------------------------------------------------------------- #
# Модель и менеджер задач публикации
# --------------------------------------------------------------------------- #


@dataclass
class PublishJob:
    job_id: str
    profile_id: int
    cdp_port: int
    platform: str  # youtube | tiktok | instagram
    video_path: str
    title: str = ""
    description: str = ""
    visibility: str = "public"
    draft_only: bool = True
    cleanup_video: bool = False
    strip_metadata: bool = True
    autologin: dict[str, str] | None = field(default=None, repr=False)
    autologin_attempted: bool = False
    status: str = "queued"
    step: str = "queued"
    human_reason: str = ""
    published_url: str = ""
    error: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    resume_event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    task: asyncio.Task[Any] | None = field(default=None, repr=False)

    def set_state(self, status: str, step: str = "", *, human_reason: str = "", error: str = "", published_url: str = "") -> None:
        self.status = status
        if step:
            self.step = step
        self.human_reason = human_reason
        if error:
            self.error = error
        if published_url:
            self.published_url = published_url
        self.updated_at = time.time()

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "profile_id": self.profile_id,
            "platform": self.platform,
            "video_name": Path(self.video_path).name,
            "title": self.title,
            "visibility": self.visibility,
            "draft_only": self.draft_only,
            "status": self.status,
            "step": self.step,
            "human_reason": self.human_reason,
            "published_url": self.published_url,
            "error": self.error,
            "created_at": round(self.created_at, 1),
            "updated_at": round(self.updated_at, 1),
        }


class PublishManager:
    def __init__(self) -> None:
        self.jobs: dict[str, PublishJob] = {}

    def list_jobs(self) -> list[dict[str, Any]]:
        return [j.to_dict() for j in sorted(self.jobs.values(), key=lambda x: x.created_at, reverse=True)[:50]]

    def get_job(self, job_id: str) -> PublishJob | None:
        return self.jobs.get(job_id)

    def start_job(
        self,
        *,
        profile_id: int,
        cdp_port: int,
        platform: str,
        video_path: str,
        title: str = "",
        description: str = "",
        visibility: str = "public",
        draft_only: bool = True,
        cleanup_video: bool = False,
        strip_metadata: bool = True,
        autologin: dict[str, str] | None = None,
    ) -> PublishJob:
        p = Path(video_path)
        if not p.is_file():
            raise FileNotFoundError(f"Видеофайл не найден на хосте: {video_path}")
        jid = uuid.uuid4().hex[:12]
        job = PublishJob(
            job_id=jid,
            profile_id=profile_id,
            cdp_port=cdp_port,
            platform=platform.lower(),
            video_path=str(p),
            title=title.strip(),
            description=description.strip(),
            visibility=(visibility or "public").lower(),
            draft_only=bool(draft_only),
            cleanup_video=bool(cleanup_video),
            strip_metadata=bool(strip_metadata),
            autologin=dict(autologin) if isinstance(autologin, dict) else None,
        )
        self.jobs[jid] = job
        job.task = asyncio.create_task(self._run(job))
        return job

    def resume(self, job_id: str) -> PublishJob:
        job = self.jobs.get(job_id)
        if not job:
            raise KeyError(f"Задача {job_id} не найдена")
        job.resume_event.set()
        return job

    def cancel(self, job_id: str) -> PublishJob:
        job = self.jobs.get(job_id)
        if not job:
            raise KeyError(f"Задача {job_id} не найдена")
        job.cancel_event.set()
        job.resume_event.set()
        if job.status in ("queued", "running", "needs_human"):
            job.set_state("cancelled", "cancelled")
        return job

    async def _check_cancelled(self, job: PublishJob) -> None:
        if job.cancel_event.is_set():
            raise asyncio.CancelledError("Отменено пользователем")

    async def _attempt_autologin(self, job: PublishJob, tab: CdpTab) -> bool:
        """Однократный автологин + TOTP 2FA при разлогине. При капче или неизвестной проверке сразу уступает человеку."""
        creds = job.autologin or {}
        login = str(creds.get("login") or "").strip()
        password = str(creds.get("password") or "")
        totp_secret = str(creds.get("totp_secret") or "").strip()
        if not login or not password or job.autologin_attempted:
            return False
        job.autologin_attempted = True
        job.set_state("running", "autologin")

        try:
            if job.platform == "youtube":
                email_sel = """document.querySelector('input[type="email"], input[name="identifier"]')"""
                if await tab.eval_js(f"!!({email_sel})"):
                    await tab.type_into(email_sel, login, clear=True, human=True)
                    await human_delay(0.4, 0.9)
                    await tab.click_center_of("document.querySelector('#identifierNext button, #identifierNext')")
                    await human_delay(2.5, 4.0)
                url, text, has_cap = await tab.probe_page()
                if has_cap:
                    return False
                pass_sel = """document.querySelector('input[type="password"][name="Passwd"], input[type="password"]')"""
                for _ in range(10):
                    if await tab.eval_js(f"!!({pass_sel})"):
                        break
                    await asyncio.sleep(0.7)
                if await tab.eval_js(f"!!({pass_sel})"):
                    await tab.type_into(pass_sel, password, clear=True, human=True)
                    await human_delay(0.4, 0.9)
                    await tab.click_center_of("document.querySelector('#passwordNext button, #passwordNext')")
                    await human_delay(3.0, 4.5)
                if totp_secret:
                    totp_sel = """document.querySelector('input[name="totpPin"], input[id="totpPin"], input[type="tel"][autocomplete="one-time-code"]')"""
                    for _ in range(6):
                        if await tab.eval_js(f"!!({totp_sel})"):
                            code = generate_totp(totp_secret)
                            await tab.type_into(totp_sel, code, clear=True, human=True)
                            await human_delay(0.4, 0.8)
                            await tab.click_center_of("document.querySelector('#totpNext button, #totpNext')")
                            await human_delay(3.5, 5.0)
                            break
                        await asyncio.sleep(0.7)
                url, text, has_cap = await tab.probe_page()
                return not detect_human_blocker("youtube", url, text, has_cap)

            if job.platform == "tiktok":
                url, _, has_cap = await tab.probe_page()
                if has_cap:
                    return False
                if "/login/phone-or-email/email" not in url.lower():
                    await tab.call("Page.navigate", {"url": "https://www.tiktok.com/login/phone-or-email/email"})
                    await human_delay(2.5, 4.0)
                user_sel = """document.querySelector('input[name="username"], input[type="text"]')"""
                pass_sel = """document.querySelector('input[type="password"]')"""
                if await tab.eval_js(f"!!({user_sel}) && !!({pass_sel})"):
                    await tab.type_into(user_sel, login, clear=True, human=True)
                    await human_delay(0.4, 0.8)
                    await tab.type_into(pass_sel, password, clear=True, human=True)
                    await human_delay(0.5, 1.0)
                    await tab.click_center_of("""document.querySelector('button[type="submit"], button[data-e2e="login-button"]')""")
                    await human_delay(3.5, 5.0)
                url, text, has_cap = await tab.probe_page()
                if has_cap:
                    return False
                if totp_secret:
                    otp_sel = """document.querySelector('input[placeholder*="code" i], input[autocomplete="one-time-code"]')"""
                    if await tab.eval_js(f"!!({otp_sel})"):
                        await tab.type_into(otp_sel, generate_totp(totp_secret), clear=True, human=True)
                        await tab.press_enter()
                        await human_delay(3.0, 4.5)
                url, text, has_cap = await tab.probe_page()
                return not detect_human_blocker("tiktok", url, text, has_cap)

            if job.platform == "instagram":
                user_sel = """document.querySelector('input[name="username"]')"""
                pass_sel = """document.querySelector('input[name="password"]')"""
                if await tab.eval_js(f"!!({user_sel}) && !!({pass_sel})"):
                    await tab.type_into(user_sel, login, clear=True, human=True)
                    await human_delay(0.4, 0.8)
                    await tab.type_into(pass_sel, password, clear=True, human=True)
                    await human_delay(0.5, 1.0)
                    await tab.click_center_of("""document.querySelector('button[type="submit"]')""")
                    await human_delay(4.0, 5.5)
                url, text, has_cap = await tab.probe_page()
                if has_cap:
                    return False
                if totp_secret:
                    code_sel = """document.querySelector('input[name="verificationCode"]')"""
                    for _ in range(5):
                        if await tab.eval_js(f"!!({code_sel})"):
                            await tab.type_into(code_sel, generate_totp(totp_secret), clear=True, human=True)
                            await human_delay(0.4, 0.8)
                            await tab.click_center_of("""document.querySelector('button[type="button"], button[type="submit"]')""")
                            await human_delay(3.5, 5.0)
                            break
                        await asyncio.sleep(0.7)
                await tab.click_center_of(
                    """Array.from(document.querySelectorAll('button, div[role="button"]')).find(b => /^(Not now|Не сейчас)$/i.test((b.innerText||'').trim()))"""
                )
                await human_delay(1.0, 1.8)
                url, text, has_cap = await tab.probe_page()
                return not detect_human_blocker("instagram", url, text, has_cap)
        except Exception:
            return False
        return False

    async def _pause_if_blocked(self, job: PublishJob, tab: CdpTab) -> None:
        while True:
            await self._check_cancelled(job)
            url, text, has_cap = await tab.probe_page()
            reason = detect_human_blocker(job.platform, url, text, has_cap)
            if not reason:
                return
            if not has_cap and is_login_wall(job.platform, url, text) and job.autologin and not job.autologin_attempted:
                ok = await self._attempt_autologin(job, tab)
                if ok:
                    return
                url, text, has_cap = await tab.probe_page()
                reason = detect_human_blocker(job.platform, url, text, has_cap)
                if not reason:
                    return
            job.resume_event.clear()
            job.set_state("needs_human", job.step, human_reason=reason)
            await job.resume_event.wait()
            await self._check_cancelled(job)
            job.set_state("running", job.step)
            await asyncio.sleep(1.2)

    async def _open_tab(self, cdp_port: int) -> str:
        async with httpx.AsyncClient(timeout=5.0) as cl:
            r = await cl.get(f"http://127.0.0.1:{cdp_port}/json/list")
            r.raise_for_status()
            pages = [t for t in r.json() if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
            if pages:
                return pages[0]["webSocketDebuggerUrl"]
            r2 = await cl.put(f"http://127.0.0.1:{cdp_port}/json/new?about:blank")
            if r2.status_code >= 400:
                r2 = await cl.get(f"http://127.0.0.1:{cdp_port}/json/new?about:blank")
            r2.raise_for_status()
            return r2.json()["webSocketDebuggerUrl"]

    async def _run(self, job: PublishJob) -> None:
        upload_path = job.video_path
        cleaned_tmp = False
        try:
            if job.strip_metadata:
                job.set_state("running", "cleaning_metadata")
                upload_path, cleaned_tmp = await asyncio.to_thread(clean_video_copy, job.video_path)
            job.set_state("running", "connecting")
            ws_url = await self._open_tab(job.cdp_port)
            async with websockets.connect(ws_url, max_size=16_000_000, open_timeout=10) as ws:
                tab = CdpTab(ws)
                await tab.call("Page.enable")
                await tab.call("DOM.enable")
                await tab.call("Runtime.enable")
                if job.platform == "youtube":
                    await self._publish_youtube(job, tab, upload_path)
                elif job.platform == "tiktok":
                    await self._publish_tiktok(job, tab, upload_path)
                elif job.platform == "instagram":
                    await self._publish_instagram(job, tab, upload_path)
                else:
                    raise ValueError(f"Платформа не поддерживается: {job.platform}")
        except asyncio.CancelledError:
            job.set_state("cancelled", "cancelled")
        except Exception as exc:
            job.set_state("failed", job.step, error=str(exc)[:400])
        finally:
            if cleaned_tmp and upload_path != job.video_path:
                try:
                    Path(upload_path).unlink(missing_ok=True)
                except Exception:
                    pass
            if job.cleanup_video:
                try:
                    Path(job.video_path).unlink(missing_ok=True)
                except Exception:
                    pass

    async def _publish_youtube(self, job: PublishJob, tab: CdpTab, upload_path: str) -> None:
        job.set_state("running", "open_studio")
        await tab.call("Page.navigate", {"url": "https://studio.youtube.com/"})
        await human_delay(3.0, 4.5)
        await self._pause_if_blocked(job, tab)

        cur_url, _, _ = await tab.probe_page()
        if "studio.youtube.com" not in cur_url.lower():
            await tab.call("Page.navigate", {"url": "https://studio.youtube.com/"})
            await human_delay(3.0, 4.0)
            await self._pause_if_blocked(job, tab)

        job.set_state("running", "open_upload_dialog")
        js_find_file = """document.querySelector('input[type="file"][name="Filedata"]') || document.querySelector('input[type="file"]')"""
        if not await tab.eval_js(f"!!({js_find_file})"):
            await tab.click_center_of("document.querySelector('#upload-icon, ytcp-button#create-icon, #create-icon')")
            await human_delay(0.8, 1.4)
            await tab.click_center_of("""document.querySelector('#text-item-0, tp-yt-paper-item[test-id="upload-beta"]')""")
            await human_delay(1.2, 2.0)
        await self._pause_if_blocked(job, tab)

        uploaded = False
        for _ in range(18):
            await self._check_cancelled(job)
            if await tab.set_file_input(js_find_file, upload_path):
                uploaded = True
                break
            await asyncio.sleep(1.0)
        if not uploaded:
            raise RuntimeError("Не найдено поле загрузки видео в YouTube Studio (откройте экран профиля и проверьте вход)")

        job.set_state("running", "filling_meta")
        for _ in range(30):
            await self._check_cancelled(job)
            if await tab.eval_js("""document.querySelectorAll('#textbox[contenteditable="true"]').length >= 1"""):
                break
            await asyncio.sleep(1.0)

        if job.title:
            await tab.type_into("""document.querySelectorAll('#textbox[contenteditable="true"]')[0]""", job.title[:100], human=True)
            await human_delay(0.4, 0.9)
        if job.description:
            await tab.type_into("""document.querySelectorAll('#textbox[contenteditable="true"]')[1]""", job.description[:4900], human=True)
            await human_delay(0.4, 0.9)

        await tab.click_center_of("""document.querySelector('tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_NOT_MFK"]')""")
        await human_delay(0.4, 0.8)

        for _ in range(3):
            await self._check_cancelled(job)
            await tab.click_center_of("document.querySelector('#next-button')")
            await human_delay(0.9, 1.6)

        vis_map = {"public": "PUBLIC", "unlisted": "UNLISTED", "private": "PRIVATE"}
        vis_name = vis_map.get(job.visibility, "PUBLIC")
        await tab.click_center_of(f"""document.querySelector('tp-yt-paper-radio-button[name="{vis_name}"]')""")
        await human_delay(0.5, 1.0)

        link = await tab.eval_js(
            """(() => { const a = document.querySelector('a.style-scope.ytcp-video-info[href*="youtu"]'); return a ? a.href : ''; })()"""
        ) or ""

        if job.draft_only:
            job.set_state("done", "draft_ready", published_url=str(link))
            return

        job.set_state("running", "publishing")
        await tab.click_center_of("document.querySelector('#done-button')")
        await human_delay(3.5, 5.5)
        await self._pause_if_blocked(job, tab)
        job.set_state("done", "published", published_url=str(link))

    async def _publish_tiktok(self, job: PublishJob, tab: CdpTab, upload_path: str) -> None:
        job.set_state("running", "open_studio")
        await tab.call("Page.navigate", {"url": "https://www.tiktok.com/tiktokstudio/upload"})
        await human_delay(3.5, 5.0)
        await self._pause_if_blocked(job, tab)

        cur_url, _, _ = await tab.probe_page()
        if "tiktokstudio/upload" not in cur_url.lower():
            await tab.call("Page.navigate", {"url": "https://www.tiktok.com/tiktokstudio/upload"})
            await human_delay(3.0, 4.5)
            await self._pause_if_blocked(job, tab)

        job.set_state("running", "uploading")
        js_find_file = """document.querySelector('input[type="file"][accept*="video"]') || document.querySelector('input[type="file"]')"""
        uploaded = False
        for _ in range(20):
            await self._check_cancelled(job)
            await self._pause_if_blocked(job, tab)
            if await tab.set_file_input(js_find_file, upload_path):
                uploaded = True
                break
            await asyncio.sleep(1.0)
        if not uploaded:
            raise RuntimeError("Не найдено поле загрузки видео в TikTok Studio (проверьте вход на экране профиля)")

        job.set_state("running", "filling_meta")
        caption_sel = """document.querySelector('.public-DraftEditor-content[contenteditable="true"], div[contenteditable="true"][role="combobox"], div[contenteditable="true"]')"""
        for _ in range(35):
            await self._check_cancelled(job)
            await self._pause_if_blocked(job, tab)
            if await tab.eval_js(f"!!({caption_sel})"):
                break
            await asyncio.sleep(1.0)

        full_caption = "\n".join(x for x in (job.title, job.description) if x).strip()[:2200]
        if full_caption:
            await tab.type_into(caption_sel, full_caption, clear=True, human=True)
            await human_delay(0.7, 1.3)

        if job.draft_only:
            job.set_state("done", "draft_ready")
            return

        job.set_state("running", "publishing")
        post_sel = (
            """document.querySelector('button[data-e2e="post_video_button"]') || """
            """Array.from(document.querySelectorAll('button')).find(b => /^(Post|Опубликовать)$/i.test((b.innerText||'').trim()))"""
        )
        for _ in range(40):
            await self._check_cancelled(job)
            ready = await tab.eval_js(
                f"(() => {{ const b = ({post_sel}); return !!(b && !b.disabled && b.getAttribute('aria-disabled') !== 'true'); }})()"
            )
            if ready:
                break
            await asyncio.sleep(1.5)
        clicked = await tab.click_center_of(post_sel)
        if not clicked:
            raise RuntimeError("Кнопка публикации TikTok не найдена — проверьте экран профиля")
        await human_delay(4.0, 6.0)
        await self._pause_if_blocked(job, tab)
        job.set_state("done", "published")

    async def _publish_instagram(self, job: PublishJob, tab: CdpTab, upload_path: str) -> None:
        job.set_state("running", "open_studio")
        await tab.call("Page.navigate", {"url": "https://www.instagram.com/"})
        await human_delay(3.5, 5.0)
        await self._pause_if_blocked(job, tab)

        for label in ("Not now", "Не сейчас", "Decline optional cookies", "Отклонить необязательные файлы cookie"):
            await tab.click_center_of(
                f"Array.from(document.querySelectorAll('button')).find(b => (b.innerText||'').trim().toLowerCase() === '{label.lower()}')"
            )

        job.set_state("running", "open_upload_dialog")
        create_sel = (
            """document.querySelector('svg[aria-label="New post"], svg[aria-label="Новая публикация"], svg[aria-label="Create"], svg[aria-label="Создать"]')?.closest('a, button, div[role="button"]') || """
            """Array.from(document.querySelectorAll('a, div[role="button"], span')).find(e => /^(Create|Создать)$/i.test((e.innerText||'').trim()))?.closest('a, button, div[role="button"]')"""
        )
        await tab.click_center_of(create_sel)
        await human_delay(1.2, 2.0)
        await tab.click_center_of(
            """Array.from(document.querySelectorAll('a, button, div[role="menuitem"], span')).find(e => /^(Post|Публикация)$/i.test((e.innerText||'').trim()))"""
        )
        await human_delay(1.0, 1.8)
        await self._pause_if_blocked(job, tab)

        job.set_state("running", "uploading")
        js_find_file = """document.querySelector('input[type="file"][accept*="video"]') || document.querySelector('input[type="file"]')"""
        uploaded = False
        for _ in range(20):
            await self._check_cancelled(job)
            await self._pause_if_blocked(job, tab)
            if await tab.set_file_input(js_find_file, upload_path):
                uploaded = True
                break
            await asyncio.sleep(1.0)
        if not uploaded:
            raise RuntimeError("Не найдено поле загрузки видео в Instagram (откройте экран профиля и проверьте вход)")

        await human_delay(2.5, 4.0)
        await tab.click_center_of(
            "Array.from(document.querySelectorAll('button')).find(b => /^(OK|ОК)$/i.test((b.innerText||'').trim()))"
        )
        await human_delay(0.7, 1.2)

        crop_btn = """document.querySelector('svg[aria-label="Select crop"], svg[aria-label="Выбрать обрезку"]')?.closest('button')"""
        if await tab.click_center_of(crop_btn):
            await human_delay(0.5, 0.9)
            await tab.click_center_of(
                """Array.from(document.querySelectorAll('button, div[role="button"], span')).find(e => /^(Original|Оригинал|9:16)$/i.test((e.innerText||'').trim()))"""
            )
            await human_delay(0.5, 0.9)

        next_sel = """Array.from(document.querySelectorAll('div[role="dialog"] button, div[role="dialog"] div[role="button"]')).find(b => /^(Next|Далее)$/i.test((b.innerText||'').trim()))"""
        for _ in range(2):
            await self._check_cancelled(job)
            await tab.click_center_of(next_sel)
            await human_delay(1.4, 2.2)

        job.set_state("running", "filling_meta")
        caption_sel = (
            """document.querySelector('div[role="dialog"] div[aria-label*="caption" i][contenteditable="true"], """
            """div[role="dialog"] div[aria-label*="подпис" i][contenteditable="true"], """
            """div[role="dialog"] div[contenteditable="true"][role="textbox"]')"""
        )
        for _ in range(15):
            if await tab.eval_js(f"!!({caption_sel})"):
                break
            await asyncio.sleep(0.8)

        full_caption = "\n".join(x for x in (job.title, job.description) if x).strip()[:2200]
        if full_caption:
            await tab.type_into(caption_sel, full_caption, clear=True, human=True)
            await human_delay(0.8, 1.4)

        if job.draft_only:
            job.set_state("done", "draft_ready")
            return

        job.set_state("running", "publishing")
        share_sel = """Array.from(document.querySelectorAll('div[role="dialog"] button, div[role="dialog"] div[role="button"]')).find(b => /^(Share|Поделиться)$/i.test((b.innerText||'').trim()))"""
        clicked = await tab.click_center_of(share_sel)
        if not clicked:
            raise RuntimeError("Кнопка «Поделиться» в Instagram не найдена — проверьте экран профиля")

        for _ in range(22):
            await self._check_cancelled(job)
            done_flag = await tab.eval_js(
                "(() => { const t = (document.body.innerText||'').toLowerCase(); return t.includes('reel has been shared') || t.includes('post shared') || t.includes('опубликована') || t.includes('опубликован'); })()"
            )
            if done_flag:
                break
            await asyncio.sleep(2.0)
        await self._pause_if_blocked(job, tab)
        job.set_state("done", "published")
