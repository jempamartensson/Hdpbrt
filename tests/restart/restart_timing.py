# hython restart_timing.py scene.usda [n] [key=value ...]
# GPUPLAN L4: time from a camera move to the restarted render's first image
# (pbrt:pixelSamples 1, so "converged" = pbrt finished its one pass and the
# final image is in). Orbits the stage's bounding box n times (default 8) and
# prints each restart and the median. Renderer settings as key=value
# (pbrt:device=gpu ...). Includes the delegate's 100 ms restart debounce.
import sys, os, time, math
from PySide6.QtGui import QGuiApplication, QOpenGLContext, QOffscreenSurface, QSurfaceFormat
app = QGuiApplication(sys.argv)
fmt = QSurfaceFormat(); fmt.setVersion(4, 6); fmt.setProfile(QSurfaceFormat.CoreProfile)
ctx = QOpenGLContext(); ctx.setFormat(fmt); assert ctx.create()
surf = QOffscreenSurface(); surf.setFormat(ctx.format()); surf.create(); assert ctx.makeCurrent(surf)
from pxr import Usd, UsdGeom, UsdImagingGL, Gf, Tf, CameraUtil

stage = Usd.Stage.Open(sys.argv[1])
n = int(sys.argv[2]) if len(sys.argv) > 2 and '=' not in sys.argv[2] else 8
prm = UsdImagingGL.Engine.Parameters(); prm.rendererPluginId = 'HdPunkRayRendererPlugin'
eng = UsdImagingGL.Engine(prm)
def parse(v):
    if v in ('true', 'false'): return v == 'true'
    for f in (int, float):
        try: return f(v)
        except ValueError: pass
    return v
eng.SetRendererSetting('pbrt:pixelSamples', 1)
for kv in sys.argv[2:]:
    if '=' in kv:
        k, v = kv.split('=', 1)
        eng.SetRendererSetting(k, parse(v))
w, h = 640, 400
eng.SetRenderBufferSize(Gf.Vec2i(w, h))
eng.SetFraming(CameraUtil.Framing(Gf.Range2f(Gf.Vec2f(0), Gf.Vec2f(w, h)), Gf.Rect2i(Gf.Vec2i(0), w, h)))
params = UsdImagingGL.RenderParams()
root = stage.GetPseudoRoot()
box = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ['default', 'render']).ComputeWorldBound(root).ComputeAlignedRange()
c = box.GetMidpoint(); r = max(box.GetSize()) * 1.2
proj = Gf.Frustum(); proj.SetPerspective(40, w / h, 0.01 * r, 100 * r)

def render():
    try:
        eng.Render(root, params)
    except Tf.ErrorException:
        pass

times = []
for i in range(n + 1):  # the first render starts cold: not counted
    a = math.radians(20 + 7 * i)
    eye = c + Gf.Vec3d(r * math.sin(a), 0.4 * r, r * math.cos(a))
    eng.SetCameraState(Gf.Matrix4d().SetLookAt(eye, c, Gf.Vec3d(0, 1, 0)),
                       proj.ComputeProjectionMatrix())
    t = time.time()
    render()
    while not eng.IsConverged():
        if time.time() - t > 120:
            sys.exit('no image after 120 s')
        time.sleep(0.005)
        render()
    dt = time.time() - t
    if i:
        times.append(dt)
    time.sleep(0.5)  # let the next spare finish starting, as between viewport edits
print('restarts', ' '.join('%.2f' % x for x in times))
print('median %.2f s' % sorted(times)[len(times) // 2])
print('device', eng.GetRenderStats().get('pbrt:device'))
