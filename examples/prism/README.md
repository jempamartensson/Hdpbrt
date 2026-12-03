# Prism: spectral rendering

White light through a slit and a dense-flint glass prism, the classic school experiment. Punk Ray
traces light by wavelength, so the glass's dispersion (OpenPBR `transmission_dispersion_abbe_number`)
splits white light into its spectrum by itself: no colours are painted on.

![Spectrum on the screen](prism_projection.png)

*The spectrum projected on a white screen (BDPT, 2048 spp). Violet is bent most, red least, and
the violet end spreads widest: a flint glass's index rises steeply towards short wavelengths. Band
position and height agree with a ray trace of the same geometry (`verify_prism.py`).*

![Overview](prism_overview.png)

*The setup: point light, slit card, prism, screen.*

![Through the prism](prism_through.png)

*Looking back through the prism at a lit slit (volpath; also renders on the GPU). The slit shows up
as a rainbow where `verify_prism.py` predicts it. The fainter, grainy rainbow to the right, in
reverse order, is a ghost image: light reflected once inside the prism. It is grainy because the
renderer picks reflection or refraction at random at each glass surface.*

## The scene

The scene and its generator live in `tests/spectral/prism/` (`make_prism_usd.py` writes
`prism_dispersion.usda`; its README has the optics and the check against a spectral ray trace of
the same geometry).

- Prism: equilateral, 6 cm sides, OpenPBR glass with `specular_ior` 1.785 and Abbe number 25.8
  (SF11-like dense flint), at about minimum deviation for 550 nm.
- Light: a USD SphereLight treated as a point, with a 4° shaping cone aimed at a 1.5 mm slit.
- Screen: white matte, 0.6 m behind the prism.
- Variant set `setup` on `/World`: `projection` (default) or `through_prism`.

## Rendering

```bash
examples/prism/render.sh
```

or one view by hand:

```bash
rez env houdini-22 hdpbrt -- husk -R HdPunkRayRendererPlugin -s /Render/projection \
    -o prism.exr tests/spectral/prism/prism_dispersion.usda
```

Render Settings prims: `/Render/projection` (close-up), `/Render/overview` and
`/Render/through_prism` (use `prism_through_prism.usda`, which selects that variant: husk can't).

In Houdini: a Sublayer LOP with `prism_dispersion.usda`, the Punk Ray viewport renderer, camera
`/World/cam`, Render Settings `/Render/projection`.

## Things to know

- **The projection needs BDPT** (`pbrt:integrator` `bdpt`, set on the Render Settings prim). A
  camera path can't find a point light by refracting through glass; BDPT also traces from the
  light, through the slit and prism, to the screen. CPU only. After the glass each path carries one
  wavelength, so expect colour noise; about 2048 spp cleans it up (about 9 minutes on a
  16-core CPU at 1280×720).
- **Through the prism works with any integrator,** including the GPU: the camera sees the lit
  slit directly through the glass.
- Under BDPT only the beauty image is meaningful (Punk Ray's AOVs, light linking and other
  extras are implemented in volpath and wavefront).
- Brightness: `/World/lights/spot` `inputs:intensity` (100) and `inputs:exposure` (−4.5).
