#!/usr/bin/env python3
# Compare pbrt backends on a set of scenes (GPUPLAN.md section 4).
#
#   python3 tests/gpu/compare_backends.py SCENES.txt OUTDIR [--ref volpath] [--test wavefront]
#       [--pbrt PATH] [--pbrt-test PATH] [--spp N] [--filter REGEX] [--force]
#
# SCENES.txt: "name path" per line (collect_scenes.sh). Backends: volpath
# (pbrt), wavefront (pbrt --wavefront), gpu (pbrt --gpu; --pbrt-test names the
# GPU binary). Each scene is rendered with the reference backend at seeds 0 and
# 1 (their RMSE is the noise floor) and with the test backend at seed 2.
# Pass, per channel: RMSE(test, ref seed 0) <= 1.25 x noise floor, and the
# image means within 0.5% (relative; absolute 1e-4 for near-black images).
# Images are cached in OUTDIR/<backend>/<name>.s<seed>.pfm (--force
# re-renders); failures get OUTDIR/diff/<name>.pfm (|test - ref|). Writes
# OUTDIR/results.txt and prints the table.
import argparse, os, re, subprocess, sys, time
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument('scenes')
ap.add_argument('outdir')
ap.add_argument('--ref', default='volpath')
ap.add_argument('--test', default='wavefront')
ap.add_argument('--pbrt', default='pbrt')
ap.add_argument('--pbrt-test', default=None)
ap.add_argument('--spp', type=int, default=64)
ap.add_argument('--filter', default=None)
ap.add_argument('--force', action='store_true')
ap.add_argument('--timeout', type=int, default=1800)
args = ap.parse_args()
# pbrt runs in each scene's directory (relative asset paths): make our paths absolute.
args.outdir = os.path.abspath(args.outdir)
for k in ('pbrt', 'pbrt_test'):
    v = getattr(args, k)
    if v and os.sep in v:
        setattr(args, k, os.path.abspath(v))

FLAGS = {'volpath': [], 'wavefront': ['--wavefront'], 'gpu': ['--gpu']}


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


def render(backend, name, scene, seed):
    out = os.path.join(args.outdir, backend, '%s.s%d.pfm' % (name, seed))
    if os.path.exists(out) and not args.force:
        return out, 0.0
    os.makedirs(os.path.dirname(out), exist_ok=True)
    exe = args.pbrt_test if (backend == args.test and args.pbrt_test) else args.pbrt
    cmd = [exe, '--quiet', '--spp', str(args.spp), '--seed', str(seed), '--outfile', out] + \
        FLAGS[backend] + [scene]
    t = time.time()
    r = subprocess.run(cmd, cwd=os.path.dirname(scene), capture_output=True, text=True,
                       timeout=args.timeout)
    dt = time.time() - t
    if r.returncode != 0 or not os.path.exists(out):
        with open(out + '.log', 'w') as f:
            f.write(' '.join(cmd) + '\n' + r.stdout + r.stderr)
        return None, dt
    return out, dt


scenes = []
for line in open(args.scenes):
    parts = line.split(None, 1)
    if len(parts) == 2 and (not args.filter or re.search(args.filter, parts[0])):
        scenes.append((parts[0], parts[1].strip()))

os.makedirs(args.outdir, exist_ok=True)
rows = []
for name, scene in scenes:
    r0, t0 = render(args.ref, name, scene, 0)
    r1, _ = render(args.ref, name, scene, 1)
    tt, t2 = render(args.test, name, scene, 2)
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
