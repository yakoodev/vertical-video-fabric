"""Дубли реплик: N синтезов одной фразы и выбор лучшего (``add_voiceover takes: N``), замена дубля владельцем.

Из разбора agent-video-toolkit (docs/research/repos-2026-12-01.md, §6, ``tools/pick_takes.py``): по 3 дубля на
ключевую реплику, лучший — по темпу; у нас к этому WER Whisper-а (app/voice_asr.py) и проверка звука. Порядок
выбора (``rank``):

1. без брака звука (``artefacts``): клиппинг, тишина в начале дольше ``LEAD_SILENCE_SEC``, дыра внутри дольше
   ``HOLE_SEC`` (сверх пауз разметки), почти нет голоса;
2. меньше ошибок по словам (WER против текста; разница меньше ``WER_STEP`` — равны);
3. темп ближе к цели (app/voice_pace.py, 140–160 сл/мин).

Все дубли — файлы библиотеки; список с оценками лежит в слое (``props.takes``, выбранный — ``props.take``), и
``voice_takes`` меняет дубль слоя по слову владельца. Цена: N дублей — N× запросов, у платного провайдера N× денег
(оценка до синтеза показывает сумму с дублями, бюджет и confirm — как обычно).
"""

from __future__ import annotations

from typing import Any

MAX_TAKES = 5
CLIP_LEVEL = 0.995  # |x| не меньше — отсчёт упёрся в потолок
CLIP_SHARE = 0.001  # доля таких отсчётов больше — клиппинг
SILENT_DB = -45.0
WIN_SEC = 0.02
LEAD_SILENCE_SEC = 0.8
HOLE_SEC = 1.2
MIN_VOICE_SHARE = 0.25
WER_STEP = 0.08


def artefacts(path: Any, allowed_pause: float = 0.0) -> list[str]:
    """Брак звука файла по-русски: [] — чисто. ``allowed_pause`` — самая длинная пауза разметки внутри файла."""
    import numpy as np

    from app.voice_sample import RATE, decode

    x = decode(path)
    if not len(x):
        return ["файл пустой"]
    out = []
    peak = np.abs(x)
    clipped = float(np.mean(peak >= CLIP_LEVEL))
    if clipped > CLIP_SHARE:
        out.append(f"клиппинг: {clipped:.1%} отсчётов в потолке")
    n = int(WIN_SEC * RATE)
    usable = len(x) // n * n
    if usable < n:
        return out
    rms = np.sqrt(np.mean(x[:usable].reshape(-1, n).astype(np.float64) ** 2, axis=1)) + 1e-12
    loud = 20 * np.log10(rms) > SILENT_DB
    if loud.mean() < MIN_VOICE_SHARE:
        out.append(f"голоса почти нет: звучит {loud.mean():.0%} файла")
        return out
    first = int(np.argmax(loud)) * WIN_SEC
    if first > LEAD_SILENCE_SEC:
        out.append(f"тишина в начале {first:.1f} с")
    idx = np.flatnonzero(loud)
    gaps = np.diff(idx) * WIN_SEC
    hole = float(gaps.max()) if len(gaps) else 0.0
    if hole > HOLE_SEC + allowed_pause:
        out.append(f"дыра внутри {hole:.1f} с")
    return out


def score(item: dict, target: tuple[float, float]) -> dict:
    """Оценка дубля для ответа и слоя: wpm, pace_off, wer, artefacts."""
    from app import voice_asr as A
    from app import voice_pace as P

    core = item.get("core") or []
    wpm, _sec, _n = P.line_wpm(item["say"], core) if core else (None, 0.0, 0)
    wer = A.word_errors(item["say"], core)[0] if core else None
    return {"asset_id": int(item["asset"]["id"]), "wpm": wpm, "pace_off": P.distance(wpm, target),
            "wer": wer, "heard_share": item.get("heard_share"), "artefacts": list(item.get("artefacts") or []),
            "lead": len(item.get("lead") or [])}


def rank(scored: dict) -> tuple:
    """Ключ сортировки: брак звука → лишнее в начале → ошибки по словам (шагом WER_STEP) → темп."""
    wer = scored.get("wer")
    return (bool(scored.get("artefacts")), scored.get("lead", 0) >= 2,
            round((wer if wer is not None else 0.0) / WER_STEP), scored.get("pace_off") or 0.0)


def pick(scores: list[dict]) -> int:
    """Номер лучшего дубля (0…N−1)."""
    return min(range(len(scores)), key=lambda i: (rank(scores[i]), i))


def why(scores: list[dict], best: int) -> str:
    """Почему выбран дубль — одной строкой для ответа."""
    s = scores[best]
    bits = [f"дубль {best + 1} из {len(scores)}"]
    if s.get("wer") is not None:
        bits.append(f"ошибок {s['wer']:.0%}")
    if s.get("wpm") is not None:
        bits.append(f"{s['wpm']:.0f} сл/мин")
    if s.get("artefacts"):
        bits.append("брак: " + "; ".join(s["artefacts"]))
    return ", ".join(bits)


# --------------------------------------------------------------------------- замена дубля


def list_or_swap(ctx: Any, layer_id: str, use: int | None = None) -> dict:
    """Дубли слоя-голоса (``use`` нет) или замена дубля (``use`` — номер с 1). Субтитры и проверка — после."""
    from app import agent_tools as T
    from app import voice_layers as VL
    from app.tool_core import ToolError

    layers = {str(l.get("id")): l for l in T._layers_of(T._current_render(ctx))}
    layer = layers.get(str(layer_id))
    if layer is None:
        raise ToolError(f"слоя {layer_id} нет; голоса озвучки — vo_N (add_voiceover)")
    props = layer.get("props") or {}
    takes = props.get("takes") or []
    if not takes:
        raise ToolError(f"у слоя {layer_id} один дубль: дубли делает add_voiceover(lines, takes: 3, replace: true)")
    current = int(props.get("take") or 1)
    rows = [{"take": i + 1, **t, "chosen": i + 1 == current} for i, t in enumerate(takes)]
    for row in rows:
        asset = VL.asset_row(ctx.store, row["asset_id"])
        row["url"] = (asset or {}).get("url")
    if use is None:
        return {"ok": True, "layer": layer_id, "take": current, "takes": rows,
                "note": "послушать — url; заменить — voice_takes(layer, use: N)"}
    if not 1 <= int(use) <= len(takes):
        raise ToolError(f"use: 1…{len(takes)}")
    use = int(use)
    asset_id = takes[use - 1]["asset_id"]
    sec = VL.asset_seconds(ctx.store, asset_id) or 0.0
    start = float(layer.get("start") or 0.0)
    ctx.before_change()
    T.run_tool(ctx, "update_layer", {"id": layer_id, "patch": {
        "end": round(start + sec, 3), "props": {"asset_id": str(asset_id), "take": use}}})
    return {"ok": True, "layer": layer_id, "take": use, "was": current, "asset_id": int(asset_id),
            "end": round(start + sec, 3),
            "next": ("субтитры — snap_subtitles_to_speech (встанут на новый дубль), потом check_voiceover; "
                     "дубль длиннее — проверь, не наехал ли на следующую фразу"),
            "fix_calls": [{"tool": "snap_subtitles_to_speech", "args": {}}, {"tool": "check_voiceover", "args": {}}]}


__all__ = ["artefacts", "score", "rank", "pick", "why", "list_or_swap", "MAX_TAKES"]
