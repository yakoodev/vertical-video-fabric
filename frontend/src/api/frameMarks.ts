import { api } from "@/api/client";
import type { MarkSelection, StyleIntent, TextReplacement } from "@/lib/frameMarks";

/** Пометки на кадре для ИИ-правок (app/frame_marks_api.py). */

export interface FrameMark {
  id: number;
  clip_plan_id: number;
  number: number;
  /** Секунда клипа (шкала clip, как у слоёв). */
  t: number;
  fw: number;
  fh: number;
  format: string;
  comment: string;
  status: "open" | "resolved";
  created_at: string;
  resolved_at: string | null;
  selections: MarkSelection[];
  style_intents: StyleIntent[];
  text_replacements: TextReplacement[];
  has_image: boolean;
  image_url: string | null;
  /** Что ответил агент, отметив сделанным. */
  reply?: string;
}

export interface FrameMarkDraft {
  number: number;
  t: number;
  fw: number;
  fh: number;
  format: string;
  comment: string;
  selections: MarkSelection[];
  style_intents: StyleIntent[];
  text_replacements: TextReplacement[];
  /** data:image/png;base64,… — кадр превью с нарисованными метками. */
  screenshot?: string | null;
}

export const frameMarksKey = (clipId: number) => ["frame-marks", clipId] as const;

export const frameMarksApi = {
  list: (clipId: number) => api.get<{ items: FrameMark[]; next_number: number }>(`/api/clip-plans/${clipId}/frame-marks`),
  create: (clipId: number, body: FrameMarkDraft) => api.post<FrameMark>(`/api/clip-plans/${clipId}/frame-marks`, body),
  setStatus: (clipId: number, id: number, status: "open" | "resolved", labels?: string[]) =>
    api.patch<FrameMark>(`/api/clip-plans/${clipId}/frame-marks/${id}`, { status, labels }),
  remove: (clipId: number, id: number) => api.del<{ ok: boolean }>(`/api/clip-plans/${clipId}/frame-marks/${id}`),
};
