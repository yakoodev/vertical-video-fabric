/**
 * Ручки шаблонов графики (по образцу `controls` формата .fcgt из FilmCraft docs/graphics.md, своими словами).
 *
 * Шаблон по-прежнему создаёт обычные слои, но каждый слой помнит, откуда он: `template: {id, inst, uid}` — id шаблона,
 * экземпляр вставки и роль слоя в шаблоне. Ручки (`MotionTemplate.controls`) живут в коде шаблона, а не в клипе:
 * клип хранит только роли, поэтому старые клипы и правка слоёв руками ничего не ломают. Ручка читает и пишет значение
 * по пути параметра у слоёв своей роли во всём экземпляре — так «поставь в шаблон заголовок и цвет» делается без
 * знания внутренней структуры слоёв. Тот же разбор путей — в app/motion_template_tools.py (MCP).
 */
import type { Layer } from "../types";
import type { MotionTemplate, TemplateControl } from "./kit";

export type ControlValue = string | number | boolean;

/** Новый id экземпляра шаблона (^[A-Za-z0-9_-]{1,32}$). Случайность тут ок — это вставка, не кадр. */
export function newTemplateInst(): string {
  return `t_${Math.floor(Math.random() * 36 ** 6).toString(36).padStart(6, "0")}`;
}

/** Слой подходит под роль ручки: точное имя или «префикс*». */
export function roleMatches(uid: string | undefined, pattern: string): boolean {
  if (!uid) return false;
  return pattern.endsWith("*") ? uid.startsWith(pattern.slice(0, -1)) : uid === pattern;
}

/** Слои экземпляра `inst`. */
export function instanceLayers(layers: readonly Layer[], inst: string): Layer[] {
  return layers.filter((l) => l.template?.inst === inst);
}

function getPath(obj: unknown, path: string): unknown {
  let cur: unknown = obj;
  for (const part of path.split(".")) {
    if (cur === null || typeof cur !== "object") return undefined;
    cur = (cur as Record<string, unknown>)[part];
  }
  return cur;
}

/** Копия `obj` с `value` по пути (объекты и массивы по пути копируются, недостающие — создаются). */
function setPath<T>(obj: T, path: string, value: unknown): T {
  const [head, ...rest] = path.split(".");
  const base = (obj ?? {}) as Record<string, unknown> | unknown[];
  const copy: Record<string, unknown> | unknown[] = Array.isArray(base) ? [...base] : { ...base };
  const key = Array.isArray(copy) ? Number(head) : head;
  const next = rest.length ? setPath((copy as Record<string | number, unknown>)[key as never], rest.join("."), value) : value;
  (copy as Record<string | number, unknown>)[key as never] = next;
  return copy as T;
}

/** Значение ручки у слоя (`enabled` — видимость). */
export function readParam(layer: Layer, param: string): unknown {
  if (param === "enabled") return !layer.hidden;
  return getPath(layer, param);
}

/** Слой с новым значением параметра (`enabled` — hidden наоборот). */
export function writeParam(layer: Layer, param: string, value: unknown): Layer {
  if (param === "enabled") {
    const { hidden: _h, ...rest } = layer;
    return (value ? rest : { ...rest, hidden: true }) as Layer;
  }
  return setPath(layer, param, value);
}

/** Привести значение к виду ручки: число в min..max, галочка, строка; не годится — null. */
export function coerceControl(control: TemplateControl, value: unknown): ControlValue | null {
  if (control.kind === "checkbox") return value === true || value === "true" || value === 1;
  if (control.kind === "slider") {
    const n = Number(value);
    if (!Number.isFinite(n)) return null;
    const lo = control.min ?? -Infinity;
    const hi = control.max ?? Infinity;
    return Math.min(hi, Math.max(lo, n));
  }
  if (control.kind === "color") {
    const s = String(value ?? "").trim();
    return /^#[0-9a-f]{6}([0-9a-f]{2})?$/i.test(s) ? s : null;
  }
  return value === undefined || value === null ? null : String(value);
}

/** Текущее значение ручки в экземпляре: у первого слоя её роли; нет такого слоя — undefined. */
export function controlValue(layers: readonly Layer[], inst: string, control: TemplateControl): ControlValue | undefined {
  const l = layers.find((x) => x.template?.inst === inst && roleMatches(x.template?.uid, control.layer));
  if (!l) return undefined;
  const v = readParam(l, control.param);
  return typeof v === "string" || typeof v === "number" || typeof v === "boolean" ? v : undefined;
}

/** Поставить ручку `control` экземпляра `inst` в `value`: все слои её роли (и `also`). Плохое значение — без изменений. */
export function setControl(layers: Layer[], inst: string, control: TemplateControl, value: unknown): Layer[] {
  const v = coerceControl(control, value);
  if (v === null) return layers;
  const binds = [{ layer: control.layer, param: control.param }, ...(control.also ?? [])];
  return layers.map((l) => {
    if (l.template?.inst !== inst) return l;
    let out = l;
    for (const b of binds) if (roleMatches(l.template?.uid, b.layer)) out = writeParam(out, b.param, v);
    return out;
  });
}

/**
 * Проставить слоям шаблона id, экземпляр и роль (нет своей — `l<номер>`) и умное растяжение слоям с ключами.
 * Только шаблонам с ручками или растяжением — остальные слои как раньше.
 */
export function stampTemplate(tpl: MotionTemplate, layers: Layer[]): Layer[] {
  if (!tpl.controls?.length && !tpl.responsive) return layers;
  const inst = newTemplateInst();
  return layers.map((l, i) => {
    const out: Layer = { ...l, template: { id: tpl.id, inst, uid: l.template?.uid || `l${i}` } };
    const hasKeys = Object.values(l.keys ?? {}).some((pts) => (pts?.length ?? 0) >= 2);
    if (tpl.responsive && hasKeys) {
      out.responsive = { intro: tpl.responsive.intro, outro: tpl.responsive.outro, base: Math.round((l.end - l.start) * 1000) / 1000 };
    }
    return out;
  });
}

/** Ручки шаблона, к которому относится слой (по реестру шаблонов); нет — []. */
export function layerControls(layer: Layer | null | undefined, getTemplate: (id: string) => MotionTemplate | undefined): TemplateControl[] {
  const id = layer?.template?.id;
  return id ? getTemplate(id)?.controls ?? [] : [];
}
