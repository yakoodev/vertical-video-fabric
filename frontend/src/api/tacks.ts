import { api } from "@/api/client";

/** Метки агента на таймлайне и дубли слоёв/кусков (app/tacks_api.py, app/tacks.py, app/takes.py). */

export type TackKind = "question" | "note" | "problem";

export interface TackEntry {
  by: "agent" | "owner";
  text: string;
  choice?: string;
  at: string;
}

export interface Tack {
  id: number;
  clip_plan_id: number;
  kind: TackKind;
  text: string;
  /** Где метка сейчас (шкала clip): едет за слоем или куском. */
  t0: number;
  t1: number;
  anchor: { type: "layer" | "piece" | "clip"; id?: string | number };
  choices: { id: string; label: string }[];
  chosen: string | null;
  thread: TackEntry[];
  status: "open" | "resolved";
  /** Содержимое под меткой поменяли (stale_why) или его нет (lost). */
  stale: boolean;
  lost: boolean;
  stale_why?: string;
  /** Чей ход: owner — ждём владельца, agent — владелец ответил. */
  awaiting: "owner" | "agent" | null;
  author: string;
  created_at: string;
  updated_at: string;
}

export interface TakeItem {
  id: string;
  n: number;
  label: string;
  selected: boolean;
  summary: string;
  origin?: string;
  note?: string;
}

export interface TakeGroup {
  /** layer:<id> или piece:<segment_id>. */
  key: string;
  target: "layer" | "piece";
  id: string | number;
  piece?: number | null;
  lost?: boolean;
  selected: string;
  index: number;
  count: number;
  t0?: number;
  t1?: number;
  items: TakeItem[];
}

export type TakeTarget = { target: "layer"; id: string } | { target: "piece"; piece: number };

export const tacksKey = (clipId: number) => ["tacks", clipId] as const;
export const takesKey = (clipId: number) => ["takes", clipId] as const;

export const tacksApi = {
  list: (clipId: number) => api.get<{ items: Tack[] }>(`/api/clip-plans/${clipId}/tacks`),
  reply: (clipId: number, id: number, body: { text?: string; choice?: string; status?: "open" | "resolved" }) =>
    api.post<Tack>(`/api/clip-plans/${clipId}/tacks/${id}/reply`, body),
  remove: (clipId: number, id: number) => api.del<{ ok: boolean }>(`/api/clip-plans/${clipId}/tacks/${id}`),
};

export const takesApi = {
  list: (clipId: number) => api.get<{ clip_id: number; groups: TakeGroup[] }>(`/api/clip-plans/${clipId}/takes`),
  select: (clipId: number, target: TakeTarget, pick: { take?: string; step?: 1 | -1 }) =>
    api.post<{ ok: boolean; selected: string; group: TakeGroup | null }>(`/api/clip-plans/${clipId}/takes/select`, {
      ...target,
      ...pick,
    }),
  keep: (clipId: number, target: TakeTarget, label?: string) =>
    api.post<{ ok: boolean; added: string; group: TakeGroup | null }>(`/api/clip-plans/${clipId}/takes/keep`, {
      ...target,
      label,
    }),
  remove: (clipId: number, target: TakeTarget, take: string) =>
    api.post<{ ok: boolean; group: TakeGroup | null }>(`/api/clip-plans/${clipId}/takes/remove`, { ...target, take }),
};
