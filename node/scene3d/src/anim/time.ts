/**
 * Принципы анимации — время героя (чистые функции): «на двойках/тройках» с переопределением по планам и по героям,
 * стоп-кадр удара (hit-stop): в окне заморозки поза героя стоит на моменте удара.
 *
 *   t_героя = stepTime(freeze(t))
 *
 * Шаг (``on``) ищется так: план (shots, где t0 ≤ t < t1 и герой в списке или список пуст) → герой → сцена.
 */
import { stepTime } from "./keys.ts";

export interface StepShot { t0: number; t1: number; on?: number; chars?: string[] }
export interface Freeze { t: number; dur: number; chars?: string[]; mode?: "hold" | "shift" }

export interface TimeSpec {
  fps?: number;
  on?: number;
  shots?: StepShot[];
  /** Шаг по героям (перекрывает сцену, план перекрывает героя). */
  perChar?: Record<string, number | undefined>;
  freezes?: Freeze[];
}

/** Шаг «на N» для героя в момент t. */
export function onAt(spec: TimeSpec, id: string, t: number): number {
  for (const s of spec.shots || []) {
    if (t >= s.t0 - 1e-9 && t < s.t1 - 1e-9 && s.on !== undefined && (!s.chars?.length || s.chars.includes(id))) return s.on;
  }
  const c = spec.perChar?.[id];
  if (c !== undefined) return c;
  return spec.on ?? 1;
}

/**
 * Стоп-кадр: hold — в окне [t, t+dur) время стоит на t, после окна идёт как было (кадры «съедены», звук не
 * разъезжается); shift — после окна всё сдвинуто на dur (действие продолжается с места остановки).
 */
export function freezeTime(freezes: Freeze[] | undefined, id: string, t: number): number {
  let out = t;
  for (const f of freezes || []) {
    if (f.chars?.length && !f.chars.includes(id)) continue;
    if (t >= f.t && t < f.t + f.dur) return out - (t - f.t);
    if ((f.mode ?? "hold") === "shift" && t >= f.t + f.dur) out -= f.dur;
  }
  return out;
}

export function charTime(spec: TimeSpec, id: string, t: number): number {
  const tf = freezeTime(spec.freezes, id, t);
  return stepTime(tf, spec.fps ?? 30, onAt(spec, id, t));
}
