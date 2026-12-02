#!/usr/bin/env python3
# Compare pbrt backends on a set of scenes (volpath vs wavefront, CPU vs GPU).
#
#   python3 tests/gpu/compare_backends.py SCENES.txt OUTDIR [--ref volpath] [--test wavefront]
#       [--pbrt PATH] [--pbrt-test PATH] [--spp N] [--filter REGEX] [--force]
#
# SCENES.txt: "name path [spp=N] [aovs=stat]" per line (collect_scenes.sh);
# spp=N overrides --spp for that scene (scenes whose fireflies need more
# samples); aovs=stat checks only the --aovs coverage mean: the first hit is
# random there (camera rays through participating media or straight through
# thin walls, decided from different random streams; wavefront's medium RNG
# is a ray hash, not the stratified sampler, so its coverage is ~2x noisier). Backends: volpath
# (pbrt), wavefront (pbrt --wavefront), gpu (pbrt --gpu; --pbrt-test names the
# GPU binary). Each scene is rendered with the reference backend at seeds 0 and
# 1 (their RMSE is the noise floor) and with the test backend at seed 2.
# Pass, per channel: RMSE(test, ref seed 0) <= 1.25 x noise floor, and the
# image means within 0.5% (relative; absolute 1e-4 for near-black images).
# Images are cached in OUTDIR/<backend>/<name>.s<seed>.pfm (--force
# re-renders); failures get OUTDIR/diff/<name>.pfm (|test - ref|). Writes
# OUTDIR/results.txt and prints the table.
# Fireflies (rare, very bright samples, e.g. a small sun seen in a mirror) make
# RMSE and means depend on how many land in each image: values above --clamp (10) x
# the reference's 99.9th percentile (per channel) are clamped in all three
# images before the statistics (--clamp 0 turns this off).
# --aovs: also compare the first-hit channels pbrt writes with PUNKRAY_DUMP_AOVS
# (<image>.za.pfm: depth, coverage; <image>.ids.pfm: primId, instanceId) for
# scenes whose film records them. The test backend is rendered at seed 0 too,
# so camera samples match: ids must be equal and depth within 1e-4 relative
# where both have a hit; coverage passes like a color channel (noise floor).
# --guides (with --aovs): render each scene from a copy next to it
# (<scene>.guides.pbrt) whose rgb film has "bool punkraydenoiseaux" true, and
# compare the denoiser guides (<image>.albedo.pfm, .normal.pfm, GPUPLAN L3) at
# seed 0: equal within 1e-3 except --aov-tol of the pixels, or RMSE within 1.25x
# the reference's seed-to-seed floor (aovs=stat scenes: reported, not checked). The color comparison is unaffected.
import argparse, os, re, subprocess, sys, time
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument('scenes')
ap.add_argument('outdir')
ap.add_argument('--ref', default='volpath')
ap.add_argument('--test', default='wavefront')
ap.add_argument('--pbrt', default='punkray')
ap.add_argument('--pbrt-test', default=None)
ap.add_argument('--spp', type=int, default=64)
ap.add_argument('--filter', default=None)
ap.add_argument('--force', action='store_true')
ap.add_argument('--timeout', type=int, default=1800)
ap.add_argument('--clamp', type=float, default=10.0)
ap.add_argument('--aovs', action='store_true')
ap.add_argument('--guides', action='store_true')
# Fraction of hit pixels whose first-hit id/depth may differ (and the hit
# count change): 0 between CPU integrators; GPU camera rays differ from the
# CPU's by ulps, so silhouette pixels can hit a neighbour (use 0.002).
ap.add_argument('--aov-tol', type=float, default=0.0)
# Relative first-hit depth tolerance: 1e-4 between CPU integrators; CPU vs
# GPU 1e-3 (ulp-different rays through the iterative curve intersector).
ap.add_argument('--depth-tol', type=float, default=1e-4)
args = ap.parse_args()
# pbrt runs in each scene's directory (relative asset paths): make our paths absolute.
args.outdir = os.path.abspath(args.outdir)
for k in ('pbrt', 'pbrt_test'):
    v = getattr(args, k)
    if v and os.sep in v:
        setattr(args, k, os.path.abspath(v))

# hybrid: GPU kernels with CPU ray tracing (GPUPLAN H2, punkray-hip --gpu-hybrid).
FLAGS = {'volpath': [], 'wavefront': ['--wavefront'], 'gpu': ['--gpu'],
         'hybrid': ['--gpu-hybrid']}


def read_pfm(path):
    with open(path, 'rb') as f:
        kind = f.readline().strip()
        w, h = map(int, f.readline().split())
        scale = float(f.readline())
        c = 3 if kind == b'PF' else 1
        a = np.frombuffer(f.read(), dtype='<f4' if scale < 0 else '>f4').reshape(h, w, c)
    return a[::-1].astype(np.float64)


def write_pfm(path, a):
    a = np.ascontiguousarray(a[::-1].astype('<f4'))
    with open(path, 'wb') as f:
        f.write(b'PF\n%d %d\n-1.0\n' % (a.shape[1], a.shape[0]))
        f.write(a.tobytes())


def render(backend, name, scene, seed, spp):
    out = os.path.join(args.outdir, backend, '%s.s%d.pfm' % (name, seed))
    if os.path.exists(out) and not args.force:
        return out, 0.0
    os.makedirs(os.path.dirname(out), exist_ok=True)
    exe = args.pbrt_test if (backend == args.test and args.pbrt_test) else args.pbrt
    cmd = [exe, '--quiet', '--spp', str(spp), '--seed', str(seed), '--outfile', out] + \
        FLAGS[backend] + [scene]
    t = time.time()
    env = dict(os.environ)
    if args.aovs:
        env['PUNKRAY_DUMP_AOVS'] = '1'
    r = subprocess.run(cmd, cwd=os.path.dirname(scene), capture_output=True, text=True,
                       timeout=args.timeout, env=env)
    dt = time.time() - t
    if r.returncode != 0 or not os.path.exists(out):
        with open(out + '.log', 'w') as f:
            f.write(' '.join(cmd) + '\n' + r.stdout + r.stderr)
        return None, dt
    return out, dt


scenes = []
for line in open(args.scenes):
    parts = line.split()
    if len(parts) >= 2 and (not args.filter or re.search(args.filter, parts[0])):
        spp = args.spp
        aovstat = False
        for opt in parts[2:]:
            if opt.startswith('spp='):
                spp = int(opt[4:])
            elif opt == 'aovs=stat':
                aovstat = True
        scenes.append((parts[0], parts[1], spp, aovstat))

os.makedirs(args.outdir, exist_ok=True)
rows = []
def with_guides(scene):
    out = scene[:-len('.pbrt')] + '.guides.pbrt' if scene.endswith('.pbrt') else scene + '.guides'
    src = open(scene).read()
    new, n = re.subn(r'^(Film\s+"rgb")', r'\1 "bool punkraydenoiseaux" true', src, count=1,
                     flags=re.M)
    if n == 0:
        return scene
    if not os.path.exists(out) or open(out).read() != new:
        with open(out, 'w') as f:
            f.write(new)
    return out


if args.guides:
    scenes = [(n, with_guides(s), spp, st) for n, s, spp, st in scenes]

for name, scene, spp, aovstat in scenes:
    r0, t0 = render(args.ref, name, scene, 0, spp)
    r1, _ = render(args.ref, name, scene, 1, spp)
    tt, t2 = render(args.test, name, scene, 2, spp)
    if not (r0 and r1 and tt):
        failed = [b for b, p in ((args.ref, r0), (args.ref + ' s1', r1), (args.test, tt)) if not p]
        rows.append((name, 'ERROR', 'render failed: ' + ', '.join(failed)))
        print('%-46s ERROR  render failed: %s' % (name, ', '.join(failed)), flush=True)
        continue
    a, b, t = read_pfm(r0), read_pfm(r1), read_pfm(tt)
    if a.shape != t.shape:
        rows.append((name, 'ERROR', 'size %s vs %s' % (a.shape, t.shape)))
        continue
    nch = a.shape[2]
    if args.clamp > 0:
        for c in range(nch):
            hi = args.clamp * max(np.percentile(a[..., c], 99.9), 1e-6)
            for img in (a, b, t):
                np.minimum(img[..., c], hi, out=img[..., c])
    floor = [np.sqrt(((a[..., c] - b[..., c]) ** 2).mean()) for c in range(nch)]
    rmse = [np.sqrt(((t[..., c] - a[..., c]) ** 2).mean()) for c in range(nch)]
    ma, mt = a.mean(), t.mean()
    mean_ok = abs(mt - ma) <= max(0.005 * abs(ma), 1e-4)
    ratio = [r / f if f > 0 else (0.0 if r == 0 else float('inf')) for r, f in zip(rmse, floor)]
    rmse_ok = all(x <= 1.25 for x in ratio)
    ok = mean_ok and rmse_ok
    if not ok:
        os.makedirs(os.path.join(args.outdir, 'diff'), exist_ok=True)
        write_pfm(os.path.join(args.outdir, 'diff', name + '.pfm'), np.abs(t - a))
    detail = 'mean %s/%s %.4f  rmse/floor %s  (%.1fs vs %.1fs)' % (
        args.test, args.ref, mt / ma if ma else float('nan'),
        ' '.join('%.2f' % x for x in ratio), t2, t0)
    if args.aovs and os.path.exists(r0 + '.za.pfm'):
        t0p, _ = render(args.test, name, scene, 0, spp)
        if t0p and os.path.exists(t0p + '.za.pfm'):
            za0, zb, zt = read_pfm(r0 + '.za.pfm'), read_pfm(r1 + '.za.pfm'), read_pfm(t0p + '.za.pfm')
            i0, it = read_pfm(r0 + '.ids.pfm'), read_pfm(t0p + '.ids.pfm')
            both = np.isfinite(za0[..., 0]) & np.isfinite(zt[..., 0]) & (za0[..., 0] < 1e30) & \
                (zt[..., 0] < 1e30)
            hit_diff = int((np.isfinite(za0[..., 0]) & (za0[..., 0] < 1e30)).sum() -
                           (np.isfinite(zt[..., 0]) & (zt[..., 0] < 1e30)).sum())
            id_bad = int((both & ((i0[..., 0] != it[..., 0]) | (i0[..., 1] != it[..., 1]))).sum())
            with np.errstate(invalid='ignore', divide='ignore'):
                zrel = np.abs(zt[..., 0] - za0[..., 0]) / np.maximum(np.abs(za0[..., 0]), 1e-6)
            z_bad = int((both & (zrel > args.depth_tol)).sum())
            if aovstat:
                z_bad = hit_diff = id_bad = 0
            allow = int(args.aov_tol * max(int(both.sum()), 1))
            af = np.sqrt(((za0[..., 1] - zb[..., 1]) ** 2).mean())
            ae = np.sqrt(((zt[..., 1] - za0[..., 1]) ** 2).mean())
            ma, mt2 = za0[..., 1].mean(), zt[..., 1].mean()
            a_ok = (aovstat or ae <= 1.25 * af or ae < 1e-6) and \
                abs(mt2 - ma) <= max(0.005 * ma, 1e-4)
            aov_ok = id_bad <= allow and z_bad <= allow and abs(hit_diff) <= allow and a_ok
            detail += '  aovs: ids bad %d, depth bad %d, hit pixels %+d, alpha %.4f/%.4f %s' % (
                id_bad, z_bad, hit_diff, mt2, ma, 'ok' if a_ok else 'BAD')
            if args.guides and os.path.exists(r0 + '.albedo.pfm') and \
                    os.path.exists(t0p + '.albedo.pfm'):
                worst = []
                for g in ('albedo', 'normal'):
                    g0, g1, gt = (read_pfm(x + '.' + g + '.pfm') for x in (r0, r1, t0p))
                    # Equal pixels, or (textured albedo: volpath filters the
                    # first hit with the camera ray's differentials, wavefront
                    # with pbrt's approximation) RMSE within the noise floor.
                    gf = np.sqrt(((g1 - g0) ** 2).mean())
                    ge = np.sqrt(((gt - g0) ** 2).mean())
                    bad = int((np.abs(gt - g0).max(axis=2) > 1e-3).sum())
                    floor_ok = ge <= 1.25 * gf or ge < 1e-6
                    if aovstat:
                        # The reported surface is random behind thin walls and
                        # media (as depth and ids, not checked); reported only.
                        # Open item: soapbubble/thin_walled guide means differ by
                        # 2-5% between volpath and wavefront.
                        g_ok = True
                    else:
                        g_ok = bad <= int(args.aov_tol * g0.shape[0] * g0.shape[1]) or floor_ok
                    worst.append('%s bad %d rmse/floor %.2f' % (g, bad, ge / gf if gf > 0 else 0.0))
                    aov_ok = aov_ok and g_ok
                detail += ', guides: ' + ', '.join(worst)
            if not aov_ok:
                ok = False
                rows.append((name, 'FAIL', detail))
                print('%-46s FAIL  %s' % (name, detail), flush=True)
                continue
    rows.append((name, 'pass' if ok else 'FAIL', detail))
    print('%-46s %-5s %s' % (name, 'pass' if ok else 'FAIL', detail), flush=True)

n_pass = sum(r[1] == 'pass' for r in rows)
summary = '%d pass, %d fail, %d error (of %d)' % (
    n_pass, sum(r[1] == 'FAIL' for r in rows), sum(r[1] == 'ERROR' for r in rows), len(rows))
with open(os.path.join(args.outdir, 'results.txt'), 'w') as f:
    f.write('# %s vs %s, %d spp\n' % (args.test, args.ref, args.spp))
    for r in rows:
        f.write('%-46s %-5s %s\n' % r)
    f.write(summary + '\n')
print(summary)
