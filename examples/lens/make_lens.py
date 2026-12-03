"""Lens and bokeh showcase: a thin lens against a real double-Gauss lens.

Houdini's rubber toy (referenced from the install) in focus on a table, a
string of small bright bulbs far behind it, out of focus. Four cameras at the
same spot, 50 mm, focused on the toy:

  /Render/thin       USD's thin lens at f/2: round, even bokeh everywhere
  /Render/dgauss     the double-Gauss f/2 (dgauss50.dat, made from
                     dgauss50.csv by tools/lens/prescription2pbrt.py): bokeh
                     turns into cat's eyes toward the frame edges (the lens
                     barrel cuts the off-axis beams), corners darken
                     (vignetting), the image has the lens's own distortion
  /Render/pentagon   the same lens at f/2.8 with a five-bladed aperture
  /Render/star       ... with a star-shaped aperture

  hython examples/lens/make_lens.py     (writes lens.usda; needs dgauss50.dat)
"""
import math
import os

from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade

here = os.path.dirname(os.path.abspath(__file__))
HFS = os.environ.get('HFS', '/opt/hfs22.0.508')
TOY = os.path.join(HFS, 'houdini/usd/assets/rubbertoy/rubbertoy.usd')
F, C = Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Color3f

st = Usd.Stage.CreateNew(os.path.join(here, 'lens.usda'))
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


# The toy: 2 units wide in its file, scaled to about 24 cm.
toy = UsdGeom.Xform.Define(st, '/World/toy')
toy.AddTranslateOp().Set(Gf.Vec3d(0, 0.032, 0))
toy.AddRotateYOp().Set(-25)
toy.AddScaleOp().Set(Gf.Vec3f(0.12))
st.DefinePrim('/World/toy/asset').GetReferences().AddReference(TOY)
# The asset's own material reads its textures from opdef: paths (inside a
# Houdini asset definition), which Punk Ray can't open yet: a glossy orange
# rubber instead, bound over the asset's.
UsdShade.MaterialBindingAPI.Apply(toy.GetPrim()).Bind(
    openpbr('rubber', base_color=(0.85, 0.42, 0.06), specular_roughness=0.3),
    UsdShade.Tokens.strongerThanDescendants)

table = UsdGeom.Mesh.Define(st, '/World/table')
table.GetPointsAttr().Set([(-3, 0, -8), (3, 0, -8), (3, 0, 1.5), (-3, 0, 1.5)])
table.GetFaceVertexCountsAttr().Set([4])
table.GetFaceVertexIndicesAttr().Set([0, 3, 2, 1])
table.GetSubdivisionSchemeAttr().Set('none')
UsdShade.MaterialBindingAPI.Apply(table.GetPrim()).Bind(
    openpbr('table', base_color=(0.3, 0.2, 0.14), specular_roughness=0.35))

# Bulbs: small emissive spheres strung across the background, 5-6 m away,
# reaching the frame edges (where the real lens's bokeh changes shape).
bulb = openpbr('bulb', base_color=(0.0, 0.0, 0.0), specular_weight=0.0,
               emission_luminance=25.0, emission_color=(1.0, 0.75, 0.45))
NU, NV = 12, 6
bp, bi = [], []
for j in range(NV + 1):
    th = math.pi * j / NV
    for i in range(NU):
        ph = 2 * math.pi * i / NU
        bp.append((0.015 * math.sin(th) * math.cos(ph), 0.015 * math.cos(th),
                   -0.015 * math.sin(th) * math.sin(ph)))
for j in range(NV):
    for i in range(NU):
        a0, b0 = j * NU + i, j * NU + (i + 1) % NU
        bi += [a0, a0 + NU, b0 + NU, b0]
k = 0
for row, (y0, z) in enumerate([(0.55, -5.0), (1.25, -6.0)]):
    for i in range(15):
        x = -2.8 + 0.4 * i + 0.2 * row
        m = UsdGeom.Mesh.Define(st, '/World/bulbs/b%02d' % k)
        m.GetPointsAttr().Set(bp)
        m.GetFaceVertexCountsAttr().Set([4] * (NU * NV))
        m.GetFaceVertexIndicesAttr().Set(bi)
        m.GetSubdivisionSchemeAttr().Set('catmullClark')
        m.AddTranslateOp().Set(Gf.Vec3d(x, y0 + 0.25 * math.cos(x * 1.3), z))
        UsdShade.MaterialBindingAPI.Apply(m.GetPrim()).Bind(bulb)
        k += 1

key = UsdLux.RectLight.Define(st, '/World/lights/key')
key.CreateWidthAttr(0.6)
key.CreateHeightAttr(0.6)
key.CreateIntensityAttr(6)
key.CreateColorTemperatureAttr(5000)
key.CreateEnableColorTemperatureAttr(True)
UsdGeom.Xformable(key).AddTransformOp().Set(
    Gf.Matrix4d().SetLookAt(Gf.Vec3d(-0.8, 0.9, 0.8), Gf.Vec3d(0, 0.1, 0), Gf.Vec3d(0, 1, 0)).GetInverse())
UsdLux.DomeLight.Define(st, '/World/lights/dusk').CreateIntensityAttr(0.03)

EYE, TARGET = Gf.Vec3d(0.0, 0.16, 0.74), Gf.Vec3d(0.0, 0.135, 0)
FOCUS = (EYE - Gf.Vec3d(0, 0.1, 0)).GetLength()
LENS = Sdf.AssetPath('./dgauss50.dat')
CAMERAS = [('thin', 2.0, None, None), ('dgauss', 2.0, LENS, 'circular'),
           ('pentagon', 2.8, LENS, 'pentagon'), ('star', 2.8, LENS, 'star')]
for name, fstop, lens, shape in CAMERAS:
    cam = UsdGeom.Camera.Define(st, '/World/cam_' + name)
    cam.CreateFocalLengthAttr(0.5)          # 50 mm on 36 x 24 mm (tenths of a scene unit)
    cam.CreateHorizontalApertureAttr(0.36)
    cam.CreateVerticalApertureAttr(0.24)
    cam.CreateFStopAttr(fstop)
    cam.CreateFocusDistanceAttr(FOCUS)
    UsdGeom.Xformable(cam).AddTransformOp().Set(
        Gf.Matrix4d().SetLookAt(EYE, TARGET, Gf.Vec3d(0, 1, 0)).GetInverse())
    if lens:
        cam.GetPrim().CreateAttribute('pbrt:lensFile', Sdf.ValueTypeNames.Asset).Set(lens)
        cam.GetPrim().CreateAttribute('pbrt:apertureShape', Sdf.ValueTypeNames.String).Set(shape)
    rs = UsdRender.Settings.Define(st, '/Render/' + name)
    rs.CreateCameraRel().SetTargets(['/World/cam_' + name])
    rs.CreateResolutionAttr(Gf.Vec2i(720, 480))
    rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(256)
st.Save()
print('wrote', st.GetRootLayer().realPath)
