#!/bin/bash
# Renders the light linking showcase (examples/linking/linking.png): base.usda
# (every light lights everything, left) and linked.usda (the same scene plus a
# layer of light and shadow links, right). GPU by default (PUNKRAY_DEVICE=cpu);
# 1024 spp.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
HYTHON=${HYTHON:-"rez env houdini-22 -- hython"}
HUSK=${HUSK:-"rez env houdini-22 hdpbrt -- husk"}
SPP=${SPP:-1024}
$HYTHON "$here/make_linking.py"
sed "s/pbrt:pixelSamples = 256/pbrt:pixelSamples = $SPP/" "$here/base.usda" > "$here/.render_base.usda"
sed "s#@./base.usda@#@./.render_base.usda@#" "$here/linked.usda" > "$here/.render_linked.usda"
for v in base linked; do
    PUNKRAY_DEVICE=${PUNKRAY_DEVICE:-gpu} $HUSK -V1 -R HdPunkRayRendererPlugin -s /Render/shot \
        -o "$here/.$v.exr" "$here/.render_$v.usda"
done
$HYTHON -c "
import sys, numpy as np, OpenImageIO as oiio
d = sys.argv[1]
a = [oiio.ImageInput.open('%s/.%s.exr' % (d, v)).read_image(oiio.FLOAT)[..., :3] for v in ('base', 'linked')]
oiio.ImageBuf(np.ascontiguousarray(np.concatenate(a, 1))).write(d + '/.linking.exr')
" "$here"
$HYTHON "$here/../exr2png.py" --input-space rec709 "$here/.linking.exr" "$here/linking.png"
rm -f "$here"/.*.exr "$here"/.render_*.usda
