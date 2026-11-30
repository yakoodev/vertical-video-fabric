// Слой «формула / график / схема» (frontend/src/motion/layers/figure.ts): свой TeX (разбор, вёрстка, порядок
// «написания»), раскладка схемы по уровням, рамка без шрифтов как у app/aspect.figure_size, кадр рисуется.
// `node --test node/motion-figure.test.mjs` (в `npm run test:motion`). Python-сторона — tests/test_figure_layer.py.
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
  tmp = mkdtempSync(join(tmpdir(), "vvf-figure-"));
  const out = join(tmp, "engine.mjs");
  await build({ entryPoints: [join(ROOT, "frontend", "src", "motion", "index.ts")], bundle: true, platform: "node", format: "esm", outfile: out, logLevel: "warning" });
  E = await import(pathToFileURL(out).href);
  GlobalFonts.registerFromPath(join(ROOT, "vendor", "fonts", "Inter-SemiBold.ttf"), "Inter");
});

after(() => {
  if (tmp) rmSync(tmp, { recursive: true, force: true });
});

const ctx = () => createCanvas(16, 16).getContext("2d");

test("TeX: дробь, индексы, \\left \\right, неизвестные команды", () => {
  const nodes = E.parseTex("S = P\\left(1+\\frac{r}{n}\\right)^{nt}");
  assert.deepEqual(nodes.map((n) => n.k), ["sym", "sym", "sym", "scripts"]);
  assert.equal(nodes[3].base.k, "delim");
  assert.deepEqual(E.unknownCommands("\\alpha \\foo \\frac{1}{2} \\bar{x} \\wat"), ["foo", "wat"]);
  assert.deepEqual(E.unknownCommands("\\in \\forall \\Rightarrow \\mathbb{R}"), []);
});

test("вёрстка: дробь выше строки, строки \\\\ друг под другом, порядок написания по элементам", () => {
  const c = ctx();
  const flat = E.layoutTex(c, "ab", 100);
  const frac = E.layoutTex(c, "\\frac{a}{b}", 100);
  assert.ok(frac.box.asc > flat.box.asc && frac.box.desc > flat.box.desc);
  const two = E.layoutTex(c, "a \\\\ b", 100);
  assert.equal(two.lines, 2);
  assert.ok(two.box.desc > 100);
  const orders = frac.box.items.map((it) => it.order);
  assert.equal(new Set(orders).size, orders.length);
  assert.equal(frac.steps, 3); // a, черта, b
  const reveal = E.formulaReveal(0, frac.steps, "write");
  assert.equal(reveal(0), 0);
  assert.equal(E.formulaReveal(1, frac.steps, "write")(frac.steps - 1), 1);
  assert.equal(E.formulaReveal(0.3, 5, "none")(4), 1);
});

test("схема: уровни по длиннейшему пути, цикл — обратная стрелка, без стрелок — в ряд", () => {
  const nodes = [{ id: "a", label: "A" }, { id: "b", label: "B" }, { id: "c", label: "C" }];
  const { rank, back } = E.diagramRanks(nodes, [{ from: "a", to: "b" }, { from: "b", to: "c" }, { from: "a", to: "c" }, { from: "c", to: "a" }]);
  assert.deepEqual(rank, [0, 1, 2]);
  assert.deepEqual([...back], [3]);
  assert.deepEqual(E.diagramRanks(nodes, []).rank, [0, 1, 2]);
});

test("рамка без шрифтов совпадает с правилами app/aspect.figure_size", () => {
  assert.deepEqual(E.figureBox({ kind: "chart" }), [880, 700]);
  assert.deepEqual(E.figureBox({ kind: "diagram", w: 500, h: 400 }), [500, 400]);
  const [w] = E.figureBox({ kind: "formula", tex: "a+b+c+d+e+f+g+h+i+j+k+l+m+n+o+p+q+r+s+t+u+v", w: 600 });
  assert.ok(w <= 600 + 1e-6);
  assert.deepEqual(E.layerSize({ type: "figure", props: { kind: "chart", w: 700, h: 500 } }), [700, 500]);
});

test("кадр: формула, график и схема рисуются, на 0 ещё пусто, в конце — нарисовано", () => {
  const W = 540;
  const H = 960;
  const layers = [
    { id: "f", type: "figure", start: 0, end: 4, x: 0.5, y: 0.2, props: { kind: "formula", tex: "E = mc^2 \\Rightarrow \\boxed{x \\in A}", panel: null } },
    { id: "c", type: "figure", start: 0, end: 4, x: 0.5, y: 0.5, props: { kind: "chart", chart: "bar", data: [{ label: "a", value: 1 }, { label: "b", value: 3 }], panel: null } },
    { id: "d", type: "figure", start: 0, end: 4, x: 0.5, y: 0.8, props: { kind: "diagram", nodes: [{ id: "a", label: "A" }, { id: "b", label: "B" }], edges: [{ from: "a", to: "b" }], panel: null } },
  ];
  const env = { width: W, height: H, getImage: () => null, createCanvas: (w, h) => createCanvas(w, h) };
  const lit = (t, only = layers) => {
    const cv = createCanvas(W, H);
    const g = cv.getContext("2d");
    E.drawFrame(g, { layers: only }, t, env);
    const px = g.getImageData(0, 0, W, H).data;
    let n = 0;
    for (let i = 3; i < px.length; i += 4) if (px[i] > 40) n++;
    return n;
  };
  // У графика подписи осей стоят с начала (растут столбцы) — «пусто на 0» только у формулы и схемы.
  assert.ok(lit(0, [layers[0], layers[2]]) < 50, "на 0 с формула и схема ещё не написаны");
  assert.ok(lit(3.5) > lit(0) + 3000, "к концу формула, график и схема нарисованы");
});
