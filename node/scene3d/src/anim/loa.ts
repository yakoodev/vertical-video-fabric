/**
 * Принципы анимации — линия действия (line of action) ключевых поз: одна кривая от опорной стопы через таз и
 * позвоночник к голове (или к ведущей руке, если она вытянута по линии корпуса). Поза «деревянная», когда кривая
 * прямая и вертикальная; живая — дуга C или S, наклон.
 *
 * ```json
 * "animation": {"lineOfAction": {
 *   "exaggeration": 0.6,            // 0 — только мерить; 1 — сильный изгиб (до maxDeg по позвоночнику)
 *   "chars": ["hero"], "shape": "C", "maxDeg": 36,
 *   "keys": [{"t": 1.2, "hold": 0.3, "shape": "S", "dir": -1}],   // ключевые позы; auto — окна poses героя
 *   "auto": true, "ramp": 0.12, "always": false,
 *   "debug": true                    // нарисовать линию на кадре (кривая, суставы, оценка)
 * }}
 * ```
 *
 * Мерим в плоскости кадра (точки костей → экран камеры): прогиб (наибольшее отклонение от хорды / длина), форма
 * I | C | S, наклон хорды от вертикали, «жёсткость» 0..1. Усиление — поворот костей позвоночника вокруг оси взгляда
 * камеры (изгиб виден на экране) на долю maxDeg × exaggeration в сторону уже намеченной дуги (у прямой — в сторону
 * наклона); S — верх позвоночника и шея против низа. Герои на ключах позы (без позвоночника) усиливаются в prepare:
 * lean/tilt ключей в окнах ключевых поз × (1 + exaggeration). Всё — в журнале кадра (``render`` → ``anim.loa``).
 */
import * as THREE from "three";

export interface LoaKey { t: number; char?: string; hold?: number; exaggeration?: number; shape?: "C" | "S"; dir?: number }

export interface LoaSpec {
  exaggeration?: number;
  chars?: string[];
  shape?: "C" | "S";
  dir?: number;
  maxDeg?: number;
  keys?: LoaKey[];
  auto?: boolean;
  ramp?: number;
  always?: boolean;
  debug?: boolean;
  /** Порог «деревянной» позы (жёсткость выше — поза помечается stiff). */
  stiff?: number;
  /** Ведущая рука/опора принудительно: lead — head | hand_l | hand_r, base — foot_l | foot_r. */
  lead?: string;
  base?: string;
}

export interface LoaMeasure { bend: number; signed: number; shape: "I" | "C" | "S"; tilt: number; tiltSigned: number; stiffness: number; len: number }

const r3 = (x: number) => Math.round(x * 1000) / 1000;

/** Мера линии по точкам экрана (снизу вверх): прогиб, форма, наклон, жёсткость. */
export function measureLine(pts: number[][]): LoaMeasure {
  const n = pts.length;
  const a = pts[0], b = pts[n - 1];
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const len = Math.hypot(dx, dy) || 1e-9;
  const ux = dx / len, uy = dy / len;
  const dev: number[] = [];
  for (let i = 1; i < n - 1; i++) dev.push((ux * (pts[i][1] - a[1]) - uy * (pts[i][0] - a[0])) / len);
  let bend = 0, signed = 0;
  for (const d of dev) if (Math.abs(d) > bend) {
    bend = Math.abs(d);
    signed = d;
  }
  const big = dev.filter((d) => Math.abs(d) >= Math.max(0.02, bend * 0.3));
  const shape: LoaMeasure["shape"] = bend < 0.035 ? "I" : big.some((d) => d > 0) && big.some((d) => d < 0) ? "S" : "C";
  const tiltSigned = (Math.atan2(dx, dy) * 180) / Math.PI;
  const tilt = Math.min(90, Math.abs(tiltSigned));
  const curve = Math.min(1, bend / 0.12);
  const vert = Math.cos((tilt * Math.PI) / 180);
  const stiffness = (1 - curve) * (0.55 + 0.45 * vert);
  return { bend: r3(bend), signed: r3(signed), shape, tilt: Math.round(tilt * 10) / 10, tiltSigned: Math.round(tiltSigned * 10) / 10, stiffness: r3(stiffness), len: r3(len) };
}

/** Сколько и куда гнуть: итог (°, со знаком: + — по часовой на экране, дуга выгибается влево) по мере позы. */
export function pushAngle(m: LoaMeasure, exaggeration: number, opts: { dir?: number; maxDeg?: number } = {}): number {
  if (!(exaggeration > 0)) return 0;
  const dir = opts.dir ? Math.sign(opts.dir) : Math.abs(m.signed) > 0.015 ? Math.sign(m.signed) : m.tiltSigned >= 0 ? 1 : -1;
  return dir * exaggeration * (opts.maxDeg ?? 36) * (0.35 + 0.65 * m.stiffness);
}

/** Вес ключевой позы на t: 1 в холде вокруг ключа, плавный край ramp (smoothstep). */
export function keyWeight(t: number, k: { t: number; hold?: number }, ramp = 0.12): number {
  const h = (k.hold ?? 0.2) / 2;
  const d = Math.abs(t - k.t) - h;
  if (d <= 0) return 1;
  if (d >= ramp) return 0;
  const x = 1 - d / ramp;
  return x * x * (3 - 2 * x);
}

/** Окна ключевых поз: явные ключи + (auto) окна poses героя. */
export function loaKeys(spec: LoaSpec, id: string, poses?: { start: number; end: number }[]): LoaKey[] {
  const out = (spec.keys || []).filter((k) => !k.char || k.char === id);
  if (spec.auto) for (const p of poses || []) out.push({ t: (p.start + p.end) / 2, hold: Math.max(0, p.end - p.start) });
  return out;
}

/** Герои на ключах позы: lean/tilt ключей в окнах ключевых поз × (1 + exaggeration) (до создания героя). */
export function exaggeratePoseKeys<K extends Record<string, any>>(keys: K[], spec: LoaSpec, id: string): K[] {
  const ex = spec.exaggeration ?? 0;
  if (!(ex > 0) || !keys?.length) return keys;
  const ks = loaKeys(spec, id);
  return keys.map((k) => {
    const w = spec.always ? 1 : Math.max(0, ...ks.map((q) => keyWeight(k.t, q, spec.ramp ?? 0.12)));
    if (w <= 0) return k;
    const o: Record<string, any> = { ...k };
    for (const f of ["lean", "tilt"]) if (typeof o[f] === "number") o[f] = Math.round(o[f] * (1 + ex * w) * 1000) / 1000;
    return o as K;
  });
}

// --------------------------------------------------------------------------- кости → линия

const SPINE = ["pelvis", "spine_01", "spine_02", "spine_03", "neck_01", "Head"];
const LEG = (s: string) => [`foot_${s}`, `calf_${s}`, `thigh_${s}`];
const ARM = (s: string) => [`upperarm_${s}`, `lowerarm_${s}`, `hand_${s}`];

interface CharLike { root: THREE.Object3D; bones: Record<string, THREE.Bone>; boneWorld(n: string, out?: THREE.Vector3): THREE.Vector3 }

export interface LoaFrame { shape: string; bend: number; stiffness: number; tilt: number; lead: string; push: number; stiff: boolean; after?: { shape: string; bend: number; stiffness: number } }

const tmpQ = new THREE.Quaternion(), tmpQ2 = new THREE.Quaternion();

function rotateWorld(b: THREE.Object3D, axis: THREE.Vector3, ang: number) {
  if (!b.parent || !ang) return;
  b.parent.getWorldQuaternion(tmpQ);
  b.getWorldQuaternion(tmpQ2);
  const q = new THREE.Quaternion().setFromAxisAngle(axis, ang);
  b.quaternion.copy(tmpQ.invert().multiply(q).multiply(tmpQ2));
  b.updateMatrixWorld(true);
}

/** Есть ли у героя позвоночник для линии (скелет Quaternius / UE-манекен). */
export function hasSpine(ch: CharLike): boolean {
  return SPINE.every((n) => ch.bones[n]) && ["l", "r"].every((s) => LEG(s).every((n) => ch.bones[n]));
}

/** Цепочка костей линии снизу вверх: опорная стопа → таз → позвоночник → голова или ведущая рука. */
export function chainFor(ch: CharLike, cam: THREE.Camera, spec: LoaSpec): { names: string[]; lead: string } {
  const scr = (n: string) => ch.boneWorld(n, new THREE.Vector3()).project(cam);
  const base = spec.base || (scr("foot_l").y <= scr("foot_r").y ? "foot_l" : "foot_r");
  const side = base.endsWith("_r") ? "r" : "l";
  const legPart = LEG(side);
  let top = SPINE.slice(1);
  let lead = spec.lead || "head";
  if (!spec.lead) {
    // Рука ведёт, если вытянута дальше головы от таза и почти по линии корпуса (угол < 50°).
    const pv = scr("pelvis"), hd = scr("Head");
    const toHead = new THREE.Vector2(hd.x - pv.x, hd.y - pv.y);
    for (const s of ["l", "r"]) {
      if (!ch.bones[`hand_${s}`]) continue;
      const h = scr(`hand_${s}`);
      const v = new THREE.Vector2(h.x - pv.x, h.y - pv.y);
      if (v.length() > toHead.length() * 1.1 && v.angleTo(toHead) < (50 * Math.PI) / 180) lead = `hand_${s}`;
    }
  }
  if (lead.startsWith("hand_")) top = ["spine_01", "spine_02", "spine_03", ...ARM(lead.slice(-1))];
  return { names: [...legPart, "pelvis", ...top], lead: `${base}→${lead}` };
}

function screenPts(ch: CharLike, names: string[], cam: THREE.PerspectiveCamera): number[][] {
  return names.map((n) => {
    const p = ch.boneWorld(n, new THREE.Vector3()).project(cam);
    return [p.x * cam.aspect, p.y];
  });
}

export class LineOfAction {
  overlay: { canvas: HTMLCanvasElement; g: CanvasRenderingContext2D; tex: THREE.CanvasTexture; mesh: THREE.Mesh } | null = null;
  last: Record<string, LoaFrame> = {};
  private pts: Record<string, number[][]> = {};
  spec: LoaSpec;

  constructor(spec: LoaSpec, scene: THREE.Scene, viewAspect: number) {
    this.spec = spec;
    if (spec.debug) {
      const canvas = document.createElement("canvas");
      canvas.width = 720;
      canvas.height = Math.round(720 / viewAspect);
      const g = canvas.getContext("2d")!;
      const tex = new THREE.CanvasTexture(canvas);
      tex.colorSpace = THREE.SRGBColorSpace;
      const mesh = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthTest: false, depthWrite: false, toneMapped: false, fog: false }));
      mesh.renderOrder = 40;
      mesh.frustumCulled = false;
      mesh.userData.toon = false;
      mesh.userData.outline = false;
      mesh.name = "loa:debug";
      scene.add(mesh);
      this.overlay = { canvas, g, tex, mesh };
    }
  }

  /** Мерить (и усиливать в окнах ключевых поз) всех героев со скелетом; ``ct(id)`` — время героя (на двойках). */
  update(characters: Record<string, CharLike>, cam: THREE.PerspectiveCamera, ct: (id: string) => number, poses: (id: string) => { start: number; end: number }[] | undefined) {
    const s = this.spec;
    this.last = {};
    this.pts = {};
    cam.updateMatrixWorld(true);
    const axis = cam.getWorldDirection(new THREE.Vector3());
    for (const [id, ch] of Object.entries(characters)) {
      if (s.chars?.length && !s.chars.includes(id)) continue;
      if (!ch.root.visible || !hasSpine(ch)) continue;
      ch.root.updateMatrixWorld(true);
      const { names, lead } = chainFor(ch, cam, s);
      const m = measureLine(screenPts(ch, names, cam));
      const tc = ct(id);
      const keys = loaKeys(s, id, poses(id));
      let w = s.always ? 1 : 0, key: LoaKey | null = null;
      for (const k of keys) {
        const kw = keyWeight(tc, k, s.ramp ?? 0.12);
        if (kw > w) {
          w = kw;
          key = k;
        }
      }
      const ex = (key?.exaggeration ?? s.exaggeration ?? 0) * w;
      const shape = key?.shape || s.shape || "C";
      const deg = pushAngle(m, ex, { dir: key?.dir ?? s.dir, maxDeg: s.maxDeg });
      const out: LoaFrame = { shape: m.shape, bend: m.bend, stiffness: m.stiffness, tilt: m.tilt, lead, push: Math.round(deg * 10) / 10,
        stiff: m.stiffness >= (s.stiff ?? 0.6) };
      if (deg) {
        const rad = (deg * Math.PI) / 180;
        // C — весь позвоночник гнётся в одну сторону (шея продолжает дугу); S — верх и шея обратно низу.
        const plan: [string, number][] = shape === "S"
          ? [["spine_01", 0.45], ["spine_02", 0.45], ["spine_03", -0.5], ["neck_01", -0.6]]
          : [["spine_01", 0.3], ["spine_02", 0.3], ["spine_03", 0.25], ["neck_01", 0.15]];
        for (const [n, k] of plan) rotateWorld(ch.bones[n], axis, rad * k);
        ch.root.updateMatrixWorld(true);
        const after = measureLine(screenPts(ch, names, cam));
        out.after = { shape: after.shape, bend: after.bend, stiffness: after.stiffness };
      }
      this.pts[id] = screenPts(ch, names, cam);
      this.last[id] = out;
    }
    if (this.overlay) this.draw(cam);
  }

  private draw(cam: THREE.PerspectiveCamera) {
    const { canvas, g, tex, mesh } = this.overlay!;
    const W = canvas.width, H = canvas.height;
    g.clearRect(0, 0, W, H);
    const px = (p: number[]) => [W / 2 + (p[0] / cam.aspect) * (W / 2), H / 2 - p[1] * (H / 2)];
    for (const [id, pts] of Object.entries(this.pts)) {
      const info = this.last[id];
      const q = pts.map(px);
      const color = info.stiff ? "#ff3b3b" : info.shape === "I" ? "#ffb21e" : "#27e08a";
      // Гладкая кривая через середины отрезков (квадратичные сплайны), тёмная подложка — читается на любом фоне.
      const path = () => {
        g.beginPath();
        g.moveTo(q[0][0], q[0][1]);
        for (let i = 1; i < q.length - 1; i++) {
          const mx = (q[i][0] + q[i + 1][0]) / 2, my = (q[i][1] + q[i + 1][1]) / 2;
          g.quadraticCurveTo(q[i][0], q[i][1], mx, my);
        }
        g.lineTo(q[q.length - 1][0], q[q.length - 1][1]);
      };
      g.lineCap = "round";
      g.lineJoin = "round";
      path();
      g.strokeStyle = "rgba(10,8,14,0.85)";
      g.lineWidth = 11;
      g.stroke();
      path();
      g.strokeStyle = color;
      g.lineWidth = 5;
      g.stroke();
      // Хорда — тонким пунктиром: видно, насколько дуга отходит от прямой.
      g.setLineDash([8, 8]);
      g.beginPath();
      g.moveTo(q[0][0], q[0][1]);
      g.lineTo(q[q.length - 1][0], q[q.length - 1][1]);
      g.strokeStyle = "rgba(255,255,255,0.7)";
      g.lineWidth = 2;
      g.stroke();
      g.setLineDash([]);
      for (const p of q) {
        g.beginPath();
        g.arc(p[0], p[1], 5, 0, Math.PI * 2);
        g.fillStyle = "#ffffff";
        g.fill();
        g.lineWidth = 2;
        g.strokeStyle = "#111";
        g.stroke();
      }
      const top = q[q.length - 1];
      const label = `${info.shape} ${info.bend.toFixed(2)} · жёсткость ${info.stiffness.toFixed(2)}${info.push ? ` · ${info.push > 0 ? "+" : ""}${info.push}°` : ""}`;
      g.font = "bold 22px sans-serif";
      const tw = g.measureText(label).width;
      const lx = Math.max(8, Math.min(W - tw - 18, top[0] - tw / 2)), ly = Math.max(30, top[1] - 26);
      g.fillStyle = "rgba(10,8,14,0.8)";
      g.fillRect(lx - 6, ly - 22, tw + 12, 30);
      g.fillStyle = color;
      g.fillText(label, lx, ly);
    }
    tex.needsUpdate = true;
    const d = Math.max(cam.near * 4, 0.05);
    const hh = 2 * d * Math.tan((cam.fov * Math.PI) / 360);
    mesh.position.copy(cam.position).addScaledVector(cam.getWorldDirection(new THREE.Vector3()), d);
    mesh.quaternion.copy(cam.quaternion);
    mesh.scale.set(hh * cam.aspect, hh, 1);
  }
}
