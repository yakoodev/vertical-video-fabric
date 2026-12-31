"""Инструменты чата с агентом (страница «Чат» и чат проекта, ``app/project_chat.py``).

Набор — тот же реестр, что у MCP (``app/agent_tools.py``): проектные инструменты, клиповые
(монтаж, субтитры, звук…), поиск и нарезка источников. Но все ~100 объявлений в каждый ход —
это ~30 тысяч токенов, поэтому инструменты идут **группами**:

* ``BASE`` — всегда: проект (бриф, правила, гипотезы, одобрение, расписание), найти клип,
  посмотреть его (``get_clip``, ``view_frame``, ``contact_sheet``), проверить перед сдачей
  (``lint_clip``), плейбуки и ``load_tools``;
* ``GROUPS`` — подгружаются по запросу модели (``load_tools(["montage"])``) или по словам
  владельца (``preload_for``) и остаются у переписки, пока её не начали заново;
* всё остальное из реестра, не попавшее ни в одну группу, — группа ``other``: новый
  инструмент MCP сразу доступен и в чате.

Опасные действия (``DANGEROUS``: публикация, удаление клипа, снятие всех слоёв, отмена
правила) чат не выполняет сам: вызов превращается в карточку «Подтвердить?» в переписке,
а выполняет его ``project_chat.decide_confirmation`` по кнопке владельца.

Здесь же — свои инструменты чата (запуск нарезки источника, источник по ссылке, публикация
одобренного, удаление клипа) и превью результатов для карточек в чате.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from pathlib import Path
from typing import Any, Callable

from app import agent_tools
from app.agent_tools import ImageResult, Tool, ToolContext, ToolError, _obj
from app.settings import settings

_log = logging.getLogger(__name__)

LOAD_TOOLS = "load_tools"

# Всегда в объявлениях (плюс все проектные инструменты и инструменты чата).
# ``lint_clip`` (app/lint_tools.py) — проверка перед сдачей: ничего не меняет, нужна перед каждым
# submit_for_approval, поэтому всегда под рукой, а не в группе. ``render_clip``/``render_status`` — тоже: без них агент
# чата писал «рендер соберётся автоматически» (эксперимент 12.11), инструмента рендера у него не было.
BASE = ("list_projects", "list_clips", "get_clip", "get_transcript", "view_frame", "contact_sheet",
        "get_performance", "get_playbook", "lint_clip", "render_clip", "render_status")

GROUPS: dict[str, tuple[str, tuple[str, ...]]] = {
    "montage": ("слои, камера, мемы-вставки, автомонтаж, пресет монтажа (манера: стрим, подкаст, топ), переходы, бренд, "
                "обложка, привязка к долям", (
        "list_edit_presets", "get_edit_preset", "apply_edit_preset",
        "auto_edit", "add_layers", "update_layer", "remove_layers", "clear_layers", "group_layers", "ungroup_layers",
        "set_camera", "camera_preset", "flow_transition", "frame_shots", "idle_drift", "add_annotation", "add_physics", "add_code_layer", "code_layer_examples", "set_motion_blur", "add_glitch",
        "add_insert", "remove_insert", "search_video_memes", "place_video_meme", "describe_video_meme",
        "get_motion_reference", "get_motion_rules", "add_pngtuber", "freeze_frame", "set_backdrop",
        "set_transition", "list_brands", "apply_brand", "compose_cover", "generate_covers", "list_covers",
        "choose_cover", "create_cover_doc", "update_cover_doc", "render_cover_doc", "share_cover_doc", "make_thumbnail", "track_layer", "untrack_layer", "snap_to_beats", "get_scene_reference",
        "preview_scene_frame", "suggest_surfaces", "track_surface", "track_object")),
    "subtitles": ("субтитры: распознать, стиль, слова, строки, голоса и кто говорит (банк голосов), сверка с речью, "
                  "эмфаза слов, перевод на русский, озвучка RU, текст песни мувика по слогам", (
        "generate_subtitles", "set_subtitles", "set_subtitle_words", "edit_subtitle_lines", "separate_voices",
        "list_subtitle_styles", "translate_subtitles", "dub_clip", "tts_preview", "emphasize_words", "align_lyrics",
        "lyric_layers", "snap_subtitles_to_speech", "register_voice", "identify_voices", "delete_voice")),
    "audio": ("звук: карта звука, мат, громкость, музыка, звуки, дорожки", (
        "audio_map", "listen", "find_noises", "censor_profanity", "mute_audio", "set_source_gain", "set_music",
        "list_music", "add_music_from_url", "add_sound_from_url", "set_music_duck", "set_audio_fx",
        "set_audio_keys", "set_audio_joins", "set_source_audio", "source_loudness", "audio_mix_report", "auto_mix", "balance_sfx", "set_mix", "audio_fx_reference",
        "set_audio_chain", "auto_sfx", "audio_crossfade")),
    "cuts": ("куски и кадр: вырезы, обрезка, скорость/реверс куска, цвет куска, фокус, где аватар/вебка, раскладка, "
             "хромакей и фон без зелёнки, формат, части для TikTok, плавное слоу (дорисовка кадров)", (
        "suggest_cuts", "apply_cuts", "voice_trim", "trim_piece", "set_segment_speed", "set_piece_color", "match_piece_colors",
        "set_end_hold", "set_focus", "auto_focus",
        "auto_crop_layer", "detect_avatar",
        "set_piece_fit", "set_layout", "set_chroma_key", "set_format", "set_aspect", "plan_tiktok_parts", "slowmo",
        "cutout")),
    "voice": ("голос: озвучить клип или холст текстом (add_voiceover), проверить озвучку, пробы голосов, банк голосов, "
              "склейка голоса из кусков дублей", (
        "add_voiceover", "check_voiceover", "voice_takes", "tts_preview", "check_voice_sample", "widen_voice_sample",
        "list_voices", "voice_splice", "voice_words")),
    "presenter": ("ведущая: 3D-героиня vtubika говорит голосом клипа или файла, видео с прозрачным фоном слоем", (
        "presenter_create", "presenter_status")),
    "screens": ("плашка с именем, концовка, промо приложения, холст", (
        "set_nameplate", "set_end_screen", "build_app_promo", "create_canvas_clip")),
    "assets": ("библиотека: картинки и видео по ссылке, поиск мемов, шрифты, паки, генерация, бумажные ассеты коллажа, "
               "вырезать фон без зелёнки, стереть надпись с картинки", (
        "list_assets", "search_web_images", "add_image_from_url", "archive_photo_search", "archive_photo_fetch",
        "add_video_from_url", "add_video_from_source",
        "upload_image", "upload_video", "generate_image", "list_fonts", "upload_font", "search_emoji", "list_packs",
        "search_pack", "svg_to_webm", "make_paper_asset", "paper_presets", "cutout", "erase_region", "media_job_status")),
    "sources": ("исходники: расшифровка, склейки планов, лист кадров, чат Twitch, новый клип, компиляция, "
                "новый источник из торрента или окном локальной записи", (
        "get_source_transcript", "get_shots", "source_contact_sheet", "chat_activity", "get_chat", "create_clip",
        "make_compilation", "import_local_window", "add_torrent_source", "torrent_status", "start_torrent", "cancel_torrent")),
    "feed": ("лента готовых работ: сдать версию с файлами, вердикт владельца, отметка «выложено», сравнение вслепую "
             "двух версий; сводка сервиса; "
             "независимый критик готового ролика перед сдачей, проверка готового файла ✗/!/✓ и круги проверяющего, "
             "сравнение с референсом цифрами и листом, кадры «до | после» правки", (
        "feed_create_work", "feed_add_version", "feed_set_status", "feed_mark_posted", "feed_list", "feed_request_ab",
        "home_summary", "critique_render", "check_render", "gauntlet_log", "compare_to_reference",
        "reference_compare_sheet", "fix_proof")),
    # До 17.11 эти лежали в «other», и агент их не находил: реклама сайта (плейбук ad-voiceover) без web_search и
    # page_*, мувик (frag-movie) без game_events — первое задание карточки так и писало «группа other».
    "web": ("сайты как материал: поиск в интернете, снимок страницы, правка копии, слой page, блоки страницы слоями", (
        "web_search", "page_snapshot", "page_edit", "page_to_layers", "list_pages", "view_page")),
    "game": ("записи игры: события (ноки, киллы, бои, уничтожение отряда), мем-эдит боёв одним вызовом", (
        "game_events", "meme_edit")),
    "motion": ("шаблоны моушна и 3D-пресеты слоя scene: галерея шаблонов, вставка, графика по типу фразы, стили ролика "
               "(карточки), 3D-стиль/свет/камера, анимации", (
        "list_motion_templates", "add_motion_template", "set_template_controls", "suggest_graphics", "list_styles", "get_style", "apply_style",
        "style_brief",
        "list_3d_presets", "check_3d_plan", "list_animations")),
    # 3D-серии были в базе (9 объявлений в каждом ходе любого проекта) — теперь группа: по словам и у проекта series3d.
    "series3d": ("3D-серии своим движком: эпизоды, шаблоны, план по сценарию, правка плана, рендер, библиотека", (
        "series3d_list", "series3d_create_episode", "series3d_list_templates", "series3d_from_template",
        "series3d_plan_from_script", "series3d_update_plan", "series3d_render", "series3d_status",
        "series3d_save_item")),
    # Проектные, но не в базе: 18 объявлений в каждом ходе чата — дорого, подгружаются по словам.
    "ai_video": ("ИИ-видео с нуля: сценарий, персонажи, локации, этапы с оценкой и карточкой, сборка серии", (
        "aiv_create_project", "aiv_get_project", "aiv_update_style", "aiv_define_character", "aiv_add_look",
        "aiv_define_location", "aiv_write_script", "aiv_update_script", "aiv_update_shot", "aiv_get_script",
        "aiv_estimate", "aiv_request_approval", "aiv_regenerate", "aiv_run_approved", "aiv_retry_job", "aiv_job_status",
        "aiv_select_version", "aiv_check_consistency", "aiv_check_continuity", "aiv_check_video", "aiv_block_shot",
        "aiv_assemble", "tts_preview")),
    "explainer": ("объяснялки: маскот, библиотека поз, ролик «тема → клип», карточка на новые позы", (
        "explainer_overview", "explainer_save_mascot", "explainer_generate_sheet", "explainer_add_pose",
        "explainer_update_pose", "explainer_delete_pose", "explainer_regenerate_pose", "explainer_create",
        "explainer_status", "explainer_set_script", "explainer_update_beats", "explainer_continue",
        "explainer_cancel", "explainer_import_pilot", "explainer_gates", "explainer_set_research",
        "explainer_mark_claims", "explainer_chapter_qc", "explainer_channel_setup", "explainer_channel_status",
        "explainer_channel_add_topics", "explainer_channel_propose_topics", "explainer_channel_topic",
        "explainer_channel_run", "tts_preview")),
    "stories": ("истории: мир, актёры, локации, библиотека сцен, эпизод «завязка → клип», карточка на новые сцены", (
        "story_overview", "story_save_world", "story_save_character", "story_save_location", "story_add_scene",
        "story_generate_image", "story_delete", "story_sfx", "story_create", "story_status", "story_set_script",
        "story_update_beats", "story_continue", "story_cancel", "story_draft", "story_start", "tts_preview")),
    "music_video": ("клип на песню владельца: разбор песни по слогам, план сцен, карточка на картинки, кадры, клип", (
        "music_video_create", "music_video_status", "music_video_plan", "music_video_continue", "list_music",
        "add_music_from_url")),
    # Референсы проекта: плейбуки называют references_list — группа подгружается с плейбуком (preload_groups), и
    # у проекта с главными референсами — в каждом ходе (app/project_chat._project_groups).
    "references": ("референсы проекта: примеры стиля владельца — список с заметками «что взять», разбор и лист "
                   "кадров, добавить по ссылке", (
        "references_list", "reference_get", "reference_add")),
    "amv": ("AMV: кадры одного аниме/фильма под песню — разбор песни, сцены исходников, план по референсу, рендер", (
        "amv_analyze_song", "amv_index_sources", "amv_plan", "amv_render", "amv_status", "source_contact_sheet",
        "list_music", "add_music_from_url")),
}

# Слова владельца → какие группы сразу дать модели (экономит лишний круг load_tools).
_PRELOAD = {
    "montage": ("смонтир", "монтаж", "хук", "слой", "титр", "наезд", "камер", "мем", "гифк", "панчлайн", "обложк",
                "в такт", "долям", "доли", "в бит", "битам", "3d", "3д", "сцен", "анимац", "на поверхн", "граффити",
                "превью", "миниатюр", "thumbnail",
                "гранат", "траектор", "след броска", "пресет монтаж", "подкаст", "топ-спис"),
    "subtitles": ("субтитр", "сабы", "подпис", "перевод", "переведи", "ключев", "эмфаз", "текст песни", "мувик",
                  "align_lyrics", "lyric_layers"),
    "voice": ("озвуч", "голос", "диктор", "закадр", "tts", "начитк", "реклам", "склей", "дубл"),
    "audio": ("звук", " мат", "мата", "запикай", "заглуш", "громк", "музык", "тише", "громче"),
    "cuts": ("вырез", "обреж", "обрез", "подрежь", "кадрир", "фокус", "формат", "16:9", "9:16", "раскладк",
             "слоу", "замедл", "ускор", "реверс", "задом", "цвет", "баланс", "экспоз", "светлее", "темнее",
             "аватар", "вебк", "тикток-част", "части для тикток", "части тикток", "плавн", "без зелёнки", "без зеленки"),
    "presenter": ("ведущ", "героин", "говорящая голова", "presenter"),
    "screens": ("плашк", "концовк", "end screen", "промо", "холст"),
    "assets": ("картинк", "библиотек", "шрифт", "архивн", "фото nasa", "commons", "коллаж", "вырезк", "бумаг",
               "без фона", "убери фон", "вырежи фон", "фон убрать", "надпис", "логотип", "водяной знак", "вотермарк"),
    "sources": ("исходник", "расшифровк", "новый клип", "нарез", "момент", "компиляц", "торрент", "magnet", "магнет"),
    "ai_video": ("ии-видео", "ии видео", "сценари", "раскадров", "персонаж", "шот-лист", "серию с нуля"),
    "explainer": ("объяснял", "маскот", "библиотек поз", "позы маскота", "темы канала", "очередь тем"),
    "stories": ("истори", "рассказчик", "эпизод", "библиотек сцен", "актёр", "актер"),
    "music_video": ("клип на песню", "музыкальн клип", "музыкальный клип", "клип под песню", "music video",
                    "music_video"),
    "amv": ("amv", "амв", "аниме-клип", "аниме клип", "аниме-эдит", "аниме эдит", "anime edit", "amv_"),
    "feed": ("лент", "запощ", "выложил", "выложено", "выложен", "сдай работ", "сдать работ", "вердикт", "сводк",
             "что ждёт", "критик", "свежим взглядом", "свежим глазом"),
    "web": ("сайт", "реклам", "страниц", "лендинг", "магазин", "web_search", "page_"),
    "game": ("мувик", "фраг", "мем-эдит", "мем эдит", "боёв", "боев", "килл", "нокнул", "ноки", "апекс", "apex",
             "game_events", "meme_edit"),
    "motion": ("шаблон", "моушн", "3d", "3д", "пресет", "анимац", "стиль ролика", "рисограф", "чертёж", "1-бит",
               "маркер на бумаге", "графику к", "бриф стил"),
    "references": ("референс", "как в том ролик", "как в примере", "по примеру", "в стиле этого", "reference"),
    "series3d": ("3d-сери", "3д-сери", "3d сери", "3д сери", "series3d", "серию в 3d", "серию в 3д"),
}

# Опасное — только через карточку подтверждения в чате: что владелец увидит на кнопке.
DANGEROUS = {
    "approve_publication": "Опубликовать",
    "delete_clip": "Удалить клип",
    "clear_layers": "Снять все слои клипа",
    "revoke_rule": "Отменить правило",
}
# Платное: озвучка через Polza — карточка, только когда реально синтезируем (оценка бесплатна).
PAID_LABELS = {"dub_clip": "Озвучить по-русски (платно, Polza TTS)",
               "tts_preview": "Проба голоса (платно, Polza TTS)",
               "add_voiceover": "Озвучить клип (платно, Polza TTS)"}

# В чате проекта и его видео эти инструменты работают только с этим проектом: лор одного проекта не должен попасть
# в разговор о другом. В общем чате проекта нет, там можно назвать любой.
PROJECT_BOUND = {
    "get_project_brief", "update_project_brief", "remember_fact", "note_observation", "forget_fact", "list_rules", "add_rule", "revoke_rule",
    "get_project_stats", "list_hypotheses", "add_hypothesis", "evaluate_hypotheses", "add_manual_publication",
    "add_stream_questions", "list_stream_answers", "add_meme_choices", "list_meme_choices", "get_agent_settings",
    # Холст ложится в проект чата; чужой project_id отсюда — отказ (эксперимент 12.11: холсты всех прогонов в одной куче).
    "create_canvas_clip", "list_clips",
    # Референсы — свои у каждого проекта (app/references_tools.py).
    "references_list", "reference_get", "reference_add",
}

# Где лежат кадры из view_frame / contact_sheet для превью в чате.
MEDIA_SUBDIR = "chat_media"
MAX_RESULT_PREVIEW = 1500

# Сервисы main.py (загрузки, анализ) — ставит роутер чата; тесты подменяют.
SERVICES: dict[str, Callable[[], Any]] = {}


# --------------------------------------------------------------------------- #
# Свои инструменты чата
# --------------------------------------------------------------------------- #


def h_load_tools(_ctx: ToolContext, args: dict) -> dict:
    groups = [str(g) for g in args.get("groups") or [] if str(g) in all_groups()]
    if not groups:
        raise ToolError("укажи groups: " + ", ".join(all_groups()))
    return {"ok": True, "loaded": groups,
            "tools": {g: list(group_tools(g)) for g in groups},
            "note": "инструменты этих групп доступны со следующего вызова"}


def _analysis_provider(requested: str) -> str:
    provider = str(requested or "").strip().lower()
    if provider in ("gemini", "action"):
        return provider
    # Платный Polza не берём никогда; без ключа Gemini — бесплатный ffmpeg-детектор действия.
    return "gemini" if settings.gemini_api_key else "action"


def h_analyze_source(ctx: ToolContext, args: dict) -> dict:
    source_id = int(args.get("source_id") or 0)
    source = ctx.store.get_source(source_id)
    if ctx.project_hint and source.get("project_id") not in (None, ctx.project_hint):
        raise ToolError(f"источник #{source_id} из другого проекта: в этом чате режем только свои видео")
    from app.stream_questions import montage_refusal

    paused = montage_refusal(ctx.store, source_id)
    if paused:
        return paused
    if source.get("status") not in ("ready", "succeeded", None, ""):
        raise ToolError(f"источник #{source_id} ещё не готов: {source.get('status')}")
    provider = _analysis_provider(args.get("provider") or "")
    factory = SERVICES.get("analysis")
    service = factory() if factory else None
    if service is None:
        from app.ai.service import VideoAnalysisService

        service = VideoAnalysisService(ctx.store)
    prompt = str(args.get("prompt") or "").strip() or None

    def work() -> None:
        try:
            service.run_analysis(source_id, provider=provider, prompt=prompt)
        except Exception as exc:  # noqa: BLE001 - ошибка анализа видна в «Очереди» и в источнике
            _log.warning("chat: analysis of source %s failed: %s", source_id, exc)

    threading.Thread(target=work, name=f"chat-analyze-{source_id}", daemon=True).start()
    return {"ok": True, "started": True, "source_id": source_id, "provider": provider,
            "note": "нарезка запущена в фоне — прогресс в «Очереди»; черновики появятся на вкладке «Черновики» "
                    "проекта (list_clips по этому source_id, когда закончится)"}


def h_add_source_from_url(ctx: ToolContext, args: dict) -> dict:
    url = str(args.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        raise ToolError("нужна ссылка http(s)")
    factory = SERVICES.get("downloads")
    service = factory() if factory else None
    if service is None:
        raise ToolError("загрузки недоступны в этом процессе")
    ingestor = SERVICES.get("ingestor")
    project_id = ctx.project_hint
    extra: dict[str, Any] = {}
    if project_id:  # «нарежь новый стрим» в чате проекта: видео ложится в этот проект, как из «Новое видео»
        def assign(source: dict) -> None:
            from app import projects as P

            P.set_source_project(ctx.store, int(source["id"]), int(project_id))

        extra["on_source"] = assign
    task = service.start(url, quality=str(args.get("quality") or ""), ingestor=ingestor() if ingestor else None, **extra)
    where = "ляжет в этот проект, " if project_id else ""
    return {"ok": True, "download": {k: task.get(k) for k in ("id", "status", "label", "url")},
            "note": f"скачивание в фоне (видно в «Очереди»); видео {where}когда появится источник — list_projects, "
                    "потом analyze_source(source_id)"
                    + ("" if project_id else "; в проект-серию добавить — save_channel_project(add_source_ids=[id])")}


def h_approve_publication(ctx: ToolContext, args: dict) -> dict:
    from app import autopilot as A

    approval_id = int(args.get("approval_id") or 0)
    result = A.decide(ctx.store, approval_id, "approve", comment=str(args.get("comment") or ""), actor="chat")
    return {"ok": True, "status": result.get("status"), "approval": result.get("approval")}


def h_delete_clip(ctx: ToolContext, args: dict) -> dict:
    clip_id = int(args.get("clip_id") or 0)
    plan = ctx.store.get_clip_plan(clip_id, include_segments=False)
    ctx.store.delete_clip_plan(clip_id)
    return {"ok": True, "deleted": clip_id, "title": plan.get("title") or ""}


def chat_only_tools() -> list[Tool]:
    return [
        Tool(
            LOAD_TOOLS, "Подгружаю инструменты",
            "Подгрузить группу инструментов (их объявления не входят в каждый ход ради токенов): "
            f"groups — список из {', '.join(all_groups())} (что в какой — в системном промпте). Подгружай только "
            "нужные заданию: каждая группа — тысячи токенов в каждом ходе. Пример: монтаж — "
            "load_tools([\"montage\"]). / Load tool groups.",
            _obj({"groups": {"type": "array", "items": {"type": "string", "enum": all_groups()}}}, ["groups"]),
            h_load_tools, scope="global",
            label=lambda a: "Подгружаю инструменты: " + ", ".join(str(g) for g in a.get("groups") or []),
        ),
        Tool(
            "analyze_source", "Запускаю нарезку",
            "Пока владелец не ответил на вопросы по этому видео, откажет: сначала ответы, потом нарезка. "
            "Запустить ИИ-нарезку источника (поиск моментов → клипы-кандидаты), в фоне: source_id (list_projects), "
            "provider gemini (по умолчанию, если есть ключ) или action (бесплатно, по динамике кадра), prompt — "
            "что искать (необязательно). Платный Polza не используется. / Start AI analysis of a source.",
            _obj({"source_id": {"type": "integer"}, "provider": {"type": "string", "enum": ["gemini", "action"]},
                  "prompt": {"type": "string"}}, ["source_id"]),
            h_analyze_source, mutating=True, scope="global",
            label=lambda a: f"Запускаю нарезку источника #{a.get('source_id')}",
        ),
        Tool(
            "add_source_from_url", "Скачиваю источник",
            "Новый источник по ссылке (YouTube, Twitch VOD, прямой mp4): скачивание в фоне. url, quality "
            "(необязательно). Картинку/гифку/мем В КЛИП — не это, а add_image_from_url / add_video_from_url "
            "(группа assets). / Download a new source video by URL.",
            _obj({"url": {"type": "string"}, "quality": {"type": "string"}}, ["url"]),
            h_add_source_from_url, mutating=True, scope="global",
            label=lambda a: f"Скачиваю источник: {str(a.get('url') or '')[:60]}",
        ),
        Tool(
            "approve_publication", "Публикую",
            "Одобрить карточку публикации (approval_id из list_approvals) — клип уйдёт в публикацию по "
            "расписанию. ОПАСНО: выполняется только после подтверждения владельца кнопкой в чате. "
            "/ Approve a publication card (owner confirms in chat).",
            _obj({"approval_id": {"type": "integer"}, "comment": {"type": "string"}}, ["approval_id"]),
            h_approve_publication, mutating=True, scope="global",
            label=lambda a: f"Публикую карточку #{a.get('approval_id')}",
        ),
        Tool(
            "delete_clip", "Удаляю клип",
            "Удалить клип (clip_id); готовые рендеры остаются (их могли опубликовать). ОПАСНО: только после подтверждения владельца кнопкой "
            "в чате. / Delete a clip (owner confirms in chat).",
            _obj({"clip_id": {"type": "integer"}}, ["clip_id"]),
            h_delete_clip, mutating=True, scope="global",
            label=lambda a: f"Удаляю клип #{a.get('clip_id')}",
        ),
    ]


_CHAT_TOOLS: list[Tool] | None = None


def _chat_tools() -> list[Tool]:
    global _CHAT_TOOLS
    if _CHAT_TOOLS is None:
        _CHAT_TOOLS = chat_only_tools()
    return _CHAT_TOOLS


# --------------------------------------------------------------------------- #
# Группы
# --------------------------------------------------------------------------- #


def all_tools(store: Any = None) -> dict[str, Tool]:
    """Всё, что умеет чат: реестр MCP целиком + инструменты чата — только включённых
    модулей (app/modules.py)."""
    from app import modules

    out = {t.name: t for t in agent_tools.list_tools(include_discovery=True, store=store)}
    state = modules.enabled_map(store)
    for tool in _chat_tools():
        if state.get(modules.module_of_tool(tool.name) or "", True):
            out[tool.name] = tool
    return out


def _project_tool_names() -> list[str]:
    return [t.name for t in agent_tools._project_tools()]


def base_names() -> list[str]:
    grouped = _grouped()
    names = [*(n for n in _project_tool_names() if n not in grouped), *BASE, *[t.name for t in _chat_tools()]]
    known = all_tools()
    return list(dict.fromkeys(n for n in names if n in known))


def _grouped() -> set[str]:
    return {n for _d, names in GROUPS.values() for n in names}


def group_tools(group: str) -> tuple[str, ...]:
    if group == "other":
        taken = set(base_names()) | _grouped()
        return tuple(n for n in all_tools() if n not in taken)
    known = all_tools()
    return tuple(n for n in GROUPS.get(group, ("", ()))[1] if n in known)


def all_groups() -> list[str]:
    return [*GROUPS, "other"]


def group_of(name: str) -> str | None:
    for group in all_groups():
        if name in group_tools(group):
            return group
    return None


def groups_hint() -> str:
    lines = []
    for group in all_groups():
        desc = GROUPS[group][0] if group in GROUPS else "остальное"
        names = group_tools(group)
        if names:
            lines.append(f"• {group} — {desc}: {', '.join(names)}")
    return "\n".join(lines)


def preload_for(text: str) -> list[str]:
    low = str(text or "").lower()
    return [g for g, words in _PRELOAD.items() if any(w in low for w in words)]


def active_names(groups: list[str]) -> list[str]:
    names = base_names()
    for group in groups:
        names += [n for n in group_tools(group) if n not in names]
    return names


def declarations(groups: list[str], json_schema: bool = True) -> list[dict]:
    """Объявления функций Gemini: база + подгруженные группы; клиповым — clip_id первым аргументом."""
    from app.ai.editor_agent_contents import _openapi_schema

    known = all_tools()
    out = []
    for name in active_names(groups):
        tool = known[name]
        schema = json.loads(json.dumps(tool.parameters))
        if tool.scope == "clip":  # как в MCP: клиповому инструменту — clip_id
            schema.setdefault("properties", {})
            schema["properties"] = {"clip_id": {"type": "integer", "description": "id клипа"},
                                    **schema["properties"]}
            schema["required"] = ["clip_id", *[r for r in schema.get("required", []) if r != "clip_id"]]
        decl: dict = {"name": tool.name, "description": tool.description}
        decl["parametersJsonSchema" if json_schema else "parameters"] = schema if json_schema else \
            _openapi_schema(schema)
        out.append(decl)
    return out


# --------------------------------------------------------------------------- #
# Выполнение
# --------------------------------------------------------------------------- #


def is_dangerous(store: Any, name: str, args: dict, project_id: int | None) -> bool:
    if name in DANGEROUS:
        return True
    if name in ("dub_clip", "tts_preview", "add_voiceover"):
        from app.dubbing import provider_paid

        # Платно — только синтез платным провайдером; gemini и сухой прогон бесплатны (оценка — тоже).
        default = "polza" if name == "dub_clip" else "gemini"
        return bool(args.get("confirm")) and provider_paid(args.get("provider") or default)
    tool = all_tools().get(name)
    if tool is not None and tool.mutating and tool.scope == "clip" and args.get("clip_id") not in (None, ""):
        # Черновик, которого владелец не выбрал: кнопка в чате и есть его выбор (см. decide_confirmation).
        try:
            from app.agent_settings import clip_list_refusal

            return clip_list_refusal(store, int(args["clip_id"])) is not None
        except Exception:  # noqa: BLE001
            return False
    return False


def danger_label(name: str) -> str:
    return DANGEROUS.get(name) or PAID_LABELS.get(name) or "Взять черновик в работу"


def _foreign_project(store: Any, args: dict, project_id: int) -> str | None:
    """Вызов из чата проекта указывает на другой проект — текст отказа."""
    from app import projects as P

    asked = args.get("project_id")
    if asked not in (None, "") and int(asked) != int(project_id):
        return f"это чат проекта #{project_id}, данные проекта #{asked} здесь недоступны: спроси в общем чате"
    source = args.get("source_id")
    if source not in (None, ""):
        try:
            owner = P.project_of_source(store, int(source))
        except KeyError:
            return f"источника #{source} нет"
        if owner not in (None, int(project_id)):
            return f"источник #{source} из другого проекта, в этом чате он недоступен: спроси в общем чате"
    return None


def _foreign_clip(store: Any, clip_id: int, project_id: int) -> str | None:
    """Правка клипа другого проекта из чата проекта — текст отказа. Ничей клип (холст без проекта) не отказывается:
    его можно забрать в работу, get_clip о нём предупредит."""
    from app import projects as P

    try:
        owner = P.project_of_plan(store, int(clip_id))
    except KeyError:
        return None  # клипа нет — ответит сам инструмент
    if owner is not None and int(owner) != int(project_id):
        return (f"клип #{clip_id} из проекта #{owner}, а это чат проекта #{project_id}: здесь его не правь — свои "
                "клипы list_clips(), чужой правят в общем чате или в чате его проекта")
    return None


def run(store: Any, name: str, args: dict, *, project_id: int | None,
        clip_ctx: Callable[[int], ToolContext] | None = None) -> tuple[Any, bool, int | None]:
    """Выполнить инструмент чата. Возвращает (результат, ok, clip_id)."""
    from app import modules

    if not modules.tool_enabled(name, store):
        return modules.disabled_tool_error(name), False, None
    tool = all_tools(store).get(name)
    if tool is None:
        return {"ok": False, "error": f"в чате нет инструмента {name}"}, False, None
    args = dict(args or {})
    clip_id = None
    injected: set[str] = set()
    if tool.scope == "clip":
        try:
            clip_id = int(args.pop("clip_id"))
        except (KeyError, TypeError, ValueError):
            return {"ok": False, "error": "нужен clip_id (list_clips)"}, False, None
        if project_id and tool.mutating:
            refusal = _foreign_clip(store, clip_id, int(project_id))
            if refusal:
                return {"ok": False, "error": refusal}, False, clip_id
        ctx = clip_ctx(clip_id) if clip_ctx else ToolContext(store=store, clip_plan_id=clip_id)
    else:
        if name in PROJECT_BOUND and project_id:
            try:
                refusal = _foreign_project(store, args, int(project_id))
            except (TypeError, ValueError):
                refusal = "project_id и source_id — числа"
            if refusal:
                return {"ok": False, "error": refusal}, False, None
        if tool.scope == "project" and project_id and args.get("project_id") in (None, "") \
                and args.get("source_id") in (None, ""):
            args["project_id"] = int(project_id)
            injected.add("project_id")
        if name == "delete_clip":
            try:
                clip_id = int(args.get("clip_id"))
            except (TypeError, ValueError):
                pass
        ctx = ToolContext(store=store, project_hint=int(project_id) if project_id else None)
    if tool.name in {t.name for t in _chat_tools()}:
        from app.tool_args import check_args

        bad = check_args(tool, args, injected)
        if bad:
            return bad, False, clip_id
        try:
            result = tool.handler(ctx, args)
        except ToolError as exc:
            return {"ok": False, "error": str(exc), "problems": exc.problems}, False, clip_id
        except KeyError as exc:
            return {"ok": False, "error": f"не найдено: {exc}"}, False, clip_id
        except Exception as exc:  # noqa: BLE001 - инструмент не роняет чат
            return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}, False, clip_id
        return result, not (isinstance(result, dict) and result.get("ok") is False), clip_id
    result, ok = agent_tools.run_tool(ctx, name, args, validate=True, injected=frozenset(injected))
    if tool.scope == "clip":  # правка клипа из чата проекта — открытая монтажка этого клипа видит её сразу
        from app.editor_pointers import publish_change

        publish_change(ctx.clip_plan_id, name, ok, "chat")
    return result, ok, clip_id


# --------------------------------------------------------------------------- #
# Превью для карточек в чате
# --------------------------------------------------------------------------- #


def media_dir() -> Path:
    path = Path(settings.data_dir) / MEDIA_SUBDIR
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_image(image: ImageResult) -> str:
    from app.ai.editor_agent_contents import _shrink_frame

    data, mime = _shrink_frame(image)
    ext = ".jpg" if "jpeg" in mime else ".png"
    name = uuid.uuid4().hex + ext
    (media_dir() / name).write_bytes(data)
    return name


def clip_brief(store: Any, clip_plan_id: int) -> dict | None:
    """Клип для карточки: название, источник, последний готовый рендер (мини-плеер)."""
    try:
        plan = store.get_clip_plan(int(clip_plan_id))
    except KeyError:
        return None
    # Куски — чтобы без рендера показать исходник на нужной секунде клипа.
    pieces = [[float(s["start_sec"]), float(s["end_sec"])] for s in plan.get("segments") or []]
    clip = next((c for c in store.list_clips_for_plan(int(clip_plan_id)) if c.get("status") == "succeeded"), None)
    return {"clip_plan_id": int(clip_plan_id), "source_id": plan.get("source_id"), "title": plan.get("title") or "",
            "video_url": f"/media/clips/{clip['id']}" if clip else "",
            "thumb_url": f"/media/clip-plans/{int(clip_plan_id)}/thumb", "pieces": pieces}


def _approval_brief(approval: dict) -> dict:
    return {k: approval.get(k) for k in ("id", "kind", "status", "title", "question", "scheduled_local",
                                         "publish_status", "clip_plan_id", "platforms")}


def preview_for(store: Any, name: str, result: Any, clip_id: int | None) -> dict | None:
    if isinstance(result, ImageResult):
        try:
            file = save_image(result)
        except Exception as exc:  # noqa: BLE001 - превью — удобство
            _log.info("chat: frame preview not saved: %s", exc)
            return None
        return {"kind": "image", "url": f"/api/chat/media/{file}", "t": result.info.get("t"),
                "clip_id": clip_id, "sheet": name in ("contact_sheet", "source_contact_sheet")}
    if not isinstance(result, dict):
        return None
    approval = result.get("approval")
    if isinstance(approval, dict) and approval.get("id"):
        return {"kind": "approval", "approval": _approval_brief(approval)}
    if name == "list_approvals" and isinstance(result.get("approvals"), list) and result["approvals"]:
        return {"kind": "approvals", "approvals": [_approval_brief(a) for a in result["approvals"][:4]]}
    new_clip = result.get("clip_id") if name in ("create_clip", "create_canvas_clip") else None
    target = new_clip or (clip_id if name == "get_clip" else None)
    if target:
        brief = clip_brief(store, int(target))
        if brief:
            return {"kind": "clip", **brief}
    return None


def result_preview(result: Any) -> str:
    text = json.dumps(agent_tools.result_for_json(result), ensure_ascii=False, default=str)
    return text if len(text) <= MAX_RESULT_PREVIEW else text[:MAX_RESULT_PREVIEW] + "…"
