/**
 * 🔒 Замки для агентов и закреплённые правки человека (app/human_edits.py, docs/specs/human-overrides.md).
 *
 * Сервер сам записывает, какие свойства слоя владелец поменял руками (`overrides`), и возвращает их, когда слой
 * переписывает агент. Замки (`locks`) — слой или дорожка, которые агентам трогать нельзя. Панель настроек клипа их
 * не шлёт: ставятся и снимаются только здесь, отдельными запросами.
 */
import { api } from "@/api/client";
import type { Layer } from "@/motion";

/** Дорожка таймлайна: `g0`…`g7` — Графика 1…8, `audio` — Звуки, `camera` — Камера, `inserts` — Вставки. */
export type GuardTrack = `g${number}` | "audio" | "camera" | "inserts";

export interface AgentGuard {
  /** id слоя → закреплённые пути (`x`, `props.text`, `keys.scale`…). */
  overrides: Record<string, string[]>;
  locks: { layers: string[]; tracks: string[] };
}

export const EMPTY_GUARD: AgentGuard = { overrides: {}, locks: { layers: [], tracks: [] } };

export const agentGuardApi = {
  get: (planId: number) => api.get<AgentGuard>(`/api/clip-plans/${planId}/agent-guard`),
  lock: (planId: number, body: { layer_id?: string; track?: string; locked: boolean }) =>
    api.post<AgentGuard>(`/api/clip-plans/${planId}/agent-guard/lock`, body),
  unpin: (planId: number, layerId: string, paths?: string[]) =>
    api.post<AgentGuard>(`/api/clip-plans/${planId}/agent-guard/unpin`, { layer_id: layerId, paths }),
};

/** На какой дорожке таймлайна лежит слой (как `track_key` на сервере). */
export function layerTrackKey(layer: Pick<Layer, "type" | "track">): GuardTrack {
  if (layer.type === "audio") return "audio";
  return `g${Math.max(0, Math.min(7, Math.round(layer.track ?? 0)))}`;
}

/** Слой заперт для агентов: сам или вместе с дорожкой. */
export function layerAgentLocked(guard: AgentGuard, layer: Pick<Layer, "id" | "type" | "track">): "layer" | "track" | null {
  if (guard.locks.layers.includes(layer.id)) return "layer";
  if (guard.locks.tracks.includes(layerTrackKey(layer))) return "track";
  return null;
}

const PATH_RU: Record<string, string> = {
  start: "начало", end: "конец", x: "положение x", y: "положение y", scale: "масштаб", rotation: "поворот",
  opacity: "прозрачность", hidden: "видимость", track: "дорожка", name: "имя", in: "появление", out: "исчезание",
  loop: "цикл", shadow: "тень", blend: "наложение", "props.text": "текст", "props.color": "цвет",
  "props.fill": "заливка", "props.size": "размер шрифта", "props.font": "шрифт", "props.stroke": "обводка",
  "props.asset_id": "файл", "props.volume": "громкость",
};

/** Название дорожки, как в заголовках таймлайна. */
export function trackKeyTitle(key: string): string {
  if (key === "audio") return "Звуки";
  if (key === "camera") return "Камера";
  if (key === "inserts") return "Вставки";
  return `Графика ${Number(key.slice(1)) + 1}`;
}

/** Путь закрепления по-русски: `props.text` → «текст», `keys.x` → «анимация x». */
export function pinTitle(path: string): string {
  if (PATH_RU[path]) return PATH_RU[path];
  if (path.startsWith("keys.")) return `анимация ${path.slice(5)}`;
  return path.split(".").pop() ?? path;
}
