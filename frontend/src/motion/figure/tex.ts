/**
 * Формулы слоя `figure` (kind formula): свой маленький TeX — разбор подмножества и вёрстка в список
 * примитивов (текст, линейки, векторные знаки), которые рисуются на Canvas одинаково в превью и в
 * рендере (@napi-rs/canvas). Ни DOM, ни KaTeX: KaTeX верстает в HTML/CSS, а headless-рендеру нужен Canvas.
 *
 * Что умеет: буквы (курсив наклоном — в вендорных шрифтах нет италика), цифры, ^ и _, \frac, \sqrt[n]{},
 * \left( … \right), \text{}, \mathbf{}, \mathrm{}, \color{#hex}{}, \boxed{}, \hl{} (маркер), акценты \hat \bar
 * \vec \dot \tilde, большие операторы \sum \prod \int \lim (в «выключке» — пределы сверху и снизу), греческие
 * буквы, отношения и стрелки, функции \sin \cos \log …, пробелы \, \: \; \quad, перенос строки \\.
 * Знаков, которых нет в Inter (∈ ∀ ∃ ⊂ ∪ ∩ ∇ ⇒ ≡ …), рисуем векторно. Неизвестная команда — её имя серым.
 *
 * У каждого примитива `order` — номер в порядке чтения: анимация «пишется» по нему (figure.ts).
 * Список команд для проверки на бэкенде — app/motion_schema_figure.py (TEX_COMMANDS), держать вместе.
 */
import { fontString } from "../fonts";
import type { Ctx2D } from "../types";

export const FORMULA_FONT = "Inter";

/* ---------------------------------------------------------------- таблицы */

const GREEK: Record<string, string> = {
  alpha: "α", beta: "β", gamma: "γ", delta: "δ", epsilon: "ε", varepsilon: "ε", zeta: "ζ", eta: "η", theta: "θ",
  vartheta: "θ", iota: "ι", kappa: "κ", lambda: "λ", mu: "μ", nu: "ν", xi: "ξ", pi: "π", rho: "ρ", sigma: "σ",
  tau: "τ", upsilon: "υ", phi: "φ", varphi: "φ", chi: "χ", psi: "ψ", omega: "ω",
  Gamma: "Γ", Delta: "Δ", Theta: "Θ", Lambda: "Λ", Xi: "Ξ", Pi: "Π", Sigma: "Σ", Upsilon: "Υ", Phi: "Φ",
  Psi: "Ψ", Omega: "Ω",
};

type Cls = "ord" | "op" | "bin" | "rel" | "open" | "close" | "punct";

/** Знаки шрифтом: команда → [символ, класс]. */
const SYMBOLS: Record<string, [string, Cls]> = {
  cdot: ["·", "bin"], times: ["×", "bin"], div: ["÷", "bin"], pm: ["±", "bin"], ast: ["∗", "bin"],
  le: ["≤", "rel"], leq: ["≤", "rel"], ge: ["≥", "rel"], geq: ["≥", "rel"], ne: ["≠", "rel"], neq: ["≠", "rel"],
  approx: ["≈", "rel"], to: ["→", "rel"], rightarrow: ["→", "rel"], leftarrow: ["←", "rel"], gets: ["←", "rel"],
  leftrightarrow: ["↔", "rel"], Leftrightarrow: ["⇔", "rel"], iff: ["⇔", "rel"], implies: ["⟹", "rel"],
  longrightarrow: ["⟶", "rel"], infty: ["∞", "ord"], partial: ["∂", "ord"], prime: ["′", "ord"],
  ldots: ["…", "ord"], dots: ["…", "ord"], degree: ["°", "ord"], "%": ["%", "ord"], "$": ["$", "ord"],
  "#": ["#", "ord"], "&": ["&", "ord"], "_": ["_", "ord"], "{": ["{", "open"], "}": ["}", "close"],
  lbrace: ["{", "open"], rbrace: ["}", "close"], vert: ["|", "ord"], mid: ["|", "rel"], parallel: ["‖", "rel"],
  emptyset: ["∅", "ord"], varnothing: ["∅", "ord"], neg: ["¬", "ord"], lnot: ["¬", "ord"], oplus: ["⊕", "bin"],
  otimes: ["⊗", "bin"], perp: ["⊥", "rel"], angle: ["∠", "ord"], triangle: ["△", "ord"], star: ["⋆", "bin"],
  hbar: ["ħ", "ord"], ell: ["ℓ", "ord"], uparrow: ["↑", "rel"], downarrow: ["↓", "rel"],
};

/** Знаки, которых нет в Inter: рисуем векторно (drawGlyph). Ширина — в em. */
const VECTOR: Record<string, [Cls, number]> = {
  in: ["rel", 0.62], notin: ["rel", 0.62], ni: ["rel", 0.62], forall: ["ord", 0.62], exists: ["ord", 0.56],
  subset: ["rel", 0.62], subseteq: ["rel", 0.62], supset: ["rel", 0.62], supseteq: ["rel", 0.62],
  cup: ["bin", 0.62], cap: ["bin", 0.62], nabla: ["ord", 0.7], Rightarrow: ["rel", 0.95], Leftarrow: ["rel", 0.95],
  mp: ["bin", 0.6], propto: ["rel", 0.7], circ: ["bin", 0.42], cdots: ["ord", 0.9], equiv: ["rel", 0.62],
  sim: ["rel", 0.62], wedge: ["bin", 0.56], land: ["bin", 0.56], vee: ["bin", 0.56], lor: ["bin", 0.56],
  setminus: ["bin", 0.5],
};

/** Функции — прямым шрифтом и тонкий пробел после. */
const FUNCS = new Set([
  "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh", "log", "ln", "lg",
  "exp", "det", "dim", "ker", "deg", "arg", "gcd", "Pr", "mod",
]);
/** Большие операторы: символ и «пределы сверху/снизу в выключке». */
const BIG_OPS: Record<string, [string, boolean]> = {
  sum: ["∑", true], prod: ["∏", true], coprod: ["∐", true], int: ["∫", false], iint: ["∬", false],
  oint: ["∮", false], bigcup: ["⋃", true], bigcap: ["⋂", true],
};
const LIMIT_WORDS = new Set(["lim", "max", "min", "sup", "inf", "limsup", "liminf"]);
const SPACES: Record<string, number> = { ",": 0.17, ":": 0.22, ">": 0.22, ";": 0.28, " ": 0.28, quad: 1, qquad: 2, "!": -0.17, enspace: 0.5 };
const ACCENTS = new Set(["hat", "widehat", "bar", "overline", "vec", "dot", "ddot", "tilde", "widetilde", "underline"]);
const NAMED_COLORS: Record<string, string> = {
  red: "#FF4D4F", green: "#2EE59D", blue: "#3DA9FF", yellow: "#FFD43B", orange: "#FF8A3D", purple: "#A78BFA",
  violet: "#A78BFA", pink: "#FF5FD2", cyan: "#00D8C8", white: "#FFFFFF", gray: "#9CA3AF", grey: "#9CA3AF",
  black: "#111111",
};

/** Все команды, которые знает разборщик (для проверки на бэкенде и подсказки агенту). */
export const TEX_COMMANDS: string[] = [...new Set([
  ...Object.keys(GREEK), ...Object.keys(SYMBOLS).filter((k) => /^[a-zA-Z]+$/.test(k)), ...Object.keys(VECTOR),
  ...FUNCS, ...Object.keys(BIG_OPS), ...LIMIT_WORDS, "frac", "dfrac", "tfrac", "sqrt", "left", "right", "text",
  "mathrm", "mathbf", "textbf", "mathit", "mathbb", "mathcal", "mathsf", "textrm", "dfrac", "tfrac", "textcolor", "highlight", "limits", "nolimits", "operatorname", "color", "textcolor", "boxed", "hl", "quad", "qquad",
  "enspace", ...ACCENTS, "langle", "rangle", "lfloor", "rfloor", "lceil", "rceil", "Vert", "displaystyle",
])];

/* ---------------------------------------------------------------- разбор */

type Font = "it" | "rm" | "bf";

export type TexNode =
  | { k: "sym"; text: string; cls: Cls; font: Font }
  | { k: "vec"; name: string; cls: Cls }
  | { k: "group"; body: TexNode[] }
  | { k: "scripts"; base: TexNode | null; sup?: TexNode; sub?: TexNode }
  | { k: "frac"; num: TexNode; den: TexNode }
  | { k: "sqrt"; body: TexNode; index?: TexNode }
  | { k: "bigop"; text: string; limits: boolean; word?: boolean }
  | { k: "delim"; left: string; right: string; body: TexNode }
  | { k: "color"; color: string; body: TexNode }
  | { k: "accent"; kind: string; body: TexNode }
  | { k: "boxed"; body: TexNode }
  | { k: "hl"; body: TexNode }
  | { k: "space"; em: number }
  | { k: "newline" }
  | { k: "unknown"; name: string };

class Parser {
  i = 0;
  constructor(private s: string) {}

  peek(): string {
    return this.s[this.i] ?? "";
  }

  skipSpace(): void {
    while (this.i < this.s.length && /\s/.test(this.s[this.i])) this.i++;
  }

  /** Имя команды после «\»: буквы — слово, иначе один знак. */
  command(): string {
    this.i++; // «\»
    const m = /^[a-zA-Z]+/.exec(this.s.slice(this.i));
    if (m) {
      this.i += m[0].length;
      return m[0];
    }
    const ch = this.s[this.i] ?? "";
    this.i++;
    return ch;
  }

  /** Аргумент в {…} (или один знак/команда); null — нет аргумента. */
  arg(): TexNode | null {
    this.skipSpace();
    if (this.peek() === "{") {
      this.i++;
      const body = this.list("}");
      return { k: "group", body };
    }
    if (!this.peek() || this.peek() === "}") return null;
    return this.atom();
  }

  /** Текст в {…} как есть (для \text и \color). */
  rawArg(): string {
    this.skipSpace();
    if (this.peek() !== "{") {
      const ch = this.peek();
      this.i++;
      return ch;
    }
    this.i++;
    let depth = 1;
    let out = "";
    while (this.i < this.s.length) {
      const ch = this.s[this.i++];
      if (ch === "{") depth++;
      else if (ch === "}" && --depth === 0) break;
      out += ch;
    }
    return out;
  }

  delimToken(): string {
    this.skipSpace();
    if (this.peek() === "\\") {
      const name = this.command();
      if (name === "{" || name === "lbrace") return "{";
      if (name === "}" || name === "rbrace") return "}";
      if (name === "|" || name === "Vert") return "‖";
      if (name === "vert") return "|";
      if (name === "langle") return "⟨";
      if (name === "rangle") return "⟩";
      return name;
    }
    const ch = this.peek();
    this.i++;
    return ch === "<" ? "⟨" : ch === ">" ? "⟩" : ch;
  }

  list(end: string): TexNode[] {
    const out: TexNode[] = [];
    while (this.i < this.s.length) {
      const ch = this.peek();
      if (end && ch === end) {
        this.i++;
        return out;
      }
      if (ch === "}") {
        this.i++; // лишняя закрывающая — пропускаем
        continue;
      }
      if (end === "\\right" && ch === "\\" && this.s.startsWith("\\right", this.i) && !/[a-zA-Z]/.test(this.s[this.i + 6] ?? "")) {
        this.i += 6;
        return out;
      }
      if (/\s/.test(ch)) {
        this.i++;
        continue;
      }
      if (ch === "^" || ch === "_") {
        this.i++;
        const got = this.arg();
        const arg: TexNode = got && got.k === "group" ? got : { k: "group", body: got ? [got] : [] };
        const prev = out.pop();
        let node: TexNode & { k: "scripts" };
        if (prev && prev.k === "scripts" && !(ch === "^" ? prev.sup : prev.sub)) node = prev;
        else node = { k: "scripts", base: prev ?? null };
        if (ch === "^") node.sup = arg;
        else node.sub = arg;
        out.push(node);
        continue;
      }
      if (ch === "'") {
        // Штрих: f' — верхний индекс «′».
        this.i++;
        const prev = out.pop();
        const prime: TexNode = { k: "sym", text: "′", cls: "ord", font: "rm" };
        if (prev && prev.k === "scripts" && (!prev.sup || prev.sup.k === "group")) {
          if (prev.sup && prev.sup.k === "group") prev.sup.body.push(prime);
          else prev.sup = { k: "group", body: [prime] };
          out.push(prev);
        } else out.push({ k: "scripts", base: prev ?? null, sup: { k: "group", body: [prime] } });
        continue;
      }
      if (ch === "&") {
        this.i++;
        out.push({ k: "space", em: 0.5 });
        continue;
      }
      const node = this.atom();
      if (node) out.push(node);
    }
    return out;
  }

  atom(): TexNode | null {
    const ch = this.peek();
    if (ch === "{") {
      this.i++;
      return { k: "group", body: this.list("}") };
    }
    if (ch === "\\") return this.cmd();
    this.i++;
    if (/[0-9]/.test(ch)) {
      // Число целиком: «3,14» и «1 000» — одной группой цифр.
      let text = ch;
      while (/[0-9.]/.test(this.peek()) || (this.peek() === "," && /[0-9]/.test(this.s[this.i + 1] ?? ""))) text += this.s[this.i++];
      return { k: "sym", text, cls: "ord", font: "rm" };
    }
    if (/[a-zA-Z]/.test(ch)) return { k: "sym", text: ch, cls: "ord", font: "it" };
    if ("+-*".includes(ch)) return { k: "sym", text: ch === "-" ? "−" : ch === "*" ? "·" : ch, cls: "bin", font: "rm" };
    if ("=<>".includes(ch)) return { k: "sym", text: ch, cls: "rel", font: "rm" };
    if ("([".includes(ch)) return { k: "sym", text: ch, cls: "open", font: "rm" };
    if (")]".includes(ch)) return { k: "sym", text: ch, cls: "close", font: "rm" };
    if (",;".includes(ch)) return { k: "sym", text: ch, cls: "punct", font: "rm" };
    if (ch === "~") return { k: "space", em: 0.33 };
    // Кириллица и прочие буквы — прямым шрифтом (подписи в формулах: «цена», «итого»).
    return { k: "sym", text: ch, cls: "ord", font: "rm" };
  }

  cmd(): TexNode | null {
    const name = this.command();
    if (name === "\\") return { k: "newline" };
    if (name in SPACES) return { k: "space", em: SPACES[name] };
    if (name in GREEK) return { k: "sym", text: GREEK[name], cls: "ord", font: /^[a-z]/.test(name) ? "it" : "rm" };
    if (name in SYMBOLS) {
      const [text, cls] = SYMBOLS[name];
      return { k: "sym", text, cls, font: "rm" };
    }
    if (name in VECTOR) return { k: "vec", name, cls: VECTOR[name][0] };
    if (FUNCS.has(name)) return { k: "group", body: [{ k: "sym", text: name, cls: "op", font: "rm" }] };
    if (name in BIG_OPS) return { k: "bigop", text: BIG_OPS[name][0], limits: BIG_OPS[name][1] };
    if (LIMIT_WORDS.has(name)) return { k: "bigop", text: name, limits: true, word: true };
    switch (name) {
      case "frac":
      case "dfrac":
      case "tfrac": {
        const num = this.arg() ?? { k: "group", body: [] };
        const den = this.arg() ?? { k: "group", body: [] };
        return { k: "frac", num, den };
      }
      case "sqrt": {
        this.skipSpace();
        let index: TexNode | undefined;
        if (this.peek() === "[") {
          this.i++;
          index = { k: "group", body: this.list("]") };
        }
        return { k: "sqrt", body: this.arg() ?? { k: "group", body: [] }, index };
      }
      case "left": {
        const left = this.delimToken();
        const body: TexNode = { k: "group", body: this.list("\\right") };
        const right = this.delimToken();
        return { k: "delim", left, right, body };
      }
      case "right":
        this.delimToken();
        return null;
      case "text":
      case "textrm":
      case "mathrm":
      case "operatorname":
      case "textbf":
      case "mathbf":
      case "mathbb":
      case "mathcal":
      case "mathsf":
      case "mathit": {
        const font: Font = name === "mathit" ? "it" : ["textbf", "mathbf", "mathbb"].includes(name) ? "bf" : "rm";
        if (name === "text" || name === "textrm" || name === "textbf") {
          const raw = this.rawArg();
          return { k: "group", body: raw ? [{ k: "sym", text: raw, cls: "ord", font }] : [] };
        }
        const arg = this.arg();
        return arg ? restyle(arg, font, name === "operatorname") : null;
      }
      case "color":
      case "textcolor": {
        const color = colorOf(this.rawArg());
        return { k: "color", color, body: this.arg() ?? { k: "group", body: [] } };
      }
      case "boxed":
        return { k: "boxed", body: this.arg() ?? { k: "group", body: [] } };
      case "hl":
      case "highlight":
        return { k: "hl", body: this.arg() ?? { k: "group", body: [] } };
      case "displaystyle":
      case "limits":
      case "nolimits":
        return null;
      case "langle":
        return { k: "sym", text: "⟨", cls: "open", font: "rm" };
      case "rangle":
        return { k: "sym", text: "⟩", cls: "close", font: "rm" };
      default:
        if (ACCENTS.has(name)) return { k: "accent", kind: name, body: this.arg() ?? { k: "group", body: [] } };
        return { k: "unknown", name };
    }
  }
}

function restyle(node: TexNode, font: Font, op = false): TexNode {
  if (node.k === "sym") return { ...node, font, cls: op ? "op" : node.cls };
  if (node.k === "group") return { k: "group", body: node.body.map((n) => restyle(n, font, op)) };
  return node;
}

function colorOf(raw: string): string {
  const v = raw.trim();
  if (/^#[0-9a-fA-F]{3,8}$/.test(v)) return v;
  if (/^[0-9a-fA-F]{6}$/.test(v)) return `#${v}`;
  return NAMED_COLORS[v.toLowerCase()] ?? "#FFD43B";
}

/** Разобрать строку TeX в дерево (ошибок не бывает: непонятное становится текстом). */
export function parseTex(src: string): TexNode[] {
  return new Parser(String(src ?? "")).list("");
}

/** Неизвестные команды строки — для подсказки в инспекторе. */
export function unknownCommands(src: string): string[] {
  const out = new Set<string>();
  const walk = (nodes: TexNode[]) => {
    for (const n of nodes) {
      if (n.k === "unknown") out.add(n.name);
      for (const child of childrenOf(n)) walk([child]);
    }
  };
  walk(parseTex(src));
  return [...out];
}

function childrenOf(n: TexNode): TexNode[] {
  switch (n.k) {
    case "group":
      return n.body;
    case "scripts":
      return [n.base, n.sup, n.sub].filter(Boolean) as TexNode[];
    case "frac":
      return [n.num, n.den];
    case "sqrt":
      return [n.body, ...(n.index ? [n.index] : [])];
    case "delim":
    case "color":
    case "accent":
    case "boxed":
    case "hl":
      return [n.body];
    default:
      return [];
  }
}

/* ---------------------------------------------------------------- вёрстка */

/** Примитив вёрстки: координаты — px относительно левого края и базовой линии формулы. */
export type TexItem =
  | { t: "text"; x: number; y: number; size: number; text: string; font: Font; color: string | null; order: number }
  | { t: "rule"; x: number; y: number; w: number; h: number; color: string | null; order: number }
  | { t: "glyph"; name: string; x: number; y: number; size: number; color: string | null; order: number }
  | { t: "radical"; x: number; y: number; w: number; h: number; top: number; lw: number; color: string | null; order: number }
  | { t: "delim"; ch: string; x: number; y: number; w: number; top: number; bottom: number; lw: number; color: string | null; order: number }
  | { t: "accent"; kind: string; x: number; y: number; w: number; size: number; color: string | null; order: number }
  | { t: "box"; x: number; y: number; w: number; h: number; lw: number; color: string | null; order: number; hl: boolean };

export type TexBox = { w: number; asc: number; desc: number; items: TexItem[] };

type Style = { size: number; level: number; color: string | null; family: string; weight: number; display: boolean };

const ASC = 0.74;
const DESC = 0.24;
const AXIS = 0.27;
const ITALIC_SKEW = 0.2;

export type TexLayout = { box: TexBox; lines: number; steps: number };

const layoutCache = new Map<string, TexLayout>();

/**
 * Вёрстка строки TeX кеглем `size` (px): несколько строк (\\) — друг под другом, `align` внутри общей ширины.
 * Результат кешируется по строке, кеглю и шрифту — ширины меряет `ctx` (те же шрифты в превью и рендере).
 */
export function layoutTex(ctx: Ctx2D, src: string, size: number, family = FORMULA_FONT, weight = 600, align: "left" | "center" | "right" = "center"): TexLayout {
  const key = `${family}|${weight}|${size}|${align}|${src}`;
  const hit = layoutCache.get(key);
  if (hit) return hit;
  const counter = { n: 0 };
  const style: Style = { size, level: 0, color: null, family, weight, display: true };
  const rows: TexNode[][] = [[]];
  for (const node of parseTex(src)) {
    if (node.k === "newline") rows.push([]);
    else rows[rows.length - 1].push(node);
  }
  const boxes = rows.map((r) => hlist(ctx, r, style, counter));
  const width = Math.max(1, ...boxes.map((b) => b.w));
  const gap = size * 0.35;
  const items: TexItem[] = [];
  let y = 0;
  let asc = 0;
  let desc = 0;
  boxes.forEach((b, i) => {
    if (i === 0) {
      asc = b.asc;
      y = 0;
    } else y += boxes[i - 1].desc + gap + b.asc;
    const dx = align === "left" ? 0 : align === "right" ? width - b.w : (width - b.w) / 2;
    items.push(...shift(b.items, dx, y));
    desc = y + b.desc;
  });
  const out: TexLayout = { box: { w: width, asc, desc, items }, lines: boxes.length, steps: counter.n };
  if (layoutCache.size > 200) layoutCache.clear();
  layoutCache.set(key, out);
  return out;
}

function shift(items: TexItem[], dx: number, dy: number): TexItem[] {
  return items.map((it) => ({ ...it, x: it.x + dx, y: it.y + dy }) as TexItem);
}

function measure(ctx: Ctx2D, text: string, st: Style, font: Font): number {
  ctx.font = fontString({ family: st.family, weight: font === "bf" ? 800 : st.weight, size: st.size });
  return ctx.measureText(text).width;
}

const scriptStyle = (st: Style): Style => ({ ...st, size: st.size * (st.level === 0 ? 0.7 : 0.8), level: st.level + 1, display: false });
const fracStyle = (st: Style): Style => ({ ...st, size: st.size * (st.level === 0 ? 0.86 : 0.75), level: st.level + 1, display: false });

/** Пробел между соседними атомами по классам (em), как у TeX в упрощении. */
function spacing(prev: Cls | null, cur: Cls, level: number): number {
  if (!prev || level > 1) return 0;
  const k = level === 1 ? 0.6 : 1;
  if (cur === "rel" || prev === "rel") return prev === "open" || cur === "close" ? 0 : 0.28 * k;
  if (cur === "bin" || prev === "bin") return 0.22 * k;
  if (prev === "punct") return 0.17 * k;
  if (prev === "op" && cur === "ord") return 0.17 * k;
  return 0;
}

type Atom = { box: TexBox; cls: Cls };

function hlist(ctx: Ctx2D, nodes: TexNode[], st: Style, counter: { n: number }): TexBox {
  const atoms: Atom[] = [];
  let prevCls: Cls | null = null;
  for (const node of nodes) {
    if (node.k === "space") {
      atoms.push({ box: { w: node.em * st.size, asc: 0, desc: 0, items: [] }, cls: "ord" });
      continue;
    }
    if (node.k === "newline") continue;
    let cls = clsOf(node);
    // Унарный минус/плюс в начале или после отношения/скобки — не бинарный.
    if (cls === "bin" && (prevCls === null || prevCls === "rel" || prevCls === "open" || prevCls === "bin" || prevCls === "punct")) cls = "ord";
    const box = nodeBox(ctx, node, st, counter);
    atoms.push({ box, cls });
    prevCls = cls;
  }
  const items: TexItem[] = [];
  let x = 0;
  let asc = 0;
  let desc = 0;
  let prev: Cls | null = null;
  for (const a of atoms) {
    x += spacing(prev, a.cls, st.level) * st.size;
    items.push(...shift(a.box.items, x, 0));
    x += a.box.w;
    asc = Math.max(asc, a.box.asc);
    desc = Math.max(desc, a.box.desc);
    prev = a.cls;
  }
  return { w: x, asc: asc || st.size * ASC, desc: desc || st.size * DESC * 0.3, items };
}

function clsOf(node: TexNode): Cls {
  switch (node.k) {
    case "sym":
    case "vec":
      return node.cls;
    case "bigop":
      return "op";
    case "scripts":
      return node.base ? clsOf(node.base) : "ord";
    case "group":
      return node.body.length === 1 && node.body[0].k === "sym" && node.body[0].cls === "op" ? "op" : "ord";
    default:
      return "ord";
  }
}

function symBox(ctx: Ctx2D, text: string, font: Font, st: Style, counter: { n: number }): TexBox {
  const w = measure(ctx, text, st, font) + (font === "it" ? st.size * 0.04 : 0);
  return {
    w,
    asc: st.size * ASC,
    desc: st.size * DESC,
    items: [{ t: "text", x: 0, y: 0, size: st.size, text, font, color: st.color, order: counter.n++ }],
  };
}

function nodeBox(ctx: Ctx2D, node: TexNode, st: Style, counter: { n: number }): TexBox {
  const S = st.size;
  switch (node.k) {
    case "sym":
      return symBox(ctx, node.text, node.font, st, counter);
    case "vec": {
      const w = (VECTOR[node.name]?.[1] ?? 0.6) * S;
      return { w, asc: S * 0.62, desc: S * 0.02, items: [{ t: "glyph", name: node.name, x: 0, y: 0, size: S, color: st.color, order: counter.n++ }] };
    }
    case "unknown":
      return symBox(ctx, `\\${node.name}`, "rm", { ...st, color: "#9CA3AF" }, counter);
    case "group":
      return hlist(ctx, node.body, st, counter);
    case "color":
      return hlist(ctx, [node.body], { ...st, color: node.color }, counter);
    case "space":
      return { w: node.em * S, asc: 0, desc: 0, items: [] };
    case "newline":
      return { w: 0, asc: 0, desc: 0, items: [] };
    case "bigop":
      return bigopBox(ctx, node, null, null, st, counter);
    case "scripts": {
      if (node.base && node.base.k === "bigop") return bigopBox(ctx, node.base, node.sup ?? null, node.sub ?? null, st, counter);
      const base = node.base ? nodeBox(ctx, node.base, st, counter) : { w: 0, asc: S * ASC, desc: 0, items: [] };
      const ss = scriptStyle(st);
      const sup = node.sup ? hlist(ctx, [node.sup], ss, counter) : null;
      const sub = node.sub ? hlist(ctx, [node.sub], ss, counter) : null;
      const italic = node.base && node.base.k === "sym" && node.base.font === "it" ? S * 0.06 : 0;
      const items = [...base.items];
      let asc = base.asc;
      let desc = base.desc;
      let w = base.w;
      const gap = S * 0.04;
      if (sup) {
        const up = Math.max(S * 0.42, base.asc - sup.asc * 0.55);
        items.push(...shift(sup.items, base.w + italic + gap, -up));
        asc = Math.max(asc, up + sup.asc);
        w = Math.max(w, base.w + italic + gap + sup.w);
      }
      if (sub) {
        const down = Math.max(S * (sup ? 0.3 : 0.2), base.desc + sub.asc * 0.25 - S * 0.1);
        items.push(...shift(sub.items, base.w + gap, down));
        desc = Math.max(desc, down + sub.desc);
        w = Math.max(w, base.w + gap + sub.w);
      }
      return { w: w + S * 0.03, asc, desc, items };
    }
    case "frac": {
      const fs = fracStyle(st);
      const num = hlist(ctx, [node.num], fs, counter);
      const barOrder = counter.n++;
      const den = hlist(ctx, [node.den], fs, counter);
      const pad = S * 0.12;
      const w = Math.max(num.w, den.w) + pad * 2;
      const thick = Math.max(2, S * 0.055);
      const axis = S * AXIS;
      const gap = S * 0.12;
      const numBase = -axis - thick / 2 - gap - num.desc;
      const denBase = -axis + thick / 2 + gap + den.asc;
      return {
        w,
        asc: -numBase + num.asc,
        desc: denBase + den.desc,
        items: [
          ...shift(num.items, (w - num.w) / 2, numBase),
          { t: "rule", x: S * 0.04, y: -axis - thick / 2, w: w - S * 0.08, h: thick, color: st.color, order: barOrder },
          ...shift(den.items, (w - den.w) / 2, denBase),
        ],
      };
    }
    case "sqrt": {
      const signOrder = counter.n++;
      const body = hlist(ctx, [node.body], st, counter);
      const gap = S * 0.1;
      const lw = Math.max(2, S * 0.06);
      const top = body.asc + gap + lw;
      const h = top + body.desc + gap * 0.5;
      const signW = S * 0.52;
      const items: TexItem[] = [];
      let lead = 0;
      if (node.index) {
        const ix = hlist(ctx, [node.index], { ...scriptStyle(scriptStyle(st)), level: st.level + 2 }, counter);
        lead = Math.max(0, ix.w - signW * 0.45);
        items.push(...shift(ix.items, 0, -top * 0.55));
      }
      items.push({ t: "radical", x: lead, y: 0, w: signW + body.w + gap, h, top, lw, color: st.color, order: signOrder });
      items.push(...shift(body.items, lead + signW + gap * 0.4, 0));
      return { w: lead + signW + body.w + gap * 1.2, asc: top + lw, desc: h - top, items };
    }
    case "delim": {
      const order = counter.n++;
      const body = hlist(ctx, [node.body], st, counter);
      const ext = Math.max(body.asc - S * AXIS, body.desc + S * AXIS, S * 0.5) + S * 0.08;
      const topY = -S * AXIS - ext;
      const botY = -S * AXIS + ext;
      const lw = Math.max(2, S * 0.06);
      const dw = (ch: string) => (ch === "." ? 0 : ch === "|" || ch === "‖" ? S * 0.3 : S * 0.38);
      const lwid = dw(node.left);
      const rwid = dw(node.right);
      const items: TexItem[] = [];
      if (node.left !== ".") items.push({ t: "delim", ch: node.left, x: 0, y: 0, w: lwid, top: topY, bottom: botY, lw, color: st.color, order });
      items.push(...shift(body.items, lwid + S * 0.05, 0));
      if (node.right !== ".") items.push({ t: "delim", ch: node.right, x: lwid + body.w + S * 0.1, y: 0, w: rwid, top: topY, bottom: botY, lw, color: st.color, order: counter.n++ });
      return { w: lwid + body.w + rwid + S * 0.1, asc: Math.max(body.asc, -topY), desc: Math.max(body.desc, botY), items };
    }
    case "accent": {
      const body = hlist(ctx, [node.body], st, counter);
      const under = node.kind === "underline";
      const y = under ? body.desc + S * 0.08 : -body.asc - S * 0.1;
      const item: TexItem = { t: "accent", kind: node.kind, x: 0, y, w: body.w, size: S, color: st.color, order: counter.n++ };
      return { w: body.w, asc: under ? body.asc : body.asc + S * 0.26, desc: under ? body.desc + S * 0.16 : body.desc, items: [...body.items, item] };
    }
    case "boxed":
    case "hl": {
      const body = hlist(ctx, [node.body], st, counter);
      const pad = S * (node.k === "boxed" ? 0.16 : 0.08);
      const lw = Math.max(2, S * 0.05);
      const box: TexItem = {
        t: "box", x: 0, y: -body.asc - pad, w: body.w + pad * 2, h: body.asc + body.desc + pad * 2, lw,
        color: node.k === "hl" ? null : st.color, order: counter.n++, hl: node.k === "hl",
      };
      // Маркер — под текстом (рисуется первым), рамка — поверх, после содержимого.
      const inner = shift(body.items, pad, 0);
      return { w: body.w + pad * 2, asc: body.asc + pad, desc: body.desc + pad, items: node.k === "hl" ? [box, ...inner] : [...inner, box] };
    }
  }
  return { w: 0, asc: 0, desc: 0, items: [] };
}

function bigopBox(ctx: Ctx2D, op: TexNode & { k: "bigop" }, sup: TexNode | null, sub: TexNode | null, st: Style, counter: { n: number }): TexBox {
  const S = st.size;
  const display = st.display && st.level === 0;
  const opStyle: Style = op.word ? st : { ...st, size: S * (display ? 1.55 : 1.15) };
  const opBox = symBox(ctx, op.text, op.word ? "rm" : "rm", opStyle, counter);
  // Знак суммы/интеграла — на оси формулы; слово lim — на базовой линии.
  const lift = op.word ? 0 : (opBox.asc - opBox.desc) / 2 - S * AXIS - opStyle.size * 0.06;
  const opItems = shift(opBox.items, 0, lift);
  const opAsc = opBox.asc - lift;
  const opDesc = opBox.desc + lift;
  const ss = scriptStyle(st);
  const supB = sup ? hlist(ctx, [sup], ss, counter) : null;
  const subB = sub ? hlist(ctx, [sub], ss, counter) : null;
  if (op.limits && display) {
    const w = Math.max(opBox.w, supB?.w ?? 0, subB?.w ?? 0);
    const items: TexItem[] = shift(opItems, (w - opBox.w) / 2, 0);
    let asc = opAsc;
    let desc = opDesc;
    const gap = S * 0.1;
    if (supB) {
      const base = -opAsc - gap - supB.desc;
      items.push(...shift(supB.items, (w - supB.w) / 2, base));
      asc = -base + supB.asc;
    }
    if (subB) {
      const base = opDesc + gap + subB.asc;
      items.push(...shift(subB.items, (w - subB.w) / 2, base));
      desc = base + subB.desc;
    }
    return { w: w + S * 0.12, asc, desc, items };
  }
  const items: TexItem[] = [...opItems];
  let w = opBox.w;
  let asc = opAsc;
  let desc = opDesc;
  const slant = op.text === "∫" || op.text === "∬" || op.text === "∮" ? S * 0.1 : 0;
  if (supB) {
    const up = opAsc - supB.asc * 0.6;
    items.push(...shift(supB.items, opBox.w + slant, -up));
    asc = Math.max(asc, up + supB.asc);
    w = Math.max(w, opBox.w + slant + supB.w);
  }
  if (subB) {
    const down = opDesc - subB.desc * 0.5;
    items.push(...shift(subB.items, opBox.w - slant * 0.6, down));
    desc = Math.max(desc, down + subB.desc);
    w = Math.max(w, opBox.w + subB.w);
  }
  return { w: w + S * 0.12, asc, desc, items };
}

/* ---------------------------------------------------------------- отрисовка */

export type TexPaint = {
  /** Цвет «чернил» по умолчанию и акцент (маркер \hl, рамка \boxed без своего цвета). */
  color: string;
  accent: string;
  family: string;
  weight: number;
  /** Ход появления элемента 0..1 по его order (figure.ts: «пишется» слева направо). */
  reveal: (order: number) => number;
};

/** Нарисовать вёрстку: (0, 0) — левый край базовой линии первой строки. */
export function drawTex(ctx: Ctx2D, layout: TexLayout, paint: TexPaint): void {
  for (const it of layout.box.items) {
    const a = paint.reveal(it.order);
    if (a <= 0.001) continue;
    const color = it.color ?? paint.color;
    ctx.save();
    switch (it.t) {
      case "text": {
        ctx.globalAlpha *= Math.min(1, a * 1.4);
        const rise = (1 - easeOut(a)) * it.size * 0.18;
        ctx.font = fontString({ family: paint.family, weight: it.font === "bf" ? 800 : paint.weight, size: it.size });
        ctx.textAlign = "left";
        ctx.textBaseline = "alphabetic";
        ctx.fillStyle = color;
        if (it.font === "it") {
          ctx.translate(it.x, it.y + rise);
          ctx.transform(1, 0, -ITALIC_SKEW, 1, 0, 0);
          ctx.fillText(it.text, 0, 0);
        } else ctx.fillText(it.text, it.x, it.y + rise);
        break;
      }
      case "rule":
        ctx.fillStyle = color;
        ctx.fillRect(it.x, it.y, it.w * easeOut(a), it.h);
        break;
      case "glyph":
        ctx.globalAlpha *= Math.min(1, a * 1.4);
        drawGlyph(ctx, it.name, it.x, it.y + (1 - easeOut(a)) * it.size * 0.18, it.size, color);
        break;
      case "radical":
        drawRadical(ctx, it, color, easeOut(a));
        break;
      case "delim":
        ctx.globalAlpha *= Math.min(1, a * 1.6);
        drawDelim(ctx, it, color);
        break;
      case "accent":
        ctx.globalAlpha *= Math.min(1, a * 1.4);
        drawAccent(ctx, it, color);
        break;
      case "box": {
        if (it.hl) {
          ctx.fillStyle = withAlpha(it.color ?? paint.accent, 0.42);
          ctx.fillRect(it.x, it.y, it.w * easeOut(a), it.h);
        } else {
          ctx.strokeStyle = it.color ?? paint.accent;
          ctx.lineWidth = it.lw;
          ctx.lineJoin = "round";
          ctx.beginPath();
          strokePartialRect(ctx, it.x, it.y, it.w, it.h, Math.min(it.h * 0.25, it.lw * 5), easeOut(a));
          ctx.stroke();
        }
        break;
      }
    }
    ctx.restore();
  }
}

const easeOut = (v: number) => 1 - Math.pow(1 - Math.max(0, Math.min(1, v)), 3);

function withAlpha(color: string, alpha: number): string {
  const m = /^#([0-9a-f]{6})([0-9a-f]{2})?$/i.exec(color);
  if (!m) return color;
  const n = parseInt(m[1], 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${alpha})`;
}

/** Рамка, обведённая на долю `frac` периметра (от левого верхнего угла по часовой). */
function strokePartialRect(ctx: Ctx2D, x: number, y: number, w: number, h: number, r: number, frac: number): void {
  const pts: [number, number][] = [];
  const arc = (cx: number, cy: number, a0: number) => {
    for (let i = 0; i <= 6; i++) {
      const a = a0 + (Math.PI / 2) * (i / 6);
      pts.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]);
    }
  };
  arc(x + r, y + r, Math.PI);
  arc(x + w - r, y + r, -Math.PI / 2);
  arc(x + w - r, y + h - r, 0);
  arc(x + r, y + h - r, Math.PI / 2);
  pts.push(pts[0]);
  let total = 0;
  for (let i = 1; i < pts.length; i++) total += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
  let left = total * frac;
  ctx.moveTo(pts[0][0], pts[0][1]);
  for (let i = 1; i < pts.length && left > 0; i++) {
    const [ax, ay] = pts[i - 1];
    const [bx, by] = pts[i];
    const seg = Math.hypot(bx - ax, by - ay);
    if (seg <= left) {
      ctx.lineTo(bx, by);
      left -= seg;
    } else {
      const k = left / seg;
      ctx.lineTo(ax + (bx - ax) * k, ay + (by - ay) * k);
      left = 0;
    }
  }
}

function drawRadical(ctx: Ctx2D, it: TexItem & { t: "radical" }, color: string, a: number): void {
  // Знак корня: засечка, вниз, длинный штрих вверх и черта над подкоренным — прорисовываются по ходу a.
  const S = it.h;
  const x0 = it.x;
  const base = it.y + (it.h - it.top);
  const pts: [number, number][] = [
    [x0, base - S * 0.42],
    [x0 + S * 0.12, base - S * 0.5],
    [x0 + S * 0.3, base],
    [x0 + Math.min(it.w * 0.3, S * 0.52), it.y - it.top + it.lw / 2],
    [x0 + it.w, it.y - it.top + it.lw / 2],
  ];
  ctx.strokeStyle = color;
  ctx.lineWidth = it.lw;
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
  ctx.beginPath();
  let total = 0;
  for (let i = 1; i < pts.length; i++) total += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
  let left = total * a;
  ctx.moveTo(pts[0][0], pts[0][1]);
  for (let i = 1; i < pts.length && left > 0; i++) {
    const [ax, ay] = pts[i - 1];
    const [bx, by] = pts[i];
    const seg = Math.hypot(bx - ax, by - ay);
    const k = Math.min(1, left / seg);
    ctx.lineTo(ax + (bx - ax) * k, ay + (by - ay) * k);
    left -= seg;
  }
  ctx.stroke();
}

function drawDelim(ctx: Ctx2D, it: TexItem & { t: "delim" }, color: string): void {
  // top/bottom — от базовой линии строки (it.y): строки формулы (\\) сдвигают только y.
  const { x, w, lw } = it;
  const top = it.y + it.top;
  const bottom = it.y + it.bottom;
  const mid = (top + bottom) / 2;
  ctx.strokeStyle = color;
  ctx.lineWidth = lw;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.beginPath();
  const l = x + w * 0.25;
  const r = x + w * 0.75;
  switch (it.ch) {
    case "(":
      ctx.moveTo(r, top);
      ctx.quadraticCurveTo(x - w * 0.15, mid, r, bottom);
      break;
    case ")":
      ctx.moveTo(l, top);
      ctx.quadraticCurveTo(x + w * 1.15, mid, l, bottom);
      break;
    case "[":
    case "lfloor":
    case "lceil":
      ctx.moveTo(r, top);
      if (it.ch !== "lfloor") ctx.lineTo(l, top);
      else ctx.moveTo(l, top);
      ctx.lineTo(l, bottom);
      if (it.ch !== "lceil") ctx.lineTo(r, bottom);
      break;
    case "]":
    case "rfloor":
    case "rceil":
      ctx.moveTo(l, top);
      if (it.ch !== "rfloor") ctx.lineTo(r, top);
      else ctx.moveTo(r, top);
      ctx.lineTo(r, bottom);
      if (it.ch !== "rceil") ctx.lineTo(l, bottom);
      break;
    case "{":
      ctx.moveTo(r, top);
      ctx.quadraticCurveTo(x + w * 0.45, top, x + w * 0.5, top + (mid - top) * 0.3);
      ctx.lineTo(x + w * 0.5, mid - (mid - top) * 0.2);
      ctx.quadraticCurveTo(x + w * 0.5, mid, l - w * 0.15, mid);
      ctx.quadraticCurveTo(x + w * 0.5, mid, x + w * 0.5, mid + (bottom - mid) * 0.2);
      ctx.lineTo(x + w * 0.5, bottom - (bottom - mid) * 0.3);
      ctx.quadraticCurveTo(x + w * 0.45, bottom, r, bottom);
      break;
    case "}":
      ctx.moveTo(l, top);
      ctx.quadraticCurveTo(x + w * 0.55, top, x + w * 0.5, top + (mid - top) * 0.3);
      ctx.lineTo(x + w * 0.5, mid - (mid - top) * 0.2);
      ctx.quadraticCurveTo(x + w * 0.5, mid, r + w * 0.15, mid);
      ctx.quadraticCurveTo(x + w * 0.5, mid, x + w * 0.5, mid + (bottom - mid) * 0.2);
      ctx.lineTo(x + w * 0.5, bottom - (bottom - mid) * 0.3);
      ctx.quadraticCurveTo(x + w * 0.55, bottom, l, bottom);
      break;
    case "⟨":
      ctx.moveTo(r, top);
      ctx.lineTo(l, mid);
      ctx.lineTo(r, bottom);
      break;
    case "⟩":
      ctx.moveTo(l, top);
      ctx.lineTo(r, mid);
      ctx.lineTo(l, bottom);
      break;
    case "‖":
      ctx.moveTo(x + w * 0.3, top);
      ctx.lineTo(x + w * 0.3, bottom);
      ctx.moveTo(x + w * 0.7, top);
      ctx.lineTo(x + w * 0.7, bottom);
      break;
    default:
      ctx.moveTo(x + w / 2, top);
      ctx.lineTo(x + w / 2, bottom);
  }
  ctx.stroke();
}

function drawAccent(ctx: Ctx2D, it: TexItem & { t: "accent" }, color: string): void {
  const S = it.size;
  const cx = it.x + it.w / 2 + (it.kind === "underline" ? 0 : S * 0.04);
  const y = it.y;
  ctx.strokeStyle = color;
  ctx.fillStyle = color;
  ctx.lineWidth = Math.max(2, S * 0.055);
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.beginPath();
  const half = Math.max(S * 0.16, Math.min(it.w / 2, S * 0.5));
  switch (it.kind) {
    case "bar":
    case "overline":
    case "underline":
      ctx.moveTo(it.x + S * 0.04, y);
      ctx.lineTo(it.x + it.w - S * 0.02, y);
      ctx.stroke();
      break;
    case "vec":
      ctx.moveTo(cx - half, y);
      ctx.lineTo(cx + half, y);
      ctx.moveTo(cx + half - S * 0.12, y - S * 0.09);
      ctx.lineTo(cx + half, y);
      ctx.lineTo(cx + half - S * 0.12, y + S * 0.09);
      ctx.stroke();
      break;
    case "hat":
    case "widehat":
      ctx.moveTo(cx - half * 0.8, y + S * 0.08);
      ctx.lineTo(cx, y - S * 0.06);
      ctx.lineTo(cx + half * 0.8, y + S * 0.08);
      ctx.stroke();
      break;
    case "tilde":
    case "widetilde":
      ctx.moveTo(cx - half * 0.8, y + S * 0.03);
      ctx.bezierCurveTo(cx - half * 0.3, y - S * 0.12, cx + half * 0.3, y + S * 0.16, cx + half * 0.8, y - S * 0.03);
      ctx.stroke();
      break;
    case "dot":
      ctx.arc(cx, y, S * 0.05, 0, Math.PI * 2);
      ctx.fill();
      break;
    case "ddot":
      ctx.arc(cx - S * 0.1, y, S * 0.05, 0, Math.PI * 2);
      ctx.arc(cx + S * 0.1, y, S * 0.05, 0, Math.PI * 2);
      ctx.fill();
      break;
  }
}

/** Векторные знаки (их нет в Inter): (x, y) — левый край базовой линии, S — кегль. */
export function drawGlyph(ctx: Ctx2D, name: string, x: number, y: number, S: number, color: string): void {
  const w = (VECTOR[name]?.[1] ?? 0.6) * S;
  const lw = Math.max(2, S * 0.065);
  const cy = y - S * AXIS; // ось
  const l = x + w * 0.14;
  const r = x + w * 0.86;
  const top = cy - S * 0.27;
  const bot = cy + S * 0.27;
  ctx.strokeStyle = color;
  ctx.fillStyle = color;
  ctx.lineWidth = lw;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.beginPath();
  const ry = (bot - top) / 2;
  const rx = r - l;
  switch (name) {
    case "in":
    case "notin":
      ctx.moveTo(r, top);
      ctx.lineTo(l + ry, top);
      ctx.arc(l + ry, cy, ry, -Math.PI / 2, Math.PI / 2, true);
      ctx.lineTo(r, bot);
      ctx.moveTo(l, cy);
      ctx.lineTo(r, cy);
      if (name === "notin") {
        ctx.moveTo(x + w * 0.68, top - S * 0.12);
        ctx.lineTo(x + w * 0.32, bot + S * 0.12);
      }
      break;
    case "ni":
      ctx.moveTo(l, top);
      ctx.lineTo(r - ry, top);
      ctx.arc(r - ry, cy, ry, -Math.PI / 2, Math.PI / 2);
      ctx.lineTo(l, bot);
      ctx.moveTo(l, cy);
      ctx.lineTo(r, cy);
      break;
    case "subset":
    case "subseteq": {
      const b = name === "subseteq" ? cy + S * 0.12 : bot;
      const t = name === "subseteq" ? top - S * 0.08 : top;
      const rr = (b - t) / 2;
      ctx.moveTo(r, t);
      ctx.lineTo(l + rr, t);
      ctx.arc(l + rr, (t + b) / 2, rr, -Math.PI / 2, Math.PI / 2, true);
      ctx.lineTo(r, b);
      if (name === "subseteq") {
        ctx.moveTo(l, bot + S * 0.06);
        ctx.lineTo(r, bot + S * 0.06);
      }
      break;
    }
    case "supset":
    case "supseteq": {
      const b = name === "supseteq" ? cy + S * 0.12 : bot;
      const t = name === "supseteq" ? top - S * 0.08 : top;
      const rr = (b - t) / 2;
      ctx.moveTo(l, t);
      ctx.lineTo(r - rr, t);
      ctx.arc(r - rr, (t + b) / 2, rr, -Math.PI / 2, Math.PI / 2);
      ctx.lineTo(l, b);
      if (name === "supseteq") {
        ctx.moveTo(l, bot + S * 0.06);
        ctx.lineTo(r, bot + S * 0.06);
      }
      break;
    }
    case "cup":
      ctx.moveTo(l, top);
      ctx.lineTo(l, cy);
      ctx.arc((l + r) / 2, cy, rx / 2, Math.PI, 0, true);
      ctx.lineTo(r, top);
      break;
    case "cap":
      ctx.moveTo(l, bot);
      ctx.lineTo(l, cy);
      ctx.arc((l + r) / 2, cy, rx / 2, Math.PI, 0);
      ctx.lineTo(r, bot);
      break;
    case "forall":
      ctx.moveTo(l, y - S * 0.7);
      ctx.lineTo((l + r) / 2, y);
      ctx.lineTo(r, y - S * 0.7);
      ctx.moveTo(l + rx * 0.2, y - S * 0.36);
      ctx.lineTo(r - rx * 0.2, y - S * 0.36);
      break;
    case "exists":
      ctx.moveTo(l, y - S * 0.7);
      ctx.lineTo(r, y - S * 0.7);
      ctx.lineTo(r, y);
      ctx.lineTo(l, y);
      ctx.moveTo(l + rx * 0.15, y - S * 0.35);
      ctx.lineTo(r, y - S * 0.35);
      break;
    case "nabla":
      ctx.moveTo(l, y - S * 0.7);
      ctx.lineTo(r, y - S * 0.7);
      ctx.lineTo((l + r) / 2, y);
      ctx.closePath();
      break;
    case "Rightarrow":
    case "Leftarrow": {
      const dir = name === "Rightarrow" ? 1 : -1;
      const tip = dir > 0 ? r : l;
      const tail = dir > 0 ? l : r;
      const g = S * 0.1;
      ctx.moveTo(tail, cy - g);
      ctx.lineTo(tip - dir * S * 0.12, cy - g);
      ctx.moveTo(tail, cy + g);
      ctx.lineTo(tip - dir * S * 0.12, cy + g);
      ctx.moveTo(tip - dir * S * 0.26, cy - S * 0.24);
      ctx.lineTo(tip, cy);
      ctx.lineTo(tip - dir * S * 0.26, cy + S * 0.24);
      break;
    }
    case "mp":
      ctx.moveTo(l, top + S * 0.04);
      ctx.lineTo(r, top + S * 0.04);
      ctx.moveTo(l, bot - S * 0.08);
      ctx.lineTo(r, bot - S * 0.08);
      ctx.moveTo((l + r) / 2, top + S * 0.04);
      ctx.lineTo((l + r) / 2, cy + S * 0.18);
      ctx.moveTo(l, cy + S * 0.04);
      ctx.lineTo(r, cy + S * 0.04);
      break;
    case "propto":
      ctx.moveTo(r, cy - S * 0.16);
      ctx.bezierCurveTo(l + rx * 0.5, cy - S * 0.22, l, cy - S * 0.2, l, cy);
      ctx.bezierCurveTo(l, cy + S * 0.2, l + rx * 0.5, cy + S * 0.22, r, cy + S * 0.16);
      break;
    case "circ":
      ctx.arc(x + w / 2, cy, S * 0.11, 0, Math.PI * 2);
      break;
    case "cdots":
      for (const k of [0.2, 0.5, 0.8]) {
        ctx.moveTo(x + w * k + S * 0.045, cy);
        ctx.arc(x + w * k, cy, S * 0.045, 0, Math.PI * 2);
      }
      ctx.fill();
      return;
    case "equiv":
      for (const dy of [-0.15, 0, 0.15]) {
        ctx.moveTo(l, cy + S * dy);
        ctx.lineTo(r, cy + S * dy);
      }
      break;
    case "sim":
      ctx.moveTo(l, cy + S * 0.04);
      ctx.bezierCurveTo(l + rx * 0.35, cy - S * 0.18, l + rx * 0.65, cy + S * 0.18, r, cy - S * 0.04);
      break;
    case "wedge":
    case "land":
      ctx.moveTo(l, bot);
      ctx.lineTo((l + r) / 2, top);
      ctx.lineTo(r, bot);
      break;
    case "vee":
    case "lor":
      ctx.moveTo(l, top);
      ctx.lineTo((l + r) / 2, bot);
      ctx.lineTo(r, top);
      break;
    case "setminus":
      ctx.moveTo(l, y - S * 0.72);
      ctx.lineTo(r, y + S * 0.1);
      break;
  }
  ctx.stroke();
}
