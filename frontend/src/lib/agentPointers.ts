import { useSyncExternalStore } from "react";
import { addRef, refKey, type AgentRef } from "@/lib/agentRefs";

/**
 * Общая доска «показать агенту» между монтажкой и чатом клипа (вкладка «ИИ», панель поверх экрана, экран клипа).
 *
 * * Плашки поля ввода — по клипу: добавил в монтажке, открыл чат где угодно — они уже в поле.
 * * Монтажка открытого клипа регистрирует «источник указателей»: что выделено, где курсор, начать выделение области,
 *   подсветить то, на что указывает плашка. Чат без монтажки (экран клипа) просто не показывает кнопки «показать».
 */

export interface EditorPointerSource {
  /** Что можно показать прямо сейчас: выделенное (слой/кусок/строка/вставка) и момент курсора. */
  snapshot: () => { selection: AgentRef | null; moment: AgentRef };
  /** «▭ Область»: следующий протяг мышью по превью — прямоугольник для агента. */
  startArea: () => void;
  /** «↔ Отрезок»: выделенный блок таймлайна, а без него — два нажатия: начало… конец по курсору. */
  markRange: () => AgentRef | "started" | null;
  /** Начало отрезка уже отмечено (ждём второе нажатие). */
  rangeStart: () => number | null;
  /** Клик по плашке: выделить слой, перевести курсор, показать отрезок или область. */
  highlight: (ref: AgentRef) => void;
}

type Listener = () => void;
const listeners = new Set<Listener>();
let version = 0;
const composer = new Map<number, AgentRef[]>();
const sources = new Map<number, EditorPointerSource>();
const EMPTY: AgentRef[] = [];

function emit() {
  version += 1;
  listeners.forEach((l) => l());
}

function subscribe(l: Listener) {
  listeners.add(l);
  return () => {
    listeners.delete(l);
  };
}

export function composerRefs(clipId: number | null | undefined): AgentRef[] {
  return clipId ? composer.get(clipId) ?? EMPTY : EMPTY;
}

export function addComposerRef(clipId: number, ref: AgentRef) {
  composer.set(clipId, addRef(composer.get(clipId) ?? [], ref));
  emit();
}

export function removeComposerRef(clipId: number, ref: AgentRef) {
  const key = refKey(ref);
  composer.set(clipId, (composer.get(clipId) ?? []).filter((r) => refKey(r) !== key));
  emit();
}

export function clearComposerRefs(clipId: number) {
  if (!composer.get(clipId)?.length) return;
  composer.delete(clipId);
  emit();
}

/** Монтажка открыла клип: она — источник указателей для его чата. Вернёт «снять». */
export function registerPointerSource(clipId: number, source: EditorPointerSource): () => void {
  sources.set(clipId, source);
  emit();
  return () => {
    if (sources.get(clipId) === source) {
      sources.delete(clipId);
      emit();
    }
  };
}

export function pointerSource(clipId: number | null | undefined): EditorPointerSource | null {
  return clipId ? sources.get(clipId) ?? null : null;
}

/** Подсветить в монтажке то, на что указывает плашка. Монтажки нет — false (чат покажет кадр сам). */
export function highlightRef(clipId: number | null | undefined, ref: AgentRef): boolean {
  const src = pointerSource(clipId);
  if (!src) return false;
  src.highlight(ref);
  return true;
}

/** Плашки поля ввода клипа (перерисовка при любом изменении доски). */
export function useComposerRefs(clipId: number | null | undefined): AgentRef[] {
  return useSyncExternalStore(subscribe, () => composerRefs(clipId));
}

/** Источник указателей клипа (монтажка открыта) или null. */
export function usePointerSource(clipId: number | null | undefined): EditorPointerSource | null {
  return useSyncExternalStore(subscribe, () => pointerSource(clipId));
}

/** Номер версии доски — чтобы перечитать snapshot() источника (например, «выделено ли что-то»). */
export function usePointerVersion(): number {
  return useSyncExternalStore(subscribe, () => version);
}

/** Монтажка: выделение поменялось — кнопки «показать» в чате перечитают snapshot(). */
export function pointersChanged() {
  emit();
}
