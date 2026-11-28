"""Проверка проникновений мешей героев по всем кадрам ролика (движок: spec.checks.contacts → inspect().contacts,
node/scene3d/src/contacts.ts): вершины и центры треугольников героя против габаритов мешей вещей и других героев.

    res = check(render_cmd, work, chars=["claude", "user"], targets=["desk", "monitor", "user"], duration=21.4)

Пишет work/contacts.json: {frames, frames_bad, worst, bad[:200]}; frames_bad должно быть 0.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import meme3d_pilot as P1  # noqa: E402


def check(render: list[str], work: Path, chars: list[str], targets: list[str], duration: float, fps: int = 30, chunk: int = 200,
          frame_objects: list[str] | None = None, safe: tuple[float, float, float, float] = (-0.92, -0.66, 0.92, 0.45),
          exempt: list[tuple[float, float]] | None = None) -> dict:
    """Плюс (frame_objects) — «вещь целиком в безопасной зоне кадра»: если видна хоть частью (в NDC пересекает −1…1),
    то вся внутри safe = (x0, y0, x1, y1) в NDC; окна exempt (въезд в кадр) не проверяются. Нарушения — frame_bad."""
    sp = Path(render[render.index("--spec") + 1])
    spec = json.loads(sp.read_text("utf-8"))
    spec["checks"] = {"contacts": {"chars": chars, "targets": targets}}
    if frame_objects:
        spec["checks"]["frame"] = {"objects": frame_objects}
    chk = work / "scene_checks.json"
    chk.write_text(json.dumps(spec, ensure_ascii=False), "utf-8")
    cmd = list(render)
    cmd[cmd.index("--spec") + 1] = str(chk)
    n = int(round(duration * fps))
    bad, worst, fbad = [], {}, []
    for a in range(0, n, chunk):  # кусками: строка команды не длиннее ~2 тыс. символов
        ts = [i / fps for i in range(a, min(n, a + chunk))]
        r = P1._run([*cmd, "--inspect-list", ",".join(f"{t:.7f}" for t in ts)], "проверка проникновений")
        for s in json.loads(r.stdout.strip().splitlines()[-1])["inspect"]:
            for cid, c in (s.get("contacts") or {}).items():
                if c["points"]:
                    bad.append({"t": round(s["t"], 3), "char": cid, **c})
                    if c["depth"] > worst.get(cid, {}).get("depth", -1):
                        worst[cid] = {"t": round(s["t"], 3), **c}
            if any(a - 1e-6 <= s["t"] < b for a, b in exempt or []):
                continue
            for oid, f in (s.get("frame") or {}).items():
                if not f.get("shown"):
                    continue
                x0, y0, x1, y1 = f["ndc"]
                # Видна — если углы перед камерой попадают в кадр (часть позади камеры при этом — тоже нарушение).
                seen = x1 > -1 and x0 < 1 and y1 > -1 and y0 < 1
                inside = not f.get("behind") and x0 >= safe[0] and y0 >= safe[1] and x1 <= safe[2] and y1 <= safe[3]
                if seen and not inside:
                    fbad.append({"t": round(s["t"], 3), "obj": oid, "ndc": f["ndc"], "behind": f.get("behind")})
    res = {"frames": n, "frames_bad": len({b["t"] for b in bad}), "worst": worst, "bad": bad[:200]}
    if frame_objects:
        res.update({"frame_bad": len({b["t"] for b in fbad}), "frame_bad_list": fbad[:300]})
    (work / "contacts.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    return res
