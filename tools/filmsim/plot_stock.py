#!/usr/bin/env python3
# Copyright 2026 Jens Mårtensson. Part of Punk Ray (HdPunkRay).
# SPDX-License-Identifier: Apache-2.0
"""Plot a film stock (data/film schema) for checking it by eye (GPUPLAN L7.1).

    python3 tools/filmsim/plot_stock.py data/film/<stock>.json out.png [--datasheet page.png]

Panels: log spectral sensitivity per layer, characteristic curves (with the
mid-grey log H marked), spectral dye densities (+ base), MTF. --datasheet puts
an image of the maker's datasheet page beside them, for comparing digitised
curves.
"""
import argparse, json
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

COL = {'r': 'tab:red', 'g': 'tab:green', 'b': 'tab:blue', 'c': 'tab:cyan', 'm': 'tab:pink',
       'y': 'gold', 'base': 'k'}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('stock')
    ap.add_argument('out')
    ap.add_argument('--datasheet')
    a = ap.parse_args()
    s = json.load(open(a.stock))
    wl = s['wavelengths_nm']
    n = 5 if a.datasheet else 4
    fig, ax = plt.subplots(1, n, figsize=(4.2 * n, 3.8))
    for c in 'rgb':
        ax[0].plot(wl, s['log_sensitivity'][c], COL[c])
    ax[0].set(title='log sensitivity', xlabel='nm')
    cc = s['characteristic_curve']
    for c in 'rgb':
        ax[1].plot(cc['log_exposure'], cc['density'][c], COL[c])
    ax[1].axvline(s.get('mid_grey_log_exposure', 0), color='0.5', ls=':')
    ax[1].set(title='characteristic curves', xlabel='log H', ylabel='density')
    for k, v in s['dye_density'].items():
        ax[2].plot(wl, v, COL.get(k, 'k'), label=k)
    ax[2].legend(fontsize=7)
    ax[2].set(title='dye density', xlabel='nm')
    if s.get('mtf'):
        for c in 'rgb':
            ax[3].plot(s['mtf']['cycles_per_mm'], s['mtf'][c], COL[c])
        ax[3].set(title='MTF', xlabel='cycles/mm')
    if a.datasheet:
        ax[4].imshow(plt.imread(a.datasheet))
        ax[4].axis('off')
        ax[4].set_title('datasheet')
    fig.suptitle('%s  (%s, EI %s%s)' % (s['name'], s['type'], s.get('exposure_index'),
                                       ', SYNTHETIC' if s.get('synthetic') else ''))
    fig.tight_layout()
    fig.savefig(a.out, dpi=110)
    print('wrote', a.out)


if __name__ == '__main__':
    main()
