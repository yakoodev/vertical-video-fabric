"""Пауза автопоста на аккаунт с мёртвым входом: запланированные публикации ждут, а не падают каждый день.

12–16.11 вход YouTube по cookie умер, а пять ежедневных автопостов подряд упали с «канал не найден у этого входа»
(и каждый раз — сообщение). Теперь, пока вход YouTube по cookie мёртв (``accounts.session_state = needs_reauth``,
способ публикации — cookie), **запланированные** площадки задания (``jobs.scheduled_at`` задан) этого аккаунта
стоят в очереди с причиной в ``error`` и не берутся работником. Новые cookie (``upsert_account`` / вход в браузере
сервиса сбрасывают состояние входа) или переключение на официальный API снимают паузу сами: правило вычисляется
из состояния аккаунта, отдельного флага нет. Задания, поставленные руками без времени, идут как раньше и падают с
понятной ошибкой.

После снятия паузы задания, чьё время уже прошло, уходят по очереди, по одному.
"""

from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)

# Аккаунт ``a`` держит паузу: вход YouTube по cookie умер.
HELD_ACCOUNT_SQL = ("a.platform = 'youtube' AND COALESCE(NULLIF(a.publish_method, ''), 'cookies') = 'cookies'"
                    " AND a.session_state = 'needs_reauth'")
# Задание ``jobs`` запланировано (автопост), а не поставлено «сейчас».
SCHEDULED_JOB_SQL = "COALESCE(jobs.scheduled_at, '') != ''"
# Для ``next_queued_job``: у задания есть площадка, которую можно делать сейчас.
RUNNABLE_JOB_SQL = (
    f"(NOT ({SCHEDULED_JOB_SQL}) OR EXISTS (SELECT 1 FROM job_targets jt JOIN accounts a ON a.id = jt.account_id"
    f" WHERE jt.job_id = jobs.id AND jt.status = 'queued' AND NOT ({HELD_ACCOUNT_SQL})))"
)
REASON_PREFIX = "Пауза автопоста"


def reason_for(label: str) -> str:
    return (f"{REASON_PREFIX}: вход YouTube «{label}» умер. Сними новые куки в приватном окне (инструкция в "
            "Настройках → Аккаунты) — публикация продолжится сама")


def is_held(store: Any, account_id: int, scheduled: bool) -> bool:
    """Площадку этого аккаунта сейчас не делаем? Только у запланированных заданий."""
    if not scheduled:
        return False
    row = store.db.query_one(f"SELECT 1 FROM accounts a WHERE a.id = ? AND {HELD_ACCOUNT_SQL}", (int(account_id),))
    return bool(row)


def mark_held(store: Any, account_id: int) -> int:
    """Вход умер: у ждущих запланированных площадок аккаунта — причина паузы (видно в «Публикациях»). Число площадок."""
    row = store.db.query_one(f"SELECT a.label FROM accounts a WHERE a.id = ? AND {HELD_ACCOUNT_SQL}", (int(account_id),))
    if not row:
        return 0
    reason = reason_for(row["label"] or f"#{account_id}")
    cur = store.db.execute(
        "UPDATE job_targets SET error = ?, updated_at = CURRENT_TIMESTAMP WHERE account_id = ? AND status = 'queued'"
        f" AND job_id IN (SELECT id FROM jobs WHERE status = 'queued' AND {SCHEDULED_JOB_SQL})",
        (reason, int(account_id)))
    count = int(cur.rowcount or 0)
    if count:
        store.db.execute(
            "UPDATE jobs SET error = ?, updated_at = CURRENT_TIMESTAMP WHERE status = 'queued' AND "
            f"{SCHEDULED_JOB_SQL} AND id IN (SELECT job_id FROM job_targets WHERE account_id = ? AND status = 'queued')",
            (reason, int(account_id)))
        log.info("publish hold: account=%s targets=%s", account_id, count)
    return count


def held_reason(store: Any, job_id: int) -> str:
    """Причина, если у задания остались только площадки на паузе (их не делали — задание ждёт дальше)."""
    row = store.db.query_one(
        "SELECT a.label FROM job_targets jt JOIN accounts a ON a.id = jt.account_id"
        f" WHERE jt.job_id = ? AND jt.status = 'queued' AND {HELD_ACCOUNT_SQL} LIMIT 1", (int(job_id),))
    return reason_for(row["label"]) if row else ""
