/**
 * Принципы анимации — камера по событиям: на действие (рывок, удар, схватка) — склейка на другой ракурс и
 * обратно. Ракурсы от героя (или точки): ``dutch_low`` — низко, снизу вверх, с завалом горизонта (голландский угол),
 * ``low`` — низко без завала, ``close`` — крупно на уровне глаз, ``high`` — сверху, ``side`` — сбоку. Азимут — от
 * текущей камеры, повёрнутый на ``side`` × 35°. Ключи вставляются в camera.keys при загрузке (склейка ``cut``);
 * ключи базы внутри окна убираются, в конце окна — склейка обратно на базу (её значение в этот момент).
 */
import type { Key } from "../timeline.ts";
import { sampleAngle, sampleNumber, sampleVec } from "../timeline.ts";

export interface CamEventSpec {
  t: number;
  dur: number;
  kind?: "dutch_low" | "low" | "close" | "high" | "side";
  /** Герой (id) или точка [x, y, z] (пол под действием). */
  subject: string | number[];
  /** Расстояние (м), высота камеры над полом (м), сторона (±1, 0 — как база), завал (°), fov, наезд за план (доля). */
  dist?: number;
  height?: number;
  side?: number;
  roll?: number;
  fov?: number;
  push?: number;
  dof?: number;
  /** Куда смотреть: доля роста героя (0.5 — центр). */
  aim?: number;
}

export interface Subject { pos: number[]; height: number }

const R = (v: number) => Math.round(v * 10000) / 10000;

export function shotFor(e: CamEventSpec, sub: Subject, base: { position: number[]; target: number[] }): Key[] {
  const kind = e.kind || "dutch_low";
  const h = Math.max(0.05, sub.height);
  const c = [sub.pos[0], sub.pos[1] + h * (e.aim ?? 0.5), sub.pos[2]];
  // Азимут: откуда смотрит база, повёрнутый на side × 35°.
  let az = Math.atan2(base.position[0] - c[0], base.position[2] - c[2]);
  az += (e.side ?? (kind === "side" ? 1 : 0.6)) * (kind === "side" ? 80 : 35) * (Math.PI / 180);
  const dist = e.dist ?? (kind === "close" ? h * 2.2 : kind === "high" ? h * 4 : h * 3.2);
  const y = sub.pos[1] + (e.height ?? (kind === "dutch_low" || kind === "low" ? h * 0.18 : kind === "high" ? h * 3.2 : h * 0.75));
  const P = [c[0] + Math.sin(az) * dist, y, c[2] + Math.cos(az) * dist];
  const tgt = kind === "dutch_low" || kind === "low" ? [c[0], c[1] + h * 0.15, c[2]] : c;
  const roll = e.roll ?? (kind === "dutch_low" ? 14 * ((e.side ?? 1) >= 0 ? 1 : -1) : 0);
  const fov = e.fov ?? (kind === "close" ? 34 : 42);
  const push = e.push ?? 0.08;
  const P2 = P.map((v, i) => v + (tgt[i] - v) * push);
  const k0: Key = { t: R(e.t), cut: true, position: P.map(R), target: tgt.map(R), fov, roll, ease: "linear" };
  const k1: Key = { t: R(e.t + e.dur - 0.001), position: P2.map(R), target: tgt.map(R), fov, roll, ease: "linear" };
  if (e.dof !== undefined) k0.dof = k1.dof = e.dof;
  return [k0, k1];
}

/** Вставить планы событий в ключи камеры (склейка туда и обратно). */
export function withCameraEvents(keys: Key[], events: CamEventSpec[] | undefined, subjectAt: (s: string | number[], t: number) => Subject,
  baseFov = 40): Key[] {
  if (!events?.length || !keys.length) return keys;
  // Поля, которых у базы нет, у планов событий есть (roll, fov, dof): без них у базы они взялись бы у первого ключа события.
  let out = keys.slice().sort((a, b) => a.t - b.t).map((k) => ({ ...k }));
  const fill = (f: string, v: number) => {
    if (!out.some((k) => k[f] !== undefined)) for (const k of out) k[f] = v;
  };
  fill("roll", 0);
  fill("fov", baseFov);
  if (events.some((e) => e.dof !== undefined)) fill("dof", 0);
  for (const e of events.slice().sort((a, b) => a.t - b.t)) {
    const base = out;
    const at = (t: number) => ({ position: sampleVec(base, t, "position") || [0, 1.5, 3], target: sampleVec(base, t, "target") || [0, 1, 0] });
    const end = e.t + e.dur;
    // База доезжает до самого события (иначе до склейки держался бы прошлый ключ).
    const pre: Key = { t: R(e.t - 0.001), ...at(e.t - 0.001), fov: sampleNumber(base, e.t, "fov") ?? baseFov, roll: sampleAngle(base, e.t, "roll") ?? 0 };
    if (e.dof !== undefined) pre.dof = sampleNumber(base, e.t, "dof") ?? 0;
    const prevKey = base.filter((k) => k.t < e.t - 1e-6).pop();
    if (prevKey) pre.ease = "linear";
    const back: Key = { t: R(end), cut: true, ...at(end), ease: "linear" };
    const fov = sampleNumber(base, end, "fov");
    if (fov !== undefined) back.fov = fov;
    back.roll = sampleAngle(base, end, "roll") ?? 0;
    const dof = sampleNumber(base, end, "dof");
    if (dof !== undefined) back.dof = dof;
    // Следующий ключ базы после окна идёт от «back» тем же изингом (база не прыгает второй раз).
    const shot = shotFor(e, subjectAt(e.subject, e.t), at(e.t));
    if (e.dof !== undefined) for (const k of shot) k.dof = e.dof;
    else for (const k of shot) if (back.dof !== undefined) k.dof = back.dof;
    out = [...base.filter((k) => k.t < e.t - 0.002 || k.t > end + 1e-6), ...(prevKey ? [pre] : []), ...shot, back].sort((a, b) => a.t - b.t);
  }
  return out;
}
