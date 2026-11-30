#!/usr/bin/env python3
# Copyright 2026 Jens Mårtensson. Part of Punk Ray (HdPunkRay).
# SPDX-License-Identifier: Apache-2.0
"""Viewport film looks as an OCIO v2 config (GPUPLAN L7.4).

    python3 tools/filmsim/make_ocio.py outdir [--pair NEG.json PRINT.json]... [--stock REV.json]...
                                             [--exposure STOPS]

Writes outdir/punkray-film.ocio and one .cube per look. The scene-linear input
is the raw layer exposure that pbrt writes with the punkrayfilm sensor (colour
space "film layers"); each view "Film / <stock>" runs curves -> dyes -> print
-> projection (tools/filmsim, no grain, halation or MTF: those are spatial and
only in the post pass) and shows the result on an sRGB display. Point OCIO at
the file (OCIO=outdir/punkray-film.ocio) in Houdini or Blender while rendering
with pbrt:sensor film.
"""
import argparse, math, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import filmsim as F

LOG2_MID = math.log2(0.18)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('outdir')
    ap.add_argument('--pair', nargs=2, action='append', default=[], metavar=('NEG', 'PRINT'))
    ap.add_argument('--stock', action='append', default=[], help='reversal or B&W stock')
    ap.add_argument('--exposure', type=float, default=0.0)
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    looks = []
    for neg, prt in args.pair:
        looks.append((F.Stock(neg), F.Stock(prt)))
    for s in args.stock:
        looks.append((F.Stock(s), None))
    views, spaces = [], []
    for st, pr in looks:
        name = st.name + (' -> ' + pr.name if pr else '')
        fn = re.sub(r'[^A-Za-z0-9]+', '_', name).strip('_').lower() + '.cube'
        grid, lut = F.build_density_lut(st, pr, 64, (0, 0, 0))
        F.write_cube(os.path.join(args.outdir, fn), st, grid, lut, args.exposure)
        cs = 'Film: ' + name
        spaces.append(
            '  - !<ColorSpace>\n'
            '    name: "%s"\n'
            '    family: Film\n'
            '    description: "film layer exposures through %s (ACEScg out)"\n'
            '    from_scene_reference: !<GroupTransform>\n'
            '      children:\n'
            '        - !<AllocationTransform> {allocation: lg2, vars: [%.6f, %.6f]}\n'
            '        - !<FileTransform> {src: %s, interpolation: tetrahedral}\n'
            % (cs, name, LOG2_MID - 8, LOG2_MID + 8, fn))
        views.append((name, cs))
    view_lines = ''.join('    - !<View> {name: "Film / %s", colorspace: "%s - display"}\n' % (n, c) for n, c in views)
    disp_spaces = ''.join(
        '  - !<ColorSpace>\n'
        '    name: "%s - display"\n'
        '    family: Film\n'
        '    from_scene_reference: !<GroupTransform>\n'
        '      children:\n'
        '        - !<ColorSpaceTransform> {src: film layers, dst: "%s"}\n'
        '        - !<MatrixTransform> {matrix: [1.70505, -0.62179, -0.08326, 0, -0.13026, 1.14080, -0.01055, 0, -0.02400, -0.12897, 1.15297, 0, 0, 0, 0, 1]}\n'
        '        - !<ExponentWithLinearTransform> {gamma: 2.4, offset: 0.055, direction: inverse}\n'
        % (c, c) for _, c in views)
    cfg = ('ocio_profile_version: 2.1\n'
           'description: hdPunkRay film looks (tools/filmsim/make_ocio.py)\n'
           'search_path: "."\n'
           'roles:\n  scene_linear: film layers\n  default: film layers\n'
           'displays:\n  sRGB:\n' + view_lines +
           '    - !<View> {name: Raw, colorspace: film layers}\n'
           'active_displays: [sRGB]\n'
           'colorspaces:\n'
           '  - !<ColorSpace>\n'
           '    name: film layers\n'
           '    family: Film\n'
           '    description: raw layer exposures (pbrt punkrayfilm sensor; 0.18 = mid grey)\n'
           '    isdata: false\n' + ''.join(spaces) + disp_spaces)
    with open(os.path.join(args.outdir, 'punkray-film.ocio'), 'w') as f:
        f.write(cfg)
    print('wrote %s with %d film views' % (os.path.join(args.outdir, 'punkray-film.ocio'), len(views)))


if __name__ == '__main__':
    main()
