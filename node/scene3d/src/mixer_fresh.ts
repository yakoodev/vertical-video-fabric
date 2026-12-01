/**
 * Миксер three.js, который пишет позу в кости на каждом вызове.
 *
 * Персонаж (character.ts) перед каждым кадром возвращает кости в позу покоя (кадр зависит только от t), ставит
 * время и веса клипов и зовёт ``mixer.update(0)``. Но PropertyMixer.apply пишет значение в кость, только если оно
 * отличается от результата прошлого update (буферы-накопители accu0/accu1 сравниваются между собой). Если два кадра
 * подряд дают ту же позу — ступенчатое время стиля psx (animFps 15 при 30 к/с: кадры 2k и 2k+1 на одной ступени),
 * удержание последнего кадра клипа, пауза — второй update ничего не пишет, и кость остаётся в позе покоя: персонаж
 * «срывается» в T-позу через кадр. В превью (кадры вразброс, в разное t) этого не видно.
 *
 * Лечение: перед update затираем слот прошлого результата NaN — сравнение всегда «изменилось», значение пишется.
 * После update тот слот получает копию нового результата: в следующий раз миксер пишет в него и может читать его
 * (без активного клипа смешивание с исходным состоянием идёт через lerp от текущего содержимого, NaN·0 = NaN).
 */
import type * as THREE from "three";

export function updateMixerFresh(mixer: THREE.AnimationMixer, dt = 0): void {
  const m = mixer as any;
  const prev = m._accuIndex;
  const bindings: any[] = typeof prev === "number" ? (m._bindings || []).filter((b: any) => b?.valueSize && b?.buffer) : [];
  for (const b of bindings) {
    const n = b.valueSize, off = prev * n + n;
    for (let i = 0; i < n; i++) b.buffer[off + i] = NaN;
  }
  mixer.update(dt);
  const cur = m._accuIndex;
  for (const b of bindings) {
    const n = b.valueSize, from = cur * n + n, to = prev * n + n;
    if (from === to) continue;
    for (let i = 0; i < n; i++) b.buffer[to + i] = b.buffer[from + i];
  }
}
