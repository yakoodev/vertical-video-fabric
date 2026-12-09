/**
 * Группы слоёв в редакторе: рамка слоя с учётом групп над ним, рамка самой группы (общая рамка детей,
 * повёрнута и отмасштабирована вместе с группой) и порядок слоёв на кадре для попадания мышью.
 * Рисование групп — groups.ts.
 */
import { isLayerActive, resolveLayer } from "./animate";
import type { CameraMatrix } from "./camera";
import { applyAffine, groupAffine, groupChain, groupWorldAffine, isGroup, kidsBounds, planGroups, GROUP_MAX_DEPTH, type Affine } from "./groups";
import { layerBox, visibleLayers, type FrameData, type LayerBox } from "./render";
import type { CaptionWord, Ctx2D, Layer, RenderEnv } from "./types";
import { refSize } from "./types";

/** Рамка в системе с матрицей `m`: центр переносится, размер — с масштабом, поворот — с поворотом матрицы. */
export function transformBox(box: LayerBox, m: Affine): LayerBox {
  const [cx, cy] = applyAffine(m, box.cx, box.cy);
  const k = Math.hypot(m[0], m[1]);
  return { cx, cy, w: box.w * k, h: box.h * k, rotation: box.rotation + (Math.atan2(m[1], m[0]) * 180) / Math.PI };
}

const levelsOf = (data?: CaptionWord[] | FrameData) => (data && !Array.isArray(data) ? data.levels : undefined);

/** Дети группы, видимые в момент t (прямые), в порядке списка. */
function kidsAt(all: readonly Layer[], group: Layer, t: number): Layer[] {
  return all.filter((l) => l.parent === group.id && l.id !== group.id && isLayerActive(l, t));
}

/** Рамка слоя в системе его группы (до матрицы группы); у группы — общая рамка её детей после её матрицы. */
function localBox(ctx: Ctx2D, all: readonly Layer[], layer: Layer, t: number, env: RenderEnv, data: CaptionWord[] | FrameData | undefined, cam: CameraMatrix | null | undefined, depth: number): LayerBox | null {
  if (!isGroup(layer)) return layerBox(ctx, layer, t, env, data, cam);
  if (depth >= GROUP_MAX_DEPTH) return null;
  const st = resolveLayer(layer, t, refSize(env), levelsOf(data));
  if (!st) return null;
  const b = kidsBounds(kidsAt(all, layer, t), (k) => localBox(ctx, all, k, t, env, data, cam, depth + 1));
  if (!b) return null;
  const inner: LayerBox = { cx: (b.x0 + b.x1) / 2, cy: (b.y0 + b.y1) / 2, w: b.x1 - b.x0, h: b.y1 - b.y0, rotation: 0 };
  return transformBox(inner, groupAffine(layer, st, env));
}

/**
 * Рамка слоя на кадре с учётом групп над ним (и рамка самой группы). null — слой (или его группа)
 * сейчас не виден. Без групп — как layerBox.
 */
export function groupedLayerBox(
  ctx: Ctx2D,
  all: readonly Layer[],
  layer: Layer,
  t: number,
  env: RenderEnv,
  data?: CaptionWord[] | FrameData,
  cam?: CameraMatrix | null,
): LayerBox | null {
  if (isGroup(layer) && !isLayerActive(layer, t)) return null;
  const world = groupWorldAffine(layer, all, t, env, levelsOf(data));
  if (!world) return null;
  const local = localBox(ctx, all, layer, t, env, data, cam, 0);
  return local ? transformBox(local, world) : null;
}

/**
 * Слои в порядке рисования кадра (снизу вверх) с группами, раскрытыми на месте группы: для попадания
 * мышью. Сами группы в список не входят — только то, что видно.
 */
export function drawOrder(all: Layer[], t: number): Layer[] {
  const visible = visibleLayers(all, t);
  const plan = planGroups(all, visible);
  if (!plan) return visible.filter((l) => !isGroup(l));
  const out: Layer[] = [];
  const expand = (g: Layer, depth: number) => {
    if (depth >= GROUP_MAX_DEPTH) return;
    for (const k of plan.kids.get(g.id) ?? []) {
      if (isGroup(k)) expand(k, depth + 1);
      else out.push(k);
    }
  };
  for (const l of visible) {
    if (plan.member.has(l.id)) continue;
    if (isGroup(l)) expand(l, 0);
    else out.push(l);
  }
  return out;
}

/**
 * Что выбрать кликом по слою `hit`: если он в группе — внешнюю группу (группа двигается целиком), а если
 * выделение уже внутри этой группы (сама группа или кто-то из её слоёв) — сам слой, как в Figma.
 */
export function pickTarget(all: readonly Layer[], hit: Layer, selectedId?: string | null): Layer {
  const chain = groupChain(hit, all);
  if (!chain.length) return hit;
  if (selectedId) {
    if (selectedId === hit.id || chain.some((g) => g.id === selectedId)) return hit;
    const sel = all.find((l) => l.id === selectedId);
    if (sel && groupChain(sel, all).some((g) => g.id === chain[0].id)) return hit;
  }
  return chain[0];
}
