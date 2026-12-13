"""Per-clip render settings.

The workflow is: analyse → pick favourites → set up EACH clip on its own →
render the selected ones → publish the selected ones. Until now the editor's
render panel was one set of knobs for the whole batch: tuning the subtitles for
one clip silently re-tuned every other clip rendered in the same run.

Now every clip plan carries its own settings (``clip_plans.render_settings_json``),
saved from the editor as you work. The batch render reads each plan's own
settings; a plan never opened in the editor falls back to the request's values.

The stored shape mirrors the editor panel one to one, so the editor can load a
plan's settings back verbatim.
"""

from __future__ import annotations

from app.formats import settings_layers_format, settings_render_format
from app.audio_edit import normalize_audio
from app.audio_mix import normalize_mix
from app.piece_color import normalize_color_fix
from app.piece_speed import normalize_speed
from app.audio_mute import normalize_gain, normalize_mute
from app.chroma_key import normalize_backdrop
from app.cuts import normalize_cuts
from app.end_screen import normalize_end_screen
from app.freeze import normalize_freezes
from app.montage_assets import normalize_inserts
from app.music_fit import normalize_fit
from app.human_edits import normalize_marks
from app.motion import normalize_camera, normalize_layers, normalize_motion_blur
from app.stream_layout import normalize_layout
from app.transitions import normalize_transition

SUBTITLE_FRAME_HEIGHT = 1920


def subtitle_frame_height(fmt: object) -> int:
    """Высота кадра формата для отступа субтитров (sub_pos_pct — доля высоты кадра)."""
    from app.formats import frame_size, settings_format

    return frame_size(settings_format(fmt))[1]

COVER_MODES = ("none", "frame", "image")
# Uploaded covers are stored under a generated name — only such names are accepted,
# so a settings value can never point the renderer at an arbitrary file.
COVER_NAME_CHARS = set("0123456789abcdef")


def normalize_cover(raw: object) -> dict:
    """Cover of the clip: none, a frame of the clip itself, or an uploaded image.

    ``burn`` lays the cover over the first ``burn_sec`` of the video: platforms that
    take the preview from the first frame then show it — the one trick that works
    on every platform, including those with no cover upload in their API.
    """
    src = raw if isinstance(raw, dict) else {}
    mode = src.get("mode") if src.get("mode") in COVER_MODES else "none"
    try:
        piece = max(0, int(src.get("piece", 0)))
    except (TypeError, ValueError):
        piece = 0
    try:
        offset = max(0.0, float(src.get("offset", 0.0)))
    except (TypeError, ValueError):
        offset = 0.0
    image = src.get("image")
    if not (
        isinstance(image, str)
        and image.endswith(".jpg")
        and len(image) == 36
        and set(image[:-4]) <= COVER_NAME_CHARS
    ):
        image = ""
    try:
        burn_sec = float(src.get("burn_sec", 0.1))
    except (TypeError, ValueError):
        burn_sec = 0.1
    out = {
        "mode": mode,
        "piece": piece,
        "offset": round(offset, 3),
        "image": image,
        "burn": _bool(src.get("burn", True)),
        "burn_sec": min(0.5, max(0.04, burn_sec)),
    }
    if out["mode"] == "image" and not out["image"]:
        out["mode"] = "none"
    return out


def _bool(value: object) -> bool:
    return value is True or value == 1 or value == "1" or value == "true"


def _opt_int(value: object) -> int | None:
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _pct(value: object, default: float, lo: float = 0.0, hi: float = 100.0) -> float:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return min(hi, max(lo, number))


# Стоп-кадр в конце ролика на клип (end_hold_sec): 0 — мем без «замирания» в конце.
END_HOLD_MAX_SEC = 1.5


def normalize_end_hold(value: object) -> float | None:
    """Стоп-кадр клипа, с: None (нет/мусор — как у сервиса, RENDER_END_HOLD_SEC) или 0..1.5."""
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return round(min(END_HOLD_MAX_SEC, max(0.0, number)), 2)


def normalize_render_settings(raw: object) -> dict:
    """Coerce whatever was stored/sent into the full settings shape."""
    src = raw if isinstance(raw, dict) else {}
    engine = src.get("sub_engine")
    layers = normalize_layers(src.get("layers"))
    out = {
        "preset_id": _opt_int(src.get("preset_id")),
        "subs_on": _bool(src.get("subs_on")),
        "sub_id": _opt_int(src.get("sub_id")),
        "sub_engine": engine if isinstance(engine, str) and len(engine) <= 40 else "",
        # До 85 %: в раскладке meme субтитры идут по видео сверху (агент упирался в 40 %).
        "sub_pos_pct": _pct(src.get("sub_pos_pct"), 12.0, 2.0, 85.0),
        "banner_on": _bool(src.get("banner_on")),
        "banner_id": _opt_int(src.get("banner_id")),
        "banner_height_pct": _pct(src.get("banner_height_pct"), 14.0, 4.0, 40.0),
        "banner_pos_pct": _pct(src.get("banner_pos_pct"), 4.0, 0.0, 80.0),
        "music_on": _bool(src.get("music_on")),
        "track_id": _opt_int(src.get("track_id")),
        # С какой секунды трека играет музыка на 0 с клипа (рендер читает из настроек плана).
        "music_start_sec": round(_pct(src.get("music_start_sec"), 0.0, 0.0, 3600.0), 2),
        # Концовка трека на конец ролика (app/music_fit.py): {mode: end — старт подбирает сервис, off — выбран
        # руками}; None — старый клип, старт как был.
        "music_fit": normalize_fit(src.get("music_fit")),
        "mirror": _bool(src.get("mirror")),
        "transition": normalize_transition(src.get("transition")),
        "cover": normalize_cover(src.get("cover")),
        "inserts": normalize_inserts(src.get("inserts")),
        # Моушн-слои и наезды камеры (docs/motion/spec.md). Рендер читает их
        # прямо из настроек плана, как и вставки, — в kwargs рендера их нет.
        "layers": layers,
        "camera": normalize_camera(src.get("camera")),
        # Раскладка стрима: вебка сверху + геймплей и т.п. (app/stream_layout.py).
        # Как и слои, рендер читает её прямо из настроек плана; single — как раньше.
        "layout": normalize_layout(src.get("layout")),
        # Джамп-каты: вырезанные паузы и слова-паразиты, {start, end} во времени
        # клипа до вырезов (app/cuts.py). Пусто — рендер ровно прежний.
        "cuts": normalize_cuts(src.get("cuts")),
        # Фон за вырезанным персонажем, когда у источника есть хромакей (app/chroma_key.py).
        "backdrop": normalize_backdrop(src.get("backdrop")),
        # Тишина вместо звука исходника на отрезках, картинка остаётся (app/audio_mute.py).
        "mute": normalize_mute(src.get("mute")),
        # Громкость звука исходника на отрезках {start, end, gain_db} — поднять тихое (app/audio_mute.py).
        "gain": normalize_gain(src.get("gain")),
        # Звуковой монтаж: J/L на стыках, ключи громкости исходника и музыки, ручной ducking,
        # провалы музыки перед ударом, эффекты на отрезке (app/audio_edit.py). {} — как раньше.
        "audio": normalize_audio(src.get("audio")),
        # Сведение (app/audio_mix.py): громкость музыки, sidechain, рампы ducking, поправки слоёв,
        # цель LUFS, цепочки эффектов голоса/музыки — ставит auto_mix / set_mix. {} — как раньше.
        "mix": normalize_mix(src.get("mix")),
        # Скорость и реверс кусков основы [{piece, speed?, reverse?, audio?}] (app/piece_speed.py);
        # хранилище кладёт их в куски плана. [] — все куски как в исходнике.
        "speed": normalize_speed(src.get("speed")),
        # Цветокоррекция кусков [{piece, exposure?, contrast?, saturation?, temperature?, tint?}]
        # (app/piece_color.py); хранилище кладёт её в куски плана (color_fix). [] — как в исходнике.
        "color_fix": normalize_color_fix(src.get("color_fix")),
        # Формат вывода (app/formats.py): 9:16 (как всегда) / 1:1 / 4:5 / 16:9 — у любого клипа.
        # Старое поле aspect (квадрат холста) читается как format; хранится одно поле format.
        # Рендер читает его прямо из настроек плана, как раскладку.
        "format": settings_render_format(src),
        # В каком формате размечены слои (их опорный кадр); другой формат рендера —
        # перекомпоновка слоёв и камеры (app/aspect.py). Нет поля — 9:16.
        "layers_format": settings_layers_format(src),
        # Стоп-кадр в конце ролика, с (0..1.5); None — как у сервиса (RENDER_END_HOLD_SEC).
        # Рендер читает прямо из настроек плана (ClipRenderService._end_hold_sec).
        "end_hold_sec": normalize_end_hold(src.get("end_hold_sec")),
        # Motion blur клипа по умолчанию, затвор 0..1 (frontend/src/motion/motionblur.ts): слоям и
        # ключам камеры без своего motionBlur. None — выключен (рендер ровно прежний).
        "motion_blur": normalize_motion_blur(src.get("motion_blur")),
        # Стоп-кадры посреди ролика {at, duration, audio, layers} (app/freeze.py); at — шкала final.
        "freezes": normalize_freezes(src.get("freezes")),
        # Концовка-баннер {duration, blur, dim, template|svg_asset_id, asset_id, тексты} или None
        # (app/end_screen.py): размытие основы на хвосте + слой end_banner. Рендер читает из плана.
        "end_screen": _end_screen(src),
        # Стиль ролика (app/style_cards.py, apply_style): {id, version, entrances, templates, theme} или None.
        # Входы новых текстов без своего in берутся отсюда (add_layers).
        "style": _style_mark(src.get("style")),
    }
    # Правки и замки человека (app/human_edits.py): только непустые — клип без них нормализуется как раньше.
    out.update(normalize_marks(src, layers))
    # Дубли слоёв и кусков (app/takes.py): варианты рядом с живым, в рендер идёт выбранный. Только непустые.
    if src.get("takes"):
        from app.takes import normalize_takes

        takes = normalize_takes(src.get("takes"), layers)
        if takes:
            out["takes"] = takes
    # Пресет монтажа (app/edit_presets.py, apply_edit_preset): {id, version}; только если поставлен.
    edit_preset = _edit_preset_mark(src.get("edit_preset"))
    if edit_preset:
        out["edit_preset"] = edit_preset
    return out


def _edit_preset_mark(raw: object) -> dict | None:
    from app.edit_presets import normalize_mark

    return normalize_mark(raw)


def _style_mark(raw: object) -> dict | None:
    from app.style_cards import normalize_style_mark

    return normalize_style_mark(raw)


def _end_screen(src: dict) -> dict | None:
    """Концовка клипа; удалили её баннер (слой end_banner) руками — концовка снята целиком,
    иначе на хвосте осталось бы размытие без баннера."""
    from app.end_screen import END_LAYER_ID

    es = normalize_end_screen(src.get("end_screen"))
    layers = src.get("layers") if isinstance(src.get("layers"), list) else []
    if es and es.get("asset_id") and not any(isinstance(l, dict) and l.get("id") == END_LAYER_ID for l in layers):
        return None
    return es


def settings_to_render_kwargs(settings: dict, default_subtitle_profile_id: int | None = None) -> dict:
    """Map stored settings onto ``ClipRenderService.render_clip_plan`` kwargs.

    Same rules as the editor panel always used when it sent a render request:
    a switched-off block sends nothing, so the preset's own value applies.
    """
    s = normalize_render_settings(settings)
    subs = s["subs_on"]
    # «Накладывать субтитры» with the style left on «по умолчанию» must still burn
    # subtitles: without a profile id the render skips the subtitle pass entirely.
    sub_id = s["sub_id"] or (default_subtitle_profile_id if subs else None)
    banner = s["banner_on"]
    return {
        "ffmpeg_preset_id": s["preset_id"],
        "subtitle_profile_id": sub_id if subs else None,
        "subtitle_provider": (s["sub_engine"] or None) if subs else None,
        # Доля высоты кадра формата (ASS PlayResY = высота кадра); у 9:16 — от 1920, как всегда.
        "subtitle_margin_v": round(s["sub_pos_pct"] / 100 * subtitle_frame_height(s["format"])) if subs else None,
        "banner_id": s["banner_id"] if banner else None,
        "banner_height_frac": s["banner_height_pct"] / 100 if banner else None,
        "banner_y_frac": s["banner_pos_pct"] / 100 if banner else None,
        "music_track_id": s["track_id"] if s["music_on"] else None,
        "mirror": s["mirror"],
        # Motion blur клипа — и сдвиговым переходам (whip), если у перехода нет своего.
        "transition": ({**s["transition"], "motion_blur": s["motion_blur"]}
                       if s["motion_blur"] and "motion_blur" not in s["transition"] else s["transition"]),
        "cover": s["cover"],
    }
