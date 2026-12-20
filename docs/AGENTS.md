# Как агенту улучшать клипы Vertical Video Fabric

Сервис сам находит моменты в длинном видео и режет их в вертикальные 9:16 клипы.
Ты (Claude, Codex или человек в терминале) можешь доводить любой клип **снаружи
сервиса**: не трогая его код и базу, только через **файл клипа** и API.

Всё делается инструментом `tools/vvf.py` (только стандартная библиотека Python 3.6+).

```bash
export VVF_URL=http://localhost:8088
export VVF_TOKEN_FILE=/data/api_token.txt   # или VVF_TOKEN=<токен>
python tools/vvf.py sources
```

## Подключение по MCP (Claude Code, Codex, любой MCP-клиент)

Сервис сам является MCP-сервером: `http://<хост>:8088/mcp`, транспорт **Streamable HTTP**,
авторизация тем же токеном API (`Authorization: Bearer <токен>`; токен — `data/api_token.txt`
или `POSTING_API_TOKEN`). Через MCP доступны те же инструменты, что у встроенного
ИИ-монтажёра в редакторе: смотреть клип и его кадры, ставить титры/эмодзи/стикеры/графику,
делать наезды камеры, искать картинки и звуки, править субтитры, переходы и подрезку.

**Claude Code:**

```bash
claude mcp add --transport http vvf http://localhost:8088/mcp --header "Authorization: Bearer <токен>"
```

**Codex** (`~/.codex/config.toml`; токен в переменной окружения `VVF_TOKEN`):

```toml
[mcp_servers.vvf]
url = "http://localhost:8088/mcp"
bearer_token_env_var = "VVF_TOKEN"
```

Сервер stateless: отвечает на POST обычным JSON (GET `/mcp` → 405, SSE-потока нет) —
это допустимый режим Streamable HTTP, все клиенты с ним работают.

**Короткий `tools/list`** (`app/mcp_catalog.py`, идея kajisho5/ffmpeg-skill, MIT). По умолчанию в списке ~17
основных инструментов (`MCP_CORE_TOOLS`: найти клип, посмотреть, слои, рендер, проверки, плейбук, правила движения,
указатели монтажки, сдача в ленту, `describe_tool`) и два мета-инструмента: `find_tools(query | group)` — поиск по
остальным ~260 (без аргументов — группы), `call_tool(name, arguments)` — вызвать найденный. Вызвать по имени можно
любой инструмент, даже не из списка: клиент со старым полным списком работает как раньше. Полный список —
`/mcp?tools=all` (или заголовок `X-VVF-Tools: all`, env `MCP_TOOLS=all`, `params._meta["vvf/tools"]` у
`tools/list`); основа плюс группы или имена — `/mcp?tools=core,voice_edit,set_camera` (сессия голосового монтажа —
`core,voice_edit`). Встроенного чата и монтажёра в редакторе это не касается: у них свои группы (`app/chat_tools.py`).

**Сценарии** — MCP prompts `scenario-*` (`app/mcp_prompts.py`, с аргументами): рилс из момента стрима, проверка
перед выкладкой, мем по шаблону, объяснялка с маскотом, перемонтаж по комментариям владельца. Плейбуки — тоже prompts.

**`not_checked`.** Ответы правок, звука и рендера (`add_layers`, `update_layer`, `set_camera`, `set_music`,
`auto_mix`, `balance_sfx`, `render_status` done…) несут список «что инструмент НЕ проверял → чем проверить»
(`app/tool_honesty.py`). Это не ошибка, а то, что осталось на тебе: проверь или скажи владельцу.

### Клип и его версии

Один клип для владельца — это группа планов одного момента и одного формата (`clip_group_id`, `app/clip_groups.py`). `clip_id` инструментов и REST — по-прежнему id плана: старые вызовы работают как раньше. Вертикаль и горизонталь одного момента — разные клипы. Экран клипа: `/clips/<clip_id>`, подходит id любого плана группы; правит и откатывает он самый новый план группы. REST: `GET /api/clip-cards?source_id=N` или `?project_id=N` (один элемент на клип), `GET /api/clip-view/N`, `POST /api/clip-view/N/rollback`, `/new-version`, `/merge`, `/split`, `PUT /api/clip-view/N/meta`. Связать старые версии: `tools/group_clip_versions.py` (без `--apply` только показывает).

### Инструменты

Инструментам клипа нужен `clip_id` (его дают `list_projects` → `list_clips`).
Каждая правка через MCP делает снимок истории: владелец откатит её Ctrl+Z в редакторе.
Ошибка — это `isError: true` и список `problems`: исправь и повтори.
Аргументы сверяются со схемой (`app/tool_args.py`): лишний — ошибка с ожидаемыми именами и `did_you_mean`
(`query` → `q`, `keep` → `cuts`), нет обязательного — его имя в `missing`. Старые имена, которые инструмент понимает
(`aspect` у `set_format`), проходят. Длинные описания в `tools/list` укорочены — целиком их даёт `describe_tool(name)`.
Проект работы — `/mcp?project_id=N` (или заголовок `X-VVF-Project`): `list_clips` и `create_canvas_clip` без
`project_id` берут его. Готовый mp4 — `render_clip` → `render_status`.

**Модули.** Владелец может выключить части сервиса («Настройки → Модули», [modules.md](modules.md)):
инструменты выключенного модуля пропадают из `tools/list`, а вызов отвечает «модуль … выключен в
настройках». Что включено — `list_modules` (только чтение); переключать модули агенту нельзя —
скажи владельцу, какой модуль нужен, и не обходи выключенный другими инструментами.

| Инструмент | Что делает |
|---|---|
| `list_projects`, `list_clips(project_id или source_id)` | найти проект и клип (`project_id` — проект-серия, холсты тоже) |
| `get_performance(limit?)` | что заходит: топ и антитоп опубликованных клипов по просмотрам с признаками монтажа (хук, субтитры, музыка, звуки, вырезы, раскладка, хромакей) и сравнение «с признаком / без». Пусто и `hint` — публикаций с числами ещё нет: это нормально, монтируй по правилам ниже |
| `get_source_transcript(source_id, from_sec?, to_sec?)` | реплики всего исходника — выбрать моменты без Gemini; звук без речи (игра) — пустой список и `no_speech`. Первый раз Whisper распознаёт **фоном**: вызов ждёт ≤ ~45 с и, если не готово, отвечает `status: "running"` — «распознаю: готово N из M мин, повтори через ~K с» (`retry_after_sec`); зови тот же вызов снова, второе распознавание не запустится. Готово — `status: "done"` и реплики из кэша |
| `source_loudness(source_id, from_sec?, to_sec?, step?, top?, track?)` | громкость исходника (RMS дБ) по шагу ≥ 0.5 с в окне ≤ 10 мин, пики и громкие отрезки, медиана и порог «громко» (медиана + 6 дБ) — перестрелки и реакции без Gemini; `track` — одна дорожка записи вместо смеси (сравнить игру и микрофон) |
| `source_contact_sheet(source_id, from_sec, to_sec, step?, x?)` | **сетка** кадров ИСХОДНИКА (до 24) с временем исходника; `step` от 0.04 с — покадрово на коротком окне (подписи до сотых); `x` 0..1 — окно 9:16 с этим центром |
| `audio_map(clip_id \| source_id+source, from_sec?, to_sec?, image?)` | **карта звука**: громкость LUFS по времени, речь/тишина/громко/крик/смех?/музыка?, удары, паузы, точки склейки, советы J/L, доли, по дорожкам (см. «Звук: J/L, дорожки, автоматизация, эффекты, audio_map») |
| `set_audio_joins`, `set_audio_keys`, `set_music_duck`, `set_audio_fx` | J/L-склейки, ключи громкости музыки и исходника, ручной ducking и «тишина перед ударом», эффекты на отрезке (там же) |
| `set_source_audio(source_id, tracks?, speech_tracks?)` | звуковые дорожки записи (см. «Звуковые дорожки записи»): `tracks` — смесь для рендера `[0, 1]` или со своей громкостью `[{track, gain_db}]` (`"auto"` — замерить); `speech_tracks` — дорожка для распознавания речи (`[1]` — один микрофон) |
| `chat_activity(source_id, from_sec?, to_sec?, bucket?)`, `get_chat(source_id, from_sec, to_sec)` | чат Twitch (время исходника): всплески по минутам/окнам и сами сообщения (см. «Чат Twitch») |
| `game_events(source_id, kinds?, from_sec?, to_sec?, min_score?, refresh?)` | **события геймплея** записи игры (пока Apex Legends, русский клиент): `knock` (плашка «НОКАУТ … +150»; помощь — score ниже), `kill` (игрок добил — лента убийств), `death` (игрок сбит / смотрит за отрядом), `squad_wipe`, `win`, `level_up`/`max_level`, `shot_burst` (очередь выстрелов, звук игры), `reaction` (громкий голос в микрофон, дорожка 1), `ult` (засвет кадра) — `[{t, kind, score, detail}]` в секундах исходника и бои `fights [{start, end, score}]`. Мем-монтаж: бой — `fights`, мем-реакция — на `knock`/`kill`/`death`/`reaction`. Первый вызов сканирует запись фоном (~6 с на минуту 1440p120): `status: "running"` — повтори через `retry_after_sec`; потом кэш. REST `POST/GET /api/sources/{id}/game-events`. Точность по видам — `app/game_events.py` (докстринг) |
| `get_shots(source_id, from_sec?, to_sec?)` | склейки планов исходника — куда ставить жёсткую смену кадра (`cut: true`) |
| `auto_focus(clip_id, piece?, use_vlm?, first_person?)` | кадрирование 9:16 само: говорящий по планам (Gemini смотрит кадр каждого плана; `use_vlm: false` — только лица/движение), смена на склейках; длинный план с диалогом — по репликам субтитров, плавный поворот к ответившему (`turns` в ответе). Игра от первого лица — окно неподвижно на прицеле (см. «Кадр и интерфейс игры») |
| `set_focus(clip_id, piece, points[{t, x, cut?}])` | кадрирование 9:16 куска: центр окна `x(t)` (t — секунды от начала куска или `source_t` — секунды исходника прямо из `get_shots`; x 0..1 — доля ширины исходника; `cut: true` — жёсткий переход на смене плана). Без cut окно плавно ведётся; одна точка — неподвижный кадр; `[]` — по центру. Заменяет трек куска целиком |
| `set_piece_fit(clip_id, piece, w, bg?)` | кусок **шире окна 9:16**: в кадре доля `w` ширины исходника (0.35..1; 1 — весь кадр), сверху и снизу фон `bg` (`blur` — размытый тот же кадр; анимированный — имя стиля `aurora`/`grid`/`bokeh`/`waves` или объект фона, см. «Фоны»; `black`/`#rrggbb` — только если владелец просил); центр — тот же `focus`. `w: null` — обычный кадр. Раскладка клипа на этот кусок не действует |
| `create_clip(source_id, title, pieces, version_of?)` | новый клип из таймкодов исходника. Новая версия уже существующего клипа: `version_of` = его `clip_id`, тогда в списках останется одна карточка. Без него план с номером версии в названии («Мура v4: …») сам находит свой клип по названию, началу и формату |
| `build_app_promo(clip_id, spec, dry_run?)` | **заготовка промо приложения** на холсте одним вызовом: хук, сцены с телефоном по долям трека, наезды на кнопки, окно кульминации, финал с CTA, звуки и музыка; повторный вызов заменяет только слои «promo: …» (см. «Промо приложения») |
| `create_canvas_clip(duration, background?, title?)` | **пустой холст**: клип без исходного видео (5–180 с), весь кадр — анимированный фон (`aurora`/`grid`/`bokeh`/`waves`/`gradient`/`solid` или объект фона, см. «Фоны»); дальше слои, музыка, звуки и рендер как у клипа (см. «Пустой холст») |
| `listen(clip_id, from_sec?, to_sec?, before_cuts?)` | что реально звучит в готовом клипе (с вырезами и наплывами переходов); время — шкала `final`, с `before_cuts: true` — `clip`; по умолчанию последние 6 с; распознаёт дорожку речи (`speech_tracks`); речи нет — `words: []`, пометка и громкость отрезка `level`; заглушённое `mute` молчит, как в рендере. Для **концовок и вырезов** (договорена ли развязка, не торчит ли слово) — не для исправления распознавания: это тот же Whisper, он повторит те же ошибки |
| `find_noises(clip_id, threshold_db?)` | громкие места без речи — вшитые эффекты старого монтажа, шум, в игре — выстрелы (слитые отрезки, шкала `clip` — годятся прямо в `mute_audio`/`set_source_gain`; порог по умолчанию — медиана клипа без речи + 6 дБ; речь вычитается по субтитрам, без них — по своей дорожке речи) |
| `set_subtitle_words(clip_id, words)` | слова субтитров целиком: текст, время (шкала `clip` — ровно как в get_clip) и голос `s`/`speaker` (A/B/C/D: второй голос, TTS-донат — без Gemini) каждого слова; `[]` — убрать субтитры. Строки собираются сами: новая строка на конце предложения (`. ! ? …`), паузе > 0.6 с, смене голоса и после 7 слов; «какой» «-то» склеивается в «какой-то»; подсветка слов остаётся на тех же словах; `emph` у слова — эмфаза (1 pop, 2 shake) |
| `emphasize_words(clip_id, indices?, words?, at?, style?, auto?, pick?, clear?)` | **эмфаза ключевого слова** субтитров — крупнее и «выпрыгивает» (не только цветом): `indices` — номера слов (порядок слов get_clip), `words` — тексты (первое вхождение), `at` — `[{line, word}]` или `[{text, nth}]`; `style`: `pop` (×1.25 и прыжок, по умолчанию), `shake` (×1.45, прыжок и встряска), `off` — снять. `auto: true` — по ключевому слову на строку само (число, слово с «!», иначе самое длинное не служебное; `pick: "gemini"` — выбирает Gemini, не вышло — та же эвристика), строки с эмфазой не трогает; `clear: true` — снять все. Метка — у слова (`subtitles.words[i].emph`), едет с ним через вырезы и правку строк; `get_clip.subtitles.lines[i].emph` — `{номер слова в строке: уровень}`. Слой `captions`: кегль `emphScale` (1..2, 1.25), цвет `emphColor` (нет — активный цвет стиля); прожигаемые субтитры — `scx/scy` на всю страницу и прыжок `	` (без встряски). Редактор: «✨ Ключевые» и клик по слову под строкой |
| `translate_subtitles(clip_id, mode?, translations?, retranslate?, force?)` | иноязычный клип → **русские** субтитры (только на русский): перевод по фразам Gemini (бесплатно) или твой `translations` (строка на строку субтитров), время фраз оригинала; `mode`: `ru` / `both` (оригинал вторым слоем `captions` `speakers: ["orig"]` и строкой `Original` в прожигаемых) / `off` (вернуть оригинал). См. `docs/guides/translation-dubbing.md` |
| `dub_clip(clip_id, provider?, voice?, style?, confirm?, budget_rub?, stretch?, remove?)` | русская озвучка перевода. `provider: "gemini"` — **БЕСПЛАТНО** (Gemini TTS по ключу сервиса, синтез сразу, `confirm` не нужен; `voice` — голос Gemini: Kore, Puck, Charon, Zephyr… всего 30; `style` не передаётся — Gemini зачитывает его вслух). `provider: "polza"` (по умолчанию) — **ПЛАТНО**: без `confirm` — только оценка ₽ (бесплатно); `confirm: true` — только по «да» владельца на эту сумму, при `DUBBING_ENABLED=1` и оценке ≤ `budget_rub` (200 ₽). `provider: "none"` — бесплатный сухой прогон тоном. Слои `audio` `dub_ru_N` с `duck`, `overflow_phrases` — что не влезло в окно |
| `tts_preview(provider?, voice?, text?, model?, confirm?)` | проба голоса: фраза до 1000 знаков (длиннее — отказ, текст не режется) → mp3 в библиотеке, в ответе `url` и `asset_id` — дай владельцу послушать перед выбором голоса. Пол и тембр 30 голосов — в описании инструмента. `style` не передаётся: Gemini зачитывает указание вслух. `provider: "gemini"` (по умолчанию) — бесплатно; `polza` — платно, без `confirm` только оценка. Та же фраза тем же голосом — тот же файл. REST: `POST /api/tts/preview`, голоса — `GET /api/tts/voices` |
| `add_voiceover(clip_id, lines [{text, say?, start?, pause_after?}], voice?, provider?, replace?, subtitles?, tail_sec?)` | **озвучка клипа или холста своим текстом**: синтез по фразе (без style), Whisper сверяет фразу с текстом, слои `vo_N` (`role: voice`, `mode: track`, `end` = длина файла) подряд, холст удлиняется под голос, субтитры — текст на времени настоящих слов, в ответе таблица фраз и вердикт `check_voiceover`. Голос — `voice` или рассказчик проекта (бриф `narrator_voice`). Платный provider — оценка, синтез по `confirm`. Разметка в `text`/`say`: `[пауза 0.5]`, `[медленно]…[/медленно]`, `+слово`, `зам+ок`, `[шёпотом]` (docs/voice/markup.md). `takes: 3` — три дубля на фразу, лучший сам (брак звука → WER → темп) |
| `check_voiceover(clip_id, asr?, levels?, pace_wpm?)` | анализатор озвучки: услышано ≠ написано (лишнее в начале — зачитанный style, нет хвоста, WER), слой короче файла, тишина > 1.2 с и молчащий конец, голос над музыкой ≥ 10–12 дБ, голос учтён как эффект, субтитры мимо голоса, темп реплик против 140–160 сл/мин («реплика 7: 190 сл/мин → разбей»), что движок не понял из разметки; у каждой находки `fix` и `fix_call`. То же — `lint_clip` check `voice` и отчёт рендера (`render_status.voice`) |
| `voice_takes(clip_id, layer, use?)` | дубли реплики `vo_N` (после `add_voiceover takes`): список с url, темпом и WER; `use: N` — поставить другой дубль |
| `check_voice_sample(asset_id)` / `widen_voice_sample(asset_id, widen?, tempo?)` | образец голоса для клона: разброс высоты в полутонах (< 2 — плоский); вариант с шире мелодией и на 7 % медленнее — новым файлом, оригинал не тронут, выбирает владелец |
| `get_clip(clip_id)` | куски (`start_sec`/`end_sec` — время исходника, как в trim_piece и create_clip; `clip_start`/`clip_end` — шкала clip; у каждого — `focus`, `fit` и рамка героя `subject_box`), `framing.window_w` — доля ширины исходника в окне 9:16, настройки и каким пресетом отрендерится (`render.effective_preset`), слои, камера, вставки, вырезы, тишина и громкость исходника, субтитры со временем слов (шкала clip; 4-й элемент слова — голос), места для текста (`positions`: хук с `y_by_lines` и под полосой вебки в split), звуковые дорожки исходника (`source.audio`), `time_scales`, предупреждения |
| `get_transcript(clip_id, from_sec?, to_sec?)` | реплики исходника (время исходника) — для подрезки |
| `view_frame(clip_id, t, with_layers?, final?, subtitles?)` | **картинка** кадра готового вида (слои + камера + субтитры клипа, если включены — тот же ASS, что прожжёт рендер: видно наезд на HUD игры; `subtitles: false` — без них); `t` — шкала clip, с `final: true` — секунды готового ролика |
| `export_timeline_package(clip_id, pieces?)` | **пакет для Premiere и DaVinci Resolve без рендера**: zip с FCP7 `.xml` и `.otio` (дорожки на готовом таймлайне: куски после вырезов, мемы, вставки, текст PNG, звуки, музыка, ключи кропа и наездов), `.srt` субтитров и текста слоёв, файлы отдельно, README на русском: что доехало, что нет, как открыть, `relink.py`. Запись в архив не кладётся; `pieces: true` — куски 720p (дольше). Ответ: `url`, размер, состав, замечания |
| `contact_sheet(clip_id, n?, times?, before_cuts?, subtitles?)` | **сетка** из n кадров по всему клипу — ритм графики и перегруз видно сразу (`vvf.py contact`); `times` — секунды ГОТОВОГО ролика (`final`, как подписи), с `before_cuts: true` — шкала clip, как у слоёв; субтитры клипа — как у `view_frame` |
| `register_voice(clip_id, name, speaker? \| start/end, source_id?, kind?)` · `identify_voices(clip_id, labels?, reassign?)` · `list_voices(clip_id)` · `delete_voice(clip_id, voice_id)` | банк голосов канала: пары «голос → человек». Имена буквам — только при уверенном совпадении, остальное в `unsure`; реплика гостя в готовых субтитрах идёт как «Глеб: …»; `conflicts` — реплики, звучащие как другой человек (`docs/guides/subtitles.md`) |
| `snap_subtitles_to_speech(clip_id)` | начала строк — на настоящий голос (находки `sub_sync` в `lint_clip`); текст не меняется, потерянные фразы и строки без голоса — в `rest` |
| `render_clip(clip_id)`, `render_status(render_id, wait_sec?)` | **рендер клипа в mp4** заданием — тот же, что кнопка «Рендер», `POST /api/clip-plans/{id}/render` и `vvf.py render`: настройки клипа, очередь тяжёлых задач (одно за раз), QC. `render_clip` отвечает сразу (`render_id`, `status` queued/rendering; клип уже рендерится — то же задание), `render_status` — `done` с `render_clip_id`, `video_url`, `qc` или `failed` с `error`; `wait_sec` (до 50) — подождать в вызове. Цена — CPU сервиса (`_meta["vvf/cost"]` в tools/list). Задания живут до перезапуска сервиса |
| `lint_clip(clip_id, checks?, platforms?, media?)` | **проверка перед сдачей** (только предупреждения, ничего не меняет): `ui_zones` — текст/субтитры/плашка/стикеры под кнопками и в подписи TikTok/Reels/Shorts, `reading` — титры и субтитры успевают прочитать, `flashes` — вспышки рендера > 3/с, `freezes` — застывшие куски рендера ≥ 0.6 с, `loop` — стык конца с началом, `fragments` — обрывки после вырезов; перед сдачей: `frame0` (кадр 0 — обложка: пустой, чёрный, только логотип, крючок ещё не вошёл), `dead` (> 3 с без перемены), `hold` (после последнего входа держать кадр 1–1.5 с), `outro` (концовка ≤ 1.4 с и ≤ 25 %), `subject` (главный объект графики ≥ 1/3 высоты), `slide_chrome` («02/05», прогресс, угловые подписи, печать-украшение), `zero_scale` (рост из нуля), `entrances` (вход слов дважды), `assertions` (проверки клипа: «X появился к 2.0», «A раньше B», «X не выходит за кадр», «сцена не стоит»; `save_assertions` — запомнить), `direction` (одно основное направление на ролик: хлыст или заливка на стыке против движения камеры или слоя рядом — P1, смена направления на склейке без `reason` — P2). У находки `priority` P0/P1/P2 и `line` «P · t=… · где · что не так → что поменять» — владельцу строками. Склейки глазами — `contact_sheet(mode: "cuts")`, телефон — `contact_sheet(mode: "phone")`. Зови перед `submit_for_approval` — см. «Проверка перед сдачей (`lint_clip`)» |
| `check_render(clip_id, holds?, platforms?, tiles?)` | **проверка готового файла** по пикселям и звуку: ✗ брак / ! / ✓ с числами и секундой — застывшее ≥ 0.6 с и > 3 одинаковых кадров подряд, вспышка в 1 кадр, чёрные кадры, концовка 0.6–1.4 с и последний план ≤ 25 %, крючок в первые 3 с, LUFS (−14) и true peak ≤ −1 dBTP, скачки громкости, требования TikTok/Shorts/Reels, лист кадров с зонами интерфейса и лица под ними; `not_checked` — чего не видела. То же — вкладка «Проверка» редактора |
| `gauntlet_log(clip_id, items?, verdict?)` | круги **независимого проверяющего** (пишет свежий сабагент, не монтажёр): без `items` — таблица (круг, пункт, P0/P1/P2, fixed/partial/not_fixed, регрессии), с `items` — дописать круг; ≤ 3 кругов — `get_playbook("gauntlet")` |
| `suggest_cuts`, `apply_cuts` | найти и вырезать паузы/слова-паразиты (длинные паузы помечены `risky` — не режь вслепую); шкала clip, `cuts` из suggest_cuts можно передать в apply_cuts как есть (`piece` — чей вырез в зоне наплыва). Обрывок — кусок между разрывами короче 2.5 с или без трёх слов: suggest_cuts такой вырез не рекомендует, apply_cuts пишет его в `warnings`, `min_island_sec` — порог, `merge_short_islands: true` — вырезать обрывки сразу |
| `voice_trim` | почистить живую запись голоса по словам субтитров и (если есть) сценарию `script`: паразиты («э», «ну», «как бы», «типа», «короче»), фальстарты (первый дубль фразы, «мага… магазин», заикание; со сценарием — дубли и вставки не из текста, длинные — `risky`), паузы длиннее `max_pause` ужимаются; без `apply` — предпросмотр `items` (что уйдёт и почему), `apply: true` — вырезы клипа (вместе с прежними, Ctrl+Z), стыки сглажены `fade_ms` (40 мс); шкала clip |
| `auto_edit(clip_id, style?)` | автомонтаж без ИИ: хук, субтитры с эмодзи, наезды и удары по речи — основа для правки |
| `compose_cover(clip_id, t, title, style?, final?)` | обложка: кадр (t — шкала clip, `final: true` — готовый ролик) + крупный заголовок, включается сразу |
| `generate_covers(clip_id, count?, texts?, styles?, render_id?)` | **варианты обложки готового рендера** (1–6, по умолчанию 3): сильные кадры (лицо, резкость, цвет), хук 2–5 слов в треть без лиц, стиль бренда; 9:16 — 1080×1920, 16:9 — 1280×720. Ответ — картинка вариантов и их id; см. [`guides/covers.md`](guides/covers.md) |
| `create_cover_doc(clip_id, template?, text?, render_id?)`, `update_cover_doc(clip_id, doc_id, changes?, add?, remove?, order?, bg?, frame?)`, `render_cover_doc(clip_id, doc_id, apply?, burn?)`, `share_cover_doc(clip_id, doc_id, perm?, days?, revoke?)` | **обложка, собранная слоями, без ИИ** (`docs/guides/covers.md`): шаблон раскладки, кадр ролика, аватар, текст и фигуры; готовая картинка и ссылка `/c/<токен>` на правку без входа, только к этому документу |
| `list_covers(clip_id, sheet?)`, `choose_cover(clip_id, cover_id, burn?)` | варианты и выбор: обложка клипа (превью, карточка одобрения, миниатюра YouTube 16:9); `burn` (да) — ещё и в настройки клипа, следующий рендер вошьёт первым кадром |
| `make_compilation(clip_ids, title?)` | новый клип «ТОП-N» из нескольких клипов проекта |
| `add_layers`, `update_layer`, `remove_layers`, `clear_layers` | моушн-слои (проверка `app/motion.py`) |
| `track_layer(layer_id, target, preset?, offset?, follow?, smooth?)`, `untrack_layer(layer_id)` | **слой следует за лицом / объектом / точкой** — ключи x/y(/scale) на всё время слоя, ответ — лист 2–3 кадров проверки; см. «Трекинг: слой за целью» |
| `set_camera(keys, motionBlur?)` | все ключи камеры разом (наезды); `zoom` 1..4 — камера только приближает, «отъехать» (zoom < 1) нельзя — шире окна делает `set_piece_fit`; `motionBlur` 0..1 у ключа (или верхним полем — всем) — смаз whip/панча, см. «Motion blur» |
| `camera_preset(preset, start, duration?, intensity?, layer_id?, motionBlur?)` | **3D-движение одной командой**: `parallax_push`, `orbit`, `dolly_zoom`, `tilt_reveal`, `float`, `card_flip` (переворот слоя `layer_id`) — см. «3D: глубина и камера» |
| `flow_transition(kind, at, duration?, from?, to?, target?, match?, …)` | **Перетекающий переход между сценами** моушн-клипа/холста вместо склейки: `reveal_from` (круг из элемента A раскрывает B), `zoom_through` (камера пролетает сквозь кнопку A, B внутри неё), `shared_element` (общий элемент едет и меняет форму из A в B), `push_slide` (A и B одной лентой встык). Группы — `from`/`to` или по времени; A доживают до конца перехода, B начинаются с его начала. Слой `transition`, см. docs/motion/spec.md «Перетекающие переходы» |
| `add_glitch(at, duration?, style?, intensity?, sfx?, sfx_volume?, over_layers?)` | **глитч на отрезке** основы (не переход): `rgb_split`, `tear`, `vhs`, `datamosh_lite`, `pixel_sort_lite`; сила рывками, по умолчанию под слоями (титры чистые); `sfx: true` — запись из пака под стиль (удар-переход, скретч, бас-дроп, вжух) — см. «Моушн-эффекты» |
| `add_physics(text \| images \| shape, spawn?, walls?, at \| at_word, …)` | **физика** одним слоем (matter.js, мир считается заранее — превью = рендер): буквы падают и ложатся (`drop`), стикеры сыплются (`rain`) или разлетаются из точки (`burst`), тарелка на невидимом столе сбивается толчком (`shape: plate`, `knock`); в раскладке «полоса» стенки — по полосе видео, без неё пол на 80% высоты; `impulse`, `platforms`, `gravity`, `restitution`, `friction`, ≤150 тел — см. docs/motion/spec.md «Физика» |
| `set_motion_blur(value \| reset)` | **motion blur клипа** (`render.motion_blur`, затвор 0..1; 0.5 — «180°»): быстрые слои, whip камеры и whip-переход смазаны по пути, стоящий кадр не меняется; у слоя своё — `update_layer` `motionBlur` — см. «Motion blur» |
| `get_motion_reference` | шпаргалка по слоям |
| `get_scene_reference(example?)`, `preview_scene_frame(scene \| layer_id, t, w?, h?)` | 3D/2D-сцены кодом (слой `scene`): схема и примеры; кадр(ы) сцены тем же компоновщиком с проверкой — см. «3D-сцены кодом» |
| `list_fonts(category?, q?)`, `search_emoji(q)`, `list_packs`, `search_pack(pack, q)` | шрифты (каталог OFL с кириллицей, app/font_catalog.json: категории meme/serif/handwritten/pixel/mono…), эмодзи, паки стикеров/звуков/мемов |
| `upload_font(data_base64, filename, family?, weight?, style?)` | **свой шрифт** (фирменный шрифт бренда): TTF/OTF/WOFF2 до 20 МБ → `data/fonts` (реестр `data/fonts/fonts.json`, не vendor), сразу в `list_fonts` (`user: true`), превью (`@font-face` через `/api/motion/fonts`) и рендере (`--user-fonts-dir`). Файл проверяется (сигнатура, таблицы, `cmap` — `cyrillic`); лицензия — на совести загружающего. Вариативный (ось `wght`) — один файл, `weights` из диапазона: статических начертаний не делаем (fontTools нет в зависимостях), вес ставится на лету — браузер по `font-weight`, компоновщик `fontVariationSettings`. Человек — кнопка «＋ Свой шрифт» в стиле текста или `POST /api/motion/fonts` (multipart `file`, `family?`); удалить — `DELETE /api/motion/fonts/{file}` |
| `list_assets(q?, clip_id?, project_id?)` | «Файлы для монтажа» владельца (asset_id): только общие и файлы проекта клипа, см. «Общие файлы и файлы проекта» |
| `search_web_images(query, free_only)`, `add_image_from_url(url)`, `generate_image(prompt)` | найти/скачать/нарисовать картинку → asset_id |
| `make_paper_asset(kind, asset_id?, preset?/topic?, seed?, text?, shape?, color?, stages?, params?)`, `paper_presets(topic?)` | **бумажный коллаж кодом** (app/paper, без ИИ и сети): вырезка с белой каймой 3–6 px и тенью без ореола (рез ножницами не заходит в объект), рваный обрывок с каймой волокон, бумага cream/kraft/newsprint, малярная лента, штамп, растр, «старое фото», газетная колонка; `stages` — «рисуется по шагам» APNG (слой `image` проигрывает и держит последний кадр) → asset_id и готовый слой `layer`. Один `color` на ролик; пресеты с граблями «проблема → исправление» и подбор по теме — `paper_presets`, стиль — `get_style vox-collage` |
| `upload_image(data_base64, filename, label?)` | своя картинка (скриншот сайта, сделанный у себя) → asset_id; GIF/APNG — ответ `animation` (кадры, fps, альфа): слой `image` играет её по кругу |
| `add_pngtuber(idle_asset, talk_asset, shout_asset?, track?, x?, y?, w?, start?, end?, threshold_db?, hold?, attack?, shout_db?, bounce?, flipX?, pixelated?, voice_asset?, id?, allow_multiple?)` | **PNGtuber**: аватар, который «говорит», когда звучит голос дорожки `track` (0 — игра, 1 — микрофон; `"speech"` — `speech_tracks`) — см. «PNGtuber» ниже; ответ `voice_check` — доля клипа с открытым ртом и выбранный порог. Один аватар на клип: повторный вызов заменяет прежний (второй — `allow_multiple: true`) |
| `upload_video(data_base64, filename, label?)` | своё видео (запись экрана приложения, .mp4/.webm/.mov, до 40 МБ) → asset_id для слоя `video`; больше — `vvf.py asset rec.mp4` или `POST /api/montage-assets` (до 300 МБ) |
| `add_video_from_source(source_id, start?, end?, label?, audio?)` | кусок исходника сервиса (запись, загруженная проектом через `vvf.py upload`) → видео в библиотеку (до 180 с, со звуком; `audio: false` — немое) → asset_id для слоя `video` (звук играет только с `props.audio: true`) |
| `add_video_from_url(url, start, end, label?)` | **отрезок ролика по ссылке владельца** (YouTube и всё, что умеет yt-dlp): скачивается только `start..end` (≤ 180 с, ≤ 1080p) тем же yt-dlp и прокси сервиса, что источники → видео со звуком в библиотеку → asset_id для слоя `video`. REST `POST /api/montage-assets/video-from-url {"url", "start", "end", "label"?}`, CLI `vvf.py asset-url URL --start 61 --end 79.5` |
| `auto_crop_layer(layer_id, aspect?, mode?, use_vlm?)` | **автофокус video-слоя**, чей файл шире окна (кусок ролика 4:3/16:9 во весь кадр): окно `props.crop` пропорции `aspect` (`"9:16"`; нет — как у нынешнего `crop`) и ключи `cropX` (`cropY` у высокого видео) по планам — склейки (как `auto_focus` + ffmpeg-детектор сцен) ключом со `ease: "step"` ровно на склейке, внутри плана окно плавно ведёт лицо/главный объект (`mode: "shot"` — одна рамка на план); Gemini по кадру на план — как у `auto_focus` (`use_vlm: false` — только CV). Учитывает `from`/`speed`/`loop`/`hold`, не больше 200 точек |
| `list_subtitle_styles`, `set_subtitles`, `edit_subtitle_lines` | субтитры: вкл/стиль/высота, правка текста строк |
| `set_transition(type?, duration?, …, fit_speech?)` | переход между кусками; виды кадрами: `whippan` (хлыст, `direction` left/right/up/down), `colorfill` (заливка цветом бренда), `blurswap`, `dipblack` (3 кадра в чёрный), `zoomblur`; `join` — переход только одного стыка (`type: inherit` — снять, `reason` — смена направления нарочно); наплыв на речь — `warnings` (какие слова уйдут под переход и как поправить), `fit_speech: true` — сам укоротит |
| `trim_piece(index, start_sec?, end_sec?)`, `add_insert`, `remove_insert` | подрезка куска (время исходника), вставки-мемы |
| `search_video_memes(query, tag?, max_sec?)`, `place_video_meme(meme_id, at, mode?, game_audio?)`, `describe_video_meme` | **видеомемы**: реакция по смыслу → врезка во весь кадр со своим звуком (звук клипа выключен) или окошко; только одобренные владельцем — см. «Видеомемы» ниже |
| `meme_edit(source_ids \| source_id \| channel_project_id, music_track_id?, target_sec?, vertical_sec?, formats?, dry_run?)` / `meme_edit(job_id)` | **мем-эдит игры фоном**: лучшие бои записей целиком, видеомем после реплики игрока (эхо его слова — первым), всё в долю музыки, переходы со звуком, одна подложка; итог — готовые ролики клипами (горизонталь до 5 мин + вертикаль «лучшее» 60–90 с) — см. «Мем-эдит» ниже и плейбук `meme-edit` |
| `plan_tiktok_parts(max_song_sec?, min_part_sec?, parts?, events?, beats? \| bpm?, first_beat?, first_downbeat?, source?, song_start?, song_end?, song_offset?)` | **план частей длинного клипа для TikTok, ничего не меняет** (TikTok глушит > 60 с одной песни): каждая часть — один непрерывный кусок песни ≤ 58 с, стыки на долях (начало фразы > сильная доля > доля; перед боем — плюс) и никогда посреди боя (`events` или бои `game_events` записи), повтор трека — обязательный стык; частей — наименьшее число (или `parts`), длины близкие. Сетка — как у `snap_to_beats`. Ответ — `parts [{label «часть N/M», start, end, song {track_start, track_end, sec}, cut, end_text «Часть N+1 → в профиле», layers, caption_suffix « · N/M»}]` в секундах готового ролика (`layers` — от начала части). Код — `app/tiktok_parts.py`; плейбук `frag-movie`, шаг 8 |
| `set_segment_speed(piece, speed?, reverse?, audio?)` | **скорость и реверс куска основы** (`render.speed`, по id куска — едет с ним): `speed` 0.25..4 (0.5 — слоу-мо, 1.5/2 — быстрее, 1 — как есть), `reverse: true` — задом наперёд (кусок ≤ 10 с исходника). Кусок на шкале clip — `(end_sec − start_sec)/speed` (`get_clip.pieces[].length`, `speed`, `reverse`): слои, камера, вставки, вырезы после него сдвигаются сами, субтитры куска растягиваются ровно в `1/speed` (у реверса — скрыты: речь задом не читается). `audio`: `tempo` (по умолчанию у скорости — речь без смены тона), `pitch` (как плёнка), `mute` (по умолчанию у реверса), `reverse` (звук задом, только с реверсом). `focus` куска — по-прежнему секунды ИСХОДНИКА от начала куска. J/L на стыке с развёрнутым куском не работают. Повтор килла в слоу-мо — второй кусок того же момента со `speed: 0.5`; плавного ramp нет — разрежь кусок. В редакторе — группа «Скорость куска» (REST `POST /api/clip-plans/{id}/segment-speed`) |
| `set_piece_color(piece, exposure?, contrast?, saturation?, temperature?, tint?, reset?)` | **цветокоррекция куска основы** (`render.color_fix`, по id куска — едет с ним): `exposure` −2..2 (ступени EV, +1 — вдвое светлее), `contrast` 0.5..1.5, `saturation` 0..2 (0 — ч/б), `temperature` −1..1 (+ теплее, − холоднее), `tint` −1..1 (+ пурпурнее, − зеленее). Не переданное поле остаётся, `reset: true` — снять. Рендер: `lutyuv` + `eq` на кадре куска до лука пресета (куски с поправкой идут путём частей); с хромакеем источника не применяется. `get_clip.pieces[].color_fix`. В редакторе — группа «Цвет куска» (REST `POST /api/clip-plans/{id}/piece-color`) |
| `match_piece_colors(reference?, pieces?, strength?)` | **авто-подгонка цвета кусков**: ffmpeg `signalstats` по 5 кадрам каждого куска (без чёрных полос `content_crop`) — средняя яркость, U/V, насыщенность; кускам `pieces` (нет — всем, кроме образца) ставится `exposure`/`saturation`/`temperature`/`tint` (контраст куска остаётся), чтобы средние совпали с куском-образцом `reference` (нет — самый длинный; его своя поправка учитывается). `strength` 0..1 — доля пути. Ответ: замеры до/после, `luma_gap_before/after`; «упёрлось в предел» (±1.5 EV, насыщенность 0.4..1.8) — сцены слишком разные. Редактор: «🎨 Подогнать остальные к этому» (REST `POST …/piece-color/match`) |
| `snap_to_beats(targets?, grid?, tolerance?, source?, bpm?, first_beat?, first_downbeat?, beats?, layer_ids?, dry_run?)` | **к долям одной командой**: `targets` — `layers` (начала слоёв, длина та же; по умолчанию), `keys` (ключи слоёв), `camera` (ключи камеры), `joins` (склейки кусков — подрезкой конца куска, всё после стыка едет за ним; стык наплыва — его середина) или `all`. `grid`: `beat`, `downbeat` (сильная, раз в такт), `half` (восьмые). `tolerance` 0.15 с (до 0.5) — дальше от доли не трогает. Сетка: музыка `set_music` (`audio_map.music_beats`, шкала final — вырезы учтены), без неё — доли звука клипа (`source: "audio"`, шкала clip), или своя `bpm` + `first_beat` (+ `first_downbeat`) / `beats` (секунды готового ролика). Субтитры, чат, PNGtuber, запертые слои и слои с 0 с не двигаются; `layer_ids` — только эти. Ответ — `changes` (`from`/`to` в шкале сетки), `dry_run` — только показать. Редактор: «♪ К долям» в шапке таймлайна (REST `POST /api/clip-plans/{id}/snap-beats`) |
| `mute_audio(ranges)` | заглушить звук исходника на отрезках (шкала clip), картинка остаётся (вшитые эффекты, шум); заменяет ручные отрезки, отрезки мата (`by: "censor"`) не трогает |
| `censor_profanity(verify?, max_rounds?, levels?, soft?, skip?, clear?, track?, style?, verify_again?)` | **мат одной командой**: глушение серединой слова (`style`: тишина, писк, шум…) + «б****» в субтитрах, с `verify` — проверка Whisper по рендеру (см. «Мат: глушение серединой слова»). Весь мат уже заглушён — повтор без параметров отвечает `status: already` («уже применено», без рендера); `verify_again: true` — проверить заново. Слово под цензурой в субтитрах всегда со звёздочками, кто бы ни переписал субтитры (разбор голосов, `generate_subtitles`), и не подсвечивается (`highlightWords`/эмфаза на нём не действуют) |
| `set_source_gain(ranges)` | громкость звука исходника на отрезках `[{start, end, gain_db}]` (шкала clip): поднять тихий кусок, приглушить громкий; в редакторе — группа «Громкость исходника» |
| `add_music_from_url(url, label?)` | трек фона по ссылке владельца (YouTube и т.п.) |
| `add_sound_from_url(url, label?, start?)` | звуковой эффект по ссылке владельца (страница freesound.org или видео), до 6 с → asset_id для слоя `audio` |
| `list_music`, `set_music(on, track_id, start_sec?)` | фоновая музыка (пак CC0 + загруженная владельцем), громкость сама под голос; `start_sec` — с какой секунды трека играть на 0 с клипа (в настройках клипа `music_start_sec`); у трека `energy_start_sec` / `drop_sec` / `bpm` — где кончается тихое вступление, самый сильный подъём, темп |
| `freeze_frame(at, duration?, audio?, layers?)` | стоп-кадр посреди ролика (`render.freezes`): кадр в `at` (шкала final — готовый ролик без стоп-кадров, как contact_sheet/listen) стоит `duration` 0.2–2.0 с (1 по умолчанию). `audio: "silence"` (по умолчанию) — вставка: звук исходника молчит, музыка играет, ролик длиннее, субтитры/слои/звуки/вставки/тишина после `at` сдвигаются сами; `"continue"` — звук идёт дальше, картинка продолжится с `at+duration`, длина та же. `layers: "freeze"` (по умолчанию) — слои, камера, анимированные субтитры стоят с кадром; `"continue"` — анимируются дальше. Тот же `at` — заменить, `remove: true` + `at` — снять один, `reset: true` — все. Проверка — `view_frame(t, final: true)`: при стоп-кадрах `t` — готовый ролик СО стоп-кадрами (`finished_with_freezes` в ответе) |
| `set_end_hold(sec)` | стоп-кадр в конце готового ролика на клип: `sec` 0..1.5 (`render.end_hold_sec`); мему — `0` (обрывается на последнем кадре); `reset: true` — как у сервиса (RENDER_END_HOLD_SEC). Разово для одного рендера — `POST /api/clip-plans/{id}/render {"end_hold_sec": 0}` или `vvf.py render 812 --end-hold 0` |
| `set_format(format, layers_format?)` | формат вывода **любого** клипа: `"9:16"` (как всегда), `"1:1"` (1080×1080), `"4:5"` (1080×1350), `"16:9"` (1920×1080) — из того же монтажа: видео кадрируется само, слои переносятся сами (см. «Форматы вывода»). `set_aspect(aspect)` — старое имя |
| `set_chroma_key(on, color?, similarity?, blend?, despill?)`, `set_backdrop(kind?, colors?, speed?, intensity?)` | персонаж на зелёнке: вырез и **анимированный** фон за ним (см. «Фоны»; слои за персонажем — `behind: true`) |
| `set_layout(mode?, cam?, ratio?, cam_pos?, pip?, …, game_x?, piece?)` | раскладка кадра: single, split (вебка полосой + игра), pip_cam, meme (`bg` — фон под видео, объект фона или имя стиля, см. «Фоны»), **avatar_full** — только аватар/вебка стримера на весь кадр (см. «Стрим: только аватар»); `game_x` — центр окна игры (см. «Стрим: раскладка split») |
| `detect_avatar(save?, refresh?)` | где аватар стримера (VTuber/PNGtuber-модель или вебка) на кусках клипа — Gemini по целым кадрам исходника, люди внутри роликов/игры/браузера на экране — не аватар; `cam` в долях исходника для `set_layout avatar_full`; `save` — в facecam источника |
| `list_brands`, `apply_brand(clip_id, brand_id)` | бренд заказчика: субтитры и хук в его цветах, логотип, призыв в конце, музыка, фон (см. «Бренд») |
| `set_end_screen(template \| svg_asset_id, text?, handle?, platform?, duration?, blur?, …, remove?)`, `svg_to_webm(svg \| asset_id, duration?)` | **концовка-баннер**: хвост ролика уходит в размытие, поверх — анимированный баннер «стримлю с 8 утра — заходи» (см. «Концовка-баннер»); SVG с анимацией → webm с альфой в библиотеку |

Полный список с JSON Schema параметров: `GET /api/agent/tools`.

### Общие файлы и файлы проекта

`montage_assets.project_id`: NULL — **общий** файл (мемы, реакции, импорт из паков, логотипы брендов), число —
**файл проекта** (кадры ИИ-видео, маскот, запись экрана промо). Логика — `app/asset_scope.py`.

* **Что видно.** `list_assets`, ИИ-монтаж и звуки историй отдают общие файлы и файлы проекта клипа; клипу без
  проекта — только общие. Проект клипа — `project_of_plan`; у холста без приписки — проект его серии, ролика или
  эпизода. У MCP-вызова без клипа: `list_assets(clip_id)` или `list_assets(project_id)`, иначе только общие.
* **Отказ.** Чужой файл по id не ставится: `add_layers` и `update_layer` (image, video, audio, particles, pngtuber),
  `add_insert`, `add_pngtuber`, `build_app_promo`, `set_end_screen(svg_asset_id)`, `svg_to_webm(asset_id)`, файл клипа
  (`PUT /spec`, `vvf.py push`), а `POST /layers/validate` называет такой файл в `problems`. Картинки ИИ-видео,
  объяснялок и историй проверяет `add_ref`. В отказе сказано, чей файл и что делать: взять общий или свой, либо
  попросить владельца перенести файл.
* **Что не ломается.** Файл, который уже стоит в клипе, можно править и оставлять; рендер читает файл по id, как
  раньше. Перенос файла в другой проект стоящие в клипах слои не меняет.
* **Логотип бренда** держи в общих: `apply_brand` не ставит логотип чужого проекта и пишет об этом в `warnings`.
* **Новые файлы.** `upload_image`, `upload_video`, `add_image_from_url`, `add_video_from_url`, `generate_image`,
  `add_sound_from_url`, `svg_to_webm` кладут файл в проект клипа. Без клипа в контексте: `clip_id` или `project_id` в
  аргументах, в чате проекта — его проект, иначе файл общий. `add_video_from_source` без них берёт проект источника.
  Генерация ИИ-видео, объяснялок и историй, озвучка `dub_clip`, 3D-серия и концовка сразу получают свой проект.
  Импорт из паков (`POST /api/motion/packs/.../import`) всегда общий. Проба голоса `tts_preview` — общий файл.
* **REST.** `GET /api/montage-assets`: без параметров все, `?scope=shared` только общие, `?project_id=N` файлы проекта,
  `?clip_id=N` доступное клипу плюс чужие файлы, уже стоящие в нём (`in_clip_only: true`, в списках выбора их не
  показываем). `POST /api/montage-assets` принимает `project_id` или `clip_id`, как и `/generate`, `/from-url`,
  `/video-from-url`. Перенос: `PATCH /api/montage-assets/{id} {"project_id": N}`, `null` — в общие. CLI:
  `vvf.py asset rec.mp4 --clip 12` или `--project 5`, без них файл общий. Удаление проекта делает его файлы общими.
* **Новый код**, который подбирает файл для клипа, берёт `asset_scope.visible_assets` и `new_foreign_assets`, а не
  `store.list_montage_assets()` без фильтра.
* **Старые файлы.** `tools/assign_assets_to_projects.py`: по умолчанию dry-run с разбором на копии базы, `--apply`
  пишет, повтор ничего не меняет, `--rule 'РЕГЭКСП=ПРОЕКТ'` — решение владельца по названию. Неясное остаётся общим и
  печатается списком.

### Видеомемы: врезки-реакции (мем-монтаж игры)

Библиотека коротких реакций 0.5–4 с (человек орёт «вау», молится, кричит, ржёт) — «Общие файлы → Видеомемы»
(`/files?tab=memes`). Мем = общий «Файл для монтажа» вида `video` + строка `video_memes` (`app/video_memes.py`):
`description` (что значит), `when_to_use`, `tags` (шок, фейл, победа, кринж, смех, злость, тиммейт…), `transcript` +
`transcript_lang` (локальный Whisper в фоне, без VAD, язык сам; `transcript_status` pending → done | empty | failed),
`has_real_people` (по умолчанию да; это же готовая проверка «реальный человек» у файла — Gemini не зовётся),
`source_url`, `license_note` («без открытой лицензии»), `approved`.

* **Неодобренный мем ИИ не ставит никогда.** Одобряет владелец (страница или `PATCH … {"approved": true}`);
  `place_video_meme` и `add_insert` отказывают, `list_assets` и ИИ-монтаж (`app/ai/montage.py`) его не видят. Gemini
  для мемов не нужен: описание и теги пишешь ты (`describe_video_meme`) или владелец.
* **Найти:** `search_video_memes(query, tag?, max_sec?, limit?, semantic?)` — слова ищутся в тегах, «когда», описании
  и расшифровке (грубая основа слова: «шоке» найдёт «шок») **и по смыслу** локальной моделью (`app/meme_semantic.py`,
  `app/text_embed.py`): можно дать реплику игрока целиком — «Альцгеймер у тебя» найдёт Малышеву «…ужасная болезнь»
  без общих слов (`semantic` в ответе — насколько мем ближе по смыслу среднего, σ; без общих слов мем показывается от
  1.6 σ). `semantic: false` (REST `&semantic=false`) — только слова. Модели нет — поиск по словам, как раньше. Только
  одобренные (`include_unapproved` — посмотреть, но ставить нельзя).
* **Модель смысла** — multilingual-e5-small в ONNX int8 (~135 МБ, CPU, 2–5 мс на фразу), качается с Hugging Face при
  первом вызове в `DATA_DIR/embed-models` (как `whisper-models`), потом без сети; `EMBED_MODEL=off` — выключить,
  `EMBED_MODEL_DIR` — свой каталог. Векторы мемов — в кэше `runtime/embed/` по «id : поле : хэш текста»: правка
  описания пересчитывает один мем. Мат в смысл не идёт.
* **Поставить:** `place_video_meme(meme_id, at | at_word, mode?, duration?, game_audio?, fill?, x/y/scale?)`.
  `full` (по умолчанию) — врезка во весь кадр на длину мема (≤ 4 с): картинка клипа заменена, звучит мем вровень с
  голосом (`level: "speech"`), звук клипа выключен (`game_audio: cut` → `duck_volume: 0`) или приглушён (`duck` →
  0.2); горизонтальный мем — `fill` blur (по умолчанию) или cover. `pip` — окошко поверх клипа (звук клипа приглушён).
  Это обычная вставка `render.inserts` (`app/montage_assets.py`, до 12 на клип): рендер, превью, вырезы и пакет для
  монтажки работают как с любой вставкой. Ставь ровно на момент (выстрел, смерть, фраза); рядом — `fx negate` на
  0.3–1 с (синий «запретная зона», `color: "#6fa8ff"`) и удар звуком.
* **REST:** `GET /api/video-memes?q=&tag=&approved=&max_sec=&semantic=`, `POST /api/video-memes` (multipart `file`, `title`,
  `tags`, `when_to_use`, `description`, `has_real_people`, `source_url`, `license_note`, `trim_start`, `trim_end`,
  `auto_trim` — срезать тишину и чёрное по краям, по умолчанию да), `POST /api/video-memes/from-url`
  (`{url, start?, end?}`; без `end` — 8 с от `start`; тот же yt-dlp и прокси, что у источников), `PATCH`/`DELETE
  /api/video-memes/{id}` (удаление уносит файл), `POST /api/video-memes/{id}/transcribe` — расшифровать заново.
  Мем длиннее 8 с не принимается — подрежь `trim_start`/`trim_end`. `approved` в `PATCH` по токену агента — 403:
  одобряет только владелец. `POST /api/clip-plans/{id}/video-memes/place {meme_id, at, mode: full|pip, game_audio?,
  duration?, scale?, x?, y?, fill?}` — тот же `place_video_meme`, один шаг отмены (так ставит редактор).
* **Редактор:** «Мемы → Видео-реакции» — поиск, теги, длина, режим «Врезка» (full) / «Окно» (pip); карточку тащат на
  дорожку «Вставки» или жмут «На плейхед». Превью глушит звук клипа под врезкой и приглушает под окошком, как рендер.

### Мем-эдит: лучшие бои записей под музыку + видеомемы (`meme_edit`)

Нарезка, которую одобрил владелец (пилот 2, `D:\vvf-offload\memes\pilot2\storyboard.md`, v1 → v4): лучшие бои
**из нескольких записей** целиком, видеомем после реплики игрока, всё в долю его музыки, хайповые переходы.
Отвергнутое первое авто-демо (рубка по 0.5 с, мемы на громкие места, моменты по громкости) больше не делается.
`meme_edit(source_ids | source_id | channel_project_id, music_track_id?, target_sec 30–600 (300), vertical_sec 60–180
(90), formats?, teammates?, render?, dry_run?)` или `POST /api/meme-edit {source_ids | project_id, …}` (одна запись —
`POST /api/sources/{id}/meme-edit`) → **задание фоном** `{job_id}`; статус — `meme_edit(job_id)` / `GET
/api/meme-edit/jobs/{job_id}`: `stage` (planning → blocks → rendering → concat → done), `progress` 0..1, `message`,
`plan` (бои, мемы, переходы, швы музыки), `blocks` (клипы-блоки), `result.horizontal|vertical` — **готовый ролик
обычным клипом** (`clip_id`, `video_url`, как загруженный файл: скачивается и публикуется как любой клип). Код:
`app/meme_edit.py` (вход и план), `app/meme_edit_fights.py` (бои), `app/meme_edit_memes.py` (мемы),
`app/meme_trim.py` (удар мема), `app/meme_edit_plan.py` (доли, переходы, музыка), `app/meme_edit_blocks.py` (блок →
клип), `app/meme_edit_concat.py` (склейка), `app/meme_edit_job.py` (задание), `app/meme_edit_inputs.py` (события,
выстрелы, слова, сетка трека). Плейбук — `meme-edit`. Проба на своей базе — `tools/meme_edit_demo.py`.

* **Бои целиком.** События игры (`game_events`: knock, kill, death, squad_wipe, win + reaction) и стрельба по звуку
  игры (очереди и одиночные громкие выстрелы — снайперка тоже «первый контакт») ближе 10 с — один бой. Начало —
  первый контакт − 1.5 с (и раньше, если игрок в этот момент говорит), конец — последнее решающее событие + 1.2 с,
  но не раньше конца стрельбы, плюс реакция игрока (реплика до 5 с после боя). Внутри вырезано только мёртвое время:
  дольше 3 с ни выстрелов, ни событий, ни речи (бег, лут, ползёт в ноке). Сила боя: победа 4, вайп 2.5, килл 1.2,
  нок 1, смерть 1 (фейл тоже смешно), реплики и реакции — бонус. Бой слабее 1 (нет решающего и реплик) не берётся;
  не влезает в длину — выкинут целиком, **начало боя не режется никогда**. Порядок: быстрый понятный бой первым,
  победа последней, сильнейший разворот перед ней, победа и фейл через раз.
* **Речь.** Whisper large-v3-turbo вокруг боёв по дорожкам: микрофон — игрок (голос A, белые крупные субтитры),
  звук игры — тиммейты (голос B, голубые мельче; совпавшее с микрофоном — протёкший голос игрока, выброшено);
  `teammates: false` — без них. **Шум вместо тиммейтов** (Whisper «слышит» речь в выстрелах: «В ЛОВЫЙ ГОЛОВ А»)
  выбрасывается по репликам (`app/meme_edit_team.py`, причины — в `notes`): неуверенный сегмент (avg_logprob < −0.6),
  «не речь», повторы (сжатие > 2.3), неуверенные слова (средняя вероятность < 0.5, у одного-двух слов < 0.6),
  обрывок, больше половины значимых слов нет ни в словаре (частотные списки речи ru/en, `DATA_DIR/wordlists`,
  качаются сами; без сети — правило пропускается), ни в игровом сленге, ни в мате; поверх микрофона — эхо слов игрока
  или каша голосов (уверенная другая реплика поверх игрока остаётся — это почти всегда настоящий тиммейт).
  Уверенность Whisper приходит из `segment_stats` (кэш слов `words-*` v2). Замер — `tools/meme_team_filter_eval.py`. Мат игрока — серединой слова на микрофоне (`censor_plan`), мат тиммейтов — целым
  словом на дорожке игры. Шумодав микрофона.
* **Мемы по смыслу.** Только одобренные, ~1 на 22 с, не больше двух на бой, мемы боя не ближе 10 с, ни одного
  повтора. Место — конец реплики игрока (+0.05 с; удар — решающее событие за 4 с до неё … 1 с после) или конец боя
  (последний кадр боя — мем). Мем выбирается по словам реплики (оценка `search_video_memes` по тегам, «когда»,
  описанию, расшифровке) + **«эхо»** (мем повторяет слово игрока — +4 за слово) + **смысл** (`app/meme_semantic.
  line_scores`: реплика против того, что говорит мем, и «смысловое эхо» слов — «Альцгеймер» ↔ «болезнь»; +1.5 за
  каждую σ выше 1 над библиотекой, до +4.5) + настроение реплики и теги вида события. Описание и «когда» мема в смысл
  реплики не идут (они про игровые ситуации и тянут всё к одним мемам). Модели нет — без смысла (в `notes`). Хуже
  порога — момент без мема (в `notes` — сколько мемов не хватило). Замер на выборе монтажёра —
  `tools/meme_semantic_eval.py` (разметка `tests/fixtures/meme_semantic_eval.json`).
* **Только удар мема** (`app/meme_trim.py`): 0.8–2.2 с по словам расшифровки мема и громкости, паузы > 0.2 с
  вырезаны, ядро — фраза с эхо-словом (иначе последняя), мат мема вырезан. Вставка несёт `parts: [[a, b], …]`
  (секунды файла мема); рендер берёт склейку этих кусков из кэша `<runtime>/meme_trims` длиной ровно `duration`
  (хвост — стоп-кадр и тишина). **Файл библиотеки не меняется.** (Превью редактора пока играет мем с начала, рендер —
  удар.)
* **Всё в долю.** Сетка трека по бочке всего трека (темп уточнён по атакам до конца песни, иначе за 5 минут уезжает);
  ролик идёт по сетке `t = k·period` от 0, музыка стартует с сильной доли рабочей части. Конец каждого куска — на
  ближайшую долю (≤ полдоли), но не режет слово и начало стрельбы — тогда позже (до 4 долей); начало куска не
  двигается. Слот мема — целое число долей (не короче удара), возврат в игру тоже в долю. Трек короче ролика —
  повтор с фразы рабочей части на стыке блоков, блок перед швом кончается ровно на такт.
* **Переходы** на каждом стыке блоков и каждом вырезе мёртвого времени, 0.2–0.3 с в долю: зум-панч, глитч (tear +
  datamosh_lite), вжух (смаз + сдвиг камеры), RGB-сдвиг, тряска — по кругу, двух одинаковых подряд нет; на стыке
  актов (каждые 3 блока, на шве музыки, в вертикали — везде) белая вспышка 4 кадра. У каждого — звук из пака
  `freesound` (impact-low, glitch-2, whip, whoosh-3, punch, hit-transition), тише рядом с речью. Зум 1.15–1.2× на
  плашках нок/вайп, синий негатив + удар басом на «ВЫ ЧЕМПИОН». Жёлтые слова — цитата игрока перед самым точным
  мемом, не чаще раза в 80 с.
* **Длинный ролик — блоками.** Клип держит ≤ 40 кусков и ≤ 40 вставок, поэтому каждый бой — свой клип-блок (скрытый,
  `hidden`; `blocks` в статусе), рендер по одному, без музыки; склейка: звук блока подогнан под его кадры, одна
  подложка музыки (−7 дБ к опоре −20 dBFS; под голосом −12, под мемом −16, тишина перед последней репликой и
  возврат на последнем меме, затухание 0.5 с), вспышки на стыках актов, −14 LUFS / −1.5 dBTP. Готовый ролик — клип
  «Мем-эдит · горизонталь» / «· вертикаль «лучшее»» (вертикаль — до трёх сильнейших боёв в 60–90 с, мем подрезан во
  весь кадр вокруг лица, фокус по центру — прицел).
* **Правки.** Блок — обычный клип: `get_clip`, `contact_sheet`, `listen`, `remove_insert` + `place_video_meme`,
  `update_layer`. Готовый ролик собран из файлов — новая версия: новый `meme_edit` (события, слова, сетка трека и
  склейки мемов в кэше — второй раз быстро).

### Смотреть монтаж: рендер 480p во время показа

Кнопка «▶ Смотреть монтаж» (`MontagePlayer`, обычный `<video>` с hls.js) показывает ровно то, что соберёт рендер, в 480p и по мере сборки: сервер сам рендерит и отдаёт HLS. Браузер больше ничего не собирает. Код: `app/stream_preview.py`, ручки: `app/preview_api.py`.

* `POST /api/clip-plans/{id}/stream` — поставить сборку и узнать ход: `state` (`queued`, `recording`, `rendering`, `ready`, `failed`, `no_source`), `ready`/`total`, `playlist`, `notes`, `render` (готовый рендер, запасной выход). Идемпотентно, опрос держит сборку живой; `{"retry": true}` — заново после сбоя.
* `GET /media/stream/{ключ}/master.m3u8`, `video.m3u8`, `audio.m3u8`, `init.mp4`, `v/{N}.m4s`, `a/{файл}` — HLS VOD: полная длина известна сразу. Чанк ещё не собран: запрос ждёт до 20 с, сборка идёт к нему, потом 503 с `Retry-After`. Ответы — целые файлы с длиной и `X-Accel-Buffering: no`, поэтому буфер nginx им не мешает.
* Как собирается. Первый шаг, «рецепт» (`record`): настоящий `_render_clip_plan_unlocked` на чёрной заглушке картинки, база не трогается (`PreviewStore`), видео записи не декодируется. Из него выходит готовый звук со всеми проходами (музыка, вставки, звуки слоёв, два прохода громкости) и параметры картинки: графы кусков, наплывы, стоп-кадры, comp.json, ASS, баннер, вставки. Второй шаг, цепочка (`run_chain`): ffmpeg куска → сырые кадры → Node-компоновщик (`--stdin-frames --stdout-frames --from-frame --frame-count`) → ffmpeg-кодировщик → фрагменты MP4 по чанкам 1–4 с.
* Кэш — по содержимому чанка (`runtime/stream_preview`, предел `STREAM_PREVIEW_CACHE_BYTES`): после правки пересобирается только то, что изменилось, откат правки и повторный просмотр не собирают ничего. Сетка чанков привязана к секундам записи, поэтому подрезка куска без слоёв не трогает остальные. Со сквозными слоями чанки после подрезки собираются заново: у них сдвинулось время.
* Что отличается от рендера: кадр 480p, не больше 30 кадров/с, быстрый кодировщик. Субтитры без распознавания: если их ещё не делали, в просмотре их нет, плеер об этом говорит (рендер их распознает сам).
* Правка монтажа: отпечаток сменился (`/revision`), плеер шлёт `POST …/stream`, старая сборка отменяется, новая идёт от нужного места, плеер остаётся на той же секунде.
* Больше двух ffmpeg предпросмотра не бывает: рабочий поток один, в цепочке один ffmpeg куска и кодировщик. На время сборки общий прокси заморожен, новые куски редактора ждут (`preview_proxy.stream_busy`). Зрителей несколько: сборка идёт порциями по очереди; зритель ушёл на 30 с — сборка встаёт, готовое остаётся.
* Запись удалена: сборка идёт с общего прокси (те же секунды). Нет и его: `state: "no_source"`, плеер показывает готовый рендер с честной припиской.

Рядом остаётся то, чем живёт **таймлайн редактора** (не кнопка):

* `GET /api/clip-plans/{id}/playback` — план проигрывания (`app/playback.py`), `GET /api/clip-plans/{id}/revision` — отпечаток монтажа (куски, настройки, субтитры): правка агента доходит до открытых плеера и редактора не больше чем за 2 с.
* `GET/POST /api/clip-plans/{id}/preview-pieces` — куски 480p по частям клипа (`app/preview_proxy.py`), файл: `GET /media/sources/{id}/pieces/{имя}`.
* `GET/POST /api/sources/{id}/proxy` — общий прокси 480p всей записи: фоном, лежит в `runtime/proxies`, запись не трогает; `POST {"force": true}` — и для маленькой записи; `GET /media/sources/{id}/proxy` — файл с Range. Рендер прокси не использует. Firefox файл такого размера без полного индекса читает плохо (длину видит только до скачанного места, перемотка ведёт в начало записи), поэтому просмотр монтажа на нём не строится.
* `GET /api/clip-plans/{id}/timeline/package[?pieces=true]` — тот же пакет, что у `export_timeline_package`.

### Шкалы времени — одна таблица

У клипа четыре шкалы; каждый ответ инструмента называет свою (`time`). Почти всё — шкала **clip**.

| Шкала | Что это | Где |
|---|---|---|
| `clip` | секунды клипа ДО вырезов, С наплывами переходов (наплыв съедает секунды на стыке) | `get_clip`: `duration`, `pieces[].clip_start/clip_end`, слои, камера, вставки, `cuts`, `mute`, `gain`, субтитры (слова); `view_frame`, `compose_cover`, `at_word`, `find_noises`, `suggest_cuts`/`apply_cuts`, `set_subtitle_words`, `mute_audio`, `set_source_gain`, `add_insert` |
| `final` | секунды ГОТОВОГО ролика: после вырезов и наплывов | `finished_duration`; `contact_sheet` (подписи и `times`), `listen` — по умолчанию; у `view_frame`/`compose_cover` — с `final: true` |
| `source` | секунды исходника | `pieces[].start_sec/end_sec`, `trim_piece`, `create_clip`, `get_transcript`, `get_source_transcript`, `get_shots`, `source_loudness`, `source_contact_sheet`, `chat_activity`, `get_chat` |
| `piece` | секунды от начала куска | `pieces[].focus`, `set_focus` (`t`; или `source_t`) |

- Перевод между clip и final: `contact_sheet`/`listen` с `before_cuts: true` отвечают в clip, `view_frame`/`compose_cover` с `final: true` принимают final. Вырезов нет — clip и final совпадают.
- Вырезы и слова субтитров внутри хранятся «кусками подряд» (без наплывов, так их пишет редактор), но
  инструменты переводят сами: слово или вырез из `get_clip` отдавай обратно как есть.
- В зоне наплыва (последние `overlap` секунд куска на шкале clip) звучат хвост одного куска и голова
  следующего — момент оттуда без подсказки относится к следующему куску; у выреза подскажи `piece`.
  Лучше, чтобы речи в зоне наплыва не было: `set_transition` предупредит.

### Моушн-слои: шпаргалка

Контракт — [`docs/motion/spec.md`](motion/spec.md), схема полей — `GET /api/motion/schema`.

- Кадр 1080×1920; `x`, `y` — центр слоя в долях кадра; размеры — опорные пиксели.
- Время `start`/`end` — шкала **clip** (до вырезов, с наплывами; см. «Шкалы времени»); `keys` — время от начала слоя.
- Безопасная зона для текста: центр `y` 0.15–0.72; края текста не выше 10% и не ниже 80% кадра
  (внизу интерфейс площадки и субтитры, вверху шапка) — так же проверяет add_layers. Это 9:16; у 1:1, 4:5,
  16:9 — свои поля (см. «Субтитры, безопасные зоны, обложки»).
- Готовый ролик на 0.5 с длиннее клипа: в конце стоп-кадр, пока затухает звук (RENDER_END_HOLD_SEC;
  на клип — `render.end_hold_sec` 0..1.5, инструмент `set_end_hold`; мему — `0`, без «замирания»).
  Музыка (`set_music`) доигрывает на стоп-кадре и затухает к самому концу файла; голос и звук
  исходника затухают на конце клипа, без музыки стоп-кадр тихий.
  Слои, что идут до конца клипа, держатся и на стоп-кадре — финальную плашку ставь до конца.
  У слоя до самого конца (end ≥ длина готового клипа − 0.05) `out` не играет: он держится на
  стоп-кадре, а не гаснет перед ним. `out: null` или `{duration: 0}` — без анимации.
- Типы: `text`, `emoji`, `image` (`asset_id` или `src: "emoji:1f525" | "sticker:<pack>/<file>"`),
  `video` (видео из библиотеки: `asset_id`, `from`, `speed`, `loop`, `freeze`; по умолчанию немое, `audio: true` —
  со звуком, см. «Звук слоёв»), `shape` (arrow/ellipse/…),
  `counter`, `progress`, `chart`, `callout`, `social` (карточка комментария или поста «как в соцсети»),
  `audio` (`sfx:<pack>/<file>`). У `image` и `video` —
  `device: "phone"`: содержимое в корпусе телефона (см. «Промо приложения»).
- **От руки** (объяснялки: «вот здесь ошибка»): у `shape` ellipse/rect/line/arrow/scribble — `rough` 0..1 (линия
  дрожит, круг заходит сам на себя, наконечник — два штриха) + `in: draw`; `scribble` — штриховка маркером,
  `cursor` — курсор мыши. Готовое в галерее: «Стрелка от руки», «Обвести от руки», «Подчеркнуть от руки»
  (Акценты), «Курсор и клики», «Касания пальцем» (Промо), «Комментарий зрителя», «Пост из ленты» (Мемы).
- **Кинетика** (`list_motion_templates(category: "Кинетика")`): `word-slam` — слова-удары на цвете во весь кадр,
  `word-push` — лента выталкивает «было» словом «стало», `word-swap` — под строкой меняется слово, `spring-message` —
  сообщение на пружине с реакцией, `sticker-burst` — разлёт стикеров, `app-crash` — «не отвечает» → синий экран,
  `type-machine` — механизм печатает фразу. Слова подряд — через `|`. `word-slam`, `app-crash`, `type-machine`
  закрывают кадр: хук, перебивка, не поверх момента.
- **Плоский UI** (плашки, карточки, окна в одном стиле, как реф «ошибки новичка»): `list_motion_templates(category:
  "Плоский UI")` → хук-слово во весь кадр (кадр 0, без входа), чип + заголовок «Ошибка 1», карточка с числом, сравнение
  полосами с порогом, чек-лист в окне (галочки по одной), уведомление, окно браузера/чата, счётчик-пилюля, фон под
  плашками (`fx` `backdrop`: кадр размыт и притушен, субтитры резкие). Одна `theme` на ролик: `red`, `dark`, `light`,
  `brand` (цвета бренда проекта). Слой — `ui` (`component`, значки Lucide `icon: "eye"`), у `counter`/`progress`/`top-3`/
  `lower-third-*` — тоже `theme` (`classic` — прежний вид). Подробно — docs/motion/flat-ui.md.
- **Реклама продукта/сервиса**: `list_motion_templates(category: "Реклама")` → `add_motion_template(template, params,
  at)` — одометр «больше 2 000 000», облако пузырей с числами и фокусом, рейтинг со звёздами, экран с наклоном и
  наездом, карусель карточек с кольцами, волна голоса (по звуковому слою `audio_layer`), фраза по словам в карточке
  (субтитры клипа), наклонная стена плиток, схема «покупатель → щит → продавец» с «Готово ✓». Слои — `counter`
  (`roll`), `bubbles`, `carousel`, `waveform`, `tile_wall`, `flow_diagram`; значки — свои (`icon: "shield"`…), не
  эмодзи. Наклонить блоки страницы как один экран — `camera_preset(preset: "screen_tilt", start, layer_prefix:
  "wp<id>_", x, y, zoom)`. Стена плиток закрывает кадр — только на холсте или как заставка.
- **Ручки шаблона**: у шаблонов с `controls` в `list_motion_templates` (`title-pop`, `quote-card`, `subscribe`,
  `news-ticker`) `add_motion_template` возвращает `inst`; текст, цвет, кегль, галочки потом правятся во всех слоях
  экземпляра разом — `set_template_controls(inst, values: {text: "…", color: "#22D3EE"})` (без `values` — список ручек
  и текущих значений). Плашки с `pin` подстраиваются под новый текст; слои с `responsive` можно растягивать — вход и
  уход держат темп. Свой разгон у ключа — `easeOut`/`easeIn` `{speed, influence}`, ровная скорость по пути —
  `pathConstant: true` (docs/motion/spec.md).
- **3D-сцены и эпизоды (пресеты)**: `list_3d_presets` — готовые стили картинки, свет, движения камеры, атмосфера,
  настроения, окружения, эмоции/жесты героя и переходы с русскими описаниями (`category`/`q` — с параметрами);
  блок `presets` сцены (`{look, light, room, mood, fx, camera, transitions, performance}`) проверяй `check_3d_plan`
  до рендера. Каталог картинками и правила — docs/3d/presets.md.
- Вход/выход: `pop`, `words`, `typewriter`, `rise`, `slideUp`, `zoom`, `draw`…; постоянное: `pulse`, `wiggle`, `shake`.
  Как ставить движение группы — spec.md, «Как ставить движение»: ведущий движется первым и дальше всех,
  второстепенные меньше, декор только проявляется; шаг задержек к концу короче, а не одинаковый; масштаб с 0.9–0.97,
  не с нуля (`pop` — только мелким акцентам); выход на 40–50 % короче входа; прозрачность не пружинит; в
  интерфейсных шаблонах без `outBounce`/`outElastic`; титр после входа замер.
  `rise` (только текст) — каждое слово по очереди выезжает снизу из-под невидимой маски своей строки
  (с плашкой — из-под её края) с проявлением: «дорогие» титры промо; на выходе — уходит под маску.
- **Скролл экрана внутри неподвижного телефона** (промо приложения): длинный скриншот — слой `image`
  с `radius` (обрезает картинку по скруглению) и окном `crop`; двигается не слой, а окно — ключи `cropY`
  (сверху вниз 0 → 1 − `crop.h`) при неизменных `w` слоя и `crop.h`. Высота окна под экран W×H:
  `crop.h` = (ширина картинки / высота картинки) · H / W. Листать экраны влево-вправо — склеить их в ряд
  и анимировать `cropX` (шаг = `crop.w`, `ease: "step"` — прыжком). Корпус телефона — `props.device: "phone"`
  (размеры корпуса — от `w`; `radius` не нужен — скругление экрана как у iPhone). То же у слоя `video`.
  ```json
  {"type":"image","start":2,"end":7,"x":0.5,"y":0.45,
   "props":{"asset_id":12,"w":560,"radius":56,"crop":{"x":0,"y":0,"w":1,"h":0.42}},
   "keys":{"cropY":[{"t":0.6,"v":0},{"t":2.4,"v":0.3,"ease":"outCubic"},{"t":3.4,"v":0.58}]}}
  ```
- Камера: `[{t, zoom 1..4, x, y, ease}]` — панч-ин на панчлайн 1.0 → 1.2–1.35 за 0.2 с.
  Между ключами значения (zoom, x, y, shake) переходят плавно; `ease` ключа A задаёт переход **от A к
  следующему** ключу (по умолчанию `inOutCubic`, есть `linear`, `outCubic`, `outBack`…). `ease: "step"` —
  держать значения A до времени следующего ключа и прыгнуть разом (жёсткий кадр без наезда, как склейка).
  До первого ключа и после последнего — их значения. Панч-ин: `[{t:3.0, zoom:1}, {t:3.2, zoom:1.3}, {t:4.2,
  zoom:1.3}, {t:4.5, zoom:1}]`; «скачок» крупности: `[{t:3.0, zoom:1, ease:"step"}, {t:3.5, zoom:1.3}]` —
  до 3.5 с крупность 1, на 3.5 с сразу 1.3.
  `anchor: "in_place"` у ключа — `x`/`y` точка наезда, она стоит на месте, кадр масштабируется вокруг неё
  (по умолчанию `center` — точка уезжает в центр кадра). 16:9 «титр слева, медиа справа»: наезд на медиа
  `[{t:2, zoom:1}, {t:2.3, zoom:1.3, x:0.72, y:0.5, anchor:"in_place"}, {t:4, zoom:1.3, x:0.72, y:0.5,
  anchor:"in_place"}, {t:4.3, zoom:1}]` — медиа не заезжает под титр.
  В раскладках `pip_cam` и `split` камера двигает только игру: окошко вебки/килфида и полоса
  вебки стоят на месте (`x`/`y` камеры — доли окна игры).
  Слои камера не трогает — кроме слоёв с `followCamera: true` (кратко `camera: "follow"`): они
  едут и зумятся вместе с видео в той же трансформации (с хромакеем — фон-скрин `behind` за
  персонажем, рамка/подпись у объекта на видео). Путь камеры в ключи слоя **не копируй** —
  ставь флаг. Без флага слой стоит на экране, как раньше (титры, субтитры, плашки).

```json
{"type":"text","start":0.0,"end":2.2,"x":0.5,"y":0.24,
 "props":{"text":"ОН ЭТО СДЕЛАЛ","size":100,"weight":900,"color":"#FFFFFF","stroke":{"color":"#000000","width":10}},
 "in":{"type":"words","duration":0.35},"out":{"type":"fade","duration":0.2}}
```

### Моушн-эффекты: глитч, маркер, удар, эффект кадра, реакция на звук

Всё — обычные поля слоёв через `add_layers` / `update_layer` (контракт — spec.md «Кинетическая
типографика», «Эффект кадра», «Реакция на звук»). Превью и рендер совпадают кадр в кадр.

| Что | Как | Когда уместно |
|---|---|---|
| Глитч текста | `in`/`out` `{type: "glitch", duration: 0.4}`, `loop: {type: "glitch", amount: 0.8}` | геймерские и мемные моменты, «система сломалась», хоррор; **не** в рекламе и промо заказчика |
| Расшифровка | `in: {type: "scramble", duration: 0.8–1.4}` | «пароль», «секрет», техно, цифры-раскрытия; короткие фразы до ~20 букв |
| Входы слов | `in: {type: "focus" \| "colorize" \| "slot" \| "letters", duration: 0.6–1.2}` | `focus` — из размытия, спокойный «дорогой» титр; `colorize` — из серого в цвет, «до/после», «ожило»; `slot` — барабан слот-машины на одном слове (`highlight.words[0]`, иначе последнее): приз, цифра, итог; `letters` — по буквам: имя, ник, бренд до ~16 букв. **В одном ролике один и тот же вход один раз** (`lint_clip` → `entrances`) |
| Волна букв | `loop: {type: "wave", amount: 0.6–1}` | весёлое, музыкальное, детское; не на длинном тексте |
| Маркер | `props.highlight: {words: [2, 3], style: "marker", bg: "#ffd400", draw: 0.5}` | ключевая фраза в обучалке, разговоре, рекламе — вместо цвета слова |
| Удар | `in: {type: "stomp", duration: 0.45}` у любого слоя; субтитры `style: "stomp"` (или `animation: "stomp"`) + `highlightWords` | панчлайн, «БАХ», цифра-итог; субтитры-акценты 1–2 слова; не на каждом слове ролика |
| Глитч на отрезке | `add_glitch(at, duration 0.3–1, style, intensity 0.6–1, sfx: true)` | скример, шок, «сбой», поломка в игре: `rgb_split` — удар, `tear` — поломка, `vhs` — флешбек, `datamosh_lite` — «мозг сломался», `pixel_sort_lite` — арт; не больше пары за ролик, не в рекламе заказчика |
| Эффект кадра | слой `{type: "fx", start, end, track, props: {kind, intensity?}}` | `vhs` — ретро, «запись с кассеты», флешбек; `grain_overlay` — кино, атмосфера; `light_leak` — тёплое, лайфстайл; `scanlines` — монитор, стрим; `chromatic` — удар, шок (0.3–1 с); `flash_frame` — склейка/удар (0.2–0.5 с); `grayscale` — **ч/б на отрезке** (панчлайн 1–2 с, `intensity` 1, `in`/`out` fade; после `end` цвет вернётся сам); `negate` — **негатив на отрезке** (0.3–1.5 с, шок; `color: "#6fa8ff"` — синий «запретная зона», нет — чистый негатив) |
| Реакция на звук | `react: {source: "voice"\|"music"\|"mix", prop: "scale"\|"glow"\|"opacity"\|"y", amount: 0.5–1.5}` | логотип/плашка «дышит» музыкой, PNGtuber-подпись под голос, CTA пульсирует в такт; 1–2 слоя на сцену |

- **Эффект кадра** ложится на видео и слои **ниже** по `track`: титры, которые должны остаться чистыми, —
  на дорожку выше эффекта. Не больше 1–2 `fx` на ролик и не больше двух разом (`add_layers` предупредит);
  длинный `vhs`/`chromatic` на весь ролик утомляет — держи на отрезке. `in`/`out` у `fx` — только `fade`.
- **Реакция на музыку** работает, только если у клипа включена музыка (`set_music`); без неё
  `source: "music"` стоит на месте (пометка в ответе превью/рендера). `voice` — дорожка речи источника
  (`speech_tracks`), на игре без голоса — тихо.
- Проверка — `view_frame` в момент эффекта: кадр агента рисует глитч, маркер, `fx` и реакцию так же, как рендер.

```json
[{"type":"text","start":2.0,"end":4.0,"y":0.25,"track":3,"props":{"text":"СИСТЕМА СЛОМАНА","size":104,
  "weight":900,"stroke":{"color":"#000000","width":8}},"in":{"type":"glitch","duration":0.45},"loop":{"type":"glitch"}},
 {"type":"fx","start":2.0,"end":3.2,"track":2,"props":{"kind":"vhs","intensity":0.7},"in":{"type":"fade","duration":0.2}}]
```

### Motion blur

Быстрое движение смазано по пути, как с затвором камеры: въезд плашки за 0.2–0.4 с, вылет, whip-пан
камерой (`set_camera` x 0.3 → 0.7 за 0.2–0.3 с), вращение, слой «с камерой» на наезде, сцена 3D.
Медленный наезд, покой и стоящие слои **не меняются ни на пиксель** — включать не страшно.

- `set_motion_blur(value: 0.5)` — на весь клип (слои и камера без своего); 0.3 — лёгкий, 1 — сильный.
- Свой у слоя — `update_layer(id, {motionBlur: 0.8})` (0 — резко, null — как у клипа); у отрезка камеры —
  `motionBlur` у ключа, с которого он идёт (`set_camera`), или у `camera_preset`.
- Переход `whip` (и `slide`/`smooth`) при этом смазывается по горизонтали (`set_transition motion_blur`
  — своё значение).
- Когда: мемный и игровой монтаж с whip, промо со въездами карточек, «дорогие» титры. Разговорному
  клипу без движения не нужен. Проверка — `view_frame` **посреди** быстрого движения (кадр агента
  рисует смаз так же, как рендер). Цена — только на смазанных кадрах: ≈ +95 мс на кадр whip 1080×1920.

### 3D: глубина и камера

Псевдо-3D: у слоя `z` (глубина, опорные px: −300 ближе … 600 дальше; задана — слой в сцене и едет с камерой)
и `rotX`/`rotY` (наклон с перспективой, °); у ключа камеры — `z` (dolly), `rotX`/`rotY` (наклон/облёт), `fov`.
Видео — дальний план (глубина 1000). Контракт — spec.md «3D: глубина, перспектива, камера».

- **Когда:** промо, интро, яркий момент (кульминация, раскрытие продукта). В разговорном клипе и под
  субтитрами — не нужно. **Не больше одного 3D-движения на 5–8 с**, «облёт ради облёта» не делать: движение
  должно что-то показать (телефон, заголовок, итог).
- **Как:** `camera_preset(preset, start)` — готовое движение с правильными кривыми; параллакс виден, только
  если у слоёв разная `z` (подпись −150…−300, телефон/карточка 100–200, фон-картинка 500+). Без `z` слой стоит
  на экране — так и держи титры и субтитры. `parallax_push`/`dolly_zoom` держатся — дальше верни камеру ключом.
- Наклон слоя — 10–25° (телефон, карточки); больше 35° текст не читается. Переворот — `card_flip` с `layer_id`.
- 3D дороже в рендере (≈ вдвое-вчетверо на кадр со сценой в перспективе) — держи его на отрезке, не на весь ролик.
- Проверка — `view_frame` в середине и в конце движения: край видео не виден, подпись читается.

### 3D-сцены кодом: слой `scene`

Свой движок 3D/2D-анимации: одна JSON-сцена → один слой `scene` (сетки box/sphere/torus/extrude/lathe,
объёмный текст по буквам, плоские фигуры, картинки, частицы; перспектива или ортокамера с облётом,
наездом и тряской; toon/cel, градиент, halftone, штрих, чернильная обводка, rim, туман). Полное —
[docs/motion/scene-engine.md](motion/scene-engine.md).

1. `get_scene_reference` — схема и примеры (`example: "toon_logo"` — один целиком).
2. Пиши сцену; проверяй **`preview_scene_frame(scene, t: [0, 1.5, 3])`** — лист кадров тем же
   компоновщиком, ошибки с путём поля («nodes[2].colour: может быть, «color»?»), граней и мс на кадр.
3. `add_layers([{type: "scene", start, end, y?, props: {h?, scene}}])` — сцена проверяется движком:
   ошибка (неизвестный тип, плохое выражение/кривая) — слой не принят с причиной. Потом `view_frame` в клипе.

Подводные камни: **y вверх** (как three.js), единица = опорный px на z = 0 у камеры по умолчанию
(она на z = D ≈ 2638 при h 1920; свою `position` ставь на z ≈ D или бери `orbit` без `distance`);
большой пол/плита под объектами — `order: -1` (сортировка художника по центрам граней, z-буфера нет);
у смены цвета/текста по времени — ключи с `"step"` и окна `start`/`end` узлов. Без `background` сцена
прозрачна — графика поверх видео; с фоном больше 40 % кадра на видео-клипе — откажет правило
«не закрывать видео» (на холсте можно). Шаблоны галереи категории «3D» `scene-*` — готовые сцены.

### Код-слой («мотив»): своя графика страницей с `render(t)`

Когда нужной графики нет среди типов слоёв (своя диаграмма, маршрут по карте, терминал с печатью, схема процесса),
пиши слой `code` — самодостаточную HTML/SVG/Canvas-страницу. Полное — [docs/motion/code-layer.md](motion/code-layer.md).

1. `code_layer_examples` — образцы (`bar_chart`, `route_map`, `terminal`); `code_layer_examples(name)` — целиком.
2. Пиши страницу: `function render(t, props, vvf)` рисует кадр **только из t** (секунды слоя), `setup` — один раз.
   Свойства — в манифесте `[{name, type: number|color|string|enum|bool, default, min?, max?, label?}]`, моменты —
   number `cue_<имя>_s`: их двигает владелец в инспекторе.
3. `add_code_layer(html, manifest, goal, w, h, at, duration)` — линтер не пустит `fetch`, часы (`Date.now`,
   `performance.now`), `Math.random` (бери `vvf.random('ключ')`), таймеры и `requestAnimationFrame`, внешние файлы,
   видео внутри, страницу > 64 КБ; `dry_run: true` — только проверка. Потом `view_frame` на моментах.

Правила: **одна цель на слой** (`goal` одной строкой; «и» — это два слоя); **лесенка — сдвигом слоёв** (три
карточки по очереди = три код-слоя со своим `start`, не задержки внутри страницы); видео — отдельным слоем. Код-слой
бери, только если готового типа нет: готовые слои дешевле в рендере и правятся владельцем полями.

### 3D-персонажи: проверка на протыкание и мерцание (`tools/model_check`)

Любой новый или изменённый персонаж/модель перед показом владельцу прогоняй через проверку и прикладывай балл:
`python tools/model_check/run_check.py --model X.blend --out D:vf-offload\model_check\<имя> [--hints h.json]`
(облёт 24×3 ракурса в позах rest / arms_up / deep_crouch / twist; протыкание слоёв кожа < одежда < куртка < волосы,
совпавшие поверхности, мерцание текстур при повороте на 0.5°). Видео для людей — `tools/model_check/flicker_video.py`.
Подробности и пороги — tools/model_check/README.md. Блендер ~2.6 ГБ: сначала проверь свободную память.
С 21.11 `aim` в позах смотрит на следующий сустав (плечо → локоть), а не на хвост кости: у VRoid, импортированного
как glTF, хвосты костей смотрят по +Y узла, и старые прогоны задирали ногу над головой. Баллы до 21.11 по .vrm
(например hero_v2 80/100) неверны, перепроверяй.

**VRoid-персонажи: убрать протыкание при загрузке (`clip_fix`).** Модуль лежит в
`D:\vvf-offload\series_unlucky\clip_fix` (README.md там же). Исходники .vroid/.vrm не трогает, правит импортированную
сетку в сцене. Вызывай сразу после импорта, до анимации и до расчётов по индексам полигонов:
```python
sys.path.insert(0, r'D:\vvf-offload\series_unlucky\clip_fix'); import clip_fix as CF
CF.fix_vroid(meshes['Body'], hair=meshes['Hair'])     # vroid_loader.load(...) / pilot_lib.load_hero(...) -> H['body'], H['hair']
```
Что делает: удаляет кожу и слои одежды, полностью закрытые непрозрачной одеждой выше (учитывает альфу текстуры);
одежда берёт веса кожи под собой; полоса под краем одежды (запястье под манжетой, джинсы под подолом) берёт веса
этой одежды и уходит внутрь на 2–3 мм; волосы выталкиваются наружу над капюшоном. Количество вершин меняется,
поэтому любые списки индексов полигонов строй после вызова. Имена материалов: сырые VRoid, vroid_loader и pilot_lib
понимаются сами, свои имена задавай `extra_layers={'MyCoat': 'outer'}`.
Покадровая проверка шота: `clip_check.py` (`Character(arm, body)`, `check_frames(...)`, `push_hands(...)`) и
подключение к сборщику `pilot_hook.py` (`on_load(H)` и `on_keyed(sc, arm, body, frames, skip=..., push=True)`).
Видимое протыкание в кадре = строка с `visible=True` в `clip_check.txt`. `push_hands` (выталкивание кистей
поворотом плеча) пока экспериментальное: на пилоте ухудшило его собственную проверку пальцев (4 → 25), не включай
по умолчанию. `add_collision` (покадровый shrinkwrap худи поверх джинсов) выключен: на открытых краях одежды VRoid ломает форму.

### Трекинг: слой за целью

`track_layer` ведёт уже добавленный слой за целью в кадре (контракт — spec.md «Трекинг слоя»): учитывает
рефрейм, кроп, раскладку стрима, куски, вырезы, стоп-кадры и наезд камеры; повторный вызов заменяет ключи
трека, `untrack_layer` снимает.

- **Когда уместно:** эмодзи/стикер-реакция на голове говорящего, плашка с именем под лицом в интервью или на
  вебке, стрелка «смотри» на движущийся объект (машина, мяч, персонаж в игре). Не нужно, если цель почти
  не двигается (поставь слой обычным `x`/`y`) и если слой — титр или субтитры (они стоят на экране).
- **Цель:** живое лицо — `{kind: "face"}` (самое крупное) или `{kind: "face", x, y, t}` (ближе к точке, когда
  лиц несколько); объект — `{kind: "object", class: "car"}`; **аниме-модель VTuber, PNG-аватар, предмет, HUD —
  только `{kind: "point", x, y, t}`**: детектор лиц нарисованное лицо не видит. `x`, `y`, `t` — как на
  `view_frame` (доли кадра, шкала clip), бери момент, где цель хорошо видна.
- **Куда слой:** `preset: "above_head"` — эмодзи на голову (растёт с лицом), `"under_face"` — плашка с именем,
  `"arrow_to"` — слою-стрелке (shape arrow): кончик у цели, `"on_target"` — рамка/обводка вокруг цели. Своё
  место — `offset {x, y, units: "target"}` (в размерах цели: y −1 — на высоту лица выше).
- **Слой не закрывает лицо.** Эмодзи и плашки — над или под ним, не поверх глаз и рта; размер — не больше
  лица (у `above_head` с `follow.scale` он и растёт вместе с лицом). Ответ предупреждает, если слой
  перекрывает лицо, — сдвинь `offset` или уменьши слой.
- **Проверка:** ответ — лист кадров в 2–3 точках слоя; смотри, что слой на цели во всех. Промах (взял не то
  лицо, сполз шаблон) — уточни цель (`near` / `index` / `point` по другому кадру) и вызови снова. «Цель
  потеряна» в ответе — цель уходит из кадра или закрыта: укороти слой (`start`/`end` в вызове) до участка,
  где она видна.

### Без MCP: встроенный ИИ-монтажёр и слои из терминала

```bash
python tools/vvf.py agent 812 "добавь хук и подпиши цифры"   # встроенный агент, печатает шаги
python tools/vvf.py layers 812                                # слои и камера
python tools/vvf.py layers 812 --json > layers.json           # → правишь → обратно:
python tools/vvf.py layers-set 812 layers.json                # проверка + замена (Ctrl+Z откатит)
python tools/vvf.py frame-motion 812 --at 3.2 -o f.png        # кадр со слоями и камерой
```

Встроенный агент — это `POST /api/clip-plans/{id}/agent` `{message}` и опрос
`GET /api/clip-plans/{id}/agent` (шаги видны по мере работы); модель — `GEMINI_AGENT_MODEL`.
Сервис держит его в рамках: после `set_focus`/`set_layout`/`add_layers`/`add_insert` отчёт не
принимается без `view_frame`/`contact_sheet` (напоминание, потом лист кадров снимает сам сервис — шаг
`auto` в журнале); ответ каждой правки несёт `clip_check` (свежий `lint_clip` без медиа, предупреждения
`get_clip`, вставки по факту), а финальный отчёт сверяется с клипом — «lint пройден» при предупреждениях
или «гифка» без гифок получают приписку «Сверка сервиса с клипом».

## Плейбуки

Плейбук — короткий пошаговый рецепт типового заказа по опыту реальных работ: шаги → какие инструменты
MCP → чек-лист перед сдачей. Подходящий читай **до** монтажа. Источник — `docs/playbooks/<имя>.md`;
по MCP — `get_playbook()` (список с описаниями), `get_playbook(name)` (текст) или MCP prompts
(`prompts/list`, `prompts/get` — тот же текст). Правка файла видна агентам сразу.

| Имя | Заказ |
|---|---|
| [`stream-shorts`](playbooks/stream-shorts.md) | нарезка стрима в вертикальные шортсы: 6–10 законченных моментов, игра сверху + модель снизу, субтитры на каждой фразе, мат, −14 LUFS, плашка канала |
| [`stream-horizontal`](playbooks/stream-horizontal.md) | горизонтальная нарезка стрима 10–15 мин (16:9): 5–10 историй по порядку стрима, крючок, без обрывков, наезды и звуки |
| [`meme-insert`](playbooks/meme-insert.md) | мем или вставка поверх видео — ссылки на правила ниже |
| [`meme-edit`](playbooks/meme-edit.md) | мем-эдит игры: лучшие бои нескольких записей под музыку владельца + видеомемы после реплик, `meme_edit` фоном → готовые ролики 16:9 и 9:16 |
| [`frag-movie`](playbooks/frag-movie.md) | фраг-мувик игры под песню без мемов: бой целиком от первого урона до последнего нока, текст песни субтитрами в паузах, слеш-переходы, пробы на утверждение, части TikTok ≤ 58 с |
| [`music-video`](playbooks/music-video.md) | клип на свою песню владельца (пресет 13.11, комикс или рваная бумага, 2.5D): участок песни, большие слова на слогах вокала, концепция и план агента, одна карточка на картинки, кадры Blender на компьютере, лист кадров и сверка синхрона |
| [`app-promo`](playbooks/app-promo.md) | промо-ролик приложения — ссылки на «Промо приложения» |
| [`vtuber-story`](playbooks/vtuber-story.md) | история-«говорящая голова» витубера: только аватар (`avatar_full`), крючок без спойлера, сабы по 1–2 слова, вставки под слова, ч/б (`fx grayscale`) + наезд + звук на ключевое слово |
| [`explainer-channel`](playbooks/explainer-channel.md) | канал объяснялок: маскот, очередь тем, ролики заранее к слотам, каждый — на одобрение |
| [`amv`](playbooks/amv.md) | AMV: кадры одного аниме/фильма под песню — песня, разметка исходников, сюжет по актам, проба, полная версия сама в ленте |
| [`ad-voiceover`](playbooks/ad-voiceover.md) | реклама сайта или товара с озвучкой: страницы сайта слоями, `add_voiceover` без английских слов, `check_voiceover`, финал с логотипом |
| [`autopilot`](playbooks/autopilot.md) | автопилот канала: новый VOD → нарезка → одобрение → слоты расписания → правила и гипотезы |
| [`handoff`](playbooks/handoff.md) | сдача любой готовой работы: глазами, `lint_clip`, с музыкой, в безопасной зоне, версия в ленте, сквозные правила владельца |
| [`gauntlet`](playbooks/gauntlet.md) | независимый проверяющий: свежий сабагент получает только рендер, бриф и референсы, режет свои листы, меряет звук, пишет круги в `gauntlet_log`; ≤ 3 кругов |
| [`direction`](playbooks/direction.md) | режиссура графического ролика: слова без картинки, три начала, ритм сцены, склейки, показ интерфейса, звук, как смотреть готовый файл; проверка темпа `lint_clip(checks: ["pace"])` |

Сквозные правила владельца (лента, CC0, без английских слов в русской озвучке, без дешёвых эффектов, пробы до
полного рендера) — плейбук `handoff`; их выжимка (`app/owner_rules.py`) идёт в инструкции MCP и в системный промпт чата
проекта. Чат проекта, выбрав плейбук, сам подгружает его узкие группы инструментов (`game`, `web`, `amv`, `feed`…).

Во встроенном ИИ-монтажёре плейбук, названный в запросе владельца (или прочитанный `get_playbook`),
едет в системный промпт и **главнее общих правил ремесла** (хук, субтитры, вставки, длина): где они
расходятся — как в плейбуке.

Новый тип заказа повторился — заведи плейбук: файл `docs/playbooks/<имя>.md` (латиница и дефис),
первая строка `# Заголовок`, первый абзац — описание для списка, дальше «Шаги», «Инструменты MCP»,
«Чек-лист перед сдачей». В Docker папка копируется в образ (Dockerfile).

### Плашка канала (`set_nameplate`)

Значок площадки и ник в пилюле на весь ролик — как на нарезках стримов («sareamura» с глифом Twitch).
Слой `nameplate` (id `brand_nameplate`, контракт — docs/motion/spec.md, «Плашка канала»):

- `set_nameplate(platform, handle, style?, accent?, position?, size?, fade?, corner?, start?, end?)` — `platform`
  twitch | youtube | tiktok | telegram | kick | none (значки — свои векторные глифы, не логотипы);
  `style` glass (тёмное стекло + обводка цветом площадки, по умолчанию) | solid; `accent` — свой цвет
  вместо цвета площадки; `size` — высота пилюли (74 px кадра 1080×1920).
- Анимация `anim`: `subtle` (по умолчанию) — вход от значка ~0.7 с (значок выпрыгивает, пилюля
  вытягивается, ник по буквам), потом раз в 7 с блик по пилюле и тик значка (Twitch — глитч, YouTube —
  пульс «играть»); `lively` — ярче, тик каждые 3.5 с; `none` — стоит (`fade: true` — мягкое появление).
  `live: true` — красная пульсирующая точка LIVE. `outro`: `auto` (по умолчанию) — свернуться в значок,
  когда выходит призыв бренда; `collapse` — в конце ролика; `none` — оставаться.
- `position: auto` (по умолчанию): в раскладке split — на 72 px ниже разделителя игры и вебки и ниже
  субтитров (они стоят на шве), слева; иначе — безопасный верхний угол напротив логотипа бренда. Явно —
  `under-split-left`, `under-split-center`, `top-left`, `top-right`. Место обходит зоны площадок
  (вкладки сверху y < 170, подпись снизу y > 1550, кнопки TikTok справа x > 900 при y 900–1600),
  субтитры, хук, логотип и окошко pip; не влезло — `warnings` и угол.
- `corner: "top-right" | "top-left"` — пресет «маленькая в верхнем углу» (кегль 58, угол безопасной
  зоны); есть хук — плашка выходит, когда он уходит. `start`/`end` — секунды клипа, когда плашка на
  экране: хук, ушедший до `start`, месту не мешает (раньше плашка «после хука» уезжала на 0.4 кадра).
- Повтор заменяет плашку и пересчитывает место (поменял раскладку — вызови снова); `remove: true` —
  снять; `brand_id` — плашка бренда за основу. У бренда с плашкой её ставит `apply_brand`
  (`nameplate {…}` — свои поля поверх бренда, `remove_nameplate: true` — снять); бренд без плашки
  уже стоящую не трогает.
- Проверка — `view_frame` (время — в `check` ответа): плашка не на лице и не под субтитрами.

### Концовка-баннер (`set_end_screen`)

Последние 2.5–3 с ролика: видео плавно размывается и темнеет, поверх — анимированный баннер (SVG → webm с
альфой; контракт — docs/motion/spec.md, «Концовка-баннер»). **Когда ставить:** стример — анонс расписания
(«Стримлю с 8 утра — заходи», шаблон `schedule` или `live`); реклама — призыв бренда (`brand_id` или
`cta.style: "banner"` у бренда — тогда её ставит `apply_brand`). **Не ставить** на каждый мем и не поверх
развязки: концовка идёт ПОСЛЕ панчлайна/реакции, иначе съест лучший момент (ответ предупредит, если в
концовке ещё звучит речь). Для лупа (`set_end_hold(0)`) концовка не нужна.

- `set_end_screen(template, text, handle, platform, …)` — `template` live (карточка, точка LIVE, фраза,
  ник) | schedule (дни `days` чипами, время `time` крупно) | neon (ник неоном, адрес канала); или
  `svg_asset_id` — свой SVG из библиотеки (анимации CSS/SMIL). `duration` 1.5–8 (3, не больше половины
  ролика), `blur` 0–60 (18), `dim` 0–0.8 (0.35), `accent` (нет — цвет площадки), `font`, `y`/`w` баннера.
- Повтор заменяет (тот же текст — тот же файл из кэша, мгновенно); `remove: true` — снять; удалил слой
  `end_banner` в редакторе — концовка снята целиком. Не сочетай с плашкой-призывом бренда (`brand_cta`).
- Проверка — `view_frame` на `check` ответа: баннер читается, видео под ним размыто; до концовки кадр резкий.

## Клипы без Gemini: сам выбираешь моменты

Анализ Gemini не обязателен. Чтобы нарезать исходник (серию, стрим) самому:

0. Исходника ещё нет — загрузи: `POST /api/sources` multipart с полем `file` (видео с диска;
   `vvf.py upload ролик.mp4`) или JSON `{"url": "..."}`. Ответ — JSON источника, его `id` — это
   `source_id`. Видео нет вовсе (промо из картинок) — см. «Пустой холст».
1. `GET /api/sources/{id}/transcript` — расшифровка всего исходника `[{start, end, text}]`
   во времени исходника. Первый раз — локальный Whisper **фоном** (минуты): запрос ждёт ≤ 45 с
   (`?wait=` до 55) и, если не готово, отвечает **202** с `Retry-After` и
   `{status: "running", done_min, total_min, retry_after_sec, note}` — повтори тот же запрос через
   `retry_after_sec`; повтор подключается к уже идущему распознаванию, второго не будет. Готово — 200
   и реплики из кэша. `?from_sec=&to_sec=` — только окно.
2. Выбери моменты: завязка → развязка, клип 30–75 с, самодостаточный. Посмотри кадры
   (`GET /api/sources/{id}/frame?t=`), чтобы смешное не было только в звуке.
3. `POST /api/sources/{id}/manual-clips` `{title, description?, pieces: [{start_sec, end_sec, title?}]}` —
   клип из кусков исходника (каждый 1.5–180 с, до 40; короткий кусок 1.5–3 с — отдельный кадр под широкий
   баннер или титр; 5 с — минимум только у хайлайтов анализа). Ответ — клип с `id`; дальше обычный цикл ниже.
4. Черновые моменты, которые не пошли, — удаляй: `DELETE /api/clip-plans/{id}` (готовые рендеры
   остаются). Не плоди у владельца список из десятков пробных клипов.

### Чат Twitch

У стрима с Twitch бывает импортирован чат зрителей: всплески сообщений и реакций (KEKW, «ахаха», «+»)
показывают, где был момент. Время чата — секунды исходника.

- `chat_activity(source_id, from_sec?, to_sec?)` — всплески: `windows` — горячие окна (`hype` 0..1, `top`
  — самая частая реакция), `buckets` — сообщений по минутам (на окне до 15 мин — по 10 с). Зрители пишут
  с задержкой 5–20 с: само событие чуть **раньше** всплеска — смотри расшифровку и кадры перед ним.
- `get_chat(source_id, from_sec, to_sec)` — сами сообщения `[секунда, кто, текст]` (окно до 15 мин):
  реакция зрителей — хорошая подпись или хук.
- `audio_map` (клип или окно исходника) отдаёт `chat_peaks` в шкале ответа: `moment_t` (уже на ~10 с раньше
  чата), `per_min`, `laugh`, `donations`; у кандидатов `list_clip_plans` — `chat_score`, он мягко (15%)
  подмешан в `quality`. Это дополнение: момент должен быть сильным в кадре и звуке, чат его не делает.
- Чата нет — ответ `has_chat: false`. Импорт — это запрос к Twitch (`POST /api/sources/{id}/chat/import`):
  **сам не импортируй** — спроси владельца; он запустит импорт, если разрешает. Подробно — `docs/twitch-chat.md`.
- REST: `GET /api/sources/{id}/chat/activity?bucket=60`, `GET /api/sources/{id}/chat?from=&to=`; слой
  `chat` (чат на экране) — шаблон «Чат стрима».

### Звуковые дорожки записи

Запись NVIDIA DVR / OBS часто несёт **две** звуковые дорожки: игру и микрофон. По умолчанию сервис
берёт первую — голос стримера тогда пропадает целиком. Сколько дорожек и какие выбраны — `get_clip`
(`source.audio`), `list_projects` (`audio_tracks`) или `GET /api/sources/{id}/audio`. Выбор хранится
у источника и действует везде: рендер, субтитры, `listen`, `find_noises`, `source_loudness`, расшифровка:

- `set_source_audio(source_id, tracks=[0, 1])` — смешать игру и микрофон (REST:
  `PATCH /api/sources/{id}/audio {"audio_tracks": [0, 1]}`); `[1]` — только микрофон; `[]` — по умолчанию;
- **громкость каждой дорожки**: amix сводит дорожки поровну, и микрофон на 15–25 дБ тише игры в смеси
  тонет. `tracks: [{"track": 0, "gain_db": 0}, {"track": 1, "gain_db": 14}]` — микрофон на 14 дБ громче;
  `"gain_db": "auto"` — сервис сам замерит дорожки (несколько окон записи по 0.25 с) и поставит голос на
  ~9 дБ громче остальных дорожек **в моменты речи**: игру меряет в те же окна, где звучит голос (когда
  стример говорит, в игре обычно стреляют — медиана игры за всё время занижала её и голос тонул).
  Усиление −12..+24 дБ; если пики усиленного голоса съедают запас нормализации (пик выше громкости смеси
  больше чем на 15.5 дБ — −14 LUFS при потолке −1.5 dBTP не дотянуть), усиление снижается, но голос
  остаётся не меньше чем на 4 дБ над игрой. Ответ: `auto_gain`, `auto[дорожка]` (`voice_db`/`others_db` в
  моменты речи, `over_db` — итоговый перевес, `speech_sec`, `peak_limited`, `note`) и `levels`. Хочешь
  точнее — сравни `source_loudness(track=0)` и `track=1` и задай число сам. Ролик потом всё равно
  выравнивается целиком до −14 LUFS: gain задаёт баланс голоса и игры, а не громкость ролика;
- **дорожка для распознавания**: `speech_tracks: [1]` — расшифровка исходника, субтитры клипа, `listen`
  и сверка субтитров в QC идут по одному микрофону (на смеси с игрой Whisper выдумывает фразы и режет
  речь кусками по 40–85 с). Рендер, `find_noises` и `source_loudness` — по смеси `tracks`. `[]` — как
  `tracks`. REST: `PATCH /api/sources/{id}/audio {"speech_tracks": [1]}`;
- сменился звук для распознавания — расшифровка исходника сбрасывается сама, а субтитры уже сделанных
  клипов распознай заново (`generate_subtitles`);
- не уверен, где что, — поставь `[1]`, послушай `listen` на отрезке, где должен быть голос, и
  верни как надо (`GET /api/sources/{id}/audio` покажет и подписи дорожек, если запись их хранит);
- один кусок клипа тихий (голос отошёл от микрофона) — `set_source_gain` на этом отрезке, а не дорожке.

Владелец видит и меняет то же в редакторе: группа «Звуковые дорожки» (галочки «в звук ролика»,
дБ на дорожку, «Авто: голос над игрой», дорожка речи). Выбор общий для источника — не меняй его
молча на чужой записи, если владелец уже настроил.

### Мат: глушение серединой слова

Правило владельца для площадок: мат глушится **серединой** слова (человек поймёт, автосубтитры
TikTok/YouTube — нет), в субтитрах — первая буква и звёздочки («б****»). Руками (mute_audio → рендер →
Whisper → шире) больше не надо — `censor_profanity` делает всё сам:

- **когда звать**: после `generate_subtitles` и правки слов, перед финальным рендером. Мат ищется по
  словам субтитров: слово, которого в субтитрах нет, не заглушится (см. `unmuted_heard` ниже);
- **что делает**: словарь стемов с приставками (хуй, пизд, еб/ёб, бля, муд, залуп, пидор, гандон, шлюх,
  «сука» и производные; «небо», «хлеб», «себя», «рубля», «употреблять», «мудрый» не цепляет). На каждое
  слово — отрезок `mute` с меткой `{by: "censor", level}`: уровень 1 — 30–85% слова, 2 — 20–95%,
  3 — почти целиком, слышна первая согласная. Ручные `mute` остаются, свои прежние отрезки заменяются;
  уровень слова помнится между запусками. Звёздочки — в словах и строках, время слов то же; повтор
  идемпотентен (звёздочки находятся как мат). `soft: true` — ещё блин, хрен, жопа, говно (по умолчанию
  нет: это не мат, площадки за них не режут). `skip: [i]` — не трогать слово, `levels` — `2` всем или
  `{"14": 3}` слову, `clear: true` — снять свои отрезки (звёздочки снимает Ctrl+Z);
- **verify (по умолчанию)**: рендер → Whisper (та же large-v3-turbo, что у субтитров) по звуку ГОТОВОГО
  файла → мат в ±0.4 с от заглушённого слова — уровень этого слова +1 и новый рендер, до `max_rounds`
  (3). Рендер и Whisper — в очереди тяжёлых задач по одному, модель выгружается после. Это минуты:
  ответ `status: "running"` — повтори тот же вызов через `retry_after_sec` (вторая проверка не
  запустится). Итог: `words [{i, word, start, end, level, heard, note}]`, `render_id` (последний рендер
  — его и публикуй), `rounds`, `unmuted_heard` (мат, который Whisper услышал там, где в субтитрах его нет —
  поправь слова и запусти снова или заглуши `mute_audio`). `verify: false` — только mute и звёздочки, сразу;
- **ограничения**: Whisper иногда угадывает мат **по контексту** даже на уровне 3 — тогда
  `heard: true` и пометка «узнаётся по контексту»: тишиной это не лечится, вырежи слово (`apply_cuts`)
  или оставь и скажи владельцу. Слово в зоне выреза — `heard: null` («вырезано»). Отрезков `mute` не
  больше 60 вместе с ручными. Отрезок мата, который потянули мышью в редакторе, становится ручным.
  `listen` слышит `mute` так же, как рендер, — им можно проверить отдельное место без рендера.
- REST: `POST /api/clip-plans/{id}/censor {"verify": false, "style": "beep"}` (202 + `Retry-After`, пока
  идёт проверка); в редакторе — кнопка «🤬 Заглушить мат» и выбор стиля рядом в группе «Тишина вместо
  звука» (без проверки).
- **запись с отдельным микрофоном**: `track: "voice"` — глушится только дорожка голоса (своя
  `speech_tracks` в смеси из нескольких), игра звучит; голоса не разделены — весь звук, как раньше.
  Слово, которое Whisper узнаёт и на уровне 3 (голос протёк в дорожку игры), verify глушит целиком
  (`full_words`). Без `track` ответ подскажет, если дорожка голоса известна.
- **чем заполнить середину — `style`**: `reverse` (середина задом наперёд, **по умолчанию** — владелец
  выбрал на слух), `silence` (тишина), `beep` (тихий писк 900 Гц, −18 dBFS, края 8 мс), `noise` (тихий
  розовый шум), `lowpass` («под водой»: lowpass 400 Гц), `stretch` (середина растянута, тон ниже), `duck`
  (тише на 35 дБ, не в ноль, края 50 мс плавно). Уровни 1–3 и `track` работают с любым стилем. Стиль
  хранится у каждого отрезка (`{by: "censor", level, style}`): повторный запуск без `style` берёт прежний
  стиль слова; старые отрезки со стилем не меняются, без стиля — тишина, как раньше; у нового клипа —
  `reverse`. `silence`/`duck` — громкость (финальный проход тишины), остальные — эффект на отрезке
  звукового монтажа (как `set_audio_fx`, рендер куска; `beep`/`noise` есть и в `set_audio_fx`).
  Превью редактора любой стиль глушит тишиной — как звучит, слышно в рендере или `listen`.
- **verify и стиль**: круги те же (рендер → Whisper → уровень +1, где узнаётся). `reverse` прячет мат от
  Whisper хуже тишины (5 из 12 против 2 из 12 на записях Муры, `D:\vvf-offload\tmp\censor_ab\report.md`),
  поэтому слово, которое узнаётся и на уровне 3, verify **сам** переключает на `silence`, а если и так
  узнаётся — на `noise`. Только это слово и в счёт тех же `max_rounds` (всего рендеров не больше max_rounds;
  чтобы дошло до смены стиля с уровня 1, нужен `max_rounds: 5`); остальные слова
  звучат в своём стиле. В ответе — `style_switched [{from, to, round}]` у слова и перечень в `note`; узнаётся
  и с `noise` — «узнаётся по контексту», дальше только вырез. Писк Whisper сам «дописывает» как «блядь»
  (6 из 12), `duck` почти не маскирует (8–9 из 12) — оба тоже уходят в `silence` → `noise`.
- **края глушения точные**: `volume` ffmpeg с `eval=frame` считал громкость раз на кадр звука (у aac
  21 мс, у wav до 85 мс), и середина слова начинала глушиться на кадр позже — у `duck` −25 дБ из-за этого
  громкая часть «Ебать» почти не приглушалась (в среднем −8 дБ вместо −25). Теперь перед каждой огибающей
  кадры по 256 сэмплов (`ENVELOPE_FRAMES`, 5 мс): тишина, duck и края эффектов — с точностью до 5 мс.

### Звук: J/L, дорожки, автоматизация, эффекты, audio_map

Сначала **слушай картой**: `audio_map` (шкала clip; `source: true` + `from_sec/to_sec` — окно исходника
≤ 300 с) — компактный JSON, без мегабайтных массивов, кешируется:

| Поле | Что это | Куда |
|---|---|---|
| `loudness.lufs` / `line` | громкость (LUFS, окно 0.4 с) шагом 0.1–0.5 с: числа и строка `▁…█`; `integrated_lufs`, `speech_lufs`, `peak_db` | где тихо/громко, баланс |
| `segments` | `[start, end, что]`: речь, тишина, громко (звук без речи на 8 дБ над фоном), крик, смех?, музыка?, звук | «?» — эвристика, проверь `listen` |
| `speech`, `pauses` | речь (Silero VAD) и паузы; `before_punch` — 0.3–1 с перед более громкой фразой или ударом; `event` — удар в паузе | паузу перед панчлайном не режь, под неё — `dips` |
| `hits` | удары: атака + скачок громкости `jump_db` (`in_speech`) | титр, SFX, наезд, склейка на ударе |
| `cut_points` | конец фразы + 3 кадра, начало фразы − 2 кадра (по словам субтитров, иначе по речи) | `trim_piece`, `apply_cuts`, `split` |
| `jl` | по стыку кусков: речь у краёв и за ними в исходнике → `suggest {piece, lead\|lag}` и `why` | `set_audio_joins` |
| `beats`, `music_beats` | сетка долей: `bpm`, `period`, `first_beat`, `first_downbeat` (каждая 4-я); `music_beats` — трек `set_music`, секунды **final** | склейки и титры в долю — `snap_to_beats` |
| `tracks` | по дорожкам записи: `line`, `median_db`, `speech_share` | где голос, где игра |

`image: true` — PNG карты (громкость, речь зелёным, удары красным, стыки жёлтым, засечки секунд).

**J/L-склейки** — `set_audio_joins(joins [{piece, lead?, lag?}])`, ≤ 1.5 с (и ≤ 45% соседнего куска).
`lag` (L) — звук куска тянется под картинку следующего (договорить фразу под реакцией); `lead` (J) —
звук куска начинается раньше его картинки (ответ слышен до смены плана, удар раньше картинки). Картинка
режется как раньше, звук соседнего куска — из исходника за краем, сходятся кроссфейдом 0.08 с (под
переходом — его длиной), длина ролика та же. Звук каждого куска синхронен со своей картинкой.
**Субтитры идут за звуком**: слова, чей звук заменён, не слышны и в субтитрах не показываются (инструмент
перечислит их в `warnings`); слова «ручки» (звук из-за края куска) показываются там, где их слышно, тем же
сдвигом, что у их куска, — без растяжения таймингов. Ручку надо распознать: `generate_subtitles` после
J/L распознаёт куски вместе с ручками (`handle_words`, секунды исходника); пока не распознана —
`warnings` «звук ручек … ещё не распознан», субтитры там пустые. Превью редактора показывает субтитры
так же (`heard_words` в GET субтитров). Ставь J/L
на паузы (`audio_map.jl`, `pauses`). На одном стыке `lag` A и `lead` B вычитаются. Джамп-каты внутри
куска — без J/L. Редактор: ручка на стыке на дорожке «Звук», превью играет J/L вторым плеером.

**Дорожки записи**: `mute_audio` и `set_source_gain` принимают `track` в отрезке — тишина/громкость
только этой дорожки (мат на микрофоне — игра звучит; игру тише под фразой — микрофон не трогая).
Накладывается до смешивания, по секундам исходника: едет со звуком через вырезы и J/L. Дорожки нет в
смеси (`set_source_audio`) — предупреждение. Превью редактора играет одну дорожку и такие отрезки не
глушит — проверяй `listen` (он их слышит) или рендером.

**Громкость во времени** (шкала clip):
- `set_audio_keys(target "music" | "source", keys [{t, gain_db, ease}])` — ключи: 0 дБ — как без ключей,
  −60 — тишина; `ease` linear / smooth / in / out / step (держать до самого ключа). Музыка — поверх
  автоматического ducking под речью; исходник — все дорожки, до звуков слоёв и музыки;
- `set_music_duck(duck [{start, end, gain_db}], dips [{at | at_word, before}])` — ручной ducking
  (−6…−20 дБ, рампы 0.12 с) поверх автоматического и **тишина музыки перед ударом**: музыка уходит в ноль
  за `before` (0.3–0.8 с) до `at` и возвращается ровно на `at` — панчлайн/дроп звучит после тишины.

**Эффекты на отрезке** — `set_audio_fx(fx [{start, end, fx, track?, amount?, rate?, keep_pitch?}])` (или
`at_word` + `duration`): `muffle` «за стеной», `underwater`, `echo` (эхо на слове), `reverb`, `phone`, `beep`/`noise` (писк/шум вместо звука),
`radio`, `denoise` (шумодав; `track` — дорожка микрофона), `speed` (`rate` 0.5–2: медленнее и ниже, с
`keep_pitch` — без смены тона; длина отрезка та же — слоу-мо картинки нет), `reverse`. `amount` 0..1 —
сила. Это фильтры ffmpeg на звуке исходника (детерминированно), звуки слоёв и музыка не меняются.
0–2 эффекта на ролик, на смысловом моменте; превью их не играет — `listen`/рендер.

Всё это лежит в `render.audio` (`get_clip`), едет за `trim_piece` и сменой перехода, Ctrl+Z откатывает.
Ручной `mute`/`gain` без `track` — как раньше (финальным проходом по готовому звуку).

## PNGtuber — аватар, который говорит голосом дорожки

Аватар владельца в углу кадра: молчит — одна картинка/анимация, звучит его голос — другая (рот
открыт), громко — третья. Состояние по кадрам считает сервис по громкости дорожки голоса — агенту
ничего замерять не нужно.

1. Загрузи состояния в библиотеку: `upload_image` (GIF/APNG/PNG, до 12 МБ) или `vvf.py asset idle.gif` —
   ответ скажет «анимированная картинка: 5 кадров, 16.7 fps, с прозрачностью». Пиксель-арт (EmoteLab:
   112×112) так и оставь — сервис увеличит его без мыла.
2. `add_pngtuber(idle_asset, talk_asset, shout_asset?, track?)` — слой на весь клип, правый нижний угол
   над безопасной зоной (у 16:9 — левее водяного знака), `w` ≈ 300 px. Голос:
   - `track` — номер звуковой дорожки ИСХОДНИКА: запись NVIDIA/OBS — **0 игра, 1 микрофон** (сколько
     дорожек — `get_clip.source.audio`);
   - `"speech"` — дорожки распознавания речи источника (`speech_tracks` из `set_source_audio`);
   - не задан — `speech_tracks`, если они свои; иначе у записи с несколькими дорожками — 1; иначе звук
     клипа (игра и голос вместе — рот откроется и на взрывы: лучше разделить дорожки);
   - `voice_asset` — голос из файла библиотеки (секунда файла = время от начала слоя).
   Повторный `add_pngtuber` (с тем же `id` или без `id`) **заменяет** аватар клипа, а не добавляет
   второй; второй аватар (двое ведущих) — `allow_multiple: true`.
3. Порог «звучит голос» по умолчанию — `"auto"`: шум дорожки (15-й перцентиль громкости) + 12 дБ, но
   **не выше речи − 12 дБ** (речь — 75-й перцентиль кадров громче шума) и не ниже −55 (тихая фраза на −42 дБ
   открывает рот, дыхание между фразами выровненного микрофона и шум пустого — нет). Ответ
   `voice_check`: `talking_share` — доля клипа с открытым ртом, `threshold` — какой порог выбран и почему,
   `open_outside_speech_pct` — сколько % клипа рот открыт вне речи (слова субтитров ± 0.15 с; больше 5% —
   подсказка поднять порог).
   Почти 0 — голос тише порога (`threshold_db` ниже, −50) или не та дорожка; почти 1 — порог ниже
   шума/игры (`threshold_db` выше, −35, или другая дорожка). Поправить — `update_layer(id, {props: {voice:
   {...}}})`, его ответ тоже с `voice_check`; место и размер — `x`, `y`, `props.w`.
4. Тонкая настройка: `hold` (0.15 с — рот не хлопает между слогами), `attack` (0.03 с — щелчок клавиатуры
   не открывает рот), `shout_db` (−12), `bounce` (px 0..40 — подскок в такт голосу), `flipX`,
   `pixelated: false` — сглаживать (фото-аватар).

Проверь `view_frame` в момент речи и в паузе: кадр агента считает голос вокруг `t`. Вырезы
(`apply_cuts`) и наплывы учитываются — рот остаётся на голосе.

Слой руками: `{type: "pngtuber", start, end, x, y, props: {states: {idle, talk, shout?}, voice: {track: 1},
w: 300, bounce: {amount: 8}}}`. Слой `image` с анимированным GIF/APNG тоже играет его по кругу с
прозрачностью (с начала слоя).

## Диалоги и многоплановые сцены (сериал 16:9 → 9:16)

Окно 9:16 видит треть ширины 16:9 (`get_clip.framing.window_w` ≈ 0.32). Мультфильм или сериал — это
смена планов каждые 2–5 с, и центр окна должен ехать за тем, **кто говорит в кадре**:

0. Сначала `auto_focus(clip_id)`: сам найдёт говорящего на
   каждом плане и поставит жёсткую смену на склейках. Проверь `contact_sheet` — и только промахи
   правь вручную по шагам ниже (Gemini в проверочном прогоне потратил 8 шагов на подбор x «на глаз»
   и всё равно попал в стену).
   Длинный план (≥ 3 с), где говорят по очереди, auto_focus делит по репликам субтитров (пауза
   больше 0.5 с или смена голоса `speaker`): Gemini смотрит кадр каждой реплики с её текстом, окно
   плавно (0.35 с, без `cut`) поворачивается к ответившему; в ответе `turns` — сколько таких
   поворотов. Поэтому **сначала субтитры** (и `separate_voices`, если голосов несколько), потом
   auto_focus. Без субтитров и при одном голосе в плане — один центр на план. Промах по
   реплике — `set_focus` с точками на смене говорящего вручную.
1. `get_shots(source_id, from_sec, to_sec)` — склейки планов в куске (секунды исходника; внутри
   клипа `source_id` можно не передавать — возьмётся источник клипа).
2. `source_contact_sheet(source_id, from_sec, to_sec, step, x)` по каждому плану: подбери `x`, при
   котором говорящий в окне (сетка с `x` показывает ровно то окно, что останется).
3. `set_focus(clip_id, piece, points)` — точка на начало каждого плана с `cut: true` (можно прямо
   `source_t` из `get_shots`), `x` — говорящий этого плана; внутри длинного плана, где говорят по
   очереди, — плавный переход без `cut` (0.3–0.6 с между точками) или `cut` на реплике.
4. Проверка — `contact_sheet` клипа или `view_frame` сразу после каждой склейки.

Двое по краям широкого плана (Рик слева, Морти справа) в окно не влезают, а камера только приближает
(`zoom` ≥ 1). Приёмы, по порядку предпочтения:

- **фокус на говорящего** с жёсткой сменой (`cut: true`) на его реплике — так монтируют диалог в
  вертикали; слушающий виден на соседнем плане;
- **быстрый переход** между ними без `cut` (0.3–0.5 с) — «камера поворачивается» к ответившему;
- **кусок шире окна** — `set_piece_fit(piece, w, bg)`: в кадре доля `w` ширины (≈0.6 — оба крупно,
  1 — весь кадр), сверху и снизу размытый фон; для общего плана, где важны оба сразу. Действует на
  весь кусок: нужен только на отрезке — вынеси его в отдельный кусок (файл клипа: раздели кусок на два
  встык). Раскладка клипа (split/pip/meme) на таком куске не действует; редактор владельца
  показывает такой кусок так же, как рендер (полоса видео на фоне), проверка — `view_frame`.

`subject_box` в `get_clip` — рамка героя на кадре 9:16: `positions.subject_box` — объединение по всему
клипу, `pieces[].subject_box` — по каждому куску. Внутри куска со сменой планов это тоже объединение и
ненадёжно — где персонажи на плане, смотри `source_contact_sheet`. Рамка — в долях КАДРА клипа, а `x`
у `set_focus` — доля ширины ИСХОДНИКА: центр рамки в `set_focus` не подставляй. Человек ВНУТРИ экранного
контента (ролик на ютубе, игра, браузер на экране стрима) — не герой: такая рамка идёт в
`positions.screen_box` (у куска — `screen: true`) и в места для текста не попадает.

## Стрим: только аватар (`avatar_full`)

Истории витубера «говорящая голова» (плейбук `vtuber-story`): в кадре только аватар/вебка крупно, без
игры и роликов с экрана. QA 01.11: окно 9:16 по исходнику поймало человека из ютуб-клипа — Муры в
ролике не было.

- `detect_avatar` — Gemini по целым кадрам исходника с кусков клипа ищет VTuber/PNGtuber-модель или
  вебку (люди внутри видео, игры, браузера — не аватар) → `cam` в долях исходника (с запасом), кэш по
  кускам. Аватар переезжает между сценами — берётся место, где он чаще, и `warnings`.
- `set_layout(mode: "avatar_full")` — `cam` не задан: найденный `detect_avatar`, иначе facecam источника;
  ширина аватара `video_scale` ширин кадра (по умолчанию — крупно, почти на всю высоту, не больше 1.6),
  центр по высоте `avatar_y` (0.2–0.8); вокруг — размытый тот же аватар (`bg_blur`, по умолчанию) или
  фон `bg` / заданный `set_backdrop` (анимированный рисует компоновщик). Аватар на зелёнке — поля цветом
  ключа, сзади `set_backdrop`. Камера двигает весь кадр; `set_focus` в этой раскладке не виден.
- `get_clip.framing.avatar` — известный аватар (раскладка, `detect_avatar`, facecam); `set_focus` с окном
  мимо него предупреждает и подсказывает `avatar_full`. Проверка — `view_frame`: модель целиком и крупно.

## Стрим: раскладка split (вебка полосой + игра)

`set_layout(mode: "split", cam_pos: "top"|"bottom", ratio)` — вебка полосой сверху или снизу, игра — остальное.

- **Камера двигает только игру.** Наезды `set_camera` зумят окно игры; полоса вебки стоит на месте
  (`x`/`y` камеры — доли окна игры). Что из игры попадает в окно — фокус кусков: `set_layout(game_x: 0.4)` —
  один центр на все куски (или `piece` — на один), трек по куску — `set_focus`.
- **Вебка.** `cam` не задан — берётся вебка источника (`POST /api/sources/{id}/detect-facecam`). Полоса
  заполняется вебкой целиком: если пропорции разные, лишнее срезается (широкая полоса режет высоту вебки —
  «лицо до лба»). `set_layout`/`get_clip` предупредят и подскажут `ratio` под пропорции вебки. Большая
  `cam` (шире 0.3 или выше 0.45 кадра) часто захватывает вшитый чат или оверлей — проверь
  `source_contact_sheet` и сузь `cam`.
- **Текст не на лице.** `get_clip.positions` учитывают раскладку: при вебке сверху хук стоит под полосой
  (`positions.hook.y`, `y_by_lines` и `cam_strip`), `add_layers` предупредит про текст на полосе вебки.
  Субтитры — на игре, при вебке снизу — над полосой (`positions.captions`).
- Проверка — `view_frame` на хуке и на пике наезда: лицо в полосе целиком, текст на игре.

## Игры и записи экрана (Apex Legends и т.п.)

Речи может не быть вовсе: `get_source_transcript` вернёт пустой список с `no_speech`, `listen` —
`words: []` и громкость. Это не ошибка. Моменты ищутся по звуку и картинке:

1. `source_loudness(source_id, from_sec, to_sec)` — окно до 10 мин; пики (`peaks`) и громкие отрезки
   (`loud`) над медианой — это перестрелки, взрывы, крики. 4-часовую запись проходи окнами подряд.
2. `source_contact_sheet(source_id, from_sec, to_sec, step)` вокруг пиков — что на экране; с `x` —
   как ляжет окно 9:16.
3. `create_clip` по найденным таймкодам; внутри клипа громкие места — `find_noises` (без субтитров он
   просто показывает громкие отрезки клипа).

Кадр и интерфейс игры:

- **Шутер от первого лица — окно на прицеле.** `auto_focus` в игре от первого лица ставит неподвижный
  x на прицел (≈ 0.5) без погони за движением (Apex без Gemini прыгал x 0.51–0.58 — прицел уезжал с
  центра). Игру узнаёт по названию у записи/клипа (Apex, Valorant, CS2, Call of Duty…) или по прицелу —
  неподвижному рисунку в центре, пока сцена вокруг движется; в ответе куска `first_person: {x, why}`.
  Явно — `auto_focus(first_person: true)`; герой в кадре (третье лицо) — `first_person: false`.

- **Килфид / HUD — окошком.** Важная часть интерфейса (лента убийств, счёт команд) в 9:16 не влезает —
  ставь её окошком: `set_layout` `mode: pip_cam`, `cam` = угол исходника, `pip` — куда в вертикальном
  кадре. Для Apex лента убийств: `cam {x: 0.70, y: 0.185, w: 0.245, h: 0.155}` (доли кадра исходника),
  окошко — `pip {x: 0.75, y: 0.2, w: 0.5}`. Камера (наезды) двигает только игру — окошко на месте,
  одно: зумится игра без окошка, само окошко берётся из незумленного кадра (рендер и `view_frame`).
- **Интерфейс игры не под субтитрами и титрами.** Прицел, полоски здоровья, миникарта — смотри
  `view_frame`/`contact_sheet` и ставь текст на пустое место (`positions` в `get_clip`).
- **Звуки-эффекты** в клипе без речи сервис ставит на 4 дБ ниже громких мест игры (не громче их);
  с речью — на 10 дБ тише голоса. Не задирай `volume` — выше 1 срезается.

### Приватность записей экрана

В записях экрана бывают окна рабочего стола: Alt-Tab, уведомления мессенджеров, браузер, личные
данные. Такие места в клип **не брать**: перед `create_clip` и перед рендером смотри кадры
(`source_contact_sheet` по всему куску, `contact_sheet` клипа). Попало в кусок — подрежь кусок
(`trim_piece`) или вырежи место (`apply_cuts`), а не прикрывай плашкой.

## Персонаж на зелёнке (хромакей)

Втубер или ведущий, записанный на зелёном/синем фоне, — основа без фона. Ключ хранится
у источника и ставится сам при загрузке (`chroma_key` в источнике; вручную —
`set_chroma_key` / `PATCH /api/sources/{id}/chroma-key`). С ключом:

- зелёнка вырезается при рендере; за персонажем — фон клипа `set_backdrop`: анимированный
  зацикленный (по умолчанию аврора в цветах ролика, см. «Фоны»);
- слой с `behind: true` лежит ЗА персонажем: скрин сайта, картинка, фон-мем можно во весь
  кадр — проверка «не закрывай видео» их не трогает. Слой без `behind` — поверх персонажа:
  на лице и теле ничего крупного;
- камера (`set_camera`) зумит вырезанного персонажа, а слои за ним стоят — сцена «плывёт».
  Слоям, которые часть сцены (скрин за персонажем, предмет в руке), ставь `followCamera: true`;
- крупность и место персонажа — `set_layout` `mode: meme`, `video_scale` 2–3 (видео шире
  кадра, края с зеленью срезаются), `video_y` — чтобы низ тела был у нижнего края;
- лук пресета (цвет, зерно, зеркало) ложится на персонажа после выреза; виньетки с ключом нет;
- вырезы на неподвижном персонаже видны как рывок головы («моргает на склейке»): короткие паузы
  не режь, длинные — только со сменой плана за персонажем или наездом камеры на стыке;
- проверяй `view_frame`: края персонажа без зелёной каймы (кайма — `similarity` выше, 0.3;
  рваные волосы — ниже);
- после выреза гасится зелёный ореол (`despill`): `"auto"` (по умолчанию) — полное подавление,
  оно же рыжит жёлтое и серит зелёное **во всём кадре** (жёлтая карточка → оранжевая, зелёная
  плашка → серая). Промо с жёлтыми/зелёными цветами, записи экрана — `despill: "none"`; ореол
  на волосах заметен, а цвета нужны — мягко, число 0..1 (`0.3`). В ключе источника
  `{color, similarity, blend, despill}`; в редакторе — «Раскладка» → «Подавление зелёного ореола».

## Фоны

Где нужен фон — за персонажем на зелёнке (`set_backdrop`), под/над видео раскладки meme
(`set_layout bg`), сверху и снизу куска «шире окна» (`set_piece_fit bg`) — **статичная заливка
только если владелец попросил**. По умолчанию — анимированный зацикленный фон в цветах ролика.
Фоны рисует код (без видеофайлов), одинаково в превью редактора и в рендере; цикл бесшовный.

Фон — объект `{kind, colors, speed, intensity}`:

- `kind`: `aurora` — плавные цветовые переливы (по умолчанию), `grid` — светящаяся неоновая
  перспективная сетка (едет на зрителя), `bokeh` — мягкие блики плывут вверх, `waves` — светящиеся
  линии-волны; `paper` — лист бумаги, `blueprint` — чертёж; `halftone` — полутон из точек, как в комиксе
  (сетка плывёт, по точкам бегут волны); `gradient` / `solid` — статичные (только по просьбе);
- `colors`: до трёх `#rrggbb` — `[тёмная основа, акцент, второй акцент]`; `[]` — в цветах ролика
  (тёмная основа + цвет звучащего слова субтитров); один цвет — акцент;
- `speed` 0.1..4 (1 — цикл 10 с), `intensity` 0..1 (яркость свечения, 0.7; под титрами 0.5–0.8).
- только у `halftone` — `halftone {dot, spacing, angle, motion}`: `dot` 0.2..1 — самая крупная точка в долях
  шага (0.8), `spacing` 12..120 — шаг сетки в px кадра 1080 (36), `angle` −90..90° — наклон сетки (45),
  `motion` — `drift` (сетка плывёт на клетку за цикл), `pulse` (по точкам бегут кольцевые волны) или `both`
  (по умолчанию). Тон (размер точек) крупнее к низу и левому краю. Поп-арт: светлая основа и яркий акцент —
  `{"kind": "halftone", "colors": ["#fff1d6", "#e63946", "#1d3557"], "halftone": {"spacing": 28, "motion": "pulse"}}`.
  Шаг мельче 20 рисуется заметно дольше (14 — ~0.1 с на кадр 1080×1920).

Где угодно вместо объекта можно имя стиля строкой (`"grid"`). Старый `{color, color2}` /
`#rrggbb` читается как заливка/градиент. Подбор: неон-сетка — игры и техно; аврора и боке —
спокойнее, под разговор; фон не должен спорить с титрами. Проверка — `view_frame`.

## Пустой холст (промо из картинок, без видео)

Ролик из картинок, титров и музыки не требует исходника: `create_canvas_clip(duration, background?,
title?)` или REST `POST /api/canvas-clips` `{"duration": 20, "background": "grid", "title": "Промо"}`
(`background` — имя стиля или объект `{kind, colors, speed, intensity}`, см. «Фоны»; `name` — синоним
`title`). Ответ — клип (`id`, `editor_url`); дальше обычные инструменты клипа: `add_layers`
(картинки — `image`, записи экрана — `video` в телефоне, см. «Промо приложения», звуки — `audio`),
`set_music`, `set_backdrop` (сменить фон), рендер.

- Устроено как хромакей: основа — тихое зелёное видео 1080×1920, вырезается целиком, видно только
  фон клипа. Генерировать зелёное видео и грузить его источником самому больше не нужно.
- Холсты лежат в одном **скрытом** источнике (в `list_projects` и «Проектах» его нет), но принадлежат
  проекту-серии: `create_canvas_clip(project_id=…)` (в чате проекта и с `/mcp?project_id=N` — проект работы).
  Холсты проекта — `list_clips(project_id)`; в ответах `project_id` — проект, `project_unassigned: true` — ничей
  холст (старые, проект не вывести). `list_clips(source_id=скрытый)` в проекте показывает только его холсты,
  все — `all_projects: true`. Старые холсты приписаны миграцией `app/canvas_projects.py` (тег `project_N`,
  переписка, где холст создан, сборки сервиса, версия клипа).
- Распознавание на холсте идёт по сведённым слоям (озвучка, звуки; `app/canvas_audio.py`): `generate_subtitles`,
  `listen`, `audio_map(clip_id)`, сверка субтитров `lint_clip`.
- Проверка «не закрывай видео» на холсте не действует: картинка во весь кадр — это и есть монтаж.
- Звука исходника нет: громкость ролика задают музыка и звуки, финальный проход доводит до −14 LUFS
  с учётом пиков.
- Формат — не только 9:16: квадрат 1:1, 4:5 и 16:9 из того же монтажа (см. «Форматы вывода»).

### Квадрат 1:1, 4:5 и 16:9 (из того же монтажа)

Заказчик просит «ещё квадрат» или «горизонталь для YouTube» — монтаж не переделывается:
`set_format("1:1")` (или `"4:5"`, `"16:9"`), рендер; вертикаль — `set_format("9:16")` и рендер ещё раз.
Без смены настроек — REST `POST /api/clip-plans/{id}/render {"format": "16:9"}` или
`vvf.py render 812 --format 16:9`; в редакторе — «Формат» над кнопкой «Рендерить». Каждый рендер —
отдельный файл в рендерах клипа. Подробно — «Форматы вывода» ниже.

- Кадр 1080×1080 (1:1), 1080×1350 (4:5) или 1920×1080 (16:9), фон холста (`backdrop`) — на весь кадр.
- Слои **не трогай** — они остаются в опорном кадре своего формата разметки (`layers_format`, обычно
  9:16, 1080×1920) и переносятся при рендере и в `view_frame` (app/aspect.py): рамка содержимого (от
  верха самого высокого до низа самого низкого слоя, с ключами `y`) вписывается в новый кадр с полями
  4 % **одним масштабом** на весь ролик (не крупнее 1.25 × высота/1920: 0.70 в квадрате и 16:9, 0.88 в
  4:5). Положение и размеры внутри сцены сохраняются точно: титр не наедет на телефон, если не наезжал
  в 9:16, касания по экрану остаются на кнопках.
- Сцена — слои, что идут вместе по времени; у сцены с другой рамкой (концовка с логотипом) свой центр —
  она встаёт по центру кадра. Фоны во всю ширину (≥ 1060 px) остаются во всю ширину; вспышки
  (прозрачность кончается нулём — взрыв, кольцо касания) рамку не раздувают.
- Камера переносится вместе со слоями — её ключи тоже **не трогай**: центр наезда — та же точка
  содержимого, а слои `followCamera` (телефон, кольца касаний) при наезде целиком остаются в кадре с
  полями 4 %. Ради этого общий масштаб чуть меньше (не больше чем в 1.25 раза; в 574-м клипе 0.578 →
  0.564), а если и так не влезает — zoom ключа слабее; центр сдвигается ровно настолько, чтобы низ и верх
  телефона не ушли за край. Титр (он не едет с камерой) при наезде ложится на верх экрана телефона
  чаще, чем в 9:16 — держи под титрами затемнение, которое проявляется на наездах.
- Типичный промо с телефоном во весь рост выходит в квадрате с масштабом ≈0.57: заголовок 72 px → ≈41 px.
  Хочешь крупнее — делай отдельную вертикальную раскладку под квадрат (короче телефон / меньше этажей),
  а не правь опорные размеры под квадрат: они общие с 9:16.
- Проверка — `get_clip` (`render.format`, `render.frame`), `view_frame` на титрах, сменах сцен и
  концовке (кадр уже нужного формата). Превью в редакторе — тоже в формате клипа (с переносом слоёв).

## Форматы вывода

Сервис рендерит не только вертикаль: **9:16** (1080×1920, как всегда), **1:1** (1080×1080),
**4:5** (1080×1350) и **16:9** (1920×1080) — у любого клипа, с исходником или холста. Реестр —
`app/formats.py` (зеркало для превью и компоновщика — `frontend/src/motion/formats.ts`).

**Как хранится.** `render.format` — формат вывода клипа (нет — 9:16; старое поле `render.aspect`
читается как `format`). `render.layers_format` — в каком формате размечены слои (их опорный кадр;
нет — 9:16). Формат — настройка клипа: `set_format` (агент), `PATCH /api/clip-plans/{id}/render-settings`
с `{"settings": {"format": "16:9"}}` (редактор, который не шлёт `format`/`layers_format`, их не
сбрасывает), разово — `POST …/render {"format": "16:9"}` / `vvf.py render N --format 16:9`.
`get_clip` отдаёт `render.format`, `render.frame` ([ширина, высота]), `render.layers_format`,
`render.layers_ref`.

**Опорный кадр слоёв.** `x`, `y` слоя — доли кадра в любом формате; размеры (кегль, `w`, тени) — px
опорного кадра формата разметки: 9:16 — 1080×1920, 1:1 — 1080×1080, 4:5 — 1080×1350, 16:9 —
1920×1080 (короткая сторона везде 1080: кегль 96 — те же 96 px готового ролика). Слои размечены в
одном формате, рендер в другом — слои и камера переносятся сами (одним масштабом по сценам, см. выше),
в любую сторону, включая 9:16 → 16:9 и 16:9 → 9:16. Размечаешь слои сразу под 16:9 (опорный 1920×1080) —
скажи это: `set_format("16:9", layers_format="16:9")`; иначе слои считаются вертикальными.

**Видео (основа) по форматам:**

| исходник → формат | что делает рендер |
|---|---|
| любой → 9:16 / 1:1 / 4:5 | тот же умный кроп с фокусом (трек `focus`, автофокус), окно — пропорции формата |
| горизонтальный 16:9 → 16:9 | без кропа, scale до 1920×1080 |
| шире 16:9 (21:9) или 4:3 → 16:9 | окно 16:9 с тем же фокусом (у 4:3 срезается верх/низ по `crop_anchor`) |
| вертикальный / квадратный → 16:9 | целиком по высоте на размытой подложке того же кадра (с хромакеем — поля цвета ключа, за ними `backdrop`) |

**Раскладки в 16:9** (в 9:16 / 1:1 / 4:5 — как всегда, геометрия от размера кадра):
`split` (вебка сверху/снизу) → игра на весь кадр, вебка окошком в правом верхнем (`cam_pos: top`) или
правом нижнем (`bottom`) углу; `pip_cam` → окошко в ближайшем углу той же ширины в px, что в
вертикали; `meme` → обычный кадр (горизонтальное видео и так на весь кадр; слои-скриншоты
перекомпонуются); кусок «шире окна» (`fit`) не нужен — широкий план и так целиком. Хромакей и холст —
кадр формата, `backdrop` — на весь кадр.

**Что ещё не по формату.** Перекомпоновка 9:16 → 16:9 ставит монтаж колонкой по центру (масштаб по высоте),
а не раскладывает сцены по горизонтали; хочешь «настоящую» горизонталь — размечай слои в 16:9
(`layers_format`). Проверяй `view_frame` — он уже в формате клипа. Редактор (этап 2A) — в формате клипа:
превью, холст слоёв, окно кропа; слои другой разметки показаны перенесёнными (тот же расчёт, что у
рендера, — frontend/src/motion/reframe.ts), кнопка «Разметить слои в этом формате» сохраняет перенос
и `layers_format`; шаблоны слоёв вставляются под опорный кадр формата разметки. Субтитры, безопасные
зоны, линт, обложки и баннер — тоже по формату (ниже).

### Субтитры, безопасные зоны, обложки (этап 2B)

**Безопасные зоны площадок** — `app/safe_zones.py` (зеркало `SAFE_ZONES` в `frontend/src/motion/formats.ts`),
доли кадра:

| формат | площадки | текст по высоте | по ширине | субтитры не ниже | ещё |
|---|---|---|---|---|---|
| 9:16 | Shorts / Reels / TikTok | 0.10–0.80 (шапка, подпись и кнопки) | не проверяется | 0.82 | как всегда |
| 1:1, 4:5 | лента Instagram / Telegram | 0.05–0.95 | 0.05–0.95 | 0.94 | интерфейса поверх нет, превью режут углы |
| 16:9 | YouTube | 0.05–0.95 | 0.05–0.95 | 0.93 | правый нижний угол (x 0.86–0.985, y 0.78–0.97) — водяной знак канала и длительность на превью |

Зона берётся по формату **разметки слоёв** (`layers_format`: в его опорном кадре стоят слои): её
проверяют `add_layers`/`update_layer`/`get_clip` (текст у краёв, в углу водяного знака, субтитры-слой ниже
зоны — с числом «подними до y≤…»/«сдвинь до x≥…»), линт промо (геометрия в опорном кадре формата),
`get_clip.frame` (`width`/`height` — опорный кадр слоёв, `safe_zone`; слои и рендер в разных форматах — ещё
`render_format`, `render_safe_zone`), `positions` (хук, `text_band`), бренд (логотип, плашка призыва),
шпаргалка ИИ-монтажёра (`motion_reference`). У 9:16 ответы и предупреждения — слово в слово прежние.

**Субтитры (прожиг ASS).** PlayRes — кадр формата. Кегль, обводка и тень — от короткой стороны кадра (как
px слоёв: у всех форматов 1080 — те же px, что в вертикали). Поля по бокам — от ширины: в 16:9 строка не
шире 64 % кадра (поля 346 px), в 1:1/4:5 — 80 px; переносы и караоке-страницы (2 строки) считаются по
этой ширине. Отступ снизу: `sub_pos_pct` — доля высоты кадра формата (разовый рендер в другом формате —
та же доля), без него — отступ стиля в px кадра 1920 переводится долей; и не ниже «субтитры не ниже» из
таблицы. Слой `captions` в 1:1/4:5/16:9 поднимается движком до той же границы. `get_clip.render.subtitle_zone`
— полоса субтитров в долях кадра формата. Превью субтитров (`subtitlePreview.ts`, аргумент `format`) —
те же правила. 9:16 — побитно как раньше (эталоны `tests/test_format_golden*.py`).

**Обложка и баннер.** `compose_cover` рисует титр сразу в опорном кадре формата клипа (16:9 — кегль 150,
строка до 1600 px, в зоне YouTube) и сохраняет JPEG размера кадра: 16:9 — 1920×1080, превью YouTube.
`POST /api/covers` принимает `format` или `clip_plan_id` (без них — 1080×1920, как всегда); рендер всё
равно подгоняет обложку под кадр. Баннер — доля высоты кадра формата, как в вертикали; вне 9:16 — не шире
90 % кадра.

**Раскладка стрима.** Вне вертикали px раскладки (`gap`, `border.width`) — по короткой стороне (рамка 6 px
в 16:9 — 6 px); полоса вебки split в 1:1/4:5 — во всю ширину кадра формата (`facecam_warnings` считает
обрез по ней), в 16:9 полосы нет (окошко в углу). `framing.window_w` в `get_clip` — окно формата клипа.

**Заготовка промо (`build_app_promo`) по форматам — решение.** 9:16 — как всегда; 1:1 и 4:5 — заготовка
размечает слои в опорном 9:16 (`layers_format` 9:16 — инструмент ставит его сам, если своих слоёв нет), при
рендере они переносятся в кадр формата одним масштабом (ответ называет это в `format`). **16:9 — честный
отказ** с объяснением: приёмы эталонов (телефон во весь рост, титр над ним, наезд на кнопку) держатся на
высоком кадре, а горизонтальная раскладка (телефон сбоку, титры рядом, финал по центру) — отдельная
работа, не втиснутая в заготовку. Что делать: собрать в 9:16 и `set_format("16:9")` (колонка по центру),
или вручную слоями с `layers_format` 16:9.

### ИИ, анализ и публикация по форматам (этап 2C)

- **ИИ-монтажёр** (чат редактора, `app/ai/editor_agent.py`) берёт формат из клипа на каждом вызове модели:
  кадр W×H, опорные px разметки (`layers_format`), правила раскладки (16:9 — хук сверху, субтитры снизу,
  титры/мемы/телефон в боковой трети, вебка окошком в углу; 1:1 и 4:5 — компактнее по высоте). Слои
  размечены в другом формате — он знает, что они перекомпонуются сами, и их не трогает; слоёв нет —
  сначала `set_format(fmt, layers_format=fmt)`. Формат выбирает владелец: `set_format` без просьбы не
  зовётся. Клип без `format` — промпт слово в слово прежний (снимок `tests/fixtures/editor_prompt_9x16.txt`).
  `get_motion_reference(format?)` и инструкции MCP — кадр из формата клипа.
- **Анализ и выбор моментов**: `POST /api/sources/{id}/analyze {"format": "16:9"}` (или настройка приложения
  `analysis_format`; нет — 9:16, запрос модели прежний). Другой формат дописывает модели блок OUTPUT FORMAT:
  16:9 — обычное видео, не шортс, клип до `LANDSCAPE_MAX_CLIP_SECONDS` (настройка `landscape_max_clip_sec`;
  по умолчанию прежние 180 с, «до нескольких минут» — задать больше); 1:1/4:5 — те же короткие ролики для
  ленты. ✨ выбор лучших (`ai-pick`, `format?`) и 🤖 ИИ-монтаж (по формату клипа) — та же логика длины.
- **Фокус**: `app/formats.focus_needed` — у 16:9 из горизонтального исходника (и вертикального — он
  целиком на подложке) фокус не нужен: `auto_focus` отвечает `focus_needed: false`, анализ не просит
  трек фокуса. 1:1/4:5 — окно своей пропорции (подсказка Gemini в `vlm_focus`/`subject_box` называет формат).
- **Публикация** (`app/publish_format.py`): формат — по размеру готового файла клипа. YouTube: 16:9 —
  **обычное видео** (из заголовка/описания убирается `#shorts`, горизонтальная обложка клипа ставится
  миниатюрой), 9:16/1:1/4:5 — Shorts, как раньше. TikTok: 16:9/1:1/4:5 публикуются с предупреждением
  (ждёт вертикаль, покажет с полосами). Instagram: 9:16 — Reels, 1:1/4:5 — пост в ленту, 16:9 — в ленту
  с предупреждением (Reels только вертикальные). Проверка до публикации — `GET /api/clips/{id}/publish-check?targets=1,2`
  (`publish_as`: shorts | video | reel | feed | tiktok, `warnings`); `posts-batch` отвечает `format_warnings`.
  ✨ метаданные (`publish-meta`) у 16:9 пишут заголовок/описание обычного ролика YouTube, без `#shorts`.

## Промо приложения: запись экрана в телефоне

Промо приложения (Collabika и т.п.) собирается целиком в сервисе: записи экрана в корпусе телефона,
нарезка по 1–3 с, свайпы, наезды — на пустом холсте.

### Заготовка одним вызовом: `build_app_promo`

Сильная основа по приёмам эталонных промо (клипы 574, 579; модуль `app/promo_scaffold.py`) — сначала она,
потом точечные правки; слоями с нуля промо не собирают. На клипе-холсте (`create_canvas_clip`):

```json
{"spec": {
  "brand": {"accent": "#FF6A1F", "dark": "#0b1018", "font": "Nunito"},
  "hook": ["Ищешь коллаб?", "Хватит ждать.", "Свайпай."],
  "scenes": [
    {"asset_id": 147, "from": 0, "to": 5, "title": "Листай VTuber'ов — свайпом", "focus": {"x": 0.5, "y": 0.55}},
    {"asset_id": 148, "from": 0.3, "to": 4.4, "title": "Открой анкету", "focus": {"x": 0.5, "y": 0.95}},
    {"asset_id": 149, "from": 1, "to": 7.6, "title": "Зови на коллаб — в пару тапов",
     "focus": {"x": 0.5, "y": 0.86}, "window": {"x": 0.04, "y": 0.32, "w": 0.92, "h": 0.3}, "climax": true},
    {"asset_id": 150, "from": 0.5, "to": 8, "title": "Тебя позвали? — Прими", "focus": {"x": 0.5, "y": 0.8}},
    {"asset_id": 151, "from": 0, "to": 6, "title": "Бесплатно — в Telegram", "focus": {"x": 0.5, "y": 0.9}}
  ],
  "end": {"logo_asset_id": 152, "lines": ["Старт 1 ноября, 19:00 МСК"], "cta": "t.me/Collabikabot",
          "sub": "Регистрация открыта"},
  "music": {"track_id": 26}
}}
```

| поле | что это |
|---|---|
| `duration?` | 20–40 с; не задано — по длинам сцен. Холст подгоняется по сетке долей |
| `brand` | `accent` (обязателен), `text`, `dark`, `font` (по умолчанию Unbounded), `weight` |
| `hook` | 1–3 удара по 1–3 слова — каждый на свою долю, крупно (110–140 px) над телефоном первой сцены |
| `scenes[]` | 1–6 сцен: `asset_id` записи, `from`/`to` — секунды записи; `title` 2–6 слов (« — » делит на строку и акцент); `focus {x, y, t?}` — доли экрана записи, куда наезд и касание (`t` — секунда нажатия в записи: она встанет на долю наезда); `window {x, y, w, h}` — окно записи (доли её кадра) с результатом; `climax: true` — одна |
| `end` | `logo_asset_id`, `lines` (дата/оффер, до 2), `cta` (ссылка на плашке), `sub?` |
| `music` | `{track_id, start_sec?}` или `null`; bpm, `energy_start_sec`, `drop_sec` берутся из библиотеки |
| `background?`, `variant?` | фон холста (как `set_backdrop`); другая раскладка поз |

Что делает (Collabika выше, 122 BPM, доля 0.49 с): 0–3.9 с хук — три удара на долях 0/2/4, телефон первой
сцены въезжает снизу, последний удар акцентом со вспышкой и кольцом; 3.9–23.6 с пять сцен по долям — телефон
по центру крупно → слева → справа (наклон ±7°, въезд-свайп со своей стороны, выезд перед следующей), наезд
камеры до 1.3× на `focus` на сильной доле с кольцом касания (глубина подобрана, чтобы корпус не уходил за
кадр), титр сцены над телефоном с затемнением; 13.8 с — кульминация на первой доле такта: окно записи
(crop `window`) с ударом-наездом, вспышка, кольцо, частицы за окном, бас-дроп; 23.6–27.5 с финал — логотип с
частицами, строки, плашка CTA с пульсом и кольцом; тихие звуки (вжухи на свайпах, хлыст на окне, райзер в
хук, киношный вжух в финал, поп на плашке); музыка — дроп трека на кульминацию, иначе с `energy_start_sec`.
Результат проходит проверку слоёв и линт промо без предупреждений (~46 слоёв, ~22 ключа камеры).

Все слои заготовки — с именем «promo: …»: повторный вызов заменяет только их (свои слои остаются), камеру —
целиком. `dry_run: true` — план без применения. Ответ: число слоёв, сцены по секундам, кульминация, финал и
`next` — на каких секундах смотреть `view_frame` и что подстроить.

### Вручную (правки поверх заготовки)

Без обещаний: суммы начислений, бонусов и сроки («+100 ✦ за новость») в титры и счётчики не выносим,
даже если бриф заказчика их разрешает (владелец убрал их из промо VTubika News) — говорим качественно
(«получаешь баллы»), а такие строки внутри записи закрываем плашкой цвета фона приложения.

1. Холст: `create_canvas_clip(duration: 20, background: "aurora", title: "Промо")` — клип без исходника
   на анимированном фоне (см. «Пустой холст»).
2. Записи в библиотеку: `vvf.py asset rec.mp4 -l "Экран задач"` (любой размер, до 300 МБ) или
   `upload_video` (base64 до 40 МБ); запись уже загружена проектом (`vvf.py upload`) —
   `add_video_from_source(source_id, start, end)`. Ответ — `asset_id`, `duration_sec`, размер.
3. Слои `video` с `props.device: "phone"` — по слою на кусок записи.

```jsonc
// add_layers: три куска записи (монтаж ≈ 2 + 1.8 + 2.5 с): свайп между экранами, наезд, заголовок НАД телефоном
[
 {"type":"video","name":"Экран: вход","start":0,"end":2,"x":0.5,"y":0.6,"track":1,
  "props":{"asset_id":41,"from":3.2,"w":600,"device":"phone","deviceColor":"#2c2c2e"},
  "in":{"type":"slideUp","duration":0.45},"out":{"type":"none"},
  "keys":{"x":[{"t":1.65,"v":0.5,"ease":"inCubic"},{"t":2.0,"v":-0.5}]},          // свайп: уезжает влево
  "shadow":{"color":"#000000","blur":70,"x":0,"y":34,"opacity":0.55}},
 {"type":"video","name":"Экран: лента","start":1.65,"end":3.5,"x":0.5,"y":0.6,"track":2,
  "props":{"asset_id":41,"from":11,"w":600,"device":"phone"},
  "keys":{"x":[{"t":0,"v":1.5,"ease":"outCubic"},{"t":0.35,"v":0.5}]},             // …следующий въезжает справа
  "in":{"type":"none"},"out":{"type":"none"},
  "shadow":{"color":"#000000","blur":70,"x":0,"y":34,"opacity":0.55}},
 {"type":"video","name":"Экран: кнопка (наезд)","start":3.5,"end":6,"x":0.5,"y":0.6,"track":1,
  "followCamera":true,                                                            // наезд — камерой (ниже)
  "props":{"asset_id":42,"from":0.5,"speed":1.5,"w":600,"device":"phone"},
  "in":{"type":"pop","duration":0.3},"out":{"type":"fade","duration":0.25},
  "shadow":{"color":"#000000","blur":70,"x":0,"y":34,"opacity":0.55}},
 {"type":"text","name":"Заголовок","start":0.2,"end":6,"x":0.5,"y":0.12,"track":3,  // над корпусом (верх ≈ 0.25)
  "props":{"text":"Задачи — в одном месте","size":64,"weight":900,"maxWidth":900,"backdrop":true},
  "in":{"type":"rise","duration":0.5}}
]
// set_camera: наезд на кнопку — телефон с followCamera едет с камерой, заголовок стоит
// [{"t":3.8,"zoom":1},{"t":4.6,"zoom":1.3,"x":0.5,"y":0.62,"ease":"inOutCubic"},{"t":5.6,"zoom":1.3,"x":0.5,"y":0.62}]
```

- **Время файла**: в момент `start` слоя виден кадр записи на секунде `from`, дальше
  `from + (t − start)·speed` (`speed` 0.25..4). Запись кончилась: `freeze` (по умолчанию) держит
  последний кадр, `loop: true` — снова с `from`, `freeze: false` — тёмный экран.
- **Нарезка = несколько `video`-слоёв подряд** (конец одного = начало следующего, одна дорожка) с разными
  `from`. Склейка жёсткая (`in`/`out` `none`) или с въездом `slideUp`/`slideLeft`/`pop` 0.25–0.35 с.
  Один длинный кусок без склеек выглядит как скринкаст — режь по 1–3 с на действие.
- **Свайп между экранами** — ключи `x` слоя: старый телефон уезжает влево (0.5 → −0.5 за ~0.35 с,
  `inCubic`), следующий слой на дорожке выше въезжает справа (1.5 → 0.5, `outCubic`) — слои перекрываются
  на время свайпа. **Скролл** внутри неподвижного телефона — окно `crop` и ключи `cropY`: нужна запись
  (или скриншот) выше экрана; окно под пропорции экрана `crop.h` = (ширина файла / высота файла) · 19.5/9
  (меньше — экран телефона станет ниже). Обычная запись экрана свайпы и скролл уже содержит — просто
  правильный `from`.
- **Наезд** — камера (`set_camera`, zoom 1.2–1.35 на кнопку) + `followCamera: true` у телефона и колец
  касаний: на холсте камера двигает основу под фоном и слои с `followCamera`, титры и фон стоят
  (параллакс). Можно и ключами `scale`/`y` самого слоя. Проверь `view_frame` на пике наезда: корпус в
  кадре (иначе предупреждение «за краем кадра»), заголовок, под который заезжает телефон, — с `backdrop`.
- **Строка статуса** — в записи нет своей (запись приложения/эмулятора начинается с шапки) —
  `props.statusBar: true`: полоса «9:41 · связь · батарея» над записью, островок в ней. Без `statusBar`
  у `video` островка нет (он лёг бы на шапку приложения); `island: true` — вернуть явно.
  `statusBarColor` — цвет полосы (белая — значки чёрные), `screenGlare: true` — блик стекла.
- **Стоп-кадр** — `props.hold: true`: весь слой держит кадр секунды `from` («замереть на экране оплаты»,
  подпись поверх). Рендер режет один кадр.
- **Заголовок над телефоном при наезде** — у текста `props.backdrop: true` (или `{opacity: 0.7, spread: 120}`):
  мягкое затемнение-градиент за буквами — телефон заезжает под титр, а титр читается.
- **Кульминация / итог** — один слой `particles` вместо десятков звёздочек: `{"type":"particles","start":5.6,
  "end":7,"x":0.5,"y":0.45,"track":4,"props":{"kind":"burst","count":120,"colors":["#ffd400","#ffffff"],
  "spread":420,"glow":true}}`; `sparkle` — мерцание вокруг (держи весь кусок), `confetti` — финал, `rise` —
  искорки вверх под CTA. Символы `✦ ★ ♥ → ✓` прямо в тексте можно — рисуются векторно цветом текста.
- **Пределы**: до 200 слоёв в клипе (сверх — `add_layers` откажет и скажет, сколько осталось), 120 ключей
  камеры, 200 точек на свойство. Предупреждение «перегруз ≤ 3 слоя графики» не считает фон и декор:
  фигуры, частицы, `behind`, полупрозрачные картинки во всю ширину, а на холсте — любые картинки/видео
  во всю ширину и телефоны (`device`) — это сама сцена промо. Пороги — по формату разметки слоёв
  (`app/safe_zones.LINT_LIMITS`): 9:16/1:1/4:5 (телефон) — кегль ≥ 44 (лучше 56), графики ≤ 3; 16:9
  (YouTube/презентация) — кегль ≥ 28 (лучше 36), графики ≤ 5, кегль финала ≥ 32. В 16:9 сцена-комбо
  «телефон + окно-медиа» (вместе ≥ 60 % жизни короткого) — не «переход сцен без разведения»: нахлёст
  намеренный, мягкая подсказка только если окно и телефон перекрыты больше чем на 60 %.
- **Корпус** — `device: "phone"`: тёмный металл с бликом по краю, узкая рамка, кнопки, «островок»
  (`island: false` — без него), цвет `deviceColor` (`#2c2c2e` чёрный титан, `#8a857c` натуральный,
  `#d9d6cf` белый, `#2f3b4c` синий). Размеры корпуса — от `w` (ширина экрана); экран — пропорции
  записи (или окна `crop`). Тень — силуэт корпуса.
- **Запись экрана — немой `video`** (без `audio`): музыка — `set_music`, акценты — слои `audio`.

### Сведение: audio_mix_report, auto_mix, set_mix

Агент не слышит ролик — **меряй сведение**. `audio_mix_report` раскладывает звук клипа на стемы так, как
их сведёт рендер (голос-слои / звук исходника / музыка с ключами, ducking и sidechain / звуки слоёв /
звук видео-слоёв) и меряет ffmpeg `ebur128`: LUFS и true peak каждого стема, short-term по времени, и
главное — **голос против музыки только там, где говорят** (`voice_vs_music.diff_db`: норма ≥ 12 дБ, цель
15–18), звуки поверх слов (`voice_vs_sfx.masking_at`, `layers[].excess_db`), итог ролика −14 LUFS /
≤ −1 dBTP (по свежему рендеру — `final`, иначе прогноз финального прохода — `predicted`), клиппинг,
дыры тишины. `verdicts` — по-русски, с поправкой и готовым вызовом (`suggest`). То же — проверка
`audio_mix` в `lint_clip` (и в карточке одобрения автопилота).

- `auto_mix(target_lufs −14, music_under_voice_db −18, duck_db −10, sfx_under_voice_db −6, dry_run?)` —
  громкость трека (`mix.music_db`), ducking на каждую фразу (`audio.music_duck`, атака 0.12 / отпускание
  0.3 с, sidechain выключается), каждый звук слоя под голос (`mix.layer_gains`), звук видео-слоёв фоном,
  цель LUFS (`mix.target_lufs`). Считает от исходной громкости — повтор не накапливает. Ответ: `changes`,
  `before`/`after` (голос над музыкой, LUFS, пик, предупреждения). Потом — рендер и снова отчёт.
- `set_mix(music_db, sidechain, duck_attack, duck_release, groups {voice, sfx, music, video}, layer_gains
  {id: дБ}, target_lufs, reset)` — те же ручки руками; null снимает поле.
- Роль звука слоя — `props.role` (`voice` / `music` / `sfx` / `ambience`); нет — по имени («Озвучка»,
  «Голос», «Реплика…» — голос; «Музыка», «Трек» — музыка) и длине (длинная дорожка — музыка).
  Слой `audio` с файлом без `end` живёт длину файла (раньше — 3 с); голос короче файла — предупреждение
  add_layers/update_layer и находка `lint_clip` voice. Озвучку своим текстом ставит `add_voiceover`.
- Объяснялка и ИИ-видео зовут `auto_mix` после сборки сами (`AUTO_MIX`, по умолчанию вкл).
- Цифры и как читать отчёт — [guides/sound-design.md](guides/sound-design.md) «Сведение».

### Звуковые эффекты: цепочки, авто-звуки, кроссфейд

- `audio_fx_reference` — виды эффектов с параметрами и пределами, 22 пресета, где применять.
- `set_audio_chain(target layer|voice|music, layer_id?, chain [{fx, …}] | preset, append?)` — цепочка
  по порядку: `eq` (low_cut, high_cut, low, presence, high, bands), `highpass`/`lowpass` (свип `to` за
  `sweep_start..sweep_end`), `compressor`, `deesser`, `gate`, `denoise`, `reverb` (room/hall/plate/cave,
  mix), `delay`, `pitch` (полутона, длина та же), `speed`/`tempo` (только у слоя), `stereo`, `distortion`,
  `bitcrush`, `tremolo`, `reverse` (только у слоя), `gain`, `legacy` (эффекты `set_audio_fx`). Голос:
  у холста — слои-голос, у клипа с исходником — весь звук исходника (после распознавания субтитров, до
  музыки). У слоя — `props.fx` (`add_layers`/`update_layer` тоже принимают).
- `set_audio_fx` — `fx: "chain"` + `chain`/`preset`: любая цепочка на отрезке звука исходника.
- `auto_sfx(on [cuts, badges], riser_at [t], impact_at [t], dry_run?)` — вжухи на склейках, «поп» на плашках,
  райзер к моменту, удар — **только записи пака freesound** (нет пака — ничего, синтетики нет); слои
  `asfx_*`, повтор заменяет.
- `audio_crossfade(from_layer, to_layer, duration)` — наплыв двух звуковых слоёв.
- Превью редактора эффекты не играет — `listen` или рендер. В редакторе: инспектор звукового слоя —
  «Роль» и «Эффекты»; вкладка «Звук» → «Сведение и эффекты».

### Звук слоёв: эффект, дорожка, звук видео

- **Эффект** — слой `audio` без `mode` (или `mode: "effect"`): сервис сам ставит громкие места звука на
  10 дБ тише голоса клипа; `volume` 0..1 — только тише (больше 1 схема срежет до 1 и скажет; раньше схема
  пускала 2, а рендер молча резал). Так бум/свист никогда не перекроет речь.
- **Дорожка** — `audio` с `mode: "track"` (песня, звук чужого ролика, подложка): без автоподгонки,
  громкость = `volume` 0..2 × `gain_db` −30..+12 (вместе не громче +12 дБ), края с фейдом 15 мс (нет щелчка).
  Общую громкость ролика всё равно выравнивает финальная нормализация клипа (−14 LUFS).
- **Звук видео** — у слоя `video` `props.audio: true` (+ `volume` 0..2 / `gain_db`): звук файла входит в микс
  рендера дорожкой, ровно с той секунды, что и картинка (`from`, сдвиг на `start`, `speed` через atempo,
  `loop` — по кругу от `from`). Тишина: `hold` (стоп-кадр), `speed` вне 0.5–2, за концом файла без `loop`.
  Отдельный `audio`-слой со звуком того же ролика (wav, вынутый ffmpeg'ом) больше не нужен. Без `audio` —
  немое, как раньше: старые клипы не меняются. В превью редактора видео-слой звучит только с
  `audio: true` и включённым звуком превью; в инспекторе — «Звук видео», у звука — «Дорожка».
- Пример мема (клип 582): ролик и припев — два `video`-слоя со звуком, окно припева — `auto_crop_layer`:

```json
[
  {"id": "kid_video", "type": "video", "start": 0, "end": 24.5,
   "props": {"asset_id": 199, "w": 1080, "audio": true}},
  {"id": "chorus_video", "type": "video", "start": 24.5, "end": 43.27,
   "props": {"asset_id": 201, "from": 0.73, "w": 1080, "audio": true, "gain_db": -6}}
]
```

  затем `auto_crop_layer("chorus_video")` (окно 9:16 и ключи `cropX` по планам) и `set_end_hold(0)`.
- Проверка «не закрывай видео» на холсте не действует; на обычном клипе видео-слой — такая же
  «картинка» (≤ 40 % кадра). Проверяй `view_frame` — кадр рисуется с нужным кадром записи.
- В редакторе: «Мемы и картинки» → «📤 Своя картинка / видео» — видео сразу встаёт слоем в телефоне;
  шаблон «Запись экрана в телефоне» (категория «Промо»).

### Чек-лист промо и предупреждения линта

Проверочный прогон Gemini (клип 575) собрал промо новыми инструментами, но слабее эталона (клипы 572/574):
заголовки шагов легли на экран телефона, логотип финала влетел поверх не ушедшего телефона, ссылка в
финале бледная, хук висел все 18 с, музыка шла с тихого вступления. Перед отчётом:

1. **Хук 2–4 с**, дальше заголовки шагов **над** телефоном: верх корпуса y ≈ 0.22–0.25 (телефон w 580–600
   на y ≈ 0.6), заголовок y ≈ 0.10–0.14 с `props.backdrop` — не на экране (он закрывает интерфейс).
2. **Наезд** — `set_camera` + `followCamera` у телефона; `view_frame` на пике наезда — корпус в кадре.
3. **Сцены разводи**: телефон уходит (`end`/выезд) до входа логотипа; вместе внахлёст — не дольше 0.3 с.
4. **Финал ≥ 3 с**: логотип, дата **и время** («1 ноября, 19:00 МСК»), плашка CTA (`shape` rect или `text`
   с `bg` акцентного цвета) и ссылка ≥ 44 px (лучше 56) белым/контрастным — не цветом пятен фона.
5. **Музыка** — `list_music` → `set_music(start_sec=energy_start_sec)`, а не с тихого вступления.
6. `view_frame` на 3–4 ключевых секундах (хук, шаг, пик наезда, финал) и исправь предупреждения.

Предупреждения (`get_clip`, `add_layers`, `update_layer`; не ошибки) — на холсте или когда в клипе есть
телефон (`device: "phone"`); на обычных клипах со стримов эти правила молчат:

| Предупреждение | Когда | Что делать |
|---|---|---|
| `титр … на экране телефона` | текст закрывает экран телефона больше чем на 15 % своей площади дольше 0.3 с (с затемнением `backdrop` на наезде ключом `scale` — можно; на наезде камерой `followCamera` — нет) | поднять титр: в ответе `y ≤ …` (зазор ≥ 24 px от верха корпуса) или уменьшить/опустить телефон; на наезде камеры — меньше `y` камеры или `zoom` |
| `… за краем кадра на N %` | телефон/крупная картинка по ключам `x`/`y`/`scale` (и камере у `followCamera`) выходит за кадр больше чем на 12 % площади; въезд/выезд ≤ 0.5 с у краёв слоя и растворение не считаются | меньше `scale`/zoom, сдвинуть `x`/`y` |
| `… вместе и внахлёст … переход сцен без разведения` | телефон и другая крупная сцена (картинка ≥ 40 % ширины, логотип) видны вместе > 0.3 с с пересечением > 25 % меньшей | раньше `end` (выезд) первой или позже `start` второй; окно записи (`crop` той же записи) поверх своего телефона — не нахлёст |
| `в финале шрифт N px` / `контраст …` / `сольётся` | текст последних 4 с мельче 44 px (16:9 — 32), контраст к основе фона < 3:1 (к своей плашке < 2.5:1) или цвет как у пятен фона | крупнее, белый/яркий, плашка `bg` |
| `хук … висит N с поверх M смен сцен` | текст с первых 0.5 с живёт > 6 с, а под ним меняются сцены | хук 2–4 с, дальше заголовки шагов |
| `Музыка: первые N с музыки тихие` | трек играет с тихого вступления (`energy_start_sec` трека дальше `music_start_sec`) | `set_music(start_sec=energy_start_sec)` |
| `пустой кадр A–B с: нет слоёв — проверь, применились ли последние пачки` | на холсте дольше 1 с не видно ни одного слоя, кроме фона (учитываются `start`/`end`, половины `in`/`out`, ключи `opacity`/`scale`, выезд за кадр; частицы и субтитры не считаются) | проверить `skipped` последнего `add_layers`, дослать пропущенные слои или продлить сцену |
| `нет финала: в последних 4 с …` | промо с телефоном: в последних 4 с ни картинки-логотипа (`image` без `device`), ни текста/плашки `callout` со ссылкой или призывом | финал ≥ 3 с: логотип, дата, плашка CTA и ссылка |

`add_layers` применяет пачку частично (прогон 578: финал из 9 слоёв отклонили целиком из-за одного
`sfx:freesound/success.ogg`, агент не повторил — ролик кончился пустым фоном). Битый слой (неизвестный
`sfx:`/`sticker:`, нет файла `asset_id`, неверный тип, неверные значения) пропускается, остальные встают;
ответ — `partial: true`, `applied: "применено N из M"`, `skipped` — причина по каждому `layers[i]` и как
исправить (для неверного звука — 5 похожих по написанию из паков, difflib). Ни один слой не прошёл или
пачка превышает лимит слоёв клипа — ошибка целиком, как раньше. Перенос строки в тексте — настоящий `\n`
в JSON; литеральные «\n», «\\n», «\N» в `text`, подписях счётчика, плашки и графика нормализация
превращает в перенос («\t» — в пробел), иначе капс рисовал «\N» прямо в кадре.

Телефон на холсте — сама сцена, в «перегруз ≤ 3 слоя графики» не считается (на смене сцен их два).

## Бренд (повторяющийся заказчик)

Когда роликов для одного заказчика много (реклама магазина VTuber-моделей и т.п.), их стиль
задан **брендом**: шрифт, цвета (текст, акцент, плашка), логотип, вид субтитров и хука,
концовка-призыв (`cta`: текст, адрес, сколько секунд), трек, фон за персонажем, политика
эффектов (`none` / `minimal` — не больше двух). Бренды заводит и правит владелец
(Настройки → Бренды, `/api/brands`); агент их только смотрит (`list_brands`) и применяет.

`apply_brand(brand_id)` (REST: `POST /api/clip-plans/{id}/apply-brand {brand_id}`):

- перекрашивает все слои `captions` (стиль, шрифт, цвет; звучащее слово — акцентом, выделенные слова —
  вторым цветом бренда `colors.highlight` или контрастным к звучащему: не тем же акцентом, иначе
  подсветки не видно)
  и хук (`auto_hook` или первый текст в первые 3 с); текст и тайминг не трогает. Слоя субтитров
  нет, а речь есть — ставит свой `brand_caps`;
- ставит логотип маленьким в верхнем углу — после хука и до призыва, видео не закрывает;
- ставит призыв на последние `cta.duration_sec` **готового** ролика (с учётом вырезов) — над
  субтитрами, мимо героя, если его рамка известна; на зелёнке плашка уходит за персонажа
  (`behind`), текст — поверх; у бренда с `cta.style: "banner"` — концовкой-баннером (см. «Концовка-баннер»);
- включает трек бренда, ставит фон за персонажем (и под видео раскладки meme) — анимированный в цветах
  бренда, снимает лишние эффекты по политике.

Применяй **после** монтажа (автомонтаж, хук, вырезы, подрезка): бренд красит то, что есть.
Повтор безопасен — слои бренда (`brand_*`) снимаются и ставятся заново, дублей нет; поменял
концовку или вырезы — просто примени ещё раз. Ctrl+Z откатит одним шагом.

После — проверь: `view_frame` на концовке (время — в `check` ответа): призыв читается и не
лежит на лице; при нужде `update_layer brand_cta {y}` (на зелёнке — и `brand_cta_plate`; повторный
`apply_brand` вернёт место по умолчанию). И `view_frame` в середине — логотип не
спорит с титрами. Предупреждения ответа (`warnings`) — читай: нет логотипа/трека, призыву не
нашлось места.

## Проекты, правила, гипотезы

**Проект** — несколько источников одного стрим-канала, сериала или промо под одной крышей
(`app/projects.py`, в интерфейсе — страница проекта `/p/:id`; источник в интерфейсе называется «видео», `/v/:id`). Не путай слова: в остальных
инструментах источника аргумент — `source_id` (`list_projects`), а `project_id` там его старое имя (оба и разные — отказ); у инструментов ниже `project_id` —
проект-серия (`list_channel_projects`). Вместо него всегда можно дать `source_id` — возьмётся проект
этого источника; `list_projects` показывает его в `channel_project_id`.

- **Когда читать бриф.** Перед нарезкой нового источника и перед названиями/описаниями —
  `get_project_brief(source_id=…)`. Там лор (кто есть кто, арки, шутки, запретные темы), активные
  правила владельца (проекта и глобальные; `needs_review` — правило под вопросом, уточни),
  `covered` — что уже нарезано (секунды источника: не режь те же моменты второй раз) и гипотезы.
  В брифе ещё `facts` (что владелец просил запомнить) и `memes` (мемы, которые он выбрал): это тот же список, что
  владелец видит и правит на вкладке «Лор и правила → Что агент знает». Сказал новое о проекте одной фразой —
  `remember_fact(text, quote)`, «забудь» — `forget_fact(fact_id)`; убранное владельцем второй раз не записывается.
  Заметил сам, изучая стрим: `note_observation(source_id, text, quote)`. Владелец видит «агент заметил, не подтверждено»
  и подтверждает или убирает одним нажатием; в `get_project_brief` это поле `noticed`, не `facts`. Подтвердить может
  только он. Не уверен, кто или что это, — спроси `add_stream_questions` с `level: project`.
  Узнал новое о проекте (новый персонаж, шутка, арка) — `update_project_brief(patch)`, только то,
  что видел или слышал; элемент дополняется по имени/названию, `_delete: true` — убрать.
- **Вопросы по стриму и мемы.** Посмотрел стрим и чего-то не понял — не гадай: `add_stream_questions(source_id, questions)` с вариантами ответа, `add_meme_choices(source_id, moments)` с 2–4 вариантами мемов (`list_meme_catalog` — ручной список шаблонов без реальных людей; у шаблонов нет открытых лицензий, это решение владельца). Владелец отвечает на вкладке «Вопросы» проекта. Перед отбором читай `list_stream_answers(source_id)`: ответы и `asset_id` выбранных мемов (то же в `get_project_brief(source_id=…)`, поле `stream_answers`). Уровень вопроса: `level: project` пишет ответ в бриф проекта, `level: video` остаётся у этого стрима, `level: clip` с `clip_id` у одного клипа (старые `scope: channel` и `scope: stream` тоже понимаются). Владелец может поправить уровень на карточке, ответ переедет сам.
- **Пауза монтажа.** Порядок: посмотри стрим, спроси, дождись ответов, потом режь. Пока на вопросы видео нет ответов, `create_clip` (и новая версия клипа), `analyze_source`, `make_compilation`, `auto_edit`, `suggest_cuts`, `apply_cuts`, `trim_piece`, `add_video_from_source` отказывают и называют открытые вопросы; те же действия по токену через REST (`manual-clips`, `analyze`, `compilation`, `auto-edit`, `cuts/*`, `ai-pick`, `ai-montage-batch`) отвечают 409. `optional: true` у вопроса не держит монтаж, мемы тоже. Вопрос про проект держит только видео, откуда задан, вопрос про клип только этот клип. Снять паузу может только владелец кнопкой «Монтировать без ответов» на странице видео; вопрос, заданный после кнопки, снова ставит на паузу. Отвечать и менять уровень по токену нельзя (403). Правки владельца руками в браузере, рендер и «Смотреть монтаж» пауза не трогает.
- **Правила из ответов владельца.** Владелец сказал «так не делай» / «вот так лучше» — сразу
  `add_rule`: `text` коротко и повелительно, `kind` do / dont / preference, `quote` — **дословная
  цитата**, `said_at` — дата сообщения, `origin` tg / ui, `origin_ref` — id сообщения. Дубль не
  запишется — вернётся существующее. Противоречит действующему («брать политику» против «не брать
  политику») — не запишется, вернётся `question`: спроси владельца и повтори с `replaces=[id]`
  (старое станет superseded) или `force: true`. «Пересмотрел, старое не работает» —
  `revoke_rule(rule_id, reason, quote)`: правило уходит в историю, в бриф больше не попадает.
  Не выдумывай правила за владельца и не записывай свои догадки — для них гипотезы.
- **Гипотезы.** Заметил закономерность — `add_hypothesis`: утверждение, `group` (тег клипа или
  условие по признакам монтажа: `{feature: "hook_title", op: "==", value: true}`), `metric`
  (views, views_per_day, like_rate, avg_retention…), `min_n`. Клипы группы помечай `tag_clip`.
  `evaluate_hypotheses` сравнивает медианы группы и остальных; пока клипов с числами меньше
  `min_n` — «мало данных», выводов не делай. Подтвердилась (`suggest_rule`) — предложи владельцу
  правило и после его «да» — `add_rule(hypothesis_id=…)`. Правило из гипотезы, которую цифры
  перестали подтверждать, само получит `needs_review` — покажи владельцу.
- **Статистика.** `get_project_stats` — публикации сервиса и выложенное руками
  (`add_manual_publication`: ссылка, клип, числа; YouTube/TikTok числа подтянутся сами,
  Instagram — только вручную).
- **Референсы.** Примеры стиля от владельца — вкладка проекта «Референсы» (`app/references.py`): чужие ролики,
  картинки, звуки и страницы, у каждого заметка «что взять» (`note`) и быстрые теги (темп, склейки, подписи, цвет,
  переходы, звук, музыка, сюжет, крючок); `pinned` — главный, это стиль проекта (в чате проекта он уже в промпте).
  Перед монтажом в проекте с референсами — `references_list(project_id)`, потом `reference_get(reference_id)`:
  лист кадров (по кадру на план) и числа — склеек в минуту и кривая темпа, BPM, сколько склеек в долю против
  случайного, удары звука, вспышки, палитра. Надписи сервис не распознаёт: `reference_get(reference_id, keyframe=n)` —
  кадр крупно, читай глазами; `detail: true` — подробный разбор. Ссылку владельца — `reference_add(project_id, url,
  note)` (скачивание тем же yt-dlp и прокси, разбор фоном). Бери приёмы, чужие кадры и музыку не переиспользуй.

## Автопилот канала: одобрение, расписание, чат проекта

Полный цикл — плейбук `get_playbook("autopilot")` (`docs/playbooks/autopilot.md`), код — `app/autopilot.py`.

- **Без approved ничего не публикуется.** Готовый клип — `submit_for_approval(clip_id, title, description,
  tags, platforms?, when?)`: карточка владельцу в «Одобрение» (и в Telegram, если подключён бот сервиса).
  Сам задания публикации не создавай: прямые `POST /api/clips/{id}/posts` по токену получают 403. Исключение —
  настройка проекта «Публиковать самому»: сразу в расписание на выбранные владельцем аккаунты, с записью в ленту.
- **Что разрешено в проекте** — `get_agent_settings(project_id)` (то же поле `agent_settings` в `get_project_brief`).
  Ждать ли ответов на вопросы, останавливаться ли на списке клипов (правка черновика из анализа, который владелец не
  выбрал ★, отказывает: 409 по токену, `paused: "clip_list"` у инструмента), сколько тратить без подтверждения,
  можно ли публиковать самому. Меняет только владелец (раздел «Как работает агент» на вкладке «Автопилот»); по токену 403.
  Отказ называет настройку: перескажи её владельцу, не обходи. Новый клип `create_clip` только по прямому заданию.
- **Перед отправкой — `lint_clip`** (см. «Проверка перед сдачей»). `submit_for_approval` и «Авто» прогоняют
  его сами (`lint` в ответе и счётчики в событии `submitted` ленты) — только предупреждения, отправку он не
  останавливает; но увидеть их после отправки — значит перерендеривать и отправлять заново.
- **Ответы владельца** — `list_approvals(project_id, status)`: `changes_requested` — переделай по
  `decision_comment` и отправь заново; комментарии сервис сам превращает в правила (цитата, `approval#id`)
  или в карточку «Записать правило?». Своё наблюдение — `propose_rule` (запишется после «да»), не `add_rule`.
- **Расписание** — `get_schedule(project_id)`: слоты (дни, часы, пояс проекта), лимит в день на площадку,
  ближайшие публикации. Одобренное встаёт в ближайший свободный слот само; переносит владелец.
- **Петля статистики** — после сбора чисел сервис сам пересчитывает гипотезы и шлёт карточки
  `hypothesis_review`; раз в неделю — сводка. Не дублируй их.
- **Чат проекта** (`/p/:id` → «Чат», тема проекта в Telegram) — встроенный агент с инструментами
  проекта; правило из разговора — по настройке `auto_rules` (confirm — спросить, auto — сразу, если однозначно).
- **«Авто» и наблюдатель VOD** тоже не публикуют сами: их клипы — карточки `submitted_by: auto`
  (`app/automation.py`); источник без серии — в проект «Авто — без серии». Наблюдатель серии-стрима
  (`app/vod_watch.py`, `GET/PUT /api/projects/{id}/vod-watch`) качает только завершённые VOD и режет
  конвейером либо отдаёт тебе: событие `vod_for_agent` в ленте — «источник #N ждёт агента», режь по плейбуку.

## Лента: сдать готовую работу одной ссылкой

Владелец не хочет листать Telegram по 20 сообщений на ролик. Каждая готовая вещь — в «Ленту» (`/feed`, код
`app/feed.py`): работа → версии (новые сверху, заметка «что поменял», статус и вердикт владельца) → варианты файлов
(9:16, 16:9, «TikTok часть 1/4», «без музыки») с лёгким превью 720p ~1.5 Мбит/с для телефона и полным файлом.

- **Сдать:** `feed_list(q="название")` — нет ли уже такой работы → `feed_create_work(title, kind, project_id?)` →
  `feed_add_version(work_id, note, label?, variants)`. Вариант — `{label, render_clip_id}` (готовый рендер:
  `render_clip_id` из `render_status`), `{label, clip_plan_id}` (клип — берётся его последний готовый рендер;
  `clip_id` варианта — старое имя `render_clip_id`, это id РЕНДЕРА, а не клипа),
  `{label, path}` (файл в папке данных сервиса, `/data/…`, остаётся на месте) или `{label, host_path}` (файл,
  положенный в `D:\vvf-data\runtime\feed_import` = `/data/runtime/feed_import`; переносится в ленту). Превью и кадр
  собираются фоном (`preview: queued → ready`). Владельцу — одна ссылка `/feed?work=<id>`, не пачка файлов.
- **Сами кладут в ленту:** полная версия AMV (`amv_render`) и готовый клип на песню (`music_video_*`, не сухой
  прогон) — поле `feed` ответа (`work_id`, `version_id`; `error` — сдай сам). Повторная сборка — новая версия той же работы.
- **Большой файл без клипа** (мувик 150–700 МБ) — загрузка потоком: `PUT /api/feed/versions/{id}/variants/upload?label=9:16&filename=x.mp4`
  телом запроса (`curl -T x.mp4 -H "Authorization: Bearer …" "…/upload?label=9:16&filename=x.mp4"`).
- **Вердикт** — решение владельца: агент не принимает свою работу сам. Новая версия от агента — только `draft`
  или `review`; «принято»/«отклонено» — `feed_set_status(version_id, status, verdict)` со словами владельца.
- **Выложено** — `feed_mark_posted(variant_id, platform, url?)` (tiktok / youtube / instagram / vk / other);
  `unmark=true` — снять. Отметка — это ручная публикация проекта (`project_publications.feed_variant_id`): со ссылкой
  YouTube/TikTok просмотры подтянутся сами, у варианта-клипа отметка видна и на экране клипа. Выложенное с экрана
  клипа или сервисом видно в ленте само (снять его оттуда нельзя).
- REST: `GET /api/feed?filter=ready_unposted|review|posted|draft|rejected&project_id=&kind=&q=`,
  `POST /api/feed/works`, `GET|PATCH|DELETE /api/feed/works/{id}`, `POST /api/feed/works/{id}/versions`,
  `POST /api/feed/versions/{id}/status`, `POST /api/feed/versions/{id}/variants` (ссылка),
  `PUT …/variants/upload` (файл), `POST /api/feed/variants/{id}/postings`, `DELETE /api/feed/postings/{id}`,
  `POST /api/feed/variants/{id}/preview` (собрать превью заново); файлы — `/media/feed/variants/{id}/preview|poster|file`.
- **Старые работы** (до ленты) — `tools/feed_backfill.py` по `tools/feed_backfill_mapping.json`: копирует файлы в
  папку импорта и создаёт работы через API (`VVF_URL`, `VVF_TOKEN` / `VVF_TOKEN_FILE`; `--dry-run` — план).
  Повторный запуск пропускает созданное.

## ИИ-видео: серия с нуля

Проект вида `ai_video` (модуль `ai_video`, гайд [`guides/ai-video.md`](guides/ai-video.md), код `app/aivideo*.py`):
ролик рисуется — сценарий и шот-лист (Gemini, бесплатно), стиль-библия, персонажи (карта личности ДОСЛОВНО в
каждом промпте, физические ограничения `constraints`, облики — img2img-правка листа, свои витуберы владельца —
только его загруженные картинки), локации, 3D-блокинг плана в нашем движке сцен (0 ₽), пары ключевых кадров
(старт + конец; конец плана — старт сцепленного следующего), видео планов в режиме первый+последний кадр
(seedance-2 / hailuo-3-max; кадры и листы персонажей вместе не шлются), бесплатная проверка готового видео
Gemini, сборка в обычный холст-клип (видео слоями со звуком / стоп-кадры с Ken Burns, реплики, субтитры, музыка).

| Инструмент | Что делает |
| --- | --- |
| `aiv_create_project`, `aiv_get_project`, `aiv_update_style` | проект, стиль-паспорт, палитра, провайдер и модель картинок и видео (`none` — сухой прогон, 0 ₽ / `polza`), режим черновик/качество |
| `aiv_define_character`, `aiv_add_look`, `aiv_define_location` | персонажи (карта, `constraints` — физика: «плоский диск на полу», `stand_in` — манекен блокинга, голос TTS: `voice {provider: gemini, voice, style}` — бесплатно, `polza` — платно по карточке), облики, локации |
| `aiv_write_script`, `aiv_update_script`, `aiv_update_shot`, `aiv_get_script` | сценарий Gemini или свой шот-лист (планы 3–5 с, одно действие, `state` / `end_state`, `continues_from_prev`); раскадровка с парами кадров, блокингом, видео и `video_qa` |
| `aiv_block_shot` | 3D-блокинг плана (0 ₽): своя раскладка `spec` или JSON-сцена движка, пересоздать, отрисовать старт/конец |
| `aiv_estimate` | оценка этапа `refs` / `blocking` / `keyframes` / `voice` / `video` — бесплатно |
| `aiv_request_approval`, `aiv_regenerate` | **платное только так**: карточка владельцу с суммой; запуск — после его «Разрешить» |
| `aiv_run_approved`, `aiv_retry_job`, `aiv_job_status`, `aiv_select_version`, `aiv_check_consistency`, `aiv_check_continuity`, `aiv_check_video` | продолжить одобренное, повтор точно не оплаченного (сеть), очередь и бюджет, выбор версии, Gemini-проверка постоянства персонажей, склеек и пар кадров, проверка готового видео (счёт, дизайн, опора, склейки) |
| `aiv_assemble` | серия → новый холст-клип (`clip_id`), дальше обычные инструменты клипа |

Одобрять сам не можешь (инструмента нет); потолки — серия 350 / 2 500 ₽, месяц проекта и всех ИИ-видео,
`AIVIDEO_ENABLED=1` у владельца. В чате инструменты — группа `load_tools(["ai_video"])`.

## Объяснялки: маскот объясняет тему

Модуль `explainer` (гайд [`guides/explainer.md`](guides/explainer.md), код `app/explainer*.py`): ролик 30–60 с
«тема → готовый клип» по рецепту пилота 887 — маскот в разных позах на плоском фоне, склейка каждые 1.5–3 с под
голос, крупные субтитры с ключевыми словами, плашки `#1/#2/#3`, чипы («07:00»), вжухи, музыка. Маскот и его
**библиотека поз** живут в проекте «ИИ-видео»; новые ролики берут готовые позы (0 ₽) и рисуют только недостающие.

| Инструмент | Что делает |
| --- | --- |
| `explainer_overview` | маскоты, библиотека поз (теги, число пальцев, есть ли картинка, сколько раз брали), ролики, бюджет, карточки |
| `explainer_save_mascot` | маскот: карта личности ПО-АНГЛИЙСКИ (дословно в промпт позы), характер, стиль, цвет фона = фон поз и холста, голос (`gemini` бесплатно / `polza`), музыка, лист (`sheet_asset_id`) |
| `explainer_generate_sheet` | нарисовать лист маскота — карточка (≈3 ₽) |
| `explainer_add_pose`, `explainer_update_pose`, `explainer_delete_pose`, `explainer_regenerate_pose` | библиотека поз: своя картинка или «нарисовать» (карточка), теги, удаление, новая версия |
| `explainer_create` | тема → ролик: работник пишет сценарий (Gemini), режет на биты, подбирает позы, кладёт ОДНУ карточку на новые позы и платную озвучку, после «Разрешить» собирает клип. Свой текст — `hook`/`points`/`cta` |
| `explainer_status`, `explainer_continue`, `explainer_cancel` | ход ролика (биты, оценка, что не готово, `clip_id`), продолжить после правки/сбоя (`reassemble` — пересобрать), отменить |
| `explainer_set_script`, `explainer_update_beats` | свой сценарий (Gemini заблокирован); поза/чип/ключевые слова на бит |
| `explainer_import_pilot` | один раз: сова «Ух» и 18 поз пилота из `/data/runtime/explainer` |
| `explainer_channel_setup`, `explainer_channel_status` | канал объяснялок: маскот, ниша, расписание (в автопилот проекта), автопилот вкл/выкл; что в работе, сколько роликов нужно к слотам, что мешает |
| `explainer_channel_add_topics`, `explainer_channel_propose_topics`, `explainer_channel_topic` | очередь тем: свои (ждут владельца; его темы — `owner_said` + `quote`), от Gemini (без дублей, одна карточка на пачку), решить тему только словами владельца, повторить, править |
| `explainer_channel_run` | проход канала сейчас: синхронизация, темы, запуск роликов под свободные слоты (плейбук `explainer-channel`) |

Платное агент только просит (как в ИИ-видео): одобряет владелец, потолок карточки ролика `EXPLAINER_VIDEO_CAP_RUB`
(150 ₽). В чате — `load_tools(["explainer"])`.

## Истории: рассказчик и сцена на каждую фразу

Модуль `stories` (гайд [`guides/stories.md`](guides/stories.md), код `app/stories*.py`): озвученный сюжетный шортс
30–75 с «завязка → готовый клип» — рассказчик за кадром смешно рассказывает историю, на КАЖДУЮ фразу новая сцена в
одном стиле (по умолчанию 3D-игрушки: круглые головы, уютные комнаты) с мягкой камерой, звуки на действиях (только
настоящие записи), субтитры по одному слову в нижней трети, 25–30 кадров в минуту. **Мир** (стиль, рассказчик,
голос, субтитры), **актёры** с листами, **локации** с плитами и **библиотека сцен** живут в проекте «ИИ-видео» и
переиспользуются: новые эпизоды берут готовые сцены (0 ₽) и рисуют только недостающие.

| Инструмент | Что делает |
| --- | --- |
| `story_overview` | миры, актёры (лист есть?), локации (плита есть?), библиотека сцен (место, актёры, действие, теги, сколько раз брали), эпизоды, бюджет, карточки |
| `story_save_world` | мир: стиль по-русски и стиль-паспорт ПО-АНГЛИЙСКИ (дословно в промпт), рассказчик, голос (`gemini` бесплатно / `polza`), музыка, субтитры, референс стиля (`style_asset_id`) |
| `story_save_character`, `story_save_location` | актёр (карта ПО-АНГЛИЙСКИ, характер, свой лист или `generate_sheet`) и локация (описание ПО-АНГЛИЙСКИ, плита или `generate_plate`); без картинки — нарисуется в карточке эпизода |
| `story_add_scene`, `story_generate_image`, `story_delete` | сцена в библиотеку (своя картинка или «нарисовать»), новая версия любой картинки (`story_scene:ID`, `story_char:ID`, `story_loc:ID`, `story_world:ID` — своя карточка), убрать |
| `story_sfx` | какие настоящие записи есть для звуков действий (паки, «Файлы для монтажа» с тегом «звук»); `query` «храп» — какая встанет |
| `story_create` | завязка → эпизод: работник пишет сценарий (Gemini: крючок, поворот, панчлайн; 1–2 кадра на фразу), берёт сцены из библиотеки, кладёт ОДНУ карточку на новые сцены/листы/плиты/платную озвучку, после «Разрешить» собирает клип. Свой сценарий — `sentences [{text, shots}]` |
| `story_status`, `story_continue`, `story_cancel` | ход эпизода (биты, сцены, камера, звуки, оценка, `clip_id`, `shots_per_min`), продолжить (`reassemble` — пересобрать), отменить |
| `story_set_script`, `story_update_beats` | свой сценарий (Gemini заблокирован); сцена/камера/звук на бит |

Платное агент только просит: одобряет владелец, потолок карточки эпизода `STORIES_EPISODE_CAP_RUB` (200 ₽; первый
эпизод 50 с ≈ 25–30 картинок × 3–4.5 ₽ ≈ 80–130 ₽, дальше дешевле). Звука нет в паках (храп, будильник) — проси у
владельца ссылку (`add_sound_from_url`), синтетику не ставь. В чате — `load_tools(["stories"])`.

## Цикл работы

0. **Глянуть, что заходит.** Перед монтажом нового клипа — `get_performance` (MCP) или
   `GET /api/stats/clips`: просмотры и лайки опубликованных клипов рядом с признаками их
   монтажа. Повторяй приёмы топа, избегай того, что общее у антитопа. Числа сервис
   собирает сам раз в `STATS_INTERVAL_HOURS` (6 ч), вручную — кнопка «Обновить статистику»
   на странице «Публикации» (`POST /api/stats/refresh`). Смотри на `views_per_day` и
   `age_days`: вчерашний клип не сравнить с месячным; клипов с числами меньше 4 — выводов не делай.
1. **Выбрать клип.** `vvf.py clips <проект> --favorites` — избранные (★) владелец
   отметил как годные. ⚙ значит, что у клипа уже есть свои настройки рендера.
2. **Забрать файл.** `vvf.py pull <клип> -o clip.json`.
3. **Посмотреть материал.** Файл — это цифры. Прежде чем их менять, посмотри на картинку:
   - `vvf.py frame <проект> --at <секунда> -o f.jpg` — кадр исходника целиком;
   - `vvf.py frame <проект> --at <секунда> --x 0.62 -o c.jpg` — ровно то окно 9:16,
     которое останется при фокусе `x`.
4. **Поправить файл** (правила ниже).
5. **Проверить:** `vvf.py check clip.json`. Сервер перечислит ВСЕ проблемы сразу.
6. **Применить:** `vvf.py push clip.json --write-back`. Файл применяется целиком или
   не применяется вовсе. `--write-back` перезапишет его свежей версией с сервера,
   например с id новых кусков.
7. **Отрендерить:** `vvf.py render <клип>`. Рендер синхронный: команда ждёт готового
   видео и печатает отчёт о качестве (QC).
8. **Проверить результат.** Посмотри QC, при сомнениях скачай видео
   (`vvf.py download <рендер> -o out.mp4`) и посмотри кадры. Дальше повтори с шага 4.
9. **Проверка перед сдачей.** `lint_clip` (MCP) или `GET /api/clip-plans/<клип>/lint` — зоны площадок,
   темп чтения, вспышки и луп по свежему рендеру. Поправь `warn` и перерендерь; только потом
   `submit_for_approval`.

## Проверка перед сдачей (`lint_clip`)

Код — `app/quality_lint.py`; в редакторе — панель «🔎 Проверка перед сдачей» (кнопка «Проверить», ▶ у находки
перематывает превью); REST — `GET /api/clip-plans/{id}/lint?checks=&platforms=&media=auto`. Только
предупреждения: ничего не меняет, сдачу не блокирует. Ответ — `findings [{check, severity warn|info, message,
fix, t, until, final_t, layer, platforms}]`, `counts`, `by_check`, `skipped` (что не проверено и почему),
`summary`; `t` — шкала clip (`view_frame(t)`, таймлайн редактора), `final_t` — готовый ролик.

| `checks` | Что ловит | Как чинить |
|---|---|---|
| `ui_zones` | текст, слой `captions`, прожигаемые субтитры, плашка канала, эмодзи, стикеры (картинки `sticker:` и неширокие) заходят под колонку кнопок справа, в подпись снизу или под шапку TikTok / Reels / Shorts (только 9:16). У Reels подпись выше (≈ 0.76 кадра против 0.80). Площадки — `platforms` (tiktok, reels, shorts или youtube, instagram), по умолчанию — площадки проекта (`get_schedule`), нет проекта — все три. Ключи `x`/`y`/`scale` и `followCamera` учитываются: находка — на секунде, где залезает сильнее всего | `fix` с числом: сузить `maxWidth`, сдвинуть `x`/`y`, поднять субтитры `set_subtitles(position_pct …)`. Раскладки площадок — приближение (`app/safe_zones.PLATFORM_UI`): `info` на 12–40 px — край иконки, на усмотрение |
| `reading` | титр (`text`, `counter`, `callout`) виден меньше 0.3 с/слово + 0.5 с (без анимации входа/выхода, минус вырезы внутри); страница субтитров «мелькнула» (< половины нормы) или бежит (> 25 знаков/с) — с куском и его скоростью (`set_segment_speed`), J/L учтены. Слой `captions` с `maxWords ≤ 2` — быстрый стиль «слово за голосом»: норма чтения к нему не применяется, `warn` только у слова, мелькнувшего короче 0.12 с | продлить `end`, сократить текст, сдвинуть вырез, продлить последний кусок, `maxWords` меньше. Сводка «N страниц короче нормы» — `info`: субтитры идут за голосом |
| `flashes` | по ГОТОВОМУ рендеру: больше 3 вспышек в секунду (перепад яркости ≥ 10 %, тёмная сторона < 0.8) или насыщенно-красные — во всём кадре, четверти или центре; диапазоны секунд | реже (≤ 3 в секунду), меньше по площади (< ¼ кадра) или мягче; эффекты `flash`/`strobe`/мигающий глитч, частые склейки через чёрное/белое |
| `freezes` | по ГОТОВОМУ рендеру (тот же проход, что у вспышек): картинка почти стоит от 0.6 с — почти-стоп-кадр под текст, слоу-мо до стопа, запись с неверно прочитанным fps (журнал монтажа 15.11, «клип просто остановился»). Сетка 40×40 гасит зерно, клетки под слоями клипа (титры, субтитры, стикеры, прожигаемые субтитры) не считаются, кадр стоит, если сдвинулось ≤ 5 % остальных; ровная заливка не судится (это `blackdetect` QC). Нарочные `freeze_frame` и стоп-кадр в конце (`set_end_hold`) пропускаются; холст не проверяется. В находке — кусок и его скорость | вырезать застывшее (`apply_cuts`) или подрезать кусок (`trim_piece`); замедленный кусок — ближе к 1× (`set_segment_speed`, у мувика 0.87–1.15×), под текст не замедлять; нужен стоп-кадр — `freeze_frame` осознанно |
| `pace` | по ГОТОВОМУ рендеру, только графический ролик на холсте (у клипа с видео основой — `skipped`): провисания темпа — от 1.5 с меняется меньше 3.5 % кадра (сетка 96×96, 10 кадров/с, сравнение через 0.2 с; зерно ниже 16 уровней не считается; короткий всплеск внутри тихого места его не рвёт). Картинка не стоит (это `freezes`/`dead`), но композиция та же: двигается курсор, счётчик, одна плашка. Хвост 1.2 с (или `set_end_hold`) не судится. В ответе `pace`: `median_area`, `local_share`, `broad_share`, три слабых окна `weakest` и самое живое `strongest` по 1.4 с — смотреть слабое рядом с живым. Всегда `info`: нарочная пауза перед ударом — норма. Файл вне клипа: `python -m app.quality_lint_pace ролик.mp4`. Рядом с роликом-образцом: `--ref образец.mp4` — те же числа в два столбца (доля кадра, крупные смены за 10 с, промежуток между ними, время в тихих местах) и выводы словами; в ответе `lint_clip` те же `big_per_10s`, `big_gap_median`, `quiet_share`. Идея — Cinetic Studio (docs/NOTICE-motion.md), правила режиссуры — `get_playbook("direction")` |
| `loop` | оценка 0..1: разница последнего и первого кадра (вес 0.6) и громкость звука последних 0.3 с перед затуханием против первых 0.3 с (0.4); без рендера — только подсказки по настройкам: стоп-кадр в конце, концовка-баннер | луп нужен мемам и Shorts: `set_end_hold(sec: 0)`, подрезать хвост до кадра, похожего на начало, без тишины в конце; баннер концовки луп ломает |

| `sub_sync` | субтитры против голоса (Silero VAD по дорожке речи, без рендера): строка раньше голоса больше 0.25 с или позже больше 0.5 с — `warn` с текстом и секундой, поправить `snap_subtitles_to_speech`; строка, где голоса нет, — `warn`; больше 2.5 с речи без субтитров перед строкой — `info`. В ответе `sub_sync: {lines, early, late, silent, lost}`. Вырезанное не считается; `media: false` — пропускается |
| `fragments` | обрывки по текущему плану, без рендера: кусок между разрывами короче 2.5 с или без трёх слов (если короче 6 с). Разрыв — вырез длиннее 2.5 с или с тремя словами и больше, вырез через стык кусков и стык, если следующий кусок не продолжает предыдущий по исходнику. Оставил вырез — `warn`, кусок такой целиком — `info` (мог быть нарочно). В ответе `fragments: {pieces, short}` | сдвинуть край соседнего выреза, чтобы фраза прозвучала целиком, или `apply_cuts` с `merge_short_islands: true` |

`media`: `auto` (по умолчанию) — вспышки, застывшие куски и луп по последнему готовому рендеру, если он есть (секунды на
минуту ролика); `false` — только план, мгновенно. Рендер старше правок — `render_stale`: перерендерь и
проверь снова (сверяется отпечаток клипа на момент рендера — монтаж и субтитры, — а не время статуса:
свежий рендер без правок не «устаревший»). `submit_for_approval` и автоматика прогоняют линт сами — короткая сводка в ответе (`lint`).

## Файл клипа (`vvf.clip/1`)

```jsonc
{
  "schema": "vvf.clip/1",
  "clip_id": 812,                 // только чтение
  "source": { "id": 50, "duration_sec": 15050, "width": 1280, "height": 720, ... },  // только чтение
  "title": "Прерогатива Чугуняшки",
  "description": "…",
  "favorite": true,
  "notes": "почему смонтировано так — оставь заметку для человека",
  "pieces": [                     // куски клипа по порядку
    { "segment_id": 1201, "title": "Повод", "start_sec": 2963.0, "end_sec": 2981.5,
      "focus": [{ "t": 0, "x": 0.71 }, { "t": 6.2, "x": 0.35, "cut": true }],
      "fit": null }                // или { "w": 0.6, "bg": "blur" } — кусок шире окна 9:16
  ],
  "render": {                     // настройки рендера ЭТОГО клипа
    "preset_id": 3, "mirror": false,
    "subs_on": true, "sub_id": 2, "sub_engine": "", "sub_pos_pct": 12,
    "banner_on": false, "banner_id": null, "banner_height_pct": 14, "banner_pos_pct": 4,
    "music_on": false, "track_id": null,
    "transition": { "type": "fade", "duration": 0.35, "audio": "smooth", "sfx": "whoosh", "sfx_volume": 0.5 },
    "cover": { "mode": "frame", "piece": 0, "offset": 2.4, "image": "", "burn": true, "burn_sec": 0.1 },
    "layers": [ { "type": "text", "start": 3.2, "end": 6.0, "x": 0.5, "y": 0.3,
                  "props": { "text": "ПАНЧЛАЙН" }, "in": { "type": "pop", "duration": 0.35 } } ],
    "camera": [ { "t": 4.0, "zoom": 1.0 }, { "t": 4.3, "zoom": 1.35, "y": 0.4 } ]
  },
  "renders": [ { "clip_id": 431, "status": "succeeded", "qc": { ... } } ]   // только чтение
}
```

Схема целиком: `vvf.py schema`.

### Правила

- **Куски.** Каждый кусок длится от 5 до 180 с и лежит внутри исходника; всего до 40 кусков (`MAX_PIECES` в `app/clip_spec.py`).
  - Оставь `segment_id`, чтобы менять существующий кусок.
  - Убери `segment_id`, чтобы добавить новый.
  - Не перечисляй кусок, чтобы убрать его из клипа.
  - Порядок в списке — это порядок в клипе.
- **Общий кусок копируется сам.** Если кусок используется ещё в другом клипе, при
  изменении таймкодов сервер сделает копию: чужой клип не пострадает.
- **Кадрирование.** Кадр 9:16 вырезается из широкого исходника, и `x` — центр
  этого окна по ширине (0 — левый край, 1 — правый).
  - `focus` — трек точек `{t, x}` от начала куска, камера плавно ведёт между ними; `cut: true` означает резкую смену кадра в этой точке.
  - Одна точка `[{ "t": 0, "x": 0.4 }]` — неподвижный кадр на весь кусок.
  - Можно писать короче: `"manual_x": 0.4` вместо `focus`, сервер сам превратит это в трек из одной точки.
  - Не указывай `focus`, если не меняешь его: трек останется прежним.
  - `fit` — кусок шире окна: `{w 0.35..1, bg blur|aurora|grid|bokeh|waves|{фон}|black|#rrggbb}` (или просто число `w`), `null` —
    обычный кадр; не указан — без изменений. Через MCP — `set_focus` и `set_piece_fit`.
- **Переходы** работают, только если кусков больше одного.
  - Типы: `cut`, `fade`, `fadeblack`, `fadewhite`, `flash`, `slide`, `smooth`, `wipe`, `zoom`, `dissolve`;
    мувик игры — `slash` (срез по движению камеры, `angle`, `color`), `panels` (2–3 косые панели), `sparks`
    (искры от прицела), `frag` (их смесь по склейкам, `kinds`).
  - `audio`: `smooth` (звук перетекает, на резкой склейке нет щелчка) или `hard`.
  - `sfx` — звук на каждом стыке: `none`, `whoosh`, `click`, `pop`.
- **Обложка** (`render.cover`):
  - `mode`: `none`, `frame` — момент самого клипа (`piece` — номер куска с 0, `offset` — секунды от его начала), `image` — загруженная картинка (`POST /api/covers`, в `image` пишется имя, которое вернёт сервер).
  - `burn: true` кладёт обложку на первые `burn_sec` секунд ролика (0.04–0.5): площадки, которые берут превью с первого кадра, покажут её.
  - Готовая обложка лежит в `renders[].cover_url`.
- **Моушн-слои и камера** (`render.layers`, `render.camera`): титры, плашки, стикеры,
  стрелки, счётчики, графики, звуки на акценты и наезды камеры. Контракт —
  `docs/motion/spec.md`, схема полей — `GET /api/motion/schema`.
  - Время слоя — секунды готового клипа (`start`/`end`), `x`/`y` — доли кадра 9:16.
  - Проверить без сохранения: `POST /api/clip-plans/{id}/layers/validate`; посмотреть
    кадр: `POST /api/clip-plans/{id}/motion/frame?t=3.2` (PNG).
  - Ошибки формы слоёв отклоняют файл клипа целиком — сервер перечислит все.
- **Раскладка стрима** (`render.layout`): самый частый формат стрим-шортсов — вебка
  сверху, игра снизу.
  - `mode`: `single` (обычный кадр 9:16, по умолчанию), `split` (вебка полосой сверху
    или снизу, `cam_pos: top|bottom`, `ratio` 0.2–0.6 — её доля высоты), `pip_cam`
    (обычный кадр + вебка окошком: `pip {x, y, w}` — центр и ширина в долях кадра 9:16).
  - `cam {x, y, w, h}` — где вебка в исходнике (доли всего кадра). Найти сама:
    `POST /api/sources/{id}/detect-facecam` (вернёт `{cam, confidence}` и запомнит
    на источнике); сохранённая — `GET /api/sources/{id}/facecam`.
  - `border {color: "#rrggbb", width}` и `gap` — рамка вебки и зазор (px кадра 1080×1920).
  - В `split` трек `focus` ведёт окно игры (оно шире 9:16), `x` значит то же самое.
  - Камера (`render.camera`) в `split` и `pip_cam` зумит только окно игры; полоса и окошко вебки
    стоят на месте (компоновщик кладёт их поверх из незумленного кадра).
- **Не трогай** `clip_id`, `source`, `renders`: сервер их игнорирует.
- **Не рендери всё подряд.** Рендер длинный. Меняй один клип, рендери, проверяй.

## Что обычно улучшает клип

- **Хук в первые 1–2 секунды.** Если лучшая фраза или реакция в середине, поставь
  этот кусок первым либо подрежь `start_sec` начального куска к моменту, где уже
  что-то происходит.
- **Мёртвое начало и хвост.** Паузы, «эээ», переход к другой теме — подрезай.
  Смотри тишину в QC: `тишина N с на T с`.
- **Лицо или действие вне кадра.** Возьми кадры через `frame --x`, подбери `x` так,
  чтобы главное было в центре окна. Если объект перемещается, задай `focus` с 2–4
  точками. Если говорящий не двигается, хватит одной точки (`manual_x`).
- **Склейка разных сцен.** Встык даёт резкий перескок, `fadeblack` 0.3–0.5 с читается
  как «прошло время». Для мемного монтажа подходят `flash` или `zoom` со `sfx: whoosh`.
- **Субтитры.** Для шортсов почти всегда включать: большинство смотрит без звука.
- **Обложка.** Бери кадр с яркой эмоцией или самым смешным моментом, не первый попавшийся. Смотри кандидатов через `frame --x` и вшивай (`burn: true`). Проще — варианты готового рендера: `POST /api/clips/{render_id}/covers` (`count`, `texts?`) → `POST /api/clips/{render_id}/covers/{cover_id}/choose` (MCP `generate_covers` / `choose_cover`, [`guides/covers.md`](guides/covers.md)).
- **Заголовок и описание** сервис пишет сам после рендера (`clips[].publish_meta`: `title`, `description`, `hashtags`, варианты `platforms.youtube/tiktok`, `cover_hooks`), если их ещё нет и включена настройка `auto_publish_meta` (`PUT /api/settings/auto-publish-meta`, нужен ключ Gemini). В запрос идут правила и лор канала. Неправленый текст уходит на YouTube/TikTok их вариантами.

## Подводные камни (собрано по отзыву агента-монтажёра)

- **Время после вырезов.** Слои, камера, вставки, субтитры и сами вырезы задаются на шкале
  **clip** — до вырезов (`duration` из `get_clip`), с наплывами переходов (см. «Шкалы времени») — при
  рендере они сдвигаются сами, а то, что целиком внутри выреза, пропадает (хук с 0 с остаётся в начале).
  Если вырезы есть, `get_clip` отдаёт `cuts` и `finished_duration` — длину готового ролика.
  Вставка, через которую проходит вырез, укорачивается на его длину.
- **Переход не на речь.** Наплыв (`fade`, `fadeblack`…) занимает последние `duration` секунд куска и
  первые следующего: слова там уходят под переход (на `fadeblack` — речь на чёрном). `set_transition` и
  `get_clip` предупредят, какие слова и как поправить: короче переход (`fit_speech: true`) или продлить
  кусок `trim_piece`, чтобы фраза кончилась до стыка.
- **GIF — только вставкой.** Слой `image` рисует первый кадр (гифка будет стоять);
  анимированные гифки и видео-мемы — `add_insert` (mode `pip`). `scale` у вставки —
  доля **ширины** кадра (0.5 = полкадра), высота по пропорциям. Окошко само
  отодвигается от хука, субтитров и крупных титров.
- **Вставка на весь кадр — до 3 с.** Картинки и плашки не закрывают видео (> 40 % кадра — отказ), кроме
  короткой вставки-иллюстрации: слой `image`/`video` на ≤ 3 с или `add_insert(mode: "full", duration ≤ 3)`
  (дольше — ошибка). Голос идёт под ней — так монтируют истории.
- **Правка кусков и субтитры.** Подрезал, переставил или выкинул кусок — субтитры переезжают
  сами: каждое слово привязано к секунде исходника и едет со своим куском, слова из
  отрезанного пропадают. Распознавать заново нужно только если кусок РАСШИРИЛИ на новую
  речь (get_clip предупредит: «речь есть, а субтитров нет»; смех и междометия — фразы короче 0.6 с
  или из одного слова — не в счёт). Слои, камера, вставки и
  вырезы тоже едут за своими кусками (кроме перестановки кусков — тогда проверь руками).
- **На слово, а не на секунду.** Звук, титр или мем ровно на слово: в add_layers/add_insert вместо
  start/at передай `at_word: {line, word}` (номера из get_clip.subtitles) или `{text: "Артас", nth: 2}`;
  `word_offset: -0.1` — чуть раньше слова, `duration` — длина слоя, `until_word` — держать слой
  до начала другого слова (титр ровно до следующей реплики). Не больше 30 слоёв за вызов.
- **Послушать, а не гадать.** `listen` (без параметров — последние 6 с) распознаёт звук ГОТОВОГО
  клипа с вырезами: договорена ли развязка, сколько тишины после последнего слова, не торчит ли
  слово из выреза. Сверять им субтитры бесполезно: это тот же Whisper, он ошибётся так же —
  неверное слово исправляй по смыслу сцены (`set_subtitle_words`). `contact_sheet` с `times` — кадры в нужные моменты (все панчлайны, финал).
  `times` у `contact_sheet` — секунды ГОТОВОГО ролика (после вырезов, как подписи на листе); чтобы
  проверить слой по его `start`, передай `before_cuts: true` — тогда секунды ДО вырезов, как у слоёв,
  камеры и `view_frame`.
- **Видео не закрывать.** Владелец: «плашки перекрывают видео — говно». Картинки, скрины и плашки —
  на пустом месте, не больше 40 % кадра непрозрачно (больше — add_layers откажет). Нужно много места
  под скрины — раскладка «Мем» (видео сверху, фон снизу), а не панель поверх кадра.
- **Звуки.** Только настоящие записи: пак `freesound` (`search_pack freesound`, слой `audio`
  с `asset_id: "sfx:freesound/<файл>"`). **0–2 эффекта на ролик**, только на смене смысла
  (не на каждом слове), ровно на слово (`at_word`). Громкость сервис выравнивает сам от голоса
  ЭТОГО клипа — эффект на 10 дБ тише речи, volume выше 1 срезается; ставь 0.3–0.6. В клипе без речи
  (игра, музыка: субтитров нет и в расшифровке исходника на кусках ни слова) «голос» — это громкие
  места самого клипа, и эффект ставится на 4 дБ ниже них (не громче), а не на 10. Что когда:

  | Момент | Звук |
  |---|---|
  | переход, смена темы | `whoosh-soft` (мягкий), `whoosh-cinematic`, `whoosh-1` (короткий), `whip` (резко) |
  | нагнетание перед развязкой | `riser-subtle`, `riser` — конец райзера ровно на панчлайне |
  | панчлайн, вывод | `impact-low`, `drama-boom` (вайн-бум, мемно), `sub-drop`, `bass-drop` |
  | шок, «вот это поворот» | `braam`, `impact-cinematic`, `sting`, `hit-transition` |
  | резкая остановка, «стоп, что?» | `record-scratch` |
  | смешно / удивление / фейл | `laugh-small`, `laugh-sitcom`; `crowd-gasp` (ох!); `crowd-aww` (оу-у); `sad-trombone` |
  | победа, успех | `applause`, `cheer` |
  | скриншот, фото | `camera`, `camera-2` |
  | цена, деньги | `cash`, `cha-ching` |
  | появление плашки | `pop-soft`, `pop` |
  | напряжённая пауза | `tension` |

  Интерфейсных «дзынь/клик/треугольник» и мультяшных боингов в паке больше нет — владелец назвал их
  дешёвыми (старые ссылки на них играют замену); паки Kenney с UI-звуками не бери. Нужен конкретный
  звук, которого нет, — только по ссылке владельца: `add_sound_from_url(url, label)` (страница
  freesound.org или видео; `start` — с какой секунды), сам звуки в интернете не ищи.
- **Музыка.** `list_music` → `set_music(track_id)`: тихий фон под голос (громкость сама, под речью
  приглушается). Для рекламы и рассказа — почти всегда; бодрый трек под бодрую подачу.
  Музыка играет с начала трека; длинное тихое вступление — `set_music(track_id, start_sec: 12.5)`:
  на 0 с клипа звучит 12.5 с трека (сразу барабаны/дроп; с петлёй следующий круг — с начала трека).
  Где вступают барабаны, сервис знает сам: `list_music` отдаёт у трека `energy_start_sec` (с какой
  секунды громкость держится у «рабочей» — конец тихого вступления), `drop_sec` (самый сильный подъём)
  и `bpm` (темп, если пульс слышен). Считаются при загрузке трека (файл, ссылка), у старых треков —
  лениво при первом `list_music`/`set_music` (по одному). `set_music` отвечает `track_energy` и на
  холсте/промо — `hint` «энергичная часть с X с: set_music(start_sec=X)»; сам `start_sec` не меняет.
  `get_clip` на промо предупреждает «первые N с музыки тихие». Промо и холст — почти всегда
  `start_sec = energy_start_sec`; под голосом стрима тихое вступление не беда. В редакторе это
  «Старт трека» и «Старт отсюда» с плеера. Новый трек без `start_sec` — с начала.
- **Концовка = развязка.** Владелец: «концовки бессмысленные». Клип кончается на панчлайне,
  реакции, выводе или фейле — и 0.5–1 с реакции после. Не на нейтральной фразе и не на первых
  словах новой темы: такое отрезай. Не попала развязка — продли последний кусок до неё. Не обрывай
  на последнем слове (get_clip и trim_piece предупредят про полуслово).
- **Строки субтитров.** После распознавания (`generate_subtitles`) и `set_subtitle_words` строки
  собираются из слов: новая строка на конце предложения (`. ! ? …`), паузе > 0.6 с, смене голоса и
  после 7 слов; каждое слово — ровно в одной строке; оторванные Whisper дефисные части («какой -то»,
  «кунг -фу», «ну -ка») склеиваются в одно слово с общим временем.
- **Фантомы и время слов — сервис сам.** Строки, которые Whisper (и Gemini голосов) выдумывает на
  тишине — «Субтитры сделал DimaTorzok», «Продолжение следует…», «Спасибо за просмотр» — и любой
  сегмент, на время которого дорожка речи тише порога речи (авто-порог, как у голоса PNGtuber),
  выкидываются из субтитров, `listen` и расшифровки исходника; «речь есть, а субтитров нет» по
  ним не приходит. Начала слов прилипают к началу звука дорожки речи (микрофон; без `speech_tracks`
  при смеси игры и микрофона — дорожка, похожая на голос), а внутри сплошной речи сдвигаются на
  ту же поправку, на какую распознавание спешило у слов после пауз. Вручную сдвигать все субтитры
  на +0.25 с не нужно.
- **Подсветка слов.** В стилях `hormozi`, `mrbeast`, `karaoke` звучащее слово и так жёлтое — жёлтые
  `highlightWords` на нём не видны (add_layers/get_clip предупредят). Ключевые слова — контрастным:
  `#FF3B30` (эмоция, мат), `#22C55E` (смысл). Задавай подсветку словом — `{text: "дорого", nth: 1, color}`
  вместо номера `i`: метка хранит якорь (текст и время слова) и после `set_subtitle_words`,
  `generate_subtitles`, правки строк и вырезов остаётся на том же слове (слова нет — метка снимается).
- **Эмфаза слова.** Ключевое слово крупнее и с прыжком — `emphasize_words` (`style: "pop"`; самый
  сильный удар — `shake` со встряской), не только цветом. Одно слово на строку и не чаще раза в 2–3 с
  (`auto: true` так и выбирает); подсветка цветом и эмфаза совместимы (цвет `highlightWords` главнее
  `emphColor`). Перераспознавание речи (`generate_subtitles`, `separate_voices`) метки снимает —
  поставь заново.
- **Хук сверху.** `positions.hook.y` (0.13) — для одной строки 96 px. Две строки — центр ниже
  (`positions.hook.y_by_lines`: ≈0.158, три — ≈0.187): верх текста не выше 10% кадра. add_layers
  оценивает перенос по `maxWidth` и кеглю и предупредит, если верх текста выше зоны. В split с вебкой
  сверху `positions.hook` уже под полосой вебки (`text_band.top`), а не на лице.
- **Голоса в субтитрах.** У слова может быть `speaker` (A — главный, B/C/D — гость,
  донат-TTS, ролик). Слой `captions`: `speakers: ["A"]` — показывать только эти голоса,
  `speakerColors: [{s, color}]` — цвет слов голоса (по умолчанию у не-A свой цвет).
  Голоса размечает `separate_voices` (нужен Gemini) или ты сам: `set_subtitle_words` с `s` (или
  `speaker`) у слова — второй голос и TTS без Gemini.
- **Без Gemini (нет ключа / кончились кредиты)** работают: распознавание речи
  (локальный whisper — сервис переключается сам), поиск картинок (`search_web_images`
  ищет в Imgflip-мемах и Wikimedia Commons; гифки — через Giphy, если задан
  `GIPHY_API_KEY`; запросы лучше по-английски), слои, камера, вставки, рендер, QC.
  Не работают: анализ, «ИИ выбирает», встроенный ИИ-монтажёр, `separate_voices`,
  рамка героя (`subject_box`) и проверка «картинка про запрос?» (пропускается).
- **Минимальная длина куска — 5 с.** Короткие реплики вырезай `apply_cuts` внутри куска,
  а не отдельными кусками.
- **Мем-эдит: до 40 кусков, врезки по стыкам.** Кусков в клипе до 40 (`MAX_PIECES`, `app/clip_spec.py`);
  длиннее — блоками, как `meme_edit` (клип на бой + склейка с одной музыкой).
  Рендер режет каждый кусок целым числом кадров, поэтому полнокадровую вставку ставь ровно на стык по
  `get_clip` (`clip_start` куска, хватит трёх знаков): рендер сам переводит её края на отрендеренную сетку
  кадров (`app/timebase.FrameGrid`) — ни кадра спрятанного геймплея по краям. Кусок целиком под видеомемом
  с `game_audio: cut` не даёт предупреждения «речь есть, а субтитров нет».
- **Локальный запуск: компоновщик собирается сам.** `node/motion-render.mjs` не в git и собирается из
  `node/motion-render.ts`, `node/motion-render/*.ts`, `frontend/src/motion/**` (в Docker — шагом образа).
  Локально перед каждым запуском компоновщика сервис сверяет время изменения исходников и бандла
  (`app/motion_bundle.py`): исходники новее — пересобирает командой `npm run build:motion` из `package.json`
  локальным esbuild (`node_modules/esbuild`); собрать нечем или сборка упала — в логе
  `!!! компоновщик моушна УСТАРЕЛ`, рендер идёт со старым бандлом. `MOTION_AUTO_BUILD=0` — только
  предупреждать; свой `MOTION_COMPOSITOR` вне `node/` не трогается.

## QC — что значит отчёт

| Замечание | Что делать |
|---|---|
| `чёрный кадр N с на T с` | подрезать кусок или сдвинуть границу |
| `картинка стоит N с` | подрезать; если это пауза, убрать её |
| `тишина N с на T с` | подрезать, особенно в начале и конце |
| `тихо: −23 LUFS` / `пережато: −7 LUFS` | площадки ждут около −14: проверить пресет и музыку. Готовый файл тише цели при запасе по пикам сервис сам поднимает ещё одним проходом (после лимитера, до −1.8 dBTP); финальный звук — AAC 256k (на 192k кодек добавлял к пику до +2.3 дБ, лимитер опускался и громкость терялась: промо 575 вышло −16.2 LUFS) |
| `пик … dBFS` | true peak готового файла: лимитер держит −1.5 dBTP (работает на ×4 частоте, файл перепроверяется и при перебое пересобирается); если всё же пик — тише музыка или громкость эффекта |
| `длиннее 3 минут` | YouTube не примет как Shorts: сократить |
| `размер …, обычно 1080×1920` | выбрать пресет 1080×1920 (1080×1080 и 1080×1350 холста — заказанный формат, не замечание) |
| `субтитры спешат/опаздывают на N с` | сверено по дорожке речи (если она своя — `speech_tracks`) или по громкости; в игре, где выстрелы громче голоса, сверка по громкости не делается вовсе — поставь `speech_tracks`, чтобы проверка была |

`ok: true` в отчёте означает, что предупреждений нет.

## Чего не делать

- Не писать в базу и файлы сервиса напрямую: только API.
- Не удалять избранное владельца и не снимать ★ без причины.
- Не менять `render.preset_id` на пресет, которого нет. Список пресетов: `GET /api/ffmpeg-presets`
  (`default: true` — пресет, которым рендерится клип с `preset_id: null`). Клип из `create_clip` сразу
  получает пресет по умолчанию числом.
- Публиковать клипы на площадки может только человек (кнопка «Опубликовать» в сервисе).
