"""Gaussian splats showcase: a (synthetic) splat capture with CG mixed in.

capture.usda holds only the splats, a UsdVol ParticleField3DGaussianSplat prim:
a painted back wall and a shrub, as a 3D Gaussian splatting capture would give
them. It is a stand-in: replace capture.usda with a real capture (any USD
splat prim at /World/capture, or change the sublayer) and the CG stays.

splats.usda sublayers it and adds CG: a ground the shrub casts a shadow on, a
chrome ball and a glass ball that reflect and refract the splats, and a
matte cube. A sun and a dim sky light the CG; the splats carry their own
captured radiance (they are seen, not lit).

  hython examples/splats/make_splats.py   (writes capture.usda, splats.usda)
"""
import math
import os
import random

from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade, UsdVol, Vt

here = os.path.dirname(os.path.abspath(__file__))
C0 = 0.28209479177387814  # SH band 0: radiance = 0.5 + C0 * coefficient
rnd = random.Random(11)

# --- The capture: splats only.
cap = Usd.Stage.CreateNew(os.path.join(here, 'capture.usda'))
UsdGeom.SetStageUpAxis(cap, 'Y')
UsdGeom.SetStageMetersPerUnit(cap, 1.0)
cap.SetDefaultPrim(UsdGeom.Xform.Define(cap, '/World').GetPrim())
pos, rot, scl, opa, sh = [], [], [], [], []


def splat(p, q, s, o, rgb):
    pos.append(Gf.Vec3f(*p))
    rot.append(Gf.Quatf(q.GetReal(), Gf.Vec3f(q.GetImaginary())))
    scl.append(Gf.Vec3f(*s))
    opa.append(o)
    sh.append(Gf.Vec3f(*[(c - 0.5) / C0 for c in rgb]))


def hsv(h, s, v):
    i, f = int(h * 6) % 6, h * 6 - int(h * 6)
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    return [(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)][i]


# Back wall, 4.4 x 1.8 m at z = -1: a warm sunset gradient with a big pale disc
# (a "sun") and dark horizontal bands, as flat discs facing +z.
flat = Gf.Rotation(Gf.Vec3d(0, 0, 1), 0).GetQuat()
for k in range(44000):
    x, y = rnd.uniform(-2.2, 2.2), rnd.uniform(0, 1.8)
    t = y / 1.8
    rgb = [0.95 - 0.55 * t, 0.55 - 0.35 * t, 0.3 + 0.25 * t]          # orange to violet
    if math.hypot(x - 0.55, y - 1.05) < 0.32:
        rgb = [1.0, 0.92, 0.7]
    if 0.35 < y < 0.42 or 0.62 < y < 0.66 or 0.8 < y < 0.82:
        rgb = [c * 0.35 for c in rgb]
    rgb = [min(max(c * rnd.uniform(0.93, 1.05), 0), 1) for c in rgb]
    splat((x, y, -1.0 + rnd.uniform(-0.005, 0.005)), flat, (0.02, 0.02, 0.002), 0.95, rgb)

# A shrub: green ellipsoids in a ball on the left.
for k in range(9000):
    d = Gf.Vec3d(rnd.gauss(0, 1), rnd.gauss(0, 1), rnd.gauss(0, 1)).GetNormalized()
    r = 0.38 * rnd.random() ** 0.3
    p = Gf.Vec3d(-0.75, 0.42, -0.45) + d * r
    q = Gf.Rotation(Gf.Vec3d(rnd.gauss(0, 1), rnd.gauss(0, 1), rnd.gauss(0, 1)).GetNormalized(),
                    rnd.uniform(0, 360)).GetQuat()
    shade = 0.45 + 0.55 * (0.5 + 0.5 * d[1])          # lighter on top, as captured in daylight
    rgb = [c * shade for c in hsv(rnd.uniform(0.22, 0.32), rnd.uniform(0.55, 0.8),
                                  rnd.uniform(0.35, 0.6))]
    splat(tuple(p), q, (0.022, 0.012, 0.004), 0.9, rgb)

gs = UsdVol.ParticleField3DGaussianSplat.Define(cap, '/World/capture')
gs.CreatePositionsAttr(Vt.Vec3fArray(pos))
gs.CreateOrientationsAttr(Vt.QuatfArray(rot))
gs.CreateScalesAttr(Vt.Vec3fArray(scl))
gs.CreateOpacitiesAttr(Vt.FloatArray(opa))
gs.CreateRadianceSphericalHarmonicsDegreeAttr(0)
gs.CreateRadianceSphericalHarmonicsCoefficientsAttr(Vt.Vec3fArray(sh))
gs.CreateExtentAttr(Vt.Vec3fArray([Gf.Vec3f(-2.3, -0.1, -1.1), Gf.Vec3f(2.3, 1.9, 0.0)]))
cap.Save()
print('wrote capture.usda', len(pos), 'splats')

# --- The CG, in its own layer over the capture.
st = Usd.Stage.CreateNew(os.path.join(here, 'splats.usda'))
st.GetRootLayer().subLayerPaths.append('./capture.usda')
UsdGeom.SetStageUpAxis(st, 'Y')
UsdGeom.SetStageMetersPerUnit(st, 1.0)
st.SetDefaultPrim(st.GetPrimAtPath('/World') or UsdGeom.Xform.Define(st, '/World').GetPrim())
F, C = Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Color3f


def openpbr(name, **inputs):
    m = UsdShade.Material.Define(st, '/World/cg/mtl/' + name)
    s = UsdShade.Shader.Define(st, '/World/cg/mtl/%s/open_pbr' % name)
    s.CreateIdAttr('ND_open_pbr_surface_surfaceshader')
    for k, v in inputs.items():
        s.CreateInput(k, C if isinstance(v, tuple) else F).Set(Gf.Vec3f(*v) if isinstance(v, tuple) else v)
    s.CreateOutput('out', Sdf.ValueTypeNames.Token)
    m.CreateSurfaceOutput('mtlx').ConnectToSource(s.ConnectableAPI(), 'out')
    return m


def bind(prim, m):
    UsdShade.MaterialBindingAPI.Apply(prim).Bind(m)


g = UsdGeom.Mesh.Define(st, '/World/cg/ground')
g.GetPointsAttr().Set([(-3, 0, -1.0), (3, 0, -1.0), (3, 0, 3), (-3, 0, 3)])
g.GetFaceVertexCountsAttr().Set([4])
g.GetFaceVertexIndicesAttr().Set([0, 3, 2, 1])
g.GetSubdivisionSchemeAttr().Set('none')
bind(g.GetPrim(), openpbr('ground', base_color=(0.35, 0.33, 0.31), specular_roughness=0.6))
chrome = UsdGeom.Sphere.Define(st, '/World/cg/chrome')
chrome.CreateRadiusAttr(0.22)
chrome.AddTranslateOp().Set(Gf.Vec3d(0.35, 0.22, -0.15))
bind(chrome.GetPrim(), openpbr('chrome', base_color=(0.95, 0.95, 0.95), base_metalness=1.0,
                               specular_roughness=0.02))
glass = UsdGeom.Sphere.Define(st, '/World/cg/glass')
glass.CreateRadiusAttr(0.16)
glass.AddTranslateOp().Set(Gf.Vec3d(-0.2, 0.16, 0.3))
bind(glass.GetPrim(), openpbr('glass', transmission_weight=1.0, specular_ior=1.5,
                              specular_roughness=0.0))
cube = UsdGeom.Mesh.Define(st, '/World/cg/cube')
h = 0.12
cube.GetPointsAttr().Set([(x, y, z) for x in (-h, h) for y in (0, 2 * h) for z in (-h, h)])
cube.GetFaceVertexCountsAttr().Set([4] * 6)
cube.GetFaceVertexIndicesAttr().Set([0, 1, 3, 2, 4, 6, 7, 5, 0, 4, 5, 1, 2, 3, 7, 6, 0, 2, 6, 4,
                                     1, 5, 7, 3])
cube.GetSubdivisionSchemeAttr().Set('none')
cube.AddTranslateOp().Set(Gf.Vec3d(0.9, 0, 0.25))
cube.AddRotateYOp().Set(30)
bind(cube.GetPrim(), openpbr('cube', base_color=(0.45, 0.07, 0.05), specular_roughness=0.35))

sun = UsdLux.DistantLight.Define(st, '/World/cg/lights/sun')
sun.CreateAngleAttr(1.0)
sun.CreateIntensityAttr(1.8)
sun.CreateNormalizeAttr(True)
UsdGeom.Xformable(sun).AddRotateXYZOp().Set(Gf.Vec3f(-35, -40, 0))   # from the upper left
UsdLux.DomeLight.Define(st, '/World/cg/lights/sky').CreateIntensityAttr(0.25)

cam = UsdGeom.Camera.Define(st, '/World/cg/cam')
cam.CreateFocalLengthAttr(0.35)          # 35 mm (tenths of a scene unit, USD spec)
cam.CreateHorizontalApertureAttr(0.36)
cam.CreateVerticalApertureAttr(0.2025)
cam.CreateFStopAttr(0)
UsdGeom.Xformable(cam).AddTransformOp().Set(
    Gf.Matrix4d().SetLookAt(Gf.Vec3d(0.1, 0.75, 2.6), Gf.Vec3d(0, 0.45, -0.3),
                            Gf.Vec3d(0, 1, 0)).GetInverse())
rs = UsdRender.Settings.Define(st, '/Render/splats')
rs.CreateCameraRel().SetTargets(['/World/cg/cam'])
rs.CreateResolutionAttr(Gf.Vec2i(1280, 720))
rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(256)
rs.GetPrim().CreateAttribute('pbrt:maxDepth', Sdf.ValueTypeNames.Int).Set(16)
st.Save()
print('wrote splats.usda')
