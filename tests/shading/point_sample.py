"""Punk Ray VDB Sample in points mode (GPUPLAN L12.3): VDB points read with
Karma's Point Read lookup.

The same four points and cases as point_read.py (pointlib.py), written as
VDB points (Houdini's Convert VDB Points SOP, keeping id for the Atop order)
and read by ND_punkray_vdbsample_color3 with mode "points". Compared with the
same brute-force model; plus "default" (the node's default where no point is
within the search radius) and "coarse" (a voxel size of 0.5, so the search
crosses voxel and leaf boundaries differently).

  hython tests/shading/point_sample.py [--mode cpu|cpu-wf|gpu] [--out DIR]
"""
import argparse
import os
import sys
import tempfile

import hou
from pxr import Gf, Sdf, UsdShade

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pointlib as pl  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--mode', default='cpu', choices=['cpu', 'cpu-wf', 'gpu'])
ap.add_argument('--out', default=None)
args = ap.parse_args()
out = args.out or tempfile.mkdtemp(prefix='punkray-pointsample-')
os.makedirs(out, exist_ok=True)


def write_vdb_points(path, pscale=True, voxel=0.05):
    """The points through Convert VDB Points into a .vdb."""
    src = os.path.join(out, os.path.basename(path).replace('.vdb', '_src.bgeo.sc'))
    pl.houdini_points(pscale).saveToFile(src)
    geo = hou.node('/obj').createNode('geo')
    f = geo.createNode('file')
    f.parm('file').set(src)
    cv = geo.createNode('convertvdbpoints')
    cv.setInput(0, f)
    cv.parm('transform').set('voxelsizeonly')
    cv.parm('voxelsize').set(voxel)
    w = geo.createNode('file')
    w.setInput(0, cv)
    w.parm('filemode').set(2)
    w.parm('file').set(path)
    w.cook(force=True)
    geo.destroy()
    if not os.path.exists(path):
        sys.exit('could not write ' + path)
    return path


files = {'': write_vdb_points(os.path.join(out, 'points.vdb')),
         'nops': write_vdb_points(os.path.join(out, 'points_nops.vdb'), pscale=False),
         'coarse': write_vdb_points(os.path.join(out, 'points_coarse.vdb'), voxel=0.5)}
DEFAULT = (0.1, 0.2, 0.15)
CASES = pl.CASES + [('default', {'blendmode': 2, 'radius': 0.3}, {'default': DEFAULT}),
                    ('coarse', {'blendmode': 2}, {'file': 'coarse'})]


def make(name, prm, opt):
    prm = dict({'radius': 1.0}, **prm)
    nops = opt.get('nops', False)
    shift = opt.get('shift', 0.0)
    ref = pl.reference(prm, shift=0.0 if opt.get('space') == 'world' else shift,
                       pscale=not nops, default=opt.get('default'))
    if 'component' in opt:
        ref = ref[..., opt['component']:opt['component'] + 1].repeat(3, axis=2)
    pfile = files['nops' if nops else opt.get('file', '')]

    def lookup(st):
        n = UsdShade.Shader.Define(st, '/World/m/pc')
        n.CreateIdAttr('ND_punkray_vdbsample_color3')
        n.CreateInput('mode', Sdf.ValueTypeNames.String).Set('points')
        n.CreateInput('file', Sdf.ValueTypeNames.Asset).Set(pfile)
        types = {float: Sdf.ValueTypeNames.Float, int: Sdf.ValueTypeNames.Int}
        for k, v in prm.items():
            n.CreateInput(k, types[type(v)]).Set(v)
        if 'default' in opt:
            n.CreateInput('default', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*opt['default']))
        return n, 'out', Sdf.ValueTypeNames.Color3f

    path = pl.scene(out, name, lookup, space=opt.get('space'), shift=shift,
                    component=opt.get('component'))
    return path, ref


sys.exit(pl.run(CASES, make, {'Punk Ray': 'HdPunkRayRendererPlugin'}, args.mode))
