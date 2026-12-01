# Copyright 2026 Jens Mårtensson. Part of Punk Ray.
# SPDX-License-Identifier: Apache-2.0
#
# GPUPLAN L15: render vars through husk.
#
#   hython tests/diagnostics/aovs.py [--out DIR] [--mode cpu|cpu-wf|gpu]
#
# A unit sphere at the origin under a dome light, camera at z = 6, rendered
# with husk and a render product whose beauty is the render var "C"
# (sourceName C, the way Solaris writes it) plus first-hit AOVs. Checks: the
# beauty isn't black (it used to be: only a binding named "color" started
# pbrt); on pixels fully on the sphere |P| = 1, N = Ng = P, Pz = 6 - P.z,
# albedo = 0.18 (UsdPreviewSurface's default), uv in [0, 1]; vars Punk Ray
# can't fill are listed as problems. Exit 0 on pass.
import argparse, os, subprocess, sys, tempfile
import OpenImageIO as oiio
from pxr import Usd, UsdGeom, UsdLux, UsdRender, Gf, Sdf

ap = argparse.ArgumentParser()
ap.add_argument('--out', default=None)
ap.add_argument('--mode', default='cpu', choices=['cpu', 'cpu-wf', 'gpu'])
args = ap.parse_args()
out = args.out or tempfile.mkdtemp(prefix='punkray-aovs-')
os.makedirs(out, exist_ok=True)
exr = os.path.join(out, 'aovs.exr')

# name: (dataType, sourceName, sourceType)
VARS = {'C': ('color4f', 'C', 'raw'),
        'N': ('normal3f', 'N', 'primvar'),
        'Ng': ('normal3f', 'Ng', 'raw'),
        'P': ('point3f', 'P', 'raw'),
        'albedo': ('color3f', 'albedo', 'raw'),
        'uv': ('float2', 'uv', 'raw'),
        'diffuse': ('color3f', 'C<RD>.*L', 'lpe'),
        'Pz': ('float', 'Pz', 'raw')}
SUPPORTED = {'C', 'N', 'Ng', 'P', 'albedo', 'uv', 'Pz'}

scene = os.path.join(out, 'scene.usda')
st = Usd.Stage.CreateNew(scene)
UsdGeom.Sphere.Define(st, '/World/ball')
UsdLux.DomeLight.Define(st, '/World/dome')
cam = UsdGeom.Camera.Define(st, '/World/cam')
cam.AddTranslateOp().Set(Gf.Vec3d(0, 0, 6))
rs = UsdRender.Settings.Define(st, '/Render/settings')
rs.GetCameraRel().SetTargets(['/World/cam'])
rs.GetResolutionAttr().Set(Gf.Vec2i(160, 120))
rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(16)
if args.mode == 'cpu-wf':
    rs.GetPrim().CreateAttribute('pbrt:integratorMode', Sdf.ValueTypeNames.String).Set('wavefront')
if args.mode == 'gpu':
    rs.GetPrim().CreateAttribute('pbrt:device', Sdf.ValueTypeNames.String).Set('gpu')
prod = UsdRender.Product.Define(st, '/Render/product')
prod.GetProductNameAttr().Set(exr)
rs.GetProductsRel().SetTargets([prod.GetPath()])
for name, (dtype, source, stype) in VARS.items():
    v = UsdRender.Var.Define(st, '/Render/vars/' + name)
    v.GetDataTypeAttr().Set(dtype)
    v.GetSourceNameAttr().Set(source)
    v.GetSourceTypeAttr().Set(stype)
    v.GetPrim().CreateAttribute('driver:parameters:aov:name', Sdf.ValueTypeNames.String,
                                custom=True).Set(name)
    prod.GetOrderedVarsRel().AddTarget(v.GetPath())
st.GetRootLayer().Save()

r = subprocess.run(['husk', '-V1', '-R', 'HdPunkRayRendererPlugin', '-s', '/Render/settings',
                    scene], capture_output=True, text=True)
log = r.stdout + r.stderr
fails = []
if r.returncode != 0 or not os.path.exists(exr):
    sys.exit('husk failed:\n' + log)
buf = oiio.ImageBuf(exr)
names = list(buf.spec().channelnames)
stats = oiio.ImageBufAlgo.computePixelStats(buf)
avg = dict(zip(names, stats.avg))
print('channels: %s' % ' '.join(names))
beauty = [avg.get(c, 0.0) for c in ('R', 'G', 'B')]
print('beauty average %.3f %.3f %.3f' % tuple(beauty))
if min(beauty) < 0.05:
    fails.append('beauty is black')
for name, (_, source, _) in VARS.items():
    reported = 'render var %s (%s) isn\'t supported yet' % (name, source) in log
    if name not in SUPPORTED and not reported:
        fails.append('%s not reported as a problem' % name)
    if name in SUPPORTED and reported:
        fails.append('%s reported as unsupported' % name)

import numpy as np
# husk writes one EXR part per render var, named by driver:parameters:aov:name.
parts = {}
inp = oiio.ImageInput.open(exr)
i = 0
while inp.seek_subimage(i, 0):
    parts[inp.spec().getattribute('name')] = inp.read_image(oiio.FLOAT)
    i += 1
inp.close()


def chans(var, n):
    a = parts.get(var)
    if a is None or a.shape[2] != n:
        fails.append('%s: part %s' % (var, None if a is None else a.shape))
        return None
    return a


P, N, Ng = chans('P', 3), chans('N', 3), chans('Ng', 3)
alb, uv, pz = chans('albedo', 3), chans('uv', 2), chans('Pz', 1)
if P is not None:
    r = np.linalg.norm(P, axis=2)
    inner = np.abs(r - 1) < 2e-3  # pixels fully on the sphere (edges mix in 0)
    print('pixels fully on the sphere: %d' % inner.sum())
    if inner.sum() < 1000:
        fails.append('P: only %d pixels with |P| = 1' % inner.sum())
    if (P[inner][:, 2] < 0).any():
        fails.append('P: back of the sphere visible')

    def close(var, a, b, tol):
        err = np.abs(a - b).max() if a.size else 0
        print('%-7s max error %.2e' % (var, err))
        if not err <= tol:
            fails.append('%s: max error %.3g > %g' % (var, err, tol))

    # On the unit sphere N = Ng = P per sample, so their pixel means agree too.
    for var, a in (('N', N), ('Ng', Ng)):
        if a is not None:
            close(var, a[inner], P[inner], 1e-3)
    if pz is not None:
        # The nearest hit in the pixel, P the mean: equal where the sphere
        # faces the camera, never behind the mean elsewhere.
        e = pz[inner][:, 0] - (6.0 - P[inner][:, 2])
        front = P[inner][:, 2] > 0.95
        close('Pz', e[front], 0.0, 1e-2)
        if e.max() > 1e-4:
            fails.append('Pz: %.3g behind the mean hit' % e.max())
        if pz[0, 0] != 0:  # no hit: the render var's clear value
            fails.append('Pz: background %g' % pz[0, 0])
    if alb is not None:  # spectral noise per pixel; the mean is exact
        close('albedo', alb[inner].mean(axis=0), 0.18, 2e-3)
        close('albedo per pixel', alb[inner], 0.18, 5e-2)
    if uv is not None:
        u = uv[inner]
        print('uv      %.3f..%.3f, %.3f..%.3f' % (u[:, 0].min(), u[:, 0].max(),
                                                  u[:, 1].min(), u[:, 1].max()))
        if u.min() < -1e-4 or u.max() > 1 + 1e-4 or np.ptp(u[:, 1]) < 0.2:
            fails.append('uv out of range or flat')
for f in fails:
    print('FAIL ' + f)
print('PASS' if not fails else 'FAIL')
sys.exit(1 if fails else 0)
