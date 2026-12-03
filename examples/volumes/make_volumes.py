"""Volumes showcase: a cloud at sunset and a fire.

cloud.usda: Houdini's sample cloud.vdb (referenced in place) lit by a low sun
  from behind. Light scatters many times inside it (pbrt:maxDepth 64, albedo
  0.99): bright, soft edges toward the sun (the silver lining), a dark
  underside.
pyro.usda: a small Pyro simulation (made here with Houdini's SOP Pyro Solver:
  a flattened sphere emitting smoke and heat, 36 frames) with the Karma Pyro Shader:
  blackbody fire from the temperature field, lighting its own smoke and the
  ground. Night-time: a dim moon and sky besides the fire.

  hython examples/volumes/make_volumes.py   (writes pyro.vdb, pyro_mat.usda,
                                             cloud.usda, pyro.usda)
"""
import os

import hou
from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade, UsdVol

here = os.path.dirname(os.path.abspath(__file__))
HFS = os.environ.get('HFS', '/opt/hfs22.0.508')
CLOUD = os.path.join(HFS, 'houdini/usd/scenes/noise_sampler/cloud.vdb')
I, F = Sdf.ValueTypeNames.Int, Sdf.ValueTypeNames.Float

# --- The pyro sim: a sphere source, the SOP Pyro Solver, frame 30 as VDBs.
geo = hou.node('/obj').createNode('geo')
sp = geo.createNode('sphere')
sp.parm('type').set('poly')
sp.parmTuple('rad').set((0.35, 0.2, 0.35))
sp.parmTuple('t').set((0, 0.0, 0))           # half under the ground: a fire bed
src = geo.createNode('pyrosource')
src.setInput(0, sp)
src.parm('initialize').set('source')         # density and temperature
src.parm('initialize').pressButton()         # runs the preset (set() alone doesn't)
src.cook(force=True)
ras = geo.createNode('volumerasterizeattributes')
ras.setInput(0, src)
ras.parm('attributes').set('density temperature')
ras.parm('voxelsize').set(0.02)
sol = geo.createNode('pyrosolver')
sol.setInput(0, ras)
sol.parm('divsize').set(0.015)
for parm, value in [('buoyancylift', 0.5), ('tempcooling', 0.9),     # slower, cooler plume
                    ('enable_disturbance', 1), ('disturbance', 1.5),   # break it up
                    ('disturbance_blocksize', 0.05),
                    ('enable_turbulence', 1), ('turbulence', 0.6), ('turbulence_swirlsize', 0.4),
                    ('turbulence_usecontrol', 0), ('enable_shredding', 1)]:
    sol.parm(parm).set(value)
cv = geo.createNode('convertvdb')
cv.setInput(0, sol)
cv.parm('conversion').set('vdb')
keep = cv
for pattern in ('@name=vel.*', '@name=flame'):     # only density and temperature
    bl = geo.createNode('blast')
    bl.setInput(0, keep)
    bl.parm('group').set(pattern)
    bl.parm('grouptype').set('prims')
    keep = bl
for f in range(1, 37):                       # step the solver frame by frame (1.5 s)
    hou.setFrame(f)
    sol.geometry()                           # asking for it simulates the frame
keep.geometry().saveToFile(os.path.join(here, 'pyro.vdb'))
bb = keep.geometry().boundingBox()
print('pyro.vdb bounds', bb)

# --- The Karma Pyro Shader material, exported by Houdini.
lib = hou.node('/stage').createNode('materiallibrary', 'mlib')
shader = lib.createNode('kma_pyroshader', 'pyro')
shader.setMaterialFlag(True)
lib.parm('materials').set(1)
lib.parm('matnode1').set('pyro')
lib.parm('matpath1').set('/materials/pyro')
lib.cook(force=True)
lib.stage().Export(os.path.join(here, 'pyro_mat.usda'))


def stage(name):
    st = Usd.Stage.CreateNew(os.path.join(here, name))
    UsdGeom.SetStageUpAxis(st, 'Y')
    UsdGeom.SetStageMetersPerUnit(st, 1.0)
    st.SetDefaultPrim(UsdGeom.Xform.Define(st, '/World').GetPrim())
    return st


def volume(st, path, vdb, fields):
    v = UsdVol.Volume.Define(st, path)
    for f in fields:
        a = UsdVol.OpenVDBAsset.Define(st, '%s/%s' % (path, f))
        a.CreateFilePathAttr(vdb)
        a.CreateFieldNameAttr(f)
        v.CreateFieldRelationship(f, a.GetPath())
    return v


def ground(st, color):
    g = UsdGeom.Mesh.Define(st, '/World/ground')
    g.GetPointsAttr().Set([(-50, 0, -50), (50, 0, -50), (50, 0, 50), (-50, 0, 50)])
    g.GetFaceVertexCountsAttr().Set([4])
    g.GetFaceVertexIndicesAttr().Set([0, 3, 2, 1])
    g.GetSubdivisionSchemeAttr().Set('none')
    g.CreateDisplayColorAttr([Gf.Vec3f(*color)])


def camera(st, eye, target, focal):
    cam = UsdGeom.Camera.Define(st, '/World/cam')
    cam.CreateFocalLengthAttr(focal)
    cam.CreateHorizontalApertureAttr(0.36)
    cam.CreateVerticalApertureAttr(0.24)
    cam.CreateFStopAttr(0)
    UsdGeom.Xformable(cam).AddTransformOp().Set(
        Gf.Matrix4d().SetLookAt(Gf.Vec3d(*eye), Gf.Vec3d(*target), Gf.Vec3d(0, 1, 0)).GetInverse())


def settings(st, name, extra):
    rs = UsdRender.Settings.Define(st, '/Render/' + name)
    rs.CreateCameraRel().SetTargets(['/World/cam'])
    rs.CreateResolutionAttr(Gf.Vec2i(960, 640))
    rs.GetPrim().CreateAttribute('pbrt:pixelSamples', I).Set(256)
    for k, (t, v) in extra.items():
        rs.GetPrim().CreateAttribute(k, t).Set(v)


# --- Cloud at sunset.
st = stage('cloud.usda')
cloud = volume(st, '/World/cloud', CLOUD, ['density'])
cloud.AddTranslateOp().Set(Gf.Vec3d(0, 0.6, 0))
sun = UsdLux.DistantLight.Define(st, '/World/lights/sun')
sun.CreateAngleAttr(0.53)
sun.CreateIntensityAttr(6)
sun.CreateNormalizeAttr(True)
sun.CreateColorTemperatureAttr(3800)
sun.CreateEnableColorTemperatureAttr(True)
UsdGeom.Xformable(sun).AddRotateXYZOp().Set(Gf.Vec3f(-15, -65, 0))   # low, from the front left
sky = UsdLux.DomeLight.Define(st, '/World/lights/sky')
sky.CreateIntensityAttr(0.2)
sky.CreateColorAttr(Gf.Vec3f(0.45, 0.55, 0.85))
camera(st, (0.4, 0.3, 2.3), (0.15, 0.75, 0), 0.3)
settings(st, 'cloud', {'pbrt:maxDepth': (I, 64), 'pbrt:volumeAlbedo': (F, 0.99),
                       'pbrt:volumeDensity': (F, 1.0)})
st.Save()
print('wrote cloud.usda')

# --- Fire.
st = stage('pyro.usda')
st.GetRootLayer().subLayerPaths.append('./pyro_mat.usda')
fire = volume(st, '/World/fire', './pyro.vdb', ['density', 'temperature'])
UsdShade.MaterialBindingAPI.Apply(fire.GetPrim()).Bind(
    UsdShade.Material(st.GetPrimAtPath('/materials/pyro')))
over = st.OverridePrim('/materials/pyro/pyro')
for k, t, v in [('enablefire', I, 1), ('firecolormode', I, 1),      # blackbody
                ('fireintscale', F, 3.0), ('smokecolor', Sdf.ValueTypeNames.Color3f,
                                           Gf.Vec3f(0.5, 0.5, 0.5)),
                ('densityscale', F, 4.0)]:
    over.CreateAttribute('inputs:' + k, t).Set(v)
ground(st, (0.25, 0.22, 0.2))
sky = UsdLux.DomeLight.Define(st, '/World/lights/sky')
sky.CreateIntensityAttr(0.02)
sky.CreateColorAttr(Gf.Vec3f(0.4, 0.55, 1.0))
moon = UsdLux.DistantLight.Define(st, '/World/lights/moon')   # so the smoke shows
moon.CreateAngleAttr(0.53)
moon.CreateIntensityAttr(0.15)
moon.CreateNormalizeAttr(True)
moon.CreateColorAttr(Gf.Vec3f(0.6, 0.7, 1.0))
UsdGeom.Xformable(moon).AddRotateXYZOp().Set(Gf.Vec3f(-35, -50, 0))
camera(st, (0.0, 1.2, 7.5), (0.0, 2.1, 0), 0.3)
settings(st, 'pyro', {'pbrt:maxDepth': (I, 16)})
st.Save()
print('wrote pyro.usda')
