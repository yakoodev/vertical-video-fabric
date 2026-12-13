/**
 * Рисованные 2D-эффекты поверх 3D (``animation.fx``): рисунки из celfx_shapes.ts — на холст и в спрайт лицом к
 * камере (наземные стоят низом на земле), фокус-линии — на весь кадр (плоскость перед камерой). Плоские цвета,
 * жёсткие края, обводка; смена рисунка — по расписанию (на двойках/тройках, холд ключевого) — кадр зависит только
 * от t: рисунок перерисовывается, когда меняется его номер, а фокус-линии (центр идёт за героем) — каждый кадр.
 */
import * as THREE from "three";
import { FX_FRAME, fxDrawing, fxDrawingAt, fxStart, type CelFxSpec, type Drawing, type Layer } from "./celfx_shapes.ts";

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
  g.beginPath();
  for (const p of polys) polyPath(g, p);
  g.fillStyle = l.fill;
  g.fill("nonzero");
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
}

export class CelFx {
  items: Item[] = [];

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
      this.items.push({ spec: s, screen, canvas, g, tex, obj, drawn: -1, anchor: null });
    }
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
      if (!st) continue;
      const follow = s.follow ?? f.follow;
      const p = where(s, follow ? t : fxStart(s));
      if (it.screen) {
        // Плоскость на весь кадр перед камерой; центр фокус-линий — проекция точки эффекта (или середина кадра).
        const d = Math.max(camera.near * 4, 0.05);
        const hh = 2 * d * Math.tan((camera.fov * Math.PI) / 360);
        const dir = camera.getWorldDirection(new THREE.Vector3());
        it.obj.position.copy(camera.position).addScaledVector(dir, d);
        it.obj.quaternion.copy(camera.quaternion);
        it.obj.scale.set(hh * camera.aspect, hh, 1);
        let center = [0, 0];
        if (p) {
          camera.updateMatrixWorld(true);
          const ndc = p.clone().project(camera);
          if (ndc.z < 1) center = [ndc.x, ndc.y / camera.aspect];
        }
        paintDrawing(it.g, fxDrawing(s, st.d, st.n, { aspect: camera.aspect, center }), it.canvas.width, it.canvas.height);
        it.tex.needsUpdate = true;
        continue;
      }
      if (p) it.obj.position.copy(p);
      const sc = s.scale ?? 0.6;
      it.obj.scale.set(sc, sc / f.aspect, 1);
      if (it.drawn !== st.d) {
        paintDrawing(it.g, fxDrawing(s, st.d, st.n), it.canvas.width, it.canvas.height);
        it.tex.needsUpdate = true;
        it.drawn = st.d;
      }
    }
  }
}
