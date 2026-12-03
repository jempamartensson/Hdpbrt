# Volumes: a cloud and a fire

Left: Houdini's sample cloud in a low afternoon sun. Right: a small Pyro simulation rendered with
the Karma Pyro Shader at night: the fire is the only real light, and it lights its own smoke and
the ground.

![Cloud (left) and fire (right)](volumes.png)

## The cloud

- **Data:** `$HFS/houdini/usd/scenes/noise_sampler/cloud.vdb` (a `density` grid, about 1.5 m
  across), referenced in place from the Houdini install by a USD `Volume` prim.
- **Material:** none. Volumes without a pyro shader use the render settings
  `pbrt:volumeDensity` (1 here) and `pbrt:volumeAlbedo` (0.99: almost no absorption, as in
  water droplets).
- **What it shows:** multiple scattering. The cloud is optically thick (density up to 25 per
  metre), so light bounces many times inside before it gets out. That's why it's white and
  soft rather than grey and hard-edged, and why the side away from the sun still glows. It needs
  long paths: `pbrt:maxDepth` 64 (each scattering event is a bounce).
- **Light:** a 3800 K sun 15° up from the front left, and a dim blue sky.
- Scattering is isotropic (no forward-scattering phase function for plain volumes yet), so
  there's no strong silver lining when the sun is behind the cloud.

## The fire

- **Data:** `make_volumes.py` runs a small simulation with Houdini's SOP Pyro Solver: a squashed
  sphere, half under the ground (a fire bed), emitting smoke (`density`) and heat (`temperature`), 1.5 s at 1.5 cm voxels with
  disturbance, turbulence and shredding, about 20 s to simulate. Frame 36 is written to
  `pyro.vdb` (density and temperature only).
- **Material:** the Karma Pyro Shader (`kma_pyroshader`), exported from Houdini to
  `pyro_mat.usda` and overridden in `pyro.usda`:

  | Input | Value | |
  |---|---|---|
  | `enablefire` | 1 | fire from the temperature field |
  | `firecolormode` | 1 (blackbody) | colour from the temperature as a black body |
  | `fireintscale` | 3 | fire brightness |
  | `densityscale`, `smokecolor` | 4, grey 0.5 | thicker smoke so it shows |

  Punk Ray reads the shader's parameters and turns them into its own volume: smoke that absorbs
  and scatters, and fire that emits. Its blackbody colours follow Karma's own table.
- **Light:** the fire, plus a dim blue moon and sky so the smoke's outline shows. The glow on the
  ground and the red underside of the smoke come from the fire's emission.

## Rendering

```bash
examples/volumes/render.sh   # runs the sim, writes volumes.png (GPU, 1024 spp per view; SPP=..., PUNKRAY_DEVICE=cpu)
```

Both scenes render on the CPU and the GPU (volumes go to the GPU as NanoVDB). Render Settings:
`/Render/cloud` in `cloud.usda`, `/Render/pyro` in `pyro.usda`.
