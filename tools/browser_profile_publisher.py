"""CDP-автопостинг в YouTube Studio и TikTok Studio через постоянный профиль браузера.

Работает напрямую поверх CDP (websockets) без Playwright-драйвера и без флага automation:
  * загружает файл через DOM.setFileInputFiles (без системного диалога ОС);
  * заполняет заголовок, описание, видимость и «Не для детей»;
  * при обнаружении окна входа, 2FA или капчи НЕ падает, а ставит задачу на паузу `needs_human`:
    вкладка остаётся открытой, владелец открывает экран профиля в VVF, проходит шаг руками и жмёт «Продолжить»;
  * режим `draft_only=True` загружает и заполняет ролик, но останавливается перед финальной кнопкой публикации.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import websockets


# --------------------------------------------------------------------------- #
# Детектор блокировок (логин / 2FA / капча) — чистые функции (покрыты тестами)
# --------------------------------------------------------------------------- #

YOUTUBE_LOGIN_RE = re.compile(r"accounts\.google\.com|youtube\.com/signin|ServiceLogin|challenge", re.I)
TIKTOK_LOGIN_RE = re.compile(r"tiktok\.com/(login|signup)|verify\.tiktok", re.I)
CAPTCHA_TEXT_RE = re.compile(
    r"verify to continue|drag the slider|confirm it['’]s you|подтвердите,\s*что\s*это\s*вы|пройдите проверку|captcha|recaptcha|puzzle",
    re.I,
)


def detect_human_blocker(platform: str, url: str, body_text: str, has_captcha_dom: bool = False) -> str:
    """Возвращает причину паузы `needs_human`, либо пустую строку, если путь свободен."""
    u = url or ""
    txt = (body_text or "")[:3000]
    if platform == "youtube":
        if YOUTUBE_LOGIN_RE.search(u):
            return "Требуется вход в Google / 2FA — откройте экран профиля, войдите и нажмите «Продолжить»"
        if has_captcha_dom or CAPTCHA_TEXT_RE.search(txt):
            return "Google запросил подтверждение / капчу — пройдите на экране профиля и нажмите «Продолжить»"
    elif platform == "tiktok":
        if TIKTOK_LOGIN_RE.search(u):
            return "Требуется вход в TikTok — откройте экран профиля, войдите и нажмите «Продолжить»"
        if has_captcha_dom or CAPTCHA_TEXT_RE.search(txt):
            return "Вылезла капча TikTok — пройдите её на экране профиля и нажмите «Продолжить»"
    return ""


# --------------------------------------------------------------------------- #
# CDP-сессия одной вкладки
# --------------------------------------------------------------------------- #


class CdpTab:
    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self._id = 1

    async def call(self, method: str, params: dict[str, Any] | None = None, timeout: float = 20.0) -> dict[str, Any]:
        cid = self._id
        self._id += 1
        await self.ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            rem = max(0.5, deadline - time.monotonic())
            raw = await asyncio.wait_for(self.ws.recv(), timeout=rem)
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
        x, y = float(pt["x"]), float(pt["y"])
        await self.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none"})
        await self.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
        await self.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})
        return True

    async def type_into(self, js_find_el: str, text: str, *, clear: bool = True) -> bool:
        ok = await self.click_center_of(js_find_el)
        if not ok:
            return False
        await asyncio.sleep(0.15)
        if clear:
            await self.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "a", "code": "KeyA", "modifiers": 2, "windowsVirtualKeyCode": 65})
            await self.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "a", "code": "KeyA", "modifiers": 2, "windowsVirtualKeyCode": 65})
            await self.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Backspace", "code": "Backspace", "windowsVirtualKeyCode": 8})
            await self.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Backspace", "code": "Backspace", "windowsVirtualKeyCode": 8})
            await asyncio.sleep(0.1)
        if text:
            await self.call("Input.insertText", {"text": text})
        return True

    async def probe_page(self) -> tuple[str, str, bool]:
        data = await self.eval_js(
            """(() => {
                const cap = !!document.querySelector(
                    'iframe[src*="recaptcha"], iframe[src*="captcha"], #captcha-verify-container, .captcha_verify_container, [id*="secsdk-captcha"]'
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
    platform: str  # youtube | tiktok
    video_path: str
    title: str = ""
    description: str = ""
    visibility: str = "public"  # public | unlisted | private
    draft_only: bool = True
    cleanup_video: bool = False
    status: str = "queued"  # queued | running | needs_human | done | failed | cancelled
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

    async def _pause_if_blocked(self, job: PublishJob, tab: CdpTab) -> None:
        while True:
            await self._check_cancelled(job)
            url, body, has_cap = await tab.probe_page()
            reason = detect_human_blocker(job.platform, url, body, has_cap)
            if not reason:
                return
            job.resume_event.clear()
            job.set_state("needs_human", job.step, human_reason=reason)
            await job.resume_event.wait()
            await self._check_cancelled(job)
            job.set_state("running", job.step, human_reason="")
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
        try:
            job.set_state("running", "connecting")
            ws_url = await self._open_tab(job.cdp_port)
            async with websockets.connect(ws_url, max_size=16_000_000, open_timeout=10) as ws:
                tab = CdpTab(ws)
                await tab.call("Page.enable")
                await tab.call("DOM.enable")
                await tab.call("Runtime.enable")
                if job.platform == "youtube":
                    await self._publish_youtube(job, tab)
                elif job.platform == "tiktok":
                    await self._publish_tiktok(job, tab)
                else:
                    raise ValueError(f"Платформа не поддерживается: {job.platform}")
        except asyncio.CancelledError:
            job.set_state("cancelled", "cancelled")
        except Exception as exc:
            job.set_state("failed", job.step, error=str(exc)[:400])
        finally:
            if job.cleanup_video:
                try:
                    Path(job.video_path).unlink(missing_ok=True)
                except Exception:
                    pass

    async def _publish_youtube(self, job: PublishJob, tab: CdpTab) -> None:
        job.set_state("running", "open_studio")
        await tab.call("Page.navigate", {"url": "https://studio.youtube.com/"})
        await asyncio.sleep(3.5)
        await self._pause_if_blocked(job, tab)

        job.set_state("running", "open_upload_dialog")
        # Открываем диалог загрузки в YouTube Studio (кнопка «Создать» → «Добавить видео» или прямой значок загрузки)
        js_find_file = "document.querySelector('input[type=\"file\"][name=\"Filedata\"]') || document.querySelector('input[type=\"file\"]')"
        if not await tab.eval_js(f"!!({js_find_file})"):
            await tab.click_center_of("document.querySelector('#upload-icon, ytcp-button#create-icon, #create-icon')")
            await asyncio.sleep(1.0)
            await tab.click_center_of("document.querySelector('#text-item-0, tp-yt-paper-item[test-id=\"upload-beta\"]')")
            await asyncio.sleep(1.5)
        await self._pause_if_blocked(job, tab)

        # Ждём появления input[type=file] до 15 с
        uploaded = False
        for _ in range(15):
            await self._check_cancelled(job)
            if await tab.set_file_input(js_find_file, job.video_path):
                uploaded = True
                break
            await asyncio.sleep(1.0)
        if not uploaded:
            raise RuntimeError("Не найдено поле загрузки видео в YouTube Studio (откройте экран профиля и проверьте вход)")

        job.set_state("running", "filling_meta")
        # Ждём открытия формы деталей (ytcp-uploads-dialog / #textbox)
        for _ in range(25):
            await self._check_cancelled(job)
            if await tab.eval_js("document.querySelectorAll('#textbox[contenteditable=\"true\"]').length >= 1"):
                break
            await asyncio.sleep(1.0)

        if job.title:
            await tab.type_into("document.querySelectorAll('#textbox[contenteditable=\"true\"]')[0]", job.title[:100])
            await asyncio.sleep(0.4)
        if job.description:
            await tab.type_into("document.querySelectorAll('#textbox[contenteditable=\"true\"]')[1]", job.description[:4900])
            await asyncio.sleep(0.4)

        # «Видео не для детей»
        await tab.click_center_of("document.querySelector('tp-yt-paper-radio-button[name=\"VIDEO_MADE_FOR_KIDS_NOT_MFK\"]')")
        await asyncio.sleep(0.4)

        # Переходим по шагам (Далее ×3) до вкладки «Доступ»
        for _ in range(3):
            await self._check_cancelled(job)
            await tab.click_center_of("document.querySelector('#next-button')")
            await asyncio.sleep(1.0)

        vis_map = {"public": "PUBLIC", "unlisted": "UNLISTED", "private": "PRIVATE"}
        vis_name = vis_map.get(job.visibility, "PUBLIC")
        await tab.click_center_of(f"document.querySelector('tp-yt-paper-radio-button[name=\"{vis_name}\"]')")
        await asyncio.sleep(0.5)

        link = await tab.eval_js(
            "(() => { const a = document.querySelector('a.style-scope.ytcp-video-info[href*=\"youtu\"]'); return a ? a.href : ''; })()"
        ) or ""

        if job.draft_only:
            job.set_state("done", "draft_ready", published_url=str(link))
            return

        job.set_state("running", "publishing")
        await tab.click_center_of("document.querySelector('#done-button')")
        await asyncio.sleep(4.0)
        await self._pause_if_blocked(job, tab)
        job.set_state("done", "published", published_url=str(link))

    async def _publish_tiktok(self, job: PublishJob, tab: CdpTab) -> None:
        job.set_state("running", "open_studio")
        await tab.call("Page.navigate", {"url": "https://www.tiktok.com/tiktokstudio/upload"})
        await asyncio.sleep(4.0)
        await self._pause_if_blocked(job, tab)

        job.set_state("running", "uploading")
        js_find_file = "document.querySelector('input[type=\"file\"][accept*=\"video\"]') || document.querySelector('input[type=\"file\"]')"
        uploaded = False
        for _ in range(20):
            await self._check_cancelled(job)
            await self._pause_if_blocked(job, tab)
            if await tab.set_file_input(js_find_file, job.video_path):
                uploaded = True
                break
            await asyncio.sleep(1.0)
        if not uploaded:
            raise RuntimeError("Не найдено поле загрузки видео в TikTok Studio (проверьте вход на экране профиля)")

        job.set_state("running", "filling_meta")
        caption_sel = "document.querySelector('.public-DraftEditor-content[contenteditable=\"true\"], div[contenteditable=\"true\"][role=\"combobox\"], div[contenteditable=\"true\"]')"
        for _ in range(30):
            await self._check_cancelled(job)
            await self._pause_if_blocked(job, tab)
            if await tab.eval_js(f"!!({caption_sel})"):
                break
            await asyncio.sleep(1.0)

        full_caption = "\n".join(x for x in (job.title, job.description) if x).strip()[:2200]
        if full_caption:
            await tab.type_into(caption_sel, full_caption, clear=True)
            await asyncio.sleep(0.6)

        if job.draft_only:
            job.set_state("done", "draft_ready")
            return

        job.set_state("running", "publishing")
        post_sel = (
            "document.querySelector('button[data-e2e=\"post_video_button\"]') || "
            "Array.from(document.querySelectorAll('button')).find(b => /^(Post|Опубликовать)$/i.test((b.innerText||'').trim()))"
        )
        clicked = await tab.click_center_of(post_sel)
        if not clicked:
            raise RuntimeError("Кнопка публикации TikTok не найдена — проверьте экран профиля")
        await asyncio.sleep(4.0)
        await self._pause_if_blocked(job, tab)
        job.set_state("done", "published")
