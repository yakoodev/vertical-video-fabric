/**
 * Принципы анимации — захлёст (overlapping action / follow-through): волосы, ушки, одежда, антенны и брелоки
 * отстают от тела на 2–4 кадра и доходят с перелётом после его остановки.
 *
 * Цепочка (``Chain``) — сегменты-пряди от точки крепления на якоре героя. Каждый сегмент i следует за телом с
 * запаздыванием lag·(i+1)/n через пружину (частота freq, затухание damping): F_i'' = ω²(B(t − lag_i) − F_i) − 2ζωF_i'.
 * B — «привод» тела из ключей позы (наклон, поворот, крен, подскок, перемещение), F_i — где был бы сегмент; разница
 * F_i − B — изгиб сегмента относительно тела (повороты — градусы, перемещения — × push град/м).
 *
 * Всё — функция t: пружина каждый кадр заново прогоняется по сетке 1/120 с от t − 1 с (из покоя), привод берётся из
 * ключей (а не из прошлых кадров) — кадры рендерятся в любом порядке и одинаково. Сегменты — не вложенные группы,
 * а дети якоря: положение и поворот каждого считаются явно (поворот — в осях якоря, не накапливает кривизну пряди).
 */
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { sampleKeys, type Key } from "../timeline.ts";

const D2R = Math.PI / 180;

export interface DangleSpec {
  /** Якорь героя (ch.anchors: body | head); по умолчанию body. */
  anchor?: string;
  /** Точка крепления в осях якоря (м). */
  at: number[];
  /** Направление пряди в покое (в осях якоря), по умолчанию вверх. */
  dir?: number[];
  length: number;
  segs?: number;
  width?: number;
  depth?: number;
  /** Сужение к кончику (0 — нет, 0.7 — кончик в 0.3 ширины). */
  taper?: number;
  color?: string;
  tip?: string;
  shape?: "box" | "cone";
  /** Запаздывание кончика (кадры при 30 к/с). */
  lag?: number;
  /** Пружина: частота (Гц) и затухание ζ (меньше — больше перелёт). */
  freq?: number;
  damping?: number;
  /** Сила реакции на повороты корпуса (1) и на перемещения (град/м). */
  gain?: number;
  push?: number;
  /** Лёгкое покачивание (град) и его частота (Гц). */
  sway?: number;
  swayHz?: number;
  /** Предел изгиба сустава (град). */
  max?: number;
  seed?: number;
  name?: string;
}

export interface Chain {
  spec: DangleSpec;
  anchor: THREE.Object3D;
  segs: THREE.Group[];
  lens: number[];
  rest: THREE.Quaternion;
}

/** Привод тела: [наклон X°, поворот Y°, крен Z°, x, y, z (м)] на момент t героя. */
export type Drive = (t: number) => number[];

const box = (w: number, h: number, d: number) => new RoundedBoxGeometry(w, h, d, 2, Math.min(w, h, d) * 0.35);

/** Построить прядь на якоре (сегменты — дети якоря; положение — в solve). */
export function buildChain(anchor: THREE.Object3D, spec: DangleSpec): Chain {
  const n = Math.max(1, spec.segs ?? 3);
  const len = spec.length / n;
  const w = spec.width ?? spec.length * 0.35, d = spec.depth ?? w * 0.8, taper = spec.taper ?? 0.5;
  const base = new THREE.Color(spec.color || "#3b3b40"), tipC = new THREE.Color(spec.tip || spec.color || "#3b3b40");
  const segs: THREE.Group[] = [];
  const lens: number[] = [];
  for (let i = 0; i < n; i++) {
    const k0 = 1 - taper * (i / n), k1 = 1 - taper * ((i + 1) / n);
    const g = new THREE.Group();
    g.name = `dangle:${spec.name || "strand"}:${i}`;
    const col = base.clone().lerp(tipC, (i + 0.5) / n);
    const mat = new THREE.MeshStandardMaterial({ color: col, roughness: 0.75, name: `dangle:${spec.name || "strand"}` });
    const geo = spec.shape === "cone" ? new THREE.CylinderGeometry((w * k1) / 2, (w * k0) / 2, len * 1.08, 8) : box(w * (k0 + k1) / 2, len * 1.1, d * (k0 + k1) / 2);
    geo.translate(0, len / 2, 0);
    const m = new THREE.Mesh(geo, mat);
    m.castShadow = true;
    m.receiveShadow = true;
    g.add(m);
    anchor.add(g);
    segs.push(g);
    lens.push(len);
  }
  const dir = new THREE.Vector3(...((spec.dir || [0, 1, 0]) as [number, number, number])).normalize();
  const rest = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir);
  const c: Chain = { spec, anchor, segs, lens, rest };
  pose(c, segs.map(() => [0, 0, 0]));
  return c;
}

const tmpQ = new THREE.Quaternion(), tmpE = new THREE.Euler(), tmpV = new THREE.Vector3();

/** Поставить сегменты: offs[i] — изгиб сегмента i от тела [x°, y°, z°] (в осях якоря). */
function pose(c: Chain, offs: number[][]) {
  const at = c.spec.at;
  const p = new THREE.Vector3(at[0], at[1], at[2]);
  for (let i = 0; i < c.segs.length; i++) {
    const o = offs[i];
    tmpE.set(o[0] * D2R, o[1] * D2R, o[2] * D2R, "XYZ");
    tmpQ.setFromEuler(tmpE).multiply(c.rest);
    c.segs[i].position.copy(p);
    c.segs[i].quaternion.copy(tmpQ);
    p.add(tmpV.set(0, c.lens[i], 0).applyQuaternion(tmpQ));
  }
}

/** Привод из ключей позы: поля → каналы (lean → X, turn → Y, tilt → −Z, hop/rise → y) + перемещение героя. */
export function poseDrive(keys: Key[], time: (t: number) => number, opts: { hopScale?: number; move?: Key[]; yaw?: number;
  map?: Record<string, [number, number]> } = {}): Drive {
  const map = opts.map || { lean: [0, 1], nod: [0, 1], turn: [1, 1], tilt: [2, -1], hop: [4, opts.hopScale ?? 1], rise: [4, 1] };
  const lists = Object.entries(map).map(([f, [ch, k]]) => ({ ch, k, list: keys.filter((x) => typeof x[f] === "number"), f }))
    .filter((x) => x.list.length);
  const move = opts.move?.filter((k) => k.position) || [];
  const cy = Math.cos((opts.yaw ?? 0) * D2R), sy = Math.sin((opts.yaw ?? 0) * D2R);
  return (t0: number) => {
    const t = time(t0);
    const out = [0, 0, 0, 0, 0, 0];
    for (const l of lists) out[l.ch] += (sampleKeys<number>(l.list, t, l.f, (a, b, k) => a + (b - a) * k) ?? 0) * l.k;
    if (move.length) {
      const p = sampleKeys<number[]>(move, t, "position", (a, b, k) => a.map((v, i) => v + (b[i] - v) * k))!;
      // В оси героя: x — вправо от него, z — вперёд.
      out[3] += p[0] * cy - p[2] * sy;
      out[4] += p[1];
      out[5] += p[0] * sy + p[2] * cy;
    }
    return out;
  };
}

const DT = 1 / 120, WIN = 1.0;

/**
 * Решатель захлёста героя: все его цепочки, общий привод. ``update(t)`` — t сцены (привод сам знает время героя);
 * ``step`` — ступенька результата (поза «на двойках»: изгиб меняется на тех же кадрах, что и тело).
 */
export class OverlapRig {
  chains: Chain[] = [];
  constructor(public drive: Drive, public step: (t: number) => number = (t) => t) {}

  add(c: Chain) {
    this.chains.push(c);
  }

  update(tScene: number) {
    if (!this.chains.length) return;
    const t = this.step(tScene);
    const maxLag = Math.max(...this.chains.map((c) => (c.spec.lag ?? 3) / 30));
    const t0 = t - WIN - maxLag;
    const N = Math.ceil((WIN + maxLag) / DT) + 1;
    const B: number[][] = new Array(N);
    for (let i = 0; i < N; i++) B[i] = this.drive(t0 + i * DT);
    const at = (tt: number, ch: number) => {
      const x = (tt - t0) / DT;
      const i = Math.max(0, Math.min(N - 2, Math.floor(x)));
      const f = Math.max(0, Math.min(1, x - i));
      return B[i][ch] + (B[i + 1][ch] - B[i][ch]) * f;
    };
    const now = B[N - 1];
    // Канал не менялся всё окно — изгиба от него нет (не гоняем пружину).
    const flat = [0, 1, 2, 3, 4, 5].map((ch) => B.every((b) => Math.abs(b[ch] - now[ch]) < 1e-7));
    for (const c of this.chains) {
      const s = c.spec;
      const n = c.segs.length;
      const w = 2 * Math.PI * (s.freq ?? 3.2), z = s.damping ?? 0.32;
      const gain = s.gain ?? 1, push = s.push ?? 350, lim = s.max ?? 40;
      const offs: number[][] = [];
      let prev = [0, 0, 0];
      for (let i = 0; i < n; i++) {
        const lag = ((s.lag ?? 3) / 30) * ((i + 1) / n);
        const F = [0, 0, 0, 0, 0, 0];
        for (let ch = 0; ch < 6; ch++) {
          if (flat[ch]) continue;
          let x = at(t - WIN - lag, ch), v = 0;
          const steps = Math.round(WIN / DT);
          for (let k = 1; k <= steps; k++) {
            const tt = t - WIN + k * DT;
            const a = w * w * (at(tt - lag, ch) - x) - 2 * z * w * v;
            v += a * DT;
            x += v * DT;
          }
          F[ch] = x - now[ch];
        }
        // Изгиб от тела: повороты — как есть, перемещения — в наклон пряди (подъём → назад, вбок → в другую сторону).
        const sway = (s.sway ?? 0) * Math.sin(2 * Math.PI * (s.swayHz ?? 0.6) * t + (s.seed ?? 0) * 1.7 + i * 0.6);
        const tot = [gain * F[0] + push * (F[5] + 0.6 * F[4]) + sway, gain * F[1] * 0.6, gain * F[2] - push * F[3] + sway * 0.5];
        const local = tot.map((v, j) => Math.max(-lim, Math.min(lim, v - prev[j])) + prev[j]);
        offs.push(local);
        prev = local;
      }
      pose(c, offs);
    }
  }
}
