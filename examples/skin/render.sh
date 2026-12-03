#!/bin/bash
# Renders the skin showcase (examples/skin/skin.png): subsurface skin vs the
# same skin with subsurface off, on Houdini's Template Head. GPU by default
# (PUNKRAY_DEVICE=cpu for the CPU); 512 spp.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
HYTHON=${HYTHON:-"rez env houdini-22 -- hython"}
HUSK=${HUSK:-"rez env houdini-22 hdpbrt -- husk"}
SPP=${SPP:-512}
$HYTHON "$here/make_skin.py"
sed "s/pbrt:pixelSamples = 256/pbrt:pixelSamples = $SPP/" "$here/skin.usda" > "$here/.skin_render.usda"
PUNKRAY_DEVICE=${PUNKRAY_DEVICE:-gpu} $HUSK -V1 -R HdPunkRayRendererPlugin -s /Render/skin \
    -o "$here/skin.exr" "$here/.skin_render.usda"
$HYTHON "$here/../exr2png.py" "$here/skin.exr" "$here/skin.png"
rm -f "$here/skin.exr" "$here/.skin_render.usda"
