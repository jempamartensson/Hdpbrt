# Lens and bokeh: a thin lens against a real lens

Houdini's rubber toy in focus, a string of small lights far behind it out of focus, through
four lenses at the same spot. Top left: USD's thin lens at f/2. Top right: a real double-Gauss
50 mm f/2. Bottom: the same real lens at f/2.8 with a five-bladed (pentagon) aperture and with a
star-shaped one.

![Thin lens, double-Gauss, pentagon and star apertures](lens.png)

What to look for:
- **Bokeh shape across the frame.** Through the thin lens every out-of-focus light is the same
  round disc. Through the real lens the discs toward the edges become cat's eyes: off-axis
  beams are cut by the front and back elements' rims (mechanical vignetting), as in photos
  taken with fast lenses wide open.
- **Vignetting:** the real lens's corners are darker (natural and mechanical vignetting).
- **Aperture shape:** stopped down to f/2.8, the bokeh takes the shape of the aperture.
- **Lens character:** the real lens also brings its own distortion, field curvature and
  focus fall-off. The thin lens has none of these.

## How it works

The camera prim's `pbrt:lensFile` makes Punk Ray trace every camera ray through the lens's
actual surfaces (pbrt's realistic camera, extended): spherical and aspheric elements, the
aperture stop, refraction by each glass's index (per wavelength when the file has dispersion
data). The USD camera's `fStop` sets the stop and `focusDistance` the focus (Punk Ray moves the
lens to focus). `pbrt:apertureShape` picks the stop's shape: circular, pentagon, star, square,
gaussian, or an image.

The lens here is a classic double-Gauss from an expired patent (US 2,673,491, Tronnier), scaled
to 50 mm: `dgauss50.csv` is its prescription (radius, thickness, refractive index, diameter per
surface). `tools/lens/prescription2pbrt.py` converts it to pbrt's lens format
(`dgauss50.dat`) and prints its paraxial data: effective focal length 50.4 mm, f/2.03 at full
aperture, image circle 57 mm (covers 36 × 24 mm film). The patent gives indices only, so this
lens has no dispersion. With Abbe numbers or glass names in the CSV the converter writes
dispersion too (`# punkray-lens 2` format), and you get longitudinal and lateral colour.

The converter also reads Zemax `.zmx` files and looks glass names up in `tools/lens/glass.json`.

## The scene

- `make_lens.py` (hython) writes `lens.usda`: the rubber toy (`$HFS/houdini/usd/assets/rubbertoy`,
  referenced in place, scaled to about 24 cm), a table, 30 small emissive bulbs 5–6 m back, a
  soft key light.
- Four cameras (`/Render/thin`, `/dgauss`, `/pentagon`, `/star`), 50 mm on 36 × 24 mm, focused on
  the toy at 0.74 m.
- The toy's own material reads textures from `opdef:` paths (inside a Houdini asset
  definition), which Punk Ray can't open yet, so the scene binds a plain orange rubber over it.

## Rendering

```bash
examples/lens/render.sh   # writes dgauss50.dat and lens.png (GPU, 1024 spp per view; SPP=..., PUNKRAY_DEVICE=cpu)
```
