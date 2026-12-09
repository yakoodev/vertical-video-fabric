"""Colour slots. Every piece of the pack references a slot, never a raw hex -> recolouring = swap one dict.

Slots (5 base papers + 2 tonal sheets of the same hue):
  deep    - dark pond water, ink (pupils, mouth, rod)
  water   - lighter sheet of `deep` (ripple strips)
  moss    - the frog
  moss_dk - darker sheet of `moss` (spots, near reeds)
  sage    - lily pads, far bank, labels
  cream   - paper / sky / letters / belly
  accent  - the ONE warm colour: lily flower, scarf, tongue
"""
from paper import hexc

PALETTES = {
    "pond": dict(deep="#1c302b", water="#284640", moss="#62803c", moss_dk="#465f2c",
                 sage="#a9b98f", cream="#efe5cc", accent="#e2775a"),
    # --- recolours from the same source (no redraw needed)
    "dusk": dict(deep="#231f33", water="#332c48", moss="#7d6aa3", moss_dk="#5b4c7d",
                 sage="#b3a7c9", cream="#f1e8dc", accent="#f0a34a"),
    "autumn": dict(deep="#2a2320", water="#3b312b", moss="#b5652f", moss_dk="#8a4a22",
                   sage="#d1a96a", cream="#f2e7d2", accent="#3f7f73"),
    "mint": dict(deep="#14353a", water="#1f4a50", moss="#4f9b86", moss_dk="#367664",
                 sage="#a8d0c0", cream="#f3efe2", accent="#f08a8a"),
}


def palette(name="pond"):
    return {k: hexc(v) for k, v in PALETTES[name].items()}
