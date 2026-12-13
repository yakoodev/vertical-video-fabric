// Раздел инспектора: код-слой («мотив», motion/layers/code.ts, docs/motion/code-layer.md) — свойства из манифеста
// страницы. Моменты cue_*_s — секунды слоя: подвинул — страница сама пересчитала кадр (превью — iframe).
import { useEffect, useState } from "react";
import { coerceCodeValue, codeValues, type CodeManifestProp } from "@/motion";
import { codeErrors } from "@/pages/workspace/preview/codeFrames";
import { Color, Num, Section, Toggle, type LayerOf, type PatchProps } from "./fields";

const CUE_RE = /^cue_[a-z0-9_]+_s$/;

function useCodeError(id: string): string | null {
  const [error, setError] = useState<string | null>(codeErrors.get(id) ?? null);
  useEffect(() => {
    setError(codeErrors.get(id) ?? null);
    const on = (e: Event) => {
      if ((e as CustomEvent<{ id: string }>).detail?.id === id) setError(codeErrors.get(id) ?? null);
    };
    window.addEventListener("vvf-code-error", on);
    return () => window.removeEventListener("vvf-code-error", on);
  }, [id]);
  return error;
}

function PropField({ prop, value, onChange }: { prop: CodeManifestProp; value: string | number | boolean; onChange: (v: unknown) => void }) {
  const label = prop.label || prop.name;
  switch (prop.type) {
    case "number":
      return (
        <Num
          label={label}
          value={Number(value)}
          step={prop.step ?? (CUE_RE.test(prop.name) ? 0.05 : 1)}
          min={prop.min}
          max={prop.max}
          suffix={CUE_RE.test(prop.name) ? "с" : undefined}
          onChange={onChange}
        />
      );
    case "color":
      return <Color label={label} value={String(value)} onChange={onChange} />;
    case "bool":
      return <Toggle label={label} checked={Boolean(value)} onChange={onChange} />;
    case "enum":
      return (
        <label className="li-grow">
          <span className="li-cap">{label}</span>
          <select className="input" value={String(value)} onChange={(e) => onChange(e.target.value)}>
            {(prop.options ?? []).map((o) => (
              <option key={o} value={o}>
                {o}
              </option>
            ))}
          </select>
        </label>
      );
    default:
      return (
        <label className="li-grow">
          <span className="li-cap">{label}</span>
          {prop.multiline ? (
            <textarea className="input" rows={4} maxLength={prop.max_length} value={String(value)} onChange={(e) => onChange(e.target.value)} />
          ) : (
            <input className="input" maxLength={prop.max_length} value={String(value)} onChange={(e) => onChange(e.target.value)} />
          )}
        </label>
      );
  }
}

/** Код-слой: цель, свойства манифеста (моменты отдельно), сброс к умолчаниям, размер страницы и ошибка страницы. */
export function CodeSection({ layer, patchProps }: { layer: LayerOf<"code">; patchProps: PatchProps }) {
  const p = layer.props;
  const manifest = p.manifest ?? [];
  const values = codeValues(p);
  const error = useCodeError(String(layer.id));
  const set = (prop: CodeManifestProp, v: unknown) => {
    const next = { ...(p.values ?? {}) };
    const coerced = coerceCodeValue(prop, v);
    if (coerced === prop.default) delete next[prop.name];
    else next[prop.name] = coerced;
    patchProps({ values: next });
  };
  const cues = manifest.filter((m) => CUE_RE.test(m.name));
  const rest = manifest.filter((m) => !CUE_RE.test(m.name));
  const bytes = new Blob([p.html ?? ""]).size;
  return (
    <Section title="Код-слой">
      {p.goal ? <p className="muted li-note">Цель: {p.goal}</p> : null}
      {rest.map((prop) => (
        <PropField key={prop.name} prop={prop} value={values[prop.name]} onChange={(v) => set(prop, v)} />
      ))}
      {cues.length ? <p className="li-cap">Моменты (секунды слоя)</p> : null}
      {cues.map((prop) => (
        <PropField key={prop.name} prop={prop} value={values[prop.name]} onChange={(v) => set(prop, v)} />
      ))}
      {!manifest.length ? <p className="muted li-note">У страницы нет свойств — она рисует одно и то же.</p> : null}
      <div className="li-row">
        <Num label="Ширина" value={p.w} min={16} max={2160} onChange={(w) => patchProps({ w })} suffix="px" />
        <Num label="Высота" value={p.h} min={16} max={2160} onChange={(h) => patchProps({ h })} suffix="px" />
      </div>
      {Object.keys(p.values ?? {}).length ? (
        <button type="button" className="btn ghost sm" onClick={() => patchProps({ values: {} })}>
          Сбросить свойства
        </button>
      ) : null}
      <p className="muted li-note">
        Страница {Math.round(bytes / 102.4) / 10} КБ из 64. Код правит агент (add_code_layer); в рендере кадры считаются нашими часами.
      </p>
      {error ? <p className="li-note" style={{ color: "#ff6b6b" }}>Ошибка страницы: {error}</p> : null}
    </Section>
  );
}
