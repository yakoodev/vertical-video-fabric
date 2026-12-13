/**
 * Комичные позы лица (те же, что у героев scene3d: node/scene3d/src/anim/face.ts — shock, skeptic, grin, rage, deadpan)
 * для VRM-героев: ключи ``timeline.comic: [{at, pose, hold?}]``, смена на двойках и резко (перелёт, как в рисованной
 * мимике). Ручки позы → веса частичных выражений модели (face.ts: browSurprised, eyeAngry, mouthJoy…, блинк по
 * глазу отдельно — прищур одним глазом) + размер радужки/зрачка костями глаз (у VRoid радужка на костях leftEye /
 * rightEye: масштаб < 1 — крошечные зрачки, разный — «поехал»). Брови по отдельности — только у ARKit-моделей
 * (browUpLeft / browUpRight); у VRoid асимметрию дают прищур одним глазом и кривой рот.
 *
 * Чистая функция (покрыто node/vrm/comicface.test.mjs).
 */
import { faceAt, type FaceKey, type FaceParams } from "../../scene3d/src/anim/face.ts";

export type { FaceKey };

const c01 = (x: number) => Math.max(0, Math.min(1, x));

/** Поза лица → выражения VRM (имена ручек face.ts и пресетов VRM) и масштаб радужек [левый, правый]. */
export function comicVrm(p: FaceParams): { expr: Record<string, number>; eyeScale: [number, number] } {
  const e: Record<string, number> = {};
  const set = (n: string, v: number) => {
    if (v > 0.01) e[n] = Math.round(Math.min(1, v) * 1000) / 1000;
  };
  const eyeMax = Math.max(p.eye[0], p.eye[1]);
  const dots = eyeMax < 0.05;
  if (dots) return { expr: {}, eyeScale: [1, 1] };
  // Без эмоций по умолчанию (facemix не подмешает лёгкую улыбку).
  e.neutral = 1;
  // Глаза: огромные — eyeSurprised; прищур — блинк по глазу (веко), при улыбке — глаза-дуги (eyeJoy).
  set("eyeSurprised", (eyeMax - 1.05) / 0.45);
  set("blinkLeft", p.lid[0] * 0.85);
  set("blinkRight", p.lid[1] * 0.85);
  if (p.mouth.smile > 0.5) set("eyeJoy", Math.min(p.lid[0], p.lid[1]) * 0.6);
  // Брови: средняя высота — удивление/злость, наклон «домиком» — злость; разные — одна бровь вверх (ARKit).
  const b = (p.brow[0] + p.brow[1]) / 2, tilt = (p.browTilt[0] + p.browTilt[1]) / 2;
  set("browSurprised", b);
  set("browAngry", -b * 0.7 + tilt * 0.8);
  if (p.brow[0] - p.brow[1] > 0.8) set("browUpLeft", 1);
  if (p.brow[1] - p.brow[0] > 0.8) set("browUpRight", 1);
  if (tilt > 0.3) set("eyeAngry", tilt * 0.6);
  // Рот: улыбка/гримаса, раскрыт (круглое «о» — удивление), перекос — ухмылка на сторону (ARKit).
  const m = p.mouth;
  if (m.show) {
    if (m.smile > 0.2) set(m.open > 0.2 || m.teeth ? "mouthJoy" : "mouthFun", m.smile);
    if (m.smile < -0.3) set("mouthAngry", -m.smile);
    if (m.open > 0.5 && m.w < 0.9) set("mouthSurprised", m.open);
    if (m.skew > 0.4) set("smirkLeft", m.skew);
    if (m.skew < -0.4) set("smirkRight", -m.skew);
    if (m.open < 0.05 && Math.abs(m.smile) < 0.2) set("mouthSorrow", 0.15);
  }
  // Радужка: размер зрачка позы (0.2 — крошечный … 0.6 — обычный) → масштаб кости глаза.
  const iris = (v: number) => Math.round(Math.max(0.35, Math.min(1, v * 1.6)) * 1000) / 1000;
  return { expr: e, eyeScale: [iris(p.pupil[0]), iris(p.pupil[1])] };
}

/** Комичная поза на t по ключам: выражения, масштаб радужек, имя позы (null — ключей нет или neutral). */
export function comicAt(keys: FaceKey[] | undefined, t: number, fps = 30): { expr: Record<string, number>; eyeScale: [number, number]; pose: string } | null {
  if (!keys?.length) return null;
  const st = faceAt(keys, t, fps);
  if (st.pose === "neutral" && st.params.eye[0] < 0.05) return null;
  return { ...comicVrm(st.params), pose: st.pose };
}
