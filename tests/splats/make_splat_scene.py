# hython make_splat_scene.py out.usda [--splats-only]
# A synthetic 3D Gaussian splat capture (UsdVolParticleField3DGaussianSplat,
# written with UsdVol's API) with CG: a ground plane lit by a distant light (the
# splats shadow it), and a mirror sphere (reflects them). GPUPLAN L5 tests.
import math, random, sys
from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade, UsdVol, Vt

out = sys.argv[1]
splats_only = '--splats-only' in sys.argv[2:]  # no CG or lights (hdParticleField comparison)
stage = Usd.Stage.CreateNew(out)
UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.y)
UsdGeom.SetStageMetersPerUnit(stage, 1.0)
world = UsdGeom.Xform.Define(stage, '/World')

# Splats: a shell of radius 1 around (0, 1.2, 0), hue around the sphere, degree 1
# SH so the color shifts with the view direction.
rng = random.Random(7)
n = 20000
C0 = 0.28209479177387814
pos, rot, scl, opa, sh = [], [], [], [], []
for i in range(n):
    z = rng.uniform(-1, 1); phi = rng.uniform(0, 2 * math.pi); r = math.sqrt(1 - z * z)
    p = Gf.Vec3f(r * math.cos(phi), z, r * math.sin(phi))
    pos.append(Gf.Vec3f(0, 1.2, 0) + p)
    # flat discs tangent to the shell
    n_ = Gf.Vec3d(p).GetNormalized()
    q = Gf.Rotation(Gf.Vec3d(0, 0, 1), n_).GetQuat()
    rot.append(Gf.Quatf(q.GetReal(), Gf.Vec3f(q.GetImaginary())))
    scl.append(Gf.Vec3f(0.035, 0.035, 0.004))
    opa.append(0.8)
    h = phi / (2 * math.pi)
    rgb = [0.5 + 0.4 * math.cos(2 * math.pi * (h + k / 3.0)) for k in range(3)]
    sh.append(Gf.Vec3f(*[(c - 0.5) / C0 for c in rgb]))
    sh.append(Gf.Vec3f(0, 0, 0))
    sh.append(Gf.Vec3f(0.25, 0.25, 0.25))   # brighter seen along +z... (z term)
    sh.append(Gf.Vec3f(0, 0, 0))
gs = UsdVol.ParticleField3DGaussianSplat.Define(stage, '/World/capture')
gs.CreatePositionsAttr(Vt.Vec3fArray(pos))
gs.CreateOrientationsAttr(Vt.QuatfArray(rot))
gs.CreateScalesAttr(Vt.Vec3fArray(scl))
gs.CreateOpacitiesAttr(Vt.FloatArray(opa))
gs.CreateRadianceSphericalHarmonicsDegreeAttr(1)
gs.CreateRadianceSphericalHarmonicsCoefficientsAttr(Vt.Vec3fArray(sh))
gs.CreateExtentAttr(Vt.Vec3fArray([Gf.Vec3f(-1.2, 0.0, -1.2), Gf.Vec3f(1.2, 2.4, 1.2)]))

# CG: ground, mirror sphere, sun
if not splats_only:
    ground = UsdGeom.Mesh.Define(stage, '/World/ground')
    ground.CreatePointsAttr([(-6, 0, -6), (6, 0, -6), (6, 0, 6), (-6, 0, 6)])
    ground.CreateFaceVertexCountsAttr([4]); ground.CreateFaceVertexIndicesAttr([0, 3, 2, 1])
    ground.CreateDisplayColorAttr([(0.6, 0.6, 0.6)])
    ball = UsdGeom.Sphere.Define(stage, '/World/mirror'); ball.CreateRadiusAttr(0.6)
    UsdGeom.XformCommonAPI(ball).SetTranslate((1.9, 0.6, 0.6))
    mtl = UsdShade.Material.Define(stage, '/World/mirrorMtl')
    sd = UsdShade.Shader.Define(stage, '/World/mirrorMtl/pbs')
    sd.CreateIdAttr('UsdPreviewSurface')
    sd.CreateInput('diffuseColor', Sdf.ValueTypeNames.Color3f).Set((0.9, 0.9, 0.9))
    sd.CreateInput('metallic', Sdf.ValueTypeNames.Float).Set(1.0)
    sd.CreateInput('roughness', Sdf.ValueTypeNames.Float).Set(0.0)
    mtl.CreateSurfaceOutput().ConnectToSource(sd.ConnectableAPI(), 'surface')
    UsdShade.MaterialBindingAPI.Apply(ball.GetPrim()).Bind(mtl)
    sun = UsdLux.DistantLight.Define(stage, '/World/sun')
    sun.CreateIntensityAttr(2.0); sun.CreateAngleAttr(1.0)
    UsdGeom.XformCommonAPI(sun).SetRotate((-60, 30, 0))
    dome = UsdLux.DomeLight.Define(stage, '/World/sky'); dome.CreateIntensityAttr(0.3)

else:
    # a black dome: hdPunkRay then adds no default environment (black background)
    UsdLux.DomeLight.Define(stage, '/World/black').CreateIntensityAttr(0.0)

cam = UsdGeom.Camera.Define(stage, '/World/cam')
cam.CreateFocalLengthAttr(30); cam.CreateHorizontalApertureAttr(36); cam.CreateVerticalApertureAttr(20.25)
UsdGeom.XformCommonAPI(cam).SetTranslate((0.6, 1.6, 6.5))
UsdGeom.XformCommonAPI(cam).SetRotate((-6, 4, 0))
rs = UsdRender.Settings.Define(stage, '/Render/settings')
rs.CreateResolutionAttr(Gf.Vec2i(640, 360)); rs.CreateCameraRel().SetTargets(['/World/cam'])
stage.SetMetadata('renderSettingsPrimPath', '/Render/settings')
stage.GetRootLayer().Save()
print('wrote', out, n, 'splats')
