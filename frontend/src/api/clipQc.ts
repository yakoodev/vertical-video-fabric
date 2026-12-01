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
  /** P1 / P2 у проверок начала ролика и «движение встало». */
  priority?: "P0" | "P1" | "P2";
  /** Часть кадра [x0, y0, x1, y1] в долях («движение встало»). */
  region?: number[];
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
  /** Кадры «до | после» правки (app/fix_proof.py). */
  proof?: { url?: string; t?: number; before_render_id?: number; after_render_id?: number; error?: string };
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
  first_sound: "Первый звук",
  quiet_open: "Тихое начало",
  part_freeze: "Движение встало",
  platform: "Площадки",
  faces: "Лица под интерфейсом",
};

/** Клип против референса цифрами (app/reference_compare.py, MCP `compare_to_reference`). */
export type RefCompareFinding = QcFinding & { label: string };

export type RefCompareSide = {
  basis: "render" | "plan" | "file";
  duration: number;
  cuts: number;
  cuts_per_min: number;
  shot_mean: number;
  shot_median: number;
  camera: { moving_share: number | null; summary?: string } | null;
  text?: { frames_share: number | null } | null;
  loudness?: { integrated_lufs: number | null } | null;
};

export type RefCompareResult = {
  summary: string;
  counts: Record<QcStatus, number>;
  clip_id: number;
  reference_id: number;
  reference_title: string;
  render_clip_id?: number | null;
  basis: "render" | "plan";
  ours: RefCompareSide;
  reference: RefCompareSide;
  findings: RefCompareFinding[];
  lines: string[];
  not_checked: string[];
  checked_at: string;
  render_stale?: string;
};

export type RefOption = { id: number; title: string; pinned: boolean; summary: string };

export type RefSheet = { url: string; rows: { share: number; ref_t: number; ours_t: number }[]; reference_id: number };

export const clipQcApi = {
  run: (clipPlanId: number, body: { platforms?: string[]; tiles?: number; holds?: number[][] } = {}) =>
    api.post<QcResult>(`/api/clip-plans/${clipPlanId}/qc`, body),
  last: (clipPlanId: number) => api.get<{ result: QcResult | null }>(`/api/clip-plans/${clipPlanId}/qc`),
  gauntlet: (clipPlanId: number) => api.get<GauntletTable>(`/api/clip-plans/${clipPlanId}/gauntlet`),
  refCompareLast: (clipPlanId: number) =>
    api.get<{ result: RefCompareResult | null; references: RefOption[] }>(`/api/clip-plans/${clipPlanId}/reference-compare`),
  refCompare: (clipPlanId: number, referenceId?: number) =>
    api.post<{ result: RefCompareResult; references: RefOption[] }>(`/api/clip-plans/${clipPlanId}/reference-compare`, {
      reference_id: referenceId,
    }),
  refSheet: (clipPlanId: number, referenceId?: number, rows = 6) =>
    api.post<RefSheet>(`/api/clip-plans/${clipPlanId}/reference-compare/sheet`, { reference_id: referenceId, rows }),
};
