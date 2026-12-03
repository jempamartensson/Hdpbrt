#!/bin/bash
# GPUPLAN L16: render limits and checkpoints.
#   tests/limits/run.sh            (PBRT, PBRT_HIP, HUSK override the binaries; GPU=0 skips the GPU)
# pbrt level: a render split at a checkpoint and continued equals one rendered at once
# (bit-identical: volpath, CPU wavefront, BDPT, GPU), a job killed mid-render continues
# from its interval checkpoint, a changed scene hash starts over, a time limit stops and
# counts over sessions. husk level: the same through the delegate (Render Settings
# pbrt:checkpoint / pbrt:timeLimit), the scene hash stable across sessions, an edited
# scene refused, and the EXR metadata (punkray:limits).
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
PBRT=${PBRT:-$root/build/pbrt/punkray}
PBRT_HIP=${PBRT_HIP:-$root/build/pbrt-hip/punkray-hip}
HUSK=${HUSK:-"rez env houdini-22 hdpbrt -- husk"}
HYTHON=${HYTHON:-"rez env houdini-22 -- hython"}
GPU=${GPU:-1}
out=${OUT:-$(mktemp -d)}
mkdir -p "$out" && cd "$out" || exit 1
fail=0
check() { if "$@"; then echo "PASS  $name"; else echo "FAIL  $name"; fail=1; fi; }
# mk integrator out checkpoint resume spp [timelimit] [hash]
mk() { sed "s#INTEGRATOR#$1#;s#OUT#$2#;s#CKPT#$3#;s#RESUME#$4#;s#SPP#$5#;s#TL#${6:-0}#;s#HASH#${7:-h1}#" \
       "$here/scene.pbrt.in" > "$2.pbrt"; }
split() {  # label integrator binary [flags]
    local l=$1 integ=$2 bin=$3; shift 3
    rm -f $l.ckpt $l-ref.ckpt
    mk $integ $l-ref.pfm $l-ref.ckpt false 64; $bin --quiet "$@" $l-ref.pfm.pbrt >/dev/null 2>&1
    mk $integ $l-a.pfm $l.ckpt false 32;      $bin --quiet "$@" $l-a.pfm.pbrt >/dev/null 2>&1
    mk $integ $l-b.pfm $l.ckpt true 64;       $bin --quiet "$@" $l-b.pfm.pbrt >/dev/null 2>&1
    name="$l: 32 spp + resume to 64 == 64 spp"; check cmp -s $l-ref.pfm $l-b.pfm
}
split volpath volpath "$PBRT"
split wavefront volpath "$PBRT" --wavefront
split bdpt bdpt "$PBRT"
[ "$GPU" = 1 ] && split gpu volpath "$PBRT_HIP" --gpu

# Killed job: interval checkpoint every second, kill -9, continue.
rm -f k.ckpt
mk volpath k.pfm k.ckpt false 2000
sed -i 's#"float punkraytimelimit"#"float punkraycheckpointinterval" 1 "float punkraytimelimit"#' k.pfm.pbrt
"$PBRT" --quiet k.pfm.pbrt >/dev/null 2>&1 & pid=$!; sleep 3.5; kill -9 $pid; wait $pid 2>/dev/null
mk volpath k2.pfm k.ckpt true 2000; "$PBRT" k2.pfm.pbrt > k2.log 2>&1
mk volpath kref.pfm kref.ckpt false 2000; "$PBRT" --quiet kref.pfm.pbrt >/dev/null 2>&1
name="killed job continues from its interval checkpoint"
check grep -q "resumed k.ckpt at [1-9]" k2.log
name="... and ends equal to an uninterrupted render"; check cmp -s k2.pfm kref.pfm

# Changed scene hash: starts over.
mk volpath c.pfm volpath.ckpt true 96 0 h2; "$PBRT" c.pfm.pbrt > c.log 2>&1
name="changed scene: checkpoint not used"; check grep -q "not used (the scene changed)" c.log

# Time limit over two sessions.
rm -f t.ckpt
mk volpath t.pfm t.ckpt false 65536 2; "$PBRT" t.pfm.pbrt > t.log 2>&1
mk volpath t2.pfm t.ckpt true 65536 4; "$PBRT" t2.pfm.pbrt > t2.log 2>&1
name="time limit stops the first session"; check grep -q "stopped by time limit; this session [12]\.[0-9] s" t.log
name="time limit counts over sessions"; check grep -q "total [34]\.[0-9] s, .* over 2 sessions" t2.log

# husk.
scene=$root/hdPbrt/tests/cycles_scene.usda
layer() {  # name spp checkpoint-stem timelimit [sun intensity]
    cat > $1.usda <<EOL
#usda 1.0
(
    subLayers = [@$scene@]
)
over "World"
{
    over "sun"
    {
        float inputs:intensity = ${5:-1}
    }
}
def Scope "Render"
{
    def RenderSettings "r"
    {
        rel camera = </World/cam>
        int2 resolution = (160, 120)
        int pbrt:pixelSamples = $2
        string pbrt:checkpoint = "$out/$3.\$F4.prc"
        float pbrt:timeLimit = $4
        string pbrt:device = "$([ "$GPU" = 1 ] && echo gpu || echo cpu)"
    }
}
EOL
}
husk() { $HUSK -R HdPunkRayRendererPlugin -s /Render/r -f 7 -o "$out/$1.exr" "$1.usda" > "$1.log" 2>&1; }
rm -f *.prc
layer hfull 64 hfull 0; husk hfull
layer hhalf 32 hsplit 0; husk hhalf
layer hrest 64 hsplit 0; husk hrest
layer hedit 64 hsplit 0 2; husk hedit
$HYTHON - "$out" > husk_check.txt 2>&1 <<'PY'
import sys, OpenImageIO as oiio, numpy as np
d = sys.argv[1]
def read(n):
    i = oiio.ImageInput.open('%s/%s.exr' % (d, n))
    return i.read_image(oiio.FLOAT), i.spec().get_string_attribute('punkray:limits')
full, _ = read('hfull'); rest, rl = read('hrest'); edit, el = read('hedit')
print('equal', np.array_equal(full, rest))
print('resumed', 'resumed' in rl and 'at 32 spp' in rl)
print('refused', 'not used (the scene changed)' in el)
PY
name="husk: 32 spp + resume to 64 == 64 spp"; check grep -q "equal True" husk_check.txt
name="husk: EXR metadata says it resumed"; check grep -q "resumed True" husk_check.txt
name="husk: edited scene starts over"; check grep -q "refused True" husk_check.txt

echo "work dir: $out"
exit $fail
