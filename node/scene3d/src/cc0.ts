/**
 * CC0-ассеты Poly Haven и ambientCG (tools/cc0_assets.py): HDRI, PBR-текстуры, модели glTF — разбор ссылок сцены.
 *
 * Файлы — ``DATA_DIR/runtime/cc0/<источник>/<id>/`` с ``manifest.json`` (у владельца D:\vvf-data\runtime\cc0, в
 * контейнере /data/runtime/cc0); страница получает их по ``http://scene3d.local/cc0/…`` (render.mjs, ``--cc0``).
 *
 * Ссылки в сцене (docs/3d/models.md, раздел CC0):
 *   environment.hdri: "cc0:polyhaven/brown_photostudio_02" | {ref, intensity, background, blur, rotation, light, res}
 *   room.materials: {floor|walls|wall_back|…|ceiling: "cc0:ambientcg/Bricks075A" | {ref, tile, color, bump, detail}}
 *   objects[].model: "cc0:polyhaven/WoodenChair_01"; objects[].materials: {"*" | имя: "cc0:…"}; params.surface: "cc0:…"
 *
 * Здесь — только чистые функции (без three): разбор ссылки, адреса файлов, тайл, выбор файла HDRI. Загрузка — cc0_three.ts.
 */

export const CC0_ORIGIN = "http://scene3d.local/cc0/";
export const CC0_SOURCES = ["polyhaven", "ambientcg"] as const;
export type Cc0Source = (typeof CC0_SOURCES)[number];
export type Cc0Kind = "hdri" | "texture" | "model";

const REF = /^cc0:(polyhaven|ambientcg)\/([A-Za-z0-9_-]{1,80})$/;

export interface Cc0Ref { source: Cc0Source; id: string; ref: string; base: string }

export interface Cc0Manifest {
  version: number;
  ref: string;
  source: Cc0Source;
  id: string;
  kind: Cc0Kind;
  title?: string;
  license: string;
  author?: string;
  page?: string;
  resolution?: string;
  tags?: string[];
  files: Record<string, number>;
  bytes?: number;
  /** hdri: разрешение → файл .hdr. */
  hdri?: Record<string, string>;
  /** texture: карта (color, normal, roughness, ao, metalness, opacity) → файл. */
  maps?: Record<string, string>;
  /** texture: физический размер тайла [ширина, высота], м. */
  tile?: number[];
  /** model: файл .gltf. */
  model?: string;
  polycount?: number;
}

export function isCc0Ref(ref: unknown): ref is string {
  return typeof ref === "string" && REF.test(ref);
}

export function parseCc0(ref: unknown): Cc0Ref | null {
  if (typeof ref !== "string") return null;
  const m = REF.exec(ref);
  if (!m) return null;
  return { source: m[1] as Cc0Source, id: m[2], ref, base: `${CC0_ORIGIN}${m[1]}/${m[2]}/` };
}

/** Адрес файла ассета (имя — из манифеста; чужие пути, «..» и абсолютные — null). */
export function cc0FileUrl(ref: string, file: string): string | null {
  const r = parseCc0(ref);
  if (!r || typeof file !== "string" || !file) return null;
  const parts = file.split("/");
  if (parts.some((p) => !/^[A-Za-z0-9_.-]+$/.test(p) || p === "." || p === "..")) return null;
  return r.base + parts.map(encodeURIComponent).join("/");
}

export function manifestUrl(ref: string): string | null {
  const r = parseCc0(ref);
  return r ? r.base + "manifest.json" : null;
}

/** Проверка манифеста: вид, лицензия CC0, у вида — свой файл. Ошибка — строка, всё хорошо — null. */
export function manifestProblem(m: any, ref: string, kind?: Cc0Kind): string | null {
  if (!m || typeof m !== "object" || m.version !== 1) return `${ref}: нет манифеста`;
  if (m.ref !== ref) return `${ref}: манифест от ${m.ref}`;
  if (String(m.license || "").toUpperCase() !== "CC0-1.0") return `${ref}: лицензия ${m.license}, а не CC0`;
  if (kind && m.kind !== kind) return `${ref}: это ${m.kind}, а нужен ${kind}`;
  if (m.kind === "hdri" && !(m.hdri && Object.keys(m.hdri).length)) return `${ref}: нет файлов HDRI`;
  if (m.kind === "texture" && !m.maps?.color) return `${ref}: нет карты color`;
  if (m.kind === "model" && !m.model) return `${ref}: нет файла модели`;
  return null;
}

/**
 * Какой .hdr брать: явный res, если есть; фоном (виден в кадре) — самый крупный до 2k; только свет/отражения — 1k
 * (PMREM всё равно сводит к 256 на грань, а программному GL крупный файл — лишние секунды на кадр загрузки).
 */
export function pickHdri(m: Pick<Cc0Manifest, "hdri">, opts: { res?: string; background?: boolean } = {}): string | null {
  const files = m.hdri || {};
  if (opts.res && files[opts.res]) return files[opts.res];
  const order = opts.background ? ["2k", "1k", "4k"] : ["1k", "2k", "4k"];
  for (const r of order) if (files[r]) return files[r];
  const any = Object.values(files);
  return any.length ? any[0] : null;
}

export interface Cc0MaterialSpec {
  ref: string;
  /** Тайл, м: число или [ширина, высота]; по умолчанию — физический размер из манифеста, иначе 1 м. */
  tile?: number | number[];
  /** Множитель цвета карты (подкрасить кирпич под палитру сцены). */
  color?: string;
  /** Сила карты нормалей (PBR); в toon — normalToon. */
  bump?: number;
  /** Нормали в toon: 0 — гладко (только цвет), 1 — как в PBR. По умолчанию 0.35. */
  normalToon?: number;
  roughness?: number;
  metalness?: number;
  /** Детальность цвета 0..1: 1 — фото как есть, меньше — ближе к среднему тону (ровнее под cel-shading). */
  detail?: number;
  /** Поворот текстуры, ° (доски вдоль другой оси). */
  rotation?: number;
}

/** "cc0:…" или {ref|cc0: "cc0:…", …} → описание материала; не CC0 — null. */
export function materialSpec(v: unknown): Cc0MaterialSpec | null {
  if (typeof v === "string") return isCc0Ref(v) ? { ref: v } : null;
  if (!v || typeof v !== "object" || Array.isArray(v)) return null;
  const o = v as Record<string, any>;
  const ref = isCc0Ref(o.ref) ? o.ref : isCc0Ref(o.cc0) ? o.cc0 : null;
  if (!ref) return null;
  const { cc0: _c, ...rest } = o;
  return { ...rest, ref } as Cc0MaterialSpec;
}

/** Повтор текстуры при UV в метрах: 1 / тайл по осям. */
export function textureRepeat(spec: Pick<Cc0MaterialSpec, "tile">, man?: Pick<Cc0Manifest, "tile">): [number, number] {
  const t = spec.tile ?? man?.tile ?? 1;
  const [w, h] = Array.isArray(t) ? [Number(t[0]), Number(t[1] ?? t[0])] : [Number(t), Number(t)];
  const ok = (x: number) => (Number.isFinite(x) && x > 0.01 ? x : 1);
  return [1 / ok(w), 1 / ok(h)];
}

/** Ключ кэша материала (одинаковые стены делят текстуры и шейдер). */
export function materialKey(s: Cc0MaterialSpec): string {
  const { ref, tile, color, bump, normalToon, roughness, metalness, detail, rotation } = s;
  return JSON.stringify([ref, tile ?? null, color ?? null, bump ?? null, normalToon ?? null, roughness ?? null, metalness ?? null,
    detail ?? null, rotation ?? null]);
}

/** Комната: ключ room.materials → имена мешей buildRoom (floor, wall_back…, ceiling). */
export function roomTargets(key: string): string[] | null {
  if (key === "floor" || key === "ceiling") return [key];
  if (key === "walls" || key === "wall") return ["wall_back", "wall_front", "wall_left", "wall_right"];
  if (/^wall_(back|front|left|right)$/.test(key)) return [key];
  return null;
}

/** Все CC0-ссылки сцены с местом и нужным видом (для предзагрузки и проверки). */
export function specRefs(spec: any): { path: string; ref: string; kind: Cc0Kind }[] {
  const out: { path: string; ref: string; kind: Cc0Kind }[] = [];
  const env = spec?.environment || {};
  const h = typeof env.hdri === "string" ? env.hdri : env.hdri?.ref;
  if (typeof h === "string" && h.startsWith("cc0:")) out.push({ path: "environment.hdri", ref: h, kind: "hdri" });
  for (const [k, v] of Object.entries((spec?.room?.materials || {}) as Record<string, unknown>)) {
    const m = materialSpec(v);
    if (m) out.push({ path: `room.materials.${k}`, ref: m.ref, kind: "texture" });
  }
  const walk = (list: any[], at: string) => {
    (list || []).forEach((o, i) => {
      if (!o || typeof o !== "object") return;
      const p = `${at}[${i}]`;
      if (typeof o.model === "string" && o.model.startsWith("cc0:")) out.push({ path: `${p}.model`, ref: o.model, kind: "model" });
      for (const [k, v] of Object.entries((o.materials || {}) as Record<string, unknown>)) {
        const m = materialSpec(v);
        if (m) out.push({ path: `${p}.materials.${k}`, ref: m.ref, kind: "texture" });
      }
      const sf = materialSpec(o.params?.surface);
      if (sf) out.push({ path: `${p}.params.surface`, ref: sf.ref, kind: "texture" });
      walk(o.fallback, `${p}.fallback`);
      (o.mounts || []).forEach((mt: any, j: number) => walk(mt?.parts, `${p}.mounts[${j}].parts`));
    });
  };
  walk(spec?.objects, "objects");
  return out;
}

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
