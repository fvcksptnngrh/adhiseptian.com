#!/usr/bin/env python3
"""Yamaha Aerox 155, slammed, in World GP 60th Anniversary colours, modelled in code from photos.

    pip install bpy pillow
    python build.py                        # writes aerox.blend and aerox.glb here
    python build.py --render previews      # also renders the preview views
    python build.py --plate "AB 1234 CD" --plate-date "01·30"
    python build.py --drop 0 --bar-drop 0  # ride height and handlebar height as in the photos

The GLB holds the nodes body, front_wheel, rear_wheel (origins on the axles) and
side_stand (folded up; set its rotation to zero to put it down), plus a looping
"roll" animation that turns both wheels once a second.

Metres, Z up, the bike faces +X, both tyres stand on Z = 0.  While modelling, the
rear axle is at x = 0; the finished bike is centred on its wheelbase.

The body panels are built on points triangulated from the photos: the five cameras
and the corners of the panels were solved together (wheelbase fixed at the stock
1.35 m), so the shape and the low stance are measured rather than guessed.  The
photos are not needed to build.

On top of that the owner asked for it lower still, without the air filter box,
and with "double Bi-LED, sipit" headlights: a masked lens, slim lit brows and a
ringed projector each side of the nose tip.  The right-hand side follows a second
set of references: a billet radiator guard, a billet arm and a Shijiro "CT RC"
style open exhaust, with the same shock as on the left.

The paint is Yamaha's World GP 60th Anniversary scheme, from a third set of
references: white panels with red speed blocks and yellow flashes, a red front
fender and gold wheels over a black lower body.  The graphics are drawn in code
(see Art) and packed into the GLB.

--drop (millimetres) lets the body down onto its wheels, the fork sliding up
through the clamps and the engine unit swinging about the rear axle, and
--bar-drop pushes the handlebar down onto the front of the body (less of it
leaves the bar standing on a covered stem); the bar is also a little shorter
than in the photos (BAR_CUT).  The rear shocks reach up under the tail panels.
"""
import argparse
import math
import os
import tempfile

import bpy  # must come first: it provides bmesh and mathutils
import bmesh
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import tessellate_polygon
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))

WHEELBASE = 1.35
# tyres and rims as (outer radius, width) and (flange radius, width)
FRONT_TYRE, FRONT_RIM = (0.250, 0.076), (0.201, 0.052)
REAR_TYRE, REAR_RIM = (0.257, 0.094), (0.204, 0.068)
FRONT_HUB = Vector((WHEELBASE, 0.0, FRONT_TYRE[0]))
REAR_HUB = Vector((0.0, 0.0, REAR_TYRE[0]))
RAKE = math.radians(26.5)
AXIS = Vector((-math.sin(RAKE), 0.0, math.cos(RAKE)))  # up the fork
BACK = Vector((-math.cos(RAKE), 0.0, -math.sin(RAKE)))  # from the fork towards the frame


def V(x, y, z):
    return Vector((x, y, z))


# ------------------------------------------------------------- measured points
# (x, y, z) on the left side (y >= 0), triangulated from the photos.

P = {
    # nose: black insert and the teal cowl beside it
    "v_tip": (1.446, 0.0, 0.557), "ins_tip": (1.371, 0.0, 0.659), "ins_side": (1.330, 0.063, 0.694),
    "ins_top": (1.229, 0.088, 0.791), "ins_c1": (1.292, 0.0, 0.752), "ins_c2": (1.208, 0.0, 0.810),
    "ins_c3": (1.165, 0.0, 0.800), "k1": (1.325, 0.130, 0.705), "k2": (1.226, 0.176, 0.773),
    "cowl_ftop": (1.207, 0.119, 0.802), "cowl_rtop": (1.058, 0.210, 0.786), "cowl_rear": (1.006, 0.212, 0.758),
    "cowl_mid": (1.145, 0.224, 0.695), "cowl_rlow": (1.261, 0.208, 0.669),
    # headlight and its light strip
    "drl_tip": (1.211, 0.211, 0.736), "drl_1": (1.300, 0.157, 0.669), "drl_2": (1.378, 0.081, 0.622),
    "hl_rlow": (1.330, 0.205, 0.634), "hl_low": (1.383, 0.106, 0.532), "hl_front": (1.419, 0.022, 0.560),
    "hl_inner": (1.441, 0.040, 0.582),
    # side wing and the blade behind its vent
    "wing_front": (1.430, 0.147, 0.537), "wing_ftop": (1.342, 0.264, 0.623), "wing_peak": (1.075, 0.240, 0.572),
    "vent_top": (1.148, 0.254, 0.546), "vent_mid": (1.044, 0.260, 0.408), "wing_rear": (1.006, 0.252, 0.385),
    "wing_heel": (1.048, 0.215, 0.143), "wing_toe": (1.111, 0.146, 0.086),
    "crease_a": (1.346, 0.260, 0.529), "crease_b": (1.165, 0.268, 0.482), "crease_c": (1.112, 0.262, 0.370),
    "well_a": (1.325, 0.162, 0.481), "well_b": (1.150, 0.149, 0.352), "well_c": (1.129, 0.184, 0.245),
    "lamp_front": (1.298, 0.180, 0.462), "lamp_rear": (1.226, 0.240, 0.411),
    "blade_top": (1.088, 0.262, 0.558), "blade_rear": (0.975, 0.250, 0.445), "blade_low": (0.989, 0.234, 0.382),
    # floor boards and belly
    "mat_front": (0.992, 0.192, 0.141), "mat_rear": (0.544, 0.201, 0.285), "belly_front": (1.042, 0.207, 0.118),
    "belly_rear": (0.656, 0.140, 0.093),
    # tail
    "teal_front": (0.476, 0.180, 0.559), "teal_kink": (0.276, 0.155, 0.729), "teal_tip": (-0.076, 0.040, 0.817),
    "teal_low": (0.231, 0.142, 0.633),
    "peg_top": (0.440, 0.225, 0.437), "peg_low": (0.538, 0.221, 0.362),
    # handlebar cover and screen
    "rim_low": (0.928, 0.0, 0.835), "rim_top": (1.022, 0.156, 0.933), "scr_top": (1.014, 0.114, 0.944),
    "visor_top": (1.004, 0.057, 0.988), "visor_low": (1.194, 0.0, 0.836),
}

# smooth curves fitted to the photos (Catmull-Rom control points)
DRL = [(1.449, 0.0, 0.557), (1.378, 0.081, 0.622), (1.300, 0.157, 0.669), (1.211, 0.211, 0.736)]
FENDER_TOP = [(1.580, 0.0, 0.398), (1.471, 0.0, 0.475), (1.370, 0.0, 0.512), (1.274, 0.0, 0.513), (1.189, 0.0, 0.486)]
FENDER_LOW = [(1.562, 0.036, 0.394), (1.473, 0.079, 0.420), (1.382, 0.089, 0.440), (1.287, 0.092, 0.430),
              (1.193, 0.085, 0.442)]
# the rear guard: its side edges (x, half width, z) and its spine
HUGGER = [(0.030, 0.108, 0.606), (-0.060, 0.106, 0.540), (-0.125, 0.092, 0.464), (-0.185, 0.078, 0.420),
          (-0.232, 0.052, 0.376), (-0.254, 0.014, 0.352)]
HUGGER_SPINE = [(0.030, 0.0, 0.662), (-0.050, 0.0, 0.641), (-0.112, 0.0, 0.595), (-0.172, 0.0, 0.508),
                (-0.224, 0.0, 0.428), (-0.260, 0.0, 0.356)]
# seat stations: x, top centre z, crease half width, crease z, bottom half width, bottom z
SEAT = [(0.832, 0.560, 0.030, 0.550, 0.040, 0.532), (0.805, 0.586, 0.052, 0.572, 0.066, 0.516),
        (0.760, 0.625, 0.061, 0.612, 0.080, 0.508), (0.700, 0.636, 0.080, 0.620, 0.101, 0.504),
        (0.600, 0.644, 0.109, 0.624, 0.136, 0.514), (0.520, 0.655, 0.137, 0.632, 0.152, 0.538),
        (0.450, 0.678, 0.160, 0.652, 0.167, 0.568), (0.390, 0.718, 0.162, 0.690, 0.163, 0.612),
        (0.325, 0.761, 0.158, 0.737, 0.156, 0.660), (0.250, 0.777, 0.136, 0.761, 0.142, 0.722),
        (0.160, 0.791, 0.096, 0.777, 0.108, 0.748), (0.060, 0.803, 0.058, 0.790, 0.068, 0.776),
        (0.030, 0.800, 0.030, 0.790, 0.040, 0.778)]


# outlines and feature lines that run in one sweep through several of the points
EDGE_DRL = ("v_tip", "drl_2", "drl_1", "drl_tip")
EDGE_LENS = ("hl_front", "hl_low", "hl_rlow", "drl_tip")
EDGE_INSERT = ("ins_tip", "ins_side", "ins_top")
EDGE_RIDGE = ("ins_side", "k1", "k2", "cowl_rtop")
EDGE_WING_TOP = ("wing_front", "wing_ftop", "wing_peak")
EDGE_WING_RIDGE = ("wing_front", "crease_a", "crease_b", "vent_top")
EDGE_TAIL_TOP = ("teal_front", "teal_kink", (0.085, 0.112, 0.778), "teal_tip")
EDGE_TAIL_LOW = ("teal_front", "teal_low", (0.062, 0.122, 0.712), (-0.090, 0.072, 0.784))


def p(name):
    return Vector(P[name])


# ------------------------------------------------------------------ textures

def font(size):
    return ImageFont.load_default(size=size)


def carbon_image(size=256, cell=16):
    image = Image.new("RGB", (size, size), (26, 27, 29))
    d = ImageDraw.Draw(image)
    for i in range(size // cell):
        for j in range(size // cell):
            x, y = i * cell, j * cell
            if (i + j) % 4 < 2:
                for k in range(0, cell, 4):
                    d.line([(x + k + 1, y), (x + k + 1, y + cell - 1)], fill=(56, 58, 62), width=2)
            else:
                for k in range(0, cell, 4):
                    d.line([(x, y + k + 1), (x + cell - 1, y + k + 1)], fill=(40, 41, 44), width=2)
    return image


def plate_image(number, date, w=500, h=250):
    """A white Indonesian motorcycle plate with black lettering."""
    image = Image.new("RGB", (w, h), (232, 232, 228))
    d = ImageDraw.Draw(image)
    d.rounded_rectangle([6, 6, w - 7, h - 7], radius=14, outline=(20, 20, 22), width=5)

    def write(text, x, y, size, room):
        f = font(size)
        while f.getlength(text) > room and size > 10:
            size -= 4
            f = font(size)
        d.text((x, y), text, font=f, anchor="mm", fill=(22, 22, 24), stroke_width=max(1, size // 30),
               stroke_fill=(22, 22, 24))

    write(number, w / 2, h * 0.36, 130, w - 50)
    write(date, w * 0.68, h * 0.76, 66, w * 0.5)
    return image


def mesh_image(size=64):
    """Radiator core: bright diamond wire over a dark ground."""
    image = Image.new("RGB", (size, size), (24, 25, 28))
    d = ImageDraw.Draw(image)
    for k in range(-size, 2 * size, 16):
        d.line([(k, 0), (k + size, size)], fill=(160, 164, 170), width=2)
        d.line([(k, size), (k + size, 0)], fill=(160, 164, 170), width=2)
    return image


def burnt_image(w=16, h=256):
    """Heat colours of a titanium end cone, from the neck (bottom of the picture) to the lip (top)."""
    stops = [(0.0, (140, 128, 112)), (0.10, (52, 72, 160)), (0.24, (58, 122, 212)), (0.38, (108, 66, 150)),
             (0.52, (168, 112, 64)), (0.68, (200, 168, 106)), (0.80, (142, 80, 112)), (0.90, (72, 60, 142)),
             (1.0, (34, 62, 150))]
    column = Image.new("RGB", (1, h))
    for row in range(h):
        t = 1 - row / (h - 1)
        (a, ca), (b, cb) = next((u, v) for u, v in zip(stops, stops[1:]) if t <= v[0])
        k = (t - a) / (b - a)
        column.putpixel((0, row), tuple(round(x * (1 - k) + y * k) for x, y in zip(ca, cb)))
    return column.resize((w, h))


def badge_image(w=440, h=126):
    """The maker's plate on the silencer."""
    image = Image.new("RGB", (w, h), (192, 194, 196))
    d = ImageDraw.Draw(image)
    d.rounded_rectangle([9, 9, w - 10, h - 10], radius=26, fill=(20, 22, 32))
    d.text((w / 2, h * 0.40), "SHIJIRO", font=font(72), anchor="mm", fill=(234, 236, 240), stroke_width=3,
           stroke_fill=(234, 236, 240))
    d.line([(52, h * 0.66), (w - 52, h * 0.66)], fill=(196, 40, 40), width=5)
    d.text((w / 2, h * 0.80), "T I T A N I U M", font=font(21), anchor="mm", fill=(128, 178, 236), stroke_width=1,
           stroke_fill=(128, 178, 236))
    return image.transform((w, h), Image.Transform.AFFINE, (1, 0.16, -0.08 * h, 0, 1, 0),
                           resample=Image.Resampling.BICUBIC, fillcolor=(192, 194, 196))


# -------------------------------------------------------------------- livery
# White, red and yellow, after the World GP 60th Anniversary scheme.  The shapes were traced from a side photo
# and projected onto the panels, so they are given here in metres of the model (before the drop).

PEARL, RED, YELLOW, INK = (236, 234, 228), (194, 16, 32), (245, 180, 8), (18, 18, 21)


class Art:
    """The paint of one group of panels, drawn in model metres as seen from one side: u along the bike, v up."""

    def __init__(self, u, v, left=False, density=2200):
        (self.u0, self.u1), (self.v0, self.v1), self.left, self.k = u, v, left, density
        size = round((self.u1 - self.u0) * density), round((self.v1 - self.v0) * density)
        self.image = Image.new("RGB", size, PEARL)
        self.d = ImageDraw.Draw(self.image)
        self.material = None  # made by Materials from the finished picture

    def uv(self, u, v):
        """Where (u, v) lies on the picture, 0..1.  Seen from the left, the front of the bike is on the left."""
        t = (u - self.u0) / (self.u1 - self.u0)
        return (1 - t if self.left else t), (v - self.v0) / (self.v1 - self.v0)

    def px(self, q):
        s, t = self.uv(*q)
        return s * self.image.width, (1 - t) * self.image.height

    def area(self, points, colour):
        self.d.polygon([self.px(q) for q in points], fill=colour)

    def line(self, points, width, colour=INK):
        self.d.line([self.px(q) for q in points], fill=colour, width=round(width * self.k), joint="curve")

    def write(self, text, at, towards, height, length, colour, weight=0.0, slant=0.0):
        """Lettering centred on `at`, along the line to `towards`, `height` tall and `length` long."""
        f, stroke = font(160), round(160 * weight)
        x0, y0, x1, y1 = f.getbbox(text, stroke_width=stroke)
        word = Image.new("L", (x1 - x0, y1 - y0))
        ImageDraw.Draw(word).text((-x0, -y0), text, font=f, fill=255, stroke_width=stroke, stroke_fill=255)
        w, h = round(length * self.k), round(height * self.k)
        word = word.resize((w, h), Image.Resampling.LANCZOS)
        lean = round(slant * h)
        word = word.transform((w + lean, h), Image.Transform.AFFINE, (1, slant, -lean, 0, 1, 0),
                              resample=Image.Resampling.BICUBIC)
        (ax, ay), (bx, by) = self.px(at), self.px(towards)
        if bx < ax:  # always read from left to right
            bx, by = 2 * ax - bx, 2 * ay - by
        word = word.rotate(math.degrees(math.atan2(ay - by, bx - ax)), resample=Image.Resampling.BICUBIC, expand=True)
        self.image.paste(colour, (round(ax - word.width / 2), round(ay - word.height / 2)), word)


def nose_art():
    """The cowl over the lamps, seen from above the side: a yellow flash each side of the black insert."""
    art = Art((0.98, 1.47), (0.36, 0.60))
    art.area([(1.084, 0.503), (1.153, 0.537), (1.228, 0.533), (1.287, 0.529), (1.335, 0.522), (1.333, 0.502),
              (1.303, 0.479), (1.240, 0.485), (1.167, 0.494)], YELLOW)
    art.line([(1.086, 0.498), (1.167, 0.487), (1.240, 0.478), (1.303, 0.472), (1.342, 0.496)], 0.0050)
    art.line([(1.020, 0.476), (1.073, 0.461), (1.131, 0.437), (1.186, 0.420), (1.240, 0.409)], 0.0045)
    return art


def wing_art(left):
    """The side panel by the front wheel: a red band with the maker's name and two speed blocks behind it."""
    art = Art((0.93, 1.47), (0.05, 0.67), left)
    art.line([(1.165, 0.572), (1.238, 0.589), (1.299, 0.596), (1.352, 0.599), (1.383, 0.576), (1.412, 0.542)], 0.0055)

    def top(x):
        return 0.4717 - 0.15 * (x - 1.128)

    def low(x):
        return 0.4241 - 0.32 * (x - 1.088)

    def slanted(back, edge):
        """x where the line `back` behind the band's rear edge meets edge(x)."""
        x = 1.108
        for _ in range(20):
            x = 1.088 - back + 0.84 * (edge(x) - 0.4241)
        return x

    def block(back, front):
        corners = [(slanted(back, top), top), (slanted(front, top), top), (slanted(front, low), low),
                   (slanted(back, low), low)]
        art.area([(x, edge(x)) for x, edge in corners], RED)

    art.area([(x, top(x)) for x in (1.128, 1.18, 1.23, 1.31)] + [(x, low(x)) for x in (1.22, 1.17, 1.13, 1.088)],
             RED)
    block(0.050, 0.012)
    block(0.108, 0.062)
    for edge, away in ((top, 0.011), (low, -0.011)):
        art.line([(x, edge(x) + away) for x in (slanted(0.108, edge), 1.13, 1.18, 1.23, 1.30)], 0.0042)
    art.write("YAMAHA", (1.166, 0.4285), (1.266, 0.4095), 0.023, 0.090, PEARL, weight=0.035, slant=0.22)
    art.write("WORLD GP 60th ANNIVERSARY", (1.134, 0.3832), (1.234, 0.3562), 0.0075, 0.112, INK, weight=0.02,
              slant=0.18)
    return art


def tail_art():
    """The panel beside the pillion seat: a row of red blocks under a pinstripe."""
    art = Art((-0.12, 0.50), (0.54, 0.83))
    art.line([(0.114, 0.710), (0.187, 0.684), (0.254, 0.663), (0.303, 0.645), (0.360, 0.625), (0.405, 0.602)], 0.0045)
    for block in (((0.137, 0.688), (0.173, 0.676), (0.170, 0.665), (0.149, 0.671)),
                  ((0.179, 0.674), (0.231, 0.658), (0.225, 0.641), (0.178, 0.657)),
                  ((0.238, 0.654), (0.293, 0.638), (0.287, 0.618), (0.233, 0.636)),
                  ((0.301, 0.635), (0.358, 0.615), (0.355, 0.597), (0.297, 0.616)),
                  ((0.367, 0.608), (0.399, 0.589), (0.397, 0.583), (0.363, 0.592))):
        art.area(block, RED)
    return art


def paint(ob, right, left=None, coords=lambda q: (q.x, q.z)):
    """Lay the livery on a panel: a picture for each side of the bike, or one that serves both."""
    me = ob.data
    arts = [right, left] if left else [right]
    me.materials.clear()
    for art in arts:
        me.materials.append(art.material)
    layer = me.uv_layers.get("UVMap") or me.uv_layers.new(name="UVMap")
    for poly in me.polygons:
        side = 1 if left and poly.center.y > 0 else 0
        poly.material_index = side
        for i in poly.loop_indices:
            layer.uv[i].vector = arts[side].uv(*coords(me.vertices[me.loops[i].vertex_index].co))


def seat_badge_image(w=260, h=110):
    """The red anniversary mark on the pillion seat, on the seat's own colour."""
    image = Image.new("RGB", (w, h), (21, 22, 25))
    d = ImageDraw.Draw(image)
    d.text((w / 2, h * 0.42), "60th", font=font(64), anchor="mm", fill=(196, 24, 44), stroke_width=2,
           stroke_fill=(196, 24, 44))
    d.line([(40, h * 0.80), (w - 40, h * 0.80)], fill=(196, 24, 44), width=8)
    return image


# ----------------------------------------------------------------- materials

def linear(hex_rgb):
    out = []
    for i in (0, 2, 4):
        c = int(hex_rgb[i:i + 2], 16) / 255
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return out


def material(name, rgb, metal=0.0, rough=0.4, coat=0.0, glow=None):
    m = bpy.data.materials.new(name)
    if not m.node_tree:  # Blender 4.x
        m.use_nodes = True
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*linear(rgb), 1)
    bsdf.inputs["Metallic"].default_value = metal
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Coat Weight"].default_value = coat
    if glow:
        bsdf.inputs["Emission Color"].default_value = (*linear(glow[0]), 1)
        bsdf.inputs["Emission Strength"].default_value = glow[1]
    return m


def textured(name, image, folder, metal=0.0, rough=0.4, coat=0.0, extension="EXTEND"):
    path = os.path.join(folder, name.replace(" ", "_") + ".png")
    image.save(path, optimize=True)
    m = material(name, "ffffff", metal, rough, coat)
    nodes, links = m.node_tree.nodes, m.node_tree.links
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(path)
    tex.image.pack()
    tex.extension = extension
    links.new(tex.outputs["Color"], nodes["Principled BSDF"].inputs["Base Color"])
    return m


class Materials:
    def __init__(self, tex_dir, plate, plate_date):
        self.gloss = material("gloss black paint", "08090a", rough=0.14, coat=1.0)
        self.black = material("satin black paint", "0b0b0d", rough=0.42, coat=0.15)
        self.racing = material("racing red paint", "c21020", metal=0.1, rough=0.2, coat=1.0)
        self.rim = material("gold alloy", "c6a25c", metal=1.0, rough=0.25)
        self.matte = material("matte black plastic", "121314", rough=0.52)
        self.lining = material("inner lining", "0a0a0b", rough=0.75)
        self.seat = material("seat fabric", "151619", rough=0.82)
        self.stitch = material("seat stitching", "45474c", rough=0.7)
        self.rubber = material("rubber", "0d0d0e", rough=0.86)
        self.tyre = material("tyre rubber", "101011", rough=0.72)
        self.polished = material("polished alloy", "d3d1cb", metal=1.0, rough=0.16)
        self.chrome = material("chrome", "e2e1dc", metal=1.0, rough=0.07)
        self.alu = material("cast alloy", "8e8d89", metal=0.9, rough=0.45)
        self.engine = material("engine black", "19191b", metal=0.4, rough=0.46)
        self.frame = material("frame black", "0c0c0e", metal=0.3, rough=0.25, coat=0.5)
        self.lens = material("headlight mask", "07090c", metal=0.3, rough=0.05, coat=1.0)
        self.guide = material("lit light guide", "eef4ff", rough=0.25, coat=1.0, glow=("eaf2ff", 1.0))
        self.biled = material("Bi-LED lens", "a9c0da", metal=0.7, rough=0.02, coat=1.0, glow=("cfe0ff", 0.3))
        self.smoke = material("smoked lamp lens", "565b61", metal=0.6, rough=0.1, coat=1.0)
        self.visor = material("smoked screen", "05070a", metal=0.0, rough=0.2, coat=0.2)
        self.visor.node_tree.nodes["Principled BSDF"].inputs["Specular IOR Level"].default_value = 0.22
        self.gauge = material("instrument glass", "8b959b", metal=0.55, rough=0.08, coat=1.0)
        self.red = material("tail light lens", "7a0a12", metal=0.35, rough=0.06, coat=1.0)
        self.reflector = material("red reflector", "a80c13", rough=0.14, coat=1.0)
        self.dark = material("holes", "040404", rough=0.9)
        self.blue = material("blue badge", "1d55a8", metal=0.3, rough=0.3, coat=0.8)
        self.gold = material("logo gold", "b79c66", metal=1.0, rough=0.28)
        self.spring = material("spring black", "111214", metal=0.7, rough=0.3)
        self.billet = material("billet aluminium", "d8d9dc", metal=1.0, rough=0.23)
        self.anodized = material("anodised blue", "1b5fd0", metal=1.0, rough=0.2)
        self.stainless = material("brushed stainless", "c4c0b7", metal=1.0, rough=0.3)
        self.heat = material("heat tinted stainless", "9a795a", metal=1.0, rough=0.27)
        self.weld = material("weld bronze", "b58a4a", metal=1.0, rough=0.3)
        self.core = textured("radiator mesh", mesh_image(), tex_dir, metal=0.6, rough=0.45, extension="REPEAT")
        self.titanium = textured("burnt titanium", burnt_image(), tex_dir, metal=0.95, rough=0.2)
        self.badge = textured("silencer badge", badge_image(), tex_dir, metal=0.4, rough=0.3, coat=0.5)
        self.carbon = textured("carbon fibre", carbon_image(), tex_dir, metal=0.3, rough=0.22, coat=1.0,
                               extension="REPEAT")
        self.plate = textured("number plate", plate_image(plate, plate_date), tex_dir, rough=0.35, coat=0.3)
        self.seat_badge = textured("seat badge", seat_badge_image(), tex_dir, rough=0.7)
        self.nose_art, self.tail_art = nose_art(), tail_art()
        self.wing_right, self.wing_left = wing_art(False), wing_art(True)
        for name, art in (("nose livery", self.nose_art), ("tail livery", self.tail_art),
                          ("right wing livery", self.wing_right), ("left wing livery", self.wing_left)):
            art.material = textured(name, art.image, tex_dir, metal=0.1, rough=0.22, coat=1.0)


# ------------------------------------------------------------------ geometry

MODEL = None  # collection every part is linked into
WHEELS = {}  # node name -> (hub, parts that spin with it)
STAND = []  # parts of the side stand
EXTRA_DROP = 0.055  # default for --drop: this much lower than in the photos
EXTRA_BAR_DROP = 0.028  # default for --bar-drop: how much closer to the body the handlebar comes (< 0: higher)
BAR_CUT = 0.044  # taken off each side of the handlebar, so the switches sit against its cover
BAR_FLUSH = 0.078  # the --bar-drop at which the handlebar cover sits right on the nose
DROP = 0.0  # how far the body sits below where it was in the photos (build() sets it)
BAR_DROP = 0.0  # how much further the handlebar sits down on the body (build() sets it)

STAND_PIVOT = V(0.62, 0.150, 0.168)  # at photo height; it goes down with the body
STAND_FOOT = V(0.66, 0.300, 0.010)
ENGINE_PIVOT_X = 0.515  # where the engine unit hangs on the frame


def added_since(before):
    return [o for o in MODEL.objects if o not in before]


def sprung(before, extra=0.0):
    """Let everything added since `before` down with the body (and `extra` further)."""
    for ob in added_since(before):
        ob.location.z -= DROP + extra


def swing():
    """The turn about the rear axle that lets the engine pivot down by DROP."""
    return (Matrix.Translation(REAR_HUB) @ Matrix.Rotation(math.asin(DROP / ENGINE_PIVOT_X), 4, "Y")
            @ Matrix.Translation(-REAR_HUB))


def swung(before):
    """Swing the engine unit added since `before`."""
    bpy.context.view_layer.update()
    turn = swing()
    for ob in added_since(before):
        ob.matrix_world = turn @ ob.matrix_world


def clear_of_tyre(q, hub, size, gap):
    """Push a point of a panel out of a tyre's way."""
    radius, width = size
    share = min(1.0, max(0.0, (width / 2 + 0.045 - abs(q.y)) / 0.03))
    d = V(q.x - hub.x, 0.0, q.z - hub.z)
    room = radius + gap
    return q if d.length >= room or not share else q + d.normalized() * (room - d.length) * share


def link_mesh(name, me, sharp=38):
    me.shade_smooth()
    me.set_sharp_from_angle(angle=math.radians(sharp))
    ob = bpy.data.objects.new(name, me)
    MODEL.objects.link(ob)
    return ob


def mesh_object(name, verts, faces, mats, face_mats=None, face_uvs=None, sharp=38, recalc=True):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in verts], [], faces)
    for m in mats if isinstance(mats, (list, tuple)) else [mats]:
        me.materials.append(m)
    if face_mats:
        for poly, index in zip(me.polygons, face_mats):
            poly.material_index = index
    if face_uvs:
        layer = me.uv_layers.new(name="UVMap")
        for poly, uvs in zip(me.polygons, face_uvs):
            for loop, uv in zip(poly.loop_indices, uvs):
                layer.uv[loop].vector = uv
    if recalc:
        bm = bmesh.new()
        bm.from_mesh(me)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(me)
        bm.free()
    return link_mesh(name, me, sharp)


def bevelled(ob, width, angle=32, segments=2):
    mod = ob.modifiers.new("bevel", "BEVEL")
    mod.width, mod.segments, mod.limit_method = width, segments, "ANGLE"
    mod.angle_limit = math.radians(angle)
    return ob


def orient(verts, tris, inward):
    """Make neighbouring triangles agree, then turn every connected sheet outwards."""
    edges = {}
    for t, f in enumerate(tris):
        for a, b in zip(f, f[1:] + f[:1]):
            edges.setdefault(frozenset((a, b)), []).append(t)
    done = [False] * len(tris)
    for seed in range(len(tris)):
        if done[seed]:
            continue
        done[seed] = True
        sheet, todo = [seed], [seed]
        while todo:
            t = todo.pop()
            for a, b in zip(tris[t], tris[t][1:] + tris[t][:1]):
                found = edges[frozenset((a, b))]
                if len(found) != 2:
                    continue
                other = found[0] + found[1] - t
                if done[other]:
                    continue
                g = tris[other]
                if (a, b) in zip(g, g[1:] + g[:1]):  # the same way round: they disagree
                    tris[other] = g[::-1]
                done[other] = True
                sheet.append(other)
                todo.append(other)
        score = 0.0
        for t in sheet:
            a, b, c = (verts[i] for i in tris[t])
            middle = (a + b + c) / 3
            score += (b - a).cross(c - a).dot(middle - inward(middle))
        if score < 0:
            for t in sheet:
                tris[t] = tris[t][::-1]


def fair_surface(verts, tris, loose, creases, sharp, n=6, crown=0.0, hold=1500.0):
    """Fill flat triangles with a smooth surface close to their corners.

    Outline edges, the listed creases and folds sharper than `sharp` degrees stay
    straight and crisp.  Everywhere else a finer mesh is relaxed until its
    curvature varies as little as it can: a thin plate, drawn towards the corner
    points (not those in `loose`) with the strength `hold`, so that a point
    measured a few millimetres out does not leave a dent.  crown puffs the middle
    of each region out by up to that much.  Returns (verts, triangles, hard edges).
    """
    normal_of = [(verts[b] - verts[a]).cross(verts[c] - verts[a]).normalized() for a, b, c in tris]
    edges = {}
    for t, f in enumerate(tris):
        for a, b in zip(f, f[1:] + f[:1]):
            edges.setdefault(frozenset((a, b)), []).append(t)
    limit = math.cos(math.radians(sharp))
    hard = {e for e, found in edges.items()
            if len(found) != 2 or e in creases or normal_of[found[0]].dot(normal_of[found[1]]) < limit}

    out, index, fine, out_hard, crisp, pinned = [], {}, [], set(), set(), set()

    def vid(t, i, j):
        """Point (i, j) of triangle t; named by what it lies on, so neighbours share it exactly."""
        f = tris[t]
        weights = [(f[k], w) for k, w in enumerate((n - i - j, i, j)) if w]
        key = tuple(sorted(weights)) if len(weights) < 3 else (t, i, j)
        if key not in index:
            index[key] = len(out)
            out.append(sum((verts[v] * (w / n) for v, w in weights), Vector()))
        return index[key]

    for t, f in enumerate(tris):
        at = {(i, j): vid(t, i, j) for i in range(n + 1) for j in range(n + 1 - i)}
        for i in range(n):
            for j in range(n - i):
                fine.append([at[(i, j)], at[(i + 1, j)], at[(i, j + 1)]])
                if i + j < n - 1:
                    fine.append([at[(i + 1, j)], at[(i + 1, j + 1)], at[(i, j + 1)]])
        for ka, kb, path in ((0, 1, [(k, 0) for k in range(n + 1)]), (1, 2, [(n - k, k) for k in range(n + 1)]),
                             (2, 0, [(0, n - k) for k in range(n + 1)])):
            if frozenset((f[ka], f[kb])) in hard:
                crisp |= {at[q] for q in path}
                out_hard |= {frozenset((at[u], at[w])) for u, w in zip(path, path[1:])}
        pinned |= {at[q] for q, v in zip(((0, 0), (n, 0), (0, n)), f) if v not in loose}

    # the Laplacian of the flat mesh (cotangent weights), scaled by the area around each point
    count = len(out)
    x = np.array([tuple(q) for q in out])
    stiff, area = np.zeros((count, count)), np.full(count, 1e-12)
    for f in fine:
        for k in range(3):
            i, j, o = f[k], f[(k + 1) % 3], f[(k + 2) % 3]
            u, v = x[i] - x[o], x[j] - x[o]
            double = np.linalg.norm(np.cross(u, v))
            weight = 0.5 * u.dot(v) / max(double, 1e-12)
            stiff[i, j] -= weight
            stiff[j, i] -= weight
            stiff[i, i] += weight
            stiff[j, j] += weight
            area[o] += double / 6
    lap = stiff / np.sqrt(area)[:, None]
    inside = [i for i in range(count) if i not in crisp]
    fixed = sorted(crisp)
    if inside:
        near = lap[np.ix_(inside, inside)]
        weight = np.array([hold if i in pinned else 0.0 for i in inside])
        x[inside] = np.linalg.solve(near.T @ near + np.diag(weight),
                                    weight[:, None] * x[inside] - near.T @ (lap[np.ix_(inside, fixed)] @ x[fixed]))
    if crown and inside:
        height = np.zeros(count)
        height[inside] = np.linalg.solve(stiff[np.ix_(inside, inside)], area[inside])
        normals = np.zeros((count, 3))
        for a, b, c in fine:
            normals[[a, b, c]] += np.cross(x[b] - x[a], x[c] - x[a])
        normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
        x += normals * (height / height.max())[:, None] * crown
    return [Vector(q) for q in x], fine, out_hard


def skin(name, faces, mat, thick=0.004, mirror=True, bevel=0.0016, core=None, sharp=34, uv=None, creases=(),
         fine=6, crown=0.0, curves=()):
    """A thin panel over faces given as lists of points or point names.

    The sheet is faired (see fair_surface), turned to look away from the middle of
    the bike and given a thickness inwards.  mirror adds the right-hand copy;
    creases are pairs of points whose edge stays crisp, and the edges between
    successive points of each of the curves bow along a spline.
    """
    def pt(q):
        return p(q) if isinstance(q, str) else Vector(q)

    def key(q):
        return (round(q.x, 4), round(q.y, 4), round(q.z, 4))

    between, steps = {}, 5
    for curve in curves:
        ctrl = [pt(q) for q in curve]
        dense, _ = spline(ctrl, [0] * len(ctrl), steps)
        for i, (a, b) in enumerate(zip(ctrl, ctrl[1:])):
            part = dense[i * steps + 1:(i + 1) * steps]
            between[key(a), key(b)], between[key(b), key(a)] = part, part[::-1]

    def chain(f, closed=True):
        out = []
        for a, b in zip(f, f[1:] + f[:1] if closed else f[1:]):
            out += [a] + between.get((key(a), key(b)), [])
        return out if closed else out + [f[-1]]

    polys = [chain([pt(q) for q in f]) for f in faces]
    lines = []
    for a, b in creases:
        run = chain([pt(a), pt(b)], closed=False)
        lines += list(zip(run, run[1:]))
    if mirror:
        polys += [[V(q.x, -q.y, q.z) for q in reversed(f)] for f in polys
                  if any(abs(q.y) > 1e-6 for q in f)]
        lines += [(V(a.x, -a.y, a.z), V(b.x, -b.y, b.z)) for a, b in lines]
    verts, index, out, loose = [], {}, [], set()

    def vid(q):
        key = (round(q.x, 4), round(q.y, 4), round(q.z, 4))
        if key not in index:
            index[key] = len(verts)
            verts.append(q.copy())
        return index[key]

    for f in polys:
        ids = []
        for q in f:
            i = vid(q)
            if i not in ids:
                ids.append(i)
        if len(ids) < 3:
            continue
        if len(ids) > 4:  # fan from the middle, which is free to settle
            c = len(verts)
            verts.append(sum((verts[i] for i in ids), Vector()) / len(ids))
            loose.add(c)
            out += [[ids[i], ids[(i + 1) % len(ids)], c] for i in range(len(ids))]
        elif len(ids) == 4:
            a, b, c, d = ids
            if (verts[a] - verts[c]).length <= (verts[b] - verts[d]).length:
                out += [[a, b, c], [a, c, d]]
            else:
                out += [[a, b, d], [b, c, d]]
        else:
            out.append(ids)

    for part in between.values():
        for q in part:
            for r in (q, V(q.x, -q.y, q.z)):
                if key(r) in index:
                    loose.add(index[key(r)])
    orient(verts, out, lambda q: Vector(core) if core else V(min(1.2, max(0.0, q.x - 0.14)), 0.0, 0.47))
    crease_ids = {frozenset((vid(a), vid(b))) for a, b in lines}
    verts, out, hard = fair_surface(verts, out, loose, crease_ids, sharp, fine, crown)

    n = len(verts)
    normals = [Vector() for _ in range(n)]
    for f in out:
        a, b, c = verts[f[0]], verts[f[1]], verts[f[2]]
        nrm = (b - a).cross(c - a)
        for i in f:
            normals[i] += nrm
    inner = [verts[i] - (normals[i].normalized() if normals[i].length else V(0, 0, 0)) * thick for i in range(n)]
    faces_out = [list(f) for f in out] + [[i + n for i in reversed(f)] for f in out]
    edges = {}
    for f in out:
        for a, b in zip(f, f[1:] + f[:1]):
            edges.setdefault(frozenset((a, b)), []).append((a, b))
    for found in edges.values():
        if len(found) == 1:
            a, b = found[0]
            faces_out.append([b, a, a + n, b + n])
    uvs = None
    if uv:
        uvs = [[uv((verts + inner)[i]) for i in f] for f in faces_out]
    ob = mesh_object(name, verts + inner, faces_out, mat, face_uvs=uvs, sharp=60, recalc=False)
    flags = ob.data.attributes.get("sharp_edge") or ob.data.attributes.new("sharp_edge", "BOOLEAN", "EDGE")
    for edge in ob.data.edges:
        a, b = edge.vertices
        if frozenset((a % n, b % n)) in hard or (a < n) != (b < n):
            flags.data[edge.index].value = True
    if bevel:
        bevelled(ob, bevel, 50)
    return ob


def spline(pts, radii, n):
    q = [pts[0]] + pts + [pts[-1]]
    q[0] = 2 * pts[0] - pts[1]
    q[-1] = 2 * pts[-1] - pts[-2]
    out, rad = [], []
    for i in range(len(pts) - 1):
        p0, p1, p2, p3 = q[i:i + 4]
        for k in range(n):
            t = k / n
            out.append(0.5 * (2 * p1 + (p2 - p0) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                              + (3 * p1 - p0 - 3 * p2 + p3) * t ** 3))
            rad.append(radii[i] + (radii[i + 1] - radii[i]) * t)
    return out + [pts[-1]], rad + [radii[-1]]


def curve_points(ctrl, n):
    """n + 1 points spread evenly by parameter along a Catmull-Rom curve."""
    dense, _ = spline([Vector(c) for c in ctrl], [0] * len(ctrl), 40)
    return [dense[round(i * (len(dense) - 1) / n)] for i in range(n + 1)]


def tube(name, points, radius, mat, sides=14, smooth=0, squash=1.0):
    pts = [Vector(q) for q in points]
    radii = list(radius) if isinstance(radius, (list, tuple)) else [radius] * len(pts)
    if smooth:
        pts, radii = spline(pts, radii, smooth)
    verts, normal = [], None
    for i, q in enumerate(pts):
        t = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        normal = t.orthogonal() if normal is None else normal - t * normal.dot(t)
        normal.normalize()
        binormal = t.cross(normal)
        for k in range(sides):
            a = 2 * math.pi * k / sides
            verts.append(q + (normal * math.cos(a) + binormal * math.sin(a) * squash) * radii[i])
    faces = []
    for i in range(len(pts) - 1):
        for k in range(sides):
            a, b = i * sides + k, i * sides + (k + 1) % sides
            faces.append([a, b, b + sides, a + sides])
    faces.append(list(range(sides))[::-1])
    faces.append(list(range((len(pts) - 1) * sides, len(pts) * sides)))
    return mesh_object(name, verts, faces, mat, sharp=45)


def cyl(name, a, b, r, mat, r2=None, sides=20):
    return tube(name, [a, b], [r, r if r2 is None else r2], mat, sides)


def revolve(name, profile, centre, mat, seg=96, closed=True, displace=None, sharp=38):
    """Spin a (radius, y) profile round an axle along Y through centre."""
    m = len(profile)
    verts = []
    for i in range(seg):
        a = 2 * math.pi * i / seg
        for r, y in profile:
            if displace:
                r += displace(i, r, y)
            verts.append((centre[0] + r * math.cos(a), centre[1] + y, centre[2] + r * math.sin(a)))
    faces = []
    for i in range(seg):
        k = (i + 1) % seg
        for j in range(m if closed else m - 1):
            jj = (j + 1) % m
            faces.append([i * m + j, k * m + j, k * m + jj, i * m + jj])
    return mesh_object(name, verts, faces, mat, sharp=sharp)


def lathe(name, centre, axis, profile, mat, seg=48, sharp=38):
    """Spin a (radius, distance along axis) profile round any axis."""
    axis = Vector(axis).normalized()
    e1 = axis.orthogonal().normalized()
    e2 = axis.cross(e1)
    m = len(profile)
    verts = []
    for i in range(seg):
        a = 2 * math.pi * i / seg
        d = e1 * math.cos(a) + e2 * math.sin(a)
        verts += [Vector(centre) + axis * t + d * r for r, t in profile]
    faces = [[i * m + j, (i + 1) % seg * m + j, (i + 1) % seg * m + j + 1, i * m + j + 1]
             for i in range(seg) for j in range(m - 1)]
    return mesh_object(name, verts, faces, mat, sharp=sharp)


def from_bmesh(name, bm, mat, centre, rot):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    ob = link_mesh(name, me, 40)
    ob.location, ob.rotation_euler = centre, rot
    return ob


def box(name, centre, size, mat, rot=(0, 0, 0), bevel=0.005):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    bmesh.ops.scale(bm, vec=size, verts=bm.verts)
    if bevel:
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=bevel, segments=3, affect="EDGES", profile=0.5)
    return from_bmesh(name, bm, mat, centre, rot)


def beam(name, a, b, width, height, mat, bevel=0.004):
    """A box whose length runs from a to b."""
    a, b = Vector(a), Vector(b)
    d = b - a
    return box(name, (a + b) / 2, (d.length, width, height), mat, d.to_track_quat("X", "Z").to_euler(), bevel)


def ellipsoid(name, centre, radii, mat, rot=(0, 0, 0), seg=24):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=seg, v_segments=seg // 2, radius=1)
    bmesh.ops.scale(bm, vec=radii, verts=bm.verts)
    return from_bmesh(name, bm, mat, centre, rot)


def spring(name, a, b, radius, wire, turns, mat):
    a, b = Vector(a), Vector(b)
    axis = b - a
    e1 = axis.orthogonal().normalized()
    e2 = axis.normalized().cross(e1)
    n = int(turns * 16)
    pts = []
    for i in range(n + 1):
        angle = 2 * math.pi * turns * i / n
        pts.append(a + axis * (i / n) + (e1 * math.cos(angle) + e2 * math.sin(angle)) * radius)
    tube(name, pts, wire, mat, sides=8)


def prism(name, poly, y, thickness, mat, bevel=0.0025):
    """A side-view (x, z) outline pushed out to a thickness along Y."""
    n = len(poly)
    verts = [(x, y + d, z) for d in (-thickness / 2, thickness / 2) for x, z in poly]
    faces = [list(range(n)), list(range(n, 2 * n))[::-1]]
    faces += [[i, i + n, (i + 1) % n + n, (i + 1) % n] for i in range(n)]
    ob = mesh_object(name, verts, faces, mat, sharp=35)
    if bevel:
        bevelled(ob, bevel, 35)
    return ob


def plate(name, outline, holes, y, thickness, mat, bevel=0.0025):
    """A flat machined part: a side-view (x, z) outline with holes cut through, `thickness` along Y."""
    loops = [outline] + list(holes)
    flat = [q for loop in loops for q in loop]
    tris = tessellate_polygon([[Vector((x, z, 0.0)) for x, z in loop] for loop in loops])
    n = len(flat)
    verts = [(x, y + d, z) for d in (-thickness / 2, thickness / 2) for x, z in flat]
    faces = [list(t) for t in tris] + [[i + n for i in t] for t in tris]
    start = 0
    for loop in loops:
        k = len(loop)
        faces += [[start + i, start + (i + 1) % k, start + (i + 1) % k + n, start + i + n] for i in range(k)]
        start += k
    ob = mesh_object(name, verts, faces, mat, sharp=35)
    if bevel:
        bevelled(ob, bevel, 35)
    return ob


def circle(x, z, r, n=20):
    return [(x + r * math.cos(2 * math.pi * i / n), z + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def slot(x, z, width, height, lean, cut=0.006):
    """A leaning slot with its corners taken off, as a milling cutter leaves it."""
    e = lean * cut / height
    return [(x + cut, z), (x + width - cut, z), (x + width + e, z + cut), (x + width + lean - e, z + height - cut),
            (x + width + lean - cut, z + height), (x + lean + cut, z + height), (x + lean - e, z + height - cut),
            (x + e, z + cut)]


def bolt(centre, axis, r, mat, m, length=0.008):
    """A socket-head screw standing out of a face."""
    centre, axis = Vector(centre), Vector(axis).normalized()
    cyl("bolt head", centre, centre + axis * length, r, mat, sides=20)
    cyl("bolt socket", centre + axis * length, centre + axis * (length + 0.0006), r * 0.45, m.dark, sides=6)


def plaque(name, centre, normal, up, width, height, thickness, face, edge):
    """A thin rectangle whose front shows a whole texture."""
    n, u = Vector(normal).normalized(), Vector(up).normalized()
    u = (u - n * u.dot(n)).normalized()
    right = u.cross(n)
    centre = Vector(centre)
    front = [centre + right * sx * width / 2 + u * sz * height / 2 for sx, sz in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    verts = front + [q - n * thickness for q in front]
    faces = [[0, 1, 2, 3], [7, 6, 5, 4]] + [[i, i + 4, (i + 1) % 4 + 4, (i + 1) % 4] for i in range(4)]
    uvs = [[(0, 0), (1, 0), (1, 1), (0, 1)]] + [[(0, 0)] * 4] * 5
    return mesh_object(name, verts, faces, [face, edge], [0, 1, 1, 1, 1, 1], uvs, sharp=30)


def grid_surface(name, rows, mat, thick=0.004, mirror=False, bevel=0.0, core=None, sharp=40):
    """A panel through rows of equally long point lists."""
    faces = []
    for a, b in zip(rows, rows[1:]):
        for i in range(len(a) - 1):
            faces.append([a[i], a[i + 1], b[i + 1], b[i]])
    return skin(name, faces, mat, thick, mirror, bevel, core, sharp, fine=1)


def curve(ctrl):
    """A dense polyline along the Catmull-Rom curve through ctrl, 40 steps from each point to the next."""
    dense, _ = spline([p(c) if isinstance(c, str) else Vector(c) for c in ctrl], [0] * len(ctrl), 40)
    return dense


def resample(line, n):
    """n + 1 points evenly spaced along a polyline."""
    run = [0.0]
    for a, b in zip(line, line[1:]):
        run.append(run[-1] + (b - a).length)
    out, k = [], 0
    for i in range(n + 1):
        s = run[-1] * i / n
        while k < len(line) - 2 and run[k + 1] < s:
            k += 1
        out.append(line[k].lerp(line[k + 1], (s - run[k]) / max(run[k + 1] - run[k], 1e-9)))
    return out


def loft(name, rails, mat, n=24, across=8, bulge=(0.0, 0.0, 0.0), **keywords):
    """A smooth panel stretched over rails that run the same way; returns its rows of points.

    With two rails, bulge moves the middle of the panel out, fading to nothing at both ends."""
    rows = []
    for i, column in enumerate(zip(*(resample(rail, n) for rail in rails))):
        column = list(column)
        if len(column) == 2:
            column.insert(1, column[0].lerp(column[1], 0.5) + Vector(bulge) * math.sin(math.pi * i / n))
        rows.append(curve_points(column, across))
    grid_surface(name, rows, mat, **keywords)
    return rows


# -------------------------------------------------------------------- wheels

def tyre(name, hub, size, lip, m):
    radius, width = size
    w = width / 2
    crown = [(lip - 0.004, -w * 0.62), (lip + 0.006, -w * 0.9), (lip + 0.019, -w), (radius - 0.019, -w * 0.97),
             (radius - 0.010, -w * 0.84), (radius - 0.0042, -w * 0.62), (radius - 0.0011, -w * 0.3), (radius, 0.0)]
    crown += [(r, -y) for r, y in crown[-2::-1]]
    profile = []
    for (r0, y0), (r1, y1) in zip(crown, crown[1:]):
        profile += [(r0, y0), ((r0 + r1) / 2, (y0 + y1) / 2)]
    profile.append(crown[-1])

    def tread(i, r, y):
        across = abs(y) / w
        if r < radius - 0.016 or not 0.22 < across < 0.9:
            return 0.0
        return -0.0024 if (i - across * across * 17 * (1 if y > 0 else -1)) % 21 < 2 else 0.0

    revolve(name + " tyre", profile, hub, m.tyre, seg=252, displace=tread)


def blade(name, a, b, wa, wb, ta, tb, mat):
    """A tapered spoke arm from a to b in the plane of a wheel (widths across, thickness along Y)."""
    a, b = Vector(a), Vector(b)
    d = (b - a).normalized()
    side = d.cross(V(0, 1, 0)).normalized()
    verts = []
    for q, w, t in ((a, wa, ta), (b, wb, tb)):
        for sw, st in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            verts.append(q + side * sw * w / 2 + V(0, st * t / 2, 0))
    faces = [[0, 1, 2, 3], [7, 6, 5, 4]] + [[i, i + 4, (i + 1) % 4 + 4, (i + 1) % 4] for i in range(4)]
    ob = mesh_object(name, verts, faces, mat, sharp=30)
    bevelled(ob, 0.0022, 30)
    return ob


def cast_wheel(name, hub, size, rim, phase, hub_radius, hub_half, m):
    """Gold eight-spoke wheel: tyre, stepped rim, spokes split at the hub and the hub drum."""
    lip, rim_width = rim
    h = rim_width / 2
    tyre(name, hub, size, lip, m)
    revolve(name + " rim",
            [(lip - 0.003, -h), (lip + 0.002, -h + 0.003), (lip - 0.002, -h + 0.007), (lip - 0.009, -h + 0.007),
             (lip - 0.013, -h * 0.66), (lip - 0.022, -h * 0.55), (lip - 0.026, 0), (lip - 0.022, h * 0.55),
             (lip - 0.013, h * 0.66), (lip - 0.009, h - 0.007), (lip - 0.002, h - 0.007), (lip + 0.002, h - 0.003),
             (lip - 0.003, h), (lip - 0.012, h * 0.7), (lip - 0.012, -h * 0.7)],
            hub, m.rim, seg=128, sharp=30)
    revolve(name + " hub",
            [(0.0006, -hub_half), (hub_radius - 0.008, -hub_half), (hub_radius, -hub_half + 0.008),
             (hub_radius * 0.86, -hub_half + 0.018), (hub_radius * 0.86, hub_half - 0.018),
             (hub_radius, hub_half - 0.008), (hub_radius - 0.008, hub_half), (0.0006, hub_half)],
            hub, m.rim, seg=56, closed=False)
    for i in range(8):
        a = phase + i * math.pi / 4

        def at(radius, angle, y=0.0):
            return hub + V(radius * math.cos(angle), y, radius * math.sin(angle))

        fork = at(0.103, a)
        for turn in (-1, 1):
            blade(name + " spoke root", at(hub_radius * 0.8, a + turn * 0.30), at(0.108, a + turn * 0.018),
                  0.011, 0.009, 0.020, 0.015, m.rim)
        blade(name + " spoke", fork, at(lip - 0.020, a), 0.019, 0.013, 0.016, 0.014, m.rim)
    valve = phase + math.pi / 8
    cyl(name + " valve", hub + V((lip - 0.022) * math.cos(valve), 0.012, (lip - 0.022) * math.sin(valve)),
        hub + V((lip - 0.050) * math.cos(valve), 0.020, (lip - 0.050) * math.sin(valve)), 0.0042, m.alu, sides=8)


def brake_disc(name, hub, y, outer, inner, m):
    centre = hub + V(0, y, 0)
    revolve(name, [(inner, -0.0022), (outer - 0.001, -0.0022), (outer, -0.001), (outer, 0.001),
                   (outer - 0.001, 0.0022), (inner, 0.0022)], centre, m.alu, seg=96, sharp=30)
    for i in range(30):
        a = 2 * math.pi * i / 30
        for k, share in enumerate((0.34, 0.72)):
            r = inner + (outer - inner) * share
            b = a + k * math.pi / 30
            q = centre + V(r * math.cos(b), 0, r * math.sin(b))
            cyl(name + " hole", q - V(0, 0.0027, 0), q + V(0, 0.0027, 0), 0.0042, m.dark, sides=8)
    for i in range(6):
        a = 2 * math.pi * (i + 0.5) / 6
        blade(name + " arm", centre + V(0.04 * math.cos(a), 0, 0.04 * math.sin(a)),
              centre + V((inner + 0.004) * math.cos(a), 0, (inner + 0.004) * math.sin(a)), 0.022, 0.016, 0.004, 0.004,
              m.alu)
    revolve(name + " boss", [(0.02, -0.006), (0.047, -0.005), (0.047, 0.005), (0.02, 0.006)], centre, m.alu, seg=48)
    # ABS tone ring
    ring = centre + V(0, 0.012 if y < 0 else -0.012, 0)
    revolve(name + " tone ring", [(0.050, -0.0016), (0.056, -0.0016), (0.056, 0.0016), (0.050, 0.0016)], ring, m.dark,
            seg=80)
    for i in range(40):
        a = 2 * math.pi * i / 40
        beam(name + " tooth", ring + V(0.056 * math.cos(a), 0, 0.056 * math.sin(a)),
             ring + V(0.064 * math.cos(a), 0, 0.064 * math.sin(a)), 0.0032, 0.0046, m.dark, 0)


# ----------------------------------------------------------------- front end

def fork(d, s=0.0, off=0.0):
    """A point d up the fork from the front axle, s to the side, off towards the frame."""
    return FRONT_HUB + AXIS * d + BACK * off + V(0, s, 0)


LEG = 0.076  # fork legs either side of the wheel


def front_end(m):
    hub = FRONT_HUB
    slid = DROP / math.cos(RAKE)  # how far the clamps come down the fork
    bar = V(0, 0, -DROP - BAR_DROP)  # where the handlebar has gone
    before = set(MODEL.objects)
    cast_wheel("front", hub, FRONT_TYRE, FRONT_RIM, math.radians(72), 0.052, 0.046, m)
    brake_disc("front disc", hub, -0.058, 0.118, 0.082, m)
    WHEELS["front_wheel"] = (hub.copy(), added_since(before))

    cyl("front axle", hub + V(0, -0.104, 0), hub + V(0, 0.094, 0), 0.0085, m.chrome)
    # the polished cone on the left end of the axle
    lathe("axle cap", hub + V(0, 0.046, 0), (0, 1, 0),
          [(0.030, 0.0), (0.028, 0.008), (0.022, 0.012), (0.019, 0.042), (0.016, 0.046), (0.0005, 0.046)], m.polished,
          seg=40)
    cyl("axle nut", hub + V(0, 0.088, 0), hub + V(0, 0.106, 0), 0.010, m.frame, sides=8)
    cyl("axle nut right", hub + V(0, -0.088, 0), hub + V(0, -0.106, 0), 0.012, m.frame, sides=8)
    for s in (1, -1):
        cyl("fork slider", fork(-0.022, s * LEG), fork(0.215, s * LEG), 0.0235, m.frame)
        cyl("fork seal", fork(0.215, s * LEG), fork(0.232, s * LEG), 0.0255, m.rubber)
        cyl("fork tube", fork(0.232, s * LEG), fork(0.43 - slid, s * LEG), 0.0165, m.chrome)
        ellipsoid("axle lug", fork(0.0, s * LEG), (0.030, 0.020, 0.030), m.frame)
        # the black shield with two bolts on each leg
        y = s * (LEG + 0.022)
        shield = [fork(0.028, y, -0.012), fork(0.030, y, 0.030), fork(0.150, y, 0.056), fork(0.262, y, 0.052),
                  fork(0.268, y, -0.024), fork(0.140, y, -0.030)]
        prism("fork shield", [(q.x, q.z) for q in shield], y, 0.012, m.black, 0.004)
        for d in (0.150, 0.225):
            bolt = fork(d, s * (LEG + 0.029), 0.010)
            cyl("shield bolt", bolt, bolt + V(0, s * 0.006, 0), 0.0095, m.alu, sides=16)
            cyl("shield bolt head", bolt + V(0, s * 0.006, 0), bolt + V(0, s * 0.009, 0), 0.0055, m.dark, sides=8)
    cyl("steering stem", fork(0.36 - slid, 0), fork(0.66 - slid - BAR_DROP / math.cos(RAKE), 0), 0.022, m.frame)
    beam("lower clamp", fork(0.40 - slid, -LEG - 0.01), fork(0.40 - slid, LEG + 0.01), 0.05, 0.035, m.frame)
    # caliper behind the right leg, on the disc
    angle = math.radians(152)
    at = hub + V(0.100 * math.cos(angle), -0.066, 0.100 * math.sin(angle))
    box("caliper", at, (0.050, 0.040, 0.092), m.engine, (0, math.radians(-62), 0), 0.012)
    box("caliper face", at + V(0, -0.022, 0), (0.030, 0.006, 0.060), m.alu, (0, math.radians(-62), 0), 0.004)
    tube("brake hose", [at + V(-0.02, -0.01, 0.035), fork(0.24, -LEG - 0.035, 0.03), fork(0.42 - slid, -0.07, 0.05),
                        V(1.040, -0.040, 0.800) + bar, V(1.030, -0.070, 0.880) + bar,
                        V(1.030, -(0.20 - BAR_CUT), 0.885) + bar], 0.0055, m.rubber, sides=8, smooth=8)


def front_fender(m):
    top = curve_points(FENDER_TOP, 24)
    low = curve_points(FENDER_LOW, 24)
    steps = 9
    rows = []
    for k in range(-steps, steps + 1):
        t = abs(k) / steps
        s = 1 if k >= 0 else -1
        g = math.sin(t * math.pi / 2) ** 0.8
        f = 1 - math.cos(t * math.pi / 2) ** 0.75
        rows.append([V(a.x + (b.x - a.x) * f, s * b.y * g, a.z + (b.z - a.z) * f) for a, b in zip(top, low)])
    grid_surface("front fender", rows, m.racing, 0.004, core=(1.36, 0.0, 0.25), sharp=50)
    for s in (1, -1):
        beam("fender stay", V(1.305, s * 0.082, 0.437), fork(0.19, s * (LEG + 0.012), 0.0), 0.010, 0.030, m.black)


def surface_of(objects):
    """A search tree over the panels, for laying lamp parts on them."""
    verts, faces = [], []
    for ob in objects:
        base = len(verts)
        verts += [v.co.copy() for v in ob.data.vertices]
        faces += [[base + i for i in f.vertices] for f in ob.data.polygons]
    return BVHTree.FromPolygons(verts, faces)


def biled_lamps(under, m):
    """Double Bi-LED: a projector each side of the nose tip, cupped by a lit U-shaped ring."""
    tree = surface_of(under)
    # (outwards, up) from the middle of the lens: both arms run up into the brow above
    halo = [(-0.042, 0.009), (-0.042, -0.005), (-0.026, -0.030), (0.026, -0.030), (0.042, -0.005), (0.042, 0.058)]
    for s_ in (1, -1):
        at, normal, _, _ = tree.ray_cast(V(2.0, s_ * 0.085, 0.575), V(-1.0, 0.0, 0.0))
        axis = (normal + V(0.8, 0.0, 0.0)).normalized()  # looking more forward than the mask does
        right = (V(0, 1, 0) - axis * axis.y).normalized()
        up = axis.cross(right)
        for part, profile, mat, sharp in (
                ("biled collar", [(0.0262, -0.014), (0.0262, 0.004), (0.0224, 0.008), (0.0200, 0.003)], m.matte, 30),
                ("biled ring", [(0.0170, 0.006), (0.0182, 0.0110), (0.0208, 0.0110), (0.0222, 0.006)], m.chrome, 38),
                ("biled lens", [(0.0174, 0.006), (0.0151, 0.0120), (0.0110, 0.0158), (0.0058, 0.0181),
                                (0.0005, 0.0188)], m.biled, 38)):
            lathe(part, at, axis, [(r * 1.27, d * 1.1) for r, d in profile], mat, seg=48, sharp=sharp)
        points = []
        for (a, b), (c, d) in zip(halo, halo[1:]):
            for k in range(5):
                spot = at + right * s_ * (a + (c - a) * k / 5) + up * (b + (d - b) * k / 5)
                hit = tree.ray_cast(spot + axis * 0.12, -axis)[0]
                points.append((hit if hit and (hit - spot).length < 0.045 else spot) + axis * 0.0090)
        spot = at + right * s_ * halo[-1][0] + up * halo[-1][1]
        hit = tree.ray_cast(spot + axis * 0.12, -axis)[0]
        points.append((hit if hit and (hit - spot).length < 0.045 else spot) + axis * 0.0090)
        tube("biled halo", points, 0.0034, m.guide, sides=10)


def light_strip(under, m):
    """The slit "eyebrow" lamps: thin by the nose tip, broad towards the outer corner, ending in a point."""
    tree = surface_of(under)
    edge, _ = spline([p(n) for n in EDGE_DRL], [0] * len(EDGE_DRL), 12)
    last = len(edge) - 2
    rows = [[] for _ in range(5)]
    for i, q in enumerate(edge[:last + 1]):
        width = float(np.interp(i / last, (0.0, 0.40, 0.72, 0.88, 1.0), (0.011, 0.016, 0.031, 0.022, 0.003)))
        out = V(1.0, 2.6 * q.y, 0.35).normalized()
        for k, row in enumerate(rows):
            spot = q - V(0.0, 0.0, width * k / 4 - 0.001)
            hit = tree.ray_cast(spot + out * 0.2, -out)[0]
            row.append((hit if hit and (hit - spot).length < 0.03 else spot) + out * 0.0050)
    grid_surface("light strip", rows, m.guide, 0.004, mirror=True, core=(1.15, 0.0, 0.55), bevel=0.001)


def nose(m):
    insert = skin("nose insert", [["ins_tip", "ins_side", "ins_c1"], ["ins_side", "ins_top", "ins_c1"],
                         ["ins_c1", "ins_top", "ins_c2"], ["ins_top", "cowl_ftop", "ins_c3", "ins_c2"]], m.matte,
         thick=0.006, sharp=75, curves=[EDGE_INSERT])
    cowl = skin("upper cowl", [["v_tip", "drl_2", "ins_tip"], ["ins_tip", "drl_2", "ins_side"],
                        ["ins_side", "drl_2", "drl_1", "k1"], ["ins_side", "k1", "k2", "ins_top"],
                        ["k1", "drl_1", "drl_tip", "k2"], ["ins_top", "k2", "cowl_ftop"],
                        ["cowl_ftop", "k2", "cowl_rtop"], ["k2", "cowl_rear", "cowl_rtop"],
                        ["k2", "drl_tip", "cowl_mid", "cowl_rear"], ["drl_tip", "cowl_rlow", "cowl_mid"]], m.gloss,
         thick=0.006, sharp=80, crown=0.006, curves=[EDGE_DRL, EDGE_INSERT, EDGE_RIDGE],
         creases=[("ins_side", "k1"), ("k1", "k2"), ("k2", "cowl_rtop")])
    paint(cowl, m.nose_art, coords=lambda q: (q.x, 0.8 * q.z - 0.6 * abs(q.y)))
    glass = skin("headlight", [["v_tip", "drl_2", "hl_inner"], ["hl_inner", "drl_2", "drl_1", "hl_low"],
                       ["hl_low", "drl_1", "hl_rlow"], ["drl_1", "drl_tip", "hl_rlow"],
                       ["v_tip", "hl_inner", "hl_front"], ["hl_front", "hl_inner", "hl_low"]], m.lens, thick=0.006,
         sharp=75, crown=0.005, curves=[EDGE_DRL, EDGE_LENS])
    chin_c, chin_m, chin_s = (1.400, 0.0, 0.582), (1.394, 0.060, 0.574), (1.372, 0.098, 0.522)
    chin = skin("chin", [["v_tip", "hl_front", chin_m, chin_c], ["hl_front", "hl_low", chin_s, chin_m],
                  ["hl_low", "wing_front", chin_s]], m.matte, thick=0.005, curves=[EDGE_LENS])
    light_strip((cowl, glass), m)
    biled_lamps((glass, chin), m)
    lift = V(0.004, 0.001, 0.0)
    skin("carbon trim", [[p("hl_front") + lift, p("hl_low") + lift, Vector(chin_s) + lift]], m.carbon,
         thick=0.002, bevel=0, uv=lambda q: (q.y * 9, q.z * 9))
    # the small anniversary badge on the right of the nose, and the round Yamaha emblem above the insert
    at, n, _, _ = surface_of([cowl]).ray_cast(V(2.0, -0.061, 0.674), V(-1.0, 0.0, 0.0))
    up = (V(0, 0, 1) - n * n.z).normalized()
    plaque("nose badge", at + n * 0.002, n, up, 0.024, 0.017, 0.002, m.racing, m.chrome)
    plaque("nose badge mark", at + n * 0.0035, n, up, 0.012, 0.007, 0.001, m.chrome, m.chrome)
    logo, n, _, _ = surface_of([insert]).ray_cast(V(1.216, 0.0, 1.2), V(0.0, 0.0, -1.0))
    n = V(n.x, 0.0, n.z).normalized() * (1 if n.z > 0 else -1)
    lathe("logo boss", logo, n, [(0.0005, 0.005), (0.015, 0.005), (0.018, 0.003), (0.018, -0.002)], m.racing, seg=32)
    lathe("logo ring", logo + n * 0.0055, n, [(0.0120, 0.0), (0.0145, 0.0008), (0.0155, 0.0)], m.gold, seg=32)
    up = V(-n.z, 0.0, n.x)
    right = V(0, 1, 0)
    for k in range(3):  # three tuning forks crossed in the middle
        a = math.pi / 2 + k * math.pi / 3
        d = right * math.cos(a) + up * math.sin(a)
        cyl("tuning fork", logo + n * 0.0060 - d * 0.0124, logo + n * 0.0060 + d * 0.0124, 0.0014, m.gold, sides=6)


def inner_cowl(m):
    """The black bodywork behind the nose: the rider's side of the front and under the upper cowl."""
    under = [(1.270, 0.188, 0.600), (1.110, 0.188, 0.570)]
    skin("cowl shadow", [["drl_tip", "hl_rlow", "cowl_rlow"], ["cowl_rlow", "hl_rlow", under[0]],
                         ["cowl_rlow", under[0], "cowl_mid"], ["cowl_mid", under[0], under[1]],
                         ["cowl_mid", under[1], "cowl_rear"], ["hl_rlow", "hl_low", under[0]],
                         ["hl_low", "wing_front", under[0]]], m.matte, curves=[EDGE_LENS])
    skin("cowl top", [["ins_c3", "cowl_ftop", "cowl_rtop", "cowl_rear", (1.010, 0.0, 0.785)]], m.black)
    back = [[(1.010, 0.0, 0.785), (1.045, 0.0, 0.655), (1.082, 0.0, 0.540), (1.085, 0.0, 0.215)],
            ["cowl_rear", (1.070, 0.188, 0.620), (1.080, 0.196, 0.405), (1.080, 0.198, 0.195)]]
    faces = [[back[0][i], back[1][i], back[1][i + 1], back[0][i + 1]] for i in range(3)]
    faces.append(["cowl_rear", (1.110, 0.188, 0.570), (1.070, 0.188, 0.620)])
    faces.append([(1.070, 0.188, 0.620), (1.110, 0.188, 0.570), "wing_peak", (1.080, 0.196, 0.405)])
    shield = surface_of([skin("leg shield", faces, m.matte, core=(1.3, 0.0, 0.5), sharp=60, crown=0.006)])

    def on_shield(y, z, proud=0.002):
        """The point just behind the leg shield's face at (y, z)."""
        hit = shield.ray_cast(V(0.6, y, z), V(1, 0, 0))[0]
        return V(hit.x - proud, y, z)

    # glove box lid, key slot and the little blue badge
    skin("glove lid", [[on_shield(y, z, 0.004) for y, z in ((0.050, 0.690), (0.145, 0.690), (0.140, 0.600),
                                                             (0.055, 0.592))]],
         m.black, thick=0.006, mirror=False, core=(1.3, 0, 0.6))
    key = on_shield(-0.085, 0.748, 0.010)
    lathe("key barrel", key, (-1, 0, 0.3),
          [(0.0005, 0.016), (0.014, 0.016), (0.018, 0.010), (0.018, 0.0)], m.chrome, seg=28)
    box("key slot", key + V(-0.0165, 0.0, 0.005), (0.002, 0.004, 0.016), m.dark, bevel=0)
    box("connect badge", on_shield(0.112, 0.742), (0.004, 0.048, 0.014), m.blue, (0, math.radians(-12), 0), 0.0015)


def side_wings(m):
    ridge = ("wing_front", "crease_a", "crease_b", "crease_c", "wing_heel", "wing_toe")
    outer = curve(ridge)
    arch = curve(["wing_front", "well_a", (1.226, 0.166, 0.420), "well_b", "well_c", "wing_toe"])
    loft("wing top", [curve(EDGE_WING_TOP), outer[:81]], m.gloss, bulge=(0.0, 0.007, 0.003), thick=0.007, mirror=True,
         bevel=0.0016, core=(1.1, 0.0, 0.42), sharp=80)
    face = loft("wing face", [outer, curve(["wing_front", (1.335, 0.222, 0.490), (1.232, 0.234, 0.420),
                                            (1.150, 0.222, 0.325), (1.096, 0.210, 0.215), "wing_toe"]), arch],
                m.gloss, n=40, across=10, thick=0.007, mirror=True, bevel=0.0016, core=(1.1, 0.0, 0.42), sharp=80)
    skin("wing side", [["wing_peak", "vent_top", "crease_b"], ["crease_b", "vent_top", "vent_mid", "crease_c"],
                       ["crease_c", "vent_mid", "wing_rear", "wing_heel"]], m.gloss, thick=0.007,
         core=(1.1, 0.0, 0.42), sharp=80, curves=[ridge], crown=0.004, creases=[("crease_c", "wing_heel")])
    slot_top, slot_mid = (1.132, 0.238, 0.548), (1.030, 0.240, 0.412)
    skin("wing blade", [[slot_top, "blade_top", "blade_rear", slot_mid],
                        [slot_mid, "blade_rear", "blade_low", "wing_rear"]], m.gloss, thick=0.007,
         core=(1.1, 0.0, 0.42), sharp=50, crown=0.003)
    skin("wing vent", [["vent_top", slot_top, slot_mid, "vent_mid"], ["vent_mid", slot_mid, "wing_rear"],
                       ["vent_top", "wing_peak", "blade_top", slot_top]], m.lining, core=(1.1, 0.0, 0.42), bevel=0)
    for name in ("wing top", "wing face", "wing side", "wing blade"):
        paint(bpy.data.objects[name], m.wing_right, m.wing_left)
    # the front indicator lens, laid on the front of the wing with its corners rounded off
    columns = [i for i, row in enumerate(face) if 0.392 <= row[5].z <= 0.468]
    middle, half = (columns[0] + columns[-1]) / 2, (columns[-1] - columns[0]) / 2 + 0.5

    def on_face(i, k):
        """A point of the wing's face between its rows, a little proud of it."""
        a, b = int(i), int(k)
        u, v = i - a, k - b
        q = face[a][b].lerp(face[a + 1][b], u).lerp(face[a][b + 1].lerp(face[a + 1][b + 1], u), v)
        normal = (face[a + 1][b] - face[a][b]).cross(face[a][b + 1] - face[a][b]).normalized()
        return q + normal * (0.0028 if normal.dot(q - V(1.1, 0.0, 0.42)) > 0 else -0.0028)

    lens = []
    for step in range(13):
        t = 0.97 * (step / 6 - 1)
        reach = 2.3 * (1 - t ** 4) ** 0.25  # half the width of the lens here, in rows of the face
        lens.append([on_face(middle + t * half, 7.4 + reach * (j / 3 - 1)) for j in range(7)])
    grid_surface("indicator", lens, m.smoke, thick=0.006, mirror=True, bevel=0.0016, core=(1.1, 0.0, 0.42), sharp=60)
    # wheel well lining and the radiator grille behind the wheel
    edge = [arch[k] for k in (40, 80, 120, 160, 180, 200)]
    inner = [(1.285, 0.085, 0.500), (1.200, 0.092, 0.455), (1.120, 0.095, 0.395), (1.070, 0.095, 0.325),
             (1.055, 0.100, 0.220), (1.078, 0.110, 0.095)]
    faces = [[edge[i], inner[i], inner[i + 1], edge[i + 1]] for i in range(5)]
    skin("well lining", faces, m.lining, core=(1.6, 0.4, 0.3), bevel=0, fine=1)

    def behind_tyre(x, z):
        """As far forward as the middle of the panel may come at this height (z before the drop)."""
        room, height = FRONT_TYRE[0] + 0.022, z - DROP - FRONT_HUB.z
        return min(x, FRONT_HUB.x - math.sqrt(max(0.0, room ** 2 - height ** 2)))

    rows = [[q, (behind_tyre(q[0], q[2]), 0.055, q[2]), (behind_tyre(q[0], q[2]), 0.0, q[2])] for q in inner]
    faces = [[a[k], a[k + 1], b[k + 1], b[k]] for a, b in zip(rows, rows[1:]) for k in range(2)]
    skin("grille panel", faces, m.lining, core=(0.5, 0.0, 0.3), bevel=0, fine=1)
    for i in range(9):
        z = 0.135 + i * 0.022
        x = 1.078 - 0.02 * math.sin(math.pi * min(1.0, (z - 0.095) / 0.23))
        beam("grille slat", V(x + 0.004, -0.085, z), V(x + 0.004, 0.085, z), 0.004, 0.006, m.matte, 0.001)


def floor_and_belly(m):
    board = curve(["mat_rear", (0.646, 0.203, 0.243), (0.743, 0.203, 0.206), (0.860, 0.198, 0.171), "mat_front"])
    inside = curve([(0.560, 0.125, 0.288), (0.660, 0.124, 0.245), (0.760, 0.123, 0.208), (0.870, 0.122, 0.174),
                    (0.995, 0.122, 0.145)])
    mat = loft("floor mat", [board, inside], m.rubber, across=2, thick=0.008, mirror=True, core=(0.8, 0.0, -0.5))
    for i in range(9):
        a, _, b = mat[2 + i * 2 + i // 2]
        for s in (1, -1):
            beam("mat rib", V(a.x, s * (a.y - 0.012), a.z + 0.003), V(b.x, s * (b.y + 0.012), b.z + 0.003), 0.010,
                 0.004, m.matte, 0.0015)
    # the lower cowl: a lip that runs under the boards and a rounded shell below it
    edge = board + curve(["mat_front", "wing_heel"])[1:]
    lip = curve([(0.550, 0.213, 0.277), (0.646, 0.225, 0.235), (0.743, 0.229, 0.198), (0.860, 0.227, 0.164),
                 (0.970, 0.223, 0.138), "wing_heel"])
    bottom = curve([(0.572, 0.162, 0.188), (0.645, 0.172, 0.106), (0.750, 0.182, 0.079), (0.870, 0.184, 0.076),
                    (0.990, 0.176, 0.078), "wing_toe"])
    belt = curve([(0.556, 0.200, 0.232), (0.645, 0.224, 0.168), (0.746, 0.232, 0.134), (0.866, 0.232, 0.112),
                  (0.982, 0.222, 0.102), (1.084, 0.182, 0.106)])
    loft("lip", [edge, lip], m.black, across=3, thick=0.006, mirror=True, core=(0.8, 0.0, 0.1), sharp=60)
    shell = loft("belly side", [lip, belt, bottom], m.black, n=36, across=8, thick=0.006, mirror=True, bevel=0.0016,
                 core=(0.8, 0.0, 0.3), sharp=60)
    loft("belly", [bottom, [V(q.x, 0.0, q.z) for q in bottom]], m.matte, across=2, thick=0.006, mirror=True,
         core=(0.8, 0.0, 0.3))
    a, b = edge[0], bottom[0]
    skin("belly back", [[a, lip[0], belt[0], b, (b.x, 0.0, b.z), (a.x, 0.0, a.z)]], m.matte, core=(0.8, 0.0, 0.3))
    # the cooling slot low at the front
    for s in (1, -1):
        for k, short in ((5, 0), (6, 2)):
            a, b = shell[25 + short][k], shell[33][k]
            beam("belly vent", V(a.x, s * (a.y + 0.002), a.z), V(b.x, s * (b.y + 0.002), b.z), 0.006, 0.006, m.dark,
                 0.001)
    # closes the slot between the wing's rear edge and the side cover
    skin("wing filler", [[(1.012, 0.206, 0.425), (0.958, 0.192, 0.215), (0.980, 0.184, 0.135), (1.050, 0.204, 0.142),
                          (1.012, 0.232, 0.390)]], m.matte, core=(0.8, 0.0, 0.25))
    skin("belly", [["wing_toe", "belly_front", (1.045, 0.0, 0.092), (1.110, 0.0, 0.084)],
                   ["belly_front", "belly_rear", (0.656, 0.0, 0.092), (1.045, 0.0, 0.092)],
                   ["belly_rear", (0.600, 0.175, 0.200), (0.580, 0.0, 0.170), (0.656, 0.0, 0.092)],
                   [(0.600, 0.175, 0.200), "mat_rear", (0.530, 0.0, 0.285), (0.580, 0.0, 0.170)]], m.matte,
         core=(0.8, 0.0, 0.3))
    # the centre tunnel between the floor boards, with the fuel lid on top
    top = [(1.078, 0.0, 0.548), (0.920, 0.0, 0.562), (0.830, 0.0, 0.540), (0.740, 0.0, 0.505)]
    edge = [(1.080, 0.135, 0.515), (0.910, 0.128, 0.530), (0.830, 0.110, 0.515), (0.720, 0.130, 0.475)]
    foot = [(1.060, 0.135, 0.150), (0.860, 0.135, 0.180), (0.720, 0.140, 0.226), (0.560, 0.130, 0.286)]
    faces = []
    for i in range(3):
        faces += [[top[i], edge[i], edge[i + 1], top[i + 1]], [edge[i], foot[i], foot[i + 1], edge[i + 1]]]
    skin("tunnel", faces, m.matte, core=(0.85, 0.0, 0.3))
    skin("fuel lid", [[(0.995, 0.0, 0.566), (0.990, 0.078, 0.556), (0.870, 0.075, 0.557), (0.850, 0.0, 0.552)]],
         m.matte, thick=0.008, core=(0.9, 0.0, 0.2))


def side_body(m):
    """The black side covers under the seat and the tail."""
    a1, a2, mid = (1.012, 0.222, 0.418), "wing_peak", (0.745, 0.190, 0.418)
    s1, s2 = (0.832, 0.100, 0.528), (0.605, 0.160, 0.522)
    e1, e2, e3, e4 = (0.556, 0.207, 0.322), (0.660, 0.209, 0.346), (0.757, 0.209, 0.334), (0.866, 0.209, 0.290)
    skin("side cover", [[a2, s1, mid, a1], ["wing_peak", "vent_top", s1], [s1, s2, "peg_top", mid],
                        [s2, "teal_front", "peg_top"], [a1, mid, e3, e4], [a1, e4, (0.970, 0.205, 0.222)],
                        [mid, "peg_low", e2, e3], ["peg_low", "mat_rear", e1, e2], [mid, "peg_top", "peg_low"]],
         m.black, core=(0.7, 0.0, 0.35), sharp=75, crown=0.004)
    u1, u2, u3 = (0.255, 0.158, 0.512), (0.030, 0.108, 0.640), (-0.072, 0.062, 0.726)
    skin("tail cover", [["teal_front", "teal_low", u1, "peg_top"], ["teal_low", (0.070, 0.122, 0.708), u2, u1],
                        [(0.070, 0.122, 0.708), (-0.084, 0.070, 0.778), u3, u2]], m.black, core=(0.2, 0.0, 0.4),
         sharp=75, crown=0.004, curves=[EDGE_TAIL_LOW])
    # the glossy spear and the raised diagonal cover
    skin("side spear", [[(0.905, 0.228, 0.437), (0.620, 0.214, 0.478), (0.500, 0.200, 0.520), (0.700, 0.215, 0.430)]],
         m.black, thick=0.008, core=(0.7, 0.0, 0.4))
    skin("frame cover", [[(0.692, 0.226, 0.352), (0.460, 0.233, 0.452), (0.205, 0.180, 0.585), (0.270, 0.170, 0.520),
                          (0.520, 0.210, 0.375)]], m.matte, thick=0.014, core=(0.5, 0.0, 0.3))
    for s in (1, -1):
        cyl("cover screw", V(0.285, s * 0.160, 0.590), V(0.285, s * 0.168, 0.590), 0.008, m.alu, sides=10)
        # passenger foot peg, folded
        top, low = p("peg_top"), p("peg_low")
        top.y, low.y = s * top.y, s * low.y
        beam("pillion peg", top, low, 0.016, 0.026, m.alu, 0.006)
        cyl("peg pivot", V(0.545, s * 0.190, 0.358), V(0.545, s * 0.236, 0.358), 0.015, m.frame)
    skin("under seat", [[(0.830, 0.0, 0.520), (0.832, 0.100, 0.528), (0.605, 0.160, 0.522), (0.600, 0.0, 0.505)],
                        [(0.600, 0.0, 0.505), (0.605, 0.160, 0.522), (0.476, 0.180, 0.559), (0.460, 0.0, 0.540)],
                        [(0.460, 0.0, 0.540), (0.476, 0.180, 0.559), (0.231, 0.142, 0.633), (0.230, 0.0, 0.625)],
                        [(0.230, 0.0, 0.625), (0.231, 0.142, 0.633), (0.070, 0.122, 0.708), (0.060, 0.0, 0.700)],
                        [(0.060, 0.0, 0.700), (0.070, 0.122, 0.708), (-0.084, 0.070, 0.778), (-0.094, 0.0, 0.752)]],
         m.lining, core=(0.3, 0.0, 1.2), bevel=0)


def seat(m):
    def lerp_station(x):
        for a, b in zip(SEAT, SEAT[1:]):
            if b[0] <= x <= a[0]:
                t = (a[0] - x) / (a[0] - b[0])
                return [a[i] + (b[i] - a[i]) * t for i in range(6)]
        return list(SEAT[-1])

    xs = sorted({s[0] for s in SEAT} | {SEAT[-1][0] + (SEAT[0][0] - SEAT[-1][0]) * i / 36 for i in range(37)},
                reverse=True)
    rows = [[] for _ in range(11)]
    for x in xs:
        _, zc, w, zs, wb, zb = lerp_station(x)
        half = [(0.0, zc), (w * 0.45, zc - (zc - zs) * 0.12), (w * 0.82, zc - (zc - zs) * 0.45), (w, zs),
                ((w + wb) * 0.5 + 0.006, (zs + zb) * 0.5), (wb, zb)]
        ring = [V(x, -y, z) for y, z in half[::-1]] + [V(x, y, z) for y, z in half[1:]]
        for i, q in enumerate(ring):
            rows[i].append(q)
    faces = []
    for a, b in zip(rows, rows[1:]):
        for i in range(len(a) - 1):
            faces.append([a[i], b[i], b[i + 1], a[i + 1]])
    faces.append([r[0] for r in rows])  # front
    faces.append([r[-1] for r in rows][::-1])  # back
    faces.append(rows[-1] + rows[0][::-1])  # underside
    verts, index = [], {}

    def vid(q):
        key = (round(q.x, 5), round(q.y, 5), round(q.z, 5))
        if key not in index:
            index[key] = len(verts)
            verts.append(q)
        return index[key]

    ob = mesh_object("seat", verts, [[vid(q) for q in f] for f in faces], m.seat, sharp=36)
    bevelled(ob, 0.006, 40, 3)
    for row, s in ((2, -1), (8, 1)):  # stitching along both creases
        tube("seat stitch", [q + V(0, s * 0.001, 0.0012) for q in rows[row]], 0.0014, m.stitch, sides=6)
    # the seam across the front of the saddle
    _, zc, w, zs, wb, zb = lerp_station(0.730)
    seam = ((-wb - 0.006, (zs + zb) / 2), (-w, zs + 0.0015), (-w * 0.45, zc + 0.0005), (0.0, zc + 0.0015),
            (w * 0.45, zc + 0.0005), (w, zs + 0.0015), (wb + 0.006, (zs + zb) / 2))
    tube("seat seam", [V(0.730, y, z) for y, z in seam], 0.0016, m.stitch, sides=6)
    # the anniversary mark on top of the pillion seat
    tree, rows, uvs = surface_of([ob]), [], []
    for i in range(7):
        x = 0.165 + 0.062 * i / 6
        rows.append([tree.ray_cast(V(x, y, 2.0), V(0.0, 0.0, -1.0))[0] + V(0, 0, 0.0022)
                     for y in (-0.030, -0.015, 0.0, 0.015, 0.030)])
    for i in range(6):
        for j in range(4):
            corners = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
            uvs.append([(b / 4, a / 6) for a, b in corners])
    verts = [q for row in rows for q in row]
    faces = [[i * 5 + j, (i + 1) * 5 + j, (i + 1) * 5 + j + 1, i * 5 + j + 1] for i in range(6) for j in range(4)]
    mesh_object("seat badge", verts, faces, m.seat_badge, face_uvs=uvs, recalc=False)


def tail(m):
    upper, lower = (0.085, 0.112, 0.778), (0.062, 0.122, 0.712)
    panel = skin("tail side", [["teal_front", "teal_kink", "teal_low"], ["teal_low", "teal_kink", upper, lower],
                       [lower, upper, "teal_tip", (-0.090, 0.072, 0.784)]], m.gloss, thick=0.008, core=(0.2, 0.0, 0.55),
         sharp=75, crown=0.006, curves=[EDGE_TAIL_TOP, EDGE_TAIL_LOW])
    paint(panel, m.tail_art)
    tip_c, mid_c, low_c = (-0.099, 0.0, 0.800), (-0.107, 0.0, 0.782), (-0.095, 0.0, 0.762)
    top_s, out_s, low_s = (-0.084, 0.040, 0.802), (-0.094, 0.057, 0.783), (-0.085, 0.046, 0.764)
    skin("tail light", [[tip_c, top_s, out_s, mid_c], [mid_c, out_s, low_s, low_c]], m.red, thick=0.008,
         core=(0.1, 0.0, 0.78))
    skin("tail top", [["teal_tip", tip_c, top_s], [(0.050, 0.0, 0.802), (0.085, 0.052, 0.791), "teal_tip", tip_c]],
         m.black, core=(0.0, 0.0, 0.6))
    skin("tail closing", [["teal_tip", (-0.090, 0.072, 0.784), out_s, top_s],
                          [(-0.090, 0.072, 0.784), (-0.072, 0.062, 0.728), low_s, out_s],
                          [low_s, (-0.072, 0.062, 0.728), (-0.084, 0.0, 0.720), low_c]], m.black,
         core=(0.1, 0.0, 0.75))


def handlebar(m):
    down = V(0, 0, -DROP - BAR_DROP)  # the caller lowers these parts, so points on the fork are given unlowered
    # the further the bar comes down, the shallower its cover, so the underside sits on the nose and not in it
    lift = max(0.0, BAR_DROP - 0.040)
    rear_low, vis_low = p("rim_low") + V(0, 0, 0.6 * lift), p("visor_low") + V(0, 0, lift)
    rim_top, scr_top = "rim_top", "scr_top"
    top_c, scr_c = (1.022, 0.0, 0.958), (1.000, 0.0, 0.950)
    sc_low, sc_side = (0.944, 0.0, 0.860), (0.982, 0.088, 0.920)
    bezel_side, glass_low, glass_top = (0.958, 0.098, 0.868), (0.951, 0.048, 0.872), (0.998, 0.066, 0.944)
    frame = [[rear_low, bezel_side, sc_side, glass_low, sc_low], [bezel_side, "rim_top", sc_side],
             ["rim_top", "scr_top", glass_top, sc_side], ["scr_top", top_c, scr_c, glass_top]]
    skin("screen frame", frame, m.gloss, thick=0.006, core=(1.1, 0.0, 0.84), sharp=75, crown=0.003,
         curves=[(rear_low, bezel_side, "rim_top"), (sc_low, glass_low, sc_side, glass_top, scr_c)])
    skin("instrument", [[sc_low, glass_low, sc_side, glass_top, scr_c]], m.gauge, thick=0.004,
         core=(1.1, 0.0, 0.84), sharp=75, curves=[(sc_low, glass_low, sc_side, glass_top, scr_c)])
    front_side, front_top = (1.082, 0.140, 0.928), (1.100, 0.0, 0.948)
    side_low, front_mid = (1.000, 0.140, 0.862 - 0.25 * lift), (1.132, 0.110, 0.876)
    under = (1.020, 0.0, 0.822 + lift)
    skin("bar cover", [[rear_low, rim_top, side_low], [side_low, rim_top, front_side, front_mid],
                       [rim_top, scr_top, top_c, front_top, front_side], [front_mid, front_side, front_top,
                                                                          vis_low],
                       [rear_low, side_low, under], [side_low, front_mid, vis_low, under]], m.gloss,
         core=(1.04, 0.0, 0.88), sharp=60, crown=0.002)
    if 0.040 < BAR_DROP < BAR_FLUSH:
        # raised off the nose again: a skirt under the cover closes what would be a see-through slot
        flush = BAR_FLUSH - 0.040
        sink = V(0, 0, BAR_DROP - BAR_FLUSH - 0.006)  # back to where the flush cover's edge was, and a little in
        seat = [p("rim_low") + V(0.034, 0, 0.6 * flush), V(1.000, 0.140, 0.862 - 0.25 * flush), Vector(front_mid),
                p("visor_low") + V(0, 0, flush)]
        edge = [rear_low, Vector(side_low), Vector(front_mid), vis_low]
        skin("bar skirt", [[edge[i], edge[i + 1], seat[i + 1] + sink, seat[i] + sink] for i in range(3)], m.black,
             core=(1.04, 0.0, 0.84), sharp=60)
    if BAR_DROP <= 0.040:
        # the lower cover: it hangs from the bar and reaches down into the nose, hiding the stem
        rings = [[(1.040 + dx * along, dy * across, z) for dx, dy in ((1, 0), (0.75, 0.72), (0, 1), (-0.75, 0.72),
                                                                      (-1, 0))]
                 for z, along, across in ((0.842, 0.058, 0.082), (0.806 + BAR_DROP, 0.046, 0.060),
                                          (0.765 + BAR_DROP, 0.042, 0.054))]
        skin("bar collar", [[a[i], a[i + 1], b[i + 1], b[i]] for a, b in zip(rings, rings[1:]) for i in range(4)],
             m.matte, core=(1.04, 0.0, 0.81), sharp=50)
    v_top_c, v_mid, v_mid_c = (1.012, 0.0, 1.014), (1.096, 0.088, 0.934), (1.128, 0.0, 0.958)
    v_top, v_shoulder = (1.002, 0.066, 1.008), (1.040, 0.108, 0.972)
    skin("visor", [[v_top_c, v_top, v_shoulder, v_mid_c], [v_mid_c, v_shoulder, v_mid],
                   [v_mid_c, v_mid, (1.204, 0.0, 0.850 + lift)]], m.visor, thick=0.004, core=(1.0, 0.0, 0.86),
         sharp=50, fine=8, crown=0.0015)
    for s in (1, -1):
        skin("winglet", [[(1.104, s * 0.085, 0.931), (1.098, s * 0.108, 0.924),
                          (1.190, s * 0.026, 0.852 + 0.8 * lift), (1.186, s * 0.015, 0.862 + 0.8 * lift)]], m.alu,
             thick=0.004, mirror=False, core=(1.0, 0.0, 0.84))
        for t in (0.3, 0.62):
            q = V(1.102, s * 0.097, 0.929).lerp(V(1.188, s * 0.021, 0.857 + 0.8 * lift), t)
            cyl("visor screw", q, q + V(0.005, s * 0.001, 0.004), 0.0055, m.frame, sides=10)
        stem, clamp = V(1.035, s * 0.040, 0.868), V(0.988, s * (0.232 - BAR_CUT), 0.876)
        tube("handlebar", [V(1.035, 0, 0.862), stem, clamp], 0.0135, m.frame)
        end = V(0.968, s * (0.355 - BAR_CUT), 0.873)
        start = V(0.982, s * (0.252 - BAR_CUT), 0.875)
        cyl("grip", start, end, 0.019, m.rubber)
        for k in range(1, 9):
            q = start.lerp(end, k / 9)
            d = (end - start).normalized()
            cyl("grip rib", q - d * 0.003, q + d * 0.003, 0.0204, m.rubber)
        cyl("grip flange", start - (end - start).normalized() * 0.006, start, 0.023, m.frame)
        cyl("bar end", end, end + (end - start).normalized() * 0.014, 0.016, m.frame)
        box("switchgear", V(0.990, s * (0.224 - BAR_CUT), 0.878), (0.052, 0.048, 0.050), m.matte,
            (0, 0, s * math.radians(8)), 0.012)
        box("switch", V(0.962, s * (0.226 - BAR_CUT), 0.890), (0.008, 0.020, 0.010), m.frame, bevel=0.002)
        box("master cylinder", V(1.022, s * (0.200 - BAR_CUT), 0.890), (0.034, 0.060, 0.030), m.engine, bevel=0.009)
        cyl("reservoir cap", V(1.022, s * (0.196 - BAR_CUT), 0.905), V(1.022, s * (0.196 - BAR_CUT), 0.913), 0.017,
            m.frame)
        pivot = V(1.026, s * (0.224 - BAR_CUT), 0.872)
        box("lever clamp", pivot, (0.026, 0.026, 0.022), m.alu, bevel=0.005)
        blade = [V(x, s * (y - BAR_CUT), z) for x, y, z in ((1.052, 0.258, 0.866), (1.048, 0.310, 0.856),
                                                            (1.036, 0.356, 0.848))]
        tube("lever", [pivot] + blade, [0.0085, 0.0070, 0.0058, 0.0055], m.chrome, sides=10, smooth=8)
        ellipsoid("lever ball", V(1.035, s * (0.361 - BAR_CUT), 0.847), (0.0085, 0.0085, 0.0085), m.chrome)
    # the column meets the fork axis where it now is, after the drop
    low = fork(0.50 + down.z / math.cos(RAKE), 0) - down
    cyl("steering column", low, V(1.040, 0, 0.855), 0.024, m.matte)


def frame_rails(m):
    for s in (1, -1):  # the front half is hidden inside the bodywork
        tube("frame rail", [V(0.540, s * 0.120, 0.300), V(0.420, s * 0.130, 0.470), V(0.160, s * 0.105, 0.600),
                            V(-0.050, s * 0.070, 0.720)], 0.018, m.frame, sides=10)


RADIATOR = [(0.340, 0.385), (0.395, 0.414), (0.532, 0.404), (0.562, 0.332), (0.552, 0.232), (0.506, 0.196),
            (0.384, 0.194), (0.336, 0.244)]  # side view of the guard, at photo height


def inset(outline, k):
    cx, cz = (sum(c) / len(outline) for c in zip(*outline))
    return [(cx + (x - cx) * k, cz + (z - cz) * k) for x, z in outline]


def clip_line(point, along, outline):
    """How far a line may run either way from `point` and stay inside a convex (x, z) outline."""
    cx, cz = (sum(c) / len(outline) for c in zip(*outline))
    low, high = -9.0, 9.0
    for (ax, az), (bx, bz) in zip(outline, outline[1:] + outline[:1]):
        nx, nz = az - bz, bx - ax
        if nx * (cx - ax) + nz * (cz - az) < 0:
            nx, nz = -nx, -nz
        rate = nx * along[0] + nz * along[1]
        if abs(rate) > 1e-9:
            t = -(nx * (point[0] - ax) + nz * (point[1] - az)) / rate
            low, high = (max(low, t), high) if rate > 0 else (low, min(high, t))
    return low, high


def radiator(m):
    """The radiator on the right of the engine behind a machined ("billet") guard with slanting bars."""
    before = set(MODEL.objects)
    inner = inset(RADIATOR, 0.83)
    plate("radiator", inset(RADIATOR, 0.96), [], -0.102, 0.042, m.engine, 0.006)
    face = inner[::-1]  # anticlockwise seen from the right
    mesh_object("radiator core", [(x, -0.125, z) for x, z in face], [list(range(len(face)))], m.core,
                face_uvs=[[(x * 24, z * 24) for x, z in face]], recalc=False)
    plate("radiator guard", RADIATOR, [inner], -0.137, 0.024, m.billet, 0.004)
    along, across = (0.55, -0.835), (0.835, 0.55)
    for k in range(6):
        mid = tuple(c + n * (k - 2.3) * 0.031 for c, n in zip((0.452, 0.303), across))
        low, high = clip_line(mid, along, RADIATOR)
        if high - low > 0.04:
            a, b = (V(mid[0] + along[0] * t, -0.153, mid[1] + along[1] * t) for t in (low + 0.004, high - 0.004))
            beam("radiator bar", a, b, 0.012, 0.0095, m.billet, 0.003)
    # the solid, faceted part of the guard at the back
    plate("radiator shroud", [(0.337, 0.384), (0.393, 0.412), (0.448, 0.407), (0.430, 0.352), (0.403, 0.308),
                              (0.394, 0.197), (0.368, 0.206), (0.337, 0.246)], [], -0.158, 0.018, m.billet, 0.007)
    plate("radiator shroud", [(0.350, 0.372), (0.398, 0.400), (0.432, 0.394), (0.408, 0.338), (0.386, 0.300),
                              (0.378, 0.232), (0.352, 0.258)], [], -0.171, 0.009, m.billet, 0.0045)
    for x, z in ((0.362, 0.372), (0.520, 0.386), (0.545, 0.252), (0.492, 0.208), (0.350, 0.250)):
        bolt((x, -0.147, z), (0, -1, 0), 0.0068, m.chrome, m, 0.020 if x < 0.4 else 0.009)
    cyl("radiator cap", V(0.428, -0.108, 0.405), V(0.428, -0.108, 0.430), 0.018, m.billet)
    cyl("radiator cap top", V(0.428, -0.108, 0.430), V(0.428, -0.108, 0.437), 0.013, m.frame)
    for ob in added_since(before):  # all of it sits back against the case
        ob.location += V(-0.095, 0.0, -0.015)
    tube("coolant hose", [V(0.680, -0.075, 0.300), V(0.592, -0.100, 0.352), V(0.492, -0.106, 0.384),
                          V(0.418, -0.104, 0.372)], 0.014, m.rubber, smooth=8)


def right_arm(m):
    """The machined right-hand arm: axle plate, shock lug, a slotted beam to the engine and a tab for the exhaust."""
    outline = [(-0.052, 0.232), (-0.056, 0.284), (-0.042, 0.332), (-0.014, 0.346), (0.012, 0.332), (0.040, 0.300),
               (0.098, 0.292), (0.104, 0.350), (0.119, 0.367), (0.135, 0.352), (0.144, 0.290), (0.332, 0.283),
               (0.372, 0.264), (0.374, 0.224), (0.332, 0.201), (0.060, 0.204), (0.004, 0.204), (-0.038, 0.211)]
    holes = [slot(0.064 + i * 0.043, 0.221, 0.022, 0.048, 0.014) for i in range(6)]
    holes += [circle(-0.031, 0.297, 0.010), circle(0.024, 0.286, 0.012)]
    plate("right arm", outline, holes, -0.111, 0.022, m.billet, 0.003)
    brace = [(0.128, 0.283), (0.130, 0.356), (0.150, 0.362), (0.255, 0.346), (0.290, 0.320), (0.300, 0.283)]
    windows = [[(0.140, 0.291), (0.168, 0.291), (0.140, 0.344)], [(0.153, 0.348), (0.179, 0.299), (0.207, 0.340)],
               [(0.192, 0.291), (0.246, 0.291), (0.219, 0.334)], [(0.233, 0.336), (0.259, 0.297), (0.274, 0.318)]]
    plate("right arm brace", brace, windows, -0.114, 0.012, m.billet, 0.002)
    for a, b in (((0.058, 0.2115), (0.336, 0.209)), ((0.150, 0.280), (0.330, 0.2755))):  # raised ribs
        beam("right arm rib", V(a[0], -0.123, a[1]), V(b[0], -0.123, b[1]), 0.006, 0.008, m.billet, 0.002)
    for x, z, out, r in ((0.352, 0.262, 0.122, 0.0095), (0.352, 0.226, 0.122, 0.0095), (-0.016, 0.312, 0.140, 0.011)):
        bolt((x, -out, z), (0, -1, 0), r, m.anodized, m)
    hub = REAR_HUB
    lathe("rear axle cap", hub + V(0, -0.122, 0), (0, -1, 0),
          [(0.030, 0.0), (0.030, 0.003), (0.022, 0.006), (0.021, 0.016), (0.018, 0.019), (0.0005, 0.019)], m.anodized,
          seg=40)
    cyl("rear axle socket", hub + V(0, -0.141, 0), hub + V(0, -0.1418, 0), 0.009, m.dark, sides=6)


def engine(m):
    # continuously variable transmission case along the left side
    front, rear = (0.415, 0.262, 0.092), (0.072, 0.220, 0.078)

    def outline(grow=0.0):
        pts = []
        for i in range(13):
            a = -math.pi / 2 + math.pi * i / 12
            pts.append((front[0] + (front[2] + grow) * math.cos(a), front[1] + (front[2] + grow) * math.sin(a)))
        for i in range(13):
            a = math.pi / 2 + math.pi * i / 12
            pts.append((rear[0] + (rear[2] + grow) * math.cos(a), rear[1] + (rear[2] + grow) * math.sin(a)))
        return pts

    prism("cvt case", outline(), 0.128, 0.070, m.engine, 0.012)
    prism("cvt cover", outline(-0.014), 0.170, 0.022, m.engine, 0.008)
    for x, z, r in ((rear[0], rear[1], 0.064), (front[0], front[1], 0.052)):
        lathe("pulley cap", V(x, 0.178, z), (0, 1, 0),
              [(r, 0.0), (r, 0.010), (r - 0.010, 0.020), (0.020, 0.022), (0.0005, 0.022)], m.engine, seg=48)
    for x, z in ((0.140, 0.285), (0.300, 0.318), (0.470, 0.175), (0.200, 0.160), (-0.004, 0.250)):
        cyl("case bolt", V(x, 0.180, z), V(x, 0.190, z), 0.008, m.alu, sides=8)
    for i in range(4):
        z = 0.316 + i * 0.009
        beam("case fin", V(0.190, 0.160 - i * 0.004, z), V(0.350, 0.160 - i * 0.004, z + 0.010), 0.024, 0.004, m.engine,
             0.001)
    # final drive beside the rear wheel
    lathe("gear case", V(-0.004, 0.050, 0.262), (0, 1, 0),
          [(0.0005, 0.0), (0.078, 0.0), (0.084, 0.010), (0.080, 0.050), (0.062, 0.062), (0.030, 0.066),
           (0.024, 0.078), (0.0005, 0.078)], m.alu, seg=48)
    prism("gear arm", [(-0.030, 0.320), (0.070, 0.300), (0.100, 0.235), (0.050, 0.200), (-0.040, 0.215)], 0.100, 0.036,
          m.alu, 0.010)
    for x, z in ((-0.045, 0.300), (0.030, 0.335), (-0.060, 0.240), (0.030, 0.195)):
        cyl("gear bolt", V(x, 0.098, z), V(x, 0.132, z), 0.008, m.frame, sides=8)
    cyl("brake camshaft", V(-0.062, 0.070, 0.290), V(-0.062, 0.142, 0.290), 0.010, m.alu, sides=10)
    beam("brake arm", V(-0.062, 0.142, 0.292), V(-0.078, 0.142, 0.170), 0.012, 0.022, m.alu, 0.004)
    cyl("brake rod", V(-0.074, 0.145, 0.182), V(0.200, 0.150, 0.158), 0.0042, m.chrome, sides=8)
    spring("brake spring", V(-0.046, 0.146, 0.180), V(0.040, 0.148, 0.172), 0.009, 0.0016, 12, m.spring)
    # crankcase, cylinder and fan cover
    box("crankcase", V(0.420, 0.010, 0.250), (0.220, 0.170, 0.170), m.alu, (0, math.radians(-8), 0), 0.045)
    box("cylinder", V(0.585, -0.005, 0.262), (0.150, 0.130, 0.128), m.alu, (0, math.radians(-10), 0), 0.026)
    for i in range(6):
        box("cooling fin", V(0.545 + i * 0.019, -0.005, 0.255 + i * 0.0034), (0.006, 0.146, 0.142), m.alu,
            (0, math.radians(-10), 0), 0.002)
    lathe("clutch housing", V(0.425, 0.086, 0.232), (0, 1, 0),
          [(0.058, 0.0), (0.058, 0.014), (0.046, 0.024), (0.016, 0.026), (0.0005, 0.026)], m.alu, seg=40)
    tube("intake manifold", [V(0.600, 0.020, 0.330), V(0.545, 0.050, 0.385), V(0.450, 0.070, 0.380)], 0.022,
         m.engine, sides=12, smooth=8)
    cyl("throttle body", V(0.450, 0.070, 0.380), V(0.385, 0.080, 0.368), 0.030, m.alu)
    tube("breather hose", [V(0.500, 0.100, 0.300), V(0.470, 0.120, 0.345), V(0.380, 0.105, 0.362)], 0.009, m.rubber,
         sides=8, smooth=8)
    box("cylinder head", V(0.678, -0.005, 0.278), (0.062, 0.142, 0.138), m.alu, (0, math.radians(-10), 0), 0.022)
    box("head cover", V(0.718, -0.005, 0.284), (0.024, 0.104, 0.096), m.engine, (0, math.radians(-10), 0), 0.012)
    radiator(m)
    cyl("engine pivot", V(0.515, -0.150, 0.285), V(0.515, 0.150, 0.285), 0.016, m.alu, sides=10)
    # centre stand, folded up
    for s in (1, -1):
        tube("centre stand", [V(0.400, s * 0.070, 0.190), V(0.270, s * 0.105, 0.120), V(0.140, s * 0.140, 0.118),
                              V(0.100, s * 0.155, 0.122)], 0.012, m.frame, sides=8)
        box("stand pad", V(0.095, s * 0.158, 0.122), (0.050, 0.030, 0.010), m.alu, (0, math.radians(24), 0), 0.003)
    cyl("stand bar", V(0.270, -0.105, 0.120), V(0.270, 0.105, 0.120), 0.010, m.frame, sides=8)
    spring("stand spring", V(0.245, 0.095, 0.130), V(0.360, 0.110, 0.165), 0.009, 0.0016, 12, m.spring)


def cone_uv(name, start, axis, profile, length, mat, seg=56):
    """A lathed (radius, distance) profile carrying a picture that runs along its axis."""
    e1 = axis.orthogonal().normalized()
    e2 = axis.cross(e1)
    m = len(profile)
    verts, faces, uvs = [], [], []
    for i in range(seg):
        angle = 2 * math.pi * i / seg
        spoke = e1 * math.cos(angle) + e2 * math.sin(angle)
        verts += [start + axis * t + spoke * r for r, t in profile]
    for i in range(seg):
        for j in range(m - 1):
            a, b = i * m + j, (i + 1) % seg * m + j
            faces.append([a, b, b + 1, a + 1])
            u0, u1 = i / seg, (i + 1) / seg
            v0, v1 = profile[j][1] / length, profile[j + 1][1] / length
            uvs.append([(u0, v0), (u1, v0), (u1, v1), (u0, v1)])
    mesh_object(name, verts, faces, mat, face_uvs=uvs, sharp=40)


def wrapped_label(name, start, axis, up, out, radius, near, far, half_angle, mat, n=12):
    """A label bent round a tube, facing `out`, from `near` to `far` along the axis (reads from far to near)."""
    verts, faces, uvs = [], [], []
    for j in range(n + 1):
        angle = -half_angle + 2 * half_angle * j / n
        spoke = out * math.cos(angle) + up * math.sin(angle)
        verts += [start + axis * near + spoke * radius, start + axis * far + spoke * radius]
    for j in range(n):
        k = 2 * j
        faces.append([k, k + 2, k + 3, k + 1])
        uvs.append([(1, j / n), (1, (j + 1) / n), (0, (j + 1) / n), (0, j / n)])
    mesh_object(name, verts, faces, mat, face_uvs=uvs, recalc=False)


def exhaust(m):
    """A Shijiro "CT RC" style open pipe on the right: stainless header, sprung slip joint, round silencer
    with the maker's plate, a hanger and a burnt titanium end cone."""
    radius = 0.0215
    hot = [V(0.662, -0.040, 0.214), V(0.652, -0.064, 0.162), V(0.606, -0.094, 0.132), V(0.515, -0.119, 0.125)]
    cool = [hot[-1], V(0.395, -0.136, 0.129), V(0.300, -0.150, 0.143), V(0.243, -0.160, 0.172),
            V(0.205, -0.170, 0.217)]
    tube("header", hot, radius, m.heat, sides=16, smooth=10)
    tube("header", cool, radius, m.stainless, sides=16, smooth=10)
    box("exhaust flange", V(0.665, -0.040, 0.219), (0.014, 0.070, 0.044), m.stainless, (0, math.radians(-10), 0), 0.006)
    for dy in (-0.025, 0.025):
        bolt((0.671, -0.040 + dy, 0.219), (1, 0, 0), 0.007, m.chrome, m)
    for path_, at in ((hot, 1), (hot, 2), (hot, 3), (cool, 1), (cool, 2), (cool, 3)):
        tangent = (path_[min(at + 1, len(path_) - 1)] - path_[at - 1]).normalized()
        lathe("weld", path_[at] - tangent * 0.004, tangent,
              [(radius, 0.0), (radius + 0.0014, 0.002), (radius + 0.0014, 0.006), (radius, 0.008)], m.weld, seg=32)

    start, end = V(0.160, -0.181, 0.255), V(-0.048, -0.197, 0.355)
    axis = (end - start).normalized()
    length = (end - start).length
    up = (V(0, 0, 1) - axis * axis.z).normalized()
    out = (V(0, -1, 0) + axis * axis.y).normalized()
    tube("link pipe", [cool[-1], start + axis * 0.004], 0.0245, m.heat, sides=20)
    lathe("link ring", start - axis * 0.026, axis, [(0.0245, 0.0), (0.0275, 0.003), (0.0275, 0.012), (0.0245, 0.015)],
          m.titanium, seg=40)
    lathe("silencer", start, axis,
          [(0.0245, -0.008), (0.030, 0.0), (0.043, 0.015), (0.044, 0.019), (0.044, length - 0.019),
           (0.043, length - 0.015), (0.030, length), (0.0005, length)], m.stainless, seg=56)
    for t in (0.024, length - 0.038):
        lathe("silencer band", start, axis,
              [(0.0442, t), (0.0456, t + 0.002), (0.0456, t + 0.012), (0.0442, t + 0.014)], m.stainless, seg=56)
        for i in range(7):
            angle = -2.1 + i * 0.7
            spot = start + axis * (t + 0.007) + (out * math.cos(angle) + up * math.sin(angle)) * 0.0456
            ellipsoid("rivet", spot, (0.0032, 0.0032, 0.0032), m.chrome, seg=10)
    wrapped_label("silencer badge", start, axis, up, out, 0.0448, 0.060, 0.196, 0.47, m.badge)

    # the springs that hold the slip joint together
    for side in (up, out):
        anchor = V(0.245, -0.160, 0.171)
        a, b = anchor + side * 0.029, start + axis * 0.020 + side * 0.047
        spring("exhaust spring", a, b, 0.0062, 0.0016, 11, m.chrome)
        tube("spring sleeve", [a.lerp(b, 0.34), a.lerp(b, 0.66)], 0.0092, m.rubber, sides=12)
        for hook, foot in ((a, anchor + side * 0.020), (b, start + axis * 0.020 + side * 0.038)):
            cyl("spring hook", foot, hook, 0.003, m.stainless, sides=8)

    # hanger: a flat tab from the silencer to the lug on the arm
    top, eye = start + axis * 0.128 + up * 0.030 - out * 0.028, V(0.119, -0.134, 0.348)
    beam("silencer hanger", top, eye, 0.030, 0.008, m.stainless, 0.002)
    cyl("hanger eye", eye + V(0, 0.012, 0), eye + V(0, -0.012, 0), 0.017, m.stainless)
    cyl("hanger bush", eye + V(0, -0.012, 0), eye + V(0, -0.0135, 0), 0.011, m.rubber)
    bolt(eye + V(0, -0.0135, 0), (0, -1, 0), 0.007, m.anodized, m)

    # neck and open end cone ("brong": nothing inside to quieten it)
    cyl("silencer neck", end, end + axis * 0.022, 0.0285, m.stainless, sides=40)
    lathe("neck ring", end + axis * 0.008, axis, [(0.0285, 0.0), (0.0325, 0.002), (0.0325, 0.009), (0.0285, 0.011)],
          m.stainless, seg=40)
    mouth = end + axis * 0.019
    cone_uv("end cone", mouth, axis,
            [(0.0300, 0.0), (0.0305, 0.012), (0.0330, 0.026), (0.0362, 0.052), (0.0392, 0.078), (0.0418, 0.104),
             (0.0410, 0.108), (0.0385, 0.106)], 0.108, m.titanium)
    lathe("end cone inside", mouth, axis, [(0.0386, 0.106), (0.0300, 0.040), (0.0240, 0.010), (0.0005, 0.010)],
          m.dark, seg=48)


def rear_end(m):
    hub = REAR_HUB
    down = V(0, 0, -DROP)
    before = set(MODEL.objects)
    cast_wheel("rear", hub, REAR_TYRE, REAR_RIM, math.radians(95), 0.066, 0.040, m)
    revolve("rear brake drum", [(0.030, -0.004), (0.092, -0.002), (0.100, 0.006), (0.100, 0.022), (0.092, 0.032),
                                (0.030, 0.034)], hub, m.polished, seg=64, closed=False)
    WHEELS["rear_wheel"] = (hub.copy(), added_since(before))
    cyl("rear axle", hub + V(0, -0.120, 0), hub + V(0, 0.070, 0), 0.011, m.chrome)
    before = set(MODEL.objects)
    right_arm(m)
    swung(before)
    for s in (1, -1):
        # the shocks reach up into the tail: the top eyes lean inboard, behind the side panels, not in mid air
        top, low = V(0.088, s * 0.076, 0.734) + down, swing() @ V(-0.016, s * 0.108, 0.312)
        d = (low - top).normalized()
        cyl("shock eye", top + V(0, -0.014, 0), top + V(0, 0.014, 0), 0.018, m.frame)
        beam("shock mount", top, top + V(0.010, -s * 0.010, 0.030), 0.030, 0.036, m.frame)
        cyl("shock collar", top, top + d * 0.062, 0.026, m.alu)
        cyl("shock body", top + d * 0.062, top + d * 0.190, 0.019, m.frame)
        cyl("shock rod", top + d * 0.190, low, 0.009, m.chrome)
        cyl("shock foot", low - d * 0.045, low, 0.019, m.frame)
        cyl("shock lower eye", low + V(0, -0.022, 0), low + V(0, 0.022, 0), 0.016, m.alu)
        spring("shock spring", top + d * 0.056, low - d * 0.040, 0.027, 0.0055, 14, m.spring)

    # the long guard that carries the plate, following the wheel
    edge, spine = curve_points(HUGGER, 20), curve_points(HUGGER_SPINE, 20)
    rows = []
    for k in range(-5, 6):
        t = abs(k) / 5
        s = 1 if k >= 0 else -1
        rows.append([clear_of_tyre(V(a.x + (q.x - a.x) * t * t, s * q.y * math.sin(t * math.pi / 2),
                                     a.z + (q.z - a.z) * t * t) + down, REAR_HUB, REAR_TYRE, 0.020)
                     for q, a in zip(edge, spine)])
    grid_surface("mud guard", rows, m.matte, 0.006, core=(0.0, 0.0, 0.26), sharp=50)
    before = set(MODEL.objects)
    for s in (1, -1):
        beam("guard stay", V(0.000, s * 0.080, 0.680), V(-0.075, s * 0.070, 0.560), 0.022, 0.014, m.matte)
    skin("tail underside", [[(-0.072, 0.062, 0.728), (-0.070, 0.085, 0.640), (0.020, 0.092, 0.600),
                             (0.030, 0.108, 0.640)], [(-0.072, 0.062, 0.728), (-0.084, 0.0, 0.720),
                                                     (-0.082, 0.0, 0.640), (-0.070, 0.085, 0.640)]], m.matte,
         core=(0.1, 0.0, 0.65))
    sprung(before)
    top_edge, bottom_edge = (clear_of_tyre(q + down, REAR_HUB, REAR_TYRE, 0.040)
                             for q in (V(-0.118, 0, 0.636), V(-0.170, 0, 0.556)))
    up = (top_edge - bottom_edge).normalized()
    normal = V(-up.z, 0.0, up.x)
    centre = (top_edge + bottom_edge) / 2
    box("plate bracket", centre - normal * 0.012, (0.010, 0.190, 0.104), m.matte,
        (0, math.atan2(up.x, up.z), 0), 0.003)
    plaque("number plate", centre, normal, up, 0.200, 0.100, 0.004, m.plate, m.frame)
    for dy in (-0.082, 0.082):
        cyl("plate screw", centre + V(0, dy, 0) + up * 0.038, centre + V(0, dy, 0) + up * 0.038 + normal * 0.005, 0.006,
            m.alu, sides=8)
    tip = clear_of_tyre(V(-0.262, 0.0, 0.372) + down, REAR_HUB, REAR_TYRE, 0.028)
    box("reflector", tip, (0.014, 0.050, 0.022), m.reflector, (0, math.radians(38), 0), 0.004)
    box("guard block", tip + V(0.012, 0.0, 0.006), (0.022, 0.066, 0.034), m.matte, (0, math.radians(38), 0), 0.006)
    # rear indicators on their stalks
    before = set(MODEL.objects)
    for s in (1, -1):
        root, tip = V(-0.076, s * 0.040, 0.678), V(-0.108, s * 0.074, 0.678)
        tube("indicator stalk", [root, tip], 0.014, m.rubber, sides=10)
        turn = (0, 0, s * math.radians(14))
        box("indicator back", V(-0.111, s * 0.096, 0.678), (0.024, 0.058, 0.026), m.matte, turn, 0.009)
        box("rear indicator", V(-0.123, s * 0.099, 0.678), (0.010, 0.052, 0.019), m.smoke, turn, 0.004)
    sprung(before)


def stand_points():
    """Pivot and foot of the lowered side stand; the leg keeps its length, so it leans out further."""
    pivot = STAND_PIVOT - V(0, 0, DROP)
    length = (STAND_FOOT - STAND_PIVOT).length
    run, height = STAND_FOOT.x - STAND_PIVOT.x, pivot.z - STAND_FOOT.z
    out = math.sqrt(length ** 2 - run ** 2 - height ** 2)
    return pivot, V(STAND_FOOT.x, pivot.y + out, STAND_FOOT.z)


def side_stand(m):
    before = set(MODEL.objects)
    pivot, foot = stand_points()
    tube("side stand leg", [pivot, pivot.lerp(foot, 0.82), foot + V(0, 0, 0.004)], [0.014, 0.012, 0.011], m.frame,
         sides=10)
    box("side stand foot", foot + V(0, 0.004, 0.0), (0.075, 0.034, 0.012), m.frame, bevel=0.004)
    cyl("side stand peg", foot + V(-0.035, 0.012, 0.014), foot + V(-0.075, 0.030, 0.018), 0.008, m.alu, sides=8)
    spring("side stand spring", pivot + V(0.010, 0.010, -0.006), pivot.lerp(foot, 0.55) + V(0.012, 0.004, 0.006), 0.008,
           0.0018, 14, m.alu)
    STAND.extend(added_since(before))
    beam("stand lug", pivot + V(0, -0.03, 0.006), V(0.620, 0.090, 0.180 - DROP), 0.030, 0.016, m.frame)
    cyl("stand pivot bolt", pivot + V(0, -0.02, 0), pivot + V(0, 0.016, 0), 0.010, m.alu, sides=8)


# -------------------------------------------------------------------- studio

VIEWS = {  # camera position, target, focal length (mm)
    "quarter": ((3.3, 2.9, 1.35), (0.02, 0.0, 0.47), 90),
    "side": ((0.0, 5.0, 0.8), (0.0, 0.0, 0.49), 86),
    "right": ((0.0, -5.0, 0.8), (0.0, 0.0, 0.49), 86),
    "front": ((5.6, 1.6, 1.3), (0.0, 0.0, 0.48), 120),
    "rear": ((-3.2, -2.8, 1.6), (0.0, 0.0, 0.45), 88),
    "rear_left": ((-2.9, 3.3, 1.45), (0.0, 0.0, 0.46), 88),
    "rear_right": ((-2.9, -3.3, 1.45), (0.0, 0.0, 0.46), 88),
}
LIGHTS = {  # position, energy, size, colour; written for a camera on the left (+Y)
    "key": ((2.0, 2.2, 3.0), 80, 2.5, (1.0, 0.98, 0.95)),
    "fill": ((0.8, -3.0, 1.7), 55, 3.0, (1.0, 1.0, 1.0)),
    "rim": ((-2.8, 1.6, 2.0), 45, 1.5, (1.0, 1.0, 1.0)),
}


def aim_at(obj, position, target):
    obj.location = position
    obj.rotation_euler = (Vector(target) - Vector(position)).to_track_quat("-Z", "Y").to_euler()


def light_from(side):
    """Put the key light on the camera's side of the bike: 1 for its left, -1 for its right."""
    for name, ((x, y, z), *_) in LIGHTS.items():
        aim_at(bpy.data.objects[name], (x, y * side, z), (0, 0, 0.45))


def studio(scene):
    coll = bpy.data.collections.new("Studio")
    scene.collection.children.link(coll)
    world = bpy.data.worlds.new("studio")
    scene.world = world
    if not world.node_tree:
        world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    coord, split = nodes.new("ShaderNodeTexCoord"), nodes.new("ShaderNodeSeparateXYZ")
    remap, ramp = nodes.new("ShaderNodeMapRange"), nodes.new("ShaderNodeValToRGB")
    links.new(coord.outputs["Generated"], split.inputs[0])
    links.new(split.outputs["Z"], remap.inputs["Value"])
    remap.inputs["From Min"].default_value = -1
    links.new(remap.outputs["Result"], ramp.inputs["Fac"])
    stops = [(0.0, "55565a"), (0.46, "98999d"), (0.52, "4e5054"), (0.68, "c0c4cc"), (1.0, "ffffff")]
    elements = ramp.color_ramp.elements
    while len(elements) < len(stops):
        elements.new(0.5)
    for element, (position, colour) in zip(elements, stops):
        element.position, element.color = position, (*linear(colour), 1)
    background = nodes["Background"]
    links.new(ramp.outputs["Color"], background.inputs["Color"])
    background.inputs["Strength"].default_value = 1.0

    me = bpy.data.meshes.new("floor")
    me.from_pydata([(-12, -12, -0.001), (12, -12, -0.001), (12, 12, -0.001), (-12, 12, -0.001)], [], [[0, 1, 2, 3]])
    me.materials.append(material("floor", "9a9a98", rough=0.9))
    floor = bpy.data.objects.new("floor", me)
    coll.objects.link(floor)
    floor.is_shadow_catcher = True

    for name, (position, energy, size, colour) in LIGHTS.items():
        light = bpy.data.lights.new(name, "AREA")
        light.energy, light.size, light.color = energy, size, colour
        coll.objects.link(bpy.data.objects.new(name, light))
    light_from(1)

    camera = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    coll.objects.link(camera)
    scene.camera = camera
    position, target, camera.data.lens = VIEWS["quarter"]
    aim_at(camera, position, target)

    scene.render.engine = "CYCLES"
    scene.cycles.use_denoising = True
    scene.render.film_transparent = True
    scene.view_settings.view_transform = "Standard"


def backdrop(width, height):
    stops = [(0.0, (232, 233, 236)), (0.45, (214, 215, 219)), (0.62, (190, 190, 194)), (1.0, (168, 168, 171))]
    column = Image.new("RGBA", (1, height))
    for row in range(height):
        t = row / (height - 1)
        (a, ca), (b, cb) = next((u, v) for u, v in zip(stops, stops[1:]) if t <= v[0])
        k = (t - a) / (b - a)
        column.putpixel((0, row), tuple(round(x * (1 - k) + y * k) for x, y in zip(ca, cb)) + (255,))
    return column.resize((width, height))


def shoot(scene, path):
    """Render the current camera and lay it over the studio backdrop."""
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    shot = Image.open(path).convert("RGBA")
    image = backdrop(*shot.size)
    alpha = shot.getchannel("A")
    # a second, quick pass without the floor says which pixels are the bike and which are only its shadow
    floor, samples = bpy.data.objects["floor"], scene.cycles.samples
    floor.hide_render, scene.cycles.samples = True, 4
    bpy.ops.render.render(write_still=True)
    floor.hide_render, scene.cycles.samples = False, samples
    bike = np.asarray(Image.open(path).convert("RGBA").getchannel("A"), float)
    alpha = np.asarray(shot.getchannel("A"), float)
    shot.putalpha(Image.fromarray((0.6 * alpha + 0.4 * np.minimum(alpha, bike)).round().astype(np.uint8)))
    image.alpha_composite(shot)
    image.convert("RGB").save(path)


def render(scene, folder, views, size, samples):
    os.makedirs(folder, exist_ok=True)
    scene.render.resolution_x = scene.render.resolution_y = size
    scene.cycles.samples = samples
    for name in views:
        position, target, scene.camera.data.lens = VIEWS[name]
        aim_at(scene.camera, position, target)
        light_from(-1 if position[1] < 0 else 1)
        shoot(scene, os.path.join(folder, name + ".png"))


# ---------------------------------------------------------------------- main

def build(plate="AEROX", plate_date="155·VVA", drop=EXTRA_DROP, bar_drop=EXTRA_BAR_DROP):
    """Model the bike `drop` metres lower than in the photos, its handlebar `bar_drop` lower again."""
    global MODEL, DROP, BAR_DROP
    DROP, BAR_DROP = drop, bar_drop
    bpy.ops.wm.read_factory_settings(use_empty=True)
    WHEELS.clear()
    STAND.clear()
    scene = bpy.context.scene
    MODEL = bpy.data.collections.new("Aerox 155")
    scene.collection.children.link(MODEL)
    with tempfile.TemporaryDirectory() as tex_dir:
        m = Materials(tex_dir, plate, plate_date)
    front_end(m)
    front_fender(m)
    for part in (nose, inner_cowl, side_wings, floor_and_belly, side_body, seat, tail, handlebar, frame_rails):
        before = set(MODEL.objects)
        part(m)
        sprung(before, BAR_DROP if part is handlebar else 0.0)
    before = set(MODEL.objects)
    engine(m)
    exhaust(m)
    swung(before)
    rear_end(m)
    side_stand(m)
    return scene


def merge(name, parts, origin):
    """Join parts into one mesh (modifiers applied) with its origin at `origin`."""
    bpy.ops.object.select_all(action="DESELECT")
    for ob in parts:
        ob.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    bpy.ops.object.convert(target="MESH")
    bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active
    bpy.context.view_layer.update()
    ob.data.transform(Matrix.Translation(-origin) @ ob.matrix_world)
    ob.matrix_world = Matrix.Translation(origin)
    ob.name = ob.data.name = name
    if ob.data.uv_layers:  # join leaves no layer selected, which blanks the textures
        ob.data.uv_layers.active_index = 0
        ob.data.uv_layers[0].active_render = True
    return ob


def assemble(scene, frames=30):
    """Nodes body, front_wheel, rear_wheel, side_stand and a looping one-turn-per-second spin."""
    centre = Vector((-WHEELBASE / 2, 0, 0))
    for ob in MODEL.objects:
        ob.location += centre
    bpy.context.view_layer.update()
    spinning = {o for _, parts in WHEELS.values() for o in parts}
    loose = spinning | set(STAND)
    groups = [("body", Vector(), [o for o in MODEL.objects if o not in loose])]
    groups += [(name, hub + centre, parts) for name, (hub, parts) in WHEELS.items()]
    pivot, foot = stand_points()
    groups += [("side_stand", pivot + centre, list(STAND))]
    merged = [merge(name, parts, origin) for name, origin, parts in groups]
    root = bpy.data.objects.new("Aerox_155", None)
    MODEL.objects.link(root)
    for ob in merged:
        ob.parent = root

    stand = merged[3]  # modelled down; rotated up for riding
    down = foot - pivot
    folded = V(-0.245, 0.030, -0.052)
    stand.rotation_mode = "QUATERNION"
    stand.rotation_quaternion = down.rotation_difference(folded)

    scene.name = "roll"  # becomes the glTF animation name
    scene.render.fps = frames
    scene.frame_start, scene.frame_end = 0, frames
    for ob in merged[1:3]:
        for f in range(frames + 1):
            ob.rotation_euler.y = 2 * math.pi * f / frames  # +Y rolls forwards
            ob.keyframe_insert("rotation_euler", index=1, frame=f)
    scene.frame_set(0)
    return root


def export(scene, folder):
    root = assemble(scene)
    bpy.ops.object.select_all(action="DESELECT")
    for ob in [root, *root.children]:
        ob.select_set(True)
    bpy.ops.export_scene.gltf(filepath=os.path.join(folder, "aerox.glb"), export_format="GLB",
                              use_selection=True, export_apply=True, export_animation_mode="SCENE",
                              export_anim_scene_split_object=False)
    bpy.context.preferences.filepaths.save_version = 0  # no .blend1 backups
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(folder, "aerox.blend"), compress=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=HERE, help="where to write the model")
    parser.add_argument("--plate", default="AEROX", help="number on the rear plate")
    parser.add_argument("--plate-date", default="155·VVA", help="small line under the number")
    parser.add_argument("--drop", type=float, default=EXTRA_DROP * 1000,
                        help="millimetres below the ride height in the photos (default %(default).0f)")
    parser.add_argument("--bar-drop", type=float, default=EXTRA_BAR_DROP * 1000,
                        help="millimetres the handlebar moves down onto the body (default %(default).0f)")
    parser.add_argument("--render", metavar="DIR", help="also render previews into DIR")
    parser.add_argument("--views", default=",".join(VIEWS), help="comma separated: " + ",".join(VIEWS))
    parser.add_argument("--frame", type=int, default=0, help="animation frame to preview")
    parser.add_argument("--size", type=int, default=1074)
    parser.add_argument("--samples", type=int, default=64)
    args = parser.parse_args()

    scene = build(args.plate, args.plate_date, args.drop / 1000, args.bar_drop / 1000)
    studio(scene)
    os.makedirs(args.out, exist_ok=True)
    export(scene, os.path.abspath(args.out))
    scene.frame_set(args.frame)
    if args.render:
        render(scene, os.path.abspath(args.render), args.views.split(","), args.size, args.samples)


if __name__ == "__main__":
    main()
