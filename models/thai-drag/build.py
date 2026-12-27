"""Original Thai-style drag bike: bare blue frame, wooden plank seat, skinny spoked wheels.

Modelled from scratch in code: no mesh or texture comes from a game mod.

Usage:  pip install bpy pillow
        python build.py [--out DIR] [--render DIR] [--views quarter,side,...]

Metres, Z up, the bike faces +X and both tyres stand on Z = 0.  The glTF holds the
nodes body, front_wheel and rear_wheel and a looping "roll" animation.
"""

import argparse
import math
import os
import random
import tempfile

import bpy  # must come first: it provides bmesh and mathutils
import bmesh
from mathutils import Matrix, Vector
from PIL import Image, ImageDraw, ImageFilter

FRONT_HUB = Vector((0.68, 0.0, 0.275))
REAR_HUB = Vector((-0.66, 0.0, 0.285))
RAKE = math.radians(24)
AXIS = Vector((-math.sin(RAKE), 0.0, math.cos(RAKE)))  # up the fork
BACK = Vector((-math.cos(RAKE), 0.0, -math.sin(RAKE)))  # from the fork towards the frame


def V(x, y, z):
    return Vector((x, y, z))


# ------------------------------------------------------------------ textures

def wood_image(width=1024, height=192):
    rng = random.Random(7)
    image = Image.new("RGB", (width, height), (172, 113, 61))
    draw = ImageDraw.Draw(image)
    for _ in range(100):
        y, amp = rng.uniform(0, height), rng.uniform(1, 7)
        freq, phase = rng.uniform(0.004, 0.014), rng.uniform(0, 2 * math.pi)
        shade = rng.choice([(136, 83, 40), (116, 68, 32), (192, 136, 82), (150, 94, 48)])
        line = [(x, y + amp * math.sin(freq * x + phase)) for x in range(0, width + 16, 16)]
        draw.line(line, fill=shade, width=rng.choice([1, 2, 2, 4]))
    for _ in range(3):
        cx, cy = rng.uniform(0.1, 0.9) * width, rng.uniform(0.2, 0.8) * height
        for k in range(4):
            draw.ellipse([cx - 28 + 6 * k, cy - 10 + 2 * k, cx + 28 - 6 * k, cy + 10 - 2 * k],
                         outline=(104, 60, 28), width=2)
    return image.filter(ImageFilter.GaussianBlur(0.8))


HEAT = [(0.0, "4a5f96"), (0.09, "6d4b90"), (0.17, "a0604e"), (0.26, "c6a25e"), (0.38, "c8c7c2"), (1.0, "c8c7c2")]


def heat_image(width=512, height=8):
    """Exhaust steel, blue at the port fading through purple and straw to silver."""
    image = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(image)
    for x in range(width):
        t = x / (width - 1)
        (a, ca), (b, cb) = next((p, q) for p, q in zip(HEAT, HEAT[1:]) if t <= q[0])
        k = (t - a) / (b - a)
        colour = tuple(round(int(ca[i:i + 2], 16) * (1 - k) + int(cb[i:i + 2], 16) * k) for i in (0, 2, 4))
        draw.line([(x, 0), (x, height)], fill=colour)
    return image


def cowl_image(size=512):
    image = Image.new("RGB", (size, size), (22, 86, 196))
    draw = ImageDraw.Draw(image)

    def chevron(y, thick, colour):
        mid = size / 2
        draw.polygon([(0, y), (mid, y + 150), (size, y), (size, y + thick), (mid, y + 150 + thick), (0, y + thick)],
                     fill=colour)

    chevron(175, 62, (238, 238, 234))
    chevron(262, 16, (214, 170, 66))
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


def textured(name, image, folder, metal=0.0, rough=0.4, coat=0.0):
    path = os.path.join(folder, name.replace(" ", "_") + ".png")
    image.save(path)
    m = material(name, "ffffff", metal, rough, coat)
    nodes, links = m.node_tree.nodes, m.node_tree.links
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(path)
    tex.image.pack()
    tex.extension = "EXTEND"
    links.new(tex.outputs["Color"], nodes["Principled BSDF"].inputs["Base Color"])
    return m


class Materials:
    def __init__(self, tex_dir):
        self.frame = material("candy blue", "1656c4", metal=0.6, rough=0.24, coat=1.0)
        self.gold = material("gold anodised", "d2a63c", metal=1.0, rough=0.28)
        self.red = material("red anodised", "c8201a", metal=0.6, rough=0.3, coat=0.5)
        self.chrome = material("chrome", "d9d8d3", metal=1.0, rough=0.16)
        self.alu = material("aluminium", "b2b1ad", metal=1.0, rough=0.36)
        self.engine = material("engine black", "1a1b1d", metal=0.45, rough=0.34)
        self.fins = material("engine fins", "8b8e92", metal=0.85, rough=0.42)
        self.black = material("black plastic", "1b1b1c", rough=0.45)
        self.tyre = material("tyre rubber", "111111", rough=0.78)
        self.rubber = material("grip rubber", "0e0e0e", rough=0.9)
        self.tape = material("seat grip tape", "333336", rough=0.95)
        self.hose = material("red silicone", "b81d16", rough=0.35, coat=0.4)
        self.ceramic = material("spark plug ceramic", "eeeae0", rough=0.25)
        self.lens = material("headlight lens", "dfe6ea", metal=0.25, rough=0.14, coat=1.0)
        self.dark = material("holes", "050505", rough=0.9)
        self.wood = textured("seat wood", wood_image(), tex_dir, rough=0.38, coat=0.5)
        self.heat = textured("heat tint steel", heat_image(), tex_dir, metal=1.0, rough=0.24)
        self.cowl = textured("cowl paint", cowl_image(), tex_dir, metal=0.2, rough=0.24, coat=1.0)


# ------------------------------------------------------------------ geometry

MODEL = None  # collection every part is linked into
WHEELS = {}  # node name -> (hub, parts that spin with it)


def link_mesh(name, me, sharp=38):
    me.shade_smooth()
    me.set_sharp_from_angle(angle=math.radians(sharp))
    ob = bpy.data.objects.new(name, me)
    MODEL.objects.link(ob)
    return ob


def mesh_object(name, verts, faces, mat, face_uvs=None, sharp=38):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(p) for p in verts], [], faces)
    me.materials.append(mat)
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


def tube(name, points, radius, mat, sides=16, smooth=0, uv=False):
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
    face_uvs = None
    if uv:  # u runs along the pipe
        run = [0.0]
        for a, b in zip(pts, pts[1:]):
            run.append(run[-1] + (b - a).length)
        face_uvs = [[(run[i] / run[-1], k / sides), (run[i] / run[-1], (k + 1) / sides),
                     (run[i + 1] / run[-1], (k + 1) / sides), (run[i + 1] / run[-1], k / sides)]
                    for i in range(len(pts) - 1) for k in range(sides)]
        face_uvs += [[(0.0, 0.5)] * sides, [(1.0, 0.5)] * sides]
    return mesh_object(name, verts, faces, mat, face_uvs, sharp=45)


def cyl(name, a, b, r, mat, r2=None, sides=24):
    return tube(name, [a, b], [r, r if r2 is None else r2], mat, sides)


def revolve(name, profile, centre, mat, seg=96, closed=True, sharp=38):
    """Spin a (radius, y) profile round the axle through centre."""
    m = len(profile)
    verts = []
    for i in range(seg):
        a = 2 * math.pi * i / seg
        verts += [(centre[0] + r * math.cos(a), centre[1] + y, centre[2] + r * math.sin(a)) for r, y in profile]
    faces = []
    for i in range(seg):
        k = (i + 1) % seg
        for j in range(m if closed else m - 1):
            jj = (j + 1) % m
            faces.append([i * m + j, k * m + j, k * m + jj, i * m + jj])
    return mesh_object(name, verts, faces, mat, sharp=sharp)


def drum(name, centre, radius, half, mat, bevel=0.004, seg=48):
    """A short cylinder along Y with rounded edges."""
    b = min(bevel, half * 0.9)
    return revolve(name, [(0.001, -half), (radius - b, -half), (radius - b * 0.3, -half + b * 0.3),
                          (radius, -half + b), (radius, half - b), (radius - b * 0.3, half - b * 0.3),
                          (radius - b, half), (0.001, half)], centre, mat, seg=seg, closed=False)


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


def beam(name, a, b, width, height, mat, bevel=0.006):
    """A box whose length runs from a to b."""
    a, b = Vector(a), Vector(b)
    d = b - a
    return box(name, (a + b) / 2, (d.length, width, height), mat, d.to_track_quat("X", "Z").to_euler(), bevel)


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


def prism(name, outline, y, thickness, mat, bevel=0.004):
    """A side-view (x, z) outline pushed out to a thickness along Y."""
    n = len(outline)
    verts = [(x, y + d, z) for d in (-thickness / 2, thickness / 2) for x, z in outline]
    faces = [list(range(n)), list(range(n, 2 * n))[::-1]]
    faces += [[i, i + n, (i + 1) % n + n, (i + 1) % n] for i in range(n)]
    ob = mesh_object(name, verts, faces, mat, sharp=35)
    if bevel:
        mod = ob.modifiers.new("bevel", "BEVEL")
        mod.width, mod.segments, mod.limit_method = bevel, 3, "ANGLE"
    return ob


# -------------------------------------------------------------------- wheels

def wheel(name, hub, radius, tyre_width, rim_width, flange, m):
    w, h = tyre_width / 2, rim_width / 2
    tyre = [(0.224, -w * 0.55), (0.234, -w * 0.86), (0.246, -w), (radius - 0.020, -w * 0.98),
            (radius - 0.009, -w * 0.8), (radius - 0.0025, -w * 0.46), (radius - 0.001, -w * 0.32),
            (radius - 0.0045, -w * 0.26), (radius - 0.0007, -w * 0.2), (radius, 0),
            (radius - 0.0007, w * 0.2), (radius - 0.0045, w * 0.26), (radius - 0.001, w * 0.32),
            (radius - 0.0025, w * 0.46), (radius - 0.009, w * 0.8), (radius - 0.020, w * 0.98),
            (0.246, w), (0.234, w * 0.86), (0.224, w * 0.55)]
    revolve(name + " tyre", tyre, hub, m.tyre, seg=144)
    revolve(name + " rim",
            [(0.228, -h), (0.233, -h + 0.002), (0.233, -h + 0.006), (0.224, -h + 0.007), (0.214, -h * 0.75),
             (0.208, -h * 0.35), (0.207, 0), (0.208, h * 0.35), (0.214, h * 0.75), (0.224, h - 0.007),
             (0.233, h - 0.006), (0.233, h - 0.002), (0.228, h), (0.222, h * 0.6), (0.222, -h * 0.6)],
            hub, m.gold, seg=144)
    revolve(name + " hub",
            [(0.001, -flange - 0.008), (0.018, -flange - 0.008), (0.022, -flange), (0.046, -flange),
             (0.046, -flange + 0.007), (0.022, -flange + 0.013), (0.022, flange - 0.013),
             (0.046, flange - 0.007), (0.046, flange), (0.022, flange), (0.018, flange + 0.008),
             (0.001, flange + 0.008)], hub, m.alu, seg=48, closed=False)
    for side in (1, -1):
        for i in range(18):
            a = 2 * math.pi * (i + (0.0 if side > 0 else 0.5)) / 18
            b = a + math.radians(52) * (1 if i % 2 else -1)  # crossed lacing
            start = hub + V(0.041 * math.cos(a), side * (flange - 0.004), 0.041 * math.sin(a))
            end = hub + V(0.209 * math.cos(b), side * 0.005, 0.209 * math.sin(b))
            cyl(name + " spoke", start, end, 0.0018, m.chrome, sides=6)
            cyl(name + " nipple", end, end + (start - end).normalized() * 0.015, 0.0036, m.gold, sides=6)
    cyl(name + " valve", hub + V(0, 0, -0.208), hub + V(0, 0, -0.176), 0.0042, m.black, sides=8)


def brake_disc(name, centre, outer, inner, m):
    """A wave-edged rotor on a six-arm carrier."""
    seg, verts, faces = 96, [], []
    for dy in (-0.002, 0.002):
        for r, ripple in ((outer, 0.0045), (inner, 0.0)):
            for i in range(seg):
                a = 2 * math.pi * i / seg
                radius = r + ripple * math.cos(10 * a)
                verts.append((centre.x + radius * math.cos(a), centre.y + dy, centre.z + radius * math.sin(a)))
    for i in range(seg):
        j = (i + 1) % seg
        faces.append([i, j, seg + j, seg + i])
        faces.append([2 * seg + i, 3 * seg + i, 3 * seg + j, 2 * seg + j])
        faces.append([i, 2 * seg + i, 2 * seg + j, j])
        faces.append([seg + i, seg + j, 3 * seg + j, 3 * seg + i])
    mesh_object(name, verts, faces, m.alu, sharp=30)
    for i in range(6):
        a = 2 * math.pi * i / 6
        d = V(math.cos(a), 0, math.sin(a))
        beam(name + " carrier", centre + d * 0.024, centre + d * (inner + 0.004), 0.006, 0.015, m.gold, 0.002)
        cyl(name + " bobbin", centre + d * inner + V(0, -0.0045, 0), centre + d * inner + V(0, 0.0045, 0),
            0.0065, m.gold, sides=10)
    middle = (outer + inner) / 2
    for i in range(18):
        a = 2 * math.pi * (i + 0.5) / 18
        p = centre + V(math.cos(a), 0, math.sin(a)) * (middle + (0.006 if i % 2 else -0.004))
        cyl(name + " hole", p + V(0, -0.0024, 0), p + V(0, 0.0024, 0), 0.0058, m.dark, sides=10)


# ----------------------------------------------------------------- front end

def fork(d, side=0.0, off=0.0):
    """A point d up the fork from the front axle, side out, off towards the frame."""
    return FRONT_HUB + AXIS * d + BACK * off + V(0, side, 0)


def handlebar(m, s):
    """One clip-on with its grip and lever; s is +1 for the left, -1 for the right."""
    cyl("clip-on collar", fork(0.458, s * 0.078), fork(0.492, s * 0.078), 0.025, m.black)
    p0 = fork(0.475, s * 0.085)
    p1 = p0 + V(-0.045, s * 0.065, -0.004)
    p2 = p0 + V(-0.085, s * 0.2, -0.02)
    tube("clip-on bar", [p0, p1, p2], 0.011, m.chrome, smooth=6)
    out = (p2 - p1).normalized()
    cyl("grip flange", p1 + out * 0.028, p1 + out * 0.036, 0.022, m.rubber)
    cyl("grip", p1 + out * 0.034, p2, 0.0165, m.rubber)
    cyl("bar end", p2, p2 + out * 0.016, 0.019, m.gold)
    perch = p1 + V(0.004, s * 0.008, 0)
    box("lever perch", perch, (0.032, 0.03, 0.03), m.black, bevel=0.006)
    tube("lever", [perch + V(0.014, 0, 0), perch + V(0.05, s * 0.022, -0.002), p2 + V(0.046, -s * 0.022, -0.002)],
         [0.0075, 0.006, 0.0055], m.alu, sides=10, smooth=6)
    ellipsoid("lever tip", p2 + V(0.046, -s * 0.022, -0.002), (0.0085, 0.0085, 0.0085), m.alu)
    if s < 0:
        box("master cylinder", perch + V(0.012, 0, 0.026), (0.042, 0.048, 0.022), m.black, bevel=0.006)
        cyl("fluid cap", perch + V(0.012, 0, 0.036), perch + V(0.012, 0, 0.046), 0.019, m.gold)
        cyl("throttle housing", p1 + out * 0.012, p1 + out * 0.03, 0.022, m.black)


def cowl(m):
    """A small number-plate fairing with a round lamp."""
    rows, cols = 12, 18

    def point(u, t):
        half = 0.084 - 0.03 * t - 0.012 * (1 - min(1.0, t / 0.18)) ** 2
        x = 0.59 - 0.1 * t - 0.042 * u * u + 0.01 * math.sin(math.pi * t)
        return V(x, u * half, 0.635 + 0.17 * t - 0.012 * u * u * t)

    verts, faces, uvs = [], [], []
    for i in range(rows + 1):
        verts += [point(2 * j / cols - 1, i / rows) for j in range(cols + 1)]
    for i in range(rows):
        for j in range(cols):
            a = i * (cols + 1) + j
            faces.append([a, a + 1, a + cols + 2, a + cols + 1])
            uvs.append([(j / cols, i / rows), ((j + 1) / cols, i / rows),
                        ((j + 1) / cols, (i + 1) / rows), (j / cols, (i + 1) / rows)])
    ob = mesh_object("cowl", verts, faces, m.cowl, uvs, sharp=60)
    mod = ob.modifiers.new("thickness", "SOLIDIFY")
    mod.thickness, mod.offset = 0.005, 0.0

    lamp = point(0, 0.42)
    aim = V(1, 0, 0.1).normalized()
    cyl("lamp shell", lamp - aim * 0.006, lamp + aim * 0.02, 0.031, m.chrome, sides=32)
    ellipsoid("lamp lens", lamp + aim * 0.02, (0.009, 0.027, 0.027), m.lens)
    for s in (1, -1):
        tube("cowl stay", [fork(0.38, s * 0.05, 0.0), point(s * 0.55, 0.14) - V(0.006, 0, 0)], 0.0055, m.black,
             sides=8)


def front_end(m):
    hub = FRONT_HUB
    before = set(MODEL.objects)
    wheel("front", hub, 0.275, 0.046, 0.034, 0.038, m)
    brake_disc("front disc", hub + V(0, 0.047, 0), 0.108, 0.072, m)
    WHEELS["front_wheel"] = (hub, [o for o in MODEL.objects if o not in before])

    cyl("front axle", hub + V(0, -0.1, 0), hub + V(0, 0.1, 0), 0.009, m.chrome)
    for s in (1, -1):
        cyl("axle nut", hub + V(0, s * 0.098, 0), hub + V(0, s * 0.114, 0), 0.016, m.gold, sides=6)
        side = s * 0.078
        cyl("axle boss", fork(-0.032, side), fork(0.034, side), 0.027, m.gold)
        cyl("fork leg", fork(0.0, side), fork(0.25, side), 0.022, m.gold)
        cyl("dust seal", fork(0.25, side), fork(0.268, side), 0.025, m.black)
        cyl("stanchion", fork(0.26, side), fork(0.545, side), 0.0165, m.chrome)
        cyl("fork cap", fork(0.545, side), fork(0.56, side), 0.019, m.red, sides=8)
        cyl("top collar", fork(0.501, side), fork(0.529, side), 0.025, m.gold)
        cyl("bottom collar", fork(0.36, side), fork(0.39, side), 0.025, m.gold)
        handlebar(m, s)
    for d in (0.515, 0.375):
        box("triple clamp", fork(d, 0, 0.016), (0.072, 0.17, 0.022), m.gold, (0, -RAKE, 0), 0.008)
    cyl("steering stem", fork(0.36, 0, 0.036), fork(0.538, 0, 0.036), 0.012, m.chrome)
    cyl("stem nut", fork(0.526, 0, 0.036), fork(0.548, 0, 0.036), 0.019, m.chrome, sides=6)

    caliper = hub + V(-0.084, 0.049, 0.04)
    box("caliper", caliper, (0.046, 0.036, 0.074), m.red, (0, math.radians(-64), 0), 0.012)
    for d in (-0.022, 0.022):
        p = caliper + V(0.42 * d, 0, 0.9 * d)
        cyl("caliper bolt", p + V(0, 0.014, 0), p + V(0, 0.024, 0), 0.006, m.chrome, sides=8)
    beam("caliper bracket", caliper + V(0, 0.016, 0), fork(0.075, 0.072), 0.008, 0.026, m.alu, 0.003)

    lever = fork(0.475, -0.085) + V(-0.04, -0.07, 0.02)
    tube("brake hose", [lever, V(0.51, -0.045, 0.69), V(0.56, 0.02, 0.6), V(0.585, 0.102, 0.51),
                        V(0.625, 0.104, 0.39), caliper + V(-0.004, 0.02, 0.028)], 0.0048, m.black, sides=8, smooth=8)
    cowl(m)


# --------------------------------------------------------------------- frame

def seat_top(x):
    return 0.58 + 0.07 * max(0.0, (0.03 - x) / 0.73) ** 1.6


def frame(m):
    def pipe(name, points, radius=0.012, smooth=0, mat=None):
        tube(name, points, radius, mat or m.frame, sides=14, smooth=smooth)

    cyl("head tube", fork(0.392, 0, 0.036), fork(0.498, 0, 0.036), 0.031, m.frame, sides=32)
    for d in (0.39, 0.49):
        cyl("head race", fork(d, 0, 0.036), fork(d + 0.012, 0, 0.036), 0.035, m.chrome, sides=32)

    for s in (1, -1):
        pipe("spar", [V(0.454, s * 0.022, 0.692), V(0.36, s * 0.04, 0.655), V(0.17, s * 0.05, 0.575),
                      V(-0.02, s * 0.055, 0.495), V(-0.098, s * 0.062, 0.425), V(-0.126, s * 0.064, 0.335),
                      V(-0.145, s * 0.06, 0.26)], 0.019, smooth=8)
        low = [V(0.486, s * 0.02, 0.628), V(0.4, s * 0.06, 0.56), V(0.3, s * 0.075, 0.472),
               V(0.2, s * 0.082, 0.408), V(0.12, s * 0.08, 0.375)]
        pipe("lower spar", low, 0.0135, smooth=8)
        for a, b in ((V(0.4, s * 0.058, 0.56), V(0.36, s * 0.04, 0.655)),
                     (V(0.4, s * 0.058, 0.56), V(0.17, s * 0.05, 0.575)),
                     (V(0.3, s * 0.075, 0.472), V(0.17, s * 0.05, 0.575)),
                     (V(0.17, s * 0.05, 0.575), V(0.12, s * 0.08, 0.375)),
                     (V(0.12, s * 0.08, 0.375), V(-0.02, s * 0.055, 0.495)),
                     (V(0.12, s * 0.08, 0.375), V(-0.122, s * 0.064, 0.33))):
            pipe("trellis", [a, b])
        prism("head gusset", [(0.452, 0.69), (0.375, 0.656), (0.41, 0.585), (0.478, 0.625)], s * 0.024, 0.007,
              m.frame, 0.0025)
        beam("front engine mount", V(0.122, s * 0.078, 0.375), V(0.13, s * 0.068, 0.335), 0.012, 0.036, m.alu)
        beam("rear engine mount", V(-0.142, s * 0.056, 0.262), V(-0.095, s * 0.042, 0.248), 0.012, 0.032, m.alu)

        # seat rails and their struts
        rail = [V(x, s * 0.045, seat_top(x) - 0.033) for x in (0.0, -0.16, -0.32, -0.48, -0.6, -0.672)]
        pipe("seat rail", rail, 0.01, smooth=6)
        pipe("front strut", [V(-0.02, s * 0.052, 0.5), V(-0.03, s * 0.046, seat_top(-0.03) - 0.033)])
        pipe("subframe", [V(-0.11, s * 0.062, 0.405), V(-0.52, s * 0.045, seat_top(-0.52) - 0.034)])
        pipe("mid strut", [V(-0.3, s * 0.053, 0.495), V(-0.29, s * 0.045, seat_top(-0.29) - 0.034)], 0.008)
        pipe("shock brace", [V(-0.02, s * 0.054, 0.495), V(-0.085, s * 0.046, 0.53)], 0.01)

        # rearsets
        pipe("peg hanger", [V(-0.126, s * 0.062, 0.3), V(-0.14, s * 0.1, 0.265)], 0.011, mat=m.alu)
        cyl("peg", V(-0.14, s * 0.096, 0.265), V(-0.14, s * 0.176, 0.265), 0.012, m.chrome, sides=10)
        cyl("peg rubber", V(-0.14, s * 0.112, 0.265), V(-0.14, s * 0.17, 0.265), 0.0155, m.rubber, sides=10)

    for x, y, z, r in ((0.36, 0.042, 0.655, 0.012), (0.17, 0.05, 0.575, 0.012), (-0.02, 0.058, 0.495, 0.014),
                       (-0.085, 0.052, 0.53, 0.011), (-0.145, 0.06, 0.262, 0.013),
                       (-0.672, 0.048, seat_top(-0.672) - 0.033, 0.01)):
        cyl("cross member", V(x, -y, z), V(x, y, z), r, m.frame)

    tube("gear lever", [V(-0.075, 0.075, 0.285), V(-0.055, 0.125, 0.278), V(0.035, 0.14, 0.248)], 0.007, m.alu,
         sides=10)
    cyl("gear toe", V(0.035, 0.132, 0.248), V(0.035, 0.172, 0.248), 0.01, m.rubber, sides=10)
    tube("brake pedal", [V(-0.14, -0.115, 0.265), V(-0.1, -0.135, 0.252), V(-0.04, -0.142, 0.246)], 0.007, m.alu,
         sides=10)
    box("brake pad", V(-0.032, -0.146, 0.246), (0.032, 0.026, 0.012), m.gold, bevel=0.004)

    # a small fuel cell strapped on top of the spars
    a, b = V(0.262, 0, 0.672), V(0.105, 0, 0.606)
    axis = (b - a).normalized()
    cyl("fuel cell", a, b, 0.037, m.red, sides=36)
    for p, d in ((a, -1), (b, 1)):
        cyl("fuel cell end", p, p + axis * d * 0.012, 0.031, m.chrome, sides=36)
    for t in (0.22, 0.78):
        p = a.lerp(b, t)
        cyl("fuel strap", p - axis * 0.007, p + axis * 0.007, 0.0395, m.black, sides=36)
        cyl("strap foot", p, p + V(-0.018, 0, -0.042), 0.008, m.black, sides=10)
    cap = a.lerp(b, 0.3) + V(-0.014, 0, 0.034)
    cyl("filler", cap, cap + V(-0.008, 0, 0.02), 0.015, m.chrome)

    box("ignition box", V(-0.33, 0, 0.549), (0.11, 0.07, 0.04), m.black, bevel=0.01)
    cyl("swingarm pivot", V(-0.125, -0.095, 0.34), V(-0.125, 0.095, 0.34), 0.015, m.chrome)
    for s in (1, -1):
        cyl("pivot nut", V(-0.125, s * 0.092, 0.34), V(-0.125, s * 0.108, 0.34), 0.022, m.gold, sides=6)


def seat(m):
    def plank(name, x0, x1, half, thick, lift, mat, y=0.0, uv=False, n=44):
        verts, faces, k = [], [], 24
        for i in range(n + 1):
            x = x0 + (x1 - x0) * i / n
            end = min(abs(x - x0), abs(x - x1))
            round_ = math.sqrt(max(0.0, 1 - max(0.0, 1 - end / 0.03) ** 2))
            w = half(x) * (0.45 + 0.55 * round_)
            t = thick * (0.5 + 0.5 * round_)
            for j in range(k):
                a = 2 * math.pi * j / k
                c, s = math.cos(a), math.sin(a)
                verts.append(V(x, y + w * math.copysign(abs(c) ** 0.35, c),
                               seat_top(x) + lift - thick / 2 + t / 2 * math.copysign(abs(s) ** 0.5, s)))
        for i in range(n):
            for j in range(k):
                a, b = i * k + j, i * k + (j + 1) % k
                faces.append([a, b, b + k, a + k])
        faces.append(list(range(k))[::-1])
        faces.append(list(range(n * k, n * k + k)))
        uvs = None
        if uv:
            uvs = [[((0.03 - verts[i].x) / 0.73, verts[i].y / 0.16 + 0.5) for i in f] for f in faces]
        mesh_object(name, verts, faces, mat, uvs, sharp=45)

    plank("seat plank", 0.035, -0.7, lambda x: 0.066 if x > -0.36 else 0.066 - 0.03 * (-0.36 - x),
          0.022, 0.0, m.wood, uv=True)
    plank("seat pad", -0.43, -0.685, lambda x: 0.052, 0.022, 0.019, m.black)
    for s in (1, -1):
        plank("grip tape", -0.06, -0.37, lambda x: 0.011, 0.004, 0.0025, m.tape, y=s * 0.028, n=20)
        for x in (-0.02, -0.4):
            cyl("seat screw", V(x, s * 0.045, seat_top(x) - 0.004), V(x, s * 0.045, seat_top(x) + 0.0025), 0.006,
                m.chrome, sides=10)


# -------------------------------------------------------------------- engine

def engine(m):
    prism("crankcase", [(-0.055, 0.245), (-0.06, 0.33), (-0.02, 0.375), (0.07, 0.388), (0.14, 0.37),
                        (0.178, 0.31), (0.165, 0.245), (0.11, 0.2), (0.02, 0.192), (-0.035, 0.21)],
          0.0, 0.14, m.engine, 0.022)
    prism("gearbox", [(-0.135, 0.275), (-0.115, 0.345), (-0.06, 0.362), (0.0, 0.33), (0.0, 0.23),
                      (-0.07, 0.215), (-0.12, 0.232)], 0.0, 0.09, m.engine, 0.016)

    drum("clutch cover", V(0.03, -0.086, 0.29), 0.092, 0.019, m.gold, 0.012, 64)
    drum("clutch dome", V(0.03, -0.108, 0.29), 0.05, 0.008, m.engine, 0.006)
    drum("clutch badge", V(0.03, -0.117, 0.29), 0.02, 0.003, m.red, 0.002)
    for i in range(8):
        a = 2 * math.pi * (i + 0.5) / 8
        p = V(0.03 + 0.078 * math.cos(a), -0.104, 0.29 + 0.078 * math.sin(a))
        cyl("case bolt", p, p + V(0, -0.009, 0), 0.0062, m.chrome, sides=8)
    drum("magneto cover", V(0.062, 0.085, 0.29), 0.07, 0.017, m.gold, 0.012, 56)
    drum("magneto cap", V(0.062, 0.104, 0.29), 0.026, 0.005, m.engine, 0.004)
    for i in range(5):
        a = 2 * math.pi * (i + 0.2) / 5
        p = V(0.062 + 0.056 * math.cos(a), 0.1, 0.29 + 0.056 * math.sin(a))
        cyl("case bolt", p, p + V(0, 0.008, 0), 0.0058, m.chrome, sides=8)
    cyl("drain bolt", V(0.06, 0, 0.196), V(0.06, 0, 0.18), 0.012, m.chrome, sides=6)

    lean = math.radians(50)  # cylinder tipped towards the front wheel
    up = V(math.sin(lean), 0, math.cos(lean))
    across = V(math.cos(lean), 0, -math.sin(lean))
    base = V(0.07, 0, 0.35)
    turn = (0, lean, 0)
    box("barrel", base + up * 0.085, (0.094, 0.094, 0.13), m.engine, turn, 0.014)
    for i in range(8):
        d = 0.036 + i * 0.0138
        box("cooling fin", base + up * d, (0.132 - 0.002 * abs(i - 4), 0.126, 0.0056), m.fins, turn, 0.0022)
    box("cylinder head", base + up * 0.17, (0.128, 0.118, 0.048), m.engine, turn, 0.014)
    box("rocker cover", base + up * 0.205, (0.092, 0.098, 0.03), m.red, turn, 0.012)
    for dx in (-0.028, 0.028):
        for dy in (-0.032, 0.032):
            p = base + up * 0.219 + across * dx + V(0, dy, 0)
            cyl("cover bolt", p, p + up * 0.008, 0.006, m.chrome, sides=8)

    plug = base + up * 0.17
    cyl("plug hex", plug + V(0, 0.056, 0), plug + V(0, 0.07, 0), 0.012, m.chrome, sides=6)
    cyl("plug ceramic", plug + V(0, 0.07, 0), plug + V(0, 0.09, 0), 0.0075, m.ceramic, sides=12)
    cyl("plug cap", plug + V(0, 0.088, 0), plug + V(0, 0.114, 0), 0.012, m.red, sides=12)
    tube("plug wire", [plug + V(0, 0.11, 0), V(0.14, 0.108, 0.5), V(0.02, 0.085, 0.47), V(-0.14, 0.04, 0.47),
                       V(-0.3, 0.02, 0.535)], 0.005, m.black, sides=8, smooth=8)

    carb = V(0.078, -0.088, 0.484)
    port = base + up * 0.17 - across * 0.062 + V(0, -0.022, 0)
    tube("intake", [port, V(0.135, -0.07, 0.502), carb], 0.022, m.alu, smooth=8)
    box("carburettor", carb, (0.058, 0.052, 0.06), m.alu, (0, math.radians(-12), 0), 0.012)
    drum_at = carb + V(0, -0.03, 0.004)
    drum("slide cap", drum_at, 0.022, 0.008, m.chrome, 0.004, 32)
    cyl("float bowl", carb + V(0, 0, -0.026), carb + V(0, 0, -0.058), 0.027, m.alu)
    cyl("choke knob", carb + V(0, 0, 0.03), carb + V(0, 0, 0.046), 0.009, m.gold, sides=10)
    aim = V(-0.9, -0.34, 0.12).normalized()
    mouth = carb + aim * 0.098
    tube("velocity stack", [carb + aim * 0.024, carb + aim * 0.062, carb + aim * 0.082, mouth],
         [0.021, 0.022, 0.027, 0.037], m.red, sides=32)
    cyl("stack mouth", mouth, mouth + aim * 0.0015, 0.03, m.dark, sides=32)

    # radiator and hoses
    tilt = (0, -0.2, 0)
    core = V(0.372, 0, 0.466)
    box("radiator", core, (0.022, 0.122, 0.096), m.engine, tilt, 0.005)
    face = V(math.cos(0.2), 0, math.sin(0.2))
    rise = V(-math.sin(0.2), 0, math.cos(0.2))
    for i in range(11):
        box("radiator fin", core + face * 0.012 + rise * (-0.038 + i * 0.0076), (0.002, 0.108, 0.0026), m.fins,
            tilt, 0)
    for d in (-0.052, 0.052):
        box("radiator tank", core + rise * d, (0.028, 0.13, 0.014), m.alu, tilt, 0.004)
    cyl("radiator cap", core + rise * 0.058 + V(0, 0.04, 0), core + rise * 0.074 + V(0, 0.04, 0), 0.012, m.chrome)
    tube("lower hose", [core + rise * -0.052 + V(0, 0.045, 0), V(0.345, 0.092, 0.37), V(0.24, 0.1, 0.33),
                        V(0.14, 0.068, 0.31)], 0.012, m.hose, smooth=8)
    tube("upper hose", [core + rise * 0.052 + V(0, -0.038, 0), V(0.325, -0.045, 0.545), V(0.27, -0.04, 0.53),
                        V(0.235, -0.032, 0.49)], 0.012, m.hose, smooth=8)
    for p in (V(0.14, 0.074, 0.31), V(0.24, -0.033, 0.497)):
        ellipsoid("hose clamp", p, (0.016, 0.016, 0.016), m.chrome)

    tube("throttle cable", [fork(0.475, -0.085) + V(-0.04, -0.075, -0.01), V(0.42, -0.11, 0.73),
                            V(0.24, -0.1, 0.66), V(0.11, -0.095, 0.56), carb + V(0.0, 0, 0.044)],
         0.0032, m.black, sides=8, smooth=8)
    tube("clutch cable", [fork(0.475, 0.085) + V(-0.03, 0.07, -0.01), V(0.48, 0.07, 0.66), V(0.4, 0.09, 0.55),
                          V(0.22, 0.115, 0.43), V(0.09, 0.105, 0.36)], 0.0032, m.black, sides=8, smooth=8)
    tube("fuel line", [V(0.108, -0.01, 0.586), V(0.1, -0.075, 0.55), carb + V(0.02, -0.01, 0.03)], 0.0055,
         m.hose, sides=8, smooth=8)
    exhaust(m)


def exhaust(m):
    path = [V(0.238, -0.028, 0.41), V(0.3, -0.05, 0.35), V(0.3, -0.078, 0.25), V(0.225, -0.108, 0.175),
            V(0.08, -0.128, 0.154), V(-0.12, -0.138, 0.158), V(-0.3, -0.142, 0.196), V(-0.46, -0.142, 0.288),
            V(-0.585, -0.142, 0.362), V(-0.69, -0.142, 0.423), V(-0.86, -0.142, 0.522)]
    radii = [0.022, 0.022, 0.022, 0.023, 0.023, 0.023, 0.024, 0.024, 0.026, 0.037, 0.054]
    tube("exhaust", path, radii, m.heat, sides=28, smooth=10, uv=True)
    cyl("exhaust flange", V(0.228, -0.025, 0.42), V(0.252, -0.033, 0.396), 0.031, m.gold)
    end = path[-1]
    out = (path[-1] - path[-2]).normalized()
    cyl("muffler lip", end - out * 0.008, end + out * 0.008, 0.058, m.gold, sides=36)
    cyl("muffler mouth", end + out * 0.008, end + out * 0.0095, 0.047, m.dark, sides=36)
    for p in (path[4], path[6]):
        cyl("pipe clamp", p - V(0.008, 0, 0), p + V(0.008, 0, 0), 0.026, m.chrome)
    tube("muffler hanger", [V(-0.675, -0.115, 0.43), V(-0.6, -0.085, 0.52), V(-0.53, -0.046, 0.575)], 0.008,
         m.alu, sides=10)


# ------------------------------------------------------------------ rear end

def rear_end(m):
    hub = REAR_HUB
    before = set(MODEL.objects)
    wheel("rear", hub, 0.285, 0.062, 0.046, 0.046, m)
    brake_disc("rear disc", hub + V(0, -0.058, 0), 0.084, 0.056, m)
    spinning = [o for o in MODEL.objects if o not in before]
    WHEELS["rear_wheel"] = (hub, spinning + sprocket_and_chain(m))

    cyl("rear axle", hub + V(0, -0.1, 0), hub + V(0, 0.1, 0), 0.01, m.chrome)
    for s in (1, -1):
        beam("swingarm", V(-0.115, s * 0.078, 0.34), V(hub.x - 0.035, s * 0.078, hub.z), 0.022, 0.044, m.alu, 0.007)
        box("axle block", V(hub.x, s * 0.08, hub.z), (0.072, 0.026, 0.052), m.gold, bevel=0.008)
        cyl("axle nut", hub + V(0, s * 0.092, 0), hub + V(0, s * 0.112, 0), 0.017, m.red, sides=6)
        tube("swingarm truss", [V(-0.15, s * 0.078, 0.322), V(-0.33, s * 0.078, 0.238), V(-0.595, s * 0.078, 0.27)],
             0.011, m.chrome, sides=12)
        cyl("truss post", V(-0.33, s * 0.078, 0.238), V(-0.33, s * 0.078, 0.325), 0.009, m.chrome, sides=10)
    cyl("swingarm brace", V(-0.24, -0.075, 0.329), V(-0.24, 0.075, 0.329), 0.017, m.alu)

    low, high = V(-0.238, 0, 0.348), V(-0.085, 0, 0.53)

    def at(t):
        return high.lerp(low, t)

    cyl("shock rod", at(0.0), at(0.98), 0.0095, m.chrome)
    cyl("shock body", at(0.04), at(0.5), 0.02, m.gold)
    spring("shock spring", at(0.14), at(0.84), 0.029, 0.006, 8, m.red)
    for t in (0.11, 0.84):
        cyl("spring seat", at(t), at(t + 0.035), 0.035, m.engine)
    for p in (low, high):
        cyl("shock eye", p + V(0, -0.022, 0), p + V(0, 0.022, 0), 0.015, m.chrome)
    for s in (1, -1):
        beam("shock clevis", low + V(0, s * 0.018, 0), V(-0.24, s * 0.018, 0.329), 0.008, 0.024, m.alu, 0.002)

    caliper = hub + V(0.024, -0.058, 0.076)
    box("rear caliper", caliper, (0.062, 0.03, 0.038), m.red, (0, math.radians(18), 0), 0.01)
    beam("rear caliper bracket", caliper + V(0.02, -0.012, -0.004), V(-0.55, -0.072, 0.305), 0.008, 0.022, m.alu,
         0.002)


def sprocket_and_chain(m):
    hub, y = REAR_HUB, 0.056
    before = set(MODEL.objects)
    teeth, outline = 42, []
    for i in range(teeth * 4):
        a = 2 * math.pi * i / (teeth * 4)
        r = 0.092 if i % 4 in (1, 2) else 0.085
        outline.append((hub.x + r * math.cos(a), hub.z + r * math.sin(a)))
    prism("rear sprocket", outline, y, 0.005, m.gold, 0)
    for i in range(6):
        a = 2 * math.pi * (i + 0.5) / 6
        p = V(hub.x + 0.06 * math.cos(a), y, hub.z + 0.06 * math.sin(a))
        cyl("sprocket window", p - V(0, 0.0032, 0), p + V(0, 0.0032, 0), 0.015, m.dark, sides=16)
        b = 2 * math.pi * i / 6
        q = V(hub.x + 0.034 * math.cos(b), y, hub.z + 0.034 * math.sin(b))
        cyl("sprocket bolt", q - V(0, 0.005, 0), q + V(0, 0.006, 0), 0.0055, m.chrome, sides=6)
    sprocket = [o for o in MODEL.objects if o not in before]

    front = V(-0.09, y, 0.305)
    r0, r1 = 0.03, 0.089
    cyl("front sprocket", front - V(0, 0.004, 0), front + V(0, 0.004, 0), r0 - 0.003, m.alu)
    cyl("countershaft", front - V(0, 0.02, 0), front + V(0, 0.01, 0), 0.009, m.chrome, sides=8)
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

    path = [at(hub, r1, top + (bottom - top) * i / 24) for i in range(25)]
    path += [at(front, r0, bottom + (top + 2 * math.pi - bottom) * i / 24) for i in range(25)]
    path.append(path[0])
    travelled, wanted, count = 0.0, 0.0, 0
    for a, b in zip(path, path[1:]):
        length = (b - a).length
        while wanted <= travelled + length and length > 0:
            p = a.lerp(b, (wanted - travelled) / length)
            direction = (b - a).normalized()
            angle = math.atan2(direction.z, direction.x)
            wide = 0.012 if count % 2 else 0.0085
            box("chain link", p, (0.0112, wide, 0.0085), m.alu if count % 2 else m.gold, (0, -angle, 0), 0.002)
            wanted += 0.0127
            count += 1
        travelled += length
    return sprocket


# -------------------------------------------------------------------- studio

VIEWS = {  # camera position, target, focal length (mm)
    "quarter": ((2.75, -3.8, 1.6), (0.0, 0.0, 0.42), 90),
    "side": ((0.0, -5.2, 0.9), (0.0, 0.0, 0.43), 88),
    "left": ((0.0, 5.2, 0.9), (0.0, 0.0, 0.43), 88),
    "front": ((6.6, -0.001, 1.15), (0.0, 0.0, 0.44), 165),
    "rear": ((-3.0, 3.6, 1.7), (0.0, 0.0, 0.42), 90),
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


def backdrop(size):
    stops = [(0.0, (232, 233, 236)), (0.45, (214, 215, 219)), (0.62, (190, 190, 194)), (1.0, (168, 168, 171))]
    column = Image.new("RGBA", (1, size))
    for row in range(size):
        t = row / (size - 1)
        (a, ca), (b, cb) = next((p, q) for p, q in zip(stops, stops[1:]) if t <= q[0])
        k = (t - a) / (b - a)
        column.putpixel((0, row), tuple(round(x * (1 - k) + y * k) for x, y in zip(ca, cb)) + (255,))
    return column.resize((size, size))


def render(scene, folder, views, size, samples):
    os.makedirs(folder, exist_ok=True)
    scene.render.resolution_x = scene.render.resolution_y = size
    scene.cycles.samples = samples
    for name in views:
        position, target, scene.camera.data.lens = VIEWS[name]
        aim_at(scene.camera, position, target)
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
    MODEL = bpy.data.collections.new("Thai drag bike")
    scene.collection.children.link(MODEL)
    with tempfile.TemporaryDirectory() as tex_dir:
        m = Materials(tex_dir)
    front_end(m)
    frame(m)
    seat(m)
    engine(m)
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
    root = bpy.data.objects.new("Thai_Drag", None)
    MODEL.objects.link(root)
    for ob in merged:
        ob.parent = root
    scene.name = "roll"  # becomes the glTF animation name
    scene.render.fps = frames
    scene.frame_start, scene.frame_end = 0, frames
    for ob in merged[1:]:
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
    bpy.ops.export_scene.gltf(filepath=os.path.join(folder, "thai-drag.glb"), export_format="GLB",
                              use_selection=True, export_apply=True, export_animation_mode="SCENE",
                              export_anim_scene_split_object=False)
    bpy.context.preferences.filepaths.save_version = 0  # no .blend1 backups
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(folder, "thai-drag.blend"), compress=True)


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
