// Разделы инспектора: время слоя, появление и исчезание, реакция на звук, тень и наложение.
import {
  layerLoops,
  MAX_LOOPS,
  springBounceOf,
  TEXT_ANIMATOR_PRESETS,
  textAnimatorPreset,
  type AnimUnit,
  type Easing,
  type InOut,
  type InOutType,
  type Layer,
  type Loop,
  type LoopType,
  type ReactBand,
  type ReactProp,
  type ReactSource,
  type UnitOrder,
} from "@/motion";
import { Color, Num, r2, Section, Toggle } from "./fields";

const IN_TYPES: { v: InOutType; label: string }[] = [
  { v: "none", label: "Нет" },
  { v: "fade", label: "Затухание" },
  { v: "pop", label: "Поп" },
  { v: "zoom", label: "Зум" },
  { v: "slideUp", label: "Снизу" },
  { v: "slideDown", label: "Сверху" },
  { v: "slideLeft", label: "Справа" },
  { v: "slideRight", label: "Слева" },
  { v: "drop", label: "Падение" },
  { v: "spin", label: "Вращение" },
  { v: "blur", label: "Размытие" },
  { v: "wipe", label: "Шторка" },
  { v: "typewriter", label: "Печатная машинка" },
  { v: "words", label: "По словам" },
  { v: "rise", label: "Из-под маски" },
  { v: "draw", label: "Прорисовка" },
  { v: "glitch", label: "Глитч (текст)" },
  { v: "scramble", label: "Расшифровка (текст)" },
  { v: "stomp", label: "Удар" },
  // Входы слов текста: в одном ролике один и тот же не повторять (проверка «входы слов»).
  { v: "focus", label: "Из размытия (текст)" },
  { v: "colorize", label: "Из серого в цвет (текст)" },
  { v: "slot", label: "Слот-машина (текст)" },
  { v: "letters", label: "По буквам — имя (текст)" },
  // Текстовый аниматор: пресет и единица/порядок/нахлёст — строкой ниже (AnimatorRows).
  { v: "animator", label: "Аниматор текста — пресеты (текст)" },
  // Маски (masks.ts): у любого слоя.
  { v: "clockWipe", label: "Стрелка часов" },
  { v: "fanOpen", label: "Веер сверху" },
  { v: "blinds", label: "Жалюзи" },
  { v: "slats", label: "Планки" },
  { v: "pixelDissolve", label: "Пиксели" },
  { v: "mosaic", label: "Мозаика" },
  { v: "cardFlip", label: "Карточки" },
  { v: "gridDoors", label: "Плитки от центра" },
  { v: "lensPop", label: "Линза из центра" },
];
const LOOP_TYPES: { v: LoopType; label: string }[] = [
  { v: "none", label: "Нет" },
  { v: "pulse", label: "Пульс" },
  { v: "float", label: "Парение" },
  { v: "shake", label: "Тряска" },
  { v: "wiggle", label: "Покачивание" },
  { v: "spin", label: "Вращение" },
  { v: "blink", label: "Мигание" },
  { v: "drift", label: "Живой дрейф" },
  { v: "glitch", label: "Глитч (текст)" },
  { v: "wave", label: "Волна букв (текст)" },
  // Поведения данными (behaviors.ts).
  { v: "orbit", label: "По кругу" },
  { v: "figureEight", label: "Восьмёрка" },
  { v: "pendulum", label: "Маятник" },
  { v: "sway", label: "Влево-вправо" },
  { v: "bouncingBall", label: "Мячик" },
  { v: "heartbeat", label: "Сердцебиение" },
  { v: "breathe", label: "Дыхание" },
  { v: "rubberBand", label: "Резинка" },
  { v: "wobble", label: "Неровное покачивание" },
  { v: "jitterScale", label: "Дрожь размера" },
  { v: "strobe", label: "Стробоскоп" },
  { v: "flicker", label: "Лампа сбоит" },
  { v: "fadePulse", label: "Прозрачность дышит" },
];
const UNITS_UI: { v: AnimUnit; label: string }[] = [
  { v: "char", label: "Буквы" },
  { v: "word", label: "Слова" },
  { v: "line", label: "Строки" },
];
const ORDERS_UI: { v: UnitOrder; label: string }[] = [
  { v: "forward", label: "С начала" },
  { v: "backward", label: "С конца" },
  { v: "centerOut", label: "Из центра" },
  { v: "random", label: "Вразнобой" },
];
/** У эффекта кадра — только проявление: остальное к нему не применимо. */
const FX_IN_TYPES = IN_TYPES.filter((o) => o.v === "none" || o.v === "fade");
const REACT_SOURCES_UI: { v: ReactSource; label: string }[] = [
  { v: "voice", label: "Голос" },
  { v: "music", label: "Музыка" },
  { v: "mix", label: "Весь звук" },
];
const REACT_PROPS_UI: { v: ReactProp; label: string }[] = [
  { v: "scale", label: "Масштаб" },
  { v: "glow", label: "Свечение" },
  { v: "opacity", label: "Прозрачность" },
  { v: "y", label: "Подскок" },
  { v: "shake", label: "Тряска" },
];
/** Полоса частот огибающей (app/audio_react.py): бас — пульс под бочку, а не под вокал. */
const REACT_BANDS_UI: { v: ReactBand; label: string }[] = [
  { v: "full", label: "Вся громкость" },
  { v: "bass", label: "Бас 20–150 Гц" },
  { v: "mid", label: "Середина" },
  { v: "high", label: "Верх (хэты)" },
];

export function TimeSection({
  layer,
  t,
  clipDuration,
  onChange,
  onSeek,
}: {
  layer: Layer;
  t: number;
  clipDuration: number;
  onChange: (next: Layer) => void;
  onSeek: (clipSec: number) => void;
}) {
  return (
    <Section title="Время">
      <div className="li-row">
        <Num
          label="Начало"
          value={layer.start}
          step={0.1}
          min={0}
          max={Math.max(0, layer.end - 0.1)}
          onChange={(start) => onChange({ ...layer, start: r2(start) })}
        />
        <Num
          label="Конец"
          value={layer.end}
          step={0.1}
          min={layer.start + 0.1}
          max={clipDuration || undefined}
          onChange={(end) => onChange({ ...layer, end: r2(end) })}
        />
        <em className="muted li-dur">{r2(layer.end - layer.start)} с</em>
      </div>
      <div className="li-row">
        <button
          type="button"
          className="btn ghost sm"
          onClick={() => {
            const len = layer.end - layer.start;
            onChange({ ...layer, start: r2(t), end: r2(Math.min(clipDuration || t + len, t + len)) });
          }}
        >
          ⇥ Начать с курсора
        </button>
        <button type="button" className="btn ghost sm" onClick={() => t > layer.start && onChange({ ...layer, end: r2(t) })}>
          ⇤ Закончить на курсоре
        </button>
        <button type="button" className="btn ghost sm" onClick={() => onSeek(layer.start + 0.05)}>
          ▶ К слою
        </button>
      </div>
    </Section>
  );
}

/** Входы, у которых есть движение (сдвиг, масштаб, поворот, шторка): им можно задать свою кривую хода. */
const CURVED: InOutType[] = [
  "pop", "zoom", "slideUp", "slideDown", "slideLeft", "slideRight", "drop", "spin", "wipe", "draw",
  "clockWipe", "fanOpen", "blinds", "slats", "pixelDissolve", "mosaic", "cardFlip", "gridDoors", "lensPop",
];

const MOVE_EASES: { v: string; label: string }[] = [
  { v: "", label: "Обычный" },
  { v: "spring(0.35)", label: "Пружинка" },
  { v: "spring(0.6)", label: "Пружинка сильнее" },
  { v: "outBack", label: "Перелёт" },
  { v: "softLand", label: "Мягкая посадка" },
  { v: "whip", label: "Хлыст" },
  { v: "linear", label: "Ровно" },
];

/** Кривая хода входа/выхода (`in.ease`): пружина с отскоком, перелёт… Прозрачность идёт своей кривой. */
function MoveEase({ anim, onChange }: { anim: InOut | null | undefined; onChange: (next: InOut) => void }) {
  if (!anim || !CURVED.includes(anim.type)) return null;
  const cur = anim.ease ?? "";
  const bounce = springBounceOf(cur);
  const known = MOVE_EASES.some((o) => o.v === cur);
  const set = (ease: string) => {
    const next: InOut = { ...anim };
    if (ease) next.ease = ease as Easing;
    else delete next.ease;
    onChange(next);
  };
  return (
    <div className="li-row" title="Как слой доезжает до места: пружинка проскакивает и качается, перелёт — один раз чуть дальше. Прозрачность не пружинит">
      <label className="li-grow">
        <span className="li-cap">Ход</span>
        <select className="input" value={known ? cur : bounce !== null ? "spring(0.35)" : ""} onChange={(e) => set(e.target.value)}>
          {MOVE_EASES.map((o) => (
            <option key={o.v} value={o.v}>
              {o.label}
            </option>
          ))}
        </select>
      </label>
      {bounce !== null ? (
        <Num label="Отскок" value={r2(bounce)} step={0.05} min={0} max={0.9} onChange={(b) => set(`spring(${r2(b)})`)} />
      ) : null}
    </div>
  );
}

/**
 * Текстовый аниматор (in/out type "animator"): пресет, единица, порядок и нахлёст — правки поверх пресета
 * (`anim.animator`). Свои свойства и дорожки задаёт агент или JSON — здесь только простые ручки.
 */
function AnimatorRows({ anim, onChange }: { anim: InOut | null | undefined; onChange: (next: InOut) => void }) {
  if (!anim || anim.type !== "animator") return null;
  const spec = anim.animator ?? {};
  const preset = textAnimatorPreset(spec.preset);
  const set = (part: Partial<NonNullable<InOut["animator"]>>) => onChange({ ...anim, animator: { ...spec, ...part } });
  return (
    <>
      <div className="li-row" title="Пресет — набор свойств «откуда» и форма диапазона; ниже правки поверх него">
        <label className="li-grow">
          <span className="li-cap">Пресет</span>
          <select
            className="input"
            value={preset.id}
            onChange={(e) => {
              // Новый пресет — со своей длительностью и без чужих правок единицы/порядка/нахлёста.
              const next = textAnimatorPreset(e.target.value);
              onChange({ ...anim, duration: next.duration, animator: { preset: next.id } });
            }}
          >
            {TEXT_ANIMATOR_PRESETS.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="li-row">
        <label>
          <span className="li-cap">По</span>
          <select className="input" value={spec.unit ?? preset.unit} onChange={(e) => set({ unit: e.target.value as AnimUnit })}>
            {UNITS_UI.map((o) => (
              <option key={o.v} value={o.v}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span className="li-cap">Порядок</span>
          <select className="input" value={spec.order ?? preset.order ?? "forward"} onChange={(e) => set({ order: e.target.value as UnitOrder })}>
            {ORDERS_UI.map((o) => (
              <option key={o.v} value={o.v}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
        <Num
          label="Нахлёст"
          value={spec.overlap ?? preset.overlap}
          step={0.05}
          min={0}
          max={1}
          onChange={(overlap) => set({ overlap: r2(overlap) })}
        />
        {(spec.order ?? preset.order) === "random" ? (
          <Num label="Зерно" value={spec.seed ?? 1} step={1} min={0} max={999} onChange={(seed) => set({ seed: Math.round(seed) })} />
        ) : null}
      </div>
    </>
  );
}

/** Смена типа входа/выхода: у аниматора — пресет по умолчанию и его длительность, у остальных настройки аниматора не нужны. */
function withType(anim: InOut | null | undefined, type: InOutType, fallbackDur: number): InOut {
  const next: InOut = { ...anim, type, duration: anim?.duration ?? fallbackDur };
  if (type === "animator") {
    if (!next.animator) {
      const p = textAnimatorPreset(undefined);
      next.animator = { preset: p.id };
      next.duration = p.duration;
    }
  } else delete next.animator;
  return next;
}

/**
 * «Пока виден»: циклы слоя списком (парение + покачивание разом). Один цикл хранится объектом, как раньше,
 * два и больше — списком (layer.loop); одинаковый тип дважды не ставится.
 */
function LoopRows({ layer, onChange }: { layer: Exclude<Layer, { type: "audio" }>; onChange: (next: Layer) => void }) {
  const loops = layerLoops(layer);
  const rows: Loop[] = loops.length ? loops : [{ type: "none", speed: 1, amount: 1 }];
  const save = (next: Loop[]) => {
    const live = next.filter((l) => l.type !== "none");
    onChange({ ...layer, loop: live.length > 1 ? live : live[0] ?? { type: "none", speed: 1, amount: 1 } } as Layer);
  };
  const patch = (i: number, part: Partial<Loop>) => save(rows.map((l, j) => (j === i ? { ...l, ...part } : l)));
  const used = new Set(rows.map((l) => l.type));
  const spare = LOOP_TYPES.find((o) => o.v !== "none" && !used.has(o.v) && o.v !== "glitch" && o.v !== "wave");
  return (
    <>
      {rows.map((loop, i) => (
        <div className="li-row" key={i}>
          <label className="li-grow">
            <span className="li-cap">{i ? "И ещё" : "Пока виден"}</span>
            <select className="input" value={loop.type} onChange={(e) => patch(i, { type: e.target.value as LoopType })}>
              {LOOP_TYPES.filter((o) => o.v === loop.type || !used.has(o.v) || (o.v === "none" && !i)).map((o) => (
                <option key={o.v} value={o.v}>
                  {o.v === "none" && i ? "Убрать" : o.label}
                </option>
              ))}
            </select>
          </label>
          {loop.type !== "none" ? (
            <>
              <Num label="Скорость" value={loop.speed ?? 1} step={0.1} min={0.1} max={5} onChange={(speed) => patch(i, { speed })} />
              <Num label="Сила" value={loop.amount ?? 1} step={0.1} min={0} max={3} onChange={(amount) => patch(i, { amount })} />
            </>
          ) : null}
          {i ? (
            <button type="button" className="btn ghost sm" title="Убрать этот цикл" onClick={() => save(rows.filter((_, j) => j !== i))}>
              ✕
            </button>
          ) : null}
        </div>
      ))}
      {loops.length && loops.length < MAX_LOOPS && spare ? (
        <div className="li-row">
          <button
            type="button"
            className="btn ghost sm"
            title="Ещё одно постоянное движение поверх первого: например, парение и лёгкое покачивание"
            onClick={() => save([...rows, { type: spare.v, speed: 1, amount: spare.v === "wiggle" ? 0.3 : 1 }])}
          >
            + ещё движение
          </button>
        </div>
      ) : null}
    </>
  );
}

export function AnimationSection({ layer, onChange }: { layer: Exclude<Layer, { type: "audio" }>; onChange: (next: Layer) => void }) {
  return (
    <Section title="Анимация">
      <div className="li-row">
        <label className="li-grow">
          <span className="li-cap">Появление</span>
          <select
            className="input"
            value={layer.in?.type ?? "none"}
            onChange={(e) => onChange({ ...layer, in: withType(layer.in, e.target.value as InOutType, 0.35) })}
          >
            {(layer.type === "fx" ? FX_IN_TYPES : IN_TYPES).map((o) => (
              <option key={o.v} value={o.v}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
        <Num
          label="с"
          value={layer.in?.duration ?? 0.35}
          step={0.05}
          min={0.05}
          max={3}
          onChange={(duration) => onChange({ ...layer, in: { ...layer.in, type: layer.in?.type ?? "fade", duration } })}
        />
      </div>
      <MoveEase anim={layer.in} onChange={(anim) => onChange({ ...layer, in: anim })} />
      <AnimatorRows anim={layer.in} onChange={(anim) => onChange({ ...layer, in: anim })} />
      <div className="li-row">
        <label className="li-grow">
          <span className="li-cap">Исчезание</span>
          <select
            className="input"
            value={layer.out?.type ?? "none"}
            onChange={(e) => onChange({ ...layer, out: withType(layer.out, e.target.value as InOutType, 0.25) })}
          >
            {(layer.type === "fx" ? FX_IN_TYPES : IN_TYPES).map((o) => (
              <option key={o.v} value={o.v}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
        <Num
          label="с"
          value={layer.out?.duration ?? 0.25}
          step={0.05}
          min={0.05}
          max={3}
          onChange={(duration) => onChange({ ...layer, out: { ...layer.out, type: layer.out?.type ?? "fade", duration } })}
        />
      </div>
      <MoveEase anim={layer.out} onChange={(anim) => onChange({ ...layer, out: anim })} />
      <AnimatorRows anim={layer.out} onChange={(anim) => onChange({ ...layer, out: anim })} />
      {layer.type !== "fx" ? <LoopRows layer={layer} onChange={onChange} /> : null}
      <div className="li-row" title="Слой дышит громкостью клипа: огибающую считает сервер, превью и рендер совпадают. У эффекта кадра «Масштаб» — его сила">
        <label className="li-grow">
          <span className="li-cap">От звука</span>
          <select
            className="input"
            value={layer.react ? layer.react.source ?? "voice" : ""}
            onChange={(e) =>
              onChange({
                ...layer,
                react: e.target.value ? { prop: "scale", amount: 1, smooth: 0.15, ...layer.react, source: e.target.value as ReactSource } : null,
              })
            }
          >
            <option value="">Нет</option>
            {REACT_SOURCES_UI.map((o) => (
              <option key={o.v} value={o.v}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
        {layer.react ? (
          <>
            <label>
              <span className="li-cap">Что</span>
              <select className="input" value={layer.react.prop ?? "scale"} onChange={(e) => onChange({ ...layer, react: { ...layer.react!, prop: e.target.value as ReactProp } })}>
                {REACT_PROPS_UI.map((o) => (
                  <option key={o.v} value={o.v}>
                    {o.label}
                  </option>
                ))}
              </select>
            </label>
            <label title="Полоса частот: бас — слой качает в бочку и бас, а не от вокала">
              <span className="li-cap">Частоты</span>
              <select
                className="input"
                value={layer.react.band ?? "full"}
                onChange={(e) => {
                  const band = e.target.value as ReactBand;
                  const next = { ...layer.react! };
                  if (band === "full") delete next.band;
                  else next.band = band;
                  onChange({ ...layer, react: next });
                }}
              >
                {REACT_BANDS_UI.map((o) => (
                  <option key={o.v} value={o.v}>
                    {o.label}
                  </option>
                ))}
              </select>
            </label>
            <Num label="Сила" value={layer.react.amount ?? 1} step={0.1} min={0} max={3} onChange={(amount) => onChange({ ...layer, react: { ...layer.react!, amount } })} />
            <Num label="Плавность" value={layer.react.smooth ?? 0.15} step={0.05} min={0} max={1} onChange={(smooth) => onChange({ ...layer, react: { ...layer.react!, smooth } })} />
          </>
        ) : null}
      </div>
    </Section>
  );
}

export function ShadowSection({ layer, onChange }: { layer: Exclude<Layer, { type: "audio" | "fx" }>; onChange: (next: Layer) => void }) {
  return (
    <Section title="Тень и наложение" open={false}>
      <Toggle
        label="Тень"
        checked={Boolean(layer.shadow)}
        onChange={(on) => onChange({ ...layer, shadow: on ? { color: "#000000", blur: 24, x: 0, y: 8, opacity: 0.6 } : null })}
      />
      {layer.shadow ? (
        <div className="li-row">
          <Color label="Цвет" value={layer.shadow.color ?? "#000000"} onChange={(color) => onChange({ ...layer, shadow: { ...layer.shadow!, color } })} />
          <Num label="Размытие" value={layer.shadow.blur ?? 0} min={0} max={200} onChange={(blur) => onChange({ ...layer, shadow: { ...layer.shadow!, blur } })} />
          <Num label="Сдвиг Y" value={layer.shadow.y ?? 0} min={-200} max={200} onChange={(y) => onChange({ ...layer, shadow: { ...layer.shadow!, y } })} />
        </div>
      ) : null}
      <label>
        <span className="li-cap">Наложение</span>
        <select className="input" value={layer.blend ?? "normal"} onChange={(e) => onChange({ ...layer, blend: e.target.value as Layer["blend"] })}>
          <option value="normal">Обычное</option>
          <option value="screen">Осветление</option>
          <option value="multiply">Умножение</option>
          <option value="overlay">Перекрытие</option>
          <option value="add">Сложение (свечение)</option>
        </select>
      </label>
    </Section>
  );
}
