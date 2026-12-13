// Лист кадров текстовых аниматоров, масок-переходов и новых циклов: тот же движок, что превью (frontend/src/motion),
// собирается esbuild во временную папку. Запуск: `node tools/text_animators_sheet.mjs [выход.jpg]`
// (по умолчанию D:\vvf-offload\tmp\text_animators_sheet.jpg). Каждая строка — один пресет, столбцы — доли входа.
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { build } from "esbuild";
import { createCanvas, GlobalFonts } from "@napi-rs/canvas";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const OUT = process.argv[2] || "D:\\vvf-offload\\tmp\\text_animators_sheet.jpg";
GlobalFonts.registerFromPath(join(ROOT, "vendor", "fonts", "Montserrat-ExtraBold.ttf"), "Montserrat");

const tmp = mkdtempSync(join(tmpdir(), "vvf-tasheet-"));
const out = join(tmp, "engine.mjs");
await build({ entryPoints: [join(ROOT, "frontend", "src", "motion", "index.ts")], bundle: true, platform: "node", format: "esm", outfile: out, logLevel: "warning" });
const E = await import(pathToFileURL(out).href);

const W = 540; // кадр 1080×1920 вдвое меньше, режем полосу вокруг текста
const H = 960;
const CELL_H = 260;
const FRACS = [0.15, 0.35, 0.55, 0.8, 1];
const env = { width: W, height: H, getImage: () => null, createCanvas: (a, b) => createCanvas(a, b), defaultFont: "Montserrat" };

const text = (inAnim, extra = {}) => ({
  id: "t",
  type: "text",
  start: 0,
  end: 6,
  x: 0.5,
  y: 0.5,
  in: inAnim,
  props: { text: "Текст по буквам\nи словам", font: "Montserrat", weight: 800, size: 96, color: "#ffffff", stroke: { color: "#111111", width: 6 } },
  ...extra,
});
const card = (inAnim, extra = {}) => ({
  id: "c",
  type: "shape",
  start: 0,
  end: 6,
  x: 0.5,
  y: 0.5,
  in: inAnim,
  props: { kind: "rect", w: 760, h: 380, fill: "#ff5a36", radius: 28 },
  ...extra,
});

const rows = [];
for (const p of E.TEXT_ANIMATOR_PRESETS) rows.push({ label: `animator ${p.id}`, layer: text({ type: "animator", duration: 1.2, animator: { preset: p.id } }), dur: 1.2 });
rows.push({ label: "animator fadeUpChars, order random", layer: text({ type: "animator", duration: 1.2, animator: { preset: "fadeUpChars", order: "random", overlap: 0.3 } }), dur: 1.2 });
rows.push({ label: "animator riseWords, unit line, order backward", layer: text({ type: "animator", duration: 1.2, animator: { preset: "riseWords", unit: "line", order: "backward" } }), dur: 1.2 });
for (const m of E.MASK_KINDS) rows.push({ label: `in ${m}`, layer: card({ type: m, duration: 1 }), dur: 1 });
const loops = ["orbit", "figureEight", "pendulum", "heartbeat", "rubberBand", "bouncingBall", "strobe", "flicker"];
for (const l of loops) rows.push({ label: `loop ${l}`, layer: card({ type: "none" }, { loop: { type: l }, props: { kind: "rect", w: 300, h: 300, fill: "#3b82f6", radius: 28 } }), loopTimes: [0.2, 0.45, 0.7, 0.95, 1.2] });

const LABEL_W = 300;
const sheet = createCanvas(LABEL_W + W * FRACS.length, CELL_H * rows.length);
const g = sheet.getContext("2d");
g.fillStyle = "#0b0d12";
g.fillRect(0, 0, sheet.width, sheet.height);
rows.forEach((row, ri) => {
  g.fillStyle = "#e5e7eb";
  g.font = "bold 22px Montserrat";
  g.fillText(row.label, 12, ri * CELL_H + 40, LABEL_W - 20);
  const times = row.loopTimes ?? FRACS.map((f) => f * row.dur);
  times.forEach((t, ci) => {
    const cv = createCanvas(W, H);
    const ctx = cv.getContext("2d");
    ctx.fillStyle = (ri + ci) % 2 ? "#1f2937" : "#273244";
    ctx.fillRect(0, 0, W, H);
    E.drawFrame(ctx, { layers: [row.layer] }, t, env);
    g.drawImage(cv, 0, (H - CELL_H) / 2, W, CELL_H, LABEL_W + ci * W, ri * CELL_H, W, CELL_H);
    g.fillStyle = "#9ca3af";
    g.font = "16px Montserrat";
    g.fillText(row.loopTimes ? `t ${t.toFixed(2)} с` : `доля ${(t / row.dur).toFixed(2)}`, LABEL_W + ci * W + 8, ri * CELL_H + 20);
  });
});
mkdirSync(dirname(OUT), { recursive: true });
writeFileSync(OUT, sheet.toBuffer("image/jpeg", 82));
rmSync(tmp, { recursive: true, force: true });
console.log(`${OUT}: ${rows.length} строк`);
