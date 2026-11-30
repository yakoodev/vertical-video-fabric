/**
 * Рамка слоя `figure` без шрифтов (перенос в другой формат, шаблоны, проверка раскладки): у графика и схемы —
 * w×h, у формулы — оценка по строке TeX. Точный размер знает layers/figure.ts (меряет шрифтом). Та же оценка —
 * app/aspect.figure_size (держать одинаковыми).
 */

const num = (v: unknown, d: number) => (typeof v === "number" && Number.isFinite(v) ? v : d);

export const FIGURE_BOX = { formulaSize: 110, formulaMaxW: 920, diagramW: 960, diagramH: 720, chartW: 880, chartH: 700, pad: 52, title: 84 };

/** Оценка ширины и высоты строки TeX кеглем `size` (px). */
export function texEstimate(src: string, size: number): { w: number; h: number } {
  const lines = String(src || "").split("\\\\");
  let w = 0;
  let h = 0;
  lines.forEach((line, i) => {
    const tall = /\\(d?frac|tfrac|sum|prod|int|lim|sqrt|left)\b/.test(line);
    let s = line.replace(/\\(color|textcolor)\{[^}]*\}/g, "");
    s = s.replace(/\\(left|right|displaystyle|text|textrm|textbf|mathrm|mathbf|mathit|operatorname|boxed|hl|frac|dfrac|tfrac|sqrt)(?![a-zA-Z])/g, "");
    s = s.replace(/\\[a-zA-Z]+/g, "x");
    s = s.replace(/\\./g, "");
    s = s.replace(/[{}^_\s&]/g, "");
    let chars = Array.from(s).length;
    if (/\\(d?frac|tfrac)\b/.test(line)) chars *= 0.62;
    w = Math.max(w, chars * 0.6 * size);
    h += (tall ? 1.9 : 1.0) * size + (i > 0 ? 0.35 * size : 0);
  });
  return { w: Math.max(size, w), h: Math.max(size, h) };
}

/** Рамка слоя в опорных px (до scale). */
export function figureBox(props: Record<string, unknown>): [number, number] {
  const kind = props.kind;
  if (kind === "chart") return [num(props.w, FIGURE_BOX.chartW), num(props.h, FIGURE_BOX.chartH)];
  if (kind === "diagram") return [num(props.w, FIGURE_BOX.diagramW), num(props.h, FIGURE_BOX.diagramH)];
  const size = num(props.size, FIGURE_BOX.formulaSize);
  const maxW = num(props.w, FIGURE_BOX.formulaMaxW);
  const pad = props.panel === null ? 8 : FIGURE_BOX.pad;
  const est = texEstimate(String(props.tex ?? ""), size);
  const k = Math.min(1, (maxW - pad * 2) / Math.max(1, est.w));
  return [est.w * k + pad * 2, est.h * k + pad * 2 + (props.title ? FIGURE_BOX.title : 0)];
}
