# Shader balls: a material library

Houdini's Shader Ball, twelve times, each with one OpenPBR material, plus a small one in front
with a measured reflectance spectrum. One HDRI dome and a soft key light everything.

![Material library](shaderballs.png)

| | | | |
|---|---|---|---|
| **gold** | **copper** | **satin aluminium** | **chrome** |
| **glossy plastic** | **rough plastic** | **car paint** | **velvet** |
| **clear glass** | **frosted glass** | **blue glass** | **skin** |

Front, small: **a spectral dye**.

| Material | What's set (OpenPBR) | What it exercises |
|---|---|---|
| Gold, copper | `base_metalness` 1, `base_color` = F0, `specular_color` = edge tint | the F82-tint metal model |
| Satin aluminium | metal, `specular_roughness` 0.35 | rough GGX metal (anisotropy isn't translated yet, so no brushed metal) |
| Chrome | metal, roughness 0.02 | near-mirror reflection |
| Glossy / rough plastic | dielectric base, roughness 0.08 / 0.6 | the layered specular over diffuse (energy-conserving at every roughness) |
| Car paint | dark red metal under `coat_weight` 1, `coat_roughness` 0.02 | the clear coat over metal, coat darkening |
| Velvet | `fuzz_weight` 1, pink `fuzz_color` over a dark base | OpenPBR fuzz (sheen) on top |
| Clear / frosted glass | `transmission_weight` 1, IOR 1.5, roughness 0 / 0.3 | refraction; rough transmission with multiple-scattering compensation |
| Blue glass | `transmission_color` at `transmission_depth` 5 cm | Beer-Lambert absorption: thicker parts are deeper blue |
| Skin | `subsurface_weight` 1, radius 4 mm scaled per channel | the random-walk subsurface |
| Spectral dye | `pbrt:reflectanceSpectrum` = `dye.csv` | a reflectance given by wavelength, not RGB |

The dye's spectrum (written by `make_shaderballs.py`) has a narrow blue band and a red step: a
magenta that RGB colours can only approximate. Punk Ray uses the spectrum as given; under other
lights or cameras it behaves as the real dye would (see the camera sensors example).

The scene doubles as a regression image for the material translation: a change that shifts a
material shows up as a changed ball.

## The scene

- Balls: `$HFS/houdini/usd/assets/shaderball` referenced in place (0.5 m tall), each material
  bound with `strongerThanDescendants` to the ball's `Geometry/PreviewSurface` mesh. The core and
  stand keep the asset's neutral materials.
- Light: Houdini's `HDRIHaven_skylit_garage_2k` (CC0; `render.sh` converts the `.rat` to
  `garage.exr`) and a 2 × 1.2 m rect light front left.
- Camera: 50 mm, 1600×900. Render Settings `/Render/shaderballs`, `pbrt:maxDepth` 24 (glass).

## Rendering

```bash
examples/shaderballs/render.sh   # writes shaderballs.png (GPU, 1024 spp; SPP=..., PUNKRAY_DEVICE=cpu)
```

To add a material: append to `LIBRARY` in `make_shaderballs.py` (the grid grows by rows of four).
