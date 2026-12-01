# Copyright 2026 Jens Mårtensson. Part of Punk Ray.
# SPDX-License-Identifier: Apache-2.0
#
# GPUPLAN L11.2: the metadata husk writes into Punk Ray's EXRs (UsdRenderers.json
# "husk.metadata", from HdPunkRayRenderDelegate::GetRenderStats).
#
#   hython tests/diagnostics/exr_metadata.py [--out DIR] [--karma]
#
# Renders a small scene with husk and checks the EXR header: Software and
# commit, engine, spp, render settings, render time, memory, time to first
# pixel, clip range from the camera, and worldToCamera/worldToNDC. With
# --karma the same scene is rendered with Karma CPU and the camera matrices
# must match Karma's (the convention compositing tools expect). Exit 0 on pass.
import argparse, json, os, subprocess, sys, tempfile
import OpenImageIO as oiio
from pxr import Usd, UsdGeom, UsdLux, UsdRender, Gf, Sdf

ap = argparse.ArgumentParser()
ap.add_argument('--out', default=None)
ap.add_argument('--karma', action='store_true')
args = ap.parse_args()
out = args.out or tempfile.mkdtemp(prefix='punkray-exrmeta-')
os.makedirs(out, exist_ok=True)

SPP = 64
scene = os.path.join(out, 'scene.usda')
st = Usd.Stage.CreateNew(scene)
UsdGeom.Sphere.Define(st, '/World/ball')
UsdLux.DomeLight.Define(st, '/World/dome')
cam = UsdGeom.Camera.Define(st, '/World/cam')
cam.GetFocalLengthAttr().Set(35.0)
cam.GetClippingRangeAttr().Set(Gf.Vec2f(0.25, 80.0))
cam.AddTranslateOp().Set(Gf.Vec3d(1.0, 2.0, 6.0))
cam.AddRotateXYZOp().Set(Gf.Vec3f(-15.0, 10.0, 0.0))
rs = UsdRender.Settings.Define(st, '/Render/settings')
rs.GetCameraRel().SetTargets(['/World/cam'])
rs.GetResolutionAttr().Set(Gf.Vec2i(160, 120))
rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(SPP)
st.GetRootLayer().Save()


def husk(renderer, exr):
    cmd = ['husk', '-R', renderer, '-c', '/World/cam', '-o', exr, scene]
    if renderer.startswith('BRAY'):
        cmd[1:1] = ['-s', '/Render/settings']
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(exr):
        sys.exit('husk %s failed:\n%s%s' % (renderer, r.stdout, r.stderr))
    spec = oiio.ImageInput.open(exr).spec()
    return {a.name: a.value for a in spec.extra_attribs}


meta = husk('HdPunkRayRendererPlugin', os.path.join(out, 'punkray.exr'))
problems = []


def expect(cond, msg):
    if not cond:
        problems.append(msg)


def mat(v):
    return Gf.Matrix4d(*[[float(v[4 * r + c]) for c in range(4)] for r in range(4)])


expect('Punk Ray' in str(meta.get('Software', '')), 'Software %r' % meta.get('Software'))
expect(meta.get('punkray:commit'), 'no punkray:commit')
expect(meta.get('punkray:engine') == 'cpu', 'engine %r' % meta.get('punkray:engine'))
expect(meta.get('punkray:spp') == float(SPP), 'spp %r' % meta.get('punkray:spp'))
expect('pbrt:pixelSamples' in str(meta.get('punkray:renderSettings', '')),
       'renderSettings %r' % meta.get('punkray:renderSettings'))
expect(float(meta.get('renderTime', 0)) > 0, 'renderTime %r' % meta.get('renderTime'))
expect(float(meta.get('renderMemory', 0)) > 1 << 20, 'renderMemory %r' % meta.get('renderMemory'))
ttfp = float(meta.get('punkray:timeToFirstPixel', -1))
expect(0 < ttfp <= float(meta.get('renderTime', 0)), 'timeToFirstPixel %r' % ttfp)
expect(abs(float(meta.get('clipNear', 0)) - 0.25) < 1e-4 and
       abs(float(meta.get('clipFar', 0)) - 80.0) < 1e-2,
       'clip %r %r' % (meta.get('clipNear'), meta.get('clipFar')))
expect(meta.get('HostComputer'), 'no HostComputer')
# Karma's convention: camera space looks down +z.
w2c_expected = cam.ComputeLocalToWorldTransform(Usd.TimeCode.Default()).GetInverse() * \
    Gf.Matrix4d(Gf.Vec4d(1, 1, -1, 1))
w2c = mat(meta.get('worldToCamera_d', [0] * 16))
expect(Gf.IsClose(w2c, w2c_expected, 1e-5), 'worldToCamera_d\n%s\nexpected\n%s' % (w2c, w2c_expected))

if args.karma:
    k = husk('BRAY_HdKarma', os.path.join(out, 'karma.exr'))
    for key in ('worldToCamera_d', 'worldToNDC_d'):
        expect(Gf.IsClose(mat(meta.get(key, [0] * 16)), mat(k.get(key, [1] * 16)), 1e-4),
               '%s differs from Karma:\n%s\nkarma\n%s' % (key, mat(meta.get(key, [0] * 16)),
                                                        mat(k.get(key, [1] * 16))))
    for key in ('clipNear', 'clipFar'):
        expect(abs(float(meta.get(key, 0)) - float(k.get(key, 1))) < 1e-3 * max(1, float(k.get(key, 1))),
               '%s %r, Karma %r' % (key, meta.get(key), k.get(key)))

for kname in sorted(meta):
    v = meta[kname]
    s = str(v)
    print('  %-28s %s' % (kname, s if len(s) < 100 else s[:97] + '...'))
for p in problems:
    print('FAIL ' + p)
print('PASS' if not problems else 'FAIL')
sys.exit(1 if problems else 0)
