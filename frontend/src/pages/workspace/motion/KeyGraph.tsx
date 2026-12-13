/**
 * График ключей одного свойства: график значения и график скорости (как Graph Editor в After Effects).
 *
 * Отрезок между двумя ключами задаётся двумя сторонами «скорость + влияние» (frontend/src/motion/temporal.ts):
 * на графике значения это ручки Безье (дальше по времени — больше влияние, круче — быстрее), на графике скорости —
 * горизонтальные усики у ключей (высота — скорость, длина — влияние). Тянем любую ручку — пишутся `easeOut` первого
 * ключа и `easeIn` второго; движок (превью и рендер) считает ту же кривую cubic-bezier. Отрезок без сторон рисуется
 * своим пресетом `ease`, первая правка ручки начинает с той же формы.
 */
import { useMemo, useRef, useState } from "react";
import {
  EASING_LABELS,
  EASING_NAMES,
  hasTemporal,
  interpolateKeys,
  keysSpeed,
  segmentSides,
  type AnimatableProp,
  type Easing,
  type KeyPoint,
  type Layer,
  type TemporalEase,
} from "@/motion";

const PROP_LABELS: Partial<Record<AnimatableProp, [string, number, string]>> = {
  x: ["X", 100, "%"],
  y: ["Y", 100, "%"],
  scale: ["Масштаб", 100, "%"],
  rotation: ["Поворот", 1, "°"],
  opacity: ["Непрозр.", 100, "%"],
  progress: ["Прогресс", 100, "%"],
  z: ["Глубина", 1, "px"],
  rotX: ["Наклон X", 1, "°"],
  rotY: ["Наклон Y", 1, "°"],
  cropX: ["Окно X", 100, "%"],
  cropY: ["Окно Y", 100, "%"],
  cropW: ["Окно Ш", 100, "%"],
  cropH: ["Окно В", 100, "%"],
};

const W = 280;
const VH = 120;
const SH = 84;
const PAD = 12;
const N = 140;

const r3 = (v: number) => Math.round(v * 1000) / 1000;
const r2 = (v: number) => Math.round(v * 100) / 100;
const sortPts = (pts: KeyPoint[]) => [...pts].sort((a, b) => a.t - b.t);

type Drag = { graph: "value" | "speed"; side: "out" | "in" } | null;

export function KeyGraph({ layer, keyT, onChange }: { layer: Layer; keyT: number; onChange: (next: Layer) => void }) {
  const props = (Object.keys(PROP_LABELS) as AnimatableProp[]).filter((p) => (layer.keys?.[p]?.length ?? 0) >= 2);
  const [picked, setPicked] = useState<AnimatableProp | null>(null);
  const prop = picked && props.includes(picked) ? picked : props[0];
  const pts = useMemo(() => sortPts(layer.keys?.[prop] ?? []), [layer.keys, prop]);
  const autoSeg = Math.max(0, Math.min(pts.length - 2, pts.findIndex((p, i) => i < pts.length - 1 && keyT >= p.t && keyT < pts[i + 1].t)));
  const [segPick, setSegPick] = useState<number | null>(null);
  const seg = segPick !== null && segPick < pts.length - 1 ? segPick : autoSeg;
  const valueRef = useRef<SVGSVGElement>(null);
  const speedRef = useRef<SVGSVGElement>(null);
  const drag = useRef<Drag>(null);
  if (!prop || pts.length < 2) return null;
  const [label, k, unit] = PROP_LABELS[prop] ?? [prop, 1, ""];

  const t0 = pts[0].t;
  const t1 = pts[pts.length - 1].t;
  const tSpan = Math.max(1e-3, t1 - t0);
  const samples = Array.from({ length: N + 1 }, (_, i) => t0 + (tSpan * i) / N);
  const vals = samples.map((t) => interpolateKeys(pts, t, 0));
  const speeds = samples.map((t) => keysSpeed(pts, t));
  const a = pts[seg];
  const b = pts[seg + 1];
  const segT = Math.max(1e-3, b.t - a.t);
  const dv = b.v - a.v;
  const avg = dv / segT;
  const [sOut, sIn] = segmentSides(a, b);
  const temporal = hasTemporal(a, b);

  // Поля графиков (значение и скорость в своих единицах, + место под ручки).
  const hv = [sOut, sIn].map((s, i) => (i === 0 ? a.v + s.speed * s.influence * dv : b.v - s.speed * s.influence * dv));
  const vLo0 = Math.min(...vals, ...hv);
  const vHi0 = Math.max(...vals, ...hv);
  const vPad = (vHi0 - vLo0) * 0.08 || 0.05;
  const [vLo, vHi] = [vLo0 - vPad, vHi0 + vPad];
  const handleSpeeds = [sOut.speed * avg, sIn.speed * avg];
  const sLo0 = Math.min(0, ...speeds, ...handleSpeeds);
  const sHi0 = Math.max(0, ...speeds, ...handleSpeeds);
  const sPad = (sHi0 - sLo0) * 0.1 || 0.05;
  const [sLo, sHi] = [sLo0 - sPad, sHi0 + sPad];
  const X = (t: number) => PAD + ((t - t0) / tSpan) * (W - 2 * PAD);
  const T = (px: number) => t0 + ((px - PAD) / (W - 2 * PAD)) * tSpan;
  const YV = (v: number) => VH - PAD - ((v - vLo) / (vHi - vLo)) * (VH - 2 * PAD);
  const VY = (py: number) => vLo + ((VH - PAD - py) / (VH - 2 * PAD)) * (vHi - vLo);
  const YS = (s: number) => SH - PAD - ((s - sLo) / (sHi - sLo)) * (SH - 2 * PAD);
  const SY = (py: number) => sLo + ((SH - PAD - py) / (SH - 2 * PAD)) * (sHi - sLo);
  const line = (ys: number[], y: (v: number) => number) => ys.map((v, i) => `${i ? "L" : "M"}${X(samples[i]).toFixed(1)},${y(v).toFixed(1)}`).join(" ");

  /** Записать стороны отрезка: обе явно (первая правка фиксирует форму пресета), потом правленая. */
  const writeSides = (out: TemporalEase | null, into: TemporalEase | null, which: number = seg) => {
    const next = pts.map((p, i) => {
      if (i === which) {
        const { easeOut: _o, ...rest } = p;
        return out ? { ...rest, easeOut: { speed: r3(out.speed), influence: r3(out.influence) } } : rest;
      }
      if (i === which + 1) {
        const { easeIn: _i, ...rest } = p;
        return into ? { ...rest, easeIn: { speed: r3(into.speed), influence: r3(into.influence) } } : rest;
      }
      return p;
    });
    onChange({ ...layer, keys: { ...(layer.keys ?? {}), [prop]: next } });
  };
  const setSide = (side: "out" | "in", te: TemporalEase) => {
    const clean = { speed: Math.max(-50, Math.min(50, te.speed)), influence: Math.min(1, Math.max(0.01, te.influence)) };
    writeSides(side === "out" ? clean : sOut, side === "in" ? clean : sIn);
  };

  const local = (svg: SVGSVGElement | null, e: React.PointerEvent, h: number) => {
    if (!svg) return { px: 0, py: 0 };
    const r = svg.getBoundingClientRect();
    return { px: ((e.clientX - r.left) / r.width) * W, py: ((e.clientY - r.top) / r.height) * h };
  };
  const move = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    if (d.graph === "value") {
      const { px, py } = local(valueRef.current, e, VH);
      const t = T(px);
      const v = VY(py);
      if (d.side === "out") {
        const inf = (t - a.t) / segT;
        setSide("out", { influence: inf, speed: Math.abs(dv) > 1e-9 && inf > 0.01 ? (v - a.v) / dv / inf : sOut.speed });
      } else {
        const inf = (b.t - t) / segT;
        setSide("in", { influence: inf, speed: Math.abs(dv) > 1e-9 && inf > 0.01 ? (b.v - v) / dv / inf : sIn.speed });
      }
    } else {
      const { px, py } = local(speedRef.current, e, SH);
      const t = T(px);
      const s = SY(py);
      const speed = Math.abs(avg) > 1e-9 ? s / avg : 0;
      if (d.side === "out") setSide("out", { influence: (t - a.t) / segT, speed });
      else setSide("in", { influence: (b.t - t) / segT, speed });
    }
  };
  const start = (graph: "value" | "speed", side: "out" | "in") => (e: React.PointerEvent) => {
    e.stopPropagation();
    drag.current = { graph, side };
    (e.currentTarget as SVGElement).ownerSVGElement?.setPointerCapture?.(e.pointerId);
  };
  const end = () => (drag.current = null);
  const pickSeg = (ref: React.RefObject<SVGSVGElement>, h: number) => (e: React.PointerEvent) => {
    if (drag.current) return;
    const t = T(local(ref.current, e, h).px);
    const i = pts.findIndex((p, j) => j < pts.length - 1 && t >= p.t && t < pts[j + 1].t);
    if (i >= 0) setSegPick(i);
  };

  const p1 = { x: X(a.t + sOut.influence * segT), y: YV(hv[0]) };
  const p2 = { x: X(b.t - sIn.influence * segT), y: YV(hv[1]) };
  const s1 = { x: X(a.t + sOut.influence * segT), y: YS(handleSpeeds[0]) };
  const s2 = { x: X(b.t - sIn.influence * segT), y: YS(handleSpeeds[1]) };
  const nowX = keyT >= t0 && keyT <= t1 ? X(keyT) : null;
  const sideRow = (side: "out" | "in", s: TemporalEase, title: string) => (
    <div className="kg-side" title={title}>
      <span className="li-cap">{side === "out" ? "Выход" : "Вход"}</span>
      <label>
        скорость ×
        <input
          className="input"
          type="number"
          step={0.1}
          value={r2(s.speed)}
          onChange={(e) => Number.isFinite(Number(e.target.value)) && setSide(side, { ...s, speed: Number(e.target.value) })}
        />
      </label>
      <label>
        влияние %
        <input
          className="input"
          type="number"
          step={1}
          min={1}
          max={100}
          value={Math.round(s.influence * 100)}
          onChange={(e) => Number.isFinite(Number(e.target.value)) && setSide(side, { ...s, influence: Number(e.target.value) / 100 })}
        />
      </label>
    </div>
  );

  return (
    <div className="kg">
      <div className="kg-head">
        <select className="input kg-prop" value={prop} onChange={(e) => setPicked(e.target.value as AnimatableProp)} title="Какое свойство показать на графике">
          {props.map((p) => (
            <option key={p} value={p}>
              {PROP_LABELS[p]?.[0] ?? p}
            </option>
          ))}
        </select>
        <button type="button" className="btn ghost sm" disabled={seg <= 0} onClick={() => setSegPick(seg - 1)} title="Предыдущий отрезок">
          ‹
        </button>
        <span className="kg-seg mono">
          {seg + 1}/{pts.length - 1}: {r2(a.t)}→{r2(b.t)} с
        </span>
        <button type="button" className="btn ghost sm" disabled={seg >= pts.length - 2} onClick={() => setSegPick(seg + 1)} title="Следующий отрезок">
          ›
        </button>
      </div>
      <svg
        ref={valueRef}
        className="kg-graph"
        viewBox={`0 0 ${W} ${VH}`}
        style={{ aspectRatio: `${W} / ${VH}` }}
        onPointerMove={move}
        onPointerUp={end}
        onPointerLeave={end}
        onPointerDown={pickSeg(valueRef, VH)}
        aria-label={`График значения: ${label}`}
      >
        <rect x={X(a.t)} y={PAD / 2} width={X(b.t) - X(a.t)} height={VH - PAD} className="kg-band" />
        {nowX !== null ? <line x1={nowX} x2={nowX} y1={0} y2={VH} className="kg-now" /> : null}
        <path d={line(vals, YV)} className="kg-curve" />
        <line x1={X(a.t)} y1={YV(a.v)} x2={p1.x} y2={p1.y} className="kg-arm" />
        <line x1={X(b.t)} y1={YV(b.v)} x2={p2.x} y2={p2.y} className="kg-arm" />
        {pts.map((p, i) => (
          <rect key={i} x={X(p.t) - 4} y={YV(p.v) - 4} width={8} height={8} transform={`rotate(45 ${X(p.t)} ${YV(p.v)})`} className={`kg-key${i === seg || i === seg + 1 ? " on" : ""}`} />
        ))}
        <circle cx={p1.x} cy={p1.y} r={5.5} className="kg-handle" onPointerDown={start("value", "out")} />
        <circle cx={p2.x} cy={p2.y} r={5.5} className="kg-handle" onPointerDown={start("value", "in")} />
        <text x={PAD} y={10} className="kg-axis">
          {label}, {unit}: {r2(vHi * k)} … {r2(vLo * k)}
        </text>
      </svg>
      <svg
        ref={speedRef}
        className="kg-graph"
        viewBox={`0 0 ${W} ${SH}`}
        style={{ aspectRatio: `${W} / ${SH}` }}
        onPointerMove={move}
        onPointerUp={end}
        onPointerLeave={end}
        onPointerDown={pickSeg(speedRef, SH)}
        aria-label={`График скорости: ${label}`}
      >
        <rect x={X(a.t)} y={PAD / 2} width={X(b.t) - X(a.t)} height={SH - PAD} className="kg-band" />
        <line x1={PAD} x2={W - PAD} y1={YS(0)} y2={YS(0)} className="kg-zero" />
        {nowX !== null ? <line x1={nowX} x2={nowX} y1={0} y2={SH} className="kg-now" /> : null}
        <path d={line(speeds, YS)} className="kg-curve speed" />
        <line x1={X(a.t)} y1={s1.y} x2={s1.x} y2={s1.y} className="kg-arm" />
        <line x1={X(b.t)} y1={s2.y} x2={s2.x} y2={s2.y} className="kg-arm" />
        <circle cx={s1.x} cy={s1.y} r={5.5} className="kg-handle" onPointerDown={start("speed", "out")} />
        <circle cx={s2.x} cy={s2.y} r={5.5} className="kg-handle" onPointerDown={start("speed", "in")} />
        <text x={PAD} y={10} className="kg-axis">
          скорость, {unit}/с: средняя {r2(avg * k)}
        </text>
      </svg>
      {sideRow("out", sOut, "Выход из первого ключа отрезка: скорость в долях средней (0 — с места, 1 — как по прямой) и как долго длится разгон")}
      {sideRow("in", sIn, "Вход во второй ключ отрезка: скорость прихода в долях средней (0 — мягкая посадка) и как долго длится торможение")}
      <div className="kg-actions">
        <button type="button" className="btn ghost sm" title="Easy Ease: с места и в покой, треть отрезка на разгон и торможение" onClick={() => writeSides({ speed: 0, influence: 1 / 3 }, { speed: 0, influence: 1 / 3 })}>
          Плавно
        </button>
        <button
          type="button"
          className="btn ghost sm"
          title="Скорость и влияние этого отрезка — всем отрезкам свойства"
          onClick={() => {
            const next = pts.map((p, i) => {
              const { easeIn: _i, easeOut: _o, ...rest } = p;
              return { ...rest, ...(i < pts.length - 1 ? { easeOut: { ...sOut } } : {}), ...(i > 0 ? { easeIn: { ...sIn } } : {}) };
            });
            onChange({ ...layer, keys: { ...(layer.keys ?? {}), [prop]: next } });
          }}
        >
          Ко всем отрезкам
        </button>
        {temporal ? (
          <button type="button" className="btn ghost sm" title="Убрать скорость и влияние: отрезок снова идёт по своей кривой" onClick={() => writeSides(null, null)}>
            Сбросить
          </button>
        ) : null}
        <select
          className="input kg-ease"
          value={temporal ? "" : a.ease ?? "inOutCubic"}
          title="Готовая кривая этого отрезка (снимает скорость и влияние)"
          onChange={(e) => {
            if (!e.target.value) return;
            const next = pts.map((p, i) => {
              if (i === seg) {
                const { easeOut: _o, ...rest } = p;
                return { ...rest, ease: e.target.value as Easing };
              }
              if (i === seg + 1) {
                const { easeIn: _i, ...rest } = p;
                return rest;
              }
              return p;
            });
            onChange({ ...layer, keys: { ...(layer.keys ?? {}), [prop]: next } });
          }}
        >
          <option value="">{temporal ? "Скорость и влияние" : "Кривая…"}</option>
          {EASING_NAMES.map((n) => (
            <option key={n} value={n}>
              {EASING_LABELS[n] ?? n}
            </option>
          ))}
        </select>
      </div>
    </div>
  );
}
