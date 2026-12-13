/**
 * Зацикленные рисованные эффекты (src/anim/celfx_fire.ts: fire, smoke_column), свет эффектов в 3D-сцене
 * (src/anim/celfx_light.ts: фазы взрыва, мерцание огня на двойках) и «плёнка» постобработки (src/post_vhs.ts).
 *
 *   node --test node/scene3d/celfx_fire.test.mjs
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { FX_FRAME, drawingBounds, fxDrawing, fxDrawingAt, fxFrames, fxSchedule } from "./src/anim/celfx_shapes.ts";
import { clumpPlan, curlTongue, loopStep } from "./src/anim/celfx_fire.ts";
import { fxLightAt, fxLightOpts } from "./src/anim/celfx_light.ts";
import { LOOK_PRESETS, resolveLook } from "./src/post_vhs.ts";

const FPS = 30;
const inSprite = (type, dr) => {
  const [x0, y0, x1, y1] = drawingBounds(dr);
  const hy = 1 / FX_FRAME[type].aspect + 0.02;
  return { ok: x0 >= -1.02 && x1 <= 1.02 && y0 >= -hy && y1 <= hy, box: [x0, y0, x1, y1].map((v) => v.toFixed(2)).join(", ") };
};

test("огонь: шаги на двойках и тройках вперемешку с холдами; рисунок меняется только на границе шага, цикл по кругу", () => {
  const s = { type: "fire", t: 1, seed: 11 };
  const lens = [];
  for (let step = 0, f = 0; step < 60; step++) {
    const st = loopStep(s, f);
    assert.equal(st.step, step);
    lens.push(st.len);
    f += st.len;
  }
  assert.ok(lens.includes(2) && lens.includes(3), "и на двойках, и на тройках");
  assert.ok(lens.some((k) => k > 3), "холд");
  assert.ok(lens.every((k) => k >= 2), "не каждый кадр");
  assert.deepEqual(new Set(Array.from({ length: 30 }, (_, i) => loopStep({ ...s, on: 3 }, i * 3).len)), new Set([3]));
  let prev = null;
  for (let f = 0; f < 120; f++) {
    const st = fxDrawingAt(s, 1 + f / FPS, FPS);
    assert.equal(st.d, st.step % FX_FRAME.fire.drawings, "номер рисунка — шаг по кругу");
    if (prev && prev.step === st.step) assert.equal(st.d, prev.d);
    prev = st;
  }
  assert.equal(fxSchedule(s).length, 0, "у зацикленных нет конечного расписания");
  assert.equal(fxFrames(s), 0);
});

test("огонь: разгорается за grow, без duration горит до конца сцены, с duration — гаснет за fade и пропадает", () => {
  const s = { type: "fire", t: 0, grow: 0.5 };
  assert.equal(fxDrawingAt(s, -0.1, FPS), null);
  const a = fxDrawingAt(s, 0.05, FPS), b = fxDrawingAt(s, 0.3, FPS), c = fxDrawingAt(s, 2, FPS);
  assert.ok(a.life < b.life && b.life < c.life && c.life === 1, `жизнь ${a.life} < ${b.life} < ${c.life}`);
  assert.ok(fxDrawingAt(s, 999, FPS), "горит до конца сцены");
  const d = { ...s, duration: 3, fade: 1 };
  assert.ok(fxDrawingAt(d, 2.6, FPS).life < 1, "гаснет к концу");
  assert.equal(fxDrawingAt(d, 3.01, FPS), null);
  // Жизнь — на начале шага: в холде рисунок (и его размер) не меняется.
  for (let f = 0; f < 30; f++) {
    const x = fxDrawingAt(s, f / FPS, FPS), y = fxDrawingAt(s, (f + 1) / FPS, FPS);
    if (x.step === y.step) assert.equal(x.life, y.life);
  }
});

test("огонь: плоские слои (кайма, тело, подбой, ядро) с тёмной обводкой, влезает в спрайт, кипит от рисунка к рисунку", () => {
  const s = { type: "fire", seed: 11 };
  const n = FX_FRAME.fire.drawings;
  const dark = (c) => parseInt(c.slice(1, 3), 16) + parseInt(c.slice(3, 5), 16) + parseInt(c.slice(5, 7), 16) < 200;
  let prev = "";
  for (const life of [0.2, 0.6, 1]) {
    for (let d = 0; d < n; d++) {
      const dr = fxDrawing(s, d, n, { life });
      const js = JSON.stringify(dr);
      assert.equal(js, JSON.stringify(fxDrawing(s, d, n, { life })), "детерминирован");
      assert.notEqual(js, prev, "кипит");
      prev = js;
      const b = inSprite("fire", dr);
      assert.ok(b.ok, `life ${life} d ${d}: вне спрайта [${b.box}]`);
    }
  }
  const dr = fxDrawing(s, 0, n, { life: 1 });
  assert.ok(dr.layers.every((l) => l.kind === "poly"), "плоские многоугольники");
  assert.ok(dark(dr.layers[0].ink) && dr.layers[0].inkW > 0, "тёмная обводка силуэта");
  assert.ok(new Set(dr.layers.map((l) => l.fill)).size >= 3, "2–3 цвета + ядро");
  const top = (life) => drawingBounds({ layers: fxDrawing(s, 0, n, { life }).layers.slice(0, 1) })[3];
  assert.ok(top(0.2) < top(1) - 0.3, "маленький огонь ниже");
  const embers = (life) => fxDrawing(s, 0, n, { life }).layers.at(-1).polys.length;
  assert.ok(embers(1) > embers(0.3), "угольков больше у разгоревшегося");
  // Цвета — из colors эффекта.
  assert.equal(fxDrawing({ ...s, colors: { fill: "#3fa0ff" } }, 0, n).layers[1].fill, "#3fa0ff");
});

test("огонь кустами: 1..6 кустов, нижние — с промежутками фона, верхние — выше и мельче; план один во всех рисунках", () => {
  for (let k = 1; k <= 6; k++) {
    const plan = clumpPlan({ type: "fire", seed: 3, clumps: k });
    assert.equal(plan.length, k);
    const ground = plan.filter((c) => c.tier === 0).sort((a, b) => a.x - b.x);
    for (let i = 1; i < ground.length; i++) {
      const gap = ground[i].x - ground[i].s - (ground[i - 1].x + ground[i - 1].s);
      assert.ok(gap > 0.05, `${k} кустов: промежуток ${gap.toFixed(3)}`);
    }
    for (const c of plan.filter((q) => q.tier === 1)) {
      assert.ok(c.y > ground[0].y + 0.8 && c.s < Math.max(...ground.map((g) => g.s)), "верхний ярус выше и мельче");
    }
    assert.ok(plan.every((c) => Math.abs(c.x) + c.s < 1), "кусты в спрайте");
  }
  assert.equal(clumpPlan({ type: "fire" }).length, 4, "по умолчанию 4");
  assert.equal(clumpPlan({ type: "fire", density: 0.5 }).length, 2);
  assert.equal(clumpPlan({ type: "fire", clumps: 99 }).length, 6);
  // Кусты на месте от рисунка к рисунку: рисунки разные, а план тот же (план не зависит от номера рисунка).
  assert.deepEqual(clumpPlan({ type: "fire", seed: 3 }), clumpPlan({ type: "fire", seed: 3 }));
  const s = { type: "fire", seed: 3, clumps: 5 };
  const n = FX_FRAME.fire.drawings;
  const dr = fxDrawing(s, 2, n, { life: 1 });
  assert.ok(dr.layers[0].inkW > 0 && dr.layers[0].inkW < 0.02, "обводка тонкая");
  const fills = dr.layers.slice(0, 4).map((l) => l.fill);
  const rgb = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));
  const [rim, body, red, core] = fills.map(rgb);
  assert.ok(core[2] > body[2] && body[1] > rim[1] && rim[1] > red[1], "ядро светлее тела, тело желтее каймы, подбой красный");
});

test("язык с завитком: конец закручен спиралью (поворот больше π), внутри витка — фон", () => {
  const turn = 1.9 * Math.PI;
  const p = curlTongue(0, 0, 1, 0.2, 0, -1, turn, 0);
  const m = p.length / 2;
  const mid = p.slice(0, m).map((q, i) => [(q[0] + p[p.length - 1 - i][0]) / 2, (q[1] + p[p.length - 1 - i][1]) / 2]);
  // Поворот средней линии на завитке (последние 60 %) — больше полутора π: спираль, а не крючок.
  let wind = 0;
  for (let i = Math.round(m * 0.4) + 1; i < m - 1; i++) {
    const a0 = Math.atan2(mid[i][1] - mid[i - 1][1], mid[i][0] - mid[i - 1][0]), a1 = Math.atan2(mid[i + 1][1] - mid[i][1], mid[i + 1][0] - mid[i][0]);
    wind += Math.atan2(Math.sin(a1 - a0), Math.cos(a1 - a0));
  }
  assert.ok(wind < -1.4 * Math.PI, `поворот ${(wind / Math.PI).toFixed(2)}π (по часовой)`);
  const top = Math.max(...p.map((q) => q[1]));
  assert.ok(top > 0.7 && top < 1.2, `высота ${top.toFixed(2)}`);
  // Центр витка (среднее точек завитка средней линии) не внутри многоугольника: «дырка» спирали.
  const curl = mid.slice(Math.round(m * 0.6));
  const c = [curl.reduce((s, q) => s + q[0], 0) / curl.length, curl.reduce((s, q) => s + q[1], 0) / curl.length];
  let inside = false;
  for (let i = 0, j = p.length - 1; i < p.length; j = i++) {
    if ((p[i][1] > c[1]) !== (p[j][1] > c[1]) && c[0] < ((p[j][0] - p[i][0]) * (c[1] - p[i][1])) / (p[j][1] - p[i][1]) + p[i][0]) inside = !inside;
  }
  assert.equal(inside, false, "внутри витка фон");
});

test("столб дыма: клубы растут кверху, сносятся ветром, нижние тёплые (свет снизу), рисунок детерминирован", () => {
  const n = FX_FRAME.smoke_column.drawings;
  const s = { type: "smoke_column", dir: [0.6, 1], seed: 2 };
  for (let d = 0; d < n; d++) {
    const b = inSprite("smoke_column", fxDrawing(s, d, n));
    assert.ok(b.ok, `d ${d}: вне спрайта [${b.box}]`);
  }
  const [upper, lower] = fxDrawing(s, 3, n).layers;
  assert.ok(lower.lightDir[1] < 0 && upper.lightDir[1] > 0, "нижние — свет снизу (огонь)");
  const all = [...upper.blobs, ...lower.blobs].sort((a, b) => a.y - b.y);
  const mean = (a, k) => a.reduce((x, b) => x + b[k], 0) / a.length;
  assert.ok(mean(all.slice(-3), "x") > mean(all.slice(0, 3), "x"), "ветер сносит вправо");
  assert.ok(Math.max(...all.map((b) => b.r)) > 2 * Math.min(...all.map((b) => b.r)), "клубы растут");
  assert.equal(JSON.stringify(fxDrawing(s, 0, n)), JSON.stringify(fxDrawing(s, 0, n)));
  assert.ok(fxDrawingAt({ ...s, t: 0 }, 50, FPS), "дым тоже идёт до конца сцены");
});

test("свет взрыва: вспышка (белая, ярче всего) → огонь (оранжевый) → дым (гаснет); до и после — нет", () => {
  const s = { type: "explosion", t: 1, scale: 5 };
  assert.equal(fxLightAt(s, 0.9, FPS), null);
  const at = (f) => fxLightAt(s, 1 + f / FPS, FPS);
  const flash = at(0), fire = at(8), smoke = at(fxFrames(s) - 2);
  assert.deepEqual([flash.phase, fire.phase, smoke.phase], ["flash", "fire", "smoke"]);
  const rgb = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));
  assert.ok(rgb(flash.color)[2] > 200, "вспышка белая");
  assert.ok(rgb(fire.color)[0] > 200 && rgb(fire.color)[2] < 100, "огонь оранжевый");
  assert.ok(flash.k > fire.k && fire.k > smoke.k, `${flash.k} > ${fire.k} > ${smoke.k}`);
  assert.equal(fxLightAt(s, 1 + fxFrames(s) / FPS + 0.01, FPS), null);
  assert.ok(fxLightOpts(s).intensity > fxLightOpts({ ...s, scale: 2 }).intensity, "больше взрыв — сильнее свет");
  assert.equal(fxLightAt({ ...s, light: { color: "#00ff00" } }, 1.2, FPS).color, "#00ff00", "свой цвет");
});

test("свет огня: мерцает на двойках (пара кадров — одна сила), гасит не больше flicker, растёт с огнём", () => {
  const s = { type: "fire", t: 0, grow: 0.4, seed: 7, light: { flicker: 0.4 } };
  const ks = Array.from({ length: 60 }, (_, f) => fxLightAt(s, 1 + f / FPS, FPS).k);
  for (let f = 0; f < 60; f += 2) assert.equal(ks[f], ks[f + 1], `кадры ${f}, ${f + 1}`);
  assert.ok(new Set(ks).size > 10, "мерцает");
  assert.ok(ks.every((k) => k >= 0.6 - 1e-9 && k <= 1 + 1e-9));
  assert.ok(fxLightAt(s, 0.02, FPS).k < 0.5, "разгорается");
  assert.equal(fxLightAt({ ...s, light: false }, 1, FPS), null, "light: false");
  assert.equal(fxLightOpts({ type: "dust" }), null, "у пыли света нет по умолчанию");
  assert.ok(fxLightOpts({ type: "dust", light: { color: "#ffeecc" } }), "но можно включить");
  const o = fxLightOpts({ type: "fire", scale: 3, light: { intensity: 50, radius: 9, halo: false, shadow: true } });
  assert.deepEqual([o.intensity, o.radius, o.halo, o.shadow], [50, 9, 0, true]);
  assert.equal(fxLightOpts({ type: "fire" }).halo, 1, "ореол по умолчанию");
  assert.equal(fxLightOpts({ type: "smoke_column" }), null, "дым не светит");
});

test("«плёнка»: vhs / camcorder, сила и поправки; неизвестный пресет — vhs; без look — ничего", () => {
  assert.equal(resolveLook(undefined), null);
  assert.equal(resolveLook(false), null);
  const v = resolveLook("vhs", 0.7);
  assert.equal(v.name, "vhs");
  assert.equal(v.strength, 0.7);
  assert.deepEqual(v.p, LOOK_PRESETS.vhs);
  const c = resolveLook({ preset: "camcorder", strength: 9, grain: 0.2 });
  assert.equal(c.strength, 1.5, "сила ограничена");
  assert.equal(c.p.grain, 0.2);
  assert.equal(c.p.scan, LOOK_PRESETS.camcorder.scan);
  assert.ok(LOOK_PRESETS.vhs.scan > LOOK_PRESETS.camcorder.scan && LOOK_PRESETS.vhs.chroma > LOOK_PRESETS.camcorder.chroma);
  assert.equal(resolveLook("betamax").name, "vhs");
});
