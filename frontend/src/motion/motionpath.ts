/**
 * Траектория позиции между ключами: дуга (`bend`) или кривая Безье (`handles`) вместо прямой.
 *
 * Поля живут у точки ключа `x` и действуют на отрезок до следующей точки `x` — сразу по обеим осям: начало
 * отрезка — (x точки, y в её момент), конец — (x следующей, y в её момент); ключи `y` внутри отрезка не
 * читаются. Ход по кривой — ease точки x (как у прямой), скорость по длине ровная (дуга — по углу, Безье — по
 * таблице длин). Перелёт кривой (spring, outBack) уводит точку дальше по той же кривой. Считается в px опорного
 * кадра: дуга остаётся дугой окружности при любом соотношении сторон.
 *
 * Ровная скорость по всему пути (`pathConstant` слоя, `constantPathPosition`): точки ключей — вершины одного пути
 * (отрезки — прямые, дуги и Безье, как выше), по нему строится таблица длин, и слой идёт с постоянной скоростью
 * по длине от первого ключа до последнего; за концами пути — по прямой, по касательной (перелёт пружины). Сглаживание
 * через точки (`smoothPathThrough`) — ручки по правилу MotionPath::through из storytold/craft-libs crates/ease (MIT):
 * у каждой точки касательная = 1/6 отрезка между соседями.
 */
import { interpolateKeys } from "./keys";
import { segmentEase } from "./temporal";
import type { KeyPoint, LayerKeys } from "./types";

type Pt = { x: number; y: number };

/** Изгиб `bend` −1..1 и ручки ±3 доли кадра — как нормализация бэкенда (app/motion_normalize.py). */
export const BEND_LIMIT = 1;
export const HANDLE_LIMIT = 3;

const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** У точки есть своя траектория (не прямая). */
export function hasPath(p: KeyPoint | undefined): boolean {
  if (!p) return false;
  if (finite(p.bend) && Math.abs(p.bend) > 1e-4) return true;
  return Array.isArray(p.handles) && p.handles.length === 4 && p.handles.every(finite) && p.handles.some((v) => Math.abs(v) > 1e-6);
}

/** Есть ли у ключей x хоть одна кривая траектория. */
export function keysHavePath(keys: LayerKeys | undefined): boolean {
  return !!keys?.x?.some(hasPath);
}

const wrap = (a: number) => {
  let v = a % (Math.PI * 2);
  if (v > Math.PI) v -= Math.PI * 2;
  if (v <= -Math.PI) v += Math.PI * 2;
  return v;
};

/** Точка дуги A→B с прогибом bend (доля хорды) при ходе u (0..1; вне — дальше по окружности). */
export function arcPoint(A: Pt, B: Pt, bend: number, u: number): Pt {
  const dx = B.x - A.x;
  const dy = B.y - A.y;
  const L = Math.hypot(dx, dy);
  const b = Math.max(-BEND_LIMIT, Math.min(BEND_LIMIT, bend));
  const h = b * L;
  if (L < 1e-6 || Math.abs(h) < 1e-6) return { x: A.x + dx * u, y: A.y + dy * u };
  // Нормаль влево от направления движения (ось y вниз: едем вправо — нормаль вверх).
  const nx = dy / L;
  const ny = -dx / L;
  const c = L / 2;
  const R = (c * c + h * h) / (2 * Math.abs(h));
  const mx = A.x + dx / 2;
  const my = A.y + dy / 2;
  const off = h - Math.sign(h) * R;
  const ox = mx + nx * off;
  const oy = my + ny * off;
  const a0 = Math.atan2(A.y - oy, A.x - ox);
  const a1 = Math.atan2(B.y - oy, B.x - ox);
  const am = Math.atan2(my + ny * h - oy, mx + nx * h - ox);
  let sweep = wrap(a1 - a0);
  const dm = wrap(am - a0);
  // Дуга идёт через вершину прогиба: если короткий путь A→B её не проходит — длинный, в другую сторону.
  if (Math.sign(dm) !== Math.sign(sweep) || Math.abs(dm) > Math.abs(sweep)) sweep -= Math.sign(sweep || 1) * Math.PI * 2;
  const a = a0 + sweep * u;
  return { x: ox + R * Math.cos(a), y: oy + R * Math.sin(a) };
}

function cubic(p0: Pt, p1: Pt, p2: Pt, p3: Pt, s: number): Pt {
  const m = 1 - s;
  const a = m * m * m;
  const b = 3 * m * m * s;
  const c = 3 * m * s * s;
  const d = s * s * s;
  return { x: a * p0.x + b * p1.x + c * p2.x + d * p3.x, y: a * p0.y + b * p1.y + c * p2.y + d * p3.y };
}

const LUT_N = 32;

/** Точка Безье A→B с ручками (px) при ходе u по длине пути (0..1; вне — продолжение кривой). */
export function bezierPoint(A: Pt, P1: Pt, P2: Pt, B: Pt, u: number): Pt {
  if (u <= 0 || u >= 1) return cubic(A, P1, P2, B, u);
  const len = [0];
  let prev = A;
  for (let i = 1; i <= LUT_N; i++) {
    const q = cubic(A, P1, P2, B, i / LUT_N);
    len.push(len[i - 1] + Math.hypot(q.x - prev.x, q.y - prev.y));
    prev = q;
  }
  const total = len[LUT_N];
  if (total < 1e-6) return cubic(A, P1, P2, B, u);
  const want = u * total;
  let i = 1;
  while (i < LUT_N && len[i] < want) i++;
  const seg = len[i] - len[i - 1];
  const s = (i - 1 + (seg > 0 ? (want - len[i - 1]) / seg : 0)) / LUT_N;
  return cubic(A, P1, P2, B, s);
}

/**
 * Позиция слоя (доли кадра) на кривом отрезке ключей x в момент `local`; null — отрезок прямой (или нет ключей):
 * тогда x и y считаются как раньше, каждая ось своими ключами.
 */
export function pathPosition(keys: LayerKeys, local: number, baseX: number, baseY: number, ref: { w: number; h: number }): Pt | null {
  const xs = keys.x;
  if (!xs || xs.length < 2 || !xs.some(hasPath)) return null;
  const pts = xs.every((p, i) => i === 0 || p.t >= xs[i - 1].t) ? xs : [...xs].sort((a, b) => a.t - b.t);
  let i = -1;
  for (let k = 0; k < pts.length - 1; k++) {
    if (local >= pts[k].t && local < pts[k + 1].t) {
      i = k;
      break;
    }
  }
  if (i < 0) return null;
  const a = pts[i];
  const b = pts[i + 1];
  if (!hasPath(a)) return null;
  const span = b.t - a.t;
  const u = segmentEase(a, b, span > 0 ? (local - a.t) / span : 1);
  const W = ref.w;
  const H = ref.h;
  const A = { x: (finite(a.v) ? a.v : baseX) * W, y: interpolateKeys(keys.y, a.t, baseY) * H };
  const B = { x: (finite(b.v) ? b.v : baseX) * W, y: interpolateKeys(keys.y, b.t, baseY) * H };
  let p: Pt;
  if (Array.isArray(a.handles) && a.handles.length === 4 && a.handles.every(finite)) {
    const [ox, oy, ix, iy] = a.handles.map((v) => Math.max(-HANDLE_LIMIT, Math.min(HANDLE_LIMIT, v)));
    p = bezierPoint(A, { x: A.x + ox * W, y: A.y + oy * H }, { x: B.x + ix * W, y: B.y + iy * H }, B, u);
  } else {
    p = arcPoint(A, B, a.bend ?? 0, u);
  }
  return { x: p.x / W, y: p.y / H };
}

/** Изгиб пути у ключей x (редактор: одно значение на все отрезки); первый ненулевой — или 0. */
export function pathBendOf(keys: LayerKeys | undefined): number {
  const p = keys?.x?.find((k) => finite(k.bend) && Math.abs(k.bend) > 1e-4);
  return p?.bend ?? 0;
}

/**
 * Поставить изгиб `bend` всем отрезкам позиции (0 — снять). Если ключи есть только у y — x-ключи заводятся в те же
 * моменты со значением `baseX`: путь задаётся у ключей x. Ручки Безье при этом снимаются — изгиб их заменяет.
 */
export function withPathBend(keys: LayerKeys, baseX: number, bend: number): LayerKeys {
  const b = Math.max(-BEND_LIMIT, Math.min(BEND_LIMIT, Math.round(bend * 100) / 100));
  let xs: KeyPoint[] = keys.x ?? [];
  if (xs.length < 2 && (keys.y?.length ?? 0) >= 2) {
    const yEase = new Map((keys.y ?? []).map((p) => [p.t, p.ease]));
    xs = (keys.y ?? []).map((p) => ({ t: p.t, v: interpolateKeys(xs, p.t, baseX), ...(yEase.get(p.t) ? { ease: yEase.get(p.t) } : {}) }));
  }
  if (xs.length < 2) return keys;
  const next = xs.map((p, i) => {
    const { bend: _b, handles: _h, ...rest } = p;
    return Math.abs(b) > 1e-4 && i < xs.length - 1 ? { ...rest, bend: b } : rest;
  });
  return { ...keys, x: next };
}

/* ---------- ровная скорость по всему пути ---------- */

type PathTable = { pts: Pt[]; len: number[]; total: number; t0: number; t1: number; first: KeyPoint; last: KeyPoint };

const PATH_SAMPLES = 48;
const tableCache = new WeakMap<LayerKeys, { sig: string; table: PathTable | null }>();

/** Ключи, по которым строится путь: x (≥ 2 точек), иначе y — по времени. */
function pathAnchors(keys: LayerKeys): KeyPoint[] {
  const src = (keys.x?.length ?? 0) >= 2 ? keys.x! : (keys.y?.length ?? 0) >= 2 ? keys.y! : [];
  return src.every((p, i) => i === 0 || p.t >= src[i - 1].t) ? src : [...src].sort((a, b) => a.t - b.t);
}

/** Точка отрезка a→b при параметре s 0..1 (не по длине): прямая, дуга или Безье — как у pathPosition. */
function segmentAt(a: KeyPoint, A: Pt, B: Pt, W: number, H: number, s: number): Pt {
  if (Array.isArray(a.handles) && a.handles.length === 4 && a.handles.every(finite)) {
    const [ox, oy, ix, iy] = a.handles.map((v) => Math.max(-HANDLE_LIMIT, Math.min(HANDLE_LIMIT, v)));
    return cubic(A, { x: A.x + ox * W, y: A.y + oy * H }, { x: B.x + ix * W, y: B.y + iy * H }, B, s);
  }
  if (finite(a.bend) && Math.abs(a.bend) > 1e-4) return arcPoint(A, B, a.bend, s);
  return { x: A.x + (B.x - A.x) * s, y: A.y + (B.y - A.y) * s };
}

function buildTable(keys: LayerKeys, baseX: number, baseY: number, W: number, H: number): PathTable | null {
  const anchors = pathAnchors(keys);
  if (anchors.length < 2) return null;
  const onX = (keys.x?.length ?? 0) >= 2;
  const at = (p: KeyPoint): Pt => ({
    x: (onX ? (finite(p.v) ? p.v : baseX) : interpolateKeys(keys.x, p.t, baseX)) * W,
    y: (onX ? interpolateKeys(keys.y, p.t, baseY) : finite(p.v) ? p.v : baseY) * H,
  });
  const pts: Pt[] = [];
  const len: number[] = [];
  let total = 0;
  for (let k = 0; k < anchors.length - 1; k++) {
    const a = anchors[k];
    const A = at(a);
    const B = at(anchors[k + 1]);
    // Путь (дуга, Безье) — только у ключей x; путь по y-ключам — ломаная.
    const seg = onX ? a : { t: a.t, v: a.v };
    for (let i = k === 0 ? 0 : 1; i <= PATH_SAMPLES; i++) {
      const q = segmentAt(seg, A, B, W, H, i / PATH_SAMPLES);
      if (pts.length) total += Math.hypot(q.x - pts[pts.length - 1].x, q.y - pts[pts.length - 1].y);
      pts.push(q);
      len.push(total);
    }
  }
  const first = anchors[0];
  const last = anchors[anchors.length - 1];
  if (!(last.t > first.t)) return null;
  return { pts, len, total, t0: first.t, t1: last.t, first, last };
}

/** Точка пути на длине `d` (px); за концами — по прямой, по касательной крайнего кусочка. */
function pointAtLength(tb: PathTable, d: number): Pt {
  const { pts, len, total } = tb;
  const n = pts.length;
  if (total < 1e-6) return pts[0];
  if (d <= 0) {
    const dir = unit(pts[0], pts[1]);
    return { x: pts[0].x + dir.x * d, y: pts[0].y + dir.y * d };
  }
  if (d >= total) {
    const dir = unit(pts[n - 2], pts[n - 1]);
    return { x: pts[n - 1].x + dir.x * (d - total), y: pts[n - 1].y + dir.y * (d - total) };
  }
  let lo = 0;
  let hi = n - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (len[mid] <= d) lo = mid;
    else hi = mid;
  }
  const seg = len[hi] - len[lo];
  const f = seg > 0 ? (d - len[lo]) / seg : 0;
  return { x: pts[lo].x + (pts[hi].x - pts[lo].x) * f, y: pts[lo].y + (pts[hi].y - pts[lo].y) * f };
}

function unit(a: Pt, b: Pt): Pt {
  const L = Math.hypot(b.x - a.x, b.y - a.y);
  return L > 1e-9 ? { x: (b.x - a.x) / L, y: (b.y - a.y) / L } : { x: 0, y: 0 };
}

/** Таблица длин пути (кэш на объект ключей: превью и смаз зовут это много раз за кадр). */
export function pathTable(keys: LayerKeys, baseX: number, baseY: number, ref: { w: number; h: number }): PathTable | null {
  const sig = `${ref.w}x${ref.h}:${baseX}:${baseY}`;
  const hit = tableCache.get(keys);
  if (hit && hit.sig === sig) return hit.table;
  const table = buildTable(keys, baseX, baseY, ref.w, ref.h);
  tableCache.set(keys, { sig, table });
  return table;
}

/**
 * Позиция (доли кадра) при ровной скорости по пути в момент `local`; null — пути нет (меньше двух ключей) или момент
 * вне ключей (там держатся крайние значения, как обычно). Ход по длине — кривая первого отрезка: ease / easeOut
 * первого ключа и easeIn последнего.
 */
export function constantPathPosition(keys: LayerKeys, local: number, baseX: number, baseY: number, ref: { w: number; h: number }): Pt | null {
  const tb = pathTable(keys, baseX, baseY, ref);
  if (!tb || local < tb.t0 || local >= tb.t1) return null;
  const u = segmentEase(tb.first, tb.last, (local - tb.t0) / (tb.t1 - tb.t0));
  const p = pointAtLength(tb, u * tb.total);
  return { x: p.x / ref.w, y: p.y / ref.h };
}

/**
 * Сгладить путь через точки ключей (MotionPath::through): каждому отрезку x — ручки Безье, касательная в точке —
 * 1/6 линии между соседями (у крайних — до единственного соседа). Ключи y в моменты x дают вторую координату.
 * Нет ключей x, но есть y — x заводится в те же моменты (как withPathBend). Изгиб `bend` снимается.
 */
export function smoothPathThrough(keys: LayerKeys, baseX: number, baseY: number): LayerKeys {
  let xs: KeyPoint[] = keys.x ?? [];
  if (xs.length < 2 && (keys.y?.length ?? 0) >= 2) {
    xs = (keys.y ?? []).map((p) => ({ t: p.t, v: interpolateKeys(keys.x, p.t, baseX), ...(p.ease ? { ease: p.ease } : {}) }));
  }
  if (xs.length < 2) return keys;
  const sortedXs = [...xs].sort((a, b) => a.t - b.t);
  const P = sortedXs.map((p) => ({ x: finite(p.v) ? p.v : baseX, y: interpolateKeys(keys.y, p.t, baseY) }));
  const n = P.length;
  const tan = (i: number): Pt => {
    const a = P[Math.max(0, i - 1)];
    const c = P[Math.min(n - 1, i + 1)];
    return { x: (c.x - a.x) / 6, y: (c.y - a.y) / 6 };
  };
  const r4 = (v: number) => Math.round(Math.max(-HANDLE_LIMIT, Math.min(HANDLE_LIMIT, v)) * 10000) / 10000;
  const next = sortedXs.map((p, i) => {
    const { bend: _b, handles: _h, ...rest } = p;
    if (i >= n - 1) return rest;
    const o = tan(i);
    const into = tan(i + 1);
    return { ...rest, handles: [r4(o.x), r4(o.y), r4(-into.x), r4(-into.y)] as [number, number, number, number] };
  });
  return { ...keys, x: next };
}
