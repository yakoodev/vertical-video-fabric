/**
 * Кодекс-облако (``style: "kodex2", variant: "h"``) — коллега Клода той же игрушечной породы, но тело — пухлое облако
 * из логотипа Codex: семь «шариков» по контуру, выдавленные подушкой (мягкая фаска), градиент сиреневый сверху-слева →
 * синий снизу-справа; на морде белые «>_» (шеврон — глаз, курсор — рот). Ручки-обрубки и две короткие ножки — от
 * зверька critter.ts (тот же скелет позы, что у Клода и вариантов F/G).
 *
 * Лицо: ``calm`` — «>_» (шеврон моргает, складываясь в черту), ``closed`` — «- -», ``smile`` — «^_», ``wide`` — шеврон
 * крупнее. Речь — курсор «_» растёт по огибающей голоса (как у терминального варианта A).
 */
import * as THREE from "three";
import { buildCritter, CP } from "./critter.ts";
import type { FacePaint, Kodex2Spec, Rig } from "./kodex2.ts";

/** Шарики облака в долях ширины корпуса: [x, y, r] от центра (y вверх). */
const LOBES: number[][] = [
  [0, 0.04, 0.3], [-0.29, 0.0, 0.2], [0.29, -0.01, 0.2], [-0.17, 0.2, 0.21], [0.13, 0.23, 0.23],
  [-0.18, -0.19, 0.19], [0.17, -0.2, 0.2], [0.0, -0.24, 0.17],
];

/** Контур облака: для луча из центра — дальняя точка объединения кругов (облако «звёздное» от центра). */
function cloudOutline(n = 160): THREE.Vector2[] {
  const pts: THREE.Vector2[] = [];
  for (let i = 0; i < n; i++) {
    const a = (i / n) * Math.PI * 2;
    const dx = Math.cos(a), dy = Math.sin(a);
    let best = 0;
    for (const [cx, cy, r] of LOBES) {
      // |c + s·d − c_i| = r → s² − 2s(d·c_i) + |c_i|² − r² = 0 (центр облака в 0).
      const b = dx * cx + dy * cy;
      const disc = b * b - (cx * cx + cy * cy - r * r);
      if (disc >= 0) best = Math.max(best, b + Math.sqrt(disc));
    }
    pts.push(new THREE.Vector2(dx * best, dy * best));
  }
  return pts;
}

/** Высота контура (доли ширины) — для пропорций корпуса. */
function outlineBox(pts: THREE.Vector2[]) {
  const b = new THREE.Box2().setFromPoints(pts);
  return { w: b.max.x - b.min.x, h: b.max.y - b.min.y, minY: b.min.y, cx: (b.max.x + b.min.x) / 2 };
}

const TOP = new THREE.Color("#b7a8ff"), BOT = new THREE.Color("#3e55f2");

/** Тело-подушка: контур облака, выдавленный с мягкой фаской; градиент по высоте и чуть по диагонали (светлее слева). */
function cloudGeometry(S: number, depth: number): { geo: THREE.BufferGeometry; h: number } {
  const pts = cloudOutline();
  const box = outlineBox(pts);
  const k = 1 / box.w; // контур → ширина 1
  const shape = new THREE.Shape(pts.map((p) => new THREE.Vector2((p.x - box.cx) * k * S, (p.y - box.minY) * k * S)));
  const bev = depth * 0.42;
  const geo = new THREE.ExtrudeGeometry(shape, { depth: depth - 2 * bev, bevelEnabled: true, bevelThickness: bev, bevelSize: bev * 0.75,
    bevelSegments: 6, curveSegments: 4, steps: 1 });
  geo.translate(0, 0, -(depth - 2 * bev) / 2);
  geo.computeVertexNormals();
  geo.computeBoundingBox();
  const bb = geo.boundingBox!;
  const pos = geo.attributes.position;
  const col = new Float32Array(pos.count * 3);
  const c = new THREE.Color();
  for (let i = 0; i < pos.count; i++) {
    const y = (pos.getY(i) - bb.min.y) / (bb.max.y - bb.min.y);
    const x = (pos.getX(i) - bb.min.x) / (bb.max.x - bb.min.x);
    c.copy(BOT).lerp(TOP, Math.max(0, Math.min(1, y * 0.8 + (1 - x) * 0.3 - 0.05)));
    col.set([c.r, c.g, c.b], i * 3);
  }
  geo.setAttribute("color", new THREE.BufferAttribute(col, 3));
  return { geo, h: box.h * k };
}

/** Морда: белые «>_» без экрана (прямо по облаку). */
const paintPrompt: FacePaint = (g, W, H, expr, blink, talk, look, t) => {
  g.clearRect(0, 0, W, H);
  const cx = W * 0.5 + look[0] * W * 0.03, cy = H * 0.52 - look[1] * H * 0.03;
  const k = H * 0.17;
  g.save();
  g.strokeStyle = "#ffffff";
  g.fillStyle = "#ffffff";
  g.lineCap = "round";
  g.lineJoin = "round";
  g.lineWidth = k * 0.3;
  g.shadowColor = "rgba(30,40,120,0.35)";
  g.shadowBlur = k * 0.12;
  const lx = cx - W * 0.13;
  const s = expr === "wide" ? 1.25 : 1;
  if (expr === "closed") {
    g.beginPath();
    g.moveTo(lx - k * 0.4, cy);
    g.lineTo(lx + k * 0.4, cy);
    g.stroke();
  } else if (expr === "smile") {
    g.beginPath();
    g.moveTo(lx - k * 0.42, cy + k * 0.2);
    g.lineTo(lx, cy - k * 0.25);
    g.lineTo(lx + k * 0.42, cy + k * 0.2);
    g.stroke();
  } else {
    const op = Math.max(0.12, 1 - blink);
    g.beginPath();
    g.moveTo(lx - k * 0.36 * s, cy - k * 0.5 * s * op);
    g.lineTo(lx + k * 0.36 * s, cy);
    g.lineTo(lx - k * 0.36 * s, cy + k * 0.5 * s * op);
    g.stroke();
  }
  // Курсор «_»: на речи растёт вверх; в тишине — ровная чёрточка (не мигает: «каменное лицо»).
  const cw = k * 1.15, ch = k * (0.26 + talk * 0.95);
  const x0 = cx + W * 0.03, y1 = cy + k * 0.5;
  g.beginPath();
  g.roundRect(x0, y1 - ch, cw, ch, k * 0.1);
  g.fill();
  g.restore();
};

/** Риг облака для createKodex2 (вариант H). */
export function cloudRig(S: number, spec: Kodex2Spec = {} as Kodex2Spec): Rig {
  const depth = 0.46;
  const { geo, h } = cloudGeometry(S, depth * S);
  const dims = { bodyW: 1, bodyH: h, bodyD: depth, radius: 0.2, legH: 0.12, legW: 0.15, legD: 0.22, legX: [-0.2, 0.2], legRad: 0.05,
    armW: 0.16, armH: 0.17, armD: 0.24, armY: 0.36, armRad: 0.07 };
  const tone = { body: "#6f7cf6", shade: "#4b5ce6", ...(spec.tone || {}) };
  const parts = buildCritter(S, tone.body, tone.shade, dims, 0);
  const P = { ...CP, ...dims };
  parts.body.geometry.dispose();
  parts.body.geometry = geo;
  parts.body.position.y = 0;
  const m = (parts.body.material as THREE.MeshStandardMaterial).clone();
  m.color.set("#ffffff");
  m.vertexColors = true;
  m.emissive = new THREE.Color("#1a1f5a");
  m.emissiveIntensity = 0.08;
  parts.body.material = m;
  // Ручки — светлый сиреневый (как верх облака), ножки — синие.
  const armM = (parts.arms[0].nub.material as THREE.MeshStandardMaterial).clone();
  armM.color.set("#8e95ff");
  for (const a of parts.arms) a.nub.material = armM;
  // Морда: выше центра (облако ниже шире), чуть выступает перед фаской.
  parts.face.position.z = (depth / 2 + 0.004) * S;
  const root = new THREE.Group();
  const hopG = new THREE.Group();
  root.add(hopG);
  parts.root.remove(parts.lean);
  hopG.add(parts.lean);
  return { root, hopG, lean: parts.lean, squash: parts.squash, arms: parts.arms, canvas: parts.faceCanvas, tex: parts.faceTex, paint: paintPrompt,
    height: (P.legH + P.bodyH) * S, dims: P as typeof CP, legs: parts.legs, faceU: parts.faceU };
}
