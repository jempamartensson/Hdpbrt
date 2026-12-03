"""Transmission showcase: five kinds of see-through material on a checker
floor, lit by an HDRI.

Left to right: clear glass, frosted glass, coloured glass whose colour
deepens with thickness (two sizes), opalescent glass (a scattering interior)
and a soap bubble (thin wall with a thin film). All OpenPBR.

The HDRI is Houdini's skylit_garage (CC0, HDRI Haven), converted from the
install's .rat by render.sh to garage.exr next to this file.

  hython examples/transmission/make_transmission.py   (writes transmission.usda)
"""
import os

from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade

here = os.path.dirname(os.path.abspath(__file__))
F, C = Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Color3f

st = Usd.Stage.CreateNew(os.path.join(here, 'transmission.usda'))
UsdGeom.SetStageUpAxis(st, 'Y')
UsdGeom.SetStageMetersPerUnit(st, 1.0)
world = UsdGeom.Xform.Define(st, '/World')
st.SetDefaultPrim(world.GetPrim())


def openpbr(name, **inputs):
    m = UsdShade.Material.Define(st, '/World/mtl/' + name)
    s = UsdShade.Shader.Define(st, '/World/mtl/%s/open_pbr' % name)
    s.CreateIdAttr('ND_open_pbr_surface_surfaceshader')
    for k, v in inputs.items():
        if isinstance(v, tuple):
            s.CreateInput(k, C).Set(Gf.Vec3f(*v))
        else:
            s.CreateInput(k, F).Set(v)
    s.CreateOutput('out', Sdf.ValueTypeNames.Token)
    m.CreateSurfaceOutput('mtlx').ConnectToSource(s.ConnectableAPI(), 'out')
    return m


def sphere(name, centre, r, mat):
    sp = UsdGeom.Sphere.Define(st, '/World/objects/' + name)
    sp.CreateRadiusAttr(r)
    sp.AddTranslateOp().Set(Gf.Vec3d(*centre))
    UsdShade.MaterialBindingAPI.Apply(sp.GetPrim()).Bind(mat)


GLASS = dict(transmission_weight=1.0, specular_ior=1.5, specular_roughness=0.0)
clear = openpbr('clear', **GLASS)
frosted = openpbr('frosted', **dict(GLASS, specular_roughness=0.3))
# Bottle green: transmission_color is the colour after transmission_depth
# (3 cm) of glass. Thicker glass is deeper (Beer-Lambert), thinner paler.
green = openpbr('green', **GLASS, transmission_color=(0.25, 0.6, 0.35), transmission_depth=0.03)
# Opal: the interior scatters, blue more than red; it looks blue-white where
# light bounces back out and orange where light comes through it.
# transmission_color is what is left after transmission_depth, scattering
# included: about exp(-scatter) leaves (almost) no absorption. A brighter
# colour would make red absorb (MaterialX's conversion shifts absorption to
# keep every channel >= 0) and the opal would turn plain blue.
opal = openpbr('opal', **GLASS, transmission_color=(0.78, 0.7, 0.55), transmission_depth=0.03,
               transmission_scatter=(0.25, 0.35, 0.6))
# Soap bubble: a thin wall (no refraction) with a 500 nm soap film. The film
# lies on the specular layer, so specular_ior is what is under the film: air
# (1.0) for a bubble. With 1.33 there the film would merge into the surface and
# show no colours.
bubble = openpbr('bubble', transmission_weight=1.0, specular_ior=1.0, specular_roughness=0.0,
                 geometry_thin_walled=1.0, thin_film_weight=1.0, thin_film_thickness=0.5,
                 thin_film_ior=1.33)

R, DX = 0.08, 0.2
sphere('clear', (-2 * DX, R, 0), R, clear)
sphere('frosted', (-DX, R, 0), R, frosted)
sphere('green', (-0.03, R, -0.02), R, green)
sphere('green_small', (0.075, 0.035, 0.06), 0.035, green)
sphere('opal', (DX + 0.01, R, 0), R, opal)
sphere('bubble', (2 * DX + 0.01, 0.2, -0.05), 0.07, bubble)

# Checker floor: 4 cm tiles, light and dark as two meshes.
N, T = 100, 0.04
pts, light_faces, dark_faces = [], [], []
for j in range(N + 1):
    for i in range(N + 1):
        pts.append(((i - N / 2) * T, 0.0, (j - N * 0.6) * T))
for j in range(N):
    for i in range(N):
        a = j * (N + 1) + i
        (light_faces if (i + j) % 2 else dark_faces).append([a, a + N + 1, a + N + 2, a + 1])
for name, faces, col in [('floor_light', light_faces, (0.55, 0.55, 0.53)),
                         ('floor_dark', dark_faces, (0.06, 0.06, 0.065))]:
    m = UsdGeom.Mesh.Define(st, '/World/' + name)
    m.GetPointsAttr().Set(pts)
    m.GetFaceVertexCountsAttr().Set([4] * len(faces))
    m.GetFaceVertexIndicesAttr().Set([i for f in faces for i in f])
    m.GetSubdivisionSchemeAttr().Set('none')
    UsdShade.MaterialBindingAPI.Apply(m.GetPrim()).Bind(
        openpbr(name, base_color=col, specular_roughness=0.5))

# A soft box front right: its reflection in the bubble shows the film colours.
key = UsdLux.RectLight.Define(st, '/World/lights/softbox')
key.CreateWidthAttr(0.8)
key.CreateHeightAttr(0.5)
key.CreateIntensityAttr(8)
m = Gf.Matrix4d().SetLookAt(Gf.Vec3d(1.1, 0.7, 0.9), Gf.Vec3d(0.3, 0.1, 0), Gf.Vec3d(0, 1, 0))
UsdGeom.Xformable(key).AddTransformOp().Set(m.GetInverse())

dome = UsdLux.DomeLight.Define(st, '/World/lights/dome')
dome.CreateTextureFileAttr('./garage.exr')
dome.CreateIntensityAttr(1.0)
UsdGeom.Xformable(dome).AddRotateYOp().Set(150)

cam = UsdGeom.Camera.Define(st, '/World/cam')
cam.CreateFocalLengthAttr(0.5)          # 50 mm (tenths of a scene unit, USD spec)
cam.CreateHorizontalApertureAttr(0.36)
cam.CreateVerticalApertureAttr(0.2025)
cam.CreateFStopAttr(0)
eye, target = Gf.Vec3d(0, 0.34, 1.65), Gf.Vec3d(0, 0.07, 0)
UsdGeom.Xformable(cam).AddTransformOp().Set(
    Gf.Matrix4d().SetLookAt(eye, target, Gf.Vec3d(0, 1, 0)).GetInverse())

rs = UsdRender.Settings.Define(st, '/Render/transmission')
rs.CreateCameraRel().SetTargets(['/World/cam'])
rs.CreateResolutionAttr(Gf.Vec2i(1280, 720))
rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(256)
rs.GetPrim().CreateAttribute('pbrt:maxDepth', Sdf.ValueTypeNames.Int).Set(32)
st.Save()
print('wrote', st.GetRootLayer().realPath)
