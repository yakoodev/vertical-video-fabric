// «Эффекты VST» у слоя-звука: цепочка пресетов голоса и плагинов (Surge XT Effects, LSP, Dragonfly, встроенные)
// с главными ручками. «Применить» — сервер считает НОВЫЙ файл с исходника (app/audio_plugins_api.py), слой играет его,
// исходник и цепочка остаются в props.vst; «Обход» — слой снова играет исходник. Правка идёт автосохранением, Ctrl+Z.
// У слоя «Музыки» (props.vst.song или старый pattern «Нот») — «Изменить музыку» открывает её редактор снова.
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import { audioPluginsApi, type ChainStep } from "@/api/audioPlugins";
import { useToast } from "@/components/Toast";
import { MusicDialog } from "@/pages/workspace/motion/music/MusicDialog";
import { ChainEditor } from "@/pages/workspace/motion/music/pluginControls";
import { Section, type LayerOf } from "./fields";

type AudioLayer = LayerOf<"audio">;

export function PluginsSection({
  layer,
  onChange,
  planId,
  clipDuration,
}: {
  layer: AudioLayer;
  onChange: (next: AudioLayer) => void;
  planId?: number | null;
  clipDuration: number;
}) {
  const toast = useToast();
  const vst = layer.props.vst ?? {};
  const catalog = useQuery({ queryKey: ["audio-plugins"], queryFn: () => audioPluginsApi.list(), staleTime: 300_000 });
  const [chain, setChain] = useState<ChainStep[]>(() => (vst.chain ?? []) as ChainStep[]);
  const [busy, setBusy] = useState(false);
  const [notes, setNotes] = useState(false);
  const source = vst.source ?? layer.props.asset_id;
  const dirty = JSON.stringify(chain) !== JSON.stringify(vst.chain ?? []);
  // Эффекты уже посчитаны: готовый файл не совпадает с исходником (у «Нот» без эффектов они равны).
  const applied = Boolean(vst.rendered && vst.source && vst.rendered !== vst.source && vst.chain?.length);

  const apply = async () => {
    if (!chain.length) {
      toast.error("Добавьте пресет или плагин");
      return;
    }
    setBusy(true);
    try {
      const res = await audioPluginsApi.apply({ asset_id: source, chain, clip_id: planId ?? null });
      const offset = layer.props.offset ?? 0;
      // Хвост ревербы длиннее исходника — слой тянется, но не дальше клипа.
      const end = Math.max(layer.end, Math.min(clipDuration || Infinity, layer.start + res.duration - offset));
      onChange({
        ...layer,
        end: Math.round(end * 1000) / 1000,
        props: { ...layer.props, asset_id: String(res.asset_id), vst: { ...vst, source: String(source), rendered: String(res.asset_id), chain, bypass: false } },
      });
      const warn = res.report?.warnings ?? [];
      toast.success(`Эффекты применены${res.cached ? " (уже было посчитано)" : ""}${warn.length ? ` · ${warn[0]}` : ""}`);
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Обработка не удалась");
    } finally {
      setBusy(false);
    }
  };

  const bypass = (on: boolean) => {
    if (!applied || !vst.rendered || !vst.source) return;
    onChange({ ...layer, props: { ...layer.props, asset_id: on ? vst.source : vst.rendered, vst: { ...vst, bypass: on } } });
  };

  return (
    <Section title="Эффекты VST" open={Boolean(vst.chain?.length || vst.pattern || vst.song)}>
      <div className="li-note muted">
        Голос и звук через плагины: пресет или свой набор. Считается новый файл, исходник не меняется — «Обход» вернёт его.
      </div>
      {catalog.data && !catalog.data.available ? (
        <div className="lay-note warn">Модуль VST недоступен (контейнер vst не отвечает) — эффекты VST сейчас не считаются.</div>
      ) : null}
      <ChainEditor chain={chain} onChange={(next) => setChain(next)} catalog={catalog.data} disabled={busy} />
      <div className="li-row">
        <button type="button" className="btn sm" disabled={busy || !chain.length} onClick={() => void apply()}>
          {busy ? "Считаю…" : applied && !dirty ? "Пересчитать" : "Применить"}
        </button>
        {applied ? (
          <label className="li-switch" title="Слой играет исходный файл без эффектов">
            <input type="checkbox" checked={Boolean(vst.bypass)} onChange={(e) => bypass(e.target.checked)} /> Обход
          </label>
        ) : null}
        {vst.song || vst.pattern ? (
          <button type="button" className="btn ghost sm" onClick={() => setNotes(true)}>
            🎹 Изменить музыку
          </button>
        ) : null}
      </div>
      {notes ? (
        <MusicDialog
          initialSong={vst.song}
          initialPattern={vst.pattern}
          clipId={planId}
          doneLabel="Заменить в слое"
          onClose={() => setNotes(false)}
          onDone={(res, song) => {
            setNotes(false);
            // Новая музыка — новый исходник слоя; цепочка эффектов сбрасывается (её можно применить заново).
            onChange({
              ...layer,
              end: Math.round((layer.start + res.duration) * 1000) / 1000,
              props: { ...layer.props, asset_id: String(res.asset_id), offset: 0, vst: { rendered: String(res.asset_id), source: String(res.asset_id), song } },
            });
            setChain([]);
          }}
        />
      ) : null}
    </Section>
  );
}
