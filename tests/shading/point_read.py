"""Karma's Point Read (kma_pcread) in Punk Ray (GPUPLAN L12.2, pbrt patch 80).

A quad emits the Point Read of four points (Cd, pscale) from a .bgeo.sc file.
Each case renders with husk and is compared with a brute-force numpy
evaluation of Karma's lookup (pointlib.py, shared with point_sample.py).
Pixels near the pattern's edges (the pixel filter blurs them: the reference
differs from its 5x5 mean) are left out; the rest must agree within 0.02
(p99; spectral noise).
Cases: every blend mode, maxpoints 2, linear falloff, rolloff 0.5 and 1.5, no
pscale attribute, a float input through ND_extract, world vs object space on
a moved quad. --karma also renders Karma and compares the same pixels.
Colors stay inside Rec.709 (ACEScg colors near the AP1 primaries can't be
reached by pbrt's spectra; CLAUDE.md, ACEScg).

  hython tests/shading/point_read.py [--mode cpu|cpu-wf|gpu] [--karma] [--out DIR]
"""
import argparse
import os
import sys
import tempfile

from pxr import Sdf, UsdShade

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pointlib as pl  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--mode', default='cpu', choices=['cpu', 'cpu-wf', 'gpu'])
ap.add_argument('--karma', action='store_true')
ap.add_argument('--out', default=None)
args = ap.parse_args()
out = args.out or tempfile.mkdtemp(prefix='punkray-pointread-')
os.makedirs(out, exist_ok=True)


def write_points(path, pscale=True):
    pl.houdini_points(pscale).saveToFile(path)
    return path


pfile = write_points(os.path.join(out, 'points.bgeo.sc'))
pfile_nops = write_points(os.path.join(out, 'points_nopscale.bgeo.sc'), pscale=False)


def make(name, prm, opt):
    prm = dict({'radius': 1.0}, **prm)
    nops = opt.get('nops', False)
    shift = opt.get('shift', 0.0)
    ref = pl.reference(prm, shift=0.0 if opt.get('space') == 'world' else shift,
                       pscale=not nops)
    if 'component' in opt:
        ref = ref[..., opt['component']:opt['component'] + 1].repeat(3, axis=2)

    def lookup(st):
        pc = UsdShade.Shader.Define(st, '/World/m/pc')
        pc.CreateIdAttr('kma_pcread')
        pc.CreateInput('file', Sdf.ValueTypeNames.Asset).Set(pfile_nops if nops else pfile)
        pc.CreateInput('attrib', Sdf.ValueTypeNames.String).Set('Cd')
        types = {float: Sdf.ValueTypeNames.Float, int: Sdf.ValueTypeNames.Int}
        for k, v in prm.items():
            pc.CreateInput(k, types[type(v)]).Set(v)
        return pc, 'result', Sdf.ValueTypeNames.Vector3f

    path = pl.scene(out, name, lookup, space=opt.get('space'), shift=shift,
                    component=opt.get('component'))
    return path, ref


renderers = {'Punk Ray': 'HdPunkRayRendererPlugin'}
if args.karma:
    renderers['Karma'] = 'BRAY_HdKarma'
sys.exit(pl.run(pl.CASES, make, renderers, args.mode))
