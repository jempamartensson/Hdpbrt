# Film emulation: the same shot on film

A dusk still life, rendered once as a digital image and once onto a (synthetic) colour
negative, which is then developed, printed and projected.

![Digital (top left), film at +1 stop (top right), -1 stop (bottom left), +3 stops (bottom right)](film.png)

Top left: the digital render (CIE observer). The others: the film render developed at −1, +1
and +3 stops of exposure.

What to look for:
- **White balance by the stock.** The bulbs and the lamp are tungsten (black-body spectra at
  2700 and 3000 K). The digital image is balanced for daylight and shows them orange. The
  negative is a tungsten stock (balanced for 3200 K), so it renders them close to white, and the
  blue dusk coming through the window goes much bluer than in the digital image: the classic
  look of tungsten film at blue hour. To warm the film frames up, grade them with
  `filmsim.py --printer-lights` as a lab would.
- **Halation:** the red-orange glow around each bulb. Light goes through the emulsion,
  reflects off the film base and exposes the red-sensitive layer again around bright points.
- **Grain** in the dark wall and table, stronger in the denser (brighter) parts of the
  negative, and the film's softer **MTF**.
- **The exposure bracket.** Film's characteristic curves compress highlights and shadows
  gently, so −1 stop gets darker and +3 stops brighter without the clipped highlights of a
  digital image pushed the same way.

## How it works

Two steps, like real film:

1. **Exposure, in the render.** The camera's `pbrt:sensor` = `film` with `pbrt:filmStock` =
   `punkray_synthetic_negative`: instead of RGB, pbrt records how much light each of the
   negative's three layers (red-, green- and blue-sensitive) receives, integrating the scene's
   spectra against the stock's spectral sensitivities. `pbrt:filmExposure` sets the exposure
   in stops.
2. **Development, after it.** `tools/filmsim/filmsim.py` takes those layer exposures and runs
   the lab: halation and MTF at the exposure stage, the stock's characteristic curves to dye
   densities, grain, then the negative's dyes are printed on `punkray_synthetic_print` with a
   printer lamp, and the print is projected and seen (CIE 1931) in ACEScg.
   `--exposure` brackets, `--printer-lights` grades.

The stocks used here are the **synthetic** ones shipped in `data/film`: smooth analytic curves
made for developing and testing the pipeline, not real films. Real stocks (Kodak Vision3,
Portra, Fuji...) can be imported from spektrafilm into a directory outside Punk Ray; see
`data/film/README.md`. They aren't shipped with Punk Ray because of their licence.

## The scene

- `make_film.py` (hython) writes `film.usda`: a table, six balls (one chrome, one skin-toned), a
  dark wall with 11 small bulbs (2.4 cm sphere lights seen by the camera, 2700 K), a 3000 K key
  lamp and a dim blue dusk dome.
- The bulbs and the key use `pbrt:spectrum` = `blackbody`, a real tungsten spectrum. An RGB
  light colour only matches tungsten for the CIE observer. The film's layers see a different
  spectrum (metamerism), and an orange RGB just off the black-body curve read pinkish-neutral on
  this stock.
- Two cameras at the same spot: `/Render/digital` (`pbrt:sensor` cie1931) and `/Render/film`.

## Rendering

```bash
examples/film/render.sh   # writes film.png (GPU, 1024 spp; SPP=..., PUNKRAY_DEVICE=cpu)
```

The film render's layer exposures are taken from pbrt's own output file (the script keeps
Punk Ray's temp files for that), since husk would colour-convert them as if they were RGB.
In Houdini, `tools/filmsim/make_ocio.py` gives an OCIO config whose "Film" views show the
developed look in the viewport.
