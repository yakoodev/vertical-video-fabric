// Раздел инспектора слоя «формула / график / схема» (figure): вид, TeX с подсказками, данные графика, блоки и стрелки схемы.
import { DIAGRAM_MAX_EDGES, DIAGRAM_MAX_NODES, unknownCommands, type ChartDatum, type FigureEdge, type FigureNode } from "@/motion";
import { Color, Num, Section, Toggle, type LayerOf, type PatchProps } from "./fields";

const KINDS: [string, string][] = [
  ["formula", "Формула"],
  ["chart", "График"],
  ["diagram", "Схема"],
];
const CHARTS: [string, string][] = [
  ["bar", "Столбцы"],
  ["hbar", "Полосы"],
  ["line", "Линия"],
  ["pie", "Пирог"],
  ["donut", "Кольцо"],
];
const BUILDS: [string, string][] = [
  ["write", "По шагам"],
  ["fade", "Проявление"],
  ["none", "Сразу"],
];
const SHAPES: [string, string][] = [
  ["box", "Блок"],
  ["pill", "Таблетка"],
  ["circle", "Круг"],
  ["diamond", "Ромб"],
];
/** Вставки в TeX одним нажатием — чтобы не вспоминать команды. */
const SNIPPETS: [string, string][] = [
  ["a/b", "\\frac{a}{b}"],
  ["x²", "^{2}"],
  ["xᵢ", "_{i}"],
  ["√", "\\sqrt{x}"],
  ["Σ", "\\sum_{i=1}^{n}"],
  ["∫", "\\int_{a}^{b}"],
  ["( )", "\\left( x \\right)"],
  ["≈", "\\approx"],
  ["≤", "\\le"],
  ["⇒", "\\Rightarrow"],
  ["текст", "\\text{цена}"],
  ["маркер", "\\hl{x}"],
  ["рамка", "\\boxed{x}"],
  ["⏎", "\\\\ "],
];

function Select({ value, options, onChange }: { value: string; options: [string, string][]; onChange: (v: string) => void }) {
  return (
    <select className="input" value={value} onChange={(e) => onChange(e.target.value)}>
      {options.map(([v, l]) => (
        <option key={v} value={v}>
          {l}
        </option>
      ))}
    </select>
  );
}

export function FigureSection({ layer, patchProps }: { layer: LayerOf<"figure">; patchProps: PatchProps }) {
  const p = layer.props;
  const kind = p.kind ?? "formula";
  return (
    <Section title="Формула / график / схема">
      <div className="li-row">
        <Select value={kind} options={KINDS} onChange={(v) => patchProps({ kind: v })} />
        <Select value={p.build ?? "write"} options={BUILDS} onChange={(v) => patchProps({ build: v })} />
      </div>
      <label>
        <span className="li-cap">Подпись сверху</span>
        <input className="input" value={p.title ?? ""} placeholder="необязательно" onChange={(e) => patchProps({ title: e.target.value || undefined })} />
      </label>
      {kind === "formula" ? <FormulaFields layer={layer} patchProps={patchProps} /> : null}
      {kind === "chart" ? <ChartFields layer={layer} patchProps={patchProps} /> : null}
      {kind === "diagram" ? <DiagramFields layer={layer} patchProps={patchProps} /> : null}
      <div className="li-row">
        <Color label="Цвет" value={p.color ?? "#ffffff"} onChange={(color) => patchProps({ color })} />
        <Color label="Акцент" value={p.accent ?? (kind === "formula" ? "#FFC53D" : "#8B5CF6")} onChange={(accent) => patchProps({ accent })} />
        <Toggle label="Карточка" checked={p.panel !== null} onChange={(on) => patchProps({ panel: on ? undefined : null })} />
      </div>
      <p className="li-cap">
        Появляется по шагам за половину слоя (не дольше 2,5 с). Свой темп — ключи «Ход» (progress) в разделе «Положение».
      </p>
    </Section>
  );
}

function FormulaFields({ layer, patchProps }: { layer: LayerOf<"figure">; patchProps: PatchProps }) {
  const p = layer.props;
  const tex = p.tex ?? "";
  const unknown = unknownCommands(tex);
  return (
    <>
      <label>
        <span className="li-cap">Формула (TeX)</span>
        <textarea
          className="input"
          rows={3}
          spellCheck={false}
          value={tex}
          placeholder="S = P\left(1 + \frac{r}{n}\right)^{nt}"
          onChange={(e) => patchProps({ tex: e.target.value })}
          style={{ fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace" }}
        />
      </label>
      <div className="li-row" style={{ flexWrap: "wrap", gap: 4 }}>
        {SNIPPETS.map(([label, snippet]) => (
          <button key={label} type="button" className="btn ghost sm" title={snippet} onClick={() => patchProps({ tex: `${tex}${tex && !tex.endsWith(" ") ? " " : ""}${snippet}` })}>
            {label}
          </button>
        ))}
      </div>
      {unknown.length ? (
        <p className="li-cap" style={{ color: "#f59e0b" }}>
          Неизвестные команды: {unknown.map((u) => `\\${u}`).join(", ")} — нарисуются серым именем.
        </p>
      ) : null}
      <div className="li-row">
        <Num label="Кегль" value={p.size ?? 110} min={16} max={400} step={2} onChange={(size) => patchProps({ size })} />
        <Num label="Макс. ширина" value={p.w ?? 920} min={120} max={2160} step={10} onChange={(w) => patchProps({ w })} />
        <Select value={p.align ?? "center"} options={[["left", "Слева"], ["center", "По центру"], ["right", "Справа"]]} onChange={(align) => patchProps({ align })} />
      </div>
    </>
  );
}

function ChartFields({ layer, patchProps }: { layer: LayerOf<"figure">; patchProps: PatchProps }) {
  const p = layer.props;
  const data = p.data ?? [];
  return (
    <>
      <div className="li-row">
        <Select value={p.chart ?? "bar"} options={CHARTS} onChange={(chart) => patchProps({ chart })} />
        <Toggle label="Значения" checked={p.showValues ?? true} onChange={(showValues) => patchProps({ showValues })} />
      </div>
      <div className="li-data">
        {data.map((d: ChartDatum, i: number) => (
          <div className="li-row" key={i}>
            <input className="input li-grow" value={d.label} onChange={(e) => patchProps({ data: data.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)) })} />
            <input
              className="input li-val"
              type="number"
              value={d.value}
              onChange={(e) => patchProps({ data: data.map((x, j) => (j === i ? { ...x, value: Number(e.target.value) || 0 } : x)) })}
            />
            <button type="button" className="btn ghost sm" aria-label="Убрать строку" onClick={() => patchProps({ data: data.filter((_, j) => j !== i) })}>
              ×
            </button>
          </div>
        ))}
        {data.length < 12 ? (
          <button type="button" className="btn ghost sm" onClick={() => patchProps({ data: [...data, { label: "Новое", value: 10 }] })}>
            ＋ строка
          </button>
        ) : null}
      </div>
      <div className="li-row">
        <Num label="Ширина" value={p.w ?? 880} min={200} max={2160} step={10} onChange={(w) => patchProps({ w })} />
        <Num label="Высота" value={p.h ?? 700} min={200} max={3840} step={10} onChange={(h) => patchProps({ h })} />
      </div>
    </>
  );
}

function DiagramFields({ layer, patchProps }: { layer: LayerOf<"figure">; patchProps: PatchProps }) {
  const p = layer.props;
  const nodes: FigureNode[] = p.nodes ?? [];
  const edges: FigureEdge[] = p.edges ?? [];
  const ids = nodes.map((n) => n.id);
  const setNode = (i: number, patch: Partial<FigureNode>) => patchProps({ nodes: nodes.map((n, j) => (j === i ? { ...n, ...patch } : n)) });
  const setEdge = (i: number, patch: Partial<FigureEdge>) => patchProps({ edges: edges.map((e, j) => (j === i ? { ...e, ...patch } : e)) });
  const freeId = () => {
    for (let k = nodes.length + 1; ; k++) if (!ids.includes(`n${k}`)) return `n${k}`;
  };
  const idOptions: [string, string][] = nodes.map((n) => [n.id, n.label || n.id]);
  return (
    <>
      <div className="li-row">
        <Select value={p.direction ?? "lr"} options={[["lr", "Слева направо"], ["tb", "Сверху вниз"]]} onChange={(direction) => patchProps({ direction })} />
        <Num label="Кегль" value={p.size ?? 40} min={14} max={120} step={1} onChange={(size) => patchProps({ size })} />
      </div>
      <span className="li-cap">Блоки</span>
      <div className="li-data">
        {nodes.map((n, i) => (
          <div className="li-row" key={i}>
            <input className="input li-grow" value={n.label} placeholder="Подпись" onChange={(e) => setNode(i, { label: e.target.value })} />
            <Select value={n.shape ?? "box"} options={SHAPES} onChange={(shape) => setNode(i, { shape: shape as FigureNode["shape"] })} />
            <button
              type="button"
              className="btn ghost sm"
              aria-label="Убрать блок"
              onClick={() => patchProps({ nodes: nodes.filter((_, j) => j !== i), edges: edges.filter((e) => e.from !== n.id && e.to !== n.id) })}
            >
              ×
            </button>
          </div>
        ))}
        {nodes.length < DIAGRAM_MAX_NODES ? (
          <button type="button" className="btn ghost sm" onClick={() => patchProps({ nodes: [...nodes, { id: freeId(), label: "Шаг" }] })}>
            ＋ блок
          </button>
        ) : null}
      </div>
      <span className="li-cap">Стрелки</span>
      <div className="li-data">
        {edges.map((e, i) => (
          <div className="li-row" key={i}>
            <Select value={e.from} options={idOptions} onChange={(from) => setEdge(i, { from })} />
            <span>→</span>
            <Select value={e.to} options={idOptions} onChange={(to) => setEdge(i, { to })} />
            <input className="input li-grow" value={e.label ?? ""} placeholder="подпись" onChange={(ev) => setEdge(i, { label: ev.target.value || undefined })} />
            <button type="button" className="btn ghost sm" aria-label="Убрать стрелку" onClick={() => patchProps({ edges: edges.filter((_, j) => j !== i) })}>
              ×
            </button>
          </div>
        ))}
        {edges.length < DIAGRAM_MAX_EDGES && nodes.length >= 2 ? (
          <button
            type="button"
            className="btn ghost sm"
            onClick={() => patchProps({ edges: [...edges, { from: nodes[Math.max(0, nodes.length - 2)].id, to: nodes[nodes.length - 1].id }] })}
          >
            ＋ стрелка
          </button>
        ) : null}
      </div>
      <div className="li-row">
        <Num label="Ширина" value={p.w ?? 960} min={200} max={2160} step={10} onChange={(w) => patchProps({ w })} />
        <Num label="Высота" value={p.h ?? 720} min={160} max={3840} step={10} onChange={(h) => patchProps({ h })} />
      </div>
    </>
  );
}
