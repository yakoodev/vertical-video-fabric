"""Моушн-слои: схемы свойств по типам слоёв, поля слоя и камеры (из ``app/motion.py``)."""

from __future__ import annotations

from app.scene_engine import SceneSpec
from app.motion_flow import TRANSITION as FLOW_TRANSITION
from app.motion_schema_ads import AD_PROPS, COUNTER_ROLL, PIVOT
from app.motion_schema_flat import FLAT_PROPS
from app.motion_schema_figure import FIGURE_PROPS
from app.motion_limits import (
    MAX_TRACK, MAX_TIME_SEC, MAX_TEXT, MAX_CHART_ITEMS, MAX_NAME, MIN_ANIM_SEC, MAX_ANIM_SEC, ANIMATIONS, LOOPS,
    BLENDS, FX_KINDS, REACT_SOURCES, REACT_PROPS, REACT_BANDS, SHAPE_KINDS, PARTICLE_KINDS, PARTICLE_SHAPES, MAX_PARTICLES,
    PHYSICS_SPAWNS, PHYSICS_WALLS, PHYSICS_SHAPES, PHYSICS_BODY_KINDS, PHYSICS_SPLITS, MAX_PHYSICS_BODIES, MAX_PHYSICS_KINDS,
    CHART_KINDS, CALLOUT_STYLES, SOCIAL_STYLES, SOCIAL_THEMES, SOCIAL_MAX_LINES, PAGE_MAX_KEYS, PAGE_MAX_ZOOM,
    PAGE_EASES, NAMEPLATE_PLATFORMS,
    NAMEPLATE_STYLES, NAMEPLATE_ANIMS, NAMEPLATE_OUTROS,
    NAMEPLATE_SIZE, ALIGNS, HIGHLIGHT_STYLES, CAPTION_STYLES, DEFAULT_CAPTION_STYLE, CAPTION_ANIMATIONS,
    MAX_CAPTION_MARKS, CHAT_STYLES, MAX_CHAT_HIGHLIGHT_USERS, Z_NEAR_LIMIT, Z_FAR_LIMIT, ROT3D_LIMIT,
    CAMERA_Z_LIMIT, CAMERA_ROT_LIMIT, DEFAULT_FOV, FOV_RANGE, DEFAULT_BASE_Z, DEVICE_KINDS, DEFAULT_DEVICE_COLOR,
    VIDEO_MIN_SPEED, VIDEO_MAX_SPEED, AUDIO_MODES, AUDIO_ROLES, TRACK_MIN_GAIN_DB, TRACK_MAX_GAIN_DB,
    VOICE_THRESHOLD_DB, VOICE_HOLD_SEC, VOICE_ATTACK_SEC, VOICE_SHOUT_DB, LOGO_REVEALS, LOGO_EXITS,
    TEXT_ANIMATOR_PRESETS, DEFAULT_TEXT_ANIMATOR, TEXT_ANIM_UNITS, TEXT_ANIM_SHAPES, TEXT_ANIM_ORDERS, MAX_TEXT_ANIM_PARTS
)
from app.logo_vectorize import LogoVectorSpec
from app.code_layer import CodeManifest, CodeValues
from app.motion_fields import (
    Num, Text, Flag, Choice, Color, Colors, Paint, Obj, ListOf, AssetRef, Opt, StatusBar, OnOff, VoiceTrack,
    DbOrAuto, FxChain, PluginSpec
)

# ---------------------------------------------------------------- схема слоёв

STROKE = Obj({"color": Color("#000000"), "width": Num(6, 0, 60, 1)}, nullable=True)
BORDER = Obj({"color": Color("#ffffff"), "width": Num(6, 0, 60, 1)}, nullable=True)
TEXT_BG = Obj(
    {
        "color": Color("#000000"),
        "opacity": Num(0.6, 0, 1, 3),
        "radius": Num(16, 0, 400, 1),
        "padX": Num(24, 0, 400, 1),
        "padY": Num(12, 0, 400, 1),
        "skew": Opt(Num(0, -30, 30, 2)),
        "gradient": Opt(Colors(None, 2, 2, nullable=True)),
    },
    nullable=True,
)
HIGHLIGHT = Obj(
    {
        "words": ListOf(Num(0, 0, 999, integer=True), 100),
        "color": Color("#ffd400"),
        "bg": Color(None, nullable=True),
        # marker — полоса маркера под словами (соседние — одной полосой) вместо плашки; draw — за
        # сколько секунд плашка/маркер прорисовываются слева направо (у маркера по умолчанию 0.45),
        # delay — с какой секунды слоя (нет — после входа).
        "style": Opt(Choice("plate", HIGHLIGHT_STYLES)),
        "draw": Opt(Num(0.45, 0, 3, 3)),
        "delay": Opt(Num(0, 0, 60, 3)),
    },
    nullable=True,
)
SHADOW = Obj(
    {
        "color": Color("#000000"),
        "blur": Num(0, 0, 200, 1),
        "x": Num(0, -500, 500, 1),
        "y": Num(0, -500, 500, 1),
        "opacity": Num(0.6, 0, 1, 3),
    },
    nullable=True,
)
# Пустое семейство — «шрифт по умолчанию» компоновщика (список — /api/motion/fonts).
FONT = Text("", 60)
# Мягкое затемнение-градиент за текстом (scrim): читается поверх наезда и пёстрого фона.
TEXT_BACKDROP = OnOff(Obj(
    {"color": Color("#000000"), "opacity": Num(0.55, 0, 1, 3), "spread": Opt(Num(80, 0, 800, 1))},
    nullable=True,
))

TEXT_STYLE: dict = {
    "font": FONT,
    "weight": Num(800, 100, 900, integer=True),
    "size": Num(96, 12, 400, 1),
    "color": Color("#ffffff"),
    "gradient": Colors(None, 2, 2, nullable=True),
    "stroke": STROKE,
    "bg": TEXT_BG,
    "align": Choice("center", ALIGNS),
    "maxWidth": Num(920, 40, 2160, 1),
    # Фиксированная ширина блока: строки выравниваются по align внутри неё (ТОП-3, цитата).
    "boxWidth": Opt(Num(0, 40, 2160, 1)),
    "lineHeight": Num(1.15, 0.8, 2, 3),
    "letterSpacing": Num(0, -20, 100, 1),
    "uppercase": Flag(False),
    "italic": Flag(False),
    "highlight": HIGHLIGHT,
    "backdrop": Opt(TEXT_BACKDROP),
}

CROP = Obj(
    {"x": Num(0, 0, 1, 4), "y": Num(0, 0, 1, 4), "w": Num(1, 0.01, 1, 4), "h": Num(1, 0.01, 1, 4)},
    nullable=True,
)
# Общее у image и video: экран шириной w, окно crop, скругление, рамка — или корпус телефона.
# device/deviceColor/island необязательны: у старых слоёв их нет — и нормализация их не добавляет.
PICTURE: dict = {
    "w": Num(600, 10, 4000, 1),
    "radius": Num(0, 0, 2000, 1),
    "border": BORDER,
    "crop": CROP,
    "flipX": Flag(False),
    # Картинка во весь кадр — сам кадр (сцена истории), а не фон: lint не зовёт такой кадр пустым.
    "content": Opt(Flag(True)),
    "device": Opt(Choice("phone", DEVICE_KINDS, nullable=True)),
    "deviceColor": Opt(Color(DEFAULT_DEVICE_COLOR)),
    # Нет island — движок решает сам: у картинки да, у видео только со statusBar.
    "island": Opt(Flag(True)),
    "statusBar": Opt(StatusBar()),
    "statusBarColor": Opt(Color("#000000")),
    "screenGlare": Opt(Flag(False)),
}

# Окно страницы в CSS px (null — первый экран во всю ширину страницы, высота — по пропорции слоя 9:16).
PAGE_REGION = Obj(
    {"x": Num(0, 0, 4000, 1), "y": Num(0, 0, 200000, 1), "w": Num(390, 20, 4000, 1), "h": Num(844, 20, 200000, 1)},
    nullable=True,
)

PROPS: dict[str, dict] = {
    "text": {"text": Text("", MAX_TEXT), **TEXT_STYLE},
    "shape": {
        "kind": Choice("rect", SHAPE_KINDS),
        "w": Num(400, 1, 4000, 1),
        "h": Num(400, 1, 4000, 1),
        "fill": Color("#ffffff", nullable=True),
        "stroke": STROKE,
        "radius": Num(0, 0, 2000, 1),
        "points": Num(5, 3, 24, integer=True),
        "dash": Flag(False),
        "bend": Opt(Num(0, -2000, 2000, 1)),
        # «От руки» (layers/sketch.ts): дрожание 0..1, вариант рисунка, «кипение» 8 раз в секунду.
        "rough": Opt(Num(0, 0, 1, 3)),
        "seed": Opt(Num(0, 0, 999999, integer=True)),
        "boil": Opt(Flag(False)),
        # Перо у фигуры от руки: hand — нажим маркера (тонкий заход, хвост на нет), even — ровная линия.
        "pen": Opt(Choice("even", ("even", "hand"))),
    },
    "image": {
        "asset_id": AssetRef(),
        "src": AssetRef(prefixes=("emoji", "sticker"), allow_id=False),
        **PICTURE,
    },
    # Немое видео из библиотеки в слое: секунда файла = from + (t − start)·speed;
    # за концом файла loop — снова с from, freeze — последний кадр, иначе пусто.
    "video": {
        "asset_id": AssetRef(),
        **PICTURE,
        "from": Num(0, 0, MAX_TIME_SEC, 3),
        "speed": Num(1, VIDEO_MIN_SPEED, VIDEO_MAX_SPEED, 3),
        "loop": Flag(False),
        "freeze": Flag(True),
        # Стоп-кадр: весь слой держится кадр секунды from (speed/loop не действуют).
        "hold": Opt(Flag(False)),
        # Звук файла в микс рендера (режим «дорожка»: без автоподгонки, громкость — volume ×
        # gain_db). Нет поля — немое, как раньше: старые клипы не меняются.
        "audio": Opt(Flag(False)),
        "volume": Opt(Num(1, 0, 2, 3)),
        "gain_db": Opt(Num(0, TRACK_MIN_GAIN_DB, TRACK_MAX_GAIN_DB, 2)),
        "role": Opt(Choice("ambience", AUDIO_ROLES)),
        "fx": Opt(FxChain()),
    },
    "emoji": {"char": Text("", 32), "size": Num(160, 12, 1000, 1)},
    # Частицы одним слоем; необязательные поля движок берёт по виду (burst — разлёт 1.2 с с тяжестью…).
    "particles": {
        "kind": Choice("burst", PARTICLE_KINDS),
        "count": Num(40, 1, MAX_PARTICLES, integer=True),
        "colors": Colors(("#ffd400", "#ffffff"), 1, 6),
        "shape": Opt(Choice("star4", PARTICLE_SHAPES)),
        "asset_id": Opt(AssetRef()),
        "src": Opt(AssetRef(prefixes=("emoji", "sticker"), allow_id=False)),
        "size": Num(28, 2, 400, 1),
        "spread": Num(360, 0, 3000, 1),
        "duration": Opt(Num(1.2, 0.1, 20, 3)),
        "seed": Opt(Num(0, 0, 999999, integer=True)),
        "gravity": Opt(Num(0, -5000, 5000, 1)),
        "repeat": Flag(False),
        "glow": Opt(Flag(False)),
    },
    # Физика твёрдых тел (frontend/src/motion/physics.ts): мир считается заранее, превью = рендер. Необязательные
    # поля движок берёт сам (тяжесть 1, упругость 0.3…); рамка, точки и опоры — доли кадра.
    "physics": {
        "bodies": ListOf(Obj({
            "kind": Choice("text", PHYSICS_BODY_KINDS),
            "text": Opt(Text("", 200)),
            "split": Opt(Choice("letters", PHYSICS_SPLITS)),
            "asset_id": Opt(AssetRef()),
            "src": Opt(AssetRef(prefixes=("emoji", "sticker"), allow_id=False)),
            "shape": Opt(Choice("box", PHYSICS_SHAPES)),
            "size": Opt(Num(120, 8, 800, 1)),
            "aspect": Opt(Num(1, 0.1, 12, 3)),
            "count": Opt(Num(1, 1, MAX_PHYSICS_BODIES, integer=True)),
            "colors": Opt(Colors(None, 1, 6)),
            "font": Opt(Text("", 80)),
            "weight": Opt(Num(900, 100, 900, integer=True)),
            "stroke": Opt(Color(None, nullable=True)),
        }), MAX_PHYSICS_KINDS),
        "spawn": Opt(Choice("drop", PHYSICS_SPAWNS)),
        "walls": Opt(Choice("frame", PHYSICS_WALLS)),
        "bounds": Opt(Obj({"x": Num(0, 0, 1, 4), "y": Num(0, 0, 1, 4), "w": Num(1, 0.05, 1, 4),
                           "h": Num(1, 0.05, 1, 4)}, nullable=True)),
        "gravity": Opt(Num(1, -3, 3, 3)),
        "restitution": Opt(Num(0.3, 0, 1, 3)),
        "friction": Opt(Num(0.3, 0, 1, 3)),
        "at": Opt(Num(0, 0, 60, 3)),
        "spread": Opt(Num(1.5, 0, 20, 3)),
        "power": Opt(Num(1400, 0, 8000, 1)),
        "origin": Opt(Obj({"x": Num(0.5, -0.2, 1.2, 4), "y": Num(0.5, -0.2, 1.2, 4)}, nullable=True)),
        "impulse": Opt(Obj({"at": Num(0.5, 0, 60, 3), "x": Num(0.5, -0.2, 1.2, 4), "y": Num(0.5, -0.2, 1.2, 4),
                            "force": Opt(Num(1600, 0, 10000, 1)), "radius": Opt(Num(0.35, 0.01, 3, 3)),
                            "lift": Opt(Num(0.25, 0, 2, 3))}, nullable=True)),
        "platforms": Opt(ListOf(Obj({"x": Num(0.5, -0.5, 1.5, 4), "y": Num(0.7, -0.5, 1.5, 4),
                                     "w": Num(0.3, 0.01, 2, 4), "h": Num(0.02, 0.005, 1, 4),
                                     "angle": Opt(Num(0, -90, 90, 2))}), 8)),
        "seed": Opt(Num(0, 0, 999999, integer=True)),
        "spin": Opt(Num(1, 0, 10, 3)),
    },
    "counter": {
        "from": Num(0, -1e12, 1e12, 4),
        "to": Num(100, -1e12, 1e12, 4),
        "decimals": Num(0, 0, 3, integer=True),
        "prefix": Text("", 20),
        "suffix": Text("", 20),
        "thousands": Text("", 3),
        **TEXT_STYLE,
        **COUNTER_ROLL,
    },
    "progress": {
        "w": Num(800, 20, 2160, 1),
        "h": Num(40, 4, 400, 1),
        "value": Num(1, 0, 1, 4),
        "track": Color("#ffffff33"),
        "fill": Paint("#ff3b30"),
        "radius": Num(20, 0, 200, 1),
        "label": Flag(False),
        "font": FONT,
        "labelColor": Color("#ffffff"),
        "glow": Opt(Flag(True)),
    },
    "chart": {
        "kind": Choice("bar", CHART_KINDS),
        "data": ListOf(
            Obj({"label": Text("", 40), "value": Num(0, -1e12, 1e12, 4), "color": Color(None, nullable=True)}),
            MAX_CHART_ITEMS,
        ),
        "w": Num(800, 50, 2160, 1),
        "h": Num(600, 50, 3840, 1),
        "palette": Colors((), 0, 12),
        "font": FONT,
        "labelColor": Color("#ffffff"),
        "showValues": Flag(True),
        "title": Text("", 100),
        "panel": Opt(Color(None, nullable=True)),
        "glow": Opt(Flag(True)),
        "centerLabel": Opt(Text("", 40)),
    },
    "callout": {
        "title": Text("", 100),
        "subtitle": Text("", 160),
        "accent": Color("#ffcc00"),
        "style": Choice("bar", CALLOUT_STYLES),
        "font": FONT,
        "w": Num(900, 100, 2160, 1),
        "skew": Opt(Num(0, -30, 30, 2)),
        "icon": Opt(Text("", 32)),
    },
    # Карточка соцсети: comment — комментарий (сердечко со счётом справа), post — пост ленты
    # (картинка 5:3, ответы/репосты/лайки). Лайки считают от likes до likesTo по progress.
    "social": {
        "style": Choice("comment", SOCIAL_STYLES),
        "theme": Choice("dark", SOCIAL_THEMES),
        "name": Text("", 40),
        "handle": Opt(Text("", 40)),
        "time": Opt(Text("", 24)),
        "text": Text("", 500),
        "maxLines": Opt(Num(SOCIAL_MAX_LINES, 1, 20, integer=True)),
        "avatar": Opt(Text("", 8)),
        "accent": Color("#8b5cf6"),
        "avatarImage": Opt(AssetRef(prefixes=("emoji", "sticker"))),
        "image": Opt(AssetRef(prefixes=("emoji", "sticker"))),
        "likes": Num(0, 0, 1e10, integer=True),
        "likesTo": Opt(Num(0, 0, 1e10, integer=True)),
        "replies": Opt(Num(0, 0, 1e10, integer=True)),
        "reposts": Opt(Num(0, 0, 1e10, integer=True)),
        "liked": Flag(False),
        "verified": Flag(False),
        "w": Num(900, 400, 2160, 1),
        "font": FONT,
    },
    # Страница сайта: кадр версии снимка (webpage:<page_id>:<version>), окно region в CSS px страницы,
    # прокрутка scroll и приближение zoom по секундам слоя, касания taps — круги-волны в точках страницы.
    "page": {
        "page_id": Num(0, 0, 1e9, integer=True),
        "version": Num(1, 1, 100000, integer=True),
        "pageWidth": Num(390, 200, 4000, 1),
        "region": PAGE_REGION,
        "scroll": ListOf(Obj({"t": Num(0, 0, MAX_TIME_SEC, 3), "y": Num(0, 0, 200000, 1),
                              "ease": Opt(Choice("inOut", PAGE_EASES))}), PAGE_MAX_KEYS),
        "zoom": ListOf(Obj({"t": Num(0, 0, MAX_TIME_SEC, 3), "z": Num(1, 1, PAGE_MAX_ZOOM, 3),
                            "cx": Opt(Num(0.5, 0, 1, 4)), "cy": Opt(Num(0.5, 0, 1, 4)),
                            "ease": Opt(Choice("inOut", PAGE_EASES))}), PAGE_MAX_KEYS),
        "taps": ListOf(Obj({"t": Num(0, 0, MAX_TIME_SEC, 3), "x": Num(0, 0, 4000, 1), "y": Num(0, 0, 200000, 1)}),
                       PAGE_MAX_KEYS),
        "tapColor": Opt(Color("#ffffff")),
        **{k: v for k, v in PICTURE.items() if k not in ("crop", "flipX", "content")},
        "w": Num(560, 10, 4000, 1),
    },
    # Код-слой («мотив», app/code_layer.py): страница с render(t), манифест свойств и их значения; w×h — размер
    # страницы в опорных px (CSS px страницы = px кадра 1080×1920). Длина слоя ≤ 60 с, html ≤ 64 КБ (линтер).
    "code": {
        "html": Text("", 70000),
        "manifest": CodeManifest(),
        "values": CodeValues(),
        "goal": Text("", 160),
        "w": Num(1080, 16, 2160, 1),
        "h": Num(600, 16, 2160, 1),
    },
    # Плашка канала: пилюля со значком площадки и ником. accent null — цвет площадки;
    # boxWidth — рамка слоя, пилюля в ней по align (бренд ставит её от края кадра).
    "nameplate": {
        "platform": Choice("twitch", NAMEPLATE_PLATFORMS),
        "handle": Text("", 40),
        "style": Choice("glass", NAMEPLATE_STYLES),
        "accent": Color(None, nullable=True),
        "size": Num(NAMEPLATE_SIZE, 32, 200, 1),
        "font": FONT,
        "weight": Num(800, 100, 900, integer=True),
        "color": Color("#ffffff"),
        "align": Choice("center", ALIGNS),
        "boxWidth": Opt(Num(0, 0, 2160, 1)),
        "anim": Choice("subtle", NAMEPLATE_ANIMS),
        "live": Flag(False),
        "outro": Choice("none", NAMEPLATE_OUTROS),
    },
    # Всё, кроме style, необязательно: не задано — берётся из пресета style в движке.
    # Подставь мы здесь свои умолчания, пресет бы не работал.
    "captions": {
        "style": Choice(DEFAULT_CAPTION_STYLE, CAPTION_STYLES),
        "font": Opt(FONT),
        "weight": Opt(Num(900, 100, 900, integer=True)),
        "size": Opt(Num(88, 12, 400, 1)),
        "color": Opt(Color("#ffffff")),
        "dimColor": Opt(Color(None, nullable=True)),
        "activeColor": Opt(Color("#ffe81f")),
        "activeBg": Opt(Color(None, nullable=True)),
        "gradient": Opt(Colors(None, 2, 2, nullable=True)),
        "stroke": Opt(STROKE),
        "glow": Opt(Color(None, nullable=True)),
        "bg": Opt(TEXT_BG),
        "uppercase": Opt(Flag(True)),
        "punctuation": Opt(Flag(False)),
        "maxWords": Opt(Num(3, 1, 8, integer=True)),
        "maxLines": Opt(Num(2, 1, 3, integer=True)),
        "maxWidth": Opt(Num(900, 100, 2160, 1)),
        "lineHeight": Opt(Num(1.12, 0.8, 2, 3)),
        "letterSpacing": Opt(Num(0, -20, 100, 1)),
        # i — номер слова в comp.words; w и t — якорь (текст и начало слова, секунды кусков
        # подряд): после перезаписи слов номер ищется заново по ним (app/caption_marks.py).
        "highlightWords": Opt(
            ListOf(Obj({"i": Num(0, 0, 100000, integer=True), "color": Color("#2bff6b"),
                        "w": Opt(Text("", 60)), "t": Opt(Num(0, 0, MAX_TIME_SEC, 3))}), MAX_CAPTION_MARKS)
        ),
        "emoji": Opt(ListOf(Obj({"i": Num(0, 0, 100000, integer=True), "char": Text("", 32),
                                 "w": Opt(Text("", 60)), "t": Opt(Num(0, 0, MAX_TIME_SEC, 3))}), MAX_CAPTION_MARKS)),
        # Цвет слов второго, третьего… говорящего (метка s у слова в comp.words: A, B, C…).
        # Не задано — свой цвет на каждого, кроме главного (A).
        "speakerColors": Opt(ListOf(Obj({"s": Text("B", 8), "color": Color("#7dd3fc")}), 8)),
        # Чьи слова показывает слой: [] — всех; ["A"] — только главного, ["B", "C", "D"] — остальных
        # (второй слой субтитров другим местом и мельче — голоса не мешают друг другу).
        "speakers": Opt(ListOf(Text("A", 8), 8)),
        "animation": Opt(Choice("pop", CAPTION_ANIMATIONS)),
        "wordScale": Opt(Num(1.12, 1, 1.4, 3)),
        "tilt": Opt(Num(0, -20, 20, 2)),
        # Эмфаза слов (comp.words[i].e, app/word_emphasis.py): кегль уровня 1 и цвет (null — активный).
        "emphScale": Opt(Num(1.25, 1, 2, 3)),
        "emphColor": Opt(Color(None, nullable=True)),
        # Плавное появление фразы (страницы) с нуля за столько секунд; нет/0 — как было (app/stream_captions.py).
        "pageFade": Opt(Num(0, 0, 1, 3)),
        # Последняя страница держится до конца слоя (финальный призыв «Пиши почему» не гаснет за ~1 с до конца
        # ролика); слова при этом не растягиваются — линт не видит в них оборванной фразы.
        "holdEnd": Opt(Flag(False)),
    },
    # Сообщения берутся не из слоя, а из чата клипа (comp.chat) — слой задаёт вид и фильтры.
    "chat": {
        "style": Choice("twitch-dark", CHAT_STYLES),
        "w": Num(760, 200, 1080, 1),
        "maxMessages": Num(6, 1, 12, integer=True),
        "fontSize": Num(34, 14, 80, 1),
        "font": Opt(FONT),
        "showBadges": Flag(True),
        "showEmotes": Flag(True),
        "filter": Obj(
            {
                "minLength": Num(0, 0, 200, integer=True),
                "hideLinks": Flag(True),
                "hideCommands": Flag(True),
            }
        ),
        "highlightUsers": ListOf(Text("", 40), MAX_CHAT_HIGHLIGHT_USERS),
        "delay": Num(0, 0, 30, 2),
        "bg": Num(0.75, 0, 1, 3),
        "ttl": Num(15, 0, 600, 1),
    },
    "audio": {
        "asset_id": AssetRef(prefixes=("sfx",)),
        # effect (нет поля) — эффект: сервис подгоняет громкие места под голос клипа, volume ≤ 1;
        # track — дорожка (песня, звук ролика): без подгонки, volume 0..2 × gain_db.
        "mode": Opt(Choice("effect", AUDIO_MODES)),
        "volume": Num(1, 0, 2, 3),
        "gain_db": Opt(Num(0, TRACK_MIN_GAIN_DB, TRACK_MAX_GAIN_DB, 2)),
        "fadeIn": Num(0, 0, 10, 3),
        "fadeOut": Num(0, 0, 10, 3),
        "offset": Num(0, 0, MAX_TIME_SEC, 3),
        "duck": Flag(False),
        # Роль звука в сведении (app/audio_mix.py): voice — голос/озвучка, music, sfx, ambience — фон.
        # Нет поля — по имени слоя и длине (audio_mix.layer_role).
        "role": Opt(Choice("sfx", AUDIO_ROLES)),
        # Цепочка эффектов звука слоя (app/audio_fx.py): эквалайзер, компрессор, ревёрб, свип фильтра…
        "fx": Opt(FxChain()),
        # VST-обработка (app/audio_plugins_api.py): исходник, готовый файл, цепочка, обход, рисунок нот. Рендер играет
        # asset_id (готовый файл или исходник при обходе) — это поле только для повторной правки.
        "vst": Opt(PluginSpec()),
        # Озвучка add_voiceover (app/voiceover.py): реплика с разметкой (app/voice_markup.py), что движок из неё не
        # понял, дубли с оценками (app/voice_takes.py) и номер выбранного — их меняет voice_takes. Рендер не читает.
        "markup": Opt(Text("", 600)),
        "markup_warnings": Opt(ListOf(Text("", 300), 8)),
        "takes": Opt(ListOf(Obj({
            "asset_id": Opt(AssetRef()), "wpm": Opt(Num(0, 0, 600, 1)), "pace_off": Opt(Num(0, 0, 600, 1)),
            "wer": Opt(Num(0, 0, 10, 3)), "heard_share": Opt(Num(0, 0, 1, 3)),
            "artefacts": Opt(ListOf(Text("", 120), 6)), "lead": Opt(Num(0, 0, 50, integer=True)),
            "splice": Opt(Flag(False)),  # склейка из кусков дублей (app/voice_splice_tools.py)
        }), 5)),
        "take": Opt(Num(1, 1, 5, integer=True)),
    },
    # Аватар владельца, который «говорит»: состояние (idle/talk/shout) по громкости голоса
    # дорожки — сервер считает его по кадрам (app/pngtuber.py) и отдаёт движку массивом
    # (comp.voice). Каждое состояние — картинка или анимация (GIF/APNG/webm с альфой),
    # циклится по времени клипа.
    "pngtuber": {
        "states": Obj({"idle": AssetRef(), "talk": AssetRef(), "shout": Opt(AssetRef())}),
        "voice": Obj({
            # Нет track и asset_id — "speech": дорожки распознавания речи источника.
            "track": Opt(VoiceTrack()),
            # Голос из файла библиотеки (звук), секунда файла = время от start слоя.
            "asset_id": Opt(AssetRef()),
            "threshold_db": Opt(DbOrAuto(VOICE_THRESHOLD_DB, -80, 0)),
            "hold": Num(VOICE_HOLD_SEC, 0, 2, 3),
            "attack": Num(VOICE_ATTACK_SEC, 0, 0.5, 3),
            "shout_db": Num(VOICE_SHOUT_DB, -60, 0, 1),
        }),
        "w": Num(300, 10, 4000, 1),
        # Масштаб без сглаживания (пиксель-арт); нет поля — авто: исходник ≤ 256 px.
        "pixelated": Opt(Flag(True)),
        # Подскок/растяжение в такт огибающей голоса, amount — опорные px (0..40).
        "bounce": Opt(OnOff(Obj({"amount": Num(10, 0, 40, 1)}, nullable=True))),
        "flipX": Flag(False),
    },
    # Эффект кадра поверх видео и слоёв ниже по дорожкам. Сила и наложение необязательны: не заданы —
    # свои у вида (FX_DEFAULTS движка: зерно overlay, пятна света screen, вспышка add…).
    "fx": {
        "kind": Choice("vhs", FX_KINDS),
        "intensity": Opt(Num(0.6, 0, 1, 3)),
        "speed": Num(1, 0.1, 4, 3),
        "blend": Opt(Choice("auto", ("auto", *BLENDS))),
        "color": Opt(Color("#ffffff")),  # вспышка flash_frame
        "colors": Opt(Colors(None, 1, 4)),  # пятна light_leak; нет — тёплые
        "size": Opt(Num(1.6, 0, 64, 2)),  # зерно / шаг строк, опорн. px; у backdrop — радиус размытия (22)
        "seed": Opt(Num(0, 0, 999999, integer=True)),
    },
}

# Кодовая 3D/2D-сцена (frontend/src/motion/scene, docs/motion/scene-engine.md): вьюпорт w×h опорных px
# (нет — весь опорный кадр), clip — обрезать по вьюпорту, scene — JSON-сцена (app/scene_engine.SceneSpec).
PROPS["scene"] = {
    "w": Opt(Num(1080, 16, 4000, 1)),
    "h": Opt(Num(1920, 16, 4000, 1)),
    "clip": Opt(Flag(True)),
    "scene": SceneSpec(),
}

# Логотип пишется кистью (frontend/src/motion/layers/logoreveal.ts): картинка asset_id открывается вдоль
# мазков logo (app/logo_vectorize.py; нет — рендер извлечёт их сам из файла), брызги, свечение glow,
# удар hit (null — без удара), уход exit. Умолчания необязательных полей знает движок (LOGO_DEFAULTS).
PROPS["logo_reveal"] = {
    "asset_id": AssetRef(),
    "logo": Opt(LogoVectorSpec()),
    "w": Num(900, 20, 4000, 1),
    "draw": Num(1.1, 0.1, 10, 3),
    "delay": Opt(Num(0, 0, MAX_TIME_SEC, 3)),
    "order": Opt(ListOf(Num(0, 0, 999, integer=True), 400)),
    "reveal": Opt(Choice("brush", LOGO_REVEALS)),
    "color": Opt(Color(None, nullable=True)),
    "glow": Opt(Color("#ffffff", nullable=True)),
    "glowSize": Opt(Num(26, 0, 200, 1)),
    "glowStrength": Opt(Num(1, 0, 3, 3)),
    "splatter": Opt(Num(0.5, 0, 1, 3)),
    "splatterColor": Opt(Color(None, nullable=True)),
    "brush": Opt(Num(0.6, 0, 1, 3)),
    "hit": Opt(Obj({
        "at": Opt(Num(1.1, 0, MAX_TIME_SEC, 3)),
        "scale": Opt(Num(1.07, 1, 1.5, 3)),
        "flash": Opt(Num(0.8, 0, 1, 3)),
        "burst": Opt(Num(1, 0, 1, 3)),
        "shake": Opt(Num(0, 0, 80, 1)),
    }, nullable=True, default_on=True)),
    "exit": Opt(Obj({
        "kind": Choice("none", LOGO_EXITS),
        "dur": Opt(Num(0.35, 0.05, 5, 3)),
        "angle": Opt(Num(-16, -80, 80, 2)),
    }, nullable=True)),
    "seed": Opt(Num(7, 0, 999999, integer=True)),
    # Кипение — рисованная анимация на двойках (layers/logoboil.ts): размах, эскиз контуром, рывок, петля.
    "boil": Opt(Num(0, 0, 20, 2)),
    "sketch": Opt(Flag(False)),
    "burst": Opt(Num(0.3, 0, 2, 3)),
    "loop": Opt(Num(6, 1, 48, integer=True)),
    "scratches": Opt(Num(6, 0, 24, integer=True)),
}

# Слово «в мире игры» (frontend/src/motion/layers/tracked.ts): текст лежит на поверхности по треку track
# (app/world_track.py, track_surface) — едет и поворачивается с ней (текст — горизонтально). x/y/scale/rotation слоя — место и
# размер на плоскости (доли). Пусто у стиля — пресет graffiti3d (как в референсе владельца). words — время
# появления каждого слова (шкала clip, по слогам вокала). Данные трека (trackData) сервис кладёт сам.
TRACKED_TEXT_PRESETS = ("graffiti3d", "plain")
TEXT_REVEALS = ("pop", "fade", "slam", "none")
TRACKED_BLENDS = ("paint", "normal", "multiply", "screen", "overlay", "soft-light")
TRAIL_BLENDS = ("normal", "screen", "add")
PROPS["tracked_text"] = {
    "text": Text("", 200),
    "track": Text("", 20),
    "preset": Opt(Choice("graffiti3d", TRACKED_TEXT_PRESETS)),
    "font": Opt(FONT),
    "weight": Opt(Num(700, 100, 900, integer=True)),
    "color": Opt(Color("#ffffff")),
    "gradient": Opt(Colors(None, 2, 2, nullable=True)),
    "stroke": Opt(Obj({"color": Color("#ffffff"), "width": Num(7, 0, 40, 2)}, nullable=True)),
    "extrude": Opt(Obj({"color": Color("#1b1250"), "depth": Num(10, 0, 40, 2), "angle": Num(50, -180, 180, 1)},
                       nullable=True)),
    "skew": Opt(Num(-9, -30, 30, 2)),
    "uppercase": Opt(Flag(False)),
    "fit": Opt(Num(0.9, 0.1, 3, 3)),
    "lineHeight": Opt(Num(1.0, 0.6, 2, 3)),
    "words": Opt(ListOf(Obj({"t": Num(0, 0, MAX_TIME_SEC, 3), "w": Opt(Text("", 60))}), 40)),
    "reveal": Opt(Choice("pop", TEXT_REVEALS)),
    # Как слово ложится в кадр (layers/trackedblend.ts): paint (нет поля) — «краска» со светом и фактурой
    # поверхности; normal — наклейка (graffiti3d — «панч» как в референсе); multiply/screen/overlay/soft-light.
    "blend": Opt(Choice("paint", TRACKED_BLENDS)),
    "paint": Opt(Obj({"shade": Opt(Num(0.85, 0, 2, 3)), "texture": Opt(Num(0.6, 0, 2, 3)),
                      "exposure": Opt(Num(0.7, 0, 2, 3)), "tint": Opt(Num(0.3, 0, 1, 3)),
                      "grain": Opt(Num(0.05, 0, 0.5, 3)), "soften": Opt(Num(0.8, 0, 10, 2)),
                      "opacity": Opt(Num(0.92, 0, 1, 3))}, nullable=True)),
}
# След летящего объекта (граната): растущая линия по треку точки track (track_object), свечение, пунктир,
# гаснущий хвост tail (с; 0 — весь путь); from/to — окно следа на шкале clip; anchor world — дуга едет с фоном.
TRAIL_STYLES = ("solid", "dashed", "dotted")
TRAIL_ANCHORS = ("world", "screen")
PROPS["trail"] = {
    "track": Text("", 20),
    "color": Color("#ff3b5c"),
    "glowColor": Opt(Color("#ff3b5c")),
    "width": Num(10, 1, 80, 2),
    "glow": Opt(Num(1, 0, 1.5, 3)),
    "style": Opt(Choice("solid", TRAIL_STYLES)),
    "tail": Opt(Num(0, 0, 30, 3)),
    "fadeTail": Opt(Flag(True)),
    "head": Opt(Flag(True)),
    "from": Opt(Num(0, 0, MAX_TIME_SEC, 3)),
    "to": Opt(Num(0, 0, MAX_TIME_SEC, 3)),
    "anchor": Opt(Choice("world", TRAIL_ANCHORS)),
    # Нет — свечение screen, ядро normal; задано — всё этим режимом.
    "blend": Opt(Choice("screen", TRAIL_BLENDS)),
}

PROPS.update(AD_PROPS)
PROPS.update(FLAT_PROPS)
# Формула / график / схема для объяснялок (app/motion_schema_figure.py).
PROPS.update(FIGURE_PROPS)
# Перетекающий переход между сценами (app/motion_flow.py): группы слоёв A/B, вид, маска, кривая.
PROPS["transition"] = FLOW_TRANSITION
# Группа слоёв (frontend/src/motion/groups.ts): своих полей почти нет — трансформ, ключи, вход/выход и петли
# у неё как у любого слоя; collapsed — свёрнута ли в списке слоёв редактора.
PROPS["group"] = {"collapsed": Opt(Flag(False))}

# Текстовый аниматор (in/out type "animator", frontend/src/motion/textanim.ts): свойства «откуда» — значения, в
# которых стоит единица текста, пока селектор выбирает её целиком (opacity 0..1, x/y/blur/tracking — опорн. px,
# scale — множитель, rotation — градусы). Все поля необязательные: нет — как в пресете.
TEXT_ANIM_PROPS = {
    "opacity": Opt(Num(1, 0, 1, 3)),
    "x": Opt(Num(0, -1500, 1500, 1)),
    "y": Opt(Num(0, -1500, 1500, 1)),
    "scale": Opt(Num(1, 0, 5, 3)),
    "rotation": Opt(Num(0, -720, 720, 1)),
    "blur": Opt(Num(0, 0, 120, 1)),
    "tracking": Opt(Num(0, -60, 200, 1)),
}
# Дорожка аниматора: форма селектора, ease high/low −1..1, мягкость края квадрата, ширина диапазона (доля текста),
# window — часть входа [от, до], all — без селектора (все единицы разом), amount −1..1.
TEXT_ANIM_PART = {
    "props": Obj(TEXT_ANIM_PROPS),
    "shape": Opt(Choice("rampUp", TEXT_ANIM_SHAPES)),
    "easeHigh": Opt(Num(0, -1, 1, 3)),
    "easeLow": Opt(Num(0, -1, 1, 3)),
    "smoothness": Opt(Num(1, 0, 1, 3)),
    "width": Opt(Num(0.5, 0, 1, 3)),
    "window": Opt(ListOf(Num(0, 0, 1, 3), 2)),
    "all": Opt(Flag(False)),
    "amount": Opt(Num(1, -1, 1, 3)),
}
# Аниматор целиком: пресет (данные — frontend/src/motion/textAnimators.json) и правки поверх: unit/order/seed/
# overlap/ease — на все дорожки, props/shape/easeHigh/easeLow/smoothness — на первую, parts — свои дорожки.
TEXT_ANIMATOR = {
    "preset": Opt(Choice(DEFAULT_TEXT_ANIMATOR, tuple(TEXT_ANIMATOR_PRESETS))),
    "unit": Opt(Choice("char", TEXT_ANIM_UNITS)),
    "order": Opt(Choice("forward", TEXT_ANIM_ORDERS)),
    "seed": Opt(Num(1, 0, 1_000_000, 0, integer=True)),
    "overlap": Opt(Num(0.5, 0, 1, 3)),
    "ease": Opt(Text("", 48)),
    "props": Opt(Obj(TEXT_ANIM_PROPS)),
    "shape": Opt(Choice("rampUp", TEXT_ANIM_SHAPES)),
    "easeHigh": Opt(Num(0, -1, 1, 3)),
    "easeLow": Opt(Num(0, -1, 1, 3)),
    "smoothness": Opt(Num(1, 0, 1, 3)),
    "parts": Opt(ListOf(Obj(TEXT_ANIM_PART), MAX_TEXT_ANIM_PARTS)),
}

# ease — своя кривая хода входа/выхода (сдвиг, масштаб, поворот; прозрачность — своя): имя, bezier(...), spring(...).
# animator — настройки текстового аниматора (только при type "animator").
ANIM = {"type": Choice("none", ANIMATIONS), "duration": Num(0.3, MIN_ANIM_SEC, MAX_ANIM_SEC, 3), "ease": Opt(Text("", 48)),
        "animator": Opt(Obj(TEXT_ANIMATOR))}
LOOP = {"type": Choice("none", LOOPS), "speed": Num(1, 0.1, 5, 3), "amount": Num(1, 0, 3, 3)}
# Реакция на громкость клипа: source — чья огибающая, prop — что «дышит», amount 0..3, smooth 0..1
# (окно сглаживания до 0.5 с назад), color — цвет свечения (prop glow).
REACT = {
    "source": Choice("voice", REACT_SOURCES),
    "prop": Choice("scale", REACT_PROPS),
    # Полоса частот: нет — вся громкость (как раньше); bass — пульс бочки и баса (frontend/src/motion/levels.ts).
    "band": Opt(Choice("full", REACT_BANDS)),
    "amount": Num(1, 0, 3, 3),
    "smooth": Num(0.15, 0, 1, 3),
    "color": Opt(Color("#ffffff")),
}

PIN_EDGES = ("left", "top", "right", "bottom")
RESPONSIVE = Obj({"intro": Num(0, 0, MAX_ANIM_SEC * 4, 3), "outro": Num(0, 0, MAX_ANIM_SEC * 4, 3),
                  "base": Num(1, 0.1, MAX_TIME_SEC, 3)}, nullable=True)
PIN = Obj({"to": Text("", 32), "edges": Opt(ListOf(Choice("left", PIN_EDGES), 4)),
           "pad": Opt(ListOf(Num(0, -2000, 2000, 1), 4))}, nullable=True)
TEMPLATE_REF = Obj({"id": Text("", 64), "inst": Text("", 32), "uid": Opt(Text("", 32))}, nullable=True)

# Общие поля любого слоя (кроме id/type/start/end/keys/in/out/loop/props —
# у них своя логика ниже).
LAYER_FIELDS: dict = {
    "name": Text("", MAX_NAME),
    "track": Num(0, 0, MAX_TRACK, integer=True),
    "hidden": Flag(False),
    "locked": Flag(False),
    "x": Num(0.5, -2, 3, 4),
    "y": Num(0.5, -2, 3, 4),
    "scale": Num(1, 0.05, 10, 4),
    "rotation": Num(0, -3600, 3600, 2),
    "opacity": Num(1, 0, 1, 4),
    "shadow": SHADOW,
    "blend": Choice("normal", BLENDS),
    # За персонажем: рисуется под вырезанной основой (нужен хромакей источника).
    "behind": Flag(False),
    # Едет и зумится вместе с видео по ключам камеры; по умолчанию слой стоит, как раньше.
    "followCamera": Flag(False),
    # Псевдо-3D: нет полей — слой плоский, как раньше (нормализация их не добавляет). Задана z (хоть
    # 0) — слой в сцене: едет с 3D-камерой и наездом, как followCamera.
    "z": Opt(Num(0, -Z_NEAR_LIMIT, Z_FAR_LIMIT, 1)),
    "rotX": Opt(Num(0, -ROT3D_LIMIT, ROT3D_LIMIT, 2)),
    "rotY": Opt(Num(0, -ROT3D_LIMIT, ROT3D_LIMIT, 2)),
    # Точка наклона и наезда (доли кадра): rotX/rotY и ключи scale — вокруг неё, а не центра слоя. Одинаковый
    # pivot и ключи у группы (блоки страницы) — наклон и наезд всей группы как одного экрана.
    "pivot": Opt(PIVOT),
    # Motion blur, затвор 0..1 (доля интервала кадра; 0.5 — «180°»): быстрый слой смазан по пути
    # (frontend/src/motion/motionblur.ts). Нет — значение клипа render.motion_blur; 0 — резко.
    "motionBlur": Opt(Num(0, 0, 1, 3)),
    # Группа, в которой слой (id слоя group): рисуется вместе с группой, её трансформ — поверх своего.
    "parent": Opt(Text("", 32)),
    # Ровная скорость по всему пути ключей x/y (frontend/src/motion/motionpath.ts constantPathPosition).
    "pathConstant": Opt(Flag(False)),
    # Умное растяжение (frontend/src/motion/responsive.ts): ключи первых intro и последних outro секунд держат время
    # от краёв слоя, середина тянется; base — длина слоя, под которую ставились ключи.
    "responsive": Opt(RESPONSIVE),
    # Пин (frontend/src/motion/pins.ts): края слоя следуют за рамкой слоя to (id или роль шаблона) с отступами pad.
    "pin": Opt(PIN),
    # Слой шаблона с ручками (frontend/src/motion/templates/controls.ts): id шаблона, экземпляр вставки, роль.
    "template": Opt(TEMPLATE_REF),
}

# 3D-камера (space3d.ts): dolly z (опорн. px, плюс — ближе к сцене), наклон rotX и облёт rotY вокруг
# центра плоскости кадра (°), поле зрения fov (°, 40 — покой), глубина плоскости видео-основы baseZ.
CAMERA_3D_FIELDS: dict = {
    "z": Num(0, -CAMERA_Z_LIMIT, CAMERA_Z_LIMIT, 1),
    "rotX": Num(0, -CAMERA_ROT_LIMIT, CAMERA_ROT_LIMIT, 2),
    "rotY": Num(0, -CAMERA_ROT_LIMIT, CAMERA_ROT_LIMIT, 2),
    "fov": Num(DEFAULT_FOV, FOV_RANGE[0], FOV_RANGE[1], 2),
    "baseZ": Num(DEFAULT_BASE_Z, 0, Z_FAR_LIMIT, 1),
}

CAMERA_FIELDS: dict = {
    "t": Num(0, 0, MAX_TIME_SEC, 3),
    "zoom": Num(1, 1, 4, 4),
    "x": Num(0.5, 0, 1, 4),
    "y": Num(0.5, 0, 1, 4),
}

# План по слою (frontend/src/motion/shots.ts): ключ {t, frameOn, fill|shot, move?, push?, textAfterArrival?, texts?}.
# zoom/x/y такого ключа считает движок по рамке слоя; здесь — только пределы. Числа — как SHOT_* в shots.ts.
SHOT_FILL = {"wide": 0.35, "medium": 0.6, "close": 0.9, "extreme_close": 1.4}
SHOT_SIZES = tuple(SHOT_FILL)
SHOT_LABELS = {"wide": "Общий", "medium": "Средний", "close": "Крупный", "extreme_close": "Деталь"}
SHOT_ALIASES = {"general": "wide", "long": "wide", "ws": "wide", "общий": "wide", "mid": "medium", "ms": "medium",
                "средний": "medium", "closeup": "close", "close_up": "close", "cu": "close", "крупный": "close",
                "extreme_close_up": "extreme_close", "extreme": "extreme_close", "ecu": "extreme_close",
                "detail": "extreme_close", "деталь": "extreme_close"}
SHOT_FIELDS: dict = {
    "fill": Num(0.6, 0.1, 2, 3),
    "move": Num(0.75, 0, 2, 3),
    "push": Num(1.06, 1, 1.15, 4),
}
SHOT_MAX_TEXTS = 30

# Как ключ камеры понимает x/y (frontend/src/motion/camera.ts): "center" — центр окна
# камеры (по умолчанию, точка уезжает в центр кадра); "in_place" — точка наезда стоит на
# своём месте в кадре, кадр масштабируется вокруг неё.
CAMERA_ANCHORS = ("center", "in_place")
_CAMERA_ANCHOR_ALIASES = {"pivot": "in_place", "inplace": "in_place", "in-place": "in_place", "stay": "in_place",
                          "на месте": "in_place", "centre": "center", "центр": "center"}


def in_place_center(p: float, zoom: float) -> float:
    """Центр окна камеры, при котором точка ``p`` (доля кадра) стоит на месте при ``zoom``."""
    z = min(4.0, max(1.0, float(zoom)))
    return p + (0.5 - p) / z


def camera_pivot(center: float, zoom: float, fallback: float) -> float:
    """Обратное ``in_place_center``: точка, что стоит на месте при центре ``center``
    (центр зажат в кадр); при zoom ≈ 1 — любая, берётся ``fallback``."""
    z = min(4.0, max(1.0, float(zoom)))
    if z <= 1.001:
        return fallback
    half = 0.5 / z
    return min(1.0, max(0.0, (min(1 - half, max(half, center)) * z - 0.5) / (z - 1)))
