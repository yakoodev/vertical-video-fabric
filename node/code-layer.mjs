#!/usr/bin/env node
/**
 * Код-слой («мотив», docs/motion/code-layer.md) → WebM VP9 с альфой, покадрово нашими часами.
 *
 * Страницу (CSP без сети, обвязка app/code_layer_runtime.js, страница агента) собирает сервис
 * (app/code_layer.document_html). Здесь: headless Chromium по CDP (обвязка из svg-to-webm.mjs), шрифты сервиса
 * @font-face по семействам, что упомянуты в странице, `__vvfCode.ready()` (setup страницы и шрифты), затем на
 * каждый кадр i — `__vvfCode.seek(i / fps)` (render(t) + перемотка CSS-анимаций на t) и снимок PNG с прозрачным
 * фоном в ffmpeg. Реального времени нет: тяжёлая страница просто считается дольше, кадров ровно --frames.
 *
 * node node/code-layer.mjs --in page.html --out a.webm --width W --height H [--fps 30] [--frames N]
 *   [--fonts-dir DIR]… [--chrome PATH] [--ffmpeg ffmpeg] [--timeout 300] [--crf 18] [--png-dir DIR]
 *
 * --png-dir — кадры ещё и PNG-файлами (проверка глазами и тесты).
 * stdout — одна строка JSON {ok, frames, width, height, fps, violations}; код 0 — готово, 2 — аргументы, 1 — прочее.
 */
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { Cdp, encoderArgs, findChrome, fontFaces, launchChrome, write } from "./svg-to-webm.mjs";

class UsageError extends Error {}

export function parseArgs(argv) {
  const out = { fontsDirs: [] };
  for (let i = 0; i < argv.length; i++) {
    const tok = argv[i];
    if (!tok.startsWith("--")) throw new UsageError(`лишний аргумент ${tok}`);
    let [key, value] = tok.slice(2).split(/=(.*)/s, 2);
    if (value === undefined) {
      value = argv[++i];
      if (value === undefined) throw new UsageError(`--${key}: нужно значение`);
    }
    if (key === "fonts-dir") out.fontsDirs.push(value);
    else out[key.replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = value;
  }
  if (!out.in || (!out.out && !out.pngDir)) throw new UsageError("нужны --in page.html и --out a.webm (или --png-dir)");
  const num = (name, def, lo, hi) => {
    if (out[name] === undefined) return def;
    const n = Number(out[name]);
    if (!Number.isFinite(n)) throw new UsageError(`--${name}: не число`);
    return Math.max(lo, Math.min(hi, n));
  };
  return {
    input: resolve(out.in),
    output: out.out ? resolve(out.out) : null,
    pngDir: out.pngDir ? resolve(out.pngDir) : null,
    width: Math.round(num("width", 1080, 16, 2160)),
    height: Math.round(num("height", 600, 16, 2160)),
    fps: Math.round(num("fps", 30, 1, 60)),
    frames: Math.round(num("frames", 120, 1, 3600)),
    crf: Math.round(num("crf", 18, 0, 63)),
    fontsDirs: out.fontsDirs,
    chrome: out.chrome || process.env.SVG_CHROMIUM || process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || "",
    ffmpeg: out.ffmpeg || "ffmpeg",
    timeout: num("timeout", 300, 10, 3600),
  };
}

/** Шрифты сервиса — сразу после <head> страницы (CSP страницы пускает font-src file:). */
export function withFonts(html, css) {
  if (!css) return html;
  return html.replace(/<head>/i, `<head><style>${css}</style>`);
}

export async function renderCode(opts, log = () => {}) {
  const raw = readFileSync(opts.input, "utf8");
  const { width, height, fps, frames } = opts;
  const work = mkdtempSync(join(tmpdir(), "vvf-code-"));
  const page = join(work, "page.html");
  writeFileSync(page, withFonts(raw, fontFaces(raw, opts.fontsDirs)), "utf8");
  if (opts.pngDir) mkdirSync(opts.pngDir, { recursive: true });

  const chrome = launchChrome(findChrome(opts.chrome), join(work, "profile"));
  let chromeErr = "";
  chrome.stderr.on("data", (d) => {
    chromeErr = (chromeErr + d.toString()).slice(-2000);
  });
  const cdp = new Cdp(chrome);
  let ff = null;
  let ffErr = "";
  let ffDone = Promise.resolve(0);
  if (opts.output) {
    ff = spawn(opts.ffmpeg, encoderArgs(fps, opts.crf, opts.output), { stdio: ["pipe", "ignore", "pipe"], windowsHide: true });
    ff.stderr.on("data", (d) => {
      ffErr = (ffErr + d.toString()).slice(-2000);
    });
    ffDone = new Promise((r) => ff.on("close", (code) => r(code)));
    ff.on("error", (err) => {
      ffErr += String(err.message || err);
    });
  }
  const timer = setTimeout(() => cdp.fail(new Error(`не уложились в ${opts.timeout} с`)), opts.timeout * 1000);
  let violations = [];
  try {
    const { targetId } = await cdp.send("Target.createTarget", { url: "about:blank" });
    const { sessionId } = await cdp.send("Target.attachToTarget", { targetId, flatten: true });
    const s = (method, params) => cdp.send(method, params, sessionId);
    await s("Page.enable");
    await s("Runtime.enable");
    await s("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
    await s("Emulation.setDefaultBackgroundColorOverride", { color: { r: 0, g: 0, b: 0, a: 0 } });
    const loaded = cdp.once("Page.loadEventFired", sessionId);
    await s("Page.navigate", { url: pathToFileURL(page).href });
    await loaded;
    const evaluate = async (expression) => {
      const r = await s("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
      if (r.exceptionDetails) throw new Error(`страница: ${r.exceptionDetails.exception?.description?.split("\n")[0] || r.exceptionDetails.text}`);
      return r.result?.value;
    };
    const ready = await evaluate("window.__vvfCode ? window.__vvfCode.ready() : Promise.reject(new Error('нет обвязки код-слоя'))");
    if (!ready?.render) throw new Error("страница не объявила render(t)");
    log(`code ${width}×${height}, ${fps} fps, ${frames} кадров`);
    for (let i = 0; i < frames; i++) {
      await evaluate(`window.__vvfCode.seek(${(i / fps).toFixed(6)})`);
      const shot = await s("Page.captureScreenshot", {
        format: "png", fromSurface: true, captureBeyondViewport: false,
        clip: { x: 0, y: 0, width, height, scale: 1 },
      });
      const buf = Buffer.from(shot.data, "base64");
      if (ff) await write(ff.stdin, buf);
      if (opts.pngDir) writeFileSync(join(opts.pngDir, `${String(i).padStart(5, "0")}.png`), buf);
      if ((i + 1) % 30 === 0 || i + 1 === frames) log(`progress ${i + 1}/${frames}`);
    }
    violations = (await evaluate("window.__vvfCode.violations()")) || [];
    try {
      await cdp.send("Browser.close");
    } catch {
      /* браузер мог уже закрыться */
    }
  } catch (err) {
    if (ff) ff.stdin.destroy();
    throw new Error(`${err.message}${chromeErr && /error|fail/i.test(chromeErr) ? ` (браузер: ${chromeErr.trim().split("\n").slice(-2).join(" ")})` : ""}`);
  } finally {
    clearTimeout(timer);
    if (chrome.exitCode === null) chrome.kill();
    if (ff) ff.stdin.end();
    await new Promise((r) => (chrome.exitCode !== null ? r() : chrome.once("exit", r)));
    try {
      rmSync(work, { recursive: true, force: true, maxRetries: 3, retryDelay: 200 });
    } catch {
      /* профиль браузера на Windows отпускается не сразу */
    }
  }
  const code = await ffDone;
  if (code !== 0) throw new Error(`ffmpeg: ${ffErr.trim() || `код ${code}`}`);
  return { ok: true, frames, width, height, fps, violations };
}

async function main() {
  let opts;
  try {
    opts = parseArgs(process.argv.slice(2));
  } catch (err) {
    process.stderr.write(`${err.message}\n`);
    process.exit(2);
  }
  try {
    const res = await renderCode(opts, (m) => process.stderr.write(`${m}\n`));
    process.stdout.write(JSON.stringify(res) + "\n");
  } catch (err) {
    process.stderr.write(`code-layer: ${err.message}\n`);
    process.exit(1);
  }
}

if (import.meta.url === pathToFileURL(process.argv[1] || "").href) void main();
