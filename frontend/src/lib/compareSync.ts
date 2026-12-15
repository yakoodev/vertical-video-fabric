/**
 * Общие часы для сравнения двух роликов («Лента» → «Сравнить версии»). Время t — по левому ролику, правый идёт со сдвигом
 * `offset`: в момент t он показывает t + offset. Ведёт тот, кто кончается позже, чтобы был виден и хвост длинной версии.
 */
export interface CompareClock {
  durA: number;
  durB: number;
  offset: number;
}

const finite = (n: number) => (Number.isFinite(n) && n > 0 ? n : 0);

/** Сколько длится сравнение: до конца последнего из двух роликов. */
export function compareLength({ durA, durB, offset }: CompareClock): number {
  return Math.max(finite(durA), finite(durB) - offset, 0);
}

export function compareMaster(c: CompareClock): "a" | "b" {
  return finite(c.durB) - c.offset > finite(c.durA) ? "b" : "a";
}

export interface SideAt {
  time: number;
  /** Ролик в этот момент идёт; false — он ещё не начался или уже кончился, стоит на крайнем кадре. */
  live: boolean;
}

export function sideAt(c: CompareClock, side: "a" | "b", t: number): SideAt {
  const dur = finite(side === "a" ? c.durA : c.durB);
  const want = side === "a" ? t : t + c.offset;
  return { time: Math.min(Math.max(want, 0), dur), live: want >= 0 && want < dur };
}

/** Общее время по текущему кадру ведущего. */
export function clockFrom(c: CompareClock, side: "a" | "b", current: number): number {
  return side === "a" ? current : current - c.offset;
}

export type Correction = { kind: "ok" } | { kind: "rate"; rate: number } | { kind: "seek" };

/** Ведомый отстал или убежал: до кадра — не трогаем, чуть-чуть — подгоняем скоростью (без рывка), сильно — перематываем. */
export function correctDrift(drift: number): Correction {
  const size = Math.abs(drift);
  if (size < 0.03) return { kind: "ok" };
  if (size > 0.3) return { kind: "seek" };
  return { kind: "rate", rate: drift > 0 ? 0.92 : 1.08 };
}

export const clampOffset = (n: number) => Math.round(Math.min(Math.max(n, -30), 30) * 100) / 100;
