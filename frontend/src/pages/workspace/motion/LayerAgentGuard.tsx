/**
 * Строка «🤖 Агенту» над инспектором слоя: замок слоя для агентов и свойства, которые владелец поправил руками
 * (их сервис возвращает, когда слой переписывает ассистент, MCP или голосовой монтаж — app/human_edits.py).
 */
import type { Layer } from "@/motion";
import { layerAgentLocked, layerTrackKey, pinTitle, trackKeyTitle, type AgentGuard } from "@/api/agentGuard";

type Props = {
  layer: Layer;
  guard: AgentGuard;
  onLock: (locked: boolean) => void;
  onUnpin: (paths?: string[]) => void;
};

export function LayerAgentGuard({ layer, guard, onLock, onUnpin }: Props) {
  const lockedBy = layerAgentLocked(guard, layer);
  const pins = guard.overrides[layer.id] ?? [];
  return (
    <div className={`lag${lockedBy ? " is-locked" : ""}`}>
      <div className="lag-row">
        <span className="lag-cap">🤖 Агенту</span>
        {lockedBy === "track" ? (
          <span className="lag-state" title="Заперта вся дорожка — снимите замок в заголовке дорожки на таймлайне">
            🔒 нельзя: заперта дорожка «{trackKeyTitle(layerTrackKey(layer))}»
          </span>
        ) : (
          <button
            type="button"
            className={`btn ghost sm lag-lock${lockedBy ? " on" : ""}`}
            title={
              lockedBy
                ? "Слой заперт: ассистент, MCP-агенты и голосовой монтаж не могут его менять, двигать и удалять. Вы — можете."
                : "Запереть слой для агентов: они не смогут его менять, двигать и удалять"
            }
            onClick={() => onLock(!lockedBy)}
          >
            {lockedBy ? "🔒 трогать нельзя" : "🔓 можно менять"}
          </button>
        )}
      </div>
      {pins.length ? (
        <div className="lag-pins" title="Это вы поменяли руками — агент оставит как есть, даже если перепишет слой">
          <span className="lag-cap muted">📌 ваше:</span>
          {pins.map((p) => (
            <span key={p} className="lag-pin">
              {pinTitle(p)}
              <button type="button" className="lag-pin-x" title="Открепить: агент снова сможет это менять" onClick={() => onUnpin([p])}>
                ✕
              </button>
            </span>
          ))}
          {pins.length > 1 ? (
            <button type="button" className="btn ghost sm lag-clear" onClick={() => onUnpin()}>
              открепить все
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
