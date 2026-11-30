import { useSyncExternalStore } from "react";

/**
 * Недавние цвета инспектора: последние выбранные (до 8), общие для всех полей цвета. Живут в браузере владельца
 * (localStorage); приватное окно или запрет хранилища — просто без памяти между заходами.
 */

const KEY = "vvf.recentColors";
const MAX = 8;
const listeners = new Set<() => void>();
let cache: string[] | null = null;
let pending: { color: string; timer: number } | null = null;

const HEX = /^#[0-9a-f]{6}$/i;

function read(): string[] {
  if (cache) return cache;
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || "[]");
    cache = Array.isArray(raw) ? raw.filter((c): c is string => typeof c === "string" && HEX.test(c)).slice(0, MAX) : [];
  } catch {
    cache = [];
  }
  return cache;
}

function commit(color: string) {
  const c = color.toLowerCase();
  if (!HEX.test(c)) return;
  const next = [c, ...read().filter((x) => x !== c)].slice(0, MAX);
  cache = next;
  try {
    localStorage.setItem(KEY, JSON.stringify(next));
  } catch {
    /* хранилище недоступно — помним до перезагрузки */
  }
  listeners.forEach((l) => l());
}

/** Запомнить цвет. Пока тянут ползунок палитры, цвет меняется десятки раз — запоминаем, на чём остановились. */
export function rememberColor(color: string) {
  if (pending) window.clearTimeout(pending.timer);
  pending = { color, timer: window.setTimeout(() => {
    pending = null;
    commit(color);
  }, 700) };
}

export function useRecentColors(): string[] {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => {
        listeners.delete(l);
      };
    },
    read,
  );
}

type EyeDropperCtor = new () => { open: () => Promise<{ sRGBHex: string }> };

/** Пипетка браузера (Chrome/Edge); в Firefox и Safari её нет — кнопку не показываем. */
export function eyeDropper(): EyeDropperCtor | null {
  return typeof window !== "undefined" ? ((window as unknown as { EyeDropper?: EyeDropperCtor }).EyeDropper ?? null) : null;
}

/** Взять цвет с экрана пипеткой: hex или null (отмена Esc). */
export async function pickScreenColor(): Promise<string | null> {
  const Ctor = eyeDropper();
  if (!Ctor) return null;
  try {
    const { sRGBHex } = await new Ctor().open();
    // Chrome отдаёт «#rrggbb», иногда «rgb(...)» — приводим к hex.
    if (HEX.test(sRGBHex)) return sRGBHex.toLowerCase();
    const m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(sRGBHex);
    return m ? `#${[m[1], m[2], m[3]].map((v) => Number(v).toString(16).padStart(2, "0")).join("")}` : null;
  } catch {
    return null;
  }
}
