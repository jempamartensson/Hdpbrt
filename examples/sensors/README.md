# Camera sensors: what different cameras (and eyes) see

A colour chart under two lights, through four "cameras". Rows: a 5500 K black body (daylight-ish,
top) and a 2850 K black body (tungsten, bottom). Columns: the CIE 1931 standard observer, a
Canon EOS 5D Mark II, a Sony A7 III, and the Canon's raw sensor values.

![Chart through four cameras under two lights](sensors.png)

## The chart

- **24 ColorChecker patches** with their measured reflectance spectra (BabelColor's data,
  carried by pbrt-v4 with permission in `src/pbrt/film.cpp`; `make_sensors.py` reads them from
  the pbrt source into `spectra/` at run time, so they aren't copied into this repo). Each patch
  is an OpenPBR material whose shader input `pbrt:reflectanceSpectrum` names a CSV
  (`wavelength_nm,reflectance`): Punk Ray uses that spectrum instead of upsampling the RGB
  base colour.
- **Three metameric pairs** (the wide bottom row: grey, skin, foliage). In each pair the left
  half has a smooth spectrum (a flat grey; the chart's light skin; its foliage) and the right
  half a spiky one: three narrow peaks at 450, 540 and 610 nm. `make_sensors.py` solves the
  peaks' heights so both halves give **the same colour to a human observer under the 5500 K
  light**.

## What to look for

- **Top left (CIE observer, 5500 K):** the pairs are seamless, as constructed.
- **Bottom left (CIE, 2850 K):** the same pairs split. A different light weights the spectra
  differently, so the smooth and the spiky halves no longer match (illuminant metamerism: two
  paints that match in the shop but not at home).
- **Top, Canon and Sony:** under the very light the pairs were matched for, the cameras already
  see the grey and foliage pairs as two colours. A camera's three filters aren't the eye's, so
  it tells apart spectra the eye can't, and the other way round (camera metamerism). The ColorChecker patches, with smooth
  spectra, come out close to the CIE column: pbrt fits each camera's sensor-to-XYZ matrix on
  them.
- **Right (raw):** the Canon's raw values before any colour processing: green-heavy (the sensor's green
  filter passes the most light), no white balance.
- The 2850 K row is orange in every column: nothing is white-balanced to the tungsten light
  (pbrt balances camera sensors to 6500 K, and the CIE observer not at all).

## How it works

Punk Ray renders spectrally. The camera's `pbrt:sensor` picks the spectral response that turns
light into RGB:

| Camera prim attribute | Value | |
|---|---|---|
| `pbrt:sensor` | `cie1931` | the standard observer (the default) |
| `pbrt:sensor` | `canon_eos_5d_mkii`, `sony_ilce_7m3`, ... | pbrt's published curves for 17 cameras (Canon, Nikon, Sony, Hasselblad) |
| `pbrt:sensor` | `table` + `pbrt:sensorFile` | your own measured curves (CSV) |
| `pbrt:rawSensor` | true | write the camera's own RGB, unprocessed |

The lights are black bodies (`pbrt:spectrum` = `blackbody` on the light, its
`inputs:colorTemperature` the temperature), so their spectra are exact, not RGB.

## Rendering

```bash
examples/sensors/render.sh   # writes sensors.png (8 small renders, GPU, 256 spp; SPP=..., PUNKRAY_DEVICE=cpu)
```

`sensors_5500.usda` and `sensors_2850.usda` each have four cameras and Render Settings
`/Render/cie`, `/Render/canon`, `/Render/sony`, `/Render/canon_raw`.
