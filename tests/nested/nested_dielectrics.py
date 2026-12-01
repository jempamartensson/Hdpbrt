# Copyright 2026 Jens Mårtensson. Part of Punk Ray.
# SPDX-License-Identifier: Apache-2.0
#
# GPUPLAN L13: nested dielectrics (Karma's dielectric priority) through husk.
#
#   hython tests/nested/nested_dielectrics.py [--out DIR] [--mode cpu|cpu-wf|gpu]
#
# A glass ball shell (one mesh: an outer sphere and a reversed inner one, IOR
# 1.5) filled with coloured water (OpenPBR, IOR 1.333, an interior absorption
# medium from transmission_color/depth) that overlaps into the glass wall, on a
# checker floor under a dome and a distant light. Three renders:
# - nested: the water has primvars:karma:object:dielectricpriority = 1, the
#   glass none (Karma's default 0, higher): inside the glass wall the water
#   loses, so its surface there is a false interface;
# - reference: the glass shell's outer sphere and, in place of its inner one,
#   a single water/glass interface (IOR 1.333/1.5, the water medium inside);
# - naive: as nested without the priority (every surface assumes air outside).
# Checks: nested matches the reference (8x8 block means: no difference beyond
# noise), naive doesn't.
# Exit 0 on pass.
import argparse, math, os, subprocess, sys, tempfile
import numpy as np
import OpenImageIO as oiio
from pxr import Usd, UsdGeom, UsdLux, UsdRender, UsdShade, Gf, Sdf, Vt

ap = argparse.ArgumentParser()
ap.add_argument('--out', default=None)
ap.add_argument('--mode', default='cpu', choices=['cpu', 'cpu-wf', 'gpu'])
args = ap.parse_args()
out = args.out or tempfile.mkdtemp(prefix='punkray-nested-')
os.makedirs(out, exist_ok=True)
SPP = 64
RES = (240, 180)
F, C3, I = Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Color3f, Sdf.ValueTypeNames.Int
# OpenPBR water: its transmission colour is the interior medium only (no
# surface tint, which a false interface would rightly skip).
WATER = dict(transmission_color=(C3, Gf.Vec3f(0.25, 0.65, 0.95)), transmission_depth=(F, 1.0))


def sphere(r, n=96, flip=False):
    """UV sphere points, counts and indices (outward normals unless flip)."""
    pts = [(0, r, 0)]
    for i in range(1, n // 2):
        th = math.pi * i / (n // 2)
        for j in range(n):
            ph = 2 * math.pi * j / n
            pts.append((r * math.sin(th) * math.cos(ph), r * math.cos(th),
                        r * math.sin(th) * math.sin(ph)))
    pts.append((0, -r, 0))
    rings, bottom = n // 2 - 1, len(pts) - 1
    at = lambda i, j: 1 + i * n + j % n
    faces = []
    for j in range(n):
        faces.append([0, at(0, j + 1), at(0, j)])
    for i in range(rings - 1):
        for j in range(n):
            faces.append([at(i, j), at(i, j + 1), at(i + 1, j + 1), at(i + 1, j)])
    for j in range(n):
        faces.append([bottom, at(rings - 1, j), at(rings - 1, j + 1)])
    if flip:
        faces = [f[::-1] for f in faces]
    return pts, faces


def mesh(st, path, parts, mat, priority=None):
    pts, faces = [], []
    for p, f in parts:
        faces += [[i + len(pts) for i in face] for face in f]
        pts += p
    m = UsdGeom.Mesh.Define(st, path)
    m.GetPointsAttr().Set(Vt.Vec3fArray([Gf.Vec3f(*p) for p in pts]))
    m.GetFaceVertexCountsAttr().Set([len(f) for f in faces])
    m.GetFaceVertexIndicesAttr().Set([i for f in faces for i in f])
    m.GetSubdivisionSchemeAttr().Set('none')
    UsdShade.MaterialBindingAPI.Apply(m.GetPrim()).Bind(mat)
    if priority is not None:
        UsdGeom.PrimvarsAPI(m).CreatePrimvar('karma:object:dielectricpriority', I,
                                             UsdGeom.Tokens.constant).Set(priority)
    return m


def render(variant):
    d = os.path.join(out, variant)
    os.makedirs(d, exist_ok=True)
    scene, exr = os.path.join(d, 'scene.usda'), os.path.join(d, 'beauty.exr')
    st = Usd.Stage.CreateNew(scene)
    UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.y)

    def standard(name, **inputs):
        m = UsdShade.Material.Define(st, '/World/mtl/' + name)
        sh = UsdShade.Shader.Define(st, m.GetPath().AppendChild('s'))
        sh.CreateIdAttr('ND_standard_surface_surfaceshader')
        for k, (t, v) in dict(base=(F, 0.0), specular=(F, 1.0), specular_roughness=(F, 0.0),
                              transmission=(F, 1.0), **inputs).items():
            sh.CreateInput(k, t).Set(v)
        m.CreateSurfaceOutput('mtlx').ConnectToSource(sh.ConnectableAPI(), 'out')
        return m

    def openpbr(name, **inputs):
        m = UsdShade.Material.Define(st, '/World/mtl/' + name)
        sh = UsdShade.Shader.Define(st, m.GetPath().AppendChild('s'))
        sh.CreateIdAttr('ND_open_pbr_surface_surfaceshader')
        for k, (t, v) in dict(base_weight=(F, 0.0), specular_weight=(F, 1.0),
                              specular_roughness=(F, 0.0), transmission_weight=(F, 1.0),
                              **inputs).items():
            sh.CreateInput(k, t).Set(v)
        m.CreateSurfaceOutput('mtlx').ConnectToSource(sh.ConnectableAPI(), 'out')
        return m

    glass = standard('glass', specular_IOR=(F, 1.5))
    outer = sphere(1.0)
    if variant == 'reference':
        mesh(st, '/World/glass', [outer], glass)
        iface = openpbr('iface', specular_ior=(F, 1.333 / 1.5), **WATER)
        mesh(st, '/World/iface', [sphere(0.85)], iface)
    else:
        mesh(st, '/World/glass', [outer, sphere(0.85, flip=True)], glass)
        water = openpbr('water', specular_ior=(F, 1.333), **WATER)
        mesh(st, '/World/water', [sphere(0.93)], water, 1 if variant == 'nested' else None)
    # Checker floor (UsdUVTexture of tests/checker.png) and an orange ball behind.
    fm = UsdShade.Material.Define(st, '/World/mtl/floor')
    ps = UsdShade.Shader.Define(st, '/World/mtl/floor/s')
    ps.CreateIdAttr('UsdPreviewSurface')
    tex = UsdShade.Shader.Define(st, '/World/mtl/floor/tex')
    tex.CreateIdAttr('UsdUVTexture')
    tex.CreateInput('file', Sdf.ValueTypeNames.Asset).Set(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'checker.png'))
    rd = UsdShade.Shader.Define(st, '/World/mtl/floor/uv')
    rd.CreateIdAttr('UsdPrimvarReader_float2')
    rd.CreateInput('varname', Sdf.ValueTypeNames.Token).Set('st')
    tex.CreateInput('st', Sdf.ValueTypeNames.Float2).ConnectToSource(rd.ConnectableAPI(), 'result')
    ps.CreateInput('diffuseColor', C3).ConnectToSource(tex.ConnectableAPI(), 'rgb')
    ps.CreateInput('roughness', F).Set(1.0)
    ps.CreateInput('useSpecularWorkflow', I).Set(1)
    ps.CreateInput('specularColor', C3).Set(Gf.Vec3f(0))
    fm.CreateSurfaceOutput().ConnectToSource(ps.ConnectableAPI(), 'surface')
    floor = UsdGeom.Mesh.Define(st, '/World/floor')
    floor.GetPointsAttr().Set([(-4, -1, -4), (4, -1, -4), (4, -1, 4), (-4, -1, 4)])
    floor.GetFaceVertexCountsAttr().Set([4])
    floor.GetFaceVertexIndicesAttr().Set([0, 3, 2, 1])
    stp = UsdGeom.PrimvarsAPI(floor).CreatePrimvar('st', Sdf.ValueTypeNames.TexCoord2fArray,
                                                   UsdGeom.Tokens.vertex)
    stp.Set([(0, 0), (4, 0), (4, 4), (0, 4)])
    UsdShade.MaterialBindingAPI.Apply(floor.GetPrim()).Bind(fm)
    om = UsdShade.Material.Define(st, '/World/mtl/orange')
    os_ = UsdShade.Shader.Define(st, '/World/mtl/orange/s')
    os_.CreateIdAttr('UsdPreviewSurface')
    os_.CreateInput('diffuseColor', C3).Set(Gf.Vec3f(0.7, 0.2, 0.1))
    om.CreateSurfaceOutput().ConnectToSource(os_.ConnectableAPI(), 'surface')
    ball = UsdGeom.Sphere.Define(st, '/World/ball')
    ball.GetRadiusAttr().Set(0.5)
    ball.AddTranslateOp().Set(Gf.Vec3d(0, -0.5, -1.8))
    UsdShade.MaterialBindingAPI.Apply(ball.GetPrim()).Bind(om)
    dome = UsdLux.DomeLight.Define(st, '/World/dome')
    dome.GetColorAttr().Set(Gf.Vec3f(0.6, 0.65, 0.8))
    sun = UsdLux.DistantLight.Define(st, '/World/sun')
    sun.GetIntensityAttr().Set(3)
    sun.AddRotateXYZOp().Set(Gf.Vec3f(-55, 150, 0))
    cam = UsdGeom.Camera.Define(st, '/World/cam')
    cam.AddTransformOp().Set(Gf.Matrix4d().SetLookAt(
        Gf.Vec3d(0, 1.5, 6.5), Gf.Vec3d(0, 0, 0), Gf.Vec3d(0, 1, 0)).GetInverse())
    cam.GetFocalLengthAttr().Set(3.5)
    cam.GetHorizontalApertureAttr().Set(2.0)
    cam.GetVerticalApertureAttr().Set(1.5)

    rs = UsdRender.Settings.Define(st, '/Render/settings')
    rs.GetCameraRel().SetTargets(['/World/cam'])
    rs.GetResolutionAttr().Set(Gf.Vec2i(*RES))
    rs.GetPrim().CreateAttribute('pbrt:pixelSamples', I).Set(SPP)
    rs.GetPrim().CreateAttribute('pbrt:maxDepth', I).Set(24)
    if args.mode == 'cpu-wf':
        rs.GetPrim().CreateAttribute('pbrt:integratorMode',
                                     Sdf.ValueTypeNames.String).Set('wavefront')
    if args.mode == 'gpu':
        rs.GetPrim().CreateAttribute('pbrt:device', Sdf.ValueTypeNames.String).Set('gpu')
    prod = UsdRender.Product.Define(st, '/Render/product')
    prod.GetProductNameAttr().Set(exr)
    rs.GetProductsRel().SetTargets([prod.GetPath()])
    v = UsdRender.Var.Define(st, '/Render/vars/C')
    v.GetDataTypeAttr().Set('color4f')
    v.GetSourceNameAttr().Set('C')
    v.GetSourceTypeAttr().Set('raw')
    v.GetPrim().CreateAttribute('driver:parameters:aov:name', Sdf.ValueTypeNames.String,
                                custom=True).Set('C')
    prod.GetOrderedVarsRel().AddTarget(v.GetPath())
    st.GetRootLayer().Save()
    r = subprocess.run(['husk', '-V1', '-R', 'HdPunkRayRendererPlugin', '-s',
                        '/Render/settings', scene], capture_output=True, text=True)
    log = r.stdout + r.stderr
    if r.returncode != 0 or not os.path.exists(exr):
        sys.exit('husk failed:\n' + log)
    a = oiio.ImageBuf(exr).get_pixels(oiio.FLOAT)[..., :3]
    h, w = a.shape[0] // 8 * 8, a.shape[1] // 8 * 8
    return a, a[:h, :w].reshape(h // 8, 8, w // 8, 8, 3).mean((1, 3)), log


img, blk, logs = {}, {}, {}
for v in ('nested', 'reference', 'naive'):
    img[v], blk[v], logs[v] = render(v)
fails = []
print('mean: nested %.4f reference %.4f naive %.4f' %
      (img['nested'].mean(), img['reference'].mean(), img['naive'].mean()))


def blockdiff(a, b):
    d = np.abs(blk[a] - blk[b])
    return d.mean(), (d.max(-1) > 0.03).mean()


m, f = blockdiff('nested', 'reference')
print('nested vs reference: block mean |d| %.4f, blocks > 0.03: %.1f%%' % (m, 100 * f))
if not (m < 0.004 and f < 0.02):
    fails.append('nested differs from the reference (%.4f, %.1f%%)' % (m, 100 * f))
mn, fn = blockdiff('naive', 'reference')
print('naive  vs reference: block mean |d| %.4f, blocks > 0.03: %.1f%%' % (mn, 100 * fn))
if not mn > 3 * m:
    fails.append('naive is as close to the reference as nested (%.4f vs %.4f)' % (mn, m))
if img['nested'].mean() < 0.05:
    fails.append('nested render is black')
for f in fails:
    print('FAIL ' + f)
print('PASS' if not fails else 'FAIL')
sys.exit(1 if fails else 0)
