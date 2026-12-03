"""Shader balls: a material library on Houdini's Shader Ball.

Twelve copies of $HFS/houdini/usd/assets/shaderball (referenced in place) in a
4 x 3 grid, each with one OpenPBR material bound to its preview surface, under
an HDRI dome and a soft key. Row by row (left to right, back to front):

  gold            copper           satin aluminium     chrome
  glossy plastic  rough plastic    car paint (coat)    velvet (fuzz)
  clear glass     frosted glass    blue glass (depth)  skin (subsurface)

plus a thirteenth, small, in front: a measured-spectrum dye (a reflectance
CSV made here: a narrow-band magenta). The scene doubles as a regression
image for the material translation.

  hython examples/shaderballs/make_shaderballs.py  (writes shaderballs.usda,
                                                    dye.csv)
"""
import math
import os

from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade

here = os.path.dirname(os.path.abspath(__file__))
HFS = os.environ.get('HFS', '/opt/hfs22.0.508')
BALL = os.path.join(HFS, 'houdini/usd/assets/shaderball/shaderball.usd')
F, C = Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Color3f

# A measured-looking reflectance: low everywhere except two bands (blue and
# red), a magenta dye no RGB triple gives exactly.
with open(os.path.join(here, 'dye.csv'), 'w') as f:
    f.write('wavelength_nm,reflectance\n')
    for wl in range(380, 785, 5):
        r = 0.04 + 0.7 * math.exp(-0.5 * ((wl - 445) / 18.0) ** 2) \
            + 0.85 / (1 + math.exp(-(wl - 615) / 10.0))
        f.write('%d,%.4f\n' % (wl, min(r, 0.95)))

st = Usd.Stage.CreateNew(os.path.join(here, 'shaderballs.usda'))
UsdGeom.SetStageUpAxis(st, 'Y')
UsdGeom.SetStageMetersPerUnit(st, 1.0)
st.SetDefaultPrim(UsdGeom.Xform.Define(st, '/World').GetPrim())


def openpbr(name, **inputs):
    m = UsdShade.Material.Define(st, '/World/mtl/' + name)
    s = UsdShade.Shader.Define(st, '/World/mtl/%s/open_pbr' % name)
    s.CreateIdAttr('ND_open_pbr_surface_surfaceshader')
    for k, v in inputs.items():
        if isinstance(v, str):
            s.CreateInput(k, Sdf.ValueTypeNames.Asset).Set(v)
        elif isinstance(v, tuple):
            s.CreateInput(k, C).Set(Gf.Vec3f(*v))
        else:
            s.CreateInput(k, F).Set(v)
    s.CreateOutput('out', Sdf.ValueTypeNames.Token)
    m.CreateSurfaceOutput('mtlx').ConnectToSource(s.ConnectableAPI(), 'out')
    return m


METAL = dict(base_metalness=1.0)
GLASS = dict(transmission_weight=1.0, specular_ior=1.5)
LIBRARY = [
    ('gold', dict(METAL, base_color=(1.0, 0.77, 0.34), specular_color=(1.0, 0.95, 0.8),
                  specular_roughness=0.2)),
    ('copper', dict(METAL, base_color=(0.96, 0.58, 0.45), specular_roughness=0.25)),
    ('aluminium', dict(METAL, base_color=(0.91, 0.92, 0.92), specular_roughness=0.35)),
    ('chrome', dict(METAL, base_color=(0.75, 0.76, 0.77), specular_roughness=0.02)),
    ('plastic_glossy', dict(base_color=(0.7, 0.05, 0.04), specular_roughness=0.08)),
    ('plastic_rough', dict(base_color=(0.05, 0.2, 0.6), specular_roughness=0.6)),
    ('car_paint', dict(METAL, base_color=(0.45, 0.02, 0.05), specular_roughness=0.35,
                       coat_weight=1.0, coat_roughness=0.02)),
    ('velvet', dict(base_color=(0.25, 0.03, 0.12), specular_weight=0.0, fuzz_weight=1.0,
                    fuzz_color=(0.95, 0.5, 0.7), fuzz_roughness=0.4)),
    ('glass_clear', dict(GLASS, specular_roughness=0.0)),
    ('glass_frosted', dict(GLASS, specular_roughness=0.3)),
    ('glass_blue', dict(GLASS, specular_roughness=0.0, transmission_color=(0.2, 0.45, 0.9),
                        transmission_depth=0.05)),
    ('skin', dict(base_color=(0.8, 0.52, 0.42), specular_roughness=0.42, specular_ior=1.4,
                  subsurface_weight=1.0, subsurface_color=(0.85, 0.55, 0.45),
                  subsurface_radius=0.004, subsurface_radius_scale=(1.0, 0.38, 0.2))),
]


def ball(name, pos, scale, mat):
    xf = UsdGeom.Xform.Define(st, '/World/balls/' + name)
    xf.AddTranslateOp().Set(Gf.Vec3d(*pos))
    xf.AddRotateYOp().Set(-30)
    xf.AddScaleOp().Set(Gf.Vec3f(scale))
    p = st.DefinePrim('/World/balls/%s/asset' % name)
    p.GetReferences().AddReference(BALL)
    surf = st.OverridePrim('/World/balls/%s/asset/Geometry/PreviewSurface' % name)
    UsdShade.MaterialBindingAPI.Apply(surf).Bind(mat, UsdShade.Tokens.strongerThanDescendants)


SX, SZ = 0.8, 0.75
for k, (name, inputs) in enumerate(LIBRARY):
    r, c = divmod(k, 4)
    ball(name, ((c - 1.5) * SX, 0, (r - 1) * SZ), 1.0, openpbr(name, **inputs))
ball('dye', (0, 0, 1.2), 0.6, openpbr('dye', base_color=(0.5, 0.1, 0.5), specular_roughness=0.3,
                                      **{'pbrt:reflectanceSpectrum': './dye.csv'}))

floor = UsdGeom.Mesh.Define(st, '/World/floor')
floor.GetPointsAttr().Set([(-8, 0, -8), (8, 0, -8), (8, 0, 8), (-8, 0, 8)])
floor.GetFaceVertexCountsAttr().Set([4])
floor.GetFaceVertexIndicesAttr().Set([0, 3, 2, 1])
floor.GetSubdivisionSchemeAttr().Set('none')
UsdShade.MaterialBindingAPI.Apply(floor.GetPrim()).Bind(
    openpbr('floor', base_color=(0.18, 0.18, 0.18), specular_roughness=0.5))

dome = UsdLux.DomeLight.Define(st, '/World/lights/dome')
dome.CreateTextureFileAttr('./garage.exr')
dome.CreateIntensityAttr(0.7)
UsdGeom.Xformable(dome).AddRotateYOp().Set(120)
key = UsdLux.RectLight.Define(st, '/World/lights/key')
key.CreateWidthAttr(2.0)
key.CreateHeightAttr(1.2)
key.CreateIntensityAttr(3)
UsdGeom.Xformable(key).AddTransformOp().Set(
    Gf.Matrix4d().SetLookAt(Gf.Vec3d(-2.0, 2.2, 2.2), Gf.Vec3d(0, 0.2, 0), Gf.Vec3d(0, 1, 0)).GetInverse())

cam = UsdGeom.Camera.Define(st, '/World/cam')
cam.CreateFocalLengthAttr(0.5)
cam.CreateHorizontalApertureAttr(0.36)
cam.CreateVerticalApertureAttr(0.2025)
cam.CreateFStopAttr(0)
UsdGeom.Xformable(cam).AddTransformOp().Set(
    Gf.Matrix4d().SetLookAt(Gf.Vec3d(0, 2.3, 4.4), Gf.Vec3d(0, 0.12, 0.15), Gf.Vec3d(0, 1, 0)).GetInverse())
rs = UsdRender.Settings.Define(st, '/Render/shaderballs')
rs.CreateCameraRel().SetTargets(['/World/cam'])
rs.CreateResolutionAttr(Gf.Vec2i(1600, 900))
rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(256)
rs.GetPrim().CreateAttribute('pbrt:maxDepth', Sdf.ValueTypeNames.Int).Set(24)
st.Save()
print('wrote', st.GetRootLayer().realPath)
