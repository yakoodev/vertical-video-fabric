/**
 * Правка слоёв в редакторе: выделение на кадре, ручки трансформа, ключевые кадры.
 *
 * Чистые функции над `Layer[]` — компонент держит список в стейте, а во время
 * перетаскивания правит черновик в ref и пишет в стейт один раз на отпускании
 * (как вставки): иначе весь редактор перерисовывался бы на каждое движение мыши.
 */
import {
  clampCrop,
  drawOrder,
  groupedLayerBox,
  hitLayer,
  newLayerId,
  pickTarget,
  type AnimatableProp,
  type CameraMatrix,
  type CaptionWord,
  type CropProp,
  type Ctx2D,
  type FlatComponent,
  type KeyPoint,
  type Layer,
  type LayerBox,
  type MeasuredEasing,
  type RenderEnv,
} from "@/motion";

export const MAX_TRACK = 7;
/** Ручки рамки в CSS-пикселях превью (переводятся в пиксели холста). */
const HANDLE_CSS = 9;
const ROTATE_GAP_CSS = 26;

export type TransformHandle = "move" | "scale" | "rotate";

/**
 * Верхний видимый слой под точкой холста (звуки не рисуются — их не выбрать). Слой в группе выбирает
 * всю группу (её двигают целиком), если выделение уже не внутри этой группы (`selectedId`).
 */
export function layerAt(
  ctx: Ctx2D,
  layers: Layer[],
  t: number,
  env: RenderEnv,
  px: number,
  py: number,
  words?: CaptionWord[],
  cam?: CameraMatrix | null,
  selectedId?: string | null,
): Layer | null {
  // Эффект кадра (fx) — во весь кадр: мышью не ловится, иначе закрыл бы слои под собой.
  const drawn = drawOrder(layers, t).filter((l) => l.type !== "audio" && l.type !== "fx" && !l.hidden);
  for (let i = drawn.length - 1; i >= 0; i--) {
    const box = groupedLayerBox(ctx, layers, drawn[i], t, env, words, cam);
    if (box && hitLayer(box, px, py)) return pickTarget(layers, drawn[i], selectedId);
  }
  return null;
}

/** Точка в системе слоя (без поворота), относительно центра. */
function toLocal(box: LayerBox, px: number, py: number) {
  const a = (-box.rotation * Math.PI) / 180;
  const dx = px - box.cx;
  const dy = py - box.cy;
  return { x: dx * Math.cos(a) - dy * Math.sin(a), y: dx * Math.sin(a) + dy * Math.cos(a) };
}

/** Какая ручка выделенного слоя под точкой: уголок — масштаб, кружок сверху — поворот. */
export function handleAt(box: LayerBox, px: number, py: number, cssScale: number): TransformHandle | null {
  const r = HANDLE_CSS * cssScale;
  const p = toLocal(box, px, py);
  const hw = box.w / 2;
  const hh = box.h / 2;
  if (Math.hypot(p.x, p.y + hh + ROTATE_GAP_CSS * cssScale) <= r * 1.4) return "rotate";
  for (const [cx, cy] of [
    [-hw, -hh],
    [hw, -hh],
    [-hw, hh],
    [hw, hh],
  ]) {
    if (Math.abs(p.x - cx) <= r && Math.abs(p.y - cy) <= r) return "scale";
  }
  if (Math.abs(p.x) <= hw && Math.abs(p.y) <= hh) return "move";
  return null;
}

/** Рамка выделения: повёрнутый прямоугольник, уголки и ручка поворота. */
export function drawSelection(ctx: Ctx2D, box: LayerBox, cssScale: number, locked = false): void {
  const r = HANDLE_CSS * cssScale * 0.62;
  ctx.save();
  ctx.translate(box.cx, box.cy);
  ctx.rotate((box.rotation * Math.PI) / 180);
  const hw = box.w / 2;
  const hh = box.h / 2;
  ctx.lineWidth = 1.5 * cssScale;
  ctx.strokeStyle = locked ? "rgba(255,255,255,0.6)" : "#8b5cf6";
  ctx.shadowColor = "rgba(0,0,0,0.6)";
  ctx.shadowBlur = 4 * cssScale;
  ctx.strokeRect(-hw, -hh, box.w, box.h);
  ctx.shadowBlur = 0;
  if (!locked) {
    ctx.beginPath();
    ctx.moveTo(0, -hh);
    ctx.lineTo(0, -hh - ROTATE_GAP_CSS * cssScale);
    ctx.stroke();
    ctx.fillStyle = "#fff";
    for (const [cx, cy] of [
      [-hw, -hh],
      [hw, -hh],
      [-hw, hh],
      [hw, hh],
    ]) {
      ctx.fillRect(cx - r, cy - r, r * 2, r * 2);
      ctx.strokeRect(cx - r, cy - r, r * 2, r * 2);
    }
    ctx.beginPath();
    ctx.arc(0, -hh - ROTATE_GAP_CSS * cssScale, r * 1.15, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
  }
  ctx.restore();
}

/** Габарит повёрнутой рамки по осям: полуширина и полувысота. */
export function boxExtent(box: LayerBox): { ex: number; ey: number } {
  const a = (box.rotation * Math.PI) / 180;
  const hw = box.w / 2;
  const hh = box.h / 2;
  return { ex: Math.abs(hw * Math.cos(a)) + Math.abs(hh * Math.sin(a)), ey: Math.abs(hw * Math.sin(a)) + Math.abs(hh * Math.cos(a)) };
}

/** Плашка «Ш×В px» под рамкой выделения: размер слоя в пикселях кадра (холст превью — в полном разрешении кадра). */
export function drawSizeBadge(ctx: Ctx2D, box: LayerBox, cssScale: number): void {
  const label = `${Math.round(box.w)}×${Math.round(box.h)}`;
  const { ey } = boxExtent(box);
  const font = 11 * cssScale;
  ctx.save();
  ctx.font = `600 ${font}px ui-monospace, SFMono-Regular, Menlo, monospace`;
  const padX = 6 * cssScale;
  const w = ctx.measureText(label).width + padX * 2;
  const h = font + 6 * cssScale;
  const gap = 8 * cssScale;
  const W = ctx.canvas.width;
  const H = ctx.canvas.height;
  // Под рамкой; у нижнего края кадра — над ней.
  let y = box.cy + ey + gap;
  if (y + h > H - 2) y = Math.max(2, box.cy - ey - gap - h);
  const x = Math.max(2, Math.min(W - w - 2, box.cx - w / 2));
  ctx.fillStyle = "rgba(139, 92, 246, 0.92)";
  ctx.beginPath();
  ctx.roundRect?.(x, y, w, h, h / 2);
  if (!ctx.roundRect) ctx.rect(x, y, w, h);
  ctx.fill();
  ctx.fillStyle = "#fff";
  ctx.textBaseline = "middle";
  ctx.fillText(label, x + padX, y + h / 2 + 0.5 * cssScale);
  ctx.restore();
}

/** Ключ окна картинки → поле `props.crop`. */
const CROP_FIELD: Record<CropProp, "x" | "y" | "w" | "h"> = { cropX: "x", cropY: "y", cropW: "w", cropH: "h" };

const isCropProp = (prop: AnimatableProp): prop is CropProp => prop in CROP_FIELD;

/** Значение свойства в базе слоя (без ключей и анимаций). */
export function baseValue(layer: Layer, prop: AnimatableProp): number {
  if (isCropProp(prop)) {
    const crop = layer.type === "image" || layer.type === "video" ? layer.props.crop : null;
    return clampCrop(crop ?? {})[CROP_FIELD[prop]];
  }
  const defaults = { x: 0.5, y: 0.5, scale: 1, rotation: 0, opacity: 1, progress: 1, z: 0, rotX: 0, rotY: 0 };
  if (prop === "progress") return defaults.progress;
  const v = layer[prop];
  return typeof v === "number" ? v : defaults[prop];
}

const round = (v: number, digits = 4) => Number(v.toFixed(digits));

/**
 * Записать свойство как делают монтажки: если у свойства уже есть ключи, правка
 * ставит (или двигает) ключ в текущий момент слоя; если ключей нет — меняется
 * сама база. Так перетаскивание не ломает уже настроенную анимацию.
 */
export function setAnimated(layer: Layer, prop: AnimatableProp, value: number, localT: number): Layer {
  const keys = layer.keys?.[prop];
  if (keys?.length) {
    return { ...layer, keys: { ...layer.keys, [prop]: withDefaultEase(prop, keys, upsertKey(keys, localT, value)) } };
  }
  if (prop === "progress") return layer;
  if (isCropProp(prop)) {
    if (layer.type !== "image" && layer.type !== "video") return layer;
    const crop = { ...clampCrop(layer.props.crop ?? {}), [CROP_FIELD[prop]]: round(value) };
    return { ...layer, props: { ...layer.props, crop } };
  }
  return { ...layer, [prop]: round(value) } as Layer;
}

/**
 * Кривая НОВОГО отрезка по замерам профи (motionmaxxing, frontend/src/motion/measuredEasings.ts): приход из-за
 * края или с крупного к покою — softLand (торможение), уход за край / сжатие в точку — accelExit (разгон),
 * проявление/затухание — cruise (ровно), прочее перемещение — glide. progress (счётчик, прорисовка) — без умолчания.
 */
export function defaultEaseFor(prop: AnimatableProp, from: number, to: number): MeasuredEasing | undefined {
  const off = (v: number) => v < -0.02 || v > 1.02;
  if (prop === "progress") return undefined;
  if (prop === "opacity") return "cruise";
  if (prop === "x" || prop === "y") {
    if (off(to) && !off(from)) return "accelExit";
    if (off(from) && !off(to)) return "softLand";
    return "glide";
  }
  if (prop === "scale") {
    if (to < from && to <= 0.35) return "accelExit";
    if (Math.abs(to - 1) < Math.abs(from - 1)) return "softLand";
    return "glide";
  }
  return "glide";
}

/**
 * Умолчание кривой только там, где движение НОВОЕ (раньше значение стояло): ключ после последнего (или правка
 * последнего, если до него стояло то же значение) — ease прежнего последнего, если он не задан; так же ключ до
 * первого — свой ease; ключ посреди — ease ключа слева. Сохранённые движения не трогаются.
 */
export function withDefaultEase(prop: AnimatableProp, before: KeyPoint[], after: KeyPoint[]): KeyPoint[] {
  if (after.length < 2) return after;
  const old = new Set(before);
  const i = after.findIndex((p) => !old.has(p));
  if (i < 0) return after;
  const inserted = after.length === before.length + 1;
  if (!inserted && after.length !== before.length) return after;
  const out = [...after];
  const cur = out[i];
  // Правка значения: умолчание — только если до правки отрезок стоял (то же значение у соседа).
  const flat = (j: number) => inserted || (before[j] !== undefined && before[i] !== undefined && before[j].v === before[i].v);
  if (i === out.length - 1) {
    const prev = out[i - 1];
    if (prev.ease !== undefined || prev.v === cur.v || !flat(i - 1)) return out;
    const ease = defaultEaseFor(prop, prev.v, cur.v);
    if (ease) out[i - 1] = { ...prev, ease };
  } else if (i === 0) {
    if (cur.ease !== undefined || cur.v === out[1].v || !flat(1)) return out;
    const ease = defaultEaseFor(prop, cur.v, out[1].v);
    if (ease) out[0] = { ...cur, ease };
  } else if (inserted && out[i - 1].ease !== undefined && cur.ease === undefined) {
    out[i] = { ...cur, ease: out[i - 1].ease };
  }
  return out;
}

export function upsertKey(points: KeyPoint[], t: number, v: number): KeyPoint[] {
  const tt = round(Math.max(0, t), 3);
  const near = points.findIndex((p) => Math.abs(p.t - tt) < 0.02);
  const next = near >= 0 ? points.map((p, i) => (i === near ? { ...p, v: round(v) } : p)) : [...points, { t: tt, v: round(v) }];
  return next.sort((a, b) => a.t - b.t);
}

/** Есть ли у свойства ключ ровно в этот момент слоя. */
export function keyAt(layer: Layer, prop: AnimatableProp, localT: number): KeyPoint | null {
  return layer.keys?.[prop]?.find((p) => Math.abs(p.t - localT) < 0.02) ?? null;
}

/** ◆ у свойства: включить ключ (первый ключ фиксирует текущую базу) или убрать его. */
export function toggleKey(layer: Layer, prop: AnimatableProp, localT: number, current: number): Layer {
  const keys = layer.keys?.[prop] ?? [];
  const existing = keyAt(layer, prop, localT);
  let next: KeyPoint[];
  if (existing) next = keys.filter((p) => p !== existing);
  else next = withDefaultEase(prop, keys, upsertKey(keys, localT, current));
  const all = { ...(layer.keys ?? {}) };
  if (next.length) all[prop] = next;
  else delete all[prop];
  return { ...layer, keys: all };
}

/** Самая нижняя дорожка, где отрезок [start, end] ни с кем не пересекается. */
export function freeTrack(layers: Layer[], start: number, end: number, skipId?: string): number {
  for (let track = 0; track <= MAX_TRACK; track++) {
    const busy = layers.some(
      (l) => l.id !== skipId && l.type !== "audio" && (l.track ?? 0) === track && l.start < end && l.end > start,
    );
    if (!busy) return track;
  }
  return MAX_TRACK;
}

/**
 * Положить новые слои в клип: свежие id, а графика всей пачки (шаблон из
 * нескольких слоёв) — на одну свободную дорожку. Порядок внутри пачки
 * сохраняется: в кадре слои шаблона лежат друг над другом так, как задумано.
 */
export function placeLayers(existing: Layer[], incoming: Layer[], clipDuration: number, track?: number | null): Layer[] {
  const fitted = incoming.map((raw) => {
    const len = Math.max(0.1, raw.end - raw.start);
    const start = clipDuration > 0 ? Math.max(0, Math.min(raw.start, clipDuration - Math.min(len, clipDuration))) : Math.max(0, raw.start);
    const end = clipDuration > 0 ? Math.min(clipDuration, start + len) : start + len;
    return { ...raw, id: newLayerId(), start: round(start, 3), end: round(Math.max(start + 0.1, end), 3) } as Layer;
  });
  // Пины внутри пачки (плашка → текст): цель получила новый id — пин переезжает на него.
  const ids = new Map(incoming.map((raw, i) => [raw.id, fitted[i].id]));
  for (const l of fitted) if (l.pin?.to && ids.has(l.pin.to)) l.pin = { ...l.pin, to: ids.get(l.pin.to)! };
  const graphics = fitted.filter((l) => l.type !== "audio");
  if (graphics.length) {
    const from = Math.min(...graphics.map((l) => l.start));
    const to = Math.max(...graphics.map((l) => l.end));
    // Бросили на конкретную дорожку — туда и кладём; иначе — на свободную.
    const target = track != null ? Math.max(0, Math.min(MAX_TRACK, track)) : freeTrack(existing, from, to);
    for (const l of graphics) l.track = target;
  }
  for (const l of fitted) if (l.type === "audio") l.track = 0;
  return [...existing, ...fitted];
}

/** Копия слоя рядом по времени (Ctrl+D). */
export function duplicateLayer(layers: Layer[], id: string, clipDuration: number): { layers: Layer[]; id: string | null } {
  const src = layers.find((l) => l.id === id);
  if (!src) return { layers, id: null };
  const len = src.end - src.start;
  const start = Math.min(src.end, Math.max(0, clipDuration - len));
  const copy = { ...structuredClone(src), id: newLayerId(), start, end: start + len } as Layer;
  copy.track = copy.type === "audio" ? 0 : freeTrack(layers, copy.start, copy.end);
  return { layers: [...layers, copy], id: copy.id };
}

/** Короткое имя слоя для дорожки и списка. */
export function layerTitle(layer: Layer): string {
  if (layer.name) return layer.name;
  switch (layer.type) {
    case "text":
      return layer.props.text?.split("\n")[0]?.slice(0, 40) || "Текст";
    case "tracked_text":
      return `На поверхности: ${layer.props.text?.split("\n")[0]?.slice(0, 30) || "текст"}`;
    case "trail":
      return "След броска";
    case "emoji":
      return layer.props.char || "Эмодзи";
    case "counter":
      return `${layer.props.prefix ?? ""}${layer.props.to ?? ""}${layer.props.suffix ?? ""}` || "Счётчик";
    case "callout":
      return layer.props.title || "Плашка";
    case "nameplate":
      return layer.props.handle ? `Канал ${layer.props.handle}` : "Плашка канала";
    case "social":
      return layer.props.style === "post" ? `Пост ${layer.props.name ?? ""}`.trim() : `Комментарий ${layer.props.name ?? ""}`.trim();
    case "page":
      return layer.props.device === "phone" ? "Страница в телефоне" : "Страница сайта";
    case "chart":
      return layer.props.title || "График";
    case "figure":
      return layer.props.title || ({ formula: "Формула", chart: "График", diagram: "Схема" } as const)[layer.props.kind] || "Формула / схема";
    case "progress":
      return "Прогресс";
    case "shape":
      return { rect: "Прямоугольник", ellipse: "Круг", line: "Линия", arrow: "Стрелка", triangle: "Треугольник", star: "Звезда", burst: "Взрыв", star4: "Искра", scribble: "Штриховка", cursor: "Курсор" }[layer.props.kind] ?? "Фигура";
    case "image":
      return "Картинка";
    case "particles":
      return { burst: "Разлёт искр", sparkle: "Мерцание", confetti: "Конфетти", rise: "Искорки вверх" }[layer.props.kind ?? "burst"] ?? "Частицы";
    case "physics":
      return { drop: "Физика: падение", rain: "Физика: дождь", burst: "Физика: разлёт", stack: "Физика: куча" }[layer.props.spawn ?? "drop"] ?? "Физика";
    case "video":
      return layer.props.device === "phone" ? "Видео в телефоне" : "Видео";
    case "audio":
      return "Звук";
    case "captions":
      return "Субтитры";
    case "chat":
      return "Чат стрима";
    case "pngtuber":
      return "PNGtuber";
    case "fx":
      return FX_TITLES[layer.props.kind ?? "vhs"] ?? "Эффект";
    case "scene":
      return "3D-сцена";
    case "bubbles":
      return "Облако пузырей";
    case "carousel":
      return layer.props.cards?.[0]?.title ? `Карусель: ${layer.props.cards[0].title}` : "Карусель карточек";
    case "waveform":
      return "Волна голоса";
    case "tile_wall":
      return "Стена плиток";
    case "flow_diagram":
      return "Схема сделки";
    case "logo_reveal":
      return "Логотип кистью";
    case "group":
      return "Группа";
    case "code":
      return layer.props.goal ? `Код: ${layer.props.goal.slice(0, 30)}` : "Код-слой";
    case "ui": {
      const title = layer.props.title || layer.props.label || layer.props.text;
      const kind = UI_COMPONENT_TITLES[layer.props.component] ?? "Плоский UI";
      return title ? `${kind}: ${title}` : kind;
    }
    default:
      return "Слой";
  }
}

/**
 * Подписи и значки компонентов слоя ui (flat/kit.ts) в списке слоёв, таймлайне и инспекторе. Тип
 * `Record<FlatComponent, …>`: новый компонент кита без подписи или значка не соберётся (tsc), а
 * tests/test_frontend_kit_labels.py ловит это ещё в pytest — 23.11 сборка падала на `file` прямо перед выкладкой.
 */
export const UI_COMPONENT_TITLES: Record<FlatComponent, string> = {
  hook: "Хук",
  chip: "Чип",
  title: "Заголовок",
  stat: "Карточка с числом",
  bars: "Сравнение",
  counter: "Счётчик",
  checklist: "Чек-лист",
  toast: "Уведомление",
  window: "Окно",
  file: "Значок файла",
};

export const UI_COMPONENT_ICON: Record<FlatComponent, string> = {
  hook: "❗",
  chip: "⬭",
  title: "H",
  stat: "#",
  bars: "▤",
  counter: "№",
  checklist: "☑",
  toast: "🔔",
  window: "🗔",
  file: "📄",
};

/** Значок слоя: у плоского UI — по компоненту, у остальных — по типу. */
export function layerIcon(layer: Layer): string {
  if (layer.type === "ui") return UI_COMPONENT_ICON[layer.props.component] ?? LAYER_ICON.ui;
  return LAYER_ICON[layer.type];
}

export const LAYER_ICON: Record<Layer["type"], string> = {
  text: "T",
  tracked_text: "🧱",
  trail: "☄",
  shape: "◆",
  image: "🖼",
  video: "🎞",
  emoji: "😀",
  particles: "✦",
  physics: "⚛",
  counter: "#",
  progress: "▭",
  chart: "📊",
  figure: "∑",
  callout: "▤",
  nameplate: "@",
  social: "❝",
  page: "🌐",
  captions: "💬",
  chat: "🗨",
  audio: "♪",
  pngtuber: "🗣",
  fx: "✺",
  scene: "🧊",
  bubbles: "◎",
  carousel: "▥",
  waveform: "≋",
  tile_wall: "▦",
  flow_diagram: "⇄",
  logo_reveal: "✍",
  ui: "▣",
  transition: "⧉",
  group: "⊞",
  code: "</>",
};

/** Подписи видов эффекта кадра (fx). */
export const FX_TITLES: Record<string, string> = {
  vhs: "VHS",
  scanlines: "Строки развёртки",
  light_leak: "Засветка",
  chromatic: "Аберрация",
  flash_frame: "Вспышка",
  grain_overlay: "Зерно",
  rgb_split: "Глитч: RGB-сдвиг",
  tear: "Глитч: разрывы строк",
  datamosh_lite: "Глитч: датамош",
  pixel_sort_lite: "Глитч: штрихи пикселей",
  grayscale: "Ч/б",
  negate: "Негатив",
  backdrop: "Фон под плашками",
  duotone: "Две краски (рисограф)",
  dither: "1 бит (растр)",
};
