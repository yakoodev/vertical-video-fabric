"""12 «замеренных» кривых движения — Python-зеркало ``frontend/src/motion/measuredEasings.ts``.

Источник: motionmaxxing (Tejas Makwana, Apache-2.0, https://github.com/Tejashmakwana/motionmaxxing) — кривые
подогнаны к медианам ~3 600 движений из 53 покадрово разобранных профессиональных роликов (references/motion.md
§2, формулы — runtime/motion.js). Формулы и числа перенесены с указанием авторства (docs/NOTICE-motion.md);
русские подписи и роли — наши.

Зачем Python-копия: проверки (promo_lint, тесты) и справка агентам считают ту же кривую, что превью и рендер.
Все кривые: f(0) = 0, f(1) = 1; crashIn/popOver/bounceHard по пути выходят за 1 (перелёт), остальные монотонны.
"""

from __future__ import annotations

import math
from typing import Callable

Curve = Callable[[float], float]


def _power_out(p: float) -> Curve:
    return lambda t: 1 - (1 - t) ** p


def _power_in(p: float) -> Curve:
    return lambda t: t ** p


def _expo_out(k: float) -> Curve:
    d = 1 - math.exp(-k)
    return lambda t: (1 - math.exp(-k * t)) / d


def _snap_ramp(w: float, tau: float) -> Curve:
    n = w * (1 - math.exp(-1 / tau)) + (1 - w)
    return lambda t: (w * (1 - math.exp(-t / tau)) + (1 - w) * t) / n


def _snap_over(a: float, ta: float, td: float) -> Curve:
    def f(t: float) -> float:
        return (1 + a * math.exp(-t / td)) * (1 - math.exp(-t / ta))

    n = f(1.0)
    return lambda t: f(t) / n


def _spring(c: float, om: float) -> Curve:
    def f(t: float) -> float:
        return 1 - math.exp(-c * t) * (math.cos(om * t) + (c / om) * math.sin(om * t))

    n = f(1.0)
    return lambda t: f(t) / n


def _smooth_p(p: float) -> Curve:
    def f(t: float) -> float:
        a, b = t ** p, (1 - t) ** p
        return a / (a + b)

    return f


def _guard(f: Curve) -> Curve:
    return lambda t: 0.0 if t <= 0 else 1.0 if t >= 1 else f(t)


# Порядок — от «удара» к «уходу» (как в таблице motionmaxxing).
MEASURED: dict[str, Curve] = {
    "crashIn": _guard(_snap_over(2.0, 0.19, 0.218)),   # влетает и чуть проскакивает метку (пик 1.18 при t≈0.27)
    "popOver": _guard(_spring(2.67, 4.36)),            # поздний мягкий перелёт 1.08 при t≈0.72
    "bounceHard": _guard(_spring(1.34, 5.07)),         # большой перелёт 1.48 — редко, раз на ролик
    "snapSettle": _guard(_snap_ramp(0.942, 0.118)),    # 54% пути за первые 10% времени + мягкий хвост (герой, CTA)
    "softLand": _guard(_expo_out(3.41)),               # твёрдое торможение — рабочая лошадка текста и плашек
    "whip": _guard(_power_out(2.52)),                  # резкий тормозящий большой перелёт
    "glide": _guard(_power_out(1.7)),                  # мягкий ease-out средних движений
    "cruise": _guard(lambda t: t),                     # линейно: проявления, дрейф, счётчики
    "softInOut": _guard(_smooth_p(1.42)),              # симметричная S для opacity / blur
    "gentleIn": _guard(_power_in(2.07)),               # мягкий разгон
    "accelExit": _guard(_power_in(2.6)),               # кривая ухода
    "crashOut": _guard(_power_in(3.97)),               # жёсткий разгон в склейку
}
NAMES = tuple(MEASURED)

# Медиана длительности (кадры при 30 к/с) из замеров — длина движения по умолчанию для этой кривой.
FRAMES_AT_30: dict[str, int] = {
    "crashIn": 10, "popOver": 15, "bounceHard": 22, "snapSettle": 11, "softLand": 12, "whip": 7, "glide": 10,
    "cruise": 9, "softInOut": 9, "gentleIn": 9, "accelExit": 13, "crashOut": 17,
}

# Подписи для редактора и справки агенту (наши, по-русски).
LABELS: dict[str, str] = {
    "crashIn": "Влёт с ударом", "popOver": "Поздний перелёт", "bounceHard": "Большой отскок",
    "snapSettle": "Щелчок и оседание", "softLand": "Мягкая посадка", "whip": "Хлыст", "glide": "Скольжение",
    "cruise": "Ровно", "softInOut": "Мягкая S", "gentleIn": "Мягкий разгон", "accelExit": "Уход с разгоном",
    "crashOut": "Срыв в склейку",
}
USES: dict[str, str] = {
    "crashIn": "удар: слово/плашка падает на место, проскакивает и возвращается",
    "popOver": "лёгкий поздний перелёт входа (не чаще 1 на сцену)",
    "bounceHard": "одна видимая пружина на ролик",
    "snapSettle": "вход героя, логотип с 3.5×, CTA",
    "softLand": "посадка текста, плашек, карточек",
    "whip": "быстрый большой въезд, хлыст-переход",
    "glide": "средние перемещения, наезд камеры, проявление из размытия",
    "cruise": "проявление/затухание, дрейф, счётчик",
    "softInOut": "opacity, blur, цвет фона",
    "gentleIn": "начало затухания, уход в размытие",
    "accelExit": "уход за край, уменьшение перед склейкой",
    "crashOut": "отъезд камеры или уход в жёсткую склейку на полной скорости",
}

# Умолчания по замерам (motion.md §1): медиана движения 10 к, вход ease-out, уход ease-in.
MEDIAN_MOVE_FRAMES = 10
DEFAULT_ENTER_EASE = "softLand"
DEFAULT_EXIT_EASE = "accelExit"
DEFAULT_MOVE_EASE = "glide"
DEFAULT_FADE_EASE = "cruise"


def ease(name: str, t: float) -> float:
    """Значение замеренной кривой (t зажимается в [0, 1]). Неизвестное имя — KeyError."""
    return MEASURED[name](min(1.0, max(0.0, float(t))))


def frames_sec(name: str, fps: float = 30.0) -> float:
    """Медианная длина движения этой кривой в секундах при ``fps``."""
    return FRAMES_AT_30[name] / 30.0 if fps <= 0 else round(FRAMES_AT_30[name] * (fps / 30.0)) / fps


def default_move_sec(fps: float = 30.0) -> float:
    """Длина движения по умолчанию: медиана замеров 10 кадров (при 30 к/с — 0.33 с), в кадрах клипа."""
    fps = float(fps) if fps and fps > 0 else 30.0
    return round(max(1, round(MEDIAN_MOVE_FRAMES * fps / 30.0)) / fps, 3)


def peak(name: str, samples: int = 400) -> tuple[float, float]:
    """(t, значение) максимума кривой — для перелётов (crashIn 1.18 @0.27, popOver 1.08 @0.72, bounceHard 1.48)."""
    best = max(((k / samples, ease(name, k / samples)) for k in range(samples + 1)), key=lambda p: p[1])
    return round(best[0], 3), round(best[1], 4)


def reference_line() -> str:
    """Одна строка справки: имя — медиана кадров — для чего."""
    return "; ".join(f"{n} {FRAMES_AT_30[n]}к — {USES[n]}" for n in NAMES)
