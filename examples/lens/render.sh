#!/bin/bash
# Renders the lens and bokeh showcase (examples/lens/lens.png): thin lens f/2
# (top left), the double-Gauss f/2 (top right), the same lens at f/2.8 with a
# pentagon (bottom left) and a star aperture (bottom right). Converts the lens
# prescription (dgauss50.csv) to pbrt's lens format first. GPU by default
# (PUNKRAY_DEVICE=cpu); 1024 spp.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
HYTHON=${HYTHON:-"rez env houdini-22 -- hython"}
HUSK=${HUSK:-"rez env houdini-22 hdpbrt -- husk"}
SPP=${SPP:-1024}
python3 "$here/../../tools/lens/prescription2pbrt.py" "$here/dgauss50.csv" -o "$here/dgauss50.dat" \
    --film-diagonal 43.27
$HYTHON "$here/make_lens.py"
sed "s/pbrt:pixelSamples = 256/pbrt:pixelSamples = $SPP/" "$here/lens.usda" > "$here/.render.usda"
for c in thin dgauss pentagon star; do
    PUNKRAY_DEVICE=${PUNKRAY_DEVICE:-gpu} $HUSK -V1 -R HdPunkRayRendererPlugin -s /Render/$c \
        -o "$here/.$c.exr" "$here/.render.usda"
done
$HYTHON -c "
import sys, numpy as np, OpenImageIO as oiio
d = sys.argv[1]
a = [oiio.ImageInput.open('%s/.%s.exr' % (d, c)).read_image(oiio.FLOAT)[..., :3]
     for c in ('thin', 'dgauss', 'pentagon', 'star')]
img = np.concatenate([np.concatenate(a[:2], 1), np.concatenate(a[2:], 1)], 0)
oiio.ImageBuf(np.ascontiguousarray(img)).write(d + '/.lens.exr')
" "$here"
$HYTHON "$here/../exr2png.py" --input-space rec709 "$here/.lens.exr" "$here/lens.png"
rm -f "$here"/.*.exr "$here/.render.usda"
