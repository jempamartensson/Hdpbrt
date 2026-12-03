"""Film emulation showcase: a dusk still life shot digitally and on film.

A table with coloured balls (and one skin-toned) in front of a row of small,
very bright bulbs, in a dim blue room: the bulbs' highlights show halation,
the dark corners grain, the colours the stock's dyes.

Two cameras at the same spot:
  /Render/digital  CIE 1931 observer (an ordinary digital render)
  /Render/film     pbrt:sensor film, pbrt:filmStock punkray_synthetic_negative:
                   the image holds the negative's three layer exposures, which
                   tools/filmsim/filmsim.py develops (halation, MTF, curves,
                   grain, printing on punkray_synthetic_print, projection).
Only the synthetic stocks shipped in data/film are used.

  hython examples/film/make_film.py     (writes film.usda)
"""
import os

from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade

here = os.path.dirname(os.path.abspath(__file__))
F, C = Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Color3f

st = Usd.Stage.CreateNew(os.path.join(here, 'film.usda'))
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


def quad(path, pts, mat):
    q = UsdGeom.Mesh.Define(st, path)
    q.GetPointsAttr().Set(pts)
    q.GetFaceVertexCountsAttr().Set([4])
    q.GetFaceVertexIndicesAttr().Set([0, 1, 2, 3])
    q.GetSubdivisionSchemeAttr().Set('none')
    UsdShade.MaterialBindingAPI.Apply(q.GetPrim()).Bind(mat)


def ball(name, pos, r, mat):
    s = UsdGeom.Sphere.Define(st, '/World/' + name)
    s.CreateRadiusAttr(r)
    s.AddTranslateOp().Set(Gf.Vec3d(*pos))
    UsdShade.MaterialBindingAPI.Apply(s.GetPrim()).Bind(mat)


# Room: table top, back wall.
quad('/World/table', [(-4, 0, -1.5), (-4, 0, 2.5), (4, 0, 2.5), (4, 0, -1.5)],
     openpbr('table', base_color=(0.22, 0.13, 0.08), specular_roughness=0.4))
quad('/World/wall', [(-4, -1, -1.5), (4, -1, -1.5), (4, 3, -1.5), (-4, 3, -1.5)],
     openpbr('wall', base_color=(0.12, 0.13, 0.15), specular_weight=0.0))

# Still life.
ball('red', (-0.32, 0.09, 0.05), 0.09, openpbr('red', base_color=(0.7, 0.04, 0.03), specular_roughness=0.25))
ball('yellow', (-0.1, 0.06, 0.2), 0.06, openpbr('yellow', base_color=(0.8, 0.55, 0.03), specular_roughness=0.3))
ball('skin', (0.1, 0.1, 0.02), 0.1, openpbr('skin', base_color=(0.62, 0.4, 0.3), specular_roughness=0.45))
ball('blue', (0.33, 0.07, 0.18), 0.07, openpbr('blue', base_color=(0.04, 0.12, 0.55), specular_roughness=0.2))
ball('green', (0.5, 0.05, -0.05), 0.05, openpbr('green', base_color=(0.06, 0.4, 0.1), specular_roughness=0.3))
ball('chrome', (-0.5, 0.06, 0.25), 0.06, openpbr('chrome', base_color=(0.9, 0.9, 0.9), base_metalness=1.0,
                                                 specular_roughness=0.05))

# A row of small, very bright tungsten bulbs on the far wall: sphere lights
# with a real 2700 K black-body spectrum (pbrt:spectrum blackbody), seen by the
# camera. An RGB emission colour would only match tungsten for the CIE
# observer: the film's layers see a different spectrum (metamerism), and an
# orange RGB just off the black-body curve read pink-neutral on the
# tungsten stock, turning the bulb-lit wall blue.
for k in range(11):
    b = UsdLux.SphereLight.Define(st, '/World/bulbs/b%02d' % k)
    b.CreateRadiusAttr(0.012)
    b.CreateIntensityAttr(282)   # nits: the luminance of the earlier emissive bulbs
    b.CreateColorTemperatureAttr(2700)
    b.CreateEnableColorTemperatureAttr(True)
    b.GetPrim().CreateAttribute('pbrt:spectrum', Sdf.ValueTypeNames.Token, custom=True).Set('blackbody')
    b.GetPrim().CreateAttribute('visibleInPrimaryRay', Sdf.ValueTypeNames.Bool, custom=True).Set(True)
    x = -1.0 + 0.2 * k
    b.AddTranslateOp().Set(Gf.Vec3d(x, 0.75 - 0.12 * (x / 1.0) ** 2, -1.4))

# Key: a warm lamp from the right; fill: the dim blue dusk through a window.
key = UsdLux.SphereLight.Define(st, '/World/lights/key')
key.CreateRadiusAttr(0.08)
key.CreateIntensityAttr(20)
key.CreateColorTemperatureAttr(3000)
key.CreateEnableColorTemperatureAttr(True)
key.GetPrim().CreateAttribute('pbrt:spectrum', Sdf.ValueTypeNames.Token, custom=True).Set('blackbody')
key.AddTranslateOp().Set(Gf.Vec3d(0.9, 0.6, 0.6))
fill = UsdLux.DomeLight.Define(st, '/World/lights/dusk')
fill.CreateIntensityAttr(0.08)
fill.CreateColorAttr(Gf.Vec3f(0.4, 0.5, 0.9))

for name, attrs in [('digital', {'pbrt:sensor': 'cie1931'}),
                    ('film', {'pbrt:sensor': 'film', 'pbrt:filmStock': 'punkray_synthetic_negative'})]:
    cam = UsdGeom.Camera.Define(st, '/World/cam_' + name)
    cam.CreateFocalLengthAttr(0.5)
    cam.CreateHorizontalApertureAttr(0.36)
    cam.CreateVerticalApertureAttr(0.24)
    cam.CreateFStopAttr(0)
    UsdGeom.Xformable(cam).AddTransformOp().Set(
        Gf.Matrix4d().SetLookAt(Gf.Vec3d(0, 0.3, 1.55), Gf.Vec3d(0, 0.22, 0),
                                Gf.Vec3d(0, 1, 0)).GetInverse())
    for k, v in attrs.items():
        t = Sdf.ValueTypeNames.Token if k == 'pbrt:sensor' else Sdf.ValueTypeNames.String
        cam.GetPrim().CreateAttribute(k, t).Set(v)
    rs = UsdRender.Settings.Define(st, '/Render/' + name)
    rs.CreateCameraRel().SetTargets(['/World/cam_' + name])
    rs.CreateResolutionAttr(Gf.Vec2i(960, 640))
    rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(256)
st.Save()
print('wrote', st.GetRootLayer().realPath)
