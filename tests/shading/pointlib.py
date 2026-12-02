"""Shared by point_read.py (Karma's Point Read, GPUPLAN L12.2) and
point_sample.py (Punk Ray VDB Sample in points mode, L12.3): four points,
the brute-force model of Karma's lookup, the test scene and the renders.

A quad at z = 0 seen by an orthographic camera (x, y in [-1, 1]) emits the
lookup's result. The model (measured from Karma CPU, see GPUPLAN L12.2): the k
nearest points within the search radius, weight lerp(smooth, 1 - t, linear)
with t = d / (pscale x radiusscale), blended by mode (average, max, add,
screen, atop in point order).
"""
import os
import subprocess
import sys

import numpy as np
import OpenImageIO as oiio
from pxr import Gf, Sdf, Usd, UsdGeom, UsdRender, UsdShade, Vt

RES = 128
TOL = 0.02

POINTS = [((-0.2, 0, 0), (0.8, 0.4, 0.3), 0.5), ((0.2, 0, 0), (0.3, 0.7, 0.4), 0.5),
          ((0, 0.15, 0), (0.35, 0.4, 0.8), 0.3), ((0.05, -0.1, 0), (0.5, 0.5, 0.5), 0.4)]

# The cases both tests run: (name, lookup parameters, options).
CASES = [('average', {}, {}), ('max', {'blendmode': 1}, {}), ('add', {'blendmode': 2}, {}),
         ('screen', {'blendmode': 3}, {}), ('atop', {'blendmode': 4}, {}),
         ('k2', {'blendmode': 2, 'maxpoints': 2}, {}),
         ('linear', {'blendmode': 2, 'linearfalloff': 1.0}, {}),
         ('rolloff05', {'blendmode': 2, 'smoothrolloff': 0.5}, {}),
         ('rolloff15', {'blendmode': 2, 'smoothrolloff': 1.5, 'radiusscale': 1.2}, {}),
         ('nopscale', {'blendmode': 2, 'radius': 0.35}, {'nops': True}),
         ('float', {'blendmode': 2}, {'component': 1}),
         ('object', {'blendmode': 2}, {'shift': 0.3}),
         ('world', {'blendmode': 2}, {'shift': 0.3, 'space': 'world'})]


def houdini_points(pscale=True):
    """The points as a hou.Geometry (Cd, pscale, id = point number)."""
    import hou
    g = hou.Geometry()
    g.addAttrib(hou.attribType.Point, 'Cd', (0.0, 0.0, 0.0))
    g.addAttrib(hou.attribType.Point, 'id', 0)
    if pscale:
        g.addAttrib(hou.attribType.Point, 'pscale', 0.0)
    for i, (p, c, s) in enumerate(POINTS):
        pt = g.createPoint()
        pt.setPosition(p)
        pt.setAttribValue('Cd', tuple(float(x) for x in c))
        pt.setAttribValue('id', i)
        if pscale:
            pt.setAttribValue('pscale', float(s))
    return g


def reference(prm, shift=0.0, pscale=True, default=None):
    """Karma's lookup at the pixel centres (the quad moved by `shift` in x
    with object-space position: the pattern moves with it). `default`: the
    value where no point is within the search radius (Point Read: 0)."""
    c = (np.arange(RES) + 0.5) / RES * 2 - 1
    X, Y = np.meshgrid(c - shift, -c)
    P = np.array([p[:2] for p, _, _ in POINTS])
    C = np.array([c for _, c, _ in POINTS])
    radius = prm.get('radius', 0.1)
    R = np.array([s for _, _, s in POINTS]) * prm.get('radiusscale', 1.0) if pscale \
        else np.full(len(POINTS), radius)
    d = np.sqrt((X[..., None] - P[:, 0]) ** 2 + (Y[..., None] - P[:, 1]) ** 2)
    t = np.clip(d / R, 0, 1)
    s = t * t * (3 - 2 * t)
    r = prm.get('smoothrolloff', 1.0)
    smooth = (1 - s) ** (1 / r) if r <= 1 else 1 - s ** r
    lin = prm.get('linearfalloff', 0.0)
    w = np.where(d < R, smooth * (1 - lin) + (1 - t) * lin, 0)
    k = min(prm.get('maxpoints', 10), len(POINTS))
    order = np.argsort(d, axis=-1)
    m = np.zeros_like(w, bool)
    np.put_along_axis(m, order[..., :k], True, axis=-1)
    w = np.where(m & (d < radius), w, 0)[..., None]
    wc = w * C
    mode = prm.get('blendmode', 0)
    if mode == 0:
        sw = w.sum(2)
        res = np.where(sw > 0, wc.sum(2) / np.maximum(sw, 1e-12), 0)
    elif mode == 1:
        res = wc.max(2)
    elif mode == 2:
        res = wc.sum(2)
    elif mode == 3:
        res = 1 - np.prod(1 - wc, axis=2)
    else:
        res = np.zeros(X.shape + (3,))
        for i in range(len(POINTS)):
            res = wc[:, :, i] + (1 - w[:, :, i]) * res
    if default is not None:
        none = ~(d < radius).any(-1)
        res = np.where(none[..., None], np.array(default, float), res)
    return res


def scene(out, name, lookup, space=None, shift=0.0, component=None):
    """The test stage. lookup(stage) defines the lookup shader under
    /World/m and returns it with its output name and type; its "position"
    input is connected to an ND_position node (object space unless `space`)."""
    path = os.path.join(out, name + '.usda')
    st = Usd.Stage.CreateNew(path)
    UsdGeom.SetStageUpAxis(st, 'Y')
    q = UsdGeom.Mesh.Define(st, '/World/quad')
    q.GetPointsAttr().Set(Vt.Vec3fArray([(-2, -1, 0), (2, -1, 0), (2, 1, 0), (-2, 1, 0)]))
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
    pc, oname, otype = lookup(st)
    pos = UsdShade.Shader.Define(st, '/World/m/pos')
    pos.CreateIdAttr('ND_position_vector3')
    if space:
        pos.CreateInput('space', Sdf.ValueTypeNames.String).Set(space)
    pos.CreateOutput('out', Sdf.ValueTypeNames.Vector3f)
    pc.CreateInput('position', Sdf.ValueTypeNames.Vector3f).ConnectToSource(
        pos.ConnectableAPI(), 'out')
    pc.CreateOutput(oname, otype)
    if component is None:
        ss.CreateInput('emission', Sdf.ValueTypeNames.Float).Set(1)
        ss.CreateInput('emission_color', Sdf.ValueTypeNames.Color3f).ConnectToSource(
            pc.ConnectableAPI(), oname)
    else:  # a float input: emission weight = one channel, white emission
        ex = UsdShade.Shader.Define(st, '/World/m/ex')
        ex.CreateIdAttr('ND_extract_vector3')
        ex.CreateInput('in', Sdf.ValueTypeNames.Vector3f).ConnectToSource(
            pc.ConnectableAPI(), oname)
        ex.CreateInput('index', Sdf.ValueTypeNames.Int).Set(component)
        ex.CreateOutput('out', Sdf.ValueTypeNames.Float)
        ss.CreateInput('emission_color', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(1))
        ss.CreateInput('emission', Sdf.ValueTypeNames.Float).ConnectToSource(
            ex.ConnectableAPI(), 'out')
    ss.CreateOutput('out', Sdf.ValueTypeNames.Token)
    m.CreateSurfaceOutput('mtlx').ConnectToSource(ss.ConnectableAPI(), 'out')
    UsdShade.MaterialBindingAPI.Apply(q.GetPrim()).Bind(m)
    cam = UsdGeom.Camera.Define(st, '/World/cam')
    cam.CreateProjectionAttr('orthographic')
    cam.CreateHorizontalApertureAttr(20)
    cam.CreateVerticalApertureAttr(20)
    UsdGeom.Xformable(cam).AddTranslateOp().Set(Gf.Vec3d(0, 0, 5))
    rs = UsdRender.Settings.Define(st, '/Render/rs')
    rs.CreateCameraRel().SetTargets(['/World/cam'])
    rs.CreateResolutionAttr(Gf.Vec2i(RES, RES))
    rs.GetPrim().CreateAttribute('karma:global:pathtracedsamples', Sdf.ValueTypeNames.Int).Set(16)
    rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(256)
    pr = UsdRender.Product.Define(st, '/Render/rs/p')
    pr.CreateProductNameAttr(path.replace('.usda', '.exr'))
    rs.CreateProductsRel().SetTargets([pr.GetPath()])
    rv = UsdRender.Var.Define(st, '/Render/rs/p/C')
    rv.CreateSourceNameAttr('C.*[LO]')
    rv.CreateSourceTypeAttr('lpe')
    rv.CreateDataTypeAttr('color4f')
    a = rv.GetPrim().CreateAttribute
    # Raw ACEScg numbers (husk converts color vars to Rec.709 otherwise).
    a('driver:parameters:aov:husk:output_colorspace', Sdf.ValueTypeNames.String).Set('ACEScg')
    a('driver:parameters:aov:name', Sdf.ValueTypeNames.String).Set('C')
    a('driver:parameters:aov:format', Sdf.ValueTypeNames.Token).Set('color4f')
    a('driver:parameters:aov:multiSampled', Sdf.ValueTypeNames.Bool).Set(True)
    pr.CreateOrderedVarsRel().SetTargets([rv.GetPath()])
    st.Save()
    return path


def render(path, renderer, mode):
    exr = path.replace('.usda', '.exr')
    img = path.replace('.usda', '_%s.exr' % ('karma' if renderer == 'BRAY_HdKarma' else 'punkray'))
    env = dict(os.environ)
    if renderer != 'BRAY_HdKarma' and mode == 'cpu-wf':
        env['PUNKRAY_INTEGRATOR_MODE'] = 'wavefront'
    if renderer != 'BRAY_HdKarma' and mode == 'gpu':
        env['PUNKRAY_DEVICE'] = 'gpu'
    if os.path.exists(exr):
        os.remove(exr)
    r = subprocess.run(['husk', '-V0', '-R', renderer, '-s', '/Render/rs', path],
                       capture_output=True, text=True, env=env)
    if r.returncode != 0 or not os.path.exists(exr):
        sys.exit('%s failed:\n%s%s' % (renderer, r.stdout, r.stderr))
    os.replace(exr, img)
    i = oiio.ImageInput.open(img)
    a = i.read_image(oiio.FLOAT)[..., :3]
    i.close()
    return a


def interior(ref):
    """Pixels where the pixel filter can't change the value: the reference
    equals its own 5x5 mean there (linear ramps pass, edges and kinks don't).
    Not the 2-pixel image border either: the quad ends at the frame, so the
    filter mixes in the black beyond it there."""
    pad = np.pad(ref, ((2, 2), (2, 2), (0, 0)), mode='edge')
    mean = sum(pad[dy:dy + RES, dx:dx + RES] for dy in range(5) for dx in range(5)) / 25
    m = np.abs(mean - ref).max(2) < 0.003
    m[:2] = m[-2:] = False
    m[:, :2] = m[:, -2:] = False
    return m


def run(cases, make, renderers, mode):
    """Renders each case and compares with the model. make(name, prm, opt)
    returns (stage path, reference image); renderers: {label: plugin}.
    Prints one line per case and PASS/FAIL; returns the exit status."""
    fails = []
    for name, prm, opt in cases:
        path, ref = make(name, prm, opt)
        msk = interior(ref) & (ref.max(2) > 0.005)  # lit pixels the filter leaves alone
        line = '%-10s' % name
        for who, plugin in renderers.items():
            img = render(path, plugin, mode)
            err = np.abs(img - ref)[msk]
            p99 = np.percentile(err, 99)
            line += '  %s p99 %.4f mean %s' % (who, p99, img[msk].mean(0).round(4))
            if p99 > TOL:
                fails.append('%s: %s differs from the reference (p99 %.4f)' % (name, who, p99))
        print(line + '  reference mean %s' % ref[msk].mean(0).round(4))
    for f in fails:
        print('FAIL ' + f)
    print('PASS' if not fails else 'FAIL')
    return 1 if fails else 0
