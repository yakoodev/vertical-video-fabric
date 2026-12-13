/**
 * Комичные позы лица VRM-героев (src/comicface.ts): поза → выражения частей лица и размер радужек (кости глаз);
 * ключи timeline.comic — на двойках, как у героев scene3d (scene3d/src/anim/face.ts).
 *
 *   node --test node/vrm/comicface.test.mjs
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { comicAt, comicVrm } from "./src/comicface.ts";
import { FACE_POSE_PARAMS } from "../scene3d/src/anim/face.ts";
import { HANDLES } from "./src/face.ts";

test("шок: огромные глаза (eyeSurprised), крошечные и разные радужки, брови вверх, рот «о»", () => {
  const { expr, eyeScale } = comicVrm(FACE_POSE_PARAMS.shock);
  assert.ok(expr.eyeSurprised > 0.8 && expr.browSurprised > 0.8 && expr.mouthSurprised > 0.8, JSON.stringify(expr));
  assert.ok(eyeScale[0] < 0.5 && eyeScale[1] < 0.6, `радужки ${eyeScale}`);
  assert.notEqual(eyeScale[0], eyeScale[1], "разные");
  assert.equal(expr.neutral, 1, "без улыбки по умолчанию");
});

test("скепсис: прищур одним глазом, одна бровь вверх (ARKit), ухмылка на сторону; ярость — брови домиком и гримаса", () => {
  const s = comicVrm(FACE_POSE_PARAMS.skeptic).expr;
  assert.ok(s.blinkRight > 0.3 && (s.blinkLeft ?? 0) < 0.1, JSON.stringify(s));
  assert.equal(s.browUpLeft, 1);
  assert.ok(s.smirkLeft > 0.5);
  const r = comicVrm(FACE_POSE_PARAMS.rage).expr;
  assert.ok(r.browAngry > 0.8 && r.mouthAngry > 0.5 && r.eyeAngry > 0.2, JSON.stringify(r));
  const g = comicVrm(FACE_POSE_PARAMS.grin).expr;
  assert.ok(g.mouthJoy > 0.9 && g.eyeJoy > 0.1);
  const d = comicVrm(FACE_POSE_PARAMS.deadpan);
  assert.ok(d.expr.blinkLeft > 0.4 && d.expr.blinkRight > 0.4 && !d.expr.mouthJoy);
  // Все имена — пресеты VRM или ручки face.ts (иначе модель их не знает).
  const presets = new Set(["neutral", "blinkLeft", "blinkRight"]);
  for (const name of ["shock", "skeptic", "grin", "rage", "deadpan"]) {
    for (const k of Object.keys(comicVrm(FACE_POSE_PARAMS[name]).expr)) assert.ok(presets.has(k) || k in HANDLES, `${name}: «${k}» — нет ручки`);
  }
});

test("neutral и без ключей — ничего не трогает; ключи — на двойках", () => {
  assert.deepEqual(comicVrm(FACE_POSE_PARAMS.neutral), { expr: {}, eyeScale: [1, 1] });
  assert.equal(comicAt(undefined, 1), null);
  assert.equal(comicAt([{ at: 2, pose: "shock" }], 1), null);
  const keys = [{ at: 1, pose: "shock" }];
  const a = comicAt(keys, 1, 30), b = comicAt(keys, 1 + 1 / 30, 30), c = comicAt(keys, 1 + 4 / 30, 30);
  assert.deepEqual(a, b, "пара кадров — один рисунок");
  assert.equal(c.pose, "shock");
  assert.ok(c.eyeScale[0] < a.eyeScale[0], "радужка сжимается к позе");
});
