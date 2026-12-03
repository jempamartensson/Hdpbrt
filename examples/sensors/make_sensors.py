"""Camera sensors showcase: a colour chart through real cameras' spectral curves.

The chart: the 24 ColorChecker patches with their measured reflectance spectra
(BabelColor's data, which pbrt-v4 carries by permission in src/pbrt/film.cpp;
read from the pbrt source at run time into spectra/, not kept in this repo),
and below them three metameric pairs: in each pair the left swatch has a smooth
spectrum and the right one a spiky three-peak spectrum, solved so that both
give the same colour (CIE XYZ) under the 5500 K light.

Two lights (5500 K and 2850 K black bodies, pbrt:spectrum blackbody) x four
cameras: the CIE 1931 observer, pbrt's published curves for the Canon EOS 5D
Mark II and the Sony A7 III (processed to colour by pbrt: white-balanced to
6500 K, the sensor-to-XYZ matrix fitted on the chart), and the Canon raw
(pbrt:rawSensor: camera-native RGB, no matrix, no white balance).

  hython examples/sensors/make_sensors.py [--pbrt-src DIR]
     (writes spectra/*.csv, sensors_5500.usda, sensors_2850.usda)
"""
import argparse
import os
import re
import sys

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdRender, UsdShade

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, '..', '..', 'tools', 'filmsim'))
import filmsim as FS  # noqa: E402  (CIE tables, black body)

ap = argparse.ArgumentParser()
ap.add_argument('--pbrt-src', default=os.path.join(here, '..', '..', '..', 'src', 'pbrt-v4'))
args = ap.parse_args()

# --- Spectra.
src = open(os.path.join(args.pbrt_src, 'src', 'pbrt', 'film.cpp')).read()
block = src[src.index('PixelSensor::swatchReflectances'):]
checker = []
for m in re.finditer(r'FromInterleaved\(\s*\{(.*?)\}', block, re.S):
    v = [float(x) for x in m.group(1).replace('\n', ' ').split(',') if x.strip()]
    checker.append((np.array(v[0::2]), np.array(v[1::2])))
    if len(checker) == 24:
        break
os.makedirs(os.path.join(here, 'spectra'), exist_ok=True)


def write_csv(name, wl, r):
    p = os.path.join(here, 'spectra', name + '.csv')
    with open(p, 'w') as f:
        f.write('wavelength_nm,reflectance\n')
        for a, b in zip(wl, r):
            f.write('%g,%.5f\n' % (a, b))
    return './spectra/%s.csv' % name


wl = np.arange(380.0, 781.0, 5.0)
cmf = FS.cie_cmf(wl)                       # (n, 3)
light = FS.blackbody(wl, 5500.0)


def xyz(refl):
    return (cmf * (light * refl)[:, None]).sum(0)


def interp(spec):
    return np.interp(wl, spec[0], spec[1])


patches = [write_csv('cc%02d' % i, s[0], s[1]) for i, s in enumerate(checker)]
# Metameric pairs: smooth A (a mid grey, light skin and foliage from the chart)
# and a three-peak B with the same XYZ under 5500 K.
peaks = np.stack([np.exp(-0.5 * ((wl - c) / 14.0) ** 2) for c in (450.0, 540.0, 610.0)], 1)
pairs = []
for name, a in [('grey', np.full_like(wl, 0.35)), ('skin', interp(checker[1])),
                ('foliage', interp(checker[3]))]:
    floor = 0.02
    M = np.stack([xyz(peaks[:, k]) for k in range(3)], 1)
    w = np.linalg.solve(M, xyz(a) - xyz(np.full_like(wl, floor)))
    b = floor + peaks @ w
    if b.min() < 0 or b.max() > 1:
        sys.exit('metamer %s out of [0, 1]: %s' % (name, w))
    pairs.append((write_csv('meta_%s_smooth' % name, wl, a), write_csv('meta_%s_peaks' % name, wl, b)))
    print('metamer', name, 'weights', np.round(w, 3))

# --- Stages.
CAMERAS = [('cie', {'pbrt:sensor': 'cie1931'}),
           ('canon', {'pbrt:sensor': 'canon_eos_5d_mkii'}),
           ('sony', {'pbrt:sensor': 'sony_ilce_7m3'}),
           ('canon_raw', {'pbrt:sensor': 'canon_eos_5d_mkii', 'pbrt:rawSensor': True})]
F = Sdf.ValueTypeNames.Float


def build(cct):
    st = Usd.Stage.CreateNew(os.path.join(here, 'sensors_%d.usda' % cct))
    UsdGeom.SetStageUpAxis(st, 'Y')
    UsdGeom.SetStageMetersPerUnit(st, 1.0)
    st.SetDefaultPrim(UsdGeom.Xform.Define(st, '/World').GetPrim())

    def swatch(name, x, y, w, h, spectrum):
        m = UsdShade.Material.Define(st, '/World/mtl/' + name)
        s = UsdShade.Shader.Define(st, '/World/mtl/%s/surf' % name)
        s.CreateIdAttr('ND_open_pbr_surface_surfaceshader')
        s.CreateInput('specular_weight', F).Set(0.0)
        s.CreateInput('pbrt:reflectanceSpectrum', Sdf.ValueTypeNames.Asset).Set(spectrum)
        s.CreateOutput('out', Sdf.ValueTypeNames.Token)
        m.CreateSurfaceOutput('mtlx').ConnectToSource(s.ConnectableAPI(), 'out')
        q = UsdGeom.Mesh.Define(st, '/World/chart/' + name)
        q.GetPointsAttr().Set([(x, y, 0), (x + w, y, 0), (x + w, y + h, 0), (x, y + h, 0)])
        q.GetFaceVertexCountsAttr().Set([4])
        q.GetFaceVertexIndicesAttr().Set([0, 1, 2, 3])
        q.GetSubdivisionSchemeAttr().Set('none')
        UsdShade.MaterialBindingAPI.Apply(q.GetPrim()).Bind(m)

    # 6 x 4 chart, 4 cm patches with 1 cm gaps; metamer row below.
    P, G = 0.04, 0.01
    for i, p in enumerate(patches):
        r, c = divmod(i, 6)
        swatch('cc%02d' % i, -0.145 + c * (P + G), 0.08 - r * (P + G), P, P, p)
    for k, (a, b) in enumerate(pairs):
        x = -0.145 + k * 2 * (P + G)
        swatch('meta%d_a' % k, x, -0.135, P + G / 2, P, a)
        swatch('meta%d_b' % k, x + P + G / 2, -0.135, P + G / 2, P, b)
    bd = UsdGeom.Mesh.Define(st, '/World/board')
    bd.GetPointsAttr().Set([(-0.17, -0.155, -0.001), (0.17, -0.155, -0.001), (0.17, 0.145, -0.001),
                            (-0.17, 0.145, -0.001)])
    bd.GetFaceVertexCountsAttr().Set([4])
    bd.GetFaceVertexIndicesAttr().Set([0, 1, 2, 3])
    bd.GetSubdivisionSchemeAttr().Set('none')
    bd.CreateDisplayColorAttr([Gf.Vec3f(0.03, 0.03, 0.03)])

    # One light: a black body from the camera's side.
    lt = UsdLux.RectLight.Define(st, '/World/lights/key')
    lt.CreateWidthAttr(1.0)
    lt.CreateHeightAttr(1.0)
    lt.CreateIntensityAttr(2.5)
    lt.CreateNormalizeAttr(True)
    lt.CreateColorTemperatureAttr(cct)
    lt.GetPrim().CreateAttribute('pbrt:spectrum', Sdf.ValueTypeNames.Token).Set('blackbody')
    UsdGeom.Xformable(lt).AddTransformOp().Set(
        Gf.Matrix4d().SetLookAt(Gf.Vec3d(-0.3, 0.3, 0.9), Gf.Vec3d(0, 0, 0),
                                Gf.Vec3d(0, 1, 0)).GetInverse())
    for name, attrs in CAMERAS:
        cam = UsdGeom.Camera.Define(st, '/World/cam_' + name)
        cam.CreateFocalLengthAttr(0.5)
        cam.CreateHorizontalApertureAttr(0.36)
        cam.CreateVerticalApertureAttr(0.27)
        cam.CreateFStopAttr(0)
        UsdGeom.Xformable(cam).AddTranslateOp().Set(Gf.Vec3d(0, -0.005, 0.55))
        for k, v in attrs.items():
            t = Sdf.ValueTypeNames.Bool if isinstance(v, bool) else Sdf.ValueTypeNames.Token
            cam.GetPrim().CreateAttribute(k, t).Set(v)
        rs = UsdRender.Settings.Define(st, '/Render/' + name)
        rs.CreateCameraRel().SetTargets(['/World/cam_' + name])
        rs.CreateResolutionAttr(Gf.Vec2i(480, 360))
        rs.GetPrim().CreateAttribute('pbrt:pixelSamples', Sdf.ValueTypeNames.Int).Set(64)
    st.Save()
    print('wrote', st.GetRootLayer().realPath)


build(5500)
build(2850)
