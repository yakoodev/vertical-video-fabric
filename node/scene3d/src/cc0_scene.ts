/**
 * CC0-ассеты в сцене движка (engine.ts зовёт отсюда, чтобы не раздувать сам движок): HDRI окружения, материалы
 * комнаты и вещей из PBR-карт, подготовка glTF-моделей Poly Haven под toon. Ссылки и форматы — cc0.ts, загрузка — cc0_three.ts.
 * Ассета нет (не скачан, не тот вид) — предупреждение в отчёте рендера, сцена остаётся со своим материалом/заменой.
 */
import * as THREE from "three";
import { materialSpec, roomTargets, type Cc0MaterialSpec } from "./cc0.ts";
import { Cc0Assets, flatten, HDRI_DEFAULTS, type HdriSpec } from "./cc0_three.ts";
import { boxUV } from "./surfaces.ts";
import type { RoomBuild } from "./room.ts";

const D2R = Math.PI / 180;

export function hdriSpec(v: unknown): HdriSpec | null {
  if (typeof v === "string") return { ref: v };
  if (v && typeof v === "object" && typeof (v as any).ref === "string") return v as HdriSpec;
  return null;
}

/**
 * HDRI: отражения и рассеянный свет PBR-материалов (scene.environment через PMREM), по просьбе — фон; в toon-сцене
 * (toon-материалы окружение не видят) — описание hemisphere-заливки цветом верха/низа HDRI. Возвращает её или null.
 */
export async function setupHdri(scene: THREE.Scene, renderer: THREE.WebGLRenderer, value: unknown, assets: Cc0Assets,
  warnings: string[], opts: { toon: boolean; envIntensity?: number }): Promise<{ type: "hemisphere"; id: string; color: string; ground: string; intensity: number } | null> {
  const s = hdriSpec(value);
  if (!s) {
    warnings.push("environment.hdri: нужна ссылка «cc0:polyhaven/<id>» или {ref, …}");
    return null;
  }
  let res;
  try {
    res = await assets.hdri(s);
  } catch (e) {
    warnings.push(`environment.hdri: ${(e as Error).message} — окружение по умолчанию`);
    return null;
  }
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromEquirectangular(res.texture).texture;
  pmrem.dispose();
  scene.environmentIntensity = s.intensity ?? opts.envIntensity ?? HDRI_DEFAULTS.intensity;
  const rot = (s.rotation ?? 0) * D2R;
  scene.environmentRotation.set(0, rot, 0);
  if (s.background) {
    scene.background = res.texture;
    scene.backgroundRotation.set(0, rot, 0);
    scene.backgroundBlurriness = typeof s.background === "number" ? Math.max(0, Math.min(1, s.background)) : 0;
    scene.backgroundIntensity = s.backgroundIntensity ?? 1;
  } else {
    res.texture.dispose();
  }
  const light = s.light ?? (opts.toon ? HDRI_DEFAULTS.toonLight : 0);
  if (!(light > 0)) return null;
  const ground = res.ground.clone().multiplyScalar(res.groundRatio);
  return { type: "hemisphere", id: "hdri_fill", color: "#" + res.sky.getHexString(), ground: "#" + ground.getHexString(), intensity: light };
}

/** Материал на меш с UV в метрах (box mapping в мировом масштабе меша); геометрия — своя копия. */
export function surfaceMesh(mesh: THREE.Mesh, mat: THREE.Material, slot?: number, uv: "box" | "model" = "box") {
  if (uv === "box" && !mesh.userData.cc0BoxUV) {
    mesh.updateWorldMatrix(true, false);
    const sc = new THREE.Vector3().setFromMatrixScale(mesh.matrixWorld);
    mesh.geometry = boxUV(mesh.geometry.clone(), new THREE.Matrix4().makeScale(sc.x, sc.y, sc.z));
    mesh.userData.cc0BoxUV = true;
  }
  if (slot !== undefined && Array.isArray(mesh.material)) mesh.material[slot] = mat;
  else mesh.material = mat;
}

async function loadMat(assets: Cc0Assets, spec: Cc0MaterialSpec, where: string, warnings: string[]): Promise<THREE.MeshStandardMaterial | null> {
  try {
    return await assets.material(spec);
  } catch (e) {
    warnings.push(`${where}: ${(e as Error).message} — свой материал`);
    return null;
  }
}

/** room.materials: {floor|walls|wall_back…|ceiling: "cc0:…" | {ref, tile, color, bump, detail}}. */
export async function roomMaterials(room: RoomBuild, mats: Record<string, unknown>, assets: Cc0Assets, warnings: string[]) {
  room.group.updateMatrixWorld(true);
  for (const [key, v] of Object.entries(mats || {})) {
    const spec = materialSpec(v);
    const names = roomTargets(key);
    if (!spec || !names) {
      warnings.push(`room.materials.${key}: ${names ? "нужна ссылка «cc0:…»" : "ключ — floor, walls, wall_back|front|left|right, ceiling"}`);
      continue;
    }
    const mat = await loadMat(assets, spec, `room.materials.${key}`, warnings);
    if (!mat) continue;
    for (const name of names) {
      const mesh = room.group.getObjectByName(name) as THREE.Mesh | undefined;
      if (!mesh?.isMesh) continue;
      surfaceMesh(mesh, mat);
      room.materials[name] = mat;
    }
  }
}

/** objects[].materials с CC0-значениями: материал меша с этим именем (или "*") — из карт. Остальные значения — не трогает. */
export async function objectMaterials(root: THREE.Object3D, mats: Record<string, unknown>, assets: Cc0Assets, warnings: string[], id: string) {
  const specs = Object.entries(mats || {}).map(([k, v]) => [k, materialSpec(v)] as const).filter(([, s]) => s);
  if (!specs.length) return;
  const loaded: Record<string, THREE.Material | null> = {};
  for (const [k, s] of specs) loaded[k] = await loadMat(assets, s!, `объект ${id}: materials.${k}`, warnings);
  const uvOf = (k: string) => ((specs.find(([n]) => n === k)?.[1] as any)?.uv === "model" ? "model" : "box");
  root.updateMatrixWorld(true);
  const meshes: THREE.Mesh[] = [];
  root.traverse((c: any) => c.isMesh && meshes.push(c));
  for (const mesh of meshes) {
    const list = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    list.forEach((m, i) => {
      const k = m.name in loaded ? m.name : "*" in loaded ? "*" : null;
      if (!k || !loaded[k]) return;
      surfaceMesh(mesh, loaded[k]!, Array.isArray(mesh.material) ? i : undefined, uvOf(k));
    });
  }
}

/** Значения materials без CC0 — для обычной перекраски (applyMaterials движка). */
export function plainMaterials<T extends Record<string, any>>(mats: T): T {
  return Object.fromEntries(Object.entries(mats || {}).filter(([, v]) => !materialSpec(v))) as T;
}

/**
 * Модель Poly Haven под toon: нормали карты — слабее (иначе фото-рельеф дробит cel-ступени), цвет карты по желанию ближе
 * к среднему тону (``detail`` < 1), вырезанные по альфе листья/кружева — без обводки (оболочка рисовала бы прямоугольник
 * всей карточки). Карты общие у экземпляров одной модели — ровная копия карты кэшируется на ней самой.
 */
export function prepareCc0Model(src: THREE.Object3D, opts: { normalToon?: number; detail?: number } = {}) {
  const detail = opts.detail ?? 1;
  src.traverse((c: any) => {
    if (!c.isMesh) return;
    const list = Array.isArray(c.material) ? c.material : [c.material];
    for (const m of list) {
      if (!m) continue;
      if (m.normalMap && m.userData.toonNormal === undefined) m.userData.toonNormal = opts.normalToon ?? 0.35;
      if (m.alphaTest > 0 || (m.transparent && m.map)) c.userData.outline = false;
      if (m.map && detail < 0.999 && m.map.image) {
        const cache = (m.map.userData.cc0Flat ||= {}) as Record<string, THREE.Texture>;
        m.map = cache[detail] ||= flatten(m.map, detail);
      }
    }
  });
}
