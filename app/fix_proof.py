"""Доказательство правки: кадр «до» и «после» того же момента и той же области (идея ReelMimic ``docs/HARNESS.md``).

Агент (ИИ-монтажёр, MCP, свежий проверяющий) пишет «исправлено» — к пункту прикладывается лист из двух кадров:
прошлый рендер и текущий в секунду находки (секунды готового файла), с рамкой области, если она известна. Следующий
проверяющий сначала смотрит доказательства, а не верит слову.

* ``clip_proof`` — клип сервиса: «до» — рендер перед текущим (или названный), «после» — последний готовый;
* ``proof_image`` — два любых файла (критик ``app/render_critique.py``: прошлый файл круга и нынешний);
* ``parse_t`` — секунда из пункта проверяющего («12.3», «12.3–14», «0:12»).

Листы — ``runtime/qc_proofs/*.jpg``, HTTP — ``GET /api/qc-proofs/{name}`` (``app/clip_qc_api.py``).
Подписи латиницей (шрифт OpenCV без кириллицы): BEFORE / AFTER, номер рендера и секунда.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

TILE_H = 480
MAX_REGION_PAD = 0.02
_NAME = re.compile(r"^[a-z0-9_.-]{1,120}\.jpg$")


class ProofError(ValueError):
    pass


def proofs_dir() -> Path:
    from app.settings import settings

    folder = Path(settings.runtime_dir) / "qc_proofs"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def proof_url(name: str) -> str:
    return f"/api/qc-proofs/{name}"


def proof_file(name: str) -> Path | None:
    """Файл листа по имени из URL (только наши имена, без путей)."""
    if not _NAME.match(name or ""):
        return None
    path = proofs_dir() / name
    return path if path.is_file() else None


def parse_t(raw: Any) -> float | None:
    """«12.3» / «12,3 с» / «12.3–14» / «0:12.5» / 12.3 → 12.3; не число — None."""
    if isinstance(raw, (int, float)):
        return float(raw) if raw >= 0 else None
    text = str(raw or "").strip().replace(",", ".")
    m = re.match(r"^(?:(\d+):)?(\d+(?:\.\d+)?)", text)
    if not m:
        return None
    return round((int(m.group(1)) * 60 if m.group(1) else 0) + float(m.group(2)), 3)


def frame_at(path: Path, t: float, height: int = TILE_H) -> Any:
    """Кадр файла в секунду ``t`` (BGR uint8, высота ``height``); t за концом — последний кадр."""
    import numpy as np

    from app.clip_qc import probe

    info = probe(Path(path))
    w0, h0 = int(info["width"] or 1080), int(info["height"] or 1920)
    w = max(2, int(round(w0 * height / max(1, h0) / 2)) * 2)
    t = max(0.0, min(float(t), max(0.0, float(info["duration"] or 0) - 0.05)))
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1", "-an", "-sn",
           "-vf", f"scale={w}:{height}:flags=area,format=bgr24", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    proc = subprocess.run(cmd, capture_output=True, timeout=120, check=False)
    size = w * height * 3
    if proc.returncode != 0 or len(proc.stdout) < size:
        raise ProofError(f"кадр {Path(path).name} на {t:.2f} с не снят")
    return np.frombuffer(proc.stdout[:size], dtype=np.uint8).reshape(height, w, 3).copy()


def _box(img: Any, region: Any) -> None:
    import cv2

    if not region:
        return
    try:
        x0, y0, x1, y1 = (float(v) for v in region)
    except (TypeError, ValueError):
        return
    h, w = img.shape[:2]
    p = MAX_REGION_PAD
    cv2.rectangle(img, (int((x0 - p) * w), int((y0 - p) * h)), (int((x1 + p) * w), int((y1 + p) * h)),
                  (0, 200, 255), 3)


def _label(img: Any, text: str) -> None:
    import cv2

    for color, thick in (((0, 0, 0), 4), ((255, 255, 255), 1)):
        cv2.putText(img, text, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.65, color, thick, cv2.LINE_AA)


def proof_image(before: Path, after: Path, t: float, name: str, *, region: Any = None,
                labels: tuple[str, str] = ("BEFORE", "AFTER")) -> dict:
    """Лист «до | после» в секунду ``t`` → ``{name, path, url, t}``."""
    import cv2
    import numpy as np

    if not Path(before).is_file():
        raise ProofError("файла «до» нет на диске — прошлый рендер удалён")
    if not Path(after).is_file():
        raise ProofError("файла «после» нет на диске")
    a, b = frame_at(Path(before), t), frame_at(Path(after), t)
    for img, text in ((a, labels[0]), (b, labels[1])):
        _box(img, region)
        _label(img, f"{text}  {t:.2f}s")
    if a.shape[0] != b.shape[0]:
        b = cv2.resize(b, (int(b.shape[1] * a.shape[0] / b.shape[0]), a.shape[0]))
    sheet = np.concatenate([a, np.full((a.shape[0], 8, 3), 24, np.uint8), b], axis=1)
    safe = re.sub(r"[^a-z0-9_.-]", "_", name.lower())[:110] + ".jpg"
    dest = proofs_dir() / safe
    if not cv2.imwrite(str(dest), sheet, [cv2.IMWRITE_JPEG_QUALITY, 85]):
        raise ProofError("лист не записан")
    return {"name": safe, "path": str(dest), "url": proof_url(safe), "t": round(float(t), 3)}


def _succeeded(store: Any, clip_plan_id: int) -> list[dict]:
    return [c for c in store.list_clips_for_plan(int(clip_plan_id))
            if c.get("status") == "succeeded" and c.get("output_path")]


def clip_proof(store: Any, clip_plan_id: int, t: Any, *, before_render_id: Any = None, after_render_id: Any = None,
               region: Any = None) -> dict:
    """Клип сервиса: «до» — названный рендер или тот, что перед «после»; «после» — названный или последний готовый.
    → ``{before_render_id, after_render_id, t, name, path, url, region?}``."""
    sec = parse_t(t)
    if sec is None:
        raise ProofError("t — секунда готового файла (число, «12.3» или «0:12»)")
    renders = _succeeded(store, clip_plan_id)
    if not renders:
        raise ProofError("у клипа нет готового рендера")
    by_id = {int(c["id"]): c for c in renders}
    after = by_id.get(int(after_render_id)) if after_render_id not in (None, "") else renders[0]
    if after is None:
        raise ProofError(f"рендер {after_render_id} не из этого клипа или не готов")
    if before_render_id not in (None, ""):
        before = by_id.get(int(before_render_id))
        if before is None:
            raise ProofError(f"рендер {before_render_id} не из этого клипа или не готов")
    else:
        older = [c for c in renders if int(c["id"]) < int(after["id"])]
        if not older:
            raise ProofError("прошлого готового рендера нет — сравнивать «до» не с чем")
        before = older[0]
    if int(before["id"]) == int(after["id"]):
        raise ProofError("«до» и «после» — один и тот же рендер: перерендерь после правки")
    name = f"clip_{int(clip_plan_id)}_r{int(before['id'])}_r{int(after['id'])}_t{sec:.2f}"
    out = proof_image(Path(before["output_path"]), Path(after["output_path"]), sec, name, region=region,
                      labels=(f"BEFORE #{before['id']}", f"AFTER #{after['id']}"))
    out.update(before_render_id=int(before["id"]), after_render_id=int(after["id"]))
    if region:
        out["region"] = list(region)
    return out


def critique_proofs(previous: list[dict], prev_items: list[dict], before: Any, after: Any, key: str) -> int:
    """Круг критика (``app/render_critique.py``): прошлым пунктам «исправлено»/«частично» с секундой — ``proof``
    из прошлого файла круга и нынешнего. Пишет в ``previous`` на месте, → сколько листов."""
    if not before or not after or str(before) == str(after):
        return 0
    times = {str(p.get("id")): parse_t(p.get("t")) for p in prev_items}
    made = 0
    for item in previous or []:
        sec = times.get(str(item.get("id")))
        if item.get("status") not in ("исправлено", "частично") or sec is None:
            continue
        try:
            out = proof_image(Path(before), Path(after), sec, f"{key}_p{item['id']}_t{sec:.2f}")
            item["proof"] = {"url": out["url"], "t": out["t"]}
            made += 1
        except Exception as exc:  # noqa: BLE001 - без листа отчёт критика всё равно в силе
            item["proof"] = {"error": str(exc)[:160]}
    return made


__all__ = ["ProofError", "clip_proof", "critique_proofs", "proof_image", "proof_file", "proof_url", "parse_t", "frame_at"]
