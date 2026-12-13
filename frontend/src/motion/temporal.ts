/**
 * Изинг ключей «скорость + влияние» (как диалог Keyframe Velocity в After Effects).
 *
 * У каждой стороны отрезка ключей — выход из первого ключа (`easeOut`) и вход во второй (`easeIn`) — две величины:
 * `speed` — скорость в начале/конце отрезка в долях средней (1 — как у прямой линии, 0 — стоит, 2 — вдвое быстрее
 * средней) и `influence` — как далеко во времени тянется ручка (0.001..1 доли отрезка; 1/3 — обычная, больше —
 * дольше разгоняется/тормозит). Две стороны дают одну CSS-кривую cubic-bezier:
 * (x1, y1, x2, y2) = (iOut, sOut·iOut, 1 − iIn, 1 − sIn·iIn), y зажаты в ±10.
 *
 * Семантика перенесена из storytold/craft-libs, crates/ease (`Easing::from_temporal` / `Easing::temporal`,
 * MIT OR Apache-2.0 — берём по MIT), см. docs/NOTICE-motion.md. Код — свой, на TypeScript.
 *
 * Одна правда для превью и рендера: keys.ts и motionpath.ts берут кривую отрезка через `segmentEasing`.
 */
import { cubicBezier, DEFAULT_EASE, EASINGS, easingFn } from "./easing";
import type { Easing, KeyPoint, TemporalEase } from "./types";

/** Наименьшее влияние стороны (как MIN_INFLUENCE у craft-ease). */
export const MIN_INFLUENCE = 0.001;
/** Кривая не уходит дальше ±10 по значению (MAX_EASE_Y у craft-ease). */
export const MAX_EASE_Y = 10;
/** Сторона «из покоя»: скорость 0, влияние трети отрезка (F9 / Easy Ease в AE). */
export const EASY_SIDE: TemporalEase = { speed: 0, influence: 1 / 3 };
/** Линейная сторона рядом со сглаженной: средняя скорость, влияние шестой части. */
export const LINEAR_SIDE: TemporalEase = { speed: 1, influence: 1 / 6 };

const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** Сторона из данных: числа на месте, влияние в 0.001..1; мусор — null (сторона не задана). */
export function cleanSide(side: unknown): TemporalEase | null {
  if (!side || typeof side !== "object") return null;
  const s = side as { speed?: unknown; influence?: unknown };
  if (!finite(s.speed) && !finite(s.influence)) return null;
  const influence = finite(s.influence) ? Math.min(1, Math.max(MIN_INFLUENCE, s.influence)) : 1 / 3;
  const speed = finite(s.speed) ? s.speed : 0;
  return { speed, influence };
}

/** Кривая отрезка из двух сторон: [x1, y1, x2, y2] для cubic-bezier (from_temporal). */
export function temporalBezier(out: TemporalEase, into: TemporalEase): [number, number, number, number] {
  const i0 = Math.min(1, Math.max(MIN_INFLUENCE, out.influence));
  const i1 = Math.min(1, Math.max(MIN_INFLUENCE, into.influence));
  const y1 = Math.max(-MAX_EASE_Y, Math.min(MAX_EASE_Y, out.speed * i0));
  const y2 = Math.max(-MAX_EASE_Y, Math.min(MAX_EASE_Y, 1 - into.speed * i1));
  return [i0, y1, 1 - i1, y2];
}

/** Стороны из cubic-bezier (Easing::temporal): ручка без длины — скорость 0. */
export function bezierSides(x1: number, y1: number, x2: number, y2: number): [TemporalEase, TemporalEase] {
  const i0 = Math.min(1, Math.max(0, x1));
  const i1 = Math.min(1, Math.max(0, 1 - x2));
  return [
    { speed: i0 > 0 ? y1 / i0 : 0, influence: Math.max(MIN_INFLUENCE, i0) },
    { speed: i1 > 0 ? (1 - y2) / i1 : 0, influence: Math.max(MIN_INFLUENCE, i1) },
  ];
}

const BEZIER_ARGS = /^bezier\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*\)$/;

/**
 * Стороны, которые рисует кривая-пресет: bezier(...) — точно, linear — средняя скорость с обеих сторон, step — покой,
 * остальные — скорость на концах (наклон кривой у 0 и у 1) с влиянием трети отрезка. Так первая правка ручки в
 * графике начинается с той же формы, что была у пресета.
 */
export function sidesOfEase(name: Easing | string | undefined): [TemporalEase, TemporalEase] {
  const n = name ?? DEFAULT_EASE;
  if (n === "linear") return [{ ...LINEAR_SIDE }, { ...LINEAR_SIDE }];
  if (n === "step") return [{ ...EASY_SIDE }, { ...EASY_SIDE }];
  const m = BEZIER_ARGS.exec(String(n).trim());
  if (m) {
    const v = m.slice(1).map(Number);
    if (v.every(finite)) return bezierSides(v[0], v[1], v[2], v[3]);
  }
  const f = easingFn(n);
  const h = 1e-3;
  const cap = (s: number) => Math.max(-MAX_EASE_Y * 3, Math.min(MAX_EASE_Y * 3, Number.isFinite(s) ? s : 0));
  const r = (s: number) => Math.round(cap(s) * 1000) / 1000;
  return [
    { speed: r(f(h) / h), influence: 1 / 3 },
    { speed: r((1 - f(1 - h)) / h), influence: 1 / 3 },
  ];
}

/** У отрезка a→b задан изинг «скорость + влияние» хотя бы с одной стороны. */
export function hasTemporal(a: KeyPoint | undefined, b: KeyPoint | undefined): boolean {
  return Boolean(cleanSide(a?.easeOut) || cleanSide(b?.easeIn));
}

/** Две стороны отрезка a→b: заданные — как есть, недостающая — из пресета `a.ease`. */
export function segmentSides(a: KeyPoint, b: KeyPoint | undefined): [TemporalEase, TemporalEase] {
  const [defOut, defIn] = sidesOfEase(a.ease ?? DEFAULT_EASE);
  return [cleanSide(a.easeOut) ?? defOut, cleanSide(b?.easeIn) ?? defIn];
}

const curveCache = new Map<string, (p: number) => number>();

/** Кривая cubic-bezier по четырём числам (кэш: превью зовёт это каждый кадр). */
function bezierFn(v: [number, number, number, number]): (p: number) => number {
  const key = v.map((x) => x.toFixed(6)).join(",");
  let fn = curveCache.get(key);
  if (!fn) {
    if (curveCache.size > 512) curveCache.clear();
    fn = cubicBezier(v[0], v[1], v[2], v[3]);
    curveCache.set(key, fn);
  }
  return fn;
}

/**
 * Кривая хода отрезка a→b (p 0..1 → доля пути). Без `easeOut`/`easeIn` — пресет `a.ease`, как раньше (старые клипы
 * не меняются). `step` держит значение и с ручками. Иначе — cubic-bezier из сторон (недостающая — из пресета).
 */
export function segmentEasing(a: KeyPoint, b: KeyPoint | undefined): (p: number) => number {
  if (a.ease === "step") return EASINGS.step;
  if (!hasTemporal(a, b)) return easingFn(a.ease ?? DEFAULT_EASE);
  const [o, i] = segmentSides(a, b);
  return bezierFn(temporalBezier(o, i));
}

/** Применить кривую отрезка к p (зажатому в 0..1). */
export function segmentEase(a: KeyPoint, b: KeyPoint | undefined, p: number): number {
  const q = p <= 0 ? 0 : p >= 1 ? 1 : p;
  return segmentEasing(a, b)(q);
}
