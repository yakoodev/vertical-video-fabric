/**
 * Ленивые картинки перед снимком страницы (node/webpage/snapshot.mjs): loading="lazy", подгрузка на
 * IntersectionObserver / прокрутке и подмена из data-src / data-srcset. Без этого в снимке пустые места
 * на месте картинок ниже первого экрана.
 *
 * Порядок: scrollThrough — прокрутить страницу до низа шагами примерно в экран, на каждом шаге дождаться,
 * пока стихнет сеть; затем wakeLazy — всё, что так и не подгрузилось, грузить сразу (eager, data-src → src);
 * вернуться наверх; WAIT_IMAGES — дождаться загрузки и decode() всех картинок. Прокрутка ограничена высотой
 * (maxHeight) и временем (budgetMs): бесконечная лента растёт — снимок не виснет.
 *
 * wakeLazy и waitImages — код ВНУТРИ страницы (Runtime.evaluate, текстом `(${fn})(arg)`).
 */

/** Атрибуты, где ленивые библиотеки (lazysizes, lozad, vanilla-lazyload, jQuery lazy, WordPress) держат адрес. */
export const LAZY_SRC_ATTRS = ["data-src", "data-lazy-src", "data-original", "data-lazy", "data-url", "data-echo", "data-img", "data-image"];
export const LAZY_SET_ATTRS = ["data-srcset", "data-lazy-srcset", "data-original-set"];
export const LAZY_BG_ATTRS = ["data-bg", "data-background", "data-bg-src", "data-background-image", "data-bg-image"];

/**
 * Разбудить ленивое: loading="lazy" → eager, адрес из data-* → src/srcset (если src пустой или заглушка),
 * <source data-srcset> → srcset, data-bg → background-image, data-poster → poster. Вернуть, сколько тронуто.
 */
export function wakeLazy(attrs) {
  const { src: SRC, set: SET, bg: BG } = attrs;
  const realUrl = (v) => (v && v.trim() && !/^\s*data:/i.test(v) && !/^\s*(#|javascript:)/i.test(v) ? v.trim() : "");
  // Заглушка: пусто, data:-картинка, 1×1, или имя файла вида blank/placeholder/spacer/pixel/transparent/lazy.
  const stub = (img) => {
    const s = img.getAttribute("src") || "";
    if (!s.trim() || /^\s*data:/i.test(s)) return true;
    if (/(^|[/_.-])(blank|placeholder|spacer|pixel|transparent|lazy|loader|loading)[^/]*\.(gif|png|svg|webp)(\?|$)/i.test(s)) return true;
    return img.complete && img.naturalWidth > 0 && img.naturalWidth <= 2 && img.naturalHeight <= 2;
  };
  const first = (el, names) => {
    for (const n of names) {
      const v = realUrl(el.getAttribute(n));
      if (v) return v;
    }
    return "";
  };
  let n = 0;
  for (const img of document.querySelectorAll("img")) {
    if (img.getAttribute("loading") === "lazy") {
      img.setAttribute("loading", "eager");
      n++;
    }
    const set = first(img, SET);
    if (set && !img.getAttribute("srcset")) {
      img.setAttribute("srcset", set);
      n++;
    }
    const src = first(img, SRC);
    if (src && stub(img) && src !== img.getAttribute("src")) {
      img.setAttribute("src", src);
      n++;
    }
  }
  for (const s of document.querySelectorAll("picture source")) {
    const set = first(s, SET) || first(s, SRC);
    if (set && !s.getAttribute("srcset")) {
      s.setAttribute("srcset", set);
      n++;
    }
  }
  for (const v of document.querySelectorAll("video[data-poster]")) {
    const p = realUrl(v.getAttribute("data-poster"));
    if (p && !v.getAttribute("poster")) {
      v.setAttribute("poster", p);
      n++;
    }
  }
  const bgSel = BG.map((a) => `[${a}]`).join(",");
  for (const el of document.querySelectorAll(bgSel)) {
    if (getComputedStyle(el).backgroundImage !== "none") continue;
    let v = first(el, BG);
    if (!v) continue;
    if (!/^url\(/i.test(v)) v = `url("${v.replace(/"/g, "%22")}")`;
    el.style.setProperty("background-image", v);
    n++;
  }
  return n;
}

/**
 * Дождаться всех картинок страницы: загрузка (complete) и раскодирование (decode()), шрифтов — тоже.
 * Каждая ждётся не дольше общего предела ms. Вернуть {total, ok, broken, pending}.
 */
export async function waitImages(ms) {
  const end = performance.now() + ms;
  const left = () => Math.max(0, end - performance.now());
  const within = (p) => Promise.race([p, new Promise((r) => setTimeout(r, left()))]);
  const imgs = [...document.images].filter((i) => i.getAttribute("src") || i.getAttribute("srcset"));
  await Promise.all(imgs.map(async (img) => {
    if (!img.complete) {
      await within(new Promise((r) => {
        img.addEventListener("load", r, { once: true });
        img.addEventListener("error", r, { once: true });
      }));
    }
    if (img.complete && img.naturalWidth > 0 && typeof img.decode === "function") await within(img.decode().catch(() => null));
  }));
  if (document.fonts) await within(document.fonts.ready);
  let ok = 0;
  let broken = 0;
  let pending = 0;
  for (const img of imgs) {
    if (!img.complete) pending++;
    else if (img.naturalWidth > 0) ok++;
    else broken++;
  }
  return { total: imgs.length, ok, broken, pending };
}

export const WAKE_LAZY = `(${wakeLazy})(${JSON.stringify({ src: LAZY_SRC_ATTRS, set: LAZY_SET_ATTRS, bg: LAZY_BG_ATTRS })})`;
export const waitImagesExpr = (ms = 8000) => `(${waitImages})(${Math.max(0, Math.round(ms))})`;

const PAGE_H = `Math.max(document.documentElement.scrollHeight, document.body ? document.body.scrollHeight : 0)`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/**
 * Прокрутить страницу сверху вниз шагами ~0.85 экрана: после каждого шага пауза, пока не стихнет сеть
 * (idle(quietMs, capMs) → Promise). Высота страницы перечитывается на каждом шаге (лента дописывается), но
 * дальше maxHeight и дольше budgetMs не идём. В конце — всё ленивое разом (wakeLazy), наверх, снова тишина.
 * Вернуть {steps, reached, height, capped: "height"|"time"|null, woke}.
 */
export async function scrollThrough(evaluate, idle, { maxHeight = 6000, budgetMs = 25000, stepPause = 150 } = {}) {
  const t0 = Date.now();
  const vh = Math.max(200, Number(await evaluate("innerHeight")) || 800);
  const step = Math.round(vh * 0.85);
  let y = 0;
  let steps = 0;
  let height = Number(await evaluate(PAGE_H)) || 0;
  let capped = null;
  for (;;) {
    height = Number(await evaluate(PAGE_H)) || height;
    const bottom = Math.min(height, maxHeight);
    if (y + vh >= bottom) {
      if (height > maxHeight) capped = "height";
      break;
    }
    if (Date.now() - t0 > budgetMs) {
      capped = "time";
      break;
    }
    y = Math.min(y + step, Math.max(0, bottom - vh));
    await evaluate(`window.scrollTo({ top: ${y}, left: 0, behavior: "instant" }), true`);
    steps++;
    await sleep(stepPause);
    await idle(350, 2000);
  }
  const woke = Number(await evaluate(WAKE_LAZY)) || 0;
  if (woke) await idle(500, 5000);
  await evaluate(`window.scrollTo({ top: 0, left: 0, behavior: "instant" }), true`);
  await sleep(250);
  await idle(400, 3000);
  return { steps, reached: Math.min(y + vh, height), height, capped, woke };
}
