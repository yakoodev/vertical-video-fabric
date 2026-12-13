/**
 * Браузерное окружение моушн-движка: картинки по ссылкам слоёв и шрифты.
 *
 * Движок рисует синхронно (`getImage` должен ответить сразу), поэтому картинки
 * грузятся заранее и лежат в кэше; пока картинка не пришла, слой рисует запасной
 * вариант, а следующий кадр анимации подхватит её сам — превью перерисовывается
 * каждый кадр. Шрифты — те же файлы, что регистрирует рендер, через FontFace.
 */
import {
  assetKey,
  assetUrl,
  collectAnimRefs,
  collectImageRefs,
  type AnimSource,
  formatEnv,
  type AssetSizes,
  invalidateTextCache,
  MOTION_BLUR_PREVIEW_SAMPLES,
  VIDEO_MAX_SPEED,
  VIDEO_MIN_SPEED,
  type Layer,
  type RenderEnv,
  type VideoLayer,
  type VideoSource,
} from "@/motion";
import { motionApi, type MotionFont } from "@/api/motion";
import { previewSoundOn, previewVolume, videoLayerAudible } from "./sound";

type Entry = { img: HTMLImageElement | null; failed: boolean };

const images = new Map<string, Entry>();

/** Картинка по ссылке слоя; первая просьба ставит загрузку. */
export function imageFor(ref: string): HTMLImageElement | null {
  const hit = images.get(ref);
  if (hit) return hit.img;
  const entry: Entry = { img: null, failed: false };
  images.set(ref, entry);
  const img = new Image();
  img.decoding = "async";
  img.onload = () => {
    entry.img = img;
  };
  img.onerror = () => {
    entry.failed = true;
  };
  img.src = assetUrl(ref);
  return null;
}

/** Заранее поставить в загрузку всё, что нужно слоям (без ожидания). */
export function preloadLayerImages(layers: Layer[]): void {
  for (const ref of collectImageRefs(layers)) imageFor(ref);
  for (const ref of collectAnimRefs(layers)) animFor(ref);
}

/* ---------- анимированные картинки (GIF/APNG/webm-alpha) ---------- */

/**
 * Анимация файла библиотеки — лист кадров с временами от сервера (те же кадры, что раскладывает
 * рендер, app/anim_frames.py). Пока лист не пришёл (или файл статичный) — null: слой рисует
 * картинку getImage. Ссылки пакетов (`sticker:`…) не анимируются — их не спрашиваем.
 */
type AnimEntry = { src: AnimSource | null };
const anims = new Map<string, AnimEntry>();

export function animFor(ref: string): AnimSource | null {
  const hit = anims.get(ref);
  if (hit) return hit.src;
  const entry: AnimEntry = { src: null };
  anims.set(ref, entry);
  if (!/^\d+$/.test(ref)) return null;
  motionApi
    .assetAnim(ref)
    .then((meta) => {
      if (meta.animated && meta.video && meta.width && meta.height) {
        entry.src = webmAnim(ref, meta.width, meta.height, meta.times?.length ? meta.times : [0], meta.duration || 0);
        return;
      }
      if (!meta.animated || !meta.sheet || !meta.count || !meta.cols || !meta.frame_w || !meta.frame_h) return;
      const img = new Image();
      img.decoding = "async";
      img.onload = () => {
        const cols = meta.cols!;
        const fw = meta.frame_w!;
        const fh = meta.frame_h!;
        entry.src = {
          width: meta.width || fw,
          height: meta.height || fh,
          times: meta.times?.length ? meta.times : [0],
          duration: meta.duration || 0,
          frame: (i) => (i >= 0 && i < meta.count! ? { image: img, sx: (i % cols) * fw, sy: Math.floor(i / cols) * fh, sw: fw, sh: fh } : null),
        };
      };
      img.src = meta.sheet;
    })
    .catch(() => undefined);
  return null;
}

/**
 * webm с альфой (баннер концовки из SVG и т.п.) — сам файл в <video>: Chrome рисует VP9-альфу на
 * холст, кадр в полном размере (лист кадров для баннера 960 px вышел бы мыльным). Время кадра i —
 * `times[i]`; играет и подправляется, как видео-слой (syncVideo), на паузе — точный seek.
 */
function webmAnim(ref: string, width: number, height: number, times: number[], duration: number): AnimSource {
  const layer = { id: `anim:${ref}`, type: "video", props: { asset_id: ref, speed: 1 } } as unknown as VideoLayer;
  return {
    width,
    height,
    times,
    duration,
    frame: (i) => {
      // Каждый раз через videoEntry: давно не нужный элемент отпускается и создаётся заново.
      const entry = videoEntry(layer);
      if (!entry) return null;
      const f = syncVideo(entry, times[Math.max(0, Math.min(times.length - 1, i))] ?? 0, entry.layer);
      return f ? { image: f.image, sx: 0, sy: 0, sw: f.width, sh: f.height } : null;
    },
  };
}

/* ---------- видео-слои ---------- */

/**
 * Видео слоя — свой HTMLVideoElement на слой (у двух слоёв одного файла разные отрезки).
 * Движок спрашивает кадр каждый кадр превью: если время файла идёт вперёд (превью
 * играет) — элемент играет сам со скоростью слоя и подправляется только при заметном
 * рассинхроне; если время стоит (пауза, скраб) — точный seek на нужную секунду.
 */
type VideoEntry = {
  el: HTMLVideoElement;
  src: VideoSource;
  lastT: number;
  lastWall: number;
  touched: number;
  /** Последний вид слоя: скорость и звук правят в инспекторе, элемент остаётся тот же. */
  layer: VideoLayer;
};

const videos = new Map<string, VideoEntry>();
/** Играющий элемент правим, только если ушёл дальше этого (с); на паузе — точнее кадра. */
const PLAY_DRIFT = 0.25;
const SEEK_EPS = 0.02;

function videoEntry(layer: VideoLayer): VideoEntry | null {
  const ref = String(layer.props.asset_id || "");
  if (!ref) return null;
  const key = `${layer.id}|${ref}`;
  const hit = videos.get(key);
  if (hit) {
    hit.layer = layer;
    return hit;
  }
  const el = document.createElement("video");
  el.muted = true; // немой, пока у слоя нет audio: true (и звук превью включён) — см. syncVideo
  el.playsInline = true;
  el.preload = "auto";
  el.src = assetUrl(ref);
  const entry: VideoEntry = {
    el,
    layer,
    lastT: -1,
    lastWall: 0,
    touched: performance.now(),
    src: {
      get duration() {
        return Number.isFinite(el.duration) ? el.duration : 0;
      },
      get width() {
        return el.videoWidth;
      },
      get height() {
        return el.videoHeight;
      },
      frame: (time) => syncVideo(entry, time, entry.layer),
    },
  };
  videos.set(key, entry);
  ensureIdleTimer();
  return entry;
}

function syncVideo(entry: VideoEntry, time: number, layer: VideoLayer) {
  const el = entry.el;
  const now = performance.now();
  const moving = Math.abs(time - entry.lastT) > 1e-4 && now - entry.lastWall < 250;
  entry.lastT = time;
  entry.lastWall = now;
  entry.touched = now;
  if (moving) {
    const rate = Math.min(VIDEO_MAX_SPEED, Math.max(VIDEO_MIN_SPEED, Number(layer.props.speed) || 1));
    if (el.playbackRate !== rate) el.playbackRate = rate;
    if (el.paused) void el.play().catch(() => undefined);
    if (!el.seeking && Math.abs(el.currentTime - time) > PLAY_DRIFT) el.currentTime = time;
  } else {
    if (!el.paused) el.pause();
    if (!el.seeking && Math.abs(el.currentTime - time) > SEEK_EPS) el.currentTime = time;
  }
  // Звук слоя — как в рендере: только audio: true (не стоп-кадр, скорость 0.5..2), пока превью
  // играет и его звук не заглушён владельцем. Иначе элемент немой, как раньше.
  const audible = moving && videoLayerAudible(layer) && previewSoundOn();
  if (el.muted === audible) el.muted = !audible;
  if (audible) {
    const volume = previewVolume(layer);
    if (Math.abs(el.volume - volume) > 1e-3) el.volume = volume;
  }
  if (el.readyState < 2 || !el.videoWidth) return null;
  return { image: el as unknown as { width: number; height: number }, width: el.videoWidth, height: el.videoHeight };
}

let idleTimer: number | null = null;

/** Слой ушёл из кадра (или превью закрыто) — его видео встаёт на паузу. */
function ensureIdleTimer(): void {
  if (idleTimer !== null) return;
  idleTimer = window.setInterval(() => {
    const now = performance.now();
    for (const [key, entry] of videos) {
      if (now - entry.touched > 400 && !entry.el.paused) entry.el.pause();
      // Давно не нужное видео отпускаем целиком (буфер декодера — память вкладки).
      if (now - entry.touched > 60_000) {
        entry.el.removeAttribute("src");
        entry.el.load();
        videos.delete(key);
      }
    }
  }, 500);
}

function videoFor(layer: VideoLayer): VideoSource | null {
  return videoEntry(layer)?.src ?? null;
}

/**
 * Собственные размеры картинок и видео слоёв, что уже загрузились (для перекомпоновки
 * между форматами — reframe.ts; на сервере их даёт ffprobe). `known` — размеры из библиотеки
 * (файлы для монтажа по id), остальное — по загруженным <img>/<video>. `missing` — сколько ещё нет.
 */
export function layerAssetSizes(layers: Layer[], known: AssetSizes = {}): { sizes: AssetSizes; missing: number } {
  const sizes: AssetSizes = {};
  let missing = 0;
  for (const layer of layers) {
    if (layer.type !== "image" && layer.type !== "video" && layer.type !== "pngtuber") continue;
    const props = layer.props as { asset_id?: unknown; src?: unknown; states?: { idle?: unknown } };
    const ref = layer.type === "pngtuber" ? props.states?.idle : props.asset_id || props.src;
    const key = assetKey(ref);
    if (!key || sizes[key]) continue;
    if (known[key]) {
      sizes[key] = known[key];
      continue;
    }
    let w = 0;
    let h = 0;
    if (layer.type !== "video") {
      const img = imageFor(String(ref));
      w = img?.naturalWidth ?? 0;
      h = img?.naturalHeight ?? 0;
      if (!img && images.get(String(ref))?.failed) continue;
    } else {
      for (const entry of videos.values()) {
        if (assetKey(entry.layer.props.asset_id) === key && entry.el.videoWidth) {
          w = entry.el.videoWidth;
          h = entry.el.videoHeight;
          break;
        }
      }
    }
    if (w > 0 && h > 0) sizes[key] = [w, h];
    else missing += 1;
  }
  return { sizes, missing };
}

let fontsPromise: Promise<MotionFont[]> | null = null;

// Шрифтов больше десяти мегабайт: разом они занимали все соединения с сервером, и на слабой сети
// первый кадр видео ждал их 30 с. Теперь — по два за раз, нужные клипу вперёд очереди.
const FONT_CONCURRENCY = 2;
const fontQueue: { family: string; face: FontFace }[] = [];
let fontsLoading = 0;

/** Пока смотрят монтаж (проигрывание важнее): грузим только нужные клипу, остальные ждут. */
let fontsOnly: Set<string> | null = null;

function pumpFonts(): void {
  while (fontsLoading < FONT_CONCURRENCY && fontQueue.length) {
    const index = fontsOnly ? fontQueue.findIndex((f) => fontsOnly!.has(f.family)) : 0;
    if (index < 0) return;
    const { face } = fontQueue.splice(index, 1)[0];
    fontsLoading += 1;
    face
      .load()
      .then((loaded) => {
        document.fonts.add(loaded);
        invalidateTextCache();
      })
      .catch(() => undefined)
      .finally(() => {
        fontsLoading -= 1;
        pumpFonts();
      });
  }
}

/**
 * Шрифты каталога, скачанные при сборке (app/font_catalog.json, `catalog: true`), — ещё десяток мегабайт:
 * их не качаем впрок. FontFace сразу в document.fonts без загрузки — браузер грузит файл, когда семейство
 * нужно тексту (холст превью, строка выбора шрифта); нужные клипу и выбранные — грузим явно.
 */
const lazyFaces = new Map<string, FontFace[]>();
let lazyWatch = false;

function addLazyFace(family: string, face: FontFace): void {
  const list = lazyFaces.get(family) ?? [];
  // Повторный loadMotionFonts (после загрузки своего шрифта) — то же начертание второй раз не добавляем.
  if (list.some((f) => f.weight === face.weight && f.style === face.style)) return;
  document.fonts.add(face);
  list.push(face);
  lazyFaces.set(family, list);
  if (!lazyWatch) {
    lazyWatch = true;
    // Догрузился шрифт по требованию — ширины строк считались запасным: пересчитать раскладку.
    document.fonts.addEventListener("loadingdone", () => invalidateTextCache());
  }
}

/** Загрузить шрифты каталога этих семейств (нужны клипу, выбраны в списке) — не дожидаясь первого текста. */
export function ensureFonts(families: Iterable<string>): void {
  for (const family of families) {
    for (const face of lazyFaces.get(family) ?? []) {
      if (face.status === "unloaded") face.load().catch(() => undefined);
    }
  }
}

/** Идёт проигрывание: грузить только эти семейства. null — снова все по очереди. */
export function holdFontsExcept(families: Iterable<string> | null): void {
  fontsOnly = families ? new Set(families) : null;
  if (fontsOnly) ensureFonts(fontsOnly);
  pumpFonts();
}

/**
 * Подключить шрифты движка один раз на вкладку. Когда очередной шрифт
 * догрузился, кэш раскладки текста сбрасывается: ширины строк считались
 * запасным шрифтом и иначе перенос остался бы неверным.
 */
export function loadMotionFonts(): Promise<MotionFont[]> {
  if (fontsPromise) return fontsPromise;
  fontsPromise = motionApi
    .fonts()
    .then((fonts) => {
      for (const f of fonts) {
        const url = f.url || `/api/motion/fonts/${encodeURIComponent(f.file)}`;
        const face = new FontFace(f.family, `url(${url})`, {
          // Вариативный — диапазоном: браузер сам ставит ось wght по font-weight (как
          // fontVariationSettings компоновщика, node/motion-render.ts).
          weight: fontFaceWeight(f),
          style: f.style === "italic" ? "italic" : "normal",
        });
        if (f.catalog && !f.alias_of) addLazyFace(f.family, face);
        else fontQueue.push({ family: f.family, face });
      }
      pumpFonts();
      return fonts;
    })
    .catch(() => {
      fontsPromise = null;
      return [];
    });
  return fontsPromise;
}

/** Дескриптор weight для FontFace: вариативный — диапазон оси wght (WOFF2 без него — 100 900). */
export function fontFaceWeight(f: MotionFont): string {
  if (!f.variable) return String(f.weight || 400);
  const [lo, hi] = f.weight_range ?? [100, 900];
  return `${lo} ${hi}`;
}

/** Толщины шрифта: вариативный — сотни из диапазона wght (app/user_fonts.font_weights), иначе одна. */
export function fontWeights(f: MotionFont): number[] {
  if (!f.variable) return [f.weight];
  const [lo, hi] = f.weight_range ?? [100, 900];
  const out = [100, 200, 300, 400, 500, 600, 700, 800, 900].filter((w) => w >= lo && w <= hi);
  return out.length ? out : [f.weight];
}

/** Семейство для выбора шрифта: доступные толщины, категория каталога (свои — «user»). */
export type FontFamilyRow = {
  family: string;
  weights: number[];
  label: string;
  user?: boolean;
  category: string;
  hint?: string;
  tags?: string[];
  alias_of?: string;
};

/** Семейства для выбора шрифта: одно на семейство, с доступными толщинами (свои — с пометкой). */
export function fontFamilies(fonts: MotionFont[]): FontFamilyRow[] {
  const byFamily = new Map<string, FontFamilyRow>();
  for (const f of fonts) {
    const row = byFamily.get(f.family) ?? {
      family: f.family,
      weights: [],
      label: f.user ? `${f.family} · свой` : f.family,
      user: f.user,
      category: f.user ? "user" : f.category || "",
      hint: f.hint,
      tags: f.tags,
      alias_of: f.alias_of,
    };
    for (const w of fontWeights(f)) if (!row.weights.includes(w)) row.weights.push(w);
    byFamily.set(f.family, row);
  }
  return [...byFamily.values()].map((r) => ({ ...r, weights: r.weights.sort((a, b) => a - b) }));
}

/** Толщина при смене шрифта: прежняя, если она есть у нового семейства, иначе ближайшая из его толщин. */
export function pickWeight(weights: number[], current: number): { weight?: number } {
  if (!weights.length || weights.includes(current)) return {};
  return { weight: weights.reduce((a, b) => (Math.abs(b - current) < Math.abs(a - current) ? b : a)) };
}

/** Сбросить загруженный список шрифтов (после загрузки своего) — следующий loadMotionFonts спросит сервер. */
export function reloadMotionFonts(): Promise<MotionFont[]> {
  fontsPromise = null;
  return loadMotionFonts();
}

const envs = new Map<string, RenderEnv>();

/**
 * Окружение для drawFrame на холсте превью размера w×h. Одно на размер: движок
 * держит промежуточный холст на окружение, и новый объект каждый кадр плодил бы
 * холсты.
 */
export function browserEnv(w: number, h: number, fmt?: unknown): RenderEnv {
  // Опорный кадр формата (formats.ts): у 9:16 его нет — движок берёт 1080×1920, как всегда.
  const ref: { refWidth?: number; refHeight?: number } = fmt === undefined ? {} : formatEnv(fmt, w);
  const key = `${w}x${h}|${ref.refWidth ?? ""}x${ref.refHeight ?? ""}`;
  let env = envs.get(key);
  if (!env) {
    env = {
      width: w,
      height: h,
      ...(ref.refWidth ? { refWidth: ref.refWidth, refHeight: ref.refHeight } : {}),
      getImage: imageFor,
      getVideo: videoFor,
      getAnim: animFor,
      // Motion blur: в превью подкадров меньше (ширина смаза та же, что в рендере).
      motionBlurSamples: MOTION_BLUR_PREVIEW_SAMPLES,
      createCanvas: (cw, ch) => {
        const c = document.createElement("canvas");
        c.width = cw;
        c.height = ch;
        return c;
      },
    };
    envs.set(key, env);
  }
  return env;
}
