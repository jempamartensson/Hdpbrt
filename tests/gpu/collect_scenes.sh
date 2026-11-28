#!/bin/bash
# Collect pbrt scenes for the backend comparison (compare_backends.py,
# GPUPLAN.md section 4): hdPbrt writes each USD test scene as a .pbrt (kept
# with HDPBRT_KEEP_TMP, PLYs and textures beside it), plus the pbrt-only
# scenes of tests/instanced_lights.
#
#   OUT=<work dir> [SUITE=<typhoon-test-suite>] tests/gpu/collect_scenes.sh
#
# Writes $OUT/scenes/<name>/... and $OUT/scenes.txt ("name path" per line).
# HYTHON as elsewhere (default "rez env houdini-22 hdpbrt -- hython"). With
# SUITE, the Typhoon material fixtures (pbr, open_pbr, standard_surface) are
# included too.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
tests=$(cd "$here/.." && pwd)
: "${OUT:?}"
HYTHON=${HYTHON:-"rez env houdini-22 hdpbrt -- hython"}
mkdir -p "$OUT/scenes" "$OUT/gen"
list="$OUT/scenes.txt"
: > "$list"

# One USD scene -> its last written pbrt scene. $1 name, $2 usda, $3 "rs"
# (RenderSettings: render_hdpbrt.py) or "cam" (render_settings.py, /World/cam).
collect() {
  local name=$1 usd=$2 mode=$3
  local dir="$OUT/scenes/$name"
  rm -rf "$dir"; mkdir -p "$dir"
  if [ "$mode" = rs ]; then
    HDPBRT_KEEP_TMP=1 HDPBRT_TMPDIR="$dir" $HYTHON "$tests/typhoon/render_hdpbrt.py" "$usd" 1:1 \
      "$dir/img" pbrt:maxDepth=16 pbrt:pixelSamples=1 > "$dir/collect.log" 2>&1
  else
    HDPBRT_KEEP_TMP=1 HDPBRT_TMPDIR="$dir" $HYTHON "$tests/render_settings.py" "$dir/img.png" "$usd" 1 \
      pbrt:pixelSamples=1 > "$dir/collect.log" 2>&1
  fi
  local scene
  scene=$(ls -t $(find "$dir" -name 'scene_*.pbrt') 2>/dev/null | head -1)
  if [ -n "$scene" ]; then echo "$name $scene" >> "$list"; else echo "no scene: $name"; fi
}

for usd in "$tests"/*.usda; do
  name=$(basename "${usd%.usda}")
  if grep -q "RenderSettings" "$usd"; then collect "$name" "$usd" rs; else collect "$name" "$usd" cam; fi
done
collect ir_scene "$tests/spectral/ir_scene.usda" cam
collect ir_scene_infrared "$tests/spectral/ir_scene_infrared.usda" cam

# Generated scenes (primvars, material inputs, instancing, displacement).
gen="$OUT/gen"
$HYTHON "$tests/primvars/make_primvar_scene.py" "$gen" > /dev/null
$HYTHON "$tests/primvars/make_curve_point_scene.py" "$gen" > /dev/null
$HYTHON "$tests/primvars/make_inputs_scene.py" "$gen" > /dev/null
$HYTHON "$tests/primvars/make_instance_primvars_scene.py" "$gen" > /dev/null
$HYTHON "$tests/instanced_lights/make_instanced_lights_scene.py" "$gen" 100 > /dev/null
$HYTHON "$tests/displacement/make_displacement_scene.py" "$gen" "$(command -v imgtool || echo imgtool)" > /dev/null 2>&1
$HYTHON "$tests/displacement/make_procedural_scene.py" "$gen" "$(command -v imgtool || echo imgtool)" > /dev/null 2>&1
$HYTHON "$tests/displacement/make_primvar_motion_scene.py" "$gen" > /dev/null 2>&1
for s in primvars curves_points inputs_pv instance_primvars instanced_lights_100 displacement \
         procedural primvar_motion; do
  [ -f "$gen/$s.usda" ] && collect "gen_$s" "$gen/$s.usda" rs || echo "not generated: $s"
done

# Typhoon material fixtures.
if [ -n "${SUITE:-}" ]; then
  for g in pbr open_pbr standard_surface; do
    for usd in "$SUITE"/materials/$g/*.usda; do
      collect "mat_${g}--$(basename "${usd%.usda}")" "$usd" rs
    done
  done
fi

# pbrt-only scenes.
python3 "$tests/instanced_lights/make_pbrt_scenes.py" "$OUT/scenes/pbrt_instlights" > /dev/null
for s in inst inst2 moving2 movingN pvinst; do
  echo "pbrt_$s $OUT/scenes/pbrt_instlights/$s.pbrt" >> "$list"
done
echo "$(wc -l < "$list") scenes in $list"
