#!/usr/bin/env python3
# Copyright 2026 Jens Mårtensson. Part of Punk Ray (HdPunkRay).
# SPDX-License-Identifier: Apache-2.0
"""Convert a lens prescription to pbrt lens files (GPUPLAN L6.1).

    python3 tools/lens/prescription2pbrt.py lens.csv|lens.zmx -o out.dat
        [--focal-length MM] [--stop ROW] [--flip-signs] [--film-diagonal MM]
        [--plot out.png] [--glass glass.json]

Input, surfaces from the scene side to the film:
  * CSV/TSV (pasted from a patent or a book) with a header row ('#' lines before
    or between rows are comments). Columns (case
    and order free): radius, thickness, then glass (a catalogue name) or nd
    [and vd], then diameter or semi-diameter (sd). Radius "inf"/"flat" is a
    plane; a row whose radius is "stop" (or 0 with no glass) is the aperture
    stop. Optional columns k (conic) and A4 ... A16 (even aspheric terms, mm).
  * Zemax .zmx: SURF blocks with CURV (1/radius), DISZ, GLAS, DIAM
    (semi-diameter), CONI, EVENASPH PARM 2-8 (A4 ... A16), STOP.

Output: out.dat, the classic 4-column file (radius thickness nd aperture, mm),
which upstream pbrt reads; and, when dispersion or aspheric data exist,
out.ext.dat in the extended format ("# punkray-lens 2": vd=, sellmeier=, k=,
a=). Glasses are looked up in tools/lens/glass.json (Sellmeier when known,
else nd/vd); unknown names fall back to the table's nd/vd with a warning.

Checks printed: paraxial effective focal length, back focal distance, f-number
at full aperture, and the image circle (real chief rays) against
--film-diagonal. --plot draws the lens cross-section with a few rays.
"""
import argparse, csv, io, json, math, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))


class Surface:
    def __init__(self):
        self.radius = 0.0      # mm, 0 = plane (the stop is flagged separately)
        self.thickness = 0.0   # to the next surface, mm
        self.glass = None      # catalogue name of the medium after the surface
        self.nd = 1.0
        self.vd = 0.0
        self.sellmeier = None
        self.semi = 0.0        # clear semi-diameter, mm
        self.stop = False
        self.k = 0.0
        self.a = [0.0] * 7     # A4 ... A16

    @property
    def aspheric(self):
        return self.k != 0 or any(self.a)


def warn(msg):
    print('warning: ' + msg, file=sys.stderr)


def num(s):
    s = s.strip().lower()
    if s in ('inf', 'infinity', 'flat', 'plano', ''):
        return math.inf
    return float(s)


def load_glass(path):
    with open(path) as f:
        return json.load(f)['glasses']


def apply_glass(s, catalogue):
    if not s.glass or s.glass.upper() in ('AIR', ''):
        s.glass, s.nd, s.vd, s.sellmeier = None, 1.0, 0.0, None
        return
    g = catalogue.get(s.glass.upper())
    if g:
        s.nd, s.vd, s.sellmeier = g['nd'], g['vd'], g.get('sellmeier')
    elif s.nd > 1:
        warn('glass %s not in the catalogue: using nd %.5f vd %.2f from the table'
             % (s.glass, s.nd, s.vd))
    else:
        sys.exit('glass %s: not in the catalogue and no nd given' % s.glass)


def read_csv(path, catalogue):
    text = open(path, encoding='utf-8-sig').read()
    # '#' lines are comments (provenance notes above the header).
    text = '\n'.join(l for l in text.splitlines() if not l.lstrip().startswith('#'))
    dialect = csv.Sniffer().sniff(text.splitlines()[0], delimiters=',\t;')
    rows = list(csv.reader(io.StringIO(text), dialect))
    head = [h.strip().lower() for h in rows[0]]

    def col(*names):
        for n in names:
            if n in head:
                return head.index(n)
        return None
    ci = dict(r=col('radius', 'r', 'roc'), t=col('thickness', 't', 'd', 'distance'),
              g=col('glass', 'material'), nd=col('nd', 'n', 'index'), vd=col('vd', 'abbe', 'v'),
              dia=col('diameter', 'aperture', 'dia'), sd=col('semi-diameter', 'semidiameter', 'sd'),
              k=col('k', 'conic'))
    if ci['r'] is None or ci['t'] is None or (ci['dia'] is None and ci['sd'] is None):
        sys.exit('%s: need radius, thickness and diameter or semi-diameter columns' % path)
    acol = {int(h[1:]): i for i, h in enumerate(head) if re.fullmatch(r'a(4|6|8|10|12|14|16)', h)}
    surfaces = []
    for row in rows[1:]:
        if not any(c.strip() for c in row):
            continue
        s = Surface()
        r = row[ci['r']].strip().lower()
        s.stop = r in ('stop', 'sto', 'aperture')
        s.radius = 0.0 if s.stop else num(r)
        if s.radius == math.inf:
            s.radius = 0.0
        s.thickness = num(row[ci['t']])
        if ci['dia'] is not None and row[ci['dia']].strip():
            s.semi = num(row[ci['dia']]) / 2
        elif ci['sd'] is not None:
            s.semi = num(row[ci['sd']])
        if ci['g'] is not None and row[ci['g']].strip():
            s.glass = row[ci['g']].strip()
        if ci['nd'] is not None and row[ci['nd']].strip():
            s.nd = float(row[ci['nd']])
        if ci['vd'] is not None and row[ci['vd']].strip():
            s.vd = float(row[ci['vd']])
        if ci['k'] is not None and row[ci['k']].strip():
            s.k = float(row[ci['k']])
        for p, i in acol.items():
            if row[i].strip():
                s.a[(p - 4) // 2] = float(row[i])
        if s.radius == 0 and not s.stop and s.nd <= 1 and not s.glass and r == '0':
            s.stop = True
        if s.glass:
            apply_glass(s, catalogue)
        surfaces.append(s)
    return surfaces


def read_zmx(path, catalogue):
    raw = open(path, 'rb').read()
    text = raw.decode('utf-16') if raw[:2] in (b'\xff\xfe', b'\xfe\xff') else raw.decode('latin-1')
    blocks, cur = [], None
    for line in text.splitlines():
        t = line.split()
        if not t:
            continue
        if t[0] == 'SURF':
            cur = {'type': 'STANDARD', 'parm': {}}
            blocks.append(cur)
        elif t[0] == 'UNIT' and t[1:2] != ['MM']:
            warn('lens units %s: values are taken as mm' % ' '.join(t[1:2]))
        elif cur is not None:
            if t[0] == 'TYPE':
                cur['type'] = t[1]
            elif t[0] == 'CURV':
                cur['curv'] = float(t[1])
            elif t[0] == 'DISZ':
                cur['disz'] = num(t[1])
            elif t[0] == 'GLAS':
                cur['glass'] = t[1]
                if len(t) >= 6:  # GLAS name flags ? nd vd ...
                    try:
                        cur['nd'], cur['vd'] = float(t[4]), float(t[5])
                    except ValueError:
                        pass
            elif t[0] == 'DIAM':
                cur['semi'] = float(t[1])
            elif t[0] == 'CONI':
                cur['k'] = float(t[1])
            elif t[0] == 'PARM':
                cur['parm'][int(t[1])] = float(t[2])
            elif t[0] == 'STOP':
                cur['stop'] = True
    surfaces = []
    for b in blocks[1:-1]:  # drop the object and image surfaces
        s = Surface()
        c = b.get('curv', 0.0)
        s.radius = 1 / c if c else 0.0
        s.thickness = b.get('disz', 0.0)
        s.semi = b.get('semi', 0.0)
        s.stop = b.get('stop', False)
        s.k = b.get('k', 0.0)
        if b['type'] == 'EVENASPH':
            if b['parm'].get(1):
                warn('EVENASPH r^2 term (PARM 1) is not supported; ignored')
            for p in range(2, 9):
                s.a[p - 2] = b['parm'].get(p, 0.0)
        elif b['type'] not in ('STANDARD',):
            warn('surface type %s treated as STANDARD' % b['type'])
        if 'glass' in b and b['glass'].upper() != 'MIRROR':
            s.glass = b['glass']
            s.nd, s.vd = b.get('nd', 1.0), b.get('vd', 0.0)
            apply_glass(s, catalogue)
        surfaces.append(s)
    if surfaces and math.isinf(surfaces[-1].thickness):
        surfaces[-1].thickness = 0.0
    return surfaces


# --- optics ------------------------------------------------------------------

def paraxial(surfaces):
    """EFL and BFL (mm) by a y-nu trace of a ray parallel to the axis."""
    y, nu, n = 1.0, 0.0, 1.0
    for i, s in enumerate(surfaces):
        n2 = 1.0 if s.stop else s.nd
        c = 1 / s.radius if s.radius else 0.0
        nu = nu - y * c * (n2 - n)
        n = n2
        if i < len(surfaces) - 1:
            y = y + s.thickness * nu / n
    if nu == 0:
        return math.inf, math.inf
    efl = -1.0 / nu
    bfl = -y / nu
    return efl, bfl


def entrance_pupil_semi(surfaces):
    """Semi-diameter of the entrance pupil: the axial parallel ray scaled so
    that it fills the stop (paraxial)."""
    y, nu, n = 1.0, 0.0, 1.0
    for i, s in enumerate(surfaces):
        if s.stop:
            return s.semi / abs(y) if y else 0.0
        c = 1 / s.radius if s.radius else 0.0
        nu = nu - y * c * (s.nd - n)
        n = s.nd
        y = y + s.thickness * nu / n
    return None


def sag(s, r2):
    if not s.radius:
        return 0.0, 0.0
    c, k = 1 / s.radius, s.k
    q2 = 1 - (1 + k) * c * c * r2
    if q2 < 0:
        return None, None
    q = math.sqrt(q2)
    z = c * r2 / (1 + q)
    dz = c / (1 + q) + c * r2 * (1 + k) * c * c / (2 * max(q, 1e-12) * (1 + q) ** 2)
    sp = r2
    for j, a in enumerate(s.a):
        z += a * sp * r2
        dz += a * (j + 2) * sp
        sp *= r2
    return z, dz


def trace(surfaces, o, d, film_z, clip=True):
    """Real ray (2D, x/z) from the scene side; returns points and image x or None."""
    pts = [o]
    zv, n = 0.0, 1.0
    x, z = o
    dx, dz = d
    for s in surfaces:
        # intersect: z(t) - zv = sag(x(t)^2), Newton from the vertex plane
        t = (zv - z) / dz
        for _ in range(50):
            xh = x + t * dx
            sz, dzds = sag(s, xh * xh)
            if sz is None:
                return pts, None
            g = z + t * dz - zv - sz
            dg = dz - dzds * 2 * xh * dx
            if dg == 0:
                return pts, None
            step = g / dg
            t -= step
            if abs(step) < 1e-12:
                break
        x, z = x + t * dx, z + t * dz
        pts.append((x, z))
        if clip and s.semi and abs(x) > s.semi * 1.0001:
            return pts, None
        n2 = 1.0 if s.stop else s.nd
        if not s.stop:
            _, dzds = sag(s, x * x)
            if dzds is None:  # outside the conic's domain
                return pts, None
            nx, nz = -2 * x * dzds, 1.0
            ln = math.hypot(nx, nz)
            nx, nz = nx / ln, nz / ln
            cosi = -(dx * nx + dz * nz)
            if cosi < 0:
                nx, nz, cosi = -nx, -nz, -cosi
            r = n / n2
            k = 1 - r * r * (1 - cosi * cosi)
            if k < 0:
                return pts, None
            dx, dz = r * dx + (r * cosi - math.sqrt(k)) * nx, r * dz + (r * cosi - math.sqrt(k)) * nz
        n = n2
        zv += s.thickness
    t = (film_z - z) / dz
    pts.append((x + t * dx, film_z))
    return pts, x + t * dx


def stop_z(surfaces):
    z = 0.0
    for s in surfaces:
        if s.stop:
            return z
        z += s.thickness
    return None


def chief_ray(surfaces, theta, film_z):
    """Real chief ray at field angle theta: aimed (by bisection on the entry
    height) through the centre of the stop."""
    zs = stop_z(surfaces)
    front = -10.0
    def x_at_stop(h):
        o = (h, front)
        d = (math.sin(theta), math.cos(theta))
        pts, _ = trace(surfaces, o, d, film_z, clip=False)  # aim ignoring apertures
        for (px, pz) in pts[1:]:
            if abs(pz - zs) < 1e-9:
                return px
        return None
    # bracket: scan entry heights over the front element's reach
    reach = 3 * max(s.semi for s in surfaces) + abs(front) * math.tan(abs(theta)) + 1
    samples = []
    for i in range(201):
        h = -reach + 2 * reach * i / 200
        xs = x_at_stop(h)
        if xs is not None:
            samples.append((h, xs))
    bracket = None
    for (h0, x0), (h1, x1) in zip(samples, samples[1:]):
        if x0 == 0:
            bracket = (h0, h0)
            break
        if x0 * x1 < 0:
            bracket = (h0, h1)
            break
    if not bracket:
        return None
    lo, hi = bracket
    xh = x_at_stop(hi)
    for _ in range(80):
        if lo == hi:
            break
        mid = (lo + hi) / 2
        xm = x_at_stop(mid)
        if xm is None:
            return None
        if (xm > 0) == (xh > 0):
            hi, xh = mid, xm
        else:
            lo = mid
    return trace(surfaces, (lo, front), (math.sin(theta), math.cos(theta)), film_z)


def image_circle(surfaces, film_z):
    best = 0.0
    for deg in [i * 0.5 for i in range(1, 181)]:
        r = chief_ray(surfaces, math.radians(deg), film_z)
        if not r or r[1] is None:
            break
        best = max(best, abs(r[1]))
    return 2 * best


# --- output ------------------------------------------------------------------

def write(surfaces, path, extended):
    lines = []
    if extended:
        lines.append('# punkray-lens 2')
    lines.append('# written by hdPunkRay tools/lens/prescription2pbrt.py')
    lines.append('#  radius  thickness  nd  aperture' + ('  [vd= sellmeier= k= a=]' if extended else ''))
    for s in surfaces:
        if s.stop:
            row = '0\t%.6g\t0\t%.6g' % (s.thickness, 2 * s.semi)
        else:
            # pbrt reads radius 0 as the stop: a flat surface is a 1 km sphere
            # (1 um of sag over a 30 mm aperture).
            radius = s.radius if s.radius else 1e6
            row = '%.6g\t%.6g\t%.6g\t%.6g' % (radius, s.thickness, s.nd, 2 * s.semi)
            if extended and s.nd > 1:
                if s.sellmeier:
                    row += '\tsellmeier=' + ','.join('%.10g' % v for v in s.sellmeier)
                elif s.vd > 0:
                    row += '\tvd=%.6g' % s.vd
            if extended and s.aspheric:
                if s.k:
                    row += '\tk=%.10g' % s.k
                last = max([j for j, a in enumerate(s.a) if a] + [-1])
                if last >= 0:
                    row += '\ta=' + ','.join('%.10g' % a for a in s.a[:last + 1])
        lines.append(row)
    with open(path, 'w') as f:
        f.write('\n'.join(lines) + '\n')


def plot(surfaces, film_z, path, semi_max):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(10, 4))
    z = 0.0
    for s in surfaces:
        h = s.semi or semi_max
        ys = [h * (i / 40.0) for i in range(-40, 41)]
        if s.stop:
            ax.plot([z, z], [h, h * 1.4], 'k', lw=2)
            ax.plot([z, z], [-h, -h * 1.4], 'k', lw=2)
        else:
            zs = [z + (sag(s, y * y)[0] or 0) for y in ys]
            ax.plot(zs, ys, 'b' if s.nd > 1 else 'c')
        z += s.thickness
    ax.axvline(film_z, color='k', ls=':')
    ep = entrance_pupil_semi(surfaces) or 5
    for theta, col in ((0.0, 'r'), (math.radians(10), 'g')):
        for f in (-0.9, 0.0, 0.9):
            o = (f * ep - 10 * math.tan(theta), -10.0)
            pts, _ = trace(surfaces, o, (math.sin(theta), math.cos(theta)), film_z)
            ax.plot([p[1] for p in pts], [p[0] for p in pts], col, lw=0.6)
    ax.set_aspect('equal')
    ax.set_xlabel('z (mm, scene -> film)')
    fig.tight_layout()
    fig.savefig(path, dpi=120)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('input')
    ap.add_argument('-o', '--output', required=True, help='out.dat (4-column)')
    ap.add_argument('--focal-length', type=float, help='scale to this EFL (mm)')
    ap.add_argument('--stop', type=int, help='row (0-based) of the aperture stop')
    ap.add_argument('--flip-signs', action='store_true', help='negate all radii and aspheric terms')
    ap.add_argument('--film-diagonal', type=float, default=43.27, help='mm (default 43.27)')
    ap.add_argument('--plot', help='cross-section PNG')
    ap.add_argument('--glass', default=os.path.join(HERE, 'glass.json'))
    args = ap.parse_args()

    catalogue = load_glass(args.glass)
    surfaces = (read_zmx if args.input.lower().endswith('.zmx') else read_csv)(args.input, catalogue)
    if not surfaces:
        sys.exit('no surfaces read')
    if args.stop is not None:
        for i, s in enumerate(surfaces):
            s.stop = i == args.stop
        surfaces[args.stop].radius = 0.0
    if not any(s.stop for s in surfaces):
        warn('no aperture stop marked (use --stop ROW); pbrt needs one')
    if args.flip_signs:
        for s in surfaces:
            s.radius, s.k, s.a = -s.radius, s.k, [-a for a in s.a]
    efl, bfl = paraxial(surfaces)
    if args.focal_length:
        f = args.focal_length / efl
        for s in surfaces:
            s.radius *= f
            s.thickness *= f
            s.semi *= f
            s.a = [a * f ** (1 - (4 + 2 * j)) for j, a in enumerate(s.a)]
        efl, bfl = paraxial(surfaces)
    # Lens-to-film distance: the last thickness, else the paraxial back focus.
    if not surfaces[-1].thickness or surfaces[-1].thickness <= 0:
        surfaces[-1].thickness = bfl
    film_z = sum(s.thickness for s in surfaces)

    base = args.output
    write(surfaces, base, extended=False)
    extended = any((s.nd > 1 and (s.sellmeier or s.vd > 0)) or s.aspheric for s in surfaces)
    if any(s.aspheric for s in surfaces):
        warn('%s (4-column) has no aspheric terms: use the extended file' % base)
    if extended:
        write(surfaces, re.sub(r'\.dat$', '', base) + '.ext.dat', extended=True)

    ep = entrance_pupil_semi(surfaces)
    print('effective focal length %.3f mm, back focal distance %.3f mm' % (efl, bfl))
    if ep:
        print('entrance pupil diameter %.3f mm: f/%.2f at full aperture' % (2 * ep, efl / (2 * ep)))
    circle = image_circle(surfaces, film_z)
    print('image circle (real chief rays to the film) %.2f mm vs film diagonal %.2f mm%s'
          % (circle, args.film_diagonal,
             '' if circle >= args.film_diagonal else '  <- corners vignette'))
    print('wrote %s%s' % (base, (' and ' + re.sub(r'\.dat$', '', base) + '.ext.dat') if extended else ''))
    if args.plot:
        plot(surfaces, film_z, args.plot, max(s.semi for s in surfaces))
        print('wrote', args.plot)


if __name__ == '__main__':
    main()
