/**
 * Рисованное лицо «игрушки» (toy.ts) для поз лица (anim/face.ts): плоские фигуры — белки, зрачки, веки, брови, рот,
 * зубы — лежат на шаре головы (точки плоскости лица проецируются на эллипсоид головы, слои чуть над кожей), как
 * мультяшное лицо, нарисованное на голове. Пересобираются только при смене рисунка лица (на двойках), а не на каждом
 * кадре. Без обводки контуров (обводка toon обвела бы каждую деталь), материалы — обычные (toon переведёт в cel).
 *
 * Чистая часть — ``facePolys`` (многоугольники в долях радиуса головы, x — к левому плечу героя, y — вверх).
 */
import * as THREE from "three";
import type { FaceParams } from "./anim/face.ts";

export type Poly = number[][];
/** Слои снизу вверх: rim (тёмный контур рта) → white, inner (нутро рта) → dark (зрачки, линия рта) → teeth → skin (веки) → top (брови, линии век). */
export interface FacePolys { rim: Poly[]; white: Poly[]; inner: Poly[]; dark: Poly[]; teeth: Poly[]; skin: Poly[]; top: Poly[] }

const ell = (cx: number, cy: number, rx: number, ry: number, m = 20): Poly =>
  Array.from({ length: m }, (_, i) => [cx + Math.cos((i / m) * Math.PI * 2) * rx, cy + Math.sin((i / m) * Math.PI * 2) * ry]);

/** Часть эллипса выше прямой y = cut (веко): дуга сверху + прямая снизу. */
function capAbove(cx: number, cy: number, rx: number, ry: number, cut: number, m = 16): Poly | null {
  const k = (cut - cy) / ry;
  if (k >= 1) return null;
  const a0 = Math.asin(Math.max(-1, Math.min(1, k)));
  const out: Poly = [];
  for (let i = 0; i <= m; i++) {
    const a = a0 + ((Math.PI - 2 * a0) * i) / m;
    out.push([cx + Math.cos(a) * rx, cy + Math.sin(a) * ry]);
  }
  return out;
}

/** Полоса вдоль кривой (толщина th(u)), u ∈ [0, 1]. */
function band(pts: Poly, th: (u: number) => number): Poly {
  const L: Poly = [], R: Poly = [];
  for (let i = 0; i < pts.length; i++) {
    const a = pts[Math.max(0, i - 1)], b = pts[Math.min(pts.length - 1, i + 1)];
    let tx = b[0] - a[0], ty = b[1] - a[1];
    const l = Math.hypot(tx, ty) || 1;
    tx /= l;
    ty /= l;
    const w = th(i / (pts.length - 1)) / 2;
    L.push([pts[i][0] - ty * w, pts[i][1] + tx * w]);
    R.push([pts[i][0] + ty * w, pts[i][1] - tx * w]);
  }
  return L.concat(R.reverse());
}

/** Фигуры лица по ручкам (доли радиуса головы R; лицо смотрит на +z, x — к левому плечу героя). */
export function facePolys(p: FaceParams): FacePolys {
  const out: FacePolys = { rim: [], white: [], inner: [], dark: [], teeth: [], skin: [], top: [] };
  for (const i of [0, 1]) {
    const sx = i === 0 ? 1 : -1;
    const cx = sx * 0.34, cy = 0.06;
    const eye = p.eye[i];
    if (eye < 0.05) {
      // Глаза-точки (как без лица): зрачок-точка, без белка, век и бровей не видно.
      out.dark.push(ell(cx + p.look[0] * 0.02 * sx * sx, cy + p.look[1] * 0.02, 0.085 * p.pupil[i], 0.085 * p.pupil[i], 14));
    } else {
      const rx = 0.155 * eye, ry = 0.18 * eye;
      out.white.push(ell(cx, cy, rx, ry, 24));
      const rp = Math.max(0.018, Math.min(rx, ry) * p.pupil[i] * 0.95);
      const room = Math.max(0, Math.min(rx, ry) - rp) * 0.85;
      out.dark.push(ell(cx + p.look[0] * room, cy + p.look[1] * room, rp, rp * 1.08, 16));
      const lid = p.lid[i];
      if (lid > 0.02) {
        const cut = cy + ry - lid * 2 * ry;
        const cap = capAbove(cx, cy, rx * 1.06, ry * 1.06, cut);
        if (cap) {
          out.skin.push(cap);
          const half = Math.sqrt(Math.max(0, 1 - ((cut - cy) / (ry * 1.06)) ** 2)) * rx * 1.06;
          out.top.push(band([[cx - half, cut], [cx, cut - 0.004], [cx + half, cut]], () => 0.03));
        }
      }
    }
    if (p.browShow) {
      // Бровь: над белком (или над точкой), высота и наклон (внутренний край к носу).
      const top = eye < 0.05 ? cy + 0.09 : cy + 0.18 * eye;
      const by = top + 0.11 + p.brow[i] * 0.1;
      const ang = sx * p.browTilt[i];
      const len = 0.17;
      const pts: Poly = [];
      for (let j = 0; j <= 6; j++) {
        const u = j / 6 - 0.5;
        const x = u * 2 * len, y = 0.025 * (1 - 4 * u * u);
        pts.push([cx + x * Math.cos(ang) - y * Math.sin(ang), by + x * Math.sin(ang) + y * Math.cos(ang)]);
      }
      // Толще у внутреннего края (у носа): у левой брови он слева (меньший x).
      out.top.push(band(sx > 0 ? pts : pts.slice().reverse(), (u) => 0.075 - 0.035 * u));
    }
  }
  const m = p.mouth;
  if (m.show) {
    const cy = -0.46, hw = 0.21 * m.w;
    const curve = (u: number) => cy + m.smile * 0.11 * u * u + m.skew * 0.075 * u;
    const N = 14;
    const open = m.open * 0.24;
    if (open < 0.02) {
      const pts: Poly = Array.from({ length: N + 1 }, (_, j) => {
        const u = (j / N) * 2 - 1;
        return [u * hw, curve(u)];
      });
      out.dark.push(band(pts, (u) => 0.018 + 0.022 * Math.sin(Math.PI * u) ** 0.5));
    } else {
      // Узкий рот — круглое «о» (верхняя губа тоже поднимается, края скруглены), широкий — щель-полумесяц.
      const round = Math.max(0, Math.min(1, (0.9 - m.w) / 0.3));
      const rise = 0.18 + 0.4 * round, pw = 0.8 - 0.35 * round;
      const up: Poly = [], lo: Poly = [];
      for (let j = 0; j <= N; j++) {
        const u = (j / N) * 2 - 1, k = 1 - u * u;
        up.push([u * hw, curve(u) + open * rise * k ** pw]);
        lo.push([u * hw, curve(u) - open * k ** pw - 0.012 * k]);
      }
      // Рот: тёмная обводка (чуть шире) → нутро → зубы.
      const rim = up.map(([x, y], j) => [x * 1.06, y + 0.022 * (1 - ((j / N) * 2 - 1) ** 2)]).concat(lo.slice().reverse().map(([x, y], j) => [x * 1.06, y - 0.022 * (1 - (((N - j) / N) * 2 - 1) ** 2)]));
      out.rim.push(rim);
      out.inner.push(up.concat(lo.slice().reverse()));
      if (m.teeth) {
        const tu: Poly = [], tl: Poly = [];
        for (let j = 1; j < N; j++) {
          const u = (j / N) * 2 - 1, k = 1 - u * u;
          const a = curve(u) + open * 0.18 * k, b = curve(u) - open * k ** 0.8;
          tu.push([u * hw * 0.98, a - 0.004]);
          tl.push([u * hw * 0.98, a - (a - b) * (m.smile < -0.3 ? 0.42 : 0.5)]);
        }
        out.teeth.push(tu.concat(tl.reverse()));
        if (m.smile < -0.3) {
          // Оскал: и нижние зубы, щель между рядами.
          const bu: Poly = [], bl: Poly = [];
          for (let j = 2; j < N - 1; j++) {
            const u = (j / N) * 2 - 1, k = 1 - u * u;
            const a = curve(u) + open * 0.18 * k, b = curve(u) - open * k ** 0.8;
            bu.push([u * hw * 0.95, b + (a - b) * 0.38]);
            bl.push([u * hw * 0.95, b + 0.006]);
          }
          out.teeth.push(bu.concat(bl.reverse()));
        }
      }
    }
  }
  return out;
}

/** Лицо на голове игрушки: set(params) — перестроить фигуры. */
export interface ToyFace { group: THREE.Group; set(p: FaceParams): void; last: string }

/**
 * Построить лицо: ``R`` — радиус головы, ``k`` — сплющивание шара головы [x, y, z] (у toy — 0.94, 1, 0.96).
 * Группа — в центре головы, лицом к +z (её прикрепляет к кости головы toy.ts).
 */
export function buildToyFace(R: number, k: number[], colors: { skin: string; ink?: string; white?: string; mouth?: string; teeth?: string }): ToyFace {
  const group = new THREE.Group();
  group.name = "toy:face";
  const mk = (color: string, layer: number) => {
    const m = new THREE.MeshStandardMaterial({ color, roughness: 0.6, metalness: 0 });
    const mesh = new THREE.Mesh(new THREE.BufferGeometry(), m);
    mesh.userData.outline = false;
    mesh.userData.faceLayer = layer;
    mesh.frustumCulled = false;
    mesh.castShadow = false;
    mesh.receiveShadow = true;
    group.add(mesh);
    return mesh;
  };
  const ink = colors.ink || "#17121a";
  const parts = {
    rim: mk(ink, 0),
    white: mk(colors.white || "#f6f3ec", 1),
    inner: mk(colors.mouth || "#5a1418", 1),
    dark: mk(ink, 2),
    teeth: mk(colors.teeth || "#f3eee4", 3),
    skin: mk(colors.skin, 4),
    top: mk(ink, 5),
  };
  // Порядок слоёв над кожей (FacePolys): каждый следующий чуть выше по нормали головы.
  const lift: Record<string, number> = { rim: 0, white: 1, inner: 1, dark: 2, teeth: 3, skin: 4, top: 5 };
  const a = R * k[0], b = R * k[1], c = R * k[2];
  const toGeo = (polys: Poly[], layer: number) => {
    const pos: number[] = [], nrm: number[] = [], idx: number[] = [];
    for (const poly of polys) {
      if (poly.length < 3) continue;
      const v2 = poly.map(([x, y]) => new THREE.Vector2(x, y));
      if (THREE.ShapeUtils.isClockWise(v2)) v2.reverse();
      // Треугольники делятся сеткой (шаг ≤ 0.05 R): плоский большой треугольник ушёл бы под кривую поверхность головы.
      const pts: THREE.Vector2[] = [];
      const tris: number[][] = [];
      for (const [i0, i1, i2] of THREE.ShapeUtils.triangulateShape(v2, [])) {
        const A = v2[i0], B = v2[i1], C = v2[i2];
        const n = Math.max(1, Math.ceil(Math.max(A.distanceTo(B), B.distanceTo(C), C.distanceTo(A)) / 0.05));
        const id: number[][] = [];
        for (let r = 0; r <= n; r++) {
          id.push([]);
          for (let q = 0; q <= n - r; q++) {
            const u = q / n, w = r / n;
            id[r].push(pts.length);
            pts.push(new THREE.Vector2(A.x + (B.x - A.x) * u + (C.x - A.x) * w, A.y + (B.y - A.y) * u + (C.y - A.y) * w));
          }
        }
        for (let r = 0; r < n; r++) {
          for (let q = 0; q < n - r; q++) {
            tris.push([id[r][q], id[r][q + 1], id[r + 1][q]]);
            if (q < n - r - 1) tris.push([id[r][q + 1], id[r + 1][q + 1], id[r + 1][q]]);
          }
        }
      }
      const base = pos.length / 3;
      for (const q of pts) {
        const x = q.x * R, y = q.y * R;
        const zz = 1 - (x / a) ** 2 - (y / b) ** 2;
        const z = c * Math.sqrt(Math.max(0, zz));
        const n = new THREE.Vector3(x / (a * a), y / (b * b), z / (c * c)).normalize();
        // Над кожей: слой × 0.8 % радиуса по нормали (верхние перекрывают нижние).
        const off = R * (0.012 + 0.008 * layer);
        pos.push(x + n.x * off, y + n.y * off, z + n.z * off);
        nrm.push(n.x, n.y, n.z);
      }
      for (const t of tris) idx.push(base + t[0], base + t[1], base + t[2]);
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute("normal", new THREE.Float32BufferAttribute(nrm, 3));
    g.setIndex(idx);
    return g;
  };
  const face: ToyFace = {
    group,
    last: "",
    set(p: FaceParams) {
      const sig = JSON.stringify(p);
      if (sig === face.last) return;
      face.last = sig;
      const P = facePolys(p);
      for (const [name, mesh] of Object.entries(parts)) {
        mesh.geometry.dispose();
        mesh.geometry = toGeo((P as any)[name], lift[name]);
        mesh.visible = (P as any)[name].length > 0;
      }
    },
  };
  return face;
}
