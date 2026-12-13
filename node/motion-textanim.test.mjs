// Текстовый аниматор «свойства + диапазон» (textanim.ts), маски-переходы (masks.ts) и поведения-циклы (behaviors.ts).
// `node --test node/motion-textanim.test.mjs` (в `npm run test:motion`). Движок собирается esbuild, как в motion.test.mjs.
// Математика селектора сверяется с тестами storytold/effectcraft crates/text/src/selectors.rs (MIT).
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
  tmp = mkdtempSync(join(tmpdir(), "vvf-textanim-"));
  const out = join(tmp, "engine.mjs");
  await build({ entryPoints: [join(ROOT, "frontend", "src", "motion", "index.ts")], bundle: true, platform: "node", format: "esm", outfile: out, logLevel: "warning" });
  E = await import(pathToFileURL(out).href);
});

after(() => {
  if (tmp) rmSync(tmp, { recursive: true, force: true });
});

const W = 270;
const H = 480;
const env = () => ({ width: W, height: H, getImage: () => null, createCanvas: (a, b) => createCanvas(a, b), defaultFont: "Montserrat" });
const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} ≉ ${b}`);

function frame(layers, t) {
  const cv = createCanvas(W, H);
  const ctx = cv.getContext("2d");
  E.drawFrame(ctx, { layers }, t, env());
  return ctx;
}

/** Сколько пикселей кадра непрозрачны (слой нарисовал хоть что-то) и их рамка. */
function ink(ctx) {
  const d = ctx.getImageData(0, 0, W, H).data;
  let n = 0, x0 = W, y0 = H, x1 = -1, y1 = -1;
  for (let y = 0; y < H; y++)
    for (let x = 0; x < W; x++)
      if (d[(y * W + x) * 4 + 3] > 40) {
        n++;
        if (x < x0) x0 = x;
        if (x > x1) x1 = x;
        if (y < y0) y0 = y;
        if (y > y1) y1 = y;
      }
  return { n, x0, y0, x1, y1, w: x1 - x0 + 1, h: y1 - y0 + 1 };
}
const alphaAt = (ctx, x, y) => ctx.getImageData(Math.round(x), Math.round(y), 1, 1).data[3];

const text = (inAnim, extra = {}) => ({
  id: "t",
  type: "text",
  start: 0,
  end: 4,
  x: 0.5,
  y: 0.5,
  in: inAnim,
  props: { text: "Текст по буквам", font: "Montserrat", weight: 800, size: 90, color: "#ffffff" },
  ...extra,
});
const box = (extra = {}) => ({ id: "b", type: "shape", start: 0, end: 4, x: 0.5, y: 0.5, props: { kind: "rect", w: 400, h: 400, fill: "#ff0000" }, ...extra });

/* ---------- математика селектора (как в selectors.rs) ---------- */

test("Range: квадрат с мягкостью, формы, ease high/low", () => {
  const r = (start, end, shape, extra = {}) => ({ start, end, shape, ...extra });
  // 4 единицы, диапазон 0..0.375: первая целиком, вторая наполовину (мягкость 100 %), третья — нет.
  const v = (rg, i, n) => E.rangeValue(rg, (i + 0.5) / n, 1 / n);
  near(v(r(0, 0.375, "square"), 0, 4), 1);
  near(v(r(0, 0.375, "square"), 1, 4), 0.5);
  near(v(r(0, 0.375, "square"), 2, 4), 0);
  near(v(r(0, 0.375, "square", { smoothness: 0 }), 1, 4), 1);
  near(v(r(0, 0.3, "square", { smoothness: 0 }), 1, 4), 0);
  const up = [0, 1, 2, 3, 4].map((i) => v(r(0, 1, "rampUp"), i, 5));
  near(up[0], 0.1);
  near(up[4], 0.9);
  const tri = [0, 1, 2, 3, 4].map((i) => v(r(0, 1, "triangle"), i, 5));
  near(tri[2], 1);
  near(tri[0], tri[4]);
  assert.ok(v(r(0, 1, "round"), 0, 5) > tri[0], "round выше треугольника");
  assert.ok(v(r(0, 1, "smooth"), 0, 5) < tri[0], "smooth ниже треугольника");
  // Рампы держат крайние значения за диапазоном, остальные — 0.
  near(v(r(0, 0.2, "rampUp"), 4, 5), 1);
  near(v(r(0.8, 1, "rampDown"), 0, 5), 1);
  near(v(r(0, 0.2, "triangle"), 4, 5), 0);
  // Сдвиг и сила (минус — обратный эффект).
  near(v(r(0, 0.2, "square", { offset: 0.6 }), 0, 5), 0);
  near(v(r(0, 0.2, "square", { offset: 0.6 }), 3, 5), 1);
  near(v(r(0, 1, "square", { amount: -0.5 }), 2, 5), -0.5);
  // Ease high/low.
  near(E.easeHighLow(0.3, 0, 0), 0.3);
  assert.ok(E.easeHighLow(0.1, 0, 1) < 0.1);
  assert.ok(E.easeHighLow(0.9, 1, 0) > 0.9);
  assert.ok(E.easeHighLow(0.1, 0, -1) > 0.1);
  const mono = Array.from({ length: 21 }, (_, i) => E.easeHighLow(i / 20, -1, 1));
  assert.ok(mono.every((x, i) => i === 0 || x >= mono[i - 1]), "монотонно");
});

test("порядок единиц: вразнобой — перестановка от зерна, из центра — пары вместе", () => {
  const a = E.unitPositions(20, "random", 7).c;
  const ranks = a.map((c) => Math.round(c * 20 - 0.5)).sort((x, y) => x - y);
  assert.deepEqual(ranks, Array.from({ length: 20 }, (_, i) => i));
  assert.deepEqual(a, E.unitPositions(20, "random", 7).c);
  assert.notDeepEqual(a, E.unitPositions(20, "random", 8).c);
  const back = E.unitPositions(4, "backward").c;
  assert.ok(back[0] > back[3]);
  const mid = E.unitPositions(5, "centerOut");
  near(mid.unit, 1 / 3);
  near(mid.c[2], 0.5 / 3);
  near(mid.c[1], mid.c[3]);
  near(mid.c[0], mid.c[4]);
  assert.ok(mid.c[0] > mid.c[1]);
});

test("вход: в начале выбрано всё, в конце ничего — у каждого пресета-появления", () => {
  for (const p of E.TEXT_ANIMATOR_PRESETS) {
    const a = E.resolveAnimator({ preset: p.id });
    const end = E.animatorUnits(a, 1, 9);
    for (const u of end) {
      near(u.alpha, 1);
      near(u.scale, 1);
      near(u.dx, 0);
      near(u.dy, 0);
      near(u.blur, 0);
      near(u.tracking, 0);
    }
    if (p.id === "waveAccent") continue; // горб по видимому тексту — не появление
    const start = E.animatorUnits(a, 0, 9);
    assert.ok(
      start.every((u) => u.alpha < 0.01 || u.tracking > 0),
      `${p.id}: в начале входа буквы ещё не видны`,
    );
  }
  // Правки поверх пресета: единица, порядок, свойства первой дорожки.
  const a = E.resolveAnimator({ preset: "fadeUpChars", unit: "word", order: "backward", props: { y: 100 } });
  assert.equal(a.unit, "word");
  assert.equal(a.order, "backward");
  assert.equal(a.parts[0].props.y, 100);
  assert.equal(a.parts[0].props.opacity, 0);
  // Неизвестный пресет — по умолчанию.
  assert.equal(E.textAnimatorPreset("nope").id, E.DEFAULT_TEXT_ANIMATOR);
});

/* ---------- рендер текста ---------- */

test("аниматор рисует: в начале пусто, в середине часть, в конце как без входа", () => {
  const still = ink(frame([text(null)], 2));
  assert.ok(still.n > 300);
  const anim = { type: "animator", duration: 1, animator: { preset: "typeOn" } };
  assert.equal(ink(frame([text(anim)], 0.001)).n, 0);
  const mid = ink(frame([text(anim)], 0.5));
  assert.ok(mid.n > 30 && mid.n < still.n * 0.8, `середина печати: ${mid.n} из ${still.n}`);
  // Печать слева направо: правый край ещё пуст.
  assert.ok(mid.x1 < still.x1 - 10, `${mid.x1} < ${still.x1}`);
  const done = ink(frame([text(anim)], 1.5));
  assert.equal(done.n, still.n);
  // Порядок «с конца»: в середине пуст левый край.
  const back = ink(frame([text({ ...anim, animator: { preset: "typeOn", order: "backward" } })], 0.5));
  assert.ok(back.x0 > still.x0 + 10);
});

test("аниматор: сдвиг, разрядка и размытие выходят за рамку текста и возвращаются", () => {
  const still = ink(frame([text(null)], 2));
  const track = ink(frame([text({ type: "animator", duration: 1, animator: { preset: "trackingIn" } })], 0.2));
  assert.ok(track.w > still.w + 8, `разрядка шире: ${track.w} > ${still.w}`);
  const drop = ink(frame([text({ type: "animator", duration: 1, animator: { preset: "dropLines" } })], 0.5));
  assert.ok(drop.n > 0 && drop.y0 < still.y0, "строка падает сверху");
  const blur = ink(frame([text({ type: "animator", duration: 1, animator: { preset: "blurInChars" } })], 0.5));
  assert.ok(blur.n > 0);
  // Выход — тот же аниматор назад: в конце слоя пусто.
  const out = { type: "animator", duration: 1, animator: { preset: "fadeUpChars" } };
  assert.equal(ink(frame([text(null, { out })], 3.999)).n, 0);
  // У не-текста аниматор — простое проявление.
  const shape = ink(frame([box({ in: { type: "animator", duration: 1 } })], 0.5));
  assert.ok(shape.n > 1000);
});

/* ---------- маски ---------- */

test("маски: стрелка часов, жалюзи, пиксели, линза", () => {
  const cx = W / 2;
  const cy = H / 2;
  // Полвхода стрелки (inOutCubic(0.5) = 0.5): открыта правая половина круга.
  const clock = frame([box({ in: { type: "clockWipe", duration: 1 } })], 0.5);
  assert.ok(alphaAt(clock, cx + 40, cy - 20) > 200 && alphaAt(clock, cx + 40, cy + 20) > 200);
  assert.equal(alphaAt(clock, cx - 40, cy), 0);
  // Жалюзи: в середине входа планки чередуются с просветами.
  const blinds = frame([box({ in: { type: "blinds", duration: 1 } })], 0.5);
  const row = Array.from({ length: 100 }, (_, i) => alphaAt(blinds, cx - 50 + i, cy) > 128);
  assert.ok(row.some(Boolean) && row.some((x) => !x));
  // Пиксели: часть блоков есть, часть нет; к концу — всё.
  const full = ink(frame([box()], 2)).n;
  const dis = ink(frame([box({ in: { type: "pixelDissolve", duration: 1 } })], 0.5)).n;
  assert.ok(dis > full * 0.2 && dis < full * 0.8, `${dis} из ${full}`);
  assert.equal(ink(frame([box({ in: { type: "pixelDissolve", duration: 1 } })], 1.2)).n, full);
  // Линза: в начале — круг в центре, угол квадрата закрыт.
  const lens = frame([box({ in: { type: "lensPop", duration: 1 } })], 0.2);
  assert.ok(alphaAt(lens, cx, cy) > 200);
  assert.equal(alphaAt(lens, cx - 45, cy - 45), 0);
  // Карточки и плитки рисуются частично в середине и целиком в конце; выход — назад.
  for (const type of ["cardFlip", "gridDoors", "mosaic", "fanOpen", "slats"]) {
    const n = ink(frame([box({ in: { type, duration: 1 } })], 0.5)).n;
    assert.ok(n > 0 && n < full, `${type}: ${n}`);
    assert.equal(ink(frame([box({ in: { type, duration: 1 } })], 1.5)).n, full, type);
    assert.equal(ink(frame([box({ out: { type, duration: 1 } })], 3.999)).n, 0, `${type} выход`);
  }
});

/* ---------- поведения ---------- */

test("поведения: орбита, маятник, резинка, стробоскоп, сердцебиение", () => {
  const still = ink(frame([box()], 1));
  // Кадр 270×480 — четверть опорного 1080×1920: 80 опорн. px = 20 px.
  const orbit = ink(frame([box({ loop: { type: "orbit" } })], Math.PI / 4)); // cos=0, sin=1: вниз на 80 px
  near(orbit.x0, still.x0, 1);
  assert.ok(orbit.y0 - still.y0 >= 18 && orbit.y0 - still.y0 <= 22, `${orbit.y0 - still.y0}`);
  const pend = ink(frame([box({ loop: { type: "pendulum" } })], Math.PI / 2 / 2.4)); // +25°
  assert.ok(pend.w > still.w + 20);
  const rubber = ink(frame([box({ loop: { type: "rubberBand" } })], Math.PI / 2 / 5)); // шире на 15 %, ниже на 15 %
  assert.ok(rubber.w > still.w * 1.1 && rubber.h < still.h * 0.9, `${rubber.w}×${rubber.h}`);
  assert.equal(ink(frame([box({ loop: { type: "strobe" } })], 0.1)).n, 0); // такт 1/6 с, виден первую четверть
  assert.equal(ink(frame([box({ loop: { type: "strobe" } })], 0.01)).n, still.n);
  const beat = ink(frame([box({ loop: { type: "heartbeat" } })], 0.15)); // пик первого удара: +20 %
  assert.ok(beat.w > still.w * 1.15);
  const ball = ink(frame([box({ loop: { type: "bouncingBall" } })], Math.PI / 2 / 3.2)); // вверх на 140 px
  assert.ok(still.y0 - ball.y0 >= 33 && still.y0 - ball.y0 <= 37, `${still.y0 - ball.y0}`);
  // amount 0 — на месте.
  assert.equal(ink(frame([box({ loop: { type: "orbit", amount: 0 } })], 0.3)).y0, still.y0);
  assert.ok(E.BEHAVIOR_NAMES.includes("figureEight") && E.MASK_KINDS.includes("cardFlip"));
});
