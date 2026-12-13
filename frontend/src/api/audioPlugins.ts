import { api } from "@/api/client";

/**
 * 🎛 VST3-плагины и встроенные обработки (app/audio_plugins.py, app/audio_plugins_api.py): список, ручки,
 * обработка файла цепочкой (результат — новый файл, исходник цел) и ноты → звук.
 */

export type PluginKind = "effect" | "instrument";

export interface AudioPlugin {
  id: string;
  name: string;
  label: string;
  kind: PluginKind;
  source: "builtin" | "bundled" | "user";
  license?: string;
  vendor?: string;
  key?: string[];
  featured?: boolean;
}

export interface VoicePreset {
  id: string;
  label: string;
  description: string;
  plugins: string[];
}

export interface InstrumentPreset {
  id: string;
  label: string;
  plugin: string;
  range: [number, number];
  default_root: number;
  drums: boolean;
}

export interface PluginCatalog {
  available: boolean;
  dirs: string[];
  user_dir: string;
  plugins: AudioPlugin[];
  problems: string[];
  presets: { voice: VoicePreset[]; instrument: InstrumentPreset[]; drum_rows: { pitch: number; label: string }[] };
}

export interface PluginParam {
  name: string;
  kind: "number" | "bool" | "choice" | "text";
  value?: number | string | boolean | null;
  min?: number | null;
  max?: number | null;
  step?: number | null;
  unit?: string;
  options?: string[];
  text?: string;
}

export interface PluginDescription {
  id: string;
  label: string;
  key: string[];
  instrument?: boolean;
  params: PluginParam[];
}

/** Шаг цепочки: плагин с ручками или пресет голоса. */
export type ChainStep = {
  plugin?: string;
  preset?: string;
  params?: Record<string, number | string | boolean>;
  bypass?: boolean;
  mix?: number;
};

/** Сетка нот: строка — высота (MIDI), шаги — шестнадцатые одного такта (0…15). */
export type GridRow = { pitch: number; steps: number[] };

/** Рисунок нот слоя (props.vst.pattern) — чтобы открыть «Ноты» снова. */
export type NotesPattern = { preset?: string; tempo?: number; bars?: number; root?: number; grid?: GridRow[] };

/** props.vst слоя-звука. */
export type LayerVst = {
  source?: string;
  rendered?: string;
  chain?: ChainStep[];
  bypass?: boolean;
  pattern?: NotesPattern;
};

export interface PluginRenderResult {
  ok: boolean;
  asset_id: number;
  url?: string;
  duration: number;
  cached: boolean;
  report?: { plugins?: string[]; warnings?: string[]; peak_db?: number | null; seconds?: number };
}

export const audioPluginsApi = {
  list: (all = false) => api.get<PluginCatalog>(`/api/audio-plugins${all ? "?all=true" : ""}`),
  describe: (plugin: string) => api.get<PluginDescription>(`/api/audio-plugins/describe?plugin=${encodeURIComponent(plugin)}`),
  apply: (body: { asset_id: string | number; chain: ChainStep[]; tail?: number; clip_id?: number | null }) =>
    api.post<PluginRenderResult>("/api/audio-plugins/apply", body),
  notes: (body: { preset: string; grid: GridRow[]; tempo: number; bars: number; clip_id?: number | null; label?: string }) =>
    api.post<PluginRenderResult>("/api/audio-plugins/notes", body),
};

/** Подпись шага цепочки для списка. */
export function stepLabel(step: ChainStep, catalog?: PluginCatalog): string {
  if (step.preset) return catalog?.presets.voice.find((p) => p.id === step.preset)?.label ?? step.preset;
  const plugin = catalog?.plugins.find((p) => p.id === step.plugin);
  return plugin?.label ?? step.plugin?.split(":").pop() ?? "?";
}

const NOTE_NAMES = ["До", "До♯", "Ре", "Ре♯", "Ми", "Фа", "Фа♯", "Соль", "Соль♯", "Ля", "Ля♯", "Си"];

/** 60 → «До4». */
export function noteName(pitch: number): string {
  return `${NOTE_NAMES[pitch % 12]}${Math.floor(pitch / 12) - 1}`;
}
