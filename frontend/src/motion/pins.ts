/**
 * Пины (Responsive Design – Position из FilmCraft docs/graphics.md, своими словами): край слоя следует за тем же
 * краем другого слоя с отступом. Плашка, приколотая к тексту всеми четырьмя краями, растёт вместе с текстом;
 * подпись, приколотая нижним краем, едет вниз, когда текст стал на строку длиннее.
 *
 * `pin: {to, edges?, pad?}` (types.ts LayerPin): `to` — id слоя-цели или роль `template.uid` в том же экземпляре
 * шаблона (id меняются при вставке и копировании, роль — нет). Рамка цели — её раскладка: база x/y и scale,
 * без ключей, входа и петель (иначе плашка «дышала» бы вместе с поп-входом текста), размер — измеренный движком
 * (текст — по шрифту, переносам и подложке). По оси, где приколоты оба края, плашка (shape) меняет ширину/высоту,
 * остальные слои встают посередине; где один край — слой сдвигается своим краем к краю цели. Свои ключи x/y
 * приколотого слоя сдвигаются на ту же величину — движение остаётся, только от новой точки.
 *
 * Пины считаются на каждом кадре (`resolvePins` в drawFrame), в превью и рендере одинаково, кэш — по объектам слоёв
 * и измеренной рамке. Цепочки (плашка к подписи, подпись к тексту) разрешаются по зависимостям, циклы пропускаются.
 */
import type { KeyPoint, Layer, LayerPin } from "./types";

/** Рамка в опорных px кадра: центр и размер (с учётом scale). */
export type PinBox = { cx: number; cy: number; w: number; h: number };

/** Размер слоя в опорных px без scale (измеряет движок), null — не измерить. */
export type PinMeasure = (layer: Layer) => { w: number; h: number } | null;

const EDGES = ["left", "top", "right", "bottom"] as const;
const cache = new WeakMap<Layer, { sig: string; out: Layer }>();

const finite = (v: unknown, d: number) => (typeof v === "number" && Number.isFinite(v) ? v : d);

export function hasPins(layers: readonly Layer[]): boolean {
  return layers.some((l) => l.pin && typeof l.pin.to === "string" && l.pin.to);
}

/** Слой-цель пина: по id, иначе по роли шаблона в том же экземпляре. */
export function pinTarget(layers: readonly Layer[], layer: Layer): Layer | null {
  const to = layer.pin?.to;
  if (!to) return null;
  const byId = layers.find((l) => l.id === to && l !== layer);
  if (byId) return byId;
  const inst = layer.template?.inst;
  if (!inst) return null;
  return layers.find((l) => l !== layer && l.template?.inst === inst && l.template?.uid === to) ?? null;
}

/** Рамка раскладки слоя (опорн. px): база x/y, размер × scale. */
export function layoutBox(layer: Layer, size: { w: number; h: number }, ref: { w: number; h: number }): PinBox {
  const k = Math.abs(finite(layer.scale, 1));
  return { cx: finite(layer.x, 0.5) * ref.w, cy: finite(layer.y, 0.5) * ref.h, w: size.w * k, h: size.h * k };
}

/**
 * Пин одного слоя к рамке цели `T`: новая база x/y, для плашки — новые props.w/h. Слой не плашка — свой размер
 * `own` (опорн. px без scale) нужен, чтобы приложить край.
 */
export function applyPin(layer: Layer, pin: LayerPin, T: PinBox, own: { w: number; h: number } | null, ref: { w: number; h: number }): Layer {
  const edges = new Set(pin.edges?.length ? pin.edges.filter((e) => (EDGES as readonly string[]).includes(e)) : EDGES);
  const pad = Array.isArray(pin.pad) ? pin.pad.map((v) => finite(v, 0)) : [0, 0, 0, 0];
  const [pl, pt, pr, pb] = [pad[0] ?? 0, pad[1] ?? 0, pad[2] ?? 0, pad[3] ?? 0];
  const k = Math.abs(finite(layer.scale, 1)) || 1;
  const isShape = layer.type === "shape";
  const props = (layer.props ?? {}) as Record<string, unknown>;
  const ownW = isShape ? finite(props.w, 200) : own?.w ?? 0;
  const ownH = isShape ? finite(props.h, 200) : own?.h ?? 0;
  const L = T.cx - T.w / 2 - pl;
  const R = T.cx + T.w / 2 + pr;
  const Tp = T.cy - T.h / 2 - pt;
  const B = T.cy + T.h / 2 + pb;
  let cx = finite(layer.x, 0.5) * ref.w;
  let cy = finite(layer.y, 0.5) * ref.h;
  let w = ownW;
  let h = ownH;
  const axis = (lo: boolean, hi: boolean, a: number, b: number, cur: number, size: number): [number, number] => {
    if (lo && hi) return [(a + b) / 2, isShape ? Math.max(1, (b - a) / k) : size];
    if (lo) return [a + (size * k) / 2, size];
    if (hi) return [b - (size * k) / 2, size];
    return [cur, size];
  };
  [cx, w] = axis(edges.has("left"), edges.has("right"), L, R, cx, ownW);
  [cy, h] = axis(edges.has("top"), edges.has("bottom"), Tp, B, cy, ownH);
  const nx = Math.round((cx / ref.w) * 10000) / 10000;
  const ny = Math.round((cy / ref.h) * 10000) / 10000;
  const dx = nx - finite(layer.x, 0.5);
  const dy = ny - finite(layer.y, 0.5);
  const shift = (pts: KeyPoint[] | undefined, d: number) => (pts && Math.abs(d) > 1e-9 ? pts.map((p) => ({ ...p, v: p.v + d })) : pts);
  const keys = layer.keys && (Math.abs(dx) > 1e-9 || Math.abs(dy) > 1e-9)
    ? { ...layer.keys, ...(layer.keys.x ? { x: shift(layer.keys.x, dx) } : {}), ...(layer.keys.y ? { y: shift(layer.keys.y, dy) } : {}) }
    : layer.keys;
  const out = { ...layer, x: nx, y: ny, ...(keys ? { keys } : {}) } as Layer;
  if (isShape && (Math.round(w) !== Math.round(ownW) || Math.round(h) !== Math.round(ownH))) {
    (out as { props: unknown }).props = { ...props, w: Math.round(w * 10) / 10, h: Math.round(h * 10) / 10 };
  }
  return out;
}

/**
 * Все пины кадра: новые объекты только у приколотых слоев (остальные — те же), порядок — прежний. Нет пинов —
 * тот же массив. `measure` — размер слоя движком (render.ts: рендерер слоя на холсте кадра).
 */
export function resolvePins(layers: Layer[], measure: PinMeasure, ref: { w: number; h: number }): Layer[] {
  if (!hasPins(layers)) return layers;
  const done = new Map<string, Layer>();
  const visiting = new Set<string>();
  const resolve = (layer: Layer): Layer => {
    const hit = done.get(layer.id);
    if (hit) return hit;
    if (!layer.pin || visiting.has(layer.id)) return layer;
    const target0 = pinTarget(layers, layer);
    if (!target0) return layer;
    visiting.add(layer.id);
    const target = resolve(target0);
    visiting.delete(layer.id);
    const tSize = measure(target);
    if (!tSize) return layer;
    const T = layoutBox(target, tSize, ref);
    const own = layer.type === "shape" ? null : measure(layer);
    const sig = [T.cx, T.cy, T.w, T.h, own?.w ?? 0, own?.h ?? 0, ref.w, ref.h].map((v) => v.toFixed(2)).join(",");
    const c = cache.get(layer);
    const out = c && c.sig === sig ? c.out : applyPin(layer, layer.pin, T, own, ref);
    cache.set(layer, { sig, out });
    done.set(layer.id, out);
    return out;
  };
  let changed = false;
  const result = layers.map((l) => {
    const r = l.pin ? resolve(l) : l;
    if (r !== l) changed = true;
    return r;
  });
  return changed ? result : layers;
}
