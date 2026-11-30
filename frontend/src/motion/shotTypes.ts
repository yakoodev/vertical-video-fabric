/** Поля ключа камеры «план по слою» (движок — shots.ts; схема — app/motion_schema.py SHOT_*). */

/** Крупность плана: доля кадра, которую занимает слой (shots.ts SHOT_FILL). */
export type ShotSize = "wide" | "medium" | "close" | "extreme_close";

export type ShotFields = {
  /**
   * План по слою: с `t` камера за `move` с переезжает на слой `frameOn` так, чтобы он занял `fill` кадра (или
   * пресет `shot`), и до следующего ключа медленно доприближается в `push` раз. zoom/x/y такого ключа не
   * читаются — их считает движок по рамке слоя (одинаково в превью и рендере).
   */
  frameOn?: string;
  fill?: number;
  shot?: ShotSize;
  move?: number;
  push?: number;
  /** Тексты, что начинаются на переезде, входят после прибытия камеры; `texts` — явный список id. */
  textAfterArrival?: boolean;
  texts?: string[];
};
