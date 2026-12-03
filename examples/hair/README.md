# Curves and hair: MaterialX's Chiang hair BSDF

Five locks of hair hang from a metal bar. Each has 600 wavy strands and its own MaterialX hair
material. The strands are cubic B-spline curves 0.3 mm wide, about four times as thick as real
hair, so that each strand covers about a pixel. Left to right: blond, red, brown, black, and a
dyed blue lock. A warm key light comes from the front left, a cold rim light from behind, and a
dim dome fills in.

![Five locks: blond, red, brown, black, blue](hair.png)

What to look for:
- **White and coloured sheen:** stray strands at the edges catch a white glint (light reflected
  off the cuticle, the R lobe). The body of each lock glows in its own colour: light that went
  into the fibres and came back out (the TRT lobe) or passed through them (TT).
- **Light through the hair:** the cold rim light from behind passes through the blond and blue
  locks (the TT lobe), so they glow where they're thin. The dark brown and black locks absorb it.
- **Colour comes from absorption:** the hair colours aren't painted on. They come from how much
  melanin absorbs inside the fibre: light that crosses many fibres (deep inside a lock) is more
  saturated than light reflected off one. The red lock's redness (pheomelanin) reads as ginger.

## How it works

Punk Ray maps MaterialX's `chiang_hair_bsdf` (MaterialX 1.39, in Houdini 22's pbrlib) to pbrt's
hair BSDF. Both implement the same model (Chiang et al. 2016). pbrt's version is extended so that
it takes MaterialX's per-lobe roughness and tints (pbrt patch 83). The helper nodes are evaluated
when their inputs are constants:

| Node | Gives |
|---|---|
| `chiang_hair_roughness` (longitudinal, azimuthal) | the three lobes' roughness |
| `deon_hair_absorption_from_melanin` (concentration, redness) | the absorption inside the fibre |
| `chiang_hair_absorption_from_color` | absorption that gives a chosen colour (the blue lock) |

| Lock | Absorption |
|---|---|
| blond | melanin 0.15 |
| red | melanin 0.4, redness 1.0 |
| brown | melanin 0.6, redness 0.3 |
| black | melanin 0.95 |
| blue | from colour (0.15, 0.3, 0.75) |

All locks: longitudinal roughness 0.12, azimuthal 0.25, cuticle angle 0.47 (about 5° of tilt).

The model conserves energy: absorption-free hair under a white dome reads 1.000
(`tests/shading/hair.py --furnace`, on the CPU, the CPU wavefront integrator and the GPU).

## Limits

- Inputs of the hair BSDF must be constants (or the helper nodes with constant inputs). A
  texture or primvar driving melanin isn't translated yet.
- The hair BSDF needs pbrt's own curves: it takes the ray's offset across the fibre from the
  curve's v coordinate. Curves rendered as tube meshes (`pbrt:curveTessellate`, or a displacing
  material) aren't handled yet and shade wrongly with it.
- Karma 22.0.508 renders this material much darker: in the same white-furnace test it reads 0.02
  where it should read 1. Karma isn't used as the reference here.

## The scene

- `make_hair.py` (hython) writes `hair.usda`: five `BasisCurves` prims (cubic, bspline; each
  strand starts at a tripled point so it begins at its root), the bar (a metal OpenPBR
  cylinder), a dark wall, the lights and the camera.

## Rendering

```bash
examples/hair/render.sh   # writes hair.png (GPU, 1024 spp, about 30 minutes; SPP=..., PUNKRAY_DEVICE=cpu)
```
