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

/* ---------- 3. дуга, Безье и пружина ---------- */

test("пружина: 0 и 1 на краях, перелёт растёт с отскоком, spring(k,d) = spring(1 − ζ), без перелёта при 0", () => {
  for (const name of ["spring", "spring(0)", "spring(0.5)", "spring(0.9)", "spring(170,12)"]) {
    near(E.ease(name, 0), 0);
    near(E.ease(name, 1), 1);
  }
  const peak = (name) => Math.max(...Array.from({ length: 401 }, (_, i) => E.ease(name, i / 400)));
  assert.ok(peak("spring(0)") <= 1 + 1e-9, "без отскока — без перелёта");
  const p3 = peak("spring(0.3)");
  const p6 = peak("spring(0.6)");
  assert.ok(p3 > 1.03 && p6 > p3 && p6 < 1.5, `перелёт ${p3} < ${p6}`);
  // Именная пружина — отскок по умолчанию; k=170, d=12 → ζ = 12/(2√170) ≈ 0.46 → отскок 0.54.
  near(E.ease("spring", 0.3), E.ease(`spring(${E.SPRING_DEFAULT_BOUNCE})`, 0.3), 1e-12);
  near(E.ease("spring(170,12)", 0.3), E.ease(`spring(${1 - 12 / (2 * Math.sqrt(170))})`, 0.3), 1e-9);
  assert.equal(E.springBounceOf("spring(170,12)").toFixed(3), (1 - 12 / (2 * Math.sqrt(170))).toFixed(3));
  assert.equal(E.springBounceOf("outBack"), null);
  // Мусор — кривая по умолчанию.
  near(E.ease("spring(abc)", 0.3), E.ease("inOutCubic", 0.3));
});

test("вход с пружиной: slideUp проскакивает точку и возвращается, прозрачность не выше 1; выход — тот же путь назад", () => {
  const L = { id: "s", type: "shape", start: 0, end: 4, x: 0.5, y: 0.5, props: { kind: "rect", w: 100, h: 100, fill: "#fff" } };
  const plain = { ...L, in: { type: "slideUp", duration: 1 } };
  const springy = { ...L, in: { type: "slideUp", duration: 1, ease: "spring(0.6)" } };
  const ys = Array.from({ length: 41 }, (_, i) => E.resolveLayer(springy, i / 40).y);
  assert.ok(Math.min(...ys) < 0.5 - 0.01, "проскочил выше места покоя");
  assert.ok(Math.min(...Array.from({ length: 41 }, (_, i) => E.resolveLayer(plain, i / 40).y)) >= 0.5 - 1e-9, "обычный въезд не проскакивает");
  near(E.resolveLayer(springy, 1.2).y, 0.5);
  for (let i = 0; i <= 40; i++) assert.ok(E.resolveLayer(springy, i / 40).opacity <= 1);
  // pop с пружиной: масштаб перелетает за 1.
  const pop = { ...L, in: { type: "pop", duration: 0.8, ease: "spring(0.5)" } };
  assert.ok(Math.max(...Array.from({ length: 41 }, (_, i) => E.resolveLayer(pop, (i / 40) * 0.8).scale)) > 1.05);
  // Выход тем же ходом назад.
  const out = { ...L, out: { type: "slideUp", duration: 1, ease: "spring(0.6)" } };
  near(E.resolveLayer(out, 3.5).y, E.resolveLayer(springy, 0.5).y, 1e-9);
});

test("путь дугой: середина отрезка уходит от хорды на bend·длину, концы на ключах, знак — сторона", () => {
  const ref = { w: 1080, h: 1920 };
  const L = (bend) => ({
    id: "a", type: "shape", start: 0, end: 4, x: 0.5, y: 0.5, props: { kind: "rect", w: 50, h: 50, fill: "#fff" },
    keys: { x: [{ t: 0, v: 0.2, ease: "linear", ...(bend ? { bend } : {}) }, { t: 2, v: 0.8 }], y: [{ t: 0, v: 0.5 }, { t: 2, v: 0.5 }] },
  });
  const mid = (bend) => E.resolveLayer(L(bend), 1, ref);
  near(mid(0).y, 0.5);
  // Едем вправо, bend 0.25 — дуга вверх на 0.25 × 648 px = 162 px.
  near((0.5 - mid(0.25).y) * 1920, 0.25 * 0.6 * 1080, 0.01);
  near(mid(0.25).x, 0.5, 1e-9);
  near((mid(-0.25).y - 0.5) * 1920, 0.25 * 0.6 * 1080, 0.01);
  // Полукруг: середина над центром на половину хорды, концы — точно на ключах.
  near((0.5 - mid(0.5).y) * 1920, 0.3 * 1080, 0.01);
  const a = E.resolveLayer(L(0.5), 0, ref);
  const b = E.resolveLayer(L(0.5), 2, ref);
  near(a.x, 0.2);
  near(b.x, 0.8);
  near(a.y, 0.5);
  // Все точки дуги — на одной окружности (радиус постоянен).
  const c = { x: 0.5 * 1080, y: 0.5 * 1920 };
  for (let t = 0; t <= 2; t += 0.25) {
    const s = E.resolveLayer(L(0.5), t, ref);
    near(Math.hypot(s.x * 1080 - c.x, s.y * 1920 - c.y), 0.3 * 1080, 0.01);
  }
  // Прямой отрезок с пружиной без bend — как раньше, по прямой.
  const springLine = { ...L(0), keys: { x: [{ t: 0, v: 0.2, ease: "spring(0.5)" }, { t: 2, v: 0.8 }], y: [{ t: 0, v: 0.5 }, { t: 2, v: 0.5 }] } };
  near(E.resolveLayer(springLine, 0.7, ref).y, 0.5);
});

test("путь Безье: ручки тянут кривую, скорость по длине ровная; y-ключи внутри отрезка не мешают", () => {
  const ref = { w: 1080, h: 1920 };
  const L = {
    id: "b", type: "shape", start: 0, end: 4, x: 0.5, y: 0.5, props: { kind: "rect", w: 50, h: 50, fill: "#fff" },
    keys: { x: [{ t: 0, v: 0.2, ease: "linear", handles: [0, -0.2, 0, -0.2] }, { t: 2, v: 0.8 }], y: [{ t: 0, v: 0.6 }, { t: 1, v: 0.1 }, { t: 2, v: 0.6 }] },
  };
  const s = (t) => E.resolveLayer(L, t, ref);
  near(s(0).x, 0.2);
  near(s(0).y, 0.6);
  near(s(2).x, 0.8);
  near(s(2).y, 0.6);
  // Симметричные ручки вверх: середина — над центром (y-ключ 0.1 в середине не читается).
  near(s(1).x, 0.5, 1e-3);
  assert.ok(s(1).y < 0.6 - 0.1 && s(1).y > 0.3, `середина ${s(1).y}`);
  // Ровная скорость: шаги по пути почти одинаковые.
  const steps = [];
  for (let i = 0; i < 8; i++) {
    const p = s(i / 4);
    const q = s((i + 1) / 4);
    steps.push(Math.hypot((q.x - p.x) * 1080, (q.y - p.y) * 1920));
  }
  assert.ok(Math.max(...steps) / Math.min(...steps) < 1.08, steps.join(","));
});

test("изгиб из редактора: withPathBend ставит bend на отрезки x, заводит x по y-ключам; разгруппировка его не теряет", () => {
  const keys = E.withPathBend({ y: [{ t: 0, v: 0.2 }, { t: 1, v: 0.8 }] }, 0.4, 0.3);
  assert.deepEqual(keys.x, [{ t: 0, v: 0.4, bend: 0.3 }, { t: 1, v: 0.4 }]);
  assert.equal(E.pathBendOf(keys), 0.3);
  assert.equal(E.pathBendOf(E.withPathBend(keys, 0.4, 0)), 0);
  const kid = { id: "k", type: "shape", start: 0, end: 3, x: 0.5, y: 0.5, props: { kind: "rect", w: 60, h: 60, fill: "#f00" },
    keys: { x: [{ t: 0, v: 0.3, bend: 0.4, handles: [0.1, 0, 0, 0] }, { t: 1, v: 0.7 }], y: [{ t: 0, v: 0.5 }, { t: 1, v: 0.6 }] } };
  const other = { ...kid, id: "o", keys: undefined, x: 0.7 };
  const g = E.groupLayers([kid, other], ["k", "o"], "g");
  const turned = g.layers.map((l) => (l.id === "g" ? { ...l, rotation: 90 } : l));
  const back = E.ungroupLayer(turned, "g").layers.find((l) => l.id === "k");
  assert.equal(back.keys.x[0].bend, 0.4);
  // Ручка вправо (0.1 кадра = 108 px) после поворота на 90° смотрит вниз: 108 px / 1920.
  near(back.keys.x[0].handles[0], 0, 1e-3);
  near(back.keys.x[0].handles[1], 108 / 1920, 1e-3);
});

/* ---------- 4. несколько циклов на слой ---------- */

test("циклы списком: один объектом = список из одного, float + wiggle складываются, none в списке не мешает", () => {
  const L = { id: "c", type: "emoji", start: 0, end: 5, x: 0.5, y: 0.5, props: { char: "⭐", size: 100 } };
  const float = { type: "float", speed: 1, amount: 1 };
  const wiggle = { type: "wiggle", speed: 1.3, amount: 0.4 };
  for (const t of [0.3, 1.1, 2.7]) {
    const one = E.resolveLayer({ ...L, loop: float }, t);
    const list1 = E.resolveLayer({ ...L, loop: [float] }, t);
    assert.deepEqual(list1, one);
    const both = E.resolveLayer({ ...L, loop: [float, { type: "none" }, wiggle] }, t);
    const w = E.resolveLayer({ ...L, loop: wiggle }, t);
    near(both.y, one.y, 1e-12);
    near(both.rotation, w.rotation, 1e-12);
    assert.ok(Math.abs(both.rotation) > 0 || t === 0, "покачивание есть");
  }
  // Тряска первым циклом — прежнее зерно (старые слои движутся как раньше); вторым — своё, не в ногу с первой.
  const shake = { type: "shake", speed: 1, amount: 1 };
  near(E.resolveLayer({ ...L, loop: [shake, wiggle] }, 1.3).x, E.resolveLayer({ ...L, loop: shake }, 1.3).x, 1e-12);
  const second = E.resolveLayer({ ...L, loop: [float, shake] }, 1.3).x;
  assert.ok(Math.abs(second - E.resolveLayer({ ...L, loop: shake }, 1.3).x) > 1e-6, "у второго цикла своё зерно");
  assert.equal(E.layerLoops({ loop: [float, wiggle, shake, { type: "pulse" }, { type: "blink" }] }).length, E.MAX_LOOPS);
  assert.deepEqual(E.layerLoops({ loop: null }), []);
  assert.deepEqual(E.layerLoops({ loop: { type: "none" } }), []);
});

test("рендер: слой с двумя циклами рисуется, группа с петлёй-списком теряет её при разгруппировке с пометкой", () => {
  const L = { id: "c", type: "shape", start: 0, end: 5, x: 0.5, y: 0.5, loop: [{ type: "float", amount: 3 }, { type: "spin", speed: 0.5 }],
    props: { kind: "rect", w: 300, h: 60, fill: "#ff0000" } };
  const ctx = frame([BG, L], 1.0);
  const st = E.resolveLayer(L, 1.0, { w: 1080, h: 1920 });
  // Центр слоя — красный (поворот не уводит центр), подложка вокруг — зелёная.
  const [r, g] = px(ctx, st.x * W, st.y * H);
  assert.ok(r > 200 && g < 60, `центр ${r},${g}`);
  const g2 = E.groupLayers([L, { ...L, id: "d", loop: undefined }], ["c", "d"], "g");
  const lost = E.ungroupLayer(g2.layers.map((l) => (l.id === "g" ? { ...l, loop: [{ type: "float" }, { type: "pulse" }] } : l)), "g").lost;
  assert.ok(lost.some((s) => /петл|цикл/.test(s)), lost.join(";"));
});

/* ---------- 5. фон-полутон ---------- */

function bgPixels(bg, t, w = 216, h = 384) {
  const cv = createCanvas(w, h);
  const ctx = cv.getContext("2d");
  E.paintBackground(ctx, bg, t, w, h, { createCanvas: (a, b) => createCanvas(a, b) });
  return ctx.getImageData(0, 0, w, h).data;
}

const diff = (a, b) => {
  let d = 0;
  for (let i = 0; i < a.length; i++) d = Math.max(d, Math.abs(a[i] - b[i]));
  return d;
};

test("полутон: нормализация с умолчаниями и пределами, только у halftone; живой фон", () => {
  const bg = E.normalizeBackground({ kind: "halftone", colors: ["#fff1d6", "#e63946"], halftone: { dot: 3, spacing: 5, angle: 200, motion: "boom" } });
  assert.deepEqual(bg.halftone, { dot: 1, spacing: 12, angle: 90, motion: "both" });
  assert.deepEqual(E.normalizeBackground({ kind: "halftone" }).halftone, E.HALFTONE_DEFAULTS);
  assert.equal(E.normalizeBackground("halftone").kind, "halftone");
  assert.equal(E.normalizeBackground({ kind: "grid", halftone: { dot: 0.5 } }).halftone, undefined);
  assert.ok(E.isAnimatedBackground(bg) && E.BACKGROUND_KINDS.includes("halftone") && E.BACKGROUND_INFO.halftone.label === "Полутон");
});

test("полутон: точки нарисованы, цикл бесшовный (t и t + период — один кадр), движение есть внутри цикла", () => {
  for (const motion of ["drift", "pulse", "both"]) {
    const bg = E.normalizeBackground({ kind: "halftone", speed: 1.6, halftone: { motion } });
    const period = E.backgroundLoop(bg);
    const a = bgPixels(bg, 1.3);
    const b = bgPixels(bg, 1.3 + period);
    assert.ok(diff(a, b) <= 1, `${motion}: цикл не бесшовный (${diff(a, b)})`);
    assert.ok(diff(a, bgPixels(bg, 1.3 + period / 7)) > 40, `${motion}: кадр стоит`);
  }
  // Есть и точки (яркие пиксели акцента), и просветы основы.
  const px = bgPixels(E.normalizeBackground({ kind: "halftone", colors: ["#000000", "#ff0000", "#ff0000"] }), 0.5);
  let red = 0;
  let dark = 0;
  for (let i = 0; i < px.length; i += 4) {
    if (px[i] > 200 && px[i + 1] < 60) red++;
    else if (px[i] < 50) dark++;
  }
  const all = px.length / 4;
  assert.ok(red > all * 0.08 && dark > all * 0.15, `точек ${red / all}, просветов ${dark / all}`);
  // Мелкий шаг — больше точек: у крупного шага пятна крупнее, но реже.
  const fine = bgPixels(E.normalizeBackground({ kind: "halftone", halftone: { spacing: 14 } }), 0.5);
  const coarse = bgPixels(E.normalizeBackground({ kind: "halftone", halftone: { spacing: 100 } }), 0.5);
  assert.ok(diff(fine, coarse) > 60);
});
