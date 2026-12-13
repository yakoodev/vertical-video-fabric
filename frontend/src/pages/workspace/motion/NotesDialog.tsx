// «Ноты»: сетка 16 шагов × октава (или строки барабанов), темп и такты → сервер играет их на инструменте
// (app/audio_plugins_api.py: Surge XT, Dexed, барабаны) и отдаёт новый файл библиотеки. Рисунок повторяется
// по тактам; соседние включённые шаги одной строки — одна длинная нота. Полный пиано-ролл — следующий этап.
import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import {
  audioPluginsApi,
  noteName,
  type GridRow,
  type NotesPattern,
  type PluginRenderResult,
} from "@/api/audioPlugins";
import { useToast } from "@/components/Toast";

const STEPS = 16;

type Props = {
  initial?: NotesPattern | null;
  clipId?: number | null;
  /** Готовый файл и рисунок (его кладут в props.vst.pattern слоя). */
  onDone: (result: PluginRenderResult, pattern: NotesPattern, label: string) => void;
  onClose: () => void;
  doneLabel?: string;
};

export function NotesDialog({ initial, clipId, onDone, onClose, doneLabel = "Вставить в клип" }: Props) {
  const toast = useToast();
  const catalog = useQuery({ queryKey: ["audio-plugins"], queryFn: () => audioPluginsApi.list(), staleTime: 300_000 });
  const presets = catalog.data?.presets.instrument ?? [];
  const [presetId, setPresetId] = useState(initial?.preset ?? "surge-pluck");
  const preset = presets.find((p) => p.id === presetId) ?? presets[0];
  const [tempo, setTempo] = useState(initial?.tempo ?? 120);
  const [bars, setBars] = useState(initial?.bars ?? 4);
  const [root, setRoot] = useState<number | null>(initial?.root ?? null);
  const [cells, setCells] = useState<Map<number, Set<number>>>(
    () => new Map((initial?.grid ?? []).map((r) => [r.pitch, new Set(r.steps)])),
  );
  const [busy, setBusy] = useState(false);
  const [last, setLast] = useState<PluginRenderResult | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);
  useEffect(() => () => audio.current?.pause(), []);

  const base = root ?? preset?.default_root ?? 60;
  // Строки сверху вниз: высокие ноты выше; у барабанов — бочка внизу.
  const rows = useMemo(() => {
    if (preset?.drums) return [...(catalog.data?.presets.drum_rows ?? [])].reverse();
    return Array.from({ length: 13 }, (_, i) => ({ pitch: base + 12 - i, label: noteName(base + 12 - i) }));
  }, [preset?.drums, base, catalog.data]);

  const grid = (): GridRow[] =>
    rows
      .map((r) => ({ pitch: r.pitch, steps: [...(cells.get(r.pitch) ?? [])].sort((a, b) => a - b) }))
      .filter((r) => r.steps.length);

  const toggle = (pitch: number, step: number) =>
    setCells((prev) => {
      const next = new Map(prev);
      const set = new Set(next.get(pitch) ?? []);
      if (set.has(step)) set.delete(step);
      else set.add(step);
      next.set(pitch, set);
      return next;
    });

  const render = async (insert: boolean) => {
    const g = grid();
    if (!preset || !g.length) {
      toast.error("Включите хотя бы одну клетку");
      return;
    }
    setBusy(true);
    try {
      const res = await audioPluginsApi.notes({ preset: preset.id, grid: g, tempo, bars, clip_id: clipId ?? null });
      setLast(res);
      const warn = res.report?.warnings?.length ? ` · ${res.report.warnings[0]}` : "";
      if (insert) {
        onDone(res, { preset: preset.id, tempo, bars, root: base, grid: g }, `Ноты: ${preset.label.replace(/^\S+\s/, "")}`);
        toast.success(`Готово: ${res.duration.toFixed(1)} с${warn}`);
      } else if (res.url) {
        audio.current?.pause();
        audio.current = new Audio(res.url);
        void audio.current.play().catch(() => toast.error("Браузер не дал включить звук"));
        if (warn) toast.push(warn.slice(3));
      }
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Не удалось сыграть ноты");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal notes-modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-label="Ноты">
        <div className="notes-head">
          <h3>Ноты</h3>
          <button type="button" className="btn ghost sm" onClick={onClose} aria-label="Закрыть">
            ✕
          </button>
        </div>
        {catalog.data && !catalog.data.available ? (
          <div className="lay-note warn">На этом сервере нет VST-хоста (pedalboard) — ноты собираются в Docker-образе сервиса.</div>
        ) : null}
        <div className="li-row">
          <label className="li-num li-grow">
            <span>Инструмент</span>
            <select className="input" value={preset?.id ?? ""} disabled={busy} onChange={(e) => setPresetId(e.target.value)}>
              {presets.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}
                </option>
              ))}
            </select>
          </label>
          <label className="li-num">
            <span>Темп, BPM</span>
            <input className="input" type="number" min={30} max={300} value={tempo} disabled={busy} onChange={(e) => setTempo(Math.min(300, Math.max(30, Number(e.target.value) || 120)))} />
          </label>
          <label className="li-num" title="Рисунок 16 шагов повторяется столько тактов">
            <span>Тактов</span>
            <input className="input" type="number" min={1} max={64} value={bars} disabled={busy} onChange={(e) => setBars(Math.min(64, Math.max(1, Number(e.target.value) || 1)))} />
          </label>
          {!preset?.drums ? (
            <label className="li-num">
              <span>Октава</span>
              <select className="input" value={base} disabled={busy} onChange={(e) => setRoot(Number(e.target.value))}>
                {[24, 36, 48, 60, 72].map((p) => (
                  <option key={p} value={p}>
                    {noteName(p)}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
        </div>
        <div className="notes-grid" role="grid" aria-label="Сетка нот: строки — высота, столбцы — шестнадцатые">
          {rows.map((r) => (
            <div key={r.pitch} className={`notes-row${!preset?.drums && [1, 3, 6, 8, 10].includes(r.pitch % 12) ? " sharp" : ""}`} role="row">
              <span className="notes-label mono">{r.label}</span>
              {Array.from({ length: STEPS }, (_, s) => {
                const on = cells.get(r.pitch)?.has(s) ?? false;
                return (
                  <button
                    key={s}
                    type="button"
                    role="gridcell"
                    aria-pressed={on}
                    aria-label={`${r.label}, шаг ${s + 1}`}
                    className={`notes-cell${on ? " on" : ""}${s % 4 === 0 ? " beat" : ""}`}
                    onClick={() => toggle(r.pitch, s)}
                  />
                );
              })}
            </div>
          ))}
        </div>
        <div className="muted li-note">
          Клетка — шестнадцатая; соседние клетки в строке звучат одной длинной нотой. Рисунок повторяется: тактов — {bars}, это{" "}
          {((bars * 4 * 60) / tempo).toFixed(1)} с.
        </div>
        <div className="li-row notes-actions">
          <button type="button" className="btn ghost sm" disabled={busy} onClick={() => setCells(new Map())}>
            Очистить
          </button>
          <span className="li-grow" />
          {last?.url ? (
            <a className="btn ghost sm" href={last.url} target="_blank" rel="noreferrer">
              Файл {last.asset_id}
            </a>
          ) : null}
          <button type="button" className="btn sm" disabled={busy || !preset} onClick={() => void render(false)}>
            {busy ? "Играю…" : "▶ Послушать"}
          </button>
          <button type="button" className="btn primary sm" disabled={busy || !preset} onClick={() => void render(true)}>
            {doneLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
