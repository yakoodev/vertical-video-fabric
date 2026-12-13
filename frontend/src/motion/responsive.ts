/**
 * Умное растяжение слоя по времени (Responsive Design – Time из FilmCraft docs/graphics.md, своими словами).
 *
 * У слоя `responsive: {intro, outro, base}`: ключи ставились под длину `base`. Когда слой растянули или сжали
 * (другая длина end − start), ключи в первых `intro` секундах держат своё время от начала слоя, в последних
 * `outro` — от конца, а середина тянется или сжимается. Так вход и уход шаблона не меняют темп, а пауза между ними —
 * длину. Слой короче intro + outro — обе части сжимаются пропорционально, середины нет.
 *
 * Движок не меняет сами ключи: на каждом кадре время слоя `local` переводится во время ключей (`keyTime`), поэтому
 * растяжение в редакторе, правка end агентом и перенос по словам работают одинаково — и в превью, и в рендере.
 * Вход/выход (`in`/`out`) и петли и так привязаны к краям слоя — их время не переводится.
 */
import type { Layer, LayerResponsive } from "./types";

type Spans = { intro: number; outro: number; base: number; dur: number; ai: number; ao: number };

const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

function spans(r: LayerResponsive | null | undefined, dur: number): Spans | null {
  if (!r || !finite(r.base) || r.base <= 0 || !(dur > 0)) return null;
  const base = r.base;
  let intro = finite(r.intro) ? Math.max(0, r.intro) : 0;
  let outro = finite(r.outro) ? Math.max(0, r.outro) : 0;
  if (intro + outro > base) {
    const k = base / (intro + outro);
    intro *= k;
    outro *= k;
  }
  let ai = intro;
  let ao = outro;
  if (ai + ao > dur) {
    const k = dur / (ai + ao);
    ai *= k;
    ao *= k;
  }
  return { intro, outro, base, dur, ai, ao };
}

/** Время ключей для момента `local` слоя (сек от начала слоя). Без `responsive` или та же длина — `local`. */
export function keyTime(layer: Pick<Layer, "start" | "end" | "responsive">, local: number): number {
  const s = spans(layer.responsive, layer.end - layer.start);
  if (!s || Math.abs(s.dur - s.base) < 1e-6) return local;
  const { intro, outro, base, dur, ai, ao } = s;
  if (local <= 0) return local;
  if (local >= dur) return base + (local - dur);
  if (local < ai) return local * (intro / ai);
  if (local > dur - ao) return base - (dur - local) * (ao > 0 ? outro / ao : 0);
  const midA = dur - ai - ao;
  const midB = base - intro - outro;
  return intro + (midA > 1e-9 ? ((local - ai) * midB) / midA : 0);
}

/** Обратно: момент слоя, на котором сейчас стоит ключ со временем `kt` (дорожка и инспектор редактора). */
export function layerTimeOfKey(layer: Pick<Layer, "start" | "end" | "responsive">, kt: number): number {
  const s = spans(layer.responsive, layer.end - layer.start);
  if (!s || Math.abs(s.dur - s.base) < 1e-6) return kt;
  const { intro, outro, base, dur, ai, ao } = s;
  if (kt <= 0) return kt;
  if (kt >= base) return dur + (kt - base);
  if (kt < intro) return intro > 0 ? kt * (ai / intro) : 0;
  if (kt > base - outro) return dur - (base - kt) * (outro > 0 ? ao / outro : 0);
  const midA = dur - ai - ao;
  const midB = base - intro - outro;
  return ai + (midB > 1e-9 ? ((kt - intro) * midA) / midB : 0);
}

/** Включить умное растяжение под текущую длину слоя (intro/outro в секундах); 0 и 0 — выключить. */
export function withResponsive<T extends Layer>(layer: T, intro: number, outro: number): T {
  const i = Math.max(0, Math.round(intro * 1000) / 1000);
  const o = Math.max(0, Math.round(outro * 1000) / 1000);
  if (i <= 0 && o <= 0) {
    const { responsive: _r, ...rest } = layer;
    return rest as T;
  }
  const base = layer.responsive?.base ?? Math.round((layer.end - layer.start) * 1000) / 1000;
  return { ...layer, responsive: { intro: i, outro: o, base } };
}
