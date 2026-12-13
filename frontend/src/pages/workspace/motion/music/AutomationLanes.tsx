// Автоматизация ручек дорожки: под роллом — дорожки «ручка во времени». Цель — инструмент или шаг эффектов
// дорожки (fx:N), ручка — числовая из описания плагина. Клик по пустому — точка (доля по привязке), тянуть — сдвиг,
// правая кнопка — удалить. Между точками сервер ведёт значение линейно.
import { useRef, useState } from "react";
import {
  stepLabel,
  type AutomationLane,
  type AutomationPoint,
  type InstrumentPreset,
  type PluginCatalog,
  type PluginParam,
  type SongTrack,
} from "@/api/audioPlugins";
import { usePluginDescription } from "./pluginControls";
import { clamp, round3 } from "./songModel";

const LANE_H = 64;

type Target = { id: string; label: string; plugin: string };

export function laneTargets(track: SongTrack, instrument: string | null, catalog?: PluginCatalog): Target[] {
  const out: Target[] = [];
  if (instrument && instrument !== "builtin:Drums") out.push({ id: "instrument", label: "Инструмент", plugin: instrument });
  (track.chain ?? []).forEach((step, i) => {
    if (step.plugin) out.push({ id: `fx:${i}`, label: `Эффект ${i + 1}: ${stepLabel(step, catalog)}`, plugin: step.plugin });
  });
  return out;
}

/** Ручки, которые можно вести во времени: числа с пределами; сперва рекомендованные пресетом и главные. */
function numericParams(params: PluginParam[], first: string[]): PluginParam[] {
  const ok = params.filter((p) => p.kind === "number" && p.min != null && p.max != null && (p.max as number) > (p.min as number));
  const rank = (p: PluginParam) => {
    const i = first.indexOf(p.name);
    return i < 0 ? first.length : i;
  };
  return ok.slice().sort((a, b) => rank(a) - rank(b));
}

export function AutomationLanes({
  track,
  instrument,
  preset,
  catalog,
  onChange,
  ppb,
  bars,
  snap,
  scrollX,
  labelWidth,
  playhead,
}: {
  track: SongTrack;
  instrument: string | null;
  preset?: InstrumentPreset;
  catalog?: PluginCatalog;
  onChange: (lanes: AutomationLane[]) => void;
  ppb: number;
  bars: number;
  snap: number;
  scrollX: number;
  labelWidth: number;
  playhead: number | null;
}) {
  const lanes = track.automation ?? [];
  const targets = laneTargets(track, instrument, catalog);
  const setLane = (i: number, lane: AutomationLane) => onChange(lanes.map((l, k) => (k === i ? lane : l)));
  const add = () => {
    const t = targets[0];
    if (!t) return;
    onChange([...lanes, { target: t.id, param: t.id === "instrument" ? preset?.automatable?.[0] ?? "" : "", points: [] }]);
  };
  return (
    <div className="auto-lanes">
      {lanes.map((lane, i) => (
        <Lane
          key={i}
          lane={lane}
          targets={targets}
          first={lane.target === "instrument" ? preset?.automatable ?? [] : []}
          onChange={(l) => setLane(i, l)}
          onRemove={() => onChange(lanes.filter((_, k) => k !== i))}
          ppb={ppb}
          bars={bars}
          snap={snap}
          scrollX={scrollX}
          labelWidth={labelWidth}
          playhead={playhead}
        />
      ))}
      <div className="li-row">
        <button type="button" className="btn ghost sm" disabled={!targets.length || lanes.length >= 16} onClick={add} title="Ручка инструмента или эффекта меняется во времени">
          ＋ Автоматизация ручки
        </button>
        {!targets.length ? <span className="muted li-note">Нечего вести: у барабанов ручек нет — добавьте эффект дорожке.</span> : null}
      </div>
    </div>
  );
}

function Lane({
  lane,
  targets,
  first,
  onChange,
  onRemove,
  ppb,
  bars,
  snap,
  scrollX,
  labelWidth,
  playhead,
}: {
  lane: AutomationLane;
  targets: Target[];
  first: string[];
  onChange: (l: AutomationLane) => void;
  onRemove: () => void;
  ppb: number;
  bars: number;
  snap: number;
  scrollX: number;
  labelWidth: number;
  playhead: number | null;
}) {
  const target = targets.find((t) => t.id === lane.target);
  const desc = usePluginDescription(target?.plugin);
  const params = numericParams(desc.data?.params ?? [], [...first, ...(desc.data?.key ?? [])]);
  const param = params.find((p) => p.name === lane.param);
  const box = useRef<HTMLDivElement | null>(null);
  const dragging = useRef<number | null>(null);
  const [hover, setHover] = useState<number | null>(null);

  const lo = Number(param?.min ?? 0);
  const hi = Number(param?.max ?? 1);
  // Частоты и другие широкие положительные диапазоны — по логарифму, иначе низ дорожки неразличим.
  const log = lo > 0 && hi / lo >= 100;
  const toY = (v: number) => {
    const t = log ? Math.log(clamp(v, lo, hi) / lo) / Math.log(hi / lo) : (clamp(v, lo, hi) - lo) / (hi - lo || 1);
    return LANE_H - t * LANE_H;
  };
  const fromY = (y: number) => {
    const t = clamp((LANE_H - y) / LANE_H, 0, 1);
    const v = log ? lo * Math.pow(hi / lo, t) : lo + t * (hi - lo);
    const step = param?.step ?? 0;
    return round3(step > 0 ? Math.round(v / step) * step : v);
  };
  const totalBeats = Math.max(bars * 4, ...lane.points.map((p) => p.beat)) + 8;
  const width = totalBeats * ppb;
  const pts = lane.points.slice().sort((a, b) => a.beat - b.beat);

  const local = (e: React.PointerEvent) => {
    const rect = box.current!.getBoundingClientRect();
    return { x: e.clientX - rect.left, y: e.clientY - rect.top };
  };
  const setPoints = (points: AutomationPoint[]) => onChange({ ...lane, points: points.slice().sort((a, b) => a.beat - b.beat) });
  const near = (x: number, y: number) => pts.findIndex((p) => Math.abs(p.beat * ppb - x) <= 6 && Math.abs(toY(p.value) - y) <= 8);

  const onDown = (e: React.PointerEvent) => {
    if (!param) return;
    const { x, y } = local(e);
    const i = near(x, y);
    if (e.button === 2) {
      e.preventDefault();
      if (i >= 0) setPoints(pts.filter((_, k) => k !== i));
      return;
    }
    if (e.button !== 0) return;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    if (i >= 0) {
      dragging.current = i;
      return;
    }
    const beat = round3(Math.max(0, Math.round(x / ppb / snap) * snap));
    const next = [...pts.filter((p) => p.beat !== beat), { beat, value: fromY(y) }].sort((a, b) => a.beat - b.beat);
    dragging.current = next.findIndex((p) => p.beat === beat);
    setPoints(next);
  };
  const onMove = (e: React.PointerEvent) => {
    const { x, y } = local(e);
    if (dragging.current === null) {
      setHover(near(x, y));
      return;
    }
    const i = dragging.current;
    const beat = round3(Math.max(0, Math.round(x / ppb / snap) * snap));
    const next = pts.map((p, k) => (k === i ? { beat, value: fromY(y) } : p));
    // Порядок мог смениться — следим за той же точкой.
    const moved = next[i];
    const sorted = next.slice().sort((a, b) => a.beat - b.beat);
    dragging.current = sorted.indexOf(moved);
    onChange({ ...lane, points: sorted });
  };

  const path = pts.length
    ? [`M0 ${toY(pts[0].value)}`, ...pts.map((p) => `L${p.beat * ppb} ${toY(p.value)}`), `L${width} ${toY(pts[pts.length - 1].value)}`].join(" ")
    : "";

  return (
    <div className="auto-lane">
      <div className="li-row auto-lane-head">
        <select className="input" value={lane.target} onChange={(e) => onChange({ target: e.target.value, param: "", points: [] })}>
          {targets.map((t) => (
            <option key={t.id} value={t.id}>
              {t.label}
            </option>
          ))}
          {!target ? <option value={lane.target}>{lane.target} (нет)</option> : null}
        </select>
        <select className="input li-grow" value={lane.param} onChange={(e) => onChange({ ...lane, param: e.target.value })} disabled={desc.isLoading}>
          <option value="">{desc.isLoading ? "загружаю ручки…" : "ручка…"}</option>
          {params.map((p) => (
            <option key={p.name} value={p.name}>
              {p.name.replace(/_/g, " ")}
              {p.unit ? `, ${p.unit}` : ""}
            </option>
          ))}
          {lane.param && !param && !desc.isLoading ? <option value={lane.param}>{lane.param}</option> : null}
        </select>
        <span className="muted mono auto-lane-range">{param ? `${fmt(lo)}…${fmt(hi)}${param.unit ? ` ${param.unit}` : ""}` : ""}</span>
        {lane.points.length ? (
          <button type="button" className="btn ghost sm" onClick={() => setPoints([])} title="Убрать все точки">
            Очистить
          </button>
        ) : null}
        <button type="button" className="btn ghost sm" onClick={onRemove} title="Убрать дорожку автоматизации">
          ✕
        </button>
      </div>
      <div className="auto-lane-body" style={{ paddingLeft: labelWidth }}>
        <div className="pr-vel-clip">
          <div
            ref={box}
            className={`auto-lane-area${param ? "" : " off"}`}
            style={{ width, height: LANE_H, transform: `translateX(${-scrollX}px)` }}
            onPointerDown={onDown}
            onPointerMove={onMove}
            onPointerUp={() => (dragging.current = null)}
            onPointerCancel={() => (dragging.current = null)}
            onPointerLeave={() => setHover(null)}
            onContextMenu={(e) => e.preventDefault()}
            title={param ? "Клик — точка, тянуть — сдвиг, правая кнопка — удалить" : "Выберите ручку"}
          >
            <svg width={width} height={LANE_H} className="auto-lane-svg">
              <rect x={bars * 4 * ppb} y={0} width={Math.max(0, width - bars * 4 * ppb)} height={LANE_H} className="auto-lane-off" />
              {path ? <path d={path} className="auto-lane-line" /> : null}
              {pts.map((p, i) => (
                <circle key={i} cx={p.beat * ppb} cy={toY(p.value)} r={hover === i ? 5 : 4} className="auto-lane-pt">
                  <title>{`доля ${p.beat + 1}: ${fmt(p.value)}`}</title>
                </circle>
              ))}
              {playhead !== null ? <line x1={playhead * ppb} x2={playhead * ppb} y1={0} y2={LANE_H} className="auto-lane-head-line" /> : null}
            </svg>
          </div>
        </div>
      </div>
    </div>
  );
}

function fmt(v: number): string {
  const a = Math.abs(v);
  return a >= 1000 ? `${Math.round(v)}` : a >= 10 ? v.toFixed(1) : v.toFixed(2);
}
