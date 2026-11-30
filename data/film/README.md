# Film stocks (GPUPLAN L7)

One JSON file per stock. The delegate finds a stock by name (camera `pbrt:filmStock`) in
`$PUNKRAY_FILM_DIR` and in `data/film` next to the plugin; `tools/filmsim` takes paths.

Only **synthetic** stocks are here (`tools/filmsim/make_synthetic_stock.py`): smooth analytic
curves for developing and testing the pipeline, not real films.

Real stocks come from spektrafilm (formerly agx-emulsion; code GPL-3.0, profiles CC BY-SA 4.0),
used from a local download and never shipped with Punk Ray:

    git clone --depth 1 https://github.com/andreavolpato/spektrafilm.git ../src/dl-spektrafilm
    python3 tools/filmsim/import_spektrafilm.py ../src/dl-spektrafilm ../film-stocks
    export PUNKRAY_FILM_DIR=$PWD/../film-stocks     # delegate (pbrt:filmStock kodak_vision3_250d)

The importer refuses output paths inside Punk Ray, copies spektrafilm's licence and writes a
CHANGELOG, as the profiles' licence asks for derived copies. Print stocks carry spektrafilm's
enlarger (TH-KG3 lamp from its filter data, dichroic C/M/Y filters, its neutral-filter table).

Schema:

| key | meaning |
|---|---|
| `name`, `type` | `negative`, `print`, `reversal` (B&W: one layer repeated) |
| `exposure_index` | EI the data refers to |
| `reference_illuminant` | `{"type": "blackbody"|"daylight", "cct": K}`: the light the stock is balanced for (neutral there) |
| `wavelengths_nm` | sample wavelengths (5 nm, 360-830; further for infrared stocks) |
| `log_sensitivity` | `{r, g, b}`: log10 spectral sensitivity of the red-, green- and blue-sensitive layers (relative) |
| `characteristic_curve` | `{log_exposure, density: {r, g, b}}`: density against log H per layer (D-min included) |
| `mid_grey_log_exposure` | log H of an 18% grey at the stock's EI (negatives); for a print, where a mid grey should print (density about 1.0) |
| `dye_density` | `{c, m, y, base}`: spectral density of each dye at the amount that, together, forms a visual neutral of density 1.0 (as datasheets give them), plus base/mask |
| `mtf` | `{cycles_per_mm, r, g, b}` |
| `rms_granularity` | diffuse RMS granularity x 1000 (48 um aperture) |
| `halation` | `{strength, radius_um}` (0 for stocks with an anti-halation layer) |
| `id`, `enlarger`, `viewing_illuminant` | spektrafilm stock id; colour enlarger (print stocks); projector/viewing light |
| `synthetic`, `source` | provenance |

`tools/filmsim/plot_stock.py stock.json out.png --datasheet page.png` shows a stock's curves next
to a datasheet page for checking digitised data.
