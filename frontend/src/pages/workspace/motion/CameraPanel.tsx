/**
 * Камера клипа: наезды на панчлайн и тряска на «бум». Ключи живут в
 * `render.camera`; здесь — готовые движения одной кнопкой и правка ключа,
 * выбранного на дорожке «Камера».
 */
import { useState } from "react";
import { DEFAULT_FOV, EASING_LABELS, EASING_NAMES, SHOT_LABELS, SHOT_MOVE_SEC, SHOT_PUSH, SHOT_SIZES, shotFill, type CameraKey, type ShotSize } from "@/motion";
import { motionApi } from "@/api/motion";

type Props = {
  /** Слова клипа (время клипа) и громкость по корзинам — для «Наездов по речи». */
  words?: { word: string; start: number; end: number }[];
  peaks?: number[];
  camera: CameraKey[];
  selectedIndex: number | null;
  now: () => number;
  clipDuration: number;
  onChange: (next: CameraKey[]) => void;
  onSelect: (index: number | null) => void;
};

const r3 = (v: number) => Math.round(v * 1000) / 1000;

/** 3D-движения камеры (app/camera3d.py — тот же код, что у агента camera_preset). */
const PRESETS_3D: { id: string; label: string; hint: string }[] = [
  { id: "parallax_push", label: "Наезд с параллаксом", hint: "Dolly вперёд: ближние слои (z < 0) растут быстрее видео и дальних; держится" },
  { id: "orbit", label: "Облёт", hint: "Лёгкий облёт ±10° с подходом и возвратом" },
  { id: "dolly_zoom", label: "Хичкок", hint: "Камера отъезжает, фокусное растёт: план стоит, фон «наезжает»; держится" },
  { id: "tilt_reveal", label: "Раскрытие наклоном", hint: "Из наклона 16° камера выпрямляется с лёгким перелётом" },
  { id: "float", label: "Дыхание 3D", hint: "Медленное покачивание камеры в 3D и возврат" },
];

/** Готовые движения камеры от момента курсора. */
const MOVES: { id: string; label: string; hint: string; build: (t: number) => CameraKey[] }[] = [
  {
    id: "punch",
    label: "Панч-ин",
    hint: "Резкий наезд 1.3× на реакцию и плавный отъезд",
    build: (t) => [
      { t, zoom: 1, ease: "outCubic" },
      { t: t + 0.18, zoom: 1.3, ease: "linear" },
      { t: t + 1.6, zoom: 1.3, ease: "inOutCubic" },
      { t: t + 2.0, zoom: 1 },
    ],
  },
  {
    id: "slow",
    label: "Медленный наезд",
    hint: "Ползущий зум 1.0 → 1.15 за 3 с — напряжение перед развязкой",
    build: (t) => [
      { t, zoom: 1, ease: "linear" },
      { t: t + 3, zoom: 1.15, ease: "outCubic" },
      { t: t + 3.3, zoom: 1 },
    ],
  },
  {
    id: "boom",
    label: "Бум с тряской",
    hint: "Удар: зум 1.2× с тряской и быстрым возвратом",
    build: (t) => [
      { t, zoom: 1, ease: "outBack" },
      { t: t + 0.08, zoom: 1.2, shake: 0.8, ease: "linear" },
      { t: t + 0.45, zoom: 1.12, shake: 0.3, ease: "inOutCubic" },
      { t: t + 0.8, zoom: 1, shake: 0 },
    ],
  },
  {
    id: "face",
    label: "Крупно сверху",
    hint: "Наезд 1.4× на верхнюю часть кадра (лицо стримера)",
    build: (t) => [
      { t, zoom: 1, ease: "inOutCubic" },
      { t: t + 0.35, zoom: 1.4, y: 0.35, ease: "linear" },
      { t: t + 2.2, zoom: 1.4, y: 0.35, ease: "inOutCubic" },
      { t: t + 2.6, zoom: 1, y: 0.5 },
    ],
  },
];

/**
 * Наезды по речи: монтажёр бьёт зумом в ударные слова — громкие и стоящие перед
 * паузой (панчлайн «повисает»). Берём такие слова, не чаще раза в ~4 с, и
 * ставим на каждое короткий панч-ин 1.18–1.3× с возвратом.
 */
export function speechPunchIns(
  words: { word: string; start: number; end: number }[],
  peaks: number[],
  clipDuration: number,
): CameraKey[] {
  if (!words.length || clipDuration <= 0) return [];
  const loud = (a: number, b: number) => {
    if (!peaks.length) return 0.5;
    const i0 = Math.max(0, Math.floor((a / clipDuration) * peaks.length));
    const i1 = Math.min(peaks.length, Math.ceil((b / clipDuration) * peaks.length) + 1);
    let m = 0;
    for (let i = i0; i < i1; i++) m = Math.max(m, peaks[i]);
    return m;
  };
  const scored = words.map((w, i) => {
    const gap = (words[i + 1]?.start ?? clipDuration) - w.end;
    const len = w.word.replace(/[^\p{L}\p{N}]/gu, "").length;
    const exclaim = /[!?]/.test(w.word) ? 0.25 : 0;
    return { w, score: loud(w.start, w.end) + Math.min(0.6, gap) * 0.8 + exclaim + (len >= 5 ? 0.1 : 0) };
  });
  const sorted = [...scored].sort((a, b) => b.score - a.score);
  const picked: typeof scored = [];
  const budget = Math.max(1, Math.round(clipDuration / 6));
  for (const c of sorted) {
    if (picked.length >= budget) break;
    if (c.w.start < 0.6 || c.w.end > clipDuration - 0.8) continue;
    if (picked.some((p) => Math.abs(p.w.start - c.w.start) < 4)) continue;
    picked.push(c);
  }
  const keys: CameraKey[] = [];
  picked
    .sort((a, b) => a.w.start - b.w.start)
    .forEach((p, n) => {
      const t = Math.max(0, p.w.start - 0.06);
      const zoom = n % 2 ? 1.18 : 1.28;
      const hold = Math.min(1.4, Math.max(0.6, p.w.end - p.w.start + 0.6));
      keys.push(
        { t: r3(t), zoom: 1, ease: "outCubic" },
        { t: r3(t + 0.16), zoom, ease: "linear" },
        { t: r3(t + 0.16 + hold), zoom, ease: "inOutCubic" },
        { t: r3(t + 0.46 + hold), zoom: 1 },
      );
    });
  return keys;
}

export function CameraPanel({ camera, selectedIndex, now, clipDuration, onChange, onSelect, words = [], peaks = [] }: Props) {
  const key = selectedIndex != null ? camera[selectedIndex] : null;
  const patch = (p: Partial<CameraKey>) =>
    selectedIndex != null && onChange(camera.map((k, i) => (i === selectedIndex ? { ...k, ...p } : k)));
  const addMove = (build: (t: number) => CameraKey[]) => {
    const t = now();
    const keys = build(t).filter((k) => k.t <= clipDuration + 0.001);
    // Новое движение вытесняет старые ключи в своём отрезке — иначе получится каша.
    const from = keys[0]?.t ?? t;
    const to = keys[keys.length - 1]?.t ?? t;
    const kept = camera.filter((k) => k.t < from - 0.01 || k.t > to + 0.01);
    onChange([...kept, ...keys.map((k) => ({ ...k, t: r3(k.t) }))].sort((a, b) => a.t - b.t));
  };
  const [preset, setPreset] = useState(PRESETS_3D[0].id);
  const [intensity, setIntensity] = useState(1);
  const [presetNote, setPresetNote] = useState("");
  const addPreset = async () => {
    try {
      const res = await motionApi.cameraPreset({ preset, start: r3(now()), intensity, camera, clip_duration: clipDuration });
      onChange(res.camera);
      setPresetNote(res.note || "");
    } catch (err) {
      setPresetNote(`Не поставлено: ${(err as Error).message}`);
    }
  };
  return (
    <div className="cam-panel">
      <button
        type="button"
        className="btn sm cam-auto"
        disabled={!words.length}
        title={words.length ? "Короткие наезды на ударные слова — громкие и перед паузой. Заменяет текущие наезды." : "Нужны субтитры клипа (распознать речь)"}
        onClick={() => onChange(speechPunchIns(words, peaks, clipDuration))}
      >
        ✨ Наезды по речи
      </button>
      <div className="cam-moves">
        {MOVES.map((m) => (
          <button key={m.id} type="button" className="btn sm" title={m.hint} onClick={() => addMove(m.build)}>
            {m.label}
          </button>
        ))}
      </div>
      <div className="li-row" title="Псевдо-3D: видео — дальний план, слои с глубиной z двигаются по-разному (параллакс). Не чаще одного 3D-движения на 5–8 с">
        <label className="li-grow">
          <span className="li-cap">3D-движение</span>
          <select className="input" value={preset} onChange={(e) => setPreset(e.target.value)}>
            {PRESETS_3D.map((p) => (
              <option key={p.id} value={p.id} title={p.hint}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span className="li-cap">Сила · {intensity.toFixed(1)}</span>
          <input type="range" min={20} max={200} value={Math.round(intensity * 100)} onChange={(e) => setIntensity(Number(e.target.value) / 100)} />
        </label>
        <button type="button" className="btn sm" title={PRESETS_3D.find((p) => p.id === preset)?.hint} onClick={() => void addPreset()}>
          ▶ С курсора
        </button>
      </div>
      {presetNote ? <div className="muted li-note">{presetNote}</div> : null}
      <div className="li-row">
        <button
          type="button"
          className="btn ghost sm"
          onClick={() => {
            const t = r3(now());
            const next = [...camera.filter((k) => Math.abs(k.t - t) > 0.02), { t, zoom: 1.2 }].sort((a, b) => a.t - b.t);
            onChange(next);
            onSelect(next.findIndex((k) => k.t === t));
          }}
        >
          ◆ Ключ здесь
        </button>
        {camera.length ? (
          <button type="button" className="btn ghost sm" onClick={() => onChange([])}>
            Убрать все наезды
          </button>
        ) : null}
      </div>
      {key ? (
        <div className="cam-key">
          <div className="li-cap">Ключ на {key.t.toFixed(2)} с</div>
          {key.frameOn ? <ShotKeyFields shotKey={key} patch={patch} /> : null}
          {key.frameOn ? null : (
          <>
          <label className="field range">
            <span>Зум · {(key.zoom ?? 1).toFixed(2)}×</span>
            <input type="range" min={100} max={250} value={Math.round((key.zoom ?? 1) * 100)} onChange={(e) => patch({ zoom: Number(e.target.value) / 100 })} />
          </label>
          <label className="switch li-switch" title="Точка наезда остаётся на своём месте в кадре, кадр масштабируется вокруг неё (не уезжает в центр)">
            <input
              type="checkbox"
              checked={key.anchor === "in_place"}
              onChange={(e) => patch({ anchor: e.target.checked ? "in_place" : undefined })}
            />
            <span className="switch-track" />
            <span>Наезд на месте</span>
          </label>
          <label className="field range">
            <span>{key.anchor === "in_place" ? "Точка" : "Центр"} по X · {Math.round((key.x ?? 0.5) * 100)}%</span>
            <input type="range" min={0} max={100} value={Math.round((key.x ?? 0.5) * 100)} onChange={(e) => patch({ x: Number(e.target.value) / 100 })} />
          </label>
          <label className="field range">
            <span>{key.anchor === "in_place" ? "Точка" : "Центр"} по Y · {Math.round((key.y ?? 0.5) * 100)}%</span>
            <input type="range" min={0} max={100} value={Math.round((key.y ?? 0.5) * 100)} onChange={(e) => patch({ y: Number(e.target.value) / 100 })} />
          </label>
          </>
          )}
          <label className="field range">
            <span>Тряска · {Math.round((key.shake ?? 0) * 100)}%</span>
            <input type="range" min={0} max={100} value={Math.round((key.shake ?? 0) * 100)} onChange={(e) => patch({ shake: Number(e.target.value) / 100 })} />
          </label>
          <label
            className="field range"
            title="Motion blur наезда от этого ключа до следующего: быстрый whip/панч смазывает кадр по пути (затвор, доля кадра). Не задан — как у клипа"
          >
            <span>Motion blur · {key.motionBlur === undefined ? "как у клипа" : `${Math.round(key.motionBlur * 100)}%`}</span>
            <input
              type="range"
              min={0}
              max={100}
              step={5}
              value={Math.round((key.motionBlur ?? 0) * 100)}
              onChange={(e) => patch({ motionBlur: Number(e.target.value) / 100 })}
            />
          </label>
          <details className="li-sec" open={Boolean(key.z || key.rotX || key.rotY || (key.fov && key.fov !== DEFAULT_FOV))}>
            <summary>3D</summary>
            <label className="field range" title="Dolly: камера ближе к сцене (+) или дальше (−), опорные px">
              <span>Dolly · {Math.round(key.z ?? 0)}</span>
              <input type="range" min={-1200} max={1200} step={10} value={Math.round(key.z ?? 0)} onChange={(e) => patch({ z: Number(e.target.value) || undefined })} />
            </label>
            <label className="field range" title="Наклон камеры вокруг центра кадра">
              <span>Наклон · {(key.rotX ?? 0).toFixed(1)}°</span>
              <input type="range" min={-300} max={300} value={Math.round((key.rotX ?? 0) * 10)} onChange={(e) => patch({ rotX: Number(e.target.value) / 10 || undefined })} />
            </label>
            <label className="field range" title="Облёт камеры вокруг центра кадра">
              <span>Облёт · {(key.rotY ?? 0).toFixed(1)}°</span>
              <input type="range" min={-300} max={300} value={Math.round((key.rotY ?? 0) * 10)} onChange={(e) => patch({ rotY: Number(e.target.value) / 10 || undefined })} />
            </label>
            <label className="field range" title="Поле зрения по вертикали: меньше — «телевик», глубина сжата">
              <span>Поле зрения · {Math.round(key.fov ?? DEFAULT_FOV)}°</span>
              <input
                type="range"
                min={15}
                max={90}
                value={Math.round(key.fov ?? DEFAULT_FOV)}
                onChange={(e) => patch({ fov: Number(e.target.value) === DEFAULT_FOV ? undefined : Number(e.target.value) })}
              />
            </label>
          </details>
          <label>
            <span className="li-cap">Переход к следующему ключу</span>
            <select className="input" value={key.ease ?? "inOutCubic"} onChange={(e) => patch({ ease: e.target.value as CameraKey["ease"] })}>
              {EASING_NAMES.map((n) => (
                <option key={n} value={n}>
                  {EASING_LABELS[n] ? `${EASING_LABELS[n]} (${n})` : n}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="btn ghost sm"
            onClick={() => {
              onChange(camera.filter((_, i) => i !== selectedIndex));
              onSelect(null);
            }}
          >
            🗑 Удалить ключ
          </button>
        </div>
      ) : (
        <div className="muted li-note">Ромбы на дорожке «Камера» — ключи наезда. Кликни ромб, чтобы поправить зум и центр.</div>
      )}
    </div>
  );
}

/** Ключ-план по слою (frameOn, motion/shots.ts): зум и центр считает движок по рамке слоя — правятся крупность и темп. */
function ShotKeyFields({ shotKey, patch }: { shotKey: CameraKey; patch: (p: Partial<CameraKey>) => void }) {
  const move = shotKey.move ?? SHOT_MOVE_SEC;
  const push = shotKey.push ?? SHOT_PUSH;
  return (
    <div className="cam-shot">
      <div className="muted li-note">
        План на слой «{shotKey.frameOn}»: зум и центр — по его рамке, край фона в кадр не попадает.
      </div>
      <label>
        <span className="li-cap">Крупность · {Math.round(shotFill(shotKey) * 100)}% кадра</span>
        <select
          className="input"
          value={shotKey.fill !== undefined ? "" : shotKey.shot ?? "medium"}
          onChange={(e) => patch({ shot: (e.target.value || "medium") as ShotSize, fill: undefined })}
        >
          {shotKey.fill !== undefined ? <option value="">Своя доля</option> : null}
          {SHOT_SIZES.map((s) => (
            <option key={s} value={s}>
              {SHOT_LABELS[s]}
            </option>
          ))}
        </select>
      </label>
      <label className="field range" title="Смена плана: переезд камеры (0 — склейка)">
        <span>Переезд · {move.toFixed(2)} с</span>
        <input type="range" min={0} max={150} step={5} value={Math.round(move * 100)} onChange={(e) => patch({ move: Number(e.target.value) / 100 })} />
      </label>
      <label className="field range" title="Медленный наезд внутри плана, до следующего ключа">
        <span>Наезд за план · ×{push.toFixed(2)}</span>
        <input type="range" min={100} max={115} value={Math.round(push * 100)} onChange={(e) => patch({ push: Number(e.target.value) / 100 })} />
      </label>
      <label className="switch li-switch" title="Тексты, что начинаются на переезде, входят после прибытия камеры">
        <input type="checkbox" checked={Boolean(shotKey.textAfterArrival)} onChange={(e) => patch({ textAfterArrival: e.target.checked || undefined })} />
        <span className="switch-track" />
        <span>Тексты после прибытия</span>
      </label>
      <button type="button" className="btn ghost sm" onClick={() => patch({ frameOn: undefined, shot: undefined, fill: undefined, move: undefined, push: undefined, textAfterArrival: undefined, texts: undefined })}>
        Сделать обычным ключом
      </button>
    </div>
  );
}