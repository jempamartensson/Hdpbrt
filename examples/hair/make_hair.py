"""Curves and hair showcase: five locks of hair with MaterialX's Chiang hair BSDF.

Five locks hang from a bar, 600 wavy strands each (cubic B-spline curves,
0.3 mm wide), every lock its own MaterialX hair graph: ND_surface <-
ND_chiang_hair_bsdf, roughness from ND_chiang_hair_roughness, absorption from
ND_deon_hair_absorption_from_melanin (or from a colour for the dyed lock):

  blond   melanin 0.15
  red     melanin 0.4, redness 1.0
  brown   melanin 0.6, redness 0.3
  black   melanin 0.95
  blue    absorption from colour (0.15, 0.3, 0.75), a dyed lock

A warm key from the front left, a cold rim light from behind (light through
the strands: the TT lobe), a dim dome.

  hython examples/hair/make_hair.py     (writes hair.usda)
"""
import math
import os
import random

from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade

here = os.path.dirname(os.path.abspath(__file__))
F, C, V2, V3, T = (Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Color3f, Sdf.ValueTypeNames.Float2,
                   Sdf.ValueTypeNames.Vector3f, Sdf.ValueTypeNames.Token)
st = Usd.Stage.CreateNew(os.path.join(here, 'hair.usda'))
UsdGeom.SetStageUpAxis(st, 'Y')
UsdGeom.SetStageMetersPerUnit(st, 1.0)
st.SetDefaultPrim(UsdGeom.Xform.Define(st, '/World').GetPrim())


def node(path, nid, outs, **inputs):
    s = UsdShade.Shader.Define(st, path)
    s.CreateIdAttr(nid)
    for k, (t, v) in inputs.items():
        i = s.CreateInput(k, t)
        if isinstance(v, tuple) and len(v) == 2 and isinstance(v[0], UsdShade.Shader):
            i.ConnectToSource(v[0].ConnectableAPI(), v[1])
        else:
            i.Set(v)
    for name, t in outs:
        s.CreateOutput(name, t)
    return s


def hair_material(name, melanin=None, redness=0.5, color=None, longitudinal=0.12, azimuthal=0.25):
    mp = '/World/mtl/' + name
    m = UsdShade.Material.Define(st, mp)
    rough = node(mp + '/rough', 'ND_chiang_hair_roughness',
                 [('roughness_R', V2), ('roughness_TT', V2), ('roughness_TRT', V2)],
                 longitudinal=(F, longitudinal), azimuthal=(F, azimuthal))
    if color:
        absn = node(mp + '/absorption', 'ND_chiang_hair_absorption_from_color',
                    [('absorption', V3)], color=(C, Gf.Vec3f(*color)),
                    azimuthal_roughness=(F, azimuthal))
    else:
        absn = node(mp + '/absorption', 'ND_deon_hair_absorption_from_melanin',
                    [('absorption', V3)], melanin_concentration=(F, melanin),
                    melanin_redness=(F, redness))
    bsdf = node(mp + '/hair', 'ND_chiang_hair_bsdf', [('out', T)],
                roughness_R=(V2, (rough, 'roughness_R')),
                roughness_TT=(V2, (rough, 'roughness_TT')),
                roughness_TRT=(V2, (rough, 'roughness_TRT')),
                absorption_coefficient=(V3, (absn, 'absorption')),
                cuticle_angle=(F, 0.47))
    surf = node(mp + '/surface', 'ND_surface', [('out', T)], bsdf=(T, (bsdf, 'out')))
    m.CreateSurfaceOutput('mtlx').ConnectToSource(surf.ConnectableAPI(), 'out')
    return m


LOCKS = [('blond', dict(melanin=0.15)), ('red', dict(melanin=0.4, redness=1.0)),
         ('brown', dict(melanin=0.6, redness=0.3)), ('black', dict(melanin=0.95)),
         ('blue', dict(color=(0.15, 0.3, 0.75)))]
rnd = random.Random(5)
N, L, NCV = 600, 0.30, 11
for k, (name, prm) in enumerate(LOCKS):
    cx = (k - 2) * 0.12
    pts, counts = [], []
    for s in range(N):
        # Root spread over a 4 cm x 1 cm patch on the bar; each strand waves
        # with its own phase, the lock fans out a little toward the tips.
        rx, rz = rnd.gauss(0, 0.009), rnd.gauss(0, 0.003)
        ph, amp = rnd.uniform(0, 2 * math.pi), rnd.uniform(0.005, 0.011)
        fan = rnd.gauss(0, 0.018)
        root = Gf.Vec3f(cx + rx, 0.5, rz)
        pts += [root, root]          # a B-spline starts at a tripled point
        for j in range(NCV):
            t = j / (NCV - 1)
            y = 0.5 - t * L * rnd.uniform(0.93, 1.0) if j else 0.5
            wave = amp * math.sin(ph + t * 16.0) * math.sqrt(t)
            pts.append(Gf.Vec3f(cx + rx + fan * t * t + wave, y, rz + 0.6 * wave))
        counts.append(NCV + 2)
    c = UsdGeom.BasisCurves.Define(st, '/World/locks/' + name)
    c.CreateTypeAttr('cubic')
    c.CreateBasisAttr('bspline')
    c.CreatePointsAttr(pts)
    c.CreateCurveVertexCountsAttr(counts)
    c.CreateWidthsAttr([0.0003])
    c.SetWidthsInterpolation('constant')
    UsdShade.MaterialBindingAPI.Apply(c.GetPrim()).Bind(hair_material(name, **prm))

bar = UsdGeom.Cylinder.Define(st, '/World/bar')
bar.CreateRadiusAttr(0.012)
bar.CreateHeightAttr(0.7)
bar.CreateAxisAttr('X')
bar.AddTranslateOp().Set(Gf.Vec3d(0, 0.505, 0))
bm = UsdShade.Material.Define(st, '/World/mtl/bar')
bs = node('/World/mtl/bar/s', 'ND_open_pbr_surface_surfaceshader', [('out', T)],
          base_color=(C, Gf.Vec3f(0.6, 0.6, 0.62)), base_metalness=(F, 1.0),
          specular_roughness=(F, 0.25))
bm.CreateSurfaceOutput('mtlx').ConnectToSource(bs.ConnectableAPI(), 'out')
UsdShade.MaterialBindingAPI.Apply(bar.GetPrim()).Bind(bm)
wall = UsdGeom.Mesh.Define(st, '/World/wall')
wall.GetPointsAttr().Set([(-2, -1, -0.6), (2, -1, -0.6), (2, 2, -0.6), (-2, 2, -0.6)])
wall.GetFaceVertexCountsAttr().Set([4])
wall.GetFaceVertexIndicesAttr().Set([0, 1, 2, 3])
wall.GetSubdivisionSchemeAttr().Set('none')
wall.CreateDisplayColorAttr([Gf.Vec3f(0.05, 0.05, 0.055)])


def aim(light, eye, target):
    UsdGeom.Xformable(light).AddTransformOp().Set(
        Gf.Matrix4d().SetLookAt(Gf.Vec3d(*eye), Gf.Vec3d(*target), Gf.Vec3d(0, 1, 0)).GetInverse())


key = UsdLux.RectLight.Define(st, '/World/lights/key')
key.CreateWidthAttr(0.8)
key.CreateHeightAttr(0.8)
key.CreateIntensityAttr(3)
key.CreateColorTemperatureAttr(4200)
key.CreateEnableColorTemperatureAttr(True)
aim(key, (-0.6, 0.5, 0.8), (0, 0.35, 0))
rim = UsdLux.RectLight.Define(st, '/World/lights/rim')
rim.CreateWidthAttr(0.8)
rim.CreateHeightAttr(0.2)
rim.CreateIntensityAttr(25)
rim.CreateColorAttr(Gf.Vec3f(0.7, 0.8, 1.0))
aim(rim, (0.3, 0.7, -0.45), (0, 0.35, 0))
UsdLux.DomeLight.Define(st, '/World/lights/dome').CreateIntensityAttr(0.05)

cam = UsdGeom.Camera.Define(st, '/World/cam')
cam.CreateFocalLengthAttr(0.5)
cam.CreateHorizontalApertureAttr(0.36)
cam.CreateVerticalApertureAttr(0.2025)
cam.CreateFStopAttr(0)
aim(cam, (0.0, 0.37, 0.86), (0, 0.35, 0))
rs = UsdRender.Settings.Define(st, '/Render/hair')
rs.CreateCameraRel().SetTargets(['/World/cam'])
rs.CreateResolutionAttr(Gf.Vec2i(1600, 900))
rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(256)
rs.GetPrim().CreateAttribute('pbrt:maxDepth', Sdf.ValueTypeNames.Int).Set(24)
st.Save()
print('wrote', st.GetRootLayer().realPath)
