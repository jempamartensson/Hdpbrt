"""Texture baking (GPUPLAN L10) on a curved, lit mesh, with AOVs: a lat-long
UV sphere (u = longitude, v = latitude, authored normals) with a grey diffuse
material under one distant light, no dome. Karma Bake LOP settings, render
vars C, N and the combined-diffuse LPE C<RD>.*L (the bake LOP's "Combined
Diffuse").

Checks per texel (uv -> analytic sphere point):
  - N equals the sphere normal (within the tessellation's interpolation);
  - C / max(0, n.l) is constant over the lit side (Lambert) and C is 0 on the
    unlit side;
  - the diffuse LPE equals C (the material is diffuse only).

With --karma the same settings are baked by Karma CPU too (as the Karma Bake
LOP writes its vars: LPE beauty, KarmaRenderVarAPI) and compared: same texel
layout, C within 2% (median), N within 0.01. Checked 2026-12-01: C 0.995,
N 0.0014 (Karma leaves partial coverage on the u = 0 seam column).

  hython tests/bake/bake_sphere.py [--mode cpu|cpu-wf|gpu] [--out DIR] [--karma]
"""
import argparse
import math
import os
import subprocess
import sys
import tempfile

import numpy as np
import OpenImageIO as oiio
from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade, Vt

ap = argparse.ArgumentParser()
ap.add_argument('--mode', default='cpu', choices=['cpu', 'cpu-wf', 'gpu'])
ap.add_argument('--out', default=None)
ap.add_argument('--karma', action='store_true')
args = ap.parse_args()
out = args.out or tempfile.mkdtemp(prefix='punkray-bakesphere-')
os.makedirs(out, exist_ok=True)

NU, NV = 96, 48  # sphere segments
RES = 128


def sphere_point(u, v):
    phi, theta = 2 * math.pi * u, math.pi * v  # theta from the -y pole
    return (math.sin(theta) * math.cos(phi), -math.cos(theta), -math.sin(theta) * math.sin(phi))


pts, uvs, counts, idx = [], [], [], []
for j in range(NV + 1):
    for i in range(NU + 1):
        u, v = i / NU, j / NV
        pts.append(sphere_point(u, v))
        uvs.append((u, v))
for j in range(NV):
    for i in range(NU):
        a = j * (NU + 1) + i
        counts.append(4)
        idx += [a, a + 1, a + NU + 2, a + NU + 1]

scene = os.path.join(out, 'sphere.usda')
st = Usd.Stage.CreateNew(scene)
UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.y)
mesh = UsdGeom.Mesh.Define(st, '/World/ball')
mesh.GetPointsAttr().Set(Vt.Vec3fArray(pts))
mesh.GetFaceVertexCountsAttr().Set(counts)
mesh.GetFaceVertexIndicesAttr().Set(idx)
mesh.GetNormalsAttr().Set(Vt.Vec3fArray(pts))
mesh.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
mesh.GetSubdivisionSchemeAttr().Set('none')
UsdGeom.PrimvarsAPI(mesh).CreatePrimvar('st', Sdf.ValueTypeNames.TexCoord2fArray,
                                        UsdGeom.Tokens.vertex).Set(Vt.Vec2fArray(uvs))
mat = UsdShade.Material.Define(st, '/World/grey')
sh = UsdShade.Shader.Define(st, '/World/grey/surf')
sh.CreateIdAttr('UsdPreviewSurface')
sh.CreateInput('diffuseColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0.5))
sh.CreateInput('useSpecularWorkflow', Sdf.ValueTypeNames.Int).Set(1)
sh.CreateInput('specularColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0))
mat.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), 'surface')
UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(mat)

# Distant light shining along -l (from +x, +y, +z).
L = np.array([0.6, 0.64, 0.48])
L /= np.linalg.norm(L)
sun = UsdLux.DistantLight.Define(st, '/World/sun')
sun.CreateIntensityAttr(3.0)
sun.CreateAngleAttr(0.0)
rot = Gf.Rotation(Gf.Vec3d(0, 0, 1), Gf.Vec3d(*L))  # light's -z points along -l
UsdGeom.Xformable(sun).AddTransformOp().Set(Gf.Matrix4d(1).SetRotate(rot))

cam = UsdGeom.Camera.Define(st, '/World/cam')
UsdGeom.Xformable(cam).AddTranslateOp().Set(Gf.Vec3d(0, 0, 6))

rs = UsdRender.Settings.Define(st, '/Render/bake')
rs.GetCameraRel().SetTargets(['/World/cam'])
rs.GetResolutionAttr().Set(Gf.Vec2i(RES, RES))
p = rs.GetPrim()
for name, typ, val in (('karma:global:bake_mode', 'String', 'single'),
                       ('karma:global:bake_low', 'String', '/World/ball'),
                       ('karma:global:bake_udim', 'Int', 1001),
                       ('pbrt:pixelSamples', 'Int', 64)):
    p.CreateAttribute(name, getattr(Sdf.ValueTypeNames, typ)).Set(val)
if args.mode == 'cpu-wf':
    p.CreateAttribute('pbrt:integratorMode', Sdf.ValueTypeNames.String).Set('wavefront')
if args.mode == 'gpu':
    p.CreateAttribute('pbrt:device', Sdf.ValueTypeNames.String).Set('gpu')
prod = UsdRender.Product.Define(st, '/Render/bake/product')
exr = os.path.join(out, 'sphere_bake.exr')
prod.GetProductNameAttr().Set(exr)
for name, dtype, src, stype in (('C', 'color4f', 'C', 'raw'), ('N', 'normal3f', 'N', 'raw'),
                                ('combineddiffuse', 'color3f', 'C<RD>.*L', 'lpe')):
    v = UsdRender.Var.Define(st, '/Render/bake/' + name)
    v.GetDataTypeAttr().Set(dtype)
    v.GetSourceNameAttr().Set(src)
    v.GetSourceTypeAttr().Set(stype)
    v.GetPrim().CreateAttribute('driver:parameters:aov:name', Sdf.ValueTypeNames.String,
                                custom=True).Set(name)
    prod.GetOrderedVarsRel().AddTarget(v.GetPath())
rs.GetProductsRel().SetTargets([prod.GetPath()])
st.GetRootLayer().Save()

r = subprocess.run(['husk', '-V1', '-R', 'HdPunkRayRendererPlugin', '-s', '/Render/bake',
                    scene], capture_output=True, text=True)
log = r.stdout + r.stderr
with open(os.path.join(out, 'husk.log'), 'w') as f:
    f.write(log)
if r.returncode != 0 or not os.path.exists(exr):
    sys.exit('husk failed:\n' + log)
parts = {}
inp = oiio.ImageInput.open(exr)
i = 0
while inp.seek_subimage(i, 0):
    parts[inp.spec().getattribute('name')] = inp.read_image(oiio.FLOAT)
    i += 1
inp.close()
C, Nimg, D = parts['C'][..., :3], parts['N'][..., :3], parts['combineddiffuse'][..., :3]

# Analytic normal per texel centre (rows top-down: v from 1 to 0).
c = (np.arange(RES) + 0.5) / RES
uu, vv = np.meshgrid(c, 1 - c)
phi, theta = 2 * np.pi * uu, np.pi * vv
n = np.stack([np.sin(theta) * np.cos(phi), -np.cos(theta), -np.sin(theta) * np.sin(phi)], -1)
inner = (vv > 0.06) & (vv < 0.94)  # away from the poles' degenerate quads
fails = []

ndiff = np.linalg.norm(Nimg - n, axis=-1)[inner]
print('N vs analytic: mean %.4f, 99th percentile %.4f' % (ndiff.mean(), np.percentile(ndiff, 99)))
if np.percentile(ndiff, 99) > 0.03:
    fails.append('N differs from the sphere normal')

lum = C.mean(-1)
ndl = (n * L).sum(-1)
lit = inner & (ndl > 0.2)
ratio = lum[lit] / ndl[lit]
cv = ratio.std() / ratio.mean()
print('lit: C / n.l mean %.4f, cv %.4f over %d texels' % (ratio.mean(), cv, lit.sum()))
if cv > 0.03:
    fails.append('lit side isn\'t Lambertian (cv %.4f)' % cv)
dark = inner & (ndl < -0.1)
print('unlit: C max %.5f over %d texels' % (lum[dark].max(), dark.sum()))
if lum[dark].max() > 1e-4:
    fails.append('unlit side isn\'t black')
dd = np.abs(D - C)[inner]
print('combined diffuse LPE vs C: max %.2e' % dd.max())
if dd.max() > 2e-3:
    fails.append('diffuse LPE differs from the beauty')
if 'Texture baking' in log:
    fails.append('warned: %s' % [l for l in log.splitlines() if 'Texture baking' in l][:1])

if args.karma:
    ks = os.path.join(out, 'karma_sphere.usda')
    st.GetRootLayer().Export(ks)
    kst = Usd.Stage.Open(ks)
    sp = kst.GetPrimAtPath('/Render/bake')
    sp.AddAppliedSchema('KarmaRenderSettingsAPI')
    sp.CreateAttribute('karma:global:samplesperpixel', Sdf.ValueTypeNames.Int).Set(64)
    pr = kst.GetPrimAtPath('/Render/bake/product')
    pr.AddAppliedSchema('HuskRenderProductAPI')
    kexr = os.path.join(out, 'karma_sphere.exr')
    pr.GetAttribute('productName').Set(kexr)
    for name, src, typ, fmt in (('C', 'C.*[LO]', 'lpe', 'color4h'), ('N', 'N', 'raw', 'half3'),
                                ('combineddiffuse', 'C<RD>.*L', 'lpe', 'color3h')):
        v = kst.GetPrimAtPath('/Render/bake/' + name)
        v.AddAppliedSchema('KarmaRenderVarAPI')
        v.GetAttribute('sourceName').Set(src)
        v.GetAttribute('sourceType').Set(typ)
        v.CreateAttribute('driver:parameters:aov:format', Sdf.ValueTypeNames.Token).Set(fmt)
    kst.Save()
    kr = subprocess.run(['husk', '-V1', '-R', 'BRAY_HdKarma', '-s', '/Render/bake', ks],
                        capture_output=True, text=True)
    if kr.returncode != 0 or not os.path.exists(kexr):
        sys.exit('Karma failed:\n' + kr.stdout + kr.stderr)
    kp = {}
    inp = oiio.ImageInput.open(kexr)
    i = 0
    while inp.seek_subimage(i, 0):
        kp[inp.spec().getattribute('name')] = inp.read_image(oiio.FLOAT)
        i += 1
    inp.close()
    kc = kp['C'][..., :3].mean(-1)
    m = lum > 0.05
    ratio_k = kc[m] / lum[m]
    dn = np.linalg.norm(kp['N'][..., :3] - Nimg, axis=-1)[inner]
    print('Karma / Punk Ray C on lit texels: median %.4f (5-95%% %.4f..%.4f); N median diff %.4f'
          % (np.median(ratio_k), *np.percentile(ratio_k, [5, 95]), np.median(dn)))
    if abs(np.median(ratio_k) - 1) > 0.02:
        fails.append('Karma C ratio %.4f' % np.median(ratio_k))
    if np.median(dn) > 0.01:
        fails.append('Karma N differs (%.4f)' % np.median(dn))

for f in fails:
    print('FAIL ' + f)
print('PASS' if not fails else 'FAIL')
sys.exit(1 if fails else 0)
