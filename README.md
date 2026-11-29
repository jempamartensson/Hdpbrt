# hdPbrt

A Hydra render delegate for [pbrt-v4](https://github.com/mmp/pbrt-v4), for Houdini 22 Solaris
and Blender 5.3. CPU only.

![pbrt in the Houdini Solaris viewport](docs/images/houdini_viewport_pbrt_depth.png)

## How it works

The delegate does not link pbrt. pbrt keeps process-wide state and calls `exit()` on scene
errors, so it runs as a separate process instead:

1. Hydra prims sync into a light copy of the scene. Meshes are triangulated and written to
   binary PLY files as they change.
2. When the scene, camera, settings or viewport size change, the delegate writes a `.pbrt`
   scene, restarts pbrt (debounced while tumbling) and listens on a local socket.
3. pbrt streams its progressive image, plus first-hit depth, over its tev display-server
   protocol. The final image is read from the PFM pbrt writes when it exits.

pbrt needs the eleven patches in `patches/` (against pbrt-v4 `20e41fd`): pbrt exits when its
parent process dies, its RGB film can record and stream depth, per-pixel prim/instance
ids (selection) and coverage (alpha) for the viewport, triangle meshes can deform over
the shutter (deformation motion blur), and instances and meshes take N motion keys (curved
motion blur), and animated transforms with a reflection interpolate correctly (moving
cameras), area and point lights take USD light shaping (cone, focus, IES), and the volpath
integrator does light linking and shadow linking, and lights behave like USD's reference
renderer (distant lights with an angular size, emitters hidden from the camera and casting
no shadows, textured rect lights).

Lights are checked against Typhoon, USD's reference renderer: 326 of the 328 frames of its
UsdLux regression suite match within 5%, and the other two (a tight 10-degree cone) agree
within 2.5% at high sample counts; the published references are 16 spp (`tests/typhoon/`).

## Build

```bash
scripts/build.sh                 # pbrt + Houdini flavor, into ./install/houdini
BLENDER=1 USD_SOURCE=... TBB_INCLUDE=... scripts/build.sh   # also the Blender flavor
GPU=1 scripts/build.sh           # also pbrt-hip (AMD GPUs, ROCm + HIPRT 3.2)
```

GPU rendering (`pbrt:device` gpu) needs `pbrt-hip`, built against ROCm (HIP 7) and HIPRT 3.2
for the cards in `GPU_TARGETS` (default `gfx1151`, the Radeon 8060S). It renders with pbrt's
wavefront integrator on the GPU and matches the CPU wavefront integrator on the test scenes;
progress and design are in [GPUPLAN.md](GPUPLAN.md).

The Houdini flavor builds against `$HFS` (default `/opt/hfs22.0.508`). The Blender flavor builds
against Blender's `libusd_ms.so` with OpenUSD v26.08 source headers and the generated
`pxr.h` in `third_party/usd-blender-generated`. Details and gotchas are in
[docs/BUILD_NOTES.md](docs/BUILD_NOTES.md).

## Use

- **Houdini:** put a `dso/usd_plugins/plugInfo.json` that includes the install dir on
  `HOUDINI_PATH` (Houdini ignores `PXR_PLUGINPATH_NAME` set from a package), then pick
  **pbrt** in the LOP viewport's renderer menu. Put the install dir itself on `HOUDINI_PATH`
  too: its `soho/parameters/HdPbrtRendererPlugin_*.ds` add a **pbrt** tab to the Render
  Settings LOP (`pbrt:*` attributes on the RenderSettings prim, used by the viewport and husk)
  and pbrt settings to the viewport's display options; `UsdRenderers.json` names it in the
  renderer menu.
- **Blender 5.3:** install `blender/hydra_pbrt` as an add-on (its `plugin` folder points at
  the Blender build) and choose **Hydra pbrt** as the render engine.

Render settings: `pbrt:pixelSamples`, `pbrt:maxDepth`, `pbrt:integrator`, `pbrt:sampler`,
`pbrt:threads`, `pbrt:regularize`, `pbrt:depthOfField` (default on),
`pbrt:motionBlur` (default on),
`pbrt:xformSamples` / `pbrt:geoSamples` (motion keys over the shutter, default 2),
`pbrt:subdivLevel` (uniform subdivision of catmullClark/loop meshes, default 2, 0 = off),
`enableExposureCompensation` (apply the camera's exposure, default on),
`pbrt:volumeDensity` (1), `pbrt:volumeAlbedo` (0.9), `pbrt:volumeTemperatureScale` (0: no emission),
`pbrt:displacement` (true displacement, default on), `pbrt:dicingRate` (displaced triangle edge
length in pixels, default 2), `pbrt:dicingMaxTriangles` (per displaced mesh, default 20M),
`pbrt:materialPreview` (render materials' UsdPreviewSurface instead of their MaterialX or Karma
Material Builder graph, to compare; default off), `pbrt:exportPath`,
`pbrt:device` (`cpu` or `gpu`: `pbrt-hip` next to `pbrt`, wavefront integrator, so
`pbrt:integrator` doesn't apply; falls back to the CPU with one warning without `pbrt-hip` or
an AMD GPU), `pbrt:gpuDevice` (-1: automatic, prefers a discrete GPU),
`pbrt:denoise` (OpenImageDenoise on the finished image, with albedo and normal from the first
hit; default off; the viewport shows the noisy image while it refines; refraction through
glass gets blurred, since the guides come from the glass surface),
`pbrt:splatIntensity` (multiplies Gaussian splat radiance, default 1).

Environment: `HDPBRT_PBRT_EXECUTABLE`, `HDPBRT_TMPDIR`, `HDPBRT_KEEP_TMP=1`,
`HDPBRT_DEVICE=cpu|gpu` (overrides `pbrt:device`), `HDPBRT_OIDN_DEVICE=cpu|hip|default`
(where the denoiser runs; default: OIDN's choice, a supported GPU first), `HDPBRT_HIPRT_CACHE` (HIPRT's compiled
kernels, default `~/.cache/hdpbrt/hiprt`), `HDPBRT_HIPRT=0` (GPU traversal without HIPRT),
`HDPBRT_DEBUG=1` (prints AOV bindings and mesh primvars), `HDPBRT_REVERSED_DEPTH=0/1`
(Houdini's Vulkan viewport expects reversed depth, the default in the Houdini build).

## Supported

Meshes (catmullClark/loop subdivision with OpenSubdiv, creases, holes), implicit shapes,
3D Gaussian splat captures (`UsdVolParticleField3DGaussianSplat`: semi-transparent emitters that
occlude and shadow CG and show in its reflections; they don't receive CG light),
basis curves (bspline, bezier, catmullRom, linear; tubes or ribbons), points (spheres),
point instancers, volumes (OpenVDB fields as a pbrt NanoVDB medium); UsdPreviewSurface and MaterialX standard_surface /
open_pbr_surface (mapped to pbrt conductor, dielectric or coateddiffuse) with image textures
(in Houdini also `op:` paths to COP nodes, updating live when the COP changes);
distant, sphere, rect, disk, cylinder and dome lights, light shaping (cone, focus, IES
profiles) on sphere, rect and disk lights, light linking and shadow linking; perspective and orthographic cameras,
depth of field from the camera's fStop and focusDistance (thin lens), camera exposure
(exposure, exposure:iso/time/fStop/responsivity, matching Typhoon), transform motion blur
over the camera shutter (meshes and point instances) and deformation blur for meshes whose
points are time-sampled, with N keys for curved motion, and camera motion (two keys);
color, depth, primId and instanceId AOVs (viewport selection, including point instances).
Without a dome light the background is transparent, so the host's viewport background shows.
The working color space is ACEScg: material and light colors are read as ACEScg and the image
is ACEScg, so use an ACEScg OCIO config in Houdini (Houdini 22's default config is linear
Rec.709; `$HFS/packages/ocio/cg-config-*.ocio` is ACEScg) and set Blender files' working space
to ACEScg. Textures are read in their own color space (file metadata or the shader's, else
sRGB/Rec.709 primaries) and converted, as Karma does.
Lights and cameras can also work in nanometers: `pbrt:spectrum` band / blackbody on lights,
`pbrt:sensor` bands on cameras (e.g. infrared false color, 360-1100 nm); in Houdini they are
on the pbrt tab of Light and Camera LOPs. For infrared, a material's diffuse reflectance above
the red edge can be set with a float shader input `pbrt:irReflectance` (or per object with a
constant primvar `pbrt_irReflectance`, e.g. a detail attribute in SOPs): foliage at about 0.6
glows as on infrared film. In Houdini, MaterialX standard/OpenPBR surface and USD Preview
Surface nodes get a "pbrt" folder with an Infrared Reflectance checkbox (new nodes; for existing
ones run `hdpbrt_houdini.add_material_parms(hou.selectedNodes())` in the Python shell), and the
Render Geometry Settings LOP has it per object. See `docs/images/infrared.png`.
Real lenses: a camera attribute `pbrt:lensFile` (a pbrt lens file) renders through that lens
with pbrt's realistic camera: the camera's fStop (pbrt finds the stop size for it) and
focusDistance, the film size from its horizontal aperture, brightness normalized to a pinhole
at the film centre (exposure stays USD's), so vignetting, distortion and bokeh are the lens's.
The lens sets the focal length (USD's focalLength is ignored; pbrt warns past 5%), and the scene
must be in meters. As USD specifies, focal length and apertures are in tenths of a scene unit
(a 50 mm lens on 36 x 24 mm film is 0.5 / 0.36 / 0.24 in a meters scene; the thin lens too). `pbrt:apertureShape`: circular, pentagon, star, square, gaussian or an image.
Lens files can carry dispersion (Abbe or Sellmeier per glass), even aspheric surfaces and
internal-focus tables (format in `docs/BUILD_NOTES.md`); `tools/lens/prescription2pbrt.py`
converts a patent/book table or a Zemax `.zmx` file, with a glass catalogue
(`tools/lens/glass.json`). Houdini: the Camera LOP's pbrt tab; Blender can't author it.
Film: `pbrt:sensor` film with `pbrt:filmStock` (a stock in `data/film`) and `pbrt:filmExposure`
(stops) renders each emulsion layer's exposure from the scene spectrum (0.18 = mid grey).
`tools/filmsim/filmsim.py` develops that (halation, MTF, characteristic curves, grain, dyes,
printing, projection) into ACEScg; `tools/filmsim/make_ocio.py` writes `hdpbrt-film.ocio` whose
views show the look live in the viewport (no grain/halation/MTF there). Only synthetic stocks
ship for now (`data/film/README.md`).
Real cameras: `pbrt:sensor` can also be one of pbrt's published camera curves (`canon_eos_5d_mkii`,
Nikon D850, Sony A7 III, ...) or `table` with `pbrt:sensorFile` (a `wavelength_nm,r,g,b` CSV such as
the spectral rig exports; `# exposure_k:` scales to raw digital numbers); `pbrt:rawSensor` writes
camera-native RGB as in the raw file. `tools/camera/compare_raw.py` checks a ColorChecker render
against a raw photo (or the curves' prediction).
Measured materials: a shader input `pbrt:reflectanceSpectrum` (a `wavelength_nm,reflectance` CSV),
or a constant primvar of that name (`pbrt_reflectanceSpectrum` from SOPs/Blender) per object,
replaces the base colour with that spectrum.
True displacement: a material's displacement (MaterialX `displacement` node or UsdPreviewSurface
`displacement`, driven by an image with constant scale/offset) displaces meshes with uvs, diced
in screen space (`docs/images/displacement.png`: hdPbrt left, Karma right). Vector displacement
(MaterialX `displacement` node of type vector3, an image in tangent space (dPdu, dPdv, N), as
Karma) works the same way (`docs/images/vector_displacement.png`), and so do procedural
MaterialX graphs: noise, fractal, cell and worley noise, math, position/normal/uv, images and
nodes built from them in the MaterialX standard library, with the same noise as Karma
(`docs/images/procedural_displacement.png`). Graphs can read primvars (`geompropvalue`,
`geomcolor`; constant, vertex, uniform, face-varying), so one material can displace each mesh
differently, and deforming displaced meshes are motion blurred. Dicing can be set per object with
constant primvars `pbrt:dicingRate` (pixels, overrides the render setting; `pbrt_dicingRate` as a
SOP attribute), Karma's `karma:object:dicingquality` (divides the rate: 2 = twice as fine) and
`pbrt:dicingMaxTriangles`; the Render Geometry Settings LOP has them on its pbrt tab.
Not yet: volume materials other than the Karma pyro shader,
in-memory Houdini volumes (write VDBs to disk).

## Tests

`tests/`: hython and Blender render scripts and a test scene. `tests/viewport/vp_test.py`
drives a live Solaris viewport and flipbooks it (see the Tests section of the build notes for
running it in a headless compositor).

## Third-party code

`third_party/cycles_ies`: the IES profile parser from Cycles (Apache-2.0, Blender
Foundation), as vendored in OpenUSD.

## License

Apache-2.0 (see `LICENSE`). Parts of the render buffer, instancer and implicit-surface plugin
are adapted from USD's hdEmbree (Apache-2.0, Pixar). `third_party/usd-blender-generated/pxr/pxr.h`
is generated from OpenUSD and is under its license.
