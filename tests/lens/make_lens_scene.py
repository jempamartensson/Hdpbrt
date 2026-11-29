# hython make_lens_scene.py out.usda lensfile [fstop] [aperture-shape]
# A camera that renders through a real lens (camera attribute pbrt:lensFile,
# GPUPLAN L6.5): a 50 mm-class lens at the given f-stop focused on the red
# sphere at 2 m, checkerboard ground (edges for colour fringing), a mirror
# sphere, small bright lights behind (bokeh). Scene units: meters.
import sys
from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade

out, lens = sys.argv[1], sys.argv[2]
fstop = float(sys.argv[3]) if len(sys.argv) > 3 else 2.8
shape = sys.argv[4] if len(sys.argv) > 4 else 'circular'
stage = Usd.Stage.CreateNew(out)
UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.y)
UsdGeom.SetStageMetersPerUnit(stage, 1.0)
UsdGeom.Xform.Define(stage, '/World')

n = 16  # checkerboard: two meshes with constant colours
for parity, col in ((0, (0.04, 0.04, 0.04)), (1, (0.85, 0.85, 0.85))):
    pts, counts, idx = [], [], []
    for j in range(n):
        for i in range(n):
            if (i + j) % 2 != parity:
                continue
            x0, z0, d = -6 + 12.0 * i / n, -8 + 12.0 * j / n, 12.0 / n
            b = len(pts)
            pts += [(x0, 0, z0), (x0 + d, 0, z0), (x0 + d, 0, z0 + d), (x0, 0, z0 + d)]
            counts.append(4); idx += [b, b + 3, b + 2, b + 1]
    m = UsdGeom.Mesh.Define(stage, '/World/ground%d' % parity)
    m.CreatePointsAttr(pts); m.CreateFaceVertexCountsAttr(counts); m.CreateFaceVertexIndicesAttr(idx)
    m.CreateDisplayColorAttr([col])
for name, pos, r, col in (('red', (0, 0.35, 0), 0.35, (0.8, 0.1, 0.08)), ('blue', (-1.0, 0.3, -1.5), 0.3, (0.1, 0.2, 0.8))):
    s = UsdGeom.Sphere.Define(stage, '/World/' + name); s.CreateRadiusAttr(r)
    UsdGeom.XformCommonAPI(s).SetTranslate(pos); s.CreateDisplayColorAttr([col])
glow = UsdShade.Material.Define(stage, '/World/glow')  # small emitters far behind: bokeh
sd = UsdShade.Shader.Define(stage, '/World/glow/pbs'); sd.CreateIdAttr('UsdPreviewSurface')
sd.CreateInput('diffuseColor', Sdf.ValueTypeNames.Color3f).Set((0, 0, 0))
sd.CreateInput('emissiveColor', Sdf.ValueTypeNames.Color3f).Set((40.0, 30.0, 12.0))
glow.CreateSurfaceOutput().ConnectToSource(sd.ConnectableAPI(), 'surface')
for k in range(5):
    b = UsdGeom.Sphere.Define(stage, '/World/bulb%d' % k); b.CreateRadiusAttr(0.03)
    UsdGeom.XformCommonAPI(b).SetTranslate((-1.6 + 0.8 * k, 1.6, -6))
    UsdShade.MaterialBindingAPI.Apply(b.GetPrim()).Bind(glow)
sun = UsdLux.DistantLight.Define(stage, '/World/sun'); sun.CreateIntensityAttr(2.0)
UsdGeom.XformCommonAPI(sun).SetRotate((-50, 30, 0))
UsdLux.DomeLight.Define(stage, '/World/sky').CreateIntensityAttr(0.3)

cam = UsdGeom.Camera.Define(stage, '/World/cam')
# USD lens units are tenths of a scene unit: in this meters scene a 50 mm lens on
# 36 x 24 mm film is 0.5 / 0.36 / 0.24
cam.CreateFocalLengthAttr(0.5); cam.CreateHorizontalApertureAttr(0.36); cam.CreateVerticalApertureAttr(0.24)
cam.CreateFStopAttr(fstop); cam.CreateFocusDistanceAttr(2.0)
UsdGeom.XformCommonAPI(cam).SetTranslate((0, 0.5, 2.0))
cam.GetPrim().CreateAttribute('pbrt:lensFile', Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath(lens))
cam.GetPrim().CreateAttribute('pbrt:apertureShape', Sdf.ValueTypeNames.String).Set(shape)
rs = UsdRender.Settings.Define(stage, '/Render/settings')
rs.CreateResolutionAttr(Gf.Vec2i(600, 400)); rs.CreateCameraRel().SetTargets(['/World/cam'])
stage.SetMetadata('renderSettingsPrimPath', '/Render/settings')
stage.GetRootLayer().Save()
print('wrote', out)
