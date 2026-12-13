/**
 * Позы лица (src/anim/face.ts): смена на двойках с перелётом, hold и возврат, проверка ключей; рисованное лицо игрушки
 * (src/toy_face.ts, facePolys): шок — огромные белки и крошечные разные зрачки, скепсис — одна бровь вверх и прищур
 * одним глазом, neutral — глаза-точки как без лица. Ещё сводка времени кадра рендера (render.mjs timingSummary).
 *
 *   node --test node/scene3d/face.test.mjs
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { FACE_POSES, FACE_POSE_PARAMS, FACE_SNAP, faceAt, faceKeyErrors, mixFace } from "./src/anim/face.ts";
import { facePolys } from "./src/toy_face.ts";
import { timingSummary } from "./render.mjs";

const FPS = 30;
const area = (p) => Math.abs(p.reduce((s, q, i) => s + q[0] * p[(i + 1) % p.length][1] - p[(i + 1) % p.length][0] * q[1], 0) / 2);
const bbox = (p) => [Math.min(...p.map((q) => q[0])), Math.min(...p.map((q) => q[1])), Math.max(...p.map((q) => q[0])), Math.max(...p.map((q) => q[1]))];

test("позы лица: без ключей — neutral; смена на двойках: 55 % → перелёт → поза, рисунок держится 2 кадра", () => {
  assert.equal(faceAt(undefined, 1).pose, "neutral");
  const keys = [{ at: 1, pose: "shock" }];
  assert.equal(faceAt(keys, 0.9).pose, "neutral");
  const eye = (f) => faceAt(keys, 1 + f / FPS, FPS).params.eye[0];
  const big = FACE_POSE_PARAMS.shock.eye[0];
  assert.ok(Math.abs(eye(0) - big * FACE_SNAP[0]) < 1e-9, "первый рисунок — полпути");
  assert.equal(eye(0), eye(1), "на двойках");
  assert.ok(eye(2) > big, "перелёт");
  assert.equal(eye(4), big);
  assert.equal(eye(40), big, "без hold поза держится");
  // Подпись рисунка меняется только на границе пары кадров.
  const ks = Array.from({ length: 10 }, (_, f) => faceAt(keys, 1 + f / FPS, FPS).key);
  for (let f = 0; f < 10; f += 2) assert.equal(ks[f], ks[f + 1]);
  assert.equal(new Set(ks).size, 4);
});

test("позы лица: hold — потом два рисунка назад к neutral; следующий ключ стартует от прошлой позы", () => {
  const keys = [{ at: 1, pose: "grin", hold: 0.5 }, { at: 3, pose: "rage" }];
  assert.equal(faceAt(keys, 1.3, FPS).pose, "grin");
  assert.equal(faceAt(keys, 1.5, FPS).pose, "grin", "первый рисунок возврата");
  assert.equal(faceAt(keys, 1.6, FPS).pose, "neutral");
  assert.deepEqual(faceAt(keys, 2.5, FPS).params, FACE_POSE_PARAMS.neutral);
  const k2 = [{ at: 1, pose: "shock" }, { at: 2, pose: "deadpan" }];
  const mid = faceAt(k2, 2, FPS).params;
  assert.deepEqual(mid, mixFace(FACE_POSE_PARAMS.shock, FACE_POSE_PARAMS.deadpan, FACE_SNAP[0]), "от шока к каменному");
  assert.equal(faceAt([{ at: 1, pose: "nope" }], 2).pose, "neutral", "неизвестная поза — neutral");
});

test("позы лица: проверка ключей", () => {
  assert.deepEqual(faceKeyErrors(undefined), []);
  assert.deepEqual(faceKeyErrors([{ at: 1, pose: "shock", hold: 1 }]), []);
  assert.equal(faceKeyErrors("x").length, 1);
  assert.equal(faceKeyErrors([{ at: -1, pose: "smile", hold: 0 }]).length, 3);
  assert.deepEqual([...FACE_POSES].sort(), ["deadpan", "grin", "neutral", "rage", "shock", "skeptic"]);
});

test("рисованное лицо: neutral — только две точки; шок — огромные белки, крошечные разные зрачки, рот «о»", () => {
  const n = facePolys(FACE_POSE_PARAMS.neutral);
  assert.equal(n.white.length, 0);
  assert.equal(n.dark.length, 2);
  assert.equal(n.top.length + n.rim.length + n.inner.length + n.teeth.length + n.skin.length, 0);
  const s = facePolys(FACE_POSE_PARAMS.shock);
  assert.equal(s.white.length, 2);
  const [wL, wR] = s.white.map(area), pupils = s.dark.slice(0, 2).map(area);
  assert.ok(wL > 0.06 && wR > 0.05, `белки ${wL.toFixed(3)} ${wR.toFixed(3)}`);
  assert.ok(Math.max(...pupils) < wR * 0.15, "зрачки крошечные");
  assert.ok(Math.abs(pupils[0] - pupils[1]) / Math.max(...pupils) > 0.2, "зрачки разные");
  const mouth = bbox(s.inner[0]);
  assert.ok(mouth[3] - mouth[1] > (mouth[2] - mouth[0]) * 0.8, "рот «о» — высокий");
});

test("рисованное лицо: скепсис — одна бровь выше, прищур одним глазом, кривой рот; ухмылка и ярость — с зубами", () => {
  const p = facePolys(FACE_POSE_PARAMS.skeptic);
  const brows = p.top.filter((q) => bbox(q)[3] - bbox(q)[1] > 0.08).map((q) => (bbox(q)[1] + bbox(q)[3]) / 2);
  assert.equal(brows.length, 2);
  assert.ok(brows[0] - brows[1] > 0.1, "левая бровь выше правой");
  assert.equal(p.skin.length, 2);
  const lids = p.skin.map((q) => bbox(q)[3] - bbox(q)[1]);
  assert.ok(lids[1] > lids[0] * 3, "правый глаз прищурен");
  const line = p.dark.at(-1);
  const ends = [line[0], line[Math.floor(line.length / 2) - 1]];
  assert.ok(Math.abs(ends[0][1] - ends[1][1]) > 0.05, "рот перекошен");
  assert.equal(facePolys(FACE_POSE_PARAMS.grin).teeth.length, 1);
  assert.equal(facePolys(FACE_POSE_PARAMS.rage).teeth.length, 2, "оскал — оба ряда");
  // Все фигуры — на лице (в пределах шара головы).
  for (const name of FACE_POSES) {
    const P = facePolys(FACE_POSE_PARAMS[name]);
    for (const q of Object.values(P).flat()) for (const [x, y] of q) assert.ok(x * x + y * y < 0.95, `${name}: (${x}, ${y}) вне лица`);
  }
});

test("сводка времени кадра: среднее и 95-й перцентиль по частям", () => {
  assert.equal(timingSummary([]), null);
  const fr = Array.from({ length: 20 }, (_, i) => ({ frame: i, render: 10, shot: i < 19 ? 5 : 100 }));
  const s = timingSummary(fr);
  assert.deepEqual(s.render, { mean: 10, p95: 10 });
  assert.equal(s.shot.p95, 100);
  assert.equal(s.frame, undefined);
});
