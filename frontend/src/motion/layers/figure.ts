/**
 * Слой «формула / график / схема» (`figure`) для объяснялок — идея manimgx, свой код без manim:
 *
 * - formula — строка TeX (подмножество, figure/tex.ts) «пишется» по элементам слева направо: буквы
 *   проявляются с подъёмом, черта дроби и знак корня прорисовываются, \boxed обводится, \hl — маркер;
 * - chart — столбцы/линия/пирог из props (рисует chartRenderer слоя chart — один код графиков);
 * - diagram — блоки и стрелки с подписями, авто-раскладка lr/tb, прорисовка по уровням (figure/diagram.ts).
 *
 * Ход — `progress` (по умолчанию 0→1 за половину слоя, не дольше 2.5 с — animate.ts), build: write | fade | none.
 * Под содержимым — тёмная стеклянная карточка (panel; null — без неё), title — подпись сверху.
 * Чистая функция props и времени: превью = рендер (node/motion-render.ts).
 */
import { clamp01, ease } from "../easing";
import { fontString } from "../fonts";
import { diagramGeometry, drawDiagram } from "../figure/diagram";
import { drawTex, FORMULA_FONT, layoutTex } from "../figure/tex";
import type { ChartLayer, Ctx2D, FigureLayer, FigureProps } from "../types";
import { chartRenderer } from "./chart";
import { clearShadow, fillRoundRect, rgba, roundRectPath, type LayerRenderer } from "./common";
import { envFont } from "./text";

const PANEL = "#0d0b1ad9";
const PAD = 52;
const TITLE_H = 84;
export const FIGURE_DEFAULTS = { formulaSize: 110, formulaMaxW: 920, diagramW: 960, diagramH: 720, chartW: 880, chartH: 700 };

function formulaFamily(p: FigureProps): string {
  return p.font || FORMULA_FONT;
}

/** Рамка слоя в опорных px (как app/aspect.layer_size для figure — оценка там же). */
export function figureSize(ctx: Ctx2D, p: FigureProps): { w: number; h: number; k: number } {
  const titleH = p.title ? TITLE_H : 0;
  if (p.kind === "formula") {
    const size = Math.max(16, p.size ?? FIGURE_DEFAULTS.formulaSize);
    const lay = layoutTex(ctx, p.tex ?? "", size, formulaFamily(p), p.weight ?? 600, p.align ?? "center");
    const maxW = Math.max(120, p.w ?? FIGURE_DEFAULTS.formulaMaxW);
    const pad = p.panel === null ? 8 : PAD;
    const k = Math.min(1, (maxW - pad * 2) / Math.max(1, lay.box.w));
    const titleW = p.title ? Math.min(maxW, measureTitle(ctx, p) + pad * 2) : 0;
    return { w: Math.max(lay.box.w * k + pad * 2, titleW), h: (lay.box.asc + lay.box.desc) * k + pad * 2 + titleH, k };
  }
  if (p.kind === "chart") return { w: Math.max(200, p.w ?? FIGURE_DEFAULTS.chartW), h: Math.max(200, p.h ?? FIGURE_DEFAULTS.chartH), k: 1 };
  return { w: Math.max(200, p.w ?? FIGURE_DEFAULTS.diagramW), h: Math.max(160, p.h ?? FIGURE_DEFAULTS.diagramH), k: 1 };
}

function measureTitle(ctx: Ctx2D, p: FigureProps): number {
  ctx.font = fontString({ family: p.font || undefined, weight: 800, size: 48 });
  return ctx.measureText(p.title ?? "").width;
}

function drawPanel(ctx: Ctx2D, p: FigureProps, w: number, h: number): void {
  const panel = p.panel === undefined ? PANEL : p.panel;
  if (!panel) return;
  fillRoundRect(ctx, -w / 2, -h / 2, w, h, 44, rgba(panel));
  ctx.beginPath();
  roundRectPath(ctx, -w / 2 + 1, -h / 2 + 1, w - 2, h - 2, 43);
  ctx.lineWidth = 2;
  ctx.strokeStyle = "rgba(255,255,255,0.1)";
  ctx.stroke();
  clearShadow(ctx);
}

function drawTitle(ctx: Ctx2D, p: FigureProps, family: string, w: number, top: number, alpha: number): void {
  if (!p.title) return;
  let size = 48;
  ctx.font = fontString({ family, weight: 800, size });
  const tw = ctx.measureText(p.title).width;
  if (tw > w - PAD * 2) size = Math.max(20, (size * (w - PAD * 2)) / tw);
  ctx.save();
  ctx.globalAlpha *= alpha;
  ctx.font = fontString({ family, weight: 800, size });
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillStyle = rgba(p.color || "#ffffff", 0.9);
  ctx.fillText(p.title, 0, top + TITLE_H / 2 + 6);
  ctx.restore();
}

/** Ход появления элемента формулы по его номеру: «пишется» с перекрытием в несколько знаков. */
export function formulaReveal(prog: number, steps: number, build: FigureProps["build"]): (order: number) => number {
  if (build === "none") return () => 1;
  if (build === "fade") return () => clamp01(prog);
  const n = Math.max(1, steps);
  const overlap = Math.min(3, Math.max(1, n * 0.25));
  return (order) => clamp01((prog * (n + overlap) - order) / overlap);
}

function asChart(layer: FigureLayer): ChartLayer {
  const p = layer.props;
  return {
    ...layer,
    type: "chart",
    props: {
      kind: p.chart ?? "bar",
      data: Array.isArray(p.data) ? p.data : [],
      w: p.w ?? FIGURE_DEFAULTS.chartW,
      h: p.h ?? FIGURE_DEFAULTS.chartH,
      palette: p.palette,
      font: p.font,
      labelColor: p.color,
      showValues: p.showValues,
      title: p.title,
      panel: p.panel,
      glow: p.glow,
      centerLabel: p.centerLabel,
    },
  } as ChartLayer;
}

export const figureRenderer: LayerRenderer<FigureLayer> = {
  multipart: true,
  measure(ctx, layer) {
    const { w, h } = figureSize(ctx, layer.props);
    return { w, h };
  },
  draw(ctx, layer, st, env, frame) {
    const p = layer.props;
    const prog = p.build === "none" ? 1 : clamp01(st.progress);
    if (p.kind === "chart") {
      if (!p.data?.length) return;
      chartRenderer.draw(ctx, asChart(layer), { ...st, progress: p.build === "none" ? 1 : ease("outCubic", prog) }, env, frame);
      return;
    }
    const family = p.kind === "formula" ? formulaFamily(p) : p.font || envFont(env);
    const { w, h, k } = figureSize(ctx, p);
    drawPanel(ctx, p, w, h);
    const titleH = p.title ? TITLE_H : 0;
    drawTitle(ctx, p, p.font || envFont(env), w, -h / 2 + (p.panel === null ? 0 : 12), p.build === "write" || p.build === undefined ? clamp01(prog * 4) : 1);
    if (p.kind === "formula") {
      if (!p.tex?.trim()) return;
      const size = Math.max(16, p.size ?? FIGURE_DEFAULTS.formulaSize);
      const lay = layoutTex(ctx, p.tex, size, family, p.weight ?? 600, p.align ?? "center");
      const pad = p.panel === null ? 8 : PAD;
      ctx.save();
      // Содержимое — по центру под подписью; (0, 0) вёрстки — левый край базовой линии первой строки.
      const innerTop = -h / 2 + titleH + pad;
      ctx.translate(-(lay.box.w * k) / 2, innerTop + lay.box.asc * k);
      ctx.scale(k, k);
      drawTex(ctx, lay, {
        color: p.color || "#ffffff",
        accent: p.accent || "#FFC53D",
        family,
        weight: p.weight ?? 600,
        reveal: formulaReveal(prog, lay.steps, p.build),
      });
      ctx.restore();
      return;
    }
    // diagram
    const inner = { w: w - PAD * 2, h: h - PAD * 2 - titleH };
    const geo = diagramGeometry(ctx, p, family, inner);
    if (!geo.nodes.length) return;
    ctx.save();
    ctx.translate(0, titleH / 2);
    drawDiagram(ctx, geo, p, family, prog, p.build !== "fade" && p.build !== "none");
    ctx.restore();
  },
};
