import { api } from "@/api/client";

/** Пресет монтажа (app/edit_presets.py, файлы app/edit_styles/*.md): манера монтажа одним выбором + правила словами. */
export interface EditPreset {
  id: string;
  version: number;
  name: string;
  short: string;
  summary: string;
  pauses: { min_pause: number; keep_pad: number; max_share: number };
  fillers: { remove: boolean };
  length: { min_sec: number; target_sec: number; max_sec: number };
  subtitles: { on: boolean; profile: string; max_words?: number };
  zooms: { punch_in: boolean; scale: number; min_gap_sec?: number; when?: string };
  music: { on: boolean; note?: string };
  graphics: { density: string; max_per_10s: number; kinds?: string[] };
  render_look: string;
  focus_preset: string;
  rules: string;
}

export interface EditPresetChoice {
  clip_id: number;
  own: string | null;
  project_id: number | null;
  project: string | null;
  effective: string | null;
  from: "clip" | "project" | null;
}

export interface ApplyEditPresetResult {
  ok: boolean;
  preset: { id: string; name: string; short: string; version: number; summary: string };
  changes: string[];
  warnings: string[];
  next: string;
  project_default?: number;
}

export const editPresetsApi = {
  list: () => api.get<EditPreset[]>("/api/edit-presets"),
  clip: (clipPlanId: number) => api.get<EditPresetChoice>(`/api/clip-plans/${clipPlanId}/edit-preset`),
  apply: (clipPlanId: number, preset: string, projectDefault = false) =>
    api.post<ApplyEditPresetResult>(`/api/clip-plans/${clipPlanId}/apply-edit-preset`, {
      preset,
      project_default: projectDefault,
    }),
  project: (projectId: number) =>
    api.get<{ project_id: number; preset: string | null }>(`/api/projects/${projectId}/edit-preset`),
  setProject: (projectId: number, preset: string | null) =>
    api.put<{ project_id: number; preset: string | null }>(`/api/projects/${projectId}/edit-preset`, { preset }),
};
