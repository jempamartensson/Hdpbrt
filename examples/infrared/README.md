# Infrared: a garden in visible light and in infrared

The same garden through three cameras. Left: an ordinary camera (the CIE 1931 observer). Middle:
black-and-white infrared film (850 nm). Right: false-colour infrared (850 / 650 / 550 nm shown as
red / green / blue, like colour infrared film or remote sensing).

![Visible, infrared black-and-white, false-colour infrared](infrared.png)

What to look for:
- **The two shrubs look the same to the eye** (left): the same green. The left one has real
  leaves and the right one is plastic, painted that green.
- **In infrared they split apart.** Living leaves reflect most of the light above ~720 nm (the
  "red edge"), so the real shrub and the grass glow white in black-and-white infrared (the
  "Wood effect") and red/magenta in false colour. The plastic shrub's paint has no red edge:
  it stays dark. Telling real vegetation from camouflage paint is what colour infrared film was
  first made for.
- **The blue sky goes dark** in infrared: sky light is mostly short wavelengths.
- The red ball and the terracotta pots are bright in infrared too. Their reflectance is simply
  carried on past the red end of the visible (the default for any colour, below).

## How it works

Punk Ray traces wavelengths from 360 to 1100 nm. Two things make infrared images possible:

- **A camera that sees infrared.** The camera's `pbrt:sensor` = `bands` replaces the eye's colour
  matching functions with three Gaussian bands: `pbrt:sensorRed`, `pbrt:sensorGreen` and
  `pbrt:sensorBlue`, each (centre, width) in nm. Here all three are (850, 100) for black and
  white, and (850, 100) / (650, 80) / (550, 80) for false colour.
- **Materials with an infrared reflectance.** An RGB colour says nothing about the infrared.
  By default Punk Ray continues the colour's spectrum smoothly past the red end, so reddish
  colours reflect infrared and greens and blues don't. That is wrong for leaves. The shader
  input `pbrt:irReflectance` sets the reflectance above the red edge (`pbrt:irEdge`, default
  720 nm). Here the leaves and the grass have 0.6 and the plastic leaves none. In Houdini this
  is the "pbrt" folder on MaterialX and Preview Surface shader nodes, or a constant primvar
  `pbrt:irReflectance` on the geometry.
- **Light with infrared in it.** The sun is a 5800 K black body (`pbrt:spectrum` = `blackbody`
  on the light), so it emits infrared as the real sun does. A light given as an RGB colour
  extends into the infrared the same smooth way as a reflectance.

The visible image doesn't change with any of this: `pbrt:irReflectance` only acts above the
red edge, where the eye isn't sensitive.

## The scene

- `make_infrared.py` (hython) writes `infrared.usda`: a grass plane with a gravel path, two
  potted shrubs (2600 leaves each, one PointInstancer per shrub), a red ball, the sun, a blue
  dome.
- Three cameras at the same spot (`/World/cam_visible`, `cam_ir_mono`, `cam_ir_false`) with
  Render Settings `/Render/visible`, `/Render/ir_mono` and `/Render/ir_false`, 640×480 each.

## Rendering

```bash
examples/infrared/render.sh   # writes infrared.png (GPU, 1024 spp per view; SPP=..., PUNKRAY_DEVICE=cpu)
```
