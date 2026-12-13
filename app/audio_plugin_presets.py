"""Данные VST-модуля (app/audio_plugins.py): что известно о вшитых плагинах и готовые пресеты.

* ``KNOWN`` — подписи, вид (эффект/инструмент), «главные ручки» и лицензия плагинов образа (/opt/vst3,
  Dockerfile, стадия vst-plugins). Плагин не из списка тоже работает — у него просто нет подписи и ручек;
* ``FEATURED_LSP`` — какие из ~200 плагинов бандла LSP показывать в списке (остальные — ``all=true``);
* ``BUILTINS`` — встроенные обработки pedalboard (работают и без VST3-файлов, в т.ч. на Windows) и свои;
* ``VOICE_PRESETS`` / ``INSTRUMENT_PRESETS`` — готовые цепочки и патчи. Шаг цепочки VST3 может нести ``alt`` —
  встроенную замену: плагина нет (локальный запуск, урезанный образ) — пресет всё равно звучит, а в отчёте
  написано, что взята замена.

Значения ручек: числа — в единицах ручки (мс, Гц, дБ, %, полутоны); строка — точное значение из списка
(«LP 24 dB», «Mono»). У ручек Surge со значениями-строками («250.0 ms») число ставится в ближайшее значение.
"""

from __future__ import annotations

SURGE = "vst3:Surge XT"
SURGE_FX = "vst3:Surge XT Effects"
DEXED = "vst3:Dexed"
HALL = "vst3:DragonflyHallReverb"
ROOM = "vst3:DragonflyRoomReverb"
PLATE = "vst3:DragonflyPlateReverb"
EARLY = "vst3:DragonflyEarlyReflections"
LSP = "vst3:lsp-plugins/"
LSP_EQ = LSP + "Parametric Equalizer x8 Stereo"
LSP_COMP = LSP + "Compressor Stereo"
LSP_LIMIT = LSP + "Limiter Stereo"
LSP_DEESS = LSP + "Deesser Stereo"
LSP_GATE = LSP + "Gate Stereo"

GPL3 = "GPL-3.0"
LGPL3 = "LGPL-3.0"

# Плагины образа: подпись, вид, лицензия и главные ручки (их редактор показывает первыми).
KNOWN: dict[str, dict] = {
    SURGE: {"label": "Surge XT — синтезатор", "kind": "instrument", "license": GPL3, "vendor": "Surge Synth Team",
            "key": ["a_osc_1_type", "a_osc_1_unison_voices", "a_filter_1_type", "a_filter_1_cutoff",
                    "a_filter_1_resonance", "a_amp_eg_attack", "a_amp_eg_decay", "a_amp_eg_sustain",
                    "a_amp_eg_release", "a_volume"]},
    SURGE_FX: {"label": "Surge XT Effects — эффекты Surge", "kind": "effect", "license": GPL3,
               "vendor": "Surge Synth Team", "key": ["fx_type", "output_mix"]},
    DEXED: {"label": "Dexed — FM-синтезатор (DX7)", "kind": "instrument", "license": GPL3, "vendor": "Digital Suburban",
            "key": ["program", "cutoff", "resonance", "output"]},
    HALL: {"label": "Dragonfly — большой зал", "kind": "effect", "license": GPL3, "vendor": "Michael Willis",
           "key": ["dry_level", "late_level", "size_m", "decay_s", "predelay_ms"]},
    ROOM: {"label": "Dragonfly — комната", "kind": "effect", "license": GPL3, "vendor": "Michael Willis",
           "key": ["dry_level", "late_level", "size_m", "decay_s"]},
    PLATE: {"label": "Dragonfly — пластина", "kind": "effect", "license": GPL3, "vendor": "Michael Willis",
            "key": ["dry_level", "wet_level", "decay_s", "algorithm"]},
    EARLY: {"label": "Dragonfly — ранние отражения", "kind": "effect", "license": GPL3, "vendor": "Michael Willis",
            "key": ["dry_level", "wet_level", "size_m", "program"]},
    LSP_EQ: {"label": "LSP — параметрический эквалайзер", "kind": "effect", "license": LGPL3, "vendor": "LSP",
             "key": ["filter_type_0", "frequency_0_hz", "gain_0_db", "filter_type_1", "frequency_1_hz", "gain_1_db",
                     "output_gain_db"]},
    LSP_COMP: {"label": "LSP — компрессор", "kind": "effect", "license": LGPL3, "vendor": "LSP",
               "key": ["attack_threshold_db", "ratio", "attack_time_ms", "release_time_ms", "makeup_gain_db",
                       "dry_wet_balance"]},
    LSP_LIMIT: {"label": "LSP — лимитер", "kind": "effect", "license": LGPL3, "vendor": "LSP",
                "key": ["threshold_db", "input_gain_db", "release_time_ms"]},
    LSP_DEESS: {"label": "LSP — де-эссер", "kind": "effect", "license": LGPL3, "vendor": "LSP",
                "key": ["threshold_db", "ratio", "split_frequency_hz"]},
    LSP_GATE: {"label": "LSP — гейт (шумодав пауз)", "kind": "effect", "license": LGPL3, "vendor": "LSP",
               "key": ["curve_threshold_db", "reduction_db", "attack_ms", "release_ms"]},
}

# Лицензия по бандлу (плагины без своей записи в KNOWN).
BUNDLE_LICENSE: dict[str, str] = {"lsp-plugins": LGPL3, "Surge XT": GPL3, "Surge XT Effects": GPL3, "Dexed": GPL3,
                                  "DragonflyHallReverb": GPL3, "DragonflyRoomReverb": GPL3,
                                  "DragonflyPlateReverb": GPL3, "DragonflyEarlyReflections": GPL3}

# Остальной LSP — подписи без ручек (в списке по умолчанию).
FEATURED_LSP: dict[str, str] = {
    "Parametric Equalizer x8 Stereo": "LSP — параметрический эквалайзер",
    "Graphic Equalizer x16 Stereo": "LSP — графический эквалайзер",
    "Compressor Stereo": "LSP — компрессор",
    "Multiband Compressor Stereo x8": "LSP — многополосный компрессор",
    "Limiter Stereo": "LSP — лимитер",
    "Deesser Stereo": "LSP — де-эссер",
    "Gate Stereo": "LSP — гейт",
    "Expander Stereo": "LSP — экспандер",
    "Chorus Stereo": "LSP — хорус",
    "Flanger Stereo": "LSP — флэнджер",
    "Phaser Stereo": "LSP — фейзер",
    "Slapback Delay Stereo": "LSP — слэпбэк-дилей",
    "Artistic Delay Stereo": "LSP — дилей",
    "Filter Stereo": "LSP — фильтр",
    "Clipper Stereo": "LSP — клиппер",
    "Autogain Stereo": "LSP — автогромкость",
}

# Ручки-мусор (индикаторы, графики, видимость) — в описании плагина не показываем.
HIDDEN_PARAM_WORDS = ("visibility", "_display", "show_", "graph", "fft", "hue_", "meter", "listen", "_solo",
                      "buffer_size", "sample_rate_frames", "zoom", "area_selector", "enable_input", "enable_output",
                      "enable_sidechain")

# Встроенные обработки: pedalboard (класс) и свои (RingMod — кольцевой модулятор numpy). Ручки: [мин, макс, умолч.].
BUILTINS: dict[str, dict] = {
    "PitchShift": {"label": "Высота голоса (полутоны)", "params": {"semitones": [-12, 12, 0]}},
    "Reverb": {"label": "Реверберация (простая)", "params": {"room_size": [0, 1, 0.5], "damping": [0, 1, 0.5],
                                                             "wet_level": [0, 1, 0.33], "dry_level": [0, 1, 0.4],
                                                             "width": [0, 1, 1]}},
    "Compressor": {"label": "Компрессор (простой)", "params": {"threshold_db": [-60, 0, -20], "ratio": [1, 20, 4],
                                                                "attack_ms": [0.1, 200, 5],
                                                                "release_ms": [5, 2000, 100]}},
    "Limiter": {"label": "Лимитер (простой)", "params": {"threshold_db": [-30, 0, -1], "release_ms": [1, 1000, 100]}},
    "Gain": {"label": "Громкость", "params": {"gain_db": [-40, 24, 0]}},
    "HighpassFilter": {"label": "Срез низов", "params": {"cutoff_frequency_hz": [20, 5000, 100]}},
    "LowpassFilter": {"label": "Срез верхов", "params": {"cutoff_frequency_hz": [200, 20000, 8000]}},
    "PeakFilter": {"label": "Полоса эквалайзера", "params": {"cutoff_frequency_hz": [30, 16000, 1000],
                                                             "gain_db": [-24, 24, 0], "q": [0.1, 10, 0.7]}},
    "LowShelfFilter": {"label": "Полка низов", "params": {"cutoff_frequency_hz": [30, 1000, 200],
                                                          "gain_db": [-24, 24, 0], "q": [0.1, 4, 0.7]}},
    "HighShelfFilter": {"label": "Полка верхов", "params": {"cutoff_frequency_hz": [1000, 16000, 6000],
                                                            "gain_db": [-24, 24, 0], "q": [0.1, 4, 0.7]}},
    "Chorus": {"label": "Хорус", "params": {"rate_hz": [0, 20, 1], "depth": [0, 1, 0.25],
                                            "centre_delay_ms": [1, 50, 7], "feedback": [0, 0.95, 0],
                                            "mix": [0, 1, 0.5]}},
    "Phaser": {"label": "Фейзер", "params": {"rate_hz": [0.05, 10, 1], "depth": [0, 1, 0.5],
                                             "centre_frequency_hz": [100, 5000, 1300], "feedback": [0, 0.95, 0],
                                             "mix": [0, 1, 0.5]}},
    "Delay": {"label": "Эхо (дилей)", "params": {"delay_seconds": [0.01, 2, 0.3], "feedback": [0, 0.95, 0.3],
                                                "mix": [0, 1, 0.3]}},
    "Distortion": {"label": "Перегруз", "params": {"drive_db": [0, 60, 12]}},
    "Bitcrush": {"label": "Битовая крошка", "params": {"bit_depth": [2, 16, 8]}},
    "NoiseGate": {"label": "Гейт (простой)", "params": {"threshold_db": [-90, 0, -45], "ratio": [1, 20, 10],
                                                        "attack_ms": [0.1, 100, 1], "release_ms": [5, 2000, 100]}},
    "GSMFullRateCompressor": {"label": "Кодек GSM (сотовая связь)", "params": {}},
    "RingMod": {"label": "Кольцевой модулятор (робот)", "params": {"frequency_hz": [5, 2000, 50],
                                                                   "mix": [0, 1, 0.7]}},
}

# --------------------------------------------------------------------------- голос: цепочки эффектов


def _eq(bands: list[tuple[str, float, float]], **extra: float) -> dict:
    """Шаг «эквалайзер LSP» из полос (тип, Гц, дБ); alt — те же полосы встроенными фильтрами."""
    params: dict = dict(extra)
    alt: list[dict] = []
    for n, (kind, hz, db) in enumerate(bands):
        params.update({f"filter_type_{n}": kind, f"frequency_{n}_hz": hz, f"gain_{n}_db": db})
        if kind == "Hi-pass":
            params[f"filter_slope_{n}"] = "x2"
            alt.append({"plugin": "builtin:HighpassFilter", "params": {"cutoff_frequency_hz": hz}})
        elif kind == "Lo-pass":
            params[f"filter_slope_{n}"] = "x2"
            alt.append({"plugin": "builtin:LowpassFilter", "params": {"cutoff_frequency_hz": hz}})
        elif kind == "Bell":
            alt.append({"plugin": "builtin:PeakFilter", "params": {"cutoff_frequency_hz": hz, "gain_db": db, "q": 1.0}})
    return {"plugin": LSP_EQ, "params": params, "alt": alt}


def _comp(threshold: float, ratio: float, attack: float, release: float, makeup: float) -> dict:
    return {"plugin": LSP_COMP,
            "params": {"attack_threshold_db": threshold, "ratio": ratio, "attack_time_ms": attack,
                       "release_time_ms": release, "makeup_gain_db": makeup},
            "alt": [{"plugin": "builtin:Compressor", "params": {"threshold_db": threshold, "ratio": ratio,
                                                                "attack_ms": attack, "release_ms": release}},
                    {"plugin": "builtin:Gain", "params": {"gain_db": makeup}}]}


VOICE_PRESETS: dict[str, dict] = {
    "телефон": {
        "label": "📞 Телефон", "description": "узкая полоса 400–3400 Гц и кодек сотовой связи",
        "chain": [_eq([("Hi-pass", 400, 0), ("Lo-pass", 3400, 0), ("Bell", 1600, 6)]),
                  {"plugin": "builtin:GSMFullRateCompressor"},
                  {"plugin": "builtin:Distortion", "params": {"drive_db": 4}},
                  _comp(-24, 6, 3, 80, 6)],
    },
    "радио": {
        "label": "📻 Радио", "description": "полоса старого приёмника, лёгкий перегруз и плотный компрессор",
        "chain": [_eq([("Hi-pass", 300, 0), ("Lo-pass", 4500, 0), ("Bell", 2200, 5)]),
                  {"plugin": "builtin:Distortion", "params": {"drive_db": 10}},
                  _comp(-22, 8, 2, 60, 5),
                  {"plugin": "builtin:Gain", "params": {"gain_db": -4}}],
    },
    "большой зал": {
        "label": "⛪ Большой зал", "description": "реверберация концертного зала (Dragonfly Hall)",
        "tail": 2.5,
        "chain": [{"plugin": HALL,
                   "params": {"dry_level": 75, "early_level": 15, "late_level": 35, "size_m": 40, "decay_s": 3.2,
                              "predelay_ms": 20, "high_cut_hz": 9000},
                   "alt": [{"plugin": "builtin:Reverb",
                            "params": {"room_size": 0.92, "wet_level": 0.35, "dry_level": 0.7, "damping": 0.4}}]}],
    },
    "комната": {
        "label": "🚪 Комната", "description": "небольшая комната (Dragonfly Room)",
        "tail": 0.8,
        "chain": [{"plugin": ROOM,
                   "params": {"dry_level": 85, "early_level": 20, "late_level": 18, "size_m": 10, "decay_s": 0.6},
                   "alt": [{"plugin": "builtin:Reverb",
                            "params": {"room_size": 0.35, "wet_level": 0.2, "dry_level": 0.85}}]}],
    },
    "робот": {
        "label": "🤖 Робот", "description": "кольцевой модулятор 50 Гц, металлический гребёнчатый хорус, компрессор",
        "chain": [{"plugin": "builtin:RingMod", "params": {"frequency_hz": 50, "mix": 0.75}},
                  {"plugin": "builtin:Chorus", "params": {"rate_hz": 0.01, "depth": 0.0, "centre_delay_ms": 6,
                                                          "feedback": 0.6, "mix": 0.45}},
                  _comp(-20, 4, 5, 100, 4)],
    },
    "питч +3": {
        "label": "⬆ Питч +3", "description": "голос на 3 полутона выше, темп тот же",
        "chain": [{"plugin": "builtin:PitchShift", "params": {"semitones": 3}}],
    },
    "питч −3": {
        "label": "⬇ Питч −3", "description": "голос на 3 полутона ниже, темп тот же",
        "chain": [{"plugin": "builtin:PitchShift", "params": {"semitones": -3}}],
    },
    "компрессор голоса": {
        "label": "🎙 Компрессор голоса", "description": "срез гула, присутствие 3 кГц, компрессор, де-эссер, лимитер",
        "chain": [_eq([("Hi-pass", 80, 0), ("Bell", 250, -2), ("Bell", 3200, 3)]),
                  _comp(-22, 4, 8, 120, 6),
                  {"plugin": LSP_DEESS, "params": {"threshold_db": -26, "ratio": 4},
                   "alt": [{"plugin": "builtin:PeakFilter", "params": {"cutoff_frequency_hz": 6500, "gain_db": -3,
                                                                       "q": 2.0}}]},
                  {"plugin": LSP_LIMIT, "params": {"threshold_db": -1.0},
                   "alt": [{"plugin": "builtin:Limiter", "params": {"threshold_db": -1.0}}]}],
    },
}

# --------------------------------------------------------------------------- инструменты: патчи

_SURGE_BASE = {"a_osc_1_type": "Classic", "a_volume": -4.0}
# Что имеет смысл двигать во времени (автоматизация «Музыки» показывает эти ручки первыми).
SURGE_AUTOMATABLE = ["a_filter_1_cutoff", "a_filter_1_resonance", "a_volume", "a_waveshaper_drive", "a_osc_1_shape",
                     "a_amp_eg_release"]
DEXED_AUTOMATABLE = ["cutoff", "resonance", "output"]


def _dx7_op(i: int, ratio: int, detune: int, rates: tuple, levels: tuple, out: int, vel: int, rs: int = 3) -> dict:
    """Оператор DX7 для Dexed: частота (coarse), расстройка, огибающая (4 скорости, 4 уровня), выход, чувствительность
    к силе нажатия, масштабирование скорости по клавиатуре."""
    params: dict = {f"op{i}_frequency_coarse": ratio, f"op{i}_frequency_fine": 0, f"op{i}_detune": detune,
                    f"op{i}_output_level": out, f"op{i}_key_velocity": vel, f"op{i}_rate_scaling": rs,
                    f"op{i}_mode": False, f"op{i}_switch": True, f"op{i}_l_scale_depth": 0, f"op{i}_r_scale_depth": 0}
    for k in range(4):
        params[f"op{i}_eg_rate{k + 1}"] = rates[k]
        params[f"op{i}_eg_level{k + 1}"] = levels[k]
    return params


# Заводской голос DX7 ROM1A №11 «E.PIANO 1», собранный ручками Dexed: в картридже Dexed 1.1.1 его нет (там 32 голоса
# «Say Again.», «LAURIE»…). Алгоритм 5 — три пары модулятор→несущая; OP2 на 14:1 даёт «колокольчик» удара.
DEXED_EPIANO1: dict = {
    "algorithm": 5, "feedback": 6, "lfo_rate": 34, "lfo_delay": 33, "lfo_pm_depth": 0, "lfo_amp_depth": 0,
    "lfo_waveform": "SINE", "pitch_mod_sens": 3, "transpose": 0, "cutoff": 1.0, "resonance": 0.0, "output": 1.0,
    **{f"pitch_eg_rate{k}": 99 for k in range(1, 5)}, **{f"pitch_eg_level{k}": 50 for k in range(1, 5)},
    **_dx7_op(1, 1, 3, (96, 25, 25, 67), (99, 75, 0, 0), 99, 2),
    **_dx7_op(2, 14, 0, (95, 50, 35, 78), (99, 75, 0, 0), 58, 7),
    **_dx7_op(3, 1, 0, (95, 20, 20, 50), (99, 95, 0, 0), 99, 2),
    **_dx7_op(4, 1, 0, (95, 29, 20, 50), (99, 95, 0, 0), 89, 6),
    **_dx7_op(5, 1, -7, (95, 20, 20, 50), (99, 95, 0, 0), 99, 0),
    **_dx7_op(6, 1, 7, (95, 29, 20, 50), (99, 95, 0, 0), 79, 6),
}

# Голос картриджа Dexed для «FM-синта» — по имени программы (ручка program), а не первый в картридже («Say Again.»
# глухой и короткий): «FLEXI 4» — быстрая атака, звонкий FM-тембр, затухание за ~2 с (замер 32 голосов картриджа).
DEXED_FM_PROGRAM = "FLEXI 4"

INSTRUMENT_PRESETS: dict[str, dict] = {
    "surge-bass": {
        "label": "🎸 Бас (Surge XT)", "plugin": SURGE, "range": [36, 60], "default_root": 36,
        "description": "плотный бас: пила + саб, фильтр 24 дБ с огибающей",
        # Ноты 36…48 уже басовый регистр: без сдвига октавы и с умеренным сабом — иначе гул ниже 40 Гц.
        "params": {**_SURGE_BASE, "a_play_mode": "Mono", "a_osc_1_octave": 0, "a_osc_1_sub_mix": 22,
                   "a_filter_1_type": "LP 24 dB", "a_filter_1_cutoff": 720, "a_filter_1_resonance": 18,
                   "a_filter_1_feg_mod_amount": 30, "a_filter_eg_attack": 0, "a_filter_eg_decay": 140,
                   "a_filter_eg_sustain": 20, "a_amp_eg_attack": 1, "a_amp_eg_decay": 250, "a_amp_eg_sustain": 70,
                   "a_amp_eg_release": 40},
        "post": [{"plugin": "builtin:HighpassFilter", "params": {"cutoff_frequency_hz": 35}},
                 {"plugin": "builtin:Compressor", "params": {"threshold_db": -16, "ratio": 3, "attack_ms": 8,
                                                              "release_ms": 120}}],
    },
    "surge-808": {
        "label": "🔊 808-бас (Surge XT)", "plugin": SURGE, "range": [28, 52], "default_root": 33, "tail": 1.2,
        "description": "длинный гудящий бас 808: треугольник + саб, мягкий перегруз, фильтр — под автоматизацию",
        "params": {**_SURGE_BASE, "a_play_mode": "Mono", "a_portamento": 25, "a_osc_1_shape": -100,
                   "a_osc_1_sub_mix": 45, "a_filter_configuration": "Serial 1", "a_filter_1_type": "LP 24 dB",
                   "a_filter_1_cutoff": 900, "a_filter_1_resonance": 12, "a_waveshaper_type": "Soft",
                   "a_waveshaper_drive": 9, "a_amp_eg_attack": 0, "a_amp_eg_decay": 1600, "a_amp_eg_sustain": 35,
                   "a_amp_eg_release": 220, "a_volume": -8.0},
        "post": [{"plugin": "builtin:HighpassFilter", "params": {"cutoff_frequency_hz": 28}},
                 {"plugin": "builtin:Compressor", "params": {"threshold_db": -14, "ratio": 3, "attack_ms": 5,
                                                              "release_ms": 160}}],
    },
    "surge-pad": {
        "label": "☁ Пэд (Surge XT)", "plugin": SURGE, "range": [48, 84], "default_root": 60, "tail": 2.0,
        "description": "мягкий широкий пэд: 5 голосов унисона, медленная атака, зал",
        "params": {**_SURGE_BASE, "a_osc_1_unison_voices": "5 voices", "a_osc_1_unison_detune": 18,
                   "a_filter_1_type": "LP 12 dB", "a_filter_1_cutoff": 1800, "a_filter_1_resonance": 10,
                   "a_amp_eg_attack": 600, "a_amp_eg_decay": 1000, "a_amp_eg_sustain": 85,
                   "a_amp_eg_release": 1200, "a_volume": -8.0},
        "post": [{"plugin": HALL, "params": {"dry_level": 70, "late_level": 40, "size_m": 36, "decay_s": 3.5},
                  "alt": [{"plugin": "builtin:Reverb", "params": {"room_size": 0.9, "wet_level": 0.4}}]}],
    },
    "surge-lead": {
        "label": "🎹 Лид (Surge XT)", "plugin": SURGE, "range": [60, 84], "default_root": 60, "tail": 0.8,
        "description": "монофонический лид с глайдом и эхом",
        "params": {**_SURGE_BASE, "a_play_mode": "Mono", "a_osc_1_unison_voices": "3 voices",
                   "a_osc_1_unison_detune": 12, "a_filter_1_type": "LP 24 dB", "a_filter_1_cutoff": 3500,
                   "a_filter_1_resonance": 30, "a_portamento": 40, "a_amp_eg_attack": 5, "a_amp_eg_decay": 400,
                   "a_amp_eg_sustain": 90, "a_amp_eg_release": 150, "a_volume": -8.0},
        "post": [{"plugin": "builtin:Delay", "params": {"delay_seconds": 0.25, "feedback": 0.25, "mix": 0.2}}],
    },
    "surge-pluck": {
        "label": "🪕 Пилк (Surge XT)", "plugin": SURGE, "range": [55, 84], "default_root": 60, "tail": 1.0,
        "description": "короткий щипок: фильтр закрывается за 180 мс, комната",
        "params": {**_SURGE_BASE, "a_filter_1_type": "LP 24 dB", "a_filter_1_cutoff": 600,
                   "a_filter_1_resonance": 30, "a_filter_1_feg_mod_amount": 36, "a_filter_eg_attack": 0,
                   "a_filter_eg_decay": 180, "a_filter_eg_sustain": 0, "a_amp_eg_attack": 0, "a_amp_eg_decay": 350,
                   "a_amp_eg_sustain": 0, "a_amp_eg_release": 200},
        "post": [{"plugin": ROOM, "params": {"dry_level": 85, "late_level": 20, "decay_s": 0.8},
                  "alt": [{"plugin": "builtin:Reverb", "params": {"room_size": 0.4, "wet_level": 0.2}}]}],
    },
    "surge-keys": {
        "label": "🎹 Клавиши (Surge XT)", "plugin": SURGE, "range": [48, 84], "default_root": 60, "tail": 1.2,
        "description": "мягкие клавиши: синус + тихая пила октавой выше, затухание, комната",
        "params": {**_SURGE_BASE, "a_osc_1_type": "Sine", "a_osc_2_type": "Classic", "a_osc_2_mute": False,
                   "a_osc_2_octave": 1, "a_osc_2_volume": -14, "a_filter_1_type": "LP 12 dB",
                   "a_filter_1_cutoff": 2600, "a_filter_1_resonance": 5, "a_filter_1_keytrack": 50,
                   "a_amp_eg_attack": 2, "a_amp_eg_decay": 900, "a_amp_eg_sustain": 35, "a_amp_eg_release": 300,
                   "a_volume": -6.0},
        "post": [{"plugin": ROOM, "params": {"dry_level": 85, "late_level": 18, "decay_s": 0.9},
                  "alt": [{"plugin": "builtin:Reverb", "params": {"room_size": 0.4, "wet_level": 0.18}}]}],
    },
    "surge-organ": {
        "label": "⛪ Орган (Surge XT)", "plugin": SURGE, "range": [48, 84], "default_root": 60, "tail": 0.6,
        "description": "орган из трёх синусов (8′, 4′, 2⅔′) без затухания, хорус как у вращающегося динамика",
        "params": {**_SURGE_BASE, "a_osc_1_type": "Sine", "a_osc_2_type": "Sine", "a_osc_2_mute": False,
                   "a_osc_2_octave": 1, "a_osc_2_volume": -5, "a_osc_3_type": "Sine", "a_osc_3_mute": False,
                   "a_osc_3_octave": 1, "a_osc_3_pitch": 7, "a_osc_3_volume": -10, "a_amp_eg_attack": 6,
                   "a_amp_eg_decay": 200, "a_amp_eg_sustain": 100, "a_amp_eg_release": 70, "a_volume": -9.0},
        "post": [{"plugin": "builtin:Chorus", "params": {"rate_hz": 5.5, "depth": 0.3, "centre_delay_ms": 4,
                                                          "feedback": 0.0, "mix": 0.45}},
                 {"plugin": ROOM, "params": {"dry_level": 85, "late_level": 22, "decay_s": 1.0},
                  "alt": [{"plugin": "builtin:Reverb", "params": {"room_size": 0.45, "wet_level": 0.2}}]}],
    },
    "surge-arp": {
        "label": "🔁 Арпеджио (Surge XT)", "plugin": SURGE, "range": [48, 84], "default_root": 60, "tail": 1.0,
        "description": "держите аккорд — звучит арпеджио шестнадцатыми вверх на две октавы (щипок + эхо)",
        "arp": {"rate": 0.25, "mode": "up", "octaves": 2, "gate": 0.7},
        "params": {**_SURGE_BASE, "a_osc_1_shape": 40, "a_filter_1_type": "LP 24 dB", "a_filter_1_cutoff": 900,
                   "a_filter_1_resonance": 25, "a_filter_1_feg_mod_amount": 30, "a_filter_eg_attack": 0,
                   "a_filter_eg_decay": 140, "a_filter_eg_sustain": 0, "a_amp_eg_attack": 0, "a_amp_eg_decay": 220,
                   "a_amp_eg_sustain": 0, "a_amp_eg_release": 120, "a_volume": -6.0},
        "post": [{"plugin": "builtin:Delay", "params": {"delay_seconds": 0.375, "feedback": 0.3, "mix": 0.22}}],
    },
    "dexed-epiano": {
        "label": "🎹 Электропиано (Dexed, DX7 E.PIANO 1)", "plugin": DEXED, "range": [40, 88], "default_root": 60,
        "tail": 1.5, "automatable": DEXED_AUTOMATABLE,
        "description": "классическое электропиано DX7 (E.PIANO 1, ROM1A №11) с лёгким хорусом",
        "params": DEXED_EPIANO1,
        "post": [{"plugin": "builtin:Chorus", "params": {"rate_hz": 0.8, "depth": 0.15, "centre_delay_ms": 7,
                                                          "feedback": 0.0, "mix": 0.3}}],
    },
    "dexed-fm": {
        "label": "🔔 FM-синт (Dexed)", "plugin": DEXED, "range": [48, 84], "default_root": 60, "tail": 1.5,
        "automatable": DEXED_AUTOMATABLE,
        "description": f"звонкий FM-щипок картриджа Dexed «{DEXED_FM_PROGRAM}»",
        "params": {"program": DEXED_FM_PROGRAM},
    },
    "drums": {
        "label": "🥁 Барабаны (синтез или свои сэмплы)", "plugin": "builtin:Drums", "range": [35, 81],
        "default_root": 36, "drums": True, "tail": 0.5, "params": {},
        "description": "драм-машина 808 синтезом; у каждой строки можно поставить свой звук из паков",
    },
}

# Барабаны: строки сетки — номера нот General MIDI.
DRUM_ROWS = [(36, "Бочка"), (38, "Малый"), (39, "Хлопок"), (42, "Хэт закр."), (46, "Хэт откр.")]
# Синтез драм-машины есть на этих нотах; остальные строки (35…81) звучат только своим сэмплом.
DRUM_SYNTH = {35, 36, 38, 39, 40, 42, 44, 46}


def public_presets() -> dict:
    """Пресеты для списка в редакторе и для агента — без внутренних шагов-замен."""
    return {
        "voice": [{"id": k, "label": v["label"], "description": v["description"],
                   "plugins": sorted({s["plugin"] for s in v["chain"]})} for k, v in VOICE_PRESETS.items()],
        "instrument": [{"id": k, "label": v["label"], "plugin": v["plugin"], "range": v["range"],
                        "default_root": v["default_root"], "drums": bool(v.get("drums")),
                        "description": v.get("description", ""), "arp": bool(v.get("arp")),
                        "automatable": list(v.get("automatable")
                                            or (SURGE_AUTOMATABLE if v["plugin"] == SURGE else []))}
                       for k, v in INSTRUMENT_PRESETS.items()],
        "drum_rows": [{"pitch": p, "label": label} for p, label in DRUM_ROWS],
    }
