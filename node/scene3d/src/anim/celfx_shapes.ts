/**
 * Рисованные 2D-эффекты поверх 3D (cel FX) — чистая часть без three.js и DOM (покрыто node/scene3d/celfx.test.mjs):
 * расписание «рисунков» по кадрам (на двойках/тройках, холд ключевого рисунка) и сами рисунки — фигуры в
 * нормированных координатах (x ∈ [−1, 1] по ширине, y вверх, единица — полширины), которые celfx.ts рисует на холст.
 *
 * Рисунок — слои: ``blobs`` (облако кругов с жёсткой cel-тенью: тень-полумесяц, свет, блик; обводка — только по
 * внешнему контуру объединения) и ``poly`` (многоугольники: заливка + обводка). Каждый рисунок — свой засев
 * (seed × 97 + номер рисунка): от рисунка к рисунку линия «кипит», как у нарисованного от руки.
 *
 * Типы: impact (звезда удара), speedlines (radial — фокус-линии на весь кадр, parallel — полосы вдоль движения),
 * dust (пыль от касания земли), swirl (вихрь), sparkle (искры), smoke_ring (кольцо дыма по земле),
 * explosion (вспышка → инверсный кадр → огненные шары с cel-тенью и обводкой → дым); зацикленные (celfx_fire.ts):
 * fire (горящий огонь), smoke_column (столб дыма). Свет эффекта в 3D-сцене (``light``) — celfx_light.ts.
 */
import { rng } from "../timeline.ts";
import { FIRE_ASPECT, FIRE_BASE, SMOKE_ASPECT, SMOKE_BASE, fireDrawing, loopDrawingAt, smokeColumnDrawing } from "./celfx_fire.ts";

export const CEL_FX_TYPES = ["impact", "speedlines", "dust", "swirl", "sparkle", "smoke_ring", "explosion", "fire", "smoke_column"] as const;
export type CelFxType = (typeof CEL_FX_TYPES)[number];

export interface CelColors { fill?: string; light?: string; shade?: string; ink?: string; rim?: string; core?: string }

export interface CelFxSpec {
  type: CelFxType;
  /** Начало (с). ``at`` — то же (число); массивом ``at`` — точка мира, как у ударов слоя. */
  t?: number;
  at?: number | number[];
  /** Где: точка мира, или герой + кость (+ смещение [x, y, z] в мире). */
  pos?: number[];
  char?: string;
  bone?: string;
  offset?: number[];
  /** Ширина рисунка (м); у фокус-линий — внутренний радиус чистого круга (доля полширины кадра). */
  scale?: number;
  /** Шаг рисунков: «на двойках» (2), «на тройках» (3); кадры — при fps слоя. */
  on?: number;
  /** Сколько рисунков (по умолчанию — свой у типа) и холд ключевого рисунка (кадры). */
  drawings?: number;
  hold?: number;
  /** speedlines: radial (фокус-линии на весь кадр) | parallel (полосы); направление полос [x, y] на экране. */
  mode?: "radial" | "parallel";
  dir?: number[];
  /** Сколько линий / частиц (множитель густоты). */
  density?: number;
  /** Цвета: заливка, свет, тень, обводка (у взрыва ещё rim — кайма огня, core — ядро). */
  colors?: CelColors;
  /** Тряска камеры (м), вспышка 0..1 — в камеру движка, как у ударов слоя. */
  shake?: number;
  flash?: number;
  /** Идёт за костью героя (по умолчанию — да у impact/sparkle/swirl, нет у наземных). */
  follow?: boolean;
  /** Рисовать поверх всего (по умолчанию — impact/sparkle/speedlines); иначе герои и вещи могут закрывать. */
  onTop?: boolean;
  seed?: number;
  /** Откуда эффект: «spec» — из сцены, «auto» — слой сам поставил по событию (приземление, удар, рывок). */
  source?: string;
  /** fire: сколько кустов пламени (1..6, по умолчанию 4 × density). */
  clumps?: number;
  /** Зацикленные (fire, smoke_column): сколько горит (с; без — до конца сцены), разгорание и угасание (с). */
  duration?: number;
  loop?: boolean;
  grow?: number;
  fade?: number;
  /** Где: на объекте сцены (id) — точка объекта на текущем t (+ offset). */
  obj?: string;
  /** Свет эффекта в 3D-сцене (celfx_light.ts): по умолчанию у explosion и fire; false — выкл. */
  light?: boolean | FxLightSpec;
}

export interface FxLightSpec {
  /** Пиковая сила (по умолчанию от scale: взрыв ярче огня), цвет (иначе — по фазам эффекта), радиус (м), затухание. */
  intensity?: number;
  color?: string;
  radius?: number;
  decay?: number;
  /** Подъём точки света над основанием (доля высоты рисунка, по умолчанию 0.35) и сдвиг [x, y, z]. */
  lift?: number;
  offset?: number[];
  /** Мерцание 0..1 (на двойках; по умолчанию 0.3 у огня, 0.2 у взрыва). */
  flicker?: number;
  /** Тёплая подсветка всей сцены (ambient) — доля силы, 0 — выкл. */
  spill?: number;
  /** Ореол-спрайт (без bloom): true / множитель размера / false. */
  halo?: boolean | number;
  /** Тени от света эффекта: по умолчанию нет; тень даёт только первый свет с shadow, карта 256² (celfx.ts FX_SHADOW_MAP). */
  shadow?: boolean;
}

export interface Blob { x: number; y: number; r: number }
export interface Layer {
  kind: "blobs" | "poly";
  blobs?: Blob[];
  polys?: number[][][];
  fill: string;
  light?: string;
  shade?: string;
  ink?: string;
  /** Толщина обводки (в единицах рисунка). */
  inkW?: number;
  /** Свет падает отсюда (единичный [x, y]) — тень-полумесяц с другой стороны. */
  lightDir?: number[];
}
export interface Drawing { layers: Layer[] }

/** Пропорции рисунка (ширина / высота) и точка привязки по y (нормированная): наземные стоят низом на земле. */
export const FX_FRAME: Record<CelFxType, { aspect: number; anchorY: number; drawings: number; peak: number; hold: number; onTop: boolean; follow: boolean; screen?: boolean; loop?: boolean }> = {
  impact: { aspect: 1, anchorY: 0, drawings: 6, peak: 1, hold: 2, onTop: true, follow: true },
  speedlines: { aspect: 1, anchorY: 0, drawings: 8, peak: 0, hold: 0, onTop: true, follow: true, screen: true },
  dust: { aspect: 2, anchorY: -0.42, drawings: 8, peak: 1, hold: 1, onTop: false, follow: false },
  swirl: { aspect: 1, anchorY: -0.15, drawings: 10, peak: 3, hold: 0, onTop: false, follow: true },
  sparkle: { aspect: 1, anchorY: 0, drawings: 8, peak: 2, hold: 0, onTop: true, follow: true },
  smoke_ring: { aspect: 2.2, anchorY: -0.1, drawings: 9, peak: 2, hold: 0, onTop: false, follow: false },
  explosion: { aspect: 1, anchorY: -0.9, drawings: 16, peak: 2, hold: 2, onTop: false, follow: false },
  fire: { aspect: FIRE_ASPECT, anchorY: FIRE_BASE, drawings: 8, peak: 0, hold: 2, onTop: false, follow: true, loop: true },
  smoke_column: { aspect: SMOKE_ASPECT, anchorY: SMOKE_BASE, drawings: 12, peak: 0, hold: 0, onTop: false, follow: true, loop: true },
};

const DEFAULT_ON = 2;

export function fxStart(s: CelFxSpec): number {
  return typeof s.at === "number" ? s.at : (s.t ?? 0);
}

/** Длительности рисунков в кадрах: шаг on, ключевой — с холдом; дым взрыва — на шаг медленнее (on + 1). */
export function fxSchedule(s: CelFxSpec): number[] {
  const f = FX_FRAME[s.type];
  if (!f || f.loop) return [];
  const on = Math.max(1, Math.round(s.on ?? DEFAULT_ON));
  const n = Math.max(2, Math.round(s.drawings ?? f.drawings));
  const hold = Math.max(0, Math.round(s.hold ?? f.hold));
  const out: number[] = [];
  for (let d = 0; d < n; d++) {
    let k = on;
    if (d === Math.min(f.peak, n - 1)) k += hold;
    if (s.type === "explosion" && d >= smokeFrom(n)) k += 1;
    out.push(k);
  }
  return out;
}

export function fxFrames(s: CelFxSpec): number {
  return fxSchedule(s).reduce((a, b) => a + b, 0);
}

/**
 * Какой рисунок на t (или null — эффекта нет): номер, всего, доля жизни u ∈ [0, 1]. У зацикленных (fire,
 * smoke_column) ещё ``step`` — сквозной номер шага (смена рисунка) и ``life`` — сила огня 0..1; u = life.
 */
export function fxDrawingAt(s: CelFxSpec, t: number, fps = 30): { d: number; n: number; u: number; frame: number; step?: number; life?: number } | null {
  if (FX_FRAME[s.type]?.loop) return loopDrawingAt(s, fxStart(s), t, fps, FX_FRAME[s.type].drawings);
  const frame = Math.floor((t - fxStart(s)) * fps + 1e-4);
  if (frame < 0) return null;
  const sch = fxSchedule(s);
  let acc = 0;
  for (let d = 0; d < sch.length; d++) {
    acc += sch[d];
    if (frame < acc) return { d, n: sch.length, u: sch.length > 1 ? d / (sch.length - 1) : 1, frame };
  }
  return null;
}

// --------------------------------------------------------------------------- помощники формы

const TAU = Math.PI * 2;
const clamp01 = (x: number) => Math.max(0, Math.min(1, x));
const easeOut = (x: number) => 1 - (1 - clamp01(x)) ** 2;
const smooth = (a: number, b: number, x: number) => {
  const k = clamp01((x - a) / (b - a));
  return k * k * (3 - 2 * k);
};

function rot(p: number[], a: number): number[] {
  const c = Math.cos(a), s = Math.sin(a);
  return [p[0] * c - p[1] * s, p[0] * s + p[1] * c];
}

/** Звезда с неровными лучами: n лучей, радиусы впадин/концов с разбросом. */
export function starPoly(cx: number, cy: number, n: number, rIn: number, rOut: number, r: () => number, jitter = 0.35, a0 = 0): number[][] {
  const out: number[][] = [];
  for (let i = 0; i < n * 2; i++) {
    const a = a0 + (i / (n * 2)) * TAU + (r() - 0.5) * (Math.PI / n) * 0.5;
    const R = i % 2 ? rIn * (1 - jitter * 0.4 + r() * jitter * 0.8) : rOut * (1 - jitter + r() * jitter);
    out.push([cx + Math.cos(a) * R, cy + Math.sin(a) * R]);
  }
  return out;
}

/** Клин от радиуса r0 (остриё) наружу до r1 (основание полушириной w рад). */
function wedge(cx: number, cy: number, a: number, r0: number, r1: number, w: number): number[][] {
  return [[cx + Math.cos(a) * r0, cy + Math.sin(a) * r0], [cx + Math.cos(a - w) * r1, cy + Math.sin(a - w) * r1],
    [cx + Math.cos(a + w) * r1, cy + Math.sin(a + w) * r1]];
}

/**
 * Мазок кистью вдоль средней линии: ширина w·sin(πu)^p (острые концы), наружный край — рваные зубцы (jag — доля
 * ширины). Возвращает многоугольник.
 */
export function taperStroke(path: number[][], w: number, r: () => number, jag = 0.6, p = 0.8, side = 1): number[][] {
  const n = path.length;
  const left: number[][] = [], right: number[][] = [];
  for (let i = 0; i < n; i++) {
    const a = path[Math.max(0, i - 1)], b = path[Math.min(n - 1, i + 1)];
    let tx = b[0] - a[0], ty = b[1] - a[1];
    const l = Math.hypot(tx, ty) || 1;
    tx /= l;
    ty /= l;
    const nx = -ty * side, ny = tx * side;
    const u = n > 1 ? i / (n - 1) : 0.5;
    const ww = w * Math.sin(Math.PI * u) ** p;
    const spike = i % 2 === 1 ? 1 + jag * (0.4 + r() * 0.9) : 1 - jag * 0.25 * r();
    left.push([path[i][0] + nx * ww * spike, path[i][1] + ny * ww * spike]);
    right.push([path[i][0] - nx * ww * 0.55, path[i][1] - ny * ww * 0.55]);
  }
  return left.concat(right.reverse());
}

function lens(cx: number, cy: number, len: number, w: number, a: number): number[][] {
  const pts = [[-len / 2, 0], [-len * 0.1, w], [len / 2, 0], [-len * 0.1, -w]];
  return pts.map((p) => {
    const q = rot(p, a);
    return [cx + q[0], cy + q[1]];
  });
}

const INK = "#16111a";

function col(s: CelFxSpec, def: Required<Pick<CelColors, "fill" | "light" | "shade" | "ink">> & CelColors): Required<CelColors> {
  return { rim: def.rim || def.shade, core: def.core || def.light, ...def, ...(s.colors || {}) } as Required<CelColors>;
}

// --------------------------------------------------------------------------- рисунки по типам

function impact(s: CelFxSpec, d: number, n: number, r: () => number): Drawing {
  const c = col(s, { fill: "#ffffff", light: "#ffffff", shade: "#ffe14d", ink: INK, core: "#ffd23f" });
  const a0 = r() * TAU;
  if (d === 0) {
    // Кадр удара: тёмный силуэт-звезда с белой серединой (инверсия, «impact frame»).
    return { layers: [
      { kind: "poly", polys: [starPoly(0, 0, 9, 0.3, 0.92, r, 0.45, a0)], fill: c.ink },
      { kind: "poly", polys: [starPoly(0, 0, 7, 0.12, 0.42, r, 0.3, a0 + 0.3)], fill: c.fill },
    ] };
  }
  if (d <= 2) {
    const k = d === 1 ? 1 : 1.04;
    const rays: number[][][] = [];
    for (let i = 0; i < 9; i++) rays.push(wedge(0, 0, a0 + (i / 9) * TAU + r() * 0.3, 0.68 * k, 0.92 * k, 0.05 + r() * 0.03));
    const layers: Layer[] = [
      { kind: "poly", polys: rays, fill: c.fill, ink: c.ink, inkW: 0.025 },
      { kind: "poly", polys: [starPoly(0, 0, 11, 0.3 * k, 0.78 * k, r, 0.4, a0)], fill: c.fill, ink: c.ink, inkW: 0.035 },
      { kind: "poly", polys: [starPoly(0, 0, 8, 0.14 * k, 0.42 * k, r, 0.35, a0 + 0.2)], fill: c.core },
    ];
    if (d === 2) layers.push({ kind: "blobs", blobs: [{ x: 0, y: 0, r: 0.12 }], fill: c.fill });
    return { layers };
  }
  // Осколки: звезда разлетается клиньями наружу и мельчает.
  const u = (d - 3) / Math.max(1, n - 4);
  const shards: number[][][] = [];
  const m = 7;
  for (let i = 0; i < m; i++) {
    const a = a0 + (i / m) * TAU + r() * 0.4;
    const R = 0.4 + 0.35 * u + r() * 0.08;
    const L = (0.3 - 0.2 * u) * (0.7 + r() * 0.6);
    const w = (0.09 - 0.06 * u) * (0.7 + r() * 0.5);
    const cx = Math.cos(a) * R, cy = Math.sin(a) * R;
    shards.push([[cx + Math.cos(a) * L, cy + Math.sin(a) * L], [cx + Math.cos(a + Math.PI / 2) * w, cy + Math.sin(a + Math.PI / 2) * w],
      [cx - Math.cos(a) * L * 0.4, cy - Math.sin(a) * L * 0.4], [cx - Math.cos(a + Math.PI / 2) * w, cy - Math.sin(a + Math.PI / 2) * w]]);
  }
  return { layers: [{ kind: "poly", polys: shards, fill: d === 3 ? c.core : c.fill, ink: c.ink, inkW: 0.025 }] };
}

function speedRadial(s: CelFxSpec, d: number, n: number, r: () => number, aspect: number, center: number[]): Drawing {
  const c = col(s, { fill: INK, light: "#ffffff", shade: INK, ink: INK });
  const H = 1 / aspect; // полувысота кадра в единицах полширины
  const R = Math.hypot(1 + Math.abs(center[0]), H + Math.abs(center[1])) + 0.1;
  const inner0 = (s.scale ?? 0.55) * (1 + 0.5 * (1 - easeOut(d / 2)));
  const life = d >= n - 2 ? 0.55 : 1;
  const count = Math.round(64 * (s.density ?? 1) * life);
  const polys: number[][][] = [];
  for (let i = 0; i < count; i++) {
    const a = r() * TAU;
    const r0 = inner0 * (0.8 + r() * 0.7);
    polys.push(wedge(center[0], center[1], a, r0, R, 0.006 + r() ** 2 * 0.03));
  }
  return { layers: [{ kind: "poly", polys, fill: c.fill }] };
}

function speedParallel(s: CelFxSpec, d: number, n: number, r: () => number): Drawing {
  const c = col(s, { fill: "#ffffff", light: "#ffffff", shade: "#ffffff", ink: INK });
  const dir = s.dir && s.dir.length >= 2 ? s.dir : [1, 0];
  const a = Math.atan2(dir[1], dir[0]);
  const life = d >= n - 2 ? 0.5 : 1;
  const count = Math.round(16 * (s.density ?? 1) * life);
  const white: number[][][] = [], dark: number[][][] = [];
  for (let i = 0; i < count; i++) {
    const y = (r() * 2 - 1) * 0.8;
    const len = 0.5 + r() * 1.1;
    const x = (r() * 2 - 1) * 0.4 - (d / n) * 0.5; // полосы уезжают назад по ходу движения
    const w = 0.012 + r() * 0.03;
    const q = rot([x, y], a);
    (r() < 0.7 ? white : dark).push(lens(q[0], q[1], len, w, a));
  }
  return { layers: [
    { kind: "poly", polys: white, fill: c.fill, ink: c.ink, inkW: 0.012 },
    { kind: "poly", polys: dark, fill: c.ink },
  ] };
}

function dust(s: CelFxSpec, d: number, n: number, r: () => number): Drawing {
  const c = col(s, { fill: "#efe4d0", light: "#fffaf0", shade: "#b49c7e", ink: "#3a2c25" });
  const u = n > 1 ? d / (n - 1) : 1;
  const grow = easeOut(u * 1.6), fade = 1 - smooth(0.45, 1, u);
  const blobs: Blob[] = [];
  const ground = -0.42;
  for (const side of [-1, 1]) {
    const k = 3 + (r() < 0.5 ? 1 : 0);
    const cx = side * (0.12 + 0.5 * grow);
    for (let i = 0; i < k; i++) {
      const rr = (0.08 + r() * 0.07) * (0.55 + 0.9 * grow) * fade;
      if (rr < 0.015) continue;
      const x = cx + side * (i - k / 2) * 0.09 * (0.6 + grow) + (r() - 0.5) * 0.04;
      const y = ground + rr * 0.85 + i % 2 * rr * 0.5 + u * 0.08 * r();
      blobs.push({ x, y, r: rr });
    }
  }
  if (u < 0.35) blobs.push({ x: 0, y: ground + 0.07, r: 0.1 * (1 - u * 2) + 0.03 });
  const layers: Layer[] = [{ kind: "blobs", blobs: blobs.sort((a, b) => b.y - a.y), fill: c.fill, light: c.light, shade: c.shade, ink: c.ink, inkW: 0.018, lightDir: [-0.5, 0.86] }];
  if (d <= 3) {
    // Камешки: острые треугольнички летят дугой в стороны.
    const bits: number[][][] = [];
    for (let i = 0; i < 4; i++) {
      const side = i % 2 ? 1 : -1;
      const x = side * (0.2 + 0.45 * grow + r() * 0.12), y = ground + 0.1 + 0.35 * Math.sin(Math.PI * clamp01(u * 2.2)) * (0.5 + r() * 0.5);
      const z = 0.009 + r() * 0.008;
      bits.push([[x - z, y - z], [x + z * 1.3, y - z * 0.4], [x - z * 0.2, y + z * 1.4]]);
    }
    layers.push({ kind: "poly", polys: bits, fill: c.shade, ink: c.ink, inkW: 0.01 });
  }
  return { layers };
}

function swirl(s: CelFxSpec, d: number, n: number, r: () => number): Drawing {
  const c = col(s, { fill: "#ffffff", light: "#ffffff", shade: "#c5d8ea", ink: "#6c88a6" });
  const u = n > 1 ? d / (n - 1) : 1;
  const span = 0.9 + 1.0 * easeOut(u * 2.5) - 1.0 * smooth(0.7, 1, u);
  const thin = 1 - 0.55 * smooth(0.6, 1, u);
  const front: number[][][] = [], back: number[][][] = [], tears: number[][][] = [];
  const rings = [[-0.64, 0.92], [-0.3, 0.78], [0.06, 0.6]];
  rings.forEach(([y0, rx], i) => {
    const ry = rx * 0.26;
    for (let k = 0; k < 2; k++) {
      const a0 = i * 2.1 + k * Math.PI + d * 0.85 + r() * 0.5;
      const pts: number[][] = [];
      const m = 18;
      for (let j = 0; j <= m; j++) {
        const a = a0 + (j / m) * span;
        pts.push([Math.cos(a) * rx, y0 + Math.sin(a) * ry]);
      }
      const mid = a0 + span / 2;
      const isFront = Math.sin(mid) < 0.15;
      const w = (0.1 - i * 0.018) * thin * (isFront ? 1 : 0.55) * (0.8 + r() * 0.4);
      // В конце вихрь рвётся: дуга режется на куски с разрывами.
      if (u > 0.65) {
        const cut = Math.floor(m * (0.35 + 0.2 * r()));
        (isFront ? front : back).push(taperStroke(pts.slice(0, cut), w, r, 0.9, 0.8), taperStroke(pts.slice(cut + 3), w * 0.8, r, 0.9, 0.8));
      } else (isFront ? front : back).push(taperStroke(pts, w, r, 0.8, 0.8));
      // Рваные «слёзы» под дугой — короткие вертикальные клочья (как в рефе).
      if (isFront && u > 0.1) {
        for (let q = 0; q < 3; q++) {
          const p = pts[3 + Math.floor(r() * (m - 6))];
          const h = (0.05 + r() * 0.08) * thin;
          tears.push([[p[0] - 0.012, p[1]], [p[0] + 0.012, p[1]], [p[0] + (r() - 0.5) * 0.02, p[1] - h]]);
        }
      }
    }
  });
  // Дуга по земле — спереди, широкая и плоская.
  const g: number[][] = [];
  const ga = Math.PI * (1.05 + 0.1 * r()), gs = Math.PI * 0.9 * clamp01(span / 2);
  for (let j = 0; j <= 20; j++) {
    const a = ga + (j / 20) * gs;
    g.push([Math.cos(a) * 1.0, -0.86 + Math.sin(a) * 0.1]);
  }
  front.push(taperStroke(g, 0.04 * thin, r, 0.5, 0.7));
  return { layers: [
    { kind: "poly", polys: back, fill: c.shade, ink: c.ink, inkW: 0.008 },
    { kind: "poly", polys: tears, fill: c.shade },
    { kind: "poly", polys: front, fill: c.fill, ink: c.ink, inkW: 0.012 },
  ] };
}

function sparkle(s: CelFxSpec, d: number, n: number, r: () => number): Drawing {
  const c = col(s, { fill: "#fffbe6", light: "#ffffff", shade: "#ffd84a", ink: "#4a3410" });
  const count = Math.round(6 * (s.density ?? 1));
  // Свои «рождения» искр — из постоянного засева эффекта (не от рисунка), чтобы искра жила 3 рисунка подряд.
  const fixed = rng((s.seed ?? 5) * 131 + 7);
  const big: number[][][] = [], cores: number[][][] = [];
  for (let i = 0; i < count; i++) {
    const birth = Math.floor(fixed() * Math.max(1, n - 2));
    const x = (fixed() * 2 - 1) * 0.65, y = (fixed() * 2 - 1) * 0.65, R = 0.16 + fixed() * 0.18;
    const age = d - birth;
    if (age < 0 || age > 2) continue;
    const k = [0.55, 1, 0.5][age] * (0.92 + r() * 0.16);
    const pts: number[][] = [];
    for (let j = 0; j < 8; j++) {
      const a = (j / 8) * TAU;
      const rr = j % 2 ? R * k * 0.2 : R * k * (j % 4 === 0 ? 1 : 0.7);
      pts.push([x + Math.cos(a) * rr, y + Math.sin(a) * rr]);
    }
    big.push(pts);
    if (age === 1) cores.push(pts.map((p) => [x + (p[0] - x) * 0.4, y + (p[1] - y) * 0.4]));
  }
  return { layers: [
    { kind: "poly", polys: big, fill: c.fill, ink: c.ink, inkW: 0.02 },
    { kind: "poly", polys: cores, fill: c.shade },
  ] };
}

function smokeRing(s: CelFxSpec, d: number, n: number, r: () => number): Drawing {
  const c = col(s, { fill: "#e7e2ec", light: "#ffffff", shade: "#9b92a8", ink: "#2b2533" });
  const u = n > 1 ? d / (n - 1) : 1;
  const rx = 0.2 + 0.55 * easeOut(u * 1.3), ry = rx * 0.26;
  const fade = 1 - smooth(0.55, 1, u);
  const m = Math.round(14 * (s.density ?? 1));
  const blobs: Blob[] = [];
  for (let i = 0; i < m; i++) {
    const a = (i / m) * TAU + r() * 0.2;
    const frontK = Math.sin(a) < 0 ? 1.2 : 0.85;
    const rr = (0.07 + r() * 0.05) * (0.8 + 0.7 * u) * fade * frontK;
    if (rr < 0.012) continue;
    blobs.push({ x: Math.cos(a) * rx, y: -0.1 + Math.sin(a) * ry + rr * 0.6, r: rr });
  }
  return { layers: [{ kind: "blobs", blobs: blobs.sort((a, b) => b.y - a.y), fill: c.fill, light: c.light, shade: c.shade, ink: c.ink, inkW: 0.016, lightDir: [-0.4, 0.92] }] };
}

/** С какого рисунка взрыв — дым (огонь — со 2-го по этот). */
export function smokeFrom(n: number): number {
  return Math.max(3, Math.round(n * 0.5));
}

function explosion(s: CelFxSpec, d: number, n: number, r: () => number): Drawing {
  const c = col(s, { fill: "#ffc43a", light: "#fff6c4", shade: "#ea4a2a", ink: "#1e0b12", rim: "#e0186a", core: "#ffffff" });
  const smoke = { fill: "#6e6076", light: "#a898ab", shade: "#3b2f45", ink: "#120c16" };
  const base = -0.9;
  const a0 = r() * TAU;
  if (d === 0) {
    // Вспышка: белый шар с лучами.
    return { layers: [
      { kind: "poly", polys: [starPoly(0, base + 0.58, 12, 0.36, 0.6, r, 0.4, a0)], fill: c.light },
      { kind: "blobs", blobs: [{ x: 0, y: base + 0.58, r: 0.4 }], fill: c.core },
    ] };
  }
  if (d === 1) {
    // Инверсный кадр: тёмный силуэт с белой каймой ядра — «удар по глазам».
    return { layers: [
      { kind: "poly", polys: [starPoly(0, base + 0.6, 10, 0.4, 0.62, r, 0.4, a0)], fill: c.ink },
      { kind: "blobs", blobs: [{ x: 0, y: base + 0.6, r: 0.26 }], fill: c.core },
    ] };
  }
  const sm = smokeFrom(n);
  // Огненные шары — постоянный «план» шаров (засев эффекта), от рисунка — только кипение радиуса и места.
  const plan = rng((s.seed ?? 9) * 977 + 1);
  const K = 13;
  const balls: { a: number; rad: number; r0: number; lag: number }[] = [];
  for (let i = 0; i < K; i++) balls.push({ a: Math.PI * (0.06 + 0.88 * (i / (K - 1))) + (plan() - 0.5) * 0.25, rad: 0.5 + plan() * 0.4, r0: 0.14 + plan() * 0.1, lag: plan() });
  if (d < sm) {
    const g = easeOut((d - 1) / Math.max(1, sm - 2));
    const blobs: Blob[] = [], skirt: Blob[] = [];
    for (const b of balls) {
      const R = (0.22 + 0.5 * g) * b.rad;
      blobs.push({ x: Math.cos(b.a) * R * 0.95 + (r() - 0.5) * 0.03, y: base + 0.18 + Math.sin(b.a) * R * 1.5 + (r() - 0.5) * 0.03, r: b.r0 * (0.55 + 0.75 * g) * (0.93 + r() * 0.14) });
    }
    blobs.push({ x: 0, y: base + 0.32 + 0.3 * g, r: 0.2 + 0.14 * g }, { x: (r() - 0.5) * 0.1, y: base + 0.45 + 0.6 * g, r: 0.16 + 0.12 * g });
    for (let i = 0; i < 7; i++) {
      const x = ((i / 6) * 2 - 1) * (0.3 + 0.45 * g);
      skirt.push({ x, y: base + 0.13 + r() * 0.04, r: (0.07 + 0.06 * g) * (0.8 + r() * 0.4) * (1 - Math.abs(x) * 0.35) });
    }
    const all = blobs.concat(skirt);
    const rays: number[][][] = [];
    if (d === 2) for (let i = 0; i < 8; i++) rays.push(wedge(0, base + 0.4, Math.PI * (0.05 + 0.9 * r()), 0.5, 0.95, 0.04));
    return { layers: [
      { kind: "poly", polys: rays, fill: c.light, ink: c.ink, inkW: 0.02 },
      { kind: "blobs", blobs: all.map((b) => ({ ...b, r: b.r + 0.035 })), fill: c.rim, ink: c.ink, inkW: 0.03 },
      { kind: "blobs", blobs: all.slice().sort((a, b) => b.y - a.y), fill: c.fill, light: c.light, shade: c.shade, lightDir: [0, 1] },
      { kind: "poly", polys: d <= 3 ? [starPoly(0, base + 0.32, 7, 0.06, 0.17 - 0.05 * (d - 2), r, 0.4, a0)] : [], fill: c.core },
    ] };
  }
  // Дым: шары темнеют, поднимаются, редеют и мельчают; первые два рисунка — с огнём внутри.
  const v = (d - sm) / Math.max(1, n - 1 - sm);
  const blobs: Blob[] = [];
  balls.forEach((b, i) => {
    if (plan() < v * 0.55) return;
    const R = 0.72 * b.rad + 0.1 * v;
    const lift = (0.15 + 0.55 * b.lag) * v + 0.08 * v * v;
    const rr = b.r0 * 1.3 * (1.05 - 0.75 * v ** 1.3) * (0.93 + r() * 0.14);
    if (rr < 0.02) return;
    blobs.push({ x: Math.cos(b.a) * R * 1.0 * (1 - 0.25 * v), y: base + 0.25 + Math.sin(b.a) * R * 1.35 + lift + (i % 3) * 0.02, r: rr });
  });
  if (v < 0.5) blobs.push({ x: 0, y: base + 0.6 + 0.4 * v, r: 0.26 * (1 - v) });
  const layers: Layer[] = [{ kind: "blobs", blobs: blobs.sort((a, b) => b.y - a.y), ...smoke, inkW: 0.025, lightDir: [-0.45, 0.89] }];
  if (v < 0.3) {
    // Переход: в первых рисунках дыма внизу ещё горит огонь (половина шаров), потом гаснет.
    const fire = blobs.filter((b) => b.y < base + 0.9).slice(0, 7).map((b) => ({ x: b.x * 0.85, y: b.y - b.r * 0.25, r: b.r * 0.62 * (1 - v * 2.6) }));
    if (fire.length) layers.push({ kind: "blobs", blobs: fire, fill: c.fill, light: c.light, shade: c.shade, lightDir: [0, 1] });
  }
  return { layers };
}

/**
 * Рисунок эффекта номер d (из n). ``aspect`` — ширина/высота кадра, ``center`` — центр фокус-линий в нормированных
 * координатах кадра (только у speedlines radial).
 */
export function fxDrawing(s: CelFxSpec, d: number, n: number, opts: { aspect?: number; center?: number[]; life?: number } = {}): Drawing {
  const r = rng(((s.seed ?? 7) * 97 + d * 7919 + 13) >>> 0);
  switch (s.type) {
    case "impact": return impact(s, d, n, r);
    case "speedlines": return s.mode === "parallel" ? speedParallel(s, d, n, r) : speedRadial(s, d, n, r, opts.aspect ?? 9 / 16, opts.center || [0, 0]);
    case "dust": return dust(s, d, n, r);
    case "swirl": return swirl(s, d, n, r);
    case "sparkle": return sparkle(s, d, n, r);
    case "smoke_ring": return smokeRing(s, d, n, r);
    case "explosion": return explosion(s, d, n, r);
    case "fire": return fireDrawing(s, d, n, opts.life ?? 1);
    case "smoke_column": return smokeColumnDrawing(s, d, n, opts.life ?? 1);
    default: return { layers: [] };
  }
}

/** Рамка рисунка (минимум/максимум по всем фигурам, с обводкой) — для проверок «влезает в спрайт». */
export function drawingBounds(dr: Drawing): number[] {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const l of dr.layers) {
    const w = l.inkW || 0;
    for (const b of l.blobs || []) {
      x0 = Math.min(x0, b.x - b.r - w);
      x1 = Math.max(x1, b.x + b.r + w);
      y0 = Math.min(y0, b.y - b.r - w);
      y1 = Math.max(y1, b.y + b.r + w);
    }
    for (const p of l.polys || []) for (const q of p) {
      x0 = Math.min(x0, q[0] - w);
      x1 = Math.max(x1, q[0] + w);
      y0 = Math.min(y0, q[1] - w);
      y1 = Math.max(y1, q[1] + w);
    }
  }
  return [x0, y0, x1, y1];
}

// --------------------------------------------------------------------------- события → эффекты

/**
 * Приземления по ключам move героя: высота корня была выше пола (lift) и вернулась к полу — момент касания.
 * Перебор по кадрам (fps), ключи — {t, position}.
 */
export function landingsFromMove(keys: { t: number; position?: number[] }[] | undefined, sampleY: (t: number) => number, fps = 30, lift = 0.05): number[] {
  if (!keys || keys.length < 2) return [];
  const t0 = keys[0].t, t1 = keys[keys.length - 1].t;
  const floor = Math.min(...keys.filter((k) => k.position).map((k) => k.position![1]));
  const out: number[] = [];
  let air = false;
  for (let i = Math.floor(t0 * fps); i <= Math.ceil(t1 * fps); i++) {
    const y = sampleY(i / fps);
    if (y > floor + lift) air = true;
    else if (air && y <= floor + 0.005) {
      out.push(Math.round((i / fps) * 10000) / 10000);
      air = false;
    }
  }
  return out;
}

export interface AutoFxOpts { land?: boolean | Partial<CelFxSpec>; hit?: boolean | Partial<CelFxSpec>; dash?: boolean | Partial<CelFxSpec> }

const part = (v: any): Partial<CelFxSpec> => (v && typeof v === "object" ? v : {});

/**
 * Эффекты по событиям слоя: приземление → пыль (dust), удар → звезда удара + фокус-линии, рывок-полоса (smear
 * streak) → полосы скорости. ``lands`` — [{char, t, pos, height}], ``hits`` — удары слоя, ``dashes`` — смазы streak.
 */
export function autoFx(opts: AutoFxOpts | boolean | undefined, ev: { lands?: { char: string; t: number; pos: number[]; height?: number }[];
  hits?: { t: number; char?: string; bone?: string; offset?: number[]; at?: number[]; size?: number }[];
  dashes?: { t: number; char?: string; dir?: number[] }[] }): CelFxSpec[] {
  if (!opts) return [];
  const o: AutoFxOpts = opts === true ? { land: true, hit: true, dash: true } : opts;
  const out: CelFxSpec[] = [];
  if (o.land) for (const l of ev.lands || []) {
    out.push({ type: "dust", t: l.t, pos: l.pos, scale: Math.max(0.4, (l.height ?? 0.5) * 1.6), source: "auto", seed: Math.round(l.t * 100), ...part(o.land) });
  }
  if (o.hit) for (const h of ev.hits || []) {
    const where = h.at ? { pos: h.at } : { char: h.char, bone: h.bone, offset: h.offset };
    out.push({ type: "impact", t: h.t, ...where, scale: (h.size ?? 0.3) * 1.5, source: "auto", seed: Math.round(h.t * 100) + 1, ...part(o.hit) });
    out.push({ type: "speedlines", mode: "radial", t: h.t, ...where, drawings: 5, source: "auto", seed: Math.round(h.t * 100) + 2, ...part(o.hit), scale: undefined } as CelFxSpec);
  }
  if (o.dash) for (const s of ev.dashes || []) {
    out.push({ type: "speedlines", mode: "parallel", t: s.t, char: s.char, bone: "body", dir: s.dir || [1, 0], scale: 1.2, drawings: 4, source: "auto", seed: Math.round(s.t * 100) + 3, ...part(o.dash) });
  }
  return out.map((s) => Object.fromEntries(Object.entries(s).filter(([, v]) => v !== undefined)) as CelFxSpec);
}
