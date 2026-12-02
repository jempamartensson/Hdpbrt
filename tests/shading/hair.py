"""MaterialX chiang_hair_bsdf in Punk Ray (pbrt patch 83), against Karma.

Panels of straight hair strands (BasisCurves, linear, 3 mm wide, touching)
seen from the front under a distant light and a white dome. Checks: melanin orders the panels (0.1 > 0.5 > 0.9); with --furnace (dome
only) hair without absorption reads 1 (energy conservation) and the cuticle
tilt keeps the energy. --karma also renders Karma and prints its means for
comparison (not checked: Karma 22.0.508 reads 0.02 on the furnace).

  hython tests/shading/hair.py [--mode cpu|cpu-wf|gpu] [--furnace] [--karma] [--out DIR]
"""
import argparse
import os
import subprocess
import sys
import tempfile

import numpy as np
import OpenImageIO as oiio
from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade

ap = argparse.ArgumentParser()
ap.add_argument('--mode', default='cpu', choices=['cpu', 'cpu-wf', 'gpu'])
ap.add_argument('--karma', action='store_true')
ap.add_argument('--out', default=None)
ap.add_argument('--furnace', action='store_true', help='dome only, no sun')
args = ap.parse_args()
out = args.out or tempfile.mkdtemp(prefix='punkray-hair-')
os.makedirs(out, exist_ok=True)

F, C, V2, V3 = (Sdf.ValueTypeNames.Float, Sdf.ValueTypeNames.Color3f,
                Sdf.ValueTypeNames.Float2, Sdf.ValueTypeNames.Vector3f)
CASES = [
    ('mel00', dict(melanin=0.0)),
    ('mel01', dict(melanin=0.1)),
    ('mel05', dict(melanin=0.5)),
    ('mel09', dict(melanin=0.9)),
    ('rough', dict(melanin=0.5, longitudinal=0.4, azimuthal=0.6)),
    ('tint', dict(melanin=0.3, tint_TRT=(1.0, 0.55, 0.2), tint_R=(0.6, 0.8, 1.0))),
    ('cuticle', dict(melanin=0.5, cuticle_angle=0.4)),
    ('color', dict(color=(0.6, 0.35, 0.15))),
]
PW, GAP = 0.6, 0.15            # panel width and gap (m)

st = Usd.Stage.CreateNew(os.path.join(out, 'hair.usda'))
UsdGeom.SetStageUpAxis(st, 'Y')
UsdGeom.SetStageMetersPerUnit(st, 1.0)


def node(path, nid, out_type, **inputs):
    s = UsdShade.Shader.Define(st, path)
    s.CreateIdAttr(nid)
    for k, (t, v) in inputs.items():
        i = s.CreateInput(k, t)
        if isinstance(v, tuple) and len(v) == 2 and isinstance(v[0], UsdShade.Shader):
            i.ConnectToSource(v[0].ConnectableAPI(), v[1])
        else:
            i.Set(v)
    for o in ([out_type] if not isinstance(out_type, list) else out_type):
        s.CreateOutput(o[0], o[1])
    return s


def hair_material(name, prm):
    mp = '/World/mtl/' + name
    m = UsdShade.Material.Define(st, mp)
    rough = node(mp + '/rough', 'ND_chiang_hair_roughness',
                 [('roughness_R', V2), ('roughness_TT', V2), ('roughness_TRT', V2)],
                 longitudinal=(F, prm.get('longitudinal', 0.1)),
                 azimuthal=(F, prm.get('azimuthal', 0.2)))
    if 'color' in prm:
        absn = node(mp + '/absorption', 'ND_chiang_hair_absorption_from_color',
                    ('absorption', V3), color=(C, Gf.Vec3f(*prm['color'])),
                    azimuthal_roughness=(F, prm.get('azimuthal', 0.2)))
    else:
        absn = node(mp + '/absorption', 'ND_deon_hair_absorption_from_melanin',
                    ('absorption', V3), melanin_concentration=(F, prm['melanin']))
    kw = dict(roughness_R=(V2, (rough, 'roughness_R')),
              roughness_TT=(V2, (rough, 'roughness_TT')),
              roughness_TRT=(V2, (rough, 'roughness_TRT')),
              absorption_coefficient=(V3, (absn, 'absorption')))
    for k in ('tint_R', 'tint_TT', 'tint_TRT'):
        if k in prm:
            kw[k] = (C, Gf.Vec3f(*prm[k]))
    if 'cuticle_angle' in prm:
        kw['cuticle_angle'] = (F, prm['cuticle_angle'])
    bsdf = node(mp + '/hair', 'ND_chiang_hair_bsdf', ('out', Sdf.ValueTypeNames.Token), **kw)
    surf = node(mp + '/surface', 'ND_surface', ('out', Sdf.ValueTypeNames.Token),
                bsdf=(Sdf.ValueTypeNames.Token, (bsdf, 'out')))
    m.CreateSurfaceOutput('mtlx').ConnectToSource(surf.ConnectableAPI(), 'out')
    return m


x0 = -(len(CASES) * (PW + GAP) - GAP) / 2
for k, (name, prm) in enumerate(CASES):
    left = x0 + k * (PW + GAP)
    n = int(PW / 0.003)            # strands touch: the panel is covered
    pts, counts = [], []
    for i in range(n):
        x = left + (i + 0.5) * PW / n
        pts += [(x, 0.0, 0.0), (x, 1.0, 0.0)]  # one segment: no joints
        counts.append(2)
    c = UsdGeom.BasisCurves.Define(st, '/World/hair/' + name)
    c.CreateTypeAttr('linear')
    c.CreatePointsAttr(pts)
    c.CreateCurveVertexCountsAttr(counts)
    c.CreateWidthsAttr([0.003])
    c.SetWidthsInterpolation('constant')
    UsdShade.MaterialBindingAPI.Apply(c.GetPrim()).Bind(hair_material(name, prm))

sun = UsdLux.DistantLight.Define(st, '/World/sun')
sun.CreateIntensityAttr(0 if args.furnace else 10)
sun.CreateAngleAttr(1)
sun.CreateNormalizeAttr(True)
UsdGeom.Xformable(sun).AddRotateXYZOp().Set(Gf.Vec3f(-6, 35, 0))   # nearly across the strands: R and TRT show
UsdLux.DomeLight.Define(st, '/World/dome').CreateIntensityAttr(1.0)
W = len(CASES) * (PW + GAP) + GAP
cam = UsdGeom.Camera.Define(st, '/World/cam')
cam.CreateProjectionAttr('orthographic')
cam.CreateHorizontalApertureAttr(W * 10)
cam.CreateVerticalApertureAttr(1.2 * 10)
UsdGeom.Xformable(cam).AddTranslateOp().Set(Gf.Vec3d(0, 0.5, 5))
RX, RY = 1400, int(1400 * 1.2 / W)
rs = UsdRender.Settings.Define(st, '/Render/rs')
rs.CreateCameraRel().SetTargets(['/World/cam'])
rs.CreateResolutionAttr(Gf.Vec2i(RX, RY))
rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(256)
rs.GetPrim().CreateAttribute('karma:global:pathtracedsamples', Sdf.ValueTypeNames.Int).Set(256)
pr = UsdRender.Product.Define(st, '/Render/rs/p')
pr.CreateProductNameAttr(os.path.join(out, 'hair.exr'))
rs.CreateProductsRel().SetTargets([pr.GetPath()])
rv = UsdRender.Var.Define(st, '/Render/rs/p/C')
rv.CreateSourceNameAttr('C.*[LO]')
rv.CreateSourceTypeAttr('lpe')
rv.CreateDataTypeAttr('color4f')
a = rv.GetPrim().CreateAttribute
a('driver:parameters:aov:husk:output_colorspace', Sdf.ValueTypeNames.String).Set('ACEScg')
a('driver:parameters:aov:name', Sdf.ValueTypeNames.String).Set('C')
a('driver:parameters:aov:format', Sdf.ValueTypeNames.Token).Set('color4f')
pr.CreateOrderedVarsRel().SetTargets([rv.GetPath()])
st.Save()


def render(renderer):
    exr = os.path.join(out, 'hair.exr')
    img = os.path.join(out, 'hair_%s.exr' % ('karma' if renderer == 'BRAY_HdKarma' else args.mode))
    env = dict(os.environ)
    if renderer != 'BRAY_HdKarma' and args.mode == 'cpu-wf':
        env['PUNKRAY_INTEGRATOR_MODE'] = 'wavefront'
    if renderer != 'BRAY_HdKarma' and args.mode == 'gpu':
        env['PUNKRAY_DEVICE'] = 'gpu'
    if os.path.exists(exr):
        os.remove(exr)
    r = subprocess.run(['husk', '-V1', '-R', renderer, '-s', '/Render/rs',
                        st.GetRootLayer().realPath], capture_output=True, text=True, env=env)
    if r.returncode != 0 or not os.path.exists(exr):
        sys.exit('%s failed:\n%s%s' % (renderer, r.stdout[-2000:], r.stderr[-2000:]))
    os.replace(exr, img)
    i = oiio.ImageInput.open(img)
    px = i.read_image(oiio.FLOAT)[..., :3]
    i.close()
    return px


def means(img):
    res = []
    for k in range(len(CASES)):
        l = (GAP + k * (PW + GAP) + 0.2 * PW) / W * RX
        r = (GAP + k * (PW + GAP) + 0.8 * PW) / W * RX
        res.append(img[int(0.25 * RY):int(0.75 * RY), int(l):int(r)].mean((0, 1)))
    return res


pr_ = means(render('HdPunkRayRendererPlugin'))
P = dict(zip([c[0] for c in CASES], pr_))
checks = [('melanin 0.1 > 0.5 > 0.9', P['mel01'].sum() > P['mel05'].sum() > P['mel09'].sum() > 0)]
if args.furnace:
    # No absorption under a white dome: the Chiang model conserves energy, so
    # the hair reads the dome's 1 (pbrt's own white furnace test, through MaterialX).
    checks.append(('furnace: no absorption reads 1', np.all(np.abs(P['mel00'] - 1) < 0.02)))
    # Tilting the cuticle scales moves the lobes but keeps their energy.
    checks.append(('furnace: cuticle tilt keeps energy',
                   abs(P['cuticle'].sum() / P['mel05'].sum() - 1) < 0.03))
for (name, _), p in zip(CASES, pr_):
    print('%-8s %s' % (name, np.round(p, 4)))
if args.karma:
    # Informational only: Karma CPU (22.0.508) reads 0.02 on the furnace (it
    # should read 1), so its chiang_hair_bsdf isn't a usable reference here.
    ka = means(render('BRAY_HdKarma'))
    print('%-8s %-28s %-28s %s' % ('case', 'Punk Ray', 'Karma', 'ratio'))
    for (name, _), p, k in zip(CASES, pr_, ka):
        print('%-8s %-28s %-28s %.3f' % (name, np.round(p, 4), np.round(k, 4),
                                         p.sum() / max(k.sum(), 1e-6)))
ok = True
for what, good in checks:
    print('%-40s %s' % (what, 'ok' if good else 'BAD'))
    ok &= bool(good)
print(('PASS' if ok else 'FAIL') + ' (%s)' % out)
sys.exit(0 if ok else 1)
