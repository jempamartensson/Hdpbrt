#!/bin/bash
# Renders the camera sensors showcase (examples/sensors/sensors.png): a colour
# chart with metameric pairs under 5500 K (top) and 2850 K (bottom) black
# bodies, through the CIE observer, a Canon EOS 5D Mark II, a Sony A7 III and
# the Canon's raw sensor (columns). Needs the pbrt source for the chart's
# spectra (PBRT_SRC, default ../src/pbrt-v4 next to this repo).
# GPU by default (PUNKRAY_DEVICE=cpu); 256 spp.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
HYTHON=${HYTHON:-"rez env houdini-22 -- hython"}
HUSK=${HUSK:-"rez env houdini-22 hdpbrt -- husk"}
SPP=${SPP:-256}
PBRT_SRC=${PBRT_SRC:-$here/../../../src/pbrt-v4}
$HYTHON "$here/make_sensors.py" --pbrt-src "$PBRT_SRC"
for t in 5500 2850; do
    sed "s/pbrt:pixelSamples = 64/pbrt:pixelSamples = $SPP/" "$here/sensors_$t.usda" > "$here/.render_$t.usda"
    for c in cie canon sony canon_raw; do
        PUNKRAY_DEVICE=${PUNKRAY_DEVICE:-gpu} $HUSK -V1 -R HdPunkRayRendererPlugin -s /Render/$c \
            -o "$here/.${t}_$c.exr" "$here/.render_$t.usda"
    done
done
$HYTHON -c "
import sys, numpy as np, OpenImageIO as oiio
d = sys.argv[1]
rows = [np.concatenate([oiio.ImageInput.open('%s/.%s_%s.exr' % (d, t, c)).read_image(oiio.FLOAT)[..., :3]
                        for c in ('cie', 'canon', 'sony', 'canon_raw')], 1) for t in (5500, 2850)]
oiio.ImageBuf(np.ascontiguousarray(np.concatenate(rows, 0))).write(d + '/.sensors.exr')
" "$here"
$HYTHON "$here/../exr2png.py" --input-space rec709 "$here/.sensors.exr" "$here/sensors.png"
rm -f "$here"/.*.exr "$here"/.render_*.usda
