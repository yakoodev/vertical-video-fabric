"""Дополнительные позы Плюшки (лист 1024×1024, та же линия и те же детали, что в kitten.py).

    kitten(pen, M, "raid", P)           — сидит, обе лапы вверх, глаза круглые, хвост распушён (рейд)
    kitten(pen, M, "donate", P)         — держит перед собой сердечко или монетку: P["item"] = "heart" | "coin"
    kitten(pen, M, "perch", P)          — сидит на краю рамки, задние лапки свешены; край рамки — y = PERCH_Y
    kitten(pen, M, "peek", P)           — выглядывает из-за края: глаза и нос над линией y = PEEK_Y, лапки на краю
    kitten(pen, M, "sleep_monitor", P)  — спит на мониторе (оффлайн); P["screen"] — подпись на экране или None
    kitten(pen, M, "face", P)           — голова крупно для смайлов; P["emo"] = "love" | "lol" | "sad" | "grr"
                                          (или None — тогда лицо задаётся обычными eyes/mouth)

Анимационные параметры (все необязательны): raid — wave (-1..1, взмах лап), puff (0..1, распушённость хвоста);
donate — bob (px, предмет покачивается); perch — kick (-1..1, болтает лапками), tail; peek — rise (px, насколько
поднялся над краем); sleep_monitor — breath, z_phase.
"""
from __future__ import annotations

import math

import numpy as np

import kit
import kitten as K
from lettering import letter, measure
from riso import affine, compose, ellipse_pts, raster, spline, xf_points

PERCH_Y = 800     # где проходит верхний край рамки в координатах листа позы 'perch'
PEEK_Y = 600      # линия края для 'peek'


def _puff_tail(pen, M, key, center, w0, w1, puff=1.0):
    """Распушённый от удивления хвост: контур зубчиками."""
    sil, c = K.tube(center, w0, w1)
    p = spline(sil, True, 3.0)
    d = np.gradient(p, axis=0)
    d /= np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-6)
    n = np.stack([d[:, 1], -d[:, 0]], 1)
    area = 0.5 * float(np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1]))
    if area < 0:
        n = -n
    step = max(3, int(len(p) / 26))
    jag = []
    for k, i in enumerate(range(0, len(p) - step // 2, step)):
        off = (13 if k % 2 else -3) * puff
        q = p[i] + n[i] * off
        jag.append((float(q[0]), float(q[1]), "c"))
    pen.part(key, outline=jag, m=M, draw_outline=False)
    tip = [tuple(x) for x in c[int(len(c) * 0.7)::3]] + [tuple(c[-1])]
    tsil, _ = K.tube(tip, w1 + 8, w1 + 4)
    pen.blot(key + "/tip", tsil, "rose", m=M)
    pen.part(key + "/ol", outline=jag, m=M, knock=False)


def pose_raid(pen, M, P, key="k"):
    br = P["breath"]
    Mb = compose(M, affine(sy=1 + br * 0.018, sx=1 - br * 0.006, pivot=(512, 946)))
    wv = P.get("wave", 0.0)
    _puff_tail(pen, Mb, key + "/tail", K._bend([(660, 900), (750, 892), (812, 830), (826, 740), (800, 660)], 1, P["tail"]),
               30, 34, P.get("puff", 1.0))
    spot = [(330, 800), (362, 770), (396, 800), (404, 862), (372, 904), (334, 892)]
    pen.part(key + "/body", outline=K.SIT_BODY, m=Mb, extra_fills=[(spot, "rose", None)],
             lines=[([(366, 760), (398, 830), (392, 904)], False), ([(658, 760), (628, 830), (636, 904)], False),
                    ([(512, 800), (511, 850), (513, 902)], False)])
    K.paw(pen, Mb, key + "/pawL", 448, 922)
    K.paw(pen, Mb, key + "/pawR", 578, 922)
    ends = []
    for s, k in ((-1, "L"), (1, "R")):
        ang = -90 + s * (48 + 9 * wv * s)
        ends.append(K.arm(pen, Mb, f"{key}/arm{k}", (512 + s * 92, 640), ang, reach=292, bend=s * 22))
    K.scarf(pen, Mb, key + "/scarf", swing=P.get("scarf_swing", 0.0), end_side=-1)
    Mh = compose(Mb, affine(tx=512 + P["head_dx"], ty=394 + P["head_dy"]), affine(rot=P["head_rot"], pivot=(0, 150)))
    K.head(pen, Mh, P, key + "/head")
    # дуги взмаха снаружи от лап и три «ой» над макушкой
    for (px, py), s, k in zip(ends, (-1, 1), "LR"):
        for i, r in enumerate((62, 90)):
            a0 = 180 if s < 0 else 0
            arc = [(px + math.cos(math.radians(d_)) * r, py + math.sin(math.radians(d_)) * r)
                   for d_ in np.linspace(a0 - 34, a0 + 22, 4)]
            pen.stroke(f"{key}/mo{k}{i}", arc, m=Mb)
    for i, (a, r0, r1) in enumerate(((-108, 0, 40), (-90, 6, 52), (-72, 0, 40))):
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        pen.stroke(f"{key}/oh{i}", [(512 + ca * (270 + r0), 394 + sa * (270 + r0) + 20),
                                    (512 + ca * (270 + r1), 394 + sa * (270 + r1) + 20)], m=Mb)


def pose_donate(pen, M, P, key="k"):
    br = P["breath"]
    Mb = compose(M, affine(sy=1 + br * 0.018, sx=1 - br * 0.006, pivot=(512, 946)))
    K.tail_part(pen, Mb, key + "/tail", P, K.SIT_TAIL)
    spot = [(330, 800), (362, 770), (396, 800), (404, 862), (372, 904), (334, 892)]
    pen.part(key + "/body", outline=K.SIT_BODY, m=Mb, extra_fills=[(spot, "rose", None)],
             lines=[([(366, 780), (398, 840), (392, 904)], False), ([(658, 780), (628, 840), (636, 904)], False)])
    K.paw(pen, Mb, key + "/pawL", 448, 922)
    K.paw(pen, Mb, key + "/pawR", 578, 922)
    K.scarf(pen, Mb, key + "/scarf", swing=P.get("scarf_swing", 0.0), end_side=-1)
    Mh = compose(Mb, affine(tx=512 + P["head_dx"], ty=402 + P["head_dy"]), affine(rot=P["head_rot"], pivot=(0, 150)))
    K.head(pen, Mh, P, key + "/head")
    bob = P.get("bob", 0.0)
    ix, iy = 512, 748 + bob
    # лапы держат предмет с боков: сначала рукава-трубки, потом предмет, потом подушечки поверх края
    for s, k in ((-1, "L"), (1, "R")):
        sil, _ = K.tube([(512 + s * 118, 660), (512 + s * 132, 720), (512 + s * 112, iy + 12)], 27, 29)
        pen.part(f"{key}/arm{k}", outline=sil, m=Mb)
    item = P.get("item", "heart")
    c = xf_points(np.array([[ix, iy]], np.float32), Mb)[0]
    sc = float(np.linalg.norm(Mb[:, 0]))
    if item == "coin":
        kit.icon(pen, "coin", c[0], c[1], 200 * sc, key=key + "/item")
    else:
        kit.stitched_heart(pen, c[0], c[1] + 6 * sc, 216 * sc, key=key + "/item", rot=P.get("item_rot", -5.0))
    for s, k in ((-1, "L"), (1, "R")):
        K.paw(pen, Mb, f"{key}/hold{k}", 512 + s * 98, iy + 14, 36, 30, rot=s * 62)


def pose_perch(pen, M, P, key="k"):
    br = P["breath"]
    Mb = compose(M, affine(sy=1 + br * 0.016, pivot=(512, PERCH_Y)))
    kick = P.get("kick", 0.0)
    # хвост свисает за край
    tc = K._bend([(640, 770), (724, 800), (762, 870), (752, 950), (718, 992)], 1, P["tail"] * 1.4 + P["tail_curl"])
    K.tail_part(pen, Mb, key + "/tail", dict(P, tail=0.0, tail_curl=0.0), tc, w0=25, w1=19)
    # задние лапы свисают из-под тела раздельно, с зазором (рисуются ДО тела); ступни — вытянутые овалы носками чуть врозь
    for s, k in ((-1, "L"), (1, "R")):
        sw = 16 * kick * s
        hip = (512 + s * 104, 772)
        foot = (512 + s * 112 + sw, 934 - abs(sw) * 0.3)
        sil, _ = K.tube([hip, ((hip[0] + foot[0]) / 2 - s * 2, 856), (foot[0], foot[1] - 40)], 33, 30)
        pen.part(f"{key}/leg{k}", outline=sil, m=M)
        pen.part(f"{key}/foot{k}", outline=ellipse_pts(foot[0] + s * 4, foot[1], 37, 43, s * 16, 12), m=M)
        pen.blot(f"{key}/pad{k}", ellipse_pts(foot[0] + s * 4, foot[1] + 11, 15, 12, s * 16, 8), "rose", m=M)
        for j, dx in enumerate((-17, 0, 17)):
            pen.blot(f"{key}/bean{k}{j}", ellipse_pts(foot[0] + s * 6 + dx, foot[1] - 13 + abs(dx) * 0.22, 6, 7, dx, 7),
                     "rose", m=M)
    body = [(400, 540), (356, 630), (336, 720), (348, 786), (420, 810), (512, 814), (604, 810), (676, 786), (688, 720),
            (668, 630), (624, 540)]
    spot = [(344, 690), (380, 668), (410, 700), (408, 760), (372, 790), (346, 768)]
    pen.part(key + "/body", outline=body, m=Mb, extra_fills=[(spot, "rose", None)])
    # передние лапки — по бокам от тела, опираются на кромку (облокотилась); между ног ничего не лежит
    for s, k in ((-1, "L"), (1, "R")):
        sh = (512 + s * 100, 612)
        hand = (512 + s * 214, PERCH_Y - 14)
        sil, _ = K.tube([sh, (512 + s * 180, 700), hand], 31, 27, cap_start=True)
        pen.part(f"{key}/arm{k}", outline=sil, m=Mb)
        K.paw(pen, M, f"{key}/paw{k}", 512 + s * 220, PERCH_Y + 1, 42, 24, rot=s * 4)
    K.scarf(pen, Mb, key + "/scarf", swing=P.get("scarf_swing", 0.0), end_side=-1)
    Mh = compose(Mb, affine(tx=512 + P["head_dx"], ty=402 + P["head_dy"]), affine(rot=P["head_rot"], pivot=(0, 150)))
    K.head(pen, Mh, P, key + "/head")


def pose_peek(pen, M, P, key="k"):
    cv = pen.cv
    rise = P.get("rise", 0.0)
    half = xf_points(np.array([(-3000, -3000), (4000, -3000), (4000, PEEK_Y), (-3000, PEEK_Y)], np.float32), M)
    mk = raster(cv.W, cv.H, fills=[half])
    old = cv.clip
    if mk is not None:
        clip = np.zeros((cv.H, cv.W), np.float32)
        clip[mk.y0:mk.y0 + mk.arr.shape[0], mk.x0:mk.x0 + mk.arr.shape[1]] = mk.arr
        cv.clip = clip if old is None else clip * old
        Mh = compose(M, affine(tx=512 + P["head_dx"], ty=PEEK_Y - 74 - rise + P["head_dy"]),
                     affine(rot=P["head_rot"], pivot=(0, 150)))
        K.head(pen, Mh, P, key + "/head")
    cv.clip = old
    for s, k in ((-1, "L"), (1, "R")):
        K.paw(pen, M, f"{key}/paw{k}", 512 + s * 176, PEEK_Y - 4, 50, 31, rot=s * 5)


def monitor(pen, M, key="mon", screen="zzz", tint=0.5):
    """Монитор-реквизит (в координатах листа позы): экран 500×340, ножка и подставка."""
    pen.part(key + "/base", outline=[(398, 968, "c"), (430, 946), (594, 946), (626, 968, "c")], m=M, fill_ink="rose",
             fill_tint=0.7)
    pen.part(key + "/neck", outline=[(476, 896, "c"), (548, 896, "c"), (556, 950, "c"), (468, 950, "c")], m=M)
    pen.part(key + "/bezel", outline=kit.hand_rect(262, 560, 762, 900, 2.5, 3, r=26), m=M)
    scr = kit.hand_rect(292, 590, 732, 862, 2.0, 5, r=14)
    pen.part(key + "/scr", outline=scr, m=M, fill_ink="rose", fill_tint=tint)
    pen.blot(key + "/led", ellipse_pts(512, 881, 5, 5, 0, 6), "accent", m=M)
    if screen:
        sc = float(np.linalg.norm(M[:, 0]))
        c = xf_points(np.array([[512, 740]], np.float32), M)[0]
        size = min(64.0, 380 / max(1.0, measure(screen, 100, "pen")) * 100) * sc
        letter(pen, screen, c[0], c[1] + size * 0.5, size, style="pen", key=key + "/txt", anchor="c",
               lw=pen.lw * 1.15)


def pose_sleep_monitor(pen, M, P, key="k"):
    monitor(pen, M, key + "/mon", screen=P.get("screen", "offline"))
    s = 0.60
    Ms = compose(M, affine(tx=526 - 530 * s, ty=572 - 944 * s, sx=s))
    K.pose_sleep(pen, Ms, P, key)
    # передняя лапка свесилась на экран
    sil, _ = K.tube([(338, 556), (334, 600), (338, 640)], 20, 19)
    pen.part(key + "/dangle", outline=sil, m=M)
    pen.blot(key + "/dangleb", ellipse_pts(338, 644, 9, 7, 0, 7), "rose", m=M)


EMO = {
    "love": dict(eyes="heart", mouth="smile", blush=0.75, head_rot=-5, ear_l=-4, ear_r=4),
    "lol": dict(eyes="squeeze", mouth="yawn", blush=0.6, head_rot=7, ear_l=6, ear_r=6),
    "sad": dict(eyes="teary", mouth="frown", blush=0.35, head_rot=-3, ear_l=16, ear_r=16),
    "grr": dict(eyes="angry", mouth="pout", blush=0.85, head_rot=4, ear_l=-12, ear_r=-10),
}


def _drop(pen, Mh, key, x, y, s=1.0, rot=0.0):
    d = [(0, -22 * s, "c"), (10 * s, -2 * s), (10 * s, 10 * s), (0, 18 * s), (-10 * s, 10 * s), (-10 * s, -2 * s)]
    pen.part(key, outline=d, m=compose(Mh, affine(tx=x, ty=y, rot=rot)), fill_ink="accent", fill_tint=0.55)


def pose_face(pen, M, P, key="k"):
    emo = P.get("emo")
    if emo:
        Q = dict(P)
        for k_, v in EMO[emo].items():
            if P.get(k_) == K.DEFAULT.get(k_):
                Q[k_] = v
        P = Q
    Mh = compose(M, affine(tx=512 + P["head_dx"], ty=585 + P["head_dy"]), affine(rot=P["head_rot"], pivot=(0, 150)),
                 affine(sx=1.66))
    K.head(pen, Mh, P, key + "/head")
    if emo == "lol":
        _drop(pen, Mh, key + "/tearL", -152, -6, 1.5, rot=70)
        _drop(pen, Mh, key + "/tearR", 152, -6, 1.5, rot=-70)
    elif emo == "sad":
        _drop(pen, Mh, key + "/tear", -100, 74, 1.1)
    elif emo == "grr":
        # сердитый клубок-каракуля над ухом и «пар» из щёк
        sc = [(150 + 26 * math.cos(a * 1.9) * (0.5 + a / 9), -262 + 22 * math.sin(a * 1.9) * (0.5 + a / 9))
              for a in np.linspace(0, 6.2, 16)]
        pen.stroke(key + "/scr", sc, m=Mh)
        for s in (-1, 1):
            pen.stroke(f"{key}/huff{s}", [(s * 262, 96), (s * 286, 104), (s * 300, 124)], m=Mh)
            pen.stroke(f"{key}/huff2{s}", [(s * 258, 118), (s * 276, 130), (s * 282, 146)], m=Mh)
    elif emo == "love":
        for i, (x, y, s_, r) in enumerate(((-236, -150, 44, -14), (250, -96, 30, 12))):
            c = xf_points(np.array([[x, y]], np.float32), Mh)[0]
            kit.stitched_heart(pen, c[0], c[1], s_ * float(np.linalg.norm(Mh[:, 0])), key=f"{key}/lv{i}", rot=r,
                               cross=False)


POSES = {"raid": pose_raid, "donate": pose_donate, "perch": pose_perch, "peek": pose_peek,
         "sleep_monitor": pose_sleep_monitor, "face": pose_face}
