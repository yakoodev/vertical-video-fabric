"""Жив ли вход аккаунта площадки и одно сообщение владельцу в Telegram на случай.

Состояние входа (``accounts.session_state``) ставят проверка входа (``app/session_keepalive.py``: TikTok — браузер
аккаунта, YouTube — youtubei.js без браузера) и отказ загрузки «войдите заново» (``app/worker.py``):

* ``ok`` — вход есть;
* ``needs_reauth`` — площадка выкинула (нет ``sessionid`` / переадресация на вход у TikTok, ответ YouTube без входа);
* ``captcha`` — площадка просит проверку (капча, «подтвердите, что это вы»): не решаем, только сообщаем;
* ``error`` — заход не удался (прокси, сеть, браузер): о входе ничего не известно, прежнее состояние не трогаем;
* ``suspect`` — проверка YouTube один раз ответила «без входа» (``record_negative``): ни сообщения, ни паузы, только
  перепроверка через ``CONFIRM_MINUTES``. ``needs_reauth`` — когда и она без входа. 30.11 «для скачивания» одна
  проверка (повторы cookie в банке — Google видел «без входа») сразу записала «вылетел», поставила паузу и написала
  владельцу, а yt-dlp тем временем качал с этими же cookie.

YouTube по cookie: «вылетел» ставит на паузу запланированные публикации аккаунта (``app/publish_hold.py``), а
сообщение просит снять новые куки в приватном окне.

Сообщение — одно на случай: ``accounts.session_alerted`` помнит, о каком состоянии уже написали. Повтор — только когда
состояние сменится (вход вернулся и снова пропал, капча сменилась выходом). Новые cookie от владельца закрывают случай
(``upsert_account`` чистит состояние).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Callable

log = logging.getLogger(__name__)

STATES = ("ok", "needs_reauth", "captcha", "error", "suspect")
INCIDENTS = ("needs_reauth", "captcha")
# Перепроверка отрицательного ответа: «вылетел» — только если и она, не раньше чем через столько минут, без входа.
CONFIRM_MINUTES = 5.0
TIME_FMT = "%Y-%m-%d %H:%M:%S"
PLATFORM_LABELS = {"tiktok": "TikTok", "youtube": "YouTube", "instagram": "Instagram"}
REASON_MAX = 300


def transition(prev_state: str, alerted: str, new_state: str) -> dict:
    """Чистый шаг: ``{"state", "alerted", "send"}`` — что записать и писать ли владельцу."""
    if new_state not in STATES:
        raise ValueError(f"unknown session state: {new_state}")
    if new_state == "error":
        # Сбой захода — не новость о входе: прежнее состояние остаётся, тишина.
        keep = prev_state if prev_state in ("needs_reauth", "captcha", "suspect") else "error"
        return {"state": keep, "alerted": alerted, "send": False}
    if new_state == "suspect":
        # Один отрицательный ответ — ещё не случай: тишина, ждём перепроверки. Уже «вылетел» — так и остаётся.
        keep = prev_state if prev_state in ("needs_reauth", "captcha") else "suspect"
        return {"state": keep, "alerted": alerted, "send": False}
    if new_state == "ok":
        return {"state": "ok", "alerted": "", "send": False}
    if alerted == new_state:
        return {"state": new_state, "alerted": alerted, "send": False}
    return {"state": new_state, "alerted": new_state, "send": True}


def alert_text(account: dict, state: str) -> str:
    label = account.get("label") or f"#{account.get('id')}"
    if state == "needs_reauth" and account.get("platform") == "youtube":
        return f"Вход YouTube «{label}» умер — сними новые куки в приватном окне (инструкция в Настройках)"
    if state == "captcha":
        return (f"Аккаунт «{label}» просит проверку (капча) — зайди в него в браузере, пройди её и обнови куки "
                "расширением (или «Войти в браузере сервиса» в карточке аккаунта)")
    return f"Аккаунт «{label}» вылетел — обнови куки расширением или войди в браузере сервиса (карточка аккаунта)"


def _send_telegram(store: Any, text: str) -> bool:
    from app import notify_tg

    if not notify_tg.is_enabled(store):
        return False
    return notify_tg.send_text(store, text, purpose="account_session") is not None


def record(store: Any, account_id: int, state: str, reason: str = "", source: str = "",
           sender: Callable[[Any, str], bool] | None = None) -> dict:
    """Записать итог проверки входа и, если это новый случай, написать владельцу."""
    row = store.db.query_one(
        "SELECT id, platform, label, session_state, session_alerted FROM accounts WHERE id = ? AND deleted_at IS NULL",
        (int(account_id),))
    if not row:
        return {"state": "", "sent": False}
    step = transition(row["session_state"] or "", row["session_alerted"] or "", state)
    sent = False
    alerted = step["alerted"]
    if step["send"]:
        try:
            sent = bool((sender or _send_telegram)(store, alert_text(dict(row), step["state"])))
        except Exception as exc:  # noqa: BLE001 - Telegram лёг — состояние всё равно записываем
            log.info("session alert to telegram failed: account=%s %s", account_id, type(exc).__name__)
        if not sent:
            alerted = row["session_alerted"] or ""  # не ушло — попробуем при следующей проверке
    # Последний удачный вход — для экрана здоровья сессии (app/account_session.py).
    extra = ", session_ok_at = CURRENT_TIMESTAMP" if state == "ok" else ""
    if state != "error" and step["state"] != "suspect":
        # Ответ о входе есть (жив / вылетел / капча) — подозрение снято. Ставит его record_negative.
        extra += ", session_suspect_at = NULL"
    store.db.execute(
        "UPDATE accounts SET session_state = ?, session_reason = ?, session_checked_at = CURRENT_TIMESTAMP, "
        f"session_alerted = ?{extra} WHERE id = ?",
        (step["state"], str(reason or "")[:REASON_MAX], alerted, int(account_id)))
    if step["state"] != (row["session_state"] or ""):
        log.info("account session: account=%s %s -> %s (%s)%s", account_id, row["session_state"] or "-",
                 step["state"], source or "?", " telegram" if sent else "")
    if step["state"] == "needs_reauth":
        # Автопост этого аккаунта — на паузу до новых cookie, а не ежедневные сбои (app/publish_hold.py).
        try:
            from app.publish_hold import mark_held

            mark_held(store, int(account_id))
        except Exception as exc:  # noqa: BLE001 - пауза — забота, не повод сорвать запись состояния
            log.warning("publish hold failed: account=%s %s", account_id, type(exc).__name__)
    return {"state": step["state"], "sent": sent}


def _parse(text: Any) -> datetime | None:
    try:
        return datetime.strptime(str(text or "").strip().replace("T", " ")[:19], TIME_FMT)
    except ValueError:
        return None


def record_negative(store: Any, account_id: int, reason: str = "", source: str = "",
                    sender: Callable[[Any, str], bool] | None = None, at: datetime | None = None,
                    confirm_minutes: float = CONFIRM_MINUTES) -> dict:
    """Проверка сказала «без входа». Первый раз — ``suspect`` (тишина, без паузы автопоста); перепроверка не раньше
    чем через ``confirm_minutes`` после первого ответа и снова без входа — ``needs_reauth`` (сообщение, пауза).
    Удачная проверка между ними (``record(..., "ok")``) снимает подозрение. ``at`` — наивное UTC (тесты).
    Вернуть ``{"state", "sent", "confirmed"}``."""
    row = store.db.query_one(
        "SELECT session_state, session_suspect_at FROM accounts WHERE id = ? AND deleted_at IS NULL", (int(account_id),))
    if not row:
        return {"state": "", "sent": False, "confirmed": False}
    prev = row["session_state"] or ""
    since = _parse(row["session_suspect_at"])
    moment = at or datetime.utcnow()
    if prev == "needs_reauth" or (prev == "suspect" and since is not None
                                  and moment - since >= timedelta(minutes=confirm_minutes)):
        text = reason if prev == "needs_reauth" else f"{reason} (подтвердила перепроверка)"
        out = record(store, account_id, "needs_reauth", text, source=source, sender=sender)
    else:
        out = record(store, account_id, "suspect", f"{reason} — перепроверка через {confirm_minutes:g} мин",
                     source=source, sender=sender)
        if out.get("state") == "suspect":
            store.db.execute("UPDATE accounts SET session_suspect_at = ? WHERE id = ? AND session_suspect_at IS NULL",
                             (moment.strftime(TIME_FMT), int(account_id)))
    return {**out, "confirmed": out.get("state") == "needs_reauth"}
