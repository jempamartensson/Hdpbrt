# hython examples/exr2png.py in.exr out.png [--exposure STOPS] [--part NAME]
#                            [--input-space auto|acescg|rec709]
# Converts a Punk Ray render to an sRGB PNG for the docs: to linear Rec.709,
# out-of-gamut values clipped, the sRGB curve. No tone curve: what the viewport
# shows with a plain sRGB view.
#
# The input's space: husk writes its EXRs in linear Rec.709 (it converts the
# ACEScg beauty on save and labels the file oiio:ColorSpace lin_rec709); pbrt's
# own PFMs and filmsim's output are ACEScg (no label). "auto" (the default)
# reads the label: Rec.709 / sRGB-primaries files are used as they are,
# anything else is converted from ACEScg (Bradford-adapted D60 -> D65 matrix,
# as OCIO's ACES configs).
import argparse
import numpy as np
import OpenImageIO as oiio

ap = argparse.ArgumentParser()
ap.add_argument('inp')
ap.add_argument('out')
ap.add_argument('--exposure', type=float, default=0.0)
ap.add_argument('--part', default=None, help='subimage name (default: the first)')
ap.add_argument('--input-space', default='auto', choices=['auto', 'acescg', 'rec709'])
a = ap.parse_args()

ACESCG_TO_REC709 = np.array([[1.70505, -0.62179, -0.08326],
                             [-0.13026, 1.14080, -0.01055],
                             [-0.02400, -0.12897, 1.15297]])

inp = oiio.ImageInput.open(a.inp)
if inp is None:
    raise SystemExit('cannot open ' + a.inp)
i = 0
while a.part and inp.seek_subimage(i, 0) and inp.spec().getattribute('name') != a.part:
    i += 1
space = a.input_space
if space == 'auto':
    label = str(inp.spec().getattribute('oiio:ColorSpace') or '').lower()
    space = 'rec709' if ('709' in label or 'srgb' in label) else 'acescg'
img = inp.read_image(oiio.FLOAT)
inp.close()
rgb = img[..., :3] * 2.0 ** a.exposure
if space == 'acescg':
    rgb = rgb @ ACESCG_TO_REC709.T
rgb = np.clip(rgb, 0, 1)
srgb = np.where(rgb <= 0.0031308, 12.92 * rgb, 1.055 * rgb ** (1 / 2.4) - 0.055)
out = oiio.ImageOutput.create(a.out)
out.open(a.out, oiio.ImageSpec(rgb.shape[1], rgb.shape[0], 3, oiio.UINT8))
out.write_image((srgb * 255 + 0.5).astype(np.uint8))
out.close()
