"""Рендер клипа заданием для агентов (MCP ``render_clip`` / ``render_status``, app/render_tools.py).

Тот же рендер, что ``POST /api/clip-plans/{id}/render`` и ``vvf.py render``: клип со своими настройками
(``app/censor.render_plan``), очередь тяжёлых задач (одно тяжёлое за раз) — внутри. Разница одна: REST ждёт файл
в том же запросе (минуты), а вызов MCP столько не живёт — поэтому рендер идёт в фоне, агент получает ``render_id``
и спрашивает статус.

Задания живут в памяти процесса: после перезапуска сервиса ``render_status`` их не знает — тогда готовый файл виден
по клипу (``get_clip``, рендеры клипа). На один клип — одно активное задание: повторный ``render_clip``, пока
идёт прошлый, возвращает его же.

Ход и отмена (правила MCP из filmcraft ``docs/agents.md`` «Long exports»: прогресс, отмена, etaSeconds). MCP у нас
stateless (ответ на POST, без SSE), поэтому ``notifications/progress`` слать некуда — ход виден в ``render_status``:

* ``stage`` — что делает рендер сейчас (шаг ffmpeg № N, моушн-слои i/n), ``steps_done`` — сколько шагов позади,
  ``stage_progress`` — доля текущего шага, когда она известна (компоновщик пишет ``progress i/n``);
* ``eta_seconds`` — оценка остатка по длительности прошлых рендеров этого процесса (``eta_basis`` — на чём);
* ``cancel(render_id)`` (MCP ``render_cancel``) — остановить: свой дочерний ffmpeg/компоновщик завершается по своему
  PID (никаких «убить по имени»), задание — ``cancelled``. В очереди тяжёлых задач отмена срабатывает, как только
  рендер дойдёт до первого шага. Запуски идут через ``RENDER_RUNNER`` (app/render_exec.py) — тот же перехват, что у
  прохода предпросмотра.
"""

from __future__ import annotations

import collections
import logging
import re
import subprocess
import threading
import time
from typing import Any, Callable
from uuid import uuid4

_log = logging.getLogger(__name__)

ACTIVE = ("queued", "rendering")
KEEP_DONE = 200  # сколько завершённых заданий помнить
KEEP_DURATIONS = 20  # по скольким прошлым рендерам считать eta
TERMINATE_GRACE_SEC = 5.0
POLL_SEC = 0.2
_PROGRESS_RE = re.compile(r"^progress\s+(\d+)\s*/\s*(\d+)")

_jobs: dict[str, dict] = {}
_lock = threading.Lock()
_changed = threading.Condition(_lock)
_cancel: dict[str, threading.Event] = {}
_durations: collections.deque = collections.deque(maxlen=KEEP_DURATIONS)


class RenderCancelled(RuntimeError):
    """Рендер остановлен по ``cancel`` — не ошибка клипа."""


def _default_render(store: Any, clip_id: int) -> dict:
    from app.censor import render_plan

    return render_plan(store, clip_id)


# Тесты подменяют (настоящий рендер — ffmpeg и Node).
render_fn: Callable[[Any, int], dict] = _default_render


def _now() -> float:
    return round(time.time(), 3)


def _brief_clip(clip: dict) -> dict:
    qc = clip.get("qc") if isinstance(clip.get("qc"), dict) else None
    out = {"render_clip_id": clip.get("id"), "render_status": clip.get("status"),
           "duration_sec": clip.get("duration_sec"), "width": clip.get("width"), "height": clip.get("height"),
           "size_bytes": clip.get("size_bytes"), "error": clip.get("error") or ""}
    if clip.get("id"):
        out["video_url"] = f"/media/clips/{clip['id']}"
    if qc is not None:
        out["qc"] = qc
        voice = qc.get("voice") if isinstance(qc.get("voice"), dict) else None
        if voice is not None:
            # Вердикт озвучки — наверх ответа: «озвучка с ошибками: …» не должен потеряться в отчёте QC.
            out["voice"] = voice.get("summary")
            out["voice_ok"] = bool(voice.get("ok"))
    return out


def _public(job: dict) -> dict:
    out = {k: v for k, v in job.items() if not k.startswith("_")}
    if out.get("status") in ACTIVE:
        out.update(_timing(out))
    return out


def _timing(job: dict) -> dict:
    """Сколько идёт и сколько осталось (оценка): медиана прошлых рендеров процесса минус уже прошедшее."""
    started = job.get("started_at")
    elapsed = round(max(0.0, time.time() - float(started)), 1) if started else 0.0
    out: dict = {"elapsed_sec": elapsed, "eta_seconds": None, "eta_basis": "ещё не было рендеров — оценки нет"}
    past = sorted(_durations)
    if past:
        median = past[len(past) // 2]
        out["eta_seconds"] = round(max(5.0, median - elapsed))
        out["eta_basis"] = f"медиана {len(past)} прошлых рендеров сервиса — {median:.0f} с"
    return out


def _trim() -> None:
    done = [j for j in _jobs.values() if j["status"] not in ACTIVE]
    for job in sorted(done, key=lambda j: j["created_at"])[:-KEEP_DONE or None]:
        _jobs.pop(job["render_id"], None)


def last_for(clip_id: int) -> dict | None:
    """Последнее задание рендера клипа (идущее или законченное), пока сервис его помнит."""
    with _lock:
        jobs = [j for j in _jobs.values() if j["clip_id"] == int(clip_id)]
        return _public(max(jobs, key=lambda j: j["created_at"])) if jobs else None


def render_ids(clip_id: int, render_clip_id: int | None) -> dict:
    """Оба номера рендера с подписями (повтор 13.11, RC3: lint_clip давал число 1047, render_status ждал r…)."""
    job = last_for(clip_id)
    out: dict = {}
    if render_clip_id is not None:
        out["render_clip_id"] = int(render_clip_id)
    if job is not None:
        out["render_job_id"] = job["render_id"]
        out["render_job_status"] = job["status"]
    if out:
        out["render_ids_note"] = ("render_clip_id — номер готового рендера в базе (файл /media/clips/N); render_job_id — "
                                  "задание render_clip. render_status принимает любой из них")
    return out


def active_for(clip_id: int) -> dict | None:
    with _lock:
        job = next((j for j in _jobs.values() if j["clip_id"] == int(clip_id) and j["status"] in ACTIVE), None)
        return _public(job) if job else None


def start(store: Any, clip_id: int, requested_by: str = "agent") -> dict:
    """Поставить рендер клипа в фон. Уже идёт — вернуть идущее (``reused``)."""
    clip_id = int(clip_id)
    store.get_clip_plan(clip_id, include_segments=False)  # нет клипа — KeyError сразу, а не в потоке
    with _lock:
        cur = next((j for j in _jobs.values() if j["clip_id"] == clip_id and j["status"] in ACTIVE), None)
        if cur is not None:
            return {**_public(cur), "reused": True}
        job = {"render_id": "r" + uuid4().hex[:10], "clip_id": clip_id, "status": "queued", "requested_by": requested_by,
               "created_at": _now(), "started_at": None, "finished_at": None, "error": "", "result": None,
               "stage": "в очереди", "steps_done": 0, "stage_progress": None, "cancel_requested": False}
        _jobs[job["render_id"]] = job
        _cancel[job["render_id"]] = threading.Event()
        _trim()
    threading.Thread(target=_run, args=(store, job["render_id"]), name=f"render-job-{clip_id}", daemon=True).start()
    return {**_public(job), "reused": False}


def _set(render_id: str, **fields: Any) -> None:
    with _changed:
        job = _jobs.get(render_id)
        if job is not None:
            job.update(fields)
        _changed.notify_all()


def _waiting(render_id: str) -> Callable[[str | None], None]:
    """Колбэк очереди тяжёлых задач: ждёт место или память — «queued» с причиной в ``note``, пошла — «rendering»."""

    def note(text: str | None) -> None:
        if text:
            _set(render_id, status="queued", note=text)
        else:
            _set(render_id, status="rendering", note="")

    return note


class _JobRunner:
    """Перехват запусков рендера (``RENDER_RUNNER``): ffmpeg и компоновщик — своими дочерними процессами, с отменой
    (свой PID: terminate, через ``TERMINATE_GRACE_SEC`` — kill) и ходом (шаги, ``progress i/n`` компоновщика).
    Ошибки — те же, что у обычного запуска (app/render_exec._run_ffmpeg / _run_compositor)."""

    def __init__(self, render_id: str, cancel_event: threading.Event) -> None:
        self.render_id = render_id
        self.cancel = cancel_event
        self.steps = 0

    def ffmpeg(self, args: list[str], timeout: int, cwd: Any = None) -> None:
        from app.render_exec import _safe_error

        code, out, err = self._spawn(args, timeout, cwd, f"шаг ffmpeg {self.steps + 1}")
        if code != 0:
            raise RuntimeError(_safe_error("\n".join(err) or out or "ffmpeg failed"))

    def compositor(self, args: list[str], timeout: int) -> None:
        from app.render_exec import _safe_error

        code, out, err = self._spawn(args, timeout, None, "моушн-слои")
        if code != 0:
            lines = [line for line in err if not line.startswith("progress ")]
            detail = "\n".join(lines[-15:]).strip() or (out or "").strip()[-500:]
            raise RuntimeError(_safe_error(detail or f"компоновщик завершился с кодом {code}"))

    def _spawn(self, args: list[str], timeout: int, cwd: Any, stage: str) -> tuple[int, str, list[str]]:
        if self.cancel.is_set():
            raise RenderCancelled("рендер отменён")
        _set(self.render_id, status="rendering", stage=stage, stage_progress=None, note="")
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                text=True, encoding="utf-8", errors="replace", cwd=cwd)
        err: collections.deque = collections.deque(maxlen=400)
        out: list[str] = []

        def pump_err() -> None:
            for raw in proc.stderr:  # type: ignore[union-attr]
                line = raw.rstrip("\n")
                m = _PROGRESS_RE.match(line)
                if m and int(m.group(2)) > 0:
                    _set(self.render_id, stage_progress=round(int(m.group(1)) / int(m.group(2)), 3),
                         stage=f"{stage} {m.group(1)}/{m.group(2)}")
                err.append(line)

        def pump_out() -> None:
            out.append(proc.stdout.read())  # type: ignore[union-attr]

        threads = [threading.Thread(target=pump_err, daemon=True), threading.Thread(target=pump_out, daemon=True)]
        for t in threads:
            t.start()
        deadline = time.monotonic() + float(timeout)
        try:
            while proc.poll() is None:
                if self.cancel.is_set():
                    self._stop(proc)
                    raise RenderCancelled("рендер отменён")
                if time.monotonic() > deadline:
                    self._stop(proc)
                    raise subprocess.TimeoutExpired(args, timeout)
                self.cancel.wait(POLL_SEC)
        finally:
            for t in threads:
                t.join(timeout=2.0)
        self.steps += 1
        _set(self.render_id, steps_done=self.steps)
        return int(proc.returncode or 0), "".join(out), list(err)

    @staticmethod
    def _stop(proc: subprocess.Popen) -> None:
        """Свой дочерний процесс — по его PID (объект Popen), не по имени."""
        proc.terminate()
        try:
            proc.wait(TERMINATE_GRACE_SEC)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(TERMINATE_GRACE_SEC)


def cancel(render_id: str) -> dict | None:
    """Остановить задание. Идёт — дочерний процесс рендера завершается, задание станет ``cancelled``; в очереди —
    отменится, как только дойдёт до первого шага; уже закончено — как есть. None — нет такого задания."""
    with _changed:
        job = _jobs.get(str(render_id))
        if job is None:
            return None
        if job["status"] in ACTIVE:
            job["cancel_requested"] = True
            event = _cancel.get(job["render_id"])
            if event is not None:
                event.set()
            _changed.notify_all()
        return _public(job)


def _run(store: Any, render_id: str) -> None:
    from app.heavy_queue import on_wait
    from app.render_exec import RENDER_RUNNER

    job = _jobs[render_id]
    event = _cancel.setdefault(render_id, threading.Event())
    # «rendering» — поток взял задание; место в очереди тяжёлых и память он ждёт уже внутри рендера (heavy_slot):
    # пока ждёт — снова «queued» с ``note`` («жду память: свободно X ГБ, нужно ~Y»).
    _set(render_id, status="rendering", started_at=_now(), stage="готовлю рендер")
    token = RENDER_RUNNER.set(_JobRunner(render_id, event))
    try:
        if event.is_set():
            raise RenderCancelled("рендер отменён до начала")
        with on_wait(_waiting(render_id)):
            clip = render_fn(store, job["clip_id"])
    except Exception as exc:  # noqa: BLE001 - любой сбой — статус задания, а не упавший поток
        if event.is_set():
            _finish_cancelled(render_id)
            return
        _log.warning("render job %s (клип %s) failed: %s", render_id, job["clip_id"], exc)
        # KeyError/ValueError — ошибки запроса (как 400 у REST): текст как есть; прочее — с именем исключения.
        text = str(exc) if isinstance(exc, (KeyError, ValueError)) else f"{type(exc).__name__}: {exc}"
        _set(render_id, status="failed", finished_at=_now(), error=text[:500], note="", stage="ошибка")
        _cancel.pop(render_id, None)
        return
    finally:
        RENDER_RUNNER.reset(token)
    result = _brief_clip(clip) if isinstance(clip, dict) else {}
    ok = isinstance(clip, dict) and clip.get("status") == "succeeded"
    if not ok and event.is_set():  # рендер поймал отмену сам и вернул «failed»
        _finish_cancelled(render_id, result)
        return
    if ok and job.get("started_at"):
        _durations.append(max(0.0, time.time() - float(job["started_at"])))
    if ok:
        freezes = workflow_freeze_check(store, job["clip_id"])
        if freezes is not None:
            result["freezes"] = freezes
    _set(render_id, status="done" if ok else "failed", finished_at=_now(), result=result,
         stage="готово" if ok else "ошибка", stage_progress=1.0 if ok else None,
         error="" if ok else (result.get("error") or f"рендер вернул статус {result.get('render_status')}"))
    _cancel.pop(render_id, None)


def _finish_cancelled(render_id: str, result: dict | None = None) -> None:
    _log.info("render job %s отменён", render_id)
    _set(render_id, status="cancelled", finished_at=_now(), error="", note="", stage="отменён", stage_progress=None,
         **({"result": result} if result else {}))
    _cancel.pop(render_id, None)


def workflow_freeze_check(store: Any, clip_id: int) -> dict | None:
    """Работа проекта велит проверять застывшие куски сразу после рендера («Мувик под песню», app/frag_movie.py):
    lint_clip(checks: ["freezes"]) по готовому файлу — в ответ render_status. Нет такой работы — None."""
    try:
        from app.frag_movie import plan_workflow

        if not plan_workflow(store, int(clip_id)).get("freeze_check"):
            return None
        from app import quality_lint as Q

        found = Q.lint_clip(store, int(clip_id), checks=["freezes"], media=True)
    except Exception as exc:  # noqa: BLE001 - проверка — подсказка, рендер уже готов
        return {"ok": None, "error": f"проверка застывших кусков не прошла: {str(exc)[:200]}"}
    items = [f for f in found.get("findings") or [] if f.get("check") == "freezes"]
    return {"ok": not any(f.get("severity") == "warn" for f in items), "count": len(items), "findings": items[:8],
            "note": ("застывших кусков ≥ 0.6 с нет" if not items else
                     "есть застывшие куски — поправь (скорость куска, пауза под текст, fps записи) и перерендерь")}


def get(render_id: str) -> dict | None:
    with _lock:
        job = _jobs.get(str(render_id))
        return _public(job) if job else None


def wait(render_id: str, timeout: float) -> dict | None:
    """Статус задания; пока оно активно — ждать до ``timeout`` секунд (длинный опрос)."""
    deadline = time.monotonic() + max(0.0, float(timeout))
    with _changed:
        while True:
            job = _jobs.get(str(render_id))
            if job is None or job["status"] not in ACTIVE:
                return _public(job) if job else None
            left = deadline - time.monotonic()
            if left <= 0:
                return _public(job)
            _changed.wait(left)


def reset() -> None:
    """Для тестов."""
    with _lock:
        _jobs.clear()
        _cancel.clear()
        _durations.clear()
