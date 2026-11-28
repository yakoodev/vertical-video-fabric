"""Мем «работёнка» — план в план по ролику-пародии (Smiling Friends, русский дубляж, 25.6 с): офисная кухня, за столом
Клод (слева) и Кодекс-облако (справа), между ними из-под стола медленно вылезает ЮЗЕР — макушка, лоб, глаза — и
зависает слишком близко: «Привет, мальчики. Угадайте, что? …У вас появилась работёнка». Сверху подпись, как в
оригинале: «Я, когда придумал очередную идею для проекта:». Звук — дорожка оригинала без изменений.

Здесь — разметка оригинала (реплики, кто говорит, движение юзера), декорации, свет и окружение; хореография,
камера и запуск — tools/meme3d_rabotenka_anim.py; раскладка кадра 9:16, подпись, выпуск и листы —
tools/meme3d_rabotenka_mix.py.

Разметка: оригинал D:/vvf-offload/memes/rabotenka/work/ref/ref.mp4 (720×1280, 24 к/с; картинка — полоса 720×456 на
y 437 в чёрном кадре, подпись над ней). Слова — faster-whisper large-v3-turbo со словами (work/ref/ref.words.json).
Кто говорит — по кадрам лица юзера (лист 5 к/с work/ref/face5.jpg): его рот открыт на «Привет, мальчики», «Угадайте,
что?», «У вас появилась работёнка», «Круто», «Я… вышлю вам данные»; остальное — Клод и Кодекс (лица в оригинале
закрыты логотипами; звонкое «Здрасте», «Ага», «Класс», «Спасибо» — Кодекс). Камера в оригинале неподвижна, склеек нет.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

REF = Path(r"D:\vvf-offload\memes\rabotenka\work\ref\ref.mp4")
DURATION = 25.583  # видео оригинала (звук 25.63 — обрезается до кадра)
CAPTION = "Я, когда придумал\nочередную идею\nдля проекта:"

# --------------------------------------------------------------------------- реплики
# (кто, текст, начало, конец): C — Клод, X — Кодекс, U — юзер. Время — Whisper по словам, края — по огибающей звука
# (уточняются в anim.voices). «Ничего не буду заказ…» Клод говорит, отмахиваясь ручкой (в оригинале — жест рукой).
LINES = [
    ("C", "Ничего не буду заказывать…", 0.00, 1.50),
    ("X", "Здрасте.", 1.50, 2.50),
    ("U", "Привет, мальчики.", 3.00, 4.14),
    ("U", "Угадайте, что?", 4.48, 5.40),
    ("C", "Что?", 6.18, 6.86),
    ("U", "У вас появилась работёнка.", 7.34, 9.28),
    ("C", "Ладно.", 9.98, 10.34),
    ("C", "Мы займёмся ей, да, без проблем.", 10.82, 12.86),
    ("X", "Ага.", 13.02, 13.46),
    ("U", "Круто.", 15.78, 16.76),
    ("U", "Я…", 17.30, 18.22),
    ("U", "вышлю вам данные.", 18.22, 20.36),
    ("X", "Класс.", 21.40, 22.18),
    ("X", "Спасибо.", 22.66, 23.28),
]
# Зубы во рту юзера — как в оригинале на «мальчики» и в конце «данные».
TEETH = [(3.95, 4.15), (19.95, 20.4)]

# Юзер (по кадрам лица оригинала, 5 к/с): с 0 над краем стола кончики волос, 0.8 — макушка, 1.2 — лоб, 2.4 — глаза, 2.9 — весь (рот над
# краем стола); 14.0–15.8 глаза закрыты (доволен); 20.0–20.4 глаза-кружки; с 23.4 медленно уходит вниз, к 25.4 —
# только волосы.
RISE_DONE = 2.9
CLOSED = (14.0, 15.8)
WIDE = (19.95, 20.5)
SINK_START, SINK_END = 23.35, 25.45


def lines(who: str | None = None) -> list[dict]:
    return [{"who": w, "text": tx, "t0": a, "t1": b} for w, tx, a, b in LINES if who is None or w == who]


# --------------------------------------------------------------------------- раскладка (м)
T = 0.75  # столешница
TABLE_Z, TABLE_D = 0.13, 0.98  # центр и глубина стола (передний край z = 0.62 — близко к камере: внизу кадра узкой полосой)
FRONT = TABLE_Z + TABLE_D / 2
W_CLAUDE, W_KODEX, W_USER = 0.62, 0.55, 0.3
CLAUDE = [-0.56, 0.617, -0.18]
CLAUDE_YAW = 9
KODEX = [0.57, 0.644, -0.18]
KODEX_YAW = -10
USER = [0.0, 0.0, 0.37]
USER_RISE_HAIR, USER_RISE_UP = 0.255, 0.54  # кончики волос над столом / весь (подбородок у края)
WALL_Z = -0.78


def set_objects() -> list[dict]:
    """Кухня по кадру оригинала: кирпич, слева пурпурный косяк, пробковая доска со стикерами, микроволновка на
    столешнице за Клодом, навесные шкафчики по центру, держатель полотенец справа, стол переднего плана."""
    z = WALL_Z
    return [
        {"id": "wall", "primitive": "brick_wall", "params": {"size": [3.2, 2.4], "color": "#9c7a74", "mortar": "#6f5352", "brick": [0.2, 0.068]},
         "position": [0, 0, z - 0.02]},
        {"id": "door_jamb", "primitive": "rounded_box", "params": {"size": [0.09, 2.2, 0.06], "color": "#6a3652", "radius": 0.01},
         "position": [-0.98, 0, z + 0.03]},
        {"id": "door", "primitive": "box", "params": {"size": [0.5, 2.2, 0.02], "color": "#4d2a40"}, "position": [-1.28, 0, z + 0.0]},
        {"id": "board", "primitive": "cork_board", "params": {"size": [0.62, 0.44]}, "position": [-0.6, 1.2, z + 0.02]},
        {"id": "counter", "primitive": "rounded_box", "params": {"size": [1.5, 0.94, 0.42], "color": "#d9c4a4", "radius": 0.01},
         "position": [-0.1, 0, z + 0.23]},
        {"id": "counter_top", "primitive": "rounded_box", "params": {"size": [1.54, 0.03, 0.46], "color": "#ece3d2", "radius": 0.008},
         "position": [-0.1, 0.94, z + 0.24]},
        {"id": "microwave", "primitive": "microwave", "params": {"size": [0.46, 0.27, 0.34]}, "position": [-0.36, 0.97, z + 0.22]},
        {"id": "cabinets", "primitive": "wall_cabinet", "params": {"size": [0.66, 0.34, 0.3], "doors": 2, "color": "#cfae84"},
         "position": [0.06, 1.38, z + 0.15]},
        {"id": "towels", "primitive": "paper_towel", "params": {"width": 0.44, "radius": 0.07, "sheet": 0.16}, "position": [0.7, 1.55, z]},
        {"id": "table", "primitive": "kitchen_table", "params": {"size": [2.6, TABLE_D], "thick": 0.05, "color": "#c8ebe9", "edge": "#e8fbfa"},
         "position": [0, T, TABLE_Z]},
        # Сиденья за столом (видны краем за героями).
        {"id": "stool_l", "primitive": "rounded_box", "params": {"size": [0.42, 0.06, 0.36], "color": "#8a5a44", "radius": 0.02},
         "position": [CLAUDE[0], 0.52, CLAUDE[2] - 0.05]},
        {"id": "stool_r", "primitive": "rounded_box", "params": {"size": [0.4, 0.06, 0.34], "color": "#8a5a44", "radius": 0.02},
         "position": [KODEX[0], 0.52, KODEX[2] - 0.05]},
    ]


def lights() -> list[dict]:
    """Ровный «мультяшный» свет: светлый купол + мягкий ключ спереди-справа сверху (тени короткие), тёплый контр."""
    return [
        {"type": "hemisphere", "color": "#fff6ea", "ground": "#8c7a86", "intensity": 1.55},
        {"type": "directional", "color": "#fff1de", "intensity": 1.7, "position": [1.6, 2.6, 2.4], "target": [0, 0.8, -0.2], "castShadow": True,
         "shadow": {"size": 2048, "extent": 2.2, "bias": -0.0004, "normalBias": 0.02}},
        {"type": "point", "color": "#ffd9b8", "intensity": 0.7, "distance": 3, "decay": 2, "position": [-1.0, 1.6, 0.2]},
    ]


def environment() -> dict:
    return {
        "background": "#2a2230", "fog": False, "exposure": 1.0, "envIntensity": 0.0, "toneMapping": "neutral",
        "toon": {"preset": "ink", "outline": {"width": 4.0, "ref": 1.9}, "spec": False},
        "post": {"ao": 0, "bloom": {"strength": 0.1, "radius": 0.3, "threshold": 1.1}, "vignette": 0.12, "grain": 0.02, "ca": 0.0, "dof": True,
                 "grade": {"saturation": 1.08, "contrast": 1.03}},
    }
