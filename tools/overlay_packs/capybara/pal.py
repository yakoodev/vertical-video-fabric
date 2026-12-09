"""Palettes. Art is stored as INDICES into these names, so a recolour is just
another dict with the same 12 keys (same ramp positions, other hues).

Index order matters only for to_rgba(); art code uses the names via `C`.
"""

NAMES = [
    "ink",      # 1  outline, darkest
    "bark",     # 2  dark brown
    "cocoa",    # 3  fur shadow / wood
    "caramel",  # 4  fur base
    "rust",     # 5  leaves, scarf
    "pumpkin",  # 6  tangerine, leaves
    "ochre",    # 7  highlights, sky
    "cream",    # 8  lightest
    "stone",    # 9  warm grey dark
    "taupe",    # 10 warm grey light
    "deep",     # 11 cold accent dark (water)
    "cool",     # 12 cold accent light (water)
]

C = {n: i + 1 for i, n in enumerate(NAMES)}  # name -> palette index


def _hex(h):
    h = h.lstrip('#')
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


# Base theme: autumn capybara.
AUTUMN = {
    "ink": "#24150f",
    "bark": "#4b2a1d",
    "cocoa": "#7c4a30",
    "caramel": "#b47a4c",
    "rust": "#9a3b22",
    "pumpkin": "#de7a2e",
    "ochre": "#ecb34c",
    "cream": "#f7e7c4",
    "stone": "#5f4d48",
    "taupe": "#a8968a",
    "deep": "#2c5a64",
    "cool": "#5e9c9a",
}

# Recolours: same roles, other moods. Fur stays a believable capybara brown
# in every variant except where the mood calls for it — only environment
# roles (leaves / sky / water / accents) shift.
WINTER = {  # snowy onsen, berries
    "ink": "#1a1620",
    "bark": "#3b2c33",
    "cocoa": "#6e4c45",
    "caramel": "#a98066",
    "rust": "#8e2f3c",
    "pumpkin": "#c9545a",
    "ochre": "#e8c9a0",
    "cream": "#f3f1ec",
    "stone": "#4c5266",
    "taupe": "#9aa3b5",
    "deep": "#2d4a74",
    "cool": "#6f9cc9",
}

MATCHA = {  # spring tea, green + pink accent
    "ink": "#1c1b14",
    "bark": "#3e3222",
    "cocoa": "#6d5236",
    "caramel": "#a98559",
    "rust": "#5d7a3a",
    "pumpkin": "#8fae4c",
    "ochre": "#d3d585",
    "cream": "#f4f1d8",
    "stone": "#55503e",
    "taupe": "#a39e84",
    "deep": "#a04a63",
    "cool": "#e08ea0",
}

NIGHT = {  # lantern night, indigo + amber
    "ink": "#120f1c",
    "bark": "#2c2340",
    "cocoa": "#5b4250",
    "caramel": "#94705e",
    "rust": "#7e3b55",
    "pumpkin": "#d0773e",
    "ochre": "#f0b552",
    "cream": "#f8e6bd",
    "stone": "#3b3a5c",
    "taupe": "#77779c",
    "deep": "#1f3a5a",
    "cool": "#4b7fa3",
}

THEMES = {"autumn": AUTUMN, "winter": WINTER, "matcha": MATCHA, "night": NIGHT}

# Sky layout per theme: which palette roles the sky bands use. 'day' = light
# cream/ochre sunset; 'night' = dark sky (bark -> stone), moon and a few stars.
SKY_LAYOUT = {"night": "night"}


def palette(theme="autumn"):
    t = THEMES[theme] if isinstance(theme, str) else theme
    return [_hex(t[n]) for n in NAMES]
