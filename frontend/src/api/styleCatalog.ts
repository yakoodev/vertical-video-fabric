import { api } from "@/api/client";

/** Карточка каталога стилей (app/style_catalog.py): как ролик выглядит и звучит — не сюжет. */
export interface CatalogStyle {
  id: string;
  version: number;
  name: string;
  category: string;
  summary: string;
  look: string;
  sound: string;
  do: string[];
  dont: string[];
  frame_url: string | null;
  palette: string[];
  demo: string;
  prompt: string;
  /** Карточка оформления (app/style_cards.json) — ставится одним нажатием «Применить оформление». */
  apply: string | null;
  /** Необязательные разделы: чем стиль НЕ является, камера можно/нельзя, грабли «проблема → исправление». */
  not?: string[];
  camera?: { allowed?: string[]; forbidden?: string[] };
  pitfalls?: string[];
  builtin: boolean;
  based_on?: string | null;
  updated_at?: string | null;
}

export interface StyleCatalog {
  version: number;
  categories: string[];
  styles: CatalogStyle[];
  director: string;
  technique: string;
  first_frame_rule: string;
}

/** Стиль клипа: свой, проекта и действующий (свой главнее). */
export interface PlanStyleChoice {
  clip: string | null;
  project: string | null;
  project_id: number | null;
  effective: string | null;
  from: "clip" | "project" | null;
}

export type StyleDraft = Partial<
  Pick<CatalogStyle, "name" | "category" | "summary" | "look" | "sound" | "do" | "dont" | "palette" | "demo" | "prompt">
> & { id?: string; based_on?: string; apply?: string | null };

export const styleCatalogKeys = {
  all: ["style-catalog"] as const,
  clip: (id: number) => ["style-catalog", "clip", id] as const,
  project: (id: number) => ["style-catalog", "project", id] as const,
};

export const styleCatalogApi = {
  list: () => api.get<StyleCatalog>("/api/style-catalog"),
  create: (body: StyleDraft) => api.post<CatalogStyle>("/api/style-catalog", body),
  update: (id: string, body: StyleDraft) => api.patch<CatalogStyle>(`/api/style-catalog/${id}`, body),
  remove: (id: string) => api.del<{ deleted: boolean }>(`/api/style-catalog/${id}`),
  uploadFrame: (id: string, file: File) => {
    const data = new FormData();
    data.append("file", file);
    return api.form<CatalogStyle>(`/api/style-catalog/${id}/frame`, data);
  },
  clipStyle: (clipPlanId: number) => api.get<PlanStyleChoice>(`/api/clip-plans/${clipPlanId}/catalog-style`),
  setClipStyle: (clipPlanId: number, styleId: string | null) =>
    api.put<PlanStyleChoice>(`/api/clip-plans/${clipPlanId}/catalog-style`, { style_id: styleId }),
  projectStyle: (projectId: number) =>
    api.get<{ project_id: number; style_id: string | null }>(`/api/projects/${projectId}/catalog-style`),
  setProjectStyle: (projectId: number, styleId: string | null) =>
    api.put<{ project_id: number; style_id: string | null }>(`/api/projects/${projectId}/catalog-style`, {
      style_id: styleId,
    }),
};
