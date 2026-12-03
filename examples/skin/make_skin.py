"""Skin showcase: subsurface scattering on Houdini's Template Head.

Two copies of the head under the same lights: left with OpenPBR subsurface
skin, right the same material with subsurface off. A strong light behind the
heads shows light passing through the ears. The head is referenced from the
Houdini install ($HFS/houdini/usd/assets/templatehead), not copied.

  hython examples/skin/make_skin.py      (writes examples/skin/skin.usda)
"""
import os

from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade

here = os.path.dirname(os.path.abspath(__file__))
HFS = os.environ.get('HFS', '/opt/hfs22.0.508')
HEAD = os.path.join(HFS, 'houdini/usd/assets/templatehead/templatehead.usd')

st = Usd.Stage.CreateNew(os.path.join(here, 'skin.usda'))
UsdGeom.SetStageUpAxis(st, 'Y')
UsdGeom.SetStageMetersPerUnit(st, 1.0)
world = UsdGeom.Xform.Define(st, '/World')
st.SetDefaultPrim(world.GetPrim())


def skin(path, sss):
    """OpenPBR skin. Scatter distances per channel (red travels furthest),
    in metres: about 4 / 1.5 / 0.8 mm, measured human skin's order of
    magnitude."""
    m = UsdShade.Material.Define(st, path)
    s = UsdShade.Shader.Define(st, path + '/open_pbr')
    s.CreateIdAttr('ND_open_pbr_surface_surfaceshader')
    f, c = Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Color3f
    s.CreateInput('base_color', c).Set(Gf.Vec3f(0.80, 0.52, 0.42))
    s.CreateInput('specular_roughness', f).Set(0.42)
    s.CreateInput('specular_ior', f).Set(1.4)
    s.CreateInput('subsurface_weight', f).Set(1.0 if sss else 0.0)
    s.CreateInput('subsurface_color', c).Set(Gf.Vec3f(0.85, 0.55, 0.45))
    s.CreateInput('subsurface_radius', f).Set(0.004)
    s.CreateInput('subsurface_radius_scale', c).Set(Gf.Vec3f(1.0, 0.38, 0.2))
    s.CreateInput('subsurface_scatter_anisotropy', f).Set(0.0)
    s.CreateOutput('out', Sdf.ValueTypeNames.Token)
    m.CreateSurfaceOutput('mtlx').ConnectToSource(s.ConnectableAPI(), 'out')
    return m


def head(name, x, mat):
    xf = UsdGeom.Xform.Define(st, '/World/' + name)
    xf.AddTranslateOp().Set(Gf.Vec3d(x, 0, 0))
    xf.AddRotateYOp().Set(-35)
    h = st.DefinePrim('/World/%s/head' % name)
    h.GetReferences().AddReference(HEAD)
    # The asset is a plain quad cage (no normals): render it as a subdivision
    # surface, as Houdini's viewport shows it.
    shape = st.OverridePrim('/World/%s/head/geo/shape' % name)
    shape.CreateAttribute('subdivisionScheme', Sdf.ValueTypeNames.Token,
                          variability=Sdf.VariabilityUniform).Set('catmullClark')
    UsdShade.MaterialBindingAPI.Apply(shape).Bind(mat)


head('head_sss', -0.14, skin('/World/mtl/skin', True))
head('head_nosss', 0.14, skin('/World/mtl/skin_nosss', False))

# Backdrop: a dark grey card behind the heads.
bd = UsdGeom.Mesh.Define(st, '/World/backdrop')
bd.GetPointsAttr().Set([(-2, -0.5, -0.9), (2, -0.5, -0.9), (2, 1.5, -0.9), (-2, 1.5, -0.9)])
bd.GetFaceVertexCountsAttr().Set([4])
bd.GetFaceVertexIndicesAttr().Set([0, 1, 2, 3])
bd.GetSubdivisionSchemeAttr().Set('none')
bdm = UsdShade.Material.Define(st, '/World/mtl/backdrop')
bds = UsdShade.Shader.Define(st, '/World/mtl/backdrop/open_pbr')
bds.CreateIdAttr('ND_open_pbr_surface_surfaceshader')
bds.CreateInput('base_color', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0.04, 0.04, 0.045))
bds.CreateInput('specular_weight', Sdf.ValueTypeNames.Float).Set(0.0)
bds.CreateOutput('out', Sdf.ValueTypeNames.Token)
bdm.CreateSurfaceOutput('mtlx').ConnectToSource(bds.ConnectableAPI(), 'out')
UsdShade.MaterialBindingAPI.Apply(bd.GetPrim()).Bind(bdm)


def aim(xf, eye, target):
    """Point a light's -z at target."""
    m = Gf.Matrix4d().SetLookAt(Gf.Vec3d(*eye), Gf.Vec3d(*target), Gf.Vec3d(0, 1, 0))
    xf.AddTransformOp().Set(m.GetInverse())


# Key: a soft box front left. Back light: a small strong one behind, at ear
# height, so light shines through the ears. Dim dome for fill.
key = UsdLux.RectLight.Define(st, '/World/lights/key')
key.CreateWidthAttr(0.5)
key.CreateHeightAttr(0.5)
key.CreateIntensityAttr(6)
key.CreateColorTemperatureAttr(5200)
key.CreateEnableColorTemperatureAttr(True)
aim(UsdGeom.Xformable(key), (-0.7, 0.55, 0.9), (0, 0.2, 0))
back = UsdLux.RectLight.Define(st, '/World/lights/back')
back.CreateWidthAttr(0.12)
back.CreateHeightAttr(0.12)
back.CreateIntensityAttr(400)
back.CreateColorTemperatureAttr(4500)
back.CreateEnableColorTemperatureAttr(True)
aim(UsdGeom.Xformable(back), (0.25, 0.2, -0.55), (0, 0.2, 0))
dome = UsdLux.DomeLight.Define(st, '/World/lights/dome')
dome.CreateIntensityAttr(0.04)

cam = UsdGeom.Camera.Define(st, '/World/cam')
cam.CreateFocalLengthAttr(0.5)          # 50 mm (tenths of a scene unit, USD spec)
cam.CreateHorizontalApertureAttr(0.36)
cam.CreateVerticalApertureAttr(0.2025)
cam.CreateFStopAttr(0)
eye, target = Gf.Vec3d(0.05, 0.24, 0.95), Gf.Vec3d(0, 0.19, 0)
UsdGeom.Xformable(cam).AddTransformOp().Set(
    Gf.Matrix4d().SetLookAt(eye, target, Gf.Vec3d(0, 1, 0)).GetInverse())

rs = UsdRender.Settings.Define(st, '/Render/skin')
rs.CreateCameraRel().SetTargets(['/World/cam'])
rs.CreateResolutionAttr(Gf.Vec2i(1280, 720))
rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(256)
rs.GetPrim().CreateAttribute('pbrt:maxDepth', Sdf.ValueTypeNames.Int).Set(8)
st.Save()
print('wrote', st.GetRootLayer().realPath)
