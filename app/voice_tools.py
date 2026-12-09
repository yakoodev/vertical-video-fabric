"""Инструменты озвучки: ``add_voiceover`` (текст → голос на клипе, app/voiceover.py), ``check_voiceover`` (анализатор,
app/voice_check.py), ``voice_takes`` (дубли реплики, app/voice_takes.py), ``check_voice_sample`` /
``widen_voice_sample`` (образец для клона, app/voice_sample.py). Регистрируются в общем реестре
(``agent_tools.registry``): MCP, чат проекта и ИИ-монтажёр. Разметка реплик — app/voice_markup.py.
"""

from __future__ import annotations

from app.tool_core import Tool, ToolContext, ToolError, _obj
from app.tts_language import TOOL_ARG as TTS_LANGUAGE_ARG
from app.voice_markup import markup_help


def h_add_voiceover(ctx: ToolContext, args: dict) -> dict:
    from app.dubbing import DubError, provider_paid
    from app.voiceover import VoiceoverError, add_voiceover

    if not provider_paid(args.get("provider") or "gemini") or args.get("confirm"):
        ctx.before_change()
    try:
        return add_voiceover(ctx, args)
    except (VoiceoverError, DubError) as exc:
        raise ToolError(str(exc)) from None
    except RuntimeError as exc:
        raise ToolError(f"озвучка не сделана: {str(exc)[:300]}") from None


def h_check_voiceover(ctx: ToolContext, args: dict) -> dict:
    from app.voice_check import check_voiceover

    report = check_voiceover(ctx.store, ctx.plan_id, asr=args.get("asr", True) is not False,
                             levels=args.get("levels", True) is not False, pace_wpm=args.get("pace_wpm"))
    report["note"] = ("t — шкала clip (view_frame, слои). Чини warn по fix / fix_call ({tool, args}) и вызови "
                      "check_voiceover снова; перед сдачей — render_clip → render_status (там тот же вердикт).")
    return report


def h_voice_takes(ctx: ToolContext, args: dict) -> dict:
    from app.voice_takes import list_or_swap

    use = args.get("use")
    return list_or_swap(ctx, str(args.get("layer") or ""), int(use) if use not in (None, "") else None)


def h_check_voice_sample(ctx: ToolContext, args: dict) -> dict:
    from app.voice_sample import SampleError, check_sample

    try:
        return check_sample(ctx.store, args.get("asset_id"), asr=args.get("asr", True) is not False)
    except SampleError as exc:
        raise ToolError(str(exc)) from None


def h_widen_voice_sample(ctx: ToolContext, args: dict) -> dict:
    from app.voice_sample import SampleError, widen_sample

    try:
        return widen_sample(ctx.store, args.get("asset_id"), args.get("widen"), args.get("tempo"),
                            asr=args.get("asr", True) is not False)
    except SampleError as exc:
        raise ToolError(str(exc)) from None


_LINE = {"type": "object", "properties": {
    "text": {"type": "string", "description": "фраза (до 400 знаков; лучше ≤ 200) — она же в субтитрах (разметка "
                                              "в субтитры не попадает)"},
    "say": {"type": "string", "description": "что сказать голосом, если не как написано (синтез и сверка — по say, "
                                             "субтитры — text). Латиницу русский голос не читает: Live2D → «двумерная "
                                             "модель», VTube Studio → «бесплатная программа», Free10 → «фри десять». "
                                             "Разметка: [пауза 0.5], [медленно]…[/медленно], +слово, зам+ок, "
                                             "[шёпотом]"},
    "start": {"type": "number", "description": "секунда клипа (шкала clip), где начать файл фразы; нет — сразу за "
                                               "прошлой фразой"},
    "pause_after": {"type": "number", "description": "пауза после фразы, с (по умолчанию 0.35)"}},
    "required": ["text"]}


def tools() -> list[Tool]:
    return [
        Tool(
            "add_voiceover", "Озвучиваю клип",
            "Озвучить клип или холст своим текстом — ОДНИМ вызовом: lines [{text, say?, start?, pause_after?}] (5–8 фраз до "
            "~200 знаков, 25–45 с на рекламу) → синтез каждой фразы (без style: Gemini читает указания вслух) → "
            "Whisper слушает фразу (не тот текст — синтез ещё раз) → слои audio vo_N (role voice, mode track, end = "
            "длина файла) подряд: следующая через pause_after (0.35 с) после последнего слышного слова → холст "
            "короче голоса удлиняется → субтитры из текста на времени настоящего голоса (subtitles: auto — у холста "
            "всегда, у клипа со своими субтитрами — нет; true/false) → check_voiceover. Голос: voice, иначе "
            "рассказчик проекта (бриф narrator_voice), иначе голос сервиса; голоса и тембры — tts_preview. provider "
            "gemini (по умолчанию) — БЕСПЛАТНО; polza — ПЛАТНО: без confirm только оценка ₽, confirm — только по «да» "
            "владельца на сумму. replace: true — заменить прежние vo_* (пересобрать озвучку), без него — фразы "
            "дописываются после прежних. tail_sec — сколько клипа после последнего слова (1.5; финал с логотипом — "
            "3). Русская озвучка с латиницей в речи (say, а нет — text) — отказ до синтеза: название оставь в text, "
            "голосом скажи по-русски в say; нарочно английское — allow_latin. "
            "Ответ: table и lines (начало/конец/длина/speech — где звучат слова), "
            "voice_end, verdict проверки. Долго: ~5–10 с на фразу. Дальше — визуал под lines[].speech, музыка, "
            "auto_mix, render_clip. " + markup_help() + ". takes: 3 — три дубля на фразу (ключевые реплики), "
            "лучший — без брака звука, с меньшим WER, по темпу ближе к цели (140–160 сл/мин, pace_wpm или бриф "
            "narrator_pace); остальные — voice_takes. Дубли у платного провайдера — цена ×takes (оценка покажет). "
            "/ Voice-over a clip or canvas from text lines (free Gemini TTS), inline markup, N takes with auto-pick, "
            "subtitles from the heard words and a check.",
            _obj({"lines": {"type": "array", "items": _LINE, "minItems": 1, "maxItems": 20},
                  "voice": {"type": "string", "description": "голос Gemini (Aoede, Puck, Kore…); нет — рассказчик "
                                                             "проекта"},
                  "provider": {"type": "string", "enum": ["gemini", "polza", "none"],
                               "description": "gemini — бесплатно (по умолчанию), polza — платно (оценка/confirm), "
                                              "none — сухой прогон тоном"},
                  "model": {"type": "string"}, "language": TTS_LANGUAGE_ARG,
                  "replace": {"type": "boolean", "description": "заменить прежние слои vo_* этого клипа"},
                  "subtitles": {"type": ["boolean", "string"],
                                "description": "auto (по умолчанию) | true — субтитры = текст озвучки | false"},
                  "confirm": {"type": "boolean", "description": "платный provider: синтез по «да» владельца"},
                  "budget_rub": {"type": "number", "minimum": 0},
                  "tail_sec": {"type": "number", "minimum": 0.3, "maximum": 10,
                               "description": "хвост клипа после последнего слова, с (по умолчанию 1.5)"},
                  "allow_latin": {"type": "boolean",
                                  "description": "латиница голосом нарочно (английская фраза в русском ролике)"},
                  "takes": {"type": "integer", "minimum": 1, "maximum": 5,
                            "description": "дублей на фразу (1 по умолчанию; ключевым — 3): лучший сам, остальные "
                                           "— voice_takes"},
                  "pace_wpm": {"type": "string", "description": "цель темпа «140-160» сл/мин для выбора дублей (нет "
                                                               "— бриф narrator_pace, иначе 140–160)"},
                  "style": {"type": "string", "description": "не используется: Gemini зачитывает указание вслух"}},
                 ["lines"]),
            h_add_voiceover, mutating=True, cost=("network", "cpu"),
            label=lambda a: f"Озвучиваю клип: {len(a.get('lines') or [])} фраз",
        ),
        Tool(
            "check_voiceover", "Проверяю озвучку",
            "Анализатор озвучки клипа (ничего не меняет): Whisper каждого слоя-голоса против текста озвучки — лишние "
            "слова в начале (зачитанный style), нет хвоста фразы (обрезан слоем или текстом), доля ошибок по словам "
            "на фразу; слои короче файла («голос vo_1 обрезан: 3.0 из 6.4 с»); тишина внутри голоса > 1.2 с и голос, "
            "не покрывающий клип (последние 30 % молчат); голос против музыки во время речи (нужно ≥ 10–12 дБ) и "
            "голос, учтённый как эффект (нет role voice / не mode track); субтитры, которых нет в голосе, и сдвиг "
            "страниц > 0.4 с; темп реплик и ролика в сл/мин против цели (140–160; pace_wpm, бриф narrator_pace) с "
            "советом «реплика 7: 190 сл/мин → разбей или добавь паузу»; что из разметки реплики движок не понял. "
            "Ответ: clean (нет warn), verdict («озвучка в порядке» / «озвучка с ошибками: …»), lines (что слышно "
            "по каждому слою, wer), findings [{severity, code, message, fix, fix_call {tool, args}, t, layer}], "
            "coverage, levels, subtitles, pace. Тот же вердикт — в lint_clip (check voice) и в отчёте рендера. asr: false — "
            "только по плану (быстро), levels: false — без замера громкости. / Voice-over analyzer: heard vs "
            "written, clipped layers, gaps, levels, subtitle sync.",
            _obj({"asr": {"type": "boolean", "description": "слушать слои Whisper-ом (по умолчанию да)"},
                  "levels": {"type": "boolean", "description": "мерить голос против музыки (по умолчанию да)"},
                  "pace_wpm": {"type": "string", "description": "своя цель темпа «140-160» сл/мин"}}),
            h_check_voiceover, cost=("cpu",),
            label=lambda a: "Проверяю озвучку",
        ),
        Tool(
            "voice_takes", "Дубли реплики",
            "Дубли реплики озвучки (add_voiceover takes: N): без use — список дублей слоя layer (vo_N) с url, темпом "
            "(wpm), ошибками по словам (wer), браком звука и тем, какой выбран; use: N — поставить дубль N в слой "
            "(конец слоя — по длине файла), только по слову владельца или по явной ошибке выбора. После замены — "
            "snap_subtitles_to_speech и check_voiceover. / List or swap the takes of a voice-over line.",
            _obj({"layer": {"type": "string", "description": "id слоя голоса (vo_N)"},
                  "use": {"type": "integer", "minimum": 1, "description": "номер дубля (с 1); нет — только список"}},
                 ["layer"]),
            h_voice_takes, mutating=True,
            label=lambda a: f"Дубли {a.get('layer') or ''}".strip(),
        ),
        Tool(
            "check_voice_sample", "Проверяю образец голоса",
            "Образец голоса для клона (файл библиотеки asset_id, 6–60 с чистой речи): разброс высоты голоса в "
            "полутонах (sd_st; меньше 2 — образец «плоский», клон будет читать ровно), диапазон, средняя высота, "
            "темп сл/мин (Whisper; asr: false — без него). Плоский или быстрый — в ответе suggest: вызов "
            "widen_voice_sample. Ничего не меняет. / Check a voice-clone sample for flat pitch.",
            _obj({"asset_id": {"type": "integer"}, "asr": {"type": "boolean"}}, ["asset_id"]),
            h_check_voice_sample, scope="global", cost=("cpu",),
            label=lambda a: "Проверяю образец голоса",
        ),
        Tool(
            "widen_voice_sample", "Делаю вариант образца",
            "Вариант образца голоса для клона: мелодия шире (widen, по умолчанию 1.7 — отклонения высоты от средней "
            "×1.7, не больше ±3 полутонов) и чуть медленнее (tempo 0.93; высота при этом не меняется — ffmpeg "
            "rubberband). НОВЫЙ файл в библиотеке, оригинал не тронут; в ответе оба url и замеры до/после. Какой "
            "брать в клон — решает владелец: дай послушать оба, сам не подставляй. / Make a wider-pitch, slightly "
            "slower variant of a flat voice sample (original kept).",
            _obj({"asset_id": {"type": "integer"},
                  "widen": {"type": "number", "minimum": 1.0, "maximum": 2.5},
                  "tempo": {"type": "number", "minimum": 0.85, "maximum": 1.0},
                  "asr": {"type": "boolean"}}, ["asset_id"]),
            h_widen_voice_sample, scope="global", mutating=True, cost=("cpu",),
            label=lambda a: "Делаю вариант образца голоса",
        ),
    ]
