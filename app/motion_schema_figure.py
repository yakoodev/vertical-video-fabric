"""Моушн-слой ``figure`` — «формула / график / схема» для объяснялок: схема props, починка TeX и проверки.

Идея — manimgx (формулы и графики в объяснялках, проверка раскладки до рендера); свой код, без manim и
Python-зависимостей. Рисует движок в браузере и в рендере одинаково: frontend/src/motion/layers/figure.ts,
формулы — свой маленький TeX (frontend/src/motion/figure/tex.ts; KaTeX не годится — он верстает в HTML/CSS,
а headless-рендеру нужен Canvas), схемы — frontend/src/motion/figure/diagram.ts, графики — тот же код, что у
слоя ``chart``. Подключается в ``app/motion_schema.PROPS``.

* ``kind: formula`` — ``tex`` (подмножество TeX: ^ _ \\frac \\sqrt \\left( \\right) \\text \\color \\boxed \\hl,
  греческие буквы, отношения, \\sum \\int \\lim, перенос \\\\), ``size`` (кегль px), ``align``;
* ``kind: chart`` — ``chart`` (bar | hbar | line | pie | donut), ``data [{label, value, color?}]``;
* ``kind: diagram`` — ``nodes [{id, label, sub?, color?, shape?}]``, ``edges [{from, to, label?, dashed?}]``,
  ``direction`` lr | tb.

Общее: ``title``, ``w``/``h``, ``color``, ``accent``, ``font``, ``panel`` (null — без карточки), ``build``
(write — по элементам, fade — целиком, none — сразу). Появление идёт по ``progress`` (ключи progress — свой темп).
"""

from __future__ import annotations

import re
from typing import Any

from app.motion_fields import Choice, Color, Colors, Flag, ListOf, Num, Obj, Opt, Text
from app.motion_limits import CHART_KINDS, MAX_CHART_ITEMS

FIGURE_KINDS = ("formula", "chart", "diagram")
FIGURE_BUILDS = ("write", "fade", "none")
FIGURE_SHAPES = ("box", "pill", "circle", "diamond")
FIGURE_DIRECTIONS = ("lr", "tb")
FIGURE_ALIGNS = ("left", "center", "right")
MAX_TEX = 600
MAX_FIGURE_NODES = 12
MAX_FIGURE_EDGES = 16

# Команды, которые знает разборщик движка (frontend/src/motion/figure/tex.ts, TEX_COMMANDS) — держать вместе.
TEX_COMMANDS = frozenset({
    # греческие
    "alpha", "beta", "gamma", "delta", "epsilon", "varepsilon", "zeta", "eta", "theta", "vartheta", "iota", "kappa",
    "lambda", "mu", "nu", "xi", "pi", "rho", "sigma", "tau", "upsilon", "phi", "varphi", "chi", "psi", "omega",
    "Gamma", "Delta", "Theta", "Lambda", "Xi", "Pi", "Sigma", "Upsilon", "Phi", "Psi", "Omega",
    # знаки шрифтом
    "cdot", "times", "div", "pm", "ast", "le", "leq", "ge", "geq", "ne", "neq", "approx", "to", "rightarrow",
    "leftarrow", "gets", "leftrightarrow", "Leftrightarrow", "iff", "implies", "longrightarrow", "infty", "partial",
    "prime", "ldots", "dots", "degree", "lbrace", "rbrace", "vert", "mid", "parallel", "emptyset", "varnothing", "neg",
    "lnot", "oplus", "otimes", "perp", "angle", "triangle", "star", "hbar", "ell", "uparrow", "downarrow",
    # векторные знаки
    "in", "notin", "ni", "forall", "exists", "subset", "subseteq", "supset", "supseteq", "cup", "cap", "nabla",
    "Rightarrow", "Leftarrow", "mp", "propto", "circ", "cdots", "equiv", "sim", "wedge", "land", "vee", "lor",
    "setminus",
    # функции и большие операторы
    "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh", "log", "ln", "lg",
    "exp", "det", "dim", "ker", "deg", "arg", "gcd", "Pr", "mod", "sum", "prod", "coprod", "int", "iint", "oint",
    "bigcup", "bigcap", "lim", "max", "min", "sup", "inf", "limsup", "liminf",
    # строение
    "frac", "dfrac", "tfrac", "sqrt", "left", "right", "text", "textrm", "textbf", "mathrm", "mathbf", "mathit",
    "mathbb", "mathcal", "mathsf", "operatorname", "color", "textcolor", "boxed", "hl", "highlight", "quad", "qquad",
    "enspace", "hat", "widehat", "bar", "overline", "vec", "dot", "ddot", "tilde", "widetilde", "underline",
    "langle", "rangle", "lfloor", "rfloor", "lceil", "rceil", "Vert", "displaystyle", "limits", "nolimits",
})

FIGURE_NODE = Obj({
    "id": Text("", 32),
    "label": Text("", 60),
    "sub": Opt(Text("", 60)),
    "color": Opt(Color(None, nullable=True)),
    "shape": Opt(Choice("box", FIGURE_SHAPES)),
})
FIGURE_EDGE = Obj({
    "from": Text("", 32),
    "to": Text("", 32),
    "label": Opt(Text("", 40)),
    "dashed": Opt(Flag(False)),
})

FIGURE: dict = {
    "kind": Choice("formula", FIGURE_KINDS),
    "title": Opt(Text("", 100)),
    "w": Opt(Num(920, 120, 2160, 1)),
    "h": Opt(Num(700, 120, 3840, 1)),
    "color": Opt(Color("#ffffff")),
    "accent": Opt(Color(None, nullable=True)),
    "font": Opt(Text("", 60)),
    "weight": Opt(Num(600, 100, 900, integer=True)),
    "panel": Opt(Color(None, nullable=True)),
    "build": Opt(Choice("write", FIGURE_BUILDS)),
    # formula
    "tex": Opt(Text("", MAX_TEX)),
    "size": Opt(Num(110, 16, 400, 1)),
    "align": Opt(Choice("center", FIGURE_ALIGNS)),
    # chart
    "chart": Opt(Choice("bar", CHART_KINDS)),
    "data": Opt(ListOf(
        Obj({"label": Text("", 40), "value": Num(0, -1e12, 1e12, 4), "color": Color(None, nullable=True)}),
        MAX_CHART_ITEMS,
    )),
    "palette": Opt(Colors((), 0, 12)),
    "showValues": Opt(Flag(True)),
    "centerLabel": Opt(Text("", 40)),
    "glow": Opt(Flag(True)),
    # diagram
    "nodes": Opt(ListOf(FIGURE_NODE, MAX_FIGURE_NODES)),
    "edges": Opt(ListOf(FIGURE_EDGE, MAX_FIGURE_EDGES)),
    "direction": Opt(Choice("lr", FIGURE_DIRECTIONS)),
}

FIGURE_PROPS = {"figure": FIGURE}

# JSON-строка "\frac" без двойного слэша — это «\f» (form feed) + «rac»: агенты так пишут TeX постоянно.
# Управляющие символы перед буквами возвращаем в «\буква»; перенос строки — в «\\» (перенос строки формулы),
# если за ним не известная команда («\nabla», «\neq», «\nu» → «\n…»).
_CTRL = {"\x0c": "f", "\t": "t", "\x08": "b", "\r": "r", "\x07": "a", "\x0b": "v"}
_NEWLINE_CMD_RE = re.compile(r"\n([a-zA-Z]+)")


def repair_tex(tex: str) -> tuple[str, bool]:
    """Строка TeX после JSON с одиночными «\\» → настоящий TeX; (строка, чинили ли)."""
    if not any(ch in tex for ch in ("\n", *_CTRL)):
        return tex, False
    out = []
    for i, ch in enumerate(tex):
        if ch in _CTRL and i + 1 < len(tex) and tex[i + 1].isalpha():
            out.append("\\" + _CTRL[ch])
        elif ch in _CTRL:
            out.append(" ")
        else:
            out.append(ch)
    fixed = "".join(out)

    def newline(m: re.Match) -> str:
        word = "n" + m.group(1)
        # «\neq», «\nabla», «\nu», «\notin» … — команда; иначе это перенос строки формулы.
        best = max((len(c) for c in TEX_COMMANDS if word.startswith(c) and c.startswith("n")), default=0)
        return "\\" + word if best else "\\\\" + m.group(1)

    fixed = _NEWLINE_CMD_RE.sub(newline, fixed).replace("\n", "\\\\")
    return fixed, fixed != tex


_CMD_RE = re.compile(r"\\([a-zA-Z]+)")


def tex_problems(tex: str) -> list[str]:
    """Что движок не поймёт: неизвестные команды (нарисуются серым именем) и непарные скобки."""
    out = []
    unknown = sorted({m.group(1) for m in _CMD_RE.finditer(tex) if m.group(1) not in TEX_COMMANDS})
    if unknown:
        out.append("неизвестные команды TeX: " + ", ".join(f"\\{u}" for u in unknown[:8])
                   + " — нарисуются серым именем; есть \\frac \\sqrt \\sum \\int \\text \\color \\boxed \\hl, греческие, "
                     "\\le \\ge \\ne \\approx \\to \\Rightarrow \\in \\cdot \\times (get_motion_reference)")
    depth = 0
    escaped = False
    for ch in tex:
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                break
    if depth != 0:
        out.append("непарные фигурные скобки { } в формуле")
    lefts, rights = len(re.findall(r"\\left(?![a-zA-Z])", tex)), len(re.findall(r"\\right(?![a-zA-Z])", tex))
    if lefts != rights:
        out.append(f"\\left ({lefts}) и \\right ({rights}) не в паре")
    return out


def figure_rules(layer: dict, raw_props: Any, rep: Any, where: str) -> None:
    """После общей нормализации: починить TeX, проверить связи схемы (стрелки к несуществующим блокам)."""
    props = layer["props"]
    kind = props.get("kind", "formula")
    if isinstance(props.get("tex"), str):
        # Чиним молча: сообщение нормализатора у агента — отказ слоя, а починенная формула верна.
        fixed, changed = repair_tex(props["tex"])
        if changed:
            props["tex"] = fixed[:MAX_TEX]
        if kind == "formula":
            for problem in tex_problems(props["tex"]):
                rep(f"{where}.props.tex", problem)
    if kind == "diagram":
        nodes = props.get("nodes") or []
        ids: list[str] = []
        for i, node in enumerate(nodes):
            if not node.get("id"):
                node["id"] = f"n{i + 1}"
            if node["id"] in ids:
                rep(f"{where}.props.nodes[{i}].id", f"{node['id']!r} повторяется — блок не нарисуется")
            ids.append(node["id"])
        known = set(ids)
        for i, edge in enumerate(props.get("edges") or []):
            missing = [k for k in ("from", "to") if edge.get(k) not in known]
            if missing:
                rep(f"{where}.props.edges[{i}]", f"нет блока {', '.join(repr(edge.get(k)) for k in missing)} — "
                                                 f"стрелка не нарисуется; есть: {', '.join(ids) or '—'}")


def figure_required(props: dict) -> str | None:
    """Без чего слой figure ничего не покажет (сообщение) или None."""
    kind = props.get("kind", "formula")
    if kind == "formula" and not str(props.get("tex") or "").strip():
        return "у формулы пустой tex — слой ничего не покажет"
    if kind == "chart" and not props.get("data"):
        return "у графика нет данных (data [{label, value}])"
    if kind == "diagram" and not props.get("nodes"):
        return "у схемы нет блоков (nodes [{id, label}])"
    return None

# Рамка без шрифтов — как frontend/src/motion/figure/size.ts (figureBox / texEstimate), держать одинаковыми.
FIGURE_BOX = {"formulaSize": 110.0, "formulaMaxW": 920.0, "diagramW": 960.0, "diagramH": 720.0, "chartW": 880.0,
              "chartH": 700.0, "pad": 52.0, "title": 84.0}
_TALL_RE = re.compile(r"\\(d?frac|tfrac|sum|prod|int|lim|sqrt|left)\b")
_FRAC_RE = re.compile(r"\\(d?frac|tfrac)\b")
_COLOR_ARG_RE = re.compile(r"\\(color|textcolor)\{[^}]*\}")
_WRAPPER_RE = re.compile(r"\\(left|right|displaystyle|text|textrm|textbf|mathrm|mathbf|mathit|operatorname|boxed|hl|frac"
                         r"|dfrac|tfrac|sqrt)(?![a-zA-Z])")


def tex_estimate(src: str, size: float) -> tuple[float, float]:
    """Оценка ширины и высоты строки TeX кеглем ``size`` (px)."""
    w = h = 0.0
    for i, line in enumerate(str(src or "").split("\\\\")):
        tall = bool(_TALL_RE.search(line))
        s = _COLOR_ARG_RE.sub("", line)
        s = _WRAPPER_RE.sub("", s)
        s = re.sub(r"\\[a-zA-Z]+", "x", s)
        s = re.sub(r"\\.", "", s)
        s = re.sub(r"[{}^_\s&]", "", s)
        chars = float(len(s))
        if _FRAC_RE.search(line):
            chars *= 0.62
        w = max(w, chars * 0.6 * size)
        h += (1.9 if tall else 1.0) * size + (0.35 * size if i > 0 else 0.0)
    return max(size, w), max(size, h)


def _num(value: Any, default: float) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else default


def figure_size(props: dict) -> tuple[float, float]:
    """Рамка слоя figure в опорных px (до scale): график и схема — w×h, формула — оценка по tex."""
    kind = props.get("kind", "formula")
    if kind == "chart":
        return _num(props.get("w"), FIGURE_BOX["chartW"]), _num(props.get("h"), FIGURE_BOX["chartH"])
    if kind == "diagram":
        return _num(props.get("w"), FIGURE_BOX["diagramW"]), _num(props.get("h"), FIGURE_BOX["diagramH"])
    size = _num(props.get("size"), FIGURE_BOX["formulaSize"])
    max_w = _num(props.get("w"), FIGURE_BOX["formulaMaxW"])
    pad = 8.0 if "panel" in props and props.get("panel") is None else FIGURE_BOX["pad"]
    w, h = tex_estimate(str(props.get("tex") or ""), size)
    k = min(1.0, (max_w - pad * 2) / max(1.0, w))
    return w * k + pad * 2, h * k + pad * 2 + (FIGURE_BOX["title"] if props.get("title") else 0.0)


def formula_font_px(props: dict) -> float:
    """Кегль формулы после ужатия по ширине (px опорного кадра, до scale слоя) — для проверки «мелко»."""
    size = _num(props.get("size"), FIGURE_BOX["formulaSize"])
    max_w = _num(props.get("w"), FIGURE_BOX["formulaMaxW"])
    pad = 8.0 if "panel" in props and props.get("panel") is None else FIGURE_BOX["pad"]
    w, _h = tex_estimate(str(props.get("tex") or ""), size)
    return size * min(1.0, (max_w - pad * 2) / max(1.0, w))
