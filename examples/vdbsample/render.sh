#!/bin/bash
# Renders the VDB Sample showcase (examples/vdbsample/vdbsample.png): a ball
# painted from VDB points and cards slicing Houdini's cloud.vdb. Writes dots.vdb
# first (Houdini's Convert VDB Points SOP). GPU by default (PUNKRAY_DEVICE=cpu);
# 1024 spp.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
HYTHON=${HYTHON:-"rez env houdini-22 -- hython"}
HUSK=${HUSK:-"rez env houdini-22 hdpbrt -- husk"}
SPP=${SPP:-1024}
$HYTHON "$here/make_vdbsample.py"
sed "s/pbrt:pixelSamples = 256/pbrt:pixelSamples = $SPP/" "$here/vdbsample.usda" > "$here/.render.usda"
PUNKRAY_DEVICE=${PUNKRAY_DEVICE:-gpu} $HUSK -V1 -R HdPunkRayRendererPlugin -s /Render/vdbsample \
    -o "$here/.vdbsample.exr" "$here/.render.usda"
$HYTHON "$here/../exr2png.py" "$here/.vdbsample.exr" "$here/vdbsample.png"
rm -f "$here/.vdbsample.exr" "$here/.render.usda"
