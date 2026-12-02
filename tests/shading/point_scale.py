"""Point lookups at scale (GPUPLAN L12.3): Karma's Point Read on a .bgeo.sc
against Punk Ray VDB Sample (points mode) on the same points as VDB points.
A benchmark, not a pass/fail test.

N points scattered in a unit cube (Cd, pscale, id); a quad through its middle
looks them up (radius 3x the mean spacing, maxpoints 10, average blend) and
emits the result. Each run is a fresh husk, so the delegate's conversion
(bgeo: HDK load + point file; VDB: vdb2nvdb --points) and pbrt's load (bgeo:
kd-tree build) are in the total. Reports per run: the total wall time, the
render time and pbrt's peak memory from Punk Ray's log, and the mean of the
image (both formats must agree). VDB voxel size: Convert VDB Points' default
(8 points per voxel), and at 10M also fixed sizes of 1/4 and 4x the radius.

  hython tests/shading/point_scale.py [--counts 1e6,1e7,5e7] [--devices cpu,gpu]
      [--spp 16] [--out DIR]
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
import time

import hou
import numpy as np
import OpenImageIO as oiio
from pxr import Gf, Sdf, Usd, UsdGeom, UsdRender, UsdShade, Vt

ap = argparse.ArgumentParser()
ap.add_argument('--counts', default='1e6,1e7,5e7')
ap.add_argument('--devices', default='cpu,gpu')
ap.add_argument('--spp', type=int, default=16)
ap.add_argument('--out', default=None)
args = ap.parse_args()
out = args.out or tempfile.mkdtemp(prefix='punkray-pointscale-')
os.makedirs(out, exist_ok=True)
RES = 512


def make_points(n):
    """bgeo.sc and VDB points files for n points; returns (bgeo, {label: vdb})."""
    bgeo = os.path.join(out, 'pts_%d.bgeo.sc' % n)
    vdbs = {'8/voxel': os.path.join(out, 'pts_%d.vdb' % n)}
    radius = 3 * n ** (-1 / 3)
    if n == 10 ** 7:
        vdbs['vox r/4'] = os.path.join(out, 'pts_%d_fine.vdb' % n)
        vdbs['vox 4r'] = os.path.join(out, 'pts_%d_coarse.vdb' % n)
    if all(os.path.exists(p) for p in [bgeo] + list(vdbs.values())):
        return bgeo, vdbs
    geo = hou.node('/obj').createNode('geo')
    gen = geo.createNode('pointgenerate')
    gen.parm('npts').set(n)
    w = geo.createNode('attribwrangle')
    w.setInput(0, gen)
    w.parm('snippet').set('v@P = set(rand(@ptnum + 0.11), rand(@ptnum + 0.37), rand(@ptnum + 0.83)) - 0.5;'
                          ' v@Cd = set(rand(@ptnum), rand(@ptnum + 0.5), rand(@ptnum + 0.7)) * 0.6 + 0.2;'
                          ' f@pscale = %g * (0.5 + rand(@ptnum + 0.3)); i@id = @ptnum;' % radius)
    f = geo.createNode('file')
    f.setInput(0, w)
    f.parm('filemode').set(2)
    f.parm('file').set(bgeo)
    f.cook(force=True)
    for label, path in vdbs.items():
        cv = geo.createNode('convertvdbpoints')
        cv.setInput(0, w)
        if label != '8/voxel':
            cv.parm('transform').set('voxelsizeonly')
            cv.parm('voxelsize').set(radius / 4 if label == 'vox r/4' else radius * 4)
        fw = geo.createNode('file')
        fw.setInput(0, cv)
        fw.parm('filemode').set(2)
        fw.parm('file').set(path)
        fw.cook(force=True)
    geo.destroy()
    return bgeo, vdbs


def scene(name, n, pfile, vdb):
    path = os.path.join(out, name + '.usda')
    st = Usd.Stage.CreateNew(path)
    q = UsdGeom.Mesh.Define(st, '/World/quad')
    q.GetPointsAttr().Set(Vt.Vec3fArray([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)]))
    q.GetFaceVertexCountsAttr().Set([4])
    q.GetFaceVertexIndicesAttr().Set([0, 1, 2, 3])
    q.GetSubdivisionSchemeAttr().Set('none')
    m = UsdShade.Material.Define(st, '/World/m')
    ss = UsdShade.Shader.Define(st, '/World/m/ss')
    ss.CreateIdAttr('ND_standard_surface_surfaceshader')
    ss.CreateInput('base', Sdf.ValueTypeNames.Float).Set(0)
    ss.CreateInput('specular', Sdf.ValueTypeNames.Float).Set(0)
    ss.CreateInput('emission', Sdf.ValueTypeNames.Float).Set(1)
    pc = UsdShade.Shader.Define(st, '/World/m/pc')
    radius = 3 * n ** (-1 / 3)
    if vdb:
        pc.CreateIdAttr('ND_punkray_vdbsample_color3')
        pc.CreateInput('mode', Sdf.ValueTypeNames.String).Set('points')
        oname, otype = 'out', Sdf.ValueTypeNames.Color3f
    else:
        pc.CreateIdAttr('kma_pcread')
        pc.CreateInput('attrib', Sdf.ValueTypeNames.String).Set('Cd')
        oname, otype = 'result', Sdf.ValueTypeNames.Vector3f
    pc.CreateInput('file', Sdf.ValueTypeNames.Asset).Set(pfile)
    pc.CreateInput('radius', Sdf.ValueTypeNames.Float).Set(radius)
    pc.CreateInput('maxpoints', Sdf.ValueTypeNames.Int).Set(10)
    pos = UsdShade.Shader.Define(st, '/World/m/pos')
    pos.CreateIdAttr('ND_position_vector3')
    pos.CreateOutput('out', Sdf.ValueTypeNames.Vector3f)
    pc.CreateInput('position', Sdf.ValueTypeNames.Vector3f).ConnectToSource(
        pos.ConnectableAPI(), 'out')
    pc.CreateOutput(oname, otype)
    ss.CreateInput('emission_color', Sdf.ValueTypeNames.Color3f).ConnectToSource(
        pc.ConnectableAPI(), oname)
    ss.CreateOutput('out', Sdf.ValueTypeNames.Token)
    m.CreateSurfaceOutput('mtlx').ConnectToSource(ss.ConnectableAPI(), 'out')
    UsdShade.MaterialBindingAPI.Apply(q.GetPrim()).Bind(m)
    cam = UsdGeom.Camera.Define(st, '/World/cam')
    cam.CreateProjectionAttr('orthographic')
    cam.CreateHorizontalApertureAttr(10)
    cam.CreateVerticalApertureAttr(10)
    UsdGeom.Xformable(cam).AddTranslateOp().Set(Gf.Vec3d(0, 0, 5))
    rs = UsdRender.Settings.Define(st, '/Render/rs')
    rs.CreateCameraRel().SetTargets(['/World/cam'])
    rs.CreateResolutionAttr(Gf.Vec2i(RES, RES))
    rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(args.spp)
    st.Save()
    return path


def render(path, device):
    exr = path.replace('.usda', '_%s.exr' % device)
    env = dict(os.environ)
    if device == 'gpu':
        env['PUNKRAY_DEVICE'] = 'gpu'
    t = time.time()
    r = subprocess.run(['husk', '-V2', '-R', 'HdPunkRayRendererPlugin', '-s', '/Render/rs',
                        '-o', exr, path], capture_output=True, text=True, env=env)
    wall = time.time() - t
    log = r.stdout + r.stderr
    if r.returncode != 0 or not os.path.exists(exr):
        return None, log
    m = re.search(r'done, \d+ spp in ([\d.]+) s.*peak memory ([\d.]+) (\w+)', log)
    rt = float(m.group(1)) if m else float('nan')
    mem = float(m.group(2)) * (1024 if m and m.group(3) == 'GiB' else 1) if m else float('nan')
    img = oiio.ImageInput.open(exr).read_image(oiio.FLOAT)[..., :3]
    return (wall, rt, mem, img.mean()), log


print('%-9s %-8s %-15s %8s %8s %10s %8s' % ('points', 'device', 'source', 'total s',
                                             'render s', 'peak MiB', 'mean'))
for n in [int(float(c)) for c in args.counts.split(',')]:
    t = time.time()
    bgeo, vdbs = make_points(n)
    print('# %d points written in %.0f s (bgeo %.0f MB, vdb %.0f MB)' % (
        n, time.time() - t, os.path.getsize(bgeo) / 1e6,
        os.path.getsize(vdbs['8/voxel']) / 1e6), flush=True)
    runs = [('bgeo kd-tree', bgeo, False)] + [('vdb ' + k, v, True) for k, v in vdbs.items()]
    for device in args.devices.split(','):
        for label, pfile, vdb in runs:
            name = 'scale_%d_%s' % (n, re.sub(r'\W+', '_', label))
            res, log = render(scene(name, n, pfile, vdb), device)
            if res is None:
                print('%-9d %-8s %-15s failed: %s' % (n, device, label, log.strip()[-300:]))
                continue
            print('%-9d %-8s %-15s %8.1f %8.1f %10.0f %8.4f' % ((n, device, label) + res),
                  flush=True)
