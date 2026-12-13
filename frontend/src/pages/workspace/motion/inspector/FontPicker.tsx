// Выбор шрифта из каталога (app/font_catalog.json): поиск, категории, образец текста каждым шрифтом.
import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { motionApi, type MotionFont } from "@/api/motion";
import { ensureFonts, fontFamilies, type FontFamilyRow } from "@/pages/workspace/motion/runtime";

const SAMPLE = "Съешь же ещё этих мягких французских булок";
// Подписи категорий, если каталог не ответил (те же id, что в app/font_catalog.json).
const CATEGORY_LABELS: Record<string, string> = {
  sans: "Гротески",
  display: "Акцидентные",
  meme: "Мемы и «Impact»",
  condensed: "Узкие",
  rounded: "Округлые",
  handwritten: "Рукописные",
  serif: "С засечками",
  mono: "Моноширинные",
  pixel: "Пиксельные",
  user: "Свои",
};
// Теги каталога английские — поиск понимает и русские слова.
const TAG_WORDS: Record<string, string> = {
  cinematic: "кино фильм эпик",
  meme: "мем",
  kids: "детский дети",
  tech: "техно",
  game: "игры геймер",
  horror: "хоррор ужасы",
  retro: "ретро",
  impact: "импакт",
  subtitles: "субтитры",
  elegant: "изящный",
  comic: "комикс",
  code: "код",
};

const nearest = (weights: number[], want: number) =>
  weights.length ? weights.reduce((a, b) => (Math.abs(b - want) < Math.abs(a - want) ? b : a)) : want;

export function FontPicker({
  value,
  weight = 700,
  fonts,
  onPick,
  placeholder = "По умолчанию",
}: {
  value?: string;
  weight?: number;
  fonts: MotionFont[];
  onPick: (row: FontFamilyRow) => void;
  placeholder?: string;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("");
  const box = useRef<HTMLDivElement>(null);
  const catalog = useQuery({ queryKey: ["motion-font-catalog"], queryFn: motionApi.fontCatalog, staleTime: Infinity, enabled: open });
  const families = useMemo(() => fontFamilies(fonts), [fonts]);
  const current = families.find((f) => f.family === value);
  const sample = catalog.data?.sample || SAMPLE;
  const labels = useMemo(() => {
    const out = { ...CATEGORY_LABELS };
    for (const c of catalog.data?.categories ?? []) out[c.id] = c.label;
    return out;
  }, [catalog.data]);

  // Выбранный шрифт каталога грузим сразу — превью на холсте не ждёт первого кадра с ним.
  useEffect(() => {
    if (value) ensureFonts([value]);
  }, [value]);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  const counts = new Map<string, number>();
  for (const f of families) counts.set(f.category || "", (counts.get(f.category || "") ?? 0) + 1);
  const cats = Object.keys(labels).filter((id) => counts.get(id));
  const needle = q.trim().toLowerCase();
  const rows = families.filter((f) => {
    if (cat && f.category !== cat) return false;
    if (!needle) return true;
    const words = [f.family, f.hint ?? "", labels[f.category] ?? "", ...(f.tags ?? []).map((t) => `${t} ${TAG_WORDS[t] ?? ""}`)];
    return words.join(" ").toLowerCase().includes(needle);
  });

  const pick = (row: FontFamilyRow) => {
    ensureFonts([row.family]);
    onPick(row);
    setOpen(false);
  };

  return (
    <div className="fp" ref={box}>
      <button
        type="button"
        className="input fp-trigger"
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        style={current ? { fontFamily: `"${current.family}", sans-serif` } : undefined}
        title={current?.hint || undefined}
      >
        <span className="fp-trigger-name">{current?.label ?? value ?? placeholder}</span>
        <span className="fp-caret" aria-hidden>
          ▾
        </span>
      </button>
      {open ? (
        <div className="fp-panel">
          <input
            className="input fp-search"
            autoFocus
            placeholder="Найти: название, «кино», «мем»…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setOpen(false);
              if (e.key === "Enter" && rows[0]) pick(rows[0]);
            }}
          />
          <div className="fp-cats" role="radiogroup" aria-label="Категория шрифта">
            <button type="button" role="radio" aria-checked={!cat} className={`fp-cat${!cat ? " on" : ""}`} onClick={() => setCat("")}>
              Все <em>{families.length}</em>
            </button>
            {cats.map((id) => (
              <button
                key={id}
                type="button"
                role="radio"
                aria-checked={cat === id}
                className={`fp-cat${cat === id ? " on" : ""}`}
                onClick={() => setCat(cat === id ? "" : id)}
              >
                {labels[id]} <em>{counts.get(id)}</em>
              </button>
            ))}
          </div>
          <div className="fp-list" role="listbox" aria-label="Шрифты">
            {rows.map((row) => (
              <button
                key={row.family}
                type="button"
                role="option"
                aria-selected={row.family === value}
                className={`fp-row${row.family === value ? " on" : ""}`}
                onClick={() => pick(row)}
                title={row.alias_of ? `Не скачан — рисуется ${row.alias_of}` : row.hint}
              >
                <span className="fp-name">
                  {row.label}
                  {row.hint ? <em>{row.hint}</em> : null}
                </span>
                <span className="fp-sample" style={{ fontFamily: `"${row.family}", sans-serif`, fontWeight: nearest(row.weights, weight) }}>
                  {sample}
                </span>
              </button>
            ))}
            {!rows.length ? <div className="muted li-note fp-empty">Ничего не нашлось — попробуй другое слово или «Все».</div> : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}
