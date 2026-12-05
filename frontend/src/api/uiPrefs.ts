// Редизайн FABRIC 2.0: флаг нового интерфейса (ui_v2) и настройки рабочего пространства.
// Сервер хранит prefs как есть (JSON-объект до 64 КБ), поля задаёт фронт.
import { api } from "./client";

export interface UiPrefsState {
  ui_v2: boolean;
  prefs: Record<string, unknown>;
  updated_at: string | null;
}

export const getUiPrefs = () => api.get<UiPrefsState>("/api/ui/prefs");
export const saveUiPrefs = (prefs: Record<string, unknown>) => api.put<UiPrefsState>("/api/ui/prefs", { prefs });
export const setUiFlag = (ui_v2: boolean) => api.put<UiPrefsState>("/api/ui/flag", { ui_v2 });

const FLAG_CACHE = "vvf2.ui_v2";

/** Ставит <html data-ui="v2"> до первой отрисовки по кэшу, потом сверяет с сервером.
 * Стили нового интерфейса пишутся под :root[data-ui="v2"], старые остаются как есть. */
export function applyUiFlag(): void {
  const root = document.documentElement;
  const set = (on: boolean) => {
    if (on) root.dataset.ui = "v2";
    else delete root.dataset.ui;
  };
  set(localStorage.getItem(FLAG_CACHE) === "1");
  getUiPrefs()
    .then((s) => {
      localStorage.setItem(FLAG_CACHE, s.ui_v2 ? "1" : "0");
      set(s.ui_v2);
    })
    .catch(() => undefined);
}

export function isUiV2(): boolean {
  return document.documentElement.dataset.ui === "v2";
}
