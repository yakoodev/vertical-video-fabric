// «Музыка»: песня из нескольких дорожек (инструмент + ручки + эффекты + громкость/панорама/M/S, ноты, автоматизация
// ручек) → сервер сводит её модулем VST в один файл библиотеки (app/audio_plugins_api.py), слой хранит песню в
// props.vst.song и открывается снова. Ноты правятся пиано-роллом, барабаны — строками со своими звуками из паков.
// «▶» — послушать всю песню или выбранную дорожку (временный mp3, не в библиотеке); MIDI — импорт/экспорт дорожки.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import {
  audioPluginsApi,
  type NotesPattern,
  type PluginRenderResult,
  type Song,
  type SongTrack,
} from "@/api/audioPlugins";
import { useToast } from "@/components/Toast";
import { AutomationLanes } from "./AutomationLanes";
import { PianoRoll } from "./PianoRoll";
import { SamplePicker } from "./SamplePicker";
import { TrackList } from "./TrackList";
import {
  MAX_BARS,
  MAX_TRACKS,
  SNAPS,
  chromaticRows,
  clamp,
  cleanSong,
  downloadBase64,
  drumRows,
  instrumentPlugin,
  isDrums,
  newTrack,
  nextDrumPitch,
  presetOf,
  sampleName,
  songEndBeat,
  songFromLayer,
  type RollRow,
} from "./songModel";

type Props = {
  initialSong?: Song | null;
  /** Старый рисунок «Нот» (сетка 16 шагов) — откроется песней из одной дорожки. */
  initialPattern?: NotesPattern | null;
  clipId?: number | null;
  onDone: (result: PluginRenderResult, song: Song, label: string) => void;
  onClose: () => void;
  doneLabel?: string;
};

type Playing = { url: string; track: string | null; tempo: number };

export function MusicDialog({ initialSong, initialPattern, clipId, onDone, onClose, doneLabel = "Вставить в клип" }: Props) {
  const toast = useToast();
  const catalog = useQuery({ queryKey: ["audio-plugins"], queryFn: () => audioPluginsApi.list(), staleTime: 300_000 });
  const cat = catalog.data;
  const [song, setSong] = useState<Song>(() => songFromLayer(initialSong, initialPattern, cat));
  const [selected, setSelected] = useState<string>(() => song.tracks[0]?.id ?? "");
  const [snap, setSnap] = useState(0.25);
  const [ppb, setPpb] = useState(56);
  const [scrollX, setScrollX] = useState(0);
  const [busy, setBusy] = useState<"preview" | "render" | "midi" | null>(null);
  const [playing, setPlaying] = useState<Playing | null>(null);
  const [loop, setLoop] = useState(true);
  const [playhead, setPlayhead] = useState<number | null>(null);
  const [extraRows, setExtraRows] = useState<Record<string, number[]>>({});
  const [picker, setPicker] = useState<RollRow | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);
  const fileInput = useRef<HTMLInputElement | null>(null);

  // Каталог пришёл позже открытия: имена дорожек по умолчанию — подписями пресетов.
  const named = useRef(false);
  useEffect(() => {
    if (!cat || named.current) return;
    named.current = true;
    if (!initialSong && !initialPattern?.grid?.length) setSong((s) => ({ ...s, tracks: s.tracks.map((t) => ({ ...t, name: newTrack(cat, t.preset ?? undefined).name })) }));
  }, [cat, initialSong, initialPattern]);

  const track = song.tracks.find((t) => t.id === selected) ?? song.tracks[0];
  // Новый ролл открывается с начала — дорожки автоматизации тоже.
  useEffect(() => setScrollX(0), [track?.id]);
  const drums = track ? isDrums(cat, track) : false;
  const preset = track ? presetOf(cat, track) : undefined;
  const rows = useMemo(() => (track && drums ? drumRows(cat, track, extraRows[track.id]) : chromaticRows()), [track, drums, cat, extraRows]);

  const setTrack = useCallback(
    (patch: Partial<SongTrack>) => setSong((s) => ({ ...s, tracks: s.tracks.map((t) => (t.id === selected ? { ...t, ...patch } : t)) })),
    [selected],
  );

  // Воспроизведение: курсор по audio.currentTime.
  const stop = useCallback(() => {
    audio.current?.pause();
    audio.current = null;
    setPlaying(null);
    setPlayhead(null);
  }, []);
  useEffect(() => () => audio.current?.pause(), []);
  useEffect(() => {
    if (!playing) return;
    let raf = 0;
    const tick = () => {
      const a = audio.current;
      if (a) {
        const beat = (a.currentTime * playing.tempo) / 60;
        setPlayhead(beat <= song.bars * 4 + 0.01 ? beat : null);
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, song.bars]);
  useEffect(() => {
    if (audio.current) audio.current.loop = loop;
  }, [loop]);

  const audible = (s: Song, only: string | null) => {
    const solo = s.tracks.some((t) => t.solo);
    return s.tracks.filter((t) => (only ? t.id === only : !t.mute && (!solo || t.solo)) && t.notes.some((n) => n.start < s.bars * 4));
  };

  const preview = async (only: string | null) => {
    if (playing && playing.track === only) {
      stop();
      return;
    }
    if (!audible(song, only).length) {
      toast.error(only ? "На дорожке нет нот в пределах песни" : "Нечего играть: нет нот на слышимых дорожках");
      return;
    }
    stop();
    setBusy("preview");
    try {
      const res = await audioPluginsApi.songPreview({ song: cleanSong(song), track: only });
      const a = new Audio(res.url);
      a.loop = loop;
      a.onended = () => stop();
      audio.current = a;
      setPlaying({ url: res.url, track: only, tempo: song.tempo });
      await a.play().catch(() => {
        toast.error("Браузер не дал включить звук");
        stop();
      });
      const warn = res.report?.warnings ?? [];
      if (warn.length) toast.push(warn[0]);
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Не удалось сыграть");
    } finally {
      setBusy(null);
    }
  };

  const render = async () => {
    if (!audible(song, null).length) {
      toast.error("Нечего сводить: нет нот на слышимых дорожках");
      return;
    }
    stop();
    setBusy("render");
    try {
      const clean = cleanSong(song);
      const names = clean.tracks.filter((t) => !t.mute).map((t) => t.name);
      const label = `Музыка: ${names.slice(0, 3).join(", ")}${names.length > 3 ? "…" : ""}`.slice(0, 120);
      const res = await audioPluginsApi.song({ song: clean, label, clip_id: clipId ?? null });
      const warn = res.report?.warnings ?? [];
      onDone(res, clean, label);
      toast.success(`Готово: ${res.duration.toFixed(1)} с${res.cached ? " (уже было сведено)" : ""}${warn.length ? ` · ${warn[0]}` : ""}`);
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Не удалось свести музыку");
    } finally {
      setBusy(null);
    }
  };

  const importMidi = async (file: File) => {
    setBusy("midi");
    try {
      const res = await audioPluginsApi.midiImport(file);
      if (!res.tracks.length) {
        toast.error("В файле нет нот");
        return;
      }
      const keys = cat?.presets.instrument.some((p) => p.id === "dexed-epiano") ? "dexed-epiano" : "surge-pluck";
      const added: SongTrack[] = res.tracks.map((t) => ({
        ...newTrack(cat, t.drums ? "drums" : keys, t.notes),
        name: (t.name || (t.drums ? "Барабаны" : `MIDI ${t.channel + 1}`)).slice(0, 60),
      }));
      setSong((s) => {
        // Пустая дорожка по умолчанию — заменить, а не копить.
        const keep = s.tracks.filter((t) => t.notes.length || (t.automation ?? []).length || s.tracks.length > 1);
        const tracks = [...keep, ...added].slice(0, MAX_TRACKS);
        const end = Math.max(songEndBeat({ ...s, tracks }), 4);
        return { tempo: res.tempo ? clamp(Math.round(res.tempo), 30, 300) : s.tempo, bars: clamp(Math.max(s.bars, Math.ceil(end / 4)), 1, MAX_BARS), tracks };
      });
      setSelected(added[0].id);
      const dropped = song.tracks.length + added.length > MAX_TRACKS;
      toast.success(`Из MIDI: дорожек ${added.length}${res.tempo ? `, темп ${Math.round(res.tempo)}` : ""}${dropped ? ` (больше ${MAX_TRACKS} не влезло)` : ""}`);
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "MIDI не прочитался");
    } finally {
      setBusy(null);
    }
  };

  const exportMidi = async () => {
    if (!track?.notes.length) {
      toast.error("На дорожке нет нот");
      return;
    }
    setBusy("midi");
    try {
      const res = await audioPluginsApi.midiExport({ notes: track.notes, tempo: song.tempo, name: track.name, drums });
      downloadBase64(res.data, res.name);
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "MIDI не собрался");
    } finally {
      setBusy(null);
    }
  };

  const setSample = (pitch: number, ref: string | null) => {
    if (!track) return;
    const samples = { ...(track.samples ?? {}) };
    if (ref) samples[String(pitch)] = ref;
    else delete samples[String(pitch)];
    setTrack({ samples });
  };
  const addDrumRow = () => {
    if (!track) return;
    const p = nextDrumPitch(rows);
    if (p === null) return;
    setExtraRows((x) => ({ ...x, [track.id]: [...(x[track.id] ?? []), p] }));
  };

  const labelWidth = drums ? 168 : 44;
  const seconds = (song.bars * 4 * 60) / song.tempo;
  const instrument = track ? instrumentPlugin(cat, track) : null;

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal music-modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-label="Музыка">
        <div className="notes-head">
          <h3>Музыка</h3>
          <button type="button" className="btn ghost sm" onClick={onClose} aria-label="Закрыть">
            ✕
          </button>
        </div>
        {cat && !cat.available ? <div className="lay-note warn">Модуль VST недоступен (контейнер vst не отвечает) — музыка сейчас не сводится.</div> : null}
        <div className="li-row music-bar">
          <label className="li-num">
            <span>Темп, BPM</span>
            <input className="input" type="number" min={30} max={300} value={song.tempo} onChange={(e) => setSong({ ...song, tempo: clamp(Number(e.target.value) || 120, 30, 300) })} />
          </label>
          <label className="li-num" title="Длина песни и петли">
            <span>Тактов</span>
            <input className="input" type="number" min={1} max={MAX_BARS} value={song.bars} onChange={(e) => setSong({ ...song, bars: clamp(Math.round(Number(e.target.value)) || 1, 1, MAX_BARS) })} />
          </label>
          <label className="li-num">
            <span>Привязка</span>
            <select className="input" value={snap} onChange={(e) => setSnap(Number(e.target.value))}>
              {SNAPS.map((s) => (
                <option key={s.label} value={s.beats}>
                  {s.label}
                </option>
              ))}
            </select>
          </label>
          <div className="music-zoom" role="group" aria-label="Масштаб">
            <button type="button" className="btn ghost sm" onClick={() => setPpb((v) => clamp(Math.round(v / 1.25), 12, 320))} title="Мельче (Ctrl+колесо)">
              −
            </button>
            <button type="button" className="btn ghost sm" onClick={() => setPpb((v) => clamp(Math.round(v * 1.25), 12, 320))} title="Крупнее (Ctrl+колесо)">
              ＋
            </button>
          </div>
          <span className="muted li-note">{seconds.toFixed(1)} с</span>
          <span className="li-grow" />
          <button type="button" className="btn sm" disabled={busy !== null && busy !== "preview"} onClick={() => void preview(null)}>
            {playing && playing.track === null ? "■ Стоп" : busy === "preview" && !playing ? "Считаю…" : "▶ Песня"}
          </button>
          <button type="button" className="btn ghost sm" disabled={!track || (busy !== null && busy !== "preview")} onClick={() => track && void preview(track.id)} title="Только выбранная дорожка">
            {playing && playing.track === track?.id ? "■ Стоп" : "▶ Дорожка"}
          </button>
          <label className="li-switch" title="Играть по кругу">
            <input type="checkbox" checked={loop} onChange={(e) => setLoop(e.target.checked)} /> Петля
          </label>
        </div>
        <div className="music-body">
          <aside className="music-side">
            <TrackList song={song} catalog={cat} selected={track?.id ?? ""} onSelect={setSelected} onTracks={(tracks) => setSong({ ...song, tracks })} busy={busy !== null} />
            <div className="music-midi">
              <button type="button" className="btn ghost sm" disabled={busy !== null} onClick={() => fileInput.current?.click()} title="Дорожки из .mid (канал 10 — барабаны)">
                MIDI → дорожки
              </button>
              <button type="button" className="btn ghost sm" disabled={busy !== null || !track?.notes.length} onClick={() => void exportMidi()} title="Ноты выбранной дорожки в .mid">
                Дорожка → MIDI
              </button>
              <input
                ref={fileInput}
                type="file"
                accept=".mid,.midi,audio/midi"
                hidden
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  e.target.value = "";
                  if (f) void importMidi(f);
                }}
              />
            </div>
          </aside>
          <section className="music-main">
            {track ? (
              <>
                <div className="li-row music-roll-head">
                  <span className="music-roll-title">{track.name}</span>
                  <span className="muted li-note">
                    {drums
                      ? "Клик — удар, правая кнопка — убрать. Звук строки — кнопка слева."
                      : "Клик — нота, тянуть — длина/сдвиг, правый край — длина, Shift — выделить ещё, Delete — удалить."}
                  </span>
                  <span className="li-grow" />
                  {drums ? (
                    <button type="button" className="btn ghost sm" onClick={addDrumRow}>
                      ＋ Строка
                    </button>
                  ) : null}
                  {track.notes.length ? (
                    <button type="button" className="btn ghost sm" onClick={() => setTrack({ notes: [] })}>
                      Очистить
                    </button>
                  ) : null}
                </div>
                <PianoRoll
                  key={track.id}
                  notes={track.notes}
                  onChange={(notes) => setTrack({ notes })}
                  rows={rows}
                  drums={drums}
                  bars={song.bars}
                  snap={snap}
                  ppb={ppb}
                  onZoom={setPpb}
                  playhead={playhead !== null && (playing?.track === null || playing?.track === track.id) ? playhead : null}
                  labelWidth={labelWidth}
                  onScrollX={setScrollX}
                  focusPitch={preset?.default_root ?? 60}
                  renderLabel={
                    drums
                      ? (r) => (
                          <span className="pr-drum-label">
                            <span className="pr-drum-name" title={`нота ${r.pitch}`}>
                              {r.label}
                            </span>
                            <button type="button" className={`pr-sample${r.sample ? " on" : ""}`} onClick={() => setPicker(r)} title={r.sample ?? "встроенный синтез"}>
                              {r.sample ? sampleName(r.sample) : "синтез"}
                            </button>
                          </span>
                        )
                      : undefined
                  }
                />
                <AutomationLanes
                  track={track}
                  instrument={instrument}
                  preset={preset}
                  catalog={cat}
                  onChange={(automation) => setTrack({ automation })}
                  ppb={ppb}
                  bars={song.bars}
                  snap={snap}
                  scrollX={scrollX}
                  labelWidth={labelWidth}
                  playhead={playhead !== null && (playing?.track === null || playing?.track === track.id) ? playhead : null}
                />
              </>
            ) : null}
          </section>
        </div>
        <div className="li-row notes-actions">
          <span className="muted li-note">
            Дорожек {song.tracks.length}, нот {song.tracks.reduce((n, t) => n + t.notes.length, 0)}. Сведение — один звуковой слой; открыть снова — «Изменить музыку» у слоя.
          </span>
          <span className="li-grow" />
          <button type="button" className="btn primary sm" disabled={busy !== null || !song.tracks.length} onClick={() => void render()}>
            {busy === "render" ? "Свожу…" : doneLabel}
          </button>
        </div>
        {picker && track ? (
          <SamplePicker
            title={picker.label}
            current={track.samples?.[String(picker.pitch)]}
            onClose={() => setPicker(null)}
            onPick={(ref) => {
              setSample(picker.pitch, ref);
              setPicker(null);
            }}
          />
        ) : null}
      </div>
    </div>
  );
}
