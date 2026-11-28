# Аниме-волосы в Blender: пряди из оболочки и коллекция прядей

Два коротких ролика (TikTok, прислал владелец в Telegram 28.11.2026) про одну задачу: как получить стилизованные пряди для аниме-персонажа.

| | Ролик 1 | Ролик 2 |
|---|---|---|
| Файл | видео 45313, 25 с, 720×900 | видео 45318, 39 с, 720×1280 |
| Автор | в кадре не указан: нет ника, водяного знака и речи (только музыка) | Telegram-канал **«ШМОДЕЛИРУЮ 2027»** (показан в конце ролика, ник не виден) |
| О чём | 3 способа вытянуть прядь из сетки-оболочки: из угла, с края, из середины (Cut → Face → Extrude → Pull out) | своя коллекция прядей-кривых, которые прилипают к голове магнитом, и платный аддон Hair Brush |

Кадры взяты из роликов по таймкодам (ffmpeg) и обрезаны. Схему из ролика 1 увеличили вдвое, чтобы читались подписи.

---

## Ролик 1. Пряди из оболочки: из угла, с края, из середины

### Цель

Вся причёска — одна сплошная сетка из квадов, «шапка» волос.
Отдельные пряди не моделируются заново: их вытягивают из самой оболочки.
Прядь растёт из причёски без шва. Силуэт становится рваным, как на аниме-артах, а топология остаётся одним мешем.

![Итог: тун-рендер с контуром](blender_anime_hair/a01_result_front.png)
![Оболочка в сетке, вытянутые пряди подсвечены](blender_anime_hair/a03_shell_strands.png)

### Что нужно заранее

- Оболочка причёски из ровной сетки квадов. Чем мельче сетка, тем тоньше прядь можно вырезать.
- Нож (`K`, Knife) и обычное выдавливание (`E`) в Edit Mode. Аддоны не нужны.
- Горячие клавиши в ролике не показаны, есть только схема. Ниже клавиши Blender, которыми это делается.

### Схема

Внизу кадра весь ролик висит схема 3×4. Строки — откуда растёт прядь, столбцы — 4 шага.

![Схема: 1 Cut, 2 Face, 3 Extrude, 4 Pull out × From corner / edge / middle](blender_anime_hair/a02_methods_diagram.png)

Общие 4 шага:
1. **Cut.** Ножом (`K`) прорезать в оболочке узкий клин или полоску, контур будущей пряди.
2. **Face.** Получилась отдельная узкая грань. Отделить её от соседей по всем рёбрам, кроме корневого: выделить эти рёбра, `V` (Rip) или `Edge → Edge Split`. Прядь держится за оболочку только корнем.
3. **Extrude.** Выдавить свободный край грани (`E`).
4. **Pull out.** Тянуть новые сегменты наружу и вниз: `E` много раз или `E` + сглаживание. Ширину сужать к кончику (`S`), кончик изогнуть. Прядь отходит от оболочки.

### Способ 1. Из угла (0:04–0:09)

Клин от угла клетки на краю оболочки. Прядь начинается с острия и расширяется.
Так получаются тонкие пряди на нижней кромке и выбившиеся волоски у висков.
Голубые метки на кадре — места разрезов на затылке.

![Способ 1: из угла](blender_anime_hair/a04_from_corner.png)

### Способ 2. С края (0:09–0:14)

Две почти параллельные прорези снизу вверх от нижней кромки дают узкую полоску-грань. Её нижнее ребро выдавливается.
Так получается обычная прядь, которая «отслаивается» от кромки причёски и висит ниже неё.

![Способ 2: с края](blender_anime_hair/a05_from_edge.png)

### Способ 3. Из середины (0:14–0:21)

Узкий клин режется посреди поверхности, не на краю.
Сначала он поднимается над оболочкой (Extrude по нормали, на схеме видна «коробочка»), потом тянется вниз поверх волос.
Получается прядь, лежащая поверх массы волос. Так даётся объём на макушке и затылке без новых объектов.

![Способ 3: из середины](blender_anime_hair/a06_from_middle.png)

### Результат (0:21–0:25)

Тун-шейдер и контур. Оболочка с вытянутыми прядями читается как рваная пушистая причёска.

![Итог сбоку](blender_anime_hair/a07_result_side.png)

---

## Ролик 2. «Как создать волосы»: коллекция прядей и Hair Brush

### Цель

Собрать причёску из готовых стилизованных прядей вместо лепки каждой.

![Стилизованная причёска из прядей](blender_anime_hair/b01_stylized_result.png)

### Шаги

**1. (0:05–0:11) Коллекция прядей.**
Автор собрал свою библиотеку стилизованных прядей: чёлки, боковые, длинные, банты (цветные заготовки на кадре).
Из них, по его словам, собирается любая причёска. Сама коллекция выложена на его канале.

![Коллекция прядей в сцене](blender_anime_hair/b02_strand_collection.png)
![Одна прядь: кривая с профилем-«лодочкой» и складками](blender_anime_hair/b03_strand_curve.png)

**2. (0:11–0:15) Взять кривую и магнитом прилепить к модели.**
Прядь — это кривая: на кадрах видны контрольные точки и оранжевые линии кривой.
Включить магнит (Snapping, `Shift+Tab`) со снапом на поверхность: Snap To → Face, в 4.x Face Project.
Двигать точки кривой (`G`): они ложатся на голову, и прядь повторяет форму черепа. Кончик ведётся вниз за точку.
Какие именно настройки снапа стоят, в кадр не попало. Выше обычный для Blender способ.

![Кривая прилипает к голове](blender_anime_hair/b04_snap_to_head.png)
![Прядь лежит на виске](blender_anime_hair/b05_strand_on_head.png)
![Кончик пряди у щеки](blender_anime_hair/b06_strand_tip.png)

**3. (0:17–0:34) Hair Brush — для «моделей посерьёзнее».**
Это платный аддон, цену в ролике не называют. Это не стилизация, а реалистичные волосы на частицах.
В аддоне есть библиотека причёсок с превью (`Bangs_Hair`, `Base_Hair_01`, `Herringbone`, `Men_LongHair…`, `Men_ShortHair…`, `Top of Head…`, `Transition_Hair`, `Women_Long…`).
Порядок такой:
- привязать базовую модель головы к своей по точкам лица, на кадре это шапка с метками;
- выбрать пресет;
- править его в Particle Edit инструментами аддона.

![Библиотека причёсок Hair Brush](blender_anime_hair/b07_hairbrush_library.png)
![Привязка базовой головы по меткам](blender_anime_hair/b08_hairbrush_base_fit.png)
![Пресет на модели (частицы)](blender_anime_hair/b09_hairbrush_preset.png)

**Покупать Hair Brush не советую.**
- Он делает реалистичные частицы, а нам нужны тун-пряди мешем.
- Частицы не уходят в VRM (VRoid, Мура) и в NIF (Fallout 4) без переделки в меш.
- Всё, что нам нужно от него — библиотека, посадка на голову и правка, — ниже делается своим кодом.

**4. (0:34–0:37) Где материалы.** Автор отправляет за коллекцией прядей на свой Telegram-канал.

![Канал автора «ШМОДЕЛИРУЮ 2027»](blender_anime_hair/b10_author_channel.png)

---

## Как применить у нас: генератор прядей кодом

### Что уже есть

Волосы Муры уже строятся кодом в `D:\vvf-offload\mura\model\tools\mura_parts.py`.
Голова там — эллипсоид `scalp(az, el)`. Пряди задаются так:
- `follow_scalp` — ведёт прядь по коже;
- `taper` — ширина вдоль пряди;
- `ringlet` — спираль локона;
- `sweep` — трубка с сечением-линзой.

У каждой вершины есть номер пряди и `s` (0 у корня, 1 у кончика). По ним `merge_vrm.py` вешает пружинные кости.
Не хватает трёх вещей, и ролики подсказывают все три:

1. **Настоящий скальп вместо эллипсоида.** Это «магнит» из ролика 2: корень и первая часть пряди прилипают к реальной голове через BVH, а не к сфере.
   Для VRoid-персонажей («Невезучий» и др.) эллипсоида нет вообще.
2. **Библиотека прядей.** Сейчас каждая прядь в `build_hair()` описана числами вручную.
   Нужны именованные пресеты (`bang`, `side`, `back`, `ringlet`, `ahoge`) и план причёски — список «пресет + место + направление укладки».
   Новая причёска = новый план, а не новый код.
3. **Пряди из оболочки (ролик 1).** У VRoid уже есть меш волос, у Муры — «шапка» `crown`.
   Вытягивать из них пряди тремя способами (угол, край, середина) дешевле, чем добавлять новые объекты. Прядь без шва, и силуэт сразу рваный.

### Параметры пряди

| Параметр | Что делает | Мура, чиби (м) | VRoid, рост 1.6 м (м) |
|---|---|---|---|
| `length` | длина по кривой | чёлка 0.12–0.18, локон 0.4–0.6 | чёлка 0.10–0.15, длинные 0.4–0.7 |
| `width` | ширина у корня | 0.04–0.09 (пряди «толстые») | 0.02–0.05 |
| `taper_root` / `taper_tip` / `taper_end` | сужение: где корень набирает ширину, где кончик начинает сходиться, ширина кончика | 0.08 / 0.2 / 0.0 | 0.05 / 0.3 / 0.0 |
| `thick` | толщина сечения к ширине: 0.3 — плоская лента, 1.0 — «сосиска» | 0.5–0.6 | 0.25–0.4 |
| `hug` | доля длины, которая лежит на коже («магнит») | 0.2–0.5 | 0.3–0.6 |
| `droop` | сила гравитации после отрыва; < 0 — торчит вверх (ahoge) | 0.6–1.0 | 1.0 |
| `curl_amp` / `curl_turns` / `curl_phase` | радиус завитка, витки на прядь, фаза | локоны 0.03 / 2.5–3.5 | 0–0.015 / 0–1 |
| `tip_hook` | загиб кончика наружу | 0.5–1.0 | 0.2–0.5 |
| `twist` | поворот сечения от корня к кончику, рад | 0–0.6 | 0–0.4 |
| `clump` / `clump_spread` / `clump_tight` | прядей в пучке, разброс корней, насколько кончики сходятся к ведущей (0 — врозь, 1 — в точку) | 1–3 / 0.015 / 0.7 | 2–5 / 0.01 / 0.6 |
| `segments`, `offset`, `seed` | точек на прядь, зазор над кожей, случайность пучка | 24, 0.004, n | 24, 0.002, n |

### Скетч (Blender 4.5, bpy + bmesh)

```python
import math, random
from dataclasses import dataclass, replace
import bpy, bmesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree


@dataclass
class StrandSpec:
    length: float = 0.25; width: float = 0.04
    taper_root: float = 0.08; taper_tip: float = 0.2; taper_end: float = 0.0
    thick: float = 0.5; hug: float = 0.3; droop: float = 1.0
    curl_amp: float = 0.0; curl_turns: float = 0.0; curl_phase: float = 0.0
    tip_hook: float = 0.0; twist: float = 0.0
    clump: int = 1; clump_spread: float = 0.015; clump_tight: float = 0.7
    segments: int = 24; offset: float = 0.004; seed: int = 0


# «коллекция прядей» (ролик 2) — пресеты вместо готовых кривых
LIBRARY = {
    "bang":    StrandSpec(length=0.16, width=0.05, hug=0.45, droop=0.6, tip_hook=0.5, thick=0.35),
    "side":    StrandSpec(length=0.30, width=0.045, hug=0.25, thick=0.4, clump=2),
    "back":    StrandSpec(length=0.28, width=0.08, hug=0.5, thick=0.3, clump=3),
    "ringlet": StrandSpec(length=0.50, width=0.04, hug=0.2, curl_amp=0.03, curl_turns=3.0, thick=0.55, tip_hook=0.8,
                          segments=48),             # 24 точки на 3 витка — ломаная, нужно ≥ 16 на виток
    "ahoge":   StrandSpec(length=0.10, width=0.02, hug=0.0, droop=-0.3, tip_hook=1.2),
}


def smooth(x, a, b):
    t = min(max((x - a) / (b - a + 1e-9), 0.0), 1.0)
    return t * t * (3 - 2 * t)


def taper(sp, u):                                   # как taper() в mura_parts.py
    w = 0.35 + 0.65 * smooth(u, 0.0, sp.taper_root)
    return w * (sp.taper_end + (1 - sp.taper_end) * (1 - smooth(u, 1 - sp.taper_tip, 1.0)) ** 0.8)


class Scalp:
    """«Магнит»: ближайшая точка и нормаль реальной головы (BVH), не эллипсоида."""
    def __init__(self, ob):
        self.mw, self.inv = ob.matrix_world.copy(), ob.matrix_world.inverted()
        self.bvh = BVHTree.FromObject(ob, bpy.context.evaluated_depsgraph_get())

    def nearest(self, p):
        loc, nor, _i, _d = self.bvh.find_nearest(self.inv @ p)
        return self.mw @ loc, (self.mw.to_3x3() @ nor).normalized()

    def at(self, center, az, el, reach=1.0):        # точка кожи по углам, как scalp(az, el) у Муры (лицо в +Y)
        a, e = math.radians(az), math.radians(el)
        d = Vector((math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), math.sin(e)))
        loc, _n, _i, _d = self.bvh.ray_cast(self.inv @ (center + d * reach), self.inv.to_3x3() @ -d)
        return self.mw @ loc


def centerline(sp, scalp, root, flow, snap_root=True):
    n, step = sp.segments, sp.length / (sp.segments - 1)
    p, nrm = scalp.nearest(root)
    pts = [p + nrm * sp.offset if snap_root else root.copy()]
    d = (flow - nrm * flow.dot(nrm)).normalized()
    out = side = None
    down = Vector((0, 0, -1))
    base = pts[0].copy()                             # ось без завитка: завиток — смещение от неё, не копится
    for i in range(1, n):
        u = i / (n - 1)
        if u <= sp.hug:                              # лежит на коже
            q, nrm = scalp.nearest(base + d * step)
            q += nrm * sp.offset
            d = (q - base).normalized()
            base = q
        else:                                        # оторвалась: гравитация, но не под кожу
            if out is None:
                out, side = nrm.copy(), down.cross(nrm).normalized()
            d = (d + down * sp.droop * step * 8).normalized()
            base = base + d * step
            s, sn = scalp.nearest(base)
            if (base - s).dot(sn) < sp.offset:
                base = s + sn * sp.offset
            k = smooth(u, sp.hug, min(1.0, sp.hug + 0.2))              # завиток набирается плавно
            th = 2 * math.pi * sp.curl_turns * u + sp.curl_phase
            q = base + (out * math.cos(th) + side * math.sin(th)) * sp.curl_amp * k
            q = q + out * sp.tip_hook * 0.03 * smooth(u, 0.8, 1.0) ** 2  # загиб кончика
        pts.append(q)
    return pts


def clump(sp, scalp, root, flow):
    rnd = random.Random(sp.seed)
    lead = centerline(sp, scalp, root, flow)
    lines = [lead]
    for _ in range(sp.clump - 1):
        sub = replace(sp, length=sp.length * rnd.uniform(0.8, 1.0), width=sp.width * 0.7,
                      curl_phase=sp.curl_phase + rnd.uniform(-0.6, 0.6))
        off = Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-1, 1))) * sp.clump_spread
        line = centerline(sub, scalp, root + off, flow)
        m = len(line) - 1
        lines.append([p.lerp(lead[i], sp.clump_tight * smooth(i / m, 0.3, 1.0)) for i, p in enumerate(line)])
    return lines


def to_curve(name, lines, sp, profile=None):
    """Кривая, как в ролике 2: её можно двигать руками со снапом. Для выгрузки — Convert → Mesh или sweep() Муры."""
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    if profile is not None:                         # сечение-«лодочка»: своя кривая-профиль (её Y = thick)
        cu.bevel_mode, cu.bevel_object = "OBJECT", profile
    else:
        cu.bevel_depth = sp.width * 0.5
    for line in lines:
        spl = cu.splines.new("POLY")
        spl.points.add(len(line) - 1)
        for i, p in enumerate(line):
            u = i / (len(line) - 1)
            spl.points[i].co = (p.x, p.y, p.z, 1.0)
            spl.points[i].radius = taper(sp, u)
            spl.points[i].tilt = sp.twist * u
    ob = bpy.data.objects.new(name, cu)
    bpy.context.collection.objects.link(ob)
    return ob


def groom(scalp, center, plan, profile=None):
    """plan: [(пресет, az, el, flow, правки)] — «библиотека прядей, прилепленных к скальпу»."""
    obs = []
    for k, (preset, az, el, flow, tweak) in enumerate(plan):
        sp = replace(LIBRARY[preset], seed=k, **tweak)
        obs.append(to_curve(f"hair_{k:02d}_{preset}", clump(sp, scalp, scalp.at(center, az, el), Vector(flow)), sp, profile))
    return obs


def pull_strand(shell_ob, face_index, mode, sp, scalp, flow=Vector((0, 0, -1))):
    """Ролик 1: прядь из оболочки. mode = corner | edge | middle. Cut → Face → Extrude → Pull out."""
    me, mw = shell_ob.data, shell_ob.matrix_world
    inv = mw.inverted()
    bm = bmesh.new(); bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    f = bm.faces[face_index]
    down = (inv.to_3x3() @ flow).normalized()
    # 1 Cut: для угла и середины — диагональ, берём нижний треугольник-клин
    if mode in ("corner", "middle"):
        v = list(f.verts)
        new = bmesh.ops.connect_verts(bm, verts=[v[0], v[2]])["edges"][0]
        f = min(new.link_faces, key=lambda g: g.calc_center_median().dot(-down))
    # 2 Face: отделить грань по всем рёбрам, кроме корневого (самого «верхнего»)
    mid = lambda e: (e.verts[0].co + e.verts[1].co) / 2
    root = max(f.edges, key=lambda e: mid(e).dot(-down))
    bmesh.ops.split_edges(bm, edges=[e for e in f.edges if e is not root])
    free = min(f.edges, key=lambda e: mid(e).dot(-down))     # после split рёбра грани новые — ищем заново
    f_normal = f.normal.copy()
    # 3 Extrude: из середины — сначала поднять край над оболочкой
    start = mw @ mid(free)
    path = [start]
    if mode == "middle":
        path.append(start + (mw.to_3x3() @ f_normal).normalized() * sp.width * 0.6)
    # 4 Pull out: тянем край по centerline (без снапа корня — он на оболочке, не на коже)
    path += centerline(replace(sp, hug=0.0), scalp, path[-1], flow, snap_root=False)[1:]
    side = (free.verts[1].co - free.verts[0].co).normalized()
    w0 = max((free.verts[1].co - free.verts[0].co).length, sp.width)
    e = free
    for i in range(1, len(path)):
        u = i / (len(path) - 1)
        c, t = inv @ path[i], (inv @ path[i] - inv @ path[i - 1]).normalized()
        s = (side - t * side.dot(t)).normalized()
        geom = bmesh.ops.extrude_edge_only(bm, edges=[e])["geom"]
        nv = [g for g in geom if isinstance(g, bmesh.types.BMVert)]
        e = next(g for g in geom if isinstance(g, bmesh.types.BMEdge) and all(x in nv for x in g.verts))
        a, b = e.verts
        if (b.co - a.co).dot(s) < 0:
            a, b = b, a
        half = 0.5 * w0 * taper(sp, u)
        a.co, b.co = c - s * half, c + s * half
    bm.normal_update(); bm.to_mesh(me); bm.free(); me.update()


# пример для Муры (VRoid-кадр: лицо в +Y, z вверх; центр черепа из mura_parts.C)
# head = Scalp(bpy.data.objects["<меш тела/головы из VRM>"]); C = Vector((0.0, -0.067, 1.355))
# MURA_PLAN = [("bang", az, 55, (0, 1, -1), {}) for az in (-35, -12, 12, 35)] \
#     + [("side", s * 78, 15, (0, 0.2, -1), {}) for s in (-1, 1)] \
#     + [("back", az, 30, (0, -1, -1), {"clump": 3}) for az in range(130, 231, 25)] \
#     + [("ringlet", s * 105, -5, (0, 0, -1), {"curl_phase": 1.5 * s}) for s in (-1, 1)] \
#     + [("ahoge", 0, 88, (0, 0.3, 1), {})]
# groom(head, C, MURA_PLAN)
# VRoid-персонаж: shell = меш волос; pull_strand(shell, idx, "edge", LIBRARY["side"], Scalp(тело)) по нижней кромке
```

Скетч прогнан в Blender 4.5.15 без интерфейса.
Голову заменяла сфера, план — `MURA_PLAN` выше: вышло 14 прядей, 26 кривых с учётом пучков.
Минимальный зазор до кожи 3.1 мм при `offset` 4 мм. Завиток после проверки на «под кожей» чуть подаёт внутрь, в инструменте проверять после завитка.
`pull_strand` во всех трёх режимах дал корректный меш (`mesh.validate()` без ошибок).
Это проверка, что код работает, а не готовый инструмент. Форму прядей на настоящей голове ещё подбирать.

### Как встроить и чем проверить

- **Мура.** `groom()` + план заменяют ручные числа в `build_hair()` у `mura_parts.py`.
  Выход переводим в меш через тот же `sweep()`: линза-сечение, номер пряди и `s` на вершине. Тогда `merge_vrm.py` и пружинные кости работают без изменений.
  Ringlet из `mura_parts` = пресет `ringlet` (`curl_amp`, `curl_turns`, `tip_hook`).
- **VRoid-персонажи.** `pull_strand` по нижней кромке и затылку штатного меша волос даёт рваный силуэт без новых объектов.
  Пряди остаются в том же меше. Веса для пружинных костей переносим с ближайших вершин оболочки (Data Transfer).
- **Проверки до показа:**
  - ни одна точка пряди не ближе `offset` к коже (тот же `Scalp.nearest`);
  - пряди одного пучка не протыкают друг друга;
  - облёт `tools/model_check` на мерцание и протыкание.
  Рендер сравнивать с артом глазом, а не только метрикой (правило «глаз важнее метрики»).
