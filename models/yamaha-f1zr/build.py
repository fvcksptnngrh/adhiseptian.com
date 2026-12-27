#!/usr/bin/env python3
"""Simple 3D model of a 2000 Yamaha F1Z-R "Yellow Millennium".

    pip install bpy pillow
    python build.py                    # writes yamaha-f1zr.blend and .glb here
    python build.py --render previews  # also renders four angles

The GLB has three nodes (body, front_wheel, rear_wheel; the wheel origins sit on
the axles) and one looping animation, "roll", that turns both wheels once a second.

Shapes are traced from reference views, in pixels of 1074 px pictures: the body
from the side view (bike facing left; X() and Z() turn them into metres) and the
leg shield, fork covers and headlight from the front view (front_yz()).
Axes: +X forward, +Y the bike's left, +Z up. The bike stands on its centre stand.
"""
import argparse
import math
import os
import tempfile

import bpy  # must come first: it provides bmesh and mathutils
import bmesh
from mathutils import Matrix, Vector
from mathutils.geometry import delaunay_2d_cdt
from PIL import Image, ImageDraw, ImageFont, ImageOps

PPM = 520.0  # pixels per metre in the traced side view
FRONT_HUB = Vector((0.63, 0.0, 0.275))
REAR_HUB = Vector((-0.619, 0.0, 0.327))


def X(u):
    return (518 - u) / PPM


def Z(v):
    return (815 - v) / PPM


def interp(x, table):
    if x <= table[0][0]:
        return table[0][1]
    for (x0, y0), (x1, y1) in zip(table, table[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return table[-1][1]


# ------------------------------------------------------------------ textures

YELLOW, WHITE, BLACK, ORANGE = "#f6d21e", "#e8e8e4", "#111111", "#e2541c"


def wordmark(h):
    """The "F1ZR" decal: small pale "F1Z" and a big orange "R", italic."""
    w, hh = int(h * 3.3), int(h * 1.5)
    im = Image.new("RGBA", (w, hh), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    small, big = ImageFont.load_default(size=h * 0.85), ImageFont.load_default(size=h * 1.3)

    def word(x, text, font, colour):
        for stroke, fill in ((0.14, BLACK), (0.055, colour)):
            d.text((x, hh * 0.82), text, font=font, anchor="ls", fill=fill,
                   stroke_width=max(1, int(h * stroke)), stroke_fill=fill)

    word(h * 0.15, "F1Z", small, "#fff0a0")
    word(h * 0.22 + d.textlength("F1Z", font=small), "R", big, "#f4871a")
    return im.transform((w + hh // 3, hh), Image.Transform.AFFINE,
                        (1, 0.3, -0.3 * hh, 0, 1, 0), Image.Resampling.BICUBIC)


def side_texture(path, right):
    s = 2
    im = Image.new("RGB", (1074 * s, 1074 * s), WHITE)
    d = ImageDraw.Draw(im)

    def fill(colour, pts):
        d.polygon([(x * s, y * s) for x, y in pts], fill=colour)

    fill(YELLOW, [(340, 360), (382, 385), (500, 560), (560, 551), (600, 535), (700, 484),
                  (735, 476), (650, 530), (600, 568), (520, 612), (490, 628), (465, 648),
                  (445, 664), (430, 700), (400, 730), (380, 700), (440, 640), (420, 580),
                  (385, 530), (346, 470), (325, 420)])
    fill(YELLOW, [(565, 546), (740, 466), (668, 508), (592, 546)])
    fill(YELLOW, [(600, 568), (756, 488), (706, 526), (628, 565)])
    for blade in ([(447, 535), (461, 549), (420, 588)], [(467, 551), (482, 558), (428, 607)],
                  [(495, 562), (515, 565), (456, 610)], [(544, 564), (566, 553), (515, 598)]):
        fill(WHITE, blade)
    for tooth in ([(446, 532), (408, 566), (421, 584)],
                  [(466, 541), (417, 587), (431, 606)],
                  [(490, 553), (466, 556), (421, 598), (422, 631)],
                  [(540, 561), (503, 569), (438, 642), (462, 606)],
                  [(621, 544), (540, 571), (491, 632), (520, 592)],
                  [(671, 551), (585, 575), (548, 617), (610, 601)],
                  [(560, 562), (820, 440), (742, 490), (616, 556)],
                  [(596, 578), (704, 539), (642, 573), (588, 594)]):
        fill(BLACK, tooth)
    fill(ORANGE, [(792, 468), (914, 408), (880, 440), (846, 468)])
    fill(BLACK, [(845, 465), (922, 412), (894, 440), (862, 466)])

    mark = wordmark(42 * s)
    if right:  # pre-mirrored, so it reads correctly from the right-hand side
        mark = ImageOps.mirror(mark.rotate(-19, expand=True, resample=Image.Resampling.BICUBIC))
    else:
        mark = mark.rotate(19, expand=True, resample=Image.Resampling.BICUBIC)
    im.paste(mark, (int(793 * s - mark.width / 2), int(478 * s - mark.height / 2)), mark)
    im.save(path)


def front_texture(path):
    """Leg shield paint as seen from the front (centre line u = 537)."""
    s, u0, v0 = 4, 397, 298
    im = Image.new("RGB", (280 * s, 172 * s), WHITE)
    d = ImageDraw.Draw(im)

    def q(pts):
        return [((x - u0) * s, (y - v0) * s) for x, y in pts]

    def fill(colour, pts):
        d.polygon(q(pts), fill=colour)

    def mirrored(pts):
        return [(1074 - x, y) for x, y in pts]

    fill(YELLOW, [(491, 298), (583, 298), (582, 345), (580, 382), (575, 425), (570, 452), (564, 462),
                  (537, 465), (510, 462), (504, 452), (499, 425), (494, 382), (492, 345)])
    vent = [(513, 380), (519, 376), (529, 378), (533, 385), (533, 408), (524, 410), (518, 400), (514, 388)]
    fill(BLACK, vent)
    fill(BLACK, mirrored(vent))
    blade = [(425, 343), (446, 368), (444, 350), (462, 378), (455, 353), (471, 390), (485, 413),
             (498, 442), (474, 427), (455, 409), (440, 386)]
    tooth = [(419, 347), (433, 361), (447, 380), (456, 378), (462, 393), (470, 387), (483, 406),
             (479, 413), (497, 442), (484, 434), (466, 417), (464, 409), (451, 403), (440, 389), (429, 373)]
    for shape, colour in ((blade, YELLOW), (tooth, BLACK)):
        fill(colour, shape)
        fill(colour, mirrored(shape))
    mark = wordmark(27 * s).rotate(33, expand=True, resample=Image.Resampling.BICUBIC)
    im.paste(mark, (int((615 - u0) * s - mark.width / 2), int((399 - v0) * s - mark.height / 2)), mark)
    im.save(path)


def fender_texture(path):
    """Top-down projection of the front fender: x 0.42..0.84 m, y -0.12..0.12 m."""
    w, h = 840, 480
    im = Image.new("RGB", (w, h), WHITE)
    d = ImageDraw.Draw(im)

    def fill(colour, pts):
        d.polygon([((x - 0.42) / 0.42 * w, (0.12 - y) / 0.24 * h) for x, y in pts], fill=colour)

    half = [(0.80, 0.011), (0.73, 0.020), (0.64, 0.031), (0.54, 0.032), (0.45, 0.025)]
    fill(YELLOW, [(x, -y) for x, y in half] + half[::-1])
    for side in (-1, 1):
        for i in range(6):
            x = 0.50 + i * 0.043
            y = interp(x, [(0.45, 0.025), (0.54, 0.032), (0.64, 0.031), (0.73, 0.020), (0.80, 0.011)])
            fill(BLACK, [(x, side * (y - 0.003)), (x + 0.024, side * (y - 0.006)),
                         (x + 0.038, side * (y + 0.012)), (x + 0.014, side * (y + 0.015))])
    im.save(path)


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


def textured(name, path, rough=0.3, coat=0.3):
    m = material(name, "ffffff", rough=rough, coat=coat)
    nodes, links = m.node_tree.nodes, m.node_tree.links
    bsdf = nodes["Principled BSDF"]
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(path)
    tex.image.pack()
    tex.extension = "EXTEND"
    links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    return m


class Materials:
    def __init__(self, tex_dir):
        self.white = material("white paint", "e5e7e8", rough=0.28, coat=0.4)
        self.yellow = material("yellow paint", "f6d21e", rough=0.28, coat=0.4)
        self.black = material("black plastic", "1b1b1c", rough=0.45)
        self.seat = material("seat vinyl", "171718", rough=0.62)
        self.tyre = material("tyre rubber", "121212", rough=0.78)
        self.rim = material("copper orange rim", "a9511f", metal=0.85, rough=0.34)
        self.chrome = material("chrome", "d9d8d3", metal=1.0, rough=0.2)
        self.alu = material("aluminium", "aaa9a4", metal=1.0, rough=0.38)
        self.engine = material("engine black", "151515", metal=0.35, rough=0.3)
        self.gold = material("caliper gold", "b8964a", metal=1.0, rough=0.36)
        self.red = material("red lens", "8c0d0d", rough=0.1, coat=1.0)
        self.anodised = material("red anodised", "d84a14", metal=0.7, rough=0.35)
        self.lens = material("headlight lens", "d9dde0", metal=0.2, rough=0.24, coat=1.0)
        self.mirror = material("mirror glass", "eeeeee", metal=1.0, rough=0.03)
        self.dark = material("holes", "050505", rough=0.9)

        def tex(name):
            return os.path.join(tex_dir, name + ".png")

        side_texture(tex("body_left"), right=False)
        side_texture(tex("body_right"), right=True)
        front_texture(tex("nose"))
        fender_texture(tex("fender"))
        self.body_left = textured("livery left", tex("body_left"))
        self.body_right = textured("livery right", tex("body_right"))
        self.nose = textured("leg shield paint", tex("nose"), rough=0.28, coat=0.4)
        self.fender = textured("fender livery", tex("fender"))


# ------------------------------------------------------------------ geometry

MODEL = None  # collection every part is linked into
WHEELS = {}  # node name -> (hub, parts that spin with it)


def link_mesh(name, me, sharp=38):
    me.shade_smooth()
    me.set_sharp_from_angle(angle=math.radians(sharp))
    ob = bpy.data.objects.new(name, me)
    MODEL.objects.link(ob)
    return ob


def mesh_object(name, verts, faces, mats, face_mats=None, face_uvs=None, sharp=38, recalc=True, weld=0.0):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in verts], [], faces)
    for m in mats:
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
        if weld:
            bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(me)
        bm.free()
    return link_mesh(name, me, sharp)


def edge_distance(p, poly):
    best = 1e9
    for a, b in zip(poly, poly[1:] + poly[:1]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy or 1)))
        best = min(best, math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy))
    return best


def inside(p, poly):
    hit = False
    for a, b in zip(poly, poly[1:] + poly[:1]):
        if (a[1] > p[1]) != (b[1] > p[1]):
            if p[0] < a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):
                hit = not hit
    return hit


def densify(points, step, closed=True):
    out = []
    for a, b in zip(points, points[1:] + points[:1] if closed else points[1:]):
        n = max(1, math.ceil(math.dist(a, b) / step))
        out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n)]
    return out if closed else out + [points[-1]]


def triangulate(poly, step, rings, lines=()):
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
    edges = []
    for line in lines:  # creases that triangle edges must follow
        dense = densify(line, step, closed=False)
        edges += [(len(points) + i, len(points) + i + 1) for i in range(len(dense) - 1)]
        points += dense
    result = delaunay_2d_cdt([Vector(p) for p in points], edges, [list(range(len(boundary)))], 1, 1e-4)
    return [(v.x, v.y) for v in result[0]], [list(t) for t in result[2]]


def shell(name, poly, front, back, mats, uv=None, step=9, rings=(), sharp=38):
    """A closed solid over a 2D outline: front() and back() place each point.

    mats are used for (front, back, rim), repeating the last one if shorter.
    """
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
            face_uvs.append([uv(pts[i % n]) for i in face])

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


def slab(name, poly, hw, mats, r=0.015, y=0.0, uv=None, step=9):
    """A side-view outline given a half-width (number or f(u, v)) and soft edges."""
    width = hw if callable(hw) else (lambda u, v: hw)
    rpx = r * PPM

    def half(u, v, d):
        return max(0.0015, width(u, v) - corner(d / PPM, r))

    rings = [rpx * f for f in (0.08, 0.3, 0.65, 1.0)] if r > 0 else []
    return shell(name, poly,
                 lambda u, v, d: (X(u), y + half(u, v, d), Z(v)),
                 lambda u, v, d: (X(u), y - half(u, v, d), Z(v)),
                 mats, uv, step, rings)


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


def tube(name, points, radius, mat, sides=16, smooth=0):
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
    return mesh_object(name, verts, faces, [mat], sharp=45)


def cyl(name, a, b, r, mat, r2=None, sides=24):
    return tube(name, [a, b], [r, r if r2 is None else r2], mat, sides)


def revolve(name, profile, centre, mat, seg=96, closed=True, displace=None, sharp=38):
    """Spin an (radius, y) profile round the axle through centre."""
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
    return mesh_object(name, verts, faces, [mat], sharp=sharp)


def from_bmesh(name, bm, mat, centre, rot):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    ob = link_mesh(name, me, 40)
    ob.location, ob.rotation_euler = centre, rot
    return ob


def box(name, centre, size, mat, rot=(0, 0, 0), bevel=0.006):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    bmesh.ops.scale(bm, vec=size, verts=bm.verts)
    if bevel:
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=bevel, segments=3, affect="EDGES", profile=0.5)
    return from_bmesh(name, bm, mat, centre, rot)


def ellipsoid(name, centre, radii, mat, rot=(0, 0, 0)):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=32, v_segments=16, radius=1)
    bmesh.ops.scale(bm, vec=radii, verts=bm.verts)
    return from_bmesh(name, bm, mat, centre, rot)


def spring(name, a, b, radius, wire, turns, mat):
    a, b = Vector(a), Vector(b)
    axis = b - a
    e1 = axis.orthogonal().normalized()
    e2 = axis.normalized().cross(e1)
    n = int(turns * 18)
    pts = []
    for i in range(n + 1):
        angle = 2 * math.pi * turns * i / n
        pts.append(a + axis * (i / n) + (e1 * math.cos(angle) + e2 * math.sin(angle)) * radius)
    tube(name, pts, wire, mat, sides=8)


def text(name, body, size, mat, location, rotation):
    curve = bpy.data.curves.new(name, "FONT")
    curve.body, curve.size, curve.extrude = body, size, 0.0012
    curve.align_x, curve.align_y = "CENTER", "CENTER"
    temp = bpy.data.objects.new(name + " curve", curve)
    MODEL.objects.link(temp)
    me = bpy.data.meshes.new_from_object(temp.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(temp)
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    ob.location, ob.rotation_euler = location, rotation
    MODEL.objects.link(ob)


# -------------------------------------------------------------------- wheels

def wheel(name, hub, radius, width, spoke_angles, m):
    rim, w = 0.228, width / 2
    crown = [(rim - 0.004, -w * 0.78), (rim + 0.012, -w), (radius - 0.030, -w),
             (radius - 0.014, -w * 0.84), (radius - 0.005, -w * 0.55), (radius, -w * 0.2),
             (radius, w * 0.2), (radius - 0.005, w * 0.55), (radius - 0.014, w * 0.84),
             (radius - 0.030, w), (rim + 0.012, w), (rim - 0.004, w * 0.78)]
    profile = []
    for (r0, y0), (r1, y1) in zip(crown, crown[1:]):
        profile += [(r0 + (r1 - r0) * k / 3, y0 + (y1 - y0) * k / 3) for k in range(3)]
    profile.append(crown[-1])

    def tread(i, r, y):
        if r < radius - 0.017 or abs(y) < w * 0.1:
            return 0.0
        return -0.004 if (i * 1.5 + abs(y) / w * 16) % 12 < 3 else 0.0

    revolve(name + " tyre", profile, hub, m.tyre, seg=240, displace=tread)
    revolve(name + " rim",
            [(rim, -0.030), (rim + 0.007, -0.029), (rim + 0.007, -0.023), (rim - 0.010, -0.022),
             (rim - 0.022, -0.017), (rim - 0.028, -0.006), (rim - 0.031, 0), (rim - 0.028, 0.006),
             (rim - 0.022, 0.017), (rim - 0.010, 0.022), (rim + 0.007, 0.023),
             (rim + 0.007, 0.029), (rim, 0.030), (rim - 0.004, 0.02), (rim - 0.004, -0.02)],
            hub, m.rim, seg=128)
    outline = [(35, -31), (82, -19), (140, -17), (172, -27), (205, -58),
               (205, 58), (172, 27), (140, 17), (82, 19), (35, 31)]  # millimetres
    for angle in spoke_angles:
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))

        def place(along, across, d, side, c=c, s=s):
            across += 15 * math.sin(math.pi * min(max((along - 35) / 170, 0), 1))
            thick = 0.013 - 0.006 * max(0.0, 1 - d / 8) ** 2
            return (hub.x + (along * c - across * s) / 1000, hub.y + side * thick,
                    hub.z + (along * s + across * c) / 1000)

        shell(name + " spoke", outline,
              lambda a, b, d, place=place: place(a, b, d, 1),
              lambda a, b, d, place=place: place(a, b, d, -1),
              [m.rim], step=8, rings=(1.5, 4, 8))
    revolve(name + " hub",
            [(0.001, -0.046), (0.034, -0.046), (0.052, -0.028), (0.058, 0),
             (0.052, 0.028), (0.034, 0.046), (0.001, 0.046)],
            hub, m.rim, seg=48, closed=False)


def front_end(m):
    hub = FRONT_HUB
    before = set(MODEL.objects)
    wheel("front", hub, 0.28, 0.07, (62, 182, 302), m)

    # drilled floating disc, right-hand side
    y = -0.05
    revolve("brake disc", [(0.086, -0.0025), (0.14, -0.0025), (0.14, 0.0025), (0.086, 0.0025)],
            (hub.x, y, hub.z), m.alu, seg=96, sharp=30)
    for i in range(24):
        for j, r in enumerate((0.105, 0.118, 0.131)):
            a = 2 * math.pi * (i + j * 0.33) / 24
            p = Vector((hub.x + r * math.cos(a), y, hub.z + r * math.sin(a)))
            cyl("disc hole", p - Vector((0, 0.0031, 0)), p + Vector((0, 0.0031, 0)), 0.0036, m.dark, sides=8)
    revolve("disc carrier", [(0.040, -0.006), (0.056, -0.006), (0.056, 0.004), (0.040, 0.004)],
            (hub.x, y, hub.z), m.engine, seg=48)
    revolve("disc carrier ring", [(0.076, -0.005), (0.088, -0.005), (0.088, 0.003), (0.076, 0.003)],
            (hub.x, y, hub.z), m.engine, seg=64)
    for i in range(9):
        a = 2 * math.pi * i / 9
        inner = Vector((hub.x + 0.05 * math.cos(a), y - 0.001, hub.z + 0.05 * math.sin(a)))
        outer = Vector((hub.x + 0.082 * math.cos(a + 0.3), y - 0.001, hub.z + 0.082 * math.sin(a + 0.3)))
        cyl("carrier arm", inner, outer, 0.0055, m.engine, sides=8)
        p = Vector((hub.x + 0.09 * math.cos(a), y, hub.z + 0.09 * math.sin(a)))
        cyl("bobbin", p - Vector((0, 0.008, 0)), p + Vector((0, 0.008, 0)), 0.0085, m.engine, sides=12)
    WHEELS["front_wheel"] = (hub, [o for o in MODEL.objects if o not in before])
    box("caliper", (X(282), -0.064, Z(640)), (0.058, 0.05, 0.092), m.gold, (0, -0.4, 0), 0.012)
    for dz in (-0.02, 0.022):
        p = Vector((X(282) + dz * 0.38, -0.088, Z(640) + dz))
        cyl("caliper bolt", p, p - Vector((0, 0.008, 0)), 0.009, m.chrome, sides=12)
    box("caliper bracket", (X(262), -0.066, Z(632)), (0.07, 0.014, 0.04), m.engine, (0, -0.4, 0))
    tube("brake hose", [(X(284), -0.09, Z(622)), (X(300), -0.11, Z(570)), (X(292), -0.105, Z(500)),
                        (X(345), -0.095, Z(350)), (X(368), -0.16, Z(306))], 0.0055, m.black, sides=8, smooth=8)

    def fork_x(z):
        return hub.x - (z - hub.z) * 0.42

    for side in (-0.078, 0.078):
        cyl("fork slider", (fork_x(0.25), side, 0.25), (fork_x(0.50), side, 0.50), 0.025, m.black)
        cyl("fork seal", (fork_x(0.50), side, 0.50), (fork_x(0.52), side, 0.52), 0.027, m.engine)
        cyl("fork tube", (fork_x(0.52), side, 0.52), (fork_x(0.80), side, 0.80), 0.017, m.chrome)
        cyl("axle boss", (hub.x, side - 0.018, hub.z), (hub.x, side + 0.018, hub.z), 0.027, m.black)
        end = 1 if side > 0 else -1
        cyl("axle nut", (hub.x, end * 0.096, hub.z), (hub.x, end * 0.108, hub.z), 0.018, m.chrome)
    cyl("front axle", (hub.x, -0.115, hub.z), (hub.x, 0.115, hub.z), 0.008, m.chrome)
    for z in (0.66, 0.80):
        box("fork clamp", (fork_x(z), 0, z), (0.055, 0.2, 0.03), m.black)
    cyl("steering column", (fork_x(0.66), 0, 0.66), (fork_x(0.95), 0, 0.95), 0.025, m.black)

    front_fender(m)


FENDER = [(88, 519, 529, 0.041), (105, 511, 527, 0.051), (140, 495, 523, 0.061), (180, 479, 522, 0.071),
          (222, 465, 523, 0.076), (250, 462, 522, 0.076), (272, 470, 521, 0.073), (294, 495, 524, 0.064)]


def front_fender(m):
    cross = [(-1.0, 1.0), (-0.95, 0.55), (-0.68, 0.11), (-0.3, 0.01), (0.0, 0.0),
             (0.3, 0.01), (0.68, 0.11), (0.95, 0.55), (1.0, 1.0)]
    top, _ = spline([Vector((u, t, b)) for u, t, b, _ in FENDER], [0] * len(FENDER), 5)
    widths, _ = spline([Vector((u, w, 0)) for u, _, _, w in FENDER], [0] * len(FENDER), 5)
    verts = []
    for (u, vt, vb), w in zip(top, widths):
        for yf, drop in cross:
            verts.append((X(u), yf * w[1], Z(vt) - drop * (Z(vt) - Z(vb))))
    k = len(cross)
    faces = [[i * k + j, i * k + j + 1, (i + 1) * k + j + 1, (i + 1) * k + j]
             for i in range(len(top) - 1) for j in range(k - 1)]
    uvs = [[((verts[i][0] - 0.42) / 0.42, (verts[i][1] + 0.12) / 0.24) for i in f] for f in faces]
    ob = mesh_object("front fender", verts, faces, [m.fender], face_uvs=uvs, sharp=28, recalc=False)
    solid = ob.modifiers.new("thickness", "SOLIDIFY")
    solid.thickness, solid.offset = 0.006, 0.0

    cover = [(577, 486), (591, 479), (608, 481), (618, 487), (622, 498), (623, 560), (622, 611),
             (617, 627), (604, 636), (588, 636), (580, 628), (577, 603), (577, 520)]
    for outline in (cover, [mirror(p) for p in cover]):
        face_on("fork cover", outline,
                lambda y, z, d: interp(z, [(0.43, 0.572), (0.45, 0.577), (0.54, 0.548), (0.61, 0.575), (0.655, 0.553)]),
                lambda y, z, d: interp(z, [(0.43, 0.50), (0.462, 0.482), (0.537, 0.448), (0.606, 0.428), (0.655, 0.47)]),
                [m.white], 0.022)


# ---------------------------------------------------------------- bodywork

# Front-view outline of the leg shield's right half: top centre, outer edge, wing tip ...
SHIELD_EDGE = [(537, 305), (584, 306), (603, 311), (622, 315), (637, 320), (647, 329), (653, 340),
               (658, 353), (663, 373), (667, 396), (669, 425), (669, 480), (668, 560), (667, 620),
               (665, 668), (663, 712), (657, 741), (648, 772), (636, 793), (624, 803), (614, 801)]
# ... and back up the inner edge, arching over the wheel to the centre.
SHIELD_ARCH = [(621, 775), (631, 740), (632, 707), (629, 676), (625, 640), (624, 607), (628, 565),
               (635, 532), (638, 507), (635, 488), (627, 474), (612, 465), (594, 460), (577, 457), (537, 456)]
CREASE = [(407, 396), (430, 414), (455, 430), (478, 442), (500, 452), (537, 453),
          (574, 452), (596, 442), (619, 430), (644, 414), (667, 396)]
SIDE_BODY = [(354, 373), (362, 402), (374, 432), (397, 464), (432, 505), (466, 541), (497, 562),
             (520, 567), (545, 560), (575, 545), (590, 528), (640, 503), (680, 482), (730, 455),
             (795, 424), (850, 400), (900, 378), (935, 366), (977, 361), (975, 390), (968, 412),
             (950, 428), (930, 440), (880, 466), (840, 484), (805, 495), (775, 506), (748, 530),
             (730, 552), (710, 566), (670, 579), (630, 589), (590, 593), (555, 601), (520, 612),
             (490, 627), (465, 646), (445, 663), (436, 684), (428, 697), (401, 720), (398, 714),
             (410, 700), (437, 648), (424, 608), (420, 579), (385, 529), (346, 470), (331, 432),
             (328, 416)]
FLOOR_TRIM = [(340, 362), (354, 373), (362, 402), (374, 432), (397, 464), (432, 505), (466, 541),
              (497, 562), (520, 567), (545, 560), (575, 545), (590, 528), (597, 519), (586, 508),
              (578, 521), (566, 532), (545, 544), (520, 550), (500, 545), (470, 523), (440, 491),
              (408, 453), (388, 423), (378, 397), (370, 368)]
UNDER_SEAT = [(545, 452), (610, 464), (660, 458), (702, 447), (760, 424), (850, 392), (900, 374),
              (906, 379), (850, 403), (795, 427), (730, 458), (680, 485), (640, 506), (592, 531),
              (585, 505), (575, 488), (560, 470)]
SEAT = [(545, 452), (551, 428), (562, 411), (580, 403), (620, 400), (665, 406), (705, 401),
        (740, 391), (790, 372), (840, 358), (885, 349), (906, 353), (913, 366), (890, 380),
        (850, 393), (800, 411), (750, 429), (700, 449), (660, 461), (610, 467), (570, 463)]


def side_uv(p):
    return (p[0] / 1074, 1 - p[1] / 1074)


def body_width(u, v=0):
    return interp(u, [(330, 0.120), (420, 0.150), (500, 0.138), (650, 0.130), (780, 0.120),
                      (880, 0.104), (940, 0.092), (977, 0.072)])


def mirror(p):
    return (1074 - p[0], p[1])


def shield_x(y, z):
    """Depth of the leg shield's front surface: nose line, crease, lip and wrapped sides."""
    a = abs(y)
    v = 182 + (1.063 - z) * 720  # the same height in front-view pixels
    half = interp(max(v, 365), [(q[1], (q[0] - 537) / 752) for q in SHIELD_EDGE[7:-2]] + [(803, 0.104)])
    radius = 0.05
    t = min(1.0, max(0.0, (a - (half - radius)) / radius))
    wrap = 0.044 * t ** 2.4
    top = interp(a * 752, [(0, 305), (47, 306), (66, 311), (85, 315), (100, 320), (110, 329), (116, 340),
                           (121, 353), (130, 390)])
    roll = 0.016 * max(0.0, 1 - max(0.0, v - top) / 20) ** 2
    bow = 0.024 * (a / 0.175) ** 2
    crease = interp(a, [(0.0, 0.687), (0.049, 0.688), (0.079, 0.701), (0.108, 0.718), (0.141, 0.741), (0.172, 0.767)])
    nose = [(0.698, 0.556), (0.748, 0.512), (0.787, 0.477), (0.827, 0.440), (0.885, 0.404), (0.895, 0.392)]
    if z >= crease:
        return interp(z, nose) - bow - wrap - roll
    lip = interp(crease, nose) - bow - wrap - 1.5 * (crease - z)
    low = interp(z, [(0.19, 0.256), (0.262, 0.306), (0.373, 0.331), (0.469, 0.390),
                     (0.573, 0.429), (0.646, 0.452), (0.70, 0.470), (0.77, 0.474)]) - bow * 0.5 - wrap * 0.6
    # soft maximum, so the lip melts into the wing without a jagged seam
    return 0.5 * (lip + low + math.sqrt((lip - low) ** 2 + 0.014 ** 2 * min(1.0, (crease - z) / 0.02)))


def shield_soft(y, z, r=0.013):
    """shield_x averaged over a small disc, like the radius on a moulded panel."""
    total, weight = 2 * shield_x(y, z), 2.0
    for i in range(8):
        a = i * math.pi / 4
        for reach, w in ((r, 0.5), (r * 0.55, 1.0)):
            total += w * shield_x(y + reach * math.cos(a), z + reach * math.sin(a))
            weight += w
    return total / weight


def leg_shield(m):
    def world(u, v):
        y, z = front_yz(u, v)
        return Vector((shield_soft(y, z), y, z))

    def paint_uv(u, v):
        return ((u - 397) / 280, 1 - (v - 298) / 172)

    outline = (SHIELD_EDGE + SHIELD_ARCH + [mirror(p) for p in SHIELD_ARCH[-2::-1]]
               + [mirror(p) for p in SHIELD_EDGE[:0:-1]])
    pts, tris = triangulate(outline, 6, (3, 8, 15, 24), lines=[CREASE])
    verts = [world(u, v) for u, v in pts]
    uvs = [paint_uv(u, v) for u, v in pts]
    faces = [list(t) for t in tris]

    def skirt(chain, back, rows):
        """Carry an edge of the front face rearwards."""
        chain = densify(chain, 6, closed=False)
        base = len(verts)
        for u, v in chain:
            front = world(u, v)
            rear = back(front)
            for k in range(rows + 1):
                t = k / rows
                p = front.lerp(rear, t)
                if rows > 1:
                    p.y += math.copysign(0.006, p.y) * math.sin(math.pi * t) * min(1.0, abs(p.y) / 0.1)
                    if front.z > 0.84:
                        p.z += 0.007 * math.sin(math.pi * t)
                verts.append(p)
                uvs.append(paint_uv(u, v))
        for i in range(len(chain) - 1):
            for k in range(rows):
                a = base + i * (rows + 1) + k
                b = a + rows + 1
                faces.append([a, b, b + 1, a + 1])

    def rear_edge(p):
        x = interp(p.z, [(0.179, 0.229), (0.221, 0.208), (0.321, 0.156), (0.398, 0.181), (0.454, 0.188),
                         (0.55, 0.256), (0.663, 0.331), (0.737, 0.358), (0.763, 0.365), (0.852, 0.316)])
        return Vector((min(x, p.x - 0.006), p.y * 0.97, min(p.z, 0.862)))

    skirt([mirror(p) for p in SHIELD_EDGE[:0:-1]] + SHIELD_EDGE, rear_edge, 4)
    inner = [SHIELD_EDGE[-1]] + SHIELD_ARCH + [mirror(p) for p in SHIELD_ARCH[-2::-1]] + [mirror(SHIELD_EDGE[-1])]
    skirt(inner, lambda p: p - Vector((0.04, 0, 0)), 1)
    ob = mesh_object("leg shield", verts, faces, [m.nose], face_uvs=[[uvs[i] for i in f] for f in faces],
                     sharp=46, weld=0.0006)
    if sum(f.normal.x * f.area for f in ob.data.polygons) < 0:
        ob.data.flip_normals()
    solid = ob.modifiers.new("thickness", "SOLIDIFY")
    solid.thickness, solid.offset = 0.006, 0.0
    shield_details(m)


def shield_details(m):
    """The raised parts: lock panel, two round bosses and the lip under the yellow strip."""
    def at(u, v, lift):
        y, z = front_yz(u, v)
        return (shield_soft(y, z) + lift, y, z)

    panel = [(509, 309), (566, 309), (564, 326), (556, 348), (545, 357), (530, 357), (519, 348), (511, 326)]
    face_on("lock panel", panel, lambda y, z, d: shield_soft(y, z) + 0.008,
            lambda y, z, d: shield_soft(y, z) - 0.004, [m.white], 0.005, step=5)
    tube("lock trim", [at(515, 336, 0.009), at(526, 342, 0.009), at(537, 344, 0.009), at(548, 342, 0.009),
                       at(559, 336, 0.009)], 0.0022, m.alu, sides=8, smooth=4)
    cyl("lock", at(537, 318, 0.004), at(537, 318, 0.012), 0.0125, m.dark)
    for u in (520, 554):
        ring = [at(u + 9 * math.cos(a * math.pi / 8), 419 + 9 * math.sin(a * math.pi / 8), 0.003)
                for a in range(17)]
        tube("boss", ring, 0.0036, m.yellow, sides=8)
    tube("strip lip", [at(u, v, 0.001) for u, v in ((506, 456), (515, 461), (537, 463), (559, 461), (568, 456))],
         0.0055, m.yellow, sides=10, smooth=5)


def bodywork(m):
    leg_shield(m)
    slab("inner shield", [(322, 420), (356, 420), (436, 648), (412, 690), (372, 672), (352, 612), (320, 540)],
         0.128, [m.black], r=0.01, step=14)
    slab("side body", SIDE_BODY, body_width, [m.body_left, m.body_right, m.body_left], r=0.022, uv=side_uv)
    slab("floor trim", FLOOR_TRIM, lambda u, v: body_width(u) + 0.006, [m.black], r=0.008, step=8)
    slab("steering neck", [(340, 350), (368, 342), (402, 345), (412, 360), (395, 392), (378, 420),
                           (374, 432), (362, 402), (354, 373), (340, 362)], 0.085, [m.black], r=0.02)
    slab("under seat", UNDER_SEAT, 0.112, [m.black], r=0.012, step=12)
    slab("seat", SEAT, lambda u, v: interp(u, [(545, 0.072), (600, 0.108), (720, 0.112), (820, 0.098), (913, 0.066)]),
         [m.seat], r=0.045)

    slab("tail light", [(960, 372), (988, 358), (986, 392), (975, 414), (958, 424), (950, 404)],
         0.074, [m.red], r=0.022, step=6)
    slab("tail lens", [(944, 412), (974, 396), (971, 421), (949, 436)], 0.082, [m.lens], r=0.012, step=6)
    half = [(897, 0.084, 384), (925, 0.092, 365), (950, 0.086, 348), (976, 0.068, 337), (990, 0.035, 338)]
    rail = half + [(992, 0.0, 339)] + [(u, -y, v) for u, y, v in reversed(half)]
    tube("grab rail", [(X(u), y * 0.86, Z(v)) for u, y, v in rail], 0.012, m.white, smooth=5)
    slab("tail spoiler", [(914, 374), (940, 354), (973, 340), (987, 342), (964, 358), (931, 379)],
         0.05, [m.white], r=0.014, step=7)
    for side in (1, -1):
        tube("seat rail", [(X(800), side * (body_width(800) + 0.005), Z(429)),
                           (X(906), side * (body_width(906) + 0.005), Z(381))], 0.0085, m.chrome, sides=4)

    slab("rear fender", [(878, 430), (945, 440), (966, 478), (990, 520), (1017, 540), (1008, 552),
                         (975, 546), (952, 527), (930, 494), (902, 478), (866, 470)],
         0.066, [m.black], r=0.022)
    for side in (-0.028, 0.028):
        p = Vector((X(981), side, Z(505)))
        n = Vector((-0.86, 0, 0.5))
        cyl("plate hole", p - n * 0.004, p + n * 0.003, 0.007, m.dark, sides=10)
    slab("inner fender", [(640, 505), (760, 470), (862, 436), (890, 470), (800, 505), (720, 540), (660, 580), (600, 592)],
         0.072, [m.black], r=0.015, step=14)


# ------------------------------------------------- headlight and handlebar

def front_yz(uf, vf):
    """Front-view pixels to (y, z)."""
    return (uf - 537) / 752, 1.063 - (vf - 182) / 720


def cowl_front(y, z):
    return interp(z, [(0.86, 0.36), (0.895, 0.41), (0.912, 0.437), (0.95, 0.43), (1.0, 0.397),
                      (1.03, 0.362), (1.07, 0.31)]) - 1.1 * y * y


def face_on(name, outline, front, back, mats, r, step=7):
    """A solid drawn as a front-view outline; front/back give its depth along X."""
    def place(depth, sign):
        def fn(uf, vf, d):
            y, z = front_yz(uf, vf)
            return (depth(y, z, d) + sign * corner(d / 745, r), y, z)
        return fn

    rpx = r * 745
    return shell(name, outline, place(front, -1), place(back, 1), mats, step=step,
                 rings=[rpx * f for f in (0.08, 0.3, 0.65, 1.0)])


def cockpit(m):
    cowl = [(480, 178), (594, 178), (598, 186), (601, 204), (614, 207), (642, 208), (677, 210), (680, 216),
            (676, 240), (669, 260), (648, 265), (616, 275), (590, 286), (578, 295), (560, 301), (537, 303),
            (514, 301), (496, 295), (484, 286), (458, 276), (428, 267), (406, 261), (401, 253), (396, 226),
            (395, 212), (420, 209), (452, 209), (471, 205), (473, 192), (477, 182)]
    face_on("headlight cowl", cowl, lambda y, z, d: cowl_front(y, z),
            lambda y, z, d: 0.258 - 0.25 * y * y, [m.yellow, m.black, m.yellow], 0.024, step=6)
    visor = [(481, 179), (593, 179), (597, 187), (600, 204), (605, 222), (594, 224), (564, 225), (537, 226),
             (510, 225), (480, 224), (469, 221), (472, 205), (474, 192), (477, 183)]
    face_on("visor", visor, lambda y, z, d: cowl_front(y, z) + 0.009,
            lambda y, z, d: cowl_front(y, z) - 0.02, [m.yellow], 0.008, step=5)

    def dome(height, reach):
        return lambda y, z, d: cowl_front(y, z) + 0.006 + height * (1 - (1 - min(d / reach, 1)) ** 2)

    lens = [(478, 229), (485, 224), (510, 226), (537, 227), (564, 226), (589, 224), (596, 229), (594, 242),
            (588, 263), (581, 279), (567, 287), (537, 292), (507, 287), (493, 280), (486, 263), (480, 244)]
    face_on("headlight", lens, dome(0.013, 34), lambda y, z, d: cowl_front(y, z) - 0.03,
            [m.lens], 0.006, step=4)
    rim = [(lambda yz: (cowl_front(*yz) + 0.008, *yz))(front_yz(u, v)) for u, v in densify(lens, 8)]
    tube("headlight rim", rim + rim[:2], 0.0032, m.alu, sides=8)
    lamp = [(607, 262), (611, 246), (619, 233), (632, 227), (658, 221), (666, 222), (668, 231), (662, 243),
            (648, 253), (628, 260), (613, 264)]
    for outline in (lamp, [mirror(p) for p in lamp]):
        face_on("winker", outline, dome(0.007, 16), lambda y, z, d: cowl_front(y, z) - 0.025,
                [m.lens], 0.005, step=4)
    dash = [(474, 188), (600, 188), (636, 214), (671, 226), (646, 262), (584, 273), (566, 335),
            (508, 335), (490, 273), (428, 262), (403, 226), (438, 214)]
    face_on("handlebar cover", dash, lambda y, z, d: 0.268 - 0.25 * y * y,
            lambda y, z, d: 0.198 + 0.4 * y * y, [m.black], 0.02, step=9)
    box("speedometer", (0.197, 0, 1.042), (0.012, 0.125, 0.036), m.lens, (0, -0.35, 0))

    tube("handlebar", [(X(391), -0.235, Z(313)), (X(374), -0.16, Z(311)), (X(370), 0, Z(315)),
                       (X(374), 0.16, Z(311)), (X(391), 0.235, Z(313))], 0.013, m.black, smooth=6)
    for s in (1, -1):
        cyl("grip", (X(392), s * 0.232, Z(313)), (X(407), s * 0.334, Z(314)), 0.0185, m.black)
        cyl("grip collar", (X(391), s * 0.228, Z(313)), (X(392), s * 0.238, Z(313)), 0.024, m.black)
        cyl("bar end", (X(407), s * 0.334, Z(314)), (X(410), s * 0.354, Z(314)), 0.019, m.chrome, r2=0.01)
        box("switch block", (X(385), s * 0.208, Z(309)), (0.052, 0.048, 0.055), m.black, bevel=0.012)
        button = Vector((X(385) - 0.027, s * 0.208, Z(309) + 0.008))
        cyl("switch", button, button - Vector((0.007, 0, 0)), 0.008, m.red if s < 0 else m.alu, sides=12)
        tube("lever", [(X(374), s * 0.198, Z(308)), (X(357), s * 0.236, Z(309)), (X(360), s * 0.335, Z(316))],
             0.0065, m.black, sides=8, smooth=5)
        tube("mirror stalk", [(X(364), s * 0.168, Z(298)), (X(368), s * 0.175, Z(262)),
                              (X(372), s * 0.212, Z(240)), (X(373), s * 0.243, Z(230))],
             0.0062, m.black, sides=10, smooth=8)
        tilt = (s * math.radians(11), 0, 0)
        ellipsoid("mirror", (X(374), s * 0.268, Z(224)), (0.027, 0.068, 0.041), m.black, tilt)
        ellipsoid("mirror glass", (X(374) - 0.02, s * 0.268, Z(224)), (0.009, 0.061, 0.035), m.mirror, tilt)


# ------------------------------------------- engine, frame and running gear

def engine_and_frame(m):
    tube("down tube", [(0.35, 0, 0.87), (0.29, 0, 0.70), (0.19, 0, 0.50), (0.05, 0, 0.42), (-0.14, 0, 0.40)],
         0.032, m.black, smooth=6)
    for s in (1, -1):
        tube("rear frame", [(-0.12, s * 0.05, 0.40), (-0.30, s * 0.075, 0.50), (-0.50, s * 0.085, 0.62),
                            (-0.76, s * 0.06, 0.73)], 0.017, m.black, smooth=5)

    slab("crankcase", [(452, 640), (466, 620), (492, 606), (560, 604), (600, 612), (618, 640), (606, 688),
                       (575, 712), (520, 722), (475, 714), (452, 690)], 0.1, [m.engine], r=0.025, step=10)
    box("carburettor", (X(585), 0, Z(597)), (0.11, 0.1, 0.075), m.alu, bevel=0.02)
    box("cylinder", (0.125, 0, Z(668)), (0.13, 0.1, 0.095), m.engine)
    for i in range(9):
        box("cooling fin", (0.075 + i * 0.0135, 0, Z(668) - i * 0.0015), (0.0055, 0.158 - i * 0.002, 0.132),
            m.engine, bevel=0.002)
    box("cylinder head", (0.208, 0, Z(668) - 0.014), (0.032, 0.13, 0.112), m.engine, bevel=0.015)

    centre = (X(522), 0, Z(662))
    revolve("clutch cover", [(0.001, -0.158), (0.07, -0.157), (0.083, -0.151), (0.09, -0.137),
                             (0.09, -0.09), (0.001, -0.09)], centre, m.engine, seg=64, closed=False)
    revolve("cover ring", [(0.067, -0.1595), (0.072, -0.1595), (0.072, -0.155), (0.067, -0.155)],
            centre, m.chrome, seg=64)
    text("yamaha badge", "YAMAHA", 0.027, m.chrome, (centre[0], -0.1593, centre[2]), (math.pi / 2, 0, 0))
    for a in (25, 115, 205, 335):
        x = centre[0] + 0.096 * math.cos(math.radians(a))
        z = centre[2] + 0.096 * math.sin(math.radians(a))
        cyl("case bolt", (x, -0.095, z), (x, -0.122, z), 0.008, m.chrome, sides=10)
    revolve("magneto cover", [(0.001, 0.142), (0.058, 0.14), (0.072, 0.128), (0.076, 0.09), (0.001, 0.09)],
            centre, m.engine, seg=48, closed=False)
    for dz in (-0.018, 0.018):
        box("cover rib", (centre[0], 0.141, centre[2] + dz), (0.105, 0.012, 0.009), m.engine, bevel=0.003)
    slab("sprocket cover", [(576, 628), (598, 612), (642, 602), (653, 640), (646, 684), (624, 698),
                            (588, 690), (573, 662)], 0.016, [m.chrome], r=0.012, y=0.106, step=8)
    revolve("cover boss", [(0.001, 0.127), (0.028, 0.126), (0.034, 0.121), (0.034, 0.116), (0.001, 0.116)],
            (X(614), 0, Z(650)), m.chrome, seg=40, closed=False)
    for u, v in ((588, 618), (638, 612), (640, 682), (586, 678)):
        cyl("cover bolt", (X(u), 0.112, Z(v)), (X(u), 0.129, Z(v)), 0.0085, m.alu, sides=6)
    slab("case flange", [(578, 632), (600, 620), (636, 612), (642, 672), (598, 682), (580, 660)],
         0.012, [m.alu], r=0.008, y=-0.1, step=8)

    # foot controls
    peg_z, peg_x = Z(712), X(560)
    cyl("footpeg bar", (peg_x, -0.175, peg_z), (peg_x, 0.175, peg_z), 0.012, m.chrome)
    for s in (1, -1):
        cyl("footpeg", (peg_x, s * 0.165, peg_z), (peg_x, s * 0.258, peg_z), 0.022, m.black)
        for i in range(5):
            cyl("footpeg rib", (peg_x, s * (0.174 + i * 0.018), peg_z), (peg_x, s * (0.182 + i * 0.018), peg_z),
                0.0245, m.black)
    tube("gear lever", [(X(505), 0.155, Z(715)), (X(552), 0.152, Z(716)), (X(600), 0.14, Z(699)),
                        (X(640), 0.12, Z(690))], 0.0085, m.chrome, sides=10, smooth=5)
    cyl("gear toe", (X(505), 0.135, Z(715)), (X(505), 0.195, Z(715)), 0.012, m.chrome)
    tube("brake pedal", [(X(492), -0.15, Z(718)), (X(545), -0.155, Z(726)), (X(600), -0.14, Z(706)),
                         (X(636), -0.105, Z(670))], 0.009, m.chrome, sides=10, smooth=5)
    box("brake pad", (X(492), -0.16, Z(718)), (0.038, 0.045, 0.016), m.black)
    tube("kick starter", [(X(596), -0.125, Z(664)), (X(610), -0.19, Z(648)), (X(622), -0.215, Z(612)),
                          (X(628), -0.218, Z(584))], 0.0105, m.chrome, sides=10, smooth=5)
    cyl("kick peg", (X(632), -0.22, Z(584)), (X(574), -0.228, Z(579)), 0.016, m.black)

    exhaust(m)
    centre_stand(m)


def exhaust(m):
    path = [(0.20, -0.045, 0.262), (0.13, -0.105, 0.18), (-0.02, -0.165, 0.162), (-0.17, -0.18, 0.174),
            (-0.32, -0.184, 0.206), (-0.47, -0.19, 0.268), (-0.60, -0.192, 0.336), (-0.70, -0.192, 0.386),
            (-0.758, -0.192, 0.418)]
    radii = [0.019, 0.021, 0.029, 0.045, 0.058, 0.054, 0.038, 0.027, 0.024]
    tube("expansion chamber", path, radii, m.engine, sides=28, smooth=8)

    # chrome heat shield: the outer half of the front part of the chamber
    pts, rad = spline([Vector(p) for p in path], radii, 8)
    pts, rad = pts[11:42], rad[11:42]
    k, verts, faces = 14, [], []
    for i, (p, r) in enumerate(zip(pts, rad)):
        t = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        out = Vector((0, -1, 0))
        out = (out - t * out.dot(t)).normalized()
        up = t.cross(out)
        if up.z < 0:
            up = -up
        end = min(1.0, 0.45 + 0.2 * min(i, len(pts) - 1 - i))
        for j in range(k):
            a = math.radians(-105 + 175 * j / (k - 1)) * end
            verts.append(p + (out * math.cos(a) + up * math.sin(a)) * (r + 0.007))
    for i in range(len(pts) - 1):
        for j in range(k - 1):
            faces.append([i * k + j, i * k + j + 1, (i + 1) * k + j + 1, (i + 1) * k + j])
    ob = mesh_object("heat shield", verts, faces, [m.chrome], sharp=60)
    solid = ob.modifiers.new("thickness", "SOLIDIFY")
    solid.thickness, solid.offset = 0.004, 0.0

    a, b = Vector((-0.752, -0.192, 0.415)), Vector((-0.975, -0.192, 0.548))
    axis = (b - a).normalized()
    cyl("muffler inlet", a - axis * 0.015, a + axis * 0.03, 0.025, m.engine, r2=0.038)
    cyl("muffler", a + axis * 0.03, b, 0.039, m.chrome, sides=40)
    cyl("muffler cap", b, b + axis * 0.014, 0.036, m.engine, sides=40)
    cyl("tail pipe", b + axis * 0.012, b + axis * 0.03, 0.013, m.black)
    cyl("tail hole", b + axis * 0.03, b + axis * 0.031, 0.009, m.dark)
    cyl("muffler hanger", (-0.76, -0.19, 0.45), (-0.72, -0.1, 0.56), 0.009, m.black)


def centre_stand(m):
    for s in (1, -1):
        top, foot = (-0.232, s * 0.055, 0.27), (-0.243, s * 0.105, 0.008)
        cyl("stand leg", top, foot, 0.014, m.black)
        box("stand foot", (-0.243, s * 0.11, 0.006), (0.055, 0.032, 0.012), m.black, bevel=0.004)
    cyl("stand brace", (-0.238, -0.082, 0.13), (-0.238, 0.082, 0.13), 0.011, m.black)
    cyl("stand pivot", (-0.232, -0.085, 0.265), (-0.232, 0.085, 0.265), 0.012, m.engine)
    tube("stand lever", [(-0.243, 0.108, 0.025), (-0.285, 0.13, 0.042), (-0.34, 0.165, 0.048)],
         0.0085, m.black, sides=10, smooth=5)
    spring("stand spring", (-0.222, 0.08, 0.215), (-0.232, 0.102, 0.07), 0.0095, 0.0025, 11, m.chrome)


def rear_end(m):
    hub = REAR_HUB
    before = set(MODEL.objects)
    wheel("rear", hub, 0.285, 0.08, (95, 215, 335), m)
    revolve("brake drum", [(0.001, -0.066), (0.052, -0.064), (0.066, -0.048), (0.066, -0.02), (0.001, -0.02)],
            hub, m.alu, seg=48, closed=False)
    spinning = [o for o in MODEL.objects if o not in before]
    cyl("rear axle", (hub.x, -0.11, hub.z), (hub.x, 0.11, hub.z), 0.01, m.chrome)

    arm = [(598, 645), (640, 642), (856, 631), (874, 640), (874, 662), (858, 668), (700, 669), (640, 677), (598, 677)]
    for s in (1, -1):
        slab("swingarm", arm, 0.013, [m.chrome], r=0.007, y=s * 0.058, step=10)
        cyl("axle cap", (hub.x, s * 0.072, hub.z), (hub.x, s * 0.096, hub.z), 0.018, m.chrome)
        plate = [(628, 662), (648, 646), (700, 626), (736, 610), (764, 590), (797, 583), (807, 598),
                 (773, 615), (746, 640), (702, 660), (668, 673), (657, 699), (636, 697), (627, 680)]
        slab("peg bracket", plate, 0.006, [m.chrome], r=0.004, y=s * 0.092, step=8)
        slab("bracket slot", [(668, 649), (694, 637), (698, 652), (672, 664)], 0.0072, [m.dark],
             r=0, y=s * 0.092, step=8)
        for u, v in ((642, 660), (651, 690), (790, 596)):
            cyl("bracket bolt", (X(u), s * 0.097, Z(v)), (X(u), s * 0.108, Z(v)), 0.01, m.chrome, sides=8)
        cyl("pillion peg", (X(772), s * 0.098, Z(598)), (X(802), s * 0.14, Z(580)), 0.013, m.chrome)
    cyl("swingarm pivot", (X(610), -0.105, Z(662)), (X(610), 0.105, Z(662)), 0.018, m.chrome)

    WHEELS["rear_wheel"] = (hub, spinning + sprocket_and_chain(m))
    for s in (1, -1):
        shock(m, Vector((X(780), s * 0.116, Z(511))), Vector((X(846), s * 0.1, Z(626))), s)


def sprocket_and_chain(m):
    hub, y = REAR_HUB, 0.077
    before = set(MODEL.objects)
    teeth, outline = 34, []
    for i in range(teeth * 4):
        a = 2 * math.pi * i / (teeth * 4)
        r = 0.071 if i % 4 in (1, 2) else 0.064
        outline.append((r * math.cos(a), r * math.sin(a)))
    n = len(outline)
    verts = [(hub.x + x, y + d, hub.z + z) for d in (-0.0025, 0.0025) for x, z in outline]
    faces = [list(range(n)), list(range(n, 2 * n))[::-1]]
    faces += [[i, i + n, (i + 1) % n + n, (i + 1) % n] for i in range(n)]
    mesh_object("rear sprocket", verts, faces, [m.alu], sharp=30)
    for i in range(6):
        a = 2 * math.pi * i / 6
        p = Vector((hub.x + 0.041 * math.cos(a), y, hub.z + 0.041 * math.sin(a)))
        cyl("sprocket hole", p - Vector((0, 0.0032, 0)), p + Vector((0, 0.0032, 0)), 0.01, m.dark, sides=12)

    sprocket = [o for o in MODEL.objects if o not in before]

    front = Vector((-0.085, y, 0.305))
    r0, r1 = 0.033, 0.07
    cyl("front sprocket", front - Vector((0, 0.004, 0)), front + Vector((0, 0.004, 0)), r0 - 0.003, m.alu)
    d = hub - front
    base = math.atan2(d.z, d.x)
    spread = math.acos((r0 - r1) / math.hypot(d.x, d.z))
    top, bottom = base - spread, base + spread
    if math.sin(top) < 0:
        top, bottom = bottom, top
    top %= 2 * math.pi
    bottom %= 2 * math.pi

    def at(c, r, a):
        return Vector((c.x + r * math.cos(a), y, c.z + r * math.sin(a)))

    path = [at(hub, r1, top + (bottom - top) * i / 20) for i in range(21)]
    path += [at(front, r0, bottom + (top + 2 * math.pi - bottom) * i / 20) for i in range(21)]
    path.append(path[0])
    travelled, wanted, count = 0.0, 0.0, 0
    for a, b in zip(path, path[1:]):
        length = (b - a).length
        while wanted <= travelled + length and length > 0:
            p = a.lerp(b, (wanted - travelled) / length)
            direction = (b - a).normalized()
            angle = math.atan2(direction.z, direction.x)
            wide = 0.011 if count % 2 else 0.008
            box("chain link", p, (0.0112, wide, 0.0085), m.alu, (0, -angle, 0), 0.002)
            wanted += 0.0127
            count += 1
        travelled += length
    return sprocket


def shock(m, top, bottom, s):
    def at(t):
        return top.lerp(bottom, t)

    cyl("shock rod", at(0), at(0.97), 0.0095, m.chrome)
    cyl("shock body", at(0.02), at(0.42), 0.019, m.engine)
    spring("shock spring", at(0.1), at(0.76), 0.027, 0.0058, 8, m.black)
    cyl("spring seat", at(0.07), at(0.11), 0.032, m.engine)
    cyl("spring seat", at(0.75), at(0.79), 0.032, m.engine)
    cyl("preload adjuster", at(0.79), at(0.89), 0.023, m.anodised, sides=8)
    cyl("lower eye", (bottom.x, bottom.y - s * 0.012, bottom.z), (bottom.x, bottom.y + s * 0.018, bottom.z),
        0.019, m.chrome)
    cyl("top eye", (top.x, top.y - s * 0.035, top.z), (top.x, top.y + s * 0.016, top.z), 0.017, m.chrome)
    back = Vector((-0.047, 0, -0.012))
    cyl("reservoir", at(-0.02) + back, at(0.3) + back, 0.0195, m.engine)
    cyl("reservoir cap", at(0.3) + back, at(0.33) + back, 0.015, m.black)


# -------------------------------------------------------------------- studio

VIEWS = {  # camera position, target, focal length (mm)
    "quarter": ((2.8, -3.88, 1.55), (-0.02, 0.0, 0.53), 93),
    "front": ((7.0, 0.0, 1.10), (0.0, 0.0, 0.561), 168),
    "side": ((-0.037, 5.0, 0.95), (-0.037, 0.0, 0.535), 87),
    "rear": ((-7.0, 0.0, 1.07), (0.0, 0.0, 0.54), 168),
}


def aim(obj, position, target):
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
    stops = [(0.0, "4a473d"), (0.46, "8d8a7c"), (0.52, "4f4c42"), (0.68, "bab9b0"), (1.0, "ffffff")]
    elements = ramp.color_ramp.elements
    while len(elements) < len(stops):
        elements.new(0.5)
    for element, (position, colour) in zip(elements, stops):
        element.position, element.color = position, (*linear(colour), 1)
    background = nodes["Background"]
    links.new(ramp.outputs["Color"], background.inputs["Color"])
    background.inputs["Strength"].default_value = 0.95

    me = bpy.data.meshes.new("floor")
    me.from_pydata([(-12, -12, -0.006), (12, -12, -0.006), (12, 12, -0.006), (-12, 12, -0.006)], [], [[0, 1, 2, 3]])
    me.materials.append(material("floor", "8d875f", rough=0.9))
    floor = bpy.data.objects.new("floor", me)
    coll.objects.link(floor)
    floor.is_shadow_catcher = True

    def area(name, position, energy, size, colour=(1, 1, 1)):
        light = bpy.data.lights.new(name, "AREA")
        light.energy, light.size, light.color = energy, size, colour
        ob = bpy.data.objects.new(name, light)
        coll.objects.link(ob)
        aim(ob, position, (0, 0, 0.5))

    area("key", (2.2, -1.2, 3.0), 75, 2.5, (1.0, 0.98, 0.95))
    area("fill", (0.8, 3.0, 1.7), 65, 3.0)
    area("rim", (-2.8, -1.6, 2.0), 45, 1.5)

    camera = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    coll.objects.link(camera)
    scene.camera = camera
    position, target, camera.data.lens = VIEWS["quarter"]
    aim(camera, position, target)

    scene.render.engine = "CYCLES"
    scene.cycles.use_denoising = True
    scene.render.film_transparent = True
    scene.view_settings.view_transform = "Standard"


def backdrop(size):
    stops = [(0.0, (133, 125, 78)), (0.16, (131, 123, 76)), (0.175, (102, 92, 45)), (0.45, (104, 94, 47)),
             (0.62, (119, 109, 63)), (0.80, (164, 160, 127)), (0.90, (169, 165, 133)), (1.0, (141, 136, 98))]
    column = Image.new("RGBA", (1, size))
    for row in range(size):
        t = row / (size - 1)
        column.putpixel((0, row), tuple(round(interp(t, [(p, c[i]) for p, c in stops])) for i in range(3)) + (255,))
    return column.resize((size, size))


def render(scene, folder, views, size, samples):
    os.makedirs(folder, exist_ok=True)
    scene.render.resolution_x = scene.render.resolution_y = size
    scene.cycles.samples = samples
    for name in views:
        position, target, scene.camera.data.lens = VIEWS[name]
        aim(scene.camera, position, target)
        path = os.path.join(folder, name + ".png")
        scene.render.filepath = path
        bpy.ops.render.render(write_still=True)
        image = backdrop(size)
        shot = Image.open(path).convert("RGBA")
        alpha = shot.getchannel("A")
        shadow = shot.convert("L").point(lambda p: 255 if p < 6 else 0)  # catcher pixels are pure black
        soft = alpha.point(lambda a: int(a * 0.65) if a < 235 else a)
        shot.putalpha(Image.composite(soft, alpha, shadow))
        image.alpha_composite(shot)
        image.convert("RGB").save(path)


# ---------------------------------------------------------------------- main

def build():
    global MODEL
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    MODEL = bpy.data.collections.new("Yamaha F1Z-R")
    scene.collection.children.link(MODEL)
    with tempfile.TemporaryDirectory() as tex_dir:
        m = Materials(tex_dir)
    front_end(m)
    bodywork(m)
    cockpit(m)
    engine_and_frame(m)
    rear_end(m)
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
    """Three nodes (body, front_wheel, rear_wheel) and a looping one-turn-per-second spin."""
    spinning = {o for _, parts in WHEELS.values() for o in parts}
    groups = [("body", Vector(), [o for o in MODEL.objects if o not in spinning])]
    groups += [(name, hub, parts) for name, (hub, parts) in WHEELS.items()]
    merged = [merge(name, parts, origin) for name, origin, parts in groups]
    root = bpy.data.objects.new("Yamaha_F1ZR", None)
    MODEL.objects.link(root)
    for ob in merged:
        ob.parent = root
    scene.name = "roll"  # becomes the glTF animation name
    scene.render.fps = frames
    scene.frame_start, scene.frame_end = 0, frames
    for ob in merged[1:]:
        for frame in range(frames + 1):
            ob.rotation_euler.y = 2 * math.pi * frame / frames  # +Y rolls forwards
            ob.keyframe_insert("rotation_euler", index=1, frame=frame)
    scene.frame_set(0)
    return root


def export(scene, folder):
    root = assemble(scene)
    bpy.ops.object.select_all(action="DESELECT")
    for ob in [root, *root.children]:
        ob.select_set(True)
    bpy.ops.export_scene.gltf(filepath=os.path.join(folder, "yamaha-f1zr.glb"), export_format="GLB",
                              use_selection=True, export_apply=True, export_animation_mode="SCENE",
                              export_anim_scene_split_object=False)
    bpy.context.preferences.filepaths.save_version = 0  # no .blend1 backups
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(folder, "yamaha-f1zr.blend"), compress=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=os.path.dirname(os.path.abspath(__file__)), help="where to write the model")
    parser.add_argument("--render", metavar="DIR", help="also render previews into DIR")
    parser.add_argument("--views", default=",".join(VIEWS), help="comma separated: " + ",".join(VIEWS))
    parser.add_argument("--frame", type=int, default=0, help="animation frame to preview")
    parser.add_argument("--size", type=int, default=1074)
    parser.add_argument("--samples", type=int, default=64)
    args = parser.parse_args()

    scene = build()
    studio(scene)
    os.makedirs(args.out, exist_ok=True)
    export(scene, os.path.abspath(args.out))
    scene.frame_set(args.frame)
    if args.render:
        render(scene, os.path.abspath(args.render), args.views.split(","), args.size, args.samples)


if __name__ == "__main__":
    main()
