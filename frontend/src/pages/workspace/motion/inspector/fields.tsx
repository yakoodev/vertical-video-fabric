// Поля инспектора слоя: число с черновиком, цвет (с пипеткой и недавними), переключатель, раздел, образцы цветов.
import { useState } from "react";
import type { Layer } from "@/motion";
import { eyeDropper, pickScreenColor, rememberColor, useRecentColors } from "@/lib/recentColors";

/** Слой нужного вида: раздел инспектора показывается только для него. */
export type LayerOf<T extends Layer["type"]> = Extract<Layer, { type: T }>;
export type PatchProps = (patch: Record<string, unknown>) => void;

export const r2 = (v: number) => Math.round(v * 100) / 100;

/**
 * Поле числа с черновиком: пока печатаешь, значение не зажимается и не
 * сохраняется (иначе «12» при минимуме 5 превращалось в 5.12, а «−» не набирался);
 * применяется на Enter или при уходе из поля.
 */
export function NumInput({
  value,
  onCommit,
  step = 1,
  min,
  max,
  className = "input",
}: {
  value: number;
  onCommit: (v: number) => void;
  step?: number;
  min?: number;
  max?: number;
  className?: string;
}) {
  const shown = Number.isFinite(value) ? String(r2(value)) : "0";
  const [draft, setDraft] = useState<string | null>(null);
  const commit = () => {
    if (draft == null) return;
    const v = Number(draft.replace(",", "."));
    setDraft(null);
    if (draft.trim() === "" || !Number.isFinite(v)) return;
    const clamped = Math.min(max ?? v, Math.max(min ?? v, v));
    if (clamped !== value) onCommit(clamped);
  };
  return (
    <input
      className={className}
      type="text"
      inputMode="decimal"
      value={draft ?? shown}
      onFocus={(e) => e.currentTarget.select()}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          commit();
          (e.currentTarget as HTMLInputElement).blur();
        } else if (e.key === "Escape") {
          setDraft(null);
          (e.currentTarget as HTMLInputElement).blur();
        } else if (e.key === "ArrowUp" || e.key === "ArrowDown") {
          e.preventDefault();
          const base = Number((draft ?? shown).replace(",", "."));
          const next = (Number.isFinite(base) ? base : 0) + (e.key === "ArrowUp" ? step : -step) * (e.shiftKey ? 10 : 1);
          setDraft(null);
          onCommit(Math.min(max ?? next, Math.max(min ?? next, r2(next))));
        }
      }}
    />
  );
}

export function Num({
  label,
  value,
  onChange,
  step = 1,
  min,
  max,
  suffix,
}: {
  label: string;
  value: number;
  onChange: (v: number) => void;
  step?: number;
  min?: number;
  max?: number;
  suffix?: string;
}) {
  return (
    <label className="li-num">
      <span>{label}</span>
      <NumInput value={value} onCommit={onChange} step={step} min={min} max={max} />
      {suffix ? <em>{suffix}</em> : null}
    </label>
  );
}

/** Пипетка: взять цвет с любого места экрана (кадр превью, референс в соседней вкладке). Нет в браузере — нет кнопки. */
export function EyeDropperButton({ onPick }: { onPick: (c: string) => void }) {
  if (!eyeDropper()) return null;
  return (
    <button
      type="button"
      className="li-dropper"
      title="Пипетка: взять цвет с экрана (Esc — отмена)"
      aria-label="Пипетка"
      onClick={async () => {
        const c = await pickScreenColor();
        if (c) onPick(c);
      }}
    >
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
        <path d="m2 22 1-1h3l9-9" />
        <path d="M3 21v-3l9-9" />
        <path d="m15 6 3.4-3.4a2.1 2.1 0 1 1 3 3L18 9l.4.4a2.1 2.1 0 1 1-3 3l-3.8-3.8a2.1 2.1 0 1 1 3-3l.4.4Z" />
      </svg>
    </button>
  );
}

/** Недавние цвета — кружками; клик ставит цвет. */
export function RecentColors({ value, onPick, max = 5 }: { value?: string; onPick: (c: string) => void; max?: number }) {
  const recent = useRecentColors().filter((c) => c !== value?.toLowerCase()).slice(0, max);
  if (!recent.length) return null;
  return (
    <div className="li-recent" aria-label="Недавние цвета">
      {recent.map((c) => (
        <button key={c} type="button" className="li-recent-dot" style={{ background: c }} onClick={() => onPick(c)} title={`Недавний: ${c}`} aria-label={c} />
      ))}
    </div>
  );
}

export function Color({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  const cur = (value || "#ffffff").slice(0, 7);
  const set = (c: string) => {
    onChange(c);
    rememberColor(c);
  };
  return (
    <div className="li-color" title={label}>
      <span>{label}</span>
      <div className="li-color-row">
        <input type="color" aria-label={label} value={cur} onChange={(e) => set(e.target.value)} />
        <EyeDropperButton onPick={set} />
      </div>
      <RecentColors value={cur} onPick={set} max={4} />
    </div>
  );
}

export function Toggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="switch li-switch">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span className="switch-track" />
      <span>{label}</span>
    </label>
  );
}

export function Section({ title, children, open = true }: { title: string; children: React.ReactNode; open?: boolean }) {
  return (
    <details className="li-sec" open={open}>
      <summary>{title}</summary>
      <div className="li-sec-body">{children}</div>
    </details>
  );
}

const SWATCHES = ["#ffffff", "#ffd600", "#ff3b30", "#7c5cff", "#22d3ee", "#22c55e", "#000000"];

export function Swatches({ value, onPick }: { value?: string; onPick: (c: string) => void }) {
  // После готовых образцов — недавние свои цвета (без повторов) и пипетка.
  const recent = useRecentColors().filter((c) => !SWATCHES.includes(c)).slice(0, 5);
  const pick = (c: string) => {
    onPick(c);
    rememberColor(c);
  };
  return (
    <div className="li-swatches">
      {SWATCHES.map((c) => (
        <button
          key={c}
          type="button"
          className={`li-swatch${value?.toLowerCase() === c ? " on" : ""}`}
          style={{ background: c }}
          onClick={() => pick(c)}
          aria-label={c}
        />
      ))}
      {recent.length ? <span className="li-swatch-sep" aria-hidden /> : null}
      {recent.map((c) => (
        <button
          key={c}
          type="button"
          className={`li-swatch${value?.toLowerCase() === c ? " on" : ""}`}
          style={{ background: c }}
          onClick={() => pick(c)}
          title={`Недавний: ${c}`}
          aria-label={c}
        />
      ))}
      <EyeDropperButton onPick={pick} />
    </div>
  );
}
