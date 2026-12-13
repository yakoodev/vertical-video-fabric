"""Пометки на кадре в браузере (frontend/src/lib/frameMarks.ts): метки как на сервере, протяг → цель в пикселях кадра,
слои под целью сверху вниз с долей перекрытия. Модуль без импортов — node запускает его как есть."""

import json

from app import frame_marks as FM
from app.settings import settings
from test_frontend_mute import _run_node

MARKS = settings.root_dir / "frontend" / "src" / "lib" / "frameMarks.ts"


def _node(body: str) -> dict:
    return _run_node(f"import * as M from {json.dumps(MARKS.as_uri())};\nconst show = (v) => console.log(JSON.stringify(v));\n{body}")


def test_labels_match_server():
    cases = [[1, []], [1, ["1A", "1C"]], [2, ["1A"]], [3, [f"3{chr(65 + i)}" for i in range(26)]], [12, ["12A", "12B"]]]
    out = _node(f"show({json.dumps(cases)}.map(([n, issued]) => M.nextMarkLabel(n, issued)));")
    assert out == [FM.next_label(n, issued) for n, issued in cases] == ["1A", "1D", "2A", "3AA", "12C"]


def test_drag_geometry_and_layers_under():
    out = _node("""
const rect = M.markGeometry({ x: 0.5, y: 0.3 }, { x: 0.1, y: 0.1 }, 1080, 1920);
const point = M.markGeometry({ x: 0.5, y: 0.5 }, { x: 0.505, y: 0.502 }, 1080, 1920);
const rects = [
  { id: "bg", type: "image", x0: 0, y0: 0, x1: 1080, y1: 1920 },
  { id: "hook", type: "text", text: "СМОТРИ", x0: 200, y0: 250, x1: 600, y1: 400 },
  { id: "far", type: "emoji", x0: 900, y0: 1700, x1: 1000, y1: 1800 },
];
show({
  rect, point,
  under: M.layersUnder(rect, rects).map((l) => [l.id, l.cover]),
  atPoint: M.layersUnder({ kind: "point", x: 950, y: 1750, w: 0, h: 0 }, rects).map((l) => l.id),
  none: M.layersUnder({ kind: "rect", x: 700, y: 10, w: 50, h: 50 }, rects.slice(1)).length,
  colors: [M.markColor("draft"), M.markColor("open"), M.markColor("resolved")],
});
""")
    assert out["rect"] == {"kind": "rect", "x": 108, "y": 192, "w": 432, "h": 384}
    assert out["point"] == {"kind": "point", "x": 545, "y": 964, "w": 0, "h": 0}
    # Сверху вниз: текст (почти весь внутри цели) выше фона (цель — малая часть фона, но вся внутри него).
    assert [l for l, _c in out["under"]] == ["hook", "bg"]
    assert out["under"][0][1] > 0.5 and out["under"][1][1] == 1
    assert out["atPoint"] == ["far", "bg"] and out["none"] == 0
    assert len(set(out["colors"])) == 3
