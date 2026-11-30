#!/usr/bin/env python3
# Copyright 2026 Jens Mårtensson. Part of Punk Ray (HdPunkRay).
# SPDX-License-Identifier: Apache-2.0
# Build tools/lens/glass.json (GPUPLAN L6.1): Sellmeier coefficients, nd and vd
# of SCHOTT, OHARA and HOYA optical glasses from the refractiveindex.info
# database (public domain, CC0 1.0; its glass data come from the makers'
# Zemax catalogues). Pinned to one commit so the catalogue is reproducible.
#
#   python3 tools/lens/build_glass_catalog.py [out.json]
import json, math, os, sys, urllib.request

REPO = 'polyanskiy/refractiveindex.info-database'
COMMIT = 'e6d15e364f70de1cad8a96a20f75689f2fba8b21'
VENDORS = ('schott', 'ohara', 'hoya')
LD, LF, LC = 0.5875618, 0.4861327, 0.6562725  # d, F, C lines (um)


def get(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read().decode('utf-8')


def dispersion_from(text):
    """('sellmeier', [B1 B2 B3 C1 C2 C3], C in um^2) for formula 1/2 with up to three
    terms, ('index', n(lambda)) for formula 3 (polynomial in n^2), else None."""
    import yaml
    for d in yaml.safe_load(text).get('DATA', []):
        t = d.get('type', '')
        if t not in ('formula 1', 'formula 2', 'formula 3'):
            continue
        c = [float(v) for v in str(d['coefficients']).split()]
        if t == 'formula 3':  # n^2 = c0 + sum c[i] lambda^c[i+1]
            def n3(lam, c=c):
                v = c[0] + sum(c[i] * lam ** c[i + 1] for i in range(1, len(c) - 1, 2))
                return math.sqrt(v)
            return ('index', n3)
        if c[0] != 0:
            return None
        B, C = c[1::2], c[2::2]
        if any(B[3:]) or len(B) < 3:  # more than three Sellmeier terms
            if len(B) < 3:
                B, C = B + [0] * (3 - len(B)), C + [0] * (3 - len(C))
            else:
                return None
        B, C = B[:3], C[:3]
        if t == 'formula 1':  # formula 1 stores sqrt(C)
            C = [v * v for v in C]
        return ('sellmeier', B + C)
    return None


def n_at(s, lam):
    l2 = lam * lam
    return math.sqrt(1 + sum(s[k] * l2 / (l2 - s[3 + k]) for k in range(3)))


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), 'glass.json')
    tree = json.loads(get('https://api.github.com/repos/%s/git/trees/%s?recursive=1' % (REPO, COMMIT)))
    glasses, skipped = {}, []
    for item in tree['tree']:
        p = item['path']
        parts = p.split('/')
        if (item['type'] != 'blob' or len(parts) != 6 or parts[2] != 'specs' or
                parts[3] not in VENDORS or parts[4] != 'optical' or not p.endswith('.yml')):
            continue
        name = parts[5][:-4]
        disp = dispersion_from(get('https://raw.githubusercontent.com/%s/%s/%s' % (REPO, COMMIT, p)))
        if not disp:
            skipped.append('%s/%s' % (parts[3], name))
            continue
        kind, data = disp
        n = (lambda lam: n_at(data, lam)) if kind == 'sellmeier' else data
        nd, nF, nC = n(LD), n(LF), n(LC)
        g = {'vendor': parts[3].upper(), 'nd': round(nd, 6), 'vd': round((nd - 1) / (nF - nC), 3)}
        if kind == 'sellmeier':  # else only nd/vd (pbrt fits Cauchy to them)
            g['sellmeier'] = [float('%.10g' % v) for v in data]
        glasses[name.upper()] = g
    doc = {'source': 'refractiveindex.info database (CC0 1.0), github.com/%s @ %s' % (REPO, COMMIT),
           'note': 'Sellmeier n^2 = 1 + sum B lambda^2 / (lambda^2 - C), lambda in um, C in um^2; '
                   'nd and vd computed from the source formula at the d, F and C lines '
                   '(glasses with a polynomial formula have only nd and vd).',
           'glasses': dict(sorted(glasses.items()))}
    with open(out, 'w') as f:
        json.dump(doc, f, indent=1)
    print('%d glasses -> %s (%d with Sellmeier); skipped: %s' % (len(glasses), out, sum('sellmeier' in g for g in glasses.values()), ' '.join(skipped) or 'none'))


if __name__ == '__main__':
    main()
