/**
 * Входы и выходы-маски (in/out clockWipe, blinds, pixelDissolve, cardFlip…): слой раскрывается фигурной маской в
 * своей системе координат (поворачивается и масштабируется вместе с ним). Параметры — данными, по мотивам пресетов
 * storytold/effectcraft `crates/engine/presets/transitions.json` (MIT, docs/NOTICE-motion.md): угол, ширина
 * планок, размер блоков, сетка карточек. Мягкого края у маски нет (clip в canvas жёсткий).
 */
import { clamp01, ease } from "./easing";
import { rand01 } from "./keys";
import type { Ctx2D } from "./types";

export type MaskSpec =
  /** Стрелка часов от `start` (градусы, 0 — вверх) по часовой; both — веером в обе стороны. */
  | { shape: "radial"; start: number; both?: boolean }
  /** Планки шириной `width` опорн. px: каждая растёт от своего края; v — вертикальные (жалюзи), h — горизонтальные. */
  | { shape: "slats"; dir: "v" | "h"; width: number }
  /** Блоки `size` опорн. px появляются вразнобой (порог — от номера блока). */
  | { shape: "blocks"; size: number }
  /** Сетка rows × cols: карточки «переворачиваются» слева направо (ширина растёт от середины карточки), spread — нахлёст. */
  | { shape: "cards"; rows: number; cols: number; spread: number }
  /** Квадратные плитки `tiles` в ряд открываются от центра слоя к краям. */
  | { shape: "doors"; tiles: number }
  /** Круг из центра; grow — на сколько слой крупнее в начале (линза «вытягивает» картинку). */
  | { shape: "iris"; grow: number };

export const MASK_TRANSITIONS = {
  clockWipe: { shape: "radial", start: 0 },
  fanOpen: { shape: "radial", start: 0, both: true },
  blinds: { shape: "slats", dir: "v", width: 60 },
  slats: { shape: "slats", dir: "h", width: 36 },
  pixelDissolve: { shape: "blocks", size: 14 },
  mosaic: { shape: "blocks", size: 48 },
  cardFlip: { shape: "cards", rows: 4, cols: 8, spread: 0.7 },
  gridDoors: { shape: "doors", tiles: 12 },
  lensPop: { shape: "iris", grow: 0.15 },
} satisfies Record<string, MaskSpec>;

export type MaskKind = keyof typeof MASK_TRANSITIONS;
export const MASK_KINDS = Object.keys(MASK_TRANSITIONS) as MaskKind[];

export function isMaskKind(name: string): name is MaskKind {
  return Object.prototype.hasOwnProperty.call(MASK_TRANSITIONS, name);
}

/** Маска в состоянии слоя: вид и доля раскрытия 0..1 (1 — маски нет). */
export type LayerMask = { kind: MaskKind; p: number };

/** Встроенная кривая хода маски (in.ease её заменяет). */
export const MASK_EASE: Record<MaskKind, string> = {
  clockWipe: "inOutCubic",
  fanOpen: "inOutCubic",
  blinds: "inOutCubic",
  slats: "outCubic",
  pixelDissolve: "linear",
  mosaic: "inOutQuad",
  cardFlip: "inOutCubic",
  gridDoors: "inOutCubic",
  lensPop: "outCubic",
};

/** Из двух масок (вход и выход разом) — та, что закрыта сильнее. */
export function mergeMask(prev: LayerMask | null | undefined, next: LayerMask): LayerMask {
  return !prev || next.p < prev.p ? next : prev;
}

/** Множитель масштаба слоя у масок с «линзой» (lensPop): в начале крупнее, к концу 1. */
export function maskScale(kind: MaskKind, p: number): number {
  const spec: MaskSpec = MASK_TRANSITIONS[kind];
  return spec.shape === "iris" ? 1 + spec.grow * (1 - ease("outCubic", p)) : 1;
}

/** Предел числа прямоугольников маски (пиксельное растворение крупного слоя): блоки укрупняются. */
const MAX_RECTS = 2400;

/**
 * Обрезать `ctx` маской в прямоугольнике (x, y, w, h) системы слоя при доле раскрытия `p`.
 * p ≥ 1 — ничего не делает; p ≤ 0 — пустая маска (слоя не видно).
 */
export function clipMask(ctx: Ctx2D, m: LayerMask, x: number, y: number, w: number, h: number): void {
  if (m.p >= 1) return;
  const p = clamp01(m.p);
  const spec: MaskSpec = MASK_TRANSITIONS[m.kind];
  ctx.beginPath();
  if (p <= 0 || w <= 0 || h <= 0) {
    ctx.rect(x, y, 0, 0);
    ctx.clip();
    return;
  }
  const cx = x + w / 2;
  const cy = y + h / 2;
  switch (spec.shape) {
    case "radial": {
      const r = Math.hypot(w, h) / 2 + 2;
      const a0 = ((spec.start - 90) * Math.PI) / 180;
      ctx.moveTo(cx, cy);
      if (spec.both) ctx.arc(cx, cy, r, a0 - p * Math.PI, a0 + p * Math.PI);
      else ctx.arc(cx, cy, r, a0, a0 + p * Math.PI * 2);
      ctx.closePath();
      break;
    }
    case "slats": {
      const step = Math.max(4, spec.width);
      // Во второй половине +0.5: соседние планки смыкаются без волосяных щелей сглаживания.
      const grow = step * p + (p > 0.5 ? 0.5 : 0);
      if (spec.dir === "v") for (let sx = x; sx < x + w; sx += step) ctx.rect(sx, y, grow, h);
      else for (let sy = y; sy < y + h; sy += step) ctx.rect(x, sy, w, grow);
      break;
    }
    case "blocks": {
      let size = Math.max(2, spec.size);
      while ((w / size) * (h / size) > MAX_RECTS) size *= 1.5;
      const nx = Math.ceil(w / size);
      const ny = Math.ceil(h / size);
      for (let iy = 0; iy < ny; iy++)
        for (let ix = 0; ix < nx; ix++) if (rand01(0x51dd, iy * 7919 + ix) < p) ctx.rect(x + ix * size, y + iy * size, size + 0.5, size + 0.5);
      break;
    }
    case "cards": {
      const cw = w / spec.cols;
      const rh = h / spec.rows;
      for (let r = 0; r < spec.rows; r++)
        for (let c = 0; c < spec.cols; c++) {
          // Колонки по очереди слева направо, ряды чуть со сдвигом — волна по диагонали.
          const d = (c / Math.max(1, spec.cols - 1)) * 0.92 + (r / Math.max(1, spec.rows - 1)) * 0.08;
          const q = ease("inOutSine", clamp01(p * (1 + spec.spread) - d * spec.spread));
          if (q <= 0) continue;
          ctx.rect(x + c * cw + (cw * (1 - q)) / 2, y + r * rh, cw * q + 0.5, rh + 0.5);
        }
      break;
    }
    case "doors": {
      const t = w / spec.tiles;
      const ny = Math.max(1, Math.ceil(h / t));
      const maxD = Math.hypot(w, h) / 2 || 1;
      for (let iy = 0; iy < ny; iy++)
        for (let ix = 0; ix < spec.tiles; ix++) {
          const tx = x + ix * t;
          const ty = y + iy * t;
          const d = Math.hypot(tx + t / 2 - cx, ty + t / 2 - cy) / maxD;
          const q = clamp01(p * 2 - d);
          if (q <= 0) continue;
          ctx.rect(tx + (t * (1 - q)) / 2, ty + (t * (1 - q)) / 2, t * q + 0.5, t * q + 0.5);
        }
      break;
    }
    case "iris":
      ctx.arc(cx, cy, (Math.hypot(w, h) / 2 + 2) * p, 0, Math.PI * 2);
      break;
  }
  ctx.clip();
}
