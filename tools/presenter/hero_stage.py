"""Сцена ведущей в Blender: свет (отдельно на лицо и на всё остальное), мир, ортокамера, прозрачный фон.

Импортируется ВНУТРИ Blender после открытия ``hero_v.blend``. Числа — из одобренной сцены (hero_vroid/src/shots.py).
"""
import math

import bpy
from mathutils import Vector


def _world(sc):
    """Камера видит чёрное (под прозрачным фоном), модель освещена ровным холодным небом."""
    if not sc.world:
        sc.world = bpy.data.worlds.new("w")
    sc.world.use_nodes = True
    tree = sc.world.node_tree
    tree.nodes.clear()
    out = tree.nodes.new("ShaderNodeOutputWorld")
    sky = tree.nodes.new("ShaderNodeBackground")
    sky.inputs[0].default_value = (.80, .83, .88, 1)
    sky.inputs[1].default_value = 1
    path = tree.nodes.new("ShaderNodeLightPath")
    mix = tree.nodes.new("ShaderNodeMixShader")
    black = tree.nodes.new("ShaderNodeBackground")
    black.inputs[0].default_value = (0, 0, 0, 1)
    tree.links.new(path.outputs[0], mix.inputs[0])
    tree.links.new(black.outputs[0], mix.inputs[1])
    tree.links.new(sky.outputs[0], mix.inputs[2])
    tree.links.new(mix.outputs[0], out.inputs[0])


def _sun(sc, name, shadow=True):
    light = bpy.data.objects.new(name, bpy.data.lights.new(name, "SUN"))
    light.data.energy = 3.2
    if shadow:
        light.data.angle = .02
    else:
        light.data.use_shadow = False
    sc.collection.objects.link(light)
    return light


def _only(light, name, objects):
    group = bpy.data.collections.new(name)
    for obj in objects:
        group.objects.link(obj)
    light.light_linking.receiver_collection = group


def setup(size, cam_v, samples):
    """→ ``(сцена, солнце лица)``: солнце лица поворачивается вместе с головой (тень на лице не ползёт)."""
    sc = bpy.context.scene
    _world(sc)
    face = bpy.data.objects["Face"]
    body_sun = _sun(sc, "sun")
    face_sun = _sun(sc, "sunface", shadow=False)
    _only(face_sun, "faceonly", [face])
    _only(body_sun, "noface", [o for o in bpy.data.objects if o.type == "MESH" and o is not face])
    body_sun.rotation_euler = (math.radians(52), 0, math.radians(-28))
    face_sun.rotation_euler = (math.radians(60), 0, math.radians(-30))

    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cx, cz, scale = cam_v
    cam.data.type = "ORTHO"
    cam.data.sensor_fit = "AUTO"
    cam.data.ortho_scale = scale
    cam.location = (cx, -4, cz + .22)
    cam.rotation_euler = (Vector((cx, 0, cz)) - cam.location).to_track_quat("-Z", "Y").to_euler()

    render = sc.render
    render.engine = "BLENDER_EEVEE"
    sc.view_settings.view_transform = "Standard"
    sc.eevee.taa_render_samples = int(samples)
    render.film_transparent = True
    render.image_settings.file_format = "PNG"
    render.image_settings.color_mode = "RGBA"
    render.image_settings.compression = 15
    render.resolution_x, render.resolution_y = int(size[0]), int(size[1])
    return sc, face_sun
