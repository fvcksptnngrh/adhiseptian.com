#!/usr/bin/env python3
"""Kawasaki Ninja 150 SS (black and red, modified), modelled in code from four photos.

    pip install bpy pillow
    python build.py                        # writes ninja-ss.blend and .glb here
    python build.py --render previews      # also renders the preview views
    python build.py --plate "AB 1234 CD" --plate-date "01·30"
    python build.py --lower 0              # fork at standard height, as photographed

The GLB holds the nodes body, front_wheel, rear_wheel (origins on the axles) and
side_stand (folded up; set its rotation to zero to put it down), plus a looping
"roll" animation that turns both wheels once a second.

Metres, Z up, the bike faces +X, both tyres stand on Z = 0.  While modelling, the
rear axle is at x = 0; the finished bike is centred on its wheelbase.  Outlines
were read off the right-hand photo after fitting a camera to it, and side() moves
such a reading to the depth the part really sits at.  The photos are not needed to
build; decals/ holds the two lettering shapes traced from them.

Set up in the owner's "AG style": thin tyres, a 17 inch front and an 18 inch rear
wheel, and a lowered front.  The fork tubes are pushed up through the clamps
(--lower, in millimetres) and the bike tips forwards until both tyres meet the ground.
"""
import argparse
import bisect
import math
import os
import tempfile

import bpy  # must come first: it provides bmesh and mathutils
import bmesh
from mathutils import Matrix, Vector
from mathutils.geometry import delaunay_2d_cdt
from PIL import Image, ImageChops, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))

WHEELBASE = 1.305
HUB_Z = 0.288  # axle height in the photos, which the whole bike is drawn around
FRONT_HUB = Vector((WHEELBASE, 0.0, HUB_Z))
REAR_HUB = Vector((0.0, 0.0, HUB_Z))
# thin tyres on spoked rims: (outer radius, width), (flange radius, width)
FRONT_TYRE, FRONT_RIM = (0.270, 0.050), (0.228, 0.032)  # 17 inch
REAR_TYRE, REAR_RIM = (0.286, 0.060), (0.241, 0.038)  # 18 inch
RAKE = math.radians(24)
AXIS = Vector((-math.sin(RAKE), 0.0, math.cos(RAKE)))  # up the fork
BACK = Vector((-math.cos(RAKE), 0.0, -math.sin(RAKE)))  # from the fork towards the frame

CAM = (-1.238, -4.160, 0.656)  # where the right-hand photo was taken from


def V(x, y, z):
    return Vector((x, y, z))


def side(xr, zr, y=-0.14, yr=-0.14):
    """(x, z) at depth y of a point read on the side photo flattened onto depth yr."""
    s = (y - CAM[1]) / (yr - CAM[1])
    return (CAM[0] + s * (xr - CAM[0]), CAM[2] + s * (zr - CAM[2]))


def sides(points, y=-0.14, yr=-0.14):
    return [side(x, z, y, yr) for x, z in points]


def curve(table):
    """A smooth, overshoot-free curve through (x, value) pairs."""
    xs, vs = [p[0] for p in table], [p[1] for p in table]
    h = [b - a for a, b in zip(xs, xs[1:])]
    d = [(vs[i + 1] - vs[i]) / h[i] for i in range(len(h))]
    m = [d[0]] + [0.0] * (len(xs) - 2) + [d[-1]]
    for i in range(1, len(xs) - 1):
        if d[i - 1] * d[i] > 0:
            a, b = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]
            m[i] = (a + b) / (a / d[i - 1] + b / d[i])

    def at(x):
        if x <= xs[0]:
            return vs[0]
        if x >= xs[-1]:
            return vs[-1]
        i = bisect.bisect_right(xs, x) - 1
        t = (x - xs[i]) / h[i]
        t2, t3 = t * t, t * t * t
        return ((2 * t3 - 3 * t2 + 1) * vs[i] + (t3 - 2 * t2 + t) * h[i] * m[i]
                + (-2 * t3 + 3 * t2) * vs[i + 1] + (t3 - t2) * h[i] * m[i + 1])

    return at


def font(size):
    return ImageFont.load_default(size=size)


# ------------------------------------------------------------------ textures

# Crops the paint was traced on: (x of left edge, z of top edge, pixels per metre, depth).
TANK = (0.38, 0.80, 4000, -0.14)
SHROUD = (0.55, 0.72, 4000, -0.17)
STRIPE = (0.70, 0.62, 6000, -0.17)
TAIL = (-0.16, 0.76, 4000, -0.09)

SS = 2  # supersampling


class Livery:
    """A side-on painting of one panel; (x, z) on the bike is (u, v) in the picture."""

    def __init__(self, box, base, ppm=2000):
        self.x0, self.x1, self.z0, self.z1 = box
        self.k = ppm * SS
        size = (round((self.x1 - self.x0) * self.k), round((self.z1 - self.z0) * self.k))
        self.image = Image.new("RGB", size, base)

    def at(self, x, z):
        return ((x - self.x0) * self.k, (self.z1 - z) * self.k)

    def uv(self, p):
        return ((p[0] - self.x0) / (self.x1 - self.x0), (p[2] - self.z0) / (self.z1 - self.z0))

    def traced(self, crop, y, points):
        x0, z1, ppm, yr = crop
        return [self.at(*side(x0 + u / ppm, z1 - v / ppm, y, yr)) for u, v in points]

    def fill(self, colour, crop, y, points):
        ImageDraw.Draw(self.image).polygon(self.traced(crop, y, points), fill=colour)

    def hatch(self, colour, crop, y, shape, zone, slope=0.75, gap=0.0052, width=0.0019):
        """Fine slanted lines where `shape` and `zone` overlap (the faded ends of a stripe)."""
        a, b = Image.new("L", self.image.size, 0), Image.new("L", self.image.size, 0)
        ImageDraw.Draw(a).polygon(self.traced(crop, y, shape), fill=255)
        ImageDraw.Draw(b).polygon(self.traced(crop, y, zone), fill=255)
        lines = Image.new("L", self.image.size, 0)
        d = ImageDraw.Draw(lines)
        w, h = self.image.size
        x = -h / slope
        while x < w + h / slope:
            d.line([(x, 0), (x + h * slope, h)], fill=255, width=max(1, round(width * self.k)))
            x += gap * self.k
        mask = ImageChops.multiply(ImageChops.multiply(a, b), lines)
        self.image.paste(Image.new("RGB", self.image.size, colour), (0, 0), mask)

    def stamp(self, mask, box, y, yr, colour, mirror_at=None):
        """Paint a traced lettering mask; mirror_at (its baseline slope) rewrites it for the left side."""
        x0, x1, z0, z1 = box
        (ax, az), (bx, bz) = side(x0, z1, y, yr), side(x1, z0, y, yr)
        left, top = self.at(ax, az)
        right, bottom = self.at(bx, bz)
        m = mask.resize((round(right - left), round(bottom - top)), Image.Resampling.LANCZOS)
        if mirror_at is not None:  # flip along the baseline, so it still follows the body line
            flat = m.rotate(mirror_at, expand=True, resample=Image.Resampling.BICUBIC)
            m = flat.transpose(Image.Transpose.FLIP_LEFT_RIGHT).rotate(-mirror_at, expand=True,
                                                                       resample=Image.Resampling.BICUBIC)
        centre = ((left + right) / 2, (top + bottom) / 2)
        corner = (round(centre[0] - m.width / 2), round(centre[1] - m.height / 2))
        self.image.paste(Image.new("RGB", m.size, colour), corner, m)

    def lettering(self, text, crop, y, middle, height, angle, colour, left_side):
        (x, z), = [side(crop[0] + middle[0] / crop[2], crop[1] - middle[1] / crop[2], y, crop[3])]
        size = max(8, round(height * self.k * 1.35))
        f = font(size)
        w = round(f.getlength(text)) + size
        m = Image.new("L", (w, size * 2), 0)
        ImageDraw.Draw(m).text((w / 2, size), text, font=f, anchor="mm", fill=255,
                               stroke_width=max(1, size // 22), stroke_fill=255)
        if left_side:  # that face is seen mirrored, so write it backwards along the same baseline
            m = m.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        m = m.rotate(-angle, expand=True, resample=Image.Resampling.BICUBIC)
        cx, cy = self.at(x, z)
        self.image.paste(Image.new("RGB", m.size, colour), (round(cx - m.width / 2), round(cy - m.height / 2)), m)

    def result(self):
        return self.image.resize((self.image.width // SS, self.image.height // SS), Image.Resampling.LANCZOS)


RED, WHITE, INK = (196, 14, 22), (236, 236, 232), (10, 10, 12)
TANK_BOX = (0.36, 1.04, 0.54, 0.82)
SHROUD_BOX = (0.66, 1.14, 0.36, 0.72)
TAIL_BOX = (-0.32, 0.38, 0.52, 0.84)


def tank_livery(left_side):
    paint = Livery(TANK_BOX, INK)
    y = -0.125
    stripes = [
        [(490, 408), (525, 398), (640, 480), (800, 570), (960, 680), (1075, 790), (1058, 795), (930, 695),
         (800, 605), (640, 508), (510, 425)],
        [(640, 335), (700, 300), (790, 292), (880, 345), (1000, 465), (1140, 560), (1320, 705), (1200, 765),
         (1080, 660), (950, 555), (830, 475), (700, 392)],
        [(1030, 322), (1180, 328), (1290, 420), (1400, 530), (1480, 640), (1400, 672), (1290, 582), (1180, 480),
         (1100, 402)],
        [(1320, 362), (1420, 370), (1500, 440), (1610, 578), (1540, 602), (1450, 520), (1372, 420)],
        [(1530, 345), (1640, 362), (1690, 420), (1775, 500), (1700, 522), (1630, 470), (1568, 398)],
        [(1722, 382), (1792, 358), (1902, 436), (1832, 472), (1770, 432)],
    ]
    for i, shape in enumerate(stripes):
        paint.fill(RED, TANK, y, shape)
        if 0 < i < 5:  # the top of each broad stripe breaks up into fine lines
            top = min(v for _, v in shape)
            zone = [(400, 200), (2100, 200), (2100, top + 80), (400, top + 80)]
            paint.hatch(INK, TANK, y, shape, zone)
    mask = Image.open(os.path.join(HERE, "decals", "kawasaki.png")).convert("L")
    paint.stamp(mask, (0.72, 0.913, 0.7428, 0.7748), -0.118, -0.12, WHITE, -3.0 if left_side else None)
    return paint


def shroud_livery(left_side):
    paint = Livery(SHROUD_BOX, INK)
    y = -0.175
    wedge = [(1290, 138), (1420, 140), (1700, 255), (1900, 362), (2120, 500), (2015, 516), (1800, 528), (1640, 505),
             (1460, 420), (1240, 300), (1112, 255), (1215, 188)]
    fan = [(938, 310), (1052, 328), (1182, 388), (1252, 400), (1150, 432), (1000, 470), (872, 506), (720, 522),
           (640, 506), (702, 464), (800, 390), (852, 348)]
    low = [(690, 512), (822, 488), (1180, 428), (1205, 447), (1000, 502), (780, 532), (640, 530)]
    for shape in (wedge, fan, low):
        paint.fill(RED, SHROUD, y, shape)
    for slash in ([(1340, 235), (1420, 245), (1665, 400), (1560, 395)],
                  [(1495, 245), (1545, 250), (1855, 430), (1792, 442)],
                  [(800, 362), (905, 368), (1150, 420), (1048, 432), (905, 400)],
                  [(760, 430), (862, 440), (1085, 452), (960, 466)]):
        paint.fill(INK, SHROUD, y, slash)
    soft = (218, 218, 214)
    paint.lettering("SUPER KIPS", SHROUD, y, (1680, 262), 0.0155, 26.5, soft, left_side)
    paint.lettering("with High Performance Exhaust Valve", SHROUD, y, (1700, 338), 0.0056, 26.5, soft, left_side)
    for shape in ([(790, 310), (1250, 228), (1520, 204), (2245, 185), (2060, 250), (1915, 298), (1500, 298),
                   (1200, 300)],
                  [(2060, 240), (2112, 236), (1662, 468), (1624, 478), (1952, 285)],
                  [(40, 268), (300, 248), (515, 232), (470, 246), (300, 276), (60, 277)]):
        paint.fill(WHITE, STRIPE, y, shape)
    return paint


def tail_livery(left_side):
    paint = Livery(TAIL_BOX, RED)
    y = -0.095
    front = [(640, 245), (800, 300), (962, 362), (1100, 384), (1240, 428), (1190, 470), (1080, 445), (940, 402),
             (800, 352), (640, 292)]
    back = [(1248, 440), (1420, 505), (1565, 562), (1465, 600), (1330, 562), (1250, 502)]
    for shape in (front, back):
        paint.fill((46, 8, 12), TAIL, y, shape)
        paint.hatch((150, 40, 50), TAIL, y, shape, [(900, 340), (1620, 340), (1620, 640), (900, 640)], slope=1.6)
    paint.fill(INK, TAIL, y, [(850, 378), (1112, 522), (1296, 622), (1920, 742), (1900, 756), (1280, 648),
                              (1095, 548), (845, 396)])
    paint.fill(WHITE, TAIL, y, [(832, 394), (1090, 546), (1272, 660), (1972, 776), (1950, 792), (1262, 676),
                                (1080, 562), (822, 406)])
    paint.fill((70, 4, 8), TAIL, y, [(1270, 412), (1282, 416), (1080, 552), (930, 624), (924, 616), (1072, 542)])
    mask = Image.open(os.path.join(HERE, "decals", "ninja_ss.png")).convert("L")
    paint.stamp(mask, (-0.1333, 0.0942, 0.6595, 0.7388), -0.098, -0.09, WHITE, 14.0 if left_side else None)
    return paint


def carbon_image(size=256, cell=16):
    image = Image.new("RGB", (size, size), (26, 27, 29))
    d = ImageDraw.Draw(image)
    for i in range(size // cell):
        for j in range(size // cell):
            x, y = i * cell, j * cell
            if (i + j) % 4 < 2:
                for k in range(0, cell, 4):
                    d.line([(x + k + 1, y), (x + k + 1, y + cell - 1)], fill=(52, 54, 58), width=2)
            else:
                for k in range(0, cell, 4):
                    d.line([(x, y + k + 1), (x + cell - 1, y + k + 1)], fill=(38, 39, 42), width=2)
    return image


def plate_image(number, date, w=660, h=264):
    image = Image.new("RGB", (w, h), (13, 13, 14))
    d = ImageDraw.Draw(image)
    d.rounded_rectangle([7, 7, w - 8, h - 8], radius=14, outline=(214, 214, 212), width=4)

    def write(text, x, y, size, room):
        f = font(size)
        while f.getlength(text) > room and size > 10:
            size -= 4
            f = font(size)
        d.text((x, y), text, font=f, anchor="mm", fill=(240, 240, 236), stroke_width=max(1, size // 30),
               stroke_fill=(240, 240, 236))

    write(number, w / 2, h * 0.37, 130, w - 60)
    write(date, w * 0.68, h * 0.75, 68, w * 0.5)
    return image


def dial_image(marks, needle, size=256):
    image = Image.new("RGB", (size, size), (19, 20, 22))
    d = ImageDraw.Draw(image)
    c = size / 2

    def polar(r, deg):
        return (c + r * math.cos(math.radians(deg)), c - r * math.sin(math.radians(deg)))

    count = (len(marks) - 1) * 5
    for i in range(count + 1):
        a = 225 - 270 * i / count
        major = i % 5 == 0
        d.line([polar(c * (0.74 if major else 0.82), a), polar(c * 0.92, a)], fill=(225, 226, 220),
               width=4 if major else 2)
    for i, text in enumerate(marks):
        d.text(polar(c * 0.57, 225 - 270 * i / (len(marks) - 1)), text, font=font(size // 11), anchor="mm",
               fill=(225, 226, 220))
    d.line([polar(-c * 0.12, needle), polar(c * 0.76, needle)], fill=(226, 44, 30), width=6)
    d.ellipse([c - 18, c - 18, c + 18, c + 18], fill=(8, 8, 8), outline=(120, 120, 120), width=3)
    return image


# ----------------------------------------------------------------- materials

def linear(hex_rgb):
    out = []
    for i in (0, 2, 4):
        c = int(hex_rgb[i:i + 2], 16) / 255
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return out


def material(name, rgb, metal=0.0, rough=0.4, coat=0.0):
    m = bpy.data.materials.new(name)
    if not m.node_tree:  # Blender 4.x
        m.use_nodes = True
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*linear(rgb), 1)
    bsdf.inputs["Metallic"].default_value = metal
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Coat Weight"].default_value = coat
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
        self.paint = material("black paint", "09090b", rough=0.13, coat=1.0)
        self.red_paint = material("red paint", "c40e16", metal=0.3, rough=0.2, coat=1.0)
        self.grey = material("graphite paint", "303337", metal=0.65, rough=0.28, coat=0.8)
        self.white = material("white decal", "ecece8", rough=0.3, coat=0.6)
        self.chrome = material("chrome", "dddcd7", metal=1.0, rough=0.09)
        self.alu = material("silver alloy", "bab9b5", metal=1.0, rough=0.3)
        self.satin = material("muffler alloy", "a7a6a3", metal=1.0, rough=0.45)
        self.champagne = material("cylinder alloy", "a59a85", metal=0.85, rough=0.44)
        self.engine = material("engine black", "111113", metal=0.45, rough=0.34)
        self.frame = material("frame black", "0c0c0e", metal=0.3, rough=0.2, coat=0.6)
        self.matte = material("exhaust matte black", "171717", metal=0.35, rough=0.68)
        self.plastic = material("black plastic", "111113", rough=0.45)
        self.seat = material("seat vinyl", "141416", rough=0.64)
        self.tyre = material("tyre rubber", "0f0f10", rough=0.74)
        self.rubber = material("grip rubber", "0b0b0c", rough=0.88)
        self.rim = material("black rim", "09090a", metal=0.6, rough=0.18, coat=0.8)
        self.red = material("red anodised", "c01018", metal=0.85, rough=0.26, coat=0.4)
        self.yellow = material("rim sticker", "e3c240", rough=0.35, coat=0.3)
        self.lens = material("headlight glass", "1c252b", metal=0.6, rough=0.05, coat=1.0)
        self.guide = material("light guide", "eef2f4", rough=0.2, coat=1.0)
        self.tail = material("smoked tail lens", "25070b", metal=0.35, rough=0.07, coat=1.0)
        self.reflector = material("red reflector", "a80c13", rough=0.14, coat=1.0)
        self.dark = material("holes", "040404", rough=0.9)
        self.chain = material("chain", "6e5c3a", metal=0.9, rough=0.4)
        self.heat = material("stainless heat tint", "8d6f92", metal=1.0, rough=0.28)
        self.petal = material("flower red", "d5291f", rough=0.4, coat=0.5)
        self.pollen = material("flower orange", "f29220", rough=0.4, coat=0.5)

        self.liveries = {}
        for key, make, rough in (("tank", tank_livery, 0.13), ("shroud", shroud_livery, 0.16),
                                 ("tail", tail_livery, 0.18)):
            pair = []
            for left in (False, True):
                paint = make(left)
                name = f"{key} paint {'left' if left else 'right'}"
                pair.append(textured(name, paint.result(), tex_dir, rough=rough, coat=1.0))
            self.liveries[key] = (paint, pair)
        self.carbon = textured("carbon fibre", carbon_image(), tex_dir, metal=0.3, rough=0.22, coat=1.0,
                               extension="REPEAT")
        self.plate = textured("number plate", plate_image(plate, plate_date), tex_dir, rough=0.35, coat=0.3)
        self.speedo = textured("speedometer dial",
                               dial_image(["0", "20", "40", "60", "80", "100", "120", "140", "160", "180"], 205),
                               tex_dir, rough=0.15, coat=1.0)
        self.tacho = textured("tachometer dial", dial_image([str(i) for i in range(0, 14, 2)], 212),
                              tex_dir, rough=0.15, coat=1.0)
        self.temp = textured("temperature dial", dial_image(["C", "", "H"], 135), tex_dir, rough=0.15, coat=1.0)


# ------------------------------------------------------------------ geometry

MODEL = None  # collection every part is linked into
WHEELS = {}  # node name -> (hub, parts that spin with it)
STAND = []  # parts of the side stand
UNSPRUNG = []  # parts that ride with the front wheel
SLIDE = 0.0  # how far the fork tubes are pushed up through the clamps
TIP = Matrix()  # the forward pitch that follows from it
SPAN = WHEELBASE  # wheelbase of the finished bike

STAND_PIVOT = Vector((0.47, 0.128, 0.215))


def stand_foot():
    down = TIP @ Vector((0.40, 0.262, 0.012))
    down.z = 0.009
    return TIP.inverted() @ down


def slid(p, share=1.0):
    """A point that follows the front wheel up the fork, wholly or partly (for hoses and cables)."""
    return Vector(p) + AXIS * (SLIDE * share)


def added_since(before):
    return [o for o in MODEL.objects if o not in before]


def link_mesh(name, me, sharp=38):
    me.shade_smooth()
    me.set_sharp_from_angle(angle=math.radians(sharp))
    ob = bpy.data.objects.new(name, me)
    MODEL.objects.link(ob)
    return ob


def mesh_object(name, verts, faces, mats, face_mats=None, face_uvs=None, sharp=38):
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
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    return link_mesh(name, me, sharp)


def spline(pts, radii, n):
    p = [pts[0]] + pts + [pts[-1]]
    out, rad = [], []
    for i in range(len(pts) - 1):
        p0, p1, p2, p3 = p[i:i + 4]
        for k in range(n):
            t = k / n
            out.append(0.5 * (2 * p1 + (p2 - p0) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                              + (3 * p1 - p0 - 3 * p2 + p3) * t ** 3))
            rad.append(radii[i] + (radii[i + 1] - radii[i]) * t)
    return out + [pts[-1]], rad + [radii[-1]]


def tube(name, points, radius, mat, sides=14, smooth=0):
    pts = [Vector(p) for p in points]
    radii = list(radius) if isinstance(radius, (list, tuple)) else [radius] * len(pts)
    if smooth:
        pts, radii = spline(pts, radii, smooth)
    verts, normal = [], None
    for i, p in enumerate(pts):
        t = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        normal = t.orthogonal() if normal is None else normal - t * normal.dot(t)
        normal.normalize()
        binormal = t.cross(normal)
        for k in range(sides):
            a = 2 * math.pi * k / sides
            verts.append(p + (normal * math.cos(a) + binormal * math.sin(a)) * radii[i])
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


def drum(name, centre, radius, half, mat, bevel=0.004, seg=40):
    """A short cylinder along Y with rounded edges."""
    b = min(bevel, half * 0.9)
    return revolve(name, [(0.0006, -half), (radius - b, -half), (radius - b * 0.3, -half + b * 0.3),
                          (radius, -half + b), (radius, half - b), (radius - b * 0.3, half - b * 0.3),
                          (radius - b, half), (0.0006, half)], centre, mat, seg=seg, closed=False)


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


def inside(p, poly):
    hit = False
    for a, b in zip(poly, poly[1:] + poly[:1]):
        if (a[1] > p[1]) != (b[1] > p[1]):
            if p[0] < a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):
                hit = not hit
    return hit


def edge_distance(p, poly):
    best = 1e9
    for a, b in zip(poly, poly[1:] + poly[:1]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy or 1)))
        best = min(best, math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy))
    return best


def densify(points, step):
    out = []
    for a, b in zip(points, points[1:] + points[:1]):
        n = max(1, math.ceil(math.dist(a, b) / step))
        out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n)]
    return out


def triangulate(poly, step, rings):
    boundary = densify(poly, step)
    points = list(boundary)
    for off in rings:  # inset loops that carry the rounded edge
        for i, p in enumerate(boundary):
            a, b = boundary[i - 1], boundary[(i + 1) % len(boundary)]
            length = math.dist(a, b) or 1
            nx, ny = (a[1] - b[1]) / length, (b[0] - a[0]) / length
            for sign in (1, -1):
                q = (p[0] + nx * off * sign, p[1] + ny * off * sign)
                if inside(q, poly) and edge_distance(q, poly) > off * 0.85:
                    points.append(q)
                    break
    us, vs = [p[0] for p in poly], [p[1] for p in poly]
    margin = (rings[-1] if rings else 0) + step * 0.5
    x = min(us) + step / 2
    while x < max(us):
        y = min(vs) + step / 2
        while y < max(vs):
            if inside((x, y), poly) and edge_distance((x, y), poly) > margin:
                points.append((x, y))
            y += step
        x += step
    result = delaunay_2d_cdt([Vector(p) for p in points], [], [list(range(len(boundary)))], 1, 1e-6)
    return [(v.x, v.y) for v in result[0]], [list(t) for t in result[2]]


def shell(name, poly, front, back, mats, uv=None, step=0.016, rings=(), sharp=38):
    """A closed solid over a 2D outline: front() and back() place each point.

    mats are used for (front, back, rim), repeating the last one if shorter.
    """
    mats = mats if isinstance(mats, (list, tuple)) else [mats]
    pts, tris = triangulate(poly, step, rings)
    dist = [edge_distance(p, poly) for p in pts]
    n = len(pts)
    verts = [front(u, v, d) for (u, v), d in zip(pts, dist)]
    verts += [back(u, v, d) for (u, v), d in zip(pts, dist)]
    edges = {}
    for t in tris:
        for i, j in zip(t, t[1:] + t[:1]):
            edges.setdefault(frozenset((i, j)), []).append((i, j))
    faces, face_mats, face_uvs = [], [], []

    def add(face, kind):
        faces.append(face)
        face_mats.append(min(kind, len(mats) - 1))
        if uv:
            face_uvs.append([uv(verts[i]) for i in face])

    for t in tris:
        add(t, 0)
    for t in tris:
        add([i + n for i in reversed(t)], 1)
    for found in edges.values():
        if len(found) == 1:
            i, j = found[0]
            add([j, i, i + n, j + n], 2)
    return mesh_object(name, verts, faces, mats, face_mats, face_uvs or None, sharp)


def corner(d, r):
    """How far a rounded edge of radius r pulls in at distance d from the outline."""
    if d >= r or r <= 0:
        return 0.0
    t = 1 - d / r
    return r * (1 - math.sqrt(max(0.0, 1 - t * t)))


def rounded(r):
    return [r * f for f in (0.08, 0.3, 0.65, 1.0)]


def slab(name, poly, half, mats, r=0.012, y=0.0, uv=None, step=0.018):
    """A side-view (x, z) outline given a half-width (number or f(x, z)) and soft edges."""
    width = half if callable(half) else (lambda x, z: half)

    def w(x, z, d):
        return max(0.0012, width(x, z) - corner(d, r))

    return shell(name, poly, lambda x, z, d: (x, y + w(x, z, d), z), lambda x, z, d: (x, y - w(x, z, d), z),
                 mats, uv, step, rounded(r) if r else ())


def panel(name, poly, outer, thickness, s, mats, r=0.008, uv=None, step=0.016):
    """One curved side panel on side s (+1 left, -1 right); outer(x, z) is its |y|."""
    return shell(name, poly,
                 lambda x, z, d: (x, s * (outer(x, z) - corner(d, r)), z),
                 lambda x, z, d: (x, s * (outer(x, z) - thickness), z),
                 mats, uv, step, rounded(r))


def prism(name, poly, y, thickness, mat, bevel=0.0025):
    """A side-view (x, z) outline pushed out to a thickness along Y."""
    n = len(poly)
    verts = [(x, y + d, z) for d in (-thickness / 2, thickness / 2) for x, z in poly]
    faces = [list(range(n)), list(range(n, 2 * n))[::-1]]
    faces += [[i, i + n, (i + 1) % n + n, (i + 1) % n] for i in range(n)]
    ob = mesh_object(name, verts, faces, mat, sharp=35)
    if bevel:
        mod = ob.modifiers.new("bevel", "BEVEL")
        mod.width, mod.segments, mod.limit_method = bevel, 2, "ANGLE"
    return ob


def section(w, zt, zw, zb, wb, nt, nb, k=10):
    """Right half of a rounded cross-section, top centre to bottom centre, as (|y|, z)."""
    pts = []
    for i in range(k + 1):
        t = i / k * math.pi / 2
        pts.append((w * math.sin(t) ** (2 / nt), zw + (zt - zw) * max(0.0, math.cos(t)) ** (2 / nt)))
    for i in range(1, k + 1):
        t = i / k * math.pi / 2
        pts.append((wb + (w - wb) * max(0.0, math.cos(t)) ** (2 / nb), zw - (zw - zb) * math.sin(t) ** (2 / nb)))
    pts.append((0.0, zb))
    return pts


def around(x, half):
    """Mirror a half section into a closed ring at station x."""
    return [Vector((x, -y, z)) for y, z in half] + [Vector((x, y, z)) for y, z in half[-2:0:-1]]


def loft(name, rings, mats, pick=None, uv=None, sharp=42):
    mats = mats if isinstance(mats, (list, tuple)) else [mats]
    n = len(rings[0])
    verts = [p for ring in rings for p in ring]
    faces = []
    for i in range(len(rings) - 1):
        for k in range(n):
            a, b = i * n + k, i * n + (k + 1) % n
            faces.append([a, b, b + n, a + n])
    faces.append(list(range(n))[::-1])
    faces.append(list(range((len(rings) - 1) * n, len(rings) * n)))
    face_mats = [pick(sum((verts[i] for i in f), Vector()) / len(f)) for f in faces] if pick else None
    face_uvs = [[uv(verts[i]) for i in f] for f in faces] if uv else None
    return mesh_object(name, verts, faces, mats, face_mats, face_uvs, sharp)


def stations(x0, x1, n):
    """Positions from x0 to x1, closer together towards both ends."""
    return [x0 + (x1 - x0) * (0.55 * i / n + 0.45 * (0.5 - 0.5 * math.cos(math.pi * i / n))) for i in range(n + 1)]


def softness(x, x0, x1, edge):
    """0 at the very end of a lofted part, 1 once `edge` away from both ends."""
    end = min(x - x0, x1 - x) / edge
    return math.sqrt(max(0.0, 1 - (1 - min(1.0, max(0.0, end))) ** 2))


def text(name, body, size, mat, location, rotation, extrude=0.0008):
    bend = bpy.data.curves.new(name, "FONT")
    bend.body, bend.size, bend.extrude = body, size, extrude
    bend.resolution_u = 4
    bend.align_x, bend.align_y = "CENTER", "CENTER"
    temp = bpy.data.objects.new(name + " curve", bend)
    MODEL.objects.link(temp)
    me = bpy.data.meshes.new_from_object(temp.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(temp)
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    ob.location, ob.rotation_euler = location, rotation
    MODEL.objects.link(ob)
    return ob


def arc_text(name, body, hub, radius, angle, size, y, s, mat):
    """Lettering bent round a rim face; s is -1 for the right face, +1 for the left."""
    flat = text(name, body, size, mat, (0, 0, 0), (0, 0, 0), extrude=0.0)
    bm = bmesh.new()
    bm.from_mesh(flat.data)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges, cuts=1, use_grid_fill=True)
    for v in bm.verts:
        a, r = angle + s * v.co.x / radius, radius + v.co.y
        v.co = (hub.x + r * math.cos(a), y, hub.z + r * math.sin(a))
    bm.to_mesh(flat.data)
    bm.free()


def plaque(name, centre, normal, up, width, height, thickness, face, edge):
    """A thin rectangle whose front shows a whole texture."""
    n, u = Vector(normal).normalized(), Vector(up).normalized()
    u = (u - n * u.dot(n)).normalized()
    right = u.cross(n)
    centre = Vector(centre)
    front = [centre + right * sx * width / 2 + u * sz * height / 2 for sx, sz in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    verts = front + [p - n * thickness for p in front]
    faces = [[0, 1, 2, 3], [7, 6, 5, 4]] + [[i, i + 4, (i + 1) % 4 + 4, (i + 1) % 4] for i in range(4)]
    uvs = [[(0, 0), (1, 0), (1, 1), (0, 1)]] + [[(0, 0)] * 4] * 5
    return mesh_object(name, verts, faces, [face, edge], [0, 1, 1, 1, 1, 1], uvs, sharp=30)


# -------------------------------------------------------------------- wheels

def wheel(name, hub, tyre, rim, flange, flange_half, m):
    (radius, tyre_width), (lip, rim_width) = tyre, rim
    w, h = tyre_width / 2, rim_width / 2
    crown = [(lip - 0.006, -w * 0.62), (lip + 0.004, -w * 0.9), (lip + 0.016, -w), (radius - 0.018, -w * 0.97),
             (radius - 0.01, -w * 0.85), (radius - 0.0042, -w * 0.62), (radius - 0.0011, -w * 0.3), (radius, 0.0)]
    crown += [(r, -y) for r, y in crown[-2::-1]]
    profile = []
    for (r0, y0), (r1, y1) in zip(crown, crown[1:]):
        profile += [(r0, y0), ((r0 + r1) / 2, (y0 + y1) / 2)]
    profile.append(crown[-1])

    def tread(i, r, y):
        across = abs(y) / w
        if r < radius - 0.014 or not 0.16 < across < 0.86:
            return 0.0
        return -0.0022 if (i - across * 14 * (1 if y > 0 else -1)) % 16 < 2 else 0.0

    revolve(name + " tyre", profile, hub, m.tyre, seg=256, displace=tread)
    revolve(name + " rim",
            [(lip - 0.004, -h), (lip, -h + 0.0018), (lip, -h + 0.0046), (lip - 0.007, -h + 0.0062),
             (lip - 0.015, -h * 0.85), (lip - 0.023, -h * 0.45), (lip - 0.026, 0), (lip - 0.023, h * 0.45),
             (lip - 0.015, h * 0.85), (lip - 0.007, h - 0.0062), (lip, h - 0.0046), (lip, h - 0.0018),
             (lip - 0.004, h), (lip - 0.011, h * 0.62), (lip - 0.011, -h * 0.62)],
            hub, m.rim, seg=128)
    revolve(name + " hub",
            [(0.0006, -flange_half - 0.014), (0.017, -flange_half - 0.014), (0.021, -flange_half), (flange, -flange_half),
             (flange, -flange_half + 0.007), (0.024, -flange_half + 0.014), (0.024, flange_half - 0.014),
             (flange, flange_half - 0.007), (flange, flange_half), (0.021, flange_half),
             (0.017, flange_half + 0.014), (0.0006, flange_half + 0.014)], hub, m.alu, seg=48, closed=False)
    seat = lip - 0.024  # where the nipples leave the rim
    for s in (1, -1):
        for i in range(18):
            a = 2 * math.pi * (i + (0.0 if s > 0 else 0.5)) / 18
            b = a + math.radians(56) * (1 if i % 2 else -1)  # crossed lacing
            start = hub + V((flange - 0.005) * math.cos(a), s * (flange_half - 0.003), (flange - 0.005) * math.sin(a))
            end = hub + V(seat * math.cos(b), s * 0.005, seat * math.sin(b))
            cyl(name + " spoke", start, end, 0.00155, m.chrome, sides=6)
            cyl(name + " nipple", end, end + (start - end).normalized() * 0.015, 0.0032, m.chrome, sides=6)
    cyl(name + " valve", hub + V(0, 0, -(lip - 0.025)), hub + V(0, 0, -(lip - 0.06)), 0.004, m.chrome, sides=8)


def disc(name, hub, y, outer, inner, arms, bobbins, m):
    """A drilled floating rotor on a spoked silver carrier."""
    centre = hub + V(0, y, 0)
    revolve(name, [(inner, -0.0022), (outer - 0.001, -0.0022), (outer, -0.001), (outer, 0.001),
                   (outer - 0.001, 0.0022), (inner, 0.0022)], centre, m.alu, seg=96, sharp=30)
    holes = round(outer * 260)
    for i in range(holes):
        a = 2 * math.pi * i / holes
        for k, share in enumerate((0.3, 0.68)):
            r = inner + (outer - inner) * share
            b = a + k * math.pi / holes
            p = centre + V(r * math.cos(b), 0, r * math.sin(b))
            cyl(name + " hole", p - V(0, 0.0027, 0), p + V(0, 0.0027, 0), 0.0036, m.dark, sides=8)
    revolve(name + " boss", [(0.021, -0.008), (0.044, -0.007), (0.046, -0.003), (0.046, 0.003), (0.021, 0.008)],
            centre, m.alu, seg=48)
    for i in range(arms):
        a = 2 * math.pi * i / arms
        root = centre + V(0.04 * math.cos(a), 0, 0.04 * math.sin(a))
        for turn in (-0.62, 0.62):
            b = a + turn * math.pi / arms
            tip = centre + V((inner - 0.006) * math.cos(b), 0, (inner - 0.006) * math.sin(b))
            beam(name + " arm", root, tip, 0.0045, 0.0085, m.alu, 0)
    revolve(name + " carrier ring", [(inner - 0.012, -0.0026), (inner - 0.003, -0.0026), (inner - 0.003, 0.0026),
                                     (inner - 0.012, 0.0026)], centre, m.alu, seg=72)
    for i in range(bobbins):
        a = 2 * math.pi * (i + 0.5) / bobbins
        p = centre + V(inner * math.cos(a), 0, inner * math.sin(a))
        cyl(name + " bobbin", p - V(0, 0.006, 0), p + V(0, 0.006, 0), 0.0075, m.chrome, sides=12)


def rim_stickers(name, hub, rim, angle, m):
    lip, width = rim
    for s in (-1, 1):
        y = s * (width / 2 + 0.0004)
        arc_text(name + " sticker", "EXCEL", hub, lip - 0.0125, angle, 0.0142, y, s, m.yellow)
        arc_text(name + " sticker small", "Rim", hub, lip - 0.0125, angle + s * 0.145, 0.008, y, s, m.white)


# ----------------------------------------------------------------- front end

def fork(d, s=0.0, off=0.0):
    """A point d up the fork from the front axle, s to the side, off towards the frame."""
    return FRONT_HUB + AXIS * d + BACK * (0.012 + off) + V(0, s, 0)


LEG = 0.096  # fork legs either side of the wheel


def front_end(m):
    hub = FRONT_HUB
    unsprung = set(MODEL.objects)
    before = set(MODEL.objects)
    wheel("front", hub, FRONT_TYRE, FRONT_RIM, 0.038, 0.034, m)
    disc("front disc", hub, -0.062, 0.145, 0.108, 9, 9, m)
    rim_stickers("front", hub, FRONT_RIM, math.radians(76), m)
    WHEELS["front_wheel"] = (hub, added_since(before))

    cyl("front axle", hub + V(0, -0.118, 0), hub + V(0, 0.118, 0), 0.0095, m.chrome)
    for s in (1, -1):
        cyl("axle nut", hub + V(0, s * 0.114, 0), hub + V(0, s * 0.13, 0), 0.015, m.chrome, sides=6)
        y = s * LEG
        cyl("axle clamp", fork(-0.045, y), fork(0.04, y), 0.029, m.engine)
        cyl("axle spacer", hub + V(0, s * 0.04, 0), hub + V(0, s * 0.07, 0), 0.017, m.alu)
        tube("fork lower", [fork(0.0, y), fork(0.2, y), fork(0.305, y)], [0.026, 0.026, 0.0275], m.frame, sides=20)
        cyl("fork seal", fork(0.3, y), fork(0.322, y), 0.029, m.engine)
        cyl("fork tube", fork(0.31, y), fork(0.615, y), 0.0182, m.chrome, sides=24)
        cyl("fork cap", fork(0.612, y), fork(0.632, y), 0.019, m.chrome, sides=8)
        cyl("fork preload", fork(0.63, y), fork(0.642, y), 0.009, m.alu, sides=6)
        # red brace clamps
        cyl("brace clamp", fork(0.283, y), fork(0.314, y), 0.0335, m.red, sides=24)
        for dx in (-0.008, 0.008):
            p = fork(0.298 + dx * 0.6, y + s * 0.03, -0.01)
            cyl("brace bolt", p, p + V(0, s * 0.012, 0), 0.0042, m.chrome, sides=6)
    beam("fork brace", fork(0.299, -LEG, -0.036), fork(0.299, LEG, -0.036), 0.028, 0.016, m.red, 0.005)
    for s in (1, -1):
        beam("brace lug", fork(0.299, s * LEG, -0.006), fork(0.299, s * LEG * 0.82, -0.036), 0.022, 0.026, m.red)
        p = fork(0.299, s * 0.05, -0.047)
        cyl("brace screw", p, p + V(0.006, 0, 0), 0.0055, m.chrome, sides=6)
    caliper(m)
    front_fender(m)
    UNSPRUNG.extend(added_since(unsprung))

    for s in (1, -1):
        cyl("fork collar", fork(0.378, s * LEG), fork(0.402, s * LEG), 0.0232, m.frame)
    for d, thick in ((0.43, 0.034), (0.585, 0.03)):
        slab_from, slab_to = fork(d, 0, 0.022), fork(d + thick, 0, 0.022)
        box("triple clamp", (slab_from + slab_to) / 2, (0.075, 0.19, thick), m.engine, (0, -RAKE, 0), 0.008)
        for s in (1, -1):
            cyl("clamp boss", fork(d - 0.002, s * LEG), fork(d + thick + 0.002, s * LEG), 0.028, m.engine)
            p = fork(d + thick / 2, s * (LEG + 0.026), 0.012)
            cyl("pinch bolt", p, p + V(0, s * 0.008, 0), 0.0055, m.chrome, sides=6)
    cyl("steering stem", fork(0.41, 0, 0.042), fork(0.63, 0, 0.042), 0.015, m.chrome)
    cyl("stem nut", fork(0.615, 0, 0.042), fork(0.636, 0, 0.042), 0.022, m.chrome, sides=6)

    brake_hose(m)
    headlight(m)
    front_plate(m)


CALIPER_ANGLE = math.radians(146)


def caliper_at():
    a = CALIPER_ANGLE
    return FRONT_HUB + V(math.cos(a), 0, math.sin(a)) * 0.128 + V(0, -0.068, 0)


def caliper(m):
    a = CALIPER_ANGLE
    out = V(math.cos(a), 0, math.sin(a))
    along = V(-math.sin(a), 0, math.cos(a))
    at = caliper_at()
    tilt = (0, -(a - math.pi / 2), 0)
    box("front caliper", at, (0.092, 0.05, 0.05), m.engine, tilt, 0.012)
    for k in (-0.026, 0.026):
        box("caliper piston", at + along * k + V(0, -0.027, 0), (0.038, 0.008, 0.038), m.engine, tilt, 0.008)
    for k in (-0.052, 0.04):
        p = at + along * k - out * 0.012
        cyl("caliper bolt", p, p + V(0, -0.03, 0), 0.0075, m.chrome, sides=8)
    text("caliper name", "NISSIN", 0.017, m.white, at + V(0, -0.0318, 0),
         (math.pi / 2, (a - math.pi / 2), 0))
    beam("caliper bracket", at - out * 0.034 + V(0, 0.01, 0), fork(0.06, -LEG + 0.012), 0.012, 0.034, m.alu)
    beam("caliper mount", at - out * 0.034 - along * 0.04 + V(0, 0.01, 0),
         fork(0.13, -LEG + 0.012), 0.012, 0.02, m.alu)
    cyl("hose union", at + along * 0.04 + V(0, -0.02, 0.006), at + along * 0.05 + V(0, -0.02, 0.022), 0.0065,
        m.chain, sides=8)


def brake_hose(m):
    a = CALIPER_ANGLE
    end = caliper_at() + V(-math.sin(a), 0, math.cos(a)) * 0.04 + V(0, -0.02, 0.01)
    tube("brake hose", [V(0.99, -0.27, 0.842), V(1.07, -0.17, 0.79), V(1.12, -0.128, 0.69),
                        slid((1.17, -0.132, 0.56), 0.5), slid((1.19, -0.128, 0.47)), slid(end)], 0.0046, m.plastic,
         sides=8, smooth=8)


def front_fender(m):
    hub = FRONT_HUB
    cross = [(-1.0, 1.0), (-0.93, 0.55), (-0.68, 0.14), (-0.34, 0.02), (0.0, 0.0), (0.34, 0.02), (0.68, 0.14),
             (0.93, 0.55), (1.0, 1.0)]
    radius = curve([(52, 0.281), (62, 0.288), (88, 0.297), (115, 0.292), (130, 0.285)])
    half = curve([(52, 0.022), (60, 0.044), (75, 0.059), (100, 0.064), (130, 0.056)])
    drop = curve([(52, 0.012), (65, 0.03), (90, 0.042), (112, 0.066), (130, 0.052)])
    rows, verts = 36, []
    for i in range(rows + 1):
        deg = 52 + (130 - 52) * i / rows
        a = math.radians(deg)
        for yf, fall in cross:
            r = radius(deg) - fall * drop(deg)
            verts.append(V(hub.x + r * math.cos(a), yf * half(deg), hub.z + r * math.sin(a)))
    k = len(cross)
    faces = [[i * k + j, i * k + j + 1, (i + 1) * k + j + 1, (i + 1) * k + j] for i in range(rows)
             for j in range(k - 1)]
    ob = mesh_object("front fender", verts, faces, m.paint, sharp=32)
    solid = ob.modifiers.new("thickness", "SOLIDIFY")
    solid.thickness, solid.offset = 0.006, 0.0
    for s in (1, -1):
        tube("fender stay", [V(1.205, s * 0.052, 0.52), fork(0.2, s * (LEG - 0.02))], 0.006, m.frame, sides=8)
        lug = V(1.262, s * 0.062, 0.553)
        ellipsoid("fender screw", lug, (0.009, 0.004, 0.009), m.engine)


def headlight(m):
    c = V(1.222, 0.0, 0.806)
    aim = V(1.0, 0.0, 0.07).normalized()
    up = V(-aim.z, 0, aim.x)

    def at(t, y=0.0, z=0.0):
        return c + aim * t + V(0, y, 0) + up * z

    lathe("lamp bucket", c, aim, [(0.0006, -0.074), (0.03, -0.07), (0.058, -0.056), (0.079, -0.032), (0.089, -0.004),
                                  (0.091, 0.022), (0.096, 0.026), (0.097, 0.044), (0.093, 0.052), (0.085, 0.053),
                                  (0.083, 0.044)], m.chrome, seg=64)
    lathe("lamp reflector", c, aim, [(0.0006, 0.03), (0.05, 0.034), (0.083, 0.045)], m.engine, seg=64)
    lathe("lamp bezel", c, aim, [(0.072, 0.042), (0.078, 0.05), (0.084, 0.048)], m.engine, seg=64)
    ring = [(-0.036, 0.052), (0.0, 0.053), (0.036, 0.052), (0.055, 0.036), (0.062, 0.006), (0.053, -0.032),
            (0.028, -0.053), (0.0, -0.058), (-0.028, -0.053), (-0.053, -0.032), (-0.062, 0.006), (-0.055, 0.036),
            (-0.036, 0.052), (0.0, 0.053)]
    tube("light guide", [at(0.053, y, z) for y, z in ring], 0.0052, m.guide, sides=10, smooth=5)
    box("guide clip", at(0.056, 0.0, -0.058), (0.008, 0.028, 0.01), m.guide, (0, -0.07, 0), 0.003)
    lathe("projector ring", c, aim, [(0.044, 0.036), (0.043, 0.056), (0.039, 0.062), (0.034, 0.058), (0.033, 0.046)],
          m.engine, seg=48)
    lathe("projector glass", c, aim, [(0.033, 0.048), (0.029, 0.062), (0.02, 0.071), (0.01, 0.076), (0.0006, 0.077)],
          m.lens, seg=48)
    for s in (1, -1):
        p = at(-0.012, s * 0.092, -0.008)
        cyl("lamp screw", p, p + V(0, s * 0.012, 0), 0.0095, m.chrome, sides=12)
        prism("lamp bracket", [(1.108, 0.688), (1.135, 0.682), (1.228, 0.79), (1.228, 0.81), (1.205, 0.812),
                               (1.12, 0.745)], s * 0.1, 0.006, m.frame)
        beam("bracket foot", V(1.12, s * 0.1, 0.705), fork(0.44, s * LEG), 0.008, 0.03, m.frame)
    tube("lamp wiring", [at(-0.07, -0.02, -0.02), V(1.11, -0.06, 0.74), V(1.07, -0.05, 0.7), V(1.02, -0.02, 0.69)],
         0.011, m.plastic, sides=8, smooth=6)


def front_plate(m):
    n = V(1.0, 0.0, 0.1).normalized()
    centre = V(1.219, 0.0, 0.681)
    plaque("front plate", centre + n * 0.004, n, (0, 0, 1), 0.182, 0.063, 0.004, m.plate, m.plastic)
    box("plate backing", centre - n * 0.005, (0.006, 0.17, 0.054), m.plastic, (0, -0.1, 0), 0.002)
    for s in (1, -1):
        tube("plate stay", [centre + V(-0.008, s * 0.06, 0), fork(0.445, s * 0.045, -0.02)], 0.006, m.frame,
             sides=8)


# ------------------------------------------------------------------- cockpit

def gauge(name, face, radius, dial, m):
    n = V(-0.52, 0.0, 0.854).normalized()
    up = V(0.854, 0.0, 0.52).normalized()
    right = up.cross(n) * -1.0
    face = Vector(face)
    lathe(name + " can", face, n, [(0.0006, -0.072), (radius * 0.55, -0.07), (radius * 0.86, -0.056),
                                   (radius * 0.94, -0.038), (radius * 0.96, -0.012), (radius * 1.08, -0.008),
                                   (radius * 1.1, 0.004), (radius * 1.02, 0.01), (radius * 0.92, 0.006),
                                   (radius * 0.9, -0.002)], m.chrome, seg=48)
    lathe(name + " band", face, n, [(radius * 0.965, -0.036), (radius * 0.985, -0.028), (radius * 0.975, -0.016)],
          m.engine, seg=48)
    seg = 40
    verts = [face] + [face + (right * math.cos(2 * math.pi * i / seg) + up * math.sin(2 * math.pi * i / seg))
                      * radius * 0.92 for i in range(seg)]
    faces = [[0, 1 + i, 1 + (i + 1) % seg] for i in range(seg)]

    def uv(i):
        if i == 0:
            return (0.5, 0.5)
        a = 2 * math.pi * (i - 1) / seg
        return (0.5 + 0.5 * math.cos(a), 0.5 + 0.5 * math.sin(a))

    ob = mesh_object(name + " dial", verts, faces, dial, face_uvs=[[uv(i) for i in f] for f in faces], sharp=30)
    if ob.data.polygons[0].normal.dot(n) < 0:
        ob.data.flip_normals()


def cockpit(m):
    gauge("speedometer", (1.138, 0.064, 0.955), 0.043, m.speedo, m)
    gauge("tachometer", (1.138, -0.064, 0.955), 0.043, m.tacho, m)
    gauge("temperature", (1.176, 0.0, 0.968), 0.025, m.temp, m)
    box("indicator panel", (1.118, 0, 0.93), (0.05, 0.05, 0.022), m.plastic, (0, -0.55, 0), 0.006)
    for i, mat in enumerate((m.reflector, m.pollen, m.guide)):
        ellipsoid("indicator", (1.114, -0.014 + 0.014 * i, 0.942), (0.0045, 0.0045, 0.003), mat, seg=12)
    box("cluster mount", (1.11, 0, 0.897), (0.075, 0.17, 0.016), m.frame, (0, -0.55, 0), 0.005)
    tube("cluster stay", [fork(0.62, 0.055, 0.02), V(1.1, 0.055, 0.893)], 0.008, m.frame, sides=8)
    tube("cluster stay", [fork(0.62, -0.055, 0.02), V(1.1, -0.055, 0.893)], 0.008, m.frame, sides=8)

    for s in (1, -1):
        cyl("bar riser", fork(0.615, s * 0.052, 0.012), V(1.058, s * 0.052, 0.884), 0.015, m.engine)
        cyl("bar clamp", V(1.058, s * 0.036, 0.887), V(1.058, s * 0.07, 0.887), 0.022, m.engine)
    bar = [V(1.058, 0, 0.887), V(1.058, 0.085, 0.887), V(1.054, 0.135, 0.898), V(1.026, 0.18, 0.893),
           V(0.985, 0.225, 0.858), V(0.962, 0.28, 0.837), V(0.915, 0.392, 0.816)]
    path = [V(p.x, -p.y, p.z) for p in bar[:0:-1]] + bar
    tube("handlebar", path, 0.0125, m.chrome, sides=16, smooth=6)
    for s in (1, -1):
        inner, outer = V(0.962, s * 0.282, 0.836), V(0.916, s * 0.392, 0.816)
        d = (outer - inner).normalized()
        cyl("grip", inner, outer, 0.0172, m.rubber, sides=20)
        cyl("grip flange", inner - d * 0.006, inner + d * 0.002, 0.022, m.rubber)
        cyl("bar end", outer, outer + d * 0.028, 0.0178, m.chrome, sides=24)
        cyl("bar end ring", outer + d * 0.028, outer + d * 0.033, 0.0155, m.red, sides=24)
        cyl("bar end cap", outer + d * 0.033, outer + d * 0.037, 0.008, m.engine, sides=16)
        perch = inner - d * 0.028
        box("switch block", inner - d * 0.02, (0.038, 0.034, 0.05), m.plastic, d.to_track_quat("Y", "Z").to_euler(),
            0.01)
        button = inner - d * 0.02 + V(-0.024, 0, 0.006)
        cyl("switch", button, button + V(-0.007, 0, 0.001), 0.007, m.reflector if s < 0 else m.alu, sides=10)
        clamp = perch - d * 0.02
        cyl("lever clamp", clamp - d * 0.012, clamp + d * 0.012, 0.0185, m.engine)
        pivot = clamp + V(0.034, s * 0.008, 0.002)
        beam("lever perch", clamp, pivot, 0.022, 0.018, m.engine)
        cyl("lever pivot", pivot - V(0, 0, 0.012), pivot + V(0, 0, 0.012), 0.0065, m.chrome, sides=8)
        tube("lever", [pivot, pivot + V(0.028, s * 0.03, -0.004), inner + V(0.056, s * 0.035, -0.006),
                       outer + V(0.048, s * 0.008, -0.01)], [0.0072, 0.0068, 0.0058, 0.0055], m.frame, sides=10,
             smooth=6)
        ellipsoid("lever ball", outer + V(0.048, s * 0.008, -0.01), (0.0085, 0.0085, 0.0085), m.frame, seg=12)
    box("master cylinder", (0.983, -0.232, 0.87), (0.038, 0.062, 0.03), m.engine, (0, 0, 0.5), 0.008)
    cyl("reservoir cap", V(0.985, -0.232, 0.884), V(0.985, -0.232, 0.894), 0.018, m.alu)
    tube("adjuster", [V(1.0, -0.215, 0.875), V(1.03, -0.2, 0.925)], 0.0055, m.red, sides=10)
    ellipsoid("adjuster knob", (1.032, -0.199, 0.928), (0.009, 0.009, 0.009), m.chrome, seg=12)
    # ignition, key and the little flower hanging from it
    lathe("ignition", (1.022, 0, 0.842), (-0.35, 0, 0.94), [(0.022, -0.02), (0.022, 0.008), (0.018, 0.014),
                                                            (0.0006, 0.014)], m.chrome, seg=32)
    box("key", (1.012, 0, 0.87), (0.006, 0.02, 0.028), m.engine, (0, -0.35, 0), 0.002)
    tube("key ring", [V(1.01, 0.008 * math.cos(t), 0.886 + 0.008 * math.sin(t))
                      for t in (math.pi * i / 6 for i in range(13))], 0.0012, m.chrome, sides=6)
    bloom = V(0.984, 0.008, 0.87)
    tube("charm cord", [V(1.008, 0.004, 0.882), V(0.994, 0.008, 0.884), bloom], 0.0012, m.chain, sides=6)
    for i in range(7):
        t = 2 * math.pi * i / 7
        ellipsoid("petal", bloom + V(0, 0.0105 * math.cos(t), 0.0105 * math.sin(t)), (0.0035, 0.0072, 0.0072),
                  m.petal, seg=12)
    ellipsoid("flower centre", bloom + V(-0.003, 0, 0), (0.0055, 0.0085, 0.0085), m.pollen, seg=12)
    # cables
    tube("clutch cable", [V(0.985, 0.235, 0.85), V(1.08, 0.13, 0.83), V(1.08, 0.075, 0.72), V(0.98, 0.075, 0.62),
                          V(0.8, 0.12, 0.52), V(0.66, 0.135, 0.43), V(0.62, 0.135, 0.38)], 0.0036, m.plastic, sides=8,
         smooth=8)
    tube("throttle cable", [V(0.985, -0.245, 0.852), V(1.075, -0.12, 0.845), V(1.085, -0.06, 0.75),
                            V(0.97, -0.07, 0.67), V(0.76, -0.06, 0.56), V(0.66, -0.03, 0.47)], 0.0034, m.plastic,
         sides=8, smooth=8)
    tube("speedometer cable", [V(1.14, 0.064, 0.89), V(1.15, 0.12, 0.74), slid((1.2, 0.128, 0.53), 0.5),
                               slid((1.26, 0.11, 0.37)), slid(FRONT_HUB + V(0, 0.062, 0.012))], 0.0038, m.plastic,
         sides=8, smooth=8)


# ------------------------------------------------------------------ bodywork

TANK_TOP = curve([(0.425, 0.69), (0.441, 0.7165), (0.492, 0.7575), (0.533, 0.783), (0.574, 0.793), (0.646, 0.797),
                  (0.748, 0.798), (0.851, 0.793), (0.953, 0.784), (0.989, 0.764), (1.004, 0.744)])
TANK_BOTTOM = curve([(0.425, 0.665), (0.45, 0.622), (0.49, 0.592), (0.60, 0.595), (0.69, 0.603), (0.76, 0.63),
                     (0.835, 0.665), (0.91, 0.70), (0.95, 0.724), (1.004, 0.74)])
TANK_WIDTH = curve([(0.425, 0.062), (0.50, 0.108), (0.60, 0.134), (0.72, 0.14), (0.85, 0.126), (0.93, 0.102),
                    (0.98, 0.076), (1.004, 0.046)])
TANK_WIDEST = curve([(0.425, 0.674), (0.55, 0.696), (0.70, 0.706), (0.85, 0.722), (0.95, 0.737), (1.004, 0.742)])
TANK_FOOT = curve([(0.425, 0.045), (0.60, 0.095), (0.80, 0.092), (0.95, 0.062), (1.004, 0.03)])


def tank(m):
    paint, pair = m.liveries["tank"]
    x0, x1 = 0.425, 1.004
    rings = []
    for x in stations(x0, x1, 44):
        k = 0.4 + 0.6 * softness(x, x0, x1, 0.035)
        top = TANK_TOP(x)
        low = min(TANK_BOTTOM(x), top - 0.004)
        wide = min(max(TANK_WIDEST(x), low + 0.001), top - 0.002)
        rings.append(around(x, section(TANK_WIDTH(x) * k, top, wide, low, TANK_FOOT(x) * k, 2.7, 3.0)))
    loft("tank", rings, pair, pick=lambda c: 1 if c.y > 0 else 0, uv=paint.uv)
    top = TANK_TOP(0.775)
    lathe("fuel cap", (0.775, 0, top - 0.004), (0, 0, 1), [(0.043, 0.0), (0.042, 0.008), (0.036, 0.012),
                                                          (0.03, 0.01), (0.0006, 0.012)], m.chrome, seg=40)
    lathe("cap insert", (0.775, 0, top + 0.008), (0, 0, 1), [(0.026, 0.0), (0.024, 0.005), (0.0006, 0.006)],
          m.engine, seg=32)
    box("key slot", (0.79, 0, top + 0.0145), (0.018, 0.005, 0.002), m.chrome, bevel=0.001)


SEAT_TOP = curve([(-0.19, 0.808), (-0.164, 0.81), (-0.103, 0.793), (-0.041, 0.775), (0.031, 0.757), (0.082, 0.744),
                  (0.133, 0.72), (0.184, 0.686), (0.235, 0.668), (0.287, 0.655), (0.338, 0.651), (0.369, 0.666),
                  (0.389, 0.691), (0.42, 0.713), (0.441, 0.72), (0.466, 0.711), (0.486, 0.685)])
SEAT_BOTTOM = curve([(-0.19, 0.79), (-0.15, 0.782), (-0.07, 0.755), (0.035, 0.726), (0.09, 0.708), (0.118, 0.69),
                     (0.15, 0.652), (0.201, 0.638), (0.277, 0.608), (0.353, 0.588), (0.385, 0.607), (0.424, 0.632),
                     (0.465, 0.668), (0.486, 0.672)])
SEAT_WIDTH = curve([(-0.19, 0.05), (-0.10, 0.072), (0.05, 0.086), (0.18, 0.112), (0.29, 0.124), (0.38, 0.104),
                    (0.45, 0.07), (0.486, 0.04)])


def seat(m):
    x0, x1 = -0.19, 0.486
    rings = []
    for x in stations(x0, x1, 48):
        k = 0.45 + 0.55 * softness(x, x0, x1, 0.035)
        top = SEAT_TOP(x)
        low = min(SEAT_BOTTOM(x), top - 0.012)
        w = SEAT_WIDTH(x) * k
        rings.append(around(x, section(w, top, max(low + 0.002, top - 0.03), low, w * 0.93, 3.0, 4.0)))
    loft("seat", rings, m.seat, sharp=50)


TAIL_TOP = curve([(-0.282, 0.808), (-0.21, 0.804), (-0.175, 0.799), (-0.138, 0.781), (-0.058, 0.756),
                  (0.043, 0.729), (0.098, 0.71), (0.123, 0.69), (0.146, 0.664), (0.194, 0.645), (0.27, 0.618),
                  (0.346, 0.595)])
TAIL_BOTTOM = curve([(-0.282, 0.716), (-0.247, 0.705), (-0.20, 0.69), (-0.16, 0.679), (-0.084, 0.65),
                     (-0.008, 0.616), (0.068, 0.58), (0.144, 0.558), (0.245, 0.549), (0.321, 0.553), (0.346, 0.573)])
TAIL_WIDTH = curve([(-0.282, 0.076), (-0.22, 0.09), (-0.12, 0.099), (0.0, 0.106), (0.12, 0.113), (0.22, 0.113),
                    (0.30, 0.104), (0.346, 0.09)])


def rear_face(z):
    """x of the tail's slanting rear face at height z."""
    return -0.286 + 0.22 * max(0.0, 0.808 - z)


def tail(m):
    paint, pair = m.liveries["tail"]
    x0, x1 = -0.282, 0.346
    rings = []
    for x in stations(x0, x1, 44):
        k = 0.55 + 0.45 * softness(x, x0 - 0.012, x1, 0.04)
        top = TAIL_TOP(x)
        low = min(TAIL_BOTTOM(x), top - 0.008)
        w = TAIL_WIDTH(x) * k
        ring = around(x, section(w, top, low + (top - low) * 0.52, low, w * 0.74, 4.2, 3.2))
        lean = max(0.0, 1 - (x - x0) / 0.075)  # the rear face slopes
        for p in ring:
            p.x += 0.22 * (0.808 - p.z) * lean - 0.004 * lean
        rings.append(ring)
    loft("tail", rings, pair, pick=lambda c: 1 if c.y > 0 else 0, uv=paint.uv, sharp=40)
    tail_light(m)
    grab_rail(m)


def tail_light(m):
    def lamp(name, outline, proud, depth, mat):
        n = len(outline)
        verts = [(rear_face(z) - proud, y, z) for y, z in outline]
        verts += [(rear_face(z) - proud + depth, y, z) for y, z in outline]
        faces = [list(range(n))[::-1], list(range(n, 2 * n))]
        faces += [[i, (i + 1) % n, (i + 1) % n + n, i + n] for i in range(n)]
        ob = mesh_object(name, verts, faces, mat, sharp=35)
        mod = ob.modifiers.new("bevel", "BEVEL")
        mod.width, mod.segments, mod.limit_method = 0.004, 3, "ANGLE"

    half = [(0.064, 0.789), (0.074, 0.775), (0.06, 0.737), (0.047, 0.728)]
    outline = half + [(-y, z) for y, z in half[::-1]]
    lamp("tail light surround", [(y * 1.1, 0.758 + (z - 0.758) * 1.14) for y, z in outline], 0.006, 0.02, m.plastic)
    lamp("tail lens", outline, 0.012, 0.012, m.tail)
    lamp("tail lens rib", [(0.05, 0.752), (0.05, 0.756), (-0.05, 0.756), (-0.05, 0.752)], 0.0135, 0.006, m.reflector)


def grab_rail(m):
    half = [V(0.016, 0.108, 0.737), V(-0.045, 0.109, 0.755), V(-0.092, 0.107, 0.772), V(-0.119, 0.103, 0.798),
            V(-0.141, 0.098, 0.822), V(-0.164, 0.089, 0.839), V(-0.183, 0.067, 0.843), V(-0.193, 0.037, 0.843),
            V(-0.196, 0, 0.843)]
    path = [V(p.x, -p.y, p.z) for p in half] + half[-2::-1]
    tube("grab rail", path, 0.0108, m.chrome, sides=14, smooth=6)
    for s in (1, -1):
        cyl("rail foot", V(-0.082, s * 0.106, 0.769), V(-0.077, s * 0.086, 0.755), 0.009, m.chrome)
        cyl("rail foot", V(-0.158, s * 0.091, 0.837), V(-0.158, s * 0.07, 0.8), 0.009, m.chrome)
        ellipsoid("rail end", (0.016, s * 0.108, 0.737), (0.012, 0.011, 0.011), m.chrome, seg=12)


def side_panels(m):
    outline = sides([(0.05, 0.562), (0.15, 0.55), (0.25, 0.552), (0.305, 0.562), (0.34, 0.583), (0.37, 0.606),
                     (0.41, 0.615), (0.46, 0.597), (0.51, 0.57), (0.575, 0.518), (0.505, 0.473), (0.45, 0.449),
                     (0.40, 0.443), (0.33, 0.455), (0.30, 0.478), (0.22, 0.49), (0.12, 0.518)], -0.108)

    def half(x, z):
        return 0.108 - 0.5 * max(0.0, 0.5 - z) * max(0.0, x - 0.3)

    slab("side panel", outline, half, m.grey, r=0.02)
    for s in (1, -1):
        prism("panel groove", sides([(0.352, 0.515), (0.405, 0.523), (0.495, 0.488), (0.478, 0.474), (0.40, 0.49)],
                                    -0.108), s * 0.108, 0.003, m.engine, 0.001)
        prism("panel crease", sides([(0.20, 0.537), (0.36, 0.553), (0.548, 0.512), (0.545, 0.507), (0.36, 0.545),
                                     (0.20, 0.53)], -0.108), s * 0.108, 0.004, m.grey, 0.0012)
    x, z = side(0.30, 0.467, -0.11)
    cyl("seat lock", V(x, -0.098, z), V(x, -0.116, z), 0.015, m.chrome)
    cyl("seat lock core", V(x, -0.115, z), V(x, -0.118, z), 0.009, m.engine)
    box("lock housing", (x + 0.004, -0.094, z + 0.004), (0.062, 0.03, 0.046), m.grey, (0, 0.3, 0), 0.012)

    slab("inner panel", [(0.34, 0.60), (0.45, 0.622), (0.64, 0.61), (0.70, 0.57), (0.58, 0.50), (0.45, 0.495),
                         (0.34, 0.55)], 0.088, m.plastic, r=0.012)
    slab("under tail", [(-0.19, 0.70), (-0.05, 0.66), (0.08, 0.60), (0.22, 0.565), (0.33, 0.562), (0.30, 0.50),
                        (0.12, 0.52), (-0.04, 0.60), (-0.19, 0.665)], 0.072, m.plastic, r=0.012)


def shroud(m):
    paint, pair = m.liveries["shroud"]
    outline = sides([(0.70, 0.578), (0.752, 0.62), (0.83, 0.659), (0.873, 0.69), (0.895, 0.697), (0.935, 0.69),
                     (1.00, 0.662), (1.05, 0.632), (1.104, 0.595), (1.06, 0.567), (1.025, 0.537), (1.00, 0.515),
                     (0.975, 0.50), (0.935, 0.503), (0.90, 0.511), (0.85, 0.534), (0.79, 0.548), (0.73, 0.562)],
                    -0.175, -0.17)
    wide = curve([(0.69, 0.138), (0.80, 0.172), (0.90, 0.197), (0.96, 0.201), (1.04, 0.19), (1.11, 0.13)])

    def outer(x, z):
        return wide(x) - 0.45 * max(0.0, z - 0.615) - 0.1 * max(0.0, 0.53 - z)

    def under(x, z):  # the black cover below: tucked in at the top, standing clear of the radiator lower down
        t = min(1.0, max(0.0, (0.54 - z) / 0.08))
        y = (1 - t) * (outer(x, max(z, 0.5)) - 0.012) + t * (0.186 - 0.12 * max(0.0, 0.42 - z))
        return max(y, 0.188 - max(0.0, x - 1.055))  # never across the radiator's end tank

    lower = [(0.83, 0.545), (0.90, 0.535), (0.975, 0.515), (1.035, 0.542), (1.072, 0.557), (1.047, 0.50),
             (1.022, 0.437), (0.996, 0.346), (0.972, 0.336), (0.918, 0.344), (0.902, 0.40), (0.878, 0.46),
             (0.86, 0.50)]
    for s, mat in ((-1, pair[0]), (1, pair[1])):
        panel("shroud", outline, outer, 0.014, s, [mat, m.plastic, m.plastic], r=0.009, uv=paint.uv, step=0.012)
        panel("lower shroud", lower, under, 0.012, s, m.paint, r=0.008)
        for x, z in ((1.042, 0.59), (0.955, 0.385)):
            p = V(x, s * (outer(x, z) + 0.001 if z > 0.5 else under(x, z)), z)
            ellipsoid("shroud screw", p, (0.008, 0.004, 0.008), m.engine, seg=12)


def radiator(m):
    tilt = (0, -0.14, 0)
    core = V(0.974, 0, 0.462)
    face = V(math.cos(0.14), 0, math.sin(0.14))
    rise = V(-math.sin(0.14), 0, math.cos(0.14))
    box("radiator core", core, (0.03, 0.262, 0.17), m.engine, tilt, 0.003)
    front = core + face * 0.0175
    slope, high, wide = 0.75, 0.083, 0.131  # diamonds clipped to the core
    for i in range(48):
        y0 = -wide - slope * high + i * 0.008
        for lean in (-1, 1):
            lo, hi = sorted(((-wide - y0) / (slope * lean), (wide - y0) / (slope * lean)))
            lo, hi = max(lo, -high), min(hi, high)
            if hi - lo > 0.008:
                cyl("radiator mesh", front + V(0, y0 + slope * lean * lo, 0) + rise * lo,
                    front + V(0, y0 + slope * lean * hi, 0) + rise * hi, 0.00065, m.satin, sides=4)
    for s in (1, -1):
        box("radiator tank", core + V(0, s * 0.147, 0) + face * 0.002, (0.052, 0.034, 0.198), m.alu, tilt, 0.014)
    for d in (-0.089, 0.089):
        box("radiator rail", core + rise * d, (0.038, 0.262, 0.012), m.satin, tilt, 0.004)
    cyl("radiator cap", core + rise * 0.094 + V(0, -0.09, 0), core + rise * 0.113 + V(0, -0.09, 0), 0.014, m.chrome)
    tube("coolant hose", [core + rise * -0.07 + V(-0.018, -0.14, 0), V(0.932, -0.152, 0.345), V(0.895, -0.152, 0.31),
                          V(0.845, -0.148, 0.296)], 0.0175, m.plastic, sides=14, smooth=8)
    tube("coolant hose", [core + rise * 0.07 + V(-0.012, 0.12, 0), V(0.90, 0.11, 0.525), V(0.82, 0.05, 0.53),
                          V(0.78, 0.0, 0.508)], 0.016, m.plastic, sides=14, smooth=8)


# --------------------------------------------------------------------- frame

def frame(m):
    def pipe(name, points, radius, smooth=8, mat=None):
        tube(name, points, radius, mat or m.frame, sides=14, smooth=smooth)

    cyl("head tube", fork(0.455, 0, 0.045), fork(0.585, 0, 0.045), 0.033, m.frame, sides=28)
    for s in (1, -1):
        pipe("main spar", [V(1.025, s * 0.035, 0.732), V(0.945, s * 0.115, 0.722), V(0.81, s * 0.172, 0.655),
                           V(0.66, s * 0.158, 0.575), V(0.52, s * 0.128, 0.497), V(0.455, s * 0.11, 0.435),
                           V(0.447, s * 0.10, 0.36)], 0.0152)
        pipe("down tube", [V(1.04, s * 0.025, 0.69), V(0.965, s * 0.062, 0.575), V(0.895, s * 0.082, 0.39),
                           V(0.84, s * 0.088, 0.24), V(0.76, s * 0.085, 0.195), V(0.57, s * 0.09, 0.205),
                           V(0.48, s * 0.098, 0.262)], 0.0135)
        pipe("top rail", [V(1.02, s * 0.03, 0.73), V(0.82, s * 0.06, 0.66), V(0.62, s * 0.07, 0.59),
                          V(0.47, s * 0.085, 0.50)], 0.012)
        prism("pivot plate", [(0.415, 0.235), (0.49, 0.235), (0.505, 0.30), (0.495, 0.405), (0.44, 0.425),
                              (0.415, 0.36)], s * 0.108, 0.011, m.frame, 0.004)
        pipe("subframe", [V(0.49, s * 0.09, 0.53), V(0.31, s * 0.078, 0.545), V(0.08, s * 0.07, 0.625),
                          V(-0.17, s * 0.06, 0.728)], 0.012)
        pipe("subframe strut", [V(0.455, s * 0.10, 0.42), V(0.27, s * 0.088, 0.49), V(0.09, s * 0.072, 0.615)],
             0.01)
        cyl("frame bung", V(1.0, s * 0.052, 0.64), V(1.0, s * 0.07, 0.64), 0.011, m.chrome, sides=12)
    for x, y, z, r in ((0.96, 0.066, 0.57, 0.012), (0.47, 0.09, 0.50, 0.013), (0.31, 0.078, 0.545, 0.011),
                       (-0.16, 0.06, 0.724, 0.01), (0.80, 0.086, 0.21, 0.012), (0.50, 0.096, 0.245, 0.012)):
        cyl("cross member", V(x, -y, z), V(x, y, z), r, m.frame)
    cyl("swingarm pivot", V(0.455, -0.128, 0.345), V(0.455, 0.128, 0.345), 0.014, m.chrome)
    for s in (1, -1):
        cyl("pivot nut", V(0.455, s * 0.114, 0.345), V(0.455, s * 0.132, 0.345), 0.021, m.engine, sides=6)
        cyl("pivot cap", V(0.455, s * 0.131, 0.345), V(0.455, s * 0.137, 0.345), 0.012, m.chrome)


# -------------------------------------------------------------------- engine

def screws(points, y, s, m, r=0.0062):
    for x, z in points:
        cyl("case screw", V(x, y, z), V(x, y + s * 0.007, z), r, m.chrome, sides=8)
        cyl("screw socket", V(x, y + s * 0.0068, z), V(x, y + s * 0.0076, z), r * 0.45, m.dark, sides=6)


def engine(m):
    slab("crankcase", [(0.485, 0.36), (0.52, 0.405), (0.60, 0.42), (0.74, 0.405), (0.815, 0.365), (0.835, 0.29),
                       (0.805, 0.225), (0.73, 0.19), (0.58, 0.19), (0.50, 0.225), (0.47, 0.29)], 0.105, m.engine,
         r=0.028, step=0.016)
    slab("gearbox", [(0.45, 0.30), (0.47, 0.39), (0.53, 0.42), (0.57, 0.36), (0.55, 0.25), (0.48, 0.24)], 0.085,
         m.engine, r=0.018)

    # barrel and head, tipped towards the front wheel
    lean = math.radians(22)
    up = V(math.sin(lean), 0, math.cos(lean))
    base = V(0.722, 0, 0.392)
    turn = (0, lean, 0)
    box("barrel", base + up * 0.04, (0.11, 0.128, 0.08), m.champagne, turn, 0.014)
    for i in range(5):
        d = 0.018 + i * 0.0145
        box("cooling fin", base + up * d, (0.142 - i * 0.003, 0.175 - i * 0.008, 0.0062), m.champagne, turn, 0.0026)
    box("cylinder head", base + up * 0.102, (0.128, 0.138, 0.04), m.champagne, turn, 0.014)
    box("head cover", base + up * 0.131, (0.098, 0.11, 0.02), m.engine, turn, 0.008)
    plug = base + up * 0.142
    cyl("plug", plug, plug + up * 0.022, 0.011, m.chrome, sides=8)
    cyl("plug cap", plug + up * 0.02, plug + up * 0.046, 0.015, m.plastic, sides=12)
    tube("plug wire", [plug + up * 0.045, V(0.77, -0.03, 0.575), V(0.66, -0.04, 0.55), V(0.55, -0.03, 0.50)], 0.0052,
         m.plastic, sides=8, smooth=8)
    for s in (1, -1):
        for dx, dz in ((-0.044, 0.1), (0.044, 0.1)):
            p = base + up * dz + V(dx * math.cos(lean), s * 0.069, -dx * math.sin(lean))
            cyl("head bolt", p, p + V(0, s * 0.01, 0), 0.0065, m.chrome, sides=8)
    # exhaust power-valve cover and the red cable fittings beside it
    box("valve cover", (0.778, -0.085, 0.425), (0.05, 0.03, 0.052), m.engine, turn, 0.01)
    screws([(0.778, 0.425)], -0.1, -1, m)
    for a, b in (((0.785, 0.386), (0.83, 0.43)), ((0.80, 0.372), (0.845, 0.414))):
        cyl("cable fitting", V(a[0], -0.11, a[1]), V(b[0], -0.104, b[1]), 0.0062, m.red, sides=10)
    cyl("valve adjuster", V(0.662, -0.118, 0.408), V(0.724, -0.118, 0.405), 0.0095, m.red, sides=8)
    cyl("adjuster nut", V(0.69, -0.118, 0.407), V(0.70, -0.118, 0.406), 0.013, m.red, sides=6)
    box("adjuster mount", (0.70, -0.108, 0.392), (0.036, 0.018, 0.02), m.engine, bevel=0.005)

    # carburettor and air box behind the barrel
    box("carburettor", (0.635, -0.01, 0.445), (0.07, 0.066, 0.068), m.alu, (0, -0.12, 0), 0.014)
    cyl("float bowl", V(0.635, -0.01, 0.415), V(0.635, -0.01, 0.39), 0.028, m.alu)
    tube("intake", [V(0.66, 0, 0.445), V(0.70, 0, 0.43)], 0.026, m.plastic)
    slab("air box", [(0.44, 0.43), (0.46, 0.52), (0.55, 0.545), (0.60, 0.505), (0.585, 0.425), (0.50, 0.40)], 0.082,
         m.plastic, r=0.022)
    tube("carb boot", [V(0.585, -0.005, 0.455), V(0.612, -0.008, 0.45)], 0.033, m.rubber)

    clutch_side(m)
    magneto_side(m)
    exhaust(m)


def clutch_side(m):
    centre = V(0.628, -0.118, 0.303)
    drum("clutch cover", centre, 0.084, 0.022, m.engine, 0.012, 56)
    drum("clutch dome", centre + V(0, -0.025, 0), 0.062, 0.009, m.engine, 0.007, 48)
    revolve("dome lip", [(0.05, -0.0022), (0.054, -0.0022), (0.054, 0.0022), (0.05, 0.0022)],
            centre + V(0, -0.035, 0), m.frame, seg=48)
    screws([(centre.x + 0.073 * math.cos(a), centre.z + 0.073 * math.sin(a))
            for a in (math.radians(v) for v in (20, 75, 125, 165, 215, 265, 318))], -0.139, -1, m)
    screws([(centre.x + dx, centre.z + dz) for dx, dz in ((-0.034, 0.03), (0.034, 0.03), (-0.036, -0.03),
                                                          (0.036, -0.03))], -0.151, -1, m, 0.0048)
    box("team badge", (0.644, -0.1535, 0.298), (0.054, 0.003, 0.021), m.white, bevel=0.001)
    text("badge name", "Kawasaki", 0.0128, m.engine, (0.644, -0.1555, 0.3015), (math.pi / 2, 0, 0))
    text("badge team", "Racing Team", 0.0064, m.engine, (0.644, -0.1555, 0.2925), (math.pi / 2, 0, 0))
    box("tuner badge", (0.645, -0.153, 0.343), (0.024, 0.003, 0.015), m.white, bevel=0.001)
    text("tuner name", "TRD", 0.009, m.engine, (0.645, -0.155, 0.343), (math.pi / 2, 0, 0))

    drum("oil cap seat", V(0.732, -0.118, 0.363), 0.03, 0.016, m.engine, 0.006)
    cyl("oil cap", V(0.732, -0.133, 0.363), V(0.732, -0.146, 0.363), 0.019, m.red, sides=24)
    cyl("oil cap key", V(0.732, -0.146, 0.363), V(0.732, -0.151, 0.363), 0.01, m.red, sides=6)

    slab("pump cover", [(0.737, 0.33), (0.752, 0.342), (0.785, 0.336), (0.80, 0.318), (0.806, 0.287),
                        (0.79, 0.262), (0.762, 0.252), (0.74, 0.265), (0.727, 0.30)], 0.02, m.red, r=0.01, y=-0.128,
         step=0.012)
    cyl("pump boss", V(0.768, -0.11, 0.298), V(0.768, -0.152, 0.298), 0.022, m.red)
    cyl("pump outlet", V(0.79, -0.14, 0.296), V(0.848, -0.146, 0.296), 0.018, m.red)
    cyl("hose clamp", V(0.836, -0.146, 0.296), V(0.848, -0.146, 0.296), 0.0198, m.chrome)
    text("pump name", "UNIMAX", 0.012, m.white, (0.77, -0.1525, 0.297), (math.pi / 2, 0, 0))
    screws([(0.737, 0.265), (0.795, 0.338), (0.765, 0.258)], -0.148, -1, m, 0.0055)

    for x, z, r in ((0.502, 0.308, 0.024), (0.508, 0.262, 0.0165)):
        cyl("frame cap", V(x, -0.096, z), V(x, -0.134, z), r, m.chrome, sides=28)
        ellipsoid("frame cap dome", (x, -0.134, z), (r * 0.86, 0.007, r * 0.86), m.chrome)
    screws([(0.545, 0.375), (0.555, 0.215), (0.60, 0.215), (0.665, 0.212), (0.722, 0.22), (0.772, 0.205),
            (0.81, 0.245), (0.573, 0.322)], -0.108, -1, m)
    cyl("drain plug", V(0.635, -0.095, 0.214), V(0.635, -0.113, 0.214), 0.012, m.engine, sides=6)
    cyl("clutch arm", V(0.562, -0.125, 0.33), V(0.562, -0.125, 0.40), 0.008, m.engine)
    tube("breather", [V(0.562, -0.126, 0.38), V(0.60, -0.13, 0.46), V(0.66, -0.132, 0.492), V(0.74, -0.125, 0.49)],
         0.0085, m.plastic, sides=10, smooth=8)
    tube("lower pipe", [V(0.55, -0.112, 0.235), V(0.60, -0.115, 0.197), V(0.72, -0.115, 0.198),
                        V(0.79, -0.112, 0.232)], 0.0065, m.alu, sides=8, smooth=8)
    tube("oil line", [V(0.578, -0.118, 0.345), V(0.55, -0.12, 0.40), V(0.56, -0.10, 0.47)], 0.006, m.plastic,
         sides=8, smooth=6)


def magneto_side(m):
    centre = V(0.665, 0.116, 0.308)
    drum("magneto cover", centre, 0.078, 0.022, m.engine, 0.014, 48)
    drum("magneto dome", centre + V(0, 0.024, 0), 0.052, 0.008, m.engine, 0.007, 40)
    cyl("timing cap", V(0.688, 0.145, 0.325), V(0.688, 0.156, 0.325), 0.015, m.red, sides=8)
    box("magneto badge", (0.655, 0.1495, 0.30), (0.04, 0.003, 0.014), m.white, bevel=0.001)
    screws([(centre.x + 0.066 * math.cos(a), centre.z + 0.066 * math.sin(a))
            for a in (math.radians(v) for v in (30, 110, 190, 260, 330))], 0.137, 1, m)
    # red cut-out guard over the front sprocket
    at = V(0.545, 0.124, 0.335)
    revolve("sprocket guard ring", [(0.05, -0.006), (0.064, -0.005), (0.064, 0.005), (0.05, 0.006)], at, m.red, seg=48)
    drum("sprocket guard hub", at, 0.018, 0.007, m.red, 0.004, 24)
    for i in range(5):
        a = 2 * math.pi * i / 5 + 0.3
        beam("sprocket guard spoke", at + V(0.012 * math.cos(a), 0, 0.012 * math.sin(a)),
             at + V(0.054 * math.cos(a + 0.45), 0, 0.054 * math.sin(a + 0.45)), 0.008, 0.012, m.red, 0.003)
        p = at + V(0.057 * math.cos(a), 0.005, 0.057 * math.sin(a))
        cyl("guard screw", p, p + V(0, 0.006, 0), 0.005, m.chrome, sides=8)


def exhaust(m):
    path = [V(0.815, -0.012, 0.425), V(0.862, -0.045, 0.40), V(0.882, -0.078, 0.315), V(0.862, -0.092, 0.222),
            V(0.795, -0.095, 0.152), V(0.685, -0.095, 0.126), V(0.565, -0.095, 0.124), V(0.47, -0.10, 0.142),
            V(0.40, -0.11, 0.174), V(0.34, -0.125, 0.22), V(0.295, -0.136, 0.282), V(0.262, -0.142, 0.345),
            V(0.215, -0.147, 0.392), V(0.158, -0.15, 0.412)]
    radii = [0.022, 0.025, 0.031, 0.042, 0.054, 0.061, 0.061, 0.052, 0.040, 0.029, 0.023, 0.022, 0.022, 0.023]
    tube("expansion chamber", path, radii, m.matte, sides=28, smooth=8)
    cyl("exhaust flange", V(0.81, -0.008, 0.428), V(0.832, -0.022, 0.419), 0.033, m.engine)
    for p in ((0.80, 0.0, 0.44), (0.828, 0.0, 0.415)):
        cyl("flange nut", V(p[0], -0.02, p[2]), V(p[0], -0.052, p[2]), 0.007, m.chrome, sides=6)
    box("chamber patch", (0.652, -0.155, 0.135), (0.062, 0.006, 0.026), m.engine, bevel=0.002)

    a, b = V(0.166, -0.15, 0.408), V(-0.074, -0.15, 0.548)
    axis = (b - a).normalized()
    length = (b - a).length
    cyl("muffler inlet", a - axis * 0.012, a + axis * 0.036, 0.027, m.satin, r2=0.044, sides=36)
    cyl("muffler", a + axis * 0.036, b, 0.0455, m.satin, sides=48)
    for d, r, mat in ((0.036, 0.048, m.chrome), (0.072, 0.0485, m.engine), (length - 0.006, 0.048, m.chrome),
                      (0.102, 0.047, m.chrome)):
        cyl("muffler band", a + axis * d, a + axis * (d + 0.016), r, mat, sides=48)
    cyl("muffler end", b + axis * 0.01, b + axis * 0.024, 0.04, m.chrome, r2=0.026, sides=36)
    cyl("stinger", b + axis * 0.02, b + axis * 0.068, 0.0135, m.heat)
    cyl("stinger bore", b + axis * 0.068, b + axis * 0.069, 0.0095, m.dark)
    mid = a + axis * (length * 0.68) + V(0, -0.047, 0)
    pitch = math.atan2(axis.z, -axis.x)
    box("muffler badge", mid, (0.082, 0.003, 0.031), m.engine, (0, pitch, 0), 0.004)
    text("muffler name", "EXC", 0.028, m.white, mid + V(0, -0.0024, 0), (math.pi / 2, pitch, 0))
    # silver hanger up to the frame
    for dz in (-0.011, 0.011):
        cyl("hanger link", V(0.115, -0.14, 0.474 + dz * 0.4), V(0.27, -0.128, 0.458 + dz), 0.0065, m.alu, sides=10)
    for p in (V(0.115, -0.145, 0.474), V(0.27, -0.135, 0.458)):
        cyl("hanger eye", p + V(0, -0.008, 0), p + V(0, 0.012, 0), 0.016, m.alu)
        cyl("hanger bolt", p + V(0, -0.014, 0), p + V(0, -0.006, 0), 0.007, m.chrome, sides=8)


# ----------------------------------------------------------------- rear end

def rear_end(m):
    hub = REAR_HUB
    before = set(MODEL.objects)
    wheel("rear", hub, REAR_TYRE, REAR_RIM, 0.052, 0.044, m)
    disc("rear disc", hub, -0.064, 0.098, 0.068, 6, 6, m)
    rim_stickers("rear", hub, REAR_RIM, math.radians(170), m)
    for s in (-1, 1):  # the yellow dash on the rim
        a0, a1 = math.radians(196), math.radians(214)
        y = s * (REAR_RIM[1] / 2 + 0.0004)
        pts = [a0 + (a1 - a0) * i / 12 for i in range(13)]
        verts = [hub + V(r * math.cos(a), y, r * math.sin(a)) for r in (REAR_RIM[0] - 0.017, REAR_RIM[0] - 0.008)
                 for a in pts]
        mesh_object("rim dash", verts, [[i, i + 1, i + 14, i + 13] for i in range(12)], m.yellow)
    spinning = added_since(before)
    WHEELS["rear_wheel"] = (hub, spinning + sprocket_and_chain(m))

    cyl("rear axle", hub + V(0, -0.118, 0), hub + V(0, 0.118, 0), 0.01, m.chrome)
    for s in (1, -1):
        arm = [(0.47, 0.375), (0.475, 0.315), (0.20, 0.292), (-0.045, 0.262), (-0.052, 0.308), (0.02, 0.318),
               (0.20, 0.335)]
        prism("swingarm", arm, s * 0.093, 0.028, m.frame, 0.007)
        box("adjuster plate", (0.012, s * 0.108, 0.287), (0.092, 0.004, 0.036), m.alu, bevel=0.0012)
        box("adjuster cap", (-0.048, s * 0.093, 0.286), (0.022, 0.034, 0.052), m.red, bevel=0.007)
        cyl("axle nut", hub + V(0, s * 0.108, 0), hub + V(0, s * 0.126, 0), 0.018, m.chrome, sides=6)
        cyl("axle end", hub + V(0, s * 0.124, 0), hub + V(0, s * 0.134, 0), 0.0105, m.alu)
        cyl("adjuster screw", V(-0.058, s * 0.108, 0.288), V(-0.076, s * 0.108, 0.29), 0.0055, m.chrome, sides=6)
    text("swingarm mark", "XYZ", 0.012, m.engine, (0.038, -0.1105, 0.287), (math.pi / 2, 0, 0))
    cyl("swingarm brace", V(0.33, -0.08, 0.318), V(0.33, 0.08, 0.318), 0.019, m.frame)
    for s in (1, -1):
        tube("swingarm truss", [V(0.40, s * 0.093, 0.34), V(0.27, s * 0.093, 0.268), V(0.08, s * 0.093, 0.276)],
             0.009, m.frame, sides=10)

    rear_brake(m)
    shock(m)
    rear_fender(m)


def rear_brake(m):
    hub = REAR_HUB
    at = hub + V(-0.036, -0.07, 0.102)
    box("rear caliper", at, (0.084, 0.04, 0.046), m.engine, (0, -0.33, 0), 0.012)
    cyl("caliper emblem", at + V(0, -0.02, 0), at + V(0, -0.0225, 0), 0.013, m.white, sides=24)
    cyl("emblem centre", at + V(0, -0.022, 0), at + V(0, -0.0232, 0), 0.0085, m.engine, sides=24)
    for dx in (-0.033, 0.033):
        p = at + V(dx, -0.02, dx * 0.34 + 0.006)
        cyl("caliper bolt", p, p + V(0, -0.008, 0), 0.0065, m.chrome, sides=8)
    prism("caliper carrier", [(-0.064, 0.376), (-0.008, 0.362), (0.022, 0.335), (0.014, 0.296), (-0.012, 0.268),
                              (-0.034, 0.30), (-0.058, 0.335)], -0.078, 0.009, m.alu, 0.003)
    cyl("torque bolt", V(0.016, -0.072, 0.348), V(0.016, -0.096, 0.348), 0.01, m.chrome, sides=8)
    cyl("torque rod", V(0.016, -0.088, 0.348), V(0.29, -0.09, 0.34), 0.0068, m.chrome, sides=12)
    for x in (0.03, 0.272):
        cyl("rod end", V(x, -0.088, 0.348 - x * 0.028), V(x + 0.024, -0.089, 0.347 - x * 0.028), 0.0095, m.alu,
            sides=6)
    cyl("rod anchor", V(0.29, -0.07, 0.34), V(0.29, -0.096, 0.34), 0.01, m.chrome, sides=8)
    tube("rear brake hose", [at + V(-0.03, -0.012, 0.03), V(-0.02, -0.09, 0.452), V(0.055, -0.095, 0.44),
                             V(0.10, -0.098, 0.362), V(0.26, -0.098, 0.355), V(0.40, -0.10, 0.352),
                             V(0.44, -0.08, 0.30)], 0.0042, m.chain, sides=8, smooth=8)


def sprocket_and_chain(m):
    hub, y = REAR_HUB, 0.066
    before = set(MODEL.objects)
    teeth, outline = 42, []
    for i in range(teeth * 4):
        a = 2 * math.pi * i / (teeth * 4)
        r = 0.096 if i % 4 in (1, 2) else 0.0888
        outline.append((hub.x + r * math.cos(a), hub.z + r * math.sin(a)))
    prism("rear sprocket", outline, y, 0.0048, m.red, 0)
    for i in range(6):
        a = 2 * math.pi * (i + 0.5) / 6
        p = V(hub.x + 0.063 * math.cos(a), y, hub.z + 0.063 * math.sin(a))
        cyl("sprocket window", p - V(0, 0.003, 0), p + V(0, 0.003, 0), 0.0165, m.dark, sides=16)
        b = 2 * math.pi * i / 6
        q = V(hub.x + 0.039 * math.cos(b), y, hub.z + 0.039 * math.sin(b))
        cyl("sprocket bolt", q - V(0, 0.004, 0), q + V(0, 0.01, 0), 0.0055, m.chrome, sides=6)
    drum("sprocket hub", hub + V(0, y - 0.006, 0), 0.047, 0.012, m.red, 0.005, 32)
    sprocket = added_since(before)

    front = V(0.545, y, 0.335)
    r0, r1 = 0.031, 0.093
    cyl("front sprocket", front - V(0, 0.004, 0), front + V(0, 0.004, 0), r0 - 0.003, m.alu)
    cyl("countershaft", front - V(0, 0.01, 0), front + V(0, 0.058, 0), 0.009, m.chrome, sides=8)
    d = hub - front
    base = math.atan2(d.z, d.x)
    spread = math.acos((r0 - r1) / math.hypot(d.x, d.z))
    top, bottom = base - spread, base + spread
    if math.sin(top) < 0:
        top, bottom = bottom, top
    top %= 2 * math.pi
    bottom %= 2 * math.pi

    def at(c, r, a):
        return V(c.x + r * math.cos(a), y, c.z + r * math.sin(a))

    def turn(start, end):
        return (end - start) % (2 * math.pi)

    path = [at(hub, r1, top + turn(top, bottom) * i / 24) for i in range(25)]
    path += [at(front, r0, bottom + turn(bottom, top) * i / 24) for i in range(25)]
    path.append(path[0])
    travelled, wanted, count = 0.0, 0.0, 0
    for a, b in zip(path, path[1:]):
        length = (b - a).length
        while wanted <= travelled + length and length > 0:
            p = a.lerp(b, (wanted - travelled) / length)
            direction = (b - a).normalized()
            angle = math.atan2(direction.z, direction.x)
            wide = 0.012 if count % 2 else 0.0086
            box("chain link", p, (0.0108, wide, 0.0082), m.chain if count % 2 else m.engine, (0, -angle, 0), 0)
            wanted += 0.0127
            count += 1
        travelled += length
    return sprocket


def shock(m):
    low, high = V(0.315, 0, 0.205), V(0.405, 0, 0.48)

    def at(t):
        return low.lerp(high, t)

    cyl("shock rod", at(0.02), at(0.98), 0.0095, m.chrome)
    cyl("shock body", at(0.5), at(0.96), 0.022, m.engine)
    spring("shock spring", at(0.14), at(0.78), 0.03, 0.0062, 8, m.frame)
    for t in (0.11, 0.78):
        cyl("spring seat", at(t), at(t + 0.035), 0.036, m.engine)
    cyl("shock foot", at(-0.04), at(0.12), 0.018, m.alu)
    for p in (low, high):
        cyl("shock eye", p + V(0, -0.024, 0), p + V(0, 0.024, 0), 0.015, m.chrome)
    for s in (1, -1):
        beam("shock link", low + V(0, s * 0.02, 0), V(0.34, s * 0.02, 0.305), 0.009, 0.026, m.alu, 0.002)


def rear_fender(m):
    paint_uv = lambda p: (p[0] * 6.0 + p[1] * 0.9, p[1] * 6.0 + p[2] * 4.0)
    line = [(-0.05, 0.662, 0.078), (-0.13, 0.655, 0.085), (-0.205, 0.628, 0.082), (-0.262, 0.578, 0.074),
            (-0.305, 0.522, 0.064), (-0.322, 0.498, 0.056)]
    pts, _ = spline([Vector(p) for p in line], [0] * len(line), 5)
    cross = [(-1.0, -0.035), (-0.92, -0.008), (-0.6, 0.002), (0.0, 0.006), (0.6, 0.002), (0.92, -0.008),
             (1.0, -0.035)]
    verts = []
    for p in pts:  # p = (x, z, half width)
        verts += [V(p.x, f * p.z, p.y + drop) for f, drop in cross]
    k = len(cross)
    faces = [[i * k + j, i * k + j + 1, (i + 1) * k + j + 1, (i + 1) * k + j] for i in range(len(pts) - 1)
             for j in range(k - 1)]
    uvs = [[paint_uv(verts[i]) for i in f] for f in faces]
    ob = mesh_object("rear fender", verts, faces, m.carbon, face_uvs=uvs, sharp=34)
    solid = ob.modifiers.new("thickness", "SOLIDIFY")
    solid.thickness, solid.offset = 0.007, 0.0
    hanger = [(-0.02, 0.665), (-0.19, 0.685), (-0.215, 0.655), (-0.19, 0.625), (-0.085, 0.585), (-0.03, 0.625)]
    carbon = slab("fender hanger", hanger, 0.066, m.carbon, r=0.012)
    layer = carbon.data.uv_layers.new(name="UVMap")
    for loop in carbon.data.loops:
        layer.uv[loop.index].vector = paint_uv(carbon.data.vertices[loop.vertex_index].co)
    for s in (1, -1):
        cyl("hanger window", V(-0.178, s * 0.066, 0.657), V(-0.178, s * 0.069, 0.657), 0.019, m.dark, sides=20)
        revolve("window lip", [(0.019, -0.002), (0.025, -0.002), (0.025, 0.002), (0.019, 0.002)],
                (-0.178, s * 0.068, 0.657), m.engine, seg=32)

    n = V(-0.80, 0.0, 0.60).normalized()
    centre = V(-0.232, 0.0, 0.638)
    plaque("rear plate", centre + n * 0.02, n, (0, 0, 1), 0.21, 0.084, 0.005, m.plate, m.plastic)
    box("rear plate mount", centre + n * 0.006, (0.02, 0.11, 0.05), m.plastic, (0, 0.62, 0), 0.004)
    lamp = V(-0.314, 0.0, 0.519)
    box("reflector housing", lamp + V(0.008, 0, 0), (0.026, 0.084, 0.05), m.chrome, (0, 0.3, 0), 0.009)
    box("reflector", lamp + V(-0.0045, 0, 0.0014), (0.01, 0.072, 0.039), m.reflector, (0, 0.3, 0), 0.006)


# -------------------------------------------------------------- foot controls

def rearsets(m):
    plate = sides([(0.335, 0.232), (0.337, 0.262), (0.352, 0.378), (0.377, 0.381), (0.40, 0.352), (0.428, 0.296),
                   (0.445, 0.288), (0.47, 0.256), (0.472, 0.232), (0.455, 0.224), (0.36, 0.222)], -0.138)
    windows = [sides([(0.362, 0.345), (0.37, 0.355), (0.40, 0.312), (0.368, 0.291)], -0.138),
               sides([(0.393, 0.256), (0.418, 0.278), (0.44, 0.25)], -0.138)]
    for s in (1, -1):
        prism("rearset plate", plate, s * 0.13, 0.009, m.alu, 0.0025)
        for hole in windows:
            prism("rearset window", hole, s * 0.1302, 0.0102, m.dark, 0.001)
        for x, z in ((0.357, 0.365), (0.444, 0.273), (0.352, 0.236), (0.458, 0.238)):
            x, z = side(x, z, -0.138)
            cyl("rearset bolt", V(x, s * 0.13, z), V(x, s * 0.143, z), 0.0085, m.chrome, sides=10)
            cyl("bolt socket", V(x, s * 0.1428, z), V(x, s * 0.1438, z), 0.004, m.dark, sides=6)
        cyl("plate spacer", V(0.45, s * 0.095, 0.26), V(0.45, s * 0.13, 0.26), 0.009, m.alu)
        # knurled peg
        root, tip = V(0.362, s * 0.135, 0.252), V(0.34, s * 0.268, 0.262)
        cyl("peg mount", V(0.364, s * 0.128, 0.251), root.lerp(tip, 0.22), 0.0165, m.alu)
        cyl("foot peg", root.lerp(tip, 0.2), root.lerp(tip, 0.92), 0.013, m.alu)
        for i in range(8):
            a = 0.26 + i * 0.082
            cyl("peg knurl", root.lerp(tip, a), root.lerp(tip, a + 0.04), 0.0152, m.satin, sides=12)
        cyl("peg end", root.lerp(tip, 0.92), tip, 0.0165, m.engine)
    for s, name, toe in ((-1, "brake pedal", V(0.505, -0.168, 0.182)), (1, "gear lever", V(0.515, 0.166, 0.232))):
        heel = V(0.392, s * 0.152, 0.235)
        for off in (0.006, -0.006):
            beam(name, heel + V(0, 0, off), toe + V(0, 0, off * 0.5), 0.007, 0.0065, m.alu, 0.0015)
        cyl(name + " pivot", heel + V(0, -s * 0.02, 0), heel + V(0, s * 0.01, 0), 0.012, m.chrome)
        cyl(name + " tip", toe + V(0, -s * 0.008, 0), toe + V(0, s * 0.03, 0), 0.0095,
            m.alu if s < 0 else m.rubber)
    tube("gear linkage", [V(0.45, 0.15, 0.236), V(0.54, 0.14, 0.262)], 0.0055, m.chrome, sides=8)


def side_stand(m):
    before = set(MODEL.objects)
    pivot, foot = STAND_PIVOT.copy(), stand_foot()
    tube("stand leg", [pivot, pivot.lerp(foot, 0.5) + V(0.004, 0, 0.002), foot], [0.015, 0.0135, 0.0125], m.frame)
    box("stand foot", foot + V(0, 0.006, -0.004), (0.062, 0.038, 0.01), m.frame, bevel=0.004)
    tab = pivot.lerp(foot, 0.62)
    tube("stand tang", [tab, tab + V(-0.05, 0.012, -0.004)], 0.006, m.frame, sides=8)
    spring("stand spring", pivot + V(-0.02, 0.004, -0.01), pivot.lerp(foot, 0.55) + V(-0.014, 0, 0), 0.009, 0.0024, 12,
           m.chrome)
    STAND.extend(added_since(before))
    cyl("stand pivot", pivot + V(0, -0.03, 0.004), pivot + V(0, 0.018, 0.004), 0.011, m.chrome, sides=8)
    beam("stand lug", pivot + V(0, -0.02, 0.006), V(0.47, 0.098, 0.262), 0.03, 0.012, m.frame)


# -------------------------------------------------------------------- studio

VIEWS = {  # camera position, target, focal length (mm)
    "quarter": ((2.75, -3.7, 1.5), (0.0, 0.0, 0.48), 90),
    "side": ((0.0, -5.2, 0.9), (0.0, 0.0, 0.49), 88),
    "left": ((0.0, 5.2, 0.9), (0.0, 0.0, 0.49), 88),
    "front": ((6.4, -1.5, 1.45), (0.0, 0.0, 0.5), 150),
    "rear": ((-3.3, -2.9, 1.65), (0.0, 0.0, 0.47), 88),
    "rear_left": ((-3.3, 2.9, 1.65), (0.0, 0.0, 0.47), 88),
}


def aim_at(obj, position, target):
    obj.location = position
    obj.rotation_euler = (Vector(target) - Vector(position)).to_track_quat("-Z", "Y").to_euler()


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
    background.inputs["Strength"].default_value = 0.95

    me = bpy.data.meshes.new("floor")
    me.from_pydata([(-12, -12, -0.001), (12, -12, -0.001), (12, 12, -0.001), (-12, 12, -0.001)], [], [[0, 1, 2, 3]])
    me.materials.append(material("floor", "9a9a98", rough=0.9))
    floor = bpy.data.objects.new("floor", me)
    coll.objects.link(floor)
    floor.is_shadow_catcher = True

    def area(name, position, energy, size, colour=(1, 1, 1)):
        light = bpy.data.lights.new(name, "AREA")
        light.energy, light.size, light.color = energy, size, colour
        ob = bpy.data.objects.new(name, light)
        coll.objects.link(ob)
        aim_at(ob, position, (0, 0, 0.45))

    area("key", (2.0, -2.0, 3.0), 75, 2.5, (1.0, 0.98, 0.95))
    area("fill", (0.8, 3.0, 1.7), 60, 3.0)
    area("rim", (-2.8, -1.6, 2.0), 45, 1.5)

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
        (a, ca), (b, cb) = next((p, q) for p, q in zip(stops, stops[1:]) if t <= q[0])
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
    shadow = shot.convert("L").point(lambda p: 255 if p < 6 else 0)  # catcher pixels are pure black
    soft = alpha.point(lambda a: int(a * 0.65) if a < 235 else a)
    shot.putalpha(Image.composite(soft, alpha, shadow))
    image.alpha_composite(shot)
    image.convert("RGB").save(path)


def render(scene, folder, views, size, samples):
    os.makedirs(folder, exist_ok=True)
    scene.render.resolution_x = scene.render.resolution_y = size
    scene.cycles.samples = samples
    for name in views:
        position, target, scene.camera.data.lens = VIEWS[name]
        aim_at(scene.camera, position, target)
        shoot(scene, os.path.join(folder, name + ".png"))


# ---------------------------------------------------------------------- main

def stance():
    """The pitch that stands the bike on both tyres: fork pushed up, smaller front wheel."""
    global TIP, SPAN
    reach = FRONT_HUB + AXIS * SLIDE - REAR_HUB
    length = math.hypot(reach.x, reach.z)
    level = math.asin((FRONT_TYRE[0] - REAR_TYRE[0]) / length)  # slope of the line between the axles
    pitch = math.atan2(reach.z, reach.x) - level
    TIP = (Matrix.Translation((0, 0, REAR_TYRE[0] - HUB_Z)) @ Matrix.Translation(REAR_HUB)
           @ Matrix.Rotation(pitch, 4, "Y") @ Matrix.Translation(-REAR_HUB))
    SPAN = length * math.cos(level)


def settle():
    """Slide the wheel end of the fork up, then tip everything into the stance."""
    bpy.context.view_layer.update()
    lift = Matrix.Translation(AXIS * SLIDE)
    for ob in UNSPRUNG:
        ob.matrix_world = lift @ ob.matrix_world
    bpy.context.view_layer.update()
    for ob in MODEL.objects:
        ob.matrix_world = TIP @ ob.matrix_world
    bpy.context.view_layer.update()
    WHEELS["front_wheel"] = (V(SPAN, 0, FRONT_TYRE[0]), WHEELS["front_wheel"][1])
    WHEELS["rear_wheel"] = (V(0, 0, REAR_TYRE[0]), WHEELS["rear_wheel"][1])


def build(plate="NINJA SS", plate_date="150·2T", lower=50.0):
    global MODEL, SLIDE
    bpy.ops.wm.read_factory_settings(use_empty=True)
    SLIDE = lower / 1000
    WHEELS.clear()
    STAND.clear()
    UNSPRUNG.clear()
    stance()
    scene = bpy.context.scene
    MODEL = bpy.data.collections.new("Ninja 150 SS")
    scene.collection.children.link(MODEL)
    with tempfile.TemporaryDirectory() as tex_dir:
        m = Materials(tex_dir, plate, plate_date)
    front_end(m)
    cockpit(m)
    tank(m)
    seat(m)
    tail(m)
    side_panels(m)
    shroud(m)
    radiator(m)
    frame(m)
    engine(m)
    rear_end(m)
    rearsets(m)
    side_stand(m)
    settle()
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
    """Nodes body, front_wheel, rear_wheel and side_stand, and a looping one-turn-per-second spin."""
    centre = Vector((-SPAN / 2, 0, 0))
    for ob in MODEL.objects:
        ob.location += centre
    bpy.context.view_layer.update()
    spinning = {o for _, parts in WHEELS.values() for o in parts}
    pivot = TIP @ STAND_PIVOT + centre
    groups = [("body", Vector(), [o for o in MODEL.objects if o not in spinning and o not in STAND])]
    groups += [(name, hub + centre, parts) for name, (hub, parts) in WHEELS.items()]
    groups += [("side_stand", pivot, list(STAND))]
    merged = [merge(name, parts, origin) for name, origin, parts in groups]
    root = bpy.data.objects.new("Ninja_150_SS", None)
    MODEL.objects.link(root)
    for ob in merged:
        ob.parent = root

    stand = merged[-1]  # modelled down; rotated up for riding
    down = TIP @ stand_foot() - TIP @ STAND_PIVOT
    folded = TIP.to_3x3() @ Vector((-0.243, 0.05, -0.036))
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
    bpy.ops.export_scene.gltf(filepath=os.path.join(folder, "ninja-ss.glb"), export_format="GLB",
                              use_selection=True, export_apply=True, export_animation_mode="SCENE",
                              export_anim_scene_split_object=False)
    bpy.context.preferences.filepaths.save_version = 0  # no .blend1 backups
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(folder, "ninja-ss.blend"), compress=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=HERE, help="where to write the model")
    parser.add_argument("--plate", default="NINJA SS", help="number on both plates")
    parser.add_argument("--plate-date", default="150·2T", help="small line under the number")
    parser.add_argument("--lower", type=float, default=50.0, metavar="MM",
                        help="how far the fork tubes are pushed up through the clamps")
    parser.add_argument("--render", metavar="DIR", help="also render previews into DIR")
    parser.add_argument("--views", default=",".join(VIEWS), help="comma separated: " + ",".join(VIEWS))
    parser.add_argument("--frame", type=int, default=0, help="animation frame to preview")
    parser.add_argument("--size", type=int, default=1074)
    parser.add_argument("--samples", type=int, default=64)
    args = parser.parse_args()

    scene = build(args.plate, args.plate_date, args.lower)
    studio(scene)
    os.makedirs(args.out, exist_ok=True)
    export(scene, os.path.abspath(args.out))
    scene.frame_set(args.frame)
    if args.render:
        render(scene, os.path.abspath(args.render), args.views.split(","), args.size, args.samples)


if __name__ == "__main__":
    main()
