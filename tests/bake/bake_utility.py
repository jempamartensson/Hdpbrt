"""Texture baking utility maps (GPUPLAN L10.2), scenes made by Houdini's own
Karma Bake LOP (karmatexturebaker, single mode), so the render vars, per-map
settings and image filters are exactly what it writes.

Scene 1, a 4x4 floor quad (uvs fill tile 1001) with a unit sphere resting on
it at the origin, under a dome; vars Oc, P (__bake_P), N, Af:
  - Oc is the cosine-weighted unoccluded fraction: at floor distance r from
    the contact point 1 - h R^2 / D^3 = 1 - (r^2 + 1)^-1.5 (ring means);
  - P is the texel centre's world position (a 1-texel box filter);
  - N is (0, 1, 0) through Karma's 0..1 shift filter: (0.5, 1, 0.5);
  - Af is 1 everywhere.
Scene 2, the floor's uvs a rotated square island (0.2..0.8), vars P, N, Af,
with the LOP's padding (uv_enlarger, diffusefill):
  - Af is each texel's covered share (supersampled analytic coverage);
  - every texel gets N (padding), partially covered ones un-premultiplied;
  - padded P next to the island continues it (within 2 texel steps).
With --karma both scenes are also baked by Karma CPU and compared: Oc ring
means (Karma reads higher near the contact point, r < 0.6, where it doesn't
match the analytic value; checked 2026-12-01), P/N/Af on covered texels, P/N
within the LOP's 4 padding pixels (Karma's fill fades past them, ours
doesn't).

  hython tests/bake/bake_utility.py [--mode cpu|cpu-wf|gpu] [--out DIR] [--karma]
"""
import argparse
import os
import subprocess
import sys
import tempfile

import hou
import numpy as np
import OpenImageIO as oiio
from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, Vt

ap = argparse.ArgumentParser()
ap.add_argument('--mode', default='cpu', choices=['cpu', 'cpu-wf', 'gpu'])
ap.add_argument('--out', default=None)
ap.add_argument('--karma', action='store_true')
args = ap.parse_args()
out = args.out or tempfile.mkdtemp(prefix='punkray-bakeutil-')
os.makedirs(out, exist_ok=True)
RES = 64
fails = []


def make_scene(name, uvs, aovs):
    d = os.path.join(out, name)
    os.makedirs(d, exist_ok=True)
    geo = os.path.join(d, 'geo.usda')
    st = Usd.Stage.CreateNew(geo)
    UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.y)
    fl = UsdGeom.Mesh.Define(st, '/World/floor')
    fl.GetPointsAttr().Set(Vt.Vec3fArray([(-2, 0, 2), (2, 0, 2), (2, 0, -2), (-2, 0, -2)]))
    fl.GetFaceVertexCountsAttr().Set([4])
    fl.GetFaceVertexIndicesAttr().Set([0, 1, 2, 3])
    fl.GetSubdivisionSchemeAttr().Set('none')
    fl.GetNormalsAttr().Set(Vt.Vec3fArray([(0, 1, 0)] * 4))
    fl.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    UsdGeom.PrimvarsAPI(fl).CreatePrimvar('st', Sdf.ValueTypeNames.TexCoord2fArray,
                                          UsdGeom.Tokens.vertex).Set(Vt.Vec2fArray(uvs))
    ball = UsdGeom.Sphere.Define(st, '/World/ball')
    ball.GetRadiusAttr().Set(1.0)
    UsdGeom.Xformable(ball).AddTranslateOp().Set(Gf.Vec3d(0, 1, 0))
    UsdLux.DomeLight.Define(st, '/World/dome').CreateIntensityAttr(1.0)
    st.GetRootLayer().Save()
    stage = hou.node('/stage')
    sub = stage.createNode('sublayer')
    sub.parm('filepath1').set(geo)
    b = stage.createNode('karmatexturebaker')
    b.setInput(0, sub)
    b.parm('bakemode').set('single')
    b.parm('bakemeshsingle').set('/World/floor')
    b.parm('resolutionx').set(RES)
    b.parm('resolutiony').set(RES)
    b.parm('image_format').set('exr')
    b.parm('picture').set(os.path.join(d, 'karma_<UDIM>.exr'))
    b.parm('aov_Nt').set(0)
    for a in aovs:
        b.parm('aov_' + a).set(1)
    b.cook(force=True)
    karma = os.path.join(d, 'karma.usda')
    b.stage().Export(karma)
    # The same stage for Punk Ray, its own file names and mode.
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


def nearest_covered(mask):
    """Per texel: distance (texels) to the nearest texel where mask is set, and
    that texel's row and column (numpy only; hython has no scipy)."""
    ys, xs = np.nonzero(mask)
    gy, gx = np.mgrid[0:RES, 0:RES]
    d2 = (gy[..., None] - ys) ** 2 + (gx[..., None] - xs) ** 2
    k = d2.argmin(-1)
    return np.sqrt(d2.min(-1)), ys[k], xs[k]


def read(d, prefix, var):
    inp = oiio.ImageInput.open(os.path.join(d, '%s_1001_%s.exr' % (prefix, var)))
    if not inp:
        sys.exit('no %s image for %s' % (prefix, var))
    a = inp.read_image(oiio.FLOAT)
    inp.close()
    return a


c = (np.arange(RES) + 0.5) / RES
uu, vv = np.meshgrid(c, 1 - c)  # texel centres, rows top-down

# Scene 1: occlusion, P, N, Af.
d1 = make_scene('floor', [(0, 0), (1, 0), (1, 1), (0, 1)], ('Oc', 'P', 'N', 'Af'))
log = render(d1, 'HdPunkRayRendererPlugin', 'punk.usda')
if 'isn\'t supported' in log or 'Texture baking' in log:
    fails.append('floor: warned: %s' % [l for l in log.splitlines()
                                        if 'supported' in l or 'Texture baking' in l][:2])
x, z = -2 + 4 * uu, 2 - 4 * vv
r = np.hypot(x, z)
oc_exact = 1 - (r * r + 1) ** -1.5
oc = read(d1, 'punk', 'Oc')[..., :3]
if np.abs(oc - oc[..., :1]).max() > 1e-3:  # half floats
    fails.append('Oc channels differ')
oc = oc[..., 0]
worst = 0
for lo in np.arange(0, 1.9, 0.2):
    m = (r >= lo) & (r < lo + 0.2)
    dv = abs(oc[m].mean() - oc_exact[m].mean())
    worst = max(worst, dv)
print('floor Oc ring means vs 1 - (r^2+1)^-1.5: max |diff| %.4f (16 rays x 256 spp)' % worst)
if worst > 0.01:
    fails.append('Oc ring means off by %.4f' % worst)
P = read(d1, 'punk', 'P')[..., :3]
pexact = np.stack([x, np.zeros_like(x), z], -1)
perr = np.abs(P - pexact).max()
print('floor P vs texel centres: max |diff| %.2e' % perr)
if perr > 1e-3:
    fails.append('P off by %.2e' % perr)
N = read(d1, 'punk', 'N')[..., :3]
nerr = np.abs(N - [0.5, 1, 0.5]).max()
print('floor N (0..1 shifted): max |diff from (0.5, 1, 0.5)| %.2e' % nerr)
if nerr > 2e-3:  # half floats
    fails.append('N off by %.2e' % nerr)
af = read(d1, 'punk', 'Af')[..., 0]
print('floor Af %.4f..%.4f' % (af.min(), af.max()))
if af.min() < 0.999:
    fails.append('floor Af %.4f' % af.min())

# Scene 2: a rotated square island, padding.
d2 = make_scene('island', [(0.5, 0.2), (0.8, 0.5), (0.5, 0.8), (0.2, 0.5)], ('P', 'N', 'Af'))
log = render(d2, 'HdPunkRayRendererPlugin', 'punk.usda')
if 'isn\'t supported' in log or 'Texture baking' in log:
    fails.append('island: warned')
# Analytic coverage: |u - 0.5| + |v - 0.5| <= 0.3, 16x16 points per texel.
s = (np.arange(16) + 0.5) / 16 / RES
cov = np.zeros((RES, RES))
for dy in s:
    for dx in s:
        cov += (np.abs(uu - 0.5 / RES + dx - 0.5) + np.abs(vv + 0.5 / RES - dy - 0.5) <= 0.3)
cov /= 256
af = read(d2, 'punk', 'Af')[..., 0]
aerr = np.abs(af - cov)
print('island Af vs analytic coverage: mean |diff| %.4f, max %.4f; covered texels %d (analytic %d)'
      % (aerr.mean(), aerr.max(), (af > 0).sum(), (cov > 0).sum()))
if aerr.mean() > 0.005 or aerr.max() > 0.1:
    fails.append('island coverage off (mean %.4f, max %.4f)' % (aerr.mean(), aerr.max()))
N = read(d2, 'punk', 'N')[..., :3]
nerr = np.abs(N - [0.5, 1, 0.5]).max()
print('island N everywhere (padded, shifted): max |diff| %.2e' % nerr)
if nerr > 2e-3:
    fails.append('island padding: N off by %.2e' % nerr)
P = read(d2, 'punk', 'P')[..., :3]
full = af >= 0.999
part = (af > 0.05) & ~full
# Un-premultiplied partial texels: on the floor plane, inside its square.
if np.abs(P[part][:, 1]).max() > 1e-3 or np.abs(P[part][:, [0, 2]]).max() > 2.05:
    fails.append('island: partial texels not un-premultiplied')
dist, iy, ix = nearest_covered(af > 0)
ring = (dist > 0) & (dist <= 1.5)
step = 4 * np.sqrt(2) / (0.6 * RES)  # world units per texel along the island's diagonal
jump = np.linalg.norm(P - P[iy, ix], axis=-1)[ring]
print('island P padding next to the island: max jump from nearest covered texel %.3f '
      '(texel step %.3f)' % (jump.max(), step))
if jump.max() > 2 * step:
    fails.append('island padding: P jumps %.3f' % jump.max())

if args.karma:
    render(d1, 'BRAY_HdKarma', 'karma.usda')
    render(d2, 'BRAY_HdKarma', 'karma.usda')
    koc = read(d1, 'karma', 'Oc')[..., 0]
    worst = 0
    for lo in np.arange(0.6, 1.9, 0.2):
        m = (r >= lo) & (r < lo + 0.2)
        worst = max(worst, abs(koc[m].mean() - oc[m].mean()))
    print('Karma vs Punk Ray Oc ring means (r >= 0.6): max |diff| %.4f' % worst)
    if worst > 0.04:
        fails.append('Karma Oc differs by %.4f' % worst)
    for var, tol in (('P', 0.05), ('N', 0.002)):
        k, p = read(d1, 'karma', var)[..., :3], read(d1, 'punk', var)[..., :3]
        e = np.abs(k - p).mean()
        print('Karma vs Punk Ray floor %s: mean |diff| %.4f' % (var, e))
        if e > tol:
            fails.append('Karma floor %s differs (%.4f)' % (var, e))
    ka, pa = read(d2, 'karma', 'Af')[..., 0], read(d2, 'punk', 'Af')[..., 0]
    e = np.abs(ka - pa).mean()
    print('Karma vs Punk Ray island Af: mean |diff| %.4f (Karma: 9 samples a texel)' % e)
    if e > 0.02:
        fails.append('Karma island Af differs (%.4f)' % e)
    dd = nearest_covered(pa > 0)[0]
    band = (dd > 0) & (dd <= 4)
    for var, tol in (('P', 0.08), ('N', 0.002)):
        k, p = read(d2, 'karma', var)[..., :3], read(d2, 'punk', var)[..., :3]
        e = np.abs(k - p)[band].mean()
        print('Karma vs Punk Ray island %s padding within 4 px: mean |diff| %.4f' % (var, e))
        if e > tol:
            fails.append('Karma island %s padding differs (%.4f)' % (var, e))

for f in fails:
    print('FAIL ' + f)
print('PASS' if not fails else 'FAIL')
sys.exit(1 if fails else 0)
