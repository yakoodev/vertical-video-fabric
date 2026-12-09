/**
 * Картинка (из «Файлов для монтажа» или стикер пака) и эмодзи.
 *
 * Картинку движок не грузит сам — берёт уже загруженную из `env.getImage`.
 * Пока её нет (превью ещё качает файл), картинка не рисуется, а эмодзи
 * рисуется символом системного шрифта; в рендере все картинки загружены заранее.
 */
import { animFrameIndex } from "../anim";
import { emojiFont, emojiRef } from "../fonts";
import type { LayerState } from "../animate";
import type { Crop, Ctx2D, EmojiLayer, ImageLayer, ImageLike, PictureProps, RenderEnv, ScratchCanvas } from "../types";
import { drawPhone, phoneMetrics, statusBarHeight } from "./device";
import { clearShadow, drawImageLike, drawShadowOnly, fillRoundRect, hasShadow, imageSize, rgba, roundRectPath, type LayerRenderer } from "./common";

function imageRef(layer: ImageLayer): string {
  // asset_id в JSON бывает и числом — ключ карты картинок всегда строка.
  return String(layer.props.asset_id || layer.props.src || "");
}

type Size = { w: number; h: number };
const FULL: Crop = { x: 0, y: 0, w: 1, h: 1 };

/**
 * Экран слоя (видимая часть содержимого) в опорных px. Окно crop (в долях, уже с ключами
 * и зажатое) — из состояния слоя: размер зависит только от w/h окна, поэтому анимация
 * cropX/cropY двигает содержимое внутри неподвижной рамки. `natural` — размер содержимого
 * (картинки или кадра видео): важна только пропорция.
 */
export function screenSize(p: PictureProps, crop: Crop | null, natural: Size): Size {
  const c = crop ?? FULL;
  const sw = natural.w * c.w;
  const sh = natural.h * c.h;
  const w = Math.max(1, p.w ?? 600);
  // Строка статуса телефона — полоса над содержимым: экран выше на неё, содержимое не сжато.
  return { w, h: (w * sh) / Math.max(1e-6, sw) + statusBarHeight(p, w) };
}

/** Размер слоя-картинки/видео: экран + рамка, или корпус телефона с кнопками. */
export function measurePicture(p: PictureProps, crop: Crop | null, natural: Size): Size {
  const s = screenSize(p, crop, natural);
  if (p.device === "phone") {
    const m = phoneMetrics(s.w, s.h, p.radius);
    return { w: m.outerW, h: m.outerH };
  }
  const b = p.border?.width ?? 0;
  return { w: s.w + b * 2, h: s.h + b * 2 };
}

/**
 * Что рисовать: картинка и её собственный размер в пикселях (окно crop берётся от него).
 * `sx`/`sy` — где кадр лежит в картинке (кадр анимации на листе превью), по умолчанию 0.
 */
export type PictureSource = { image: ImageLike; width: number; height: number; sx?: number; sy?: number };

/**
 * Нарисовать картинку/кадр видео: экран с маской скругления и рамкой — или в корпусе
 * телефона. `opaque` — содержимое непрозрачное (видео): тень даёт подложка формы экрана,
 * а не силуэт по альфе. `src` null — содержимого (ещё) нет: телефон с тёмным экраном.
 */
export function drawPicture(
  ctx: CanvasRenderingContext2D,
  p: PictureProps,
  crop: Crop | null,
  natural: Size,
  src: PictureSource | null,
  env: RenderEnv,
  opaque = false,
): void {
  const s = screenSize(p, crop, natural);
  const c = crop ?? FULL;
  const blit = (x: number, y: number, w: number, h: number) => {
    if (!src) return;
    ctx.save();
    if (p.flipX) ctx.scale(-1, 1);
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    const ox = src.sx ?? 0;
    const oy = src.sy ?? 0;
    drawImageLike(ctx, src.image, ox + src.width * c.x, oy + src.height * c.y, src.width * c.w, src.height * c.h, x, y, w, h, env);
    ctx.restore();
  };
  if (p.device === "phone") {
    // Островок по умолчанию: у картинки (скриншот со строкой статуса) — да; у видео (opaque) —
    // только со statusBar: запись экрана без строки статуса, островок лёг бы на шапку приложения.
    const sb = statusBarHeight(p, s.w);
    const island = p.island ?? (sb > 0 || !opaque);
    const opts = { kind: "phone" as const, radius: p.radius, color: p.deviceColor, island, statusBar: sb, statusBarColor: p.statusBarColor, glare: p.screenGlare };
    drawPhone(ctx, s.w, s.h, opts, blit, env.defaultFont);
    return;
  }
  if (!src) return;
  const r = Math.max(0, Math.min(p.radius ?? 0, s.w / 2, s.h / 2));
  // Тень рамки у прозрачной картинки — от самой рамки (подложки под картинкой нет).
  const frameShadow = !opaque && hasShadow(ctx) ? { color: ctx.shadowColor, blur: ctx.shadowBlur, x: ctx.shadowOffsetX, y: ctx.shadowOffsetY } : null;
  ctx.save();
  if (r > 0 && !opaque && hasShadow(ctx)) {
    // Скруглённая картинка с прозрачностью: тень — от её силуэта (альфа внутри маски скругления).
    // Раньше тень отбрасывала чёрная подложка формы экрана — и она просвечивала в прозрачных местах.
    shadowOfRounded(ctx, src, c, s, r, env, !!p.flipX);
  }
  if (r > 0 || opaque) {
    // Непрозрачное содержимое (видео): тень даёт подложка формы экрана — её всё равно закроет кадр.
    if (opaque && hasShadow(ctx)) fillRoundRect(ctx, -s.w / 2, -s.h / 2, s.w, s.h, r, "#000000");
    clearShadow(ctx);
    if (r > 0) {
      ctx.beginPath();
      roundRectPath(ctx, -s.w / 2, -s.h / 2, s.w, s.h, r);
      ctx.clip();
    }
  }
  blit(-s.w / 2, -s.h / 2, s.w, s.h);
  ctx.restore();
  clearShadow(ctx);
  const border = p.border;
  if (border && border.width > 0) {
    // Рамка снаружи края картинки, чтобы не съедать её пиксели.
    const bw = border.width;
    ctx.beginPath();
    roundRectPath(ctx, -s.w / 2 - bw / 2, -s.h / 2 - bw / 2, s.w + bw, s.h + bw, r > 0 ? r + bw / 2 : 0);
    ctx.lineWidth = bw;
    ctx.lineJoin = "round";
    ctx.strokeStyle = rgba(border.color);
    if (frameShadow) {
      ctx.shadowColor = frameShadow.color;
      ctx.shadowBlur = frameShadow.blur;
      ctx.shadowOffsetX = frameShadow.x;
      ctx.shadowOffsetY = frameShadow.y;
    }
    ctx.stroke();
    clearShadow(ctx);
  }
}

/** Сторона силуэта для тени: тень размыта, ей хватает маленькой копии (спрайт тени — 192 px). */
const SILHOUETTE_SIDE = 256;
const silhouettes = new WeakMap<object, Map<string, ScratchCanvas>>();

/**
 * Силуэт скруглённой картинки: окно crop, обрезанное маской скругления (альфа картинки сохраняется).
 * Кэш — на картинку и форму окна: на кадрах без анимации crop силуэт строится один раз.
 */
function roundedSilhouette(env: RenderEnv, src: PictureSource, c: Crop, aspect: number, relR: number): ScratchCanvas | null {
  if (!env.createCanvas) return null;
  const key = `${c.x.toFixed(3)},${c.y.toFixed(3)},${c.w.toFixed(3)},${c.h.toFixed(3)}|${aspect.toFixed(3)}|${relR.toFixed(3)}|${src.sx ?? 0},${src.sy ?? 0}`;
  let byImg = silhouettes.get(src.image as object);
  if (!byImg) {
    byImg = new Map();
    silhouettes.set(src.image as object, byImg);
  }
  const hit = byImg.get(key);
  if (hit) return hit;
  const w = aspect >= 1 ? SILHOUETTE_SIDE : Math.max(1, Math.round(SILHOUETTE_SIDE * aspect));
  const h = aspect >= 1 ? Math.max(1, Math.round(SILHOUETTE_SIDE / aspect)) : SILHOUETTE_SIDE;
  const canvas = env.createCanvas(w, h);
  const g = canvas.getContext("2d") as Ctx2D;
  g.imageSmoothingEnabled = true;
  const ox = src.sx ?? 0;
  const oy = src.sy ?? 0;
  g.drawImage(src.image as unknown as CanvasImageSource, ox + src.width * c.x, oy + src.height * c.y, src.width * c.w, src.height * c.h, 0, 0, w, h);
  // Маска скругления: всё вне скруглённого прямоугольника — прозрачно.
  g.globalCompositeOperation = "destination-in";
  fillRoundRect(g, 0, 0, w, h, relR * w, "#000000");
  g.globalCompositeOperation = "source-over";
  if (byImg.size > 8) byImg.clear();
  byImg.set(key, canvas);
  return canvas;
}

/** Только тень скруглённой картинки — по её силуэту; без фабрики холстов тени нет (но и чёрной подложки тоже). */
function shadowOfRounded(ctx: Ctx2D, src: PictureSource, c: Crop, s: Size, r: number, env: RenderEnv, flip: boolean): void {
  const sil = roundedSilhouette(env, src, c, s.w / Math.max(1e-6, s.h), r / Math.max(1e-6, s.w));
  if (!sil) return;
  ctx.save();
  if (flip) ctx.scale(-1, 1);
  drawShadowOnly(ctx, sil, 0, 0, sil.width, sil.height, -s.w / 2, -s.h / 2, s.w, s.h, env);
  ctx.restore();
}

/** Пропорция картинки, пока её нет: телефон — экран 9:19.5, иначе квадрат. */
function naturalOf(img: ImageLike | null, p: PictureProps): Size {
  if (img) return imageSize(img);
  return p.device === "phone" ? { w: 9, h: 19.5 } : { w: 1, h: 1 };
}

/**
 * Анимированная картинка (GIF/APNG/webm-alpha из библиотеки): кадр по локальному времени слоя —
 * гифка начинается с первого кадра, когда слой появился. Нет анимации — null (статичная).
 */
function animPicture(layer: ImageLayer, local: number, env: RenderEnv): PictureSource | null {
  if (!layer.props.asset_id || !env.getAnim) return null;
  const anim = env.getAnim(imageRef(layer));
  if (!anim || anim.times.length < 2) return null;
  const f = anim.frame(animFrameIndex(anim.times, anim.duration, local));
  return f ? { image: f.image, width: f.sw, height: f.sh, sx: f.sx, sy: f.sy } : null;
}

function animNatural(layer: ImageLayer, env: RenderEnv): Size | null {
  const anim = layer.props.asset_id ? env.getAnim?.(imageRef(layer)) : null;
  return anim && anim.times.length > 1 && anim.width > 0 && anim.height > 0 ? { w: anim.width, h: anim.height } : null;
}

export const imageRenderer: LayerRenderer<ImageLayer> = {
  multipart: true,
  measure(_ctx, layer, st: LayerState, env) {
    const natural = animNatural(layer, env) ?? naturalOf(env.getImage(imageRef(layer)), layer.props);
    return measurePicture(layer.props, st.crop, natural);
  },
  draw(ctx, layer, st, env) {
    const frame = animPicture(layer, st.local, env);
    if (frame) {
      // Пропорция — исходника (кадр листа превью бывает уменьшен), окно crop — от самого кадра.
      drawPicture(ctx, layer.props, st.crop, animNatural(layer, env) ?? { w: frame.width, h: frame.height }, frame, env);
      return;
    }
    const img = env.getImage(imageRef(layer));
    if (!img && layer.props.device !== "phone") return;
    const natural = naturalOf(img, layer.props);
    drawPicture(ctx, layer.props, st.crop, natural, img ? { image: img, width: natural.w, height: natural.h } : null, env);
  },
};

/** Эмодзи-слой: картинка Twemoji, при её отсутствии — символ системным шрифтом. */
export function drawEmoji(ctx: CanvasRenderingContext2D, char: string, size: number, env: RenderEnv): void {
  const img = env.getImage(emojiRef(char));
  if (img) {
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    drawImageLike(ctx, img, 0, 0, img.width, img.height, -size / 2, -size / 2, size, size, env);
    return;
  }
  ctx.font = emojiFont(size * 0.86);
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillStyle = "#ffffff";
  ctx.fillText(char, 0, size * 0.04);
}

export const emojiRenderer: LayerRenderer<EmojiLayer> = {
  measure(_ctx, layer) {
    const s = Math.max(8, layer.props.size ?? 160);
    return { w: s, h: s };
  },
  draw(ctx, layer, _st, env) {
    if (!layer.props.char) return;
    drawEmoji(ctx, layer.props.char, Math.max(8, layer.props.size ?? 160), env);
  },
};
