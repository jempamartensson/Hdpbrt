# Copyright 2026 Jens Mårtensson. Part of Punk Ray.
# SPDX-License-Identifier: Apache-2.0
#
# GPUPLAN L14 A: curves as tube meshes, through husk.
#
#   hython tests/curves/tube_curves.py [--out DIR] [--mode cpu|cpu-wf|gpu]
#
# Orthographic camera (40 pixels per unit) looking down -z at a straight
# linear curve along x (width 0.4) over a grey floor, lit by a distant light.
# Renders:
# - native: pbrt's own curve (a camera-facing ribbon);
# - tube: the same curve with pbrt:curveTessellate (32 sides);
# - mesh: a modelled 32-sided capped cylinder of the same size and frame;
# - displaced: the tube with a constant MaterialX displacement of 0.05;
# - colour: a tapered B-spline curve with a per-vertex displayColor (red at
#   the start, blue at the end) as a tube.
# Checks: the tube's silhouette is as wide as the native curve's (within a
# pixel); tube and mesh render the same (silhouette and shading, so
# self-shadowing too); the displaced tube is 2 x 0.05 wider; the colour tube is
# red at its start and blue at its end, and narrower at its thin end.
# Exit 0 on pass.
import argparse, math, os, subprocess, sys, tempfile
import numpy as np
import OpenImageIO as oiio
from pxr import Usd, UsdGeom, UsdLux, UsdRender, UsdShade, Gf, Sdf, Vt

ap = argparse.ArgumentParser()
ap.add_argument('--out', default=None)
ap.add_argument('--mode', default='cpu', choices=['cpu', 'cpu-wf', 'gpu'])
args = ap.parse_args()
out = args.out or tempfile.mkdtemp(prefix='punkray-tubes-')
os.makedirs(out, exist_ok=True)
RES = (240, 160)
PX = 40.0  # pixels per unit (orthographic, 6 units across)
W = 0.4    # curve width
SIDES = 32
F, C3, I = Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Color3f, Sdf.ValueTypeNames.Int


def render(variant):
    d = os.path.join(out, variant)
    os.makedirs(d, exist_ok=True)
    scene, exr = os.path.join(d, 'scene.usda'), os.path.join(d, 'beauty.exr')
    st = Usd.Stage.CreateNew(scene)
    UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.y)
    grey = UsdShade.Material.Define(st, '/World/mtl/grey')
    gs = UsdShade.Shader.Define(st, '/World/mtl/grey/s')
    gs.CreateIdAttr('UsdPreviewSurface')
    gs.CreateInput('diffuseColor', C3).Set(Gf.Vec3f(0.5))
    gs.CreateInput('roughness', F).Set(0.6)
    grey.CreateSurfaceOutput().ConnectToSource(gs.ConnectableAPI(), 'surface')

    def curve(path, pts, widths, basis=None, tess=True):
        c = UsdGeom.BasisCurves.Define(st, path)
        c.GetPointsAttr().Set([Gf.Vec3f(*p) for p in pts])
        c.GetCurveVertexCountsAttr().Set([len(pts)])
        c.GetWidthsAttr().Set(widths)
        c.SetWidthsInterpolation(UsdGeom.Tokens.vertex if len(widths) > 1
                                 else UsdGeom.Tokens.constant)
        if basis:
            c.GetTypeAttr().Set('cubic')
            c.GetBasisAttr().Set(basis)
            c.GetWrapAttr().Set('pinned')
        else:
            c.GetTypeAttr().Set('linear')
        pv = UsdGeom.PrimvarsAPI(c)
        if tess:
            pv.CreatePrimvar('pbrt:curveTessellate', Sdf.ValueTypeNames.Bool,
                             UsdGeom.Tokens.constant).Set(True)
            pv.CreatePrimvar('pbrt:curveSides', I, UsdGeom.Tokens.constant).Set(SIDES)
        return c

    line = [(-2, 1, 0), (2, 1, 0)]
    if variant == 'native':
        c = curve('/World/c', line, [W], tess=False)
    elif variant in ('tube', 'displaced'):
        c = curve('/World/c', line, [W])
    elif variant == 'mesh':
        # The tube the delegate makes: frame n = +y, b = t x n = +z, 32 sides,
        # the seam doubled, capped ends.
        r, pts, counts, idx, nrm = W / 2, [], [], [], []
        for x in (-2, 2):
            for k in range(SIDES):
                a = 2 * math.pi * k / SIDES
                pts.append(Gf.Vec3f(x, 1 + r * math.cos(a), r * math.sin(a)))
        for k in range(SIDES):
            k1 = (k + 1) % SIDES
            counts.append(4)
            idx += [k, k1, SIDES + k1, SIDES + k]
        counts += [SIDES, SIDES]
        idx += list(range(SIDES))[::-1] + [SIDES + k for k in range(SIDES)]
        c = UsdGeom.Mesh.Define(st, '/World/c')
        c.GetPointsAttr().Set(pts)
        c.GetFaceVertexCountsAttr().Set(counts)
        c.GetFaceVertexIndicesAttr().Set(idx)
        c.GetSubdivisionSchemeAttr().Set('none')
        # Smooth radial normals on the sides, flat caps (face-varying).
        fv = []
        for k in range(SIDES):
            for kk in (k, (k + 1) % SIDES, (k + 1) % SIDES, k):
                a = 2 * math.pi * kk / SIDES
                fv.append(Gf.Vec3f(0, math.cos(a), math.sin(a)))
        fv += [Gf.Vec3f(-1, 0, 0)] * SIDES + [Gf.Vec3f(1, 0, 0)] * SIDES
        c.GetNormalsAttr().Set(fv)
        c.SetNormalsInterpolation(UsdGeom.Tokens.faceVarying)
    elif variant == 'colour':
        c = curve('/World/c', [(-2, 0.6, 0), (-1, 1.4, 0), (1, 0.6, 0), (2, 1.4, 0)],
                  [0.6, 0.45, 0.3, 0.15], basis='bspline')
        UsdGeom.PrimvarsAPI(c).CreatePrimvar('displayColor', Sdf.ValueTypeNames.Color3fArray,
                                             UsdGeom.Tokens.vertex).Set(
            [Gf.Vec3f(1, 0, 0), Gf.Vec3f(0.7, 0, 0.3), Gf.Vec3f(0.3, 0, 0.7), Gf.Vec3f(0, 0, 1)])
    if variant == 'displaced':
        m = UsdShade.Material.Define(st, '/World/mtl/disp')
        s = UsdShade.Shader.Define(st, '/World/mtl/disp/surf')
        s.CreateIdAttr('ND_standard_surface_surfaceshader')
        s.CreateInput('base_color', C3).Set(Gf.Vec3f(0.5))
        s.CreateInput('specular', F).Set(0.0)
        m.CreateSurfaceOutput('mtlx').ConnectToSource(s.CreateOutput('out',
                                                                     Sdf.ValueTypeNames.Token))
        dn = UsdShade.Shader.Define(st, '/World/mtl/disp/d')
        dn.CreateIdAttr('ND_displacement_float')
        dn.CreateInput('displacement', F).Set(0.05)
        dn.CreateInput('scale', F).Set(1.0)
        m.CreateDisplacementOutput('mtlx').ConnectToSource(
            dn.CreateOutput('out', Sdf.ValueTypeNames.Token))
        UsdShade.MaterialBindingAPI.Apply(c.GetPrim()).Bind(m)
    elif variant != 'colour':
        UsdShade.MaterialBindingAPI.Apply(c.GetPrim()).Bind(grey)
    floor = UsdGeom.Mesh.Define(st, '/World/floor')
    floor.GetPointsAttr().Set([(-5, -3, -1), (5, -3, -1), (5, 3, -1), (-5, 3, -1)])
    floor.GetFaceVertexCountsAttr().Set([4])
    floor.GetFaceVertexIndicesAttr().Set([0, 1, 2, 3])
    UsdShade.MaterialBindingAPI.Apply(floor.GetPrim()).Bind(grey)
    sun = UsdLux.DistantLight.Define(st, '/World/sun')
    sun.GetIntensityAttr().Set(2.5)
    sun.AddRotateXYZOp().Set(Gf.Vec3f(-35, 25, 0))
    dome = UsdLux.DomeLight.Define(st, '/World/dome')
    dome.GetIntensityAttr().Set(0.3)
    cam = UsdGeom.Camera.Define(st, '/World/cam')
    cam.AddTranslateOp().Set(Gf.Vec3d(0, 1, 10))
    cam.GetProjectionAttr().Set('orthographic')
    cam.GetHorizontalApertureAttr().Set(10 * RES[0] / PX)  # tenths of a unit
    cam.GetVerticalApertureAttr().Set(10 * RES[1] / PX)

    rs = UsdRender.Settings.Define(st, '/Render/settings')
    rs.GetCameraRel().SetTargets(['/World/cam'])
    rs.GetResolutionAttr().Set(Gf.Vec2i(*RES))
    rs.GetPrim().CreateAttribute('pbrt:pixelSamples', I).Set(32)
    if args.mode == 'cpu-wf':
        rs.GetPrim().CreateAttribute('pbrt:integratorMode',
                                     Sdf.ValueTypeNames.String).Set('wavefront')
    if args.mode == 'gpu':
        rs.GetPrim().CreateAttribute('pbrt:device', Sdf.ValueTypeNames.String).Set('gpu')
    prod = UsdRender.Product.Define(st, '/Render/product')
    prod.GetProductNameAttr().Set(exr)
    rs.GetProductsRel().SetTargets([prod.GetPath()])
    for name, dtype, src in (('C', 'color4f', 'C'), ('P', 'point3f', 'P')):
        v = UsdRender.Var.Define(st, '/Render/vars/' + name)
        v.GetDataTypeAttr().Set(dtype)
        v.GetSourceNameAttr().Set(src)
        v.GetSourceTypeAttr().Set('raw')
        v.GetPrim().CreateAttribute('driver:parameters:aov:name', Sdf.ValueTypeNames.String,
                                    custom=True).Set(name)
        prod.GetOrderedVarsRel().AddTarget(v.GetPath())
    st.GetRootLayer().Save()
    r = subprocess.run(['husk', '-V1', '-R', 'HdPunkRayRendererPlugin', '-s',
                        '/Render/settings', scene], capture_output=True, text=True)
    log = r.stdout + r.stderr
    if r.returncode != 0 or not os.path.exists(exr):
        sys.exit('husk failed:\n' + log)
    parts = {}
    inp = oiio.ImageInput.open(exr)
    i = 0
    while inp.seek_subimage(i, 0):
        parts[inp.spec().getattribute('name')] = inp.read_image(oiio.FLOAT)
        i += 1
    inp.close()
    return parts['C'], parts['P'], log


def height(P, col):
    """Pixels in column col whose first hit is off the floor (z > -0.99)."""
    return float((P[:, col, 2] > -0.99).sum())


fails = []


def check(what, ok, detail):
    print('%-44s %s' % (what, detail))
    if not ok:
        fails.append(what + ': ' + detail)


img, pos = {}, {}
for v in ('native', 'tube', 'mesh', 'displaced', 'colour'):
    img[v], pos[v], _ = render(v)
mid = RES[0] // 2
hn, ht, hm, hd = (height(pos[v], mid) for v in ('native', 'tube', 'mesh', 'displaced'))
check('tube width = native curve width', abs(ht - hn) <= 1.0,
      'tube %.0f px, native %.0f px (expect %.0f)' % (ht, hn, W * PX))
check('tube width = modelled mesh width', abs(ht - hm) <= 1.0, '%.0f vs %.0f px' % (ht, hm))
# Against the measured tube: the edge threshold adds the same ~3 px to both
# (antialiased edge pixels count as covered).
check('displaced tube is 2 x 0.05 wider', abs((hd - ht) - 0.1 * PX) <= 1.5,
      '%.0f px vs tube %.0f px (expect +%.0f)' % (hd, ht, 0.1 * PX))
# Tube vs mesh shading, over the pixels both cover.
both = (pos['tube'][..., 2] > -0.99) & (pos['mesh'][..., 2] > -0.99)
d = np.abs(img['tube'][..., :3] - img['mesh'][..., :3])[both]
check('tube shading = modelled mesh', d.mean() < 0.01,
      'mean |d| %.4f over %d px' % (d.mean(), both.sum()))
# Colour tube: red at the start (x = -2 + a bit), blue at the end.
P, C = pos['colour'], img['colour'][..., :3]
on = P[..., 2] > -0.99


def colour_near(x0):
    m = on & (np.abs(P[..., 0] - x0) < 0.15)
    return C[m].mean(0) if m.any() else np.zeros(3)


c0, c1 = colour_near(-1.85), colour_near(1.85)
check('colour tube: red start, blue end', c0[0] > 2 * c0[2] and c1[2] > 2 * c1[0],
      'start %s end %s' % (np.round(c0, 3), np.round(c1, 3)))
cols = [int(RES[0] / 2 + x * PX) for x in (-1.8, 1.8)]
h0, h1 = height(P, cols[0]), height(P, cols[1])
check('colour tube tapers', h0 > h1 + 4, 'thick end %.0f px, thin end %.0f px' % (h0, h1))
for f in fails:
    print('FAIL ' + f)
print('PASS' if not fails else 'FAIL')
sys.exit(1 if fails else 0)
