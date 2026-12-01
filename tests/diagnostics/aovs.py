# Copyright 2026 Jens Mårtensson. Part of Punk Ray.
# SPDX-License-Identifier: Apache-2.0
#
# GPUPLAN L15: render vars through husk.
#
#   hython tests/diagnostics/aovs.py [--out DIR]
#
# A sphere under a dome light, rendered with husk and a render product whose
# beauty is the render var "C" (sourceName C, the way Solaris writes it) plus
# vars Punk Ray doesn't produce yet. Checks: the beauty isn't black (it used
# to be: only a binding named "color" started pbrt), and every var Punk Ray
# can't fill is listed as a problem. Exit 0 on pass.
import argparse, os, subprocess, sys, tempfile
import OpenImageIO as oiio
from pxr import Usd, UsdGeom, UsdLux, UsdRender, Gf, Sdf

ap = argparse.ArgumentParser()
ap.add_argument('--out', default=None)
args = ap.parse_args()
out = args.out or tempfile.mkdtemp(prefix='punkray-aovs-')
os.makedirs(out, exist_ok=True)
exr = os.path.join(out, 'aovs.exr')

# name: (dataType, sourceName, sourceType)
VARS = {'C': ('color4f', 'C', 'raw'),
        'N': ('normal3f', 'N', 'primvar'),
        'P': ('point3f', 'P', 'raw'),
        'albedo': ('color3f', 'albedo', 'raw'),
        'diffuse': ('color3f', 'C<RD>.*L', 'lpe'),
        'depth': ('float', 'depth', 'raw')}
SUPPORTED = {'C'}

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
    if name in SUPPORTED:
        continue
    if 'render var %s (%s) isn\'t supported yet' % (name, source) not in log:
        fails.append('%s not reported as a problem' % name)
for f in fails:
    print('FAIL ' + f)
print('PASS' if not fails else 'FAIL')
sys.exit(1 if fails else 0)
