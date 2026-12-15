// Кинетический текст: слова-удары на цвете, выталкивание плашкой, подмена слова с эхом, сообщение на пружине,
// разлёт стикеров, «программа упала» и «печатающая машина» (код-слой). Движение — ключами обычных слоёв: после
// вставки каждое слово правится как любой другой слой.
import type { KeyPoint, Layer } from "../types";
import { bool, dur, durationParam, FONT, layer, type MotionTemplate, num, role, SOFT, str, type TemplateParams } from "./kit";
import { TYPE_MACHINE_HTML, TYPE_MACHINE_MANIFEST } from "./typeMachine";

const HIT = "sfx:freesound/hit-transition.ogg";
const WHOOSH = "sfx:freesound/whoosh-4.ogg";

/** Плоские цвета фона: соседние контрастны между собой. */
const PALETTES: Record<string, string[]> = {
  "Оранж и чёрный": ["#FF5A1F", "#111111", "#F4F1EA"],
  "Синий и лайм": ["#1F4BFF", "#D6FF3D", "#0B0F24"],
  "Красный и кремовый": ["#E5252A", "#F6EBD9", "#1A1414"],
  "Чёрно-белая": ["#111111", "#FFFFFF"],
};

/** Чёрный или белый текст — что контрастнее на этом цвете (яркость по Rec. 709). */
export function inkOn(hex: string): string {
  const m = /^#([0-9a-f]{6})/i.exec(hex);
  if (!m) return "#FFFFFF";
  const v = parseInt(m[1], 16);
  const lin = (c: number) => ((c / 255) <= 0.04045 ? c / 255 / 12.92 : ((c / 255 + 0.055) / 1.055) ** 2.4);
  const y = 0.2126 * lin((v >> 16) & 255) + 0.7152 * lin((v >> 8) & 255) + 0.0722 * lin(v & 255);
  return y > 0.22 ? "#111111" : "#FFFFFF";
}

const words = (p: TemplateParams, k: string, d: string, max: number) =>
  str(p, k, d)
    .split("|")
    .map((s) => s.trim())
    .filter(Boolean)
    .slice(0, max);

/** Кегль, при котором самое длинное слово капсом влезает в `w` px (`em` — ширина знака в кеглях: Montserrat Black ≈ 0.8). */
export function fitCaps(text: string, w: number, max: number, em = 0.8): number {
  const longest = Math.max(1, ...text.split(/\s+/).map((s) => Array.from(s).length));
  return Math.round(Math.max(48, Math.min(max, w / (longest * em))));
}

const caps = (text: string, size: number, color: string) => ({ text, font: FONT, weight: 900, size, color, uppercase: true, maxWidth: 1000, lineHeight: 0.92 });
const sound = (ref: string, start: number, len: number, name: string, volume: number): Layer =>
  layer("audio", { start, end: start + len, name }, { asset_id: ref, volume, fadeIn: 0, fadeOut: 0.12, offset: 0, duck: false });
const r3 = (v: number) => Math.round(v * 1000) / 1000;

export const wordSlam: MotionTemplate = {
  id: "word-slam",
  name: "Слова-удары на цвете",
  category: "Кинетика",
  description: "Слово за словом бьёт во весь кадр, фон каждый раз меняет цвет — хук, перечисление, перебивка",
  duration: 2.1,
  fit: { y: "frame" },
  params: [
    { name: "words", label: "Слова через |", type: "text", default: "Открыл|Нажал|Готово" },
    { name: "palette", label: "Цвета", type: "select", default: "Оранж и чёрный", options: Object.keys(PALETTES) },
    { name: "sfx", label: "Звук удара", type: "bool", default: true },
    durationParam(2.1),
  ],
  build(p, at) {
    const list = words(p, "words", "Открыл|Нажал|Готово", 8);
    const pal = PALETTES[str(p, "palette", "Оранж и чёрный")] ?? PALETTES["Оранж и чёрный"];
    const step = Math.max(0.2, dur(p, 2.1) / Math.max(1, list.length));
    const out: Layer[] = [];
    list.forEach((text, i) => {
      const start = r3(at + i * step);
      const end = r3(start + step);
      const bg = pal[i % pal.length];
      const tilt = i % 2 ? 3 : -3;
      out.push(
        layer("shape", { start, end, track: 1, name: `Фон ${i + 1}` }, { kind: "rect", w: 1080, h: 1920, fill: bg, stroke: null, radius: 0 }),
        layer(
          "text",
          {
            start,
            end,
            track: 2,
            rotation: tilt,
            name: `Слово ${i + 1}`,
            // Влетает крупным за 5 кадров и дальше чуть подрастает: кадр не замирает до следующего удара.
            keys: {
              scale: [
                { t: 0, v: 1.7, ease: "outQuart" },
                { t: 0.16, v: 1, ease: "linear" },
                { t: r3(step), v: 1.07 },
              ],
              rotation: [
                { t: 0, v: tilt * 3, ease: "outBack" },
                { t: 0.2, v: tilt },
              ],
            },
            motionBlur: 0.4,
          },
          { ...caps(text, fitCaps(text, 960, 640, 0.5), inkOn(bg)), font: "Alumni Sans", lineHeight: 0.8 },
        ),
      );
    });
    if (bool(p, "sfx", true)) out.push(sound(HIT, at, 1, "Звук удара", 0.6));
    return { layers: out };
  },
};

export const wordPush: MotionTemplate = {
  id: "word-push",
  name: "Плашка выталкивает слово",
  category: "Кинетика",
  description: "Цветная лента въезжает сбоку и выпихивает старое слово новым: «было → стало», отказ от лишнего",
  duration: 2.6,
  fit: { x: "frame" },
  params: [
    { name: "from", label: "Было", type: "text", default: "Вручную" },
    { name: "to", label: "Стало", type: "text", default: "Само" },
    { name: "color", label: "Цвет ленты", type: "color", default: "#FF5A1F" },
    { name: "hold", label: "Старое слово держится, с", type: "number", default: 0.9, min: 0.3, max: 10 },
    { name: "y", label: "Высота (0 — верх)", type: "number", default: 0.4, min: 0.1, max: 0.9 },
    { name: "sfx", label: "Звук", type: "bool", default: true },
    durationParam(2.6),
  ],
  build(p, at) {
    const len = Math.max(1.2, dur(p, 2.6));
    const end = at + len;
    const hold = Math.max(0.1, Math.min(len - 0.9, num(p, "hold", 0.9)));
    const y = num(p, "y", 0.4);
    const color = str(p, "color", "#FF5A1F");
    const from = str(p, "from", "Вручную");
    const to = str(p, "to", "Само");
    const push = 0.42;
    // Лента и слово на ней едут как одно тело; старое слово трогается, когда край ленты до него доходит.
    const ride: KeyPoint[] = [
      { t: 0, v: -0.55, ease: "outQuart" },
      { t: push, v: 0.5 },
      { t: r3(len - hold - 0.24), v: 0.5, ease: "inCubic" },
      { t: r3(len - hold), v: 1.55 },
    ];
    const out: Layer[] = [
      role(layer(
        "text",
        {
          start: at,
          end: at + hold + push,
          track: 1,
          y,
          name: "Было",
          in: { type: "pop", duration: 0.25 },
          keys: { x: [{ t: 0, v: 0.5 }, { t: r3(hold + 0.04), v: 0.5, ease: "outQuart" }, { t: r3(hold + push), v: 1.6 }] },
          motionBlur: 0.5,
          shadow: SOFT,
        },
        caps(from, fitCaps(from, 900, 190), "#FFFFFF"),
      ), "from"),
      role(layer(
        "shape",
        { start: at + hold, end, track: 2, y, name: "Лента", keys: { x: ride } },
        { kind: "rect", w: 1080, h: 290, fill: color, stroke: null, radius: 0 },
      ), "plate"),
      role(layer(
        "text",
        { start: at + hold, end, track: 3, y, name: "Стало", keys: { x: ride }, motionBlur: 0.4 },
        caps(to, fitCaps(to, 900, 210), inkOn(color)),
      ), "to"),
    ];
    if (bool(p, "sfx", true)) out.push(sound(WHOOSH, at + hold, 0.9, "Вжух", 0.5));
    return { layers: out };
  },
  controls: [
    { id: "from", name: "Было", kind: "text", layer: "from", param: "props.text" },
    { id: "to", name: "Стало", kind: "text", layer: "to", param: "props.text" },
    { id: "color", name: "Цвет ленты", kind: "color", layer: "plate", param: "props.fill" },
  ],
};

export const wordSwap: MotionTemplate = {
  id: "word-swap",
  name: "Подмена слова",
  category: "Кинетика",
  description: "Строка стоит, под ней меняется одно слово, от старого остаётся эхо: «Монтирую: ночью / в метро / никогда»",
  duration: 3,
  params: [
    { name: "lead", label: "Строка сверху", type: "text", default: "Монтирую" },
    { name: "words", label: "Слова через |", type: "text", default: "ночью|в метро|никогда" },
    { name: "color", label: "Цвет слова", type: "color", default: "#FFD400" },
    { name: "y", label: "Высота (0 — верх)", type: "number", default: 0.4, min: 0.1, max: 0.85 },
    durationParam(3),
  ],
  build(p, at) {
    const len = dur(p, 3);
    const end = at + len;
    const list = words(p, "words", "ночью|в метро|никогда", 8);
    const color = str(p, "color", "#FFD400");
    const y = num(p, "y", 0.4);
    const step = Math.max(0.25, len / Math.max(1, list.length));
    const lead = str(p, "lead", "Монтирую");
    // Один кегль на все слова: меняется слово, а не размер.
    const size = Math.min(...list.map((w) => fitCaps(w.replace(/\s+/g, "_"), 940, 190)));
    const outline = { color: "#000000", width: 10 };
    const out: Layer[] = [
      layer("text", { start: at, end, track: 2, y: y - 0.085, name: "Строка", in: { type: "rise", duration: 0.35 }, out: { type: "fade", duration: 0.15 }, shadow: SOFT }, { ...caps(lead, fitCaps(lead, 900, 110), "#FFFFFF"), stroke: outline }),
    ];
    list.forEach((text, i) => {
      const start = r3(at + i * step);
      const last = i === list.length - 1;
      const stop = last ? end : r3(start + step);
      out.push(
        layer(
          "text",
          {
            start,
            end: stop,
            track: 3,
            y,
            name: `Слово ${i + 1}`,
            keys: { y: [{ t: 0, v: y - 0.03, ease: "spring(0.45)" }, { t: 0.34, v: y }], opacity: [{ t: 0, v: 0 }, { t: 0.07, v: 1 }] },
            out: last ? { type: "fade", duration: 0.15 } : null,
          },
          { ...caps(text, size, color), stroke: outline },
        ),
      );
      if (last) return;
      // Эхо ушедшего слова: два контура всплывают вверх и тают.
      [0.3, 0.12].forEach((alpha, k) => {
        out.push(
          layer(
            "text",
            {
              start: stop,
              end: r3(stop + 0.36 + k * 0.08),
              track: 1,
              y,
              name: `Эхо ${i + 1}`,
              keys: { y: [{ t: 0, v: y, ease: "outCubic" }, { t: 0.36, v: r3(y + 0.05 + k * 0.035) }], opacity: [{ t: 0, v: alpha * 2 }, { t: 0.36, v: 0 }] },
            },
            caps(text, size, color),
          ),
        );
      });
    });
    return { layers: out };
  },
};

export const springMessage: MotionTemplate = {
  id: "spring-message",
  name: "Сообщение на пружине",
  category: "Кинетика",
  description: "Пузырь сообщения влетает с раскачкой и встаёт наискосок, следом на угол прилетает реакция",
  duration: 3,
  params: [
    { name: "text", label: "Сообщение", type: "text", default: "ты где? мы уже начали" },
    { name: "name", label: "Имя (необязательно)", type: "text", default: "Лёха" },
    { name: "reaction", label: "Реакция", type: "emoji", default: "😂" },
    { name: "color", label: "Цвет пузыря", type: "color", default: "#FFFFFF" },
    { name: "y", label: "Высота (0 — верх)", type: "number", default: 0.4, min: 0.1, max: 0.85 },
    durationParam(3),
  ],
  build(p, at) {
    const end = at + dur(p, 3);
    const y = num(p, "y", 0.4);
    const color = str(p, "color", "#FFFFFF");
    const ink = inkOn(color);
    const name = str(p, "name", "").trim();
    const react = str(p, "reaction", "").trim();
    const board = layer(
      "group",
      {
        start: at,
        end,
        track: 1,
        y,
        rotation: -5,
        name: "Сообщение",
        keys: {
          y: [{ t: 0, v: y + 0.75, ease: "spring(0.35)" }, { t: 0.75, v: y }],
          rotation: [{ t: 0, v: 16, ease: "spring(0.55)" }, { t: 1.1, v: -5 }],
        },
        out: { type: "zoom", duration: 0.2 },
      },
      {},
    );
    const out: Layer[] = [
      board,
      role(layer(
        "shape",
        { start: at, end, track: 1, y, parent: board.id, name: "Пузырь", pin: { to: "text", pad: [60, 46, 60, 46] }, shadow: { color: "#000000", blur: 46, x: 0, y: 22, opacity: 0.4 } },
        { kind: "rect", w: 880, h: 280, radius: 64, fill: color, stroke: null },
      ), "bubble"),
      role(layer(
        "text",
        { start: at, end, track: 2, y, parent: board.id, name: "Текст" },
        { text: str(p, "text", "ты где? мы уже начали"), font: "Golos Text", weight: 700, size: 82, color: ink, align: "left", maxWidth: 780, lineHeight: 1.14 },
      ), "text"),
    ];
    if (name) {
      out.push(role(layer(
        "text",
        { start: at, end, track: 2, y: y - 0.085, parent: board.id, name: "Имя", pin: { to: "bubble", edges: ["left", "top"], pad: [-24, 70, 0, 0] }, shadow: SOFT },
        { text: name, font: "Golos Text", weight: 700, size: 48, color: "#FFFFFF" },
      ), "name"));
    }
    if (react) {
      out.push(role(layer(
        "emoji",
        {
          start: at + 0.7,
          end,
          track: 3,
          x: 0.8,
          y: y + 0.05,
          parent: board.id,
          name: "Реакция",
          in: { type: "pop", duration: 0.35 },
          shadow: SOFT,
          pin: { to: "bubble", edges: ["right", "bottom"], pad: [0, 0, 34, 76] },
        },
        { char: react, size: 136 },
      ), "reaction"));
    }
    return { layers: out };
  },
  controls: [
    { id: "text", name: "Сообщение", kind: "text", layer: "text", param: "props.text" },
    { id: "color", name: "Цвет пузыря", kind: "color", layer: "bubble", param: "props.fill" },
  ],
};

export const stickerBurst: MotionTemplate = {
  id: "sticker-burst",
  name: "Разлёт стикеров",
  category: "Кинетика",
  description: "Слово бьёт по центру, из-под него веером вылетают стикеры и повисают вокруг",
  duration: 2.4,
  params: [
    { name: "text", label: "Слово", type: "text", default: "Вышло" },
    { name: "stickers", label: "Стикеры (эмодзи подряд)", type: "text", default: "🔥🎮😱⚡🎧🚀" },
    { name: "color", label: "Цвет слова", type: "color", default: "#FFFFFF" },
    { name: "sfx", label: "Звук удара", type: "bool", default: true },
    durationParam(2.4),
  ],
  build(p, at) {
    const end = at + dur(p, 2.4);
    const text = str(p, "text", "Вышло");
    const color = str(p, "color", "#FFFFFF");
    const seg = new Intl.Segmenter("ru", { granularity: "grapheme" });
    const chars = Array.from(seg.segment(str(p, "stickers", "🔥🎮😱⚡🎧🚀")), (s) => s.segment.trim()).filter(Boolean).slice(0, 10);
    const cy = 0.42;
    const out: Layer[] = chars.map((char, i) => {
      // Две дуги — над словом и под ним: сбоку стикеры прятались бы за буквами.
      const up = i % 2 === 0;
      const inArc = up ? Math.ceil(chars.length / 2) : Math.floor(chars.length / 2);
      const u = inArc > 1 ? Math.floor(i / 2) / (inArc - 1) : 0.5;
      const x = r3(0.14 + u * 0.72 + (up ? 0 : 0.02));
      const y = r3(cy + (up ? -1 : 1) * (0.115 + Math.sin(u * Math.PI) * 0.06));
      const start = r3(at + 0.08 + i * 0.025);
      const spin = i % 2 ? 24 : -20;
      return layer(
        "emoji",
        {
          start,
          end,
          track: 1,
          x,
          y,
          rotation: spin / 2,
          name: `Стикер ${i + 1}`,
          keys: {
            x: [{ t: 0, v: 0.5, ease: "spring(0.35)" }, { t: 0.6, v: x }],
            y: [{ t: 0, v: cy, ease: "spring(0.35)" }, { t: 0.6, v: y }],
            scale: [{ t: 0, v: 0.2, ease: "outBack" }, { t: 0.35, v: 1 }],
            rotation: [{ t: 0, v: -spin * 3, ease: "outCubic" }, { t: 0.6, v: spin / 2 }],
          },
          loop: { type: "wiggle", speed: 0.7 + (i % 3) * 0.2, amount: 0.7 },
          out: { type: "zoom", duration: 0.18 },
          shadow: SOFT,
        },
        { char, size: 190 - (i % 3) * 24 },
      );
    });
    out.push(
      layer(
        "text",
        { start: at, end, track: 2, y: cy, rotation: -4, name: "Слово", in: { type: "stomp", duration: 0.25 }, out: { type: "zoom", duration: 0.2 }, shadow: SOFT },
        { ...caps(text, fitCaps(text, 620, 210), color), stroke: { color: "#000000", width: 16 } },
      ),
    );
    if (bool(p, "sfx", true)) out.push(sound(HIT, at, 1, "Звук удара", 0.6));
    return { layers: out };
  },
};

export const appCrash: MotionTemplate = {
  id: "app-crash",
  name: "Программа упала",
  category: "Кинетика",
  description: "Окно «не отвечает» размножается шлейфом по экрану, сбой — и синий экран с вашей фразой: заставка или перебивка",
  duration: 3.6,
  fit: { x: "frame", y: "frame" },
  params: [
    { name: "app", label: "Программа", type: "text", default: "Монтажка" },
    { name: "error", label: "Ошибка в окне", type: "text", default: "Проект не сохранён" },
    { name: "text", label: "Фраза на синем экране", type: "text", default: "И так каждый вечер" },
    { name: "color", label: "Цвет экрана сбоя", type: "color", default: "#1457D9" },
    { name: "sfx", label: "Звук сбоя", type: "bool", default: true },
    durationParam(3.6),
  ],
  build(p, at) {
    const len = Math.max(2, dur(p, 3.6));
    const end = at + len;
    const color = str(p, "color", "#1457D9");
    const ink = inkOn(color);
    const crash = r3(at + Math.min(1.5, len * 0.45));
    const win = { component: "window" as const, theme: "light" as const, variant: "app" as const, label: str(p, "app", "Монтажка"), title: "Не отвечает", text: str(p, "error", "Проект не сохранён"), w: 820 };
    const out: Layer[] = [];
    // Шлейф зависшего окна: копии остаются там, где окно «протащили», — дугой, по одной за два кадра.
    const COPIES = 11;
    for (let i = 0; i < COPIES; i++) {
      const k = i / (COPIES - 1);
      out.push(
        layer(
          "ui",
          { start: i === 0 ? at : r3(at + 0.55 + i * 0.066), end: crash, track: 1, x: r3(0.5 + Math.sin(k * Math.PI * 1.5) * 0.2), y: r3(0.3 + k * 0.4), name: i === 0 ? "Окно" : `Копия окна ${i}`, in: i === 0 ? { type: "zoom", duration: 0.18 } : null },
          win,
        ),
      );
    }
    out.push(
      layer("shape", { start: crash, end, track: 2, name: "Экран сбоя" }, { kind: "rect", w: 1080, h: 1920, fill: color, stroke: null, radius: 0 }),
      layer("text", { start: crash, end, track: 3, x: 0.5, y: 0.27, name: "Смайл" }, { text: ":(", font: "Golos Text", weight: 700, size: 240, color: ink, align: "left", boxWidth: 840, maxWidth: 840 }),
      layer(
        "text",
        { start: crash + 0.15, end, track: 3, x: 0.5, y: 0.47, name: "Фраза", in: { type: "typewriter", duration: 0.7 } },
        { text: str(p, "text", "И так каждый вечер"), font: "Golos Text", weight: 700, size: 84, color: ink, align: "left", boxWidth: 840, maxWidth: 840, lineHeight: 1.12 },
      ),
      layer("fx", { start: r3(crash - 0.12), end: r3(crash + 0.2), track: 4, name: "Сбой" }, { kind: "rgb_split", intensity: 0.9, speed: 1 }),
      layer("fx", { start: r3(end - 0.2), end, track: 4, name: "Сбой на уходе" }, { kind: "tear", intensity: 0.8, speed: 1 }),
    );
    if (bool(p, "sfx", true)) out.push(sound(HIT, crash, 1, "Звук сбоя", 0.6));
    return { layers: out };
  },
};

export const typeMachine: MotionTemplate = {
  id: "type-machine",
  name: "Печатающая машина",
  category: "Кинетика",
  description: "Чертёжный механизм набирает фразу: большое табло с текущей буквой, барабан, маховик с ремнём и каретка печатает строку",
  duration: 5,
  params: [
    { name: "text", label: "Фраза", type: "text", default: "я не сплю я рендерю" },
    { name: "accent", label: "Цвет механизма", type: "color", default: "#FF5A1F" },
    { name: "paper", label: "Цвет листа", type: "color", default: "#EFEDE6" },
    { name: "flash", label: "Вспышка-негатив на словах", type: "bool", default: true },
    durationParam(5),
  ],
  build(p, at) {
    const len = Math.max(1.5, dur(p, 5));
    return {
      layers: [
        role(layer(
          "code",
          { start: at, end: at + len, track: 2, name: "Печатающая машина" },
          {
            html: TYPE_MACHINE_HTML,
            manifest: TYPE_MACHINE_MANIFEST,
            values: {
              text: str(p, "text", "я не сплю я рендерю").slice(0, 60),
              accent: str(p, "accent", "#FF5A1F"),
              paper: str(p, "paper", "#EFEDE6"),
              flash: bool(p, "flash", true),
              // Фраза допечатана за 0.8 с до конца: готовую строку успевают прочитать.
              type_s: r3(Math.max(0.6, len - 0.3 - 0.8)),
            },
            goal: "механизм печатает фразу по букве",
            w: 1080,
            h: 1920,
          },
        ), "machine"),
      ],
    };
  },
  controls: [
    { id: "text", name: "Фраза", kind: "text", layer: "machine", param: "props.values.text" },
    { id: "accent", name: "Цвет механизма", kind: "color", layer: "machine", param: "props.values.accent" },
  ],
};

export const KINETIC_TEMPLATES: MotionTemplate[] = [wordSlam, wordPush, wordSwap, springMessage, stickerBurst, appCrash, typeMachine];
