/**
 * Камера по планам: ключ камеры `frameOn` — «план на слой». Идея — bang-motion (MIT, docs/NOTICE-motion.md),
 * код и модель свои: ключи камеры остаются обычными ключами, движок раскрывает план в них.
 *
 * Ключ `{t, frameOn: "id", fill | shot, move?, push?, textAfterArrival?}` значит:
 *  1. смена плана — с `t` за `move` с (0.75) камера переезжает кривой inOutCubic (GSAP power2.inOut) так, что
 *     рамка слоя `frameOn` в момент прибытия занимает `fill` кадра по своей «тесной» стороне
 *     (zoom = fill / max(w/W, h/H)); пресеты: общий 0.35, средний 0.6, крупный 0.9, деталь 1.4;
 *  2. медленный наезд внутри плана — от прибытия до следующего ключа (или конца клипа) zoom растёт в `push` раз
 *     (1.06) синусом inOutSine;
 *  3. центр всегда зажат так, что край мира (кадра основы) не попадает в кадр: x ∈ [0.5/zoom, 1 − 0.5/zoom];
 *  4. `textAfterArrival` — тексты, что начинаются на переезде (или из списка `texts`), входят после прибытия.
 *
 * Раскрытие — чистая функция ключей, слоёв и размера кадра: `resolveShots` зовут превью (composeFrame,
 * выбор слоя мышью) и компоновщик (makePainter) — кадр в кадр одинаково. Камера двигает основу и слои
 * `followCamera`: план на слой без followCamera наезжает на место, где слой стоит на основе.
 */
import { animDuration, DEFAULT_IN_DURATION, DEFAULT_OUT_DURATION } from "./animate";
import { cameraAt } from "./camera";
import { clamp } from "./easing";
import { layerBox, type FrameData } from "./render";
import type { CameraKey, Composition, Ctx2D, Easing, Layer, RenderEnv, ShotSize } from "./types";

/** Доля кадра, которую слой занимает по тесной стороне, у пресетов крупности. */
export const SHOT_FILL: Record<ShotSize, number> = { wide: 0.35, medium: 0.6, close: 0.9, extreme_close: 1.4 };
export const SHOT_SIZES = Object.keys(SHOT_FILL) as ShotSize[];
export const SHOT_LABELS: Record<ShotSize, string> = { wide: "Общий", medium: "Средний", close: "Крупный", extreme_close: "Деталь" };
export const SHOT_FILL_RANGE: [number, number] = [0.1, 2];
/** Смена плана: длина переезда (0.6–0.9 с — «оператор», 0 — склейка) и кривая (GSAP power2.inOut). */
export const SHOT_MOVE_SEC = 0.75;
export const SHOT_MOVE_RANGE: [number, number] = [0, 2];
export const SHOT_MOVE_EASE: Easing = "inOutCubic";
/** Медленный наезд внутри плана: во сколько раз за план (1.04–1.08) и кривая (GSAP sine.inOut). */
export const SHOT_PUSH = 1.06;
export const SHOT_PUSH_RANGE: [number, number] = [1, 1.15];
export const SHOT_PUSH_EASE: Easing = "inOutSine";
/** Последний план без конца клипа: столько длится наезд. */
const LAST_SHOT_SEC = 3;
/** Тексты, начавшиеся чуть раньше смены плана, тоже ждут камеру. */
const TEXT_SLACK = 0.05;
/** Тексту после прибытия остаётся хотя бы столько, с. */
const TEXT_MIN_LEFT = 0.2;

export type ShotBox = { cx: number; cy: number; w: number; h: number };
export type ShotView = { zoom: number; x: number; y: number };

export function isShotKey(k: CameraKey | null | undefined): boolean {
  return !!k && typeof k.frameOn === "string" && k.frameOn.length > 0;
}

export function hasShots(keys: CameraKey[] | null | undefined): boolean {
  return !!keys && keys.some(isShotKey);
}

const num = (v: unknown, def: number, lo: number, hi: number): number => {
  const n = Number(v);
  return v !== null && v !== undefined && Number.isFinite(n) ? clamp(n, lo, hi) : def;
};

/** Доля кадра плана: `fill`, иначе пресет `shot`, иначе средний. */
export function shotFill(k: Pick<CameraKey, "fill" | "shot">): number {
  if (k.fill !== undefined && k.fill !== null && Number.isFinite(Number(k.fill))) return clamp(Number(k.fill), ...SHOT_FILL_RANGE);
  return SHOT_FILL[k.shot as ShotSize] ?? SHOT_FILL.medium;
}

/** Центр окна, зажатый так, чтобы край мира (кадра основы) не показался при этом зуме. */
export function clampCenter(c: number, zoom: number): number {
  const half = 0.5 / Math.max(1, zoom);
  return clamp(c, half, 1 - half);
}

/**
 * Окно камеры на рамку `box` (px кадра W×H): тесная сторона рамки занимает `fill` кадра, зум 1..4,
 * центр — центр рамки, зажатый в мир. `zoomMul` — доприближение (медленный наезд плана).
 */
export function frameOnView(box: ShotBox, fill: number, W: number, H: number, zoomMul = 1): ShotView {
  const rel = Math.max(box.w / Math.max(1, W), box.h / Math.max(1, H), 1e-4);
  const zoom = clamp((fill / rel) * zoomMul, 1, 4);
  return { zoom, x: clampCenter(box.cx / W, zoom), y: clampCenter(box.cy / H, zoom) };
}

/** Описанный прямоугольник повёрнутой рамки слоя. */
function axisBox(b: { cx: number; cy: number; w: number; h: number; rotation: number }): ShotBox {
  const a = (b.rotation * Math.PI) / 180;
  const c = Math.abs(Math.cos(a));
  const s = Math.abs(Math.sin(a));
  return { cx: b.cx, cy: b.cy, w: b.w * c + b.h * s, h: b.w * s + b.h * c };
}

/** Момент, когда рамку слоя честно мерить: не раньше конца входа и не позже начала выхода. */
export function measureTime(layer: Layer, t: number): number {
  const dur = Math.max(0, layer.end - layer.start);
  const lo = layer.start + animDuration(layer.in, dur, DEFAULT_IN_DURATION);
  const hi = Math.max(lo, layer.end - animDuration(layer.out, dur, DEFAULT_OUT_DURATION) - 1e-3);
  return clamp(t, Math.min(lo, layer.end - 1e-3), hi);
}

export type BoxOf = (id: string, t: number) => ShotBox | null;

/** Мерка рамок слоёв на холсте: та же `layerBox`, что у рамки выделения (без камеры — в координатах мира). */
export function layerBoxOf(ctx: Ctx2D, layers: Layer[], env: RenderEnv, data?: FrameData): BoxOf {
  const byId = new Map(layers.map((l) => [l.id, l]));
  return (id, t) => {
    const layer = byId.get(id);
    if (!layer || layer.hidden) return null;
    const b = layerBox(ctx, layer, measureTime(layer, t), env, data);
    return b && b.w > 0 && b.h > 0 ? axisBox(b) : null;
  };
}

export type ShotSpan = { key: CameraKey; t: number; arrive: number; end: number; view: ShotView | null };

function sorted(keys: CameraKey[]): CameraKey[] {
  return [...keys].filter((k) => k && Number.isFinite(Number(k.t))).sort((a, b) => a.t - b.t);
}

/** Чистый ключ без полей плана (то, что понимает camera.ts). */
function plain(k: CameraKey): CameraKey {
  const { frameOn: _f, fill: _fi, shot: _s, move: _m, push: _p, textAfterArrival: _ta, texts: _tx, ...rest } = k;
  return rest;
}

/**
 * Раскрыть планы в обычные ключи камеры. На смене плана — ключ «откуда» (состояние камеры в `t`, кривая
 * переезда), ключ прибытия (рамка слоя, кривая наезда) и, если следом план или конец клипа, ключ конца
 * медленного наезда. Слой не найден или не виден — ключ остаётся как есть (его zoom/x/y).
 */
export function expandShots(
  keys: CameraKey[] | null | undefined,
  boxOf: BoxOf,
  W: number,
  H: number,
  duration?: number,
): { camera: CameraKey[]; spans: ShotSpan[] } {
  if (!keys?.length || !hasShots(keys)) return { camera: keys ? [...keys] : [], spans: [] };
  const ks = sorted(keys);
  const out: CameraKey[] = [];
  const spans: ShotSpan[] = [];
  for (let i = 0; i < ks.length; i++) {
    const k = ks[i];
    const next = ks[i + 1];
    if (!isShotKey(k)) {
      if (!(out.length && Math.abs(out[out.length - 1].t - k.t) < 1e-6)) out.push(plain(k));
      else out[out.length - 1] = plain(k);
      continue;
    }
    const t = k.t;
    // Первый план с начала клипа — камера уже стоит на нём (переезжать неоткуда).
    let move = num(k.move, SHOT_MOVE_SEC, ...SHOT_MOVE_RANGE);
    if (!out.length && t <= 0.05) move = 0;
    let arrive = t + move;
    if (next && next.t < arrive) arrive = next.t;
    const box = boxOf(String(k.frameOn), arrive);
    if (!box) {
      out.push(plain(k));
      spans.push({ key: k, t, arrive: t, end: next?.t ?? t, view: null });
      continue;
    }
    const fill = shotFill(k);
    const view = frameOnView(box, fill, W, H);
    const extra = k.motionBlur !== undefined ? { motionBlur: k.motionBlur } : {};
    if (arrive > t + 1e-6) {
      // «Откуда»: где камера в момент смены (конец наезда прошлого плана, обычный ключ, покой).
      const last = out[out.length - 1];
      if (last && Math.abs(last.t - t) < 1e-6) out[out.length - 1] = { ...last, ease: k.ease ?? SHOT_MOVE_EASE, ...extra };
      else {
        const from = cameraAt(out, t);
        out.push({ t, zoom: from.zoom, x: from.x, y: from.y, ease: k.ease ?? SHOT_MOVE_EASE, ...extra });
      }
    }
    const push = num(k.push, SHOT_PUSH, ...SHOT_PUSH_RANGE);
    out.push({ t: arrive, zoom: view.zoom, x: view.x, y: view.y, ease: SHOT_PUSH_EASE, ...extra });
    const end = next ? next.t : Math.max(arrive + 0.5, duration && duration > 0 ? duration : arrive + LAST_SHOT_SEC);
    // Медленный наезд: к следующему плану (или концу клипа); обычный ключ следом — камера идёт к нему сама.
    if (push > 1 + 1e-6 && end > arrive + 0.05 && (!next || isShotKey(next))) {
      const pv = frameOnView(box, fill, W, H, push);
      out.push({ t: end, zoom: pv.zoom, x: pv.x, y: pv.y });
    }
    spans.push({ key: k, t, arrive, end, view });
  }
  return { camera: out, spans };
}

/**
 * Тексты плана с `textAfterArrival` входят после прибытия камеры: начало слоя — на прибытии (ключи слоя — в
 * его времени, едут вместе с входом). Явный `texts` — эти слои; нет — тексты, что начинаются на переезде.
 */
export function delayTextsAfterArrival(layers: Layer[], spans: ShotSpan[]): Layer[] {
  const rules = spans.filter((s) => s.key.textAfterArrival && s.arrive > s.t + 1e-6);
  if (!rules.length) return layers;
  let changed = false;
  const out = layers.map((l) => {
    for (const s of rules) {
      const listed = Array.isArray(s.key.texts) && s.key.texts.length ? s.key.texts.includes(l.id) : null;
      const bound = listed ?? (l.type === "text" && l.start >= s.t - TEXT_SLACK && l.start < s.arrive - 1e-6);
      if (!bound) continue;
      const start = Math.min(s.arrive, l.end - TEXT_MIN_LEFT);
      if (start > l.start + 1e-6) {
        changed = true;
        return { ...l, start: Number(start.toFixed(4)) } as Layer;
      }
    }
    return l;
  });
  return changed ? out : layers;
}

type ShotComp = Pick<Composition, "layers"> & Partial<Pick<Composition, "camera" | "duration">> & FrameData;

const cache = new WeakMap<object, { layers: Layer[]; W: number; H: number; dur: number; out: { camera: CameraKey[]; layers: Layer[] } }>();

/**
 * Композиция с раскрытыми планами: `camera` — обычные ключи, `layers` — с задержанными текстами. Без
 * планов — та же композиция. Кэш по массивам ключей и слоёв: превью зовёт на каждом кадре.
 */
export function resolveShots<T extends ShotComp>(comp: T, ctx: Ctx2D | null | undefined, env: RenderEnv): T {
  const keys = comp.camera;
  if (!ctx || !keys?.length || !hasShots(keys)) return comp;
  const W = env.width;
  const H = env.height;
  const dur = Number(comp.duration) || 0;
  const hit = cache.get(keys);
  if (hit && hit.layers === comp.layers && hit.W === W && hit.H === H && hit.dur === dur) {
    return { ...comp, camera: hit.out.camera, layers: hit.out.layers } as T;
  }
  const data: FrameData = { words: comp.words, chat: comp.chat, voice: comp.voice, levels: comp.levels };
  const { camera, spans } = expandShots(keys, layerBoxOf(ctx, comp.layers || [], env, data), W, H, dur);
  const layers = delayTextsAfterArrival(comp.layers || [], spans);
  cache.set(keys, { layers: comp.layers, W, H, dur, out: { camera, layers } });
  return { ...comp, camera, layers } as T;
}

/** Только ключи камеры с раскрытыми планами (рамка выделения в редакторе). */
export function resolveShotCamera(comp: ShotComp, ctx: Ctx2D | null | undefined, env: RenderEnv): CameraKey[] | undefined {
  return resolveShots(comp, ctx, env).camera;
}
