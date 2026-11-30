#!/usr/bin/env python3
"""Synthetic renders of the spectral rig's calibration dodecahedron (GPUPLAN L9.3),
test data for ~/dev/spectral_rig host/specrig/target.py (its plan's T3).

    python3 tests/target/render_target.py OUTDIR [--pbrt build/pbrt/punkray]
        [--layout ~/dev/spectral_rig/cad/target_layout.csv] [--views 4] [--spp 256]
        [--sky-cct 6500 (5000 / 6500: CIE D50 / D65, else a blackbody)] [--sun-cct 5000] [--sun-elevation 35] [--sun-azimuth 40]
        [--sun-share 0.6] [--exposure 1.0] [--sensor canon_eos_5d_mkii]

Writes OUTDIR/view_NN.pfm (camera-native raw RGB of the sensor, pbrt's built-in
curves) and OUTDIR/truth.json: per view the camera pose (position, look-at, up,
vertical field of view, image size), the exposure scale, the lighting (sky and sun
spectra by CCT, the sun direction and their shares of the horizontal illuminance,
the order-2 SH coefficients of the luminance-normalized radiance, and each face's
irradiance relative to the top face), and per chip its id, face, slot, centre and
normal in world coordinates (metres).

Geometry follows cad/target.py: a regular dodecahedron of 70 mm edge, mount face
down, chips 18 mm square at 35 mm from the face centre towards each vertex, faces
ordered and oriented by its face_frames() (copied below; target.py itself needs
build123d). Chips: greys spectrally flat at their design values (G18 = 0.18,
G50, G80, W 0.95, K 0.04), colours as RGB approximations of the designed pigments
until the rig measures them (then pass measured spectra through L9.2's
pbrt:reflectanceSpectrum). No ArUco stickers yet: T3 gets the pose from truth.json.
"""
import argparse, csv, json, math, os, subprocess, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'filmsim'))
import filmsim as F  # daylight / blackbody spectra, CIE tables

EDGE = 70.0
CHIP = 18.0
PHI = (1 + math.sqrt(5)) / 2
R_FACE = EDGE / (2 * math.sin(math.radians(36)))
RHO = EDGE / 2 * math.sqrt((25 + 11 * math.sqrt(5)) / 10)

FLAT = {'G18': 0.18, 'G50': 0.50, 'G80': 0.80, 'W': 0.95, 'K': 0.04}
RGB = {'R': (0.55, 0.05, 0.05), 'Gn': (0.05, 0.30, 0.15), 'Bl': (0.06, 0.08, 0.40),
       'C': (0.05, 0.30, 0.50), 'M': (0.50, 0.07, 0.30), 'Y': (0.75, 0.60, 0.05),
       'O': (0.75, 0.30, 0.05), 'V': (0.20, 0.08, 0.40), 'SkL': (0.55, 0.40, 0.33),
       'SkD': (0.25, 0.15, 0.10), 'Fo': (0.10, 0.25, 0.08), 'Sky': (0.30, 0.45, 0.65)}


def face_frames():
    """cad/target.py face_frames(): [(normal, x_dir, y_dir)], mount face = -Z."""
    ico = []
    for a, b in ((1, PHI), (1, -PHI), (-1, PHI), (-1, -PHI)):
        ico += [(0, b, a), (a, 0, b), (b, a, 0)]
    N = np.array(ico, float)
    N /= np.linalg.norm(N, axis=1, keepdims=True)
    top = np.array([0, PHI, 1]); top /= np.linalg.norm(top)
    z = np.array([0, 0, 1.0])
    v = np.cross(top, z); s = np.linalg.norm(v); c = top @ z
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    Rm = np.eye(3) + vx + vx @ vx * ((1 - c) / s ** 2)
    N = (Rm @ N.T).T
    V = []
    for x in (-1, 1):
        for y in (-1, 1):
            for zz in (-1, 1):
                V.append((x, y, zz))
    for a in (-1, 1):
        for b in (-1, 1):
            V += [(0, a / PHI, b * PHI), (a / PHI, b * PHI, 0), (b * PHI, 0, a / PHI)]
    V = (Rm @ np.array(V, float).T).T
    frames = []
    for n in N:
        d = V @ n
        face_v = V[d > d.max() - 1e-6]
        key = face_v[:, 2] if abs(n[2]) < 0.99 else face_v[:, 0]
        v0 = face_v[np.argmax(key)]
        cen = face_v.mean(axis=0)
        y = v0 - cen; y -= (y @ n) * n; y /= np.linalg.norm(y)
        x = np.cross(y, n)
        frames.append((n, x, y))
    frames.sort(key=lambda f: (-round(f[0][2], 3), np.arctan2(f[0][1], f[0][0])))
    return frames


def quad(c, u, w, h):
    p = [c - h * u - h * w, c + h * u - h * w, c - h * u + h * w, c + h * u + h * w]
    return ' '.join('%.6f %.6f %.6f' % tuple(q) for q in p)


def sh_basis(d):
    x, y, z = d
    return np.array([0.282095, 0.488603 * y, 0.488603 * z, 0.488603 * x, 1.092548 * x * y,
                     1.092548 * y * z, 0.315392 * (3 * z * z - 1), 1.092548 * x * z,
                     0.546274 * (x * x - y * y)])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('outdir')
    ap.add_argument('--pbrt', default=os.path.join(HERE, '..', '..', '..', 'build', 'pbrt', 'punkray'))
    ap.add_argument('--layout', default=os.path.expanduser('~/dev/spectral_rig/cad/target_layout.csv'))
    ap.add_argument('--views', type=int, default=4)
    ap.add_argument('--spp', type=int, default=256)
    ap.add_argument('--sky-cct', type=float, default=6500)
    ap.add_argument('--sun-cct', type=float, default=5000)
    ap.add_argument('--sun-elevation', type=float, default=35)
    ap.add_argument('--sun-azimuth', type=float, default=40)
    ap.add_argument('--sun-share', type=float, default=0.6, help='sun share of horizontal illuminance')
    ap.add_argument('--exposure', type=float, default=1.0)
    ap.add_argument('--sensor', default='canon_eos_5d_mkii')
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)

    frames = face_frames()
    rows = [r for r in csv.reader(l for l in open(a.layout) if not l.startswith('#'))][1:]
    chips = []
    geo = []
    mm = 0.001
    centre = np.array([0, 0, RHO * mm])  # mount face on the ground plane z = 0
    for f, (n, x, y) in enumerate(frames):
        c = centre + n * RHO * mm
        verts = [c + R_FACE * mm * (-math.sin(math.radians(72 * k)) * x + math.cos(math.radians(72 * k)) * y)
                 for k in range(5)]
        P = ' '.join('%.6f %.6f %.6f' % tuple(v) for v in [c] + verts)
        idx = ' '.join('0 %d %d' % (k + 1, (k + 1) % 5 + 1) for k in range(5))
        geo.append('AttributeBegin Material "diffuse" "rgb reflectance" [0.08 0.08 0.08]\n'
                   ' Shape "trianglemesh" "point3 P" [%s] "integer indices" [%s] AttributeEnd' % (P, idx))
    for r in rows:
        f, slot, xm, ym, cid = int(r[0]), int(r[1]), float(r[2]), float(r[3]), r[4]
        n, x, y = frames[f]
        c = centre + n * (RHO + 0.5) * mm + xm * mm * x + ym * mm * y
        radial = (xm * x + ym * y); radial /= np.linalg.norm(radial)
        w = np.cross(n, radial)
        if cid in FLAT:
            matl = '"spectrum reflectance" [300 %g 900 %g]' % (FLAT[cid], FLAT[cid])
        else:
            matl = '"rgb reflectance" [%g %g %g]' % RGB.get(cid, (0.5, 0.5, 0.5))
        geo.append('AttributeBegin Material "diffuse" %s\n Shape "bilinearmesh" "point3 P" [%s] AttributeEnd'
                   % (matl, quad(c, radial, w, CHIP / 2 * mm)))
        chips.append({'chip': cid, 'face': f, 'slot': slot, 'centre_m': c.round(6).tolist(),
                      'normal': n.round(6).tolist()})

    # Lighting: CIE daylight sky (uniform radiance) + a sun (distant light), with
    # the sun's share of the horizontal illuminance; pbrt lights are 1 nit / 1 lux
    # per unit before "scale".
    el, az = math.radians(a.sun_elevation), math.radians(a.sun_azimuth)
    sun_dir = np.array([math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)])
    E_sky = math.pi  # uniform 1-nit upper hemisphere on a horizontal plane (lux)
    sky_L = 1.0
    sun_E = a.sun_share / (1 - a.sun_share) * E_sky / math.sin(el)  # normal illuminance
    named = {5000: 'stdillum-D50', 6500: 'stdillum-D65'}
    sky_named = named.get(int(round(a.sky_cct)))
    sky_type = 'daylight' if sky_named else 'blackbody'
    lights = [('LightSource "infinite" "spectrum L" "%s" "float scale" %g' % (sky_named, sky_L)) if sky_named else
              ('LightSource "infinite" "blackbody L" [%g] "float scale" %g' % (a.sky_cct, sky_L)),
              'LightSource "distant" "point3 from" [%g %g %g] "point3 to" [0 0 0] "blackbody L" [%g] '
              '"float illuminance" %g' % (*sun_dir, a.sun_cct, sun_E)]
    ground = ('AttributeBegin Material "diffuse" "rgb reflectance" [0 0 0]\n'
              ' Shape "bilinearmesh" "point3 P" [-50 -50 0 50 -50 0 -50 50 0 50 50 0] AttributeEnd')

    # Ground truth: order-2 SH of the luminance radiance (upper hemisphere sky +
    # sun delta), and each face's irradiance relative to the top face.
    sh = np.zeros(9)
    rng = np.random.default_rng(0)
    d = rng.normal(size=(200000, 3)); d /= np.linalg.norm(d, axis=1, keepdims=True)
    up = d[:, 2] > 0
    sh += (np.array([sh_basis(v) for v in d[up][:40000]]).mean(0) * (4 * math.pi) * up.mean()) * sky_L
    sh += sh_basis(sun_dir) * sun_E
    def irr(n):
        dd = d[:40000]
        cos = np.clip(dd @ n, 0, None) * (dd[:, 2] > 0)
        return cos.mean() * 4 * math.pi * sky_L + max(0.0, n @ sun_dir) * sun_E
    face_E = [irr(fr[0]) for fr in frames]

    truth = {'units': 'metres; radiance in nits (luminance)', 'sensor': a.sensor,
             'exposure_scale': a.exposure,
             'lighting': {'sky': {'type': sky_type, 'cct': a.sky_cct,
                                  'pbrt_spectrum': sky_named or 'blackbody',
                                  'radiance_nits': sky_L},
                          'sun': {'type': 'blackbody', 'cct': a.sun_cct, 'direction': sun_dir.round(6).tolist(),
                                  'illuminance_lux': sun_E},
                          'sun_share_horizontal': a.sun_share,
                          'sh_order2_luminance': sh.round(6).tolist(),
                          'face_irradiance_relative_to_top': [round(e / face_E[0], 6) for e in face_E]},
             'chips': chips, 'views': []}
    for v in range(a.views):
        ang = math.radians(25 + 360.0 * v / a.views)
        eye = np.array([0.9 * math.cos(ang), 0.9 * math.sin(ang), 0.35])
        look = centre
        fov = 12.0
        name = 'view_%02d' % v
        scene = ['Film "rgb" "string filename" "%s.pfm" "integer xresolution" 1200 "integer yresolution" 800 '
                 '"string sensor" "%s" "bool punkrayrawsensor" true "float iso" %g'
                 % (name, a.sensor, 100 * a.exposure),
                 'Sampler "zsobol" "integer pixelsamples" %d' % a.spp,
                 'Integrator "volpath" "integer maxdepth" 3',
                 'Scale -1 1 1',
                 'LookAt %g %g %g  %g %g %g  0 0 1' % (*eye, *look),
                 'Camera "perspective" "float fov" %g' % fov, 'WorldBegin'] + lights + [ground] + geo
        path = os.path.join(a.outdir, name + '.pbrt')
        open(path, 'w').write('\n'.join(scene) + '\n')
        subprocess.run([a.pbrt, '--quiet', os.path.basename(path)], cwd=a.outdir, check=True)
        truth['views'].append({'image': name + '.pfm', 'eye_m': eye.round(6).tolist(),
                               'look_at_m': look.round(6).tolist(), 'up': [0, 0, 1],
                               'vertical_fov_deg_of_shorter_side': fov, 'resolution': [1200, 800],
                               'note': 'pbrt LookAt with Scale -1 1 1 (right-handed image x)'})
    json.dump(truth, open(os.path.join(a.outdir, 'truth.json'), 'w'), indent=1)
    print('wrote %d views and truth.json to %s' % (a.views, a.outdir))


if __name__ == '__main__':
    main()
