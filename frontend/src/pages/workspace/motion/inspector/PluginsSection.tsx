// «Эффекты VST» у слоя-звука: цепочка пресетов голоса и плагинов (Surge XT Effects, LSP, Dragonfly, встроенные)
// с главными ручками. «Применить» — сервер считает НОВЫЙ файл с исходника (app/audio_plugins_api.py), слой играет его,
// исходник и цепочка остаются в props.vst; «Обход» — слой снова играет исходник. Правка идёт автосохранением, Ctrl+Z.
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import {
  audioPluginsApi,
  stepLabel,
  type ChainStep,
  type PluginCatalog,
  type PluginParam,
} from "@/api/audioPlugins";
import { useToast } from "@/components/Toast";
import { NotesDialog } from "@/pages/workspace/motion/NotesDialog";
import { Section, type LayerOf } from "./fields";

type AudioLayer = LayerOf<"audio">;
const MAX_KNOBS = 6;

export function PluginsSection({
  layer,
  onChange,
  planId,
  clipDuration,
}: {
  layer: AudioLayer;
  onChange: (next: AudioLayer) => void;
  planId?: number | null;
  clipDuration: number;
}) {
  const toast = useToast();
  const vst = layer.props.vst ?? {};
  const catalog = useQuery({ queryKey: ["audio-plugins"], queryFn: () => audioPluginsApi.list(), staleTime: 300_000 });
  const [chain, setChain] = useState<ChainStep[]>(() => (vst.chain ?? []) as ChainStep[]);
  const [open, setOpen] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [notes, setNotes] = useState(false);
  const source = vst.source ?? layer.props.asset_id;
  const dirty = JSON.stringify(chain) !== JSON.stringify(vst.chain ?? []);
  const effects = (catalog.data?.plugins ?? []).filter((p) => p.kind === "effect");
  // Эффекты уже посчитаны: готовый файл не совпадает с исходником (у «Нот» без эффектов они равны).
  const applied = Boolean(vst.rendered && vst.source && vst.rendered !== vst.source && vst.chain?.length);

  const apply = async () => {
    if (!chain.length) {
      toast.error("Добавьте пресет или плагин");
      return;
    }
    setBusy(true);
    try {
      const res = await audioPluginsApi.apply({ asset_id: source, chain, clip_id: planId ?? null });
      const offset = layer.props.offset ?? 0;
      // Хвост ревербы длиннее исходника — слой тянется, но не дальше клипа.
      const end = Math.max(layer.end, Math.min(clipDuration || Infinity, layer.start + res.duration - offset));
      onChange({
        ...layer,
        end: Math.round(end * 1000) / 1000,
        props: { ...layer.props, asset_id: String(res.asset_id), vst: { ...vst, source: String(source), rendered: String(res.asset_id), chain, bypass: false } },
      });
      const warn = res.report?.warnings ?? [];
      toast.success(`Эффекты применены${res.cached ? " (уже было посчитано)" : ""}${warn.length ? ` · ${warn[0]}` : ""}`);
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Обработка не удалась");
    } finally {
      setBusy(false);
    }
  };

  const bypass = (on: boolean) => {
    if (!applied || !vst.rendered || !vst.source) return;
    onChange({ ...layer, props: { ...layer.props, asset_id: on ? vst.source : vst.rendered, vst: { ...vst, bypass: on } } });
  };

  const setStep = (i: number, patch: Partial<ChainStep>) => setChain(chain.map((s, k) => (k === i ? { ...s, ...patch } : s)));

  return (
    <Section title="Эффекты VST" open={Boolean(vst.chain?.length || vst.pattern)}>
      <div className="li-note muted">
        Голос и звук через плагины: пресет или свой набор. Считается новый файл, исходник не меняется — «Обход» вернёт его.
      </div>
      {catalog.data && !catalog.data.available ? (
        <div className="lay-note warn">Модуль VST недоступен (контейнер vst не отвечает) — эффекты VST сейчас не считаются.</div>
      ) : null}
      {chain.map((step, i) => (
        <div key={i} className="vst-step">
          <div className="li-row">
            <span className="li-grow vst-step-name" title={step.plugin ?? step.preset}>
              {i + 1}. {stepLabel(step, catalog.data)}
            </span>
            {step.plugin ? (
              <button type="button" className="btn ghost sm" onClick={() => setOpen(open === i ? null : i)} aria-expanded={open === i}>
                Ручки
              </button>
            ) : null}
            <label className="li-switch" title="Пропустить этот шаг">
              <input type="checkbox" checked={!step.bypass} onChange={(e) => setStep(i, { bypass: e.target.checked ? undefined : true })} /> вкл
            </label>
            <button type="button" className="btn ghost sm" title="Убрать шаг" onClick={() => setChain(chain.filter((_, k) => k !== i))}>
              ✕
            </button>
          </div>
          {open === i && step.plugin ? <Knobs plugin={step.plugin} values={step.params ?? {}} onChange={(params) => setStep(i, { params })} /> : null}
        </div>
      ))}
      <div className="li-row">
        <label className="li-num li-wide">
          <span>Добавить</span>
          <select
            className="input"
            value=""
            disabled={busy || chain.length >= 12}
            onChange={(e) => {
              const v = e.target.value;
              if (!v) return;
              setChain([...chain, v.startsWith("preset:") ? { preset: v.slice(7) } : { plugin: v }]);
            }}
          >
            <option value="">пресет или плагин…</option>
            <optgroup label="Пресеты голоса">
              {(catalog.data?.presets.voice ?? []).map((p) => (
                <option key={p.id} value={`preset:${p.id}`} title={p.description}>
                  {p.label}
                </option>
              ))}
            </optgroup>
            <PluginOptions label="VST3" catalog={catalog.data} items={effects.filter((p) => p.source !== "builtin")} />
            <PluginOptions label="Встроенные" catalog={catalog.data} items={effects.filter((p) => p.source === "builtin")} />
          </select>
        </label>
      </div>
      <div className="li-row">
        <button type="button" className="btn sm" disabled={busy || !chain.length} onClick={() => void apply()}>
          {busy ? "Считаю…" : applied && !dirty ? "Пересчитать" : "Применить"}
        </button>
        {applied ? (
          <label className="li-switch" title="Слой играет исходный файл без эффектов">
            <input type="checkbox" checked={Boolean(vst.bypass)} onChange={(e) => bypass(e.target.checked)} /> Обход
          </label>
        ) : null}
        {vst.pattern ? (
          <button type="button" className="btn ghost sm" onClick={() => setNotes(true)}>
            🎹 Изменить ноты
          </button>
        ) : null}
      </div>
      {notes ? (
        <NotesDialog
          initial={vst.pattern}
          clipId={planId}
          doneLabel="Заменить в слое"
          onClose={() => setNotes(false)}
          onDone={(res, pattern) => {
            setNotes(false);
            // Новые ноты — новый исходник слоя; цепочка эффектов сбрасывается (её можно применить заново).
            onChange({
              ...layer,
              end: Math.round((layer.start + res.duration) * 1000) / 1000,
              props: { ...layer.props, asset_id: String(res.asset_id), offset: 0, vst: { rendered: String(res.asset_id), source: String(res.asset_id), pattern } },
            });
            setChain([]);
          }}
        />
      ) : null}
    </Section>
  );
}

function PluginOptions({ label, items, catalog }: { label: string; items: PluginCatalog["plugins"]; catalog?: PluginCatalog }) {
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
function Knobs({ plugin, values, onChange }: { plugin: string; values: Record<string, number | string | boolean>; onChange: (v: Record<string, number | string | boolean>) => void }) {
  const desc = useQuery({ queryKey: ["audio-plugin", plugin], queryFn: () => audioPluginsApi.describe(plugin), staleTime: Infinity });
  if (desc.isLoading) return <div className="muted li-note">Загружаю ручки…</div>;
  if (desc.isError || !desc.data) return <div className="lay-note warn">Ручки не прочитались</div>;
  const byName = new Map(desc.data.params.map((p) => [p.name, p]));
  const keys = desc.data.key.filter((k) => byName.has(k));
  const shown = (keys.length ? keys : desc.data.params.slice(0, MAX_KNOBS).map((p) => p.name)).map((k) => byName.get(k)!);
  const set = (name: string, v: number | string | boolean | undefined) => {
    const next = { ...values };
    if (v === undefined) delete next[name];
    else next[name] = v;
    onChange(next);
  };
  return (
    <div className="li-row vst-knobs">
      {shown.map((p) => (
        <Knob key={p.name} param={p} value={values[p.name]} onChange={(v) => set(p.name, v)} />
      ))}
    </div>
  );
}

function Knob({ param, value, onChange }: { param: PluginParam; value: number | string | boolean | undefined; onChange: (v: number | string | boolean | undefined) => void }) {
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
