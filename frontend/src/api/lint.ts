/**
 * 🔎 Проверка клипа перед сдачей (app/quality_lint.py, MCP `lint_clip`): зоны интерфейса
 * площадок 9:16, темп чтения титров и субтитров, вспышки и луп готового рендера.
 * Только предупреждения — ничего не сохраняет.
 */
import { api } from "@/api/client";

export type LintCheck =
  | "ui_zones"
  | "reading"
  | "flashes"
  | "freezes"
  | "loop"
  | "audio_mix"
  | "montage"
  | "fragments"
  | "sub_sync"
  | "voice"
  // Перед сдачей (app/quality_lint_delivery.py, quality_lint_craft.py, quality_lint_assert.py).
  | "frame0"
  | "dead"
  | "hold"
  | "outro"
  | "subject"
  | "slide_chrome"
  | "zero_scale"
  | "entrances"
  | "assertions"
  | "direction"
  // Раскладка графики до рендера (app/layout_lint.py): наложения, за кадром, зоны, мелкий текст — ✗ / ! / ✓.
  | "layout"
  // Моушн по плану (app/motion_lint*.py): анти-презентация, кегль на телефоне, названное — показано, живость.
  | "anti_ppt"
  | "phone_text"
  | "entities"
  | "liveness";
export type LintSeverity = "warn" | "info";
/** P0 — брак, сдавать нельзя; P1 — поправить до сдачи; P2 — шлифовка. */
export type LintPriority = "P0" | "P1" | "P2";

export type LintFinding = {
  check: LintCheck;
  severity: LintSeverity;
  message: string;
  fix?: string;
  /** Секунда клипа (шкала clip — как таймлайн редактора). */
  t?: number;
  until?: number;
  /** Секунда готового ролика (после вырезов). */
  final_t?: number;
  layer?: string;
  platforms?: string[];
  priority?: LintPriority;
  /** Одна строка: «P1 · t=… · где · что не так → что поменять» (t — секунды готового ролика). */
  line?: string;
  [key: string]: unknown;
};

export type LintResult = {
  ok: boolean;
  clip_id: number;
  format: string;
  platforms: string[];
  checks: LintCheck[];
  findings: LintFinding[];
  counts: { warn: number; info: number };
  by_priority?: Partial<Record<LintPriority, number>>;
  lines?: string[];
  by_check: Partial<Record<LintCheck, number>>;
  skipped: Partial<Record<LintCheck, string>>;
  summary: string;
  render_id?: number;
  render_stale?: string;
  loop?: { score: number | null; visual: number | null; audio: number | null; frame_diff?: number | null };
  flashes?: { max_per_sec: { general: number; red: number }; seconds: number; limit_per_sec: number };
  /** Итог проверки раскладки: ✗ брак · ! предупреждения · ✓ в норме. */
  layout?: { mark: string; layers: number; fail: number; warn: number };
  /** Сцены плана (app/motion_lint.py): сколько, холст ли, виды переходов между ними. */
  scenes?: { count: number; canvas: boolean; transitions: string[] };
  /** Названное голосом: сколько упоминаний, сколько видно в кадре. */
  entities?: { named: number; shown: number; missing: number };
};

export const LINT_CHECK_LABELS: Record<LintCheck, string> = {
  ui_zones: "Зоны площадок",
  reading: "Темп чтения",
  flashes: "Вспышки",
  freezes: "Застывшие куски",
  loop: "Луп",
  audio_mix: "Сведение звука",
  montage: "Монтаж",
  fragments: "Обрывки",
  sub_sync: "Субтитры и голос",
  voice: "Озвучка",
  frame0: "Кадр 0",
  dead: "Мёртвые куски",
  hold: "Держать кадр",
  outro: "Концовка",
  subject: "Главный объект",
  slide_chrome: "Слайдовая обвязка",
  zero_scale: "Рост из нуля",
  entrances: "Входы слов",
  assertions: "Проверки клипа",
  direction: "Направление на склейках",
  layout: "Раскладка графики",
  anti_ppt: "Не презентация",
  phone_text: "Текст на телефоне",
  entities: "Названное — показано",
  liveness: "Живость кадра",
};

export const lintApi = {
  /** `media`: auto — вспышки и луп по готовому рендеру, если он есть; false — только план. */
  run: (clipPlanId: number, opts: { checks?: LintCheck[]; platforms?: string[]; media?: "auto" | "true" | "false" } = {}) => {
    const q = new URLSearchParams();
    if (opts.checks?.length) q.set("checks", opts.checks.join(","));
    if (opts.platforms?.length) q.set("platforms", opts.platforms.join(","));
    q.set("media", opts.media ?? "auto");
    return api.get<LintResult>(`/api/clip-plans/${clipPlanId}/lint?${q.toString()}`);
  },
};
