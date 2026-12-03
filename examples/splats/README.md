# Gaussian splats: a capture with CG mixed in

A 3D Gaussian splat capture (here a synthetic stand-in: a painted wall and a shrub) with CG
objects placed in it: a ground, a chrome ball, a glass ball and a red cube.

![Splats with CG](splats.png)

What to look for:
- **Splats in CG reflections and refractions.** The chrome ball reflects the shrub, and the
  glass ball shows the wall upside down. Splats are part of the ray-traced scene, not composited
  over it.
- **Splats casting shadows on CG.** The shrub shadows the CG ground under the sun.
- **CG in front of and behind splats** sorts correctly per pixel, with no depth layers to manage.

## How it works

The capture is a USD `ParticleField3DGaussianSplat` prim (UsdVol: positions, orientations,
scales, opacities, spherical-harmonics radiance). Punk Ray traces each splat as a 3D Gaussian:
a ray accepts it with probability min(0.99, opacity × the Gaussian's falloff along the ray),
picked at random per ray. On acceptance the ray picks up the splat's captured radiance (its
spherical harmonics in the ray's direction) and stops, as a camera would see it. Shadow rays
are blocked the same way, so splats cast shadows.

Splats are **seen, not lit**: their colour is the light captured with them. The scene's lights
light the CG only. The render setting `pbrt:splatIntensity` scales all splat radiance, to
match a capture's exposure to the CG lighting.

## Swapping in a real capture

The splats live in their own layer, `capture.usda`; `splats.usda` sublayers it and holds
everything else under `/World/cg`. To use a real capture, convert it to a USD splat prim (any
converter that writes `ParticleField3DGaussianSplat` from a 3DGS `.ply`) and either save it as `capture.usda` at `/World/capture` or
change the sublayer path in `splats.usda`. Then move the CG and the camera to suit.

The synthetic capture is made in `make_splats.py`: 44,000 flat splats for the wall (a sunset
painting) and 9,000 small ellipsoids for the shrub, SH degree 0 (one colour per splat).

## Rendering

```bash
examples/splats/render.sh   # writes capture.usda, splats.usda and splats.png (GPU, 1024 spp; SPP=..., PUNKRAY_DEVICE=cpu)
```
