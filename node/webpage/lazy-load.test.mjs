// Прокрутка перед снимком страницы (node/webpage/lazy-load.mjs) без браузера: `node --test node/webpage/lazy-load.test.mjs`
// (npm run test:webpage). Страница подменена: evaluate отвечает на высоту/прокрутку, idle — ожидание сети.
// Ленивые картинки настоящим Chromium проверяет tests/test_webpages.py (lazy.html).
import { test } from "node:test";
import assert from "node:assert/strict";
import { WAKE_LAZY, scrollThrough, waitImagesExpr } from "./lazy-load.mjs";

/** Подменённая страница: высота height(шаг), окно 800, запись прокруток и ожиданий сети. */
function fakePage(height, { slowIdleMs = 0 } = {}) {
  const log = { scrolls: [], idles: 0, woke: false };
  const evaluate = async (expr) => {
    if (expr === "innerHeight") return 800;
    if (expr.startsWith("Math.max(document.documentElement.scrollHeight")) return height(log.scrolls.length);
    const m = expr.match(/window\.scrollTo\(\{ top: (\d+)/);
    if (m) {
      log.scrolls.push(Number(m[1]));
      return true;
    }
    if (expr === WAKE_LAZY) {
      log.woke = true;
      return 3;
    }
    throw new Error(`неожиданный код: ${expr.slice(0, 60)}`);
  };
  const idle = async () => {
    log.idles++;
    if (slowIdleMs) await new Promise((r) => setTimeout(r, slowIdleMs));
    return true;
  };
  return { evaluate, idle, log };
}

test("доходит до низа шагами меньше экрана и возвращается наверх", async () => {
  const p = fakePage(() => 4000);
  const res = await scrollThrough(p.evaluate, p.idle, { maxHeight: 6000, stepPause: 0 });
  const down = p.log.scrolls.slice(0, -1);
  assert.equal(p.log.scrolls.at(-1), 0);
  assert.equal(down.at(-1), 3200); // низ: 4000 − экран
  for (let i = 1; i < down.length; i++) assert.ok(down[i] - down[i - 1] <= 800 && down[i] > down[i - 1]);
  assert.equal(res.steps, down.length);
  assert.equal(res.capped, null);
  assert.equal(res.woke, 3);
  assert.ok(p.log.woke && p.log.idles >= res.steps + 1);
});

test("бесконечная лента упирается в предел высоты", async () => {
  const p = fakePage((n) => 3000 + n * 1500);
  const res = await scrollThrough(p.evaluate, p.idle, { maxHeight: 6000, stepPause: 0 });
  assert.equal(res.capped, "height");
  assert.ok(Math.max(...p.log.scrolls) <= 6000 - 800);
});

test("и в предел времени", async () => {
  const p = fakePage(() => 1e6, { slowIdleMs: 30 });
  const t0 = Date.now();
  const res = await scrollThrough(p.evaluate, p.idle, { maxHeight: 1e6, budgetMs: 200, stepPause: 0 });
  assert.equal(res.capped, "time");
  assert.ok(Date.now() - t0 < 2000);
  assert.equal(p.log.scrolls.at(-1), 0);
});

test("короткая страница не листается", async () => {
  const p = fakePage(() => 600);
  const res = await scrollThrough(p.evaluate, p.idle, { stepPause: 0 });
  assert.equal(res.steps, 0);
  assert.deepEqual(p.log.scrolls, [0]);
});

test("код для страницы собирается выражениями", () => {
  assert.match(WAKE_LAZY, /^\(function wakeLazy/);
  assert.match(WAKE_LAZY, /"data-src"/);
  assert.match(waitImagesExpr(1234), /\(1234\)$/);
  // Код уходит в страницу текстом: он должен разбираться как выражение.
  assert.doesNotThrow(() => new Function(`return ${WAKE_LAZY.replace(/\)\(\{.*\}\)$/s, ")")}`));
});
