"""Правки человека отдельно от правок агента и замки для агентов (docs/specs/human-overrides.md).

В настройках клипа два необязательных поля:

* ``overrides`` — ``{id слоя: [путь, …]}``: какие свойства слоя человек поменял руками («закрепил»). Значения
  остаются в самом слое; при записи агента сервис возвращает их из сохранённого слоя.
* ``locks`` — ``{"layers": [id…], "tracks": [ключ…]}``: что агентам трогать нельзя. Дорожки: ``g0``…``g7``
  (графика), ``audio`` (аудиослои), ``camera`` (ключи камеры), ``inserts`` (вставки).

Кто пишет, решает ``acting_as`` (contextvar): ``human`` — браузер владельца, ``agent`` — инструменты моделей
(``run_tool(validate=True)``) и HTTP с токеном агента, ``None`` — сам сервис. Охрана записи —
``guard_render_write`` в ``store.set_clip_plan_render_settings``.
"""

from __future__ import annotations

import contextvars
import copy
import re
from contextlib import contextmanager
from typing import Any, Iterator

HUMAN = "human"
AGENT = "agent"

_ACTOR: contextvars.ContextVar[str | None] = contextvars.ContextVar("vvf_edit_actor", default=None)
_SOFT: contextvars.ContextVar[bool] = contextvars.ContextVar("vvf_edit_soft", default=False)
_NOTES: contextvars.ContextVar[list[str] | None] = contextvars.ContextVar("vvf_edit_notes", default=None)

MAX_TRACK = 7  # как app/motion_limits.py
TRACK_RE = re.compile(r"^(g[0-7]|audio|camera|inserts)$")
PATH_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,31}(\.[A-Za-z0-9_]{1,32})?$")
MAX_PATHS = 60
MAX_LOCKED = 200
# Поля, которые не закрепляются: имя и тип слоя, «🔒 на кадре» (его меняет только человек).
_NOT_PINNED = {"id", "type", "locked"}
# Словарные поля — закрепляются по ключам: props.text, keys.x.
_NESTED = ("props", "keys")
_TIMING = {"start", "end"}

_PATH_RU = {
    "start": "начало", "end": "конец", "x": "положение x", "y": "положение y", "scale": "масштаб",
    "rotation": "поворот", "opacity": "прозрачность", "hidden": "видимость", "track": "дорожка", "name": "имя",
    "in": "появление", "out": "исчезание", "loop": "цикл", "shadow": "тень", "blend": "наложение",
    "props.text": "текст", "props.color": "цвет", "props.fill": "заливка", "props.size": "размер шрифта",
    "props.font": "шрифт", "props.stroke": "обводка", "props.asset_id": "файл", "props.volume": "громкость",
}
_TRACK_RU = {"audio": "Звуки", "camera": "Камера", "inserts": "Вставки"}


class AgentLockError(ValueError):
    """Агент тронул запертое человеком; ``problems`` — что именно (для ответа модели)."""

    def __init__(self, problems: list[str]):
        super().__init__("заперто человеком: " + "; ".join(problems))
        self.problems = problems


# --------------------------------------------------------------------------- кто пишет


@contextmanager
def acting_as(actor: str | None, *, soft: bool = False) -> Iterator[None]:
    """Записи внутри блока — от имени ``actor``. ``soft`` — агент целиком пересобирает клип: запертое
    не отказ, а восстанавливается."""
    token = _ACTOR.set(actor)
    soft_token = _SOFT.set(bool(soft))
    try:
        yield
    finally:
        _SOFT.reset(soft_token)
        _ACTOR.reset(token)


def current_actor() -> str | None:
    return _ACTOR.get()


@contextmanager
def collect_notes() -> Iterator[list[str]]:
    """Собрать заметки «оставлено как у человека» за вызов инструмента."""
    notes: list[str] = []
    token = _NOTES.set(notes)
    try:
        yield notes
    finally:
        _NOTES.reset(token)


def _note(text: str) -> None:
    notes = _NOTES.get()
    if notes is not None and text not in notes:
        notes.append(text)


# --------------------------------------------------------------------------- форма полей


def track_key(layer: dict) -> str:
    """Дорожка таймлайна, на которой лежит слой: аудио — «Звуки», остальное — «Графика N»."""
    if layer.get("type") == "audio":
        return "audio"
    try:
        track = int(layer.get("track") or 0)
    except (TypeError, ValueError):
        track = 0
    return f"g{max(0, min(MAX_TRACK, track))}"


def track_title(key: str) -> str:
    if key in _TRACK_RU:
        return _TRACK_RU[key]
    return f"Графика {int(key[1:]) + 1}" if key.startswith("g") else key


def path_title(path: str) -> str:
    if path in _PATH_RU:
        return _PATH_RU[path]
    if path.startswith("keys."):
        return f"анимация {path[5:]}"
    return path.split(".", 1)[-1]


def normalize_marks(src: dict, layers: list[dict]) -> dict:
    """``overrides`` и ``locks`` из сырых настроек, только для существующих слоёв; пустое не пишется."""
    ids = {str(l.get("id")) for l in layers if isinstance(l, dict)}
    out: dict = {}
    raw = src.get("overrides")
    if isinstance(raw, dict):
        overrides: dict[str, list[str]] = {}
        for layer_id, paths in raw.items():
            if str(layer_id) not in ids or not isinstance(paths, list):
                continue
            clean = sorted({p for p in paths if isinstance(p, str) and PATH_RE.match(p) and p.split(".")[0] not in _NOT_PINNED})
            if clean:
                overrides[str(layer_id)] = clean[:MAX_PATHS]
        if overrides:
            out["overrides"] = dict(sorted(overrides.items()))
    raw_locks = src.get("locks")
    if isinstance(raw_locks, dict):
        locks: dict[str, list[str]] = {}
        layer_ids = sorted({str(i) for i in raw_locks.get("layers") or [] if str(i) in ids})[:MAX_LOCKED]
        tracks = sorted({str(t) for t in raw_locks.get("tracks") or [] if isinstance(t, str) and TRACK_RE.match(t)})
        if layer_ids:
            locks["layers"] = layer_ids
        if tracks:
            locks["tracks"] = tracks
        if locks:
            out["locks"] = locks
    return out


def marks_of(render: dict) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    overrides = render.get("overrides") if isinstance(render.get("overrides"), dict) else {}
    locks = render.get("locks") if isinstance(render.get("locks"), dict) else {}
    return overrides, locks


def _set_marks(render: dict, overrides: dict, locks: dict) -> dict:
    out = dict(render)
    out.pop("overrides", None)
    out.pop("locks", None)
    marks = normalize_marks({"overrides": overrides, "locks": locks}, out.get("layers") or [])
    out.update(marks)
    return out


# --------------------------------------------------------------------------- пути


_MISSING = object()


def _get(layer: dict, path: str) -> Any:
    head, _, tail = path.partition(".")
    if not tail:
        return layer.get(head, _MISSING)
    inner = layer.get(head)
    return inner.get(tail, _MISSING) if isinstance(inner, dict) else _MISSING


def _put(layer: dict, path: str, value: Any) -> None:
    head, _, tail = path.partition(".")
    if not tail:
        if value is _MISSING:
            layer.pop(head, None)
        else:
            layer[head] = copy.deepcopy(value)
        return
    inner = dict(layer.get(head) or {}) if isinstance(layer.get(head), dict) else {}
    if value is _MISSING:
        inner.pop(tail, None)
    else:
        inner[tail] = copy.deepcopy(value)
    layer[head] = inner


def changed_paths(old: dict, new: dict) -> list[str]:
    """Что поменялось в слое, путями закреплений: поле, ``props.<имя>``, ``keys.<имя>``."""
    out: list[str] = []
    for key in sorted(set(old) | set(new)):
        if key in _NOT_PINNED:
            continue
        a, b = old.get(key, _MISSING), new.get(key, _MISSING)
        if key in _NESTED and (isinstance(a, dict) or isinstance(b, dict)):
            a = a if isinstance(a, dict) else {}
            b = b if isinstance(b, dict) else {}
            out.extend(f"{key}.{k}" for k in sorted(set(a) | set(b)) if a.get(k, _MISSING) != b.get(k, _MISSING))
        elif a != b:
            out.append(key)
    return [p for p in out if PATH_RE.match(p)]


def _by_id(layers: Any) -> dict[str, dict]:
    return {str(l.get("id")): l for l in layers or [] if isinstance(l, dict)}


def _label(layer: dict) -> str:
    name = str(layer.get("name") or "").strip()
    text = str((layer.get("props") or {}).get("text") or "").strip()
    title = name or (f"«{text[:24]}»" if text else layer.get("type") or "слой")
    return f"{title} ({layer.get('id')})"


def locked_layer_ids(render: dict) -> set[str]:
    """Слои, которые агенту трогать нельзя: запертые сами и лежащие на запертой дорожке."""
    _overrides, locks = marks_of(render)
    tracks = set(locks.get("tracks") or [])
    out = {str(i) for i in locks.get("layers") or []}
    out |= {str(l.get("id")) for l in render.get("layers") or [] if isinstance(l, dict) and track_key(l) in tracks}
    return out


# --------------------------------------------------------------------------- запись человека


def record_human_edits(stored: dict, incoming: dict) -> dict:
    """Запись человека: всё, что он поменял в существующих слоях, — в ``overrides``."""
    overrides, locks = marks_of(incoming)
    overrides = {k: list(v) for k, v in overrides.items()}
    before = _by_id(stored.get("layers"))
    for layer in incoming.get("layers") or []:
        old = before.get(str(layer.get("id")))
        if old is None or old.get("type") != layer.get("type"):
            continue  # новый слой человека не закрепляем целиком — для этого есть замок
        paths = changed_paths(old, layer)
        if paths:
            layer_id = str(layer.get("id"))
            overrides[layer_id] = sorted(set(overrides.get(layer_id, [])) | set(paths))
    return _set_marks(incoming, overrides, locks)


# --------------------------------------------------------------------------- запись агента


def lock_problems(stored: dict, incoming: dict) -> list[str]:
    """Что агент нарушил бы этой записью (строгий режим). Пусто — можно."""
    overrides, locks = marks_of(stored)
    tracks = set(locks.get("tracks") or [])
    before, after = _by_id(stored.get("layers")), _by_id(incoming.get("layers"))
    problems: list[str] = []
    locked = locked_layer_ids(stored)
    for layer_id in sorted(locked):
        old = before.get(layer_id)
        if old is None:
            continue
        new = after.get(layer_id)
        why = (f"слой на дорожке «{track_title(track_key(old))}», запертой человеком" if track_key(old) in tracks
               else "слой заперт человеком")
        if new is None:
            problems.append(f"{_label(old)}: {why} — удалять нельзя")
            continue
        diff = changed_paths(old, new)
        if diff:
            problems.append(f"{_label(old)}: {why} — менять, двигать и удалять нельзя "
                            f"(поменялось бы: {', '.join(diff[:6])})")
    for layer_id, layer in after.items():
        key = track_key(layer)
        old = before.get(layer_id)
        if key in tracks and layer_id not in locked and (old is None or track_key(old) != key):
            problems.append(f"{_label(layer)}: дорожка «{track_title(key)}» заперта человеком — класть на неё слои нельзя")
    for layer_id, paths in overrides.items():
        if layer_id in before and layer_id not in after and layer_id not in locked:
            problems.append(f"{_label(before[layer_id])}: слой правил человек ({', '.join(path_title(p) for p in paths[:5])}) "
                            "— удалять нельзя; остальные свойства менять можно")
    for key, field in (("camera", "camera"), ("inserts", "inserts")):
        if key in tracks and (incoming.get(field) or []) != (stored.get(field) or []):
            problems.append(f"дорожка «{track_title(key)}» заперта человеком — {field} менять нельзя")
    return problems


def _restore_locked(stored: dict, incoming: dict) -> dict:
    """Мягкий режим: всё запертое и закреплённое — обратно, как было у человека."""
    overrides, locks = marks_of(stored)
    tracks = set(locks.get("tracks") or [])
    keep = locked_layer_ids(stored) | {i for i in overrides if i in _by_id(stored.get("layers"))}
    stored_layers = [l for l in stored.get("layers") or [] if isinstance(l, dict)]
    before = _by_id(stored_layers)
    out: list[dict] = []
    seen: set[str] = set()
    for layer in incoming.get("layers") or []:
        layer_id = str(layer.get("id"))
        old = before.get(layer_id)
        if layer_id in locked_layer_ids(stored) and old is not None:
            out.append(copy.deepcopy(old))
        elif track_key(layer) in tracks and (old is None or track_key(old) != track_key(layer)):
            _note(f"{_label(layer)}: дорожка «{track_title(track_key(layer))}» заперта человеком — слой не добавлен")
            continue
        else:
            out.append(layer)
        seen.add(layer_id)
    for index, old in enumerate(stored_layers):
        layer_id = str(old.get("id"))
        if layer_id in keep and layer_id not in seen:
            out.insert(min(index, len(out)), copy.deepcopy(old))
            _note(f"{_label(old)}: слой человека оставлен на месте")
    render = {**incoming, "layers": out}
    for field in ("camera", "inserts"):
        if field in tracks:
            render[field] = copy.deepcopy(stored.get(field) or [])
    return render


def _reapply_pins(stored: dict, incoming: dict) -> tuple[dict, bool]:
    overrides, _locks = marks_of(stored)
    touched = False
    retimed = any((incoming.get(k) or None) != (stored.get(k) or None) for k in ("cuts", "transition"))
    before = _by_id(stored.get("layers"))
    layers = []
    for layer in incoming.get("layers") or []:
        layer = dict(layer)
        old = before.get(str(layer.get("id")))
        if old is not None:
            layer["locked"] = old.get("locked", False)  # «🔒 на кадре» — выбор человека
        paths = overrides.get(str(layer.get("id"))) or []
        kept: list[str] = []
        if old is not None and paths:
            same_type = old.get("type") == layer.get("type")
            for path in paths:
                if path.startswith("props.") and not same_type:
                    continue
                if retimed and (path in _TIMING or path.startswith("keys.")):
                    continue
                value = _get(old, path)
                if _get(layer, path) != value:
                    _put(layer, path, value)
                    kept.append(path)
        if kept:
            touched = True
            _note(f"{_label(layer)}: оставлено как у человека — {', '.join(path_title(p) for p in kept)}")
        layers.append(layer)
    return {**incoming, "layers": layers}, touched


def merge_agent_write(stored: dict, incoming: dict, *, soft: bool = False) -> dict:
    """Запись агента поверх сохранённого: замки (отказ или восстановление), затем закрепления человека."""
    from app.motion import normalize_layers

    overrides, locks = marks_of(stored)
    if not overrides and not locks and not any(l.get("locked") for l in stored.get("layers") or []):
        return _set_marks(incoming, {}, {})  # ни правок, ни замков — агенту ничего не мешает
    if soft:
        incoming = _restore_locked(stored, incoming)
    else:
        problems = lock_problems(stored, incoming)
        if problems:
            raise AgentLockError(problems)
    merged, touched = _reapply_pins(stored, incoming)
    if touched:  # вернули start при новом end агента и т.п. — слой снова в допустимой форме
        merged["layers"] = normalize_layers(merged["layers"])
    return _set_marks(merged, overrides, locks)


def guard_render_write(stored: dict, incoming: dict) -> dict:
    """Охрана записи настроек клипа (обе — нормализованные). Бросает ``AgentLockError``."""
    actor = current_actor()
    if actor == HUMAN:
        return record_human_edits(stored, incoming)
    if actor == AGENT:
        return merge_agent_write(stored, incoming, soft=_SOFT.get())
    return incoming


def agent_spec_problems(stored: dict, incoming: dict) -> list[str]:
    """Для ``validate_spec``: отказ запертого до первой записи (строгий режим агента)."""
    if current_actor() != AGENT or _SOFT.get():
        return []
    return lock_problems(stored, incoming)


# --------------------------------------------------------------------------- что видит агент


def agent_view(render: dict) -> dict | None:
    """Блок ``human`` для get_clip: что закрепил и запер человек. Нет ничего — None."""
    overrides, locks = marks_of(render)
    locked = locked_layer_ids(render)
    if not overrides and not locks:
        return None
    by_id = _by_id(render.get("layers"))
    view: dict = {
        "rule": ("Это решения владельца. agent_locked — слой/дорожку не меняй, не двигай и не удаляй (будет отказ). "
                 "human_pinned — эти свойства он поставил руками: их сервис вернёт как были, меняй остальное. "
                 "Нужно иначе — спроси владельца."),
    }
    if overrides:
        view["pinned"] = {
            layer_id: {"layer": _label(by_id[layer_id]) if layer_id in by_id else layer_id,
                       "paths": paths, "what": ", ".join(path_title(p) for p in paths)}
            for layer_id, paths in overrides.items()
        }
    if locked:
        view["locked_layers"] = sorted(locked)
    if locks.get("tracks"):
        view["locked_tracks"] = [{"track": t, "title": track_title(t)} for t in locks["tracks"]]
    return view


def annotate_layers(render: dict, layers: list[dict]) -> list[dict]:
    """Слои для агента с пометками ``human_pinned`` / ``agent_locked``."""
    overrides, _locks = marks_of(render)
    locked = locked_layer_ids(render)
    if not overrides and not locked:
        return layers
    out = []
    for layer in layers:
        layer_id = str(layer.get("id"))
        if layer_id in overrides or layer_id in locked:
            layer = dict(layer)
            if layer_id in overrides:
                layer["human_pinned"] = overrides[layer_id]
            if layer_id in locked:
                layer["agent_locked"] = True
        out.append(layer)
    return out


# --------------------------------------------------------------------------- ручки человека


def set_lock(render: dict, *, locked: bool, layer_id: str | None = None, track: str | None = None) -> dict:
    overrides, locks = marks_of(render)
    locks = {k: list(v) for k, v in locks.items()}
    if layer_id:
        if layer_id not in _by_id(render.get("layers")):
            raise KeyError(f"слоя {layer_id} нет")
        key, value = "layers", str(layer_id)
    elif track:
        if not TRACK_RE.match(str(track)):
            raise ValueError(f"дорожка {track!r}: g0…g7, audio, camera, inserts")
        key, value = "tracks", str(track)
    else:
        raise ValueError("нужен layer_id или track")
    items = set(locks.get(key) or [])
    items = items | {value} if locked else items - {value}
    locks[key] = sorted(items)
    return _set_marks(render, overrides, locks)


def clear_pins(render: dict, layer_id: str, paths: list[str] | None = None) -> dict:
    overrides, locks = marks_of(render)
    overrides = {k: list(v) for k, v in overrides.items()}
    if paths is None:
        overrides.pop(str(layer_id), None)
    else:
        left = [p for p in overrides.get(str(layer_id), []) if p not in set(paths)]
        overrides[str(layer_id)] = left
    return _set_marks(render, overrides, locks)
