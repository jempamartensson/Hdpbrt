"""Infrared showcase: a garden seen by a normal camera and by infrared ones.

Two shrubs of the same visible green: the left one has real leaves (chlorophyll
reflects strongly above ~720 nm, the "red edge"), the right one is plastic (the
same green paint, dark in infrared). Grass reflects infrared like the real
leaves; the gravel path, the red ball and the sky don't do anything special.

Three cameras at the same spot, each with its own Render Settings prim:
  /Render/visible    CIE 1931 observer (what the eye sees)
  /Render/ir_mono    all three channels one 850 nm band: black-and-white
                     infrared film (the "Wood effect": foliage glows white)
  /Render/ir_false   850 / 650 / 550 nm as red / green / blue: false-colour
                     infrared, as colour infrared film or remote sensing

  hython examples/infrared/make_infrared.py     (writes infrared.usda)
"""
import math
import os
import random

from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade, Vt

here = os.path.dirname(os.path.abspath(__file__))
F, C = Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Color3f

st = Usd.Stage.CreateNew(os.path.join(here, 'infrared.usda'))
UsdGeom.SetStageUpAxis(st, 'Y')
UsdGeom.SetStageMetersPerUnit(st, 1.0)
st.SetDefaultPrim(UsdGeom.Xform.Define(st, '/World').GetPrim())


def material(name, color, rough=0.5, ir=None, spec=True):
    """OpenPBR; ir sets pbrt:irReflectance (reflectance above the red edge)."""
    m = UsdShade.Material.Define(st, '/World/mtl/' + name)
    s = UsdShade.Shader.Define(st, '/World/mtl/%s/open_pbr' % name)
    s.CreateIdAttr('ND_open_pbr_surface_surfaceshader')
    s.CreateInput('base_color', C).Set(Gf.Vec3f(*color))
    s.CreateInput('specular_roughness', F).Set(rough)
    if not spec:
        s.CreateInput('specular_weight', F).Set(0.0)
    if ir is not None:
        s.CreateInput('pbrt:irReflectance', F).Set(ir)
    s.CreateOutput('out', Sdf.ValueTypeNames.Token)
    m.CreateSurfaceOutput('mtlx').ConnectToSource(s.ConnectableAPI(), 'out')
    return m


def bind(prim, mat):
    UsdShade.MaterialBindingAPI.Apply(prim).Bind(mat)


def quad_mesh(path, pts, faces, mat):
    m = UsdGeom.Mesh.Define(st, path)
    m.GetPointsAttr().Set(pts)
    m.GetFaceVertexCountsAttr().Set([len(f) for f in faces])
    m.GetFaceVertexIndicesAttr().Set([i for f in faces for i in f])
    m.GetSubdivisionSchemeAttr().Set('none')
    bind(m.GetPrim(), mat)
    return m


LEAF_GREEN = (0.07, 0.16, 0.04)
leaf_real = material('leaf_real', LEAF_GREEN, 0.45, ir=0.6)
leaf_plastic = material('leaf_plastic', LEAF_GREEN, 0.45)
grass = material('grass', (0.06, 0.13, 0.035), 0.8, ir=0.6, spec=False)
gravel = material('gravel', (0.28, 0.27, 0.25), 0.8, spec=False)
red_ball = material('red_ball', (0.6, 0.05, 0.04), 0.25)
trunk = material('trunk', (0.12, 0.08, 0.05), 0.8, ir=0.35, spec=False)
pot = material('pot', (0.45, 0.2, 0.12), 0.6)

# Ground: grass everywhere, a gravel path across the middle distance.
quad_mesh('/World/ground/grass', [(-20, 0, -20), (20, 0, -20), (20, 0, 20), (-20, 0, 20)],
          [[0, 3, 2, 1]], grass)
quad_mesh('/World/ground/path', [(-20, 0.002, -1.6), (20, 0.002, -1.6), (20, 0.002, -0.9),
                                 (-20, 0.002, -0.9)], [[0, 3, 2, 1]], gravel)

# A leaf: two triangles in a pointed diamond, 6 cm long.
leaf = UsdGeom.Mesh.Define(st, '/World/proto/leaf')
leaf.GetPointsAttr().Set([(0, 0, 0), (0.015, 0, 0.03), (0, 0, 0.06), (-0.015, 0, 0.03)])
leaf.GetFaceVertexCountsAttr().Set([3, 3])
leaf.GetFaceVertexIndicesAttr().Set([0, 1, 2, 0, 2, 3])
leaf.GetSubdivisionSchemeAttr().Set('none')
st.GetPrimAtPath('/World/proto').SetSpecifier(Sdf.SpecifierOver)  # not drawn by itself


def shrub(name, centre, mat, seed, n=2600, radius=0.32):
    """A round shrub in a pot: leaves scattered in a ball, randomly turned."""
    rnd = random.Random(seed)
    cx, cy, cz = centre
    bind(UsdGeom.Cylinder.Define(st, '/World/%s/pot' % name).GetPrim(), pot)
    potc = UsdGeom.Cylinder(st.GetPrimAtPath('/World/%s/pot' % name))
    potc.CreateRadiusAttr(0.16)
    potc.CreateHeightAttr(0.24)
    potc.CreateAxisAttr('Y')
    potc.AddTranslateOp().Set(Gf.Vec3d(cx, 0.12, cz))
    tr = UsdGeom.Cylinder.Define(st, '/World/%s/trunk' % name)
    tr.CreateRadiusAttr(0.02)
    tr.CreateHeightAttr(0.3)
    tr.CreateAxisAttr('Y')
    tr.AddTranslateOp().Set(Gf.Vec3d(cx, 0.35, cz))
    bind(tr.GetPrim(), trunk)
    pi = UsdGeom.PointInstancer.Define(st, '/World/%s/leaves' % name)
    proto = st.DefinePrim('/World/%s/leaves/protos/leaf' % name)
    proto.GetReferences().AddInternalReference('/World/proto/leaf')
    bind(proto, mat)
    pi.CreatePrototypesRel().SetTargets([proto.GetPath()])
    pos, ori = [], []
    while len(pos) < n:
        d = Gf.Vec3f(rnd.gauss(0, 1), rnd.gauss(0, 1), rnd.gauss(0, 1))
        if d.GetLength() < 1e-6:
            continue
        r = radius * rnd.random() ** 0.25          # denser near the outside
        p = d.GetNormalized() * r
        pos.append(Gf.Vec3f(cx + p[0], cy + p[1] * 0.85, cz + p[2]))
        q = Gf.Rotation(Gf.Vec3d(rnd.gauss(0, 1), rnd.gauss(0, 1), rnd.gauss(0, 1)).GetNormalized(),
                        rnd.uniform(0, 360)).GetQuat()
        ori.append(Gf.Quath(q.GetReal(), *[float(x) for x in q.GetImaginary()]))
    pi.CreatePositionsAttr(pos)
    pi.CreateOrientationsAttr(ori)
    pi.CreateProtoIndicesAttr([0] * n)


shrub('shrub_real', (-0.55, 0.72, 0), leaf_real, 1)
shrub('shrub_plastic', (0.55, 0.72, 0), leaf_plastic, 2)

ball = UsdGeom.Sphere.Define(st, '/World/ball')
ball.CreateRadiusAttr(0.12)
ball.AddTranslateOp().Set(Gf.Vec3d(0.0, 0.12, 0.45))
bind(ball.GetPrim(), red_ball)

# Sun: a 5800 K black body (it has the infrared a white RGB light lacks),
# and a blue sky (little infrared: dark in the infrared images).
sun = UsdLux.DistantLight.Define(st, '/World/lights/sun')
sun.CreateAngleAttr(0.53)
sun.CreateIntensityAttr(4)
sun.CreateNormalizeAttr(True)
sun.CreateColorTemperatureAttr(5800)
sun.GetPrim().CreateAttribute('pbrt:spectrum', Sdf.ValueTypeNames.Token).Set('blackbody')
UsdGeom.Xformable(sun).AddRotateXYZOp().Set(Gf.Vec3f(-40, -35, 0))
sky = UsdLux.DomeLight.Define(st, '/World/lights/sky')
sky.CreateIntensityAttr(0.45)
sky.CreateColorAttr(Gf.Vec3f(0.45, 0.6, 1.0))

SENSORS = {
    'visible': {'pbrt:sensor': 'cie1931'},
    'ir_mono': {'pbrt:sensor': 'bands', 'pbrt:sensorRed': (850, 100),
                'pbrt:sensorGreen': (850, 100), 'pbrt:sensorBlue': (850, 100)},
    'ir_false': {'pbrt:sensor': 'bands', 'pbrt:sensorRed': (850, 100),
                 'pbrt:sensorGreen': (650, 80), 'pbrt:sensorBlue': (550, 80)},
}
eye, target = Gf.Vec3d(0, 0.75, 3.0), Gf.Vec3d(0, 0.5, 0)
for name, attrs in SENSORS.items():
    cam = UsdGeom.Camera.Define(st, '/World/cam_' + name)
    cam.CreateFocalLengthAttr(0.35)      # 35 mm (tenths of a scene unit, USD spec)
    cam.CreateHorizontalApertureAttr(0.36)
    cam.CreateVerticalApertureAttr(0.27)
    cam.CreateFStopAttr(0)
    UsdGeom.Xformable(cam).AddTransformOp().Set(
        Gf.Matrix4d().SetLookAt(eye, target, Gf.Vec3d(0, 1, 0)).GetInverse())
    for k, v in attrs.items():
        if isinstance(v, tuple):
            cam.GetPrim().CreateAttribute(k, Sdf.ValueTypeNames.Float2).Set(Gf.Vec2f(*v))
        else:
            cam.GetPrim().CreateAttribute(k, Sdf.ValueTypeNames.Token).Set(v)
    rs = UsdRender.Settings.Define(st, '/Render/' + name)
    rs.CreateCameraRel().SetTargets(['/World/cam_' + name])
    rs.CreateResolutionAttr(Gf.Vec2i(640, 480))
    rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(256)
st.Save()
print('wrote', st.GetRootLayer().realPath)
