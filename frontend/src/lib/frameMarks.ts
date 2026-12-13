/**
 * Пометки на кадре для ИИ-правок: чистая геометрия и метки (сервер — app/frame_marks.py).
 *
 * Идея — OpenCraft browser-annotation (MIT-0), V2: у пометки номер, у цели — неизменный id и метка «1A», «1B»…;
 * удалённая цель букву не освобождает (метки не перенумеровываются). Цель — прямоугольник или точка в пикселях кадра.
 * Слои под целью — по рамкам слоёв в момент кадра (как попадание мышью), сверху вниз, с долей перекрытия.
 *
 * Модуль без импортов: тесты гоняют его node как есть (tests/test_frontend_frame_marks.py).
 */

export type MarkKind = "rect" | "point";

export interface MarkLayer {
  id: string;
  type?: string;
  label?: string;
  text?: string;
  /** Доля цели, которую закрывает слой (у точки — 1). */
  cover?: number;
  box?: { x: number; y: number; w: number; h: number };
}

export interface MarkSelection {
  id: string;
  label: string;
  kind: MarkKind;
  x: number;
  y: number;
  w: number;
  h: number;
  note: string;
  status?: "open" | "resolved";
  layers: MarkLayer[];
}

export interface StyleIntent {
  selection_id: string;
  property: string;
  value: string;
}

export interface TextReplacement {
  selection_id: string;
  layer_id?: string;
  before: string;
  /** Пусто — убрать текст. */
  after: string;
}

/** Рамка слоя по осям в пикселях кадра (повёрнутую рамку берём габаритом). */
export interface LayerRect {
  id: string;
  type?: string;
  label?: string;
  text?: string;
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

/** Следующая метка цели: 1A … 1Z, 1AA. issued — все выданные в этой пометке, удалённые тоже. */
export function nextMarkLabel(num: number, issued: readonly string[]): string {
  const prefix = String(Math.max(1, Math.floor(num)));
  let ordinal = 0;
  for (const label of issued) {
    if (!label.startsWith(prefix)) continue;
    const suffix = label.slice(prefix.length);
    if (!/^[A-Z]{1,3}$/.test(suffix)) continue;
    let v = 0;
    for (const ch of suffix) v = v * 26 + ch.charCodeAt(0) - 64;
    ordinal = Math.max(ordinal, v);
  }
  let v = ordinal + 1;
  let suffix = "";
  while (v > 0) {
    v -= 1;
    suffix = String.fromCharCode(65 + (v % 26)) + suffix;
    v = Math.floor(v / 26);
  }
  return prefix + suffix;
}

/**
 * Протяг мышью по превью (доли экрана превью) → цель в пикселях кадра. Короткий протяг (меньше ~1.5 % кадра) —
 * точка там, где отпустили.
 */
export function markGeometry(
  a: { x: number; y: number },
  b: { x: number; y: number },
  fw: number,
  fh: number,
): Pick<MarkSelection, "kind" | "x" | "y" | "w" | "h"> {
  const clamp = (v: number) => Math.max(0, Math.min(1, v));
  const x0 = clamp(Math.min(a.x, b.x));
  const x1 = clamp(Math.max(a.x, b.x));
  const y0 = clamp(Math.min(a.y, b.y));
  const y1 = clamp(Math.max(a.y, b.y));
  const w = Math.round((x1 - x0) * fw);
  const h = Math.round((y1 - y0) * fh);
  if (w < fw * 0.015 && h < fh * 0.015) {
    return { kind: "point", x: Math.round(clamp(b.x) * fw), y: Math.round(clamp(b.y) * fh), w: 0, h: 0 };
  }
  return { kind: "rect", x: Math.round(x0 * fw), y: Math.round(y0 * fh), w: Math.max(1, w), h: Math.max(1, h) };
}

/** Слои под целью: rects — снизу вверх (порядок рисования); ответ — сверху вниз, не больше max. */
export function layersUnder(sel: Pick<MarkSelection, "kind" | "x" | "y" | "w" | "h">, rects: readonly LayerRect[], max = 8): MarkLayer[] {
  const out: MarkLayer[] = [];
  for (let i = rects.length - 1; i >= 0 && out.length < max; i--) {
    const r = rects[i];
    let cover: number;
    if (sel.kind === "point") {
      if (sel.x < r.x0 || sel.x > r.x1 || sel.y < r.y0 || sel.y > r.y1) continue;
      cover = 1;
    } else {
      const ix = Math.min(sel.x + sel.w, r.x1) - Math.max(sel.x, r.x0);
      const iy = Math.min(sel.y + sel.h, r.y1) - Math.max(sel.y, r.y0);
      if (ix <= 0 || iy <= 0) continue;
      const inter = ix * iy;
      const layerArea = Math.max(1, (r.x1 - r.x0) * (r.y1 - r.y0));
      // Цель внутри большого слоя (фон) и маленький слой внутри цели — оба «под пометкой»: берём большую из долей.
      cover = Math.max(inter / Math.max(1, sel.w * sel.h), inter / layerArea);
      if (cover < 0.05) continue;
    }
    const layer: MarkLayer = {
      id: r.id,
      cover: Math.round(Math.min(1, cover) * 1000) / 1000,
      box: { x: Math.round(r.x0), y: Math.round(r.y0), w: Math.round(r.x1 - r.x0), h: Math.round(r.y1 - r.y0) },
    };
    if (r.type) layer.type = r.type;
    if (r.label) layer.label = r.label;
    if (r.text) layer.text = r.text.slice(0, 300);
    out.push(layer);
  }
  return out;
}

/** Цвет метки: открытая — янтарный, сделанная — зелёный, черновик — розовый. */
export function markColor(state: "draft" | "open" | "resolved"): string {
  return state === "resolved" ? "#34d399" : state === "open" ? "#ffb84d" : "#ff4d8d";
}

/**
 * Нарисовать цели с метками на холсте снимка (W×H — его размер, кадр fw×fh): рамка или кружок и плашка «1A».
 * Тот же вид, что у наложения на превью, — агент видит ровно то, что владелец.
 */
export function drawMarks(
  ctx: CanvasRenderingContext2D,
  sels: readonly Pick<MarkSelection, "kind" | "x" | "y" | "w" | "h" | "label">[],
  fw: number,
  fh: number,
  W: number,
  H: number,
  color = "#ff4d8d",
): void {
  const kx = W / fw;
  const ky = H / fh;
  const unit = Math.max(1, W / 540);
  ctx.save();
  ctx.lineWidth = 3 * unit;
  ctx.font = `700 ${Math.round(15 * unit)}px system-ui, sans-serif`;
  ctx.textBaseline = "middle";
  for (const s of sels) {
    const x = s.x * kx;
    const y = s.y * ky;
    ctx.strokeStyle = color;
    ctx.shadowColor = "rgba(0,0,0,0.7)";
    ctx.shadowBlur = 4 * unit;
    let tagX = x;
    let tagY = y;
    if (s.kind === "point") {
      const r = 14 * unit;
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(x, y, 2.5 * unit, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
      tagX = x + r * 0.7;
      tagY = y - r * 0.7;
    } else {
      ctx.strokeRect(x, y, s.w * kx, s.h * ky);
    }
    ctx.shadowBlur = 0;
    const tw = ctx.measureText(s.label).width + 10 * unit;
    const th = 20 * unit;
    const bx = Math.max(0, Math.min(W - tw, tagX));
    const by = Math.max(0, Math.min(H - th, tagY - th - 2 * unit < 0 ? tagY + 2 * unit : tagY - th - 2 * unit));
    ctx.fillStyle = color;
    ctx.fillRect(bx, by, tw, th);
    ctx.fillStyle = "#14101c";
    ctx.fillText(s.label, bx + 5 * unit, by + th / 2 + 0.5 * unit);
  }
  ctx.restore();
}
