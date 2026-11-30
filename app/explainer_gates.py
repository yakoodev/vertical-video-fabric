"""Объяснялки: 4 точки согласования владельца (docs/guides/explainer.md, «Согласование»).

Идея — anything2explainer (только идея, лицензия некоммерческая; код и тексты наши): владелец видит ролик не
только в конце, а в четырёх местах, где правка ещё дешёвая.

1. ``research`` — тема и бриф + ресерч: короткая выжимка и источники ``[{id, title, url, note}]``, факты
   ``[{text, source}]``. Пишет агент (``explainer_set_research``). Без одобрения сценарий не пишется.
2. ``script`` — текст сценария ДО озвучки: после озвучки время слов зафиксировано, правка текста — новая озвучка.
   Вместе с текстом — утверждения ``claims`` (кусок текста → id источника), термины и исключения; у каждого числа
   и термина на экране — источник (app/explainer_sources.py), иначе текст на одобрение не уходит.
3. ``storyboard`` — раскадровка: биты (фраза, поза из библиотеки или новая, плашка, чип, графика). Без
   одобрения ничего не озвучивается и не рисуется: ни бесплатный голос Gemini, ни платные позы.
4. ``final`` — готовый ролик: клип (и рендер, если просили) после проверки по главам (app/explainer_qc.py).

Состояние шага считается по содержимому: одобрено — значит одобрено ИМЕННО это (отпечаток ``hash``). Текст
поменялся после «Одобрить» — шаг снова ждёт владельца, а за ним и все следующие (цепочка). Состояния:
``blocked`` (ждёт прошлый шаг), ``missing`` (показывать нечего), ``sources`` (числа без источника — сначала
агент), ``ready`` (сейчас уйдёт на одобрение), ``pending`` (ждёт владельца), ``changes`` (владелец просит правки,
комментарий), ``approved``.

Владелец решает карточкой «Одобрение» (тот же Telegram, кнопки «Одобрить» / «Нужны правки» + ответ текстом) или
на панели ролика (``POST /api/explainer/videos/{id}/gates/{gate}/decide``). У агента инструмента «одобрить» нет:
он читает состояние и ждёт (``explainer_gates wait_sec``).

Включается у ролика опцией ``options.gates`` (новые ролики — по ``EXPLAINER_GATES``, по умолчанию да; старые
ролики без опции идут по-старому). Хранится в ``expl_gates`` (по строке на шаг ролика).
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from app import explainer as E
from app import explainer_sources as S

GATES = ("research", "script", "storyboard", "final")
GATE_LABELS = {"research": "Тема и ресерч", "script": "Текст до озвучки", "storyboard": "Раскадровка",
               "final": "Готовый ролик"}
STATE_LABELS = {"blocked": "после прошлого шага", "missing": "пока нечего показать", "sources": "числа без источника",
                "qc": "идёт проверка по главам", "ready": "готово к отправке", "pending": "ждёт владельца",
                "changes": "нужны правки", "approved": "одобрено"}
CARD_ACTION = "explainer_gate"
MAX_HISTORY = 30
WAIT_MAX_SEC = 55

GATES_SCHEMA_SQL = [
    """
    CREATE TABLE IF NOT EXISTS expl_gates (
        video_id INTEGER NOT NULL REFERENCES expl_videos(id) ON DELETE CASCADE,
        gate TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'missing',
        content_json TEXT NOT NULL DEFAULT '{}',
        hash TEXT NOT NULL DEFAULT '',
        approved_hash TEXT NOT NULL DEFAULT '',
        comment TEXT NOT NULL DEFAULT '',
        decided_by TEXT NOT NULL DEFAULT '',
        decided_at TEXT,
        approval_id INTEGER,
        feedback_used TEXT NOT NULL DEFAULT '',
        seq INTEGER NOT NULL DEFAULT 0,
        history_json TEXT NOT NULL DEFAULT '[]',
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (video_id, gate)
    )
    """,
]


class GateError(ValueError):
    pass


def ensure_schema(conn) -> None:
    for sql in GATES_SCHEMA_SQL:
        conn.execute(sql)


def is_gated(video: dict) -> bool:
    return bool((video.get("options") or {}).get("gates"))


def _hash(content: Any) -> str:
    raw = json.dumps(content, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _rows(store: Any, video_id: int) -> dict[str, dict]:
    out = {}
    for row in store.db.query_all("SELECT * FROM expl_gates WHERE video_id = ?", (int(video_id),)):
        data = dict(row)
        data["content"] = E._loads(data.pop("content_json", "{}"), {})
        data["history"] = E._loads(data.pop("history_json", "[]"), [])
        out[data["gate"]] = data
    return out


def _ensure_row(store: Any, video_id: int, gate: str) -> None:
    store.db.execute("INSERT OR IGNORE INTO expl_gates (video_id, gate) VALUES (?, ?)", (int(video_id), gate))


def _history(row: dict | None, event: dict) -> str:
    items = list((row or {}).get("history") or [])
    items.append({"at": time.strftime("%Y-%m-%d %H:%M:%S"), **event})
    return json.dumps(items[-MAX_HISTORY:], ensure_ascii=False)


# --------------------------------------------------------------------------- #
# Содержимое шагов (что именно одобряет владелец)
# --------------------------------------------------------------------------- #


def research_of(rows: dict) -> dict:
    return dict((rows.get("research") or {}).get("content") or {})


def claims_of(rows: dict) -> dict:
    return S.clean_claims((rows.get("script") or {}).get("content") or {})


def _chip_text(chip: Any) -> str:
    return str(chip.get("text") if isinstance(chip, dict) else chip or "")


def storyboard_of(video: dict, poses: dict[int, dict] | None = None) -> list[dict]:
    """Раскадровка: что увидит зритель на каждом бите. ``pose_new`` не входит в отпечаток: нарисованная поза — та же."""
    out = []
    for b in video.get("beats") or []:
        pose = (poses or {}).get(int(b.get("pose_id") or 0)) or {}
        item = {"i": b.get("i"), "text": b.get("text"), "pose_id": b.get("pose_id"),
                "pose_title": b.get("pose_title") or pose.get("title") or "",
                "pose_description": pose.get("description") or "", "badge": b.get("badge") or "",
                "chip": _chip_text(b.get("chip")), "graphic": b.get("graphic") or "",
                "emphasis": list(b.get("emphasis") or [])}
        out.append(item)
    return out


def _final_of(store: Any, video: dict) -> dict | None:
    if video.get("status") != "done" or not video.get("clip_id"):
        return None
    timeline = video.get("timeline") or {}
    render_id = None
    try:
        from app.quality_lint import _latest_render_file

        clip, _path = _latest_render_file(store, int(video["clip_id"]))
        render_id = int(clip["id"]) if clip else None
    except Exception:  # noqa: BLE001 - нет рендера / нет плана — ролик в редакторе
        render_id = None
    return {"clip_id": int(video["clip_id"]), "duration": timeline.get("duration"), "render_clip_id": render_id}


def _content(store: Any, video: dict, gate: str, rows: dict) -> Any:
    """Текущее содержимое шага или None (показывать нечего)."""
    if gate == "research":
        research = research_of(rows)
        row = rows.get("research") or {}
        # «Одобрить без ресерча» — владелец решил, что источников не нужно: пустое содержимое тоже содержимое.
        if not research and not (row.get("status") in ("approved", "pending", "changes") and row.get("hash")):
            return None
        return {"topic": video.get("topic"), **research}
    if gate == "script":
        script = video.get("script") or {}
        if not script.get("text"):
            return None
        return {"title": script.get("title"), "text": script.get("text"), **claims_of(rows)}
    if gate == "storyboard":
        if not video.get("beats") or video.get("status") in ("new", "scripted"):
            return None
        return storyboard_of(video)
    return _final_of(store, video)


def skeleton_check(video: dict) -> dict | None:
    """Скелет «вокс» (app/explainer_vox.py): слова по битам, пропуски, порядок — находки шага «Текст до озвучки»."""
    script = video.get("script") or {}
    if script.get("skeleton") != "vox" or not script.get("sections"):
        return None
    from app import explainer_vox as VX

    return VX.check(script)


def sources_check(store: Any, video: dict, rows: dict | None = None) -> dict:
    rows = rows if rows is not None else _rows(store, int(video["id"]))
    beats = video.get("beats") if video.get("status") not in ("new", "scripted") else []
    return S.check(video.get("script") or {}, beats or [], research_of(rows), claims_of(rows))


def _card_status(store: Any, approval_id: Any) -> str | None:
    if not approval_id:
        return None
    row = store.db.query_one("SELECT status, decision_comment FROM approvals WHERE id = ?", (int(approval_id),))
    return row["status"] if row else None


def _card_comment(store: Any, approval_id: Any) -> str:
    if not approval_id:
        return ""
    row = store.db.query_one("SELECT decision_comment FROM approvals WHERE id = ?", (int(approval_id),))
    return str(row["decision_comment"] or "") if row else ""


def view(store: Any, video_id: int, video: dict | None = None, qc: dict | None = None) -> dict:
    """Состояние 4 шагов ролика (ничего не пишет). ``qc`` — итог проверки по главам (для шага «Готовый ролик»)."""
    video = video or E.get_video(store, video_id)
    rows = _rows(store, int(video["id"]))
    gated = is_gated(video)
    check = sources_check(store, video, rows)
    skeleton = skeleton_check(video)
    if qc is None and video.get("status") == "done":
        from app import explainer_qc as Q

        qc = Q.summary(store, video)
    gates: list[dict] = []
    prev_ok = True
    for gate in GATES:
        row = rows.get(gate) or {}
        content = _content(store, video, gate, rows)
        digest = _hash(content) if content is not None else ""
        comment = row.get("comment") or ""
        if not prev_ok:
            state = "blocked"
        elif content is None:
            state = "missing"
        elif row.get("status") == "approved" and row.get("approved_hash") == digest:
            state = "approved"
        elif row.get("status") == "changes" and row.get("hash") == digest:
            state = "changes"
            comment = _card_comment(store, row.get("approval_id")) or comment  # ответ текстом в Telegram — позже кнопки
        elif row.get("status") == "pending" and row.get("hash") == digest:
            state = "pending"
        elif gate in ("script", "storyboard") and not check["ok"]:
            state = "sources"
        elif gate == "final" and qc and not qc.get("complete"):
            state = "qc"
        else:
            state = "ready"
        item = {"gate": gate, "label": GATE_LABELS[gate], "state": state, "state_label": STATE_LABELS[state],
                "hash": digest, "comment": comment, "decided_by": row.get("decided_by") or "",
                "decided_at": row.get("decided_at"), "approval_id": row.get("approval_id"), "seq": row.get("seq") or 0,
                "content": content}
        if state == "pending":
            card = _card_status(store, row.get("approval_id"))
            item["card_status"] = card
            if card != "pending":
                item["note"] = "карточка закрылась без ответа — одобрить можно на панели ролика"
        if state == "approved" and row.get("comment"):
            item["comment"] = row["comment"]
        if gate == "script" and skeleton is not None:
            item["findings"] = skeleton["findings"]  # не держат шаг: видит владелец в карточке и агент
        gates.append(item)
        prev_ok = state == "approved"
    waiting = next((g for g in gates if g["state"] not in ("approved",)), None)
    out = {"video_id": int(video["id"]), "enabled": gated, "gates": gates, "sources": check,
           "all_approved": all(g["state"] == "approved" for g in gates)}
    if qc is not None:
        out["qc"] = qc
    if skeleton is not None:
        out["skeleton"] = skeleton
    out["waiting_for"] = waiting["gate"] if (gated and waiting) else None
    out["next"] = _next_text(video, waiting, check, qc) if gated else "согласование выключено: ролик идёт сам"
    return out


def _next_text(video: dict, gate: dict | None, check: dict, qc: dict | None) -> str:
    if gate is None:
        return "все 4 шага одобрены владельцем"
    label = f"«{gate['label']}»"
    state = gate["state"]
    if state == "pending":
        return (f"ждём владельца: {label} (карточка «Одобрение» и Telegram). Ничего не трать и не озвучивай — "
                "explainer_gates(wait_sec) и снова смотри")
    if state == "changes":
        tail = {"research": "поправь ресерч — explainer_set_research",
                "script": "поправь текст — explainer_set_script (и explainer_mark_claims); текст Gemini перепишется сам",
                "storyboard": "поправь биты — explainer_update_beats",
                "final": "правь клип по комментарию, перерендер, проверка по главам заново"}[gate["gate"]]
        return f"владелец просит правки в {label}: «{gate['comment'] or 'без комментария'}» — {tail}"
    if state == "sources":
        return "на экране числа или термины без источника: " + check["summary"] + " — explainer_mark_claims"
    if state == "qc":
        return "готовый ролик ждёт проверку по главам: " + str((qc or {}).get("next") or "explainer_chapter_qc")
    if state == "missing":
        return {"research": "нужен ресерч: explainer_set_research(brief, summary, sources [{id, title, url}], facts)",
                "script": "пишется сценарий (Gemini) — или explainer_set_script",
                "storyboard": "подбираются позы (раскадровка)",
                "final": "ролик ещё собирается"}[gate["gate"]]
    if state == "ready":
        return f"{label} сейчас уйдёт владельцу"
    return f"ждёт прошлый шаг перед {label}"


# --------------------------------------------------------------------------- #
# Отправка на одобрение (карточка) и решение владельца
# --------------------------------------------------------------------------- #


def _question(store: Any, video: dict, item: dict, check: dict, qc: dict | None) -> str:
    content = item["content"] or {}
    head = f"Объяснялка «{video.get('title') or video.get('topic')}» — {item['label']}."
    if item["gate"] == "research":
        sources = content.get("sources") or []
        body = (f"Бриф: {str(content.get('brief') or content.get('topic') or '')[:400]}\n"
                f"Выжимка: {str(content.get('summary') or '—')[:700]}\n"
                f"Источники ({len(sources)}): " + "; ".join(f"[{s.get('id')}] {s.get('title') or s.get('url')}"
                                                           for s in sources[:8]))
    elif item["gate"] == "script":
        body = (f"Текст (озвучки ещё нет — после неё время слов не поменять):\n{str(content.get('text') or '')[:1500]}\n"
                f"Источники чисел и терминов: {check['summary']}")
        skeleton = skeleton_check(video)
        if skeleton is not None:
            body += f"\nСкелет «вокс»: {skeleton['summary']}" + "".join(
                f"\n· {f['message']}" for f in skeleton["findings"][:6])
    elif item["gate"] == "storyboard":
        lines = [f"{b['i']}. {b['text']} — {b['pose_title'] or 'поза'}" + (f" · {b['badge']}" if b["badge"] else "")
                 + (f" · чип «{b['chip']}»" if b["chip"] else "") for b in content[:24]]
        body = "Раскадровка (после «Одобрить» — озвучка и новые позы):\n" + "\n".join(lines)
    else:
        render = content.get("render_clip_id")
        body = (f"Клип #{content.get('clip_id')} (/clips/{content.get('clip_id')})"
                + (f", рендер #{render}" if render else ", без рендера") + ". "
                + (f"Проверка по главам: {qc.get('label')}." if qc else ""))
    return f"{head}\n{body}"[:2000]


def _submit(store: Any, video: dict, item: dict, check: dict, qc: dict | None) -> dict | None:
    """Карточка владельцу на текущее содержимое шага. Победитель сравнить-и-записать по ``seq`` — один."""
    from app import autopilot as A

    vid, gate = int(video["id"]), item["gate"]
    _ensure_row(store, vid, gate)
    row = _rows(store, vid).get(gate) or {}
    if int(row.get("seq") or 0) != int(item["seq"] or 0):
        return None  # параллельный проход уже отправил
    cur = store.db.execute(
        "UPDATE expl_gates SET status = 'pending', hash = ?, seq = seq + 1, comment = '', decided_by = '', "
        "decided_at = NULL, history_json = ?, updated_at = CURRENT_TIMESTAMP WHERE video_id = ? AND gate = ? AND seq = ?",
        (item["hash"], _history(row, {"event": "submitted", "hash": item["hash"]}), vid, gate, int(item["seq"] or 0)))
    if not cur.rowcount:
        return None
    if row.get("approval_id") and _card_status(store, row["approval_id"]) == "pending":
        A._update(store, int(row["approval_id"]), status="expired", decided_by="system",
                  decision_comment="содержимое поменялось — новая карточка")
    card = A.submit_card(store, int(video["project_id"]), "other", _question(store, video, item, check, qc),
                         {"action": CARD_ACTION, "video_id": vid, "gate": gate, "hash": item["hash"]},
                         title=f"{item['label']}: {str(video.get('title') or video.get('topic') or '')[:80]}",
                         submitted_by="explainer")
    store.db.execute("UPDATE expl_gates SET approval_id = ? WHERE video_id = ? AND gate = ?", (int(card["id"]), vid, gate))
    return card


def sync(store: Any, video_id: int) -> dict:
    """Отправить владельцу шаг, который готов (одна карточка на содержимое). Без согласования — только состояние."""
    video = E.get_video(store, video_id)
    state = view(store, video_id, video)
    if not state["enabled"]:
        return state
    sent = False
    for item in state["gates"]:
        if item["state"] == "ready":
            sent = bool(_submit(store, video, item, state["sources"], state.get("qc"))) or sent
            break
    return view(store, video_id) if sent else state


def approved(store: Any, video_id: int, gate: str, video: dict | None = None) -> bool:
    """Шаг и все прошлые одобрены владельцем ровно в нынешнем виде (без согласования — всегда да)."""
    video = video or E.get_video(store, video_id)
    if not is_gated(video):
        return True
    state = view(store, video_id, video)
    for item in state["gates"]:
        if item["state"] != "approved":
            return False
        if item["gate"] == gate:
            return True
    return False


def hold(store: Any, video_id: int, gate: str) -> bool:
    """Конвейер: стоять ли перед шагом. Заодно отправляет готовый шаг на одобрение."""
    video = E.get_video(store, video_id)
    if not is_gated(video):
        return False
    sync(store, video_id)
    return not approved(store, video_id, gate)


def decide(store: Any, video_id: int, gate: str, action: str, comment: str = "", actor: str = "ui") -> dict:
    """Решение владельца с панели ролика: ``approve`` / ``changes`` (+ комментарий). Карточки нет — создаётся и решается."""
    from app import autopilot as A

    if gate not in GATES:
        raise GateError(f"шаг — {' / '.join(GATES)}")
    action = {"approve": "approve", "changes": "changes", "reject": "changes"}.get(str(action or "").strip().lower())
    if not action:
        raise GateError("action — approve (одобрить) или changes (нужны правки)")
    video = E.get_video(store, video_id)
    state = view(store, video_id, video)
    item = next(g for g in state["gates"] if g["gate"] == gate)
    if item["state"] == "blocked":
        raise GateError(f"сначала одобрите прошлый шаг: {state['waiting_for'] and GATE_LABELS[state['waiting_for']]}")
    if item["state"] == "approved" and action == "approve":
        raise GateError(f"«{item['label']}» уже одобрено")
    if item["state"] == "missing":
        if not (gate == "research" and action == "approve"):
            raise GateError(f"«{item['label']}»: пока нечего одобрять")
        item = {**item, "content": {"topic": video.get("topic")}, "state": "ready", "note": "без ресерча"}
        item["hash"] = _hash(item["content"])
        comment = comment or "без ресерча: источники не нужны"
    if action == "approve" and item["state"] == "sources":
        raise GateError("нельзя одобрить: " + state["sources"]["summary"] + ". Попросите правки — агент найдёт "
                        "источник или уберёт число")
    card_id = item.get("approval_id") if item["state"] in ("pending", "changes") else None
    if not card_id or _card_status(store, card_id) != "pending":
        card = _submit(store, video, item, state["sources"], state.get("qc"))
        if card is None:
            raise GateError("шаг только что отправлен — обновите панель")
        card_id = int(card["id"])
    A.decide(store, int(card_id), action, comment, actor)
    return view(store, video_id)


def _on_card(store: Any, approval: dict, action: str, comment: str, actor: str) -> dict:
    """Решение по карточке (UI «Одобрение», Telegram, панель ролика): только запись в базу."""
    payload = approval.get("payload") or {}
    vid, gate = int(payload.get("video_id") or 0), str(payload.get("gate") or "")
    rows = _rows(store, vid)
    row = rows.get(gate)
    if not row or row.get("hash") != payload.get("hash"):
        return {"explainer_gate": "stale", "note": "содержимое уже поменялось — решение к старой версии"}
    status = "approved" if action in ("approve", "both") else "changes"
    store.db.execute(
        "UPDATE expl_gates SET status = ?, approved_hash = ?, comment = ?, decided_by = ?, decided_at = ?, "
        "history_json = ?, updated_at = CURRENT_TIMESTAMP WHERE video_id = ? AND gate = ?",
        (status, row["hash"] if status == "approved" else row.get("approved_hash") or "", str(comment or "")[:2000],
         str(actor or "")[:80], time.strftime("%Y-%m-%d %H:%M:%S"),
         _history(row, {"event": status, "by": str(actor or "")[:80], "comment": str(comment or "")[:300]}), vid, gate))

    def wake() -> None:
        from app import explainer_gen as X

        X.kick()

    store.db.after_commit(wake)
    return {"explainer_gate": status, "video_id": vid, "gate": gate}


def _register() -> None:
    from app import autopilot as A

    A.register_card_action(CARD_ACTION, [("approve", "✅ Одобрить"), ("changes", "✏️ Нужны правки")], _on_card,
                           atomic=True)


_register()


# --------------------------------------------------------------------------- #
# Что присылает агент: ресерч, утверждения; ожидание решения
# --------------------------------------------------------------------------- #


def _clean_research(data: dict) -> dict:
    sources, seen = [], set()
    for n, src in enumerate(data.get("sources") or [], 1):
        if isinstance(src, str):
            src = {"url": src}
        if not isinstance(src, dict):
            continue
        sid = str(src.get("id") or f"s{n}").strip()[:40]
        if sid in seen:
            raise GateError(f"источник с id «{sid}» уже есть — id должны быть разными")
        title, url = " ".join(str(src.get("title") or "").split())[:200], str(src.get("url") or "").strip()[:500]
        if not title and not url:
            raise GateError(f"источник {sid}: нужен title или url")
        seen.add(sid)
        sources.append({"id": sid, "title": title, "url": url, "note": " ".join(str(src.get("note") or "").split())[:400]})
    facts = []
    for fact in data.get("facts") or []:
        if isinstance(fact, dict) and str(fact.get("text") or "").strip():
            src = str(fact.get("source") or "").strip()[:40]
            if src and src not in seen:
                raise GateError(f"факт «{str(fact['text'])[:60]}»: источника «{src}» нет в sources")
            facts.append({"text": " ".join(str(fact["text"]).split())[:400], "source": src})
    out = {"brief": " ".join(str(data.get("brief") or "").split())[:1500],
           "summary": str(data.get("summary") or "").strip()[:4000], "sources": sources[:S.MAX_SOURCES],
           "facts": facts[:60]}
    if not out["summary"] and not sources:
        raise GateError("ресерч пустой: нужна summary (выжимка) и sources [{id, title, url, note}]")
    return out


def set_research(store: Any, video_id: int, data: dict, actor: str = "agent") -> dict:
    """Ресерч ролика (шаг 1). Поменялся после одобрения — шаг снова ждёт владельца."""
    E.get_video(store, video_id)
    research = _clean_research(data or {})
    _ensure_row(store, video_id, "research")
    row = _rows(store, video_id).get("research")
    store.db.execute("UPDATE expl_gates SET content_json = ?, history_json = ?, updated_at = CURRENT_TIMESTAMP "
                     "WHERE video_id = ? AND gate = 'research'",
                     (json.dumps(research, ensure_ascii=False), _history(row, {"event": "research", "by": actor}),
                      int(video_id)))
    return sync(store, video_id)


def set_claims(store: Any, video_id: int, data: dict, actor: str = "agent", merge: bool = False) -> dict:
    """Утверждения сценария: ``claims [{text, source}]``, ``terms``, ``exempt [{text, why}]`` (часть шага 2)."""
    E.get_video(store, video_id)
    _ensure_row(store, video_id, "script")
    row = _rows(store, video_id).get("script") or {}
    new = S.clean_claims(data or {})
    if merge:
        old = S.clean_claims(row.get("content") or {})
        have = {S.norm(c["text"]) for c in old["claims"]}
        new = {"claims": old["claims"] + [c for c in new["claims"] if S.norm(c["text"]) not in have],
               "terms": old["terms"] + [t for t in new["terms"] if t not in old["terms"]],
               "exempt": old["exempt"] + new["exempt"]}
        new = S.clean_claims(new)
    store.db.execute("UPDATE expl_gates SET content_json = ?, history_json = ?, updated_at = CURRENT_TIMESTAMP "
                     "WHERE video_id = ? AND gate = 'script'",
                     (json.dumps(new, ensure_ascii=False), _history(row, {"event": "claims", "by": actor}), int(video_id)))
    return sync(store, video_id)


def feedback_for_rewrite(store: Any, video_id: int) -> str | None:
    """Текст Gemini и владелец просит правки с комментарием → переписать с этим комментарием (один раз на комментарий)."""
    video = E.get_video(store, video_id)
    if not is_gated(video) or (video.get("script") or {}).get("source") != "gemini":
        return None
    item = next(g for g in view(store, video_id, video)["gates"] if g["gate"] == "script")
    row = _rows(store, video_id).get("script") or {}
    if item["state"] != "changes" or not item["comment"] or item["comment"] == row.get("feedback_used"):
        return None
    store.db.execute("UPDATE expl_gates SET feedback_used = ? WHERE video_id = ? AND gate = 'script'",
                     (item["comment"], int(video_id)))
    return item["comment"]


def signature(state: dict) -> tuple:
    return tuple((g["gate"], g["state"], g["hash"], g["comment"]) for g in state["gates"])


def wait(store: Any, video_id: int, timeout: Any = 0, poll: float = 1.0) -> dict:
    """Ждать решения владельца до ``timeout`` с (≤ 55): вернуть, как только что-то поменялось."""
    try:
        timeout = max(0.0, min(float(timeout or 0), WAIT_MAX_SEC))
    except (TypeError, ValueError):
        timeout = 0.0
    state = sync(store, video_id)
    start = time.monotonic()
    first = signature(state)
    while timeout and time.monotonic() - start < timeout:
        time.sleep(poll)
        state = view(store, video_id)
        if signature(state) != first:
            break
    state["waited_sec"] = round(time.monotonic() - start, 1)
    state["changed"] = signature(state) != first
    return state


def brief(state: dict) -> dict:
    """Коротко для explainer_status: шаг → состояние, чего ждём, что дальше."""
    return {"enabled": state["enabled"], "waiting_for": state["waiting_for"], "next": state["next"],
            "steps": {g["gate"]: g["state"] for g in state["gates"]}, "sources_ok": state["sources"]["ok"],
            **({"skeleton": state["skeleton"]["summary"]} if state.get("skeleton") else {})}


def sync_done(store: Any, limit: int = 40) -> int:
    """Работник: готовые ролики с согласованием — отправить «Готовый ролик», когда проверка по главам закончилась."""
    rows = store.db.query_all(
        "SELECT v.id FROM expl_videos v LEFT JOIN expl_gates g ON g.video_id = v.id AND g.gate = 'final' "
        "WHERE v.status = 'done' AND v.options_json LIKE '%\"gates\": true%' "
        "AND (g.status IS NULL OR g.status NOT IN ('approved')) ORDER BY v.id DESC LIMIT ?", (int(limit),))
    sent = 0
    for row in rows:
        before = view(store, int(row["id"]))
        if any(g["state"] == "ready" for g in before["gates"]):
            sync(store, int(row["id"]))
            sent += 1
    return sent


__all__ = ["GATES", "GATE_LABELS", "GateError", "approved", "brief", "decide", "ensure_schema", "feedback_for_rewrite",
           "hold", "is_gated", "set_claims", "set_research", "sources_check", "sync", "sync_done", "view", "wait"]
