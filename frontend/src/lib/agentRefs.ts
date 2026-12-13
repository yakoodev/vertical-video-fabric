/**
 * «Показать агенту»: то, на что владелец указывает в монтажке, — плашкой в поле чата и в отправленной реплике.
 * Слой (id), момент (секунда клипа), отрезок (start–end, может быть куском/строкой/вставкой таймлайна), область кадра
 * (прямоугольник в пикселях кадра fw×fh), пометки на кадре (id пометки). На сервере то же разбирает app/editor_pointers.py.
 *
 * Плюс подписи журнала работы агента («Думаю… 12 с», «Работал 3 мин · 11 шагов»).
 * Модуль без импортов: тесты гоняют его node как есть (tests/test_frontend_agent_refs.py).
 */

export type TimelineSelKind = "piece" | "insert" | "sub" | "cam" | "mute";

export type AgentRef =
  | { kind: "layer"; id: string; label?: string; layer_type?: string; start?: number; end?: number; track?: number }
  | { kind: "moment"; t: number; label?: string }
  | { kind: "range"; start: number; end: number; label?: string; sel?: { kind: TimelineSelKind; index: number } }
  | { kind: "area"; x: number; y: number; w: number; h: number; fw: number; fh: number; t?: number; format?: string; label?: string }
  /** Пометки на кадре (цели 1A, 1B… с просьбами): сама пометка — на сервере (app/frame_marks.py), здесь её id. */
  | { kind: "marks"; id: number; number: number; t?: number; count?: number; label?: string };

export const AGENT_REF_KINDS = ["layer", "moment", "range", "area", "marks"] as const;

export function isAgentRef(v: unknown): v is AgentRef {
  return !!v && typeof v === "object" && (AGENT_REF_KINDS as readonly string[]).includes(String((v as { kind?: unknown }).kind));
}

/** «0:07.4» — минуты, секунды и десятые: точнее, чем на таймлайне, но коротко для плашки. */
export function refTime(sec: number): string {
  const s = Math.max(0, Number(sec) || 0);
  const m = Math.floor(s / 60);
  const rest = s - m * 60;
  const whole = Math.floor(rest);
  const tenth = Math.floor((rest - whole) * 10 + 1e-6);
  return `${m}:${String(whole).padStart(2, "0")}.${tenth}`;
}

/** Подпись плашки. */
export function refLabel(ref: AgentRef): string {
  if (ref.kind === "layer") return `Слой «${ref.label || ref.id}»`;
  if (ref.kind === "moment") return `Момент ${refTime(ref.t)}`;
  if (ref.kind === "range") return `${ref.label ? `${ref.label} ` : "Отрезок "}${refTime(ref.start)}–${refTime(ref.end)}`;
  if (ref.kind === "marks") return `Пометки №${ref.number}${ref.count ? ` · ${ref.count} ${ref.count === 1 ? "цель" : ref.count < 5 ? "цели" : "целей"}` : ""}${ref.t != null ? ` · ${refTime(ref.t)}` : ""}`;
  return `Область ${Math.round(ref.w)}×${Math.round(ref.h)}${ref.t != null ? ` · ${refTime(ref.t)}` : ""}`;
}

/** Значок плашки. */
export function refIcon(ref: AgentRef): string {
  return ref.kind === "layer" ? "◧" : ref.kind === "moment" ? "⏱" : ref.kind === "range" ? "↔" : ref.kind === "marks" ? "✎" : "▭";
}

/** Подсказка при наведении: что именно уйдёт агенту. */
export function refTitle(ref: AgentRef): string {
  if (ref.kind === "layer") {
    const time = ref.start != null && ref.end != null ? `, ${refTime(ref.start)}–${refTime(ref.end)}` : "";
    return `Слой ${ref.id}${ref.layer_type ? ` (${ref.layer_type})` : ""}${time} — клик выделит его`;
  }
  if (ref.kind === "moment") return `Секунда клипа ${ref.t.toFixed(2)} — клик переведёт курсор`;
  if (ref.kind === "range") return `Отрезок ${ref.start.toFixed(2)}–${ref.end.toFixed(2)} с — клик покажет его`;
  if (ref.kind === "marks") return `Пометки на кадре №${ref.number}: агент получит цели, просьбы, слои под ними и снимок кадра — клик покажет их`;
  return `Кадр ${ref.fw}×${ref.fh}: x ${Math.round(ref.x)}, y ${Math.round(ref.y)}, ${Math.round(ref.w)}×${Math.round(ref.h)} px — клик покажет область`;
}

/** Одна и та же вещь — одна плашка. */
export function refKey(ref: AgentRef): string {
  if (ref.kind === "layer") return `layer:${ref.id}`;
  if (ref.kind === "moment") return `moment:${ref.t.toFixed(2)}`;
  if (ref.kind === "range") return `range:${ref.start.toFixed(2)}-${ref.end.toFixed(2)}`;
  if (ref.kind === "marks") return `marks:${ref.id}`;
  return `area:${Math.round(ref.x)},${Math.round(ref.y)},${Math.round(ref.w)},${Math.round(ref.h)}@${ref.t?.toFixed(2) ?? ""}`;
}

/** Добавить плашку: повтор заменяет старую (свежие числа), не дублирует. Больше 8 — старые уходят. */
export function addRef(list: AgentRef[], ref: AgentRef, max = 8): AgentRef[] {
  const key = refKey(ref);
  return [...list.filter((r) => refKey(r) !== key), ref].slice(-max);
}

const round = (v: number, d = 2) => Number(v.toFixed(d));

/**
 * Прямоугольник, нарисованный мышью на превью (доли экрана превью, любые углы), → область в пикселях кадра.
 * Слишком маленький (случайный клик) — null.
 */
export function areaFromDrag(
  a: { x: number; y: number },
  b: { x: number; y: number },
  fw: number,
  fh: number,
  t?: number,
  format?: string,
): AgentRef | null {
  const clamp = (v: number) => Math.max(0, Math.min(1, v));
  const x0 = clamp(Math.min(a.x, b.x));
  const x1 = clamp(Math.max(a.x, b.x));
  const y0 = clamp(Math.min(a.y, b.y));
  const y1 = clamp(Math.max(a.y, b.y));
  const w = Math.round((x1 - x0) * fw);
  const h = Math.round((y1 - y0) * fh);
  if (w < 8 || h < 8) return null;
  return { kind: "area", x: Math.round(x0 * fw), y: Math.round(y0 * fh), w, h, fw, fh, ...(t != null ? { t: round(t) } : {}), ...(format ? { format } : {}) };
}

/** Число шагов журнала по-русски: «1 шаг», «3 шага», «11 шагов». */
export function stepsWord(n: number): string {
  const d10 = n % 10;
  const d100 = n % 100;
  if (d10 === 1 && d100 !== 11) return "шаг";
  if (d10 >= 2 && d10 <= 4 && (d100 < 12 || d100 > 14)) return "шага";
  return "шагов";
}

/** Сколько работал: «8 с», «41 с», «3 мин», «3 мин 06 с», «1 ч 05 мин». */
export function workedLabel(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  if (s < 60) return `${s} с`;
  const m = Math.floor(s / 60);
  const rest = s % 60;
  if (m < 60) return rest ? `${m} мин ${String(rest).padStart(2, "0")} с` : `${m} мин`;
  const h = Math.floor(m / 60);
  return `${h} ч ${String(m % 60).padStart(2, "0")} мин`;
}

/** Время сервера (UTC «2026-11-30 12:00:00», CURRENT_TIMESTAMP) → мс; не разобралось — null. */
export function serverTimeMs(text: string | undefined | null): number | null {
  if (!text) return null;
  const iso = /[zZ]|[+-]\d\d:?\d\d$/.test(text) ? text.replace(" ", "T") : `${text.replace(" ", "T")}Z`;
  const ms = Date.parse(iso);
  return Number.isFinite(ms) ? ms : null;
}

/** Строка свёрнутого журнала: «Работал 3 мин 06 с · 11 шагов», без времени (старые ответы) — «11 шагов». */
export function workLogLine(steps: number, workedSec?: number | null): string {
  const parts: string[] = [];
  if (workedSec != null && Number.isFinite(workedSec)) parts.push(`Работал ${workedLabel(workedSec)}`);
  if (steps) parts.push(`${steps} ${stepsWord(steps)}`);
  return parts.join(" · ") || "Без шагов";
}
