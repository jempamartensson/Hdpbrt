#!/usr/bin/env python3
# Copyright 2026 Jens Mårtensson. Part of Punk Ray.
# SPDX-License-Identifier: Apache-2.0
#
# camera_moves.py [--moves N] [--modes cpu,cpu-wf,gpu] [--out DIR] [--keep]
#
# Regression test for the persistent camera-only fast path (GPUPLAN L4 B,
# pbrt patch 63). It starts `punkray --serve --persistent`, orbits the camera of
# camera_moves.pbrt N times (default 12) and checks for each move that pbrt
# takes the fast path ("accepted", "done ok"), stays alive, and renders the
# same image as a cold `punkray` run of the same file (16 spp; the fast path's
# fixed render origin changes float rounding, so it compares means, not bits).
# Then it checks that "stop" interrupts a render and the next move still works,
# and that a world change is declined and the process exits cleanly.
#
# Both crashes found in the live viewport on 2026-11-30 show up here: analytic
# shapes / instances reading a freed transform cache (GPU faulted on move 1)
# and the CPU wavefront integrator reading a freed film (crash on move 3).
#
# Binaries: PUNKRAY (default build/pbrt-dev/punkray, else build/pbrt/punkray,
# next to hdPbrt) and PUNKRAY_HIP (default build/pbrt-hip/punkray-hip). A mode
# whose binary is missing is skipped. Exit status 0 = every mode passed.
import argparse, math, os, re, shutil, socket, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
SCENE = os.path.join(HERE, 'camera_moves.pbrt')
TIMEOUT = 120  # seconds for one render reply


def find_cpu():
    if os.environ.get('PUNKRAY'):
        return os.environ['PUNKRAY']
    for d in ('pbrt-dev', 'pbrt'):
        p = os.path.join(ROOT, 'build', d, 'punkray')
        if os.path.exists(p):
            return p
    return None


def mode_args(mode, threads):
    cpu = find_cpu()
    hip = os.environ.get('PUNKRAY_HIP', os.path.join(ROOT, 'build', 'pbrt-hip', 'punkray-hip'))
    if mode == 'cpu':
        return cpu and [cpu, '--nthreads', str(threads)]
    if mode == 'cpu-wf':
        return cpu and [cpu, '--nthreads', str(threads), '--wavefront']
    if mode == 'gpu':
        return os.path.exists(hip) and [hip, '--nthreads', str(threads), '--gpu',
                                        '--bvh-quality', 'fast']
    raise SystemExit('unknown mode ' + mode)


def read_pfm(path):
    with open(path, 'rb') as f:
        if f.readline().strip() != b'PF':
            raise ValueError('not an RGB PFM: ' + path)
        w, h = map(int, f.readline().split())
        scale = float(f.readline())
        import array
        a = array.array('f')
        a.frombytes(f.read(w * h * 3 * 4))
        if (scale < 0) != (sys.byteorder == 'little'):
            a.byteswap()
        return a


def compare(fast, cold):
    """Relative difference of the means and mean absolute difference over mean."""
    n = len(cold)
    if len(fast) != n:
        return None, None, 'size differs'
    if any(math.isnan(x) or math.isinf(x) for x in fast):
        return None, None, 'NaN/inf pixels'
    mc = sum(cold) / n
    mf = sum(fast) / n
    if mc <= 0:
        return None, None, 'cold render is black'
    mad = sum(abs(x - y) for x, y in zip(fast, cold)) / n
    return abs(mf - mc) / mc, mad / mc, None


class Server:
    def __init__(self, args, log):
        self.sock, child = socket.socketpair()
        self.proc = subprocess.Popen(args + ['--serve', '--persistent'], stdin=child,
                                     stdout=open(log, 'w'), stderr=subprocess.STDOUT)
        child.close()
        self.sock.settimeout(TIMEOUT)
        self.reader = self.sock.makefile('r')

    def send(self, line):
        self.sock.sendall((line + '\n').encode())

    def reply(self):
        try:
            r = self.reader.readline()
        except socket.timeout:
            return 'timeout'
        if r:
            return r.strip()
        try:
            code = self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            code = 'still running'
        return 'EOF (exit %s)' % code

    def close(self):
        try:
            self.reader.close()
            self.sock.close()
        except OSError:
            pass
        try:
            return self.proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            return 'killed'


def run_mode(mode, args, moves, out):
    text = open(SCENE).read()
    fails = []

    def scene(tag, i, world_change=False):
        a = math.radians(-50 + 100.0 * i / max(moves - 1, 1))
        eye = (9 * math.sin(a), 2 + 0.15 * i, 9 * math.cos(a))
        t = re.sub(r'"string filename" "[^"]*"',
                   '"string filename" "%s/%s_%s_%d.pfm"' % (out, tag, mode, i), text, count=1)
        t = re.sub(r'^LookAt .*$', 'LookAt %.6f %.6f %.6f  0 0.6 0  0 1 0' % eye, t,
                   count=1, flags=re.M)
        if world_change:
            t = t.replace('"rgb L" [0.15 0.18 0.25]', '"rgb L" [0.3 0.18 0.25]')
        p = '%s/%s_%s_%d.pbrt' % (out, tag, mode, i)
        open(p, 'w').write(t)
        return p

    srv = Server(args, '%s/serve_%s.log' % (out, mode))
    t0 = time.time()
    for i in range(moves):
        sc = scene('fast', i)
        srv.send('render\t%s/render_%s_%d.log\t%s' % (out, mode, i, sc))
        r1 = srv.reply()
        r2 = srv.reply() if r1 == 'accepted' else ''
        if (r1, r2) != ('accepted', 'done\tok'):
            fails.append('move %d: %r %r' % (i, r1, r2))
            print('  move %2d  FAIL  %r %r' % (i, r1, r2), flush=True)
            break
        cold = '%s/cold_%s_%d.pfm' % (out, mode, i)
        r = subprocess.run(args + ['--outfile', cold, sc], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        if r.returncode:
            fails.append('move %d: cold render exit %d' % (i, r.returncode))
            continue
        dmean, mad, err = compare(read_pfm('%s/fast_%s_%d.pfm' % (out, mode, i)), read_pfm(cold))
        ok = err is None and dmean < 0.01 and mad < 0.05
        print('  move %2d  %s  mean diff %s  mean abs diff %s%s' % (
            i, 'ok  ' if ok else 'FAIL',
            '-' if dmean is None else '%.4f' % dmean, '-' if mad is None else '%.4f' % mad,
            '  ' + err if err else ''), flush=True)
        if not ok:
            fails.append('move %d: image differs from cold render (%s)' %
                         (i, err or 'mean %.4f, abs %.4f' % (dmean, mad)))

    if not fails:
        # stop: interrupt a render, then the next move must still take the fast path
        srv.send('render\t%s/render_%s_stop.log\t%s' % (out, mode, scene('stop', 0)))
        r1 = srv.reply()
        srv.send('stop')
        r2 = srv.reply()
        sc = scene('fast', moves)
        srv.send('render\t%s/render_%s_%d.log\t%s' % (out, mode, moves, sc))
        r3, r4 = srv.reply(), srv.reply()
        ok = r1 == 'accepted' and r2 in ('done\tstopped', 'done\tok') and \
            (r3, r4) == ('accepted', 'done\tok')
        print('  stop     %s  %r, then %r %r' % ('ok  ' if ok else 'FAIL', r2, r3, r4))
        if not ok:
            fails.append('stop: %r %r, next move %r %r' % (r1, r2, r3, r4))

    if not fails:
        # a world change is declined and the process exits (the delegate starts a new one)
        srv.send('render\t%s/render_%s_world.log\t%s' % (out, mode, scene('world', 0, True)))
        r = srv.reply()
        code = srv.close()
        ok = r == 'declined' and code == 0
        print('  world    %s  %r, exit %s' % ('ok  ' if ok else 'FAIL', r, code))
        if not ok:
            fails.append('world change: %r, exit %s' % (r, code))
    else:
        srv.proc.kill()
        srv.close()
    print('  %s in %.0f s' % ('PASS' if not fails else 'FAIL', time.time() - t0))
    return fails


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--moves', type=int, default=12)
    ap.add_argument('--modes', default='cpu,cpu-wf,gpu')
    ap.add_argument('--threads', type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument('--out', help='output directory (default: a temporary one)')
    ap.add_argument('--keep', action='store_true', help='keep the temporary output')
    o = ap.parse_args()
    out = o.out or tempfile.mkdtemp(prefix='camera_moves_')
    os.makedirs(out, exist_ok=True)
    results = {}
    for mode in o.modes.split(','):
        args = mode_args(mode, o.threads)
        if not args:
            print('== %s: skipped (binary not found)' % mode)
            continue
        print('== %s: %s' % (mode, ' '.join(args)), flush=True)
        results[mode] = run_mode(mode, args, o.moves, out)
    failed = {m: f for m, f in results.items() if f}
    print()
    for m, f in results.items():
        print('%-7s %s' % (m, 'PASS' if not f else 'FAIL: ' + '; '.join(f)))
    if not results:
        print('nothing ran')
    if failed or o.out or o.keep:
        print('output in', out)
    else:
        shutil.rmtree(out)
    sys.exit(1 if failed or not results else 0)


if __name__ == '__main__':
    main()
