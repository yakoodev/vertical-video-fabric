/**
 * Рисованные 2D-эффекты (src/anim/celfx_shapes.ts) и линия действия (src/anim/loa.ts) — чистые функции:
 * расписание рисунков на двойках/тройках с холдом, рисунок зависит только от номера (кипение — между рисунками),
 * фазы взрыва (вспышка → инверсия → огонь → дым), autoFx по событиям, мера линии действия и усиление ключей позы.
 *
 *   node --test node/scene3d/celfx.test.mjs
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  CEL_FX_TYPES, FX_FRAME, autoFx, drawingBounds, fxDrawing, fxDrawingAt, fxFrames, fxSchedule, landingsFromMove, smokeFrom,
} from "./src/anim/celfx_shapes.ts";
import { exaggeratePoseKeys, keyWeight, loaKeys, measureLine, pushAngle } from "./src/anim/loa.ts";

const FPS = 30;

test("расписание: на двойках каждый рисунок держится 2 кадра, ключевой — с холдом; на тройках — 3", () => {
  const s = { type: "impact", t: 1 };
  const sch = fxSchedule(s);
  assert.equal(sch.length, FX_FRAME.impact.drawings);
  assert.deepEqual(sch, sch.map((_, d) => (d === FX_FRAME.impact.peak ? 2 + FX_FRAME.impact.hold : 2)));
  assert.deepEqual(fxSchedule({ type: "dust", on: 3, hold: 0 }), new Array(FX_FRAME.dust.drawings).fill(3));
  // Дым взрыва — на шаг медленнее огня.
  const ex = fxSchedule({ type: "explosion", hold: 0 });
  const sm = smokeFrom(ex.length);
  assert.ok(ex.slice(0, sm).every((k) => k === 2) && ex.slice(sm).every((k) => k === 3));
});

test("рисунок на t: до начала и после конца — нет; внутри шага номер не меняется (на двойках)", () => {
  const s = { type: "dust", at: 2.0, hold: 0 };
  assert.equal(fxDrawingAt(s, 1.99, FPS), null);
  const n = fxFrames(s);
  assert.equal(fxDrawingAt(s, 2 + n / FPS, FPS), null);
  for (let f = 0; f < n; f++) {
    const st = fxDrawingAt(s, 2 + f / FPS, FPS);
    assert.equal(st.d, Math.floor(f / 2), `кадр ${f}`);
  }
});

test("каждый тип: рисунок детерминирован, кипит от рисунка к рисунку и влезает в свой спрайт", () => {
  for (const type of CEL_FX_TYPES) {
    const s = { type, seed: 4 };
    const n = fxSchedule(s).length;
    const f = FX_FRAME[type];
    let prev = "";
    for (let d = 0; d < n; d++) {
      const a = JSON.stringify(fxDrawing(s, d, n));
      assert.equal(a, JSON.stringify(fxDrawing(s, d, n)), `${type} ${d}: тот же рисунок`);
      assert.notEqual(a, prev, `${type} ${d}: рисунок сменился`);
      prev = a;
      if (f.screen) continue;
      const [x0, y0, x1, y1] = drawingBounds(fxDrawing(s, d, n));
      if (!Number.isFinite(x0)) continue; // пустой последний рисунок допустим
      const hy = 1 / f.aspect + 0.02;
      assert.ok(x0 >= -1.02 && x1 <= 1.02 && y0 >= -hy && y1 <= hy, `${type} ${d}: вне спрайта [${[x0, y0, x1, y1].map((v) => v.toFixed(2))}]`);
    }
  }
});

test("плоские цвета и обводка: у ударной звезды, пыли и взрыва есть тёмная обводка; у шаров — тень и свет", () => {
  const dark = (c) => parseInt(c.slice(1, 3), 16) + parseInt(c.slice(3, 5), 16) + parseInt(c.slice(5, 7), 16) < 200;
  for (const type of ["impact", "dust", "explosion"]) {
    const dr = fxDrawing({ type }, 3, fxSchedule({ type }).length);
    assert.ok(dr.layers.some((l) => l.ink && l.inkW > 0 && dark(l.ink)), `${type}: обводка`);
  }
  const fire = fxDrawing({ type: "explosion" }, 4, 16);
  assert.ok(fire.layers.some((l) => l.kind === "blobs" && l.shade && l.light), "огненные шары с cel-тенью");
});

test("взрыв: вспышка → инверсный кадр → огонь растёт → дым темнее и выше", () => {
  const n = 16;
  const lum = (c) => parseInt(c.slice(1, 3), 16) + parseInt(c.slice(3, 5), 16) + parseInt(c.slice(5, 7), 16);
  const d0 = fxDrawing({ type: "explosion" }, 0, n), d1 = fxDrawing({ type: "explosion" }, 1, n);
  assert.ok(lum(d0.layers[0].fill) > 600, "вспышка светлая");
  assert.ok(lum(d1.layers[0].fill) < 150, "инверсный кадр тёмный");
  const size = (d) => drawingBounds(fxDrawing({ type: "explosion" }, d, n));
  assert.ok(size(5)[2] - size(5)[0] > size(2)[2] - size(2)[0], "огонь растёт");
  const sm = smokeFrom(n);
  const smoke = fxDrawing({ type: "explosion" }, sm + 2, n).layers[0];
  assert.ok(lum(smoke.fill) < lum(fxDrawing({ type: "explosion" }, 4, n).layers[2].fill), "дым темнее огня");
  const cy = (d) => {
    const b = fxDrawing({ type: "explosion" }, d, n).layers[0].blobs;
    return b.reduce((s, x) => s + x.y, 0) / b.length;
  };
  assert.ok(cy(n - 2) > cy(sm), "дым поднимается");
});

test("фокус-линии: центр идёт за точкой; на последних рисунках линий меньше", () => {
  const s = { type: "speedlines", mode: "radial", seed: 2 };
  const a = fxDrawing(s, 0, 8, { aspect: 9 / 16, center: [0.3, 0.2] });
  const tips = a.layers[0].polys.map((p) => p[0]);
  const mx = tips.reduce((s, p) => s + p[0], 0) / tips.length;
  assert.ok(Math.abs(mx - 0.3) < 0.15, `острия вокруг центра (${mx.toFixed(2)})`);
  assert.ok(fxDrawing(s, 7, 8).layers[0].polys.length < a.layers[0].polys.length);
});

test("autoFx: приземление → пыль, удар → звезда + фокус-линии, рывок → полосы; поля из настроек", () => {
  const fx = autoFx({ land: { scale: 2 }, hit: true, dash: true }, {
    lands: [{ char: "hero", t: 1.6, pos: [0, 0, 0], height: 1.7 }],
    hits: [{ t: 2.5, char: "hero", bone: "spine_03", size: 0.5 }],
    dashes: [{ t: 3, char: "hero", dir: [-1, 0] }],
  });
  assert.deepEqual(fx.map((f) => `${f.type}${f.mode ? ":" + f.mode : ""}@${f.t}`), ["dust@1.6", "impact@2.5", "speedlines:radial@2.5", "speedlines:parallel@3"]);
  assert.equal(fx[0].scale, 2);
  assert.ok(fx.every((f) => f.source === "auto"));
  assert.equal(fx[1].bone, "spine_03");
  assert.deepEqual(autoFx(false, { lands: [{ char: "a", t: 1, pos: [0, 0, 0] }] }), []);
});

test("приземления по высоте корня: два прыжка — два касания, стояние на полу — ничего", () => {
  const keys = [{ t: 0, position: [0, 0, 0] }, { t: 2, position: [0, 0, 0] }];
  const y = (t) => (t > 0.5 && t < 0.9 ? 0.4 * Math.sin(((t - 0.5) / 0.4) * Math.PI) : t > 1.3 && t < 1.6 ? 0.3 * Math.sin(((t - 1.3) / 0.3) * Math.PI) : 0);
  const lands = landingsFromMove(keys, y, FPS);
  assert.equal(lands.length, 2);
  assert.ok(Math.abs(lands[0] - 0.9) < 0.05 && Math.abs(lands[1] - 1.6) < 0.05, JSON.stringify(lands));
  assert.deepEqual(landingsFromMove(keys, () => 0, FPS), []);
});

test("линия действия: прямая вертикаль — «деревянная» I; дуга — C; волна — S; наклон снижает жёсткость", () => {
  const I = measureLine([[0, 0], [0, 0.3], [0, 0.6], [0, 1]]);
  assert.equal(I.shape, "I");
  assert.ok(I.stiffness > 0.95, `прямая вертикаль жёсткая: ${I.stiffness}`);
  const C = measureLine([[0, 0], [-0.1, 0.3], [-0.12, 0.6], [0, 1]]);
  assert.equal(C.shape, "C");
  assert.ok(C.stiffness < 0.2 && C.signed > 0, JSON.stringify(C));
  const S = measureLine([[0, 0], [-0.08, 0.25], [0, 0.5], [0.08, 0.75], [0, 1]]);
  assert.equal(S.shape, "S");
  const tilt = measureLine([[0, 0], [0.25, 0.43], [0.5, 0.87]]);
  assert.equal(tilt.shape, "I");
  assert.ok(Math.abs(tilt.tilt - 30) < 1 && tilt.stiffness < I.stiffness);
});

test("усиление: прямая гнётся сильнее изогнутой, в сторону намеченной дуги (или наклона); 0 — не гнуть", () => {
  const I = measureLine([[0, 0], [0, 0.5], [0, 1]]);
  const C = measureLine([[0, 0], [-0.1, 0.5], [0, 1]]);
  assert.equal(pushAngle(I, 0), 0);
  assert.ok(Math.abs(pushAngle(I, 1)) > Math.abs(pushAngle(C, 1)));
  assert.ok(pushAngle(C, 1) > 0, "в сторону дуги");
  const mirror = measureLine([[0, 0], [0.1, 0.5], [0, 1]]);
  assert.ok(pushAngle(mirror, 1) < 0);
  assert.ok(pushAngle(I, 1, { dir: -1 }) < 0, "dir перекрывает");
  assert.ok(Math.abs(pushAngle(I, 0.5, { maxDeg: 20 })) <= 10 + 1e-9);
});

test("ключевые позы: вес 1 в холде, плавный край, 0 вдали; auto — окна poses героя", () => {
  const k = { t: 1, hold: 0.2 };
  assert.equal(keyWeight(1.05, k), 1);
  assert.ok(keyWeight(1.15, k, 0.12) > 0 && keyWeight(1.15, k, 0.12) < 1);
  assert.equal(keyWeight(1.5, k), 0);
  const ks = loaKeys({ keys: [{ t: 3 }, { t: 4, char: "other" }], auto: true }, "hero", [{ start: 1, end: 1.4 }]);
  assert.deepEqual(ks.map((x) => x.t), [3, 1.2]);
});

test("герои на ключах позы: lean/tilt ключевых поз × (1 + exaggeration), прочие ключи не трогаются", () => {
  const pose = [{ t: 0, lean: 10, tilt: 4 }, { t: 1, lean: 20, armR: "up" }, { t: 2, lean: 5 }];
  const out = exaggeratePoseKeys(pose, { exaggeration: 0.5, keys: [{ t: 1, hold: 0.1 }] }, "hero");
  assert.deepEqual(out.map((k) => k.lean), [10, 30, 5]);
  assert.equal(out[1].armR, "up");
  assert.deepEqual(exaggeratePoseKeys(pose, { exaggeration: 0 }, "hero"), pose);
});
