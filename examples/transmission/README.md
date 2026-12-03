# Transmission: glass, frosted glass, coloured glass, opal, soap bubble

Five see-through OpenPBR materials on a checker floor, lit by an HDRI and a soft box.

![Transmission](transmission.png)

Left to right:

| Object | What it shows | OpenPBR inputs |
|---|---|---|
| Clear glass | refraction: the floor upside down inside the ball | `transmission_weight` 1, `specular_ior` 1.5 |
| Frosted glass | rough refraction, the floor blurred to grey | the same, `specular_roughness` 0.3 |
| Green glass, two sizes | colour that deepens with thickness (Beer-Lambert): the small ball is paler | `transmission_color` (0.25, 0.6, 0.35) at `transmission_depth` 3 cm |
| Opal | a scattering interior: blue-white where light scatters back out, orange where it comes through (the glow on the floor under it) | `transmission_scatter` (0.25, 0.35, 0.6), `transmission_color` (0.78, 0.7, 0.55), depth 3 cm |
| Soap bubble | a thin wall (light passes without bending) with a 500 nm soap film: interference colours that change with angle | `geometry_thin_walled` 1, `specular_ior` 1.0, `thin_film_weight` 1, `thin_film_thickness` 0.5 (µm), `thin_film_ior` 1.33 |

## How it works

- **Depth and colour.** With `transmission_depth` > 0, the inside of the object is a medium:
  `transmission_color` is the colour light has after travelling `transmission_depth` through it.
  Punk Ray turns that into absorption (and scattering, below) per unit length, so 6 cm of glass
  transmits the colour squared, (0.06, 0.36, 0.12), and 1.5 cm its square root. Without a depth the colour is
  a tint at the surface instead, the same for every thickness.
- **Scattering (opal).** `transmission_scatter` / `transmission_depth` is the scattering
  coefficient. Here blue scatters about 2.5× more than red, so blue comes back out of the ball
  and the light that gets through is orange. Note that `transmission_color` includes the light
  lost to scattering: set it to about exp(−scatter) (as here) for a medium that scatters without
  absorbing. A brighter colour than that makes the conversion (MaterialX's) absorb the other
  channels instead, and the opal turns plain blue.
- **Thin film (bubble).** The film sits on the specular layer, over whatever `specular_ior`
  says is under it. A soap bubble has air on both sides, so `specular_ior` is 1.0 and only the
  film reflects. With `specular_ior` 1.33 (the film's own index) the film would merge into the
  surface and show no colours. The film's reflectance is computed per wavelength (Punk Ray is
  spectral), which is where the colours come from. The thickness is uniform here, so the
  colours change only with the viewing angle; a real bubble's also change with its thickness.
- All glass here is a single surface around a medium. For glass touching water or ice, see
  the nested dielectrics example.

## The scene

- Generator: `make_transmission.py` (hython) writes `transmission.usda`.
- Lights: Houdini's `HDRIHaven_skylit_garage_2k` (CC0, from HDRI Haven; shipped with Houdini in
  `$HFS/houdini/pic/hdri`) as the dome, plus a 0.8 × 0.5 m rect light front right, whose
  reflection shows the bubble's colours. `render.sh` converts the HDRI from Houdini's `.rat` to
  `garage.exr` (Punk Ray doesn't read `.rat`).
- Spheres are USD `Sphere` prims (exact spheres in pbrt, not meshes), 8 cm radius.
- Camera: 50 mm, 1280×720. Render Settings `/Render/transmission`: 256 spp, `pbrt:maxDepth` 32
  (glass needs many bounces).

## Rendering

```bash
examples/transmission/render.sh   # writes transmission.png (GPU, 1024 spp, about 3 minutes;
                                  # SPP=..., PUNKRAY_DEVICE=cpu)
```

The floor under the glass gets no sharp caustics: the camera paths (volpath, wavefront) can't
find a small light through a smooth refracting surface. The orange glow under the opal comes
through scattering, which they can. For caustics, see the prism example (BDPT).
