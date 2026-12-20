# Авторство: данные движения и звука из чужих проектов

Волна 2b разбора репозиториев (docs/research/repos-2026-11-30.md, -backlog.md). Сюда — что взято, откуда, на какой
лицензии и что изменено. Код и тексты, куда это легло, ссылаются на этот файл.

## motionmaxxing — Apache License 2.0

- Проект: motionmaxxing — "looksmaxxing for motion graphics", автор Tejas Makwana,
  https://github.com/Tejashmakwana/motionmaxxing (лицензия: Apache License, Version 2.0,
  https://www.apache.org/licenses/LICENSE-2.0; из их NOTICE: "Made by Tejas Makwana · github.com/Tejashmakwana/motionmaxxing").
- Что взято:
  - 12 «замеренных» кривых (`crashIn, popOver, bounceHard, snapSettle, softLand, whip, glide, cruise, softInOut,
    gentleIn, accelExit, crashOut`): формулы и параметры из `runtime/motion.js`, медианные длины (`EASE_FRAMES`) и
    таблица форм из `references/motion.md` §2;
  - статистика движения (медиана 10 кадров, вход ease-out / уход ease-in, перелёт < 9 % движений, вход «с
    крупного», движение вместо проявления, концовка 0.6–1.4 с) и отобранные правила WHEN/DO/BECAUSE
    (`references/motion.md`, `references/transitions.md`), список «Never ship» (`SKILL.md`).
- Изменения: формулы перенесены на TypeScript/Python без изменения чисел; правила пересказаны по-русски своими
  словами и сокращены под вертикальные шортсы, мемы и объяснялки; подписи кривых и умолчания редактора — наши.
- Где лежит: `frontend/src/motion/measuredEasings.ts`, `app/motion_easings.py`, `node/scene3d/src/timeline.ts`
  (`MEASURED_EASE`), `app/motion_rules.py` (MCP `get_motion_rules`), `docs/motion/spec.md` («Easing»).
- Не взято: рантайм на GSAP (у GSAP своя несвободная лицензия), шрифты, медиа, бренды из демо.

## motion-video-kit — MIT License

- Проект: motion-video-kit, автор echris6, https://github.com/echris6/motion-video-kit.

  > MIT License
  >
  > Copyright (c) 2026 echris6
  >
  > Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
  > documentation files (the "Software"), to deal in the Software without restriction, including without limitation
  > the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and
  > to permit persons to whom the Software is furnished to do so, subject to the following conditions:
  >
  > The above copyright notice and this permission notice shall be included in all copies or substantial portions
  > of the Software.
  >
  > THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO
  > THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
  > AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF
  > CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS
  > IN THE SOFTWARE.

- Что взято:
  - `business-motion-film/scripts/solve-sfx-gains.py` — подбор громкости эффекта в его полосе над музыкой с
    пределом 2–8 кГц; `soften-sfx.sh` — срезы 150 Гц / 6.5 кГц и фейды; правила из `references/audio.md`
    (повторы одинаково, скопления ×0.6, пол 2–8 кГц, предел пика) → `app/sfx_gain.py` (MCP `balance_sfx`,
    `auto_mix(sfx_mode: "band")`, кнопка «Звуки по полосе» во вкладке «Звук», пресет `soft_sfx` в `app/audio_fx.py`);
  - `backtime-music.py` — концовка трека на конец ролика (уже было в `app/music_fit.py`) и короткое нарастание
    0.04 с на точке входа трека с середины (`music_fit.cut_in`);
  - темп 30-секундного ролика, 6 правил и 16 механизмов переходов (`references/motion-grammar.md`), планка качества
    (`references/quality-bar.md`) → `app/motion_rules.py`.
- Изменения: переписано на numpy без scipy (FFT-полосы вместо фильтров Баттерворта, бисекция вместо перебора),
  встроено в модель сведения клипа; тексты пересказаны по-русски.

## vox-explainer-skill и bang-motion — MIT License

ideas: vox-explainer-skill (MIT), bang-motion (MIT)

- Разбор: `docs/research/repos-3-2026-11-30.md`. Из обоих проектов взяты только идеи; код, тексты правил и промпты
  написаны заново (у vox-explainer-skill кода нет вовсе — четыре markdown-файла).
- vox-explainer-skill:
  - скелет сценария «холодный старт с фактом → «чтобы понять X, вернёмся…» → нарастание → осложнение → развязка»,
    25–35 слов на бит, числа словами → `app/explainer_vox.py` (опция `skeleton: "vox"` у `explainer_create`,
    находки шага «Текст до озвучки» в `app/explainer_gates.py`), числа словами — свой `app/ru_numbers.py`;
  - время клипа по замеренной озвучке → `explainer_vox.beat_timing` / `fit_scene_durations` (timeline.vox ролика);
  - ducking музыки компрессором sidechaincompress → `app/audio_duck.py` (`mix.duck_mode: "sidechain"`,
    `auto_mix(duck_mode)`, `set_mix(duck_mode, sidechain_params)`).
- bang-motion:
  - бриф стиля: 3 кандидата, источник каждого цвета, «отличие от прошлого клипа хотя бы по 3 из 4 осей» →
    `app/style_brief.py` (MCP `style_brief`);
  - настоящие фото с Wikimedia Commons с проверкой лицензии → `app/archive_photos.py` (MCP `archive_photo_search`,
    `archive_photo_fetch`) — строже, чем у них: только CC0 и общественное достояние, без CC BY (правило владельца),
    плюс NASA Images; растр и две краски — свои на numpy.

## claude-drawing-skill и vox-explainer-skill — MIT License

ideas: claude-drawing-skill (MIT), vox-explainer-skill (MIT)

- Проекты: claude-drawing-skill (процедурная библиотека рисования на numpy + Pillow) и vox-explainer-skill (описание
  грамматики editorial-коллажа), оба под MIT License; разбор — docs/research/repos-3-2026-11-30.md.
- Что взято — только идеи, код и тексты не копировались:
  - физическая модель бумаги: рваный край «размытие + 2 октавы шума + порог», белая кайма разрыва 5–8 px на части
    края, тень без «обнимания», рез ножницами ломаной, которая не заходит в объект, лента, штамп, растр, «старое
    фото» по карте высот, газета с псевдотекстом, «рисуется по шагам», списки «проблема → исправление с числами» и
    маршрутизатор «тема → стиль»;
  - грамматика editorial-коллажа: вырезки с белой каймой 3–6 px и тенью, кремовая бумага, растр, малярная лента,
    один акцент на ролик, список «чем стиль НЕ является», камера можно/нельзя (наезд 3–5 %, параллакс, одна живая
    деталь; без 3D-облёта, тряски и морфинга).
- Изменения: всё написано заново под наш движок (ассет рисуется один раз в PNG/APNG и живёт обычным файлом «Файлов
  для монтажа»), числа и пресеты — свои; кадр-образец и демо нарисованы этим кодом из своих векторных фигур.
- Где лежит: `app/paper/` (генератор), `app/paper_tools.py` (MCP `make_paper_asset`, `paper_presets`),
  `app/styles_catalog/catalog.json` (карточка `vox-collage`), `docs/paper/` (кадр и демо), `tools/paper_samples.py`.
- Не взято: платные API vox-explainer (генерация картинок, видео, голоса, музыки), чужие картинки и шрифты.

## bang-motion — MIT License (только идеи и пороги)

- Проект: bang-motion (разбор — `docs/research/repos-3-2026-11-30.md`, одобрен владельцем 30.11).
- Что взято: идеи проверок и числа — запреты «анти-презентации» (≥ 3 сцены на одних проявлениях, > 2 уровней текста,
  Ken Burns как единственное движение, < 2 видов переходов, наезд < ×1.08, скелет «крючок → фича → фича → обещание →
  логотип → CTA»), кегль на телефоне при ширине 1080 (44 / 34 / 30 px), «названное — показано», живость кадра, формат
  критика «проблема → правка с числами» и «один дефект за круг».
- Изменения: код не копировался — проверки написаны заново по плану клипа (слои, камера, субтитры) в формате
  `lint_clip`; пороги для холста/видео основы, медленный дрейф (не судится как «невидимый наезд») и мягкий порог
  живости (< 3 движущихся в плотной сцене вместо их ≥ 10) — наши.
- Где лежит: `app/motion_lint.py`, `app/motion_lint_ppt.py`, `app/motion_lint_text.py`, `app/gauntlet.py`
  (`one_defect`, `format_notes`), `app/render_critique.py` (`one_defect`), `docs/motion/spec.md`.

## bang-motion — MIT License

ideas: bang-motion (MIT) — объяснялки на GSAP/Three.js. Взяты только идеи и числа, код и архитектура свои (без GSAP,
без HTML на клип):

- камера по крупности планов (доля кадра слоя, переезд power2.inOut 0.6–0.9 с, медленный наезд синусом 1.04–1.08 за
  план, край мира не в кадре, тексты после прибытия) → `frontend/src/motion/shots.ts`, MCP `frame_shots`;
- переходы «Пролёт сквозь» (1 → 1.5 power2.in 0.5 с, 1.5 → 1 power3.out 0.95 с) и «Сдвиг» (−d·q² 0.28 с, +d·(1 − q)³
  0.42 с, d 96/72 px) → `frontend/src/motion/flow.ts` (`push_through`, `shift`), `app/motion_flow.py`;
- «живые» умолчания: дрейф ассетов ±22–28 px за 1.3–1.8 с, ±1.5°, 1 → 1.06 за сцену, ≥ 10 движущихся в плотной сцене;
  покой персонажа (тело ±1.1°/1.7 с, голова ±1.7°/2.3 с), моргание раз в ~3.5 с по 0.13 с, шаг sin(t·8), бедро 15°,
  голень 18° → loop `drift` (`frontend/src/motion/animate.ts`), MCP `idle_drift`, `app/motion_rules.py` (темы
  `alive`, `shots`, `transitions`).

## storytold/effectcraft — MIT License (из двойной MIT OR Apache-2.0 берём MIT)

- Проект: EffectCraft, https://github.com/storytold/effectcraft (разбор — `docs/research/artcraft-2026-12-13.md`,
  пункты 1 и 3 «Что берём»). Copyright (c) 2026 ArtCraft Team and the EffectCraft contributors. MIT License.
- Что взято:
  - модель текстового аниматора: свойства «откуда» + Range-селектор (Start/End/Offset, формы Square с мягкостью,
    Ramp Up/Down, Triangle, Round, Smooth, Ease High/Low, Amount, Randomize Order) — формулы из
    `crates/text/src/selectors.rs`;
  - пресеты текста `crates/engine/presets/text_animators.json` (Typewriter, Fade Up Characters, Bounce In Words,
    Tracking In, Blur In, Drop In Lines) — переписаны в наш формат;
  - числа поведений `crates/engine/presets/behaviors.json` (Orbit, Figure Eight, Pendulum, Heartbeat, Breathe,
    Rubber Band, Bouncing Ball, Sway, Wobble, Jitter Scale, Strobe, Flicker, Fade Pulse);
  - параметры переходов `crates/engine/presets/transitions.json` (Clock Reveal, Fan Open, Blinds, Slats, Pixel
    Dissolve, Mosaic, Card Flip, Grid Doors, Lens Pop) — как идеи для своих масок.
- Изменения: код переписан на TypeScript под наш движок (canvas 2D, превью == рендер); позиция единицы задаётся долей
  (порядок «из центра» — наш), вход гонит селектор так, что к концу не выбрано ничего, выход — тот же вход назад;
  перестановка «вразнобой» — своя от зерна; масштаб и поворот слов/строк — вокруг центра единицы; Bounce In Words
  растёт с 0.4, а не с нуля (правило «ничего из нуля»); разрядка — в опорных px; Wiggly-селектор и Character Offset
  не перенесены; маски переходов жёсткие (без растушёвки), карточки «переворачиваются» маской без перспективы.
  Свои пресеты: centerSettle, randomChars, riseWords, spinChars, slideWordsBack, waveAccent.
- Где лежит: `frontend/src/motion/textanim.ts`, `frontend/src/motion/textAnimators.json`,
  `frontend/src/motion/behaviors.ts`, `frontend/src/motion/masks.ts`, `frontend/src/motion/layers/text.ts`
  (`makeAnimatorFx`), `app/motion_limits.py`, `app/motion_schema.py` (`TEXT_ANIMATOR`).

## storytold/craft-libs (crates/ease) — MIT License (из двойной MIT OR Apache-2.0 берём MIT)

- Проект: craft-libs, крейт `craft-ease`, https://github.com/storytold/craft-libs/tree/main/crates/ease (разбор —
  `docs/research/artcraft-2026-12-13.md`, пункт 4 «Что берём»). Copyright (c) 2026 ArtCraft Team and contributors.
  MIT License.
- Что взято (семантика, код свой):
  - изинг «скорость + влияние» стороны отрезка и перевод в cubic-bezier: `Easing::from_temporal` —
    (i0, s0·i0, 1 − i1, 1 − s1·i1), обратный `Easing::temporal`, пределы MIN_INFLUENCE 0.001 и MAX_EASE_Y 10,
    стороны EASY (0, 1/3) и LINEAR (1, 1/6);
  - путь с постоянной скоростью по таблице длин и продолжение по прямой за концами (`MotionPath::point_at_length`);
  - сглаживание пути через точки: касательная = 1/6 линии между соседями (`MotionPath::through`).
- Изменения: переписано на TypeScript под наш формат ключей (`easeIn`/`easeOut` у точки, недостающая сторона — из
  пресета `ease`); таблица длин — ломаная по 48 точкам на отрезок (у них — квадратура Гаусса–Лежандра); путь строится
  из наших отрезков (прямая, дуга `bend`, Безье `handles`).
- Где лежит: `frontend/src/motion/temporal.ts`, `frontend/src/motion/keys.ts`, `frontend/src/motion/motionpath.ts`
  (`constantPathPosition`, `smoothPathThrough`), `frontend/src/pages/workspace/motion/KeyGraph.tsx`,
  `app/motion_normalize.py` (`_norm_temporal`).

## storytold/filmcraft (docs/graphics.md) — только идеи (MIT OR Apache-2.0)

- Проект: FilmCraft, https://github.com/storytold/filmcraft, разделы «Responsive design» и «Graphics templates
  (.fcgt)» (разбор — пункт 5 «Что берём»). Copyright (c) 2026 ArtCraft Team and contributors.
- Что взято как идея, своими словами и своим кодом: ручки шаблона `controls` ({id, name, kind, layer: роль, param,
  min, max}, `param: "enabled"` — видимость), стабильная роль слоя `uid`, пины краёв к той же стороне цели с отступом,
  разрешение по зависимостям; умное растяжение intro/outro (вход и уход держат время, середина тянется).
- Где лежит: `frontend/src/motion/templates/controls.ts`, `frontend/src/motion/pins.ts`,
  `frontend/src/motion/responsive.ts`, `app/motion_template_tools.py` (`set_template_controls`).

## kasfulk/effectcraft-motion-skills — MIT License

- Проект: effectcraft-motion-skills, https://github.com/kasfulk/effectcraft-motion-skills (разбор —
  `docs/research/artcraft-2026-12-13.md`, пункт 7 «Что берём»). Copyright (c) 2026 Kasfulkurniawan. MIT License.
- Что взято:
  - числа темпа из `reference/craft.md`: хук ≤ 9 слов, 3–8 сцен, длина сцены 1.2 + 0.37·слов + 0.25·пунктов
    данных в пределах 2.5–7 с, ролик 20–45 с, финал ≤ 8 слов и призыв ≤ 5;
  - проверка листа кадров из `reference/review.md`: шесть строк наблюдений до оценки, семь линз с планкой 8,
    три худшие проблемы с номером кадра, карточка правки.
- Изменения: числа стали предупреждениями обзора плана (`app/pacing_rules.py`: ИИ-монтаж кусков исходника — сцена
  = куски подряд с вырезанными паузами, слова — по расшифровке, без слов проверки молчат; заготовка промо —
  `build_app_promo`), правило 7 в промпте ИИ-монтажа и пункт 8 чек-листа промо; проверка листа переведена и
  вписана в круг Gauntlet (`docs/playbooks/gauntlet.md`): баллы в круг не пишутся, линза ниже планки — пункт P0/P1,
  карточка правки опирается на `fix_proof`.
- Где лежит: `app/pacing_rules.py`, `app/ai/montage.py`, `app/ai/editor_agent_prompts.py`, `app/brand_tools.py`,
  `docs/playbooks/gauntlet.md`.

## WeftCut (docs/motif-authoring.md) — MIT License

- Проект: WeftCut, https://github.com/WeftCut/WeftCut.

  > MIT License
  >
  > Copyright (c) 2026 UncleChair
  >
  > Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
  > documentation files (the "Software"), to deal in the Software without restriction, including without limitation
  > the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and
  > to permit persons to whom the Software is furnished to do so, subject to the following conditions:
  >
  > The above copyright notice and this permission notice shall be included in all copies or substantial portions
  > of the Software.
  >
  > THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO
  > THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
  > AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF
  > CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS
  > IN THE SOFTWARE.

- Что взято: правила авторства «мотивов» из `docs/motif-authoring.md` — одна цель на слой («если описание требует
  „и“ — это два слоя»), моменты свойствами `cue_<имя>_s`, лесенка сдвигом слоёв, а не задержками внутри страницы,
  без движущегося видео внутри, кадр снимает обвязка, которая владеет часами; список запрещённого (часы, таймеры,
  сеть, случайность без зерна, eval). Идея `render(t)` — также LumReels `engine/AUTHORING.md` (MIT).
- Изменения: пересказано по-русски своими словами; контракт свой (`render(t, props, vvf)` вместо
  `motif.define`/`frame`, манифест в свойствах слоя, типы number/color/string/enum/bool), код не брался.
- Где лежит: `app/code_layer.py`, `app/code_layer_runtime.js`, `frontend/src/motion/coderuntime.ts`,
  `docs/motion/code-layer.md`.

## Cinetic Studio (Leonxlnx/cinetic) — MIT License

ideas: cinetic (MIT)

- Проект: Cinetic — набор скиллов для ИИ-агента, который собирает промо-ролики кодом; автор Leonxlnx,
  https://github.com/Leonxlnx/cinetic (лицензия MIT, прочитан снимок 3f7836b6 от 20.12.2026).
- Взяты только идеи и отправные числа; код и тексты написаны заново, файлы проекта в репозиторий не копировались.
  - `scripts/tempo.py` — искать по готовому файлу места, где долго меняется малая часть кадра, и показывать самые
    слабые окна рядом с самым живым → своя проверка `pace` (`app/quality_lint_pace.py`, `lint_clip(checks: ["pace"])`,
    `python -m app.quality_lint_pace`): свои сетка, пороги и чтение кадров (`app/quality_lint_media.py`), время в
    секундах клипа, только для роликов на холсте.
  - `SKILL.md` и `references/launch.md`, `directing.md`, `type-and-vfx.md`, `tools.md`, `effects.md` — правила режиссуры
    короткого промо (слова без картинки, три начала, ритм сцены, склейки, показ интерфейса, звук, просмотр готового
    файла) → плейбук `docs/playbooks/direction.md` (`get_playbook("direction")`), пересказ по-русски с пересчётом
    кадров в секунды; правила владельца в плейбуке поставлены выше.
- Не взято: их сборка роликов на Remotion и шаблоны сцен (у нас свой движок слоёв), подбор музыки и звуков.

## reanimate (NiazMorshed2007/reanimate) — MIT License

ideas: reanimate (MIT)

- Проект: reanimate — скилл, который снимает чужую веб-анимацию по кадрам, собирает копию и меряет, совпало ли
  движение; автор Niaz Morshed, https://github.com/NiazMorshed2007/reanimate (MIT, снимок 3f7a55a2 от 20.12.2026).
- Взяты только идеи, код свой: сравнивать ролик с образцом по «кривой активности» (сколько меняется между кадрами), а
  не на глаз → `compare_pace` и `--ref` в `app/quality_lint_pace.py`; порядок «таблица движения → сборка → сравнение →
  одна правка за круг → честный остаток после пяти кругов» и таблица «признак → причина» → раздел «Если есть
  ролик-образец» в `docs/playbooks/direction.md`.
- Не взято: запись живых сайтов в браузере с виртуальными часами, трассировка WebGL и подгонка кривых разгона — у нас
  ролики, а не страницы; копии чужих сайтов из их примеров не использовались.
