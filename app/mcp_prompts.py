"""Готовые сценарии MCP prompts: короткий список шагов с именами инструментов и правилами владельца.

Рядом с плейбуками (``docs/playbooks/*.md`` → те же ``prompts/list`` / ``prompts/get``, ``app/playbooks.py``): плейбук —
подробный рецепт жанра, сценарий — выжимка «что вызвать и в каком порядке» на один заказ, с аргументами (MCP prompt
``arguments``: клиент спрашивает clip_id, момент, тему — и они подставляются в текст). Идея — kajisho5/ffmpeg-skill
(MIT): prompts как готовые сценарии поверх инструментов.

Большинство инструментов шагов не входит в короткий ``tools/list`` (``app/mcp_catalog.py``): их зовут
``call_tool(name, arguments)`` или ``tools/call`` по имени — это сказано в каждом сценарии.

Добавить сценарий — запись в ``SCENARIOS`` (имя латиницей с дефисом, не как у плейбука); текст — шаги,
``{аргумент}`` подставляется, не заданный необязательный — его ``default``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Arg:
    name: str
    description: str
    required: bool = False
    default: str = ""


@dataclass(frozen=True)
class Scenario:
    name: str
    title: str
    description: str
    text: str
    arguments: tuple[Arg, ...] = field(default_factory=tuple)


_CALL = ("Инструменты, которых нет в tools/list, — call_tool(name, arguments) или tools/call по имени; не знаешь имя — "
         "find_tools(query).")
_REPORT = ("Отчёт владельцу: одна-две фразы, что вышло, потом что изменил и на какой секунде; вместо «смотрится хорошо» — "
           "числа проверок (check_render ✗/!/✓, lint_clip) и поле not_checked ответов: что инструменты не проверили, "
           "проверь сам или скажи прямо.")

SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        "scenario-reel-from-stream", "Сделать рилс из момента стрима",
        "Момент стрима → вертикальный рилс 9:16: вопросы владельцу, кусок, раскладка, субтитры, мат, хук, рендер, "
        "проверка, лента.",
        """\
Задача: рилс 9:16 из момента стрима. Источник: {source_id}. Момент: {moment}.
1. Контекст: get_project_brief(source_id) — лор и табу; get_playbook("stream-shorts") — правила жанра; references_list,
   если есть референсы.
2. Сначала вопросы, потом монтаж: list_stream_answers(source_id); вопросов нет — add_stream_questions и жди ответа
   (create_clip/apply_cuts откажут, пока вопросы открыты).
3. Момент: get_source_transcript / chat_activity / source_contact_sheet — законченная история от завязки до
   развязки, не обрывок. create_clip(source_id, title, pieces [{{start_sec, end_sec}}]).
4. Кадр: get_clip → framing; игра сверху, модель/вебка крупно снизу — set_layout (detect_avatar, auto_focus);
   view_frame на 2–3 моментах.
5. Речь: generate_subtitles (крупно, каждая фраза), censor_profanity → listen на заглушённых местах.
6. Крючок: кадр 0 и первые 3 с — лицо, результат или крупная фраза (add_layers, positions из get_clip; текст в
   безопасной зоне). Паузы и паразиты — suggest_cuts → apply_cuts.
7. Звук: музыка обязательна, если владелец не сказал иначе (list_music → set_music); auto_mix, balance_sfx.
8. render_clip → render_status(wait_sec=30) до done → lint_clip, check_render; ✗ и P0 — поправить и заново.
9. Свежий проверяющий (сценарий scenario-pre-publish-check) → feed_create_work / feed_add_version.
Без фото реальных людей и чужих видео в мемах. {call}
{report}""",
        (Arg("source_id", "id видео-источника (list_projects)", default="найди сам: list_projects / list_clips"),
         Arg("moment", "секунды или словами, какой момент", default="выбери сам по транскрипту и чату, "
                                                                     "назови владельцу секунды")),
    ),
    Scenario(
        "scenario-pre-publish-check", "Проверить перед выкладкой",
        "Готовый клип перед сдачей: глазами, check_render ✗/!/✓, lint_clip, звук, свежий проверяющий (Gauntlet) и "
        "таблица кругов.",
        """\
Задача: проверить клип {clip_id} перед выкладкой ({platform}). Чинить можно, «готово» без чисел — нельзя.
1. Свежий рендер: get_clip(clip_id).renders; рендера после последней правки нет — render_clip → render_status до done.
2. Глазами: contact_sheet по всему ролику (12–16 кадров), view_frame на хуке, вставках, склейках и финале;
   сгенерированные картинки — каждую крупно (лишние пальцы, зеркальный текст, тот же ли персонаж).
3. Числа: check_render (застывшее > 0.6 с, вспышки в 1 кадр, чёрное, концовка 0.6–1.4 с, крючок, LUFS и true peak,
   требования площадки, лист с зонами интерфейса) и lint_clip (ui_zones, темп чтения, freezes, frame0, outro). Ответ
   без данных (пустые checks) — сбой проверки, не «ок».
4. Звук: listen на начале и конце; голос — check_voiceover («озвучка в порядке»); музыка есть, если не просили без.
5. Свежий взгляд (get_playbook("gauntlet")): кто монтировал, тот не судит. Новый сабагент без этой переписки получает
   ТОЛЬКО clip_id/рендер, бриф владельца его словами и референсы; сам режет листы кадров и пишет круг
   gauntlet_log(items, verdict, reviewer, render_clip_id, measures). Нет сабагента — critique_render.
6. Находки — строкой: «t=4.2 с · где · что не так → что поменять · что оставить», P0/P1/P2. P0 и ✗ — до сдачи;
   поправил → новый рендер → новый проверяющий; со второго круга каждый пункт fixed / partial / not_fixed. Не больше 3
   кругов; после третьего с открытыми P0/P1 — неси владельцу как есть и назови, что осталось.
7. Сдача: feed_add_version(work_id, note, variants [{{label, render_clip_id}}]); выкладку делает владелец (мувики и
   сову — с телефона), сервисом — только по его просьбе. {call}
{report}""",
        (Arg("clip_id", "id клипа (list_clips)", required=True),
         Arg("platform", "tiktok | shorts | reels", default="TikTok/Shorts/Reels")),
    ),
    Scenario(
        "scenario-meme-from-template", "Мем по шаблону",
        "Мем-вставка из каталога шаблонов (без реальных людей): момент → варианты владельцу → вставка ровно на слово → "
        "проверка.",
        """\
Задача: мем по шаблону в клип {clip_id}. Шаблон: {template}.
1. get_playbook("meme-insert") — правила вставки; get_clip(clip_id) → subtitles: слово или реакция, на которую мем.
2. Шаблон: list_meme_catalog(q) — шаблоны без реальных людей и логотипов; видеомем — search_video_memes; звук — пак
   (search_pack kind sfx, только настоящие записи). Графика-шаблон (титр, плашка, инфографика) —
   list_motion_templates → add_motion_template.
3. Выбор за владельцем, если момент со стрима: add_meme_choices(source_id, moments [{{t_start, t_end, why, options}}])
   → list_meme_choices — что он выбрал.
4. Вставка ровно на слово: place_video_meme(at_word) или add_layers с at_word / add_insert; мем не закрывает видео
   (> 40 % кадра — отказ), держится 0.5–2 с, звук тише голоса.
5. view_frame на мгновении мема и за 0.2 с до него, listen на отрезке; render_clip → render_status → check_render.
{call}
{report}""",
        (Arg("clip_id", "id клипа", required=True),
         Arg("template", "имя шаблона из list_meme_catalog или словами, какой мем", default="подбери по смыслу "
                                                                                         "момента")),
    ),
    Scenario(
        "scenario-mascot-explainer", "Объяснялка с маскотом",
        "Тема → объяснялка с маскотом: маскот и голос, текст на одобрение до озвучки, позы, сборка, проверка, лента.",
        """\
Задача: объяснялка с маскотом на тему «{topic}». Проект: {project_id}.
1. get_playbook("explainer-channel"); explainer_overview(project_id) — маскоты, голос (voice_now), библиотека поз.
   Маскота нет — сначала владельцу: какой, и какой голос (голос проекта не меняем — get_project_brief.narrator_voice).
2. Текст до голоса: сценарий (explainer_create(mascot_id, topic, duration 30–60 с) пишет его сам, свой —
   explainer_set_script) — покажи владельцу и дождись «да» ДО озвучки. Каждое число и факт — с источником.
3. Платное (новые позы, голос) — только по карточке трат и «да» владельца; упало — скажи и жди, провайдера не меняй.
4. explainer_status(video_id) до done; правки — explainer_update_beats / explainer_continue.
5. Готовый клип: contact_sheet (позы те же, текст в кадре не зеркальный), check_voiceover, check_render, lint_clip;
   кадр 0 — крючок, не логотип. Свежий проверяющий — сценарий scenario-pre-publish-check.
6. feed_create_work / feed_add_version; публикация — только одобренное, в свой слот. {call}
{report}""",
        (Arg("topic", "тема объяснялки", required=True),
         Arg("project_id", "проект-серия (list_channel_projects)", default="проект работы (/mcp?project_id=N) или "
                                                                          "спроси")),
    ),
    Scenario(
        "scenario-recut-by-owner-comments", "Перемонтаж по комментариям владельца",
        "Новая версия клипа по словам владельца: что он сказал и на что указал → правки только там → рендер → "
        "проверка → новая версия в ленте с «что поменял».",
        """\
Задача: перемонтаж клипа {clip_id} по комментариям владельца: {comments}
1. Что сказано: feed_list — вердикт последней версии (verdict его словами); get_clip(clip_id) → owner (заметка),
   human (agent_locked — не трогать, human_pinned — его правки руками, их не перебивать); editor_pointers(clip_id) — на
   что он указывает в монтажке (слой, секунда, отрезок, область кадра — точная цель, не «примерно там»);
   frame_marks(clip_id) — его пометки на кадре (цели 1A, 1B… с просьбами; слой под целью — id "@1A"), сделанное
   отметь resolve_frame_marks; tacks(clip_id, awaiting="agent") — его ответы на твои метки-вопросы.
2. Разбей комментарии на пункты: «t=… · что не так → что поменять». Неясно, что из двух, — спроси меткой на нужной
   секунде (pin_tack с choices) или дай варианты (add_takes — он выберет клавишей T).
3. Правь только названное: остальное он уже одобрил. Перед правкой перечитай get_clip — он мог поправить руками.
   Слои — update_layer / add_layers (find_tools для камеры, звука, вырезов, субтитров).
4. После каждой группы правок — view_frame на этих секундах; render_clip → render_status → check_render, lint_clip.
5. feed_add_version(work_id, note, variants): note — по пункту владельца «исправлено / частично / не сделал и почему»,
   по-человечески, без самопохвалы. {call}
{report}""",
        (Arg("clip_id", "id клипа", required=True),
         Arg("comments", "слова владельца (если не заданы — возьми из ленты и заметки клипа)",
             default="возьми из feed_list (verdict) и get_clip.owner")),
    ),
)

SCENARIOS_BY_NAME = {s.name: s for s in SCENARIOS}
_PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")


def prompt_list() -> list[dict]:
    """Сценарии в форме MCP Prompt: name, title, description, arguments."""
    return [{"name": s.name, "title": s.title, "description": s.description,
             "arguments": [{"name": a.name, "description": a.description, "required": a.required}
                           for a in s.arguments]}
            for s in SCENARIOS]


class MissingArguments(ValueError):
    pass


def render(name: str, arguments: dict | None = None) -> dict | None:
    """GetPromptResult сценария или None (нет такого). Не задан обязательный аргумент — ``MissingArguments``."""
    scenario = SCENARIOS_BY_NAME.get(str(name or "").strip())
    if scenario is None:
        return None
    given = {str(k): str(v).strip() for k, v in (arguments or {}).items() if v not in (None, "")}
    missing = [a.name for a in scenario.arguments if a.required and not given.get(a.name)]
    if missing:
        raise MissingArguments(f"нужны аргументы: {', '.join(missing)}")
    values = {a.name: given.get(a.name) or a.default for a in scenario.arguments}
    values.update(call=_CALL, report=_REPORT)
    text = _PLACEHOLDER_RE.sub(lambda m: values.get(m.group(1), m.group(0)), scenario.text)
    text = text.replace("{{", "{").replace("}}", "}")
    return {"description": scenario.description,
            "messages": [{"role": "user", "content": {"type": "text", "text": f"# {scenario.title}\n\n{text}"}}]}
