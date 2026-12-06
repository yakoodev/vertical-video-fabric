"""Сбор аналитики TikTok Studio (разбор и хранение — ``app/tiktok_studio.py``).

Что собираем: ролики TikTok, выложенные сервисом (``job_targets``, аккаунт известен), и выложенные руками
(``project_publications`` со ссылкой ``/@ник/video/<id>``: аккаунт сервиса — по нику). Ник аккаунта сервис
узнаёт сам один раз (страница TikTok Studio) и хранит в ``accounts.handle``.

TikTok не любит пачки страниц из headless-браузера с одного адреса, а каждый заход Studio — это ещё один вход в аккаунт
(docs/research/owl-web-upload.md: нули совы начались, когда сборщик стал ходить в аккаунт), поэтому:

* за проход — **один аккаунт** (``MAX_ACCOUNTS_PER_RUN``), остальные ждут следующего; одна сессия браузера на аккаунт,
  ролики по одному с паузой (``TIKTOK_STUDIO_PAUSE_SECONDS``), не больше ``TIKTOK_STUDIO_MAX_PER_RUN`` за сессию;
* аккаунт — не чаще раза в ``account_interval_hours`` (по умолчанию 12 ч, ``TIKTOK_STUDIO_ACCOUNT_HOURS``, настройка
  ``tiktok_studio_pace``) ± 25 %; вручную (кнопка владельца) — без этого ожидания, но тоже по одному аккаунту;
* «хрупкий аккаунт — не собирать» (``accounts.studio_skip``) — не ходим никогда; вход вылетел (``needs_reauth`` /
  ``captcha``) — фоном не ходим, ждём нового входа; без своего прокси и без разрешения — не ходим;
* браузер — постоянный профиль аккаунта (тот же, что у захода и входа в браузере сервиса, ``app/session_keepalive.py``),
  его пояс, язык и UA; ``TIKTOK_STUDIO_PROFILE=0`` — прежний чистый контекст. Удачная сессия Studio считается заходом:
  плановый заход браузера сдвигается, а не идёт следом, состояние входа — «живой»;
* ролик моложе ``FRESH_DAYS`` — раз в сутки, до ``MAX_AGE_DAYS`` — раз в неделю, старше — не собираем;
* фон (``StatsCollector`` в ``app/platform_stats.py``) запускает проход не чаще раза в ``RUN_GAP_HOURS``,
  в своём потоке: сбой или долгий проход Studio не задерживает сбор публичных чисел.
"""

from __future__ import annotations

import json
import os
import random
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from app import tiktok_studio as S
from app.settings import settings

FRESH_DAYS = 30
MAX_AGE_DAYS = 90
FRESH_GAP_HOURS = 20  # «раз в сутки» с запасом: проход не уползает каждый день на час позже
OLD_GAP_HOURS = 7 * 24
MANUAL_GAP_MINUTES = 30  # вручную по одному ролику — не чаще
RUN_GAP_HOURS = 1.0
HANDLE_RETRY_HOURS = 24
NODE_TIMEOUT_BASE = 120
NODE_TIMEOUT_PER_VIDEO = 60
MAX_ACCOUNTS_PER_RUN = 1
ACCOUNT_JITTER = 0.25
PACE_KEY = "tiktok_studio_pace"

_SCRIPT = Path(__file__).resolve().parents[1] / "node" / "tiktok-studio.cjs"
_SECRET_ENV = ("TT_STUDIO_PROXY", "TT_STUDIO_COOKIES", "TT_STUDIO_UA", "TT_STUDIO_PROFILE", "TT_STUDIO_CONFIG")

_run_lock = threading.Lock()
_status: dict[str, Any] = {"running": False, "started_at": None, "finished_at": None, "last": None}
_handle_tries: dict[int, float] = {}


def enabled() -> bool:
    return os.getenv("TIKTOK_STUDIO_STATS", "1").strip().lower() not in ("0", "false", "no", "off")


def _env_number(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


def max_per_run() -> int:
    return max(1, int(_env_number("TIKTOK_STUDIO_MAX_PER_RUN", 15)))


def pause_seconds() -> float:
    return max(0.0, _env_number("TIKTOK_STUDIO_PAUSE_SECONDS", 8))


def pace(store: Any) -> dict:
    """Как часто Studio ходит в один аккаунт: своя настройка сервиса, иначе ``TIKTOK_STUDIO_ACCOUNT_HOURS`` (12)."""
    default = max(2.0, min(168.0, _env_number("TIKTOK_STUDIO_ACCOUNT_HOURS", 12)))
    try:
        saved = store.get_app_setting_value(PACE_KEY, {}) or {}
    except Exception:  # noqa: BLE001 - нет базы — по умолчанию
        saved = {}
    hours = saved.get("account_interval_hours") if isinstance(saved, dict) else None
    return {"account_interval_hours": float(hours) if isinstance(hours, (int, float)) else default,
            "jitter": ACCOUNT_JITTER, "max_accounts_per_run": MAX_ACCOUNTS_PER_RUN}


def save_pace(store: Any, patch: dict) -> dict:
    hours = patch.get("account_interval_hours")
    if hours is not None:
        try:
            hours = float(hours)
        except (TypeError, ValueError):
            raise ValueError("account_interval_hours: число") from None
        if not 2 <= hours <= 168:
            raise ValueError("account_interval_hours: от 2 до 168")
        store.set_app_setting(PACE_KEY, {"account_interval_hours": hours})
    return pace(store)


def _now_text() -> str:
    return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")


def _parse_time(text: Any) -> datetime | None:
    text = str(text or "").strip().replace("T", " ")
    for fmt, size in (("%Y-%m-%d %H:%M:%S", 19), ("%Y-%m-%d", 10)):
        try:
            return datetime.strptime(text[:size], fmt)
        except ValueError:
            continue
    return None


# --------------------------------------------------------------------------- #
# Что собирать
# --------------------------------------------------------------------------- #


def tiktok_accounts(store: Any) -> dict[int, dict]:
    """Подключённые аккаунты TikTok: id → {id, label, handle, studio_skip, studio_at, studio_next_at, session_state}."""
    rows = store.db.query_all(
        "SELECT id, label, handle, studio_skip, studio_at, studio_next_at, session_state FROM accounts "
        "WHERE platform = 'tiktok' AND deleted_at IS NULL ORDER BY id"
    )
    return {int(r["id"]): {"id": int(r["id"]), "label": r["label"], "handle": S.normalize_handle(r["handle"]),
                           "studio_skip": bool(r["studio_skip"]), "studio_at": r["studio_at"],
                           "studio_next_at": r["studio_next_at"], "session_state": r["session_state"] or ""}
            for r in rows}


def account_turn(store: Any, acc: dict, *, force: bool, now: datetime | None = None) -> str:
    """Можно ли сейчас в Studio этим аккаунтом: пусто — можно, иначе причина «почему нет»."""
    from app.account_session import AccountProxyMissing

    now = now or datetime.utcnow()
    if acc.get("studio_skip"):
        return "хрупкий аккаунт — Studio не собирается"
    if not force:
        if acc.get("session_state") in ("needs_reauth", "captcha"):
            return "вход вылетел — ждём нового входа"
        planned = _parse_time(acc.get("studio_next_at"))
        if planned and planned > now:
            return f"не раньше {planned.strftime('%Y-%m-%d %H:%M')} UTC"
    try:
        store.get_account_proxy_url(int(acc["id"]))
    except AccountProxyMissing as exc:
        return str(exc)
    return ""


def _mark_turn(store: Any, account_id: int, rng: random.Random | None = None) -> None:
    """Аккаунт был в Studio: следующий раз — через интервал ± разброс (заходы не по часам)."""
    now = datetime.utcnow()
    hours = pace(store)["account_interval_hours"] * (rng or random).uniform(1 - ACCOUNT_JITTER, 1 + ACCOUNT_JITTER)
    store.db.execute("UPDATE accounts SET studio_at = ?, studio_next_at = ? WHERE id = ?",
                     (now.strftime("%Y-%m-%d %H:%M:%S"), (now + timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S"),
                      int(account_id)))


def account_for_handle(accounts: dict[int, dict], handle: str, account_text: str = "") -> int | None:
    """Аккаунт сервиса ручной публикации: по нику из ссылки, иначе по подписи «аккаунт» (ник или название)."""
    handle = S.normalize_handle(handle)
    for acc in accounts.values():
        if handle and acc["handle"] == handle:
            return acc["id"]
    text = S.normalize_handle(account_text)
    if not handle and text:
        for acc in accounts.values():
            if text in (acc["handle"], S.normalize_handle(acc["label"])):
                return acc["id"]
    return None


def candidates(store: Any, accounts: dict[int, dict] | None = None) -> tuple[list[dict], int]:
    """Ролики TikTok, по которым можно сходить в Studio, и сколько ручных публикаций без аккаунта сервиса."""
    accounts = tiktok_accounts(store) if accounts is None else accounts
    out = []
    for row in store.db.query_all(
        """SELECT jt.id, jt.account_id, jt.remote_url, jt.remote_id, jt.finished_at FROM job_targets jt
           WHERE jt.platform = 'tiktok' AND jt.status = 'succeeded' AND jt.remote_url != '' ORDER BY jt.id"""
    ):
        video = S.video_id_of(row["remote_url"])
        if video and int(row["account_id"]) in accounts:
            out.append({"kind": "service", "ref": int(row["id"]), "account_id": int(row["account_id"]),
                        "video_id": video, "published_at": row["finished_at"]})
    unmapped = 0
    for row in store.db.query_all(
        """SELECT id, url, account, published_at, created_at FROM project_publications
           WHERE platform = 'tiktok' AND url != '' ORDER BY id"""
    ):
        video = S.video_id_of(row["url"])
        if not video:
            continue
        account_id = account_for_handle(accounts, S.handle_of(row["url"]), row["account"] or "")
        if account_id is None:
            unmapped += 1
            continue
        out.append({"kind": "manual", "ref": int(row["id"]), "account_id": account_id, "video_id": video,
                    "published_at": row["published_at"] or row["created_at"]})
    return out, unmapped


def due(items: list[dict], attempts: dict[tuple[str, int], str], *, force: bool = False,
        now: datetime | None = None) -> list[dict]:
    """Кому пора: свежие — раз в сутки, до MAX_AGE_DAYS — раз в неделю, старше — нет (вручную — всем,
    но не чаще MANUAL_GAP_MINUTES). Сначала ни разу не собранные, потом самые свежие."""
    now = now or datetime.utcnow()
    out = []
    for item in items:
        published = _parse_time(item.get("published_at"))
        age_days = (now - published).total_seconds() / 86400 if published else 0.0
        last = _parse_time(attempts.get((item["kind"], item["ref"])))
        if force:
            gap = timedelta(minutes=MANUAL_GAP_MINUTES)
        elif age_days < FRESH_DAYS:
            gap = timedelta(hours=FRESH_GAP_HOURS)
        elif age_days < MAX_AGE_DAYS:
            gap = timedelta(hours=OLD_GAP_HOURS)
        else:
            continue
        if last is None or now - last >= gap:
            out.append({**item, "age_days": round(age_days, 1), "never": last is None})
    out.sort(key=lambda i: (not i["never"], i["age_days"]))
    return out


# --------------------------------------------------------------------------- #
# Браузер
# --------------------------------------------------------------------------- #


def playwright_cookies(cookies: list) -> list[dict]:
    """CookieRecord аккаунта → формат ``context.addCookies`` Playwright (только домены TikTok)."""
    out = []
    for cookie in cookies or []:
        domain = (cookie.domain or ".tiktok.com").strip()
        if "tiktok" not in domain:
            continue
        item = {"name": cookie.name, "value": cookie.value, "domain": domain, "path": cookie.path or "/",
                "secure": bool(cookie.secure), "httpOnly": bool(cookie.http_only)}
        if cookie.expires and int(cookie.expires) > 0:
            item["expires"] = int(cookie.expires)
        out.append(item)
    return out


def _playwright_dir() -> Path:
    return settings.tiktok_vendor_root / "tiktok_uploader" / "tiktok-signature" / "node_modules" / "playwright-chromium"


def run_session(store: Any, account_id: int, video_ids: list[str],
                runner: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> dict:
    """Одна сессия браузера аккаунта: ``{"handle", "login_required", "videos": {id: {...}}}``.
    Cookie, прокси и user agent — окружением процесса, в аргументах только id роликов."""
    from app import session_keepalive as K

    with K.account_slot(int(account_id)):
        return _run_session_locked(store, account_id, video_ids, runner=runner)


def _run_session_locked(store: Any, account_id: int, video_ids: list[str],
                        runner: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> dict:
    from app.proxy_config import mask_secrets

    from app.browser_lock import BROWSER_LOCK

    from app import session_keepalive as K

    stored = store.get_account_cookies(int(account_id))
    proxy = store.get_account_proxy_url(int(account_id))  # без разрешённого адреса — AccountProxyMissing, не идём
    env = {key: value for key, value in os.environ.items() if key not in _SECRET_ENV}
    env["TT_STUDIO_COOKIES"] = json.dumps(playwright_cookies(stored))
    if proxy:
        env["TT_STUDIO_PROXY"] = proxy
    row = K._session_row(store, int(account_id)) or {"id": int(account_id)}
    if use_profile():
        # Тот же профиль, пояс, язык и UA, что у захода браузера и входа в браузере сервиса.
        folder, seed, reseed, user_agent = K.profile_for(store, row)
        env["TT_STUDIO_PROFILE"] = str(folder)
        env["TT_STUDIO_CONFIG"] = json.dumps({"reseed": reseed, "viewport": seed.get("viewport") or K.VIEWPORT,
                                              "locale": seed.get("locale") or K.LOCALE,
                                              "timezoneId": seed.get("timezone_id") or K.timezone_id()})
    else:
        from app.account_session import browser_user_agent

        user_agent = browser_user_agent(store, row, legacy=settings.tiktok_user_agent or "")
    if user_agent:
        env["TT_STUDIO_UA"] = user_agent
    env["TT_STUDIO_PAUSE_MS"] = str(int(pause_seconds() * 1000))
    timeout = NODE_TIMEOUT_BASE + NODE_TIMEOUT_PER_VIDEO * len(video_ids)
    try:
        # Один Chromium на сервис (app/browser_lock.py). В очередь тяжёлых задач проход не встаёт: он длинный
        # (до 15 роликов с паузами), рендеры его не ждут.
        with BROWSER_LOCK:
            proc = runner([settings.node_bin, str(_SCRIPT), str(_playwright_dir()), ",".join(video_ids)],
                          text=True, capture_output=True, timeout=timeout, check=False, env=env)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"TikTok Studio не ответил за {timeout} с") from None
    except OSError as exc:
        raise RuntimeError(f"node не запустился: {exc}") from None
    data = _last_json(proc.stdout)
    if proc.returncode != 0:
        _save_cookies(store, int(account_id), stored, data)  # сбой посреди прохода: ротации не теряем
        tail = [line for line in (proc.stderr or "").splitlines() if line.strip()][-1:]
        raise RuntimeError(mask_secrets(" ".join(tail) or f"код {proc.returncode}")[:300])
    if data is None:
        raise RuntimeError("скрипт TikTok Studio вернул не JSON")
    _save_cookies(store, int(account_id), stored, data)
    if data.get("login_required"):
        try:  # то же состояние входа и одно сообщение владельцу, что у браузера аккаунта (app/session_health.py)
            from app import session_health

            session_health.record(store, int(account_id), "needs_reauth", "TikTok Studio перекинул на вход",
                                  source="tiktok-studio")
        except Exception:  # noqa: BLE001
            pass
    data.setdefault("videos", {})
    return data


def use_profile() -> bool:
    return os.getenv("TIKTOK_STUDIO_PROFILE", "1").strip().lower() not in ("0", "false", "no", "off")


def _last_json(stdout: str | None) -> dict | None:
    try:
        data = json.loads((stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None
    return data if isinstance(data, dict) else None


def _save_cookies(store: Any, account_id: int, stored: list, data: dict | None) -> list[str]:
    """Cookie контекста Studio — обратно аккаунту (app/session_cookies.py). Studio перекинул на вход — не пишем:
    гостевые cookie живой вход не заменят. Из ответа cookie убираются в любом случае."""
    from app.session_cookies import save_rotated

    if not isinstance(data, dict):
        return []
    fresh = data.pop("cookies", None)
    if data.get("login_required") or not isinstance(fresh, list):
        return []
    return save_rotated(store, account_id, "tiktok", stored, fresh, source="tiktok-studio")


def _save_handle(store: Any, account_id: int, handle: str) -> None:
    handle = S.normalize_handle(handle)
    if handle:
        store.db.execute("UPDATE accounts SET handle = ? WHERE id = ? AND handle != ?", (handle, int(account_id), handle))


LOGIN_ERROR = "TikTok просит войти заново: обновите cookie аккаунта"


# --------------------------------------------------------------------------- #
# Проход
# --------------------------------------------------------------------------- #


def collect(store: Any, *, account_id: int | None = None, video_id: str = "", force: bool = False,
            sleep: Callable[[float], None] = time.sleep, runner: Callable[..., Any] = subprocess.run) -> dict:
    """Один проход — один аккаунт (самый давний из тех, кому можно): узнать ник, если его нет, и одна сессия на его
    ролики. Остальные — в ``deferred`` с причиной."""
    if not _run_lock.acquire(blocking=False):
        return {"busy": True, **status()}
    summary: dict[str, Any] = {"accounts": 0, "checked": 0, "ok": 0, "failed": 0, "unmapped": 0, "handles": {},
                               "deferred": {}}
    _status.update(running=True, started_at=_now_text(), finished_at=None)
    try:
        accounts = tiktok_accounts(store)
        if account_id is not None:
            accounts = {k: v for k, v in accounts.items() if k == int(account_id)}
        items, summary["unmapped"] = candidates(store, tiktok_accounts(store))
        todo = _todo(store, items, video_id, force)
        work = [acc for acc in accounts.values() if _needs_handle(acc) or todo.get(acc["id"])]
        work.sort(key=lambda acc: (_parse_time(acc.get("studio_at")) or datetime.min, acc["id"]))
        taken = 0
        for acc in work:
            reason = account_turn(store, acc, force=force)
            if not reason and taken >= MAX_ACCOUNTS_PER_RUN:
                reason = "в следующий проход: за проход — один аккаунт"
            if reason:
                summary["deferred"][str(acc["id"])] = reason
                continue
            taken += 1
            _account_turn(store, acc, accounts, video_id, force, summary, sleep, runner)
    finally:
        _status.update(running=False, finished_at=_now_text(), last=summary)
        _run_lock.release()
    return {**summary, **status()}


def _needs_handle(acc: dict) -> bool:
    return not acc["handle"] and time.time() - _handle_tries.get(acc["id"], 0) >= HANDLE_RETRY_HOURS * 3600


def _todo(store: Any, items: list[dict], video_id: str, force: bool) -> dict[int, list[dict]]:
    if video_id:
        items = [i for i in items if i["video_id"] == str(video_id)]
    by_account: dict[int, list[dict]] = {}
    for item in due(items, S.last_attempts(store), force=force):
        by_account.setdefault(item["account_id"], []).append(item)
    return by_account


def _account_turn(store: Any, acc: dict, accounts: dict[int, dict], video_id: str, force: bool, summary: dict,
                  sleep: Callable[[float], None], runner: Callable[..., Any]) -> None:
    """Ход одного аккаунта: под замком заходов (``visit_slot``) — заход браузера и Studio не идут рядом."""
    from app import session_health
    from app import session_keepalive as K

    alive = False
    with K.visit_slot():
        sessions = 0
        try:
            if _needs_handle(acc):
                _handle_tries[acc["id"]] = time.time()
                sessions += 1
                try:
                    found = run_session(store, acc["id"], [], runner=runner)
                except Exception as exc:  # noqa: BLE001 - один аккаунт не валит проход
                    summary["handles"][str(acc["id"])] = f"ошибка: {str(exc)[:120]}"
                    found = None
                if found is not None:
                    if found.get("handle"):
                        _save_handle(store, acc["id"], found["handle"])
                        acc["handle"] = S.normalize_handle(found["handle"])
                        alive = True
                    summary["handles"][str(acc["id"])] = acc["handle"] or (
                        LOGIN_ERROR if found.get("login_required") else "ник не найден")
                    if found.get("login_required"):
                        return
            # Ник мог только что найтись: ручные публикации этого ника — тоже его.
            items, _unmapped = candidates(store, tiktok_accounts(store))
            acc_items = _todo(store, items, video_id, force).get(acc["id"]) or []
            if not acc_items:
                return
            ids: list[str] = []
            for item in acc_items:  # один ролик бывает и публикацией сервиса, и отмеченным руками
                if item["video_id"] not in ids:
                    ids.append(item["video_id"])
            ids = ids[:max_per_run()]
            acc_items = [i for i in acc_items if i["video_id"] in ids]
            if sessions and pause_seconds():
                sleep(pause_seconds())
            sessions += 1
            summary["accounts"] += 1
            alive = _collect_account(store, acc["id"], ids, acc_items, summary, runner) or alive
        finally:
            if sessions:
                _mark_turn(store, acc["id"])
    if alive:
        # Studio прошёл с живым входом — это и заход, и проверка входа: следующий заход браузера не идёт следом.
        try:
            session_health.record(store, acc["id"], "ok", source="tiktok-studio")
            K.mark_visited(store, acc["id"], "tiktok-studio")
        except Exception:  # noqa: BLE001
            pass


def _collect_account(store: Any, account_id: int, ids: list[str], items: list[dict], summary: dict,
                     runner: Callable[..., Any]) -> bool:
    """Сессия по роликам аккаунта. True — вход в ней был живой (хоть один ролик открылся с числами)."""
    def save(item: dict, parsed: dict | None = None, error: str = "") -> None:
        ref = {"target_id": item["ref"]} if item["kind"] == "service" else {"publication_id": item["ref"]}
        S.add_snapshot(store, account_id=account_id, video_id=item["video_id"], parsed=parsed, error=error, **ref)

    summary["checked"] += len(items)
    try:
        result = run_session(store, account_id, ids, runner=runner)
    except Exception as exc:  # noqa: BLE001 - сбой браузера: причина у каждой публикации, проход идёт дальше
        for item in items:
            save(item, error=str(exc)[:300] or "ошибка")
        summary["failed"] += len(items)
        return False
    if result.get("handle"):
        _save_handle(store, account_id, result["handle"])
    videos = result.get("videos") or {}
    for item in items:
        answer = videos.get(item["video_id"])
        if not answer:
            error = LOGIN_ERROR if result.get("login_required") else "страница ролика не открылась"
            save(item, error=error)
            summary["failed"] += 1
            continue
        if not answer.get("ok"):
            save(item, error=str(answer.get("error") or "ошибка")[:300])
            summary["failed"] += 1
            continue
        try:
            parsed = S.parse_insight(answer.get("insight") or {})
        except ValueError as exc:
            save(item, error=str(exc))
            summary["failed"] += 1
            continue
        save(item, parsed=parsed)
        summary["ok"] += 1
    return not result.get("login_required") and any((videos.get(i) or {}).get("ok") for i in ids)


def start_collect(store: Any, *, account_id: int | None = None, video_id: str = "", force: bool = True) -> dict:
    """Проход в фоне (ручной запуск): ответ сразу, числа — по мере сбора."""
    if _run_lock.locked():
        return {"started": False, **status()}
    threading.Thread(target=lambda: collect(store, account_id=account_id, video_id=video_id, force=force),
                     name="tiktok-studio", daemon=True).start()
    return {"started": True, **status(), "running": True}


def maybe_start(store: Any) -> bool:
    """Фон: раз в RUN_GAP_HOURS — проход в своём потоке (частоту по роликам держит ``due``)."""
    if not enabled() or _run_lock.locked():
        return False
    finished = _parse_time(_status.get("finished_at"))
    if finished and datetime.utcnow() - finished < timedelta(hours=RUN_GAP_HOURS):
        return False
    started = start_collect(store, force=False)
    return bool(started.get("started"))


def status() -> dict:
    return {"running": bool(_status["running"]), "started_at": _status["started_at"],
            "finished_at": _status["finished_at"], "last": _status["last"], "enabled": enabled()}
