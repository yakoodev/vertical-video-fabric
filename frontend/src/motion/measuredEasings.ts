/**
 * 12 «замеренных» кривых движения — по медианам ~3 600 движений из 53 покадрово разобранных
 * профессиональных роликов.
 *
 * Источник: motionmaxxing (Tejas Makwana, Apache-2.0,
 * https://github.com/Tejashmakwana/motionmaxxing — references/motion.md §2, формулы — runtime/motion.js).
 * Формулы и числа перенесены с указанием авторства (docs/NOTICE-motion.md); подписи — наши.
 * Python-зеркало (проверки, тесты, справка агентам): app/motion_easings.py — держать одинаковыми.
 * 3D-движок (node/scene3d/src/timeline.ts) держит свою копию тех же формул.
 *
 * Все: f(0) = 0, f(1) = 1. crashIn / popOver / bounceHard по пути выходят за 1 (перелёт).
 */

type Curve = (t: number) => number;

const powerOut = (p: number): Curve => (t) => 1 - Math.pow(1 - t, p);
const powerIn = (p: number): Curve => (t) => Math.pow(t, p);
const expoOut = (k: number): Curve => {
  const d = 1 - Math.exp(-k);
  return (t) => (1 - Math.exp(-k * t)) / d;
};
const snapRamp = (w: number, tau: number): Curve => {
  const n = w * (1 - Math.exp(-1 / tau)) + (1 - w);
  return (t) => (w * (1 - Math.exp(-t / tau)) + (1 - w) * t) / n;
};
const snapOver = (a: number, ta: number, td: number): Curve => {
  const f = (t: number) => (1 + a * Math.exp(-t / td)) * (1 - Math.exp(-t / ta));
  const n = f(1);
  return (t) => f(t) / n;
};
const spring = (c: number, om: number): Curve => {
  const f = (t: number) => 1 - Math.exp(-c * t) * (Math.cos(om * t) + (c / om) * Math.sin(om * t));
  const n = f(1);
  return (t) => f(t) / n;
};
const smoothP = (p: number): Curve => (t) => {
  const a = Math.pow(t, p);
  const b = Math.pow(1 - t, p);
  return a / (a + b);
};
const guard = (f: Curve): Curve => (t) => (t <= 0 ? 0 : t >= 1 ? 1 : f(t));

export const MEASURED_EASINGS = {
  crashIn: guard(snapOver(2.0, 0.19, 0.218)), // влетает и чуть проскакивает (пик 1.18 при t≈0.27)
  popOver: guard(spring(2.67, 4.36)), // поздний мягкий перелёт 1.08 при t≈0.72
  bounceHard: guard(spring(1.34, 5.07)), // большой перелёт 1.48 — раз на ролик
  snapSettle: guard(snapRamp(0.942, 0.118)), // 54% пути за 10% времени + хвост (герой, CTA)
  softLand: guard(expoOut(3.41)), // твёрдое торможение: текст, плашки
  whip: guard(powerOut(2.52)), // резкий тормозящий большой перелёт
  glide: guard(powerOut(1.7)), // мягкий ease-out средних движений
  cruise: guard((t) => t), // линейно: проявления, дрейф, счётчики
  softInOut: guard(smoothP(1.42)), // симметричная S для opacity / blur
  gentleIn: guard(powerIn(2.07)), // мягкий разгон
  accelExit: guard(powerIn(2.6)), // кривая ухода
  crashOut: guard(powerIn(3.97)), // жёсткий разгон в склейку
} satisfies Record<string, Curve>;

export type MeasuredEasing = keyof typeof MEASURED_EASINGS;

export const MEASURED_EASING_NAMES = Object.keys(MEASURED_EASINGS) as MeasuredEasing[];

/** Медиана длины движения этой кривой, кадры при 30 к/с (замеры motionmaxxing). */
export const MEASURED_FRAMES_AT_30: Record<MeasuredEasing, number> = {
  crashIn: 10, popOver: 15, bounceHard: 22, snapSettle: 11, softLand: 12, whip: 7, glide: 10,
  cruise: 9, softInOut: 9, gentleIn: 9, accelExit: 13, crashOut: 17,
};

/** Подписи для редактора. */
export const MEASURED_LABELS: Record<MeasuredEasing, string> = {
  crashIn: "Влёт с ударом",
  popOver: "Поздний перелёт",
  bounceHard: "Большой отскок",
  snapSettle: "Щелчок и оседание",
  softLand: "Мягкая посадка",
  whip: "Хлыст",
  glide: "Скольжение",
  cruise: "Ровно",
  softInOut: "Мягкая S",
  gentleIn: "Мягкий разгон",
  accelExit: "Уход с разгоном",
  crashOut: "Срыв в склейку",
};

/** Медиана движения по замерам — 10 кадров при 30 к/с (0.33 с). */
export const MEDIAN_MOVE_FRAMES = 10;
