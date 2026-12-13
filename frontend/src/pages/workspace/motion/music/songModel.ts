// Модель «Музыки» (props.vst.song слоя): помощники над Song/SongTrack из api/audioPlugins.ts —
// новая дорожка, песня по умолчанию, старый рисунок 16 шагов → песня, сетка привязки, строки барабанов.
import {
  noteName,
  type InstrumentPreset,
  type NotesPattern,
  type PluginCatalog,
  type Song,
  type SongNote,
  type SongTrack,
} from "@/api/audioPlugins";

export const MAX_BARS = 64;
export const MAX_TRACKS = 16;
export const PITCH_LOW = 24;
export const PITCH_HIGH = 96;
export const DEFAULT_PRESET = "surge-pluck";

/** Привязка: доля целой ноты → длина в долях (четверть = 1). */
export const SNAPS: { label: string; beats: number }[] = [
  { label: "1/4", beats: 1 },
  { label: "1/8", beats: 0.5 },
  { label: "1/16", beats: 0.25 },
  { label: "1/32", beats: 0.125 },
];

export const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
export const round3 = (v: number) => Math.round(v * 1000) / 1000;

export function trackId(): string {
  return `t${Math.random().toString(36).slice(2, 8)}`;
}

/** Подпись пресета без значка в начале: «🎸 Бас (Surge XT)» → «Бас (Surge XT)». */
export function plainLabel(label: string): string {
  return label.replace(/^[^\p{L}\p{N}]+\s*/u, "");
}

export function presetOf(catalog: PluginCatalog | undefined, track: SongTrack): InstrumentPreset | undefined {
  return track.preset ? catalog?.presets.instrument.find((p) => p.id === track.preset) : undefined;
}

/** Плагин инструмента дорожки: у пресета — его плагин. */
export function instrumentPlugin(catalog: PluginCatalog | undefined, track: SongTrack): string | null {
  if (track.preset) return presetOf(catalog, track)?.plugin ?? (track.preset === "drums" ? "builtin:Drums" : null);
  return track.plugin ?? null;
}

export function isDrums(catalog: PluginCatalog | undefined, track: SongTrack): boolean {
  if (track.preset === "drums") return true;
  const preset = presetOf(catalog, track);
  return Boolean(preset?.drums) || instrumentPlugin(catalog, track) === "builtin:Drums";
}

export function trackName(catalog: PluginCatalog | undefined, preset: string | null | undefined, plugin?: string | null): string {
  if (preset) {
    const p = catalog?.presets.instrument.find((x) => x.id === preset);
    return p ? plainLabel(p.label) : preset;
  }
  const pl = catalog?.plugins.find((x) => x.id === plugin);
  return pl ? plainLabel(pl.label) : plugin?.split(":").pop() ?? "Дорожка";
}

export function newTrack(catalog: PluginCatalog | undefined, preset: string = DEFAULT_PRESET, notes: SongNote[] = []): SongTrack {
  return { id: trackId(), name: trackName(catalog, preset), preset, plugin: null, params: {}, chain: [], volume: 1, pan: 0, notes };
}

export function defaultSong(catalog?: PluginCatalog): Song {
  return { tempo: 120, bars: 4, tracks: [newTrack(catalog)] };
}

/** Старый рисунок «Нот» (сетка 16 шагов, повтор по тактам, соседние шаги — одна нота) → песня из одной дорожки. */
export function patternToSong(pattern: NotesPattern, catalog?: PluginCatalog): Song {
  const bars = clamp(Math.round(pattern.bars ?? 1), 1, MAX_BARS);
  const notes: SongNote[] = [];
  for (const row of pattern.grid ?? []) {
    const steps = [...new Set(row.steps.filter((s) => s >= 0 && s < 16))].sort((a, b) => a - b);
    const runs: [number, number][] = [];
    for (const s of steps) {
      const last = runs[runs.length - 1];
      if (last && last[1] === s) last[1] = s + 1;
      else runs.push([s, s + 1]);
    }
    for (let bar = 0; bar < bars; bar++) {
      for (const [a, b] of runs) notes.push({ pitch: row.pitch, start: (bar * 16 + a) * 0.25, dur: (b - a) * 0.25, vel: 100 });
    }
  }
  const preset = pattern.preset ?? DEFAULT_PRESET;
  return { tempo: pattern.tempo ?? 120, bars, tracks: [newTrack(catalog, preset, notes)] };
}

/** Песня из слоя: новая (song), старая (pattern) или по умолчанию; поля, которых нет, — умолчаниями. */
export function songFromLayer(song: Song | null | undefined, pattern: NotesPattern | null | undefined, catalog?: PluginCatalog): Song {
  if (song?.tracks?.length) {
    return {
      tempo: song.tempo || 120,
      bars: clamp(song.bars || 4, 1, MAX_BARS),
      tracks: song.tracks.map((t) => ({
        ...t,
        id: t.id || trackId(),
        name: t.name || trackName(catalog, t.preset, t.plugin),
        volume: t.volume ?? 1,
        pan: t.pan ?? 0,
        notes: t.notes ?? [],
      })),
    };
  }
  if (pattern?.grid?.length) return patternToSong(pattern, catalog);
  return defaultSong(catalog);
}

/** Перед отправкой: дорожки автоматизации без точек не нужны, пустые поля — прочь. */
export function cleanSong(song: Song): Song {
  return {
    tempo: song.tempo,
    bars: song.bars,
    tracks: song.tracks.map((t) => {
      const out: SongTrack = { ...t, notes: t.notes.map((n) => ({ pitch: n.pitch, start: round3(n.start), dur: round3(n.dur), vel: Math.round(n.vel) })) };
      const lanes = (t.automation ?? []).filter((l) => l.points.length > 0 && l.param);
      if (lanes.length) out.automation = lanes;
      else delete out.automation;
      if (!t.chain?.length) delete out.chain;
      if (!t.samples || !Object.keys(t.samples).length) delete out.samples;
      if (!t.mute) delete out.mute;
      if (!t.solo) delete out.solo;
      return out;
    }),
  };
}

export function songEndBeat(song: Song): number {
  let end = 0;
  for (const t of song.tracks) for (const n of t.notes) end = Math.max(end, n.start + n.dur);
  return end;
}

/** Строка ролла: высота ноты и подпись. */
export type RollRow = { pitch: number; label: string; sample?: string };

/** Хроматические строки сверху вниз (высокие выше). */
export function chromaticRows(): RollRow[] {
  const out: RollRow[] = [];
  for (let p = PITCH_HIGH; p >= PITCH_LOW; p--) out.push({ pitch: p, label: noteName(p) });
  return out;
}

/** Ноты General MIDI для новых строк барабанов (после стандартных). */
const EXTRA_DRUM_PITCHES = [37, 41, 43, 45, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 59, 60, 61, 62, 63, 64, 69, 70, 75, 76, 77];
const GM_DRUM_NAMES: Record<number, string> = {
  35: "Бочка 2", 36: "Бочка", 37: "Римшот", 38: "Малый", 39: "Хлопок", 40: "Малый 2", 41: "Том низ", 42: "Хэт закр.",
  43: "Том низ 2", 44: "Хэт педаль", 45: "Том сред.", 46: "Хэт откр.", 47: "Том сред. 2", 48: "Том верх", 49: "Крэш",
  50: "Том верх 2", 51: "Райд", 52: "Чайна", 53: "Райд-колокол", 54: "Бубен", 55: "Сплэш", 56: "Ковбелл", 57: "Крэш 2",
  59: "Райд 2", 60: "Бонго верх", 61: "Бонго низ", 62: "Конга", 63: "Конга откр.", 64: "Конга низ", 69: "Кабаса",
  70: "Маракас", 75: "Клавес", 76: "Вудблок", 77: "Вудблок низ",
};

export function drumName(pitch: number): string {
  return GM_DRUM_NAMES[pitch] ?? noteName(pitch);
}

/** Строки барабанов: стандартные + все высоты с нотами/сэмплами + добавленные вручную; сверху вниз — высокие выше. */
export function drumRows(catalog: PluginCatalog | undefined, track: SongTrack, extra: number[] = []): RollRow[] {
  const labels = new Map<number, string>((catalog?.presets.drum_rows ?? []).map((r) => [r.pitch, r.label]));
  const pitches = new Set<number>(labels.keys());
  for (const n of track.notes) pitches.add(n.pitch);
  for (const k of Object.keys(track.samples ?? {})) pitches.add(Number(k));
  for (const p of extra) pitches.add(p);
  return [...pitches]
    .filter((p) => Number.isFinite(p))
    .sort((a, b) => b - a)
    .map((p) => ({ pitch: p, label: labels.get(p) ?? drumName(p), sample: track.samples?.[String(p)] }));
}

export function nextDrumPitch(rows: RollRow[]): number | null {
  const used = new Set(rows.map((r) => r.pitch));
  return EXTRA_DRUM_PITCHES.find((p) => !used.has(p)) ?? null;
}

/** Короткое имя сэмпла по ссылке «sfx:пак/папка/файл.wav» или номеру файла. */
export function sampleName(ref: string): string {
  const tail = ref.split("/").pop() ?? ref;
  return /^\d+$/.test(ref) ? `файл ${ref}` : tail.replace(/\.[a-z0-9]+$/i, "");
}

/** base64 → скачивание файла. */
export function downloadBase64(data: string, name: string, mime = "audio/midi") {
  const bin = atob(data);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const url = URL.createObjectURL(new Blob([bytes], { type: mime }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 2000);
}
