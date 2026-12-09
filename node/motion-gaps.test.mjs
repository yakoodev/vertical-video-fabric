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
