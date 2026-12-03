#!/bin/bash
# Renders the Gaussian splats showcase (examples/splats/splats.png): a synthetic
# splat capture (capture.usda) with CG objects (splats.usda). GPU by default
# (PUNKRAY_DEVICE=cpu); 1024 spp.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
HYTHON=${HYTHON:-"rez env houdini-22 -- hython"}
HUSK=${HUSK:-"rez env houdini-22 hdpbrt -- husk"}
SPP=${SPP:-1024}
$HYTHON "$here/make_splats.py"
sed "s/pbrt:pixelSamples = 256/pbrt:pixelSamples = $SPP/" "$here/splats.usda" > "$here/.render.usda"
PUNKRAY_DEVICE=${PUNKRAY_DEVICE:-gpu} $HUSK -V1 -R HdPunkRayRendererPlugin -s /Render/splats \
    -o "$here/.splats.exr" "$here/.render.usda"
$HYTHON "$here/../exr2png.py" "$here/.splats.exr" "$here/splats.png"
rm -f "$here/.splats.exr" "$here/.render.usda"
