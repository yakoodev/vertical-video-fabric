/**
 * Слой принципов анимации (src/anim/): ключи позы (dur/hold/antic/overshoot, прыжки), время героя (на двойках, планы,
 * стоп-кадр), камера по событиям; в браузере (если есть) — кадр со смазами, ударом и прядями захлёста зависит только
 * от t (любой порядок кадров), герой на двойках стоит внутри ступени.
 *
 *   npm run build:scene3d && node --test node/scene3d/anim.test.mjs
 */
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { expandPose, jumpKeys, stepTime, valueAt, withJumps } from "./src/anim/keys.ts";
import { charTime, freezeTime, onAt } from "./src/anim/time.ts";
import { withCameraEvents } from "./src/anim/camera.ts";
import { sampleNumber } from "./src/timeline.ts";
import { findChrome, openScene } from "./render.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const BUNDLE = join(HERE, "dist", "scene3d.js");
const near = (a, b, eps = 1e-6) => Math.abs(a - b) < eps;

test("на двойках/тройках: кадры i/30 встают на ступени точно", () => {
  for (let i = 0; i < 120; i++) {
    assert.equal(stepTime(i / 30, 30, 2), Math.floor(i / 2) * 2 / 30, `кадр ${i}`);
    assert.ok(near(stepTime(i / 30, 30, 3), (Math.floor(i / 3) * 3) / 30), `кадр ${i} (тройки)`);
    assert.equal(stepTime(i / 30, 30, 1), i / 30);
  }
});

test("dur и hold: прежняя поза держится до начала движения, после прихода — холд; изинг — в холд", () => {
  const k = expandPose([{ t: 0, lean: 0 }, { t: 1, dur: 0.2, hold: 0.5, lean: 10 }]);
  assert.equal(sampleNumber(k, 0.79, "lean"), 0, "до начала движения поза стоит");
  assert.ok(sampleNumber(k, 0.9, "lean") > 5, "outCubic: к середине движения уже больше половины");
  assert.equal(sampleNumber(k, 1.3, "lean"), 10, "холд");
  assert.equal(sampleNumber(k, 1.5, "lean"), 10);
  assert.equal(k.find((x) => near(x.t, 1)).ease, "outCubic");
  // Режим holds: ключ без hold и без ease — пролёт (linear).
  const h = expandPose([{ t: 0, x: 0 }, { t: 1, x: 1 }, { t: 2, x: 2, hold: 0.3 }], { holds: true });
  assert.equal(h.find((x) => near(x.t, 1)).ease, "linear");
  assert.equal(h.find((x) => near(x.t, 2)).ease, "outCubic");
});

test("упреждение: в начале движения поле уходит в обратную сторону, с приседом; числа и именованные позы", () => {
  const k = expandPose([{ t: 0, lean: 0, squash: 1 }, { t: 1, dur: 0.4, antic: { amount: 0.5, dur: 0.15, crouch: 0.85 }, lean: 20 }]);
  const a = k.find((x) => near(x.t, 0.75));
  assert.ok(a, "ключ замаха в start + dur");
  assert.equal(a.lean, -10);
  assert.equal(a.squash, 0.85);
  assert.equal(sampleNumber(k, 1, "squash"), 1, "к удару присед отпущен");
  const NUB = { rest: [-8, 0, 0, 0], up: [75, 5, 0.4, 0] };
  const r = expandPose([{ t: 0, armR: "rest" }, { t: 1, dur: 0.3, antic: 0.2, armR: "up" }], { resolve: (f, v) => (typeof v === "string" ? NUB[v] : undefined) });
  const ra = r.find((x) => Array.isArray(x.armR) && x.t > 0.7 && x.t < 1);
  assert.ok(ra, "замах для именованной позы руки");
  assert.ok(near(ra.armR[0], -8 - 0.2 * 83), "рука уходит вниз перед подъёмом");
});

test("перелёт: приходит дальше цели и возвращается за settle", () => {
  const k = expandPose([{ t: 0, x: 0 }, { t: 1, x: 10, overshoot: { amount: 0.2, settle: 0.1 } }]);
  assert.ok(near(sampleNumber(k, 1, "x"), 12));
  assert.ok(near(sampleNumber(k, 1.1, "x"), 10));
});

test("прыжок: присед, отрыв, зависание в апексе hang кадров, приземление со сжатием", () => {
  const j = { t: 1, height: 0.4, up: 0.2, hang: 4, down: 0.15 };
  const k = jumpKeys(j, 30);
  assert.ok(sampleNumber(k, 0.99, "squash") < 0.9, "замах-присед");
  assert.ok(near(sampleNumber(k, 1.2, "hop"), 0.4), "апекс");
  assert.ok(sampleNumber(k, 1.2 + 3 / 30, "hop") > 0.39, "висит в апексе");
  const v1 = sampleNumber(k, 1.2 + 4 / 30 + 0.05, "hop"), v2 = sampleNumber(k, 1.2 + 4 / 30 + 0.1, "hop");
  assert.ok(v1 - v2 > (0.4 - v1) * 0.9, "падение ускоряется (inQuad)");
  assert.equal(sampleNumber(k, 1.2 + 4 / 30 + 0.15, "hop"), 0);
  assert.ok(sampleNumber(k, 1.2 + 4 / 30 + 0.15 + 2 / 30, "squash") < 0.85, "приземление сжимает");
  const merged = withJumps([{ t: 0, hop: 0, lean: 0 }, { t: 1.2, hop: 5, lean: 3 }], [j], 30);
  assert.ok(near(valueAt(merged, 1.2, "hop"), 0.4), "в окне прыжка чужой hop убран");
  assert.equal(valueAt(merged, 1.2, "lean"), 3, "наклон остаётся");
});

test("время героя: шаг по планам > по герою > сцена; стоп-кадр держит позу на ударе", () => {
  const spec = { fps: 30, on: 2, perChar: { calm: 1 }, shots: [{ t0: 2, t1: 3, on: 3, chars: ["hero"] }], freezes: [{ t: 5, dur: 0.1 }] };
  assert.equal(onAt(spec, "hero", 1), 2);
  assert.equal(onAt(spec, "hero", 2.5), 3);
  assert.equal(onAt(spec, "calm", 2.5), 1);
  assert.equal(onAt(spec, "calm", 1), 1);
  assert.equal(freezeTime(spec.freezes, "hero", 5.05), 5);
  assert.equal(freezeTime(spec.freezes, "hero", 5.2), 5.2, "hold: после стоп-кадра время как было");
  assert.ok(near(freezeTime([{ t: 5, dur: 0.1, mode: "shift" }], "hero", 5.2), 5.1), "shift: действие продолжается с места");
  assert.equal(charTime(spec, "hero", 151 / 30), 5, "в окне стоп-кадра — момент удара");
  assert.equal(freezeTime([{ t: 5, dur: 0.1, chars: ["other"] }], "hero", 5.05), 5.05, "чужой стоп-кадр не трогает");
});

test("камера по событию: склейка на ракурс и обратно, база до события доезжает, завал только в окне", () => {
  const base = [{ t: 0, position: [0, 1, 3], target: [0, 1, 0] }, { t: 10, position: [1, 1, 3], target: [0, 1, 0] }];
  const keys = withCameraEvents(base, [{ t: 4, dur: 1, kind: "dutch_low", subject: "hero" }], () => ({ pos: [0, 0, 0], height: 0.4 }), 40);
  const cut = keys.find((k) => near(k.t, 4));
  assert.ok(cut?.cut, "склейка на ракурс");
  assert.ok(cut.position[1] < 0.2, "низко");
  assert.equal(cut.roll, 14);
  const back = keys.find((k) => near(k.t, 5));
  assert.ok(back?.cut, "склейка обратно");
  assert.ok(near(back.position[0], 0.5), "база на момент конца окна");
  assert.equal(sampleNumber(keys, 2, "roll"), 0, "до события горизонт ровный");
  const pre = keys.find((k) => k.t > 3.9 && k.t < 4);
  // База с изингом inOutSine: на 3.999 x = (1 − cos(π·0.3999)) / 2 ≈ 0.345.
  assert.ok(pre && near(pre.position[0], (1 - Math.cos(Math.PI * 0.3999)) / 2, 1e-3), "база доезжает до события");
});

let HAVE = false;
try {
  findChrome(process.env.SCENE3D_CHROMIUM || "");
  HAVE = existsSync(BUNDLE);
} catch {
  HAVE = false;
}

test("браузер: проверка проникновений (checks.contacts) — герой в столе находится, рядом со столом — нет", { skip: !HAVE && "нет браузера/бандла" }, async () => {
  const opts = { bundle: BUNDLE, packs: join(HERE, "..", "..", "vendor", "packs"), gl: process.env.SCENE3D_GL || "swiftshader", post: "full", chrome: process.env.SCENE3D_CHROMIUM || "" };
  const spec = { width: 108, height: 192, fps: 30, duration: 2,
    objects: [{ id: "table", primitive: "kitchen_table", params: { size: [1, 0.5] }, position: [0, 0.3, 0] }],
    camera: { keys: [{ t: 0, position: [0, 0.6, 1.5], target: [0, 0.3, 0], fov: 40 }] },
    characters: [{ id: "hero", style: "critter", width: 0.3, position: [0, 0.2, 0], pose: [{ t: 0 }, { t: 1, ease: "step" }],
      move: [{ t: 0, position: [0, 0.2, 0] }, { t: 1, ease: "step", position: [0, 0.2, -0.6] }] }],
    checks: { contacts: { chars: ["hero"], targets: ["table"] } } };
  const scene = await openScene(opts, spec);
  try {
    const inT = (await scene.inspect(0.5)).contacts.hero;
    assert.ok(inT.points > 0 && inT.hits.some((h) => h.includes("table")), "корпус в столешнице");
    assert.equal((await scene.inspect(1.5)).contacts.hero.points, 0, "за столом — без проникновений");
  } finally {
    await scene.close();
  }
});

test("браузер: смазы, удар, пряди — кадр зависит только от t; на двойках внутри ступени кадр стоит", { skip: !HAVE && "нет браузера/бандла" }, async () => {
  const opts = { bundle: BUNDLE, packs: join(HERE, "..", "..", "vendor", "packs"), gl: process.env.SCENE3D_GL || "swiftshader", post: "full", chrome: process.env.SCENE3D_CHROMIUM || "" };
  const pose = [{ t: 0, lean: 0, turn: 0 }, { t: 0.5, dur: 0.1, hold: 0.3, turn: 50, lean: 12 }, { t: 1.2, dur: 0.1, turn: 0, lean: 0 }];
  const spec = { width: 216, height: 384, fps: 30, duration: 3,
    objects: [{ id: "floor", primitive: "box", params: { size: [4, 0.05, 4], color: "#c8b8a0" }, position: [0, -0.05, 0] }],
    lights: [{ type: "hemisphere", intensity: 1.5 }],
    camera: { keys: [{ t: 0, position: [0, 0.35, 1.3], target: [0, 0.12, 0], fov: 40 }] },
    characters: [{ id: "hero", style: "critter", width: 0.3, position: [0, 0, 0], pose, face: [{ t: 0, expr: "neutral" }] }],
    animation: { fps: 30, on: 2, characters: { hero: { overlap: [{ anchor: "body", at: [0, 0.165, 0], length: 0.08, lag: 3, color: "#222" }] } },
      smears: [{ t: 2.0, kind: "disc", char: "hero", frames: 3 }],
      impacts: [{ t: 2.5, char: "hero", style: "swirl", freeze: 3, shake: 0.01 }],
      camera: [{ t: 2.4, dur: 0.4, kind: "dutch_low", subject: "hero" }] } };
  const scene = await openScene(opts, spec);
  const hash = async (t) => {
    await scene.render(t);
    return createHash("sha1").update(await scene.shot("png")).digest("hex");
  };
  try {
    const a = await hash(0.6);
    await hash(2.05);
    await hash(2.55);
    assert.equal(await hash(0.6), a, "кадр зависит от прошлых кадров");
    assert.equal(await hash(19 / 30), await hash(18 / 30), "на двойках: кадры 18 и 19 — одна ступень");
    assert.notEqual(await hash(2.05), await hash(1.95), "диск-вертушка подменяет героя");
    const warn = (await scene.warnings()).filter((w) => !/camera_|библиотека моделей недоступна/.test(w));
    assert.deepEqual(warn, []);
  } finally {
    await scene.close();
  }
});
