/**
 * Правка групп: сгруппировать слои и разгруппировать (зеркало app/layer_groups.py — инструменты ИИ-монтажёра).
 * Чистые функции над `Layer[]`; редактор зовёт их из списка слоёв и инспектора.
 */
import { interpolateKeys } from "./keys";
import { applyAffine, groupAffine, groupChain, isGroup } from "./groups";
import type { GroupLayer, KeyPoint, Layer } from "./types";
import { REF_H, REF_W } from "./types";

const round = (v: number, digits = 4) => Number(v.toFixed(digits));

/** Слои, которые нельзя класть в группу: звук не рисуется, переход ведёт сцены сам. */
export function canGroup(layer: Layer): boolean {
  return layer.type !== "audio" && layer.type !== "transition";
}

/**
 * Сгруппировать слои `ids`: новая группа на время всех слоёв, точка группы — средний центр слоёв, дорожка —
 * верхняя из их дорожек, в списке — сразу за последним из них (рисуется там, где был верхний). Если все
 * слои были в одной группе, новая группа ложится в неё же. Меньше двух слоёв — без изменений (id null).
 */
export function groupLayers(layers: Layer[], ids: readonly string[], groupId: string, name?: string): { layers: Layer[]; id: string | null } {
  const want = new Set(ids);
  const members = layers.filter((l) => want.has(l.id) && canGroup(l));
  if (members.length < 2) return { layers, id: null };
  const parents = new Set(members.map((l) => l.parent ?? ""));
  const parent = parents.size === 1 ? [...parents][0] || null : null;
  const start = Math.min(...members.map((l) => l.start));
  const end = Math.max(...members.map((l) => l.end));
  const cx = members.reduce((s, l) => s + (l.x ?? 0.5), 0) / members.length;
  const cy = members.reduce((s, l) => s + (l.y ?? 0.5), 0) / members.length;
  const group: GroupLayer = {
    id: groupId,
    type: "group",
    name: name || "Группа",
    start: round(start, 3),
    end: round(end, 3),
    track: Math.max(...members.map((l) => l.track ?? 0)),
    x: round(cx),
    y: round(cy),
    props: {},
    ...(parent ? { parent } : {}),
  };
  const lastIndex = Math.max(...members.map((m) => layers.indexOf(m)));
  const out: Layer[] = [];
  layers.forEach((l, i) => {
    out.push(want.has(l.id) && canGroup(l) ? ({ ...l, parent: groupId } as Layer) : l);
    if (i === lastIndex) out.push(group);
  });
  return { layers: out, id: groupId };
}

/** Перенести ключи x/y слоя матрицей группы: при повороте оси смешиваются — ключи на общих моментах. */
function mapPositionKeys(layer: Layer, map: (x: number, y: number) => [number, number], mixes: boolean): Pick<Layer, "keys" | "x" | "y"> {
  const bx = layer.x ?? 0.5;
  const by = layer.y ?? 0.5;
  const [nx, ny] = map(bx, by);
  const kx = layer.keys?.x;
  const ky = layer.keys?.y;
  const keys = { ...(layer.keys ?? {}) };
  // Путь дугой (bend) при повороте и масштабе не меняется; ручки Безье — векторы, их ведёт та же матрица.
  const [zx, zy] = map(0, 0);
  const vec = (h: [number, number, number, number]): [number, number, number, number] => {
    const [ax, ay] = map(h[0], h[1]);
    const [bx2, by2] = map(h[2], h[3]);
    return [round(ax - zx), round(ay - zy), round(bx2 - zx), round(by2 - zy)];
  };
  const path = (p: KeyPoint | undefined) =>
    p ? { ...(p.bend ? { bend: p.bend } : {}), ...(p.handles ? { handles: vec(p.handles) } : {}) } : {};
  if (kx?.length || ky?.length) {
    if (!mixes) {
      if (kx?.length) keys.x = kx.map((p) => ({ ...p, v: round(map(p.v, by)[0]), ...path(p) }));
      if (ky?.length) keys.y = ky.map((p) => ({ ...p, v: round(map(bx, p.v)[1]) }));
    } else {
      const times = [...new Set([...(kx ?? []), ...(ky ?? [])].map((p) => p.t))].sort((a, b) => a - b);
      const easeAt = (pts: KeyPoint[] | undefined, t: number) => pts?.find((p) => p.t === t)?.ease;
      const nxk: KeyPoint[] = [];
      const nyk: KeyPoint[] = [];
      for (const t of times) {
        const [x, y] = map(interpolateKeys(kx, t, bx), interpolateKeys(ky, t, by));
        const ex = easeAt(kx, t) ?? easeAt(ky, t);
        const ey = easeAt(ky, t) ?? easeAt(kx, t);
        nxk.push({ t, v: round(x), ...(ex ? { ease: ex } : {}), ...path(kx?.find((p) => p.t === t)) });
        nyk.push({ t, v: round(y), ...(ey ? { ease: ey } : {}) });
      }
      keys.x = nxk;
      keys.y = nyk;
    }
  }
  return { x: round(nx), y: round(ny), keys };
}

/**
 * Разгруппировать: дети остаются в кадре там же, где были в покое группы — её масштаб, поворот и прозрачность
 * в покое «запекаются» в детей (база и ключи), дети переходят в группу уровнем выше. Ключи, вход/выход и петли
 * самой группы пропадают — об этом `lost`. `ref` — опорный кадр формата (поворот считается в px).
 */
export function ungroupLayer(
  layers: Layer[],
  groupId: string,
  ref: { w: number; h: number } = { w: REF_W, h: REF_H },
): { layers: Layer[]; lost: string[] } {
  const group = layers.find((l) => l.id === groupId);
  if (!isGroup(group)) return { layers, lost: [] };
  const s = group.scale ?? 1;
  const rot = group.rotation ?? 0;
  const op = group.opacity ?? 1;
  const M = groupAffine(group, { x: group.x ?? 0.5, y: group.y ?? 0.5, scale: s, rotation: rot }, { width: ref.w, height: ref.h });
  const map = (x: number, y: number): [number, number] => {
    const [px, py] = applyAffine(M, x * ref.w, y * ref.h);
    return [px / ref.w, py / ref.h];
  };
  const still = Math.abs(s - 1) < 1e-9 && Math.abs(rot) < 1e-9 && Math.abs(op - 1) < 1e-9;
  const lost: string[] = [];
  if (Object.values(group.keys ?? {}).some((k) => k?.length)) lost.push("ключи группы");
  if (group.in && group.in.type !== "none") lost.push("вход группы");
  if (group.out && group.out.type !== "none") lost.push("выход группы");
  const loops = Array.isArray(group.loop) ? group.loop : group.loop ? [group.loop] : [];
  if (loops.some((l) => l && l.type !== "none")) lost.push("петли группы");
  const out: Layer[] = [];
  for (const l of layers) {
    if (l.id === groupId) continue;
    if (l.parent !== groupId) {
      out.push(l);
      continue;
    }
    let next: Layer = { ...l };
    if (group.parent) next.parent = group.parent;
    else delete next.parent;
    if (!still) {
      next = { ...next, ...mapPositionKeys(next, map, Math.abs(rot) > 1e-9) } as Layer;
      const keys = { ...(next.keys ?? {}) };
      if (keys.scale?.length) keys.scale = keys.scale.map((p) => ({ ...p, v: round(p.v * s) }));
      if (keys.rotation?.length) keys.rotation = keys.rotation.map((p) => ({ ...p, v: round(p.v + rot, 2) }));
      if (keys.opacity?.length) keys.opacity = keys.opacity.map((p) => ({ ...p, v: round(p.v * op) }));
      next = { ...next, keys, scale: round((next.scale ?? 1) * s), rotation: round((next.rotation ?? 0) + rot, 2), opacity: round((next.opacity ?? 1) * op) } as Layer;
      if (!Object.keys(keys).length) delete next.keys;
    }
    out.push(next);
  }
  return { layers: out, lost };
}

/**
 * Сдвинуть группу целиком на (dx, dy) долей кадра: базу и ключи x/y группы и всех её слоёв. Так двигают
 * группу без ключей — точка покоя едет вместе с детьми.
 */
export function shiftGroup(layers: Layer[], groupId: string, dx: number, dy: number): Layer[] {
  const moved = new Set([groupId, ...layers.filter((l) => groupChain(l, layers).some((g) => g.id === groupId)).map((l) => l.id)]);
  return layers.map((l) => {
    if (!moved.has(l.id)) return l;
    const keys = { ...(l.keys ?? {}) };
    if (keys.x?.length) keys.x = keys.x.map((p) => ({ ...p, v: round(p.v + dx) }));
    if (keys.y?.length) keys.y = keys.y.map((p) => ({ ...p, v: round(p.v + dy) }));
    return { ...l, x: round((l.x ?? 0.5) + dx), y: round((l.y ?? 0.5) + dy), ...(l.keys ? { keys } : {}) } as Layer;
  });
}

/** Удалить группу вместе со всеми слоями внутри. */
export function removeGroupDeep(layers: Layer[], groupId: string): Layer[] {
  return layers.filter((l) => l.id !== groupId && !groupChain(l, layers).some((g) => g.id === groupId));
}
