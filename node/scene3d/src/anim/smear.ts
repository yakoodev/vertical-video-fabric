/**
 * Принципы анимации — подмена модели смазом (replacement smear) на быстрых движениях, на 1–3 кадра:
 *
 * - ``disc`` — «вертушка»: на вращении герой подменяется плоским диском с лопастями в его цветах (зубчатые края);
 * - ``streak`` — «полоса скорости»: белый клин от места, откуда герой рванул, до него (хвост — рваные зубцы);
 * - ``trail`` — «шлейф по земле»: белый рваный след на полу вдоль рывка, гаснет за ``fade`` с.
 *
 * Кадры (``frames``) — при fps слоя (30). Всё — функция t: где смаз и какой он — из положения героя на этот t.
 */
import * as THREE from "three";
import { rng } from "../timeline.ts";

export interface SmearSpec {
  t: number;
  kind: "disc" | "streak" | "trail";
  /** Сколько кадров (fps слоя) держится подмена. */
  frames?: number;
  /** Герой (центр смаза — его корпус); или точка ``at``. */
  char?: string;
  at?: number[];
  /** Полоса/шлейф: откуда (точка) — по умолчанию место героя на ``fromT`` (или за frames до t). */
  from?: number[];
  fromT?: number;
  to?: number[];
  /** Цвета лопастей / полосы. */
  colors?: string[];
  /** Диаметр диска / ширина полосы (м). */
  size?: number;
  /** Прятать героя на время подмены (диск — да, полоса — нет). */
  hide?: boolean;
  /** Диск: нормаль в мире (иначе — лицом к камере), поворот за кадр (°). */
  normal?: number[];
  spin?: number;
  blades?: number;
  /** Шлейф: сколько секунд гаснет после подмены. */
  fade?: number;
  seed?: number;
}

function canvas(w: number, h: number) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  return c;
}

function tex(c: HTMLCanvasElement) {
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 4;
  return t;
}

/** Диск-вертушка: лопасти-спирали с зубчатой кромкой, цвета чередуются. */
export function discCanvas(colors: string[], blades = 8, seed = 3): HTMLCanvasElement {
  const S = 512, c = canvas(S, S), g = c.getContext("2d")!;
  const r = rng(seed), R = S * 0.48, cx = S / 2;
  g.translate(cx, cx);
  for (let b = 0; b < blades; b++) {
    const a0 = (b / blades) * Math.PI * 2, a1 = ((b + 1) / blades) * Math.PI * 2;
    g.fillStyle = colors[b % colors.length];
    g.beginPath();
    g.moveTo(0, 0);
    // Кромка: зубцы, закрученные по ходу вращения.
    const teeth = 7;
    for (let i = 0; i <= teeth; i++) {
      const a = a0 + ((a1 - a0) * i) / teeth;
      const rr = R * (0.9 + 0.1 * (i % 2 ? 1 : 0.4 + r() * 0.3));
      g.lineTo(Math.cos(a) * rr, Math.sin(a) * rr);
    }
    // Внутренняя граница лопасти — спираль к центру (лопасть закручена).
    for (let i = 10; i >= 0; i--) {
      const k = i / 10;
      const a = a1 + (1 - k) * 0.9;
      g.lineTo(Math.cos(a) * R * k, Math.sin(a) * R * k);
    }
    g.closePath();
    g.fill();
  }
  // Зазубренные прожилки — «смазанные» штрихи по кругу.
  g.strokeStyle = "rgba(255,255,255,0.35)";
  g.lineWidth = 3;
  for (let i = 0; i < 26; i++) {
    const a = r() * Math.PI * 2, rr = R * (0.35 + r() * 0.6);
    g.beginPath();
    g.arc(0, 0, rr, a, a + 0.35 + r() * 0.5);
    g.stroke();
  }
  return c;
}

/** Полоса скорости / шлейф: белый клин, у головы толстый, хвост — рваные зубцы (u: 0 — хвост, 1 — голова). */
export function streakCanvas(color = "#ffffff", seed = 5, ragged = 9): HTMLCanvasElement {
  const W = 512, H = 128, c = canvas(W, H), g = c.getContext("2d")!;
  const r = rng(seed);
  g.fillStyle = color;
  g.beginPath();
  g.moveTo(W, H * 0.12);
  g.quadraticCurveTo(W * 1.0, H * 0.5, W, H * 0.88);
  // Нижний край к хвосту — зубцы разной длины.
  for (let i = 1; i <= ragged; i++) {
    const x = W * (1 - i / ragged) * 0.92;
    const y = H * (0.88 - (0.38 * i) / ragged);
    g.lineTo(x + W * 0.04, y);
    g.lineTo(x - W * (0.04 + r() * 0.12), H * 0.5 + (r() - 0.5) * H * 0.4);
  }
  g.lineTo(0, H * 0.5);
  for (let i = ragged; i >= 1; i--) {
    const x = W * (1 - i / ragged) * 0.92;
    const y = H * (0.12 + (0.38 * i) / ragged);
    g.lineTo(x - W * (0.02 + r() * 0.08), y - H * 0.03);
    g.lineTo(x + W * 0.05, y);
  }
  g.closePath();
  g.fill();
  return c;
}

export interface SmearCtx {
  /** Центр героя (корпус) на момент t сцены. */
  center: (id: string, t: number) => THREE.Vector3 | null;
  /** Пол под героем (y). */
  floor: (id: string) => number;
  fps: number;
}

interface Item { spec: SmearSpec; node: THREE.Object3D; mat: THREE.Material & { opacity: number }; geo?: THREE.BufferGeometry }

/** Подмены смазом одной сцены: построить заранее, ставить на каждый t. */
export class Smears {
  items: Item[] = [];

  constructor(specs: SmearSpec[], scene: THREE.Scene, defaultColors: (id?: string) => string[]) {
    for (const s of specs) {
      const colors = s.colors?.length ? s.colors : defaultColors(s.char);
      let node: THREE.Object3D, mat: THREE.MeshBasicMaterial, geo: THREE.BufferGeometry | undefined;
      if (s.kind === "disc") {
        mat = new THREE.MeshBasicMaterial({ map: tex(discCanvas(colors, s.blades ?? 8, s.seed ?? 3)), transparent: true, side: THREE.DoubleSide,
          depthWrite: false, toneMapped: false });
        node = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), mat);
      } else {
        // Полоса и шлейф — белые (как в рисованных драках), свой цвет — colors[0] у события.
        mat = new THREE.MeshBasicMaterial({ map: tex(streakCanvas(s.colors?.[0] || "#ffffff", s.seed ?? 5)), transparent: true, side: THREE.DoubleSide,
          depthWrite: false, toneMapped: false });
        geo = new THREE.BufferGeometry();
        geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(12), 3));
        geo.setAttribute("uv", new THREE.BufferAttribute(new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]), 2));
        geo.setIndex([0, 1, 2, 2, 1, 3]);
        node = new THREE.Mesh(geo, mat);
        node.frustumCulled = false;
      }
      node.userData.toon = false;
      node.userData.outline = false;
      node.renderOrder = 8;
      node.visible = false;
      scene.add(node);
      this.items.push({ spec: s, node, mat, geo });
    }
  }

  /** Окно подмены [t, t + frames/fps). */
  static window(s: SmearSpec, fps: number): [number, number] {
    return [s.t, s.t + (s.frames ?? (s.kind === "disc" ? 3 : 2)) / fps];
  }

  /** Кого прятать на момент t (диск — по умолчанию прячет героя). */
  hidden(t: number, fps: number): Set<string> {
    const out = new Set<string>();
    for (const { spec: s } of this.items) {
      const [a, b] = Smears.window(s, fps);
      if (s.char && t >= a - 1e-6 && t < b - 1e-6 && (s.hide ?? s.kind === "disc")) out.add(s.char);
    }
    return out;
  }

  update(t: number, camera: THREE.Camera, ctx: SmearCtx) {
    for (const it of this.items) {
      const s = it.spec;
      const [a, b] = Smears.window(s, ctx.fps);
      const fade = s.kind === "trail" ? s.fade ?? 0.6 : 0;
      const on = t >= a - 1e-6 && t < b + fade - 1e-6;
      it.node.visible = on;
      if (!on) continue;
      const frame = Math.floor((t - a) * ctx.fps + 1e-4);
      const here = s.at ? new THREE.Vector3(...(s.at as [number, number, number])) : (s.char && ctx.center(s.char, t)) || new THREE.Vector3();
      if (s.kind === "disc") {
        const size = s.size ?? 0.35;
        it.node.position.copy(here);
        // Диск не уходит в пол: низ — не ниже пола героя.
        if (s.char && !s.at) it.node.position.y = Math.max(here.y, ctx.floor(s.char) + size * 0.5 + 0.005);
        if (s.normal) it.node.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), new THREE.Vector3(...(s.normal as [number, number, number])).normalize());
        else it.node.quaternion.copy(camera.quaternion);
        it.node.rotateZ(-(s.spin ?? 47) * (Math.PI / 180) * frame);
        const pop = frame === 0 ? 0.82 : frame === 1 ? 1.06 : 1;
        it.node.scale.setScalar(size * pop);
        it.mat.opacity = 1;
        continue;
      }
      // Полоса / шлейф: от «откуда» до «куда» (голова), ширина — size.
      // Путь рывка: от места героя в начале окна до места в его конце (поза «на двойках» может ещё стоять на старте).
      const end = s.char ? ctx.center(s.char, b + 1e-3) : null;
      const to = s.to ? new THREE.Vector3(...(s.to as [number, number, number])) : end && end.distanceTo(here) > 1e-3 ? end : here.clone();
      const fromT = s.fromT ?? a;
      const from = s.from ? new THREE.Vector3(...(s.from as [number, number, number])) : (s.char && ctx.center(s.char, fromT)) || to.clone().add(new THREE.Vector3(-0.3, 0, 0));
      const w = (s.size ?? 0.16) / 2;
      const pos = it.geo!.getAttribute("position") as THREE.BufferAttribute;
      let side: THREE.Vector3;
      if (s.kind === "trail") {
        // Чуть над полом героя (коврики и плинтусы толщиной до 1 см не прячут след).
        const y = s.char ? ctx.floor(s.char) + 0.012 : Math.min(from.y, to.y);
        from.y = y;
        to.y = y;
        side = new THREE.Vector3().subVectors(to, from).cross(new THREE.Vector3(0, 1, 0)).normalize().multiplyScalar(w);
        it.mat.opacity = t < b ? 1 : Math.max(0, 1 - (t - b) / Math.max(1e-3, fade));
      } else {
        const view = new THREE.Vector3().subVectors(camera.position, to).normalize();
        side = new THREE.Vector3().subVectors(to, from).cross(view).normalize().multiplyScalar(w);
        it.mat.opacity = 1;
      }
      const P = [from.clone().sub(side), to.clone().sub(side), from.clone().add(side), to.clone().add(side)];
      P.forEach((p, i) => pos.setXYZ(i, p.x, p.y, p.z));
      pos.needsUpdate = true;
      it.geo!.computeBoundingSphere();
    }
  }
}
