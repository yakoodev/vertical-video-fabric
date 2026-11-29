/**
 * Блочный «пиксельный» зверёк (``style: "critter"``) — герой мем-канала в духе маскота Claude Code: широкий плоский
 * терракотовый корпус-кирпичик, два чёрных глаза-прямоугольника, четыре коротких ножки-кубика в ряд и два «обрубка»
 * рук по бокам. Рта нет — эмоции глазами (форма, веки, брови-блоки), телом (сжатие-растяжение, подскок, вздох-
 * «сдувание») и ручками. Всё из скруглённых коробок (обводка тушью toon.ts ложится ровно), без моделей и логотипов.
 *
 * Движение — функция t (как у deskbot.ts, кадры в любом порядке):
 * - ``pose: [{t, ease, lean, tilt, turn, hop, squash, deflate, armL, armR, type, shake}]`` — наклон вперёд/вбок (°),
 *   поворот (° к yaw), подскок (м при ширине 0.3), сжатие (1 — нет, объём сохраняется), ``deflate`` 0..1 — вздох
 *   (оседает, ручки повисают), руки — ``[поднять°, вперёд°, выдвинуть 0..1, покачивание 0..1]`` или имя из
 *   ``NUB_POSES``, ``type`` 0..1 — печать (ручки стучат), ``shake`` 0..1 — дрожь;
 * - ``face: [{t, expr, look, blend}]`` — выражение из ``CRITTER_EXPR`` (blend — переход, с), ``look`` [x, y] −1..1 —
 *   глаза целиком смещаются взглядом; моргание само (засеянное) + ``blinks: [t…]``;
 * - ``voice: {fps, start, values, gain, bounce}`` — огибающая громкости (0..1 на кадр): речь читается телом —
 *   корпус пружинит и подпрыгивает на ударных слогах, глаза чуть раскрываются; ``bounce`` — сила (1 по умолчанию);
 * - ``stepFps`` — поза и лицо «по двойкам» (12–15 раз в секунду), как у рисованной анимации.
 *
 * Внешний вид ``critter: {body, shade, eye, shine, cheeks, headset, headsetAccent, label}``, ``width`` — ширина
 * корпуса в метрах (0.3 по умолчанию). ``critterHelper`` — малыш той же породы для вставок (primitive ``helper_bot``
 * c ``style: "voxel"``).
 */
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { ease, rng, sampleKeys, sampleNumber, type Key } from "./timeline.ts";
import type { Character } from "./character.ts";
import type { Prop } from "./props.ts";
import { addGear, type GearSpec } from "./meme_gear.ts";
import { addCostume, type CostumeSpec } from "./meme_costume.ts";

export interface CritterLook {
  body?: string;
  /** Тёмный тон того же цвета: ножки, низ ручек, детали. */
  shade?: string;
  eye?: string;
  shine?: string;
  cheeks?: string;
  /** Гарнитура поддержки: цвет дужки и чашек; нет — без гарнитуры. */
  headset?: string;
  headsetAccent?: string;
  /** Маленькая бирка с именем в нижнем углу морды (например «Claude»). */
  label?: string;
  /** Бейдж на груди (низ морды по центру): подпись слева, номер крупно в тёмном квадрате справа —
   * «аккаунт» + «3». Одинаковые герои отличаются только номером. */
  badge?: { text?: string; number?: string | number; accent?: string };
  /** Собственное свечение корпуса (тень остаётся тёплой), 0..0.3; по умолчанию 0.12. */
  glow?: number;
  /** Рот на морде (рэп-клип): плоская фигура в стиле глаз под ними; без поля — зверёк без рта, как раньше. */
  mouth?: boolean | CritterMouth;
  /** Качество модели и разрез (ремейк «лоу-поли»): см. CritterBuild. */
  build?: CritterBuild;
}

export interface CritterSpec {
  id: string;
  style: "critter";
  critter?: CritterLook;
  width?: number;
  position?: number[];
  yaw?: number;
  pose?: Key[];
  face?: Key[];
  blinks?: number[];
  voice?: { fps?: number; start?: number; values?: number[]; gain?: number; bounce?: number };
  /** Синоним voice (сцены deskbot передают огибающую полем mouth). */
  mouth?: { fps?: number; start?: number; values?: number[]; gain?: number; bounce?: number };
  stepFps?: number;
  seed?: number;
  /** false — моргать только по ``blinks``. */
  autoBlink?: boolean;
  /** Ножки не наклоняются с корпусом (не уходят в пол на наклонах). */
  plantFeet?: boolean;
  /** Доспехи и меч (meme_gear.ts): шлем, нагрудник с именем, наплечники, меч — поза меча ключом ``swing``. */
  gear?: GearSpec;
  /** Костюм (meme_costume.ts): фартук, ободок горничной, очки, бигуди. */
  costume?: CostumeSpec;
  /** Губы по слогам: [{t, shape}] — open (а), o (о/у), wide (е/и), closed; раскрытие — огибающая voice. Нужен look.mouth. */
  mouthKeys?: Key[];
}

/** Ручки-обрубки: [поднять в сторону°, махнуть вперёд°, выдвинуть 0..1, покачивание 0..1]. */
export const NUB_POSES: Record<string, number[]> = {
  rest: [-8, 0, 0, 0],
  down: [-38, 4, 0, 0],
  up: [75, 5, 0.4, 0],
  wave: [70, 10, 0.4, 1],
  flail: [62, 18, 0.5, 1],
  shrug: [42, -6, 0.35, 0],
  point: [12, 62, 0.6, 0],
  jab: [22, 55, 0.7, 0.5],
  fist: [24, 30, 0.3, 0.6],
  cross: [-4, 72, 0.15, 0],
  hips: [-30, -14, 0.1, 0],
  back: [-18, -40, 0, 0],
  type: [-2, 58, 0.25, 0],
  facepalm: [58, 74, 0.55, 0],
  clasp: [-6, 64, 0.1, 0],
};

/** Параметры лица (только глаза и «значки»). */
export interface CritterFace {
  /** Размер глаз (множители), сдвиг вверх (доли высоты глаза), разведение. */
  eyeW: number; eyeH: number; eyeY: number; spread: number;
  /** Верхнее веко: срез сверху (доля), наклон (° — плюс: внутренний край ниже, злость); нижнее веко (доля). */
  lidTop: number; lidAngle: number; lidBot: number;
  /** Формы: 1 — глаза-полоски (—), дуги ^ ^, щёлочки > <, закрытые (вздох, дуги вниз). */
  flat: number; happy: number; squint: number; closed: number;
  /** Один глаз меньше (скепсис), −1..1. */
  asym: number;
  /** Блик в глазу (удивление, умиление). */
  shine: number;
  /** Брови-блоки: видимость, подъём, наклон (° — плюс: злые), разница по высоте. */
  brow: number; browY: number; browAngle: number; browAsym: number;
  blush: number; sweat: number; vein: number; tear: number; dots: number;
  /** Глаза-крестики «x x» (вырубился). */
  dead: number;
  /** Корпус краснеет (ярость), 0..1. */
  tint: number;
}

const BASE: CritterFace = {
  eyeW: 1, eyeH: 1, eyeY: 0, spread: 1,
  lidTop: 0, lidAngle: 0, lidBot: 0,
  flat: 0, happy: 0, squint: 0, closed: 0, asym: 0, shine: 0,
  brow: 0, browY: 0, browAngle: 0, browAsym: 0,
  blush: 0, sweat: 0, vein: 0, tear: 0, dots: 0, dead: 0, tint: 0,
};

/**
 * Выражения (поправки к BASE). Шесть опорных: ``happy`` (^ ^), ``annoyed`` (— —), ``surprised`` (широко),
 * ``angry`` (брови-блоки клином), ``sad``, ``smug``; остальное — оттенки для сценариев (те же имена, что у deskbot).
 */
export const CRITTER_EXPR: Record<string, Partial<CritterFace>> = {
  neutral: {},
  happy: { happy: 1, blush: 0.8, eyeY: 0.05 },
  annoyed: { flat: 1, eyeW: 1.15, eyeY: -0.05 },
  surprised: { eyeW: 1.25, eyeH: 1.12, eyeY: 0.04, shine: 1, brow: 1, browY: 0.6, browAngle: -8 },
  angry: { lidTop: 0.32, lidAngle: 24, brow: 1, browY: -0.2, browAngle: 26, vein: 1 },
  sad: { eyeH: 0.85, lidTop: 0.22, lidAngle: -18, brow: 1, browY: 0.2, browAngle: -22, tear: 0.6 },
  smug: { lidTop: 0.42, lidAngle: 6, lidBot: 0.18, eyeW: 1.1, brow: 1, browY: 0.15, browAsym: 0.8, browAngle: 4 },
  squint: { squint: 1, brow: 1, browY: -0.05, browAngle: 18 },
  // Оттенки (совместимы по именам со сценариями deskbot).
  grumpy: { lidTop: 0.4, lidAngle: 12, brow: 1, browY: -0.15, browAngle: 14 },
  meh: { flat: 1, eyeW: 1.05, eyeY: -0.05 },
  side: { lidTop: 0.45, lidAngle: 6, lidBot: 0.12, brow: 1, browY: 0, browAngle: 8, browAsym: 0.6 },
  roll: { eyeH: 0.75, eyeY: 0.35, lidBot: 0.1, brow: 1, browY: 0.45, browAngle: -4 },
  sigh: { closed: 1, brow: 1, browY: 0.05, browAngle: -16 },
  fake: { happy: 1, brow: 1, browY: 0.35, browAngle: -6, sweat: 0.8 },
  shocked: { eyeW: 1.3, eyeH: 1.15, eyeY: 0.04, shine: 1, brow: 1, browY: 0.6, browAngle: -10, sweat: 0.8 },
  stare: { flat: 1, eyeW: 1.3, eyeH: 1.15 },
  offended: { lidTop: 0.32, lidAngle: -16, lidBot: 0.1, brow: 1, browY: 0.3, browAngle: -22, tear: 0.5 },
  hurt: { lidTop: 0.28, lidAngle: -20, lidBot: 0.15, brow: 1, browY: 0.35, browAngle: -26, tear: 1 },
  focused: { lidTop: 0.3, lidAngle: 6, brow: 1, browY: -0.1, browAngle: 10 },
  working: { lidTop: 0.36, lidAngle: 4, brow: 1, browY: -0.1, browAngle: 8, dots: 1 },
  /** Бурчит под нос: косится, одна бровь выше. */
  mutter: { lidTop: 0.46, lidAngle: 8, lidBot: 0.1, brow: 1, browY: -0.05, browAngle: 10, browAsym: 0.5 },
  /** Зависть: прищур снизу и сверху, бровь домиком. */
  envy: { lidTop: 0.4, lidAngle: -4, lidBot: 0.3, brow: 1, browY: 0.1, browAsym: 0.9, browAngle: -4 },
  /** Брезгливое «это что?»: глаза разного размера. */
  disgust: { lidTop: 0.25, lidAngle: -8, lidBot: 0.22, asym: 0.55, brow: 1, browY: 0.25, browAngle: -10, browAsym: -0.9 },
  /** Ярость: щёлочки-клинья, корпус краснеет, венка. */
  rage: { lidTop: 0.38, lidAngle: 30, eyeW: 1.1, brow: 1, browY: -0.28, browAngle: 32, vein: 1, tint: 1 },
  /** Каменное лицо: глаза-полоски. */
  deadpan: { flat: 1 },
  /** Обречённо: полоски пониже, брови домиком, слеза. */
  doomed: { flat: 1, eyeY: -0.12, brow: 1, browY: 0.15, browAngle: -20, tear: 0.8 },
  /** Мечтательно: прикрытые снизу глаза, румянец, брови домиком. */
  dreamy: { lidTop: 0.12, lidBot: 0.32, eyeY: 0.05, blush: 1, brow: 1, browY: 0.4, browAngle: -10 },
  /** Умиление/«ну ладно»: дуги и румянец. */
  cute: { happy: 1, blush: 1, eyeY: 0.05, brow: 1, browY: 0.35, browAngle: -6 },
  /** Спит: закрытые глаза-ковшики без бровей. */
  sleep: { closed: 1, eyeY: -0.05 },
  /** Вырубился (лимит): глаза-крестики. */
  ko: { dead: 1, sweat: 0.6 },
};

function faceAt(name: string | undefined): CritterFace {
  return { ...BASE, ...(CRITTER_EXPR[name || "neutral"] || {}) };
}

function mixFace(a: CritterFace, b: CritterFace, k: number): CritterFace {
  const out = { ...a } as any;
  for (const key of Object.keys(BASE)) out[key] = (a as any)[key] + ((b as any)[key] - (a as any)[key]) * k;
  return out;
}

type Nub = number[];

function nubOf(v: any): Nub {
  if (Array.isArray(v)) return [Number(v[0]) || 0, Number(v[1]) || 0, Number(v[2]) || 0, Number(v[3]) || 0];
  return NUB_POSES[String(v || "rest")] || NUB_POSES.rest;
}

const D2R = Math.PI / 180;

/** Пропорции в долях ширины корпуса (ширина = 1). */
export const CP = {
  bodyW: 1, bodyH: 0.56, bodyD: 0.5, radius: 0.075,
  legH: 0.15, legW: 0.115, legD: 0.26, legX: [-0.375, -0.2, 0.2, 0.375],
  armW: 0.17, armH: 0.18, armD: 0.26, armY: 0.38,
  /** Скругление ножек и ручек (доли ширины корпуса). */
  legRad: 0.022, armRad: 0.03,
  eyeX: 0.21, eyeY: 0.55, eyeW: 0.058, eyeH: 0.23,
};

export function blockMat(c: string, name: string, glow = 0) {
  const m = new THREE.MeshStandardMaterial({ color: new THREE.Color(c), roughness: 0.62, metalness: 0, name });
  if (glow > 0) {
    // Чуть «светится» своим цветом: в тени остаётся тёплой терракотой, а не бурой.
    m.emissive = new THREE.Color(c);
    m.emissiveIntensity = glow;
  }
  return m;
}

/**
 * Лицо на канвасе: прозрачный фон, чёрные глаза-блоки, брови, значки. W×H — пиксели (канвас = вся передняя грань
 * корпуса), u — пикселей на единицу. Размеры фигур — от k (высота глаза): глаз-прямоугольник 0.5k × k.
 */
export function paintCritterFace(g: CanvasRenderingContext2D, W: number, H: number, u: number, f: CritterFace, lk: number[],
  blink: number, talk: number, t: number, look: CritterLook = {}, dims: typeof CP = CP) {
  const eye = look.eye || "#1b1214";
  const shineC = look.shine || "#ffffff";
  g.clearRect(0, 0, W, H);
  const cx = W / 2;
  const k = dims.eyeH * u; // высота глаза в покое, px
  const baseY = H - dims.eyeY * dims.bodyH * u;
  const ew = dims.eyeW * u * f.eyeW * (1 + 0.04 * talk); // полуширина глаза
  const eh0 = k * f.eyeH * (1 + 0.1 * talk);
  const ex = dims.eyeX * u * f.spread;
  const lx = lk[0] * u * 0.045, ly = -lk[1] * u * 0.035;
  const open = Math.max(0, 1 - blink);
  g.save();
  g.lineJoin = "miter";
  g.lineCap = "butt";
  g.fillStyle = eye;
  g.strokeStyle = eye;
  for (const s of [-1, 1]) {
    // s = −1 — левый на экране (правый глаз зверька).
    const x = cx + s * ex + lx;
    const sz = 1 - Math.max(0, f.asym * s) * 0.45;
    const eh = eh0 * sz;
    const y = baseY - f.eyeY * k + ly;
    if (f.happy > 0.5) {
      // ^ — уголок толстой линией.
      g.lineWidth = k * 0.22;
      g.beginPath();
      g.moveTo(x - k * 0.5, y + k * 0.18);
      g.lineTo(x, y - k * 0.24);
      g.lineTo(x + k * 0.5, y + k * 0.18);
      g.stroke();
      continue;
    }
    if (f.squint > 0.5) {
      // > < — клинья к переносице.
      const d = -s;
      g.lineWidth = k * 0.2;
      g.beginPath();
      g.moveTo(x - d * k * 0.3, y - k * 0.32);
      g.lineTo(x + d * k * 0.3, y);
      g.lineTo(x - d * k * 0.3, y + k * 0.32);
      g.stroke();
      continue;
    }
    if (f.dead > 0.5) {
      // x — две толстые диагонали.
      g.lineWidth = k * 0.2;
      const r = k * 0.32;
      g.beginPath();
      g.moveTo(x - r, y - r);
      g.lineTo(x + r, y + r);
      g.moveTo(x + r, y - r);
      g.lineTo(x - r, y + r);
      g.stroke();
      continue;
    }
    if (f.closed > 0.5) {
      // Закрытые (вздох): «ковшик» вниз.
      g.lineWidth = k * 0.17;
      g.beginPath();
      g.moveTo(x - k * 0.45, y);
      g.lineTo(x - k * 0.25, y + k * 0.14);
      g.lineTo(x + k * 0.25, y + k * 0.14);
      g.lineTo(x + k * 0.45, y);
      g.stroke();
      continue;
    }
    if (f.flat > 0.5) {
      // Полоска «—» (моргание — тоньше).
      const bw = k * 0.95 * Math.max(1, f.eyeW * 0.9), bh = k * 0.24 * Math.max(0.4, open);
      g.fillRect(x - bw / 2, y - bh / 2 + k * 0.05, bw, bh);
      continue;
    }
    // Прямоугольник, срезанный веками: верхний край — наклонная (lidAngle > 0 — внутренний край ниже).
    const h = Math.max(k * 0.08, eh * open);
    const top = y - h / 2, bot = y + h / 2 - h * f.lidBot;
    const slope = Math.tan(f.lidAngle * D2R) * -s;
    const y0 = top + h * f.lidTop;
    const lidAt = (xx: number) => (f.lidTop > 0.01 || Math.abs(f.lidAngle) > 0.5 ? y0 + slope * (xx - x) : top);
    const xl = x - ew, xr = x + ew;
    const yl = Math.min(bot - 2, Math.max(top, lidAt(xl))), yr = Math.min(bot - 2, Math.max(top, lidAt(xr)));
    g.beginPath();
    g.moveTo(xl, yl);
    // Если наклонная пересекает верхний край внутри глаза — излом в точке пересечения.
    if (Math.abs(slope) > 1e-6) {
      const xc = x + (top - y0) / slope;
      if (xc > xl && xc < xr) g.lineTo(xc, top);
    }
    g.lineTo(xr, yr);
    g.lineTo(xr, bot);
    g.lineTo(xl, bot);
    g.closePath();
    g.fill();
    if (f.shine > 0.05 && open > 0.5) {
      // Блик-пиксель.
      g.save();
      g.globalAlpha = Math.min(1, f.shine);
      g.fillStyle = shineC;
      const ps = k * 0.2;
      g.fillRect(x + ew * 0.05, Math.max(yl, yr) + h * 0.08, ps, ps);
      g.restore();
    }
  }
  // Брови-блоки.
  if (f.brow > 0.02) {
    g.save();
    g.globalAlpha = Math.min(1, f.brow);
    for (const s of [-1, 1]) {
      const x = cx + s * ex + lx * 0.6;
      const raise = f.browY + (s > 0 ? f.browAsym * 0.5 : -f.browAsym * 0.15);
      const by = baseY - f.eyeY * k - eh0 * 0.5 - k * 0.24 - raise * k * 0.3 + ly * 0.5;
      const a = f.browAngle * D2R * -s; // плюс — внутренний край вниз
      g.save();
      g.translate(x - s * k * 0.04, Math.max(k * 0.2, by));
      g.rotate(a);
      g.fillRect(-k * 0.42, -k * 0.09, k * 0.84, k * 0.18);
      g.restore();
    }
    g.restore();
  }
  // Румянец: розовые пиксельные плашки под глазами, снаружи.
  if (f.blush > 0.02) {
    g.save();
    g.globalAlpha = 0.8 * Math.min(1, f.blush);
    g.fillStyle = look.cheeks || "#ff9a8a";
    for (const s of [-1, 1]) g.fillRect(cx + s * (ex + k * 0.42) - k * 0.24, baseY + k * 0.38, k * 0.48, k * 0.16);
    g.restore();
  }
  // Слеза: голубые пиксели катятся под глазом.
  if (f.tear > 0.05) {
    g.save();
    g.globalAlpha = Math.min(1, f.tear);
    g.fillStyle = "#7fd0ff";
    const x = cx + ex + ew * 0.2, y0 = baseY + k * 0.5;
    const kk = (t * 1.2) % 1;
    g.fillRect(x, y0 + kk * k * 0.4, k * 0.16, k * 0.22);
    g.restore();
  }
  // Капля пота у виска: пиксельная капля (узкий верх, широкий низ) снаружи от глаза.
  if (f.sweat > 0.05) {
    g.save();
    g.globalAlpha = Math.min(1, f.sweat);
    g.fillStyle = "#8fd8ff";
    const p = k * 0.09;
    const x = cx - ex - ew - k * 0.55, y0 = baseY - k * 0.55 + Math.sin(t * 3) * k * 0.03;
    g.fillRect(x + p, y0, p, p);
    g.fillRect(x + p * 0.5, y0 + p, p * 2, p);
    g.fillRect(x, y0 + p * 2, p * 3, p * 2);
    g.fillRect(x + p * 0.5, y0 + p * 4, p * 2, p * 0.8);
    g.fillStyle = "#ffffff";
    g.fillRect(x + p * 0.5, y0 + p * 2.2, p * 0.7, p * 0.7);
    g.restore();
  }
  // Венка «злости» — красный пиксельный крестик в углу.
  if (f.vein > 0.05) {
    g.save();
    g.globalAlpha = Math.min(1, f.vein);
    g.fillStyle = "#e8302a";
    const p = k * (0.14 + 0.02 * Math.sin(t * 14));
    const x = cx + ex + ew + k * 0.42, y0 = Math.max(k * 0.35, baseY - k * 0.85);
    for (const [dx, dy] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) {
      g.fillRect(x + dx * p * 1.1 - p / 2, y0 + dy * p * 0.4 - p * 0.2, p, p * 0.4);
      g.fillRect(x + dx * p * 0.4 - p * 0.2, y0 + dy * p * 1.1 - p / 2, p * 0.4, p);
    }
    g.restore();
  }
  // «…» — работает: три пикселя бегут под глазами.
  if (f.dots > 0.05) {
    g.save();
    g.globalAlpha = Math.min(1, f.dots);
    const p = k * 0.13;
    for (let i = 0; i < 3; i++) {
      const kk = Math.max(0, Math.sin(t * 8 - i * 0.9));
      g.fillRect(cx - p * 2.5 + i * p * 2, baseY + k * 0.62 - kk * p * 0.7, p, p);
    }
    g.restore();
  }
  g.restore();
}

export interface Parts {
  root: THREE.Group;
  lean: THREE.Group;
  turn: THREE.Group;
  squash: THREE.Group;
  body: THREE.Mesh;
  face: THREE.Mesh;
  faceCanvas: HTMLCanvasElement;
  faceTex: THREE.CanvasTexture;
  faceU: number;
  arms: { pivot: THREE.Group; nub: THREE.Mesh; side: number }[];
  tinted: THREE.Mesh[];
  legs: THREE.Mesh[];
  /** Сетка треугольников поверх частей (``wire``), половинки разреза (``hollow``), число треугольников героя. */
  wires: THREE.LineSegments[];
  halves: { g: THREE.Group; shell: THREE.Group; side: number }[];
  tris: number;
}

/**
 * Качество модели (ремейк объяснялки «лоу-поли»): ``poly`` — smooth (круглее, глянцевый пластик, много сегментов),
 * low (корпус — фаска одним сегментом, ножки и ручки — простые коробки: ~180 треугольников); ``texRes`` — лицо и
 * корпус «текстурой N пикселей, нарисованной кодом» (канвас N px, без фильтрации — крупные тексели); ``wire`` —
 * сетка треугольников поверх частей (видимость — ключ позы ``wire`` 0..1); ``hollow`` — корпус из двух половинок-
 * скорлупок (ключ позы ``split`` 0..1 раскрывает их книжкой: внутри пусто, сетка изнутри).
 */
export interface CritterBuild {
  poly?: "smooth" | "low";
  texRes?: number;
  wire?: boolean;
  hollow?: boolean;
  /** Цвет изнанки и сетки разреза. */
  inside?: string;
  insideWire?: string;
}

function triCount(g: THREE.BufferGeometry): number {
  return (g.index ? g.index.count : g.attributes.position.count) / 3;
}

/** «Текстура 64 пикселя, нарисованная кодом»: светлый шум по текселям, тёмная кайма по краю грани, пара «веснушек». */
function pixelSkin(n: number, seed = 3): THREE.CanvasTexture {
  const cv = document.createElement("canvas");
  cv.width = n;
  cv.height = n;
  const g = cv.getContext("2d")!;
  const r = rng(seed);
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    const edge = Math.min(x, y, n - 1 - x, n - 1 - y);
    let v = 238 + Math.floor(r() * 18) - (edge === 0 ? 40 : edge === 1 ? 18 : 0);
    if (((x + y) & 1) === 0 && edge > 1 && r() < 0.18) v -= 14; // шахматный дизеринг «тона»
    if (r() < 0.012 && edge > 2) v -= 46;
    g.fillStyle = `rgb(${v},${v},${v})`;
    g.fillRect(x, y, 1, 1);
  }
  const t = new THREE.CanvasTexture(cv);
  t.colorSpace = THREE.SRGBColorSpace;
  t.magFilter = THREE.NearestFilter;
  t.minFilter = THREE.NearestFilter;
  t.generateMipmaps = false;
  return t;
}

/** Глянцевый пластик «мыльницы» (poly smooth). */
function glossMat(c: string, name: string, glow = 0) {
  const m = new THREE.MeshPhysicalMaterial({ color: new THREE.Color(c), roughness: 0.22, metalness: 0, clearcoat: 1, clearcoatRoughness: 0.05, name });
  if (glow > 0) {
    m.emissive = new THREE.Color(c);
    m.emissiveIntensity = glow * 0.8;
  }
  return m;
}

/** Корпус зверька (общий для героя и малышей): масштаб S = ширина корпуса, м; dims — поправки пропорций. */
export function buildCritter(S: number, body: string, shade: string, dims: Partial<typeof CP> = {}, glow = 0.12, build: CritterBuild = {}): Parts {
  const P = { ...CP, ...dims };
  if (build.poly === "smooth") Object.assign(P, { radius: 0.15, legRad: 0.045, armRad: 0.07 });
  const low = build.poly === "low";
  const mk = build.poly === "smooth" ? glossMat : blockMat;
  const bodyMat = mk(body, "critter:body", glow);
  const shadeMat = mk(shade, "critter:shade", glow * 0.66);
  if (build.texRes && build.texRes > 0) {
    const skin = pixelSkin(Math.round(build.texRes));
    bodyMat.map = skin;
    shadeMat.map = skin;
  }
  const seg = (big: boolean, a: number, b: number) => (build.poly === "smooth" ? (big ? 10 : 6) : big ? a : b);
  const rbox = (w: number, h: number, d: number, segs: number, rad: number, plain: boolean) =>
    plain ? new THREE.BoxGeometry(w, h, d) : new RoundedBoxGeometry(w, h, d, segs, rad);
  const root = new THREE.Group();
  const lean = new THREE.Group();
  lean.position.y = P.legH * S;
  root.add(lean);
  // Ножки — кубики в ряд (как у пиксельного маскота), под корпусом; наклоняются вместе с ним.
  const legGeo = rbox(P.legW * S, (P.legH + 0.04) * S, P.legD * S, seg(P.legRad > 0.03, 5, 3), P.legRad * S, low);
  const legs: THREE.Mesh[] = [];
  for (const x of P.legX) {
    const l = new THREE.Mesh(legGeo, shadeMat);
    l.position.set(x * S, (-(P.legH + 0.04) / 2 + 0.03) * S, 0);
    lean.add(l);
    legs.push(l);
  }
  const turn = new THREE.Group();
  lean.add(turn);
  const squash = new THREE.Group();
  turn.add(squash);
  // Корпус: low — фаска одним сегментом (грани скошенных рёбер видны плоским затенением).
  const bodyGeo = low ? new RoundedBoxGeometry(P.bodyW * S, P.bodyH * S, P.bodyD * S, 1, 0.06 * S)
    : new RoundedBoxGeometry(P.bodyW * S, P.bodyH * S, P.bodyD * S, seg(P.radius > 0.1, 8, 5), P.radius * S);
  const bodyMesh = new THREE.Mesh(bodyGeo, bodyMat);
  bodyMesh.position.y = (P.bodyH / 2) * S;
  squash.add(bodyMesh);
  // Ручки-обрубки: пивот у боковой грани, блок торчит наружу.
  const armGeo = rbox(P.armW * S, P.armH * S, P.armD * S, seg(P.armRad > 0.04, 5, 3), P.armRad * S, low);
  const arms: Parts["arms"] = [];
  for (const side of [1, -1]) {
    const pivot = new THREE.Group();
    pivot.position.set(side * (P.bodyW / 2 - 0.02) * S, P.armY * P.bodyH * S, 0.05 * S);
    pivot.rotation.order = "YZX";
    squash.add(pivot);
    const nub = new THREE.Mesh(armGeo, bodyMat);
    nub.position.x = side * (P.armW / 2) * S;
    pivot.add(nub);
    arms.push({ pivot, nub, side });
  }
  // Лицо — канвас на передней грани (глаза и значки; фон прозрачный, свет не влияет: чёрное остаётся чёрным).
  const FW = build.texRes && build.texRes > 0 ? Math.round(build.texRes) : 512;
  const fw = P.bodyW - 2 * P.radius * 0.5, fh = P.bodyH;
  const FH = Math.round(FW * fh / fw);
  const cv = document.createElement("canvas");
  cv.width = FW;
  cv.height = FH;
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  if (FW < 512) {
    tex.magFilter = THREE.NearestFilter;
    tex.minFilter = THREE.NearestFilter;
    tex.generateMipmaps = false;
  } else tex.anisotropy = 8;
  const faceMat = new THREE.MeshBasicMaterial({ map: tex, transparent: true, toneMapped: false, depthWrite: false,
    polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
  const face = new THREE.Mesh(new THREE.PlaneGeometry(fw * S, fh * S), faceMat);
  face.position.set(0, (fh / 2) * S, (P.bodyD / 2 + 0.002) * S);
  face.userData.toon = false;
  face.userData.outline = false;
  face.renderOrder = 2;
  squash.add(face);
  // Разрез (hollow): две скорлупки корпуса без грани разреза, изнанка тёмная с сеткой; ручки, ножки и половинки лица
  // переезжают в свою половинку (при cut = 0 всё стоит, где стояло). Пивот половинки — задний центр корпуса.
  const halves: Parts["halves"] = [];
  const wires: THREE.LineSegments[] = [];
  if (build.hollow) {
    const W = P.bodyW * S, H = P.bodyH * S, D = P.bodyD * S;
    const hide = new THREE.MeshBasicMaterial({ visible: false, name: "critter:cut" });
    const inMat = new THREE.MeshStandardMaterial({ color: new THREE.Color(build.inside || "#3b2d66"), roughness: 0.95, side: THREE.BackSide, name: "critter:inside" });
    const wireMat = new THREE.LineBasicMaterial({ color: new THREE.Color(build.insideWire || "#b9a6ff"), name: "critter:insidewire" });
    for (const side of [1, -1]) {
      const g = new THREE.Group();
      g.position.set(0, 0, -D / 2);
      squash.add(g);
      const shell = new THREE.Group();
      g.add(shell);
      const geo = new THREE.BoxGeometry(W / 2, H, D);
      const cutIdx = side > 0 ? 1 : 0; // грань разреза: у правой (+x) половинки — её −x, у левой — +x
      const outer = new THREE.Mesh(geo, [0, 1, 2, 3, 4, 5].map((i) => (i === cutIdx ? hide : bodyMat)));
      outer.position.set(side * W / 4, H / 2, D / 2);
      outer.castShadow = true;
      outer.receiveShadow = true;
      shell.add(outer);
      const inner = new THREE.Mesh(geo, [0, 1, 2, 3, 4, 5].map((i) => (i === cutIdx ? hide : inMat)));
      inner.position.copy(outer.position);
      inner.receiveShadow = true;
      shell.add(inner);
      // Сетка изнутри: чуть меньше скорлупки — снаружи её прячет корпус.
      const wg = new THREE.WireframeGeometry(new THREE.BoxGeometry(W / 2 * 0.97, H * 0.97, D * 0.97, 2, 2, 2));
      const wl = new THREE.LineSegments(wg, wireMat);
      wl.position.copy(outer.position);
      wl.userData.outline = false;
      shell.add(wl);
      // Половинка лица: та же канва, своя половина по u.
      const fg = new THREE.PlaneGeometry((fw / 2) * S, fh * S);
      const uv = fg.attributes.uv as THREE.BufferAttribute;
      for (let i = 0; i < uv.count; i++) uv.setX(i, side > 0 ? 0.5 + uv.getX(i) / 2 : uv.getX(i) / 2);
      const hf = new THREE.Mesh(fg, faceMat);
      hf.position.set(side * (fw / 4) * S, (fh / 2) * S, (P.bodyD / 2 + 0.002) * S + D / 2);
      hf.userData.toon = false;
      hf.userData.outline = false;
      hf.renderOrder = 2;
      shell.add(hf);
      shell.visible = false;
      halves.push({ g, shell, side });
    }
    for (const a of arms) reparent(a.pivot, halves.find((h) => h.side === a.side)!.g);
    for (const l of legs) reparent(l, halves.find((h) => h.side === Math.sign(l.position.x))!.g);
    for (const l of legs) l.userData.y0 = l.position.y;
  }
  root.traverse((o: any) => {
    if (o.isMesh) {
      const isFace = o.material === faceMat;
      o.castShadow = !isFace && o.material?.visible !== false;
      o.receiveShadow = !isFace;
    }
  });
  if (build.wire) {
    // Густая сетка гладкого — тёмная (видно ткань треугольников, а не белое свечение), редкая лоу-поли — белая.
    const wm = new THREE.LineBasicMaterial({ color: new THREE.Color(build.poly === "smooth" ? "#5a2414" : "#ffffff"), transparent: true, opacity: 1, depthTest: true, name: "critter:wire" });
    for (const m of [bodyMesh, ...legs, ...arms.map((a) => a.nub)]) {
      const wl = new THREE.LineSegments(new THREE.WireframeGeometry(m.geometry), wm);
      wl.scale.setScalar(1.004);
      wl.userData.outline = false;
      wl.visible = false;
      m.add(wl);
      wires.push(wl);
    }
  }
  const tris = triCount(bodyGeo) + legs.length * triCount(legGeo) + arms.length * triCount(armGeo);
  return { root, lean, turn, squash, body: bodyMesh, face, faceCanvas: cv, faceTex: tex, faceU: FW / fw,
    arms, tinted: [bodyMesh, ...arms.map((a) => a.nub)], legs, wires, halves, tris };
}

/** Перенести узел в другого родителя, сохранив мировое положение (при текущих — единичных — позах). */
function reparent(o: THREE.Object3D, to: THREE.Object3D) {
  o.parent?.updateMatrixWorld(true);
  to.updateMatrixWorld(true);
  const m = new THREE.Matrix4().copy(to.matrixWorld).invert().multiply(o.matrixWorld);
  to.add(o);
  m.decompose(o.position, o.quaternion, o.scale);
}

/** Поставить ручку по позе [поднять°, вперёд°, выдвинуть, покачивание]. */
export function setNub(a: Parts["arms"][number], n: Nub, S: number, t: number, extraRaise = 0) {
  const wig = n[3] > 0 ? Math.sin(t * 2 * Math.PI * 3.2 + (a.side > 0 ? 0 : 1.7)) * 14 * n[3] : 0;
  // Подъём — вокруг оси z (наружу-вверх), мах вперёд — вокруг вертикали (обрубок смотрит вбок).
  a.pivot.rotation.set(0, -a.side * (n[1]) * D2R, a.side * (n[0] + wig + extraRaise) * D2R);
  a.nub.position.x = a.side * (CP.armW / 2 + 0.06 * n[2]) * S;
}

/** Форма рта в покое по выражению (когда не поёт). */
const REST_MOUTH: Record<string, string> = {
  smug: "smirk", happy: "grin", cute: "grin", dreamy: "smirk", angry: "teeth", rage: "teeth", grumpy: "flat", annoyed: "flat", deadpan: "flat",
  meh: "flat", surprised: "o", shocked: "o", sad: "frown", hurt: "frown", focused: "flat", working: "flat",
};

/**
 * Рот зверька: под глазами, по центру морды, цветом глаз. ``shape`` — open | o | wide | closed (поёт) или smirk | grin |
 * teeth | flat | frown | o (покой), ``open`` 0..1 — раскрытие (громкость слога).
 */
/** Виземы рта — параметры фигуры: ширина w, раскрытие h (0..1), округлость r, зубы th. Между ключами — плавно. */
export interface Viseme { w: number; h: number; r: number; th: number }

/** Линия рта в покое по выражению: изгиб (+ — уголки вверх), наклон-ухмылка, зубы (оскал). */
const REST_LINE: Record<string, { curve: number; smirk: number; teeth: number }> = {
  smug: { curve: 0.2, smirk: 1, teeth: 0 }, happy: { curve: 1, smirk: 0, teeth: 0 }, cute: { curve: 1, smirk: 0, teeth: 0 },
  angry: { curve: -0.2, smirk: 0, teeth: 1 }, rage: { curve: -0.3, smirk: 0, teeth: 1 }, sad: { curve: -1, smirk: 0, teeth: 0 },
  hurt: { curve: -0.8, smirk: 0, teeth: 0 }, surprised: { curve: 0, smirk: 0, teeth: 0 }, deadpan: { curve: 0, smirk: 0, teeth: 0 },
  focused: { curve: -0.1, smirk: 0.3, teeth: 0 },
};

/**
 * Рот по виземе: при малом раскрытии — линия покоя по выражению (ухмылка, улыбка, оскал), иначе — залитая пасть:
 * скруглённый прямоугольник → овал по округлости r, сверху полоса зубов (th), язык при сильном раскрытии.
 */
export function paintVisemeMouth(g: CanvasRenderingContext2D, W: number, H: number, u: number, v: Viseme, expr: string, lk: number[],
  opt: CritterMouth = {}) {
  const ink = opt.color || "#1b1214";
  const cx = W / 2 + lk[0] * u * 0.03;
  const cy = H - (opt.y ?? 0.12) * u - lk[1] * u * 0.02;
  const base = (opt.width ?? 0.24) * u;
  const mw = base * Math.max(0.3, v.w);
  const mh = u * 0.13 * Math.max(0, v.h);
  g.save();
  g.fillStyle = ink;
  g.strokeStyle = ink;
  g.lineCap = "round";
  g.lineJoin = "round";
  const rest = REST_LINE[expr] || { curve: 0, smirk: 0, teeth: 0 };
  const lineK = Math.max(0, 1 - mh / (u * 0.018)); // 1 — чистая линия, 0 — пасть
  if (lineK > 0.001) {
    g.globalAlpha = lineK;
    const half = base * 0.36;
    if (rest.teeth > 0.5) {
      const w = base * 0.62, h = u * 0.036;
      g.beginPath();
      g.roundRect(cx - w / 2 - u * 0.007, cy - h / 2 - u * 0.007, w + u * 0.014, h + u * 0.014, u * 0.012);
      g.fill();
      g.fillStyle = "#ffffff";
      g.fillRect(cx - w / 2, cy - h / 2, w, h);
      g.lineWidth = u * 0.005;
      g.beginPath();
      g.moveTo(cx - w / 2, cy);
      g.lineTo(cx + w / 2, cy);
      for (let i = 1; i < 5; i++) {
        g.moveTo(cx - w / 2 + (w * i) / 5, cy - h / 2);
        g.lineTo(cx - w / 2 + (w * i) / 5, cy + h / 2);
      }
      g.stroke();
    } else {
      g.lineWidth = u * 0.022;
      const yl = cy - rest.curve * 0 - rest.smirk * u * 0.004, yr = cy - rest.smirk * u * 0.03;
      g.beginPath();
      g.moveTo(cx - half, yl - rest.curve * u * 0.018);
      g.quadraticCurveTo(cx, cy + rest.curve * u * 0.03, cx + half, yr - rest.curve * u * 0.018);
      g.stroke();
    }
    g.globalAlpha = 1;
  }
  if (mh > u * 0.004) {
    g.globalAlpha = 1 - lineK * 0.85;
    const r = Math.min(mw, mh) / 2;
    const rad = r * (0.45 + 0.55 * v.r);
    g.beginPath();
    if (v.r > 0.75) g.ellipse(cx, cy, mw / 2, mh / 2, 0, 0, Math.PI * 2);
    else g.roundRect(cx - mw / 2, cy - mh / 2, mw, mh, rad);
    g.fill();
    g.save();
    g.clip();
    if (v.th > 0.05) {
      g.fillStyle = "#ffffff";
      g.fillRect(cx - mw * 0.42, cy - mh / 2, mw * 0.84, mh * 0.24 * Math.min(1, v.th));
    }
    if (mh > u * 0.045) {
      g.fillStyle = opt.tongue || "#ff6f86";
      g.beginPath();
      g.ellipse(cx, cy + mh * 0.4, mw * 0.3, mh * 0.3, 0, 0, Math.PI * 2);
      g.fill();
    }
    g.restore();
    g.globalAlpha = 1;
  }
  g.restore();
}

export interface CritterMouth {
  /** cartoon — рисованный рот (формы по слогам); eq — экранный «эквалайзер»: светящиеся столбики пульсируют с голосом. */
  style?: "cartoon" | "eq";
  color?: string;
  tongue?: string;
  /** Цвет столбиков эквалайзера и подложки. */
  glow?: string;
  panel?: string;
  bars?: number;
  y?: number;
  width?: number;
}

/**
 * Рот-эквалайзер: тёмная скруглённая плашка поперёк низа морды (как стекло очков) и светящиеся столбики, высота —
 * громкость голоса × свой «шум» у каждого столбика (детерминированно от t); в тишине — тонкая ровная линия.
 */
function paintEqMouth(g: CanvasRenderingContext2D, cx: number, cy: number, mw: number, u: number, o: number, t: number, opt: CritterMouth) {
  const n = opt.bars ?? 11;
  const w = mw, hMax = u * 0.085;
  const glow = opt.glow || "#3cf2ff";
  g.save();
  g.fillStyle = opt.panel || "#14121c";
  g.beginPath();
  g.roundRect(cx - w / 2 - u * 0.012, cy - hMax / 2 - u * 0.01, w + u * 0.024, hMax + u * 0.02, u * 0.02);
  g.fill();
  const bw = (w / n) * 0.62;
  const fr = Math.floor(t * 15);
  for (let i = 0; i < n; i++) {
    const x = cx - w / 2 + (i + 0.5) * (w / n);
    // Шум столбика: сумма синусов от номера и кадра (по двойкам, как поза), к краям ниже — «колокол» спектра.
    const bell = 0.55 + 0.45 * Math.cos(((i - (n - 1) / 2) / ((n - 1) / 2)) * Math.PI * 0.5);
    const nz = 0.55 + 0.45 * Math.abs(Math.sin(i * 1.7 + fr * 0.9) * Math.cos(i * 0.6 - fr * 1.3));
    const h = Math.max(u * 0.008, hMax * Math.min(1, o * 1.3) * bell * nz);
    g.shadowColor = glow;
    g.shadowBlur = u * 0.02;
    g.fillStyle = glow;
    g.beginPath();
    g.roundRect(x - bw / 2, cy - h / 2, bw, h, Math.min(bw / 2, u * 0.006));
    g.fill();
  }
  g.restore();
}

export function paintCritterMouth(g: CanvasRenderingContext2D, W: number, H: number, u: number, shape: string, open: number, lk: number[],
  opt: CritterMouth = {}, t = 0) {
  const ink = opt.color || "#1b1214";
  const cx = W / 2 + lk[0] * u * 0.03;
  const cy = H - (opt.y ?? 0.115) * u - lk[1] * u * 0.02;
  const mw = (opt.width ?? 0.15) * u;
  const o = Math.max(0, Math.min(1, open));
  if (opt.style === "eq") {
    paintEqMouth(g, cx, cy, mw, u, o, t, opt);
    return;
  }
  g.save();
  g.fillStyle = ink;
  g.strokeStyle = ink;
  g.lineCap = "round";
  g.lineJoin = "round";
  const teeth = (x0: number, x1: number, y: number, h: number) => {
    g.fillStyle = "#ffffff";
    g.fillRect(x0, y, x1 - x0, h);
    g.strokeStyle = ink;
    g.lineWidth = u * 0.006;
    for (let i = 1; i < 4; i++) {
      const x = x0 + ((x1 - x0) * i) / 4;
      g.beginPath();
      g.moveTo(x, y);
      g.lineTo(x, y + h);
      g.stroke();
    }
    g.fillStyle = ink;
  };
  const tongue = (x: number, y: number, rw: number, rh: number) => {
    g.fillStyle = opt.tongue || "#ff6f86";
    g.beginPath();
    g.ellipse(x, y, rw, rh, 0, 0, Math.PI * 2);
    g.fill();
    g.fillStyle = ink;
  };
  if (shape === "open" || shape === "wide" || (shape === "closed" && o > 0.15)) {
    // Поёт: скруглённая пасть, высота — от раскрытия; «wide» — шире и ниже.
    const wide = shape === "wide";
    const w = mw * (wide ? 1.05 : 0.8) * (0.85 + 0.15 * o);
    const h = u * (0.02 + (wide ? 0.06 : 0.1) * o);
    const r = Math.min(h / 2, w / 2) * 0.9;
    g.beginPath();
    g.roundRect(cx - w / 2, cy - h / 2, w, h, r);
    g.fill();
    if (h > u * 0.035) {
      g.save();
      g.beginPath();
      g.roundRect(cx - w / 2, cy - h / 2, w, h, r);
      g.clip();
      teeth(cx - w * 0.38, cx + w * 0.38, cy - h / 2, h * 0.22);
      tongue(cx, cy + h * 0.38, w * 0.26, h * 0.3);
      g.restore();
    }
  } else if (shape === "o") {
    const rw = mw * (0.24 + 0.12 * o), rh = u * (0.03 + 0.055 * o);
    g.beginPath();
    g.ellipse(cx, cy, rw, rh, 0, 0, Math.PI * 2);
    g.fill();
    if (rh > u * 0.04) tongue(cx, cy + rh * 0.45, rw * 0.5, rh * 0.32);
  } else if (shape === "grin") {
    // Ухмылка до ушей: «D» плоским верхом, зубы.
    const w = mw * 1.05, h = u * 0.05;
    g.beginPath();
    g.moveTo(cx - w / 2, cy - h * 0.35);
    g.lineTo(cx + w / 2, cy - h * 0.35);
    g.quadraticCurveTo(cx + w * 0.45, cy + h * 0.75, cx, cy + h * 0.7);
    g.quadraticCurveTo(cx - w * 0.45, cy + h * 0.75, cx - w / 2, cy - h * 0.35);
    g.fill();
    g.save();
    g.clip();
    teeth(cx - w * 0.42, cx + w * 0.42, cy - h * 0.35, h * 0.32);
    g.restore();
  } else if (shape === "teeth") {
    // Оскал сквозь зубы.
    const w = mw * 0.95, h = u * 0.04;
    g.beginPath();
    g.roundRect(cx - w / 2 - u * 0.008, cy - h / 2 - u * 0.008, w + u * 0.016, h + u * 0.016, u * 0.012);
    g.fill();
    teeth(cx - w / 2, cx + w / 2, cy - h / 2, h);
    g.lineWidth = u * 0.006;
    g.beginPath();
    g.moveTo(cx - w / 2, cy);
    g.lineTo(cx + w / 2, cy);
    g.stroke();
  } else if (shape === "smirk") {
    // Наглая ухмылка: кривая, правый уголок вверх.
    g.lineWidth = u * 0.022;
    g.beginPath();
    g.moveTo(cx - mw * 0.42, cy + u * 0.004);
    g.quadraticCurveTo(cx + mw * 0.05, cy + u * 0.03, cx + mw * 0.45, cy - u * 0.03);
    g.stroke();
  } else if (shape === "frown") {
    g.lineWidth = u * 0.02;
    g.beginPath();
    g.moveTo(cx - mw * 0.35, cy + u * 0.02);
    g.quadraticCurveTo(cx, cy - u * 0.025, cx + mw * 0.35, cy + u * 0.02);
    g.stroke();
  } else {
    // flat / closed: ровная черта.
    g.lineWidth = u * 0.02;
    g.beginPath();
    g.moveTo(cx - mw * 0.32, cy);
    g.lineTo(cx + mw * 0.32, cy);
    g.stroke();
  }
  g.restore();
}

export function createCritter(spec: CritterSpec): Character {
  const look = spec.critter || {};
  const S = spec.width ?? 0.3;
  const bodyC = look.body || "#d97757";
  const shadeC = look.shade || "#c15f3c";
  const parts = buildCritter(S, bodyC, shadeC, {}, look.glow ?? 0.12, look.build || {});
  const { root, lean, turn, squash, arms } = parts;
  root.name = `critter:${spec.id}`;
  const p = spec.position || [0, 0, 0];
  root.position.set(p[0], p[1], p[2]);
  const baseYaw = spec.yaw ?? 0;
  const hopG = new THREE.Group();
  root.remove(lean);
  root.add(hopG);
  hopG.add(lean);

  const accent = new THREE.MeshStandardMaterial({ color: new THREE.Color(look.headsetAccent || "#f0b45a"), roughness: 0.55,
    emissive: new THREE.Color(look.headsetAccent || "#f0b45a"), emissiveIntensity: 0.25, name: "critter:accent" });
  if (look.headset) {
    // Гарнитура поддержки: плоская П-дужка по крышке корпуса, чашки-кубики по бокам у верха, микрофон к углу.
    const hs = blockMat(look.headset, "critter:headset");
    const H = CP.bodyH, W = CP.bodyW;
    const z = -0.1;
    // Дужка: тонкая полоса поперёк крышки ближе к затылку + стойки по бокам до чашек.
    const bandTop = new THREE.Mesh(new RoundedBoxGeometry((W + 0.09) * S, 0.035 * S, 0.05 * S, 2, 0.014 * S), hs);
    bandTop.position.set(0, (H + 0.018) * S, z * S);
    squash.add(bandTop);
    for (const sx of [-1, 1]) {
      const post = new THREE.Mesh(new RoundedBoxGeometry(0.035 * S, 0.2 * S, 0.05 * S, 2, 0.014 * S), hs);
      post.position.set(sx * (W / 2 + 0.025) * S, (H - 0.07) * S, z * S);
      squash.add(post);
      const cup = new THREE.Mesh(new RoundedBoxGeometry(0.07 * S, 0.19 * S, 0.2 * S, 3, 0.03 * S), hs);
      cup.position.set(sx * (W / 2 + 0.04) * S, (H * 0.7) * S, z * S);
      squash.add(cup);
      const pad = new THREE.Mesh(new RoundedBoxGeometry(0.03 * S, 0.11 * S, 0.12 * S, 2, 0.012 * S), accent);
      pad.position.set(sx * (W / 2 + 0.085) * S, (H * 0.7) * S, z * S);
      squash.add(pad);
    }
    // Микрофон: штанга от правой чашки (справа на экране — левая у зверька? берём сторону +x) к нижнему углу морды.
    const sx = 1;
    const curve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(sx * (W / 2 + 0.07) * S, (H * 0.64) * S, (z + 0.1) * S),
      new THREE.Vector3(sx * (W / 2 + 0.07) * S, (H * 0.42) * S, (CP.bodyD / 2 - 0.02) * S),
      new THREE.Vector3(sx * (W / 2 - 0.04) * S, (H * 0.3) * S, (CP.bodyD / 2 + 0.06) * S),
      new THREE.Vector3(sx * (W / 2 - 0.13) * S, (H * 0.28) * S, (CP.bodyD / 2 + 0.065) * S),
    ]);
    const boom = new THREE.Mesh(new THREE.TubeGeometry(curve, 24, 0.012 * S, 8, false), hs);
    squash.add(boom);
    const mic = new THREE.Mesh(new RoundedBoxGeometry(0.075 * S, 0.05 * S, 0.05 * S, 2, 0.018 * S), hs);
    mic.position.set(sx * (W / 2 - 0.15) * S, (H * 0.28) * S, (CP.bodyD / 2 + 0.065) * S);
    squash.add(mic);
    squash.traverse((o: any) => {
      if (o.isMesh && o !== parts.face && !o.castShadow && o.userData.toon !== false) {
        o.castShadow = true;
        o.receiveShadow = true;
      }
    });
  }

  if (look.label) {
    // Бирка с именем: маленькая кремовая плашка в нижнем углу морды (напротив микрофона), надпись — канвасом.
    const bw = 0.22, bh = 0.075;
    const back = new THREE.Mesh(new RoundedBoxGeometry(bw * S, bh * S, 0.02 * S, 2, 0.014 * S), blockMat("#f6ead8", "critter:tag", 0.1));
    back.position.set(-0.27 * S, 0.13 * S, (CP.bodyD / 2 + 0.008) * S);
    back.rotation.z = 0.06;
    back.castShadow = true;
    squash.add(back);
    const c2 = document.createElement("canvas");
    c2.width = 512;
    c2.height = Math.round(512 * bh / bw);
    const g2 = c2.getContext("2d")!;
    g2.fillStyle = "#f6ead8";
    g2.fillRect(0, 0, c2.width, c2.height);
    g2.fillStyle = "#3a2420";
    g2.font = `800 ${Math.round(c2.height * 0.66)}px Montserrat, Arial, sans-serif`;
    g2.textAlign = "center";
    g2.textBaseline = "middle";
    g2.fillText(look.label, c2.width / 2, c2.height * 0.55);
    const t2 = new THREE.CanvasTexture(c2);
    t2.colorSpace = THREE.SRGBColorSpace;
    t2.anisotropy = 8;
    const lab = new THREE.Mesh(new THREE.PlaneGeometry((bw - 0.025) * S, (bh - 0.02) * S), new THREE.MeshBasicMaterial({ map: t2, toneMapped: false }));
    lab.position.z = 0.0105 * S;
    lab.userData.toon = false;
    lab.userData.outline = false;
    back.add(lab);
    const left = parts.halves.find((h) => h.side < 0);
    if (left) reparent(back, left.g);
  }

  if (look.badge) addBadge(squash, S, look.badge);
  const gear = spec.gear ? addGear(squash, arms, S, CP, spec.gear) : null;
  const costume = spec.costume ? addCostume(squash, S, CP, spec.costume) : null;

  const poseKeys = spec.pose || [];
  const faceKeys = (spec.face || []).slice().sort((a, b) => a.t - b.t);
  const stepFps = spec.stepFps ?? 0;
  // Допуск 1e-4 шага (не 1e-6): время кадра i/30 приходит с погрешностью float32 (~3e-5 шага), и на склейке, попавшей
  // на границу шага (кадр 556 = 18.5333…), поза бралась с прошлого шага — новая приходила только на 2-м кадре плана.
  const q = (t: number) => (stepFps > 0 ? Math.floor(t * stepFps + 1e-4) / stepFps : t);
  const blinks: number[] = [];
  {
    const r = rng(spec.seed ?? 7);
    if (spec.autoBlink !== false) for (let t = 0.9 + r() * 1.5; t < 600; t += 2.4 + r() * 2.2) blinks.push(t);
    for (const b of spec.blinks || []) blinks.push(b);
    blinks.sort((a, b) => a - b);
  }
  const num = (t: number, f: string, d: number) => sampleNumber(poseKeys, t, f) ?? d;
  const nub = (t: number, f: string): Nub => sampleKeys<Nub>(poseKeys.map((k) => (k[f] !== undefined ? { ...k, [f]: nubOf(k[f]) } : k)), t, f,
    (a, b, k) => a.map((v, i) => v + (b[i] - v) * k)) ?? NUB_POSES.rest;

  function faceParams(t: number): CritterFace {
    if (!faceKeys.length) return faceAt("neutral");
    let i = -1;
    for (let n = 0; n < faceKeys.length; n++) if (faceKeys[n].t <= t + 1e-9) i = n;
    if (i < 0) return faceAt(faceKeys[0].expr);
    const cur = faceAt(faceKeys[i].expr);
    if (i === 0) return cur;
    const blend = Number(faceKeys[i].blend ?? 0.12);
    const k = blend <= 0 ? 1 : ease("outCubic", (t - faceKeys[i].t) / blend);
    if (k >= 1) return cur;
    return mixFace(faceParams(faceKeys[i].t - 1e-6), cur, k);
  }
  const lookAt = (t: number): number[] => sampleKeys<number[]>(faceKeys.filter((k) => k.look).map((k) => ({ ...k, ease: k.ease || "outCubic" })), t, "look",
    (a, b, k) => [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k]) ?? [0, 0];

  const vspec = spec.voice || spec.mouth;
  function voiceAt(t: number): number {
    const m = vspec;
    if (!m?.values?.length) return 0;
    const fps = m.fps ?? 30;
    const x = (t - (m.start ?? 0)) * fps;
    const i = Math.floor(x);
    if (i < 0 || i >= m.values.length - 1) return 0;
    const v = m.values[i] + (m.values[i + 1] - m.values[i]) * (x - i);
    return Math.max(0, Math.min(1, v * (m.gain ?? 1)));
  }
  const bounceK = vspec?.bounce ?? 1;
  /** Ударность: насколько громкость выросла за последние 0.1 с (атака слога). */
  const punchAt = (t: number) => Math.max(0, Math.min(1, (voiceAt(t) - Math.min(voiceAt(t - 0.08), voiceAt(t - 0.16))) * 1.6));

  function blinkAt(t: number): number {
    for (const b of blinks) {
      if (b > t + 0.2) break;
      const d = t - b;
      if (d >= 0 && d < 0.14) return Math.sin((d / 0.14) * Math.PI);
    }
    return 0;
  }

  const g = parts.faceCanvas.getContext("2d")!;
  let lastSig = "";
  // Рот (look.mouth): форма — по слогам (mouthKeys), в тишине — по выражению; раскрытие — громкость голоса.
  const mouthOn = !!look.mouth;
  const mouthOpt = typeof look.mouth === "object" ? look.mouth : { color: look.eye };
  const mouthKeys = (spec.mouthKeys || []).slice().sort((a, b) => a.t - b.t);
  const exprAt = (t: number) => {
    let e = "neutral";
    for (const k of faceKeys) if (k.t <= t + 1e-9) e = String(k.expr || "neutral");
    return e;
  };
  function mouthAt(t: number, talk: number): { shape: string; open: number } {
    if (talk > 0.08) {
      let sh = "open";
      for (const k of mouthKeys) if (k.t <= t + 1e-9) sh = String(k.shape || "open");
      return { shape: sh, open: Math.min(1, talk * 1.25) };
    }
    return { shape: REST_MOUTH[exprAt(t)] || "flat", open: 0 };
  }
  // Виземы (ключи с полями w/h/r/th): по полному времени (не «по двойкам»), плавно между ключами; раскрытие ×
  // сглаженная громкость вокала — в тишине рот закрывается в линию покоя.
  const visemeKeys = mouthKeys.some((k) => k.h !== undefined);
  function visemeAt(t: number): Viseme {
    const num = (f: string, d: number) => sampleNumber(mouthKeys, t, f) ?? d;
    const env = (voiceAt(t - 0.04) + voiceAt(t) + voiceAt(t + 0.04)) / 3;
    const amp = env < 0.02 ? (env / 0.02) * 0.5 : Math.min(1, 0.5 + env * 1.0);
    return { w: num("w", 0.55), h: num("h", 0) * amp, r: num("r", 0), th: num("th", 0) };
  }
  function drawFace(t: number, talk: number, tFull = t) {
    const f = faceParams(t);
    const lk = lookAt(t);
    const bl = blinkAt(t) * (1 - f.closed) * (1 - f.happy) * (1 - f.squint);
    const ms = mouthOn && !visemeKeys ? mouthAt(t, talk) : { shape: "", open: 0 };
    const vm = mouthOn && visemeKeys ? visemeAt(tFull) : null;
    const sig = [Math.round(tFull * 30), ...Object.values(f).map((v) => Math.round(v * 100)), Math.round(lk[0] * 100), Math.round(lk[1] * 100), Math.round(talk * 30), Math.round(bl * 20), ms.shape, Math.round(ms.open * 20), vm ? [vm.w, vm.h, vm.r, vm.th].map((x) => Math.round(x * 40)).join("/") : ""].join(",");
    if (sig === lastSig) return f;
    lastSig = sig;
    paintCritterFace(g, parts.faceCanvas.width, parts.faceCanvas.height, parts.faceU, f, lk, bl, talk, t, look);
    if (vm) paintVisemeMouth(g, parts.faceCanvas.width, parts.faceCanvas.height, parts.faceU, vm, exprAt(t), lk, mouthOpt);
    else if (mouthOn) paintCritterMouth(g, parts.faceCanvas.width, parts.faceCanvas.height, parts.faceU, ms.shape, ms.open, lk, mouthOpt, t);
    parts.faceTex.needsUpdate = true;
    return f;
  }
  const baseCol = new THREE.Color(bodyC);
  const rageCol = new THREE.Color("#e2412c");
  const greyCol = new THREE.Color("#8e8a88");
  const greyDark = new THREE.Color("#6c6866");
  const shadeBase = new THREE.Color(shadeC);
  const tmpC = new THREE.Color();

  const ch: Character = {
    id: spec.id,
    root,
    skeletonRoot: root,
    bones: {},
    height: (CP.legH + CP.bodyH) * S,
    head: { up: 0, r: S * 0.45 },
    anchors: { body: squash },
    yawAt: (t: number) => baseYaw + num(q(t), "turn", 0),
    boneWorld(name: string, out = new THREE.Vector3()) {
      root.updateMatrixWorld(true);
      if (name === "hand_l") return arms[0].nub.getWorldPosition(out);
      if (name === "hand_r") return arms[1].nub.getWorldPosition(out);
      if (name === "Head" || name === "head") return parts.face.getWorldPosition(out);
      return parts.body.getWorldPosition(out);
    },
    update(t0: number) {
      const t = q(t0);
      root.rotation.y = baseYaw * D2R;
      // Голос: плавная огибающая (по шагу кадра — как поза) и «атака» слога.
      const v = voiceAt(t) * bounceK;
      const punch = punchAt(t) * bounceK;
      const defl = num(t, "deflate", 0);
      hopG.position.y = Math.max(0, num(t, "hop", 0)) * (S / 0.3) + punch * 0.022 * S;
      lean.rotation.set((num(t, "lean", 0) + v * 2.5) * D2R, 0, -num(t, "tilt", 0) * D2R);
      // Ножки стоят: наклон корпуса не утапливает их в пол (plantFeet; старые серии — как было).
      if (spec.plantFeet) for (const l of parts.legs) l.rotation.set(-lean.rotation.x, 0, -lean.rotation.z);
      turn.rotation.y = num(t, "turn", 0) * D2R;
      // Сжатие-растяжение с сохранением объёма: поза × дыхание × речь (тянется на ударных) × вздох (оседает).
      const breathe = 1 + 0.014 * Math.sin(t * 2 * Math.PI * 0.5);
      const sq = num(t, "squash", 1) * breathe * (1 + 0.05 * v + 0.07 * punch) * (1 - 0.16 * defl);
      const side = 1 / Math.sqrt(Math.max(0.3, sq));
      const shrink = 1 - 0.04 * defl;
      squash.scale.set(side * shrink, sq, side * shrink);
      const sh = num(t, "shake", 0);
      if (sh > 0) {
        const r = rng(9000 + Math.floor(t0 * 24));
        squash.position.set((r() - 0.5) * 0.04 * S * sh, 0, (r() - 0.5) * 0.02 * S * sh);
      } else squash.position.set(0, 0, 0);
      const ty = num(t, "type", 0);
      for (const a of arms) {
        const n = nub(t, a.side > 0 ? "armL" : "armR").slice();
        // Речь: ручки чуть «жестикулируют» на ударных (подскакивают вверх), вздох — повисают.
        let raise = punch * 16 - defl * 30;
        if (ty > 0) {
          const ph = t0 * 2 * Math.PI * 6.5 + (a.side > 0 ? 0 : 2.2);
          raise += ty * 14 * Math.max(0, Math.sin(ph));
        }
        setNub(a, n, S, t0, raise);
      }
      // Разрез: половинки раскрываются книжкой вокруг заднего центра (ключ split 0..1; имя cut занято склейкой), внутри — изнанка и сетка.
      if (parts.halves.length) {
        const cut = Math.max(0, num(t, "split", 0));
        const open = cut > 0.001;
        parts.body.visible = !open;
        parts.face.visible = !open;
        for (const h of parts.halves) {
          h.shell.visible = open;
          h.g.rotation.y = h.side * 64 * D2R * cut;
          h.g.position.x = h.side * 0.2 * S * cut;
        }
        // Верх ножек заходит в корпус — у раскрытой скорлупки он торчал бы внутри: ножки чуть ниже.
        for (const l of parts.legs) if (l.userData.y0 !== undefined) l.position.y = l.userData.y0 - 0.034 * S * Math.min(1, cut);
      }
      if (parts.wires.length) {
        const w = Math.max(0, Math.min(1, num(t, "wire", 0)));
        for (const wl of parts.wires) {
          wl.visible = w > 0.01;
          (wl.material as THREE.LineBasicMaterial).opacity = w;
        }
      }
      gear?.update(t, (fld, d) => num(t, fld, d));
      costume?.update((fld, d) => num(t, fld, d));
      const f = drawFace(t, v, t0);
      if (f.tint > 0.01) {
        const k = Math.min(1, f.tint) * (0.75 + 0.25 * Math.sin(t0 * 12));
        tmpC.copy(baseCol).lerp(rageCol, k * 0.75);
      } else tmpC.copy(baseCol);
      // Ключ позы grey 0..1 — «выгорел»: корпус и ручки сереют (лимиты кончились).
      const grey = num(t, "grey", 0);
      if (grey > 0.001) tmpC.lerp(greyCol, Math.min(1, grey));
      for (const m of parts.tinted) (m.material as any).color?.copy(tmpC);
      if (grey > 0.001 || spec.pose?.some((k) => k.grey !== undefined)) {
        for (const l of parts.legs) (l.material as THREE.MeshStandardMaterial).color?.copy(shadeBase).lerp(greyDark, Math.min(1, grey));
      }
      // Не ниже пола (plantFeet): самая низкая точка героя (ножки, кулон на цепи при наклоне) — не под основанием.
      if (spec.plantFeet) {
        root.updateMatrixWorld(true);
        const low = new THREE.Box3().setFromObject(lean, true).min.y;
        if (low < root.position.y) hopG.position.y += root.position.y - low;
      }
    },
  };
  ch.update(0);
  return ch;
}

/**
 * Бейдж на груди: кремовая карточка на клипсе по центру низа морды (между биркой и микрофоном): слева подпись
 * («аккаунт»), справа номер в тёмном квадрате — читается и на общем плане.
 */
function addBadge(squash: THREE.Group, S: number, b: NonNullable<CritterLook["badge"]>) {
  const bw = 0.27, bh = 0.11;
  const card = new THREE.Mesh(new RoundedBoxGeometry(bw * S, bh * S, 0.018 * S, 2, 0.012 * S), blockMat("#fbf3e6", "critter:badge", 0.1));
  card.position.set(-0.005 * S, 0.1 * S, (CP.bodyD / 2 + 0.01) * S);
  card.rotation.z = -0.03;
  card.castShadow = true;
  squash.add(card);
  const clip = new THREE.Mesh(new RoundedBoxGeometry(0.07 * S, 0.035 * S, 0.026 * S, 2, 0.008 * S), blockMat("#8a8f99", "critter:clip"));
  clip.position.set(0, (bh / 2 + 0.005) * S, 0.004 * S);
  card.add(clip);
  const cv = document.createElement("canvas");
  cv.width = 640;
  cv.height = Math.round(640 * bh / bw);
  const g = cv.getContext("2d")!;
  const H = cv.height, W = cv.width;
  g.fillStyle = "#fbf3e6";
  g.fillRect(0, 0, W, H);
  // Цветная полоса сверху, как у бейджа конференции.
  g.fillStyle = b.accent || "#d97757";
  g.fillRect(0, 0, W, H * 0.16);
  const sq = H * 0.7;
  g.fillStyle = "#2b1c20";
  g.beginPath();
  g.roundRect(W - sq - H * 0.12, H * 0.22, sq, sq, H * 0.08);
  g.fill();
  g.fillStyle = "#fff6ea";
  g.textAlign = "center";
  g.textBaseline = "middle";
  const num = String(b.number ?? "1");
  g.font = `900 ${Math.round(sq * (num.length > 1 ? 0.62 : 0.8))}px Montserrat, Arial, sans-serif`;
  g.fillText(num, W - sq / 2 - H * 0.12, H * 0.22 + sq * 0.54);
  g.fillStyle = "#2b1c20";
  g.textAlign = "left";
  g.font = `800 ${Math.round(H * 0.33)}px Montserrat, Arial, sans-serif`;
  g.fillText(b.text ?? "аккаунт", H * 0.14, H * 0.6);
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  const face = new THREE.Mesh(new THREE.PlaneGeometry((bw - 0.02) * S, (bh - 0.016) * S), new THREE.MeshBasicMaterial({ map: tex, toneMapped: false }));
  face.position.z = 0.0095 * S;
  face.userData.toon = false;
  face.userData.outline = false;
  card.add(face);
}

/* ---------------------------------------------------------------- малыши для вставок */

function chip(label: string, dot: string, R: number, scale: number): THREE.Sprite {
  const cv = document.createElement("canvas");
  const fpx = 64;
  const g0 = cv.getContext("2d")!;
  g0.font = `800 ${fpx}px Montserrat, Arial, sans-serif`;
  const tw = g0.measureText(label).width;
  cv.width = Math.ceil(tw + fpx * 2.2);
  cv.height = Math.round(fpx * 1.7);
  const g = cv.getContext("2d")!;
  g.fillStyle = "#fffaf2";
  g.strokeStyle = "#2b1810";
  g.lineWidth = 7;
  g.beginPath();
  g.roundRect(4, 4, cv.width - 8, cv.height - 8, cv.height / 2 - 4);
  g.fill();
  g.stroke();
  g.fillStyle = dot;
  g.fillRect(fpx * 0.6, cv.height / 2 - fpx * 0.25, fpx * 0.5, fpx * 0.5);
  g.fillStyle = "#2b1810";
  g.font = `800 ${fpx}px Montserrat, Arial, sans-serif`;
  g.textBaseline = "middle";
  g.fillText(label, fpx * 1.45, cv.height / 2 + fpx * 0.05);
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, toneMapped: false, transparent: true, depthWrite: false }));
  const h = R * scale;
  sp.scale.set((h * cv.width) / cv.height, h, 1);
  sp.userData.toon = false;
  sp.userData.outline = false;
  sp.renderOrder = 5;
  sp.castShadow = false;
  return sp;
}

/** Тёмный тон цвета (для ножек малыша). */
function darker(c: string, k = 0.78): string {
  const col = new THREE.Color(c);
  const hsl = { h: 0, s: 0, l: 0 };
  col.getHSL(hsl);
  col.setHSL(hsl.h, Math.min(1, hsl.s * 1.05), hsl.l * k);
  return `#${col.getHexString()}`;
}

/**
 * Малыш-помощник той же «пиксельной» породы (``helper_bot`` c ``style: "voxel"``): кубик-корпус повыше героя,
 * глаза-блоки с бликом (или ^ ^ у ``mood: "hop"`` на взлёте), румянец-пиксели, на макушке ``top``: sprout (росток из
 * кубиков), propeller (планка-пропеллер), ears (ушки-кубики). Ярлык-чип ``label`` над головой. ``size`` — высота (м).
 */
export function critterHelper(p: Record<string, any>): Prop {
  const size = p.size ?? 0.13;
  const dims: typeof CP = { bodyW: 1, bodyH: 0.74, bodyD: 0.7, radius: 0.09, legH: 0.16, legW: 0.16, legD: 0.32, legX: [-0.24, 0.24],
    armW: 0.17, armH: 0.2, armD: 0.3, armY: 0.36, eyeX: 0.2, eyeY: 0.58, eyeW: 0.06, eyeH: 0.22, legRad: 0.022, armRad: 0.03 };
  const S = size / (dims.bodyH + dims.legH);
  const col = p.color || "#6fd3c1";
  const parts = buildCritter(S, col, darker(col), dims);
  const grp = new THREE.Group();
  grp.add(parts.root);
  const accentC = p.accent || "#ffc857";
  const acc = blockMat(accentC, "critter:helper-accent");
  const bodyMat = parts.body.material as THREE.Material;
  const topG = new THREE.Group();
  topG.position.y = dims.bodyH * S;
  parts.squash.add(topG);
  const box = (w: number, h: number, d: number, m: THREE.Material, x: number, y: number, z: number, rz = 0) => {
    const b = new THREE.Mesh(new RoundedBoxGeometry(w * S, h * S, d * S, 2, Math.min(w, h, d) * 0.25 * S), m);
    b.position.set(x * S, y * S, z * S);
    b.rotation.z = rz;
    b.castShadow = true;
    b.receiveShadow = true;
    topG.add(b);
    return b;
  };
  const kind = p.top || "sprout";
  let spin: THREE.Group | null = null;
  if (kind === "propeller") {
    box(0.06, 0.14, 0.06, blockMat("#3a2a2e", "critter:stem"), 0, 0.07, 0);
    spin = new THREE.Group();
    spin.position.y = 0.15 * S;
    topG.add(spin);
    const blade = new THREE.Mesh(new RoundedBoxGeometry(0.8 * S, 0.035 * S, 0.12 * S, 2, 0.012 * S), acc);
    blade.castShadow = true;
    spin.add(blade);
  } else if (kind === "ears") {
    for (const s of [-1, 1]) {
      box(0.2, 0.18, 0.14, bodyMat, s * 0.32, 0.07, -0.05);
      box(0.11, 0.1, 0.04, acc, s * 0.32, 0.07, 0.03);
    }
  } else {
    box(0.05, 0.14, 0.05, acc, 0, 0.07, 0);
    box(0.17, 0.05, 0.1, acc, -0.09, 0.15, 0, 0.35);
    box(0.17, 0.05, 0.1, acc, 0.09, 0.15, 0, -0.35);
  }
  let label: THREE.Sprite | null = null;
  if (p.label) {
    label = chip(String(p.label), col, size, p.chipScale ?? 0.38);
    label.position.y = size * 1.5;
    grp.add(label);
  }
  const look: CritterLook = { cheeks: "#ff8fa3" };
  const g = parts.faceCanvas.getContext("2d")!;
  const mood = p.mood || "hop";
  const ph = Number(p.phase ?? 0);
  const face0: CritterFace = { ...BASE, shine: 1, blush: 1 };
  const faceHappy: CritterFace = { ...face0, happy: 1, eyeY: 0.1 };
  let lastHappy = -1;
  const paint = (happy: boolean, t: number) => {
    const key = happy ? 1 : 0;
    if (key === lastHappy) return;
    lastHappy = key;
    paintCritterFace(g, parts.faceCanvas.width, parts.faceCanvas.height, parts.faceU, happy ? faceHappy : face0, [0, 0], 0, 0, t,
      look, dims);
    parts.faceTex.needsUpdate = true;
  };
  return {
    object: grp,
    update: (t0) => {
      const t = t0 + ph;
      let y = 0, sq = 1, tilt = 0, raise = 0, fwd = 0, happy = false;
      if (mood === "hop") {
        const w = (t * 2.1) % 1;
        y = Math.sin(w * Math.PI) * size * 0.35;
        sq = w < 0.12 ? 0.82 + w * 1.5 : 1.05 - 0.05 * Math.sin(w * Math.PI);
        raise = 30 + 50 * Math.sin(w * Math.PI);
        tilt = 0.08 * Math.sin(t * 4.2);
        happy = w > 0.25 && w < 0.8;
      } else if (mood === "wave") {
        y = Math.abs(Math.sin(t * 3)) * size * 0.06;
        tilt = 0.06 * Math.sin(t * 3);
        raise = 20;
        happy = true;
      } else {
        y = Math.abs(Math.sin(t * 6)) * size * 0.03;
        sq = 1 + 0.03 * Math.sin(t * 12);
        fwd = 55;
      }
      parts.root.position.y = y;
      parts.squash.scale.set(1 / Math.sqrt(sq), sq, 1 / Math.sqrt(sq));
      parts.lean.rotation.z = tilt;
      parts.arms.forEach((a, i) => {
        let r = raise;
        if (mood === "work") r = -5 + 18 * Math.max(0, Math.sin(t * 14 + i * 2.2));
        if (mood === "wave" && a.side < 0) r = 75 + 20 * Math.sin(t * 10);
        a.pivot.rotation.set(0, -a.side * fwd * D2R, a.side * r * D2R);
      });
      if (spin) spin.rotation.y = t * 14;
      else topG.rotation.z = 0.12 * Math.sin(t * 5);
      if (label) label.position.y = size * 1.5 + y * 0.4;
      paint(happy, t);
    },
  };
}
