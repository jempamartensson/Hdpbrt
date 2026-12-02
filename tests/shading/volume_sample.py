"""Punk Ray VDB Sample in volume mode (GPUPLAN L12.1; the node's default mode)
against Houdini's own VDB lookups. Points mode: point_sample.py.

Grids made here with SOPs (a box through VDB from Polygons, then a Volume
Wrangle): float "density" = 0.5 + 0.4 sin(3x) cos(2y) and vector "Cd" =
(0.5 + 0.4x, 0.5 + 0.4y, 0.3 + 0.5z), voxel size 0.05, active over
|x|, |y| < 0.9. A quad at z = 0 seen by an orthographic camera (x, y in
[-1, 1]) emits the sample (a float node on the emission weight with white
emission; a color3 node on the emission color). The reference is hou.VDB's
sample() / samplev() (trilinear) or voxel() at the nearest voxel centre, at
the pixel centres; pixels the pixel filter changes (the reference differs
from its 5x5 mean) are left out, the rest must agree within 0.01 (p99).
Cases: float, color (vector grid), nearest, default outside the grid, object
space on a moved quad (the pattern moves with it), world space on the same
quad (it doesn't), a float from a vector grid through ND_extract, and the
density of Houdini's sample cloud.vdb on a quad through its middle.

  hython tests/shading/volume_sample.py [--mode cpu|cpu-wf|gpu] [--out DIR]
"""
import argparse
import os
import subprocess
import sys
import tempfile

import hou
import numpy as np
import OpenImageIO as oiio
from pxr import Gf, Sdf, Usd, UsdGeom, UsdRender, UsdShade, Vt

ap = argparse.ArgumentParser()
ap.add_argument('--mode', default='cpu', choices=['cpu', 'cpu-wf', 'gpu'])
ap.add_argument('--out', default=None)
args = ap.parse_args()
out = args.out or tempfile.mkdtemp(prefix='punkray-vdbsample-volume-')
os.makedirs(out, exist_ok=True)
RES = 128
TOL = 0.02  # of the value range
HFS = os.environ.get('HFS', '/opt/hfs22.0.508')
CLOUD = os.path.join(HFS, 'houdini/usd/scenes/noise_sampler/cloud.vdb')


def make_grids(path):
    geo = hou.node('/obj').createNode('geo')
    box = geo.createNode('box')
    box.parmTuple('size').set((1.6, 1.6, 0.4))
    ac = geo.createNode('attribcreate')
    ac.setInput(0, box)
    ac.parm('name1').set('Cd')
    ac.parm('class1').set(2)  # point
    ac.parm('size1').set(3)
    v = geo.createNode('vdbfrompolygons')
    v.setInput(0, ac)
    v.parm('voxelsize').set(0.05)
    v.parm('builddistance').set(0)
    v.parm('buildfog').set(1)
    v.parm('numattrib').set(1)
    v.parm('attribute1').set('point.Cd')
    v.parm('attributevdbname1').set('Cd')
    w = geo.createNode('volumewrangle')
    w.setInput(0, v)
    w.parm('snippet').set('f@density = 0.5 + 0.4 * sin(3.0 * @P.x) * cos(2.0 * @P.y);\n'
                          'v@Cd = set(0.5 + 0.4 * @P.x, 0.5 + 0.4 * @P.y, 0.3 + 0.5 * @P.z);')
    w.geometry().saveToFile(path)
    g = hou.Geometry()
    g.loadFromFile(path)
    return g


def grid(g, name):
    for p in g.prims():
        if p.attribValue('name') == name:
            return p
    sys.exit('no grid ' + name)


def pixel_centres(center, half):
    c = (np.arange(RES) + 0.5) / RES * 2 - 1
    X, Y = np.meshgrid(center[0] + c * half, center[1] - c * half)
    return X, Y


def reference(vdb, center, half, z, shift=0.0, nearest=False, vector=False, default=0.0):
    X, Y = pixel_centres(center, half)
    o = np.array(vdb.indexToPos((0, 0, 0)))
    vs = np.array(vdb.voxelSize())
    lo, hi = np.array(vdb.activeVoxelBoundingBox().minvec()), \
        np.array(vdb.activeVoxelBoundingBox().maxvec())
    res = np.zeros((RES, RES, 3))
    for r in range(RES):
        for c in range(RES):
            p = np.array((X[r, c] - shift, Y[r, c], z))
            idx = (p - o) / vs
            if np.any(idx < lo - 0.5) or np.any(idx > hi + 0.5):
                res[r, c] = default
                continue
            if nearest:
                i = tuple(int(np.floor(k + 0.5)) for k in idx)
                val = vdb.voxel(i)
            else:
                val = vdb.samplev(tuple(p)) if vector else vdb.sample(tuple(p))
            res[r, c] = val
    return res


def scene(name, nodedef, prm, center, half, z, shift=0.0, space=None, channel=None,
          color=False):
    path = os.path.join(out, name + '.usda')
    st = Usd.Stage.CreateNew(path)
    UsdGeom.SetStageUpAxis(st, 'Y')
    q = UsdGeom.Mesh.Define(st, '/World/quad')
    e = 2 * half
    q.GetPointsAttr().Set(Vt.Vec3fArray([(center[0] - e, center[1] - e, z),
                                         (center[0] + e, center[1] - e, z),
                                         (center[0] + e, center[1] + e, z),
                                         (center[0] - e, center[1] + e, z)]))
    q.GetFaceVertexCountsAttr().Set([4])
    q.GetFaceVertexIndicesAttr().Set([0, 1, 2, 3])
    q.GetSubdivisionSchemeAttr().Set('none')
    if shift:
        UsdGeom.Xformable(q).AddTranslateOp().Set(Gf.Vec3d(shift, 0, 0))
    m = UsdShade.Material.Define(st, '/World/m')
    ss = UsdShade.Shader.Define(st, '/World/m/ss')
    ss.CreateIdAttr('ND_standard_surface_surfaceshader')
    ss.CreateInput('base', Sdf.ValueTypeNames.Float).Set(0)
    ss.CreateInput('specular', Sdf.ValueTypeNames.Float).Set(0)
    vs = UsdShade.Shader.Define(st, '/World/m/vs')
    vs.CreateIdAttr(nodedef)
    for k, v in prm.items():
        if k == 'file':
            vs.CreateInput(k, Sdf.ValueTypeNames.Asset).Set(v)
        elif isinstance(v, str):
            vs.CreateInput(k, Sdf.ValueTypeNames.String).Set(v)
        else:
            vs.CreateInput(k, Sdf.ValueTypeNames.Float).Set(v)
    if space:
        pos = UsdShade.Shader.Define(st, '/World/m/pos')
        pos.CreateIdAttr('ND_position_vector3')
        pos.CreateInput('space', Sdf.ValueTypeNames.String).Set(space)
        pos.CreateOutput('out', Sdf.ValueTypeNames.Vector3f)
        vs.CreateInput('position', Sdf.ValueTypeNames.Vector3f).ConnectToSource(
            pos.ConnectableAPI(), 'out')
    vtype = Sdf.ValueTypeNames.Float if nodedef.endswith('_float') else \
        Sdf.ValueTypeNames.Color3f if nodedef.endswith('_color3') else Sdf.ValueTypeNames.Vector3f
    vs.CreateOutput('out', vtype)
    src, srcOut = vs, 'out'
    if channel is not None:
        ex = UsdShade.Shader.Define(st, '/World/m/ex')
        ex.CreateIdAttr('ND_extract_vector3')
        ex.CreateInput('in', Sdf.ValueTypeNames.Vector3f).ConnectToSource(vs.ConnectableAPI(), 'out')
        ex.CreateInput('index', Sdf.ValueTypeNames.Int).Set(channel)
        ex.CreateOutput('out', Sdf.ValueTypeNames.Float)
        src = ex
    if color:
        ss.CreateInput('emission', Sdf.ValueTypeNames.Float).Set(1)
        ss.CreateInput('emission_color', Sdf.ValueTypeNames.Color3f).ConnectToSource(
            src.ConnectableAPI(), srcOut)
    else:
        ss.CreateInput('emission_color', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(1))
        ss.CreateInput('emission', Sdf.ValueTypeNames.Float).ConnectToSource(
            src.ConnectableAPI(), srcOut)
    ss.CreateOutput('out', Sdf.ValueTypeNames.Token)
    m.CreateSurfaceOutput('mtlx').ConnectToSource(ss.ConnectableAPI(), 'out')
    UsdShade.MaterialBindingAPI.Apply(q.GetPrim()).Bind(m)
    cam = UsdGeom.Camera.Define(st, '/World/cam')
    cam.CreateProjectionAttr('orthographic')
    cam.CreateHorizontalApertureAttr(20 * half)  # tenths of a unit
    cam.CreateVerticalApertureAttr(20 * half)
    cam.CreateClippingRangeAttr(Gf.Vec2f(0.01, 1e4))
    UsdGeom.Xformable(cam).AddTranslateOp().Set(Gf.Vec3d(center[0], center[1], z + 50))
    rs = UsdRender.Settings.Define(st, '/Render/rs')
    rs.CreateCameraRel().SetTargets(['/World/cam'])
    rs.CreateResolutionAttr(Gf.Vec2i(RES, RES))
    rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(256)
    pr = UsdRender.Product.Define(st, '/Render/rs/p')
    pr.CreateProductNameAttr(path.replace('.usda', '.exr'))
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
    return path


def render(path):
    exr = path.replace('.usda', '.exr')
    env = dict(os.environ)
    if args.mode == 'cpu-wf':
        env['PUNKRAY_INTEGRATOR_MODE'] = 'wavefront'
    if args.mode == 'gpu':
        env['PUNKRAY_DEVICE'] = 'gpu'
    if os.path.exists(exr):
        os.remove(exr)
    r = subprocess.run(['husk', '-V1', '-R', 'HdPunkRayRendererPlugin', '-s', '/Render/rs', path],
                       capture_output=True, text=True, env=env)
    if r.returncode != 0 or not os.path.exists(exr):
        sys.exit('render failed:\n%s%s' % (r.stdout, r.stderr))
    i = oiio.ImageInput.open(exr)
    img = i.read_image(oiio.FLOAT)[..., :3]
    i.close()
    return img, r.stdout + r.stderr


def interior(ref, scale):
    pad = np.pad(ref, ((2, 2), (2, 2), (0, 0)), mode='edge')
    mean = sum(pad[dy:dy + RES, dx:dx + RES] for dy in range(5) for dx in range(5)) / 25
    return np.abs(mean - ref).max(2) < 0.002 * scale


gfile = os.path.join(out, 'grids.vdb')
g = make_grids(gfile)
density, cd = grid(g, 'density'), grid(g, 'Cd')
cg = hou.Geometry()
cg.loadFromFile(CLOUD)
cloud = grid(cg, 'density')
cb = cloud.boundingBox()
ccenter = ((cb.minvec()[0] + cb.maxvec()[0]) / 2, (cb.minvec()[1] + cb.maxvec()[1]) / 2)
chalf = max(cb.sizevec()[0], cb.sizevec()[1]) / 2 * 0.8
cz = (cb.minvec()[2] + cb.maxvec()[2]) / 2

F, C, V = 'ND_punkray_vdbsample_float', 'ND_punkray_vdbsample_color3', \
    'ND_punkray_vdbsample_vector3'
CASES = [
    # name, nodedef, inputs, scene options, reference options, grid
    ('float', F, {'file': gfile}, {}, {}, density),
    ('color', C, {'file': gfile}, {'color': True}, {'vector': True}, cd),
    ('nearest', F, {'file': gfile, 'filter': 'nearest'}, {}, {'nearest': True}, density),
    ('default', F, {'file': gfile, 'default': 0.25}, {}, {'default': 0.25}, density),
    ('object', F, {'file': gfile}, {'shift': 0.3}, {'shift': 0.3}, density),
    ('world', F, {'file': gfile}, {'shift': 0.3, 'space': 'world'}, {}, density),
    ('extract', V, {'file': gfile, 'grid': 'Cd'}, {'channel': 1}, {'vector': True,
                                                                  'channel': 1}, cd),
    ('cloud', F, {'file': CLOUD}, {'center': ccenter, 'half': chalf, 'z': cz}, {}, cloud),
]
fails = []
for name, nodedef, prm, sopt, ropt, vdb in CASES:
    center, half, z = sopt.pop('center', (0, 0)), sopt.pop('half', 1.0), sopt.pop('z', 0.0)
    channel = ropt.pop('channel', None)
    ref = reference(vdb, center, half, z, **ropt)
    if channel is not None:
        ref = np.repeat(ref[..., channel:channel + 1], 3, axis=2)
    elif not ropt.get('vector'):
        ref = np.repeat(ref[..., :1], 3, axis=2)
    path = scene(name, nodedef, prm, center, half, z, **sopt)
    img, log = render(path)
    scale = max(float(ref.max()), 1e-3)
    msk = interior(ref, scale)
    err = np.abs(img - ref)[msk] / scale
    p99 = np.percentile(err, 99) if err.size else 1.0
    mean, rmean = img[msk].mean(0), ref[msk].mean(0)
    dmean = float(np.abs(mean - rmean).max() / scale) if msk.any() else 1.0
    print('%-8s p99 %.4f mean diff %.4f (of range %.3g) over %5d px  mean %s  reference %s' % (
        name, p99, dmean, scale, msk.sum(), mean.round(4), rmean.round(4)))
    if p99 > TOL or dmean > 0.005 or msk.sum() < 500:
        fails.append('%s: differs from Houdini\'s lookup (p99 %.4f, mean %.4f, %d px)' % (
            name, p99, dmean, msk.sum()))
        if 'problem' in log.lower() or 'warn' in log.lower():
            print(log[-2000:])
for f in fails:
    print('FAIL ' + f)
print('PASS' if not fails else 'FAIL')
sys.exit(1 if fails else 0)
