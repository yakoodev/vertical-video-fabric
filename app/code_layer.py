"""Код-слой («мотив», тип слоя ``code``): графика, которой нет среди наших типов, — самодостаточной страницей.

Агент пишет HTML/SVG/Canvas-страницу с функцией ``render(t)`` (t — секунды слоя) и манифест свойств (имя, тип,
умолчание, диапазон); моменты — свойства ``cue_<имя>_s``, их двигают в инспекторе. Часы держит хозяин: рендер
открывает страницу в headless Chromium (``node/code-layer.mjs``), на каждый кадр зовёт ``render(t)`` с нашим
временем, снимает PNG с альфой и кодирует webm VP9 с альфой (как ``app/svg_webm.py``); дальше слой рисуется как
анимированная картинка (``image`` с этим webm) — ключи, вход/выход, порядок слоёв, камера работают как у всех.
Превью редактора гоняет ту же страницу в песочнице iframe (``frontend/src/motion/codeframes.ts``) — тот же
``render(t)``, та же обвязка (``app/code_layer_runtime.js`` = ``frontend/src/motion/coderuntime.ts``).

Правила (линтер ``lint_code``): одна цель на слой; размер ≤ 64 КБ; без сети, часов, таймеров и случайности без
зерна (``VVF.random(key)``); без видео внутри; лесенка появлений — сдвигом слоёв, а не задержками в странице.
Договор и примеры — docs/motion/code-layer.md. Правила «мотивов» по образцу WeftCut ``docs/motif-authoring.md``
(MIT, docs/NOTICE-motion.md).
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

RUNTIME_PATH = Path(__file__).with_name("code_layer_runtime.js")
EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "assets" / "code_layers"
RENDERER_VERSION = "1"  # меняется — кэш считается заново
REF_PREFIX = "codelayer:"
CACHE_TAG = "code-layer"
FPS = 30
MAX_HTML_BYTES = 64 * 1024
MAX_PROPS = 32
MAX_SEC = 60.0
SIDE_MIN, SIDE_MAX = 16, 2160
MAX_PIXELS = 1080 * 1920
MAX_STRING = 2000
TIMEOUT_SEC = 300
PROP_TYPES = ("number", "color", "string", "enum", "bool")
_TYPE_ALIASES = {"boolean": "bool", "int": "number", "integer": "number", "float": "number", "text": "string",
                 "str": "string", "select": "enum", "choice": "enum", "colour": "color"}
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
CUE_RE = re.compile(r"^cue_[a-z0-9_]+_s$")
COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
KEY_RE = re.compile(r"^[0-9a-f]{32}$")
CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
       "font-src data:{extra}; connect-src 'none'; media-src 'none'; frame-src 'none'; worker-src 'none'")


# ---------------------------------------------------------------- манифест и значения


def _finite(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _round(value: float) -> float | int:
    value = round(float(value), 4)
    return int(value) if value.is_integer() and abs(value) < 1e12 else value


def norm_prop(raw: Any, problems: list[str], where: str = "manifest") -> dict | None:
    """Одно свойство манифеста в полной форме или None (причина — в ``problems``)."""
    if not isinstance(raw, dict):
        problems.append(f"{where}: свойство — объект {{name, type, default, …}}")
        return None
    name = str(raw.get("name") or "").strip()
    if not NAME_RE.match(name):
        problems.append(f"{where}: имя {name!r} — латиница в нижнем регистре, цифры и _ (до 40), с буквы")
        return None
    kind = str(raw.get("type") or "").strip().lower()
    kind = _TYPE_ALIASES.get(kind, kind)
    if not kind:
        kind = "bool" if isinstance(raw.get("default"), bool) else "number" if _finite(raw.get("default")) is not None \
            else "color" if COLOR_RE.match(str(raw.get("default") or "")) else "string"
    if kind not in PROP_TYPES:
        problems.append(f"{where}.{name}: тип {kind!r} — есть {', '.join(PROP_TYPES)}")
        return None
    out: dict[str, Any] = {"name": name, "type": kind}
    label = str(raw.get("label") or "").strip()
    if label:
        out["label"] = label[:60]
    default = raw.get("default")
    if kind == "number":
        lo, hi = _finite(raw.get("min")), _finite(raw.get("max"))
        if lo is not None and hi is not None and lo > hi:
            problems.append(f"{where}.{name}: min {lo:g} > max {hi:g} — поменял местами")
            lo, hi = hi, lo
        if CUE_RE.match(name):
            lo = 0.0 if lo is None or lo < 0 else lo  # момент — секунды слоя, не раньше начала
        value = _finite(default)
        if value is None:
            problems.append(f"{where}.{name}: default — число")
            value = lo if lo is not None else 0.0
        if lo is not None:
            out["min"] = _round(lo)
            value = max(lo, value)
        if hi is not None:
            out["max"] = _round(hi)
            value = min(hi, value)
        step = _finite(raw.get("step"))
        if step is not None and step > 0:
            out["step"] = _round(step)
        out["default"] = _round(value)
    elif kind == "color":
        value = str(default or "").strip()
        if not COLOR_RE.match(value):
            problems.append(f"{where}.{name}: default {default!r} — цвет #rgb, #rrggbb или #rrggbbaa")
            value = "#ffffff"
        out["default"] = value
    elif kind == "string":
        limit = int(min(MAX_STRING, max(1, _finite(raw.get("max_length")) or 200)))
        value = "" if default is None else str(default)
        out["max_length"] = limit
        out["default"] = value[:limit]
        if raw.get("multiline") is True:
            out["multiline"] = True
    elif kind == "enum":
        options = [str(o)[:60] for o in raw.get("options") or [] if isinstance(o, (str, int, float))][:20]
        options = list(dict.fromkeys(options))
        if not options:
            problems.append(f"{where}.{name}: у enum нужен список options")
            return None
        out["options"] = options
        out["default"] = str(default) if str(default) in options else options[0]
    else:
        out["default"] = default is True or default in (1, "1", "true")
    if CUE_RE.match(name) and kind != "number":
        problems.append(f"{where}.{name}: cue_*_s — момент в секундах слоя, тип number")
    return out


def norm_manifest(raw: Any, problems: list[str] | None = None) -> list[dict]:
    """Манифест: список свойств (≤ 32, имена без повторов)."""
    sink = problems if problems is not None else []
    if raw is None:
        return []
    if isinstance(raw, dict) and isinstance(raw.get("props"), list):
        raw = raw["props"]  # {props: [...]} — как в примерах
    if not isinstance(raw, list):
        sink.append("manifest: список свойств [{name, type, default, min?, max?, options?, label?}]")
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        if len(out) >= MAX_PROPS:
            sink.append(f"manifest: не больше {MAX_PROPS} свойств — лишние отброшены")
            break
        prop = norm_prop(item, sink, f"manifest[{index}]")
        if prop is None:
            continue
        if prop["name"] in seen:
            sink.append(f"manifest[{index}]: {prop['name']!r} уже есть — повтор отброшен")
            continue
        seen.add(prop["name"])
        out.append(prop)
    return out


def coerce_value(prop: dict, value: Any) -> tuple[Any, str | None]:
    """Значение свойства по манифесту: (значение, пометка или None)."""
    kind, name = prop["type"], prop["name"]
    if kind == "number":
        number = _finite(value)
        if number is None:
            return prop["default"], f"{name}: нужно число, пришло {value!r}"
        note = None
        lo, hi = prop.get("min"), prop.get("max")
        if (lo is not None and number < lo) or (hi is not None and number > hi):
            note = f"{name}: {number:g} вне {'' if lo is None else f'{lo:g}'}..{'' if hi is None else f'{hi:g}'}"
            number = min(hi if hi is not None else number, max(lo if lo is not None else number, number))
        return _round(number), note
    if kind == "color":
        text = str(value or "").strip()
        return (text, None) if COLOR_RE.match(text) else (prop["default"], f"{name}: {value!r} — не цвет #rrggbb")
    if kind == "string":
        text = "" if value is None else str(value)
        limit = prop.get("max_length") or 200
        return text[:limit], (f"{name}: длиннее {limit} — обрезано" if len(text) > limit else None)
    if kind == "enum":
        return (str(value), None) if str(value) in prop["options"] else \
            (prop["default"], f"{name}: {value!r} не из {', '.join(prop['options'])}")
    if isinstance(value, bool):
        return value, None
    if value in (0, 1, "0", "1", "true", "false"):
        return value in (1, "1", "true"), None
    return prop["default"], f"{name}: нужно true/false"


def norm_values(manifest: list[dict], raw: Any, problems: list[str] | None = None) -> dict:
    """Значения свойств, которые отличаются от манифеста (лишние имена — отброшены с пометкой)."""
    sink = problems if problems is not None else []
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        sink.append("values: объект {имя: значение}")
        return {}
    by_name = {p["name"]: p for p in manifest}
    out: dict[str, Any] = {}
    for name, value in raw.items():
        prop = by_name.get(str(name))
        if prop is None:
            sink.append(f"values.{name}: такого свойства нет в манифесте — отброшено")
            continue
        coerced, note = coerce_value(prop, value)
        if note:
            sink.append(f"values.{note}")
        out[prop["name"]] = coerced
    return out


def resolved_values(props: dict) -> dict:
    """Все свойства страницы: умолчания манифеста + значения слоя (то, что получит ``VVF.props``)."""
    manifest = props.get("manifest") if isinstance(props.get("manifest"), list) else []
    values = props.get("values") if isinstance(props.get("values"), dict) else {}
    out: dict[str, Any] = {}
    for prop in manifest:
        if not isinstance(prop, dict) or "name" not in prop:
            continue
        out[prop["name"]] = coerce_value(prop, values[prop["name"]])[0] if prop["name"] in values else prop.get("default")
    return out


class CodeManifest:
    """Поле схемы ``props.manifest`` слоя ``code`` (app/motion_schema.py)."""

    def norm(self, value: Any, rep: Any, where: str) -> list[dict]:
        problems: list[str] = []
        out = norm_manifest(value, problems)
        for problem in problems:
            rep(where, problem)
        return out

    def fill(self) -> list:
        return []

    def describe(self) -> dict:
        return {"type": "code_manifest", "default": [], "maxItems": MAX_PROPS,
                "description": "свойства страницы [{name, type: number|color|string|enum|bool, default, min?, max?, "
                               "step?, options?, label?}]; моменты — number cue_<имя>_s (секунды слоя)"}


class CodeValues:
    """Поле ``props.values``: значения свойств; сверка с манифестом — ``code_rules`` (после нормализации)."""

    def norm(self, value: Any, rep: Any, where: str) -> dict:
        if value is None:
            return {}
        if not isinstance(value, dict):
            rep(where, "нужен объект {имя: значение}")
            return {}
        out: dict[str, Any] = {}
        for name, item in list(value.items())[:MAX_PROPS * 2]:
            if isinstance(item, (str, int, float, bool)) and not (isinstance(item, float) and not math.isfinite(item)):
                out[str(name)[:40]] = item
            else:
                rep(f"{where}.{name}", "значение — число, строка или true/false")
        return out

    def fill(self) -> dict:
        return {}

    def describe(self) -> dict:
        return {"type": "code_values", "default": {}, "description": "значения свойств манифеста {имя: значение}"}


def code_rules(layer: dict, rep: Any, where: str) -> None:
    """После нормализации: значения — по манифесту (диапазон, тип), длина слоя ≤ 60 с."""
    props = layer["props"]
    problems: list[str] = []
    props["values"] = norm_values(props.get("manifest") or [], props.get("values"), problems)
    for problem in problems:
        rep(f"{where}.props", problem)
    if float(layer["end"]) - float(layer["start"]) > MAX_SEC + 1e-6:
        rep(f"{where}.end", f"код-слой длиннее {MAX_SEC:g} с — рендер возьмёт первые {MAX_SEC:g} с")
    if float(props.get("w") or 0) * float(props.get("h") or 0) > MAX_PIXELS:
        rep(f"{where}.props", f"страница {props.get('w')}×{props.get('h')} больше кадра 1080×1920 — уменьши w/h")


# ---------------------------------------------------------------- линтер


_FORBIDDEN: tuple[tuple[re.Pattern, str], ...] = tuple((re.compile(p, re.I if i else 0), msg) for p, msg, i in (
    (r"\bfetch\s*\(", "fetch — сети нет, данные кладутся в манифест", 0),
    (r"\bXMLHttpRequest\b|\bWebSocket\b|\bEventSource\b|\bsendBeacon\b", "сетевые запросы запрещены", 0),
    (r"\bimport\s*\(|^\s*import\s[^;]*from\s", "import модулей — страница самодостаточная, всё внутри", 0),
    (r"\bDate\.now\s*\(|\bnew\s+Date\s*\(\s*\)|\bperformance\.now\s*\(",
     "часы (Date.now / new Date() / performance.now) — время только из t", 0),
    (r"\bMath\.random\s*\(", "Math.random без зерна — VVF.random('ключ')() даёт одно и то же на каждом кадре", 0),
    (r"\bsetTimeout\s*\(|\bsetInterval\s*\(|\brequestAnimationFrame\s*\(",
     "таймеры (setTimeout / setInterval / requestAnimationFrame) — кадр рисует render(t), часы наши", 0),
    (r"\beval\s*\(|\bnew\s+Function\s*\(", "eval / new Function запрещены", 0),
    (r"\bnew\s+(?:Shared)?Worker\s*\(", "воркеры запрещены", 0),
    (r"<\s*(?:video|audio|iframe|object|embed)\b", "видео, звук и вложенные страницы внутрь кода не кладутся — "
     "видео отдельным слоем", 1),
    (r"\b(?:src|href|xlink:href)\s*=\s*[\"']?\s*(?:https?:)?//", "внешние файлы — только data: URL внутри страницы", 1),
    (r"url\(\s*[\"']?\s*(?:https?:)?//", "внешние файлы в CSS — только data: URL", 1),
    (r"@import\b", "@import — стили внутри страницы", 1),
))
_RENDER_RE = re.compile(r"\bfunction\s+render\s*\(|\b(?:window\.)?render\s*=\s*(?:async\s+)?(?:function\b|\(|[a-z_$][\w$]*\s*=>)",
                        re.I)
_STAGGER_RE = re.compile(r"animation-delay|transition-delay|\bstagger\w*|\bdelay\s*[:=]", re.I)
_INTERACTION_RE = re.compile(r"interaction\s*:|взаимодействие\s*:", re.I)
_TRANSITION_RE = re.compile(r"\btransition\s*:\s*(?!none\b)", re.I)
_PROP_USE_RE = re.compile(r"\b(?:props|VVF\.props|p)\.([a-z][a-z0-9_]{0,39})\b")
_COMMENT_RE = re.compile(r"/\*.*?\*/|<!--.*?-->|(?<![:\"'\w\\])//[^\n]*", re.S)
_GOAL_AND_RE = re.compile(r"\s(?:и|а также|and|плюс)\s|\s\+\s|;", re.I)


def strip_comments(html: str) -> str:
    """Код без комментариев: слово «setTimeout» в пояснении — не нарушение."""
    return _COMMENT_RE.sub(" ", html)


def lint_code(props: dict, duration: float | None = None) -> dict:
    """Проверка код-слоя: ``{errors, warnings}``. Ошибки — рендер не возьмёт слой, предупреждения — ремесло."""
    errors: list[str] = []
    warnings: list[str] = []
    html = props.get("html") if isinstance(props.get("html"), str) else ""
    if not html.strip():
        return {"errors": ["нет html — страница с функцией render(t)"], "warnings": []}
    size = len(html.encode("utf-8"))
    if size > MAX_HTML_BYTES:
        errors.append(f"страница {size // 1024} КБ — больше {MAX_HTML_BYTES // 1024} КБ: один слой — одна цель, "
                      "крупные картинки — отдельным слоем image")
    code = strip_comments(html)
    if not _RENDER_RE.search(code):
        errors.append("страница не объявляет render(t) — function render(t, props, vvf) { … } рисует кадр из t")
    for pattern, message in _FORBIDDEN:
        hit = pattern.search(code)
        if hit:
            errors.append(f"{message} («{hit.group(0).strip()[:40]}»)")
    if _TRANSITION_RE.search(code):
        warnings.append("CSS transition идёт по часам браузера — состояние считай из t (CSS @keyframes можно: "
                        "хозяин перематывает их на t)")
    if _STAGGER_RE.search(code) and not _INTERACTION_RE.search(html):
        warnings.append("задержки внутри страницы (delay / stagger): лесенку появлений делай сдвигом слоёв на "
                        "таймлайне — несколько код-слоёв со своим start; если части зависят друг от друга, напиши "
                        "в комментарии «interaction: почему»")
    goal = str(props.get("goal") or "").strip()
    if not goal:
        warnings.append("нет goal — одна цель слоя одной строкой («столбики продаж по месяцам»)")
    elif _GOAL_AND_RE.search(f" {goal} "):
        warnings.append(f"goal «{goal[:60]}»: если в описании «и» — это два слоя (одна цель на слой)")
    manifest = props.get("manifest") if isinstance(props.get("manifest"), list) else []
    names = {p.get("name") for p in manifest if isinstance(p, dict)}
    used = set(_PROP_USE_RE.findall(code))
    for name in sorted(n for n in names if n and n not in used and n not in code):
        warnings.append(f"свойство {name} в манифесте, но страница его не читает (props.{name})")
    for name in sorted(n for n in used - names if not n.startswith(("length", "map", "forEach"))):
        if name in ("t", "frame", "fps", "width", "height", "duration"):
            continue
        warnings.append(f"страница читает props.{name}, а в манифесте его нет — undefined")
    if duration is not None:
        for prop in manifest:
            if isinstance(prop, dict) and CUE_RE.match(str(prop.get("name") or "")):
                cue = resolved_values(props).get(prop["name"])
                if isinstance(cue, (int, float)) and cue > duration + 1e-6:
                    warnings.append(f"{prop['name']} = {cue:g} с — позже конца слоя ({duration:g} с)")
        if duration > MAX_SEC + 1e-6:
            warnings.append(f"слой {duration:g} с — рендер возьмёт первые {MAX_SEC:g} с")
    return {"errors": list(dict.fromkeys(errors)), "warnings": list(dict.fromkeys(warnings))}


# ---------------------------------------------------------------- страница для браузера


def runtime_js() -> str:
    return RUNTIME_PATH.read_text("utf-8")


_WRAPPER_RE = re.compile(r"<!doctype[^>]*>|</?html\b[^>]*>|</?head\b[^>]*>|</?body\b[^>]*>", re.I)


def author_body(html: str) -> str:
    """Страница агента без своих html/head/body — её содержимое ложится в body обвязки."""
    return _WRAPPER_RE.sub("", html or "")


def document_html(props: dict, *, width: int, height: int, fps: int = FPS, duration: float = 0.0,
                  layer_id: str = "", csp_extra: str = "") -> str:
    """Полная страница: CSP (без сети и eval), прозрачный фон W×H, ``window.__VVF_INIT``, обвязка, страница агента.
    Тот же порядок собирает превью (``codeDocument`` в frontend/src/motion/coderuntime.ts)."""
    init = {"id": layer_id, "width": width, "height": height, "fps": fps, "duration": round(duration, 3),
            "props": resolved_values(props)}
    init_js = json.dumps(init, ensure_ascii=False).replace("</", "<\\/")
    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        f"<meta http-equiv=\"Content-Security-Policy\" content=\"{CSP.format(extra=csp_extra)}\">"
        f"<style>html,body{{margin:0;padding:0;width:{width}px;height:{height}px;overflow:hidden;"
        "background:transparent}</style>"
        f"<script>window.__VVF_INIT={init_js};</script>"
        f"<script>{runtime_js()}</script>"
        f"</head><body>{author_body(str(props.get('html') or ''))}</body></html>"
    )


# ---------------------------------------------------------------- рендер в webm с альфой


def layer_size(props: dict) -> tuple[int, int]:
    w = int(round(min(SIDE_MAX, max(SIDE_MIN, _finite(props.get("w")) or 1080))))
    h = int(round(min(SIDE_MAX, max(SIDE_MIN, _finite(props.get("h")) or 600))))
    return w, h


def frame_count(duration: float, fps: int = FPS) -> int:
    """Кадров на слой: до конца слоя включительно (цикл анимации чуть длиннее слоя — без перескока на кадр 0)."""
    return int(round(min(MAX_SEC, max(0.05, duration)) * fps)) + 1


def cache_key(props: dict, duration: float, fps: int = FPS) -> str:
    w, h = layer_size(props)
    body = json.dumps({"v": RENDERER_VERSION, "w": w, "h": h, "fps": fps, "frames": frame_count(duration, fps),
                       "props": resolved_values(props)}, sort_keys=True, ensure_ascii=False)
    runtime = hashlib.sha256(runtime_js().encode("utf-8")).hexdigest()[:12]
    raw = f"{body}\n{runtime}\n{props.get('html') or ''}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def cache_dir() -> Path:
    """Кэш — в папке «Файлов для монтажа», как у SVG → webm (app/svg_webm.py), но без записей в библиотеке."""
    from app.montage_assets import assets_dir

    path = assets_dir() / CACHE_TAG
    path.mkdir(parents=True, exist_ok=True)
    return path


def code_ref(key: str) -> str:
    return f"{REF_PREFIX}{key}"


def ref_path(ref: Any) -> Path | None:
    """``codelayer:<ключ>`` → готовый webm кэша (или None)."""
    if not isinstance(ref, str) or not ref.startswith(REF_PREFIX):
        return None
    key = ref[len(REF_PREFIX):]
    if not KEY_RE.match(key):
        return None
    path = cache_dir() / f"{key}.webm"
    return path if path.is_file() and path.stat().st_size > 0 else None


def renderer_command() -> list[str]:
    from app.settings import settings
    from app.svg_webm import SvgWebmError

    script = Path(__file__).resolve().parent.parent / "node" / "code-layer.mjs"
    if not script.is_file():
        raise SvgWebmError(f"нет рендера код-слоя {script}")
    node = settings.motion_node
    if not (Path(node).exists() or shutil.which(node)):
        raise SvgWebmError(f"Node не найден: {node!r} (MOTION_NODE)")
    return [node, str(script)]


def build_args(doc: Path, out: Path, props: dict, duration: float, chrome: str, fps: int = FPS,
               command: list[str] | None = None) -> list[str]:
    from app.settings import settings
    from app.user_fonts import registry_path

    w, h = layer_size(props)
    args = list(command or renderer_command())
    args += ["--in", str(doc), "--out", str(out), "--width", str(w), "--height", str(h), "--fps", str(fps),
             "--frames", str(frame_count(duration, fps)), "--chrome", chrome, "--ffmpeg", "ffmpeg",
             "--timeout", str(TIMEOUT_SEC), "--fonts-dir", str(settings.motion_fonts_dir)]
    if registry_path().is_file():
        args += ["--fonts-dir", str(registry_path().parent)]
    return args


def _run(args: list[str], timeout: float) -> str:
    from app.svg_webm import SvgWebmError

    try:
        proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise SvgWebmError(f"код-слой не уложился в {int(timeout)} с") from exc
    except OSError as exc:
        raise SvgWebmError(f"не запустился рендер код-слоя: {exc}") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-3:]
        raise SvgWebmError("код-слой: " + (" ".join(tail) or f"код {proc.returncode}"))
    return proc.stdout


def render_webm(props: dict, duration: float, *, fps: int = FPS, layer_id: str = "",
                run: Callable[[list[str], float], str] | None = None) -> dict:
    """Страница → webm с альфой в кэше: ``{path, key, ref, cached, frames, violations}``.
    Тот же html с теми же значениями и длиной — файл из кэша, браузер не поднимается."""
    from app.browser_lock import BROWSER_LOCK
    from app.svg_webm import SvgWebmError, chromium_path

    key = cache_key(props, duration, fps)
    folder = cache_dir()
    out, meta_path = folder / f"{key}.webm", folder / f"{key}.json"
    with BROWSER_LOCK:  # один Chromium за раз: памяти мало
        if out.is_file() and out.stat().st_size > 0 and meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text("utf-8"))
                return {**meta, "path": str(out), "key": key, "ref": code_ref(key), "cached": True}
            except (OSError, ValueError):
                pass
        chrome = chromium_path()
        if not chrome:
            raise SvgWebmError("нет headless Chromium: задай SVG_CHROMIUM (в образе сервиса — /usr/bin/chromium)")
        w, h = layer_size(props)
        doc = folder / f"{key}.html"
        doc.write_text(document_html(props, width=w, height=h, fps=fps, duration=min(duration, MAX_SEC),
                                     layer_id=layer_id, csp_extra=" file:"), "utf-8")
        part = folder / f"{key}.part.webm"
        stdout = (run or _run)(build_args(doc, part, props, duration, chrome, fps), TIMEOUT_SEC + 30)
        try:
            info = json.loads((stdout or "").strip().splitlines()[-1])
        except (IndexError, ValueError):
            info = {}
        if not part.is_file() or part.stat().st_size == 0:
            raise SvgWebmError("код-слой: рендер не записал файл")
        part.replace(out)
        meta = {"frames": info.get("frames"), "width": info.get("width") or w, "height": info.get("height") or h,
                "fps": fps, "violations": list(info.get("violations") or [])}
        meta_path.write_text(json.dumps(meta, ensure_ascii=False), "utf-8")
        return {**meta, "path": str(out), "key": key, "ref": code_ref(key), "cached": False}


def image_props(props: dict, ref: str) -> dict:
    """Свойства слоя ``image``, которым код-слой едет в компоновщик (кадры webm с альфой — анимация картинки)."""
    from app.motion_fields import _norm_fields, _Report
    from app.motion_schema import PROPS

    w, _h = layer_size(props)
    out = _norm_fields({"w": w}, PROPS["image"], _Report(None), "props")
    out["asset_id"] = ref
    return out


def expand_code_layers(layers: list[dict], notes: list[str],
                       render: Callable[..., dict] | None = None) -> list[dict]:
    """Код-слои → слои ``image`` с отрендеренным webm (``codelayer:<ключ>``); остальные — как есть.
    Ошибка линтера или среды — слой пропущен с пометкой: лучше клип без одной графики, чем падение рендера."""
    if not any(isinstance(l, dict) and l.get("type") == "code" for l in layers):
        return layers
    from app.svg_webm import SvgWebmError

    out: list[dict] = []
    for layer in layers:
        if not isinstance(layer, dict) or layer.get("type") != "code":
            out.append(layer)
            continue
        if layer.get("hidden"):
            continue
        lid = str(layer.get("id") or "?")
        props = layer.get("props") if isinstance(layer.get("props"), dict) else {}
        duration = max(0.05, float(layer.get("end") or 0) - float(layer.get("start") or 0))
        report = lint_code(props, duration)
        if report["errors"]:
            notes.append(f"код-слой {lid} пропущен: {'; '.join(report['errors'][:3])}")
            continue
        try:
            info = (render or render_webm)(props, duration, layer_id=lid)
        except (SvgWebmError, OSError, ValueError) as exc:
            notes.append(f"код-слой {lid} не отрисован: {str(exc)[:200]}")
            continue
        if info.get("violations"):
            notes.append(f"код-слой {lid}: страница звала {', '.join(info['violations'])} — заглушено, поправь код")
        image = {k: copy.deepcopy(v) for k, v in layer.items() if k not in ("type", "props")}
        image["type"] = "image"
        image["props"] = image_props(props, info["ref"])
        image["code_layer"] = True
        out.append(image)
    return out


# ---------------------------------------------------------------- примеры


def examples() -> list[dict]:
    """Примеры из ``assets/code_layers``: ``{name, goal, w, h, duration, manifest, html}``."""
    out: list[dict] = []
    if not EXAMPLES_DIR.is_dir():
        return out
    for meta_path in sorted(EXAMPLES_DIR.glob("*.json")):
        html_path = meta_path.with_suffix(".html")
        if not html_path.is_file():
            continue
        try:
            meta = json.loads(meta_path.read_text("utf-8"))
        except ValueError:
            continue
        out.append({"name": meta_path.stem, "title": meta.get("title") or meta_path.stem, "goal": meta.get("goal") or "",
                    "w": meta.get("w") or 1080, "h": meta.get("h") or 600, "duration": meta.get("duration") or 4,
                    "manifest": norm_manifest(meta.get("manifest")), "html": html_path.read_text("utf-8")})
    return out


def example(name: str) -> dict | None:
    return next((e for e in examples() if e["name"] == name), None)
