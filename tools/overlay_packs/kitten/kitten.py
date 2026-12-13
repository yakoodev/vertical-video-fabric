"""Котёнок «Плюшка» — персонаж набора. Все формы расставлены вручную в координатах листа 1024×1024.

Приметы (чтобы не был безликим смайлом):
- правое ухо с зазубриной, по нему до глаза — розовое пятно (асимметрия);
- три волоска-хохолка на макушке, пушистые щёки с двумя зубцами;
- шарфик из той же бирюзовой пряжи, что и клубок в сцене (единственный акцент на персонаже);
- кончик хвоста «обмакнут» в розовое, пятно на левом бедре.

kitten(pen, M, pose, P): pose — 'sit' | 'wave' | 'sleep' | 'joy' и позы из poses_extra.py
('raid' | 'donate' | 'perch' | 'peek' | 'sleep_monitor' | 'face'); P — параметры кадра (см. DEFAULT).
Глаза: open, half, closed, sleep, happy, squeeze, wide, heart, teary, angry.
Рот: w, smile, open, yawn, sleep, o, frown, pout.
"""
from __future__ import annotations

import math

import numpy as np

from riso import affine, compose, ellipse_pts, spline, xf_points

DEFAULT = dict(
    head_rot=0.0, head_dx=0.0, head_dy=0.0, breath=0.0,
    eyes="open", look=(0.0, 0.0), mouth="w",
    ear_l=0.0, ear_r=0.0, tail=0.0, tail_curl=0.0,
    arm=None,        # для 'sit': None | dict(angle=…, reach=…) — лапка тянется (бьёт нитку / машет)
    blush=0.55,
)

# ---------------------------------------------------------------- голова (локально, центр 0,0)

HEAD = [
    (0, 166), (-92, 158), (-162, 130), (-198, 104),
    (-238, 114, "c"), (-212, 82), (-242, 56, "c"), (-222, 26),
    (-228, -40), (-214, -100),
    # левое ухо: внешнее основание → кончик → внутреннее основание (индексы 10..12)
    (-200, -132), (-222, -252, "c"), (-118, -172),
    (-44, -186), (36, -188),
    # правое ухо с зазубриной (индексы 15..21)
    (110, -176), (206, -254, "c"), (217, -214), (192, -198, "c"), (228, -174, "c"), (214, -130),
    (226, -62), (232, 18), (222, 54),
    (246, 70, "c"), (220, 92), (234, 118, "c"), (196, 110), (160, 136), (90, 160),
]
EAR_L = (10, 13)   # срез индексов точек левого уха
EAR_R = (15, 21)
EAR_L_PIVOT = (-160, -150)
EAR_R_PIVOT = (160, -150)

PATCH = [(28, -150), (108, -178), (204, -250), (216, -206), (226, -110), (220, -10), (192, 52), (148, 78),
         (86, 70), (44, 38), (40, -20), (12, -90)]


def _rot_pts(pts, idx, pivot, deg):
    if not deg:
        return pts
    out = list(pts)
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    for i in range(*idx):
        p = out[i]
        x, y = p[0] - pivot[0], p[1] - pivot[1]
        out[i] = (pivot[0] + x * c - y * s, pivot[1] + x * s + y * c) + tuple(p[2:])
    return out


def tube(center, w0, w1, cap_start=False):
    """Замкнутый силуэт «трубки» (хвост, лапа) вокруг осевой линии; ширины — полуширины у начала/конца."""
    c = spline(center, False, 3.0)
    d = np.gradient(c, axis=0)
    d /= np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-6)
    n = np.stack([-d[:, 1], d[:, 0]], 1)
    t = np.linspace(0, 1, len(c))[:, None]
    w = w0 + (w1 - w0) * t
    left = c + n * w
    right = c - n * w
    tip = c[-1]
    ang0 = math.atan2(n[-1, 1], n[-1, 0])
    cap = [tip + w1 * np.array([math.cos(ang0 - a), math.sin(ang0 - a)]) for a in np.linspace(0, math.pi, 9)[1:-1]]
    pts = list(left) + cap + list(right[::-1])
    if cap_start:
        ang = math.atan2(-n[0, 1], -n[0, 0])
        pts += [c[0] + w0 * np.array([math.cos(ang - a), math.sin(ang - a)]) for a in np.linspace(0, math.pi, 9)[1:-1]]
    return [tuple(p) for p in pts[::2]], c


def _bend(center, pivot_i, deg):
    """Поворачивает хвост: угол нарастает от точки pivot_i к кончику."""
    out = [tuple(center[i]) for i in range(len(center))]
    px, py = center[pivot_i]
    n = len(center) - pivot_i - 1
    for k, i in enumerate(range(pivot_i + 1, len(center)), 1):
        a = math.radians(deg * k / max(1, n))
        x, y = center[i][0] - px, center[i][1] - py
        out[i] = (px + x * math.cos(a) - y * math.sin(a), py + x * math.sin(a) + y * math.cos(a))
    return out


# ---------------------------------------------------------------- лицо


def face(pen, Mh, P, key):
    eyes = P["eyes"]
    lx, ly = P["look"]
    for side, ex in (("L", -88), ("R", 88)):
        ey = 8
        k = f"{key}/eye{side}"
        if eyes == "open":
            e = ellipse_pts(ex + lx, ey + ly, 25, 32, 0, 12)
            pen.part(k, outline=e, m=Mh, knock=False, fill_ink=None, draw_outline=False)
            pen.blot(k + "/i", e, "line", m=Mh, solid_line=True)
            hl = ellipse_pts(ex + lx - 8, ey + ly - 12, 8.5, 9.5, 0, 8)
            hl2 = ellipse_pts(ex + lx + 9, ey + ly + 13, 3.8, 3.8, 0, 6)
            pen.cv.paper(_rast(pen, [hl, hl2], Mh))
        elif eyes == "half":
            pen.stroke(k, [(ex - 26, ey - 2), (ex, ey + 6), (ex + 26, ey - 2)], m=Mh)
            lid = [(ex - 25, ey - 2), (ex, ey + 6), (ex + 25, ey - 2), (ex + 18, ey + 22), (ex, ey + 30), (ex - 18, ey + 22)]
            pen.blot(k + "/i", lid, "line", m=Mh, solid_line=True)
        elif eyes == "closed":
            pen.stroke(k, [(ex - 26, ey + 4), (ex, ey + 16), (ex + 26, ey + 4)], m=Mh)
        elif eyes == "sleep":
            pen.stroke(k, [(ex - 26, ey + 10), (ex - 4, ey + 20), (ex + 22, ey + 12)], m=Mh)
            pen.stroke(k + "/lash", [(ex - 22, ey + 15), (ex - 32, ey + 24)], m=Mh)
        elif eyes == "happy":
            pen.stroke(k, [(ex - 26, ey + 14), (ex, ey - 8), (ex + 26, ey + 14)], m=Mh)
        elif eyes == "wide":
            pen.part(k, outline=ellipse_pts(ex, ey - 2, 31, 34, 0, 12), m=Mh, knock=True)
            pen.blot(k + "/i", ellipse_pts(ex + lx, ey - 2 + ly, 10, 11, 0, 8), "line", m=Mh, solid_line=True)
        elif eyes == "heart":
            hp = [(ex + px * 31, ey + 2 + py * 31) + tuple(r_) for px, py, *r_ in _HEART]
            pen.blot(k + "/i", hp, "line", m=Mh, solid_line=True)
            pen.stroke(k, hp, closed=True, m=Mh)
            pen.cv.paper(_rast(pen, [ellipse_pts(ex - 12, ey - 9, 6.5, 5.5, -30, 7)], Mh))
        elif eyes == "teary":
            so = -1 if side == "L" else 1
            e = ellipse_pts(ex, ey + 4, 27, 31, 0, 12)
            pen.blot(k + "/i", e, "line", m=Mh, solid_line=True)
            pen.cv.paper(_rast(pen, [ellipse_pts(ex - 8, ey - 9, 10, 11, 0, 8), ellipse_pts(ex + 10, ey + 14, 5.5, 5.5, 0, 6),
                                     ellipse_pts(ex - 6, ey + 22, 9, 4.5, 8, 7)], Mh))
            pen.stroke(k + "/brow", [(ex + so * 32, ey - 46), (ex + so * 6, ey - 56), (ex - so * 20, ey - 66)], m=Mh)
        elif eyes == "angry":
            so = -1 if side == "L" else 1
            lid = [(ex + so * 30, ey - 20, "c"), (ex - so * 24, ey - 2, "c"), (ex - so * 20, ey + 20), (ex, ey + 30),
                   (ex + so * 24, ey + 16)]
            pen.blot(k + "/i", lid, "line", m=Mh, solid_line=True)
            pen.cv.paper(_rast(pen, [ellipse_pts(ex + so * 6, ey + 8, 6, 6, 0, 7)], Mh))
            pen.stroke(k + "/brow", [(ex + so * 40, ey - 44), (ex + so * 6, ey - 26), (ex - so * 30, ey - 10)], m=Mh)
        elif eyes == "squeeze":
            s = 1 if side == "L" else -1
            pen.stroke(k, [(ex - 22 * s, ey - 14), (ex + 18 * s, ey + 4, "c"), (ex - 22 * s, ey + 22)], m=Mh)
    # румянец — растр розовой краски
    if P["blush"]:
        for cx in (-146, 146):
            pen.blot(f"{key}/blush{cx}", ellipse_pts(cx, 66, 30, 15, 0, 10), "rose", m=Mh, tint=P["blush"])
    # нос
    nose = [(-15, 42), (15, 42, "c"), (0, 58, "c")]
    pen.part(key + "/nose", outline=nose, m=Mh, fill_ink="rose", knock=False)
    mouth = P["mouth"]
    if mouth == "w":
        pen.stroke(key + "/m0", [(0, 58), (0, 70)], m=Mh)
        pen.stroke(key + "/m1", [(-32, 66), (-16, 80), (0, 70, "c"), (16, 80), (32, 66)], m=Mh)
    elif mouth == "smile":
        pen.stroke(key + "/m0", [(0, 58), (0, 68)], m=Mh)
        o = [(-30, 70), (0, 68), (30, 70), (22, 94), (0, 104), (-22, 94)]
        pen.part(key + "/mo", outline=o, m=Mh, fill_ink="rose", knock=True)
    elif mouth in ("open", "yawn"):
        hgt = 54 if mouth == "open" else 76
        o = [(-34, 70), (0, 64), (34, 70), (26, 70 + hgt * 0.7), (0, 70 + hgt), (-26, 70 + hgt * 0.7)]
        pen.part(key + "/mo", outline=o, m=Mh, knock=True)
        tongue = [(-22, 70 + hgt * 0.55), (0, 70 + hgt * 0.40), (22, 70 + hgt * 0.55), (12, 70 + hgt * 0.92),
                  (-12, 70 + hgt * 0.92)]
        pen.blot(key + "/tg", tongue, "rose", m=Mh)
        pen.part(key + "/mo2", outline=o, m=Mh, knock=False)
    elif mouth == "o":
        pen.stroke(key + "/m0", [(0, 58), (0, 66)], m=Mh)
        pen.part(key + "/mo", outline=ellipse_pts(0, 84, 13, 17, 0, 9), m=Mh, knock=True)
    elif mouth == "frown":
        pen.stroke(key + "/m0", [(0, 58), (0, 72)], m=Mh)
        pen.stroke(key + "/m1", [(-24, 88), (-12, 76), (0, 72), (12, 76), (24, 88)], m=Mh)
    elif mouth == "pout":
        pen.stroke(key + "/m0", [(0, 58), (0, 68)], m=Mh)
        pen.stroke(key + "/m1", [(-26, 82), (-13, 70), (0, 80, "c"), (13, 70), (26, 82)], m=Mh)
    elif mouth == "sleep":
        pen.stroke(key + "/m1", [(-14, 70), (0, 76), (14, 70)], m=Mh)
    # усы — выходят за силуэт
    for s in (-1, 1):
        pen.stroke(f"{key}/wh{s}a", [(s * 176, 44), (s * 214, 36), (s * 258, 34)], m=Mh)
        pen.stroke(f"{key}/wh{s}b", [(s * 178, 66), (s * 220, 70), (s * 254, 80)], m=Mh)


_HEART = [(0, -0.42, "c"), (0.42, -0.86), (0.92, -0.58), (0.96, -0.02), (0.52, 0.5), (0, 0.94, "c"), (-0.52, 0.5),
          (-0.96, -0.02), (-0.92, -0.58), (-0.42, -0.86)]


def _rast(pen, polys, m):
    from riso import raster
    ps = [xf_points(spline(p, True, 1.0), m) for p in polys]
    return raster(pen.cv.W, pen.cv.H, fills=ps)


def head(pen, M, P, key="head", ears_down=0.0):
    Mh = M
    pts = _rot_pts(HEAD, EAR_L, EAR_L_PIVOT, -P["ear_l"] - ears_down)
    pts = _rot_pts(pts, EAR_R, EAR_R_PIVOT, P["ear_r"] + ears_down)
    # силуэт: нокаут бумаги
    pen.part(key, outline=pts, m=Mh, fill_ink=None, draw_outline=False)
    # пятно по правому уху до глаза (повёрнуто вместе с ухом лишь частично — пятно на лбу)
    patch = _rot_pts(PATCH, (1, 5), EAR_R_PIVOT, (P["ear_r"] + ears_down) * 0.8)
    pen.blot(key + "/patch", patch, "rose", m=Mh)
    # внутреннее ухо слева — розовая плашка + линия
    earl = _rot_pts([(-186, -146), (-208, -222), (-136, -170), (-160, -150)], (0, 4), EAR_L_PIVOT,
                    -P["ear_l"] - ears_down)
    pen.blot(key + "/earL", earl, "rose", m=Mh, tint=0.7)
    pen.stroke(key + "/earLl", [earl[0], earl[1], earl[2]], m=Mh)
    earr = _rot_pts([(130, -172), (196, -232), (200, -150)], (0, 3), EAR_R_PIVOT, P["ear_r"] + ears_down)
    pen.stroke(key + "/earRl", earr, m=Mh)
    # контур силуэта поверх пятна
    pen.part(key + "/ol", outline=pts, m=Mh, knock=False)
    # хохолок
    pen.stroke(key + "/t1", [(-16, -184), (-22, -210), (-38, -232)], m=Mh)
    pen.stroke(key + "/t2", [(2, -188), (6, -218), (0, -246)], m=Mh)
    pen.stroke(key + "/t3", [(20, -186), (32, -206), (50, -218)], m=Mh)
    face(pen, Mh, P, key)


# ---------------------------------------------------------------- позы


def scarf(pen, M, key, swing=0.0, end_side=1):
    """Шарфик: полоса вокруг шеи + свисающий конец. M — та же матрица, что у тела."""
    s = end_side
    tail_end = [(512 + s * 66, 596), (512 + s * 116, 590), (512 + s * 136 + swing, 716), (512 + s * 92 + swing, 728)]
    pen.part(key + "/end", outline=tail_end, m=M, fill_ink="accent",
             lines=[([(512 + s * 88 + swing * 0.4, 640), (512 + s * 120 + swing * 0.6, 636)], False),
                    ([(512 + s * 94 + swing * 0.6, 676), (512 + s * 126 + swing * 0.8, 672)], False)])
    for i, fx in enumerate((0.0, 0.33, 0.66, 1.0)):
        x = 512 + s * (96 + 40 * fx) + swing
        y = 724 - 8 * fx
        pen.stroke(f"{key}/fr{i}", [(x, y), (x + swing * 0.15 + s * 2, y + 22)], m=M)
    band = [(392, 546), (452, 566), (512, 572), (572, 566), (632, 546), (644, 588), (580, 610), (512, 618),
            (444, 610), (380, 590)]
    ribs = []
    for i in range(9):
        x = 404 + i * 27
        yt = 556 + 18 * (1 - ((x - 512) / 125) ** 2) * 0.9
        ribs.append(([(x, yt + 6), (x + 1, yt + 34)], False))
    pen.part(key + "/band", outline=band, m=M, fill_ink="accent", lines=ribs)


def tail_part(pen, M, key, P, base_center, w0=26, w1=19):
    center = _bend(base_center, 1, P["tail"] * 1.0 + P["tail_curl"])
    sil, c = tube(center, w0, w1)
    pen.part(key, outline=sil, m=M, fill_ink=None, draw_outline=False)
    # кончик обмакнут в розовое
    n = len(c)
    tip_c = [tuple(p) for p in c[int(n * 0.72)::3]] + [tuple(c[-1])]
    if len(tip_c) >= 2:
        tsil, _ = tube(tip_c, w1 + 1.5, w1)
        pen.blot(key + "/tip", tsil, "rose", m=M)
    pen.part(key + "/ol", outline=sil, m=M, knock=False)


def paw(pen, M, key, cx, cy, rx=50, ry=27, toes=True, rot=0.0, beans=False):
    e = ellipse_pts(cx, cy, rx, ry, rot, 12)
    lines = []
    if toes:
        c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        for dx in (-rx * 0.3, rx * 0.3):
            x0, y0 = dx, -ry * 0.95
            x1, y1 = dx, -ry * 0.35
            lines.append(([(cx + x0 * c - y0 * s, cy + x0 * s + y0 * c), (cx + x1 * c - y1 * s, cy + x1 * s + y1 * c)], False))
    extra = []
    if beans:
        extra.append((ellipse_pts(cx, cy + ry * 0.15, rx * 0.36, ry * 0.32, rot, 8), "rose", None))
    pen.part(key, outline=e, m=M, lines=lines, extra_fills=extra)


def arm(pen, M, key, shoulder, angle, reach=150, bend=18, wave=False):
    """Лапка из плеча: angle — направление (0 = вправо, -90 = вверх), с изгибом в локте."""
    a = math.radians(angle)
    ex = shoulder[0] + math.cos(a + math.radians(bend)) * reach * 0.55
    ey = shoulder[1] + math.sin(a + math.radians(bend)) * reach * 0.55
    px = shoulder[0] + math.cos(a) * reach
    py = shoulder[1] + math.sin(a) * reach
    sil, c = tube([shoulder, (ex, ey), (px, py)], 30, 27)
    pen.part(key, outline=sil, m=M, draw_outline=True)
    # подушечка на конце
    pawc = (px + math.cos(a) * 8, py + math.sin(a) * 8)
    beans = ellipse_pts(pawc[0] - math.cos(a) * 4, pawc[1] - math.sin(a) * 4, 13, 10, angle, 8)
    pen.blot(key + "/bean", beans, "rose", m=M)
    for i, off in enumerate((-15, 15)):
        b = (pawc[0] + math.cos(a + math.pi / 2) * off * 0.9 + math.cos(a) * 14,
             pawc[1] + math.sin(a + math.pi / 2) * off * 0.9 + math.sin(a) * 14)
        pen.blot(f"{key}/b{i}", ellipse_pts(b[0], b[1], 6, 5, 0, 6), "rose", m=M)
    if wave:
        # дуги движения рядом с лапой
        for i, r in enumerate((58, 84)):
            arc = [(px + math.cos(math.radians(d)) * r, py + math.sin(math.radians(d)) * r)
                   for d in np.linspace(angle - 150, angle - 105, 4)]
            pen.stroke(f"{key}/mo{i}", arc, m=M)
    return (px, py)


SIT_BODY = [(400, 540), (354, 640), (324, 760), (316, 862), (338, 924), (420, 942), (512, 946), (604, 942),
            (690, 926), (712, 862), (704, 760), (672, 640), (624, 540)]
SIT_TAIL = [(668, 900), (760, 900), (830, 852), (856, 770), (842, 690), (806, 646), (780, 650)]


def pose_sit(pen, M, P, key="k", wave=False):
    br = P["breath"]
    Mb = compose(M, affine(sy=1 + br * 0.018, sx=1 - br * 0.006, pivot=(512, 946)))
    tail_part(pen, Mb, key + "/tail", P, SIT_TAIL)
    # тело
    body_lines = [
        ([(366, 760), (398, 830), (392, 904)], False),    # левое бедро
        ([(658, 760), (628, 830), (636, 904)], False),    # правое бедро
        ([(474, 770), (468, 840), (474, 902)], False),    # лапа левая (внутр.)
        ([(552, 770), (558, 840), (550, 902)], False),
    ]
    if wave:
        body_lines = body_lines[:2] + [([(506, 770), (500, 840), (506, 902)], False)]
    elif P.get("arm"):
        body_lines = body_lines[:3]
    spot = [(330, 800), (362, 770), (396, 800), (404, 862), (372, 904), (334, 892)]
    pen.part(key + "/body", outline=SIT_BODY, m=Mb, lines=body_lines, extra_fills=[(spot, "rose", None)])
    arm_cfg = P.get("arm")
    raised = "R" if (wave or arm_cfg) else None
    if wave:
        paw(pen, Mb, key + "/pawR", 552, 922)
    else:
        paw(pen, Mb, key + "/pawL", 438, 922)
    if raised is None:
        paw(pen, Mb, key + "/pawR", 588, 922)
    if wave:
        arm(pen, Mb, key + "/arm", (420, 640), P.get("wave_angle", -136), reach=290, bend=-22, wave=True)
    scarf(pen, Mb, key + "/scarf", swing=P.get("scarf_swing", 0.0), end_side=-1 if not wave else 1)
    Mh = compose(Mb, affine(tx=512 + P["head_dx"], ty=402 + P["head_dy"]),
                 affine(rot=P["head_rot"], pivot=(0, 150)))
    head(pen, Mh, P, key + "/head")
    if arm_cfg and not wave:
        arm(pen, Mb, key + "/arm", (594, 650), arm_cfg["angle"], reach=arm_cfg.get("reach", 170), bend=arm_cfg.get("bend", 20))


SLEEP_BODY = [(300, 700), (380, 640), (520, 612), (660, 630), (770, 700), (806, 800), (790, 880), (720, 928),
              (560, 944), (400, 942), (300, 920), (262, 860), (264, 780)]
SLEEP_TAIL = [(760, 900), (720, 946), (600, 968), (470, 966), (360, 950), (310, 930)]


def pose_sleep(pen, M, P, key="k"):
    br = P["breath"]
    Mb = compose(M, affine(sy=1 + br * 0.03, sx=1 + br * 0.008, pivot=(520, 940)))
    spot = [(600, 650), (680, 640), (744, 690), (730, 760), (660, 770), (612, 720)]
    lines = [([(560, 760), (600, 840), (640, 905)], False),   # бедро
             ([(680, 640), (700, 600, "c"), (712, 650)], False) if False else ([(470, 640), (520, 660)], False)]
    pen.part(key + "/body", outline=SLEEP_BODY, m=Mb, lines=lines[:1], extra_fills=[(spot, "rose", None)])
    # хвост вокруг — спереди
    Pt = dict(P)
    Pt["tail_curl"] = 0.0
    tail_part(pen, Mb, key + "/tail", Pt, SLEEP_TAIL, w0=24, w1=19)
    # лапки под головой
    paw(pen, Mb, key + "/pawA", 300, 900, 46, 24, rot=-6)
    paw(pen, Mb, key + "/pawB", 404, 912, 46, 24, rot=4)
    # шарф — сбился набок
    band = [(280, 760), (330, 790), (392, 808), (452, 806), (466, 846), (396, 852), (322, 832), (268, 800)]
    pen.part(key + "/scarf", outline=band, m=Mb, fill_ink="accent",
             lines=[([(320 + i * 34, 790 + i * 5), (318 + i * 34, 826 + i * 4)], False) for i in range(4)])
    end = [(440, 820), (488, 826), (530, 900), (484, 912)]
    pen.part(key + "/scarfend", outline=end, m=Mb, fill_ink="accent",
             lines=[([(466, 846), (500, 852)], False)])
    Mh = compose(Mb, affine(tx=380, ty=700 + P["head_dy"]), affine(rot=-14 + P["head_rot"], sx=0.92, pivot=(0, 150)))
    head(pen, Mh, P, key + "/head", ears_down=10.0)
    # «z z» — рукописные зигзаги, всплывают
    zt = P.get("z_phase", 0.0)
    for i in range(3):
        ph = (zt + i / 3.0) % 1.0
        s = 26 + 22 * ph + i * 4
        x = 620 + 80 * ph + 30 * math.sin(ph * 5 + i)
        y = 520 - 300 * ph
        if ph > 0.92:
            continue
        z = [(x - s / 2, y - s / 2), (x + s / 2, y - s / 2, "c"), (x - s / 2, y + s / 2, "c"), (x + s / 2, y + s / 2)]
        pen.stroke(f"{key}/z{i}", z, m=M)


JOY_BODY = [(410, 520), (372, 610), (360, 700), (378, 780), (430, 830), (512, 842), (594, 830), (646, 780),
            (664, 700), (652, 610), (614, 520)]


def pose_joy(pen, M, P, key="k"):
    lift = P.get("lift", 0.0)
    Mb = compose(M, affine(ty=-lift))
    # тень на полу — растр розового, сжимается, когда котёнок выше
    sh = 1.0 - min(1.0, lift / 160) * 0.35
    pen.blot(key + "/shadow", ellipse_pts(512, 960, 180 * sh, 22 * sh, 0, 14), "rose", m=M, tint=0.45)
    Pt = dict(P)
    tail_part(pen, Mb, key + "/tail", Pt, [(600, 790), (690, 782), (744, 716), (742, 640), (772, 590), (810, 584)])
    # задние лапы врастопырку
    for s, k in ((-1, "L"), (1, "R")):
        legc = [(512 + s * 70, 790), (512 + s * 120, 860), (512 + s * 150, 900)]
        sil, _ = tube(legc, 34, 30)
        pen.part(f"{key}/leg{k}", outline=sil, m=Mb)
        pen.blot(f"{key}/legbean{k}", ellipse_pts(512 + s * 156, 908, 14, 10, s * 30, 8), "rose", m=Mb)
    # обе лапы вверх (до тела и головы — плечи уходят за них)
    arm(pen, Mb, key + "/armL", (440, 612), P.get("armL", -147), reach=330, bend=-12)
    arm(pen, Mb, key + "/armR", (584, 612), P.get("armR", -33), reach=330, bend=12)
    spot = [(380, 700), (420, 690), (440, 740), (414, 790), (380, 770)]
    pen.part(key + "/body", outline=JOY_BODY, m=Mb, extra_fills=[(spot, "rose", None)],
             lines=[([(600, 700), (612, 760), (596, 812)], False)])
    scarf(pen, compose(Mb, affine(ty=-30)), key + "/scarf", swing=P.get("scarf_swing", 18.0), end_side=1)
    Mh = compose(Mb, affine(tx=512 + P["head_dx"], ty=372 + P["head_dy"]), affine(rot=P["head_rot"], pivot=(0, 150)))
    head(pen, Mh, P, key + "/head")
    # штрихи радости — короткие, не звёзды
    for i, (x, y, a) in enumerate(((250, 300, -150), (226, 400, 180), (790, 290, -30), (812, 392, 0))):
        r0, r1 = 0, 46
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        pen.stroke(f"{key}/joy{i}", [(x + ca * r0, y + sa * r0), (x + ca * r1, y + sa * r1)], m=M)


def kitten(pen, M, pose, P=None, key="k"):
    Q = dict(DEFAULT)
    if P:
        Q.update(P)
    if pose == "sit":
        pose_sit(pen, M, Q, key)
    elif pose == "wave":
        pose_sit(pen, M, Q, key, wave=True)
    elif pose == "sleep":
        pose_sleep(pen, M, Q, key)
    elif pose == "joy":
        pose_joy(pen, M, Q, key)
    else:
        import poses_extra  # позы шага 2 набора: raid, donate, perch, peek, sleep_monitor, face
        if pose not in poses_extra.POSES:
            raise ValueError(pose)
        poses_extra.POSES[pose](pen, M, Q, key)
