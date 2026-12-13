// Общие куски редакторов VST: ручки плагина (по описанию сервера), список плагинов для <select> и цепочка
// эффектов (шаги, «Ручки», вкл/выкл, удалить, добавить). Ими пользуются «Эффекты VST» слоя (inspector/PluginsSection)
// и дорожки «Музыки» (MusicDialog).
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { audioPluginsApi, stepLabel, type ChainStep, type PluginCatalog, type PluginParam } from "@/api/audioPlugins";

const MAX_KNOBS = 6;
export const MAX_CHAIN = 12;

type Values = Record<string, number | string | boolean>;

/** Описание ручек плагина (кэш навсегда — плагины образа не меняются между запросами). */
export function usePluginDescription(plugin: string | null | undefined) {
  return useQuery({
    queryKey: ["audio-plugin", plugin],
    queryFn: () => audioPluginsApi.describe(plugin as string),
    enabled: Boolean(plugin),
    staleTime: Infinity,
  });
}

export function PluginOptions({ label, items, catalog }: { label: string; items: PluginCatalog["plugins"]; catalog?: PluginCatalog }) {
  if (!items.length || !catalog) return null;
  return (
    <optgroup label={label}>
      {items.map((p) => (
        <option key={p.id} value={p.id} title={`${p.id}${p.license ? ` · ${p.license}` : ""}`}>
          {p.label}
        </option>
      ))}
    </optgroup>
  );
}

/** Главные ручки плагина (из описания сервера); значения шага поверх значений плагина. */
export function Knobs({ plugin, values, onChange, all = false }: { plugin: string; values: Values; onChange: (v: Values) => void; all?: boolean }) {
  const desc = usePluginDescription(plugin);
  const [more, setMore] = useState(all);
  if (desc.isLoading) return <div className="muted li-note">Загружаю ручки…</div>;
  if (desc.isError || !desc.data) return <div className="lay-note warn">Ручки не прочитались</div>;
  if (!desc.data.params.length) return <div className="muted li-note">У этого инструмента нет ручек.</div>;
  const byName = new Map(desc.data.params.map((p) => [p.name, p]));
  const keys = desc.data.key.filter((k) => byName.has(k));
  const main = (keys.length ? keys : desc.data.params.slice(0, MAX_KNOBS).map((p) => p.name)).map((k) => byName.get(k)!);
  // Уже заданные ручки показываем всегда, даже если они не из главных.
  const set = new Set(main.map((p) => p.name));
  const extra = Object.keys(values).filter((k) => !set.has(k) && byName.has(k)).map((k) => byName.get(k)!);
  const shown = more ? desc.data.params : [...main, ...extra];
  const put = (name: string, v: number | string | boolean | undefined) => {
    const next = { ...values };
    if (v === undefined) delete next[name];
    else next[name] = v;
    onChange(next);
  };
  return (
    <div className="vst-knobs-wrap">
      <div className="li-row vst-knobs">
        {shown.map((p) => (
          <Knob key={p.name} param={p} value={values[p.name]} onChange={(v) => put(p.name, v)} />
        ))}
      </div>
      {desc.data.params.length > shown.length || more ? (
        <button type="button" className="btn ghost sm" onClick={() => setMore(!more)}>
          {more ? "Только главные" : `Все ручки (${desc.data.params.length})`}
        </button>
      ) : null}
    </div>
  );
}

export function Knob({ param, value, onChange }: { param: PluginParam; value: number | string | boolean | undefined; onChange: (v: number | string | boolean | undefined) => void }) {
  const label = `${param.name.replace(/_/g, " ")}${param.unit ? `, ${param.unit}` : ""}`;
  if (param.kind === "bool") {
    return (
      <label className="li-switch" title={param.name}>
        <input type="checkbox" checked={Boolean(value ?? param.value)} onChange={(e) => onChange(e.target.checked)} /> {label}
      </label>
    );
  }
  if (param.kind === "choice") {
    return (
      <label className="li-num li-grow" title={param.name}>
        <span>{label}</span>
        <select className="input" value={String(value ?? param.value ?? "")} onChange={(e) => onChange(e.target.value)}>
          {(param.options ?? []).map((o) => (
            <option key={o} value={o}>
              {o}
            </option>
          ))}
        </select>
      </label>
    );
  }
  const current = typeof value === "number" ? value : typeof param.value === "number" ? param.value : 0;
  return (
    <label className="li-num" title={`${param.name}${param.min != null && param.max != null ? `: ${param.min}…${param.max}` : ""}`}>
      <span>{label}</span>
      <input
        className="input"
        type="number"
        value={Number.isFinite(current) ? current : 0}
        min={param.min ?? undefined}
        max={param.max ?? undefined}
        step={param.step ?? "any"}
        onChange={(e) => {
          const v = Number(e.target.value);
          onChange(e.target.value === "" || !Number.isFinite(v) ? undefined : v);
        }}
      />
    </label>
  );
}

/**
 * Цепочка эффектов: шаги по порядку, у плагина — «Ручки», галка «вкл», удалить; внизу — добавить пресет голоса
 * или плагин. ``onChange(next, removed)`` — removed: номер удалённого шага (чтобы сдвинуть ссылки на шаги).
 */
export function ChainEditor({
  chain,
  onChange,
  catalog,
  disabled = false,
  voicePresets = true,
}: {
  chain: ChainStep[];
  onChange: (next: ChainStep[], removed?: number) => void;
  catalog?: PluginCatalog;
  disabled?: boolean;
  voicePresets?: boolean;
}) {
  const [open, setOpen] = useState<number | null>(null);
  const effects = (catalog?.plugins ?? []).filter((p) => p.kind === "effect");
  const setStep = (i: number, patch: Partial<ChainStep>) => onChange(chain.map((s, k) => (k === i ? { ...s, ...patch } : s)));
  return (
    <>
      {chain.map((step, i) => (
        <div key={i} className="vst-step">
          <div className="li-row">
            <span className="li-grow vst-step-name" title={step.plugin ?? step.preset}>
              {i + 1}. {stepLabel(step, catalog)}
            </span>
            {step.plugin ? (
              <button type="button" className="btn ghost sm" onClick={() => setOpen(open === i ? null : i)} aria-expanded={open === i}>
                Ручки
              </button>
            ) : null}
            <label className="li-switch" title="Пропустить этот шаг">
              <input type="checkbox" checked={!step.bypass} disabled={disabled} onChange={(e) => setStep(i, { bypass: e.target.checked ? undefined : true })} /> вкл
            </label>
            <button
              type="button"
              className="btn ghost sm"
              title="Убрать шаг"
              disabled={disabled}
              onClick={() => {
                setOpen(null);
                onChange(
                  chain.filter((_, k) => k !== i),
                  i,
                );
              }}
            >
              ✕
            </button>
          </div>
          {open === i && step.plugin ? <Knobs plugin={step.plugin} values={step.params ?? {}} onChange={(params) => setStep(i, { params })} /> : null}
        </div>
      ))}
      <div className="li-row">
        <label className="li-num li-wide">
          <span>Добавить эффект</span>
          <select
            className="input"
            value=""
            disabled={disabled || chain.length >= MAX_CHAIN}
            onChange={(e) => {
              const v = e.target.value;
              if (!v) return;
              onChange([...chain, v.startsWith("preset:") ? { preset: v.slice(7) } : { plugin: v }]);
            }}
          >
            <option value="">{voicePresets ? "пресет или плагин…" : "плагин…"}</option>
            {voicePresets ? (
              <optgroup label="Пресеты голоса">
                {(catalog?.presets.voice ?? []).map((p) => (
                  <option key={p.id} value={`preset:${p.id}`} title={p.description}>
                    {p.label}
                  </option>
                ))}
              </optgroup>
            ) : null}
            <PluginOptions label="VST3" catalog={catalog} items={effects.filter((p) => p.source !== "builtin")} />
            <PluginOptions label="Встроенные" catalog={catalog} items={effects.filter((p) => p.source === "builtin")} />
          </select>
        </label>
      </div>
    </>
  );
}
