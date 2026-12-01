"""Texture baking (GPUPLAN L10), "single" mode: the Karma Bake LOP's settings
(karma:global:bake_* on a RenderSettings prim per UDIM tile) bake a mesh's
outgoing radiance into its uv space.

Scene: two quads facing +z, uvs in tile 1001 and tile 1002, a diffuse material
whose base colour is a gradient image (R = u, G = v, repeating, raw) under a
uniform white dome. Along the normal the outgoing radiance is exactly the
albedo, so each tile's bake must reproduce the gradient image (8x8 block means
within noise; the outermost texels also see the repeating texture across the uv
seam under texture filtering, so they're left out), with coverage 1 inside.
The scene is in Punk Ray's default ACEScg: the raw texture's values are ACEScg,
and the colour var asks husk to write ACEScg (husk otherwise converts colour
vars from scene_linear ACEScg to Rec.709 on save).

  hython tests/bake/bake_single.py [--mode cpu|cpu-wf|gpu] [--out DIR]
"""
import argparse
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
args = ap.parse_args()
out = args.out or tempfile.mkdtemp(prefix='punkray-bake-')
os.makedirs(out, exist_ok=True)

N = 64
x = (np.arange(N) + 0.5) / N
grad = np.stack([0.1 + 0.8 * np.tile(x, (N, 1)),            # R = u (columns)
                 0.1 + 0.8 * np.tile(1 - x[:, None], (1, N)),  # G = v (rows, top = 1)
                 np.full((N, N), 0.3)], -1).astype(np.float32)
tex = os.path.join(out, 'grad.exr')
o = oiio.ImageOutput.create(tex)
o.open(tex, oiio.ImageSpec(N, N, 3, oiio.FLOAT))
o.write_image(grad)
o.close()

scene = os.path.join(out, 'bake.usda')
st = Usd.Stage.CreateNew(scene)
UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.y)
mesh = UsdGeom.Mesh.Define(st, '/World/low')
mesh.GetPointsAttr().Set(Vt.Vec3fArray([(-2, -1, 0), (0, -1, 0), (0, 1, 0), (-2, 1, 0),
                                        (0.1, -1, 0), (2.1, -1, 0), (2.1, 1, 0), (0.1, 1, 0)]))
mesh.GetFaceVertexCountsAttr().Set([4, 4])
mesh.GetFaceVertexIndicesAttr().Set([0, 1, 2, 3, 4, 5, 6, 7])
mesh.GetNormalsAttr().Set(Vt.Vec3fArray([(0, 0, 1)] * 8))
mesh.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
mesh.GetSubdivisionSchemeAttr().Set('none')
pv = UsdGeom.PrimvarsAPI(mesh).CreatePrimvar('st', Sdf.ValueTypeNames.TexCoord2fArray,
                                             UsdGeom.Tokens.vertex)
pv.Set(Vt.Vec2fArray([(0, 0), (1, 0), (1, 1), (0, 1), (1, 0), (2, 0), (2, 1), (1, 1)]))

mat = UsdShade.Material.Define(st, '/World/mat')
sh = UsdShade.Shader.Define(st, '/World/mat/surf')
sh.CreateIdAttr('UsdPreviewSurface')
sh.CreateInput('useSpecularWorkflow', Sdf.ValueTypeNames.Int).Set(1)
sh.CreateInput('specularColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0))
rd = UsdShade.Shader.Define(st, '/World/mat/st')
rd.CreateIdAttr('UsdPrimvarReader_float2')
rd.CreateInput('varname', Sdf.ValueTypeNames.Token).Set('st')
tx = UsdShade.Shader.Define(st, '/World/mat/tex')
tx.CreateIdAttr('UsdUVTexture')
tx.CreateInput('file', Sdf.ValueTypeNames.Asset).Set(tex)
tx.CreateInput('sourceColorSpace', Sdf.ValueTypeNames.Token).Set('raw')
tx.CreateInput('wrapS', Sdf.ValueTypeNames.Token).Set('repeat')
tx.CreateInput('wrapT', Sdf.ValueTypeNames.Token).Set('repeat')
tx.CreateInput('st', Sdf.ValueTypeNames.Float2).ConnectToSource(rd.ConnectableAPI(), 'result')
sh.CreateInput('diffuseColor', Sdf.ValueTypeNames.Color3f).ConnectToSource(
    tx.ConnectableAPI(), 'rgb')
mat.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), 'surface')
UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(mat)
dome = UsdLux.DomeLight.Define(st, '/World/dome')
dome.CreateIntensityAttr(1.0)

cam = UsdGeom.Camera.Define(st, '/World/cam')
UsdGeom.Xformable(cam).AddTranslateOp().Set(Gf.Vec3d(0, 0, 8))

exrs = {}
for udim in (1001, 1002):
    rs = UsdRender.Settings.Define(st, '/Render/bake_%d' % udim)
    rs.GetCameraRel().SetTargets(['/World/cam'])
    rs.GetResolutionAttr().Set(Gf.Vec2i(N, N))
    p = rs.GetPrim()
    for name, typ, val in (('karma:global:bake_mode', 'String', 'single'),
                           ('karma:global:bake_low', 'String', '/World/low'),
                           ('karma:global:bake_uv', 'String', 'st'),
                           ('karma:global:bake_udim', 'Int', udim),
                           ('pbrt:pixelSamples', 'Int', 256)):
        p.CreateAttribute(name, getattr(Sdf.ValueTypeNames, typ)).Set(val)
    p.CreateAttribute('disableMotionBlur', Sdf.ValueTypeNames.Bool).Set(True)
    if args.mode == 'cpu-wf':
        p.CreateAttribute('pbrt:integratorMode', Sdf.ValueTypeNames.String).Set('wavefront')
    if args.mode == 'gpu':
        p.CreateAttribute('pbrt:device', Sdf.ValueTypeNames.String).Set('gpu')
    prod = UsdRender.Product.Define(st, '/Render/bake_%d/product' % udim)
    exrs[udim] = os.path.join(out, 'bake_%d.exr' % udim)
    prod.GetProductNameAttr().Set(exrs[udim])
    v = UsdRender.Var.Define(st, '/Render/bake_%d/C' % udim)
    v.GetDataTypeAttr().Set('color4f')
    v.GetSourceNameAttr().Set('C')
    v.GetSourceTypeAttr().Set('raw')
    v.GetPrim().CreateAttribute('driver:parameters:aov:name', Sdf.ValueTypeNames.String,
                                custom=True).Set('C')
    v.GetPrim().CreateAttribute('driver:parameters:aov:husk:output_colorspace',
                                Sdf.ValueTypeNames.String, custom=True).Set('ACEScg')
    prod.GetOrderedVarsRel().AddTarget(v.GetPath())
    rs.GetProductsRel().SetTargets([prod.GetPath()])
st.GetRootLayer().Save()

expected = grad

fails = []
for udim, exr in exrs.items():
    r = subprocess.run(['husk', '-V1', '-R', 'HdPunkRayRendererPlugin', '-s',
                        '/Render/bake_%d' % udim, scene], capture_output=True, text=True)
    log = r.stdout + r.stderr
    with open(os.path.join(out, 'husk_%d.log' % udim), 'w') as f:
        f.write(log)
    if r.returncode != 0 or not os.path.exists(exr):
        sys.exit('husk failed:\n' + log)
    img = oiio.ImageInput.open(exr)
    a = img.read_image(oiio.FLOAT)
    img.close()
    rgb, alpha = a[..., :3], a[..., 3]
    d = (rgb - expected)[1:-1, 1:-1]
    blocks = np.abs(d.reshape(2, 31, 2, 31, 3).mean((1, 3)))
    fine = np.abs(d[:60, :60].reshape(6, 10, 6, 10, 3).mean((1, 3)))
    blocks = np.maximum(blocks.max(), fine.max())
    print('tile %d: mean %s (expected %s), 10x10 block |diff| max %.4f, pixel std %.4f, '
          'alpha %.3f..%.3f' % (udim, rgb.mean((0, 1)).round(4), expected.mean((0, 1)).round(4),
                                blocks.max(), d.std(), alpha.min(), alpha.max()))
    print('  near corners %s %s (expected %s %s)' % (
        rgb[1, 1].round(3), rgb[-2, -2].round(3), expected[1, 1].round(3),
        expected[-2, -2].round(3)))
    if blocks.max() > 0.01:
        fails.append('tile %d: block difference %.4f' % (udim, blocks.max()))
    if alpha.min() < 0.99:
        fails.append('tile %d: coverage %.3f' % (udim, alpha.min()))
    if 'Texture baking' in log:
        fails.append('tile %d: warned: %s' % (udim, [l for l in log.splitlines()
                                                    if 'Texture baking' in l][:1]))

for f in fails:
    print('FAIL ' + f)
print('PASS' if not fails else 'FAIL')
sys.exit(1 if fails else 0)
