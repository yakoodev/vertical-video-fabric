// Разделы инспектора: ручки шаблона (templates/controls.ts) и пин слоя к другому слою (pins.ts).
import { controlValue, getTemplate, layerControls, setControl, type Layer, type LayerPin, type TemplateControl } from "@/motion";
import { layerTitle } from "@/pages/workspace/motion/edit";
import { Color, NumInput, Section, Toggle } from "./fields";

type SetLayers = (fn: (prev: Layer[]) => Layer[]) => void;

/** Ручки вставленного шаблона: текст, цвет, число, галочка — во всех его слоях сразу. */
export function TemplateControlsSection({ layer, layers, onChangeLayers }: { layer: Layer; layers: Layer[]; onChangeLayers: SetLayers }) {
  const controls = layerControls(layer, getTemplate);
  const inst = layer.template?.inst;
  if (!controls.length || !inst) return null;
  const tpl = getTemplate(layer.template!.id);
  const count = layers.filter((l) => l.template?.inst === inst).length;
  const set = (c: TemplateControl, v: unknown) => onChangeLayers((prev) => setControl(prev, inst, c, v));
  return (
    <Section title={`Ручки шаблона · ${tpl?.name ?? layer.template!.id}`}>
      <div className="li-note muted">Правка сразу во всех {count} слоях шаблона. Плашки с пином подстроятся под новый текст.</div>
      {controls.map((c) => {
        const v = controlValue(layers, inst, c);
        if (c.kind === "text") {
          return (
            <label key={c.id} className="field">
              <span>{c.name}</span>
              <textarea className="input" rows={String(v ?? "").length > 40 ? 3 : 1} value={String(v ?? "")} onChange={(e) => set(c, e.target.value)} />
            </label>
          );
        }
        if (c.kind === "color") return <Color key={c.id} label={c.name} value={String(v ?? "#ffffff")} onChange={(x) => set(c, x)} />;
        if (c.kind === "checkbox") return <Toggle key={c.id} label={c.name} checked={Boolean(v)} onChange={(x) => set(c, x)} />;
        const n = Number(v ?? c.min ?? 0);
        return (
          <label key={c.id} className="field range">
            <span>
              {c.name} · {Math.round(n * 100) / 100}
            </span>
            <input type="range" min={c.min ?? 0} max={c.max ?? 100} step={c.step ?? 1} value={n} onChange={(e) => set(c, Number(e.target.value))} />
          </label>
        );
      })}
    </Section>
  );
}

const EDGE_LABELS: [NonNullable<LayerPin["edges"]>[number], string][] = [
  ["left", "лево"],
  ["top", "верх"],
  ["right", "право"],
  ["bottom", "низ"],
];

/** Пин: края слоя следуют за рамкой другого слоя (плашка растёт с текстом, подпись едет за ним). */
export function PinSection({ layer, layers, onChange }: { layer: Layer; layers: Layer[]; onChange: (next: Layer) => void }) {
  const others = layers.filter((l) => l.id !== layer.id && l.type !== "audio" && l.type !== "fx" && l.type !== "group" && l.type !== "transition");
  if (!others.length && !layer.pin) return null;
  const pin = layer.pin ?? null;
  const target = pin ? others.find((l) => l.id === pin.to || (l.template?.inst && l.template.inst === layer.template?.inst && l.template.uid === pin.to)) : null;
  const edges = pin?.edges?.length ? pin.edges : (["left", "top", "right", "bottom"] as const);
  const pad = pin?.pad ?? [0, 0, 0, 0];
  const put = (next: Partial<LayerPin>) => onChange({ ...layer, pin: { to: pin?.to ?? "", ...pin, ...next } } as Layer);
  return (
    <Section title="Пин к слою" open={Boolean(pin)}>
      <label className="field" title="Края этого слоя следуют за теми же краями выбранного слоя: плашка растёт вместе с текстом, подпись едет, когда текст стал длиннее. Считается по раскладке цели (без её анимаций)">
        <span>Следовать за</span>
        <select
          className="input"
          value={target?.id ?? ""}
          onChange={(e) => {
            const id = e.target.value;
            if (!id) {
              onChange({ ...layer, pin: undefined } as Layer);
              return;
            }
            const to = others.find((l) => l.id === id);
            // В шаблоне — по роли (переживёт новые id при вставке и копировании), иначе по id.
            const ref = to?.template?.inst && to.template.inst === layer.template?.inst && to.template.uid ? to.template.uid : id;
            const shape = layer.type === "shape";
            onChange({ ...layer, pin: { to: ref, ...(shape ? { pad: [32, 20, 32, 20] } : { edges: ["bottom"], pad: [0, 0, 0, 90] }) } } as Layer);
          }}
        >
          <option value="">— не приколот —</option>
          {others.map((l) => (
            <option key={l.id} value={l.id}>
              {layerTitle(l)}
            </option>
          ))}
        </select>
      </label>
      {pin ? (
        <>
          <div className="li-row li-wrap" title="Какие края следуют за целью. Оба края по оси у плашки — она меняет размер; у остальных слоёв — встаёт посередине">
            {EDGE_LABELS.map(([edge, label]) => (
              <Toggle
                key={edge}
                label={label}
                checked={edges.includes(edge)}
                onChange={(on) => {
                  const next = on ? [...new Set([...edges, edge])] : edges.filter((e) => e !== edge);
                  put({ edges: next.length === 4 ? undefined : next });
                }}
              />
            ))}
          </div>
          <div className="li-row li-wrap" title="Отступ края от края цели наружу, опорные px: лево, верх, право, низ (минус — внутрь)">
            <span className="li-cap">Отступы</span>
            {[0, 1, 2, 3].map((i) => (
              <NumInput
                key={i}
                value={pad[i] ?? 0}
                step={2}
                min={-2000}
                max={2000}
                onCommit={(v) => {
                  const next = [...pad] as [number, number, number, number];
                  next[i] = v;
                  put({ pad: next });
                }}
              />
            ))}
          </div>
          {!target ? <div className="li-note muted">Цель «{pin.to}» не найдена — слой стоит как без пина.</div> : null}
        </>
      ) : null}
    </Section>
  );
}
