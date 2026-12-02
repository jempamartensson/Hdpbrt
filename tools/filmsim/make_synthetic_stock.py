#!/usr/bin/env python3
# Copyright 2026 Jens Mårtensson. Part of Punk Ray (HdPunkRay).
# SPDX-License-Identifier: Apache-2.0
"""Write synthetic film stocks to data/film/ (GPUPLAN L7.1 schema).

    python3 tools/filmsim/make_synthetic_stock.py

These are NOT real stocks: smooth analytic curves with plausible shapes
(Gaussian layer sensitivities and dye absorptions, logistic characteristic
curves) for developing and testing the film pipeline. Real stocks use the same
schema (see data/film/README.md).
"""
import json, math, os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, '..', '..', 'data', 'film')
WL = list(range(360, 835, 5))  # 5 nm, 360-830


def gauss(c, fwhm, scale=1.0):
    s = fwhm / 2.35482
    return [scale * math.exp(-0.5 * ((l - c) / s) ** 2) for l in WL]


def shoulder(c, fwhm, side):
    """A Gaussian dye band that stays at its peak on one side ('lo': towards
    the UV, 'hi': towards the infrared), as real yellow and cyan dyes do."""
    s = fwhm / 2.35482
    return [1.0 if (l < c if side == 'lo' else l > c) else math.exp(-0.5 * ((l - c) / s) ** 2) for l in WL]


def curve(dmin, dmax, gamma, logh_mid, n=61, lo=-4.0, hi=2.0):
    """Logistic D(log H) with slope gamma at logh_mid."""
    xs = [lo + (hi - lo) * i / (n - 1) for i in range(n)]
    k = 4 * gamma / (dmax - dmin)
    return xs, [dmin + (dmax - dmin) / (1 + math.exp(-k * (x - logh_mid))) for x in xs]


def neutral_dyes(c, m, y, light_cct):
    """Scale three dye curves so that together they form a visual neutral of
    density 1.0 under a blackbody of light_cct (as datasheets normalize them)."""
    import numpy as np
    wl = np.array(WL, float)
    def bb(T):
        l = wl * 1e-9
        v = 1 / (l ** 5 * (np.exp(1.4387769e-2 / (l * T)) - 1)); return v / v.max()
    def g(mu, s1, s2):
        s = np.where(wl < mu, s1, s2); return np.exp(-0.5 * ((wl - mu) / s) ** 2)
    cmf = np.stack([1.056 * g(599.8, 37.9, 31.0) + 0.362 * g(442.0, 16.0, 26.7) - 0.065 * g(501.1, 20.4, 26.2),
                    0.821 * g(568.8, 46.9, 40.5) + 0.286 * g(530.9, 16.3, 31.1),
                    1.217 * g(437.0, 11.8, 36.0) + 0.681 * g(459.0, 26.0, 13.8)], 1)
    L = bb(light_cct)
    target = 0.1 * (L @ cmf) / (L @ cmf)[1]  # density 1, the light's chromaticity
    dyes = np.stack([c, m, y], 1)
    a = np.ones(3)
    for _ in range(50):
        xyz = (10.0 ** -(dyes @ a) * L) @ cmf / (L @ cmf)[1]
        J = np.zeros((3, 3))
        for k in range(3):
            da = a.copy(); da[k] += 1e-4
            J[:, k] = (np.log((10.0 ** -(dyes @ da) * L) @ cmf / (L @ cmf)[1]) - np.log(xyz)) / 1e-4
        a -= np.linalg.solve(J, np.log(xyz) - np.log(target))
    return [list(map(float, a[i] * dyes[:, i])) for i in range(3)]


def printing_gammas(dyes, print_sens, gamma):
    """Negative layer gammas that give each print layer the printing-density
    contrast gamma: solve A g = gamma (1, 1, 1), A = d(print log E)/d(layer D)."""
    import numpy as np
    wl = np.array(WL, float)
    l = wl * 1e-9
    lamp = 1 / (l ** 5 * (np.exp(1.4387769e-2 / (l * 3200.0)) - 1))
    dy = np.stack(dyes, 1)
    ps = np.stack(print_sens, 1)
    def logE(D):
        return np.log10((10.0 ** -(dy @ D) * lamp) @ ps)
    D0 = np.array([1.2, 1.6, 1.8])
    A = np.zeros((3, 3))
    for k in range(3):
        d = D0.copy(); d[k] += 1e-4
        A[:, k] = -(logE(d) - logE(D0)) / 1e-4
    return [float(v) for v in np.linalg.solve(A, gamma * np.ones(3))]


def stock(name, kind, ei, illum, sens, gamma, dmin, dmax, dyes, mid=-1.0, grain=6.0, halation=None):
    xs, _ = curve(0, 1, 1, 0)
    cc = {c: curve(dmin[i], dmax[i], gamma[i], mid)[1] for i, c in enumerate('rgb')}
    if kind == 'reversal':  # a positive: density falls as exposure rises
        cc = {c: [dmin[i] + dmax[i] - v for v in cc[c]] for i, c in enumerate('rgb')}
    return {
        'name': name, 'synthetic': True,
        'source': 'synthetic (Punk Ray tools/filmsim/make_synthetic_stock.py), not a real stock',
        'type': kind, 'exposure_index': ei,
        'reference_illuminant': illum,
        'wavelengths_nm': WL,
        'log_sensitivity': {c: [math.log10(max(v, 1e-6)) for v in sens[i]] for i, c in enumerate('rgb')},
        'characteristic_curve': {'log_exposure': xs, 'density': cc},
        'mid_grey_log_exposure': mid,
        'dye_density': dyes,
        'mtf': {'cycles_per_mm': [0, 10, 20, 40, 80, 160],
                'r': [1, 0.98, 0.9, 0.7, 0.4, 0.15], 'g': [1, 1.0, 0.95, 0.8, 0.5, 0.2],
                'b': [1, 1.0, 0.95, 0.85, 0.6, 0.3]},
        'rms_granularity': grain,
        'halation': halation or {'strength': 0.0, 'radius_um': 200},
    }


def main():
    os.makedirs(OUT, exist_ok=True)
    sens = [gauss(650, 70), gauss(545, 70), gauss(445, 60)]  # r g b layers
    # Print dyes: neutral at density 1 under the projector, and still neutral
    # in deep shadows (density 2-3), where light leaks through any gap between
    # the dyes. Plain Gaussians left the violet-blue open: shadows went blue
    # (b/g 1.5 three stops under). Yellow absorbing down into the UV and cyan
    # out into the infrared keep a grey scale within ~7% from -5 to +3 stops.
    c, m, y = neutral_dyes(shoulder(650, 140, 'hi'), gauss(545, 95), shoulder(455, 85, 'lo'), 6000)
    dyes_print = {'c': c, 'm': m, 'y': y, 'base': [0.03 for l in WL]}
    print_sens = [gauss(690, 40), gauss(550, 40), gauss(460, 40)]
    c, m, y = neutral_dyes(gauss(670, 120), gauss(545, 90), gauss(440, 80), 3200)
    # Layer contrasts chosen so the print layers (lamp 3200 K) see equal
    # printing-density contrast, as a real negative is designed to.
    gam = printing_gammas([c, m, y], print_sens, 0.6)
    dyes_neg = {'c': c, 'm': m, 'y': y,
                'base': [0.25 * math.exp(-(l - 360) / 120) + 0.05 for l in WL]}
    # equal layer contrast; D-min differs per layer (the orange mask)
    neg = stock('Punk Ray synthetic negative (tungsten)', 'negative', 500,
                {'type': 'blackbody', 'cct': 3200}, sens, gam,
                [0.2, 0.6, 0.8], [2.2, 2.6, 2.8], dyes_neg,
                halation={'strength': 0.04, 'radius_um': 250})

    prt = stock('Punk Ray synthetic print', 'print', 0, {'type': 'blackbody', 'cct': 3200},
                print_sens, [2.8, 2.8, 2.8],
                [0.05, 0.05, 0.05], [3.2, 3.2, 3.2], dyes_print, mid=0.0, grain=0.0)
    # Reversal dyes shaped like the print's (viewed directly: grey within 1% from -5 to +3 stops).
    rev = stock('Punk Ray synthetic reversal (daylight)', 'reversal', 100,
                {'type': 'daylight', 'cct': 5500}, sens, [1.8, 1.8, 1.8],
                [0.1, 0.1, 0.1], [3.3, 3.3, 3.3],
                dict(zip('cmy', neutral_dyes(shoulder(650, 120, 'hi'), gauss(545, 105), shoulder(455, 95, 'lo'), 5500)),
                     base=[0.05 for l in WL]))
    # The print's mid grey is where it reaches density 1.0 (about 10% of
    # screen white), the usual aim for an 18% grey.
    xs, ys = prt['characteristic_curve']['log_exposure'], prt['characteristic_curve']['density']['g']
    i = next(k for k in range(len(ys)) if ys[k] >= 1.0)
    prt['mid_grey_log_exposure'] = xs[i - 1] + (1.0 - ys[i - 1]) / (ys[i] - ys[i - 1]) * (xs[i] - xs[i - 1])
    for st, fn in ((neg, 'punkray_synthetic_negative.json'), (prt, 'punkray_synthetic_print.json'),
                   (rev, 'punkray_synthetic_reversal.json')):
        with open(os.path.join(OUT, fn), 'w') as f:
            json.dump(st, f, indent=1)
        print('wrote', fn)


if __name__ == '__main__':
    main()
