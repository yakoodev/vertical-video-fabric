// «Склейка голоса» у слоя-голоса: удачные куски из дублей (или любого файла по номеру) → один файл, и он
// становится голосом этого слоя. Сервер собирает файл (app/voice_splice_tools.py: тишина по краям срезана,
// громкость кусков одна, стыки без щелчков), а слой меняет сам редактор — правка идёт обычным автосохранением
// и отменяется Ctrl+Z. Прежний файл остаётся дублем слоя.
import { useRef, useState } from "react";
import { ApiError } from "@/api/client";
import { ttsApi, type VoiceSplicePiece, type VoiceWordsResult } from "@/api/tts";
import { useToast } from "@/components/Toast";
import { Section, type LayerOf } from "./fields";

type Row = { src: string; file: string; from: string; to: string; text: string; gap: string };
type Takes = NonNullable<LayerOf<"audio">["props"]["takes"]>;

const OTHER = "other";
const num = (v: string): number | undefined => {
  const x = Number(v.replace(",", "."));
  return v.trim() !== "" && Number.isFinite(x) ? x : undefined;
};

/** Слой — голос: роль voice или озвучка add_voiceover (vo_N). */
export function isVoiceLayer(layer: LayerOf<"audio">): boolean {
  return layer.props.role === "voice" || layer.id.startsWith("vo_");
}

export function VoiceSpliceSection({ layer, onChange }: { layer: LayerOf<"audio">; onChange: (next: LayerOf<"audio">) => void }) {
  const toast = useToast();
  const audio = useRef<HTMLAudioElement | null>(null);
  const takes: Takes = layer.props.takes?.length ? layer.props.takes : [{ asset_id: layer.props.asset_id }];
  const current = Math.min(takes.length, layer.props.take ?? 1);
  const firstSrc = String(takes[current - 1]?.asset_id ?? layer.props.asset_id);
  const [rows, setRows] = useState<Row[]>([{ src: firstSrc, file: "", from: "", to: "", text: "", gap: "" }]);
  const [gap, setGap] = useState("0.15");
  const [level, setLevel] = useState(true);
  const [busy, setBusy] = useState(false);
  const [words, setWords] = useState<{ row: number; data: VoiceWordsResult } | null>(null);
  const [lastUrl, setLastUrl] = useState<string | null>(null);

  const assetOf = (r: Row) => (r.src === OTHER ? r.file.trim() : r.src);
  const setRow = (i: number, patch: Partial<Row>) => setRows(rows.map((r, k) => (k === i ? { ...r, ...patch } : r)));
  const play = (url: string) => {
    audio.current?.pause();
    audio.current = new Audio(url);
    void audio.current.play().catch(() => toast.error("Браузер не дал включить звук"));
  };

  const showWords = async (i: number) => {
    const id = assetOf(rows[i]);
    if (!id) {
      toast.error("Укажите номер файла");
      return;
    }
    setBusy(true);
    try {
      setWords({ row: i, data: await ttsApi.words({ asset_id: id }) });
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Не удалось расслышать слова");
    } finally {
      setBusy(false);
    }
  };
  // Клик по слову: пустое «от» — начало слова, иначе «до» — его конец.
  const pickWord = (w: VoiceWordsResult["words"][number]) => {
    if (!words) return;
    const r = rows[words.row];
    setRow(words.row, r.from === "" || r.to !== "" ? { from: String(w.start), to: "", text: "" } : { to: String(w.end), text: "" });
  };

  const splice = async () => {
    const pieces: VoiceSplicePiece[] = [];
    for (const [i, r] of rows.entries()) {
      const id = assetOf(r);
      if (!id) {
        toast.error(`Кусок ${i + 1}: укажите номер файла`);
        return;
      }
      const piece: VoiceSplicePiece = { asset_id: id };
      if (r.text.trim()) piece.text = r.text.trim();
      else {
        if (num(r.from) !== undefined) piece.from = num(r.from);
        if (num(r.to) !== undefined) piece.to = num(r.to);
      }
      if (num(r.gap) !== undefined) piece.gap_after = num(r.gap);
      pieces.push(piece);
    }
    setBusy(true);
    try {
      const out = await ttsApi.splice({ pieces, gap: num(gap) ?? 0.15, target_lufs: level ? undefined : false });
      // Склейка — новый дубль слоя (прежняя склейка уступает место), конец слоя — по длине файла.
      // В слое не больше 5 дублей: выбранный сейчас остаётся.
      const cur = takes[current - 1];
      let kept = takes.filter((t, k) => !t.splice || k === current - 1);
      if (kept.length >= 5) kept = kept.slice(0, 4).includes(cur) ? kept.slice(0, 4) : [...kept.slice(0, 3), cur];
      const nextTakes = [...kept, { asset_id: String(out.asset_id), splice: true }];
      onChange({
        ...layer,
        end: Math.round((layer.start + out.duration) * 1000) / 1000,
        props: { ...layer.props, asset_id: String(out.asset_id), offset: 0, takes: nextTakes, take: nextTakes.length },
      });
      setLastUrl(out.url ?? null);
      toast.success(
        `Голос склеен: ${out.pieces.length} кусков, ${out.duration.toFixed(1)} с` +
          (out.lufs != null ? ` · ${out.lufs} LUFS` : "") +
          ". Прежний голос остался дублем",
      );
      if (out.url) play(out.url);
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Склеить не вышло");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Section title="Склейка голоса" open={false}>
      <div className="li-note muted">
        Соберите один голос из удачных кусков разных дублей. Кусок — дубль и секунды «от–до» или слова, как они звучат. Тишина по
        краям срезается, громкость выравнивается, стыки без щелчков.
      </div>
      {rows.map((r, i) => (
        <div key={i} className="li-row">
          <label className="li-num li-wide">
            <span>Кусок {i + 1}</span>
            <select className="input" value={r.src} disabled={busy} onChange={(e) => setRow(i, { src: e.target.value })}>
              {takes.map((t, k) => (
                <option key={k} value={String(t.asset_id)}>
                  {takes.length > 1 ? `Дубль ${k + 1}` : "Этот голос"}
                  {t.splice ? " (склейка)" : ""}
                  {k === current - 1 ? " — сейчас" : ""}
                </option>
              ))}
              <option value={OTHER}>Другой файл…</option>
            </select>
          </label>
          {r.src === OTHER ? (
            <label className="li-num">
              <span>№ файла</span>
              <input className="input" value={r.file} disabled={busy} onChange={(e) => setRow(i, { file: e.target.value })} />
            </label>
          ) : null}
          <label className="li-num">
            <span>От, с</span>
            <input className="input" value={r.from} placeholder="0" disabled={busy || !!r.text} onChange={(e) => setRow(i, { from: e.target.value })} />
          </label>
          <label className="li-num">
            <span>До, с</span>
            <input className="input" value={r.to} placeholder="конец" disabled={busy || !!r.text} onChange={(e) => setRow(i, { to: e.target.value })} />
          </label>
          <label className="li-grow">
            <span className="li-cap">или слова</span>
            <input className="input" value={r.text} placeholder="лайв два дэ модель" disabled={busy} onChange={(e) => setRow(i, { text: e.target.value })} />
          </label>
          <label className="li-num" title="Пауза после этого куска; пусто — общая; 0 — плавный переход без паузы">
            <span>Пауза, с</span>
            <input className="input" value={r.gap} placeholder={gap} disabled={busy} onChange={(e) => setRow(i, { gap: e.target.value })} />
          </label>
          <button type="button" className="btn ghost sm" disabled={busy} title="Показать слова этого файла с временем" onClick={() => void showWords(i)}>
            Слова
          </button>
          {rows.length > 1 ? (
            <button type="button" className="btn ghost sm" disabled={busy} title="Убрать кусок" onClick={() => setRows(rows.filter((_, k) => k !== i))}>
              ✕
            </button>
          ) : null}
        </div>
      ))}
      {words ? (
        <div className="li-note">
          <span className="muted">Слова куска {words.row + 1} — клик ставит «от», второй клик — «до»: </span>
          {words.data.words.map((w) => (
            <button key={w.n} type="button" className="btn ghost sm" title={`${w.start}–${w.end} с`} onClick={() => pickWord(w)}>
              {w.word}
            </button>
          ))}
          {!words.data.words.length ? <span className="muted">слов не слышно</span> : null}
        </div>
      ) : null}
      <div className="li-row">
        <button
          type="button"
          className="btn ghost sm"
          disabled={busy || rows.length >= 40}
          onClick={() => setRows([...rows, { src: rows[rows.length - 1]?.src ?? firstSrc, file: "", from: "", to: "", text: "", gap: "" }])}
        >
          + кусок
        </button>
        <label className="li-num" title="Пауза между кусками; 0 — плавный переход без паузы">
          <span>Пауза, с</span>
          <input className="input" value={gap} disabled={busy} onChange={(e) => setGap(e.target.value)} />
        </label>
        <label className="li-switch" title="Каждый кусок к одной громкости (−16 LUFS)">
          <input type="checkbox" checked={level} disabled={busy} onChange={(e) => setLevel(e.target.checked)} /> Выровнять громкость
        </label>
      </div>
      <div className="li-row">
        <button type="button" className="btn sm" disabled={busy} onClick={() => void splice()}>
          {busy ? "Склеиваю…" : "Склеить в этот слой"}
        </button>
        {lastUrl ? (
          <button type="button" className="btn ghost sm" onClick={() => play(lastUrl)}>
            ▶ Послушать
          </button>
        ) : null}
      </div>
    </Section>
  );
}
