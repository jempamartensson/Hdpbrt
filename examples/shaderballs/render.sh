#!/bin/bash
# Renders the shader ball material library (examples/shaderballs/shaderballs.png).
# Converts Houdini's skylit_garage HDRI (CC0) from the install's .rat first.
# GPU by default (PUNKRAY_DEVICE=cpu); 1024 spp.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
HFS=${HFS:-/opt/hfs22.0.508}
HYTHON=${HYTHON:-"rez env houdini-22 -- hython"}
HUSK=${HUSK:-"rez env houdini-22 hdpbrt -- husk"}
ICONVERT=${ICONVERT:-"rez env houdini-22 -- iconvert"}
SPP=${SPP:-1024}
[ -f "$here/garage.exr" ] || $ICONVERT "$HFS/houdini/pic/hdri/HDRIHaven_skylit_garage_2k.rat" "$here/garage.exr"
$HYTHON "$here/make_shaderballs.py"
sed "s/pbrt:pixelSamples = 256/pbrt:pixelSamples = $SPP/" "$here/shaderballs.usda" > "$here/.render.usda"
PUNKRAY_DEVICE=${PUNKRAY_DEVICE:-gpu} $HUSK -V1 -R HdPunkRayRendererPlugin -s /Render/shaderballs \
    -o "$here/.shaderballs.exr" "$here/.render.usda"
$HYTHON "$here/../exr2png.py" "$here/.shaderballs.exr" "$here/shaderballs.png"
rm -f "$here/.shaderballs.exr" "$here/.render.usda"
