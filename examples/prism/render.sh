#!/bin/bash
# Renders the prism showcase: the spectrum on the screen (close-up and
# overview, BDPT: the light reaches the screen only through the prism) and
# the view back through the prism at a lit slit (volpath).
#
#   examples/prism/render.sh            (needs husk with Punk Ray: rez env houdini-22 hdpbrt)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
scene=$here/../../tests/spectral/prism
HUSK=${HUSK:-"rez env houdini-22 hdpbrt -- husk"}
HYTHON=${HYTHON:-"rez env houdini-22 -- hython"}
python3 "$scene/make_prism_usd.py"
render() {  # settings, usd, name
    $HUSK -V1 -R HdPunkRayRendererPlugin -s "/Render/$1" -o "$here/$3.exr" "$scene/$2"
    $HYTHON "$here/../exr2png.py" "$here/$3.exr" "$here/$3.png"
    rm -f "$here/$3.exr"
}
render projection prism_dispersion.usda prism_projection
render overview prism_dispersion.usda prism_overview
render through_prism prism_through_prism.usda prism_through
