/**
 * Пресеты «плёнки» постобработки (``environment.post.look``): ``vhs`` — кассета (мыльная яркость, ещё более мыльный
 * и съехавший вправо цвет, строки развёртки, дрожание строк на двойках, полоса трекинга, зерно, виньетка, поднятые
 * чёрные, тёплый и приглушённый цвет), ``camcorder`` — бытовая камера (то же мягче, без полосы трекинга).
 *
 *     "post": {"look": "vhs", "lookStrength": 0.8}
 *     "post": {"look": {"preset": "vhs", "strength": 1, "scan": 0.25, "grain": 0.12}}
 *
 * Один дешёвый проход (последним в цепочке post.ts, после цветокоррекции, «бумаги» toon и вспышки — вспышку тоже
 * «записала» кассета). Всё — функция пикселя и времени кадра t: зерно — каждый кадр, дрожание строк — на двойках.
 */
import * as THREE from "three";

export interface LookParams {
  /** Размытие яркости по горизонтали (px при 1920), размытие цвета (px), сдвиг цвета вправо (px). */
  blur: number;
  bleed: number;
  chroma: number;
  /** Строки развёртки 0..1, дрожание строк (px), полоса трекинга 0..1, зерно 0..1, виньетка 0..1. */
  scan: number;
  jitter: number;
  band: number;
  grain: number;
  vignette: number;
  /** Подъём чёрных 0..0.2, насыщенность (1 — как есть), тепло −1..1 (синее…оранжевее), мягкие света 0..1. */
  lift: number;
  saturation: number;
  warm: number;
  rolloff: number;
}

export const LOOK_PRESETS: Record<string, LookParams> = {
  vhs: { blur: 2.2, bleed: 6, chroma: 4, scan: 0.22, jitter: 2.2, band: 0.7, grain: 0.1, vignette: 0.5, lift: 0.05, saturation: 0.86, warm: 0.06, rolloff: 0.35 },
  camcorder: { blur: 1.4, bleed: 3.5, chroma: 2, scan: 0.08, jitter: 0.9, band: 0, grain: 0.07, vignette: 0.38, lift: 0.03, saturation: 0.94, warm: 0.04, rolloff: 0.25 },
};

export type LookSpec = string | ({ preset?: string; strength?: number } & Partial<LookParams>);

/** Имя пресета, сила 0..1.5 и параметры (пресет + поправки); null — без «плёнки». */
export function resolveLook(look: LookSpec | undefined | null | false, strength?: number): { name: string; strength: number; p: LookParams } | null {
  if (!look) return null;
  const o = typeof look === "string" ? { preset: look } : look;
  const name = o.preset || "vhs";
  const base = LOOK_PRESETS[name] || LOOK_PRESETS.vhs;
  const p = { ...base } as LookParams;
  for (const k of Object.keys(base) as (keyof LookParams)[]) if (typeof (o as any)[k] === "number") p[k] = (o as any)[k];
  const s = Math.max(0, Math.min(1.5, (typeof look === "object" ? look.strength : undefined) ?? strength ?? 1));
  return { name: LOOK_PRESETS[name] ? name : "vhs", strength: s, p };
}

export const LookShader = {
  uniforms: {
    tDiffuse: { value: null as THREE.Texture | null },
    resolution: { value: new THREE.Vector2(1080, 1920) },
    time: { value: 0 },
    strength: { value: 1 },
    blur: { value: 2 }, bleed: { value: 6 }, chroma: { value: 4 },
    scan: { value: 0.2 }, jitter: { value: 2 }, band: { value: 0.7 }, grain: { value: 0.1 }, vignette: { value: 0.5 },
    lift: { value: 0.05 }, saturation: { value: 0.86 }, warm: { value: 0.06 }, rolloff: { value: 0.35 },
  },
  vertexShader: /* glsl */ `
    varying vec2 vUv;
    void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
  fragmentShader: /* glsl */ `
    uniform sampler2D tDiffuse;
    uniform vec2 resolution;
    uniform float time, strength, blur, bleed, chroma, scan, jitter, band, grain, vignette, lift, saturation, warm, rolloff;
    varying vec2 vUv;
    float h1(float n) { return fract(sin(n * 12.9898) * 43758.5453); }
    float h3(vec3 p) {
      p = fract(p * vec3(443.897, 441.423, 437.195));
      p += dot(p, p.yzx + 19.19);
      return fract((p.x + p.y) * p.z);
    }
    vec3 toYiq(vec3 c) { return vec3(dot(c, vec3(0.299, 0.587, 0.114)), dot(c, vec3(0.596, -0.274, -0.322)), dot(c, vec3(0.211, -0.523, 0.312))); }
    vec3 toRgb(vec3 c) { return vec3(c.x + 0.956 * c.y + 0.621 * c.z, c.x - 0.272 * c.y - 0.647 * c.z, c.x - 1.106 * c.y + 1.703 * c.z); }
    void main() {
      float S = strength;
      float k = resolution.y / 1920.0;          // px параметров заданы при высоте 1920
      float px = 1.0 / resolution.x;
      float fr = floor(time * 30.0 + 0.5);
      float two = floor(fr / 2.0);               // дрожание — на двойках
      float row = floor(vUv.y * resolution.y / max(1.0, 2.0 * k));
      // Дрожание строк + медленная волна + полоса трекинга (строки в ней рвёт сильнее).
      float bandY = fract(0.83 - time * 0.045);
      float inBand = band * S * smoothstep(0.022, 0.0, abs(vUv.y - bandY));
      float jit = (h1(row * 0.37 + two * 7.13) - 0.5) * jitter * k + sin(vUv.y * 21.0 + two * 0.7) * 0.4 * jitter * k;
      jit += (h1(row * 1.7 + fr) - 0.5) * 18.0 * k * inBand;
      vec2 uv = vUv + vec2(jit * S * px, 0.0);
      // Яркость — мягко по горизонтали; цвет — шире и со сдвигом вправо (узкая полоса цвета кассеты).
      float Y = 0.0, wy = 0.0;
      for (int i = -3; i <= 3; i++) {
        float w = exp(-float(i * i) / 4.5);
        Y += toYiq(texture2D(tDiffuse, uv + vec2(float(i) * blur * k * S * 0.5 * px, 0.0)).rgb).x * w;
        wy += w;
      }
      Y /= wy;
      vec2 IQ = vec2(0.0); float wc = 0.0;
      for (int i = -4; i <= 4; i++) {
        float w = exp(-float(i * i) / 8.0);
        vec2 o = vec2((float(i) * bleed * 0.35 - chroma) * k * S * px, 0.0);
        IQ += toYiq(texture2D(tDiffuse, uv + o).rgb).yz * w;
        wc += w;
      }
      IQ /= wc;
      vec3 src = texture2D(tDiffuse, vUv).rgb;
      vec3 col = mix(src, clamp(toRgb(vec3(Y, IQ)), 0.0, 1.0), clamp(S, 0.0, 1.0));
      // Мягкие света, поднятые чёрные, приглушённый тёплый цвет.
      col = mix(col, col / (1.0 + col * 0.6), rolloff * S);
      col = lift * S + col * (1.0 - lift * S);
      float l = dot(col, vec3(0.299, 0.587, 0.114));
      col = mix(vec3(l), col, mix(1.0, saturation, S));
      col *= vec3(1.0 + warm * S, 1.0 + warm * 0.25 * S, 1.0 - warm * S);
      // Строки развёртки (~320 строк на кадр), в полосе трекинга — белёсый шум.
      float period = max(2.0, resolution.y / 320.0);
      col *= 1.0 - scan * S * (0.5 + 0.5 * cos(6.2831853 * gl_FragCoord.y / period));
      col = mix(col, vec3(0.85 * h3(vec3(gl_FragCoord.xy * vec2(0.25, 1.0), fr))), inBand * 0.22);
      // Виньетка и зерно (каждый кадр, сильнее в тенях и средних).
      vec2 c = vUv - 0.5;
      float v = smoothstep(0.9, 0.2, length(c * vec2(1.0, 0.8)) * 1.3);
      col *= mix(1.0, v, vignette * S);
      float n = h3(vec3(gl_FragCoord.xy, fr)) - 0.5;
      col += n * grain * S * (1.0 - 0.6 * l);
      gl_FragColor = vec4(clamp(col, 0.0, 1.0), 1.0);
    }`,
};
