/**
 * Мем «Апач»: юзер и Клод пилят «GTA 7», в окно влетает вертолёт «USAGE LIMIT». Вещи (всё — функция t):
 *
 * - ``apache_heli`` {length, color, label, sub, rotorHz, gun: {start, ramp, hz}, fire: [[t0, t1]…], pods: {out: t}, labels: {gun, pods,
 *   shroud}} — лоу-поли ударный вертолёт: фюзеляж, тандемная кабина, хвост с рулевым винтом, крылышки с ракетными блоками,
 *   подбородочный пулемёт (6 стволов крутятся вокруг оси: разгон за ramp с от start, на больших оборотах стволы подменяются
 *   смаз-диском), несущий винт (на оборотах — полупрозрачный диск-смаз), надписи на бортах и плашки на стволах/блоках,
 *   вспышка дульного пламени в окнах fire;
 * - ``night_city`` {size: [w, h], seed} — задник за окном: ночное небо, звёзды, луна, силуэты домов с окнами;
 * - ``window_open`` {width, height, frame} — рама с переплётом (стена вокруг — отдельными коробками сцены);
 * - ``glass_shards`` {width, height, t0, count, push} — стекло окна: целое до t0, потом осколки летят в комнату и падают;
 * - ``shooting_star`` {t0, dur, from, to} — падающая звезда по небу; ``candle`` {height} — свечка с живым пламенем;
 * - ``code_burst`` {t0, t1, rate, speed, spread} — строчки кода вылетают из экрана дугами;
 * - ``smoke_puffs`` {t0, count, size} — дым после взрыва; ``tracers`` {from, to, fire: [[t0, t1]…]} — трассеры очереди.
 *
 * Экран монитора ``panel: "gta7"`` (desk_ui PANEL_PAINTERS): логотип «GTA 7», код, сборка N% (``progress`` [[t, %]…]),
 * «Релиз: завтра»; с ``crash`` — «429 TOO MANY REQUESTS» и трещины, с ``dead`` — чёрный битый экран.
 */
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { PANEL_PAINTERS } from "./desk_ui.ts";
import type { Prop } from "./props.ts";
import { rng } from "./timeline.ts";

const FONT = (w: number, px: number) => `${w} ${Math.round(px)}px Montserrat, Arial, sans-serif`;
const MONO = (px: number) => `700 ${Math.round(px)}px Consolas, "Courier New", monospace`;
const TAU = Math.PI * 2;

function std(c: string, extra: Partial<THREE.MeshStandardMaterialParameters> = {}) {
  return new THREE.MeshStandardMaterial({ color: new THREE.Color(c), roughness: 0.75, ...extra });
}

function rb(w: number, h: number, d: number, m: THREE.Material, r = Math.min(w, h, d) * 0.25) {
  const o = new THREE.Mesh(new RoundedBoxGeometry(w, h, d, 2, Math.min(r, Math.min(w, h, d) * 0.49)), m);
  o.castShadow = true;
  o.receiveShadow = true;
  return o;
}

function cyl(r0: number, r1: number, h: number, m: THREE.Material, seg = 12) {
  const o = new THREE.Mesh(new THREE.CylinderGeometry(r0, r1, h, seg), m);
  o.castShadow = true;
  return o;
}

function canvasTex(w: number, h: number, draw: (g: CanvasRenderingContext2D, W: number, H: number) => void) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  draw(c.getContext("2d")!, w, h);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}

/** Плашка с надписью (двусторонняя), канвас без света — читается в любой сцене. */
function label(text: string, w: number, h: number, bg = "#f2c230", fg = "#1b1b1f", sub = ""): THREE.Mesh {
  const map = canvasTex(512, Math.round((512 * h) / w), (g, W, H) => {
    g.fillStyle = bg;
    g.fillRect(0, 0, W, H);
    g.strokeStyle = fg;
    g.lineWidth = H * 0.08;
    g.strokeRect(H * 0.05, H * 0.05, W - H * 0.1, H - H * 0.1);
    g.fillStyle = fg;
    g.textAlign = "center";
    g.textBaseline = "middle";
    let px = H * (sub ? 0.46 : 0.6);
    g.font = FONT(900, px);
    const tw = g.measureText(text).width;
    if (tw > W * 0.9) px *= (W * 0.9) / tw;
    g.font = FONT(900, px);
    g.fillText(text, W / 2, H * (sub ? 0.4 : 0.54));
    if (sub) {
      let sp = H * 0.26;
      g.font = FONT(800, sp);
      const sw = g.measureText(sub).width;
      if (sw > W * 0.9) sp *= (W * 0.9) / sw;
      g.font = FONT(800, sp);
      g.fillText(sub, W / 2, H * 0.78);
    }
  });
  const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map, toneMapped: false, side: THREE.DoubleSide }));
  m.userData.toon = false;
  m.userData.outline = false;
  return m;
}

/** Угол вращения при разгоне: 0 до start, линейный рост частоты до hz за ramp, дальше — ровно (аналитический интеграл). */
export function spinAngle(t: number, start: number, ramp: number, hz: number): number {
  const d = t - start;
  if (d <= 0) return 0;
  if (d < ramp) return TAU * hz * (d * d) / (2 * ramp);
  return TAU * hz * (ramp / 2 + (d - ramp));
}

export function spinRate(t: number, start: number, ramp: number, hz: number): number {
  const d = t - start;
  return d <= 0 ? 0 : d < ramp ? (hz * d) / ramp : hz;
}

const inWin = (t: number, wins: number[][] | undefined) => (wins || []).some(([a, b]) => t >= a && t < b);

/* ---------------------------------------------------------------- вертолёт */

function apacheHeli(p: Record<string, any>): Prop {
  const L = p.length ?? 0.9;
  const olive = std(p.color || "#56603f"), dark = std("#2c3026"), glass = std("#1d2a36", { emissive: "#26405a", emissiveIntensity: 0.35, roughness: 0.2 });
  const metal = std("#3a3d42", { metalness: 0.4, roughness: 0.45 });
  const grp = new THREE.Group();
  const add = (o: THREE.Object3D, x: number, y: number, z: number) => {
    o.position.set(x * L, y * L, z * L);
    grp.add(o);
    return o;
  };
  // Фюзеляж и нос, тандемная кабина, горбы двигателей.
  add(rb(0.22 * L, 0.2 * L, 0.55 * L, olive, 0.05 * L), 0, 0, 0.05);
  add(rb(0.17 * L, 0.14 * L, 0.2 * L, olive, 0.05 * L), 0, -0.025, 0.37);
  add(rb(0.15 * L, 0.09 * L, 0.15 * L, glass, 0.03 * L), 0, 0.105, 0.24);
  add(rb(0.16 * L, 0.1 * L, 0.15 * L, glass, 0.03 * L), 0, 0.125, 0.08);
  for (const s of [-1, 1]) add(rb(0.07 * L, 0.08 * L, 0.24 * L, olive, 0.02 * L), s * 0.1, 0.11, -0.08);
  // Хвост: балка, киль, стабилизатор, рулевой винт.
  add(rb(0.07 * L, 0.07 * L, 0.55 * L, olive, 0.02 * L), 0, 0.03, -0.48);
  add(rb(0.025 * L, 0.2 * L, 0.11 * L, olive, 0.01 * L), 0, 0.12, -0.74);
  add(rb(0.22 * L, 0.02 * L, 0.06 * L, olive, 0.008 * L), 0, 0.03, -0.72);
  const tailRotor = new THREE.Group();
  add(tailRotor, 0.03, 0.15, -0.76);
  for (const a of [0, Math.PI / 2]) {
    const b = rb(0.006 * L, 0.2 * L, 0.025 * L, dark, 0.003 * L);
    b.rotation.x = a;
    tailRotor.add(b);
  }
  // Крылышки с ракетными блоками (торцы — тёмные «соты»).
  add(rb(0.56 * L, 0.022 * L, 0.1 * L, olive, 0.008 * L), 0, -0.02, 0.04);
  const pods: THREE.Group[] = [];
  const podFace = canvasTex(128, 128, (g, W) => {
    g.fillStyle = "#3d4433";
    g.fillRect(0, 0, W, W);
    g.fillStyle = "#0e100c";
    for (let i = 0; i < 19; i++) {
      const a = (i / 6) * TAU, r = i === 0 ? 0 : i < 7 ? W * 0.2 : W * 0.38;
      const ai = i < 7 ? a : ((i - 7) / 12) * TAU;
      g.beginPath();
      g.arc(W / 2 + Math.cos(ai) * r, W / 2 + Math.sin(ai) * r, W * 0.07, 0, TAU);
      g.fill();
    }
  });
  for (const s of [-1, 1]) {
    const pod = new THREE.Group();
    add(pod, s * 0.22, -0.075, 0.05);
    const body = cyl(0.045 * L, 0.045 * L, 0.18 * L, olive, 16);
    body.rotation.x = Math.PI / 2;
    pod.add(body);
    const face = new THREE.Mesh(new THREE.CircleGeometry(0.044 * L, 20), new THREE.MeshBasicMaterial({ map: podFace, toneMapped: false }));
    face.position.z = 0.0905 * L;
    face.userData.toon = false;
    face.userData.outline = false;
    pod.add(face);
    // Ракеты выдвигаются из блока (pods.out).
    const rk = cyl(0.012 * L, 0.012 * L, 0.08 * L, std("#d8d2c0"), 8);
    rk.rotation.x = Math.PI / 2;
    rk.name = "rocket";
    pod.add(rk);
    const tip = new THREE.Mesh(new THREE.ConeGeometry(0.012 * L, 0.03 * L, 8), std("#c23a2c"));
    tip.rotation.x = Math.PI / 2;
    tip.name = "rocket_tip";
    pod.add(tip);
    pods.push(pod);
  }
  // Подбородочный пулемёт: башенка, кожух, 6 стволов вокруг оси (+z).
  add(new THREE.Mesh(new THREE.SphereGeometry(0.055 * L, 14, 10), metal), 0, -0.115, 0.33);
  const gun = new THREE.Group();
  add(gun, 0, -0.13, 0.4);
  const shroud = cyl(0.036 * L, 0.036 * L, 0.08 * L, metal, 16);
  shroud.rotation.x = Math.PI / 2;
  gun.add(shroud);
  const barrels = new THREE.Group();
  barrels.position.z = 0.15 * L;
  gun.add(barrels);
  for (let i = 0; i < 6; i++) {
    const a = (i / 6) * TAU;
    const b = cyl(0.007 * L, 0.007 * L, 0.24 * L, std("#2a2c30", { metalness: 0.5, roughness: 0.4 }), 8);
    b.rotation.x = Math.PI / 2;
    b.position.set(Math.cos(a) * 0.022 * L, Math.sin(a) * 0.022 * L, 0);
    barrels.add(b);
  }
  for (const z of [-0.05, 0.08]) {
    const ring = cyl(0.03 * L, 0.03 * L, 0.012 * L, metal, 14);
    ring.rotation.x = Math.PI / 2;
    ring.position.z = z * L;
    barrels.add(ring);
  }
  // Смаз стволов на оборотах: диск с размытыми полосами (подмена модели).
  const blurTex = canvasTex(256, 256, (g, W) => {
    g.clearRect(0, 0, W, W);
    g.translate(W / 2, W / 2);
    for (let i = 0; i < 24; i++) {
      g.strokeStyle = i % 3 ? "rgba(60,62,68,0.55)" : "rgba(200,200,205,0.6)";
      g.lineWidth = 6;
      g.beginPath();
      g.arc(0, 0, W * (0.18 + (i % 6) * 0.05), (i / 24) * TAU, (i / 24) * TAU + 1.2);
      g.stroke();
    }
  });
  const gunBlur = new THREE.Mesh(new THREE.CircleGeometry(0.04 * L, 24), new THREE.MeshBasicMaterial({ map: blurTex, transparent: true, depthWrite: false,
    toneMapped: false, side: THREE.DoubleSide }));
  gunBlur.position.z = 0.27 * L;
  gunBlur.userData.toon = false;
  gunBlur.userData.outline = false;
  gun.add(gunBlur);
  const gunSide = new THREE.Mesh(new THREE.CylinderGeometry(0.03 * L, 0.03 * L, 0.24 * L, 16, 1, true), new THREE.MeshBasicMaterial({ map: blurTex,
    transparent: true, depthWrite: false, toneMapped: false, side: THREE.DoubleSide, opacity: 0.85 }));
  gunSide.rotation.x = Math.PI / 2;
  gunSide.position.z = 0.15 * L;
  gunSide.userData.toon = false;
  gunSide.userData.outline = false;
  gun.add(gunSide);
  // Дульное пламя.
  const flashTex = canvasTex(256, 256, (g, W) => {
    const gr = g.createRadialGradient(W / 2, W / 2, 0, W / 2, W / 2, W / 2);
    gr.addColorStop(0, "rgba(255,255,230,1)");
    gr.addColorStop(0.35, "rgba(255,200,80,0.95)");
    gr.addColorStop(1, "rgba(255,120,20,0)");
    g.fillStyle = gr;
    g.beginPath();
    for (let i = 0; i < 16; i++) {
      const a = (i / 16) * TAU, r = i % 2 ? W * 0.22 : W * 0.5;
      g.lineTo(W / 2 + Math.cos(a) * r, W / 2 + Math.sin(a) * r);
    }
    g.fill();
  });
  const flash = new THREE.Sprite(new THREE.SpriteMaterial({ map: flashTex, transparent: true, depthWrite: false, toneMapped: false }));
  flash.position.z = 0.3 * L;
  flash.userData.toon = false;
  flash.userData.outline = false;
  gun.add(flash);
  // Несущий винт: мачта, втулка, 4 лопасти; на оборотах — диск-смаз.
  add(cyl(0.015 * L, 0.02 * L, 0.08 * L, metal), 0, 0.2, 0.02);
  const rotor = new THREE.Group();
  add(rotor, 0, 0.245, 0.02);
  for (let i = 0; i < 4; i++) {
    const bl = rb(0.6 * L, 0.008 * L, 0.05 * L, dark, 0.004 * L);
    bl.position.x = 0.3 * L;
    const arm = new THREE.Group();
    arm.rotation.y = (i / 4) * TAU;
    arm.add(bl);
    rotor.add(arm);
  }
  const discTex = canvasTex(512, 512, (g, W) => {
    g.translate(W / 2, W / 2);
    for (let i = 0; i < 4; i++) {
      const a = (i / 4) * TAU;
      const gr = g.createConicGradient ? g.createConicGradient(a, 0, 0) : null;
      if (gr) {
        gr.addColorStop(0, "rgba(30,32,28,0.75)");
        gr.addColorStop(0.08, "rgba(30,32,28,0.1)");
        gr.addColorStop(0.25, "rgba(30,32,28,0)");
        gr.addColorStop(1, "rgba(30,32,28,0)");
        g.fillStyle = gr;
      } else g.fillStyle = "rgba(30,32,28,0.15)";
      g.beginPath();
      g.arc(0, 0, W * 0.49, 0, TAU);
      g.fill();
    }
    g.strokeStyle = "rgba(230,230,220,0.35)";
    g.lineWidth = 4;
    for (const r of [0.3, 0.42, 0.48]) {
      g.beginPath();
      g.arc(0, 0, W * r, 0, TAU);
      g.stroke();
    }
  });
  const disc = new THREE.Mesh(new THREE.CircleGeometry(0.62 * L, 48), new THREE.MeshBasicMaterial({ map: discTex, transparent: true, depthWrite: false,
    toneMapped: false, side: THREE.DoubleSide }));
  disc.rotation.x = -Math.PI / 2;
  disc.userData.toon = false;
  disc.userData.outline = false;
  rotor.add(disc);
  // Надписи: борта, кожух пулемёта, ракетные блоки.
  const lab = p.label ?? "USAGE LIMIT", sub = p.sub ?? "лимиты кончились";
  for (const s of [-1, 1]) {
    const side = label(lab, 0.34 * L, 0.11 * L, "#f2c230", "#1b1b1f", sub);
    side.position.set(s * 0.1115 * L, 0.0, 0.02 * L);
    side.rotation.y = s * Math.PI / 2;
    grp.add(side);
  }
  const lb = p.labels || {};
  const gunLab = label(lb.gun ?? "rate limit", 0.15 * L, 0.045 * L, "#e23a2c", "#ffffff");
  gunLab.position.set(0, 0.04 * L, 0.0);
  gunLab.rotation.x = -Math.PI / 3;
  gun.add(gunLab);
  const shrLab = label(lb.shroud ?? "context window", 0.17 * L, 0.04 * L, "#ffffff", "#1b1b1f");
  shrLab.position.set(0, 0.036 * L, 0.15 * L);
  shrLab.rotation.x = -Math.PI / 2;
  barrels.parent!.add(shrLab);
  pods.forEach((pod) => {
    // Плашка на верхне-передней грани блока под 45° — читается и сверху, и из комнаты.
    const pl = label(lb.pods ?? "weekly cap", 0.17 * L, 0.055 * L, "#f2c230", "#1b1b1f");
    pl.position.set(0, 0.035 * L, 0.05 * L);
    pl.rotation.x = -Math.PI / 4;
    pod.add(pl);
  });
  grp.traverse((o: any) => {
    if (o.isMesh && o.userData.toon !== false) {
      o.castShadow = true;
      o.receiveShadow = true;
    }
  });
  const gunS = p.gun || { start: 1e9, ramp: 1, hz: 12 };
  const rotorHz = p.rotorHz ?? 5;
  const update = (t: number) => {
    // Несущий винт: лопасти видны на малых оборотах; на рабочих — диск-смаз и едва заметные лопасти.
    const rate = p.rotorStart !== undefined ? spinRate(t, p.rotorStart, p.rotorRamp ?? 1, rotorHz) : rotorHz;
    const ang = p.rotorStart !== undefined ? spinAngle(t, p.rotorStart, p.rotorRamp ?? 1, rotorHz) : TAU * rotorHz * t;
    rotor.rotation.y = ang;
    const fast = Math.min(1, rate / 3);
    (disc.material as THREE.MeshBasicMaterial).opacity = 0.9 * fast;
    disc.visible = fast > 0.05;
    for (const arm of rotor.children) if (arm !== disc) arm.visible = fast < 0.95 || Math.floor(t * 30) % 3 === 0;
    tailRotor.rotation.x = TAU * rotorHz * 4.3 * t;
    // Пулемёт: разгон; на оборотах > 4 Гц стволы подменяются смазом.
    const gr = spinRate(t, gunS.start, gunS.ramp, gunS.hz);
    barrels.rotation.z = spinAngle(t, gunS.start, gunS.ramp, gunS.hz);
    const blur = gr > 4;
    for (const b of barrels.children) b.visible = !blur || Math.floor(t * 30) % 4 === 0;
    gunBlur.visible = gunSide.visible = blur;
    gunBlur.rotation.z = -barrels.rotation.z;
    const firing = inWin(t, p.fire);
    flash.visible = firing && Math.floor(t * 30) % 2 === 0;
    if (flash.visible) {
      const r = rng(Math.floor(t * 30) + 7);
      flash.scale.setScalar((0.14 + r() * 0.08) * L);
      flash.material.rotation = r() * TAU;
    }
    // Ракеты: выдвигаются из блоков за 0.15 с от pods.out (с замахом назад).
    const out = p.pods?.out;
    const k = out === undefined ? 0 : Math.max(0, Math.min(1, (t - out) / 0.15));
    const back = out !== undefined && t >= out - 0.08 && t < out ? -0.02 : 0;
    for (const pod of pods) {
      for (const c of pod.children) {
        if (c.name === "rocket") c.position.z = (0.06 + 0.06 * k + back) * L;
        if (c.name === "rocket_tip") c.position.z = (0.115 + 0.06 * k + back) * L;
      }
    }
  };
  update(0);
  return { object: grp, update };
}

/* ---------------------------------------------------------------- окно, город, стекло */

function nightCity(p: Record<string, any>): Prop {
  const [w, h] = p.size || [8, 4];
  const r = rng(p.seed ?? 3);
  const map = canvasTex(2048, Math.round((2048 * h) / w), (g, W, H) => {
    const sky = g.createLinearGradient(0, 0, 0, H);
    sky.addColorStop(0, "#0b1030");
    sky.addColorStop(0.6, "#28245a");
    sky.addColorStop(1, "#5a3a6e");
    g.fillStyle = sky;
    g.fillRect(0, 0, W, H);
    g.fillStyle = "#fff8e0";
    for (let i = 0; i < 260; i++) g.fillRect(r() * W, r() * H * 0.6, r() < 0.1 ? 4 : 2, r() < 0.1 ? 4 : 2);
    g.fillStyle = "#fff3c8";
    g.beginPath();
    g.arc(W * 0.78, H * 0.2, H * 0.06, 0, TAU);
    g.fill();
    for (let layer = 0; layer < 2; layer++) {
      let x = 0;
      while (x < W) {
        const bw = W * (0.03 + r() * 0.05), bh = H * (layer ? 0.18 + r() * 0.22 : 0.28 + r() * 0.3);
        g.fillStyle = layer ? "#1a1630" : "#2a2448";
        g.fillRect(x, H - bh, bw, bh);
        g.fillStyle = layer ? "rgba(255,200,110,0.85)" : "rgba(255,210,140,0.55)";
        for (let wy = H - bh + 10; wy < H - 8; wy += 18) for (let wx = x + 6; wx < x + bw - 8; wx += 14) if (r() < 0.35) g.fillRect(wx, wy, 7, 9);
        x += bw + W * 0.004;
      }
    }
  });
  const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map, toneMapped: false, fog: false }));
  m.position.y = h / 2;
  m.userData.toon = false;
  m.userData.outline = false;
  const grp = new THREE.Group();
  grp.add(m);
  return { object: grp };
}

function windowOpen(p: Record<string, any>): Prop {
  const w = p.width ?? 1.0, h = p.height ?? 0.75, f = p.frame ?? 0.04;
  const m = std(p.color || "#e9dcc6");
  const grp = new THREE.Group();
  const bar = (bw: number, bh: number, x: number, y: number) => {
    const o = rb(bw, bh, 0.05, m, 0.008);
    o.position.set(x, y, 0);
    grp.add(o);
  };
  bar(w + 2 * f, f, 0, -f / 2);
  bar(w + 2 * f, f, 0, h + f / 2);
  bar(f, h, -w / 2 - f / 2, h / 2);
  bar(f, h, w / 2 + f / 2, h / 2);
  bar(f * 0.6, h, 0, h / 2);
  const sill = rb(w + 0.12, 0.03, 0.12, m, 0.008);
  sill.position.set(0, -f - 0.015, 0.04);
  grp.add(sill);
  return { object: grp };
}

function glassShards(p: Record<string, any>): Prop {
  const w = p.width ?? 1.0, h = p.height ?? 0.75, t0 = p.t0 ?? 1e9, n = p.count ?? 46;
  const grp = new THREE.Group();
  const gm = new THREE.MeshBasicMaterial({ color: "#bfe3ff", transparent: true, opacity: 0.28, depthWrite: false, side: THREE.DoubleSide, toneMapped: false });
  const pane = new THREE.Mesh(new THREE.PlaneGeometry(w, h), gm);
  pane.position.y = h / 2;
  pane.userData.toon = false;
  pane.userData.outline = false;
  grp.add(pane);
  // Блик на стекле — диагональные полосы.
  const glint = new THREE.Mesh(new THREE.PlaneGeometry(w * 0.05, h * 0.8), new THREE.MeshBasicMaterial({ color: "#ffffff", transparent: true, opacity: 0.14,
    depthWrite: false, toneMapped: false }));
  glint.position.set(-w * 0.25, h / 2, 0.002);
  glint.rotation.z = 0.5;
  glint.userData.toon = false;
  glint.userData.outline = false;
  grp.add(glint);
  const r = rng(p.seed ?? 21);
  const shards: { m: THREE.Mesh; p0: THREE.Vector3; v: THREE.Vector3; w: THREE.Vector3 }[] = [];
  const sm = new THREE.MeshBasicMaterial({ color: "#d8f0ff", transparent: true, opacity: 0.75, side: THREE.DoubleSide, depthWrite: false, toneMapped: false });
  for (let i = 0; i < n; i++) {
    const s = 0.03 + r() * 0.07;
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array([0, s, 0, -s * (0.4 + r() * 0.6), -s * 0.6, 0, s * (0.4 + r() * 0.6), -s * 0.5, 0]), 3));
    const m = new THREE.Mesh(geo, sm);
    m.userData.toon = false;
    m.userData.outline = false;
    m.visible = false;
    grp.add(m);
    const p0 = new THREE.Vector3((r() - 0.5) * w, r() * h, 0);
    const push = p.push ?? 1.6;
    const v = new THREE.Vector3((p0.x / w) * 1.2 + (r() - 0.5) * 0.6, 0.3 + r() * 0.8, push * (0.6 + r() * 0.7));
    shards.push({ m, p0, v, w: new THREE.Vector3(r() * 12 - 6, r() * 12 - 6, r() * 12 - 6) });
  }
  const floor = p.floor ?? -0.75;
  return {
    object: grp,
    update: (t) => {
      const broken = t >= t0;
      pane.visible = glint.visible = !broken;
      for (const s of shards) {
        s.m.visible = broken;
        if (!broken) continue;
        const d = Math.min(t - t0, 2.5);
        const y = s.p0.y + s.v.y * d - 4.9 * d * d;
        const landed = y < floor;
        const dd = landed ? Math.max(0, (s.v.y + Math.sqrt(s.v.y * s.v.y + 4 * 4.9 * (s.p0.y - floor))) / (2 * 4.9)) : d;
        s.m.position.set(s.p0.x + s.v.x * dd, landed ? floor : y, s.p0.z + s.v.z * dd);
        s.m.rotation.set(s.w.x * dd, s.w.y * dd, s.w.z * dd);
      }
    },
  };
}

function shootingStar(p: Record<string, any>): Prop {
  const t0 = p.t0 ?? 0, dur = p.dur ?? 0.8;
  const from = new THREE.Vector3(...((p.from || [-1, 1, 0]) as [number, number, number]));
  const to = new THREE.Vector3(...((p.to || [1, 0.6, 0]) as [number, number, number]));
  const tex = canvasTex(512, 64, (g, W, H) => {
    const gr = g.createLinearGradient(0, 0, W, 0);
    gr.addColorStop(0, "rgba(255,255,255,0)");
    gr.addColorStop(0.85, "rgba(255,245,200,0.8)");
    gr.addColorStop(1, "rgba(255,255,255,1)");
    g.fillStyle = gr;
    g.beginPath();
    g.moveTo(0, H / 2);
    g.lineTo(W * 0.96, H * 0.2);
    g.arc(W * 0.96, H / 2, H * 0.3, -Math.PI / 2, Math.PI / 2);
    g.closePath();
    g.fill();
  });
  const len = p.tail ?? 0.6;
  const m = new THREE.Mesh(new THREE.PlaneGeometry(len, len / 7), new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false, toneMapped: false }));
  m.userData.toon = false;
  m.userData.outline = false;
  const grp = new THREE.Group();
  grp.add(m);
  const dir = to.clone().sub(from);
  m.rotation.z = Math.atan2(dir.y, dir.x);
  return {
    object: grp,
    update: (t) => {
      const k = (t - t0) / dur;
      m.visible = k >= 0 && k <= 1;
      if (!m.visible) return;
      const head = from.clone().lerp(to, k);
      m.position.copy(head).addScaledVector(dir.clone().normalize(), -len / 2);
      (m.material as THREE.MeshBasicMaterial).opacity = Math.sin(k * Math.PI);
    },
  };
}

function candle(p: Record<string, any>): Prop {
  const h = p.height ?? 0.08, r = p.radius ?? 0.015;
  const grp = new THREE.Group();
  const wax = cyl(r, r, h, std("#f6efe2"), 14);
  wax.position.y = h / 2;
  grp.add(wax);
  const wick = cyl(0.0015, 0.0015, 0.012, std("#222"), 6);
  wick.position.y = h + 0.006;
  grp.add(wick);
  const flame = new THREE.Mesh(new THREE.SphereGeometry(r * 0.55, 12, 10), new THREE.MeshBasicMaterial({ color: "#ffcf5a", toneMapped: false }));
  flame.scale.set(1, 1.9, 1);
  flame.position.y = h + 0.02;
  flame.userData.toon = false;
  flame.userData.outline = false;
  grp.add(flame);
  const core = new THREE.Mesh(new THREE.SphereGeometry(r * 0.3, 10, 8), new THREE.MeshBasicMaterial({ color: "#fff6d8", toneMapped: false }));
  core.position.y = h + 0.017;
  core.userData.toon = false;
  core.userData.outline = false;
  grp.add(core);
  return {
    object: grp,
    update: (t, state) => {
      const on = state.lit !== false;
      flame.visible = core.visible = on;
      const f = 1 + 0.12 * Math.sin(t * 23) + 0.08 * Math.sin(t * 37 + 1);
      flame.scale.set(1, 1.9 * f, 1);
      flame.rotation.z = 0.08 * Math.sin(t * 11);
    },
  };
}

const SNIPPETS = ["spawn_city(vice)", "npc.ai = true", "<GTA7 />", "cars.push(lambo)", "rain.reflect()", "map.size *= 10", "online.enable()",
  "physics.v2()", "radio.add(phonk)", "police.stars++", "fps = 240", "story.load()"];
const SYN = ["#ffd166", "#06d6a0", "#ef476f", "#8ecae6", "#f78c6b", "#c3a6ff"];

function codeBurst(p: Record<string, any>): Prop {
  const t0 = p.t0 ?? 0, t1 = p.t1 ?? 1, rate = p.rate ?? 8, life = p.life ?? 1.2;
  const grp = new THREE.Group();
  const mats = SNIPPETS.map((s, i) => new THREE.SpriteMaterial({
    map: canvasTex(512, 96, (g, W, H) => {
      g.font = MONO(H * 0.55);
      const tw = g.measureText(s).width;
      g.fillStyle = "rgba(10,14,30,0.82)";
      g.beginPath();
      g.roundRect(0, H * 0.08, Math.min(W, tw + H * 0.5), H * 0.84, H * 0.2);
      g.fill();
      g.fillStyle = SYN[i % SYN.length];
      g.textBaseline = "middle";
      g.fillText(s, H * 0.25, H / 2);
    }), transparent: true, depthWrite: false, toneMapped: false,
  }));
  const n = Math.ceil((t1 - t0) * rate) + 1;
  const sprites: THREE.Sprite[] = [];
  for (let i = 0; i < Math.min(n, 60); i++) {
    const s = new THREE.Sprite(mats[i % mats.length]);
    s.userData.toon = false;
    s.userData.outline = false;
    s.renderOrder = 6;
    grp.add(s);
    sprites.push(s);
  }
  const r = rng(p.seed ?? 5);
  const vs = sprites.map(() => new THREE.Vector3((r() - 0.5) * (p.spread ?? 1.2), 0.3 + r() * 0.5, 0.12 + r() * 0.3).multiplyScalar(p.speed ?? 0.6));
  const sz = p.size ?? 0.09;
  return {
    object: grp,
    update: (t) => {
      sprites.forEach((s, i) => {
        const b = t0 + i / rate;
        const d = t - b;
        s.visible = d >= 0 && d < life && b < t1;
        if (!s.visible) return;
        const v = vs[i];
        s.position.set(v.x * d, v.y * d - 0.25 * d * d, v.z * d);
        const k = Math.min(1, d / 0.15);
        s.scale.set(sz * 5.3 * k, sz * k, 1);
        s.material.opacity = d > life - 0.3 ? (life - d) / 0.3 : 1;
      });
    },
  };
}

function smokePuffs(p: Record<string, any>): Prop {
  const t0 = p.t0 ?? 0, n = p.count ?? 14, size = p.size ?? 0.12;
  const grp = new THREE.Group();
  const r = rng(p.seed ?? 9);
  const puffs = Array.from({ length: n }, (_, i) => {
    const m = new THREE.Mesh(new THREE.IcosahedronGeometry(size, 1), std(i % 3 ? "#5b5660" : "#3e3a44", { transparent: true, opacity: 0.85, flatShading: true }));
    m.visible = false;
    grp.add(m);
    return { m, d: new THREE.Vector3((r() - 0.5) * 0.6, 0.4 + r() * 0.5, (r() - 0.3) * 0.4), delay: r() * 0.5, s: 0.6 + r() * 0.8 };
  });
  return {
    object: grp,
    update: (t) => {
      for (const q of puffs) {
        const d = t - t0 - q.delay;
        q.m.visible = d >= 0;
        if (d < 0) continue;
        const k = 1 - Math.exp(-d * 1.4);
        q.m.position.set(q.d.x * k, q.d.y * k * 0.9 + 0.05 * d, q.d.z * k);
        q.m.scale.setScalar(q.s * (0.3 + 1.2 * k));
        q.m.rotation.set(d * 0.4, d * 0.3, 0);
        (q.m.material as THREE.MeshStandardMaterial).opacity = Math.max(0.25, 0.85 - d * 0.12);
      }
    },
  };
}

function tracers(p: Record<string, any>): Prop {
  const from = new THREE.Vector3(...((p.from || [0, 0, 0]) as [number, number, number]));
  const to = new THREE.Vector3(...((p.to || [0, 0, 1]) as [number, number, number]));
  const grp = new THREE.Group();
  const mat = new THREE.MeshBasicMaterial({ color: "#ffd36a", toneMapped: false, transparent: true, opacity: 0.95 });
  const lines = Array.from({ length: 6 }, () => {
    const m = new THREE.Mesh(new THREE.CylinderGeometry(0.004, 0.004, 1, 6), mat);
    m.userData.toon = false;
    m.userData.outline = false;
    grp.add(m);
    return m;
  });
  const dir = to.clone().sub(from);
  const len = dir.length();
  const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.clone().normalize());
  return {
    object: grp,
    update: (t) => {
      const on = inWin(t, p.fire);
      const f = Math.floor(t * 30);
      lines.forEach((m, i) => {
        m.visible = on;
        if (!on) return;
        const r = rng(f * 13 + i);
        const a = r(), seg = 0.18 + r() * 0.22;
        const jitter = new THREE.Vector3((r() - 0.5) * 0.08, (r() - 0.5) * 0.08, (r() - 0.5) * 0.08);
        m.position.copy(from).addScaledVector(dir, a * (1 - seg) + seg / 2).add(jitter);
        m.quaternion.copy(q);
        m.scale.set(1, len * seg, 1);
      });
    },
  };
}

/* ---------------------------------------------------------------- экран «GTA 7» */

const CODE = ["import { City } from './vice'", "const map = new City({ size: 'XXL' })", "for (const npc of crowd) npc.think()", "weather.rain = true",
  "cars.spawn(5000)", "police.wanted(5)", "radio.play('phonk.mp3')", "render.rtx = 'ULTRA'", "// TODO: сюжет", "online.servers = 1000",
  "ship('GTA7', 'завтра')", "physics.ragdoll = true"];

export function paintGta7(g: CanvasRenderingContext2D, W: number, H: number, t: number, p: Record<string, any>) {
  const crash = p.crash ?? 1e9, dead = p.dead ?? 1e9;
  const tt = p.t0 !== undefined ? t + p.t0 : t;
  if (tt >= dead) {
    g.fillStyle = "#050507";
    g.fillRect(0, 0, W, H);
    cracks(g, W, H, 11, "rgba(200,210,230,0.55)", 12);
    return;
  }
  const bg = g.createLinearGradient(0, 0, 0, H);
  bg.addColorStop(0, "#14102a");
  bg.addColorStop(1, "#2a1238");
  g.fillStyle = bg;
  g.fillRect(0, 0, W, H);
  // Код слева, бежит вверх.
  g.font = MONO(H * 0.038);
  const lh = H * 0.052, off = (tt * 1.4 * lh) % lh;
  const start = Math.floor(tt * 1.4);
  for (let i = 0; i < 20; i++) {
    const line = CODE[(start + i) % CODE.length];
    g.fillStyle = SYN[(start + i) % SYN.length];
    g.globalAlpha = 0.55;
    g.fillText(line, W * 0.03, H * 0.06 + i * lh - off);
  }
  g.globalAlpha = 1;
  // Логотип: «GRAND THEFT AUTO» и большая «VII», закатный градиент, чёрная обводка.
  const cx = W * 0.62, cy = H * 0.34;
  g.textAlign = "center";
  g.textBaseline = "middle";
  g.font = FONT(900, H * 0.07);
  g.fillStyle = "#ffffff";
  g.strokeStyle = "#000";
  g.lineWidth = H * 0.012;
  g.strokeText("GRAND THEFT AUTO", cx, cy - H * 0.17);
  g.fillText("GRAND THEFT AUTO", cx, cy - H * 0.17);
  const pulse = 1 + 0.03 * Math.sin(tt * 6);
  g.font = FONT(900, H * 0.3 * pulse);
  const gr = g.createLinearGradient(cx, cy - H * 0.15, cx, cy + H * 0.15);
  gr.addColorStop(0, "#ffd166");
  gr.addColorStop(0.5, "#ff6b9a");
  gr.addColorStop(1, "#8a5cff");
  g.lineWidth = H * 0.03;
  g.strokeText("GTA 7", cx, cy + H * 0.03);
  g.fillStyle = gr;
  g.fillText("GTA 7", cx, cy + H * 0.03);
  // Сборка N% и дата релиза.
  const prog: number[][] = p.progress || [[0, 10], [10, 99]];
  let pct = prog[0][1];
  for (let i = 0; i < prog.length - 1; i++) {
    const [a, va] = prog[i], [b, vb] = prog[i + 1];
    if (tt >= a && tt < b) pct = va + (vb - va) * ((tt - a) / (b - a));
    if (tt >= b) pct = vb;
  }
  const bx = W * 0.36, by = H * 0.7, bw = W * 0.56, bh = H * 0.07;
  g.fillStyle = "#0b0816";
  g.fillRect(bx, by, bw, bh);
  const fill = g.createLinearGradient(bx, 0, bx + bw, 0);
  fill.addColorStop(0, "#06d6a0");
  fill.addColorStop(1, "#ffd166");
  g.fillStyle = tt >= crash ? "#e23a2c" : fill;
  g.fillRect(bx + 4, by + 4, (bw - 8) * Math.min(1, pct / 100), bh - 8);
  g.strokeStyle = "#ffffff";
  g.lineWidth = 3;
  g.strokeRect(bx, by, bw, bh);
  g.font = FONT(800, H * 0.05);
  g.fillStyle = "#ffffff";
  g.fillText(`СБОРКА: ${Math.floor(pct)}%`, bx + bw / 2, by - H * 0.045);
  g.font = FONT(800, H * 0.045);
  g.fillStyle = "#ffd166";
  g.fillText("РЕЛИЗ: ЗАВТРА 🚀".replace(" 🚀", ""), bx + bw / 2, by + bh + H * 0.06);
  if (tt >= crash) {
    // 429: красная плашка поверх, мигает; трещины.
    const on = Math.floor(tt * 8) % 2 === 0;
    g.fillStyle = on ? "rgba(226,58,44,0.92)" : "rgba(120,10,10,0.92)";
    g.fillRect(0, H * 0.4, W, H * 0.24);
    g.fillStyle = "#ffffff";
    g.font = FONT(900, H * 0.09);
    g.fillText("429 TOO MANY REQUESTS", W / 2, H * 0.49);
    g.font = FONT(800, H * 0.05);
    g.fillText("usage limit reached · resets in 3 days", W / 2, H * 0.58);
    cracks(g, W, H, 5, "rgba(255,255,255,0.7)", 6);
  }
  g.textAlign = "left";
}

function cracks(g: CanvasRenderingContext2D, W: number, H: number, seed: number, color: string, n: number) {
  const r = rng(seed);
  g.strokeStyle = color;
  g.lineWidth = 3;
  const cx = W * (0.4 + r() * 0.2), cy = H * (0.4 + r() * 0.2);
  for (let i = 0; i < n; i++) {
    let x = cx, y = cy;
    const a0 = (i / n) * TAU + r() * 0.4;
    g.beginPath();
    g.moveTo(x, y);
    for (let k = 0; k < 6; k++) {
      const a = a0 + (r() - 0.5) * 0.7;
      x += Math.cos(a) * W * 0.08;
      y += Math.sin(a) * H * 0.1;
      g.lineTo(x, y);
    }
    g.stroke();
  }
}

PANEL_PAINTERS.gta7 = paintGta7;

export const APACHE_PROPS: Record<string, (p: Record<string, any>) => Prop> = {
  apache_heli: apacheHeli,
  night_city: nightCity,
  window_open: windowOpen,
  glass_shards: glassShards,
  shooting_star: shootingStar,
  candle,
  code_burst: codeBurst,
  smoke_puffs: smokePuffs,
  tracers,
};
