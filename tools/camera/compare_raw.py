#!/usr/bin/env python3
# Copyright 2026 Jens Mårtensson. Part of Punk Ray (HdPunkRay).
# SPDX-License-Identifier: Apache-2.0
"""Camera raw check (GPUPLAN L8.4): ColorChecker patches rendered by pbrt with a
camera sensor in raw mode, against a reference, one exposure constant fitted.

    python3 tools/camera/compare_raw.py --pbrt build/pbrt/punkray --pbrt-src src/pbrt-v4
        [--sensor canon_eos_5d_mkii | --sensor-file curves.csv]
        [--light blackbody:3200 | --light daylight:5500]
        [--raw photo.CR2 --patches patches.json]  [--out dir]

Reference: by default each patch's raw RGB predicted from the camera curves,
the patch spectrum and the light (the spectral rig's P6 prediction), which
checks the renderer's chain; with --raw, a photo of the chart decoded with
rawpy (black level subtracted, no white balance, linear, half size) and patch
boxes from --patches ({"patches": [[x0, y0, x1, y1], ...]} in row order, 24 of
them, in the half-size image). One constant k (raw DN per rendered unit) is fitted
on the grey patches; then grey patches must agree within 3 % per channel and
colour patches within 5 % (GPUPLAN L8.4).

The ColorChecker spectra are BabelColor's (Danny Pascale), which pbrt-v4 carries
by permission in src/pbrt/film.cpp; they are read from that pbrt source tree at
run time, not copied into hdPunkRay.
"""
import argparse, json, math, os, re, subprocess, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'filmsim'))
import filmsim as F  # spectra helpers, PFM I/O

GREYS = list(range(18, 24))  # row 4 of the chart: white ... black


def checker_spectra(pbrt_src):
    src = open(os.path.join(pbrt_src, 'src', 'pbrt', 'film.cpp')).read()
    block = src[src.index('PixelSensor::swatchReflectances'):]
    out = []
    for m in re.finditer(r'FromInterleaved\(\s*\{(.*?)\}', block, re.S):
        v = [float(x) for x in m.group(1).replace('\n', ' ').split(',') if x.strip()]
        out.append((np.array(v[0::2]), np.array(v[1::2])))
        if len(out) == 24:
            break
    return out


def camera_curves(args, pbrt_src):
    if args.sensor_file:
        rows = []
        for line in open(args.sensor_file):
            line = line.split('#')[0].replace(';', ',').replace('\t', ',')
            try:
                rows.append([float(x) for x in line.split(',')[:4]])
            except ValueError:
                continue
        a = np.array([r for r in rows if len(r) == 4])
        return a[:, 0], a[:, 1:]
    src = open(os.path.join(pbrt_src, 'src', 'pbrt', 'util', 'spectrum.cpp')).read()
    cs = []
    for c in 'rgb':
        m = re.search(r'const Float %s_%s\[\]\s*=\s*\{(.*?)\};' % (args.sensor, c), src, re.S)
        v = [float(x.strip().rstrip('f')) for x in re.sub(r'//[^\n]*', '', m.group(1)).split(',') if x.strip()]
        cs.append(v)
    lam = np.array(cs[0][0::2])
    return lam, np.stack([np.array(c[1::2]) for c in cs], 1)


def light_spectrum(desc, wl):
    kind, T = desc.split(':')
    return F.illuminant({'type': kind, 'cct': float(T)}, wl)


def scene(args, spectra, out_pfm, path):
    kind, T = args.light.split(':')
    light = ('"blackbody L" [%s]' % T) if kind == 'blackbody' else ('"spectrum L" "stdillum-D%s"' % T[:2]
                                                                    if T in ('5000', '6500') else
                                                                    '"blackbody L" [%s]' % T)
    if args.sensor_file:
        sens = '"string sensor" "punkraytable" "string punkraysensorfile" "%s"' % os.path.abspath(args.sensor_file)
    else:
        sens = '"string sensor" "%s" "bool punkrayrawsensor" true' % args.sensor
    lines = ['Film "rgb" "string filename" "%s" "integer xresolution" 600 "integer yresolution" 400 %s'
             % (out_pfm, sens),
             'Sampler "zsobol" "integer pixelsamples" 256', 'Integrator "volpath" "integer maxdepth" 1',
             'LookAt 0 0 -5  0 0 0  0 1 0', 'Camera "orthographic" "float screenwindow" [-3 3 -2 2]',
             'WorldBegin', 'LightSource "infinite" %s' % light]
    for i, (lam, refl) in enumerate(spectra):
        r, c = divmod(i, 6)
        x, y = -2.5 + c, 1.5 - r
        sp = ' '.join('%g %g' % (l, v) for l, v in zip(lam, refl))
        lines.append('AttributeBegin Material "diffuse" "spectrum reflectance" [ %s ]' % sp)
        lines.append(' Shape "bilinearmesh" "point3 P" [%g %g 0 %g %g 0 %g %g 0 %g %g 0] AttributeEnd'
                     % (x - 0.4, y - 0.4, x + 0.4, y - 0.4, x - 0.4, y + 0.4, x + 0.4, y + 0.4))
    open(path, 'w').write('\n'.join(lines) + '\n')


def patch_means(img, boxes):
    return np.array([img[y0:y1, x0:x1].reshape(-1, 3).mean(0) for x0, y0, x1, y1 in boxes])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--pbrt', required=True)
    ap.add_argument('--pbrt-src', required=True)
    ap.add_argument('--sensor', default='canon_eos_5d_mkii')
    ap.add_argument('--sensor-file')
    ap.add_argument('--light', default='blackbody:3200')
    ap.add_argument('--raw')
    ap.add_argument('--patches')
    ap.add_argument('--out', default='.')
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    spectra = checker_spectra(args.pbrt_src)
    pfm = os.path.abspath(os.path.join(args.out, 'checker.pfm'))
    scene(args, spectra, pfm, os.path.join(args.out, 'checker.pbrt'))
    subprocess.run([args.pbrt, '--quiet', os.path.join(args.out, 'checker.pbrt')], check=True)
    img = F.read_pfm(pfm)
    boxes = []
    for i in range(24):  # rendered patch centres (orthographic, 100 px per unit)
        r, c = divmod(i, 6)
        cx, cy = int(300 + (-2.5 + c) * 100), int(200 - (1.5 - r) * 100)
        boxes.append((cx - 25, cy - 25, cx + 25, cy + 25))
    rendered = patch_means(img, boxes)

    if args.raw:
        import rawpy
        with rawpy.imread(args.raw) as raw:
            rgb = raw.postprocess(half_size=True, no_auto_bright=True, use_camera_wb=False,
                                  user_wb=[1, 1, 1, 1], output_color=rawpy.ColorSpace.raw,
                                  gamma=(1, 1), output_bps=16, user_black=None)
        ref = patch_means(rgb.astype(np.float64), json.load(open(args.patches))['patches'])
        what = 'raw photo %s' % os.path.basename(args.raw)
    else:
        lam, curves = camera_curves(args, args.pbrt_src)
        wl = np.arange(380.0, 731.0, 1.0)
        L = light_spectrum(args.light, wl)
        S = np.stack([np.interp(wl, lam, curves[:, c], left=0, right=0) for c in range(3)], 1)
        ref = np.array([(L * np.interp(wl, l, r))[None, :] @ S for l, r in spectra])[:, 0, :]
        what = 'prediction from the curves, patch spectra and light'

    k = np.exp(np.mean(np.log(ref[GREYS[1:5]] / rendered[GREYS[1:5]])))  # mid greys
    err = rendered * k / ref - 1
    grey = np.abs(err[GREYS[1:5]]).max()
    colour = np.abs(err[:18]).max()
    print('reference: %s; light %s; sensor %s' % (what, args.light, args.sensor_file or args.sensor))
    print('k = %.6g (reference units per rendered unit)' % k)
    for i in range(24):
        print('patch %2d  rendered*k / reference - 1: %+.4f %+.4f %+.4f' % (i + 1, *err[i]))
    ok = grey < 0.03 and colour < 0.05
    print('%s: grey patches max %.2f %% (< 3 %%), colour patches max %.2f %% (< 5 %%)'
          % ('PASS' if ok else 'FAIL', 100 * grey, 100 * colour))
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
