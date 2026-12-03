"""VDB Sample showcase: Punk Ray's own shading node reading .vdb files.

Left, points mode: a ball painted with 400 dots. The dots are VDB points
(position, Cd, pscale, id) made here with Houdini's Convert VDB Points SOP;
the node looks up the nearest points at each shading point (Karma's Point Read
lookup) and composites them "atop" in id order.

Right, volume mode: 14 thin cards slicing through Houdini's sample cloud.vdb.
Each card reads the cloud's density where it is and uses it for colour and
opacity: a CT scan of the cloud.

  hython examples/vdbsample/make_vdbsample.py   (writes dots.vdb, vdbsample.usda)
"""
import math
import os
import random

import hou
from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade

here = os.path.dirname(os.path.abspath(__file__))
HFS = os.environ.get('HFS', '/opt/hfs22.0.508')
CLOUD = os.path.join(HFS, 'houdini/usd/scenes/noise_sampler/cloud.vdb')
F, C, S, I = (Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Color3f, Sdf.ValueTypeNames.String,
              Sdf.ValueTypeNames.Int)
BALL_R = 0.35
SHARP = 4.0  # smoothrolloff: high = crisp dot edges (low fades each dot out to black)
DOT_R = 0.045  # every dot the same size: the search radius (outside: paper)

# --- The dots: points on the ball's surface (object space) as VDB points.
rnd = random.Random(3)
PALETTE = [(0.85, 0.1, 0.08), (0.95, 0.6, 0.05), (0.1, 0.45, 0.85), (0.1, 0.6, 0.3),
           (0.9, 0.85, 0.75), (0.55, 0.15, 0.6)]
g = hou.Geometry()
g.addAttrib(hou.attribType.Point, 'Cd', (0.0, 0.0, 0.0))
g.addAttrib(hou.attribType.Point, 'pscale', 0.0)
g.addAttrib(hou.attribType.Point, 'id', 0)
for i in range(300):
    d = hou.Vector3(rnd.gauss(0, 1), rnd.gauss(0, 1), rnd.gauss(0, 1)).normalized()
    p = g.createPoint()
    p.setPosition(d * BALL_R)
    p.setAttribValue('Cd', rnd.choice(PALETTE))
    p.setAttribValue('pscale', DOT_R)
    p.setAttribValue('id', i)
src = os.path.join(here, '.dots_src.bgeo.sc')
g.saveToFile(src)
geo = hou.node('/obj').createNode('geo')
f = geo.createNode('file')
f.parm('file').set(src)
cv = geo.createNode('convertvdbpoints')
cv.setInput(0, f)
cv.parm('transform').set('voxelsizeonly')
cv.parm('voxelsize').set(0.05)
w = geo.createNode('file')
w.setInput(0, cv)
w.parm('filemode').set(2)
w.parm('file').set(os.path.join(here, 'dots.vdb'))
w.cook(force=True)
geo.destroy()
os.remove(src)

# --- The stage.
st = Usd.Stage.CreateNew(os.path.join(here, 'vdbsample.usda'))
UsdGeom.SetStageUpAxis(st, 'Y')
UsdGeom.SetStageMetersPerUnit(st, 1.0)
st.SetDefaultPrim(UsdGeom.Xform.Define(st, '/World').GetPrim())


def node(path, nid, out_type, **inputs):
    s = UsdShade.Shader.Define(st, path)
    s.CreateIdAttr(nid)
    for k, (t, v) in inputs.items():
        i = s.CreateInput(k, t)
        if isinstance(v, UsdShade.Shader):
            i.ConnectToSource(v.GetOutput('out'))
        else:
            i.Set(v)
    s.CreateOutput('out', out_type)
    return s


def surface(mpath, **inputs):
    m = UsdShade.Material.Define(st, mpath)
    s = node(mpath + '/surf', 'ND_open_pbr_surface_surfaceshader', Sdf.ValueTypeNames.Token, **inputs)
    m.CreateSurfaceOutput('mtlx').ConnectToSource(s.GetOutput('out'))
    return m


# Ball: base colour from the dots, white paper where there are none.
dots = node('/World/mtl/dotted/dots', 'ND_punkray_vdbsample_color3', C,
            mode=(S, 'points'), file=(Sdf.ValueTypeNames.Asset, './dots.vdb'),
            attrib=(S, 'Cd'), radiusattrib=(S, 'pscale'), radius=(F, DOT_R),
            maxpoints=(I, 8), blendmode=(I, 4), smoothrolloff=(F, SHARP),
            default=(C, Gf.Vec3f(0.82, 0.8, 0.76)))
dotted = surface('/World/mtl/dotted', base_color=(C, dots), specular_roughness=(F, 0.3))

# A mesh (object-space lookups need mesh points), exact normals.
ball = UsdGeom.Mesh.Define(st, '/World/ball')
NU, NV = 96, 48
bp, bn = [], []
for j in range(NV + 1):
    th = math.pi * j / NV
    for i in range(NU):
        ph = 2 * math.pi * i / NU
        n = (math.sin(th) * math.cos(ph), math.cos(th), -math.sin(th) * math.sin(ph))
        bn.append(n)
        bp.append(tuple(BALL_R * c for c in n))
bi = []
for j in range(NV):
    for i in range(NU):
        a, b = j * NU + i, j * NU + (i + 1) % NU
        bi += [a, a + NU, b + NU, b]
ball.GetPointsAttr().Set(bp)
ball.GetNormalsAttr().Set(bn)
ball.SetNormalsInterpolation('vertex')
ball.GetFaceVertexCountsAttr().Set([4] * (NU * NV))
ball.GetFaceVertexIndicesAttr().Set(bi)
ball.GetSubdivisionSchemeAttr().Set('none')
ball.AddTranslateOp().Set(Gf.Vec3d(-0.8, BALL_R, 0.1))
ball.AddRotateYOp().Set(30)
UsdShade.MaterialBindingAPI.Apply(ball.GetPrim()).Bind(dotted)

# Cloud slices: the cards' object space is the cloud's own space, so the
# lookup position (object space by default) lands in the grid.
# Opacity is the density itself (0 outside the cloud, up to 25 inside;
# anything >= 1 is opaque), so each card shows the cloud's cross-section with
# soft edges. Colour: constant per card, blue at the back to orange at the
# front.
def slice_material(k, n):
    mp = '/World/mtl/slice%02d' % k
    dens = node(mp + '/density', 'ND_punkray_vdbsample_float', F,
                mode=(S, 'volume'), file=(Sdf.ValueTypeNames.Asset, CLOUD), grid=(S, 'density'))
    u = k / (n - 1)
    col = Gf.Vec3f(0.05, 0.2, 0.6) * (1 - u) + Gf.Vec3f(1.0, 0.55, 0.15) * u
    return surface(mp, base_color=(C, col), geometry_opacity=(F, dens), specular_weight=(F, 0.0))

(x0, y0, z0), (x1, y1, z1) = (-0.6, -0.11, -0.58), (0.91, 0.53, 0.69)
group = UsdGeom.Xform.Define(st, '/World/cloud_slices')
group.AddTranslateOp().Set(Gf.Vec3d(0.55, 0.12, 0))
N = 14
for k in range(N):
    z = z0 + (z1 - z0) * (k + 0.5) / N
    m = UsdGeom.Mesh.Define(st, '/World/cloud_slices/s%02d' % k)
    m.GetPointsAttr().Set([(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)])
    m.GetFaceVertexCountsAttr().Set([4])
    m.GetFaceVertexIndicesAttr().Set([0, 1, 2, 3])
    m.GetSubdivisionSchemeAttr().Set('none')
    m.GetDoubleSidedAttr().Set(True)
    UsdShade.MaterialBindingAPI.Apply(m.GetPrim()).Bind(slice_material(k, N))

floor = UsdGeom.Mesh.Define(st, '/World/floor')
floor.GetPointsAttr().Set([(-30, 0, -30), (30, 0, -30), (30, 0, 30), (-30, 0, 30)])
floor.GetFaceVertexCountsAttr().Set([4])
floor.GetFaceVertexIndicesAttr().Set([0, 3, 2, 1])
floor.GetSubdivisionSchemeAttr().Set('none')
UsdShade.MaterialBindingAPI.Apply(floor.GetPrim()).Bind(
    surface('/World/mtl/floor', base_color=(C, Gf.Vec3f(0.18, 0.18, 0.19)),
            specular_roughness=(F, 0.6)))

key = UsdLux.RectLight.Define(st, '/World/lights/key')
key.CreateWidthAttr(1.5)
key.CreateHeightAttr(1.0)
key.CreateIntensityAttr(4)
mtx = Gf.Matrix4d().SetLookAt(Gf.Vec3d(-1.2, 2.0, 2.0), Gf.Vec3d(0, 0.3, 0), Gf.Vec3d(0, 1, 0))
UsdGeom.Xformable(key).AddTransformOp().Set(mtx.GetInverse())
UsdLux.DomeLight.Define(st, '/World/lights/dome').CreateIntensityAttr(0.35)

cam = UsdGeom.Camera.Define(st, '/World/cam')
cam.CreateFocalLengthAttr(0.4)          # 40 mm (tenths of a scene unit, USD spec)
cam.CreateHorizontalApertureAttr(0.36)
cam.CreateVerticalApertureAttr(0.2025)
cam.CreateFStopAttr(0)
eye, target = Gf.Vec3d(1.6, 1.25, 2.8), Gf.Vec3d(0.15, 0.3, 0)
UsdGeom.Xformable(cam).AddTransformOp().Set(
    Gf.Matrix4d().SetLookAt(eye, target, Gf.Vec3d(0, 1, 0)).GetInverse())

rs = UsdRender.Settings.Define(st, '/Render/vdbsample')
rs.CreateCameraRel().SetTargets(['/World/cam'])
rs.CreateResolutionAttr(Gf.Vec2i(1280, 720))
rs.GetPrim().CreateAttribute('pbrt:pixelSamples', I).Set(256)
st.Save()
print('wrote', st.GetRootLayer().realPath)
