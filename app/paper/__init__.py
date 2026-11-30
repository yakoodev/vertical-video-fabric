"""Бумажный генератор ассетов: вырезки, рваная бумага, фактуры, лента, штамп, растр, старое фото, газета, шаги.

Свой код по идеям claude-drawing-skill (MIT) и vox-explainer-skill (MIT) — docs/NOTICE-motion.md. Только numpy +
Pillow, без моделей и сети, на CPU; одинаковый ``seed`` — одинаковый пиксель. Ассет рисуется один раз в PNG с альфой
(или APNG «рисуется по шагам») и дальше живёт обычным файлом «Файлов для монтажа» в слоях движка (``image``).

* ``make(kind, params, source, mask)`` — один вход (app/paper/make.py), его зовёт инструмент ``make_paper_asset``;
* ``cutout`` / ``drop_shadow`` / ``shape_mask`` / ``text_mask`` — вырезка с белой каймой, тенью и резом ножницами;
* ``paper`` / ``torn_piece`` / ``torn_mask`` — бумага (cream, kraft, newsprint) и рваный край с каймой волокон;
* ``tape`` / ``stamp`` / ``halftone`` / ``old_photo`` / ``newspaper`` — детали коллажа;
* ``stages`` / ``reveal_masks`` / ``assemble`` / ``save_apng`` — «рисуется по шагам» и сборка коллажа;
* ``PRESETS`` / ``suggest`` — пресеты с граблями «проблема → исправление» и маршрутизатор «тема → пресет».
"""

from app.paper.scissors import cutout, drop_shadow, shadow_alpha, shape_mask, text_mask
from app.paper.make import KINDS, PaperError, make
from app.paper.pieces import halftone, newspaper, old_photo, stamp, tape
from app.paper.presets import PRESETS, get_preset, routes_table, suggest
from app.paper.steps import assemble, reveal_masks, save_apng, stages
from app.paper.textures import PAPERS, paper, torn_mask, torn_piece

__all__ = [
    "KINDS", "PAPERS", "PRESETS", "PaperError", "assemble", "cutout", "drop_shadow", "get_preset", "halftone", "make",
    "newspaper", "old_photo", "paper", "reveal_masks", "routes_table", "save_apng", "shadow_alpha", "shape_mask",
    "stamp", "stages", "suggest", "tape", "text_mask", "torn_mask", "torn_piece",
]
