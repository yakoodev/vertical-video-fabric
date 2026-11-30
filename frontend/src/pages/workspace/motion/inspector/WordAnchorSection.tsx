// Раздел инспектора «На слове»: начало (и конец) слоя привязаны к слову речи клипа (app/word_anchor.py) —
// сервис пересчитает время, когда поменяются субтитры или вырезы. Сдвиг слоя руками становится отступом от слова.
import { useMemo, useState } from "react";
import type { Layer, WordAnchor } from "@/motion";
import { Num, Section, r2 } from "./fields";

export type TranscriptWord = { word: string; start: number; end: number };

const MAX_SHOWN = 40;
const norm = (s: string) => s.toLowerCase().replace(/ё/g, "е").replace(/[^\p{L}\p{N}*]+/gu, "");
const fmt = (t: number) => `${t.toFixed(1).replace(".", ",")} с`;

function edgeTime(w: TranscriptWord, a: WordAnchor): number {
  return (a.edge === "end" ? w.end : w.start) + (a.offset ?? 0);
}

/** Слово под якорем в словах клипа (как app/word_anchor.find_word, упрощённо: номер, затем текст). */
export function anchoredWord(a: WordAnchor | null | undefined, words: TranscriptWord[]): number | null {
  if (!a) return null;
  if (typeof a.index === "number" && a.index >= 0 && a.index < words.length) {
    if (!a.text || norm(words[a.index].word) === norm(a.text)) return a.index;
  }
  if (a.text) {
    const want = norm(a.text);
    const hits = words.map((w, i) => (norm(w.word) === want ? i : -1)).filter((i) => i >= 0);
    if (hits.length) {
      if (typeof a.index === "number") return hits.reduce((b, i) => (Math.abs(i - a.index!) < Math.abs(b - a.index!) ? i : b), hits[0]);
      return hits[Math.max(0, (a.nth ?? 1) - 1)] ?? null;
    }
  }
  return null;
}

function WordPicker({ words, from, onPick, placeholder }: { words: TranscriptWord[]; from?: number; onPick: (i: number) => void; placeholder: string }) {
  const [q, setQ] = useState("");
  const shown = useMemo(() => {
    const want = norm(q);
    return words
      .map((w, i) => ({ w, i }))
      .filter(({ w }) => (from === undefined || w.start >= from - 1e-3) && (!want || norm(w.word).includes(want)))
      .slice(0, MAX_SHOWN);
  }, [words, q, from]);
  return (
    <div className="li-data">
      <input className="input" value={q} placeholder={placeholder} onChange={(e) => setQ(e.target.value)} />
      <div className="li-row" style={{ flexWrap: "wrap", gap: 4 }}>
        {shown.map(({ w, i }) => (
          <button key={i} type="button" className="btn ghost sm" title={`слово №${i + 1} · ${fmt(w.start)}`} onClick={() => onPick(i)}>
            {w.word} <span className="li-cap">{fmt(w.start)}</span>
          </button>
        ))}
        {!shown.length ? <span className="li-cap">Нет таких слов</span> : null}
      </div>
    </div>
  );
}

export function WordAnchorSection({
  layer,
  words,
  onChange,
  onSeek,
}: {
  layer: Layer;
  words: TranscriptWord[];
  onChange: (next: Layer) => void;
  onSeek: (clipSec: number) => void;
}) {
  const [picking, setPicking] = useState<"start" | "end" | null>(null);
  const at = layer.at_word ?? null;
  const until = layer.until_word ?? null;
  const atIdx = anchoredWord(at, words);
  const untilIdx = anchoredWord(until, words);
  const len = Math.max(0.1, layer.end - layer.start);

  // Новое время слоя по якорям (как сервис; на сохранении сервис пересчитает точно, с наплывами переходов).
  const place = (nextAt: WordAnchor | null, nextUntil: WordAnchor | null): Layer => {
    let start = layer.start;
    let end = layer.end;
    const ai = anchoredWord(nextAt, words);
    if (nextAt && ai !== null) {
      start = Math.max(0, r2(edgeTime(words[ai], nextAt)));
      end = r2(start + len);
    }
    const ui = anchoredWord(nextUntil, words);
    if (nextUntil && ui !== null) {
      const stop = r2(edgeTime(words[ui], nextUntil));
      if (stop >= start + 0.1) end = stop;
    }
    return { ...layer, start, end, at_word: nextAt ?? undefined, until_word: nextUntil ?? undefined } as Layer;
  };
  const anchorFor = (i: number, prev: WordAnchor | null): WordAnchor => ({
    index: i,
    text: words[i].word,
    ...(prev?.edge === "end" ? { edge: "end" as const } : {}),
    ...(prev?.offset ? { offset: prev.offset } : {}),
  });

  if (!words.length) {
    return (
      <Section title="На слове" open={false}>
        <p className="li-cap">У клипа нет субтитров — сначала сделайте их на вкладке «Субтитры», потом слой можно привязать к слову.</p>
      </Section>
    );
  }

  return (
    <Section title="На слове" open={Boolean(at || until)}>
      {at ? (
        <>
          <div className="li-row">
            <span className="li-grow">
              🔗 Начало на слове{" "}
              <button type="button" className="btn ghost sm" title="Перейти к слову" onClick={() => atIdx !== null && onSeek(words[atIdx].start)}>
                «{atIdx !== null ? words[atIdx].word : at.word || at.text || "?"}»
              </button>
              {at.lost || atIdx === null ? <span className="li-cap" style={{ color: "#f59e0b" }}> слово не найдено — слой стоит на месте</span> : null}
            </span>
            <button type="button" className="btn ghost sm" title="Отвязать: слой останется, где стоит" onClick={() => onChange({ ...layer, at_word: undefined, until_word: undefined } as Layer)}>
              Отвязать
            </button>
          </div>
          <div className="li-row">
            <select
              className="input"
              value={at.edge ?? "start"}
              onChange={(e) => onChange(place({ ...at, edge: e.target.value === "end" ? "end" : undefined }, until))}
            >
              <option value="start">с начала слова</option>
              <option value="end">с конца слова</option>
            </select>
            <Num label="Сдвиг" value={at.offset ?? 0} step={0.05} min={-10} max={10} suffix="с" onChange={(v) => onChange(place({ ...at, offset: r2(v) || undefined }, until))} />
            <button type="button" className="btn ghost sm" onClick={() => setPicking(picking === "start" ? null : "start")}>
              Другое слово
            </button>
          </div>
        </>
      ) : (
        <div className="li-row">
          <span className="li-cap li-grow">Начало слоя встанет на слово и поедет за ним, если субтитры или вырезы поменяются.</span>
          <button type="button" className="btn sm" onClick={() => setPicking(picking === "start" ? null : "start")}>
            Привязать к слову
          </button>
        </div>
      )}
      {picking === "start" ? (
        <WordPicker
          words={words}
          placeholder="Найти слово…"
          onPick={(i) => {
            onChange(place(anchorFor(i, at), until));
            setPicking(null);
          }}
        />
      ) : null}
      {at ? (
        <div className="li-row">
          <span className="li-grow">
            {until ? (
              <>
                Держать до слова «{untilIdx !== null ? words[untilIdx].word : until.word || until.text || "?"}»
              </>
            ) : (
              <span className="li-cap">Конец — по длине слоя</span>
            )}
          </span>
          {until ? (
            <button type="button" className="btn ghost sm" onClick={() => onChange({ ...layer, until_word: undefined } as Layer)}>
              Снять
            </button>
          ) : null}
          <button type="button" className="btn ghost sm" onClick={() => setPicking(picking === "end" ? null : "end")}>
            {until ? "Другое" : "До слова…"}
          </button>
        </div>
      ) : null}
      {picking === "end" ? (
        <WordPicker
          words={words}
          from={layer.start + 0.1}
          placeholder="До какого слова держать…"
          onPick={(i) => {
            onChange(place(at, { index: i, text: words[i].word }));
            setPicking(null);
          }}
        />
      ) : null}
    </Section>
  );
}
