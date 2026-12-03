"""Light and shadow linking showcase: a product shot, unlinked and linked.

base.usda: Houdini's rubber toy (the hero) and two balls on a curved backdrop,
a pole in front, and four lights:
  key       warm soft box from the front left
  rim       cold strip light from behind right
  backdrop  a wide light washing the backdrop
  fill      a dim dome
With every light lighting everything, the key and rim spill onto the backdrop
and the balls, the backdrop light flattens the toy, and the pole throws a
shadow across the toy.

linked.usda sublayers base.usda and only adds UsdLux collections:
  key, rim       lightLink: only the toy (the hero)
  backdrop       lightLink: only the backdrop
  key            shadowLink: everything except the pole (the pole stays
                 visible and still blocks the other lights)

Same scene, one layer of linking on top: render base.usda and linked.usda.

  hython examples/linking/make_linking.py    (writes base.usda, linked.usda)
"""
import math
import os

from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade

here = os.path.dirname(os.path.abspath(__file__))
HFS = os.environ.get('HFS', '/opt/hfs22.0.508')
TOY = os.path.join(HFS, 'houdini/usd/assets/rubbertoy/rubbertoy.usd')
F, C = Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Color3f

st = Usd.Stage.CreateNew(os.path.join(here, 'base.usda'))
UsdGeom.SetStageUpAxis(st, 'Y')
UsdGeom.SetStageMetersPerUnit(st, 1.0)
st.SetDefaultPrim(UsdGeom.Xform.Define(st, '/World').GetPrim())


def openpbr(name, **inputs):
    m = UsdShade.Material.Define(st, '/World/mtl/' + name)
    s = UsdShade.Shader.Define(st, '/World/mtl/%s/open_pbr' % name)
    s.CreateIdAttr('ND_open_pbr_surface_surfaceshader')
    for k, v in inputs.items():
        s.CreateInput(k, C if isinstance(v, tuple) else F).Set(Gf.Vec3f(*v) if isinstance(v, tuple) else v)
    s.CreateOutput('out', Sdf.ValueTypeNames.Token)
    m.CreateSurfaceOutput('mtlx').ConnectToSource(s.ConnectableAPI(), 'out')
    return m


def bind(prim, m, strong=False):
    UsdShade.MaterialBindingAPI.Apply(prim).Bind(
        m, UsdShade.Tokens.strongerThanDescendants if strong else UsdShade.Tokens.fallbackStrength)


# Hero: the rubber toy (its own material reads opdef: textures Punk Ray can't
# open yet, so a glossy rubber is bound over it).
toy = UsdGeom.Xform.Define(st, '/World/hero')
toy.AddTranslateOp().Set(Gf.Vec3d(0, 0.032, 0))
toy.AddRotateYOp().Set(-30)
toy.AddScaleOp().Set(Gf.Vec3f(0.12))
st.DefinePrim('/World/hero/toy').GetReferences().AddReference(TOY)
bind(toy.GetPrim(), openpbr('rubber', base_color=(0.85, 0.42, 0.06), specular_roughness=0.3), True)

for name, pos, r, col in [('ball_a', (-0.32, 0.07, -0.15), 0.07, (0.15, 0.35, 0.7)),
                          ('ball_b', (0.3, 0.05, -0.05), 0.05, (0.75, 0.72, 0.68))]:
    s = UsdGeom.Sphere.Define(st, '/World/props/' + name)
    s.CreateRadiusAttr(r)
    s.AddTranslateOp().Set(Gf.Vec3d(*pos))
    bind(s.GetPrim(), openpbr(name, base_color=col, specular_roughness=0.35))

# Backdrop: a floor that curves up into a wall (a cyclorama), one mesh.
pts, idx = [], []
N, W = 24, 3.0
prof = []
for k in range(N + 1):  # floor from z = 1.2 to -0.4, a 0.4 m radius curve, wall to 1.6 m
    t = k / N
    if t < 0.4:
        prof.append((0, 1.2 - 4.0 * t))
    elif t < 0.7:
        a = (t - 0.4) / 0.3 * math.pi / 2
        prof.append((0.4 - 0.4 * math.cos(a), -0.4 - 0.4 * math.sin(a)))
    else:
        prof.append((0.4 + (t - 0.7) / 0.3 * 1.2, -0.8))
for y, z in prof:
    pts += [(-W / 2, y, z), (W / 2, y, z)]
for k in range(N):
    a = 2 * k
    idx += [a, a + 1, a + 3, a + 2]
bd = UsdGeom.Mesh.Define(st, '/World/backdrop')
bd.GetPointsAttr().Set(pts)
bd.GetFaceVertexCountsAttr().Set([4] * N)
bd.GetFaceVertexIndicesAttr().Set(idx)
bd.GetSubdivisionSchemeAttr().Set('catmullClark')
bind(bd.GetPrim(), openpbr('backdrop', base_color=(0.6, 0.6, 0.62), specular_weight=0.0))

# The pole: between the key and the toy.
pole = UsdGeom.Cylinder.Define(st, '/World/pole')
pole.CreateRadiusAttr(0.025)
pole.CreateHeightAttr(0.7)
pole.CreateAxisAttr('Y')
pole.AddTranslateOp().Set(Gf.Vec3d(-0.17, 0.35, 0.215))
bind(pole.GetPrim(), openpbr('pole', base_color=(0.05, 0.05, 0.05), specular_roughness=0.3))


def aim(light, eye, target):
    UsdGeom.Xformable(light).AddTransformOp().Set(
        Gf.Matrix4d().SetLookAt(Gf.Vec3d(*eye), Gf.Vec3d(*target), Gf.Vec3d(0, 1, 0)).GetInverse())


key = UsdLux.RectLight.Define(st, '/World/lights/key')
key.CreateWidthAttr(0.15)
key.CreateHeightAttr(0.15)
key.CreateIntensityAttr(120)
key.CreateColorTemperatureAttr(3800)
key.CreateEnableColorTemperatureAttr(True)
aim(key, (-0.6, 0.45, 0.75), (0, 0.1, 0))
rim = UsdLux.RectLight.Define(st, '/World/lights/rim')
rim.CreateWidthAttr(0.08)
rim.CreateHeightAttr(0.5)
rim.CreateIntensityAttr(60)
rim.CreateColorAttr(Gf.Vec3f(0.55, 0.7, 1.0))
aim(rim, (0.45, 0.3, -0.35), (0, 0.12, 0))
back = UsdLux.RectLight.Define(st, '/World/lights/backdrop')
back.CreateWidthAttr(1.5)
back.CreateHeightAttr(0.3)
back.CreateIntensityAttr(6)
back.CreateColorAttr(Gf.Vec3f(0.5, 0.75, 1.0))
aim(back, (0.0, 1.2, 0.2), (0, 0.6, -0.8))
UsdLux.DomeLight.Define(st, '/World/lights/fill').CreateIntensityAttr(0.05)

cam = UsdGeom.Camera.Define(st, '/World/cam')
cam.CreateFocalLengthAttr(0.5)
cam.CreateHorizontalApertureAttr(0.36)
cam.CreateVerticalApertureAttr(0.24)
cam.CreateFStopAttr(0)
UsdGeom.Xformable(cam).AddTransformOp().Set(
    Gf.Matrix4d().SetLookAt(Gf.Vec3d(0.05, 0.22, 1.05), Gf.Vec3d(0, 0.13, 0),
                            Gf.Vec3d(0, 1, 0)).GetInverse())
rs = UsdRender.Settings.Define(st, '/Render/shot')
rs.CreateCameraRel().SetTargets(['/World/cam'])
rs.CreateResolutionAttr(Gf.Vec2i(960, 640))
rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(256)
st.Save()
print('wrote', st.GetRootLayer().realPath)

# --- The linking, in its own layer.
ln = Usd.Stage.CreateNew(os.path.join(here, 'linked.usda'))
ln.GetRootLayer().subLayerPaths.append('./base.usda')
ln.SetDefaultPrim(ln.GetPrimAtPath('/World'))


def link(path, kind, includes=(), excludes=(), include_root=False):
    api = UsdLux.LightAPI(ln.GetPrimAtPath(path))
    col = api.GetLightLinkCollectionAPI() if kind == 'light' else api.GetShadowLinkCollectionAPI()
    col.CreateIncludeRootAttr(include_root)
    for p in includes:
        col.CreateIncludesRel().AddTarget(p)
    for p in excludes:
        col.CreateExcludesRel().AddTarget(p)


link('/World/lights/key', 'light', includes=['/World/hero'])
link('/World/lights/rim', 'light', includes=['/World/hero'])
link('/World/lights/backdrop', 'light', includes=['/World/backdrop'])
link('/World/lights/key', 'shadow', excludes=['/World/pole'], include_root=True)
ln.Save()
print('wrote', ln.GetRootLayer().realPath)
