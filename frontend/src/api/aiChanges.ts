import { api } from "@/api/client";

/** Панель «Изменения»: что ИИ поменял в клипе с точки возврата (app/ai_changes_api.py). */

export type AiChangeKind = "added" | "removed" | "changed";

export interface AiChangeItem {
  group: "layers" | "pieces" | "subtitles" | "settings" | "meta";
  key: string;
  /** Что откатывать: слой и настройка — сами по себе, куски и субтитры — целиком. */
  revert_key: string;
  revertable: boolean;
  change: AiChangeKind;
  label: string;
  detail?: string;
  /** Секунды клипа (шкала clip), если правка привязана ко времени. */
  t0?: number | null;
  t1?: number | null;
}

export interface AiChangesSession {
  id: number;
  origin: string;
  label: string;
  origins: { id: string; title: string }[];
  steps: { label: string; origin: string }[];
  created_at: string;
  updated_at: string;
  /** Поверх правок ИИ клип правили руками — «Откатить всё» уберёт и это. */
  mixed: boolean;
  counts: Record<AiChangeKind, number>;
  items: AiChangeItem[];
}

export const aiChangesKey = (clipId: number) => ["ai-changes", clipId] as const;

export const aiChangesApi = {
  get: (clipId: number) => api.get<{ session: AiChangesSession | null }>(`/api/clip-plans/${clipId}/ai-changes`),
  accept: (clipId: number, sessionId: number) =>
    api.post<{ ok: boolean }>(`/api/clip-plans/${clipId}/ai-changes/accept`, { session_id: sessionId }),
  revert: (clipId: number, sessionId: number, key?: string) =>
    api.post<{ ok: boolean; status: string; session: AiChangesSession | null }>(
      `/api/clip-plans/${clipId}/ai-changes/revert`,
      { session_id: sessionId, key: key ?? null },
    ),
};
