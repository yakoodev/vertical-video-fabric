// Дорожки «Музыки»: имя, инструмент (пресет или VST3-инструмент), громкость, панорама, M/S, копия, удалить.
// У выбранной — «Ручки» инструмента и цепочка эффектов. Удаление шага эффектов сдвигает ссылки автоматизации fx:N.
import { useState } from "react";
import type { ChainStep, PluginCatalog, Song, SongTrack } from "@/api/audioPlugins";
import { ChainEditor, Knobs } from "./pluginControls";
import { MAX_TRACKS, instrumentPlugin, isDrums, newTrack, trackId, trackName } from "./songModel";

type Props = {
  song: Song;
  catalog?: PluginCatalog;
  selected: string;
  onSelect: (id: string) => void;
  onTracks: (tracks: SongTrack[]) => void;
  busy: boolean;
};

/** Шаги цепочки после удаления шага ``removed``: автоматизация fx:N сдвигается, на удалённый — пропадает. */
function remapLanes(track: SongTrack, removed: number | undefined): SongTrack["automation"] {
  if (removed === undefined || !track.automation) return track.automation;
  const out = [];
  for (const lane of track.automation) {
    const m = /^fx:(\d+)$/.exec(lane.target);
    if (!m) {
      out.push(lane);
      continue;
    }
    const k = Number(m[1]);
    if (k === removed) continue;
    out.push(k > removed ? { ...lane, target: `fx:${k - 1}` } : lane);
  }
  return out;
}

export function TrackList({ song, catalog, selected, onSelect, onTracks, busy }: Props) {
  const [panel, setPanel] = useState<"knobs" | "fx" | null>(null);
  const tracks = song.tracks;
  const anySolo = tracks.some((t) => t.solo);
  const instruments = (catalog?.plugins ?? []).filter((p) => p.kind === "instrument" && p.source !== "builtin");
  const set = (id: string, patch: Partial<SongTrack>) => onTracks(tracks.map((t) => (t.id === id ? { ...t, ...patch } : t)));

  const setInstrument = (t: SongTrack, value: string) => {
    const [kind, id] = [value.slice(0, value.indexOf(":")), value.slice(value.indexOf(":") + 1)];
    const preset = kind === "preset" ? id : null;
    const plugin = kind === "plugin" ? id : null;
    const auto = (t.automation ?? []).filter((l) => l.target !== "instrument");
    const renamed = t.name === trackName(catalog, t.preset, t.plugin) ? trackName(catalog, preset, plugin) : t.name;
    const next: SongTrack = { ...t, preset, plugin, params: {}, automation: auto, name: renamed };
    if (!isDrums(catalog, next)) delete next.samples;
    onTracks(tracks.map((x) => (x.id === t.id ? next : x)));
  };

  const add = () => {
    const t = newTrack(catalog);
    onTracks([...tracks, t]);
    onSelect(t.id);
  };
  const duplicate = (t: SongTrack) => {
    const copy: SongTrack = { ...structuredClone(t), id: trackId(), name: `${t.name} (копия)`, solo: false };
    const i = tracks.findIndex((x) => x.id === t.id);
    onTracks([...tracks.slice(0, i + 1), copy, ...tracks.slice(i + 1)]);
    onSelect(copy.id);
  };
  const remove = (t: SongTrack) => {
    const rest = tracks.filter((x) => x.id !== t.id);
    onTracks(rest);
    if (selected === t.id && rest[0]) onSelect(rest[0].id);
  };

  const cur = tracks.find((t) => t.id === selected);
  const curPlugin = cur ? instrumentPlugin(catalog, cur) : null;

  return (
    <div className="music-tracks">
      {tracks.map((t) => {
        const value = t.preset ? `preset:${t.preset}` : `plugin:${t.plugin ?? ""}`;
        const silent = t.mute || (anySolo && !t.solo);
        return (
          <div
            key={t.id}
            className={`music-track${t.id === selected ? " on" : ""}${silent ? " silent" : ""}`}
            onPointerDown={() => t.id !== selected && onSelect(t.id)}
          >
            <div className="music-track-row">
              <input className="input music-track-name" value={t.name} maxLength={60} onChange={(e) => set(t.id, { name: e.target.value })} aria-label="Имя дорожки" />
              <span className="muted mono music-track-count" title="Нот на дорожке">
                {t.notes.length}
              </span>
              <button type="button" className={`btn ghost sm music-ms${t.mute ? " on" : ""}`} title="Заглушить" aria-pressed={Boolean(t.mute)} onClick={() => set(t.id, { mute: !t.mute })}>
                M
              </button>
              <button type="button" className={`btn ghost sm music-ms${t.solo ? " on solo" : ""}`} title="Только эта (соло)" aria-pressed={Boolean(t.solo)} onClick={() => set(t.id, { solo: !t.solo })}>
                S
              </button>
            </div>
            <select className="input" value={value} disabled={busy} onChange={(e) => setInstrument(t, e.target.value)} aria-label="Инструмент">
              <optgroup label="Пресеты">
                {(catalog?.presets.instrument ?? []).map((p) => (
                  <option key={p.id} value={`preset:${p.id}`} title={p.description}>
                    {p.label}
                  </option>
                ))}
              </optgroup>
              {instruments.length ? (
                <optgroup label="VST3-инструменты">
                  {instruments.map((p) => (
                    <option key={p.id} value={`plugin:${p.id}`} title={p.license}>
                      {p.label}
                    </option>
                  ))}
                </optgroup>
              ) : null}
              {t.preset && !catalog?.presets.instrument.some((p) => p.id === t.preset) ? <option value={value}>{t.preset}</option> : null}
            </select>
            <div className="music-track-row">
              <label className="music-slider" title={`Громкость ${Math.round(t.volume * 100)}%`}>
                <span>Гр.</span>
                <input type="range" min={0} max={2} step={0.01} value={t.volume} onChange={(e) => set(t.id, { volume: Number(e.target.value) })} onDoubleClick={() => set(t.id, { volume: 1 })} />
              </label>
              <label className="music-slider" title={`Панорама ${t.pan === 0 ? "центр" : t.pan < 0 ? `лево ${Math.round(-t.pan * 100)}` : `право ${Math.round(t.pan * 100)}`}`}>
                <span>Пан.</span>
                <input type="range" min={-1} max={1} step={0.01} value={t.pan} onChange={(e) => set(t.id, { pan: Number(e.target.value) })} onDoubleClick={() => set(t.id, { pan: 0 })} />
              </label>
            </div>
            {t.id === selected ? (
              <div className="music-track-row">
                <button type="button" className={`btn ghost sm${panel === "knobs" ? " on" : ""}`} onClick={() => setPanel(panel === "knobs" ? null : "knobs")}>
                  Ручки
                </button>
                <button type="button" className={`btn ghost sm${panel === "fx" ? " on" : ""}`} onClick={() => setPanel(panel === "fx" ? null : "fx")}>
                  Эффекты{t.chain?.length ? ` · ${t.chain.length}` : ""}
                </button>
                <span className="li-grow" />
                <button type="button" className="btn ghost sm" title="Копия дорожки" disabled={tracks.length >= MAX_TRACKS} onClick={() => duplicate(t)}>
                  ⧉
                </button>
                <button type="button" className="btn ghost sm" title="Удалить дорожку" disabled={tracks.length <= 1} onClick={() => remove(t)}>
                  ✕
                </button>
              </div>
            ) : null}
          </div>
        );
      })}
      <button type="button" className="btn ghost sm" disabled={busy || tracks.length >= MAX_TRACKS} onClick={add}>
        ＋ Дорожка
      </button>
      {cur && panel === "knobs" ? (
        <div className="music-panel">
          <div className="music-panel-title">Ручки: {cur.name}</div>
          {curPlugin ? (
            <Knobs plugin={curPlugin} values={cur.params ?? {}} onChange={(params) => set(cur.id, { params })} />
          ) : (
            <div className="muted li-note">Выберите инструмент.</div>
          )}
          {cur.params && Object.keys(cur.params).length ? (
            <button type="button" className="btn ghost sm" onClick={() => set(cur.id, { params: {} })}>
              Как в пресете
            </button>
          ) : null}
        </div>
      ) : null}
      {cur && panel === "fx" ? (
        <div className="music-panel">
          <div className="music-panel-title">Эффекты: {cur.name}</div>
          <ChainEditor
            chain={(cur.chain ?? []) as ChainStep[]}
            catalog={catalog}
            disabled={busy}
            onChange={(chain, removed) => set(cur.id, { chain, automation: remapLanes(cur, removed) })}
          />
        </div>
      ) : null}
    </div>
  );
}
