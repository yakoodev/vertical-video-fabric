"""Наш клип против референса цифрами и лист «референс против нашего». Идея — ReelMimic ``fingerprint.py`` /
``compare.py`` / ``clip_strip.py --vs`` (MIT), код и пороги свои.

«Отпечаток» ролика — одни и те же замеры одной и той же меркой для референса и нашего рендера:

* склейки — ``tools/amv/shots`` (гистограмма цвета, вспышки не склейка; как в разборе референса) → склеек в минуту,
  средний и медианный план, самый длинный;
* камера по планам — ``app/references_camera.shot_moves`` → доля планов с движением и чем двигается;
* надписи — ``app/references_camera.text_density`` (грубая оценка по картинке, не распознавание);
* громкость — ebur128 (``app/clip_qc.measure_loudness``).

У референса склейки и камера берутся из его разбора (``analysis``), остальное считается один раз и кэшируется
в папке референса (``fingerprint.json``); у нашего рендера — ``runtime/reference_compare/render_<id>.json``.
Рендера нет — сравнение по плану (стыки кусков), камера, надписи и громкость тогда не сравниваются.

Находки — формат ``clip_qc.finding``: ✓ похоже / ! расходится, «у рефа … у тебя … → что сделать с числами».
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------- пороги (один блок)
CUT_TOL = 0.25  # склеек в минуту / средний план: расхождение больше 25 % — !
CAMERA_TOL = 0.20  # доля планов с движением камеры: больше 20 п. п. — !
TEXT_TOL = 0.25  # доля кадров с надписью: больше 25 п. п. — !
LOUD_TOL = 2.0  # LU
SERVICE_LUFS, SERVICE_LUFS_OK = -14.0, 2.0  # цель сервиса: у нас в ней — громкость не правим даже против рефа
SHEET_ROWS, SHEET_MAX_ROWS = 6, 12
SHEET_TILE_H = 260
FP_VERSION = 1
MAX_SCAN_SEC = 600.0

LABELS = {"cut_rate": "Склейки в минуту", "shot_len": "Длина плана", "camera": "Камера", "text": "Надписи",
          "loudness": "Громкость"}


class CompareError(ValueError):
    pass


def _dir() -> Path:
    from app.settings import settings

    folder = Path(settings.runtime_dir) / "reference_compare"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _stamp(path: Path) -> dict:
    st = path.stat()
    return {"size": st.st_size, "mtime": int(st.st_mtime), "v": FP_VERSION}


def _cached(cache: Path, stamp: dict) -> dict | None:
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("stamp") == stamp else None


def shot_stats(cut_times: list[float], duration: float) -> dict:
    """Склейки → ``{cuts, cuts_per_min, shot_mean, shot_median, shot_max, shot_max_at}``."""
    import numpy as np

    cuts = sorted(float(t) for t in cut_times if 0 < float(t) < duration)
    edges = [0.0, *cuts, float(duration)]
    lens = np.diff(edges) if duration > 0 else np.array([0.0])
    longest = int(np.argmax(lens)) if lens.size else 0
    return {"cuts": len(cuts), "duration": round(float(duration), 2),
            "cuts_per_min": round(len(cuts) / max(duration, 0.1) * 60, 1),
            "shot_mean": round(float(lens.mean()), 2), "shot_median": round(float(np.median(lens)), 2),
            "shot_max": round(float(lens.max()), 2), "shot_max_at": round(float(edges[longest]), 2)}


def detect_cuts(path: Path, duration: float) -> list[float]:
    """Склейки файла той же меркой, что у разбора референса (``references_analyze._cuts_without_audio``)."""
    from app import references_analyze as RA

    shots = RA._amv("shots")
    window = min(duration, MAX_SCAN_SEC)
    src_fps = float(RA._amv("media").probe(path).get("fps") or 25.0)
    scan_fps = min(30.0, src_fps) if window <= RA.FULL_FPS_SEC else 10.0
    F = shots.scan_video(path, fps=scan_fps if abs(scan_fps - src_fps) > 0.5 else None, dur=window)
    if len(F["luma"]) < 2:
        return []
    cuts, _flashes = RA._cuts_without_audio(F)
    return [round(float(t), 3) for t in cuts]


def fingerprint(path: Path, *, cut_times: list[float] | None = None, camera: dict | None = None,
                duration: float | None = None, cache: Path | None = None) -> dict:
    """Отпечаток файла (см. модуль). ``cut_times``/``camera`` — уже посчитанные (разбор референса)."""
    from app.clip_qc import measure_loudness, probe
    from app.references_camera import shot_moves, text_density

    path = Path(path)
    stamp = _stamp(path)
    if cache is not None:
        hit = _cached(cache, stamp)
        if hit is not None and (cut_times is None or hit.get("cut_times") == [round(float(t), 3) for t in cut_times]):
            return hit
    info = probe(path)
    dur = float(duration or info["duration"] or 0)
    if dur <= 0:
        raise CompareError(f"у файла {path.name} нет длины")
    dur = min(dur, MAX_SCAN_SEC)
    cuts = [round(float(t), 3) for t in cut_times] if cut_times is not None else detect_cuts(path, dur)
    fp: dict[str, Any] = {"stamp": stamp, "basis": "file", "duration": round(dur, 2), "cut_times": cuts[:400],
                          "shots": shot_stats(cuts, dur), "width": info["width"], "height": info["height"]}
    try:
        fp["camera"] = camera if camera and camera.get("shots") is not None and not camera.get("error") \
            else shot_moves(path, cuts, dur)
    except Exception as exc:  # noqa: BLE001 - без камеры остальное сравнимо
        fp["camera"] = {"error": str(exc)[:200]}
    try:
        fp["text"] = text_density(path, info)
    except Exception as exc:  # noqa: BLE001
        fp["text"] = {"error": str(exc)[:200]}
    loud = measure_loudness(path) if info["has_audio"] else None
    fp["loudness"] = ({"integrated_lufs": loud.get("integrated_lufs"), "lra_lu": loud.get("lra_lu")} if loud
                      else {"integrated_lufs": None, "silent": not info["has_audio"]})
    if cache is not None:
        cache.write_text(json.dumps(fp, ensure_ascii=False), encoding="utf-8")
    return fp


# =============================================================== цели: референс и наш клип


def pick_reference(store: Any, clip_plan_id: int, reference_id: Any = None) -> dict:
    """Референс сравнения: названный (того же проекта) или главный/первый готовый видео-референс проекта клипа."""
    from app import references as R
    from app.asset_scope import clip_project

    project_id = clip_project(store, int(clip_plan_id))
    if reference_id not in (None, ""):
        try:
            ref = R.get_reference(store, int(reference_id))
        except (KeyError, TypeError, ValueError) as exc:
            raise CompareError(f"нет референса {reference_id} (references_list)") from exc
        if project_id is not None and int(ref["project_id"]) != int(project_id):
            raise CompareError(f"референс #{ref['id']} из проекта #{ref['project_id']}, а клип — из #{project_id}")
    else:
        if project_id is None:
            raise CompareError("клип не в проекте — назови reference_id")
        ready = [r for r in R.list_references(store, int(project_id))
                 if r["kind"] == "video" and r["status"] == "ready"]
        if not ready:
            raise CompareError("у проекта нет готового видео-референса — владелец добавляет их во вкладке «Референсы»")
        ref = next((r for r in ready if r.get("pinned")), ready[0])
    if ref["kind"] != "video" or ref["status"] != "ready":
        raise CompareError(f"референс #{ref['id']} — {ref['kind']}, {ref['status']}: сравнивать можно готовое видео")
    if R.media_path(ref) is None:
        raise CompareError(f"файла референса #{ref['id']} нет на диске — разбери заново")
    return ref


def project_video_refs(store: Any, clip_plan_id: int) -> list[dict]:
    """Готовые видео-референсы проекта клипа — выбор в UI: ``[{id, title, pinned, summary}]``."""
    from app import references as R
    from app.asset_scope import clip_project

    project_id = clip_project(store, int(clip_plan_id))
    if project_id is None:
        return []
    return [{"id": int(r["id"]), "title": r.get("title") or f"референс #{r['id']}", "pinned": bool(r.get("pinned")),
             "summary": (r.get("analysis") or {}).get("summary") or ""}
            for r in R.list_references(store, int(project_id)) if r["kind"] == "video" and r["status"] == "ready"]


def reference_fingerprint(ref: dict) -> dict:
    from app import references as R

    a = ref.get("analysis") or {}
    path = R.media_path(ref)
    assert path is not None
    fp = fingerprint(path, cut_times=a.get("cut_times"), camera=a.get("camera"),
                     duration=a.get("scanned_sec") or a.get("duration"),
                     cache=R.ref_dir(int(ref["id"])) / "fingerprint.json")
    fp["reference_id"] = int(ref["id"])
    return fp


def latest_render(store: Any, clip_plan_id: int) -> tuple[dict | None, Path | None]:
    from app.quality_lint import _latest_render_file

    return _latest_render_file(store, int(clip_plan_id))


def clip_fingerprint(store: Any, clip_plan_id: int) -> dict:
    """Отпечаток нашего клипа: последний готовый рендер, без него — план (стыки кусков)."""
    from app.quality_lint import render_is_stale
    from app.tool_core import clip_timeline

    clip, path = latest_render(store, clip_plan_id)
    if clip is not None and path is not None:
        fp = fingerprint(path, cache=_dir() / f"render_{int(clip['id'])}.json")
        fp.update(basis="render", render_clip_id=int(clip["id"]),
                  render_stale=bool(render_is_stale(store, int(clip_plan_id), clip)))
        return fp
    timeline = clip_timeline(store, int(clip_plan_id))
    duration = float(timeline["duration"] or 0)
    if duration <= 0:
        raise CompareError("у клипа нет кусков — сравнивать нечего")
    cuts = [float(p["clip_start"]) for p in timeline["pieces"][1:]]
    return {"basis": "plan", "duration": round(duration, 2), "cut_times": cuts, "shots": shot_stats(cuts, duration)}


# =============================================================== сравнение


def _finding(check: str, status: str, text: str, **extra: Any) -> dict:
    from app.clip_qc import finding

    out = finding(check, status, text, **extra)
    out["label"] = LABELS.get(check, check)
    return out


def _times_word(n: float) -> str:
    return f"в {n:.1f} раза"


def compare(ours: dict, ref: dict) -> tuple[list[dict], list[str]]:
    """Два отпечатка → находки (✓ похоже / ! расходится) и что не сравнивалось."""
    from app.references_camera import MOVE_LABELS

    out: list[dict] = []
    skipped: list[str] = []
    so, sr = ours["shots"], ref["shots"]
    dur = so["duration"]
    # -- склейки в минуту
    co, cr = so["cuts_per_min"], sr["cuts_per_min"]
    if cr <= 0 and co <= 0:
        out.append(_finding("cut_rate", "ok", "склеек нет ни у рефа, ни у тебя — один план"))
    else:
        rel = abs(co - cr) / max(cr, co, 1e-6)
        want = round(cr * dur / 60)
        if rel <= CUT_TOL:
            out.append(_finding("cut_rate", "ok", f"склеек в минуту: у рефа {cr:g}, у тебя {co:g} — похоже "
                                f"(допуск ±{CUT_TOL * 100:.0f} %)", value=co, limit=cr, unit="склеек/мин"))
        elif co < cr:
            out.append(_finding("cut_rate", "warn", f"склеек в минуту: у рефа {cr:g}, у тебя {co:g} "
                                f"({_times_word(cr / max(co, 0.1))} реже) → режь чаще: ≈ {want} склеек на твои {dur:g} с "
                                f"вместо {so['cuts']}", value=co, limit=cr, unit="склеек/мин"))
        else:
            out.append(_finding("cut_rate", "warn", f"склеек в минуту: у рефа {cr:g}, у тебя {co:g} "
                                f"({_times_word(co / max(cr, 0.1))} чаще) → дай планам дышать: ≈ {want} склеек на "
                                f"твои {dur:g} с вместо {so['cuts']}", value=co, limit=cr, unit="склеек/мин"))
    # -- длина плана
    mo, mr = so["shot_mean"], sr["shot_mean"]
    rel = abs(mo - mr) / max(mo, mr, 1e-6)
    line = (f"у рефа склейка раз в {mr:.1f} с (медиана {sr['shot_median']:.1f}), у тебя раз в {mo:.1f} с "
            f"(медиана {so['shot_median']:.1f})")
    if rel <= CUT_TOL:
        out.append(_finding("shot_len", "ok", line + " — похоже", value=mo, limit=mr, unit="с"))
    elif mo > mr:
        tip = f" — самый длинный у тебя {so['shot_max']:.1f} с с {so['shot_max_at']:.1f} с" if so["shot_max"] > 2 * mr else ""
        out.append(_finding("shot_len", "warn", line + f" → режь чаще: план ≈ {mr:.1f} с" + tip,
                            t=so["shot_max_at"] if tip else None, value=mo, limit=mr, unit="с"))
    else:
        out.append(_finding("shot_len", "warn", line + f" → планы длиннее: ≈ {mr:.1f} с, склей соседние",
                            value=mo, limit=mr, unit="с"))
    if ours.get("basis") == "plan":
        skipped.append("рендера нет — склейки по стыкам кусков плана; камера, надписи и громкость не сравнивались "
                       "(render_clip → render_status, потом снова)")
        return out, skipped
    # -- камера
    cam_o, cam_r = ours.get("camera") or {}, ref.get("camera") or {}
    if cam_o.get("moving_share") is None or cam_r.get("moving_share") is None:
        skipped.append("камера — не судили (короткие планы, ровная картинка или сбой потока)")
    else:
        po, pr = cam_o["moving_share"], cam_r["moving_share"]
        top = next((k for k in cam_r.get("share") or {} if k != "static"), None)
        top_txt = f" (чаще {MOVE_LABELS.get(top, top)} — {cam_r['share'][top] * 100:.0f} %)" if top else ""
        n_shots = max(1, int(cam_o.get("judged") or 1))
        line = f"у рефа камера двигается в {pr * 100:.0f} % планов{top_txt}, у тебя в {po * 100:.0f} %"
        if abs(po - pr) <= CAMERA_TOL:
            out.append(_finding("camera", "ok", line + " — похоже", value=round(po * 100), limit=round(pr * 100),
                                unit="% планов"))
        elif po < pr:
            add = max(1, round((pr - po) * n_shots))
            move = MOVE_LABELS.get(top, "наезд") if top else "наезд"
            out.append(_finding("camera", "warn", line + f" → добавь движение ({move}) в {add} из {n_shots} планов "
                                "(camera_preset / set_camera)", value=round(po * 100), limit=round(pr * 100),
                                unit="% планов"))
        else:
            calm = max(1, round((po - pr) * n_shots))
            out.append(_finding("camera", "warn", line + f" → оставь камеру стоять в {calm} из {n_shots} планов",
                                value=round(po * 100), limit=round(pr * 100), unit="% планов"))
    # -- надписи
    to, tr = (ours.get("text") or {}).get("frames_share"), (ref.get("text") or {}).get("frames_share")
    if to is None or tr is None:
        skipped.append("надписи — кадры не сняты")
    else:
        line = f"надписи (оценка по картинке) у рефа в {tr * 100:.0f} % кадров, у тебя в {to * 100:.0f} %"
        if abs(to - tr) <= TEXT_TOL:
            out.append(_finding("text", "ok", line + " — похоже", value=round(to * 100), limit=round(tr * 100),
                                unit="% кадров"))
        elif to < tr:
            out.append(_finding("text", "warn", line + f" → текста больше: надпись или субтитры ещё в "
                                f"≈ {(tr - to) * dur:.0f} с ролика", value=round(to * 100), limit=round(tr * 100),
                                unit="% кадров"))
        else:
            out.append(_finding("text", "warn", line + f" → текста меньше: убери надписи с ≈ {(to - tr) * dur:.0f} с "
                                "ролика (оставь главное)", value=round(to * 100), limit=round(tr * 100),
                                unit="% кадров"))
        skipped.append("надписи — грубая оценка по контрастным строкам, не распознавание: кегль и смысл — глазами")
    # -- громкость
    lo, lr = (ours.get("loudness") or {}).get("integrated_lufs"), (ref.get("loudness") or {}).get("integrated_lufs")
    if lo is None or lr is None:
        skipped.append("громкость — у одного из роликов нет звука")
    else:
        diff = lo - lr
        line = f"у рефа {lr:.1f} LUFS, у тебя {lo:.1f} LUFS"
        in_target = abs(lo - SERVICE_LUFS) <= SERVICE_LUFS_OK
        if abs(diff) <= LOUD_TOL:
            out.append(_finding("loudness", "ok", line + " — похоже", value=lo, limit=lr, unit="LUFS"))
        elif in_target:
            out.append(_finding("loudness", "ok", line + f" — у тебя цель сервиса {SERVICE_LUFS:g} ± "
                                f"{SERVICE_LUFS_OK:g}, площадка выровняет обоих; не правь", value=lo, limit=lr,
                                unit="LUFS"))
        else:
            what = "громче" if diff < 0 else "тише"
            out.append(_finding("loudness", "warn", line + f" → сделай {what} на {abs(diff):.0f} дБ, но не громче "
                                f"{SERVICE_LUFS + SERVICE_LUFS_OK:g} LUFS (auto_mix)", value=lo, limit=lr, unit="LUFS"))
    return out, skipped


def compare_to_reference(store: Any, clip_plan_id: int, reference_id: Any = None) -> dict:
    """Наш клип против референса: отпечатки, находки, строки; результат — ``runtime/reference_compare``."""
    from app.clip_qc import MARK, summarize

    ref = pick_reference(store, clip_plan_id, reference_id)
    ref_fp = reference_fingerprint(ref)
    ours = clip_fingerprint(store, clip_plan_id)
    findings, skipped = compare(ours, ref_fp)

    def brief(fp: dict) -> dict:
        cam = fp.get("camera") or {}
        return {"basis": fp.get("basis"), "duration": fp["duration"], **fp["shots"],
                "camera": {"moving_share": cam.get("moving_share"), "share": cam.get("share"),
                           "summary": cam.get("summary")} if cam and not cam.get("error") else None,
                "text": fp.get("text"), "loudness": fp.get("loudness")}

    result = {**summarize(findings), "clip_id": int(clip_plan_id), "reference_id": int(ref["id"]),
              "reference_title": ref.get("title") or "", "render_clip_id": ours.get("render_clip_id"),
              "basis": ours["basis"], "ours": brief(ours), "reference": brief(ref_fp), "findings": findings,
              "lines": [f"{MARK[f['status']]} {f['label']} · {f['text']}" for f in findings],
              "not_checked": skipped, "checked_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    if ours.get("render_stale"):
        result["render_stale"] = "клип правили после этого рендера — сравнён старый файл; перерендерь"
    (_dir() / f"clip_{int(clip_plan_id)}.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


def load_result(clip_plan_id: int) -> dict | None:
    try:
        data = json.loads((_dir() / f"clip_{int(clip_plan_id)}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


# =============================================================== лист «референс против нашего»


def sheet_path(clip_plan_id: int) -> Path:
    return _dir() / f"sheet_clip_{int(clip_plan_id)}.jpg"


def sheet_url(clip_plan_id: int) -> str:
    return f"/api/clip-plans/{int(clip_plan_id)}/reference-compare/sheet.jpg"


def _tile(rgb: Any, height: int, text: str) -> Any:
    import cv2
    import numpy as np

    img = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)
    h, w = img.shape[:2]
    tile = cv2.resize(img, (max(2, int(round(w * height / max(1, h)))), height), interpolation=cv2.INTER_AREA)
    for color, thick in (((0, 0, 0), 3), ((255, 255, 255), 1)):
        cv2.putText(tile, text, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, thick, cv2.LINE_AA)
    return tile


def build_sheet(ref_path: Path, ours_path: Path, dest: Path, rows: int = SHEET_ROWS) -> dict:
    """Лист: N строк, в строке кадр референса и наш кадр на той же доле длины ((k + 0.5) / N). Подписи латиницей
    (шрифт OpenCV без кириллицы): REF / OURS, секунда и доля."""
    import cv2
    import numpy as np

    from app.clip_qc import probe
    from app.clip_qc_sheet import grab_frames

    rows = max(2, min(SHEET_MAX_ROWS, int(rows or SHEET_ROWS)))
    ref_info, our_info = probe(Path(ref_path)), probe(Path(ours_path))
    shares = [(k + 0.5) / rows for k in range(rows)]
    ref_t = [round(s * float(ref_info["duration"] or 0), 2) for s in shares]
    our_t = [round(s * float(our_info["duration"] or 0), 2) for s in shares]
    ref_frames, _ = grab_frames(Path(ref_path), ref_info, ref_t)
    our_frames, _ = grab_frames(Path(ours_path), our_info, our_t)
    if not ref_frames or not our_frames:
        raise CompareError("кадры для листа не сняты")
    lines = []
    for k in range(rows):
        a = _tile(ref_frames[min(k, len(ref_frames) - 1)], SHEET_TILE_H, f"REF {ref_t[k]:.1f}s  {shares[k] * 100:.0f}%")
        b = _tile(our_frames[min(k, len(our_frames) - 1)], SHEET_TILE_H, f"OURS {our_t[k]:.1f}s")
        gap = np.full((SHEET_TILE_H, 6, 3), 24, np.uint8)
        lines.append(np.concatenate([a, gap, b], axis=1))
    width = max(line.shape[1] for line in lines)
    lines = [np.pad(line, ((0, 4), (0, width - line.shape[1]), (0, 0)), constant_values=24) for line in lines]
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(dest), np.concatenate(lines, axis=0), [cv2.IMWRITE_JPEG_QUALITY, 82]):
        raise CompareError("лист не записан")
    return {"path": str(dest), "rows": [{"share": round(s, 3), "ref_t": a, "ours_t": b}
                                        for s, a, b in zip(shares, ref_t, our_t)]}


def compare_sheet(store: Any, clip_plan_id: int, reference_id: Any = None, rows: int = SHEET_ROWS) -> dict:
    from app import references as R

    ref = pick_reference(store, clip_plan_id, reference_id)
    clip, path = latest_render(store, clip_plan_id)
    if clip is None or path is None:
        raise CompareError("у клипа нет готового рендера — render_clip → render_status, потом лист")
    ref_path = R.media_path(ref)
    assert ref_path is not None
    out = build_sheet(ref_path, path, sheet_path(clip_plan_id), rows)
    out.update(clip_id=int(clip_plan_id), reference_id=int(ref["id"]), render_clip_id=int(clip["id"]),
               url=f"{sheet_url(clip_plan_id)}?r={int(clip['id'])}-{int(ref['id'])}")
    return out


__all__ = ["CompareError", "compare", "compare_to_reference", "compare_sheet", "build_sheet", "fingerprint",
           "shot_stats", "load_result", "sheet_path", "pick_reference", "project_video_refs"]
