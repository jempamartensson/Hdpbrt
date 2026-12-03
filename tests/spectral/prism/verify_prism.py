import numpy as np
from pxr import Usd, UsdGeom, Gf
import colour
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
st = Usd.Stage.Open(os.path.join(HERE, "prism_dispersion.usda"))
xc = UsdGeom.XformCache()
def world_pts(path):
    m = UsdGeom.Mesh(st.GetPrimAtPath(path)); M = xc.GetLocalToWorldTransform(m.GetPrim())
    return np.array([list(M.Transform(Gf.Vec3d(*p))) for p in m.GetPointsAttr().Get()]), \
           list(m.GetFaceVertexCountsAttr().Get()), list(m.GetFaceVertexIndicesAttr().Get())
P, cnt, idx = world_pts("/World/geo/prism")
cen = P.mean(0)
planes = []
k = 0
for c in cnt:
    f = [P[i] for i in idx[k:k+c]]; k += c
    nrm = np.cross(f[1]-f[0], f[2]-f[0]); nrm /= np.linalg.norm(nrm)
    planes.append((f[0], nrm))
assert all(n @ (p - cen) > 0 for p, n in planes), "prism normals not outward"
def inside_hit(o, d):
    """ray o+t d against the convex prism: entry t, normal; exit computed separately"""
    t0, t1, n0, n1 = -1e9, 1e9, None, None
    for p, n in planes:
        dn = d @ n; dist = (p - o) @ n
        if abs(dn) < 1e-12:
            if dist < 0: return None
            continue
        t = dist / dn
        if dn < 0:
            if t > t0: t0, n0 = t, n
        else:
            if t < t1: t1, n1 = t, n
    return (t0, n0, t1, n1) if t0 < t1 and t1 > 0 else None
nd, V = 1.785, 25.8; lF, lC, ld = 486.13, 656.27, 589.29
C = (nd-1)/V*(lC**2*lF**2/(lC**2-lF**2)); B = nd - C/ld**2
nl = lambda l: B + C/l**2
def refract(d, n, eta):
    c = -n @ d; kk = 1 - eta**2*(1-c**2)
    return None if kk < 0 else eta*d + (eta*c - np.sqrt(kk))*n
# light, slit, screen
L = st.GetPrimAtPath("/World/lights/spot"); ML = xc.GetLocalToWorldTransform(L)
lp = np.array(list(ML.ExtractTranslation())); ldir = -np.array(list(ML.TransformDir(Gf.Vec3d(0,0,1)))); ldir/=np.linalg.norm(ldir)
cone = L.GetAttribute("inputs:shaping:cone:angle").Get()
S = st.GetPrimAtPath("/World/geo/screen"); MS = xc.GetLocalToWorldTransform(S)
sc = np.array(list(MS.ExtractTranslation()))
sx = np.array(list(MS.TransformDir(Gf.Vec3d(1,0,0)))); sy = np.array(list(MS.TransformDir(Gf.Vec3d(0,1,0)))); sz = np.array(list(MS.TransformDir(Gf.Vec3d(0,0,1))))
hw, hh, ht = np.linalg.norm(sx)/2, np.linalg.norm(sy)/2, np.linalg.norm(sz)/2
sx/=np.linalg.norm(sx); sy/=np.linalg.norm(sy); sz/=np.linalg.norm(sz)
front = sc + sz*ht            # face towards the prism (local +z faces the prism? check sign)
if (cen - sc) @ sz < 0: front = sc - sz*ht; sz = -sz
print("light", lp.round(4), "aim", ldir.round(3), "cone", cone)
# slit opening from the card geometry
card_x = -0.15; y0 = lp[2]
rng = np.random.default_rng(1)
N = 200000
lam = rng.uniform(380, 730, N)
sl = np.stack([np.full(N, card_x), 1.0 + rng.uniform(-0.02, 0.02, N), y0 + rng.uniform(-0.00075, 0.00075, N)], 1)
d = sl - lp; d /= np.linalg.norm(d, axis=1, keepdims=True)
ang = np.degrees(np.arccos(d @ ldir)); print("max angle to slit edge (deg)", ang.max().round(2), "< cone", cone)
hits_u, hits_v, hits_l = [], [], []
miss = {"prism": 0, "tir": 0, "screen": 0}
for i in range(N):
    o, dd = sl[i], d[i]
    h = inside_hit(o, dd)
    if h is None: miss["prism"] += 1; continue
    t0, n0, t1, n1 = h
    p = o + dd*t0; d2 = refract(dd, n0, 1/nl(lam[i]))
    h2 = inside_hit(p - d2*1e-6, d2)
    t0b, _, t1b, n1b = h2
    q = p - d2*1e-6 + d2*t1b
    d3 = refract(d2, -n1b, nl(lam[i]))
    if d3 is None: miss["tir"] += 1; continue
    tt = ((front - q) @ sz) / (d3 @ sz)
    r = q + d3*tt - front
    u, v = r @ sx, r @ sy
    if tt < 0 or abs(u) > hw or abs(v) > hh: miss["screen"] += 1; continue
    hits_u.append(u); hits_v.append(v); hits_l.append(lam[i])
hu, hv, hl = map(np.array, (hits_u, hits_v, hits_l))
print("hits", len(hu), "misses", miss)
for a, b in ((400, 420), (540, 560), (680, 700)):
    m = (hl > a) & (hl < b); print(f"{a}-{b} nm: u {hu[m].mean()*1000:+.1f} mm (spread {hu[m].std()*1000:.1f}), v {hv[m].min()*1000:+.0f}..{hv[m].max()*1000:+.0f} mm")
# splat onto the screen texture (spectral -> XYZ -> sRGB)
res = (300, 500)
cmfs = colour.MSDS_CMFS["CIE 1931 2 Degree Standard Observer"]
xyz_l = np.array([cmfs[l] if 380 <= l <= 780 else (0,0,0) for l in np.round(hl).astype(int)])
img = np.zeros(res + (3,))
iu = ((hu/hw*0.5+0.5)*(res[1]-1)).astype(int); iv = ((0.5-hv/hh*0.5)*(res[0]-1)).astype(int)
np.add.at(img, (iv, iu), xyz_l)
img = img / np.percentile(img[..., 1][img[..., 1] > 0], 99) * 0.9
rgb = colour.XYZ_to_sRGB(img.reshape(-1, 3)).reshape(img.shape)
rgb = np.clip(rgb, 0, 1)
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
fig, ax = plt.subplots(figsize=(8, 5)); ax.imshow(rgb, extent=(-250, 250, -150, 150)); ax.set_facecolor("k")
ax.set_xlabel("screen u (mm)"); ax.set_ylabel("screen v (mm)"); ax.set_title("Expected spectrum on the screen (ray trace of the USD geometry, 380-730 nm)")
fig.savefig(os.path.join(HERE, "expected_spectrum_on_screen.png"), dpi=120, bbox_inches="tight", facecolor="w")
# camera checks: project screen-spectrum centre and prism into each camera
def project(cam_path, pts):
    cam = UsdGeom.Camera(st.GetPrimAtPath(cam_path)); gc = cam.GetCamera()
    M = xc.GetLocalToWorldTransform(cam.GetPrim()).GetInverse()
    out = []
    for p in pts:
        q = M.Transform(Gf.Vec3d(*p))
        if q[2] >= 0: out.append(None); continue
        x = gc.focalLength*q[0]/-q[2]/(gc.horizontalAperture/2); y = gc.focalLength*q[1]/-q[2]/(gc.verticalAperture/2)
        out.append((round(x,2), round(y,2)))
    return out
spec_c = front + sx*np.median(hu) + sy*0
print("screen_cam (NDC -1..1): spectrum", project("/World/cams/screen_cam", [spec_c, front + sx*hu.min(), front + sx*hu.max()]), "prism", project("/World/cams/screen_cam", [cen]), "light", project("/World/cams/screen_cam", [lp]))
print("overview_cam: spectrum, prism", project("/World/cams/overview_cam", [spec_c, cen]))
print("peek_cam: prism", project("/World/cams/peek_cam", [cen]))
print("top_cam: prism, screen, light", project("/World/cams/top_cam", [cen, sc, lp]))

# through_prism: trace peek_cam rays back through the prism to the lit strip
cam = UsdGeom.Camera(st.GetPrimAtPath("/World/cams/peek_cam")); gc = cam.GetCamera()
Mc = xc.GetLocalToWorldTransform(cam.GetPrim())
eye = np.array(list(Mc.ExtractTranslation()))
res = {}
for lamv in (450, 550, 650):
    xs = []
    for nx in np.linspace(-1, 1, 801):
        for ny in (0.0,):
            dl = Gf.Vec3d(nx*gc.horizontalAperture/2, ny*gc.verticalAperture/2, -gc.focalLength)
            dd = np.array(list(Mc.TransformDir(dl))); dd /= np.linalg.norm(dd)
            h = inside_hit(eye, dd)
            if h is None: continue
            t0, n0, t1, n1 = h
            p = eye + dd*t0; d2 = refract(dd, n0, 1/nl(lamv))
            if d2 is None: continue
            _, _, t1b, n1b = inside_hit(p - d2*1e-6, d2)
            q = p - d2*1e-6 + d2*t1b; d3 = refract(d2, -n1b, nl(lamv))
            if d3 is None or d3[0] >= 0: continue
            tt = (-0.147 - q[0]) / d3[0]; r = q + d3*tt
            if abs(r[1]-1.0) < 0.03 and abs(r[2]-y0) < 0.002: xs.append(nx)
    res[lamv] = (round(min(xs),3), round(max(xs),3)) if xs else None
print("peek_cam: strip seen through the prism at NDC x per wavelength:", res)
