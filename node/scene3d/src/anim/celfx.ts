/**
 * Рисованные 2D-эффекты поверх 3D (``animation.fx``): рисунки из celfx_shapes.ts — на холст и в спрайт лицом к
 * камере (наземные стоят низом на земле), фокус-линии — на весь кадр (плоскость перед камерой). Плоские цвета,
 * жёсткие края, обводка; смена рисунка — по расписанию (на двойках/тройках, холд ключевого) — кадр зависит только
 * от t: рисунок перерисовывается, когда меняется его номер, а фокус-линии (центр идёт за героем) — каждый кадр.
 *
 * Свет эффекта (``light``, celfx_light.ts): точечный свет в точке эффекта (над основанием), сила и цвет — по фазам
 * и с мерцанием на двойках; тёплая подсветка сцены (ambient, ``spill``) и ореол-спрайт позади рисунка (без bloom).
 * Свет создаётся сразу и не прячется (visible = false пересобрал бы шейдеры) — вне эффекта у него сила 0.
 */
import * as THREE from "three";
import { FX_FRAME, fxDrawing, fxDrawingAt, fxStart, type CelFxSpec, type Drawing, type Layer } from "./celfx_shapes.ts";
import { fxLightAt, fxLightOpts, type FxLightOpts } from "./celfx_light.ts";
import { haloSprite } from "../post.ts";

export type { CelFxSpec };

const BASE = 512;

/** Нарисовать рисунок на холст: единица — полширины холста, y вверх, (0, 0) — центр. */
export function paintDrawing(g: CanvasRenderingContext2D, dr: Drawing, w: number, h: number) {
  g.setTransform(1, 0, 0, 1, 0, 0);
  g.clearRect(0, 0, w, h);
  const k = w / 2;
  g.setTransform(k, 0, 0, -k, w / 2, h / 2);
  g.lineJoin = "round";
  g.lineCap = "round";
  for (const l of dr.layers) (l.kind === "blobs" ? paintBlobs : paintPolys)(g, l);
  g.setTransform(1, 0, 0, 1, 0, 0);
}

function polyPath(g: CanvasRenderingContext2D, p: number[][]) {
  g.moveTo(p[0][0], p[0][1]);
  for (let i = 1; i < p.length; i++) g.lineTo(p[i][0], p[i][1]);
  g.closePath();
}

function paintPolys(g: CanvasRenderingContext2D, l: Layer) {
  const polys = (l.polys || []).filter((p) => p.length >= 3);
  if (!polys.length) return;
  if (l.ink && l.inkW) {
    // Обводка всех фигур слоя — до заливки: внутренние стыки закрашиваются, остаётся внешний контур.
    g.beginPath();
    for (const p of polys) polyPath(g, p);
    g.strokeStyle = l.ink;
    g.lineWidth = l.inkW * 2;
    g.stroke();
  }
  // Каждая фигура — своей заливкой: в общем пути фигуры с разным обходом (язык + капля) гасят друг друга в пересечении
  // («дырки» в ядре огня).
  g.fillStyle = l.fill;
  for (const p of polys) {
    g.beginPath();
    polyPath(g, p);
    g.fill("nonzero");
  }
}

function paintBlobs(g: CanvasRenderingContext2D, l: Layer) {
  const bs = (l.blobs || []).filter((b) => b.r > 0);
  if (!bs.length) return;
  if (l.ink && l.inkW) {
    g.beginPath();
    for (const b of bs) {
      g.moveTo(b.x + b.r + l.inkW, b.y);
      g.arc(b.x, b.y, b.r + l.inkW, 0, Math.PI * 2);
    }
    g.fillStyle = l.ink;
    g.fill();
  }
  const L = l.lightDir || [-0.5, 0.86];
  for (const b of bs) {
    // Жёсткая cel-тень: круг тенью, сверху — светлый круг со сдвигом к свету (полумесяц тени с другой стороны), блик.
    g.beginPath();
    g.arc(b.x, b.y, b.r, 0, Math.PI * 2);
    g.fillStyle = l.shade || l.fill;
    g.fill();
    if (!l.shade && !l.light) continue;
    g.save();
    g.beginPath();
    g.arc(b.x, b.y, b.r, 0, Math.PI * 2);
    g.clip();
    g.beginPath();
    g.arc(b.x + L[0] * b.r * 0.24, b.y + L[1] * b.r * 0.24, b.r * 0.9, 0, Math.PI * 2);
    g.fillStyle = l.fill;
    g.fill();
    if (l.light) {
      g.beginPath();
      g.arc(b.x + L[0] * b.r * 0.42, b.y + L[1] * b.r * 0.42, b.r * 0.42, 0, Math.PI * 2);
      g.fillStyle = l.light;
      g.fill();
    }
    g.restore();
  }
}

interface Item {
  spec: CelFxSpec;
  screen: boolean;
  canvas: HTMLCanvasElement;
  g: CanvasRenderingContext2D;
  tex: THREE.CanvasTexture;
  obj: THREE.Sprite | THREE.Mesh;
  drawn: number;
  anchor: THREE.Vector3 | null;
  light: { opts: FxLightOpts; point: THREE.PointLight; amb: THREE.AmbientLight | null; halo: THREE.Sprite | null } | null;
  /** Готовые рисунки разгоревшегося огня/дыма (life = 1) по номеру: цикл идёт по кругу — фигуры не пересчитываются. */
  cache: Map<number, Drawing>;
}

/** Тени от света эффектов: один источник на сцену (первый с shadow), карта 256² — point-тень это 6 проходов сцены. */
export const FX_SHADOW_MAP = 256;

export class CelFx {
  items: Item[] = [];
  private shadowTaken = false;
  private tmpDir = new THREE.Vector3();
  private tmpP = new THREE.Vector3();

  constructor(specs: CelFxSpec[], scene: THREE.Scene, viewAspect: number) {
    for (const s of specs) {
      const f = FX_FRAME[s.type];
      if (!f) continue;
      const screen = !!f.screen && s.mode !== "parallel";
      const canvas = document.createElement("canvas");
      if (screen) {
        canvas.width = BASE;
        canvas.height = Math.round(BASE / viewAspect);
      } else {
        canvas.width = BASE;
        canvas.height = Math.round(BASE / f.aspect);
      }
      const g = canvas.getContext("2d")!;
      const tex = new THREE.CanvasTexture(canvas);
      tex.colorSpace = THREE.SRGBColorSpace;
      // Полосы скорости (parallel) — за героем (глубина), фокус-линии и звезда — поверх всего.
      const onTop = s.onTop ?? (s.type === "speedlines" && s.mode === "parallel" ? false : f.onTop);
      let obj: THREE.Sprite | THREE.Mesh;
      if (screen) {
        const m = new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthTest: false, depthWrite: false, toneMapped: false, fog: false });
        obj = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), m);
        obj.renderOrder = 30;
      } else {
        const m = new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: !onTop, depthWrite: false, toneMapped: false, alphaTest: 0.02, fog: false });
        const sp = new THREE.Sprite(m);
        sp.center.set(0.5, 0.5 + (f.anchorY * f.aspect) / 2);
        sp.renderOrder = onTop ? 22 : 12;
        obj = sp;
      }
      obj.frustumCulled = false;
      obj.visible = false;
      obj.userData.toon = false;
      obj.userData.outline = false;
      obj.name = `celfx:${s.type}`;
      scene.add(obj);
      this.items.push({ spec: s, screen, canvas, g, tex, obj, drawn: -1, anchor: null, light: screen ? null : this.makeLight(s, scene), cache: new Map() });
    }
  }

  private makeLight(s: CelFxSpec, scene: THREE.Scene): Item["light"] {
    const o = fxLightOpts(s);
    if (!o) return null;
    const point = new THREE.PointLight(o.color || "#ff9a3a", 0, o.radius, o.decay);
    point.name = `celfx-light:${s.type}`;
    if (o.shadow && !this.shadowTaken) {
      // Дёшево: тень даёт только первый свет эффекта с shadow, карта маленькая (рисованный огонь — тени мягкие не нужны).
      this.shadowTaken = true;
      point.castShadow = true;
      point.shadow.mapSize.set(FX_SHADOW_MAP, FX_SHADOW_MAP);
      point.shadow.bias = -0.003;
      point.shadow.normalBias = 0.03;
      point.shadow.camera.near = 0.1;
      point.shadow.camera.far = Math.max(4, o.radius);
    }
    scene.add(point);
    const amb = o.spill > 0 ? new THREE.AmbientLight(o.color || "#ff9a3a", 0) : null;
    if (amb) {
      amb.name = `celfx-spill:${s.type}`;
      scene.add(amb);
    }
    let halo: THREE.Sprite | null = null;
    if (o.halo > 0) {
      const sc = s.scale ?? 0.6;
      halo = haloSprite(o.color || "#ff8a2a", sc * 2.4 * o.halo);
      // За рисунком: свой порядок ниже, глубину проверяет (герой перед огнём закрывает ореол).
      halo.renderOrder = 4;
      halo.material.opacity = 0;
      halo.visible = false;
      halo.name = `celfx-halo:${s.type}`;
      scene.add(halo);
    }
    return { opts: o, point, amb, halo };
  }

  /** Свет эффектов на t: {тип: {k, color, phase}} — для журнала кадра. */
  lights(t: number, fps: number): Record<string, { k: number; color: string; phase: string }> {
    const out: Record<string, { k: number; color: string; phase: string }> = {};
    this.items.forEach((it, i) => {
      const L = it.light ? fxLightAt(it.spec, t, fps) : null;
      if (L) out[`${it.spec.type}#${i}`] = { ...L, k: Math.round(L.k * 1000) / 1000 };
    });
    return out;
  }

  /** Какие эффекты видны на t (для журнала кадра). */
  active(t: number, fps: number): string[] {
    return this.items.filter((it) => fxDrawingAt(it.spec, t, fps)).map((it) => `${it.spec.type}${it.spec.mode === "parallel" ? ":parallel" : ""}`);
  }

  /**
   * ``where(spec, at)`` — точка эффекта в мире на момент at (герой + кость или pos); наземные эффекты берут точку
   * на начале эффекта (пыль остаётся там, где приземлился), следящие — на текущем t.
   */
  update(t: number, fps: number, camera: THREE.PerspectiveCamera, where: (s: CelFxSpec, at: number) => THREE.Vector3 | null) {
    for (const it of this.items) {
      const s = it.spec, f = FX_FRAME[s.type];
      const st = fxDrawingAt(s, t, fps);
      it.obj.visible = !!st;
      const L = it.light;
      if (L) {
        L.point.intensity = 0;
        if (L.amb) L.amb.intensity = 0;
        if (L.halo) L.halo.visible = false;
      }
      if (!st) continue;
      const follow = s.follow ?? f.follow;
      const p = where(s, follow ? t : fxStart(s));
      if (L && p) {
        const lt = fxLightAt(s, t, fps);
        if (lt && lt.k > 0) {
          const sc = s.scale ?? 0.6;
          const o = L.opts;
          L.point.position.set(p.x + o.offset[0], p.y + o.offset[1] + (sc / f.aspect) * o.lift, p.z + o.offset[2]);
          L.point.color.set(lt.color);
          L.point.intensity = o.intensity * lt.k;
          if (L.amb) {
            L.amb.color.set(lt.color);
            L.amb.intensity = o.spill * Math.min(1.5, lt.k);
          }
          if (L.halo) {
            L.halo.position.copy(L.point.position);
            L.halo.material.color.set(lt.color);
            L.halo.material.opacity = Math.min(1, 0.4 * lt.k);
            L.halo.visible = true;
          }
        }
      }
      if (it.screen) {
        // Плоскость на весь кадр перед камерой; центр фокус-линий — проекция точки эффекта (или середина кадра).
        const d = Math.max(camera.near * 4, 0.05);
        const hh = 2 * d * Math.tan((camera.fov * Math.PI) / 360);
        const dir = camera.getWorldDirection(this.tmpDir);
        it.obj.position.copy(camera.position).addScaledVector(dir, d);
        it.obj.quaternion.copy(camera.quaternion);
        it.obj.scale.set(hh * camera.aspect, hh, 1);
        let center = [0, 0];
        if (p) {
          camera.updateMatrixWorld(true);
          const ndc = this.tmpP.copy(p).project(camera);
          if (ndc.z < 1) center = [ndc.x, ndc.y / camera.aspect];
        }
        paintDrawing(it.g, fxDrawing(s, st.d, st.n, { aspect: camera.aspect, center }), it.canvas.width, it.canvas.height);
        it.tex.needsUpdate = true;
        continue;
      }
      if (p) it.obj.position.copy(p);
      const sc = s.scale ?? 0.6;
      it.obj.scale.set(sc, sc / f.aspect, 1);
      // Зацикленные — по сквозному шагу (рисунки идут по кругу, но жизнь огня у шага своя).
      const key = st.step ?? st.d;
      if (it.drawn !== key) {
        // Разгоревшийся зацикленный эффект повторяет рисунки по кругу — фигуры из кэша (life = 1).
        const steady = f.loop && (st.life ?? 0) >= 0.999;
        let dr = steady ? it.cache.get(st.d) : undefined;
        if (!dr) {
          dr = fxDrawing(s, st.d, st.n, { life: st.life });
          if (steady) it.cache.set(st.d, dr);
        }
        paintDrawing(it.g, dr, it.canvas.width, it.canvas.height);
        it.tex.needsUpdate = true;
        it.drawn = key;
      }
    }
  }
}
