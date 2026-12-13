/**
 * Зацикленные рисованные эффекты (``fire`` — горящий огонь, ``smoke_column`` — столб дыма) — чистая часть без three.js
 * (покрыто node/scene3d/celfx_fire.test.mjs). Как у рисованного огня в рефе: огонь — отдельные кусты (``clumps``
 * 3–6) с фоном между ними, у куста языки с тугими завитками-спиралями на концах; плоские слои цвета (оранжевая кайма
 * с тонкой тёмной обводкой, золотое тело, красный подбой, бледно-жёлтое ядро), отрывающиеся капли, искры-угольки. Смена рисунка — на двойках и тройках вперемешку, изредка холд (огонь «замирает»);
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
 * Язык с тугим завитком на конце (как у огня в рефе): стебель поднимается с лёгким изгибом, потом средняя линия
 * сворачивается спиралью — поворот растёт, шаг укорачивается (спираль сжимается к острию), ширина сходит на нет.
 * ``dir`` — куда закручивается (+1 — против часовой, −1 — по часовой), ``turn`` — полный поворот завитка (рад),
 * внутри витка остаётся «дырка» фона. Многоугольник: левый край + правый в обратном порядке.
 */
export function curlTongue(bx: number, by: number, h: number, w: number, lean: number, dir: number, turn: number, sway: number, m = 34): number[][] {
  const ms = Math.round(m * 0.38), mc = m - ms;
  const stemL = h * 0.7, curlL = h * 0.8;
  const mid: number[][] = [[bx, by]];
  const dirs: number[] = [];
  const wid: number[] = [w];
  let x = bx, y = by, a = Math.PI / 2 + lean * 0.4;
  for (let i = 1; i <= ms; i++) {
    const u = i / ms;
    // Стебель: лёгкая S-волна (sway) и начало поворота в сторону завитка.
    a = Math.PI / 2 + lean * 0.4 + sway * 0.22 * Math.sin(Math.PI * u) + dir * 0.35 * u * u;
    x += Math.cos(a) * (stemL / ms);
    y += Math.sin(a) * (stemL / ms);
    mid.push([x, y]);
    dirs.push(a);
    wid.push(w * (1 - 0.5 * u ** 1.5));
  }
  // Завиток: доли поворота растут к острию (спираль туже), шаги короче.
  let sumT = 0, sumL = 0;
  const tw: number[] = [], lw: number[] = [];
  for (let j = 1; j <= mc; j++) {
    const v = j / mc;
    tw.push(0.35 + 1.4 * v);
    lw.push(1 - 0.8 * v);
    sumT += tw[j - 1];
    sumL += lw[j - 1];
  }
  for (let j = 1; j <= mc; j++) {
    const v = j / mc;
    a += dir * turn * (tw[j - 1] / sumT);
    x += Math.cos(a) * curlL * (lw[j - 1] / sumL);
    y += Math.sin(a) * curlL * (lw[j - 1] / sumL);
    mid.push([x, y]);
    dirs.push(a);
    wid.push(w * 0.46 * (1 - v) ** 1.1);
  }
  dirs.unshift(dirs[0]);
  const left: number[][] = [], right: number[][] = [];
  for (let i = 0; i < mid.length; i++) {
    // Нормаль — по среднему направлению соседних шагов (на витке края не перехлёстываются).
    const da = i < dirs.length - 1 ? (dirs[i] + dirs[i + 1]) / 2 : dirs[i];
    const nx = -Math.sin(da), ny = Math.cos(da);
    left.push([mid[i][0] + nx * wid[i], mid[i][1] + ny * wid[i]]);
    right.push([mid[i][0] - nx * wid[i], mid[i][1] - ny * wid[i]]);
  }
  return left.concat(right.reverse());
}

/** Капля-основание куста: круглый низ, верх сужается (языки растут из него). */
function bulb(cx: number, cy: number, rx: number, ry: number, k: number, m = 22): number[][] {
  const pts: number[][] = [];
  for (let i = 0; i < m; i++) {
    const q = (i / m) * TAU;
    const up = Math.sin(q) > 0;
    pts.push([cx + Math.cos(q) * rx * (up ? 1 - 0.25 * Math.sin(q) * k : 1), cy + Math.sin(q) * ry * (up ? 1 + 0.35 * k : 1)]);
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

/** Куст пламени в плане огня: центр низа (x, y), полуширина s, ярус (0 — на земле, 1 — выше, «на стене»). */
export interface Clump { x: number; y: number; s: number; tier: number; dir: number; ph: number; tall: number }

/**
 * План кустов (одинаковый во всех рисунках — кусты стоят на месте, кипят только их языки): ``clumps`` штук (по
 * умолчанию 4 × density, 1..6); нижний ярус — на земле с промежутками фона между кустами, лишние — выше, над
 * промежутками (огонь на стене), поменьше.
 */
export function clumpPlan(s: CelFxSpec): Clump[] {
  const plan = rng(((s.seed ?? 4) * 977 + 5) >>> 0);
  const K = Math.max(1, Math.min(6, Math.round(s.clumps ?? 4 * (s.density ?? 1))));
  const K0 = K <= 3 ? K : K === 6 ? 4 : 3;
  const base = FIRE_BASE + 0.1;
  const out: Clump[] = [];
  // Нижний ярус: размеры с разбросом, середина крупнее; раскладка слева направо с зазором ~0.1–0.18.
  const sz = Array.from({ length: K0 }, (_, i) => {
    const v = K0 > 1 ? i / (K0 - 1) : 0.5;
    return (0.85 - 0.3 * (2 * v - 1) ** 2) * (0.85 + plan() * 0.3);
  });
  const gaps = Array.from({ length: Math.max(0, K0 - 1) }, () => 0.1 + plan() * 0.08);
  const sumG = gaps.reduce((a, b) => a + b, 0);
  const k = Math.min(1 / Math.max(1, K0 * 0.62), (1.86 - sumG) / sz.reduce((a, b) => a + 2 * b, 0));
  let x = -(sz.reduce((a, b) => a + 2 * b * k, 0) + sumG) / 2;
  for (let i = 0; i < K0; i++) {
    const r = sz[i] * k;
    const side = K0 > 1 ? (i / (K0 - 1)) * 2 - 1 : 0;
    out.push({ x: x + r, y: base, s: r, tier: 0, dir: side === 0 ? (plan() < 0.5 ? -1 : 1) : -Math.sign(side), ph: plan() * TAU,
      tall: 2.7 + plan() * 0.5 - 0.5 * Math.abs(side) });
    x += 2 * r + (gaps[i] ?? 0);
  }
  // Верхний ярус: над промежутками / краями, мельче, на разной высоте.
  for (let j = 0; j < K - K0; j++) {
    const i = Math.min(K0 - 2, j * 2);
    const a = out[Math.max(0, i)], b = out[Math.min(K0 - 1, i + 1)];
    const r = Math.min(a.s, b.s) * (0.78 + plan() * 0.15);
    const gx = K0 > 1 ? (a.x + a.s + b.x - b.s) / 2 : a.x + (j % 2 ? 1 : -1) * a.s;
    out.push({ x: gx + (plan() - 0.5) * 0.1, y: base + 1.05 + plan() * 0.25, s: r, tier: 1, dir: plan() < 0.5 ? -1 : 1, ph: plan() * TAU,
      tall: 2.4 + plan() * 0.4 });
  }
  return out;
}

/**
 * Огонь «кустами» (как в рефе): 3–6 отдельных кустов пламени с фоном между ними; у куста — круглое основание и
 * 2–3 языка с тугими завитками на концах (средний — выше, крайние — наружу). Слои: оранжевая кайма с тонкой тёмной
 * обводкой → золотое тело → красный подбой-полумесяц → бледно-жёлтое ядро внизу куста. Рисунок кипит: высота
 * языков, туго ли закручен завиток, качание — свои у каждого рисунка; кусты на месте.
 */
export function fireDrawing(s: CelFxSpec, d: number, n: number, life: number): Drawing {
  const c = cols(s, { fill: "#ffb514", light: "#ffeb8a", shade: "#e23a16", ink: "#2a0907", rim: "#f37712", core: "#fffbe0" });
  const r = rng(((s.seed ?? 4) * 97 + d * 7919 + 13) >>> 0);
  const wind = s.dir?.[0] ?? 0;
  const flow = (TAU * d) / Math.max(1, n);
  const rim: number[][][] = [], body: number[][][] = [], inner: number[][][] = [], under: number[][][] = [];
  const bits: number[][][] = [], bitCores: number[][][] = [];
  const plan = clumpPlan(s);
  plan.forEach((cl, ci) => {
    // Разгорание: кусты вспыхивают по очереди (нижние раньше), каждый растёт из капли.
    const g = clamp01((life - (cl.tier ? 0.35 : 0) - ci * 0.06) / 0.55);
    if (g <= 0.02) return;
    const gs = 0.35 + 0.65 * g;
    const S = cl.s * gs;
    const H = S * cl.tall * (0.9 + r() * 0.2) * (0.6 + 0.4 * g);
    const by = cl.y + (cl.tier ? 0 : 0.02);
    const lean0 = wind * 0.6 + (r() - 0.5) * 0.2;
    // Основание.
    const bulbK = 0.7 + r() * 0.5;
    rim.push(bulb(cl.x, by + S * 0.7, S, S * 0.72, bulbK));
    body.push(bulb(cl.x, by + S * 0.72, S * 0.86, S * 0.6, bulbK));
    // Языки: средний (выше, завиток в сторону dir), крайние — ниже, наружу.
    const sway = Math.sin(flow + cl.ph);
    const T: { dx: number; y?: number; h: number; w: number; lean: number; dir: number; turn: number }[] = [];
    const flip = r() < 0.15 ? -1 : 1;
    T.push({ dx: (r() - 0.5) * 0.2 * S, h: H, w: S * 0.92, lean: lean0 + cl.dir * 0.12, dir: cl.dir * flip, turn: (1.9 + r() * 0.5) * Math.PI });
    for (const sd of [-1, 1]) {
      if (r() < 0.12) continue;
      T.push({ dx: sd * S * 0.55, y: S * 0.35, h: H * (0.42 + r() * 0.16), w: S * 0.36, lean: lean0 + sd * 0.55, dir: -sd, turn: (1.4 + r() * 0.5) * Math.PI });
    }
    for (const t of T) {
      const y0 = by + S * 0.5 + (t.y ?? 0);
      rim.push(curlTongue(cl.x + t.dx, y0, t.h, t.w, t.lean, t.dir, t.turn, sway));
      body.push(curlTongue(cl.x + t.dx, y0 + S * 0.03, t.h * 0.94, t.w * 0.74, t.lean, t.dir, t.turn * 0.98, sway));
    }
    // Ядро: бледный язычок внизу куста (круглый низ, остриё с мягким крючком в сторону завитка); под ним — красная
    // кайма снизу (тот же язычок крупнее и ниже — виден полумесяцем).
    const cx = cl.x + (r() - 0.5) * 0.15 * S, cy = by + S * 0.32;
    const ch = S * (1.0 + r() * 0.3), cw = S * 0.34;
    const lean = cl.dir * (0.15 + r() * 0.2), turn = (0.45 + r() * 0.35) * Math.PI;
    under.push(curlTongue(cx, cy - S * 0.08, ch * 1.04, cw * 1.15, lean, cl.dir, turn, 0, 24));
    under.push(bulb(cx, cy + cw * 0.45, cw * 1.28, cw * 0.95, 0.4));
    inner.push(curlTongue(cx, cy, ch, cw, lean, cl.dir, turn, 0, 24));
    inner.push(bulb(cx + cl.dir * cw * 0.06, cy + cw * 0.62, cw * 1.08, cw * 0.78, 0.4));
    // Отрыв: изредка над средним языком — капля пламени.
    if (g > 0.9 && !cl.tier && r() < 0.35) {
      const tx = cl.x + T[0].dx + cl.dir * S * 0.3, ty = by + H * 1.12;
      const sz = 0.05 + r() * 0.04;
      bits.push(drop(tx, ty, sz, Math.PI / 2 + (r() - 0.5) * 0.6));
      bitCores.push(drop(tx, ty - sz * 0.2, sz * 0.45, Math.PI / 2));
    }
  });
  // Угольки: поднимаются по кругу цикла (фаза = номер рисунка / n — цикл бесшовный), ромбики с обводкой.
  const base = FIRE_BASE + 0.1;
  const embers: number[][][] = [];
  const ek = Math.round(6 * (s.density ?? 1) * life);
  const fixed = rng(((s.seed ?? 4) * 313 + 17) >>> 0);
  for (let i = 0; i < ek; i++) {
    const ph = (fixed() + d / Math.max(1, n)) % 1;
    const x = (fixed() * 2 - 1) * 0.75 + Math.sin(ph * 5 + i) * 0.12 + wind * ph * 0.5;
    const y = base + 0.9 + ph * 1.7 * (0.3 + 0.7 * life);
    const z = (0.02 + fixed() * 0.016) * (1 - ph * 0.6);
    if (y > -FIRE_BASE + 0.05 || Math.abs(x) > 0.96) continue;
    embers.push([[x, y + z * 1.6], [x + z, y], [x, y - z * 1.6], [x - z, y]]);
  }
  const layers: Layer[] = [
    { kind: "poly", polys: [...rim, ...bits], fill: c.rim, ink: c.ink, inkW: 0.014 },
    { kind: "poly", polys: body, fill: c.fill },
    { kind: "poly", polys: under, fill: c.shade },
    { kind: "poly", polys: inner, fill: c.light },
    { kind: "poly", polys: bitCores, fill: c.light },
    { kind: "poly", polys: embers, fill: c.light, ink: c.shade, inkW: 0.01 },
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
