# Skin: subsurface scattering

Two copies of Houdini's Template Head under the same lights. Left: OpenPBR skin with subsurface
scattering. Right: the same material with `subsurface_weight` 0. A small, strong light behind the
heads shows light passing through the ears.

![Skin, subsurface on (left) and off (right)](skin.png)

What to look for:
- **Ears:** lit from behind, the left head's ear glows red. Red light travels furthest in skin, so
  it is what comes through thin parts. The right head's ear stays opaque.
- **Softness:** light bleeds past the shadow edges on the left (nose, eye sockets, lips), and the
  shadow edges turn reddish. On the right, the same edges are hard and grey.

## How it works

Punk Ray's subsurface is a random walk (like Cycles and Typhoon). Light enters the surface, scatters
inside the mesh as in a dense medium, and leaves somewhere else. The walk is spectral: each
wavelength scatters with its own distance, so colour bleeding comes out of the physics.

The material (OpenPBR, in `make_skin.py`):

| Input | Value | Meaning |
|---|---|---|
| `subsurface_weight` | 1 (left), 0 (right) | how much of the base scatters under the surface |
| `subsurface_color` | (0.85, 0.55, 0.45) | the colour the skin ends up after scattering |
| `subsurface_radius` | 0.004 | mean scatter distance in scene units: 4 mm (the scene is in metres) |
| `subsurface_radius_scale` | (1, 0.38, 0.2) | per channel: red 4 mm, green 1.5 mm, blue 0.8 mm |
| `specular_roughness`, `specular_ior` | 0.42, 1.4 | skin's oily sheen |

The radius is in scene units, so it has to match the scene's scale: here 1 unit = 1 m and a real
head is about 30 cm. The same numbers on a head modelled in centimetres would look like wax.

## The scene

- Head: `$HFS/houdini/usd/assets/templatehead/templatehead.usd`, referenced from the Houdini
  install, not copied. The asset is a quad cage with no normals; the scene renders it as a
  Catmull-Clark subdivision surface (an override in `skin.usda`, the asset is unchanged).
- Lights: a 5200 K soft box front left (key), a small 4500 K light behind the heads at ear height,
  a dim dome.
- Camera: 50 mm, 1280×720.

## Rendering

```bash
examples/skin/render.sh        # writes skin.usda and skin.png (GPU, 512 spp; SPP=..., PUNKRAY_DEVICE=cpu)
```

Or `hython examples/skin/make_skin.py`, then render `skin.usda` with Render Settings `/Render/skin`
(husk, or Houdini's viewport with Punk Ray).

Subsurface walks are noisy: expect colour noise at low sample counts, and 512 spp or more (or
`pbrt:denoise`) for a clean image.

## Found while making it

The Template Head is authored `orientation = leftHanded`. Punk Ray turned such meshes inside out
when it computed their smooth normals (the subsurface head rendered black). Fixed in the delegate;
`tests/geometry/orientation.py` checks it.
