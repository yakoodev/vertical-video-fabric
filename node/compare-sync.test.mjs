// Часы сравнения версий в «Ленте» (frontend/src/lib/compareSync.ts).
import test from "node:test";
import assert from "node:assert/strict";
import { clampOffset, clockFrom, compareLength, compareMaster, correctDrift, sideAt } from "../frontend/src/lib/compareSync.ts";

test("сравнение длится до конца последнего ролика, ведёт он же", () => {
  assert.equal(compareLength({ durA: 10, durB: 14, offset: 0 }), 14);
  assert.equal(compareMaster({ durA: 10, durB: 14, offset: 0 }), "b");
  // Правый сдвинут на 6 с вперёд: ему осталось 8, дольше идёт левый.
  assert.equal(compareLength({ durA: 10, durB: 14, offset: 6 }), 10);
  assert.equal(compareMaster({ durA: 10, durB: 14, offset: 6 }), "a");
});

test("пока длительности неизвестны — ноль, а не NaN", () => {
  assert.equal(compareLength({ durA: NaN, durB: 0, offset: 0 }), 0);
});

test("ролик вне своего времени стоит на крайнем кадре", () => {
  const c = { durA: 10, durB: 4, offset: -2 };
  assert.deepEqual(sideAt(c, "b", 1), { time: 0, live: false });
  assert.deepEqual(sideAt(c, "b", 3), { time: 1, live: true });
  assert.deepEqual(sideAt(c, "b", 8), { time: 4, live: false });
  assert.deepEqual(sideAt(c, "a", 8), { time: 8, live: true });
});

test("время ведущего обратимо в общее", () => {
  const c = { durA: 5, durB: 20, offset: 1.5 };
  assert.equal(clockFrom(c, "b", sideAt(c, "b", 7).time), 7);
});

test("расхождение: кадр терпим, мелкое догоняем скоростью, крупное перематываем", () => {
  assert.equal(correctDrift(0.02).kind, "ok");
  assert.deepEqual(correctDrift(0.1), { kind: "rate", rate: 0.92 });
  assert.deepEqual(correctDrift(-0.1), { kind: "rate", rate: 1.08 });
  assert.equal(correctDrift(-1).kind, "seek");
});

test("сдвиг — сотые, не дальше 30 с", () => {
  assert.equal(clampOffset(0.30000000000000004), 0.3);
  assert.equal(clampOffset(99), 30);
});
