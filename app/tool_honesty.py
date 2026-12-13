"""Честность инструментов: ответ правки или рендера говорит, чего инструмент НЕ проверял (поле ``not_checked``).

Зачем. Агент читает «ok: true» у add_layers или set_music как «готово и хорошо», хотя инструмент только записал
слой или трек: на кадр не смотрел, звук не слушал. Владелец ловил это раз за разом (титр под кнопками, музыка громче
голоса) — правило «не посмотрел — не пиши, что работает» (app/owner_rules.py). Идея — kajisho5/ffmpeg-skill (MIT):
каждый инструмент сам называет, что осталось непроверенным, и чем это проверить.

Как. ``run_tool`` (app/agent_tools.py) после удачного вызова добавляет ``not_checked`` — короткий список «что → чем
проверить» — к ответу-словарю (или к ``info`` картинки). Форма ответа не меняется: только новое поле. Инструмент
может поставить своё ``not_checked`` сам (``with_not_checked``) — тогда общее не подставляется. Неудачный вызов
(``ok: false``) поля не получает: там уже ошибка.

Добавить инструмент — строка в ``NOT_CHECKED`` (кортеж или функция ``(args, result) -> list``).
"""

from __future__ import annotations

from typing import Any, Callable, Iterable

FIELD = "not_checked"

# Повторяющиеся пункты — одной строкой, чтобы ответы оставались короткими.
_LOOK = "как это выглядит в кадре — view_frame(t) на этих секундах"
_ZONES = "зоны кнопок площадок и темп чтения — lint_clip"
_NO_FILE = "готовый файл — правка ещё не отрендерена (render_clip → check_render)"
_EAR = "на слух — listen на этом отрезке"
_LEVELS = "громкость к голосу и LUFS/true peak файла — audio_mix_report, check_render после рендера"
_LICENSE = "лицензию записи — решение владельца"
_MOTION = "движение между кадрами — contact_sheet по отрезку или рендер"


def _render_status(_args: dict, result: dict) -> list[str]:
    if result.get("status") != "done":
        return []  # файла ещё нет — проверять нечего
    return ["кадры глазами — contact_sheet по ролику, view_frame на хуке и финале",
            "брак файла по числам (застывшее, вспышки, концовка, LUFS, площадки) — check_render",
            _ZONES, "звук на слух — listen на начале и конце",
            "свежий взгляд — проверяющий без контекста (get_playbook(\"gauntlet\"))"]


NOT_CHECKED: dict[str, tuple[str, ...] | Callable[[dict, dict], list[str]]] = {
    # Рендер и превью
    "render_clip": ("файла ещё нет: render_status(render_id, wait_sec) до done, потом check_render",),
    "render_status": _render_status,
    "preview_scene_frame": (_MOTION, "кадр без остальных слоёв клипа — view_frame после add_layers"),
    # Слои и камера
    "add_layers": (_LOOK, _ZONES, _NO_FILE),
    "update_layer": (_LOOK, _ZONES, _NO_FILE),
    "remove_layers": ("что кадр без слоя не опустел — view_frame",),
    "clear_layers": ("что кадр без слоёв не опустел — view_frame",),
    "add_motion_template": (_LOOK, _ZONES, _NO_FILE),
    "set_template_controls": (_LOOK, _NO_FILE),
    "set_camera": (_MOTION, "главный объект в кадре на всём наезде — contact_sheet по отрезку"),
    "camera_preset": (_MOTION, "главный объект в кадре на всём наезде — contact_sheet по отрезку"),
    "add_insert": (_LOOK, "звук вставки к голосу — listen"),
    "place_video_meme": (_LOOK, "звук мема к голосу — listen", "мем не закрывает главное — view_frame"),
    # Музыка и звуки
    "set_music": (_LEVELS, "вход трека и склейки на долях — listen на начале"),
    "add_music_from_url": (_LICENSE, "в клипе ещё не стоит — set_music(track_id)"),
    "add_sound_from_url": (_LICENSE, "громкость к голосу — balance_sfx, listen"),
    "auto_mix": (_EAR, "LUFS/true peak готового файла — check_render после render_clip"),
    "set_mix": (_EAR, "LUFS/true peak готового файла — check_render после render_clip"),
    "balance_sfx": (_EAR, "звук ровно на событии — view_frame/listen на его секунде"),
    "auto_sfx": ("каждый звук на своём событии — listen на этих секундах", "громкость к голосу — balance_sfx"),
    "set_music_duck": (_EAR,),
    "mute_audio": ("что заглушено ровно слово, а не соседнее — listen",),
    "censor_profanity": ("что мат не прорывается и не задеты соседние слова — listen на каждом месте",),
    # Голос и субтитры
    "add_voiceover": ("лишние/пропущенные слова и ударения — check_voiceover", _EAR),
    "generate_subtitles": ("строки против сказанного — lint_clip sub_sync, listen", _ZONES),
    # Вырезы
    "apply_cuts": ("склейка не режет слово — listen на стыках", _NO_FILE),
    "trim_piece": ("склейка не режет слово — listen на стыке", _NO_FILE),
}


def with_not_checked(result: Any, items: Iterable[str]) -> Any:
    """Добавить ``not_checked`` к ответу инструмента (словарь или ``ImageResult.info``); уже есть — не трогаем."""
    items = [str(i) for i in items if str(i or "").strip()]
    if not items:
        return result
    if isinstance(result, dict):
        if FIELD not in result:
            result[FIELD] = items
        return result
    info = getattr(result, "info", None)
    if isinstance(info, dict) and FIELD not in info:
        info[FIELD] = items
    return result


def apply(name: str, args: dict, result: Any, ok: bool) -> Any:
    """Общее ``not_checked`` для удачного вызова ``name`` (см. ``NOT_CHECKED``)."""
    rule = NOT_CHECKED.get(name)
    if rule is None or not ok:
        return result
    try:
        items = rule(args, result if isinstance(result, dict) else {}) if callable(rule) else list(rule)
    except Exception:  # noqa: BLE001 - подсказка не должна ломать ответ инструмента
        return result
    return with_not_checked(result, items)
