/**
 * Код-слой («мотив», docs/motion/code-layer.md): страница агента с `render(t)`.
 *
 * На холсте движок его не рисует: в рендере сервис заранее превращает слой в анимацию картинки (webm с альфой,
 * app/code_layer.expand_code_layers), в превью страница живёт в песочнице iframe поверх холста (codeframes.ts)
 * с тем же `render(t)`. Здесь — только размер (рамка выделения, попадание мышью, маски) и тонкая рамка-заглушка,
 * если страницы ещё нет.
 */
import type { CodeLayer } from "../types";
import type { LayerRenderer } from "./common";

export const CODE_DEFAULT_W = 1080;
export const CODE_DEFAULT_H = 600;

export function codeSize(layer: CodeLayer): { w: number; h: number } {
  const w = Number(layer.props?.w) > 0 ? Number(layer.props.w) : CODE_DEFAULT_W;
  const h = Number(layer.props?.h) > 0 ? Number(layer.props.h) : CODE_DEFAULT_H;
  return { w, h };
}

export const codeRenderer: LayerRenderer<CodeLayer> = {
  measure(_ctx, layer) {
    return codeSize(layer);
  },
  draw(ctx, layer) {
    if (String(layer.props?.html ?? "").trim()) return;
    const { w, h } = codeSize(layer);
    ctx.save();
    ctx.setLineDash([16, 12]);
    ctx.lineWidth = 4;
    ctx.strokeStyle = "rgba(255,255,255,0.6)";
    ctx.strokeRect(-w / 2, -h / 2, w, h);
    ctx.restore();
  },
};
