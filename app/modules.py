"""Модули сервиса: что можно выключить в «Настройки → Модули» (docs/modules.md).

Фич стало много, часть из них тяжёлые (Whisper держит гигабайты, трекинг и автофокус
гоняют OpenCV, фоновые работники ходят в сеть) или платные. Модуль — именованная группа:
его инструменты MCP/чата, его REST-адреса, его фоновые работники и его места в UI.
Выключенный модуль:

* не показывает свои инструменты в ``tools/list`` MCP, в чате и у ИИ-монтажёра, а вызов
  такого инструмента возвращает «модуль … выключен в настройках»;
* его REST-адреса отвечают 423 с понятным текстом (``ModuleGate`` в main.py);
* его фоновые работники остановлены и запускаются снова при включении — без перезапуска
  сервиса (``register_worker`` / ``sync_workers``);
* тяжёлое (модель Whisper) не загружается: ``require`` в точках входа сервисов;
* фронтенд прячет его пункты меню, панели и кнопки (``GET /api/modules``).

Зависимости: модуль работает, только если работают все его ``depends``. Выключение
модуля выключает и зависящие от него (каскад вниз), включение — включает то, без чего
он не работает (каскад вверх). Состояние хранится в ``app_settings["modules"]``
({id: bool}); env ``MODULES_DISABLED`` / ``MODULES_ENABLED`` (через запятую, ``all``
можно) перекрывает его для headless-установок — такие модули в UI заблокированы.

По умолчанию всё включено: как было до появления модулей. Платное (озвучка Polza)
по-прежнему спрашивает подтверждение внутри самого модуля.

Переключает модули только владелец (UI с cookie-сессией или env); агентам —
``list_modules`` только для чтения.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
import weakref
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

_log = logging.getLogger(__name__)

SETTING_KEY = "modules"
ENV_DISABLED = "MODULES_DISABLED"
ENV_ENABLED = "MODULES_ENABLED"
HTTP_STATUS = 423  # Locked: адрес есть, но модуль выключен владельцем
CACHE_TTL_SEC = 2.0


class ModuleDisabled(RuntimeError):
    """Вызов в выключенный модуль. RuntimeError — чтобы обработчики инструментов, что
    ловят RuntimeError, показали модели этот текст как есть."""

    def __init__(self, module_id: str):
        self.module_id = module_id
        mod = MODULES_BY_ID.get(module_id)
        name = mod.name if mod else module_id
        super().__init__(f"модуль «{name}» выключен в настройках (Настройки → Модули)")


@dataclass(frozen=True)
class Module:
    id: str
    name: str
    group: str
    description: str
    # cpu | ram | gpu | network | paid — значки «чем дорог» на странице модулей.
    cost: tuple[str, ...] = ()
    cost_note: str = ""
    depends: tuple[str, ...] = ()
    default: bool = True
    # Инструменты MCP / чата / ИИ-монтажёра (имена из app/agent_tools.py и app/chat_tools.py).
    tools: tuple[str, ...] = ()
    # REST-адреса: "[METHOD,METHOD ]/api/path/{param}[*]"; {…} — один сегмент пути, * в конце —
    # всё, что начинается так. Без методов — любые.
    routes: tuple[str, ...] = ()
    # Что прячет фронтенд (для документации и страницы модулей).
    ui: tuple[str, ...] = ()
    # Фоновые работники модуля (подпись для страницы; сами — register_worker).
    workers: tuple[str, ...] = ()


GROUPS: list[tuple[str, str]] = [
    ("ai", "ИИ-агенты и нарезка"),
    ("speech", "Речь и субтитры"),
    ("montage", "Монтаж"),
    ("library", "Файлы для монтажа"),
    ("sources", "Источники"),
    ("publish", "Публикация"),
    ("automation", "Автоматизация"),
]

MODULES: list[Module] = [
    # ------------------------------------------------------------------ ИИ
    Module(
        "ai_analysis", "ИИ-нарезка", "ai",
        "Поиск клипов в видео: Gemini или бесплатный ffmpeg-детектор действия → черновики на вкладке «Черновики».",
        cost=("network", "cpu"), cost_note="Gemini API (ключ владельца) или ffmpeg по всему видео",
        tools=("analyze_source", "moment_sentences", "pick_moments"),
        routes=("POST /api/sources/{id}/analyze", "/api/ai-analyses/*"),
        ui=("кнопка «Анализировать» на вкладке «Запись и анализ»",),
    ),
    Module(
        "ai_montage", "ИИ-монтаж и ✨подбор", "ai",
        "🤖 ИИ-монтаж клипа (предложение с откатом), пакетный монтаж избранного и ✨выбор лучших моментов.",
        cost=("network",), cost_note="Gemini API",
        routes=("/api/clip-plans/{id}/ai-montage*", "/api/sources/{id}/ai-montage-batch", "/api/sources/{id}/ai-pick"),
        ui=("кнопка 🤖 ИИ-монтаж в редакторе", "панель ✨ подбора и пакетного монтажа на «Черновиках»"),
    ),
    Module(
        "editor_agent", "ИИ-монтажёр в редакторе", "ai",
        "Чат 💬 прямо в монтаже клипа: агент сам правит слои, субтитры и звук.",
        cost=("network",), cost_note="Gemini API, до десятков вызовов на ход",
        routes=("/api/clip-plans/{id}/agent*",),
        ui=("панель «ИИ-монтажёр» в редакторе",),
    ),
    Module(
        "agent_chat", "Чат с агентом", "ai",
        "Страница «Чат» и чат проекта: переписки с агентом, подтверждения опасных действий, откат.",
        cost=("network",), cost_note="Gemini API",
        tools=("load_tools", "delete_clip"),
        routes=("/api/chat/*", "/api/projects/{id}/chat", "/api/projects/{id}/chat/telegram"),
        ui=("пункт меню «Чат»",),
    ),
    Module(
        "ai_video", "ИИ-видео (ролики с нуля)", "ai",
        "Проект «ИИ-видео»: сценарий и шот-лист (Gemini), стиль-библия, персонажи с обликами, локации, кадр на "
        "план и сборка в холст-клип с камерой, озвучкой и субтитрами. Картинки и голос — Polza, платно и только "
        "по одобренной владельцем карточке этапа в пределах потолков; сухой прогон бесплатный.",
        cost=("network", "paid"), cost_note="Polza (картинки, TTS) — только по карточке с суммой; Gemini — ключ владельца",
        depends=("series",),
        tools=("aiv_create_project", "aiv_get_project", "aiv_update_style", "aiv_define_character", "aiv_add_look",
               "aiv_define_location", "aiv_write_script", "aiv_update_script", "aiv_update_shot", "aiv_get_script",
               "aiv_estimate", "aiv_request_approval", "aiv_regenerate", "aiv_run_approved", "aiv_retry_job", "aiv_job_status",
               "aiv_select_version", "aiv_check_consistency", "aiv_check_continuity", "aiv_check_video",
               "aiv_block_shot", "aiv_assemble", "aiv_take_check", "aiv_reshoot", "aiv_antiartifact"),
        routes=("/api/ai-video/*", "/api/projects/{id}/ai-video*"),
        ui=("вкладка «ИИ-видео» на странице проекта вида ИИ-видео", "тип проекта «ИИ-видео»"),
        workers=("aivideo-gen",),
    ),
    Module(
        "explainer", "Объяснялки (маскот объясняет тему)", "ai",
        "Ролик «тема → готовый клип»: маскот в разных позах, склейка каждые 1.5–3 с под голос, крупные "
        "субтитры, плашки #1/#2/#3, чипы, вжухи и музыка. Сценарий — Gemini, позы — из библиотеки маскота "
        "(новые рисуются только по одобренной карточке), озвучка — Gemini TTS бесплатно или Polza.",
        cost=("network", "paid"), cost_note="новая поза ≈ 3 ₽ (Polza, по карточке), озвучка ElevenLabs ≈ 3 ₽ за 45 с; "
                                            "Gemini и Gemini TTS — ключ владельца",
        depends=("ai_video",),
        tools=("explainer_overview", "explainer_save_mascot", "explainer_generate_sheet", "explainer_add_pose",
               "explainer_update_pose", "explainer_delete_pose", "explainer_regenerate_pose", "explainer_create",
               "explainer_status", "explainer_set_script", "explainer_update_beats", "explainer_continue",
               "explainer_cancel", "explainer_import_pilot", "explainer_gates", "explainer_set_research",
               "explainer_mark_claims", "explainer_chapter_qc", "explainer_channel_setup", "explainer_channel_status",
               "explainer_channel_add_topics", "explainer_channel_propose_topics", "explainer_channel_topic",
               "explainer_channel_run"),
        routes=("/api/explainer/*", "/api/projects/{id}/explainer*", "/api/explainer-channels"),
        ui=("вкладка «Объяснялки» на странице проекта вида ИИ-видео",
            "вкладка «Канал» (темы, расписание, автопилот) у канала объяснялок"),
        workers=("explainer",),
    ),
    Module(
        "stories", "Истории (рассказчик и сцена на каждую фразу)", "ai",
        "Озвученный сюжетный шортс «завязка → готовый клип»: рассказчик за кадром, на каждую фразу — новая сцена в "
        "одном стиле (3D-игрушки) с мягкой камерой, звуки действий из паков, субтитры по одному слову. Сценарий — "
        "Gemini; актёры, локации и сцены — библиотека мира (новые рисуются только по одобренной карточке эпизода); "
        "озвучка — Gemini TTS бесплатно или Polza.",
        cost=("network", "paid"), cost_note="первый эпизод 50 с ≈ 25–30 картинок × 3–4.5 ₽ ≈ 80–130 ₽ (Polza, по "
                                            "карточке), дальше дешевле за счёт библиотеки сцен; потолок "
                                            "STORIES_EPISODE_CAP_RUB",
        depends=("ai_video",),
        tools=("story_overview", "story_save_world", "story_save_character", "story_save_location", "story_add_scene",
               "story_generate_image", "story_delete", "story_sfx", "story_create", "story_status", "story_set_script",
               "story_update_beats", "story_continue", "story_cancel", "story_draft", "story_start"),
        routes=("/api/stories/*", "/api/projects/{id}/stories*"),
        ui=("вкладка «Истории» на странице проекта вида ИИ-видео",),
        workers=("stories",),
    ),
    Module(
        "series3d", "3D-серия (свой движок в сервисе)", "ai",
        "Проект «3D-серия»: библиотека (VRM-персонажи с перекраской и голосом, робот-помощник, комната стримерши со "
        "светом), серия — план с репликами, ракурсами и движениями камеры, эмоциями и жестами, надписями, "
        "комментариями и переходами; у плана версии. «Рендер» — задание в очереди по одному: голос, слова (Whisper), "
        "рот по голосу, 3D в Chromium, проверки рук, касаний, кадра и чёрных кадров, лист кадров, холст-клип. "
        "Голос Gemini — бесплатно, Polza — только по карточке с суммой.",
        cost=("cpu", "ram", "paid"), cost_note="3D рисуется Chromium сервиса (≈ 1–3 с на кадр без GPU); платный голос "
                                              "Polza — по карточке, потолок SERIES3D_EPISODE_CAP_RUB",
        depends=("ai_video",),
        tools=("series3d_list", "series3d_create_episode", "series3d_plan_from_script", "series3d_update_plan",
               "series3d_render", "series3d_status", "series3d_save_item", "series3d_list_templates",
               "series3d_from_template"),
        routes=("/api/series3d/*", "/api/projects/{id}/series3d*"),
        ui=("раздел «3D-серия» в материалах проекта", "тип проекта «3D-серия»"),
        workers=("series3d",),
    ),
    Module(
        "mcp", "MCP-сервер для внешних агентов", "ai",
        "Инструменты монтажа для Claude Code, Codex и любого MCP-клиента по адресу /mcp.",
        cost=(), cost_note="нагрузка — от того, что делают агенты",
        routes=("/mcp", "/api/agent/tools"),
    ),
    # ------------------------------------------------------------------ речь
    Module(
        "transcription", "Распознавание речи (Whisper)", "speech",
        "Локальный Whisper: расшифровка источника, субтитры по словам, «послушать» кусок клипа. "
        "Выключен — модель не загружается вовсе, уже загруженная выгружается.",
        cost=("cpu", "ram"), cost_note="модель 1–3 ГБ в памяти, минуты CPU на час звука",
        tools=("get_source_transcript", "listen", "generate_subtitles", "snap_subtitles_to_speech"),
        routes=("/api/sources/{id}/transcript",),
        ui=("расшифровка источника",),
    ),
    Module(
        "voices", "Голоса в субтитрах", "speech",
        "Разделение голосов: Gemini размечает, кто говорит, второй слой субтитров для собеседников.",
        cost=("network", "cpu"), cost_note="Gemini API + повторное распознавание Whisper",
        depends=("transcription",),
        tools=("separate_voices", "register_voice", "identify_voices", "list_voices", "delete_voice"),
        routes=("/api/clip-plans/{id}/voices*", "/api/voice-bank*"),
        ui=("кнопки «Голоса» в редакторе субтитров",),
    ),
    Module(
        "translation", "Перевод субтитров", "speech",
        "Иноязычный клип → субтитры на русском (только RU или RU + оригинал вторым слоем).",
        cost=("network",), cost_note="Gemini API",
        tools=("translate_subtitles",),
        routes=("POST /api/clip-plans/{id}/subtitles/translate",),
        ui=("переключатель перевода в редакторе субтитров",),
    ),
    Module(
        "dubbing", "Озвучка RU (Gemini TTS / Polza TTS)", "speech",
        "Русская озвучка переведённых субтитров. Gemini TTS — бесплатно по ключу Gemini; Polza — платно: "
        "оценка бесплатна, синтез только с подтверждением владельца в пределах бюджета.",
        cost=("network", "paid"), cost_note="Gemini TTS — бесплатно; Polza TTS — платно, только с confirm",
        depends=("translation",),
        tools=("dub_clip",),
        routes=("POST /api/clip-plans/{id}/dub",),
        ui=("блок «Озвучка RU» в редакторе субтитров",),
    ),
    Module(
        "censor", "Запикивание мата", "speech",
        "Находит мат по словам распознавания и глушит/запикивает его в клипе.",
        cost=("cpu",), cost_note="нужны слова Whisper",
        depends=("transcription",),
        tools=("censor_profanity",),
        routes=("POST /api/clip-plans/{id}/censor",),
    ),
    # ------------------------------------------------------------------ монтаж
    Module(
        "autofocus", "Автофокус и автокадрирование", "montage",
        "Поиск лица/движения в кадре для кадрирования 9:16 и автокроп видео-слоёв (OpenCV, YuNet, YOLOX).",
        cost=("cpu", "ram"), cost_note="OpenCV по кадрам источника",
        tools=("auto_focus", "auto_crop_layer"),
        routes=("POST /api/segments/{id}/autofocus", "POST /api/sources/{id}/autofocus"),
        ui=("кнопки 🎯 Автофокус",),
    ),
    Module(
        "tracking", "Трекинг объектов", "montage",
        "Слой «прилипает» к объекту в кадре: трекинг OpenCV по кадрам клипа.",
        cost=("cpu",), cost_note="OpenCV-трекер по каждому кадру",
        tools=("track_layer", "untrack_layer"),
        routes=("/api/clip-plans/{id}/track", "/api/track-jobs/*", "/api/motion/track-presets"),
        ui=("панель трекинга в инспекторе слоя",),
    ),
    Module(
        "jump_cuts", "Джамп-каты", "montage",
        "Найти паузы и слова-паразиты и вырезать их из клипа.",
        cost=("cpu",), cost_note="анализ звука клипа",
        tools=("suggest_cuts", "apply_cuts", "voice_trim"),
        routes=("/api/clip-plans/{id}/cuts/*",),
        ui=("панель ✂ Вырезы в редакторе",),
    ),
    Module(
        "pngtuber", "PNGtuber-аватар", "montage",
        "Аватар, который говорит и кричит под голос стримера.",
        cost=("cpu",), cost_note="огибающая голоса по кадрам",
        tools=("add_pngtuber",),
        routes=("POST /api/clip-plans/{id}/voice",),
    ),
    Module(
        "chroma_key", "Хромакей", "montage",
        "Зелёный фон источника → прозрачный, подложка-бэкдроп под витубера.",
        cost=("cpu",), cost_note="ffmpeg-фильтр при рендере",
        tools=("set_chroma_key",),
        routes=("POST /api/sources/{id}/detect-key", "PATCH /api/sources/{id}/chroma-key"),
        ui=("блок «Хромакей» в раскладке",),
    ),
    Module(
        "media_tools", "Медиа-инструменты", "montage",
        "Локальные модели без сети и денег: плавное слоу — RIFE дорисовывает кадры вместо повтора (slowmo, "
        "set_segment_speed smooth); фон без зелёнки — BiRefNet, картинка в PNG и короткое видео в WebM с альфой "
        "(cutout); стереть надпись или логотип со стоп-кадра и обложки — LaMa (erase_region). Лицензии MIT/Apache-2.0 "
        "(docs/NOTICE-media.md). Выключен — модели не грузятся, плавное слоу в рендере идёт повтором кадров.",
        cost=("cpu", "ram"), cost_note="модель грузится на задачу и выгружается: до ~2.5 ГБ; CPU ~1–2 с на кадр",
        tools=("slowmo", "cutout", "erase_region", "media_job_status"),
        ui=("галочка «Плавное слоу (дорисовка кадров)» в инспекторе куска",),
    ),
    Module(
        "presenter", "Ведущая", "montage",
        "3D-героиня магазина vtubika говорит голосом клипа или файла: рот по звуку, немного жестов и эмоций по словам. "
        "Сервис считает игру, кадры рисует Blender на компьютере с моделью (главный ПК или ноут) через очередь "
        "рендера, обратно — видео с прозрачным фоном в «Файлы для монтажа» (docs/presenter.md).",
        cost=("cpu",), cost_note="в сервисе — секунды; рендер на компьютере ≈ 4–8 с на секунду голоса",
        tools=("presenter_create", "presenter_status"),
        routes=("/api/presenter", "/api/presenter/*"),
    ),
    Module(
        "end_screen", "Концовка и SVG→видео", "montage",
        "Анимированная концовка-баннер с размытием и перевод SVG-анимации в webm с альфой.",
        cost=("cpu",), cost_note="headless-рендер SVG через Node",
        tools=("set_end_screen", "svg_to_webm"),
        routes=("/api/end-screen/*", "/api/clip-plans/{id}/end-screen", "/api/svg-to-webm"),
    ),
    Module(
        "covers", "Обложки", "montage",
        "Варианты обложки готового клипа (сильные кадры + крупный хук) и обложка-кадр с заголовком.",
        cost=("cpu",), cost_note="ffmpeg-кадры + композиция",
        tools=("generate_covers", "list_covers", "choose_cover", "compose_cover", "create_cover_doc", "update_cover_doc",
               "render_cover_doc", "share_cover_doc", "make_thumbnail"),
        routes=("/api/clips/{id}/covers*", "/media/clips/{id}/covers/*", "POST /api/clip-plans/{id}/cover/compose",
                "/api/cover-docs*", "/api/c/*", "/c/*"),
        ui=("варианты обложки в окне публикации", "редактор превью и ссылка на редактирование"),
    ),
    Module(
        "compilation", "Компиляции", "montage",
        "Склейка нескольких клипов в одну подборку с отсчётом.",
        cost=("cpu",), cost_note="рендер подборки",
        tools=("make_compilation",),
        routes=("POST /api/sources/{id}/compilation",),
    ),
    Module(
        "frag_movie", "Мувик под песню", "montage",
        "Фраг-мувик: бои записей игры под песню — карточка «Новое видео» запускает агента проекта с плейбуком "
        "frag-movie; текст песни по слогам вокала (align_lyrics: demucs, если настроен DEMUCS_CMD, и Whisper) и слоем "
        "строк в паузах между киллами (lyric_layers), слова «в мире игры» на поверхностях и след брошенной гранаты "
        "(track_surface, track_object); части для TikTok и подписи — из настроек проекта.",
        cost=("cpu", "ram"), cost_note="Whisper large-v3-turbo и demucs — минута-две CPU на песню",
        depends=("transcription", "agent_chat"),
        tools=("align_lyrics", "lyric_layers", "suggest_surfaces", "track_surface", "track_object"),
        routes=("POST /api/projects/{id}/frag-movie",),
        ui=("карточка «Мувик под песню» в «Новом видео»",),
    ),
    Module(
        "amv", "AMV", "montage",
        "AMV: кадры одного аниме или фильма (официальные источники) под песню — карточка «Новое видео» запускает "
        "агента проекта с плейбуком amv: разбор песни, библиотека сцен исходников (цвет, движение, свои вспышки, "
        "дубли), план по приоритетам референса (тихие части длинными кадрами, цветовые серии, родная скорость, вдох "
        "в чёрное перед дропом, кульминация одним фильмом), рендер в клип проекта и в ленту.",
        cost=("cpu", "ram"), cost_note="скан исходников — минуты CPU на час видео (один раз), рендер — минуты",
        depends=("agent_chat",),
        tools=("amv_analyze_song", "amv_index_sources", "amv_plan", "amv_render", "amv_status"),
        routes=("POST /api/projects/{id}/amv",),
        ui=("карточка «AMV» в «Новом видео»",),
    ),
    Module(
        "music_video", "Клип на песню", "ai",
        "Клип на свою песню владельца (пресет 13.11: плоский комикс или рваная бумага, 2.5D): большие слова бьют в "
        "атаки слогов вокала, склейки на долях, сцены — картинки nano-banana. Разбор песни, план, текстуры и mp4 — в "
        "сервисе; картинки — Polza, только по одобренной карточке (или настройке «Тратить без подтверждения»); "
        "кадры рисует Blender — здесь или на компьютере с Blender через очередь рендера.",
        cost=("cpu", "ram", "paid"), cost_note="картинка ≈ 3 ₽ (Polza, по карточке); Whisper и Blender — CPU/GPU минуты",
        depends=("ai_video", "transcription"),
        tools=("music_video_create", "music_video_status", "music_video_plan", "music_video_continue"),
        routes=("/api/music-video/*", "/api/projects/{id}/music-video"),
        ui=("карточка «Клип на песню» в «Новом видео»",),
        workers=("music-video",),
    ),
    Module(
        "promo", "Промо приложений", "montage",
        "Шаблон промо: телефон с записью экрана, подписи, музыка — одним вызовом build_app_promo.",
        cost=("cpu",), cost_note="рендер моушн-слоёв",
        tools=("build_app_promo",),
        routes=("POST /api/projects/{id}/promo",),
    ),
    # ------------------------------------------------------------------ библиотека
    Module(
        "web_images", "Картинки из интернета", "library",
        "Поиск картинок и мемов в интернете и добавление картинки по ссылке в «Файлы для монтажа»; архивные фото "
        "Wikimedia Commons и NASA — только CC0 и общественное достояние.",
        cost=("network",), cost_note="поисковые запросы и скачивание",
        tools=("search_web_images", "add_image_from_url", "archive_photo_search", "archive_photo_fetch"),
        routes=("POST /api/montage-assets/search", "/media/asset-preview", "POST /api/montage-assets/from-url"),
        ui=("поиск картинок на странице «Файлы для монтажа»",),
    ),
    Module(
        "web_pages", "Страницы сайтов", "library",
        "Поиск в интернете и снимки страниц сайтов (только просмотр): копия HTML, правки через HTML (подсветка, "
        "цена, обрезка), версии, слой «страница» в ролике и разбор страницы на отдельные слои-блоки — агент сам "
        "находит сайт для рекламы.",
        cost=("network", "ram"), cost_note="поиск Gemini/DuckDuckGo, headless Chromium на время снимка",
        tools=("web_search", "page_snapshot", "page_edit", "list_pages", "view_page", "page_to_layers"),
        routes=("/api/web-pages*", "POST /api/web-search"),
        ui=("вкладка «Страницы» в редакторе", "«Разобрать на слои» в карточке снимка"),
    ),
    Module(
        "paper_assets", "Бумажные ассеты", "library",
        "Бумажный коллаж кодом, без ИИ и сети: вырезки с белой каймой и тенью, рваная бумага, кремовая/крафт/газетная "
        "фактура, малярная лента, штамп, растр, «старое фото», газетная колонка и «рисуется по шагам» (APNG) — "
        "в «Файлы для монтажа»; пресеты с граблями и подбор пресета по теме.",
        cost=("cpu",), cost_note="numpy + Pillow: доли секунды – пара секунд на ассет",
        tools=("make_paper_asset", "paper_presets"),
    ),
    Module(
        "asset_ai", "ИИ для файлов монтажа", "library",
        "Gemini рисует недостающие стикеры и сам описывает загруженные файлы (что на них и когда уместны).",
        cost=("network",), cost_note="Gemini API (картинки — модель изображений)",
        tools=("generate_image",),
        routes=("POST /api/montage-assets/generate", "POST /api/montage-assets/describe",
                "POST /api/montage-assets/{id}/describe"),
        ui=("генерация картинки и ✨ описания на странице «Файлы для монтажа»",),
    ),
    # ------------------------------------------------------------------ источники
    Module(
        "downloads", "Загрузка по ссылкам (yt-dlp)", "sources",
        "Источники, отрезки видео, музыка и звуки по ссылке: YouTube, Twitch VOD, VK и всё, что умеет yt-dlp.",
        cost=("network",), cost_note="скачивание гигабайтов, прокси",
        tools=("add_source_from_url", "add_video_from_url", "add_music_from_url", "add_sound_from_url"),
        routes=("POST /api/sources/download", "POST /api/sources/{id}/redownload", "/api/downloads*", "POST /api/smotvibe/options",
                "POST /api/montage-assets/video-from-url", "POST /api/audio-tracks/from-url",
                "POST /api/video-memes/from-url"),
        ui=("ссылка в окне «Создать»",),
    ),
    Module(
        "torrents", "Источники из торрентов (aria2)", "sources",
        "Видео по magnet-ссылке или файлу .torrent: список файлов, выбор, загрузка aria2c с прогрессом; каждый "
        "выбранный видеофайл — свой источник. Раздача после загрузки выключена, отдача ограничена.",
        cost=("network",), cost_note="скачивание гигабайтов по BitTorrent (без прокси сервиса)",
        tools=("add_torrent_source", "torrent_status", "start_torrent", "cancel_torrent"),
        routes=("/api/torrents*",),
        ui=("«Торрент» в окне «Новое видео» и в «Все проекты и видео»",),
    ),
    Module(
        "twitch_chat", "Чат Twitch-VOD", "sources",
        "Импорт чата VOD (авто для Twitch-источников), всплески активности для отбора моментов, чат в клипе.",
        cost=("network",), cost_note="запросы к Twitch GQL",
        tools=("chat_activity", "get_chat"),
        routes=("/api/sources/{id}/chat*", "/api/clip-plans/{id}/chat"),
    ),
    # ------------------------------------------------------------------ публикация
    Module(
        "publishing", "Публикация на площадки", "publish",
        "Аккаунты и выкладка на YouTube, TikTok, Instagram: очередь заданий и фоновый работник выкладки.",
        cost=("network",), cost_note="загрузка роликов на площадки",
        routes=("/api/posts", "POST /ui/posts", "POST /api/clips/{id}/posts", "POST /api/clips/posts-batch", "/api/accounts*", "/api/jobs*",
                "/api/clips/{id}/publish-check", "/api/settings/session-keepalive", "/api/settings/official-api*",
                "/api/oauth/*"),
        ui=("пункты меню «Публикации» и «Аккаунты», кнопки «Опубликовать»",),
        workers=("job-worker", "session-keeper", "google-rotation"),
    ),
    Module(
        "publish_meta", "ИИ-заголовки и описания", "publish",
        "✨ Заголовок, описание и хэштеги клипа от Gemini — по кнопке и сами после каждого рендера.",
        cost=("network",), cost_note="Gemini API на каждый рендер",
        routes=("POST /api/clips/{id}/publish-meta", "PUT /api/settings/auto-publish-meta"),
        ui=("кнопка ✨ в окне публикации",),
    ),
    Module(
        "platform_stats", "Статистика площадок", "publish",
        "Просмотры и лайки опубликованного: фоновый сбор раз в STATS_INTERVAL_HOURS и «что заходит». "
        "Для TikTok — ещё удержание, досмотры и источники из TikTok Studio (раз в сутки на ролик).",
        cost=("network",), cost_note="запросы к площадкам; TikTok Studio — браузер с cookie аккаунта",
        tools=("get_performance",),
        routes=("/api/stats/*", "POST /api/manual-publications/{id}/refresh", "/api/tiktok-studio/*",
                "/api/settings/tiktok-studio-pace"),
        ui=("статистика на странице «Публикации»",),
        workers=("stats-collector",),
    ),
    Module(
        "telegram", "Telegram-бот", "publish",
        "Карточки одобрения, ответы владельца, сводки и темы проектов в Telegram.",
        cost=("network",), cost_note="long-polling Telegram",
        routes=("/api/settings/telegram*", "/api/approvals/{id}/telegram", "/api/projects/{id}/chat/telegram"),
        ui=("вкладка «Telegram» в настройках",),
    ),
    Module(
        "stream_questions", "Вопросы по стриму и выбор мемов", "ai",
        "Монтажёр спрашивает владельца с вариантами ответа: кто это, в чём шутка, брать ли момент. "
        "К моментам предлагает мемы, выбор одним нажатием. Ответы идут в контекст стрима и бриф проекта.",
        cost=("network",), cost_note="лёгкий; короткий кусочек записи кодируется при просмотре, мемы качаются по одному",
        tools=("add_stream_questions", "list_stream_answers", "add_meme_choices", "list_meme_choices",
               "list_meme_catalog"),
        routes=("/api/sources/{id}/stream-questions", "/api/sources/{id}/montage-without-answers",
                "/api/clip-plans/{id}/stream-questions", "/api/stream-questions", "/api/stream-questions/*",
                "/api/meme-moments/*", "/api/meme-options/*"),
        ui=("вкладка «Вопросы» в проекте",),
    ),
    # ------------------------------------------------------------------ автоматизация
    Module(
        "series", "Проекты-серии и каналы", "automation",
        "Серии и каналы: бриф, лор, правила владельца, гипотезы, ручные публикации и их статистика.",
        cost=(), cost_note="лёгкий, только база",
        tools=("list_channel_projects", "save_channel_project", "get_project_brief", "update_project_brief",
               "remember_fact", "note_observation", "forget_fact",
               "list_rules", "add_rule", "revoke_rule", "get_project_stats", "add_manual_publication", "tag_clip",
               "list_hypotheses", "add_hypothesis", "evaluate_hypotheses"),
        # Правка и удаление ручной публикации — основа, не модуль: ими пользуется экран клипа (app/clip_marks.py).
        routes=("/api/projects", "/api/projects/{id}", "/api/projects/{id}/brief*", "/api/projects/{id}/knowledge",
                "/api/projects/{id}/stats",
                "/api/projects/{id}/publications", "/api/projects/{id}/hypotheses*", "/api/rules*",
                "/api/hypotheses/*", "/api/manual-publications/{id}/stats", "/api/clip-plans/{id}/tags",
                "PATCH /api/sources/{id}/project"),
        ui=("серии на странице «Проекты», страница серии",),
    ),
    Module(
        "autopilot", "Автопилот канала", "automation",
        "Очередь одобрения, расписание выкладки, обучение на решениях владельца, сводки; фоновый тик.",
        cost=("network",), cost_note="фоновый проход каждые 20 с",
        depends=("publishing", "series"),
        tools=("submit_for_approval", "list_approvals", "get_schedule", "propose_rule", "approve_publication"),
        routes=("/api/approvals*", "/api/projects/{id}/autopilot*", "/api/projects/{id}/schedule"),
        ui=("пункт меню «Одобрение», автопилот на странице серии",),
        workers=("autopilot",),
    ),
    Module(
        "automation", "Авто: ссылка → клипы", "automation",
        "«Авто»: скачать, нарезать, отрендерить и отправить на одобрение одной кнопкой.",
        cost=("cpu", "network"), cost_note="весь конвейер разом",
        depends=("ai_analysis",),
        routes=("/api/auto/*", "POST /ui/auto/start"),
        ui=("пункт меню «Авто»",),
    ),
    Module(
        "vod_watch", "Наблюдатель VOD", "automation",
        "Новый эфир канала → загрузка → нарезка → одобрение, раз в минуту в фоне.",
        cost=("network", "cpu"), cost_note="yt-dlp раз в минуту, потом весь конвейер",
        depends=("automation", "downloads", "series"),
        routes=("/api/projects/{id}/vod-watch*",),
        ui=("наблюдатель на странице серии",),
        workers=("vod-watch",),
    ),
]

MODULES_BY_ID: dict[str, Module] = {m.id: m for m in MODULES}

# Инструменты без модуля: основа монтажа (всегда есть). Новый инструмент — сюда или в модуль:
# tests/test_modules.py проверяет, что каждый инструмент реестра где-то учтён ровно один раз.
CORE_TOOLS: frozenset[str] = frozenset({
    # настройки агента: что можно без владельца
    "get_agent_settings",
    # поиск проекта и клипа, новые клипы
    "list_projects", "list_clips", "get_shots", "create_clip", "create_canvas_clip",
    # окно локальной записи новым источником (app/local_import.py): ffmpeg копией, без сети
    "import_local_window",
    # смотреть клип и источник
    "get_clip", "get_transcript", "view_frame", "contact_sheet", "source_contact_sheet", "source_loudness",
    # пометки владельца на кадре для ИИ-правок (app/frame_marks_tools.py)
    "frame_marks", "resolve_frame_marks",
    # метки агента на таймлайне — вопросы владельцу с ответами (app/tacks_tools.py)
    "tacks", "pin_tack", "reply_tack",
    # дубли слоёв и кусков: варианты, в рендер идёт выбранный (app/takes_tools.py)
    "takes", "add_takes", "select_take",
    # события геймплея записи игры (app/game_events_tools.py): нокауты, убийства, смерть, бои
    "game_events",
    "export_timeline_package",
    "find_noises", "get_playbook", "list_modules", "lint_clip", "describe_tool",
    # проверка готового файла ✗/!/✓ и круги независимого проверяющего (app/clip_qc_tools.py)
    "check_render", "gauntlet_log",
    # клип против референса цифрами, лист «референс и наш», кадры «до | после» правки (app/reference_compare_tools.py)
    "compare_to_reference", "reference_compare_sheet", "fix_proof",
    # рендер клипа заданием (app/render_tools.py): без него нечего сдавать
    "render_clip", "render_status", "render_cancel",
    # пакет правок клипа одним вызовом и одной отменой (app/command_batch.py)
    "command_batch",
    # «Лента» готовых работ (app/feed_tools.py): сдать версию, вердикт владельца, отметка «выложено»
    "feed_create_work", "feed_add_version", "feed_set_status", "feed_mark_posted", "feed_list", "feed_request_ab",
    # независимый критик готового ролика перед сдачей (app/critique_tools.py)
    "critique_render",
    # «Главная» (app/home_tools.py): сводка сервиса одним вызовом
    "home_summary",
    # референсы проекта (app/references_tools.py): образцы владельца — смотреть до монтажа
    "references_list", "reference_get", "reference_add",
    # проба голоса TTS (озвучка клипа и голоса персонажей ИИ-видео); платное — только с confirm
    "tts_preview",
    # озвучка своим текстом, анализатор, дубли реплики, образец голоса для клона (app/voice_tools.py); платное — confirm
    "add_voiceover", "check_voiceover", "voice_takes", "check_voice_sample", "widen_voice_sample",
    # склейка голоса из кусков дублей и записей, слова файла голоса (app/voice_splice_tools.py); бесплатно
    "voice_splice", "voice_words",
    # слои, камера, библиотека
    "get_motion_reference", "get_motion_rules", "get_scene_reference", "preview_scene_frame", "add_layers", "update_layer", "remove_layers", "clear_layers", "group_layers", "ungroup_layers", "set_camera",
    "camera_preset", "flow_transition", "frame_shots", "idle_drift", "add_annotation", "add_physics", "add_code_layer", "code_layer_examples", "add_glitch", "list_motion_templates", "add_motion_template", "set_template_controls", "list_3d_presets",
    # графика по типу фразы и карточки стилей ролика (app/phrase_graphics.py, app/style_cards.py)
    "suggest_graphics", "list_styles", "get_style", "apply_style", "style_brief",
    # пресеты монтажа: манера (разговорный стрим, подкаст, топ) одним выбором + правила словами (app/edit_presets.py)
    "list_edit_presets", "get_edit_preset", "apply_edit_preset",
    "check_3d_plan", "list_animations",
    "list_fonts", "upload_font", "search_emoji", "list_packs", "search_pack", "list_assets",
    "upload_image", "upload_video", "add_video_from_source", "freeze_frame", "set_backdrop", "add_insert",
    "remove_insert", "auto_edit", "set_transition", "list_brands", "apply_brand", "set_nameplate",
    # видеомемы: поиск реакции, врезка в клип, описание (app/video_meme_tools.py)
    "search_video_memes", "place_video_meme", "describe_video_meme",
    # мем-эдит игры одним вызовом: рубка по долям музыки + врезки видеомемов (app/meme_edit_tools.py)
    "meme_edit",
    # план частей длинного клипа для TikTok: ≤ 58 с песни, стыки на долях, не посреди боя (app/tiktok_parts_tools.py)
    "plan_tiktok_parts",
    # субтитры (стиль и правка; распознавание — модуль transcription)
    "list_subtitle_styles", "set_subtitles", "set_subtitle_words", "edit_subtitle_lines", "emphasize_words",
    # цвет кусков и такт музыки
    "set_piece_color", "match_piece_colors", "snap_to_beats",
    # куски и кадр
    "trim_piece", "set_focus", "set_segment_speed", "set_piece_fit", "set_end_hold", "set_motion_blur", "set_layout", "detect_avatar",
    "set_format",
    "set_aspect",
    # звук
    "set_source_audio", "list_music", "mute_audio", "set_source_gain", "set_music", "audio_map",
    "set_audio_joins", "set_audio_keys", "set_music_duck", "set_audio_fx",
    # сведение: замер по стемам (app/audio_mix.py)
    "audio_mix_report", "auto_mix", "set_mix",
    # эффекты звука (app/audio_fx.py) и звуки на монтаж из пака
    "audio_fx_reference", "set_audio_chain", "auto_sfx", "audio_crossfade", "balance_sfx",
    # VST3-плагины (app/audio_plugins_api.py): эффекты на файл/слой, ноты → звук; бесплатно, локально
    "audio_plugins", "apply_audio_plugins", "render_notes", "render_song",
})

TOOL_MODULE: dict[str, str] = {tool: m.id for m in MODULES for tool in m.tools}

COST_LABELS = {"cpu": "CPU", "ram": "RAM", "gpu": "GPU", "network": "сеть", "paid": "платно"}


# --------------------------------------------------------------------------- #
# Маршруты
# --------------------------------------------------------------------------- #


def _compile_route(spec: str) -> tuple[frozenset[str] | None, re.Pattern]:
    spec = spec.strip()
    methods: frozenset[str] | None = None
    if " " in spec:
        head, spec = spec.split(" ", 1)
        methods = frozenset(m.strip().upper() for m in head.split(",") if m.strip())
    prefix = spec.endswith("*")
    path = spec[:-1] if prefix else spec
    parts = re.split(r"(\{[^}]+\})", path)
    pattern = "".join("[^/]+" if p.startswith("{") else re.escape(p) for p in parts if p)
    return methods, re.compile("^" + pattern + (".*" if prefix else "/?") + "$")


_ROUTES: list[tuple[str, frozenset[str] | None, re.Pattern]] = [
    (m.id, *_compile_route(spec)) for m in MODULES for spec in m.routes
]


def modules_for_route(method: str, path: str) -> list[str]:
    """Модули, к которым относится запрос (обычно один; дочерний адрес — бывает два)."""
    method = (method or "").upper()
    out = []
    for module_id, methods, pattern in _ROUTES:
        if methods is not None and method not in methods and not (method == "HEAD" and "GET" in methods):
            continue
        if pattern.match(path) and module_id not in out:
            out.append(module_id)
    return out


# --------------------------------------------------------------------------- #
# Состояние
# --------------------------------------------------------------------------- #

_store_getter: Callable[[], Any] | None = None
_cache: dict[int, tuple[Any, float, dict[str, bool]]] = {}
_cache_lock = threading.Lock()


def bind_store(getter: Callable[[], Any] | None) -> None:
    """Хранилище по умолчанию (main.py): для проверок, у которых store под рукой нет
    (загрузка Whisper, список инструментов)."""
    global _store_getter
    _store_getter = getter


def _resolve(store: Any) -> Any:
    if store is not None:
        return store
    if _store_getter is None:
        return None
    try:
        return _store_getter()
    except Exception:  # noqa: BLE001 - нет хранилища — модули по умолчанию
        return None


def _split_env(name: str) -> set[str]:
    return {x.strip().lower() for x in re.split(r"[,\s;]+", os.getenv(name, "") or "") if x.strip()}


def env_overrides() -> dict[str, bool]:
    """``MODULES_DISABLED`` / ``MODULES_ENABLED`` (id через запятую, ``all`` — все).
    Включение сильнее выключения, если модуль назван в обоих."""
    off, on = _split_env(ENV_DISABLED), _split_env(ENV_ENABLED)
    out: dict[str, bool] = {}
    for module_id in MODULES_BY_ID:
        if "all" in off or module_id in off:
            out[module_id] = False
        if "all" in on or module_id in on:
            out[module_id] = True
    return out


def _stored(store: Any) -> dict[str, bool]:
    if store is None:
        return {}
    key = id(store)
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit is not None:
            ref, at, flags = hit
            if ref() is store and now - at < CACHE_TTL_SEC:
                return flags
    try:
        raw = store.get_app_setting_value(SETTING_KEY, {}) or {}
    except Exception:  # noqa: BLE001 - нет таблицы/базы — по умолчанию
        raw = {}
    flags = {str(k): bool(v) for k, v in raw.items() if str(k) in MODULES_BY_ID} if isinstance(raw, dict) else {}
    try:
        ref = weakref.ref(store)
    except TypeError:  # pragma: no cover - хранилище без weakref
        return flags
    with _cache_lock:
        _cache[key] = (ref, now, flags)
    return flags


def invalidate(store: Any = None) -> None:
    with _cache_lock:
        if store is None:
            _cache.clear()
        else:
            _cache.pop(id(store), None)


def own_flags(store: Any = None) -> dict[str, bool]:
    """Флаг каждого модуля без учёта зависимостей: env → сохранённое → по умолчанию."""
    stored = _stored(_resolve(store))
    env = env_overrides()
    return {m.id: env.get(m.id, stored.get(m.id, m.default)) for m in MODULES}


def _effective(own: dict[str, bool]) -> dict[str, bool]:
    out: dict[str, bool] = {}

    def visit(module_id: str, trail: tuple[str, ...] = ()) -> bool:
        if module_id in out:
            return out[module_id]
        if module_id in trail:  # цикл зависимостей — считаем выключенным (тест не даст его завести)
            return False
        mod = MODULES_BY_ID[module_id]
        value = bool(own.get(module_id, mod.default)) and all(
            visit(dep, trail + (module_id,)) for dep in mod.depends)
        out[module_id] = value
        return value

    for module_id in MODULES_BY_ID:
        visit(module_id)
    return out


def enabled_map(store: Any = None) -> dict[str, bool]:
    """Работает ли модуль: свой флаг, все зависимости и права текущего пользователя (RBAC)."""
    eff = _effective(own_flags(store))
    try:
        from app.users import allowed_modules_for_current_user

        allowed = allowed_modules_for_current_user()
        if allowed is not None:
            eff = {mid: bool(on and mid in allowed) for mid, on in eff.items()}
    except Exception:
        pass
    return eff


def is_enabled(module_id: str, store: Any = None) -> bool:
    if module_id not in MODULES_BY_ID:
        return True  # основа — всегда
    return enabled_map(store)[module_id]


def require(module_id: str, store: Any = None) -> None:
    if not is_enabled(module_id, store):
        raise ModuleDisabled(module_id)


def module_of_tool(name: str) -> str | None:
    return TOOL_MODULE.get(name)


def tool_enabled(name: str, store: Any = None) -> bool:
    module_id = TOOL_MODULE.get(name)
    return module_id is None or is_enabled(module_id, store)


def disabled_tool_error(name: str) -> dict:
    module_id = TOOL_MODULE.get(name) or ""
    return {"ok": False, "error": str(ModuleDisabled(module_id)), "module": module_id, "module_disabled": True}


def blocked_route(method: str, path: str, store: Any = None) -> str | None:
    """Выключенный модуль, которому принадлежит адрес, или None."""
    ids = modules_for_route(method, path)
    if not ids:
        return None
    state = enabled_map(store)
    blocked = next((i for i in ids if not state.get(i, True)), None)
    if blocked == "agent_chat" and state.get("editor_agent", True):
        # Чат клипа живёт на адресах переписок, а принадлежит монтажёру: страница «Чат» выключена, он работает.
        from app.project_chat_threads import clip_chat_route

        if clip_chat_route(path, _resolve(store)):
            return None
    return blocked


def disabled_payload(module_id: str) -> dict:
    mod = MODULES_BY_ID.get(module_id)
    return {"detail": str(ModuleDisabled(module_id)), "error": "module_disabled", "module": module_id,
            "module_name": mod.name if mod else module_id}


# --------------------------------------------------------------------------- #
# Зависимости и переключение
# --------------------------------------------------------------------------- #


def dependents(module_id: str) -> list[str]:
    """Все модули, что (через цепочку) зависят от этого."""
    out: list[str] = []
    frontier = [module_id]
    while frontier:
        current = frontier.pop()
        for mod in MODULES:
            if current in mod.depends and mod.id not in out:
                out.append(mod.id)
                frontier.append(mod.id)
    return [m.id for m in MODULES if m.id in out]


def requirements(module_id: str) -> list[str]:
    """Всё, без чего модуль не работает (через цепочку)."""
    out: list[str] = []
    frontier = list(MODULES_BY_ID[module_id].depends)
    while frontier:
        current = frontier.pop()
        if current in out:
            continue
        out.append(current)
        frontier.extend(MODULES_BY_ID[current].depends)
    return [m.id for m in MODULES if m.id in out]


class ModuleLocked(ValueError):
    def __init__(self, module_ids: list[str]):
        self.module_ids = module_ids
        names = ", ".join(f"«{MODULES_BY_ID[i].name}»" for i in module_ids)
        super().__init__(f"{names}: задано переменной окружения {ENV_DISABLED}/{ENV_ENABLED} — меняется только там")


def plan(changes: dict[str, bool], store: Any = None) -> dict:
    """Что изменится от запроса: явные изменения + каскад. Ничего не сохраняет."""
    unknown = [k for k in changes if k not in MODULES_BY_ID]
    if unknown:
        raise ValueError("нет такого модуля: " + ", ".join(unknown))
    own = own_flags(store)
    env = env_overrides()
    target = dict(own)
    requested = {k: bool(v) for k, v in changes.items()}
    # Сначала включения (с тем, без чего они не работают), потом выключения (с зависящими):
    # выключение в том же запросе сильнее.
    for module_id, value in requested.items():
        if value:
            target[module_id] = True
            for dep in requirements(module_id):
                target[dep] = True
    for module_id, value in requested.items():
        if not value:
            target[module_id] = False
            for child in dependents(module_id):
                target[child] = False
    before, after = _effective(own), _effective(target)
    changed = {k: v for k, v in target.items() if v != own[k]}
    locked = [k for k in changed if k in env]
    also_on = [m.id for m in MODULES if after[m.id] and not before[m.id] and m.id not in requested]
    also_off = [m.id for m in MODULES if not after[m.id] and before[m.id] and m.id not in requested]
    return {"flags": target, "changed": changed, "also_on": also_on, "also_off": also_off, "locked": locked,
            "before": before, "after": after}


def set_modules(store: Any, changes: dict[str, bool]) -> dict:
    """Сохранить переключение (с каскадом) и перезапустить/остановить работников."""
    result = plan(changes, store)
    if result["locked"]:
        raise ModuleLocked(result["locked"])
    stored = dict(_stored(store))
    for module_id, value in result["changed"].items():
        stored[module_id] = bool(value)
    # Явно включённые по каскаду тоже пишем: иначе их «по умолчанию» могло бы позже поменяться.
    store.set_app_setting(SETTING_KEY, {k: stored[k] for k in MODULES_BY_ID if k in stored})
    invalidate(store)
    turned_off = [m for m in MODULES if result["before"][m.id] and not result["after"][m.id]]
    for mod in turned_off:
        _on_disabled(mod.id)
    sync_workers(store)
    _log.info("modules: %s", ", ".join(f"{k}={'on' if v else 'off'}" for k, v in result["changed"].items()) or "—")
    return result


def _on_disabled(module_id: str) -> None:
    """Отдать память сразу: выключенный Whisper не ждёт таймера простоя."""
    if module_id == "transcription":
        try:
            from app.subtitles.whisper_local import WhisperSubtitleProvider

            WhisperSubtitleProvider.unload()
        except Exception as exc:  # noqa: BLE001 - выгрузка — удобство
            _log.info("whisper unload failed: %s", exc)


# --------------------------------------------------------------------------- #
# Фоновые работники
# --------------------------------------------------------------------------- #


@dataclass
class _Worker:
    module_id: str
    label: str
    getter: Callable[[], Any]


_WORKERS: list[_Worker] = []
_workers_lock = threading.Lock()
_workers_started = False


def register_worker(module_id: str, label: str, getter: Callable[[], Any]) -> None:
    """Работник с ``start()``/``stop()``; ``getter`` — тесты подменяют объекты в main."""
    if module_id not in MODULES_BY_ID:
        raise KeyError(module_id)
    with _workers_lock:
        _WORKERS[:] = [w for w in _WORKERS if w.label != label]
        _WORKERS.append(_Worker(module_id, label, getter))


def _thread_alive(obj: Any) -> bool:
    thread = getattr(obj, "_thread", None)
    return bool(thread is not None and thread.is_alive())


def start_workers(store: Any = None) -> None:
    """Старт сервиса: запустить работников включённых модулей."""
    global _workers_started
    _workers_started = True
    sync_workers(store)


def stop_workers() -> None:
    global _workers_started
    _workers_started = False
    with _workers_lock:
        workers = list(_WORKERS)
    for w in reversed(workers):
        try:
            w.getter().stop()
        except Exception as exc:  # noqa: BLE001
            _log.warning("worker %s stop failed: %s", w.label, exc)


def sync_workers(store: Any = None) -> None:
    """Работники в соответствии с модулями: выключенным — stop, включённым — start.
    До старта сервиса (``start_workers``) ничего не запускает: тесты и импорт main."""
    if not _workers_started:
        return
    state = enabled_map(store)
    with _workers_lock:
        workers = list(_WORKERS)
    for w in workers:
        try:
            obj = w.getter()
            if state.get(w.module_id, True):
                obj.start()
            elif _thread_alive(obj):
                obj.stop()
        except Exception as exc:  # noqa: BLE001 - один работник не валит остальных
            _log.warning("worker %s sync failed: %s", w.label, exc)


def workers_view(store: Any = None) -> list[dict]:
    state = enabled_map(store)
    with _workers_lock:
        workers = list(_WORKERS)
    out = []
    for w in workers:
        try:
            alive = _thread_alive(w.getter())
        except Exception:  # noqa: BLE001
            alive = False
        out.append({"name": w.label, "module": w.module_id, "module_enabled": state.get(w.module_id, True),
                    "running": alive})
    return out


# --------------------------------------------------------------------------- #
# Вид для API / MCP
# --------------------------------------------------------------------------- #


def describe(store: Any = None) -> dict:
    own = own_flags(store)
    state = _effective(own)
    env = env_overrides()
    mods = []
    for m in MODULES:
        blocked_by = [d for d in requirements(m.id) if not state[d]]
        mods.append({
            "id": m.id, "name": m.name, "group": m.group, "description": m.description,
            "cost": list(m.cost), "cost_note": m.cost_note, "depends": list(m.depends),
            "dependents": dependents(m.id), "default": m.default,
            "enabled": state[m.id], "flag": own[m.id], "blocked_by": blocked_by,
            "locked": "env" if m.id in env else None,
            "tools": list(m.tools), "routes": list(m.routes), "ui": list(m.ui), "workers": list(m.workers),
        })
    return {"groups": [{"id": g, "name": n} for g, n in GROUPS], "modules": mods,
            "env": {"disabled": ENV_DISABLED, "enabled": ENV_ENABLED}}


def resources(store: Any = None) -> dict:
    """Живая картинка, дёшево: память процесса, потоки, работники, очередь тяжёлых задач."""
    from app import memory

    rss = memory.rss_mb()
    if rss is None:
        try:  # не Linux (Windows-разработка) — psutil, если стоит
            import psutil  # type: ignore[import-not-found]

            rss = round(psutil.Process().memory_info().rss / (1024 * 1024), 1)
        except Exception:  # noqa: BLE001
            rss = None
    out: dict[str, Any] = {"rss_mb": rss, "threads": threading.active_count(), "workers": workers_view(store)}
    try:
        from app.heavy_queue import HEAVY

        out["heavy"] = HEAVY.status()
    except Exception:  # noqa: BLE001
        out["heavy"] = None
    try:
        from app.subtitles.whisper_local import WhisperSubtitleProvider

        out["whisper_loaded"] = [key[0] for key in list(WhisperSubtitleProvider._models)]
    except Exception:  # noqa: BLE001
        out["whisper_loaded"] = []
    return out


def names(ids: Iterable[str]) -> list[str]:
    return [MODULES_BY_ID[i].name for i in ids if i in MODULES_BY_ID]
