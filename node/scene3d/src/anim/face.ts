/**
 * Комичные «позы лица» для крупных планов (``animation.characters[id].face`` или ``characters[i].anim.face``) — чистая
 * часть без three.js (покрыто node/scene3d/face.test.mjs):
 *
 * ```json
 * "face": [{"at": 2.7, "pose": "shock", "hold": 1.2}, {"at": 4.1, "pose": "skeptic"}]
 * ```
 *
 * Поза — набор ручек лица: глаза (белок: 0 — глаза-точки как без лица, 1 — круглые, больше 1 — огромные), зрачки
 * (размер и сдвиг — у каждого глаза свой, разные зрачки — «поехал»), веки (прищур), брови (высота и наклон у
 * каждой своя — одна бровь вверх), рот (ширина, раскрыт, улыбка/гримаса, кривизна — перекос на сторону, зубы).
 *
 * Смена — «на двойках» и резко, как в рисованной мимике: от ключа три рисунка по 2 кадра — 55 % → перелёт 112 % →
 * поза; без ``hold`` поза держится до следующего ключа, с ``hold`` (с) — потом за два рисунка назад к neutral.
 * Между ключами — без плавной интерполяции: лицо стоит, пока не сменится рисунок.
 */

export const FACE_POSES = ["neutral", "shock", "skeptic", "grin", "rage", "deadpan"] as const;
export type FacePoseName = (typeof FACE_POSES)[number];

/** Ручки лица; у пар [левый, правый] — сторона самого героя (левый глаз — его левый). */
export interface FaceParams {
  /** Белок глаза: 0 — нет (глаза-точки), 1 — круглый, 1.6 — огромный. */
  eye: [number, number];
  /** Зрачок: доля белка (у глаз-точек — размер точки, 1 — как без лица). */
  pupil: [number, number];
  /** Сдвиг зрачков [x, y] (доли радиуса белка; + — вправо от героя / вверх). */
  look: [number, number];
  /** Веко сверху: 0 — открыт, 1 — закрыт (прищур ~0.4). */
  lid: [number, number];
  /** Брови: высота (−1 низко, насуплены … +1 высоко) и наклон (рад; + — внутренний край вниз, злость). 0 по видимости — нет бровей. */
  brow: [number, number];
  browTilt: [number, number];
  browShow: number;
  /** Рот: ширина (доля, 1 — обычная), раскрыт 0..1, улыбка −1..1 (гримаса — минус), перекос −1..1 (уголок вверх слева/справа), зубы 0/1. */
  mouth: { w: number; open: number; smile: number; skew: number; teeth: number; show: number };
}

const P = (eye: [number, number], pupil: [number, number], lid: [number, number], brow: [number, number], browTilt: [number, number],
  mouth: FaceParams["mouth"], look: [number, number] = [0, 0], browShow = 1): FaceParams => ({ eye, pupil, look, lid, brow, browTilt, browShow, mouth });

/** Позы лица. neutral — как без лица (глаза-точки, ни бровей, ни рта): лицо героя не меняется, пока поз нет. */
export const FACE_POSE_PARAMS: Record<FacePoseName, FaceParams> = {
  neutral: P([0, 0], [1, 1], [0, 0], [0, 0], [0, 0], { w: 1, open: 0, smile: 0, skew: 0, teeth: 0, show: 0 }, [0, 0], 0),
  // Шок: огромные круглые глаза с крошечными (и разными) зрачками, брови высоко, рот — круглая «о».
  shock: P([1.65, 1.5], [0.2, 0.3], [0, 0], [1, 0.85], [-0.25, -0.15], { w: 0.62, open: 1, smile: -0.25, skew: 0.15, teeth: 0, show: 1 }, [0.05, 0]),
  // Скепсис: одна бровь вверх, другой глаз прищурен, зрачки разные, рот кривой в одну сторону.
  skeptic: P([1.0, 0.95], [0.42, 0.3], [0.05, 0.5], [1, -0.55], [-0.3, 0.35], { w: 0.8, open: 0.08, smile: -0.15, skew: 0.85, teeth: 0, show: 1 }, [-0.25, 0.05]),
  // Ухмылка до ушей: прищур, брови чуть вверх, широкий рот с зубами.
  grin: P([0.9, 0.9], [0.45, 0.45], [0.42, 0.42], [0.35, 0.35], [-0.15, -0.15], { w: 1.55, open: 0.42, smile: 1, skew: -0.2, teeth: 1, show: 1 }),
  // Ярость: брови домиком вниз (V), круглые глаза с точками-зрачками, оскал — кривая гримаса с зубами.
  rage: P([1.2, 1.25], [0.24, 0.24], [0.28, 0.22], [-0.8, -0.85], [0.6, 0.6], { w: 1.35, open: 0.5, smile: -0.75, skew: 0.3, teeth: 1, show: 1 }),
  // Каменное лицо: полуприкрытые веки, ровные низкие брови, рот — прямая черта.
  deadpan: P([0.9, 0.9], [0.5, 0.5], [0.55, 0.55], [-0.25, -0.25], [0, 0], { w: 0.75, open: 0, smile: 0, skew: 0, teeth: 0, show: 1 }, [0, -0.1]),
};

export interface FaceKey { at: number; pose: string; hold?: number }

/** Рисунки перехода (по 2 кадра): доли к новой позе — замах-полпути, перелёт, поза. */
export const FACE_SNAP = [0.55, 1.12, 1];
const RELEASE = [0.45, 0];

const lerp = (a: number, b: number, k: number) => a + (b - a) * k;

/** Смесь поз: a → b на долю k (k > 1 — перелёт; у «показа» частей и зубов — без перелёта). */
export function mixFace(a: FaceParams, b: FaceParams, k: number): FaceParams {
  const kk = Math.max(0, Math.min(1, k));
  const pair = (x: [number, number], y: [number, number], q = k): [number, number] => [lerp(x[0], y[0], q), lerp(x[1], y[1], q)];
  return {
    eye: pair(a.eye, b.eye).map((v) => Math.max(0, v)) as [number, number],
    pupil: pair(a.pupil, b.pupil).map((v) => Math.max(0.05, v)) as [number, number],
    look: pair(a.look, b.look, kk),
    lid: pair(a.lid, b.lid).map((v) => Math.max(0, Math.min(1, v))) as [number, number],
    brow: pair(a.brow, b.brow),
    browTilt: pair(a.browTilt, b.browTilt),
    browShow: lerp(a.browShow, b.browShow, kk) >= 0.5 ? 1 : 0,
    mouth: {
      w: Math.max(0.2, lerp(a.mouth.w, b.mouth.w, k)),
      open: Math.max(0, Math.min(1, lerp(a.mouth.open, b.mouth.open, k))),
      smile: Math.max(-1.2, Math.min(1.2, lerp(a.mouth.smile, b.mouth.smile, k))),
      skew: lerp(a.mouth.skew, b.mouth.skew, k),
      teeth: lerp(a.mouth.teeth, b.mouth.teeth, kk) >= 0.5 ? 1 : 0,
      show: lerp(a.mouth.show, b.mouth.show, kk) >= 0.5 ? 1 : 0,
    },
  };
}

export function poseParams(name: string | undefined): FaceParams {
  return FACE_POSE_PARAMS[(name as FacePoseName) in FACE_POSE_PARAMS ? (name as FacePoseName) : "neutral"];
}

/**
 * Лицо на t: ключи по времени, переход «на двойках» (кадр перехода = номер рисунка × 2). ``key`` — подпись рисунка
 * (поза и номер шага перехода): лицо перестраивается, только когда она меняется.
 */
export function faceAt(keys: FaceKey[] | undefined, t: number, fps = 30): { params: FaceParams; pose: string; key: string } {
  const neutral = FACE_POSE_PARAMS.neutral;
  const ks = (keys || []).filter((k) => Number.isFinite(k.at)).slice().sort((a, b) => a.at - b.at);
  // Состояние «до» каждого ключа считается последовательно: прошлая поза (или neutral после её hold).
  let prev = neutral, prevName = "neutral";
  const frameOf = (x: number) => Math.floor(x * fps + 1e-4);
  const f = frameOf(t);
  let out = { params: neutral, pose: "neutral", key: "neutral" };
  for (let i = 0; i < ks.length; i++) {
    const k = ks[i];
    const f0 = frameOf(k.at);
    if (f < f0) break;
    const target = poseParams(k.pose);
    const name = k.pose in FACE_POSE_PARAMS ? k.pose : "neutral";
    const step = Math.floor((f - f0) / 2);
    const next = ks[i + 1] ? frameOf(ks[i + 1].at) : Infinity;
    const fEnd = k.hold !== undefined ? f0 + Math.max(FACE_SNAP.length * 2, Math.round(k.hold * fps)) : Infinity;
    if (f < fEnd || fEnd >= next) {
      out = step < FACE_SNAP.length
        ? { params: mixFace(prev, target, FACE_SNAP[step]), pose: name, key: `${i}:${name}:${step}` }
        : { params: target, pose: name, key: `${i}:${name}` };
    } else {
      const rs = Math.floor((f - fEnd) / 2);
      out = rs < RELEASE.length
        ? { params: mixFace(neutral, target, RELEASE[rs]), pose: rs === 0 ? name : "neutral", key: `${i}:${name}:r${rs}` }
        : { params: neutral, pose: "neutral", key: `${i}:neutral` };
    }
    prev = f >= fEnd && fEnd < next ? neutral : target;
    prevName = name;
  }
  void prevName;
  return out;
}

/** Проверка ключей лица (для спеки): текст ошибок. */
export function faceKeyErrors(keys: unknown): string[] {
  if (keys === undefined) return [];
  if (!Array.isArray(keys)) return ["face: нужен список ключей {at, pose, hold?}"];
  const errs: string[] = [];
  keys.forEach((k: any, i) => {
    if (!k || typeof k !== "object") errs.push(`face[${i}]: нужен объект`);
    else {
      if (!Number.isFinite(k.at) || k.at < 0) errs.push(`face[${i}].at: время ≥ 0`);
      if (!FACE_POSES.includes(k.pose)) errs.push(`face[${i}].pose: одно из ${FACE_POSES.join(", ")}`);
      if (k.hold !== undefined && !(Number.isFinite(k.hold) && k.hold > 0)) errs.push(`face[${i}].hold: секунды > 0`);
    }
  });
  return errs;
}
