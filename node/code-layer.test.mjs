// Код-слой: покадровый рендер страницы нашими часами (node/code-layer.mjs): `node --test node/code-layer.test.mjs`.
// Страницу собирает сервис (app/code_layer.document_html); здесь — та же сборка с обвязкой app/code_layer_runtime.js.
// Нет Chromium — тест рендера пропускается (разбор аргументов проверяется всегда).
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs, renderCode, withFonts } from "./code-layer.mjs";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const CHROME = [
  process.env.SVG_CHROMIUM, "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome",
  "C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
].find((p) => p && existsSync(p));
const FFMPEG = spawnSync("ffmpeg", ["-version"], { encoding: "utf8" }).status === 0;

function page(body, props = {}) {
  const init = JSON.stringify({ id: "t", width: 40, height: 20, fps: 10, duration: 1, props });
  const runtime = readFileSync(join(ROOT, "app", "code_layer_runtime.js"), "utf8");
  return `<!doctype html><html><head><meta charset="utf-8"><style>html,body{margin:0;width:40px;height:20px;overflow:hidden;background:transparent}</style>` +
    `<script>window.__VVF_INIT=${init};</script><script>${runtime}</script></head><body>${body}</body></html>`;
}

/** RGBA пикселя PNG через ffmpeg (без зависимостей). */
function pixel(png, x, y) {
  const r = spawnSync("ffmpeg", ["-v", "error", "-i", png, "-vf", `crop=1:1:${x}:${y}`, "-f", "rawvideo", "-pix_fmt", "rgba", "-"]);
  return [...r.stdout.subarray(0, 4)];
}

test("аргументы и шрифты", () => {
  const o = parseArgs(["--in", "a.html", "--png-dir", "d", "--width", "5000", "--frames", "12", "--fonts-dir", "x", "--fonts-dir", "y"]);
  assert.equal(o.width, 2160);
  assert.equal(o.frames, 12);
  assert.equal(o.output, null);
  assert.deepEqual(o.fontsDirs, ["x", "y"]);
  assert.throws(() => parseArgs(["--in", "a.html"]), /--out/);
  assert.equal(withFonts("<head><b>", "@font-face{}"), "<head><style>@font-face{}</style><b>");
});

test("кадр — из t: прозрачный фон, альфа растёт по времени слоя, Math.random заглушён и замечен", { skip: !CHROME || !FFMPEG }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "vvf-code-test-"));
  try {
    const html = page(
      `<div id="b" style="position:absolute;left:20px;top:0;width:20px;height:20px;background:rgb(255,0,0)"></div>` +
        `<script>function render(t, props) { Math.random(); document.getElementById("b").style.opacity = String(Math.min(1, t * props.k)); }</script>`,
      { k: 2 },
    );
    writeFileSync(join(dir, "p.html"), html);
    const res = await renderCode({
      input: join(dir, "p.html"), output: null, pngDir: join(dir, "f"), width: 40, height: 20, fps: 10, frames: 4,
      crf: 18, fontsDirs: [], chrome: CHROME, ffmpeg: "ffmpeg", timeout: 60,
    });
    assert.equal(res.frames, 4);
    assert.deepEqual(res.violations, ["Math.random"]);
    const alphas = [0, 1, 2, 3].map((i) => pixel(join(dir, "f", `0000${i}.png`), 30, 10));
    assert.deepEqual(pixel(join(dir, "f", "00003.png"), 5, 10), [0, 0, 0, 0]); // фон прозрачный
    // t = 0, 0.1, 0.2, 0.3 → opacity 0, 0.2, 0.4, 0.6
    alphas.forEach((px, i) => assert.ok(Math.abs(px[3] - Math.round(255 * 0.2 * i)) <= 3, `кадр ${i}: ${px}`));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
