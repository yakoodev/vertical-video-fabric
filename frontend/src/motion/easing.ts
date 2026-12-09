/**
 * Кривые сглаживания из спеки. Все принимают p ∈ [0, 1] и возвращают 0 в начале
 * и 1 в конце (Back/Elastic по пути выходят за пределы — это и есть «пружинка»).
 * Кроме именованных есть CSS-кривая `bezier(x1,y1,x2,y2)` — как cubic-bezier().
 * 12 замеренных кривых (softLand, accelExit, snapSettle…) — из motionmaxxing (Apache-2.0),
 * см. ./measuredEasings.ts.
 */
import { MEASURED_EASINGS, MEASURED_LABELS, type MeasuredEasing } from "./measuredEasings";
import type { Easing, NamedEasing } from "./types";

export const DEFAULT_EASE: NamedEasing = "inOutCubic";

const BACK = 1.70158;
const BACK_IO = BACK * 1.525;

function outBounce(p: number): number {
  const n = 7.5625;
  const d = 2.75;
  if (p < 1 / d) return n * p * p;
  if (p < 2 / d) return n * (p -= 1.5 / d) * p + 0.75;
  if (p < 2.5 / d) return n * (p -= 2.25 / d) * p + 0.9375;
  return n * (p -= 2.625 / d) * p + 0.984375;
}

/* ---------- пружина (затухающий осциллятор) ---------- */

/** Порог успокоения: огибающая колебаний ≤ 0.2 % пути — отрезок ключей кончается, когда пружина встала. */
const SPRING_REST = 0.002;
/** Пружина по умолчанию (имя `spring`): отскок 0.35 — один заметный перелёт ~7 % и пара затухающих. */
export const SPRING_DEFAULT_BOUNCE = 0.35;

/**
 * Пружина с отскоком `bounce` 0..0.9 (0 — без перелёта, критическое затухание; 0.5 — перелёт ~16 %):
 * затухание ζ = 1 − bounce, физическое время растянуто так, чтобы к концу отрезка (p = 1) пружина успокоилась.
 * Значение в p = 1 ровно 1 (деление на x(T) — остаток < порога).
 */
export function springCurve(bounce: number): (p: number) => number {
  const b = Math.min(0.9, Math.max(0, Number.isFinite(bounce) ? bounce : SPRING_DEFAULT_BOUNCE));
  const z = 1 - b;
  let x: (tau: number) => number;
  let T: number;
  if (z >= 0.999) {
    // Критическое затухание: 1 − (1 + τ)e^−τ; (1 + T)e^−T = порог — Ньютоном от 8.
    x = (tau) => 1 - (1 + tau) * Math.exp(-tau);
    T = 8;
    for (let i = 0; i < 20; i++) T -= ((1 + T) * Math.exp(-T) - SPRING_REST) / (-T * Math.exp(-T));
  } else {
    const wd = Math.sqrt(1 - z * z);
    x = (tau) => 1 - Math.exp(-z * tau) * (Math.cos(wd * tau) + (z / wd) * Math.sin(wd * tau));
    T = Math.log(1 / (SPRING_REST * wd)) / z;
  }
  const end = x(T);
  return (p) => (p <= 0 ? 0 : p >= 1 ? 1 : x(T * p) / end);
}

/**
 * `spring(bounce)` или `spring(stiffness, damping)` (масса 1: ζ = damping / (2√stiffness), bounce = 1 − ζ).
 * Кривая укладывается в длину отрезка, поэтому важен только отскок; жёсткость и затухание — привычная запись.
 */
export function springBounce(args: number[]): number {
  if (args.length >= 2 && args[0] > 0) return 1 - Math.min(1, Math.max(0.1, args[1] / (2 * Math.sqrt(args[0]))));
  return args.length ? args[0] : SPRING_DEFAULT_BOUNCE;
}

export const EASINGS: Record<NamedEasing, (p: number) => number> = {
  linear: (p) => p,
  inQuad: (p) => p * p,
  outQuad: (p) => 1 - (1 - p) * (1 - p),
  inOutQuad: (p) => (p < 0.5 ? 2 * p * p : 1 - (-2 * p + 2) ** 2 / 2),
  inCubic: (p) => p * p * p,
  outCubic: (p) => 1 - (1 - p) ** 3,
  inOutCubic: (p) => (p < 0.5 ? 4 * p * p * p : 1 - (-2 * p + 2) ** 3 / 2),
  inBack: (p) => (BACK + 1) * p * p * p - BACK * p * p,
  outBack: (p) => 1 + (BACK + 1) * (p - 1) ** 3 + BACK * (p - 1) ** 2,
  inOutBack: (p) =>
    p < 0.5
      ? ((2 * p) ** 2 * ((BACK_IO + 1) * 2 * p - BACK_IO)) / 2
      : ((2 * p - 2) ** 2 * ((BACK_IO + 1) * (p * 2 - 2) + BACK_IO) + 2) / 2,
  outElastic: (p) =>
    p <= 0 ? 0 : p >= 1 ? 1 : 2 ** (-10 * p) * Math.sin((p * 10 - 0.75) * ((2 * Math.PI) / 3)) + 1,
  outBounce,
  // Ступенька: держим значение точки до самого следующего ключа.
  step: (p) => (p >= 1 ? 1 : 0),
  // Синус и 4-я степень (камера по планам, переходы push_through/shift — shots.ts, flow.ts).
  inSine: (p) => 1 - Math.cos((p * Math.PI) / 2),
  outSine: (p) => Math.sin((p * Math.PI) / 2),
  inOutSine: (p) => -(Math.cos(Math.PI * p) - 1) / 2,
  inQuart: (p) => p ** 4,
  outQuart: (p) => 1 - (1 - p) ** 4,
  inOutQuart: (p) => (p < 0.5 ? 8 * p ** 4 : 1 - (-2 * p + 2) ** 4 / 2),
  // Замеренные кривые (motionmaxxing, Apache-2.0): вход — softLand/snapSettle, уход — accelExit/crashOut.
  ...MEASURED_EASINGS,
  // Физическая пружина (затухающий осциллятор); свой отскок — "spring(0.5)" или "spring(170,12)".
  spring: springCurve(SPRING_DEFAULT_BOUNCE),
};

export const EASING_NAMES = Object.keys(EASINGS) as NamedEasing[];

/** Подписи кривых по-русски (редактор: камера, ключи). */
export const EASING_LABELS: Partial<Record<NamedEasing, string>> = {
  linear: "Линейно",
  inQuad: "Разгон (слабый)",
  outQuad: "Торможение (слабое)",
  inOutQuad: "Плавно (слабо)",
  inCubic: "Разгон",
  outCubic: "Торможение",
  inOutCubic: "Плавно",
  inBack: "Замах назад",
  outBack: "Перелёт",
  inOutBack: "Замах и перелёт",
  outElastic: "Пружина",
  outBounce: "Отскок",
  step: "Скачком",
  inSine: "Синус: разгон",
  outSine: "Синус: торможение",
  inOutSine: "Синус: плавно",
  inQuart: "Разгон (сильный)",
  outQuart: "Торможение (сильное)",
  inOutQuart: "Плавно (сильно)",
  ...(MEASURED_LABELS as Record<MeasuredEasing, string>),
  spring: "Пружинка",
};

/* ---------- cubic-bezier ---------- */

/**
 * Кривая CSS cubic-bezier(x1, y1, x2, y2): по времени p ищем параметр s, при
 * котором x(s) = p (Ньютон, при плохой производной — деление пополам), и
 * возвращаем y(s). x1, x2 зажаты в [0, 1], иначе x(s) не монотонна.
 */
export function cubicBezier(x1: number, y1: number, x2: number, y2: number): (p: number) => number {
  const ax = Math.min(1, Math.max(0, x1));
  const bx = Math.min(1, Math.max(0, x2));
  const cx = 3 * ax;
  const bxx = 3 * (bx - ax) - cx;
  const axx = 1 - cx - bxx;
  const cy = 3 * y1;
  const byy = 3 * (y2 - y1) - cy;
  const ayy = 1 - cy - byy;
  const sampleX = (s: number) => ((axx * s + bxx) * s + cx) * s;
  const sampleY = (s: number) => ((ayy * s + byy) * s + cy) * s;
  const slopeX = (s: number) => (3 * axx * s + 2 * bxx) * s + cx;
  return (p: number) => {
    if (p <= 0) return 0;
    if (p >= 1) return 1;
    let s = p;
    for (let i = 0; i < 8; i++) {
      const err = sampleX(s) - p;
      if (Math.abs(err) < 1e-6) return sampleY(s);
      const d = slopeX(s);
      if (Math.abs(d) < 1e-6) break;
      s -= err / d;
    }
    let lo = 0;
    let hi = 1;
    s = p;
    for (let i = 0; i < 40; i++) {
      const x = sampleX(s);
      if (Math.abs(x - p) < 1e-6) break;
      if (x < p) lo = s;
      else hi = s;
      s = (lo + hi) / 2;
    }
    return sampleY(s);
  };
}

const BEZIER = /^bezier\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*\)$/;
const bezierCache = new Map<string, ((p: number) => number) | null>();

/** Разобрать "bezier(x1,y1,x2,y2)"; не разобралось — null. */
export function parseBezier(name: string): ((p: number) => number) | null {
  let fn = bezierCache.get(name);
  if (fn !== undefined) return fn;
  const m = BEZIER.exec(name.trim());
  const v = m ? m.slice(1).map(Number) : null;
  fn = v && v.every(Number.isFinite) ? cubicBezier(v[0], v[1], v[2], v[3]) : null;
  if (bezierCache.size > 256) bezierCache.clear();
  bezierCache.set(name, fn);
  return fn;
}

/**
 * Имена кривых GSAP → наши (power1 — квадрат, power2 — куб, power3 — 4-я степень, как в GSAP).
 * Бэкенд переводит их при нормализации (app/motion_normalize.py), здесь — на случай сырых данных.
 */
export const GSAP_EASE_ALIASES: Record<string, NamedEasing> = {
  "none": "linear",
  "power0": "linear",
  "power1.in": "inQuad",
  "power1.out": "outQuad",
  "power1.inOut": "inOutQuad",
  "power2.in": "inCubic",
  "power2.out": "outCubic",
  "power2.inOut": "inOutCubic",
  "power3.in": "inQuart",
  "power3.out": "outQuart",
  "power3.inOut": "inOutQuart",
  "sine.in": "inSine",
  "sine.out": "outSine",
  "sine.inOut": "inOutSine",
  "back.out": "outBack",
  "back.in": "inBack",
  "back.inOut": "inOutBack",
};

const SPRING = /^spring\(\s*(-?[\d.]+)\s*(?:,\s*(-?[\d.]+)\s*)?\)$/;
const springCache = new Map<string, ((p: number) => number) | null>();

/** Разобрать "spring(bounce)" / "spring(stiffness,damping)"; не разобралось — null. */
export function parseSpring(name: string): ((p: number) => number) | null {
  let fn = springCache.get(name);
  if (fn !== undefined) return fn;
  const m = SPRING.exec(name.trim());
  const v = m ? m.slice(1).filter((x) => x !== undefined).map(Number) : null;
  fn = v && v.length && v.every(Number.isFinite) ? springCurve(springBounce(v)) : null;
  if (springCache.size > 256) springCache.clear();
  springCache.set(name, fn);
  return fn;
}

/** Отскок пружины из записи кривой (`spring`, `spring(0.5)`, `spring(k,d)`); не пружина — null. Для редактора. */
export function springBounceOf(name: string | undefined): number | null {
  if (name === "spring") return SPRING_DEFAULT_BOUNCE;
  const m = name ? SPRING.exec(name.trim()) : null;
  if (!m) return null;
  const v = m.slice(1).filter((x) => x !== undefined).map(Number);
  return v.every(Number.isFinite) ? Math.min(0.9, Math.max(0, springBounce(v))) : null;
}

/** Функция кривой по имени; неизвестное имя — кривая по умолчанию. */
export function easingFn(name: Easing | string | undefined): (p: number) => number {
  if (!name) return EASINGS[DEFAULT_EASE];
  const named = EASINGS[name as NamedEasing] ?? EASINGS[GSAP_EASE_ALIASES[name]];
  if (named) return named;
  if (name.startsWith("bezier(")) return parseBezier(name) ?? EASINGS[DEFAULT_EASE];
  if (name.startsWith("spring(")) return parseSpring(name) ?? EASINGS[DEFAULT_EASE];
  return EASINGS[DEFAULT_EASE];
}

/** Применить ease по имени к p (p зажимается в [0, 1]). */
export function ease(name: Easing | string | undefined, p: number): number {
  const q = p <= 0 ? 0 : p >= 1 ? 1 : p;
  return easingFn(name)(q);
}

export const clamp = (v: number, lo: number, hi: number) => (v < lo ? lo : v > hi ? hi : v);
export const clamp01 = (v: number) => (v < 0 ? 0 : v > 1 ? 1 : v);
export const lerp = (a: number, b: number, p: number) => a + (b - a) * p;
