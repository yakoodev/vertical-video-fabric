/**
 * Принципы анимации — удар: 2D-спрайты «ударных линий» в точке контакта (завитки swirl, лучи lines, звезда star) на
 * несколько кадров с «кипением» (каждый кадр — свой засеянный вариант), стоп-кадр (freeze — time.ts) и тряска
 * камеры (camera.shake движка) — последние два слой добавляет в сцену при загрузке.
 */
import * as THREE from "three";
import { rng } from "../timeline.ts";

export interface ImpactSpec {
  t: number;
  /** Точка удара, или герой + кость (hand_r, head, body) + смещение [x, y, z] в мире. */
  at?: number[];
  char?: string;
  bone?: string;
  offset?: number[];
  style?: "swirl" | "lines" | "star";
  /** Размер спрайта (м) и сколько кадров он виден (fps слоя). */
  size?: number;
  frames?: number;
  color?: string;
  ink?: string;
  /** Стоп-кадр: кадры (fps слоя) и кто замирает (по умолчанию все герои). */
  freeze?: number;
  freezeChars?: string[];
  /** Тряска камеры: амплитуда (м) и длительность (с); вспышка 0..1. */
  shake?: number;
  shakeDur?: number;
  flash?: number;
  seed?: number;
}

const VARIANTS = 3;

/** Ударные линии одного кадра (прозрачный фон, белое с тёмной обводкой). */
export function impactCanvas(style: string, seed: number, color = "#ffffff", ink = "#1d1a22"): HTMLCanvasElement {
  const S = 512, c = document.createElement("canvas");
  c.width = c.height = S;
  const g = c.getContext("2d")!;
  const r = rng(seed);
  g.translate(S / 2, S / 2);
  g.lineCap = "round";
  g.lineJoin = "round";
  const strokeBoth = (w: number) => {
    g.strokeStyle = ink;
    g.lineWidth = w + 10;
    g.stroke();
    g.strokeStyle = color;
    g.lineWidth = w;
    g.stroke();
  };
  if (style === "swirl") {
    // Завитки: 5–6 дуг-полумесяцев вокруг центра, закручены, разной длины и толщины.
    const n = 5 + Math.floor(r() * 2);
    for (let i = 0; i < n; i++) {
      const a0 = (i / n) * Math.PI * 2 + r() * 0.5;
      const R0 = S * (0.16 + r() * 0.08), R1 = S * (0.36 + r() * 0.1);
      g.beginPath();
      for (let k = 0; k <= 16; k++) {
        const u = k / 16;
        const a = a0 + u * (1.3 + r() * 0.05);
        const rr = R0 + (R1 - R0) * u;
        if (k === 0) g.moveTo(Math.cos(a) * rr, Math.sin(a) * rr);
        else g.lineTo(Math.cos(a) * rr, Math.sin(a) * rr);
      }
      strokeBoth(10 + r() * 10);
    }
  } else if (style === "star") {
    const n = 12;
    g.beginPath();
    for (let i = 0; i <= n * 2; i++) {
      const a = (i / (n * 2)) * Math.PI * 2;
      const rr = i % 2 ? S * (0.18 + r() * 0.05) : S * (0.36 + r() * 0.1);
      if (i === 0) g.moveTo(Math.cos(a) * rr, Math.sin(a) * rr);
      else g.lineTo(Math.cos(a) * rr, Math.sin(a) * rr);
    }
    g.closePath();
    g.fillStyle = color;
    g.strokeStyle = ink;
    g.lineWidth = 10;
    g.fill();
    g.stroke();
  } else {
    // Лучи: клинья от кольца наружу, толстые у основания.
    const n = 14;
    for (let i = 0; i < n; i++) {
      const a = (i / n) * Math.PI * 2 + r() * 0.2;
      const r0 = S * (0.12 + r() * 0.06), r1 = S * (0.32 + r() * 0.16), w = 0.07 + r() * 0.05;
      g.beginPath();
      g.moveTo(Math.cos(a - w) * r0, Math.sin(a - w) * r0);
      g.lineTo(Math.cos(a) * r1, Math.sin(a) * r1);
      g.lineTo(Math.cos(a + w) * r0, Math.sin(a + w) * r0);
      g.closePath();
      g.fillStyle = color;
      g.strokeStyle = ink;
      g.lineWidth = 8;
      g.stroke();
      g.fill();
    }
  }
  return c;
}

interface Item { spec: ImpactSpec; sprite: THREE.Sprite; mats: THREE.SpriteMaterial[] }

export class Impacts {
  items: Item[] = [];

  constructor(specs: ImpactSpec[], scene: THREE.Scene) {
    for (const s of specs) {
      const mats: THREE.SpriteMaterial[] = [];
      for (let v = 0; v < VARIANTS; v++) {
        const t = new THREE.CanvasTexture(impactCanvas(s.style || "swirl", (s.seed ?? 11) * 31 + v, s.color, s.ink));
        t.colorSpace = THREE.SRGBColorSpace;
        mats.push(new THREE.SpriteMaterial({ map: t, transparent: true, depthTest: false, depthWrite: false, toneMapped: false }));
      }
      const sprite = new THREE.Sprite(mats[0]);
      sprite.userData.toon = false;
      sprite.userData.outline = false;
      sprite.renderOrder = 20;
      sprite.visible = false;
      scene.add(sprite);
      this.items.push({ spec: s, sprite, mats });
    }
  }

  update(t: number, fps: number, where: (s: ImpactSpec) => THREE.Vector3) {
    for (const it of this.items) {
      const s = it.spec;
      const n = s.frames ?? 5;
      const frame = Math.floor((t - s.t) * fps + 1e-4);
      const on = frame >= 0 && frame < n;
      it.sprite.visible = on;
      if (!on) continue;
      it.sprite.material = it.mats[frame % VARIANTS];
      it.sprite.position.copy(where(s));
      // Вспыхивает крупно, держится, на последнем кадре тает.
      const k = frame === 0 ? 0.7 : frame === 1 ? 1.12 : 1;
      it.sprite.scale.setScalar((s.size ?? 0.3) * k);
      it.sprite.material.opacity = frame === n - 1 && n > 2 ? 0.55 : 1;
      it.sprite.material.rotation = (frame * 0.35) % (Math.PI * 2);
    }
  }
}
