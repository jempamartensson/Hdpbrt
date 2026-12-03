#!/bin/bash
# Renders the displacement x motion blur showcase (examples/displacement/rock.png):
# top row with pbrt:displacement off (the bare subdivided cage), bottom row on;
# in each, a still rock (left) and a tumbling one (right, motion blurred).
# GPU by default (PUNKRAY_DEVICE=cpu); 1024 spp.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
HYTHON=${HYTHON:-"rez env houdini-22 -- hython"}
HUSK=${HUSK:-"rez env houdini-22 hdpbrt -- husk"}
SPP=${SPP:-1024}
$HYTHON "$here/make_rock.py"
sed "s/pbrt:pixelSamples = 256/pbrt:pixelSamples = $SPP/" "$here/rock.usda" > "$here/.render.usda"
for v in off on; do
    PUNKRAY_DEVICE=${PUNKRAY_DEVICE:-gpu} $HUSK -V1 -R HdPunkRayRendererPlugin -s /Render/$v \
        -o "$here/.rock_$v.exr" "$here/.render.usda"
done
$HYTHON -c "
import sys, numpy as np, OpenImageIO as oiio
a = [oiio.ImageInput.open(f).read_image(oiio.FLOAT)[..., :3] for f in sys.argv[1:3]]
oiio.ImageBuf(np.ascontiguousarray(np.concatenate(a, 0))).write(sys.argv[3])
" "$here/.rock_off.exr" "$here/.rock_on.exr" "$here/.rock.exr"
$HYTHON "$here/../exr2png.py" --input-space rec709 "$here/.rock.exr" "$here/rock.png"
rm -f "$here"/.rock*.exr "$here/.render.usda"
