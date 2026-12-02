"""Mesh orientation: a leftHanded mesh (faces wound clockwise) must render as
its rightHanded twin (the same faces wound the other way).

Subsurface materials show it best: the walk decides inside from outside by
the normal, and a mesh turned inside out renders black. Spheres as quad
meshes, subdivided (smooth normals computed by the delegate) and not
(scheme none, flat), each rightHanded and leftHanded; the pairs must agree.

  hython tests/geometry/orientation.py [--mode cpu|cpu-wf|gpu] [--out DIR]
"""
import argparse
import math
import os
import subprocess
import sys
import tempfile

import numpy as np
import OpenImageIO as oiio
from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade

ap = argparse.ArgumentParser()
ap.add_argument('--mode', default='cpu', choices=['cpu', 'cpu-wf', 'gpu'])
ap.add_argument('--out', default=None)
args = ap.parse_args()
out = args.out or tempfile.mkdtemp(prefix='punkray-orient-')
os.makedirs(out, exist_ok=True)


def sphere_quads(nu=24, nv=12):
    pts = [(0, 1, 0)]
    for j in range(1, nv):
        th = math.pi * j / nv
        for i in range(nu):
            ph = 2 * math.pi * i / nu
            pts.append((math.sin(th) * math.cos(ph), math.cos(th), math.sin(th) * math.sin(ph)))
    pts.append((0, -1, 0))
    ring = lambda j, i: 1 + (j - 1) * nu + i % nu
    faces = []
    for i in range(nu):  # counter-clockwise seen from outside (rightHanded)
        faces.append([0, ring(1, i + 1), ring(1, i)])
    for j in range(1, nv - 1):
        for i in range(nu):
            faces.append([ring(j, i), ring(j, i + 1), ring(j + 1, i + 1), ring(j + 1, i)])
    for i in range(nu):
        faces.append([len(pts) - 1, ring(nv - 1, i), ring(nv - 1, i + 1)])
    return pts, faces


st = Usd.Stage.CreateNew(os.path.join(out, 'orientation.usda'))
UsdGeom.SetStageUpAxis(st, 'Y')
m = UsdShade.Material.Define(st, '/W/skin')
s = UsdShade.Shader.Define(st, '/W/skin/s')
s.CreateIdAttr('ND_open_pbr_surface_surfaceshader')
s.CreateInput('subsurface_weight', Sdf.ValueTypeNames.Float).Set(1)
s.CreateInput('subsurface_color', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0.8, 0.5, 0.4))
s.CreateInput('subsurface_radius', Sdf.ValueTypeNames.Float).Set(0.05)
s.CreateOutput('out', Sdf.ValueTypeNames.Token)
m.CreateSurfaceOutput('mtlx').ConnectToSource(s.ConnectableAPI(), 'out')
pts, faces = sphere_quads()
CASES = [('cc_right', 'catmullClark', False), ('cc_left', 'catmullClark', True),
         ('none_right', 'none', False), ('none_left', 'none', True)]
for k, (name, scheme, left) in enumerate(CASES):
    mesh = UsdGeom.Mesh.Define(st, '/W/' + name)
    mesh.GetPointsAttr().Set(pts)
    fs = [f[::-1] for f in faces] if left else faces
    mesh.GetFaceVertexCountsAttr().Set([len(f) for f in fs])
    mesh.GetFaceVertexIndicesAttr().Set([i for f in fs for i in f])
    mesh.GetSubdivisionSchemeAttr().Set(scheme)
    mesh.GetOrientationAttr().Set('leftHanded' if left else 'rightHanded')
    UsdGeom.Xformable(mesh).AddTranslateOp().Set(Gf.Vec3d(2.5 * k - 3.75, 0, 0))
    UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(m)
key = UsdLux.DistantLight.Define(st, '/W/sun')
key.CreateIntensityAttr(3)
key.CreateAngleAttr(5)
UsdGeom.Xformable(key).AddRotateXYZOp().Set(Gf.Vec3f(-40, 30, 0))
UsdLux.DomeLight.Define(st, '/W/dome').CreateIntensityAttr(0.3)
cam = UsdGeom.Camera.Define(st, '/W/cam')
cam.CreateProjectionAttr('orthographic')
cam.CreateHorizontalApertureAttr(110)
cam.CreateVerticalApertureAttr(27.5)
UsdGeom.Xformable(cam).AddTranslateOp().Set(Gf.Vec3d(0, 0, 10))
rs = UsdRender.Settings.Define(st, '/Render/rs')
rs.CreateCameraRel().SetTargets(['/W/cam'])
rs.CreateResolutionAttr(Gf.Vec2i(800, 200))
rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(64)
st.Save()

exr = os.path.join(out, 'orientation_%s.exr' % args.mode)
env = dict(os.environ)
if args.mode == 'gpu':
    env['PUNKRAY_DEVICE'] = 'gpu'
if args.mode == 'cpu-wf':
    env['PUNKRAY_INTEGRATOR_MODE'] = 'wavefront'
r = subprocess.run(['husk', '-R', 'HdPunkRayRendererPlugin', '-s', '/Render/rs', '-o', exr,
                    st.GetRootLayer().realPath], env=env, capture_output=True, text=True)
if r.returncode != 0 or not os.path.exists(exr):
    print('FAIL: render', r.stdout[-500:], r.stderr[-500:])
    sys.exit(1)
img = oiio.ImageInput.open(exr).read_image(oiio.FLOAT)[..., :3]
W = img.shape[1]
centre = lambda k: int(round(W / 2 + (2.5 * k - 3.75) * W / 11))  # aperture 11 units
means = [img[:, centre(k) - 60:centre(k) + 60].mean() for k in range(4)]
ok = True
for a, b in [(0, 1), (2, 3)]:
    ratio = means[b] / max(means[a], 1e-6)
    good = abs(ratio - 1) < 0.02 and means[a] > 0.05
    ok &= good
    print('%s vs %s: %.4f %.4f ratio %.4f %s' % (CASES[a][0], CASES[b][0], means[a], means[b],
                                                  ratio, 'ok' if good else 'BAD'))
print(('PASS' if ok else 'FAIL') + ' (%s)' % exr)
sys.exit(0 if ok else 1)
