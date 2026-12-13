// Ключи «скорость + влияние» (temporal.ts), ровная скорость по пути (motionpath.ts), умное растяжение (responsive.ts),
// пины (pins.ts) и ручки шаблонов (templates/controls.ts). `node --test node/motion-keyframes.test.mjs` (в `npm run
// test:motion`). Движок собирается esbuild из frontend/src/motion — тот же код, что у превью и компоновщика.
// Формулы from_temporal / temporal сверяются с storytold/craft-libs crates/ease (MIT).
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { build } from "esbuild";
import { createCanvas, GlobalFonts } from "@napi-rs/canvas";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
let tmp;
let E;

before(async () => {
  GlobalFonts.registerFromPath(join(ROOT, "vendor", "fonts", "Montserrat-ExtraBold.ttf"), "Montserrat");
  tmp = mkdtempSync(join(tmpdir(), "vvf-keyframes-"));
  const out = join(tmp, "engine.mjs");
  await build({ entryPoints: [join(ROOT, "frontend", "src", "motion", "index.ts")], bundle: true, platform: "node", format: "esm", outfile: out, logLevel: "warning" });
  E = await import(pathToFileURL(out).href);
});

after(() => {
  if (tmp) rmSync(tmp, { recursive: true, force: true });
});

const near = (a, b, eps = 1e-6) => assert.ok(Math.abs(a - b) <= eps, `${a} ≉ ${b} (±${eps})`);
const REF = { w: 1080, h: 1920 };

/* ---------- скорость и влияние ---------- */

test("from_temporal: ручки (i0, s0·i0) и (1 − i1, 1 − s1·i1), обратно — те же стороны", () => {
  const b = E.temporalBezier({ speed: 0, influence: 1 / 3 }, { speed: 0, influence: 1 / 3 });
  near(b[0], 1 / 3);
  near(b[1], 0);
  near(b[2], 2 / 3);
  near(b[3], 1);
  const c = E.temporalBezier({ speed: 2, influence: 0.25 }, { speed: 0.5, influence: 0.8 });
  assert.deepEqual(c.map((v) => Math.round(v * 1e6) / 1e6), [0.25, 0.5, 0.2, 0.6]);
  const [o, i] = E.bezierSides(...c);
  near(o.speed, 2);
  near(o.influence, 0.25);
  near(i.speed, 0.5);
  near(i.influence, 0.8);
  // Влияние зажато в 0.001..1, y — в ±10 (как MIN_INFLUENCE и MAX_EASE_Y у craft-ease).
  const d = E.temporalBezier({ speed: 500, influence: 5 }, { speed: 0, influence: 0 });
  near(d[0], 1);
  near(d[1], 10);
  near(d[2], 1 - 0.001);
});

test("старые ключи без easeIn/easeOut считаются как раньше (ease точки)", () => {
  const pts = [{ t: 0, v: 0, ease: "outCubic" }, { t: 2, v: 10 }];
  for (const t of [0.1, 0.5, 1, 1.7]) near(E.interpolateKeys(pts, t, 0), 10 * E.ease("outCubic", t / 2), 1e-12);
  const def = [{ t: 0, v: 0 }, { t: 1, v: 1 }];
  near(E.interpolateKeys(def, 0.3, 0), E.ease("inOutCubic", 0.3), 1e-12);
});

test("Easy Ease с обеих сторон = bezier(1/3, 0, 2/3, 1); недостающая сторона берётся из ease", () => {
  const side = { speed: 0, influence: 1 / 3 };
  const pts = [{ t: 0, v: 0, easeOut: side }, { t: 1, v: 1, easeIn: side }];
  const ref = E.cubicBezier(1 / 3, 0, 2 / 3, 1);
  for (const t of [0.1, 0.33, 0.5, 0.8]) near(E.interpolateKeys(pts, t, 0), ref(t), 1e-9);
  // Только выход задан, ease linear → вход линейная сторона (скорость 1, влияние 1/6).
  const half = [{ t: 0, v: 0, ease: "linear", easeOut: { speed: 0, influence: 0.5 } }, { t: 1, v: 1 }];
  const ref2 = E.cubicBezier(0.5, 0, 1 - 1 / 6, 1 - 1 / 6);
  near(E.interpolateKeys(half, 0.4, 0), ref2(0.4), 1e-9);
  // step держит значение и с ручками.
  const step = [{ t: 0, v: 0, ease: "step", easeOut: side }, { t: 1, v: 1 }];
  assert.equal(E.interpolateKeys(step, 0.9, 0), 0);
});

test("скорость у ключа = speed × (Δv / Δt): график скорости видит заданную скорость", () => {
  const pts = [{ t: 0, v: 0, easeOut: { speed: 2, influence: 0.3 } }, { t: 2, v: 100, easeIn: { speed: 0, influence: 0.5 } }];
  // Средняя скорость 50 ед/с; на выходе — вдвое больше, на входе — ноль.
  near(E.keysSpeed(pts, 0, "right"), 100, 1.5);
  near(E.keysSpeed(pts, 2, "left"), 0, 1.5);
});

test("sidesOfEase: пресеты в стороны (linear — средняя, inOutCubic — из покоя, outCubic — 3 и 0)", () => {
  const [lo, li] = E.sidesOfEase("linear");
  near(lo.speed, 1);
  near(li.influence, 1 / 6);
  const [io, ii] = E.sidesOfEase("inOutCubic");
  near(io.speed, 0, 0.01);
  near(ii.speed, 0, 0.01);
  const [oo, oi] = E.sidesOfEase("outCubic");
  near(oo.speed, 3, 0.01);
  near(oi.speed, 0, 0.01);
  const [bo] = E.sidesOfEase("bezier(0.2,0.6,0.4,1)");
  near(bo.speed, 3);
  near(bo.influence, 0.2);
});

/* ---------- путь с ровной скоростью ---------- */

test("pathConstant: скорость по длине ломаной ровная, хотя у отрезков разное время", () => {
  // Отрезок 1 — 100 px за 1 с, отрезок 2 — 400 px за 0.2 с: без режима скорость скачет в 20 раз.
  const keys = {
    x: [{ t: 0, v: 0.1, ease: "linear" }, { t: 1, v: 0.1 + 100 / 1080, ease: "linear" }, { t: 1.2, v: 0.1 + 500 / 1080 }],
    y: [{ t: 0, v: 0.5 }],
  };
  const pos = (t) => E.constantPathPosition(keys, t, 0.5, 0.5, REF);
  const at = (t) => pos(t).x * 1080;
  near(at(0.6) - at(0), 250, 0.5); // половина времени — половина из 500 px
  near(at(0.3) - at(0), 125, 0.5);
  assert.equal(E.constantPathPosition(keys, 1.3, 0.5, 0.5, REF), null); // после конца — держится последняя точка
  // resolveLayer с pathConstant
  const layer = { id: "p", type: "shape", start: 0, end: 2, x: 0.5, y: 0.5, keys, pathConstant: true, props: { kind: "rect", w: 10, h: 10, fill: "#fff" } };
  near(E.resolveLayer(layer, 0.6, REF).x * 1080, 108 + 250, 0.5);
});

test("pathConstant по дуге: равные доли времени — равные дуги", () => {
  const keys = { x: [{ t: 0, v: 0.2, ease: "linear", bend: 0.5 }, { t: 1, v: 0.8 }], y: [{ t: 0, v: 0.5 }, { t: 1, v: 0.5 }] };
  const p = (t) => {
    const q = E.constantPathPosition(keys, t, 0.5, 0.5, REF);
    return { x: q.x * 1080, y: q.y * 1920 };
  };
  const d = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
  const a = d(p(0), p(0.25));
  const b = d(p(0.5), p(0.75));
  near(a, b, a * 0.02);
});

test("smoothPathThrough: ручки — 1/6 линии между соседями (MotionPath::through)", () => {
  const keys = { x: [{ t: 0, v: 0.1 }, { t: 1, v: 0.5 }, { t: 2, v: 0.9 }], y: [{ t: 0, v: 0.5, ease: "linear" }, { t: 1, v: 0.2, ease: "linear" }, { t: 2, v: 0.5 }] };
  const out = E.smoothPathThrough(keys, 0.5, 0.5);
  assert.deepEqual(out.x[0].handles, [Number((0.4 / 6).toFixed(4)), Number((-0.3 / 6).toFixed(4)), Number((-0.8 / 6).toFixed(4)), -0]);
  assert.equal(out.x[2].handles, undefined);
});

/* ---------- умное растяжение ---------- */

test("responsive: вход и уход держат время, середина тянется; обратное — точное", () => {
  const L = { start: 10, end: 20, responsive: { intro: 1, outro: 2, base: 5 } };
  near(E.keyTime(L, 0.5), 0.5);
  near(E.keyTime(L, 9), 4); // за 1 с до конца — за 1 с до конца base
  near(E.keyTime(L, 1 + 3.5), 1 + 1); // середина 7 с → 2 с
  for (const t of [0.2, 3, 8.7]) near(E.layerTimeOfKey(L, E.keyTime(L, t)), t, 1e-9);
  // Та же длина — время как есть.
  near(E.keyTime({ start: 0, end: 5, responsive: { intro: 1, outro: 1, base: 5 } }, 3.3), 3.3);
  // Слой короче intro + outro — обе части сжимаются.
  near(E.keyTime({ start: 0, end: 1.5, responsive: { intro: 1, outro: 2, base: 5 } }, 0.25), 0.5);
});

test("бегущая строка растянута вдвое: доезжает до нового конца (ключ на base → end)", () => {
  const built = E.buildTemplate("news-ticker", {}, 0);
  const ticker = built.layers.find((l) => l.template?.uid === "ticker");
  assert.ok(ticker.responsive, "у бегущего текста есть responsive");
  const last = ticker.keys.x[ticker.keys.x.length - 1];
  const stretched = { ...ticker, end: ticker.end * 2 };
  near(E.resolveLayer(stretched, stretched.end - 1e-3, REF).x, last.v, 1e-3);
  // Без умного растяжения строка доезжала бы к старому концу и стояла.
  const plain = { ...stretched, responsive: null };
  near(E.resolveLayer(plain, ticker.end + 1, REF).x, last.v, 1e-9);
  assert.ok(E.resolveLayer(stretched, ticker.end + 1, REF).x > last.v + 0.05);
});

/* ---------- пины ---------- */

test("пины: плашка всеми краями растёт с текстом, подпись нижним краем едет вниз", () => {
  const text = { id: "t", type: "text", start: 0, end: 3, x: 0.5, y: 0.5, props: { text: "x" } };
  const box = { id: "b", type: "shape", start: 0, end: 3, x: 0.1, y: 0.1, pin: { to: "t", pad: [10, 20, 30, 40] }, props: { kind: "rect", w: 50, h: 50 } };
  const sub = { id: "s", type: "text", start: 0, end: 3, x: 0.5, y: 0.9, pin: { to: "t", edges: ["bottom"], pad: [0, 0, 0, 100] }, props: { text: "y" }, keys: { y: [{ t: 0, v: 0.9 }, { t: 1, v: 0.95 }] } };
  const sizes = { t: { w: 400, h: 200 }, s: { w: 100, h: 50 } };
  const out = E.resolvePins([text, box, sub], (l) => sizes[l.id] ?? null, REF);
  const b = out[1];
  near(b.props.w, 400 + 10 + 30, 0.1);
  near(b.props.h, 200 + 20 + 40, 0.1);
  near(b.x * 1080, 540 + (30 - 10) / 2, 0.1);
  near(b.y * 1920, 960 + (40 - 20) / 2, 0.1);
  const s = out[2];
  // низ подписи = низ текста + 100 → центр = 960 + 100 + 100 − 25
  near(s.y * 1920, 960 + 100 + 100 - 25, 0.2);
  // свои ключи y сдвинуты на ту же величину
  near(s.keys.y[1].v - s.keys.y[0].v, 0.05, 1e-6);
  near(s.keys.y[0].v, s.y, 1e-6);
  // без пинов — тот же массив
  const plain = [text];
  assert.equal(E.resolvePins(plain, () => null, REF), plain);
});

test("пин по роли шаблона: id поменялся при вставке — плашка находит текст по template.uid", () => {
  const tpl = { id: "x", inst: "t_1" };
  const text = { id: "new1", type: "text", start: 0, end: 1, x: 0.5, y: 0.5, template: { ...tpl, uid: "quote" }, props: { text: "a" } };
  const card = { id: "new2", type: "shape", start: 0, end: 1, template: { ...tpl, uid: "card" }, pin: { to: "quote", pad: [0, 0, 0, 0] }, props: { kind: "rect", w: 1, h: 1 } };
  const out = E.resolvePins([text, card], (l) => (l.id === "new1" ? { w: 300, h: 100 } : null), REF);
  near(out[1].props.w, 300, 0.1);
});

test("цитата: карточка выше при длинном тексте (пины на настоящем измерении текста)", () => {
  const env = { width: 1080, height: 1920, getImage: () => null, createCanvas: (a, b) => createCanvas(a, b), defaultFont: "Montserrat" };
  const ctx = createCanvas(10, 10).getContext("2d");
  const card = (text) => {
    const built = E.buildTemplate("quote-card", { text }, 0);
    const pinned = E.pinnedLayers(ctx, built.layers, env);
    return pinned.find((l) => l.template.uid === "card");
  };
  const short = card("Коротко");
  const long = card("Очень длинная цитата, которая точно займёт три или четыре строки в карточке, а не одну");
  assert.ok(long.props.h > short.props.h + 120, `${long.props.h} vs ${short.props.h}`);
});

/* ---------- ручки шаблонов ---------- */

test("ручки: роли, экземпляр, пути с массивами, видимость по маске spark*", () => {
  const built = E.buildTemplate("title-pop", { text: "ПРИВЕТ" }, 1);
  const inst = built.layers[0].template.inst;
  assert.ok(built.layers.every((l) => l.template.inst === inst && l.template.id === "title-pop"));
  const tpl = E.getTemplate("title-pop");
  const ctl = (id) => tpl.controls.find((c) => c.id === id);
  assert.equal(E.controlValue(built.layers, inst, ctl("text")), "ПРИВЕТ");
  let layers = E.setControl(built.layers, inst, ctl("text"), "ПОКА");
  layers = E.setControl(layers, inst, ctl("size"), 999); // зажато в max
  layers = E.setControl(layers, inst, ctl("sparkles"), false);
  assert.equal(layers[0].props.text, "ПОКА");
  assert.equal(layers[0].props.size, 220);
  assert.equal(layers.filter((l) => l.template.uid.startsWith("spark")).every((l) => l.hidden), true);
  assert.equal(E.controlValue(layers, inst, ctl("sparkles")), false);
  // Плохой цвет — без изменений.
  assert.equal(E.setControl(layers, inst, ctl("color"), "красный"), layers);
  // Путь с индексом массива (градиент кнопки) и also.
  const sub = E.buildTemplate("subscribe", {}, 0);
  const sInst = sub.layers[0].template.inst;
  const color = E.getTemplate("subscribe").controls.find((c) => c.id === "color");
  const next = E.setControl(sub.layers, sInst, color, "#00AA55");
  assert.equal(next[0].props.bg.color, "#00AA55");
  assert.equal(next[0].props.bg.gradient[0], "#00AA55");
  assert.equal(next[0].props.bg.gradient[1], "#FF5A3C");
  assert.equal(next[0].shadow.color, "#00AA55");
  assert.equal(sub.layers[0].props.bg.color, "#FF1F4B", "исходные слои не изменились");
  assert.deepEqual(next[0].responsive, { intro: 1.4, outro: 0.3, base: 3.5 });
});

test("шаблоны с ручками: у каждой ручки есть слой её роли (4 шаблона)", () => {
  const withControls = E.TEMPLATES.filter((t) => t.controls?.length);
  assert.ok(withControls.length >= 4, `${withControls.length}`);
  for (const t of withControls) {
    const built = E.buildTemplate(t.id, {}, 0);
    const inst = built.layers[0].template.inst;
    for (const c of t.controls) {
      for (const b of [{ layer: c.layer, param: c.param }, ...(c.also ?? [])]) {
        assert.ok(built.layers.some((l) => E.roleMatches(l.template?.uid, b.layer)), `${t.id}.${c.id}: нет роли ${b.layer}`);
      }
      assert.notEqual(E.controlValue(built.layers, inst, c), undefined, `${t.id}.${c.id}: значение не читается`);
    }
  }
});
