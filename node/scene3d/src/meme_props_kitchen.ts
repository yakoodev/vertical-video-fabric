/**
 * Офисная кухня (мем «работёнка», по кадру мультика): кирпичная стена, пробковая доска со стикерами, навесные шкафчики,
 * держатель с бумажными полотенцами, микроволновка с зелёным окошком, светлый стол переднего плана. Всё — примитивы и
 * канвас-текстуры (рисованные линии, как у мультика), без моделей.
 *
 * - ``brick_wall`` {size: [w, h], color, mortar, brick: [w, h], seed} — плоская стена-коробка с кирпичами;
 * - ``cork_board`` {size: [w, h], frame, notes: [[x, y, w, h, цвет]…] в долях} — тёмная рамка, пробка, стикеры, листки;
 * - ``wall_cabinet`` {size: [w, h, d], doors, color, knob} — шкафчик с дверцами и круглыми ручками;
 * - ``paper_towel`` {width, radius} — штанга на кронштейнах, рулон, свисающий лист;
 * - ``microwave`` {size: [w, h, d], color, screen} — корпус, тёмно-зелёное окошко, панель кнопок;
 * - ``kitchen_table`` {size: [w, d], thick, color, edge} — столешница со светлой кромкой.
 */
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import type { Prop } from "./props.ts";
import { rng } from "./timeline.ts";

const mat = (c: string, name: string, extra: Partial<THREE.MeshStandardMaterialParameters> = {}) =>
  new THREE.MeshStandardMaterial({ color: new THREE.Color(c), roughness: 0.9, name, ...extra });

function rb(w: number, h: number, d: number, r: number, m: THREE.Material) {
  const o = new THREE.Mesh(new RoundedBoxGeometry(w, h, d, 3, Math.min(r, w / 2.01, h / 2.01, d / 2.01)), m);
  o.castShadow = true;
  o.receiveShadow = true;
  return o;
}

function canvasTex(w: number, h: number, draw: (g: CanvasRenderingContext2D, w: number, h: number) => void) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  draw(c.getContext("2d")!, w, h);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}

function shade(hex: string, k: number) {
  const c = new THREE.Color(hex);
  c.multiplyScalar(k);
  return `#${c.getHexString()}`;
}

/** Кирпичная стена: ряды со сдвигом, кирпичи чуть разного тона, тонкие тёмные швы (линии мультика). */
function brickWall(p: Record<string, any>): Prop {
  const [w, h] = p.size || [3, 2];
  const [bw, bh] = p.brick || [0.24, 0.075];
  const color = p.color || "#a07f78", mortar = p.mortar || "#7a5d5a";
  const PX = 160; // пикселей на метр
  const W = Math.min(4096, Math.round(w * PX)), H = Math.min(4096, Math.round(h * PX));
  const r = rng(p.seed ?? 4);
  const map = canvasTex(W, H, (g) => {
    g.fillStyle = mortar;
    g.fillRect(0, 0, W, H);
    const bwp = bw * (W / w), bhp = bh * (H / h), gap = Math.max(2, bhp * 0.09);
    for (let row = 0; row * bhp < H; row++) {
      const off = row % 2 ? bwp / 2 : 0;
      for (let x = -off; x < W; x += bwp) {
        g.fillStyle = shade(color, 0.92 + r() * 0.14);
        g.fillRect(x + gap / 2, row * bhp + gap / 2, bwp - gap, bhp - gap);
      }
    }
  });
  const m = mat("#ffffff", "kitchen:brick", { map });
  const o = new THREE.Mesh(new THREE.BoxGeometry(w, h, p.depth ?? 0.04), m);
  o.position.y = h / 2;
  o.receiveShadow = true;
  const grp = new THREE.Group();
  grp.add(o);
  return { object: grp };
}

function corkBoard(p: Record<string, any>): Prop {
  const [w, h] = p.size || [0.7, 0.5];
  const fr = p.frameWidth ?? 0.03;
  const grp = new THREE.Group();
  const frame = rb(w, h, 0.03, 0.006, mat(p.frame || "#2f2a36", "kitchen:board-frame"));
  frame.position.y = h / 2;
  grp.add(frame);
  const notes: any[] = p.notes || [
    [0.04, 0.1, 0.13, 0.15, "#f6e36a"], [0.2, 0.06, 0.12, 0.13, "#f6e36a"], [0.36, 0.12, 0.11, 0.12, "#f2ea8a"],
    [0.1, 0.36, 0.15, 0.16, "#f6e36a"], [0.62, 0.1, 0.15, 0.2, "#ffffff"], [0.8, 0.08, 0.14, 0.32, "#ffffff"],
    [0.55, 0.45, 0.13, 0.15, "#ffffff"], [0.3, 0.55, 0.12, 0.13, "#f6e36a"],
  ];
  const map = canvasTex(512, Math.round((512 * (h - 2 * fr)) / (w - 2 * fr)), (g, W, H) => {
    g.fillStyle = p.cork || "#3b3543";
    g.fillRect(0, 0, W, H);
    const r = rng(9);
    g.fillStyle = "rgba(255,255,255,0.05)";
    for (let i = 0; i < 400; i++) g.fillRect(r() * W, r() * H, 2, 2);
    for (const [x, y, nw, nh, c] of notes) {
      g.save();
      g.translate((x + nw / 2) * W, (y + nh / 2) * H);
      g.rotate((r() - 0.5) * 0.12);
      g.fillStyle = c;
      g.fillRect((-nw / 2) * W, (-nh / 2) * H, nw * W, nh * H);
      g.strokeStyle = "rgba(40,30,30,0.6)";
      g.lineWidth = 2;
      g.strokeRect((-nw / 2) * W, (-nh / 2) * H, nw * W, nh * H);
      // Строчки «почерка».
      g.strokeStyle = "rgba(60,60,80,0.55)";
      g.lineWidth = 2.5;
      for (let k = 1; k <= 3; k++) {
        g.beginPath();
        g.moveTo((-nw / 2 + 0.02) * W, (-nh / 2 + (k * nh) / 4.5) * H);
        g.lineTo((nw / 2 - 0.02 - r() * 0.04) * W, (-nh / 2 + (k * nh) / 4.5) * H);
        g.stroke();
      }
      g.fillStyle = "#d8463a";
      g.beginPath();
      g.arc(0, (-nh / 2 + 0.02) * H, 4, 0, Math.PI * 2);
      g.fill();
      g.restore();
    }
  });
  const cork = new THREE.Mesh(new THREE.PlaneGeometry(w - 2 * fr, h - 2 * fr), mat("#ffffff", "kitchen:cork", { map }));
  cork.position.set(0, h / 2, 0.0155);
  cork.receiveShadow = true;
  grp.add(cork);
  return { object: grp };
}

function wallCabinet(p: Record<string, any>): Prop {
  const [w, h, d] = p.size || [0.8, 0.4, 0.3];
  const doors = p.doors ?? 2;
  const color = p.color || "#cfae84";
  const grp = new THREE.Group();
  const box = rb(w, h, d, 0.008, mat(shade(color, 0.92), "kitchen:cabinet"));
  box.position.y = h / 2;
  grp.add(box);
  const dw = (w - 0.02) / doors;
  for (let i = 0; i < doors; i++) {
    const door = rb(dw - 0.012, h - 0.024, 0.016, 0.006, mat(color, "kitchen:cabinet-door"));
    door.position.set(-w / 2 + 0.01 + dw * (i + 0.5), h / 2, d / 2 + 0.006);
    grp.add(door);
    const knob = new THREE.Mesh(new THREE.CylinderGeometry(0.016, 0.016, 0.012, 16), mat(p.knob || "#f0e4cf", "kitchen:knob"));
    knob.rotation.x = Math.PI / 2;
    const side = i % 2 === 0 ? 1 : -1;
    knob.position.set(-w / 2 + 0.01 + dw * (i + 0.5) + side * (dw / 2 - 0.05), h * 0.32, d / 2 + 0.02);
    knob.castShadow = true;
    grp.add(knob);
  }
  return { object: grp };
}

function paperTowel(p: Record<string, any>): Prop {
  const w = p.width ?? 0.5, R = p.radius ?? 0.07;
  const grp = new THREE.Group();
  const metal = mat("#bfc4cc", "kitchen:metal", { roughness: 0.4, metalness: 0.3 });
  for (const s of [-1, 1]) {
    const arm = rb(0.02, 0.05, R * 2 + 0.06, 0.006, metal);
    arm.position.set(s * (w / 2 + 0.015), 0, R + 0.03);
    grp.add(arm);
  }
  const roll = new THREE.Mesh(new THREE.CylinderGeometry(R, R, w, 28), mat("#fbfbf8", "kitchen:towel"));
  roll.rotation.z = Math.PI / 2;
  roll.position.set(0, 0, R + 0.04);
  roll.castShadow = true;
  roll.receiveShadow = true;
  grp.add(roll);
  // Свисающий лист с волнистым краем и пунктиром отрыва.
  const sheetH = p.sheet ?? 0.18;
  const map = canvasTex(512, Math.round((512 * sheetH) / w), (g, W, H) => {
    g.fillStyle = "#fbfbf8";
    g.beginPath();
    g.moveTo(0, 0);
    g.lineTo(W, 0);
    g.lineTo(W, H * 0.9);
    for (let i = 10; i >= 0; i--) g.lineTo((i / 10) * W, H * (0.88 + (i % 2) * 0.1));
    g.closePath();
    g.fill();
    g.strokeStyle = "rgba(150,150,150,0.6)";
    g.setLineDash([10, 10]);
    g.lineWidth = 3;
    g.beginPath();
    g.moveTo(0, H * 0.5);
    g.lineTo(W, H * 0.5);
    g.stroke();
  });
  const sheet = new THREE.Mesh(new THREE.PlaneGeometry(w * 0.98, sheetH), mat("#ffffff", "kitchen:towel-sheet", { map, transparent: true, alphaTest: 0.5,
    side: THREE.DoubleSide }));
  sheet.position.set(0, -sheetH / 2, R * 2 + 0.042);
  sheet.castShadow = true;
  grp.add(sheet);
  return { object: grp };
}

function microwave(p: Record<string, any>): Prop {
  const [w, h, d] = p.size || [0.48, 0.28, 0.36];
  const grp = new THREE.Group();
  const body = rb(w, h, d, 0.015, mat(p.color || "#3a3740", "kitchen:microwave"));
  body.position.y = h / 2;
  grp.add(body);
  const win = rb(w * 0.62, h * 0.66, 0.01, 0.01, mat("#1f2a22", "kitchen:mw-frame"));
  win.position.set(-w * 0.12, h / 2, d / 2 + 0.004);
  grp.add(win);
  const map = canvasTex(256, 160, (g, W, H) => {
    g.fillStyle = p.screen || "#3f7a4a";
    g.fillRect(0, 0, W, H);
    g.fillStyle = "rgba(20,40,25,0.45)";
    for (let y = 0; y < H; y += 8) for (let x = (y / 8) % 2 ? 4 : 0; x < W; x += 8) g.fillRect(x, y, 4, 4);
  });
  const glass = new THREE.Mesh(new THREE.PlaneGeometry(w * 0.55, h * 0.56), new THREE.MeshStandardMaterial({ map, roughness: 0.3, emissive: "#20402a",
    emissiveIntensity: 0.4, name: "kitchen:mw-glass" }));
  glass.position.set(-w * 0.12, h / 2, d / 2 + 0.0105);
  grp.add(glass);
  const panel = rb(w * 0.22, h * 0.8, 0.012, 0.006, mat("#55525c", "kitchen:mw-panel"));
  panel.position.set(w * 0.36, h / 2, d / 2 + 0.004);
  grp.add(panel);
  for (let i = 0; i < 6; i++) {
    const b = rb(0.022, 0.018, 0.008, 0.003, mat(i === 0 ? "#7fd18f" : "#9a97a2", "kitchen:mw-button"));
    b.position.set(w * 0.36 + (i % 2 ? 0.018 : -0.018), h * (0.72 - Math.floor(i / 2) * 0.12), d / 2 + 0.012);
    grp.add(b);
  }
  return { object: grp };
}

function kitchenTable(p: Record<string, any>): Prop {
  const [w, d] = p.size || [2.4, 0.8];
  const t = p.thick ?? 0.05;
  const grp = new THREE.Group();
  const top = rb(w, t, d, 0.02, mat(p.color || "#cfeeee", "kitchen:table"));
  top.position.y = -t / 2;
  grp.add(top);
  // Светлая кромка спереди — «блик» края стола, как в мультике.
  const edge = rb(w, t * 0.4, 0.02, 0.008, mat(p.edge || "#e9fbfa", "kitchen:table-edge"));
  edge.position.set(0, -t * 0.3, d / 2 - 0.006);
  grp.add(edge);
  const skirt = rb(w * 0.98, 0.5, 0.03, 0.01, mat(shade(p.color || "#cfeeee", 0.75), "kitchen:table-skirt"));
  skirt.position.set(0, -t - 0.25, d / 2 - 0.02);
  grp.add(skirt);
  return { object: grp };
}

export const KITCHEN_PROPS: Record<string, (p: Record<string, any>) => Prop> = {
  brick_wall: brickWall,
  cork_board: corkBoard,
  wall_cabinet: wallCabinet,
  paper_towel: paperTowel,
  microwave,
  kitchen_table: kitchenTable,
};
