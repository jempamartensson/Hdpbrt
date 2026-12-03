"""Nested dielectrics showcase: a glass of whisky on the rocks.

A tumbler (glass, IOR 1.5), the drink (IOR 1.333, amber interior medium) and
two ice cubes (IOR 1.31). As in a modelling package, the liquid is modelled
slightly too big, so it overlaps the glass wall, and the ice cubes overlap
the liquid: dielectric priority (Karma's `karma:object:dielectricpriority`)
decides which material owns each overlap. Glass 0 (highest), ice 1, drink 2.

Writes two stages that differ only in the priorities:
  nested_on.usda   priorities set: the overlaps resolve, every interface
                   refracts with the right pair of IORs
  nested_off.usda  no priorities: every surface assumes air on its other side

  hython examples/nested/make_nested.py
"""
import math
import os

from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade, Vt

here = os.path.dirname(os.path.abspath(__file__))
F, C = Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Color3f
SEG = 96  # segments around the glass

# Tumbler profile (metres): outer radius 4 cm at the base, 4.2 cm at the rim,
# 11 cm tall, 3 mm wall, 8 mm base.
H, BASE, R0, R1, WALL = 0.11, 0.008, 0.040, 0.042, 0.003


def r_inner(y):
    return R0 - WALL + (R1 - R0) * y / H


WATERLINE = 0.072
OVERLAP = 0.0012  # the drink reaches this far into the glass


def revolve(profile):
    """Mesh from revolving a closed (r, y) profile (counter-clockwise, so the
    outside is on the right of each edge) about +y. Each profile edge gets its
    own vertices and the cone's exact normals: sharp corners, smooth around."""
    pts, nrm, counts, idx = [], [], [], []
    for (ra, ya), (rb, yb) in zip(profile, profile[1:] + profile[:1]):
        dr, dy = rb - ra, yb - ya
        ln = math.hypot(dr, dy)
        nr, ny = dy / ln, -dr / ln  # outward normal in the profile plane
        base = len(pts)
        for k in range(SEG):
            a = 2 * math.pi * k / SEG
            c, s = math.cos(a), math.sin(a)
            pts += [(ra * c, ya, -ra * s), (rb * c, yb, -rb * s)]
            nrm += [(nr * c, ny, -nr * s)] * 2
        for k in range(SEG):
            a0, b0 = base + 2 * k, base + 2 * k + 1
            a1, b1 = base + 2 * ((k + 1) % SEG), base + 2 * ((k + 1) % SEG) + 1
            quad = [a0, a1, b1, b0]
            if ra == 0:
                quad = [a0, b1, b0]
            elif rb == 0:
                quad = [a0, a1, b0]
            # Wind counter-clockwise seen from outside (rightHanded).
            p = [Gf.Vec3d(*pts[i]) for i in quad]
            n = Gf.Vec3d(*nrm[quad[0]])
            if Gf.Dot(Gf.Cross(p[1] - p[0], p[2] - p[0]), n) < 0:
                quad = quad[::-1]
            counts.append(len(quad))
            idx += quad
    return pts, nrm, counts, idx


def mesh(st, path, data, mat, priority, xform=None):
    pts, nrm, counts, idx = data
    m = UsdGeom.Mesh.Define(st, path)
    m.GetPointsAttr().Set(pts)
    m.GetFaceVertexCountsAttr().Set(counts)
    m.GetFaceVertexIndicesAttr().Set(idx)
    m.GetSubdivisionSchemeAttr().Set('none')
    if nrm:
        m.GetNormalsAttr().Set(nrm)
        m.SetNormalsInterpolation('vertex')
    if xform:
        xform(UsdGeom.Xformable(m))
    UsdShade.MaterialBindingAPI.Apply(m.GetPrim()).Bind(mat)
    if priority is not None:
        UsdGeom.PrimvarsAPI(m).CreatePrimvar(
            'karma:object:dielectricpriority', Sdf.ValueTypeNames.Int,
            UsdGeom.Tokens.constant).Set(priority)
    return m


def ice_cube(size):
    """A cube cage, Catmull-Clark with semi-sharp creases: rounded edges, as
    ice cubes melt."""
    h = size / 2
    pts = [(x, y, z) for x in (-h, h) for y in (-h, h) for z in (-h, h)]
    faces = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]
    return pts, faces


def openpbr(st, name, **inputs):
    m = UsdShade.Material.Define(st, '/World/mtl/' + name)
    s = UsdShade.Shader.Define(st, '/World/mtl/%s/open_pbr' % name)
    s.CreateIdAttr('ND_open_pbr_surface_surfaceshader')
    for k, v in inputs.items():
        s.CreateInput(k, C if isinstance(v, tuple) else F).Set(Gf.Vec3f(*v) if isinstance(v, tuple) else v)
    s.CreateOutput('out', Sdf.ValueTypeNames.Token)
    m.CreateSurfaceOutput('mtlx').ConnectToSource(s.ConnectableAPI(), 'out')
    return m


def build(path, priorities):
    st = Usd.Stage.CreateNew(path)
    UsdGeom.SetStageUpAxis(st, 'Y')
    UsdGeom.SetStageMetersPerUnit(st, 1.0)
    st.SetDefaultPrim(UsdGeom.Xform.Define(st, '/World').GetPrim())
    pri = (lambda p: p) if priorities else (lambda p: None)

    glass = openpbr(st, 'glass', transmission_weight=1.0, specular_ior=1.5, specular_roughness=0.0)
    drink = openpbr(st, 'drink', transmission_weight=1.0, specular_ior=1.333, specular_roughness=0.0,
                    transmission_color=(0.85, 0.5, 0.18), transmission_depth=0.06)
    ice = openpbr(st, 'ice', transmission_weight=1.0, specular_ior=1.31, specular_roughness=0.02,
                  transmission_color=(0.93, 0.97, 1.0), transmission_depth=0.05)

    # The glass: outside up, rim, inside down, across the base.
    mesh(st, '/World/glass/tumbler',
         revolve([(0, 0), (R0, 0), (R1, H), (r_inner(H), H), (r_inner(BASE), BASE), (0, BASE)]),
         glass, pri(0))
    # The drink: a solid that pokes OVERLAP into the wall and the base.
    yb = BASE - OVERLAP
    mesh(st, '/World/glass/drink',
         revolve([(0, yb), (r_inner(yb) + OVERLAP, yb), (r_inner(WATERLINE) + OVERLAP, WATERLINE),
                  (0, WATERLINE)]),
         drink, pri(2))
    # Two ice cubes floating in it, sticking out of the surface.
    pts, faces = ice_cube(0.026)
    for name, pos, rot in [('ice_a', (0.011, WATERLINE - 0.004, 0.008), (12, 28, 6)),
                           ('ice_b', (-0.012, WATERLINE - 0.012, -0.009), (-20, 64, 24))]:
        m = UsdGeom.Mesh.Define(st, '/World/glass/' + name)
        m.GetPointsAttr().Set(pts)
        m.GetFaceVertexCountsAttr().Set([4] * 6)
        m.GetFaceVertexIndicesAttr().Set([i for f in faces for i in f])
        m.GetSubdivisionSchemeAttr().Set('catmullClark')
        edges = [(0, 1), (1, 3), (3, 2), (2, 0), (4, 5), (5, 7), (7, 6), (6, 4),
                 (0, 4), (1, 5), (2, 6), (3, 7)]
        m.GetCreaseIndicesAttr().Set([i for e in edges for i in e])
        m.GetCreaseLengthsAttr().Set([2] * len(edges))
        m.GetCreaseSharpnessesAttr().Set([2.2] * len(edges))
        xf = UsdGeom.Xformable(m)
        xf.AddTranslateOp().Set(Gf.Vec3d(*pos))
        xf.AddRotateXYZOp().Set(Gf.Vec3f(*rot))
        UsdShade.MaterialBindingAPI.Apply(m.GetPrim()).Bind(ice)
        if priorities:
            UsdGeom.PrimvarsAPI(m).CreatePrimvar(
                'karma:object:dielectricpriority', Sdf.ValueTypeNames.Int,
                UsdGeom.Tokens.constant).Set(1)

    # Table and a striped backdrop: straight lines show the refraction.
    table = openpbr(st, 'table', base_color=(0.1, 0.075, 0.06), specular_roughness=0.3)
    t = UsdGeom.Mesh.Define(st, '/World/table')
    t.GetPointsAttr().Set([(-1, 0, -1), (1, 0, -1), (1, 0, 1), (-1, 0, 1)])
    t.GetFaceVertexCountsAttr().Set([4])
    t.GetFaceVertexIndicesAttr().Set([0, 3, 2, 1])
    t.GetSubdivisionSchemeAttr().Set('none')
    UsdShade.MaterialBindingAPI.Apply(t.GetPrim()).Bind(table)
    light_s = openpbr(st, 'stripe_light', base_color=(0.5, 0.5, 0.48), specular_weight=0.0)
    dark_s = openpbr(st, 'stripe_dark', base_color=(0.05, 0.05, 0.06), specular_weight=0.0)
    W, Z = 0.012, -0.16
    for k in range(-30, 30):
        s = UsdGeom.Mesh.Define(st, '/World/backdrop/s%02d' % (k + 30))
        x0 = k * W
        s.GetPointsAttr().Set([(x0, 0, Z), (x0 + W, 0, Z), (x0 + W, 0.3, Z), (x0, 0.3, Z)])
        s.GetFaceVertexCountsAttr().Set([4])
        s.GetFaceVertexIndicesAttr().Set([0, 1, 2, 3])
        s.GetSubdivisionSchemeAttr().Set('none')
        UsdShade.MaterialBindingAPI.Apply(s.GetPrim()).Bind(light_s if k % 2 else dark_s)

    key = UsdLux.RectLight.Define(st, '/World/lights/key')
    key.CreateWidthAttr(0.4)
    key.CreateHeightAttr(0.3)
    key.CreateIntensityAttr(10)
    key.CreateColorTemperatureAttr(5600)
    key.CreateEnableColorTemperatureAttr(True)
    m = Gf.Matrix4d().SetLookAt(Gf.Vec3d(-0.35, 0.35, 0.35), Gf.Vec3d(0, 0.05, 0), Gf.Vec3d(0, 1, 0))
    UsdGeom.Xformable(key).AddTransformOp().Set(m.GetInverse())
    dome = UsdLux.DomeLight.Define(st, '/World/lights/dome')
    dome.CreateTextureFileAttr('./garage.exr')
    dome.CreateIntensityAttr(0.6)
    UsdGeom.Xformable(dome).AddRotateYOp().Set(150)

    cam = UsdGeom.Camera.Define(st, '/World/cam')
    cam.CreateFocalLengthAttr(0.5)          # 50 mm (tenths of a scene unit, USD spec)
    cam.CreateHorizontalApertureAttr(0.24)
    cam.CreateVerticalApertureAttr(0.3)
    cam.CreateFStopAttr(0)
    eye, target = Gf.Vec3d(0, 0.115, 0.3), Gf.Vec3d(0, 0.055, 0)
    UsdGeom.Xformable(cam).AddTransformOp().Set(
        Gf.Matrix4d().SetLookAt(eye, target, Gf.Vec3d(0, 1, 0)).GetInverse())

    rs = UsdRender.Settings.Define(st, '/Render/nested')
    rs.CreateCameraRel().SetTargets(['/World/cam'])
    rs.CreateResolutionAttr(Gf.Vec2i(640, 800))
    rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(256)
    rs.GetPrim().CreateAttribute('pbrt:maxDepth', Sdf.ValueTypeNames.Int).Set(48)
    st.Save()
    print('wrote', path)


build(os.path.join(here, 'nested_on.usda'), True)
build(os.path.join(here, 'nested_off.usda'), False)
