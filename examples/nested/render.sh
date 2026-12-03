#!/bin/bash
# Renders the nested dielectrics showcase (examples/nested/nested.png): the same
# glass of whisky on the rocks with dielectric priorities (left) and without
# (right). Each is its own render (one priority in a scene gives every glass the
# default), put side by side. GPU by default (PUNKRAY_DEVICE=cpu); 1024 spp.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
HFS=${HFS:-/opt/hfs22.0.508}
HYTHON=${HYTHON:-"rez env houdini-22 -- hython"}
HUSK=${HUSK:-"rez env houdini-22 hdpbrt -- husk"}
ICONVERT=${ICONVERT:-"rez env houdini-22 -- iconvert"}
SPP=${SPP:-1024}
[ -f "$here/garage.exr" ] || $ICONVERT "$HFS/houdini/pic/hdri/HDRIHaven_skylit_garage_2k.rat" "$here/garage.exr"
$HYTHON "$here/make_nested.py"
for v in on off; do
    sed "s/pbrt:pixelSamples = 256/pbrt:pixelSamples = $SPP/" "$here/nested_$v.usda" > "$here/.render_$v.usda"
    PUNKRAY_DEVICE=${PUNKRAY_DEVICE:-gpu} $HUSK -V1 -R HdPunkRayRendererPlugin -s /Render/nested \
        -o "$here/.nested_$v.exr" "$here/.render_$v.usda"
done
$HYTHON -c "
import sys, numpy as np, OpenImageIO as oiio
a = [oiio.ImageInput.open(f).read_image(oiio.FLOAT)[..., :3] for f in sys.argv[1:3]]
oiio.ImageBuf(np.ascontiguousarray(np.concatenate(a, 1))).write(sys.argv[3])
" "$here/.nested_on.exr" "$here/.nested_off.exr" "$here/.nested.exr"
$HYTHON "$here/../exr2png.py" --input-space rec709 "$here/.nested.exr" "$here/nested.png"
rm -f "$here"/.nested*.exr "$here"/.render_*.usda
