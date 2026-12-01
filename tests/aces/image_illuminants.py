"""Images that emit light, in the ACEScg working space, vs Karma (pbrt patch 79).

An unlabeled linear EXR of one color (0.8, 0.5, 0.3), read as Rec.709 by both
renderers, used (1) as a dome's texture over a white diffuse quad and (2) as a
quad's UsdPreviewSurface emissiveColor. Rendered by Karma CPU and Punk Ray with
husk under Houdini's ACES cg-config; the quad's centre must agree within 1% per
channel. Before patch 79 pbrt made the image's spectra with Rec.709's D65
white, bluish in an ACEScg render (about R -4%, B +9%); now the image is
converted to the working space with Bradford adaptation, as Karma does.
Checked 2026-12-01: dome 0.6740 0.5181 0.3317 vs Karma 0.6731 0.5173 0.3315,
emission 0.6743 0.5182 0.3316 vs 0.6743 0.5186 0.3323.

  hython tests/aces/image_illuminants.py [--mode cpu|cpu-wf|gpu] [--out DIR]
"""
import argparse
import glob
import os
import subprocess
import sys
import tempfile

import numpy as np
import OpenImageIO as oiio
from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdShade, Vt

ap = argparse.ArgumentParser()
ap.add_argument('--mode', default='cpu', choices=['cpu', 'cpu-wf', 'gpu'])
ap.add_argument('--out', default=None)
args = ap.parse_args()
out = args.out or tempfile.mkdtemp(prefix='punkray-imageilluminants-')
os.makedirs(out, exist_ok=True)
hfs = os.environ.get('HFS', '/opt/hfs22.0.508')
ocio = sorted(glob.glob(os.path.join(hfs, 'packages/ocio/cg-config-*.ocio')))[0]

tex = os.path.join(out, 'color.exr')
o = oiio.ImageOutput.create(tex)
o.open(tex, oiio.ImageSpec(32, 16, 3, oiio.FLOAT))
o.write_image(np.tile(np.array([0.8, 0.5, 0.3], np.float32), (16, 32, 1)))
o.close()


def scene(kind):
    path = os.path.join(out, kind + '.usda')
    st = Usd.Stage.CreateNew(path)
    UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.y)
    q = UsdGeom.Mesh.Define(st, '/World/quad')
    q.GetPointsAttr().Set(Vt.Vec3fArray([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)]))
    q.GetFaceVertexCountsAttr().Set([4])
    q.GetFaceVertexIndicesAttr().Set([0, 1, 2, 3])
    q.GetSubdivisionSchemeAttr().Set('none')
    UsdGeom.PrimvarsAPI(q).CreatePrimvar('st', Sdf.ValueTypeNames.TexCoord2fArray,
                                         UsdGeom.Tokens.vertex).Set(
        Vt.Vec2fArray([(0, 0), (1, 0), (1, 1), (0, 1)]))
    m = UsdShade.Material.Define(st, '/World/m')
    sh = UsdShade.Shader.Define(st, '/World/m/s')
    sh.CreateIdAttr('UsdPreviewSurface')
    sh.CreateInput('useSpecularWorkflow', Sdf.ValueTypeNames.Int).Set(1)
    sh.CreateInput('specularColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0))
    if kind == 'dome':
        sh.CreateInput('diffuseColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(1))
        UsdLux.DomeLight.Define(st, '/World/dome').CreateTextureFileAttr().Set(tex)
    else:
        sh.CreateInput('diffuseColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0))
        t = UsdShade.Shader.Define(st, '/World/m/t')
        t.CreateIdAttr('UsdUVTexture')
        t.CreateInput('file', Sdf.ValueTypeNames.Asset).Set(tex)
        r = UsdShade.Shader.Define(st, '/World/m/r')
        r.CreateIdAttr('UsdPrimvarReader_float2')
        r.CreateInput('varname', Sdf.ValueTypeNames.Token).Set('st')
        t.CreateInput('st', Sdf.ValueTypeNames.Float2).ConnectToSource(r.ConnectableAPI(), 'result')
        sh.CreateInput('emissiveColor', Sdf.ValueTypeNames.Color3f).ConnectToSource(
            t.ConnectableAPI(), 'rgb')
    m.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), 'surface')
    UsdShade.MaterialBindingAPI.Apply(q.GetPrim()).Bind(m)
    cam = UsdGeom.Camera.Define(st, '/World/cam')
    UsdGeom.Xformable(cam).AddTranslateOp().Set(Gf.Vec3d(0, 0, 3))
    st.Save()
    return path


def render(path, renderer):
    exr = path.replace('.usda', '_%s.exr' % renderer)
    env = dict(os.environ, OCIO=ocio)
    if renderer != 'BRAY_HdKarma' and args.mode == 'cpu-wf':
        env['PUNKRAY_INTEGRATOR_MODE'] = 'wavefront'
    if renderer != 'BRAY_HdKarma' and args.mode == 'gpu':
        env['PUNKRAY_DEVICE'] = 'gpu'
    r = subprocess.run(['husk', '-V0', '-R', renderer, '--res', '64', '64', '-c', '/World/cam',
                        '--pixel-samples', '64', '-o', exr, path], capture_output=True,
                       text=True, env=env)
    if r.returncode != 0 or not os.path.exists(exr):
        sys.exit('%s failed:\n%s%s' % (renderer, r.stdout, r.stderr))
    i = oiio.ImageInput.open(exr)
    a = i.read_image(oiio.FLOAT)
    i.close()
    return a[24:40, 24:40, :3].reshape(-1, 3).mean(0)


fails = []
for kind in ('dome', 'emission'):
    path = scene(kind)
    k, p = render(path, 'BRAY_HdKarma'), render(path, 'HdPunkRayRendererPlugin')
    ratio = p / k
    print('%-8s Karma %s  Punk Ray %s  ratio %s' % (kind, k.round(4), p.round(4), ratio.round(4)))
    if np.abs(ratio - 1).max() > 0.01:
        fails.append('%s differs from Karma (%s)' % (kind, ratio.round(4)))
for f in fails:
    print('FAIL ' + f)
print('PASS' if not fails else 'FAIL')
sys.exit(1 if fails else 0)
