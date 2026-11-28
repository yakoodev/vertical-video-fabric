/**
 * Загрузка CC0-ассетов (cc0.ts) в three: манифесты, PBR-материалы из карт ambientCG/Poly Haven, HDRI для света,
 * отражений и (по просьбе) фона, адрес glTF-модели. Всё кэшируется: одинаковые стены делят текстуры и материал.
 *
 * Под toon (toon.ts) материал становится MeshToonMaterial: цвет карты остаётся, нормали — с силой
 * ``userData.toonNormal`` (0 — гладко), блики и отражения окружения toon не рисует — поэтому HDRI в toon-сцене
 * ещё и подкрашивает заливку: hemisphere-свет с цветом верха и низа HDRI (``light``), тени ступеней берут его цвет.
 */
import * as THREE from "three";
import { HDRLoader } from "three/examples/jsm/loaders/HDRLoader.js";
import { cc0FileUrl, manifestProblem, manifestUrl, materialKey, pickHdri, textureRepeat, type Cc0Kind, type Cc0Manifest,
  type Cc0MaterialSpec } from "./cc0.ts";

export interface HdriSpec {
  ref: string;
  /** Сила отражений/рассеянного света окружения (PBR-материалы), по умолчанию 0.6. */
  intensity?: number;
  /** Показать HDRI фоном: true — как есть, число 0..1 — с размытием. По умолчанию — нет (фон — environment.background). */
  background?: boolean | number;
  backgroundIntensity?: number;
  /** Поворот окружения вокруг вертикали, °. */
  rotation?: number;
  /** Заливка hemisphere цветом верха/низа HDRI: сила (в toon по умолчанию 0.6, без toon — 0). */
  light?: number;
  /** Файл: "1k" | "2k" (по умолчанию 1k для света, 2k для фона). */
  res?: string;
}

export interface HdriResult { texture: THREE.Texture; sky: THREE.Color; ground: THREE.Color; groundRatio: number }

const D2R = Math.PI / 180;

/** Средний цвет верхней и нижней полусферы равнопромежуточной карты (вес — cos широты). */
export function hemisphereColors(data: ArrayLike<number>, w: number, h: number, channels = 4): { sky: number[]; ground: number[] } {
  const acc = [[0, 0, 0, 0], [0, 0, 0, 0]];
  const stepY = Math.max(1, Math.floor(h / 128)), stepX = Math.max(1, Math.floor(w / 256));
  for (let y = 0; y < h; y += stepY) {
    const lat = (0.5 - (y + 0.5) / h) * Math.PI; // строка 0 — зенит
    if (Math.abs(lat) < 0.05) continue;
    const wgt = Math.cos(lat);
    const a = acc[lat > 0 ? 0 : 1];
    for (let x = 0; x < w; x += stepX) {
      const i = (y * w + x) * channels;
      const r = data[i], g = data[i + 1], b = data[i + 2];
      if (!(Number.isFinite(r) && Number.isFinite(g) && Number.isFinite(b))) continue;
      // Солнце и лампы не перетягивают средний тон: яркость каждого пикселя срезана.
      const k = Math.min(1, 8 / Math.max(1e-6, r, g, b));
      a[0] += r * k * wgt; a[1] += g * k * wgt; a[2] += b * k * wgt; a[3] += wgt;
    }
  }
  const avg = (a: number[]) => (a[3] > 0 ? [a[0] / a[3], a[1] / a[3], a[2] / a[3]] : [0.5, 0.5, 0.5]);
  return { sky: avg(acc[0]), ground: avg(acc[1]) };
}

/** Цвет оттенка (максимальный канал = 1) и яркость. */
function hue(c: number[]): { color: THREE.Color; lum: number } {
  const m = Math.max(1e-6, c[0], c[1], c[2]);
  return { color: new THREE.Color(c[0] / m, c[1] / m, c[2] / m), lum: 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2] };
}

export class Cc0Assets {
  manifests = new Map<string, Promise<Cc0Manifest>>();
  images = new Map<string, Promise<THREE.Texture>>();
  materials = new Map<string, Promise<THREE.MeshStandardMaterial>>();
  textureLoader = new THREE.TextureLoader();

  /** Манифест ассета нужного вида; ошибка — Error с понятной причиной (сцена ставит замену и пишет предупреждение). */
  manifest(ref: string, kind?: Cc0Kind): Promise<Cc0Manifest> {
    if (!this.manifests.has(ref)) {
      const url = manifestUrl(ref);
      this.manifests.set(ref, url ? fetch(url).then(async (r) => {
        if (!r.ok) throw new Error(`${ref}: не скачан (tools/cc0_assets.py)`);
        return r.json();
      }) : Promise.reject(new Error(`плохая CC0-ссылка: ${ref}`)));
    }
    return this.manifests.get(ref)!.then((m) => {
      const bad = manifestProblem(m, ref, kind);
      if (bad) throw new Error(bad);
      return m;
    });
  }

  /** Картинка карты (кэш по адресу и обработке); detail < 1 — цвет ближе к среднему тону. */
  image(url: string, srgb: boolean, detail = 1): Promise<THREE.Texture> {
    const key = `${url}|${srgb}|${detail}`;
    if (!this.images.has(key)) {
      this.images.set(key, this.textureLoader.loadAsync(url).then((t) => {
        let out: THREE.Texture = t;
        if (detail < 0.999) out = flatten(t, Math.max(0, detail));
        out.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
        out.wrapS = out.wrapT = THREE.RepeatWrapping;
        out.anisotropy = 8;
        return out;
      }));
    }
    return this.images.get(key)!;
  }

  /** PBR-материал из карт текстуры (UV — в метрах: boxUV сцены; повтор — 1/тайл). */
  material(spec: Cc0MaterialSpec): Promise<THREE.MeshStandardMaterial> {
    const key = materialKey(spec);
    if (!this.materials.has(key)) this.materials.set(key, this.buildMaterial(spec));
    return this.materials.get(key)!;
  }

  private async buildMaterial(spec: Cc0MaterialSpec): Promise<THREE.MeshStandardMaterial> {
    const man = await this.manifest(spec.ref, "texture");
    const [rx, ry] = textureRepeat(spec, man);
    const maps = man.maps || {};
    const load = async (name: string, srgb: boolean, detail = 1) => {
      const url = maps[name] ? cc0FileUrl(spec.ref, maps[name]) : null;
      if (!url) return null;
      const t = (await this.image(url, srgb, detail)).clone();
      t.repeat.set(rx, ry);
      t.rotation = (spec.rotation ?? 0) * D2R;
      t.needsUpdate = true;
      return t;
    };
    const [map, normalMap, roughnessMap, metalnessMap] = await Promise.all([
      load("color", true, spec.detail ?? 1), load("normal", false), load("roughness", false), load("metalness", false)]);
    const m = new THREE.MeshStandardMaterial({
      color: new THREE.Color(spec.color || "#ffffff"), map, normalMap, roughnessMap, metalnessMap,
      roughness: spec.roughness ?? 1, metalness: spec.metalness ?? (metalnessMap ? 1 : 0),
    });
    if (normalMap) m.normalScale.set(spec.bump ?? 1, spec.bump ?? 1);
    // «surface:» — стили lowpoly/flat не снимают с неё карты (как с процедурных поверхностей surfaces.ts).
    m.name = `surface:cc0/${man.id}`;
    m.userData.toonNormal = spec.normalToon ?? 0.35;
    m.userData.cc0 = spec.ref;
    return m;
  }

  /** Адрес .gltf модели (вложения — рядом, GLTFLoader найдёт их по относительным путям). */
  async modelUrl(ref: string): Promise<string> {
    const man = await this.manifest(ref, "model");
    const url = cc0FileUrl(ref, man.model!);
    if (!url) throw new Error(`${ref}: плохое имя файла модели`);
    return url;
  }

  /** HDRI: равнопромежуточная текстура (для PMREM и фона) и цвета верха/низа для заливки. */
  async hdri(spec: HdriSpec): Promise<HdriResult> {
    const man = await this.manifest(spec.ref, "hdri");
    const file = pickHdri(man, { res: spec.res, background: !!spec.background });
    const url = file ? cc0FileUrl(spec.ref, file) : null;
    if (!url) throw new Error(`${spec.ref}: нет файла HDRI`);
    const tex = await new HDRLoader().setDataType(THREE.FloatType).loadAsync(url);
    tex.mapping = THREE.EquirectangularReflectionMapping;
    const img = tex.image as { data: Float32Array; width: number; height: number };
    const hc = hemisphereColors(img.data, img.width, img.height, 4);
    const sky = hue(hc.sky), ground = hue(hc.ground);
    return { texture: tex, sky: sky.color, ground: ground.color, groundRatio: Math.max(0.15, Math.min(1, ground.lum / Math.max(1e-6, sky.lum))) };
  }
}

/** Цвет карты ближе к среднему тону: mix(пиксель, среднее, 1 − detail) — фото-шум меньше спорит с cel-ступенями. */
export function flatten(t: THREE.Texture, detail: number): THREE.Texture {
  const img = t.image as HTMLImageElement | ImageBitmap;
  const c = document.createElement("canvas");
  c.width = img.width;
  c.height = img.height;
  const g = c.getContext("2d", { willReadFrequently: true })!;
  g.drawImage(img, 0, 0);
  const d = g.getImageData(0, 0, c.width, c.height);
  const px = d.data;
  let r = 0, gg = 0, b = 0;
  const n = px.length / 4;
  for (let i = 0; i < px.length; i += 4) { r += px[i]; gg += px[i + 1]; b += px[i + 2]; }
  r /= n; gg /= n; b /= n;
  const k = 1 - detail;
  for (let i = 0; i < px.length; i += 4) {
    px[i] += (r - px[i]) * k;
    px[i + 1] += (gg - px[i + 1]) * k;
    px[i + 2] += (b - px[i + 2]) * k;
  }
  g.putImageData(d, 0, 0);
  const out = new THREE.CanvasTexture(c);
  out.flipY = t.flipY;
  out.colorSpace = t.colorSpace;
  out.wrapS = t.wrapS;
  out.wrapT = t.wrapT;
  out.repeat.copy(t.repeat);
  out.offset.copy(t.offset);
  out.channel = t.channel;
  return out;
}

/** HDRI по умолчанию: сила окружения (PBR) и заливки hemisphere в toon-сцене. */
export const HDRI_DEFAULTS = { intensity: 0.6, toonLight: 0.6 };
