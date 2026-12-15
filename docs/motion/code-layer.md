# Код-слой («мотив», тип слоя `code`)

Графика, которой нет среди наших типов слоёв (своя диаграмма, маршрут по карте, терминал, схема процесса), без
доработки движка: агент пишет самодостаточную HTML/SVG/Canvas-страницу с функцией `render(t)` и манифест свойств.
Часы держит сервис: один и тот же `t` всегда даёт одни и те же пиксели — в превью и в рендере.

Правила «мотива» — по образцу WeftCut `docs/motif-authoring.md` (MIT, см. docs/NOTICE-motion.md), идея
`render(t)` — LumReels `engine/AUTHORING.md`. Пересказано своими словами и упрощено под наш движок.

## Как это устроено

| Где | Что |
| --- | --- |
| `app/code_layer.py` | манифест и значения, линтер, сборка страницы, рендер в webm с альфой, кэш, превращение в `image` |
| `app/code_layer_runtime.js` = `frontend/src/motion/coderuntime.ts` | обвязка страницы (`VVF`, заглушки часов и сети); тексты равны, проверяет `tests/test_code_layer.py` |
| `node/code-layer.mjs` | headless Chromium по CDP (обвязка из `svg-to-webm.mjs`), кадр за кадром `render(i / fps)`, PNG с альфой → ffmpeg VP9 yuva420p |
| `frontend/src/motion/layers/code.ts` | размер слоя для рамки и мыши; на холсте не рисуется |
| `frontend/src/pages/workspace/preview/codeFrames.ts` | превью: страница в `<iframe sandbox="allow-scripts">` поверх холста, время — `postMessage` |
| `.../motion/inspector/CodeSection.tsx` | свойства манифеста в инспекторе, моменты `cue_*_s` отдельно, ошибка страницы |
| `app/code_layer_tools.py` | MCP и встроенный ассистент: `add_code_layer`, `code_layer_examples` |
| `assets/code_layers/` | примеры: `bar_chart`, `route_map`, `terminal`, `type_machine` (html + json с манифестом); `type_machine` ещё и шаблон галереи — после правки `node node/gen-type-machine.mjs` |

Рендер: `resolve_layer_assets` (app/motion_render.py) зовёт `expand_code_layers` — каждый код-слой рендерится
(кэш по хешу страницы, значений, размера и длины; `codelayer:<ключ>` → `<файлы для монтажа>/code-layer/<ключ>.webm`)
и едет в компоновщик слоем `image` с этим webm. Дальше всё как у анимированной картинки: кадры по времени слоя,
ключи, вход/выход, порядок слоёв, камера, форматы. Кадров `round(длина · 30) + 1`, длина слоя ≤ 60 с. Chromium
один за раз (`BROWSER_LOCK`) и закрывается после каждого слоя. Ошибка линтера или среды — слой пропущен с пометкой.

Превью: в превью код-слой лежит поверх остальных слоёв и субтитров (в рендере — на своём месте). Значения свойств
уходят сообщением, правка в инспекторе страницу не перезагружает. CSP страницы: без сети, без `eval`, картинки и
шрифты только `data:` (в рендере ещё `file:` — наши шрифты из `vendor/fonts` подключаются по семействам, что
упомянуты в странице; в превью — если шрифт есть в системе).

## Договор страницы

```html
<style> svg { position: absolute; inset: 0 } </style>
<svg id="s"></svg>
<script>
  function setup(props, vvf) { /* один раз: DOM, раскладка; можно async */ }
  function render(t, props, vvf) {
    const k = vvf.ease.out(vvf.progress(t, props.cue_in_s, props.cue_in_s + 0.6));
    /* кадр только из t: никакого накопленного состояния */
  }
</script>
```

- `t` — секунды слоя (0 — начало слоя). `render` может вернуть Promise.
- `props` — значения манифеста (умолчания + `values` слоя). `vvf`: `width`, `height`, `fps`, `duration`, `t`,
  `frame`, `random('ключ')` — генератор с зерном, `progress(t, a, b)`, `lerp`, `clamp`,
  `ease.{linear,in,out,inOut,outBack,outExpo}`.
- Фон прозрачный; размер страницы — `w`×`h` слоя (px кадра 1080×1920).
- CSS `@keyframes` можно — хозяин ставит их на паузу и перематывает на `t`. CSS `transition` — нет (идёт по часам).

## Манифест

```json
[{"name": "accent", "type": "color", "default": "#ffd400", "label": "Цвет"},
 {"name": "count", "type": "number", "default": 5, "min": 1, "max": 12, "step": 1},
 {"name": "mode", "type": "enum", "options": ["bars", "line"], "default": "bars"},
 {"name": "title", "type": "string", "default": "…", "max_length": 40},
 {"name": "cue_grow_s", "type": "number", "default": 0.4, "min": 0, "max": 20}]
```

Типы `number | color | string | enum | bool`, имена `a-z0-9_` с буквы, ≤ 32 свойств. Моменты — number
`cue_<имя>_s` в секундах слоя: их двигают в инспекторе, страница сама пересчитывает кадр. Значения слоя вне
диапазона прижимаются к нему, лишние имена отбрасываются (с пометкой).

## Правила (линтер `lint_code`)

Ошибки — слой не принимается и не рендерится:

- нет `render(t)`; страница больше 64 КБ;
- `fetch`, `XMLHttpRequest`, `WebSocket`, `import`, внешние `src`/`href`/`url()`, `@import`;
- `Date.now`, `new Date()`, `performance.now`, `Math.random` (бери `vvf.random('ключ')`);
- `setTimeout`, `setInterval`, `requestAnimationFrame`, `eval`, `new Function`, воркеры;
- `<video>`, `<audio>`, `<iframe>`, `<object>`, `<embed>` — движущееся видео отдельным слоем.

Обвязка вдобавок глушит всё это во время работы (часы стоят на `t`, `Math.random` с зерном кадра, таймеры —
пустышки, сеть отклоняется) и сообщает, что страница звала, — это пометка рендера и ошибка в инспекторе.

Предупреждения — ремесло:

- одна цель на слой: `goal` одной строкой; «и» в описании — это два слоя;
- лесенка появлений — несколькими код-слоями со сдвигом `start`, а не задержками внутри страницы
  (`delay`, `stagger`, `animation-delay`). Если части зависят друг от друга (столбики одной диаграммы),
  оставь в странице комментарий `interaction: почему`;
- свойство манифеста, которое страница не читает, и `props.x`, которого нет в манифесте;
- момент `cue_*_s` позже конца слоя.

## Инструменты

- `add_code_layer(html, manifest, goal, w, h, at | at_word, duration, values, x, y, in, out)` — проверка и слой;
  `dry_run: true` — только проверка; `layer_id` — заменить страницу/манифест/значения своего код-слоя.
- `code_layer_examples()` — список примеров; `code_layer_examples(name)` — страница с манифестом целиком.
- Значения потом правятся и `update_layer(id, patch: {props: {values: {…}}})`, и в инспекторе.
- После — `view_frame` в начале, на моментах и в конце слоя.

## Проверка

`pytest tests/test_code_layer.py`, `node --test node/code-layer.test.mjs` (`npm run test:code-layer`; без Chromium
тест рендера пропускается).
