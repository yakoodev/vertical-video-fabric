/**
 * Схема слоя `figure` (kind diagram): блоки со стрелками и подписями, авто-раскладка слева направо (lr)
 * или сверху вниз (tb) по «уровням» графа, прорисовка шаг за шагом: блоки уровня k появляются, потом
 * стрелки из них тянутся к следующим. Чистая функция props и хода progress 0..1 — превью = рендер.
 *
 * Раскладка: уровень узла — длиннейший путь от узлов без входящих (обратные рёбра цикла не считаются);
 * без рёбер — все в ряд по порядку. Внутри уровня — порядок появления в списке, потом один проход по
 * среднему месту предков (меньше пересечений). Подписи ужимаются по ширине колонки.
 */
import { fontString } from "../fonts";
import type { Ctx2D, FigureEdge, FigureNode, FigureProps } from "../types";

export const DIAGRAM_MAX_NODES = 12;
export const DIAGRAM_MAX_EDGES = 16;
const DEFAULT_ACCENT = "#8B5CF6";

export type DiagramGeo = {
  nodes: { node: FigureNode; rank: number; cx: number; cy: number; w: number; h: number; size: number }[];
  edges: { edge: FigureEdge; from: number; to: number; pts: [number, number][]; back: boolean }[];
  ranks: number;
};

const clamp01 = (v: number) => (v < 0 ? 0 : v > 1 ? 1 : v);
const easeOut = (v: number) => 1 - Math.pow(1 - clamp01(v), 3);
const easeBack = (v: number) => {
  const t = clamp01(v);
  const c = 1.6;
  return 1 + (c + 1) * Math.pow(t - 1, 3) + c * Math.pow(t - 1, 2);
};

export function diagramNodes(p: FigureProps): FigureNode[] {
  const seen = new Set<string>();
  const out: FigureNode[] = [];
  (Array.isArray(p.nodes) ? p.nodes : []).forEach((n, i) => {
    if (!n || out.length >= DIAGRAM_MAX_NODES) return;
    const id = String(n.id ?? "") || `n${i + 1}`;
    if (seen.has(id)) return;
    seen.add(id);
    out.push({ ...n, id, label: String(n.label ?? "") });
  });
  return out;
}

/** Уровни узлов: длиннейший путь от истоков; обратные рёбра (в цикле) — помечены `back`. */
export function diagramRanks(nodes: FigureNode[], edges: FigureEdge[]): { rank: number[]; back: Set<number> } {
  const index = new Map(nodes.map((n, i) => [n.id, i]));
  const out: number[][] = nodes.map(() => []);
  const valid: [number, number, number][] = [];
  edges.forEach((e, k) => {
    const a = index.get(String(e.from));
    const b = index.get(String(e.to));
    if (a === undefined || b === undefined || a === b) return;
    valid.push([a, b, k]);
    out[a].push(k);
  });
  // DFS: ребро в узел «на стеке» — обратное.
  const state = nodes.map(() => 0);
  const back = new Set<number>();
  const visit = (u: number) => {
    state[u] = 1;
    for (const [a, b, k] of valid) {
      if (a !== u) continue;
      if (state[b] === 1) back.add(k);
      else if (state[b] === 0) visit(b);
    }
    state[u] = 2;
  };
  nodes.forEach((_, i) => {
    if (state[i] === 0) visit(i);
  });
  const rank = nodes.map(() => 0);
  if (!valid.length) return { rank: nodes.map((_, i) => i), back };
  for (let pass = 0; pass < nodes.length; pass++) {
    let moved = false;
    for (const [a, b, k] of valid) {
      if (back.has(k)) continue;
      if (rank[b] < rank[a] + 1) {
        rank[b] = rank[a] + 1;
        moved = true;
      }
    }
    if (!moved) break;
  }
  return { rank, back };
}

/** Где стоят блоки и как идут стрелки (px от центра слоя). `ctx` меряет подписи. */
export function diagramGeometry(ctx: Ctx2D, p: FigureProps, family: string, inner: { w: number; h: number }): DiagramGeo {
  const nodes = diagramNodes(p);
  const edges = (Array.isArray(p.edges) ? p.edges : []).slice(0, DIAGRAM_MAX_EDGES);
  const { rank, back } = diagramRanks(nodes, edges);
  const R = nodes.length ? Math.max(...rank) + 1 : 0;
  const byRank: number[][] = Array.from({ length: R }, () => []);
  nodes.forEach((_, i) => byRank[rank[i]].push(i));
  // Один проход «по среднему предков»: блок встаёт ближе к тем, из кого в него идут стрелки.
  const pos = new Map<number, number>();
  byRank.forEach((ids) => ids.forEach((id, j) => pos.set(id, j / Math.max(1, ids.length - 1 || 1))));
  for (let r = 1; r < R; r++) {
    const score = (id: number) => {
      const from = edges
        .map((e) => [nodes.findIndex((n) => n.id === String(e.from)), nodes.findIndex((n) => n.id === String(e.to))])
        .filter(([a, b]) => b === id && a >= 0 && rank[a] < r)
        .map(([a]) => pos.get(a) ?? 0);
      return from.length ? from.reduce((s, v) => s + v, 0) / from.length : (pos.get(id) ?? 0);
    };
    byRank[r] = [...byRank[r]].sort((a, b) => score(a) - score(b) || a - b);
    byRank[r].forEach((id, j) => pos.set(id, byRank[r].length > 1 ? j / (byRank[r].length - 1) : 0.5));
  }
  const lr = (p.direction ?? "lr") !== "tb";
  const W = inner.w;
  const H = inner.h;
  // Шаг колонки (по главной оси) и ряда (поперёк).
  const mainSpan = lr ? W : H;
  const crossSpan = lr ? H : W;
  const colStep = mainSpan / Math.max(1, R);
  const baseSize = Math.max(18, p.size ?? 40);
  const labeled = edges.some((e) => e && e.label);
  const geoNodes: DiagramGeo["nodes"] = [];
  byRank.forEach((ids, r) => {
    const crossStep = crossSpan / ids.length;
    ids.forEach((id, j) => {
      const node = nodes[id];
      const main = -mainSpan / 2 + colStep * (r + 0.5);
      const cross = -crossSpan / 2 + crossStep * (j + 0.5);
      // Ширина блока — по подписи, не шире колонки (lr) / ряда (tb).
      // Подписи на стрелках — блоки уже, чтобы между ними было место для подписи.
      // Круг и ромб тратят углы впустую — им шире (но не во всю колонку).
      const roomy = node.shape === "circle" || node.shape === "diamond";
      const maxW = lr ? colStep * (labeled ? (roomy ? 0.8 : 0.62) : roomy ? 0.88 : 0.78) : crossStep * 0.86;
      const maxH = (lr ? crossStep * 0.78 : colStep * 0.6);
      const lines = (node.label || " ").split("\n");
      const textW = (sz: number) => {
        ctx.font = fontString({ family, weight: 700, size: sz });
        return Math.max(...lines.map((s) => ctx.measureText(s).width));
      };
      const textH = (sz: number) => sz * (1.25 * lines.length) + (node.sub ? sz * 0.95 : 0);
      // Какая доля ширины/высоты фигуры отдана подписи: у круга и ромба углы пустые.
      const [kw, kh] = node.shape === "circle" ? [0.74, 0.62] : node.shape === "diamond" ? [0.66, 0.5] : [1, 1];
      let size = baseSize;
      const tw0 = textW(size);
      let w: number;
      let h: number;
      if (node.shape === "circle") {
        w = h = Math.min(maxW, maxH * 1.35, Math.max((tw0 + size * 0.8) / kw, textH(size) / kh));
      } else {
        w = Math.min(maxW, Math.max((tw0 + size * 1.6) / kw, size * 3.2));
        h = Math.min(maxH * (node.shape === "diamond" ? 1.1 : 1), (textH(size) + size * 1.1) / kh);
      }
      // Подпись не влезает в фигуру — меньше кегль (не меньше 14 px).
      const availW = w * kw - size * (node.shape === "circle" || node.shape === "diamond" ? 0.4 : 1.2);
      if (tw0 > availW) size = Math.max(14, (size * availW) / tw0);
      const availH = h * kh - size * (node.shape ? 0.2 : 0.9);
      if (textH(size) > availH) size = Math.max(14, (size * availH) / textH(size));
      geoNodes.push({ node, rank: r, cx: lr ? main : cross, cy: lr ? cross : main, w, h, size });
    });
  });
  const at = new Map(geoNodes.map((g, i) => [g.node.id, i]));
  const geoEdges: DiagramGeo["edges"] = [];
  edges.forEach((edge, k) => {
    const a = at.get(String(edge.from));
    const b = at.get(String(edge.to));
    if (a === undefined || b === undefined || a === b) return;
    geoEdges.push({ edge, from: a, to: b, pts: edgePoints(geoNodes[a], geoNodes[b], lr, back.has(k)), back: back.has(k) });
  });
  return { nodes: geoNodes, edges: geoEdges, ranks: R };
}

type GNode = DiagramGeo["nodes"][number];

/** Точка на краю блока по направлению (dx, dy) от центра. */
function border(n: GNode, dx: number, dy: number): [number, number] {
  const hw = n.w / 2 + 10;
  const hh = n.h / 2 + 10;
  const len = Math.hypot(dx, dy) || 1;
  const ux = dx / len;
  const uy = dy / len;
  const k = Math.min(Math.abs(ux) > 1e-6 ? hw / Math.abs(ux) : Infinity, Math.abs(uy) > 1e-6 ? hh / Math.abs(uy) : Infinity);
  return [n.cx + ux * k, n.cy + uy * k];
}

function edgePoints(a: GNode, b: GNode, lr: boolean, back: boolean): [number, number][] {
  const out: [number, number][] = [];
  if (back || a.rank === b.rank) {
    // Обратная стрелка цикла или в своём уровне — дугой в сторону.
    const s = border(a, lr ? 0 : 1, lr ? 1 : 0);
    const e = border(b, lr ? 0 : 1, lr ? 1 : 0);
    const bulge = Math.max(a.h, a.w) * 0.9;
    const c: [number, number] = lr ? [(s[0] + e[0]) / 2, Math.max(s[1], e[1]) + bulge] : [Math.max(s[0], e[0]) + bulge, (s[1] + e[1]) / 2];
    for (let i = 0; i <= 28; i++) {
      const t = i / 28;
      const m = 1 - t;
      out.push([m * m * s[0] + 2 * m * t * c[0] + t * t * e[0], m * m * s[1] + 2 * m * t * c[1] + t * t * e[1]]);
    }
    return out;
  }
  // Из середины ближнего края блока, чуть к соседу (не больше трети края).
  const off = (d: number, half: number) => Math.max(-half * 0.6, Math.min(half * 0.6, d * 0.2));
  const s: [number, number] = lr ? [a.cx + a.w / 2 + 8, a.cy + off(b.cy - a.cy, a.h / 2)] : [a.cx + off(b.cx - a.cx, a.w / 2), a.cy + a.h / 2 + 8];
  const e: [number, number] = lr ? [b.cx - b.w / 2 - 8, b.cy + off(a.cy - b.cy, b.h / 2)] : [b.cx + off(a.cx - b.cx, b.w / 2), b.cy - b.h / 2 - 8];
  // S-кривая по главной оси: прямо, если блоки на одной линии. Через уровень и больше — дугой в сторону,
  // чтобы не пройти сквозь блоки между ними.
  const mid = lr ? (s[0] + e[0]) / 2 : (s[1] + e[1]) / 2;
  const span = Math.abs(b.rank - a.rank);
  const bulge = span > 1 ? (lr ? Math.max(a.h, b.h) : Math.max(a.w, b.w)) * 0.5 : 0;
  const c1: [number, number] = lr ? [mid, s[1] + bulge] : [s[0] + bulge, mid];
  const c2: [number, number] = lr ? [mid, e[1] + bulge] : [e[0] + bulge, mid];
  for (let i = 0; i <= 28; i++) {
    const t = i / 28;
    const m = 1 - t;
    out.push([
      m * m * m * s[0] + 3 * m * m * t * c1[0] + 3 * m * t * t * c2[0] + t * t * t * e[0],
      m * m * m * s[1] + 3 * m * m * t * c1[1] + 3 * m * t * t * c2[1] + t * t * t * e[1],
    ]);
  }
  return out;
}

/** Моменты шагов: блок уровня r — шаг 2r, стрелки из уровня r — шаг 2r+1. Всего шагов. */
export function diagramSteps(geo: DiagramGeo): number {
  return Math.max(1, geo.ranks * 2 - 1);
}

function nodePath(ctx: Ctx2D, n: GNode): void {
  const x = n.cx - n.w / 2;
  const y = n.cy - n.h / 2;
  ctx.beginPath();
  switch (n.node.shape) {
    case "circle":
      ctx.ellipse(n.cx, n.cy, n.w / 2, n.h / 2, 0, 0, Math.PI * 2);
      return;
    case "diamond":
      ctx.moveTo(n.cx, y);
      ctx.lineTo(x + n.w, n.cy);
      ctx.lineTo(n.cx, y + n.h);
      ctx.lineTo(x, n.cy);
      ctx.closePath();
      return;
    default: {
      const r = n.node.shape === "pill" ? n.h / 2 : Math.min(28, n.h * 0.28);
      const rr = Math.min(r, n.w / 2, n.h / 2);
      ctx.moveTo(x + rr, y);
      ctx.arcTo(x + n.w, y, x + n.w, y + n.h, rr);
      ctx.arcTo(x + n.w, y + n.h, x, y + n.h, rr);
      ctx.arcTo(x, y + n.h, x, y, rr);
      ctx.arcTo(x, y, x + n.w, y, rr);
      ctx.closePath();
    }
  }
}

function partial(ctx: Ctx2D, pts: [number, number][], frac: number): { end: [number, number]; angle: number } {
  let total = 0;
  for (let i = 1; i < pts.length; i++) total += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
  let left = total * clamp01(frac);
  ctx.moveTo(pts[0][0], pts[0][1]);
  let end = pts[0];
  let angle = 0;
  for (let i = 1; i < pts.length; i++) {
    const [ax, ay] = pts[i - 1];
    const [bx, by] = pts[i];
    const seg = Math.hypot(bx - ax, by - ay);
    if (seg <= 0) continue;
    angle = Math.atan2(by - ay, bx - ax);
    if (left >= seg) {
      ctx.lineTo(bx, by);
      end = pts[i];
      left -= seg;
      continue;
    }
    const k = left / seg;
    end = [ax + (bx - ax) * k, ay + (by - ay) * k];
    ctx.lineTo(end[0], end[1]);
    break;
  }
  return { end, angle };
}

/** Нарисовать схему: центр слоя — (0, 0); `prog` — ход появления 0..1 (build none — 1). */
export function drawDiagram(ctx: Ctx2D, geo: DiagramGeo, p: FigureProps, family: string, prog: number, write: boolean): void {
  const steps = diagramSteps(geo);
  const local = write ? prog * (steps + 0.6) : steps + 1;
  const fade = write ? 1 : clamp01(prog);
  const accent = p.accent || DEFAULT_ACCENT;
  const ink = p.color || "#ffffff";
  const light = p.panel === undefined || p.panel === null ? false : isLightColor(p.panel);
  // Стрелки — под блоками.
  for (const e of geo.edges) {
    const from = geo.nodes[e.from];
    const a = clamp01(local - (from.rank * 2 + 1));
    if (a <= 0) continue;
    const draw = easeOut(a);
    ctx.save();
    ctx.globalAlpha *= fade;
    ctx.strokeStyle = e.edge.dashed ? withAlpha(ink, 0.7) : accent;
    ctx.lineWidth = Math.max(4, from.size * 0.14);
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    if (e.edge.dashed) ctx.setLineDash([ctx.lineWidth * 2.2, ctx.lineWidth * 1.8]);
    ctx.beginPath();
    const { end, angle } = partial(ctx, e.pts, draw);
    ctx.stroke();
    ctx.setLineDash([]);
    if (draw > 0.6) {
      const k = clamp01((draw - 0.6) / 0.4);
      const L = from.size * 0.55 * k;
      ctx.fillStyle = e.edge.dashed ? withAlpha(ink, 0.7) : accent;
      ctx.beginPath();
      ctx.moveTo(end[0] + Math.cos(angle) * L * 0.25, end[1] + Math.sin(angle) * L * 0.25);
      ctx.lineTo(end[0] - Math.cos(angle - 0.5) * L, end[1] - Math.sin(angle - 0.5) * L);
      ctx.lineTo(end[0] - Math.cos(angle + 0.5) * L, end[1] - Math.sin(angle + 0.5) * L);
      ctx.closePath();
      ctx.fill();
    }
    if (e.edge.label && draw > 0.4) {
      const at = e.pts[Math.floor(e.pts.length / 2)];
      const size = Math.max(16, from.size * 0.62);
      ctx.globalAlpha *= clamp01((draw - 0.4) / 0.4);
      ctx.font = fontString({ family, weight: 700, size });
      const tw = ctx.measureText(e.edge.label).width;
      // Подпись — над стрелкой (lr) или справа от неё (tb), а не поверх линии.
      const lrDir = (p.direction ?? "lr") !== "tb";
      const mid: [number, number] = e.back ? at : lrDir ? [at[0], at[1] - size * 0.95] : [at[0] + tw / 2 + size * 0.7, at[1]];
      ctx.fillStyle = light ? "rgba(255,255,255,0.92)" : "rgba(12,10,24,0.88)";
      roundRect(ctx, mid[0] - tw / 2 - size * 0.45, mid[1] - size * 0.72, tw + size * 0.9, size * 1.44, size * 0.5);
      ctx.fill();
      ctx.fillStyle = light ? "#111111" : ink;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(e.edge.label, mid[0], mid[1] + size * 0.04);
    }
    ctx.restore();
  }
  for (const n of geo.nodes) {
    const a = clamp01(local - n.rank * 2);
    if (a <= 0) continue;
    const color = n.node.color || accent;
    const s = 0.82 + 0.18 * easeBack(a);
    ctx.save();
    ctx.globalAlpha *= clamp01(a * 2) * fade;
    ctx.translate(n.cx, n.cy);
    ctx.scale(s, s);
    ctx.translate(-n.cx, -n.cy);
    nodePath(ctx, n);
    ctx.fillStyle = light ? "#ffffff" : mix(color, "#0d0b1a", 0.78);
    ctx.fill();
    ctx.lineWidth = Math.max(3, n.size * 0.11);
    ctx.strokeStyle = color;
    ctx.stroke();
    const lines = (n.node.label || "").split("\n");
    ctx.fillStyle = light ? "#111111" : ink;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.font = fontString({ family, weight: 700, size: n.size });
    const lh = n.size * 1.25;
    const sub = n.node.sub ? n.size * 0.95 : 0;
    const y0 = n.cy - ((lines.length - 1) * lh + sub) / 2;
    lines.forEach((line, i) => ctx.fillText(line, n.cx, y0 + i * lh));
    if (n.node.sub) {
      ctx.font = fontString({ family, weight: 500, size: n.size * 0.66 });
      ctx.fillStyle = light ? "#444444" : withAlpha(ink, 0.72);
      ctx.fillText(n.node.sub, n.cx, y0 + (lines.length - 1) * lh + sub);
    }
    ctx.restore();
  }
}

function roundRect(ctx: Ctx2D, x: number, y: number, w: number, h: number, r: number): void {
  const rr = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rr, y);
  ctx.arcTo(x + w, y, x + w, y + h, rr);
  ctx.arcTo(x + w, y + h, x, y + h, rr);
  ctx.arcTo(x, y + h, x, y, rr);
  ctx.arcTo(x, y, x + w, y, rr);
  ctx.closePath();
}

function hex(color: string): [number, number, number] | null {
  const m = /^#([0-9a-f]{3}|[0-9a-f]{6})([0-9a-f]{2})?$/i.exec(color.trim());
  if (!m) return null;
  const h = m[1].length === 3 ? m[1].split("").map((c) => c + c).join("") : m[1];
  const n = parseInt(h, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function mix(a: string, b: string, k: number): string {
  const x = hex(a);
  const y = hex(b);
  if (!x || !y) return b;
  const m = (i: number) => Math.round(x[i] + (y[i] - x[i]) * k);
  return `rgb(${m(0)},${m(1)},${m(2)})`;
}

function withAlpha(color: string, alpha: number): string {
  const c = hex(color);
  return c ? `rgba(${c[0]},${c[1]},${c[2]},${alpha})` : color;
}

function isLightColor(color: string): boolean {
  const c = hex(color);
  return Boolean(c && 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2] > 165);
}
