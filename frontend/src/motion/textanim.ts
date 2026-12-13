/**
 * Текстовый аниматор в духе After Effects: набор свойств «откуда» (прозрачность, сдвиг x/y, масштаб, поворот,
 * размытие, разрядка) и Range-селектор, который решает, насколько каждая единица текста (буква, слово, строка)
 * сейчас «выбрана». Выбрана целиком (1) — единица стоит в значениях свойств, не выбрана (0) — на своём месте.
 * Вход гонит селектор через текст так, что к концу не выбрано ничего; выход — тот же вход назад (animate.ts).
 *
 * Формулы формы, ease high/low и Range — по storytold/effectcraft `crates/text/src/selectors.rs`
 * (MIT, docs/NOTICE-motion.md), переписаны на TS. Пресеты — данные в textAnimators.json.
 */
import { clamp01, ease } from "./easing";
import { rand01 } from "./keys";
import PRESETS from "./textAnimators.json";

export type AnimUnit = "char" | "word" | "line";
export type RangeShape = "square" | "rampUp" | "rampDown" | "triangle" | "round" | "smooth";
export type UnitOrder = "forward" | "backward" | "centerOut" | "random";

/** Значения «откуда» (единица выбрана целиком): opacity 0..1, x/y/blur/tracking — опорн. px текста, scale — множитель. */
export type AnimProps = {
  opacity?: number;
  x?: number;
  y?: number;
  scale?: number;
  rotation?: number;
  blur?: number;
  tracking?: number;
};

/**
 * Одна «дорожка» аниматора: свойства + форма селектора. `width` — ширина диапазона в долях текста (нет — общий
 * overlap), `window` — часть входа [от, до], за которую селектор проходит текст, `all` — без селектора: все
 * единицы разом (разрядка сходится), `amount` −1..1 — сила (минус — обратный эффект).
 */
export type AnimatorPart = {
  props: AnimProps;
  shape?: RangeShape;
  easeHigh?: number;
  easeLow?: number;
  smoothness?: number;
  width?: number;
  window?: [number, number];
  all?: boolean;
  amount?: number;
};

/**
 * Аниматор слоя (`in.animator` / `out.animator` при type "animator"): пресет и поверх него правки. unit, order,
 * seed, overlap и ease — на все дорожки; props, shape, easeHigh/Low, smoothness — на первую; parts — свои дорожки
 * целиком вместо пресетных.
 */
export type TextAnimatorSpec = {
  preset?: string;
  unit?: AnimUnit;
  order?: UnitOrder;
  seed?: number;
  overlap?: number;
  ease?: string;
  props?: AnimProps;
  shape?: RangeShape;
  easeHigh?: number;
  easeLow?: number;
  smoothness?: number;
  parts?: AnimatorPart[];
};

export type TextAnimatorPreset = {
  id: string;
  label: string;
  from?: string;
  duration: number;
  unit: AnimUnit;
  order?: UnitOrder;
  overlap: number;
  ease?: string;
  parts: AnimatorPart[];
};

export const TEXT_ANIMATOR_PRESETS: TextAnimatorPreset[] = (PRESETS as { presets: TextAnimatorPreset[] }).presets;
export const DEFAULT_TEXT_ANIMATOR = "fadeUpChars";
export const ANIM_UNITS: AnimUnit[] = ["char", "word", "line"];
export const RANGE_SHAPES: RangeShape[] = ["square", "rampUp", "rampDown", "triangle", "round", "smooth"];
export const UNIT_ORDERS: UnitOrder[] = ["forward", "backward", "centerOut", "random"];

export function textAnimatorPreset(id: string | undefined): TextAnimatorPreset {
  return TEXT_ANIMATOR_PRESETS.find((p) => p.id === id) ?? (TEXT_ANIMATOR_PRESETS.find((p) => p.id === DEFAULT_TEXT_ANIMATOR) as TextAnimatorPreset);
}

/* ---------- математика селектора (effectcraft selectors.rs) ---------- */

/** Профиль формы по диапазону: f = 0 у начала, 1 у конца. Рампы за краями держат крайние значения. */
export function shapeValue(shape: RangeShape, f: number): number {
  switch (shape) {
    case "square":
      return f >= 0 && f <= 1 ? 1 : 0;
    case "rampUp":
      return clamp01(f);
    case "rampDown":
      return 1 - clamp01(f);
    default:
      break;
  }
  if (!(f >= 0 && f <= 1)) return 0;
  if (shape === "triangle") return 1 - Math.abs(2 * f - 1);
  if (shape === "round") return Math.sqrt(Math.max(0, 1 - (2 * f - 1) ** 2));
  const t = 1 - Math.abs(2 * f - 1);
  return t * t * (3 - 2 * t);
}

/**
 * Ease High / Low значения выбора v (0..1): плюс замедляет смену у «выбрано» (high) или «не выбрано» (low),
 * минус делает её резче. Кубическая Безье y(t) с опорами (1 − low)/3 и 1 − (1 − high)/3; монотонна для −1..1.
 */
export function easeHighLow(v: number, high = 0, low = 0): number {
  if (!high && !low) return v;
  const t = clamp01(v);
  const p1 = (1 - Math.max(-1, Math.min(1, low))) / 3;
  const p2 = 1 - (1 - Math.max(-1, Math.min(1, high))) / 3;
  const u = 1 - t;
  return 3 * u * u * t * p1 + 3 * u * t * t * p2 + t * t * t;
}

export type RangeSel = {
  start: number;
  end: number;
  offset?: number;
  amount?: number;
  shape?: RangeShape;
  /** 0..1, только square: ширина мягкого края в единицах. */
  smoothness?: number;
  easeHigh?: number;
  easeLow?: number;
};

/**
 * Выбор единицы с центром `c` (доля текста 0..1) при ширине единицы `unit` (1/n) — Range-селектор effectcraft
 * (`range_value`), только позиция единицы задана долей: так порядок «из центра» даёт парам одну позицию.
 */
export function rangeValue(r: RangeSel, c: number, unit: number): number {
  let s = Math.min(r.start, r.end);
  let e = Math.max(r.start, r.end);
  s += r.offset ?? 0;
  e += r.offset ?? 0;
  const shape = r.shape ?? "square";
  let v: number;
  if (shape === "square") {
    const w = clamp01(r.smoothness ?? 1) * unit;
    const edge = (d: number) => (w > 1e-12 ? clamp01(d / w + 0.5) : d >= 0 ? 1 : 0);
    v = e - s <= 1e-12 ? 0 : Math.min(edge(c - s), edge(e - c));
  } else if (e - s <= 1e-12) {
    v = shape === "rampUp" ? Number(c >= s) : shape === "rampDown" ? Number(c < s) : 0;
  } else {
    v = easeHighLow(shapeValue(shape, (c - s) / (e - s)), r.easeHigh ?? 0, r.easeLow ?? 0);
  }
  return v * (r.amount ?? 1);
}

/* ---------- порядок единиц ---------- */

/** Позиции единиц: c[i] — центр единицы i в долях текста после перестановки, unit — ширина одной позиции. */
export function unitPositions(n: number, order: UnitOrder = "forward", seed = 1): { c: number[]; unit: number } {
  const count = Math.max(1, n);
  if (order === "centerOut") {
    // Пары, равноудалённые от середины, идут вместе: позиций ceil(n/2).
    const m = Math.ceil(count / 2);
    const mid = (count - 1) / 2;
    return { c: Array.from({ length: count }, (_, i) => (Math.floor(Math.abs(i - mid)) + 0.5) / m), unit: 1 / m };
  }
  const rank = Array.from({ length: count }, (_, i) => i);
  if (order === "backward") rank.reverse();
  else if (order === "random") {
    // Перестановка Фишера — Йетса от зерна: rank[i] — место, которое займёт единица i.
    for (let i = count - 1; i > 0; i--) {
      const j = Math.floor(rand01(seed + 0x5eed, i) * (i + 1));
      [rank[i], rank[j]] = [rank[j], rank[i]];
    }
  }
  return { c: rank.map((r) => (r + 0.5) / count), unit: 1 / count };
}

/* ---------- аниматор целиком ---------- */

export type ResolvedAnimator = {
  unit: AnimUnit;
  order: UnitOrder;
  seed: number;
  overlap: number;
  ease: string;
  parts: AnimatorPart[];
};

const num = (v: unknown, fallback: number) => (typeof v === "number" && Number.isFinite(v) ? v : fallback);
const isOne = <T extends string>(v: unknown, list: readonly T[]): v is T => typeof v === "string" && (list as readonly string[]).includes(v);

/** Пресет + правки слоя → дорожки и общие настройки. */
export function resolveAnimator(spec: TextAnimatorSpec | null | undefined, seed = 1): ResolvedAnimator {
  const s = spec ?? {};
  const p = textAnimatorPreset(s.preset);
  const parts = (Array.isArray(s.parts) && s.parts.length ? s.parts : p.parts).slice(0, 4).map((x) => ({ ...x, props: { ...(x.props ?? {}) } }));
  if (parts.length) {
    const first = parts[0];
    if (s.props && typeof s.props === "object") first.props = { ...first.props, ...s.props };
    if (isOne(s.shape, RANGE_SHAPES)) first.shape = s.shape;
    if (typeof s.easeHigh === "number") first.easeHigh = s.easeHigh;
    if (typeof s.easeLow === "number") first.easeLow = s.easeLow;
    if (typeof s.smoothness === "number") first.smoothness = s.smoothness;
  }
  return {
    unit: isOne(s.unit, ANIM_UNITS) ? s.unit : p.unit,
    order: isOne(s.order, UNIT_ORDERS) ? s.order : p.order ?? "forward",
    seed: Math.round(num(s.seed, seed)),
    overlap: clamp01(num(s.overlap, p.overlap)),
    ease: typeof s.ease === "string" && s.ease ? s.ease : p.ease ?? "inOutSine",
    parts,
  };
}

/**
 * Выбор единицы дорожкой при ходе входа q (0 — начало, 1 — конец; выход — назад). Вход строится так, что в начале
 * рампа и квадрат выбирают всё (текст в значениях «откуда»), в конце — ничего; треугольник, круг и плавная форма —
 * «горб», который проходит по тексту (до и после него единицы на месте: акцент, а не появление).
 */
export function partSelection(part: AnimatorPart, q: number, c: number, unit: number, overlap: number): number {
  const amount = Math.max(-1, Math.min(1, num(part.amount, 1)));
  const [w0, w1] = Array.isArray(part.window) ? part.window : [0, 1];
  const qq = w1 - w0 > 1e-6 ? clamp01((q - w0) / (w1 - w0)) : q >= w1 ? 1 : 0;
  if (part.all) return (1 - qq) * amount;
  const width = Math.max(0, num(part.width, overlap));
  const shape = part.shape ?? "rampUp";
  if (shape === "square") {
    // Печать: начало диапазона идёт слева направо, конец — за текстом. Мягкий край — smoothness или overlap.
    const edge = Math.max(clamp01(num(part.smoothness, 1)) * unit, width);
    const start = -edge / 2 + qq * (1 + edge);
    const v = edge > 1e-9 ? clamp01((c - start) / edge + 0.5) : c >= start ? 1 : 0;
    return (qq >= 1 ? 0 : v) * amount;
  }
  const w = Math.max(1e-3, width);
  const offset = shape === "rampDown" ? 1 + (-w - 1) * qq : -w + (1 + w) * qq;
  return rangeValue({ start: 0, end: w, offset, shape, easeHigh: part.easeHigh, easeLow: part.easeLow }, c, unit) * amount;
}

/** Что делать с единицей текста: сдвиг, масштаб, поворот (градусы), прозрачность, размытие, разрядка после неё. */
export type UnitFx = { dx: number; dy: number; scale: number; rot: number; alpha: number; blur: number; tracking: number };

export const IDENTITY_FX: UnitFx = { dx: 0, dy: 0, scale: 1, rot: 0, alpha: 1, blur: 0, tracking: 0 };

/** Сложить дорожки: сдвиги, поворот, размытие и разрядка складываются, масштаб и прозрачность множатся. */
export function applyPart(fx: UnitFx, props: AnimProps, s: number): UnitFx {
  if (!s) return fx;
  return {
    dx: fx.dx + num(props.x, 0) * s,
    dy: fx.dy + num(props.y, 0) * s,
    scale: fx.scale * Math.max(0, 1 + (num(props.scale, 1) - 1) * s),
    rot: fx.rot + num(props.rotation, 0) * s,
    alpha: fx.alpha * clamp01(1 + (num(props.opacity, 1) - 1) * s),
    blur: Math.max(0, fx.blur + num(props.blur, 0) * s),
    tracking: fx.tracking + num(props.tracking, 0) * s,
  };
}

/**
 * Состояния всех `n` единиц при доле входа `fraction` (0 — ещё не началось, 1 — всё на месте). Чистая функция:
 * превью и рендер совпадают.
 */
export function animatorUnits(a: ResolvedAnimator, fraction: number, n: number): UnitFx[] {
  const q = clamp01(ease(a.ease, clamp01(fraction)));
  const { c, unit } = unitPositions(n, a.order, a.seed);
  return c.map((ci) => a.parts.reduce((fx, part) => applyPart(fx, part.props ?? {}, partSelection(part, q, ci, unit, a.overlap)), IDENTITY_FX));
}

/** Самые дальние значения свойств — запас холста под разлёт букв. */
export function animatorReach(a: ResolvedAnimator): { move: number; grow: number; blur: number; rot: number; tracking: number } {
  let move = 0, grow = 0, blur = 0, rot = 0, tracking = 0;
  for (const p of a.parts) {
    const pr = p.props ?? {};
    move = Math.max(move, Math.abs(num(pr.x, 0)), Math.abs(num(pr.y, 0)));
    grow = Math.max(grow, num(pr.scale, 1) - 1);
    blur = Math.max(blur, num(pr.blur, 0));
    rot = Math.max(rot, Math.abs(num(pr.rotation, 0)));
    tracking = Math.max(tracking, Math.abs(num(pr.tracking, 0)));
  }
  return { move, grow, blur, rot, tracking };
}
