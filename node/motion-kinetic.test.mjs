// Шаблоны «Кинетика» (templates/kinetic.ts): слова по очереди без дыр, контраст текста, размеры под длинное слово,
// печатающая машина = пример код-слоя. `node --test node/motion-kinetic.test.mjs` (в `npm run test:motion`).
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { build } from "esbuild";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
let tmp, E, K;

before(async () => {
  tmp = mkdtempSync(join(tmpdir(), "vvf-kinetic-"));
  const load = async (entry, name) => {
    const out = join(tmp, name);
    await build({ entryPoints: [join(ROOT, "frontend", "src", "motion", entry)], bundle: true, platform: "node", format: "esm", outfile: out, logLevel: "warning" });
    return import(pathToFileURL(out).href);
  };
  E = await load("index.ts", "engine.mjs");
  K = await load("templates/kinetic.ts", "kinetic.mjs");
});
after(() => tmp && rmSync(tmp, { recursive: true, force: true }));

const texts = (r) => r.layers.filter((l) => l.type === "text");

test("слова-удары: идут встык до конца, фон под каждым свой, текст контрастен фону", () => {
  const r = E.buildTemplate("word-slam", { words: "раз| два |три||четыре", duration: 2 }, 1);
  const w = texts(r);
  const bg = r.layers.filter((l) => l.type === "shape");
  assert.deepEqual(w.map((l) => l.props.text), ["раз", "два", "три", "четыре"]);
  assert.equal(bg.length, 4);
  for (let i = 1; i < w.length; i++) assert.equal(w[i].start, w[i - 1].end);
  assert.ok(Math.abs(w[3].end - 3) < 1e-6);
  bg.forEach((b, i) => {
    assert.equal(w[i].props.color, K.inkOn(b.props.fill));
    if (i) assert.notEqual(b.props.fill, bg[i - 1].props.fill);
  });
  assert.deepEqual([K.inkOn("#FFFFFF"), K.inkOn("#111111"), K.inkOn("#1F4BFF")], ["#111111", "#FFFFFF", "#FFFFFF"]);
});

test("кегль падает под длинное слово, короткое упирается в потолок", () => {
  assert.equal(K.fitCaps("да", 900, 200), 200);
  assert.ok(K.fitCaps("невероятно", 900, 200) < 120);
});

test("плашка и слово на ней едут одинаково, старое слово уходит за кадр", () => {
  const r = E.buildTemplate("word-push", {}, 0);
  const by = (uid) => r.layers.find((l) => l.template?.uid === uid);
  assert.deepEqual(by("plate").keys.x, by("to").keys.x);
  assert.ok(by("from").keys.x.at(-1).v > 1.5);
  assert.ok(Math.abs(by("from").end - (by("plate").start + by("plate").keys.x[1].t)) < 1e-6);
  assert.ok(by("plate").keys.x.at(-1).v > 1.5, "лента уезжает вместе со словом");
  for (const l of E.buildTemplate("word-push", { hold: 10, duration: 0.5 }, 0).layers) {
    const ts = (l.keys?.x ?? []).map((k) => k.t);
    assert.deepEqual(ts, [...ts].sort((a, b) => a - b), `${l.name}: ключи по порядку`);
  }
});

test("подмена: у всех слов один кегль, эхо есть у каждого, кроме последнего", () => {
  const r = E.buildTemplate("word-swap", { words: "ночью|в метро|никогда" }, 0);
  const swap = r.layers.filter((l) => l.name.startsWith("Слово"));
  assert.equal(new Set(swap.map((l) => l.props.size)).size, 1);
  assert.equal(r.layers.filter((l) => l.name.startsWith("Эхо")).length, 4);
});

test("сообщение: всё в одной группе, пузырь приколот к тексту; без реакции слоя реакции нет", () => {
  const r = E.buildTemplate("spring-message", {}, 2);
  const group = r.layers.find((l) => l.type === "group");
  assert.ok(r.layers.filter((l) => l !== group).every((l) => l.parent === group.id));
  assert.equal(r.layers.find((l) => l.template.uid === "bubble").pin.to, "text");
  assert.equal(E.buildTemplate("spring-message", { reaction: " ", name: " " }, 0).layers.filter((l) => l.type === "emoji").length, 0);
});

test("стикеры: не больше десяти, ни один не лёг на слово", () => {
  const r = E.buildTemplate("sticker-burst", { stickers: "🔥🎮😱⚡🎧🚀👾🤖💥🎉🍕❤️" }, 0);
  const st = r.layers.filter((l) => l.type === "emoji");
  assert.equal(st.length, 10);
  for (const l of st) assert.ok(Math.abs(l.y - 0.42) > 0.1 && l.x > 0.1 && l.x < 0.9, l.name);
});

test("программа упала: окна закрыты синим экраном, сбой ровно на стыке", () => {
  const r = E.buildTemplate("app-crash", {}, 0);
  const screen = r.layers.find((l) => l.name === "Экран сбоя");
  for (const w of r.layers.filter((l) => l.type === "ui")) assert.equal(w.end, screen.start);
  const fx = r.layers.find((l) => l.name === "Сбой");
  assert.ok(fx.start < screen.start && fx.end > screen.start);
});

test("печатающая машина: страница и манифест — те же, что в примере код-слоя; фраза допечатана до конца слоя", () => {
  const src = (ext) => readFileSync(join(ROOT, "assets", "code_layers", `type_machine.${ext}`), "utf8").replace(/\r\n/g, "\n");
  const l = E.buildTemplate("type-machine", { text: "привет", duration: 4 }, 1).layers[0];
  assert.equal(l.props.html, src("html"), "пересобери: node node/gen-type-machine.mjs");
  assert.deepEqual(l.props.manifest, JSON.parse(src("json")).manifest);
  assert.equal(l.props.values.text, "привет");
  assert.ok(0.3 + l.props.values.type_s <= 4 - 0.75);
  const wide = E.buildTemplate("type-machine", {}, 0, "16:9").layers[0];
  assert.deepEqual([wide.props.w, wide.props.h, wide.scale], [1920, 1080, 1], "в горизонтали страница на весь кадр");
});
