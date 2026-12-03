#!/bin/bash
# Renders the volumes showcase (examples/volumes/volumes.png): Houdini's sample
# cloud in a low sun (left) and a small Pyro sim with the Karma Pyro Shader at
# night (right). make_volumes.py runs the sim (about 20 s) and exports the
# shader first. GPU by default (PUNKRAY_DEVICE=cpu); 1024 spp.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
HYTHON=${HYTHON:-"rez env houdini-22 -- hython"}
HUSK=${HUSK:-"rez env houdini-22 hdpbrt -- husk"}
SPP=${SPP:-1024}
$HYTHON "$here/make_volumes.py"
for v in cloud pyro; do
    sed "s/pbrt:pixelSamples = 256/pbrt:pixelSamples = $SPP/" "$here/$v.usda" > "$here/.render_$v.usda"
    PUNKRAY_DEVICE=${PUNKRAY_DEVICE:-gpu} $HUSK -V1 -R HdPunkRayRendererPlugin -s /Render/$v \
        -o "$here/.$v.exr" "$here/.render_$v.usda"
done
$HYTHON -c "
import sys, numpy as np, OpenImageIO as oiio
a = [oiio.ImageInput.open(f).read_image(oiio.FLOAT)[..., :3] for f in sys.argv[1:3]]
oiio.ImageBuf(np.ascontiguousarray(np.concatenate(a, 1))).write(sys.argv[3])
" "$here/.cloud.exr" "$here/.pyro.exr" "$here/.volumes.exr"
$HYTHON "$here/../exr2png.py" --input-space rec709 "$here/.volumes.exr" "$here/volumes.png"
rm -f "$here"/.cloud.exr "$here"/.pyro.exr "$here"/.volumes.exr "$here"/.render_*.usda
