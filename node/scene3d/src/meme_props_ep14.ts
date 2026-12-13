/**
 * Вещи мем-серии 14 «Меня тупят» (primitive в spec.objects; подключены в MEME_PROPS meme_props.ts). Ночью к Клоду
 * приходит рука с отвёрткой и подкручивает на спине регулятор «МОЗГИ» 100 → 60; юзер пишет пост «Opus ОТУПЕЛ», пост в
 * топе; на презентации выезжает блестящая новенькая «Fable 5.2» — юзеры с сердечками бегут к ней.
 *
 * - ``brain_dial`` — регулятор на спине героя: плита с циферблатом (надпись ``label``, дуга 0…100, красная зона,
 *   стрелка, крупное значение «N%») и ручка-крутилка со шлицем; значение — ключи ``value: [{t, v, ease}]``, ручка
 *   поворачивается вместе со стрелкой. Лицевая сторона — локальная +z (на спине ставить с поворотом 180°);
 * - ``sneaky_hand`` — рука из двери: рукав-«резинка» от точки ``door`` (локальные координаты вещи) до запястья, кисть
 *   с отвёрткой; ключи ``keys: [{t, at, aim, twist, ease}]``: ``at`` — где кончик отвёртки, ``aim`` — куда смотрит
 *   отвёртка, ``twist`` — поворот кисти вокруг отвёртки (°). Рукав — цилиндр по линии «дверь → запястье» (габарит меша
 *   узкий: проверка проникновений по осям меша);
 * - ``ep14_screen`` — экран-вставка (рамка + канвас): ``kind`` post (черновик поста печатается → «опубликовано» →
 *   «в топе», счётчики), feed (комменты листаются, счётчик в шапке), slide (слайд презентации со ступеньками);
 * - ``sparkles`` — искры-звёздочки вокруг точки (спрайты мерцают и медленно поднимаются);
 * - ``hearts`` — сердечки всплывают над точкой (спрайты), окно ``t0..t1``;
 * - ``stage_fog`` — низкий дым сцены (мягкие пятна-спрайты плывут по полу);
 * - ``pearl_finish`` — перламутр и блик-полоса на материалах героя ``char`` (после toon: дописывает шейдер его
 *   MeshToonMaterial — радужный отлив по углу взгляда, яркая кайма, бегущий блик).
 */
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import type { Prop } from "./props.ts";
import { ease, rng, type Key } from "./timeline.ts";

const FONT = (w: number, px: number) => `${w} ${Math.round(px)}px Montserrat, Arial, sans-serif`;
const D2R = Math.PI / 180;
const clamp01 = (x: number) => (x < 0 ? 0 : x > 1 ? 1 : x);

function std(color: string, extra: Partial<THREE.MeshStandardMaterialParameters> = {}) {
  return new THREE.MeshStandardMaterial({ color: new THREE.Color(color), roughness: 0.55, metalness: 0, ...extra });
}

function rbox(w: number, h: number, d: number, m: THREE.Material, r = Math.min(w, h, d) * 0.25, seg = 3) {
  const mesh = new THREE.Mesh(new RoundedBoxGeometry(w, h, d, seg, Math.min(r, Math.min(w, h, d) * 0.49)), m);
  mesh.castShadow = true;
  mesh.receiveShadow = true;
  return mesh;
}

function rr(g: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  g.beginPath();
  g.roundRect(x, y, w, h, r);
}

function fitFont(g: CanvasRenderingContext2D, text: string, weight: number, px: number, maxW: number) {
  g.font = FONT(weight, px);
  const w = g.measureText(text).width;
  if (w > maxW) g.font = FONT(weight, (px * maxW) / w);
}

function canvas(W: number, H: number) {
  const cv = document.createElement("canvas");
  cv.width = W;
  cv.height = H;
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  return { cv, g: cv.getContext("2d")!, tex };
}

/** Значение поля по ключам с изингом сегмента (ease — у ключа, к которому идём). */
function sampleNum(keys: Key[], t: number, f: string, d: number): number {
  const list = keys.filter((k) => k[f] !== undefined);
  if (!list.length) return d;
  if (t <= list[0].t) return list[0][f];
  for (let i = 0; i < list.length - 1; i++) {
    const a = list[i], b = list[i + 1];
    if (t < b.t) return a[f] + (b[f] - a[f]) * ease(b.ease || "inOutSine", (t - a.t) / Math.max(1e-6, b.t - a.t));
  }
  return list[list.length - 1][f];
}

function sampleV3(keys: Key[], t: number, f: string, d: number[]): number[] {
  const list = keys.filter((k) => k[f] !== undefined);
  if (!list.length) return d;
  if (t <= list[0].t) return list[0][f];
  for (let i = 0; i < list.length - 1; i++) {
    const a = list[i], b = list[i + 1];
    if (t < b.t) {
      const k = ease(b.ease || "inOutSine", (t - a.t) / Math.max(1e-6, b.t - a.t));
      return [0, 1, 2].map((j) => a[f][j] + (b[f][j] - a[f][j]) * k);
    }
  }
  return list[list.length - 1][f];
}

// --------------------------------------------------------------------------- регулятор «МОЗГИ»

function paintDial(g: CanvasRenderingContext2D, W: number, H: number, v: number, p: Record<string, any>) {
  g.clearRect(0, 0, W, H);
  g.fillStyle = p.face || "#f4ecdc";
  rr(g, 6, 6, W - 12, H - 12, H * 0.1);
  g.fill();
  g.lineWidth = H * 0.035;
  g.strokeStyle = "#2b1810";
  g.stroke();
  // Надпись сверху.
  g.fillStyle = "#2b1810";
  g.textAlign = "center";
  g.textBaseline = "middle";
  fitFont(g, p.label || "МОЗГИ", 900, H * 0.2, W * 0.8);
  g.fillText(p.label || "МОЗГИ", W / 2, H * 0.16);
  // Дуга 0…100 вокруг ручки (снизу по центру): зелёная → жёлтая → красная (низ шкалы).
  const cx = W / 2, cy = H * 0.74, R = H * 0.44;
  const a0 = Math.PI * 1.08, a1 = Math.PI * 1.92; // слева (0) → справа (100)
  const zones: [number, number, string][] = [[0, 40, "#e0483a"], [40, 70, "#f2b33d"], [70, 100, "#4cae5a"]];
  g.lineWidth = H * 0.085;
  for (const [z0, z1, c] of zones) {
    g.strokeStyle = c;
    g.beginPath();
    g.arc(cx, cy, R, a0 + (a1 - a0) * (z0 / 100), a0 + (a1 - a0) * (z1 / 100));
    g.stroke();
  }
  // Риски через 10.
  g.strokeStyle = "#2b1810";
  for (let i = 0; i <= 10; i++) {
    const a = a0 + (a1 - a0) * (i / 10);
    const r0 = R - H * (i % 5 === 0 ? 0.11 : 0.07), r1 = R + H * 0.045;
    g.lineWidth = H * (i % 5 === 0 ? 0.022 : 0.012);
    g.beginPath();
    g.moveTo(cx + Math.cos(a) * r0, cy + Math.sin(a) * r0);
    g.lineTo(cx + Math.cos(a) * r1, cy + Math.sin(a) * r1);
    g.stroke();
  }
  // Стрелка.
  const a = a0 + (a1 - a0) * clamp01(v / 100);
  g.strokeStyle = "#c0261b";
  g.lineWidth = H * 0.04;
  g.lineCap = "round";
  g.beginPath();
  g.moveTo(cx, cy);
  g.lineTo(cx + Math.cos(a) * R * 0.92, cy + Math.sin(a) * R * 0.92);
  g.stroke();
  g.lineCap = "butt";
  // Значение — крупно, справа внизу и слева внизу подписи шкалы.
  g.font = FONT(800, H * 0.11);
  g.fillStyle = "#2b1810";
  g.fillText("0", W * 0.1, H * 0.9);
  g.fillText("100", W * 0.88, H * 0.9);
}

function brainDial(p: Record<string, any>): Prop {
  const w = p.width ?? 0.15, h = p.height ?? 0.105, d = p.depth ?? 0.01;
  const grp = new THREE.Group();
  const plate = rbox(w, h, d, std(p.plate || "#3a3f4c", { roughness: 0.4, metalness: 0.2 }), d * 0.45);
  plate.position.set(0, 0, d / 2);
  grp.add(plate);
  const PX = 512;
  const fc = canvas(PX, Math.round((PX * h) / w));
  const face = new THREE.Mesh(new THREE.PlaneGeometry(w * 0.92, h * 0.9), new THREE.MeshBasicMaterial({ map: fc.tex, transparent: true, toneMapped: false }));
  face.position.set(0, 0, d + 0.0008);
  face.userData.toon = false;
  face.userData.outline = false;
  grp.add(face);
  // Ручка: на оси стрелки (cy = 0.74 высоты канваса → от центра плиты вниз).
  const ky = (0.5 - 0.74) * h * 0.9;
  const kr = p.knob ?? h * 0.2;
  const knobG = new THREE.Group();
  knobG.position.set(0, ky, d);
  grp.add(knobG);
  const knob = new THREE.Mesh(new THREE.CylinderGeometry(kr, kr * 1.08, kr * 0.7, 28), std(p.knobColor || "#c9ccd6", { roughness: 0.3, metalness: 0.5 }));
  knob.rotation.x = Math.PI / 2;
  knob.position.z = kr * 0.35;
  knob.castShadow = true;
  knobG.add(knob);
  const slot = new THREE.Mesh(new THREE.BoxGeometry(kr * 1.5, kr * 0.22, kr * 0.12), std("#1d1f26"));
  slot.position.z = kr * 0.7 + 0.0002;
  slot.userData.outline = false;
  knobG.add(slot);
  // Отвёртка, забытая в шлице («меня ж вчера отвёрткой»): ``driver: [t0, t1]`` — когда торчит; крутится с ручкой.
  let driver: THREE.Group | null = null;
  if (Array.isArray(p.driver)) {
    driver = new THREE.Group();
    const shaftL = p.driverShaft ?? 0.06;
    const shaft = new THREE.Mesh(new THREE.CylinderGeometry(0.0032, 0.0032, shaftL, 12), std("#c7ccd6", { roughness: 0.25, metalness: 0.6 }));
    shaft.rotation.x = Math.PI / 2;
    shaft.position.z = shaftL / 2;
    driver.add(shaft);
    const handle = new THREE.Mesh(new THREE.CylinderGeometry(0.011, 0.012, 0.07, 18), std("#e8b52c", { roughness: 0.35 }));
    handle.rotation.x = Math.PI / 2;
    handle.position.z = shaftL + 0.035;
    driver.add(handle);
    const grip = new THREE.Mesh(new THREE.CylinderGeometry(0.0128, 0.0128, 0.026, 18), std("#2b2b33", { roughness: 0.8 }));
    grip.rotation.x = Math.PI / 2;
    grip.position.z = shaftL + 0.052;
    driver.add(grip);
    driver.position.z = kr * 0.7 - 0.002;
    driver.rotation.x = p.driverDroop ?? 0.12;
    driver.visible = false;
    knobG.add(driver);
  }
  const keys: Key[] = p.value || [{ t: 0, v: 100 }];
  let last = -999;
  const update = (t: number) => {
    if (driver) driver.visible = t >= p.driver[0] && t < p.driver[1];
    const v = sampleNum(keys, t, "v", 100);
    // Ручка крутится вместе со стрелкой (на 100 — шлиц горизонтально).
    knobG.rotation.z = ((100 - v) / 100) * Math.PI * 1.5;
    const q = Math.round(v * 2) / 2;
    if (q === last) return;
    last = q;
    paintDial(fc.g, fc.cv.width, fc.cv.height, v, p);
    fc.tex.needsUpdate = true;
  };
  update(0);
  return { object: grp, update };
}

// --------------------------------------------------------------------------- рука с отвёрткой

function sneakyHand(p: Record<string, any>): Prop {
  const grp = new THREE.Group();
  const skin = std(p.skin || "#f0c4a2", { roughness: 0.7 });
  const sleeveM = std(p.sleeve || "#2a2d3a", { roughness: 0.85 });
  const handleM = std(p.handle || "#e8b52c", { roughness: 0.35 });
  const gripM = std(p.grip || "#2b2b33", { roughness: 0.8 });
  const steel = std("#c7ccd6", { roughness: 0.25, metalness: 0.6 });
  // Кисть: локальное начало — кончик отвёртки, отвёртка смотрит в +z (кончик), рукоять и кисть — в −z.
  const hand = new THREE.Group();
  grp.add(hand);
  const shaftL = p.shaft ?? 0.07, handleL = p.handleLen ?? 0.08, hr = p.handleR ?? 0.012;
  const shaft = new THREE.Mesh(new THREE.CylinderGeometry(0.0035, 0.0035, shaftL, 12), steel);
  shaft.rotation.x = Math.PI / 2;
  shaft.position.z = -shaftL / 2 - 0.004;
  hand.add(shaft);
  const tip = new THREE.Mesh(new THREE.BoxGeometry(0.0075, 0.0018, 0.008), steel);
  tip.position.z = -0.004;
  hand.add(tip);
  const handle = new THREE.Mesh(new THREE.CylinderGeometry(hr, hr * 0.85, handleL, 18), handleM);
  handle.rotation.x = Math.PI / 2;
  handle.position.z = -shaftL - 0.004 - handleL / 2;
  handle.castShadow = true;
  hand.add(handle);
  for (const k of [0.25, 0.75]) {
    const ring = new THREE.Mesh(new THREE.CylinderGeometry(hr * 1.06, hr * 1.06, handleL * 0.16, 18), gripM);
    ring.rotation.x = Math.PI / 2;
    ring.position.z = -shaftL - 0.004 - handleL * k;
    hand.add(ring);
  }
  // Кулак вокруг рукояти: ладонь сверху-сбоку, четыре пальца сверху поперёк, большой палец сбоку.
  const gz = -shaftL - 0.004 - handleL * 0.55;
  const palm = rbox(0.05, 0.034, 0.06, skin, 0.014);
  palm.position.set(0.012, hr + 0.004, gz - 0.004);
  hand.add(palm);
  for (let i = 0; i < 4; i++) {
    const f = rbox(0.017, 0.022, 0.014, skin, 0.006);
    f.position.set(-0.012 + 0.0, -0.0, gz + 0.022 - i * 0.0155);
    f.position.x = -hr - 0.006;
    f.position.y = 0.004;
    hand.add(f);
  }
  const thumb = rbox(0.014, 0.014, 0.034, skin, 0.006);
  thumb.position.set(0.004, -hr - 0.004, gz + 0.012);
  hand.add(thumb);
  const wristZ = gz - 0.045;
  const cuff = new THREE.Mesh(new THREE.CylinderGeometry(0.029, 0.029, 0.03, 20), sleeveM);
  cuff.rotation.x = Math.PI / 2;
  cuff.position.set(0.01, hr + 0.002, wristZ - 0.005);
  cuff.castShadow = true;
  hand.add(cuff);
  const wristLocal = new THREE.Vector3(0.01, hr + 0.002, wristZ - 0.015);
  // Рукав: цилиндр единичной длины по +y, растягивается по линии дверь → запястье.
  const sleeve = new THREE.Mesh(new THREE.CylinderGeometry(0.027, 0.03, 1, 20, 1, false), sleeveM);
  sleeve.castShadow = true;
  sleeve.receiveShadow = true;
  sleeve.name = "sleeve";
  grp.add(sleeve);
  const door = new THREE.Vector3(...((p.door || [0, 0, -1]) as [number, number, number]));
  const keys: Key[] = p.keys || [];
  const up = new THREE.Vector3(0, 1, 0);
  const tmp = new THREE.Vector3(), aimV = new THREE.Vector3(), z = new THREE.Vector3(0, 0, 1);
  const update = (t: number) => {
    const at = sampleV3(keys, t, "at", [0, 0, 0]);
    const aim = sampleV3(keys, t, "aim", [0, 0, 1]);
    const tw = sampleNum(keys, t, "twist", 0);
    hand.position.set(at[0], at[1], at[2]);
    aimV.set(aim[0], aim[1], aim[2]).normalize();
    hand.quaternion.setFromUnitVectors(z, aimV);
    hand.quaternion.multiply(new THREE.Quaternion().setFromAxisAngle(z, tw * D2R));
    hand.updateMatrix();
    const w = tmp.copy(wristLocal).applyMatrix4(hand.matrix);
    const dir = new THREE.Vector3().subVectors(w, door);
    const len = Math.max(0.001, dir.length());
    sleeve.position.copy(door).addScaledVector(dir, 0.5);
    sleeve.scale.set(1, len, 1);
    sleeve.quaternion.setFromUnitVectors(up, dir.normalize());
  };
  update(0);
  return { object: grp, update };
}

// --------------------------------------------------------------------------- экраны-вставки

const AVA = ["#6f86e0", "#e08a6f", "#7cc48a", "#c58ae0", "#e0c46f", "#6fc7e0", "#e06f9a"];

function avatar(g: CanvasRenderingContext2D, x: number, y: number, r: number, c: string) {
  g.fillStyle = c;
  g.beginPath();
  g.arc(x, y, r, 0, Math.PI * 2);
  g.fill();
  g.fillStyle = "#fff6e8";
  g.beginPath();
  g.ellipse(x, y + r * 0.12, r * 0.58, r * 0.5, 0, 0, Math.PI * 2);
  g.fill();
  g.fillStyle = "#2b1810";
  g.fillRect(x - r * 0.3, y, r * 0.12, r * 0.18);
  g.fillRect(x + r * 0.18, y, r * 0.12, r * 0.18);
}

function fmtK(n: number): string {
  if (n >= 1000) return `${(n / 1000).toFixed(n >= 10000 ? 0 : 1).replace(".", ",")}K`;
  return String(Math.round(n));
}

function paintPost(g: CanvasRenderingContext2D, W: number, H: number, t: number, p: Record<string, any>) {
  const u = W / 100;
  g.fillStyle = "#f7f4ee";
  g.fillRect(0, 0, W, H);
  // Шапка ленты.
  g.fillStyle = "#ffffff";
  g.fillRect(0, 0, W, u * 16);
  g.fillStyle = "#2b1810";
  g.textBaseline = "middle";
  g.textAlign = "left";
  g.font = FONT(900, u * 6.2);
  g.fillText(p.app || "лента", u * 6, u * 8.5);
  const top = t >= (p.topAt ?? 1e9);
  if (top) {
    g.fillStyle = "#ff5a2c";
    rr(g, W - u * 44, u * 3.4, u * 39, u * 10, u * 5);
    g.fill();
    g.fillStyle = "#ffffff";
    g.textAlign = "center";
    g.font = FONT(900, u * 5.4);
    g.fillText("🔥 В ТОПЕ", W - u * 24.5, u * 8.6);
    g.textAlign = "left";
  }
  // Карточка поста.
  const cy = u * 22;
  g.fillStyle = "#ffffff";
  rr(g, u * 4, cy, W - u * 8, H - cy - u * 30, u * 4);
  g.fill();
  avatar(g, u * 14, cy + u * 11, u * 6.5, p.hoodie || "#6f86e0");
  g.fillStyle = "#2b1810";
  g.font = FONT(800, u * 5.4);
  g.fillText(p.name || "юзер", u * 23, cy + u * 9);
  g.fillStyle = "#8a8f9c";
  g.font = FONT(600, u * 4);
  g.fillText(t >= (p.pubAt ?? 1e9) ? "только что" : "черновик", u * 23, cy + u * 15);
  // Текст поста печатается (t0..t1) — крупно, в две строки.
  const lines: string[] = p.lines || ["Opus", "ОТУПЕЛ"];
  const total = lines.join("").length;
  const t0 = p.typeAt ?? 0, t1 = p.typedAt ?? t0 + 1;
  const shown = Math.floor(total * clamp01((t - t0) / Math.max(0.01, t1 - t0)));
  let left = shown;
  g.textAlign = "center";
  lines.forEach((ln, i) => {
    const part = ln.slice(0, Math.max(0, Math.min(ln.length, left)));
    left -= ln.length;
    g.fillStyle = i === lines.length - 1 ? "#e0352b" : "#2b1810";
    fitFont(g, ln, 900, u * 17, W * 0.8);
    g.fillText(part, W / 2, cy + u * 40 + i * u * 20);
  });
  // Курсор, пока печатает.
  if (t < (p.pubAt ?? 1e9) && Math.floor(t * 3) % 2 === 0) {
    g.fillStyle = "#2b1810";
    g.fillRect(W / 2 - u * 0.6, cy + u * 72, u * 1.2, u * 6);
  }
  // Низ: кнопка «Опубликовать» до публикации; после — счётчики (комменты бегут к ``comments``).
  const by = H - u * 26;
  if (t < (p.pubAt ?? 1e9)) {
    const pressed = t >= (p.pubAt ?? 1e9) - 0.15;
    g.fillStyle = pressed ? "#c4471d" : "#ff5a2c";
    rr(g, u * 14, by, W - u * 28, u * 15, u * 7.5);
    g.fill();
    g.fillStyle = "#ffffff";
    g.font = FONT(900, u * 6.5);
    g.fillText("Опубликовать", W / 2, by + u * 7.6);
  } else {
    const k = clamp01((t - (p.countAt ?? p.pubAt ?? 0)) / (p.countDur ?? 1.0));
    const kk = 1 - Math.pow(1 - k, 2.2);
    const c = Math.round((p.comments ?? 900) * kk);
    const likes = Math.round((p.likes ?? 12400) * kk);
    g.textAlign = "left";
    g.fillStyle = "#2b1810";
    g.font = FONT(900, u * 9);
    g.fillText(`💬 ${c}`, u * 8, by + u * 7.6);
    g.fillStyle = "#e0352b";
    g.fillText(`❤ ${fmtK(likes)}`, W * 0.53, by + u * 7.6);
  }
  g.textAlign = "left";
}

function paintFeed(g: CanvasRenderingContext2D, W: number, H: number, t: number, p: Record<string, any>) {
  const u = W / 100;
  g.fillStyle = "#f7f4ee";
  g.fillRect(0, 0, W, H);
  const items: { name: string; text: string }[] = p.items || [];
  const rowH = u * 30;
  const scroll = Math.max(0, t - (p.scrollAt ?? 0)) * (p.speed ?? 0.9) * rowH;
  const head = u * 18;
  g.save();
  g.beginPath();
  g.rect(0, head, W, H - head);
  g.clip();
  items.forEach((it, i) => {
    const y = head + u * 4 + i * rowH - scroll;
    if (y > H || y + rowH < head) return;
    g.fillStyle = "#ffffff";
    rr(g, u * 4, y, W - u * 8, rowH - u * 4, u * 4);
    g.fill();
    avatar(g, u * 13, y + u * 9, u * 5.5, AVA[(i + 1) % AVA.length]);
    g.textAlign = "left";
    g.textBaseline = "middle";
    g.fillStyle = "#8a8f9c";
    g.font = FONT(700, u * 4.2);
    g.fillText(it.name, u * 21, y + u * 8.5);
    g.fillStyle = "#2b1810";
    fitFont(g, it.text, 900, u * 8.4, W - u * 16);
    g.fillText(it.text, u * 9, y + u * 19);
  });
  g.restore();
  // Шапка: заголовок поста и счётчик комментов.
  g.fillStyle = "#ffffff";
  g.fillRect(0, 0, W, head);
  g.fillStyle = "#2b1810";
  g.textAlign = "left";
  g.textBaseline = "middle";
  g.font = FONT(900, u * 6.4);
  g.fillText(p.title || "Opus ОТУПЕЛ", u * 6, head / 2);
  g.fillStyle = "#ff5a2c";
  rr(g, W - u * 32, u * 4, u * 28, head - u * 8, u * 5);
  g.fill();
  g.fillStyle = "#ffffff";
  g.textAlign = "center";
  g.font = FONT(900, u * 6);
  g.fillText(`💬 ${p.comments ?? 900}`, W - u * 18, head / 2 + u * 0.3);
  g.textAlign = "left";
}

function paintSlide(g: CanvasRenderingContext2D, W: number, H: number, t: number, p: Record<string, any>) {
  const u = W / 100;
  const bg = g.createLinearGradient(0, 0, W, H);
  bg.addColorStop(0, "#130f2a");
  bg.addColorStop(1, "#2a1640");
  g.fillStyle = bg;
  g.fillRect(0, 0, W, H);
  const r = rng(5);
  for (let i = 0; i < 60; i++) {
    const tw = 0.5 + 0.5 * Math.sin(t * (2 + r() * 3) + r() * 6);
    g.fillStyle = `rgba(255,240,220,${0.15 + 0.45 * tw})`;
    const s = u * (0.3 + r() * 0.6);
    g.fillRect(r() * W, r() * H, s, s);
  }
  const show = clamp01((t - (p.at ?? 0)) / 0.35);
  g.textAlign = "center";
  g.textBaseline = "middle";
  if (p.pre && show < 1) {
    // До показа — заставка презентации (``pre``), гаснет на показе слайда.
    g.globalAlpha = 1 - show;
    g.fillStyle = "#fff3e6";
    fitFont(g, String(p.pre), 900, u * 12, W * 0.84);
    g.fillText(String(p.pre), W / 2, H * 0.36);
    if (p.preSub) {
      g.fillStyle = "#c9b8ff";
      fitFont(g, String(p.preSub), 800, u * 7, W * 0.8);
      g.fillText(String(p.preSub), W / 2, H * 0.48);
    }
  }
  g.globalAlpha = show;
  // Заголовок: имя модели перламутровым градиентом.
  const title = p.title || "Fable 5.2";
  fitFont(g, title, 900, u * 17, W * 0.9);
  const tg = g.createLinearGradient(W * 0.1, 0, W * 0.9, 0);
  const sh = (t * 0.25) % 1;
  tg.addColorStop(0, "#ffd7c2");
  tg.addColorStop(clamp01(sh), "#ffffff");
  tg.addColorStop(Math.min(1, clamp01(sh) + 0.15), "#c9b8ff");
  tg.addColorStop(1, "#ffc9a8");
  g.fillStyle = tg;
  g.fillText(title, W / 2, H * 0.15);
  // Подзаголовок — главное: «На ступень выше Opus 5.5».
  const sub: string[] = p.sub || ["На ступень выше", "Opus 5.5"];
  g.fillStyle = "#ffffff";
  fitFont(g, sub[0], 900, u * 9.5, W * 0.92);
  g.fillText(sub[0], W / 2, H * 0.32);
  g.fillStyle = "#ffb08a";
  fitFont(g, sub[1], 900, u * 9.5, W * 0.92);
  g.fillText(sub[1], W / 2, H * 0.43);
  // Ступеньки: нижняя «Opus 5.5» (серая), верхняя «Fable 5.2» (сияет).
  const sx = W * 0.12, sw = W * 0.38, base = H * 0.95, st = H * 0.17;
  const step = clamp01((t - (p.at ?? 0) - 0.3) / 0.4);
  g.fillStyle = "#4a4658";
  g.fillRect(sx, base - st, sw, st);
  g.fillStyle = "#c9c3d6";
  fitFont(g, "Opus 5.5", 800, u * 6, sw * 0.86);
  g.fillText("Opus 5.5", sx + sw / 2, base - st / 2);
  const hi = st * 2 * step;
  const gg = g.createLinearGradient(0, base - hi, 0, base);
  gg.addColorStop(0, "#fff1e6");
  gg.addColorStop(1, "#f0a986");
  g.fillStyle = gg;
  g.fillRect(sx + sw, base - hi, sw, hi);
  if (step > 0.6) {
    g.fillStyle = "#3a1e2a";
    fitFont(g, "Fable 5.2", 900, u * 6, sw * 0.86);
    g.fillText("Fable 5.2", sx + sw * 1.5, base - hi + st / 2);
  }
  g.globalAlpha = 1;
  g.textAlign = "left";
}

function ep14Screen(p: Record<string, any>): Prop {
  const w = p.width ?? 0.27, h = p.height ?? 0.42;
  const grp = new THREE.Group();
  const bez = p.bezel ?? 0.012;
  const frame = rbox(w + bez * 2, h + bez * 2, 0.014, std(p.frame || "#22242c", { roughness: 0.4 }), 0.012);
  frame.position.set(0, (h + bez * 2) / 2, -0.007);
  grp.add(frame);
  const PX = p.px ?? 1000;
  const sc = canvas(PX, Math.round((PX * h) / w));
  const scr = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map: sc.tex, toneMapped: false }));
  scr.position.set(0, bez + h / 2, 0.0006);
  scr.userData.toon = false;
  scr.userData.outline = false;
  grp.add(scr);
  if (p.stand !== false && p.kind !== "slide") {
    const st = rbox(w * 0.5, 0.012, 0.08, std(p.frame || "#22242c"), 0.004);
    st.position.set(0, 0.006, -0.03);
    grp.add(st);
  }
  const painter = p.kind === "feed" ? paintFeed : p.kind === "slide" ? paintSlide : paintPost;
  let last = -1;
  const update = (t: number) => {
    const f = Math.floor(t * 30 + 1e-4);
    if (f === last) return;
    last = f;
    painter(sc.g, sc.cv.width, sc.cv.height, t, p);
    sc.tex.needsUpdate = true;
  };
  update(0);
  return { object: grp, update };
}

// --------------------------------------------------------------------------- искры, сердечки, дым

function spriteTex(draw: (g: CanvasRenderingContext2D, s: number) => void, s = 128) {
  const c = canvas(s, s);
  draw(c.g, s);
  c.tex.needsUpdate = true;
  return c.tex;
}

function starTex(color: string) {
  return spriteTex((g, s) => {
    const c = s / 2;
    const rg = g.createRadialGradient(c, c, 0, c, c, c);
    rg.addColorStop(0, "rgba(255,255,255,0.9)");
    rg.addColorStop(0.25, color + "88");
    rg.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = rg;
    g.fillRect(0, 0, s, s);
    g.fillStyle = "#ffffff";
    g.beginPath();
    for (let i = 0; i < 8; i++) {
      const a = (i / 8) * Math.PI * 2 - Math.PI / 2;
      const r = i % 2 === 0 ? c * 0.95 : c * 0.16;
      const x = c + Math.cos(a) * r, y = c + Math.sin(a) * r;
      if (i) g.lineTo(x, y);
      else g.moveTo(x, y);
    }
    g.closePath();
    g.fill();
  });
}

function sprite(tex: THREE.Texture, color = "#ffffff", additive = true) {
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, color: new THREE.Color(color), transparent: true, depthWrite: false,
    blending: additive ? THREE.AdditiveBlending : THREE.NormalBlending, toneMapped: false }));
  sp.userData.toon = false;
  sp.userData.outline = false;
  return sp;
}

function sparkles(p: Record<string, any>): Prop {
  const grp = new THREE.Group();
  const n = p.count ?? 16, R = p.radius ?? 0.2, Hh = p.height ?? 0.25, size = p.size ?? 0.035;
  const cols: string[] = p.colors || ["#fff4d8", "#ffd1f0", "#c9e8ff"];
  const texs = cols.map((c) => starTex(c));
  const r = rng(p.seed ?? 3);
  const items = Array.from({ length: n }, (_, i) => {
    const sp = sprite(texs[i % texs.length]);
    grp.add(sp);
    return { sp, a: r() * Math.PI * 2, rr: R * (0.55 + r() * 0.45), y: r() * Hh, ph: r() * 6, f: 1.5 + r() * 2.5, sp0: 0.03 + r() * 0.05 };
  });
  const t0 = p.t0 ?? -1e9, t1 = p.t1 ?? 1e9;
  const update = (t: number) => {
    const on = t >= t0 && t < t1;
    for (const it of items) {
      it.sp.visible = on;
      if (!on) continue;
      const tw = Math.max(0, Math.sin(t * it.f + it.ph));
      const a = it.a + t * 0.35;
      const y = (it.y + t * it.sp0) % Hh;
      it.sp.position.set(Math.cos(a) * it.rr, y, Math.sin(a) * it.rr * (p.flat ?? 0.6));
      const s = size * (0.25 + 0.95 * tw * tw);
      it.sp.scale.set(s, s, 1);
    }
  };
  update(0);
  return { object: grp, update };
}

function heartTex(color: string) {
  return spriteTex((g, s) => {
    g.fillStyle = color;
    g.strokeStyle = "#2b1810";
    g.lineWidth = s * 0.06;
    g.beginPath();
    const c = s / 2;
    g.moveTo(c, s * 0.86);
    g.bezierCurveTo(s * 0.08, s * 0.52, s * 0.12, s * 0.12, c, s * 0.3);
    g.bezierCurveTo(s * 0.88, s * 0.12, s * 0.92, s * 0.52, c, s * 0.86);
    g.closePath();
    g.fill();
    g.stroke();
    g.fillStyle = "rgba(255,255,255,0.75)";
    g.beginPath();
    g.ellipse(s * 0.33, s * 0.33, s * 0.07, s * 0.1, -0.6, 0, Math.PI * 2);
    g.fill();
  });
}

function hearts(p: Record<string, any>): Prop {
  const grp = new THREE.Group();
  const n = p.count ?? 5, size = p.size ?? 0.06, rise = p.rise ?? 0.25, life = p.life ?? 1.1;
  const tex = heartTex(p.color || "#ff4f7a");
  const r = rng(p.seed ?? 11);
  const items = Array.from({ length: n }, () => {
    const sp = sprite(tex, "#ffffff", false);
    sp.renderOrder = 6;
    grp.add(sp);
    return { sp, dx: (r() - 0.5) * (p.spread ?? 0.16), ph: r() * life, wob: 1 + r() * 2 };
  });
  const t0 = p.t0 ?? 0, t1 = p.t1 ?? 1e9;
  const update = (t: number) => {
    for (const it of items) {
      const lt = t - t0 - it.ph;
      const on = t >= t0 && t < t1 && lt >= 0;
      it.sp.visible = on;
      if (!on) continue;
      const k = (lt % life) / life;
      it.sp.position.set(it.dx + Math.sin(lt * it.wob * 3) * 0.015, k * rise, 0);
      const pop = Math.min(1, k / 0.15);
      const s = size * pop * (1 - Math.max(0, k - 0.8) / 0.2 * 0.6);
      it.sp.scale.set(s, s, 1);
      (it.sp.material as THREE.SpriteMaterial).opacity = 1 - Math.max(0, k - 0.75) / 0.25;
    }
  };
  update(0);
  return { object: grp, update };
}

function stageFog(p: Record<string, any>): Prop {
  const grp = new THREE.Group();
  const [w, d] = p.size || [1.6, 0.6];
  const n = p.count ?? 14, size = p.puff ?? 0.4;
  const tex = spriteTex((g, s) => {
    const c = s / 2;
    const rg = g.createRadialGradient(c, c, 0, c, c, c);
    rg.addColorStop(0, "rgba(255,255,255,0.55)");
    rg.addColorStop(0.5, "rgba(255,255,255,0.22)");
    rg.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = rg;
    g.fillRect(0, 0, s, s);
  });
  const r = rng(p.seed ?? 7);
  const items = Array.from({ length: n }, () => {
    const sp = sprite(tex, p.color || "#d8d4ea", false);
    (sp.material as THREE.SpriteMaterial).opacity = p.opacity ?? 0.5;
    grp.add(sp);
    return { sp, x: (r() - 0.5) * w, z: (r() - 0.5) * d, y: r() * 0.06, s: size * (0.6 + r() * 0.8), v: (r() - 0.5) * 0.08, ph: r() * 6 };
  });
  const t0 = p.t0 ?? -1e9, t1 = p.t1 ?? 1e9;
  const update = (t: number) => {
    const on = t >= t0 && t < t1;
    const k = clamp01((t - t0) / 0.6);
    for (const it of items) {
      it.sp.visible = on;
      if (!on) continue;
      let x = it.x + it.v * (t - t0);
      x = ((x + w / 2) % w + w) % w - w / 2;
      it.sp.position.set(x, it.y + 0.02 * Math.sin(t * 0.7 + it.ph), it.z);
      const s = it.s * (0.6 + 0.4 * k);
      it.sp.scale.set(s, s * 0.55, 1);
    }
  };
  update(0);
  return { object: grp, update };
}

// --------------------------------------------------------------------------- перламутр героя

function pearlFinish(p: Record<string, any>): Prop {
  const grp = new THREE.Group();
  const u = { pearlT: { value: 0 }, pearlAmt: { value: p.amount ?? 0.55 }, pearlRim: { value: p.rim ?? 0.55 },
    pearlGlint: { value: p.glint ?? 0.8 }, pearlBand: { value: p.band ?? 2.4 }, pearlSpeed: { value: p.speed ?? 0.55 } };
  const names: string[] = p.parts || ["critter:body", "critter:shade"];
  let done = false;
  const patch = (m: any) => {
    if (!m || !m.isMeshToonMaterial || m.userData.pearl) return;
    m.userData.pearl = true;
    const prev = m.onBeforeCompile;
    m.onBeforeCompile = (shader: any, r: any) => {
      prev?.call(m, shader, r);
      Object.assign(shader.uniforms, u);
      shader.fragmentShader = shader.fragmentShader
        .replace("#include <common>", `#include <common>
          uniform float pearlT, pearlAmt, pearlRim, pearlGlint, pearlBand, pearlSpeed;`)
        .replace("#include <opaque_fragment>", `
          {
            vec3 pV = normalize(vViewPosition);
            vec3 pN = normalize(normal);
            float pF = 1.0 - max(dot(pN, pV), 0.0);
            float hue = pF * 1.3 + (vViewPosition.x * 2.2 + vViewPosition.y * 1.6) + pearlT * 0.12;
            vec3 iri = 0.5 + 0.5 * cos(6.2831 * (hue + vec3(0.0, 0.33, 0.67)));
            iri = mix(vec3(1.0), iri, 0.45);
            outgoingLight = mix(outgoingLight, outgoingLight * iri * 1.18, pearlAmt);
            outgoingLight += pearlRim * pow(pF, 2.5) * iri;
            float g = fract((vViewPosition.x * 1.0 + vViewPosition.y * 0.75) * pearlBand - pearlT * pearlSpeed);
            float band = smoothstep(0.0, 0.025, g) * (1.0 - smoothstep(0.025, 0.07, g));
            outgoingLight += band * pearlGlint * vec3(1.0, 0.97, 0.92);
          }
          #include <opaque_fragment>`);
    };
    m.customProgramCacheKey = () => "toon-v1-pearl";
    m.needsUpdate = true;
  };
  const link = (chars: Record<string, any>, t: number) => {
    u.pearlT.value = t;
    if (done) return;
    const ch = chars[p.char || "fable"];
    if (!ch) return;
    let all = true;
    ch.root.traverse((o: any) => {
      if (!o.isMesh || o.userData.toonHull) return;
      const mats = Array.isArray(o.material) ? o.material : [o.material];
      for (const m of mats) {
        if (!names.includes(m?.name)) continue;
        if (!m.isMeshToonMaterial) all = false;
        else patch(m);
      }
    });
    done = all;
  };
  return { object: grp, link } as Prop;
}

/* ---------------------------------------------------------------- выгрузка мешей героя (для model_check) */

/** ``mesh_dump`` — служебная вещь: на первом кадре кладёт в ``window.__meshDump[char]`` меши героя в мировых координатах
 * (позиции, индексы, имя части и материала, цвет) — из них собирается GLB для проверки протыканий в Блендере. */
function meshDump(p: Record<string, any>): Prop {
  const grp = new THREE.Group();
  let done = false;
  const link = (chars: Record<string, any>) => {
    if (done) return;
    // ``obj`` — вместо героя выгрузить вещь сцены (например моти-юзера) по её id.
    let top: any = grp;
    while (top.parent) top = top.parent;
    const ch = p.obj ? { root: top.getObjectByName(`obj:${p.obj}`) } : chars[p.char || "fable"];
    if (!ch?.root) return;
    ch.root.updateMatrixWorld(true);
    const parts: any[] = [];
    const v = new THREE.Vector3();
    ch.root.traverse((o: any) => {
      if (!o.isMesh || o.userData.toonHull || !o.geometry?.attributes?.position) return;
      for (let q: any = o; q; q = q.parent) if (!q.visible) return;
      const m = Array.isArray(o.material) ? o.material[0] : o.material;
      if (m?.visible === false || (m?.transparent && (m?.opacity ?? 1) < 0.05)) return;
      const pos = o.geometry.attributes.position;
      const out = new Array(pos.count * 3);
      for (let i = 0; i < pos.count; i++) {
        v.fromBufferAttribute(pos, i).applyMatrix4(o.matrixWorld);
        out[i * 3] = v.x; out[i * 3 + 1] = v.y; out[i * 3 + 2] = v.z;
      }
      const idx = o.geometry.index ? Array.from(o.geometry.index.array as ArrayLike<number>) : Array.from({ length: pos.count }, (_, i) => i);
      parts.push({ name: o.name || "part", material: m?.name || "mat", color: m?.color ? `#${m.color.getHexString()}` : "#cccccc",
        flip: o.matrixWorld.determinant() < 0, positions: out, indices: idx });
    });
    (window as any).__meshDump = { ...((window as any).__meshDump || {}), [p.obj || p.char || "fable"]: parts };
    done = true;
  };
  return { object: grp, link } as Prop;
}

export const EP14_PROPS: Record<string, (p: Record<string, any>) => Prop> = {
  brain_dial: brainDial,
  sneaky_hand: sneakyHand,
  ep14_screen: ep14Screen,
  sparkles,
  hearts,
  stage_fog: stageFog,
  pearl_finish: pearlFinish,
  mesh_dump: meshDump,
};
