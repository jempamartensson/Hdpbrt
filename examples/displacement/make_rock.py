"""Displacement x motion blur showcase: a procedurally displaced rock.

A low-poly rock cage (a jittered, squashed icosphere, Catmull-Clark) gets its
detail from a MaterialX displacement graph: fractal noise for the overall
lumpiness plus Worley noise for chipped facets, on the object-space position
(the same noise as Karma's). A low sun grazes the surface so the silhouette
and self-shadowing show.

Two rocks: left still, right tumbling and sliding over the shutter (motion
blur). The stage has two Render Settings prims that differ only in
pbrt:displacement: /Render/off (the bare subdivided cage) and /Render/on.

  hython examples/displacement/make_rock.py     (writes rock.usda)
"""
import math
import os
import random

from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade

here = os.path.dirname(os.path.abspath(__file__))
F, V3, I = Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Vector3f, Sdf.ValueTypeNames.Int

st = Usd.Stage.CreateNew(os.path.join(here, 'rock.usda'))
UsdGeom.SetStageUpAxis(st, 'Y')
UsdGeom.SetStageMetersPerUnit(st, 1.0)
st.SetTimeCodesPerSecond(24)
st.SetStartTimeCode(0)
st.SetEndTimeCode(0)
st.SetDefaultPrim(UsdGeom.Xform.Define(st, '/World').GetPrim())


def icosphere(level):
    t = (1 + 5 ** 0.5) / 2
    v = [(-1, t, 0), (1, t, 0), (-1, -t, 0), (1, -t, 0), (0, -1, t), (0, 1, t),
         (0, -1, -t), (0, 1, -t), (t, 0, -1), (t, 0, 1), (-t, 0, -1), (-t, 0, 1)]
    v = [Gf.Vec3d(*p).GetNormalized() for p in v]
    f = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4),
         (11, 10, 2), (10, 7, 6), (7, 1, 8), (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8),
         (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1)]
    for _ in range(level):
        mid, nf = {}, []

        def m(a, b):
            k = (min(a, b), max(a, b))
            if k not in mid:
                mid[k] = len(v)
                v.append(((v[a] + v[b]) / 2).GetNormalized())
            return mid[k]
        for a, b, c in f:
            ab, bc, ca = m(a, b), m(b, c), m(c, a)
            nf += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
        f = nf
    return v, f


def rock_mesh(path, seed):
    """A rock cage: a level-1 icosphere (80 faces), squashed and jittered."""
    rnd = random.Random(seed)
    v, f = icosphere(1)
    pts = []
    for p in v:
        s = 1 + rnd.uniform(-0.18, 0.18)
        pts.append(Gf.Vec3f(p[0] * 0.30 * s, p[1] * 0.19 * s, p[2] * 0.24 * s))
    # Flatten the underside a little: rocks rest on a face.
    pts = [Gf.Vec3f(p[0], max(p[1], -0.13), p[2]) for p in pts]
    m = UsdGeom.Mesh.Define(st, path)
    m.GetPointsAttr().Set(pts)
    m.GetFaceVertexCountsAttr().Set([3] * len(f))
    m.GetFaceVertexIndicesAttr().Set([i for t in f for i in t])
    m.GetSubdivisionSchemeAttr().Set('catmullClark')
    # Displacement needs uvs (any: this graph reads position, not uv).
    st_ = [Gf.Vec2f(0.5 + math.atan2(p[2], p[0]) / (2 * math.pi), 0.5 + p[1]) for p in pts]
    UsdGeom.PrimvarsAPI(m).CreatePrimvar('st', Sdf.ValueTypeNames.TexCoord2fArray,
                                         UsdGeom.Tokens.vertex).Set(st_)
    return m


class Graph:
    def __init__(self, path):
        self.path, self.n = path, 0
        self.mat = UsdShade.Material.Define(st, path)

    def add(self, nid, out_type, **inputs):
        self.n += 1
        s = UsdShade.Shader.Define(st, '%s/n%d' % (self.path, self.n))
        s.CreateIdAttr(nid)
        for k, (t, v) in inputs.items():
            i = s.CreateInput(k, t)
            if isinstance(v, UsdShade.Shader):
                i.ConnectToSource(v.GetOutput('out'))
            else:
                i.Set(v)
        s.CreateOutput('out', out_type)
        return s


g = Graph('/World/mtl/rock')
surf = g.add('ND_open_pbr_surface_surfaceshader', Sdf.ValueTypeNames.Token,
             base_color=(Sdf.ValueTypeNames.Color3f, Gf.Vec3f(0.3, 0.3, 0.29)),
             specular_roughness=(F, 0.6))
g.mat.CreateSurfaceOutput('mtlx').ConnectToSource(surf.GetOutput('out'))
pos = g.add('ND_position_vector3', V3)                 # object space
p1 = g.add('ND_multiply_vector3FA', V3, in1=(V3, pos), in2=(F, 7.0))
lumps = g.add('ND_fractal3d_float', F, position=(V3, p1), octaves=(I, 6),
              lacunarity=(F, 2.1), diminish=(F, 0.55))
p2 = g.add('ND_multiply_vector3FA', V3, in1=(V3, pos), in2=(F, 14.0))
cells = g.add('ND_worleynoise3d_float', F, position=(V3, p2), jitter=(F, 1.0))
cells_n = g.add('ND_multiply_float', F, in1=(F, cells), in2=(F, -0.6))   # chipped hollows
d = g.add('ND_add_float', F, in1=(F, lumps), in2=(F, cells_n))
disp = g.add('ND_displacement_float', Sdf.ValueTypeNames.Token,
             displacement=(F, d), scale=(F, 0.035))
g.mat.CreateDisplacementOutput('mtlx').ConnectToSource(disp.GetOutput('out'))

# Still rock (left) and tumbling rock (right): the same cage, the same graph.
for name, x, seed in [('still', -0.4, 7), ('moving', 0.36, 7)]:
    xf = UsdGeom.Xform.Define(st, '/World/' + name)
    t = xf.AddTranslateOp()
    r = xf.AddRotateXYZOp()
    rock = rock_mesh('/World/%s/rock' % name, seed)
    UsdShade.MaterialBindingAPI.Apply(rock.GetPrim()).Bind(g.mat)
    if name == 'still':
        t.Set(Gf.Vec3d(x, 0.13, 0))
        r.Set(Gf.Vec3f(0, 20, 0))
    else:
        # Tumbling: over one frame (the shutter) it rolls 10 degrees and
        # slides 8 cm, with time samples a frame either side for smooth arcs.
        for f in (-1, 0, 1, 2):
            t.Set(Gf.Vec3d(x + 0.08 * f, 0.15 + 0.01 * f, 0), f)
            r.Set(Gf.Vec3f(10 + 4 * f, 20 + 4 * f, -10 * f), f)

ground = UsdGeom.Mesh.Define(st, '/World/ground')
ground.GetPointsAttr().Set([(-4, 0, -4), (4, 0, -4), (4, 0, 4), (-4, 0, 4)])
ground.GetFaceVertexCountsAttr().Set([4])
ground.GetFaceVertexIndicesAttr().Set([0, 3, 2, 1])
ground.GetSubdivisionSchemeAttr().Set('none')
gm = UsdShade.Material.Define(st, '/World/mtl/ground')
gs = UsdShade.Shader.Define(st, '/World/mtl/ground/open_pbr')
gs.CreateIdAttr('ND_open_pbr_surface_surfaceshader')
gs.CreateInput('base_color', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0.36, 0.35, 0.32))
gs.CreateInput('specular_weight', F).Set(0.0)
gs.CreateOutput('out', Sdf.ValueTypeNames.Token)
gm.CreateSurfaceOutput('mtlx').ConnectToSource(gs.ConnectableAPI(), 'out')
UsdShade.MaterialBindingAPI.Apply(ground.GetPrim()).Bind(gm)

# Low sun from the left (12 degrees up), a blue sky dome for the shadows.
sun = UsdLux.DistantLight.Define(st, '/World/lights/sun')
sun.CreateAngleAttr(0.53)
sun.CreateIntensityAttr(5)
sun.CreateNormalizeAttr(True)
sun.CreateColorTemperatureAttr(5000)
sun.CreateEnableColorTemperatureAttr(True)
UsdGeom.Xformable(sun).AddRotateXYZOp().Set(Gf.Vec3f(-12, -70, 0))
sky = UsdLux.DomeLight.Define(st, '/World/lights/sky')
sky.CreateIntensityAttr(0.35)
sky.CreateColorAttr(Gf.Vec3f(0.55, 0.7, 1.0))

cam = UsdGeom.Camera.Define(st, '/World/cam')
cam.CreateFocalLengthAttr(0.5)          # 50 mm (tenths of a scene unit, USD spec)
cam.CreateHorizontalApertureAttr(0.36)
cam.CreateVerticalApertureAttr(0.1519)
cam.CreateFStopAttr(0)
cam.CreateShutterOpenAttr(0)
cam.CreateShutterCloseAttr(1)
eye, target = Gf.Vec3d(0, 0.8, 2.2), Gf.Vec3d(0.0, 0.06, 0)
UsdGeom.Xformable(cam).AddTransformOp().Set(
    Gf.Matrix4d().SetLookAt(eye, target, Gf.Vec3d(0, 1, 0)).GetInverse())

for name, on in [('off', False), ('on', True)]:
    rs = UsdRender.Settings.Define(st, '/Render/' + name)
    rs.CreateCameraRel().SetTargets(['/World/cam'])
    rs.CreateResolutionAttr(Gf.Vec2i(1280, 540))
    rs.GetPrim().CreateAttribute('pbrt:pixelSamples', I).Set(256)
    rs.GetPrim().CreateAttribute('pbrt:displacement', Sdf.ValueTypeNames.Bool).Set(on)
st.Save()
print('wrote', st.GetRootLayer().realPath)
