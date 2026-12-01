# Copyright 2026 Jens Mårtensson. Part of Punk Ray.
# SPDX-License-Identifier: Apache-2.0
#
# GPUPLAN L11.1: the render stats Houdini's viewport and husk read
# (HdRenderDelegate::GetRenderStats), checked the way the viewport polls them.
#
#   hython tests/diagnostics/render_stats.py [--modes cpu,cpu-wf,gpu] [--spp N] [-v]
#
# For each mode: render a sphere under a dome light while polling the stats
# every 0.1 s, then move the camera (the persistent pbrt keeps its world) and
# render again. Checks: the stage reaches "Rendering" and progress climbs
# (never down within a render) to 100 % with stage "Done"; totalClockTime
# stops when the render is done; peak memory and time to first pixel are
# reported; after the camera move the stats start over; pbrt's statistics
# arrive for each render on its own. Exit status 0 when
# every mode passes; the gpu mode is skipped without punkray-hip next to the
# plugin.
import argparse, os, sys, time
from PySide6.QtGui import QGuiApplication, QOpenGLContext, QOffscreenSurface, QSurfaceFormat
app = QGuiApplication(sys.argv[:1])
fmt = QSurfaceFormat(); fmt.setVersion(4, 6); fmt.setProfile(QSurfaceFormat.CompatibilityProfile)
QSurfaceFormat.setDefaultFormat(fmt)
ctx = QOpenGLContext(); ctx.setFormat(fmt); assert ctx.create()
surf = QOffscreenSurface(); surf.setFormat(ctx.format()); surf.create(); assert ctx.makeCurrent(surf)
from pxr import Usd, UsdGeom, UsdLux, UsdImagingGL, Gf, Tf, CameraUtil, Plug

ap = argparse.ArgumentParser()
ap.add_argument('--modes', default='cpu,cpu-wf,gpu')
ap.add_argument('--spp', type=int, default=1024)
ap.add_argument('-v', action='store_true', help='print every poll')
args = ap.parse_args()

W, H = 320, 240


def make_stage():
    st = Usd.Stage.CreateInMemory()
    UsdGeom.Sphere.Define(st, '/World/ball').GetRadiusAttr().Set(1.0)
    UsdLux.DomeLight.Define(st, '/World/dome').GetIntensityAttr().Set(1.0)
    cam = UsdGeom.Camera.Define(st, '/World/cam')
    cam.GetFocalLengthAttr().Set(35.0)
    cam.AddTranslateOp().Set(Gf.Vec3d(0, 0, 6))
    return st, cam


def render(eng, st, stats_log):
    """Render to convergence, polling stats; returns the polls."""
    p = UsdImagingGL.RenderParams()
    t0 = time.time()
    polls = []
    done_at = None
    while True:
        try:
            eng.Render(st.GetPseudoRoot(), p)
        except Tf.ErrorException:
            pass  # GL interop errors of the offscreen context
        s = eng.GetRenderStats()
        polls.append((time.time() - t0, dict(s)))
        if args.v:
            print('   %6.2f %-16s %6.2f%%  %s' % (polls[-1][0], s.get('rendererStage'),
                  s.get('percentDone', -1), s.get('renderProgressAnnotation', '')))
        if eng.IsConverged() and done_at is None:
            done_at = time.time()
        if done_at and time.time() - done_at > 1.0:  # keep polling: clock must stop
            return polls
        if time.time() - t0 > 300:
            return polls
        time.sleep(0.1)


def check(polls, label, problems):
    stages = [s.get('rendererStage') for _, s in polls]
    pct = [s.get('percentDone', 0.0) for _, s in polls]
    mid = [x for x, st in zip(pct, stages) if st == 'Rendering' and 0 < x < 100]
    last = polls[-1][1]
    if 'Rendering' not in stages:
        problems.append('%s: stage never "Rendering" (%s)' % (label, sorted(set(map(str, stages)))))
    if len(set(mid)) < 2:
        problems.append('%s: progress didn\'t climb (%d distinct values between 0 and 100)'
                        % (label, len(set(mid))))
    rendering = [x for x, st in zip(pct, stages) if st == 'Rendering']
    if any(b < a - 1e-6 for a, b in zip(rendering, rendering[1:])):
        problems.append('%s: progress went down' % label)
    if last.get('percentDone') != 100.0 or last.get('rendererStage') != 'Done':
        problems.append('%s: ended at %s %% stage %s' % (label, last.get('percentDone'),
                                                        last.get('rendererStage')))
    done = [s.get('totalClockTime') for _, s in polls if s.get('rendererStage') == 'Done']
    if len(done) >= 2 and done[-1] - done[0] > 0.05:
        problems.append('%s: clock kept running after done (%.2f -> %.2f)' % (label, done[0], done[-1]))
    if last.get('peakMemory', 0) < (1 << 20):
        problems.append('%s: no peak memory (%s)' % (label, last.get('peakMemory')))
    ttfp = last.get('time_to_first_pixel', -1)
    if not 0 < ttfp <= last.get('totalClockTime', 0):
        problems.append('%s: time to first pixel %s' % (label, ttfp))
    if 'spp in' not in last.get('renderProgressAnnotation', ''):
        problems.append('%s: final annotation %r' % (label, last.get('renderProgressAnnotation')))
    print('  %-14s %d polls, stages %s, %d progress steps, %.2f s, first pixel %.2f s, peak %.0f MB'
          % (label, len(polls), ' > '.join(dict.fromkeys(map(str, stages))), len(set(mid)),
             last.get('totalClockTime', 0), ttfp, last.get('peakMemory', 0) / 2**20))


plugin_dir = os.path.dirname(Plug.Registry().GetPluginWithName('hdPunkRay').path) \
    if Plug.Registry().GetPluginWithName('hdPunkRay') else ''
failed = False
for mode in args.modes.split(','):
    if mode == 'gpu' and not os.path.exists(os.path.join(plugin_dir, 'punkray-hip')):
        print('%s: skipped (no punkray-hip next to the plugin)' % mode)
        continue
    st, cam = make_stage()
    eng = UsdImagingGL.Engine()
    eng.SetRendererPlugin('HdPunkRayRendererPlugin')
    eng.SetRendererSetting('pbrt:pixelSamples', args.spp)
    if mode == 'cpu-wf':
        eng.SetRendererSetting('pbrt:integratorMode', 'wavefront')
    if mode == 'gpu':
        eng.SetRendererSetting('pbrt:device', 'gpu')
    eng.SetRenderBufferSize(Gf.Vec2i(W, H))
    eng.SetFraming(CameraUtil.Framing(Gf.Range2f(Gf.Vec2f(0), Gf.Vec2f(W, H)),
                                      Gf.Rect2i(Gf.Vec2i(0), W, H)))
    eng.SetCameraPath(cam.GetPath())
    print(mode)
    problems = []
    first = render(eng, st, None)
    check(first, 'first render', problems)
    cam.GetPrim().GetAttribute('xformOp:translate').Set(Gf.Vec3d(0.5, 0, 6))
    moved = render(eng, st, None)
    check(moved, 'camera move', problems)
    # L11.3c: pbrt's statistics arrive, per render (a persistent process
    # clears them: the same frame traces the same number of camera rays).
    s1, s2 = first[-1][1].get('statistics', {}), moved[-1][1].get('statistics', {})
    if 'Scene' not in s1 or 'Scene' not in s2:
        problems.append('no statistics (%s / %s)' % (sorted(s1), sorted(s2)))
    rays1 = s1.get('Integrator', {}).get('Camera rays traced')
    rays2 = s2.get('Integrator', {}).get('Camera rays traced')
    if rays1 != rays2:
        problems.append('camera rays %s then %s: statistics not per render' % (rays1, rays2))
    if moved and first and moved[0][1].get('percentDone') == 100.0 and \
            moved[0][1].get('totalClockTime', 0) >= first[-1][1].get('totalClockTime', 0):
        problems.append('camera move: stats didn\'t start over')
    for p in problems:
        print('  FAIL ' + p)
    print('  %s' % ('PASS' if not problems else 'FAIL'))
    failed |= bool(problems)
    del eng
sys.exit(1 if failed else 0)
