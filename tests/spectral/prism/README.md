# Prism dispersion demo

White light through a slit and a dense-flint glass prism, like the classic school experiment.
It tests hdPbrt's dispersion (patch 24: OpenPBR `transmission_dispersion_abbe_number` turned into
a spectral IOR, traced at the hero wavelength).

![expected](expected_spectrum_on_screen.png)

*Expected result on the screen, from a spectral ray trace of this scene's exact geometry (not a
hdPbrt render): 380–730 nm spread over about 11 cm, blue spread wider than red.*

## The scene (`prism_dispersion.usda`, metres, Y up)

| Prim | What |
|---|---|
| `/World/geo/prism` | Equilateral prism, 6 cm sides, 10 cm tall, vertical edges. Glass: OpenPBR, `specular_ior` 1.785, Abbe 25.8 (SF11-like dense flint). Rotated −30° so 550 nm passes at about minimum deviation (67.7°) |
| `/World/geo/slit_card` | Black card with a 1.5 × 40 mm vertical slit, 15 cm before the prism |
| `/World/lights/spot` | Point light 40 cm behind the slit, aimed at it (UsdLux shaping cone 4°) |
| `/World/geo/screen` | White matte screen, 50 × 30 cm, 0.6 m from the prism, facing it |
| `/World/lights/dome` | Very dim fill, so the prism and card are just visible |
| `/World/lights/slit_strip` | Lit 4 × 60 mm slit, used only in the `through_prism` setup |
| `/World/cam` | Active camera; changes with the variant |
| `/World/cams/*` | `screen_cam` (spectrum close-up), `overview_cam` (prism plus screen), `peek_cam`, `top_cam` |

**Variant set `setup`:**
- **`projection`** (default): the spectrum projected on the screen. Render Settings
  `/Render/projection` (close-up) or `/Render/overview`.
- **`through_prism`**: looking back through the prism at a lit slit, which shows up as a rainbow
  strip. Render Settings `/Render/through_prism`. `prism_through_prism.usda` is the same scene
  with this variant selected, for scripts that can't choose variants.

## Integrator: important

- **`projection` needs `pbrt:integrator = bdpt`.** The screen is lit through glass by a point
  light. A camera path (volpath) can never find a point light by refracting through glass, so the
  screen would stay dark. BDPT traces from the light too, through the slit and the prism to the
  screen, which is exactly this effect. It's CPU only. Expect colour noise from dispersion (each
  path carries one wavelength after the glass); about 2048 spp cleans it up.
- **`through_prism` works with volpath and on the GPU,** because the camera sees the lit strip
  directly through the glass.
- hdPbrt's extras (depth/ID AOVs, light linking) are implemented in volpath and wavefront. In
  BDPT, only the beauty image is meaningful.

## Rendering

**Houdini (Solaris):**
1. Sublayer LOP → `prism_dispersion.usda`.
2. Optionally a Set Variant LOP: `/World`, variant set `setup`.
3. In the viewport: hdPbrt, camera `/World/cam`, Render Settings `/Render/projection`. The
   integrator, spp and max depth come from that prim.

**Script** (hython, from the hdPbrt repo root):
```bash
hython tests/render_settings.py prism.png tests/spectral/prism/prism_dispersion.usda 1 \
    pbrt:integrator=bdpt pbrt:pixelSamples=2048 pbrt:maxDepth=8
hython tests/render_settings.py prism_peek.png tests/spectral/prism/prism_through_prism.usda 1 \
    pbrt:pixelSamples=512 pbrt:maxDepth=8
```

**Blender:** USD import doesn't bring in MaterialX/OpenPBR materials, so the glass arrives
without dispersion. Re-create it as a Principled BSDF: transmission 1, IOR 1.785, roughness 0,
and dispersion if the hdPbrt add-on maps Principled's Dispersion input. Houdini is the more
direct route.

## Changing it

- **Brightness:** `/World/lights/spot` `inputs:intensity` (100) and `inputs:exposure` (-4.5).
- **Glass, slit size, screen distance:** edit `prism_optics.py` (`nd`, `V`, prism size) and
  `make_prism_usd.py` (`D_SCREEN`, slit `sw`/`sh`, and the material's `specular_ior` /
  `transmission_dispersion_abbe_number`, which must match `nd`, `V`). Then:
  ```bash
  python3 prism_optics.py      # finds the minimum-deviation rotation -> prism_geom.npy
  python3 make_prism_usd.py    # writes both .usda files
  python3 verify_prism.py      # ray-traces the geometry: hits, spectrum position, camera framing
  ```
  Needs numpy and usd-core; `verify_prism.py` also needs colour-science and matplotlib.
- **Visible beam / volumetric rainbow fan:** this needs a participating medium (fog) around the
  setup. hdPbrt doesn't expose a global homogeneous medium yet. It would be a nice addition and
  a good BDPT plus media test.

## What `verify_prism.py` checked (2026-11-29)

- All 200,000 traced rays pass the slit, enter and leave the prism (no total internal reflection),
  and land on the screen.
- The light's 4° cone covers the slit (the slit edge is at 2.9°).
- Band centres on the screen: 400–420 nm at −80 mm, 540–560 nm at −1 mm, 680–700 nm at +28 mm.
  The band is 116 mm tall.
- Framing: `screen_cam` shows the spectrum across about 46 % of the frame width; `overview_cam`
  shows both the prism and the spectrum; `peek_cam` sees the strip through the prism, split by
  wavelength (450 / 550 / 650 nm at NDC x ≈ −0.10 / 0.00 / +0.05).

Rendered with Punk Ray on 2026-12-02 (`examples/prism/`): band position, height and straight edges
match the ray trace. Every box mesh here sets `subdivisionScheme = "none"`. With USD's default
(Catmull-Clark) the 2 mm thick slit card was rounded into pillows, which widened the slit to about
9 mm and let most of the light's cone past the card.
