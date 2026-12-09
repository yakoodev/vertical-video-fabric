/**
 * Траектория позиции между ключами: дуга (`bend`) или кривая Безье (`handles`) вместо прямой.
 *
 * Поля живут у точки ключа `x` и действуют на отрезок до следующей точки `x` — сразу по обеим осям: начало
 * отрезка — (x точки, y в её момент), конец — (x следующей, y в её момент); ключи `y` внутри отрезка не
 * читаются. Ход по кривой — ease точки x (как у прямой), скорость по длине ровная (дуга — по углу, Безье — по
 * таблице длин). Перелёт кривой (spring, outBack) уводит точку дальше по той же кривой. Считается в px опорного
 * кадра: дуга остаётся дугой окружности при любом соотношении сторон.
 */
import { DEFAULT_EASE, ease } from "./easing";
import { interpolateKeys } from "./keys";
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
  const u = ease(a.ease ?? DEFAULT_EASE, span > 0 ? (local - a.t) / span : 1);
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
