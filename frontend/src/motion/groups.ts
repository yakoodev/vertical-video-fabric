/**
 * Группы слоёв: слой `group` сам не рисуется, а двигает своих детей (слои с `parent` = id группы) общим
 * трансформом. Дети сохраняют свои ключи и анимации — трансформ группы ложится поверх.
 *
 * Трансформ группы (px кадра): p' = T(x·W, y·H) · R(rotation) · S(scale) · T(−x₀·W, −y₀·H), где x₀/y₀ —
 * точка покоя группы (её база `x`/`y`, без ключей и анимаций), а x/y/scale/rotation — состояние группы в момент t
 * (resolveLayer: база → ключи → вход/выход → петли). Поэтому в покое (scale 1, rotation 0) группа ничего не
 * меняет: дети стоят там, где их поставили; ключи x/y и входы slide* двигают группу от точки покоя, а масштаб
 * и поворот — вокруг неё. Прозрачность, размытие и режим наложения группы — для всей группы разом (через
 * промежуточный холст во весь кадр, без «швов» на перекрытиях детей); wipe — маска по общей рамке детей.
 *
 * Где рисуется группа: на своём месте в порядке слоёв (дорожка, порядок в списке), все дети — там же, в своём
 * порядке. Видны дети, пока видна группа (её start..end, не hidden). Вложенные группы — до GROUP_MAX_DEPTH.
 *
 * Один и тот же код в превью и в рендере (render.ts зовёт drawLayerGroup, редактор — groupedLayerBox).
 */
import { resolveLayer, type LayerState } from "./animate";
import { clipMask } from "./masks";
import type { Levels } from "./levels";
import type { Ctx2D, GroupLayer, Layer, RenderEnv, ScratchCanvas } from "./types";
import { refSize } from "./types";

/** Глубже не вкладываем: защита от циклов и от «матрёшек», которые никто не разберёт. */
export const GROUP_MAX_DEPTH = 8;

/** Аффинная матрица канваса [a, b, c, d, e, f]: x' = a·x + c·y + e, y' = b·x + d·y + f. */
export type Affine = [number, number, number, number, number, number];

export const IDENTITY: Affine = [1, 0, 0, 1, 0, 0];

export function mulAffine(m: Affine, n: Affine): Affine {
  return [
    m[0] * n[0] + m[2] * n[1],
    m[1] * n[0] + m[3] * n[1],
    m[0] * n[2] + m[2] * n[3],
    m[1] * n[2] + m[3] * n[3],
    m[0] * n[4] + m[2] * n[5] + m[4],
    m[1] * n[4] + m[3] * n[5] + m[5],
  ];
}

export function invertAffine(m: Affine): Affine {
  const det = m[0] * m[3] - m[1] * m[2] || 1e-12;
  const a = m[3] / det;
  const b = -m[1] / det;
  const c = -m[2] / det;
  const d = m[0] / det;
  return [a, b, c, d, -(a * m[4] + c * m[5]), -(b * m[4] + d * m[5])];
}

export function applyAffine(m: Affine, x: number, y: number): [number, number] {
  return [m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]];
}

export const isGroup = (l: Layer | null | undefined): l is GroupLayer => !!l && l.type === "group";

/** Слои по id (кэш на массив слоёв: превью зовёт это каждый кадр). */
const byIdCache = new WeakMap<readonly Layer[], Map<string, Layer>>();

export function layersById(all: readonly Layer[]): Map<string, Layer> {
  let m = byIdCache.get(all);
  if (!m) {
    m = new Map(all.map((l) => [l.id, l]));
    byIdCache.set(all, m);
  }
  return m;
}

/**
 * Группы над слоем, от внешней к внутренней. Нет `parent`, родитель не найден или не группа — пусто
 * (слой сам по себе). Цикл или слишком глубоко — цепочка обрывается там, где пошёл повтор.
 */
export function groupChain(layer: Layer, all: readonly Layer[]): GroupLayer[] {
  const byId = layersById(all);
  const out: GroupLayer[] = [];
  const seen = new Set<string>([layer.id]);
  let cur: Layer | undefined = layer;
  while (cur?.parent && out.length < GROUP_MAX_DEPTH) {
    const p = byId.get(cur.parent);
    if (!isGroup(p) || seen.has(p.id)) break;
    seen.add(p.id);
    out.unshift(p);
    cur = p;
  }
  return out;
}

/** Есть ли в слоях хоть одна группа с детьми — иначе вся логика групп пропускается. */
export function hasGroups(all: readonly Layer[]): boolean {
  if (!all.some(isGroup)) return false;
  const byId = layersById(all);
  return all.some((l) => !!l.parent && isGroup(byId.get(l.parent)));
}

/** Все потомки группы (дети, дети вложенных групп), в порядке списка слоёв. */
export function groupDescendants(all: readonly Layer[], groupId: string): Layer[] {
  return all.filter((l) => l.id !== groupId && groupChain(l, all).some((g) => g.id === groupId));
}

/**
 * План групп кадра: какие видимые слои рисуются группой (`member` — их не рисовать по отдельности) и
 * прямые дети каждой видимой группы в порядке рисования. Слой из невидимой группы тоже в `member` — он
 * не рисуется вовсе. null — групп нет.
 */
export type GroupPlan = { member: Set<string>; kids: Map<string, Layer[]> };

export function planGroups(all: readonly Layer[], visible: readonly Layer[]): GroupPlan | null {
  if (!hasGroups(all)) return null;
  const shown = new Set(visible.map((l) => l.id));
  const member = new Set<string>();
  const kids = new Map<string, Layer[]>();
  for (const l of visible) {
    const chain = groupChain(l, all);
    if (!chain.length) continue;
    member.add(l.id);
    if (!chain.every((g) => shown.has(g.id))) continue;
    const parent = chain[chain.length - 1].id;
    let list = kids.get(parent);
    if (!list) kids.set(parent, (list = []));
    list.push(l);
  }
  return member.size ? { member, kids } : null;
}

/** Матрица группы в её состоянии `st` (px кадра): вокруг точки покоя группы. */
export function groupAffine(
  group: Layer,
  st: Pick<LayerState, "x" | "y" | "scale" | "rotation" | "sx" | "sy">,
  env: { width: number; height: number },
): Affine {
  const W = env.width;
  const H = env.height;
  const bx = (Number.isFinite(group.x) ? (group.x as number) : 0.5) * W;
  const by = (Number.isFinite(group.y) ? (group.y as number) : 0.5) * H;
  const r = (st.rotation * Math.PI) / 180;
  // Поворот × растяжение по осям группы (цикл rubberBand): столбцы матрицы — оси x и y группы.
  const kx = st.scale * (st.sx ?? 1);
  const ky = st.scale * (st.sy ?? 1);
  const a = kx * Math.cos(r);
  const b = kx * Math.sin(r);
  const c = -ky * Math.sin(r);
  const d = ky * Math.cos(r);
  return [a, b, c, d, st.x * W - (a * bx + c * by), st.y * H - (b * bx + d * by)];
}

/**
 * Общая матрица всех групп над слоем в момент t (px кадра). null — какая-то из групп сейчас не видна
 * (слой не рисуется); без групп — единичная.
 */
export function groupWorldAffine(layer: Layer, all: readonly Layer[], t: number, env: RenderEnv, levels?: Levels | null): Affine | null {
  let m: Affine = IDENTITY;
  for (const g of groupChain(layer, all)) {
    const st = resolveLayer(g, t, refSize(env), levels);
    if (!st) return null;
    m = mulAffine(m, groupAffine(g, st, env));
  }
  return m;
}

/* ---------- рисование ---------- */

/** Как рисовать ребёнка группы (render.ts: fx, слои «в мире», 3D, камера — как у одиночного слоя). */
export type PaintMember = (ctx: Ctx2D, layer: Layer) => void;
/** Рамка ребёнка в системе группы (px кадра до матрицы группы): для маски wipe. */
export type MemberBox = (layer: Layer) => { cx: number; cy: number; w: number; h: number; rotation: number } | null;

export type GroupDrawOptions = {
  plan: GroupPlan;
  t: number;
  env: RenderEnv;
  levels?: Levels | null;
  paint: PaintMember;
  box: MemberBox;
  /** Нужен ли ребёнку растровый перенос (наклон с перспективой сбрасывает матрицу холста). */
  raster: (layer: Layer) => boolean;
  /** Режим наложения → globalCompositeOperation. */
  composite: (layer: Layer) => GlobalCompositeOperation;
};

type Buf = { canvas: ScratchCanvas; ctx: Ctx2D };
const bufsByEnv = new WeakMap<RenderEnv, Buf[]>();

/** Холст во весь кадр на уровень вложенности (и второй — для растрового переноса). */
function groupBuffer(env: RenderEnv, slot: number): Buf | null {
  if (!env.createCanvas) return null;
  let list = bufsByEnv.get(env);
  if (!list) bufsByEnv.set(env, (list = []));
  let b = list[slot];
  if (!b || b.canvas.width !== env.width || b.canvas.height !== env.height) {
    const canvas = env.createCanvas(Math.max(1, env.width), Math.max(1, env.height));
    b = { canvas, ctx: canvas.getContext("2d") as Ctx2D };
    list[slot] = b;
  }
  return b;
}

function resetBuf(c: Ctx2D, W: number, H: number): void {
  c.setTransform(1, 0, 0, 1, 0, 0);
  c.globalAlpha = 1;
  c.globalCompositeOperation = "source-over";
  c.filter = "none";
  c.clearRect(0, 0, W, H);
}

function ctxAffine(ctx: Ctx2D): Affine {
  if (typeof ctx.getTransform !== "function") return IDENTITY;
  const m = ctx.getTransform();
  return [m.a, m.b, m.c, m.d, m.e, m.f];
}

/** Общая рамка прямых детей в системе группы — описанный прямоугольник их повёрнутых рамок. */
export function kidsBounds(kids: readonly Layer[], box: MemberBox): { x0: number; y0: number; x1: number; y1: number } | null {
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (const k of kids) {
    const b = box(k);
    if (!b || !(b.w > 0) || !(b.h > 0)) continue;
    const a = (b.rotation * Math.PI) / 180;
    const ex = (Math.abs(Math.cos(a)) * b.w + Math.abs(Math.sin(a)) * b.h) / 2;
    const ey = (Math.abs(Math.sin(a)) * b.w + Math.abs(Math.cos(a)) * b.h) / 2;
    x0 = Math.min(x0, b.cx - ex);
    y0 = Math.min(y0, b.cy - ey);
    x1 = Math.max(x1, b.cx + ex);
    y1 = Math.max(y1, b.cy + ey);
  }
  return x1 > x0 && y1 > y0 ? { x0, y0, x1, y1 } : null;
}

/**
 * Нарисовать группу со всеми видимыми детьми (вложенные группы — рекурсивно). Без прозрачности, размытия
 * и наложения матрица ставится прямо под детей (векторно, наезд остаётся резким); иначе дети рисуются на
 * холст во весь кадр и кладутся в кадр разом.
 */
export function drawLayerGroup(ctx: Ctx2D, group: GroupLayer, o: GroupDrawOptions, depth = 0): void {
  const st = resolveLayer(group, o.t, refSize(o.env), o.levels);
  if (!st || st.opacity <= 0.002 || st.scale <= 0.002 || st.wipe <= 0 || depth >= GROUP_MAX_DEPTH) return;
  const kids = o.plan.kids.get(group.id) ?? [];
  if (!kids.length) return;
  const M = groupAffine(group, st, o.env);
  const raster = kids.some((k) => !isGroup(k) && o.raster(k));
  const composite = o.composite(group);
  const blurPx = st.blur > 0.05 ? (st.blur * o.env.width * st.scale) / refSize(o.env).w : 0;
  const paintKids = (c: Ctx2D) => {
    for (const k of kids) {
      if (isGroup(k)) drawLayerGroup(c, k, o, depth + 1);
      else o.paint(c, k);
    }
  };
  const clipWipe = (c: Ctx2D) => {
    if (st.wipe >= 1 && !(st.mask && st.mask.p < 1)) return;
    const b = kidsBounds(kids, o.box);
    if (!b) return;
    // Фигурная маска входа группы (masks.ts) — по рамке детей.
    if (st.mask && st.mask.p < 1) clipMask(c, st.mask, b.x0 - 4, b.y0 - 4, b.x1 - b.x0 + 8, b.y1 - b.y0 + 8);
    if (st.wipe >= 1) return;
    c.beginPath();
    c.rect(b.x0 - 4, b.y0 - 4, (b.x1 - b.x0 + 8) * Math.max(0, st.wipe), b.y1 - b.y0 + 8);
    c.clip();
  };
  const needsBuf = st.opacity < 0.999 || blurPx > 0 || composite !== "source-over" || raster;
  const buf = needsBuf ? groupBuffer(o.env, depth * 2) : null;
  if (!buf) {
    // Прямой путь (или нет фабрики холстов): матрица и маска — прямо под детей; прозрачность без холста не передать.
    ctx.save();
    ctx.transform(...M);
    clipWipe(ctx);
    paintKids(ctx);
    ctx.restore();
    return;
  }
  const W = o.env.width;
  const H = o.env.height;
  const base = ctxAffine(ctx);
  const g = buf.ctx;
  resetBuf(g, W, H);
  let out = buf;
  if (!raster) {
    g.setTransform(...mulAffine(base, M));
    clipWipe(g);
    paintKids(g);
  } else {
    // Дети в перспективе сами ставят матрицу — рисуем их как есть и переносим группу картинкой.
    g.setTransform(...base);
    paintKids(g);
    const m = groupBuffer(o.env, depth * 2 + 1);
    if (m) {
      resetBuf(m.ctx, W, H);
      m.ctx.imageSmoothingEnabled = true;
      // Перенос в пикселях холста: base · M · base⁻¹.
      m.ctx.setTransform(...mulAffine(mulAffine(base, M), invertAffine(base)));
      m.ctx.drawImage(buf.canvas as unknown as CanvasImageSource, 0, 0);
      out = m;
    }
  }
  g.setTransform(1, 0, 0, 1, 0, 0);
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.globalAlpha = Math.min(1, st.opacity);
  ctx.globalCompositeOperation = composite;
  if (blurPx > 0) ctx.filter = `blur(${blurPx.toFixed(2)}px)`;
  ctx.drawImage(out.canvas as unknown as CanvasImageSource, 0, 0);
  ctx.restore();
}
