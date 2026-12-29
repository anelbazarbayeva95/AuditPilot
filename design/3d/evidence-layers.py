"""AuditPilot hero illustration: a web page with three report cards floating above it,
each tied by a thread to the spot on the page it describes (measured / AI judgment /
withheld, in the site's provenance colours). Rendered headless with Cycles.

usage: python scene.py OUT.png WIDTH HEIGHT SAMPLES
"""
import math
import sys

import bpy

out, width, height, samples = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])


def oklch(l, c, h):
    """OKLCH -> linear sRGB (what Blender's colour inputs expect)."""
    a, b = c * math.cos(math.radians(h)), c * math.sin(math.radians(h))
    l_ = (l + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (l - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (l - 0.0894841775 * a - 1.2914855480 * b) ** 3
    rgb = (
        4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
        -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
        -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_,
    )
    return tuple(max(0.0, min(1.0, v)) for v in rgb) + (1.0,)


def hex_lin(value):
    value = value.lstrip("#")
    def lin(c):
        c = int(c, 16) / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return (lin(value[0:2]), lin(value[2:4]), lin(value[4:6]), 1.0)


C = {
    "page": hex_lin("#ffffff"),
    "page_body": hex_lin("#fbfaf7"),
    "page_edge": hex_lin("#faf9f5"),
    "line": hex_lin("#dedcd5"),
    "bar": hex_lin("#e7e5de"),
    "ink": hex_lin("#16181d"),
    "primary": oklch(0.85, 0.19, 128),
    "measured": oklch(0.46, 0.09, 205),
    "measured_bg": oklch(0.96, 0.02, 205),
    "judgment": oklch(0.48, 0.14, 292),
    "judgment_bg": oklch(0.96, 0.03, 292),
    "withheld": oklch(0.50, 0.03, 250),
    "withheld_bg": oklch(0.96, 0.006, 250),
}

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
_mats = {}


def mat(name, color, rough=0.45, emit=0.0):
    if name in _mats:
        return _mats[name]
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = color
    bsdf.inputs["Roughness"].default_value = rough
    if emit:
        bsdf.inputs["Emission Color"].default_value = color
        bsdf.inputs["Emission Strength"].default_value = emit
    _mats[name] = m
    return m


def slab(name, size, loc, material, bevel=0.06, rot_z=0.0):
    bpy.ops.mesh.primitive_cube_add(location=loc, rotation=(0, 0, rot_z))
    ob = bpy.context.object
    ob.name = name
    ob.scale = (size[0] / 2, size[1] / 2, size[2] / 2)
    bpy.ops.object.transform_apply(scale=True)
    mod = ob.modifiers.new("bevel", "BEVEL")
    mod.width = min(bevel, min(size) / 2 - 1e-4)
    mod.segments = 8
    mod.limit_method = "NONE"
    ob.data.materials.append(material)
    bpy.ops.object.shade_smooth()
    return ob


def disc(name, radius, depth, loc, material):
    bpy.ops.mesh.primitive_cylinder_add(radius=radius, depth=depth, location=loc, vertices=48)
    ob = bpy.context.object
    ob.name = name
    ob.data.materials.append(material)
    bpy.ops.object.shade_smooth()
    return ob


def thread(name, start, end, material, radius=0.012):
    sx, sy, sz = start
    ex, ey, ez = end
    length = math.dist(start, end)
    bpy.ops.mesh.primitive_cylinder_add(radius=radius, depth=length, vertices=16,
                                        location=((sx + ex) / 2, (sy + ey) / 2, (sz + ez) / 2))
    ob = bpy.context.object
    ob.name = name
    dx, dy, dz = ex - sx, ey - sy, ez - sz
    ob.rotation_euler = (math.acos(dz / length), 0, math.atan2(dx, -dy) if (dx or dy) else 0)
    ob.data.materials.append(material)
    return ob


# --- the page -------------------------------------------------------------
PW, PD, PT = 4.4, 3.2, 0.16
slab("page", (PW, PD, PT), (0, 0, PT / 2), mat("page_body", C["page_body"], 0.55), bevel=0.14)
top = PT
# browser bar along the back edge, with the brand square and three dots
slab("bar", (PW - 0.3, 0.42, 0.03), (0, PD / 2 - 0.36, top + 0.015), mat("bar", C["bar"], 0.6), bevel=0.1)
slab("logo", (0.24, 0.24, 0.05), (-PW / 2 + 0.42, PD / 2 - 0.36, top + 0.04), mat("primary", C["primary"], 0.35), bevel=0.06)
for i in range(3):
    disc(f"dot{i}", 0.045, 0.02, (PW / 2 - 0.55 + i * 0.16, PD / 2 - 0.36, top + 0.04), mat("line", C["line"], 0.6))
# page content: a headline, text lines, a media block and a button
line = mat("line", C["line"], 0.6)
slab("h1", (2.0, 0.22, 0.03), (-0.9, 0.75, top + 0.015), mat("ink", C["ink"], 0.5), bevel=0.1)
for i, w in enumerate((2.6, 2.3, 1.7)):
    slab(f"text{i}", (w, 0.1, 0.02), (-1.9 + w / 2 + 0.0, 0.38 - i * 0.22, top + 0.01), line, bevel=0.05)
slab("media", (1.25, 1.25, 0.03), (1.35, -0.15, top + 0.015), mat("bar", C["bar"], 0.6), bevel=0.1)
slab("button", (0.9, 0.26, 0.04), (-1.45, -0.55, top + 0.02), mat("primary", C["primary"], 0.35), bevel=0.13)
for i, w in enumerate((2.4, 2.0)):
    slab(f"foot{i}", (w, 0.08, 0.02), (-1.9 + w / 2, -1.0 - i * 0.2, top + 0.01), line, bevel=0.04)

# --- report cards, each tied to the spot it describes ---------------------
CARDS = [
    # name, anchor on the page (x, y), card centre (x, y, z), colours
    ("measured", (-1.45, -0.55), (-2.35, -0.75, 1.35)),
    ("judgment", (-0.9, 0.75), (-0.55, 0.55, 2.0)),
    ("withheld", (1.35, -0.15), (2.35, 0.55, 1.55)),
]
CW, CD, CT = 1.55, 0.92, 0.07
for name, (ax, ay), (cx, cy, cz) in CARDS:
    solid = mat(name, C[name], 0.4)
    tint = mat(name + "_bg", C[name + "_bg"], 0.5)
    slab(f"{name}_card", (CW, CD, CT), (cx, cy, cz), mat("page", C["page"]), bevel=0.1)
    slab(f"{name}_rim", (CW - 0.1, CD - 0.1, 0.012), (cx, cy, cz + CT / 2 + 0.002), tint, bevel=0.08)
    # icon square and two text bars on the card's top face
    slab(f"{name}_icon", (0.3, 0.3, 0.035), (cx - CW / 2 + 0.3, cy + 0.12, cz + CT / 2 + 0.017), solid, bevel=0.07)
    slab(f"{name}_t1", (0.75, 0.085, 0.02), (cx + 0.2, cy + 0.19, cz + CT / 2 + 0.01), solid, bevel=0.04)
    slab(f"{name}_t2", (0.55, 0.07, 0.02), (cx + 0.1, cy + 0.04, cz + CT / 2 + 0.01), mat(name + "_soft", tuple(0.55 * a + 0.45 * b for a, b in zip(C[name][:3], C[name + "_bg"][:3])) + (1,), 0.5), bevel=0.035)
    slab(f"{name}_t3", (1.15, 0.07, 0.02), (cx, cy - 0.22, cz + CT / 2 + 0.01), mat(name + "_soft", None), bevel=0.035)
    # the anchor ring on the page and the thread up to the card
    disc(f"{name}_anchor", 0.075, 0.03, (ax, ay, top + 0.05), solid)
    bpy.ops.mesh.primitive_torus_add(major_radius=0.14, minor_radius=0.014, location=(ax, ay, top + 0.05))
    bpy.context.object.data.materials.append(solid)
    thread(f"{name}_thread", (ax, ay, top + 0.06), (cx - 0.05, cy + 0.0, cz - CT / 2), solid, radius=0.011)

# --- ground, light, camera, render ----------------------------------------
# A large shadow catcher (its edges stay out of frame, so Freestyle never outlines
# them) lit by a broad key light: shadows land as a soft haze, not smudges.
bpy.ops.mesh.primitive_plane_add(size=40, location=(0, 0, 0))
ground = bpy.context.object
ground.is_shadow_catcher = True

world = bpy.data.worlds.new("world")
scene.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.92, 0.92, 0.9, 1)
world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.55

bpy.ops.object.light_add(type="AREA", location=(-0.6, 0.6, 9))
key = bpy.context.object
key.data.energy = 2600
key.data.size = 11
key.rotation_euler = (math.radians(8), math.radians(-8), 0)
bpy.ops.object.light_add(type="AREA", location=(6, -6, 4))
fill = bpy.context.object
fill.data.energy = 250
fill.data.size = 6
fill.rotation_euler = (math.radians(60), 0, math.radians(45))
fill.visible_shadow = False

TARGET = (0.15, 0.0, 1.05)
AZIMUTH, ELEVATION, DIST = math.radians(-24), math.radians(48), 18.0
bpy.ops.object.empty_add(location=TARGET)
target = bpy.context.object
bpy.ops.object.camera_add(location=(
    TARGET[0] + DIST * math.cos(ELEVATION) * math.sin(-AZIMUTH),
    TARGET[1] - DIST * math.cos(ELEVATION) * math.cos(AZIMUTH),
    TARGET[2] + DIST * math.sin(ELEVATION),
))
cam = bpy.context.object
cam.data.type = "ORTHO"
cam.data.ortho_scale = float(sys.argv[5]) if len(sys.argv) > 5 else 7.9
track = cam.constraints.new("TRACK_TO")
track.target = target
track.track_axis = "TRACK_NEGATIVE_Z"
track.up_axis = "UP_Y"
scene.camera = cam

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = samples
scene.cycles.use_denoising = True
scene.render.film_transparent = True
scene.view_settings.view_transform = "Standard"
scene.view_settings.exposure = -0.8
# Thin outlines (Freestyle): edges read on a near-white page at any size.
scene.render.use_freestyle = True
scene.render.line_thickness_mode = "ABSOLUTE"
scene.render.line_thickness = max(1.0, width / 800 * 1.1)
lineset = scene.view_layers[0].freestyle_settings.linesets[0]
lineset.select_by_visibility = True
lineset.select_silhouette = True
lineset.select_border = True
lineset.select_crease = False
if lineset.linestyle is None:
    lineset.linestyle = bpy.data.linestyles.new("outline")
lineset.linestyle.color = (0.09, 0.094, 0.11)
lineset.linestyle.alpha = 0.28
ground.hide_render = False
scene.render.resolution_x = width
scene.render.resolution_y = height
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"
scene.render.filepath = out
bpy.ops.render.render(write_still=True)
print("wrote", out)
