/**
 * Зацикленные рисованные эффекты (``fire`` — горящий огонь, ``smoke_column`` — столб дыма) — чистая часть без three.js
 * (покрыто node/scene3d/celfx.test.mjs). Как у рисованного огня в аниме: плоские слои цвета (кайма, тело, бледное
 * ядро, красный подбой под ядром) с тёмной обводкой, языки с закрученными «крючками» на концах, отрывающиеся
 * капли пламени, искры-угольки. Смена рисунка — на двойках и тройках вперемешку, изредка холд (огонь «замирает»);
 * рисунки идут по кругу (``drawings`` штук), как цикл в мультфильме, — сколько бы огонь ни горел.
 *
 * Жизнь огня ``life`` 0..1: разгорается за ``grow`` с, к концу ``duration`` гаснет за ``fade`` с; без ``duration``
 * горит до конца сцены. Жизнь берётся на начале шага рисунка — в холде рисунок не меняется совсем.
 */
import { rng } from "../timeline.ts";
import type { CelColors, CelFxSpec, Drawing, Layer, Blob } from "./celfx_shapes.ts";

export const LOOP_FX = ["fire", "smoke_column"] as const;

const TAU = Math.PI * 2;
const clamp01 = (x: number) => Math.max(0, Math.min(1, x));
const smooth = (a: number, b: number, x: number) => {
  const k = clamp01((x - a) / (b - a));
  return k * k * (3 - 2 * k);
};

/** Низ рисунка (нормированные единицы; полувысота = 1 / aspect): огонь и дым стоят основанием на точке эффекта. */
export const FIRE_ASPECT = 0.7, FIRE_BASE = -1.32;
export const SMOKE_ASPECT = 0.55, SMOKE_BASE = -1.72;

export interface LoopState { d: number; n: number; u: number; frame: number; step: number; life: number }

/** Длительность шага рисунка: ``on`` задан — постоянный; иначе 2/3 вперемешку и холд каждого ~5-го (засев). */
function stepLen(s: CelFxSpec, step: number): number {
  if (s.on !== undefined) return Math.max(1, Math.round(s.on)) + (s.hold && step % 5 === 4 ? Math.round(s.hold) : 0);
  const r = rng(((s.seed ?? 3) * 131 + step * 7349 + 11) >>> 0);
  const base = r() < 0.5 ? 2 : 3;
  const hold = s.hold ?? 2;
  return base + (r() < 0.2 ? Math.round(hold) : 0);
}

/** Шаг рисунка на кадре эффекта и кадр начала шага. */
export function loopStep(s: CelFxSpec, frame: number): { step: number; start: number; len: number } {
  let acc = 0;
  for (let step = 0; ; step++) {
    const len = stepLen(s, step);
    if (frame < acc + len) return { step, start: acc, len };
    acc += len;
  }
}

/** Жизнь огня на кадре: разгорание (grow), горение, угасание (fade) к концу duration. */
export function loopLife(s: CelFxSpec, frame: number, fps: number): number {
  const grow = Math.max(0, s.grow ?? (s.type === "fire" ? 0.35 : 0.6)) * fps;
  let k = grow > 0 ? clamp01((frame + 1) / grow) : 1;
  k = 1 - (1 - k) ** 2;
  if (s.duration !== undefined) {
    const end = s.duration * fps, fade = Math.max(1, (s.fade ?? 0.6) * fps);
    k *= clamp01((end - frame) / fade);
  }
  return k;
}

export function loopDrawingAt(s: CelFxSpec, t0: number, t: number, fps: number, nDef: number): LoopState | null {
  const frame = Math.floor((t - t0) * fps + 1e-4);
  if (frame < 0) return null;
  if (s.duration !== undefined && frame >= Math.round(s.duration * fps)) return null;
  const n = Math.max(2, Math.round(s.drawings ?? nDef));
  const st = loopStep(s, frame);
  const life = loopLife(s, st.start, fps);
  if (life <= 0.001) return null;
  return { d: st.step % n, n, u: life, frame, step: st.step, life };
}

// --------------------------------------------------------------------------- огонь

function cols(s: CelFxSpec, def: Required<CelColors>): Required<CelColors> {
  return { ...def, ...(s.colors || {}) } as Required<CelColors>;
}

/**
 * Язык пламени: средняя линия шагами вверх; к концу направление закручивается (крючок), ширина — от основания к
 * острию. Многоугольник: левый край + правый в обратном порядке.
 */
export function tongue(bx: number, by: number, h: number, w: number, lean: number, curl: number, sway: number, ph: number, m = 20): number[][] {
  // Шаг короче к острию: крючок на конце туже, чем изгиб тела.
  const steps: number[] = [];
  for (let i = 1; i <= m; i++) steps.push(1 - 0.5 * (i / m));
  const norm = h / steps.reduce((a, b) => a + b, 0);
  let x = bx, y = by;
  const mid: number[][] = [[x, y]];
  const dirs: number[] = [];
  for (let i = 1; i <= m; i++) {
    const u = i / m;
    const a = Math.PI / 2 + lean * 0.35 + sway * 0.3 * Math.sin(Math.PI * 1.3 * u + ph) + curl * 2.3 * smooth(0.45, 1, u) ** 1.2;
    dirs.push(a);
    x += Math.cos(a) * steps[i - 1] * norm;
    y += Math.sin(a) * steps[i - 1] * norm;
    mid.push([x, y]);
  }
  dirs.unshift(dirs[0]);
  const left: number[][] = [], right: number[][] = [];
  for (let i = 0; i <= m; i++) {
    const u = i / m;
    const ww = w * (1 - u) ** 1.1 * (1 + 0.9 * u);
    const nx = -Math.sin(dirs[i]), ny = Math.cos(dirs[i]);
    left.push([mid[i][0] + nx * ww, mid[i][1] + ny * ww]);
    right.push([mid[i][0] - nx * ww, mid[i][1] - ny * ww]);
  }
  return left.concat(right.reverse());
}

/** Купол основания: языки срастаются в одну массу (бугристый верх). */
function dome(cx: number, by: number, rx: number, ry: number, r: () => number, m = 14): number[][] {
  const pts: number[][] = [];
  for (let i = 0; i <= m; i++) {
    const a = Math.PI * (i / m);
    const k = 1 + (i % 2 ? 0.12 : -0.04) * (0.5 + r());
    pts.push([cx + Math.cos(a) * rx, by + Math.sin(a) * ry * k]);
  }
  return pts;
}

function drop(x: number, y: number, s: number, a: number): number[][] {
  // Капля пламени: остриё вверх (по a), круглый низ.
  const pts: number[][] = [];
  for (let i = 0; i < 10; i++) {
    const q = (i / 10) * TAU;
    const rr = s * (0.55 + 0.45 * Math.cos(q - Math.PI / 2) ** 2) * (Math.sin(q) > 0 ? 1.6 - 0.6 * Math.sin(q) : 1);
    pts.push([x + Math.cos(q) * rr * 0.75, y + Math.sin(q) * rr * (Math.sin(q) > 0 ? 1.7 : 0.9)]);
  }
  return pts.map((p) => {
    const dx = p[0] - x, dy = p[1] - y, c = Math.cos(a - Math.PI / 2), si = Math.sin(a - Math.PI / 2);
    return [x + dx * c - dy * si, y + dx * si + dy * c];
  });
}

export function fireDrawing(s: CelFxSpec, d: number, n: number, life: number): Drawing {
  const c = cols(s, { fill: "#ffb81c", light: "#fff2a2", shade: "#ee4a1a", ink: "#2a0907", rim: "#f7861a", core: "#fffbe0" });
  const plan = rng(((s.seed ?? 4) * 977 + 5) >>> 0);
  const r = rng(((s.seed ?? 4) * 97 + d * 7919 + 13) >>> 0);
  const base = FIRE_BASE + 0.12;
  const K = Math.max(2, Math.round(4 * (s.density ?? 1)));
  const grow = 0.3 + 0.7 * life, widen = 0.6 + 0.4 * life;
  const wind = s.dir?.[0] ?? 0;
  const flow = (TAU * d) / Math.max(1, n);
  const rim: number[][][] = [], body: number[][][] = [], inner: number[][][] = [], under: number[][][] = [];
  const bits: number[][][] = [], bitCores: number[][][] = [];
  const push = (bx: number, h: number, w: number, lean: number, curl: number, sway: number, ph: number, core: boolean) => {
    rim.push(tongue(bx, base, h, w, lean, curl, sway, ph));
    body.push(tongue(bx, base, h * 0.93, w * 0.8, lean, curl, sway, ph));
    if (!core) return;
    // Ядро — тот же язык ниже и шире к основанию, крючок слабее; красный подбой — ядро ниже и шире (полумесяц снизу).
    const hi = h * 0.46, wi = w * 0.56;
    under.push(tongue(bx * 0.85, base + 0.04, hi * 1.06, wi * 1.3, lean * 0.6, curl * 0.5, sway * 0.5, ph));
    inner.push(tongue(bx * 0.85, base + 0.11, hi, wi, lean * 0.6, curl * 0.5, sway * 0.5, ph));
  };
  for (let i = 0; i < K; i++) {
    const v = K > 1 ? i / (K - 1) : 0.5;
    const side = v * 2 - 1;
    const bx = side * 0.55 + (plan() - 0.5) * 0.12;
    const bell = 1 - 0.55 * side * side;
    const h0 = (0.8 + 1.4 * bell) * (0.85 + plan() * 0.3);
    const w0 = 0.3 + plan() * 0.08;
    const cd0 = side === 0 ? (plan() < 0.5 ? -1 : 1) : -Math.sign(side) * (plan() < 0.75 ? 1 : -1);
    const ph0 = plan() * TAU;
    // Рисунок: высота «кипит» ±15 %, крючок то сильнее, то слабее (изредка в другую сторону), языки качаются по циклу.
    const h = h0 * grow * (0.85 + r() * 0.3);
    const lean = side * 0.35 + (r() - 0.5) * 0.35 + wind * 0.6;
    const cd = r() < 0.18 ? -cd0 : cd0;
    const curl = cd * (0.7 + r() * 0.6);
    const sway = Math.sin(flow + ph0);
    // Ядро — только у средних языков (крайние — сплошь золотые, как в рефе).
    push(bx, h, w0 * widen, lean, curl, sway, ph0 + flow, Math.abs(side) < 0.8);
    // Отрыв: над высокими языками — капля пламени (не в каждом рисунке).
    if (life > 0.6 && bell > 0.55 && r() < 0.5) {
      const tx = bx + lean * 0.3 + (r() - 0.5) * 0.3, ty = base + h * (0.98 + r() * 0.22);
      const sz = 0.045 + r() * 0.05;
      bits.push(drop(tx, ty, sz, Math.PI / 2 + (r() - 0.5) * 0.7));
      bitCores.push(drop(tx, ty - sz * 0.2, sz * 0.45, Math.PI / 2));
    }
  }
  // Низкие боковые язычки — наружу.
  for (const side of [-1, 1]) {
    const h = (0.45 + r() * 0.25) * grow;
    push(side * (0.78 + r() * 0.08), h, 0.13 * widen, side * 0.9, side * (0.5 + r() * 0.4), 0, flow, false);
  }
  const mass = dome(0, base - 0.1, 0.9 * widen, 0.36 * grow + 0.1, r);
  const massIn = dome(0, base - 0.1, 0.78 * widen, 0.3 * grow + 0.08, r);
  // Угольки: поднимаются по кругу цикла (фаза = номер рисунка / n — цикл бесшовный), ромбики с обводкой.
  const embers: number[][][] = [];
  const ek = Math.round(7 * (s.density ?? 1) * life);
  const fixed = rng(((s.seed ?? 4) * 313 + 17) >>> 0);
  for (let i = 0; i < ek; i++) {
    const ph = (fixed() + d / Math.max(1, n)) % 1;
    const x = (fixed() * 2 - 1) * 0.75 + Math.sin(ph * 5 + i) * 0.12 + wind * ph * 0.5;
    const y = base + 0.7 + ph * 1.9 * grow;
    const z = (0.02 + fixed() * 0.018) * (1 - ph * 0.6);
    if (y > -FIRE_BASE + 0.05 || Math.abs(x) > 0.96) continue;
    embers.push([[x, y + z * 1.6], [x + z, y], [x, y - z * 1.6], [x - z, y]]);
  }
  const layers: Layer[] = [
    { kind: "poly", polys: [...rim, mass, ...bits], fill: c.rim, ink: c.ink, inkW: 0.026 },
    { kind: "poly", polys: [...body, massIn], fill: c.fill },
    { kind: "poly", polys: under, fill: c.shade },
    { kind: "poly", polys: inner, fill: c.light },
    { kind: "poly", polys: bitCores, fill: c.light },
    { kind: "poly", polys: embers, fill: c.light, ink: c.shade, inkW: 0.012 },
  ];
  return fitFire(layers, base);
}

/**
 * Вписать в спрайт: редкий высокий язык с крючком наружу может вылезти за холст — тогда весь рисунок сжимается
 * к основанию (центр низа), чтобы не обрезался край. Обычно масштаб 1.
 */
function fitFire(layers: Layer[], base: number): Drawing {
  let ax = 0, top = base;
  for (const l of layers) {
    const w = l.inkW || 0;
    for (const p of l.polys || []) for (const q of p) {
      ax = Math.max(ax, Math.abs(q[0]) + w);
      top = Math.max(top, q[1] + w);
    }
  }
  const H = 1 / FIRE_ASPECT - 0.02;
  const k = Math.min(1, 0.99 / Math.max(1e-6, ax), (H - base) / Math.max(1e-6, top - base));
  if (k >= 1) return { layers };
  const f = (q: number[]) => [q[0] * k, base + (q[1] - base) * k];
  return { layers: layers.map((l) => ({ ...l, inkW: l.inkW, polys: (l.polys || []).map((p) => p.map(f)) })) };
}

// --------------------------------------------------------------------------- столб дыма

/**
 * Столб дыма: клубы рождаются внизу, поднимаются, растут и сносятся ветром (``dir[0]``), наверху мельчают; нижние —
 * тёплые (подсвечены огнём снизу, свет снизу), верхние — холодные. Фаза клуба — по кругу цикла (бесшовно).
 */
export function smokeColumnDrawing(s: CelFxSpec, d: number, n: number, life: number): Drawing {
  const cool = { fill: "#4b4052", light: "#6c6175", shade: "#2a2232", ink: "#110b15", ...(s.colors || {}) };
  const warm = { fill: "#7c3a2e", light: "#c45a2c", shade: "#3a2030", ink: cool.ink };
  const r = rng(((s.seed ?? 6) * 97 + d * 7919 + 13) >>> 0);
  const fixed = rng(((s.seed ?? 6) * 211 + 3) >>> 0);
  const K = Math.max(3, Math.round(13 * (s.density ?? 1)));
  const wind = s.dir?.[0] ?? 0.3;
  const top = -SMOKE_BASE - 0.1;
  const lower: Blob[] = [], upper: Blob[] = [];
  for (let i = 0; i < K; i++) {
    const ph = (i / K + d / Math.max(1, n) + fixed() * 0.04) % 1;
    const jx = (fixed() - 0.5) * 0.3 * (1 - ph);
    const rise = (top - SMOKE_BASE - 0.4) * life;
    const y0 = SMOKE_BASE + 0.25 + ph * rise;
    const rr = (0.2 + 0.46 * ph) * (1 - 0.7 * smooth(0.8, 1, ph)) * (0.88 + r() * 0.24) * (0.5 + 0.5 * life);
    const x = wind * 0.8 * ph ** 1.3 + Math.sin(ph * 6 + i * 1.7) * 0.22 * ph + jx + (r() - 0.5) * 0.05;
    if (rr < 0.02) continue;
    const b = { x: Math.max(-0.97 + rr, Math.min(0.97 - rr, x)), y: Math.min(top - rr, y0), r: rr };
    (ph < 0.3 ? lower : upper).push(b);
  }
  const sort = (a: Blob[]) => a.sort((p, q) => q.y - p.y);
  return { layers: [
    { kind: "blobs", blobs: sort(upper), ...cool, inkW: 0.022, lightDir: [-0.45, 0.89] },
    { kind: "blobs", blobs: sort(lower), ...warm, inkW: 0.022, lightDir: [0.15, -0.99] },
  ] };
}
