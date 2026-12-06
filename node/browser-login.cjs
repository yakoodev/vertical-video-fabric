// Вход владельца в браузере сервиса (зовёт app/browser_login.py): Chromium с постоянным профилем аккаунта на
// виртуальном экране (Xvfb), экран — кадрами CDP screencast, клики и клавиши — от владельца через страницу сервиса.
//
// Мы ничего не вводим сами: пароль, код, капчу набирает владелец, сюда приходят только его события мыши и клавиш, и
// они нигде не пишутся. Окно настоящее (не headless), UA не подменяется: что Chromium шлёт сам, то и сохранится у
// аккаунта. Флаг автоматизации снят, WebRTC — только через прокси.
//
// Секреты — только окружением: BL_PROXY — прокси аккаунта с паролем. Остальное — BL_CONFIG (JSON):
// {"profileDir","url","locale","timezoneId","viewport":{"width","height"},"headless","userAgent","allowedHosts":[..],
//  "frame":{"maxWidth","maxHeight","quality"},"cookieDomains":[..]}
//
// node browser-login.cjs <папка playwright-chromium>
// stdout — строки JSON: {"t":"ready"}, {"t":"frame","seq","w","h","data"(jpeg base64)}, {"t":"page","url","title","pages"},
//   {"t":"cookies","cookies":[…],"userAgent","version","url"}, {"t":"error","message"}, {"t":"closed"}.
// stdin — строки JSON: {"t":"mouse","kind":"down|up|move","x","y","button"} (x, y — доли 0..1 кадра),
//   {"t":"wheel","x","y","dx","dy"}, {"t":"press","key"}, {"t":"text","text"}, {"t":"nav","url"}, {"t":"back"},
//   {"t":"reload"}, {"t":"cookies"}, {"t":"close"}.
const path = require("path");
const readline = require("readline");

// Клавиши, которые можно нажать (остальное — текстом): ничего вроде «открыть DevTools».
const KEYS = new Set([
  "Enter", "Tab", "Backspace", "Delete", "Escape", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown",
  "Home", "End", "PageUp", "PageDown", "Space",
]);
const COMBOS = /^(Shift\+)?(Control|Meta)\+[aAcCvVxXzZ]$|^Shift\+(Tab|ArrowLeft|ArrowRight|Home|End)$/;

function proxyOption(raw) {
  if (!raw) return undefined;
  const url = new URL(raw);
  const option = { server: `${url.protocol}//${url.host}` };
  if (url.username) option.username = decodeURIComponent(url.username);
  if (url.password) option.password = decodeURIComponent(url.password);
  return option;
}

function emit(event) {
  process.stdout.write(JSON.stringify(event) + "\n");
}

const firstLine = (err) => String((err && err.message) || err).split("\n")[0].slice(0, 300);

// Без параметров адреса: в них бывают токены.
function bareUrl(raw) {
  try {
    const url = new URL(raw);
    return `${url.origin}${url.pathname}`;
  } catch {
    return "";
  }
}

function hostAllowed(raw, allowed) {
  try {
    const host = new URL(raw).hostname.toLowerCase();
    return hostOk(host, allowed);
  } catch {
    return false;
  }
}

function hostOk(host, allowed) {
  return allowed.some((base) => host === base || host.endsWith(`.${base}`));
}

(async function main() {
  const [playwrightDir] = process.argv.slice(2);
  const config = JSON.parse(process.env.BL_CONFIG || "{}");
  const allowed = (config.allowedHosts || []).map((h) => String(h).toLowerCase());
  const cookieDomains = (config.cookieDomains || allowed).map((h) => String(h).toLowerCase());
  const frame = config.frame || {};
  const viewport = config.viewport || { width: 1280, height: 720 };
  const { chromium } = require(playwrightDir || path.join(__dirname, "node_modules", "playwright-chromium"));
  const context = await chromium.launchPersistentContext(config.profileDir, {
    headless: Boolean(config.headless),
    executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
    proxy: proxyOption(process.env.BL_PROXY),
    // В окне UA свой; без окна Python передаёт UA этого же Chromium в окне (без «HeadlessChrome»).
    userAgent: config.headless && config.userAgent ? config.userAgent : undefined,
    viewport,
    locale: config.locale || "ru-RU",
    timezoneId: config.timezoneId || undefined,
    acceptDownloads: false,
    ignoreDefaultArgs: ["--enable-automation"],
    args: [
      "--no-sandbox", "--disable-dev-shm-usage", "--no-first-run", "--no-default-browser-check",
      "--disable-blink-features=AutomationControlled", "--password-store=basic",
      "--force-webrtc-ip-handling-policy=disable_non_proxied_udp", "--webrtc-ip-handling-policy=disable_non_proxied_udp",
      `--window-size=${viewport.width},${viewport.height + 120}`, "--window-position=0,0",
    ],
  });

  let seq = 0;
  let active = null;
  let cdp = null;
  const stack = [];

  async function stopCast() {
    if (!cdp) return;
    const old = cdp;
    cdp = null;
    await old.send("Page.stopScreencast").catch(() => {});
    await old.detach().catch(() => {});
  }

  async function report() {
    if (!active) return;
    let title = "";
    try {
      title = (await active.title()).slice(0, 120);
    } catch {}
    emit({ t: "page", url: bareUrl(active.url()), title, pages: stack.length });
  }

  async function attach(page) {
    await stopCast();
    active = page;
    const session = await context.newCDPSession(page);
    cdp = session;
    session.on("Page.screencastFrame", (event) => {
      session.send("Page.screencastFrameAck", { sessionId: event.sessionId }).catch(() => {});
      if (cdp !== session) return;
      seq += 1;
      emit({
        t: "frame", seq, data: event.data,
        w: event.metadata && event.metadata.deviceWidth, h: event.metadata && event.metadata.deviceHeight,
      });
    });
    await session.send("Page.startScreencast", {
      format: "jpeg", quality: Number(frame.quality || 55), maxWidth: Number(frame.maxWidth || 1024),
      maxHeight: Number(frame.maxHeight || 768), everyNthFrame: 1,
    });
    page.on("framenavigated", (f) => {
      if (f === page.mainFrame() && page === active) report();
    });
    await report();
  }

  function track(page) {
    stack.push(page);
    page.on("close", () => {
      const index = stack.indexOf(page);
      if (index >= 0) stack.splice(index, 1);
      if (page === active && stack.length) attach(stack[stack.length - 1]).catch(() => {});
    });
  }

  // Окно «Войти через Google» и подобные — новая вкладка: показываем её, закрылась — возвращаемся.
  context.on("page", (page) => {
    track(page);
    attach(page).catch((err) => emit({ t: "error", message: firstLine(err) }));
  });

  const first = context.pages()[0] || (await context.newPage());
  if (!stack.includes(first)) track(first);
  await attach(first);
  emit({ t: "ready" });
  if (config.url) {
    first.goto(config.url, { waitUntil: "domcontentloaded", timeout: 60000 }).catch((err) =>
      emit({ t: "error", message: firstLine(err) }));
  }

  const point = (cmd) => ({
    x: Math.max(0, Math.min(1, Number(cmd.x) || 0)) * viewport.width,
    y: Math.max(0, Math.min(1, Number(cmd.y) || 0)) * viewport.height,
  });

  let closing = false;
  async function close() {
    if (closing) return;
    closing = true;
    await stopCast();
    await context.close().catch(() => {});
    emit({ t: "closed" });
    process.exit(0);
  }

  async function handle(cmd) {
    const page = active;
    if (!page) return;
    const button = ["left", "right", "middle"].includes(cmd.button) ? cmd.button : "left";
    switch (cmd.t) {
      case "mouse": {
        const { x, y } = point(cmd);
        await page.mouse.move(x, y);
        if (cmd.kind === "down") await page.mouse.down({ button });
        else if (cmd.kind === "up") await page.mouse.up({ button });
        break;
      }
      case "wheel": {
        const { x, y } = point(cmd);
        await page.mouse.move(x, y);
        await page.mouse.wheel(Number(cmd.dx) || 0, Math.max(-2000, Math.min(2000, Number(cmd.dy) || 0)));
        break;
      }
      case "press": {
        const key = String(cmd.key || "");
        if (KEYS.has(key) || COMBOS.test(key)) await page.keyboard.press(key === "Space" ? " " : key);
        break;
      }
      case "text": {
        const text = String(cmd.text || "").slice(0, 4000);
        if (text) await page.keyboard.insertText(text);
        break;
      }
      case "nav": {
        // Только адреса площадки: окно входа — не браузер для чего угодно.
        if (hostAllowed(String(cmd.url || ""), allowed)) {
          await page.goto(String(cmd.url), { waitUntil: "domcontentloaded", timeout: 60000 });
        }
        break;
      }
      case "back":
        await page.goBack({ timeout: 30000 }).catch(() => {});
        break;
      case "reload":
        await page.reload({ timeout: 60000 }).catch(() => {});
        break;
      case "cookies": {
        const cookies = (await context.cookies())
          .filter((c) => !(c.partitionKey && Object.keys(c.partitionKey).length))
          .filter((c) => hostOk(String(c.domain || "").replace(/^\./, "").toLowerCase(), cookieDomains))
          .map((c) => ({ name: c.name, value: c.value, domain: c.domain, path: c.path, secure: c.secure,
                         httpOnly: c.httpOnly, expires: c.expires }));
        let userAgent = "";
        try {
          userAgent = await page.evaluate(() => navigator.userAgent);
        } catch {}
        let version = "";
        try {
          const browser = context.browser();
          version = browser ? browser.version() : "";
        } catch {}
        emit({ t: "cookies", cookies, userAgent, version, url: bareUrl(page.url()) });
        break;
      }
      case "close":
        await close();
        break;
      default:
        break;
    }
  }

  // Команды — по одной, в порядке прихода: «нажал» не обгоняет «навёл».
  let chain = Promise.resolve();
  const input = readline.createInterface({ input: process.stdin });
  input.on("line", (line) => {
    let cmd;
    try {
      cmd = JSON.parse(line);
    } catch {
      return;
    }
    chain = chain.then(() => handle(cmd)).catch((err) => emit({ t: "error", message: firstLine(err) }));
  });
  input.on("close", () => {
    chain.then(close, close);
  });
  context.on("close", () => {
    if (!closing) {
      emit({ t: "closed" });
      process.exit(0);
    }
  });
})().catch((err) => {
  // Только первая строка: дальше Playwright пишет всю команду запуска браузера (с адресом прокси).
  emit({ t: "error", message: firstLine(err) });
  process.exit(1);
});
