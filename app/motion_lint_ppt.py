"""Анти-презентация (проверка ``anti_ppt`` у ``lint_clip``, идеи bang-motion, код свой; пороги — ``app/motion_lint.py``).

* три сцены подряд, где всё только проявляется и гаснет (ни сдвига, ни масштаба, ни камеры) — слайд-шоу (холст);
* больше двух уровней кегля на экране сразу (кегли ближе ×1.2 — один уровень; субтитры не в счёт);
* единственное движение ролика — Ken Burns: медленный наезд/панорама по картинке или камерой (холст);
* на ≥ 4 сцены один вид перехода (встык, все проявления — один вид; холст);
* «невидимый» наезд: камера или фон во весь кадр меняют масштаб меньше ×1.08 быстрее чем за 1.5 с (медленный
  дрейф-«живость» 0.5–5 % за ≥ 1.5 с не судим — его просят правила движения);
* шаблонный скелет «крючок → фича → фича → обещание → логотип → CTA» — по ролям сцен из текста и слоёв.
"""

from __future__ import annotations

import math
import re
from typing import Any

from app import motion_lint as M
from app.quality_lint_base import _finding, _num

CTA_RE = re.compile(r"подпиш|подпис[ыа]|скача|установ|попробу|закаж|куп(и|ите)\b|регистр|ссылк|переход|\bжми|нажми|"
                    r"заход|\btry\b|download|subscribe|sign ?up|get it|order now|link in bio|install", re.I)
PROMISE_RE = re.compile(r"будущ|станет|станешь|получ(ишь|ите|и)\b|забудь|больше не\b|навсегда|теперь (ты|вы)\b|"
                        r"сможешь|сможете|изменит|без (лишн|забот|хлопот)|в (\d+|два|три|пять|десять) раз|мечт|"
                        r"future|never again|you('ll| will)", re.I)
FEATURE_RE = re.compile(r"[✓✔•▸]|функци|умеет|автомат|быстр|удобн|встроен|поддерж|экономи|feature|\d", re.I)
FEATURE_UI = ("checklist", "chip", "stat", "bars", "counter", "toast")
SKELETON_RE = re.compile(r"^H(?=(?:[FO]*F){2})[FO]*P?(?:LC|CL|X)$")
ROLE_NAMES = {"H": "крючок", "F": "фича", "P": "обещание", "L": "логотип", "C": "CTA", "X": "логотип+CTA",
              "O": "другое"}


def _texts(layer: dict) -> list[str]:
    props = M._props(layer)
    out = [str(props.get(k) or "") for k in ("text", "title", "subtitle", "label")]
    for item in props.get("items") or []:
        if isinstance(item, dict):
            out.append(str(item.get("text") or item.get("label") or ""))
    return [t for t in out if t.strip()]


def _alnum(text: str) -> int:
    return sum(ch.isalnum() for ch in text)


# ---------------------------------------------------------------- 1. только проявления


def _scene_moves(scene: dict, camera: list[dict]) -> list[dict]:
    a, b = scene["start"], scene["end"]
    moves = [m for l in scene["layers"] for m in M.layer_motion(l)["moves"] if M._in_window(m, a, b)]
    return moves + [m for m in camera if M._in_window(m, a, b)]


def fade_only(scene: dict, camera: list[dict]) -> bool:
    """В сцене всё только проявляется/гаснет: ни движения слоёв и камеры, ни перехода-движения в неё."""
    family = M.transition_family(scene["into"].get("kind", "cut"))
    if family not in ("cut", "fade") or _scene_moves(scene, camera):
        return False
    a, b = scene["start"], scene["end"]
    entering = [l for l in scene["layers"] if a - 0.15 <= _num(l.get("start")) < b - 0.1]
    info = [M.layer_motion(l) for l in entering]
    return any(i["fades"] for i in info) and not any(i["other"] for i in info)


def fade_run_findings(scenes: list[dict], camera: list[dict]) -> list[dict]:
    flags = [fade_only(s, camera) for s in scenes]
    out, run = [], []
    for scene, flag in zip(scenes + [None], flags + [False]):
        if flag:
            run.append(scene)
            continue
        if len(run) >= M.PPT_FADE_RUN:
            out.append(_finding(
                "anti_ppt", "warn", f"{len(run)} сцены подряд только проявляются и гаснут (fade) — слайд-шоу, "
                                    "а не моушн",
                f"в {M.scene_where(run)} замени вход fade движением: slideUp/rise 12 к (0.4 с) со сдвигом ≥ 0.05 "
                "кадра или «оседание» scale 0.94→1; хотя бы в одной — наезд камеры ≥ ×1.08 или переход-перетекание "
                "(flow_transition push_slide 0.55 с) вместо смены слайда",
                t=run[0]["start"], until=run[-1]["end"], priority="P1", where=M.scene_where(run), kind="fade_run",
                scenes=len(run)))
        run = []
    return out


# ---------------------------------------------------------------- 2. уровни кегля


def text_px(layer: dict, t: float) -> float | None:
    """Кегль текста/счётчика в момент ``t`` (опорные px × scale); None — не текст или украшение без букв."""
    from app.promo_lint import layer_state

    if layer.get("type") not in ("text", "counter"):
        return None
    if layer.get("type") == "text" and _alnum(str(M._props(layer).get("text") or "")) < 2:
        return None
    return _num(M._props(layer).get("size"), 96.0) * layer_state(layer, t)["scale"]


def tiers_of(sizes: list[float]) -> list[list[float]]:
    """Кегли → уровни: соседние ближе ×``PPT_TIER_RATIO`` — один уровень."""
    out: list[list[float]] = []
    for s in sorted(sizes, reverse=True):
        if out and out[-1][0] / max(s, 1e-6) <= M.PPT_TIER_RATIO:
            out[-1].append(s)
        else:
            out.append([s])
    return out


def tier_findings(layers: list[dict], duration: float) -> list[dict]:
    from app.quality_lint_delivery import shown_at

    texts = [l for l in layers if l.get("type") in ("text", "counter") and not l.get("hidden")]
    out: list[dict] = []
    run: dict | None = None
    steps = int(duration / M.PPT_TIER_STEP) + 1 if duration > 0 else 0
    for k in range(steps + 1):
        t = min(duration, k * M.PPT_TIER_STEP + 0.01)
        sized = [(l, px) for l in texts if shown_at(l, t) and (px := text_px(l, t))]
        tiers = tiers_of([px for _l, px in sized]) if k < steps else []
        if len(tiers) > M.PPT_MAX_TEXT_TIERS:
            if run is None:
                run = {"start": t, "end": t, "tiers": tiers, "sized": sized}
            run["end"] = t
            if len(tiers) > len(run["tiers"]):
                run.update(tiers=tiers, sized=sized)
            continue
        if run is not None and run["end"] - run["start"] + M.PPT_TIER_STEP >= M.PPT_TIER_MIN_SEC:
            tiers = run["tiers"]
            top, bottom = round(tiers[0][0]), round(tiers[-1][0])
            middle = [(l, px) for l, px in run["sized"] if any(px in tier for tier in tiers[1:-1])]
            names = ", ".join(f"{l.get('id')} ({px:.0f} px)" for l, px in middle[:3])
            out.append(_finding(
                "anti_ppt", "info", f"{len(tiers)} уровня кегля на экране сразу: "
                                    + " / ".join(f"{t[0]:.0f}" for t in tiers) + " px — вёрстка слайда",
                f"оставь {M.PPT_MAX_TEXT_TIERS} уровня: крупный ~{top} px и мелкий ~{bottom} px; {names} → {top} или "
                f"{bottom} px (props.size) или убери в другой момент",
                t=run["start"], until=run["end"] + M.PPT_TIER_STEP, priority="P2", where="титры", kind="tiers",
                layer=str(middle[0][0].get("id")) if middle else None, tiers=[round(t[0]) for t in tiers]))
        run = None
        if len(out) >= 4:
            break
    return out


# ---------------------------------------------------------------- 3. Ken Burns — единственное движение


def _is_picture(layer: dict | None) -> bool:
    from app.quality_lint_delivery import is_full_frame

    return layer is not None and (layer.get("type") in M.PICTURE_TYPES or is_full_frame(layer))


def ken_burns_findings(layers: list[dict], camera: list[dict]) -> list[dict]:
    moves = [m for l in layers if M.is_object(l) for m in M.layer_motion(l)["moves"]] + camera
    kb = [m for m in moves if m["slow"] and (m["source"] == "camera" or _is_picture(m["layer"]))]
    other = [m for m in moves if not m["slow"]]
    if not kb or other:
        return []
    first = min(kb, key=lambda m: m["t0"])
    return [_finding(
        "anti_ppt", "warn", f"единственное движение ролика — медленный наезд/панорама по картинке (Ken Burns, "
                            f"{len(kb)} шт.: {first['what']}) — читается как слайд-шоу",
        "добавь ≥ 2 настоящих движения: въезд главного объекта slideUp 12 к (0.4 с), наезд камеры ×1.25 за 6 к "
        "(0.2 с) на ударном слове, перетекание между сценами (flow_transition zoom_through 0.8 с)",
        t=first["t0"], until=max(m["t1"] for m in kb), priority="P1", where="весь ролик", kind="ken_burns")]


# ---------------------------------------------------------------- 4. один вид перехода


def transition_variety_findings(scenes: list[dict]) -> list[dict]:
    if len(scenes) < M.PPT_MIN_SCENES:
        return []
    joins = [s["into"].get("kind", "cut") for s in scenes[1:]]
    families = {M.transition_family(k) for k in joins}
    if len(families) >= M.PPT_MIN_TRANSITION_TYPES:
        return []
    n = len(joins)
    label = M.transition_label(joins[0])
    want = max(1, math.ceil(n / 3))
    return [_finding(
        "anti_ppt", "info", f"{len(scenes)} сцен, и все {n} стык(а) — один вид: {label}",
        f"смени вид хотя бы на {want} из {n} стыков: перетекание flow_transition push_slide 0.55 с или "
        "zoom_through 0.8 с, хлыст set_transition whippan 0.2 с; ударный стык оставь встык",
        t=scenes[1]["start"], priority="P2", where=f"стыки сцен 1–{len(scenes)}", kind="transitions",
        transition=M.transition_family(joins[0]))]


# ---------------------------------------------------------------- 5. невидимый наезд



def invisible_zoom_findings(layers: list[dict], camera: list[dict]) -> list[dict]:
    items = [m for m in camera if m.get("ratio")]
    items += [m for l in layers if M.is_object(l) and M.camera_like(l) for m in M.layer_motion(l)["moves"]
              if m["prop"] == "scale" and m.get("ratio")]
    out = []
    for m in sorted(items, key=lambda m: m["t0"]):
        ratio, dur = m["ratio"], m["t1"] - m["t0"]
        if not (M.ZOOM_NOISE < ratio < M.ZOOM_MIN) or dur > M.ZOOM_PUNCH_MAX_SEC:
            continue
        who = "камеры" if m["source"] == "camera" else f"фона {m['layer'].get('id')}"
        out.append(_finding(
            "anti_ppt", "info", f"«невидимый» наезд {who}: ×{ratio:.3f} за {dur:.2f} с — глаз не заметит "
                                f"(порог ×{M.ZOOM_MIN:g})",
            f"наезд ≥ ×{M.ZOOM_MIN:g}: ×1.25 за 6 к (0.2 с) на ударе или ×1.4 за 12–18 к (0.4–0.6 с); тихий дрейф "
            f"до ×1.05 — медленно, ≥ {M.ZOOM_PUNCH_MAX_SEC:g} с", t=m["t0"], until=m["t1"], priority="P2",
            where="камера" if m["source"] == "camera" else "фон", kind="invisible_zoom", ratio=round(ratio, 3),
            layer=str(m["layer"].get("id")) if m.get("layer") else None))
        if len(out) >= 4:
            break
    return out


# ---------------------------------------------------------------- 6. шаблонный скелет


def scene_role(scene: dict, first: bool) -> str:
    from app.quality_lint_delivery import OUTRO_RE, is_logo

    texts = [t for l in scene["layers"] for t in _texts(l)]
    names = " ".join(str(l.get(k) or "") for l in scene["layers"] for k in ("id", "name"))
    hay = " ".join(texts)
    words = len(hay.split())
    logo = any(is_logo(l) for l in scene["layers"])
    cta = bool(CTA_RE.search(hay)) or bool(OUTRO_RE.search(names)) and not logo
    if first:
        return "H" if texts else "O"
    if cta and logo:
        return "X"
    if cta:
        return "C"
    if logo and words <= 4:
        return "L"
    if PROMISE_RE.search(hay):
        return "P"
    ui = any(l.get("type") == "ui" and M._props(l).get("component") in FEATURE_UI for l in scene["layers"])
    if ui or any(l.get("type") in ("chart", "counter") for l in scene["layers"]) or (texts and FEATURE_RE.search(hay)) \
            or (texts and words <= 6):
        return "F"
    return "O"


def skeleton_findings(scenes: list[dict]) -> list[dict]:
    if len(scenes) < 5:
        return []
    roles = "".join(scene_role(s, i == 0) for i, s in enumerate(scenes))
    if not SKELETON_RE.match(roles):
        return []
    chain = " → ".join(ROLE_NAMES[r] for r in roles)
    feats = [s for s, r in zip(scenes, roles) if r == "F"]
    return [_finding(
        "anti_ppt", "info", f"шаблонный скелет рекламы: {chain} — зритель узнаёт шаблон и листает",
        f"сломай шаблон: вместо {len(feats)} сцен-перечней покажи продукт в деле одной сценой "
        f"({feats[0]['start']:.1f}–{feats[-1]['end']:.1f} с, ≤ {max(2.0, (feats[-1]['end'] - feats[0]['start']) * 0.6):.1f} с), "
        "логотип — внутри последнего кадра действия, не отдельной сценой; CTA ≤ 1.4 с",
        t=scenes[0]["start"], until=scenes[-1]["end"], priority="P2", where="сценарий", kind="skeleton", roles=roles)]


# ---------------------------------------------------------------- всё вместе


def anti_ppt_findings(scenes: list[dict], layers: list[dict], camera: Any, canvas: bool, duration: float) -> list[dict]:
    cam = M.camera_moves(camera)
    out: list[dict] = []
    if canvas:
        out += fade_run_findings(scenes, cam)
        out += ken_burns_findings(layers, cam)
        out += transition_variety_findings(scenes)
    out += tier_findings(layers, duration)
    out += invisible_zoom_findings(layers, cam)
    out += skeleton_findings(scenes)
    return out[:M.MAX_PER_CHECK]


__all__ = ["anti_ppt_findings", "fade_only", "tiers_of", "scene_role"]
