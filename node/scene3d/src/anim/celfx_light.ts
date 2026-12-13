/**
 * Свет рисованных эффектов в 3D-сцене (``fx[i].light``) — чистая часть (покрыто node/scene3d/celfx.test.mjs):
 * сила и цвет точечного света в точке эффекта по фазам и мерцание «на двойках» (меняется раз в 2 кадра, от засева).
 *
 * - explosion: вспышка (белый, ярче всего) → инверсный кадр (жёлтый) → огонь (оранжевый) → дым (красный, гаснет);
 * - fire: разгорается вместе с огнём (life), горит оранжевым с мерцанием, гаснет к концу duration;
 * - остальные — только если ``light`` задан явно: сила по доле жизни рисунка (1 → 0), цвет — ``light.color``.
 *
 * По умолчанию сила — от размера эффекта (``scale``²): большой взрыв светит дальше. ``light: false`` — без света.
 */
import { rng } from "../timeline.ts";
import { fxDrawingAt, fxStart, smokeFrom, type CelFxSpec, type FxLightSpec } from "./celfx_shapes.ts";

export const LIGHT_DEFAULT_ON = new Set(["explosion", "fire"]);

export interface FxLightOpts { intensity: number; color: string | null; radius: number; decay: number; lift: number; offset: number[];
  flicker: number; spill: number; halo: number; shadow: boolean }

/** Свет эффекта с умолчаниями или null (выключен / у типа нет света по умолчанию). */
export function fxLightOpts(s: CelFxSpec): FxLightOpts | null {
  const L = s.light;
  if (L === false || (L === undefined && !LIGHT_DEFAULT_ON.has(s.type))) return null;
  const o: FxLightSpec = L && typeof L === "object" ? L : {};
  const sc = s.scale ?? 0.6;
  const k = s.type === "explosion" ? 7 : s.type === "fire" ? 4.5 : 3;
  const halo = o.halo === undefined ? (LIGHT_DEFAULT_ON.has(s.type) ? 1 : 0) : o.halo === true ? 1 : o.halo === false ? 0 : Math.max(0, o.halo);
  return { intensity: o.intensity ?? k * sc * sc, color: o.color ?? null, radius: o.radius ?? sc * 5, decay: o.decay ?? 1.6,
    lift: o.lift ?? 0.35, offset: o.offset || [0, 0, 0], flicker: o.flicker ?? (s.type === "explosion" ? 0.2 : 0.3), spill: o.spill ?? 0.12,
    halo, shadow: !!o.shadow };
}

/** Шум мерцания на двойках: одно значение на пару кадров (0..1), от засева эффекта. */
export function flickerAt(s: CelFxSpec, frame: number): number {
  const pair = Math.floor(frame / 2);
  return rng(((s.seed ?? 1) * 7919 + pair * 104729 + 71) >>> 0)();
}

const mixHex = (a: string, b: string, k: number) => {
  const p = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const A = p(a), B = p(b), q = Math.max(0, Math.min(1, k));
  return "#" + A.map((v, i) => Math.round(v + (B[i] - v) * q).toString(16).padStart(2, "0")).join("");
};

/**
 * Свет на t: ``k`` — доля пиковой силы (вспышка взрыва — больше 1), ``color`` — #rrggbb, ``phase`` — для журнала.
 * null — света нет (эффект не идёт или свет выключен).
 */
export function fxLightAt(s: CelFxSpec, t: number, fps = 30): { k: number; color: string; phase: string } | null {
  const o = fxLightOpts(s);
  if (!o) return null;
  const st = fxDrawingAt(s, t, fps);
  if (!st) return null;
  const frame = Math.floor((t - fxStart(s)) * fps + 1e-4);
  // fl ∈ [1 − flicker, 1]: мерцание только гасит (пик не превышает заданную силу).
  const fl = 1 - o.flicker * flickerAt(s, frame);
  let k: number, color: string, phase: string;
  if (s.type === "explosion") {
    const sm = smokeFrom(st.n);
    if (st.d === 0) [k, color, phase] = [2.2, "#fff6e0", "flash"];
    else if (st.d === 1) [k, color, phase] = [1.5, "#ffd27a", "inverse"];
    else if (st.d < sm) {
      const g = (st.d - 2) / Math.max(1, sm - 3);
      [k, color, phase] = [1.25 - 0.3 * g, mixHex("#ffa040", "#ff7a26", g), "fire"];
    } else {
      const v = (st.d - sm) / Math.max(1, st.n - 1 - sm);
      [k, color, phase] = [0.7 * (1 - v) ** 1.5, mixHex("#ff6a22", "#c8381a", v), "smoke"];
    }
    if (phase !== "flash") k *= fl;
  } else if (s.type === "fire") {
    const life = st.life ?? 1;
    // Цвет — со своим засевом (не тот же шум, что сила): ярче не значит всегда желтее.
    const f = flickerAt({ ...s, seed: (s.seed ?? 1) + 17 }, frame);
    [k, color, phase] = [life * fl, mixHex("#ff7f24", "#ffa845", f), life < 0.999 ? "grow" : "burn"];
  } else {
    [k, color, phase] = [(1 - st.u) * fl, "#ffe2b0", "fx"];
  }
  return { k: Math.max(0, k), color: o.color || color, phase };
}
