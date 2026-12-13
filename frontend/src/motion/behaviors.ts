/**
 * Циклы-«поведения» данными (loop orbit, pendulum, heartbeat…): каждый — список каналов «свойство ← волна».
 * Числа — из пресетов storytold/effectcraft `crates/engine/presets/behaviors.json` (MIT, docs/NOTICE-motion.md):
 * там это выражения вида `value[1] + sin(time*2)*18`, здесь та же волна, частота и размах таблицей.
 * `speed` цикла множит частоту, `amount` — размах (у прозрачности — глубину).
 */
import { clamp01 } from "./easing";
import { noise1 } from "./keys";

/**
 * sin/cos — синус со скоростью `w` рад/с; bounce — −|sin| (мяч подпрыгивает вверх от места); heartbeat — два удара
 * и пауза раз в секунду (0..1); gate — вспышка: 1 первые `duty` каждого такта `w` раз/с, иначе 0; noise — гладкий
 * шум −1..1 с `w` колебаниями в секунду (wiggle).
 */
export type BehaviorWave = "sin" | "cos" | "bounce" | "heartbeat" | "gate" | "noise";

/**
 * x/y — сдвиг в опорн. px, rotation — градусы, scale/sx/sy — множитель 1 + amp·v (sx/sy — по одной оси),
 * opacity — множитель 1 + amp·(v + bias), обрезанный в 0..1.
 */
export type BehaviorProp = "x" | "y" | "rotation" | "scale" | "sx" | "sy" | "opacity";

export type BehaviorChannel = { prop: BehaviorProp; wave: BehaviorWave; amp: number; w: number; bias?: number; duty?: number };

export const BEHAVIORS = {
  /** Круг вокруг своего места, радиус 80 px. */
  orbit: [
    { prop: "x", wave: "cos", amp: 80, w: 2 },
    { prop: "y", wave: "sin", amp: 80, w: 2 },
  ],
  /** Восьмёрка: по x вдвое медленнее, чем по y. */
  figureEight: [
    { prop: "x", wave: "sin", amp: 100, w: 1.5 },
    { prop: "y", wave: "sin", amp: 45, w: 3 },
  ],
  /** Маятник ±25°. */
  pendulum: [{ prop: "rotation", wave: "sin", amp: 25, w: 2.4 }],
  /** Два удара (+20 % и +14 %) и пауза, раз в секунду. */
  heartbeat: [{ prop: "scale", wave: "heartbeat", amp: 0.2, w: 1 }],
  /** Медленное дыхание ±6 %. */
  breathe: [{ prop: "scale", wave: "sin", amp: 0.06, w: 1.1 }],
  /** Резинка: ширина и высота тянутся навстречу друг другу ±15 %. */
  rubberBand: [
    { prop: "sx", wave: "sin", amp: 0.15, w: 5 },
    { prop: "sy", wave: "sin", amp: -0.15, w: 5 },
  ],
  /** Мячик: подпрыгивает вверх от своего места на 140 px. */
  bouncingBall: [{ prop: "y", wave: "bounce", amp: 140, w: 3.2 }],
  /** Покачивание влево-вправо на 40 px. */
  sway: [{ prop: "x", wave: "sin", amp: 40, w: 1.6 }],
  /** Неровное покачивание поворотом ±10° (шум 2 раза в секунду). */
  wobble: [{ prop: "rotation", wave: "noise", amp: 10, w: 2 }],
  /** Дрожь размера ±6 % (шум 8 раз в секунду). */
  jitterScale: [{ prop: "scale", wave: "noise", amp: 0.06, w: 8 }],
  /** Стробоскоп: виден первую четверть каждого такта, 6 тактов в секунду. */
  strobe: [{ prop: "opacity", wave: "gate", amp: 1, w: 6, bias: -1, duty: 0.25 }],
  /** Лампа сбоит: прозрачность проседает шумом до −45 %. */
  flicker: [{ prop: "opacity", wave: "noise", amp: 0.45, w: 14 }],
  /** Прозрачность дышит между 1 и 0.34. */
  fadePulse: [{ prop: "opacity", wave: "sin", amp: 0.33, w: 2.5, bias: -1 }],
} satisfies Record<string, BehaviorChannel[]>;

export type BehaviorName = keyof typeof BEHAVIORS;

export const BEHAVIOR_NAMES = Object.keys(BEHAVIORS) as BehaviorName[];

export function isBehavior(name: string): name is BehaviorName {
  return Object.prototype.hasOwnProperty.call(BEHAVIORS, name);
}

/** Значение волны в момент `u` (секунды × speed); `seed` — для шума (свой на канал). */
export function waveValue(ch: BehaviorChannel, u: number, seed: number): number {
  switch (ch.wave) {
    case "sin":
      return Math.sin(ch.w * u);
    case "cos":
      return Math.cos(ch.w * u);
    case "bounce":
      return -Math.abs(Math.sin(ch.w * u));
    case "heartbeat": {
      const t = (((u * ch.w) % 1) + 1) % 1;
      return t < 0.3 ? Math.sin((t / 0.3) * Math.PI) : t < 0.6 ? 0.7 * Math.sin(((t - 0.3) / 0.3) * Math.PI) : 0;
    }
    case "gate":
      return ((((u * ch.w) % 1) + 1) % 1) < (ch.duty ?? 0.5) ? 1 : 0;
    case "noise":
      return noise1(seed, u * ch.w);
  }
}

/** Изменения состояния слоя от поведения (складываются/множатся в animate.ts). */
export type BehaviorDelta = { dx: number; dy: number; rot: number; scale: number; sx: number; sy: number; opacity: number };

export function behaviorDelta(name: BehaviorName, local: number, speed: number, amount: number, seed: number): BehaviorDelta {
  const d: BehaviorDelta = { dx: 0, dy: 0, rot: 0, scale: 1, sx: 1, sy: 1, opacity: 1 };
  const u = local * speed;
  (BEHAVIORS[name] as BehaviorChannel[]).forEach((ch, i) => {
    const v = waveValue(ch, u, seed + 131 * (i + 1));
    const a = ch.amp * amount;
    switch (ch.prop) {
      case "x":
        d.dx += a * v;
        return;
      case "y":
        d.dy += a * v;
        return;
      case "rotation":
        d.rot += a * v;
        return;
      case "scale":
        d.scale *= Math.max(0, 1 + a * v);
        return;
      case "sx":
        d.sx *= Math.max(0, 1 + a * v);
        return;
      case "sy":
        d.sy *= Math.max(0, 1 + a * v);
        return;
      case "opacity":
        d.opacity *= clamp01(1 + a * (v + (ch.bias ?? 0)));
        return;
    }
  });
  return d;
}
