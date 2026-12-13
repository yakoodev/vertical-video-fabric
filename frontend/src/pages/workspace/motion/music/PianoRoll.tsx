// Пиано-ролл дорожки «Музыки»: строки — высоты (или строки барабанов), по горизонтали — доли (четверть = 1).
// Клик по пустому — нота длиной привязки (или последней длины), тянуть — сразу задать длину; тянуть ноту — сдвиг
// по времени и высоте; правый край — длина; Shift — добавить к выделению; Delete — убрать выделенные; правая
// кнопка или Alt+клик — удалить ноту. Под роллом — громкость нот (velocity). Ctrl+колесо — масштаб.
import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { SongNote } from "@/api/audioPlugins";
import { clamp, round3, type RollRow } from "./songModel";

const EDGE_PX = 6;
const VEL_H = 64;

type Drag =
  | { kind: "move"; id: number; beat0: number; row0: number; orig: Map<number, SongNote>; moved: boolean }
  | { kind: "resize"; ids: number[]; orig: Map<number, SongNote>; beat0: number }
  | { kind: "vel"; ids: number[] };

export type PianoRollProps = {
  notes: SongNote[];
  onChange: (notes: SongNote[]) => void;
  rows: RollRow[];
  drums: boolean;
  bars: number;
  snap: number;
  /** Пикселей на долю. */
  ppb: number;
  onZoom: (ppb: number) => void;
  /** Доля под курсором воспроизведения (null — не играет). */
  playhead: number | null;
  /** Ширина колонки подписей строк, px. */
  labelWidth: number;
  /** Подпись строки (у барабанов — с выбором сэмпла). */
  renderLabel?: (row: RollRow) => React.ReactNode;
  /** Сдвиг по горизонтали (для дорожек автоматизации под роллом). */
  onScrollX?: (x: number) => void;
  /** Начальная высота, к которой прокрутить (середина видимой части). */
  focusPitch?: number;
};

export function PianoRoll({ notes, onChange, rows, drums, bars, snap, ppb, onZoom, playhead, labelWidth, renderLabel, onScrollX, focusPitch }: PianoRollProps) {
  const rowH = drums ? 22 : 14;
  const scroller = useRef<HTMLDivElement | null>(null);
  const grid = useRef<HTMLDivElement | null>(null);
  const velBox = useRef<HTMLDivElement | null>(null);
  const [sel, setSel] = useState<Set<number>>(new Set());
  const [lastLen, setLastLen] = useState<number | null>(null);
  const drag = useRef<Drag | null>(null);
  const [scrollX, setScrollX] = useState(0);

  const rowOf = useMemo(() => new Map(rows.map((r, i) => [r.pitch, i])), [rows]);
  const endBeat = notes.reduce((m, n) => Math.max(m, n.start + n.dur), 0);
  const totalBeats = Math.max(bars * 4, Math.ceil(endBeat / 4) * 4) + 8;
  const width = totalBeats * ppb;
  const height = rows.length * rowH;

  // Выделение не переживает смену набора нот снаружи (другая дорожка, импорт).
  const notesRef = useRef(notes);
  useEffect(() => {
    if (notesRef.current !== notes && !drag.current) {
      setSel((prev) => new Set([...prev].filter((i) => i < notes.length)));
    }
    notesRef.current = notes;
  }, [notes]);

  // Первый показ: прокрутить к нотам (или к focusPitch).
  const scrolledFor = useRef<string>("");
  useLayoutEffect(() => {
    const el = scroller.current;
    const key = `${rows.length}:${drums}`;
    if (!el || scrolledFor.current === key) return;
    scrolledFor.current = key;
    const pitches = notes.map((n) => n.pitch);
    const target = pitches.length ? Math.round(pitches.reduce((a, b) => a + b, 0) / pitches.length) : focusPitch ?? 60;
    const idx = rowOf.get(target) ?? Math.floor(rows.length / 2);
    el.scrollTop = Math.max(0, idx * rowH - el.clientHeight / 2);
  }, [rows, drums, notes, rowOf, rowH, focusPitch]);

  // Ctrl+колесо — масштаб (слушатель не пассивный, чтобы погасить зум страницы).
  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey) return;
      e.preventDefault();
      onZoom(clamp(Math.round(ppb * (e.deltaY < 0 ? 1.2 : 1 / 1.2)), 12, 320));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [ppb, onZoom]);

  const point = (e: React.PointerEvent) => {
    const rect = grid.current!.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    return { beat: Math.max(0, x / ppb), row: clamp(Math.floor(y / rowH), 0, rows.length - 1), x };
  };
  const snapDown = (b: number) => Math.floor(b / snap + 1e-6) * snap;
  const snapNear = (b: number) => Math.round(b / snap) * snap;

  const hit = (beat: number, row: number): number => {
    const pitch = rows[row]?.pitch;
    for (let i = notes.length - 1; i >= 0; i--) {
      const n = notes[i];
      if (n.pitch === pitch && beat >= n.start && beat < n.start + n.dur) return i;
    }
    return -1;
  };

  const removeIdx = (ids: Set<number>) => {
    onChange(notes.filter((_, i) => !ids.has(i)));
    setSel(new Set());
  };

  const onDown = (e: React.PointerEvent) => {
    if (e.button === 1) return;
    const { beat, row } = point(e);
    const i = hit(beat, row);
    scroller.current?.focus({ preventScroll: true });
    if (e.button === 2 || (e.altKey && e.button === 0)) {
      e.preventDefault();
      if (i >= 0) removeIdx(new Set([i]));
      return;
    }
    if (e.button !== 0) return;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    if (i >= 0) {
      const n = notes[i];
      const nextSel = new Set(sel);
      if (e.shiftKey) {
        if (nextSel.has(i)) nextSel.delete(i);
        else nextSel.add(i);
      } else if (!nextSel.has(i)) {
        nextSel.clear();
        nextSel.add(i);
      }
      setSel(nextSel);
      const ids = nextSel.has(i) ? [...nextSel] : [i];
      const orig = new Map(ids.map((k) => [k, notes[k]]));
      const endPx = (n.start + n.dur) * ppb;
      if (endPx - point(e).x <= EDGE_PX && !drums) drag.current = { kind: "resize", ids, orig, beat0: beat };
      else drag.current = { kind: "move", id: i, beat0: beat, row0: row, orig, moved: false };
      return;
    }
    // Новая нота: длина — привязка (у барабанов) или последняя длина; тянуть — задать длину.
    const pitch = rows[row].pitch;
    const start = snapDown(beat);
    const dur = drums ? snap : lastLen ?? snap;
    const vel = notes.length ? notes[notes.length - 1].vel : 100;
    const idx = notes.length;
    const created = { pitch, start: round3(start), dur: round3(dur), vel };
    onChange([...notes, created]);
    setSel(new Set([idx]));
    drag.current = drums ? null : { kind: "resize", ids: [idx], orig: new Map([[idx, created]]), beat0: start + dur };
  };

  const onMove = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d || d.kind === "vel") return;
    const { beat, row } = point(e);
    if (d.kind === "move") {
      const dBeat = snapNear(beat - d.beat0);
      const dRow = row - d.row0;
      if (!d.moved && dBeat === 0 && dRow === 0) return;
      d.moved = true;
      const minStart = Math.min(...[...d.orig.values()].map((n) => n.start));
      const shift = Math.max(dBeat, -minStart);
      const next = notes.slice();
      for (const [k, n] of d.orig) {
        const r = clamp((rowOf.get(n.pitch) ?? 0) + dRow, 0, rows.length - 1);
        next[k] = { ...n, start: round3(n.start + shift), pitch: rows[r].pitch };
      }
      onChange(next);
    } else {
      const delta = snapNear(beat - d.beat0);
      const next = notes.slice();
      let len = snap;
      for (const [k, n] of d.orig) {
        const dur = Math.max(snap, round3(n.dur + delta));
        next[k] = { ...n, dur };
        len = dur;
      }
      setLastLen(len);
      onChange(next);
    }
  };

  const onUp = () => {
    const d = drag.current;
    drag.current = null;
    if (d?.kind === "move" && d.moved && d.orig.size === 1) setLastLen(notes[d.id]?.dur ?? null);
  };

  const onKey = (e: React.KeyboardEvent) => {
    if ((e.key === "Delete" || e.key === "Backspace") && sel.size) {
      e.preventDefault();
      removeIdx(sel);
    } else if (e.key === "a" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      setSel(new Set(notes.map((_, i) => i)));
    } else if (e.key === "Escape" && sel.size) {
      e.stopPropagation();
      setSel(new Set());
    }
  };

  // Громкость: тянуть столбик (клик — ближайшая нота по времени; выделенная — меняются все выделенные).
  const velFromY = (clientY: number) => {
    const rect = velBox.current!.getBoundingClientRect();
    return clamp(Math.round(((rect.bottom - clientY) / VEL_H) * 127), 1, 127);
  };
  const onVelDown = (e: React.PointerEvent) => {
    if (e.button !== 0) return;
    const rect = velBox.current!.getBoundingClientRect();
    const beat = (e.clientX - rect.left) / ppb;
    let best = -1;
    let bestD = Infinity;
    notes.forEach((n, i) => {
      const dx = Math.abs(n.start - beat) * ppb;
      const pref = sel.has(i) ? -0.5 : 0;
      if (dx <= 8 && dx + pref < bestD) {
        bestD = dx + pref;
        best = i;
      }
    });
    if (best < 0) return;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    const ids = sel.has(best) ? [...sel] : [best];
    if (!sel.has(best)) setSel(new Set([best]));
    drag.current = { kind: "vel", ids };
    setVel(ids, velFromY(e.clientY));
  };
  const setVel = (ids: number[], vel: number) => {
    const next = notes.slice();
    for (const k of ids) if (next[k]) next[k] = { ...next[k], vel };
    onChange(next);
  };
  const onVelMove = (e: React.PointerEvent) => {
    const d = drag.current;
    if (d?.kind === "vel") setVel(d.ids, velFromY(e.clientY));
  };

  const gridBg = useMemo(() => {
    const bar = ppb * 4;
    const sub = snap * ppb;
    const layers = [
      `repeating-linear-gradient(90deg, var(--pr-bar) 0 1px, transparent 1px ${bar}px)`,
      `repeating-linear-gradient(90deg, var(--pr-beat) 0 1px, transparent 1px ${ppb}px)`,
    ];
    if (sub >= 6 && snap < 1) layers.push(`repeating-linear-gradient(90deg, var(--pr-sub) 0 1px, transparent 1px ${sub}px)`);
    return layers.join(",");
  }, [ppb, snap]);

  const loopX = bars * 4 * ppb;

  return (
    <div className="pr">
      <div
        className="pr-scroll"
        ref={scroller}
        tabIndex={0}
        onKeyDown={onKey}
        onScroll={(e) => {
          const x = (e.currentTarget as HTMLDivElement).scrollLeft;
          setScrollX(x);
          onScrollX?.(x);
        }}
        aria-label="Пиано-ролл: клик — нота, Delete — удалить выделенные"
      >
        <div className="pr-inner" style={{ width: width + labelWidth, height }}>
          <div className="pr-keys" style={{ width: labelWidth }}>
            {rows.map((r) => (
              <div key={r.pitch} className={`pr-key${!drums && [1, 3, 6, 8, 10].includes(r.pitch % 12) ? " sharp" : ""}${!drums && r.pitch % 12 === 0 ? " c" : ""}`} style={{ height: rowH }}>
                {renderLabel ? renderLabel(r) : !drums && r.pitch % 12 !== 0 ? "" : r.label}
              </div>
            ))}
          </div>
          <div
            className="pr-grid"
            ref={grid}
            style={{ width, height, backgroundImage: gridBg }}
            onPointerDown={onDown}
            onPointerMove={onMove}
            onPointerUp={onUp}
            onPointerCancel={onUp}
            onContextMenu={(e) => e.preventDefault()}
          >
            {!drums
              ? rows.map((r, i) =>
                  [1, 3, 6, 8, 10].includes(r.pitch % 12) ? <div key={r.pitch} className="pr-row-sharp" style={{ top: i * rowH, height: rowH }} /> : null,
                )
              : rows.map((r, i) => (i % 2 ? <div key={r.pitch} className="pr-row-sharp" style={{ top: i * rowH, height: rowH }} /> : null))}
            <div className="pr-loop-off" style={{ left: loopX }} title="За концом песни: эти ноты не звучат" />
            {notes.map((n, i) => {
              const r = rowOf.get(n.pitch);
              if (r === undefined) return null;
              return <NoteBox key={i} n={n} top={r * rowH} h={rowH} ppb={ppb} selected={sel.has(i)} past={n.start >= bars * 4} />;
            })}
            {playhead !== null ? <div className="pr-playhead" style={{ left: playhead * ppb }} /> : null}
          </div>
        </div>
      </div>
      <div className="pr-vel-wrap" style={{ paddingLeft: labelWidth }}>
        <span className="pr-vel-label muted" style={{ width: labelWidth }}>
          Громкость
        </span>
        <div className="pr-vel-clip">
          <div
            className="pr-vel"
            ref={velBox}
            style={{ width, height: VEL_H, transform: `translateX(${-scrollX}px)`, backgroundImage: gridBg }}
            onPointerDown={onVelDown}
            onPointerMove={onVelMove}
            onPointerUp={() => (drag.current = null)}
            onPointerCancel={() => (drag.current = null)}
          >
            {notes.map((n, i) => (
              <div
                key={i}
                className={`pr-vel-bar${sel.has(i) ? " on" : ""}`}
                style={{ left: n.start * ppb, height: (n.vel / 127) * VEL_H }}
                title={`${n.vel}`}
              />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

const NoteBox = memo(function NoteBox({ n, top, h, ppb, selected, past }: { n: SongNote; top: number; h: number; ppb: number; selected: boolean; past: boolean }) {
  return (
    <div
      className={`pr-note${selected ? " on" : ""}${past ? " past" : ""}`}
      style={{ left: n.start * ppb, top: top + 1, width: Math.max(3, n.dur * ppb - 1), height: h - 2, opacity: 0.45 + (n.vel / 127) * 0.55 }}
    />
  );
});
