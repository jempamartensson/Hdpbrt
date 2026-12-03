#!/bin/bash
# Renders the infrared showcase (examples/infrared/infrared.png): the same garden
# through a CIE (visible) camera, an 850 nm black-and-white infrared camera and
# a false-colour infrared camera, side by side. GPU by default
# (PUNKRAY_DEVICE=cpu); 1024 spp.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
HYTHON=${HYTHON:-"rez env houdini-22 -- hython"}
HUSK=${HUSK:-"rez env houdini-22 hdpbrt -- husk"}
SPP=${SPP:-1024}
$HYTHON "$here/make_infrared.py"
sed "s/pbrt:pixelSamples = 256/pbrt:pixelSamples = $SPP/" "$here/infrared.usda" > "$here/.render.usda"
for v in visible ir_mono ir_false; do
    PUNKRAY_DEVICE=${PUNKRAY_DEVICE:-gpu} $HUSK -V1 -R HdPunkRayRendererPlugin -s /Render/$v \
        -o "$here/.ir_$v.exr" "$here/.render.usda"
done
$HYTHON -c "
import sys, numpy as np, OpenImageIO as oiio
a = [oiio.ImageInput.open(f).read_image(oiio.FLOAT)[..., :3] for f in sys.argv[1:4]]
oiio.ImageBuf(np.ascontiguousarray(np.concatenate(a, 1))).write(sys.argv[4])
" "$here/.ir_visible.exr" "$here/.ir_ir_mono.exr" "$here/.ir_ir_false.exr" "$here/.ir.exr"
$HYTHON "$here/../exr2png.py" --input-space rec709 "$here/.ir.exr" "$here/infrared.png"
rm -f "$here"/.ir*.exr "$here/.render.usda"
