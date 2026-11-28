/**
 * Юзер-человек мем-канала (``style: "meme_user"``) — игрушечная голова той же породы, что Клод и Кодекс (скруглённые
 * блоки, обводка тушью): широкая голова-кирпич телесного цвета, нос-картошка, уши, лохматые тёмно-серые волосы прядями
 * (захлёст — anim/overlap.ts: пряди отстают от головы на 2–4 кадра), седые виски, под головой — шея, плечи пиджака с
 * белым воротником. Лицо — канвас: мелкие глаза-бусины с мешками, морщины, носогубные складки, рот.
 *
 * Поза ``pose: [{t, ease, rise, lean, tilt, turn, nod, squash}]`` — ``rise`` (м) поднимает/опускает всего героя
 * (вылезает из-под стола), ``nod`` — наклон головы (°). Лицо ``face: [{t, expr, look}]``: ``stare`` (по умолчанию —
 * пустой взгляд, тяжёлые веки), ``closed`` (довольно прикрыл глаза), ``wide`` (глаза-кружки), ``smug`` (прищур);
 * ``blinks`` + засеянное моргание; ``voice`` — огибающая: рот открывается чёрным; ``teeth: [{t0, t1}]`` — в эти
 * отрезки во рту видны зубы. ``width`` — ширина головы (м, 0.34).
 */
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { ease, rng, sampleKeys, sampleNumber, type Key } from "./timeline.ts";
import type { Character } from "./character.ts";
import { buildChain, type Chain, type DangleSpec } from "./anim/overlap.ts";

export interface MemeUserSpec {
  id: string;
  style: "meme_user";
  width?: number;
  position?: number[];
  yaw?: number;
  pose?: Key[];
  face?: Key[];
  blinks?: number[];
  autoBlink?: boolean;
  voice?: { fps?: number; start?: number; values?: number[]; gain?: number };
  teeth?: { t0: number; t1: number }[];
  /** Туловище под плечами (м вниз от низа плеч; по умолчанию нет — голова с плечами, как в «работёнке»). */
  torso?: number;
  seed?: number;
  look?: { skin?: string; hair?: string; hairTip?: string; temples?: string; suit?: string; shirt?: string };
}

const D2R = Math.PI / 180;

function mat(c: string, name: string) {
  return new THREE.MeshStandardMaterial({ color: new THREE.Color(c), roughness: 0.85, name });
}

function rbox(w: number, h: number, d: number, r: number, m: THREE.Material) {
  const o = new THREE.Mesh(new RoundedBoxGeometry(w, h, d, 4, Math.min(r, w / 2, h / 2, d / 2)), m);
  o.castShadow = true;
  o.receiveShadow = true;
  return o;
}

/** Лицо (канвас передней грани): только линии и детали — кожа под ним от головы. */
function paintFace(g: CanvasRenderingContext2D, W: number, H: number, st: { expr: string; blink: number; look: number[]; talk: number; teeth: boolean; t: number }) {
  g.clearRect(0, 0, W, H);
  const ink = "#5a2f22", line = "rgba(110,58,40,0.85)";
  g.lineCap = "round";
  g.lineJoin = "round";
  const u = W / 100;
  // Лоб: три волнистые морщины.
  g.strokeStyle = line;
  g.lineWidth = u * 0.7;
  for (let i = 0; i < 3; i++) {
    const y = H * (0.13 + i * 0.045);
    g.beginPath();
    g.moveTo(W * 0.3, y + u);
    g.bezierCurveTo(W * 0.42, y - u * 1.5, W * 0.58, y + u * 1.5, W * 0.7, y);
    g.stroke();
  }
  const ey = H * 0.4;
  const eyes = [W * 0.31, W * 0.69];
  const lk = st.look;
  for (const [i, ex] of eyes.entries()) {
    const side = i === 0 ? -1 : 1;
    // Мешки под глазами: две-три дуги.
    g.strokeStyle = line;
    g.lineWidth = u * 0.6;
    for (let k = 0; k < 3; k++) {
      g.beginPath();
      g.ellipse(ex, ey + u * (2.2 + k * 2.1), u * (6.5 + k * 1.4), u * (2.4 + k * 0.6), 0, 0.15 * Math.PI, 0.85 * Math.PI);
      g.stroke();
    }
    // «Гусиные лапки» у внешнего края.
    for (let k = -1; k <= 1; k++) {
      g.beginPath();
      g.moveTo(ex + side * u * 8, ey + k * u * 1.6);
      g.lineTo(ex + side * u * 12.5, ey + k * u * 3.2);
      g.stroke();
    }
    // Брови: короткие, приподнятые, тёмно-серые.
    g.strokeStyle = "#4b4a50";
    g.lineWidth = u * 1.6;
    g.beginPath();
    const by = ey - u * (st.expr === "wide" ? 12 : 9.5);
    g.moveTo(ex - u * 5.5, by + u * 1.2);
    g.quadraticCurveTo(ex, by - u * 1.4, ex + u * 5.5, by + u * 0.8);
    g.stroke();
    if (st.expr === "wide") {
      // Глаза-кружки: белок кругом, точка-зрачок.
      g.fillStyle = "#ffffff";
      g.strokeStyle = ink;
      g.lineWidth = u * 0.8;
      g.beginPath();
      g.arc(ex, ey, u * 5.2, 0, Math.PI * 2);
      g.fill();
      g.stroke();
      g.fillStyle = "#151215";
      g.beginPath();
      g.arc(ex + lk[0] * u * 2.2, ey - lk[1] * u * 1.6, u * 1.6, 0, Math.PI * 2);
      g.fill();
      continue;
    }
    const closed = st.expr === "closed" ? 1 : st.blink;
    if (closed > 0.6) {
      // Закрытые глаза: дуга века вниз + ресничная складка.
      g.strokeStyle = ink;
      g.lineWidth = u * 0.9;
      g.beginPath();
      g.moveTo(ex - u * 5.2, ey);
      g.quadraticCurveTo(ex, ey + u * 2.2, ex + u * 5.2, ey);
      g.stroke();
      g.beginPath();
      g.moveTo(ex - u * 4.5, ey - u * 1.8);
      g.quadraticCurveTo(ex, ey - u * 0.6, ex + u * 4.5, ey - u * 1.8);
      g.stroke();
      continue;
    }
    // Открытые: белок-миндаль под тяжёлым веком, мелкий чёрный зрачок.
    const lid = st.expr === "smug" ? 0.55 : 0.3;
    const hh = u * 3.3 * (1 - closed);
    // Веко срезает верх белка (кожа — от головы под прозрачным канвасом, цвет не подбираем).
    const lidY = ey - hh + hh * 2 * lid;
    g.save();
    g.beginPath();
    g.ellipse(ex, ey, u * 5, hh, 0, 0, Math.PI * 2);
    g.clip();
    g.beginPath();
    g.rect(ex - u * 6, lidY, u * 12, u * 12);
    g.clip();
    g.fillStyle = "#fbf6ee";
    g.fillRect(ex - u * 6, lidY, u * 12, u * 12);
    g.fillStyle = "#111014";
    g.beginPath();
    g.arc(ex + lk[0] * u * 2.6, ey + u * 0.3 - lk[1] * u * 1.2, u * 1.75, 0, Math.PI * 2);
    g.fill();
    g.restore();
    g.strokeStyle = ink;
    g.lineWidth = u * 0.9;
    g.beginPath();
    g.moveTo(ex - u * 5.4, ey + u * 0.2);
    g.quadraticCurveTo(ex, ey - hh * (1 - 2 * lid) - u * 1.2, ex + u * 5.4, ey + u * 0.2);
    g.stroke();
  }
  // Носогубные складки (от крыльев носа к уголкам рта) и подбородок.
  g.strokeStyle = line;
  g.lineWidth = u * 0.75;
  for (const s of [-1, 1]) {
    g.beginPath();
    g.moveTo(W * 0.5 + s * u * 9, H * 0.6);
    g.quadraticCurveTo(W * 0.5 + s * u * 15, H * 0.72, W * 0.5 + s * u * 12, H * 0.83);
    g.stroke();
    g.beginPath();
    g.moveTo(W * 0.5 + s * u * 18, H * 0.62);
    g.quadraticCurveTo(W * 0.5 + s * u * 22, H * 0.72, W * 0.5 + s * u * 19, H * 0.8);
    g.stroke();
  }
  // Ноздри (под носом-мешем).
  g.fillStyle = "#4a2418";
  for (const s of [-1, 1]) {
    g.beginPath();
    g.ellipse(W * 0.5 + s * u * 3.2, H * 0.63, u * 1.6, u * 1.0, s * 0.3, 0, Math.PI * 2);
    g.fill();
  }
  // Рот: в тишине — короткая волнистая линия уголками вниз; на речи — чёрный «пузырь», с зубами в отрезках teeth.
  const my = H * 0.75, mw = u * 7.5 * (1 + st.talk * 0.15);
  const open = st.talk;
  if (open < 0.06) {
    g.strokeStyle = ink;
    g.lineWidth = u * 1.0;
    g.beginPath();
    g.moveTo(W * 0.5 - mw, my + u * 1.4);
    g.bezierCurveTo(W * 0.5 - mw * 0.4, my - u * 0.6, W * 0.5 + mw * 0.4, my + u * 0.6, W * 0.5 + mw, my + u * 1.4);
    g.stroke();
  } else {
    const mh = u * (1.4 + open * 4.6);
    g.fillStyle = "#120a0c";
    g.beginPath();
    g.ellipse(W * 0.5, my + mh * 0.35, mw, mh, 0, 0, Math.PI * 2);
    g.fill();
    if (st.teeth) {
      g.save();
      g.beginPath();
      g.ellipse(W * 0.5, my + mh * 0.35, mw, mh, 0, 0, Math.PI * 2);
      g.clip();
      g.fillStyle = "#f4efe4";
      g.fillRect(W * 0.5 - mw, my + mh * 0.35 - mh, mw * 2, mh * 0.55);
      g.strokeStyle = "#8a7a70";
      g.lineWidth = u * 0.4;
      for (let k = -3; k <= 3; k++) {
        g.beginPath();
        g.moveTo(W * 0.5 + k * mw * 0.28, my + mh * 0.35 - mh);
        g.lineTo(W * 0.5 + k * mw * 0.28, my + mh * 0.35 - mh * 0.45);
        g.stroke();
      }
      g.restore();
    }
    // Тёмный пузырь — с обводкой губ.
    g.strokeStyle = ink;
    g.lineWidth = u * 0.8;
    g.beginPath();
    g.ellipse(W * 0.5, my + mh * 0.35, mw, mh, 0, 0, Math.PI * 2);
    g.stroke();
  }
}

/** Лохматые волосы: пряди по макушке и чёлке (наклон назад-вверх), седые височные пучки. */
function hairChains(head: THREE.Group, w: number, h: number, d: number, look: NonNullable<MemeUserSpec["look"]>, seed: number): Chain[] {
  const r = rng(seed);
  const out: Chain[] = [];
  const hair = look.hair || "#5e5e66", tip = look.hairTip || "#7a7a84", temples = look.temples || "#d9d8dc";
  const add = (s: Partial<DangleSpec> & { at: number[]; length: number }) => out.push(buildChain(head, { segs: 3, taper: 0.55, color: hair, tip,
    lag: 3, freq: 3.0, damping: 0.3, push: 260, sway: 1.2, seed: out.length, ...s }));
  // Зачёс назад: 3 ряда спереди назад, по 5 широких прядей — лежат по макушке назад и чуть вбок, кончики приподняты.
  for (let row = 0; row < 3; row++) {
    const z = d * (0.36 - row * 0.26);
    const n = 7;
    for (let i = 0; i < n; i++) {
      const x = w * ((i + 0.5) / n - 0.5) * 0.9 + (r() - 0.5) * w * 0.03;
      const len = h * (0.3 + r() * 0.08) * (row === 2 ? 0.85 : 1);
      add({ name: `hair${row}_${i}`, at: [x, h * 0.95, z], dir: [(x / w) * 0.9 + (r() - 0.5) * 0.2, 0.3 + r() * 0.15, -1],
        length: len, width: w * 0.17, depth: w * 0.07, taper: 0.5, lag: 2 + row, segs: 3 });
    }
  }
  // Виски: седые пучки над ушами, торчат вбок.
  for (const s of [-1, 1]) {
    for (let i = 0; i < 2; i++) {
      add({ name: `temple${s}_${i}`, at: [s * w * 0.48, h * (0.62 + i * 0.1), -d * (0.05 + i * 0.12)], dir: [s, 0.35, -0.2], length: h * 0.16,
        width: h * 0.12, depth: w * 0.08, color: temples, tip: "#f2f2f4", segs: 2, lag: 3 });
    }
  }
  return out;
}

export function createMemeUser(spec: MemeUserSpec): Character {
  const look = spec.look || {};
  const w = spec.width ?? 0.34, h = w * 0.9, d = w * 0.8;
  const skin = look.skin || "#f0c393";
  const root = new THREE.Group();
  root.name = `meme_user:${spec.id}`;
  const p = spec.position || [0, 0, 0];
  root.position.set(p[0], p[1], p[2]);
  const baseYaw = spec.yaw ?? 0;
  const riseG = new THREE.Group();
  root.add(riseG);
  const lean = new THREE.Group();
  riseG.add(lean);
  const turn = new THREE.Group();
  lean.add(turn);
  // Плечи пиджака с белым воротником и шея (низ героя — y 0, голова над плечами).
  const shoulderH = w * 0.55;
  const suit = rbox(w * 1.7, shoulderH, w * 0.75, w * 0.18, mat(look.suit || "#2d3048", "user:suit"));
  suit.position.y = shoulderH / 2;
  turn.add(suit);
  if (spec.torso) {
    const body = rbox(w * 1.5, spec.torso, w * 0.7, w * 0.16, mat(look.suit || "#2d3048", "user:suit"));
    body.position.y = -spec.torso / 2 + w * 0.04;
    turn.add(body);
  }
  const collar = rbox(w * 0.62, w * 0.16, w * 0.62, w * 0.06, mat(look.shirt || "#f3f1ec", "user:shirt"));
  collar.position.set(0, shoulderH + w * 0.02, w * 0.02);
  turn.add(collar);
  const neck = rbox(w * 0.4, w * 0.3, w * 0.4, w * 0.12, mat(skin, "user:skin"));
  neck.position.y = shoulderH + w * 0.1;
  turn.add(neck);
  // Голова: группа с пивотом у шеи (кивок).
  const headG = new THREE.Group();
  headG.position.y = shoulderH + w * 0.14;
  turn.add(headG);
  const skinM = mat(skin, "user:skin");
  const head = rbox(w, h, d, w * 0.22, skinM);
  head.position.y = h / 2;
  headG.add(head);
  // Щёки-брыли: чуть шире внизу.
  const jowl = rbox(w * 1.04, h * 0.42, d * 0.92, w * 0.18, skinM);
  jowl.position.set(0, h * 0.25, d * 0.02);
  headG.add(jowl);
  const nose = rbox(w * 0.2, h * 0.2, d * 0.2, w * 0.08, mat("#e8ad7e", "user:nose"));
  nose.position.set(0, h * 0.42, d / 2 + d * 0.06);
  headG.add(nose);
  for (const s of [-1, 1]) {
    const ear = rbox(w * 0.1, h * 0.24, d * 0.2, w * 0.04, skinM);
    ear.position.set(s * (w / 2 + w * 0.03), h * 0.5, -d * 0.02);
    headG.add(ear);
  }
  // Волосяная «шапка» под прядями (макушка и затылок не просвечивают кожей).
  const hairM = mat(look.hair || "#5e5e66", "user:hair");
  const cap = rbox(w * 1.02, h * 0.3, d * 1.02, w * 0.14, hairM);
  cap.position.set(0, h * 0.86, -d * 0.02);
  headG.add(cap);
  const back = rbox(w * 1.02, h * 0.6, d * 0.3, w * 0.12, hairM);
  back.position.set(0, h * 0.62, -d * 0.4);
  headG.add(back);
  const dangles = hairChains(headG, w, h, d, look, spec.seed ?? 5);
  // Лицо: канвас на передней грани (поверх кожи, без света).
  const FW = 512, FH = Math.round(FW * h / w);
  const cv = document.createElement("canvas");
  cv.width = FW;
  cv.height = FH;
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  const face = new THREE.Mesh(new THREE.PlaneGeometry(w * 0.96, h * 0.96), new THREE.MeshBasicMaterial({ map: tex, transparent: true,
    toneMapped: false, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 }));
  face.position.set(0, h / 2, d / 2 + 0.002);
  face.userData.toon = false;
  face.userData.outline = false;
  face.renderOrder = 2;
  headG.add(face);

  const poseKeys = spec.pose || [];
  const faceKeys = (spec.face || []).slice().sort((a, b) => a.t - b.t);
  const num = (t: number, f: string, dflt: number) => sampleNumber(poseKeys, t, f) ?? dflt;
  const blinks: number[] = [];
  {
    const r = rng(spec.seed ?? 5);
    if (spec.autoBlink !== false) for (let t = 1.3 + r() * 1.5; t < 600; t += 2.6 + r() * 2.4) blinks.push(t);
    for (const b of spec.blinks || []) blinks.push(b);
    blinks.sort((a, b) => a - b);
  }
  const blinkAt = (t: number) => {
    for (const b of blinks) {
      if (b > t + 0.2) break;
      const dd = t - b;
      if (dd >= 0 && dd < 0.16) return Math.sin((dd / 0.16) * Math.PI);
    }
    return 0;
  };
  const exprAt = (t: number) => {
    let e = "stare";
    for (const k of faceKeys) if (k.t <= t + 1e-9) e = String(k.expr || "stare");
    return e;
  };
  const lookAt = (t: number): number[] => sampleKeys<number[]>(faceKeys.filter((k) => k.look).map((k) => ({ ...k, ease: k.ease || "outCubic" })), t, "look",
    (a, b, k) => [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k]) ?? [0, 0];
  const voiceAt = (t: number) => {
    const m = spec.voice;
    if (!m?.values?.length) return 0;
    const x = (t - (m.start ?? 0)) * (m.fps ?? 30);
    const i = Math.floor(x);
    if (i < 0 || i >= m.values.length - 1) return 0;
    return Math.max(0, Math.min(1, (m.values[i] + (m.values[i + 1] - m.values[i]) * (x - i)) * (m.gain ?? 1)));
  };
  const g = cv.getContext("2d")!;
  let lastSig = "";
  const ch: Character & { dangles: Chain[] } = {
    id: spec.id,
    root,
    skeletonRoot: root,
    bones: {},
    height: headG.position.y + h,
    head: { up: 0, r: w * 0.6 },
    anchors: { head: headG, body: turn },
    dangles,
    yawAt: (t: number) => baseYaw + num(t, "turn", 0),
    boneWorld(name: string, out = new THREE.Vector3()) {
      root.updateMatrixWorld(true);
      if (name === "head" || name === "Head" || name === "body") return head.getWorldPosition(out);
      return suit.getWorldPosition(out);
    },
    update(t: number) {
      root.rotation.y = baseYaw * D2R;
      riseG.position.y = num(t, "rise", 0);
      lean.rotation.set(num(t, "lean", 0) * D2R, 0, -num(t, "tilt", 0) * D2R);
      turn.rotation.y = num(t, "turn", 0) * D2R;
      headG.rotation.set(num(t, "nod", 0) * D2R, 0, -num(t, "headTilt", 0) * D2R);
      const breathe = 1 + 0.008 * Math.sin(t * 2 * Math.PI * 0.3);
      const sq = num(t, "squash", 1) * breathe;
      headG.scale.set(1 / Math.sqrt(sq), sq, 1 / Math.sqrt(sq));
      const v = voiceAt(t);
      const talk = v < 0.04 ? 0 : ease("outQuad", Math.min(1, v * 1.2));
      const teeth = (spec.teeth || []).some((x) => t >= x.t0 && t < x.t1);
      const expr = exprAt(t);
      const bl = expr === "closed" || expr === "wide" ? 0 : blinkAt(t);
      const lk = lookAt(t);
      const sig = [expr, Math.round(bl * 10), Math.round(talk * 20), Math.round(lk[0] * 40), Math.round(lk[1] * 40), teeth ? 1 : 0].join(",");
      if (sig !== lastSig) {
        lastSig = sig;
        paintFace(g, FW, FH, { expr, blink: bl, look: lk, talk, teeth, t });
        tex.needsUpdate = true;
      }
    },
  };
  ch.update(0);
  return ch;
}
