"""«Показать агенту» в браузере: подписи плашек, область из протяга мышью в пиксели кадра, повтор не дублирует,
подписи журнала работы агента («Работал 3 мин 06 с · 11 шагов»). Модуль без импортов — node запускает его как есть."""

import json

from app import editor_pointers as EP
from app.settings import settings
from test_frontend_mute import _run_node

REFS = settings.root_dir / "frontend" / "src" / "lib" / "agentRefs.ts"


# Вывод — только ASCII (\uXXXX): на Windows вывод node читается не в UTF-8.
SHOW = r"""
const ascii = (s) => s.replace(/[\u0080-￿]/g, (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));
const show = (v) => console.log(ascii(JSON.stringify(v)));
"""


def _node(body: str) -> dict:
    return _run_node(f"import * as R from {json.dumps(REFS.as_uri())};\n{SHOW}\n{body}")


def test_pills_labels_and_dedupe():
    out = _node("""
const layer = { kind: "layer", id: "t1", label: "БАМ", start: 1, end: 2.5 };
const list = R.addRef(R.addRef(R.addRef([], layer), { kind: "moment", t: 7.42 }), { ...layer, end: 3 });
show({
  layer: R.refLabel(layer), moment: R.refLabel({ kind: "moment", t: 67.45 }),
  range: R.refLabel({ kind: "range", start: 3, end: 7.5, label: "Кусок 2" }),
  area: R.refLabel({ kind: "area", x: 1, y: 2, w: 432, h: 384, fw: 1080, fh: 1920, t: 3.2 }),
  kinds: list.map((r) => r.kind), lastEnd: list[1].end,
  isRef: [R.isAgentRef(layer), R.isAgentRef({ kind: "asset", id: 1 }), R.isAgentRef(null)],
});
""")
    assert out["layer"] == "Слой «БАМ»"
    assert out["moment"] == "Момент 1:07.4"
    assert out["range"] == "Кусок 2 0:03.0–0:07.5"
    assert out["area"] == "Область 432×384 · 0:03.2"
    assert out["kinds"] == ["moment", "layer"] and out["lastEnd"] == 3  # повтор слоя — свежая плашка в конце
    assert out["isRef"] == [True, False, False]


def test_area_from_drag_is_frame_pixels_and_server_agrees():
    out = _node("""
show({
  area: R.areaFromDrag({ x: 0.5, y: 0.3 }, { x: 0.1, y: 0.1 }, 1080, 1920, 3.217, "9:16"),
  outside: R.areaFromDrag({ x: -0.2, y: 0.9 }, { x: 0.2, y: 1.4 }, 1080, 1920),
  click: R.areaFromDrag({ x: 0.5, y: 0.5 }, { x: 0.502, y: 0.501 }, 1080, 1920),
});
""")
    area = out["area"]
    assert area == {"kind": "area", "x": 108, "y": 192, "w": 432, "h": 384, "fw": 1080, "fh": 1920, "t": 3.22,
                    "format": "9:16"}
    assert out["outside"]["x"] == 0 and out["outside"]["y"] + out["outside"]["h"] == 1920
    assert out["click"] is None  # случайный клик — не область
    # То, что пришлёт браузер, сервер принимает как есть и называет агенту те же числа.
    assert EP.clean_pointer(area)["w"] == 432 and "x=108 y=192 w=432 h=384" in EP.attachment_line(EP.clean_pointer(area))


def test_work_log_line():
    out = _node("""
show({
  done: R.workLogLine(11, 186), short: R.workLogLine(3, 41), one: R.workLogLine(1, 8.4), old: R.workLogLine(21),
  hour: R.workedLabel(3900), words: [1, 2, 5, 11, 12, 21, 22, 25].map((n) => R.stepsWord(n)),
  utc: R.serverTimeMs("2026-11-30 12:00:00"), iso: R.serverTimeMs("2026-11-30T12:00:00Z"), bad: R.serverTimeMs("ой"),
});
""")
    assert out["done"] == "Работал 3 мин 06 с · 11 шагов"
    assert out["short"] == "Работал 41 с · 3 шага"
    assert out["one"] == "Работал 8 с · 1 шаг"
    assert out["old"] == "21 шаг"  # старый ответ без времени — только шаги
    assert out["hour"] == "1 ч 05 мин"
    assert out["words"] == ["шаг", "шага", "шагов", "шагов", "шагов", "шаг", "шага", "шагов"]
    assert out["utc"] == out["iso"] == 1796040000000 and out["bad"] is None
