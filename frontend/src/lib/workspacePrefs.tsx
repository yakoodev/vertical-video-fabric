import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getUiPrefs, saveUiPrefs, setUiFlag, type UiPrefsState } from "@/api/uiPrefs";

export type MenuMode = "main" | "all";
export type EditorMode = "basic" | "pro";
export type WorkspacePresetId = "streamer" | "creator" | "studio3d" | "all" | "custom";
export type AccentKey = "orange" | "emerald" | "blue" | "red" | "mono" | "violet" | (string & {});

export interface StepReturn {
  label: string;
  to: string;
}

export interface WorkspacePrefs {
  preset: WorkspacePresetId;
  menuMode: MenuMode;
  sidebarMoreOpen: boolean;
  sidebarAllProjects: boolean;
  hiddenNav: string[];
  pinnedProjectTabs: string[];
  hiddenProjectTabs: string[];
  pinnedVideoTypes: string[];
  editorMode: EditorMode;
  accent: AccentKey;
  guideDismissed: boolean;
  guideGoal: Exclude<WorkspacePresetId, "custom">;
  stepReturn: StepReturn | null;
}

export interface AccentDef {
  key: AccentKey;
  label: string;
  ac: string;
  ac2: string;
  ink: string;
}

export const ACCENT_PRESETS: readonly AccentDef[] = [
  { key: "orange", label: "Оранжевый", ac: "#FF6A1A", ac2: "#FF8C4A", ink: "#080808" },
  { key: "emerald", label: "Изумрудный", ac: "#10B981", ac2: "#34D399", ink: "#06120D" },
  { key: "blue", label: "Синий", ac: "#3B82F6", ac2: "#60A5FA", ink: "#FFFFFF" },
  { key: "red", label: "Красный", ac: "#EF4444", ac2: "#F87171", ink: "#FFFFFF" },
  { key: "mono", label: "Строгий ЧБ", ac: "#F5F5F5", ac2: "#D4D4D4", ink: "#0A0A0A" },
  { key: "violet", label: "Фиолетовый", ac: "#9366FF", ac2: "#B494FF", ink: "#FFFFFF" },
] as const;

const HEX_COLOR_RE = /^#[0-9a-fA-F]{6}$/;

export function resolveAccent(accent: string): { ac: string; ac2: string; ink: string } {
  const preset = ACCENT_PRESETS.find((a) => a.key === accent);
  if (preset) return { ac: preset.ac, ac2: preset.ac2, ink: preset.ink };
  if (HEX_COLOR_RE.test(accent)) {
    const r = parseInt(accent.slice(1, 3), 16);
    const g = parseInt(accent.slice(3, 5), 16);
    const b = parseInt(accent.slice(5, 7), 16);
    const lum = 0.299 * r + 0.587 * g + 0.114 * b;
    const ink = lum > 150 ? "#080808" : "#FFFFFF";
    const mix = (c: number) => Math.min(255, Math.round(c + (255 - c) * 0.28));
    const ac2 = `#${[mix(r), mix(g), mix(b)].map((v) => v.toString(16).padStart(2, "0")).join("")}`;
    return { ac: accent.toUpperCase(), ac2, ink };
  }
  return { ac: ACCENT_PRESETS[0].ac, ac2: ACCENT_PRESETS[0].ac2, ink: ACCENT_PRESETS[0].ink };
}

export interface WorkspacePresetDef {
  id: Exclude<WorkspacePresetId, "custom">;
  label: string;
  shortLabel: string;
  desc: string;
  menuMode: MenuMode;
  editorMode: EditorMode;
  pinnedProjectTabs: string[];
  pinnedVideoTypes: string[];
  recommendedModules: string[];
}

export const WORKSPACE_PRESETS: readonly WorkspacePresetDef[] = [
  {
    id: "streamer",
    label: "Стример",
    shortLabel: "Стример",
    desc: "Стримы, клипы, быстрая нарезка, субтитры и публикация без лишнего",
    menuMode: "main",
    editorMode: "basic",
    pinnedProjectTabs: ["videos", "clips", "questions", "chat", "autopilot"],
    pinnedVideoTypes: ["stream", "upload", "vod_watch", "canvas"],
    recommendedModules: ["series", "whisper", "subtitles", "montage", "publishing", "stream_questions", "vod_watch"],
  },
  {
    id: "creator",
    label: "Сценарист",
    shortLabel: "Сценарист",
    desc: "ИИ-видео, истории, объяснялки, референсы, сценарии и озвучка",
    menuMode: "main",
    editorMode: "basic",
    pinnedProjectTabs: ["videos", "clips", "materials", "refs", "know"],
    pinnedVideoTypes: ["ai_video", "story", "explainer", "music_video"],
    recommendedModules: ["series", "ai_video", "explainer", "stories", "music_video", "tts", "agent_chat"],
  },
  {
    id: "studio3d",
    label: "3D / ИИ",
    shortLabel: "3D / ИИ",
    desc: "3D-сериалы, модели, маскоты, материалы, лор и расширенный монтаж",
    menuMode: "main",
    editorMode: "pro",
    pinnedProjectTabs: ["videos", "clips", "models3d", "materials", "know"],
    pinnedVideoTypes: ["series3d", "ai_video", "explainer", "canvas"],
    recommendedModules: ["series", "series3d", "assets3d", "ai_video", "explainer", "montage", "agent_chat"],
  },
  {
    id: "all",
    label: "Весь комбайн",
    shortLabel: "Всё",
    desc: "Все разделы, расширенный таймлайн и полный набор инструментов",
    menuMode: "all",
    editorMode: "pro",
    pinnedProjectTabs: ["videos", "clips", "files", "materials", "autopilot"],
    pinnedVideoTypes: ["stream", "upload", "ai_video", "story"],
    recommendedModules: [],
  },
] as const;

export const DEFAULT_WORKSPACE_PREFS: WorkspacePrefs = {
  preset: "all",
  menuMode: "main",
  sidebarMoreOpen: false,
  sidebarAllProjects: false,
  hiddenNav: [],
  pinnedProjectTabs: ["videos", "clips", "files", "chat", "autopilot"],
  hiddenProjectTabs: [],
  pinnedVideoTypes: ["stream", "upload", "ai_video", "story"],
  editorMode: "basic",
  accent: "orange",
  guideDismissed: false,
  guideGoal: "streamer",
  stepReturn: null,
};

const PREFS_CACHE_KEY = "fabric2.ui.prefs";
const FLAG_CACHE_KEY = "vvf2.ui_v2";
export const uiPrefsKeys = { all: ["uiPrefs"] as const };

function isStringArray(v: unknown): v is string[] {
  return Array.isArray(v) && v.every((x) => typeof x === "string");
}

function normalizePrefs(raw: Record<string, unknown> | null | undefined): WorkspacePrefs {
  if (!raw || typeof raw !== "object") return { ...DEFAULT_WORKSPACE_PREFS };
  const preset =
    raw.preset === "streamer" ||
    raw.preset === "creator" ||
    raw.preset === "studio3d" ||
    raw.preset === "all" ||
    raw.preset === "custom"
      ? raw.preset
      : DEFAULT_WORKSPACE_PREFS.preset;
  const menuMode: MenuMode = raw.menuMode === "all" || raw.menuMode === "main" ? raw.menuMode : DEFAULT_WORKSPACE_PREFS.menuMode;
  const editorMode: EditorMode =
    raw.editorMode === "pro" || raw.editorMode === "basic" ? raw.editorMode : DEFAULT_WORKSPACE_PREFS.editorMode;
  const rawAccent = typeof raw.accent === "string" ? raw.accent : "";
  const accent: AccentKey =
    ACCENT_PRESETS.some((a) => a.key === rawAccent) || HEX_COLOR_RE.test(rawAccent)
      ? rawAccent
      : DEFAULT_WORKSPACE_PREFS.accent;
  const guideGoal: Exclude<WorkspacePresetId, "custom"> =
    raw.guideGoal === "streamer" || raw.guideGoal === "creator" || raw.guideGoal === "studio3d" || raw.guideGoal === "all"
      ? raw.guideGoal
      : preset === "custom"
        ? DEFAULT_WORKSPACE_PREFS.guideGoal
        : preset;
  const sr = raw.stepReturn;
  const stepReturn: StepReturn | null =
    sr && typeof sr === "object" && typeof (sr as StepReturn).label === "string" && typeof (sr as StepReturn).to === "string"
      ? { label: (sr as StepReturn).label, to: (sr as StepReturn).to }
      : null;

  return {
    preset,
    menuMode,
    sidebarMoreOpen: typeof raw.sidebarMoreOpen === "boolean" ? raw.sidebarMoreOpen : DEFAULT_WORKSPACE_PREFS.sidebarMoreOpen,
    sidebarAllProjects:
      typeof raw.sidebarAllProjects === "boolean" ? raw.sidebarAllProjects : DEFAULT_WORKSPACE_PREFS.sidebarAllProjects,
    hiddenNav: isStringArray(raw.hiddenNav) ? raw.hiddenNav : [...DEFAULT_WORKSPACE_PREFS.hiddenNav],
    pinnedProjectTabs: isStringArray(raw.pinnedProjectTabs)
      ? raw.pinnedProjectTabs
      : [...DEFAULT_WORKSPACE_PREFS.pinnedProjectTabs],
    hiddenProjectTabs: isStringArray(raw.hiddenProjectTabs)
      ? raw.hiddenProjectTabs
      : [...DEFAULT_WORKSPACE_PREFS.hiddenProjectTabs],
    pinnedVideoTypes: isStringArray(raw.pinnedVideoTypes)
      ? raw.pinnedVideoTypes
      : [...DEFAULT_WORKSPACE_PREFS.pinnedVideoTypes],
    editorMode,
    accent,
    guideDismissed: typeof raw.guideDismissed === "boolean" ? raw.guideDismissed : DEFAULT_WORKSPACE_PREFS.guideDismissed,
    guideGoal,
    stepReturn,
  };
}

function readCachedPrefs(): WorkspacePrefs {
  try {
    const raw = localStorage.getItem(PREFS_CACHE_KEY);
    if (!raw) return { ...DEFAULT_WORKSPACE_PREFS };
    return normalizePrefs(JSON.parse(raw) as Record<string, unknown>);
  } catch {
    return { ...DEFAULT_WORKSPACE_PREFS };
  }
}

function writeCachedPrefs(prefs: WorkspacePrefs): void {
  try {
    localStorage.setItem(PREFS_CACHE_KEY, JSON.stringify(prefs));
  } catch {
    // quota or private mode — ignore
  }
}

function updateFavicon(uiV2: boolean, accentHex: string): void {
  const link = document.getElementById("vvf-favicon") as HTMLLinkElement | null;
  if (!link) return;
  const svg = uiV2
    ? `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect x="2" y="2" width="28" height="28" rx="7" fill="#F5F5F5"/><path d="M10 8h12v3.6h-8v3.2h6.4v3.4H14V24h-4V8z" fill="#0A0A0A"/><circle cx="25" cy="25" r="5.2" fill="${accentHex}" stroke="#0F0F0F" stroke-width="2"/></svg>`
    : `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><rect width="24" height="24" rx="6" fill="#0F0C17"/><path d="M4 7c0-2 1.6-3.5 3.5-3.5H21l-3 5H9L4 13z" fill="#a78bfa"/><path d="M4 16c0-2 1.6-3.5 3.5-3.5H17l-3 4.5H9l-5 4z" fill="#8b5cf6"/></svg>`;
  link.href = `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

function syncDocumentTheme(uiV2: boolean, accent: AccentKey): void {
  const root = document.documentElement;
  if (uiV2) {
    root.dataset.ui = "v2";
    root.dataset.accent = ACCENT_PRESETS.some((a) => a.key === accent) ? accent : "custom";
    const def = resolveAccent(accent);
    root.style.setProperty("--ac", def.ac);
    root.style.setProperty("--ac-2", def.ac2);
    root.style.setProperty("--ac-ink", def.ink);
    updateFavicon(true, def.ac);
  } else {
    delete root.dataset.ui;
    delete root.dataset.accent;
    root.style.removeProperty("--ac");
    root.style.removeProperty("--ac-2");
    root.style.removeProperty("--ac-ink");
    updateFavicon(false, "#8b5cf6");
  }
}

export interface WorkspacePrefsContextValue {
  uiV2: boolean;
  prefs: WorkspacePrefs;
  isLoading: boolean;
  isSaving: boolean;
  presetLabel: string;
  updatePrefs: (patch: Partial<WorkspacePrefs> | ((prev: WorkspacePrefs) => WorkspacePrefs)) => void;
  applyPreset: (id: Exclude<WorkspacePresetId, "custom">) => void;
  toggleUiV2: (next: boolean) => void;
  setStepReturn: (ret: StepReturn | null) => void;
}

const WorkspacePrefsContext = createContext<WorkspacePrefsContextValue | null>(null);

export function WorkspacePrefsProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [uiV2, setUiV2] = useState<boolean>(() => {
    if (typeof document !== "undefined" && document.documentElement.dataset.ui === "v2") return true;
    try {
      return localStorage.getItem(FLAG_CACHE_KEY) === "1";
    } catch {
      return false;
    }
  });
  const [prefs, setPrefs] = useState<WorkspacePrefs>(readCachedPrefs);
  const saveSeqRef = useRef(0);

  const query = useQuery({
    queryKey: uiPrefsKeys.all,
    queryFn: getUiPrefs,
    staleTime: 30_000,
    retry: false,
  });

  useEffect(() => {
    if (!query.data) return;
    setUiV2(query.data.ui_v2);
    try {
      localStorage.setItem(FLAG_CACHE_KEY, query.data.ui_v2 ? "1" : "0");
    } catch {
      // ignore
    }
    const serverPrefs = query.data.prefs;
    if (serverPrefs && Object.keys(serverPrefs).length > 0) {
      const normalized = normalizePrefs(serverPrefs);
      setPrefs(normalized);
      writeCachedPrefs(normalized);
    }
  }, [query.data]);

  useEffect(() => {
    syncDocumentTheme(uiV2, prefs.accent);
  }, [uiV2, prefs.accent]);

  const saveMut = useMutation({
    mutationFn: ({ next, seq }: { next: WorkspacePrefs; seq: number }) =>
      saveUiPrefs(next as unknown as Record<string, unknown>).then((res) => ({ res, seq })),
    onSuccess: ({ res, seq }) => {
      if (seq === saveSeqRef.current) {
        qc.setQueryData(uiPrefsKeys.all, res);
      }
    },
  });

  const flagMut = useMutation({
    mutationFn: (next: boolean) => setUiFlag(next),
    onSuccess: (res: UiPrefsState) => {
      qc.setQueryData(uiPrefsKeys.all, res);
    },
  });

  const updatePrefs = useCallback(
    (patch: Partial<WorkspacePrefs> | ((prev: WorkspacePrefs) => WorkspacePrefs)) => {
      setPrefs((prev) => {
        const next = typeof patch === "function" ? patch(prev) : { ...prev, ...patch };
        writeCachedPrefs(next);
        const seq = ++saveSeqRef.current;
        saveMut.mutate({ next, seq });
        return next;
      });
    },
    [saveMut],
  );

  const applyPreset = useCallback(
    (id: Exclude<WorkspacePresetId, "custom">) => {
      const def = WORKSPACE_PRESETS.find((p) => p.id === id);
      if (!def) return;
      updatePrefs((prev) => ({
        ...prev,
        preset: def.id,
        guideGoal: def.id,
        menuMode: def.menuMode,
        editorMode: def.editorMode,
        hiddenNav: [],
        hiddenProjectTabs: [],
        pinnedProjectTabs: [...def.pinnedProjectTabs],
        pinnedVideoTypes: [...def.pinnedVideoTypes],
      }));
    },
    [updatePrefs],
  );

  const toggleUiV2 = useCallback(
    (next: boolean) => {
      setUiV2(next);
      try {
        localStorage.setItem(FLAG_CACHE_KEY, next ? "1" : "0");
      } catch {
        // ignore
      }
      syncDocumentTheme(next, prefs.accent);
      flagMut.mutate(next);
    },
    [flagMut, prefs.accent],
  );

  const setStepReturn = useCallback(
    (ret: StepReturn | null) => {
      updatePrefs({ stepReturn: ret });
    },
    [updatePrefs],
  );

  const presetLabel = useMemo(() => {
    if (prefs.preset === "custom") return "Свой";
    if (prefs.preset === "all") return prefs.menuMode === "all" ? "Всё" : "Главное";
    const found = WORKSPACE_PRESETS.find((p) => p.id === prefs.preset);
    if (!found) return prefs.menuMode === "all" ? "Всё" : "Главное";
    return prefs.menuMode === "all" ? `${found.shortLabel} · Всё` : found.shortLabel;
  }, [prefs.preset, prefs.menuMode]);

  const value = useMemo<WorkspacePrefsContextValue>(
    () => ({
      uiV2,
      prefs,
      isLoading: query.isLoading,
      isSaving: saveMut.isPending || flagMut.isPending,
      presetLabel,
      updatePrefs,
      applyPreset,
      toggleUiV2,
      setStepReturn,
    }),
    [uiV2, prefs, query.isLoading, saveMut.isPending, flagMut.isPending, presetLabel, updatePrefs, applyPreset, toggleUiV2, setStepReturn],
  );

  return <WorkspacePrefsContext.Provider value={value}>{children}</WorkspacePrefsContext.Provider>;
}

export function useWorkspacePrefs(): WorkspacePrefsContextValue {
  const ctx = useContext(WorkspacePrefsContext);
  if (!ctx) {
    return {
      uiV2: typeof document !== "undefined" && document.documentElement.dataset.ui === "v2",
      prefs: DEFAULT_WORKSPACE_PREFS,
      isLoading: false,
      isSaving: false,
      presetLabel: "Главное",
      updatePrefs: () => undefined,
      applyPreset: () => undefined,
      toggleUiV2: () => undefined,
      setStepReturn: () => undefined,
    };
  }
  return ctx;
}
