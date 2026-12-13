// Свой звук строки барабанов: выбор из паков звуков (sfx) — как во вкладке «Звуки» библиотеки. «Синтез» —
// строка звучит встроенной драм-машиной.
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { motionApi, packFileUrl, type PackItem } from "@/api/motion";
import { sampleName } from "./songModel";

function packRef(pack: string, item: PackItem) {
  return item.ref || `sfx:${pack}/${item.file}`;
}

export function SamplePicker({
  title,
  current,
  onPick,
  onClose,
}: {
  title: string;
  current?: string;
  onPick: (ref: string | null) => void;
  onClose: () => void;
}) {
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  useEffect(() => {
    const id = window.setTimeout(() => setDebounced(q.trim()), 250);
    return () => window.clearTimeout(id);
  }, [q]);
  const packs = useQuery({ queryKey: ["motion-packs"], queryFn: motionApi.packs, staleTime: 300_000 });
  const sfxPacks = (packs.data ?? []).filter((p) => p.kind === "sfx");
  const [pack, setPack] = useState(() => (current?.startsWith("sfx:") ? current.slice(4).split("/")[0] : ""));
  const activePack = sfxPacks.some((p) => p.id === pack) ? pack : sfxPacks[0]?.id || "";
  const items = useQuery({
    queryKey: ["motion-pack", activePack, debounced],
    queryFn: () => motionApi.pack(activePack, debounced),
    enabled: Boolean(activePack),
  });
  const audio = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  useEffect(() => () => audio.current?.pause(), []);
  const play = (url: string) => {
    audio.current?.pause();
    if (playing === url) {
      setPlaying(null);
      return;
    }
    const a = new Audio(url);
    audio.current = a;
    a.onended = () => setPlaying(null);
    setPlaying(url);
    void a.play().catch(() => setPlaying(null));
  };

  return (
    <div className="modal-backdrop music-sub-backdrop" onClick={onClose}>
      <div className="modal sample-modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-label={`Звук строки ${title}`}>
        <div className="notes-head">
          <h3>Звук: {title}</h3>
          <button type="button" className="btn ghost sm" onClick={onClose} aria-label="Закрыть">
            ✕
          </button>
        </div>
        <div className="li-row">
          <button type="button" className={`btn sm${!current ? " primary" : ""}`} onClick={() => onPick(null)}>
            Синтез
          </button>
          {current ? <span className="muted li-note">Сейчас: {sampleName(current)}</span> : null}
        </div>
        <input className="input" placeholder="Поиск: kick, snare, clap, hat…" value={q} onChange={(e) => setQ(e.target.value)} autoFocus />
        <div className="lib-cats">
          {sfxPacks.map((p) => (
            <button key={p.id} type="button" className={`lib-cat${activePack === p.id ? " on" : ""}`} onClick={() => setPack(p.id)} title={p.license}>
              {p.name}
            </button>
          ))}
        </div>
        {!sfxPacks.length && !packs.isLoading ? <div className="muted">Паки звуков ещё не установлены</div> : null}
        <div className="lib-sfx-list sample-list">
          {(items.data ?? []).slice(0, 300).map((it) => {
            const url = it.url || packFileUrl(activePack, it.file);
            const ref = packRef(activePack, it);
            return (
              <div key={it.file} className={`lib-sfx${ref === current ? " on" : ""}`}>
                <button type="button" className={`lib-sfx-play${playing === url ? " on" : ""}`} onClick={() => play(url)} aria-label="Послушать">
                  {playing === url ? "■" : "▶"}
                </button>
                <span className="lib-sfx-name">{it.name || it.file}</span>
                <span className="muted mono lib-sfx-dur">{it.duration ? `${it.duration.toFixed(1)}с` : ""}</span>
                <button type="button" className="btn ghost sm" onClick={() => onPick(ref)}>
                  Взять
                </button>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
