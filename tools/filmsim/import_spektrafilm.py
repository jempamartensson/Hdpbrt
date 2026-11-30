#!/usr/bin/env python3
# Copyright 2026 Jens Mårtensson. Part of Punk Ray (HdPunkRay).
# SPDX-License-Identifier: Apache-2.0
"""Convert spektrafilm film profiles from a local clone into hdPunkRay's stock schema.

    python3 tools/filmsim/import_spektrafilm.py SPEKTRAFILM_CLONE OUTDIR

spektrafilm (github.com/andreavolpato/spektrafilm, formerly agx-emulsion) is
GPL-3.0 code; its profiles are CC BY-SA 4.0 (data/license/SPEKTRAFILM_LICENSE.txt
in the clone). hdPunkRay doesn't ship them: clone spektrafilm yourself, convert
into a directory outside hdPunkRay, and point PUNKRAY_FILM_DIR at it (the delegate's
pbrt:filmStock and tools/filmsim then find the stocks by name). The output
directory gets the licence file and a CHANGELOG.txt describing the conversion,
as the licence asks for derived copies.

Mapping (spektrafilm -> data/film schema):
  log_sensitivity (r, g, b)      -> log_sensitivity (balanced: 0.184 grey under
                                    the reference illuminant reads 1 per layer)
  density_curves, log_exposure   -> characteristic_curve (density above D-min;
                                    log exposure 0 = mid grey, so
                                    mid_grey_log_exposure = log10(0.18 / 0.184))
  channel_density (c, m, y)      -> dye_density; base_density (none: 0)
  reference_illuminant           -> T: CIE A (2856 K blackbody), D50/D55/D65:
                                    CIE daylight; prints: the printer lamp, 3400 K
                                    through spektrafilm's KG3 and lens filter data
                                    (TH-KG3-L), tabulated
  type/stage                     -> negative | print (stage printing) | reversal
Not in the profiles (defaults, marked "defaults" in the files): MTF, RMS
granularity (by film speed), halation (from the profile's antihalation field).
"""
import glob, json, math, os, re, shutil, sys

ILLUMINANT = {'T': {'type': 'blackbody', 'cct': 2856}, 'TH-KG3': {'type': 'blackbody', 'cct': 3400},
              'TH-KG3-L': {'type': 'blackbody', 'cct': 3400}, 'K75P': {'type': 'blackbody', 'cct': 5400}}
MID = math.log10(0.18 / 0.184)


def illuminant(code):
    if code in ILLUMINANT:
        return dict(ILLUMINANT[code], spektrafilm=code)
    m = re.fullmatch(r'D(\d\d)', code or '')
    if m:
        return {'type': 'daylight', 'cct': int(m.group(1)) * 100, 'spektrafilm': code}
    m = re.fullmatch(r'BB(\d+)', code or '')
    if m:
        return {'type': 'blackbody', 'cct': int(m.group(1)), 'spektrafilm': code}
    return {'type': 'daylight', 'cct': 5500, 'spektrafilm': code}


def read_filter(path, wl, percent=False):
    pts = sorted(tuple(map(float, l.split(',')[:2])) for l in open(path) if l.strip() and l[0].isdigit())
    xs, ys = [p[0] for p in pts], [p[1] / (100.0 if percent else 1.0) for p in pts]
    def at(w):
        if w <= xs[0]: return ys[0]
        if w >= xs[-1]: return ys[-1]
        for i in range(1, len(xs)):
            if xs[i] >= w:
                t = (w - xs[i - 1]) / (xs[i] - xs[i - 1]) if xs[i] > xs[i - 1] else 0
                return max(0.0, ys[i - 1] + t * (ys[i] - ys[i - 1]))
    return [at(w) for w in wl]


def printer_lamp(clone, wl):
    """spektrafilm's default enlarger source TH-KG3: 3400 K tungsten halogen
    through a Schott KG3 heat filter (its filter data, from the local clone)."""
    f = os.path.join(clone, 'src', 'spektrafilm', 'data', 'filters')
    kg3 = read_filter(os.path.join(f, 'heat_absorbing', 'schott', 'KG3.csv'), wl)
    bb = [1 / ((w * 1e-9) ** 5 * (math.exp(1.4387769e-2 / (w * 1e-9 * 3400.0)) - 1)) for w in wl]
    v = [b * k for b, k in zip(bb, kg3)]
    m = max(v)
    return {'type': 'tabulated', 'wavelengths_nm': wl, 'values': [x / m for x in v],
            'spektrafilm': 'TH-KG3 (3400 K, KG3 heat filter)'}


def speed(name):
    m = re.search(r'(\d{2,4})[TDtd]?\b', name)
    return int(m.group(1)) if m else 200


def convert(path, clone):
    p = json.load(open(path))
    info, data, meta = p['info'], p['data'], p.get('metadata', {})
    num = lambda v: 0.0 if v is None else float(v)
    wl = [float(w) for w in data['wavelengths']]
    ls = data['log_sensitivity']
    cd = data['channel_density']
    base = data.get('base_density') or [None] * len(wl)
    curves = data['density_curves']
    if info['stage'] == 'printing':
        kind = 'print'
    elif info['type'] == 'positive':
        kind = 'reversal'
    else:
        kind = 'negative'
    iso = speed(info.get('name', info['stock']))
    enlarger = None
    if kind == 'print':  # spektrafilm's colour enlarger: dichroic C/M/Y filters
        nf = os.path.join(clone, 'src', 'spektrafilm', 'data', 'filters', 'neutral_print_filters.json')
        table = json.load(open(nf)).get(info['stock'], {}).get('TH-KG3', {}) if os.path.exists(nf) else {}
        enlarger = {'dichroic': {'edges': [516, 500, 610, 607], 'transitions': [12, 8, 8, 8]},
                    'default_cc': [0, 65, 55],
                    'neutral_cc': {k: [float(x) for x in v] for k, v in table.items()},
                    'normalization': 'geometric mean of the mid-grey exposure'}
    ah = info.get('antihalation', 'strong')
    return {
        'name': info.get('name', info['stock']),
        'id': info['stock'],
        'synthetic': False,
        'source': 'spektrafilm %s profile %s (%s)' % (meta.get('version', ''), info['stock'],
                                                     meta.get('datasource', '')[:200]),
        'license': meta.get('license', 'CC BY-SA 4.0 (see SPEKTRAFILM_LICENSE.txt)'),
        'copyright': meta.get('copyright', 'Andrea Volpato'),
        'type': kind,
        'exposure_index': iso if kind != 'print' else 0,
        'reference_illuminant': (printer_lamp(clone, wl) if kind == 'print'
                                 else illuminant(info.get('reference_illuminant'))),
        'viewing_illuminant': illuminant(info.get('viewing_illuminant', 'D50')),
        'target_print': info.get('target_print'),
        'wavelengths_nm': wl,
        'log_sensitivity': {c: [num(r[i]) if r[i] is not None else -10.0 for r in ls]
                            for i, c in enumerate('rgb')},
        'characteristic_curve': {
            'log_exposure': [float(x) for x in data['log_exposure']],
            'density': {c: [num(r[i]) for r in curves] for i, c in enumerate('rgb')}},
        'mid_grey_log_exposure': MID if kind != 'print' else 0.0,
        'dye_density': dict({c: [num(r[i]) for r in cd] for i, c in enumerate('cmy')},
                            base=[num(b) for b in base]),
        'mtf': {'cycles_per_mm': [0, 10, 20, 40, 80, 160], 'r': [1, 0.97, 0.88, 0.65, 0.35, 0.12],
                'g': [1, 0.99, 0.93, 0.78, 0.48, 0.2], 'b': [1, 0.99, 0.95, 0.83, 0.56, 0.26],
                'defaults': True},
        'rms_granularity': (0 if kind == 'print' else round(4 + 2.2 * math.log2(max(iso, 25) / 50), 1)),
        'rms_granularity_defaults': True,
        'enlarger': enlarger,
        'halation': {'strength': {'none': 0.08, 'weak': 0.03}.get(ah, 0.01), 'radius_um': 250,
                     'defaults': True, 'spektrafilm_antihalation': ah},
    }


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    clone, out = sys.argv[1], os.path.abspath(sys.argv[2])
    here = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
    if os.path.commonpath([out, here]) == here:
        sys.exit('%s is inside hdPunkRay: spektrafilm data must not be shipped with it' % out)
    profiles = sorted(glob.glob(os.path.join(clone, 'src', 'spektrafilm', 'data', 'profiles', '*.json')))
    if not profiles:
        sys.exit('no profiles under %s/src/spektrafilm/data/profiles' % clone)
    os.makedirs(out, exist_ok=True)
    for p in profiles:
        st = convert(p, clone)
        with open(os.path.join(out, os.path.basename(p)), 'w') as f:
            json.dump(st, f, indent=1)
    lic = glob.glob(os.path.join(clone, 'src', 'spektrafilm', 'data', 'license', '*'))
    for l in lic:
        shutil.copy(l, out)
    with open(os.path.join(out, 'CHANGELOG.txt'), 'w') as f:
        f.write('Converted by hdPunkRay tools/filmsim/import_spektrafilm.py from the spektrafilm\n'
                'profiles in %s: same curves, reorganised into hdPunkRay\'s film stock schema\n'
                '(see the script for the mapping); illuminant codes replaced by CCTs (prints: the\n'
                'TH-KG3-L printer lamp from the clone\'s filter data, tabulated); MTF,\n'
                'granularity and halation defaults added (marked "defaults").\n' % clone)
    print('converted %d profiles into %s (licence and CHANGELOG copied)' % (len(profiles), out))


if __name__ == '__main__':
    main()
