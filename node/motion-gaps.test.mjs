// Дыры движка, найденные на промо витубики: прозрачная картинка в рамке, группы слоёв, движение по дуге и
// пружина, несколько петель на слой, фон-полутон. `node --test node/motion-gaps.test.mjs` (в `npm run test:motion`).
// Движок собирается esbuild во временную папку, как в motion.test.mjs, — тесты гоняют тот же TypeScript, что превью.
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { build } from "esbuild";
import { createCanvas } from "@napi-rs/canvas";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
let tmp;
let E;

before(async () => {
  tmp = mkdtempSync(join(tmpdir(), "vvf-gaps-"));
  const out = join(tmp, "engine.mjs");
  await build({ entryPoints: [join(ROOT, "frontend", "src", "motion", "index.ts")], bundle: true, platform: "node", format: "esm", outfile: out, logLevel: "warning" });
  E = await import(pathToFileURL(out).href);
});

after(() => {
  if (tmp) rmSync(tmp, { recursive: true, force: true });
});

const W = 270;
const H = 480;
const env = (images = {}) => ({
  width: W,
  height: H,
  getImage: (ref) => images[ref] ?? null,
  createCanvas: (a, b) => createCanvas(a, b),
});
const near = (a, b, eps = 1e-6) => assert.ok(Math.abs(a - b) <= eps, `${a} ≉ ${b}`);

/** Подложка во весь кадр — зелёная: под прозрачным должна быть видна она, а не чёрное. */
const BG = { id: "bg", type: "shape", start: 0, end: 5, x: 0.5, y: 0.5, props: { kind: "rect", w: 1080, h: 1920, fill: "#00c000" } };

function frame(layers, t, images) {
  const cv = createCanvas(W, H);
  const ctx = cv.getContext("2d");
  E.drawFrame(ctx, { layers }, t, env(images));
  return ctx;
}

const px = (ctx, x, y) => [...ctx.getImageData(Math.round(x), Math.round(y), 1, 1).data];

/* ---------- 1. прозрачное в картинке с рамкой ---------- */

/** Картинка 200×200: прозрачная, в центре красный круг радиусом 50. */
function dotImage() {
  const c = createCanvas(200, 200);
  const g = c.getContext("2d");
  g.fillStyle = "#ff0000";
  g.beginPath();
  g.arc(100, 100, 50, 0, Math.PI * 2);
  g.fill();
  return c;
}

test("прозрачная картинка со скруглением, рамкой, кропом и тенью: в прозрачном видна подложка", () => {
  const images = { dot: dotImage() };
  const variants = [
    { radius: 60 },
    { radius: 60, border: { color: "#ffffff", width: 12 } },
    { radius: 40, crop: { x: 0.1, y: 0.1, w: 0.8, h: 0.8 }, border: { color: "#ffffff", width: 8 } },
  ];
  for (const props of variants) {
    for (const extra of [{ shadow: { color: "#000000", blur: 30, y: 10, opacity: 0.8 } }, {}, { opacity: 0.5, shadow: { color: "#000000", blur: 20, opacity: 0.8 } }]) {
      const img = { id: "img", type: "image", start: 0, end: 5, x: 0.5, y: 0.5, props: { asset_id: "dot", w: 800, ...props }, ...extra };
      const ctx = frame([BG, img], 1, images);
      // Прозрачный угол картинки внутри рамки: 800 опорн. px → 200 px кадра, угол окна ~ (центр − 70).
      const [r, g, b] = px(ctx, W / 2 - 62, H / 2 - 62);
      assert.ok(g > 120 && r < 60 && b < 60, `угол должен быть зелёным, а он ${[r, g, b]} (${JSON.stringify(props)} ${JSON.stringify(extra)})`);
      // Сама картинка на месте: центр — красный.
      const [cr, cg] = px(ctx, W / 2, H / 2);
      assert.ok(cr > 120 && cg < 120, `центр должен быть красным, а он ${px(ctx, W / 2, H / 2)}`);
    }
  }
});

test("тень прозрачной скруглённой картинки — от силуэта: вокруг круга тень есть", () => {
  const images = { dot: dotImage() };
  const img = { id: "img", type: "image", start: 0, end: 5, x: 0.5, y: 0.5, shadow: { color: "#000000", blur: 20, y: 40, opacity: 0.9 }, props: { asset_id: "dot", w: 800, radius: 60 } };
  const ctx = frame([BG, img], 1, images);
  // Под кругом (сдвиг тени вниз на 40 опорн. = 10 px) — затемнение подложки.
  const under = px(ctx, W / 2, H / 2 + 56);
  assert.ok(under[1] < 170, `под кругом должна быть тень: ${under}`);
  // Далеко в прозрачном углу — чистая подложка.
  assert.ok(px(ctx, W / 2 - 80, H / 2 - 80)[1] > 180);
});

/* ---------- 2. группы слоёв ---------- */

const sq = (id, x, y, color = "#ff0000", over = {}) => ({
  id, type: "shape", start: 0, end: 5, x, y, props: { kind: "rect", w: 80, h: 80, fill: color }, ...over,
});
const group = (over = {}) => ({ id: "g", type: "group", start: 0, end: 5, x: 0.5, y: 0.5, props: {}, ...over });
const isRed = (p) => p[0] > 200 && p[1] < 80 && p[3] > 200;
const isBlue = (p) => p[2] > 200 && p[0] < 80 && p[3] > 200;

test("группа в покое ничего не меняет: дети там же, где без группы", () => {
  const plain = frame([BG, sq("a", 0.3, 0.4), sq("b", 0.7, 0.6, "#0000ff")], 1);
  const grouped = frame([BG, sq("a", 0.3, 0.4, "#ff0000", { parent: "g" }), sq("b", 0.7, 0.6, "#0000ff", { parent: "g" }), group()], 1);
  assert.deepEqual([...grouped.getImageData(0, 0, W, H).data], [...plain.getImageData(0, 0, W, H).data]);
});

test("ключи x группы двигают всех детей, дети сохраняют свои ключи", () => {
  // Группа едет вправо на 0.2 кадра за 1 с; у ребёнка b свой ключ y (вниз на 0.1).
  const layers = [
    BG,
    sq("a", 0.3, 0.3, "#ff0000", { parent: "g" }),
    sq("b", 0.3, 0.6, "#0000ff", { parent: "g", keys: { y: [{ t: 0, v: 0.6 }, { t: 1, v: 0.7, ease: "linear" }] } }),
    group({ keys: { x: [{ t: 0, v: 0.5 }, { t: 1, v: 0.7, ease: "linear" }] } }),
  ];
  const ctx = frame(layers, 1);
  assert.ok(isRed(px(ctx, 0.5 * W, 0.3 * H)), "a уехал вправо на 0.2");
  assert.ok(!isRed(px(ctx, 0.3 * W - 15, 0.3 * H)), "на старом месте a пусто");
  assert.ok(isBlue(px(ctx, 0.5 * W, 0.7 * H)), "b: x — от группы, y — свой ключ");
});

test("масштаб и поворот группы — вокруг её точки, прозрачность — целиком без швов", () => {
  // Ребёнок на 0.1 кадра правее точки группы; масштаб 2 — центр на 0.2 правее, сторона 80 опорн. → 40 px.
  const ctx = frame([BG, sq("a", 0.6, 0.5, "#ff0000", { parent: "g" }), group({ scale: 2 })], 1);
  assert.ok(isRed(px(ctx, 0.7 * W, 0.5 * H)));
  assert.ok(isRed(px(ctx, 0.7 * W + 17, 0.5 * H)));
  assert.ok(!isRed(px(ctx, 0.7 * W + 23, 0.5 * H)));
  assert.ok(!isRed(px(ctx, 0.6 * W, 0.5 * H - 25)));
  // Поворот на 90°: точка правее центра уходит вниз.
  const rot = frame([BG, sq("a", 0.6, 0.5, "#ff0000", { parent: "g" }), group({ rotation: 90 })], 1);
  assert.ok(isRed(px(rot, 0.5 * W, 0.5 * H + 0.1 * W)));
  // Прозрачность 0.5 у двух перекрытых квадратов: на перекрытии — только верхний, наполовину (а не два слоя).
  const op = frame([BG, sq("a", 0.5, 0.5, "#ff0000", { parent: "g" }), sq("b", 0.52, 0.5, "#0000ff", { parent: "g" }), group({ opacity: 0.5 })], 1);
  const overlap = px(op, 0.51 * W, 0.5 * H);
  near(overlap[2], 128, 3);
  near(overlap[0], 0, 3);
  near(overlap[1], 96, 3);
});

test("вход группы (pop) складывается с анимацией ребёнка; невидимая группа прячет детей", () => {
  const kid = sq("a", 0.5, 0.5, "#ff0000", { parent: "g", in: { type: "fade", duration: 0.2 } });
  const g = group({ in: { type: "pop", duration: 1 } });
  const c = createCanvas(4, 4).getContext("2d");
  const early = E.groupedLayerBox(c, [kid, g], kid, 0.3, env());
  const late = E.groupedLayerBox(c, [kid, g], kid, 2, env());
  assert.ok(early.w < late.w * 0.95, `на входе группа меньше: ${early.w} < ${late.w}`);
  near(late.w, 20, 1e-6);
  // Группа скрыта или ещё не началась — детей нет.
  assert.ok(!isRed(px(frame([BG, kid, group({ hidden: true })], 1), W / 2, H / 2)));
  assert.ok(!isRed(px(frame([BG, kid, group({ start: 2 })], 1), W / 2, H / 2)));
  // Родитель не найден — слой сам по себе.
  assert.ok(isRed(px(frame([BG, sq("a", 0.5, 0.5, "#ff0000", { parent: "nope" })], 1), W / 2, H / 2)));
});

test("вложенные группы и рамка группы для редактора", () => {
  const layers = [
    BG,
    sq("a", 0.4, 0.5, "#ff0000", { parent: "inner" }),
    { id: "inner", type: "group", start: 0, end: 5, x: 0.4, y: 0.5, parent: "g", props: {}, keys: { y: [{ t: 0, v: 0.5 }, { t: 1, v: 0.6, ease: "linear" }] } },
    group({ keys: { x: [{ t: 0, v: 0.5 }, { t: 1, v: 0.6, ease: "linear" }] } }),
  ];
  const ctx = frame(layers, 1);
  assert.ok(isRed(px(ctx, 0.5 * W, 0.6 * H)), "внешняя группа — вправо, внутренняя — вниз");
  const c = createCanvas(4, 4).getContext("2d");
  const box = E.groupedLayerBox(c, layers, layers[3], 1, env());
  near(box.cx, 0.5 * W, 1e-6);
  near(box.cy, 0.6 * H, 1e-6);
  near(box.w, 20, 1e-6);
  // Порядок для мыши: группы раскрыты, сами группы не ловятся.
  assert.deepEqual(E.drawOrder(layers, 1).map((l) => l.id), ["bg", "a"]);
  assert.equal(E.pickTarget(layers, layers[1], null).id, "g");
  assert.equal(E.pickTarget(layers, layers[1], "g").id, "a");
});

test("сгруппировать и разгруппировать: кадр тот же, поворот и масштаб группы запекаются в детей", () => {
  const base = [BG, sq("a", 0.4, 0.4), sq("b", 0.6, 0.55, "#0000ff", { keys: { x: [{ t: 0, v: 0.6 }, { t: 2, v: 0.7 }] } })];
  const g = E.groupLayers(base, ["a", "b"], "grp");
  assert.equal(g.id, "grp");
  const grp = g.layers.find((l) => l.id === "grp");
  near(grp.x, 0.5);
  near(grp.y, 0.475);
  assert.deepEqual(g.layers.map((l) => l.id), ["bg", "a", "b", "grp"]);
  assert.equal(g.layers.filter((l) => l.parent === "grp").length, 2);
  // Повернули и увеличили группу — разгруппировали: картинка та же.
  const turned = g.layers.map((l) => (l.id === "grp" ? { ...l, rotation: 30, scale: 1.3 } : l));
  const un = E.ungroupLayer(turned, "grp", { w: 1080, h: 1920 });
  assert.equal(un.layers.some((l) => l.type === "group"), false);
  assert.equal(un.layers.some((l) => l.parent), false);
  for (const t of [0.5, 1.5]) {
    const a = frame(turned, t).getImageData(0, 0, W, H).data;
    const b = frame(un.layers, t).getImageData(0, 0, W, H).data;
    let diff = 0;
    for (let i = 0; i < a.length; i += 4) if (Math.abs(a[i] - b[i]) + Math.abs(a[i + 2] - b[i + 2]) > 60) diff++;
    assert.ok(diff < 40, `t=${t}: различаются ${diff} px`);
  }
  // Сдвиг группы целиком: и база, и ключи детей.
  const moved = E.shiftGroup(g.layers, "grp", 0.1, 0);
  near(moved.find((l) => l.id === "b").keys.x[1].v, 0.8);
  near(moved.find((l) => l.id === "grp").x, 0.6);
  near(moved.find((l) => l.id === "bg").x, 0.5);
});
