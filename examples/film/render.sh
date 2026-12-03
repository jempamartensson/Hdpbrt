#!/bin/bash
# Renders the film emulation showcase (examples/film/film.png): the digital
# render, then the film render developed by tools/filmsim/filmsim.py at -1, +1
# and +3 stops (synthetic negative printed on the synthetic print stock).
# The film render's layer exposures are read from pbrt's own PFM
# (PUNKRAY_KEEP_TMP), since husk would colour-convert its EXR.
# GPU by default (PUNKRAY_DEVICE=cpu); 1024 spp. Needs python3 with numpy.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$here/../..
HYTHON=${HYTHON:-"rez env houdini-22 -- hython"}
HUSK=${HUSK:-"rez env houdini-22 hdpbrt -- husk"}
SPP=${SPP:-1024}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
$HYTHON "$here/make_film.py"
sed "s/pbrt:pixelSamples = 256/pbrt:pixelSamples = $SPP/" "$here/film.usda" > "$tmp/film.usda"
PUNKRAY_DEVICE=${PUNKRAY_DEVICE:-gpu} $HUSK -V1 -R HdPunkRayRendererPlugin -s /Render/digital \
    -o "$tmp/digital.exr" "$tmp/film.usda"
PUNKRAY_KEEP_TMP=1 PUNKRAY_TMPDIR="$tmp" PUNKRAY_DEVICE=${PUNKRAY_DEVICE:-gpu} \
    $HUSK -V1 -R HdPunkRayRendererPlugin -s /Render/film -o "$tmp/film.exr" "$tmp/film.usda"
layers=$(ls "$tmp"/punkray-*/render_*.pfm | head -1)
for ev in -1 1 3; do
    python3 "$repo/tools/filmsim/filmsim.py" "$layers" "$tmp/dev_$ev.pfm" --exposure $ev \
        --stock "$repo/data/film/punkray_synthetic_negative.json" \
        --print "$repo/data/film/punkray_synthetic_print.json"
done
$HYTHON -c "
import sys, numpy as np, OpenImageIO as oiio
t = sys.argv[1]
# husk's EXR is linear Rec.709; filmsim's output is ACEScg: bring it to Rec.709.
M = np.array([[1.70505, -0.62179, -0.08326], [-0.13026, 1.14080, -0.01055],
              [-0.02400, -0.12897, 1.15297]])
def rd(p): return oiio.ImageInput.open(p).read_image(oiio.FLOAT)[..., :3]
# OIIO reads PFM rows top-first; the format stores them bottom-first.
def dev(ev): return rd(t + '/dev_%s.pfm' % ev)[::-1] @ M.T
top = np.concatenate([rd(t + '/digital.exr'), dev(1)], 1)
bot = np.concatenate([dev(-1), dev(3)], 1)
oiio.ImageBuf(np.ascontiguousarray(np.concatenate([top, bot], 0))).write(t + '/all.exr')
" "$tmp"
$HYTHON "$here/../exr2png.py" --input-space rec709 "$tmp/all.exr" "$here/film.png"
