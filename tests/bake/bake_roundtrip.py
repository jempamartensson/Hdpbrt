"""Texture baking round trip (GPUPLAN L10, "done when"): a lit object's diffuse
lighting baked to a texture and put back on it as an emission-only material
renders like the object itself.

Scene: a lat-long UV sphere (96 x 48, authored normals) with a grey diffuse
material under a distant light and a dim dome. The Karma Bake LOP (single
mode, lighting on, "Combined Diffuse" C<RD>.*L, padding on) bakes tile 1001;
the same sphere is then given a UsdPreviewSurface with no diffuse or specular
whose emissiveColor is the baked image (raw: the working space's numbers).
Rendered through an orthographic camera, the emissive sphere's beauty must
equal the original's diffuse render var (Lambert: view independent) inside
the silhouette: mean ratio within 1%, 95% of pixels within 5%.
Twice: with every image written in the working space (ACEScg) and the bake
read back raw, and as husk does by default (color render vars converted to the
EXR's Rec.709: Houdini 22's default OCIO config has scene_linear ACEScg) with
the bake read back as an ordinary texture, so a Rec.709 image becomes emission
in the working space (pbrt patch 79: Bradford, white stays white; before it the
emission came out bluish, R 0.96 / B 1.095).

  hython tests/bake/bake_roundtrip.py [--mode cpu|cpu-wf|gpu] [--out DIR]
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
from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade, Vt

ap = argparse.ArgumentParser()
ap.add_argument('--mode', default='cpu', choices=['cpu', 'cpu-wf', 'gpu'])
ap.add_argument('--out', default=None)
args = ap.parse_args()
out = args.out or tempfile.mkdtemp(prefix='punkray-bakeroundtrip-')
os.makedirs(out, exist_ok=True)
NU, NV, TEX, RES = 96, 48, 256, 128
fails = []


WORKING, TEXCS = True, 'raw'


def working_space_outputs(stage):
    if not WORKING:
        return
    for prim in stage.Traverse():
        if prim.GetTypeName() == 'RenderVar':
            prim.CreateAttribute('driver:parameters:aov:husk:output_colorspace',
                                 Sdf.ValueTypeNames.String, custom=True).Set('ACEScg')


def mode_attrs(prim):
    prim.CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(64)
    if args.mode == 'cpu-wf':
        prim.CreateAttribute('pbrt:integratorMode', Sdf.ValueTypeNames.String).Set('wavefront')
    if args.mode == 'gpu':
        prim.CreateAttribute('pbrt:device', Sdf.ValueTypeNames.String).Set('gpu')


def sphere(st):
    pts, uvs, cnt, idx = [], [], [], []
    for j in range(NV + 1):
        for i in range(NU + 1):
            u, v = i / NU, j / NV
            ph, th = 2 * math.pi * u, math.pi * v
            pts.append((math.sin(th) * math.cos(ph), -math.cos(th), -math.sin(th) * math.sin(ph)))
            uvs.append((u, v))
    for j in range(NV):
        for i in range(NU):
            a = j * (NU + 1) + i
            cnt.append(4)
            idx += [a, a + 1, a + NU + 2, a + NU + 1]
    m = UsdGeom.Mesh.Define(st, '/World/ball')
    m.GetPointsAttr().Set(Vt.Vec3fArray(pts))
    m.GetFaceVertexCountsAttr().Set(cnt)
    m.GetFaceVertexIndicesAttr().Set(idx)
    m.GetNormalsAttr().Set(Vt.Vec3fArray(pts))
    m.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    m.GetSubdivisionSchemeAttr().Set('none')
    UsdGeom.PrimvarsAPI(m).CreatePrimvar('st', Sdf.ValueTypeNames.TexCoord2fArray,
                                         UsdGeom.Tokens.vertex).Set(Vt.Vec2fArray(uvs))
    return m


def material(st, prim, texture=None):
    mat = UsdShade.Material.Define(st, '/World/mat')
    sh = UsdShade.Shader.Define(st, '/World/mat/surf')
    sh.CreateIdAttr('UsdPreviewSurface')
    sh.CreateInput('useSpecularWorkflow', Sdf.ValueTypeNames.Int).Set(1)
    sh.CreateInput('specularColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0))
    if texture is None:
        sh.CreateInput('diffuseColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0.6, 0.5, 0.4))
    else:
        sh.CreateInput('diffuseColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0))
        rd = UsdShade.Shader.Define(st, '/World/mat/st')
        rd.CreateIdAttr('UsdPrimvarReader_float2')
        rd.CreateInput('varname', Sdf.ValueTypeNames.Token).Set('st')
        tx = UsdShade.Shader.Define(st, '/World/mat/tex')
        tx.CreateIdAttr('UsdUVTexture')
        tx.CreateInput('file', Sdf.ValueTypeNames.Asset).Set(texture)
        tx.CreateInput('sourceColorSpace', Sdf.ValueTypeNames.Token).Set(TEXCS)
        tx.CreateInput('wrapS', Sdf.ValueTypeNames.Token).Set('repeat')
        tx.CreateInput('wrapT', Sdf.ValueTypeNames.Token).Set('clamp')
        tx.CreateInput('st', Sdf.ValueTypeNames.Float2).ConnectToSource(rd.ConnectableAPI(), 'result')
        sh.CreateInput('emissiveColor', Sdf.ValueTypeNames.Color3f).ConnectToSource(
            tx.ConnectableAPI(), 'rgb')
    mat.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), 'surface')
    UsdShade.MaterialBindingAPI.Apply(prim).Bind(mat)


def lights(st):
    sun = UsdLux.DistantLight.Define(st, '/World/sun')
    sun.CreateIntensityAttr(3.0)
    sun.CreateAngleAttr(0.0)
    L = Gf.Vec3d(0.6, 0.64, 0.48).GetNormalized()
    UsdGeom.Xformable(sun).AddTransformOp().Set(
        Gf.Matrix4d(1).SetRotate(Gf.Rotation(Gf.Vec3d(0, 0, 1), L)))
    UsdLux.DomeLight.Define(st, '/World/dome').CreateIntensityAttr(0.2)


def render(usd, settings, renderer='HdPunkRayRendererPlugin'):
    r = subprocess.run(['husk', '-V1', '-R', renderer, '-s', settings, usd],
                       capture_output=True, text=True, cwd=os.path.dirname(usd))
    log = r.stdout + r.stderr
    with open(usd + '.log', 'w') as f:
        f.write(log)
    if r.returncode != 0:
        sys.exit('husk failed:\n' + log)
    return log


def read(path):
    inp = oiio.ImageInput.open(path)
    if not inp:
        sys.exit('no image ' + path)
    a = inp.read_image(oiio.FLOAT)
    inp.close()
    return a[..., :3]


def run(variant):
    """One round trip: "acescg" (every image in the working space, the bake
    read back raw) or "rec709" (husk's default: colour vars written as
    Rec.709, the bake read back as an ordinary texture, auto)."""
    global WORKING, TEXCS
    WORKING, TEXCS = variant == 'acescg', ('raw' if variant == 'acescg' else 'auto')
    vdir = os.path.join(out, variant)
    os.makedirs(vdir, exist_ok=True)
    hou.hipFile.clear(suppress_save_prompt=True)
    # 1. Bake the lit sphere's combined diffuse with the Karma Bake LOP.
    geo = os.path.join(vdir, 'geo.usda')
    st = Usd.Stage.CreateNew(geo)
    UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.y)
    material(st, sphere(st).GetPrim())
    lights(st)
    st.GetRootLayer().Save()
    sub = hou.node('/stage').createNode('sublayer')
    sub.parm('filepath1').set(geo)
    b = hou.node('/stage').createNode('karmatexturebaker')
    b.setInput(0, sub)
    b.parm('bakemode').set('single')
    b.parm('bakemeshsingle').set('/World/ball')
    b.parm('resolutionx').set(TEX)
    b.parm('resolutiony').set(TEX)
    b.parm('image_format').set('exr')
    b.parm('picture').set(os.path.join(vdir, 'bake_<UDIM>.exr'))
    b.parm('aov_Nt').set(0)
    b.parm('enable_lighting').set(1)
    b.parm('aov_combineddiffuse').set(1)
    b.cook(force=True)
    bake_usd = os.path.join(vdir, 'bake.usda')
    b.stage().Export(bake_usd)
    bst = Usd.Stage.Open(bake_usd)
    mode_attrs(bst.GetPrimAtPath('/Render/karmabake_1001'))
    working_space_outputs(bst)
    bst.Save()
    log = render(bake_usd, '/Render/karmabake_1001')
    if 'Texture baking' in log or 'isn\'t supported' in log:
        fails.append('bake warned: %s' % [l.strip() for l in log.splitlines()
                                           if 'Texture baking' in l or 'supported' in l][:2])
    baked = [f for f in os.listdir(vdir) if f.startswith('bake_1001') and 'combineddiffuse' in f]
    if not baked:
        sys.exit('no baked image in ' + vdir)
    texture = os.path.join(vdir, baked[0])


    def camera_scene(path, texture):
        s = Usd.Stage.CreateNew(path)
        UsdGeom.SetStageUpAxis(s, UsdGeom.Tokens.y)
        material(s, sphere(s).GetPrim(), texture)
        if texture is None:
            lights(s)
        cam = UsdGeom.Camera.Define(s, '/World/cam')
        cam.GetProjectionAttr().Set(UsdGeom.Tokens.orthographic)
        cam.GetHorizontalApertureAttr().Set(24.0)  # tenths of a unit: 2.4 wide
        cam.GetVerticalApertureAttr().Set(24.0)
        UsdGeom.Xformable(cam).AddTranslateOp().Set(Gf.Vec3d(0, 0, 5))
        rs = UsdRender.Settings.Define(s, '/Render/cam')
        rs.GetCameraRel().SetTargets(['/World/cam'])
        rs.GetResolutionAttr().Set(Gf.Vec2i(RES, RES))
        mode_attrs(rs.GetPrim())
        prod = UsdRender.Product.Define(s, '/Render/cam/product')
        img = path.replace('.usda', '.exr')
        prod.GetProductNameAttr().Set(img)
        v = UsdRender.Var.Define(s, '/Render/cam/vdir')
        v.GetDataTypeAttr().Set('color3f')
        v.GetSourceNameAttr().Set('C' if texture else 'C<RD>.*L')
        v.GetSourceTypeAttr().Set('raw' if texture else 'lpe')
        v.GetPrim().CreateAttribute('driver:parameters:aov:name', Sdf.ValueTypeNames.String,
                                    custom=True).Set('vdir')
        prod.GetOrderedVarsRel().AddTarget(v.GetPath())
        rs.GetProductsRel().SetTargets([prod.GetPath()])
        working_space_outputs(s)
        s.GetRootLayer().Save()
        render(path, '/Render/cam')
        return read(img)


    # 2. The original's diffuse and the emissive copy, through the same camera.
    ref = camera_scene(os.path.join(vdir, 'diffuse.usda'), None)
    emit = camera_scene(os.path.join(vdir, 'emissive.usda'), texture)
    c = (np.arange(RES) + 0.5) / RES * 2.4 - 1.2
    xx, yy = np.meshgrid(c, -c)
    inside = xx * xx + yy * yy < 0.9 ** 2
    lit = inside & (ref.mean(-1) > 0.05)
    ratio = emit[lit].mean() / ref[lit].mean()
    rel = np.abs(emit - ref).mean(-1)[lit] / ref.mean(-1)[lit]
    print('%s %s: emissive / diffuse mean ratio %.4f over %d pixels, |rel diff| median %.4f, '
          '95%% %.4f' % (variant, args.mode, ratio, lit.sum(), np.median(rel), np.percentile(rel, 95)))
    if abs(ratio - 1) > 0.01:
        fails.append('%s: mean ratio %.4f' % (variant, ratio))
    if np.percentile(rel, 95) > 0.05:
        fails.append('%s: 95th percentile relative difference %.4f'
                     % (variant, np.percentile(rel, 95)))


for variant in ('acescg', 'rec709'):
    run(variant)

for f in fails:
    print('FAIL ' + f)
print('PASS' if not fails else 'FAIL')
sys.exit(1 if fails else 0)
