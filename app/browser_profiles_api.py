"""REST + WebSocket API браузерных профилей для VVF (app/browser_profiles.py)."""

import asyncio
from typing import Any, Callable, Literal

import websockets
from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from app.auth import resolve_user_from_tokens, token_is_valid
from app.browser_profiles import (
    BrowserProfileStore,
    daemon_base_url,
    daemon_delete,
    daemon_get,
    daemon_get_health,
    daemon_post,
    daemon_stage_file,
    daemon_token,
)
from app.settings import settings


class ProfileCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    account_id: int | None = None
    browser: Literal["auto", "fingerprint-chromium", "chrome", "edge", "firefox"] = "auto"
    cdp_port: int | None = Field(default=None, ge=1024, le=65535)
    proxy_mode: Literal["service", "custom", "direct"] = "service"
    proxy_url: str = ""
    fingerprint_seed: int | None = Field(default=None, ge=1)
    timezone: str = ""
    locale: str = "ru-RU"
    headless: bool = True
    notes: str = ""
    strict_ip_guard: bool = True
    daily_publish_limit: int = Field(default=6, ge=0, le=100)
    jitter_minutes: int = Field(default=10, ge=0, le=120)
    warmup_interval_hours: int = Field(default=24, ge=0, le=168)
    auto_switch_method: bool = False


class ProfilePatch(BaseModel):
    name: str | None = None
    account_id: int | None = None
    browser: Literal["auto", "fingerprint-chromium", "chrome", "edge", "firefox"] | None = None
    cdp_port: int | None = Field(default=None, ge=1024, le=65535)
    proxy_mode: Literal["service", "custom", "direct"] | None = None
    proxy_url: str | None = None
    fingerprint_seed: int | None = Field(default=None, ge=1)
    timezone: str | None = None
    locale: str | None = None
    headless: bool | None = None
    notes: str | None = None
    strict_ip_guard: bool | None = None
    autologin_enabled: bool | None = None
    daily_publish_limit: int | None = Field(default=None, ge=0, le=100)
    jitter_minutes: int | None = Field(default=None, ge=0, le=120)
    warmup_interval_hours: int | None = Field(default=None, ge=0, le=168)


class ProfileConfirmIpBody(BaseModel):
    exit_ip: str = ""
    exit_country: str = ""


class ProfileCredentialsBody(BaseModel):
    login: str | None = None
    password: str | None = None
    totp_secret: str | None = None
    enabled: bool | None = None
    clear: bool = False


class ProfileStartBody(BaseModel):
    start_url: str = "about:blank"
    verify_proxy: bool = True
    headless: bool | None = None


class ProfileWarmupBody(BaseModel):
    urls: list[str] = Field(default_factory=list)
    dwell_sec: float = Field(default=3.0, ge=1.0, le=15.0)


class ProfilePublishBody(BaseModel):
    platform: Literal["youtube", "tiktok", "instagram"]
    variant_id: int | None = None
    clip_id: int | None = None
    host_path: str = ""
    title: str = ""
    description: str = ""
    visibility: Literal["public", "unlisted", "private"] = "public"
    draft_only: bool = True


def _err(exc: Exception) -> HTTPException:
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail=str(exc).strip("'\""))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=502, detail=str(exc))


def build_browser_profiles_router(auth_dep: Any, get_store: Callable[[], Any]) -> APIRouter:
    router = APIRouter(tags=["BrowserProfiles"])

    def _pstore() -> BrowserProfileStore:
        return BrowserProfileStore(get_store())

    @router.get("/api/browser-profiles", summary="List browser profiles with live host daemon status")
    async def api_list_profiles(_auth: auth_dep):
        ps = _pstore()
        items = ps.list_profiles()
        health = await daemon_get_health()
        running_map = health.get("running") or {}
        for p in items:
            rt = running_map.get(str(p["id"]))
            p["running"] = bool(rt and rt.get("running"))
            p["runtime"] = rt
        return {
            "daemon": {
                "ok": bool(health.get("ok")),
                "error": health.get("error", ""),
                "url": daemon_base_url(),
                "browsers": health.get("browsers") or {},
            },
            "profiles": items,
        }

    @router.post("/api/browser-profiles", summary="Create a persistent browser profile")
    async def api_create_profile(body: ProfileCreate, _auth: auth_dep):
        try:
            return _pstore().create_profile(**body.model_dump())
        except Exception as exc:
            raise _err(exc) from exc

    @router.patch("/api/browser-profiles/{profile_id}", summary="Update browser profile settings")
    async def api_update_profile(profile_id: int, body: ProfilePatch, _auth: auth_dep):
        try:
            return _pstore().update_profile(profile_id, **body.model_dump(exclude_unset=True))
        except Exception as exc:
            raise _err(exc) from exc

    @router.delete("/api/browser-profiles/{profile_id}", summary="Delete browser profile")
    async def api_delete_profile(profile_id: int, wipe_data: bool = Query(default=False), _auth: auth_dep = None):
        ps = _pstore()
        try:
            ps.get_profile(profile_id)
        except Exception as exc:
            raise _err(exc) from exc
        try:
            if wipe_data:
                await daemon_delete(f"/profiles/{profile_id}/data")
            else:
                await daemon_post(f"/profiles/{profile_id}/stop")
        except Exception:
            pass
        ps.delete_profile(profile_id)
        return {"ok": True, "deleted": profile_id}

    @router.post("/api/browser-profiles/{profile_id}/confirm-ip", summary="Confirm or reset pinned exit IP for IP-Guard")
    async def api_confirm_ip(profile_id: int, body: ProfileConfirmIpBody | None = None, _auth: auth_dep = None):
        ps = _pstore()
        opts = body or ProfileConfirmIpBody()
        try:
            return ps.confirm_exit_ip(profile_id, opts.exit_ip, opts.exit_country)
        except Exception as exc:
            raise _err(exc) from exc

    @router.put("/api/browser-profiles/{profile_id}/credentials", summary="Configure encrypted autologin & TOTP 2FA secret")
    async def api_set_credentials(profile_id: int, body: ProfileCredentialsBody, _auth: auth_dep):
        ps = _pstore()
        try:
            return ps.set_credentials(
                profile_id,
                login=body.login,
                password=body.password,
                totp_secret=body.totp_secret,
                enabled=body.enabled,
                clear=body.clear,
            )
        except Exception as exc:
            raise _err(exc) from exc

    @router.post("/api/browser-profiles/{profile_id}/start", summary="Launch browser profile on its CDP port via host daemon")
    async def api_start_profile(profile_id: int, body: ProfileStartBody | None = None, _auth: auth_dep = None):
        ps = _pstore()
        opts = body or ProfileStartBody()
        try:
            prof = ps.get_profile(profile_id)
            proxy_url = ps.resolve_proxy_url(profile_id)
        except Exception as exc:
            raise _err(exc) from exc
        try:
            res = await daemon_post(
                f"/profiles/{profile_id}/start",
                {
                    "browser": prof["browser"],
                    "cdp_port": prof["cdp_port"],
                    "proxy_url": proxy_url,
                    "fingerprint_seed": prof["fingerprint_seed"],
                    "timezone": prof["timezone"],
                    "locale": prof["locale"],
                    "headless": prof["headless"] if opts.headless is None else opts.headless,
                    "verify_proxy": opts.verify_proxy,
                    "start_url": opts.start_url,
                    "strict_ip_guard": prof["strict_ip_guard"],
                    "pinned_exit_ip": prof.get("pinned_exit_ip") or "",
                    "pinned_exit_country": prof.get("pinned_exit_country") or "",
                },
                timeout=45.0,
            )
            if res.get("exit_ip"):
                ps.record_exit(profile_id, res.get("exit_ip", ""), res.get("exit_country", ""), res.get("exit_tz", ""))
            return {**ps.get_profile(profile_id), "running": True, "runtime": res}
        except Exception as exc:
            raise _err(exc) from exc

    @router.post("/api/browser-profiles/{profile_id}/stop", summary="Stop running browser profile")
    async def api_stop_profile(profile_id: int, _auth: auth_dep):
        ps = _pstore()
        try:
            ps.get_profile(profile_id)
            res = await daemon_post(f"/profiles/{profile_id}/stop", timeout=20.0)
            return {**ps.get_profile(profile_id), "running": False, "runtime": res}
        except Exception as exc:
            raise _err(exc) from exc

    @router.post("/api/browser-profiles/{profile_id}/warmup", summary="Warm up browser profile cookies/history")
    async def api_warmup_profile(profile_id: int, body: ProfileWarmupBody | None = None, _auth: auth_dep = None):
        ps = _pstore()
        opts = body or ProfileWarmupBody()
        try:
            ps.get_profile(profile_id)
            res = await daemon_post(
                f"/profiles/{profile_id}/warmup",
                {"urls": opts.urls, "dwell_sec": opts.dwell_sec},
                timeout=120.0,
            )
            ps.record_warmup(profile_id)
            return {**res, "profile": ps.get_profile(profile_id)}
        except Exception as exc:
            raise _err(exc) from exc

    @router.post("/api/browser-profiles/{profile_id}/publish", summary="Publish video via CDP browser profile with human-in-the-loop pause")
    async def api_publish_profile(profile_id: int, body: ProfilePublishBody, _auth: auth_dep):
        from pathlib import Path

        store = get_store()
        ps = _pstore()
        try:
            prof = ps.get_profile(profile_id)
            proxy_url = ps.resolve_proxy_url(profile_id)
        except Exception as exc:
            raise _err(exc) from exc

        # 1. Определяем источник видео (вариант ленты / клип / путь на Windows-хосте)
        source_kind = "host_path"
        source_id = ""
        video_name = ""
        host_video_path = ""
        cleanup_video = False

        try:
            if body.variant_id is not None:
                row = store.db.query_one("SELECT id, file_path, original_name FROM feed_variants WHERE id = ?", (int(body.variant_id),))
                if not row or not row["file_path"]:
                    raise KeyError(f"Вариант ленты #{body.variant_id} не найден")
                source_kind = "feed_variant"
                source_id = str(body.variant_id)
                video_name = row["original_name"] or Path(row["file_path"]).name
                host_video_path = await daemon_stage_file(row["file_path"], video_name)
                cleanup_video = True
            elif body.clip_id is not None:
                clip = store.get_clip(int(body.clip_id))
                fp = clip.get("file_path") or clip.get("output_path") or ""
                if not fp:
                    raise ValueError(f"У клипа #{body.clip_id} нет готового файла")
                source_kind = "clip"
                source_id = str(body.clip_id)
                video_name = Path(fp).name
                host_video_path = await daemon_stage_file(fp, video_name)
                cleanup_video = True
            elif body.host_path.strip():
                host_video_path = body.host_path.strip()
                video_name = Path(host_video_path).name
            else:
                raise ValueError("Укажите variant_id, clip_id или host_path")
        except Exception as exc:
            raise _err(exc) from exc

        if not body.draft_only:
            try:
                ps.check_daily_limit(profile_id)
            except Exception as exc:
                raise _err(exc) from exc

        # 2. Автозапуск профиля, если ещё не запущен (с проверкой прокси / kill-switch + IP-Guard)
        try:
            st = await daemon_post(
                f"/profiles/{profile_id}/start",
                {
                    "browser": prof["browser"],
                    "cdp_port": prof["cdp_port"],
                    "proxy_url": proxy_url,
                    "fingerprint_seed": prof["fingerprint_seed"],
                    "timezone": prof["timezone"],
                    "locale": prof["locale"],
                    "headless": prof["headless"],
                    "verify_proxy": True,
                    "strict_ip_guard": prof["strict_ip_guard"],
                    "pinned_exit_ip": prof.get("pinned_exit_ip") or "",
                    "pinned_exit_country": prof.get("pinned_exit_country") or "",
                },
                timeout=45.0,
            )
            if st.get("exit_ip"):
                ps.record_exit(profile_id, st.get("exit_ip", ""), st.get("exit_country", ""), st.get("exit_tz", ""))

            res = await daemon_post(
                f"/profiles/{profile_id}/publish",
                {
                    "platform": body.platform,
                    "video_path": host_video_path,
                    "title": body.title,
                    "description": body.description,
                    "visibility": body.visibility,
                    "draft_only": body.draft_only,
                    "cleanup_video": cleanup_video,
                    "strip_metadata": True,
                    "autologin": ps.resolve_autologin(profile_id),
                },
                timeout=30.0,
            )
            rjob = res["job"]
            saved = ps.create_publish_job(
                profile_id=profile_id,
                daemon_job_id=rjob["job_id"],
                platform=body.platform,
                source_kind=source_kind,
                source_id=source_id,
                video_name=video_name,
                title=body.title,
                description=body.description,
                visibility=body.visibility,
                draft_only=body.draft_only,
                status=rjob.get("status", "queued"),
                step=rjob.get("step", "queued"),
            )
            return {"ok": True, "job": saved}
        except Exception as exc:
            raise _err(exc) from exc

    @router.get("/api/browser-profiles/publish-jobs", summary="List browser-profile publish jobs synced with host daemon")
    async def api_list_publish_jobs(_auth: auth_dep):
        ps = _pstore()
        jobs = ps.list_publish_jobs(limit=30)
        remote_map: dict[str, dict[str, Any]] = {}
        try:
            rj = await daemon_get("/publish-jobs", timeout=5.0)
            remote_map = {str(j["job_id"]): j for j in rj.get("jobs") or []}
        except Exception:
            pass
        synced: list[dict[str, Any]] = []
        for j in jobs:
            rem = remote_map.get(j["daemon_job_id"])
            if rem and j["status"] in ("queued", "running", "needs_human"):
                updated, newly_human = ps.sync_publish_job(j["id"], rem)
                if newly_human:
                    try:
                        from app import notify_tg

                        if hasattr(notify_tg, "send_text"):
                            await asyncio.to_thread(
                                notify_tg.send_text,
                                get_store(),
                                f"⚠️ Профиль #{updated['profile_id']} ({updated['platform']}): {updated['human_reason']}\n"
                                f"Открой экран: https://video.d.yakoo.dev/settings?tab=accounts",
                            )
                    except Exception:
                        pass
                synced.append(updated)
            else:
                synced.append(j)
        return {"jobs": synced}

    @router.post("/api/browser-profiles/publish-jobs/{job_id}/resume", summary="Resume a paused needs_human publish job")
    async def api_resume_publish_job(job_id: int, _auth: auth_dep):
        ps = _pstore()
        try:
            j = ps.get_publish_job(job_id)
            res = await daemon_post(f"/publish-jobs/{j['daemon_job_id']}/resume", timeout=15.0)
            updated, _ = ps.sync_publish_job(job_id, res.get("job") or {"status": "running"})
            return {"ok": True, "job": updated}
        except Exception as exc:
            raise _err(exc) from exc

    @router.post("/api/browser-profiles/publish-jobs/{job_id}/cancel", summary="Cancel a publish job")
    async def api_cancel_publish_job(job_id: int, _auth: auth_dep):
        ps = _pstore()
        try:
            j = ps.get_publish_job(job_id)
            try:
                res = await daemon_post(f"/publish-jobs/{j['daemon_job_id']}/cancel", timeout=15.0)
                rem = res.get("job") or {"status": "cancelled", "step": "cancelled"}
            except Exception:
                rem = {"status": "cancelled", "step": "cancelled"}
            updated, _ = ps.sync_publish_job(job_id, rem)
            return {"ok": True, "job": updated}
        except Exception as exc:
            raise _err(exc) from exc

    @router.websocket("/api/browser-profiles/{profile_id}/screen")
    async def ws_profile_screen(websocket: WebSocket, profile_id: int, token: str = Query(default="")):
        cookie_tok = websocket.cookies.get(settings.auth_cookie_name)
        auth_hdr = websocket.headers.get("authorization", "")
        bearer_tok = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
        user_ctx = resolve_user_from_tokens(bearer_tok or token, cookie_tok, get_store())
        if user_ctx is None and not (token_is_valid(cookie_tok) or token_is_valid(bearer_tok) or token_is_valid(token)):
            await websocket.close(code=4401)
            return
        if user_ctx is not None and user_ctx.is_scoped:
            try:
                _pstore().get_profile(profile_id)
            except KeyError:
                await websocket.close(code=4403)
                return

        await websocket.accept()
        base = daemon_base_url().replace("https://", "wss://").replace("http://", "ws://")
        dtok = daemon_token()
        upstream = f"{base}/profiles/{profile_id}/screen?token={dtok}"
        try:
            async with websockets.connect(upstream, max_size=16_000_000, open_timeout=10) as up:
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
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            try:
                await websocket.close()
            except Exception:
                pass

    return router
