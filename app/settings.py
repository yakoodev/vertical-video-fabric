from __future__ import annotations

import os
import secrets
from pathlib import Path

# Адрес расширения browser-extension/ в Chrome и Edge: id вычислен из "key" в его manifest.json и не меняется.
BROWSER_EXTENSION_ORIGIN = "chrome-extension://nmhfjjfmmidnfhfjmpglcfaogegfiedg"


class Settings:
    def __init__(self) -> None:
        root = Path(__file__).resolve().parents[1]
        self.root_dir = root
        self.data_dir = Path(os.getenv("DATA_DIR", root / "data")).resolve()
        self.upload_dir = self.data_dir / "uploads"
        self.source_dir = self.data_dir / "sources"
        self.clip_dir = self.data_dir / "clips"
        self.banner_dir = self.data_dir / "banners"
        self.audio_dir = self.data_dir / "audio"
        self.subtitle_dir = self.data_dir / "subtitles"
        self.storyboard_dir = self.data_dir / "storyboards"
        self.whisper_model_dir = self.data_dir / "whisper-models"
        self.tmp_dir = self.data_dir / "tmp"
        self.runtime_dir = self.data_dir / "runtime"
        self.log_dir = self.data_dir / "logs"
        self.db_path = self.data_dir / "app.sqlite"
        self.secret_key_path = self.data_dir / "secret.key"
        # Контент моушн-слоёв: шрифты лежат в репозитории, паки (эмодзи, стикеры,
        # звуки, мемы) качает tools/fetch_packs.py при сборке образа.
        self.motion_fonts_dir = Path(os.getenv("MOTION_FONTS_DIR", root / "vendor" / "fonts")).resolve()
        self.motion_packs_dir = Path(os.getenv("MOTION_PACKS_DIR", root / "vendor" / "packs")).resolve()
        # Свои шрифты (app/user_fonts.py) — в данных, не в репозитории; нет — data/fonts.
        self.user_fonts_dir = Path(os.environ["USER_FONTS_DIR"]).resolve() if os.getenv("USER_FONTS_DIR") else None
        self.node_bin = os.getenv("NODE_BIN", "node")
        self.youtube_helper = Path(
            os.getenv("YOUTUBE_HELPER", root / "node" / "youtube-upload.mjs")
        ).resolve()
        # Моушн-слои (docs/motion/spec.md): Node-компоновщик рисует слои и камеру
        # тем же TS-кодом, что и превью в браузере. Пути по умолчанию — от корня
        # репозитория, в контейнере это /app/node/… и /app/vendor/fonts.
        self.motion_node = os.getenv("MOTION_NODE", "node").strip() or "node"
        self.motion_compositor = Path(
            os.getenv("MOTION_COMPOSITOR", root / "node" / "motion-render.mjs")
        ).resolve()
        self.motion_fonts_dir = Path(os.getenv("MOTION_FONTS_DIR", root / "vendor" / "fonts")).resolve()
        self.motion_timeout_seconds = int(os.getenv("MOTION_TIMEOUT_SECONDS", str(60 * 30)))
        # Тяжёлые задачи (рендер, распознавание Whisper, автофокус) — очередью, по столько
        # сразу (app/heavy_queue.py): параллельные рендеры и generate_subtitles + auto_focus
        # выбивали контейнер за лимит памяти 6 ГБ. 0 — без очереди (как раньше).
        self.heavy_jobs_concurrency = int(os.getenv("HEAVY_JOBS_CONCURRENCY", "1") or 0)
        # Кадры для агента (view_frame, contact_sheet) — своей очередью, по столько сразу.
        self.frame_jobs_concurrency = int(os.getenv("FRAME_JOBS_CONCURRENCY", "2") or 0)
        # Сторож памяти (app/memory_guard.py): тяжёлая задача ждёт, пока после её старта у машины
        # останется HEAVY_MEM_RESERVE_MB (ПК общий: рядом идёт чужая модель голоса на 6–9 ГБ).
        self.heavy_mem_guard = os.getenv("HEAVY_MEM_GUARD", "1").strip().lower() not in {"0", "false", "no", "off"}
        self.heavy_mem_reserve_mb = float(os.getenv("HEAVY_MEM_RESERVE_MB", "3072") or 0)
        self.heavy_mem_cgroup_reserve_mb = float(os.getenv("HEAVY_MEM_CGROUP_RESERVE_MB", "300") or 0)
        self.heavy_mem_wait_max_sec = float(os.getenv("HEAVY_MEM_WAIT_MAX_SEC", "1800") or 0)
        self.heavy_mem_poll_sec = float(os.getenv("HEAVY_MEM_POLL_SEC", "5") or 5)
        self.posting_proxy_url = os.getenv("POSTING_PROXY_URL", "").strip()
        self.provider_mode = os.getenv("POSTING_PROVIDER_MODE", "real").strip().lower()
        self.worker_poll_seconds = float(os.getenv("WORKER_POLL_SECONDS", "2"))
        # Мастер-файл для площадок перед выкладкой (app/publish_master.py): auto — чинить только
        # то, что не по спецификации (без лишнего перекодирования), always — всегда заново в
        # мастер, off — отдавать файл клипа как есть (как раньше).
        self.publish_master_mode = os.getenv("PUBLISH_MASTER", "auto").strip().lower() or "auto"
        self.publish_master_crf = float(os.getenv("PUBLISH_MASTER_CRF", "17") or 17)
        self.publish_master_preset = os.getenv("PUBLISH_MASTER_PRESET", "medium").strip() or "medium"
        # Длина GOP мастера, с: YouTube советует закрытый GOP в половину частоты кадров.
        self.publish_master_gop_sec = float(os.getenv("PUBLISH_MASTER_GOP_SEC", "0.5") or 0.5)
        self.publish_master_audio_bitrate = os.getenv("PUBLISH_MASTER_AUDIO_BITRATE", "320k").strip() or "320k"
        # Ниже 1080p (720×1280 у ИИ-видео) — поднять до 1080 по короткой стороне: площадки
        # раздают 1080p-версию только тем, кто прислал хотя бы 1080p.
        self.publish_master_upscale = _truthy(os.getenv("PUBLISH_MASTER_UPSCALE", "true"))
        # Повторы шагов загрузки, которые безопасно повторить (до публикации поста): сеть, 429, 5xx.
        self.publish_upload_retries = int(os.getenv("PUBLISH_UPLOAD_RETRIES", "2") or 0)
        self.publish_upload_retry_seconds = float(os.getenv("PUBLISH_UPLOAD_RETRY_SECONDS", "5") or 0)
        # User-Agent веб-загрузки TikTok: лучше того браузера, из которого взяты cookie аккаунта
        # (пусто — прежний встроенный).
        self.tiktok_user_agent = os.getenv("TIKTOK_USER_AGENT", "").strip()
        # Своё расширение браузера (browser-extension/) ходит к /api/accounts с токеном: CORS только этим адресам.
        # По умолчанию — Chrome/Edge-расширение с ключом из его manifest.json; через запятую можно добавить другие.
        self.browser_extension_origins = tuple(
            item.rstrip("/") for item in _csv(os.getenv("BROWSER_EXTENSION_ORIGINS", "") or BROWSER_EXTENSION_ORIGIN))
        # YouTube после загрузки: аудитория «не для детей» (false), «для детей» (true) или не трогать
        # (unset — как раньше); категория — id YouTube (20 игры, 24 развлечения, 1 фильмы и
        # анимация…), пусто — не трогать.
        self.youtube_made_for_kids = os.getenv("YOUTUBE_MADE_FOR_KIDS", "false").strip().lower()
        self.youtube_category_id = os.getenv("YOUTUBE_CATEGORY_ID", "").strip()
        # Статистика опубликованных клипов (app/platform_stats.py): раз в N часов
        # по одной ссылке с паузой — площадки не любят частых запросов. 0 — без фона.
        self.stats_interval_hours = float(os.getenv("STATS_INTERVAL_HOURS", "6") or 0)
        self.stats_pause_seconds = float(os.getenv("STATS_PAUSE_SECONDS", "8") or 0)
        self.external_http_retries = int(os.getenv("EXTERNAL_HTTP_RETRIES", "3"))
        self.external_http_retry_seconds = float(os.getenv("EXTERNAL_HTTP_RETRY_SECONDS", "2"))
        self.external_download_timeout_seconds = int(os.getenv("EXTERNAL_DOWNLOAD_TIMEOUT_SECONDS", str(15 * 60)))
        self.max_upload_bytes = int(os.getenv("MAX_UPLOAD_BYTES", str(8 * 1024 * 1024 * 1024)))
        # Kinobox-style player sites (Smotvibe and its clones: gromfaer.top, …) keep
        # appearing under new brands, so the list is extendable without a code change.
        # Accepts brands ("gromfaer") or full hosts ("player.example.com").
        self.player_page_hosts = _csv(os.getenv("PLAYER_PAGE_HOSTS", ""))
        self.tiktok_vendor_root = Path(
            os.getenv("TIKTOK_VENDOR_ROOT", "/opt/TiktokAutoUploader")
        )
        self.auth_enabled = _truthy(os.getenv("POSTING_AUTH_ENABLED", "true"))
        self.api_token = os.getenv("POSTING_API_TOKEN", "").strip()
        self.auth_cookie_name = os.getenv("POSTING_AUTH_COOKIE_NAME", "vvf_token").strip() or "vvf_token"
        self.ai_video_provider = os.getenv("AI_VIDEO_PROVIDER", "mock").strip().lower() or "mock"
        self.ai_analysis_stale_seconds = int(os.getenv("AI_ANALYSIS_STALE_SECONDS", str(2 * 60 * 60)))
        self.subtitle_provider = os.getenv("SUBTITLE_PROVIDER", "mock").strip().lower() or "mock"
        # Long episodes are analyzed in time windows so the model covers the whole
        # runtime instead of skimming one stretch. Windowing kicks in only when the
        # source is meaningfully longer than one window.
        self.analysis_window_seconds = float(os.getenv("ANALYSIS_WINDOW_SECONDS", "780"))
        self.analysis_window_overlap_seconds = float(os.getenv("ANALYSIS_WINDOW_OVERLAP_SECONDS", "30"))
        # Анализ под горизонталь 16:9 (обычное видео, не шортс): потолок длины готового клипа,
        # который просим у модели. По умолчанию прежний (180 с); «до нескольких минут» — задать больше.
        # Переопределяется настройкой приложения landscape_max_clip_sec.
        self.landscape_max_clip_seconds = float(os.getenv("LANDSCAPE_MAX_CLIP_SECONDS", "180"))
        # Как модель называет моменты (app/ai/service_sentences.py): timestamps — секундами по видео (прежний путь,
        # он же откат), sentences — номерами фраз расшифровки с проверкой и вторым кругом. Настройка приложения
        # analysis_picker важнее.
        self.analysis_picker = os.getenv("ANALYSIS_PICKER", "timestamps").strip().lower()
        # Local motion+audio action detector (provider "action"): no LLM/tokens.
        self.action_max_clips = int(os.getenv("ACTION_MAX_CLIPS", "18"))
        self.action_min_clip_seconds = float(os.getenv("ACTION_MIN_CLIP_SECONDS", "20"))
        self.action_max_clip_seconds = float(os.getenv("ACTION_MAX_CLIP_SECONDS", "60"))
        # Lead-in / tail padding captures the build-up and aftermath around a peak;
        # merge-gap stitches nearby bursts into one fuller scene instead of slivers.
        self.action_lead_seconds = float(os.getenv("ACTION_LEAD_SECONDS", "4"))
        self.action_tail_seconds = float(os.getenv("ACTION_TAIL_SECONDS", "3"))
        self.action_merge_gap_seconds = float(os.getenv("ACTION_MERGE_GAP_SECONDS", "12"))
        # Local Whisper (faster-whisper) — accurate word-level timestamps with VAD,
        # which is far more reliable than LLM-guessed timings for karaoke subtitles.
        # Финальная громкость клипа под площадки (два прохода loudnorm, видео копией).
        self.render_loudnorm = os.getenv("RENDER_LOUDNORM", "1").strip().lower() not in ("0", "false", "no")
        self.render_loudnorm_target = float(os.getenv("RENDER_LOUDNORM_TARGET", "-14"))
        # Автосведение (app/audio_mix.auto_mix) после сборки объяснялки и ИИ-видео: музыка под голосом,
        # ducking по фразам, звуки под голос. AUTO_MIX=0 — собирать как раньше.
        self.auto_mix = os.getenv("AUTO_MIX", "1").strip().lower() not in ("0", "false", "no")
        # Стоп-кадр в конце клипа (с), пока затухает звук; 0 — без него.
        self.render_end_hold_sec = float(os.getenv("RENDER_END_HOLD_SEC", "0.5"))
        self.whisper_model_size = os.getenv("WHISPER_MODEL_SIZE", "small").strip() or "small"
        self.whisper_device = os.getenv("WHISPER_DEVICE", "cpu").strip() or "cpu"
        self.whisper_compute_type = os.getenv("WHISPER_COMPUTE_TYPE", "int8").strip() or "int8"
        # Модель Whisper выгружается после стольких секунд простоя (и перед рендером /
        # автофокусом): в памяти лежит не дольше пачки распознаваний.
        self.whisper_idle_unload_sec = float(os.getenv("WHISPER_IDLE_UNLOAD_SEC", "120") or 0)
        # Голосовой монтаж прогревает Whisper при открытии монтажки и держит его столько простоя (потом выгружает).
        self.voice_whisper_idle_sec = float(os.getenv("VOICE_WHISPER_IDLE_SEC", "600") or 0)
        # TinyASR (app/tiny_asr.py) — быстрый распознаватель русской речи: расшифровка исходников и голосовые команды.
        # Нет программы или модели в папке — всё распознаёт Whisper. TINYASR=0 — не использовать.
        self.tinyasr = os.getenv("TINYASR", "1").strip().lower() not in ("0", "false", "no", "off")
        self.tinyasr_dir = Path(os.getenv("TINYASR_DIR", "").strip() or "/opt/tinyasr")
        self.tinyasr_threads = int(os.getenv("TINYASR_THREADS", "4") or 4)
        self.polza_api_key = os.getenv("POLZA_API_KEY", "").strip()
        # Озвучка RU (app/dubbing.py): ПЛАТНАЯ (Polza TTS) — по умолчанию выключена. Включает
        # владелец (DUBBING_ENABLED=1); даже тогда каждый запуск — confirm и потолок бюджета.
        self.dubbing_enabled = _truthy(os.getenv("DUBBING_ENABLED", "0"))
        # Потолок одного запуска, ₽: больше не разрешит никакой budget_rub из запроса.
        self.dubbing_max_budget_rub = float(os.getenv("DUBBING_MAX_BUDGET_RUB", "200") or 200)
        # ИИ-видео (app/aivideo.py): ПЛАТНАЯ генерация картинок/озвучки через Polza — по умолчанию
        # выключена (сухой прогон работает всегда). Даже включённая — только по одобренной
        # владельцем карточке этапа и в пределах потолков: запуск, серия (черновик/качество),
        # месяц проекта и месяц всех ИИ-видео проектов вместе.
        self.aivideo_enabled = _truthy(os.getenv("AIVIDEO_ENABLED", "0"))
        self.aivideo_max_budget_rub = float(os.getenv("AIVIDEO_MAX_BUDGET_RUB", "2500") or 2500)
        self.aivideo_month_cap_rub = float(os.getenv("AIVIDEO_MONTH_CAP_RUB", "3000") or 3000)
        self.aivideo_image_model = (os.getenv("AIVIDEO_IMAGE_MODEL", "google/gemini-nano-banana-2.1").strip()
                                    or "google/gemini-nano-banana-2.1")
        # Видео планов (этап video): модель по умолчанию; проект выбирает свою (video_model). Пусто —
        # по режиму серии: качество — bytedance/seedance-2, черновик — minimax/hailuo-3-max.
        self.aivideo_video_model = os.getenv("AIVIDEO_VIDEO_MODEL", "").strip()
        self.aivideo_poll_timeout_sec = float(os.getenv("AIVIDEO_POLL_TIMEOUT_SEC", "240") or 240)
        # Объяснялки (app/explainer.py): потолок одной карточки ролика (новые позы + платная озвучка),
        # сверх — отказ ещё при запросе. 45 с с нуля ≈ 18 поз × 3 ₽ + озвучка ≈ 57 ₽.
        self.explainer_video_cap_rub = float(os.getenv("EXPLAINER_VIDEO_CAP_RUB", "150") or 150)
        # Объяснялки: 4 точки согласования владельца (тема и ресерч → текст до озвучки → раскадровка → ролик,
        # app/explainer_gates.py) у новых роликов. 0 — по-старому, без остановок (ролик может включить сам).
        self.explainer_gates = os.getenv("EXPLAINER_GATES", "1").strip().lower() not in ("0", "false", "no", "off")
        # Истории (app/stories.py): потолок одной карточки эпизода (новые сцены, листы актёров, плиты
        # локаций, кадр стиля, платная озвучка). Первый эпизод 50 с ≈ 25–30 картинок × 3–4.5 ₽ ≈ 80–130 ₽.
        self.stories_episode_cap_rub = float(os.getenv("STORIES_EPISODE_CAP_RUB", "200") or 200)
        # 3D-серии в сервисе (app/s3d_*.py): потолок карточки серии (платные голоса реплик); папка VRM-моделей и
        # клипов мокапа CMU (в образе — /data/runtime/vrm; на компьютере владельца — D:/vvf-offload/vtubika/vrm/vendor).
        self.series3d_episode_cap_rub = float(os.getenv("SERIES3D_EPISODE_CAP_RUB", "150") or 150)
        self.series3d_vrm_dir = Path(os.getenv("SERIES3D_VRM_DIR", "") or (self.runtime_dir / "vrm"))
        self.polza_tts_model = os.getenv("POLZA_TTS_MODEL", "elevenlabs/eleven-v4").strip() or "elevenlabs/eleven-v4"
        self.polza_tts_voice = os.getenv("POLZA_TTS_VOICE", "brian").strip() or "brian"
        # Язык речи Polza TTS (language_code, app/tts_language.py): auto — по тексту фразы (кириллица → ru), ru, en.
        self.polza_tts_language = os.getenv("POLZA_TTS_LANGUAGE", "auto").strip().lower() or "auto"
        # Бесплатная озвучка (app/dubbing.py GeminiTTS) по тому же ключу Gemini: модель и голос
        # по умолчанию. Список голосов — app/dubbing.py GEMINI_TTS_VOICES.
        self.gemini_tts_model = os.getenv("GEMINI_TTS_MODEL", "gemini-3.8-flash-tts").strip() or "gemini-3.8-flash-tts"
        self.gemini_tts_voice = os.getenv("GEMINI_TTS_VOICE", "Kore").strip() or "Kore"
        # Защита синтеза Gemini TTS (app/dubbing.GeminiTTS._guarded): Whisper слушает первые 2.5 с, не тот текст —
        # синтез ещё раз. 0 — без проверки (тесты; машина без Whisper).
        self.tts_guard = os.getenv("TTS_GUARD", "1").strip().lower() not in ("0", "false", "no", "off", "")
        # Эмоция из разметки реплики ([шёпотом]…) — указанием Gemini TTS (app/voice_markup.py). По умолчанию выкл.:
        # 13.11 модель зачитывала указания вслух; включено — add_voiceover слышит зачитанное и повторяет без него.
        self.gemini_tts_style_hints = _truthy(os.getenv("GEMINI_TTS_STYLE_HINTS", "0"))
        self.polza_base_url = os.getenv("POLZA_BASE_URL", "https://polza.ai/api/v1").strip()
        self.polza_video_model = os.getenv(
            "POLZA_VIDEO_MODEL", "google/gemini-2.5-pro-preview"
        ).strip()
        self.polza_transcribe_model = os.getenv(
            "POLZA_TRANSCRIBE_MODEL", "openai/gpt-4o-transcribe"
        ).strip()
        # Polza VLM mode (provider "polza"): Whisper transcript + sampled frames fed
        # to a vision model. Frames are sampled every N seconds and analyzed in
        # time windows so a long film fits comfortably in each request.
        self.polza_frame_interval_seconds = float(os.getenv("POLZA_FRAME_INTERVAL_SECONDS", "10"))
        self.polza_frame_width = int(os.getenv("POLZA_FRAME_WIDTH", "512"))
        self.polza_window_seconds = float(os.getenv("POLZA_WINDOW_SECONDS", "600"))
        self.gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
        # HTTP(S)-прокси для запросов к Gemini (Google режет запросы из РФ).
        self.gemini_proxy_url = os.getenv("GEMINI_PROXY_URL", "").strip()
        # Прокси для скачивания исходников, когда напрямую не выходит (видео-CDN
        # Twitch бывает недоступен). Только запасной путь: сначала качаем напрямую.
        self.download_proxy_url = os.getenv("DOWNLOAD_PROXY_URL", "").strip()
        # Запас места в каталоге источников сверх размера загрузки: ENOSPC посреди
        # 12-гигабайтного VOD уже случался. Размер узнаём у yt-dlp заранее (отдельный
        # запуск --dump-json; DOWNLOAD_SIZE_PROBE=0 — не спрашивать, только запас).
        self.download_free_reserve_gb = float(os.getenv("DOWNLOAD_FREE_RESERVE_GB", "2") or 0)
        self.download_size_probe = os.getenv("DOWNLOAD_SIZE_PROBE", "1").strip().lower() not in {"0", "false", "no", "off"}
        # Источник из торрента (app/torrents.py, aria2c): потолок выбранного за раз, ГБ; отдача пирам, пока качаем
        # (формат aria2: 256K, 1M; 0 — без предела); сколько торрентов сразу. Раздача после загрузки выключена всегда.
        self.aria2_bin = os.getenv("ARIA2_BIN", "aria2c").strip() or "aria2c"
        self.torrent_max_gb = float(os.getenv("TORRENT_MAX_GB", "60") or 60)
        # Отдача во время загрузки: обмен «ты мне — я тебе» у пиров, при слишком низком потолке они отвечают медленнее.
        self.torrent_upload_limit = os.getenv("TORRENT_UPLOAD_LIMIT", "1M").strip() or "1M"
        self.torrent_max_active = int(os.getenv("TORRENT_MAX_ACTIVE", "2") or 2)
        # Порты для входящих пиров: по одному на одновременный торрент (диапазон проброшен в docker-compose).
        # aria2 принимает диапазон «A-B» в listen-port/dht-listen-port: каждый процесс берёт свободный порт из него.
        _port = int(os.getenv("TORRENT_LISTEN_PORT", "51413") or 51413)
        self.torrent_listen_port = f"{_port}-{_port + max(1, self.torrent_max_active) - 1}"
        # Ждать метаданные magnet (пиры с info), выбора файлов человеком и хоть одного байта при загрузке, с.
        self.torrent_metadata_timeout_sec = float(os.getenv("TORRENT_METADATA_TIMEOUT_SEC", "180") or 180)
        self.torrent_select_timeout_sec = float(os.getenv("TORRENT_SELECT_TIMEOUT_SEC", "3600") or 3600)
        self.torrent_stall_timeout_sec = float(os.getenv("TORRENT_STALL_TIMEOUT_SEC", "1800") or 1800)
        # Торрент НЕ идёт через прокси Gemini/загрузок. Свой прокси — только явно; у aria2 он касается лишь
        # HTTP(S)-трекеров и веб-сидов, пиры и DHT всегда напрямую.
        self.torrent_proxy_url = os.getenv("TORRENT_PROXY_URL", "").strip()
        self.gemini_base_url = os.getenv(
            "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"
        ).strip()
        self.gemini_video_model = os.getenv("GEMINI_VIDEO_MODEL", "gemini-4-neon").strip()
        # Cheap text-only model for publishing metadata (title/description/hashtags).
        self.gemini_text_model = os.getenv("GEMINI_TEXT_MODEL", "gemini-4-neon").strip()
        # Заголовок/описание/хэштеги сами после рендера клипа (app/ai/publish_meta.auto_meta_after_render),
        # если включено и в настройках (app_settings auto_publish_meta) и задан ключ Gemini. 0 — выключено
        # целиком (тесты: без сети).
        self.auto_publish_meta = os.getenv("AUTO_PUBLISH_META", "1").strip().lower() not in {"0", "false", "no", "off"}
        # 🤖 ИИ-монтаж reasons over timecodes and speech — defaults to the (smarter)
        # analysis model; a few thousand tokens per clip.
        self.gemini_montage_model = os.getenv("GEMINI_MONTAGE_MODEL", self.gemini_video_model).strip()
        # ✨ ИИ выбирает лучшие judges a few hundred moments in one call — worth the
        # smarter model (a few cents), so it defaults to the montage/analysis one.
        self.gemini_pick_model = os.getenv("GEMINI_PICK_MODEL", self.gemini_montage_model).strip()
        # 💬 ИИ-монтажёр в редакторе и чат агента (app/ai/editor_agent.py, project_chat). 13.11 владелец по итогам
        # слепого сравнения: gemini-3.1-pro «немощная» — ни в сервисе, ни в тестах её не используем; 3.8-flash
        # сделала на уровне Opus и дешевле.
        self.gemini_agent_model = os.getenv("GEMINI_AGENT_MODEL", "gemini-4-neon").strip()
        # Модели на выбор в шапке чата с агентом (GET /api/chat/models): «модель» или «модель=подпись» через запятую.
        # Модель агента и модели анализа/текста/монтажа добавляются к списку сами.
        self.gemini_chat_models = _csv(os.getenv(
            "GEMINI_CHAT_MODELS",
            "gemini-4-neon=основная,gemini-3.8-flash=запасная",
        ))
        # Голосовой монтаж: команда — 1–5 вызовов, важна скорость (замер 29.11 в docs/specs/voice-editing.md).
        self.gemini_voice_model = os.getenv("GEMINI_VOICE_MODEL", "gemini-3.1-flash-lite").strip() or "gemini-3.1-flash-lite"
        self.agent_max_steps = int(os.getenv("AGENT_MAX_STEPS", "25"))
        # MCP tools/list (app/mcp_catalog.py): core — основа + find_tools/call_tool (по умолчанию), all — все
        # инструменты, или «core,группа,имя» через запятую. Вызвать по имени можно любой — список ни при чём.
        self.mcp_tools = os.getenv("MCP_TOOLS", "core").strip() or "core"
        # Рисует недостающие стикеры для «Файлов для монтажа» (только оригинальные).
        self.gemini_image_model = os.getenv("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-image").strip()
        self.gemini_transcribe_model = os.getenv(
            "GEMINI_TRANSCRIBE_MODEL", "gemini-3.1-flash-lite"
        ).strip()
        self.gemini_transcribe_fallback_models = _csv(
            os.getenv(
                "GEMINI_TRANSCRIBE_FALLBACK_MODELS",
                "gemini-2.5-flash,gemini-2.5-flash-lite,gemini-flash-lite-latest",
            )
        )
        self.gemini_file_poll_seconds = float(os.getenv("GEMINI_FILE_POLL_SECONDS", "5"))
        self.gemini_file_timeout_seconds = float(os.getenv("GEMINI_FILE_TIMEOUT_SECONDS", "900"))
        self.gemini_http_retries = int(os.getenv("GEMINI_HTTP_RETRIES", "5"))
        self.gemini_http_retry_seconds = float(os.getenv("GEMINI_HTTP_RETRY_SECONDS", "2"))
        self.gemini_http_retry_cap_seconds = float(os.getenv("GEMINI_HTTP_RETRY_CAP_SECONDS", "30"))
        self.gemini_upload_chunk_bytes = int(
            os.getenv("GEMINI_UPLOAD_CHUNK_BYTES", str(8 * 1024 * 1024))
        )
        self.artemox_api_key = os.getenv("ARTEMOX_API_KEY", "").strip()
        self.artemox_base_url = os.getenv("ARTEMOX_BASE_URL", "https://api.artemox.com/v1").strip()
        self.artemox_video_model = os.getenv("ARTEMOX_VIDEO_MODEL", "gemini-2.0-flash-lite").strip()
        self.artemox_transcribe_model = os.getenv(
            "ARTEMOX_TRANSCRIBE_MODEL", "gemini-2.0-flash-lite"
        ).strip()

    def ensure_dirs(self) -> None:
        for path in (
            self.data_dir,
            self.upload_dir,
            self.source_dir,
            self.clip_dir,
            self.banner_dir,
            self.audio_dir,
            self.subtitle_dir,
            self.storyboard_dir,
            self.whisper_model_dir,
            self.tmp_dir,
            self.runtime_dir,
            self.log_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)

    def ensure_api_token(self) -> str:
        if not self.auth_enabled:
            return ""
        if self.api_token:
            return self.api_token
        token_path = self.data_dir / "api_token.txt"
        token_path.parent.mkdir(parents=True, exist_ok=True)
        if token_path.exists():
            self.api_token = token_path.read_text(encoding="utf-8").strip()
            if self.api_token:
                return self.api_token
        self.api_token = secrets.token_urlsafe(32)
        token_path.write_text(self.api_token, encoding="utf-8")
        try:
            os.chmod(token_path, 0o600)
        except OSError:
            pass
        return self.api_token


def _truthy(value: str) -> bool:
    return value.strip().lower() not in {"0", "false", "no", "off"}


def _csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


settings = Settings()
