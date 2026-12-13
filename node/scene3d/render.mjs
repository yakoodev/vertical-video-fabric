#!/usr/bin/env node
/**
 * Рендер 3D-сцены (node/scene3d/src, бандл dist/scene3d.js) в mp4: headless Chromium рисует
 * каждый кадр WebGL как функцию времени t = i/fps (реального времени нет), кадр уходит в ffmpeg
 * (image2pipe). Кадры делятся на куски, куски считаются параллельно отдельными браузерами в свои
 * сегменты (одинаковые параметры x264), сегменты склеиваются без перекодирования (concat -c copy).
 *
 * Браузер — системный (как node/svg-to-webm.mjs: своя обвязка CDP через --remote-debugging-pipe,
 * без зависимостей). WebGL — SwiftShader (программный, одинаковый на сервере и локально) или GPU
 * (--gl gpu, быстрее на машине с видеокартой). Сеть браузеру закрыта: страница, бандл и модели
 * паков отдаются через CDP Fetch из разрешённых каталогов (только чтение, без выхода за каталог).
 *
 * node node/scene3d/render.mjs --spec scene.json --out out.mp4 [--packs vendor/packs] [--workers 3]
 *   [--fps 30] [--duration 9] [--frames A:B] [--preview 0,2.5,5 --preview-dir DIR] [--inspect T] [--inspect-list T1,T2,…]
 *   [--gl swiftshader|gpu] [--format jpeg|png] [--quality 92] [--crf 18] [--chrome PATH] [--ffmpeg ffmpeg]
 *   [--anim-log FILE.jsonl — журнал кадров слоя анимации: линия действия героев и видимые 2D-эффекты, строка на кадр]
 *   [--shot auto|cdp|canvas — снимок кадра: auto — с холстов страницы (toDataURL, в ~100 раз быстрее снимка экрана), если
 *    страница из одних холстов, иначе Page.captureScreenshot; cdp — всегда снимок экрана]
 *   [--timing-log FILE.jsonl — время кадра (мс): render (страница: update / draw / probe), shot (снимок), строка на кадр;
 *    сводка — в ответе (timing: среднее и 95-й перцентиль по частям)]
 *   [--canvas2d cpu|gpu — 2D-холст кадра; по умолчанию cpu при SwiftShader: GPU-2D через программный GL в 3–4 раза
 *    медленнее (13.11, 3D-серия 4: 5 с на кадр против 1,4 с), картинка та же]
 *   [--timeout 1800] [--site DIR — скриншоты сайта для телефона «site», отдаются как /site/…]
 *   [--plates DIR — кадры подложки (комната 3D-пресета за VRM-героиней), отдаются как /plates/…]
 *   [--models DIR — библиотека вещей (manifest.json + <категория>/<slug>.glb, docs/3d/models.md), отдаётся как /models3d/…;
 *    по умолчанию SCENE3D_MODELS_DIR или DATA_DIR/runtime/models3d]
 *   [--cc0 DIR — CC0-ассеты Poly Haven/ambientCG (tools/cc0_assets.py), отдаются как /cc0/…; по умолчанию
 *    SCENE3D_CC0_DIR или DATA_DIR/runtime/cc0]
 *
 * stdout — одна строка JSON {ok, frames, fps, duration, width, height, segments, black_frames,
 * luma_min, seconds, warnings, presence?, retried} (превью: {ok, previews: [...]}, inspect: {ok, inspect}).
 * Код выхода 0 — готово, 2 — ошибка аргументов, 3 — чёрные кадры, 4 — кадр без модели или потерян контекст GPU
 * (кусок уже переснят один раз, см. frameProblem), 1 — прочие.
 */
import { spawn } from "node:child_process";
import { cpus } from "node:os";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, extname, join, resolve, sep } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "..", "..");
export const ORIGIN = "http://scene3d.local";

class UsageError extends Error {}

export function parseArgs(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i++) {
    const tok = argv[i];
    if (!tok.startsWith("--")) throw new UsageError(`лишний аргумент ${tok}`);
    let [key, value] = tok.slice(2).split(/=(.*)/s, 2);
    if (value === undefined) {
      value = argv[++i];
      if (value === undefined) throw new UsageError(`--${key}: нужно значение`);
    }
    out[key.replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = value;
  }
  if (!out.spec) throw new UsageError("нужен --spec scene.json");
  if (!out.out && !out.preview && out.inspect === undefined && !out.inspectList) throw new UsageError("нужен --out out.mp4 (или --preview / --inspect)");
  const num = (name, def, lo, hi) => {
    if (out[name] === undefined) return def;
    const n = Number(out[name]);
    if (!Number.isFinite(n)) throw new UsageError(`--${name}: не число`);
    return Math.max(lo, Math.min(hi, n));
  };
  let frames = null;
  if (out.frames) {
    const m = String(out.frames).match(/^(\d+):(\d+)$/);
    if (!m || Number(m[2]) <= Number(m[1])) throw new UsageError("--frames A:B (B > A)");
    frames = [Number(m[1]), Number(m[2])];
  }
  const previews = out.preview ? String(out.preview).split(",").map((s) => Number(s.trim())).filter((n) => Number.isFinite(n) && n >= 0) : null;
  if (out.preview && !previews.length) throw new UsageError("--preview: список секунд через запятую");
  const format = out.format || "jpeg";
  if (!["jpeg", "png"].includes(format)) throw new UsageError("--format jpeg|png");
  const gl = out.gl || process.env.SCENE3D_GL || "swiftshader";
  if (!["swiftshader", "gpu"].includes(gl)) throw new UsageError("--gl swiftshader|gpu");
  // Постобработка: full — всё; lite — без затенения щелей и глубины резкости (на CPU/SwiftShader вдвое быстрее);
  // off — без постобработки. По умолчанию: GPU — full, SwiftShader — lite.
  const post = out.post || process.env.SCENE3D_POST || (gl === "gpu" ? "full" : "lite");
  if (!["full", "lite", "off"].includes(post)) throw new UsageError("--post full|lite|off");
  const canvas2d = out.canvas2d || process.env.SCENE3D_CANVAS2D || (gl === "gpu" ? "gpu" : "cpu");
  if (!["cpu", "gpu"].includes(canvas2d)) throw new UsageError("--canvas2d cpu|gpu");
  // Снимок кадра: auto — с холстов страницы, если она из одних холстов (быстро), иначе снимок экрана; cdp — всегда
  // снимок экрана (Page.captureScreenshot); canvas — только с холстов (ошибка, если нельзя).
  const shot = out.shot || process.env.SCENE3D_SHOT || "auto";
  if (!["auto", "cdp", "canvas"].includes(shot)) throw new UsageError("--shot auto|cdp|canvas");
  return {
    spec: resolve(out.spec),
    output: out.out ? resolve(out.out) : null,
    packs: resolve(out.packs || process.env.MOTION_PACKS_DIR || join(ROOT, "vendor", "packs")),
    site: out.site ? resolve(out.site) : null,
    plates: out.plates ? resolve(out.plates) : null,
    models: defaultModelsDir(out.models),
    cc0: defaultCc0Dir(out.cc0),
    bundle: resolve(out.bundle || join(HERE, "dist", "scene3d.js")),
    workers: Math.round(num("workers", Math.max(1, Math.min(4, Math.floor(cpus().length / 4))), 1, 16)),
    fps: out.fps !== undefined ? Math.round(num("fps", 30, 1, 60)) : null,
    duration: out.duration !== undefined ? num("duration", 5, 0.04, 600) : null,
    frames,
    previews,
    previewDir: out.previewDir ? resolve(out.previewDir) : null,
    inspect: out.inspect !== undefined ? num("inspect", 0, 0, 600) : null,
    // --inspect-list 1.5,3,7.2 — то же для многих t одним браузером (проверка кадров клипа: видно ли героев).
    inspectList: out.inspectList ? String(out.inspectList).split(",").map(Number).filter(Number.isFinite) : null,
    gl,
    post,
    canvas2d,
    format,
    quality: Math.round(num("quality", 92, 50, 100)),
    crf: Math.round(num("crf", 18, 0, 51)),
    chrome: out.chrome || process.env.SCENE3D_CHROMIUM || process.env.SVG_CHROMIUM || process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || "",
    ffmpeg: out.ffmpeg || "ffmpeg",
    animLog: out.animLog ? resolve(out.animLog) : null,
    timingLog: out.timingLog ? resolve(out.timingLog) : null,
    shot,
    timeout: num("timeout", 1800, 10, 24 * 3600),
  };
}

/** Каталог CC0-ассетов: явный, SCENE3D_CC0_DIR, DATA_DIR/runtime/cc0, иначе data/runtime/cc0 репозитория. */
export function defaultCc0Dir(explicit) {
  if (explicit) return resolve(explicit);
  if (process.env.SCENE3D_CC0_DIR) return resolve(process.env.SCENE3D_CC0_DIR);
  return resolve(process.env.DATA_DIR || join(ROOT, "data"), "runtime", "cc0");
}

/** Каталог библиотеки вещей: явный, SCENE3D_MODELS_DIR, DATA_DIR/runtime/models3d, иначе data/runtime/models3d репозитория. */
export function defaultModelsDir(explicit) {
  if (explicit) return resolve(explicit);
  if (process.env.SCENE3D_MODELS_DIR) return resolve(process.env.SCENE3D_MODELS_DIR);
  return resolve(process.env.DATA_DIR || join(ROOT, "data"), "runtime", "models3d");
}

/* ---------- раздача файлов странице (CDP Fetch) ---------- */

const MIME = {
  ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".json": "application/json",
  ".glb": "model/gltf-binary", ".vrm": "model/gltf-binary", ".vrma": "model/gltf-binary", ".gltf": "model/gltf+json", ".bin": "application/octet-stream",
  ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".ktx2": "image/ktx2",
  ".hdr": "image/vnd.radiance", ".ttf": "font/ttf", ".otf": "font/otf", ".svg": "image/svg+xml",
};

/** Что отдаётся из каталога CC0: манифесты, карты, HDRI, glTF с вложениями. */
const CC0_EXT = new Set([".json", ".jpg", ".jpeg", ".png", ".hdr", ".gltf", ".bin"]);

/** Файл внутри каталога base или null (никаких «..», абсолютных путей и выхода по симлинку за каталог). */
export function safeJoin(base, rel) {
  let decoded;
  try {
    decoded = decodeURIComponent(rel);
  } catch {
    return null;
  }
  if (!decoded || decoded.includes("\0") || decoded.split(/[\\/]/).some((p) => p === ".." || p === "")) return null;
  const full = resolve(base, decoded);
  if (!full.startsWith(resolve(base) + sep)) return null;
  return full;
}

export function pageHtml(width, height) {
  return `<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;padding:0;width:${width}px;height:${height}px;overflow:hidden;background:#000}
canvas{display:block;width:${width}px;height:${height}px}
</style></head><body><canvas id="c" width="${width}" height="${height}"></canvas>
<script src="${ORIGIN}/engine/scene3d.js"></script></body></html>`;
}

/** Ответ на запрос страницы: {status, body(Buffer), mime}. */
export function serve(url, ctx) {
  if (!url.startsWith(ORIGIN + "/")) return { status: 403 };
  const path = url.slice(ORIGIN.length).split(/[?#]/)[0];
  if (path === "/index.html") return { status: 200, body: Buffer.from(pageHtml(ctx.width, ctx.height)), mime: MIME[".html"] };
  if (path === "/engine/scene3d.js") return { status: 200, body: readFileSync(ctx.bundle), mime: MIME[".js"] };
  if (path.startsWith("/fonts/")) {
    // Шрифты интерфейса экранов и слоёв поверх кадра (ui.ts) — из vendor/fonts репозитория.
    const file = safeJoin(ctx.fonts || join(ROOT, "vendor", "fonts"), path.slice("/fonts/".length));
    const mime = file && MIME[extname(file).toLowerCase()];
    if (!file || !mime || !mime.startsWith("font/") || !existsSync(file) || !statSync(file).isFile()) return { status: 404 };
    return { status: 200, body: readFileSync(file), mime };
  }
  if (path.startsWith("/site/")) {
    // Скриншоты сайта (телефон «site»): только картинки из каталога --site.
    const file = ctx.site && safeJoin(ctx.site, path.slice("/site/".length));
    const mime = file && MIME[extname(file).toLowerCase()];
    if (!file || !mime || !mime.startsWith("image/") || !existsSync(file) || !statSync(file).isFile()) return { status: 404 };
    return { status: 200, body: readFileSync(file), mime };
  }
  if (path.startsWith("/plates/")) {
    // Кадры подложки (комната 3D-пресета, отрисованная отдельно той же камерой): только картинки из --plates.
    const file = ctx.plates && safeJoin(ctx.plates, path.slice("/plates/".length));
    const mime = file && MIME[extname(file).toLowerCase()];
    if (!file || !mime || !mime.startsWith("image/") || !existsSync(file) || !statSync(file).isFile()) return { status: 404 };
    return { status: 200, body: readFileSync(file), mime };
  }
  if (path.startsWith("/models3d/")) {
    // Библиотека вещей: только manifest.json и модели .glb из --models (нет каталога — 404, сцена берёт замену).
    const file = ctx.models && safeJoin(ctx.models, path.slice("/models3d/".length));
    const ext = file && extname(file).toLowerCase();
    if (!file || !(ext === ".glb" || (ext === ".json" && file.endsWith("manifest.json"))) || !existsSync(file) || !statSync(file).isFile()) return { status: 404 };
    return { status: 200, body: readFileSync(file), mime: MIME[ext] };
  }
  if (path.startsWith("/cc0/")) {
    // CC0-ассеты (tools/cc0_assets.py): manifest.json, карты, .hdr, .gltf/.bin из --cc0 (нет каталога — 404, сцена берёт замену).
    const file = ctx.cc0 && safeJoin(ctx.cc0, path.slice("/cc0/".length));
    const ext = file && extname(file).toLowerCase();
    if (!file || !CC0_EXT.has(ext) || (ext === ".json" && !file.endsWith("manifest.json")) || !existsSync(file) || !statSync(file).isFile()) return { status: 404 };
    return { status: 200, body: readFileSync(file), mime: MIME[ext] };
  }
  if (path.startsWith("/packs/") || path.startsWith("/assets/")) {
    // /assets/ — встроенные модели движка (node/scene3d/assets), /packs/ — скачанные паки.
    const assets = path.startsWith("/assets/");
    const file = safeJoin(assets ? join(HERE, "assets") : ctx.packs, path.slice(assets ? "/assets/".length : "/packs/".length));
    const mime = file && MIME[extname(file).toLowerCase()];
    if (!file || !mime || !existsSync(file) || !statSync(file).isFile()) return { status: 404 };
    return { status: 200, body: readFileSync(file), mime };
  }
  return { status: 404 };
}

/* ---------- Chromium по CDP (--remote-debugging-pipe) ---------- */

const CHROME_CANDIDATES = [
  "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome", "/usr/bin/google-chrome-stable",
  "C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
];

export function findChrome(explicit) {
  if (explicit) {
    if (!existsSync(explicit)) throw new Error(`браузер не найден: ${explicit}`);
    return explicit;
  }
  const hit = CHROME_CANDIDATES.find((p) => existsSync(p));
  if (!hit) throw new Error("нет headless Chromium: задай SCENE3D_CHROMIUM (в образе сервиса — /usr/bin/chromium)");
  return hit;
}

export class Cdp {
  constructor(proc) {
    this.proc = proc;
    this.seq = 0;
    this.pending = new Map();
    this.listeners = new Map();
    this.chunks = [];
    this.dead = null;
    proc.stdio[4].on("data", (chunk) => this.onData(chunk));
    proc.on("exit", (code) => this.fail(new Error(`браузер завершился (код ${code})`)));
    proc.on("error", (err) => this.fail(err));
  }
  fail(err) {
    if (this.dead) return;
    this.dead = err;
    for (const p of this.pending.values()) p.reject(err);
    this.pending.clear();
  }
  onData(chunk) {
    // Сообщения разделены \0; большие ответы (скриншоты) приходят кусками — собираем буфером.
    let start = 0;
    for (let i = 0; i < chunk.length; i++) {
      if (chunk[i] !== 0) continue;
      this.chunks.push(chunk.subarray(start, i));
      const raw = Buffer.concat(this.chunks).toString("utf8");
      this.chunks = [];
      start = i + 1;
      let msg;
      try {
        msg = JSON.parse(raw);
      } catch {
        continue;
      }
      if (msg.id && this.pending.has(msg.id)) {
        const p = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) p.reject(new Error(`${p.method}: ${msg.error.message}`));
        else p.resolve(msg.result || {});
      } else if (msg.method) {
        for (const fn of this.listeners.get(msg.method) || []) fn(msg.params || {}, msg.sessionId);
      }
    }
    if (start < chunk.length) this.chunks.push(chunk.subarray(start));
  }
  on(method, fn) {
    if (!this.listeners.has(method)) this.listeners.set(method, []);
    this.listeners.get(method).push(fn);
  }
  once(method, sessionId) {
    return new Promise((resolve) => {
      const fn = (params, sid) => {
        if (sessionId && sid !== sessionId) return;
        this.listeners.set(method, (this.listeners.get(method) || []).filter((f) => f !== fn));
        resolve(params);
      };
      this.on(method, fn);
    });
  }
  send(method, params = {}, sessionId) {
    if (this.dead) return Promise.reject(this.dead);
    const id = ++this.seq;
    const msg = JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) });
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject, method });
      this.proc.stdio[3].write(msg + "\0");
    });
  }
}

export function chromeArgs(profile, gl, canvas2d = gl === "gpu" ? "gpu" : "cpu") {
  const args = [
    "--headless=new", "--remote-debugging-pipe", `--user-data-dir=${profile}`, "--no-first-run",
    "--no-default-browser-check", "--disable-extensions", "--disable-background-networking", "--disable-sync",
    "--disable-component-update", "--disable-default-apps", "--disable-dev-shm-usage", "--no-sandbox",
    "--hide-scrollbars", "--mute-audio", "--force-color-profile=srgb", "--ignore-gpu-blocklist",
    "--disable-background-timer-throttling", "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows",
    "--host-resolver-rules=MAP * ~NOTFOUND", "about:blank",
  ];
  if (gl === "gpu") args.splice(1, 0, "--enable-gpu", "--use-angle=default");
  else args.splice(1, 0, "--use-angle=swiftshader", "--enable-unsafe-swiftshader");
  // 2D-холст кадра на CPU (Skia): под SwiftShader GPU-2D (размытия, drawImage WebGL-холста) — главный тормоз кадра.
  if (canvas2d === "cpu") args.splice(1, 0, "--disable-accelerated-2d-canvas");
  return args;
}

/**
 * Шум stderr headless Chromium в контейнере: dbus/systemd, шрифты, звук, железо — к сцене отношения не имеет и
 * в тексте ошибки только прячет причину (агенты видели dbus вместо «нет клипа мокапа …»).
 */
const CHROME_NOISE = /dbus|org\.freedesktop|bus\.cc|object_proxy|Fontconfig|alsa|pulse|udev|libva|vaapi|bluez|floss|gtk|crashpad|sandbox|oom_|ozone|xdg|inotify|gcm|update_notifier|DevTools listening|^\s*$/i;

/** Значимые строки stderr браузера (без шума); пусто — нечего сказать. */
export function chromeErrorTail(stderr, max = 2) {
  const lines = String(stderr || "").split("\n").map((l) => l.trim()).filter((l) => l && !CHROME_NOISE.test(l));
  return lines.filter((l) => /error|fail|fatal|crash/i.test(l)).slice(-max);
}

/**
 * Исключение страницы → одна строка: сообщение (первая строка description) и первый кадр стека из бандла.
 * «Error: нет клипа мокапа cmu/clips/sit.json (404) (в scene3d.js:5041)» вместо стека, обрезанного посередине.
 */
export function pageErrorText(description) {
  const lines = String(description ?? "").split("\n").map((l) => l.trim()).filter(Boolean);
  const msg = lines.find((l) => !l.startsWith("at ")) || lines[0] || "неизвестная ошибка страницы";
  const frame = lines.find((l) => l.startsWith("at "));
  const where = frame && frame.match(/\/([^/()\s]+\.js:\d+)(?::\d+)?\)?$/);
  return where ? `${msg} (в ${where[1]})` : msg;
}

/** Режим постобработки к спеке (копия): lite — без AO и DOF, off — без постобработки. */
export function applyPostMode(spec, mode) {
  const post = spec?.environment?.post;
  if (!post || !mode || mode === "full") return spec;
  const env = { ...spec.environment };
  if (mode === "off") delete env.post;
  else env.post = { ...post, ao: 0, dof: false };
  return { ...spec, environment: env };
}

/** Браузер со страницей сцены, загруженной и готовой: {render(t), shot(), inspect(t), close()}. */
export async function openScene(opts, spec, log = () => {}) {
  spec = applyPostMode(spec, opts.post);
  const width = spec.width || 1080, height = spec.height || 1920;
  if (!existsSync(opts.bundle)) throw new Error(`нет бандла ${opts.bundle}: npm run build:scene3d`);
  const work = mkdtempSync(join(tmpdir(), "vvf-scene3d-"));
  const chrome = spawn(findChrome(opts.chrome), chromeArgs(join(work, "profile"), opts.gl, opts.canvas2d), { stdio: ["ignore", "ignore", "pipe", "pipe", "pipe"], windowsHide: true });
  let chromeErr = "";
  chrome.stderr.on("data", (d) => {
    chromeErr = (chromeErr + d.toString()).slice(-3000);
  });
  const cdp = new Cdp(chrome);
  const ctx = { width, height, bundle: opts.bundle, packs: opts.packs, site: opts.site, plates: opts.plates, models: opts.models ?? defaultModelsDir(), cc0: opts.cc0 ?? defaultCc0Dir() };
  const consoleLines = [];
  const close = async () => {
    try {
      await cdp.send("Browser.close");
    } catch {
      /* уже закрыт */
    }
    if (chrome.exitCode === null) chrome.kill();
    await new Promise((r) => (chrome.exitCode !== null ? r() : chrome.once("exit", r)));
    try {
      rmSync(work, { recursive: true, force: true, maxRetries: 3, retryDelay: 200 });
    } catch {
      /* профиль на Windows отпускается не сразу */
    }
  };
  try {
    const { targetId } = await cdp.send("Target.createTarget", { url: "about:blank" });
    const { sessionId } = await cdp.send("Target.attachToTarget", { targetId, flatten: true });
    const s = (method, params) => cdp.send(method, params, sessionId);
    cdp.on("Fetch.requestPaused", (p, sid) => {
      if (sid !== sessionId) return;
      let res;
      try {
        res = serve(p.request.url, ctx);
      } catch (err) {
        res = { status: 500, body: Buffer.from(String(err)) };
      }
      if (res.status === 403) {
        s("Fetch.failRequest", { requestId: p.requestId, errorReason: "BlockedByClient" }).catch(() => {});
        return;
      }
      s("Fetch.fulfillRequest", {
        requestId: p.requestId, responseCode: res.status,
        responseHeaders: [{ name: "Content-Type", value: res.mime || "text/plain" }, { name: "Access-Control-Allow-Origin", value: "*" }],
        body: (res.body || Buffer.alloc(0)).toString("base64"),
      }).catch(() => {});
    });
    cdp.on("Runtime.consoleAPICalled", (p, sid) => {
      if (sid !== sessionId) return;
      const text = (p.args || []).map((a) => a.value ?? a.description ?? "").join(" ");
      consoleLines.push(`${p.type}: ${text}`.slice(0, 400));
      if (consoleLines.length > 50) consoleLines.shift();
    });
    cdp.on("Runtime.exceptionThrown", (p, sid) => {
      if (sid === sessionId) consoleLines.push(`exception: ${pageErrorText(p.exceptionDetails?.exception?.description || p.exceptionDetails?.text)}`.slice(0, 600));
    });
    await s("Fetch.enable", { patterns: [{ urlPattern: "*" }] });
    await s("Page.enable");
    await s("Runtime.enable");
    await s("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
    const loaded = cdp.once("Page.loadEventFired", sessionId);
    await s("Page.navigate", { url: `${ORIGIN}/index.html` });
    await loaded;
    const evaluate = async (expression) => {
      const r = await s("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
      if (r.exceptionDetails) {
        throw new Error(`сцена: ${pageErrorText(r.exceptionDetails.exception?.description || r.exceptionDetails.text)}`);
      }
      return r.result?.value;
    };
    const has = await evaluate("typeof window.__scene3d");
    if (has !== "object") throw new Error(`движок не загрузился (${consoleLines.slice(-3).join(" | ") || "нет __scene3d"})`);
    const info = await evaluate(`window.__scene3d.load(${JSON.stringify(spec)})`);
    log(`сцена загружена: ${width}×${height}${info?.warnings?.length ? `, предупреждения: ${info.warnings.join("; ")}` : ""}`);
    return {
      info,
      width,
      height,
      console: consoleLines,
      render: (t) => evaluate(`window.__scene3d.render(${Number(t).toFixed(6)})`),
      // Только поза и проверки касаний, без отрисовки (VRM-движок; scene3d такого режима не знает и рисует кадр).
      renderPose: (t) => evaluate(`window.__scene3d.render(${Number(t).toFixed(6)}, {pixels: false})`),
      inspect: (t) => evaluate(`window.__scene3d.inspect(${Number(t).toFixed(6)})`),
      warnings: () => evaluate("window.__scene3d.warnings()"),
      evaluate,
      shot: async (format = "jpeg", quality = 92) => {
        // Быстрый путь: кадр из самих холстов страницы (toDataURL) — те же пиксели, что у снимка экрана
        // (проверено попиксельно), но ~10 мс вместо ~1.3 с у Page.captureScreenshot в headless Chrome на Windows.
        // Страница не из одних холстов (DOM-слои, прозрачность, трансформации) или холст без preserveDrawingBuffer —
        // обычный снимок экрана.
        if (opts.shot !== "cdp") {
          const url = await evaluate(`(${pageFrame.toString()})(${JSON.stringify(format)}, ${quality / 100}, ${width}, ${height})`).catch(() => null);
          if (typeof url === "string" && url.startsWith("data:image/")) return Buffer.from(url.slice(url.indexOf(",") + 1), "base64");
          if (opts.shot === "canvas") throw new Error("кадр с холста недоступен (страница не из одних холстов)");
        }
        const r = await s("Page.captureScreenshot", {
          format, ...(format === "jpeg" ? { quality } : {}), fromSurface: true, captureBeyondViewport: false,
          clip: { x: 0, y: 0, width, height, scale: 1 },
        });
        return Buffer.from(r.data, "base64");
      },
      close,
    };
  } catch (err) {
    await close();
    // Сначала причина (сообщение страницы), потом консоль и только значимые строки браузера — без dbus и прочего шума.
    const browser = chromeErrorTail(chromeErr);
    const tail = browser.length ? ` (браузер: ${browser.join(" ").slice(0, 300)})` : "";
    const cons = consoleLines.filter((l) => !err.message.includes(l.replace(/^exception: /, ""))).slice(-3);
    throw new Error(`${err.message}${cons.length ? ` [консоль: ${cons.join(" | ").slice(0, 400)}]` : ""}${tail}`);
  }
}

/**
 * Кадр страницы из её холстов (выполняется В СТРАНИЦЕ, поэтому без замыканий): видимые элементы body — только холсты
 * без прозрачности, фильтров и трансформаций; у WebGL — preserveDrawingBuffer. Один холст на весь кадр — его
 * toDataURL, несколько — сводятся по порядку в DOM на служебном 2D-холсте по их прямоугольникам. Иначе null.
 */
export function pageFrame(format, quality, width, height) {
  const els = Array.from(document.body.querySelectorAll("*")).filter((e) => !["SCRIPT", "STYLE", "LINK", "META"].includes(e.tagName));
  const shown = els.filter((e) => getComputedStyle(e).display !== "none" && getComputedStyle(e).visibility !== "hidden");
  if (!shown.length || shown.some((e) => e.tagName !== "CANVAS")) return null;
  for (const c of shown) {
    const st = getComputedStyle(c);
    if (Number(st.opacity) < 1 || st.filter !== "none" || st.transform !== "none" || st.mixBlendMode !== "normal") return null;
    const gl = c.getContext("webgl2") || c.getContext("webgl");
    if (gl && !gl.getContextAttributes()?.preserveDrawingBuffer) return null;
  }
  const mime = format === "png" ? "image/png" : "image/jpeg";
  const rect = (c) => c.getBoundingClientRect();
  const full = (c) => {
    const r = rect(c);
    return Math.abs(r.left) < 0.5 && Math.abs(r.top) < 0.5 && Math.abs(r.width - width) < 0.5 && Math.abs(r.height - height) < 0.5 && c.width === width && c.height === height;
  };
  if (shown.length === 1 && full(shown[0])) return shown[0].toDataURL(mime, quality);
  const w = window;
  const f = (w.__vvfFrame = w.__vvfFrame || document.createElement("canvas"));
  f.width = width;
  f.height = height;
  const g = f.getContext("2d");
  g.fillStyle = getComputedStyle(document.body).backgroundColor || "#000";
  g.fillRect(0, 0, width, height);
  for (const c of shown) {
    const r = rect(c);
    if (r.width > 0 && r.height > 0) g.drawImage(c, r.left, r.top, r.width, r.height);
  }
  return f.toDataURL(mime, quality);
}

/* ---------- ffmpeg ---------- */

export function segmentArgs(fps, crf, format, output) {
  return [
    "-hide_banner", "-loglevel", "error", "-y",
    "-f", "image2pipe", "-framerate", String(fps), "-c:v", format === "png" ? "png" : "mjpeg", "-i", "pipe:0",
    // JPEG-кадры — полный диапазон (yuvj): переводим в обычный ТВ-диапазон BT.709, как у всех роликов сервиса.
    "-an", "-vf", "scale=out_range=tv:out_color_matrix=bt709,format=yuv420p", "-c:v", "libx264", "-preset", "medium",
    "-crf", String(crf), "-color_range", "tv", "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
    "-r", String(fps), "-g", String(fps * 2), "-bf", "2", output,
  ];
}

export function concatArgs(listFile, output) {
  return ["-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", listFile, "-c", "copy", "-movflags", "+faststart", output];
}

function run(cmd, args) {
  return new Promise((resolve, reject) => {
    const p = spawn(cmd, args, { stdio: ["ignore", "ignore", "pipe"], windowsHide: true });
    let err = "";
    p.stderr.on("data", (d) => (err = (err + d).slice(-2000)));
    p.on("error", reject);
    p.on("close", (code) => (code === 0 ? resolve() : reject(new Error(`${cmd}: ${err.trim() || `код ${code}`}`))));
  });
}

function write(stream, buf) {
  return new Promise((resolve, reject) => {
    if (stream.write(buf)) return resolve();
    // Слушатели снимаются после ответа: раньше «error» копился на каждый drain (MaxListenersExceededWarning).
    const done = () => {
      stream.off("error", fail);
      resolve();
    };
    const fail = (err) => {
      stream.off("drain", done);
      reject(err);
    };
    stream.once("drain", done);
    stream.once("error", fail);
  });
}

/** Кадр отрисован не тем, что заказано (потерян контекст GPU, модели нет в кадре): кусок переснимается один раз,
 * потом рендер падает (код выхода 4) — никаких «тихих» кадров без персонажа. */
export class FrameError extends Error {
  constructor(msg) {
    super(msg);
    this.code = "SCENE_FRAME";
  }
}

/**
 * Проверка одного кадра по ответу страницы render(t): lost — потери контекста GPU (WebGL/2D), presence —
 * {expect, models, meshes, cover} (VRM: сколько моделей должно быть видно, сколько загружено и в сцене, видимых
 * сеток, доля непрозрачных пикселей WebGL-холста; cut — самый длинный ровный край слоя героя в кадре, near —
 * глубина ближайшей кости). Возвращает текст проблемы или null.
 */
export function frameProblem(st) {
  if (st?.lost?.length) return `потерян контекст GPU: ${st.lost.slice(0, 3).join("; ")}`;
  const p = st?.presence;
  if (!p || !(p.expect > 0)) return null;
  if (!(p.models >= p.expect)) return `модели нет в сцене (загружено ${p.models ?? 0} из ${p.expect})`;
  if (!(p.meshes > 0)) return "у модели нет видимых сеток";
  if (p.pixels === false) return null; // проход без отрисовки (проверки касаний): пикселей не было
  if (!(p.cover > 0)) return "WebGL-холст пуст (персонаж не нарисован)";
  // Персонаж разрезан ровной линией внутри кадра (край сдвинутого холста, вьюпорт) — пороги сообщает страница.
  if (p.cut?.x?.run >= (p.cutX ?? 0.2)) return `персонаж разрезан вертикалью x=${p.cut.x.at} на ${Math.round(p.cut.x.run * 100)}% высоты кадра`;
  if (p.cut?.y?.run >= (p.cutY ?? 0.5)) return `персонаж разрезан горизонталью y=${p.cut.y.at} на ${Math.round(p.cut.y.run * 100)}% ширины кадра`;
  // Ближняя плоскость камеры режет тело: кость ближе near + полтолщины головы/руки.
  if (Number.isFinite(p.near) && p.near < (p.cameraNear ?? 0) + 0.12) return `камера в теле: ближайшая кость в ${p.near} м (near ${p.cameraNear} м)`;
  return null;
}

/** Итог проверки присутствия по кадрам кусков: null — движок присутствие не сообщает (scene3d), иначе
 * {frames, expected, missing, first_missing}. */
export function presenceSummary(results) {
  const all = results.flatMap((r) => r.presence || []);
  if (!all.length) return null;
  const miss = all.filter((p) => p.problem);
  return { frames: all.length, expected: all.filter((p) => p.expect > 0).length, missing: miss.length,
    first_missing: miss.slice(0, 5).map((p) => ({ frame: p.frame, problem: p.problem })) };
}

/** Один кусок кадров [a, b) → сегмент mp4. Возвращает яркость каждого кадра (и присутствие модели, если движок его
 * сообщает). Плохой кадр (frameProblem) — FrameError сразу, без дорисовки остатка куска. */
export async function renderChunk(opts, spec, fps, [a, b], segPath, log = () => {}) {
  const scene = await openScene(opts, spec, log);
  const ff = spawn(opts.ffmpeg, segmentArgs(fps, opts.crf, opts.format, segPath), { stdio: ["pipe", "ignore", "pipe"], windowsHide: true });
  let ffErr = "";
  ff.stderr.on("data", (d) => (ffErr = (ffErr + d).slice(-2000)));
  ff.on("error", (e) => (ffErr += String(e.message || e)));
  const ffDone = new Promise((resolve) => ff.on("close", resolve));
  const luma = [];
  const presence = [];
  const anim = [];
  const timing = [];
  let code;
  try {
    for (let i = a; i < b; i++) {
      const t0 = performance.now();
      const st = await scene.render(i / fps);
      const t1 = performance.now();
      const problem = frameProblem(st);
      if (problem) throw new FrameError(`кадр ${i} (t=${(i / fps).toFixed(3)}): ${problem}`);
      luma.push(st.luma);
      if (st?.anim) anim.push({ frame: i, t: Math.round((i / fps) * 1000) / 1000, ...st.anim });
      if (st?.presence) presence.push({ frame: i, ...st.presence, problem: null });
      const img = await scene.shot(opts.format, opts.quality);
      const t2 = performance.now();
      await write(ff.stdin, img);
      timing.push({ frame: i, render: Math.round(t1 - t0), shot: Math.round(t2 - t1), write: Math.round(performance.now() - t2), ...(st?.ms || {}) });
      if ((i - a + 1) % 30 === 0 || i + 1 === b) log(`кусок ${a}-${b}: ${i - a + 1}/${b - a}`);
    }
  } finally {
    ff.stdin.end();
    await scene.close();
    // Дождаться ffmpeg и при ошибке: повтор куска пишет тот же сегмент (на Windows файл занят до выхода).
    code = await ffDone;
  }
  if (code !== 0) throw new Error(`ffmpeg: ${ffErr.trim() || `код ${code}`}`);
  return { luma, presence, anim, timing, warnings: scene.info?.warnings || [] };
}

/** Сводка журнала слоя анимации: кадров с линией действия, «деревянных» (stiff), средняя жёсткость, усиленных. */
export function animSummary(frames) {
  const loa = frames.flatMap((f) => Object.values(f.loa || {}));
  if (!loa.length && !frames.some((f) => f.fx?.length)) return null;
  const mean = loa.length ? loa.reduce((s, x) => s + x.stiffness, 0) / loa.length : null;
  return {
    loa_samples: loa.length,
    loa_stiff: loa.filter((x) => x.stiff).length,
    loa_pushed: loa.filter((x) => x.push).length,
    loa_mean_stiffness: mean === null ? null : Math.round(mean * 1000) / 1000,
    fx_frames: frames.filter((f) => f.fx?.length).length,
  };
}

/** Сводка времени кадра: по каждой части (render, shot, update, draw…) — среднее и 95-й перцентиль (мс). */
export function timingSummary(frames) {
  if (!frames.length) return null;
  const keys = [...new Set(frames.flatMap((f) => Object.keys(f)))].filter((k) => k !== "frame");
  const out = {};
  for (const k of keys) {
    const v = frames.map((f) => f[k]).filter((x) => Number.isFinite(x)).sort((p, q) => p - q);
    if (!v.length) continue;
    out[k] = { mean: Math.round((v.reduce((s, x) => s + x, 0) / v.length) * 10) / 10, p95: v[Math.min(v.length - 1, Math.floor(v.length * 0.95))] };
  }
  return out;
}

/** Кусок с одной пересъёмкой после FrameError (сбой GPU под нагрузкой); вторая подряд — ошибка рендера. */
export async function renderChunkRetry(opts, spec, fps, range, segPath, log = () => {}, render = renderChunk) {
  try {
    return { ...(await render(opts, spec, fps, range, segPath, log)), retried: null };
  } catch (err) {
    if (!(err instanceof FrameError)) throw err;
    log(`кусок ${range[0]}-${range[1]}: ${err.message} — переснимаю кусок заново`);
    try {
      return { ...(await render(opts, spec, fps, range, segPath, log)), retried: err.message };
    } catch (err2) {
      if (err2 instanceof FrameError) throw new FrameError(`${err2.message} (и после пересъёмки куска; первый раз: ${err.message})`);
      throw err2;
    }
  }
}

export function splitFrames(total, parts, minChunk = 30) {
  const n = Math.max(1, Math.min(parts, Math.ceil(total / Math.max(1, minChunk))));
  const out = [];
  for (let i = 0; i < n; i++) {
    const a = Math.round((total * i) / n), b = Math.round((total * (i + 1)) / n);
    if (b > a) out.push([a, b]);
  }
  return out;
}

export const BLACK_LUMA = 6;

export async function renderVideo(opts, spec, log = () => {}) {
  const started = Date.now();
  const fps = opts.fps || spec.fps || 30;
  const duration = opts.duration || spec.duration || 5;
  const total = Math.max(1, Math.round(duration * fps));
  const [from, to] = opts.frames || [0, total];
  const chunks = splitFrames(to - from, opts.workers).map(([a, b]) => [a + from, b + from]);
  const work = mkdtempSync(join(dirname(opts.output), ".scene3d-"));
  // Сколько кадров готово по всем кускам («кусок a-b: n/m» — последняя строка куска; пересъёмка куска считает заново).
  const done = new Map();
  const chunkLog = (m) => {
    const hit = /^кусок (\d+-\d+): (\d+)\/\d+/.exec(m);
    if (hit) done.set(hit[1], Number(hit[2]));
    log(m);
  };
  const timer = setTimeout(() => {
    const ready = [...done.values()].reduce((a, b) => a + b, 0);
    log(`scene3d: не уложились в ${opts.timeout} с: готово ${ready} из ${to - from} кадров`);
    process.exit(1);
  }, opts.timeout * 1000);
  try {
    log(`${to - from} кадров ${spec.width || 1080}×${spec.height || 1920} @${fps}, кусков: ${chunks.length}, GL: ${opts.gl}`);
    const segs = chunks.map((_, i) => join(work, `seg_${String(i).padStart(3, "0")}.mp4`));
    const results = await Promise.all(chunks.map((c, i) => renderChunkRetry(opts, spec, fps, c, segs[i], chunkLog)));
    const list = join(work, "list.txt");
    writeFileSync(list, segs.map((p) => `file '${p.replace(/\\/g, "/").replace(/'/g, "'\\''")}'`).join("\n") + "\n");
    await run(opts.ffmpeg, concatArgs(list, opts.output));
    const luma = results.flatMap((r) => r.luma);
    const black = luma.map((v, i) => [i + from, v]).filter(([, v]) => v < BLACK_LUMA).map(([i]) => i);
    const presence = presenceSummary(results);
    const animFrames = results.flatMap((r) => r.anim || []);
    if (opts.animLog && animFrames.length) writeFileSync(opts.animLog, animFrames.map((f) => JSON.stringify(f)).join("\n") + "\n");
    const anim = animSummary(animFrames);
    const timingFrames = results.flatMap((r) => r.timing || []);
    if (opts.timingLog && timingFrames.length) writeFileSync(opts.timingLog, timingFrames.map((f) => JSON.stringify(f)).join("\n") + "\n");
    const timing = timingSummary(timingFrames);
    return {
      ok: black.length === 0 && !(presence?.missing > 0),
      frames: to - from,
      fps,
      duration: Math.round(((to - from) / fps) * 1000) / 1000,
      width: spec.width || 1080,
      height: spec.height || 1920,
      segments: chunks.length,
      black_frames: black,
      luma_min: Math.round(Math.min(...luma) * 10) / 10,
      luma_mean: Math.round((luma.reduce((s, v) => s + v, 0) / luma.length) * 10) / 10,
      seconds: Math.round((Date.now() - started) / 100) / 10,
      warnings: [...new Set(results.flatMap((r) => r.warnings))],
      ...(presence ? { presence } : {}),
      ...(anim ? { anim } : {}),
      ...(timing ? { timing } : {}),
      retried: results.map((r) => r.retried).filter(Boolean),
    };
  } finally {
    clearTimeout(timer);
    rmSync(work, { recursive: true, force: true });
  }
}

export async function renderPreviews(opts, spec, log = () => {}) {
  const scene = await openScene(opts, spec, log);
  const dir = opts.previewDir || dirname(opts.output || opts.spec);
  mkdirSync(dir, { recursive: true });
  const out = [];
  try {
    for (const t of opts.previews) {
      const st = await scene.render(t);
      const file = join(dir, `frame_${t.toFixed(2).replace(".", "_")}.png`);
      writeFileSync(file, await scene.shot("png"));
      out.push({ t, file, luma: Math.round(st.luma * 10) / 10, ...(st.anim ? { anim: st.anim } : {}) });
    }
    return { ok: true, previews: out, warnings: await scene.warnings(), console: scene.console.slice(-10) };
  } finally {
    await scene.close();
  }
}

async function main() {
  let opts;
  try {
    opts = parseArgs(process.argv.slice(2));
  } catch (err) {
    process.stderr.write(`${err.message}\n`);
    process.exit(2);
  }
  const log = (m) => process.stderr.write(`${m}\n`);
  // Нет манифеста библиотеки вещей — сцена построит их из примитивов, а в ответе будет только «HTTP 404»: скажем, где искали.
  if (opts.models && !existsSync(join(opts.models, "manifest.json"))) {
    log(`scene3d: библиотеки вещей нет: ${join(opts.models, "manifest.json")} — задайте --models DIR или SCENE3D_MODELS_DIR`);
  }
  try {
    const spec = JSON.parse(readFileSync(opts.spec, "utf8"));
    if (opts.fps) spec.fps = opts.fps;
    if (opts.duration) spec.duration = opts.duration;
    let res;
    if (opts.inspectList) {
      const scene = await openScene(opts, spec, log);
      try {
        const list = [];
        for (const t of opts.inspectList) list.push({ t, ...(await scene.inspect(t)) });
        res = { ok: true, inspect: list, warnings: await scene.warnings() };
      } finally {
        await scene.close();
      }
    } else if (opts.inspect !== null) {
      const scene = await openScene(opts, spec, log);
      try {
        res = { ok: true, inspect: await scene.inspect(opts.inspect), warnings: await scene.warnings(), console: scene.console.slice(-10) };
      } finally {
        await scene.close();
      }
    } else if (opts.previews) res = await renderPreviews(opts, spec, log);
    else res = await renderVideo(opts, spec, log);
    process.stdout.write(JSON.stringify(res) + "\n");
    if (res.black_frames && res.black_frames.length) process.exit(3);
  } catch (err) {
    process.stderr.write(`scene3d: ${err.message}\n`);
    process.exit(err instanceof FrameError ? 4 : 1);
  }
}

if (import.meta.url === pathToFileURL(process.argv[1] || "").href) void main();
