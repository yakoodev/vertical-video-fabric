/**
 * 🎞 Проверка готового файла клипа (app/clip_qc.py, MCP `check_render`): ✗ брак / ! предупреждение / ✓ норма,
 * лист кадров с зонами площадок; и круги независимого проверяющего (app/gauntlet.py, MCP `gauntlet_log`).
 */
import { api } from "@/api/client";

export type QcStatus = "fail" | "warn" | "ok";

export type QcFinding = {
  check: string;
  status: QcStatus;
  mark: "✗" | "!" | "✓";
  text: string;
  /** Секунда готового файла. */
  t?: number;
  until?: number;
  /** Та же секунда на шкале клипа (перемотка редактора). */
  clip_t?: number;
  clip_until?: number;
  value?: number;
  unit?: string;
  limit?: number;
  platform?: string;
};

export type QcPlatformRow = { what: string; value: string; need: string; status: QcStatus; mark: string };
export type QcPlatform = { platform: string; name: string; status: QcStatus; rows: QcPlatformRow[] };

export type QcResult = {
  ok: boolean;
  summary: string;
  counts: Record<QcStatus, number>;
  clip_id: number;
  render_clip_id: number;
  render_stale?: string | null;
  checked_at?: string;
  duration_sec: number;
  width: number;
  height: number;
  fps: number;
  findings: QcFinding[];
  lines: string[];
  platforms: QcPlatform[];
  sheet: { url?: string; times: number[]; tiles: number } | null;
  not_checked: string[];
  elapsed_sec: number;
};

export type GauntletRow = {
  round: number;
  id: string;
  finding: string;
  severity: "P0" | "P1" | "P2";
  status: "fixed" | "partial" | "not_fixed";
  status_label: string;
  regression: boolean;
  t?: string | null;
};

export type GauntletTable = {
  clip_id: number;
  brief: string;
  rows: GauntletRow[];
  rounds: { round: number; at: string; reviewer: string; verdict: string; render_clip_id?: number; note?: string }[];
  summary: {
    round: number;
    verdict: string;
    reviewer: string;
    open: number;
    open_p0: number;
    open_p1: number;
    regressions: number;
    fixed: number;
  } | null;
  max_rounds: number;
};

export const CLIP_QC_LABELS: Record<string, string> = {
  hook: "Крючок 3 с",
  freeze: "Застывшее",
  identical: "Одинаковые кадры",
  flash: "Вспышка в 1 кадр",
  black: "Чёрные кадры",
  ending: "Концовка",
  final_shot: "Последний план",
  loudness: "Громкость",
  true_peak: "Пик",
  loud_jump: "Скачки громкости",
  platform: "Площадки",
  faces: "Лица под интерфейсом",
};

export const clipQcApi = {
  run: (clipPlanId: number, body: { platforms?: string[]; tiles?: number; holds?: number[][] } = {}) =>
    api.post<QcResult>(`/api/clip-plans/${clipPlanId}/qc`, body),
  last: (clipPlanId: number) => api.get<{ result: QcResult | null }>(`/api/clip-plans/${clipPlanId}/qc`),
  gauntlet: (clipPlanId: number) => api.get<GauntletTable>(`/api/clip-plans/${clipPlanId}/gauntlet`),
};
