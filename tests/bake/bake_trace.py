"""High-to-low texture baking (GPUPLAN L10.3): the Karma Bake LOP's "trace"
mode, scenes made by the LOP itself (karmatexturebaker), so the settings,
render vars, hidden low mesh (karma:object:rendervisibility "") and image
filters are exactly what it writes.

Scene 1 (analytic): the low mesh is a 4x4 floor quad at y = 0 (normals up, uvs
filling tile 1001: u along +x, v along -z); the high mesh an exact sphere of
radius 3 centred at (0, -2.5, 0), grey diffuse 0.5, under a white dome. Its cap
rises 0.5 above the floor in the middle and lies below it beyond r = 1.66, so
the rays find it outward and inward. Per texel centre (x, z), the hit is
h = (x, -2.5 + sqrt(9 - r^2), z) with normal n = (h - c) / 3, and the low frame
is T = +x, B = dP/dv = -z, N = +y (MikkTSpace on a flat quad):
  - P = h, N = n (0..1 shifted by the LOP), Nt = (n.x, -n.z, n.y) (shifted),
    Vd = h - floor point = (0, h.y, 0), Vdt = (0, 0, h.y), Ds = |h.y|;
  - the beauty (C, the LOP's lighting outputs) is 0.5: a convex diffuse sphere
    under a uniform dome, the floor hidden;
  - Af = 1.
Scene 2 (cage, Karma's "cagetopology"): the same floor as the low mesh, a cage
quad with the same face 1 above it and shifted 0.5 in x, and high quads at
y = 0.3 over z > 0 and y = -0.3 over z < 0. The rays run along the line from
the cage point through the low point, the hit on either side of the low mesh
(as Karma, checked 2026-12-01): Vd = (0.15, 0.3, 0) and (-0.15, -0.3, 0).
Scene 3 (--karma): a 16 x 8 low sphere with smooth normals inside a 256 x 128
high sphere of radius 0.99 (both lat-long, authored normals): the high surface
is above the low faces' centres and below their corners, curved MikkTSpace
frames. Baked by Karma CPU too and compared on fully covered texels away from
the poles: Nt, Vd, Vdt, Ds (Karma: 9 samples a texel). Checked 2026-12-01:
Nt 0.0000, Vd 0.0008, Vdt 0.0007, Ds 0.0016 (means).

  hython tests/bake/bake_trace.py [--mode cpu|cpu-wf|gpu] [--out DIR] [--karma]
"""
import argparse
import math
import os
import subprocess
import sys
import tempfile

import hou
import numpy as np
import OpenImageIO as oiio
from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdShade, Vt

ap = argparse.ArgumentParser()
ap.add_argument('--mode', default='cpu', choices=['cpu', 'cpu-wf', 'gpu'])
ap.add_argument('--out', default=None)
ap.add_argument('--karma', action='store_true')
args = ap.parse_args()
out = args.out or tempfile.mkdtemp(prefix='punkray-baketrace-')
os.makedirs(out, exist_ok=True)
RES = 64
fails = []


def grey(st, prim):
    mat = UsdShade.Material.Define(st, '/World/grey')
    sh = UsdShade.Shader.Define(st, '/World/grey/surf')
    sh.CreateIdAttr('UsdPreviewSurface')
    sh.CreateInput('diffuseColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0.5))
    sh.CreateInput('useSpecularWorkflow', Sdf.ValueTypeNames.Int).Set(1)
    sh.CreateInput('specularColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0))
    mat.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), 'surface')
    UsdShade.MaterialBindingAPI.Apply(prim).Bind(mat)


def latlong(st, path, nu, nv, r):
    pts, uvs, cnt, idx, nrm = [], [], [], [], []
    for j in range(nv + 1):
        for i in range(nu + 1):
            u, v = i / nu, j / nv
            ph, th = 2 * math.pi * u, math.pi * v
            p = (math.sin(th) * math.cos(ph), -math.cos(th), -math.sin(th) * math.sin(ph))
            pts.append(tuple(r * c for c in p))
            nrm.append(p)
            uvs.append((u, v))
    for j in range(nv):
        for i in range(nu):
            a = j * (nu + 1) + i
            cnt.append(4)
            idx += [a, a + 1, a + nu + 2, a + nu + 1]
    m = UsdGeom.Mesh.Define(st, path)
    m.GetPointsAttr().Set(Vt.Vec3fArray(pts))
    m.GetFaceVertexCountsAttr().Set(cnt)
    m.GetFaceVertexIndicesAttr().Set(idx)
    m.GetSubdivisionSchemeAttr().Set('none')
    m.GetNormalsAttr().Set(Vt.Vec3fArray(nrm))
    m.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    UsdGeom.PrimvarsAPI(m).CreatePrimvar('st', Sdf.ValueTypeNames.TexCoord2fArray,
                                         UsdGeom.Tokens.vertex).Set(Vt.Vec2fArray(uvs))
    return m


def bake_scene(name, build, aovs, lighting=False, cage=None):
    d = os.path.join(out, name)
    os.makedirs(d, exist_ok=True)
    geo = os.path.join(d, 'geo.usda')
    st = Usd.Stage.CreateNew(geo)
    UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.y)
    build(st)
    UsdLux.DomeLight.Define(st, '/World/dome').CreateIntensityAttr(1.0)
    st.GetRootLayer().Save()
    stage = hou.node('/stage')
    sub = stage.createNode('sublayer')
    sub.parm('filepath1').set(geo)
    b = stage.createNode('karmatexturebaker')
    b.setInput(0, sub)
    b.parm('bakemode').set('trace')
    b.parm('bakemesh').set('/World/low')
    b.parm('highmesh').set('/World/high')
    if cage:
        b.parm('usecage').set(1)
        b.parm('cagemesh').set(cage)
        b.parm('cagemode').set('cagetopology')
    b.parm('resolutionx').set(RES)
    b.parm('resolutiony').set(RES)
    b.parm('image_format').set('exr')
    b.parm('expand_islands').set(0)
    b.parm('picture').set(os.path.join(d, 'karma_<UDIM>.exr'))
    b.parm('enable_lighting').set(int(lighting))
    if lighting:
        b.parm('aov_C').set(1)
    for a in aovs:
        b.parm('aov_' + a).set(1)
    b.cook(force=True)
    karma = os.path.join(d, 'karma.usda')
    b.stage().Export(karma)
    punk = os.path.join(d, 'punk.usda')
    with open(karma) as f:
        text = f.read().replace('karma_1001_', 'punk_1001_')
    with open(punk, 'w') as f:
        f.write(text)
    pst = Usd.Stage.Open(punk)
    rs = pst.GetPrimAtPath('/Render/karmabake_1001')
    rs.CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(256)
    if args.mode == 'cpu-wf':
        rs.CreateAttribute('pbrt:integratorMode', Sdf.ValueTypeNames.String).Set('wavefront')
    if args.mode == 'gpu':
        rs.CreateAttribute('pbrt:device', Sdf.ValueTypeNames.String).Set('gpu')
    pst.Save()
    return d


def render(d, renderer, usd):
    r = subprocess.run(['husk', '-V1', '-R', renderer, '-s', '/Render/karmabake_1001',
                        os.path.join(d, usd)], capture_output=True, text=True, cwd=d)
    log = r.stdout + r.stderr
    with open(os.path.join(d, usd + '.log'), 'w') as f:
        f.write(log)
    if r.returncode != 0:
        sys.exit('%s failed:\n%s' % (renderer, log))
    return log


def read(d, prefix, var):
    inp = oiio.ImageInput.open(os.path.join(d, '%s_1001_%s.exr' % (prefix, var)))
    if not inp:
        sys.exit('no %s image for %s' % (prefix, var))
    a = inp.read_image(oiio.FLOAT)
    inp.close()
    return a[..., :3] if a.shape[-1] >= 3 else a


def check(name, got, want, tol):
    e = np.abs(got - want).max()
    print('  %-4s max |diff| %.2e' % (name, e))
    if e > tol:
        fails.append('%s off by %.2e' % (name, e))


c = (np.arange(RES) + 0.5) / RES
uu, vv = np.meshgrid(c, 1 - c)


def build_cap(st):
    fl = UsdGeom.Mesh.Define(st, '/World/low')
    fl.GetPointsAttr().Set(Vt.Vec3fArray([(-2, 0, 2), (2, 0, 2), (2, 0, -2), (-2, 0, -2)]))
    fl.GetFaceVertexCountsAttr().Set([4])
    fl.GetFaceVertexIndicesAttr().Set([0, 1, 2, 3])
    fl.GetSubdivisionSchemeAttr().Set('none')
    fl.GetNormalsAttr().Set(Vt.Vec3fArray([(0, 1, 0)] * 4))
    fl.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    UsdGeom.PrimvarsAPI(fl).CreatePrimvar('st', Sdf.ValueTypeNames.TexCoord2fArray,
                                          UsdGeom.Tokens.vertex).Set(
        Vt.Vec2fArray([(0, 0), (1, 0), (1, 1), (0, 1)]))
    hi = UsdGeom.Sphere.Define(st, '/World/high')
    hi.GetRadiusAttr().Set(3.0)
    UsdGeom.Xformable(hi).AddTranslateOp().Set(Gf.Vec3d(0, -2.5, 0))
    grey(st, hi.GetPrim())


d1 = bake_scene('cap', build_cap, ('P', 'N', 'Nt', 'Vd', 'Vdt', 'Ds', 'Af'), lighting=True)
log = render(d1, 'HdPunkRayRendererPlugin', 'punk.usda')
if 'isn\'t supported' in log or 'Texture baking' in log:
    fails.append('cap: warned: %s' % [l.strip() for l in log.splitlines()
                                      if 'supported' in l or 'Texture baking' in l][:3])
x, z = -2 + 4 * uu, 2 - 4 * vv
hy = -2.5 + np.sqrt(9 - x * x - z * z)
h = np.stack([x, hy, z], -1)
n = (h - [0, -2.5, 0]) / 3
zero = np.zeros_like(x)
print('cap (%s): %d texels above the floor, %d below' % (args.mode, (hy > 0).sum(), (hy < 0).sum()))
check('Af', read(d1, 'punk', 'Af')[..., 0], 1, 1e-3)
check('P', read(d1, 'punk', 'P'), h, 3e-3)
check('N', read(d1, 'punk', 'N') * 2 - 1, n, 4e-3)  # half floats, 0..1
check('Nt', read(d1, 'punk', 'Nt') * 2 - 1, np.stack([n[..., 0], -n[..., 2], n[..., 1]], -1), 4e-3)
check('Vd', read(d1, 'punk', 'Vd'), np.stack([zero, hy, zero], -1), 3e-3)
check('Vdt', read(d1, 'punk', 'Vdt'), np.stack([zero, zero, hy], -1), 3e-3)
check('Ds', read(d1, 'punk', 'Ds'), np.abs(hy)[..., None], 3e-3)
C = read(d1, 'punk', 'C')
e = np.abs(C - 0.5)
print('  C    mean %.4f, max |diff from 0.5| %.4f' % (C.mean(), e.max()))
if abs(C.mean() - 0.5) > 0.005 or e.max() > 0.05:
    fails.append('beauty off (mean %.4f, max diff %.4f)' % (C.mean(), e.max()))


def quad(st, path, y, dx=0.0, z0=-2.0, z1=2.0, s=2.0, uv=True):
    m = UsdGeom.Mesh.Define(st, path)
    m.GetPointsAttr().Set(Vt.Vec3fArray([(-s + dx, y, z1), (s + dx, y, z1), (s + dx, y, z0),
                                         (-s + dx, y, z0)]))
    m.GetFaceVertexCountsAttr().Set([4])
    m.GetFaceVertexIndicesAttr().Set([0, 1, 2, 3])
    m.GetSubdivisionSchemeAttr().Set('none')
    m.GetNormalsAttr().Set(Vt.Vec3fArray([(0, 1, 0)] * 4))
    m.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    if uv:
        UsdGeom.PrimvarsAPI(m).CreatePrimvar('st', Sdf.ValueTypeNames.TexCoord2fArray,
                                             UsdGeom.Tokens.vertex).Set(
            Vt.Vec2fArray([(0, 0), (1, 0), (1, 1), (0, 1)]))
    return m


def build_cage(st):
    quad(st, '/World/low', 0.0)
    quad(st, '/World/cage', 1.0, dx=0.5)
    UsdGeom.Xform.Define(st, '/World/high')
    quad(st, '/World/high/front', 0.3, z0=0.0, z1=6.0, s=6.0, uv=False)
    quad(st, '/World/high/back', -0.3, z0=-6.0, z1=0.0, s=6.0, uv=False)


d3 = bake_scene('cage', build_cage, ('Vd', 'Af'), cage='/World/cage')
log = render(d3, 'HdPunkRayRendererPlugin', 'punk.usda')
if 'isn\'t supported' in log or 'Texture baking' in log:
    fails.append('cage: warned')
Vd = read(d3, 'punk', 'Vd')
want = np.where((z > 0)[..., None], [0.15, 0.3, 0], [-0.15, -0.3, 0])
away = np.abs(z) > 0.2  # rays near z = 0 cross to the other quad
e = np.abs(Vd - want)[away].max()
print('cage: Vd max |diff| %.2e over %d texels' % (e, away.sum()))
if e > 2e-3:
    fails.append('cage Vd off by %.2e' % e)


def build_spheres(st):
    latlong(st, '/World/low', 16, 8, 1.0)
    grey(st, latlong(st, '/World/high', 256, 128, 0.99).GetPrim())


if args.karma:
    d2 = bake_scene('spheres', build_spheres, ('Nt', 'Vd', 'Vdt', 'Ds', 'Af'))
    render(d2, 'HdPunkRayRendererPlugin', 'punk.usda')
    render(d2, 'BRAY_HdKarma', 'karma.usda')
    ka, pa = read(d2, 'karma', 'Af')[..., 0], read(d2, 'punk', 'Af')[..., 0]
    m = (vv > 0.2) & (vv < 0.8) & (ka > 0.999) & (pa > 0.999)
    print('spheres vs Karma (%d texels):' % m.sum())
    for var, tol in (('Nt', 0.002), ('Vd', 0.003), ('Vdt', 0.003), ('Ds', 0.004)):
        dd = np.abs(read(d2, 'karma', var) - read(d2, 'punk', var))[m]
        print('  %-4s mean |diff| %.4f, 99%% %.4f' % (var, dd.mean(), np.percentile(dd, 99)))
        if dd.mean() > tol:
            fails.append('Karma %s differs (%.4f)' % (var, dd.mean()))

for f in fails:
    print('FAIL ' + f)
print('PASS' if not fails else 'FAIL')
sys.exit(1 if fails else 0)
