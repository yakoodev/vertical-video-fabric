"""Быстрый взгляд на собранный .blend: спереди, 3/4, сбоку (Workbench, текстура или серый), одной картинкой.

    blender -b --factory-startup -P tools/psx_chars/look_blend.py -- IN.blend OUT.png [solid|texture]
"""
import math
import sys

import bpy
from mathutils import Vector

a = sys.argv[sys.argv.index("--") + 1:]
src, out = a[0], a[1]
mode = a[2] if len(a) > 2 else "solid"
bpy.ops.wm.open_mainfile(filepath=src)
sc = bpy.context.scene
meshes = [o for o in sc.objects if o.type == 'MESH']
zmin = min(min((o.matrix_world @ Vector(c)).z for c in o.bound_box) for o in meshes)
zmax = max(max((o.matrix_world @ Vector(c)).z for c in o.bound_box) for o in meshes)
xmax = max(max(abs((o.matrix_world @ Vector(c)).x) for c in o.bound_box) for o in meshes)
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
sc.collection.objects.link(cam)
cam.data.type = 'ORTHO'
sc.camera = cam
sc.render.engine = 'BLENDER_WORKBENCH'
sc.display.shading.light = 'STUDIO'
sc.display.shading.color_type = 'TEXTURE' if mode == "texture" else 'SINGLE'
sc.display.shading.show_cavity = mode != "texture"
sc.render.resolution_x, sc.render.resolution_y = 1500, 900
sc.render.film_transparent = False
h = zmax - zmin
cam.data.ortho_scale = max(h * 1.05 * 1500 / 900, xmax * 2 * 1.05)
import os
tmp = []
views = [("front", 0), ("q34", 35), ("side", 90)]
for nm, deg in views:
    a_ = math.radians(deg)
    d = Vector((math.sin(a_), -math.cos(a_), 0))
    cam.location = Vector((0, 0, zmin + h / 2)) + d * 6
    cam.rotation_euler = (math.radians(90), 0, a_)
    p = out.replace(".png", f"_{nm}.png")
    sc.render.filepath = p
    bpy.ops.render.render(write_still=True)
    tmp.append(p)
print("LOOK", tmp)
