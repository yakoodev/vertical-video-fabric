/**
 * Принципы анимации — ключи позы (чистые функции, без three.js; покрыто node/scene3d/anim.test.mjs).
 *
 * Ключ позы любого героя (critter, kodex2, meme_user…) — {t, ease, поля…}. Слой понимает в нём лишние поля и
 * раскрывает их в обычные ключи ДО создания героя:
 *
 * - ``dur`` (с) — движение начинается за dur до t (до этого — прежняя поза держится): «держим — рывок — держим»;
 * - ``hold`` (с) — после прихода поза стоит hold секунд; изинг прихода — «в холд» (outCubic, если ease не задан);
 * - ``antic`` — упреждение: число (доля замаха назад) или {amount, dur, crouch, ease}: в начале движения поля уходят
 *   в обратную сторону на amount × (куда − откуда), ``crouch`` — присесть (squash) на замахе;
 * - ``overshoot`` — число (доля перелёта) или {amount, settle}: приходит дальше цели и за settle с возвращается.
 *
 * Режим ``holds`` (ease only into holds): у ключей без hold и без своего ease — linear (движение «пролётом»),
 * у ключей с hold — outCubic. Прыжки ``jumps`` — готовые ключи hop/squash с замахом, зависанием в апексе и
 * приземлением. ``stepTime`` — «на двойках/тройках»: время позы ступенькой по сетке fps/on.
 */
import type { Key } from "../timeline.ts";
import { sampleKeys } from "../timeline.ts";

/** Поля ключа, которые слой раскрывает (в герой не уходят). */
const META = new Set(["t", "ease", "cut", "dur", "hold", "antic", "overshoot"]);

export type Resolve = (field: string, v: any) => number | number[] | undefined;

export interface AnticSpec { amount?: number; dur?: number; crouch?: number; ease?: string }
export interface OvershootSpec { amount?: number; settle?: number }

export interface JumpSpec {
  /** Отрыв от земли (с). */
  t: number;
  /** Высота апекса (в единицах поля hop героя). */
  height?: number;
  /** Подъём до апекса (с), зависание в апексе (кадры базы), падение (с). */
  up?: number;
  hang?: number;
  down?: number;
  /** Замах-присед перед прыжком: длительность (с) и сжатие; приземление — сжатие и отпружинивание (с). */
  crouchDur?: number;
  crouch?: number;
  land?: number;
  recover?: number;
  /** Поле высоты (по умолчанию hop) и поле сжатия (squash). */
  field?: string;
  squashField?: string;
}

const isNum = (v: any) => typeof v === "number" && Number.isFinite(v);
const isVec = (v: any) => Array.isArray(v) && v.length > 0 && v.every(isNum);

function mix(a: any, b: any, k: number): any {
  if (isNum(a) && isNum(b)) return a + (b - a) * k;
  if (isVec(a) && isVec(b)) return a.map((v: number, i: number) => v + ((b[i] ?? v) - v) * k);
  return k < 1 ? a : b;
}

/** Значение поля по ключам на момент t (числа и векторы — смешиваются, остальное — ступенькой). */
export function valueAt(keys: Key[], t: number, field: string, resolve?: Resolve): any {
  const list = resolve ? keys.map((k) => (k[field] !== undefined ? { ...k, [field]: resolve(field, k[field]) ?? k[field] } : k)) : keys;
  return sampleKeys<any>(list, t, field, mix);
}

/** Сдвиг «назад» для упреждения/перелёта: from + (from − to) × k (по числам и векторам; иначе — undefined). */
function beyond(from: any, to: any, k: number): any {
  if (isNum(from) && isNum(to)) return from + (from - to) * k;
  if (isVec(from) && isVec(to)) return from.map((v: number, i: number) => v + (v - (to[i] ?? v)) * k);
  return undefined;
}

const round = (x: number) => Math.round(x * 10000) / 10000;

/**
 * Раскрыть dur / hold / antic / overshoot у ключей позы. ``holds`` — режим «изинг только в холды». ``resolve`` —
 * имя позы руки → числа (NUB_POSES), чтобы замах считался и для именованных поз.
 */
export function expandPose(keys: Key[] | undefined, opts: { holds?: boolean; resolve?: Resolve } = {}): Key[] {
  const src = (keys || []).slice().sort((a, b) => a.t - b.t);
  if (!src.some((k) => k.dur !== undefined || k.hold !== undefined || k.antic !== undefined || k.overshoot !== undefined) && !opts.holds) return src;
  const res = opts.resolve;
  const out: Key[] = [];
  for (let i = 0; i < src.length; i++) {
    const k = src[i];
    const fields = Object.keys(k).filter((f) => !META.has(f));
    const clean: Key = { t: k.t };
    for (const f of fields) clean[f] = k[f];
    if (k.cut) clean.cut = true;
    let ease = k.ease;
    if (opts.holds && ease === undefined) ease = k.hold !== undefined ? "outCubic" : "linear";
    else if (k.hold !== undefined && ease === undefined) ease = "outCubic";
    // Откуда идём: значения полей на момент начала движения по исходным (уже раскрытым) ключам.
    const prevT = out.length ? out[out.length - 1].t : k.t;
    const start = k.dur !== undefined ? Math.max(prevT, k.t - Number(k.dur)) : prevT;
    const from: Record<string, any> = {};
    for (const f of fields) from[f] = valueAt(out, start, f, res);
    if (k.dur !== undefined && start < k.t - 1e-6) {
      const hold: Key = { t: round(start), ease: "step" };
      for (const f of fields) if (from[f] !== undefined) hold[f] = from[f];
      out.push(hold);
    }
    if (k.antic !== undefined && k.antic !== false && start < k.t - 1e-6) {
      const a: AnticSpec = typeof k.antic === "object" ? k.antic : { amount: isNum(k.antic) ? k.antic : 0.25 };
      const span = k.t - start;
      const d = Math.min(a.dur ?? Math.min(0.16, span * 0.45), span * 0.7);
      const ak: Key = { t: round(start + d), ease: a.ease || "outQuad" };
      for (const f of fields) {
        const to = res ? res(f, k[f]) ?? k[f] : k[f];
        const v = from[f] !== undefined ? beyond(from[f], to, a.amount ?? 0.25) : undefined;
        if (v !== undefined) ak[f] = v;
      }
      if (a.crouch !== undefined) ak.squash = a.crouch;
      out.push(ak);
      if (a.crouch !== undefined && clean.squash === undefined) clean.squash = valueAt(src, k.t, "squash") ?? 1;
    }
    let over: Key | null = null;
    if (k.overshoot !== undefined && k.overshoot !== false) {
      const o: OvershootSpec = typeof k.overshoot === "object" ? k.overshoot : { amount: isNum(k.overshoot) ? k.overshoot : 0.12 };
      over = { t: round(k.t + (o.settle ?? 0.12)), ease: "inOutSine" };
      for (const f of fields) {
        const to = res ? res(f, k[f]) ?? k[f] : k[f];
        const v = from[f] !== undefined ? beyond(to, from[f], o.amount ?? 0.12) : undefined;
        if (v !== undefined) {
          over[f] = to;
          clean[f] = v;
        }
      }
    }
    clean.ease = ease;
    out.push(clean);
    if (over) out.push(over);
    if (k.hold !== undefined && Number(k.hold) > 0) {
      const last = over || clean;
      const hk: Key = { t: round(last.t + Number(k.hold)), ease: "linear" };
      for (const f of fields) hk[f] = last[f];
      out.push(hk);
    }
  }
  return out.sort((a, b) => a.t - b.t);
}

/**
 * Прыжок: замах-присед → отрыв (тянется) → подъём (outQuad) → зависание в апексе hang кадров → быстрое падение
 * (inQuad) → приземление (сжатие) → отпружинивание. Ключи только полей высоты и сжатия.
 */
export function jumpKeys(j: JumpSpec, fps = 30): Key[] {
  const h = j.height ?? 0.25, up = j.up ?? 0.22, down = j.down ?? 0.16;
  const hang = (j.hang ?? 4) / fps, cd = j.crouchDur ?? 0.12;
  const F = j.field || "hop", Q = j.squashField || "squash";
  const t0 = j.t;
  const ta = t0 + up, tb = ta + hang, tl = tb + down;
  return [
    { t: round(t0 - cd), ease: "step", [F]: 0, [Q]: 1 },
    { t: round(t0), ease: "outQuad", [F]: 0, [Q]: j.crouch ?? 0.82 },
    { t: round(t0 + 2 / fps), ease: "outQuad", [F]: h * 0.3, [Q]: 1.14 },
    { t: round(ta), ease: "outQuad", [F]: h, [Q]: 1.0 },
    { t: round(tb), ease: "linear", [F]: h * 0.97, [Q]: 1.0 },
    { t: round(tl), ease: "inQuad", [F]: 0, [Q]: 1.1 },
    { t: round(tl + 2 / fps), ease: "outQuad", [F]: 0, [Q]: j.land ?? 0.8 },
    { t: round(tl + 2 / fps + (j.recover ?? 0.16)), ease: "outBack", [F]: 0, [Q]: 1.0 },
  ];
}

/** Вставить ключи прыжков в позу (поля hop/squash в окне прыжка берутся из прыжка). */
export function withJumps(keys: Key[], jumps: JumpSpec[] | undefined, fps = 30): Key[] {
  if (!jumps?.length) return keys;
  let out = keys.slice();
  for (const j of jumps) {
    const jk = jumpKeys(j, fps);
    const a = jk[0].t, b = jk[jk.length - 1].t;
    const F = j.field || "hop", Q = j.squashField || "squash";
    // В окне прыжка чужие значения высоты/сжатия убираем (поза рук и наклон остаются).
    out = out.map((k) => {
      if (k.t <= a || k.t >= b || (k[F] === undefined && k[Q] === undefined)) return k;
      const c = { ...k };
      delete c[F];
      delete c[Q];
      return c;
    });
    out.push(...jk);
  }
  return out.sort((x, y) => x.t - y.t);
}

/** «На двойках»: время позы ступенькой — шаг on/fps (допуск 1e-4 шага от погрешности времени кадра). */
export function stepTime(t: number, fps = 30, on = 2): number {
  if (!(on > 1)) return t;
  const rate = fps / on;
  return Math.floor(t * rate + 1e-4) / rate;
}
