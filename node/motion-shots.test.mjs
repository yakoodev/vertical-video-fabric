// Камера по планам (ключи frameOn, frontend/src/motion/shots.ts), переходы push_through и shift (flow.ts),
// дрейф ассетов (loop drift, animate.ts). Идеи — bang-motion (MIT, docs/NOTICE-motion.md).
// `node --test node/motion-shots.test.mjs` (в `npm run test:motion`). Движок собирается esbuild во временную папку.
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { build } from "esbuild";
import { createCanvas, GlobalFonts, loadImage } from "@napi-rs/canvas";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const CLI = join(ROOT, "node", "motion-render.mjs");
const FONTS = join(ROOT, "vendor", "fonts");
let tmp;
let E;

before(async () => {
  tmp = mkdtempSync(join(tmpdir(), "vvf-shots-"));
  const out = join(tmp, "engine.mjs");
  await build({ entryPoints: [join(ROOT, "frontend", "src", "motion", "index.ts")], bundle: true, platform: "node", format: "esm", outfile: out, logLevel: "warning" });
  E = await import(pathToFileURL(out).href);
  for (const f of JSON.parse(readFileSync(join(FONTS, "fonts.json"), "utf8"))) GlobalFonts.registerFromPath(join(FONTS, f.file), f.family);
  if (!existsSync(CLI)) {
    const r = spawnSync("npm", ["run", "build:motion"], { cwd: ROOT, shell: true, encoding: "utf8" });
    assert.equal(r.status, 0, r.stderr);
  }
});

after(() => {
  if (tmp) rmSync(tmp, { recursive: true, force: true });
});

const near = (a, b, eps = 1e-6) => assert.ok(Math.abs(a - b) <= eps, `${a} ≉ ${b}`);
const env = (w, h) => ({ width: w, height: h, getImage: () => null, createCanvas: (a, b) => createCanvas(a, b) });

/* ---------- кривые ---------- */

test("синус и 4-я степень; имена GSAP — те же формулы (power2 — куб, power3 — 4-я степень)", () => {
  near(E.ease("inOutSine", 0.5), 0.5);
  near(E.ease("inOutSine", 0.25), (1 - Math.cos(Math.PI * 0.25)) / 2);
  near(E.ease("outQuart", 0.5), 0.9375);
  near(E.ease("inQuart", 0.5), 0.0625);
  near(E.ease("power3.out", 0.3), E.ease("outQuart", 0.3));
  near(E.ease("power2.in", 0.3), 0.027);
  near(E.ease("power2.inOut", 0.3), E.ease("inOutCubic", 0.3));
  near(E.ease("sine.inOut", 0.3), E.ease("inOutSine", 0.3));
  for (const n of ["inSine", "outSine", "inOutSine", "inQuart", "outQuart", "inOutQuart"]) assert.ok(E.EASING_NAMES.includes(n), n);
});

/* ---------- frame_on: доля кадра и край мира ---------- */

test("frameOnView: тесная сторона рамки — fill кадра, зум 1..4, центр зажат в мир", () => {
  const W = 1080;
  const H = 1920;
  // 270 px по ширине — четверть кадра; средний план (0.6) → зум 2.4, в центре.
  const v = E.frameOnView({ cx: 540, cy: 960, w: 270, h: 270 }, E.SHOT_FILL.medium, W, H);
  near(v.zoom, 2.4);
  near(v.x, 0.5);
  near(v.y, 0.5);
  // Тесная сторона — та, что ближе к краю кадра: высокая рамка 100×1200 → по высоте (1200/1920 = 0.625).
  near(E.frameOnView({ cx: 540, cy: 960, w: 100, h: 1200 }, 0.9, W, H).zoom, 0.9 / 0.625);
  // Крупнее кадра не отъезжаем (зум ≥ 1) и не мылим сильнее 4×.
  near(E.frameOnView({ cx: 540, cy: 960, w: 1080, h: 600 }, 0.35, W, H).zoom, 1);
  near(E.frameOnView({ cx: 540, cy: 960, w: 20, h: 20 }, 0.9, W, H).zoom, 4);
  // Рамка у левого верхнего угла: центр не уходит ближе 0.5/zoom к краю — край мира в кадр не попадает.
  const e = E.frameOnView({ cx: 60, cy: 80, w: 216, h: 216 }, 0.6, W, H);
  near(e.zoom, 3);
  near(e.x, 0.5 / 3);
  near(e.y, 0.5 / 3);
  const m = E.cameraMatrix([{ t: 0, zoom: e.zoom, x: e.x, y: e.y }], 0, W, H);
  // Мир [0, W] после камеры накрывает весь кадр [0, W] — пустого края нет.
  assert.ok(m.tx <= 1e-6 && m.tx + W * m.scale >= W - 1e-6, JSON.stringify(m));
  assert.ok(m.ty <= 1e-6 && m.ty + H * m.scale >= H - 1e-6, JSON.stringify(m));
  // Пресеты и своя доля.
  assert.deepEqual(E.SHOT_FILL, { wide: 0.35, medium: 0.6, close: 0.9, extreme_close: 1.4 });
  near(E.shotFill({ shot: "close" }), 0.9);
  near(E.shotFill({ fill: 0.7, shot: "close" }), 0.7);
  near(E.shotFill({}), 0.6);
  near(E.shotFill({ fill: 9 }), 2);
});

test("expandShots: смена плана power2.inOut, медленный наезд синусом ×1.06, у края — зажато", () => {
  const W = 1080;
  const H = 1920;
  const boxes = { a: { cx: 540, cy: 960, w: 270, h: 270 }, b: { cx: 1020, cy: 300, w: 216, h: 216 } };
  const boxOf = (id) => boxes[id] ?? null;
  const keys = [
    { t: 0, frameOn: "a", shot: "medium" },
    { t: 2, frameOn: "b", fill: 0.6, move: 0.8 },
  ];
  const { camera, spans } = E.expandShots(keys, boxOf, W, H, 5);
  // Первый план с начала клипа — камера уже на нём; второй — переезд 0.8 с.
  assert.deepEqual(spans.map((s) => [s.t, s.arrive, s.end]), [[0, 0, 2], [2, 2.8, 5]]);
  assert.deepEqual(camera.map((k) => k.t), [0, 2, 2.8, 5]);
  assert.equal(camera[0].ease, "inOutSine");
  assert.equal(camera[1].ease, "inOutCubic");
  assert.equal(camera[2].ease, "inOutSine");
  const za = 2.4;
  near(E.cameraView(camera, 0).zoom, za);
  // Медленный наезд: середина плана — +3 % (inOutSine(0.5) = 0.5), конец — ×1.06.
  near(E.cameraView(camera, 1).zoom, za * 1.03, 1e-9);
  near(E.cameraView(camera, 2).zoom, za * 1.06, 1e-9);
  // Середина переезда — половина пути (inOutCubic(0.5) = 0.5) от конца наезда A к плану B.
  const zb = 0.6 / (216 / 1080);
  near(E.cameraView(camera, 2.4).zoom, (za * 1.06 + zb) / 2, 1e-9);
  // План B у правого края: центр зажат, на прибытии и в конце наезда край мира не виден.
  for (const t of [2.8, 4, 5]) {
    const m = E.cameraMatrix(camera, t, W, H);
    assert.ok(m.tx <= 1e-6 && m.tx + W * m.scale >= W - 1e-6, `t=${t} ${JSON.stringify(m)}`);
    assert.ok(m.ty <= 1e-6 && m.ty + H * m.scale >= H - 1e-6, `t=${t} ${JSON.stringify(m)}`);
  }
  near(E.cameraView(camera, 2.8).x, 1 - 0.5 / zb);
  // Слоя нет — ключ остаётся обычным; без планов — ключи как были.
  const lost = E.expandShots([{ t: 1, frameOn: "nope", zoom: 1.3, x: 0.4, y: 0.5 }], boxOf, W, H, 5).camera;
  assert.deepEqual(lost, [{ t: 1, zoom: 1.3, x: 0.4, y: 0.5 }]);
  const plain = [{ t: 0, zoom: 1.2 }];
  assert.deepEqual(E.expandShots(plain, boxOf, W, H, 5).camera, plain);
  // Обычный ключ следом: камера идёт к нему сама (без ключа конца наезда).
  const mixed = E.expandShots([{ t: 0, frameOn: "a" }, { t: 3, zoom: 1 }], boxOf, W, H, 5).camera;
  assert.deepEqual(mixed.map((k) => k.t), [0, 3]);
});

/* ---------- в движке: превью и рендер одинаково ---------- */

const SQ = (x, extra = {}) => ({
  id: "sq", type: "shape", start: 0, end: 4, track: 2, x, y: 0.5, followCamera: true,
  props: { kind: "rect", w: 270, h: 270, fill: "#ff0000" }, in: null, out: null, ...extra,
});
const BG = { id: "bg", type: "shape", start: 0, end: 4, track: 1, x: 0.5, y: 0.5, followCamera: true, props: { kind: "rect", w: 1080, h: 1920, fill: "#00ff00" }, in: null, out: null };

function px(cv, fx, fy) {
  const d = cv.getContext("2d").getImageData(Math.min(cv.width - 1, Math.round(fx * cv.width)), Math.min(cv.height - 1, Math.round(fy * cv.height)), 1, 1).data;
  return [d[0], d[1], d[2]];
}
const isRed = ([r, g, b]) => r > 200 && g < 60 && b < 60;
const isGreen = ([r, g, b]) => g > 200 && r < 60 && b < 60;

test("resolveShots: план по рамке слоя (followCamera), край мира не виден, CLI = drawFrame", async () => {
  const W = 270;
  const H = 480;
  // Квадрат у левого края (x 0.1): крупный план 0.5 → зум 2, центр зажат в 0.25 — квадрат левее центра кадра.
  const comp = { width: W, height: H, fps: 30, duration: 4, layers: [BG, SQ(0.1)], camera: [{ t: 0, frameOn: "sq", fill: 0.5, push: 1 }] };
  const cv = createCanvas(W, H);
  const ctx = cv.getContext("2d");
  const r = E.resolveShots(comp, ctx, env(W, H));
  assert.notEqual(r, comp);
  near(E.cameraView(r.camera, 1).zoom, 2, 1e-6);
  near(E.cameraView(r.camera, 1).x, 0.25, 1e-6);
  // Кэш: та же композиция — те же массивы.
  assert.equal(E.resolveShots(comp, ctx, env(W, H)).camera, r.camera);
  // Без планов — та же композиция.
  const flat = { ...comp, camera: [{ t: 0, zoom: 1.5 }] };
  assert.equal(E.resolveShots(flat, ctx, env(W, H)), flat);
  ctx.fillStyle = "#000000";
  ctx.fillRect(0, 0, W, H);
  E.drawFrame(ctx, r, 1, env(W, H));
  // Квадрат (мир 0.1 → кадр 0.2) занимает половину ширины кадра: 0.2 ± 0.25 → по левому краю кадра.
  assert.ok(isRed(px(cv, 0.2, 0.5)), "квадрат на месте");
  assert.ok(isRed(px(cv, 0.01, 0.5)), "левый край — квадрат (до края мира)");
  assert.ok(isGreen(px(cv, 0.6, 0.5)), "справа — фон сцены");
  assert.ok(isGreen(px(cv, 0.6, 0.02)) && isGreen(px(cv, 0.6, 0.98)), "сверху и снизу — фон, не пустота");
  // Компоновщик рендера раскрывает планы тем же resolveShots — кадр тот же.
  writeFileSync(join(tmp, "s.json"), JSON.stringify(comp));
  writeFileSync(join(tmp, "s.assets.json"), "{}");
  const out = join(tmp, "s.png");
  const run = spawnSync(process.execPath, [CLI, "--comp", join(tmp, "s.json"), "--assets", join(tmp, "s.assets.json"), "--frame", "1", "--png", out, "--fonts-dir", FONTS], { encoding: "utf8", timeout: 120000 });
  assert.equal(run.status, 0, run.stderr);
  const a = createCanvas(W, H);
  const ac = a.getContext("2d");
  ac.fillStyle = "#000000";
  ac.fillRect(0, 0, W, H);
  ac.drawImage(await loadImage(readFileSync(out)), 0, 0);
  const da = ac.getImageData(0, 0, W, H).data;
  const db = ctx.getImageData(0, 0, W, H).data;
  let diff = 0;
  for (let i = 0; i < da.length; i += 4) {
    if (Math.abs(da[i] - db[i]) > 6 || Math.abs(da[i + 1] - db[i + 1]) > 6 || Math.abs(da[i + 2] - db[i + 2]) > 6) diff++;
  }
  assert.ok(diff / (W * H) < 0.01, `расхождение ${diff} px`);
});

test("textAfterArrival: тексты переезда входят после прибытия камеры, прочие — как были", () => {
  const W = 270;
  const H = 480;
  const t1 = { id: "t1", type: "text", start: 1.2, end: 4, x: 0.5, y: 0.3, props: { text: "ПРИЛЕТЕЛИ", size: 90 }, in: { type: "fade", duration: 0.3 }, out: null };
  const t0 = { id: "t0", type: "text", start: 0.2, end: 4, x: 0.5, y: 0.8, props: { text: "РАНЬШЕ", size: 90 }, in: null, out: null };
  const t2 = { id: "t2", type: "text", start: 2.5, end: 4, x: 0.5, y: 0.7, props: { text: "ПОЗЖЕ", size: 90 }, in: null, out: null };
  const comp = {
    width: W, height: H, fps: 30, duration: 4,
    layers: [BG, SQ(0.5, { start: 0 }), t0, t1, t2],
    camera: [{ t: 0, zoom: 1 }, { t: 1, frameOn: "sq", shot: "close", move: 0.8, textAfterArrival: true }],
  };
  const ctx = createCanvas(W, H).getContext("2d");
  const r = E.resolveShots(comp, ctx, env(W, H));
  const by = Object.fromEntries(r.layers.map((l) => [l.id, l]));
  near(by.t1.start, 1.8);
  assert.equal(by.t0, t0);
  assert.equal(by.t2, t2);
  assert.equal(by.t1.end, 4);
  // До прибытия текста нет, после — входит своим in.
  assert.equal(E.resolveLayer(by.t1, 1.6), null);
  assert.ok(E.resolveLayer(by.t1, 1.9).opacity < 1);
  // Без флага — тексты как были; явный texts — только они.
  const off = E.resolveShots({ ...comp, camera: [{ t: 1, frameOn: "sq", move: 0.8 }] }, ctx, env(W, H));
  assert.equal(off.layers.find((l) => l.id === "t1"), t1);
  const listed = E.resolveShots({ ...comp, camera: [{ t: 1, frameOn: "sq", move: 0.8, textAfterArrival: true, texts: ["t2"] }] }, ctx, env(W, H));
  assert.equal(listed.layers.find((l) => l.id === "t1"), t1);
  assert.equal(listed.layers.find((l) => l.id === "t2"), t2); // начинается после прибытия — не сдвигается
  // Короткий текст: после прибытия ему остаётся хотя бы 0.2 с.
  const short = { ...t1, id: "ts", start: 1.1, end: 1.5 };
  const sr = E.resolveShots({ ...comp, layers: [BG, SQ(0.5), short] }, ctx, env(W, H));
  near(sr.layers.find((l) => l.id === "ts").start, 1.3);
});

/* ---------- переходы push_through и shift ---------- */

const tr = (props, start, end) => ({ id: "tr", type: "transition", start, end, track: 0, x: 0.5, y: 0.5, props, in: null, out: null });

test("push_through: 1 → 1.5 power2.in за 0.5 с, склейка, 1.5 → 1 power3.out за 0.95 с", () => {
  const W = 1080;
  const H = 1920;
  const layer = tr({ kind: "push_through" }, 1, 2.45);
  const region = { cx: 540, cy: 960, w: 0, h: 0 };
  const at = (t) => E.flowState(layer, t, env(W, H), region);
  let s = at(1);
  near(s.a.s, 1);
  near(s.a.alpha, 1);
  assert.equal(s.b.alpha, 0);
  s = at(1.25); // половина разгона: 1 + 0.5 · 0.5³
  near(s.a.s, 1.0625, 1e-9);
  assert.equal(s.b.alpha, 0);
  s = at(1.4999);
  near(s.a.s, 1.5, 1e-3);
  s = at(1.5 + 0.475); // половина посадки: 1.5 − 0.5 · (1 − 0.5⁴)
  assert.equal(s.a.alpha, 0);
  near(s.b.alpha, 1);
  near(s.b.s, 1.03125, 1e-9);
  // Масштаб вокруг центра кадра: центр стоит.
  near(s.b.s * 540 + s.b.tx, 540, 1e-6);
  s = at(2.45);
  assert.ok(Math.abs(s.b.s - 1) < 1e-9 && Math.abs(s.b.tx) < 1e-6 && s.b.alpha === 1);
  // Другая длина — те же доли: 2.9 с, склейка на 1.0 с.
  const long = tr({ kind: "push_through" }, 0, 2.9);
  near(E.flowState(long, 0.5, env(W, H), region).a.s, 1.0625, 1e-9);
  near(E.flowState(long, 1.95, env(W, H), region).b.s, 1.03125, 1e-9);
  // Пролёт в элемент: A растёт вокруг рамки target.
  const off = E.flowState(layer, 1.25, env(W, H), { cx: 300, cy: 500, w: 100, h: 100 });
  near(off.a.s * 300 + off.a.tx, 300, 1e-6);
  near(off.a.s * 500 + off.a.ty, 500, 1e-6);
  assert.deepEqual(E.PUSH_THROUGH, { inSec: 0.5, outSec: 0.95, peak: 1.5 });
});

test("shift: A −d·q² за 0.28 с, B +d·(1−q)³ за 0.42 с, d 96/72 px при 1080, наплыв на стыке", () => {
  const W = 1080;
  const H = 1920;
  const region = { cx: 540, cy: 960, w: 0, h: 0 };
  const layer = tr({ kind: "shift" }, 0, 0.7);
  const at = (t, l = layer, w = W, h = H) => E.flowState(l, t, env(w, h), region);
  let s = at(0);
  near(s.a.tx, 0);
  near(s.a.alpha, 1);
  near(s.b.alpha, 0);
  s = at(0.14); // q = 0.5 → −96 · 0.25
  near(s.a.tx, -24, 1e-9);
  near(s.a.ty, 0);
  near(s.b.alpha, 0);
  s = at(0.28); // стык: A на −96, B на +96, наплыв посередине
  near(s.a.tx, -96, 1e-9);
  near(s.b.tx, 96, 1e-9);
  near(s.a.alpha, 0.5, 1e-9);
  near(s.b.alpha, 0.5, 1e-9);
  s = at(0.49); // q = 0.5 → 96 · 0.125
  near(s.b.tx, 12, 1e-9);
  near(s.a.alpha, 0);
  near(s.b.alpha, 1);
  s = at(0.7);
  near(s.b.tx, 0, 1e-9);
  near(s.b.s, 1);
  near(s.b.alpha, 1);
  // Вертикаль — 72 px; вверх: A уходит вверх, B приходит снизу.
  const up = tr({ kind: "shift", direction: "up" }, 0, 0.7);
  near(at(0.28, up).a.ty, -72, 1e-9);
  near(at(0.28, up).b.ty, 72, 1e-9);
  near(at(0.28, up).a.tx, 0);
  // Вправо — зеркально.
  near(at(0.14, tr({ kind: "shift", direction: "right" }, 0, 0.7)).a.tx, 24, 1e-9);
  // Масштаб по короткой стороне кадра: 540×960 — путь вдвое меньше, 16:9 1920×1080 — тот же 96.
  near(at(0.28, layer, 540, 960).a.tx, -48, 1e-9);
  near(at(0.28, layer, 1920, 1080).a.tx, -96, 1e-9);
  assert.deepEqual(E.SHIFT, { outSec: 0.28, inSec: 0.42, dx: 96, dy: 72, fadeSec: 0.12 });
  assert.equal(E.FLOW_KIND_LABELS.push_through, "Пролёт сквозь");
  assert.equal(E.FLOW_KIND_LABELS.shift, "Сдвиг");
});

test("push_through и shift в кадре: A и B рисуются группами (концы — без перехода)", () => {
  const W = 270;
  const H = 480;
  const full = (id, color, start, end) => ({ id, type: "shape", start, end, track: 1, x: 0.5, y: 0.5, props: { kind: "rect", w: 1080, h: 1920, fill: color }, in: null, out: null });
  for (const kind of ["push_through", "shift"]) {
    const end = kind === "shift" ? 1.7 : 2.45;
    const layers = [full("a", "#ff0000", 0, end), full("b", "#00ff00", 1, 4), tr({ kind, from: ["a"], to: ["b"] }, 1, end)];
    const cv = createCanvas(W, H);
    const c = cv.getContext("2d");
    c.fillStyle = "#000000";
    c.fillRect(0, 0, W, H);
    E.drawFrame(c, { layers }, 1.1, env(W, H));
    assert.ok(isRed(px(cv, 0.5, 0.5)), `${kind}: в начале — A`);
    c.fillRect(0, 0, W, H);
    E.drawFrame(c, { layers }, end - 0.01, env(W, H));
    assert.ok(isGreen(px(cv, 0.5, 0.5)), `${kind}: в конце — B`);
  }
});

/* ---------- живой дрейф ---------- */

test("loop drift: ±22–28 px, поворот ≤ 1.5°, рост 1 → 1.06 за слой, у соседей разные фазы", () => {
  const mk = (id) => ({ id, type: "emoji", start: 0, end: 6, x: 0.5, y: 0.5, props: { emoji: "⭐" }, in: null, out: null, loop: { type: "drift" } });
  const a = mk("star_a");
  const b = mk("star_b");
  let maxX = 0;
  let maxY = 0;
  let maxR = 0;
  let same = 0;
  for (let t = 0; t < 6; t += 1 / 30) {
    const sa = E.resolveLayer(a, t);
    const sb = E.resolveLayer(b, t);
    maxX = Math.max(maxX, Math.abs((sa.x - 0.5) * 1080));
    maxY = Math.max(maxY, Math.abs((sa.y - 0.5) * 1920));
    maxR = Math.max(maxR, Math.abs(sa.rotation));
    if (Math.abs(sa.x - sb.x) < 1e-4) same++;
    assert.deepEqual(sa, E.resolveLayer(a, t)); // детерминированно: превью = рендер
  }
  assert.ok(maxX >= 20 && maxX <= 28 + 1e-9, `x ${maxX}`);
  assert.ok(maxY >= 20 && maxY <= 28 + 1e-9, `y ${maxY}`);
  assert.ok(maxR > 0.9 && maxR <= 1.5 + 1e-9, `rot ${maxR}`);
  assert.ok(same < 20, `соседи ходят в ногу: ${same}`);
  near(E.resolveLayer(a, 0).scale, 1, 1e-9);
  near(E.resolveLayer(a, 3).scale, 1.03, 1e-9);
  near(E.resolveLayer(a, 5.9999).scale, 1.06, 1e-6);
  // amount множит размах.
  const half = { ...a, loop: { type: "drift", amount: 0.5 } };
  near((E.resolveLayer(half, 1.234).x - 0.5) * 2, E.resolveLayer(a, 1.234).x - 0.5, 1e-9);
  assert.deepEqual(E.DRIFT, { amp: [22, 28], halfPeriod: [1.3, 1.8], rotation: 1.5, grow: 0.06 });
});
