"""Окружение пилота «Прыг-скок» v3 (PS1-хоррор, конец 90-х): двор панелек, кабинет в отделении, изба в бору.

    python tools/psx_env/abaddon_env.py [--tex DIR]   — текстуры (textures.py) → GLB в node/scene3d/assets/abaddon_env/

Всё своё (геометрия и роспись кодом), CC0. Координаты совпадают с планами пилота (build.py): качели (−2.6, −1.2),
горка (−4.4, −0.7), песочница (2.8, −2.2), фонарь (3.8, 1.2), дома по x = ±11 и z = −16; кабинет 3.6 × 4 × 2.8,
окно в задней стене (x 0.35..1.45, y 1.0..2.2); изба в (0, −3.5).
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from geom import Mat, Part  # noqa: E402
import textures  # noqa: E402

REPO = HERE.parents[1]
OUT = REPO / "node" / "scene3d" / "assets" / "abaddon_env"
TEX = Path(r"D:\vvf-offload\abaddon\env\tex")


def M(name, tex=None, **kw):
    return Mat(name, tex or name, **kw)


# --------------------------------------------------------------------------- материалы
ASPH = M("asphalt")
GROUND = M("ground")
CONC = M("concrete")
PANEL = M("panel")
PBASE = M("panel_base")
WIN = M("win_lit", emissive="win_lit", strength=1.6)
BALC = M("balcony")
DOOR = M("door_metal")
RED, BLUE, YEL, GRN, DARK = M("metal_red"), M("metal_blue"), M("metal_yellow"), M("metal_green"), M("metal_dark")
CHAIN = M("chain")
WPAINT = M("wood_paint")
WOLD = M("wood_old")
STEEL = M("slide_steel")
SAND = M("sand")
BARK = M("bark")
POLE = M("lamp_pole")
BULB = M("glass_lit", emissive="glass_lit", strength=3.0)
PUDDLE = M("puddle", emissive="puddle", strength=0.25)
TRASH = M("trash")

# --------------------------------------------------------------------------- двор
LAMPS = [  # (основание столба x, z, голова x, z, высота) — свет ставит сцена
    (3.8, 1.2, 3.4, 1.2, 4.2),
    (-6.2, -7.5, -5.8, -7.5, 4.2),
    (6.5, 6.5, 6.1, 6.5, 4.2),
]
ENTRANCES = [  # (дом, центр по фасаду, фасад) — подъезд с козырьком и лампой
    ("B", -5.0), ("B", 6.0), ("L", -2.5), ("R", -6.5),
]
SWING_PIVOT = (-2.6, 2.28, -1.2)  # левее, чем в v2: рама не закрывает «Его» в планах прыжков
FLOOR_H = 2.8
FLOORS = 9


def facade(part: Part, x0, x1, face_z, depth, seed, side="B"):
    """Девятиэтажка вдоль x (лицо в +z при side B). Для L/R дом строится так же и поворачивается при сборке."""
    W = x1 - x0
    H = FLOORS * FLOOR_H + 0.6
    cx = (x0 + x1) / 2
    cz = face_z - depth / 2
    # тело: фасад с окнами (тайл 6 × 5.6 м), цоколь отдельной полосой
    part.box(PANEL, [cx, H / 2 + 0.8, cz], [W, H, depth], tile=(6.0, 5.6), faces="xXzZ")
    part.box(PBASE, [cx, 0.4, cz + 0.02], [W + 0.04, 0.8, depth + 0.04], tile=(6.0, 1.2), faces="xXzZ")
    # парапет крыши
    part.box(CONC, [cx, H + 0.8 + 0.2, face_z - 0.15], [W, 0.4, 0.3], tile=(2, 2))
    rs = np.random.default_rng(seed)
    bays = int(W // 3)
    ent = [c for (s, c) in ENTRANCES if s == side]
    # окна: центр окна в пролёте 3 м — x0 + 1.5 + 3k (текстура: окно на 32..96 из 128 px панели 3 м); этаж: окно 0.7..2.15 м
    for b in range(bays):
        wx = x0 + 1.5 + 3 * b
        near_ent = any(abs(wx - e) < 1.6 for e in ent)
        for f in range(FLOORS):
            wy0 = 0.8 + f * FLOOR_H + FLOOR_H * (30 / 128) * 0.0
            # балконы — через пролёт, со 2-го этажа
            if (b % 2 == 1) and f >= 1 and not near_ent:
                by = 0.8 + f * FLOOR_H
                part.box(CONC, [wx, by, face_z + 0.55], [2.9, 0.14, 1.1], tile=(2, 2))
                part.box(BALC, [wx, by + 0.55, face_z + 1.08], [2.9, 1.0, 0.05], faces="zZ", mats={"+z": BALC, "-z": BALC})
                part.box(BALC, [wx - 1.43, by + 0.55, face_z + 0.55], [0.04, 1.0, 1.1], faces="xX",
                         mats={"+x": BALC, "-x": BALC})
                part.box(BALC, [wx + 1.43, by + 0.55, face_z + 0.55], [0.04, 1.0, 1.1], faces="xX",
                         mats={"+x": BALC, "-x": BALC})
                if rs.random() < 0.35:  # застеклённый балкон — разношёрстные рамы
                    part.box(M("window_wood"), [wx, by + 1.55, face_z + 1.08], [2.9, 1.0, 0.04], faces="zZ")
            if near_ent and f == 0:
                continue
            if rs.random() < 0.24:
                # горящее окно: квадрат атласа win_lit (4 варианта), чуть впереди стены; совпадает с окном текстуры
                k = int(rs.integers(0, 4)) if rs.random() > 0.15 else 3
                u0, v0 = (k % 2) * 0.5, (k // 2) * 0.5
                y0 = 0.8 + f * FLOOR_H + 0.62
                part.quad(WIN, [[wx - 0.75, y0, face_z + 0.015], [wx + 0.75, y0, face_z + 0.015],
                                [wx + 0.75, y0 + 1.45, face_z + 0.015], [wx - 0.75, y0 + 1.45, face_z + 0.015]],
                          [(u0, 0.5 - v0), (u0 + 0.5, 0.5 - v0), (u0 + 0.5, 1 - v0), (u0, 1 - v0)])
    # подъезды
    for c in ent:
        entrance(part, c, face_z)


def entrance(part: Part, x, face_z):
    """Подъезд: ступени, козырёк на двух столбиках, металлическая дверь с домофоном, лампа над дверью."""
    z = face_z
    part.box(CONC, [x, 0.08, z + 0.9], [2.4, 0.16, 1.8], tile=(2, 2))
    part.box(CONC, [x, 0.24, z + 0.55], [2.0, 0.16, 1.1], tile=(2, 2))
    part.box(DOOR, [x, 1.25, z + 0.03], [1.1, 2.1, 0.06], mats={"+z": DOOR}, tile=(1, 1))
    part.box(DARK, [x, 2.34, z + 0.05], [1.3, 0.1, 0.1], tile=(1, 1))
    part.box(CONC, [x, 2.75, z + 0.85], [2.6, 0.16, 1.7], tile=(2, 2))  # козырёк
    for sx in (-1.1, 1.1):
        part.cyl(DARK, [x + sx, 0.16, z + 1.6], [x + sx, 2.68, z + 1.6], 0.05, seg=5, tile_u=1, tile_v=1)
    part.box(DARK, [x + 0.75, 2.45, z + 0.12], [0.18, 0.14, 0.18], tile=(0.5, 0.5))
    part.cyl(BULB, [x + 0.75, 2.36, z + 0.12], [x + 0.75, 2.28, z + 0.12], 0.07, 0.05, seg=6)
    # табличка номера подъезда
    part.box(BLUE, [x - 0.85, 2.2, z + 0.02], [0.28, 0.2, 0.03], tile=(0.5, 0.5))


def build_houses():
    p = Part("yard_houses")
    # задний дом: лицо в +z на z = −16
    back = Part("b")
    facade(back, -15, 15, 0.0, 12, 7, "B")
    p.merge(back, offset=(0, 0, -16))
    # левый дом: лицом в +x, на x = −11, вдоль z от −14 до +10 (строим как вдоль x и поворачиваем на +90°)
    left = Part("l")
    facade(left, -12, 12, 0.0, 12, 4, "L")
    p.merge(left, offset=(-11, 0, -2), rot=(0, 90, 0))
    right = Part("r")
    facade(right, -12, 12, 0.0, 12, 9, "R")
    p.merge(right, offset=(11, 0, -2), rot=(0, -90, 0))
    # открытая сторона: ряд гаражей и дальний дом
    for i in range(7):
        gx = -9 + i * 3.1
        p.box(CONC, [gx, 1.2, 13.5], [3.0, 2.4, 6.0], tile=(3, 3))
        p.box(M("metal_dark"), [gx, 1.05, 10.49], [2.4, 2.0, 0.04], faces="zZ", mats={"-z": DARK, "+z": DARK})
        p.box(M("trash", "trash"), [gx + 0.9, 1.05, 10.46], [0.3, 0.2, 0.02], faces="z")
        p.box(WOLD, [gx, 2.45, 13.3], [3.1, 0.1, 6.4], tile=(2, 2))
    far = Part("f")
    facade(far, -18, 18, 0.0, 12, 21, "F")
    p.merge(far, offset=(2, 0, 26), rot=(0, 180, 0))
    return p


def build_ground():
    p = Part("yard_ground")
    p.box(ASPH, [0, -0.05, 0], [70, 0.1, 70], tile=(4, 4), faces="Y")
    # площадка: грунт, бордюр
    x0, x1, z0, z1 = -5.4, 4.8, -5.6, 2.2
    p.box(GROUND, [(x0 + x1) / 2, 0.005, (z0 + z1) / 2], [x1 - x0, 0.01, z1 - z0], tile=(4, 4), faces="Y")
    for (a, b, c, d) in ((x0, z0, x1, z0), (x0, z1, x1, z1), (x0, z0, x0, z1), (x1, z0, x1, z1)):
        L = math.hypot(c - a, d - b)
        if abs(d - b) < 1e-6:
            p.box(CONC, [(a + c) / 2, 0.06, b], [L, 0.14, 0.14], tile=(1.5, 0.5))
        else:
            p.box(CONC, [a, 0.06, (b + d) / 2], [0.14, 0.14, L], tile=(1.5, 0.5))
    # тротуары вдоль домов (бетон плиткой)
    p.box(CONC, [0, 0.02, -14.8], [28, 0.04, 2.4], tile=(1.5, 1.5), faces="YzZ")
    p.box(CONC, [-9.8, 0.02, -2], [2.4, 0.04, 24], tile=(1.5, 1.5), faces="YxX")
    p.box(CONC, [9.8, 0.02, -2], [2.4, 0.04, 24], tile=(1.5, 1.5), faces="YxX")
    # лужи
    for (x, z, w, d) in ((1.2, 0.6, 2.6, 1.6), (-1.6, -3.9, 1.6, 1.1), (3.6, 3.4, 2.2, 1.3), (-6.0, 4.0, 3.0, 1.8),
                         (5.5, -9.5, 2.4, 1.5)):
        p.box(PUDDLE, [x, 0.012, z], [w, 0.004, d], faces="Y")
    return p


def a_frame(p, mat, x, z, half_w=1.0, h=2.35, spread=0.6):
    for sx in (-half_w, half_w):
        for sz in (-spread, spread):
            p.cyl(mat, [x + sx, 0, z + sz], [x + sx, h, z], 0.05, seg=6, tile_u=1, tile_v=1)
    p.cyl(mat, [x - half_w - 0.05, h, z], [x + half_w + 0.05, h, z], 0.06, seg=6, tile_u=1, tile_v=1)
    # распорки
    for sx in (-half_w, half_w):
        p.cyl(DARK, [x + sx, 0.9, z - spread * 0.62], [x + sx, 0.9, z + spread * 0.62], 0.03, seg=4)


def build_play():
    p = Part("yard_play")
    # качели: А-образные рамы
    sx, sy, sz = SWING_PIVOT
    a_frame(p, RED, sx, sz, half_w=1.0, h=2.33, spread=0.62)
    # горка: лестница сзади (z −2.2), площадка 1.2 м, скат вперёд к z ≈ 0.3
    gx, gz = -4.4, -0.7
    for dx in (-0.4, 0.4):
        p.cyl(YEL, [gx + dx, 0, gz - 0.45], [gx + dx, 1.95, gz - 0.45], 0.045, seg=6)
        p.cyl(YEL, [gx + dx, 0, gz + 0.45], [gx + dx, 1.95, gz + 0.45], 0.045, seg=6)
        p.cyl(BLUE, [gx + dx, 1.2, gz - 0.45], [gx + dx, 1.2, gz + 0.45], 0.03, seg=5)
        # перила
        p.cyl(BLUE, [gx + dx, 1.95, gz - 0.45], [gx + dx, 1.95, gz + 0.45], 0.03, seg=5)
    p.box(WOLD, [gx, 1.2, gz], [0.9, 0.06, 0.9], tile=(1, 1))
    # лестница
    for dx in (-0.25, 0.25):
        p.cyl(BLUE, [gx + dx, 0, gz - 1.3], [gx + dx, 1.2, gz - 0.45], 0.035, seg=5)
    for k in range(5):
        t = (k + 1) / 6
        y = 1.2 * t
        zz = gz - 1.3 + 0.85 * t
        p.cyl(DARK, [gx - 0.25, y, zz], [gx + 0.25, y, zz], 0.025, seg=4)
    # скат: наклонная плита + бортики
    L = math.hypot(1.2, 1.9)
    ang = math.degrees(math.atan2(1.2, 1.9))
    cz = gz + 0.45 + 0.95
    p.box(STEEL, [gx, 0.62, cz], [0.6, 0.04, L], rot=(ang, 0, 0), mats={"+y": STEEL})
    for dx in (-0.31, 0.31):
        p.box(RED, [gx + dx, 0.7, cz], [0.04, 0.16, L], rot=(ang, 0, 0), tile=(1, 1))
    p.box(STEEL, [gx, 0.05, gz + 2.55], [0.6, 0.04, 0.4], mats={"+y": STEEL})
    # песочница: рама из досок (одна доска сломана), песок
    bx, bz = 2.8, -2.2
    p.box(SAND, [bx, 0.08, bz], [1.75, 0.16, 1.75], tile=(1.5, 1.5), faces="Y")
    for (cx, cz, w, d, rot) in ((bx, bz - 0.9, 1.9, 0.08, 0), (bx, bz + 0.9, 1.9, 0.08, 0),
                                 (bx - 0.9, bz, 0.08, 1.9, 0), (bx + 0.9, bz + 0.3, 0.08, 1.2, 0)):
        p.box(WPAINT, [cx, 0.17, cz], [w, 0.34, d], tile=(1.2, 0.34 * 4 / 4 * 1.0))
    p.box(WPAINT, [bx + 1.05, 0.12, bz - 0.55], [0.08, 0.22, 0.9], rot=(0, 25, 70), tile=(1.2, 0.34))  # выломанная доска
    # лавочки: бетонные ножки + деревянные рейки + спинка
    for (x, z, yaw) in ((-1.6, 4.4, 3), (2.3, 4.6, -4), (-4.7, -4.4, 90)):
        bench(p, x, z, yaw)
    # оградка площадки: слева и справа сзади (низкая, трубки)
    for (x0, z0, x1, z1) in ((-5.4, -5.6, -5.4, 1.6), (-5.4, -5.6, -1.0, -5.6), (4.8, -5.6, 4.8, -3.2)):
        n = max(1, int(math.hypot(x1 - x0, z1 - z0) / 1.2))
        for k in range(n + 1):
            t = k / n
            x, z = x0 + (x1 - x0) * t, z0 + (z1 - z0) * t
            p.cyl(GRN, [x, 0, z], [x, 0.65, z], 0.03, seg=4)
        for y in (0.3, 0.62):
            p.cyl(GRN, [x0, y, z0], [x1, y, z1], 0.022, seg=4, caps=False)
    # мусорные контейнеры у правого подъезда
    for k in range(2):
        p.box(TRASH, [8.6, 0.55, -8.2 + k * 1.2], [1.0, 1.1, 1.0], tile=None)
    # фонари: бетонный столб, изогнутая консоль, плафон
    for (x, z, hx, hz, h) in LAMPS:
        p.cyl(POLE, [x, 0, z], [x, h, z], 0.11, 0.08, seg=6, tile_u=1, tile_v=2.0)
        p.cyl(DARK, [x, h - 0.05, z], [hx, h + 0.05, hz], 0.035, seg=4)
        p.box(DARK, [hx, h, hz], [0.5, 0.12, 0.26], tile=(0.5, 0.5))
        p.box(BULB, [hx, h - 0.07, hz], [0.38, 0.03, 0.18], faces="y")
    return p


def bench(p, x, z, yaw):
    seat = Part("bench")
    for sx in (-0.65, 0.65):
        seat.box(CONC, [sx, 0.22, 0], [0.12, 0.44, 0.5], tile=(0.5, 0.5))
    for k in range(3):
        seat.box(WPAINT, [0, 0.46, -0.16 + k * 0.16], [1.7, 0.04, 0.12], tile=(1.6, 0.4))
    for k in range(2):
        seat.box(WPAINT, [0, 0.66 + k * 0.17, -0.27], [1.7, 0.12, 0.04], rot=(-12, 0, 0), tile=(1.6, 0.4))
    p.merge(seat, offset=(x, 0, z), rot=(0, yaw, 0))


def build_swing_seat():
    """Подвес качелей: цепи и сиденье, ноль — ось на перекладине (качается ключами поворота по x)."""
    p = Part("yard_swing_seat")
    for sx in (-0.24, 0.24):
        p.box(CHAIN, [sx, -0.85, 0], [0.025, 1.7, 0.025], tile=None)
    p.box(WPAINT, [0, -1.72, 0], [0.6, 0.05, 0.24], tile=(0.6, 0.3))
    p.box(DARK, [0, -1.75, 0], [0.62, 0.03, 0.06], tile=(0.5, 0.5))
    return p


def bare_tree(p, x, z, h, seed):
    rs = np.random.default_rng(seed)

    def branch(p0, d, length, r, depth):
        p1 = p0 + d * length
        p.cyl(BARK, p0, p1, r, r * 0.65, seg=5 if depth < 2 else 4, tile_u=1, tile_v=1.5, caps=depth > 1)
        if depth >= 3 or r < 0.015:
            return
        for _ in range(2 if depth else 3):
            nd = d + rs.normal(0, 0.55, 3)
            nd[1] = abs(nd[1]) * 0.7 + 0.25
            nd /= np.linalg.norm(nd)
            branch(p1 - d * length * rs.random() * 0.3, nd, length * (0.55 + 0.2 * rs.random()), r * 0.6, depth + 1)
    trunk_d = np.array([rs.normal(0, 0.08), 1, rs.normal(0, 0.08)])
    trunk_d /= np.linalg.norm(trunk_d)
    branch(np.array([x, -0.1, z]), trunk_d, h * 0.45, 0.16, 0)


TREES = [(-5.6, 1.5, 7.5, 1), (6.2, -4.5, 8.0, 2), (-3.6, -7.8, 7.0, 3), (5.4, 4.2, 6.5, 4), (-7.4, -3.2, 8.5, 5),
         (-1.5, 7.5, 7.0, 6), (8.0, 1.0, 7.5, 7)]


def build_trees():
    p = Part("yard_trees")
    for (x, z, h, s) in TREES:
        bare_tree(p, x, z, h, s)
    return p


# --------------------------------------------------------------------------- кабинет
WALL = M("office_wall")
LINO = M("lino")
CEIL = M("ceiling")
DESKW = M("desk_wood")
DESKF = M("desk_front")
PAPER = M("paper")
FOLDER = M("folder")
PHONE = M("phone")
CAB = M("cabinet")
MPLAIN = M("metal_plain")
SAFE = M("safe")
CHAIRW = M("chair_wood")
CAL = M("calendar")
POSTER = M("poster")
WWOOD = M("window_wood")
BLINDS = M("blinds")
CURT = M("curtain")
FLUO = M("fluo")
FLUOE = M("fluo_e", emissive="fluo_e", strength=2.5)
RAD = M("radiator")
DPAD = M("door_padded")
CLOCK = M("clock")
TUBE = M("tube_metal")
SHADE = M("lamp_shade")
ROOM = dict(x0=-1.8, x1=1.8, z0=-2.0, z1=2.0, h=2.8)
DESK_TOP = 0.77                 # верх столешницы (стакан ставится сюда; лист на столе — 0.775)
PHONE_X = 0.25
WINDOW = dict(x0=0.35, x1=1.45, y0=1.0, y1=2.2)
DOOR_L = dict(z0=0.45, z1=1.35, h=2.05)


def wall_strip(p, mat, axis_pts, y0, y1, n, u0, u1, tile_u=2.0):
    """Кусок стены: прямоугольник от a до b (по полу), высота y0..y1; UV: u — метры/2, v — доля высоты комнаты."""
    a, b = (np.asarray(v, float) for v in axis_pts)
    H = ROOM["h"]
    pts = [[a[0], y0, a[1]], [b[0], y0, b[1]], [b[0], y1, b[1]], [a[0], y1, a[1]]]
    uv = [(u0 / tile_u, 1 - y0 / H), (u1 / tile_u, 1 - y0 / H), (u1 / tile_u, 1 - y1 / H), (u0 / tile_u, 1 - y1 / H)]
    # v: 0 вверху текстуры (побелка), 1 у пола; geom.write переворачивает v — подаём «снизу вверх»
    uv = [(u, 1 - v) for (u, v) in uv]
    p.quad(mat, pts, uv, np.asarray(n, float))


def build_office():
    p = Part("office_room")
    x0, x1, z0, z1, H = ROOM["x0"], ROOM["x1"], ROOM["z0"], ROOM["z1"], ROOM["h"]
    p.box(LINO, [0, -0.02, 0], [x1 - x0 + 0.4, 0.04, z1 - z0 + 0.4], tile=(2, 2), faces="Y")
    p.box(CEIL, [0, H + 0.02, 0], [x1 - x0 + 0.4, 0.04, z1 - z0 + 0.4], tile=(1.5, 1.5), faces="y")
    # передняя стена (z1), правая (x1), левая (x0) с дверью
    wall_strip(p, WALL, [(x1, z1), (x0, z1)], 0, H, (0, 0, -1), 0, x1 - x0)
    wall_strip(p, WALL, [(x1, z0), (x1, z1)], 0, H, (-1, 0, 0), 0, z1 - z0)
    d = DOOR_L
    wall_strip(p, WALL, [(x0, z1), (x0, d["z1"])], 0, H, (1, 0, 0), 0, z1 - d["z1"])
    wall_strip(p, WALL, [(x0, d["z0"]), (x0, z0)], 0, H, (1, 0, 0), z1 - d["z0"], z1 - z0)
    wall_strip(p, WALL, [(x0, d["z1"]), (x0, d["z0"])], d["h"], H, (1, 0, 0), z1 - d["z1"], z1 - d["z0"])
    # дверь (обитая) и наличник
    p.box(DPAD, [x0 + 0.03, d["h"] / 2, (d["z0"] + d["z1"]) / 2], [0.05, d["h"], d["z1"] - d["z0"]],
          mats={"+x": DPAD}, tile=(1, 1))
    for zz in (d["z0"] - 0.04, d["z1"] + 0.04):
        p.box(WWOOD, [x0 + 0.02, d["h"] / 2, zz], [0.04, d["h"], 0.08], tile=(0.5, 1))
    p.box(WWOOD, [x0 + 0.02, d["h"] + 0.04, (d["z0"] + d["z1"]) / 2], [0.04, 0.08, d["z1"] - d["z0"] + 0.16], tile=(0.5, 1))
    # стол капитана: столешница, тумба с ящиками (к капитану, −z), боковина, царга
    # столешница: правый край — x 0.65 (v3: 0.5, основание лампы висело в воздухе за краем)
    p.box(DESKW, [-0.125, 0.745, -0.9], [1.55, 0.05, 0.72], tile=(0.9, 0.9))
    p.box(DESKW, [0.27, 0.36, -0.9], [0.46, 0.72, 0.68], mats={"-z": DESKF}, tile=(0.9, 0.9))
    p.box(DESKW, [-0.87, 0.36, -0.9], [0.04, 0.72, 0.68], tile=(0.9, 0.9))
    p.box(DESKW, [-0.3, 0.45, -0.58], [1.1, 0.5, 0.03], tile=(0.9, 0.9))  # царга к посетителям
    # на столе: стопка бумаг, папки «Дело», телефон, лампа, пепельница, стакан с ручками
    for k in range(5):
        p.box(PAPER, [-0.62 + k * 0.004, 0.775 + k * 0.006, -1.0 + k * 0.003], [0.21, 0.006, 0.29],
              rot=(0, (k * 7) % 11 - 5, 0), mats={"+y": PAPER}, tile=(0.3, 0.3))
    for k in range(3):
        p.box(FOLDER, [-0.25 + k * 0.02, 0.775 + k * 0.025, -1.05], [0.24, 0.022, 0.32], rot=(0, 8 - k * 9, 0),
              mats={"+y": FOLDER}, tile=(0.3, 0.3))
    p.box(PAPER, [-0.05, 0.773, -0.78], [0.21, 0.004, 0.29], rot=(0, 22, 0), mats={"+y": PAPER}, tile=(0.3, 0.3))
    # телефон: корпус-клин, диск сверху, трубка на рычаге
    IVORY = M("wax")
    px = PHONE_X
    p.box(IVORY, [px, 0.81, -1.05], [0.2, 0.08, 0.2], mats={"+y": PHONE}, tile=(0.4, 0.4))
    p.box(IVORY, [px, 0.87, -1.12], [0.22, 0.045, 0.06], tile=(0.2, 0.2))
    for sx in (-0.1, 0.1):
        p.box(IVORY, [px + sx, 0.875, -1.12], [0.05, 0.06, 0.07], tile=(0.2, 0.2))
    # лампа: основание, штанга, абажур (основание r 0.085 — целиком на столешнице, она теперь до x 0.65)
    p.cyl(SHADE, [0.55, 0.77, -1.1], [0.55, 0.79, -1.1], 0.085, seg=8)
    p.cyl(TUBE, [0.55, 0.79, -1.1], [0.55, 1.08, -1.05], 0.012, seg=4)
    p.cyl(SHADE, [0.55, 1.12, -1.03], [0.55, 0.98, -0.98], 0.05, 0.16, seg=8, tile_u=2, tile_v=0.3)
    p.cyl(M("glass_lit", emissive="glass_lit", strength=2.0), [0.55, 0.99, -0.98], [0.55, 0.985, -0.98], 0.14, seg=8)
    p.cyl(TUBE, [-0.75, 0.77, -0.75], [-0.75, 0.8, -0.75], 0.06, 0.07, seg=8)  # пепельница
    p.cyl(MPLAIN, [-0.85, 0.77, -1.15], [-0.85, 0.9, -1.15], 0.04, seg=6)  # стакан для ручек
    for k in range(3):
        p.cyl(RED if k == 0 else BLUE, [-0.85 + 0.01 * k, 0.85, -1.15], [-0.83 + 0.02 * k, 1.0, -1.16], 0.006, seg=3)
    # стулья: мать (у стола, z 0.1), капитан (z −1.7), лишний у стены
    for (x, z, yaw) in ((-0.2, 0.1, 180), (-0.2, -1.7, 0), (1.35, 1.6, 200)):
        chair(p, x, z, yaw)
    # картотечные шкафы, сейф
    p.box(MPLAIN, [-1.45, 0.9, -1.7], [0.6, 1.8, 0.45], mats={"+z": CAB}, tile=(1, 1))
    p.box(MPLAIN, [1.47, 0.9, 1.0], [0.45, 1.8, 0.6], mats={"-x": CAB}, tile=(1, 1))
    p.box(MPLAIN, [-1.05, 0.55, 1.68], [0.7, 1.1, 0.6], mats={"-z": SAFE}, tile=(1, 1))
    p.box(PAPER, [-1.05, 1.11, 1.66], [0.3, 0.02, 0.24], rot=(0, 10, 0), mats={"+y": PAPER}, tile=(0.3, 0.3))
    for k in range(3):  # папки на сейфе
        p.box(FOLDER, [-1.1, 1.13 + k * 0.025, 1.68], [0.24, 0.022, 0.32], rot=(0, -6 + k * 7, 0), mats={"+y": FOLDER}, tile=(0.3, 0.3))
    # на стенах: календарь, плакат, часы
    p.box(CAL, [0.55, 1.55, z1 - 0.01], [0.42, 0.63, 0.01], mats={"-z": CAL}, faces="z")
    p.box(POSTER, [-0.25, 1.6, z1 - 0.01], [0.6, 0.8, 0.01], mats={"-z": POSTER}, faces="z")
    p.box(CLOCK, [0.0, 2.35, z1 - 0.02], [0.3, 0.3, 0.03], mats={"-z": CLOCK}, tile=(0.3, 0.3))
    p.box(POSTER, [x1 - 0.01, 1.55, -0.6], [0.01, 0.7, 0.52], rot=(0, 0, 0), mats={"-x": POSTER}, faces="x")
    # светильник ЛПО под потолком (трубки — отдельно, мигают)
    p.box(FLUO, [0, H - 0.06, -0.4], [0.3, 0.08, 1.3], mats={"-y": FLUO}, tile=(0.5, 0.5))
    for zz in (-0.95, 0.15):
        p.cyl(TUBE, [0, H - 0.02, zz], [0, H, zz], 0.01, seg=3)
    return p


def build_office_tubes():
    p = Part("office_fluo_tubes")
    p.box(FLUOE, [0, ROOM["h"] - 0.105, -0.4], [0.28, 0.01, 1.26], mats={"-y": FLUOE}, faces="y")
    return p


def chair(p, x, z, yaw):
    c = Part("chair")
    c.box(CHAIRW, [0, 0.45, 0], [0.46, 0.04, 0.44], tile=(0.5, 0.5))
    c.box(CHAIRW, [0, 0.78, -0.21], [0.44, 0.28, 0.03], rot=(-6, 0, 0), tile=(0.5, 0.5))
    for sx in (-0.2, 0.2):
        for sz in (-0.19, 0.19):
            c.cyl(TUBE, [sx, 0, sz], [sx, 0.44, sz], 0.014, seg=4)
        c.cyl(TUBE, [sx, 0.45, -0.2], [sx, 0.92, -0.23], 0.014, seg=4)
    p.merge(c, offset=(x, 0, z), rot=(0, yaw, 0))


def build_office_back():
    """Задняя стена с окном: проём со откосами, двойные рамы с переплётом, подоконник, батарея, шторы, жалюзи."""
    p = Part("office_back")
    x0, x1, z0, H = ROOM["x0"], ROOM["x1"], ROOM["z0"], ROOM["h"]
    w = WINDOW
    t = 0.3  # толщина стены
    n = (0, 0, 1)
    wall_strip(p, WALL, [(x0, z0), (w["x0"], z0)], 0, H, n, 0, w["x0"] - x0)
    wall_strip(p, WALL, [(w["x1"], z0), (x1, z0)], 0, H, n, w["x1"] - x0, x1 - x0)
    wall_strip(p, WALL, [(w["x0"], z0), (w["x1"], z0)], 0, w["y0"], n, w["x0"] - x0, w["x1"] - x0)
    wall_strip(p, WALL, [(w["x0"], z0), (w["x1"], z0)], w["y1"], H, n, w["x0"] - x0, w["x1"] - x0)
    # снаружи: панель (фасад отделения) — та же стена с наружной стороны
    zo = z0 - t - 0.01
    for (a, b, y0, y1) in ((x0 - 3, w["x0"], -0.2, H + 0.6), (w["x1"], x1 + 3, -0.2, H + 0.6), (w["x0"], w["x1"], -0.2, w["y0"]),
                           (w["x0"], w["x1"], w["y1"], H + 0.6)):
        p.box(PANEL, [(a + b) / 2, (y0 + y1) / 2, zo], [b - a, y1 - y0, 0.02], tile=(6, 5.6), faces="z")
    # откосы
    WW = M("window_wood")
    p.box(WW, [(w["x0"] + w["x1"]) / 2, w["y1"] + 0.01, z0 - t / 2], [w["x1"] - w["x0"], 0.02, t], tile=(0.5, 0.5))
    for xx in (w["x0"] - 0.01, w["x1"] + 0.01):
        p.box(WW, [xx, (w["y0"] + w["y1"]) / 2, z0 - t / 2], [0.02, w["y1"] - w["y0"], t], tile=(0.5, 0.5))
    # подоконник
    p.box(WW, [(w["x0"] + w["x1"]) / 2, w["y0"] - 0.02, z0 - t / 2 + 0.08], [w["x1"] - w["x0"] + 0.2, 0.05, t + 0.16],
          tile=(0.5, 0.5))
    # две рамы (внутренняя и наружная) с переплётом и форточкой
    for zz in (z0 - 0.06, z0 - t + 0.05):
        cx = (w["x0"] + w["x1"]) / 2
        for (bx, by, bw, bh) in ((cx, w["y0"] + 0.03, w["x1"] - w["x0"], 0.06), (cx, w["y1"] - 0.03, w["x1"] - w["x0"], 0.06),
                                 (w["x0"] + 0.03, (w["y0"] + w["y1"]) / 2, 0.06, w["y1"] - w["y0"]),
                                 (w["x1"] - 0.03, (w["y0"] + w["y1"]) / 2, 0.06, w["y1"] - w["y0"]),
                                 (cx, (w["y0"] + w["y1"]) / 2, 0.05, w["y1"] - w["y0"]),
                                 (cx + 0.28, w["y1"] - 0.38, (w["x1"] - w["x0"]) / 2, 0.045)):
            p.box(WW, [bx, by, zz], [bw, bh, 0.05], tile=(0.4, 0.4))
    # батарея под окном
    p.box(RAD, [(w["x0"] + w["x1"]) / 2, 0.5, z0 + 0.1], [0.9, 0.55, 0.1], tile=(0.5, 0.55))
    p.cyl(TUBE, [w["x0"] - 0.1, 0.35, z0 + 0.1], [w["x0"] - 0.1, H, z0 + 0.1], 0.02, seg=4)
    # жалюзи подняты наверх — пачка, шнур
    p.box(BLINDS, [(w["x0"] + w["x1"]) / 2, w["y1"] - 0.08, z0 + 0.04], [w["x1"] - w["x0"] + 0.06, 0.16, 0.05], tile=(0.5, 0.5))
    p.box(BLINDS, [(w["x0"] + w["x1"]) / 2, w["y1"] - 0.38, z0 + 0.04], [0.008, 0.5, 0.008], tile=(0.5, 0.5))
    # шторы по бокам на карнизе
    p.cyl(TUBE, [w["x0"] - 0.45, w["y1"] + 0.25, z0 + 0.12], [w["x1"] + 0.45, w["y1"] + 0.25, z0 + 0.12], 0.015, seg=4)
    for (cx, cw) in ((w["x0"] - 0.16, 0.5), (w["x1"] + 0.18, 0.55)):
        for k in range(4):  # складки: 4 полосы в шахматном порядке по глубине
            p.box(CURT, [cx - cw / 2 + cw / 8 + k * cw / 4, (w["y1"] + 0.25 + 0.88) / 2, z0 + 0.12 + (0.025 if k % 2 else -0.01)],
                  [cw / 4 + 0.01, w["y1"] + 0.25 - 0.88, 0.02], tile=(0.6, 1.4))
    return p


# --------------------------------------------------------------------------- лес и изба
FLOOR_F = M("forest_floor")
PINE_N = M("pine_needles")
PINE_B = M("pine_bark")
LOGS = M("logs")
LOGEND = M("log_end")
ROOF = M("roof")
HUTWIN = M("hut_window", emissive="hut_window", strength=2.2)
PLANKS = M("planks_v")
STONE = M("stone")
ROPE = M("rope")

PINES = [(-3.6, -1.4, 7.5), (2.9, -7.8, 8.0), (2.9, 0.3, 7.8), (-3.2, -7.5, 7.2), (3.6, -9, 8.4), (-1.9, -12, 7.0), (2.2, -14, 8.2),
         (-4.6, -3.5, 7.8), (4.9, -4.4, 7.0), (-5.5, -11, 8.2), (5.6, -13, 7.6), (-2.8, -17, 8.8), (3.0, -19, 7.4),
         (-6.5, -16, 8.0), (6.4, -18, 8.6), (0.9, -22, 7.8), (-1.2, -25, 8.0), (-6.8, 1.5, 7.6), (6.8, 0.5, 8.2),
         (-8.5, -6, 8.0), (8.4, -8, 7.4), (4.2, 3.5, 6.8), (-4.8, 4.5, 7.2)]
ROPE_PIVOT = (1.15, 3.2, 0.3)


def pine(p, x, z, h, seed):
    rs = np.random.default_rng(seed)
    p.cyl(PINE_B, [x, -0.2, z], [x, h * 0.92, z], 0.2 + 0.03 * h / 8, 0.05, seg=6, tile_u=1, tile_v=1.4)
    # корни: изогнутые, уходят в землю
    for k in range(4):
        a = k * math.tau / 4 + rs.random() * 0.8
        d = np.array([math.cos(a), 0, math.sin(a)])
        r0 = np.array([x, 0.25, z]) + d * 0.1
        r1 = np.array([x, 0.08, z]) + d * (0.5 + 0.3 * rs.random())
        r2 = np.array([x, -0.06, z]) + d * (0.9 + 0.4 * rs.random())
        p.cyl(PINE_B, r0, r1, 0.1, 0.07, seg=4, tile_v=1)
        p.cyl(PINE_B, r1, r2, 0.07, 0.03, seg=4, tile_v=1)
    # ярусы хвои: конусы снизу вверх, нижняя кромка чуть провисает (второй конус-«юбка»)
    tiers = 6
    base = h * 0.22
    for k in range(tiers):
        t = k / tiers
        y0 = base + (h * 0.92 - base) * t * 0.95
        R = (1.9 - 1.5 * t) * (h / 8.0) * (0.9 + 0.2 * rs.random())
        th = (h - base) / tiers * 1.9
        tw = rs.random() * 2
        p.cyl(PINE_N, [x, y0, z], [x, y0 + th, z], R, 0.0, seg=7, tile_u=3, tile_v=th, caps=False, twist=tw)
        p.cyl(PINE_N, [x, y0 + 0.02, z], [x, y0 - 0.22, z], R, R * 0.55, seg=7, tile_u=3, tile_v=0.4, caps=True,
              twist=tw, cap_mat=PINE_N)


def build_forest():
    p = Part("forest")
    p.box(FLOOR_F, [0, -0.05, -6], [60, 0.1, 60], tile=(5, 5), faces="Y")
    p.box(GROUND, [0, 0.004, 1.5], [1.4, 0.008, 9], tile=(3, 3), faces="Y")  # тропа к избе
    for i, (x, z, h) in enumerate(PINES):
        pine(p, x, z, h, i + 10)
    rs = np.random.default_rng(77)
    for k in range(14):  # камни и пни
        x, z = rs.uniform(-7, 7), rs.uniform(-20, 5)
        if abs(x) < 1.2 and z > -6:
            continue
        p.blob(STONE, [x, 0.05, z], 0.25 + 0.3 * rs.random(), seg=6, rings=4, squash=(1, 0.55, 1), seed=k)
    for (x, z) in ((1.8, 1.2), (-3.4, 0.8), (3.8, -6.5)):
        p.cyl(PINE_B, [x, -0.05, z], [x, 0.35, z], 0.28, 0.26, seg=7, cap_mat=LOGEND)
    # большая сосна с суком для тарзанки
    bx, by, bz = ROPE_PIVOT
    p.cyl(PINE_B, [2.8, 2.95, bz], [bx + 0.6, by + 0.05, bz], 0.12, 0.06, seg=5, tile_v=1)
    p.cyl(PINE_B, [bx + 0.6, by + 0.05, bz], [bx - 0.3, by + 0.2, bz], 0.06, 0.03, seg=4, tile_v=1)
    return p


def build_hut():
    p = Part("hut")
    hx, hz = 0.0, -3.5
    W, D, Hh = 4.2, 3.6, 2.4
    # сруб: стены из бревенчатой текстуры (тайл 1.2 м по высоте = 4 бревна) + торцы брёвен на углах
    p.box(LOGS, [hx, Hh / 2, hz], [W, Hh, D], tile=(1.2, 1.2), faces="xXzZ")
    for sx in (-1, 1):
        for sz in (-1, 1):
            for k in range(8):
                y = 0.15 + k * 0.3
                p.cyl(LOGS, [hx + sx * (W / 2 + 0.15), y, hz + sz * (D / 2 - 0.1)], [hx + sx * (W / 2 - 0.1), y, hz + sz * (D / 2 - 0.1)],
                      0.14, seg=6, tile_v=1.2, cap_mat=LOGEND)
    # фронтоны (треугольники) и крыша двускатная (конёк вдоль z)
    ridge = Hh + 1.6
    for zz, nz in ((hz + D / 2, 1), (hz - D / 2, -1)):
        tri = [np.array([hx - W / 2, Hh, zz]), np.array([hx + W / 2, Hh, zz]), np.array([hx, ridge, zz])]
        uv = [(0, 0), (W / 1.2, 0), (W / 2.4, 1.6 / 1.2)]
        if nz < 0:
            tri = [tri[1], tri[0], tri[2]]
            uv = [uv[1], uv[0], uv[2]]
        p.tri_list(PLANKS, tri, [np.array([0, 0, nz], float)] * 3, [(u / 2, v) for u, v in uv])
    roof_len = D + 0.9
    slope = math.hypot(W / 2 + 0.45, 1.6 + 0.3)
    ang = math.degrees(math.atan2(1.6 + 0.3, W / 2 + 0.45))
    for s in (-1, 1):
        cx = hx + s * (W / 4 + 0.22)
        p.box(ROOF, [cx, Hh + 0.8 - 0.1, hz], [slope, 0.1, roof_len], rot=(0, 0, -s * ang), tile=(1.5, 1.5))
    # дверь, крыльцо с навесом, ступени
    p.box(PLANKS, [hx - 0.9, 1.0, hz + D / 2 + 0.03], [0.9, 1.9, 0.06], mats={"+z": PLANKS}, tile=(1, 1))
    p.box(WOLD, [hx - 0.5, 0.25, hz + D / 2 + 0.7], [2.4, 0.1, 1.4], tile=(1, 1))
    for k, zz in enumerate((hz + D / 2 + 1.55, hz + D / 2 + 1.85)):
        p.box(WOLD, [hx - 0.5, 0.17 - k * 0.09, zz], [1.2, 0.08, 0.3], tile=(1, 1))
    for sx in (-1.6, 0.6):
        p.cyl(LOGS, [hx + sx, 0.25, hz + D / 2 + 1.3], [hx + sx, 2.25, hz + D / 2 + 1.3], 0.08, seg=6, tile_v=1.2)
    p.box(ROOF, [hx - 0.5, 2.35, hz + D / 2 + 0.75], [2.6, 0.08, 1.6], rot=(14, 0, 0), tile=(1.5, 1.5))
    # окно (горит) с наличником и ставнями
    wx, wy = hx + 1.05, 1.25
    p.box(HUTWIN, [wx, wy, hz + D / 2 + 0.02], [0.75, 0.7, 0.03], mats={"+z": HUTWIN}, faces="Z")
    p.box(PLANKS, [wx, wy + 0.42, hz + D / 2 + 0.05], [0.95, 0.12, 0.06], tile=(0.5, 0.5))
    p.box(PLANKS, [wx, wy - 0.42, hz + D / 2 + 0.05], [0.95, 0.08, 0.1], tile=(0.5, 0.5))
    for sx in (-0.6, 0.6):
        p.box(PLANKS, [wx + sx, wy, hz + D / 2 + 0.05], [0.32, 0.8, 0.04], rot=(0, -sx * 40, 0), tile=(0.5, 1))
    # второе окно сбоку (тусклое)
    p.box(HUTWIN, [hx + W / 2 + 0.02, 1.25, hz - 0.4], [0.03, 0.6, 0.6], mats={"+x": HUTWIN}, faces="X")
    # печная труба из камня
    p.box(STONE, [hx - 0.9, ridge - 0.2, hz - 0.6], [0.5, 1.6, 0.5], tile=(0.6, 0.6))
    p.box(DARK, [hx - 0.9, ridge + 0.62, hz - 0.6], [0.6, 0.06, 0.6], tile=(0.5, 0.5))
    # поленница у стены
    for k in range(10):
        p.cyl(LOGEND, [hx + 1.4 + (k % 5) * 0.0, 0.12 + (k // 5) * 0.2, hz - D / 2 + 0.6 + (k % 5) * 0.22 - 0.0],
              [hx + 2.0, 0.12 + (k // 5) * 0.2, hz - D / 2 + 0.6 + (k % 5) * 0.22], 0.1, seg=5, tile_v=1, cap_mat=LOGEND)
    return p


def build_rope():
    """Тарзанка: верёвка и палка-сиденье, ноль — точка подвеса на суку (качается ключами поворота)."""
    p = Part("rope_swing")
    p.cyl(ROPE, [0, 0, 0], [0, -2.5, 0], 0.025, seg=4, tile_u=1, tile_v=0.5)
    p.cyl(WOLD, [-0.32, -2.52, 0], [0.32, -2.52, 0], 0.045, seg=5, tile_v=0.6)
    return p


def build_hut_inside():
    p = Part("hut_inside")
    W, D, H = 3.0, 3.0, 2.3
    p.box(WOLD, [0, -0.02, 0], [W, 0.04, D], tile=(1.2, 1.2), faces="Y")
    p.box(LOGS, [0, H / 2, 0], [W, H, D], tile=(1.2, 1.2), faces="xXzZ")
    p.box(PLANKS, [0, H, 0], [W, 0.05, D], tile=(1, 2), faces="y")
    # стол, лавка
    p.box(WOLD, [0, 0.705, -0.3], [1.15, 0.05, 0.72], tile=(1, 1))
    for (x, z) in ((-0.5, -0.6), (0.5, -0.6), (-0.5, 0.0), (0.5, 0.0)):
        p.box(WOLD, [x, 0.34, z], [0.06, 0.68, 0.06], tile=(0.5, 1))
    p.box(WOLD, [0, 0.42, -1.05], [1.6, 0.05, 0.3], tile=(1, 1))
    for x in (-0.7, 0.7):
        p.box(WOLD, [x, 0.2, -1.05], [0.05, 0.4, 0.26], tile=(0.5, 0.5))
    # полка с банками на задней стене
    p.box(WOLD, [0.2, 1.55, -1.38], [1.2, 0.04, 0.22], tile=(1, 1))
    for k in range(4):
        p.cyl(M("glass_cup"), [-0.2 + k * 0.27, 1.57, -1.38], [-0.2 + k * 0.27, 1.75 + 0.03 * (k % 2), -1.38], 0.06, seg=7)
    # окошко (ночь) и печь-угол
    p.box(M("window_wood"), [-0.7, 1.4, -1.49], [0.6, 0.5, 0.03], tile=(0.5, 0.5))
    p.box(DARK, [-0.7, 1.4, -1.485], [0.5, 0.4, 0.03], tile=(0.5, 0.5))
    p.box(STONE, [1.2, 0.8, -1.2], [0.6, 1.6, 0.6], tile=(0.6, 0.6))
    # сладости: фантики-конфеты (атлас 4×4), леденец, миска, пряники
    rs = np.random.default_rng(5)
    CANDY = M("candy")
    for i in range(18):
        a = i * 2.39
        x = 0.36 * math.cos(a) * (0.35 + (i % 4) * 0.18) - 0.05
        z = -0.3 + 0.24 * math.sin(a) * (0.45 + (i % 3) * 0.22)
        k = i % 16
        uv = ((k % 4) / 4, (k // 4) / 4, (k % 4 + 1) / 4, (k // 4 + 1) / 4)
        p.box(CANDY, [x, 0.745, z], [0.09, 0.035, 0.05], rot=(0, (i * 37) % 180, 0), mats={k_: CANDY for k_ in ("+y", "+x", "-x", "+z", "-z")},
              uvrect=uv)
    p.cyl(M("wood_old"), [0.05, 0.73, -0.18], [0.05, 0.79, -0.18], 0.12, 0.17, seg=8)
    for k in range(5):
        p.blob(M("dust", "dust"), [0.05 + 0.06 * math.cos(k), 0.8, -0.18 + 0.06 * math.sin(k)], 0.045, seg=5, rings=3,
               squash=(1, 0.5, 1), seed=k)
    p.cyl(M("paper"), [-0.32, 0.73, -0.5], [-0.32, 0.9, -0.62], 0.008, seg=3)
    p.cyl(RED, [-0.32, 0.9, -0.62], [-0.32, 0.92, -0.65], 0.08, seg=8)
    p.cyl(M("wax"), [0.3, 0.73, -0.45], [0.3, 0.89, -0.45], 0.035, seg=6)
    p.cyl(M("flame", emissive="flame", strength=3.0), [0.3, 0.89, -0.45], [0.3, 0.96, -0.45], 0.018, 0.0, seg=5)
    return p


def build_dust():
    p = Part("dust_puff")
    for k in range(5):
        a = k * math.tau / 5
        p.blob(M("dust"), [0.25 * math.cos(a), 0.06, 0.25 * math.sin(a)], 0.16, seg=5, rings=3, squash=(1.3, 0.55, 1.3),
               seed=40 + k, rough=0.3)
    return p


# --------------------------------------------------------------------------- стакан воды (v4)
GLASS_R, GLASS_H, GLASS_WALL, GLASS_BOTTOM, WATER_LEVEL = 0.034, 0.105, 0.003, 0.008, 0.074


def _glass_shell(p, mat):
    """Открытый сверху стакан, начало координат — центр дна (стоит на y = 0): стенки снаружи и внутри, кромка, дно."""
    R, H, ri = GLASS_R, GLASS_H, GLASS_R - GLASS_WALL
    p.cyl(mat, [0, 0, 0], [0, H, 0], R, R * 1.06, seg=10, caps=False, tile_v=H)  # чуть шире кверху
    p.cyl(mat, [0, GLASS_BOTTOM, 0], [0, H, 0], ri, ri * 1.06, seg=10, caps=False, tile_v=H)
    p.cyl(mat, [0, 0, 0], [0, GLASS_BOTTOM, 0], R, seg=10, caps=True, tile_v=H)  # дно
    for k in range(10):  # кромка: кольцо между стенками
        a0, a1 = k / 10 * math.tau, (k + 1) / 10 * math.tau
        o0 = [R * 1.06 * math.cos(a0), H, R * 1.06 * math.sin(a0)]
        o1 = [R * 1.06 * math.cos(a1), H, R * 1.06 * math.sin(a1)]
        i0 = [ri * 1.06 * math.cos(a0), H, ri * 1.06 * math.sin(a0)]
        i1 = [ri * 1.06 * math.cos(a1), H, ri * 1.06 * math.sin(a1)]
        p.quad(mat, [o0, i0, i1, o1], [(0, 0.9), (0, 1), (1, 1), (1, 0.9)], np.array([0, 1.0, 0]))


def build_glass_water():
    p = Part("glass_water")
    _glass_shell(p, M("glass_water"))
    ri = (GLASS_R - GLASS_WALL) * (1 + 0.06 * WATER_LEVEL / GLASS_H)
    p.cyl(M("water_top"), [0, WATER_LEVEL - 0.002, 0], [0, WATER_LEVEL, 0], ri, seg=10, caps=True)  # вода
    return p


def build_glass_empty():
    p = Part("glass_empty")
    _glass_shell(p, M("glass_clear"))
    p.cyl(M("water_top"), [0, GLASS_BOTTOM, 0], [0, GLASS_BOTTOM + 0.002, 0], GLASS_R - GLASS_WALL - 0.001, seg=10)  # остаток
    return p


def build_water_spill():
    """Лужа на столе: неровное плоское пятно ~0.3 × 0.22 м (масштаб — ключами сцены), толщина 1 мм над опорой."""
    p = Part("water_spill")
    mat = M("water_spill")
    n = 16
    rs = np.random.default_rng(191)
    rad = [1 + 0.35 * (rs.random() - 0.5) * 2 for _ in range(n)]
    for k in range(n):  # сглаженный край
        rad[k] = (rad[k - 1] + 2 * rad[k] + rad[(k + 1) % n]) / 4
    c = [0, 0.001, 0]
    for k in range(n):
        a0, a1 = k / n * math.tau, (k + 1) / n * math.tau
        q0 = [0.15 * rad[k] * math.cos(a0), 0.001, 0.11 * rad[k] * math.sin(a0)]
        q1 = [0.15 * rad[(k + 1) % n] * math.cos(a1), 0.001, 0.11 * rad[(k + 1) % n] * math.sin(a1)]
        uv = [(0.5, 0.5), (0.5 + 0.5 * q1[0] / 0.2, 0.5 + 0.5 * q1[2] / 0.2), (0.5 + 0.5 * q0[0] / 0.2, 0.5 + 0.5 * q0[2] / 0.2)]
        p.tri_list(mat, [c, q1, q0], [np.array([0, 1.0, 0])] * 3, uv)
    return p


PARTS = {
    "yard_ground": build_ground, "yard_houses": build_houses, "yard_play": build_play, "yard_swing_seat": build_swing_seat,
    "yard_trees": build_trees, "office_room": build_office, "office_back": build_office_back,
    "office_fluo_tubes": build_office_tubes, "forest": build_forest, "hut": build_hut, "rope_swing": build_rope,
    "hut_inside": build_hut_inside, "dust_puff": build_dust,
    "glass_water": build_glass_water, "glass_empty": build_glass_empty, "water_spill": build_water_spill,
}


# «запечённый» ночной свет частей (эмиссия текстуры × цвет): двор и лес — холодный, кабинет — нейтральный тусклый
AMBIENT = {"yard_ground": (0.12, 0.14, 0.2), "yard_houses": (0.16, 0.19, 0.27), "yard_play": (0.14, 0.16, 0.23),
           "yard_swing_seat": (0.14, 0.16, 0.23), "yard_trees": (0.12, 0.14, 0.2), "office_room": (0.06, 0.06, 0.055),
           "office_back": (0.06, 0.06, 0.055), "forest": (0.2, 0.24, 0.3), "hut": (0.22, 0.23, 0.27),
           "rope_swing": (0.2, 0.22, 0.26), "hut_inside": (0.04, 0.032, 0.025), "dust_puff": (0.12, 0.13, 0.15),
           "glass_water": (0.1, 0.11, 0.12), "glass_empty": (0.1, 0.11, 0.12), "water_spill": (0.06, 0.07, 0.08)}


def main():
    tex = TEX
    if "--tex" in sys.argv:
        tex = Path(sys.argv[sys.argv.index("--tex") + 1])
    textures.render_all(tex)
    OUT.mkdir(parents=True, exist_ok=True)
    want = [a for a in sys.argv[1:] if a in PARTS] or list(PARTS)
    for name in want:
        part = PARTS[name]()
        part.ambient = AMBIENT.get(name)
        size = part.write(OUT / f"{name}.glb", tex)
        print(f"{name}: {part.tri_count()} tris, {size // 1024} KB")


if __name__ == "__main__":
    main()
