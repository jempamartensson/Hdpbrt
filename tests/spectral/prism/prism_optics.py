import numpy as np
# SF11-like dense flint, through hdPbrt's two-term Cauchy fit (patch 24)
nd, V = 1.785, 25.8
lF, lC, ld = 486.13, 656.27, 589.29
C = (nd - 1) / V * (lC**2 * lF**2 / (lC**2 - lF**2))
B = nd - C / ld**2
n = lambda l: B + C / l**2
A = np.radians(60)
def refract(d, nrm, eta):          # d incident unit, nrm faces against d, eta = n1/n2
    c = -nrm @ d; k = 1 - eta**2 * (1 - c**2)
    if k < 0: return None
    return eta * d + (eta * c - np.sqrt(k)) * nrm
# prism: equilateral, side s, in the xz plane (top view), vertical refracting edges (extruded in y)
s = 0.06
tri = np.array([[0, s/np.sqrt(3)], [-s/2, -s/(2*np.sqrt(3))], [s/2, -s/(2*np.sqrt(3))]])  # apex at +z
def faces(rot):
    R = np.array([[np.cos(rot), -np.sin(rot)], [np.sin(rot), np.cos(rot)]])
    P = (R @ tri.T).T
    F = []
    for a, b in ((0, 1), (1, 2), (2, 0)):
        e = P[b] - P[a]; nn = np.array([e[1], -e[0]]); nn /= np.linalg.norm(nn)
        if nn @ (P[a] - P.mean(0)) < 0: nn = -nn
        F.append((P[a], P[b], nn))
    return P, F
def trace(lam, rot, y0=0.0):
    P, F = faces(rot)
    o = np.array([-0.5, y0]); d = np.array([1.0, 0.0]); inside = False
    for _ in range(4):
        best = None
        for a, b, nn in F:
            e = b - a; M = np.array([d, -e]).T
            try: t, u = np.linalg.solve(M, a - o)
            except np.linalg.LinAlgError: continue
            if t > 1e-7 and 0.03 <= u <= 0.97 and (best is None or t < best[0]): best = (t, nn)
        if best is None: return None
        t, nn = best; o = o + t * d
        if not inside:
            d = refract(d, nn, 1 / n(lam)); inside = True
        else:
            d2 = refract(d, -nn, n(lam))
            if d2 is None: return None
            d = d2; inside = False; o = o + 1e-6 * d
            return o, d
    return o, d
# find prism rotation (and beam height hitting the entry face's middle) giving minimum deviation at 550 nm
def entry_y(rot):
    P, F = faces(rot)
    best = None
    for a, b, nn in F:
        if nn[0] < -0.2:
            m = (a + b) / 2
            if best is None or nn[0] < best[1]: best = (m[1], nn[0])
    return best[0]
def dev(rot, lam=550):
    r = trace(lam, rot, entry_y(rot))
    return 1e9 if r is None else np.arccos(np.clip(r[1] @ np.array([1, 0]), -1, 1))
rots = np.radians(np.linspace(-60, 60, 12001))
dv = np.array([dev(r) for r in rots])
rot = rots[np.argmin(dv)]
y0 = entry_y(rot)
print(f"n(400)={n(400):.4f} n(550)={n(550):.4f} n(700)={n(700):.4f} n(1000)={n(1000):.4f}")
print(f"prism rotation {np.degrees(rot):.3f} deg, beam height {y0*1000:.2f} mm, min deviation at 550 nm {np.degrees(dv.min()):.3f} deg")
_trace = trace
trace = lambda lam, rot, y=None: _trace(lam, rot, y0)
o5, d5 = trace(550, rot)
dist = 1.0
centre = o5 + d5 * dist
perp = np.array([-d5[1], d5[0]])
out = {}
for lam in (400, 450, 500, 550, 600, 650, 700):
    o, d = trace(lam, rot)
    # intersect with the screen plane through `centre` with normal d5
    t = ((centre - o) @ d5) / (d @ d5)
    p = o + t * d
    out[lam] = (p - centre) @ perp
    print(f"{lam} nm: deviation {np.degrees(np.arccos(d @ np.array([1,0]))):.3f} deg, screen offset {out[lam]*1000:+.1f} mm")
print("exit point", o5, "exit dir", d5, "screen centre", centre)
import os
np.save(os.path.join(os.path.dirname(os.path.abspath(__file__)), "prism_geom.npy"), dict(y0=y0, rot=rot, centre=centre, d5=d5, o5=o5, tri=tri, s=s, B=B, C=C))
