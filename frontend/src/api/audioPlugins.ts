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
  description?: string;
  /** Пресет сам раскладывает аккорды арпеджио (surge-arp). */
  arp?: boolean;
  /** Ручки, которые имеет смысл автоматизировать (первыми в списке). */
  automatable?: string[];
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

/** Нота: start/dur — в долях (четверть = 1), vel 1…127. */
export type SongNote = { pitch: number; start: number; dur: number; vel: number };

/** Точка автоматизации: доля → значение ручки (в её единицах), между точками — линейно. */
export type AutomationPoint = { beat: number; value: number };

/** Дорожка автоматизации: ручка инструмента (target "instrument") или шага эффектов дорожки ("fx:0", "fx:1"…). */
export type AutomationLane = { target: string; param: string; points: AutomationPoint[] };

/**
 * Дорожка «Музыки»: инструмент (пресет или VST3-плагин + ручки), цепочка эффектов, громкость/панорама,
 * mute/solo, ноты, автоматизация ручек. У барабанов (preset drums) samples — свой звук на строку:
 * {"36": "sfx:пак/файл.wav" | "<asset_id>"}; строки без сэмпла звучат синтезом.
 */
export type SongTrack = {
  id: string;
  name: string;
  preset?: string | null;
  plugin?: string | null;
  params?: Record<string, number | string | boolean>;
  chain?: ChainStep[];
  /** Громкость 0…2 (1 — как есть). */
  volume: number;
  /** Панорама −1 (лево) … 1 (право). */
  pan: number;
  mute?: boolean;
  solo?: boolean;
  notes: SongNote[];
  automation?: AutomationLane[];
  samples?: Record<string, string>;
};

/** Песня «Музыки» (props.vst.song слоя): темп, длина в тактах 4/4 (она же длина петли), дорожки. */
export type Song = { tempo: number; bars: number; tracks: SongTrack[] };

/** props.vst слоя-звука. */
export type LayerVst = {
  source?: string;
  rendered?: string;
  chain?: ChainStep[];
  bypass?: boolean;
  pattern?: NotesPattern;
  song?: Song;
};

export interface SongPreview {
  ok: boolean;
  /** Временный mp3 для прослушивания (не в библиотеке). */
  url: string;
  duration: number;
  cached: boolean;
  report?: SongReport;
}

export interface SongReport {
  tracks?: { id: string; name: string; plugins: string[]; peak_db: number | null; warnings: string[] }[];
  warnings?: string[];
  peak_db?: number | null;
  seconds?: number;
}

export interface MidiImport {
  tempo: number | null;
  tracks: { name: string; channel: number; drums: boolean; notes: SongNote[] }[];
}

export interface PluginRenderResult {
  ok: boolean;
  asset_id: number;
  url?: string;
  duration: number;
  cached: boolean;
  report?: { plugins?: string[]; warnings?: string[]; peak_db?: number | null; seconds?: number } & SongReport;
}

export const audioPluginsApi = {
  list: (all = false) => api.get<PluginCatalog>(`/api/audio-plugins${all ? "?all=true" : ""}`),
  describe: (plugin: string) => api.get<PluginDescription>(`/api/audio-plugins/describe?plugin=${encodeURIComponent(plugin)}`),
  apply: (body: { asset_id: string | number; chain: ChainStep[]; tail?: number; clip_id?: number | null }) =>
    api.post<PluginRenderResult>("/api/audio-plugins/apply", body),
  notes: (body: { preset: string; grid: GridRow[]; tempo: number; bars: number; clip_id?: number | null; label?: string }) =>
    api.post<PluginRenderResult>("/api/audio-plugins/notes", body),
  /** Прослушать песню (или одну дорожку — track) без записи в библиотеку. */
  songPreview: (body: { song: Song; track?: string | null }) => api.post<SongPreview>("/api/audio-plugins/song/preview", body),
  /** Свести песню в файл библиотеки (mp3); тот же запрос второй раз — тот же файл. */
  song: (body: { song: Song; label?: string; clip_id?: number | null }) => api.post<PluginRenderResult>("/api/audio-plugins/song", body),
  /** .mid → дорожки нот (по дорожкам/каналам файла; канал 10 — барабаны). */
  midiImport: (file: File) => {
    const data = new FormData();
    data.append("file", file);
    return api.form<MidiImport>("/api/audio-plugins/midi/import", data);
  },
  /** Ноты дорожки → .mid (base64), имя файла — name. */
  midiExport: (body: { notes: SongNote[]; tempo: number; name?: string; drums?: boolean }) =>
    api.post<{ name: string; data: string }>("/api/audio-plugins/midi/export", body),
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
