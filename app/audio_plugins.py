"""VST3-плагины и встроенные обработки звука: список, ручки, цепочка эффектов, ноты → звук (docs/audio-plugins.md).

Хост — ``pedalboard`` (Spotify, pip): грузит Linux VST3 без окна. Он и плагины живут в отдельном контейнере —
**модуле VST** (docker/vst: Surge XT, LSP, Dragonfly Reverb, Dexed в ``/opt/vst3``); основной образ сервиса их не
содержит. Этот файл — один источник правды для обоих: модуль копирует его к себе и считает им, а сервис при
``VST_URL`` (``http://vst:8000``) отдаёт список, ручки и обработку модулю по HTTP (app/vst_client.py). Модуль не
отвечает — понятная ошибка «модуль VST недоступен»; если pedalboard стоит и здесь (локальный запуск), считается
локально (VST3 нет — шаги пресетов берут встроенные замены ``alt``). Файлы по сети не ходят: у сервиса и модуля
общий том данных ``/data``, в запросе — пути.

Плагины модуля — ``/opt/vst3``, свои — в ``<DATA_DIR>/plugins/vst3``; ``VST3_PATH`` (через ``os.pathsep``)
заменяет оба каталога.

Плагин по id:

* ``builtin:PitchShift`` — встроенная обработка pedalboard (или своя: ``builtin:RingMod``, ``builtin:Drums``);
* ``vst3:Surge XT`` — бандл ``Surge XT.vst3`` с одним плагином;
* ``vst3:lsp-plugins/Compressor Stereo`` — плагин из бандла, где их много.

Шаг цепочки: ``{plugin, params?, bypass?, mix?, alt?}`` или ``{preset: "телефон"}`` (раскрывается в шаги пресета,
app/audio_plugin_presets.py). ``alt`` — встроенная замена, если VST3-плагина нет.

Чужой плагин может уронить процесс, поэтому обработка идёт в отдельном процессе. Эффекты, ноты и песни — в
долгоживущем работнике с кэшем загруженных плагинов (app/audio_plugin_host.py: Surge XT не грузится заново на
каждую задачу, задачи идут параллельно, экземпляр — под замок); скан плагинов и описание ручек — в разовом процессе
``python -m app.audio_plugins <job.json>``. Функции ``render_*`` — то, что они вызывают; песня из нескольких
дорожек, автоматизация ручек и драм-машина со своими сэмплами — app/audio_song.py.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from app.audio_plugin_presets import (
    BUILTINS, BUNDLE_LICENSE, FEATURED_LSP, HIDDEN_PARAM_WORDS, INSTRUMENT_PRESETS, KNOWN, VOICE_PRESETS,
    public_presets,
)

SAMPLE_RATE = 48000
# Меняется — кэш готовых обработок и описаний ручек не подходит (2: выключатели False/True — bool;
# 3: у Surge XT заработали фильтры и вейвшейпер, пресеты звучат иначе).
ENGINE_VERSION = 3
MAX_CHAIN = 12
MAX_PARAMS = 96
MAX_INPUT_SEC = 20 * 60
MAX_NOTES = 4000
MAX_BEATS = 64 * 4
MAX_TAIL_SEC = 10.0
JOB_TIMEOUT_SEC = 600
MANY_PLUGINS = 12  # бандл с большим числом плагинов при сканировании целиком не грузим (LSP — ~200)
ROOT = Path(__file__).resolve().parents[1]

_JOB_LOCK = threading.Semaphore(1)  # разовые процессы (скан, ручки, VST_HOST=0): по одному за раз
_SCAN_LOCK = threading.Lock()
_CACHE: Any = None  # кэш экземпляров плагинов — только внутри работника (app/audio_plugin_host.py)
HOST_OPS = ("effect", "notes", "song")


class PluginError(ValueError):
    """Понятная ошибка для API и агента."""


def available() -> bool:
    """Есть ли pedalboard в ЭТОМ процессе (в модуле VST — да, в образе сервиса — нет)."""
    try:
        import pedalboard  # noqa: F401
    except Exception:  # noqa: BLE001 - нет пакета или его библиотек (libatomic)
        return False
    return True


def remote_url() -> str:
    """Адрес модуля VST (``VST_URL``); пусто — считать в этом процессе."""
    return os.getenv("VST_URL", "").strip().rstrip("/")


def _via_module(remote: Callable[[], Any], local: Callable[[], Any]) -> Any:
    """Через модуль VST; модуль не отвечает — локально, если здесь есть pedalboard, иначе его ошибка."""
    from app import vst_client

    try:
        return remote()
    except vst_client.ModuleDown:
        if available():
            return local()
        raise


# --------------------------------------------------------------------------- где лежат плагины


def _data_dir() -> Path:
    """Каталог данных: настройки сервиса, а в модуле VST (там нет app.settings) — ``DATA_DIR``."""
    try:
        from app.settings import settings
    except ImportError:
        return Path(os.getenv("DATA_DIR", "/data"))
    return settings.data_dir


def user_dir() -> Path:
    return _data_dir() / "plugins" / "vst3"


def cache_dir() -> Path:
    path = _data_dir() / "plugins" / "cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def plugin_dirs() -> list[Path]:
    raw = os.getenv("VST3_PATH", "").strip()
    parts = [p for p in raw.split(os.pathsep) if p.strip()] if raw else ["/opt/vst3", str(user_dir())]
    out: list[Path] = []
    for part in parts:
        path = Path(part.strip())
        if path.is_dir() and path not in out:
            out.append(path)
    return out


def bundles() -> dict[str, Path]:
    """Имя бандла (без .vst3) → путь; одноимённый бандл из первого каталога главнее."""
    out: dict[str, Path] = {}
    for base in plugin_dirs():
        for path in sorted(base.glob("*.vst3")):
            out.setdefault(path.stem, path)
    return out


def parse_id(plugin_id: Any) -> tuple[str, str, str | None]:
    """``builtin:X`` → ("builtin", X, None); ``vst3:Bundle/Name`` → ("vst3", Bundle, Name)."""
    text = str(plugin_id or "").strip()
    kind, _, rest = text.partition(":")
    if kind == "builtin" and rest in BUILTINS or kind == "builtin" and rest == "Drums":
        return "builtin", rest, None
    if kind == "vst3" and rest:
        bundle, _, name = rest.partition("/")
        return "vst3", bundle.strip(), (name.strip() or None)
    raise PluginError(f"плагин «{text}»: нужен builtin:<имя> или vst3:<бандл>[/<плагин>] — список в audio_plugins")


def _bundle_path(bundle: str) -> Path | None:
    return bundles().get(bundle)


def _signature() -> list[list]:
    sig = []
    for name, path in sorted(bundles().items()):
        try:
            sig.append([name, str(path), int(path.stat().st_mtime)])
        except OSError:
            continue
    return sig


# --------------------------------------------------------------------------- список плагинов


def _builtin_entries() -> list[dict]:
    out = [{"id": f"builtin:{name}", "name": name, "label": meta["label"], "kind": "effect", "source": "builtin",
            "license": "GPL-3.0 (pedalboard)" if name != "RingMod" else "свой код", "featured": True}
           for name, meta in BUILTINS.items()]
    out.append({"id": "builtin:Drums", "name": "Drums", "label": "Барабаны (синтез)", "kind": "instrument",
                "source": "builtin", "license": "свой код", "featured": True})
    return out


def _decorate(entry: dict) -> dict:
    meta = KNOWN.get(entry["id"], {})
    bundle, _, name = entry["id"][len("vst3:"):].partition("/")
    label = meta.get("label") or (FEATURED_LSP.get(name) if bundle == "lsp-plugins" else None) or entry["name"]
    featured = bool(meta) or bundle != "lsp-plugins" or name in FEATURED_LSP
    return {**entry, "label": label, "kind": meta.get("kind") or entry.get("kind") or "effect",
            "license": meta.get("license") or BUNDLE_LICENSE.get(bundle, entry.get("license", "")),
            "vendor": meta.get("vendor", ""),
            "key": meta.get("key", []), "featured": featured}


def list_plugins(*, include_all: bool = False, refresh: bool = False) -> dict:
    """Встроенные обработки + VST3 из каталогов (скан в отдельном процессе, кэш по времени файлов).
    При ``VST_URL`` — список модуля; модуль не отвечает — встроенные + причина в ``problems``."""
    if remote_url():
        from app import vst_client

        try:
            return vst_client.list_plugins(include_all=include_all, refresh=refresh)
        except vst_client.ModuleDown as exc:
            if not available():
                return {"available": False, "dirs": [], "user_dir": str(user_dir()), "plugins": _builtin_entries(),
                        "problems": [str(exc)]}
            local = list_plugins_local(include_all=include_all, refresh=refresh)
            return {**local, "problems": [str(exc), *local["problems"]]}
    return list_plugins_local(include_all=include_all, refresh=refresh)


def list_plugins_local(*, include_all: bool, refresh: bool) -> dict:
    vst: list[dict] = []
    problems: list[str] = []
    if available() and bundles():
        sig = _signature()
        cache = cache_dir() / "scan.json"
        with _SCAN_LOCK:
            data = None
            if not refresh and cache.is_file():
                try:
                    data = json.loads(cache.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    data = None
            if not data or data.get("signature") != sig or data.get("engine") != ENGINE_VERSION:
                result = run_job({"op": "scan"}, timeout=300)
                data = {"signature": sig, "engine": ENGINE_VERSION, "plugins": result.get("plugins", []),
                        "problems": result.get("problems", [])}
                cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        vst = [_decorate(e) for e in data.get("plugins", [])]
        problems = list(data.get("problems", []))
    if not include_all:
        vst = [e for e in vst if e.get("featured")]
    return {"available": available(), "dirs": [str(p) for p in plugin_dirs()], "user_dir": str(user_dir()),
            "plugins": [*_builtin_entries(), *vst], "problems": problems}


def _scan() -> dict:
    """В процессе-работнике: что в каждом бандле и инструмент ли это."""
    import pedalboard as pb

    user = user_dir().resolve() if user_dir().exists() else None
    plugins, problems = [], []
    for bundle, path in bundles().items():
        source = "user" if user is not None and user in path.resolve().parents else "bundled"
        try:
            names = list(pb.VST3Plugin.get_plugin_names_for_file(str(path)))
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{bundle}: не читается ({str(exc)[:200]})")
            continue
        for name in names:
            pid = f"vst3:{bundle}" if len(names) == 1 else f"vst3:{bundle}/{name}"
            kind = KNOWN.get(pid, {}).get("kind")
            if kind is None and len(names) <= MANY_PLUGINS:
                try:
                    plugin = pb.load_plugin(str(path), plugin_name=name) if len(names) > 1 else pb.load_plugin(str(path))
                    kind = "instrument" if plugin.is_instrument else "effect"
                    del plugin
                except Exception as exc:  # noqa: BLE001
                    problems.append(f"{pid}: не загрузился ({str(exc)[:200]})")
                    continue
            plugins.append({"id": pid, "name": name, "bundle": bundle, "kind": kind or "effect", "source": source})
    return {"plugins": plugins, "problems": problems}


# --------------------------------------------------------------------------- ручки плагина

_NUM_RE = re.compile(r"^\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+))\s*([A-Za-z%]*)")
_UNIT_SCALE = {"s": 1000.0, "sec": 1000.0, "khz": 1000.0}


def _text_number(text: Any) -> float | None:
    """«250.0 ms» → 250; «1.2 s» → 1200 (мс); «3 kHz» → 3000; «5 voices» → 5."""
    m = _NUM_RE.match(str(text))
    if not m:
        return None
    return float(m.group(1)) * _UNIT_SCALE.get(m.group(2).lower(), 1.0)


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def hidden_param(name: str) -> bool:
    return any(word in name for word in HIDDEN_PARAM_WORDS)


def _is_switch(current: Any, options: list[str]) -> bool:
    """Выключатель: настоящий bool или ручка со значениями ровно False/True (pedalboard отдаёт её не bool-ом,
    а ставить требует bool — так у Dexed: op1_switch, mono_mode…)."""
    return isinstance(current, bool) or (len(options) == 2 and {o.casefold() for o in options} == {"false", "true"})


def _as_bool(value: Any) -> bool:
    return value.strip().lower() in ("1", "true", "on", "yes") if isinstance(value, str) else bool(value)


def _describe_loaded(plugin: Any) -> list[dict]:
    out = []
    for name, prm in plugin.parameters.items():
        if hidden_param(name):
            continue
        try:
            value = getattr(plugin, name)
            options = [str(v) for v in (prm.valid_values or [])]
        except Exception:  # noqa: BLE001
            continue
        row: dict = {"name": name, "unit": str(getattr(prm, "units", "") or "")}
        if _is_switch(value, options):
            row.update(kind="bool", value=_as_bool(str(value)) if not isinstance(value, bool) else value)
        elif isinstance(value, (int, float)):
            lo, hi, step = (list(prm.range) + [None, None, None])[:3]
            row.update(kind="number", value=_finite(value), min=_finite(lo), max=_finite(hi), step=_finite(step))
        elif options and len(options) <= 64 and any(_text_number(o) is None for o in options):
            row.update(kind="choice", value=str(value), options=options)
        elif options:
            nums = [n for n in (_text_number(o) for o in options) if n is not None]
            row.update(kind="number", value=_text_number(value), min=min(nums) if nums else None,
                       max=max(nums) if nums else None, text=str(value))
        else:
            row.update(kind="text", value=str(value))
        out.append(row)
    return out


def describe(plugin_id: str) -> dict:
    """Ручки плагина: имя, вид (number/bool/choice/text), значение, пределы. VST3 — в модуле VST или в процессе-работнике, с кэшем."""
    kind, name, _ = parse_id(plugin_id)
    if kind == "builtin":
        meta = BUILTINS.get(name, {"label": "Барабаны (синтез)", "params": {}})
        return {"id": plugin_id, "label": meta["label"], "key": list(meta["params"]),
                "params": [{"name": k, "kind": "number", "min": v[0], "max": v[1], "value": v[2]}
                           for k, v in meta["params"].items()]}
    if remote_url():
        from app import vst_client

        return _via_module(lambda: vst_client.describe(plugin_id), lambda: describe_local(plugin_id))
    return describe_local(plugin_id)


def describe_local(plugin_id: str) -> dict:
    _, name, inner = parse_id(plugin_id)
    path = _bundle_path(name)
    if path is None:
        raise PluginError(f"VST3 «{name}» не найден в {', '.join(map(str, plugin_dirs())) or 'каталогах плагинов'}")
    key = hashlib.sha1(f"{plugin_id}|{path}|{int(path.stat().st_mtime)}|{ENGINE_VERSION}".encode()).hexdigest()[:20]
    cache = cache_dir() / f"describe-{key}.json"
    if cache.is_file():
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    result = run_job({"op": "describe", "plugin": plugin_id}, timeout=180)
    meta = KNOWN.get(plugin_id, {})
    out = {"id": plugin_id, "label": meta.get("label") or (inner or name), "key": meta.get("key", []),
           "instrument": result.get("instrument", False), "params": result.get("params", [])}
    cache.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def _set_param(plugin: Any, name: str, value: Any, warnings: list[str], where: str) -> None:
    if name not in plugin.parameters:
        warnings.append(f"{where}: ручки «{name}» нет — пропущена")
        return
    prm = plugin.parameters[name]
    try:
        current = getattr(plugin, name)
        options = [str(v) for v in (prm.valid_values or [])]
        if _is_switch(current, options) or isinstance(value, bool):
            setattr(plugin, name, _as_bool(value))
            return
        if isinstance(value, str):
            # Имена программ Dexed добиты пробелами до 10 знаков («LAURIE    », «FLEXI    4»): сравниваем без них.
            wanted = " ".join(value.split()).casefold()
            exact = next((o for o in options if o == value), None) or \
                next((o for o in options if " ".join(o.split()).casefold() == wanted), None)
            if exact is not None:
                setattr(plugin, name, exact)
                return
            if _text_number(value) is None:
                warnings.append(f"{where}: «{name}» = «{value}» — нет такого значения ({', '.join(options[:12])}…)")
                return
            value = _text_number(value)
        number = _finite(value)
        if number is None:
            warnings.append(f"{where}: «{name}» — нужно число или строка, пришло {value!r}")
            return
        if isinstance(current, (int, float)):
            lo, hi = (list(prm.range) + [None, None])[:2]
            if lo is not None and number < lo:
                number = float(lo)
            if hi is not None and number > hi:
                number = float(hi)
            setattr(plugin, name, number)
            return
        scored = [(abs(n - number), o) for o, n in ((o, _text_number(o)) for o in options) if n is not None]
        if not scored:
            warnings.append(f"{where}: «{name}» не числовая ручка ({', '.join(options[:12])})")
            return
        setattr(plugin, name, min(scored)[1])
    except Exception as exc:  # noqa: BLE001 - одна ручка не должна ронять обработку
        warnings.append(f"{where}: «{name}» не встала ({str(exc)[:120]})")


# --------------------------------------------------------------------------- цепочка: проверка и раскрытие


def _clean_params(raw: Any, problems: list[str], where: str) -> dict:
    if raw in (None, ""):
        return {}
    if not isinstance(raw, dict):
        problems.append(f"{where}.params: нужен объект {{ручка: значение}}")
        return {}
    out = {}
    for key, value in list(raw.items())[:MAX_PARAMS]:
        if not isinstance(key, str) or not key or len(key) > 80:
            continue
        if isinstance(value, bool) or (isinstance(value, str) and len(value) <= 80):
            out[key] = value
        elif _finite(value) is not None:
            out[key] = round(float(value), 6)
        else:
            problems.append(f"{where}.params.{key}: число, строка или true/false")
    return out


def normalize_chain(raw: Any, problems: list[str] | None = None) -> list[dict]:
    """Цепочка из запроса/слоя → [{plugin|preset, params?, bypass?, mix?}]; мусор отброшен с пометкой."""
    problems = problems if problems is not None else []
    if isinstance(raw, str):
        raw = [{"preset": raw}]
    if raw in (None, ""):
        return []
    if not isinstance(raw, list):
        problems.append("цепочка — список шагов [{plugin, params} | {preset}] или имя пресета")
        return []
    out: list[dict] = []
    for i, step in enumerate(raw[:MAX_CHAIN]):
        where = f"шаг {i + 1}"
        if isinstance(step, str):
            step = {"preset": step}
        if not isinstance(step, dict):
            problems.append(f"{where}: нужен объект")
            continue
        item: dict = {}
        if step.get("preset") not in (None, ""):
            preset = str(step["preset"]).strip()
            if preset not in VOICE_PRESETS:
                problems.append(f"{where}: пресета «{preset}» нет ({', '.join(VOICE_PRESETS)})")
                continue
            item["preset"] = preset
        else:
            try:
                parse_id(step.get("plugin"))
            except PluginError as exc:
                problems.append(f"{where}: {exc}")
                continue
            item["plugin"] = str(step["plugin"]).strip()
            params = _clean_params(step.get("params"), problems, where)
            if params:
                item["params"] = params
        if step.get("bypass") is True:
            item["bypass"] = True
        mix = _finite(step.get("mix"))
        if mix is not None and step.get("mix") is not None:
            item["mix"] = round(min(1.0, max(0.0, mix)), 3)
        out.append(item)
    if isinstance(raw, list) and len(raw) > MAX_CHAIN:
        problems.append(f"шагов больше {MAX_CHAIN} — лишние отброшены")
    return out


def expand_chain(chain: list[dict]) -> tuple[list[dict], float]:
    """Пресеты → их шаги (с заменами ``alt``); ответ: шаги и хвост (с), который нужен ревербам пресетов."""
    steps: list[dict] = []
    tail = 0.0
    for item in chain:
        if item.get("bypass"):
            continue
        if item.get("preset"):
            preset = VOICE_PRESETS[item["preset"]]
            tail = max(tail, float(preset.get("tail", 0.0)))
            for step in preset["chain"]:
                step = copy.deepcopy(step)
                if "mix" in item:
                    step["mix"] = item["mix"]
                steps.append(step)
        else:
            steps.append(copy.deepcopy(item))
    return steps, tail


def normalize_layer_spec(raw: Any, problems: list[str] | None = None) -> dict | None:
    """``props.vst`` слоя-звука: исходник, готовый файл, цепочка, обход, рисунок нот, песня (для повторной правки)."""
    problems = problems if problems is not None else []
    if raw in (None, False):
        return None
    if not isinstance(raw, dict):
        problems.append("vst: нужен объект {source, rendered, chain, bypass, pattern}")
        return None
    out: dict = {}
    for key in ("source", "rendered"):
        value = raw.get(key)
        if isinstance(value, (int, str)) and not isinstance(value, bool) and str(value).strip():
            out[key] = str(value).strip()[:200]
    chain = normalize_chain(raw.get("chain"), problems)
    if chain:
        out["chain"] = chain
    if raw.get("bypass") is True:
        out["bypass"] = True
    song = raw.get("song")
    if isinstance(song, dict):
        from app.audio_song import SONG_JSON_LIMIT, normalize_song

        try:
            clean = normalize_song(song, [])
        except PluginError as exc:
            problems.append(f"vst.song: {exc}")
        else:
            if len(json.dumps(clean, ensure_ascii=False)) <= SONG_JSON_LIMIT:
                out["song"] = clean
            else:
                problems.append(f"vst.song: больше {SONG_JSON_LIMIT // 1000} КБ — не сохранена")
    pattern = raw.get("pattern")
    if isinstance(pattern, dict):
        try:
            text = json.dumps(pattern, ensure_ascii=False)
        except (TypeError, ValueError):
            text = ""
        if 0 < len(text) <= 20000:
            out["pattern"] = json.loads(text)
        elif text:
            problems.append("vst.pattern: больше 20 КБ — не сохранён")
    return out or None


# --------------------------------------------------------------------------- обработка (в процессе-работнике)


class _RingMod:
    """Кольцевой модулятор: голос × синус (классический «голос робота» на 30–60 Гц)."""

    def __init__(self, frequency_hz: float = 50.0, mix: float = 0.7) -> None:
        self.frequency_hz, self.mix = frequency_hz, mix
        self._phase = 0.0

    def process(self, audio: Any, sample_rate: float, reset: bool = True) -> Any:
        """Блоками (автоматизация) — с ``reset=False``: фаза несущей продолжается."""
        import numpy as np

        if reset:
            self._phase = 0.0
        step = 2 * np.pi * self.frequency_hz / float(sample_rate)
        phase = self._phase + step * np.arange(audio.shape[-1], dtype=np.float64)
        self._phase = float((self._phase + step * audio.shape[-1]) % (2 * np.pi))
        carrier = np.sin(phase).astype(np.float32)
        return (1 - self.mix) * audio + self.mix * audio * carrier

    def __call__(self, audio: Any, sample_rate: float) -> Any:
        return self.process(audio, sample_rate, reset=True)

    def reset(self) -> None:
        self._phase = 0.0


def _builtin(name: str, params: dict, warnings: list[str], where: str) -> Any:
    import pedalboard as pb

    spec = BUILTINS[name]["params"]
    kwargs = {}
    for key, value in params.items():
        if key not in spec:
            warnings.append(f"{where}: у {name} нет ручки «{key}» ({', '.join(spec) or 'ручек нет'})")
            continue
        number = _finite(value)
        if number is None:
            warnings.append(f"{where}: «{key}» — нужно число")
            continue
        lo, hi, _ = spec[key]
        kwargs[key] = min(hi, max(lo, number))
    if name == "RingMod":
        return _RingMod(**kwargs)
    return getattr(pb, name)(**kwargs)


def set_instance_cache(cache: Any) -> None:
    """Работник модуля (app/audio_plugin_host.py) включает кэш экземпляров для своих задач."""
    global _CACHE
    _CACHE = cache


class Lease:
    """VST3-плагины одной задачи: из кэша работника (под замок, в исходном состоянии) или загруженные заново;
    в конце задачи кэшированные возвращаются, а после сбоя плагина (не PluginError) — выбрасываются."""

    def __init__(self) -> None:
        self._held: list[Any] = []

    def vst(self, plugin_id: str) -> Any:
        if _CACHE is None:
            from app.audio_plugin_host import prepare_fresh

            plugin = _load_vst(plugin_id)
            prepare_fresh(plugin_id, plugin)
            return plugin
        entry = _CACHE.acquire(plugin_id)
        self._held.append(entry)
        return entry.plugin

    def on_main(self, fn: Callable[[], Any]) -> Any:
        """Выполнить в главном потоке работника (смена программы Dexed из другого потока не применяется)."""
        return _CACHE._on_main(fn) if _CACHE is not None else fn()

    def __enter__(self) -> "Lease":
        return self

    def __exit__(self, exc_type: Any, *_: Any) -> None:
        for entry in self._held:
            if exc_type is not None and not issubclass(exc_type, PluginError):
                _CACHE.drop(entry)
            else:
                _CACHE.release(entry)
        self._held.clear()


def _load_vst(plugin_id: str) -> Any:
    import pedalboard as pb

    _, bundle, inner = parse_id(plugin_id)
    path = _bundle_path(bundle)
    if path is None:
        raise PluginError(f"VST3 «{bundle}» не найден")
    return pb.load_plugin(str(path), plugin_name=inner) if inner else pb.load_plugin(str(path))


def _build(step: dict, warnings: list[str], used: list[str], where: str, lease: Lease) -> list[Any]:
    """Шаг → готовые обработки; VST3 нет или не грузится — его замена ``alt`` (с пометкой)."""
    kind, name, _ = parse_id(step["plugin"])
    if kind == "builtin":
        used.append(step["plugin"])
        return [_builtin(name, step.get("params") or {}, warnings, where)]
    try:
        plugin = lease.vst(step["plugin"])
    except Exception as exc:  # noqa: BLE001
        if step.get("alt"):
            warnings.append(f"{where}: {step['plugin']} нет ({str(exc)[:100]}) — взята встроенная замена")
            out = []
            for k, alt in enumerate(step["alt"]):
                out += _build(alt, warnings, used, f"{where}.alt{k + 1}", lease)
            return out
        raise PluginError(f"{where}: {step['plugin']} не загрузился: {str(exc)[:200]}") from None
    for key, value in (step.get("params") or {}).items():
        _set_param(plugin, key, value, warnings, where)
    used.append(step["plugin"])
    return [plugin]


def _stereo(audio: Any) -> Any:
    import numpy as np

    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim == 1:
        audio = audio[None, :]
    if audio.shape[0] == 1:
        return np.repeat(audio, 2, axis=0)
    return audio[:2]


def _is_vst3(proc: Any) -> bool:
    return type(proc).__name__ in ("VST3Plugin", "ExternalPlugin")


def _process(proc: Any, audio: Any, sample_rate: int) -> Any:
    """Обработка целиком. VST3 — с ``reset=False``: экземпляр уже в исходном состоянии (свежий или возвращённый
    кэшем), а ``reset=True`` у VST3 pedalboard разрешает только в главном потоке (задачи работника — в своих потоках).
    Встроенные обработки — с ``reset=True``: иначе задержка (PitchShift, ~0.1 с) не выдаётся и звук пропадает."""
    reset = not _is_vst3(proc)

    def run(x: Any) -> Any:
        return proc.process(x, sample_rate, reset=reset) if hasattr(proc, "process") else proc(x, sample_rate)

    try:
        out = run(audio)
    except Exception:  # noqa: BLE001 - моно-плагин на стерео: гоняем середину и раздаём на оба канала
        out = run(audio.mean(axis=0, keepdims=True))
    return _stereo(out)


def _apply_steps(audio: Any, steps: list[dict], sample_rate: int, warnings: list[str], used: list[str],
                 lease: Lease) -> Any:
    for i, step in enumerate(steps):
        procs = _build(step, warnings, used, f"шаг {i + 1}", lease)
        dry = audio
        for proc in procs:
            audio = _process(proc, audio, sample_rate)
        mix = step.get("mix")
        if mix is not None and mix < 1:
            n = min(audio.shape[-1], dry.shape[-1])
            audio = dry[:, :n] * (1 - mix) + audio[:, :n] * mix
    return audio


def _finish(audio: Any, sample_rate: int, min_len: int, out_path: Path, *, target_peak: float | None,
            trim_tail: bool) -> dict:
    """Срезать тихий хвост (не короче ``min_len``), затухание 15 мс, защита от перегруза, запись WAV."""
    import numpy as np
    from pedalboard.io import AudioFile

    audio = np.nan_to_num(audio, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)
    if trim_tail and audio.shape[-1] > min_len:
        level = np.abs(audio).max(axis=0)
        loud = np.nonzero(level[min_len:] > 10 ** (-70 / 20))[0]
        audio = audio[:, :min_len + (int(loud[-1]) + 1 if loud.size else 0)]
    fade = min(audio.shape[-1], int(0.015 * sample_rate))
    if fade > 1:
        audio[:, -fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
    peak = float(np.abs(audio).max()) if audio.size else 0.0
    gain = 1.0
    if target_peak is not None and peak > 1e-5:
        gain = target_peak / peak
    elif peak > 0.98:
        gain = 0.98 / peak
    audio *= gain
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with AudioFile(str(out_path), "w", sample_rate, audio.shape[0]) as f:
        f.write(audio)
    peak_out = peak * gain
    return {"duration": round(audio.shape[-1] / sample_rate, 3),
            "peak_db": round(20 * math.log10(peak_out), 1) if peak_out > 1e-9 else None,
            "gain_db": round(20 * math.log10(gain), 1) if gain != 1.0 else 0.0}


def render_effect_chain(in_path: str | Path, chain: Any, out_path: str | Path, *, tail: float | None = None,
                        sample_rate: int = SAMPLE_RATE) -> dict:
    """Звук ``in_path`` (WAV/FLAC/MP3/OGG) через цепочку → WAV ``out_path``. Ответ: длина, пик, что сработало."""
    import numpy as np
    from pedalboard.io import AudioFile

    problems: list[str] = []
    chain = normalize_chain(chain, problems)
    if not chain:
        raise PluginError("пустая цепочка" + (f": {'; '.join(problems)}" if problems else ""))
    steps, preset_tail = expand_chain(chain)
    tail = preset_tail if tail is None else min(MAX_TAIL_SEC, max(0.0, float(tail)))
    with AudioFile(str(in_path)).resampled_to(sample_rate) as f:
        if f.frames / sample_rate > MAX_INPUT_SEC:
            raise PluginError(f"звук длиннее {MAX_INPUT_SEC // 60} минут")
        audio = _stereo(f.read(f.frames))
    length = audio.shape[-1]
    if tail > 0:
        audio = np.concatenate([audio, np.zeros((2, int(tail * sample_rate)), dtype=np.float32)], axis=1)
    warnings: list[str] = list(problems)
    used: list[str] = []
    started = time.time()
    with Lease() as lease:
        audio = _apply_steps(audio, steps, sample_rate, warnings, used, lease)
    report = _finish(audio, sample_rate, length, Path(out_path), target_peak=None, trim_tail=True)
    return {**report, "plugins": used, "warnings": warnings, "seconds": round(time.time() - started, 2)}


# --------------------------------------------------------------------------- ноты → звук


def normalize_notes(raw: Any, problems: list[str]) -> list[dict]:
    if not isinstance(raw, list) or not raw:
        raise PluginError("notes: список нот [{pitch, start, dur, vel?}] (start и dur — в долях, четверть = 1)")
    out = []
    for i, note in enumerate(raw[:MAX_NOTES]):
        if not isinstance(note, dict):
            problems.append(f"нота {i + 1}: нужен объект")
            continue
        pitch, start, dur = _finite(note.get("pitch")), _finite(note.get("start")), _finite(note.get("dur", 1))
        vel = _finite(note.get("vel", 100))
        if pitch is None or start is None or dur is None or not 0 <= pitch <= 127 or start < 0 or dur <= 0:
            problems.append(f"нота {i + 1}: pitch 0…127, start ≥ 0, dur > 0")
            continue
        out.append({"pitch": int(round(pitch)), "start": float(start), "dur": max(1 / 64, float(dur)),
                    "vel": int(min(127, max(1, round(vel if vel is not None else 100))))})
    if len(raw) > MAX_NOTES:
        problems.append(f"нот больше {MAX_NOTES} — лишние отброшены")
    if not out:
        raise PluginError("ни одной годной ноты: " + "; ".join(problems[:5]))
    return out


def resolve_instrument(preset: str | None, plugin: str | None, params: dict | None) -> dict:
    """Пресет инструмента и/или плагин → {plugin, params, post, tail, preset}."""
    if preset:
        if preset not in INSTRUMENT_PRESETS:
            raise PluginError(f"пресета инструмента «{preset}» нет ({', '.join(INSTRUMENT_PRESETS)})")
        data = INSTRUMENT_PRESETS[preset]
        return {"plugin": data["plugin"], "params": {**data.get("params", {}), **(params or {})},
                "post": copy.deepcopy(data.get("post", [])), "tail": float(data.get("tail", 0.5)), "preset": preset,
                "arp": copy.deepcopy(data.get("arp"))}
    if not plugin:
        raise PluginError("нужен preset (surge-bass, surge-pad…) или plugin (vst3:… инструмент)")
    parse_id(plugin)
    return {"plugin": plugin, "params": dict(params or {}), "post": [], "tail": 1.0, "preset": None, "arp": None}


def render_instrument(plugin: str | None, params: dict | None, notes: Any, tempo: float, length: float | None,
                      out_path: str | Path, *, preset: str | None = None, tail: float | None = None,
                      samples: dict | None = None, sample_rate: int = SAMPLE_RATE) -> dict:
    """Ноты (доли такта) на инструменте → WAV. ``length`` — длина в долях (нет — по последней ноте).
    ``samples`` — барабанам свой звук на ноту {"36": путь к файлу}."""
    import numpy as np

    problems: list[str] = []
    inst = resolve_instrument(preset, plugin, _clean_params(params, problems, "params"))
    notes = normalize_notes(notes, problems)
    tempo = float(tempo or 120)
    if not 30 <= tempo <= 300:
        raise PluginError("tempo: 30…300 ударов в минуту")
    beat_sec = 60.0 / tempo
    end_beats = max(n["start"] + n["dur"] for n in notes)
    length = float(length) if length else math.ceil(end_beats)
    if not 0 < length <= MAX_BEATS:
        raise PluginError(f"длина: до {MAX_BEATS} долей ({MAX_BEATS // 4} тактов)")
    notes = [n for n in notes if n["start"] < length]
    tail = inst["tail"] if tail is None else min(MAX_TAIL_SEC, max(0.0, float(tail)))
    seconds = length * beat_sec + tail
    warnings, used = list(problems), []
    started = time.time()
    from app import audio_song as AS

    if inst.get("arp"):
        notes = AS.arpeggiate(notes, inst["arp"], length)
    with Lease() as lease:
        audio = AS.play(inst, notes, seconds, sample_rate, beat_sec, length, warnings, used, lease,
                        samples=samples)
        if inst["post"]:
            audio = _apply_steps(audio, inst["post"], sample_rate, warnings, used, lease)
    min_len = int(length * beat_sec * sample_rate)
    if audio.shape[-1] < min_len:
        audio = np.pad(audio, ((0, 0), (0, min_len - audio.shape[-1])))
    report = _finish(audio, sample_rate, min_len, Path(out_path), target_peak=10 ** (-3 / 20), trim_tail=True)
    if report["peak_db"] is None:
        warnings.append("тишина: инструмент не издал звука (проверьте ноты и ручки)")
    return {**report, "plugins": used, "warnings": warnings, "notes": len(notes), "beats": length,
            "tempo": tempo, "preset": inst["preset"], "seconds": round(time.time() - started, 2)}


# --------------------------------------------------------------------------- процесс-работник


def _describe_job(plugin_id: str) -> dict:
    plugin = _load_vst(plugin_id)
    return {"instrument": bool(getattr(plugin, "is_instrument", False)), "params": _describe_loaded(plugin)}


def _dispatch(job: dict) -> dict:
    op = job.get("op")
    if op == "scan":
        return _scan()
    if op == "describe":
        return _describe_job(str(job["plugin"]))
    if op == "effect":
        return render_effect_chain(job["in"], job["chain"], job["out"], tail=job.get("tail"))
    if op == "notes":
        return render_instrument(job.get("plugin"), job.get("params"), job["notes"], job.get("tempo", 120),
                                 job.get("length"), job["out"], preset=job.get("preset"), tail=job.get("tail"),
                                 samples=job.get("samples"))
    if op == "song":
        from app import audio_song as AS

        return AS.render_song(job["song"], job["out"], only=job.get("track"))
    raise PluginError(f"неизвестная операция {op!r}")


def run_job(job: dict, *, timeout: int = JOB_TIMEOUT_SEC) -> dict:
    """Обработка (``op`` effect/notes/song): при ``VST_URL`` — в модуле VST, иначе в работнике здесь.
    Пути ``in``/``out`` — в общем томе данных. Ошибка → PluginError (модуль не отвечает — ModuleDown)."""
    if remote_url() and job.get("op") in HOST_OPS:
        from app import vst_client

        return _via_module(lambda: vst_client.run_job(job, timeout=timeout), lambda: run_job_local(job, timeout=timeout))
    return run_job_local(job, timeout=timeout)


def host_enabled() -> bool:
    """Долгоживущий работник с кэшем плагинов (по умолчанию); ``VST_HOST=0`` — процесс на каждую задачу (этап 1)."""
    return os.getenv("VST_HOST", "1").strip().lower() not in ("0", "false", "no", "off")


def run_job_local(job: dict, *, timeout: int) -> dict:
    """Задание в отдельном процессе (плагин упадёт — упадёт он, а не сервис): эффекты/ноты/песни — в долгоживущем
    работнике с кэшем плагинов, остальное — в разовом процессе."""
    if not available():
        raise PluginError("модуль VST недоступен: VST_URL не задан, а pedalboard здесь не установлен "
                          "(эффекты и ноты считает контейнер vst — docs/audio-plugins.md)")
    if job.get("op") in HOST_OPS and host_enabled():
        from app.audio_plugin_host import host

        result = host().submit(job, timeout=timeout)
        result.pop("_rss_mb", None)
        if not result.get("ok"):
            raise PluginError(result.get("error") or "обработка не удалась")
        return result
    work = _data_dir() / "tmp" / "plugin-jobs"
    work.mkdir(parents=True, exist_ok=True)
    stamp = hashlib.sha1(f"{time.time_ns()}{os.getpid()}{threading.get_ident()}".encode()).hexdigest()[:12]
    job_path, result_path = work / f"job-{stamp}.json", work / f"result-{stamp}.json"
    job_path.write_text(json.dumps({**job, "result": str(result_path)}, ensure_ascii=False), encoding="utf-8")
    try:
        with _JOB_LOCK:
            proc = subprocess.run([sys.executable, "-m", "app.audio_plugins", str(job_path)], cwd=str(ROOT),
                                  capture_output=True, text=True, timeout=timeout, check=False)
        if not result_path.is_file():
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
            raise PluginError(f"плагин упал (код {proc.returncode}): {' | '.join(tail)[:400]}")
        result = json.loads(result_path.read_text(encoding="utf-8"))
    except subprocess.TimeoutExpired:
        raise PluginError(f"обработка дольше {timeout} с — остановлена") from None
    finally:
        job_path.unlink(missing_ok=True)
        result_path.unlink(missing_ok=True)
    if not result.get("ok"):
        raise PluginError(result.get("error") or "обработка не удалась")
    return result


def _worker_main(argv: list[str]) -> int:
    job = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    try:
        result = {"ok": True, **_dispatch(job)}
    except PluginError as exc:
        result = {"ok": False, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - ошибка плагина → текст в ответ
        result = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
    Path(job["result"]).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    sys.stdout.flush()
    os._exit(0)  # без деструкторов плагинов: некоторые VST3 падают при выгрузке (DPF warning), результат уже записан


if __name__ == "__main__":
    raise SystemExit(_worker_main(sys.argv[1:]))
