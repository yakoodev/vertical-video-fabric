"""ИИ-видео: дубли видео плана и их оценка (docs/research/freevideo-pipeline.md, платные приёмы).

* **Дубли.** Настройка проекта (``app/aivideo_options.py``): ``fixed`` — N дублей каждого плана в одной
  карточке (по умолчанию 1, советуем 2); ``rescue`` — дубль 1 и запасной дубль 2, который снимается, только
  если дубль 1 набрал меньше порога (7). Запасной входит в сумму карточки (владелец видит максимум), не
  понадобился — запуск отменяется без денег. Всё платное идёт обычной карточкой этапа video и проверкой
  денег перед каждой оплатой (``_preflight``); сами по себе дубли ничего не заказывают.
* **Оценка.** После каждого дубля — локальная проверка (``app/aivideo_takecheck.py``, бесплатно) и, если
  есть ключ, Gemini: 6 кадров, лица / руки / движение / тот же вид, есть ли субтитры и надписи (тогда
  оценка не выше 3), что исправить (``fix``). Оценка дубля — Gemini (с поправкой на ✗ локальной проверки),
  без Gemini — локальная.
* **Выбор.** Лучший дубль плана становится выбранной версией. Цепочка сцепленных хвостом планов (старт
  продолжения — кадр видео прошлого): дубль k продолжения снимается с хвоста дубля k прошлого плана, и
  выбирается сочетание, у которого ХУДШАЯ оценка наибольшая.
* **Пересъёмка** (кнопка «Переснять» у плана): новый дубль с заметкой ``fix`` прошлой оценки, вместе с
  зависимыми продолжениями (их старт — хвост этого видео) — своей карточкой владельцу.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from app import aivideo as V
from app import aivideo_options as AO

TAKE_FIELDS = ("take", "takes", "rescue", "take_group", "take_batch", "fix_note", "prompt_v", "parent_video_ref_id")
LOCAL_FAIL_CAP = 4.0  # Gemini доволен, а локальная проверка нашла ✗ (чёрный кадр, застывание, склейка) — не выше
TEXT_CAP = 3.0  # в кадрах субтитры или надписи — не выше

RUBRIC_PROMPT = """\
Дополнительно оцени по шкале 0–10 (10 — идеально; если лиц или рук в кадре нет — 10): faces — лица
(не плывут, не пластиковые, глаза и рот на месте), hands — руки и пальцы, motion — движение (плавное,
без рывков и «каши», физика), appearance — персонажи выглядят так же, как на каноне, во всех кадрах.
text_present — есть ли в кадрах субтитры, надписи или буквы (true/false). fix — одна короткая фраза
по-английски: что дописать в промпт при пересъёмке, чтобы исправить главную проблему (пусто, если нечего)."""
RUBRIC_KEYS = ("faces", "hands", "motion", "appearance")


def rubric_schema() -> dict:
    props = {k: {"type": "number"} for k in RUBRIC_KEYS}
    props.update({"text_present": {"type": "boolean"}, "fix": {"type": "string"}})
    return props


def apply_rubric(data: dict, score: float) -> tuple[float, dict]:
    """Ответ Gemini → (итоговая оценка, {rubric, text_present, fix}). Нет оценок по пунктам — оценка как есть."""
    subs = {}
    for key in RUBRIC_KEYS:
        try:
            if data.get(key) is not None:
                subs[key] = max(0.0, min(10.0, float(data[key])))
        except (TypeError, ValueError):
            continue
    final = float(score)
    if subs:
        final = min(final, round(sum(subs.values()) / len(subs), 1))
    text = bool(data.get("text_present"))
    if text:
        final = min(final, TEXT_CAP)
    extra = {"rubric": subs, "text_present": text, "fix": str(data.get("fix") or "").strip()[:300]}
    return round(final, 1), extra


# --------------------------------------------------------------------------- #
# Оценка дубля
# --------------------------------------------------------------------------- #


def take_score(ref: dict | None) -> dict:
    """{score, source gemini|local|none, verdict ✗/!/✓, fix}. Gemini — с поправкой на ✗ локальной проверки."""
    if not ref:
        return {"score": None, "source": "none", "verdict": None, "fix": ""}
    qa = ref.get("score") or {}
    local = ref.get("takecheck") or {}
    verdict = local.get("verdict")
    fix = ""
    if qa.get("kind") == "video_qa" and not qa.get("error") and qa.get("score") is not None:
        score = float(qa["score"])
        if verdict == "✗":
            score = min(score, LOCAL_FAIL_CAP)
        fix = qa.get("fix") or qa.get("note") or ""
        source = "gemini"
    elif local.get("score") is not None:
        score, source = float(local["score"]), "local"
    else:
        return {"score": None, "source": "none", "verdict": verdict, "fix": ""}
    if not fix and local:
        bad = [l["text"] for l in local.get("lines") or [] if l.get("mark") in ("✗", "!")]
        fix = "; ".join(bad[:2])
    return {"score": round(score, 1), "source": source, "verdict": verdict, "fix": fix}


def _job_of(store: Any, ref: dict) -> dict | None:
    from app.aivideo_jobs import get_job

    if not ref.get("job_id"):
        return None
    try:
        return get_job(store, int(ref["job_id"]))
    except KeyError:
        return None


def takes_view(store: Any, project_id: int, shot: dict) -> list[dict]:
    """Все видео-версии плана как дубли: номер, оценка, локальная проверка, выбран ли."""
    out = []
    for ref in V.list_refs(store, project_id, "shot", int(shot["id"]), "shot_video"):
        job = _job_of(store, ref) or {}
        params = job.get("params") or {}
        s = take_score(ref)
        out.append({"ref_id": ref["id"], "version": ref["version"], "take": int(params.get("take") or 1),
                    "rescue": bool(params.get("rescue")), "selected": ref["selected"], "stale": ref["stale"],
                    "url": ref["url"], "score": s["score"], "source": s["source"], "verdict": s["verdict"],
                    "fix": s["fix"], "lines": (ref.get("takecheck") or {}).get("lines") or [],
                    "rubric": (ref.get("score") or {}).get("rubric") or {},
                    "text_present": bool((ref.get("score") or {}).get("text_present"))})
    return out


def fix_note_for(store: Any, project_id: int, shot: dict) -> str:
    """Заметка для пересъёмки: что исправить по оценке выбранного видео плана (пусто — нечего)."""
    ref = V.selected_ref(store, project_id, "shot", int(shot["id"]), "shot_video")
    s = take_score(ref)
    return s["fix"] if s["score"] is not None else ""


# --------------------------------------------------------------------------- #
# Выбор: лучший дубль, сочетание цепочки с наибольшей худшей оценкой
# --------------------------------------------------------------------------- #


def choose_best(takes: list[dict]) -> dict | None:
    scored = [t for t in takes if t.get("score") is not None]
    if not scored:
        return None
    return max(scored, key=lambda t: (float(t["score"]), -int(t.get("take") or 1)))


def choose_chain(options: list[list[dict]], compatible: Any = None) -> list[dict] | None:
    """Сочетание дублей цепочки планов: по одному на план, соседние совместимы (``compatible(prev, cur)``),
    наибольшая ХУДШАЯ оценка; при равной — наибольшая сумма. Нет совместимого сочетания — None."""
    compatible = compatible or (lambda a, b: True)
    if not options or any(not opts for opts in options):
        return None

    def score(t: dict) -> float:
        return float(t["score"]) if t.get("score") is not None else 0.0

    # 1) Наибольшая худшая оценка (узкое место пути) — динамикой по планам.
    best_min = [score(t) for t in options[0]]
    for k in range(1, len(options)):
        cur = []
        for t in options[k]:
            prev = [best_min[i] for i, p in enumerate(options[k - 1]) if best_min[i] >= 0 and compatible(p, t)]
            cur.append(min(max(prev), score(t)) if prev else -1.0)
        best_min = cur
    bottleneck = max(best_min)
    if bottleneck < 0:
        return None
    # 2) Среди путей не хуже узкого места — наибольшая сумма (точно: только дубли с оценкой ≥ узкого места).
    allowed = [[t for t in opts if score(t) >= bottleneck] for opts in options]
    total = [(score(t), [t]) for t in allowed[0]]
    for k in range(1, len(allowed)):
        nxt = []
        for t in allowed[k]:
            cands = [(s, path) for (s, path), p in zip(total, allowed[k - 1]) if path and compatible(p, t)]
            if cands:
                s, path = max(cands, key=lambda c: c[0])
                nxt.append((s + score(t), path + [t]))
            else:
                nxt.append((float("-inf"), []))
        total = nxt
    s, path = max(total, key=lambda c: c[0])
    return path if path else None


def _batch_takes(store: Any, batch: str, shot_id: int) -> tuple[list[dict], bool]:
    """Готовые дубли плана из партии ``batch`` и «все ли дубли партии уже решены» (ни один не ждёт и не идёт)."""
    from app.aivideo_budget import OPEN

    rows = store.db.query_all("SELECT id, status, result_ref_id, params_json FROM aiv_gen_jobs WHERE kind = 'video' "
                              "AND target_type = 'shot' AND target_id = ? AND params_json LIKE ?",
                              (int(shot_id), f'%"take_batch": "{batch}"%'))
    pending = any(r["status"] in OPEN + ("held",) for r in rows)
    takes = []
    for r in rows:
        if r["status"] != "done" or not r["result_ref_id"]:
            continue
        try:
            ref = V.get_ref(store, int(r["result_ref_id"]))
        except KeyError:
            continue
        params = V._loads(r["params_json"], {})
        s = take_score(ref)
        takes.append({"ref": ref, "ref_id": int(ref["id"]), "take": int(params.get("take") or 1),
                      "parent": params.get("parent_video_ref_id"), "score": s["score"]})
    return takes, not pending


def settle(store: Any, job: dict) -> dict | None:
    """После дубля: выбрать лучший дубль плана; у цепочки, сцепленной хвостом, — лучшее сочетание по всей
    цепочке, когда все её дубли этой партии готовы. Возвращает {shot_id: ref_id} выбранного."""
    from app.aivideo_jobs import _is_chain
    from app.aivideo_prompts import tail_mode, tail_start_ref

    batch = str((job.get("params") or {}).get("take_batch") or "")
    if not batch or job.get("target_type") != "shot":
        return None
    shot = V.get_shot(store, int(job["target_id"]))
    project_id = int(job["project_id"])
    shots = V.list_shots(store, int(shot["script_id"]))
    n = next(i for i, s in enumerate(shots) if int(s["id"]) == int(shot["id"]))
    tail = tail_mode(store, project_id, shot.get("script_id"))
    # Цепочка: планы, сцепленные хвостом видео (у моделей с конечным кадром планы независимы).
    lo = hi = n
    if tail:
        while lo > 0 and _is_chain(shots[lo], shots[lo - 1]):
            lo -= 1
        while hi + 1 < len(shots) and _is_chain(shots[hi + 1], shots[hi]) and shots[hi + 1].get("needs_motion"):
            hi += 1
    chain = shots[lo:hi + 1]
    options, ready = [], True
    for s in chain:
        takes, done = _batch_takes(store, batch, int(s["id"]))
        if not takes:
            sel = V.selected_ref(store, project_id, "shot", int(s["id"]), "shot_video")
            if sel and sel.get("asset_id"):
                takes = [{"ref": sel, "ref_id": int(sel["id"]), "take": 1, "parent": None,
                          "score": take_score(sel)["score"]}]
        ready = ready and done
        options.append(takes)
    chosen: list[dict] | None = None
    if ready and len(chain) > 1:
        chosen = choose_chain(options, lambda p, t: not t.get("parent") or int(t["parent"]) == int(p["ref_id"]))
    if not chosen:  # цепочка ещё снимается (или сочетания нет) — лучший дубль этого плана
        own = options[n - lo]
        best = choose_best(own) or (own[-1] if own else None)
        chosen = None if best is None else [best]
        chain = [shot]
    if not chosen:
        return None
    picked = {}
    for s, take in zip(chain, chosen):
        if not take["ref"]["selected"]:
            V.select_ref(store, int(take["ref_id"]))
        picked[int(s["id"])] = int(take["ref_id"])
    for k, s in enumerate(chain[1:], 1):  # старт продолжения — хвост ВЫБРАННОГО видео прошлого
        if tail:
            tail_start_ref(store, project_id, chain[k - 1], s)
    return picked


def parent_take(store: Any, job: dict, prev: dict) -> dict | None:
    """Дубль прошлого плана с тем же номером из той же партии дублей (готовый) — старт дубля продолжения. Запасные
    дубли (rescue) так не ветвятся: продолжение снимается с ВЫБРАННОГО (лучшего) видео прошлого плана — None."""
    batch = str(job["params"].get("take_batch") or "")
    take = int(job["params"].get("take") or 1)
    rows = store.db.query_all("SELECT status, result_ref_id, params_json FROM aiv_gen_jobs WHERE kind = 'video' AND "
                              "target_type = 'shot' AND target_id = ? AND params_json LIKE ? ORDER BY id DESC",
                              (int(prev["id"]), f'%"take_batch": "{batch}"%'))
    if job["params"].get("rescue") or any(V._loads(r["params_json"], {}).get("rescue") for r in rows):
        return None
    for row in rows:
        if row["status"] == "done" and int(V._loads(row["params_json"], {}).get("take") or 1) == take \
                and row["result_ref_id"]:
            try:
                return V.get_ref(store, int(row["result_ref_id"]))
            except KeyError:
                return None
    return None


# --------------------------------------------------------------------------- #
# Запасной дубль: снимать ли
# --------------------------------------------------------------------------- #


def gate(store: Any, job: dict) -> str | None:
    """Запасной дубль (``rescue``) перед запуском: «wait» — дубль 1 ещё снимается/проверяется; «skip» — дубль 1
    хорош, запасной отменён без денег; None — снимаем (дубль 1 ниже порога или упал), заметка ``fix`` — в запуск."""
    import json

    from app.aivideo_budget import OPEN
    from app.aivideo_jobs import _cas

    params = job.get("params") or {}
    if not params.get("rescue") or job.get("status") != "approved":
        return None
    group = str(params.get("take_group") or "")
    rows = store.db.query_all("SELECT id, status, result_ref_id, params_json FROM aiv_gen_jobs WHERE kind = 'video' "
                              "AND id != ? AND params_json LIKE ?", (int(job["id"]), f'%"take_group": "{group}"%'))
    first = [r for r in rows if not V._loads(r["params_json"], {}).get("rescue")]
    if any(r["status"] in OPEN + ("held",) for r in first):
        return "wait"
    threshold = float(AO.get_options(store, int(job["project_id"]))["take_threshold"])
    scores = []
    for r in first:
        if r["status"] == "done" and r["result_ref_id"]:
            try:
                scores.append(take_score(V.get_ref(store, int(r["result_ref_id"]))))
            except KeyError:
                continue
    best = max((s for s in scores if s["score"] is not None), key=lambda s: s["score"], default=None)
    if best is not None and best["score"] >= threshold:
        _cas(store, int(job["id"]), ("approved",), status="cancelled", cost_rub=0.0, cost_source="free",
             error=f"запасной дубль не понадобился: дубль 1 — {best['score']:g}/10 (порог {threshold:g}), не списано")
        return "skip"
    if best is not None and best.get("fix") and not params.get("fix_note"):
        store.db.execute("UPDATE aiv_gen_jobs SET params_json = ? WHERE id = ?",
                         (json.dumps({**params, "fix_note": best["fix"][:300]}, ensure_ascii=False), int(job["id"])))
    return None


# --------------------------------------------------------------------------- #
# План этапа video: дубли
# --------------------------------------------------------------------------- #


def expand_takes(store: Any, project_id: int, items: list[dict], explicit: bool = False) -> list[dict]:
    """Элементы видео планов → дубли по настройке проекта (одна партия ``take_batch`` на запрос). Заблокированные
    элементы — как есть. При явной пересъёмке — заметка ``fix`` прошлой оценки плана."""
    options = AO.get_options(store, project_id)
    takes = AO.takes_plan(options)
    batch = uuid4().hex[:12]
    out: list[dict] = []
    for item in items:
        if item.get("blocked") or item.get("kind") != "video" or item.get("target_type") != "shot":
            out.append(item)
            continue
        base = {**item, "prompt_v": AO.PROMPT_VERSION}
        if explicit:
            note = fix_note_for(store, project_id, V.get_shot(store, int(item["target_id"])))
            if note:
                base["fix_note"] = note
        if len(takes) == 1:
            out.append(base)
            continue
        group = f"{batch}:{item['target_id']}"
        for t in takes:
            label = item["label"] + (f" · запасной дубль (если оценка < {options['take_threshold']:g})" if t["rescue"]
                                     else f" · дубль {t['take']}/{len([x for x in takes if not x['rescue']])}")
            out.append({**base, "take": t["take"], "takes": len(takes), "rescue": t["rescue"], "take_group": group,
                        "take_batch": batch, "label": label})
    return out


def takes_notes(items: list[dict]) -> list[str]:
    """Строки оценки: сколько стоят дубли сверх первого и запасные дубли."""
    extra = [i for i in items if int(i.get("take") or 1) > 1 and not i.get("rescue")]
    rescue = [i for i in items if i.get("rescue")]
    out = []
    if extra:
        out.append(f"дубли: +{len(extra)} шт. ≈ +{sum(i['estimate_rub'] for i in extra):.2f} ₽ (лучший по оценке "
                   "станет выбранным)")
    if rescue:
        out.append(f"запасные дубли: до +{sum(i['estimate_rub'] for i in rescue):.2f} ₽ — снимаются, только если "
                   "первый дубль ниже порога; не понадобились — не списываются")
    return out


def reshoot_items(store: Any, shot_id: int) -> list[str]:
    """План и зависимые продолжения (их старт — хвост этого видео) — что переснять вместе."""
    from app.aivideo_jobs import _is_chain
    from app.aivideo_prompts import tail_mode

    shot = V.get_shot(store, int(shot_id))
    shots = V.list_shots(store, int(shot["script_id"]))
    n = next(i for i, s in enumerate(shots) if int(s["id"]) == int(shot["id"]))
    project_id = int(V.get_script(store, int(shot["script_id"]), with_shots=False)["project_id"])
    items = [f"shot:{shot['id']}:shot_video"]
    if tail_mode(store, project_id, shot.get("script_id")):
        k = n + 1
        while k < len(shots) and _is_chain(shots[k], shots[k - 1]) and shots[k].get("needs_motion"):
            items.append(f"shot:{shots[k]['id']}:shot_video")
            k += 1
    return items


def reshoot(store: Any, shot_id: int, requested_by: str = "ui") -> dict:
    """«Переснять»: новый дубль с заметкой прошлой оценки + зависимые продолжения — обычной карточкой этапа
    video (оценка, потолки, «Разрешить» владельца). Сухой прогон — сразу, 0 ₽."""
    from app import aivideo_gen as G

    shot = V.get_shot(store, int(shot_id))
    script = V.get_script(store, int(shot["script_id"]), with_shots=False)
    items = reshoot_items(store, shot_id)
    note = fix_note_for(store, int(script["project_id"]), shot)
    return G.request_stage(store, int(script["project_id"]), "video", int(script["id"]), items, regenerate=True,
                           requested_by=requested_by,
                           note=(f"пересъёмка плана {shot['idx']}" + (f": {note}" if note else ""))[:300])
