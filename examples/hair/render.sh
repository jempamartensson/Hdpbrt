#!/bin/bash
# Renders the curves/hair showcase (examples/hair/hair.png): five locks of
# B-spline hair, each with its own MaterialX Chiang hair graph (blond, red,
# brown, black, dyed blue). GPU by default (PUNKRAY_DEVICE=cpu for the CPU);
# 1024 spp.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
HYTHON=${HYTHON:-"rez env houdini-22 -- hython"}
HUSK=${HUSK:-"rez env houdini-22 hdpbrt -- husk"}
SPP=${SPP:-1024}
$HYTHON "$here/make_hair.py"
sed "s/pbrt:pixelSamples = 256/pbrt:pixelSamples = $SPP/" "$here/hair.usda" > "$here/.hair_render.usda"
PUNKRAY_DEVICE=${PUNKRAY_DEVICE:-gpu} $HUSK -V1 -R HdPunkRayRendererPlugin -s /Render/hair \
    -o "$here/hair.exr" "$here/.hair_render.usda"
$HYTHON "$here/../exr2png.py" "$here/hair.exr" "$here/hair.png"
rm -f "$here/hair.exr" "$here/.hair_render.usda"
