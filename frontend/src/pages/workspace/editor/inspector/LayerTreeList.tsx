import { useState } from "react";
import { groupChain, groupLayers, canGroup, isGroup, newLayerId, ungroupLayer, type Layer } from "@/motion";
import { layerIcon, layerTitle } from "@/pages/workspace/motion/edit";
import { formatDuration } from "@/components/ui";

type Row = { layer: Layer; depth: number; kids: number };

/** Дерево слоёв: группы, под ними (с отступом) их слои; свёрнутая группа прячет детей. */
function treeRows(layers: Layer[]): Row[] {
  const rows: Row[] = [];
  const byStart = (a: Layer, b: Layer) => a.start - b.start;
  const topOf = (l: Layer) => {
    const chain = groupChain(l, layers);
    return chain.length ? chain[chain.length - 1].id : null;
  };
  const kidsOf = (id: string | null) => layers.filter((l) => topOf(l) === id).sort(byStart);
  const walk = (id: string | null, depth: number) => {
    for (const l of kidsOf(id)) {
      const kids = isGroup(l) ? kidsOf(l.id).length : 0;
      rows.push({ layer: l, depth, kids });
      if (isGroup(l) && !l.props?.collapsed && depth < 8) walk(l.id, depth + 1);
    }
  };
  walk(null, 0);
  return rows;
}

/**
 * Список «Слои клипа» деревом: группы с их слоями, галочки, чтобы отметить слои и сгруппировать их,
 * и «Разгруппировать» у группы. Клик по строке — выделить слой (и перемотать к нему).
 */
export function LayerTreeList({
  layers,
  setLayers,
  selectedId,
  onSelect,
  lockedMark,
}: {
  layers: Layer[];
  setLayers: (fn: (prev: Layer[]) => Layer[]) => void;
  selectedId: string | null;
  /** Выделить слой; `layer` есть — клик по строке (перемотать к слою, если он не на экране). */
  onSelect: (id: string, layer?: Layer) => void;
  lockedMark: (layer: Layer) => boolean;
}) {
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const rows = treeRows(layers);
  const picked = [...checked].filter((id) => layers.some((l) => l.id === id && canGroup(l)));
  const toggleCheck = (id: string) =>
    setChecked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const group = () => {
    const id = newLayerId();
    setLayers((prev) => groupLayers(prev, picked, id).layers);
    setChecked(new Set());
    onSelect(id);
  };
  const selected = selectedId ? layers.find((l) => l.id === selectedId) : null;
  return (
    <>
      <div className="ed-layer-tools">
        <button
          type="button"
          className="btn sm"
          disabled={picked.length < 2}
          title="Объединить отмеченные слои в группу: она двигается, масштабируется и появляется целиком, а у слоёв остаются свои анимации"
          onClick={group}
        >
          ⊞ Сгруппировать{picked.length >= 2 ? ` (${picked.length})` : ""}
        </button>
        {isGroup(selected) ? (
          <button
            type="button"
            className="btn sm ghost"
            title="Убрать группу, слои останутся на своих местах"
            onClick={() => setLayers((prev) => ungroupLayer(prev, selected.id).layers)}
          >
            Разгруппировать
          </button>
        ) : null}
        {picked.length < 2 && !isGroup(selected) ? <span className="muted">отметьте ☐ два слоя или больше</span> : null}
      </div>
      <div className="ed-layer-list">
        {rows.map(({ layer: l, depth, kids }) => (
          <div
            key={l.id}
            className={`ed-layer-row${selectedId === l.id ? " on" : ""}${l.hidden ? " off" : ""}${isGroup(l) ? " grp" : ""}`}
            style={depth ? { paddingLeft: 6 + depth * 14 } : undefined}
            onClick={() => onSelect(l.id, l)}
          >
            <span className="ed-layer-ico">
              {isGroup(l) ? (
                <button
                  type="button"
                  className="ed-layer-fold"
                  title={l.props?.collapsed ? "Показать слои группы" : "Свернуть группу"}
                  onClick={(e) => {
                    e.stopPropagation();
                    setLayers((prev) => prev.map((x) => (x.id === l.id && isGroup(x) ? ({ ...x, props: { ...x.props, collapsed: !x.props?.collapsed } } as Layer) : x)));
                  }}
                >
                  {l.props?.collapsed ? "▸" : "▾"}
                </button>
              ) : (
                layerIcon(l)
              )}
            </span>
            <span className="ed-layer-name">
              {canGroup(l) ? (
                <input
                  type="checkbox"
                  className="ed-layer-check"
                  title="Отметить для группы"
                  checked={checked.has(l.id)}
                  onClick={(e) => e.stopPropagation()}
                  onChange={() => toggleCheck(l.id)}
                />
              ) : null}
              {isGroup(l) ? `${layerIcon(l)} ` : ""}
              {layerTitle(l)}
              {isGroup(l) ? <span className="muted"> · {kids} сл.</span> : null}
            </span>
            <span className="mono muted ed-layer-time">
              {lockedMark(l) ? <span title="Заперт для агентов">🔒 </span> : null}
              {formatDuration(l.start)}
            </span>
            <button
              type="button"
              className="btn ghost sm"
              title={l.hidden ? "Показать" : "Скрыть"}
              onClick={(e) => {
                e.stopPropagation();
                setLayers((prev) => prev.map((x) => (x.id === l.id ? ({ ...x, hidden: !x.hidden } as Layer) : x)));
              }}
            >
              {l.hidden ? "🙈" : "👁"}
            </button>
          </div>
        ))}
      </div>
    </>
  );
}
